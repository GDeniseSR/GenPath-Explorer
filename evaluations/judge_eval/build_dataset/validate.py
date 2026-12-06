"""Step 7: checks that a perturbed text has exactly the assigned errors and nothing else.

The checks, in order: the manifest follows the plan; every change of the text is explained by an
error; every error is visible where it must be; and the code checks of the project (the same
ones of the pipeline) find exactly the code errors that were asked for and no others.
"""

import hashlib
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from evaluations.judge_eval.build_dataset.models import (
    SECTIONS,
    AssignedError,
    Catalog,
    DatasetCase,
    DatasetError,
    ErrorTypeSpec,
    GoldenBase,
    Guide,
    PerturbationReply,
    PostCondition,
    ReplyError,
)
from evaluations.judge_eval.build_dataset.plan import RequiredItem, required_items
from evaluations.judge_eval.build_dataset.textutil import (
    Hunk,
    canon,
    diff_units,
    direction_words,
    find_spans,
    number_counts,
    sections_sha,
    squeeze,
    tag_counts,
)
from evaluations.judge_eval.build_dataset.workspace import ReplyFormatError, parse_reply
from src.api.models.explanation_models import ExplanationError
from src.explanation.checks import check_explanation
from src.explanation.facts import Facts
from src.explanation.sections import Section
from src.explanation.tags import KnownNames, TagReport, normalize_tags, tag

MAX_EXCERPT_CHARS = 500


@dataclass(frozen=True)
class Issue:
    message: str
    error_id: str | None = None

    @property
    def id(self) -> str:
        """Short and stable: the same problem in the next reply has the same id (it is what `--accept` takes)."""

        return hashlib.sha1(f"{self.error_id}|{self.message}".encode()).hexdigest()[:6]

    def __str__(self) -> str:
        return f"[{self.error_id}] {self.message}" if self.error_id else self.message


@dataclass
class Validation:
    issues: list[Issue] = field(default_factory=list)
    case: DatasetCase | None = None
    waived: list[Issue] = field(default_factory=list)  # Problems that the user accepted: they do not block.

    @property
    def ok(self) -> bool:
        return not self.issues


@dataclass(frozen=True)
class PostContext:
    section: Section
    golden: dict[Section, str]
    new: dict[Section, str]
    assigned: AssignedError
    reply: ReplyError


PostCheck = Callable[[PostContext], str | None]


def _numbers_changed(c: PostContext) -> str | None:
    if number_counts(c.new[c.section]) == number_counts(c.golden[c.section]):
        return "no number of the section changed."
    return None


def _direction_changed(c: PostContext) -> str | None:
    if direction_words(c.new[c.section]) == direction_words(c.golden[c.section]):
        return "no enriquecida/suprimida word of the section changed."
    return None


def _detail_removed(c: PostContext) -> str | None:
    old, new = number_counts(c.golden[c.section]), number_counts(c.new[c.section])
    if tag_counts(c.golden[c.section]) != tag_counts(c.new[c.section]):
        return "tags must stay as they were: only a statistic may disappear."
    if (new - old) or not (old - new):
        return "no number was removed from the section (a statistic must disappear and nothing else change)."
    return None


def _cell_types_decreased(c: PostContext) -> str | None:
    def cell_mentions(text: str) -> int:
        return sum(n for (kind, _), n in tag_counts(text).items() if kind == "cell_type")

    if cell_mentions(c.new[c.section]) >= cell_mentions(c.golden[c.section]):
        return "no cell type mention was removed."
    everything = tag_counts("\n".join(c.new.values()))
    missing = [t.name for t in c.assigned.targets if ("pathway", t.name) not in everything]
    return f"the pathway tag {missing} must remain in the text." if missing else None


def _excerpt_repeated(c: PostContext) -> str | None:
    if not c.reply.excerpt or sum(text.count(c.reply.excerpt) for text in c.new.values()) < 2:
        return "the excerpt must appear at least twice in the text."
    return None


POST_CHECKS: dict[PostCondition, PostCheck] = {
    "numbers_changed": _numbers_changed,
    "direction_words_changed": _direction_changed,
    "detail_removed": _detail_removed,
    "cell_type_mentions_decreased": _cell_types_decreased,
    "excerpt_repeated": _excerpt_repeated,
}


@dataclass
class _ExpectedCode:
    """An error that the deterministic checks must report for this text."""

    check: str
    section: Section | None
    error_id: str
    key: str | None = None  # Appears in the message or the excerpt of the error.
    excerpt: str | None = None  # Fragment of the reply that contains the error.

    def matches(self, actual: ExplanationError) -> bool:
        if actual.check != self.check or actual.section != self.section:
            return False
        if self.key and self.key not in actual.message and self.key != actual.excerpt:
            return False
        if self.excerpt and actual.excerpt:
            return squeeze(actual.excerpt) in squeeze(self.excerpt)
        return True


class GuideValidator:
    def __init__(
        self, catalog: Catalog, golden: GoldenBase, guide: Guide, waived: frozenset[str] = frozenset()
    ) -> None:
        self.waived, self.waived_issues = waived, []
        self.catalog, self.golden_base, self.guide = catalog, golden, guide
        self.facts: Facts = golden.typed_facts()
        self.known = KnownNames.from_facts(self.facts)
        self.items: dict[tuple[str, str], RequiredItem] = {
            (item.kind, item.name): item for item in required_items(self.facts)
        }
        self.golden: dict[Section, str] = {name: canon(golden.sections[name]) for name in SECTIONS}
        self.issues: list[Issue] = []
        self.new: dict[Section, str] = {}
        self.normalized: dict[Section, str] = {}
        self.replies: dict[str, ReplyError] = {}
        self.explained: dict[str, list[str]] = {error.error_id: [] for error in guide.errors}

    # ------------------------------------------------------------------ entry point

    def validate(self, reply_text: str) -> Validation:
        validation = self._validate(reply_text)
        validation.waived = self.waived_issues
        return validation

    def _validate(self, reply_text: str) -> Validation:
        try:
            reply = parse_reply(reply_text, PerturbationReply)
        except ReplyFormatError as error:
            return Validation([Issue(str(error))])

        if sections_sha(self.golden_base.sections) != self.guide.golden_sha:
            self._issue("The golden text changed after the plan was made: run `plan --force` again.")
            return Validation(self.issues)

        self._check_manifest(reply)
        if self.issues:
            return Validation(self.issues)

        self.new = {name: canon(reply.sections[name]) for name in SECTIONS}
        report = TagReport()
        self.normalized = {name: normalize_tags(self.known, self.new[name], report) for name in SECTIONS}
        if report.malformed:
            self._issue(
                f"{report.malformed} malformed, empty or stray tags: use only <pw>ID</pw>, <g>GENE</g>, <c>CELL</c>."
            )

        for assigned in self.guide.errors:
            self._check_error(assigned, self.catalog.error_types[assigned.error_type])
        self._check_hunks()
        self._check_code_errors()

        if self.issues:
            return Validation(self.issues)
        return Validation([], self._build_case())

    # ------------------------------------------------------------------ manifest

    def _issue(self, message: str, error_id: str | None = None) -> None:
        issue = Issue(message, error_id)
        # A waived problem is neither reported nor does it stop the later checks.
        (self.waived_issues if issue.id in self.waived else self.issues).append(issue)

    def _check_manifest(self, reply: PerturbationReply) -> None:
        if (reply.guide_id, reply.base_id) != (self.guide.guide_id, self.guide.base_id):
            self._issue(f"guide_id/base_id must be {self.guide.guide_id}/{self.guide.base_id}.")

        counts = Counter(error.error_id for error in reply.errors)
        self.replies = {error.error_id: error for error in reply.errors}
        expected_ids = {error.error_id for error in self.guide.errors}
        if set(counts) != expected_ids or any(n > 1 for n in counts.values()):
            self._issue(f"`errors` must contain exactly these error_id once each: {sorted(expected_ids)}.")
            return

        for assigned in self.guide.errors:
            spec = self.catalog.error_types[assigned.error_type]
            error = self.replies[assigned.error_id]
            for field_name, wanted, got in (
                ("error_type", assigned.error_type, error.error_type),
                ("severity", assigned.severity, error.severity),
                ("section", assigned.section, error.section),
            ):
                if wanted != got:
                    self._issue(f"`{field_name}` must be {wanted!r}, not {got!r}.", assigned.error_id)
            if spec.mode == "inject" and not (error.excerpt and error.excerpt.strip()):
                self._issue("`excerpt` is required for this error type.", assigned.error_id)
            if spec.mode != "inject" and error.excerpt is not None:
                self._issue("`excerpt` must be null for omissions.", assigned.error_id)
            if not error.message.strip():
                self._issue("`message` is empty.", assigned.error_id)

    # ------------------------------------------------------------------ one error

    def _check_error(self, assigned: AssignedError, spec: ErrorTypeSpec) -> None:
        reply = self.replies[assigned.error_id]
        eid = assigned.error_id

        if spec.mode == "inject":
            assert assigned.section is not None and reply.excerpt is not None
            self._check_excerpt(assigned, spec, reply)
        else:
            everything = tag_counts("\n".join(self.normalized.values()))
            if spec.mode in ("omit_entity", "omit_coverage"):
                for target in assigned.targets:
                    if everything[(target.kind, target.name)]:  # type: ignore[index]
                        self._issue(f"{target.kind} {target.name} is still mentioned (also when written without tags).", eid)

        if assigned.section is not None:
            context = PostContext(assigned.section, self.golden, self.new, assigned, reply)
            for name in spec.post_conditions:
                if (problem := POST_CHECKS[name](context)) is not None:
                    self._issue(f"{assigned.error_type}: {problem}", eid)

    def _check_excerpt(self, assigned: AssignedError, spec: ErrorTypeSpec, reply: ReplyError) -> None:
        eid, excerpt, section = assigned.error_id, reply.excerpt or "", assigned.section
        assert section is not None
        text = self.new[section]

        if excerpt not in text:
            self._issue(f"the excerpt is not in the output of `{section}` (it must be copied exactly): {excerpt!r}", eid)
            return
        if len(excerpt) > MAX_EXCERPT_CHARS:
            self._issue(f"the excerpt is too long (>{MAX_EXCERPT_CHARS} characters): use one sentence.", eid)
        if "excerpt_repeated" not in spec.post_conditions and excerpt in self.golden[section]:
            self._issue("the excerpt already is in the original text: it does not contain a change.", eid)

        if spec.entity_kind:
            entity = (reply.entity or "").strip()
            if not entity or entity not in excerpt:
                self._issue("`entity` must be the invented name and must appear in the excerpt.", eid)
            elif spec.entity_tagged and tag(spec.entity_kind, entity) not in excerpt:
                self._issue(f"{entity} must be written inside its tag {tag(spec.entity_kind, entity)}.", eid)
            elif not spec.entity_tagged:
                known = {n.casefold() for kind in ("pathway", "gene", "cell_type") for n in self.known.of(kind)}
                if entity.casefold() in known:
                    self._issue(f"{entity} exists in the DATA: invent a name that does not.", eid)
                if any(tag(kind, entity) in excerpt for kind in ("pathway", "gene", "cell_type")):
                    self._issue(f"{entity} must be written WITHOUT tags.", eid)

    # ------------------------------------------------------------------ the diff

    def _check_hunks(self) -> None:
        omissions = [
            (assigned, self.catalog.error_types[assigned.error_type])
            for assigned in self.guide.errors
            if self.catalog.error_types[assigned.error_type].mode != "inject"
        ]
        for section in SECTIONS:
            for hunk in diff_units(self.golden[section], self.new[section]):
                explainers = self._explainers(section, hunk, omissions)
                if not explainers:
                    self._issue(
                        f"Unrequested change in `{section}`: «{hunk.old_text or '(nothing)'}» -> «{hunk.new_text or '(deleted)'}». Restore the original."
                    )
                for error_id, kind in explainers:
                    self.explained[error_id].append(hunk.new_text if kind == "new" else hunk.old_text)

        for assigned in self.guide.errors:
            if not self.explained[assigned.error_id]:
                self._issue("no change in the text corresponds to this error.", assigned.error_id)

    def _explainers(
        self, section: Section, hunk: Hunk, omissions: list[tuple[AssignedError, ErrorTypeSpec]]
    ) -> list[tuple[str, str]]:
        found: list[tuple[str, str]] = []
        for assigned in self.guide.errors:
            spec = self.catalog.error_types[assigned.error_type]
            excerpt = self.replies[assigned.error_id].excerpt
            if (
                spec.mode == "inject" and assigned.section == section and excerpt
                and
                any(hunk.overlaps(start, end) for start, end in find_spans(self.new[section], excerpt))
            ):
                found.append((assigned.error_id, "new"))

        removed_tags = tag_counts(hunk.old_text)
        for assigned, spec in omissions:
            by_target = any((t.kind, t.name) in removed_tags for t in assigned.targets)  # type: ignore[comparison-overlap]
            by_detail = not assigned.targets and assigned.section == section and bool(hunk.old)
            if by_target or by_detail:
                found.append((assigned.error_id, "old"))
        return found

    # ------------------------------------------------------------------ what the code sees

    def _expected_code_errors(self) -> list[_ExpectedCode]:
        expected: list[_ExpectedCode] = []
        for assigned in self.guide.errors:
            spec = self.catalog.error_types[assigned.error_type]
            reply = self.replies[assigned.error_id]
            eid = assigned.error_id

            if spec.mode == "inject" and spec.detector == "code":
                key = tag(spec.entity_kind, reply.entity or "") if spec.entity_kind else None
                expected.append(_ExpectedCode(spec.check, assigned.section, eid, key, reply.excerpt))
            elif spec.mode in ("omit_entity", "omit_coverage"):
                if spec.mode == "omit_coverage":
                    expected.append(_ExpectedCode("omission", None, eid))
                for target in assigned.targets:
                    item = self.items.get((target.kind, target.name))
                    expected.append(_ExpectedCode("omission", item.section if item else None, eid, target.name))
        return expected

    def _check_code_errors(self) -> None:
        actual = check_explanation(self.facts, self.normalized)
        expected = self._expected_code_errors()

        for want in expected:
            hit = next((a for a in actual if want.matches(a)), None)
            if hit is None:
                hint = (
                    " (a name that is too similar to a real one is repaired by normalize_tags: invent a different one)"
                    if want.check.startswith("unknown_") and want.check != "unknown_number"
                    else " (the number must not exist anywhere in the DATA)"
                    if want.check == "unknown_number"
                    else ""
                )
                self._issue(f"the code does not report the expected '{want.check}' error{hint}.", want.error_id)
            else:
                actual.remove(hit)

        for extra in actual:
            quote = f" Fragment: {extra.excerpt!r}." if extra.excerpt else ""
            self._issue(
                f"Unrequested error found by the code checks [{extra.check}] in {extra.section or 'general'}: "
                f"{extra.message}{quote} (e.g. a number or name changed, or too many items omitted: coverage must stay >= 90%)."
            )

    # ------------------------------------------------------------------ result

    def _build_case(self) -> DatasetCase:
        errors = []
        for assigned in self.guide.errors:
            spec = self.catalog.error_types[assigned.error_type]
            reply = self.replies[assigned.error_id]
            errors.append(
                DatasetError(
                    error_id=assigned.error_id,
                    error_type=assigned.error_type,
                    severity=spec.severity,
                    check=spec.check,
                    accepted_checks=spec.accepted_checks,
                    detector=spec.detector,
                    section=assigned.section,
                    excerpt=reply.excerpt,
                    message=reply.message.strip(),
                    entity=reply.entity,
                    targets=assigned.targets,
                    diff_hunk="\n".join(self.explained[assigned.error_id]),
                )
            )
        return DatasetCase(
            case_id=self.guide.guide_id,
            base_id=self.guide.base_id,
            size=self.golden_base.size,
            sections=self.new,
            errors=errors,
        )


def fix_issues(validation: Validation) -> list[str]:
    return [str(issue) for issue in validation.issues]

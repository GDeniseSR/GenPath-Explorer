"""Steps 3-4: prompts to correct the generated explanations, and the check of the corrected ones."""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from evaluations.judge_eval.build_dataset.models import (
    SECTIONS,
    GoldenBase,
    GoldenDraft,
    GoldenReply,
)
from evaluations.judge_eval.build_dataset.prompts import golden_prompt
from evaluations.judge_eval.build_dataset.textutil import canon, split_units, squeeze
from evaluations.judge_eval.build_dataset.workspace import ReplyFormatError, parse_reply
from src.explanation.checks import check_explanation
from src.explanation.facts import Facts
from src.explanation.sections import Section
from src.explanation.tags import KnownNames, TagReport, normalize_tags


@dataclass(frozen=True)
class GoldenResult:
    issues: list[str]
    warnings: list[str]
    base: GoldenBase | None


FUZZY_MATCH_MINIMUM = 0.75  # A `before` that is not literally in the text is matched to its most similar sentence.


def _locate(text: str, before: str) -> tuple[int, int, float] | None:
    """Span of `before` in the text: literal (loose on whitespace) or else the most similar sentence/line."""

    literal = re.search(r"\s+".join(re.escape(word) for word in before.split()), text)
    if literal:
        return literal.start(), literal.end(), 1.0
    target = squeeze(before.replace("\\*", "*"))
    best: tuple[int, int, float] | None = None
    for unit in split_units(text):
        ratio = SequenceMatcher(None, squeeze(unit.text), target, autojunk=False).ratio()
        if ratio >= FUZZY_MATCH_MINIMUM and (best is None or ratio > best[2]):
            best = (unit.start, unit.end, ratio)
    return best


def apply_changes(draft: GoldenDraft, reply: GoldenReply) -> tuple[dict[Section, str], list[str], list[str]]:
    """The generated text with exactly the changes of the reply's list applied (before -> after).

    For when the list was edited by hand: a change that was deleted from the list is reverted to the original
    sentence, and an edited `after` is what ends up in the text. Returns (sections, problems, warnings).
    """

    sections = dict(draft.sections)
    problems: list[str] = []
    warnings: list[str] = []
    for note in reply.changes:
        text = sections.get(note.section)  # type: ignore[call-overload]
        found = _locate(text, note.before) if text is not None and note.before.strip() else None
        if found is None:
            problems.append(f"[{note.section}] `before` not found in the original: {note.before[:80]!r}")
            continue
        start, end, ratio = found
        if ratio < 1.0:
            warnings.append(f"[{note.section}] `before` matched approximately ({ratio:.2f}): {note.before[:60]!r}")
        sections[note.section] = text[:start] + note.after + text[end:]  # type: ignore[index]
    return sections, problems, warnings


def make_golden_prompt(draft: GoldenDraft, min_similarity: float) -> str:
    return golden_prompt(draft, min_similarity)


def validate_golden_reply(draft: GoldenDraft, reply_text: str, min_similarity: float) -> GoldenResult:
    """A reply is accepted when the code finds nothing in it and it is still the same text."""

    try:
        reply = parse_reply(reply_text, GoldenReply)
    except ReplyFormatError as error:
        return GoldenResult([str(error)], [], None)

    facts: Facts = draft.facts  # type: ignore[assignment]
    known = KnownNames.from_facts(facts)
    report = TagReport()
    sections: dict[Section, str] = {
        name: normalize_tags(known, canon(reply.sections[name]), report) for name in SECTIONS
    }

    issues: list[str] = []
    warnings: list[str] = []

    if report.malformed:
        issues.append(
            f"{report.malformed} malformed, empty or stray tags (use only <pw>ID</pw>, <g>GENE</g>, <c>CELL</c>)."
        )

    for name in SECTIONS:
        if any(line.startswith(("# ", "## ")) for line in sections[name].splitlines()):
            issues.append(f"Section `{name}` has an H1/H2 title: the system adds the titles.")
        ratio = SequenceMatcher(None, canon(draft.sections[name]), sections[name], autojunk=False).ratio()
        if ratio < min_similarity:
            issues.append(
                f"Section `{name}` changed too much (similarity {ratio:.2f} < {min_similarity}). Restore the original wording and fix only what is wrong."
            )

    for error in check_explanation(facts, sections):
        where = error.section or "general"
        quote = f' Fragment: "{error.excerpt}"' if error.excerpt else ""
        issues.append(f"[{error.check}] in {where}: {error.message}{quote}")

    # Findings of the system that were left untouched: maybe false positives, so only a warning.
    for error in draft.detected_errors:
        if error.excerpt and error.section and error.excerpt in sections.get(error.section, ""):
            warnings.append(f"Flagged by the system and still in the text ({error.section}): {error.excerpt!r}")

    if issues:
        return GoldenResult(issues, warnings, None)

    base = GoldenBase(
        base_id=draft.base_id,
        size=draft.size,
        facts=draft.facts,
        sections=sections,
        draft_errors=len(draft.detected_errors),
        changes=reply.changes,
    )
    return GoldenResult([], warnings, base)

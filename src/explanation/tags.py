"""The tags that mark pathways, genes and cell types in the text.

The models write them (<pw>HALLMARK_X</pw>, <gene>STAT3</gene>, <ct>CD4 T</ct>) and the
facts sent to them already have them. Everything that needs to know where a name is (the
checks, the omissions, the pretty names, the interface) reads the tags: no regex has to
guess what is a gene.

Between the model and the checks, normalize_tags makes the text reliable:
- A tagged name that is not in the facts but has exactly one near miss (case, spaces, a
  dropped HALLMARK_ prefix) is repaired. If it is a name of another kind, it is retagged.
- A known name written without tags is tagged by code.
- Empty, unclosed or stray tags are removed.
Each of these is counted in a TagReport, which is the eval of the model that goes to the trace.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING, Literal

from src.pathway_names import (
    COLLECTION_PREFIX_PATTERN,
    COLLECTION_PREFIXES,
    pretty_pathway,
)

if TYPE_CHECKING:
    from src.explanation.facts import Facts

TagKind = Literal["pathway", "gene", "cell_type"]
KINDS: tuple[TagKind, ...] = ("pathway", "cell_type", "gene")  # Also the priority of a shared name.

TAG_NAMES: dict[TagKind, str] = {"pathway": "pw", "gene": "g", "cell_type": "c"}
_ALTERNATION = "|".join(TAG_NAMES.values())
_KIND_OF_TAG: dict[str, TagKind] = {tag: kind for kind, tag in TAG_NAMES.items()}

# A well-formed tag: no nesting, no line breaks.
TAG_PATTERN = re.compile(rf"<({_ALTERNATION})>([^<>\n]*)</\1>")

# Attributes inside an opening tag: requires `name=value` so prose after an unclosed
# `<pw` is never treated as attributes.
_ATTRS = r"""(?:\s+[a-zA-Z_][\w:-]*\s*=\s*(?:"[^"\n]*"|'[^'\n]*'|[^\s"'<>\n]+))*"""

# A well-formed tag: no nesting, no line breaks. Used downstream after normalize_tags().
TAG_PATTERN = re.compile(rf"<({_ALTERNATION})>([^<>\n]*)</\1>")

# Used only by normalize_tags(): also matches paired tags with stray attributes on the
# opening tag or a missing '>' on the closing tag (</pw followed by space/punct/EOF/<).
_RAW_TAG_PATTERN = re.compile(
    rf"<({_ALTERNATION})({_ATTRS}\s*)>([^<>\n]*)(</\1\s*>|</\1(?![\w-]))"
)

# Any known opening or closing tag token, including attributes or a missing '>'.
TAG_TOKEN_PATTERN = re.compile(rf"</?(?:{_ALTERNATION})(?![\w-])(?:{_ATTRS}\s*/?>)?")

# Line-break tags emitted by models are turned into spaces/newlines instead of gluing words.
BR_PATTERN = re.compile(r"<br\s*/?>", re.IGNORECASE)

# Unrequested XML/HTML-like tags (<v>, </v>, <pathway>, <span class="...">) or broken
# closing tags (</v ). Starts with < + letter so math like "p < 0.05" or "a < b" is untouched.
EXTRA_TAG_PATTERN = re.compile(
    rf"</?[a-zA-Z][a-zA-Z0-9_-]*(?![\w-]){_ATTRS}\s*/?>|</[a-zA-Z][a-zA-Z0-9_-]*(?![\w-])"
)

# Something shaped like a pathway id (HALLMARK_FOO_BAR). Used only to count, in the trace, the ones
# that the model wrote without tags and that are not in the facts: the checks cannot see them.
ID_SHAPED_PATTERN = re.compile(rf"(?<![\w-])(?:{COLLECTION_PREFIXES})_[A-Z0-9]+(?:_[A-Z0-9]+)*(?![\w-])")
MAX_LISTED_UNTAGGED = 10

# A bare name this short is too likely to be an ordinary letter ("B", "T"): not tagged by code.
MIN_AUTOTAG_CELL_TYPE_LENGTH = 3


def tag(kind: TagKind, name: str) -> str:
    return f"<{TAG_NAMES[kind]}>{name}</{TAG_NAMES[kind]}>"


def pathway_tag(name: str) -> str:
    return tag("pathway", name)


def gene_tag(name: str) -> str:
    return tag("gene", name)


def cell_type_tag(name: str) -> str:
    return tag("cell_type", name)


@cache
def _token_pattern(kinds: tuple[TagKind, ...]) -> re.Pattern[str]:
    names = "|".join(TAG_NAMES[kind] for kind in kinds)
    return re.compile(rf"</?(?:{names})(?![\w-])(?:{_ATTRS}\s*/?>)?")


def strip_tags(text: str, kinds: Iterable[TagKind] | None = None) -> str:
    """The text without tags, for whoever must not see them (the judge).

    Only the tags of the given kinds are removed, or all of them if there are no kinds.
    """

    if kinds is None:
        return TAG_TOKEN_PATTERN.sub("", text)

    kinds = tuple(kind for kind in KINDS if kind in set(kinds))
    return _token_pattern(kinds).sub("", text) if kinds else text


def find_tags(text: str) -> list[tuple[TagKind, str]]:
    return [(_KIND_OF_TAG[m.group(1)], m.group(2)) for m in TAG_PATTERN.finditer(text)]


# ------------------------------------------------------------------ the known names

@dataclass(frozen=True)
class KnownNames:
    pathways: frozenset[str]
    genes: frozenset[str]
    cell_types: frozenset[str]

    @classmethod
    def from_facts(cls, facts: "Facts") -> "KnownNames":
        genes = {gene["gene"] for gene in facts["recurring_genes"]}
        for pathway in facts["pathways"]:
            genes.update(pathway["common_genes"] or [])

        return cls(
            pathways=frozenset(pathway["pathway_id"] for pathway in facts["pathways"]),
            genes=frozenset(genes),
            cell_types=frozenset(cell["name"] for cell in facts["cell_types"]),
        )

    def of(self, kind: TagKind) -> frozenset[str]:
        return {"pathway": self.pathways, "gene": self.genes, "cell_type": self.cell_types}[kind]


def _key(kind: TagKind, name: str) -> str:
    """What a near miss has in common with the real name."""

    text = " ".join(name.split())
    if kind == "pathway":
        return COLLECTION_PREFIX_PATTERN.sub("", text.replace(" ", "_").upper())
    if kind == "cell_type":
        # Singular or plural (Macrophage / Macrophages). Nothing fuzzier and only on cell types
        return text.casefold().removesuffix("s")
    return text.casefold()


@cache
def _near_misses(known: KnownNames, kind: TagKind) -> dict[str, frozenset[str]]:
    index: dict[str, set[str]] = defaultdict(set)
    for name in known.of(kind):
        index[_key(kind, name)].add(name)
    return {key: frozenset(names) for key, names in index.items()}


def _repair(known: KnownNames, kind: TagKind, name: str) -> str | None:
    """The one known name of this kind that the written one is a near miss of, if there is one."""

    if name in known.of(kind):
        return name
    candidates = _near_misses(known, kind).get(_key(kind, name), frozenset())
    return next(iter(candidates)) if len(candidates) == 1 else None


# ------------------------------------------------------------------ the report (the eval)

class TagReport:
    """What had to be done to the tags of the model, per kind. This is how good the model is at it.

    ok: written right. repaired: a near miss, fixed. retagged: right name, wrong kind of tag.
    untagged: a known name without tags, tagged by code. unknown: tagged, but not in the facts
    (the checks report it). malformed: empty, unclosed or stray tags that were removed.
    untagged_unknown_ids: pathway-shaped names with no tags and not in the facts. Nothing checks
    them (only trace): the model may have invented a pathway.
    """

    OUTCOMES = ("ok", "repaired", "retagged", "untagged", "unknown")

    def __init__(self) -> None:
        self.counts: Counter[tuple[str, str]] = Counter()
        self.malformed = 0
        self.extra_tags: list[str] = []
        self.untagged_unknown_ids: list[str] = []

    def add(self, kind: TagKind, outcome: str) -> None:
        self.counts[(kind, outcome)] += 1

    def summary(self) -> dict:
        def block(kinds: tuple[TagKind, ...]) -> dict:
            counts = {o: sum(self.counts[(k, o)] for k in kinds) for o in self.OUTCOMES}
            total = sum(counts.values())
            # The share of the mentions that needed no fix at all.
            return {**counts, "mentions": total, "clean_rate": round(counts["ok"] / total, 3) if total else None}

        return {
            "all": {**block(KINDS), "malformed": self.malformed},
            "extra_tags": {
                "count": len(self.extra_tags),
                "examples": sorted(set(self.extra_tags))[:MAX_LISTED_UNTAGGED],
            },
            "untagged_unknown_ids": {
                "count": len(self.untagged_unknown_ids),
                "examples": sorted(set(self.untagged_unknown_ids))[:MAX_LISTED_UNTAGGED],
            },
            **{kind: block((kind,)) for kind in KINDS},
        }


# ------------------------------------------------------------------ normalization

@cache
def _bare_name_pattern(known: KnownNames) -> tuple[re.Pattern[str] | None, dict[str, TagKind]]:
    kind_of: dict[str, TagKind] = {}
    for kind in reversed(KINDS):  # The first kind of KINDS wins a shared name.
        for name in known.of(kind):
            if kind == "cell_type" and len(name) < MIN_AUTOTAG_CELL_TYPE_LENGTH:
                continue
            kind_of[name] = kind

    if not kind_of:
        return None, kind_of

    names = sorted(kind_of, key=len, reverse=True)  # Longest first: a name that contains another is tagged whole.
    pattern = re.compile(rf"(?<![\w-])(?:{'|'.join(re.escape(n) for n in names)})(?![\w-])")
    return pattern, kind_of


def _fix_tag(
    known: KnownNames,
    kind: TagKind,
    name: str,
    report: TagReport,
    *,
    malformed: bool = False,
) -> str | None:
    """The tag as it must be, or None if the tag is empty."""

    name = " ".join(name.split())
    if not name:
        report.malformed += 1
        return None

    if malformed:
        report.malformed += 1

    if name in known.of(kind):
        report.add(kind, "repaired" if malformed else "ok")
        return tag(kind, name)

    if (fixed := _repair(known, kind, name)) is not None:
        report.add(kind, "repaired")
        return tag(kind, fixed)

    for other in KINDS:
        if other != kind and name in known.of(other):
            report.add(other, "retagged")
            return tag(other, name)

    for other in KINDS:
        if other != kind and (fixed := _repair(known, other, name)) is not None:
            report.add(other, "retagged")
            return tag(other, fixed)

    report.add(kind, "unknown")
    return tag(kind, name)


def _fix_untagged(known: KnownNames, text: str, report: TagReport) -> str:
    """The text between tags: stray/extra tags out, known bare names tagged."""

    stray = TAG_TOKEN_PATTERN.findall(text)
    report.malformed += len(stray)
    text = TAG_TOKEN_PATTERN.sub("", text)

    br_tags = BR_PATTERN.findall(text)
    if br_tags:
        report.extra_tags.extend(br_tags)
        text = BR_PATTERN.sub(" ", text)

    extra = EXTRA_TAG_PATTERN.findall(text)
    if extra:
        report.extra_tags.extend(extra)
        text = EXTRA_TAG_PATTERN.sub("", text)

    # The known ones are tagged below. Only counted: no error comes from this.
    report.untagged_unknown_ids += [
        name for name in ID_SHAPED_PATTERN.findall(text) if name not in known.pathways
    ]

    pattern, kind_of = _bare_name_pattern(known)
    if pattern is None:
        return text

    def add_tag(match: re.Match[str]) -> str:
        kind = kind_of[match.group()]
        report.add(kind, "untagged")
        return tag(kind, match.group())

    return pattern.sub(add_tag, text)


def normalize_tags(known: KnownNames, text: str, report: TagReport) -> str:
    """The text of a model, with every tag right or at least well-formed. See the module docstring."""

    parts: list[str] = []
    position = 0

    for match in _RAW_TAG_PATTERN.finditer(text):
        parts.append(_fix_untagged(known, text[position:match.start()], report))
        open_extra = match.group(2)
        close_tok = match.group(4)
        malformed = bool(open_extra) or not close_tok.endswith(">")
        parts.append(
            _fix_tag(
                known,
                _KIND_OF_TAG[match.group(1)],
                match.group(3),
                report,
                malformed=malformed,
            )
            or ""
        )
        position = match.end()

    parts.append(_fix_untagged(known, text[position:], report))
    return "".join(parts)


# ------------------------------------------------------------------ the final text

def display_tags(text: str, pathway_ids: set[str] | frozenset[str]) -> str:
    """The text for the interface: each known pathway gets its readable name and keeps its id.

    <pw>HALLMARK_X_Y</pw> -> <pw id="HALLMARK_X_Y">X y</pw>. The id is what the interface
    needs to link the pathway: the readable name cannot be turned back into it. Genes and
    cell types keep their tags, and a pathway that is not in the facts is left as it is.
    """

    def show(match: re.Match[str]) -> str:
        if match.group(1) != TAG_NAMES["pathway"] or match.group(2) not in pathway_ids:
            return match.group()
        return f'<pw id="{match.group(2)}">{pretty_pathway(match.group(2))}</pw>'

    return TAG_PATTERN.sub(show, text)


# ------------------------------------------------------------------ the whole trace

def trace_summary(reports: list[dict]) -> dict[str, float | int | None]:
    """The tag stats of a whole explanation, flat, for the tags of the trace.

    reports are the TagReport.summary() of every check, the first one for the text as the
    model wrote it. The rates of that first check are the ones that measure the model: later
    checks see texts that were already fixed, so they are only averaged.
    """

    if not reports:
        return {}

    first = reports[0]
    rates = [r["all"]["clean_rate"] for r in reports if r["all"]["clean_rate"] is not None]

    return {
        "tag_clean_rate": first["all"]["clean_rate"],
        **{f"tag_clean_rate_{kind}": first[kind]["clean_rate"] for kind in KINDS},
        "tag_clean_rate_avg": round(sum(rates) / len(rates), 3) if rates else None,
        "tag_untagged_unknown_ids": first["untagged_unknown_ids"]["count"],
        "tag_extra_tags": first.get("extra_tags", {}).get("count", 0),
        "tag_malformed": first["all"]["malformed"],
    }

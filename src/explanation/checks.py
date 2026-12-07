"""Checks of the explanation made by code, with no model."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from src.api.models.explanation_models import (
    ErrorCheck,
    ErrorSeverity,
    ExplanationError,
)
from src.explanation.excerpts import locate_excerpt
from src.explanation.facts import Facts
from src.explanation.schemas import JudgeReport
from src.explanation.sections import Section, pattern_counts, restore_pathway_aliases
from src.explanation.tags import (
    TAG_PATTERN,
    TAG_TOKEN_PATTERN,
    KnownNames,
    TagKind,
    find_tags,
    tag,
)
from src.explanation.tracing import errors_for_trace, span
from src.pathway_names import restore_collection_prefixes

NUMBER_PATTERN = re.compile(r"(?<![\w.,])-?\d+(?:[.,]\d+)?(?:e-?\d+)?(?!\w)")
LIST_PREFIX_PATTERN = re.compile(r"^\s*(?:#{1,6}\s+|[-*•]\s+|\d+[.)]\s+)")

# What a tag with a name that is not in the facts is.
UNKNOWN_CHECKS: dict[TagKind, ErrorCheck] = {
    "pathway": "unknown_pathway",
    "gene": "unknown_gene",
    "cell_type": "unknown_cell_type",
}
UNKNOWN_MESSAGES: dict[TagKind, str] = {
    "pathway": "La ruta {name} no está en los datos.",
    "gene": "El gen {name} no está en los datos.",
    "cell_type": "El tipo celular {name} no está en los datos.",
}
OMISSION_NAMES: dict[TagKind, str] = {"pathway": "la ruta", "gene": "el gen", "cell_type": "el tipo celular"}

MIN_COVERAGE = 0.9
TOP_GENES = 5  # Leaving out one of these is serious.


@dataclass(frozen=True)
class KnownContent:
    """The names and numbers the text may use."""

    names: KnownNames
    collection: str
    numbers: set[float]

    @classmethod
    def from_facts(cls, facts: Facts) -> "KnownContent":
        counts = [
            len(facts["pathways"]),
            len(facts["cell_types"]),
            *pattern_counts(facts).values(),
            *(len(pathway["cell_types"]) for pathway in facts["pathways"]),
        ]

        return cls(
            names=KnownNames.from_facts(facts),
            collection=facts["collection"],
            numbers=_collect_numbers(facts) | {float(count) for count in [0, *counts]},
        )

def check_explanation(facts: Facts, sections: dict[Section, str]) -> list[ExplanationError]:
    known = KnownContent.from_facts(facts)

    with span(
        "invented content",
        inputs={
            "known_pathways": len(known.names.pathways),
            "known_genes": len(known.names.genes),
            "known_cell_types": len(known.names.cell_types),
            "known_numbers": len(known.numbers),
            "lines_checked": sum(1 for text in sections.values() for line in text.splitlines() if line.strip()),
        },
    ) as trace:
        invented = [
            error
            for section, text in sections.items()
            for line in text.splitlines()
            if (stripped := line.strip())
            for error in _check_item(stripped, known, section)
        ]
        trace.outputs(errors_for_trace(invented))

    with span("omissions") as trace:
        omissions = _check_omissions(facts, sections)
        trace.outputs(errors_for_trace(omissions))

    return invented + omissions


def errors_from_judge(
    report: JudgeReport, sections: dict[Section, str], pathway_ids: Iterable[str] = ()
) -> list[ExplanationError]:
    """The findings of the judge, all of them.

    The excerpt is kept only if it is in the text, so the interface can mark it. A finding
    whose excerpt is not found (or has none) is still reported, without excerpt and with the
    section that the judge gave: it may be a real problem that was badly quoted. Omissions
    are always minor, because the code check decides which omissions matter.

    The judge reads the pathways without their collection prefix, so its messages say E2F_TARGETS:
    with pathway_ids the full ids are restored, which are the names that the generator and the
    interface know. (Excerpts need nothing: locate_excerpt ignores the prefixes on both sides.)
    The facts of the judge abbreviate repeated pathways as [P3] (see describe_for_judge): if it
    copies one into a message, it is replaced with the id. pathway_ids is in the order of
    facts["pathways"].
    """
    errors = []
    pathway_ids = list(pathway_ids)

    for finding in report.findings:
        finding = finding.model_copy(
            update={
                "message": restore_pathway_aliases(
                    restore_collection_prefixes(finding.message, pathway_ids), pathway_ids
                )
            }
        )
        if finding.check == "completeness":
            errors.append(_error("minor", finding.check, finding.message, None, finding.section))
            continue

        found = (
            _find_excerpt(finding.excerpt, finding.section, sections) if finding.excerpt else None
        )
        if found is not None:
            section, excerpt = found
            errors.append(_error(finding.severity, finding.check, finding.message, excerpt, section))
        else:
            errors.append(_error(finding.severity, finding.check, finding.message, None, finding.section))

    return errors


def _find_excerpt(
    excerpt: str, hint: Section | None, sections: dict[Section, str]
) -> tuple[Section, str] | None:
    """The section that has the excerpt and the excerpt as it is in its text (tags included).

    Tries an exact match across all sections first (hinted section first), then falls back
    to fuzzy matching.
    """

    order = ([hint] if hint in sections else []) + [s for s in sections if s != hint]

    for allow_fuzzy in (False, True):
        for section in order:
            if (located := locate_excerpt(sections[section], excerpt, allow_fuzzy=allow_fuzzy)) is not None:
                return section, located

    return None


def _check_item(item: str, known: KnownContent, section: Section) -> list[ExplanationError]:
    """Tagged names that are not in the facts, and numbers that are not in the facts.

    The excerpt of each error is only the tag or the number (with the word before it), not the line.
    """

    errors = []

    for kind, name in dict.fromkeys(find_tags(item)):
        if name not in known.names.of(kind):
            message = UNKNOWN_MESSAGES[kind].format(name=name)
            # The tag is written like this in the text: normalize_tags leaves it so.
            errors.append(_error("critical", UNKNOWN_CHECKS[kind], message, tag(kind, name), section))

    # The names (digits included: IL6, CD4) are gone before the numbers are looked for.
    # Strip list markers (e.g. "1. ") so numbered bullets aren't flagged as unknown numbers.
    cleaned = LIST_PREFIX_PATTERN.sub("", item).replace("\u2212", "-")
    cleaned = TAG_TOKEN_PATTERN.sub(" ", TAG_PATTERN.sub(" ", cleaned))
    if known.collection:
        cleaned = re.sub(rf"(?<![\w-]){re.escape(known.collection)}(?![\w-])", " ", cleaned)

    for number in sorted(set(NUMBER_PATTERN.findall(cleaned))):
        if float(number.replace(",", ".")) not in known.numbers:
            message = f"La cifra {number} no está en los datos."
            errors.append(_error("critical", "unknown_number", message, _number_excerpt(item, number), section))

    return errors


def _number_excerpt(item: str, number: str) -> str | None:
    """The number as it is in the line, with the word right before it ("NES 3,3"). None if it is not found.

    The names in tags are blanked out first, so the digits of IL6 or CD4 are never taken for the number.
    """

    blanked = TAG_TOKEN_PATTERN.sub(lambda m: " " * len(m.group()), TAG_PATTERN.sub(lambda m: " " * len(m.group()), item))
    sign = r"[-\u2212]" if number.startswith("-") else ""
    match = re.search(rf"(?<![\w.,]){sign}{re.escape(number.lstrip('-'))}(?!\w)", blanked)
    if match is None:
        return None

    word = re.search(r"[^\W_]+\s+$", blanked[:match.start()])
    return item[word.start() if word else match.start():match.end()]


def _check_omissions(facts: Facts, sections: dict[Section, str]) -> list[ExplanationError]:
    """Every listed pathway and recurring gene is relevant."""

    mentioned = {mark for text in sections.values() for mark in find_tags(text)}

    required: list[tuple[TagKind, str, ErrorSeverity, Section]] = [
        (
            "pathway",
            p["pathway_id"],
            "minor" if p["pattern"] == "specific" else "serious",
            "similarities" if p["pattern"] == "same" else "differences",
        )
        for p in facts["pathways"]
    ] + [
        (
            "gene",
            gene["gene"],
            "serious" if position < TOP_GENES else "minor",
            "common_genes",
        )
        for position, gene in enumerate(facts["recurring_genes"])
    ]

    missing = [entry for entry in required if (entry[0], entry[1]) not in mentioned]

    errors = [
        _error(severity, "omission", f"No se menciona {OMISSION_NAMES[kind]} {name}.", None, section)
        for kind, name, severity, section in missing
    ]

    present = len(required) - len(missing)
    if required and present / len(required) < MIN_COVERAGE:
        message = f"Solo se mencionan {present} de {len(required)} datos relevantes."
        errors.append(_error("serious", "omission", message, None))

    return errors


def _error(
    severity: ErrorSeverity,
    check: ErrorCheck,
    message: str,
    excerpt: str | None,
    section: Section | None = None,
) -> ExplanationError:
    return ExplanationError(
        severity=severity, check=check, message=message, excerpt=excerpt, section=section
    )


def _collect_numbers(value: Any) -> set[float]:
    match value:
        case bool():
            return set()
        case int() | float():
            return {float(value)}
        case dict():
            return set().union(*(_collect_numbers(item) for item in value.values()))
        case list():
            return set().union(*(_collect_numbers(item) for item in value))
        case _:
            return set()

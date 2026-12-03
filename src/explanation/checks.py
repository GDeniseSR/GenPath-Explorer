"""Checks of the explanation made by code, with no model."""

import re
from dataclasses import dataclass
from typing import Any

from src.api.models.explanation_models import (
    ErrorCheck,
    ErrorSeverity,
    ExplanationError,
)
from src.explanation.facts import Facts
from src.explanation.schemas import JudgeReport
from src.explanation.sections import Section, pattern_counts
from src.explanation.tracing import errors_for_trace, span

PATHWAY_PATTERN = re.compile(r"\b[A-Z0-9]+(?:_[A-Z0-9]+)+\b")
GENE_PATTERN = re.compile(r"(?<![\w-])[A-Z][A-Z0-9]+(?:-[A-Z0-9]+)*(?![\w-])")
NUMBER_PATTERN = re.compile(r"(?<![\w.,])-?\d+(?:[.,]\d+)?(?:e-?\d+)?(?!\w)")
LIST_PREFIX_PATTERN = re.compile(r"^\s*(?:#{1,6}\s+|[-*•]\s+|\d+[.)]\s+)")
MARKDOWN_FORMAT_PATTERN = re.compile(r"\*\*|__|`|(?<!\w)\*(?!\w)")

# Uppercase words that are not genes.
NOT_GENES = {"GSEA", "NES", "FDR", "ADN", "ARN", "KEGG", "GO"}

MIN_COVERAGE = 0.9
TOP_GENES = 5  # Leaving out one of these is serious.


@dataclass(frozen=True)
class KnownContent:
    """The names and numbers the text may use."""

    pathways: set[str]
    labels: set[str]  # Cell types and collection.
    genes: set[str]
    numbers: set[float]

    @classmethod
    def from_facts(cls, facts: Facts) -> "KnownContent":
        genes = {gene["gene"] for gene in facts["recurring_genes"]}
        for pathway in facts["pathways"]:
            genes.update(pathway["common_genes"] or [])

        counts = [
            len(facts["pathways"]),
            len(facts["cell_types"]),
            *pattern_counts(facts).values(),
            *(len(pathway["cell_types"]) for pathway in facts["pathways"]),
        ]

        return cls(
            pathways={pathway["pathway_id"] for pathway in facts["pathways"]},
            labels={facts["collection"], *(c["name"] for c in facts["cell_types"])},
            genes=genes,
            numbers=_collect_numbers(facts) | {float(count) for count in [0, *counts]},
        )

def check_explanation(facts: Facts, sections: dict[Section, str]) -> list[ExplanationError]:
    known = KnownContent.from_facts(facts)

    with span(
        "invented content",
        inputs={
            "known_pathways": len(known.pathways),
            "known_genes": len(known.genes),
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
        omissions = _check_omissions(facts, "\n".join(sections.values()))
        trace.outputs(errors_for_trace(omissions))

    return invented + omissions


def errors_from_judge(report: JudgeReport, sections: dict[Section, str]) -> list[ExplanationError]:
    """The findings of the judge, all of them.

    The excerpt is kept only if it is in the text, so the interface can mark it. A finding
    whose excerpt is not found (or has none) is still reported, without excerpt and with the
    section that the judge gave: it may be a real problem that was badly quoted. Omissions
    are always minor, because the code check decides which omissions matter.
    """
    normalized = {sec: _normalize_for_match(body) for sec, body in sections.items()}
    errors = []

    for finding in report.findings:
        if finding.check == "completeness":
            errors.append(_error("minor", finding.check, finding.message, None, finding.section))
            continue

        section = (
            _find_excerpt_section(finding.excerpt, finding.section, normalized)
            if finding.excerpt
            else None
        )
        if section is not None:
            errors.append(_error(finding.severity, finding.check, finding.message, finding.excerpt, section))
        else:
            errors.append(_error(finding.severity, finding.check, finding.message, None, finding.section))

    return errors


def _find_excerpt_section(
    excerpt: str, hint: Section | None, normalized_sections: dict[Section, str]
) -> Section | None:
    needle = _normalize_for_match(excerpt)
    order = ([hint] if hint in normalized_sections else []) + [
        s for s in normalized_sections if s != hint
    ]
    return next((s for s in order if needle in normalized_sections[s]), None)


def _check_item(item: str, known: KnownContent, section: Section) -> list[ExplanationError]:
    """Invented pathways, genes and numbers. Known ones are removed before each next search."""

    errors = []

    def report(check: ErrorCheck, message: str):
        errors.append(_error("critical", check, message, item, section))

    # Strip list markers (e.g. "1. ") so numbered bullets aren't flagged as unknown numbers.
    cleaned = LIST_PREFIX_PATTERN.sub("", item).replace("\u2212", "-")
    remaining = _remove_names(cleaned, known.pathways | known.labels)

    for name in sorted(set(PATHWAY_PATTERN.findall(remaining))):
        report("unknown_pathway", f"La ruta {name} no está en los datos.")

    remaining = _remove_names(PATHWAY_PATTERN.sub(" ", remaining), known.genes)

    for name in sorted(set(GENE_PATTERN.findall(remaining)) - NOT_GENES):
        report("unknown_gene", f"El gen {name} no está en los datos.")

    remaining = GENE_PATTERN.sub(" ", remaining)

    for number in sorted(set(NUMBER_PATTERN.findall(remaining))):
        if float(number.replace(",", ".")) not in known.numbers:
            report("unknown_number", f"La cifra {number} no está en los datos.")

    return errors


def _check_omissions(facts: Facts, text: str) -> list[ExplanationError]:
    """Every listed pathway and recurring gene is relevant."""

    required: list[tuple[str, str, ErrorSeverity, Section]] = [
        (
            "la ruta",
            p["pathway_id"],
            "minor" if p["pattern"] == "specific" else "serious",
            "similarities" if p["pattern"] == "same" else "differences",
        )
        for p in facts["pathways"]
    ] + [
        (
            "el gen",
            gene["gene"],
            "serious" if position < TOP_GENES else "minor",
            "common_genes",
        )
        for position, gene in enumerate(facts["recurring_genes"])
    ]

    missing = [entry for entry in required if not _contains_name(text, entry[1])]

    errors = [
        _error(severity, "omission", f"No se menciona {kind} {name}.", None, section)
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


def _name_pattern(name: str) -> str:
    return rf"(?<![\w-]){re.escape(name)}(?![\w-])"


def _contains_name(text: str, name: str) -> bool:
    return re.search(_name_pattern(name), text) is not None


def _remove_names(text: str, names: set[str]) -> str:
    # Longest first, so a name that contains another one is removed whole.
    for name in sorted(names, key=len, reverse=True):
        text = re.sub(_name_pattern(name), " ", text)

    return text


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


def _normalize_for_match(text: str) -> str:
    return " ".join(MARKDOWN_FORMAT_PATTERN.sub("", text).split())
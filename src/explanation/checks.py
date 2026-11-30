"""Checks of the explanation made by code, with no model."""

import re
from dataclasses import dataclass
from typing import Any

from src.api.models.explanation_models import (
    ErrorCheck,
    ErrorSeverity,
    ExplanationError,
)
from src.explanation.schemas import JudgeReport
from src.explanation.sections import Section, pattern_counts
from src.facts import Facts

PATHWAY_PATTERN = re.compile(r"\b[A-Z0-9]+(?:_[A-Z0-9]+)+\b")
GENE_PATTERN = re.compile(r"(?<![\w-])[A-Z][A-Z0-9]+(?:-[A-Z0-9]+)*(?![\w-])")
NUMBER_PATTERN = re.compile(r"(?<![\w.,])-?\d+(?:[.,]\d+)?(?:e-?\d+)?(?!\w)")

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

        counts = [len(facts["pathways"]), len(facts["cell_types"]), *pattern_counts(facts).values()]

        return cls(
            pathways={pathway["pathway_id"] for pathway in facts["pathways"]},
            labels={facts["collection"], *(c["name"] for c in facts["cell_types"])},
            genes=genes,
            numbers=_collect_numbers(facts) | {float(count) for count in [0, *counts]},
        )


def check_explanation(facts: Facts, sections: dict[Section, list[str]]) -> list[ExplanationError]:
    known = KnownContent.from_facts(facts)
    items = [item for section_items in sections.values() for item in section_items]

    invented = [error for item in items for error in _check_item(item, known)]

    return invented + _check_omissions(facts, "\n".join(items))


def errors_from_judge(report: JudgeReport, text: str) -> list[ExplanationError]:
    """The findings of the judge that can be trusted.

    A finding must quote the text. Omissions are the exception: they are always
    minor, because the code check decides which omissions matter.
    """

    normalized_text = _collapse_spaces(text)
    errors = []

    for finding in report.findings:
        if finding.check == "completeness":
            errors.append(_error("minor", finding.check, finding.message, None))
        elif finding.excerpt and _collapse_spaces(finding.excerpt) in normalized_text:
            errors.append(_error(finding.severity, finding.check, finding.message, finding.excerpt))

    return errors


def _check_item(item: str, known: KnownContent) -> list[ExplanationError]:
    """Invented pathways, genes and numbers. Known ones are removed before each next search."""

    errors = []

    def report(check: ErrorCheck, message: str):
        errors.append(_error("critical", check, message, item))

    remaining = _remove_names(item.replace("\u2212", "-"), known.pathways | known.labels)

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

    required: list[tuple[str, str, ErrorSeverity]] = [
        ("la ruta", p["pathway_id"], "minor" if p["pattern"] == "specific" else "serious")
        for p in facts["pathways"]
    ] + [
        ("el gen", gene["gene"], "serious" if position < TOP_GENES else "minor")
        for position, gene in enumerate(facts["recurring_genes"])
    ]

    missing = [entry for entry in required if not _contains_name(text, entry[1])]

    errors = [
        _error(severity, "omission", f"No se menciona {kind} {name}.", None)
        for kind, name, severity in missing
    ]

    present = len(required) - len(missing)
    if required and present / len(required) < MIN_COVERAGE:
        message = f"Solo se mencionan {present} de {len(required)} datos relevantes."
        errors.append(_error("serious", "omission", message, None))

    return errors


def _error(
    severity: ErrorSeverity, check: ErrorCheck, message: str, excerpt: str | None
) -> ExplanationError:
    return ExplanationError(severity=severity, check=check, message=message, excerpt=excerpt)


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


def _collapse_spaces(text: str) -> str:
    return " ".join(text.split())

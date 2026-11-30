"""Facts for the interpretation module (the language model that explains the results).

Everything the model is allowed to say comes from this JSON, so this is the
only place that decides what it contains and how the numbers are rounded.
"""

import math
from collections import Counter
from typing import Any, Literal, TypedDict

from src.analysis import (
    CellType,
    Pattern,
    common_genes,
    compare_all_pairs,
    find_patterns,
    find_recurring_genes,
    significant_rows_of,
)
from src.explanation import config
from src.filters import AnalysisFilters
from src.pathways import SignificanceSource

PATTERN_ORDER: dict[Pattern, int] = {
    "same": 0,
    "opposite": 1,
    "mixed": 2,
    "specific": 3,
}


class CellTypeFacts(TypedDict):
    name: str
    significance_source: SignificanceSource
    significant_pathways: int

class SimilarityFacts(TypedDict):
    cell_type_a: str
    cell_type_b: str
    concordant_pathways: int
    opposite_pathways: int
    jaccard_signed: float | None
    overlap_signed: float | None

class PathwayCellTypeFacts(TypedDict):
    name: str
    direction: Literal["enriched", "suppressed"]
    nes: float
    significance: float

class PathwayFacts(TypedDict):
    pathway_id: str
    pattern: Pattern
    cell_types: list[PathwayCellTypeFacts]
    common_genes: list[str] | None  # None when the overlap cannot be computed. Capped.
    common_gene_count: int | None  # Before the cap.
    pct_common_over_union: int | None

class RecurringGeneFacts(TypedDict):
    gene: str
    cell_type_count: int
    pathway_count: int  # All of them, also those not listed.
    appears_in: dict[str, list[str]]  # Listed pathways by cell type.

class OmittedFacts(TypedDict):
    pathways: int
    recurring_genes: int

class Facts(TypedDict):
    collection: str
    filters: dict[str, Any]  # AnalysisFilters without collection and cell_types
    cell_types: list[CellTypeFacts]
    similarity: list[SimilarityFacts]
    pathways: list[PathwayFacts]
    recurring_genes: list[RecurringGeneFacts]
    omitted: OmittedFacts  # Left out by the caps.


def is_recurring_gene(gene: dict[str, Any]) -> bool:
    return (
        gene["pathway_count"] >= config.MIN_RECURRING_PATHWAYS
        and gene["cell_type_count"] >= config.MIN_RECURRING_CELL_TYPES
    )


def pattern_strength(pattern: dict[str, Any]) -> tuple:
    """Sort key: more cell types first, then higher mean |NES|."""

    return -len(pattern["cell_types"]), -pattern["mean_abs_nes"], pattern["pathway_id"]


def take_turns_by_cell_type(patterns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The strongest specific pathway of each cell type, then the second of each, and so on."""

    seen: Counter[str] = Counter()
    turns: dict[str, int] = {}

    for pattern in sorted(patterns, key=pattern_strength):
        cell_type = pattern["cell_types"][0]["cell_type"]
        turns[pattern["pathway_id"]] = seen[cell_type]
        seen[cell_type] += 1

    return sorted(patterns, key=lambda p: (turns[p["pathway_id"]], pattern_strength(p)))


def select_patterns(
    patterns: list[dict[str, Any]],
    cell_type_names: list[str] = (),
) -> list[dict[str, Any]]:
    """At most MAX_PATHWAYS, grouped by pattern, direction, breadth, and cell type order.

    Priority when capping: different directions, then same direction, then specific ones.
    """

    def with_pattern(*names: Pattern) -> list[dict[str, Any]]:
        return [pattern for pattern in patterns if pattern["pattern"] in names]

    ranked = [
        *sorted(with_pattern("opposite", "mixed"), key=pattern_strength),
        *sorted(with_pattern("same"), key=pattern_strength),
        *take_turns_by_cell_type(with_pattern("specific")),
    ]

    selected = ranked[:config.MAX_PATHWAYS]
    cell_type_order = {name: index for index, name in enumerate(cell_type_names)}
    fallback_index = len(cell_type_order)

    def display_key(pattern: dict[str, Any]) -> tuple:
        entries = pattern["cell_types"]
        all_enriched = all(entry["nes"] > 0 for entry in entries)
        all_suppressed = all(entry["nes"] <= 0 for entry in entries)
        direction_rank = 0 if all_enriched else (1 if all_suppressed else 0)

        ordered_entries = sorted(
            entries,
            key=lambda entry: (
                0 if entry["nes"] > 0 else 1,
                cell_type_order.get(entry["cell_type"], fallback_index),
                entry["cell_type"],
            ),
        )
        cell_indices = tuple(
            cell_type_order.get(entry["cell_type"], fallback_index)
            for entry in ordered_entries
        )

        return (
            PATTERN_ORDER[pattern["pattern"]],
            direction_rank,
            -len(entries),
            cell_indices,
            -pattern["mean_abs_nes"],
            pattern["pathway_id"],
        )

    return sorted(selected, key=display_key)


def round_nes(value: float) -> float:
    return round(value, 2)


def round_similarity(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


def round_significance(value: float) -> float:
    """Two significant figures."""

    return float(f"{value:.2g}")


def round_percent(value: float | None) -> int | None:
    """To the nearest integer, halves going up."""

    return None if value is None else math.floor(value + 0.5)


def cell_type_facts(cell_types: list[CellType]) -> list[CellTypeFacts]:
    return [
        {
            "name": cell_type.name,
            "significance_source": cell_type.significance_source,
            "significant_pathways": len(cell_type.significant_rows()),
        }
        for cell_type in cell_types
    ]


def similarity_facts(cell_types: list[CellType]) -> list[SimilarityFacts]:
    return [
        {
            "cell_type_a": pair["cell_type_a"],
            "cell_type_b": pair["cell_type_b"],
            "concordant_pathways": pair["concordant_count"],
            "opposite_pathways": pair["opposite_count"],
            "jaccard_signed": round_similarity(pair["jaccard_signed"]),
            "overlap_signed": round_similarity(pair["overlap_signed"]),
        }
        for pair in compare_all_pairs(cell_types)
    ]


def pathway_facts(
    cell_types: list[CellType], patterns: list[dict[str, Any]], genes: list[dict[str, Any]]
) -> list[PathwayFacts]:
    """genes is the ranking of find_recurring_genes: common genes are listed in that order."""

    gene_ranks = {gene["gene"]: rank for rank, gene in enumerate(genes)}
    cell_type_order = {cell_type.name: index for index, cell_type in enumerate(cell_types)}
    fallback_index = len(cell_type_order)
    facts: list[PathwayFacts] = []

    for pattern in patterns:
        significant = significant_rows_of(cell_types, pattern["pathway_id"])
        common = common_genes([row for _, row in significant])
        ranked = sorted(common["intersection"], key=gene_ranks.__getitem__) if common else None

        sorted_entries = sorted(
            pattern["cell_types"],
            key=lambda entry: (
                0 if entry["nes"] > 0 else 1,
                cell_type_order.get(entry["cell_type"], fallback_index),
                entry["cell_type"],
            ),
        )

        facts.append({
            "pathway_id": pattern["pathway_id"],
            "pattern": pattern["pattern"],
            "cell_types": [
                {
                    "name": entry["cell_type"],
                    "direction": "enriched" if entry["nes"] > 0 else "suppressed",
                    "nes": round_nes(entry["nes"]),
                    "significance": round_significance(entry["significance"]),
                }
                for entry in sorted_entries
            ],
            "common_genes": None if ranked is None else ranked[:config.MAX_COMMON_GENES],
            "common_gene_count": None if ranked is None else len(ranked),
            "pct_common_over_union": round_percent(common["pct_union"]) if common else None,
        })

    return facts


def recurring_gene_facts(
    genes: list[dict[str, Any]], listed_pathways: set[str]
) -> list[RecurringGeneFacts]:
    facts: list[RecurringGeneFacts] = []

    for gene in genes:
        appears_in: dict[str, set[str]] = {}

        for appearance in gene["appearances"]:
            if appearance["pathway_id"] in listed_pathways:
                appears_in.setdefault(appearance["cell_type"], set()).add(appearance["pathway_id"])

        facts.append({
            "gene": gene["gene"],
            "cell_type_count": gene["cell_type_count"],
            "pathway_count": gene["pathway_count"],
            "appears_in": {name: sorted(ids) for name, ids in sorted(appears_in.items())},
        })

    return facts


def build_facts(filters: AnalysisFilters, cell_types: list[CellType]) -> Facts:
    patterns = find_patterns(cell_types)
    listed_patterns = select_patterns(patterns, [cell_type.name for cell_type in cell_types])
    genes = find_recurring_genes(cell_types)
    recurring_genes = [gene for gene in genes if is_recurring_gene(gene)]
    listed_genes = recurring_genes[:config.MAX_RECURRING_GENES]

    return {
        "collection": filters.collection,
        "filters": filters.model_dump(exclude={"collection", "cell_types"}),
        "cell_types": cell_type_facts(cell_types),
        "similarity": similarity_facts(cell_types),
        "pathways": pathway_facts(cell_types, listed_patterns, genes),
        "recurring_genes": recurring_gene_facts(
            listed_genes, {pattern["pathway_id"] for pattern in listed_patterns}
        ),
        "omitted": {
            "pathways": len(patterns) - len(listed_patterns),
            "recurring_genes": len(recurring_genes) - len(listed_genes),
        },
    }
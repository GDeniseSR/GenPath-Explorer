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
from src.filters import AnalysisFilters
from src.pathways import SignificanceSource

# A gene is only a fact if, in at least one cell type, it is in this many significant pathways.
MIN_PATHWAYS_IN_CELL_TYPE = 2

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
    common_genes: list[str] | None  # None when the overlap cannot be computed
    pct_common_over_union: int | None

class RecurringGeneFacts(TypedDict):
    gene: str
    cell_type_count: int
    pathway_count: int
    cell_types: list[str]
    pathways: list[str]

class Facts(TypedDict):
    collection: str
    filters: dict[str, Any]  # AnalysisFilters without collection and cell_types
    cell_types: list[CellTypeFacts]
    similarity: list[SimilarityFacts]
    pathways: list[PathwayFacts]
    recurring_genes: list[RecurringGeneFacts]


def is_relevant_gene(gene: dict[str, Any]) -> bool:
    pathways_per_cell_type = Counter(appearance["cell_type"] for appearance in gene["appearances"])
    return max(pathways_per_cell_type.values()) >= MIN_PATHWAYS_IN_CELL_TYPE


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


def pathway_facts(cell_types: list[CellType]) -> list[PathwayFacts]:
    facts: list[PathwayFacts] = []

    for pattern in find_patterns(cell_types):
        significant = significant_rows_of(cell_types, pattern["pathway_id"])
        common = common_genes([row for _, row in significant])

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
                for entry in pattern["cell_types"]
            ],
            "common_genes": common["intersection"] if common else None,
            "pct_common_over_union": round_percent(common["pct_union"]) if common else None,
        })

    return facts


def recurring_gene_facts(cell_types: list[CellType]) -> list[RecurringGeneFacts]:
    return [
        {
            "gene": gene["gene"],
            "cell_type_count": gene["cell_type_count"],
            "pathway_count": gene["pathway_count"],
            "cell_types": sorted({appearance["cell_type"] for appearance in gene["appearances"]}),
            "pathways": sorted({appearance["pathway_id"] for appearance in gene["appearances"]}),
        }
        for gene in find_recurring_genes(cell_types)
        if is_relevant_gene(gene)
    ]


def build_facts(filters: AnalysisFilters, cell_types: list[CellType]) -> Facts:
    return {
        "collection": filters.collection,
        "filters": filters.model_dump(exclude={"collection", "cell_types"}),
        "cell_types": cell_type_facts(cell_types),
        "similarity": similarity_facts(cell_types),
        "pathways": pathway_facts(cell_types),
        "recurring_genes": recurring_gene_facts(cell_types),
    }
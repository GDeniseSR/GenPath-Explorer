from typing import Literal

from pydantic import BaseModel, Field, field_validator

from src.pathways import StoredPathway

# Small margin so a value equal to the limit still passes.
P_VALUE_MARGIN = 1e-12


class PathwayFilters(BaseModel):
    # Every filter is optional: one that is not sent does not restrict anything.
    max_significance_value: float | None = Field(None, ge=0.001, le=0.25)
    min_abs_enrichment_score: float = Field(0, ge=0, le=3)
    direction: Literal["all", "up", "down"] = "all"
    name_query: str = ""


class CountFilters(PathwayFilters):
    # Only the files of this collection count.
    collection: str | None = None


class CollectionFilters(PathwayFilters):
    collection: str

    # The analysis always has a limit, 0.05 unless the page sends another one.
    max_significance_value: float | None = Field(0.05, ge=0.001, le=0.25)


class AnalysisFilters(CollectionFilters):
    cell_types: list[str] = Field(min_length=1)

    @field_validator("cell_types")
    @classmethod
    def cell_types_must_be_different(cls, cell_types: list[str]) -> list[str]:
        if len(set(cell_types)) != len(cell_types):
            raise ValueError("Cell types must not be repeated.")
        return cell_types


class ComparisonFilters(AnalysisFilters):
    cell_types: list[str] = Field(min_length=2)


def matches_name(pathway_id: str, name_query: str) -> bool:
    """Not case sensitive. Also matches the name with spaces instead of "_"."""

    query = name_query.strip().lower()
    if not query:
        return True

    name = pathway_id.lower()
    return query in name or query in name.replace("_", " ")


def get_significance(pathway: StoredPathway) -> float:
    """The value used to decide if a pathway is significant: the column its file uses.

    The pathway needs the "significance_source" of its file (padj, qvalue or pvalue).
    """

    return pathway[pathway["significance_source"]]


def is_significant(pathway: StoredPathway, filters: PathwayFilters) -> bool:
    """Checks the p-value, the |NES| and the direction. The name is not checked."""

    nes = pathway["nes"]

    if nes == 0:
        return False

    if abs(nes) < filters.min_abs_enrichment_score:
        return False

    if (filters.direction == "up" and nes <= 0) or (filters.direction == "down" and nes >= 0):
        return False

    if filters.max_significance_value is None:
        return True

    return get_significance(pathway) <= filters.max_significance_value + P_VALUE_MARGIN


def passes_filters(pathway: StoredPathway, filters: PathwayFilters) -> bool:
    return matches_name(pathway["pathway_id"], filters.name_query) and is_significant(pathway, filters)
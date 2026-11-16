from typing import Literal, TypedDict

SignificanceSource = Literal["padj", "qvalue", "pvalue"]


class Pathway(TypedDict):
    """A pathway as read from a file."""

    pathway_id: str
    size: int | None
    es: float | None
    nes: float
    pvalue: float | None
    padj: float | None
    qvalue: float | None
    rank: int | None
    genes: list[str]


class StoredPathway(Pathway):
    """A pathway as read from the database, with the data of its file."""

    file_id: int
    cell_type: str
    significance_source: SignificanceSource


class AnalysisRow(StoredPathway):
    """A stored pathway with the values added when loading the analysis."""

    significance: float  # The value of the column in significance_source.
    significant: bool
    n_genes: int
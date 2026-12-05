from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, model_validator

from src.analysis import Pattern
from src.filters import AnalysisFilters, CollectionFilters
from src.pathways import SignificanceSource

# ------------------------------------------------------------------ requests

class PairRequest(CollectionFilters):
    cell_type_a: str
    cell_type_b: str

    @model_validator(mode="after")
    def cell_types_must_be_different(self) -> "PairRequest":
        if self.cell_type_a == self.cell_type_b:
            raise ValueError("Choose two different cell types.")
        return self


class PathwayRequest(AnalysisFilters):
    # The name query is ignored: the pathway is chosen by its id.
    pathway_id: str


# ----------------------------------------------------------------- shared

class RowOut(BaseModel):
    pathway_id: str
    size: int | None
    es: float | None
    nes: float
    pvalue: float | None
    padj: float | None
    qvalue: float | None
    rank: int | None
    significance: float  # The value of the file's significance_source.
    significant: bool
    n_genes: int


class RowWithGenesOut(RowOut):
    genes: list[str]


class SimilarityOut(BaseModel):
    cell_type_a: str
    cell_type_b: str
    significant_a: int
    significant_b: int
    concordant_count: int
    opposite_count: int
    jaccard_signed: float | None
    overlap_signed: float | None


class GeneOverlapOut(BaseModel):
    intersection: list[str]
    n_genes_a: int
    n_genes_b: int
    pct_union: float | None
    pct_smaller: float | None


# ---------------------------------------------------------------- overview

class CellTypeOut(BaseModel):
    cell_type: str
    file_id: int
    filename: str | None
    significance_source: SignificanceSource
    significant_count: int
    rows: list[RowOut]


class PatternCellTypeOut(BaseModel):
    cell_type: str
    nes: float
    significance: float


class PatternOut(BaseModel):
    pathway_id: str
    pattern: Pattern
    mean_abs_nes: float
    cell_types: list[PatternCellTypeOut]  # Only where the pathway is significant.


class AnalysisResponse(BaseModel):
    data_version: int
    cell_types: list[CellTypeOut]
    patterns: list[PatternOut]
    similarities: list[SimilarityOut]


# -------------------------------------------------------------------- pair

class SharedPathwayOut(BaseModel):
    pathway_id: str
    nes_a: float
    nes_b: float
    significance_a: float
    significance_b: float
    gene_overlap: GeneOverlapOut


class PairResponse(BaseModel):
    data_version: int
    similarity: SimilarityOut
    concordant: list[SharedPathwayOut]
    opposite: list[SharedPathwayOut]
    only_a: list[str]
    only_b: list[str]


# ----------------------------------------------------------------- pathway

class PathwayCellTypeOut(BaseModel):
    cell_type: str
    row: RowWithGenesOut | None  # None: the pathway is not in the table of this cell type.


class CommonGenesOut(BaseModel):
    intersection: list[str]
    gene_counts: dict[str, int]  # For each gene, in how many significant cell types it is.
    union_size: int
    pct_union: float


class PairOverlapOut(GeneOverlapOut):
    cell_type_a: str
    cell_type_b: str
    same_direction: bool


class PathwayResponse(BaseModel):
    data_version: int
    pathway_id: str
    pattern: Pattern | None  # None: not significant in any cell type.
    cell_types: list[PathwayCellTypeOut]
    common_genes: CommonGenesOut | None
    pair_overlaps: list[PairOverlapOut]


# ------------------------------------------------------------------- genes

class GeneAppearanceOut(BaseModel):
    pathway_id: str
    cell_type: str
    nes: float


class RecurringGeneOut(BaseModel):
    gene: str
    cell_type_count: int
    pathway_count: int
    appearances: list[GeneAppearanceOut]

class GenesRequest(AnalysisFilters):
    # Only genes that appear in at least this many cell types. 1 returns all of them.
    min_cell_types: int = Field(1, ge=1)

class GenesResponse(BaseModel):
    data_version: int
    genes: list[RecurringGeneOut]


class GeneAppearancesRequest(AnalysisFilters):
    # The name query is ignored: the gene is chosen directly.
    gene: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class GeneDetailAppearanceOut(GeneAppearanceOut):
    significance: float
    significant: bool


class GeneAnnotationOut(BaseModel):
    symbol: str
    name: str | None = None
    aliases: list[str] = []
    prev_symbols: list[str] = []
    locus_group: str | None = None
    entrez_id: str | None = None
    ensembl_id: str | None = None


class GeneAppearancesResponse(BaseModel):
    data_version: int
    gene: str
    annotation: GeneAnnotationOut | None
    cell_type_count: int
    pathway_count: int
    appearances: list[GeneDetailAppearanceOut]


class PrettifyPathwaysRequest(BaseModel):
    pathway_ids: list[str]


class PrettifyPathwaysResponse(BaseModel):
    names: dict[str, str] # map from original pathway id to prettified version
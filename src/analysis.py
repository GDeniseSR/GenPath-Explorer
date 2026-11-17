"""Comparison of GSEA results between cell types.

The functions only use the values already calculated in the files. They never
recalculate a p-value, a q-value or a NES.
"""

from collections import Counter
from dataclasses import dataclass
from itertools import combinations
from typing import Any, Literal

from src.database import Database
from src.filters import PathwayFilters, get_significance, is_significant, matches_name
from src.pathways import AnalysisRow, SignificanceSource

Pattern = Literal["same", "opposite", "mixed", "specific"]

class UnknownCellTypes(ValueError):
    def __init__(self, names: list[str]):
        super().__init__(f"Cell types not found: {names}")
        self.names = names


@dataclass
class CellType:
    name: str
    file_id: int
    filename: str | None
    significance_source: SignificanceSource
    rows: dict[str, AnalysisRow]  # By pathway id.

    def significant_rows(self) -> dict[str, AnalysisRow]:
        return {pathway_id: row for pathway_id, row in self.rows.items() if row["significant"]}


# ------------------------------------------------------------------ loading

def load_cell_types(
    database: Database,
    dataset_id: int,
    collection: str,
    names: list[str],
    filters: PathwayFilters,
) -> list[CellType]:
    """The cell types asked for, in that order, with the rows of their current file.

    Rows whose name does not match the name query are left out.
    Raises UnknownCellTypes if one of them has no file in the collection.
    """

    files = {file["cell_type"]: file for file in database.get_current_files(dataset_id, collection)}

    unknown_names = [name for name in names if name not in files]
    if unknown_names:
        raise UnknownCellTypes(unknown_names)

    rows_by_file: dict[int, dict[str, AnalysisRow]] = {files[name]["file_id"]: {} for name in names}

    for pathway in database.get_pathways(list(rows_by_file)):
        if not matches_name(pathway["pathway_id"], filters.name_query):
            continue

        row: AnalysisRow = {
            **pathway,
            "significance": get_significance(pathway),
            "significant": is_significant(pathway, filters),
            "n_genes": len(pathway["genes"]),
        }
        rows_by_file[row["file_id"]][row["pathway_id"]] = row

    return [
        CellType(
            name=name,
            file_id=files[name]["file_id"],
            filename=files[name]["filename"],
            significance_source=files[name]["significance_source"],
            rows=rows_by_file[files[name]["file_id"]],
        )
        for name in names
    ]


# ----------------------------------------------------------------- patterns

def classify_pattern(nes_values: list[float]) -> Pattern:
    """The pattern of a pathway, from the NES of the cell types where it is significant.

    same:     2 or more cell types, all with the same sign.
    opposite: exactly 2 cell types, with different signs.
    mixed:    3 or more cell types, with both signs.
    specific: 1 cell type.
    """

    if len(nes_values) == 1:
        return "specific"

    enriched_count = sum(nes > 0 for nes in nes_values)

    if enriched_count in (0, len(nes_values)):
        return "same"

    return "opposite" if len(nes_values) == 2 else "mixed"


def significant_rows_of(cell_types: list[CellType], pathway_id: str) -> list[tuple[str, AnalysisRow]]:
    """(cell type name, row) of the cell types where the pathway is significant."""

    return [
        (cell_type.name, cell_type.rows[pathway_id])
        for cell_type in cell_types
        if pathway_id in cell_type.rows and cell_type.rows[pathway_id]["significant"]
    ]


def find_patterns(cell_types: list[CellType]) -> list[dict[str, Any]]:
    """Every pathway that is significant in at least one cell type, ordered by pathway id."""

    pathway_ids = sorted({
        pathway_id
        for cell_type in cell_types
        for pathway_id in cell_type.significant_rows()
    })

    patterns = []

    for pathway_id in pathway_ids:
        significant = significant_rows_of(cell_types, pathway_id)
        nes_values = [row["nes"] for _, row in significant]

        patterns.append({
            "pathway_id": pathway_id,
            "pattern": classify_pattern(nes_values),
            "mean_abs_nes": sum(abs(nes) for nes in nes_values) / len(nes_values),
            "cell_types": [
                {"cell_type": name, "nes": row["nes"], "significance": row["significance"]}
                for name, row in significant
            ],
        })

    return patterns


# -------------------------------------------------------------- similarity

def compare_pair(cell_a: CellType, cell_b: CellType) -> dict[str, Any]:
    """Compare the significant pathways of two cell types.

    Concordant: significant in both, with the same sign of NES.
    Opposite: significant in both, with different signs.
    The metrics are None when one of the cell types has no significant pathways.
    """

    rows_a = cell_a.significant_rows()
    rows_b = cell_b.significant_rows()

    concordant = []
    opposite = []

    for pathway_id, row_a in rows_a.items():
        row_b = rows_b.get(pathway_id)

        if row_b is None:
            continue

        same_sign = (row_a["nes"] > 0) == (row_b["nes"] > 0)
        (concordant if same_sign else opposite).append(pathway_id)

    count_a = len(rows_a)
    count_b = len(rows_b)
    both_have_pathways = count_a > 0 and count_b > 0

    return {
        "cell_type_a": cell_a.name,
        "cell_type_b": cell_b.name,
        "significant_a": count_a,
        "significant_b": count_b,
        "concordant_count": len(concordant),
        "opposite_count": len(opposite),
        "concordant_pathways": sorted(concordant),
        "opposite_pathways": sorted(opposite),
        "only_a_pathways": sorted(set(rows_a) - set(rows_b)),
        "only_b_pathways": sorted(set(rows_b) - set(rows_a)),
        "jaccard_signed": (
            len(concordant) / (count_a + count_b - len(concordant)) if both_have_pathways else None
        ),
        "overlap_signed": (
            len(concordant) / min(count_a, count_b) if both_have_pathways else None
        ),
    }


def compare_all_pairs(cell_types: list[CellType]) -> list[dict[str, Any]]:
    return [compare_pair(cell_a, cell_b) for cell_a, cell_b in combinations(cell_types, 2)]


# -------------------------------------------------------------------- genes

def overlap_pair(genes_a: list[str], genes_b: list[str]) -> dict[str, Any]:
    """Genes shared by two core enrichment lists. The percentages are descriptive.

    pct_union is over all the different genes, pct_smaller over the smaller
    list. They are None when there are no genes to divide by.
    """

    set_a = set(genes_a)
    set_b = set(genes_b)

    intersection = sorted(set_a & set_b)
    union_size = len(set_a | set_b)
    smaller_size = min(len(set_a), len(set_b))

    return {
        "intersection": intersection,
        "n_genes_a": len(set_a),
        "n_genes_b": len(set_b),
        "pct_union": len(intersection) / union_size * 100 if union_size else None,
        "pct_smaller": len(intersection) / smaller_size * 100 if smaller_size else None,
    }


def common_genes(rows: list[AnalysisRow]) -> dict[str, Any] | None:
    """Genes shared by all the rows of a pathway (one per cell type where it is significant).

    None if there are fewer than 2 rows or one of them has no genes, because
    then there is nothing to compare. gene_counts has, for every gene, in how
    many of the rows it appears.
    """

    if len(rows) < 2 or any(not row["genes"] for row in rows):
        return None

    gene_counts = Counter(gene for row in rows for gene in set(row["genes"]))
    intersection = sorted(gene for gene, count in gene_counts.items() if count == len(rows))

    return {
        "intersection": intersection,
        "gene_counts": dict(sorted(gene_counts.items())),
        "union_size": len(gene_counts),
        "pct_union": len(intersection) / len(gene_counts) * 100,
    }


def overlap_between_cell_types(significant: list[tuple[str, AnalysisRow]]) -> list[dict[str, Any]]:
    """The gene overlap of every pair of cell types where a pathway is significant."""

    return [
        {
            "cell_type_a": name_a,
            "cell_type_b": name_b,
            "same_direction": (row_a["nes"] > 0) == (row_b["nes"] > 0),
            **overlap_pair(row_a["genes"], row_b["genes"]),
        }
        for (name_a, row_a), (name_b, row_b) in combinations(significant, 2)
    ]


def find_gene_appearances(cell_types: list[CellType], gene: str) -> list[dict[str, Any]]:
    """Every pathway in the cell types where `gene` is in the core enrichment.

    Includes both significant and non-significant rows. Ordered with
    significant rows first, then by significance (smallest first), then
    pathway id and cell type.
    """

    appearances = [
        {
            "pathway_id": pathway_id,
            "cell_type": cell_type.name,
            "nes": row["nes"],
            "significance": row["significance"],
            "significant": row["significant"],
        }
        for cell_type in cell_types
        for pathway_id, row in cell_type.rows.items()
        if gene in row["genes"]
    ]

    appearances.sort(
        key=lambda a: (not a["significant"], a["significance"], a["pathway_id"], a["cell_type"])
    )

    return appearances

def find_recurring_genes(cell_types: list[CellType]) -> list[dict[str, Any]]:
    """Genes of the core enrichment of the significant pathways.

    For each gene: in how many different cell types and pathways it appears,
    and where. Ordered by cell types (more first), then pathways, then name.
    """

    appearances_by_gene: dict[str, list[dict[str, Any]]] = {}

    for cell_type in cell_types:
        for pathway_id, row in sorted(cell_type.significant_rows().items()):
            for gene in row["genes"]:
                appearances_by_gene.setdefault(gene, []).append({
                    "pathway_id": pathway_id,
                    "cell_type": cell_type.name,
                    "nes": row["nes"],
                })

    genes = [
        {
            "gene": gene,
            "cell_type_count": len({appearance["cell_type"] for appearance in appearances}),
            "pathway_count": len({appearance["pathway_id"] for appearance in appearances}),
            "appearances": appearances,
        }
        for gene, appearances in appearances_by_gene.items()
    ]

    genes.sort(key=lambda gene: (-gene["cell_type_count"], -gene["pathway_count"], gene["gene"]))

    return genes
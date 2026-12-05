from typing import Any

from fastapi import APIRouter, HTTPException, Request

from src.analysis import (
    CellType,
    classify_pattern,
    common_genes,
    compare_all_pairs,
    compare_pair,
    find_gene_appearances,
    find_patterns,
    find_recurring_genes,
    overlap_between_cell_types,
    overlap_pair,
    significant_rows_of,
)
from src.api.loading import load_for_request
from src.api.models.analysis_models import (
    AnalysisResponse,
    GeneAppearancesRequest,
    GeneAppearancesResponse,
    GenesRequest,
    GenesResponse,
    PairRequest,
    PairResponse,
    PathwayRequest,
    PathwayResponse,
    PrettifyPathwaysRequest,
    PrettifyPathwaysResponse,
)
from src.app_context import AppContext
from src.filters import AnalysisFilters
from src.pathway_names import pretty_pathway

router = APIRouter(tags=["analysis"])


def shared_pathways(cell_a: CellType, cell_b: CellType, pathway_ids: list[str]) -> list[dict[str, Any]]:
    return [
        {
            "pathway_id": pathway_id,
            "nes_a": cell_a.rows[pathway_id]["nes"],
            "nes_b": cell_b.rows[pathway_id]["nes"],
            "significance_a": cell_a.rows[pathway_id]["significance"],
            "significance_b": cell_b.rows[pathway_id]["significance"],
            "gene_overlap": overlap_pair(
                cell_a.rows[pathway_id]["genes"], cell_b.rows[pathway_id]["genes"]
            ),
        }
        for pathway_id in pathway_ids
    ]


@router.post("/dataset/{dataset_id}/analysis")
def get_analysis(request: Request, dataset_id: int, filters: AnalysisFilters) -> AnalysisResponse:
    """Rows, pattern of each significant pathway and similarity between all pairs."""

    data_version, cell_types = load_for_request(
        request, dataset_id, filters.collection, filters.cell_types, filters
    )

    return {
        "data_version": data_version,
        "cell_types": [
            {
                "cell_type": cell_type.name,
                "file_id": cell_type.file_id,
                "filename": cell_type.filename,
                "significance_source": cell_type.significance_source,
                "significant_count": len(cell_type.significant_rows()),
                "rows": list(cell_type.rows.values()),
            }
            for cell_type in cell_types
        ],
        "patterns": find_patterns(cell_types),
        "similarities": compare_all_pairs(cell_types),
    }


@router.post("/dataset/{dataset_id}/analysis/pair")
def get_pair(request: Request, dataset_id: int, data: PairRequest) -> PairResponse:
    """Comparison of two cell types, with the genes shared in their common pathways."""

    data_version, (cell_a, cell_b) = load_for_request(
        request, dataset_id, data.collection, [data.cell_type_a, data.cell_type_b], data
    )

    comparison = compare_pair(cell_a, cell_b)

    return {
        "data_version": data_version,
        "similarity": comparison,
        "concordant": shared_pathways(cell_a, cell_b, comparison["concordant_pathways"]),
        "opposite": shared_pathways(cell_a, cell_b, comparison["opposite_pathways"]),
        "only_a": comparison["only_a_pathways"],
        "only_b": comparison["only_b_pathways"],
    }


@router.post("/dataset/{dataset_id}/analysis/pathway")
def get_pathway(request: Request, dataset_id: int, data: PathwayRequest) -> PathwayResponse:
    """One pathway in every selected cell type, with its common genes."""

    # The name query would hide the chosen pathway if it does not match.
    data_version, cell_types = load_for_request(
        request, dataset_id, data.collection, data.cell_types,
        data.model_copy(update={"name_query": ""})
    )

    if not any(data.pathway_id in cell_type.rows for cell_type in cell_types):
        raise HTTPException(
            status_code=404,
            detail=f"Pathway {data.pathway_id} not found in the selected cell types."
        )

    significant = significant_rows_of(cell_types, data.pathway_id)

    return {
        "data_version": data_version,
        "pathway_id": data.pathway_id,
        "pattern": classify_pattern([row["nes"] for _, row in significant]) if significant else None,
        "cell_types": [
            {"cell_type": cell_type.name, "row": cell_type.rows.get(data.pathway_id)}
            for cell_type in cell_types
        ],
        "common_genes": common_genes([row for _, row in significant]),
        "pair_overlaps": overlap_between_cell_types(significant),
    }


@router.post("/dataset/{dataset_id}/analysis/gene-appearances")
def get_gene_appearances(request: Request, dataset_id: int, data: GeneAppearancesRequest) -> GeneAppearancesResponse:
    """One gene in every selected cell type, across significant and non-significant pathways."""

    # The name query would hide non-matching pathways where the gene also appears.
    data_version, cell_types = load_for_request(
        request, dataset_id, data.collection, data.cell_types,
        data.model_copy(update={"name_query": ""})
    )

    appearances = find_gene_appearances(cell_types, data.gene)

    if not appearances:
        raise HTTPException(
            status_code=404,
            detail=f"Gene '{data.gene}' not found in the selected cell types."
        )

    context: AppContext = request.app.state.context

    return {
        "data_version": data_version,
        "gene": data.gene,
        "annotation": context.gene_annotations.get(data.gene),
        "cell_type_count": len({a["cell_type"] for a in appearances}),
        "pathway_count": len({a["pathway_id"] for a in appearances}),
        "appearances": appearances,
    }


@router.post("/dataset/{dataset_id}/analysis/genes")
def get_recurring_genes(request: Request, dataset_id: int, data: GenesRequest) -> GenesResponse:
    """Genes of the significant pathways, by number of cell types and pathways."""

    data_version, cell_types = load_for_request(
        request, dataset_id, data.collection, data.cell_types, filters=data
    )

    genes = [
        gene for gene in find_recurring_genes(cell_types)
        if gene["cell_type_count"] >= data.min_cell_types
    ]

    return {"data_version": data_version, "genes": genes}


@router.post("/pathways/pretty")
def prettify_pathway_ids(data: PrettifyPathwaysRequest) -> PrettifyPathwaysResponse:
    """Return readable names for the given pathway IDs."""

    return {
        "names": {
            pathway_id: pretty_pathway(pathway_id)
            for pathway_id in dict.fromkeys(data.pathway_ids)
        }
    }
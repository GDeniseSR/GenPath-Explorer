
from fastapi import HTTPException, Request

from src.analysis import (
    CellType,
    UnknownCellTypes,
    load_cell_types,
)
from src.database import Database
from src.filters import PathwayFilters


def load_for_request(
    request: Request,
    dataset_id: int,
    collection: str,
    names: list[str],
    filters: PathwayFilters,
) -> tuple[int, list[CellType]]:
    """The data version of the dataset and the cell types asked for."""

    database: Database = request.app.state.context.database

    dataset = database.get_dataset(dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail=f"Dataset {dataset_id} not found.")

    try:
        cell_types = load_cell_types(database, dataset_id, collection, names, filters)
    except UnknownCellTypes as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Cell types without a file in the collection '{collection}': {exc.names}."
        )

    return dataset["data_version"], cell_types
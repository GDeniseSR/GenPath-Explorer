import logging
import time
from collections import Counter
from datetime import datetime
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from pydantic import WithJsonSchema

from src.api.models.data_models import (
    AddFilesResponse,
    DatasetDetailResponse,
    DatasetsResponse,
    DatasetUpdateResponse,
    DeleteFileResponse,
    FileUpdateResponse,
    FilterPresetsResponse,
    ImportFields,
    ImportResponse,
    MessageResponse,
    Preferences,
    PresetName,
    UpdateDataset,
    UpdateFile,
)
from src.app_context import AppContext
from src.database import Database
from src.file_processing import (
    COLUMN_ALIASES,
    process_file,
)
from src.filters import CountFilters, PathwayFilters, passes_filters
from src.read_files import raw_rows_to_table, read_file, table_to_raw_rows

router = APIRouter(tags=["data"])

logger = logging.getLogger(__name__)

BinaryUploadFile = Annotated[
    UploadFile,
    WithJsonSchema({"type": "string", "format": "binary"}),
]

def import_files_into_dataset(
    database: Database,
    dataset_id: int,
    files: list[BinaryUploadFile],
) -> list[dict[str, Any]]:
    """Read and save each file. Problems are returned per file, they never stop the others.

    A file that cannot be read at all has file_id None because nothing is saved.
    Files that are read but have errors are saved, so their mapping can be fixed.
    """

    results = []

    for file in files:
        file_name = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
        started = time.monotonic()

        try:
            table = read_file(file.file, file_name)
            information = process_file(file_name, table)
            file_id = database.save_file(dataset_id, file_name, information, table_to_raw_rows(table))
        except Exception as exc:
            logger.exception("Could not import %s into dataset %s.", file_name, dataset_id)
            results.append({
                "file_id": None,
                "filename": file_name,
                "status": "error",
                "error": {"code": "read_error", "params": {"reason": str(exc)}},
            })
            continue

        # Only the codes of the messages: the contents of the file are never logged.
        logger.info(
            "Imported %s into dataset %s as file %s: status %s, %d rows read, %d pathways, "
            "error %s, warnings %s (%.1f s).",
            file_name,
            dataset_id,
            file_id,
            information["status"],
            information["rows_read"],
            len(information["pathways"]),
            information["error"]["code"] if information["error"] else None,
            [warning["code"] for warning in information["warnings"]],
            time.monotonic() - started,
        )
        results.append(database.get_file(file_id, include_raw_rows=False))

    return results


def count_significant_pathways(
    database: Database,
    dataset_id: int,
    filters: CountFilters,
) -> dict[int, int]:
    """Pathways that pass the filters, per file id. Files with none are not included.

    Only current files count: the newest file without errors of each cell type and
    collection. Without a collection, the current files of every collection are used;
    with one, only those of that collection. Replaced files and files with errors
    are never counted, so they always get 0.
    """

    if filters.collection is None:
        files = [file for file in database.get_files(dataset_id) if file["is_current"]]
    else:
        files = database.get_current_files(dataset_id, filters.collection)

    pathways = database.get_pathways([file["file_id"] for file in files], include_genes=False)

    return dict(Counter(pathway["file_id"] for pathway in pathways if passes_filters(pathway, filters)))


@router.post("/import")
def import_files(
    request: Request,
    data: Annotated[ImportFields, Form()],
    files: Annotated[list[BinaryUploadFile], File(min_length=1, max_length=80)],
) -> ImportResponse:
    """Create a dataset from the uploaded files."""

    database: Database = request.app.state.context.database

    name = data.dataset_name.strip() or f"Dataset {datetime.now():%Y-%m-%d %H:%M}"
    dataset_id = database.create_dataset(name, data.dataset_description)

    logger.info("Importing %d file(s) into the new dataset %s.", len(files), dataset_id)
    results = import_files_into_dataset(database, dataset_id, files)

    # Nothing could be read, so there is no reason to keep an empty dataset.
    if all(result["file_id"] is None for result in results):
        logger.warning("No file of the import could be read: the new dataset %s is removed.", dataset_id)
        database.delete_dataset(dataset_id)
        return {"dataset_id": None, "data_version": None, "files": results}

    return {
        "dataset_id": dataset_id,
        "data_version": database.get_dataset(dataset_id)["data_version"],
        "files": results,
    }


@router.post("/dataset/{dataset_id}/files")
def add_files(
    request: Request,
    dataset_id: int,
    files: Annotated[list[BinaryUploadFile], File(min_length=1, max_length=80)],
) -> AddFilesResponse:
    """Add files to an existing dataset."""

    database: Database = request.app.state.context.database

    if database.get_dataset(dataset_id) is None:
        raise HTTPException(status_code=404, detail=f"Dataset {dataset_id} not found.")

    logger.info("Adding %d file(s) to dataset %s.", len(files), dataset_id)
    results = import_files_into_dataset(database, dataset_id, files)

    return {
        "dataset_id": dataset_id,
        "data_version": database.get_dataset(dataset_id)["data_version"],
        "files": results,
    }


@router.get("/datasets")
def get_datasets(request: Request) -> DatasetsResponse:
    context: AppContext = request.app.state.context
    return {"datasets": context.database.get_datasets()}


@router.get("/dataset/{dataset_id}")
def get_dataset(
    request: Request,
    dataset_id: int,
    filters: Annotated[CountFilters, Query()],
) -> DatasetDetailResponse:
    """A dataset with its files. Each file has significant_count for the filters sent."""

    database: Database = request.app.state.context.database

    dataset = database.get_dataset(dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail=f"Dataset {dataset_id} not found.")

    counts = count_significant_pathways(database, dataset_id, filters)

    files = database.get_files(dataset_id)
    for file in files:
        file["significant_count"] = counts.get(file["file_id"], 0)

    return {"dataset": dataset, "files": files}


@router.put("/dataset/{dataset_id}")
def update_dataset(request: Request, dataset_id: int, data: UpdateDataset) -> DatasetUpdateResponse:
    database: Database = request.app.state.context.database

    dataset = database.get_dataset(dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail=f"Dataset {dataset_id} not found.")

    name = data.dataset_name if data.dataset_name is not None else dataset["name"]
    description = (
        data.dataset_description
        if data.dataset_description is not None
        else dataset["description"]
    )

    database.update_dataset(dataset_id, name, description)

    return {"dataset": database.get_dataset(dataset_id)}


@router.delete("/dataset/{dataset_id}")
def remove_dataset(request: Request, dataset_id: int) -> MessageResponse:
    database: Database = request.app.state.context.database

    if not database.delete_dataset(dataset_id):
        raise HTTPException(status_code=404, detail=f"Dataset {dataset_id} not found.")

    return {"message": "Dataset deleted successfully."}


@router.delete("/datasets")
def clear_datasets(request: Request) -> MessageResponse:
    database: Database = request.app.state.context.database
    deleted = database.delete_datasets()
    return {"message": f"Deleted {deleted} dataset(s)."}


@router.put("/file/{file_id}")
def update_file(request: Request, file_id: int, data: UpdateFile) -> FileUpdateResponse:
    """Change the cell type, the collection, the column mapping and/or the significance column.

    Returns the updated file and the new data version, so the page can redraw.
    """

    database: Database = request.app.state.context.database

    file = database.get_file(file_id)
    if file is None:
        raise HTTPException(status_code=404, detail=f"File {file_id} not found.")

    if data.column_mapping is not None or data.significance_source is not None:
        column_mapping = file["column_mapping"]

        if data.column_mapping is not None:
            # An empty text means "no column", the same as None.
            column_mapping = {field: column or None for field, column in data.column_mapping.items()}

            unknown_fields = [field for field in column_mapping if field not in COLUMN_ALIASES]
            unknown_columns = [
                column for column in column_mapping.values()
                if column is not None and column not in file["headers"]
            ]

            if unknown_fields or unknown_columns:
                raise HTTPException(
                    status_code=422,
                    detail=f"Unknown fields: {unknown_fields}. Unknown columns: {unknown_columns}."
                )

        # Not sent: keep the current choice. "auto": back to the automatic choice.
        chosen_source = file["chosen_significance_source"]

        if data.significance_source == "auto":
            chosen_source = None
        elif data.significance_source is not None:
            chosen_source = data.significance_source

            if not column_mapping.get(chosen_source):
                raise HTTPException(
                    status_code=422,
                    detail=f"The file has no column mapped to {chosen_source}."
                )

        table = raw_rows_to_table(file["headers"], file["raw_rows"])
        information = process_file(file["filename"], table, column_mapping, chosen_source)
        database.update_file_processing(file_id, information, chosen_source)
        logger.info(
            "File %s processed again with the chosen columns: status %s, %d pathways, "
            "significance column %s.",
            file_id,
            information["status"],
            len(information["pathways"]),
            information["significance_source"],
        )

    if data.cell_type is not None or data.collection is not None:
        logger.info(
            "File %s: cell type %r, collection %r.", file_id, data.cell_type, data.collection
        )
        current = database.get_file(file_id, include_raw_rows=False)
        database.update_file(
            file_id,
            data.cell_type if data.cell_type is not None else current["cell_type"],
            data.collection if data.collection is not None else current["collection"],
        )

    updated_file = database.get_file(file_id, include_raw_rows=False)

    return {
        "file": updated_file,
        "data_version": database.get_dataset(updated_file["dataset_id"])["data_version"],
    }


@router.delete("/file/{file_id}")
def remove_file(request: Request, file_id: int) -> DeleteFileResponse:
    database: Database = request.app.state.context.database

    file = database.get_file(file_id, include_raw_rows=False)
    if file is None:
        raise HTTPException(status_code=404, detail=f"File {file_id} not found.")

    database.delete_file(file_id)
    logger.info("Deleted file %s of dataset %s.", file_id, file["dataset_id"])

    return {"data_version": database.get_dataset(file["dataset_id"])["data_version"]}


@router.get("/preferences")
def get_preferences(request: Request) -> Preferences:
    database: Database = request.app.state.context.database
    return Preferences(**database.get_preferences())


@router.put("/preferences")
def update_preferences(request: Request, data: Preferences) -> Preferences:
    """Save only the preferences that are sent. Returns all of them."""

    database: Database = request.app.state.context.database
    database.update_preferences(data.model_dump(exclude_unset=True))
    return Preferences(**database.get_preferences())


FILTER_PRESET_PREFIX = "filter_preset:"

@router.get("/filter-presets")
def get_filter_presets(request: Request) -> FilterPresetsResponse:
    database: Database = request.app.state.context.database
    saved = database.get_preferences_by_prefix(FILTER_PRESET_PREFIX)
    return {"presets": dict(sorted(saved.items(), key=lambda item: item[0].casefold()))}


@router.put("/filter-presets/{name}")
def save_filter_preset(request: Request, name: PresetName, filters: PathwayFilters) -> PathwayFilters:
    """Create or overwrite a preset. Only the filters that are not specific to a dataset."""

    name = name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="The preset name cannot be empty.")

    database: Database = request.app.state.context.database
    database.update_preferences({FILTER_PRESET_PREFIX + name: filters.model_dump()})
    return filters


@router.delete("/filter-presets/{name}")
def delete_filter_preset(request: Request, name: PresetName) -> MessageResponse:
    database: Database = request.app.state.context.database

    if not database.delete_preference(FILTER_PRESET_PREFIX + name.strip()):
        raise HTTPException(status_code=404, detail=f"Preset '{name}' not found.")

    return {"message": "Preset deleted."}


TEMPLATE_CSV = (
    "Description,setSize,enrichmentScore,NES,pvalue,p.adjust,qvalue,rank,core_enrichment\n"
    "HALLMARK_P53_PATHWAY,136,0.5767,1.8307,0.00000555,0.000136,0.000091,1091,TP53/CDKN1A/MDM2/BAX/GADD45A\n"
    "HALLMARK_MYOGENESIS,88,-0.6895,-2.1190,0.00000168,0.000082,0.000055,164,GSN/IGFBP7/APOD/DES/ACTA1\n"
    "HALLMARK_HYPOXIA,132,0.3120,1.1840,0.08400000,0.215000,0.162000,622,VEGFA/ENO1/LDHA/PGK1\n"
)


@router.get("/template", responses={200: {"content": {"text/csv": {}}, "description": "GSEA CSV template"}})
def download_template() -> Response:
    """Download an example GSEA CSV template with standard clusterProfiler headers."""
    return Response(
        content=TEMPLATE_CSV,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="plantilla_gsea.csv"'
        },
    )


@router.delete("/database")
def clear_database(request: Request) -> MessageResponse:
    """Delete all data from the database."""

    database: Database = request.app.state.context.database
    logger.warning("Clearing the whole database on request.")
    database.clear_all_data()
    return {"message": "All database data deleted successfully."}
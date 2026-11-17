from typing import Annotated, Any, Literal

from fastapi import Path
from pydantic import BaseModel, StringConstraints

from src.filters import PathwayFilters

# Text without spaces at the start or end, and not empty.
NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class PathwayOut(BaseModel):
    pathway_id: str
    size: int | None
    es: float | None
    nes: float
    pvalue: float | None
    padj: float | None
    qvalue: float | None
    rank: int | None
    genes: list[str]


class FilePathwaysResponse(BaseModel):
    file_id: int
    pathways: list[PathwayOut]


class ImportFields(BaseModel):
    # If no name is sent, the server uses the current date and time.
    dataset_name: str = ""
    dataset_description: str = ""


class UpdateDataset(BaseModel):
    # Fields that are not sent keep their current value.
    dataset_name: NonEmptyText | None = None
    dataset_description: str | None = None


class UpdateFile(BaseModel):
    # Fields that are not sent keep their current value.
    cell_type: NonEmptyText | None = None
    collection: NonEmptyText | None = None

    # The complete mapping, for example {"nes": "Score", "genes": None}.
    # None means that no column is used for that field.
    column_mapping: dict[str, str | None] | None = None

    # The column that decides which pathways are significant, or "auto" to
    # pick it automatically. It must be mapped to a column of the file.
    significance_source: Literal["padj", "qvalue", "pvalue", "auto"] | None = None


class Favourites(BaseModel):
    pathways: list[str] = []
    genes: list[str] = []


class Preferences(BaseModel):
    """Used to read the preferences and to change them.

    When changing them, only the fields that are sent are saved.
    A field is replaced as a whole: send the full favourites or the full
    list of hidden columns, not just what changed. Favourites are global,
    not per dataset.
    """

    theme: Literal["light", "dark"] | None = None  # None: follow the system
    favourites: Favourites = Favourites()
    pin_first_column: bool = True
    hidden_columns: list[str] = []
    last_dataset_id: int | None = None


# Name of a filter preset. Used in the URL, so it cannot contain "/".
PresetName = Annotated[str, Path(min_length=1, max_length=60)]


class FilterPresetsResponse(BaseModel):
    # Only the filters that are not specific to a dataset.
    presets: dict[str, PathwayFilters]


class FileMessageOut(BaseModel):
    code: str
    params: dict[str, Any]


class DatasetOut(BaseModel):
    dataset_id: int
    name: str
    description: str | None
    source: Literal["upload", "real", "demo"]
    data_version: int
    created_at: str


class DatasetSummaryOut(DatasetOut):
    file_count: int
    cell_type_count: int
    error_file_count: int


class SavedFileOut(BaseModel):
    file_id: int
    dataset_id: int
    filename: str | None
    cell_type: str
    collection: str | None
    collection_edited: bool
    status: Literal["ok", "warning", "error"]
    error: FileMessageOut | None
    warnings: list[FileMessageOut]
    headers: list[str]
    column_mapping: dict[str, str | None]
    significance_source: Literal["padj", "qvalue", "pvalue"] | None
    chosen_significance_source: Literal["padj", "qvalue", "pvalue"] | None  # None: automatic.
    rows_read: int
    imported_at: str
    pathway_count: int


class DatasetFileOut(SavedFileOut):
    # Pathways that pass the filters. Without filters it is pathway_count.
    significant_count: int
    is_current: bool


class ReadErrorFileOut(BaseModel):
    file_id: None = None
    filename: str
    status: Literal["error"] = "error"
    error: FileMessageOut


class ImportResponse(BaseModel):
    dataset_id: int | None
    data_version: int | None
    files: list[SavedFileOut | ReadErrorFileOut]


class AddFilesResponse(BaseModel):
    dataset_id: int
    data_version: int
    files: list[SavedFileOut | ReadErrorFileOut]


class DatasetsResponse(BaseModel):
    datasets: list[DatasetSummaryOut]


class DatasetDetailResponse(BaseModel):
    dataset: DatasetOut
    files: list[DatasetFileOut]


class DatasetUpdateResponse(BaseModel):
    dataset: DatasetOut


class FileUpdateResponse(BaseModel):
    file: SavedFileOut
    data_version: int


class DeleteFileResponse(BaseModel):
    data_version: int


class MessageResponse(BaseModel):
    message: str
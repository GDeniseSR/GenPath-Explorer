import math
import os
import zipfile
from pathlib import Path
from typing import Any, BinaryIO

import openpyxl
import pandas as pd

ALLOWED_FILE_EXTENSIONS = (".xlsx", ".xlsm", ".csv", ".tsv", ".txt", ".json")

MAX_FILE_BYTES = 25 * 1024 * 1024                 # 25 MB per file
MAX_EXCEL_UNCOMPRESSED_BYTES = 100 * 1024 * 1024  # 100 MB XML inside .xlsx/.xlsm
MAX_ROWS = 8_000
MAX_COLUMNS = 200


def cell_to_text(value: Any) -> str:
    """Convert any cell value to text. Empty cells become an empty string."""

    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""

    if isinstance(value, (list, tuple, set)):
        return "/".join(str(item) for item in value)

    return str(value)


def _check_file_size(file_obj: BinaryIO) -> None:
    file_obj.seek(0, os.SEEK_END)
    size = file_obj.tell()
    file_obj.seek(0)
    if size > MAX_FILE_BYTES:
        limit_mb = MAX_FILE_BYTES // (1024 * 1024)
        raise ValueError(f"File exceeds the {limit_mb} MB size limit.")


def _read_excel_bounded(file_obj: BinaryIO) -> pd.DataFrame:
    file_obj.seek(0)
    with zipfile.ZipFile(file_obj) as zf:
        total_uncompressed = sum(info.file_size for info in zf.infolist())
        if total_uncompressed > MAX_EXCEL_UNCOMPRESSED_BYTES:
            raise ValueError("Excel file expands beyond the allowed size limit.")

    file_obj.seek(0)
    wb = openpyxl.load_workbook(file_obj, read_only=True, data_only=True)
    try:
        ws = wb.active
        if ws is None or not hasattr(ws, "iter_rows"):
            return pd.DataFrame()

        rows_iter = ws.iter_rows(values_only=True)
        header_row = next(rows_iter, None)
        if header_row is None:
            return pd.DataFrame()

        if len(header_row) > MAX_COLUMNS:
            raise ValueError(f"Too many columns (max {MAX_COLUMNS}).")

        headers = [cell_to_text(cell) for cell in header_row]
        data: list[list[str]] = []

        for idx, row in enumerate(rows_iter, start=1):
            if idx > MAX_ROWS:
                raise ValueError(f"Too many rows (max {MAX_ROWS}).")
            if len(row) > MAX_COLUMNS:
                raise ValueError(f"Too many columns (max {MAX_COLUMNS}).")

            padded = [cell_to_text(cell) for cell in row[: len(headers)]]
            if len(padded) < len(headers):
                padded.extend([""] * (len(headers) - len(padded)))
            data.append(padded)

        return pd.DataFrame(data, columns=headers)
    finally:
        wb.close()


def read_delimited_file(file_obj: BinaryIO, separator: str) -> pd.DataFrame:
    options = {
        "sep": separator,
        "dtype": str,
        "keep_default_na": False,
        "nrows": MAX_ROWS + 1,
    }

    try:
        file_obj.seek(0)
        return pd.read_csv(file_obj, encoding="utf-8-sig", **options)
    except UnicodeDecodeError:
        # Excel in Spanish saves CSV files as Windows-1252 instead of UTF-8.
        file_obj.seek(0)
        return pd.read_csv(
            file_obj, encoding="cp1252", encoding_errors="replace", **options
        )


def read_file(file_obj: BinaryIO, filename: str) -> pd.DataFrame:
    """Read a file into a table where every cell is text.

    Keeping everything as text means the table can be stored and read again
    later (for example after the user changes the column mapping) with exactly
    the same result.
    """

    extension = Path(filename or "").suffix.lower()
    if extension not in ALLOWED_FILE_EXTENSIONS:
        raise ValueError(f"Unsupported file format: {extension or 'none'}")

    _check_file_size(file_obj)

    if extension in (".xlsx", ".xlsm"):
        table = _read_excel_bounded(file_obj)

    elif extension in (".csv", ".tsv", ".txt"):
        if extension == ".tsv":
            separator = "\t"
        else:
            first_line = file_obj.readline(64 * 1024).decode("utf-8-sig", errors="replace")
            separator = max([",", ";", "\t"], key=first_line.count)

        table = read_delimited_file(file_obj, separator)

    else:
        table = pd.read_json(file_obj, dtype=False)
        if not isinstance(table, pd.DataFrame):
            raise ValueError("JSON file must represent a table.")
        table = table.map(cell_to_text)

    if len(table) > MAX_ROWS:
        raise ValueError(f"Too many rows (max {MAX_ROWS}).")
    if len(table.columns) > MAX_COLUMNS:
        raise ValueError(f"Too many columns (max {MAX_COLUMNS}).")

    table.columns = [str(column) for column in table.columns]
    return table


def table_to_raw_rows(table: pd.DataFrame) -> list[list[str]]:
    return table.values.tolist()


def raw_rows_to_table(headers: list[str], raw_rows: list[list[str]]) -> pd.DataFrame:
    return pd.DataFrame(raw_rows, columns=headers)
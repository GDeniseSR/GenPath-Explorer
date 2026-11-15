import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from platformdirs import user_data_path

from src.file_processing import FileInformation, Pathway

DB_PATH = (
    user_data_path(
        appname="GenPathExplorer",
        appauthor=False,
        ensure_exists=True
    )
    / "genpath_explorer.sqlite3"
)

# Increase this number every time the tables change and add a step to
# Database.initialize() that upgrades databases from the previous version.
SCHEMA_VERSION = 2


DATASET_COLUMNS = """
    id AS dataset_id, name, description, source, data_version, created_at
"""

# The dataset selector also needs a few counts per dataset. Files with errors
# have no pathways, so they are not counted as cell types.
DATASET_SUMMARY_COLUMNS = DATASET_COLUMNS + """,
    (SELECT COUNT(*) FROM files
        WHERE files.dataset_id = datasets.id) AS file_count,
    (SELECT COUNT(DISTINCT cell_type) FROM files
        WHERE files.dataset_id = datasets.id AND status != 'error') AS cell_type_count,
    (SELECT COUNT(*) FROM files
        WHERE files.dataset_id = datasets.id AND status = 'error') AS error_file_count
"""

# Columns of the files table sent to the frontend. The raw rows are left out
# because they can be large; get_file() adds them when they are needed.

FILE_COLUMNS = """
    id AS file_id, dataset_id, filename, cell_type, collection, collection_edited,
    status, error_json, warnings_json, headers_json, column_mapping_json,
    significance_source, rows_read, imported_at,
    (SELECT COUNT(*) FROM pathways WHERE pathways.file_id = files.id) AS pathway_count
"""

# The significance value of a pathway is the column its file uses.
# Needs the pathways and files tables in the query.
SIGNIFICANCE_SQL = """
    CASE files.significance_source
        WHEN 'padj' THEN pathways.padj
        WHEN 'qvalue' THEN pathways.qvalue
        ELSE pathways.pvalue
    END
"""

DROP_TABLES_SQL = """
    DROP TABLE IF EXISTS seeded_folders;
    DROP TABLE IF EXISTS pathways;
    DROP TABLE IF EXISTS files;
    DROP TABLE IF EXISTS datasets;
"""

CREATE_TABLES_SQL = """
    CREATE TABLE datasets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        description TEXT,

        -- 'upload' (the user's files), 'real' (received data sample)
        -- or 'demo' (simulated data sample).
        source TEXT NOT NULL DEFAULT 'upload'
            CHECK (source IN ('upload', 'real', 'demo')),

        -- Goes up by one whenever the data used by the analysis changes.
        -- Renaming a dataset does not change it.
        data_version INTEGER NOT NULL DEFAULT 1,

        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE files (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        dataset_id INTEGER NOT NULL,
        filename TEXT,
        cell_type TEXT NOT NULL,
        collection TEXT,

        -- 1 if the user typed the collection, so re-reading the file
        -- with another column mapping does not overwrite it.
        collection_edited INTEGER NOT NULL DEFAULT 0,

        status TEXT NOT NULL CHECK (status IN ('ok', 'warning', 'error')),
        error_json TEXT,
        warnings_json TEXT NOT NULL DEFAULT '[]',

        headers_json TEXT NOT NULL,
        column_mapping_json TEXT NOT NULL,
        raw_rows_json TEXT NOT NULL,

        significance_source TEXT,
        rows_read INTEGER NOT NULL DEFAULT 0,
        imported_at TEXT DEFAULT CURRENT_TIMESTAMP,

        FOREIGN KEY (dataset_id)
            REFERENCES datasets(id)
            ON DELETE CASCADE
    );

    CREATE TABLE pathways (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        file_id INTEGER NOT NULL,
        pathway_id TEXT NOT NULL,
        size INTEGER,
        es REAL,
        nes REAL NOT NULL,
        pvalue REAL,
        padj REAL,
        qvalue REAL,
        rank INTEGER,
        genes_json TEXT NOT NULL,

        UNIQUE(file_id, pathway_id),

        FOREIGN KEY (file_id)
            REFERENCES files(id)
            ON DELETE CASCADE
    );

    CREATE TABLE seeded_folders (
        folder_name TEXT PRIMARY KEY,
        seeded_at TEXT DEFAULT CURRENT_TIMESTAMP
    );

    CREATE INDEX idx_files_dataset ON files(dataset_id);
    CREATE INDEX idx_pathways_file ON pathways(file_id);
    CREATE INDEX idx_pathways_id ON pathways(pathway_id);
"""


# Added in schema version 2. Each preference is one row, and its value is JSON.
CREATE_PREFERENCES_SQL = """
    CREATE TABLE preferences (
        key TEXT PRIMARY KEY,
        value_json TEXT NOT NULL
    );
"""


class Database:
    def __init__(self, path: Path | None = None):
        self.path = path or DB_PATH
        self.initialize()

    @contextmanager
    def connection(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")

        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self):
        """Create the tables, or upgrade them if the database is older."""

        with self.connection() as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]

            if version < 1:
                # A database without a version is new, or was created before
                # versions existed, when importing files did not work yet.
                # In both cases it holds no data, so it is safe to start clean.
                conn.executescript(
                    DROP_TABLES_SQL
                    + CREATE_TABLES_SQL
                    + "PRAGMA user_version = 1;"
                )

            if version < 2:
                conn.executescript(
                    CREATE_PREFERENCES_SQL
                    + f"PRAGMA user_version = {SCHEMA_VERSION};"
                )

            # Future upgrades go here, for example:
            # if version < 3:
            #     conn.execute("ALTER TABLE files ADD COLUMN ...")
            #     conn.execute("PRAGMA user_version = 3")

    # ---------------------------------------------------------------- datasets

    def create_dataset(self, name: str, description: str = "", source: str = "upload") -> int:
        with self.connection() as conn:
            cursor = conn.execute(
                "INSERT INTO datasets (name, description, source) VALUES (?, ?, ?)",
                (name, description, source)
            )
            return cursor.lastrowid

    def get_dataset(self, dataset_id: int) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute(
                f"SELECT {DATASET_COLUMNS} FROM datasets WHERE id = ?",
                (dataset_id,)
            ).fetchone()

            return dict(row) if row else None

    def get_datasets(self) -> list[dict[str, Any]]:
        """All datasets, newest first, with their file and cell type counts."""

        with self.connection() as conn:
            rows = conn.execute(
                f"SELECT {DATASET_SUMMARY_COLUMNS} FROM datasets ORDER BY created_at DESC, id DESC"
            ).fetchall()

            return [dict(row) for row in rows]

    def update_dataset(self, dataset_id: int, name: str, description: str) -> bool:
        with self.connection() as conn:
            cursor = conn.execute(
                """
                UPDATE datasets
                SET name = ?, description = ?
                WHERE id = ?
                """,
                (name, description, dataset_id)
            )

            return cursor.rowcount > 0

    def delete_dataset(self, dataset_id: int) -> bool:
        with self.connection() as conn:
            cursor = conn.execute(
                "DELETE FROM datasets WHERE id = ?",
                (dataset_id,)
            )

            return cursor.rowcount > 0

    def delete_datasets(self) -> int:
        with self.connection() as conn:
            cursor = conn.execute("DELETE FROM datasets")
            return cursor.rowcount

    # ------------------------------------------------------------------- files

    def save_file(
        self,
        dataset_id: int,
        filename: str,
        information: FileInformation,
        raw_rows: list[list[str]],
    ) -> int:
        """Save a file with its processing result and the rows it was read from.

        Files with errors are saved too (without pathways), so the user can
        fix the column mapping later.
        """

        error = information["error"]

        with self.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO files (
                    dataset_id, filename, cell_type, collection,
                    status, error_json, warnings_json,
                    headers_json, column_mapping_json, raw_rows_json,
                    significance_source, rows_read
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    dataset_id,
                    filename,
                    information["cell_type"],
                    information["collection"],
                    information["status"],
                    json.dumps(error) if error else None,
                    json.dumps(information["warnings"]),
                    json.dumps(information["headers"]),
                    json.dumps(information["column_mapping"]),
                    json.dumps(raw_rows),
                    information["significance_source"],
                    information["rows_read"],
                )
            )

            file_id = cursor.lastrowid

            self._insert_pathways(conn, file_id, information["pathways"])
            self._increase_data_version(conn, dataset_id)

            return file_id

    def get_files(self, dataset_id: int) -> list[dict[str, Any]]:
        """Files of a dataset, in the order they were added."""

        with self.connection() as conn:
            rows = conn.execute(
                f"SELECT {FILE_COLUMNS} FROM files WHERE dataset_id = ? ORDER BY id",
                (dataset_id,)
            ).fetchall()

            return [self._file_from_row(row) for row in rows]

    def get_file(self, file_id: int) -> dict[str, Any] | None:
        """One file, including its raw rows (needed to read it again)."""

        with self.connection() as conn:
            row = conn.execute(
                f"SELECT {FILE_COLUMNS}, raw_rows_json FROM files WHERE id = ?",
                (file_id,)
            ).fetchone()

            return self._file_from_row(row) if row else None

    def update_file(self, file_id: int, cell_type: str, collection: str) -> bool:
        """Change the cell type and collection of a file. Returns False if it does not exist."""

        with self.connection() as conn:
            current = conn.execute(
                """
                SELECT dataset_id, cell_type, collection, collection_edited
                FROM files
                WHERE id = ?
                """,
                (file_id,)
            ).fetchone()

            if current is None:
                return False

            if cell_type == current["cell_type"] and collection == current["collection"]:
                return True

            collection_edited = current["collection_edited"] or collection != current["collection"]

            conn.execute(
                """
                UPDATE files
                SET cell_type = ?, collection = ?, collection_edited = ?
                WHERE id = ?
                """,
                (cell_type, collection, int(collection_edited), file_id)
            )

            self._increase_data_version(conn, current["dataset_id"])

            return True

    def update_file_processing(self, file_id: int, information: FileInformation) -> bool:
        """Replace the pathways and status of a file after reading it again.

        The cell type is not changed, and neither is the collection if the
        user typed it.
        """

        error = information["error"]

        with self.connection() as conn:
            current = conn.execute(
                "SELECT dataset_id, collection, collection_edited FROM files WHERE id = ?",
                (file_id,)
            ).fetchone()

            if current is None:
                return False

            if current["collection_edited"]:
                collection = current["collection"]
            else:
                collection = information["collection"]

            conn.execute(
                """
                UPDATE files
                SET collection = ?,
                    status = ?,
                    error_json = ?,
                    warnings_json = ?,
                    column_mapping_json = ?,
                    significance_source = ?,
                    rows_read = ?
                WHERE id = ?
                """,
                (
                    collection,
                    information["status"],
                    json.dumps(error) if error else None,
                    json.dumps(information["warnings"]),
                    json.dumps(information["column_mapping"]),
                    information["significance_source"],
                    information["rows_read"],
                    file_id,
                )
            )

            conn.execute("DELETE FROM pathways WHERE file_id = ?", (file_id,))
            self._insert_pathways(conn, file_id, information["pathways"])
            self._increase_data_version(conn, current["dataset_id"])

            return True

    def delete_file(self, file_id: int) -> bool:
        with self.connection() as conn:
            current = conn.execute(
                "SELECT dataset_id FROM files WHERE id = ?",
                (file_id,)
            ).fetchone()

            if current is None:
                return False

            conn.execute("DELETE FROM files WHERE id = ?", (file_id,))
            self._increase_data_version(conn, current["dataset_id"])

            return True

    # ---------------------------------------------------------------- pathways

    def get_pathways(
        self,
        file_id: int,
        max_adjusted_p_value: float | None = None,
        min_abs_enrichment_score: float = 0,
        direction: str = "all",
        name_query: str = "",
    ) -> list[dict[str, Any]]:
        """Pathways of a file. Without filters, all of them."""

        conditions, parameters = self._pathway_conditions(
            max_adjusted_p_value, min_abs_enrichment_score, direction, name_query
        )

        with self.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT pathways.*
                FROM pathways
                JOIN files ON files.id = pathways.file_id
                WHERE pathways.file_id = ? AND {" AND ".join(conditions)}
                """,
                [file_id, *parameters]
            ).fetchall()

            results = []

            for row in rows:
                pathway = dict(row)
                pathway["genes"] = json.loads(pathway.pop("genes_json"))
                results.append(pathway)

            return results

    def get_current_file_ids(self, dataset_id: int, collection: str) -> list[int]:
        """Ids of the files that count for a collection, used by counts and analysis.

        Files with errors are left out. If two files have the same cell type,
        only the most recent one counts (the one with the highest id).
        """

        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT id FROM (
                    SELECT
                        id,
                        ROW_NUMBER() OVER (PARTITION BY cell_type ORDER BY id DESC) AS recency
                    FROM files
                    WHERE dataset_id = ? AND collection = ? AND status != 'error'
                )
                WHERE recency = 1
                ORDER BY id
                """,
                (dataset_id, collection)
            ).fetchall()

            return [row["id"] for row in rows]

    def count_significant_pathways(
        self,
        dataset_id: int,
        collection: str | None = None,
        max_adjusted_p_value: float | None = None,
        min_abs_enrichment_score: float = 0,
        direction: str = "all",
        name_query: str = "",
    ) -> dict[int, int]:
        """Pathways that pass the filters, per file id. Files with none are not included.

        Files with errors are skipped. If a collection is given, only the files
        that count for it (see get_current_file_ids) are used.
        Without filters this is the number of pathways of each file.
        """

        conditions, parameters = self._pathway_conditions(
            max_adjusted_p_value, min_abs_enrichment_score, direction, name_query
        )

        conditions += ["files.dataset_id = ?", "files.status != 'error'"]
        parameters.append(dataset_id)

        if collection is not None:
            file_ids = self.get_current_file_ids(dataset_id, collection)
            conditions.append(f"files.id IN ({', '.join('?' * len(file_ids))})")
            parameters += file_ids

        with self.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT files.id AS file_id, COUNT(*) AS significant_count
                FROM pathways
                JOIN files ON files.id = pathways.file_id
                WHERE {" AND ".join(conditions)}
                GROUP BY files.id
                """,
                parameters
            ).fetchall()

            return {row["file_id"]: row["significant_count"] for row in rows}

    # ------------------------------------------------------------- preferences

    def get_preferences(self) -> dict[str, Any]:
        """The saved preferences. Preferences that were never saved are not included."""

        with self.connection() as conn:
            rows = conn.execute("SELECT key, value_json FROM preferences").fetchall()

            return {row["key"]: json.loads(row["value_json"]) for row in rows}

    def update_preferences(self, values: dict[str, Any]):
        """Save the given preferences. The other ones keep their value."""

        with self.connection() as conn:
            conn.executemany(
                """
                INSERT INTO preferences (key, value_json) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json
                """,
                [(key, json.dumps(value)) for key, value in values.items()]
            )

    # ---------------------------------------------------------- seeded folders

    def get_seeded_folders(self) -> set[str]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT folder_name FROM seeded_folders"
            ).fetchall()

            return {row["folder_name"] for row in rows}

    def mark_folder_seeded(self, folder_name: str):
        with self.connection() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO seeded_folders (folder_name) VALUES (?)",
                (folder_name,)
            )

    # ---------------------------------------------------------------- helpers

    @staticmethod
    def _insert_pathways(conn: sqlite3.Connection, file_id: int, pathways: list[Pathway]):
        records = [
            (
                file_id,
                pathway["pathway_id"],
                pathway["size"],
                pathway["es"],
                pathway["nes"],
                pathway["pvalue"],
                pathway["padj"],
                pathway["qvalue"],
                pathway["rank"],
                json.dumps(pathway["genes"]),
            )
            for pathway in pathways
        ]

        conn.executemany(
            """
            INSERT INTO pathways (
                file_id, pathway_id, size, es, nes,
                pvalue, padj, qvalue, rank, genes_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            records
        )

    @staticmethod
    def _pathway_conditions(
        max_adjusted_p_value: float | None,
        min_abs_enrichment_score: float,
        direction: str,
        name_query: str,
    ) -> tuple[list[str], list[Any]]:
        """SQL conditions and values for the pathway filters.

        A filter that is not set adds no restriction. The name query is not
        case sensitive and also matches the pathway name with spaces instead of "_".
        """

        conditions = ["ABS(pathways.nes) >= ?"]
        parameters: list[Any] = [min_abs_enrichment_score]

        if max_adjusted_p_value is not None:
            # Small margin so a value equal to the limit still passes.
            conditions.append(f"{SIGNIFICANCE_SQL} <= ?")
            parameters.append(max_adjusted_p_value + 1e-12)

        if direction == "up":
            conditions.append("pathways.nes > 0")
        elif direction == "down":
            conditions.append("pathways.nes < 0")

        query = name_query.strip().lower()
        if query:
            conditions.append(
                "(instr(lower(pathways.pathway_id), ?) > 0"
                " OR instr(lower(replace(pathways.pathway_id, '_', ' ')), ?) > 0)"
            )
            parameters += [query, query]

        return conditions, parameters

    @staticmethod
    def _increase_data_version(conn: sqlite3.Connection, dataset_id: int):
        conn.execute(
            "UPDATE datasets SET data_version = data_version + 1 WHERE id = ?",
            (dataset_id,)
        )

    @staticmethod
    def _file_from_row(row: sqlite3.Row) -> dict[str, Any]:
        """Turn a row of the files table into a dictionary with decoded JSON fields."""

        file = dict(row)

        error_json = file.pop("error_json")
        file["error"] = json.loads(error_json) if error_json else None

        file["warnings"] = json.loads(file.pop("warnings_json"))
        file["headers"] = json.loads(file.pop("headers_json"))
        file["column_mapping"] = json.loads(file.pop("column_mapping_json"))
        file["collection_edited"] = bool(file["collection_edited"])

        if "raw_rows_json" in file:
            file["raw_rows"] = json.loads(file.pop("raw_rows_json"))

        return file
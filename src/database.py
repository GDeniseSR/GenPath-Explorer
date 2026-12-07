import json
import logging
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from src.file_processing import FileInformation
from src.paths import APP_DATA_DIR
from src.pathways import Pathway, SignificanceSource, StoredPathway

logger = logging.getLogger(__name__)

DB_PATH = APP_DATA_DIR / "genpath_explorer.sqlite3"

# Increase this number every time the tables change and add a step to
# Database.initialize() that upgrades databases from the previous version.
SCHEMA_VERSION = 4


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

# Columns of the pathways table. Without genes_json
PATHWAY_COLUMNS = """
    pathways.file_id, pathways.pathway_id, pathways.size, pathways.es, pathways.nes,
    pathways.pvalue, pathways.padj, pathways.qvalue, pathways.rank
"""

# Columns of the files table sent to the frontend. The raw rows are left out
# because they can be large; get_file() adds them when they are needed.

FILE_COLUMNS = """
    id AS file_id, dataset_id, filename, cell_type, collection, collection_edited,
    status, error_json, warnings_json, headers_json, column_mapping_json,
    significance_source, chosen_significance_source, rows_read, imported_at,
    (SELECT COUNT(*) FROM pathways WHERE pathways.file_id = files.id) AS pathway_count
"""

# The files that count: for each collection and cell type, the newest one without errors.
CURRENT_FILE_IDS_SQL = """
    SELECT file_id FROM (
        SELECT
            id AS file_id,
            ROW_NUMBER() OVER (PARTITION BY collection, cell_type ORDER BY id DESC) AS recency
        FROM files
        WHERE dataset_id = ? AND status != 'error'
    )
    WHERE recency = 1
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
"""


# Added in schema version 2. Each preference is one row, and its value is JSON.
CREATE_PREFERENCES_SQL = """
    CREATE TABLE preferences (
        key TEXT PRIMARY KEY,
        value_json TEXT NOT NULL
    );
"""


# Added in schema version 3. NULL means that the significance column is
# picked automatically; otherwise it is the one the user chose.
ADD_CHOSEN_SIGNIFICANCE_SQL = """
    ALTER TABLE files ADD COLUMN chosen_significance_source TEXT
        CHECK (chosen_significance_source IN ('padj', 'qvalue', 'pvalue'));
"""


# Added in schema version 4. The explanations already generated. facts_hash identifies the
# facts the explanation was written from (see api/explanation.py).
CREATE_EXPLANATIONS_SQL = """
    CREATE TABLE explanations (
        dataset_id INTEGER NOT NULL,
        facts_hash TEXT NOT NULL,
        response_json TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

        PRIMARY KEY (dataset_id, facts_hash),

        FOREIGN KEY (dataset_id)
            REFERENCES datasets(id)
            ON DELETE CASCADE
    );
"""


class Database:
    def __init__(self, path: Path | None = None):
        self.path = path or DB_PATH
        try:
            self.initialize()
        except Exception:
            # A locked, corrupt or read-only database. The application cannot run without it.
            logger.critical("The database %s could not be opened or upgraded.", self.path, exc_info=True)
            raise

    @contextmanager
    def connection(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")

        try:
            yield conn
            conn.commit()
        except Exception as exc:
            conn.rollback()
            if isinstance(exc, sqlite3.Error):
                # No traceback: whoever handles the exception logs it.
                logger.warning("SQLite error, changes rolled back: %r (%s)", exc, self.path)
            raise
        finally:
            conn.close()

    @staticmethod
    def _run_step(conn: sqlite3.Connection, sql: str, version: int):
        """One migration step. The SQL and the new version are saved together or not at all."""
        logger.info("Upgrading the database to schema version %d.", version)
        conn.executescript(f"BEGIN;{sql}PRAGMA user_version = {version};COMMIT;")

    def initialize(self):
        """Create the tables, or upgrade them if the database is older."""

        with self.connection() as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            logger.info(
                "Database %s: schema version %d, latest is %d.",
                self.path, version, SCHEMA_VERSION,
            )

            if version < 1:
                # (keep your existing comment here)
                self._run_step(conn, DROP_TABLES_SQL + CREATE_TABLES_SQL, 1)

            if version < 2:
                self._run_step(conn, CREATE_PREFERENCES_SQL, 2)

            if version < 3:
                self._run_step(conn, ADD_CHOSEN_SIGNIFICANCE_SQL, 3)

            if version < 4:
                self._run_step(conn, CREATE_EXPLANATIONS_SQL, 4)

            # Future upgrades go here, for example:
            # if version < 4:
            #     conn.execute("ALTER TABLE files ADD COLUMN ...")
            #     conn.execute("PRAGMA user_version = 4")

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

            deleted = cursor.rowcount > 0

        logger.info("Delete dataset %s: %s.", dataset_id, "done" if deleted else "not found")
        return deleted

    def delete_datasets(self) -> int:
        with self.connection() as conn:
            cursor = conn.execute("DELETE FROM datasets")
            count = cursor.rowcount

        logger.info("Deleted all datasets (%d).", count)
        return count

    # ------------------------------------------------------------------- all

    def clear_all_data(self) -> None:
        """Delete all data from every table in the database."""

        with self.connection() as conn:
            conn.execute("DELETE FROM pathways")
            conn.execute("DELETE FROM files")
            conn.execute("DELETE FROM explanations")
            conn.execute("DELETE FROM datasets")
            conn.execute("DELETE FROM preferences")
            conn.execute("DELETE FROM seeded_folders")

        logger.warning("All data was cleared from the database.")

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
        """Files of a dataset, in the order they were added. Each has is_current."""

        with self.connection() as conn:
            rows = conn.execute(
                f"SELECT {FILE_COLUMNS} FROM files WHERE dataset_id = ? ORDER BY id",
                (dataset_id,)
            ).fetchall()

            current_ids = {
                row["file_id"] for row in conn.execute(CURRENT_FILE_IDS_SQL, (dataset_id,))
            }

            files = [self._file_from_row(row) for row in rows]
            for file in files:
                file["is_current"] = file["file_id"] in current_ids

            return files

    def get_file(self, file_id: int, include_raw_rows: bool = True) -> dict[str, Any] | None:
        """One file. The raw rows (needed to read it again) are only loaded if asked."""

        raw_column = ", raw_rows_json" if include_raw_rows else ""

        with self.connection() as conn:
            row = conn.execute(
                f"SELECT {FILE_COLUMNS}{raw_column} FROM files WHERE id = ?",
                (file_id,)
            ).fetchone()

            return self._file_from_row(row) if row else None

    def get_current_files(self, dataset_id: int, collection: str) -> list[dict[str, Any]]:
        """The files that count for a collection, used by the counts and the analysis.

        Files with errors are left out. If two files have the same cell type and
        collection, only the most recent one counts (the one with the highest id).
        """

        with self.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT id AS file_id, cell_type, filename, significance_source
                FROM files
                WHERE collection = ? AND id IN ({CURRENT_FILE_IDS_SQL})
                ORDER BY id
                """,
                (collection, dataset_id)
            ).fetchall()

            return [dict(row) for row in rows]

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

    def update_file_processing(
        self,
        file_id: int,
        information: FileInformation,
        chosen_significance_source: SignificanceSource | None,
    ) -> bool:
        """Replace the pathways and status of a file after reading it again.

        chosen_significance_source is the column the user chose, or None for automatic.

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

            if current["collection_edited"] or information["status"] == "error":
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
                    chosen_significance_source = ?,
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
                    chosen_significance_source,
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

    def get_pathways(self, file_ids: list[int], include_genes: bool = True) -> list[StoredPathway]:
        """The pathways of the given files.

        Each pathway also has the cell_type and significance_source of its file.
        Without genes, "genes" is an empty list (enough for counting and filtering).
        """

        if not file_ids:
            return []

        placeholders = ", ".join("?" * len(file_ids))
        genes_column = ", pathways.genes_json" if include_genes else ""

        with self.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT {PATHWAY_COLUMNS}{genes_column}, files.cell_type, files.significance_source
                FROM pathways
                JOIN files ON files.id = pathways.file_id
                WHERE pathways.file_id IN ({placeholders})
                ORDER BY pathways.id
                """,
                file_ids
            ).fetchall()

            results = []

            for row in rows:
                pathway = dict(row)
                genes_json = pathway.pop("genes_json", None)
                pathway["genes"] = json.loads(genes_json) if genes_json else []
                results.append(pathway)

            return results

    # ------------------------------------------------------------ explanations

    def save_explanation(
        self, dataset_id: int, facts_hash: str, response: dict[str, Any], keep: int
    ) -> None:
        """Save (or replace) an explanation. Only the `keep` latest of the dataset stay."""

        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO explanations (dataset_id, facts_hash, response_json)
                VALUES (?, ?, ?)
                ON CONFLICT(dataset_id, facts_hash) DO UPDATE SET
                    response_json = excluded.response_json,
                    created_at = CURRENT_TIMESTAMP
                """,
                (dataset_id, facts_hash, json.dumps(response)),
            )
            conn.execute(
                """
                DELETE FROM explanations WHERE dataset_id = ? AND rowid NOT IN (
                    SELECT rowid FROM explanations WHERE dataset_id = ?
                    ORDER BY created_at DESC, rowid DESC LIMIT ?
                )
                """,
                (dataset_id, dataset_id, keep),
            )

    def get_explanation(self, dataset_id: int, facts_hash: str) -> dict[str, Any] | None:
        """The saved explanation (as a dict) with its "created_at", or None."""

        with self.connection() as conn:
            row = conn.execute(
                "SELECT response_json, created_at FROM explanations "
                "WHERE dataset_id = ? AND facts_hash = ?",
                (dataset_id, facts_hash),
            ).fetchone()

            if row is None:
                return None
            return {**json.loads(row["response_json"]), "cached_at": row["created_at"]}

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

    def get_preference(self, key: str) -> Any | None:
        """One saved preference, or None if it was never saved."""

        with self.connection() as conn:
            row = conn.execute(
                "SELECT value_json FROM preferences WHERE key = ?",
                (key,)
            ).fetchone()

            return json.loads(row["value_json"]) if row else None

    def get_preferences_by_prefix(self, prefix: str) -> dict[str, Any]:
        """The saved preferences whose key starts with prefix. The prefix is removed from the keys."""

        with self.connection() as conn:
            rows = conn.execute(
                "SELECT key, value_json FROM preferences WHERE substr(key, 1, ?) = ?",
                (len(prefix), prefix)
            ).fetchall()

            return {row["key"].removeprefix(prefix): json.loads(row["value_json"]) for row in rows}

    def delete_preference(self, key: str) -> bool:
        with self.connection() as conn:
            cursor = conn.execute("DELETE FROM preferences WHERE key = ?", (key,))
            return cursor.rowcount > 0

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
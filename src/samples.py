import logging
from pathlib import Path

from fastapi import UploadFile

from src.database import Database
from src.file_processing import (
    ALLOWED_FILE_EXTENSIONS,
    process_file,
    read_file,
    table_to_raw_rows,
)

logger = logging.getLogger(__name__)

SAMPLE_METADATA = {
    "demo": ("Demo simulado (tabla completa)", "demo"),
    "real": ("Datos reales", "real"),
}


def seed_sample_folders(database: Database, sample_dirs: list[Path]) -> list[int]:
    """Import any unseen subfolders from `sample_dirs` into SQLite.

    Each subfolder is seeded at most once (Option B): deleting a dataset in the
    UI will not cause it to be re-imported on the next startup, while dropping
    a new folder into `samples/` later will import it automatically.
    """

    seeded = database.get_seeded_folders()
    created_ids: list[int] = []

    for root in sample_dirs:
        if not root.is_dir():
            continue

        for folder in sorted(root.iterdir(), key=lambda p: p.name.casefold()):
            if not folder.is_dir() or folder.name.startswith((".", "_")):
                continue

            folder_key = folder.name
            if folder_key in seeded:
                continue

            data_files = sorted(
                (
                    f for f in folder.iterdir()
                    if f.is_file()
                    and not f.name.startswith(".")
                    and f.suffix.lower() in ALLOWED_FILE_EXTENSIONS
                ),
                key=lambda p: p.name.casefold(),
            )

            if not data_files:
                continue

            default_name, source = SAMPLE_METADATA.get(
                folder_key.lower(), (folder_key, "real")
            )
            dataset_id = database.create_dataset(
                name=default_name,
                description="",
                source=source,
            )

            saved_any = False
            for file_path in data_files:
                try:
                    with file_path.open("rb") as handle:
                        table = read_file(UploadFile(file=handle, filename=file_path.name))
                        
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Failed to read sample file %s: %s", file_path, exc)
                    continue

                information = process_file(file_path.name, table)
                database.save_file(
                    dataset_id,
                    file_path.name,
                    information,
                    table_to_raw_rows(table),
                )
                saved_any = True

            if saved_any:
                database.mark_folder_seeded(folder_key)
                seeded.add(folder_key)
                created_ids.append(dataset_id)
            else:
                database.delete_dataset(dataset_id)

    return created_ids
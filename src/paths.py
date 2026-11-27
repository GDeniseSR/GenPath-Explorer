import sys
from pathlib import Path

from platformdirs import user_data_path

from src.config import APP_NAME

APP_DATA_DIR = user_data_path(
        appname=APP_NAME,
        appauthor=False,
        ensure_exists=True
    )

# Bundled read-only files (PyInstaller extracts these into sys._MEIPASS).
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))

# Directory alongside the executable when packaged, or project root in dev.
APP_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else BUNDLE_DIR
)

FRONTEND_DIR = BUNDLE_DIR / "frontend"

SPLASH_HTML_PATH = BUNDLE_DIR / "splash" / "splash.html"

BUNDLED_SAMPLES_DIR = BUNDLE_DIR / "data" / "samples"
EXTERNAL_SAMPLES_DIR = APP_DIR / "samples"

GENE_ANNOTATIONS_PATH = BUNDLE_DIR / "data" / "gene_info_hgnc" / "hgnc_genes.json"

def get_sample_dirs() -> list[Path]:
    """Return unique sample root directories to check on startup."""
    dirs: list[Path] = []
    seen: set[Path] = set()

    for directory in (BUNDLED_SAMPLES_DIR, EXTERNAL_SAMPLES_DIR):
        resolved = directory.resolve()
        if resolved not in seen:
            seen.add(resolved)
            dirs.append(directory)

    return dirs
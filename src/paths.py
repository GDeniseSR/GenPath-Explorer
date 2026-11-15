import sys
from pathlib import Path

# Bundled read-only files (PyInstaller extracts these into sys._MEIPASS).
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))

# Directory alongside the executable when packaged, or project root in dev.
APP_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else BUNDLE_DIR
)

# Current single-file prototype vs. future multi-file / React build folder.
INDEX_HTML_PATH = BUNDLE_DIR / "index.html"
FRONTEND_DIR = BUNDLE_DIR / "frontend"

BUNDLED_SAMPLES_DIR = BUNDLE_DIR / "samples"
EXTERNAL_SAMPLES_DIR = APP_DIR / "samples"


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
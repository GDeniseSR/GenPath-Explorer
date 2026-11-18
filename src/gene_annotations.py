import json
from pathlib import Path
from typing import Any

from src.paths import GENE_ANNOTATIONS_PATH


class GeneAnnotations:
    def __init__(self, path: Path | None = GENE_ANNOTATIONS_PATH):
        self.path = path
        self._loaded = False
        self._genes: dict[str, dict[str, Any]] = {}
        self._symbol_by_upper: dict[str, str] = {}
        self._prev_symbol_map: dict[str, str] = {}

    def _load(self) -> None:
        self._loaded = True
        if not self.path or not self.path.is_file():
            return

        self._genes = json.loads(self.path.read_text("utf-8"))
        self._symbol_by_upper = {s.upper(): s for s in self._genes}
        
        for official, entry in self._genes.items():
            for prev in entry.get("prev_symbols", []):
                self._prev_symbol_map.setdefault(prev.upper(), official)

    def get(self, symbol: str) -> dict[str, Any] | None:
        if not self._loaded:
            self._load()
        key = symbol.strip().upper()
        official = self._symbol_by_upper.get(key) or self._prev_symbol_map.get(key)
        entry = self._genes.get(official) if official else None
        if entry is None:
            return None

        return {
            **entry,
            "symbol": official,
            "aliases": entry.get("aliases") or [],
            "prev_symbols": entry.get("prev_symbols") or [],
            "entrez_id": None if entry.get("entrez_id") is None else str(entry["entrez_id"]),
            "ensembl_id": None if entry.get("ensembl_id") is None else str(entry["ensembl_id"]),
        }
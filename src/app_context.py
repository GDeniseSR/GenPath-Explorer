from typing import Any

from src.database import Database


class AppContext:
    def __init__(self, database: Database):
        self.database: Database = database

        # Available models by provider. Cleared when the API key of a provider changes.
        self.models_cache: dict[str, list[dict[str, Any]]] = {}
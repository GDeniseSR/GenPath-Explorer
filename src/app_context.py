from typing import Any

from src.database import Database
from src.explanation.cancellation import ExplanationRuns
from src.gene_annotations import GeneAnnotations


class AppContext:
    def __init__(self, database: Database, gene_annotations: GeneAnnotations):
        self.database: Database = database

        # Available models by provider. Cleared when the API key of a provider changes.
        self.models_cache: dict[str, list[dict[str, Any]]] = {}

        self.gene_annotations: GeneAnnotations = gene_annotations

        self.explanation_runs = ExplanationRuns()
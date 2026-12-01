"""What the nodes of the explanation graphs need to run, apart from the data."""

import threading
from dataclasses import dataclass

from langgraph.runtime import Runtime

from src.api.models.explanation_models import ModelChoice
from src.explanation import config
from src.explanation.cancellation import ExplanationCancelledError
from src.explanation.chat_models import ModelFactory


@dataclass(frozen=True)
class ExplanationDependencies:
    """One object per explanation."""

    generator: ModelChoice
    judge: ModelChoice | None  # None when the judge is turned off.
    create_model: ModelFactory
    deadline: float  # A time.monotonic() value.
    cancelled: threading.Event
    fallback_generators: tuple[ModelChoice, ...] = ()
    fallback_judges: tuple[ModelChoice, ...] = ()
    max_corrections: int = config.MAX_CORRECTIONS  # From the settings, never above the config.

    def stop_if_cancelled(self):
        if self.cancelled.is_set():
            raise ExplanationCancelledError


NodeRuntime = Runtime[ExplanationDependencies]

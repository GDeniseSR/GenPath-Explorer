"""The correction step: the model rewrites an explanation that has critical or serious errors."""

import time
from typing import TypedDict

from src.api.models.explanation_models import (
    ExplanationError,
    FallbackEvent,
    ModelChoice,
    ProgressEvent,
)
from src.explanation import config
from src.explanation.dependencies import NodeRuntime
from src.explanation.generation import call_generator
from src.explanation.prompts import correction_messages
from src.explanation.schemas import FullExplanationDraft
from src.explanation.section_writer import read_full_draft
from src.explanation.sections import Section


class Attempt(TypedDict):
    """One version of the explanation and what was found in it."""

    sections: dict[Section, str]
    errors: list[ExplanationError]
    judge_used: bool
    judge_timed_out: bool


def count_errors(errors: list[ExplanationError]) -> tuple[int, int, int]:
    """(critical, serious, minor). A smaller tuple is a better attempt."""

    return tuple(  # type: ignore[return-value]
        sum(1 for error in errors if error.severity == severity)
        for severity in ("critical", "serious", "minor")
    )


def has_blocking_errors(errors: list[ExplanationError]) -> bool:
    critical, serious, _ = count_errors(errors)
    return critical + serious > 0


def is_better(attempt: Attempt, best: Attempt | None) -> bool:
    if best is None:
        return True
    # A text the judge did not review cannot beat one that it reviewed: it only looks cleaner.
    if best["judge_used"] and not attempt["judge_used"]:
        return False
    return count_errors(attempt["errors"]) < count_errors(best["errors"])


def correct(state, runtime: NodeRuntime) -> dict:
    """One correction of the best attempt so far. If the call fails, the loop ends."""

    dependencies = runtime.context
    dependencies.stop_if_cancelled()

    best: Attempt = state["best"]
    number = state.get("corrections_used", 0) + 1
    runtime.stream_writer(ProgressEvent(step="correcting", correction=number))

    messages = correction_messages(state["facts"], best["sections"], best["errors"])

    def call(choice: ModelChoice | None = None):
        return call_generator(
            runtime,
            messages,
            sections=list(best["sections"]),
            schema=FullExplanationDraft,
            read_sections=read_full_draft,
            choice=choice,
            max_output_tokens=config.FULL_OUTPUT_TOKENS,
            timeout_seconds=config.FULL_GENERATOR_TIMEOUT_SECONDS,
        )

    result = call()
    fallbacks: list[FallbackEvent] = []
    current = dependencies.generator

    for fallback_choice in dependencies.fallback_generators:
        errors = result["model_errors"]
        if (
            not errors
            or errors[0].kind not in config.FALLBACK_ERROR_KINDS
            or dependencies.deadline - time.monotonic() < config.MIN_CALL_SECONDS
        ):
            break
        event = FallbackEvent(
            step="correcting",
            section=None,
            reason=errors[0].kind,
            message=errors[0].message,
            from_model=current,
            to_model=fallback_choice,
        )
        runtime.stream_writer(event)
        fallbacks.append(event)
        current = fallback_choice
        result = call(fallback_choice)

    # A failed call (time, provider) is not reported: the best attempt is still a valid text.
    if not result["sections"]:
        return {"correction_stopped": True, "fallbacks": fallbacks}

    return {
        "corrections_used": number,
        "fallbacks": fallbacks,
        "sections": {**best["sections"], **result["sections"]},
    }
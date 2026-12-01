"""The writers for single-call and section-by-section generation, with fallback."""

import time

from langchain_core.messages import BaseMessage
from langchain_core.runnables import RunnableLambda

from src.api.models.explanation_models import FallbackEvent, ModelChoice, ProgressEvent
from src.explanation import config
from src.explanation.dependencies import ExplanationDependencies, NodeRuntime
from src.explanation.generation import (
    GenerationInput,
    GenerationOutput,
    call_generator,
    merge_outputs,
)
from src.explanation.llm_providers import get_generation_mode
from src.explanation.prompts import full_messages, section_messages, summary_messages
from src.explanation.schemas import FullExplanationDraft
from src.explanation.sections import Section, describe_section

BODY_SECTIONS: tuple[Section, ...] = ("similarities", "differences", "common_genes")


def write_explanation(state: GenerationInput, runtime: NodeRuntime) -> GenerationOutput:
    dependencies = runtime.context
    result, failed_section = _run_attempt(state, runtime, dependencies.generator)

    if not _should_fallback(result, dependencies):
        return result

    return _run_fallback(state, runtime, result, failed_section)


def write_full(
    state: GenerationInput,
    runtime: NodeRuntime,
    *,
    choice: ModelChoice | None = None,
) -> GenerationOutput:
    facts = state["facts"]
    sections_to_write: list[Section] = [
        *[name for name in BODY_SECTIONS if describe_section(facts, name)],
        "summary",
    ]
    runtime.stream_writer(ProgressEvent(step="generating", section=None))

    return call_generator(
        runtime,
        full_messages(facts),
        sections=sections_to_write,
        schema=FullExplanationDraft,
        read_sections=read_full_draft,
        choice=choice,
        max_output_tokens=config.FULL_OUTPUT_TOKENS,
        timeout_seconds=config.FULL_GENERATOR_TIMEOUT_SECONDS,
    )


def write_by_section(
    state: GenerationInput,
    runtime: NodeRuntime,
    *,
    choice: ModelChoice | None = None,
    existing_sections: dict[Section, str] | None = None,
) -> GenerationOutput:
    output, _ = _write_by_section(
        state, runtime, choice=choice, existing_sections=existing_sections
    )
    return output


def _write_by_section(
    state: GenerationInput,
    runtime: NodeRuntime,
    *,
    choice: ModelChoice | None = None,
    existing_sections: dict[Section, str] | None = None,
) -> tuple[GenerationOutput, Section | None]:
    facts = state["facts"]
    prior = existing_sections or {}

    def write_body_section(section: Section) -> GenerationOutput:
        return _write_section(section, section_messages(facts, section), runtime, choice=choice)

    sections_with_data = [
        name for name in BODY_SECTIONS if describe_section(facts, name) and name not in prior
    ]

    if sections_with_data:
        results = RunnableLambda(write_body_section).batch(
            sections_with_data, config={"max_concurrency": config.MAX_PARALLEL_CALLS}
        )
        failed_body = [
            section
            for section, output in zip(sections_with_data, results)
            if output["model_errors"]
        ]
        body = merge_outputs(results)
    else:
        failed_body = []
        body = GenerationOutput(sections={}, model_errors=[], timed_out_sections=[], fallbacks=[])

    if body["model_errors"]:  # A failed section ends the generation.
        return body, (failed_body[0] if len(failed_body) == 1 else None)

    if "summary" in prior:
        return body, None

    merged_body_sections = {**prior, **body["sections"]}
    summary = _write_section(
        "summary",
        summary_messages(facts, merged_body_sections),
        runtime,
        choice=choice,
    )
    failed_section: Section | None = "summary" if summary["model_errors"] else None
    return merge_outputs([body, summary]), failed_section


def _run_attempt(
    state: GenerationInput,
    runtime: NodeRuntime,
    choice: ModelChoice,
    existing_sections: dict[Section, str] | None = None,
) -> tuple[GenerationOutput, Section | None]:
    facts = state["facts"]
    prior = existing_sections or {}
    missing_body = [
        name for name in BODY_SECTIONS if describe_section(facts, name) and name not in prior
    ]

    if prior and not missing_body and "summary" not in prior:
        summary = _write_section(
            "summary",
            summary_messages(facts, prior),
            runtime,
            choice=choice,
        )
        return summary, ("summary" if summary["model_errors"] else None)

    if get_generation_mode(choice.provider) == "single_call":
        return write_full(state, runtime, choice=choice), None

    return _write_by_section(state, runtime, choice=choice, existing_sections=prior)


def _write_section(
    section: Section,
    messages: list[BaseMessage],
    runtime: NodeRuntime,
    *,
    choice: ModelChoice | None = None,
) -> GenerationOutput:
    runtime.stream_writer(ProgressEvent(step="generating", section=section))

    return call_generator(
        runtime,
        messages,
        sections=[section],
        read_sections=lambda text: {section: text},
        choice=choice,
        max_output_tokens=config.SECTION_OUTPUT_TOKENS[section],
    )


def read_full_draft(draft: FullExplanationDraft) -> dict[Section, str]:
    sections: tuple[Section, ...] = ("similarities", "differences", "common_genes", "summary")
    return {
        section: "\n".join(line.strip() for line in getattr(draft, section) if line.strip())
        for section in sections
    }


def _should_fallback(result: GenerationOutput, dependencies: ExplanationDependencies) -> bool:
    if not dependencies.fallback_generators or not result["model_errors"]:
        return False

    if result["model_errors"][0].kind not in config.FALLBACK_ERROR_KINDS:
        return False

    return dependencies.deadline - time.monotonic() >= config.MIN_CALL_SECONDS


def _run_fallback(
    state: GenerationInput,
    runtime: NodeRuntime,
    failed: GenerationOutput,
    failed_section: Section | None,
) -> GenerationOutput:
    dependencies = runtime.context
    merged_sections = dict(failed["sections"])
    fallbacks: list[FallbackEvent] = []
    last_result = failed
    all_errors = list(failed["model_errors"])
    current_failed_section = failed_section

    for fallback_choice in dependencies.fallback_generators:
        if not _should_fallback(last_result, dependencies):
            break

        err = last_result["model_errors"][0]
        event = FallbackEvent(
            step="generating",
            section=current_failed_section,
            reason=err.kind,
            message=err.message,
            from_model=ModelChoice(provider=err.provider, model_id=err.model_id),
            to_model=fallback_choice,
        )
        runtime.stream_writer(event)
        fallbacks.append(event)

        last_result, current_failed_section = _run_attempt(
            state, runtime, fallback_choice, existing_sections=merged_sections
        )
        merged_sections.update(last_result["sections"])
        all_errors.extend(last_result["model_errors"])

        if not last_result["model_errors"]:
            break

    timed_out = [
        section for section in last_result["timed_out_sections"] if section not in merged_sections
    ]

    return GenerationOutput(
        sections=merged_sections,
        # Cleared if the last fallback worked. Otherwise every failed model is reported.
        model_errors=all_errors if last_result["model_errors"] else [],
        timed_out_sections=timed_out,
        fallbacks=fallbacks,
    )
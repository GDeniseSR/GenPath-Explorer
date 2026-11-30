"""The writers for single-call and section-by-section generation, with fallback."""

import time

from langchain_core.messages import BaseMessage
from langchain_core.runnables import RunnableLambda

from src.api.models.explanation_models import ModelChoice, ProgressEvent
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
    mode = get_generation_mode(dependencies.generator.provider)

    if mode == "single_call":
        result = write_full(state, runtime, choice=dependencies.generator)
    else:
        result = write_by_section(state, runtime, choice=dependencies.generator)

    if _should_fallback(result, dependencies):
        return _run_fallback(state, runtime, result)

    return result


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
        read_sections=_read_full_draft,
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
    facts = state["facts"]
    prior = existing_sections or {}

    def write_body_section(section: Section) -> GenerationOutput:
        return _write_section(section, section_messages(facts, section), runtime, choice=choice)

    sections_with_data = [
        name for name in BODY_SECTIONS if describe_section(facts, name) and name not in prior
    ]

    if sections_with_data:
        body = merge_outputs(
            RunnableLambda(write_body_section).batch(
                sections_with_data, config={"max_concurrency": config.MAX_PARALLEL_CALLS}
            )
        )
    else:
        body = GenerationOutput(sections={}, model_errors=[], timed_out_sections=[])

    if body["model_errors"]:  # A failed section ends the generation.
        return body

    if "summary" in prior:
        return body

    merged_body_sections = {**prior, **body["sections"]}
    summary = _write_section(
        "summary",
        summary_messages(facts, merged_body_sections),
        runtime,
        choice=choice,
    )
    return merge_outputs([body, summary])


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


def _read_full_draft(draft: FullExplanationDraft) -> dict[Section, str]:
    sections: tuple[Section, ...] = ("similarities", "differences", "common_genes", "summary")
    return {
        section: "\n".join(line.strip() for line in getattr(draft, section) if line.strip())
        for section in sections
    }


def _should_fallback(result: GenerationOutput, dependencies: ExplanationDependencies) -> bool:
    if dependencies.fallback_generator is None or not result["model_errors"]:
        return False

    if result["model_errors"][0].kind not in config.FALLBACK_ERROR_KINDS:
        return False

    return dependencies.deadline - time.monotonic() >= config.MIN_CALL_SECONDS


def _run_fallback(
    state: GenerationInput,
    runtime: NodeRuntime,
    failed: GenerationOutput,
) -> GenerationOutput:
    fallback_choice = runtime.context.fallback_generator
    assert fallback_choice is not None

    facts = state["facts"]
    existing = failed["sections"]
    missing_body = [
        name for name in BODY_SECTIONS if describe_section(facts, name) and name not in existing
    ]

    if not missing_body and "summary" not in existing:
        fallback_result = _write_section(
            "summary",
            summary_messages(facts, existing),
            runtime,
            choice=fallback_choice,
        )
    elif get_generation_mode(fallback_choice.provider) == "single_call":
        fallback_result = write_full(state, runtime, choice=fallback_choice)
    else:
        fallback_result = write_by_section(
            state, runtime, choice=fallback_choice, existing_sections=existing
        )

    merged_sections = {**existing, **fallback_result["sections"]}
    timed_out = [
        section for section in fallback_result["timed_out_sections"] if section not in merged_sections
    ]

    return GenerationOutput(
        sections=merged_sections,
        model_errors=fallback_result["model_errors"],
        timed_out_sections=timed_out,
    )
"""The writer that makes one call per section: the body ones in parallel, then the summary."""

from langchain_core.messages import BaseMessage
from langchain_core.runnables import RunnableLambda

from src.api.models.explanation_models import ProgressEvent
from src.explanation import config
from src.explanation.dependencies import NodeRuntime
from src.explanation.generation import (
    GenerationInput,
    GenerationOutput,
    call_generator,
    merge_outputs,
)
from src.explanation.prompts import section_messages, summary_messages
from src.explanation.schemas import SectionDraft
from src.explanation.sections import Section, describe_section

BODY_SECTIONS: tuple[Section, ...] = ("similarities", "differences", "common_genes")


def write_by_section(state: GenerationInput, runtime: NodeRuntime) -> GenerationOutput:
    facts = state["facts"]

    def write_body_section(section: Section) -> GenerationOutput:
        return _write_section(section, section_messages(facts, section), runtime)

    sections_with_data = [name for name in BODY_SECTIONS if describe_section(facts, name)]
    body = merge_outputs(
        RunnableLambda(write_body_section).batch(
            sections_with_data, config={"max_concurrency": config.MAX_PARALLEL_CALLS}
        )
    )

    if body["model_errors"]:  # A failed section ends the generation.
        return body

    summary = _write_section("summary", summary_messages(facts, body["sections"]), runtime)
    return merge_outputs([body, summary])


def _write_section(
    section: Section, messages: list[BaseMessage], runtime: NodeRuntime
) -> GenerationOutput:
    runtime.stream_writer(ProgressEvent(step="generating", section=section))

    return call_generator(
        runtime,
        SectionDraft,
        messages,
        sections=[section],
        read_sections=lambda draft: {section: draft.items},
    )

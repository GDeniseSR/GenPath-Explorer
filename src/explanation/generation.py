"""The contract of the step that writes the explanation.

A writer is the function behind the "generate" node of the explanation graph. It
receives GenerationInput, calls the model with call_generator and returns a
GenerationOutput. Nothing else in the graph depends on how it writes.
"""

import operator
import time
from collections.abc import Callable
from typing import Annotated, TypedDict

from langchain_core.messages import BaseMessage

from src.api.models.explanation_models import FallbackEvent, ModelChoice, ProviderError
from src.explanation import config
from src.explanation.chat_models import ModelCallError, OutOfTimeError, ask_model
from src.explanation.dependencies import NodeRuntime
from src.explanation.facts import Facts
from src.explanation.sections import Section
from src.explanation.tracing import current_span


class GenerationInput(TypedDict):
    facts: Facts


class GenerationOutput(TypedDict):
    # With a function in Annotated, a field starts empty (the graph can skip this
    # step) and what later nodes write is merged with it instead of replacing it.
    sections: Annotated[dict[Section, str], operator.or_]  # Written by the model.
    model_errors: Annotated[list[ProviderError], operator.add]
    timed_out_sections: Annotated[list[Section], operator.add]
    fallbacks: Annotated[list[FallbackEvent], operator.add]


Writer = Callable[[GenerationInput, NodeRuntime], GenerationOutput]


def call_generator(
    runtime: NodeRuntime,
    messages: list[BaseMessage],
    *,
    sections: list[Section],
    read_sections: Callable[[str], dict[Section, str]] | None = None,
    choice: ModelChoice | None = None,
    max_output_tokens: int = config.MAX_OUTPUT_TOKENS,
    timeout_seconds: float = config.GENERATOR_TIMEOUT_SECONDS,
    run_name: str | None = None,
) -> GenerationOutput:
    """One call to the generator. Its answer, or its problem, as a GenerationOutput.

    sections are the ones this call has to write: they are reported if the time runs out.
    run_name is the name of the call in the traces.
    read_sections splits the plain-text answer into sections (see read_marked_sections). It
    raises InvalidOutputError when a section is missing, which ask_model treats as an
    "invalid_output": one retry, then the fallback chain. Without it, the whole answer is
    the only section of the call.
    """

    dependencies = runtime.context
    dependencies.stop_if_cancelled()
    model_choice = choice or dependencies.generator
    # The name of the call in the traces.
    run_name = run_name or (f"write {sections[0]}" if len(sections) == 1 else "write all sections")

    try:
        written = ask_model(
            model_choice,
            messages,
            parse=read_sections or (lambda text: {sections[0]: text}),
            run_name=run_name,
            create_model=dependencies.create_model,
            timeout_seconds=timeout_seconds,
            deadline=dependencies.deadline,
            max_output_tokens=max_output_tokens,
            cancelled=dependencies.cancelled,
        )
    except OutOfTimeError as error:
        current_span().event(
            "out_of_time", run_name=run_name, sections=sections,
            seconds_left=round(dependencies.deadline - time.monotonic(), 1),
            cause=repr(error.__cause__) if error.__cause__ else "deadline reached before or between attempts",
        )
        return _output(timed_out_sections=sections)
    except ModelCallError as error:
        current_span().event("model_failed", model=error.choice.model_id, kind=error.kind, failures=error.failures)
        return _output(model_errors=[error.report("generator")])

    return _output(sections={section: text for section, text in written.items() if text})


def describe_output(output: GenerationOutput) -> dict:
    """A generation output as plain facts, for the traces."""

    return {
        "sections_written": {name: len(text) for name, text in output["sections"].items()},
        "timed_out_sections": output["timed_out_sections"],
        "model_errors": [f"{e.provider}/{e.model_id}: {e.kind}" for e in output["model_errors"]],
        "fallbacks": len(output.get("fallbacks", [])),
    }


def merge_outputs(outputs: list[GenerationOutput]) -> GenerationOutput:
    """The outputs of several calls as one."""

    return _output(
        sections={name: items for output in outputs for name, items in output["sections"].items()},
        model_errors=[error for output in outputs for error in output["model_errors"]],
        timed_out_sections=[name for output in outputs for name in output["timed_out_sections"]],
        fallbacks=[event for output in outputs for event in output.get("fallbacks", [])],
    )


def _output(
    sections: dict[Section, str] | None = None,
    model_errors: list[ProviderError] | None = None,
    timed_out_sections: list[Section] | None = None,
    fallbacks: list[FallbackEvent] | None = None,
) -> GenerationOutput:
    return GenerationOutput(
        sections=sections or {},
        model_errors=model_errors or [],
        timed_out_sections=timed_out_sections or [],
        fallbacks=fallbacks or [],
    )
"""The contract of the step that writes the explanation.

A writer is the function behind the "generate" node of the explanation graph. It
receives GenerationInput, calls the model with call_generator and returns a
GenerationOutput. Nothing else in the graph depends on how it writes.
"""

import operator
from collections.abc import Callable
from typing import Annotated, Any, TypedDict

from langchain_core.messages import BaseMessage
from pydantic import BaseModel

from src.api.models.explanation_models import FallbackEvent, ModelChoice, ProviderError
from src.explanation import config
from src.explanation.chat_models import ModelCallError, OutOfTimeError, ask_model
from src.explanation.dependencies import NodeRuntime
from src.explanation.sections import Section
from src.facts import Facts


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


def call_generator[DraftType: BaseModel](
    runtime: NodeRuntime,
    messages: list[BaseMessage],
    *,
    sections: list[Section],
    schema: type[DraftType] | None = None,
    read_sections: Callable[[Any], dict[Section, str]] | None = None,
    choice: ModelChoice | None = None,
    max_output_tokens: int = config.MAX_OUTPUT_TOKENS,
    timeout_seconds: float = config.GENERATOR_TIMEOUT_SECONDS,
) -> GenerationOutput:
    """One call to the generator. Its answer, or its problem, as a GenerationOutput.

    sections are the ones this call has to write: they are reported if the time runs out.
    read_sections takes them out of the answer (optional for a single plain-text section).
    """

    dependencies = runtime.context
    dependencies.stop_if_cancelled()
    model_choice = choice or dependencies.generator
    run_name = f"write {', '.join(sections)}"

    try:
        if schema is None:
            reply = ask_model(
                model_choice,
                messages,
                run_name=run_name,
                create_model=dependencies.create_model,
                timeout_seconds=timeout_seconds,
                deadline=dependencies.deadline,
                max_output_tokens=max_output_tokens,
                cancelled=dependencies.cancelled,
            )
            written = read_sections(reply) if read_sections else {sections[0]: reply}
        else:
            assert read_sections is not None
            draft = ask_model(
                model_choice,
                messages,
                schema=schema,
                run_name=run_name,
                create_model=dependencies.create_model,
                timeout_seconds=timeout_seconds,
                deadline=dependencies.deadline,
                max_output_tokens=max_output_tokens,
                cancelled=dependencies.cancelled,
            )
            written = read_sections(draft)
    except OutOfTimeError:
        return _output(timed_out_sections=sections)
    except ModelCallError as error:
        return _output(model_errors=[error.report("generator")])

    return _output(sections={section: text for section, text in written.items() if text})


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
"""The contract of the step that writes the explanation.

A writer is the function behind the "generate" node of the explanation graph. It
receives GenerationInput, calls the model with call_generator and returns a
GenerationOutput. Nothing else in the graph depends on how it writes.
"""

import operator
from collections.abc import Callable
from typing import Annotated, TypedDict

from langchain_core.messages import BaseMessage
from pydantic import BaseModel

from src.api.models.explanation_models import ProviderError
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
    sections: Annotated[dict[Section, list[str]], operator.or_]  # Written by the model.
    model_errors: Annotated[list[ProviderError], operator.add]
    timed_out_sections: Annotated[list[Section], operator.add]


Writer = Callable[[GenerationInput, NodeRuntime], GenerationOutput]


def call_generator[DraftType: BaseModel](
    runtime: NodeRuntime,
    schema: type[DraftType],
    messages: list[BaseMessage],
    *,
    sections: list[Section],
    read_sections: Callable[[DraftType], dict[Section, list[str]]],
) -> GenerationOutput:
    """One call to the generator. Its answer, or its problem, as a GenerationOutput.

    sections are the ones this call has to write: they are reported if the time runs out.
    read_sections takes them out of the answer.
    """

    dependencies = runtime.context
    dependencies.stop_if_cancelled()

    try:
        draft = ask_model(
            dependencies.generator,
            schema,
            messages,
            run_name=f"write {', '.join(sections)}",
            create_model=dependencies.create_model,
            timeout_seconds=config.GENERATOR_TIMEOUT_SECONDS,
            deadline=dependencies.deadline,
        )
    except OutOfTimeError:
        return _output(timed_out_sections=sections)
    except ModelCallError as error:
        return _output(model_errors=[error.report("generator")])

    written = read_sections(draft)
    return _output(sections={section: items for section, items in written.items() if items})


def merge_outputs(outputs: list[GenerationOutput]) -> GenerationOutput:
    """The outputs of several calls as one."""

    return _output(
        sections={name: items for output in outputs for name, items in output["sections"].items()},
        model_errors=[error for output in outputs for error in output["model_errors"]],
        timed_out_sections=[name for output in outputs for name in output["timed_out_sections"]],
    )


def _output(
    sections: dict[Section, list[str]] | None = None,
    model_errors: list[ProviderError] | None = None,
    timed_out_sections: list[Section] | None = None,
) -> GenerationOutput:
    return GenerationOutput(
        sections=sections or {},
        model_errors=model_errors or [],
        timed_out_sections=timed_out_sections or [],
    )

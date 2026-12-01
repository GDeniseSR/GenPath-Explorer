"""Runs the explanation graph and reports what happens."""

from collections.abc import Iterator

from src.api.models.explanation_models import (
    ExplanationCancelled,
    ExplanationFailure,
    ExplanationResponse,
    FallbackEvent,
    ProgressEvent,
)
from src.explanation.cancellation import ExplanationCancelledError
from src.explanation.dependencies import ExplanationDependencies
from src.explanation.graph import build_explanation_graph
from src.explanation.section_writer import write_explanation
from src.facts import Facts

ExplanationEvent = (
    ProgressEvent | FallbackEvent | ExplanationResponse | ExplanationFailure | ExplanationCancelled
)
# To write the explanation in another way, change the writer here.
explanation_graph = build_explanation_graph(writer=write_explanation)


def stream_explanation(
    facts: Facts, data_version: int, dependencies: ExplanationDependencies
) -> Iterator[ExplanationEvent]:
    """Progress events while the graph runs, and one final event."""

    final_state = {}

    try:
        stream = explanation_graph.stream(
            {"facts": facts, "data_version": data_version},
            context=dependencies,
            config={"run_name": "explanation"},  # The name of the trace.
            stream_mode=["custom", "values"],
        )
        for mode, chunk in stream:
            if mode == "custom":
                yield chunk
            else:
                final_state = chunk
    except ExplanationCancelledError:
        yield ExplanationCancelled()
        return

    yield final_state["result"]

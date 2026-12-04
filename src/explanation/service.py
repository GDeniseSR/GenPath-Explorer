"""Runs the explanation graph and reports what happens."""

import sys
import time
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
from src.explanation.facts import Facts
from src.explanation.graph import build_explanation_graph
from src.explanation.section_writer import write_explanation
from src.explanation.tags import trace_summary
from src.explanation.tracing import TraceRun, errors_for_trace

ExplanationEvent = (
    ProgressEvent | FallbackEvent | ExplanationResponse | ExplanationFailure | ExplanationCancelled
)
# To write the explanation in another way, change the writer here.
explanation_graph = build_explanation_graph(writer=write_explanation)


def stream_explanation(
    facts: Facts, data_version: int, dependencies: ExplanationDependencies
) -> Iterator[ExplanationEvent]:
    """Progress events while the graph runs, and one final event."""

    generator, judge = dependencies.generator, dependencies.judge
    run = TraceRun(
        "explanation",  # The name of the trace.
        inputs={
            "generator": f"{generator.provider}/{generator.model_id}",
            "judge": f"{judge.provider}/{judge.model_id}" if judge else None,
            "pathways": len(facts["pathways"]),
            "cell_types": len(facts["cell_types"]),
            "recurring_genes": len(facts["recurring_genes"]),
            "max_corrections": dependencies.max_corrections,
            "time_budget_seconds": round(dependencies.deadline - time.monotonic(), 1),
        },
    )
    final_state = {}

    try:
        try:
            stream = explanation_graph.stream(
                {"facts": facts, "data_version": data_version},
                context=dependencies,
                stream_mode=["custom", "values"],
            )
            for mode, chunk in run.iterate(stream):
                if mode == "custom":
                    yield chunk
                else:
                    final_state = chunk
        except ExplanationCancelledError:
            run.root.outputs({"result": "cancelled"})
            run.finish_trace(
                request_preview="explanation", response_preview="cancelled", result="cancelled"
            )
            run.close()
            yield ExplanationCancelled()
            return

        result = final_state["result"]
        _describe_result(run, result, final_state.get("tag_stats", []))
        run.close()
        yield result
    finally:
        run.close(sys.exc_info()[1])  # Does nothing if it is already closed.


def _describe_result(
    run: TraceRun, result: ExplanationResponse | ExplanationFailure, tag_stats: list[dict]
) -> None:
    """The verdict in the root span, and the tags and previews that the trace list shows.

    The tag metrics are scores of the trace, so the list can show and sort them without opening it.
    """

    tag_metrics = trace_summary(tag_stats)
    run.log_scores(tag_metrics, source_id="tags")  # Before close(), which comes after this function.

    if isinstance(result, ExplanationFailure):
        run.root.outputs(
            {"result": "failure", "errors": [e.model_dump() for e in result.errors], "tag_metrics": tag_metrics}
        )
        run.finish_trace(
            request_preview="explanation",
            response_preview=f"failure: {result.error.kind}",
            result="failure",
        )
        return

    verification = result.verification
    verdict = "verified" if verification.verified else "with errors"
    run.root.outputs(
        {
            "result": verdict,
            "corrections_used": verification.corrections_used,
            "judge_used": verification.judge_used,
            "fallbacks": len(result.fallbacks),
            "time_limit": result.time_limit,
            "remaining_errors": errors_for_trace(verification.errors),
            "tag_metrics": tag_metrics,
            "text": result.text,
        }
    )
    run.finish_trace(
        request_preview=f"{len(result.facts['pathways'])} pathways",
        response_preview=f"{verdict}, {verification.corrections_used} corrections",
        result=verdict,
        corrections=verification.corrections_used,
    )

"""Runs the explanation graph and reports what happens."""

import logging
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
from src.logging_setup import new_run_id

logger = logging.getLogger(__name__)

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
    run_id = new_run_id()
    started = time.monotonic()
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
        run_id=run_id,
    )
    final_state = {}
    run.log(
        logger,
        logging.INFO,
        "Explanation started: generator %s/%s, judge %s, %d pathways, %d cell types, "
        "%d recurring genes, %.0f s of budget.",
        generator.provider, generator.model_id,
        f"{judge.provider}/{judge.model_id}" if judge else "none",
        len(facts["pathways"]), len(facts["cell_types"]), len(facts["recurring_genes"]),
        dependencies.deadline - time.monotonic(),
    )

    try:
        try:
            stream = explanation_graph.stream(
                {"facts": facts, "data_version": data_version},
                context=dependencies,
                stream_mode=["custom", "values"],
            )
            for mode, chunk in run.iterate(stream):
                if mode == "custom":
                    _log_event(run, chunk)
                    yield chunk
                else:
                    final_state = chunk
        
        except ExplanationCancelledError:
            run.log(logger, logging.INFO, "Explanation cancelled (%.1f s).", time.monotonic() - started)
            run.root.outputs({"result": "cancelled"})
            run.finish_trace(
                request_preview="explanation", response_preview="cancelled", result="cancelled"
            )
            run.close()
            yield ExplanationCancelled()
            return

        result = final_state["result"]
        _log_result(run, result, time.monotonic() - started)
        _describe_result(run, result, final_state.get("tag_stats", []))
        run.close()
        yield result

    except GeneratorExit:
        # The page closed the connection (or the user left) before the end.
        run.log(logger, logging.WARNING, "Explanation stopped: the client closed the stream (%.1f s).", time.monotonic() - started)
        raise
    except Exception as error:
        # Not a provider problem (those end as a failure event): a bug or a broken installation.
        run.log(
            logger, logging.ERROR, "Explanation crashed after %.1f s.", time.monotonic() - started,
            exc_info=error,
        )
        raise
    finally:
        run.close(sys.exc_info()[1])  # Does nothing if it is already closed.


def _log_event(run: TraceRun, event: ExplanationEvent) -> None:
    """What the user sees as progress, in the log. Fallbacks are important: they cost a model."""

    if isinstance(event, FallbackEvent):
        run.log(
            logger, logging.WARNING,
            "Fallback while %s%s: %s (%s). %s/%s -> %s/%s.",
            event.step,
            f" {event.section}" if event.section else "",
            event.reason, event.message,
            event.from_model.provider, event.from_model.model_id,
            event.to_model.provider, event.to_model.model_id,
        )
    elif isinstance(event, ProgressEvent):
        run.log(
            logger, logging.INFO, "Step: %s%s%s.",
            event.step,
            f" {event.section}" if event.section else "",
            f" {event.correction}" if event.correction else "",
        )


def _log_result(
    run: TraceRun, result: ExplanationResponse | ExplanationFailure, seconds: float
) -> None:
    if isinstance(result, ExplanationFailure):
        run.log(
            logger, logging.ERROR,
            "Explanation failed after %.1f s: %s. All errors: %s",
            seconds,
            f"{result.error.role} {result.error.provider}/{result.error.model_id} "
            f"{result.error.kind}: {result.error.message}",
            [f"{e.role} {e.provider}/{e.model_id} {e.kind}" for e in result.errors],
        )
        return

    verification = result.verification
    run.log(
        logger, logging.INFO,
        "Explanation finished in %.1f s: %s, %d corrections, judge used %s, %d fallbacks, "
        "%d errors left, time limit %s.",
        seconds,
        "verified" if verification.verified else "WITH ERRORS",
        verification.corrections_used,
        verification.judge_used,
        len(result.fallbacks),
        len(verification.errors),
        result.time_limit,
    )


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

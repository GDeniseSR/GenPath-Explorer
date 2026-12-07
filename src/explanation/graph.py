"""The explanation graph: generate, check, judge, evaluate, correct and finalize.

The generate step is injected (see generation.py). Code checks its result and,
optionally, a judge model reviews it. While the best attempt has critical or
serious errors, the model corrects it (up to max_corrections times, while there is
time) and the new text is checked and judged again. The best attempt is returned.
"""

import operator
import time
from typing import Annotated, Literal

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from src.api.models.explanation_models import (
    ExplanationError,
    ExplanationFailure,
    ExplanationResponse,
    ExplanationSectionOut,
    FallbackEvent,
    ModelChoice,
    ProgressEvent,
    TimeLimitReport,
    Verification,
)
from src.explanation import config
from src.explanation.chat_models import ModelCallError, OutOfTimeError, ask_model
from src.explanation.checks import check_explanation, errors_from_judge
from src.explanation.corrections import (
    Attempt,
    correct,
    count_errors,
    has_blocking_errors,
    is_better,
)
from src.explanation.dependencies import ExplanationDependencies, NodeRuntime
from src.explanation.facts import Facts
from src.explanation.generation import GenerationOutput, Writer
from src.explanation.prompts import judge_messages
from src.explanation.schemas import JudgeReport
from src.explanation.sections import (
    SECTION_TITLES,
    complete_sections,
    limitations_text,
    render_text,
)
from src.explanation.tags import KnownNames, TagReport, display_tags, normalize_tags
from src.explanation.tracing import Span, current_span, errors_for_trace, span
from src.pathway_names import prettify_pathways

# Problems of the judge that the user must know about. The others only turn the judge off.
REPORTED_JUDGE_ERRORS = ("rate_limit", "auth", "bad_request", "too_large")


class ExplanationState(GenerationOutput):
    # Input.
    facts: Facts
    data_version: int

    # Written by the nodes after the generation. The checks and the judge replace their
    # errors in every pass, so the corrected text is judged on its own.
    code_errors: list[ExplanationError]
    judge_errors: list[ExplanationError]
    judge_timed_out: bool
    judge_used: bool
    # What the checks fixed in the tags of the model, one summary per check (see tags.trace_summary).
    tag_stats: Annotated[list[dict], operator.add]

    # The correction loop.
    best: Attempt  # The best version so far.
    corrections_used: int
    correction_stopped: bool  # A correction failed: no more are tried.
    needs_correction: bool
    result: ExplanationResponse | ExplanationFailure


# ------------------------------------------------------------------ nodes

def check(state: ExplanationState, runtime: NodeRuntime) -> dict:
    runtime.context.stop_if_cancelled()

    with span(
        f"check ({_version(state)})",
        inputs={"section_lengths": {name: len(text) for name, text in state["sections"].items()}},
    ) as trace:
        # What the model wrote is made reliable first: tags repaired or added, stray tags out.
        # The report of what had to be fixed is the eval of the model: how well it follows the tags.
        # The sections that code fills in (complete_sections) have right tags, so they are not counted.
        report = TagReport()
        known = KnownNames.from_facts(state["facts"])
        written = {
            name: normalize_tags(known, text, report) for name, text in state["sections"].items()
        }
        trace.attributes(tags=report.summary())

        sections = complete_sections(state["facts"], written)
        errors = check_explanation(state["facts"], sections)
        trace.outputs({**errors_for_trace(errors), "tags": report.summary()})
        return {"code_errors": errors, "sections": written, "tag_stats": [report.summary()]}


def judge(state: ExplanationState, runtime: NodeRuntime) -> dict:
    runtime.context.stop_if_cancelled()

    with span(f"judge ({_version(state)})") as trace:
        update = _judge(state, runtime, trace)
        trace.outputs(
            {
                "judge_used": update["judge_used"],
                "judge_timed_out": update["judge_timed_out"],
                "model_errors": [f"{e.provider}/{e.model_id}: {e.kind}" for e in update.get("model_errors", [])],
                "fallbacks": len(update.get("fallbacks", [])),
                "findings": errors_for_trace(update["judge_errors"]),
            }
        )
        return update


def _trace_judge_failure(trace: Span, error: ModelCallError) -> None:
    trace.event(
        "judge_model_failed",
        model=f"{error.choice.provider}/{error.choice.model_id}",
        kind=error.kind,
        reported_to_user=error.kind in REPORTED_JUDGE_ERRORS,
        failures=error.failures,
    )


def _judge(state: ExplanationState, runtime: NodeRuntime, trace: Span) -> dict:
    dependencies = runtime.context

    if dependencies.judge is None or not state["sections"] or state["model_errors"]:
        trace.attributes(
            skipped_because=(
                "no judge model chosen" if dependencies.judge is None
                else "the generator wrote no sections" if not state["sections"]
                else "the generator failed"
            ),
            generator_errors=state["model_errors"],
        )
        return {"judge_used": False, "judge_timed_out": False, "judge_errors": []}

    runtime.stream_writer(ProgressEvent(step="judging"))

    sections = complete_sections(state["facts"], state["sections"])
    text = render_text(state["facts"], sections, include_limitations=False)
    messages = judge_messages(state["facts"], text)

    def call_judge(choice: ModelChoice) -> JudgeReport:
        return ask_model(
            choice,
            messages,
            schema=JudgeReport,
            run_name="judge review",
            create_model=dependencies.create_model,
            timeout_seconds=config.JUDGE_TIMEOUT_SECONDS,
            deadline=dependencies.deadline,
            max_output_tokens=config.JUDGE_OUTPUT_TOKENS,
            cancelled=dependencies.cancelled,
        )

    fallbacks: list[FallbackEvent] = []
    current_choice = dependencies.judge
    report: JudgeReport | None = None

    try:
        report = call_judge(current_choice)
    except OutOfTimeError:
        trace.attributes(skipped_because="out of time")
        return {"judge_used": False, "judge_timed_out": True, "judge_errors": []}
    except ModelCallError as error:
        _trace_judge_failure(trace, error)
        last_error = error
        all_errors = [error]
        for fallback_choice in dependencies.fallback_judges:
            if (
                last_error.kind not in config.FALLBACK_ERROR_KINDS
                or dependencies.deadline - time.monotonic() < config.MIN_CALL_SECONDS
            ):
                break

            if last_error.kind == "too_large" and current_choice.provider == fallback_choice.provider == "groq":
                continue

            event = FallbackEvent(
                step="judging",
                section=None,
                reason=last_error.kind,
                message=last_error.report("judge").message,
                from_model=current_choice,
                to_model=fallback_choice,
            )
            runtime.stream_writer(event)
            fallbacks.append(event)
            current_span().event(
                "fallback",
                reason=last_error.kind,
                from_model=f"{current_choice.provider}/{current_choice.model_id}",
                to_model=f"{fallback_choice.provider}/{fallback_choice.model_id}",
            )
            current_choice = fallback_choice

            try:
                report = call_judge(fallback_choice)
                break
            except OutOfTimeError:
                trace.attributes(skipped_because="out of time (fallback judge)")
                return {"judge_used": False, "judge_timed_out": True, "judge_errors": [], "fallbacks": fallbacks}
            except ModelCallError as fallback_error:
                _trace_judge_failure(trace, fallback_error)
                last_error = fallback_error
                all_errors.append(fallback_error)

        if report is None:
            silent = [e.kind for e in all_errors if e.kind not in REPORTED_JUDGE_ERRORS]
            trace.attributes(
                skipped_because="every judge model failed"
                + (f"; not shown to the user (kinds {silent}): the judge is only turned off" if silent else "")
            )
            # Every failed model is reported (the primary first), not only the last one.
            reported = [e.report("judge") for e in all_errors if e.kind in REPORTED_JUDGE_ERRORS]
            # A judge that was too slow is not an error to show: the text just was not reviewed
            # in time, like when the budget runs out (it is not saved, the next request tries again).
            return {
                "judge_used": False,
                "judge_timed_out": any(e.kind == "timeout" for e in all_errors),
                "judge_errors": [],
                "model_errors": reported,
                "fallbacks": fallbacks,
            }

    return {
        "judge_used": True,
        "judge_timed_out": False,
        "judge_errors": errors_from_judge(
            report, sections, [pathway["pathway_id"] for pathway in state["facts"]["pathways"]]
        ),
        "fallbacks": fallbacks,
    }


def evaluate(state: ExplanationState, runtime: NodeRuntime) -> dict:
    """Keeps the best attempt and decides whether to correct it."""

    dependencies = runtime.context
    dependencies.stop_if_cancelled()

    with span(f"evaluate ({_version(state)})") as trace:
        attempt = Attempt(
            sections=dict(state["sections"]),
            errors=[*state["code_errors"], *state["judge_errors"]],
            judge_used=state["judge_used"],
            judge_timed_out=state.get("judge_timed_out", False),
        )
        previous_best = state.get("best")
        best = previous_best
        improved = is_better(attempt, best)
        if improved:
            best = attempt

        # Each condition on its own, so the trace says which one stopped the corrections.
        conditions = {
            "has_blocking_errors": has_blocking_errors(best["errors"]),
            "no_model_errors": not state["model_errors"],
            "correction_not_failed": not state.get("correction_stopped", False),
            "corrections_left": dependencies.max_corrections - state.get("corrections_used", 0),
            "seconds_left": round(dependencies.deadline - time.monotonic(), 1),
        }
        needs_correction = (
            conditions["has_blocking_errors"]
            and conditions["no_model_errors"]
            and conditions["correction_not_failed"]
            and conditions["corrections_left"] > 0
            and conditions["seconds_left"] >= config.MIN_CALL_SECONDS
        )

        trace.inputs(
            {
                "this_attempt": _counts(attempt),
                "best_before": _counts(previous_best) if previous_best else None,
            }
        )
        trace.outputs(
            {
                "this_attempt_is_better": improved,
                "best_now": _counts(best),
                "decision": "correct" if needs_correction else "finalize",
                "why": _decision_reason(conditions, needs_correction),
                "conditions": conditions,
            }
        )
        return {"best": best, "needs_correction": needs_correction}


def _counts(attempt: Attempt) -> dict:
    critical, serious, minor = count_errors(attempt["errors"])
    return {"critical": critical, "serious": serious, "minor": minor, "judge_used": attempt["judge_used"]}


def _decision_reason(conditions: dict, needs_correction: bool) -> str:
    if needs_correction:
        return "The best attempt still has critical or serious errors, and there are corrections and time left."
    if not conditions["has_blocking_errors"]:
        return "No critical or serious errors."
    if not conditions["no_model_errors"]:
        return "A model failed: no correction is tried."
    if not conditions["correction_not_failed"]:
        return "The last correction failed."
    if conditions["corrections_left"] <= 0:
        return "No corrections left."
    return "Not enough time for another model call."


def finalize(state: ExplanationState, runtime: NodeRuntime) -> dict:
    runtime.context.stop_if_cancelled()

    with span("finalize") as trace:
        update = _finalize(state)
        result = update["result"]
        response = result if isinstance(result, ExplanationResponse) else result.partial
        trace.outputs(
            {
                "result": "explanation" if isinstance(result, ExplanationResponse) else "failure",
                "verified": response.verification.verified if response else None,
                "corrections_used": state.get("corrections_used", 0),
                "text_chars": len(response.text) if response else 0,
                "remaining_errors": errors_for_trace(state["best"]["errors"]) if state.get("best") else None,
                "failure": None if isinstance(result, ExplanationResponse) else result.error.model_dump(),
            }
        )
        return update


def _finalize(state: ExplanationState) -> dict:
    best = state["best"]  # The best attempt, not necessarily the last one.
    sections = complete_sections(state["facts"], best["sections"])

    # The only place where the ids become readable names: the checks, the judge and the
    # corrections have already seen the raw ids. The tags stay for the interface: a pathway
    # becomes <pw id="HALLMARK_X">X</pw>. The excerpts follow the text, so the interface can
    # still find them in it, and the messages (no tags) have their ids replaced. The facts keep the raw ids.
    pathway_ids = [pathway["pathway_id"] for pathway in state["facts"]["pathways"]]
    known_pathways = frozenset(pathway_ids)
    errors = [
        error.model_copy(
            update={
                "message": prettify_pathways(error.message, pathway_ids),
                "excerpt": display_tags(error.excerpt, known_pathways) if error.excerpt else None,
            }
        )
        for error in best["errors"]
    ]

    output_sections = [
        ExplanationSectionOut(
            id=section,
            title=SECTION_TITLES[section],
            text=display_tags(body.strip(), known_pathways),
        )
        for section, body in sections.items()
    ]
    output_sections.append(
        ExplanationSectionOut(
            id="limitations",
            title="Limitaciones",
            text=display_tags(limitations_text(state["facts"]), known_pathways),
        )
    )

    response = ExplanationResponse(
        data_version=state["data_version"],
        text=display_tags(render_text(state["facts"], sections), known_pathways),
        sections=output_sections,
        verification=Verification(
            verified=not has_blocking_errors(best["errors"]),
            judge_used=best["judge_used"],
            corrections_used=state.get("corrections_used", 0),
            errors=errors,
        ),
        facts=state["facts"],
        time_limit=_time_limit_report(state, best),
        fallbacks=state.get("fallbacks", []),
    )
    
    if not state["model_errors"]:
        return {"result": response}

    failure = ExplanationFailure(
        error=state["model_errors"][0],
        errors=state["model_errors"],
        partial=response if state["sections"] else None,
    )
    return {"result": failure}


# ------------------------------------------------------------------ graph

def needs_generation(state: ExplanationState) -> Literal["generate", "check"]:
    """No model is called when there are no pathways to explain."""

    return "generate" if state["facts"]["pathways"] else "check"


def route_after_evaluate(state: ExplanationState) -> Literal["correct", "finalize"]:
    return "correct" if state["needs_correction"] else "finalize"


def build_explanation_graph(writer: Writer) -> CompiledStateGraph:
    builder = StateGraph(ExplanationState, context_schema=ExplanationDependencies)

    builder.add_node("generate", writer)
    builder.add_node("check", check)
    builder.add_node("judge", judge)
    builder.add_node("evaluate", evaluate)
    builder.add_node("correct", correct)
    builder.add_node("finalize", finalize)

    builder.add_conditional_edges(START, needs_generation)
    builder.add_edge("generate", "check")
    builder.add_edge("check", "judge")
    builder.add_edge("judge", "evaluate")
    builder.add_conditional_edges("evaluate", route_after_evaluate)
    builder.add_edge("correct", "check")
    builder.add_edge("finalize", END)

    return builder.compile()


# ------------------------------------------------------------------ helpers

def _version(state: ExplanationState) -> str:
    """Which text a check, judge or evaluate step is about, for the names in the traces."""

    used = state.get("corrections_used", 0)
    if state.get("correction_stopped"):
        return "after failed correction"
    return f"after correction {used}" if used else "original"


def _time_limit_report(state: ExplanationState, best: Attempt) -> TimeLimitReport | None:
    timed_out_sections = state["timed_out_sections"]
    judge_timed_out = best["judge_timed_out"]

    if not timed_out_sections and not judge_timed_out:
        return None

    return TimeLimitReport(
        sections_filled_by_code=timed_out_sections,
        judge_timed_out=judge_timed_out,
    )

"""The explanation graph: generate, check, judge, evaluate, correct and finalize.

The generate step is injected (see generation.py). Code checks its result and,
optionally, a judge model reviews it. While the best attempt has critical or
serious errors, the model corrects it (up to max_corrections times, while there is
time) and the new text is checked and judged again. The best attempt is returned.
"""

import time
from typing import Literal

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from src.api.models.explanation_models import (
    ExplanationError,
    ExplanationFailure,
    ExplanationResponse,
    FallbackEvent,
    ModelChoice,
    ProgressEvent,
    TimeLimitReport,
    Verification,
)
from src.explanation import config
from src.explanation.chat_models import ModelCallError, OutOfTimeError, ask_model
from src.explanation.checks import check_explanation, errors_from_judge
from src.explanation.corrections import Attempt, correct, has_blocking_errors, is_better
from src.explanation.dependencies import ExplanationDependencies, NodeRuntime
from src.explanation.generation import GenerationOutput, Writer
from src.explanation.pathway_names import prettify_pathways
from src.explanation.prompts import judge_messages
from src.explanation.schemas import JudgeReport
from src.explanation.sections import complete_sections, render_text
from src.facts import Facts

# Problems of the judge that the user must know about. The others only turn the judge off.
REPORTED_JUDGE_ERRORS = ("rate_limit", "auth", "bad_request")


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

    # The correction loop.
    best: Attempt  # The best version so far.
    corrections_used: int
    correction_stopped: bool  # A correction failed: no more are tried.
    needs_correction: bool
    result: ExplanationResponse | ExplanationFailure


# ------------------------------------------------------------------ nodes

def check(state: ExplanationState, runtime: NodeRuntime) -> dict:
    runtime.context.stop_if_cancelled()

    sections = complete_sections(state["facts"], state["sections"])
    return {"code_errors": check_explanation(state["facts"], sections)}


def judge(state: ExplanationState, runtime: NodeRuntime) -> dict:
    dependencies = runtime.context
    dependencies.stop_if_cancelled()

    if dependencies.judge is None or not state["sections"] or state["model_errors"]:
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
            run_name="review",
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
        return {"judge_used": False, "judge_timed_out": True, "judge_errors": []}
    except ModelCallError as error:
        last_error = error
        all_errors = [error]
        for fallback_choice in dependencies.fallback_judges:
            if (
                last_error.kind not in config.FALLBACK_ERROR_KINDS
                or dependencies.deadline - time.monotonic() < config.MIN_CALL_SECONDS
            ):
                break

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
            current_choice = fallback_choice

            try:
                report = call_judge(fallback_choice)
                break
            except OutOfTimeError:
                return {"judge_used": False, "judge_timed_out": True, "judge_errors": [], "fallbacks": fallbacks}
            except ModelCallError as fallback_error:
                last_error = fallback_error
                all_errors.append(fallback_error)

        if report is None:
            # Every failed model is reported (the primary first), not only the last one.
            reported = [e.report("judge") for e in all_errors if e.kind in REPORTED_JUDGE_ERRORS]
            return {
                "judge_used": False,
                "judge_timed_out": False,
                "judge_errors": [],
                "model_errors": reported,
                "fallbacks": fallbacks,
            }

    return {
        "judge_used": True,
        "judge_timed_out": False,
        "judge_errors": errors_from_judge(report, sections),
        "fallbacks": fallbacks,
    }


def evaluate(state: ExplanationState, runtime: NodeRuntime) -> dict:
    """Keeps the best attempt and decides whether to correct it."""

    dependencies = runtime.context
    dependencies.stop_if_cancelled()

    attempt = Attempt(
        sections=dict(state["sections"]),
        errors=[*state["code_errors"], *state["judge_errors"]],
        judge_used=state["judge_used"],
        judge_timed_out=state.get("judge_timed_out", False),
    )
    best = state.get("best")
    if is_better(attempt, best):
        best = attempt

    needs_correction = (
        has_blocking_errors(best["errors"])
        and not state["model_errors"]
        and not state.get("correction_stopped", False)
        and state.get("corrections_used", 0) < dependencies.max_corrections
        and dependencies.deadline - time.monotonic() >= config.MIN_CALL_SECONDS
    )
    return {"best": best, "needs_correction": needs_correction}


def finalize(state: ExplanationState, runtime: NodeRuntime) -> dict:
    runtime.context.stop_if_cancelled()

    best = state["best"]  # The best attempt, not necessarily the last one.
    sections = complete_sections(state["facts"], best["sections"])

    # The only place where the ids become readable names: the checks, the judge and the
    # corrections have already seen the raw ids. The messages and excerpts follow the text,
    # so the interface can still find the excerpts in it. The facts keep the raw ids.
    pathway_ids = [pathway["pathway_id"] for pathway in state["facts"]["pathways"]]
    errors = [
        error.model_copy(
            update={
                "message": prettify_pathways(error.message, pathway_ids),
                "excerpt": (
                    prettify_pathways(error.excerpt, pathway_ids) if error.excerpt else None
                ),
            }
        )
        for error in best["errors"]
    ]

    response = ExplanationResponse(
        data_version=state["data_version"],
        text=prettify_pathways(render_text(state["facts"], sections), pathway_ids),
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

def _time_limit_report(state: ExplanationState, best: Attempt) -> TimeLimitReport | None:
    timed_out_sections = state["timed_out_sections"]
    judge_timed_out = best["judge_timed_out"]

    if not timed_out_sections and not judge_timed_out:
        return None

    return TimeLimitReport(
        sections_filled_by_code=timed_out_sections,
        judge_timed_out=judge_timed_out,
    )

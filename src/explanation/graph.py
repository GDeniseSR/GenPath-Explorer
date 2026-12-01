"""The explanation graph: generate, check, judge and finalize.

The generate step is injected (see generation.py). Code checks its result and,
optionally, a judge model reviews it. There is no correction step yet.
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
    FallbackEvent,
    ModelChoice,
    ProgressEvent,
    TimeLimitReport,
    Verification,
)
from src.explanation import config
from src.explanation.chat_models import ModelCallError, OutOfTimeError, ask_model
from src.explanation.checks import check_explanation, errors_from_judge
from src.explanation.dependencies import ExplanationDependencies, NodeRuntime
from src.explanation.generation import GenerationOutput, Writer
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

    # Written by the nodes after the generation.
    errors: Annotated[list[ExplanationError], operator.add]
    judge_timed_out: bool
    judge_used: bool
    result: ExplanationResponse | ExplanationFailure


# ------------------------------------------------------------------ nodes

def check(state: ExplanationState, runtime: NodeRuntime) -> dict:
    runtime.context.stop_if_cancelled()

    sections = complete_sections(state["facts"], state["sections"])
    return {"errors": check_explanation(state["facts"], sections)}


def judge(state: ExplanationState, runtime: NodeRuntime) -> dict:
    dependencies = runtime.context
    dependencies.stop_if_cancelled()

    if dependencies.judge is None or not state["sections"] or state["model_errors"]:
        return {"judge_used": False}

    runtime.stream_writer(ProgressEvent(step="judging"))

    sections = complete_sections(state["facts"], state["sections"])
    text = render_text(state["facts"], sections)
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
        return {"judge_used": False, "judge_timed_out": True}
    except ModelCallError as error:
        last_error = error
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
                return {"judge_used": False, "judge_timed_out": True, "fallbacks": fallbacks}
            except ModelCallError as fallback_error:
                last_error = fallback_error

        if report is None:
            reported = last_error.kind in REPORTED_JUDGE_ERRORS
            return {
                "judge_used": False,
                "model_errors": [last_error.report("judge")] if reported else [],
                "fallbacks": fallbacks,
            }

    return {
        "judge_used": True,
        "errors": errors_from_judge(report, sections),
        "fallbacks": fallbacks,
    }


def finalize(state: ExplanationState, runtime: NodeRuntime) -> dict:
    runtime.context.stop_if_cancelled()

    sections = complete_sections(state["facts"], state["sections"])
    response = ExplanationResponse(
        data_version=state["data_version"],
        text=render_text(state["facts"], sections),
        verification=Verification(
            verified=not any(e.severity in ("critical", "serious") for e in state["errors"]),
            judge_used=state["judge_used"],
            corrections_used=0,
            errors=state["errors"],
        ),
        facts=state["facts"],
        time_limit=_time_limit_report(state),
        fallbacks=state.get("fallbacks", []),
    )

    if not state["model_errors"]:
        return {"result": response}

    failure = ExplanationFailure(
        error=state["model_errors"][0],
        partial=response if state["sections"] else None,
    )
    return {"result": failure}


# ------------------------------------------------------------------ graph

def needs_generation(state: ExplanationState) -> Literal["generate", "check"]:
    """No model is called when there are no pathways to explain."""

    return "generate" if state["facts"]["pathways"] else "check"


def build_explanation_graph(writer: Writer) -> CompiledStateGraph:
    builder = StateGraph(ExplanationState, context_schema=ExplanationDependencies)

    builder.add_node("generate", writer)
    builder.add_node("check", check)
    builder.add_node("judge", judge)
    builder.add_node("finalize", finalize)

    builder.add_conditional_edges(START, needs_generation)
    builder.add_edge("generate", "check")
    builder.add_edge("check", "judge")
    builder.add_edge("judge", "finalize")
    builder.add_edge("finalize", END)

    return builder.compile()


# ------------------------------------------------------------------ helpers

def _time_limit_report(state: ExplanationState) -> TimeLimitReport | None:
    timed_out_sections = state["timed_out_sections"]
    judge_timed_out = state.get("judge_timed_out", False)

    if not timed_out_sections and not judge_timed_out:
        return None

    return TimeLimitReport(
        sections_filled_by_code=timed_out_sections,
        judge_timed_out=judge_timed_out,
    )

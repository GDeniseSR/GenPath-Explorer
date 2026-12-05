"""Optional MLflow traces of the explanations: what each step did and why.

MLflow is a development dependency. Without it (for example in the PyInstaller build) every
function here does nothing, and the application never imports it. A problem with MLflow
never stops an explanation either.

The steps are written by hand and not with mlflow.langchain.autolog(): the autolog records
every internal runnable of LangChain and LangGraph, which buries the real steps. The model calls
are the exception: they are recorded by the autolog of the provider SDKs (mlflow.groq and
mlflow.gemini), which sees every real request with its full prompt and its full response.
This is the shape of a trace (one level per real step, a number in the name when it repeats):

    explanation                        models, pathways, deadline -> verified, versions, errors
    |- generate                        mode (by section / single call), sections, fallbacks
    |  |- write similarities           a model call: attempts and retries as events
    |  |  |- Completions               one real request (SDK autolog): messages, answer, tokens
    |  |  `- Completions               ... one for every attempt
    |  |- write differences
    |  |- write common_genes
    |  `- write summary
    |- check (original)
    |  |- invented content             unknown pathways, genes and numbers found
    |  `- omissions                    pathways and genes that the text does not mention
    |- judge (original)
    |  `- judge review                 a model call, and the findings of the judge
    |- evaluate (original)             errors against the best attempt, and why it corrects or not
    |- correct 1                       errors sent to the model, sections rewritten, fallbacks
    |  `- rewrite sections             a model call
    |- check (after correction 1) ...  and so on, until no blocking errors or no corrections left
    `- finalize                        the final verdict
"""

import contextvars
import logging
import os
from collections.abc import Generator, Iterable, Iterator
from contextlib import contextmanager
from importlib.util import find_spec
from typing import Any, Literal

from src.explanation import config
from src.logging_setup import run_id_var
from src.paths import APP_DATA_DIR

logger = logging.getLogger(__name__)

# The texts are never cut: a prompt or an answer that is not complete is useless to debug.
MAX_LISTED_ITEMS = 30

_enabled = False

# Providers whose requests are recorded by the autolog of their SDK.
_autologged_providers: set[str] = set()


# ------------------------------------------------------------------ setup

def enable_tracing():
    """Records the explanations from now on. The traces stay in the application data folder,
    unless MLFLOW_TRACKING_URI is set."""

    global _enabled

    if not config.TRACING_ENABLED:
        logger.info("Tracing is off (TRACING_ENABLED is False).")
        return
    if find_spec("mlflow") is None:
        logger.info("Tracing is off (mlflow is not installed).")
        return

    try:
        # MLflow sends usage data of its own by default. Set it before the import.
        os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")

        import mlflow

        if "MLFLOW_TRACKING_URI" not in os.environ:
            mlflow.set_tracking_uri(f"sqlite:///{(APP_DATA_DIR / 'mlflow.db').as_posix()}")

            if mlflow.get_experiment_by_name(config.MLFLOW_EXPERIMENT) is None:
                mlflow.create_experiment(
                    config.MLFLOW_EXPERIMENT,
                    artifact_location=(APP_DATA_DIR / "mlflow-artifacts").as_uri(),
                )

        mlflow.set_experiment(config.MLFLOW_EXPERIMENT)
        _enabled = True
        _enable_provider_autologs()
        logger.info(
            "Tracing is on: experiment %r, tracking %s, SDK autolog for %s.",
            config.MLFLOW_EXPERIMENT,
            mlflow.get_tracking_uri(),
            sorted(_autologged_providers) or "no provider",
        )
    except Exception:
        logger.warning("MLflow tracing could not be enabled.", exc_info=True)


def provider_autologged(provider: str) -> bool:
    """Whether the real requests to this provider are recorded as spans by the SDK autolog."""

    return _enabled and provider in _autologged_providers


def _enable_provider_autologs() -> None:
    """The requests of the provider SDKs, one span each, with the full prompt and answer.
    """

    try:
        import mlflow.groq

        mlflow.groq.autolog()
        _autologged_providers.add("groq")
    except Exception:
        logger.warning("The autolog of the Groq SDK could not be enabled.", exc_info=True)

    try:
        import mlflow.gemini

        mlflow.gemini.autolog()
        _autologged_providers.add("gemini")
    except Exception:
        logger.warning("The autolog of the Gemini SDK could not be enabled.", exc_info=True)
        return

    _remove_duplicate_gemini_spans()


def _remove_duplicate_gemini_spans() -> None:
    """One span for each Gemini request, not two.

    MLflow records Models.generate_content and, inside it, Models._generate_content. It does so
    because generate_content may call _generate_content again and again (automatic function
    calling). This application has no tools, so the inner span is an exact copy of the outer one.
    The original _generate_content is put back; generate_content stays recorded.
    """

    try:
        from google.genai.models import AsyncModels, Models
        from mlflow.utils import gorilla

        for cls in (Models, AsyncModels):
            original = gorilla.get_original_attribute(
                cls, "_generate_content", bypass_descriptor_protocol=True
            )
            cls._generate_content = original
            
    except Exception:
        logger.warning(
            "The duplicate Gemini spans could not be removed: each request shows twice.",
            exc_info=True,
        )


# ------------------------------------------------------------------ spans

class Span:
    """What the code can write in a span. Every method is safe to call, with or without MLflow."""

    def __init__(self, live: Any = None):
        self._live = live

    def inputs(self, value: Any) -> None:
        self._call("set_inputs", _clean(value))

    def outputs(self, value: Any) -> None:
        self._call("set_outputs", _clean(value))

    def attributes(self, **values: Any) -> None:
        """Small facts that show in the Attributes tab (model, counts, decisions)."""

        self._call("set_attributes", {key: _clean(value) for key, value in values.items()})

    def event(self, name: str, **values: Any) -> None:
        """Something that happened inside the step: a retry, a fallback, a decision."""

        if self._live is None:
            return
        try:
            from mlflow.entities import SpanEvent

            self._live.add_event(SpanEvent(name, attributes=_event_attributes(values)))
        except Exception:
            logger.debug("Trace event skipped.", exc_info=True)

    def tokens(self, input_tokens: int | None, output_tokens: int | None) -> None:
        """The tokens of all the attempts of a call, as plain attributes.

        They are not MLflow's token usage: that one is on the span of each request (written by the
        SDK autolog), and MLflow adds them up for the trace. Writing it here too would count the
        tokens twice.
        """

        if input_tokens is None and output_tokens is None:
            return
        self.attributes(
            tokens_input=input_tokens or 0,
            tokens_output=output_tokens or 0,
            tokens_total=(input_tokens or 0) + (output_tokens or 0),
        )

    def _call(self, method: str, *args: Any) -> None:
        if self._live is None:
            return
        try:
            getattr(self._live, method)(*args)
        except Exception:
            logger.debug("Trace %s skipped.", method, exc_info=True)


_NO_SPAN = Span()


@contextmanager
def span(
    name: str, *, kind: str = "CHAIN", inputs: Any = None, **attributes: Any
) -> Generator[Span]:
    """A step of the trace. kind: CHAIN (default), LLM, PARSER, TOOL..., see mlflow's SpanType.

    A failure inside is recorded in the span (red in the interface) and raised again.
    """

    if not _enabled:
        yield _NO_SPAN
        return

    try:
        import mlflow

        manager = mlflow.start_span(name=name, span_type=kind)
        live = manager.__enter__()
    except Exception:
        logger.debug("Trace span skipped.", exc_info=True)
        yield _NO_SPAN
        return

    handle = Span(live)
    if inputs is not None:
        handle.inputs(inputs)
    if attributes:
        handle.attributes(**attributes)

    try:
        yield handle
    except BaseException as error:
        _close(manager, type(error), error, error.__traceback__)
        raise
    else:
        _close(manager, None, None, None)


def current_span() -> Span:
    """The span that is open in this thread (to add an event from a function that has no span)."""

    if not _enabled:
        return _NO_SPAN
    try:
        import mlflow

        return Span(mlflow.get_current_active_span())
    
    except Exception:  # noqa: BLE001
        return _NO_SPAN


def _close(manager: Any, *exception: Any) -> None:
    try:
        manager.__exit__(*exception)
    except Exception:
        logger.warning("Trace span could not be closed.", exc_info=True)


# ------------------------------------------------------------------ the whole run

class TraceRun:
    """The root span of an explanation that is streamed.

    The explanation is a generator: each next() may run in another thread, and the context of
    a thread is where MLflow looks for the parent of a span. So the whole run goes through one
    copied context, entered again at every step, and every span finds the root as its parent.
    """

    def __init__(self, name: str, inputs: Any, run_id: str = ""):
        self._context = contextvars.copy_context()
        self._manager: Any = None
        self._live: Any = None
        self.root = _NO_SPAN
        self.run_id = run_id

        # Every log line written inside this context carries the id (see logging_setup).
        self._context.run(run_id_var.set, run_id)

        if _enabled:
            self._context.run(self._open, name, inputs)
            self.root.attributes(run_id=run_id)

    def _open(self, name: str, inputs: Any) -> None:
        try:
            import mlflow

            self._manager = mlflow.start_span(name=name, span_type="CHAIN")
            live = self._manager.__enter__()
            self._live = live
            self.root = Span(live)
            self.root.inputs(inputs)
        except Exception:
            self._manager = None
            logger.debug("Trace could not be started.", exc_info=True)

    def iterate[Item](self, items: Iterable[Item]) -> Iterator[Item]:
        """The items of the iterable, produced inside the trace.

        The caller must call close() when it is done, also on errors (a finally block), so a
        trace is never left "in progress".
        """

        # Also without a trace: the context carries the run id of the log lines.
        iterator = iter(items)
        while True:
            try:
                item = self._context.run(next, iterator)
            except StopIteration:
                return
            yield item

    def log(
        self,
        log: logging.Logger,
        level: int,
        message: str,
        *args: Any,
        exc_info: BaseException | None = None,
    ) -> None:
        """A log line with the id of this run, from any thread or generator frame."""

        self._context.run(lambda: log.log(level, message, *args, exc_info=exc_info))

    def close(self, failure: BaseException | None = None) -> None:
        """Ends the root span. Safe to call again. Pass the exception that ended the run, if any."""

        manager, self._manager = self._manager, None
        if manager is None:
            return

        # A client that leaves (GeneratorExit) is not an error of the explanation.
        error = None if isinstance(failure, GeneratorExit) else failure
        exception = (type(error), error, error.__traceback__) if error else (None, None, None)

        try:
            self._context.run(manager.__exit__, *exception)
        except Exception:
            # Developers read these: a trace left "in progress" must say why.
            logger.warning("The root span of the trace could not be closed. Ending it directly.", exc_info=True)
            try:
                self._live.end()
            except Exception:
                logger.warning("The root span of the trace could not be ended.", exc_info=True)

    def log_scores(
        self,
        scores: dict[str, float | int | None],
        *,
        source_id: str,
        source_type: Literal["CODE", "LLM_JUDGE", "HUMAN"] = "CODE",
    ) -> None:
        """Numeric scores of the whole trace (MLflow assessments): the list shows them as
        columns, and they can be sorted and filtered as numbers. Scores that are None are skipped.

        source_type says who gave the scores: "CODE" for checks made by code, "LLM_JUDGE" for a
        model (source_id: its name), "HUMAN" for a person. It can be called several times with
        different sources, as long as it is before close().

        Call it before close(): MLflow does not find a trace that has already been closed.
        """

        if self._manager is None or self._live is None:
            return

        def log():
            try:
                import mlflow
                from mlflow.entities import AssessmentSource

                source = AssessmentSource(source_type=source_type, source_id=source_id)
                for name, value in scores.items():
                    if value is not None:
                        mlflow.log_feedback(
                            trace_id=self._live.trace_id, name=name, value=value, source=source
                        )
            except Exception:
                logger.debug("Trace scores skipped.", exc_info=True)

        self._context.run(log)

    def finish_trace(self, *, request_preview: str, response_preview: str, **tags: str) -> None:
        """Tags and previews of the whole trace, to search and read them in the list."""

        if self._manager is None:
            return

        def update():
            try:
                import mlflow

                mlflow.update_current_trace(
                    tags={key: str(value) for key, value in {**tags, "run_id": self.run_id}.items()},
                    request_preview=request_preview,
                    response_preview=response_preview,
                )
            except Exception:
                logger.debug("Trace tags skipped.", exc_info=True)

        self._context.run(update)


# ------------------------------------------------------------------ data for the spans

def messages_for_trace(messages: list[Any]) -> list[dict[str, str]]:
    """LangChain messages as {"role", "content"}: MLflow shows them as a conversation."""

    roles = {"human": "user", "ai": "assistant", "system": "system"}
    return [
        {"role": roles.get(message.type, message.type), "content": _text(message.content)}
        for message in messages
    ]


def errors_for_trace(errors: list[Any]) -> dict[str, Any]:
    """Counts and the list of errors of an explanation (the ExplanationError of the API)."""

    counts = {"critical": 0, "serious": 0, "minor": 0}
    by_check: dict[str, int] = {}
    for error in errors:
        counts[error.severity] = counts.get(error.severity, 0) + 1
        by_check[error.check] = by_check.get(error.check, 0) + 1

    return {
        "total": len(errors),
        "by_severity": counts,
        "by_check": by_check,
        "errors": [
            {
                "severity": error.severity,
                "check": error.check,
                "section": error.section,
                "message": error.message,
                "excerpt": error.excerpt,
            }
            for error in errors[:MAX_LISTED_ITEMS]
        ],
    }


def _text(content: Any) -> str:
    return content if isinstance(content, str) else str(content)


def _clean(value: Any) -> Any:
    """Plain values only (the traces are JSON). Texts are kept whole."""

    match value:
        case None | bool() | int() | float():
            return value
        case str():
            return value
        case dict():
            return {str(key): _clean(item) for key, item in value.items()}
        case list() | tuple() | set() | frozenset():
            return [_clean(item) for item in value]
        case _ if hasattr(value, "model_dump"):
            return _clean(value.model_dump(mode="json"))
        case _:
            return str(value)


def _event_attributes(values: dict[str, Any]) -> dict[str, Any]:
    cleaned = {key: _clean(value) for key, value in values.items()}
    return {
        key: value if isinstance(value, str | int | float | bool) else str(value)
        for key, value in cleaned.items()
    }

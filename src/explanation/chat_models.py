"""How the models are created and called. The only file with provider-specific code."""

import logging
import random
import re
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Literal, overload

import groq
import httpx2  # The HTTP library of google-genai.
from langchain_core.exceptions import (
    ContextOverflowError,
    ModelAPIError,
    ModelAuthenticationError,
    ModelConnectionError,
    ModelInvalidRequestError,
    ModelNotFoundError,
    ModelPermissionDeniedError,
    ModelRateLimitError,
    ModelTimeoutError,
)
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai.chat_models import ChatGoogleGenerativeAIError
from langchain_groq import ChatGroq
from pydantic import BaseModel

from src.api.models.explanation_models import ModelChoice, ModelErrorKind, ProviderError
from src.api_keys import get_api_key
from src.explanation import config
from src.explanation.cancellation import ExplanationCancelledError
from src.explanation.llm_providers import AllowedProvider
from src.explanation.tracing import Span, messages_for_trace, provider_autologged, span

logger = logging.getLogger(__name__)


# Creates the chat model of a choice with a timeout in seconds and a limit of output tokens.
# Injected into the graph.
ModelFactory = Callable[[ModelChoice, float, int], BaseChatModel]

STRUCTURED_OUTPUT_OPTIONS: dict[AllowedProvider, dict] = {
    "gemini": {"method": "json_schema"},
    "groq": {"method": "json_schema", "strict": True},
}
GEMINI_THINKING_PREFIXES = ("gemini-3", "gemini-4", "gemini-flash")
TRUNCATED_FINISH_REASONS = ("length", "MAX_TOKENS")  # Groq, Gemini.
ERROR_MESSAGES: dict[ModelErrorKind, str] = {
    "rate_limit": "Se ha alcanzado el límite de uso del modelo.",
    "unavailable": "El proveedor o modelo no está disponible.",
    "timeout": "El modelo ha tardado demasiado en responder.",
    "invalid_output": "El modelo no ha respondido con el formato esperado.",
    "auth": "El proveedor ha rechazado la clave de API.",
    "bad_request": "El proveedor ha rechazado la petición. Comprueba el modelo elegido.",
    "too_large": "La petición supera el límite de tamaño del modelo.",
}

RETRY_DELAY_TEXT_PATTERN = re.compile(
    r"(?:retry[-_ ]?(?:in|after|delay)|try again in)[\s:=\"']*"
    r"((?:\d+(?:\.\d+)?\s*(?:(?:ms|milliseconds?|h|hours?|min|minutes?|m|sec|seconds?|s)(?![a-z]))?\s*)+)",
    re.IGNORECASE,
)
# One amount of a delay such as "1m30.5s".
DELAY_PART_PATTERN = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:(ms|milliseconds?|h|hours?|min|minutes?|m|sec|seconds?|s)(?![a-z]))?", re.IGNORECASE
)
DELAY_UNIT_SECONDS = {"ms": 0.001, "h": 3600.0, "m": 60.0, "s": 1.0}


class OutOfTimeError(Exception):
    """There is no time left for the call, or the call took too long."""


class InvalidOutputError(Exception):
    """A text answer that does not have the expected format (raised by a `parse` function)."""


class ModelCallError(Exception):
    def __init__(self, kind: ModelErrorKind, choice: ModelChoice):
        super().__init__(f"{choice.provider}/{choice.model_id}: {kind}")
        self.kind = kind
        self.choice = choice
        self.failures: list[dict] = []  # What each failed attempt said, for the traces.

    def report(self, role: Literal["generator", "judge"]) -> ProviderError:
        """The error as the user receives it."""

        return ProviderError(
            kind=self.kind,
            role=role,
            provider=self.choice.provider,
            model_id=self.choice.model_id,
            message=ERROR_MESSAGES[self.kind],
        )


def create_chat_model(
    choice: ModelChoice, timeout_seconds: float, max_output_tokens: int
) -> BaseChatModel:
    options = {
        "model": choice.model_id,
        "api_key": get_api_key(choice.provider),
        "timeout": timeout_seconds,
        "max_tokens": max_output_tokens,
        # ask_model retries. The retries of the libraries ignore the time budget.
        "max_retries": 0,
    }

    match choice.provider:
        case "gemini":
            if choice.model_id.startswith(GEMINI_THINKING_PREFIXES):
                options["reasoning_effort"] = "low"
            return ChatGoogleGenerativeAI(**options)

        case "groq":
            return ChatGroq(**options, reasoning_effort="low", temperature=0.2)


@overload
def ask_model[SchemaType: BaseModel](
    choice: ModelChoice,
    messages: list[BaseMessage],
    *,
    schema: type[SchemaType],
    run_name: str,
    create_model: ModelFactory,
    timeout_seconds: float,
    deadline: float,
    max_output_tokens: int = config.MAX_OUTPUT_TOKENS,
    cancelled: threading.Event | None = None,
) -> SchemaType: ...


@overload
def ask_model(
    choice: ModelChoice,
    messages: list[BaseMessage],
    *,
    schema: None = None,
    parse: None = None,
    run_name: str,
    create_model: ModelFactory,
    timeout_seconds: float,
    deadline: float,
    max_output_tokens: int = config.MAX_OUTPUT_TOKENS,
    cancelled: threading.Event | None = None,
) -> str: ...


@overload
def ask_model[ParsedType](
    choice: ModelChoice,
    messages: list[BaseMessage],
    *,
    schema: None = None,
    parse: Callable[[str], ParsedType],
    run_name: str,
    create_model: ModelFactory,
    timeout_seconds: float,
    deadline: float,
    max_output_tokens: int = config.MAX_OUTPUT_TOKENS,
    cancelled: threading.Event | None = None,
) -> ParsedType: ...


def ask_model[SchemaType: BaseModel](
    choice: ModelChoice,
    messages: list[BaseMessage],
    *,
    schema: type[SchemaType] | None = None,
    parse: Callable[[str], Any] | None = None,
    run_name: str,
    create_model: ModelFactory,
    timeout_seconds: float,
    deadline: float,
    max_output_tokens: int = config.MAX_OUTPUT_TOKENS,
    cancelled: threading.Event | None = None,
) -> Any:
    """The answer of a model (structured if `schema` is given, text otherwise), with retries.

    With `parse`, the text goes through it and its result is returned. If it raises
    InvalidOutputError the answer is an "invalid_output", like a truncated one.
    run_name is the name of the call in the traces: one span for the whole call, with its
    retries as events. Each real request is a child span (written by the autolog of the provider
    SDK), with the full prompt and the full answer. Every attempt is also in the log.
    Raises OutOfTimeError, ModelCallError or ExplanationCancelledError.
    """

    model_name = f"{choice.provider}/{choice.model_id}"
    inputs: dict[str, Any] = {"model": model_name, "message_count": len(messages)}
    if not provider_autologged(choice.provider):
        # Nothing else records the prompt, so it goes in this span.
        inputs["messages"] = messages_for_trace(messages)

    with span(
        run_name,
        inputs=inputs,
        provider=choice.provider,
        model=choice.model_id,
        structured=schema is not None,
        timeout_seconds=timeout_seconds,
        seconds_left=round(deadline - time.monotonic(), 1),
        max_output_tokens=max_output_tokens,
    ) as trace:
        usage: dict[str, Any] = {"input": 0, "output": 0, "attempts": 0, "failures": []}
        started = time.monotonic()
        try:
            result = _ask_model_with_retries(
                choice, messages, schema, parse, create_model, timeout_seconds, deadline,
                max_output_tokens, cancelled, trace, usage, run_name,
            )
        except ModelCallError as error:
            error.failures = usage["failures"]
            logger.warning(
                "Call '%s' to %s gave up after %d attempt(s), %.1f s: %s.",
                run_name, model_name, usage["attempts"], time.monotonic() - started, error.kind,
            )
            raise
        except OutOfTimeError:
            logger.warning(
                "Call '%s' to %s ran out of time after %d attempt(s), %.1f s.",
                run_name, model_name, usage["attempts"], time.monotonic() - started,
            )
            raise
        except ExplanationCancelledError:
            logger.info("Call '%s' to %s cancelled after %d attempt(s).", run_name, model_name, usage["attempts"])
            raise
        finally:
            trace.attributes(attempts=usage["attempts"])
            trace.tokens(usage["input"], usage["output"])

        logger.info(
            "Call '%s' to %s done: %d attempt(s), %.1f s, %d tokens in, %d out.",
            run_name, model_name, usage["attempts"], time.monotonic() - started,
            usage["input"], usage["output"],
        )
        trace.outputs(result)
        return result


def _ask_model_with_retries(
    choice: ModelChoice,
    messages: list[BaseMessage],
    schema: type[BaseModel] | None,
    parse: Callable[[str], Any] | None,
    create_model: ModelFactory,
    timeout_seconds: float,
    deadline: float,
    max_output_tokens: int,
    cancelled: threading.Event | None,
    trace: Span,
    usage: dict[str, Any],
    run_name: str,
) -> Any:
    model_name = f"{choice.provider}/{choice.model_id}"
    output_tokens = max_output_tokens
    rate_limit_retries = 0
    unavailable_retries = 0
    invalid_retries = 0

    while True:
        if cancelled is not None and cancelled.is_set():
            raise ExplanationCancelledError

        seconds_left = deadline - time.monotonic()
        if seconds_left < config.MIN_CALL_SECONDS:
            raise OutOfTimeError

        model = create_model(choice, min(timeout_seconds, seconds_left), output_tokens)
        runnable = (
            model.with_structured_output(
                schema, include_raw=True, **STRUCTURED_OUTPUT_OPTIONS[choice.provider]
            )
            if schema is not None
            else model
        )

        last_error: Exception | None = None
        usage["attempts"] += 1
        attempt = usage["attempts"]
        attempt_timeout = min(timeout_seconds, seconds_left)
        label = f"'{run_name}' attempt {attempt} to {model_name}"

        logger.info(
            "Call %s: %d messages, %d prompt characters, timeout %.0f s, up to %d output tokens, "
            "%.0f s left.",
            label, len(messages), sum(len(_text(m.content)) for m in messages),
            attempt_timeout, output_tokens, seconds_left,
        )
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug("Prompt of %s:\n%s", label, _messages_for_log(messages))

        attempt_started = time.monotonic()
        try:
            reply = runnable.invoke(messages)
        except Exception as error:
            elapsed = time.monotonic() - attempt_started
            kind = classify_error(error)
            if kind is None:
                # A bug, not a problem of the provider: nothing above handles it, so it is logged here.
                logger.exception(
                    "Call %s failed after %.1f s with an unexpected error.", label, elapsed
                )
                raise
            details = describe_exception(error)
            usage["failures"].append({"attempt": attempt, "kind": kind, **details})
            trace.event("attempt_failed", attempt=attempt, kind=kind, **details)
            logger.warning(
                "Call %s failed after %.1f s: %s. %s", label, elapsed, kind, _details_for_log(details)
            )
            if kind == "timeout":
                if attempt_timeout < timeout_seconds:
                    # The request was cut short by the time budget, not by the model being slow.
                    raise OutOfTimeError from error
                # The model took the whole per-call timeout: never retried, the fallback decides.
                raise ModelCallError(kind, choice) from error
            last_error = error
        else:
            elapsed = time.monotonic() - attempt_started
            if schema is not None:
                raw, parsed = reply["raw"], reply["parsed"]
            else:
                raw, parsed = reply, reply.text.strip()

            _add_usage(usage, raw)
            finish_reason = raw.response_metadata.get("finish_reason")
            trace.attributes(finish_reason=finish_reason)
            logger.info(
                "Call %s answered in %.1f s: finish reason %s, %s, %d characters.",
                label, elapsed, finish_reason, _usage_for_log(raw), len(raw.text or ""),
            )
            if logger.isEnabledFor(logging.DEBUG):
                logger.debug("Answer of %s:\n%s", label, raw.text)

            # A truncated answer can still be parsed, with its text cut off.
            if parsed and not _is_truncated(raw):
                if schema is not None or parse is None:
                    return parsed
                try:
                    return parse(parsed)
                except InvalidOutputError as error:
                    usage["failures"].append({"attempt": attempt, "kind": "invalid_output", "error": str(error)})
                    trace.event("attempt_failed", attempt=attempt, kind="invalid_output",
                                error=f"Unusable answer: {error}", answer=raw.text)
                    logger.warning("Call %s gave an unusable answer: %s", label, error)
            else:
                reason = "Truncated answer" if parsed else "Empty or unparsable answer"
                parsing_error = reply.get("parsing_error") if schema is not None else None
                usage["failures"].append(
                    {"attempt": attempt, "kind": "invalid_output", "error": reason,
                     "parsing_error": str(parsing_error) if parsing_error else None}
                )
                trace.event(
                    "attempt_failed", attempt=attempt, kind="invalid_output", error=reason,
                    finish_reason=finish_reason, parsing_error=parsing_error, answer=raw.text,
                )
                logger.warning(
                    "Call %s gave an unusable answer: %s (finish reason %s, parsing error %s).",
                    label, reason.lower(), finish_reason, parsing_error,
                )
            kind = "invalid_output"

        wait_seconds, give_up_reason = _retry_wait(
            kind, last_error, invalid_retries, rate_limit_retries, unavailable_retries
        )
        if wait_seconds is not None and deadline - time.monotonic() - wait_seconds < config.MIN_CALL_SECONDS:
            give_up_reason = f"no time left for another attempt after waiting {wait_seconds:.1f} s"

        if wait_seconds is None or give_up_reason:
            trace.event("gave_up", kind=kind, reason=give_up_reason)
            logger.warning(
                "Call '%s' to %s: not retrying after %s: %s.", run_name, model_name, kind, give_up_reason
            )
            raise ModelCallError(kind, choice)

        match kind:
            case "invalid_output":
                invalid_retries += 1
                # An invalid answer is usually a cut off one. Reasoning uses the same tokens.
                output_tokens *= 2
            case "rate_limit":
                rate_limit_retries += 1
            case "unavailable":
                unavailable_retries += 1

        trace.event(
            "retry", kind=kind, wait_seconds=round(wait_seconds, 1), next_max_output_tokens=output_tokens
        )
        logger.info(
            "Call '%s' to %s: retrying after %s in %.1f s, with up to %d output tokens.",
            run_name, model_name, kind, wait_seconds, output_tokens,
        )
        _wait_or_cancel(wait_seconds, cancelled)


def _retry_wait(
    kind: ModelErrorKind,
    last_error: Exception | None,
    invalid_retries: int,
    rate_limit_retries: int,
    unavailable_retries: int,
) -> tuple[float | None, str | None]:
    """(seconds to wait, None) if the same model is tried again, or (None, why not).

    - invalid_output: MAX_INVALID_OUTPUT_RETRIES times, after RETRY_WAIT_SECONDS.
    - rate_limit: only if the provider says how long to wait and it is at most
      MAX_RATE_LIMIT_WAIT_SECONDS (and at most MAX_RATE_LIMIT_RETRIES times).
    - unavailable: MAX_UNAVAILABLE_RETRIES times (0 by default), with exponential backoff.
    - anything else (timeout, auth, bad_request, too_large): never.
    """

    match kind:
        case "invalid_output":
            if invalid_retries >= config.MAX_INVALID_OUTPUT_RETRIES:
                return None, "the answer was invalid again"
            return float(config.RETRY_WAIT_SECONDS), None

        case "rate_limit":
            if rate_limit_retries >= config.MAX_RATE_LIMIT_RETRIES:
                return None, "rate limited again"
            retry_after = _extract_retry_after(last_error) if last_error is not None else None
            if retry_after is None:
                return None, "the provider did not say how long to wait"
            if retry_after > config.MAX_RATE_LIMIT_WAIT_SECONDS:
                return None, (
                    f"the provider asks to wait {retry_after:.1f} s "
                    f"(the limit is {config.MAX_RATE_LIMIT_WAIT_SECONDS:.1f} s)"
                )
            return max(0.1, retry_after), None

        case "unavailable":
            if unavailable_retries >= config.MAX_UNAVAILABLE_RETRIES:
                return None, "retries after an unavailable provider are not allowed"
            return _backoff_delay(unavailable_retries + 1), None

        case _:
            return None, f"{kind} errors are not retried"


def describe_exception(error: BaseException) -> dict[str, Any]:
    """What a provider said, as plain values for the traces: type, message, status, body, headers."""

    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None) or getattr(error, "headers", None)
    details: dict[str, Any] = {
        "error_type": f"{type(error).__module__}.{type(error).__qualname__}",
        "error": str(error)[:2000],
        "status_code": getattr(error, "status_code", None) or getattr(response, "status_code", None),
        "body": getattr(error, "body", None),
        "retry_after": _get_header(headers, "retry-after") or _get_header(headers, "retry-after-ms"),
        "request_id": _get_header(headers, "x-request-id"),
        **_describe_cause(error),
    }
    return {key: value for key, value in details.items() if value is not None}


def _describe_cause(error: BaseException) -> dict[str, Any]:
    """The cause of an error, without repeating its message.

    Libraries often re-raise a provider error wrapping the same text (google-genai's
    ServerError becomes langchain's GoogleAPIError). Then only the type of the cause is
    kept, so the trace shows the message once. If the cause says something else, both are kept.
    """

    cause = error.__cause__
    if cause is None:
        return {}

    cause_type = f"{type(cause).__module__}.{type(cause).__qualname__}"
    cause_message = str(cause).strip()
    error_message = str(error).strip()
    if not cause_message or cause_message in error_message or error_message in cause_message:
        return {"cause_type": cause_type}
    return {"cause_type": cause_type, "cause": cause_message[:2000]}


def _text(content: Any) -> str:
    return content if isinstance(content, str) else str(content)


def _messages_for_log(messages: list[BaseMessage]) -> str:
    return "\n".join(f"[{message.type}] {_text(message.content)}" for message in messages)


def _details_for_log(details: dict[str, Any]) -> str:
    """The facts of a failed request that matter when reading a log, on one line."""

    parts = [
        f"{name}={details[name]}"
        for name in ("error_type", "status_code", "retry_after", "request_id")
        if name in details
    ]
    parts.append(f"message: {str(details.get('error', ''))[:500]}")
    if details.get("body"):
        parts.append(f"body: {str(details['body'])[:500]}")
    return ", ".join(parts)


def _usage_for_log(raw: BaseMessage) -> str:
    metadata = getattr(raw, "usage_metadata", None) or {}
    text = f"{metadata.get('input_tokens', '?')} tokens in, {metadata.get('output_tokens', '?')} out"
    reasoning = (metadata.get("output_token_details") or {}).get("reasoning")
    return f"{text} ({reasoning} of reasoning)" if reasoning else text


def _add_usage(usage: dict[str, Any], raw: BaseMessage) -> None:
    """The tokens of every attempt count: a retried call is paid again."""

    metadata = getattr(raw, "usage_metadata", None) or {}
    usage["input"] += metadata.get("input_tokens", 0)
    usage["output"] += metadata.get("output_tokens", 0)


def classify_error(error: Exception) -> ModelErrorKind | None:
    """One name for each problem, whatever the provider. None for unknown errors.

    The order matters: some of these classes inherit from classes further down.
    """

    match error:
        case groq.APITimeoutError() | httpx2.TimeoutException() | ModelTimeoutError():
            return "timeout"
        case ModelAPIError() if _is_deadline_exceeded(error):
            # Gemini answers 504 DEADLINE_EXCEEDED when the timeout we send (X-Server-Timeout) expires.
            return "timeout"
        case groq.APIStatusError(status_code=413):
            return "too_large"
        case (groq.RateLimitError() | ModelRateLimitError()) if _is_too_large_error(error):
            return "too_large"
        case groq.RateLimitError() | ModelRateLimitError():
            return "rate_limit"
        case groq.BadRequestError() if "json_validate_failed" in str(error):
            return "invalid_output"
        case (
            groq.AuthenticationError()
            | groq.PermissionDeniedError()
            | ModelAuthenticationError()
            | ModelPermissionDeniedError()
        ):
            return "auth"
        case (
            groq.BadRequestError()
            | groq.NotFoundError()
            | ModelInvalidRequestError()
            | ModelNotFoundError()
            | ContextOverflowError()
        ):
            return "bad_request"
        case groq.APIError() | ModelAPIError() | ModelConnectionError() | httpx2.TransportError():
            return "unavailable"
        case ChatGoogleGenerativeAIError():
            return "bad_request"
        case _:
            return None


def _is_deadline_exceeded(error: Exception) -> bool:
    return getattr(error, "code", None) == 504 or getattr(error, "status", None) == "DEADLINE_EXCEEDED"


def _is_too_large_error(error: Exception) -> bool:
    text = str(error).lower()
    return "request too large" in text or "reduce your message size" in text


def _is_truncated(reply: BaseMessage) -> bool:
    return reply.response_metadata.get("finish_reason") in TRUNCATED_FINISH_REASONS


def _backoff_delay(attempt: int) -> float:
    base = min(config.MAX_BACKOFF_SECONDS, config.RETRY_WAIT_SECONDS * (2 ** (attempt - 1)))
    return min(config.MAX_BACKOFF_SECONDS, base * random.uniform(0.75, 1.25))


def _wait_or_cancel(seconds: float, cancelled: threading.Event | None) -> None:
    if cancelled is None:
        time.sleep(seconds)
    elif cancelled.wait(seconds):
        raise ExplanationCancelledError


def _iter_exception_chain(error: Exception) -> Iterator[BaseException]:
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def _get_header(headers: object, name: str) -> str | None:
    if not isinstance(headers, Mapping):
        return None
    target = name.lower()
    for key, value in headers.items():
        if str(key).lower() == target and value is not None:
            return str(value)
    return None


def _parse_retry_after_header(value: str) -> float | None:
    try:
        return max(0.0, float(value.strip()))
    except ValueError:
        pass

    try:
        dt = parsedate_to_datetime(value.strip())
    except (TypeError, ValueError):
        return None

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return max(0.0, (dt - datetime.now(UTC)).total_seconds())


def _extract_retry_after(error: Exception) -> float | None:
    for exc in _iter_exception_chain(error):
        headers = getattr(getattr(exc, "response", None), "headers", None) or getattr(
            exc, "headers", None
        )
        if headers is not None:
            ms_value = _get_header(headers, "retry-after-ms")
            if ms_value is not None:
                try:
                    return max(0.0, float(ms_value.strip()) / 1000.0)
                except ValueError:
                    pass

            retry_value = _get_header(headers, "retry-after")
            if retry_value is not None:
                parsed = _parse_retry_after_header(retry_value)
                if parsed is not None:
                    return parsed

        match = RETRY_DELAY_TEXT_PATTERN.search(str(exc))
        if match:
            return max(0.0, _parse_delay_text(match.group(1)))

    return None


def _parse_delay_text(text: str) -> float:
    """"2.5s", "340ms" and "1m30.5s" in seconds. Without a unit, seconds."""

    total = 0.0
    for amount, unit in DELAY_PART_PATTERN.findall(text):
        key = "ms" if unit.lower().startswith("ms") or unit.lower().startswith("milli") else (unit.lower()[:1] or "s")
        total += float(amount) * DELAY_UNIT_SECONDS.get(key, 1.0)
    return total

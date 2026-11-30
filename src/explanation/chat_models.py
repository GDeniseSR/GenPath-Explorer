"""How the models are created and called. The only file with provider-specific code."""

import logging
import time
from collections.abc import Callable
from typing import Literal, overload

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
from src.explanation import config
from src.explanation.llm_providers import AllowedProvider, get_api_key

logger = logging.getLogger(__name__)


# Creates the chat model of a choice with a timeout in seconds and a limit of output tokens.
# Injected into the graph.
ModelFactory = Callable[[ModelChoice, float, int], BaseChatModel]

STRUCTURED_OUTPUT_OPTIONS: dict[AllowedProvider, dict] = {
    "gemini": {"method": "json_schema"},
    "groq": {"method": "json_schema", "strict": True},
}
GEMINI_THINKING_PREFIXES = ("gemini-3", "gemini-4", "gemini-flash")
RETRYABLE_ERRORS = ("rate_limit", "unavailable", "invalid_output")
TRUNCATED_FINISH_REASONS = ("length", "MAX_TOKENS")  # Groq, Gemini.
ERROR_MESSAGES: dict[ModelErrorKind, str] = {
    "rate_limit": "Se ha alcanzado el límite de uso del modelo.",
    "unavailable": "El proveedor no está disponible.",
    "invalid_output": "El modelo no ha respondido con el formato esperado.",
    "auth": "El proveedor ha rechazado la clave de API.",
    "bad_request": "El proveedor ha rechazado la petición. Comprueba el modelo elegido.",
}


class OutOfTimeError(Exception):
    """There is no time left for the call, or the call took too long."""


class ModelCallError(Exception):
    def __init__(self, kind: ModelErrorKind, choice: ModelChoice):
        super().__init__(f"{choice.provider}/{choice.model_id}: {kind}")
        self.kind = kind
        self.choice = choice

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
) -> SchemaType: ...


@overload
def ask_model(
    choice: ModelChoice,
    messages: list[BaseMessage],
    *,
    schema: None = None,
    run_name: str,
    create_model: ModelFactory,
    timeout_seconds: float,
    deadline: float,
) -> str: ...


def ask_model[SchemaType: BaseModel](
    choice: ModelChoice,
    messages: list[BaseMessage],
    *,
    schema: type[SchemaType] | None = None,
    run_name: str,
    create_model: ModelFactory,
    timeout_seconds: float,
    deadline: float,
) -> SchemaType | str:
    """The answer of a model (structured if `schema` is given, text otherwise), retrying once.

    run_name identifies the call in the traces. Raises OutOfTimeError or ModelCallError.
    """

    output_tokens = config.MAX_OUTPUT_TOKENS

    for is_last_attempt in (False, True):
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

        try:
            reply = runnable.invoke(messages, config={"run_name": run_name})
        except Exception as error:
            kind = classify_error(error)
            if kind is None:  # A bug, not a problem of the provider.
                raise
            if kind == "timeout":
                raise OutOfTimeError from error
            logger.warning("Call to %s failed: %s", choice.model_id, error)
        else:
            if schema is not None:
                raw, parsed = reply["raw"], reply["parsed"]
            else:
                raw, parsed = reply, reply.text.strip()

            # A truncated answer can still be parsed, with its text cut off.
            if parsed and not _is_truncated(raw):
                return parsed
            kind = "invalid_output"
            logger.warning("Invalid or truncated answer of %s", choice.model_id)

        if is_last_attempt or kind not in RETRYABLE_ERRORS:
            raise ModelCallError(kind, choice)

        # An invalid answer is usually a cut off one. Reasoning uses the same tokens.
        if kind == "invalid_output":
            output_tokens *= 2

        time.sleep(config.RETRY_WAIT_SECONDS)


def classify_error(error: Exception) -> ModelErrorKind | Literal["timeout"] | None:
    """One name for each problem, whatever the provider. None for unknown errors.

    The order matters: some of these classes inherit from classes further down.
    """

    match error:
        case groq.APITimeoutError() | httpx2.TimeoutException() | ModelTimeoutError():
            return "timeout"
        case groq.RateLimitError() | groq.APIStatusError(status_code=413) | ModelRateLimitError():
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


def _is_truncated(reply: BaseMessage) -> bool:
    return reply.response_metadata.get("finish_reason") in TRUNCATED_FINISH_REASONS

import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Annotated, Literal

import keyring
import keyring.errors
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.sse import EventSourceResponse, ServerSentEvent

from src.api.loading import load_for_request
from src.api.models.explanation_models import (
    ApiKeyRequest,
    ApiKeyStateResponse,
    AvailableModelsResponse,
    CancelExplanationResponse,
    ExplanationCancelled,
    ExplanationFailure,
    ExplanationResponse,
    ExplanationSettings,
    FallbackEvent,
    ModelChoice,
    ProgressEvent,
    ProvidersResponse,
)
from src.app_context import AppContext
from src.config import APP_SERVICE
from src.database import Database
from src.explanation.chat_models import create_chat_model
from src.explanation.config import TIME_BUDGET_SECONDS
from src.explanation.dependencies import ExplanationDependencies
from src.explanation.llm_providers import (
    ALLOWED_PROVIDERS,
    DEFAULT_FALLBACK_MODELS,
    FALLBACK_PROVIDER,
    AllowedProvider,
    get_api_key,
    get_models,
    is_api_key_set,
    same_provider_fallback_model,
)
from src.explanation.service import stream_explanation
from src.facts import Facts, build_facts
from src.filters import ComparisonFilters

router = APIRouter(prefix="/explanation", tags=["explanation"])

SETTINGS_KEY = "explanation_settings"


EVENT_NAMES = {
    ProgressEvent: "progress",
    FallbackEvent: "fallback",
    ExplanationResponse: "result",
    ExplanationFailure: "failure",
    ExplanationCancelled: "cancelled",
}


@dataclass(frozen=True)
class PreparedExplanation:
    facts: Facts
    data_version: int
    dependencies: ExplanationDependencies


def load_settings(database: Database) -> ExplanationSettings:
    saved = database.get_preference(SETTINGS_KEY)
    return ExplanationSettings.model_validate(saved) if saved else ExplanationSettings()


def _fallback_choices(
    primary: ModelChoice | None,
    role: Literal["generator", "judge"],
    use_fallback: bool,
) -> tuple[ModelChoice, ...]:
    if not use_fallback or primary is None:
        return ()

    choices: list[ModelChoice] = []

    same_model_id = same_provider_fallback_model(primary.provider, primary.model_id)
    if same_model_id is not None:
        choices.append(ModelChoice(provider=primary.provider, model_id=same_model_id))

    other_provider = FALLBACK_PROVIDER[primary.provider]
    if is_api_key_set(other_provider):
        choices.append(
            ModelChoice(
                provider=other_provider,
                model_id=DEFAULT_FALLBACK_MODELS[other_provider][role],
            )
        )

    return tuple(choices)


def prepare_explanation(
    request: Request, dataset_id: int, filters: ComparisonFilters, refresh: bool = True
) -> PreparedExplanation:
    """Everything that can fail with a normal HTTP error, before the stream starts.

    refresh is not used yet: it is for the cache.
    """

    context: AppContext = request.app.state.context

    data_version, cell_types = load_for_request(
        request, dataset_id, filters.collection, filters.cell_types, filters
    )

    settings = load_settings(context.database)
    if settings.generator is None:
        raise HTTPException(status_code=422, detail="Choose a generator model.")

    judge = settings.judge if settings.use_judge else None

    for choice in (settings.generator, judge):
        if choice is not None:
            get_api_key(choice.provider)  # Raises if the key is missing.

    dependencies = ExplanationDependencies(
        generator=settings.generator,
        judge=judge,
        create_model=create_chat_model,
        deadline=time.monotonic() + TIME_BUDGET_SECONDS,
        cancelled=context.explanation_runs.start(dataset_id),
        fallback_generators=_fallback_choices(
            settings.generator, "generator", settings.use_fallback
        ),
        fallback_judges=_fallback_choices(judge, "judge", settings.use_fallback),
    )

    return PreparedExplanation(build_facts(filters, cell_types), data_version, dependencies)


@router.post("/{dataset_id}", response_class=EventSourceResponse)
def get_explanation(
    prepared: Annotated[PreparedExplanation, Depends(prepare_explanation)],
) -> Iterable[ServerSentEvent]:
    """Server-sent events: "progress" and "fallback" ones, then "result", "failure" or "cancelled"."""

    events = stream_explanation(prepared.facts, prepared.data_version, prepared.dependencies)

    for event in events:
        yield ServerSentEvent(event=EVENT_NAMES[type(event)], data=event)


@router.post("/{dataset_id}/cancel")
def cancel_explanation(request: Request, dataset_id: int) -> CancelExplanationResponse:
    """The explanation stops before its next step. A call already sent is not interrupted."""

    context: AppContext = request.app.state.context
    context.explanation_runs.cancel(dataset_id)

    return {
        "dataset_id": dataset_id,
        "status": "cancellation_requested",
    }


@router.get("/providers")
def get_providers() -> ProvidersResponse:
    return {"providers": list(ALLOWED_PROVIDERS) }


@router.get("/providers/{provider}/models")
def get_available_models(
    request: Request, provider: AllowedProvider, refresh: bool = False
) -> AvailableModelsResponse:
    context: AppContext = request.app.state.context
    return {"provider": provider, "models": get_models(provider, context.models_cache, refresh)}


@router.put("/providers/{provider}/api-key")
def set_api_key(
    request: Request,
    provider: AllowedProvider,
    body: ApiKeyRequest,
) -> ApiKeyStateResponse:
    api_key = body.api_key.get_secret_value().strip()

    if not api_key:
        raise HTTPException(status_code=400, detail="API key cannot be empty")

    try:
        keyring.set_password(APP_SERVICE, provider, api_key)
    except keyring.errors.NoKeyringError:
        raise HTTPException(
            status_code=500,
            detail="No secure OS keyring backend available on this system.",
        )
    
    context: AppContext = request.app.state.context
    context.models_cache.pop(provider, None)

    return {"provider": provider, "has_api_key": True}


@router.get("/providers/api-key")
def get_api_key_state() -> list[ApiKeyStateResponse]:
    states = []
    for provider in ALLOWED_PROVIDERS:
        states.append({"provider": provider, "has_api_key": is_api_key_set(provider)})
    return states


@router.delete("/providers/{provider}/api-key")
def delete_api_key(request: Request, provider: AllowedProvider) -> ApiKeyStateResponse:
    try:
        keyring.delete_password(APP_SERVICE, provider)
    except keyring.errors.PasswordDeleteError:
        pass
    except keyring.errors.NoKeyringError as exc:
        raise HTTPException(
            status_code=500,
            detail="No secure OS keyring backend available on this system.",
        ) from exc
    
    context: AppContext = request.app.state.context
    context.models_cache.pop(provider, None)
    return {"provider": provider, "has_api_key": False}


@router.get("/settings")
def get_settings(request: Request) -> ExplanationSettings:
    return load_settings(request.app.state.context.database)


@router.put("/settings")
def update_settings(request: Request, settings: ExplanationSettings) -> ExplanationSettings:
    """Save the settings. Every model that is set must be available for its provider."""

    context: AppContext = request.app.state.context

    saved = load_settings(context.database)

    for role, choice in (("generator", settings.generator), ("judge", settings.judge)):
        if choice is None or choice == getattr(saved, role):
            continue

        models = get_models(choice.provider, context.models_cache)
        if not any(model["id"] == choice.model_id for model in models):
            raise HTTPException(
                status_code=422,
                detail=f"The {role} model '{choice.model_id}' is not available for {choice.provider}.",
            )

    context.database.update_preferences({SETTINGS_KEY: settings.model_dump()})
    return settings
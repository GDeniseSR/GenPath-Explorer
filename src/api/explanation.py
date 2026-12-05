import hashlib
import json
import logging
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
    CachedExplanationResponse,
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
from src.explanation import config
from src.explanation.chat_models import create_chat_model
from src.explanation.config import TIME_BUDGET_SECONDS
from src.explanation.dependencies import ExplanationDependencies
from src.explanation.facts import Facts, build_facts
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
from src.filters import ComparisonFilters

router = APIRouter(prefix="/explanation", tags=["explanation"])

logger = logging.getLogger(__name__)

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
    facts_hash: str
    dataset_id: int
    dependencies: ExplanationDependencies | None  # None when `cached` is used instead.
    cached: ExplanationResponse | None = None


def facts_hash(facts: Facts, settings: ExplanationSettings) -> str:
    """Same facts and same models, same hash.

    The data and filters count through the facts. The judge only counts when it is on. So do the correction limit and the fallback switch.
    """

    generator = settings.generator.model_dump() if settings.generator else None
    judge = settings.judge.model_dump() if settings.use_judge and settings.judge else None
    text = json.dumps(
        [
            config.CACHE_VERSION,
            generator,
            judge,
            settings.max_corrections,
            settings.use_fallback,
            facts,
        ],
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(text.encode()).hexdigest()


def load_cached(
    database: Database, dataset_id: int, facts_hash_value: str, data_version: int
) -> ExplanationResponse | None:
    saved = database.get_explanation(dataset_id, facts_hash_value)
    if saved is None:
        return None
    # Same facts, so the text is valid. The version says which data it is shown with.
    return ExplanationResponse.model_validate({**saved, "data_version": data_version})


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
    request: Request, dataset_id: int, filters: ComparisonFilters, refresh: bool = False
) -> PreparedExplanation:
    """Everything that can fail with a normal HTTP error, before the stream starts.

    Unless refresh is true, an explanation already saved for the same facts is used.
    """

    context: AppContext = request.app.state.context

    data_version, cell_types = load_for_request(
        request, dataset_id, filters.collection, filters.cell_types, filters
    )
    facts = build_facts(filters, cell_types)
    settings = load_settings(context.database)
    key = facts_hash(facts, settings)

    if not refresh:
        cached = load_cached(context.database, dataset_id, key, data_version)
        if cached is not None:
            logger.info("Explanation of dataset %s: sending the saved one.", dataset_id)
            return PreparedExplanation(facts, data_version, key, dataset_id, None, cached)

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
        max_corrections=settings.max_corrections,
    )

    logger.info(
        "Explanation of dataset %s requested (refresh=%s): generator %s, judge %s, "
        "fallback generators %s, fallback judges %s, max corrections %s.",
        dataset_id,
        refresh,
        settings.generator,
        judge,
        dependencies.fallback_generators,
        dependencies.fallback_judges,
        settings.max_corrections,
    )

    return PreparedExplanation(facts, data_version, key, dataset_id, dependencies)


def get_cached_explanation(
    request: Request, dataset_id: int, filters: ComparisonFilters
) -> CachedExplanationResponse:
    """The saved explanation for these data and filters, if there is one. No model is called."""

    context: AppContext = request.app.state.context

    data_version, cell_types = load_for_request(
        request, dataset_id, filters.collection, filters.cell_types, filters
    )
    key = facts_hash(build_facts(filters, cell_types), load_settings(context.database))

    return CachedExplanationResponse(
        explanation=load_cached(context.database, dataset_id, key, data_version)
    )


@router.post("/{dataset_id}", response_class=EventSourceResponse)
def get_explanation(
    request: Request,
    prepared: Annotated[PreparedExplanation, Depends(prepare_explanation)],
) -> Iterable[ServerSentEvent]:
    """Server-sent events: "progress" and "fallback" ones, then "result", "failure" or "cancelled".

    A saved explanation for the same data is sent as a "result" with cached_at set.
    Use ?refresh=true to write a new one.
    """

    if prepared.cached is not None:
        yield ServerSentEvent(event="result", data=prepared.cached)
        return

    assert prepared.dependencies is not None
    events = stream_explanation(prepared.facts, prepared.data_version, prepared.dependencies)

    for event in events:
        if isinstance(event, ExplanationResponse) and event.time_limit is None:
            # An explanation that ran out of time is not saved: the next request tries again.
            database: Database = request.app.state.context.database
            database.save_explanation(
                prepared.dataset_id,
                prepared.facts_hash,
                event.model_dump(mode="json"),
                config.MAX_CACHED_EXPLANATIONS_PER_DATASET,
            )
            logger.info("Explanation of dataset %s saved.", prepared.dataset_id)
        elif isinstance(event, ExplanationResponse):
            logger.info(
                "Explanation of dataset %s not saved: it ran out of time (%s).",
                prepared.dataset_id,
                event.time_limit,
            )
        yield ServerSentEvent(event=EVENT_NAMES[type(event)], data=event)


@router.post("/{dataset_id}/cached")
def check_cached_explanation(
    cached: Annotated[CachedExplanationResponse, Depends(get_cached_explanation)],
) -> CachedExplanationResponse:
    """Same body as the explanation request. For when the page opens again."""

    return cached


@router.post("/{dataset_id}/cancel")
def cancel_explanation(request: Request, dataset_id: int) -> CancelExplanationResponse:
    """The explanation stops before its next step. A call already sent is not interrupted."""

    context: AppContext = request.app.state.context
    logger.info("Cancellation of the explanation of dataset %s requested.", dataset_id)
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
    except keyring.errors.NoKeyringError as exc:
        logger.exception("The %s API key was not saved: there is no keyring backend.", provider)
        raise HTTPException(
            status_code=500,
            detail="No secure OS keyring backend available on this system.",
        ) from exc
    except keyring.errors.KeyringError:
        # For example a locked or refusing keyring, or a value that is too long for the OS.
        logger.exception("The %s API key was not saved.", provider)
        raise

    logger.info("The %s API key was saved (%d characters).", provider, len(api_key))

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
        logger.info("The %s API key was already deleted.", provider)
    except keyring.errors.NoKeyringError as exc:
        logger.exception("The %s API key was not deleted: there is no keyring backend.", provider)
        raise HTTPException(
            status_code=500,
            detail="No secure OS keyring backend available on this system.",
        ) from exc
    else:
        logger.info("The %s API key was deleted.", provider)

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
    logger.info("Explanation settings saved: %s", settings.model_dump())
    return settings
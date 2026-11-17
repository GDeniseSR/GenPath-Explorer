from typing import Any
from urllib.error import HTTPError, URLError

import keyring
import keyring.errors
from fastapi import APIRouter, HTTPException, Request
from pydantic import SecretStr

from src.api.loading import load_for_request
from src.api.models.explanation_models import (
    ApiKeyRequest,
    ApiKeyStateResponse,
    AvailableModelsResponse,
    ExplanationSettings,
)
from src.app_context import AppContext
from src.config import APP_SERVICE
from src.database import Database
from src.explanation.llm_providers import (
    ALLOWED_PROVIDERS,
    AllowedProvider,
    get_models,
    is_api_key_set,
)
from src.facts import build_facts
from src.filters import AnalysisFilters

router = APIRouter(prefix="/explanation", tags=["explanation"])

SETTINGS_KEY = "explanation_settings"

@router.post("")
def get_explanation(request: Request, dataset_id: int, filters: AnalysisFilters):
    context: AppContext = request.app.state.context
    database: Database = context.database

    _, cell_types = load_for_request(
        request, dataset_id, filters.collection, filters.cell_types, filters
    )

    facts = build_facts(filters, cell_types)

    return ...


@router.get("/providers")
def get_providers() -> list[AllowedProvider]:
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
    database: Database = request.app.state.context.database
    saved = database.get_preference(SETTINGS_KEY)
    return ExplanationSettings.model_validate(saved) if saved else ExplanationSettings()


@router.put("/settings")
def update_settings(request: Request, settings: ExplanationSettings) -> ExplanationSettings:
    """Save the settings. Every model that is set must be available for its provider."""

    context: AppContext = request.app.state.context

    for role, choice in (("generator", settings.generator), ("judge", settings.judge)):
        if choice is None:
            continue

        models = get_models(choice.provider, context.models_cache)
        if not any(model["id"] == choice.model_id for model in models):
            raise HTTPException(
                status_code=422,
                detail=f"The {role} model '{choice.model_id}' is not available for {choice.provider}.",
            )

    context.database.update_preferences({SETTINGS_KEY: settings.model_dump()})
    return settings
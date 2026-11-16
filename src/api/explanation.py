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
)
from src.app_context import AppContext
from src.config import APP_SERVICE
from src.database import Database
from src.explanation.llm_providers import (
    ALLOWED_PROVIDERS,
    AllowedProvider,
    get_api_key,
    get_gemini_models,
    get_groq_models,
    is_api_key_set,
)
from src.facts import build_facts
from src.filters import AnalysisFilters

router = APIRouter(prefix="/explanation", tags=["explanation"])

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
def get_available_models(provider: AllowedProvider) -> AvailableModelsResponse:
    api_key: SecretStr = get_api_key(provider)

    models = []
    try:
        match provider:
            case "gemini":
                models = get_gemini_models(api_key)

            case "groq":
                models = get_groq_models(api_key)

        return {
            "provider": provider,
            "models": models,
        }

    except HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Provider API error: {exc.code}",
        )

    except (URLError, TimeoutError, OSError) as exc:
        raise HTTPException(
            status_code=502,
            detail="Could not contact provider API",
        ) from exc


@router.put("/providers/{provider}/api-key")
def set_api_key(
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

    return {"provider": provider, "has_api_key": True}


@router.get("/providers/api-key")
def get_api_key_state() -> list[ApiKeyStateResponse]:
    states = []
    for provider in ALLOWED_PROVIDERS:
        states.append({"provider": provider, "has_api_key": is_api_key_set(provider)})
    return states


@router.delete("/providers/{provider}/api-key")
def delete_api_key(provider: AllowedProvider) -> ApiKeyStateResponse:
    try:
        keyring.delete_password(APP_SERVICE, provider)
    except keyring.errors.PasswordDeleteError:
        pass
    except keyring.errors.NoKeyringError as exc:
        raise HTTPException(
            status_code=500,
            detail="No secure OS keyring backend available on this system.",
        ) from exc

    return {"provider": provider, "has_api_key": False}
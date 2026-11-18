import random

import keyring
import keyring.errors
from fastapi import APIRouter, HTTPException, Request

from src.api.loading import load_for_request
from src.api.models.explanation_models import (
    ApiKeyRequest,
    ApiKeyStateResponse,
    AvailableModelsResponse,
    CancelExplanationResponse,
    ExplanationResponse,
    ExplanationSettings,
    ProvidersResponse,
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
from src.filters import ComparisonFilters

router = APIRouter(prefix="/explanation", tags=["explanation"])

SETTINGS_KEY = "explanation_settings"


# Fixed example until the generator exists. Same sections as the prototype's template.
DUMMY_EXPLANATION = """RESUMEN
En Hallmark, 3 rutas son significativas en al menos un tipo (Tipo A, Tipo B, Tipo C): 1 con el mismo sentido en varios tipos, 1 con sentidos mezclados y 1 propia de un tipo.

SIMILITUDES
- Más parecidos: Tipo A y Tipo B (Jaccard con signo 0.67).
- Myogenesis: suprimida en Tipo A -2.12, Tipo B -1.77, Tipo C -2.36. Genes comunes: 3 de 10 (30 %).

DIFERENCIAS
- TNFA signaling via NFKB: enriquecida en Tipo A +1.49, Tipo B +1.63 y suprimida en Tipo C -1.65.
- Solo en Tipo A: Hypoxia (+1.84).

GENES COMUNES
- Myogenesis: GSN, APOD, DES.
Son genes del borde de enriquecimiento, no medidas de expresión.

LIMITACIONES
- Ausente en una tabla no siempre significa sin cambio.
- Es descriptivo: asociación no implica causalidad.
"""


# Sample errors for testing the interface. Every excerpt is a piece of DUMMY_EXPLANATION.
SAMPLE_ERRORS = [
    {"severity": "critical", "check": "unknown_number",
     "message": "La cifra -2.36 no aparece en los resultados del análisis.",
     "excerpt": "-2.36"},
    {"severity": "critical", "check": "unknown_gene",
     "message": "El gen APOD no aparece en el core_enrichment de la ruta Myogenesis.",
     "excerpt": "GSN, APOD, DES"},
    {"severity": "critical", "check": "unknown_pathway",
     "message": "La ruta Hypoxia no está entre las rutas significativas de este análisis.",
     "excerpt": "Hypoxia (+1.84)"},
    {"severity": "serious", "check": "consistency",
     "message": "El resumen cuenta una ruta mixta, pero el detalle la describe como sentido opuesto.",
     "excerpt": "1 con sentidos mezclados"},
    {"severity": "serious", "check": "groundedness",
     "message": "La afirmación no está respaldada por los datos de similitud.",
     "excerpt": "Más parecidos: Tipo A y Tipo B"},
    {"severity": "minor", "check": "omission",
     "message": "No se menciona el gen IRF7, que aparece en 3 rutas de 4 tipos celulares.",
     "excerpt": None},
    {"severity": "minor", "check": "completeness",
     "message": "Faltan los tipos celulares sin rutas significativas.",
     "excerpt": None},
    {"severity": "minor", "check": "consistency",
     "message": "Formulación poco clara: no indica sobre qué se calcula el porcentaje.",
     "excerpt": "Genes comunes: 3 de 10 (30 %)"},
]

JUDGE_CHECKS = ("groundedness", "consistency", "completeness")


def random_verification() -> dict:
    """A random verification result, only to test the interface. Remove it with the dummy text."""

    errors = random.sample(SAMPLE_ERRORS, k=random.randint(0, len(SAMPLE_ERRORS)))
    verified = not any(error["severity"] in ("critical", "serious") for error in errors)

    return {
        "verified": verified,
        # Unverified texts have used all the corrections (modulo-explicacion.md).
        "corrections_used": random.randint(0, 2) if verified else 2,
        "judge_used": any(error["check"] in JUDGE_CHECKS for error in errors) or random.random() < 0.5,
        "errors": errors,
    }

@router.post("/{dataset_id}")
def get_explanation(request: Request, dataset_id: int, filters: ComparisonFilters, refresh: bool = True) -> ExplanationResponse:
    """Dummy for now: the facts are real, the text is a fixed example and nothing is verified."""

    data_version, cell_types = load_for_request(
        request, dataset_id, filters.collection, filters.cell_types, filters
    )

    return {
        "data_version": data_version,
        "text": DUMMY_EXPLANATION,
        "verification": random_verification(),
        "facts": build_facts(filters, cell_types),
    }


@router.post("/{dataset_id}/cancel")
def cancel_explanation(dataset_id: int) -> CancelExplanationResponse:
    """Placeholder endpoint for cancelling an explanation."""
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
    database: Database = request.app.state.context.database
    saved = database.get_preference(SETTINGS_KEY)
    return ExplanationSettings.model_validate(saved) if saved else ExplanationSettings()


@router.put("/settings")
def update_settings(request: Request, settings: ExplanationSettings) -> ExplanationSettings:
    """Save the settings. Every model that is set must be available for its provider."""

    context: AppContext = request.app.state.context

    saved_raw = context.database.get_preference(SETTINGS_KEY)
    saved = ExplanationSettings.model_validate(saved_raw) if saved_raw else ExplanationSettings()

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
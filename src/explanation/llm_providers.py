
import json
import logging
import re
from typing import Literal, get_args
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import keyring
import keyring.errors
from fastapi import HTTPException
from pydantic import SecretStr

from src.config import APP_SERVICE

logger = logging.getLogger(__name__)

AllowedProvider = Literal["gemini", "groq"]
ALLOWED_PROVIDERS = get_args(AllowedProvider)

GenerationMode = Literal["single_call", "by_section"]

PROVIDER_GENERATION_MODE: dict[AllowedProvider, GenerationMode] = {
    "groq": "single_call",
    "gemini": "by_section",
}

FALLBACK_PROVIDER: dict[AllowedProvider, AllowedProvider] = {
    "gemini": "groq",
    "groq": "gemini",
}

# We do not fall back to gemini-flash-latest or gemini-4-hydrogen because of their small rate limits.
GEMINI_FALLBACK_MODEL = "gemini-flash-lite-latest"

DEFAULT_FALLBACK_MODELS: dict[AllowedProvider, dict[Literal["generator", "judge"], str]] = {
    "gemini": {
        # Not gemini-flash-latest nor gemini-4-hydrogen: their rate limits are too small.
        "generator": "gemini-flash-lite-latest",
        "judge": "gemini-flash-lite-latest",
    },
    "groq": {
        "generator": "openai/gpt-oss-120b",
        "judge": "openai/gpt-oss-120b",
    },
}


def clear_api_keys() -> None:
    for provider in ALLOWED_PROVIDERS:
        try:
            keyring.delete_password(APP_SERVICE, provider)
        except (keyring.errors.PasswordDeleteError, keyring.errors.NoKeyringError):
            continue


def is_api_key_set(provider: AllowedProvider) -> bool:
    try:
        api_key = keyring.get_password(APP_SERVICE, provider)
    except keyring.errors.NoKeyringError:
        # No secure keyring backend available on this system
        logger.warning("Cannot check the %s API key: there is no keyring backend.", provider)
        return False

    return bool(api_key and api_key.strip())


def get_api_key(provider: AllowedProvider) -> SecretStr:
    if provider not in ALLOWED_PROVIDERS:
        raise ValueError(f"Unsupported provider: {provider}")

    try:
        api_key = keyring.get_password(APP_SERVICE, provider)

    except keyring.errors.NoKeyringError as exc:
        logger.exception("Cannot read the %s API key: there is no keyring backend.", provider)
        raise HTTPException(
            status_code=500,
            detail="No secure OS keyring backend available on this system.",
        ) from exc

    if not api_key or not api_key.strip():
        logger.warning("The %s API key is not configured.", provider)
        raise HTTPException(
            status_code=400,
            detail=f"{provider} API key is not configured",
        )

    return SecretStr(api_key.strip())



def get_generation_mode(provider: AllowedProvider) -> GenerationMode:
    return PROVIDER_GENERATION_MODE[provider]


def same_provider_fallback_model(provider: AllowedProvider, model_id: str) -> str | None:
    """Alternative model on the same provider, or None if there is no suitable fallback."""

    match provider:
        case "gemini":
            # Do not fall back to gemini-flash-latest or gemini-4-hydrogen because of their small rate limits.
            return None if model_id == GEMINI_FALLBACK_MODEL else GEMINI_FALLBACK_MODEL
        case "groq":
            if model_id == "openai/gpt-oss-120b":
                return "openai/gpt-oss-20b"
            if model_id == "openai/gpt-oss-20b":
                return "openai/gpt-oss-120b"
            return "openai/gpt-oss-120b"


def fetch_json(url: str, headers: dict[str, str]) -> dict:
    merged_headers = {
        "User-Agent": "GenPathExplorer/1.0",
        "Accept": "application/json",
        **headers,
    }
    request = Request(url, headers=merged_headers)
    with urlopen(request, timeout=15) as response:
        return json.loads(response.read())


EXCLUDED_MODEL_TERMS = (
    "whisper", "transcri", "speech", "tts", "orpheus", "audio", "live", "lyria",
    "image", "nano-banana", "nano banana", "veo", "omni", "ocr",
    "embed", "guard", "moderation", "robotics", "computer-use", "deep-research", "aqa",
    "antigravity", "customtools",
)

GEMINI_PRIMARY_MODELS = {
    "gemini-flash-latest": "Gemini Flash (Balanceado)",
    "gemini-flash-lite-latest": "Gemini Flash-Lite (Rápido)",
    "gemini-4-hydrogen": "Gemini 4 Hydrogen (Mejor Gratuíto)",
}

GROQ_ALLOWED_MODELS = {
    "openai/gpt-oss-120b": "GPT-OSS 120B (Mejor)",
    "openai/gpt-oss-20b": "GPT-OSS 20B (Rápido)",
}


def _is_text_model(model_id: str, display_name: str = "", exclude_preview: bool = False) -> bool:
    text = f"{model_id} {display_name}".lower()
    if exclude_preview and "preview" in text:
        return False
    return not any(term in text for term in EXCLUDED_MODEL_TERMS)


def _gemini_sort_key(model: dict) -> tuple:
    mid = model["id"]
    nums = [int(n) for n in re.findall(r"\d+", mid)]
    return (mid.endswith("-latest"), not mid.startswith("gemma-"), nums, mid)


def get_gemini_models(api_key: SecretStr) -> list[dict]:
    models = []
    page_token = None
    headers = {"x-goog-api-key": api_key.get_secret_value()}

    while True:
        params = {"pageSize": 100, **({"pageToken": page_token} if page_token else {})}
        data = fetch_json(
            f"https://generativelanguage.googleapis.com/v1beta/models?{urlencode(params)}",
            headers,
        )
        for model in data.get("models") or []:
            if "generateContent" not in model.get("supportedGenerationMethods", []):
                continue
            model_id = model["name"].removeprefix("models/")
            display_name = model.get("displayName") or model_id
            if not _is_text_model(model_id, display_name, exclude_preview=True):
                continue

            is_primary = model_id in GEMINI_PRIMARY_MODELS
            models.append({
                "id": model_id,
                "name": GEMINI_PRIMARY_MODELS.get(model_id, display_name),
                "advanced": not is_primary,
            })

        page_token = data.get("nextPageToken")
        if not page_token:
            break

    primary_order = list(GEMINI_PRIMARY_MODELS)
    primary = sorted(
        (m for m in models if not m["advanced"]),
        key=lambda m: primary_order.index(m["id"]),
    )
    advanced = sorted(
        (m for m in models if m["advanced"]),
        key=_gemini_sort_key,
        reverse=True,
    )
    return primary + advanced


def get_groq_models(api_key: SecretStr) -> list[dict]:
    data = fetch_json(
        "https://api.groq.com/openai/v1/models",
        {"Authorization": f"Bearer {api_key.get_secret_value()}"},
    )
    available = {m["id"] for m in (data.get("data") or []) if m.get("active") is not False}
    return [
        {"id": mid, "name": label, "advanced": False}
        for mid, label in GROQ_ALLOWED_MODELS.items()
        if mid in available
    ]


def get_models(
    provider: AllowedProvider,
    cache: dict[str, list[dict]],
    refresh: bool = False,
) -> list[dict]:
    """The models of a provider. Uses the cache unless refresh is True. A failed fetch is not cached."""

    if not refresh and provider in cache:
        return cache[provider]

    api_key = get_api_key(provider)
    logger.info("Fetching the %s model list (refresh=%s).", provider, refresh)

    try:
        match provider:
            case "gemini":
                models = get_gemini_models(api_key)

            case "groq":
                models = get_groq_models(api_key)

    except HTTPError as exc:
        logger.warning(
            "The %s model list request failed: HTTP %s %s. %s",
            provider, exc.code, exc.reason, _error_body(exc),
        )
        if exc.code in (400, 401, 403):
            raise HTTPException(
                status_code=400, detail=f"{provider} rejected the API key."
            ) from exc
        raise HTTPException(
            status_code=502, detail=f"Provider API error: {exc.code}"
        ) from exc

    except (URLError, TimeoutError, OSError) as exc:
        # The reason says what happened: DNS, proxy, timeout, or an SSL certificate error.
        logger.warning(
            "The %s model list request could not reach the provider: %r",
            provider, getattr(exc, "reason", exc), exc_info=True,
        )
        raise HTTPException(status_code=502, detail="Could not contact provider API") from exc

    except (ValueError, KeyError) as exc:  # bad JSON or unexpected shape
        logger.warning("The %s model list has an unexpected shape: %r", provider, exc, exc_info=True)
        raise HTTPException(
            status_code=502, detail="Unexpected response from provider API"
        ) from exc

    logger.info("The %s model list has %d models.", provider, len(models))
    cache[provider] = models
    return models


def _error_body(error: HTTPError) -> str:
    """The start of what the provider said, for the log. Never raises."""

    try:
        return error.read(500).decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return ""

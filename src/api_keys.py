import keyring
import keyring.errors
from fastapi import HTTPException
from pydantic import SecretStr

from src.config import APP_SERVICE
from src.explanation.llm_providers import ALLOWED_PROVIDERS, AllowedProvider, logger


def clear_api_keys() -> None:
    for provider in ALLOWED_PROVIDERS:
        try:
            keyring.delete_password(APP_SERVICE, provider)
        except (keyring.errors.PasswordDeleteError, keyring.errors.NoKeyringError):
            pass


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
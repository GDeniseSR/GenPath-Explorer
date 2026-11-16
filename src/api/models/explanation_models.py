from pydantic import BaseModel, Field, SecretStr

from src.explanation.llm_providers import AllowedProvider


class ApiKeyRequest(BaseModel):
    api_key: SecretStr = Field(min_length=1)


class ApiKeyStateResponse(BaseModel):
    provider: AllowedProvider
    has_api_key: bool


class ModelInfoOut(BaseModel):
    id: str
    name: str
    advanced: bool

    
class AvailableModelsResponse(BaseModel):
    provider: AllowedProvider
    models: list[ModelInfoOut]
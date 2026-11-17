from pydantic import BaseModel, Field, SecretStr, model_validator

from src.explanation.config import MAX_CORRECTIONS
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


class ModelChoice(BaseModel):
    provider: AllowedProvider
    model_id: str = Field(min_length=1)


class ExplanationSettings(BaseModel):
    """The models that write and judge the explanations. Nothing is chosen until the user picks."""

    generator: ModelChoice | None = None
    judge: ModelChoice | None = None
    use_judge: bool = False
    max_corrections: int = Field(MAX_CORRECTIONS, ge=0, le=MAX_CORRECTIONS)

    @model_validator(mode="after")
    def judge_needs_a_model(self) -> "ExplanationSettings":
        if self.use_judge and self.judge is None:
            raise ValueError("Choose a judge model or turn the judge off.")
        return self
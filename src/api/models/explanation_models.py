from typing import Any, Literal

from pydantic import BaseModel, Field, SecretStr, model_validator

from src.explanation.config import MAX_CORRECTIONS
from src.explanation.llm_providers import AllowedProvider
from src.explanation.sections import Section


class ProvidersResponse(BaseModel):
    providers : list[AllowedProvider]

# ------------------------------------------------------------------ API keys

class ApiKeyRequest(BaseModel):
    api_key: SecretStr


class ApiKeyStateResponse(BaseModel):
    provider: AllowedProvider
    has_api_key: bool


# ------------------------------------------------------------------- models

class ModelInfoOut(BaseModel):
    id: str
    name: str
    advanced: bool


class AvailableModelsResponse(BaseModel):
    provider: AllowedProvider
    models: list[ModelInfoOut]


# ----------------------------------------------------------------- settings

class ModelChoice(BaseModel):
    provider: AllowedProvider
    model_id: str = Field(min_length=1)


class ExplanationSettings(BaseModel):
    """The models that write and judge the explanations."""

    generator: ModelChoice | None = Field(
        default_factory=lambda: ModelChoice(provider="gemini", model_id="gemini-flash-latest")
    )
    judge: ModelChoice | None = Field(
        default_factory=lambda: ModelChoice(provider="gemini", model_id="gemini-flash-lite-latest")
    )
    use_judge: bool = True
    use_fallback: bool = True
    max_corrections: int = Field(MAX_CORRECTIONS, ge=0, le=MAX_CORRECTIONS)

    @model_validator(mode="after")
    def judge_needs_a_model(self) -> "ExplanationSettings":
        if self.use_judge and self.judge is None:
            raise ValueError("Choose a judge model or turn the judge off.")
        return self


# ------------------------------------------------------------------- result

ErrorSeverity = Literal["critical", "serious", "minor"]

# Who found the error. The first five are deterministic, the last three come from the judge.
ErrorCheck = Literal[
    "unknown_gene",
    "unknown_pathway",
    "unknown_cell_type",
    "unknown_number",
    "omission",
    "groundedness",
    "consistency",
    "completeness",
]

ModelErrorKind = Literal[
    "rate_limit", "unavailable", "timeout", "invalid_output", "auth", "bad_request", "too_large"
]


class ExplanationError(BaseModel):
    severity: ErrorSeverity
    check: ErrorCheck
    message: str
    excerpt: str | None  # The part of the text where it was found. None for omissions.
    section: Section | None = None  # The section where the error was found. None for general errors.


class Verification(BaseModel):
    # False if critical or serious errors remain after the corrections: needs manual review.
    verified: bool
    judge_used: bool
    corrections_used: int
    errors: list[ExplanationError]  # The errors of the final text, minor ones included.


class TimeLimitReport(BaseModel):
    """The time ran out. The explanation is still complete and usable."""

    sections_filled_by_code: list[Section]  # Listed from the facts, not written by the model.
    judge_timed_out: bool  # The text was not reviewed by the judge.


class FallbackEvent(BaseModel):
    step: Literal["generating", "judging", "correcting"]
    section: Section | None = None  # None for full-explanation generation or judging.
    reason: ModelErrorKind
    message: str
    from_model: ModelChoice
    to_model: ModelChoice


class ExplanationSectionOut(BaseModel):
    id: Section | Literal["limitations"]
    title: str
    text: str


class ExplanationResponse(BaseModel):
    data_version: int
    text: str
    sections: list[ExplanationSectionOut]
    verification: Verification
    facts: dict[str, Any]  # What the model was allowed to use.
    time_limit: TimeLimitReport | None = None  # None when there was enough time.
    fallbacks: list[FallbackEvent] = []
    cached_at: str | None = None  # Set when this explanation comes from the cache, not from a new run.


# ------------------------------------------------------------------- events


class ProgressEvent(BaseModel):
    step: Literal["generating", "judging", "correcting"]
    section: Section | None = None  # The section being generated.
    correction: int | None = None  # With "correcting": 1 for the first correction, 2 for the second.


class ProviderError(BaseModel):
    kind: ModelErrorKind
    role: Literal["generator", "judge"]
    provider: AllowedProvider
    model_id: str
    message: str


class ExplanationFailure(BaseModel):
    error: ProviderError  # The first error (the primary model's).
    errors: list[ProviderError] = []  # All of them, including those of the fallback models.
    partial: ExplanationResponse | None  # None if no section was generated.


class ExplanationCancelled(BaseModel):
    status: Literal["cancelled"] = "cancelled"


class CachedExplanationResponse(BaseModel):
    """What the frontend asks after a restart or a change of window."""

    explanation: ExplanationResponse | None  # None: nothing saved for this data and filters.


class CancelExplanationResponse(BaseModel):
    dataset_id: int
    status: Literal["cancellation_requested"]
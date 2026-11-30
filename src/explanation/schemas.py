"""What the models must answer."""

from typing import Literal

from pydantic import BaseModel, Field

from src.api.models.explanation_models import ErrorSeverity


class SectionDraft(BaseModel):
    items: list[str] = Field(description="Un punto por elemento, sin viñetas ni encabezados.")


class JudgeFinding(BaseModel):
    # The order matters: the model explains the problem before grading it.
    excerpt: str | None = Field(description="Fragmento literal del texto. Null si es una omisión.")
    message: str = Field(description="El problema, en una frase en español.")
    check: Literal["groundedness", "consistency", "completeness"]
    severity: ErrorSeverity


class JudgeReport(BaseModel):
    findings: list[JudgeFinding]

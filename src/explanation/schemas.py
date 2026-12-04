"""What the models must answer."""

from typing import Literal

from pydantic import BaseModel, Field

from src.api.models.explanation_models import ErrorSeverity, Section


class JudgeFinding(BaseModel):
    # The order matters: the model explains the problem before grading it.
    section: Section | None = Field(
        description="Sección donde ocurre ('summary', 'similarities', 'differences', 'common_genes'), o null si es general."
    )
    excerpt: str | None = Field(
        description="Frase corta, copiada caracter por caracter y sin interrupciones ni omisiones, del texto donde está el error y donde se marcará en la interfaz (no el párrafo entero). Null si es una omisión."
    )
    message: str = Field(description="El problema, en una frase en español.")
    check: Literal["groundedness", "consistency", "completeness"]
    severity: ErrorSeverity


class JudgeReport(BaseModel):
    findings: list[JudgeFinding]


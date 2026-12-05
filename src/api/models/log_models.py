from typing import Literal

from pydantic import BaseModel, Field


class FrontendLogEntry(BaseModel):
    """A message from the page (an error that nobody sees in a packaged application)."""

    level: Literal["debug", "info", "warning", "error"] = "error"
    message: str = Field(max_length=2_000)

    # Where it happened. For window.onerror: the script, the line and the column.
    source: str | None = Field(default=None, max_length=500)
    line: int | None = None
    column: int | None = None

    # The stack of the error, if there is one.
    stack: str | None = Field(default=None, max_length=8_000)

    # The address of the page when it happened (the router path, for example "/dataset/3").
    page: str | None = Field(default=None, max_length=500)

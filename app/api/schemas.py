from typing import Any

from pydantic import BaseModel, Field


class OptimizePortfolioResponse(BaseModel):
    optimal_portfolio: dict[str, float] = Field(description="Ticker -> weight; sums to 1.")


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = {}
    request_id: str | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody

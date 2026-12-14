"""FastAPI application: HTTP concerns only. Business logic lives in app.services."""

import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import FastAPI, File, Form, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse

from app.api.schemas import ErrorResponse, OptimizePortfolioResponse
from app.core.config import get_settings
from app.core.errors import InvalidReturnsFileError, OptimizationFailedError, PortfolioError
from app.core.logging import configure_logging, request_id_var
from app.optimization import DEFAULT_RISK_MEASURE, OPTIMIZERS
from app.services.portfolio import optimize_portfolio

settings = get_settings()
configure_logging(settings.log_level)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Portfolio Optimization Service",
    version="1.0.0",
    description=(
        "Estimates a long-only optimal portfolio from daily returns. Default method: "
        "Markowitz mean-variance (max expected return under a volatility ceiling) with "
        "Ledoit-Wolf covariance and shrunk expected returns."
    ),
)


def _error(status: int, code: str, message: str, details: dict[str, Any] | None = None):
    body = {
        "error": {
            "code": code,
            "message": message,
            "details": details or {},
            "request_id": request_id_var.get(),
        }
    }
    return JSONResponse(status_code=status, content=body)


@app.middleware("http")
async def request_context(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
    token = request_id_var.set(request_id)
    try:
        response = await call_next(request)
    finally:
        request_id_var.reset(token)
    response.headers["X-Request-ID"] = request_id
    return response


@app.exception_handler(PortfolioError)
async def portfolio_error_handler(_: Request, exc: PortfolioError) -> JSONResponse:
    logger.info("rejected request", extra={"code": exc.code, "reason": exc.message})
    return _error(422, exc.code, exc.message, exc.details)


@app.exception_handler(OptimizationFailedError)
async def optimization_failed_handler(_: Request, exc: OptimizationFailedError) -> JSONResponse:
    logger.error("optimization failed", extra={"reason": str(exc)})
    return _error(500, "optimization_failed", "The optimization could not be completed.")


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    fields = [
        {"field": ".".join(str(p) for p in e["loc"][1:]), "message": e["msg"]} for e in exc.errors()
    ]
    return _error(422, "invalid_request", "Request validation failed.", {"fields": fields})


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse(url="/docs")


@app.get("/health", tags=["ops"])
def health() -> dict[str, str]:
    return {"status": "ok", "model_version": settings.model_version}


@app.post(
    "/optimize-portfolio",
    response_model=OptimizePortfolioResponse,
    responses={422: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
    tags=["portfolio"],
)
def optimize(  # sync on purpose: the CPU-bound solve runs in FastAPI's threadpool
    file: Annotated[UploadFile, File(description="CSV of daily returns: date column + tickers.")],
    risk_level: Annotated[
        float,
        Form(description="Max risk. volatility: annualized (0.15 = 15%). cvar: daily 95% CVaR."),
    ],
    max_weight: Annotated[float, Form(description="Max weight per asset, in (0, 1].")],
    risk_measure: Annotated[
        str, Form(description=f"One of {sorted(OPTIMIZERS)}.")
    ] = DEFAULT_RISK_MEASURE,
) -> OptimizePortfolioResponse:
    # Read at most one byte past the limit so oversized uploads never load fully into memory.
    content = file.file.read(settings.max_upload_bytes + 1)
    if len(content) > settings.max_upload_bytes:
        raise InvalidReturnsFileError(
            "The uploaded file is too large.", max_bytes=settings.max_upload_bytes
        )
    result = optimize_portfolio(content, risk_level, max_weight, risk_measure, settings)
    return OptimizePortfolioResponse(optimal_portfolio=result.weights)

"""Domain errors. The API layer maps them to HTTP responses."""

from typing import Any


class PortfolioError(Exception):
    """Base class for errors caused by the client's input (HTTP 422)."""

    code: str = "invalid_request"

    def __init__(self, message: str, **details: Any) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class InvalidReturnsFileError(PortfolioError):
    code = "invalid_returns_file"


class InvalidParametersError(PortfolioError):
    code = "invalid_parameters"


class InfeasibleProblemError(PortfolioError):
    code = "infeasible"


class OptimizationFailedError(Exception):
    """The solver failed or returned a result that breaks an invariant (HTTP 500)."""

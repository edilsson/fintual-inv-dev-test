"""Strategy interface shared by every optimization method."""

from dataclasses import dataclass
from typing import Protocol

import cvxpy as cp
import numpy as np
import pandas as pd

from app.core.errors import InfeasibleProblemError, OptimizationFailedError
from app.optimization.estimators import MarketEstimates


@dataclass(frozen=True)
class OptimizationResult:
    weights: np.ndarray
    expected_return: float  # annualized
    risk: float  # in the optimizer's own risk measure


class PortfolioOptimizer(Protocol):
    risk_measure: str

    def optimize(
        self,
        returns: pd.DataFrame,
        estimates: MarketEstimates,
        risk_level: float,
        max_weight: float,
    ) -> OptimizationResult: ...

    def risk_of(self, returns: pd.DataFrame, estimates: MarketEstimates, w: np.ndarray) -> float:
        """Risk of a given weight vector, measured the way this optimizer constrains it."""
        ...


def portfolio_constraints(w: cp.Variable, max_weight: float) -> list[cp.Constraint]:
    """Long-only, fully invested, per-asset cap."""
    return [cp.sum(w) == 1, w >= 0, w <= max_weight]


def solve(problem: cp.Problem, solver: str) -> str:
    """Solve deterministically; return the cvxpy status or raise on solver failure."""
    try:
        problem.solve(solver=solver)
    except cp.SolverError as exc:
        raise OptimizationFailedError(f"Solver {solver} failed: {exc}") from exc
    return str(problem.status)


def raise_if_infeasible(status: str, min_achievable_risk: float, risk_level: float) -> None:
    if status in (cp.INFEASIBLE, cp.INFEASIBLE_INACCURATE):
        raise InfeasibleProblemError(
            "risk_level is below the minimum risk achievable with these assets and max_weight.",
            risk_level=risk_level,
            min_achievable_risk=round(min_achievable_risk, 6),
        )


def ensure_solved(status: str, w: cp.Variable) -> np.ndarray:
    if status not in (cp.OPTIMAL, cp.OPTIMAL_INACCURATE) or w.value is None:
        raise OptimizationFailedError(f"Optimization did not converge (status: {status}).")
    return np.asarray(w.value, dtype=float)

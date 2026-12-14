"""Markowitz: maximize expected return subject to a volatility ceiling."""

import cvxpy as cp
import numpy as np
import pandas as pd

from app.optimization.base import (
    OptimizationResult,
    ensure_solved,
    portfolio_constraints,
    raise_if_infeasible,
    solve,
)
from app.optimization.estimators import MarketEstimates

SOLVER = "CLARABEL"


class MeanVarianceOptimizer:
    """risk_level = maximum annualized portfolio volatility (0.15 = 15%)."""

    risk_measure = "volatility"

    def optimize(
        self,
        returns: pd.DataFrame,
        estimates: MarketEstimates,
        risk_level: float,
        max_weight: float,
    ) -> OptimizationResult:
        mu, cov = estimates.expected_returns, estimates.covariance
        # Ledoit-Wolf guarantees cov is positive definite, so Cholesky exists.
        chol = np.linalg.cholesky(cov)
        w = cp.Variable(len(mu))
        problem = cp.Problem(
            cp.Maximize(mu @ w),
            [*portfolio_constraints(w, max_weight), cp.norm(chol.T @ w, 2) <= risk_level],
        )
        status = solve(problem, SOLVER)
        if status in (cp.INFEASIBLE, cp.INFEASIBLE_INACCURATE):
            raise_if_infeasible(status, self._min_volatility(chol, max_weight), risk_level)
        weights = ensure_solved(status, w)
        return OptimizationResult(
            weights=weights,
            expected_return=float(mu @ weights),
            risk=self.risk_of(returns, estimates, weights),
        )

    def risk_of(self, returns: pd.DataFrame, estimates: MarketEstimates, w: np.ndarray) -> float:
        return float(np.sqrt(w @ estimates.covariance @ w))

    @staticmethod
    def _min_volatility(chol: np.ndarray, max_weight: float) -> float:
        w = cp.Variable(chol.shape[0])
        problem = cp.Problem(
            cp.Minimize(cp.norm(chol.T @ w, 2)), portfolio_constraints(w, max_weight)
        )
        solve(problem, SOLVER)
        return float(problem.value)

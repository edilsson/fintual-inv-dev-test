"""Mean-CVaR (Rockafellar-Uryasev): maximize expected return subject to a CVaR ceiling.

CVaR is computed on historical daily scenarios, so no distribution is assumed. The
Rockafellar-Uryasev reformulation turns the problem into a linear program.
"""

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

SOLVER = "HIGHS"


class CVaROptimizer:
    """risk_level = maximum daily historical CVaR at ``confidence`` (0.02 = 2% average loss
    on the worst (1 - confidence) share of days)."""

    risk_measure = "cvar"

    def __init__(self, confidence: float = 0.95) -> None:
        if not 0.5 <= confidence < 1.0:
            raise ValueError("confidence must be in [0.5, 1)")
        self.confidence = confidence

    def _cvar_expr(self, scenarios: np.ndarray, w: cp.Variable) -> tuple[cp.Expression, list]:
        n_obs = scenarios.shape[0]
        zeta = cp.Variable()  # ends up as the VaR at the optimum
        excess = cp.Variable(n_obs, nonneg=True)  # loss above zeta per scenario
        losses = -scenarios @ w
        cvar = zeta + cp.sum(excess) / ((1.0 - self.confidence) * n_obs)
        return cvar, [excess >= losses - zeta]

    def optimize(
        self,
        returns: pd.DataFrame,
        estimates: MarketEstimates,
        risk_level: float,
        max_weight: float,
    ) -> OptimizationResult:
        scenarios = returns.to_numpy()
        mu = estimates.expected_returns
        w = cp.Variable(len(mu))
        cvar, aux = self._cvar_expr(scenarios, w)
        problem = cp.Problem(
            cp.Maximize(mu @ w),
            [*portfolio_constraints(w, max_weight), *aux, cvar <= risk_level],
        )
        status = solve(problem, SOLVER)
        if status in (cp.INFEASIBLE, cp.INFEASIBLE_INACCURATE):
            raise_if_infeasible(status, self._min_cvar(scenarios, max_weight), risk_level)
        weights = ensure_solved(status, w)
        return OptimizationResult(
            weights=weights,
            expected_return=float(mu @ weights),
            risk=self.risk_of(returns, estimates, weights),
        )

    def risk_of(self, returns: pd.DataFrame, estimates: MarketEstimates, w: np.ndarray) -> float:
        """Historical CVaR: average loss over the worst (1 - confidence) share of days,
        using the same fractional-tail definition as the optimization problem."""
        losses = np.sort(-(returns.to_numpy() @ w))[::-1]
        tail = (1.0 - self.confidence) * len(losses)
        k = int(np.floor(tail))
        total = losses[:k].sum() + (tail - k) * (losses[k] if k < len(losses) else 0.0)
        return float(total / tail)

    def _min_cvar(self, scenarios: np.ndarray, max_weight: float) -> float:
        w = cp.Variable(scenarios.shape[1])
        cvar, aux = self._cvar_expr(scenarios, w)
        problem = cp.Problem(cp.Minimize(cvar), [*portfolio_constraints(w, max_weight), *aux])
        solve(problem, SOLVER)
        return float(problem.value)

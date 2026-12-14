"""Orchestrates parse -> estimate -> optimize -> post-process -> verify."""

import logging
import math
import time
from dataclasses import dataclass

import numpy as np
import pandas as pd

from app.core.config import Settings
from app.core.errors import InvalidParametersError, OptimizationFailedError
from app.data.parser import parse_returns_csv
from app.optimization import OPTIMIZERS, PortfolioOptimizer
from app.optimization.estimators import estimate

logger = logging.getLogger(__name__)

# Relative slack allowed on the risk ceiling (solver tolerance + rounding of weights).
RISK_TOLERANCE = 1e-4


@dataclass(frozen=True)
class PortfolioResult:
    weights: dict[str, float]
    expected_return: float
    risk: float
    risk_measure: str
    observations: int
    model_version: str


def validate_parameters(
    risk_level: float, max_weight: float, risk_measure: str
) -> PortfolioOptimizer:
    if risk_measure not in OPTIMIZERS:
        raise InvalidParametersError(
            "Unknown risk_measure.", risk_measure=risk_measure, allowed=sorted(OPTIMIZERS)
        )
    if not math.isfinite(risk_level) or risk_level <= 0:
        raise InvalidParametersError("risk_level must be a positive finite number.")
    if not math.isfinite(max_weight) or not 0 < max_weight <= 1:
        raise InvalidParametersError("max_weight must be in (0, 1].")
    return OPTIMIZERS[risk_measure]


def finalize_weights(raw: np.ndarray, max_weight: float, settings: Settings) -> np.ndarray:
    """Remove solver noise, renormalize and round so the weights sum to exactly 1."""
    tol, decimals = settings.weight_tolerance, settings.weight_decimals
    w = np.where(raw < tol, 0.0, raw)
    w = np.round(w / w.sum(), decimals)
    residual = round(1.0 - float(w.sum()), decimals)
    if residual:
        # Absorb rounding residue into the largest weight that stays within bounds.
        for i in np.argsort(-w):
            candidate = w[i] + residual
            if 0.0 <= candidate <= max_weight:
                w[i] = round(candidate, decimals)
                break
    return w


def verify_invariants(
    w: np.ndarray, risk: float, risk_level: float, max_weight: float, settings: Settings
) -> None:
    """Never return a portfolio that breaks the contract: fail loudly instead."""
    tol = settings.weight_tolerance
    problems = []
    if abs(float(w.sum()) - 1.0) > tol:
        problems.append(f"weights sum to {w.sum():.8f}")
    if (w < 0).any():
        problems.append("negative weight")
    if (w > max_weight + tol).any():
        problems.append(f"weight above max_weight ({w.max():.8f})")
    if risk > risk_level * (1 + RISK_TOLERANCE) + 1e-8:
        problems.append(f"risk {risk:.8f} above risk_level {risk_level}")
    if problems:
        raise OptimizationFailedError("Result failed invariant checks: " + "; ".join(problems))


def optimize_portfolio(
    content: bytes,
    risk_level: float,
    max_weight: float,
    risk_measure: str,
    settings: Settings,
) -> PortfolioResult:
    optimizer = validate_parameters(risk_level, max_weight, risk_measure)
    returns: pd.DataFrame = parse_returns_csv(content, settings)

    n_assets = returns.shape[1]
    if max_weight * n_assets < 1 - 1e-12:
        raise InvalidParametersError(
            "max_weight is too small to invest 100% across the available assets.",
            max_weight=max_weight,
            n_assets=n_assets,
            min_feasible_max_weight=round(1 / n_assets, 6),
        )

    started = time.perf_counter()
    estimates = estimate(returns, settings.mean_shrinkage, settings.trading_days_per_year)
    result = optimizer.optimize(returns, estimates, risk_level, max_weight)
    weights = finalize_weights(result.weights, max_weight, settings)
    risk = optimizer.risk_of(returns, estimates, weights)
    verify_invariants(weights, risk, risk_level, max_weight, settings)

    logger.info(
        "portfolio optimized",
        extra={
            "risk_measure": risk_measure,
            "n_assets": n_assets,
            "observations": len(returns),
            "risk_level": risk_level,
            "max_weight": max_weight,
            "portfolio_risk": round(risk, 6),
            "expected_return": round(float(estimates.expected_returns @ weights), 6),
            "model_version": settings.model_version,
            "solve_ms": round((time.perf_counter() - started) * 1000, 2),
        },
    )
    return PortfolioResult(
        weights={t: float(x) for t, x in zip(estimates.tickers, weights, strict=True)},
        expected_return=float(estimates.expected_returns @ weights),
        risk=risk,
        risk_measure=risk_measure,
        observations=len(returns),
        model_version=settings.model_version,
    )

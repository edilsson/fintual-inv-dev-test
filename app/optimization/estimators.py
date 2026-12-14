"""Robust estimation of expected returns and covariance from daily returns."""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.covariance import LedoitWolf


@dataclass(frozen=True)
class MarketEstimates:
    tickers: list[str]
    expected_returns: np.ndarray  # annualized, shape (n,)
    covariance: np.ndarray  # annualized, shape (n, n)


def shrunk_expected_returns(
    returns: pd.DataFrame, shrinkage: float, periods_per_year: int
) -> np.ndarray:
    """Annualized mean returns shrunk toward the cross-sectional grand mean.

    Sample means from a couple of years of data are very noisy; pulling them toward a
    common value keeps the optimizer from concentrating in whatever did best recently.
    """
    if not 0.0 <= shrinkage <= 1.0:
        raise ValueError("shrinkage must be in [0, 1]")
    sample = returns.mean().to_numpy()
    target = np.full_like(sample, sample.mean())
    return ((1.0 - shrinkage) * sample + shrinkage * target) * periods_per_year


def ledoit_wolf_covariance(returns: pd.DataFrame, periods_per_year: int) -> np.ndarray:
    """Annualized covariance with Ledoit-Wolf shrinkage applied to correlations only.

    Textbook Ledoit-Wolf shrinks the whole covariance toward a scaled identity, which pulls
    every variance toward the average variance. With mixed universes that badly overstates the
    risk of low-volatility assets (T-bills come out ~3x riskier than observed). Volatilities are
    well estimated from daily data, so they are kept as observed; only the noisier correlation
    matrix is shrunk (Ledoit-Wolf on standardized returns, toward the identity).
    The result is well-conditioned and positive definite.
    """
    x = returns.to_numpy()
    vol = x.std(axis=0, ddof=1)
    shrunk = LedoitWolf().fit((x - x.mean(axis=0)) / vol).covariance_
    scale = np.sqrt(np.diag(shrunk))
    corr = shrunk / np.outer(scale, scale)
    cov = corr * np.outer(vol, vol) * periods_per_year
    return np.asarray((cov + cov.T) / 2.0)  # enforce exact symmetry for the solver


def estimate(
    returns: pd.DataFrame, mean_shrinkage: float, periods_per_year: int
) -> MarketEstimates:
    return MarketEstimates(
        tickers=list(returns.columns),
        expected_returns=shrunk_expected_returns(returns, mean_shrinkage, periods_per_year),
        covariance=ledoit_wolf_covariance(returns, periods_per_year),
    )

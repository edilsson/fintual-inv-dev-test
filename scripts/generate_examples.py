"""Generate example return files with known properties, so results can be checked by intuition.

Each series is rescaled so its sample mean and volatility match the targets exactly
(correlations are preserved by the rescaling). Run: python scripts/generate_examples.py
"""

from pathlib import Path

import numpy as np
import pandas as pd

OUT = Path(__file__).resolve().parent.parent / "examples"
DAYS = 252


def simulate(
    targets: dict[str, tuple[float, float]], corr: np.ndarray, n_days: int, seed: int
) -> pd.DataFrame:
    """targets: ticker -> (annual mean return, annual volatility)."""
    rng = np.random.default_rng(seed)
    z = rng.multivariate_normal(np.zeros(len(targets)), corr, size=n_days)
    z = (z - z.mean(axis=0)) / z.std(axis=0, ddof=1)  # exact zero mean, unit std
    mu = np.array([m for m, _ in targets.values()]) / DAYS
    vol = np.array([v for _, v in targets.values()]) / np.sqrt(DAYS)
    dates = pd.bdate_range("2023-01-02", periods=n_days)
    return pd.DataFrame(mu + z * vol, index=dates, columns=list(targets))


def risk_ladder() -> pd.DataFrame:
    targets = {
        "CASH": (0.04, 0.005),
        "BONDS": (0.05, 0.06),
        "STOCKS": (0.10, 0.18),
        "TECH": (0.15, 0.30),
    }
    corr = np.array(
        [
            [1.0, 0.0, 0.0, 0.0],
            [0.0, 1.0, 0.1, 0.0],
            [0.0, 0.1, 1.0, 0.8],
            [0.0, 0.0, 0.8, 1.0],
        ]
    )
    return simulate(targets, corr, 2 * DAYS, seed=1)


def diversification() -> pd.DataFrame:
    # A and B are near-twins; C is independent with a slightly lower return.
    targets = {"A": (0.10, 0.20), "B": (0.10, 0.20), "C": (0.08, 0.20)}
    corr = np.array([[1.0, 0.95, 0.0], [0.95, 1.0, 0.0], [0.0, 0.0, 1.0]])
    return simulate(targets, corr, 2 * DAYS, seed=2)


def large_universe() -> pd.DataFrame:
    n = 50
    rng = np.random.default_rng(3)
    vols = rng.uniform(0.05, 0.40, n)
    means = 0.02 + 0.3 * vols + rng.normal(0, 0.02, n)  # roughly more risk, more return
    loadings = rng.uniform(0.2, 0.8, n)  # one common market factor
    corr = np.outer(loadings, loadings)
    np.fill_diagonal(corr, 1.0)
    targets = {f"ASSET_{i:02d}": (means[i], vols[i]) for i in range(n)}
    return simulate(targets, corr, 3 * DAYS, seed=4)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    risk_ladder().to_csv(OUT / "risk_ladder.csv")
    diversification().to_csv(OUT / "diversification.csv")
    large_universe().to_csv(OUT / "large_universe.csv")
    (risk_ladder() * 100).to_csv(OUT / "percent_returns.csv")  # invalid on purpose
    print(f"Wrote examples to {OUT}")


if __name__ == "__main__":
    main()

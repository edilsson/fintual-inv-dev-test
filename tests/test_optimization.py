import numpy as np
import pytest

from app.core.errors import InfeasibleProblemError
from app.data.parser import parse_returns_csv
from app.optimization import CVaROptimizer, MeanVarianceOptimizer
from app.optimization.estimators import estimate, ledoit_wolf_covariance, shrunk_expected_returns


@pytest.fixture
def sample(sample_bytes, settings):
    returns = parse_returns_csv(sample_bytes, settings)
    return returns, estimate(returns, settings.mean_shrinkage, settings.trading_days_per_year)


# --- estimators ---------------------------------------------------------------------------


def test_mean_shrinkage_extremes(synthetic_returns):
    raw = shrunk_expected_returns(synthetic_returns, 0.0, 252)
    np.testing.assert_allclose(raw, synthetic_returns.mean().to_numpy() * 252)
    full = shrunk_expected_returns(synthetic_returns, 1.0, 252)
    assert np.allclose(full, full[0])  # every asset gets the grand mean


def test_mean_shrinkage_preserves_ranking(synthetic_returns):
    raw = shrunk_expected_returns(synthetic_returns, 0.0, 252)
    half = shrunk_expected_returns(synthetic_returns, 0.5, 252)
    assert list(np.argsort(raw)) == list(np.argsort(half))
    assert np.ptp(half) < np.ptp(raw)


def test_covariance_keeps_observed_volatilities(synthetic_returns):
    # Regression: plain Ledoit-Wolf inflated low-volatility assets (T-bills ~3x).
    cov = ledoit_wolf_covariance(synthetic_returns, 252)
    observed = synthetic_returns.std().to_numpy() * np.sqrt(252)
    np.testing.assert_allclose(np.sqrt(np.diag(cov)), observed, rtol=1e-10)


def test_covariance_shrinks_correlations(synthetic_returns):
    cov = ledoit_wolf_covariance(synthetic_returns, 252)
    vol = np.sqrt(np.diag(cov))
    shrunk = cov / np.outer(vol, vol)
    sample = synthetic_returns.corr().to_numpy()
    off = ~np.eye(len(vol), dtype=bool)
    assert np.all(np.abs(shrunk[off]) <= np.abs(sample[off]) + 1e-12)


def test_covariance_positive_definite_and_symmetric(synthetic_returns):
    cov = ledoit_wolf_covariance(synthetic_returns, 252)
    assert np.array_equal(cov, cov.T)
    assert np.linalg.eigvalsh(cov).min() > 0


# --- optimizers ---------------------------------------------------------------------------

OPTIMIZER_CASES = [
    (MeanVarianceOptimizer(), [0.10, 0.15, 0.25, 1.0]),
    (CVaROptimizer(), [0.015, 0.02, 0.03, 1.0]),
]


@pytest.mark.parametrize("optimizer,levels", OPTIMIZER_CASES)
@pytest.mark.parametrize("max_weight", [0.15, 0.3, 1.0])
def test_constraints_hold(sample, optimizer, levels, max_weight):
    returns, est = sample
    for level in levels:
        try:
            res = optimizer.optimize(returns, est, level, max_weight)
        except InfeasibleProblemError:
            continue
        w = res.weights
        assert w.sum() == pytest.approx(1.0, abs=1e-6)
        assert w.min() >= -1e-7
        assert w.max() <= max_weight + 1e-6
        assert res.risk <= level * (1 + 1e-4) + 1e-8


@pytest.mark.parametrize("optimizer,levels", OPTIMIZER_CASES)
def test_return_increases_with_risk_budget(sample, optimizer, levels):
    returns, est = sample
    exp_returns = [optimizer.optimize(returns, est, lvl, 0.3).expected_return for lvl in levels]
    assert all(b >= a - 1e-6 for a, b in zip(exp_returns, exp_returns[1:], strict=False))


def test_unconstrained_risk_picks_highest_returns(synthetic_returns):
    est = estimate(synthetic_returns, 0.5, 252)
    res = MeanVarianceOptimizer().optimize(synthetic_returns, est, 10.0, 1.0)
    assert res.weights[np.argmax(est.expected_returns)] == pytest.approx(1.0, abs=1e-5)


def test_tight_risk_prefers_low_vol_asset(synthetic_returns):
    est = estimate(synthetic_returns, 0.5, 252)
    res = MeanVarianceOptimizer().optimize(synthetic_returns, est, 0.04, 1.0)
    assert np.argmax(res.weights) == 0  # "LOW"


@pytest.mark.parametrize(
    "optimizer,level", [(MeanVarianceOptimizer(), 0.01), (CVaROptimizer(), 0.001)]
)
def test_infeasible_reports_minimum(sample, optimizer, level):
    returns, est = sample
    with pytest.raises(InfeasibleProblemError) as exc:
        optimizer.optimize(returns, est, level, 0.15)
    min_risk = exc.value.details["min_achievable_risk"]
    assert min_risk > level
    # The reported minimum must itself be achievable.
    res = optimizer.optimize(returns, est, min_risk * 1.001, 0.15)
    assert res.risk <= min_risk * 1.001 * (1 + 1e-4)


def test_deterministic(sample):
    returns, est = sample
    a = MeanVarianceOptimizer().optimize(returns, est, 0.12, 0.15).weights
    b = MeanVarianceOptimizer().optimize(returns, est, 0.12, 0.15).weights
    np.testing.assert_array_equal(a, b)


def test_cvar_risk_matches_definition():
    import pandas as pd

    losses = np.arange(1, 101) / 1000  # 100 scenarios, returns = -losses
    returns = pd.DataFrame({"A": -losses})
    cvar = CVaROptimizer(0.95).risk_of(returns, None, np.array([1.0]))  # type: ignore[arg-type]
    assert cvar == pytest.approx(np.mean(losses[-5:]))

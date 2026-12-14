import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.data.parser import parse_returns_csv
from app.main import app
from app.optimization import CVaROptimizer
from app.optimization.estimators import ledoit_wolf_covariance

client = TestClient(app)


def post(content: bytes, **form):
    data = {"risk_level": "1.0", "max_weight": "0.15", **form}
    return client.post(
        "/optimize-portfolio", files={"file": ("returns.csv", content, "text/csv")}, data=data
    )


def test_root_redirects_to_docs():
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 307
    assert r.headers["location"] == "/docs"


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_pdf_example_request(sample_bytes):
    r = post(sample_bytes)
    assert r.status_code == 200, r.text
    body = r.json()
    weights = body["optimal_portfolio"]
    assert len(weights) == 12
    assert sum(weights.values()) == pytest.approx(1.0, abs=1e-9)
    assert max(weights.values()) <= 0.15 + 1e-9
    assert min(weights.values()) >= 0
    assert "X-Request-ID" in r.headers


def test_response_matches_spec_exactly(sample_bytes):
    body = post(sample_bytes).json()
    assert set(body) == {"optimal_portfolio"}
    assert all(isinstance(v, float) for v in body["optimal_portfolio"].values())


def _weights_and_returns(response, sample_bytes, settings):
    returns = parse_returns_csv(sample_bytes, settings)
    weights = response.json()["optimal_portfolio"]
    return np.array([weights[t] for t in returns.columns]), returns


@pytest.mark.parametrize("level", ["0.12", "0.2"])
def test_volatility_respected(sample_bytes, settings, level):
    r = post(sample_bytes, risk_level=level)
    assert r.status_code == 200
    w, returns = _weights_and_returns(r, sample_bytes, settings)
    cov = ledoit_wolf_covariance(returns, settings.trading_days_per_year)
    assert np.sqrt(w @ cov @ w) <= float(level) * (1 + 1e-4)


def test_cvar_option(sample_bytes, settings):
    r = post(sample_bytes, risk_level="0.02", risk_measure="cvar")
    assert r.status_code == 200
    w, returns = _weights_and_returns(r, sample_bytes, settings)
    assert CVaROptimizer().risk_of(returns, None, w) <= 0.02 * (1 + 1e-4)  # type: ignore[arg-type]


def test_request_id_propagated(sample_bytes):
    r = client.post(
        "/optimize-portfolio",
        files={"file": ("r.csv", sample_bytes, "text/csv")},
        data={"risk_level": "1", "max_weight": "0.15"},
        headers={"X-Request-ID": "abc123"},
    )
    assert r.headers["X-Request-ID"] == "abc123"


@pytest.mark.parametrize(
    "form,code",
    [
        ({"max_weight": "0.05"}, "invalid_parameters"),
        ({"max_weight": "0"}, "invalid_parameters"),
        ({"max_weight": "1.5"}, "invalid_parameters"),
        ({"risk_level": "-1"}, "invalid_parameters"),
        ({"risk_level": "nan"}, "invalid_parameters"),
        ({"risk_level": "abc"}, "invalid_request"),
        ({"risk_measure": "beta"}, "invalid_parameters"),
        ({"risk_level": "0.01"}, "infeasible"),
    ],
)
def test_client_errors(sample_bytes, form, code):
    r = post(sample_bytes, **form)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == code


def test_infeasible_includes_min_risk(sample_bytes):
    r = post(sample_bytes, risk_level="0.01")
    assert r.json()["error"]["details"]["min_achievable_risk"] > 0.01


def test_malformed_file():
    r = post(b"this is not,a csv\nat all")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_returns_file"


def test_missing_file():
    r = client.post("/optimize-portfolio", data={"risk_level": "1", "max_weight": "0.15"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_request"

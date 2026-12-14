from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.core.config import Settings

SAMPLE_CSV = Path(__file__).resolve().parent.parent / "returns.csv"


@pytest.fixture
def settings() -> Settings:
    return Settings()


@pytest.fixture
def sample_bytes() -> bytes:
    return SAMPLE_CSV.read_bytes()


@pytest.fixture
def synthetic_returns() -> pd.DataFrame:
    """Deterministic 3-asset universe: low/medium/high risk with matching returns."""
    rng = np.random.default_rng(42)
    n = 500
    dates = pd.bdate_range("2022-01-03", periods=n)
    data = {
        "LOW": rng.normal(0.0001, 0.002, n),
        "MID": rng.normal(0.0004, 0.010, n),
        "HIGH": rng.normal(0.0008, 0.020, n),
    }
    return pd.DataFrame(data, index=dates)


def to_csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv().encode()

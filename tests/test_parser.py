import numpy as np
import pandas as pd
import pytest

from app.core.errors import InvalidReturnsFileError
from app.data.parser import parse_returns_csv
from tests.conftest import to_csv_bytes


def test_parses_sample_file(sample_bytes, settings):
    df = parse_returns_csv(sample_bytes, settings)
    assert df.shape[1] == 12
    assert "SPY US Equity" in df.columns
    assert isinstance(df.index, pd.DatetimeIndex)
    assert not df.isna().any().any()
    assert df.index.is_monotonic_increasing
    # The first row of the file is empty and must be dropped.
    assert df.index[0] == pd.Timestamp("2023-05-16")


def test_rejects_empty(settings):
    with pytest.raises(InvalidReturnsFileError, match="empty"):
        parse_returns_csv(b"", settings)


def test_rejects_oversized(settings):
    settings.max_upload_bytes = 10
    with pytest.raises(InvalidReturnsFileError, match="too large"):
        parse_returns_csv(b"x" * 11, settings)


def test_rejects_non_numeric(synthetic_returns, settings):
    df = synthetic_returns.astype(object)
    df.iloc[5, 0] = "abc"
    with pytest.raises(InvalidReturnsFileError, match="non-numeric") as exc:
        parse_returns_csv(to_csv_bytes(df), settings)
    assert exc.value.details["tickers"] == ["LOW"]


def test_rejects_bad_dates(synthetic_returns, settings):
    df = synthetic_returns.copy()
    df.index = ["not-a-date"] * len(df)
    with pytest.raises(InvalidReturnsFileError, match="valid dates"):
        parse_returns_csv(to_csv_bytes(df), settings)


def test_rejects_too_few_rows(synthetic_returns, settings):
    with pytest.raises(InvalidReturnsFileError, match="Not enough observations"):
        parse_returns_csv(to_csv_bytes(synthetic_returns.head(10)), settings)


def test_rejects_sparse_column(synthetic_returns, settings):
    df = synthetic_returns.copy()
    df.iloc[:100, 1] = np.nan
    with pytest.raises(InvalidReturnsFileError, match="missing") as exc:
        parse_returns_csv(to_csv_bytes(df), settings)
    assert exc.value.details["tickers"] == ["MID"]


def test_fills_isolated_gaps(synthetic_returns, settings):
    df = synthetic_returns.copy()
    df.iloc[3, 2] = np.nan
    parsed = parse_returns_csv(to_csv_bytes(df), settings)
    assert parsed.iloc[3, 2] == 0.0


def test_rejects_percentages(synthetic_returns, settings):
    with pytest.raises(InvalidReturnsFileError, match="percentages"):
        parse_returns_csv(to_csv_bytes(synthetic_returns * 100), settings)


def test_rejects_constant_column(synthetic_returns, settings):
    df = synthetic_returns.copy()
    df["FLAT"] = 0.001
    with pytest.raises(InvalidReturnsFileError, match="constant"):
        parse_returns_csv(to_csv_bytes(df), settings)


def test_rejects_duplicate_tickers(settings):
    content = b",A,A\n2024-01-01,0.01,0.02\n"
    with pytest.raises(InvalidReturnsFileError):
        parse_returns_csv(content, settings)

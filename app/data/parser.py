"""Parse and validate the uploaded CSV of daily returns.

Expected format (see ``returns.csv``): first column holds dates (header may be empty),
remaining columns are tickers, values are daily simple returns in decimals.
"""

import io

import numpy as np
import pandas as pd

from app.core.config import Settings
from app.core.errors import InvalidReturnsFileError


def parse_returns_csv(content: bytes, settings: Settings) -> pd.DataFrame:
    if not content:
        raise InvalidReturnsFileError("The uploaded file is empty.")
    if len(content) > settings.max_upload_bytes:
        raise InvalidReturnsFileError(
            "The uploaded file is too large.", max_bytes=settings.max_upload_bytes
        )

    try:
        df = pd.read_csv(io.BytesIO(content), index_col=0)
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as exc:
        raise InvalidReturnsFileError(f"Could not parse the file as CSV: {exc}") from exc

    if df.shape[1] == 0:
        raise InvalidReturnsFileError("The file has no ticker columns.")

    df.columns = [str(c).strip() for c in df.columns]
    if any(c == "" or c.startswith("Unnamed:") for c in df.columns):
        raise InvalidReturnsFileError("Every ticker column needs a non-empty header.")
    duplicated = sorted({c for c in df.columns if list(df.columns).count(c) > 1})
    if duplicated:
        raise InvalidReturnsFileError("Duplicate ticker columns.", tickers=duplicated)
    if df.shape[1] > settings.max_assets:
        raise InvalidReturnsFileError("Too many tickers.", max_assets=settings.max_assets)

    dates = pd.to_datetime(df.index, errors="coerce")
    if dates.isna().any():
        raise InvalidReturnsFileError("The first column must contain valid dates.")
    df.index = dates
    if df.index.has_duplicates:
        raise InvalidReturnsFileError("Duplicate dates in the file.")
    df = df.sort_index()

    non_numeric = [c for c in df.columns if not pd.api.types.is_numeric_dtype(df[c])]
    if non_numeric:
        raise InvalidReturnsFileError("Columns contain non-numeric values.", tickers=non_numeric)
    df = df.astype(float)
    if np.isinf(df.to_numpy()).any():
        raise InvalidReturnsFileError("The file contains infinite values.")

    # Rows with no data at all (e.g. the first date, which has no prior price) carry nothing.
    df = df.dropna(how="all")

    missing = df.isna().mean()
    too_sparse = sorted(missing[missing > settings.max_missing_fraction].index)
    if too_sparse:
        raise InvalidReturnsFileError(
            "Some tickers have too many missing values.",
            tickers=too_sparse,
            max_missing_fraction=settings.max_missing_fraction,
        )
    # Remaining isolated gaps are treated as a 0% return (no observed price change).
    df = df.fillna(0.0)

    if (df.abs() > 1.0).to_numpy().mean() > 0.01:
        raise InvalidReturnsFileError(
            "Values look like percentages; returns must be decimals (0.01 = 1%)."
        )
    if (df < -1.0).to_numpy().any():
        raise InvalidReturnsFileError(
            "Returns below -100% found; values must be decimal simple returns (0.01 = 1%)."
        )

    constant = sorted(df.columns[df.std() < 1e-12])
    if constant:
        raise InvalidReturnsFileError("Some tickers have constant returns.", tickers=constant)

    n_obs = len(df)
    if n_obs < settings.min_observations:
        raise InvalidReturnsFileError(
            "Not enough observations to estimate risk reliably.",
            observations=n_obs,
            min_observations=settings.min_observations,
        )
    if n_obs > settings.max_observations:
        raise InvalidReturnsFileError(
            "Too many observations.", max_observations=settings.max_observations
        )
    return df

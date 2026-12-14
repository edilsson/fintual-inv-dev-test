"""Runtime configuration, overridable through environment variables (prefix ``PORTOPT_``)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PORTOPT_")

    # Identifies the estimation + optimization logic that produced a result.
    # Bump on any change that can alter output weights (audit / reproducibility).
    model_version: str = "mv-lw-1.0.0"

    # Input guards
    max_upload_bytes: int = 5 * 1024 * 1024
    min_observations: int = 60
    max_observations: int = 20_000
    max_assets: int = 500
    max_missing_fraction: float = 0.05

    # Estimation
    trading_days_per_year: int = 252
    mean_shrinkage: float = 0.5  # 0 = sample mean, 1 = grand mean for every asset

    # Output
    weight_decimals: int = 6
    weight_tolerance: float = 1e-6

    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()

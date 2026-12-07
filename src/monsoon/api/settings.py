"""Environment settings for the local FastAPI server."""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class APISettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MONSOON_API_", env_file=".env", extra="ignore")

    agents_config: Path = Path("configs/agents.yaml")
    prediction_reports: Path = Path("reports/prediction")
    benchmark_report: Path = Path("reports/benchmark/api_latency.json")
    ablation_report: Path = Path("reports/ablation/summary.json")
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    rate_limit: int = Field(default=180, ge=1, le=10000)
    rate_window_seconds: int = Field(default=60, ge=1, le=3600)
    cache_seconds: int = Field(default=60, ge=1, le=3600)
    log_level: str = "info"

    # Use the independent scheduler process if serving with multiple workers.
    schedule: bool = False

"""
Configuration settings for the FastAPI backend
"""
from pathlib import Path
from typing import List, Union
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings"""

    # Application
    APP_NAME: str = "Bangladesh Flood Prediction API"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False

    # Server
    HOST: str = "0.0.0.0"
    PORT: int = 8000

    # API key required (via X-API-Key header) for /predict, /predict/batch,
    # /history and /weather/*. Left empty, every request to those endpoints
    # is rejected (fail closed) rather than silently allowed.
    API_KEY: str = ""

    # CORS - explicit origins only. No "*": combined with allow_credentials=True,
    # a wildcard causes Starlette to reflect any Origin header, which defeats
    # the allowlist entirely. Set via comma-separated CORS_ORIGINS env var.
    CORS_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://localhost:5173",
        "http://localhost:5174",
        "http://localhost:8080",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:5174",
        "http://127.0.0.1:8080",
    ]

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def split_cors_origins(cls, v: Union[str, List[str]]) -> Union[str, List[str]]:
        """Allow CORS_ORIGINS to be set as a comma-separated env var, e.g.
        CORS_ORIGINS=https://example.com,https://example.vercel.app
        """
        if isinstance(v, str):
            return [origin.strip() for origin in v.split(",") if origin.strip()]
        return v

    # Model paths
    BASE_DIR: Path = Path(__file__).resolve().parent.parent
    MODEL_DIR: Path = BASE_DIR / "models"
    MODEL_PATH: Path = MODEL_DIR / "catboost_multi.cbm"
    MODEL_META_PATH: Path = MODEL_DIR / "model_meta.json"

    # Prediction thresholds
    LOW_RISK_THRESHOLD: float = 0.3
    MEDIUM_RISK_THRESHOLD: float = 0.6
    HIGH_RISK_THRESHOLD: float = 0.6

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=True)


# Global settings instance
settings = Settings()

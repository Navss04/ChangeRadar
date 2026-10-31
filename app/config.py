import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql://changeradar:changeradar@localhost:5432/changeradar"
    APP_ENV: str = "development"
    DEBUG: bool = True
    STORAGE_DIR: str = str(BASE_DIR / "storage" / "repos")

    # Ingestion & Safety limits
    MAX_REPO_FILES: int = 1500
    MAX_FILE_SIZE_BYTES: int = 2 * 1024 * 1024  # 2MB per file
    MAX_REPO_SIZE_BYTES: int = 100 * 1024 * 1024  # 100MB

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()

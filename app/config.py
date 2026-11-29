import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql://changeradar:changeradar@localhost:5432/changeradar"
    APP_ENV: str = "development"
    DEBUG: bool = True
    STORAGE_DIR: str = str(BASE_DIR / "storage" / "repos")
    CHROMA_PERSIST_DIR: str = str(BASE_DIR / "storage" / "chroma")

    # Semantic Embedding / RAG configuration
    EMBEDDING_PROVIDER: str = "sentence_transformer"
    EMBEDDING_MODEL_NAME: str = "all-MiniLM-L6-v2"

    # Ingestion & Safety limits
    MAX_REPO_FILES: int = 1500
    MAX_FILE_SIZE_BYTES: int = 2 * 1024 * 1024  # 2MB per file
    MAX_REPO_SIZE_BYTES: int = 100 * 1024 * 1024  # 100MB

    # GitHub Integration & CI/CD configuration (Phase 19)
    GITHUB_TOKEN: str = ""
    GITHUB_API_URL: str = "https://api.github.com"
    GITHUB_TIMEOUT_SECONDS: int = 15
    GITHUB_MAX_RETRIES: int = 2
    GITHUB_WEBHOOK_SECRET: str = ""
    # Optional GitHub App credentials for future expansion
    GITHUB_APP_ID: str = ""
    GITHUB_APP_PRIVATE_KEY: str = ""
    GITHUB_APP_INSTALLATION_ID: str = ""

    model_config = SettingsConfigDict(
        env_file=(str(BASE_DIR / ".env"), ".env"),
        extra="ignore",
    )


settings = Settings()

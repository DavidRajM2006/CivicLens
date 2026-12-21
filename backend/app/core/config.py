"""All runtime configuration comes from environment variables (or ../.env locally)."""
from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    db_host: str = "127.0.0.1"
    db_port: int = 5433
    postgres_user: str
    postgres_password: str
    postgres_db: str
    secret_key: str
    session_hours: int = 12
    cookie_secure: bool = False
    allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    upload_dir: Path = Path(__file__).resolve().parents[2] / "uploads"
    max_image_bytes: int = 5 * 1024 * 1024
    embedding_provider: str = "tfidf"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    demo_password: str = ""
    log_level: str = "INFO"

    @field_validator("secret_key")
    @classmethod
    def strong_secret(cls, value: str) -> str:
        if len(value) < 32:
            raise ValueError("SECRET_KEY must be at least 32 characters; see .env.example")
        return value

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+psycopg", self.postgres_user, self.postgres_password,
            self.db_host, self.db_port, self.postgres_db,
        )

    @property
    def origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()

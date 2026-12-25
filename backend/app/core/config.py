"""Validated settings. Everything comes from the environment or .env."""
from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET = "development-only-secret-change-me-please-0123456789"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore", env_ignore_empty=True)

    # "demo" is a public show copy: hardened like production, but it may hold sample data and offer role sign-in.
    APP_ENV: Literal["development", "test", "demo", "production"] = "development"
    # Lets anyone enter the sample accounts by picking a role on the welcome page. Never allowed in production.
    DEMO_LOGIN: bool = False
    APP_NAME: str = "SupportIQ"
    LOG_LEVEL: str = "INFO"

    DATABASE_URL: str = "postgresql+psycopg://supportiq:supportiq@localhost:5432/supportiq"
    REDIS_URL: str = "redis://localhost:6379/0"
    # Run background jobs inside the API process. For tests and one-process demos.
    TASKS_EAGER: bool = False

    JWT_SECRET_KEY: str = DEV_SECRET
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    JWT_REFRESH_TOKEN_EXPIRE_DAYS: int = 14

    AI_PROVIDER: Literal["auto", "anthropic", "openai", "local"] = "auto"
    ANTHROPIC_API_KEY: str = ""
    ANTHROPIC_MODEL: str = "claude-sonnet-5-6"
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = ""
    # "local-hash" needs no key and matches words. Set an OpenAI embedding model for meaning.
    EMBEDDING_MODEL: str = "local-hash"

    STORAGE_PROVIDER: Literal["local", "s3"] = "local"
    STORAGE_LOCAL_PATH: str = "./storage"
    S3_BUCKET: str = ""
    S3_ACCESS_KEY: str = ""
    S3_SECRET_KEY: str = ""
    S3_ENDPOINT: str = ""
    MAX_UPLOAD_MB: int = 10

    FRONTEND_URL: str = "http://localhost:5173"
    # A built browser app to serve from this process, so one address holds everything. Empty: API only.
    STATIC_DIR: str = ""
    BACKEND_URL: str = "http://localhost:8000"

    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "SupportIQ <no-reply@supportiq.local>"

    @field_validator("DATABASE_URL")
    @classmethod
    def use_psycopg3(cls, v: str) -> str:
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v

    @model_validator(mode="after")
    def refuse_unsafe_production(self):
        if self.APP_ENV == "production" and self.DEMO_LOGIN:
            raise ValueError("DEMO_LOGIN opens accounts without a password. Turn it off in production")
        if self.is_production:
            if self.JWT_SECRET_KEY == DEV_SECRET or len(self.JWT_SECRET_KEY) < 32:
                raise ValueError("Set JWT_SECRET_KEY to a random value of at least 32 characters")
            if not self.FRONTEND_URL.startswith("https://"):
                raise ValueError("FRONTEND_URL must use https in production")
        return self

    @property
    def is_production(self) -> bool:
        """True wherever the internet can reach the app, so cookies, headers and secrets are strict."""
        return self.APP_ENV in ("production", "demo")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

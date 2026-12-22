import os
import secrets
from pathlib import Path
from typing import Literal

from pydantic import Field, HttpUrl, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env", env_file_encoding="utf-8",
        env_ignore_empty=True, extra="ignore", hide_input_in_errors=True,
    )

    PROJECT_NAME: str = "Listening to Waves"
    SERVER_PORT: int = 30011
    API_V1_STR: str = "/api/v1"
    ENVIRONMENT: Literal["local", "staging", "production"] = "local"
    SECRET_KEY: str = Field(default_factory=lambda: secrets.token_urlsafe(48), repr=False)
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 8
    ADMIN_USER_IDS: list[int] = []
    ALLOW_REGISTRATION: bool | None = None
    FRONTEND_HOST: str = "http://localhost:5173"
    BACKEND_CORS_ORIGINS: list[str] = []
    SENTRY_DSN: HttpUrl | None = None

    DATABASE_URL: str | None = Field(None, repr=False)
    POSTGRES_SERVER: str | None = None
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = Field("", repr=False)
    POSTGRES_DB: str = "listening_ripples"

    WAVES_CONFIG_KEY: SecretStr | None = None
    SCHEDULER_ENABLED: bool = True
    WAVES_SMTP_HOST: str | None = None
    WAVES_SMTP_PORT: int = Field(465, ge=1, le=65535)
    WAVES_SMTP_TLS: Literal["ssl", "starttls"] = "ssl"
    WAVES_SMTP_USER: str | None = None
    WAVES_SMTP_PASSWORD: SecretStr | None = None
    WAVES_SMTP_FROM: str | None = None
    WAVES_NTFY_URL: HttpUrl = HttpUrl("https://ntfy.sh")
    WAVES_BARK_URL: HttpUrl = HttpUrl("https://api.day.app")
    DOUYIN_DEVICE_ID: int | None = Field(None, gt=0, le=2**63 - 1)
    DOUYIN_CLIENT_TOKEN: SecretStr | None = None
    DOUYIN_CLIENT_KEY: str | None = None
    DOUYIN_CLIENT_SECRET: SecretStr | None = None
    ZHIHU_ACCESS_SECRET: SecretStr | None = None
    WEIBO_CLI: Path | None = None
    WEIBO_CLI_TOKEN: SecretStr | None = None
    WAVES_OLLAMA_URL: HttpUrl = "http://127.0.0.1:11434/api/chat"
    WAVES_OLLAMA_MODEL: str | None = None

    @property
    def registration_open(self) -> bool:
        if self.ALLOW_REGISTRATION is None:
            return self.ENVIRONMENT == "local"
        return self.ALLOW_REGISTRATION

    @property
    def all_cors_origins(self) -> list[str]:
        return [s.rstrip("/") for s in self.BACKEND_CORS_ORIGINS + [self.FRONTEND_HOST]]

    @property
    def SQLALCHEMY_DATABASE_URI(self) -> str:
        if self.DATABASE_URL:
            return self.DATABASE_URL
        if not self.POSTGRES_SERVER:
            # SQLite file locks are unreliable over a Windows-to-WSL UNC share.
            if os.name == "nt" and ROOT.drive.startswith("\\\\"):
                directory = Path(os.environ.get("LOCALAPPDATA") or Path.home())
                path = directory / "listening-to-waves.db"
            else:
                path = ROOT / "waves.db"
            return "sqlite+aiosqlite:///" + path.as_posix()
        return URL.create(
            "postgresql+psycopg", self.POSTGRES_USER, self.POSTGRES_PASSWORD,
            self.POSTGRES_SERVER, self.POSTGRES_PORT, self.POSTGRES_DB,
        ).render_as_string(hide_password=False)

    @model_validator(mode="after")
    def validate_deployment(self):
        for endpoint in (self.WAVES_NTFY_URL, self.WAVES_BARK_URL):
            if endpoint.scheme != "https" or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment:
                raise ValueError("Push server URLs must use HTTPS without credentials, query or fragment")
        if self.ENVIRONMENT != "local":
            if "SECRET_KEY" not in self.model_fields_set or len(self.SECRET_KEY) < 32:
                raise ValueError("Set a persistent SECRET_KEY of at least 32 characters")
            if not (self.DATABASE_URL or self.POSTGRES_SERVER):
                raise ValueError("Configure a database before deployment")
        return self


settings = Settings()

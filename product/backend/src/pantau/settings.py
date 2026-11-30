import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PRODUCT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PRODUCT / ".env", extra="ignore", hide_input_in_errors=True)
    app_env: Literal["development", "test", "production"] = "development"
    database_url: SecretStr
    session_secret: SecretStr = Field(min_length=32)
    frontend_origin: str = "http://127.0.0.1:5173"
    session_seconds: int = Field(default=14400, ge=60, le=86400)
    worker_database_url: SecretStr | None = None
    import_max_bytes: int = Field(default=10 * 1024 * 1024, ge=1024, le=10 * 1024 * 1024)
    import_max_rows: int = Field(default=50000, ge=1, le=50000)
    upload_retention_hours: int = Field(default=24, ge=1, le=168)
    worker_lease_seconds: int = Field(default=300, ge=10, le=900)
    pantau_ai_allowed_hosts: str = "api-modelhub.aiplayground.id,api.openai.com"
    pantau_source_allowed_hosts: str = (
        "www.googleapis.com,api.x.com,graph.facebook.com,graph.threads.com,"
        "open.tiktokapis.com,news.google.com,hn.algolia.com"
    )
    smtp_host: str = ""
    smtp_port: int = Field(587, ge=1, le=65535)
    smtp_username: str = ""
    smtp_password: SecretStr | None = None
    smtp_from: str = ""
    credential_secret: SecretStr | None = None
    production_host: str = ""

    @model_validator(mode="after")
    def dev_only(self):
        if self.app_env == "production":
            from sqlalchemy.engine import make_url

            origin = urlsplit(self.frontend_origin)
            secret = self.session_secret.get_secret_value()
            credentials = self.credential_secret.get_secret_value() if self.credential_secret else ""
            if (
                origin.scheme != "https"
                or not self.production_host
                or origin.hostname != self.production_host
                or origin.port not in (None, 443)
                or origin.path not in ("", "/")
                or origin.query
                or origin.fragment
                or origin.username
                or "*" in self.production_host
                or self.production_host in {"localhost", "127.0.0.1"}
            ):
                raise ValueError(
                    "Konfigurasi produksi memerlukan origin HTTPS dan production_host yang eksplisit."
                )
            for value in (secret, credentials):
                if (
                    len(value) < 64
                    or len(set(value)) < 16
                    or any(s in value.lower() for s in ("change_me", "test_only", "development"))
                ):
                    raise ValueError("Secret produksi harus independen, acak, dan minimal 64 karakter.")
            if secret == credentials:
                raise ValueError("Secret sesi dan enkripsi produksi harus berbeda.")
            if make_url(self.database_url.get_secret_value()).username != "pantau_app":
                raise ValueError("Role aplikasi produksi harus pantau_app tanpa hak migrasi.")
            if (
                not self.worker_database_url
                or make_url(self.worker_database_url.get_secret_value()).username != "pantau_worker"
            ):
                raise ValueError("Worker produksi memerlukan role pantau_worker terpisah.")
            for key in ("PANTAU_BOOTSTRAP_ADMIN_PASSWORD", "PANTAU_BOOTSTRAP_USER_PASSWORD"):
                value = os.environ.get(key)
                if value and (len(value) < 14 or len(set(value)) < 7):
                    raise ValueError("Password bootstrap produksi terlalu lemah.")
            return self
        allowed = {"http://127.0.0.1:5173", "http://localhost:5173"}
        if self.app_env == "test":
            allowed.add("http://127.0.0.1:5174")
        if self.frontend_origin not in allowed:
            raise ValueError("Origin pengembangan harus memakai loopback port 5173.")
        return self


def migration_url() -> str:
    # Imported only by administrative tooling, never used to open API transactions.
    from dotenv import dotenv_values

    values = dotenv_values(PRODUCT / ".env")
    value = os.environ.get("MIGRATION_DATABASE_URL") or values.get("MIGRATION_DATABASE_URL")
    if not value:
        raise RuntimeError("Konfigurasi database migrasi belum tersedia.")
    return value

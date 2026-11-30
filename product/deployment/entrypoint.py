"""Read mounted secrets, never echo them or put them in process arguments."""

import os
import sys
from pathlib import Path

from sqlalchemy.engine import URL


def secret(name, required=True):
    path = Path("/run/secrets") / name
    if not path.is_file():
        if required:
            raise RuntimeError("Required mounted secret unavailable.")
        return None
    return path.read_text().strip()


def configure():
    role = os.environ.get("PANTAU_PROCESS_ROLE", "api")
    host, database = os.environ.get("PANTAU_DB_HOST", "db"), os.environ.get("PANTAU_DB_NAME", "pantau")
    if host in {"localhost", "127.0.0.1"}:
        raise RuntimeError("Container entrypoint refuses host-local PostgreSQL services.")
    def url(user, password):
        return URL.create("postgresql+psycopg", username=user, password=password, host=host, port=5432, database=database).render_as_string(hide_password=False)
    os.environ["DATABASE_URL"] = url("pantau_app", secret("database_app_password", role in {"api", "operator"}))
    os.environ["WORKER_DATABASE_URL"] = url("pantau_worker", secret("database_worker_password", role in {"worker", "operator"}))
    os.environ["SESSION_SECRET"] = secret("session_secret")
    os.environ["CREDENTIAL_SECRET"] = secret("credential_secret")
    for variable, filename in (("SMTP_USERNAME", "smtp_username"), ("SMTP_PASSWORD", "smtp_password")):
        value = secret(filename, required=False)
        if value:
            os.environ[variable] = value
    if role == "operator":
        os.environ["MIGRATION_DATABASE_URL"] = url("pantau_admin", secret("database_admin_password"))
    from pantau.settings import Settings
    Settings(_env_file=None)


if __name__ == "__main__":
    configure()
    os.execvp(sys.argv[1], sys.argv[1:])

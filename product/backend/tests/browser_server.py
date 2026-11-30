"""TEST_ONLY backend for isolated browser tests. Never connects to pantau_local."""

import logging
import os
import secrets
from pathlib import Path
from uuid import UUID

import uvicorn
from alembic import command
from alembic.config import Config
from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from pantau.auth import code_hash
from pantau.main import create_app
from pantau.settings import PRODUCT, Settings

BACKEND = Path(__file__).resolve().parents[1]


def main():
    values = dotenv_values(PRODUCT / ".env")
    urls = [values.get("TEST_MIGRATION_DATABASE_URL"), values.get("TEST_DATABASE_URL")]
    for url in urls:
        parsed = make_url(url or "")
        if parsed.host != "127.0.0.1" or parsed.port != 55432 or parsed.database != "pantau_test":
            raise SystemExit("Guard TEST_ONLY menolak database browser selain pantau_test:55432.")
    os.environ["MIGRATION_DATABASE_URL"] = urls[0]
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    command.upgrade(config, "head")
    engine = create_engine(urls[0], hide_parameters=True)
    with engine.begin() as conn:
        assert conn.execute(text("SELECT current_database()")).scalar_one() == "pantau_test"
        conn.execute(text("TRUNCATE workspaces,dev_identities CASCADE"))
        conn.execute(text("TRUNCATE login_limits, ai_providers, global_connectors"))
        for index, role in enumerate(["owner", "analyst", "viewer"], 1):
            conn.execute(
                text("INSERT INTO dev_identities(subject,display_name,access_code_hash) VALUES(:s,:n,:h)"),
                {
                    "s": UUID(int=index),
                    "n": "TEST_ONLY " + role,
                    "h": code_hash("TEST_ONLY_BROWSER_ACCESS_" + role),
                },
            )
        if os.environ.get("PANTAU_BROWSER_V2") == "1":
            from v2_external_fixtures import install

            install()
            from pantau.accounts import NewAccount, create_account
            from pantau.seed_v2 import seed

            subjects = []
            for username, role in [("alfin-admin", "ADMIN"), ("alfin-user", "USER")]:
                subjects.append(
                    create_account(
                        conn,
                        NewAccount(
                            username=username,
                            email=username + "@example.test",
                            name="TEST_ONLY " + username,
                            password="TEST_ONLY_Initial_Password_2026!",
                            application_role=role,
                        ),
                    )
                )
            seed(conn, *subjects)
    engine.dispose()
    settings = Settings(
        app_env="test",
        database_url=urls[1],
        session_secret=("TEST_ONLY_BROWSER_RUNTIME_" + "x" * 64)
        if os.environ.get("PANTAU_BROWSER_V2") == "1"
        else secrets.token_urlsafe(48),
        frontend_origin="http://127.0.0.1:5174",
    )
    app = create_app(settings)
    logging.getLogger("pantau.requests").setLevel(logging.WARNING)
    uvicorn.run(app, host="127.0.0.1", port=8001, access_log=False, log_level="warning")


if __name__ == "__main__":
    main()

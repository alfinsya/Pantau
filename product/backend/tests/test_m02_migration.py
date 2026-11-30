"""TEST_ONLY: migration roundtrip only in the guarded pantau_test database."""

from alembic import command
from alembic.config import Config
from sqlalchemy import text

from pantau.settings import PRODUCT


def test_m02_downgrade_upgrade_preserves_m01_schema(databases, monkeypatch):
    admin, _, _ = databases
    with admin.begin() as conn:
        assert conn.execute(text("SELECT current_database()")).scalar_one() == "pantau_test"
        conn.execute(text("TRUNCATE workspaces, dev_identities CASCADE"))
    monkeypatch.setenv("MIGRATION_DATABASE_URL", admin.url.render_as_string(hide_password=False))
    config = Config(str(PRODUCT / "backend/alembic.ini"))
    command.downgrade(config, "0001_workspace")
    with admin.connect() as conn:
        assert conn.execute(text("SELECT to_regclass('projects')")).scalar_one() is None
        assert conn.execute(text("SELECT to_regclass('memberships')")).scalar_one() == "memberships"
    command.upgrade(config, "head")
    with admin.connect() as conn:
        assert (
            conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == "0012_scheduled_insights"
        )

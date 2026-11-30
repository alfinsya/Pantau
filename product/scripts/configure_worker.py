"""Configure only the product cluster worker role. Never prints secrets."""

import secrets
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


def main():
    product = Path(__file__).resolve().parents[1]
    path = product / ".env"
    values = dotenv_values(path)
    admin = make_url(values["MIGRATION_DATABASE_URL"])
    assert admin.host == "127.0.0.1" and admin.port == 55432 and admin.database == "pantau_local"
    if values.get("WORKER_DATABASE_URL") and values.get("TEST_WORKER_DATABASE_URL"):
        print("Konfigurasi worker existing dipertahankan.")
        return
    password = secrets.token_hex(32)
    engine = create_engine(admin, hide_parameters=True)
    with engine.begin() as conn:
        assert conn.execute(text("SELECT current_database()")).scalar_one() == "pantau_local"
        if not conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname='pantau_worker'")).first():
            conn.execute(text("CREATE ROLE pantau_worker NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS"))
        conn.exec_driver_sql("ALTER ROLE pantau_worker LOGIN PASSWORD '" + password + "'")
    engine.dispose()
    with path.open("a", encoding="utf-8") as stream:
        for key, database in [("WORKER_DATABASE_URL", "pantau_local"), ("TEST_WORKER_DATABASE_URL", "pantau_test")]:
            url = admin.set(username="pantau_worker", password=password, database=database)
            stream.write("\n" + key + "=" + url.render_as_string(hide_password=False))
        stream.write("\n")
    print("Role worker disiapkan hanya pada cluster product:55432; secret tersimpan lokal.")


if __name__ == "__main__":
    main()

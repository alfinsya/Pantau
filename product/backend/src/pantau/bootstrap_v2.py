"""Idempotent, administrative bootstrap. Never resets existing passwords."""

import argparse
import getpass
import os

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from pantau.accounts import NewAccount, create_account
from pantau.settings import migration_url


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--non-interactive", action="store_true")
    parser.add_argument("--production", action="store_true")
    args = parser.parse_args()
    url = make_url(migration_url())
    if args.production:
        from pantau.settings import Settings

        settings = Settings()
        target = make_url(settings.database_url.get_secret_value())
        if (
            settings.app_env != "production"
            or url.username != "pantau_admin"
            or (url.host, url.port, url.database) != (target.host, target.port, target.database)
            or (url.host in {"127.0.0.1", "localhost"} and url.port == 5432)
        ):
            raise SystemExit(
                "Production bootstrap refused: settings and operator database target must match."
            )
    elif (url.host, url.port, url.database) != ("127.0.0.1", 55432, "pantau_local"):
        raise SystemExit("Bootstrap hanya diizinkan pada pantau_local:55432.")
    engine = create_engine(url, hide_parameters=True)
    admin_email = os.environ.get("PANTAU_BOOTSTRAP_ADMIN_EMAIL", "").strip()
    user_email = os.environ.get("PANTAU_BOOTSTRAP_USER_EMAIL", "").strip()
    if not admin_email or not user_email:
        raise SystemExit("Set PANTAU_BOOTSTRAP_ADMIN_EMAIL and PANTAU_BOOTSTRAP_USER_EMAIL first.")
    specs = [
        ("alfin-admin", admin_email, "ADMIN", "PANTAU_BOOTSTRAP_ADMIN_PASSWORD"),
        ("alfin-user", user_email, "USER", "PANTAU_BOOTSTRAP_USER_PASSWORD"),
    ]
    messages = []
    with engine.begin() as conn:
        used_passwords = set()
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('pantau-bootstrap-v2',0))"))
        for username, email, role, variable in specs:
            existing = (
                conn.execute(
                    text("SELECT username,email FROM accounts WHERE username=:u OR email=:e"),
                    {"u": username, "e": email},
                )
                .mappings()
                .first()
            )
            if existing:
                if (existing["username"], existing["email"]) != (username, email):
                    raise SystemExit("Konflik username/email; tidak ada akun yang ditimpa.")
                messages.append(f"{username}: already exists; password unchanged")
                continue
            password = os.environ.get(variable)
            if not password and not args.non_interactive:
                password = getpass.getpass(f"Password awal untuk {username} (14–128 karakter): ")
                if password != getpass.getpass("Ulangi password: "):
                    raise SystemExit("Konfirmasi password berbeda.")
            if not password:
                raise SystemExit(f"Set {variable} atau jalankan tanpa --non-interactive.")
            if password in used_passwords:
                raise SystemExit("Kedua akun wajib memakai password yang berbeda.")
            used_passwords.add(password)
            create_account(
                conn,
                NewAccount(
                    username=username, email=email, name=username, password=password, application_role=role
                ),
            )
            messages.append(f"{username}: created; forced password change enabled")
    for message in messages:
        print(message)
    engine.dispose()


if __name__ == "__main__":
    main()

"""Idempotent isolated container cluster initialization, never local Windows databases."""

import os
import re

import psycopg
from psycopg import sql

from entrypoint import secret


def main():
    host, database = os.environ.get("PANTAU_DB_HOST", "db"), os.environ.get("PANTAU_DB_NAME", "pantau")
    if host != "db" or not re.fullmatch(r"[a-z][a-z0-9_]{2,62}", database):
        raise SystemExit("Initializer only accepts its isolated container database service.")
    with psycopg.connect(host=host, port=5432, user="postgres", password=secret("postgres_password"), dbname="postgres", autocommit=True) as conn:
        for role, permission in [("pantau_admin", "BYPASSRLS"), ("pantau_app", "NOBYPASSRLS"), ("pantau_worker", "NOBYPASSRLS")]:
            if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", [role]).fetchone():
                password = secret("database_"+role.removeprefix("pantau_")+"_password")
                conn.execute(sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT {} PASSWORD {}").format(sql.Identifier(role), sql.SQL(permission), sql.Literal(password)))
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname=%s", [database]).fetchone():
            conn.execute(sql.SQL("CREATE DATABASE {} OWNER pantau_admin").format(sql.Identifier(database)))
    print("Isolated container roles and database available; existing passwords preserved.")


if __name__ == "__main__":
    main()

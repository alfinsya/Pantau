"""Kelola hanya cluster PostgreSQL milik product, bukan service/data pengguna yang sudah ada."""
import argparse
import json
import os
import secrets
import socket
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
DATA = LOCAL / "pgdata"
PORT = 55432


def run(command):
    # A daemon can inherit pipe handles on Windows. File handles allow pg_ctl to return without
    # waiting for an EOF from the long-running postgres child. Output never contains a password.
    with tempfile.TemporaryFile() as output:
        result = subprocess.run(command, stdout=output, stderr=output, stdin=subprocess.DEVNULL,
                                timeout=120,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        output.seek(0)
        message = output.read().decode("utf-8", errors="replace")
    if result.returncode:
        raise RuntimeError("Perintah PostgreSQL gagal. Periksa log lokal product/.local/postgres.log.")
    return message


def main():
    parser = argparse.ArgumentParser(description="PostgreSQL terisolasi Pantau pada 127.0.0.1:55432.")
    parser.add_argument("command", choices=["start", "stop", "status"])
    parser.add_argument("--pg-bin", default=r"C:\Program Files\PostgreSQL\18\bin")
    args = parser.parse_args()
    binary = Path(args.pg_bin)
    suffix = ".exe" if os.name == "nt" else ""
    ctl = str(binary / ("pg_ctl" + suffix))
    if not Path(ctl).is_file():
        parser.error("Binaries PostgreSQL tidak ditemukan. Tentukan --pg-bin; tidak ada instalasi otomatis.")
    if not DATA.resolve().is_relative_to(ROOT.resolve()):
        parser.error("Path cluster tidak berada dalam product.")
    if args.command in {"stop", "status"}:
        print(run([ctl, "-D", str(DATA), args.command] + (["-m", "fast", "-w"] if args.command == "stop" else [])))
        return
    LOCAL.mkdir(exist_ok=True)
    config_file = LOCAL / "database-config.json"
    if not config_file.exists():
        if DATA.exists() or (ROOT / ".env").exists():
            parser.error("Konfigurasi/data sudah ada tanpa manifest. Tidak menimpa; periksa manual.")
        for port in [PORT]:
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", port)) == 0:
                    parser.error("Port 55432 sedang dipakai. Tidak menyentuh instance yang tidak dikenal.")
        config_file.write_text(json.dumps({"admin_password": secrets.token_urlsafe(32),
                                          "app_password": secrets.token_urlsafe(32),
                                          "session_secret": secrets.token_urlsafe(48)}), encoding="utf-8")
    cfg = json.loads(config_file.read_text(encoding="utf-8"))
    if not (DATA / "PG_VERSION").exists():
        password_file = LOCAL / "init-password.txt"
        password_file.write_text(cfg["admin_password"], encoding="utf-8")
        try:
            run([str(binary / ("initdb"+suffix)), "-D", str(DATA), "-U", "pantau_admin",
                 "--encoding=UTF8", "--locale=C", "--auth-host=scram-sha-256", "--auth-local=scram-sha-256",
                 "--pwfile="+str(password_file)])
        finally:
            password_file.unlink(missing_ok=True)
    status = subprocess.run([ctl, "-D", str(DATA), "status"], capture_output=True,
                            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    if status.returncode:
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", PORT)) == 0:
                parser.error("Port cluster dipakai proses lain; tidak melanjutkan.")
        run([ctl, "-D", str(DATA), "-l", str(LOCAL / "postgres.log"),
             "-o", f"-p {PORT} -h 127.0.0.1", "-w", "start"])
    import psycopg
    from psycopg import sql

    with psycopg.connect(host="127.0.0.1", port=PORT, dbname="postgres", user="pantau_admin",
                         password=cfg["admin_password"], autocommit=True) as conn:
        if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname='pantau_app'").fetchone():
            conn.execute(sql.SQL("CREATE ROLE pantau_app LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB "
                                 "NOCREATEROLE NOREPLICATION PASSWORD {}").format(sql.Literal(cfg["app_password"])))
        for name in ["pantau_local", "pantau_test"]:
            if not conn.execute("SELECT 1 FROM pg_database WHERE datname=%s", (name,)).fetchone():
                conn.execute(sql.SQL("CREATE DATABASE {} OWNER pantau_admin").format(sql.Identifier(name)))
    for name in ["pantau_local", "pantau_test"]:
        with psycopg.connect(host="127.0.0.1", port=PORT, dbname=name, user="pantau_admin",
                             password=cfg["admin_password"], autocommit=True) as conn:
            conn.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    env = ROOT / ".env"
    if not env.exists():
        def url(user, password, database):
            return f"postgresql+psycopg://{user}:{password}@127.0.0.1:{PORT}/{database}"
        values = {
            "APP_ENV": "development", "DATABASE_URL": url("pantau_app", cfg["app_password"], "pantau_local"),
            "MIGRATION_DATABASE_URL": url("pantau_admin", cfg["admin_password"], "pantau_local"),
            "TEST_DATABASE_URL": url("pantau_app", cfg["app_password"], "pantau_test"),
            "TEST_MIGRATION_DATABASE_URL": url("pantau_admin", cfg["admin_password"], "pantau_test"),
            "SESSION_SECRET": cfg["session_secret"], "FRONTEND_ORIGIN": "http://127.0.0.1:5173",
        }
        with env.open("x", encoding="utf-8") as output:
            output.write("\n".join(f"{key}={value}" for key, value in values.items())+"\n")
    print("PostgreSQL product siap pada loopback:55432; pantau_local dan pantau_test terpisah.")
    print("Secret hanya disimpan pada product/.env dan product/.local; tidak dicetak.")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("Persiapan database belum berhasil. Periksa binaries/path dan log lokal; secret tidak dicetak.")

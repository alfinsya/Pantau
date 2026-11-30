"""Administrasi identitas khusus lingkungan lokal; tidak membuat data bisnis."""

import argparse
import secrets
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from pantau.auth import code_hash
from pantau.settings import PRODUCT, migration_url


def main():
    parser = argparse.ArgumentParser(description="Buat identitas pengembangan lokal, tanpa role client.")
    parser.add_argument("--name", required=True, help="Nama tampilan pengembang.")
    args = parser.parse_args()
    name = args.name.strip()
    if not 1 <= len(name) <= 100:
        parser.error("Nama wajib 1–100 karakter.")
    url = migration_url()
    parsed = make_url(url)
    if parsed.host not in {"127.0.0.1", "localhost"} or parsed.database != "pantau_local":
        parser.error("Perintah ini hanya diizinkan pada database pantau_local di loopback.")
    subject, code = uuid4(), secrets.token_urlsafe(32)
    path: Path = PRODUCT / ".local" / f"access-{subject}.txt"
    path.parent.mkdir(exist_ok=True)
    engine = create_engine(url, hide_parameters=True)
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO dev_identities(subject,display_name,access_code_hash) VALUES(:s,:n,:h)"),
            {"s": subject, "n": name, "h": code_hash(code)},
        )
        with path.open("x", encoding="utf-8") as output:
            output.write(code + "\n")
    engine.dispose()
    print(f"Identitas lokal dibuat. Subject: {subject}")
    print(f"Kode akses disimpan pada file lokal yang diabaikan Git: {path}")
    print("Buka file tersebut sendiri, lalu masukkan kode pada halaman masuk. Jangan membagikan isinya.")


if __name__ == "__main__":
    main()

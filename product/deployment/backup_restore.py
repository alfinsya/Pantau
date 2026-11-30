"""Private Compose database backup and restore rehearsal; never replaces an existing database."""

import argparse
import hashlib
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / ".deployment/backups"


def private_folder():
    FOLDER.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name == "nt":
        import getpass

        result = subprocess.run(
            [
                "icacls",
                str(FOLDER),
                "/inheritance:r",
                "/grant:r",
                f"{getpass.getuser()}:(OI)(CI)F",
                "SYSTEM:(OI)(CI)F",
            ],
            capture_output=True,
        )
        if result.returncode:
            raise RuntimeError("Cannot secure backup directory; backup refused.")


def digest(path):
    hashed = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hashed.update(chunk)
    return hashed.hexdigest()


def configuration(args):
    if not re.fullmatch(r"pantau-[a-z0-9][a-z0-9_-]{0,45}", args.project):
        raise ValueError("Use an explicit pantau-* Compose project name.")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}", args.domain):
        raise ValueError("Invalid domain.")
    compose = ["docker", "compose", "-p", args.project, "-f", str(ROOT / "deployment/compose.yaml")]
    if args.test_only:
        if args.project != "pantau-v2-testonly" or args.domain != "pantau.test":
            raise ValueError("TEST_ONLY requires pantau-v2-testonly / pantau.test.")
        compose += ["-f", str(ROOT / "deployment/compose.test.yaml")]
    env = os.environ | {"PANTAU_DOMAIN": args.domain}

    def command(arguments, *, input_file=None, output_file=None, timeout=300):
        result = subprocess.run(
            compose + arguments,
            env=env,
            stdin=input_file,
            stdout=output_file or subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )
        if result.returncode:
            # Database errors may include row contents; never forward them to a shared log.
            raise RuntimeError("Compose backup/rehearsal command failed; private output withheld.")
        return result.stdout

    config = json.loads(command(["config", "--format", "json"]))
    if config["name"] != args.project or config["services"]["db"].get("ports"):
        raise RuntimeError("Refusing database with public/host port bindings or a different project.")
    rows = [
        json.loads(line) for line in command(["ps", "--format", "json", "db"]).decode().splitlines() if line
    ]
    if len(rows) != 1 or rows[0].get("State") != "running" or rows[0].get("Project") != args.project:
        raise RuntimeError("The selected project's database is not running.")
    return command


def sql(command, database, statement):
    return (
        command(
            [
                "exec",
                "-T",
                "db",
                "psql",
                "-U",
                "postgres",
                "-d",
                database,
                "-v",
                "ON_ERROR_STOP=1",
                "-Atc",
                statement,
            ]
        )
        .decode()
        .strip()
    )


def backup(command, project):
    private_folder()
    head = sql(command, "pantau", "SELECT version_num FROM public.alembic_version")
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    path = FOLDER / (name + ".dump")
    # Binary subprocess stdout goes directly to a private file, never a PowerShell text redirect.
    with path.open("xb") as stream:
        os.chmod(path, 0o600)
        command(["exec", "-T", "db", "pg_dump", "-U", "postgres", "-d", "pantau", "-Fc"], output_file=stream)
    manifest = {
        "format": 1,
        "project": project,
        "database": "pantau",
        "schema_head_before_dump": head,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "file": path.name,
        "bytes": path.stat().st_size,
        "sha256": digest(path),
        "scope": "PostgreSQL consistent database snapshot; secret files and model files backed up separately",
    }
    with path.with_suffix(".json").open("x", encoding="utf8") as stream:
        os.chmod(path.with_suffix(".json"), 0o600)
        json.dump(manifest, stream, indent=2)
    return {
        "status": "BACKUP_WRITTEN",
        "manifest": str(path.with_suffix(".json")),
        "restore_rehearsal": "NOT_YET_RUN",
        "deployment_secret_files_included": False,
    }


def restore(command, project, manifest_path):
    private_folder()
    manifest_path = Path(manifest_path).resolve()
    if manifest_path.parent != FOLDER.resolve() or manifest_path.suffix != ".json":
        raise ValueError("Manifest must be inside product/.deployment/backups.")
    manifest = json.loads(manifest_path.read_text(encoding="utf8"))
    path = (FOLDER / manifest["file"]).resolve()
    if path.parent != FOLDER.resolve() or path.suffix != ".dump" or manifest.get("project") != project:
        raise ValueError("Backup path/project mismatch.")
    if path.stat().st_size != manifest["bytes"] or digest(path) != manifest["sha256"]:
        raise ValueError("Backup checksum/size mismatch; database creation refused.")
    name = "pantau_restore_" + uuid4().hex
    # Always create a fresh name. No --clean, DROP, ALTER DATABASE or connection cutover.
    command(["exec", "-T", "db", "createdb", "-U", "postgres", "-O", "pantau_admin", name])
    with path.open("rb") as stream:
        command(
            ["exec", "-T", "db", "pg_restore", "-U", "postgres", "-d", name, "--exit-on-error"],
            input_file=stream,
        )
    head = sql(command, name, "SELECT version_num FROM public.alembic_version")
    if head != manifest["schema_head_before_dump"]:
        raise RuntimeError("Restored schema differs from manifest; no cutover performed.")
    tables = sql(
        command, name, "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"
    ).splitlines()
    if not tables or not all(re.fullmatch(r"[a-z_]+", table) for table in tables):
        raise RuntimeError("Unexpected restored schema.")
    count_sql = " UNION ALL ".join(f"SELECT '{table}',count(*) FROM public.\"{table}\"" for table in tables)
    counts = {
        table: int(count)
        for table, count in (line.split("|") for line in sql(command, name, count_sql).splitlines())
    }
    report = {
        "status": "RESTORE_REHEARSAL_PASS",
        "project": project,
        "recovery_database": name,
        "schema_head": head,
        "backup_sha256": manifest["sha256"],
        "table_counts": counts,
        "application_cutover": False,
        "original_database_modified": False,
        "scope": "Backup restored and all public tables read; concurrent source-table equality not asserted",
    }
    output = manifest_path.with_name(manifest_path.stem + "-restore-" + name[-8:] + ".json")
    with output.open("x", encoding="utf8") as stream:
        os.chmod(output, 0o600)
        json.dump(report, stream, indent=2)
    return {
        k: report[k]
        for k in (
            "status",
            "recovery_database",
            "schema_head",
            "application_cutover",
            "original_database_modified",
        )
    } | {"report": str(output)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("backup", "restore-rehearsal"))
    parser.add_argument("--project", required=True)
    parser.add_argument("--domain", required=True)
    parser.add_argument("--test-only", action="store_true")
    parser.add_argument("--manifest")
    args = parser.parse_args()
    if (args.action == "restore-rehearsal") != bool(args.manifest):
        parser.error("--manifest is required only for restore-rehearsal.")
    try:
        command = configuration(args)
        result = (
            backup(command, args.project)
            if args.action == "backup"
            else restore(command, args.project, args.manifest)
        )
    except Exception as exc:
        # No raw database/subprocess output and no credential-bearing environment values.
        raise SystemExit(
            "Backup/rehearsal failed ("
            + type(exc).__name__
            + "); existing application database was not replaced."
        ) from None
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

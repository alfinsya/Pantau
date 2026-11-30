"""Backup safety guards run without connecting to any database."""

import importlib.util
import json
from argparse import Namespace
from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[2] / "deployment/backup_restore.py"
SPEC = importlib.util.spec_from_file_location("pantau_backup_tool", PATH)
tool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tool)


def test_restore_rejects_tamper_and_foreign_paths_before_database_creation(tmp_path, monkeypatch):
    monkeypatch.setattr(tool, "FOLDER", tmp_path)
    monkeypatch.setattr(tool, "private_folder", lambda: None)
    backup = tmp_path / "test-only.dump"
    backup.write_bytes(b"TEST_ONLY backup, not a PostgreSQL dump")
    manifest = tmp_path / "test-only.json"
    value = {
        "file": backup.name,
        "project": "pantau-v2-testonly",
        "bytes": backup.stat().st_size,
        "sha256": "0" * 64,
    }
    manifest.write_text(json.dumps(value), encoding="utf8")
    calls = []

    def command(*args, **kwargs):
        calls.append(args)
        raise AssertionError("Invalid restore must not contact PostgreSQL")

    with pytest.raises(ValueError, match="checksum"):
        tool.restore(command, "pantau-v2-testonly", manifest)
    value["sha256"] = tool.digest(backup)
    value["project"] = "pantau-foreign"
    manifest.write_text(json.dumps(value), encoding="utf8")
    with pytest.raises(ValueError, match="project"):
        tool.restore(command, "pantau-v2-testonly", manifest)
    with pytest.raises(ValueError, match="inside"):
        tool.restore(command, "pantau-v2-testonly", tmp_path.parent / "foreign.json")
    assert calls == []


def test_configuration_rejects_foreign_test_project_and_exposed_database(monkeypatch):
    args = Namespace(project="other-project", domain="pantau.test", test_only=True)
    with pytest.raises(ValueError):
        tool.configuration(args)
    args.project = "pantau-production"
    with pytest.raises(ValueError, match="TEST_ONLY"):
        tool.configuration(args)
    args.project = "pantau-v2-testonly"
    value = {"name": args.project, "services": {"db": {"ports": [{"published": 5432}]}}}

    class Result:
        returncode = 0
        stdout = json.dumps(value).encode()

    monkeypatch.setattr(tool.subprocess, "run", lambda *a, **k: Result())
    with pytest.raises(RuntimeError, match="port bindings"):
        tool.configuration(args)

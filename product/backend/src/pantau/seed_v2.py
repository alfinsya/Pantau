"""Explicit reproducible synthetic research data; no real political claims or URLs."""

import argparse
import json
import random
from datetime import datetime, timedelta, timezone
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from pantau.datasets_v2 import write_revision
from pantau.settings import migration_url

SEED_VERSION = "political-research-v1-20261128"
NAMESPACE = uuid5(NAMESPACE_URL, "pantau:" + SEED_VERSION)


def generated_records(kind, n):
    rng = random.Random(20261128 + sum(map(ord, kind)))
    generated = datetime.now(timezone.utc).isoformat()
    rows = []
    for i in range(n):
        label = rng.choice(["positive", "negative", "neutral", "unknown"])
        entity = rng.choice(["Kandidat A", "Kandidat B"])
        row = {
            "record_id": f"synthetic-{kind}-{i + 1}",
            "record_type": kind,
            "entity": entity,
            "platform": "News"
            if kind == "news"
            else rng.choice(["YouTube", "X / Twitter", "TikTok", "Instagram", "Facebook"]),
            "published_at": (
                datetime(2026, 10, 1, tzinfo=timezone.utc) + timedelta(hours=rng.randrange(24 * 50))
            ).isoformat(),
            "text": f"Konten sintetis penelitian mengenai {entity}; sampel {kind} {i + 1}.",
            "author_id": f"synthetic-author-{rng.randrange(300)}",
            "sentiment": label,
            "sentiment_basis": "synthetic_assigned_label",
            "topic": rng.choice(["Ekonomi", "Pendidikan", "Kesehatan", "Lingkungan", "Tata kelola"]),
            "engagement": rng.randrange(0, 2000),
            "original_url": None,
            "language": "id",
            "is_synthetic": True,
            "source_type": "synthetic",
            "generation_timestamp": generated,
            "seed_version": SEED_VERSION,
            "provenance": {
                "generator": "pantau.seed_v2",
                "random_seed": 20261128,
                "not_actual_political_events": True,
            },
        }
        rows.append(row)
    return rows


def seed(conn, admin_subject, user_subject):
    workspace = uuid5(NAMESPACE, "workspace")
    project = uuid5(NAMESPACE, "project")
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('pantau-v2-research-seed',0))"))
    conn.execute(
        text("INSERT INTO workspaces(id,name) VALUES(:id,'Riset sintetis Pantau V2') ON CONFLICT DO NOTHING"),
        {"id": workspace},
    )
    for subject, role in [(admin_subject, "owner"), (user_subject, "analyst")]:
        conn.execute(
            text(
                "INSERT INTO memberships(workspace_id,subject,role) VALUES(:w,:s,:r) ON CONFLICT DO NOTHING"
            ),
            {"w": workspace, "s": subject, "r": role},
        )
    conn.execute(
        text(
            (
                "INSERT INTO projects(id,workspace_id,name,timezone) VALUES(:id,:w,:n,'Asia/"
                "Jakarta') ON CONFLICT DO NOTHING"
            )
        ),
        {"id": project, "w": workspace, "n": "Analisis Pemilihan Wakil Presiden Indonesia 2026"},
    )
    result = []
    for kind, count in [("mention", 10000), ("news", 2000), ("engagement", 5000)]:
        did = uuid5(NAMESPACE, kind)
        existing = conn.execute(text("SELECT id FROM analytical_datasets WHERE id=:id"), {"id": did}).first()
        if existing:
            result.append({"dataset_id": did, "kind": kind, "status": "already_exists"})
            continue
        d = {"id": did, "workspace_id": workspace, "project_id": project}
        conn.execute(
            text(
                (
                    "INSERT INTO analytical_datasets(id,workspace_id,project_id,name,source_type"
                    ",is_synthetic,provenance) VALUES(:id,:workspace_id,:project_id,:n,'syntheti"
                    "c',true,CAST(:prov AS jsonb))"
                )
            ),
            {
                **d,
                "n": f"Riset sintetis — {kind}",
                "prov": json.dumps(
                    {
                        "seed_version": SEED_VERSION,
                        "project_type": "Political Analytics",
                        "description": (
                            "Studi penelitian hipotetis; bukan jadwal atau kondisi politik aktual."
                        ),
                        "entities": ["Kandidat A", "Kandidat B"],
                    }
                ),
            },
        )
        revision = write_revision(conn, d, generated_records(kind, count))
        result.append({"dataset_id": did, "kind": kind, **revision})
    return {"workspace_id": workspace, "project_id": project, "datasets": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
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
            raise SystemExit("Production seed refused: operator and runtime database target must match.")
    elif (url.host, url.port, url.database) != ("127.0.0.1", 55432, "pantau_local"):
        raise SystemExit("Seed hanya diizinkan pada pantau_local:55432.")
    engine = create_engine(url, hide_parameters=True)
    with engine.begin() as conn:
        accounts = dict(
            conn.execute(
                text(
                    "SELECT username,subject FROM accounts "
                    "WHERE username IN ('alfin-admin','alfin-user') AND active"
                )
            ).all()
        )
        if len(accounts) != 2:
            raise SystemExit(
                "Jalankan bootstrap_v2 dahulu; tidak ada akun atau password yang dibuat diam-diam."
            )
        from pantau.seed_research import seed_extended

        result = seed_extended(conn, accounts["alfin-admin"], accounts["alfin-user"])
    print(json.dumps(result, default=str, indent=2))


if __name__ == "__main__":
    main()

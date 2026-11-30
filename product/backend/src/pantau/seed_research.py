"""Additive research scenarios derived from persisted synthetic source revisions."""

import json
import random
from collections import Counter, defaultdict
from datetime import datetime, timezone
from uuid import uuid5
from zoneinfo import ZoneInfo

from sqlalchemy import text

from pantau.data_studio import load_rows
from pantau.datasets_v2 import write_revision
from pantau.seed_v2 import NAMESPACE, seed

EXTENSION = "political-research-extension-v1-20261129"


def seed_extended(conn, admin_subject, user_subject):
    base = seed(conn, admin_subject, user_subject)
    pid, wid = base["project_id"], base["workspace_id"]
    conn.execute(
        text("UPDATE projects SET settings=CAST(:s AS jsonb) WHERE id=:id AND settings='{}'::jsonb"),
        {
            "id": pid,
            "s": json.dumps(
                {
                    "project_type": "Political Analytics",
                    "description": "Studi hipotetis dari data sintetis; bukan kondisi atau jadwal politik "
                    "aktual.",
                    "analysis_objective": "Eksplorasi sentimen, perhatian publik, dan skenario institusional "
                    "hipotetis",
                }
            ),
        },
    )
    mention_id = uuid5(NAMESPACE, "mention")
    source = (
        conn.execute(
            text("SELECT * FROM analytical_revisions WHERE dataset_id=:id ORDER BY version LIMIT 1"),
            {"id": mention_id},
        )
        .mappings()
        .one()
    )
    rows = load_rows(conn, source["id"])
    generated = datetime.now(timezone.utc).isoformat()
    metadata = {
        "is_synthetic": True,
        "source_type": "synthetic",
        "generation_timestamp": generated,
        "seed_version": EXTENSION,
        "provenance": {
            "generator": "pantau.seed_research",
            "source_revision": str(source["id"]),
            "source_checksum": source["checksum"],
            "not_actual_political_events": True,
        },
    }
    sentiment = Counter((r["entity"], r["sentiment"], r["platform"]) for r in rows)
    topics = Counter((r["entity"], r["topic"]) for r in rows)
    platforms = Counter(r["platform"] for r in rows)
    daily = defaultdict(lambda: {"mention_count": 0, "engagement": 0})
    for row in rows:
        day = (
            datetime.fromisoformat(row["published_at"])
            .astimezone(ZoneInfo("Asia/Jakarta"))
            .date()
            .isoformat()
        )
        key = (day, row["entity"], row["sentiment"])
        daily[key]["mention_count"] += 1
        daily[key]["engagement"] += row["engagement"]
    datasets = {
        "sentiment": [
            {"entity": e, "sentiment": s, "platform": p, "mention_count": n}
            for (e, s, p), n in sorted(sentiment.items())
        ],
        "topic": [{"entity": e, "topic": t, "mention_count": n} for (e, t), n in sorted(topics.items())],
        "platform_distribution": [{"platform": p, "mention_count": n} for p, n in sorted(platforms.items())],
        "daily_trends": [
            {"published_at": day + "T00:00:00+07:00", "entity": e, "sentiment": s, **n}
            for (day, e, s), n in sorted(daily.items())
        ],
    }
    rng = random.Random(20261129)
    datasets["institutional_scenarios"] = [
        {
            "institution_id": f"Hypothetical-{i + 1:02d}",
            "institution": f"Institusi hipotetis {i + 1:02d}",
            "entity": rng.choice(["Kandidat A", "Kandidat B", "Uncommitted"]),
            "seats": rng.randint(5, 35),
            "verification_status": "hypothetical_not_verified",
            "published_at": f"2026-11-{i + 1:02d}T00:00:00+07:00",
            "evidence_url": None,
            "assumption": "Simulasi buatan; bukan kursi, dukungan, atau pernyataan institusi nyata.",
        }
        for i in range(24)
    ]
    anchors = [
        ("DKI Jakarta", -6.2, 106.8),
        ("Jawa Barat", -6.91, 107.61),
        ("Jawa Timur", -7.25, 112.75),
        ("Sumatera Utara", 3.59, 98.67),
        ("Sulawesi Selatan", -5.14, 119.42),
        ("Bali", -8.65, 115.22),
        ("Papua", -2.53, 140.72),
        ("Kalimantan Barat", -0.02, 109.34),
    ]
    geographic = []
    for row in rows:
        province, latitude, longitude = rng.choice(anchors)
        geographic.append(
            dict(row)
            | {
                "province": province,
                "latitude": round(latitude + rng.uniform(-0.05, 0.05), 4),
                "longitude": round(longitude + rng.uniform(-0.05, 0.05), 4),
                "location_basis": "synthetic_assigned_location_not_inferred_from_author",
            }
        )
    datasets["geographic_mentions"] = geographic
    result = []
    for kind, records in datasets.items():
        did = uuid5(NAMESPACE, EXTENSION + ":" + kind)
        if conn.execute(text("SELECT 1 FROM analytical_datasets WHERE id=:id"), {"id": did}).first():
            result.append({"kind": kind, "dataset_id": did, "status": "already_exists"})
            continue
        d = {"id": did, "workspace_id": wid, "project_id": pid}
        conn.execute(
            text("""INSERT INTO analytical_datasets
            (id,workspace_id,project_id,name,source_type,is_synthetic,provenance)
            VALUES(:id,:workspace_id,:project_id,:name,'synthetic',true,CAST(:p AS jsonb))"""),
            {
                **d,
                "name": "Riset sintetis — " + kind,
                "p": json.dumps({**metadata["provenance"], "seed_version": EXTENSION, "kind": kind}),
            },
        )
        enriched = [dict(row) | metadata for row in records]
        written = write_revision(
            conn,
            d,
            enriched,
            {
                "operation": "synthetic_seed_derivation",
                "parent_revision": str(source["id"]),
                "seed_version": EXTENSION,
            },
        )
        result.append({"kind": kind, "dataset_id": did, **written})
    forecast_id = uuid5(NAMESPACE, EXTENSION + ":mention-forecast")
    forecast_ids = []
    for forecast_kind, target_kind, filters in [
        ("mention", "mention", {}),
        ("negative_sentiment", "mention", {"sentiment": "negative"}),
        ("media", "news", {}),
    ]:
        identifier = (
            forecast_id
            if forecast_kind == "mention"
            else uuid5(NAMESPACE, EXTENSION + ":forecast:" + forecast_kind)
        )
        forecast_ids.append(str(identifier))
        target_revision = conn.execute(
            text("SELECT id FROM analytical_revisions WHERE dataset_id=:d ORDER BY version LIMIT 1"),
            {"d": uuid5(NAMESPACE, target_kind)},
        ).scalar_one()
        conn.execute(
            text("""INSERT INTO analytical_runs(id,workspace_id,project_id,revision_id,kind,status,config)
        VALUES(:id,:w,:p,:r,'forecast','queued',CAST(:c AS jsonb)) ON CONFLICT DO NOTHING"""),
            {
                "id": identifier,
                "w": wid,
                "p": pid,
                "r": target_revision,
                "c": json.dumps(
                    {
                        "algorithm": "moving_average",
                        "horizon": 14,
                        "seed": 42,
                        "timezone": "Asia/Jakarta",
                        "features": [],
                        "actor_subject": str(admin_subject),
                        "forecast_filter": filters,
                    }
                ),
            },
        )
    pages = [
        ("Executive Overview", "mention", ["kpi", "trend", "platform", "entity", "insight_history"]),
        ("Sentiment Analysis", "mention", ["kpi", "sentiment", "trend", "platform", "topic", "entity"]),
        ("Media & Public Attention", "news", ["kpi", "trend", "entity", "topic"]),
        (
            "Institutional Support & Scenario",
            EXTENSION + ":institutional_scenarios",
            ["kpi", "entity", "scenario", "table"],
        ),
        ("Predictive Analytics", "mention", ["kpi", "trend", "forecasts", "insight_history"]),
    ]
    for i, (title, kind, widgets) in enumerate(pages, 1):
        did = uuid5(NAMESPACE, kind)
        revision_id = conn.execute(
            text("SELECT id FROM analytical_revisions WHERE dataset_id=:d ORDER BY version LIMIT 1"),
            {"d": did},
        ).scalar_one()
        chart_definitions = {
            1: [
                ("kpi", "Total berita tercatat", "record_type", None, None, "count", "news"),
                ("treemap", "Topik percakapan", "topic", None, None, "count", None),
            ],
            2: [
                ("stacked_bar", "Sentimen per entitas", "entity", None, "sentiment", "count", None),
                ("stacked_bar", "Sentimen per platform", "platform", None, "sentiment", "count", None),
                ("heatmap", "Sentimen per topik", "topic", None, "sentiment", "count", None),
                ("wordcloud", "Kata dalam konten sintetis", "text", None, None, "count", None),
                ("table", "Detail percakapan", "entity", None, None, "count", None),
            ],
            3: [
                ("pie", "Share of voice dalam pemberitaan", "entity", None, None, "count", None),
                ("histogram", "Distribusi engagement tercatat", "entity", "engagement", None, "count", None),
                ("pie", "Platform percakapan publik sintetis", "platform", None, None, "count", "mention"),
                ("wordcloud", "Kata dalam pemberitaan sintetis", "text", None, None, "count", None),
                ("table", "Detail pemberitaan", "entity", None, None, "count", None),
            ],
            4: [
                ("bar", "Distribusi kursi hipotetis", "entity", "seats", None, "sum", None),
                ("pie", "Status bukti sumber", "verification_status", None, None, "count", None),
            ],
            5: [("bar", "Volume menurut sumber", "platform", None, None, "count", None)],
        }
        chart_specs = {}
        for j, (chart_type, label, dimension, metric, grouping, aggregation, binding) in enumerate(
            chart_definitions[i], 1
        ):
            key = f"chart_seed{i}{j:04d}"
            spec = {
                "type": chart_type,
                "title": label,
                "dimension": dimension,
                "metric": metric,
                "grouping": grouping,
                "aggregation": aggregation,
            }
            if binding:
                bound_id = uuid5(NAMESPACE, binding)
                bound_revision = conn.execute(
                    text("SELECT id FROM analytical_revisions WHERE dataset_id=:d ORDER BY version LIMIT 1"),
                    {"d": bound_id},
                ).scalar_one()
                spec |= {"dataset_id": str(bound_id), "revision_id": str(bound_revision)}
            chart_specs[key] = spec
        configuration = {
            "dataset_id": str(did),
            "revision_id": str(revision_id),
            "widgets": widgets + list(chart_specs),
            "layout": [],
            "filters": {},
            "chart_specs": chart_specs,
            "forecast_run_ids": forecast_ids if i == 5 else [],
        }
        conn.execute(
            text("""INSERT INTO analytical_dashboards(id,workspace_id,project_id,title,configuration)
            VALUES(:id,:w,:p,:t,CAST(:c AS jsonb)) ON CONFLICT DO NOTHING"""),
            {
                "id": uuid5(NAMESPACE, EXTENSION + f":dashboard:{i}"),
                "w": wid,
                "p": pid,
                "t": f"{i}. {title} — SINTETIS",
                "c": json.dumps(configuration),
            },
        )
    return base | {
        "extended_datasets": result,
        "forecast_run_id": forecast_id,
        "forecast_run_ids": forecast_ids,
        "dashboard_pages": 5,
        "scenario_status": "hypothetical_only_not_actual_election_prediction",
    }

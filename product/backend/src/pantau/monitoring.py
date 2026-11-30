"""Actual process/queue measurements. Stale heartbeats are unavailable, never healthy zeros."""

import json
import os
import time
from collections import Counter, deque
from datetime import datetime, timezone

import psutil
from fastapi import APIRouter, Depends, Request
from sqlalchemy import Connection, text

from pantau.accounts import admin
from pantau.auth import connection

router = APIRouter(prefix="/v1/admin")
INSTANCE = str(os.getpid())
_last_worker = 0.0


def process_metrics():
    process = psutil.Process()
    return {
        "pid": os.getpid(),
        "rss_bytes": process.memory_info().rss,
        "cpu_seconds": sum(process.cpu_times()[:2]),
        "started_at_epoch": process.create_time(),
        "cpu_percent": None,
        "cpu_percent_status": "unavailable_without_sampling_window",
    }


def worker_heartbeat(engine):
    global _last_worker
    if time.monotonic() - _last_worker < 10:
        return
    with engine.begin() as conn:
        metrics = process_metrics()
        for table, key in [
            ("jobs", "legacy_jobs"),
            ("analytical_runs", "training_jobs"),
            ("operation_jobs", "operations"),
        ]:
            metrics[key] = {
                r["status"]: r["count"]
                for r in conn.execute(text(f"SELECT status,count(*) FROM {table} GROUP BY status")).mappings()
            }
        metrics["schedules_enabled"] = conn.execute(
            text(
                (
                    "SELECT count(*) FROM project_resources WHERE archived_at IS NULL AND "
                    "configuration->>'enabled'='true' AND configuration->>'interval_seconds' IS "
                    "NOT NULL"
                )
            )
        ).scalar_one()
        conn.execute(
            text("""INSERT INTO runtime_heartbeats(service,instance,metrics)
            VALUES('worker',:i,CAST(:m AS jsonb))
            ON CONFLICT(service,instance) DO UPDATE SET metrics=excluded.metrics,observed_at=now()"""),
            {"i": INSTANCE, "m": json.dumps(metrics)},
        )
    _last_worker = time.monotonic()


@router.get("/system")
def system(request: Request, conn: Connection = Depends(connection, scope="function")):
    admin(request)
    now = datetime.now(timezone.utc)
    heartbeats = []
    for row in conn.execute(
        text("SELECT * FROM runtime_heartbeats ORDER BY observed_at DESC LIMIT 30")
    ).mappings():
        age = (now - row["observed_at"]).total_seconds()
        heartbeats.append(
            dict(row)
            | {
                "age_seconds": age,
                "status": "observed_recently" if age < 90 else "unavailable_stale_heartbeat",
            }
        )
    state = getattr(request.app.state, "request_metrics", None)
    return {
        "api": process_metrics(),
        "database": "reachable",
        "database_isolation": "enforced_by_readiness",
        "workers": heartbeats,
        "requests": dict(state["counts"]) if state else {},
        "requests_scope": "this_API_process_since_start",
        "request_latency_last_1000_ms": list(state["latencies"]) if state else [],
        "smtp_configured": bool(
            request.app.state.settings.smtp_host and request.app.state.settings.smtp_from
        ),
    }


@router.get("/ai-usage")
def ai_usage(request: Request, conn: Connection = Depends(connection, scope="function")):
    admin(request)
    rows = [
        dict(r)
        for r in conn.execute(
            text(
                (
                    "SELECT id,event,created_at,details FROM audit_events WHERE event IN "
                    "('ai_assistant_completed','ai_insight','provider_test') ORDER BY created_at "
                    "DESC LIMIT 200"
                )
            )
        ).mappings()
    ]
    return {
        "requests": rows,
        "scope": "latest_200_persisted_success_events",
        "failed_request_rate": None,
        "failed_request_rate_status": "unavailable_provider_failures_not_persisted_as_usage",
        "tokens": sum((r["details"].get("usage") or {}).get("total_tokens", 0) for r in rows),
    }


def request_state():
    return {"counts": Counter(), "latencies": deque(maxlen=1000)}

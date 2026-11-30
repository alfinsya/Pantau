"""Saved dataset-bound dashboard configuration with optimistic concurrency."""

import json
import re
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import Field
from sqlalchemy import Connection, text

from pantau.accounts import audit
from pantau.auth import connection
from pantau.datasets_v2 import analytics, dataset, revision, scope
from pantau.errors import ApiError
from pantau.schemas import Input

router = APIRouter(prefix="/v1/projects/{project_id}")
DISPLAY_KEYS = {
    "type",
    "title",
    "palette",
    "dataset_id",
    "revision_id",
    "x_axis_label",
    "y_axis_label",
    "show_legend",
    "show_tooltip",
}


class Dashboard(Input):
    title: str = Field(min_length=1, max_length=100)
    dataset_id: UUID
    revision_id: UUID
    widgets: list[str] = Field(min_length=1, max_length=24)
    expected_version: int | None = Field(None, ge=1)
    layout: list[dict] = Field(default_factory=list, max_length=24)
    filters: dict = Field(default_factory=dict)
    chart_specs: dict = Field(default_factory=dict, max_length=24)
    forecast_run_ids: list[UUID] = Field(default_factory=list, max_length=10)
    text_content: str = Field("", max_length=5000)


def config(conn, request, project_id, body):
    dataset(conn, request, project_id, body.dataset_id)
    scope(conn, request, project_id, True)
    pinned = revision(conn, body.dataset_id, body.revision_id)
    if len(set(body.widgets)) != len(body.widgets) or any(
        w
        not in {
            "kpi",
            "trend",
            "sentiment",
            "platform",
            "topic",
            "entity",
            "table",
            "forecasts",
            "scenario",
            "insight_history",
            "text",
        }
        and not re.fullmatch(r"chart_[a-z0-9]{8,32}", w)
        for w in body.widgets
    ):
        raise ApiError(422, "INVALID_WIDGET", "Widget tidak didukung atau duplikat.")
    if body.forecast_run_ids and "forecasts" not in body.widgets:
        raise ApiError(422, "INVALID_FORECAST_WIDGET", "Pilih widget forecast sebelum memasang eksperimen.")
    if "forecasts" in body.widgets and not body.forecast_run_ids:
        raise ApiError(
            422, "FORECAST_SELECTION_REQUIRED", "Pilih eksperimen forecast untuk memin hasil dashboard."
        )
    if len(set(body.forecast_run_ids)) != len(body.forecast_run_ids):
        raise ApiError(422, "INVALID_FORECAST_WIDGET", "Eksperimen forecast duplikat.")
    for identifier in body.forecast_run_ids:
        if not conn.execute(
            text("SELECT 1 FROM analytical_runs WHERE id=:id AND project_id=:p AND kind='forecast'"),
            {"id": identifier, "p": project_id},
        ).first():
            raise ApiError(404, "NOT_FOUND", "Eksperimen forecast tidak ditemukan pada proyek ini.")
    if "scenario" in body.widgets and not {"institution_id", "seats", "entity"} <= set(pinned["columns"]):
        raise ApiError(
            422, "SCENARIO_COLUMNS_REQUIRED", "Widget skenario memerlukan institution_id, seats dan entity."
        )
    from pantau.visualization import CHART_TYPES, ChartQuery

    if set(body.chart_specs) != {
        identifier for identifier in body.widgets if identifier.startswith("chart_")
    }:
        raise ApiError(422, "INVALID_CHART_WIDGET", "Setiap widget grafik memerlukan konfigurasi sendiri.")
    if len(json.dumps(body.chart_specs)) > 20000:
        raise ApiError(422, "CHART_CONFIGURATION_LIMIT", "Konfigurasi grafik terlalu besar.")
    for spec in body.chart_specs.values():
        if (
            not isinstance(spec, dict)
            or set(spec)
            - {
                "type",
                "title",
                "dimension",
                "metric",
                "grouping",
                "aggregation",
                "palette",
                "dataset_id",
                "revision_id",
                "x_axis_label",
                "y_axis_label",
                "show_legend",
                "show_tooltip",
                "descending",
            }
            or spec.get("type") not in CHART_TYPES
            or not isinstance(spec.get("title", ""), str)
            or len(spec.get("title", "")) > 100
            or spec.get("palette", "green") not in {"green", "blue", "contrast"}
            or any(
                key in spec and (not isinstance(spec[key], str) or len(spec[key]) > 100)
                for key in ("x_axis_label", "y_axis_label")
            )
            or any(
                key in spec and type(spec[key]) is not bool
                for key in ("show_legend", "show_tooltip", "descending")
            )
        ):
            raise ApiError(422, "INVALID_CHART_WIDGET", "Jenis, judul atau palet grafik tidak didukung.")
        target = pinned
        try:
            if bool(spec.get("dataset_id")) != bool(spec.get("revision_id")):
                raise ValueError
            if spec.get("dataset_id"):
                did, rid = UUID(spec["dataset_id"]), UUID(spec["revision_id"])
                dataset(conn, request, project_id, did)
                target = revision(conn, did, rid)
            else:
                spec.pop("dataset_id", None)
                spec.pop("revision_id", None)
            query = ChartQuery(
                revision_id=target["id"],
                **{key: value for key, value in spec.items() if key not in DISPLAY_KEYS},
            )
        except (ValueError, TypeError, AttributeError):
            raise ApiError(422, "INVALID_CHART_WIDGET", "Dimensi/metric widget tidak valid.") from None
        if any(
            value and value not in target["columns"]
            for value in (query.dimension, query.metric, query.grouping)
        ) or query.aggregation not in {"count", "sum", "mean", "min", "max", "median", "unique"}:
            raise ApiError(
                422, "INVALID_CHART_WIDGET", "Pilih kolom dan agregasi yang ada pada revisi terpin."
            )
    if set(body.filters) - {"sentiment", "platform", "date_from", "date_to"} or any(
        not isinstance(v, str) or len(v) > 100 for v in body.filters.values()
    ):
        raise ApiError(422, "INVALID_FILTER", "Filter dashboard harus platform, sentiment, atau tanggal.")
    from pantau.record_filters import date_bounds

    date_bounds(
        pinned["columns"],
        scope(conn, request, project_id)["timezone"],
        body.filters.get("date_from"),
        body.filters.get("date_to"),
    )
    ids = []
    for item in body.layout:
        if (
            set(item) != {"id", "width", "height"}
            or item["id"] not in body.widgets
            or type(item["width"]) is not int
            or item["width"] not in {1, 2}
            or type(item["height"]) is not int
            or not 280 <= item["height"] <= 800
        ):
            raise ApiError(422, "INVALID_LAYOUT", "Layout widget tidak valid.")
        ids.append(item["id"])
    if len(set(ids)) != len(ids):
        raise ApiError(422, "INVALID_LAYOUT", "Layout widget duplikat.")
    return json.dumps(
        {
            "dataset_id": str(body.dataset_id),
            "revision_id": str(body.revision_id),
            "widgets": body.widgets,
            "layout": body.layout,
            "filters": body.filters,
            "chart_specs": body.chart_specs,
            "forecast_run_ids": [str(identifier) for identifier in body.forecast_run_ids],
            "text_content": body.text_content if "text" in body.widgets else "",
        }
    )


@router.get("/dashboards")
def list_dashboards(
    project_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")
):
    scope(conn, request, project_id)
    return [
        dict(r)
        for r in conn.execute(
            text(
                "SELECT * FROM analytical_dashboards WHERE project_id=:p AND archived_at IS "
                "NULL ORDER BY updated_at DESC LIMIT 100"
            ),
            {"p": project_id},
        ).mappings()
    ]


@router.post("/dashboards", status_code=201)
def create(
    project_id: UUID,
    body: Dashboard,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    value = config(conn, request, project_id, body)
    p = scope(conn, request, project_id, True)
    did = uuid4()
    conn.execute(
        text(
            (
                "INSERT INTO analytical_dashboards(id,workspace_id,project_id,title,configur"
                "ation) VALUES(:id,:w,:p,:t,CAST(:c AS jsonb))"
            )
        ),
        {"id": did, "w": p["workspace_id"], "p": project_id, "t": body.title, "c": value},
    )
    audit(conn, request.state.identity["subject"], "dashboard_created", {"dashboard_id": str(did)})
    return {"id": did, "version": 1}


@router.put("/dashboards/{dashboard_id}")
def update(
    project_id: UUID,
    dashboard_id: UUID,
    body: Dashboard,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    value = config(conn, request, project_id, body)
    row = (
        conn.execute(
            text(
                (
                    "UPDATE analytical_dashboards SET title=:t,configuration=CAST(:c AS jsonb),v"
                    "ersion=version+1,updated_at=now() WHERE id=:id AND project_id=:p AND versio"
                    "n=:v AND archived_at IS NULL RETURNING version"
                )
            ),
            {"id": dashboard_id, "p": project_id, "v": body.expected_version, "t": body.title, "c": value},
        )
        .mappings()
        .first()
    )
    if not row:
        raise ApiError(
            409, "DASHBOARD_CONFLICT", "Dashboard berubah atau tidak tersedia. Muat ulang sebelum menyimpan."
        )
    return {"id": dashboard_id, **dict(row)}


def get_board(conn, request, project_id, dashboard_id, write=False):
    scope(conn, request, project_id, write)
    row = (
        conn.execute(
            text(
                "SELECT * FROM analytical_dashboards WHERE id=:id AND project_id=:p AND archived_at IS NULL"
            ),
            {"id": dashboard_id, "p": project_id},
        )
        .mappings()
        .first()
    )
    if not row:
        raise ApiError(404, "NOT_FOUND", "Dashboard tidak ditemukan.")
    return row


@router.delete("/dashboards/{dashboard_id}")
def remove(
    project_id: UUID,
    dashboard_id: UUID,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    get_board(conn, request, project_id, dashboard_id, True)
    conn.execute(
        text("UPDATE analytical_dashboards SET archived_at=now(),version=version+1 WHERE id=:id"),
        {"id": dashboard_id},
    )
    audit(conn, request.state.identity["subject"], "dashboard_archived", {"dashboard_id": str(dashboard_id)})
    return {"archived": True}


@router.post("/dashboards/{dashboard_id}/duplicate", status_code=201)
def copy(
    project_id: UUID,
    dashboard_id: UUID,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    row = get_board(conn, request, project_id, dashboard_id, True)
    return create(
        project_id, Dashboard(title=(row["title"][:88] + " (salinan)"), **row["configuration"]), request, conn
    )


@router.get("/dashboards/{dashboard_id}/export")
def export(
    project_id: UUID,
    dashboard_id: UUID,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
    format: str = "json",
):
    if format not in {"json", "pdf"}:
        raise ApiError(422, "INVALID_EXPORT", "Format dashboard: JSON atau PDF.")
    row = get_board(conn, request, project_id, dashboard_id)
    c = row["configuration"]
    summary = analytics(
        project_id,
        UUID(c["dataset_id"]),
        request,
        UUID(c["revision_id"]),
        c.get("filters", {}).get("platform"),
        c.get("filters", {}).get("sentiment"),
        conn,
        c.get("filters", {}).get("date_from"),
        c.get("filters", {}).get("date_to"),
    )
    data = {
        "title": row["title"],
        "dashboard_version": row["version"],
        "configuration": c,
        "computed": summary,
        "access": "authenticated_workspace_members_only",
    }
    from pantau.visualization import ChartQuery, chart_data

    data["charts"] = {
        identifier: chart_data(
            project_id,
            UUID(spec.get("dataset_id", c["dataset_id"])),
            ChartQuery(
                revision_id=spec.get("revision_id", c["revision_id"]),
                filters={
                    key: value
                    for key, value in c.get("filters", {}).items()
                    if key in {"platform", "sentiment"} and value
                },
                date_from=c.get("filters", {}).get("date_from"),
                date_to=c.get("filters", {}).get("date_to"),
                **{key: value for key, value in spec.items() if key not in DISPLAY_KEYS},
            ),
            request,
            conn,
        )
        for identifier, spec in c.get("chart_specs", {}).items()
    }
    data["forecasts"] = []
    for identifier in c.get("forecast_run_ids", []):
        run = (
            conn.execute(
                text(
                    "SELECT id,revision_id,kind,status,result,error_code FROM analytical_runs"
                    " WHERE id=:id AND project_id=:p"
                ),
                {"id": UUID(identifier), "p": project_id},
            )
            .mappings()
            .first()
        )
        if not run:
            raise ApiError(404, "NOT_FOUND", "Eksperimen terpin tidak ditemukan.")
        item = dict(run)
        if item.get("result"):
            item["result"] = {key: value for key, value in item["result"].items() if key != "artifact"}
        data["forecasts"].append(item)
    audit(conn, request.state.identity["subject"], "dashboard_exported", {"dashboard_id": str(dashboard_id)})
    if format == "pdf":
        from pantau.dashboard_pdf import render

        return Response(
            render(data),
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="pantau-dashboard.pdf"'},
        )
    return Response(
        json.dumps(data, ensure_ascii=False, default=str),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="pantau-dashboard.json"'},
    )

"""Non-destructive dataset lifecycle, portable exports and reproducible lineage."""

import csv
import io
import json
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import Field
from sqlalchemy import Connection, text

from pantau.accounts import audit
from pantau.auth import connection
from pantau.data_studio import load_rows
from pantau.datasets_v2 import dataset, revision, scope, write_revision
from pantau.errors import ApiError
from pantau.schemas import Input

router = APIRouter(prefix="/v1/projects/{project_id}/datasets/{dataset_id}")


class Name(Input):
    name: str = Field(min_length=1, max_length=100)


def spreadsheet_value(value):
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def export_bytes(rows, columns, fmt):
    if fmt == "json":
        return json.dumps(rows, ensure_ascii=False, allow_nan=False).encode(), "application/json"
    if fmt == "csv":
        out = io.StringIO(newline="")
        writer = csv.DictWriter(out, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows({k: spreadsheet_value(v) for k, v in row.items()} for row in rows)
        return ("\ufeff" + out.getvalue()).encode(), "text/csv; charset=utf-8"
    if fmt == "xlsx":
        from openpyxl import Workbook

        book = Workbook(write_only=True)
        sheet = book.create_sheet("Dataset")
        sheet.append(columns)
        for row in rows:
            sheet.append([spreadsheet_value(row.get(k)) for k in columns])
        out = io.BytesIO()
        book.save(out)
        book.close()
        return out.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    raise ApiError(422, "INVALID_FORMAT", "Pilih csv, json, atau xlsx.")


@router.put("")
def rename(
    project_id: UUID,
    dataset_id: UUID,
    body: Name,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    dataset(conn, request, project_id, dataset_id)
    scope(conn, request, project_id, True)
    if not body.name.strip():
        raise ApiError(422, "NAME_REQUIRED", "Nama wajib diisi.")
    conn.execute(
        text("UPDATE analytical_datasets SET name=:n WHERE id=:d"), {"n": body.name.strip(), "d": dataset_id}
    )
    audit(conn, request.state.identity["subject"], "dataset_renamed", {"dataset_id": str(dataset_id)})
    return {"updated": True}


@router.delete("")
def archive(
    project_id: UUID,
    dataset_id: UUID,
    request: Request,
    confirm_name: str = Query(max_length=100),
    conn: Connection = Depends(connection, scope="function"),
):
    _, d = dataset(conn, request, project_id, dataset_id)
    scope(conn, request, project_id, True)
    if confirm_name != d["name"]:
        raise ApiError(
            422, "CONFIRMATION_REQUIRED", "Ketik nama dataset dengan tepat untuk menghapus dari katalog."
        )
    # Historical revisions, training runs and reports are retained. No destructive cascade.
    conn.execute(text("UPDATE analytical_datasets SET archived_at=now() WHERE id=:d"), {"d": dataset_id})
    audit(conn, request.state.identity["subject"], "dataset_archived", {"dataset_id": str(dataset_id)})
    return {"archived": True, "historical_revisions_retained": True}


@router.post("/duplicate", status_code=201)
def duplicate(
    project_id: UUID,
    dataset_id: UUID,
    body: Name,
    request: Request,
    revision_id: UUID | None = None,
    conn: Connection = Depends(connection, scope="function"),
):
    _, d = dataset(conn, request, project_id, dataset_id)
    scope(conn, request, project_id, True)
    r = revision(conn, dataset_id, revision_id)
    new = dict(d) | {"id": uuid4(), "name": body.name.strip()}
    if not new["name"]:
        raise ApiError(422, "NAME_REQUIRED", "Nama wajib diisi.")
    conn.execute(
        text("""INSERT INTO analytical_datasets(
        id,workspace_id,project_id,name,source_type,is_synthetic,provenance)
        VALUES(:id,:workspace_id,:project_id,:name,:source_type,:is_synthetic,CAST(:prov AS jsonb))"""),
        {
            **new,
            "prov": json.dumps(
                {
                    **d["provenance"],
                    "copied_from_dataset": str(dataset_id),
                    "copied_from_revision": str(r["id"]),
                }
            ),
        },
    )
    written = write_revision(
        conn,
        new,
        load_rows(conn, r["id"]),
        {"operation": "duplicate", "parent_revision": str(r["id"]), "parent_checksum": r["checksum"]},
    )
    audit(conn, request.state.identity["subject"], "dataset_duplicated", {"dataset_id": str(new["id"])})
    return {"dataset_id": new["id"], **written}


@router.get("/download")
def download(
    project_id: UUID,
    dataset_id: UUID,
    request: Request,
    format: str = "csv",
    revision_id: UUID | None = None,
    conn: Connection = Depends(connection, scope="function"),
):
    _, d = dataset(conn, request, project_id, dataset_id)
    r = revision(conn, dataset_id, revision_id)
    payload, media = export_bytes(load_rows(conn, r["id"]), r["columns"], format)
    audit(
        conn,
        request.state.identity["subject"],
        "dataset_exported",
        {"dataset_id": str(dataset_id), "revision_id": str(r["id"]), "format": format},
    )
    return Response(
        payload,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="dataset-{dataset_id}-v{r["version"]}.{format}"',
            "X-Dataset-Synthetic": str(d["is_synthetic"]).lower(),
        },
    )


@router.get("/lineage")
def lineage(
    project_id: UUID,
    dataset_id: UUID,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    _, d = dataset(conn, request, project_id, dataset_id)
    revisions = [
        dict(v)
        for v in conn.execute(
            text(
                (
                    "SELECT id,version,checksum,row_count,transformation,created_at FROM "
                    "analytical_revisions WHERE dataset_id=:d ORDER BY version"
                )
            ),
            {"d": dataset_id},
        ).mappings()
    ]
    return {
        "dataset_id": dataset_id,
        "provenance": d["provenance"],
        "is_synthetic": d["is_synthetic"],
        "revisions": revisions,
    }

"""Bounded name search over authorized workspaces; no private record-content search."""

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import Connection, text

from pantau.auth import connection
from pantau.database import set_context

router = APIRouter(prefix="/v1")


@router.get("/search")
def search(
    request: Request,
    q: str = Query(min_length=2, max_length=100),
    conn: Connection = Depends(connection, scope="function"),
):
    subject = request.state.identity["subject"]
    spaces = (
        conn.execute(
            text(
                "SELECT w.id,w.name,m.role FROM workspaces w JOIN memberships m ON "
                "m.workspace_id=w.id WHERE m.subject=:s ORDER BY w.name,w.id LIMIT 21"
            ),
            {"s": subject},
        )
        .mappings()
        .all()
    )
    items = []
    for workspace in spaces[:20]:
        set_context(conn, subject, workspace["id"], workspace["role"])
        if q.casefold() in workspace["name"].casefold():
            items.append(
                {
                    "kind": "workspace",
                    "id": str(workspace["id"]),
                    "name": workspace["name"],
                    "workspace_id": str(workspace["id"]),
                    "project_id": None,
                }
            )
        for table, kind, field in [
            ("projects", "project", "name"),
            ("analytical_datasets", "dataset", "name"),
            ("analytical_dashboards", "dashboard", "title"),
        ]:
            project = "id" if kind == "project" else "project_id"
            rows = conn.execute(
                text(
                    f"SELECT id,{field} AS name,{project} AS project_id FROM {table} "
                    f"WHERE workspace_id=:w AND archived_at IS NULL AND strpos(lower({field}),lower(:q))>0 "
                    + (
                        ""
                        if kind == "project"
                        else "AND EXISTS(SELECT 1 FROM projects p WHERE p.id=project_id AND "
                        "p.archived_at IS NULL) "
                    )
                    + f"ORDER BY {field},id LIMIT 10"
                ),
                {"w": workspace["id"], "q": q},
            ).mappings()
            items += [
                {
                    "kind": kind,
                    "id": str(row["id"]),
                    "name": row["name"],
                    "workspace_id": str(workspace["id"]),
                    "project_id": str(row["project_id"]),
                }
                for row in rows
            ]
        if len(items) >= 30:
            break
    return {
        "items": items[:30],
        "truncated": len(spaces) > 20 or len(items) >= 30,
        "scope": "authorized_names_only",
        "workspace_scan_limit": 20,
    }

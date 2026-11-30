import json
import unicodedata
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from pantau.auth import connection, require_owner, require_writer, workspace_access
from pantau.errors import ApiError
from pantau.matching import NORMALIZER_VERSION, TOKENIZER_VERSION, canonical_term, tokens
from pantau.project_schemas import (
    BrandFields,
    BrandOut,
    BrandUpdate,
    ProjectCreate,
    ProjectOut,
    ProjectUpdate,
    RuleOut,
    timezones,
)

router = APIRouter(prefix="/v1")


def find_project(conn: Connection, project_id: UUID):
    row = (
        conn.execute(text("SELECT * FROM projects WHERE id=:id AND archived_at IS NULL"), {"id": project_id})
        .mappings()
        .first()
    )
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Proyek tidak ditemukan.")
    return dict(row)


def find_brand(conn: Connection, project_id: UUID, brand_id: UUID):
    row = (
        conn.execute(
            text("SELECT * FROM brands WHERE id=:id AND project_id=:project"),
            {"id": brand_id, "project": project_id},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Brand tidak ditemukan.")
    result = dict(row)
    result["current_rule"] = (
        conn.execute(
            text("""
        SELECT * FROM brand_rule_versions WHERE brand_id=:id AND project_id=:project AND version=:version
    """),
            {"id": brand_id, "project": project_id, "version": row["current_rule_version"]},
        )
        .mappings()
        .one()
    )
    return result


def write_rule(conn: Connection, request: Request, brand: dict, body: BrandFields, version: int):
    terms = [canonical_term(body.name)] + [canonical_term(alias) for alias in body.aliases]
    conn.execute(
        text("""
        INSERT INTO brand_rule_versions (
            workspace_id,project_id,brand_id,version,brand_name,aliases,match_mode,
            normalized_terms,tokenized_terms,normalizer_version,tokenizer_version,unicode_version,created_by
        ) VALUES (:workspace,:project,:brand,:version,:name,CAST(:aliases AS jsonb),:mode,
                  CAST(:terms AS jsonb),CAST(:tokens AS jsonb),:normalizer,:tokenizer,:unicode,:subject)
    """),
        {
            "workspace": brand["workspace_id"],
            "project": brand["project_id"],
            "brand": brand["id"],
            "version": version,
            "name": body.name,
            "aliases": json.dumps(body.aliases),
            "mode": body.match_mode,
            "terms": json.dumps(terms),
            "tokens": json.dumps([tokens(term) for term in terms]),
            "normalizer": NORMALIZER_VERSION,
            "tokenizer": TOKENIZER_VERSION,
            "unicode": unicodedata.unidata_version,
            "subject": request.state.identity["subject"],
        },
    )


def brand_conflict(exc: IntegrityError):
    if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) == "uq_brand_name":
        raise ApiError(
            409, "BRAND_NAME_EXISTS", "Nama brand tersebut sudah digunakan dalam proyek ini."
        ) from None
    raise exc


@router.get("/timezones", response_model=list[str], summary="Daftar timezone IANA yang tersedia")
def list_timezones(conn: Connection = Depends(connection, scope="function")):
    return timezones()


@router.get("/projects", response_model=list[ProjectOut], summary="Daftar proyek dalam ruang kerja")
def list_projects(
    workspace_id: UUID,
    request: Request,
    search: str = Query("", max_length=100),
    archived: bool = False,
    page: int = Query(1, ge=1, le=10000),
    limit: int = Query(200, ge=1, le=500),
    conn: Connection = Depends(connection, scope="function"),
):
    workspace_access(request, conn, workspace_id)
    return (
        conn.execute(
            text(
                (
                    "SELECT * FROM projects WHERE workspace_id=:workspace AND (archived_at IS NOT"
                    " NULL)=:a AND (:q='' OR strpos(lower(name),lower(:q))>0) ORDER BY "
                    "created_at,id LIMIT :l OFFSET :o"
                )
            ),
            {"workspace": workspace_id, "a": archived, "q": search, "l": limit, "o": (page - 1) * limit},
        )
        .mappings()
        .all()
    )


@router.post("/projects", response_model=ProjectOut, status_code=201, summary="Buat proyek")
def create_project(
    body: ProjectCreate, request: Request, conn: Connection = Depends(connection, scope="function")
):
    require_writer(workspace_access(request, conn, body.workspace_id))
    project_id = uuid4()
    conn.execute(
        text("""
        INSERT INTO projects(id,workspace_id,name,timezone,settings)
        VALUES(:id,:workspace,:name,:timezone,CAST(:settings AS jsonb))
    """),
        {
            "id": project_id,
            "workspace": body.workspace_id,
            "name": body.name,
            "timezone": body.timezone,
            "settings": body.settings.model_dump_json(),
        },
    )
    # The ACL's STABLE function sees the command snapshot. Read in a subsequent
    # command so the newly inserted project is visible to its access policy.
    project = find_project(conn, project_id)
    bind_sources(conn, request, project, body.settings.model_dump(mode="json"))
    from pantau.accounts import audit

    audit(
        conn,
        request.state.identity["subject"],
        "project_created",
        {"project_id": str(project["id"]), "workspace_id": str(body.workspace_id)},
    )
    return project


@router.get("/projects/{project_id}", response_model=ProjectOut, summary="Detail proyek")
def get_project(project_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")):
    project = find_project(conn, project_id)
    workspace_access(request, conn, project["workspace_id"])
    return project


@router.put("/projects/{project_id}", response_model=ProjectOut, summary="Simpan pengaturan proyek")
def update_project(
    project_id: UUID,
    body: ProjectUpdate,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    project = find_project(conn, project_id)
    require_writer(workspace_access(request, conn, project["workspace_id"]))
    project = find_project(conn, project_id)
    if project["version"] != body.expected_version:
        raise ApiError(409, "VERSION_CONFLICT", "Proyek telah diubah. Muat ulang sebelum menyimpan kembali.")
    settings = body.settings.model_dump(mode="json") if body.settings else project["settings"]
    if (project["name"], project["timezone"], project["settings"]) == (body.name, body.timezone, settings):
        return project
    updated = (
        conn.execute(
            text("""
        UPDATE projects SET name=:name,timezone=:timezone,settings=CAST(:settings AS jsonb),
        version=version+1,updated_at=now()
        WHERE id=:id RETURNING *
    """),
            {
                "id": project_id,
                "name": body.name,
                "timezone": body.timezone,
                "settings": json.dumps(settings),
            },
        )
        .mappings()
        .one()
    )
    if body.settings:
        bind_sources(conn, request, updated, settings)
    from pantau.accounts import audit

    audit(
        conn,
        request.state.identity["subject"],
        "project_updated",
        {"project_id": str(project_id), "version": updated["version"]},
    )
    return updated


def bind_sources(conn, request, project, settings):
    from pantau.resources import create_resource

    existing = list(
        conn.execute(
            text(
                (
                    "SELECT * FROM project_resources WHERE project_id=:p AND kind='source' AND "
                    "configuration->>'managed_by'='project_settings' AND archived_at IS NULL"
                )
            ),
            {"p": project["id"]},
        ).mappings()
    )
    selected = settings.get("selected_sources", [])
    current = {r["configuration"]["connector_id"] for r in existing}
    for cid in selected:
        if cid in current:
            continue
        source = (
            conn.execute(text("SELECT id,name FROM global_connectors WHERE id=:id AND enabled"), {"id": cid})
            .mappings()
            .first()
        )
        if not source:
            raise ApiError(422, "CONNECTOR_UNAVAILABLE", "Connector yang dipilih belum diaktifkan Admin.")
        create_resource(
            conn,
            request,
            project["id"],
            "source",
            source["name"],
            {
                "connector_id": str(source["id"]),
                "enabled": True,
                "interval_seconds": None,
                "keywords": settings.get("keywords", []),
                "managed_by": "project_settings",
            },
        )
    for row in existing:
        if row["configuration"]["connector_id"] not in selected:
            conn.execute(
                text("UPDATE project_resources SET archived_at=now(),version=version+1 WHERE id=:id"),
                {"id": row["id"]},
            )


@router.delete("/projects/{project_id}")
def archive_project(
    project_id: UUID,
    request: Request,
    confirm_name: str = Query(max_length=100),
    conn: Connection = Depends(connection, scope="function"),
):
    project = find_project(conn, project_id)
    require_owner(workspace_access(request, conn, project["workspace_id"]), lock=True)
    if confirm_name != project["name"]:
        raise ApiError(
            422,
            "CONFIRMATION_REQUIRED",
            "Ketik nama proyek untuk mengarsipkan tanpa menghapus data historis.",
        )
    conn.execute(
        text("UPDATE projects SET archived_at=now(),version=version+1 WHERE id=:id"), {"id": project_id}
    )
    return {"archived": True, "historical_data_retained": True}


@router.post("/projects/{project_id}/restore")
def restore_project(
    project_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")
):
    project = conn.execute(text("SELECT * FROM projects WHERE id=:id"), {"id": project_id}).mappings().first()
    if not project:
        raise ApiError(404, "NOT_FOUND", "Proyek tidak ditemukan.")
    require_owner(workspace_access(request, conn, project["workspace_id"]), lock=True)
    conn.execute(
        text("UPDATE projects SET archived_at=NULL,version=version+1 WHERE id=:id"), {"id": project_id}
    )
    return {"restored": True}


@router.get("/projects/{project_id}/brands", response_model=list[BrandOut], summary="Daftar brand proyek")
def list_brands(project_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")):
    project = find_project(conn, project_id)
    workspace_access(request, conn, project["workspace_id"])
    ids = (
        conn.execute(
            text("SELECT id FROM brands WHERE project_id=:project ORDER BY created_at,id"),
            {"project": project_id},
        )
        .scalars()
        .all()
    )
    return [find_brand(conn, project_id, brand_id) for brand_id in ids]


@router.post(
    "/projects/{project_id}/brands", response_model=BrandOut, status_code=201, summary="Tambah brand"
)
def create_brand(
    project_id: UUID,
    body: BrandFields,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    project = find_project(conn, project_id)
    require_writer(workspace_access(request, conn, project["workspace_id"]))
    brand = {"id": uuid4(), "workspace_id": project["workspace_id"], "project_id": project_id}
    try:
        with conn.begin_nested():
            conn.execute(
                text("""
                INSERT INTO brands(id,workspace_id,project_id,name,name_key)
                VALUES(:id,:workspace_id,:project_id,:name,:key)
            """),
                {**brand, "name": body.name, "key": canonical_term(body.name)},
            )
            write_rule(conn, request, brand, body, 1)
    except IntegrityError as exc:
        brand_conflict(exc)
    return find_brand(conn, project_id, brand["id"])


@router.get("/projects/{project_id}/brands/{brand_id}", response_model=BrandOut, summary="Detail brand")
def get_brand(
    project_id: UUID,
    brand_id: UUID,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    project = find_project(conn, project_id)
    workspace_access(request, conn, project["workspace_id"])
    return find_brand(conn, project_id, brand_id)


@router.put(
    "/projects/{project_id}/brands/{brand_id}",
    response_model=BrandOut,
    summary="Simpan brand dan versi aturan baru",
)
def update_brand(
    project_id: UUID,
    brand_id: UUID,
    body: BrandUpdate,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    project = find_project(conn, project_id)
    require_writer(workspace_access(request, conn, project["workspace_id"]))
    brand = find_brand(conn, project_id, brand_id)
    if brand["current_rule_version"] != body.expected_version:
        raise ApiError(
            409, "VERSION_CONFLICT", "Aturan brand telah diubah. Muat ulang sebelum menyimpan kembali."
        )
    previous = brand["current_rule"]
    if (previous["brand_name"], previous["aliases"], previous["match_mode"]) == (
        body.name,
        body.aliases,
        body.match_mode,
    ):
        return brand
    try:
        with conn.begin_nested():
            write_rule(conn, request, brand, body, body.expected_version + 1)
            conn.execute(
                text("""
                UPDATE brands SET name=:name,name_key=:key,current_rule_version=:version,updated_at=now()
                WHERE id=:id AND project_id=:project
            """),
                {
                    "name": body.name,
                    "key": canonical_term(body.name),
                    "version": body.expected_version + 1,
                    "id": brand_id,
                    "project": project_id,
                },
            )
    except IntegrityError as exc:
        brand_conflict(exc)
    return find_brand(conn, project_id, brand_id)


@router.get(
    "/projects/{project_id}/brands/{brand_id}/rule-versions",
    response_model=list[RuleOut],
    summary="Histori versi aturan brand",
)
def rule_history(
    project_id: UUID,
    brand_id: UUID,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    project = find_project(conn, project_id)
    workspace_access(request, conn, project["workspace_id"])
    find_brand(conn, project_id, brand_id)
    return (
        conn.execute(
            text("""
        SELECT * FROM brand_rule_versions WHERE project_id=:project AND brand_id=:brand ORDER BY version DESC
    """),
            {"project": project_id, "brand": brand_id},
        )
        .mappings()
        .all()
    )

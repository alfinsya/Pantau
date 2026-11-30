"""Configured external sources. Credentials never leave the backend after storage."""

import base64
import hashlib
import ipaddress
import json
import re
import socket
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from uuid import UUID, uuid4

from cryptography.fernet import Fernet, InvalidToken
from defusedxml import ElementTree
from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import Connection, text

from pantau.accounts import admin, audit
from pantau.auth import connection
from pantau.connector_templates import TemplateParameters
from pantau.connector_templates import build as build_template
from pantau.datasets_v2 import scope
from pantau.errors import ApiError
from pantau.outbound import public_target, request_public
from pantau.resources import create_resource, queue_job, resource, save_resource
from pantau.schemas import Input

router = APIRouter(prefix="/v1")
KINDS = {
    "rest",
    "rss",
    "youtube",
    "x",
    "instagram",
    "facebook",
    "tiktok",
    "threads",
    "website",
    "google_news",
    "hacker_news",
    "postgresql",
    "mysql",
    "mongodb",
    "bigquery",
}
DATABASES = {"postgresql", "mysql", "mongodb", "bigquery"}
SECRET_NAMES = {
    "authorization",
    "api_key",
    "apikey",
    "key",
    "access_token",
    "token",
    "password",
    "secret",
    "x-api-key",
}


def credential_cipher(settings):
    secret = settings.credential_secret or settings.session_secret
    return Fernet(
        base64.urlsafe_b64encode(
            hashlib.sha256(("pantau-connector-v1:" + secret.get_secret_value()).encode()).digest()
        )
    )


def path_value(value, path):
    if not path:
        return value
    for key in path.split("."):
        if isinstance(value, list) and key.isdigit():
            value = value[int(key)] if int(key) < len(value) else None
        elif isinstance(value, dict):
            value = value.get(key)
        else:
            return None
    return value


def scrub_response(value, credentials, depth=0):
    if depth > 15:
        raise ApiError(422, "SOURCE_NESTING_LIMIT", "Struktur sumber terlalu dalam.")

    def values(item):
        if isinstance(item, dict):
            return [v for child in item.values() for v in values(child)]
        if isinstance(item, list):
            return [v for child in item for v in values(child)]
        return [item] if isinstance(item, str) and item else []

    secrets = values({k: v for k, v in credentials.items() if k != "username"})

    def clean(item, level):
        if level > 15:
            raise ApiError(422, "SOURCE_NESTING_LIMIT", "Struktur sumber terlalu dalam.")
        if isinstance(item, dict):
            return {
                k: clean(v, level + 1)
                for k, v in item.items()
                if not any(secret in str(k) for secret in secrets)
                and re.sub(r"[^a-z]", "", str(k).lower())
                not in {
                    "password",
                    "token",
                    "apikey",
                    "accesstoken",
                    "authorization",
                    "secret",
                    "credentials",
                    "refreshtoken",
                    "privatekey",
                }
            }
        if isinstance(item, list):
            return [clean(v, level + 1) for v in item]
        if isinstance(item, str):
            for secret in secrets:
                item = item.replace(secret, "[REDACTED]")
        return item

    return clean(value, depth)


class Connector(Input):
    name: str = Field(min_length=1, max_length=100)
    kind: str
    configuration: dict
    credentials: dict = Field(default_factory=dict, repr=False)
    enabled: bool = False


def validate_configuration(body, settings):
    c = body.configuration
    if body.kind == "google_news":
        raise ApiError(403, "SOURCE_POLICY_BLOCKED", "Google News RSS dinonaktifkan sesuai kebijakan sumber.")
    if body.kind == "hacker_news" and (
        c.get("url") != "https://hn.algolia.com/api/v1/search_by_date"
        or c.get("method", "GET") != "GET"
        or c.get("authentication", "none") != "none"
        or body.credentials
        or not isinstance(c.get("keyword"), str)
        or not c["keyword"].strip()
        or len(c["keyword"]) > 100
        or any(ord(character) < 32 for character in c["keyword"])
    ):
        raise ApiError(422, "INVALID_CONNECTOR", "Hacker News memerlukan keyword dan endpoint publik resmi.")
    if set(body.credentials) - {"token", "api_key", "username", "password", "headers", "service_account"}:
        raise ApiError(422, "INVALID_CREDENTIAL_FIELDS", "Field credential tidak didukung.")
    headers = body.credentials.get("headers", {})
    if (
        not isinstance(headers, dict)
        or len(headers) > 20
        or any(
            not isinstance(k, str)
            or not re.fullmatch(r"[A-Za-z0-9-]{1,80}", k)
            or not isinstance(v, str)
            or len(v) > 1000
            or "\r" in v
            or "\n" in v
            for k, v in headers.items()
        )
    ):
        raise ApiError(422, "INVALID_SOURCE_HEADERS", "Header credential tidak valid.")
    if not re.fullmatch(r"[A-Za-z0-9-]{1,80}", c.get("api_key_header", "X-API-Key")):
        raise ApiError(422, "INVALID_SOURCE_HEADERS", "Nama header API key tidak valid.")
    if body.kind not in KINDS or len(json.dumps(c)) > 20000 or len(json.dumps(body.credentials)) > 20000:
        raise ApiError(422, "INVALID_CONNECTOR", "Jenis atau ukuran konfigurasi connector tidak valid.")
    if body.kind in DATABASES:
        for key in ("database", "table"):
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,199}", c.get(key, "")):
                raise ApiError(
                    422,
                    "INVALID_SOURCE_TABLE",
                    "Isi database dan table/collection menggunakan identifier yang valid.",
                )
        if body.kind != "bigquery":
            host = c.get("host", "")
            allowed = {h.strip() for h in settings.pantau_source_allowed_hosts.split(",")}
            if host not in allowed or not isinstance(c.get("port"), int) or not 1 <= c["port"] <= 65535:
                raise ApiError(
                    422, "SOURCE_HOST_DENIED", "Host database dan port harus diizinkan operator server."
                )
    else:
        public_target(c.get("url", ""), settings.pantau_source_allowed_hosts, False)
        if c.get("method", "GET") not in {"GET", "POST"}:
            raise ApiError(
                422,
                "INVALID_SOURCE_METHOD",
                "Connector hanya mendukung GET/POST baca yang diotorisasi pemilik sumber.",
            )
        if c.get("authentication", "none") not in {"none", "bearer", "api_key", "basic", "oauth2"}:
            raise ApiError(422, "INVALID_AUTH", "Authentication harus none/bearer/api_key/basic/oauth2.")
        if any(str(k).lower() in SECRET_NAMES for k in c.get("parameters", {})) or c.get("headers"):
            raise ApiError(
                422,
                "CREDENTIAL_IN_CONFIG",
                "Simpan header dan credential dalam bagian Credentials terenkripsi; jangan "
                "dalam URL/parameter.",
            )
    if not isinstance(c.get("timeout", 20), (int, float)) or not 1 <= c.get("timeout", 20) <= 30:
        raise ApiError(422, "INVALID_TIMEOUT", "Timeout 1–30 detik.")
    mapping = c.get("mapping", {})
    if (
        not isinstance(mapping, dict)
        or len(mapping) > 90
        or any(not isinstance(v, str) or len(v) > 200 for v in mapping.values())
    ):
        raise ApiError(
            422, "INVALID_MAPPING", "Mapping harus berupa nama kolom dan path respons, maksimal 90 kolom."
        )
    static = c.get("static_values", {})
    if (
        not isinstance(static, dict)
        or set(static) - {"platform", "language", "source_label"}
        or any(not isinstance(v, str) or len(v) > 100 for v in static.values())
    ):
        raise ApiError(
            422, "INVALID_SOURCE_DEFAULTS", "Static values hanya platform, language dan source_label."
        )
    fields = c.get("cursor_fields", {})
    if (
        not isinstance(fields, dict)
        or len(fields) > 5
        or any(
            not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,49}", k) or not isinstance(v, str) or len(v) > 100
            for k, v in fields.items()
        )
    ):
        raise ApiError(
            422, "INVALID_PAGINATION", "Cursor fields harus berupa nama parameter dan path respons."
        )
    if c.get("cursor_location", "parameters") not in {"parameters", "body"} or (
        c.get("cursor_location") == "body"
        and (c.get("method") != "POST" or not isinstance(c.get("body"), dict))
    ):
        raise ApiError(422, "INVALID_PAGINATION", "Cursor body memerlukan metode POST dengan JSON object.")
    formats = c.get("timestamp_formats", {})
    if (
        not isinstance(formats, dict)
        or set(formats) - {"published_at"}
        or any(v not in {"unix_seconds", "unix_milliseconds"} for v in formats.values())
    ):
        raise ApiError(
            422,
            "INVALID_SOURCE_TIMESTAMP",
            "Format timestamp yang didukung: Unix seconds/milliseconds untuk published_at.",
        )
    if body.kind == "website" and (
        c.get("authentication", "none") != "none" or body.credentials or c.get("method", "GET") != "GET"
    ):
        raise ApiError(422, "PUBLIC_WEBSITE_ONLY", "Website collector hanya GET publik tanpa credential.")


@router.post("/admin/connector-templates/{kind}")
def template(
    kind: str,
    body: TemplateParameters,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    admin(request)
    return build_template(kind, body)


def connector_row(conn, cid, enabled=False):
    row = conn.execute(text("SELECT * FROM global_connectors WHERE id=:id"), {"id": cid}).mappings().first()
    if not row or (enabled and not row["enabled"]):
        raise ApiError(404, "CONNECTOR_UNAVAILABLE", "Connector tidak ditemukan atau dinonaktifkan Admin.")
    return dict(row)


@router.get("/admin/connectors")
def admin_list(request: Request, conn: Connection = Depends(connection, scope="function")):
    admin(request)
    return [
        dict(r)
        for r in conn.execute(
            text(
                "SELECT id,name,kind,configuration,enabled,created_at,updated_at FROM "
                "global_connectors ORDER BY created_at DESC"
            )
        ).mappings()
    ]


@router.get("/connectors")
def catalog(conn: Connection = Depends(connection, scope="function")):
    return [
        dict(r)
        for r in conn.execute(
            text("SELECT id,name,kind FROM global_connectors WHERE enabled ORDER BY name")
        ).mappings()
    ]


@router.post("/admin/connectors", status_code=201)
def add(body: Connector, request: Request, conn: Connection = Depends(connection, scope="function")):
    admin(request)
    validate_configuration(body, request.app.state.settings)
    cid = uuid4()
    conn.execute(
        text(
            "INSERT INTO "
            "global_connectors(id,name,kind,configuration,encrypted_credentials,enabled) "
            "VALUES(:id,:n,:k,CAST(:c AS jsonb),:s,:e)"
        ),
        {
            "id": cid,
            "n": body.name,
            "k": body.kind,
            "c": json.dumps(body.configuration),
            "s": credential_cipher(request.app.state.settings)
            .encrypt(json.dumps(body.credentials).encode())
            .decode(),
            "e": body.enabled,
        },
    )
    audit(
        conn,
        request.state.identity["subject"],
        "connector_created",
        {"connector_id": str(cid), "kind": body.kind},
    )
    return {"id": cid, "status": "configured_untested"}


@router.put("/admin/connectors/{connector_id}")
def edit(
    connector_id: UUID,
    body: Connector,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    admin(request)
    old = connector_row(conn, connector_id)
    validate_configuration(body, request.app.state.settings)
    credentials = (
        credential_cipher(request.app.state.settings).encrypt(json.dumps(body.credentials).encode()).decode()
        if body.credentials
        else old["encrypted_credentials"]
    )
    conn.execute(
        text(
            "UPDATE global_connectors SET name=:n,kind=:k,configuration=CAST(:c AS "
            "jsonb),encrypted_credentials=:s,enabled=:e,updated_at=now() WHERE id=:id"
        ),
        {
            "id": connector_id,
            "n": body.name,
            "k": body.kind,
            "c": json.dumps(body.configuration),
            "s": credentials,
            "e": body.enabled,
        },
    )
    audit(conn, request.state.identity["subject"], "connector_updated", {"connector_id": str(connector_id)})
    return {"updated": True, "status": "configured_untested"}


@router.delete("/admin/connectors/{connector_id}")
def disable(connector_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")):
    admin(request)
    connector_row(conn, connector_id)
    conn.execute(
        text("UPDATE global_connectors SET enabled=false,updated_at=now() WHERE id=:id"), {"id": connector_id}
    )
    audit(conn, request.state.identity["subject"], "connector_disabled", {"connector_id": str(connector_id)})
    return {"disabled": True, "reason": "Historical source references retained"}


def credentials_for(row, settings):
    try:
        return json.loads(credential_cipher(settings).decrypt(row["encrypted_credentials"].encode()))
    except (InvalidToken, ValueError):
        raise ApiError(
            503, "SOURCE_CREDENTIAL_UNAVAILABLE", "Credential perlu dikonfigurasi ulang oleh Admin."
        ) from None


def bounded_database_rows(iterator):
    rows, size = [], 0
    for value in iterator:
        row = dict(value)
        if len(row) > 100 or len(rows) >= 50000:
            raise ApiError(
                422, "SOURCE_DATASET_LIMIT", "Sumber database melampaui 50.000 record atau 100 kolom."
            )
        size += len(json.dumps(row, default=str).encode())
        if size > 10_000_000:
            raise ApiError(
                413,
                "SOURCE_DATASET_BYTES",
                "Hasil database dibatasi 10 MB; pilih tabel atau view sumber yang lebih kecil.",
            )
        rows.append(row)
    return rows


def database_rows(kind, config, secret, settings):
    table = config["table"]
    database = config["database"]
    if kind == "bigquery":
        from google.cloud import bigquery
        from google.oauth2 import service_account

        info = secret["service_account"]
        if (
            info.get("token_uri") != "https://oauth2.googleapis.com/token"
            or info.get("universe_domain", "googleapis.com") != "googleapis.com"
        ):
            raise ApiError(
                422,
                "SERVICE_ACCOUNT_ENDPOINT_DENIED",
                "Service account wajib menggunakan endpoint OAuth Google resmi.",
            )
        credentials = service_account.Credentials.from_service_account_info(
            info, scopes=["https://www.googleapis.com/auth/bigquery.readonly"]
        )
        client = bigquery.Client(credentials=credentials, project=database)
        try:
            return bounded_database_rows(client.list_rows(table, max_results=50001, timeout=20))
        finally:
            client.close()
    host, port = config["host"], config["port"]
    allowed = {h.strip() for h in settings.pantau_source_allowed_hosts.split(",")}
    if host not in allowed:
        raise ApiError(422, "SOURCE_HOST_DENIED", "Host sumber tidak diizinkan server.")
    ips = sorted({a[4][0] for a in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)})
    if not ips or any(not ipaddress.ip_address(a).is_global for a in ips):
        raise ApiError(
            422, "SOURCE_DNS_DENIED", "Database connector hanya untuk alamat publik yang diizinkan."
        )
    if kind == "postgresql":
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(
            host=host,
            hostaddr=ips[0],
            port=port,
            dbname=database,
            user=secret.get("username"),
            password=secret.get("password"),
            connect_timeout=5,
            sslmode="verify-full",
            sslrootcert="system",
            row_factory=dict_row,
        ) as db:
            with db.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute("SET LOCAL statement_timeout='20s'")
            from psycopg import sql

            with db.cursor(name="pantau_readonly_source") as cur:
                cur.execute(sql.SQL("SELECT * FROM {} LIMIT 50001").format(sql.Identifier(*table.split("."))))
                return bounded_database_rows(iter(cur))
    if kind == "mysql":
        import pymysql

        db = pymysql.connect(
            host=host,
            port=port,
            database=database,
            user=secret.get("username"),
            password=secret.get("password"),
            connect_timeout=5,
            read_timeout=20,
            write_timeout=5,
            ssl_verify_cert=True,
            ssl_verify_identity=True,
            cursorclass=pymysql.cursors.SSDictCursor,
        )
        try:
            if not getattr(db, "_secure", False):
                raise ApiError(
                    502, "SOURCE_TLS_REQUIRED", "Database MySQL harus mendukung TLS terverifikasi."
                )
            with db.cursor() as cur:
                cur.execute("START TRANSACTION READ ONLY")
                cur.execute(
                    "SELECT * FROM " + ".".join("`" + x + "`" for x in table.split(".")) + " LIMIT 50001"
                )
                return bounded_database_rows(iter(cur))
        finally:
            db.rollback()
            db.close()
    from pymongo import MongoClient

    db = MongoClient(
        host=host,
        port=port,
        username=secret.get("username"),
        password=secret.get("password"),
        tls=True,
        serverSelectionTimeoutMS=5000,
        connectTimeoutMS=5000,
        socketTimeoutMS=20000,
    )
    try:
        return bounded_database_rows(
            {**{k: v for k, v in row.items() if k != "_id"}, "_id": str(row["_id"])}
            for row in db[database][table].find({}, max_time_ms=20000).limit(50001)
        )
    finally:
        db.close()


def fetch_source(row, settings, cursor=None):
    c = row["configuration"]
    # Enforce the same policy for already-saved connectors, including generic RSS aliases.
    from urllib.parse import urlsplit

    host = urlsplit(c.get("url", "")).hostname
    if row["kind"] == "google_news" or (
        host == "news.google.com" and urlsplit(c["url"]).path.startswith("/rss")
    ):
        raise ApiError(403, "SOURCE_POLICY_BLOCKED", "Google News RSS dinonaktifkan sesuai kebijakan sumber.")
    secret = credentials_for(row, settings)
    if row["kind"] == "hacker_news":
        import httpx

        from pantau.news_collectors import CollectorError, search_news

        if c.get("url") != "https://hn.algolia.com/api/v1/search_by_date" or secret:
            raise ApiError(422, "INVALID_CONNECTOR", "Konfigurasi Hacker News tidak valid.")

        def transport(request):
            payload, status = request_public(
                "GET",
                c["url"],
                settings.pantau_source_allowed_hosts,
                params=dict(request.url.params),
                timeout=c.get("timeout", 20),
            )
            return httpx.Response(status, content=payload)

        try:
            with httpx.Client(transport=httpx.MockTransport(transport)) as client:
                found = search_news("hacker_news", c["keyword"], client=client, limit=25)
        except CollectorError as error:
            raise ApiError(502, error.code, "Pencarian sumber publik gagal.", True) from None
        return [
            {
                "external_id": candidate.url.rsplit("=", 1)[-1],
                "platform": "Hacker News",
                "text": candidate.title,
                "published_at": candidate.published_at,
                "original_url": candidate.url,
                "matched_keywords": candidate.matched_keywords,
                "sentiment": "unknown",
                "sentiment_basis": "not_analyzed",
            }
            for candidate in found
            if candidate.relevance == "confirmed"
        ], None
    if row["kind"] == "website":
        from pantau.website_collector import collect_page

        return collect_page(c, settings, request_public), None
    if row["kind"] in DATABASES:
        try:
            rows = database_rows(row["kind"], c, secret, settings)
            return scrub_response(
                json.loads(
                    json.dumps(rows, default=lambda v: v.isoformat() if isinstance(v, datetime) else str(v))
                ),
                secret,
            ), None
        except ApiError:
            raise
        except Exception:
            raise ApiError(
                502,
                "DATABASE_SOURCE_FAILED",
                "Pembacaan gagal: periksa izin baca, TLS, skema, dan credential sumber.",
                True,
            ) from None
    auth = c.get("authentication", "none")
    headers = dict(secret.get("headers", {}))
    if auth in {"bearer", "oauth2"}:
        if not secret.get("token"):
            raise ApiError(409, "SOURCE_NOT_CONFIGURED", "Bearer/OAuth access token belum tersedia.")
        headers["Authorization"] = "Bearer " + secret["token"]
    elif auth == "api_key":
        if not secret.get("api_key"):
            raise ApiError(409, "SOURCE_NOT_CONFIGURED", "API key belum tersedia.")
        headers[c.get("api_key_header", "X-API-Key")] = secret["api_key"]
    elif auth == "basic":
        if not secret.get("username") or not secret.get("password"):
            raise ApiError(409, "SOURCE_NOT_CONFIGURED", "Basic credential belum tersedia.")
        headers["Authorization"] = (
            "Basic " + base64.b64encode((secret["username"] + ":" + secret["password"]).encode()).decode()
        )
    params = dict(c.get("parameters", {}))
    request_body = dict(c.get("body", {})) if isinstance(c.get("body"), dict) else c.get("body")
    destination = request_body if c.get("cursor_location") == "body" else params
    if isinstance(cursor, dict):
        for name in c.get("cursor_fields", {}):
            if name in cursor:
                destination[name] = cursor[name]
    if cursor is not None and c.get("cursor_parameter"):
        destination[c["cursor_parameter"]] = str(cursor)
    payload, _ = request_public(
        c.get("method", "GET"),
        c["url"],
        settings.pantau_source_allowed_hosts,
        headers=headers,
        params=params,
        body=request_body,
        timeout=c.get("timeout", 20),
    )
    if row["kind"] in {"rss", "google_news"}:
        try:
            root = ElementTree.fromstring(payload)
            items = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
            rows = []
            for item in items[:1000]:

                def field(name):
                    return item.findtext(name) or item.findtext("{http://www.w3.org/2005/Atom}" + name)

                published = field("pubDate") or field("published") or field("updated")
                try:
                    date = (
                        parsedate_to_datetime(published)
                        if published and "," in published
                        else datetime.fromisoformat(published.replace("Z", "+00:00"))
                        if published
                        else None
                    )
                    published = date.astimezone(timezone.utc).isoformat() if date and date.tzinfo else None
                except (ValueError, TypeError):
                    published = None
                link = field("link")
                if not link:
                    atom = item.find("{http://www.w3.org/2005/Atom}link")
                    link = atom.get("href") if atom is not None else None
                rows.append(
                    {
                        "external_id": field("guid") or field("id") or link,
                        "title": field("title"),
                        "text": field("description") or field("summary"),
                        "original_url": link,
                        "published_at": published,
                        "platform": "News",
                    }
                )
            return rows, None
        except Exception:
            raise ApiError(422, "INVALID_FEED", "Feed RSS/Atom tidak valid.") from None
    try:
        document = scrub_response(json.loads(payload), secret)
        records = path_value(document, c.get("records_path", ""))
        if (
            not isinstance(records, list)
            or len(records) > 10000
            or not all(isinstance(r, dict) for r in records)
        ):
            raise ValueError
        mapping = c.get("mapping")
        rows = (
            [{key: path_value(record, path) for key, path in mapping.items()} for record in records]
            if mapping
            else records
        )
        if (
            mapping
            and rows
            and not any(any(value is not None for value in record.values()) for record in rows)
        ):
            raise ApiError(
                422,
                "SOURCE_MAPPING_EMPTY",
                "Semua field mapping kosong; periksa path respons sebelum publikasi.",
            )
        for record in rows:
            record.update(c.get("static_values", {}))
            for name, format in c.get("timestamp_formats", {}).items():
                if record.get(name) is not None:
                    record[name] = datetime.fromtimestamp(
                        float(record[name]) / (1000 if format == "unix_milliseconds" else 1), timezone.utc
                    ).isoformat()
        next_cursor = path_value(document, c.get("next_cursor_path")) if c.get("next_cursor_path") else None
        if c.get("cursor_fields"):
            next_cursor = {name: path_value(document, path) for name, path in c["cursor_fields"].items()}
            if any(
                value is None or type(value) not in {str, int} or len(str(value)) > 2000
                for value in next_cursor.values()
            ):
                raise ValueError
        if c.get("has_more_path") and path_value(document, c["has_more_path"]) is False:
            next_cursor = None
        if next_cursor is not None and not isinstance(next_cursor, (str, int, dict)):
            raise ValueError
        return rows, next_cursor
    except (ValueError, TypeError, IndexError, OverflowError, OSError):
        raise ApiError(
            422,
            "INVALID_SOURCE_RESPONSE",
            "Respons harus berisi array objek; periksa Records Path dan Mapping.",
        ) from None


@router.post("/admin/connectors/{connector_id}/test")
def test_connection(
    connector_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")
):
    admin(request)
    row = connector_row(conn, connector_id)
    records, _ = fetch_source(row, request.app.state.settings)
    audit(
        conn,
        request.state.identity["subject"],
        "connector_tested",
        {"connector_id": str(connector_id), "record_count": len(records)},
    )

    def preview(value, depth=0):
        if depth >= 5:
            return "[struktur dibatasi]"
        if isinstance(value, dict):
            return {str(k)[:100]: preview(v, depth + 1) for k, v in list(value.items())[:30]}
        if isinstance(value, list):
            return [preview(v, depth + 1) for v in value[:5]]
        return value[:300] if isinstance(value, str) else value

    cleaned = scrub_response(records, credentials_for(row, request.app.state.settings))
    return {
        "status": "success",
        "records_received": len(records),
        "columns": sorted({k for r in records for k in r})[:100],
        "preview": preview(cleaned[:5]),
        "credential_redaction_applied": True,
        "preview_limit": 5,
    }


class Source(Input):
    name: str = Field(min_length=1, max_length=100)
    connector_id: UUID
    keywords: list[str] = Field(default_factory=list, max_length=20)
    interval_seconds: int | None = Field(None, ge=900, le=2592000)
    enabled: bool = True


@router.get("/projects/{project_id}/connector-sources")
def sources(project_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")):
    scope(conn, request, project_id)
    return [
        dict(r)
        for r in conn.execute(
            text(
                "SELECT * FROM project_resources WHERE project_id=:p AND kind='source' AND "
                "archived_at IS NULL ORDER BY created_at DESC"
            ),
            {"p": project_id},
        ).mappings()
    ]


@router.post("/projects/{project_id}/connector-sources", status_code=201)
def attach_source(
    project_id: UUID, body: Source, request: Request, conn: Connection = Depends(connection, scope="function")
):
    connector_row(conn, body.connector_id, True)
    if any(not k.strip() or len(k) > 100 for k in body.keywords):
        raise ApiError(422, "INVALID_KEYWORDS", "Keyword wajib 1–100 karakter.")
    return {
        "id": create_resource(conn, request, project_id, "source", body.name, body.model_dump(mode="json"))
    }


@router.put("/projects/{project_id}/connector-sources/{source_id}")
def update_source(
    project_id: UUID,
    source_id: UUID,
    body: Source,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    scope(conn, request, project_id, True)
    row = resource(conn, project_id, source_id, "source")
    connector_row(conn, body.connector_id, True)
    config = row["configuration"] | body.model_dump(mode="json")
    save_resource(conn, request, project_id, source_id, row["version"], config, body.name)
    return {"updated": True}


@router.post("/projects/{project_id}/connector-sources/{source_id}/sync", status_code=202)
def sync(
    project_id: UUID,
    source_id: UUID,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    scope(conn, request, project_id, True)
    source = resource(conn, project_id, source_id, "source")
    connector_row(conn, source["configuration"]["connector_id"], True)
    return queue_job(conn, request, project_id, source_id, "sync", {"resource_version": source["version"]})


@router.get("/projects/{project_id}/operations")
def operations(project_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")):
    scope(conn, request, project_id)
    return [
        dict(r)
        for r in conn.execute(
            text(
                "SELECT "
                "id,resource_id,kind,status,attempts,error_code,result,created_at,started_at,finished_at"
                " FROM operation_jobs WHERE project_id=:p ORDER BY created_at DESC LIMIT 100"
            ),
            {"p": project_id},
        ).mappings()
    ]


@router.post("/projects/{project_id}/operations/{job_id}/cancel")
def cancel(
    project_id: UUID, job_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")
):
    scope(conn, request, project_id, True)
    if not conn.execute(
        text(
            "UPDATE operation_jobs SET status='cancelled',lease_token=NULL,finished_at=now() "
            "WHERE id=:id AND project_id=:p AND status IN ('queued','running','retrying') "
            "RETURNING id"
        ),
        {"id": job_id, "p": project_id},
    ).first():
        raise ApiError(409, "JOB_NOT_CANCELLABLE", "Job tidak tersedia atau sudah selesai.")
    audit(conn, request.state.identity["subject"], "job_cancelled", {"job_id": str(job_id)})
    return {"cancelled": True}

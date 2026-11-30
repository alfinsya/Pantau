"""Bounded, deterministic CSV validation. Never evaluates cells or requests URLs."""

import csv
import hashlib
import io
import ipaddress
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from pantau.errors import ApiError
from pantau.project_schemas import timezones

COLUMNS = (
    "text",
    "published_at",
    "external_id",
    "canonical_url",
    "language",
    "sentiment",
    "reach_estimate",
    "reach_definition",
    "reach_provider",
)
MESSAGES = {
    "TEXT_REQUIRED": ("text", "Teks wajib diisi."),
    "IDENTITY_REQUIRED": ("external_id", "Isi external_id atau canonical_url yang sah."),
    "INVALID_IDENTITY": (
        "external_id",
        "Identitas eksternal tidak boleh berisi kontrol atau melebihi 512 karakter.",
    ),
    "UNSAFE_URL": (
        "canonical_url",
        "URL harus HTTP/HTTPS publik, tanpa kredensial, kontrol atau alamat lokal.",
    ),
    "INVALID_TIMESTAMP": ("published_at", "Gunakan timestamp ISO 8601 yang valid, bukan waktu pengganti."),
    "TIMEZONE_REQUIRED": ("published_at", "Timestamp tanpa offset memerlukan timezone impor eksplisit."),
    "AMBIGUOUS_TIMESTAMP": (
        "published_at",
        "Waktu lokal ambigu atau tidak ada akibat DST; sertakan offset ISO 8601.",
    ),
    "INVALID_SENTIMENT": ("sentiment", "Label sah: positive, negative, neutral, unknown, atau kosong."),
    "INVALID_REACH": (
        "reach_estimate",
        "Reach harus angka nonnegatif hingga 10^15 dengan definisi dan provider.",
    ),
    "FIELD_TOO_LONG": ("row", "Salah satu isian melampaui batas panjang yang didukung."),
    "ROW_WIDTH": ("row", "Jumlah nilai tidak sama dengan jumlah kolom."),
    "DUPLICATE_ROW": ("row", "Identitas dan konten sama telah muncul pada file ini."),
}


def invalid(code: str, message: str):
    raise ApiError(422, code, message)


def safe_url(value: str) -> str | None:
    if not value:
        return None
    try:
        if len(value) > 2048 or re.search(r"[\s\x00-\x1f\x7f\\]", value):
            raise ValueError
        u = urlsplit(value)
        host = (u.hostname or "").encode("idna").decode().lower()
        if u.scheme.lower() not in {"http", "https"} or not host or u.username or u.password:
            raise ValueError
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal")) or "." not in host:
            raise ValueError
        try:
            if not ipaddress.ip_address(host).is_global:
                raise ValueError
        except ValueError:
            # Distinguish invalid IP syntax (a DNS name) from non-public literal addresses.
            if re.fullmatch(r"[\d.]+", host) or ":" in host:
                raise
        port = u.port
        netloc = f"[{host}]" if ":" in host else host
        if port and not (
            u.scheme.lower() == "https" and port == 443 or u.scheme.lower() == "http" and port == 80
        ):
            netloc += f":{port}"
        return urlunsplit((u.scheme.lower(), netloc, u.path or "/", u.query, ""))
    except (ValueError, UnicodeError):
        raise ValueError("UNSAFE_URL") from None


def timestamp(value: str, zone: str | None) -> str:
    try:
        if not re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", value):
            raise ValueError
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("INVALID_TIMESTAMP") from None
    if dt.tzinfo is None:
        if not zone:
            raise ValueError("TIMEZONE_REQUIRED")
        tz = ZoneInfo(zone)
        a, b = dt.replace(tzinfo=tz, fold=0), dt.replace(tzinfo=tz, fold=1)
        if (
            a.utcoffset() != b.utcoffset()
            or a.astimezone(timezone.utc).astimezone(tz).replace(tzinfo=None) != dt
        ):
            raise ValueError("AMBIGUOUS_TIMESTAMP")
        dt = a
    try:
        return dt.astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError):
        raise ValueError("INVALID_TIMESTAMP") from None


def normalize(row: dict, zone: str | None):
    r = {k: (row.get(k) or "").strip() for k in COLUMNS}
    if any(len(v) > (50000 if k == "text" else 2048) for k, v in r.items()):
        raise ValueError("FIELD_TOO_LONG")
    if not r["text"]:
        raise ValueError("TEXT_REQUIRED")
    if len(r["external_id"]) > 512 or re.search(r"[\x00-\x1f\x7f]", r["external_id"]):
        raise ValueError("INVALID_IDENTITY")
    url = safe_url(r["canonical_url"])
    if not r["external_id"] and not url:
        raise ValueError("IDENTITY_REQUIRED")
    published = timestamp(r["published_at"], zone)
    sentiment = r["sentiment"].lower() or None
    if sentiment not in {None, "positive", "negative", "neutral", "unknown"}:
        raise ValueError("INVALID_SENTIMENT")
    reach = None
    if r["reach_estimate"]:
        try:
            number = Decimal(r["reach_estimate"])
            if (
                not number.is_finite()
                or not 0 <= number <= 10**15
                or not all(r[k] for k in ("reach_provider", "reach_definition"))
            ):
                raise InvalidOperation
            reach = format(number.normalize(), "f")
        except (InvalidOperation, ValueError):
            raise ValueError("INVALID_REACH") from None
    result = {
        "text": r["text"],
        "source_url": url,
        "published_at": published,
        "language": r["language"] or None,
        "imported_sentiment": sentiment,
        "reach_estimate": reach,
        "reach_definition": r["reach_definition"] or None,
        "reach_provider": r["reach_provider"] or None,
    }
    result["content_hash"] = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    result["identity_kind"] = "external_id" if r["external_id"] else "canonical_url"
    result["identity_value"] = r["external_id"] or url
    return result


@dataclass
class Parsed:
    columns: list[str]
    rows: list[dict]
    issues: list[dict]
    preview: list[dict]
    total: int
    duplicates: int


def parse_csv(data: bytes, zone: str | None, max_rows: int = 50000) -> Parsed:
    if zone is not None and zone not in timezones():
        invalid("INVALID_TIMEZONE", "Timezone impor harus nama IANA yang valid.")
    try:
        content = data.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError:
        invalid("INVALID_ENCODING", "Simpan file sebagai CSV UTF-8 (BOM diperbolehkan).")
    if "\x00" in content:
        invalid("INVALID_CSV", "CSV mengandung karakter NUL yang tidak didukung.")
    csv.field_size_limit(65536)
    reader = csv.reader(io.StringIO(content, newline=""), delimiter=",", strict=True)
    try:
        columns = next(reader)
        if len(columns) != len(set(columns)) or any(k not in COLUMNS for k in columns):
            invalid("INVALID_COLUMNS", "Kolom harus unik dan sesuai template CSV dengan pemisah koma.")
        if not {"text", "published_at"}.issubset(columns) or not {
            "external_id",
            "canonical_url",
        }.intersection(columns):
            invalid(
                "MISSING_COLUMNS", "Wajib ada text, published_at serta kolom external_id atau canonical_url."
            )
        rows, issues, preview, seen = [], [], [], set()
        count, duplicates = 0, 0
        for count, values in enumerate(reader, 1):
            if count > max_rows:
                invalid("ROW_LIMIT", "Jumlah baris melampaui batas impor yang dikonfigurasi.")
            row_number = count + 1  # Logical CSV record, not physical line for quoted multiline cells.
            try:
                if len(values) != len(columns):
                    raise ValueError("ROW_WIDTH")
                result = normalize(dict(zip(columns, values)), zone)
                key = (result["identity_kind"], result["identity_value"], result["content_hash"])
                if key in seen:
                    duplicates += 1
                    raise ValueError("DUPLICATE_ROW")
                seen.add(key)
                result["row_number"] = row_number
                rows.append(result)
                if len(preview) < 20:
                    preview.append(
                        {
                            "row_number": row_number,
                            "text": result["text"][:240],
                            "published_at": result["published_at"],
                            "status": "valid",
                        }
                    )
            except ValueError as exc:
                code = str(exc)
                field, message = MESSAGES[code]
                issues.append({"row_number": row_number, "code": code, "field": field, "message": message})
                if len(preview) < 20:
                    preview.append(
                        {"row_number": row_number, "text": "", "published_at": None, "status": code}
                    )
        return Parsed(columns, rows, issues, preview, count, duplicates)
    except (StopIteration, csv.Error):
        invalid("MALFORMED_CSV", "CSV kosong, format kutipan rusak, atau satu sel melebihi 65.536 karakter.")

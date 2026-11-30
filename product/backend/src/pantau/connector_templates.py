"""Read-only configuration builders from official platform contracts; no credentials or I/O."""

import re
from datetime import date

from pydantic import Field

from pantau.errors import ApiError
from pantau.schemas import Input


class TemplateParameters(Input):
    keyword: str = Field("", max_length=200)
    account_id: str = Field("", max_length=100)
    url: str = Field("", max_length=1000)
    start_date: date | None = None
    end_date: date | None = None
    host: str = Field("", max_length=200)
    port: int | None = Field(None, ge=1, le=65535)
    database: str = Field("", max_length=200)
    table: str = Field("", max_length=200)
    api_version: str = Field("v27.0", pattern=r"^v\d{1,2}\.\d$")


DOCUMENTATION = {
    "youtube": "https://developers.google.com/youtube/v3/docs/search/list",
    "x": "https://docs.x.com/x-api/posts/search-recent-posts",
    "instagram": "https://developers.facebook.com/docs/graph-api/reference/shadow-ig-user/media/",
    "facebook": "https://developers.facebook.com/docs/graph-api/reference/page/feed/",
    "tiktok": "https://developers.tiktok.com/doc/research-api-specs-query-videos",
    "threads": "https://developers.facebook.com/documentation/threads/keyword-search",
}


def build(kind, body):
    c = {"method": "GET", "authentication": "none", "timeout": 20}
    note = "Konfigurasi belum mengirim request. Isi credential resmi, uji koneksi, lalu aktifkan."
    if (
        kind in {"youtube", "x", "google_news", "threads", "tiktok", "hacker_news"}
        and not body.keyword.strip()
    ):
        raise ApiError(422, "KEYWORD_REQUIRED", "Isi keyword sumber untuk template ini.")
    if kind in {"instagram", "facebook"} and not re.fullmatch(r"[0-9]{1,50}", body.account_id):
        raise ApiError(422, "ACCOUNT_ID_REQUIRED", "Isi ID akun/Page numerik yang boleh diakses token Anda.")
    if kind == "youtube":
        c |= {
            "url": "https://www.googleapis.com/youtube/v3/search",
            "authentication": "api_key",
            "api_key_header": "X-Goog-Api-Key",
            "parameters": {
                "part": "snippet",
                "type": "video",
                "q": body.keyword,
                "maxResults": 50,
                "order": "date",
            },
            "records_path": "items",
            "next_cursor_path": "nextPageToken",
            "cursor_parameter": "pageToken",
            "mapping": {
                "external_id": "id.videoId",
                "title": "snippet.title",
                "text": "snippet.description",
                "published_at": "snippet.publishedAt",
                "author": "snippet.channelTitle",
            },
            "static_values": {"platform": "YouTube"},
        }
        note += " Search menyediakan metadata video; engagement tidak tersedia pada respons ini."
    elif kind == "x":
        c |= {
            "url": "https://api.x.com/2/tweets/search/recent",
            "authentication": "bearer",
            "parameters": {
                "query": body.keyword,
                "max_results": 100,
                "tweet.fields": "created_at,author_id,lang,public_metrics",
            },
            "records_path": "data",
            "next_cursor_path": "meta.next_token",
            "cursor_parameter": "next_token",
            "mapping": {
                "external_id": "id",
                "text": "text",
                "published_at": "created_at",
                "author": "author_id",
                "language": "lang",
                "likes": "public_metrics.like_count",
                "comments": "public_metrics.reply_count",
                "shares": "public_metrics.retweet_count",
                "views": "public_metrics.impression_count",
            },
            "static_values": {"platform": "X"},
        }
        note += " Memerlukan paket dan hak akses recent search dari X."
    elif kind in {"instagram", "facebook"}:
        instagram = kind == "instagram"
        edge = "media" if instagram else "feed"
        c |= {
            "url": f"https://graph.facebook.com/{body.api_version}/{body.account_id}/{edge}",
            "authentication": "bearer",
            "parameters": {
                "fields": "id,caption,timestamp,permalink,username,like_count,comments_count"
                if instagram
                else "id,message,created_time,permalink_url",
                "limit": 50,
            },
            "records_path": "data",
            "next_cursor_path": "paging.cursors.after",
            "cursor_parameter": "after",
            "mapping": {
                "external_id": "id",
                "text": "caption" if instagram else "message",
                "published_at": "timestamp" if instagram else "created_time",
                "original_url": "permalink" if instagram else "permalink_url",
            },
            "static_values": {"platform": "Instagram" if instagram else "Facebook"},
        }
        if instagram:
            c["mapping"] |= {"author": "username", "likes": "like_count", "comments": "comments_count"}
        note += (
            " Hanya media akun profesional atau Page yang diotorisasi; bukan pencarian bebas "
            "seluruh platform."
        )
    elif kind == "threads":
        c |= {
            "url": "https://graph.threads.com/v1.0/keyword_search",
            "authentication": "bearer",
            "parameters": {
                "q": body.keyword,
                "search_type": "RECENT",
                "fields": "id,text,timestamp,permalink,username",
                "limit": 100,
            },
            "records_path": "data",
            "mapping": {
                "external_id": "id",
                "text": "text",
                "published_at": "timestamp",
                "original_url": "permalink",
                "author": "username",
            },
            "static_values": {"platform": "Threads"},
        }
        note += " Memerlukan threads_basic dan persetujuan threads_keyword_search untuk pencarian publik."
    elif kind == "tiktok":
        if not body.start_date or not body.end_date or not 0 <= (body.end_date - body.start_date).days <= 30:
            raise ApiError(422, "RESEARCH_DATE_RANGE", "Isi rentang tanggal riset UTC maksimal 30 hari.")
        c |= {
            "url": "https://open.tiktokapis.com/v2/research/video/query/",
            "method": "POST",
            "authentication": "bearer",
            "parameters": {
                "fields": (
                    "id,video_description,create_time,username,region_code,"
                    "like_count,comment_count,share_count,view_count"
                )
            },
            "body": {
                "query": {
                    "and": [{"operation": "EQ", "field_name": "keyword", "field_values": [body.keyword]}]
                },
                "start_date": body.start_date.strftime("%Y%m%d"),
                "end_date": body.end_date.strftime("%Y%m%d"),
                "max_count": 100,
            },
            "records_path": "data.videos",
            "cursor_location": "body",
            "cursor_fields": {"cursor": "data.cursor", "search_id": "data.search_id"},
            "has_more_path": "data.has_more",
            "mapping": {
                "external_id": "id",
                "text": "video_description",
                "published_at": "create_time",
                "author": "username",
                "region_code": "region_code",
                "likes": "like_count",
                "comments": "comment_count",
                "shares": "share_count",
                "views": "view_count",
            },
            "timestamp_formats": {"published_at": "unix_seconds"},
            "static_values": {"platform": "TikTok"},
        }
        note += (
            " Hanya Research API dengan persetujuan research.data.basic; bukan akses otomatis "
            "untuk seluruh pengguna."
        )
    elif kind == "hacker_news":
        c = {
            "url": "https://hn.algolia.com/api/v1/search_by_date",
            "method": "GET",
            "authentication": "none",
            "keyword": body.keyword.strip(),
            "timeout": 20,
        }
        note = (
            "Pencarian komentar publik terbaru melalui Hacker News Search; hanya teks yang cocok "
            "disimpan. Frekuensi dan kelengkapan sumber tidak dijamin."
        )
    elif kind == "google_news":
        c |= {
            "url": "https://news.google.com/rss/search",
            "parameters": {"q": body.keyword, "hl": "id", "gl": "ID", "ceid": "ID:id"},
        }
        note = (
            "Google News RSS saat ini diblokir karena kebijakan sumber; "
            "konfigurasi tidak dapat diaktifkan."
        )
    elif kind in {"rss", "rest", "website"}:
        if not body.url:
            raise ApiError(422, "SOURCE_URL_REQUIRED", "Isi URL HTTPS sumber yang diizinkan operator.")
        c["url"] = body.url
        if kind == "rest":
            c["records_path"] = ""
        if kind == "website":
            c["collection_permission_confirmed"] = False
            note += (
                " Konfirmasikan izin pengumpulan. Satu halaman saja; robots.txt diperiksa, tanpa "
                "login/crawl tautan."
            )
    elif kind in {"postgresql", "mysql", "mongodb", "bigquery"}:
        if not body.database or not body.table or (kind != "bigquery" and not body.host):
            raise ApiError(
                422,
                "DATABASE_FIELDS_REQUIRED",
                "Isi host, database dan table/collection; BigQuery tidak memerlukan host.",
            )
        c = {
            "host": body.host,
            "port": body.port or {"postgresql": 5432, "mysql": 3306, "mongodb": 27017, "bigquery": 443}[kind],
            "database": body.database,
            "table": body.table,
        }
        note += " Gunakan credential read-only dan allowlist host operator."
    else:
        raise ApiError(422, "UNKNOWN_TEMPLATE", "Template connector tidak tersedia.")
    return {
        "kind": kind,
        "configuration": c,
        "instructions": note,
        "documentation": DOCUMENTATION.get(kind),
        "live_verified": False,
    }

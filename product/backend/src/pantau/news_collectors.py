"""Bounded public-news search. Metadata only; no article fetches or redirect following."""

import re
import time
import unicodedata
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from threading import Lock

import httpx
from defusedxml import ElementTree

from pantau.csv_validation import safe_url

MAX_BYTES = 2_000_000
GOOGLE_NEWS = "https://news.google.com/rss/search"
GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"
HACKER_NEWS = "https://hn.algolia.com/api/v1/search_by_date"
_gdelt_lock = Lock()
_gdelt_next = 0.0


class CollectorError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _reserve_gdelt():
    global _gdelt_next
    with _gdelt_lock:
        now = time.monotonic()
        if now < _gdelt_next:
            raise CollectorError("RATE_LIMITED")
        _gdelt_next = now + 6


def _backoff_gdelt():
    global _gdelt_next
    with _gdelt_lock:
        _gdelt_next = max(_gdelt_next, time.monotonic() + 60)


@dataclass(frozen=True)
class NewsCandidate:
    platform: str
    title: str
    published_at: str | None
    source_name: str | None
    url: str
    url_kind: str
    matched_keywords: list[str]
    relevance: str
    source_observed_at: str | None = None
    language: str | None = None
    text_basis: str = "title"
    content_type: str = "news_article"


def _normal(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _match(text: str, terms: list[str]) -> list[str]:
    normalized = _normal(text)
    return [
        term
        for term in terms
        if _normal(term) and re.search(r"(?<!\w)" + re.escape(_normal(term)) + r"(?!\w)", normalized)
    ]


def _public_url(value: str) -> str | None:
    try:
        return safe_url(value)
    except ValueError:
        return None


def _utc(value: str, *, gdelt: bool = False) -> str | None:
    try:
        parsed = (
            datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            if gdelt
            else parsedate_to_datetime(value)
        )
        if parsed.tzinfo is None:
            return None
        return parsed.astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError, OverflowError):
        return None


class _VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _comment_text(value: str) -> str:
    parser = _VisibleText()
    parser.feed(value[:20000])
    return " ".join(" ".join(parser.parts).split())[:2000]


def _get(client: httpx.Client, url: str, params: dict) -> bytes:
    try:
        with client.stream("GET", url, params=params, follow_redirects=False) as response:
            if response.status_code == 429:
                raise CollectorError("RATE_LIMITED")
            if response.status_code != 200:
                raise CollectorError("SOURCE_UNAVAILABLE")
            data = bytearray()
            for part in response.iter_bytes():
                data.extend(part)
                if len(data) > MAX_BYTES:
                    raise CollectorError("RESPONSE_TOO_LARGE")
            return bytes(data)
    except httpx.HTTPError:
        raise CollectorError("SOURCE_UNAVAILABLE") from None


def search_news(
    platform: str,
    keyword: str,
    aliases: list[str] | None = None,
    excluded: list[str] | None = None,
    *,
    client: httpx.Client | None = None,
    limit: int = 25,
) -> list[NewsCandidate]:
    keyword = keyword.strip()
    if not keyword or len(keyword) > 100 or any(ord(c) < 32 for c in keyword):
        raise ValueError("Invalid keyword")
    if not 1 <= limit <= 25:
        raise ValueError("Invalid limit")
    terms = [keyword, *(aliases or [])]
    exclusions = excluded or []
    if (
        len(terms) > 21
        or len(exclusions) > 20
        or any(not t.strip() or len(t) > 100 for t in terms + exclusions)
    ):
        raise ValueError("Invalid terms")
    if platform not in {"google_news", "gdelt", "hacker_news"}:
        raise ValueError("Invalid source")
    # news.google.com/robots.txt disallows /rss for our user agent. Do not fetch it.
    if platform == "google_news":
        raise CollectorError("SOURCE_POLICY_BLOCKED")
    # Quote and control characters are not passed as provider query operators.
    query = re.sub(r'["\x00-\x1f]', " ", keyword).strip()
    if not query:
        raise ValueError("Invalid keyword")
    owns_client = client is None
    if owns_client:
        if platform == "gdelt":
            _reserve_gdelt()
        client = httpx.Client(timeout=httpx.Timeout(20, connect=5), headers={"User-Agent": "Pantau/1.0"})
    try:
        if platform == "google_news":
            raw = _get(client, GOOGLE_NEWS, {"q": '"' + query + '"', "hl": "id", "gl": "ID", "ceid": "ID:id"})
            try:
                root = ElementTree.fromstring(raw)
                items = []
                for item in root.findall("./channel/item")[:100]:
                    source = item.find("source")
                    publisher = (source.text or "").strip() if source is not None else ""
                    title = (item.findtext("title") or "").strip()
                    suffix = " - " + publisher
                    if publisher and title.endswith(suffix):
                        title = title[: -len(suffix)].strip()
                    items.append(
                        (
                            title,
                            _utc(item.findtext("pubDate") or ""),
                            publisher,
                            item.findtext("link") or "",
                            "aggregator",
                        )
                    )
            except Exception:
                raise CollectorError("INVALID_SOURCE_RESPONSE") from None
        elif platform == "gdelt":
            raw = _get(
                client,
                GDELT,
                {
                    "query": '"' + query + '"',
                    "mode": "artlist",
                    "format": "json",
                    "timespan": "7d",
                    "maxrecords": limit,
                    "sort": "datedesc",
                },
            )
            try:
                import json

                payload = json.loads(raw)
                if not isinstance(payload, dict) or (payload and "articles" not in payload):
                    raise ValueError
                articles = payload.get("articles", [])
                if not isinstance(articles, list):
                    raise ValueError
                items = [
                    (
                        str(x.get("title") or "").strip(),
                        _utc(str(x.get("seendate") or ""), gdelt=True),
                        str(x.get("domain") or "").strip(),
                        str(x.get("url") or ""),
                        "article",
                    )
                    for x in articles
                    if isinstance(x, dict)
                ]
            except (ValueError, TypeError, AttributeError):
                raise CollectorError("INVALID_SOURCE_RESPONSE") from None
        else:
            raw = _get(
                client,
                HACKER_NEWS,
                {
                    "query": query,
                    "tags": "comment",
                    "hitsPerPage": limit,
                    "restrictSearchableAttributes": "comment_text",
                },
            )
            try:
                import json

                payload = json.loads(raw)
                if not isinstance(payload, dict) or not isinstance(payload.get("hits"), list):
                    raise ValueError
                items = []
                for hit in payload["hits"]:
                    if not isinstance(hit, dict) or not str(hit.get("objectID", "")).isdigit():
                        continue
                    try:
                        date = datetime.fromisoformat(str(hit.get("created_at", "")).replace("Z", "+00:00"))
                    except ValueError:
                        continue
                    if date.tzinfo is None:
                        continue
                    items.append(
                        (
                            _comment_text(str(hit.get("comment_text") or "")),
                            date.astimezone(timezone.utc).isoformat(),
                            "Hacker News",
                            "https://news.ycombinator.com/item?id=" + str(hit["objectID"]),
                            "post",
                        )
                    )
            except (ValueError, TypeError, AttributeError):
                raise CollectorError("INVALID_SOURCE_RESPONSE") from None
        found = []
        seen = set()
        for title, published, publisher, link, url_kind in items:
            url = _public_url(link.strip())
            if not title or not published or not url or url in seen or _match(title, exclusions):
                continue
            seen.add(url)
            title = title[:2000]
            matched = _match(title, terms)
            found.append(
                NewsCandidate(
                    platform=platform,
                    title=title,
                    published_at=published if platform in {"google_news", "hacker_news"} else None,
                    source_name=publisher[:255] or None,
                    url=url,
                    url_kind=url_kind,
                    matched_keywords=matched,
                    relevance="confirmed" if matched else "candidate",
                    source_observed_at=published if platform == "gdelt" else None,
                    text_basis="comment" if platform == "hacker_news" else "title",
                    content_type="comment" if platform == "hacker_news" else "news_article",
                )
            )
            if len(found) >= limit:
                break
        return found
    except CollectorError as exc:
        if owns_client and platform == "gdelt" and exc.code == "RATE_LIMITED":
            _backoff_gdelt()
        raise
    finally:
        if owns_client:
            client.close()


def serialize_candidates(items: list[NewsCandidate]) -> list[dict]:
    return [asdict(item) for item in items]

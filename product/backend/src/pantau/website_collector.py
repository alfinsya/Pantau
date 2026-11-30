"""Single permitted public page, robots-aware and bounded; never follows article links."""

import hashlib
import threading
import time
from collections import OrderedDict
from html.parser import HTMLParser
from urllib.parse import urlsplit

from pantau.errors import ApiError

_states = OrderedDict()
_guard = threading.Lock()
USER_AGENT = "PantauBot/2.0"


class PublicPage(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = 0
        self.in_title = False
        self.title, self.text = [], []
        self.published_at = None

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag in {"script", "style", "noscript", "template", "form", "svg"}:
            self.hidden += 1
        if tag == "title":
            self.in_title = True
        if tag == "time" and values.get("datetime"):
            self.published_at = values["datetime"]
        if tag == "meta" and values.get("property") == "article:published_time":
            self.published_at = values.get("content")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "template", "form", "svg"}:
            self.hidden = max(0, self.hidden - 1)
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.hidden or not data.strip():
            return
        (self.title if self.in_title else self.text).append(data.strip())


def collect_page(configuration, settings, fetch):
    from datetime import datetime

    from protego import Protego

    if configuration.get("collection_permission_confirmed") is not True:
        raise ApiError(
            409,
            "WEBSITE_PERMISSION_REQUIRED",
            "Pemilik sumber harus mengonfirmasi izin pengumpulan sebelum request halaman.",
        )
    url = configuration["url"]
    origin = "https://" + urlsplit(url).hostname
    with _guard:
        if origin not in _states and len(_states) >= 512:
            # Do not evict an active lock/rate state to evade throttling.
            raise ApiError(
                429,
                "WEBSITE_HOST_CAPACITY",
                "Batas host collector per proses tercapai; gunakan worker terpisah.",
                True,
            )
        state = _states.setdefault(
            origin, {"lock": threading.Lock(), "next": 0, "robots": None, "cached_at": 0}
        )
    if not state["lock"].acquire(blocking=False):
        raise ApiError(
            429,
            "WEBSITE_HOST_BUSY",
            "Collector host ini sedang berjalan; tunggu sebelum mencoba kembali.",
            True,
        )
    try:

        def wait():
            delay = state["next"] - time.monotonic()
            if delay > 20:
                raise ApiError(
                    429,
                    "WEBSITE_CRAWL_DELAY",
                    "Jadwal host/robots meminta jeda lebih lama; worker akan mencoba kembali.",
                    True,
                )
            if delay > 0:
                time.sleep(delay)

        wait()
        if state["robots"] is None or time.monotonic() - state["cached_at"] > 600:
            payload, status = fetch(
                "GET",
                origin + "/robots.txt",
                settings.pantau_source_allowed_hosts,
                headers={"User-Agent": USER_AGENT},
                max_bytes=128000,
                accepted_statuses=(404,),
                timeout=15,
            )
            rules = Protego.parse(payload.decode("utf-8", errors="replace") if status == 200 else "")
            state["robots"], state["cached_at"] = rules, time.monotonic()
            rate = rules.request_rate(USER_AGENT)
            delay = max(
                1,
                rules.crawl_delay(USER_AGENT) or 0,
                rate.seconds / rate.requests if rate and rate.requests else 0,
            )
            if delay > 86400:
                raise ApiError(422, "WEBSITE_CRAWL_POLICY", "Kebijakan jeda host di luar batas collector.")
            state["delay"], state["next"] = delay, time.monotonic() + delay
        if not state["robots"].can_fetch(url, USER_AGENT):
            raise ApiError(
                403, "ROBOTS_DENIED", "robots.txt tidak mengizinkan PantauBot mengumpulkan halaman ini."
            )
        if state["robots"].visit_time(USER_AGENT) is not None:
            raise ApiError(
                422,
                "WEBSITE_VISIT_WINDOW",
                "Host menetapkan visit-time; gunakan feed atau endpoint yang diotorisasi "
                "dengan jadwal yang sesuai.",
            )
        wait()
        state["next"] = time.monotonic() + state.get("delay", 1)
        payload, _ = fetch(
            "GET", url, settings.pantau_source_allowed_hosts, headers={"User-Agent": USER_AGENT}, timeout=20
        )
        parser = PublicPage()
        parser.feed(payload.decode("utf-8", errors="replace"))
        text = " ".join(parser.text)
        if not text or len(text) > 100000:
            raise ApiError(
                422,
                "WEBSITE_CONTENT_LIMIT",
                "Halaman tidak memiliki teks terbaca atau melewati batas 100.000 karakter.",
            )
        published = parser.published_at
        if published:
            try:
                stamp = datetime.fromisoformat(published.replace("Z", "+00:00"))
                published = stamp.isoformat() if stamp.tzinfo else None
            except ValueError:
                published = None
        return [
            {
                "external_id": hashlib.sha256(url.encode()).hexdigest(),
                "original_url": url,
                "title": " ".join(parser.title)[:500],
                "text": text,
                "published_at": published,
                "platform": "Website",
                "collection_method": "permitted_single_public_page",
                "robots_checked": True,
            }
        ]
    finally:
        state["lock"].release()

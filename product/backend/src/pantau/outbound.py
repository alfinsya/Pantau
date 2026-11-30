"""Allowlisted public HTTPS with DNS pinning, no redirects/proxies and bounded bodies."""

import ipaddress
import socket
from urllib.parse import urlsplit

import httpx

from pantau.errors import ApiError


def public_target(url, allowed_hosts, resolve=True):
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        raise ApiError(422, "SOURCE_URL_DENIED", "URL sumber tidak valid.") from None
    allowed = {x.strip().lower() for x in allowed_hosts.split(",") if x.strip()}
    if (
        parsed.scheme != "https"
        or parsed.hostname not in allowed
        or port not in (None, 443)
        or parsed.username
        or parsed.password
        or parsed.fragment
        or parsed.query
    ):
        raise ApiError(
            422,
            "SOURCE_URL_DENIED",
            "Sumber harus HTTPS tanpa credential/query dalam URL dan host harus diizinkan server.",
        )
    if not resolve:
        return parsed, None
    try:
        addresses = socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
        ips = sorted({a[4][0] for a in addresses})
        if not ips or any(not ipaddress.ip_address(a).is_global for a in ips):
            raise ValueError
    except (OSError, ValueError):
        raise ApiError(422, "SOURCE_DNS_DENIED", "DNS sumber bukan alamat publik yang diizinkan.") from None
    return parsed, ips[0]


def request_public(
    method,
    url,
    allowed_hosts,
    *,
    headers=None,
    params=None,
    body=None,
    max_bytes=2_000_000,
    timeout=20,
    accepted_statuses=(),
):
    parsed, address = public_target(url, allowed_hosts)
    # Connect to the validated address; TLS still verifies the original hostname.
    target = httpx.URL(url).copy_with(host=address)
    safe_headers = {
        k: v
        for k, v in (headers or {}).items()
        if k.lower() not in {"host", "connection", "content-length", "transfer-encoding"}
    }
    safe_headers["Host"] = parsed.hostname
    try:
        with httpx.Client(
            trust_env=False, follow_redirects=False, timeout=httpx.Timeout(timeout, connect=5)
        ) as client:
            with client.stream(
                method,
                target,
                headers=safe_headers,
                params=params,
                json=body,
                extensions={"sni_hostname": parsed.hostname},
            ) as response:
                if response.status_code == 429:
                    raise ApiError(
                        429,
                        "SOURCE_RATE_LIMITED",
                        "Sumber membatasi permintaan; sinkronisasi akan dicoba kembali.",
                        True,
                    )
                if not 200 <= response.status_code < 300 and response.status_code not in accepted_statuses:
                    raise ApiError(
                        502,
                        "SOURCE_HTTP_ERROR",
                        f"Sumber merespons HTTP {response.status_code}; "
                        "isi respons disembunyikan untuk melindungi credential.",
                        response.status_code >= 500,
                    )
                data = bytearray()
                for part in response.iter_bytes(chunk_size=16384):
                    data.extend(part)
                    if len(data) > max_bytes:
                        raise ApiError(413, "SOURCE_RESPONSE_LIMIT", "Respons sumber melampaui batas 2 MB.")
                return bytes(data), response.status_code
    except httpx.HTTPError:
        raise ApiError(
            502,
            "SOURCE_CONNECTION_FAILED",
            "Koneksi sumber gagal atau timeout; periksa endpoint, TLS dan credential.",
            True,
        ) from None

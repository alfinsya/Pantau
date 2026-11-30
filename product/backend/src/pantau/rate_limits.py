"""Shared PostgreSQL fixed-window counters, independent of a request rollback."""

from datetime import datetime, timezone

from sqlalchemy import text

from pantau.auth import code_hash
from pantau.errors import ApiError


def consume(engine, key, limit, seconds):
    hashed = code_hash(key)
    blocked = False
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO login_limits(key_hash) VALUES(:k) ON CONFLICT DO NOTHING"), {"k": hashed}
        )
        row = (
            conn.execute(
                text("SELECT failures,window_start FROM login_limits WHERE key_hash=:k FOR UPDATE"),
                {"k": hashed},
            )
            .mappings()
            .one()
        )
        if (datetime.now(timezone.utc) - row["window_start"]).total_seconds() >= seconds:
            conn.execute(
                text("UPDATE login_limits SET failures=1,window_start=now() WHERE key_hash=:k"), {"k": hashed}
            )
        elif row["failures"] >= limit:
            blocked = True
        else:
            conn.execute(text("UPDATE login_limits SET failures=failures+1 WHERE key_hash=:k"), {"k": hashed})
    if blocked:
        raise ApiError(
            429, "RATE_LIMITED", "Batas permintaan tercapai; tunggu sebelum mencoba kembali.", True
        )

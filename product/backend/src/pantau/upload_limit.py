"""Bound total multipart bytes before parser spooling, including chunked uploads."""

import json
from uuid import uuid4


class UploadLimit:
    def __init__(self, app, max_bytes):
        self.app, self.max_bytes = app, max_bytes + 65536

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST" or "/imports" not in scope["path"]:
            return await self.app(scope, receive, send)
        chunks, size = [], 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            size += len(message.get("body", b""))
            if size > self.max_bytes:
                correlation = str(uuid4())
                body = json.dumps(
                    {
                        "code": "FILE_TOO_LARGE",
                        "message": "Unggahan melampaui batas ukuran.",
                        "retryable": False,
                        "correlation_id": correlation,
                    }
                ).encode()
                await send(
                    {
                        "type": "http.response.start",
                        "status": 413,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"cache-control", b"no-store"),
                            (b"x-correlation-id", correlation.encode()),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return
            chunks.append(message.get("body", b""))
            if not message.get("more_body", False):
                break
        delivered = False

        async def bounded_receive():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": b"".join(chunks), "more_body": False}
            return await receive()

        await self.app(scope, bounded_receive, send)

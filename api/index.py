"""Vercel ASGI entrypoint for the GeoLens Streamable HTTP MCP server."""
from __future__ import annotations

import os
from typing import Any

# Base64 image uploads must stay below Vercel's inbound request-size ceiling.
os.environ.setdefault("MAX_IMAGE_BYTES", str(3 * 1024 * 1024))

from geolens.server import mcp

_mcp_app = mcp.streamable_http_app()
_API_TOKEN = os.getenv("GEOLENS_API_TOKEN", "").strip()


class OptionalBearerAuth:
    """Protect the public MCP endpoint when GEOLENS_API_TOKEN is configured."""

    def __init__(self, app: Any, token: str) -> None:
        self.app = app
        self.token = token

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if self.token and scope.get("type") == "http":
            headers = {k.lower(): v for k, v in scope.get("headers", [])}
            supplied = headers.get(b"authorization", b"").decode("latin-1")
            if supplied != f"Bearer {self.token}":
                body = b'{"error":"Unauthorized"}'
                await send({
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode("ascii")),
                        (b"www-authenticate", b"Bearer"),
                    ],
                })
                await send({"type": "http.response.body", "body": body})
                return

        # Vercel may forward the function prefix (/api) into the ASGI app.
        path = scope.get("path", "")
        if path == "/api" or path.startswith("/api/"):
            scope = dict(scope)
            scope["path"] = path[4:] or "/"
            raw_path = scope.get("raw_path")
            if raw_path:
                scope["raw_path"] = raw_path[4:] or b"/"
        await self.app(scope, receive, send)


# Vercel's Python runtime discovers this ASGI app object.
app = OptionalBearerAuth(_mcp_app, _API_TOKEN)

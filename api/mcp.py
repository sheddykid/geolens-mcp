"""Vercel ASGI entrypoint with per-customer GeoLens API-key authentication."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
import uuid
from typing import Any

import requests

# Base64 image uploads must stay below Vercel's inbound request-size ceiling.
os.environ.setdefault("MAX_IMAGE_BYTES", str(3 * 1024 * 1024))

from geolens.server import mcp

_mcp_app = mcp.streamable_http_app()
_SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
# Use the legacy service_role JWT here: it is accepted by both the apikey and
# Authorization headers. Keep it server-side only; never use it in a browser.
_SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()


def _rpc(function_name: str, payload: dict[str, Any]) -> Any:
    """Call a restricted, service-role-only Supabase RPC."""
    if not _SUPABASE_URL or not _SUPABASE_SERVICE_KEY:
        raise RuntimeError("Supabase backend credentials are not configured")
    response = requests.post(
        f"{_SUPABASE_URL}/rest/v1/rpc/{function_name}",
        headers={
            "apikey": _SUPABASE_SERVICE_KEY,
            "Authorization": f"Bearer {_SUPABASE_SERVICE_KEY}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=8,
    )
    response.raise_for_status()
    return response.json()


def _response(status: int, message: str, extra_headers: list[tuple[bytes, bytes]] | None = None):
    body = json.dumps({"error": message}).encode("utf-8")
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
        (b"cache-control", b"no-store"),
    ]
    if extra_headers:
        headers.extend(extra_headers)
    return [
        {"type": "http.response.start", "status": status, "headers": headers},
        {"type": "http.response.body", "body": body},
    ]


class CustomerAPIKeyAuth:
    """Authenticate each MCP HTTP request and enforce shared per-key quotas."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        if not _SUPABASE_URL or not _SUPABASE_SERVICE_KEY:
            for message in _response(503, "GeoLens authentication is not configured"):
                await send(message)
            return

        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        authorization = headers.get(b"authorization", b"").decode("latin-1")
        scheme, _, bearer = authorization.partition(" ")
        challenge = b'Bearer resource_metadata="https://geolens-mcp.vercel.app/.well-known/oauth-protected-resource/api/mcp"'
        if scheme.lower() != "bearer" or not bearer.strip():
            for message in _response(401, "A GeoLens API key or OAuth access token is required", [(b"www-authenticate", challenge)]):
                await send(message)
            return

        credential = bearer.strip()
        api_key_id = None
        oauth_user_id = None
        try:
            key_hash = hashlib.sha256(credential.encode("utf-8")).hexdigest()
            auth_rows = await asyncio.to_thread(_rpc, "geolens_authenticate_api_key", {"p_key_hash": key_hash})
            if isinstance(auth_rows, list) and auth_rows:
                key_record = auth_rows[0]
                api_key_id = key_record["api_key_id"]
                limits = await asyncio.to_thread(_rpc, "geolens_check_api_key_limits", {
                    "p_api_key_id": api_key_id,
                    "p_requests_per_minute": int(key_record["requests_per_minute"]),
                    "p_requests_per_day": int(key_record["requests_per_day"]),
                })
                if not isinstance(limits, list) or not limits or not limits[0].get("allowed"):
                    for message in _response(429, "GeoLens API rate limit exceeded", [(b"retry-after", b"60")]):
                        await send(message)
                    return
            else:
                # Validate OAuth tokens with Supabase Auth; never trust decoded, unsigned claims.
                publishable_key = os.getenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_PoRazFv6RBZoN5ZSYOo5PA_aUsoIj4i")
                def validate_oauth_token():
                    response = requests.get(
                        f"{_SUPABASE_URL}/auth/v1/user",
                        headers={"apikey": publishable_key, "Authorization": f"Bearer {credential}"},
                        timeout=8,
                    )
                    if response.status_code == 401:
                        return None
                    response.raise_for_status()
                    user = response.json()
                    return user if isinstance(user, dict) and user.get("id") else None
                oauth_user = await asyncio.to_thread(validate_oauth_token)
                if not oauth_user:
                    for message in _response(401, "Invalid or expired GeoLens OAuth access token", [(b"www-authenticate", challenge)]):
                        await send(message)
                    return
                oauth_user_id = oauth_user["id"]
                limits = await asyncio.to_thread(_rpc, "geolens_check_oauth_user_limits", {
                    "p_user_id": oauth_user_id,
                    "p_requests_per_minute": 10,
                    "p_requests_per_day": 500,
                })
                if not isinstance(limits, list) or not limits or not limits[0].get("allowed"):
                    for message in _response(429, "GeoLens OAuth account rate limit exceeded", [(b"retry-after", b"60")]):
                        await send(message)
                    return
        except requests.RequestException:
            for message in _response(503, "GeoLens authentication service is temporarily unavailable"):
                await send(message)
            return
        except Exception:
            # Fail closed if either authentication backend is unavailable.
            for message in _response(503, "GeoLens authentication service is temporarily unavailable"):
                await send(message)
            return

        request_id = str(uuid.uuid4())
        started = time.monotonic()
        response_status = 500

        async def tracked_send(message: dict) -> None:
            nonlocal response_status
            if message.get("type") == "http.response.start":
                response_status = int(message.get("status", 500))
            await send(message)

        # Vercel may forward the function prefix (/api) into the ASGI app.
        path = scope.get("path", "")
        if path == "/api" or path.startswith("/api/"):
            scope = dict(scope)
            scope["path"] = path[4:] or "/"
            raw_path = scope.get("raw_path")
            if raw_path:
                scope["raw_path"] = raw_path[4:] or b"/"

        try:
            # Streamable HTTP permits clients to open an optional GET SSE stream.
            # Vercel Functions cannot keep that stream open indefinitely; return
            # 405 so clients use the supported request/response POST transport.
            if scope.get("method", "GET").upper() == "GET":
                for message in _response(
                    405,
                    "GET-based SSE streams are not supported; send MCP requests using POST.",
                    [(b"allow", b"POST, DELETE, OPTIONS")],
                ):
                    await tracked_send(message)
                return

            await self.app(scope, receive, tracked_send)
        finally:
            duration_ms = max(0, int((time.monotonic() - started) * 1000))
            outcome = "success" if response_status < 400 else "error"
            try:
                if oauth_user_id:
                    await asyncio.to_thread(_rpc, "geolens_record_oauth_usage", {
                        "p_user_id": oauth_user_id,
                        "p_tool_name": "mcp_http_request",
                        "p_outcome": outcome,
                        "p_duration_ms": duration_ms,
                        "p_request_id": request_id,
                    })
                else:
                    await asyncio.to_thread(_rpc, "geolens_record_usage", {
                        "p_api_key_id": api_key_id,
                        "p_tool_name": "mcp_http_request",
                        "p_outcome": outcome,
                        "p_duration_ms": duration_ms,
                        "p_input_bytes": None,
                        "p_request_id": request_id,
                    })
            except Exception:
                # Usage telemetry is best-effort; authentication and quotas remain enforced.
                pass


# Per-customer API keys are mandatory. No shared fallback token is accepted.
app = CustomerAPIKeyAuth(_mcp_app)

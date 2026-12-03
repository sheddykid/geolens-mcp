"""Administrator-only customer API-key management endpoint."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import secrets
import time
import uuid
from datetime import datetime, timezone
from typing import Any

import requests

_SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
# Legacy service_role JWT remains server-side only. Migrate to sb_secret_* before
# Supabase's announced early-2027 deprecation window.
_SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
_MAX_BODY_BYTES = 8192


def _rpc(function_name: str, payload: dict[str, Any]) -> Any:
    if not _SUPABASE_URL or not _SUPABASE_SERVICE_KEY:
        raise RuntimeError("Authentication backend is not configured")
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


async def _read_body(receive: Any, headers: dict[bytes, bytes]) -> bytes:
    declared = headers.get(b"content-length")
    if declared:
        try:
            if int(declared) > _MAX_BODY_BYTES:
                raise ValueError("Request body is too large")
        except ValueError as exc:
            if str(exc) == "Request body is too large":
                raise
            raise ValueError("Invalid Content-Length") from exc

    chunks: list[bytes] = []
    total = 0
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            raise ValueError("Client disconnected before request completed")
        if message["type"] != "http.request":
            continue
        chunk = message.get("body", b"")
        total += len(chunk)
        if total > _MAX_BODY_BYTES:
            raise ValueError("Request body is too large")
        chunks.append(chunk)
        if not message.get("more_body", False):
            return b"".join(chunks)


async def _send(send: Any, status: int, payload: dict[str, Any]) -> None:
    body = json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8")
    headers = [
        (b"content-type", b"application/json; charset=utf-8"),
        (b"content-length", str(len(body)).encode("ascii")),
        (b"cache-control", b"no-store, max-age=0"),
        (b"pragma", b"no-cache"),
        (b"x-content-type-options", b"nosniff"),
    ]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


def _expiry(value: Any) -> str | None:
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise ValueError("expires_at must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("expires_at must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("expires_at must include a timezone, such as Z")
    if parsed.astimezone(timezone.utc) <= datetime.now(timezone.utc):
        raise ValueError("expires_at must be in the future")
    return parsed.isoformat()


async def _record_usage(api_key_id: str, action: str, started: float) -> None:
    try:
        await asyncio.to_thread(
            _rpc,
            "geolens_record_usage",
            {
                "p_api_key_id": api_key_id,
                "p_tool_name": f"admin_{action}",
                "p_outcome": "success",
                "p_duration_ms": max(0, int((time.monotonic() - started) * 1000)),
                "p_input_bytes": None,
                "p_request_id": str(uuid.uuid4()),
            },
        )
    except Exception:
        # Admin action result must not be hidden by best-effort telemetry failure.
        pass


async def app(scope: dict, receive: Any, send: Any) -> None:
    if scope.get("type") != "http":
        await _send(send, 404, {"error": "Not found"})
        return

    method = scope.get("method", "GET").upper()
    path = scope.get("path", "").rstrip("/") or "/"
    if path not in ("/api/admin", "/admin", "/"):
        await _send(send, 404, {"error": "Not found"})
        return
    if method not in ("GET", "POST", "DELETE"):
        await _send(send, 405, {"error": "Method not allowed"})
        return

    if not _SUPABASE_URL or not _SUPABASE_SERVICE_KEY:
        await _send(send, 503, {"error": "GeoLens authentication is not configured"})
        return

    headers = {key.lower(): value for key, value in scope.get("headers", [])}
    authorization = headers.get(b"authorization", b"").decode("latin-1")
    scheme, _, raw_key = authorization.partition(" ")
    if scheme.lower() != "bearer" or not raw_key.strip():
        await _send(send, 401, {"error": "A valid GeoLens administrator API key is required"})
        return

    started = time.monotonic()
    try:
        key_hash = hashlib.sha256(raw_key.strip().encode("utf-8")).hexdigest()
        auth_rows = await asyncio.to_thread(
            _rpc, "geolens_authenticate_api_key", {"p_key_hash": key_hash}
        )
        if not isinstance(auth_rows, list) or not auth_rows:
            await _send(send, 401, {"error": "Invalid, expired, or revoked API key"})
            return
        actor = auth_rows[0]
        if actor.get("plan") != "admin":
            await _send(send, 403, {"error": "Administrator access required"})
            return

        actor_id = str(actor["api_key_id"])
        limits = await asyncio.to_thread(
            _rpc,
            "geolens_check_api_key_limits",
            {
                "p_api_key_id": actor_id,
                "p_requests_per_minute": int(actor["requests_per_minute"]),
                "p_requests_per_day": int(actor["requests_per_day"]),
            },
        )
        if not isinstance(limits, list) or not limits or not limits[0].get("allowed"):
            await _send(send, 429, {"error": "GeoLens API rate limit exceeded", "retry_after_seconds": 60})
            return

        if method == "GET":
            rows = await asyncio.to_thread(
                _rpc, "geolens_admin_list_api_keys", {"p_actor_api_key_id": actor_id}
            )
            await _send(send, 200, {"keys": rows if isinstance(rows, list) else []})
            await _record_usage(actor_id, "list_keys", started)
            return

        try:
            raw_body = await _read_body(receive, headers)
            if not raw_body:
                raise ValueError("A JSON request body is required")
            if b"application/json" not in headers.get(b"content-type", b"").lower():
                raise ValueError("Content-Type must be application/json")
            body = json.loads(raw_body)
            if not isinstance(body, dict):
                raise ValueError("JSON body must be an object")
        except (ValueError, json.JSONDecodeError) as exc:
            await _send(send, 400, {"error": str(exc)})
            return

        if method == "POST":
            owner_label = body.get("owner_label")
            if not isinstance(owner_label, str) or not owner_label.strip() or len(owner_label.strip()) > 100:
                await _send(send, 400, {"error": "owner_label must be 1-100 characters"})
                return
            plan = body.get("plan", "free")
            defaults = {"free": (10, 500), "pro": (60, 10000)}
            if not isinstance(plan, str) or plan not in defaults:
                await _send(send, 400, {"error": "plan must be free or pro"})
                return
            try:
                rpm = int(body.get("requests_per_minute", defaults[plan][0]))
                rpd = int(body.get("requests_per_day", defaults[plan][1]))
                expires_at = _expiry(body.get("expires_at"))
                if not (1 <= rpm <= 600) or not (1 <= rpd <= 100000):
                    raise ValueError("Limits must be 1-600 requests/minute and 1-100000 requests/day")
            except (TypeError, ValueError) as exc:
                await _send(send, 400, {"error": str(exc)})
                return

            customer_key = "gl_live_" + secrets.token_urlsafe(32)
            key_prefix = customer_key[:16]
            metadata = await asyncio.to_thread(
                _rpc,
                "geolens_admin_create_api_key",
                {
                    "p_actor_api_key_id": actor_id,
                    "p_key_hash": hashlib.sha256(customer_key.encode("utf-8")).hexdigest(),
                    "p_key_prefix": key_prefix,
                    "p_owner_label": owner_label.strip(),
                    "p_plan": plan,
                    "p_requests_per_minute": rpm,
                    "p_requests_per_day": rpd,
                    "p_expires_at": expires_at,
                },
            )
            await _send(
                send,
                201,
                {
                    "key": customer_key,
                    "warning": "This key is shown only once. Copy it now and store it securely.",
                    "customer": metadata,
                },
            )
            await _record_usage(actor_id, "create_key", started)
            return

        target_id = body.get("key_id")
        try:
            target_id = str(uuid.UUID(str(target_id)))
        except (ValueError, TypeError, AttributeError):
            await _send(send, 400, {"error": "key_id must be a valid UUID"})
            return
        result = await asyncio.to_thread(
            _rpc,
            "geolens_admin_revoke_api_key",
            {"p_actor_api_key_id": actor_id, "p_target_api_key_id": target_id},
        )
        await _send(send, 200 if result.get("revoked") else 404, result)
        if result.get("revoked"):
            await _record_usage(actor_id, "revoke_key", started)

    except requests.RequestException:
        await _send(send, 503, {"error": "GeoLens authentication service is temporarily unavailable"})
    except Exception:
        # Do not leak database errors, credentials, SQL, or request payloads.
        await _send(send, 503, {"error": "GeoLens administrator service is temporarily unavailable"})

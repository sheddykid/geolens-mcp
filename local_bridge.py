"""Local stdio bridge for GeoLens image tools.

Reads image files on the user's computer, base64-encodes them, and forwards
the request to the hosted GeoLens Streamable HTTP MCP endpoint.
"""
from __future__ import annotations

import base64
import json
import os
from datetime import timedelta
from pathlib import Path
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from mcp.server.fastmcp import FastMCP

REMOTE_URL = os.getenv("GEOLENS_MCP_URL", "https://geolens-mcp.vercel.app/api/mcp")
API_TOKEN = os.getenv("GEOLENS_API_KEY") or os.getenv("GEOLENS_API_TOKEN", "")
MAX_IMAGE_BYTES = int(os.getenv("GEOLENS_LOCAL_MAX_IMAGE_BYTES", str(3 * 1024 * 1024)))

bridge = FastMCP("GeoLens Local Image Bridge")


def _read_image_as_base64(image_path: str) -> str:
    if not API_TOKEN:
        raise RuntimeError(
            "Set GEOLENS_API_KEY in the local MCP server environment. "
            "Do not paste the key into chat or a workflow."
        )
    path = Path(image_path).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"Image file not found: {path}")
    size = path.stat().st_size
    if size <= 0:
        raise ValueError("Image file is empty")
    if size > MAX_IMAGE_BYTES:
        raise ValueError(
            f"Image is {size:,} bytes; local bridge limit is {MAX_IMAGE_BYTES:,} bytes. "
            "Resize or compress the image and retry."
        )
    suffix = path.suffix.lower()
    if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff"}:
        raise ValueError(f"Unsupported image extension: {suffix or '(none)'}")
    return base64.b64encode(path.read_bytes()).decode("ascii")


async def _call_remote(tool_name: str, arguments: dict[str, Any]) -> Any:
    headers = {"Authorization": f"Bearer {API_TOKEN}"}
    async with streamablehttp_client(
        REMOTE_URL,
        headers=headers,
        timeout=timedelta(seconds=30),
        sse_read_timeout=timedelta(seconds=60),
    ) as (read_stream, write_stream, _get_session_id):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            result = await session.call_tool(tool_name, arguments=arguments)
            structured = getattr(result, "structuredContent", None)
            if structured is not None:
                return structured
            texts = [
                item.text for item in (getattr(result, "content", None) or [])
                if getattr(item, "type", None) == "text"
            ]
            if texts:
                parsed = []
                for item in texts:
                    try:
                        parsed.append(json.loads(item))
                    except json.JSONDecodeError:
                        parsed.append(item)
                return parsed[0] if len(parsed) == 1 else parsed
            return result.model_dump(mode="json")


@bridge.tool()
async def extract_image_metadata_from_file(image_path: str) -> Any:
    """Extract dimensions, camera metadata and embedded GPS from a local image file path."""
    image_base64 = _read_image_as_base64(image_path)
    return await _call_remote("extract_image_metadata", {"image_base64": image_base64})


@bridge.tool()
async def identify_landmarks_from_file(
    image_path: str,
    additional_context: str = "",
) -> Any:
    """Analyse a local image file for visible landmarks and broad location clues using GeoLens."""
    image_base64 = _read_image_as_base64(image_path)
    return await _call_remote(
        "identify_landmarks",
        {"image_base64": image_base64, "additional_context": additional_context},
    )


@bridge.tool()
async def locate_image_from_file(
    image_path: str,
    context: str = "",
    max_candidates: int = 5,
) -> Any:
    """Run GeoLens end-to-end geolocation analysis on a local image file."""
    image_base64 = _read_image_as_base64(image_path)
    return await _call_remote(
        "locate_image",
        {
            "image_base64": image_base64,
            "context": context,
            "max_candidates": max_candidates,
        },
    )


if __name__ == "__main__":
    bridge.run(transport="stdio")

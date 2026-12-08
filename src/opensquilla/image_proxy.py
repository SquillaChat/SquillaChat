"""Image generation / editing proxy (OpenAI Compatible only) with local persistence."""

from __future__ import annotations

import base64
import binascii
import json
import secrets
import time
from pathlib import Path
from typing import Optional

import httpx

from .config import SETTINGS
from .db import now_iso


def _image_headers(channel: dict) -> dict[str, str]:
    headers: dict[str, str] = {}
    try:
        extra = json.loads(channel.get("extra_headers_json") or "{}")
        if isinstance(extra, dict):
            headers.update({str(k): str(v) for k, v in extra.items()})
    except (json.JSONDecodeError, TypeError):
        pass
    headers["Authorization"] = f"Bearer {channel.get('api_key') or ''}"
    return headers


def _save_image_bytes(data: bytes, ext: str = "png") -> str:
    settings = SETTINGS
    day = now_iso()[:10]
    out_dir = settings.media_dir / day
    out_dir.mkdir(parents=True, exist_ok=True)
    name = f"{secrets.token_hex(10)}.{ext}"
    (out_dir / name).write_bytes(data)
    return f"{day}/{name}"


def _decode_b64_to_file(b64: str) -> str:
    raw = base64.b64decode(b64)
    ext = "png"
    if raw[:3] == b"\xff\xd8\xff":
        ext = "jpg"
    elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        ext = "webp"
    elif raw[:6] in (b"GIF87a", b"GIF89a"):
        ext = "gif"
    return _save_image_bytes(raw, ext)


async def _download_to_file(client: httpx.AsyncClient, url: str, headers: dict) -> str:
    resp = await client.get(url, headers=headers)
    resp.raise_for_status()
    ctype = (resp.headers.get("content-type") or "image/png").split(";")[0]
    ext = {"image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}.get(ctype, "png")
    return _save_image_bytes(resp.content, ext)


OPTIONAL_FIELDS = ("quality", "style", "response_format", "size", "n", "model")


def _clean_params(params: dict) -> dict:
    """Drop empty optional fields so strict third-party validators don't reject them."""
    out = {}
    for k, v in params.items():
        if v is None or v == "":
            continue
        out[k] = v
    return out


async def run_image_task(channel: dict, mode: str, model: str, prompt: str,
                         params: dict, image_bytes: Optional[bytes] = None,
                         image_name: str = "image.png", mask_bytes: Optional[bytes] = None,
                         mask_name: str = "mask.png") -> dict:
    """Execute an image task and return a task record dict (also persisted by caller/routes)."""
    base = channel["base_url"].rstrip("/")
    headers = _image_headers(channel)
    start = time.perf_counter()
    saved: list[str] = []
    raw_error = ""
    status = "success"
    http_status: Optional[int] = None
    raw_response_json: dict = {}
    try:
        if mode == "edits":
            url = f"{base}/v1/images/edits"
            files = {"image": (image_name, image_bytes or b"", "application/octet-stream")}
            if mask_bytes:
                files["mask"] = (mask_name, mask_bytes, "application/octet-stream")
            data = {"prompt": prompt, "model": model}
            data.update({k: str(v) for k, v in _clean_params(params).items() if k != "model"})
            async with httpx.AsyncClient(timeout=600.0) as client:
                resp = await client.post(url, headers=headers, data=data, files=files)
        else:
            url = f"{base}/v1/images/generations"
            payload = {"prompt": prompt, "model": model}
            payload.update(_clean_params(params))
            payload.pop("model", None)
            payload = {"model": model, **{k: v for k, v in payload.items()}}
            async with httpx.AsyncClient(timeout=600.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
        http_status = resp.status_code
        body_text = resp.text
        if resp.status_code >= 400:
            status = "error"
            raw_error = f"HTTP {resp.status_code}: {body_text[:8000]}"
        else:
            try:
                raw_response_json = resp.json()
            except ValueError:
                raw_response_json = {"raw": body_text[:4000]}
            data_items = raw_response_json.get("data") or []
            async with httpx.AsyncClient(timeout=120.0, follow_redirects=True) as dl:
                for item in data_items:
                    if isinstance(item, dict) and item.get("b64_json"):
                        try:
                            saved.append(_decode_b64_to_file(item["b64_json"]))
                        except (binascii.Error, ValueError):
                            saved.append("")
                    elif isinstance(item, dict) and item.get("url"):
                        try:
                            saved.append(await _download_to_file(dl, item["url"], headers))
                        except httpx.HTTPError:
                            saved.append("")
            if not saved:
                status = "error"
                raw_error = "response contained no images: " + body_text[:2000]
    except httpx.TimeoutException:
        status = "error"
        raw_error = "request timeout"
    except httpx.HTTPError as exc:
        status = "error"
        raw_error = f"{type(exc).__name__}: {exc}"
    latency_ms = int((time.perf_counter() - start) * 1000)
    return {
        "mode": mode,
        "model": model,
        "prompt": prompt,
        "params_json": json.dumps(params),
        "result_images_json": json.dumps(saved),
        "status": status,
        "latency_ms": latency_ms,
        "raw_error": raw_error,
        "http_status": http_status,
        "raw_response": raw_response_json,
        "created_at": now_iso(),
    }

"""Upstream protocol adapters: probe (GET /models) and chat / image proxies."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx

STATUS_UP = "UP"
STATUS_AUTH_ERROR = "AUTH_ERROR"
STATUS_NOT_FOUND = "NOT_FOUND"
STATUS_RATE_LIMITED = "RATE_LIMITED"
STATUS_SERVER_ERROR = "SERVER_ERROR"
STATUS_TIMEOUT = "TIMEOUT"
STATUS_NETWORK_ERROR = "NETWORK_ERROR"


def normalize_base_url(url: str) -> str:
    """Strip trailing slash; keep scheme+host only (version prefix added per endpoint)."""
    url = (url or "").strip().rstrip("/")
    parsed = httpx.URL(url)
    return f"{parsed.scheme}://{parsed.host}" + (f":{parsed.port}" if parsed.port else "")


@dataclass
class ProbeResult:
    status: str
    http_status: Optional[int] = None
    latency_ms: Optional[int] = None
    model_count: Optional[int] = None
    model_ids: list[str] = field(default_factory=list)
    raw_error: str = ""


def _classify(status_code: int) -> str:
    if 200 <= status_code < 300:
        return STATUS_UP
    if status_code in (401, 403):
        return STATUS_AUTH_ERROR
    if status_code == 404:
        return STATUS_NOT_FOUND
    if status_code == 429:
        return STATUS_RATE_LIMITED
    if 500 <= status_code < 600:
        return STATUS_SERVER_ERROR
    return STATUS_NETWORK_ERROR


def _parse_model_ids(payload: Any) -> list[str]:
    try:
        data = payload.get("data") if isinstance(payload, dict) else None
        if isinstance(data, list):
            ids = []
            for item in data:
                if isinstance(item, dict) and isinstance(item.get("id"), str):
                    ids.append(item["id"])
            return ids
    except Exception:
        pass
    return []


def build_probe_headers(channel: dict) -> dict[str, str]:
    headers: dict[str, str] = {"User-Agent": "SquillaChat/1.0 (+health-probe)"}
    try:
        extra = json.loads(channel.get("extra_headers_json") or "{}")
        if isinstance(extra, dict):
            headers.update({str(k): str(v) for k, v in extra.items()})
    except (json.JSONDecodeError, TypeError):
        pass
    api_key = channel.get("api_key") or ""
    if channel["protocol"] == "anthropic":
        if api_key:
            headers["x-api-key"] = api_key
        headers["anthropic-version"] = (
            channel.get("anthropic_version") or "2023-06-01"
        )
    else:
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
    return headers


async def probe_models(channel: dict, timeout_sec: float = 10.0) -> ProbeResult:
    """Zero-cost probe: only GET {base_url}/models is called."""
    base = normalize_base_url(channel["base_url"])
    url = f"{base}/v1/models"
    headers = build_probe_headers(channel)
    start = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=timeout_sec, follow_redirects=True) as client:
            resp = await client.get(url, headers=headers)
    except httpx.TimeoutException:
        elapsed = int((time.perf_counter() - start) * 1000)
        return ProbeResult(status=STATUS_TIMEOUT, latency_ms=elapsed, raw_error=f"timeout after {timeout_sec}s: GET {url}")
    except httpx.HTTPError as exc:
        elapsed = int((time.perf_counter() - start) * 1000)
        return ProbeResult(status=STATUS_NETWORK_ERROR, latency_ms=elapsed, raw_error=f"{type(exc).__name__}: {exc}")
    elapsed = int((time.perf_counter() - start) * 1000)
    status = _classify(resp.status_code)
    model_ids: list[str] = []
    if status == STATUS_UP:
        try:
            payload = resp.json()
        except ValueError:
            status = STATUS_SERVER_ERROR
            return ProbeResult(
                status=status,
                http_status=resp.status_code,
                latency_ms=elapsed,
                raw_error="2xx but body is not valid JSON",
            )
        model_ids = _parse_model_ids(payload)
    raw_error = "" if status == STATUS_UP else f"HTTP {resp.status_code}: {resp.text[:2000]}"
    return ProbeResult(
        status=status,
        http_status=resp.status_code,
        latency_ms=elapsed,
        model_count=len(model_ids),
        model_ids=model_ids,
        raw_error=raw_error,
    )

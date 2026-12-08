"""Probe service: run health checks (manual batch & scheduled), persist history."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

from .config import SETTINGS
from .db import now_iso
from .probe import probe_models


class ProbeService:
    def __init__(self, conn_factory):
        # conn_factory: async callable returning aiosqlite.Connection context
        self._conn = conn_factory
        self._last_scheduled: dict[int, str] = {}

    async def _load_channels(self, conn, channel_ids: list[int] | None = None, poll_only: bool = False):
        sql = "SELECT * FROM channels WHERE enabled = 1"
        params: list = []
        if channel_ids:
            sql += f" AND id IN ({','.join('?' * len(channel_ids))})"
            params = list(channel_ids)
        if poll_only:
            sql += " AND poll_enabled = 1"
        cur = await conn.execute(sql + " ORDER BY id", params)
        rows = await cur.fetchall()
        cols = [d[0] for d in cur.description]
        out = []
        for row in rows:
            ch = dict(zip(cols, row))
            ch["api_key"] = None  # filled later
            out.append(ch)
        return out

    async def _decrypt_keys(self, channels: list[dict]) -> list[dict]:
        from .crypto import decrypt_secret

        for ch in channels:
            ch["api_key"] = decrypt_secret(ch.get("api_key_enc") or "")
        return channels

    async def probe_channel(self, channel: dict, trigger: str, timeout: float | None = None) -> dict:
        timeout = timeout or SETTINGS.probe_timeout_sec
        result = await probe_models(channel, timeout_sec=timeout)
        # watched-model hit rate
        missing: list[str] = []
        try:
            watched = json.loads(channel.get("watched_models_json") or "[]")
        except json.JSONDecodeError:
            watched = []
        if watched and result.status == "UP":
            available = set(result.model_ids)
            missing = [m for m in watched if m not in available]
        record = {
            "channel_id": channel["id"],
            "trigger_type": trigger,
            "status": result.status,
            "http_status": result.http_status,
            "latency_ms": result.latency_ms,
            "model_count": result.model_count,
            "missing_models_json": json.dumps(missing),
            "raw_error": result.raw_error[:8000],
            "checked_at": now_iso(),
        }
        async with self._conn() as conn:
            await conn.execute(
                "INSERT INTO health_checks (channel_id, trigger_type, status, http_status, latency_ms,"
                " model_count, missing_models_json, raw_error, checked_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    record["channel_id"], record["trigger_type"], record["status"], record["http_status"],
                    record["latency_ms"], record["model_count"], record["missing_models_json"],
                    record["raw_error"], record["checked_at"],
                ),
            )
            await conn.commit()
        record["missing_models"] = missing
        return record

    async def run_batch(self, channel_ids: list[int] | None = None, concurrency: int | None = None,
                        timeout: float | None = None) -> list[dict]:
        concurrency = concurrency or SETTINGS.probe_concurrency
        async with self._conn() as conn:
            channels = await self._load_channels(conn, channel_ids)
        await self._decrypt_keys(channels)
        sem = asyncio.Semaphore(max(1, min(concurrency, 50)))

        async def _one(ch: dict) -> dict:
            async with sem:
                return await self.probe_channel(ch, "manual", timeout)

        results = await asyncio.gather(*[_one(ch) for ch in channels])
        return list(results)

    async def run_scheduled_poll(self) -> list[dict]:
        async with self._conn() as conn:
            channels = await self._load_channels(conn, poll_only=True)
            if not channels:
                return []
            # determine last scheduled check per channel
            last: dict[int, str | None] = {}
            for ch in channels:
                cur = await conn.execute(
                    "SELECT checked_at FROM health_checks WHERE channel_id=? AND trigger_type='scheduled'"
                    " ORDER BY checked_at DESC LIMIT 1", (ch["id"],))
                row = await cur.fetchone()
                last[ch["id"]] = row[0] if row else None
        due: list[dict] = []
        now = datetime.now(timezone.utc)
        for ch in channels:
            interval = ch.get("poll_interval_sec") or SETTINGS.default_poll_interval_sec
            prev = last.get(ch["id"])
            if prev is None:
                due.append(ch)
                continue
            try:
                then = datetime.fromisoformat(prev)
                if then.tzinfo is None:
                    then = then.replace(tzinfo=timezone.utc)
                if (now - then).total_seconds() >= interval:
                    due.append(ch)
            except ValueError:
                due.append(ch)
        await self._decrypt_keys(due)
        sem = asyncio.Semaphore(SETTINGS.probe_concurrency)

        async def _one(ch: dict) -> dict:
            async with sem:
                return await self.probe_channel(ch, "scheduled")

        results = await asyncio.gather(*[_one(ch) for ch in due])
        return list(results)

    async def cleanup_history(self) -> int:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=SETTINGS.history_retention_days)).isoformat(
            timespec="seconds")
        async with self._conn() as conn:
            cur = await conn.execute("DELETE FROM health_checks WHERE checked_at < ?", (cutoff,))
            await conn.commit()
            return cur.rowcount

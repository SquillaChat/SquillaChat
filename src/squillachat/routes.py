"""HTTP API routes for SquillaChat."""

from __future__ import annotations

import json
import pathlib
import shutil
import uuid
from typing import Optional

from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.routing import Route

from .config import SETTINGS
from .db import now_iso
from .probe_service import ProbeService

UPLOAD_DIR = SETTINGS.data_dir / "uploads"


async def get_conn():
    import aiosqlite

    conn = await aiosqlite.connect(SETTINGS.db_path)
    conn.row_factory = None
    return conn


class ConnCtx:
    async def __aenter__(self):
        import aiosqlite

        self._conn = await aiosqlite.connect(SETTINGS.db_path)
        return self._conn

    async def __aexit__(self, *exc):
        await self._conn.close()
        return False


def conn_factory():
    return ConnCtx()


probe_service = ProbeService(conn_factory)


def err(status: int, message: str, **extra):
    return JSONResponse({"error": message, **extra}, status_code=status)


def _row_to_dict(cur, row) -> dict:
    return dict(zip([d[0] for d in cur.description], row))


async def fetch_one(conn, sql: str, params=()) -> Optional[dict]:
    cur = await conn.execute(sql, params)
    row = await cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


async def fetch_all(conn, sql: str, params=()) -> list[dict]:
    cur = await conn.execute(sql, params)
    rows = await cur.fetchall()
    return [_row_to_dict(cur, r) for r in rows]


def _public_channel(ch: dict) -> dict:
    ch = dict(ch)
    ch.pop("api_key_enc", None)
    ch["has_api_key"] = True  # key presence never exposed in listing
    try:
        ch["watched_models"] = json.loads(ch.pop("watched_models_json") or "[]")
    except json.JSONDecodeError:
        ch["watched_models"] = []
        ch.pop("watched_models_json", None)
    ch.pop("watched_models_json", None)
    try:
        ch["extra_headers"] = json.loads(ch.pop("extra_headers_json") or "{}")
    except json.JSONDecodeError:
        ch["extra_headers"] = {}
        ch.pop("extra_headers_json", None)
    return ch


async def list_channels(request: Request):
    async with conn_factory() as conn:
        rows = await fetch_all(conn, "SELECT * FROM channels ORDER BY id")
    return JSONResponse([_public_channel(r) for r in rows])


async def create_channel(request: Request):
    body = await request.json()
    name = (body.get("name") or "").strip()
    base_url = (body.get("base_url") or "").strip().rstrip("/")
    protocol = body.get("protocol") or "openai"
    if not name:
        return err(400, "name is required")
    if protocol not in ("openai", "anthropic"):
        return err(400, "protocol must be openai or anthropic")
    if not base_url:
        return err(400, "base_url is required")
    from .crypto import encrypt_secret

    now = now_iso()
    async with conn_factory() as conn:
        cur = await conn.execute(
            "INSERT INTO channels (name, protocol, base_url, api_key_enc, extra_headers_json,"
            " anthropic_version, watched_models_json, enabled, poll_enabled, poll_interval_sec, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                name, protocol, base_url,
                encrypt_secret(body.get("api_key") or ""),
                json.dumps(body.get("extra_headers") or {}),
                (body.get("anthropic_version") or "2023-06-01"),
                json.dumps(body.get("watched_models") or []),
                1 if body.get("enabled", True) else 0,
                1 if body.get("poll_enabled") else 0,
                int(body.get("poll_interval_sec") or SETTINGS.default_poll_interval_sec),
                now, now,
            ),
        )
        await conn.commit()
        ch = await fetch_one(conn, "SELECT * FROM channels WHERE id=?", (cur.lastrowid,))
    return JSONResponse(_public_channel(ch), status_code=201)


async def get_channel(request: Request):
    cid = int(request.path_params["cid"])
    async with conn_factory() as conn:
        ch = await fetch_one(conn, "SELECT * FROM channels WHERE id=?", (cid,))
    if not ch:
        return err(404, "channel not found")
    ch = _public_channel(ch)
    ch["api_key_masked"] = "sk-..." if ch.get("has_api_key") else ""
    return JSONResponse(ch)


async def update_channel(request: Request):
    cid = int(request.path_params["cid"])
    body = await request.json()
    from .crypto import encrypt_secret

    fields, params = [], []
    mapping = {
        "name": "name",
        "protocol": "protocol",
        "base_url": "base_url",
        "anthropic_version": "anthropic_version",
    }
    for key, col in mapping.items():
        if key in body:
            fields.append(f"{col}=?")
            params.append(body[key])
    if "api_key" in body and body["api_key"] is not None:
        fields.append("api_key_enc=?")
        params.append(encrypt_secret(body["api_key"]))
    if "extra_headers" in body:
        fields.append("extra_headers_json=?")
        params.append(json.dumps(body["extra_headers"] or {}))
    if "watched_models" in body:
        fields.append("watched_models_json=?")
        params.append(json.dumps(body["watched_models"] or []))
    if "enabled" in body:
        fields.append("enabled=?")
        params.append(1 if body["enabled"] else 0)
    if "poll_enabled" in body:
        fields.append("poll_enabled=?")
        params.append(1 if body["poll_enabled"] else 0)
    if "poll_interval_sec" in body:
        fields.append("poll_interval_sec=?")
        params.append(int(body["poll_interval_sec"]))
    if not fields:
        return err(400, "no updatable fields")
    fields.append("updated_at=?")
    params.append(now_iso())
    params.append(cid)
    async with conn_factory() as conn:
        cur = await conn.execute(f"UPDATE channels SET {', '.join(fields)} WHERE id=?", params)
        await conn.commit()
        if cur.rowcount == 0:
            return err(404, "channel not found")
        ch = await fetch_one(conn, "SELECT * FROM channels WHERE id=?", (cid,))
    return JSONResponse(_public_channel(ch))


async def delete_channel(request: Request):
    cid = int(request.path_params["cid"])
    async with conn_factory() as conn:
        cur = await conn.execute("DELETE FROM channels WHERE id=?", (cid,))
        await conn.commit()
        if cur.rowcount == 0:
            return err(404, "channel not found")
    return JSONResponse({"deleted": cid})


# ---------------- probe endpoints ----------------

async def probe_channels(request: Request):
    body = {}
    try:
        body = await request.json()
    except Exception:
        pass
    channel_ids = body.get("channel_ids") or None
    concurrency = body.get("concurrency") or SETTINGS.probe_concurrency
    timeout = body.get("timeout_sec") or SETTINGS.probe_timeout_sec
    results = await probe_service.run_batch(channel_ids, concurrency, timeout)
    return JSONResponse(results)


async def channel_models(request: Request):
    """Fetch live model list for a channel via GET /models (zero-cost)."""
    cid = int(request.path_params["cid"])
    async with conn_factory() as conn:
        ch = await fetch_one(conn, "SELECT * FROM channels WHERE id=?", (cid,))
    if not ch:
        return err(404, "channel not found")
    from .crypto import decrypt_secret
    from .probe import probe_models

    ch["api_key"] = decrypt_secret(ch.get("api_key_enc") or "")
    result = await probe_models(ch, timeout_sec=SETTINGS.probe_timeout_sec)
    return JSONResponse({
        "status": result.status,
        "http_status": result.http_status,
        "latency_ms": result.latency_ms,
        "model_ids": result.model_ids,
        "raw_error": result.raw_error,
    })


async def health_history(request: Request):
    cid = request.query_params.get("channel_id")
    window = request.query_params.get("window", "24h")
    hours = {"24h": 24, "7d": 168}.get(window, 24)
    since = (now_iso()[:10],)  # placeholder
    from datetime import datetime, timedelta, timezone

    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")
    async with conn_factory() as conn:
        if cid:
            rows = await fetch_all(
                conn,
                "SELECT id, channel_id, trigger_type, status, http_status, latency_ms, model_count,"
                " missing_models_json, raw_error, checked_at FROM health_checks"
                " WHERE channel_id=? AND checked_at>=? ORDER BY checked_at ASC",
                (int(cid), cutoff),
            )
        else:
            rows = await fetch_all(
                conn,
                "SELECT id, channel_id, trigger_type, status, http_status, latency_ms, model_count,"
                " missing_models_json, raw_error, checked_at FROM health_checks"
                " WHERE checked_at>=? ORDER BY checked_at ASC",
                (cutoff,),
            )
    for r in rows:
        try:
            r["missing_models"] = json.loads(r.pop("missing_models_json") or "[]")
        except json.JSONDecodeError:
            r["missing_models"] = []
            r.pop("missing_models_json", None)
    return JSONResponse(rows)


async def health_overview(request: Request):
    from datetime import datetime, timedelta, timezone

    cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")
    async with conn_factory() as conn:
        total = (await fetch_one(conn, "SELECT COUNT(*) AS c FROM channels"))["c"]
        enabled = (await fetch_one(conn, "SELECT COUNT(*) AS c FROM channels WHERE enabled=1"))["c"]
        latest = await fetch_all(
            conn,
            "SELECT hc.* FROM health_checks hc"
            " JOIN (SELECT channel_id, MAX(checked_at) AS m FROM health_checks GROUP BY channel_id) t"
            " ON hc.channel_id=t.channel_id AND hc.checked_at=t.m",
        )
        avg_latency = await fetch_one(
            conn,
            "SELECT AVG(latency_ms) AS v FROM health_checks WHERE checked_at>=? AND status='UP'",
            (cutoff,),
        )
        total_checks = (await fetch_one(conn, "SELECT COUNT(*) AS c FROM health_checks WHERE checked_at>=?", (cutoff,)))["c"]
        up_checks = (await fetch_one(conn, "SELECT COUNT(*) AS c FROM health_checks WHERE checked_at>=? AND status='UP'", (cutoff,)))["c"]
    up_channels = sum(1 for r in latest if r["status"] == "UP")
    return JSONResponse({
        "channels_total": total,
        "channels_enabled": enabled,
        "channels_up": up_channels,
        "avg_latency_ms": round(avg_latency["v"]) if avg_latency and avg_latency["v"] is not None else None,
        "availability_rate": round(up_checks * 100.0 / total_checks, 2) if total_checks else None,
        "latest": latest,
    })


# ---------------- chat sessions ----------------

async def list_sessions(request: Request):
    async with conn_factory() as conn:
        rows = await fetch_all(
            conn, "SELECT id, title, channel_id, model, system_prompt, params_json, created_at, updated_at"
            " FROM chat_sessions ORDER BY updated_at DESC")
    for r in rows:
        try:
            r["params"] = json.loads(r.pop("params_json") or "{}")
        except json.JSONDecodeError:
            r["params"] = {}
    return JSONResponse(rows)


async def create_session(request: Request):
    body = await request.json()
    now = now_iso()
    async with conn_factory() as conn:
        cur = await conn.execute(
            "INSERT INTO chat_sessions (title, channel_id, model, system_prompt, params_json, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (
                (body.get("title") or "New chat").strip() or "New chat",
                body.get("channel_id"),
                body.get("model") or "",
                body.get("system_prompt") or "",
                json.dumps(body.get("params") or {"temperature": None, "top_p": None, "max_tokens": None, "stream": True}),
                now, now,
            ),
        )
        await conn.commit()
        row = await fetch_one(conn, "SELECT * FROM chat_sessions WHERE id=?", (cur.lastrowid,))
    row.pop("params_json", None)
    return JSONResponse(row, status_code=201)


async def get_session(request: Request):
    sid = int(request.path_params["sid"])
    async with conn_factory() as conn:
        sess = await fetch_one(conn, "SELECT * FROM chat_sessions WHERE id=?", (sid,))
        if not sess:
            return err(404, "session not found")
        msgs = await fetch_all(conn, "SELECT * FROM chat_messages WHERE session_id=? ORDER BY id", (sid,))
    sess.pop("params_json", None)
    for m in msgs:
        m = _hydrate_message(m)
    return JSONResponse({"session": sess, "messages": msgs})


def _hydrate_message(m: dict) -> dict:
    m["attachments"] = json.loads(m.pop("attachments_json") or "[]") if "attachments_json" in m else m.get("attachments", [])
    m["usage"] = json.loads(m.pop("usage_json") or "{}") if "usage_json" in m else m.get("usage", {})
    return m


async def update_session(request: Request):
    sid = int(request.path_params["sid"])
    body = await request.json()
    fields, params = [], []
    for key, col in (("title", "title"), ("model", "model"), ("system_prompt", "system_prompt")):
        if key in body:
            fields.append(f"{col}=?")
            params.append(body[key])
    if "channel_id" in body:
        fields.append("channel_id=?")
        params.append(body["channel_id"])
    if "params" in body:
        fields.append("params_json=?")
        params.append(json.dumps(body["params"] or {}))
    if not fields:
        return err(400, "no fields")
    fields.append("updated_at=?")
    params.append(now_iso())
    params.append(sid)
    async with conn_factory() as conn:
        cur = await conn.execute(f"UPDATE chat_sessions SET {', '.join(fields)} WHERE id=?", params)
        await conn.commit()
        if cur.rowcount == 0:
            return err(404, "session not found")
        row = await fetch_one(conn, "SELECT * FROM chat_sessions WHERE id=?", (sid,))
    row.pop("params_json", None)
    return JSONResponse(row)


async def delete_session(request: Request):
    sid = int(request.path_params["sid"])
    async with conn_factory() as conn:
        cur = await conn.execute("DELETE FROM chat_sessions WHERE id=?", (sid,))
        await conn.commit()
        if cur.rowcount == 0:
            return err(404, "session not found")
    return JSONResponse({"deleted": sid})


async def clear_session_messages(request: Request):
    sid = int(request.path_params["sid"])
    async with conn_factory() as conn:
        await conn.execute("DELETE FROM chat_messages WHERE session_id=?", (sid,))
        await conn.execute("UPDATE chat_sessions SET updated_at=? WHERE id=?", (now_iso(), sid))
        await conn.commit()
    return JSONResponse({"cleared": sid})


# ---------------- chat send (SSE streaming) ----------------

async def send_message(request: Request):
    sid = int(request.path_params["sid"])
    form = await request.form()
    text = (form.get("text") or "").strip()
    uploads = []
    for key in form:
        value = form[key]
        if hasattr(value, "filename") and getattr(value, "filename", None):
            data = await value.read()
            if data:
                uploads.append({"name": value.filename, "mime": getattr(value, "content_type", "") or "", "data": data})
    if not text and not uploads:
        return err(400, "empty message")

    async with conn_factory() as conn:
        sess = await fetch_one(conn, "SELECT * FROM chat_sessions WHERE id=?", (sid,))
        if not sess:
            return err(404, "session not found")
        channel = None
        if sess["channel_id"]:
            channel = await fetch_one(conn, "SELECT * FROM channels WHERE id=? AND enabled=1", (sess["channel_id"],))
        history = await fetch_all(conn, "SELECT * FROM chat_messages WHERE session_id=? ORDER BY id", (sid,))

    if not channel:
        return err(400, "session has no valid channel configured")

    # build attachment payloads
    user_attachments_meta = []
    from .crypto import decrypt_secret
    from .parsing import parse_documents_block

    channel["api_key"] = decrypt_secret(channel.get("api_key_enc") or "")
    channel["_system_prompt"] = sess.get("system_prompt") or ""
    try:
        params = json.loads(sess.get("params_json") or "{}")
    except json.JSONDecodeError:
        params = {}

    doc_files: list[dict] = []
    image_atts: list[dict] = []
    for u in uploads:
        from .parsing import guess_mime

        mime = guess_mime(u["name"], u["mime"])
        if mime:
            import base64

            image_atts.append({"kind": "image", "mime": mime, "data_base64": base64.b64encode(u["data"]).decode()})
            user_attachments_meta.append({"kind": "image", "name": u["name"], "mime": mime})
        else:
            doc_files.append({"name": u["name"], "data": u["data"]})
            user_attachments_meta.append({"kind": "file", "name": u["name"]})

    full_text = text
    if doc_files:
        try:
            full_text = parse_documents_block(doc_files) + "\n\n" + text
        except ValueError as exc:
            return err(400, str(exc))

    user_atts_json = json.dumps(user_attachments_meta)
    now = now_iso()
    async with conn_factory() as conn:
        cur = await conn.execute(
            "INSERT INTO chat_messages (session_id, role, content_text, reasoning_text, attachments_json, created_at)"
            " VALUES (?,?,?,?,?,?)",
            (sid, "user", full_text, "", user_atts_json, now),
        )
        user_msg_id = cur.lastrowid
        await conn.commit()

    # upstream messages: include history + new user message
    from .chat_proxy import UpstreamError, stream_chat

    history_msgs = []
    for h in history:
        history_msgs.append({"role": h["role"], "content_text": h["content_text"], "attachments": json.loads(h["attachments_json"] or "[]")})
    upstream_messages = history_msgs + [{"role": "user", "content_text": full_text, "attachments": image_atts}]

    async def sse_gen():
        import base64

        yield f"data: {json.dumps({'type': 'user_saved', 'id': user_msg_id, 'attachments': user_attachments_meta})}\n\n"
        accumulated_text = ""
        accumulated_reasoning = ""
        usage = {}
        latency_ms = None
        ttft_ms = None
        error_message = None
        try:
            async for event in stream_chat(channel, sess["model"] or "default", upstream_messages, params):
                etype = event["type"]
                if etype in ("text", "reasoning"):
                    accumulated_text += event.get("text", "") if etype == "text" else ""
                    accumulated_reasoning += event.get("text", "") if etype == "reasoning" else ""
                    yield f"data: {json.dumps({'type': etype, 'text': event['text']}, ensure_ascii=False)}\n\n"
                elif etype == "usage":
                    usage = event["usage"]
                elif etype == "done":
                    latency_ms = event["latency_ms"]
                    ttft_ms = event.get("ttft_ms")
                    usage = event.get("usage") or usage
        except UpstreamError as exc:
            error_message = json.dumps({"http_status": exc.status_code, "body": exc.body}, ensure_ascii=False)
            yield f"data: {json.dumps({'type': 'upstream_error', 'http_status': exc.status_code, 'body': exc.body[:4000]}, ensure_ascii=False)}\n\n"
        except Exception as exc:  # pragma: no cover
            error_message = str(exc)
            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)}, ensure_ascii=False)}\n\n"

        # persist assistant message
        final_text = accumulated_text
        final_reasoning = accumulated_reasoning
        saved_usage = json.dumps(usage, ensure_ascii=False)
        async with conn_factory() as conn:
            if final_text or final_reasoning:
                cur = await conn.execute(
                    "INSERT INTO chat_messages (session_id, role, content_text, reasoning_text, attachments_json, usage_json, latency_ms, created_at)"
                    " VALUES (?,?,?,?,?,?,?,?)",
                    (sid, "assistant", final_text, final_reasoning, "[]", saved_usage, latency_ms, now_iso()),
                )
                assistant_id = cur.lastrowid
            else:
                assistant_id = None
            await conn.execute("UPDATE chat_sessions SET updated_at=? WHERE id=?", (now_iso(), sid))
            await conn.commit()
        yield f"data: {json.dumps({'type': 'done', 'id': assistant_id, 'latency_ms': latency_ms, 'ttft_ms': ttft_ms, 'usage': usage})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(sse_gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


async def delete_message(request: Request):
    mid = int(request.path_params["mid"])
    async with conn_factory() as conn:
        cur = await conn.execute("DELETE FROM chat_messages WHERE id=?", (mid,))
        await conn.commit()
        if cur.rowcount == 0:
            return err(404, "message not found")
    return JSONResponse({"deleted": mid})


async def truncate_from_message(request: Request):
    """Edit-and-resend: delete this message and everything after it."""
    sid = int(request.path_params["sid"])
    mid = int(request.path_params["mid"])
    async with conn_factory() as conn:
        row = await fetch_one(conn, "SELECT id FROM chat_messages WHERE id=? AND session_id=?", (mid, sid))
        if not row:
            return err(404, "message not found")
        await conn.execute("DELETE FROM chat_messages WHERE session_id=? AND id>=?", (sid, mid))
        await conn.commit()
    return JSONResponse({"truncated": mid})


# ---------------- image workbench ----------------

async def image_channels(request: Request):
    async with conn_factory() as conn:
        rows = await fetch_all(conn, "SELECT * FROM channels WHERE protocol='openai' AND enabled=1 ORDER BY id")
    return JSONResponse([_public_channel(r) for r in rows])


async def image_generate(request: Request):
    form = await request.form()
    cid = form.get("channel_id")
    mode = form.get("mode") or "generations"
    model = (form.get("model") or "").strip()
    prompt = (form.get("prompt") or "").strip()
    if not cid or not model or not prompt:
        return err(400, "channel_id, model and prompt are required")
    async with conn_factory() as conn:
        channel = await fetch_one(conn, "SELECT * FROM channels WHERE id=? AND protocol='openai' AND enabled=1", (int(cid),))
        if not channel:
            return err(404, "channel not found or not openai")
    from .crypto import decrypt_secret
    from .image_proxy import run_image_task

    channel["api_key"] = decrypt_secret(channel.get("api_key_enc") or "")

    def _opt(key: str):
        v = form.get(key)
        return v if v not in (None, "") else None

    params = {}
    for key in ("size", "n", "quality", "style", "response_format"):
        v = _opt(key)
        if v is not None:
            params[key] = int(v) if key == "n" else v

    image_bytes = mask_bytes = None
    image_name = mask_name = None
    upload = form.get("image")
    if hasattr(upload, "filename") and getattr(upload, "filename", None):
        image_bytes = await upload.read()
        image_name = upload.filename
    mask_upload = form.get("mask")
    if hasattr(mask_upload, "filename") and getattr(mask_upload, "filename", None):
        mask_bytes = await mask_upload.read()
        mask_name = mask_upload.filename
    if mode == "edits" and not image_bytes:
        return err(400, "edits mode requires an image upload")

    source_path = None
    mask_path = None
    if image_bytes:
        from .image_proxy import _save_image_bytes

        source_path = _save_image_bytes(image_bytes, pathlib.Path(image_name).suffix.lstrip(".") or "png")
    if mask_bytes:
        from .image_proxy import _save_image_bytes

        mask_path = _save_image_bytes(mask_bytes, pathlib.Path(mask_name).suffix.lstrip(".") or "png")

    result = await run_image_task(channel, mode, model, prompt, params, image_bytes, image_name or "image.png",
                                  mask_bytes, mask_name or "mask.png")
    async with conn_factory() as conn:
        cur = await conn.execute(
            "INSERT INTO image_tasks (channel_id, mode, model, prompt, params_json, source_image_path,"
            " mask_image_path, result_images_json, status, latency_ms, raw_error, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                int(cid), mode, model, prompt, result["params_json"], source_path, mask_path,
                result["result_images_json"], result["status"], result["latency_ms"], result["raw_error"],
                result["created_at"],
            ),
        )
        await conn.commit()
        task_id = cur.lastrowid
    return JSONResponse({
        "id": task_id,
        "status": result["status"],
        "images": json.loads(result["result_images_json"]),
        "latency_ms": result["latency_ms"],
        "raw_error": result["raw_error"],
        "raw_response": result.get("raw_response", {}),
        "http_status": result.get("http_status"),
    })


async def image_history(request: Request):
    async with conn_factory() as conn:
        rows = await fetch_all(conn, "SELECT * FROM image_tasks ORDER BY id DESC LIMIT 100")
    for r in rows:
        try:
            r["params"] = json.loads(r.pop("params_json") or "{}")
        except json.JSONDecodeError:
            r["params"] = {}
        try:
            r["result_images"] = json.loads(r.pop("result_images_json") or "[]")
        except json.JSONDecodeError:
            r["result_images"] = []
    return JSONResponse(rows)


async def delete_image_task(request: Request):
    tid = int(request.path_params["tid"])
    async with conn_factory() as conn:
        row = await fetch_one(conn, "SELECT * FROM image_tasks WHERE id=?", (tid,))
        if not row:
            return err(404, "task not found")
        await conn.execute("DELETE FROM image_tasks WHERE id=?", (tid,))
        await conn.commit()
    # best-effort file cleanup
    for path in (row.get("source_image_path"), row.get("mask_image_path")):
        if path:
            p = SETTINGS.media_dir / path
            if p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass
    try:
        for rel in json.loads(row.get("result_images_json") or "[]"):
            if rel:
                p = SETTINGS.media_dir / rel
                if p.exists():
                    p.unlink(missing_ok=True)
    except (json.JSONDecodeError, TypeError):
        pass
    return JSONResponse({"deleted": tid})


async def media_file(request: Request):
    rel = request.path_params["path"]
    # prevent path traversal
    base = SETTINGS.media_dir.resolve()
    target = (base / rel).resolve()
    if not str(target).startswith(str(base)) or not target.is_file():
        return err(404, "not found")
    return FileResponse(target)


# ---------------- auth (OAuth2-style password -> JWT) ----------------

async def login(request: Request):
    body = await request.json()
    from .auth import check_password, issue_token

    if not check_password(body.get("password") or ""):
        return JSONResponse({"error": "invalid password"}, status_code=401)
    return JSONResponse({"access_token": issue_token(), "token_type": "bearer", "expires_in": 30 * 24 * 3600})


async def me(request: Request):
    from .auth import jwt_decode

    auth = request.headers.get("Authorization", "")
    payload = jwt_decode(auth[7:]) if auth.startswith("Bearer ") else None
    if not payload:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    return JSONResponse({"sub": payload.get("sub"), "exp": payload.get("exp")})


# ---------------- routes ----------------

routes = [
    Route("/api/auth/login", login, methods=["POST"]),
    Route("/api/auth/me", me, methods=["GET"]),
    Route("/api/channels", list_channels, methods=["GET"]),
    Route("/api/channels", create_channel, methods=["POST"]),
    Route("/api/channels/{cid:int}", get_channel, methods=["GET"]),
    Route("/api/channels/{cid:int}", update_channel, methods=["PATCH"]),
    Route("/api/channels/{cid:int}", delete_channel, methods=["DELETE"]),
    Route("/api/channels/{cid:int}/models", channel_models, methods=["GET"]),
    Route("/api/probe", probe_channels, methods=["POST"]),
    Route("/api/health/history", health_history, methods=["GET"]),
    Route("/api/health/overview", health_overview, methods=["GET"]),
    Route("/api/sessions", list_sessions, methods=["GET"]),
    Route("/api/sessions", create_session, methods=["POST"]),
    Route("/api/sessions/{sid:int}", get_session, methods=["GET"]),
    Route("/api/sessions/{sid:int}", update_session, methods=["PATCH"]),
    Route("/api/sessions/{sid:int}", delete_session, methods=["DELETE"]),
    Route("/api/sessions/{sid:int}/messages", clear_session_messages, methods=["DELETE"]),
    Route("/api/sessions/{sid:int}/send", send_message, methods=["POST"]),
    Route("/api/sessions/{sid:int}/messages/{mid:int}", delete_message, methods=["DELETE"]),
    Route("/api/sessions/{sid:int}/truncate/{mid:int}", truncate_from_message, methods=["DELETE"]),
    Route("/api/image/channels", image_channels, methods=["GET"]),
    Route("/api/image/generate", image_generate, methods=["POST"]),
    Route("/api/image/history", image_history, methods=["GET"]),
    Route("/api/image/tasks/{tid:int}", delete_image_task, methods=["DELETE"]),
    Route("/media/images/{path:path}", media_file, methods=["GET"]),
]

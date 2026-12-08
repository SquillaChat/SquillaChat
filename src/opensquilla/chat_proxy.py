"""Upstream chat proxy: OpenAI-compatible & Anthropic-compatible, streaming SSE pass-through
plus unified event extraction (text, reasoning, usage) for persistence."""

from __future__ import annotations

import json
import time
from typing import AsyncIterator, Optional

import httpx

from .config import SETTINGS


def chat_headers(channel: dict) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    try:
        extra = json.loads(channel.get("extra_headers_json") or "{}")
        if isinstance(extra, dict):
            headers.update({str(k): str(v) for k, v in extra.items()})
    except (json.JSONDecodeError, TypeError):
        pass
    if channel["protocol"] == "anthropic":
        headers["x-api-key"] = channel.get("api_key") or ""
        headers["anthropic-version"] = channel.get("anthropic_version") or SETTINGS.anthropic_version_default
    else:
        headers["Authorization"] = f"Bearer {channel.get('api_key') or ''}"
    return headers


def build_upstream_payload(channel: dict, model: str, messages: list[dict], params: dict) -> tuple[str, dict]:
    """Return (endpoint_path, payload). messages are normalized internal messages:
    [{'role', 'content_text', 'attachments': [{'kind':'image','mime','data_base64'} | {'kind':'file','name','text'}]}]"""
    system_prompt = channel.get("_system_prompt") or ""
    protocol = channel["protocol"]
    if protocol == "anthropic":
        api_messages = []
        for msg in messages:
            role = "assistant" if msg["role"] == "assistant" else "user"
            content: list[dict] = []
            if msg.get("attachments"):
                for att in msg["attachments"]:
                    if att.get("kind") == "image":
                        content.append({
                            "type": "image",
                            "source": {"type": "base64", "media_type": att["mime"], "data": att["data_base64"]},
                        })
            text = msg.get("content_text") or ""
            file_block = _files_block(msg)
            combined = (file_block + "\n\n" + text).strip() if file_block else text
            if combined:
                content.append({"type": "text", "text": combined})
            if not content:
                content.append({"type": "text", "text": " "})
            api_messages.append({"role": role, "content": content})
        payload: dict = {"model": model, "messages": api_messages, "max_tokens": params.get("max_tokens") or 4096}
        if system_prompt:
            payload["system"] = system_prompt
        if params.get("temperature") is not None:
            payload["temperature"] = params["temperature"]
        if params.get("top_p") is not None:
            payload["top_p"] = params["top_p"]
        payload["stream"] = bool(params.get("stream", True))
        return "/v1/messages", payload

    # OpenAI compatible
    api_messages = []
    if system_prompt:
        api_messages.append({"role": "system", "content": system_prompt})
    for msg in messages:
        attachments = msg.get("attachments") or []
        images = [a for a in attachments if a.get("kind") == "image"]
        text = msg.get("content_text") or ""
        file_block = _files_block(msg)
        if file_block:
            text = (file_block + "\n\n" + text).strip()
        if images:
            content: list[dict] = [{"type": "text", "text": text or " "}]
            for att in images:
                content.append({"type": "image_url", "image_url": {"url": f"data:{att['mime']};base64,{att['data_base64']}"}})
            api_messages.append({"role": msg["role"], "content": content})
        else:
            api_messages.append({"role": msg["role"], "content": text})
    payload = {"model": model, "messages": api_messages, "stream": bool(params.get("stream", True))}
    if params.get("temperature") is not None:
        payload["temperature"] = params["temperature"]
    if params.get("top_p") is not None:
        payload["top_p"] = params["top_p"]
    if params.get("max_tokens"):
        payload["max_tokens"] = params["max_tokens"]
    return "/v1/chat/completions", payload


def _files_block(msg: dict) -> str:
    parts = []
    for att in msg.get("attachments") or []:
        if att.get("kind") == "file":
            name = att.get("name") or "file"
            parts.append(f'<file name="{name}">\n{att.get("text", "")}\n</file>')
    return "\n\n".join(parts)


def _iter_attachments(messages: list[dict], kind: str):
    for msg in messages:
        for att in msg.get("attachments") or []:
            if att.get("kind") == kind:
                yield att


class UpstreamError(Exception):
    def __init__(self, status_code: int, body: str):
        self.status_code = status_code
        self.body = body
        super().__init__(f"upstream {status_code}: {body[:500]}")


async def stream_chat(channel: dict, model: str, messages: list[dict], params: dict,
                      timeout_sec: float = 300.0) -> AsyncIterator[dict]:
    """Yield unified events:
    {'type': 'text'|'reasoning'|'usage'|'done', ...} — raw SSE also mirrored via {'type':'sse','raw':...}.
    Raises UpstreamError on non-2xx.
    """
    base = channel["base_url"].rstrip("/")
    path, payload = build_upstream_payload(channel, model, messages, params)
    url = base + path
    headers = chat_headers(channel)
    start = time.perf_counter()
    usage: Optional[dict] = None
    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout_sec, connect=30.0)) as client:
        async with client.stream("POST", url, headers=headers, json=payload) as resp:
            if resp.status_code >= 400:
                body = (await resp.aread()).decode("utf-8", errors="replace")
                raise UpstreamError(resp.status_code, body)
            first_token_at = None
            buf_text = ""
            buf_reasoning = ""
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    evt = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if channel["protocol"] == "anthropic":
                    for item in _extract_anthropic(evt):
                        if item["type"] == "text":
                            buf_text += item["text"]
                        elif item["type"] == "reasoning":
                            buf_reasoning += item["text"]
                        elif item["type"] == "usage":
                            usage = item["usage"]
                        yield item
                else:
                    for item in _extract_openai(evt):
                        if item["type"] == "text":
                            buf_text += item["text"]
                        elif item["type"] == "reasoning":
                            buf_reasoning += item["text"]
                        elif item["type"] == "usage":
                            usage = item["usage"]
                        yield item
            total_ms = int((time.perf_counter() - start) * 1000)
            yield {
                "type": "done",
                "content_text": buf_text,
                "reasoning_text": buf_reasoning,
                "usage": usage or {},
                "latency_ms": total_ms,
                "ttft_ms": int((first_token_at - start) * 1000) if first_token_at else None,
            }


def _extract_openai(evt: dict) -> list[dict]:
    out = []
    choices = evt.get("choices") or []
    if choices:
        delta = choices[0].get("delta") or {}
        rc = delta.get("reasoning_content") or (delta.get("reasoning") if isinstance(delta.get("reasoning"), str) else None)
        if rc:
            out.append({"type": "reasoning", "text": rc})
        c = delta.get("content")
        if c:
            out.append({"type": "text", "text": c})
    if evt.get("usage"):
        out.append({"type": "usage", "usage": evt["usage"]})
    return out


def _extract_anthropic(evt: dict) -> list[dict]:
    out = []
    etype = evt.get("type")
    if etype == "content_block_delta":
        delta = evt.get("delta") or {}
        if delta.get("type") == "thinking_delta":
            out.append({"type": "reasoning", "text": delta.get("thinking", "")})
        elif delta.get("type") == "text_delta":
            out.append({"type": "text", "text": delta.get("text", "")})
    elif etype == "message_start":
        msg_usage = ((evt.get("message") or {}).get("usage") or {})
        if msg_usage:
            out.append({"type": "usage", "usage": {"input": msg_usage.get("input_tokens"), "output": msg_usage.get("output_tokens")}})
    elif etype == "message_delta":
        msg_usage = evt.get("usage") or {}
        if msg_usage.get("output_tokens") is not None:
            out.append({"type": "usage", "usage": {"output": msg_usage.get("output_tokens")}})
    return out

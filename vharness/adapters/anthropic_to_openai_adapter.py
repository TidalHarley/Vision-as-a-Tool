"""Local proxy that translates Anthropic Messages API → OpenAI Chat Completions API.

Usage:
    python anthropic_adapter.py                  # defaults
    UPSTREAM_MODEL=gpt-4o python anthropic_adapter.py  # override model

Then point Claude Code at it:
    ANTHROPIC_BASE_URL=http://127.0.0.1:8082 ANTHROPIC_API_KEY=dummy claude
"""

import asyncio
import json
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager
from typing import AsyncGenerator

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

# ── Configuration ────────────────────────────────────────────────────────────

UPSTREAM_BASE_URL = os.getenv(
    "UPSTREAM_BASE_URL",
    "https://api.openai.com/v1",
)
UPSTREAM_API_KEY = os.getenv("UPSTREAM_API_KEY", "")
UPSTREAM_MODEL = os.getenv("UPSTREAM_MODEL", "glm-5.2")
LISTEN_HOST = os.getenv("LISTEN_HOST", "127.0.0.1")
LISTEN_PORT = int(os.getenv("LISTEN_PORT", "8082"))
LOCAL_RPM = float(os.getenv("LOCAL_RPM", "0") or "0")   # >0 enables client-side token bucket
LOCAL_BURST = int(os.getenv("LOCAL_BURST", "20"))

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("adapter")


# -- Rate limiter (client-side traffic shaping) -------------------------------
# Shape bursty concurrent-agent requests into a smooth stream matching the
# upstream RPM so the upstream almost never returns 429. virtual-slot / GCRA:
# each request claims an increasing send-slot under a lock -> FIFO, no phase-
# lock, no starvation. LOCAL_RPM<=0 disables (pass-through).

class RateLimiter:
    def __init__(self, rate_per_min, burst):
        self.enabled = rate_per_min > 0
        self.interval = (60.0 / rate_per_min) if self.enabled else 0.0
        self.burst = max(1, burst)
        self._next = None
        self._lock = asyncio.Lock()
        self.total_acquired = 0
        self.total_wait = 0.0

    async def acquire(self):
        if not self.enabled:
            return
        async with self._lock:
            now = time.monotonic()
            if self._next is None:
                self._next = now
            earliest = now - (self.burst - 1) * self.interval
            slot = self._next if self._next > earliest else earliest
            wait = slot - now
            if wait < 0.0:
                wait = 0.0
            self._next = slot + self.interval
            self.total_acquired += 1
            self.total_wait += wait
        if wait > 0.0:
            await asyncio.sleep(wait)


limiter = RateLimiter(LOCAL_RPM, LOCAL_BURST)

# ── App + httpx client lifecycle ─────────────────────────────────────────────

http_client: httpx.AsyncClient


# ── startup self-check: does the UPSTREAM model actually accept images? ──────
# Rationale: this adapter was written for BLIND orchestrators (GLM / DeepSeek), where no image
# ever crosses it. When a vision host was later pointed at it, images were dropped silently and
# 200 image2svg cases were run with an effectively blind model before anyone noticed. The probe
# below makes that failure mode LOUD at startup instead of invisible for a whole batch.
_PROBE_PNG_B64 = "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"
_PROBE_ANSWER = "748302"


async def _probe_upstream_vision() -> tuple[bool, str]:
    """Ask the upstream to read a number PRINTED IN an image.

    Colour-naming probes are useless here: a blind model happily guesses
    "red, green, blue, yellow" and scores 4/4. A 6-digit printed number cannot be
    guessed, so a correct answer proves the pixels actually arrived.
    """
    body = {
        "model": UPSTREAM_MODEL,
        "max_tokens": 24,
        "temperature": 0.0,
        "messages": [{"role": "user", "content": [
            {"type": "image_url",
             "image_url": {"url": "data:image/png;base64," + _PROBE_PNG_B64}},
            {"type": "text", "text": "This image contains one 6-digit number. "
                                     "Reply with ONLY those 6 digits."},
        ]}],
    }
    try:
        r = await http_client.post(
            f"{UPSTREAM_BASE_URL}/chat/completions", json=body,
            headers={"Authorization": f"Bearer {UPSTREAM_API_KEY}",
                     "Content-Type": "application/json"})
        if r.status_code != 200:
            return False, f"HTTP {r.status_code}"
        txt = (r.json().get("choices") or [{}])[0].get("message", {}).get("content", "") or ""
        digits = "".join(ch for ch in txt if ch.isdigit())
        return _PROBE_ANSWER in digits, f"expected {_PROBE_ANSWER}, got {txt.strip()[:40]!r}"
    except Exception as exc:  # noqa: BLE001 — probe must never block startup
        return False, f"{type(exc).__name__}: {exc}"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global http_client
    http_client = httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=30.0))
    vis_ok, vis_note = await _probe_upstream_vision()
    log.info("Adapter ready  upstream=%s  model=%s", UPSTREAM_BASE_URL, UPSTREAM_MODEL)
    log.info("  UPSTREAM VISION : %s  (%s)", "YES" if vis_ok else "NO", vis_note)
    if vis_ok:
        log.info("  -> images from tool_result ARE forwarded; safe for vision=True ORCH profiles")
    else:
        log.warning("  -> upstream cannot read images. This adapter is only safe for BLIND "
                    "(vision=False) ORCH profiles such as glm52 / dsv4. Do NOT point a "
                    "vision=True profile (e.g. opus5a) at it.")
    yield
    await http_client.aclose()


app = FastAPI(lifespan=lifespan)

# ── SSE helpers ──────────────────────────────────────────────────────────────


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _msg_id() -> str:
    return f"msg_{uuid.uuid4().hex[:24]}"


# ── Request translation ─────────────────────────────────────────────────────


def _system_to_messages(system) -> list[dict]:
    if system is None:
        return []
    if isinstance(system, str):
        return [{"role": "system", "content": system}]
    # list of content blocks
    parts = []
    for block in system:
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(block["text"])
        elif isinstance(block, str):
            parts.append(block)
    return [{"role": "system", "content": "\n\n".join(parts)}] if parts else []


def _image_block_to_openai(block: dict) -> dict:
    src = block.get("source", {})
    if src.get("type") == "base64":
        url = f"data:{src.get('media_type', 'image/png')};base64,{src['data']}"
    elif src.get("type") == "url":
        url = src["url"]
    else:
        url = ""
    return {"type": "image_url", "image_url": {"url": url}}


def _content_to_text(content) -> str:
    """Extract plain text from content (string or list of blocks)."""
    if isinstance(content, str):
        return content
    parts = []
    for b in content:
        if isinstance(b, str):
            parts.append(b)
        elif isinstance(b, dict) and b.get("type") == "text":
            parts.append(b.get("text", ""))
    return "\n".join(parts)


def _translate_user_message(msg: dict) -> list[dict]:
    """A single Anthropic user message → one or more OpenAI messages."""
    content = msg["content"]
    if isinstance(content, str):
        return [{"role": "user", "content": content}]

    tool_results: list[dict] = []
    text_parts: list[dict] = []
    lifted_images: list[dict] = []      # images pulled out of tool_result blocks
    has_images = False

    for block in content:
        btype = block.get("type")
        if btype == "tool_result":
            tr_content = block.get("content", "")
            text = _content_to_text(tr_content)
            # A tool (e.g. Claude Code's Read on a .png) can return IMAGE blocks nested inside
            # tool_result.content. OpenAI's `role:"tool"` message only accepts a string, so the
            # images are lifted out and re-attached as a following user message. Dropping them
            # (the pre-2026-08-24 behaviour) silently blinded any vision host behind this adapter.
            tr_images = [
                _image_block_to_openai(x) for x in tr_content
                if isinstance(x, dict) and x.get("type") == "image"
            ] if isinstance(tr_content, list) else []
            if block.get("is_error"):
                text = f"[ERROR] {text}"
            if tr_images and not text:
                text = f"[tool returned {len(tr_images)} image(s); attached in the next message]"
            tool_results.append(
                {"role": "tool", "tool_call_id": block["tool_use_id"], "content": text}
            )
            lifted_images.extend(tr_images)
        elif btype == "text":
            text_parts.append({"type": "text", "text": block["text"]})
        elif btype == "image":
            text_parts.append(_image_block_to_openai(block))
            has_images = True

    out: list[dict] = list(tool_results)  # tool messages first

    if lifted_images:                     # then the images those tools returned
        out.append({"role": "user",
                    "content": lifted_images
                    + [{"type": "text", "text": "(image output of the tool call above)"}]})

    if text_parts:
        if has_images:
            out.append({"role": "user", "content": text_parts})
        else:
            combined = "\n".join(
                p["text"] for p in text_parts if p.get("type") == "text"
            )
            out.append({"role": "user", "content": combined})

    return out if out else [{"role": "user", "content": ""}]


def _translate_assistant_message(msg: dict) -> dict:
    content = msg["content"]
    if isinstance(content, str):
        return {"role": "assistant", "content": content}

    text_parts: list[str] = []
    tool_calls: list[dict] = []

    for block in content:
        btype = block.get("type")
        if btype == "text":
            text_parts.append(block["text"])
        elif btype == "tool_use":
            tool_calls.append(
                {
                    "id": block["id"],
                    "type": "function",
                    "function": {
                        "name": block["name"],
                        "arguments": json.dumps(block.get("input", {})),
                    },
                }
            )
        # skip thinking blocks etc.

    result: dict = {
        "role": "assistant",
        "content": "\n".join(text_parts) if text_parts else None,
    }
    if tool_calls:
        result["tool_calls"] = tool_calls
    return result


def _translate_messages(anthropic_msgs: list[dict]) -> list[dict]:
    out: list[dict] = []
    for msg in anthropic_msgs:
        role = msg.get("role")
        if role == "user":
            out.extend(_translate_user_message(msg))
        elif role == "assistant":
            out.append(_translate_assistant_message(msg))
        else:
            out.append(msg)
    return out


def _strip_format_uri(schema: dict) -> dict:
    """Recursively remove format: 'uri' from JSON schemas (unsupported by some backends)."""
    if not isinstance(schema, dict):
        return schema
    out = {}
    for k, v in schema.items():
        if k == "format" and v == "uri":
            continue
        elif isinstance(v, dict):
            out[k] = _strip_format_uri(v)
        elif isinstance(v, list):
            out[k] = [_strip_format_uri(i) if isinstance(i, dict) else i for i in v]
        else:
            out[k] = v
    return out


# ── tool-name repair ─────────────────────────────────────────────────────────
# Some upstream models (observed on GLM-5.2) occasionally emit a CORRUPTED tool name in a
# streamed tool_call — e.g. "Bcp__atomic__diff" instead of "mcp__atomic__diff", where the
# first character got clobbered by the previous chunk. Claude Code then hard-fails with
# "No such tool available" and the agent stalls forever. We know the legal names (they are
# in the request's own `tools`), so snap a near-miss back onto the real one.

def _canonical_tool_name(name: str, valid: set[str]) -> str:
    """Repair a corrupted streamed tool name against the tools this request declared."""
    if not name or not valid or name in valid:
        return name
    import difflib
    m = difflib.get_close_matches(name, list(valid), n=1, cutoff=0.75)
    if m:
        log.warning("tool name repaired: %r -> %r", name, m[0])
        return m[0]
    # last resort: same length and differs in exactly one position
    for v in valid:
        if len(v) == len(name) and sum(a != b for a, b in zip(v, name)) == 1:
            log.warning("tool name repaired (1-char): %r -> %r", name, v)
            return v
    log.warning("unknown tool name kept as-is: %r", name)
    return name


def _valid_names(body: dict) -> set[str]:
    """The tool names THIS request declared — the ground truth for repairing a corrupted one."""
    out: set[str] = set()
    for t in (body.get("tools") or []):
        n = t.get("name") if isinstance(t, dict) else None
        if isinstance(n, str) and n:
            out.add(n)
    return out


def _translate_tools(tools: list[dict] | None) -> list[dict] | None:
    if not tools:
        return None
    result = []
    for t in tools:
        # Filter out BatchTool — non-Anthropic backends can't handle it
        if t.get("name") == "BatchTool" or t.get("type") == "batch":
            continue
        params = _strip_format_uri(t.get("input_schema", {"type": "object"}))
        result.append(
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t.get("description", ""),
                    "parameters": params,
                },
            }
        )
    return result if result else None


def _translate_tool_choice(tc, has_tools: bool):
    if tc is None or not has_tools:
        return None
    if isinstance(tc, dict):
        ttype = tc.get("type")
        if ttype == "auto":
            return "auto"
        if ttype == "any":
            return "required"
        if ttype == "tool":
            return {"type": "function", "function": {"name": tc["name"]}}
    return None


def build_openai_request(body: dict) -> dict:
    system_msgs = _system_to_messages(body.get("system"))
    conv_msgs = _translate_messages(body.get("messages", []))

    oai: dict = {
        "model": UPSTREAM_MODEL,
        "messages": system_msgs + conv_msgs,
        "stream": body.get("stream", True),
    }
    # Ask the upstream for token usage on the streaming path too: OpenAI emits a final
    # usage-only chunk (choices == []) when this is set. Without it every usage field the
    # adapter forwards is 0, so Claude Code reports 0 tokens for the whole run.
    if oai["stream"]:
        oai["stream_options"] = {"include_usage": True}

    if "max_tokens" in body:
        oai["max_tokens"] = body["max_tokens"]
    if "temperature" in body:
        oai["temperature"] = body["temperature"]
    if "top_p" in body:
        oai["top_p"] = body["top_p"]
    if "stop_sequences" in body:
        oai["stop"] = body["stop_sequences"]

    tools = _translate_tools(body.get("tools"))
    if tools:
        oai["tools"] = tools
        tc = _translate_tool_choice(body.get("tool_choice"), True)
        if tc is not None:
            oai["tool_choice"] = tc

    return oai


# ── Response translation ────────────────────────────────────────────────────

_FINISH_MAP = {
    "stop": "end_turn",
    "tool_calls": "tool_use",
    "length": "max_tokens",
    "content_filter": "end_turn",
}


def _map_finish(reason: str | None) -> str:
    return _FINISH_MAP.get(reason or "stop", "end_turn")


def _parse_arguments(raw: str) -> dict:
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {"_raw": raw}


def translate_response(oai: dict, req_model: str) -> dict:
    choice = oai["choices"][0]
    message = choice["message"]

    content_blocks: list[dict] = []
    if message.get("content"):
        content_blocks.append({"type": "text", "text": message["content"]})
    for tc in message.get("tool_calls") or []:
        content_blocks.append(
            {
                "type": "tool_use",
                "id": tc["id"],
                "name": tc["function"]["name"],
                "input": _parse_arguments(tc["function"]["arguments"]),
            }
        )
    if not content_blocks:
        content_blocks.append({"type": "text", "text": ""})

    usage = oai.get("usage", {})
    return {
        "id": _msg_id(),
        "type": "message",
        "role": "assistant",
        "content": content_blocks,
        "model": req_model,
        "stop_reason": _map_finish(choice.get("finish_reason")),
        "stop_sequence": None,
        "usage": {
            "input_tokens": usage.get("prompt_tokens", 0),
            "output_tokens": usage.get("completion_tokens", 0),
        },
    }


# ── Streaming translation ───────────────────────────────────────────────────


async def translate_stream(
    response: httpx.Response, req_model: str, valid_tool_names: set[str] | None = None
) -> AsyncGenerator[str, None]:
    msg_id = _msg_id()
    block_idx = 0
    text_open = False
    usage_seen = {"input": 0, "output": 0}
    pending_finish = None                     # set when the upstream signals finish      # filled from the upstream usage chunk
    # tool_call index → {anthropic_block_idx, id, name, started}
    tc_map: dict[int, dict] = {}
    started = False

    def _emit_message_start() -> str:
        return sse(
            "message_start",
            {
                "type": "message_start",
                "message": {
                    "id": msg_id,
                    "type": "message",
                    "role": "assistant",
                    "content": [],
                    "model": req_model,
                    "stop_reason": None,
                    "stop_sequence": None,
                    "usage": {"input_tokens": 0, "output_tokens": 0},
                },
            },
        )

    try:
        async for raw_line in response.aiter_lines():
            line = raw_line.strip()
            if not line or not line.startswith("data:"):
                continue
            data_str = line[len("data:") :].strip()
            if data_str == "[DONE]":
                break

            try:
                chunk = json.loads(data_str)
            except json.JSONDecodeError:
                continue

            # The usage-only chunk has choices == [] and would be dropped below, so read it here.
            _u = chunk.get("usage")
            if isinstance(_u, dict):
                if _u.get("prompt_tokens"):
                    usage_seen["input"] = _u["prompt_tokens"]
                if _u.get("completion_tokens"):
                    usage_seen["output"] = _u["completion_tokens"]

            choices = chunk.get("choices")
            if not choices:
                continue
            c0 = choices[0]
            delta = c0.get("delta", {})
            finish = c0.get("finish_reason")

            # emit message_start once
            if not started:
                yield _emit_message_start()
                started = True

            # ── text content ──
            text_piece = delta.get("content")
            if text_piece:
                if not text_open:
                    yield sse(
                        "content_block_start",
                        {
                            "type": "content_block_start",
                            "index": block_idx,
                            "content_block": {"type": "text", "text": ""},
                        },
                    )
                    text_open = True
                yield sse(
                    "content_block_delta",
                    {
                        "type": "content_block_delta",
                        "index": block_idx,
                        "delta": {"type": "text_delta", "text": text_piece},
                    },
                )

            # ── tool calls ──
            tc_deltas = delta.get("tool_calls")
            if tc_deltas:
                # close text block first
                if text_open:
                    yield sse(
                        "content_block_stop",
                        {"type": "content_block_stop", "index": block_idx},
                    )
                    block_idx += 1
                    text_open = False

                for tcd in tc_deltas:
                    tc_idx = tcd.get("index", 0)
                    if tc_idx not in tc_map:
                        tc_id = tcd.get("id", f"call_{uuid.uuid4().hex[:8]}")
                        tc_name = _canonical_tool_name(
                            tcd.get("function", {}).get("name", ""), valid_tool_names or set())
                        tc_map[tc_idx] = {
                            "block_idx": block_idx,
                            "id": tc_id,
                            "name": tc_name,
                        }
                        yield sse(
                            "content_block_start",
                            {
                                "type": "content_block_start",
                                "index": block_idx,
                                "content_block": {
                                    "type": "tool_use",
                                    "id": tc_id,
                                    "name": tc_name,
                                    "input": {},
                                },
                            },
                        )
                        block_idx += 1

                    args_piece = tcd.get("function", {}).get("arguments")
                    if args_piece:
                        yield sse(
                            "content_block_delta",
                            {
                                "type": "content_block_delta",
                                "index": tc_map[tc_idx]["block_idx"],
                                "delta": {
                                    "type": "input_json_delta",
                                    "partial_json": args_piece,
                                },
                            },
                        )

            # ── finish ──
            if finish is not None:
                if text_open:
                    yield sse(
                        "content_block_stop",
                        {"type": "content_block_stop", "index": block_idx},
                    )
                    text_open = False
                for info in tc_map.values():
                    yield sse(
                        "content_block_stop",
                        {"type": "content_block_stop", "index": info["block_idx"]},
                    )
                tc_map.clear()
                # Do NOT close the message here. With stream_options.include_usage the upstream
                # sends its usage-only chunk AFTER this finish chunk, so returning now would
                # report 0 tokens. Remember the reason, keep reading, and let the tail below
                # emit message_delta once the real counts have arrived.
                pending_finish = finish
                continue

    except httpx.RemoteProtocolError:
        log.warning("Upstream connection dropped mid-stream")
    except Exception:
        log.exception("Error during stream translation")

    # safety net — if we never got a finish event
    if started:
        if text_open:
            yield sse(
                "content_block_stop",
                {"type": "content_block_stop", "index": block_idx},
            )
        for info in tc_map.values():
            yield sse(
                "content_block_stop",
                {"type": "content_block_stop", "index": info["block_idx"]},
            )
        yield sse(
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": _map_finish(pending_finish), "stop_sequence": None},
                "usage": {"input_tokens": usage_seen["input"], "output_tokens": usage_seen["output"]},
            },
        )
        yield sse("message_stop", {"type": "message_stop"})
    elif not started:
        # never received any data — emit a minimal complete message
        yield _emit_message_start()
        yield sse(
            "content_block_start",
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            },
        )
        yield sse(
            "content_block_delta",
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {
                    "type": "text_delta",
                    "text": "[adapter error: no data received from upstream]",
                },
            },
        )
        yield sse("content_block_stop", {"type": "content_block_stop", "index": 0})
        yield sse(
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                "usage": {"input_tokens": usage_seen["input"], "output_tokens": usage_seen["output"]},
            },
        )
        yield sse("message_stop", {"type": "message_stop"})


# ── Error translation ────────────────────────────────────────────────────────

_ERROR_TYPE_MAP = {
    400: "invalid_request_error",
    401: "authentication_error",
    403: "permission_error",
    404: "not_found_error",
    429: "rate_limit_error",
    529: "overloaded_error",
}


def translate_error(status: int, body: bytes) -> JSONResponse:
    try:
        detail = json.loads(body)
        message = detail.get("error", {}).get("message", body.decode(errors="replace"))
    except Exception:
        message = body.decode(errors="replace")

    etype = _ERROR_TYPE_MAP.get(status, "api_error")
    return JSONResponse(
        status_code=status,
        content={"type": "error", "error": {"type": etype, "message": message}},
    )


# ── Endpoints ────────────────────────────────────────────────────────────────

# The GLM endpoint is flaky (transient 500/502/503 + mid-connect drops). Claude Code does
# NOT retry a mid-session API error — one blip would end the epoch — so the ADAPTER absorbs
# transient upstream failures here, retrying the INITIAL request with backoff before CC ever
# sees an error. (Mid-stream drops are handled by translate_stream's safety net.)
_RETRY_MAX = int(os.getenv("UPSTREAM_RETRIES", "3"))
_RETRY_STATUS = {500, 502, 503, 504, 429}
_RETRY_EXC = (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadError,
              httpx.ReadTimeout, httpx.RemoteProtocolError, httpx.PoolTimeout)


async def _upstream_post_with_retry(url, oai_body, headers):
    delay = 1.0
    resp = None
    for attempt in range(_RETRY_MAX + 1):
        try:
            await limiter.acquire()
            resp = await http_client.post(url, json=oai_body, headers=headers)
        except _RETRY_EXC as exc:
            if attempt < _RETRY_MAX:
                log.warning("upstream connect failed (%s) — retry %d/%d in %.1fs",
                            type(exc).__name__, attempt + 1, _RETRY_MAX, delay)
                await asyncio.sleep(delay); delay = min(delay * 2, 8.0); continue
            raise
        if resp.status_code in _RETRY_STATUS and attempt < _RETRY_MAX:
            log.warning("upstream %d — retry %d/%d in %.1fs",
                        resp.status_code, attempt + 1, _RETRY_MAX, delay)
            await asyncio.sleep(delay); delay = min(delay * 2, 8.0); continue
        return resp
    return resp


async def _upstream_stream_with_retry(url, oai_body, headers):
    delay = 1.0
    resp = None
    for attempt in range(_RETRY_MAX + 1):
        try:
            await limiter.acquire()
            resp = await http_client.send(
                http_client.build_request("POST", url, json=oai_body, headers=headers),
                stream=True)
        except _RETRY_EXC as exc:
            if attempt < _RETRY_MAX:
                log.warning("upstream connect failed (%s) — retry %d/%d in %.1fs",
                            type(exc).__name__, attempt + 1, _RETRY_MAX, delay)
                await asyncio.sleep(delay); delay = min(delay * 2, 8.0); continue
            raise
        if resp.status_code in _RETRY_STATUS and attempt < _RETRY_MAX:
            await resp.aread(); await resp.aclose()
            log.warning("upstream %d — retry %d/%d in %.1fs",
                        resp.status_code, attempt + 1, _RETRY_MAX, delay)
            await asyncio.sleep(delay); delay = min(delay * 2, 8.0); continue
        return resp
    return resp


@app.get("/")
async def health():
    return {
        "status": "ok",
        "adapter": "anthropic-to-openai",
        "upstream": UPSTREAM_BASE_URL,
        "model": UPSTREAM_MODEL,
        "rate_limiter": {"enabled": limiter.enabled, "rpm": LOCAL_RPM, "burst": LOCAL_BURST,
                         "interval_s": round(limiter.interval, 3),
                         "total_acquired": limiter.total_acquired,
                         "total_wait_s": round(limiter.total_wait, 1)},
    }


@app.post("/v1/messages")
async def messages(request: Request):
    body = await request.json()
    req_model = body.get("model", UPSTREAM_MODEL)
    is_stream = body.get("stream", True)

    oai_body = build_openai_request(body)
    log.debug("OAI request: %s", json.dumps(oai_body, default=str)[:2000])

    url = f"{UPSTREAM_BASE_URL}/chat/completions"
    headers = {
        "Authorization": f"Bearer {UPSTREAM_API_KEY}",
        "Content-Type": "application/json",
    }

    if not is_stream:
        try:
            resp = await _upstream_post_with_retry(url, oai_body, headers)
        except Exception as exc:  # noqa: BLE001 — transient upstream failure exhausted retries
            log.warning("upstream non-stream failed after retries: %s", exc)
            return translate_error(503, str(exc).encode())
        if resp.status_code >= 400:
            return translate_error(resp.status_code, resp.content)
        return JSONResponse(content=translate_response(resp.json(), req_model))

    # streaming
    try:
        upstream = await _upstream_stream_with_retry(url, oai_body, headers)
    except Exception as exc:  # noqa: BLE001
        log.warning("upstream stream failed after retries: %s", exc)
        return translate_error(503, str(exc).encode())
    if upstream.status_code >= 400:
        body_bytes = await upstream.aread()
        await upstream.aclose()
        return translate_error(upstream.status_code, body_bytes)

    return StreamingResponse(
        translate_stream(upstream, req_model, _valid_names(body)),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ── Main ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    uvicorn.run(app, host=LISTEN_HOST, port=LISTEN_PORT, log_level="info")

"""OpenAI-compatible MLLM client for VHarness external visual utilities (U_phi).

Supports any OpenAI Chat Completions compatible endpoint (e.g., Google Gemini
OpenAI-compat endpoint, OpenAI, vLLM, SGLang, LiteLLM, or OpenRouter).
"""
from __future__ import annotations

import base64
import io
import json
import re
import time
from pathlib import Path
from typing import Any
from urllib import error as _urlerror
from urllib import request as _urlrequest

from PIL import Image

from vharness import config


def downscale_to_b64(image_path: Path, max_edge: int | None = None) -> str:
    """Downscale longest edge to max_edge and return base64 PNG."""
    max_edge = max_edge or config.MODEL_IMG_MAX_EDGE
    with Image.open(image_path) as im:
        im = im.convert("RGB")
        w, h = im.size
        scale = min(1.0, max_edge / max(w, h))
        if scale < 1.0:
            im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def data_uri(image_path: Path, full_res: bool = False) -> str:
    if full_res:
        with Image.open(image_path) as im:
            im = im.convert("RGB")
            buf = io.BytesIO()
            im.save(buf, format="PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    return "data:image/png;base64," + downscale_to_b64(image_path)


def chat_completion(
    messages: list[dict[str, Any]],
    *,
    model: str | None = None,
    max_tokens: int | None = None,
    reasoning_effort: str | None = None,
    timeout: int | None = None,
    retries: int = 3,
) -> dict[str, Any]:
    """Send a Chat Completions request to the configured PERCEPTION_BASE_URL."""
    mdl = model or config.PERCEPTION_MODEL
    base = config.PERCEPTION_BASE_URL.rstrip("/")
    url = base + ("/chat/completions" if base.endswith("/v1") or base.endswith("/openai") else "/v1/chat/completions")
    payload: dict[str, Any] = {
        "model": mdl,
        "messages": messages,
        "max_tokens": max_tokens or config.PERCEPTION_MAX_TOKENS,
    }
    eff = reasoning_effort if reasoning_effort is not None else config.PERCEPTION_EFFORT
    if eff:
        payload["reasoning_effort"] = eff

    headers = {"Content-Type": "application/json"}
    if config.PERCEPTION_API_KEY:
        tok = config.PERCEPTION_API_KEY
        headers["Authorization"] = tok if tok.lower().startswith("bearer ") else f"Bearer {tok}"

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req_timeout = timeout or config.PERCEPTION_TIMEOUT
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = _urlrequest.Request(url, data=body, headers=headers, method="POST")
            with _urlrequest.urlopen(req, timeout=req_timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (_urlerror.HTTPError, _urlerror.URLError, TimeoutError, OSError) as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(2.0 * (2 ** attempt))
                continue
            raise
    raise RuntimeError(f"MLLM chat completion failed: {last_exc}")


def parse_json_output(text: str) -> Any:
    """Strip optional <think> blocks or markdown fences and parse JSON."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1)
    text = text.strip()
    if text in ("true", "false"):
        return text == "true"
    m = re.search(r"[\[{]", text)
    if m:
        text = text[m.start():]
    return json.loads(text)


def vision_text(
    prompt: str,
    images: list[Path],
    *,
    full_res: bool = False,
    model: str | None = None,
    max_tokens: int | None = None,
) -> str:
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for img in images:
        content.append({"type": "image_url", "image_url": {"url": data_uri(img, full_res=full_res)}})
    resp = chat_completion(
        [{"role": "user", "content": content}],
        model=model,
        max_tokens=max(max_tokens or config.PERCEPTION_MAX_TOKENS, config.VISION_MIN_TOKENS),
    )
    txt = ((resp.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    return txt.strip()


def vision_json(
    prompt: str,
    images: list[Path],
    *,
    full_res: bool = False,
    model: str | None = None,
    max_tokens: int | None = None,
) -> Any:
    max_tok = max_tokens or (config.GROUNDING_MAX_TOKENS if full_res else config.PERCEPTION_MAX_TOKENS)
    last_exc: Exception | None = None
    for attempt in range(3):
        raw = vision_text(prompt, images, full_res=full_res, model=model, max_tokens=max_tok)
        if raw:
            try:
                return parse_json_output(raw)
            except (json.JSONDecodeError, ValueError) as exc:
                last_exc = exc
        if attempt < 2:
            time.sleep(2.0)
    if last_exc is not None:
        raise last_exc
    return []

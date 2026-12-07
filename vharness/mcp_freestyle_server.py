#!/usr/bin/env python3
"""Freestyle Ablation MCP Server (`mcp__raw_mllm__call`).

Implements the single free-form external MLLM interface used in Section 4.4
(Table 3) of the Vision-as-a-Tool paper, replacing the five structured atomic
actions with a general-purpose caller-authored Chat request tool.
"""
from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from mcp.server.fastmcp import FastMCP
except ImportError:
    from fastmcp import FastMCP

from vharness import config
from vharness.backends import llm, perception

WORKSPACE = Path(os.environ.get("WORKSPACE", ".")).resolve()
mcp = FastMCP("raw_mllm")


@mcp.tool(name="call")
def call(request: dict) -> str:
    """Query the external MLLM with an OpenAI-style Chat messages payload.

    Image blocks in `messages[*].content` should use `{"type": "image_url", "image_url": {"url": "./target.png"}}`
    pointing to relative files inside the current workspace.
    """
    if not isinstance(request, dict) or not isinstance(request.get("messages"), list):
        return json.dumps({"error": "Pass request={'messages': [...]} as an OpenAI-style Chat object."})
    payload = copy.deepcopy(request)
    for msg in payload["messages"]:
        if not isinstance(msg, dict) or not isinstance(msg.get("content"), list):
            continue
        for block in msg["content"]:
            if isinstance(block, dict) and block.get("type") == "image_url":
                img_obj = block.get("image_url")
                rel_url = img_obj.get("url") if isinstance(img_obj, dict) else None
                if not isinstance(rel_url, str):
                    raise ValueError("image_url.url must be a workspace relative path.")
                resolved = perception.resolve_workspace_image(WORKSPACE, rel_url)
                img_obj["url"] = llm.data_uri(resolved, full_res=True)

    resp = llm.chat_completion(
        payload["messages"],
        model=config.PERCEPTION_MODEL,
        max_tokens=int(payload.get("max_tokens", 4096)),
    )
    return json.dumps(resp, ensure_ascii=False)


if __name__ == "__main__":
    mcp.run()

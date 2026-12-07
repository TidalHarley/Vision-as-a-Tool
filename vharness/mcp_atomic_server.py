#!/usr/bin/env python3
"""VHarness Atomic Visual Actions MCP Server (`mcp__atomic__*`).

Exposes the five Bash-like atomic visual utilities (`transcribe`, `grep`,
`inspect`, `align`, `diff`) over the Model Context Protocol (MCP) via FastMCP.

Environment variables:
  WORKSPACE : Path to the active case workspace directory (required)
  TASK      : Task domain: 'html' | 'svg' | '3d' (default: 'html')
"""
from __future__ import annotations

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
from vharness.backends import perception

WORKSPACE = Path(os.environ.get("WORKSPACE", ".")).resolve()
TASK = os.environ.get("TASK", "html").strip().lower()

mcp = FastMCP("atomic")


@mcp.tool()
def grep(query: str, on: str = "target") -> str:
    """Locate visual elements matching `query` in an image and return tight pixel bounding boxes.

    Args:
        query: Specific visual element or text description to locate.
        on: 'target', 'render', or a workspace-relative image path (e.g. 'target_005.png').
    """
    try:
        matches = perception.grep(WORKSPACE, query=query, on=on, task=TASK)
        return json.dumps(matches, ensure_ascii=False)
    except Exception as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


@mcp.tool()
def inspect(format: str = "text", bbox: list[float] | None = None, on: str = "target") -> str:
    """Observe fine-grained details of an image or localized region, plus sampled dominant #RRGGBB color.

    Args:
        format: 'text' (exact transcription + typography) or 'image' (detailed visual description).
        bbox: Optional pixel bounding box [x, y, w, h]; omit or null for the full image.
        on: 'target', 'render', or a workspace-relative image path.
    """
    try:
        return perception.inspect(WORKSPACE, fmt=format, bbox=bbox, on=on, task=TASK)
    except Exception as exc:
        return f"inspect error: {exc}"


@mcp.tool()
def align(text: str, bbox: list[float] | None = None, on: str = "target") -> str:
    """Check whether `text` or specification matches the visual content of an image region.

    Args:
        text: Target wording or visual specification to verify.
        bbox: Optional pixel bounding box [x, y, w, h].
        on: 'target', 'render', or a workspace-relative image path.
    """
    try:
        return json.dumps(perception.align(WORKSPACE, text=text, bbox=bbox, on=on, task=TASK))
    except Exception as exc:
        return json.dumps({"match": False, "error": str(exc)})


if TASK == "3d":

    @mcp.tool()
    def transcribe(view: int = -1, bbox: list[float] | None = None, instruction: str = "") -> str:
        """Recover the 3D object's hierarchical JSON structural decomposition (parts, primitives, spatial relations, materials) from multi-view turntable observations.

        Args:
            view: -1 for all 4 views (whole-object structural JSON); 0..3 for a single view (45/135/225/315 deg).
            bbox: Optional pixel [x, y, w, h] when focusing on a single part in view 0..3.
            instruction: Optional extra structural query guidance.
        """
        try:
            return perception.transcribe_3d(WORKSPACE, view=view, bbox=bbox, instruction=instruction)
        except Exception as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

    @mcp.tool()
    def diff(view: int = 0, against: str = "") -> str:
        """Compare 3D render against target view (0..3) or check whole-object regression against a snapshot.

        Args:
            view: Turntable angle index 0=45°, 1=135°, 2=225°, 3=315°.
            against: Optional workspace montage path (e.g. 'render_best.png') for BETTER/WORSE/SAME check.
        """
        try:
            if against.strip():
                tgt = WORKSPACE / "target.png"
                cur = WORKSPACE / "render.png"
                prev = perception.resolve_workspace_image(WORKSPACE, against.strip())
                if not cur.is_file():
                    return "render.png does not exist yet — run `python render.py` first."
                verdict = perception.judge_regression(tgt, cur, prev)
                return f"{verdict} (compared current render.png vs {against.strip()})"
            v = max(0, min(3, int(view)))
            tag = config.VIEW_TAGS[v]
            az = config.VIEW_AZIMUTHS[v]
            tv = WORKSPACE / f"target_{tag}.png"
            rv = WORKSPACE / f"render_{tag}.png"
            if not rv.is_file():
                return json.dumps({"error": f"render_{tag}.png missing — run `python render.py` first."})
            diffs = perception.diff_pairwise_crops(tv, rv, WORKSPACE, only_top=True, prefix=f"v{v}")
            if not diffs:
                return f"view {v} ({az}°): 0 prominent differences."
            d = diffs[0]
            return json.dumps({"view": v, "azimuth_deg": az, **d}, ensure_ascii=False)
        except Exception as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

elif TASK == "svg":

    @mcp.tool()
    def transcribe(instruction: str = "", bbox: list[float] | None = None, on: str = "target") -> str:
        """Extract holistic hierarchical layout skeleton as a coordinate-free JSON structure tree."""
        try:
            return perception.transcribe_2d(WORKSPACE, instruction=instruction, bbox=bbox, on=on)
        except Exception as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

    @mcp.tool()
    def diff(mode: str = "visual") -> str:
        """Report the single most visually prominent mismatch between target.png and render.png with crops."""
        try:
            tgt = WORKSPACE / "target.png"
            rnd = WORKSPACE / "render.png"
            if not rnd.is_file():
                return json.dumps({"error": "render.png missing — run `python render.py` first."})
            diffs = perception.diff_pairwise_crops(tgt, rnd, WORKSPACE, only_top=True, prefix="svg_diff")
            return json.dumps({"differences": diffs}, ensure_ascii=False)
        except Exception as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

else:  # html

    @mcp.tool()
    def transcribe(instruction: str = "", bbox: list[float] | None = None, on: str = "target") -> str:
        """Extract holistic document skeleton as a coordinate-free JSON container tree."""
        try:
            return perception.transcribe_2d(WORKSPACE, instruction=instruction, bbox=bbox, on=on)
        except Exception as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

    @mcp.tool()
    def diff(focus: str = "", reference: str = "target", candidate: str = "render") -> str:
        """Compare reference and candidate images and return differences ranked by visual prominence."""
        try:
            diffs = perception.diff_html(WORKSPACE, focus=focus, reference=reference, candidate=candidate)
            return json.dumps({"differences": diffs}, ensure_ascii=False)
        except Exception as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)


if __name__ == "__main__":
    mcp.run()

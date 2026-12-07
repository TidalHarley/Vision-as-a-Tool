"""The Five Atomic Visual Actions of VHarness (Vision-as-a-Tool).

Implements the exact backend prompts and coordinate handling described in
Appendix A.4.1 of "Vision-as-a-Tool: Visual Harness for Multimodal Agentic Coding":

  1. transcribe — Holistic layout structure tree (HTML/SVG) or multi-view 3D draft (3D)
  2. grep       — Visual element localization returning tight pixel bounding boxes
  3. inspect    — Fine-grained observation (exact text + typography or visual description + sampled #RRGGBB)
  4. align      — Cross-modal visual assertion verification -> {match: true|false}
  5. diff       — Target-vs-render discrepancy detection (prominence-ranked or pairwise bbox+crop)
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from PIL import Image

from vharness import config
from vharness.backends import llm

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


def resolve_workspace_image(workspace: Path, on: str, default_target: str = "target.png") -> Path:
    """Confine image access strictly inside the case workspace."""
    ws = Path(workspace).resolve()
    if not isinstance(on, str) or not on.strip():
        on = "target"
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", on):
        raise ValueError("Image inputs must be local workspace paths, not external URLs.")
    mapped = {"target": default_target, "render": "render.png"}.get(on.strip(), on.strip())
    cand = (ws / mapped).resolve()
    if not cand.is_relative_to(ws):
        raise ValueError("Image path escapes the case workspace.")
    if cand.suffix.lower() not in _IMAGE_EXTS:
        raise ValueError(f"Unsupported image extension: {cand.suffix}")
    if not cand.is_file():
        raise FileNotFoundError(f"Workspace image does not exist: {mapped}")
    return cand


def image_size(path: Path) -> tuple[int, int]:
    with Image.open(path) as im:
        return im.size


def crop_region(src: Path, bbox_px: list[float], dst: Path) -> Path:
    x, y, w, h = bbox_px
    with Image.open(src) as im:
        im = im.convert("RGB")
        W, H = im.size
        x0, y0 = max(0, int(math.floor(x))), max(0, int(math.floor(y)))
        x1, y1 = min(W, int(math.ceil(x + w))), min(H, int(math.ceil(y + h)))
        dst.parent.mkdir(parents=True, exist_ok=True)
        im.crop((x0, y0, max(x0 + 1, x1), max(y0 + 1, y1))).save(dst)
    return dst


def norm1000_to_px_xywh(box: Any, width: int, height: int) -> list[int] | None:
    """Convert [y_min, x_min, y_max, x_max] normalized in 0..1000 to pixel [x, y, w, h]."""
    if not isinstance(box, list) or len(box) != 4:
        return None
    if any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in box):
        return None
    y0, x0, y1, x1 = [max(0.0, min(1000.0, float(v))) for v in box]
    if y1 <= y0 or x1 <= x0:
        return None
    left, top = int(x0 * width / 1000.0), int(y0 * height / 1000.0)
    right = min(width, math.ceil(x1 * width / 1000.0))
    bottom = min(height, math.ceil(y1 * height / 1000.0))
    return [left, top, max(1, right - left), max(1, bottom - top)]


def region_dominant_color(src: Path) -> str:
    """Deterministic dominant RGB color of a region as #RRGGBB."""
    with Image.open(src) as im:
        im = im.convert("RGB")
        small = im.resize((min(im.width, 96) or 1, min(im.height, 96) or 1))
        q = small.quantize(colors=8)
        counts = q.getcolors() or []
        if not counts:
            return "#000000"
        idx = max(counts, key=lambda c: c[0])[1]
        pal = q.getpalette()
        r, g, b = pal[idx * 3 : idx * 3 + 3]
    return f"#{r:02X}{g:02X}{b:02X}"


def _strip_fences(s: str) -> str:
    s = s.strip()
    if s.startswith("```"):
        nl = s.find("\n")
        s = s[nl + 1 :] if nl != -1 else s[3:]
        if s.rstrip().endswith("```"):
            s = s.rstrip()[:-3]
    return s.strip()


# ── Action 1: grep ──────────────────────────────────────────────────────────

GREP_PROMPT = """\
This is a {w}x{h}px image. Find EVERY element that matches this query: "{query}".
For each match return its category and a tight bounding box.
Use your standard bounding-box convention: [y_min, x_min, y_max, x_max] with each value NORMALIZED to the 0-1000 range (NOT pixels). Reply STRICT JSON array only:
[{"category": "text|photo|logo|icon|chart|illustration|shape|other", "bbox": [y_min, x_min, y_max, x_max], "text": "<exact text if category=text, else empty>", "confidence": <0..1>}]
Return [] if nothing matches."""


def grep(workspace: Path, query: str, on: str = "target", task: str = "html") -> list[dict[str, Any]]:
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Provide a specific non-empty query for grep.")
    default_tgt = "target_005.png" if task == "3d" else "target.png"
    img = resolve_workspace_image(workspace, on, default_target=default_tgt)
    w, h = image_size(img)
    prompt = GREP_PROMPT.replace("{w}", str(w)).replace("{h}", str(h)).replace("{query}", query.strip())
    res = llm.vision_json(prompt, [img], full_res=True)
    out: list[dict[str, Any]] = []
    if isinstance(res, list):
        for item in res:
            if not isinstance(item, dict):
                continue
            px = norm1000_to_px_xywh(item.get("bbox"), w, h)
            if px is None:
                continue
            row: dict[str, Any] = {
                "category": str(item.get("category", "other")),
                "bbox": px,
            }
            txt = str(item.get("text", "")).strip()
            if txt:
                row["text"] = txt
            try:
                row["confidence"] = round(float(item["confidence"]), 2)
            except (KeyError, TypeError, ValueError):
                pass
            out.append(row)
    return out


# ── Action 2: inspect ───────────────────────────────────────────────────────

INSPECT_TEXT_HTML_PROMPT = """\
Transcribe EXACTLY the text visible in this image, preserving line breaks and reading order. Then, on a NEW final line, report this text's TYPOGRAPHY, choosing from these fixed vocabularies:
  family: serif | slab-serif | sans-geometric | sans-humanist | sans-grotesque | monospace | display | script
  weight: thin | light | regular | medium | semibold | bold | black
  width:  condensed | normal | expanded
  slant:  italic | normal
and the text's INK colour as #RRGGBB (the colour of the letters themselves, NOT the background). Format that final line EXACTLY as:
[type] family: <f> · weight: <w> · width: <wd> · slant: <s> · text-colour: #RRGGBB
Output ONLY the transcribed text, then that single [type] line. No other commentary."""

INSPECT_TEXT_PLAIN_PROMPT = (
    "Transcribe EXACTLY the text visible in this image, preserving line breaks and reading order. "
    "Reply with the raw text only, no commentary."
)

INSPECT_IMAGE_PROMPT = (
    "Describe this visual element in detail: what it depicts, its colours, shapes, internal structure, "
    "and any embedded text. Be concrete."
)


def inspect(
    workspace: Path,
    fmt: str = "text",
    bbox: list[float] | None = None,
    on: str = "target",
    task: str = "html",
) -> str:
    if fmt not in ("text", "image"):
        raise ValueError("format must be 'text' or 'image'.")
    default_tgt = "target_005.png" if task == "3d" else "target.png"
    src = resolve_workspace_image(workspace, on, default_target=default_tgt)
    img = src
    tmp_crop: Path | None = None
    if bbox is not None:
        tmp_crop = Path(workspace) / ".vharness_tmp" / "_inspect_crop.png"
        crop_region(src, bbox, tmp_crop)
        img = tmp_crop
    try:
        if fmt == "text":
            prompt = INSPECT_TEXT_HTML_PROMPT if task == "html" else INSPECT_TEXT_PLAIN_PROMPT
        else:
            prompt = INSPECT_IMAGE_PROMPT
        desc = llm.vision_text(prompt, [img])
        dom_col = region_dominant_color(img)
        return f"{desc}\n[measure] dominant colour of this region (sampled): {dom_col}"
    finally:
        if tmp_crop is not None:
            tmp_crop.unlink(missing_ok=True)


# ── Action 3: align ─────────────────────────────────────────────────────────

ALIGN_PROMPT = """\
Does the following text match the text/content shown in this image region? Judge by meaning + wording, ignore font.
Reply STRICT JSON only: {"match": true|false}.
Text: {text}"""


def align(
    workspace: Path,
    text: str,
    bbox: list[float] | None = None,
    on: str = "target",
    task: str = "html",
) -> dict[str, Any]:
    default_tgt = "target_005.png" if task == "3d" else "target.png"
    src = resolve_workspace_image(workspace, on, default_target=default_tgt)
    img = src
    tmp_crop: Path | None = None
    if bbox is not None:
        tmp_crop = Path(workspace) / ".vharness_tmp" / "_align_crop.png"
        crop_region(src, bbox, tmp_crop)
        img = tmp_crop
    try:
        res = llm.vision_json(ALIGN_PROMPT.replace("{text}", text), [img])
        matched = bool(res.get("match")) if isinstance(res, dict) else bool(res is True)
        return {"match": matched}
    finally:
        if tmp_crop is not None:
            tmp_crop.unlink(missing_ok=True)


# ── Action 4: transcribe ────────────────────────────────────────────────────

TRANSCRIBE_2D_PROMPT = """\
Your ONLY job is to recover the page SKELETON that the builder must write BEFORE inserting any text, image, number, or other content. Decide only: what the page's major regions are, in what order they read, which regions sit side by side, and how content flows inside each region. This is a real document structure, not an element-placement plan. You do NOT write code, and you do NOT output any coordinates, sizes, colours, or fonts.

Output the SKELETON as a STRUCTURE TREE in STRICT JSON, and nothing else:
  {"layout": "flow|row|grid", "children": [ ... ]}
where each entry in "children" is ONE of:
  - a LEAF describing a content block or graphic slot: {"block": "<short role label>"} or {"graphic": "<short graphic role>"}
  - a nested REGION CONTAINER: {"layout": "flow|row|grid", "children": [ ... ]} (a "grid" container ALSO carries "rows": <int> and "cols": <int>)"""

TRANSCRIBE_3D_FULL_PROMPT = """\
You are given {n} rendered views of ONE object on a turntable: azimuth {az} degrees,
in that order, same camera height and distance. They are the SAME object seen from
different sides-- a single view loses depth, so CROSS-CHECK the views to decide
the real 3D shape (a circle in one view can be a sphere, a disc, or a cylinder
seen end-on; the other views disambiguate it). Your ONLY job is to recover the 3D
object’s structural decomposition before any code is written. Identify the major
geometric parts, their primitive shapes, relative spatial arrangement, proportions,
and observed surface colours/materials across views. You do NOT write code. Output
the 3D structure as a hierarchical JSON specification of parts, spatial relations, and
material attributes."""

TRANSCRIBE_3D_PART_PROMPT = """\
You are given ONE region cropped from view {v} (azimuth {azv} degrees) of a 3D object.
Your ONLY job is to recover the structural decomposition of the PART visible in this
region before any code is written. Identify its primitive shapes, sub-parts, relative
proportions, spatial orientation, and observed surface colours/materials. You do NOT
write code. Output the part's 3D structure as a hierarchical JSON specification of
sub-parts, spatial relations, and material attributes."""


def transcribe_2d(
    workspace: Path,
    instruction: str = "",
    bbox: list[float] | None = None,
    on: str = "target",
) -> str:
    src = resolve_workspace_image(workspace, on)
    img = src
    tmp_crop: Path | None = None
    if bbox is not None:
        tmp_crop = Path(workspace) / ".vharness_tmp" / "_transcribe_crop.png"
        crop_region(src, bbox, tmp_crop)
        img = tmp_crop
    try:
        prompt = TRANSCRIBE_2D_PROMPT
        if instruction.strip():
            prompt += f"\n\nExtra guidance:\n{instruction.strip()}"
        out = llm.vision_text(prompt, [img], full_res=True, max_tokens=config.GROUNDING_MAX_TOKENS)
        return _strip_fences(out)
    finally:
        if tmp_crop is not None:
            tmp_crop.unlink(missing_ok=True)


def transcribe_3d(
    workspace: Path,
    view: int = -1,
    bbox: list[float] | None = None,
    instruction: str = "",
) -> str:
    ws = Path(workspace).resolve()
    tags = config.VIEW_TAGS
    azis = config.VIEW_AZIMUTHS
    tmp_crop: Path | None = None
    try:
        if view < 0:
            imgs = [ws / f"target_{t}.png" for t in tags if (ws / f"target_{t}.png").is_file()]
            if not imgs:
                raise FileNotFoundError("No target_0XX.png views found in workspace.")
            prompt = TRANSCRIBE_3D_FULL_PROMPT.replace("{n}", str(len(imgs))).replace(
                "{az}", "/".join(str(a) for a in azis[: len(imgs)])
            )
        else:
            v = max(0, min(len(tags) - 1, int(view)))
            src = ws / f"target_{tags[v]}.png"
            if not src.is_file():
                raise FileNotFoundError(f"Missing reference view: {src.name}")
            img = src
            if bbox is not None:
                tmp_crop = ws / ".vharness_tmp" / "_transcribe_3d_crop.png"
                crop_region(src, bbox, tmp_crop)
                img = tmp_crop
            imgs = [img]
            prompt = TRANSCRIBE_3D_PART_PROMPT.replace("{v}", str(v)).replace("{azv}", str(azis[v]))
        if instruction.strip():
            prompt += f"\n\nExtra guidance:\n{instruction.strip()}"
        out = llm.vision_text(prompt, imgs, full_res=True, max_tokens=config.GROUNDING_MAX_TOKENS)
        return _strip_fences(out)
    finally:
        if tmp_crop is not None:
            tmp_crop.unlink(missing_ok=True)


# ── Action 5: diff ──────────────────────────────────────────────────────────

DIFF_PROMINENCE_PROMPT = """\
Image 1 = the REFERENCE. Image 2 = the CANDIDATE reproduction of it. Report the ways the candidate DIFFERS from the reference, RANKED BY VISUAL PROMINENCE — the order a viewer notices them: overall STRUCTURE / layout / architecture and the most prominent elements FIRST; finer, tail-end details LAST. Report macro before micro; do NOT let trivial micro details precede or crowd out the macro ones (you MAY still list micro differences, at the end). Cover: layout / column organisation, presence or absence of prominent elements, dominant / background colours, obvious size or prominence mismatches, text or label DOUBLING / GHOSTING, and overall faithfulness.{focus}
Reply STRICT JSON array only, MOST-PROMINENT FIRST: [{"where":"<element / area>","what":"<the difference>","prominence":"high|medium|low"}]. Return [] if the two match."""

DIFF_PAIRWISE_PROMPT = """\
Image 1 = the TARGET. Image 2 = a REPRODUCTION of it (a render at the SAME canvas size). Compare shapes & geometry, colours, layout & proportions, object presence / completeness, text fidelity, and depth / occlusion. {mode} For EACH mismatch give a PAIR of boxes, because a misrendered element does NOT sit at the same coordinates in the two images:
  - "tag": 2-5 words naming the element (e.g. "blue cube", "pie chart", "tilted Step 03 label").
  - "reason": concise description of what differs.
  - "target_bbox": where that element is in the TARGET (image 1), [y_min,x_min,y_max,x_max] normalized 0-1000.
  - "render_bbox": where the reproduction's attempt at it is in the RENDER (image 2), same format; use null if it is MISSING from the render.
Reply STRICT JSON array only: [{"tag": "...", "reason": "...", "target_bbox": [y, x, y, x], "render_bbox": [y, x, y, x]}]. Return [] if the content already matches the target well."""

PAIRWISE_BETTER_PROMPT = (
    "Image 1 = the TARGET. Image 2 = reproduction A. Image 3 = reproduction B. Judged ONLY on overall "
    "faithfulness to the TARGET (layout, shapes, colours, completeness), which reproduction is BETTER? "
    'Reply STRICT JSON only: {"better":"A|B|same"}.'
)


def diff_html(
    workspace: Path,
    focus: str = "",
    reference: str = "target",
    candidate: str = "render",
) -> list[dict[str, Any]]:
    ref_img = resolve_workspace_image(workspace, reference)
    cand_img = resolve_workspace_image(workspace, candidate)
    focus_tail = f"\nFOCUS: concentrate ONLY on this aspect qualitatively: {focus.strip()}" if focus.strip() else ""
    res = llm.vision_json(DIFF_PROMINENCE_PROMPT.replace("{focus}", focus_tail), [ref_img, cand_img])
    return [d for d in res if isinstance(d, dict)] if isinstance(res, list) else []


def diff_pairwise_crops(
    target_img: Path,
    render_img: Path,
    workspace: Path,
    *,
    only_top: bool = True,
    prefix: str = "diff",
) -> list[dict[str, Any]]:
    mode = (
        "Report ONLY the SINGLE most visually prominent mismatch — the one thing most worth fixing first."
        if only_top
        else "Report EVERY genuine visible mismatch, including subtle ones."
    )
    res = llm.vision_json(DIFF_PAIRWISE_PROMPT.replace("{mode}", mode), [target_img, render_img], full_res=True)
    if not isinstance(res, list):
        return []
    if only_top:
        res = res[:1]
    tw, th = image_size(target_img)
    rw, rh = image_size(render_img)
    diffs_dir = Path(workspace).resolve() / "diffs"
    diffs_dir.mkdir(parents=True, exist_ok=True)
    out: list[dict[str, Any]] = []
    for i, item in enumerate(res):
        if not isinstance(item, dict):
            continue
        tpx = norm1000_to_px_xywh(item.get("target_bbox"), tw, th)
        rpx = norm1000_to_px_xywh(item.get("render_bbox"), rw, rh) if item.get("render_bbox") is not None else None
        if tpx is None and rpx is None:
            continue
        rec: dict[str, Any] = {
            "tag": str(item.get("tag", "region"))[:60],
            "reason": str(item.get("reason", "")),
            "target_bbox": tpx,
            "render_bbox": rpx,
        }
        if tpx is not None:
            tc = diffs_dir / f"{prefix}_{i}_target.png"
            crop_region(target_img, tpx, tc)
            rec["target_crop"] = f"diffs/{tc.name}"
        if rpx is not None or tpx is not None:
            rc = diffs_dir / f"{prefix}_{i}_render.png"
            crop_region(render_img, rpx or tpx, rc)
            rec["render_crop"] = f"diffs/{rc.name}"
        out.append(rec)
    return out


def judge_regression(target_img: Path, current_img: Path, previous_img: Path) -> str:
    res = llm.vision_json(PAIRWISE_BETTER_PROMPT, [target_img, current_img, previous_img])
    v = str(res.get("better", "")).strip().upper() if isinstance(res, dict) else ""
    return "BETTER" if v == "A" else ("WORSE" if v == "B" else "SAME")

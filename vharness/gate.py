"""Task-specific source audits and admission gates for HTML, SVG, and 3D."""
from __future__ import annotations

import ast
import json
import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from PIL import Image

from vharness import config
from vharness.backends import perception
from vharness.backends.browser import BrowserSession

DOM_AUDIT_JS = r"""() => {
  const roots = [...document.querySelectorAll('div.page')], issues = [], texts = [];
  if (roots.length !== 1) return {source_issues: [{kind: 'source', detail: 'Exactly one div.page is required.'}], texts: []};
  const root = roots[0], r = root.getBoundingClientRect();
  if (root.parentElement !== document.body) issues.push({kind: 'source', detail: 'div.page must be a direct child of body.'});
  const skip = n => ['SCRIPT','STYLE','TEMPLATE','HEAD','TITLE','META','LINK','NOSCRIPT'].includes(n.tagName);
  const visible = el => {
    const s = getComputedStyle(el); let opacity = 1;
    for (let n = el; n; n = n.parentElement) {
      const c = getComputedStyle(n);
      if (c.display === 'none') return false;
      opacity *= Number(c.opacity);
    }
    return opacity > 0 && s.visibility !== 'hidden' && s.visibility !== 'collapse';
  };
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let node;
  while (node = walker.nextNode()) {
    const text = node.textContent.replace(/\s+/g, ' ').trim(), el = node.parentElement;
    if (!text || !el || skip(el) || el.closest('script,style,template,noscript')) continue;
    const range = document.createRange(); range.selectNodeContents(node);
    const boxes = [...range.getClientRects()].filter(b => b.width > 0 && b.height > 0);
    if (!root.contains(el)) {
      if (visible(el) && boxes.length) issues.push({kind: 'source', detail: 'Visible content outside .page: ' + text.slice(0, 100)});
      continue;
    }
    const s = getComputedStyle(el);
    const transparent = /rgba\([^)]*,\s*0\s*\)/.test(s.color) || s.color === 'transparent';
    const gradientText = (s.backgroundClip === 'text' || s.webkitBackgroundClip === 'text') && s.backgroundImage !== 'none';
    const hidden = !visible(el) || !boxes.length || (transparent && !gradientText) || parseFloat(s.fontSize) < 4;
    if (hidden) issues.push({kind: 'source', detail: 'Hidden or micro-sized DOM text: ' + text.slice(0, 100)});
    if (['absolute', 'fixed'].includes(s.position)) issues.push({kind: 'source', detail: 'Text block is individually absolutely positioned: ' + text.slice(0, 100)});
    texts.push({text, hidden, tag: el.tagName.toLowerCase()});
  }
  for (const img of root.querySelectorAll('img')) {
    const s = getComputedStyle(img);
    if (['absolute', 'fixed'].includes(s.position)) issues.push({kind: 'source', detail: 'Image is individually absolutely positioned.'});
    if (!img.complete || img.naturalWidth === 0) issues.push({kind: 'source', detail: 'Image failed to load: ' + img.getAttribute('src')});
  }
  return {source_issues: issues, texts, page_size: [r.width, r.height]};
}"""


def audit_html_source(code_path: Path) -> list[dict[str, Any]]:
    ws = code_path.parent
    if not code_path.is_file():
        return [{"kind": "source", "detail": "Missing code.html"}]
    source = code_path.read_text(encoding="utf-8", errors="replace")
    inv_path = ws / "provided_assets.json"
    inventory = json.loads(inv_path.read_text(encoding="utf-8")) if inv_path.is_file() else []
    allowed = {a["src"] for a in inventory}
    issues: list[dict[str, Any]] = []

    class _HTMLAudit(HTMLParser):
        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            values = dict(attrs)
            if tag == "img":
                src = unquote(values.get("src") or "").removeprefix("./")
                if src not in allowed:
                    issues.append({"kind": "source", "detail": f"Image not in provided_assets.json: {src}"})
            if tag in {"link", "iframe", "object", "embed"} or (tag == "script" and values.get("src")):
                issues.append({"kind": "source", "detail": "External CSS/JS or embedded frames are forbidden."})

    _HTMLAudit().feed(source)
    if re.search(r"@(?:import|font-face)\b", source, re.I):
        issues.append({"kind": "source", "detail": "External stylesheets and web fonts are forbidden."})
    return issues


def render_html(code_path: Path, output_png: Path) -> dict[str, Any]:
    ws = code_path.parent
    with Image.open(ws / "target.png") as im:
        w, h = im.size
    inv_path = ws / "provided_assets.json"
    inventory = json.loads(inv_path.read_text(encoding="utf-8")) if inv_path.is_file() else []
    allowed = {code_path.resolve(), *((ws / a["src"]).resolve() for a in inventory)}
    bs = BrowserSession(viewport_w=w + 4, viewport_h=h + 4, device_scale=1.0)

    def _route(route):
        u = urlsplit(route.request.url)
        p = Path(unquote(u.path.lstrip("/") if os.name == "nt" and u.path.startswith("/") and ":" in u.path[:4] else u.path)).resolve() if u.scheme == "file" else None
        if p in allowed or u.scheme == "about":
            route.continue_()
        else:
            route.abort()

    import os
    bs._ctx.route("**/*", _route)
    try:
        bs._load(code_path)
        if bs._page.locator("div.page").count() != 1:
            return {"source_issues": [{"kind": "source", "detail": "Exactly one <div class='page'> is required."}], "texts": []}
        audit = bs._page.evaluate(DOM_AUDIT_JS)
        audit["source_issues"] = audit_html_source(code_path) + audit["source_issues"]
        bs._page.locator("div.page").screenshot(path=str(output_png))
        return audit
    finally:
        bs.close()


def audit_svg_source(code_path: Path) -> list[dict[str, Any]]:
    if not code_path.is_file():
        return [{"kind": "source", "detail": "Missing code.svg"}]
    try:
        source = code_path.read_text(encoding="utf-8")
        root = ET.fromstring(source)
    except Exception as exc:
        return [{"kind": "source", "detail": f"Invalid standalone SVG XML: {exc}"}]
    issues: list[dict[str, Any]] = []
    local = lambda t: str(t).split("}")[-1].lower()
    if local(root.tag) != "svg":
        issues.append({"kind": "source", "detail": "Document root must be <svg>."})
    for elem in root.iter():
        name = local(elem.tag)
        if name in {"image", "foreignobject", "script"}:
            issues.append({"kind": "source", "detail": f"<{name}> is forbidden in pure-vector SVG."})
        for k, v in elem.attrib.items():
            if local(k) in {"href", "src"} and v and not v.startswith("#"):
                issues.append({"kind": "source", "detail": f"External or data-URI reference forbidden: {k}"})
    return issues


SVG_TEXT_AUDIT_JS = r"""() => [...document.querySelectorAll('text')].map(el => {
  const b = el.getBoundingClientRect(), s = getComputedStyle(el);
  let opacity = 1, hidden = false;
  for (let n = el; n && n instanceof Element; n = n.parentElement) {
    const c = getComputedStyle(n);
    opacity *= Number(c.opacity);
    hidden ||= c.display === 'none' || c.visibility === 'hidden' || c.visibility === 'collapse';
  }
  const text = el.textContent.trim();
  return {
    text,
    hidden: !!text && (hidden || opacity <= 0 || Number(s.fillOpacity) <= 0 || s.fill === 'transparent' ||
      s.fill === 'rgba(0, 0, 0, 0)' || (s.fill === 'none' && s.stroke === 'none') ||
      b.width <= 0 || b.height <= 0 || parseFloat(s.fontSize) < 4)
  };
})"""


def render_svg(code_path: Path, output_png: Path) -> list[dict[str, Any]]:
    ws = code_path.parent
    with Image.open(ws / "target.png") as im:
        w, h = im.size
    bs = BrowserSession(viewport_w=w + 4, viewport_h=h + 4, device_scale=1.0)
    try:
        bs.render(code_path, output_png, selector="svg")
        measures = bs._page.evaluate(SVG_TEXT_AUDIT_JS)
        return [
            {"kind": "source", "detail": f"Hidden or micro-sized SVG text: {m['text'][:100]}"}
            for m in measures
            if m.get("hidden")
        ]
    finally:
        bs.close()


FORBIDDEN_3D_PATTERNS = (
    (r"\bbpy\.app\.handlers\b", "bpy.app.handlers is forbidden (no per-frame/render camera callbacks)."),
    (r"\bscene\.camera\b", "Reading scene.camera is forbidden (geometry must be view-independent)."),
    (r"\bShaderNodeCameraData\b", "ShaderNodeCameraData is forbidden."),
    (r"\bhide_render\b", "Per-view hide_render toggling is forbidden."),
)


def audit_3d_source(code_path: Path) -> list[dict[str, Any]]:
    if not code_path.is_file():
        return [{"kind": "integrity", "detail": "Missing code.py"}]
    src = code_path.read_text(encoding="utf-8", errors="replace")
    try:
        ast.parse(src)
    except SyntaxError as exc:
        return [{"kind": "source", "detail": f"Python syntax error in code.py: {exc}"}]
    issues: list[dict[str, Any]] = []
    for pat, msg in FORBIDDEN_3D_PATTERNS:
        if re.search(pat, src):
            issues.append({"kind": "integrity", "detail": msg})
    return issues


def check_gate(workspace: Path, task: str, epoch: int = 0) -> dict[str, Any]:
    """Run task-specific source + canvas + pairwise visual verification gate."""
    ws = Path(workspace).resolve()
    issues: list[dict[str, Any]] = []

    if task == "html":
        audit = render_html(ws / "code.html", ws / "render.png")
        issues.extend(audit.get("source_issues", []))
        if (ws / "render.png").is_file():
            tw, th = perception.image_size(ws / "target.png")
            rw, rh = perception.image_size(ws / "render.png")
            if abs(rw - tw) > config.CANVAS_TOL_PX or abs(rh - th) > config.CANVAS_TOL_PX:
                issues.append({"kind": "canvas", "detail": f"Rendered .page is {rw}x{rh}px; target is {tw}x{th}px."})
            if not issues:
                issues.extend(perception.diff_pairwise_crops(ws / "target.png", ws / "render.png", ws, only_top=False, prefix=f"gate_{epoch}"))

    elif task == "svg":
        issues.extend(audit_svg_source(ws / "code.svg"))
        if not issues:
            issues.extend(render_svg(ws / "code.svg", ws / "render.png"))
            tw, th = perception.image_size(ws / "target.png")
            rw, rh = perception.image_size(ws / "render.png")
            if abs(rw - tw) > config.CANVAS_TOL_PX or abs(rh - th) > config.CANVAS_TOL_PX:
                issues.append({"kind": "canvas", "detail": f"Rendered SVG is {rw}x{rh}px; target is {tw}x{th}px."})
            if not issues:
                issues.extend(perception.diff_pairwise_crops(ws / "target.png", ws / "render.png", ws, only_top=False, prefix=f"gate_{epoch}"))

    elif task == "3d":
        issues.extend(audit_3d_source(ws / "code.py"))
        if not issues:
            for v, tag in enumerate(config.VIEW_TAGS):
                tv = ws / f"target_{tag}.png"
                rv = ws / f"render_{tag}.png"
                if not rv.is_file():
                    issues.append({"kind": "render", "detail": f"Missing rendered view {rv.name} — run `python render.py`."})
                    continue
                v_diffs = perception.diff_pairwise_crops(tv, rv, ws, only_top=True, prefix=f"gate_e{epoch}_v{v}")
                for d in v_diffs:
                    issues.append({"kind": "visual", "view": v, "azimuth": config.VIEW_AZIMUTHS[v], **d})

    return {"passed": len(issues) == 0, "issues": issues}

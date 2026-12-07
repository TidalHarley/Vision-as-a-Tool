"""Headless-browser backend (Playwright) — domain-agnostic, copied from
pdf2html-v2. Powers render / inspect / measure.  All geometry in CSS px.
①把 HTML 渲染成截图；
②读渲染后每个元素的精确像素框
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

_INSPECT_JS = r"""
(rootSel) => {
  function round(x){ return Math.round(x * 100) / 100; }
  const pg = document.querySelector(rootSel) || document.documentElement;
  const pr = pg ? pg.getBoundingClientRect() : {left: 0, top: 0};
  const out = [];
  // id'd elements, data-gt text bindings (HTML <span>, SVG <text>), and images.
  for (const el of document.querySelectorAll('[id],[data-gt],img,image')) {
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    const lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.2;
    out.push({
      id: el.id || el.getAttribute('data-gt') || '',
      gt: el.getAttribute('data-gt') || null,
      tag: el.tagName.toLowerCase(),
      bbox: [round(r.left - pr.left), round(r.top - pr.top), round(r.width), round(r.height)],
      parent: el.parentElement ? (el.parentElement.id || null) : null,
      font_size: cs.fontSize,
      color: cs.color,
      opacity: cs.opacity,
      visibility: cs.visibility,
      lines: Math.max(1, Math.round(r.height / lh)),
      text: (el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 160),
    });
  }
  return out;
}
"""

_MEASURE_JS = r"""
(args) => {
  const el = document.getElementById(args.id);
  if (!el) return {error: 'no such id: ' + args.id};
  const r = el.getBoundingClientRect();
  const cs = getComputedStyle(el);
  switch (args.metric) {
    case 'bbox':
      return {value: [r.left, r.top, r.width, r.height].map(v => Math.round(v*100)/100)};
    case 'line_count': {
      const lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.2;
      return {value: Math.max(1, Math.round(r.height / lh))};
    }
    case 'color':       return {value: cs.color};
    case 'background':   return {value: cs.backgroundColor};
    case 'font_size':   return {value: cs.fontSize};
    case 'overflow':
      return {value: el.scrollHeight > el.clientHeight + 1 ||
                     el.scrollWidth  > el.clientWidth  + 1};
    default: return {error: 'unknown metric: ' + args.metric};
  }
}
"""

# Every text-bearing element (has its OWN direct text node), regardless of id —
# this is what diff(spatial) binds grounded TARGET text to: by data-gt id first
# (relative/flow HTML carries no shared element ids, so the agent tags each
# grounded block with <span data-gt="block_N">), else by content. All bboxes are
# returned RELATIVE TO `.page` so the candidate frame matches the target frame
# (render.png is the `.page` screenshot) — no body-margin / centering offset.
_TEXT_BOXES_JS = r"""
(args) => {
  const rootSel = (args && args.rootSel) || '.page';
  const scanSel = (args && args.scanSel) || rootSel;
  function round(x){ return Math.round(x * 100) / 100; }
  const pg = document.querySelector(rootSel) || document.documentElement;
  const pr = pg ? pg.getBoundingClientRect() : {left: 0, top: 0};
  const scanRoot = document.querySelector(scanSel) || pg || document.body || document.documentElement;
  function isAbs(el){                          // el OR any ancestor up to root/body absolutely placed?
    let n = el;
    while (n && n !== pg && n !== document.body) {
      const p = getComputedStyle(n).position;
      if (p === 'absolute' || p === 'fixed') return true;
      n = n.parentElement;
    }
    return false;
  }
  const out = [];
  for (const el of scanRoot.querySelectorAll('*')) {
    let own = '';
    for (const n of el.childNodes) if (n.nodeType === 3) own += n.textContent;
    own = own.replace(/\s+/g, ' ').trim();
    if (!own) continue;                         // only leaf-ish text elements
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) continue;
    const cs = getComputedStyle(el);
    out.push({
      id: el.id || null,
      gt: el.getAttribute('data-gt') || null,
      tag: el.tagName.toLowerCase(),
      bbox: [round(r.left - pr.left), round(r.top - pr.top), round(r.width), round(r.height)],
      text: (el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 220),
      color: cs.color,
      abs_pos: isAbs(el),
    });
  }
  return out;
}
"""


# Every [data-gs]-tagged region (A2): the agent tags the MAIN visual regions with
# data-gs="shape_N" bound to the shape grounding; the gate checks their rendered bbox.
_SHAPE_BOXES_JS = r"""
(rootSel) => {
  function round(x){ return Math.round(x * 100) / 100; }
  const pg = document.querySelector(rootSel) || document.documentElement;
  const pr = pg ? pg.getBoundingClientRect() : {left: 0, top: 0};
  const out = [];
  for (const el of document.querySelectorAll('[data-gs]')) {
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) continue;
    out.push({
      gs: el.getAttribute('data-gs'),
      tag: el.tagName.toLowerCase(),
      bbox: [round(r.left - pr.left), round(r.top - pr.top), round(r.width), round(r.height)],
    });
  }
  return out;
}
"""


class BrowserSession:
    """Owns one Chromium page; reused for every render/inspect/measure call."""

    def __init__(self, viewport_w: int = 1224, viewport_h: int = 1584,
                 device_scale: float = 1.0) -> None:
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=True)
        self._ctx = self._browser.new_context(
            viewport={"width": int(viewport_w), "height": int(viewport_h)},
            device_scale_factor=float(device_scale),
        )
        self._page = self._ctx.new_page()

    def _load(self, html_path: Path) -> None:
        self._page.goto(f"file://{Path(html_path).resolve().as_posix()}")
        self._page.wait_for_load_state("networkidle")

    def render(self, html_path: Path, out_png: Path, selector: str | None = ".page") -> Path:
        self._load(html_path)
        target = self._page.query_selector(selector) if selector else None
        if target is not None:
            target.screenshot(path=str(out_png))
        else:
            self._page.screenshot(path=str(out_png), full_page=True)
        return out_png

    def inspect(self, html_path: Path, root_sel: str = ".page") -> list[dict[str, Any]]:
        self._load(html_path)
        return self._page.evaluate(_INSPECT_JS, root_sel)

    def text_boxes(self, html_path: Path, root_sel: str = ".page",
                   scan_sel: str | None = None) -> list[dict[str, Any]]:
        """Every text-bearing element with its rendered bbox + text — for content-binding
        in diff(spatial). root_sel is the geometry origin (.page for HTML, svg for SVG);
        scan_sel is the element-scan root (html gate passes 'body' == v2.3.2; svg defaults to
        root_sel). Each box carries abs_pos (self/ancestor position:absolute|fixed)."""
        self._load(html_path)
        return self._page.evaluate(_TEXT_BOXES_JS,
                                   {"rootSel": root_sel, "scanSel": scan_sel or root_sel})

    def shape_boxes(self, html_path: Path, root_sel: str = "svg") -> list[dict[str, Any]]:
        """Every [data-gs]-tagged region with its rendered bbox — for the shape-geometry gate."""
        self._load(html_path)
        return self._page.evaluate(_SHAPE_BOXES_JS, root_sel)

    def measure(self, html_path: Path, element_id: str, metric: str) -> Any:
        self._load(html_path)
        res = self._page.evaluate(_MEASURE_JS, {"id": element_id, "metric": metric})
        if isinstance(res, dict) and "error" in res:
            raise ValueError(res["error"])
        return res["value"]

    def close(self) -> None:
        for closer in (self._ctx.close, self._browser.close, self._pw.stop):
            try:
                closer()
            except Exception:
                pass

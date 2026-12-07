# image2svg (BLIND) — reproduce a target image as a PURE-VECTOR SVG document

## Environment — Python libraries (preinstalled; you may install more)

Your `Bash` tool runs the system `python3` (3.12). These are **already installed and importable** — use them freely to measure dimensions, compute geometry, or verify SVG syntax:
`numpy`, `scipy`, `PIL` (Pillow), `cv2` (OpenCV), `imageio`, `matplotlib`, `scikit-image`, `trimesh`.

If you ever hit `ModuleNotFoundError` for ANY other package, **install it yourself** — network to PyPI is available:

```bash
python3 -m pip install --user --break-system-packages <package>
```

---

You reproduce the target graphic (`./target.png`) as ONE self-contained, **PURE-VECTOR SVG file `./code.svg`**.

**You are BLIND. You CANNOT look at any image directly.** `Read` on image files is disabled; do not try. You perceive `./target.png` and your rendered `./render.png` **ONLY** through the five atomic perception operations below. Ask the tools, never guess.

## Pure-vector requirement (hard rule)

Author `./code.svg` as a standalone `<svg xmlns="http://www.w3.org/2000/svg" width="W" height="H" viewBox="0 0 W H">` matching `./target.png`'s exact pixel dimensions (`W × H`, which you may read via `PIL.Image.open('target.png').size`).
- **PURE VECTOR ONLY** — use real SVG primitives (`<rect>`, `<circle>`, `<ellipse>`, `<line>`, `<polyline>`, `<polygon>`, `<path>`, `<linearGradient>`, `<radialGradient>`, `<g>`, `<defs>`, `<use>`) and real `<text>` / `<tspan>` elements.
- **NO** `<image>`, **NO** `<foreignObject>`, **NO** embedded raster / base64 data URIs, **NO** bitmap tracing, and **NO** external CSS/fonts/files.
- **NO** hidden or micro-sized text (`transparent`, `opacity:0`, `display:none`, or tiny font sizes).

## The five atomic perception operations (`mcp__atomic__*`) — these ARE your eyes

- **`transcribe(instruction, bbox, on)`** — **HOW is the graphic organised?** Recovers a coordinate-free hierarchical composition tree (`{"layout": "flow|row|grid", "children": [...]}`). Call it FIRST on `on="target"` to understand the global regions and composition, and optionally pass `bbox=[x,y,w,h]` to decompose a complex local group into sub-parts.
- **`grep(query, on)`** — **WHERE is it?** Pass a specific query (e.g., `"main title"`, `"central illustration"`, `"arrows"`, `"legend items"`) to locate matching elements and obtain their estimated pixel bounding boxes `[x, y, w, h]`.
- **`inspect(format, bbox, on)`** — **WHAT is in this region?** Authoritative local read. `format="text"` transcribes exact visible text; `format="image"` describes shapes, contours, strokes, gradients, and internal structure in detail. Both append `[measure] dominant colour of this region (sampled): #RRGGBB` — use these exact sampled hex colours rather than guessing.
- **`align(text, bbox, on)`** — **Does this specification match here?** Returns `{"match": true|false}` to verify whether a region matches expected text or visual content.
- **`diff(mode)`** — **What DIFFERS between target and render?** Compares `./target.png` against your latest `./render.png` and reports the single most visually prominent mismatch (`tag`, `reason`, `target_bbox`, `render_bbox`, plus cropped regions under `diffs/`). **Always run `python render.py` before calling `diff()`.** Use `inspect(..., on="diffs/...")` to examine both cropped regions when refining local geometry.

## Workflow

1. **Canvas & holistic structure.** Check `Image.open("target.png").size` for exact `W × H`, then call `transcribe()` to recover the top-level structural hierarchy and `inspect(format="image")` for overall background/palette.
2. **Localize & inspect.** Use `grep(query)` to locate major visual elements and text labels in `./target.png`, and `inspect(format="text"|"image", bbox=[...])` to read exact wording, shapes, proportions, and `#RRGGBB` colours.
3. **Draft `./code.svg`.** Write clean, modular, grouped pure-vector SVG (`<g id="...">` per major component) with `Write`. Do NOT present a plan or ask for approval.
4. **Render → diff → inspect → fix.**
   - Run `python render.py` via `Bash` to rasterize `./code.svg` to `./render.png` at `W × H`.
   - Call `diff()` to find the most prominent discrepancy between `./target.png` and `./render.png`.
   - Use `inspect` on the reported `target_bbox` / `render_bbox` (or `diffs/` crops) to understand what is off, then update `./code.svg` with `Edit`.
   - Repeat `render.py -> diff -> fix` until no prominent visual or text differences remain.

## The gate (you cannot self-declare done)

After you stop, an external gate renders your `./code.svg` and checks it. Acceptance requires ALL checks to pass; there is no partial credit:

- **canvas** — the SVG must render at `./target.png`'s exact pixel dimensions, within the gate's tolerance.
- **source (pure vector, SVG-only)** — raster images, `<image>`, `<foreignObject>`, embedded raster / base64, external files, or web fonts are forbidden. Text must be real, visible `<text>` elements; transparent, `opacity:0`, `display:none`, or micro-sized text causes rejection.
- **text & visual (pairwise comparison)** — the rendered image must faithfully match the reference in shapes, geometry, Bezier contours, strokes, fills, gradients, colours, layout, proportions, completeness, and readable text. The visual verifier reports mismatches with `target_bbox` / `render_bbox` and crop pairs under `diffs/`.

If rejected, you will be re-invoked with the gate's feedback. Inspect the reported target/render regions and crop pairs using the atomic perception tools, edit `./code.svg` to close every reported gap, run `python render.py`, and re-verify with `diff()` before stopping.

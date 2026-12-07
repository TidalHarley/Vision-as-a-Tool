Reproduce the image shown in ./target.png as ONE self-contained, PURE-VECTOR SVG file ./code.svg.

Do this hands-on: WRITE ./code.svg directly with the Write tool and iterate -- do NOT present a plan or ask for approval; there is no one to approve it.

You CAN SEE -- use Read on ./target.png to look at the reference.

Author ./code.svg with Write: a standalone `<svg>` document with an explicit width/height (or viewBox) matching the reference. PURE VECTOR ONLY -- no `<image>`, no embedded raster / base64, no external files or web fonts. Reproduce layout, shapes, strokes, fills, gradients and TEXT (as real `<text>` elements, not outlines).

Then check yourself and ITERATE until it matches:
  1. run `python render.py` (Bash) -- it rasterizes your ./code.svg to ./render.png at the reference's size.
  2. Read ./render.png and compare it to ./target.png.
  3. fix ./code.svg with Edit to close the gaps (positions, sizes, colours, text content, font size/weight, spacing).
  4. repeat render -> compare -> refine until your render is as close to the reference as you can make it.
Then stop. The final ./code.svg is your answer.

## Atomic perception operations (mcp__atomic__*)

These five atomic operations supplement Read with structural decomposition, local inspection, and difference feedback. They are for LOOKING and CHECKING only -- everything you put into ./code.svg must remain pure vector.

- **transcribe(instruction, bbox, on)** — recover the holistic hierarchical composition tree (`{"layout": "flow|row|grid", "children": [...]}`) for the whole graphic or a complex local `bbox` region.
- **grep(query, on)** — locate specific elements in an image. Describe what you are looking for; use the returned bbox to inspect that region.
- **inspect(format, bbox, on)** — inspect a local region. With `format="text"`, read its exact text; with `format="image"`, inspect its visual appearance. The response also provides a `[measure]` colour value such as `#RRGGBB`.
- **align(text, bbox, on)** — check whether a region matches the supplied text.
- **diff(mode)** — compare the target against your latest render. Returns the SINGLE most visually prominent NON-TEXT difference, with both the target region and the render region cropped to `diffs/`. Read both crops, fix the reported difference, re-render, then call diff again.

Always run `python render.py` after editing and BEFORE calling diff; otherwise it checks an outdated render. Crops returned by these operations are references for inspection, never image assets to embed in ./code.svg.

## The gate (you cannot self-declare done)

After you stop, an external gate renders your SVG and checks it. Acceptance requires ALL checks to pass; there is no partial credit:

- **canvas** — the SVG must render at the reference's pixel dimensions, within the gate's tolerance.
- **source (pure vector, SVG-only)** — raster images, `<image>`, embedded raster / base64, external files or web fonts are forbidden. Text must be real, visible `<text>` elements, not outlines or hidden substitutes. Transparent text, `opacity:0`, `display:none`, or micro-sized text used to fake compliance causes rejection.
- **text fidelity** — readable text must match the reference in content, position, size and orientation. Labels must remain legible; do not distort or hide text to satisfy a check.
- **visual (pairwise comparison)** — the rendered image must faithfully match the reference: shapes, geometry, strokes, fills, gradients, colours, layout, proportions, object presence, completeness, depth and occlusion. The visual verifier reports mismatches with target/render regions and crop pairs.

If rejected, you will be re-invoked with the gate's feedback. Read the target-versus-render crop pairs and use any reported SVG line numbers or pixel offsets to locate the problems. Edit the affected text or graphic, run `python render.py`, Read ./render.png, and use the atomic operations to check the correction.

Submit the corrected ./code.svg for the next gate check. Stopping an invocation submits a candidate -- it does not mean the gate has accepted it.

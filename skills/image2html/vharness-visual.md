Reproduce the page shown in ./target.png as ONE self-contained HTML file ./code.html. Every graphic on the page is already provided in ./assets/ -- see provided_assets.json for the file list and pixel sizes -- place them with <img> and size them with CSS.

Do this hands-on: WRITE ./code.html directly with the Write tool and iterate -- do NOT present a plan or ask for approval; there is no one to approve it.

You CAN SEE -- use Read on ./target.png to look at the reference.

Work in TWO PASSES: FIRST Write the skeleton -- the `<div class="page">` with empty containers for the page's regions, in reading order, nothing else. THEN fill each region with its content. Within a region the content flows: each text block and image follows the one before it -- do NOT put absolute positioning on a text block or an image itself. What you measure tells you which region something belongs to and how big it is, not where to put it on the page.

In BOTH passes, all page content lives inside a single top-level `<div class="page">` -- the renderer screenshots THAT element, so anything outside it is invisible -- at the reference's width; its height comes from its content. SELF-CONTAINED: inline `<style>`, no external CSS/JS, no web fonts. Build the page as a document, not as a canvas: a sequence of regions in reading order, each sized by what it holds. Reproduce layout, blocks, colours and TEXT (real text nodes: right content, size, weight, placement). Every readable text must appear exactly once and be opaque -- never hide text to fake a match. Take images only from ./assets/ -- do not crop or screenshot the reference, and do not download images; anything not in ./assets/ you may draw with CSS or generate with code.

Then check yourself and ITERATE until it matches:
  1. run `python3 render.py` (Bash) -- it screenshots your .page to ./render.png at the reference's size. Use `python3` for any script you write, and keep every path relative to this workspace.
  2. Read ./render.png and compare it to ./target.png.
  3. fix ./code.html with Edit to close the gaps.
  4. repeat render -> compare -> refine until your render is as close to the reference as you can make it.
Then stop. The final ./code.html is your answer.

## Atomic perception operations (mcp__atomic__*)

These five atomic operations supplement Read with structural decomposition, local inspection, and difference feedback. They are for LOOKING and CHECKING only -- ./code.html must remain an editable document that follows the task requirements above.

- **transcribe(instruction, bbox, on)** — recover the holistic layout structure tree (`{"layout": "flow|row|grid", "children": [...]}`) in reading order, either for the whole page or a specific `bbox` sub-region.
- **grep(query, on)** — locate specific elements or regions in an image. Describe what you are looking for; use the returned region information to inspect that part of the page.
- **inspect(format, bbox, on)** — inspect a local region. With `format="text"`, read its exact text and reported typography; with `format="image"`, inspect its visual appearance. The response also provides a `[measure]` colour value such as `#RRGGBB`.
- **align(text, bbox, on)** — check whether a region matches the supplied text.
- **diff(focus, reference, candidate)** — compare two images and report differences ranked by visual prominence. By default, `reference="target"` and `candidate="render"` compare the target against your latest render. Use `focus` to concentrate on one aspect. This is a self-check, not a gate verdict.

Always run `python3 render.py` after editing and BEFORE calling diff; otherwise it checks an outdated render. Any crops returned by these operations are references for inspection, never image assets to embed in ./code.html.

## The gate (you cannot self-declare done)

After you stop, an external gate renders your HTML and checks it. Acceptance requires ALL checks to pass; there is no partial credit:

- **canvas** — the renderer screenshots the single `.page` element. Its rendered width and content-derived height must match the reference's pixel dimensions, within the gate's tolerance.
- **document/source** — the artifact must remain one self-contained, editable HTML document. All page content must be inside `.page`, with regions in reading order and content flowing within them. Text blocks and images must not be individually absolutely positioned. Images and external resources must follow the task restrictions above; replacing the page with a screenshot is forbidden.
- **text fidelity** — page text must match the reference in content, size, weight, placement, colour and line-breaking. Text must be real, visible DOM text and appear exactly once. Hidden, transparent or duplicated text used to fake a match causes rejection.
- **visual (pairwise comparison)** — the rendered page must faithfully match the reference: layout, spacing, proportions, blocks, colours, borders, graphics and readable text. The visual verifier reports the differences it finds.

If rejected, you will be re-invoked with the gate's feedback. Read the existing ./code.html and ./render.png, inspect any provided target/render crop pairs, and use any reported region or source locations to identify the problems. Edit the document to close the reported gaps, run `python3 render.py`, Read ./render.png, and use the atomic operations to check the correction.

Submit the corrected ./code.html for the next gate check. Stopping an invocation submits a candidate -- it does not mean the gate has accepted it.

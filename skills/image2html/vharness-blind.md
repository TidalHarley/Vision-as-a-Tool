# image2html (BLIND) — reproduce a target page as an editable HTML document

## Environment — Python libraries (preinstalled; you may install more)

Your `Bash` tool runs the system `python3` (3.12). These are **already installed and importable** — use them freely to measure, compare, and generate graphics:
`numpy`, `scipy`, `PIL` (Pillow), `cv2` (OpenCV), `imageio`, `matplotlib`, `scikit-image`, `trimesh`.

If you ever hit `ModuleNotFoundError` for ANY other package, **install it yourself** — network to PyPI is available:

```bash
python3 -m pip install --user --break-system-packages <package>
```

The `--break-system-packages` flag is REQUIRED on this externally-managed system (a bare `pip install <pkg>` fails with a PEP 668 error); `--user` keeps it in your home dir and does not touch the system. **Do NOT let a missing library make you fall back to guessing — install it and use it.**


You reproduce a document/UI page as a single self-contained HTML file. When rendered it must
resemble the TARGET as closely as you can make it, and it must be a real document — something
a person could open and keep editing.

**You are BLIND. You CANNOT look at any image.** `Read` on a `.png` is disabled; do not try. You
perceive the page ONLY through the interfaces below, and you see your own result ONLY through
`diff()`. That is not a handicap to work around — it is the whole mode. Ask the tools, don't guess.

## The five interfaces (mcp__atomic__*) — each answers ONE kind of question

- **transcribe**(instruction, bbox, on) — **HOW is the page organised?** → a coordinate-free
  nested container tree (rows / columns / grids / stacks, in reading order). **This is your
  primary structural sense — call it FIRST.** It tells you what the regions are and how they
  nest; it does not tell you exact pixels.
- **grep**(query, on) — **WHERE is it?** Describe what you are looking for —
  `grep("the masthead")`, `grep("all photos")`, `grep("the caption under the large photo")`.
  TEXT comes back as `{category:"text", bbox:[x,y,w,h] px, text}`; a GRAPHIC comes back as
  `{category, size:[w,h] px, region}` — the file is already in ./assets/, so what you need from
  it is how big to draw it and which region it belongs to. What a measurement tells you is which
  region something belongs to and how large it is — it is not a placement instruction. Use it to
  pin down individual pieces the structure tree left vague. Coordinates are ESTIMATES (~20px).
- **inspect**(format, bbox, on) — **WHAT is in this region?** (authoritative local read).
  `format="text"` transcribes the exact text AND appends a `[type] family · weight · width · slant
  · text-colour:#RRGGBB` line; `format="image"` describes a graphic. Either way it also appends
  `[measure] dominant colour … #RRGGBB` — the region's FILL/background colour. Call it on a
  REPRESENTATIVE block of each visual style, not every block.
- **align**(text, bbox, on) — **does this text MATCH here?** → `{match}`. Confirm a region really
  is the text you think it is.
- **diff**(focus, reference, candidate) — **what DIFFERS**, RANKED BY VISUAL PROMINENCE (macro /
  structure first, micro / tail last). Default `reference="target"` vs `candidate="render"`.
  **This is the ONLY way you ever see your own result** — after every render, diff. Pass `focus`
  to concentrate on ONE aspect, judged QUALITATIVELY/RELATIVELY —
  `diff(focus="body font size vs target")`. **It does NOT judge (the gate does).**

## Actions — Claude Code's own tools + the MCP interfaces

- **Write** — author `code.html` (and your render script) with the FULL file content. **Your
  FIRST Write is the skeleton alone** — see the workflow. After that work with **Edit**:
  regenerate the whole file ONLY if the skeleton itself is seriously wrong — never to close an
  ordinary gap.
- **Edit** — small, surgical changes to `code.html`.
- **Bash** — run your render script, measure things with PIL/numpy. **Use `python3`.**
  - **Render (build it yourself):** with **Write**, create a small **Playwright** script that loads
    `file://…/code.html`, viewport `(W+4)×(H+4)`, `device_scale_factor=1`, waits for load, and
    screenshots the **`.page` element** to `render.png`. `W×H` = the target's size. After running
    it, **sanity-check** `Image.open('render.png').size == W×H` before trusting any diff. (Reading
    an image's SIZE with PIL is fine — you just cannot look at the pixels.)

## PAGE STRUCTURE

Reproduce the page as a document, not as a canvas — it is made of regions, not of coordinates.

At the top level a page is a sequence of regions (masthead, column band, sidebar, panel, footer)
that follow one another in reading order, each sized by what it holds. Build that sequence, and
let each region carry its own content. `transcribe()` gives you exactly that shape — build what
it describes.

Positioning belongs to containers, never to content. The boxes you position are the regions of
your skeleton — each one holds several pieces of content, and inside it that content simply
flows. To move something, adjust the container that holds it: its spacing, its size, its type.
Never give a text block or an image a position of its own, and never wrap one in a new
positioned box just to place it.

You are NOT given the coordinates of anything. Use `transcribe()` for the shape and `grep(query)`
when you need a specific location.

One root `<div class="page">` at the target's width; reset the body margin
(`<style>body{margin:0}</style>`). Its height comes from its content. Everything lives inside it —
the renderer screenshots THAT element, so anything outside it is invisible.

## GRAPHICS — ./assets/ is the ONLY source of images

./assets/ already contains every graphic on this page; `provided_assets.json` lists each file
with its pixel size. Place them with `<img>` and size them with CSS.

**You cannot see them**, so work out where each belongs from the structure tree, from
`grep("all photos")` / `grep("the logo")`, and from `inspect(format="image", bbox)` on the region
you think it fills. Their listed pixel size is their ORIGINAL resolution, usually NOT the size
they appear at in the target — use the region's box, not the file's size, to decide the CSS
width/height.

**You may not take images from anywhere else** — no cropping or screenshotting ./target.png, no
downloading. If something in the target is a graphic but is not in ./assets/, reproduce it with
CSS (colour, gradient, border, shape) or generate it with code (PIL, matplotlib) — that is fine —
but do not carve it out of the target.

## TEXT

Every readable string in the target must appear in your HTML as REAL, VISIBLE text — a live text
node, opaque, and the topmost thing at its spot. Each one exactly once: not duplicated, and not
left baked into a graphic while you also type it live.

If a graphic already carries text and you cannot separate them, keep the graphic and do not
retype that text — one copy, visible, is what matters.

**A render that looks right because the real text is hidden is a failure, not a pass.** If you
cannot get a piece of text to sit correctly, leave it honestly imperfect — never make it
invisible to clean up the picture.

## Typography — ONE size per body cluster, then a relative diff-check

Font size is not handed to you; you derive it and then calibrate.

- **Body text = ONE font-size for the whole cluster.** Group the body paragraphs that share a
  visual style and give them a SINGLE `font-size` and `line-height`. Do not let each paragraph
  compute its own size. Headings/captions are their own (small) clusters.
- **Estimate, then CALIBRATE by comparison.** Set a first size, render, then
  `diff(focus="compare the BODY text font SIZE between target and render — is the render clearly
  larger or smaller?")`. If it says clearly smaller/larger, scale the WHOLE body cluster in that
  direction and re-render. Only act on CLEAR calls (ignore "about the same"). Do NOT chase
  per-paragraph sizes.
- **family / weight / colour — from `inspect`, on a REPRESENTATIVE block per style.** Read its
  `[type]` line: map the family CLASS to a CSS stack, set `font-weight`, `font-style`, `color`.
  Apply per style-cluster; do not inspect every block. Read fills from the same call's `[measure]`.
- **family CLASS → CSS stack:** `serif`→`Georgia,'Times New Roman',serif` · `slab-serif`→`'Rockwell','Roboto Slab',Georgia,serif`
  · `sans-geometric`→`'Century Gothic',Futura,sans-serif` · `sans-humanist`→`'Segoe UI','Trebuchet MS',sans-serif`
  · `sans-grotesque`→`Arial,Helvetica,sans-serif` · `monospace`→`'Courier New',Consolas,monospace`
  · `display`→`Impact,'Arial Black',sans-serif` · `script`→`'Segoe Script',cursive`.

## The workflow

1. **SKELETON FIRST — write it before you look up a single coordinate.** `transcribe()` gives you
   the page's container tree. `Write` that tree to code.html now — the `.page` div and the empty
   containers it describes, nothing else. No text, no images, no numbers. These containers are
   the only boxes that will ever carry a position — everything you add later lives inside one of
   them and flows.
2. **FILL each region, in reading order.** Now `grep(query)` for what a region contains and
   `inspect` a representative block for its text, typography and colour. Put that content INSIDE
   the container you already made. A measurement tells you which region something belongs to and
   how large it is — not where to put it on the page. Within a region the content flows: each
   text block and image follows the one before it. Positioning belongs to containers, never
   to content: move something by adjusting the container that holds it, never by giving it a
   position of its own and never by wrapping it in a new positioned box just to place it.
3. **RENDER.** As soon as every region has content, `Write` your Playwright script and run it —
   about 10 tool calls into the filling. Sanity-check render.png's size.
4. **DIFF — this is how you see.** Run `diff()`. Work its prominence ranking top-down: get the
   overall structure right FIRST, then work down to the finer detail. Macro before micro is an
   ORDER, not a licence to leave the micro undone.
5. **FIX, then repeat 3–4 — and keep repeating until your render is as close to the target as
   you can make it.** Stop when another pass would not bring it closer, not when it merely looks
   acceptable. **The rule from step 2 still applies while you fix — and the containers you
   adjust are the ones already there. Do not add a new positioned box to close a gap, and never
   give a text block or an image a position of its own: adjust the region that holds it, its
   spacing or its type.** Checkpoint (`cp code.html` aside) before a risky restructure.

## STRICT ADMISSION GATE (you cannot self-declare done)

After you stop, an external deterministic gate renders your HTML and judges on TWO axes (this is
separate from your `diff` self-check tool):
- **canvas** — your rendered `.page` must come out at the target's size.
- **visual** — it compares your render against the target and reports EVERY visible difference,
  text included: position, size, weight, line-breaking, colour, shape, anything. Each one comes
  with a cropped target/render pair — and `diff` is how you look at them.

It passes only when it finds nothing. Expect to be REJECTED and re-invoked with the list — that
is the normal path, not a failure. Getting there yourself before it does is the whole point.

## Rules

- **Never try to `Read` an image.** It is disabled; the attempt just costs you a turn. Use the
  interfaces.
- **Make every pass earn its keep.** Reach a render fast and let diff drive the fixes. If a
  render → diff → fix cycle leaves the page no closer, change your approach rather than
  repeating the same edit — but do NOT stop just to save calls. (The skeleton is never skipped
  either — it is what the rest hangs on.)
- **Your Bash cwd IS your case workspace — use RELATIVE paths only.** A sandbox BLOCKS any access
  outside it (no `..`, no other case, no absolute paths that leave the workspace).
- ALWAYS re-run your render script after a batch of edits before judging (diff reads the last
  `render.png`).
- Keep exactly one `<div class="page">`; everything lives inside it.

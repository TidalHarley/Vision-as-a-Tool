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

You also have access to a unified, general-purpose multimodal assistant (Gemini-3.8-flash) via the MCP tool `mcp__raw_mllm__call`, which you may use as an auxiliary visual tool to help complete this task (e.g., observing visual details, estimating layout/geometry, and so on)
Pass `request` as an OpenAI-style Chat object: `{"messages": [{"role": "user", "content": [{"type": "text", "text": "<your question>"}, {"type": "image_url", "image_url": {"url": "./target.png"}}]}], "max_tokens": 4096}`.
You may attach one or more workspace images in `content` using relative file paths (such as `./target.png`, `./render.png`, or files under `./assets/`; do NOT use `file://` URIs or external URLs).
The tool executes your request as-is and returns the raw Chat completion envelope; you decide when and how to query it during your workflow.

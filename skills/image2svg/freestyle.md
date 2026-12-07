Reproduce the image shown in ./target.png as ONE self-contained, PURE-VECTOR SVG file ./code.svg.

Do this hands-on: WRITE ./code.svg directly with the Write tool and iterate -- do NOT present a plan or ask for approval; there is no one to approve it.

You CAN SEE -- use Read on ./target.png to look at the reference.

Author ./code.svg with Write: a standalone `<svg>` document with an explicit width/height (or viewBox) matching the reference. PURE VECTOR ONLY -- no <image>, no embedded raster / base64, no external files or web fonts. Reproduce layout, shapes, strokes, fills, gradients and TEXT (as real <text> elements, not outlines).

Then check yourself and ITERATE until it matches:
  1. run `python render.py` (Bash) -- it rasterizes your ./code.svg to ./render.png at the reference's size.
  2. Read ./render.png and compare it to ./target.png.
  3. fix ./code.svg with Edit to close the gaps (positions, sizes, colours, text content, font size/weight, spacing).
  4. repeat render -> compare -> refine until your render is as close to the reference as you can make it.
Then stop. The final ./code.svg is your answer.

An optional raw Gemini-3.8-flash Chat API is available through the MCP tool mcp__raw_mllm__call; use it with your own messages and explicitly selected workspace images whenever you find it useful.
The tool accepts a caller-authored Chat request and returns the raw Chat completion response.

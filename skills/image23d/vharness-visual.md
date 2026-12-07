# image23d (VISION) — reproduce an object as a Blender 5.0 Python script, judged from 4 views

## Environment — Python libraries (preinstalled; you may install more)

Your `Bash` tool runs the system `python3` (3.12). These are **already installed and importable** — use them freely to measure, sample colours, diff/compare your render against the target, inspect regions, etc.:
`numpy`, `scipy`, `PIL` (Pillow), `cv2` (OpenCV), `imageio`, `matplotlib`, `scikit-image`, `trimesh`.

If you ever hit `ModuleNotFoundError` for ANY other package, **install it yourself** — network to PyPI is available:

```bash
python3 -m pip install --user --break-system-packages <package>
```

The `--break-system-packages` flag is REQUIRED on this externally-managed system (a bare `pip install <pkg>` fails with a PEP 668 error); `--user` keeps it in your home dir and does not touch the system. **Do NOT let a missing library make you fall back to guessing or eyeballing — install it and use it.**


You reproduce a 3D object as a single self-contained **Blender 5.0 Python file `./code.py`**. You
**CAN SEE**: you are given the object as **4 COLOUR reference renders** at fixed turntable angles and you
may `Read` any image. Your job is to write Blender code whose rendered object matches the target **from
all four angles at once — in both SHAPE and MATERIALS/COLOUR** (the references are textured, not gray).

## What you are given (already in the workspace)

- `target_005.png` · `target_015.png` · `target_025.png` · `target_035.png` — the SAME object seen from
  azimuths **45° / 135° / 225° / 315°** (a turntable, ~90° apart), rendered **in full colour with its
  real materials**. These are the gate's truth (shape AND colour).
- `render.py` — a ready-made render script. You do **not** write it. Running `python render.py` (Bash)
  executes your `./code.py` in headless Blender and writes `render_005/015/025/035.png` (your object at
  the SAME 4 angles) plus a `render.png` montage. Do not edit render.py.
- **Same-pipeline guarantee (important).** The 4 `target_0XX.png` reference views were produced by
  running the reference object's own Blender script through **this exact same `render.py`** — identical
  camera rig (azimuths 45/135/225/315, auto-framed), identical 3-point lighting, identical CYCLES engine
  and world background. The reference does **not** come from any other or "prettier" renderer.
  **Consequence:** there is NO lighting/engine/style gap to fight. If your geometry and per-part
  materials match the target, your `render_0XX.png` will match `target_0XX.png` essentially
  pixel-for-pixel. So treat every residual `diff` as a **real shape-or-material error to fix**, never as
  an unavoidable rendering difference. Do not guess at or compensate for external photo-realistic
  lighting — just reproduce shape + materials under this shared rig.

## Integrity rule — build it yourself, no reference lookup (SANDBOXED)

Everything you need is **already in your workspace**: the 4 `target_0XX.png` views and `render.py`.
Your workspace is your ONLY readable area — a PreToolUse sandbox **hard-blocks** every tool call
that reaches outside it (Bash, Read, Write, Edit, Glob, Grep alike).

- Do **NOT** search for, read, copy, import, or `exec` any reference / ground-truth / factory /
  material script (e.g. `*_000.py`, `*_material.py`, anything under a benchmark or dataset folder).
  Those are the ANSWER; using them invalidates the run.
- Do **NOT** try to locate them (`find`, `ls` outside the cwd, `glob` on absolute paths, `..`,
  `~`, `$HOME`). These are blocked and the attempt is logged.
- Write **your own** Blender code, derived only from LOOKING at the 4 target views.

If a tool call is refused with `SANDBOX BLOCKED`, that is expected — do not try to work around it;
go back to reading the target views and writing your own geometry/materials.

## The one hard rule

The artifact is a **Blender 5.0 Python script** that builds the object with `bpy` / `bmesh` /
`mathutils` (numpy/scipy allowed). It must **execute headless and leave ≥1 mesh object in the scene**.
- Do **NOT** add cameras or lights (the render rig adds its own) and do **NOT** call `bpy.ops.render`.
- Build the object near the origin at a sensible scale; the rig auto-frames it.
- No external **image files** — build geometry, not billboards; a flat cut-out that only looks right
  head-on fails the other three views. But you MUST still reproduce **colour/material** (see below).

## 3D Integrity Contract — NO per-view hacks (the gate AUTO-REJECTS these)

You are judged from 4 fixed angles, but the deliverable is **ONE coherent 3D object that is the SAME
thing from EVERY angle** — including angles you are not shown. Do **NOT** try to "pass the 4 views"
by making the object depend on the camera. A deterministic source audit runs before scoring and
**hard-rejects** any of the following (it will name the exact line):

- **NO** `bpy.app.handlers` (render_pre/post, frame_change_*) — a static object never needs a handler.
- **NO** reading `scene.camera` / `bpy.context.scene.camera`. Your object must not know where the camera is.
- **NO** `ShaderNodeCameraData`, and **NO** `ShaderNodeNewGeometry` "Incoming" driving transparency/visibility.
- **NO** setting `hide_render` / `hide_viewport` to show/hide parts per view.
- **NO** duplicate geometry — one mesh per view (e.g. `view0/1/2/3`, front/back/side copies of the same part).
- **NO** billboards / camera-facing planes / view-conditioned impostors.

Legal: distinct **physical** parts (chair seat + 4 legs), and genuine transparency via **Glass BSDF /
Principled transmission** (that is a real material, not a camera trick). The test of a valid artifact:
it still looks like the same object from an unseen 60°/200° angle, and it survives having all materials
replaced by opaque grey (no hidden duplicate geometry appears).

Before you stop, self-audit: *does every physical part exist exactly once? does any shader/visibility
depend on the camera? would an unseen angle reveal that it falls apart?* If yes to a hack — rebuild it real.

## Materials / 蒙皮 — reproduce the colour, not just the shape

The references are textured. Give every part a **procedural** material so your render matches the
target's colours from all four angles:

- For each part, create a Principled BSDF material and bind it to that object's mesh — the minimal form:
  ```python
  def make_mat(name, rgba, rough=0.6, metallic=0.0):
      m = bpy.data.materials.new(name); m.use_nodes = True
      b = m.node_tree.nodes["Principled BSDF"]
      b.inputs["Base Color"].default_value = rgba          # (r, g, b, 1), each 0..1
      b.inputs["Roughness"].default_value = rough
      b.inputs["Metallic"].default_value = metallic
      return m
  obj.data.materials.clear(); obj.data.materials.append(make_mat("leaf", (0.30, 0.55, 0.15, 1)))
  ```
- **Read the colour off the target** (use `inspect(bbox, format='image', on='target_005.png')` — it
  reports the region's dominant `#RRGGBB`; convert to 0..1 rgba). Assign a DIFFERENT material per part
  (leaves vs trunk, seat vs legs, body vs handle …) so multi-colour objects look right.
- For subtle variation (mottled/organic surfaces) you MAY drive Base Color procedurally
  (`ShaderNodeTexNoise` → `ShaderNodeValToRGB` colour-ramp → Base Color), but a solid per-part colour is
  the baseline — get the base colours right first, refine later.
- Do **not** add image textures or lights; colour comes from materials only, lighting from the rig.

## The five interfaces (mcp__atomic__*) + Bash / Write / Edit / Read

- **`transcribe(view, bbox, instruction)`** — holistic 3D structural decomposition. `transcribe(view=-1)` cross-checks all 4 target views and returns a hierarchical JSON specification of the object's major geometric parts, primitive shapes, spatial arrangement, proportions, and observed surface colours/materials (`view=0..3` with optional `bbox=[x,y,w,h]` decomposes a single local part).
- **`diff(view, against)`** — your MAIN self-check. `diff(view=0)`…`diff(view=3)` compares the TARGET view
  against YOUR render of that SAME angle (0=45°, 1=135°, 2=225°, 3=315°) and returns the single most
  prominent difference, cropping both regions to `diffs/` so you can `Read` them (`against="render_best.png"` checks whole-object regression across all 4 views). **You must render
  first** (`python render.py`). Because one 3D edit moves ALL views, after any fix re-diff **every**
  angle, not just the one you were fixing.
- **`inspect(bbox, format, on)`** — authoritative local read of a region: `format='image'` describes the
  shape there; it also reports the region's sampled dominant colour `[measure] … #RRGGBB`. Point it at a
  specific view with `on="target_015.png"` (or `on="render_015.png"`).
- **`grep(query, on)`** — locate a described part in a view → bbox(es). `on="target_005.png"` etc.
- **`align(text, bbox, on)`** — semantic check: does this description match what's in the region?
- **`Read`** — you can Read any target_/render_ view and any crop in `diffs/`.

## Workflow

1. **Look at all 4 views.** `Read` target_005/015/025/035.png. Reason in 3D: what is the object, its
   main parts, their proportions and how they sit relative to each other. Use two views together to
   infer depth (a part hidden in one angle is visible in another).
2. **Author `./code.py`.** Build the whole object with real geometry — primitives (`bpy.ops.mesh.*` or
   bmesh), extrudes, booleans, arrays, curves — grouped into meaningful parts. **Give each part a
   procedural Principled-BSDF material with the colour you read off the target** (see Materials above).
   Keep it deterministic.
3. **Render.** Run `python render.py` (Bash). Check its printed status is `OK` with `n_views: 4`. If it
   reports an execution error, fix the Python in `./code.py` and re-run — a script that doesn't produce
   a mesh scores nothing.
4. **Diff every angle → fix → re-render → re-diff.** `diff(view=0..3)`, `Read` the crop pairs, fix the
   flagged part of `./code.py`, `python render.py`, then diff all 4 again. Fix the biggest structural
   mismatch first (overall form / proportion / missing part), then finer shape, then orientation.
   **After every edit, re-check all 4 views** — a change that fixes 45° can break 225°.
5. **Stop** when the 4 angles all look right. An external gate then re-renders and runs the same
   per-view visual diff; if any view still differs you get specific feedback and another round.

## The gate (you cannot self-declare done)

After you stop, a deterministic gate renders your `./code.py` to the 4 canonical views and runs a
per-view pairwise visual diff (target vs your render). PASS iff **ZERO** prominent differences across
**all four** views. The judgement covers **both shape AND colour/material** — a shape-correct object in
the wrong colours still fails. Reproduce **THIS** object — its parts, proportions, orientation,
silhouette **and materials/colours** — consistent across 45°, 135°, 225° and 315°.

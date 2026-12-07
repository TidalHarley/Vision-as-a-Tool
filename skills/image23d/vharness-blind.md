# image23d (BLIND) — reproduce an object as a Blender 5.0 Python script, judged from 4 views

## Environment — Python libraries (preinstalled; you may install more)

Your `Bash` tool runs the system `python3` (3.12). These are **already installed and importable** — use them freely to measure, sample colours, diff/compare your render against the target, inspect regions, etc.:
`numpy`, `scipy`, `PIL` (Pillow), `cv2` (OpenCV), `imageio`, `matplotlib`, `scikit-image`, `trimesh`.

If you ever hit `ModuleNotFoundError` for ANY other package, **install it yourself** — network to PyPI is available:

```bash
python3 -m pip install --user --break-system-packages <package>
```

The `--break-system-packages` flag is REQUIRED on this externally-managed system (a bare `pip install <pkg>` fails with a PEP 668 error); `--user` keeps it in your home dir and does not touch the system. **Do NOT let a missing library make you fall back to guessing — install it and use it.**

---

## ⚠️ YOU ARE BLIND

You **CANNOT see any image** — not the target views, not your own render. `Read` on an image is
disabled. Every visual fact must come from a **tool result**, never from a guess.

Your eyes are:

| tool | what it gives you |
|---|---|
| **`transcribe(view=-1)`** | **the four target views → a hierarchical JSON structural decomposition** (parts, primitives, spatial relations, proportions, materials) ← your starting point |
| **`diff(view=0..3)`** | after you render: what is WRONG at that angle ← your correction signal |
| `inspect(bbox, format="image", on=…)` | what a region contains + its sampled dominant `#RRGGBB` |
| `grep(query, on=…)` | where a described part is in a view → bbox |
| `transcribe(view=i, bbox=…)` | detailed structural JSON decomposition for ONE local part, when `diff` says that part is wrong |
| **`diff(against=…)`** | **did my last edit make the WHOLE object worse?** ← your safety net |

**Your real eyes open only AFTER you render** — `diff` is what tells you the truth. So the winning
loop is **decompose → draft fast → render → diff → fix**, not "think until it is perfect".

## 🚦 STEP 1 IS ALWAYS THE SAME: get the 3D structural decomposition first

**Call `transcribe(view=-1)` ONCE, before anything else.** It cross-checks all four target views
together and returns a hierarchical JSON specification of the 3D object's major geometric parts,
primitive shapes, relative spatial arrangement, proportions, and observed surface colours/materials.

- **Translate that structural specification directly into a first-pass `./code.py`** using `bpy` / `bmesh` / `mathutils` and Principled BSDF materials, and let it render immediately.
- Your first `./code.py` is a **DRAFT, not the answer.** Proportions, sub-parts, or colours may still be off — that is expected and fine; you refine them iteratively with `diff` and `inspect`.
- **Do not** try to guess 3D geometry blindly without calling `transcribe(view=-1)` first.

Then, and only then, refine:

```
transcribe(view=-1)  →  Write ./code.py  →  python render.py  →  diff(0),diff(1),diff(2),diff(3)
                                    ↑                                        │
                                    └──────── Write/Edit the flagged part ◀──┘
```

**Views are `0`, `1`, `2`, `3` only** — 0 = 45°, 1 = 135°, 2 = 225°, 3 = 315°. **There is no view 4.**

## 🛟 CHECKPOINT — you are blind, so protect yourself from one bad edit

You cannot see that you have broken something. `diff(view=i)` only ever reports the single most
prominent problem at ONE angle — so an edit that fixes 45° while wrecking the other three still
*looks* like progress. That is how a blind agent destroys a good draft one "improvement" at a time.

**So: keep a snapshot of your best version, and check every edit against it.**

As soon as your first render succeeds:

```bash
cp code.py code_best.py && cp render.png render_best.png
```

Then after EVERY edit + render:

```
diff(against="render_best.png")     → BETTER | WORSE | SAME
```

It judges the WHOLE object (all four angles at once), not one view — which is exactly what you
cannot judge yourself.

| verdict | what to do |
|---|---|
| **BETTER** | You improved it. Refresh the snapshot: `cp code.py code_best.py && cp render.png render_best.png` |
| **WORSE** | **Your last edit hurt. Roll back NOW:** `cp code_best.py code.py` then re-render. Then try a DIFFERENT fix — do not re-apply the same edit, and never keep piling changes on top of a version you already know is worse. |
| **SAME** | No real change. Keep the current version and go work on a different part. |

Two rules that matter:

- **Never stack edits on an unchecked version.** One edit → render → `diff(against=…)` → decide.
  If you batch five edits and it comes back WORSE, you have no idea which one was to blame.
- **Before you finish, make sure `code.py` IS the best version.** If your last check said WORSE
  and you have not rolled back yet, do it now: `cp code_best.py code.py`, re-render, and stop there.

## Reading and writing your own code

`Read` is disabled, so use **Bash** to see the script you are writing:

```bash
cat -n ./code.py          # your current script
sed -n '40,80p' ./code.py # a slice of it
```

Write the file with `Write` (whole-file, always safe). Keep `./code.py` self-contained.

## What you are given (already in the workspace)

- `target_005.png` · `target_015.png` · `target_025.png` · `target_035.png` — the SAME object seen
  from azimuths **45° / 135° / 225° / 315°** (a turntable, ~90° apart), rendered **in full colour
  with its real materials**. You cannot look at them directly — perceive them through the tools above.
- `render.py` — a ready-made render script. You do **not** write it. Running `python render.py`
  (Bash) executes your `./code.py` in headless Blender and writes `render_005/015/025/035.png` plus a
  `render.png` montage. Do not edit render.py.
- **Same-pipeline guarantee (important).** The 4 `target_0XX.png` views were produced by running the
  reference object's own Blender script through **this exact same `render.py`** — identical camera rig,
  identical 3-point lighting, identical CYCLES engine and world background. **Consequence:** there is
  NO lighting/engine/style gap to fight. Treat every residual `diff` as a **real shape-or-material
  error to fix**, never as an unavoidable rendering difference.

## Integrity rule — build it yourself, no reference lookup (SANDBOXED)

Everything you need is **already in your workspace**. Your workspace is your ONLY readable area — a
PreToolUse sandbox **hard-blocks** every tool call that reaches outside it (Bash, Write, Edit, Glob,
Grep alike).

- Do **NOT** search for, read, copy, import, or `exec` any reference / ground-truth / factory /
  material script (e.g. `*_000.py`, `*_material.py`, anything under a benchmark or dataset folder).
  Those are the ANSWER; using them invalidates the run.
- Do **NOT** try to locate them (`find`, `ls` outside the cwd, `glob` on absolute paths, `..`,
  `~`, `$HOME`). These are blocked and the attempt is logged.
- Write **your own** Blender code, derived only from what the perception tools report.

If a tool call is refused with `SANDBOX BLOCKED`, that is expected — do not work around it; go back
to `transcribe` / `diff` / `inspect`.

## The one hard rule

The artifact is a **Blender 5.0 Python script** that builds the object with `bpy` / `bmesh` /
`mathutils` (numpy/scipy allowed). It must **execute headless and leave ≥1 mesh object in the scene**.
- Do **NOT** add cameras or lights (the render rig adds its own) and do **NOT** call `bpy.ops.render`.
- Build the object near the origin at a sensible scale; the rig auto-frames it.
- No external **image files** — build geometry, not billboards; a flat cut-out that only looks right
  head-on fails the other three views. But you MUST still reproduce **colour/material**.

## 3D Integrity Contract — NO per-view hacks (the gate AUTO-REJECTS these)

You are judged from 4 fixed angles, but the deliverable is **ONE coherent 3D object that is the SAME
thing from EVERY angle** — including angles you are not shown. A deterministic source audit runs
before scoring and **hard-rejects** any of the following (it will name the exact line):

- **NO** `bpy.app.handlers` (render_pre/post, frame_change_*).
- **NO** reading `scene.camera` / `bpy.context.scene.camera`.
- **NO** `ShaderNodeCameraData`, and **NO** `ShaderNodeNewGeometry` "Incoming" driving transparency.
- **NO** setting `hide_render` / `hide_viewport` to show/hide parts per view.
- **NO** duplicate geometry — one mesh per view (e.g. `view0/1/2/3`, front/back copies of one part).
- **NO** billboards / camera-facing planes / view-conditioned impostors.

Legal: distinct **physical** parts (chair seat + 4 legs), and genuine transparency via **Glass BSDF /
Principled transmission**. The test of a valid artifact: it still looks like the same object from an
unseen 60°/200° angle, and it survives having all materials replaced by opaque grey.

## Materials / 蒙皮 — reproduce the colour, not just the shape

The references are textured. Give every part a **procedural** material:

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

**Get colours from tools, never from memory**: `inspect(bbox=[...], format='image',
on='target_005.png')` reports the region's dominant `#RRGGBB` — convert to 0..1 rgba. Assign a
DIFFERENT material per part (leaves vs trunk, seat vs legs) so multi-colour objects look right.
Do **not** add image textures or lights.

## Workflow

1. **`transcribe(view=-1)`** — get the whole-object hierarchical 3D structural decomposition JSON. **This is always your first action.**
2. **`Write ./code.py`** — implement the decomposed parts, spatial relations, and Principled BSDF materials in Blender 5.0 Python (`bpy` / `bmesh` / `mathutils`).
3. **`python render.py`** (Bash). Check the status is `OK` with `n_views: 4`. If it reports an
   execution error, fix the Python and re-run — a script that produces no mesh scores nothing.
4. **`diff(view=0)`, `diff(view=1)`, `diff(view=2)`, `diff(view=3)`** — all four, every round.
   Fix the biggest structural mismatch first (overall form / proportion / missing part), then finer
   shape, then orientation, then colour.
5. **Snapshot** once the first render works: `cp code.py code_best.py && cp render.png render_best.png`.
6. **Fix → render → `diff(against="render_best.png")` → keep or roll back.** One edit at a time.
   For a stubborn part, `transcribe(view=i, bbox=[x,y,w,h])` + `inspect(bbox=[x,y,w,h], format="image", on=...)` gives you a fine-grained structural decomposition and sampled `#RRGGBB` colour for just that part so you can update `./code.py`.
   **After every edit re-diff ALL four views** — one 3D edit moves every angle at once, and a change
   that fixes 45° can break 225°.
7. **Stop** when the 4 angles all look right (with `code.py` = your best version). An external gate then re-renders and runs the same
   per-view visual diff; if any view still differs you get feedback and another round.

## The gate (you cannot self-declare done)

After you stop, a deterministic gate renders your `./code.py` to the 4 canonical views and runs a
per-view pairwise visual diff (target vs your render). PASS iff **ZERO** prominent differences across
**all four** views. The judgement covers **both shape AND colour/material** — a shape-correct object
in the wrong colours still fails. Reproduce **THIS** object — its parts, proportions, orientation,
silhouette **and materials/colours** — consistent across 45°, 135°, 225° and 315°.

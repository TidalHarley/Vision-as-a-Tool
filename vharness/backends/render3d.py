"""3D render backend — run the agent's Blender Python (code.py) headless and
produce the 4 canonical turntable views, using the SAME rig as the 3DCodeBench
reference renders (blender_worker.py, azimuths 45/135/225/315).

This is the 3d task's analogue of backends.browser.render() for svg/html: it
takes the artifact the agent authored and turns it into images the perception
tools + gate can compare against the reference views.

  render_code(code_py, ws) -> {status, n_meshes, extent, n_views, views, error}

`views` is the list of produced render_<tag>.png paths (tag ∈ 005/015/025/035).
The worker writes Image_<tag>.png into a scratch dir; we rename them to
render_<tag>.png in the workspace so target_ and render_ views never collide.
"""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import config

_WORKER = Path(__file__).resolve().parent / "blender_worker.py"
_EXPORT = Path(__file__).resolve().parent / "blender_export.py"


def export_glb(script_py, out_glb, *, blender: str | None = None, timeout: int | None = None):
    """Run `script_py` in headless Blender and export the resulting mesh to `out_glb`
    (for the interactive 3D viewer). Returns the path on success, else None."""
    script_py, out_glb = Path(script_py), Path(out_glb)
    blender = blender or config.BLENDER_PATH
    timeout = timeout or config.RENDER_TIMEOUT
    if not script_py.exists():
        return None
    out_glb.parent.mkdir(parents=True, exist_ok=True)
    log = out_glb.with_suffix(".export.json")
    cmd = [blender, "--background", "--python", str(_EXPORT), "--",
           "--blender-export", "--script", str(script_py),
           "--out-glb", str(out_glb), "--log-path", str(log)]
    try:
        subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except Exception:
        return None
    return out_glb if out_glb.exists() else None



def montage(view_paths, out_path) -> Path | None:
    """Stitch up to 4 view images into a 2x2 grid PNG (for the UI + a generic
    whole-object `on='target'/'render'` image). Missing views are left blank."""
    from PIL import Image
    paths = [Path(p) for p in view_paths]
    imgs = []
    for p in paths[:4]:
        if p.exists():
            try:
                imgs.append(Image.open(p).convert("RGB"))
            except Exception:
                imgs.append(None)
        else:
            imgs.append(None)
    while len(imgs) < 4:
        imgs.append(None)
    cell = next((im.size for im in imgs if im is not None), (512, 512))
    cw, ch = cell
    grid = Image.new("RGB", (cw * 2, ch * 2), (255, 255, 255))
    for i, im in enumerate(imgs):
        if im is None:
            continue
        if im.size != cell:
            im = im.resize(cell)
        grid.paste(im, ((i % 2) * cw, (i // 2) * ch))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    grid.save(out_path)
    return out_path


def render_code(code_py: Path, ws: Path, *, blender: str | None = None,
                samples: int | None = None, resolution: int | None = None,
                engine: str | None = None, timeout: int | None = None) -> dict:
    """Execute `code_py` in headless Blender and render the 4 canonical views into
    `ws` as render_<tag>.png. Returns a status dict (never raises)."""
    code_py = Path(code_py)
    ws = Path(ws)
    blender = blender or config.BLENDER_PATH
    samples = samples or config.RENDER_SAMPLES
    resolution = resolution or config.RENDER_RESOLUTION
    engine = engine or config.RENDER_ENGINE
    timeout = timeout or config.RENDER_TIMEOUT

    if not code_py.exists():
        return {"status": "ERR_NOCODE", "n_meshes": 0, "n_views": 0,
                "views": [], "error": f"no {code_py.name} to render"}

    scratch = ws / "_render_scratch"
    scratch.mkdir(parents=True, exist_ok=True)
    # clear any stale worker log so we can tell a fresh run apart
    for f in scratch.glob("*.png"):
        try:
            f.unlink()
        except OSError:
            pass
    log_path = scratch / "render_log.json"
    if log_path.exists():
        try:
            log_path.unlink()
        except OSError:
            pass

    cmd = [blender, "--background", "--python", str(_WORKER), "--",
           "--blender-render",
           "--script",     str(code_py),
           "--output-dir", str(scratch),
           "--samples",    str(samples),
           "--resolution", str(resolution),
           "--engine",     engine]
    t0 = time.time()
    try:
        subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"status": "ERR_TIMEOUT", "n_meshes": 0, "n_views": 0, "views": [],
                "error": f"Blender exceeded {timeout}s", "latency_s": round(time.time() - t0, 1)}
    except Exception as exc:  # noqa: BLE001
        return {"status": "ERR_SPAWN", "n_meshes": 0, "n_views": 0, "views": [],
                "error": f"{type(exc).__name__}: {exc}"}

    rec = {}
    if log_path.exists():
        try:
            rec = json.loads(log_path.read_text(encoding="utf-8"))
        except Exception:
            rec = {}
    # Move Image_<tag>.png -> render_<tag>.png in the workspace root.
    views: list[str] = []
    for tag in config.VIEW_TAGS:
        src = scratch / f"Image_{tag}.png"
        if src.exists():
            dst = ws / f"render_{tag}.png"
            try:
                if dst.exists():
                    dst.unlink()
                src.replace(dst)
                views.append(str(dst))
            except OSError:
                pass
    out = {
        "status":   rec.get("status", "ERR_NOLOG" if not rec else "OK"),
        "n_meshes": rec.get("n_meshes", 0),
        "extent":   rec.get("extent"),
        "n_views":  len(views),
        "views":    views,
        "error":    rec.get("error"),
        "latency_s": round(time.time() - t0, 1),
    }
    return out

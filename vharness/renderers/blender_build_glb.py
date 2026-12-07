"""Blender entrypoint: execute untrusted candidate source and emit one raw GLB.

This file is run only inside the candidate bubblewrap. It never sees reference
images, render policy, model credentials, host home, project source, or a GPU.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import time
import traceback
from pathlib import Path

import bpy
from mathutils import Vector

ALLOWED_TYPES = {"MESH", "CURVE", "SURFACE", "FONT", "META"}
MAX_OBJECTS = 4096
MAX_VERTICES = 8_000_000
MAX_FACES = 8_000_000


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    started = time.monotonic()
    report = {"schema_version": 1, "status": "running", "blender_version": bpy.app.version_string}
    try:
        if args.source.is_symlink() or not args.source.is_file() or args.source.stat().st_size > 2 * 1024 * 1024:
            raise RuntimeError("candidate source is missing, symlinked, or exceeds 2 MiB")
        source_bytes = args.source.read_bytes()
        source = source_bytes.decode("utf-8")
        report["source_sha256"] = hashlib.sha256(source_bytes).hexdigest()
        bpy.ops.wm.read_factory_settings(use_empty=True)
        os.chdir("/work")
        namespace = {"__name__": "__main__", "__file__": str(args.source)}
        exec(compile(source, str(args.source), "exec"), namespace)

        for obj in list(bpy.context.scene.objects):
            if obj.type in {"CAMERA", "LIGHT"}:
                bpy.data.objects.remove(obj, do_unlink=True)
        objects = [o for o in bpy.context.scene.objects if not o.hide_render and o.type in ALLOWED_TYPES]
        if not objects or len(objects) > MAX_OBJECTS:
            raise RuntimeError(f"candidate must produce 1..{MAX_OBJECTS} renderable objects")
        bpy.ops.object.select_all(action="DESELECT")
        for obj in objects:
            obj.hide_set(False)
            obj.select_set(True)
        bpy.context.view_layer.objects.active = objects[0]
        bpy.ops.object.convert(target="MESH")
        objects = [o for o in bpy.context.scene.objects if o.type == "MESH" and not o.hide_render]
        vertices = sum(len(o.data.vertices) for o in objects)
        faces = sum(len(o.data.polygons) for o in objects)
        if vertices <= 0 or vertices > MAX_VERTICES or faces > MAX_FACES:
            raise RuntimeError("candidate geometry exceeds mesh limits or is empty")
        for obj in objects:
            for vertex in obj.data.vertices:
                world = obj.matrix_world @ vertex.co
                if not all(math.isfinite(v) and abs(v) <= 1_000_000 for v in world):
                    raise RuntimeError("candidate contains non-finite or unbounded geometry")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.object.select_all(action="DESELECT")
        for obj in objects:
            obj.select_set(True)
        bpy.context.view_layer.objects.active = objects[0]
        bpy.ops.export_scene.gltf(
            filepath=str(args.output), export_format="GLB", use_selection=True,
            export_apply=True, export_yup=True, export_animations=False,
            export_materials="EXPORT", export_cameras=False, export_lights=False,
        )
        if not args.output.is_file() or not args.output.stat().st_size:
            raise RuntimeError("Blender did not emit a GLB")
        report.update(status="ok", glb_sha256=sha(args.output), glb_size_bytes=args.output.stat().st_size,
                      n_objects=len(objects), n_vertices=vertices, n_faces=faces)
    except BaseException as exc:
        report.update(status="failed", error=f"{type(exc).__name__}: {exc}", traceback=traceback.format_exc())
    report["elapsed_seconds"] = round(time.monotonic() - started, 3)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0 if report["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())

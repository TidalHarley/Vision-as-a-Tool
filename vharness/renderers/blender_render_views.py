"""Trusted Blender entrypoint: import a GLB as data and render the frozen pilot rig."""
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
from mathutils import Matrix

TAGS = ("005", "015", "025", "035")
ANGLES = (45, 135, 225, 315)
RESOLUTION = 1024
SAMPLES = 32
LIGHTS = (
    ("Key", (-3.5, -4.5, 4.5), 650, 4),
    ("Fill", (4, -1, 2.5), 250, 4),
    ("Rim", (0, 4, 4.5), 400, 3),
)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def configure_cycles() -> str:
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.samples = SAMPLES
    scene.cycles.seed = 0
    scene.cycles.use_animated_seed = False
    scene.cycles.use_denoising = True
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.025
    scene.cycles.adaptive_min_samples = 8
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "CUDA"
    prefs.refresh_devices()
    for item in prefs.devices:
        item.use = item.type == "CUDA"
    if not any(item.type == "CUDA" for item in prefs.devices):
        if os.environ.get("VHARNESS_ALLOW_CPU_CYCLES") == "1":
            scene.cycles.device = "CPU"
            return "CPU"
        raise RuntimeError("Cycles renderer requires a CUDA GPU (or set VHARNESS_ALLOW_CPU_CYCLES=1)")
    scene.cycles.device = "GPU"
    return "GPU"


def setup_scene(policy: dict) -> tuple[bpy.types.Object, str]:
    scene = bpy.context.scene
    scene.render.resolution_x = scene.render.resolution_y = RESOLUTION
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.color_depth = "8"
    scene.render.film_transparent = True
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.view_settings.exposure = 0
    scene.view_settings.gamma = 1
    device = configure_cycles()

    world = bpy.data.worlds.new("Reference50NeutralWorld")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.3, 0.3, 0.3, 1)
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.6
    scene.world = world
    for name, location, energy, size in LIGHTS:
        data = bpy.data.lights.new(name, "AREA")
        data.energy = energy
        data.shape = "DISK"
        data.size = size
        data.normalize = True
        obj = bpy.data.objects.new(name, data)
        scene.collection.objects.link(obj)
        obj.location = location
        obj.rotation_euler = (-obj.location).to_track_quat("-Z", "Y").to_euler()

    camera_data = bpy.data.cameras.new("Reference50Camera")
    camera_data.type = "PERSP"
    camera_data.lens = 50
    camera_data.sensor_fit = "HORIZONTAL"
    camera_data.sensor_width = 36
    camera_data.clip_start = 0.01
    camera_data.clip_end = 100
    camera = bpy.data.objects.new("Reference50Camera", camera_data)
    scene.collection.objects.link(camera)
    scene.camera = camera
    return camera, device


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--glb", type=Path, required=True)
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    started = time.monotonic()
    report = {"schema_version": 1, "status": "running", "blender_version": bpy.app.version_string}
    try:
        policy = json.loads(args.policy.read_text(encoding="utf-8"))
        if policy.get("schema_version") != 1 or set(policy.get("views", {})) != set(TAGS):
            raise RuntimeError("trusted render policy is invalid")
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(args.glb))
        for obj in list(bpy.context.scene.objects):
            if obj.type in {"CAMERA", "LIGHT"}:
                bpy.data.objects.remove(obj, do_unlink=True)
            elif obj.animation_data:
                obj.animation_data_clear()
        meshes = [o for o in bpy.context.scene.objects if o.type == "MESH" and not o.hide_render]
        if not meshes:
            raise RuntimeError("round-trip GLB contains no renderable mesh")
        # Candidate transforms are used exactly as imported. There is deliberately
        # no bounds-based translation, scaling, yaw adjustment, or auto-framing.
        for obj in meshes:
            for vertex in obj.data.vertices:
                world = obj.matrix_world @ vertex.co
                if not all(math.isfinite(v) and abs(v) <= 1_000_000 for v in world):
                    raise RuntimeError("round-trip GLB contains invalid geometry")
        camera, device = setup_scene(policy)
        args.output.mkdir(parents=True, exist_ok=True)
        report.update(
            glb_sha256=sha(args.glb), n_meshes=len(meshes), device=device,
            rig={
                "policy": "pilot10-normalized-soft-studio-v3",
                "resolution": RESOLUTION, "samples": SAMPLES, "engine": "CYCLES",
                "seed": 0, "denoise": True, "adaptive_threshold": 0.025,
                "adaptive_min_samples": 8, "color_transform": "AgX",
                "look": "AgX - Medium High Contrast", "background": "transparent",
                "world_strength": 0.6, "lights": LIGHTS, "lens_mm": 50,
                "sensor_width_mm": 36, "normalization_at_render": False,
                "auto_framing": False, "material_bake": False,
            },
            views={},
        )
        for tag, angle in zip(TAGS, ANGLES):
            row = policy["views"][tag]
            if row.get("angle_degrees") != angle:
                raise RuntimeError(f"view {tag} angle mismatch")
            matrix = Matrix(row["camera_to_world"])
            camera.matrix_world = matrix
            bpy.context.view_layer.update()
            output = args.output / f"Image_{tag}.png"
            bpy.context.scene.render.filepath = str(output)
            bpy.ops.render.render(write_still=True)
            report["views"][tag] = {
                "angle_degrees": angle,
                "camera_to_world": [list(r) for r in camera.matrix_world],
                "sha256": sha(output),
            }
        report["status"] = "ok"
    except BaseException as exc:
        report.update(status="failed", error=f"{type(exc).__name__}: {exc}", traceback=traceback.format_exc())
    report["elapsed_seconds"] = round(time.monotonic() - started, 3)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0 if report["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Native-resolution image evaluation with tiled SigLIP2 patch similarity (v3).

Layout: <data-dir>/case-*/target.png and render.png.
DINOv2-L: native resolution, common white canvas padded to multiples of 14,
no resize/center crop, CLS excluded, mean corresponding-patch cosine.
SigLIP2: 448x448 tiles at stride 224, no resize, 28x28 patch tokens per
tile. Right/bottom grid padding replicates the common-canvas edge. Corresponding
patch cosines from overlapping tiles are averaged once per global patch before
the valid-area-weighted full-page mean; padded pixels have zero score weight.
SSIM and LPIPS-Alex retain the original RGB/target-size-resize policy.

Encoders and cosines default to float32, matching the legacy precision. Lower
precision can be explicitly selected and is recorded in the result. CUDA
attention cannot fall back to quadratic-memory math attention. No automatic
resolution fallback. New results default to scores_tiled_patch_v3.json; v2
results are not overwritten or numerically comparable to the new SigLIP2 score.
"""
import argparse
from contextlib import nullcontext
import json
import math
from pathlib import Path
import time

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image
from skimage.metrics import structural_similarity as ssim_fn

SIGLIP_ID = "google/siglip2-so400m-patch16-naflex"
DINOV2_ID = "facebook/dinov2-large"
SIGLIP_PATCH_SIZE = 16
SIGLIP_TILE_SIZE = 448
SIGLIP_TILE_STRIDE = 224
SIGLIP_TILE_PATCHES = (SIGLIP_TILE_SIZE // SIGLIP_PATCH_SIZE) ** 2
METRIC_VERSION = "fullpage-siglip2-tiled-patch-v3"


def list_cases(data_dir: Path):
    cases = []
    for d in sorted(data_dir.glob("case-*"), key=lambda p: int(p.name.split("-")[1]) if p.name.split("-")[1].isdigit() else 0):
        t, r = d / "target.png", d / "render.png"
        if t.exists() and r.exists():
            cases.append((d.name, t, r))
    return cases


def load_pair_rgb(t_path, r_path):
    # Original SSIM/LPIPS preprocessing, unchanged.
    t = Image.open(t_path).convert("RGB")
    r = Image.open(r_path).convert("RGB")
    if r.size != t.size:
        r = r.resize(t.size, Image.LANCZOS)
    return t, r


def load_pair_canvas(t_path, r_path, multiple):
    with Image.open(t_path) as source:
        target = source.convert("RGB")
    with Image.open(r_path) as source:
        render = source.convert("RGB")
    sizes = (target.size, render.size)
    width = math.ceil(max(s[0] for s in sizes) / multiple) * multiple
    height = math.ceil(max(s[1] for s in sizes) / multiple) * multiple
    canvases = []
    for source in (target, render):
        canvas = Image.new("RGB", (width, height), "white")
        canvas.paste(source, (0, 0))
        source.close()
        canvases.append(canvas)
    return canvases, {"target_size": list(sizes[0]), "render_size": list(sizes[1]),
                      "canvas_size": [width, height], "origin": "top-left", "padding_rgb": [255, 255, 255]}


def spatial_valid_mask(grid, geometry):
    """Exclude only patches fully outside BOTH original images after canvas padding.

    A patch containing real content on either side remains in the mean, including
    content opposite white padding on the other side. No foreground weighting.
    """
    gh, gw = grid
    width, height = geometry["canvas_size"]
    ys = torch.arange(gh, dtype=torch.int64)[:, None] * height
    xs = torch.arange(gw, dtype=torch.int64)[None, :] * width
    valid = torch.zeros((gh, gw), dtype=torch.bool)
    for w, h in (geometry["target_size"], geometry["render_size"]):
        valid |= (ys < h * gh) & (xs < w * gw)
    return valid.flatten()


def corresponding_patch_mean(target, render, valid):
    if target.shape != render.shape or target.ndim != 2 or len(valid) != len(target):
        raise ValueError("Target/render patch grids do not match")
    if not valid.any():
        raise ValueError("No valid spatial patches")
    similarity = F.cosine_similarity(target.float(), render.float(), dim=-1, eps=1e-8)
    similarity = similarity[valid]
    if not torch.isfinite(similarity).all():
        raise ValueError("Nonfinite patch similarity; refusing to report a score")
    return float(similarity.mean())


def padded_grid_length(length, tile_size=SIGLIP_TILE_SIZE, stride=SIGLIP_TILE_STRIDE):
    if length < 1 or tile_size < 1 or stride < 1 or stride > tile_size:
        raise ValueError("length/tile_size/stride must be positive and stride <= tile_size")
    if tile_size % SIGLIP_PATCH_SIZE or stride % SIGLIP_PATCH_SIZE:
        raise ValueError("tile_size and stride must align to the SigLIP2 patch grid")
    if length <= tile_size:
        return tile_size
    return tile_size + math.ceil((length - tile_size) / stride) * stride


def regular_tile_positions(width, height, tile_size=SIGLIP_TILE_SIZE, stride=SIGLIP_TILE_STRIDE):
    if width < tile_size or height < tile_size:
        raise ValueError("canvas must be padded to at least one complete tile")
    if (width - tile_size) % stride or (height - tile_size) % stride:
        raise ValueError("padded canvas does not align to the regular tile grid")
    return [(x, y) for y in range(0, height - tile_size + 1, stride)
            for x in range(0, width - tile_size + 1, stride)]


def replicate_pad(image, width, height):
    """Pad only right/bottom by repeating edge pixels; never resize the image."""
    if width < image.width or height < image.height:
        raise ValueError("replicate padding cannot shrink an image")
    array = np.asarray(image)
    padded = np.pad(array, ((0, height - image.height), (0, width - image.width), (0, 0)), mode="edge")
    return Image.fromarray(padded, mode="RGB")


def siglip_tiled_canvases(target_path, render_path):
    canvases, geometry = load_pair_canvas(target_path, render_path, 1)
    common_width, common_height = geometry["canvas_size"]
    padded_width = padded_grid_length(common_width)
    padded_height = padded_grid_length(common_height)
    padded = []
    try:
        for canvas in canvases:
            padded.append(replicate_pad(canvas, padded_width, padded_height))
    finally:
        for canvas in canvases:
            canvas.close()
    geometry.update({
        "padded_canvas_size": [padded_width, padded_height],
        "tile_grid_padding": {
            "right": padded_width - common_width,
            "bottom": padded_height - common_height,
            "mode": "replicate",
            "score_weight": "zero outside the unpadded common canvas",
        },
    })
    return padded, geometry


def extract_tiles(canvas, positions, tile_size=SIGLIP_TILE_SIZE):
    tiles = [canvas.crop((x, y, x + tile_size, y + tile_size)) for x, y in positions]
    if any(tile.size != (tile_size, tile_size) for tile in tiles):
        for tile in tiles:
            tile.close()
        raise ValueError("tile extraction produced an incomplete tile")
    return tiles


def valid_area_fractions(width, height, padded_width, padded_height, patch_size=SIGLIP_PATCH_SIZE):
    """Fraction of each global patch that belongs to the unpadded common canvas."""
    ys = np.arange(0, padded_height, patch_size, dtype=np.int64)
    xs = np.arange(0, padded_width, patch_size, dtype=np.int64)
    valid_h = np.clip(height - ys, 0, patch_size)[:, None]
    valid_w = np.clip(width - xs, 0, patch_size)[None, :]
    return (valid_h * valid_w).astype(np.float64) / float(patch_size * patch_size)


def aggregate_siglip_tile_scores(tile_scores, positions, geometry):
    """Average overlapping observations once per global patch, then spatially mean."""
    values = np.asarray(tile_scores, dtype=np.float64)
    patch_side = SIGLIP_TILE_SIZE // SIGLIP_PATCH_SIZE
    if values.shape != (len(positions), patch_side, patch_side):
        raise ValueError("SigLIP2 tile score shape does not match the fixed patch grid")
    if not np.isfinite(values).all():
        raise ValueError("Nonfinite SigLIP2 patch similarity; refusing to report a score")
    padded_width, padded_height = geometry["padded_canvas_size"]
    grid_h, grid_w = padded_height // SIGLIP_PATCH_SIZE, padded_width // SIGLIP_PATCH_SIZE
    score_sum = np.zeros((grid_h, grid_w), dtype=np.float64)
    observations = np.zeros((grid_h, grid_w), dtype=np.uint16)
    for (x, y), tile in zip(positions, values):
        gx, gy = x // SIGLIP_PATCH_SIZE, y // SIGLIP_PATCH_SIZE
        score_sum[gy:gy + patch_side, gx:gx + patch_side] += tile
        observations[gy:gy + patch_side, gx:gx + patch_side] += 1
    if not np.all(observations):
        raise ValueError("regular SigLIP2 tiles do not cover the padded patch grid")
    patch_scores = score_sum / observations
    common_width, common_height = geometry["canvas_size"]
    valid_fraction = valid_area_fractions(
        common_width, common_height, padded_width, padded_height)
    weight = float(valid_fraction.sum())
    if not math.isfinite(weight) or weight <= 0:
        raise ValueError("No valid common-canvas pixels for SigLIP2 scoring")
    score = float(np.sum(patch_scores * valid_fraction, dtype=np.float64) / weight)
    valid = valid_fraction > 0
    return score, {
        "global_grid_hw": [grid_h, grid_w],
        "valid_global_patches": int(valid.sum()),
        "partial_edge_patches": int(((valid_fraction > 0) & (valid_fraction < 1)).sum()),
        "global_patch_weight": weight,
        "patch_observations": int(observations[valid].sum()),
        "min_observations_per_valid_patch": int(observations[valid].min()),
        "max_observations_per_valid_patch": int(observations[valid].max()),
    }


def load_pretrained(cls, model_id, **kwargs):
    try:
        return cls.from_pretrained(model_id, **kwargs)
    except OSError:
        return cls.from_pretrained(model_id, local_files_only=True, **kwargs)


def encoder_dtype(device, requested):
    if requested != "auto":
        return {"float32": torch.float32, "float16": torch.float16, "bfloat16": torch.bfloat16}[requested]
    if device.type == "cuda":
        return torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
    return torch.float32


def attention_context(device):
    if device.type != "cuda":
        return nullcontext()
    from torch.nn.attention import sdpa_kernel, SDPBackend
    return sdpa_kernel([SDPBackend.FLASH_ATTENTION, SDPBackend.EFFICIENT_ATTENTION])


@torch.inference_mode()
def encode_dino_patches(image, processor, model, device, dtype):
    inputs = processor(images=image, do_resize=False, do_center_crop=False, return_tensors="pt")
    if tuple(inputs["pixel_values"].shape[-2:]) != (image.height, image.width):
        raise ValueError("DINO processor changed the native padded canvas")
    grid = (image.height // 14, image.width // 14)
    inputs = inputs.to(device=device, dtype=dtype)
    try:
        with attention_context(device):
            features = model(**inputs).last_hidden_state[0, 1:, :]
        features = features.to(device="cpu", dtype=torch.float32)
    except RuntimeError as error:
        raise RuntimeError(
            f"dinov2: cannot encode {image.width}x{image.height} with grid {grid}, dtype={dtype}; "
            "no resize/crop fallback was applied. Check accelerator memory and SDPA support."
        ) from error
    if len(features) != grid[0] * grid[1]:
        raise ValueError("DINO encoder patch count/grid mismatch")
    return features, grid


@torch.inference_mode()
def encode_siglip_tile_patches(images, processor, model, device, dtype):
    if not images:
        raise ValueError("Cannot encode an empty SigLIP2 tile batch")
    if any(image.size != (SIGLIP_TILE_SIZE, SIGLIP_TILE_SIZE) for image in images):
        raise ValueError("SigLIP2 received a tile with the wrong pixel dimensions")
    inputs = processor(images=images, max_num_patches=SIGLIP_TILE_PATCHES, return_tensors="pt")
    shapes = [tuple(int(v) for v in row.tolist()) for row in inputs["spatial_shapes"]]
    expected_grid = (SIGLIP_TILE_SIZE // SIGLIP_PATCH_SIZE,) * 2
    if any(shape != expected_grid for shape in shapes):
        raise ValueError(f"SigLIP2 processor resized a fixed tile: expected {expected_grid}, got {shapes}")
    masks = inputs["pixel_attention_mask"].bool().cpu()
    if masks.shape != (len(images), SIGLIP_TILE_PATCHES) or not bool(masks.all()):
        raise ValueError("SigLIP2 fixed tiles did not produce exactly 784 real patch tokens")
    inputs = inputs.to(device=device, dtype=dtype)
    try:
        with attention_context(device):
            features = model.vision_model(**inputs).last_hidden_state
        features = features.to(device="cpu", dtype=torch.float32)
    except RuntimeError as error:
        raise RuntimeError(
            f"siglip2: cannot encode {len(images)} fixed {SIGLIP_TILE_SIZE}x{SIGLIP_TILE_SIZE} tiles, "
            f"dtype={dtype}; no resize fallback was applied."
        ) from error
    if tuple(features.shape[:2]) != (len(images), SIGLIP_TILE_PATCHES):
        raise ValueError("SigLIP2 encoder patch count/grid mismatch")
    return features.reshape(len(images), expected_grid[0], expected_grid[1], features.shape[-1])


def score_dino_patchwise(cases, device, dtype):
    from transformers import AutoImageProcessor, AutoModel
    processor = load_pretrained(AutoImageProcessor, DINOV2_ID)
    model = load_pretrained(AutoModel, DINOV2_ID, dtype=dtype, attn_implementation="sdpa").to(device).eval()
    revision = getattr(model.config, "_commit_hash", None)
    scores, geometries = {}, {}
    try:
        for name, target_path, render_path in cases:
            start = time.monotonic()
            images, geometry = load_pair_canvas(target_path, render_path, 14)
            try:
                target, grid = encode_dino_patches(images[0], processor, model, device, dtype)
                render, render_grid = encode_dino_patches(images[1], processor, model, device, dtype)
                if render_grid != grid:
                    raise ValueError("Target/render encoded into different DINO spatial grids")
                valid = spatial_valid_mask(grid, geometry)
                scores[name] = corresponding_patch_mean(target, render, valid)
                geometry.update(grid_hw=list(grid), valid_patches=int(valid.sum()),
                                grid_patches=grid[0] * grid[1])
                geometries[name] = geometry
                print(f"  dinov2 {name}: {scores[name]:.6f}; grid={grid}, "
                      f"compared={int(valid.sum())}; {time.monotonic()-start:.1f}s", flush=True)
                del target, render
            finally:
                for image in images:
                    image.close()
    finally:
        del model
        if device.type == "cuda":
            torch.cuda.empty_cache()
    return scores, geometries, revision


def score_siglip_tiled(cases, device, dtype, batch_size):
    from transformers import AutoImageProcessor, AutoModel
    processor = load_pretrained(AutoImageProcessor, SIGLIP_ID)
    model = load_pretrained(AutoModel, SIGLIP_ID, dtype=dtype, attn_implementation="sdpa").to(device).eval()
    model.vision_model.use_head = False
    patch_size = getattr(getattr(model.config, "vision_config", None), "patch_size", None)
    if patch_size != SIGLIP_PATCH_SIZE:
        raise ValueError(f"SigLIP2 model patch size changed: expected {SIGLIP_PATCH_SIZE}, got {patch_size}")
    revision = getattr(model.config, "_commit_hash", None)
    scores, geometries = {}, {}
    try:
        for name, target_path, render_path in cases:
            start = time.monotonic()
            canvases, geometry = siglip_tiled_canvases(target_path, render_path)
            padded_width, padded_height = geometry["padded_canvas_size"]
            positions = regular_tile_positions(padded_width, padded_height)
            tile_scores = []
            try:
                for offset in range(0, len(positions), batch_size):
                    batch_positions = positions[offset:offset + batch_size]
                    target_tiles = extract_tiles(canvases[0], batch_positions)
                    render_tiles = extract_tiles(canvases[1], batch_positions)
                    try:
                        target = encode_siglip_tile_patches(target_tiles, processor, model, device, dtype)
                        render = encode_siglip_tile_patches(render_tiles, processor, model, device, dtype)
                        similarity = F.cosine_similarity(target, render, dim=-1, eps=1e-8)
                        if not torch.isfinite(similarity).all():
                            raise ValueError("Nonfinite SigLIP2 tile-patch cosine")
                        tile_scores.extend(similarity.numpy())
                    finally:
                        for tile in target_tiles + render_tiles:
                            tile.close()
                score, aggregation = aggregate_siglip_tile_scores(tile_scores, positions, geometry)
                geometry.update({
                    "tile_size": [SIGLIP_TILE_SIZE, SIGLIP_TILE_SIZE],
                    "stride": [SIGLIP_TILE_STRIDE, SIGLIP_TILE_STRIDE],
                    "overlap_fraction_per_axis": 1 - SIGLIP_TILE_STRIDE / SIGLIP_TILE_SIZE,
                    "tile_count": len(positions),
                    "tile_patch_grid_hw": [SIGLIP_TILE_SIZE // SIGLIP_PATCH_SIZE] * 2,
                    "patch_size": SIGLIP_PATCH_SIZE,
                    **aggregation,
                })
                scores[name], geometries[name] = score, geometry
                print(f"  siglip {name}: {score:.6f}; tiles={len(positions)}, "
                      f"global_grid={aggregation['global_grid_hw']}, "
                      f"compared={aggregation['valid_global_patches']}; "
                      f"{time.monotonic()-start:.1f}s", flush=True)
            finally:
                for canvas in canvases:
                    canvas.close()
    finally:
        del model
        if device.type == "cuda":
            torch.cuda.empty_cache()
    return scores, geometries, revision


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data-dir", required=True, type=Path)
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--batch-size", type=int, default=1,
                    help="Number of fixed SigLIP2 tiles encoded together; DINO remains full-page per image")
    ap.add_argument("--encoder-dtype", default="float32", choices=["auto", "float32", "float16", "bfloat16"])
    ap.add_argument("--lpips-net", default="alex", choices=["alex", "vgg", "squeeze"])
    ap.add_argument("--output", type=Path, help="New JSON output; default: <data-dir>/scores_tiled_patch_v3.json")
    args = ap.parse_args()
    if args.batch_size < 1:
        ap.error("--batch-size must be positive")
    out = args.output or args.data_dir / "scores_tiled_patch_v3.json"
    if out.exists() or out.is_symlink():
        ap.error("output already exists; choose a new --output path")
    cases = list_cases(args.data_dir)
    if not cases:
        ap.error("no cases with both target.png and render.png")
    device = torch.device(args.device)
    dtype = encoder_dtype(device, args.encoder_dtype)
    print(f"cases: {len(cases)}; version: {METRIC_VERSION}; encoder dtype: {dtype}", flush=True)
    per = {name: {} for name, _, _ in cases}
    revisions = {}

    scores, geometries, revision = score_siglip_tiled(cases, device, dtype, args.batch_size)
    revisions["siglip2"] = revision
    for name, score in scores.items():
        per[name]["siglip2"] = score
        per[name]["siglip2_geometry"] = geometries[name]

    scores, geometries, revision = score_dino_patchwise(cases, device, dtype)
    revisions["dinov2_large"] = revision
    for name, score in scores.items():
        per[name]["dinov2_large"] = score
        per[name]["dinov2_large_geometry"] = geometries[name]

    # Original SSIM and LPIPS calculation, kept separate from patchwise canvases.
    from torchmetrics.image.lpip import LearnedPerceptualImagePatchSimilarity
    lpips = LearnedPerceptualImagePatchSimilarity(net_type=args.lpips_net, normalize=True).to(device).eval()
    for name, tp, rp in cases:
        t_img, r_img = load_pair_rgb(tp, rp)
        try:
            ta = np.asarray(t_img)
            ra = np.asarray(r_img)
            per[name]["ssim"] = float(ssim_fn(ta, ra, channel_axis=-1, data_range=255))
            with torch.no_grad():
                tt = torch.from_numpy(ta).permute(2, 0, 1).unsqueeze(0).float().div(255).to(device)
                rt = torch.from_numpy(ra).permute(2, 0, 1).unsqueeze(0).float().div(255).to(device)
                per[name]["lpips"] = float(lpips(rt, tt))
            del tt, rt
        finally:
            t_img.close()
            r_img.close()
    keys = ("siglip2", "dinov2_large", "ssim", "lpips")
    summary = {
        "metric_version": METRIC_VERSION,
        "data_dir": str(args.data_dir), "n_cases": len(cases),
        "siglip2_id": SIGLIP_ID, "dinov2_id": DINOV2_ID, "model_revisions": revisions,
        "encoder_dtype": str(dtype), "lpips_net": args.lpips_net,
        "metric_config": {
            "siglip2": {
                "feature": "vision_model last_hidden_state patch tokens",
                "tile_size": SIGLIP_TILE_SIZE,
                "stride": SIGLIP_TILE_STRIDE,
                "overlap_fraction_per_axis": 0.5,
                "patch_size": SIGLIP_PATCH_SIZE,
                "patches_per_tile": SIGLIP_TILE_PATCHES,
                "resize": False,
                "center_crop": False,
                "tile_grid_padding": "right/bottom replicate padding; padded pixels have zero score weight",
                "comparison": "same-tile same-position patch cosine",
                "overlap_aggregation": "average observations per global patch, then valid-area-weighted full-page mean",
                "global_pooling": False,
                "patch_matching": False,
            },
            "dinov2_large": {"feature": "last_hidden_state excluding CLS", "patch_size": 14,
                             "resize": False, "center_crop": False, "comparison": "same-position cosine mean"},
            "canvas_alignment": "top-left common white canvas; no independent warping",
            "ssim_lpips": "legacy RGB policy; LANCZOS-resize render to native target size when needed",
            "cuda_attention": "SDPA flash/efficient only; no math fallback",
        },
        "means": {k: float(np.mean([per[name][k] for name, _, _ in cases])) for k in keys},
        "per_case": per,
    }
    with out.open("x", encoding="utf-8") as stream:
        json.dump(summary, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print("\nSigLIP2 tiled-patch v3 (SigLIP2 is not comparable to patchwise v2)")
    for key in keys:
        print(f"  {key}: {summary['means'][key]:.6f}")
    print("wrote", out)


if __name__ == "__main__":
    main()

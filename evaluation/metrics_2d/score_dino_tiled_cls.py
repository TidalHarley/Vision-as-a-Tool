#!/usr/bin/env python3
"""DINOv2 same-position overlapping-tile CLS similarity.

The reference and candidate retain native resolution. They are pasted at the
same top-left origin on a common white canvas, split into corresponding tiles,
and each tile is summarized by DINOv2-L's contextualized CLS token. The score
is the equal-weight mean cosine similarity over tile positions.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import time
from typing import Any

import numpy as np
from PIL import Image

MODEL_ID = "facebook/dinov2-large"
METRIC_VERSION = "dinov2-large-tiled-cls-v1"
DEFAULT_TILE_SIZE = 448  # 32 x 32 DINO patches; divisible by patch size 14.
DEFAULT_STRIDE = 224     # 50% overlap mitigates arbitrary tile boundaries.


def tile_starts(length: int, tile_size: int, stride: int) -> list[int]:
    """Cover [0, length) with fixed tiles and anchor the final tile to the edge."""
    if length < 1 or tile_size < 1 or stride < 1 or stride > tile_size:
        raise ValueError("length/tile_size/stride must be positive and stride <= tile_size")
    if length <= tile_size:
        return [0]
    starts = list(range(0, length - tile_size + 1, stride))
    final = length - tile_size
    if starts[-1] != final:
        starts.append(final)
    return starts


def tile_positions(width: int, height: int, tile_size: int, stride: int) -> list[tuple[int, int]]:
    return [(x, y) for y in tile_starts(height, tile_size, stride)
            for x in tile_starts(width, tile_size, stride)]


def coverage_normalized_weights(
    width: int,
    height: int,
    positions: list[tuple[int, int]],
    tile_size: int,
) -> list[float]:
    """Give every common-canvas pixel total mass one despite tile overlap.

    A pixel covered by k tiles contributes 1/k to each of them. This prevents a
    closely anchored final tile or the interior overlap from silently receiving
    extra aggregate weight. Padding outside the common canvas has zero weight.
    """
    coverage = np.zeros((height, width), dtype=np.uint16)
    for x, y in positions:
        coverage[y:min(height, y + tile_size), x:min(width, x + tile_size)] += 1
    if not np.all(coverage):
        raise ValueError("tile layout does not cover the common canvas")
    weights = []
    for x, y in positions:
        region = coverage[y:min(height, y + tile_size), x:min(width, x + tile_size)]
        weights.append(float(np.sum(1.0 / region, dtype=np.float64)))
    total = sum(weights)
    if not math.isfinite(total) or total <= 0:
        raise ValueError("invalid tile coverage weights")
    return [weight / total for weight in weights]


def load_rgb(path: Path) -> Image.Image:
    with Image.open(path) as source:
        if "A" in source.getbands() or "transparency" in source.info:
            rgba = source.convert("RGBA")
            try:
                background = Image.new("RGBA", source.size, (255, 255, 255, 255))
                try:
                    image = Image.alpha_composite(background, rgba).convert("RGB")
                finally:
                    background.close()
            finally:
                rgba.close()
        else:
            image = source.convert("RGB")
    return image


def common_white_canvases(reference_path: Path, candidate_path: Path) -> tuple[list[Image.Image], dict[str, Any]]:
    reference = load_rgb(reference_path)
    candidate = load_rgb(candidate_path)
    sizes = (reference.size, candidate.size)
    width = max(size[0] for size in sizes)
    height = max(size[1] for size in sizes)
    canvases = []
    try:
        for image in (reference, candidate):
            canvas = Image.new("RGB", (width, height), "white")
            canvas.paste(image, (0, 0))
            canvases.append(canvas)
    finally:
        reference.close()
        candidate.close()
    return canvases, {
        "reference_size": list(sizes[0]),
        "candidate_size": list(sizes[1]),
        "canvas_size": [width, height],
        "origin": "top-left",
        "padding_rgb": [255, 255, 255],
        "resize": False,
    }


def extract_tile(canvas: Image.Image, x: int, y: int, tile_size: int) -> Image.Image:
    """Return an exact tile_size square, padding only beyond the common canvas."""
    right = min(canvas.width, x + tile_size)
    bottom = min(canvas.height, y + tile_size)
    tile = Image.new("RGB", (tile_size, tile_size), "white")
    crop = canvas.crop((x, y, right, bottom))
    try:
        tile.paste(crop, (0, 0))
    finally:
        crop.close()
    return tile


def resolve_device_and_dtype(device_name: str, dtype_name: str):
    import torch

    device = torch.device("cuda" if device_name == "auto" and torch.cuda.is_available()
                          else "cpu" if device_name == "auto" else device_name)
    if dtype_name == "auto":
        dtype = torch.bfloat16 if device.type == "cuda" and torch.cuda.is_bf16_supported() else (
            torch.float16 if device.type == "cuda" else torch.float32)
    else:
        dtype = {"float32": torch.float32, "float16": torch.float16,
                 "bfloat16": torch.bfloat16}[dtype_name]
    if device.type == "cpu" and dtype != torch.float32:
        raise ValueError("CPU scoring requires float32")
    return device, dtype


def load_model(device, dtype):
    from transformers import AutoImageProcessor, AutoModel

    try:
        processor = AutoImageProcessor.from_pretrained(MODEL_ID)
        model = AutoModel.from_pretrained(
            MODEL_ID, dtype=dtype, attn_implementation="sdpa").to(device).eval()
    except OSError:
        processor = AutoImageProcessor.from_pretrained(MODEL_ID, local_files_only=True)
        model = AutoModel.from_pretrained(
            MODEL_ID, local_files_only=True, dtype=dtype,
            attn_implementation="sdpa").to(device).eval()
    return processor, model


def encode_cls(images: list[Image.Image], processor, model, device, dtype):
    import torch

    inputs = processor(
        images=images,
        do_resize=False,
        do_center_crop=False,
        return_tensors="pt",
    )
    expected = (images[0].height, images[0].width)
    if tuple(inputs["pixel_values"].shape[-2:]) != expected:
        raise ValueError("DINO processor changed the fixed tile size")
    inputs = inputs.to(device=device, dtype=dtype)
    with torch.inference_mode():
        # CLS is a learned, contextualized region summary, not an arithmetic patch mean.
        features = model(**inputs).last_hidden_state[:, 0, :]
    return features.to(device="cpu", dtype=torch.float32)


def score_pair(
    reference_path: Path,
    candidate_path: Path,
    processor,
    model,
    device,
    dtype,
    *,
    tile_size: int = DEFAULT_TILE_SIZE,
    stride: int = DEFAULT_STRIDE,
    batch_size: int = 8,
    include_tiles: bool = True,
) -> dict[str, Any]:
    import torch.nn.functional as F

    if tile_size % 14:
        raise ValueError("tile_size must be divisible by DINOv2 patch size 14")
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    canvases, geometry = common_white_canvases(reference_path, candidate_path)
    positions = tile_positions(geometry["canvas_size"][0], geometry["canvas_size"][1], tile_size, stride)
    weights = coverage_normalized_weights(
        geometry["canvas_size"][0], geometry["canvas_size"][1], positions, tile_size)
    scores: list[float] = []
    started = time.monotonic()
    try:
        for offset in range(0, len(positions), batch_size):
            batch_positions = positions[offset:offset + batch_size]
            reference_tiles = [extract_tile(canvases[0], x, y, tile_size) for x, y in batch_positions]
            candidate_tiles = [extract_tile(canvases[1], x, y, tile_size) for x, y in batch_positions]
            try:
                reference_cls = encode_cls(reference_tiles, processor, model, device, dtype)
                candidate_cls = encode_cls(candidate_tiles, processor, model, device, dtype)
                values = F.cosine_similarity(reference_cls, candidate_cls, dim=-1, eps=1e-8)
                if not values.isfinite().all():
                    raise ValueError("nonfinite tile cosine similarity")
                scores.extend(float(value) for value in values)
            finally:
                for tile in reference_tiles + candidate_tiles:
                    tile.close()
    finally:
        for canvas in canvases:
            canvas.close()
    array = np.asarray(scores, dtype=np.float64)
    if len(array) != len(positions) or not len(array):
        raise ValueError("tile score count mismatch")
    result: dict[str, Any] = {
        "score": float(np.dot(array, np.asarray(weights, dtype=np.float64))),
        "tile_unweighted_mean": float(array.mean()),
        "tile_median": float(np.median(array)),
        "tile_min": float(array.min()),
        "tile_p10": float(np.percentile(array, 10)),
        "tile_count": len(scores),
        "geometry": geometry,
        "elapsed_seconds": time.monotonic() - started,
    }
    if include_tiles:
        result["tiles"] = [
            {"x": x, "y": y, "width": tile_size, "height": tile_size,
             "cosine": score, "coverage_normalized_weight": weight}
            for (x, y), score, weight in zip(positions, scores, weights)
        ]
    return result


def list_cases(data_dir: Path) -> list[tuple[str, Path, Path]]:
    cases = []
    for directory in sorted(data_dir.glob("case-*"), key=lambda p: p.name):
        target, render = directory / "target.png", directory / "render.png"
        if target.is_file() and render.is_file():
            cases.append((directory.name, target, render))
    return cases


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--data-dir", type=Path, help="Directory of case-*/target.png and render.png")
    source.add_argument("--reference", type=Path, help="Single reference image")
    parser.add_argument("--candidate", type=Path, help="Single candidate image; required with --reference")
    parser.add_argument("--output", required=True, type=Path, help="New JSON output file")
    parser.add_argument("--device", default="auto")
    parser.add_argument("--dtype", default="float32",
                        choices=("auto", "float32", "float16", "bfloat16"))
    parser.add_argument("--tile-size", type=int, default=DEFAULT_TILE_SIZE)
    parser.add_argument("--stride", type=int, default=DEFAULT_STRIDE)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--omit-tile-details", action="store_true")
    args = parser.parse_args()
    if args.output.exists() or args.output.is_symlink():
        parser.error("output already exists; refusing to overwrite")
    if args.reference and not args.candidate:
        parser.error("--candidate is required with --reference")
    if args.candidate and not args.reference:
        parser.error("--candidate is only valid with --reference")
    if args.tile_size < 14 or args.tile_size % 14:
        parser.error("--tile-size must be a positive multiple of 14")
    if args.stride < 1 or args.stride > args.tile_size:
        parser.error("--stride must be in 1..tile-size")

    cases = (list_cases(args.data_dir) if args.data_dir else
             [(args.reference.stem, args.reference, args.candidate)])
    if not cases:
        parser.error("no valid image pairs found")
    device, dtype = resolve_device_and_dtype(args.device, args.dtype)
    processor, model = load_model(device, dtype)
    revision = getattr(model.config, "_commit_hash", None)
    per_case = {}
    for index, (name, reference, candidate) in enumerate(cases, 1):
        result = score_pair(
            reference, candidate, processor, model, device, dtype,
            tile_size=args.tile_size, stride=args.stride,
            batch_size=args.batch_size, include_tiles=not args.omit_tile_details,
        )
        per_case[name] = result
        print(f"[{index}/{len(cases)}] {name}: {result['score']:.6f}; "
              f"tiles={result['tile_count']}; {result['elapsed_seconds']:.1f}s", flush=True)
    scores = [result["score"] for result in per_case.values()]
    payload = {
        "schema_version": METRIC_VERSION,
        "metric": "DINOv2-L same-position overlapping-tile CLS coverage-normalized cosine mean",
        "model_id": MODEL_ID,
        "model_revision": revision,
        "device": str(device),
        "dtype": str(dtype),
        "n_cases": len(per_case),
        "mean": float(np.mean(scores)),
        "parameters": {
            "tile_size": args.tile_size,
            "stride": args.stride,
            "overlap_fraction_per_axis": 1 - args.stride / args.tile_size,
            "tile_weighting": "coverage-normalized: each common-canvas pixel has total mass one across overlapping tiles",
            "feature": "last_hidden_state CLS token at index 0",
            "aggregation": "same-position tile cosine, then coverage-normalized weighted mean",
            "resize": False,
            "center_crop": False,
            "canvas_alignment": "top-left common white canvas",
            "tile_boundary_policy": "final full tile anchored to right/bottom edge; pad only when canvas is smaller than a tile",
            "patch_matching": False,
            "note": "CLS is a learned contextual region summary, not a literal patch average",
        },
        "per_case": per_case,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    print("wrote", args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

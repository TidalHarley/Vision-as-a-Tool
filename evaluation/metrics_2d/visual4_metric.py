#!/usr/bin/env python3
"""Standalone implementation of the project's Visual4 metric."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from statistics import mean
from typing import Any

import cv2
import numpy as np


DEFAULT_CANNY_LOW = 100
DEFAULT_CANNY_HIGH = 200
DEFAULT_EDGE_TOLERANCE_PX = 1


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_rgb(path: Path) -> np.ndarray:
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"could not decode image: {path}")
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


def global_ssim(reference: np.ndarray, candidate: np.ndarray) -> float:
    """Global SSIM, computed per RGB channel and then channel-averaged."""
    x = reference.astype(np.float64) / 255.0
    y = candidate.astype(np.float64) / 255.0
    mu_x = x.mean(axis=(0, 1))
    mu_y = y.mean(axis=(0, 1))
    centered_x = x - mu_x
    centered_y = y - mu_y
    var_x = np.mean(centered_x * centered_x, axis=(0, 1))
    var_y = np.mean(centered_y * centered_y, axis=(0, 1))
    covariance = np.mean(centered_x * centered_y, axis=(0, 1))
    c1 = 0.01**2
    c2 = 0.03**2
    channel_scores = ((2 * mu_x * mu_y + c1) * (2 * covariance + c2)) / (
        (mu_x * mu_x + mu_y * mu_y + c1) * (var_x + var_y + c2)
    )
    return float(channel_scores.mean())


def pixel_mse(reference: np.ndarray, candidate: np.ndarray) -> float:
    delta = reference.astype(np.float64) / 255.0 - candidate.astype(np.float64) / 255.0
    return float(np.mean(delta * delta))


def edge_scores(
    reference: np.ndarray,
    candidate: np.ndarray,
    canny_low: int = DEFAULT_CANNY_LOW,
    canny_high: int = DEFAULT_CANNY_HIGH,
    tolerance_px: int = DEFAULT_EDGE_TOLERANCE_PX,
) -> dict[str, float | int]:
    ref_gray = cv2.cvtColor(reference, cv2.COLOR_RGB2GRAY)
    cand_gray = cv2.cvtColor(candidate, cv2.COLOR_RGB2GRAY)
    ref_edges = cv2.Canny(ref_gray, canny_low, canny_high) > 0
    cand_edges = cv2.Canny(cand_gray, canny_low, canny_high) > 0

    if tolerance_px:
        size = 2 * tolerance_px + 1
        kernel = np.ones((size, size), dtype=np.uint8)
        dilated_ref = cv2.dilate(ref_edges.astype(np.uint8), kernel) > 0
        dilated_cand = cv2.dilate(cand_edges.astype(np.uint8), kernel) > 0
    else:
        dilated_ref = ref_edges
        dilated_cand = cand_edges

    ref_count = int(ref_edges.sum())
    cand_count = int(cand_edges.sum())
    precision = (
        float(np.logical_and(cand_edges, dilated_ref).sum() / cand_count)
        if cand_count
        else (1.0 if not ref_count else 0.0)
    )
    recall = (
        float(np.logical_and(ref_edges, dilated_cand).sum() / ref_count)
        if ref_count
        else (1.0 if not cand_count else 0.0)
    )
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "reference_edge_pixels": ref_count,
        "candidate_edge_pixels": cand_count,
    }


def load_image_regions(annotation_path: Path, reference_path: Path) -> tuple[list[list[int]], dict[str, Any]]:
    annotation = json.loads(annotation_path.read_text(encoding="utf-8"))
    expected_hash = (annotation.get("reference") or {}).get("sha256")
    actual_hash = sha256_file(reference_path)
    if expected_hash and expected_hash != actual_hash:
        raise ValueError(
            f"reference annotation hash mismatch: expected {expected_hash}, got {actual_hash}"
        )

    regions: list[list[int]] = []
    for element in annotation.get("elements", []):
        if element.get("asset_type") != "image":
            continue
        box = element.get("bbox_px")
        if not isinstance(box, list) or len(box) != 4:
            raise ValueError(f"invalid image bbox_px: {box!r}")
        regions.append([int(value) for value in box])
    return regions, annotation


def image_region_mse(
    reference: np.ndarray,
    candidate: np.ndarray,
    regions: list[list[int]],
) -> tuple[float | None, list[float]]:
    if not regions:
        return None, []
    reference_float = reference.astype(np.float64) / 255.0
    candidate_float = candidate.astype(np.float64) / 255.0
    values: list[float] = []
    for x1, y1, x2, y2 in regions:
        crop_ref = reference_float[y1:y2, x1:x2]
        crop_cand = candidate_float[y1:y2, x1:x2]
        if crop_ref.size == 0 or crop_ref.shape != crop_cand.shape:
            values.append(1.0)
        else:
            values.append(float(np.mean((crop_ref - crop_cand) ** 2)))
    return mean(values), values


def visual4_from_components(
    ssim: float,
    pixel_mse_value: float,
    edge_f1: float,
    image_region_mse_value: float,
) -> float:
    return 100 * mean((ssim, 1 - pixel_mse_value, edge_f1, 1 - image_region_mse_value))


def score_pair(reference_path: Path, candidate_path: Path, annotation_path: Path) -> dict[str, Any]:
    reference = load_rgb(reference_path)
    candidate = load_rgb(candidate_path)
    if reference.shape != candidate.shape:
        raise ValueError(f"raster shape mismatch: {reference.shape} != {candidate.shape}")

    regions, annotation = load_image_regions(annotation_path, reference_path)
    if not regions:
        raise ValueError("ImageRegionMSE is N/A: annotation contains no asset_type=image regions")

    edge = edge_scores(reference, candidate)
    region_mse, region_values = image_region_mse(reference, candidate, regions)
    assert region_mse is not None

    metrics = {
        "ssim": round(global_ssim(reference, candidate), 8),
        "pixel_mse": round(pixel_mse(reference, candidate), 8),
        "edge_precision": round(float(edge["precision"]), 8),
        "edge_recall": round(float(edge["recall"]), 8),
        "edge_f1": round(float(edge["f1"]), 8),
        "image_region_mse": round(region_mse, 8),
    }
    visual4 = round(
        visual4_from_components(
            metrics["ssim"],
            metrics["pixel_mse"],
            metrics["edge_f1"],
            metrics["image_region_mse"],
        ),
        8,
    )

    return {
        "schema_version": "visual4-standalone-v1",
        "case_id": annotation.get("case_id"),
        "reference": {
            "path": str(reference_path),
            "sha256": sha256_file(reference_path),
            "width": int(reference.shape[1]),
            "height": int(reference.shape[0]),
        },
        "candidate": {
            "path": str(candidate_path),
            "sha256": sha256_file(candidate_path),
        },
        "parameters": {
            "ssim": "global RGB-channel mean; C1=0.01^2; C2=0.03^2",
            "canny_low": DEFAULT_CANNY_LOW,
            "canny_high": DEFAULT_CANNY_HIGH,
            "edge_tolerance_px": DEFAULT_EDGE_TOLERANCE_PX,
            "image_region_weighting": "equal weight per annotated image region",
        },
        "image_reference_count": len(regions),
        "image_region_mse_per_region": [round(value, 8) for value in region_values],
        "reference_edge_pixels": int(edge["reference_edge_pixels"]),
        "candidate_edge_pixels": int(edge["candidate_edge_pixels"]),
        "metrics": metrics,
        "visual4": visual4,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Compute Visual4 for one reference/candidate pair.")
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--annotations", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    result = score_pair(args.reference, args.candidate, args.annotations)
    payload = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


#!/usr/bin/env python3
"""Unified Offline Evaluation CLI for Vision-as-a-Tool Benchmarks.

Computes the exact metrics reported in Table 1, Table 2, and Table 3 of the paper:
  * 2D Perceptual Fidelity:
      - SigLIP2 (google/siglip2-so400m-patch16-naflex, 448x448 tiles @ stride 224)
      - DINOv2  (facebook/dinov2-large, 448x448 tiles @ stride 224, CLS cosine)
      - LPIPS   (AlexNet backbone, normalized RGB [0, 1])
  * 2D Structural Fidelity:
      - SSIM local  (windowed RGB SSIM, data_range=255)
      - SSIM global (whole-canvas RGB channel mean/variance/covariance SSIM)
      - Pixel MSE   (RGB normalized to [0, 1])
      - Canny Edge Precision, Recall, F1 (for Image-to-HTML and Image-to-SVG, 1px tolerance)
  * 3D Geometric Accuracy (for Image-to-3D, following official 3DCodeBench protocol):
      - Chamfer Distance (8,192 surface points, unit-sphere normalized, min over 0/90/180/270° yaw)
      - Uni3D Similarity (BAAI/Uni3D-giant 6D XYZ+RGB point-cloud cosine similarity, optional if weights provided)

Usage:
  python evaluation/evaluate.py \\
      --task svg \\
      --benchmark-dir benchmarks/image2svg \\
      --predictions-dir outputs/svg/claude-opus-4-8/vharness \\
      --output scores_svg.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

EVAL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(EVAL_DIR / "metrics_2d"))
sys.path.insert(0, str(EVAL_DIR / "metrics_3d" / "official_3dcodebench"))

import score_dino_tiled_cls as dino_mod
import score_siglip2_tiled as siglip_mod
import visual4_metric as struct_mod


def _composite_white_rgb(path: Path) -> Image.Image:
    return dino_mod.load_rgb(path)


def _score_2d_pair(
    ref_path: Path,
    cand_path: Path,
    *,
    include_edges: bool,
    siglip_bundle: tuple[Any, Any] | None,
    dino_bundle: tuple[Any, Any] | None,
    lpips_fn: Any | None,
    device: Any,
    dtype: Any,
) -> dict[str, float]:
    import torch
    import torch.nn.functional as F
    from skimage.metrics import structural_similarity as ssim_fn

    ref_im = _composite_white_rgb(ref_path)
    cand_im = _composite_white_rgb(cand_path)
    try:
        cand_resized = cand_im.resize(ref_im.size, Image.LANCZOS) if cand_im.size != ref_im.size else cand_im
        ref_arr = np.asarray(ref_im)
        cand_arr = np.asarray(cand_resized)

        out: dict[str, float] = {
            "ssim_local": float(ssim_fn(ref_arr, cand_arr, channel_axis=-1, data_range=255)),
            "ssim_global": float(struct_mod.global_ssim(ref_arr, cand_arr)),
            "pixel_mse": float(struct_mod.pixel_mse(ref_arr, cand_arr)),
        }
        if include_edges:
            edges = struct_mod.edge_scores(ref_arr, cand_arr)
            out["edge_precision"] = float(edges["precision"])
            out["edge_recall"] = float(edges["recall"])
            out["edge_f1"] = float(edges["f1"])

        if lpips_fn is not None:
            with torch.no_grad():
                tt = torch.from_numpy(ref_arr).permute(2, 0, 1).unsqueeze(0).float().div(255.0).to(device)
                rt = torch.from_numpy(cand_arr).permute(2, 0, 1).unsqueeze(0).float().div(255.0).to(device)
                out["lpips"] = float(lpips_fn(rt, tt))

        if dino_bundle is not None:
            dino_proc, dino_model = dino_bundle
            dino_res = dino_mod.score_pair(
                ref_path, cand_path, dino_proc, dino_model, device, dtype, include_tiles=False
            )
            out["dinov2"] = float(dino_res["score"])

        if siglip_bundle is not None:
            sig_proc, sig_model = siglip_bundle
            canvases, geom = siglip_mod.siglip_tiled_canvases(ref_path, cand_path)
            try:
                pw, ph = geom["padded_canvas_size"]
                positions = siglip_mod.regular_tile_positions(pw, ph)
                tile_scores = []
                for off in range(0, len(positions), 4):
                    bpos = positions[off : off + 4]
                    t_tiles = siglip_mod.extract_tiles(canvases[0], bpos)
                    r_tiles = siglip_mod.extract_tiles(canvases[1], bpos)
                    try:
                        tf = siglip_mod.encode_siglip_tile_patches(t_tiles, sig_proc, sig_model, device, dtype)
                        rf = siglip_mod.encode_siglip_tile_patches(r_tiles, sig_proc, sig_model, device, dtype)
                        sim = F.cosine_similarity(tf, rf, dim=-1, eps=1e-8)
                        tile_scores.extend(sim.numpy())
                    finally:
                        for t in t_tiles + r_tiles:
                            t.close()
                sig_score, _ = siglip_mod.aggregate_siglip_tile_scores(tile_scores, positions, geom)
                out["siglip2"] = float(sig_score)
            finally:
                for c in canvases:
                    c.close()

        return out
    finally:
        ref_im.close()
        cand_im.close()


def _score_chamfer_3d(gt_glb: Path, pred_glb: Path, n_points: int = 8192) -> dict[str, float]:
    import shape_chamfer as sc

    gt_mesh = sc.load_as_single_mesh(gt_glb)
    pred_mesh = sc.load_as_single_mesh(pred_glb)
    rng_gt = np.random.default_rng(0)
    rng_pr = np.random.default_rng(0)
    pts_gt = sc.normalize_unit_sphere(sc.sample_surface(gt_mesh, n_points, rng_gt))
    pts_pr = sc.normalize_unit_sphere(sc.sample_surface(pred_mesh, n_points, rng_pr))
    per_yaw = {}
    for deg in (0, 90, 180, 270):
        rot = sc.rotate_yaw(pts_pr, deg)
        per_yaw[str(deg)] = float(sc.chamfer_l2_sq(pts_gt, rot))
    return {"chamfer": min(per_yaw.values()), "chamfer_yaw0": per_yaw["0"]}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--task", required=True, choices=("html", "svg", "3d"))
    ap.add_argument("--benchmark-dir", required=True, type=Path, help="Path to benchmarks/image2{html,svg,3d}")
    ap.add_argument("--predictions-dir", required=True, type=Path, help="Directory containing <case_id>/render.png (and render_0XX.png + render.glb for 3D)")
    ap.add_argument("--split", default="all", choices=("all", "subset50", "extra50"))
    ap.add_argument("--device", default="auto", help="cuda or cpu (default: auto)")
    ap.add_argument("--skip-foundation-models", action="store_true", help="Only run fast CPU/OpenCV structural & Chamfer metrics (skip SigLIP2/DINOv2/LPIPS)")
    ap.add_argument("--uni3d-repo", type=Path, default=None, help="Optional path to cloned BAAI/Uni3D repository for 3D Uni3D cosine metric")
    ap.add_argument("--uni3d-ckpt", type=Path, default=None, help="Optional path to Uni3D-giant model.pt checkpoint")
    ap.add_argument("--output", required=True, type=Path, help="Output JSON report path")
    args = ap.parse_args()

    manifest = json.loads((args.benchmark_dir / "manifest.json").read_text(encoding="utf-8"))
    if args.split == "all":
        case_ids = [c["case_id"] for c in manifest["cases"]]
    else:
        case_ids = manifest[f"{args.split}_cases"]

    device = None
    dtype = None
    siglip_bundle = None
    dino_bundle = None
    lpips_fn = None

    if not args.skip_foundation_models:
        import torch
        from transformers import AutoImageProcessor, AutoModel
        from torchmetrics.image.lpip import LearnedPerceptualImagePatchSimilarity

        device, dtype = dino_mod.resolve_device_and_dtype(args.device, "float32")
        print(f"Loading 2D perceptual models on {device} ({dtype})...", flush=True)
        dino_bundle = dino_mod.load_model(device, dtype)
        sig_proc = siglip_mod.load_pretrained(AutoImageProcessor, siglip_mod.SIGLIP_ID)
        sig_model = siglip_mod.load_pretrained(
            AutoModel, siglip_mod.SIGLIP_ID, dtype=dtype, attn_implementation="sdpa"
        ).to(device).eval()
        sig_model.vision_model.use_head = False
        siglip_bundle = (sig_proc, sig_model)
        lpips_fn = LearnedPerceptualImagePatchSimilarity(net_type="alex", normalize=True).to(device).eval()

    uni3d_scorer = None
    if args.task == "3d" and args.uni3d_repo and args.uni3d_ckpt:
        import torch
        import shape_uni3d as su

        u_dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        uni3d_scorer = (su, su.build_uni3d_model(args.uni3d_repo, args.uni3d_ckpt, u_dev), u_dev)

    per_case: dict[str, dict[str, Any]] = {}
    for idx, cid in enumerate(case_ids, 1):
        case_bench = args.benchmark_dir / "cases" / cid
        case_pred = args.predictions_dir / cid
        if not case_pred.is_dir():
            print(f"[{idx}/{len(case_ids)}] {cid}: MISSING prediction directory", flush=True)
            continue

        if args.task in ("html", "svg"):
            cand_png = case_pred / "render.png"
            if not cand_png.is_file():
                print(f"[{idx}/{len(case_ids)}] {cid}: MISSING render.png", flush=True)
                continue
            scores = _score_2d_pair(
                case_bench / "target.png",
                cand_png,
                include_edges=True,
                siglip_bundle=siglip_bundle,
                dino_bundle=dino_bundle,
                lpips_fn=lpips_fn,
                device=device,
                dtype=dtype,
            )
            per_case[cid] = scores
        else:
            view_scores = []
            for tag in ("005", "015", "025", "035"):
                tv = case_bench / f"target_{tag}.png"
                rv = case_pred / f"render_{tag}.png"
                if not rv.is_file():
                    break
                view_scores.append(
                    _score_2d_pair(
                        tv,
                        rv,
                        include_edges=False,
                        siglip_bundle=siglip_bundle,
                        dino_bundle=dino_bundle,
                        lpips_fn=lpips_fn,
                        device=device,
                        dtype=dtype,
                    )
                )
            if len(view_scores) != 4:
                print(f"[{idx}/{len(case_ids)}] {cid}: INCOMPLETE 4-view renders", flush=True)
                continue
            scores = {k: float(np.mean([vs[k] for vs in view_scores])) for k in view_scores[0]}
            pred_glb = case_pred / "render.glb"
            gt_glb = args.benchmark_dir / "gt_meshes" / f"{cid}.glb"
            if pred_glb.is_file() and gt_glb.is_file():
                scores.update(_score_chamfer_3d(gt_glb, pred_glb))
                if uni3d_scorer is not None:
                    su, u_model, u_dev = uni3d_scorer
                    gt_pc = su.sample_xyz_rgb(gt_glb, 8192, seed=0)
                    pr_pc = su.sample_xyz_rgb(pred_glb, 8192, seed=0)
                    gt_emb = su.encode_pc(u_model, gt_pc, u_dev)
                    pr_emb = su.encode_pc(u_model, pr_pc, u_dev)
                    scores["uni3d"] = float(np.dot(gt_emb, pr_emb))
            per_case[cid] = scores

        summary_str = ", ".join(f"{k}={v:.4f}" for k, v in list(per_case[cid].items())[:4])
        print(f"[{idx}/{len(case_ids)}] {cid}: {summary_str}", flush=True)

    metric_names = sorted({k for row in per_case.values() for k in row})
    means = {
        m: round(float(np.mean([row[m] for row in per_case.values() if m in row])), 6)
        for m in metric_names
    }
    report = {
        "task": args.task,
        "split": args.split,
        "evaluated_cases": len(per_case),
        "total_split_cases": len(case_ids),
        "means": means,
        "per_case": per_case,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("\n=== Aggregate Mean Scores ===")
    for k, v in means.items():
        print(f"  {k:<18}: {v:.4f}")
    print(f"Saved evaluation report to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

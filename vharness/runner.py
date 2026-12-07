#!/usr/bin/env python3
"""Unified VHarness Agent Runner across Image-to-HTML, Image-to-SVG, and Image-to-3D.

Supports all four experimental configurations from the paper:
  - --mode baseline   (Thinking-with-Images w/o VHarness)
  - --mode vharness   (Vision-as-a-Tool w/ VHarness 5 atomic MCP actions; supports --vision and --blind)
  - --mode freestyle  (Single free-form MLLM interface ablation `mcp__raw_mllm__call`)

Example:
  python -m vharness.runner --task svg --mode vharness --case 001 --model claude-opus-4-8
  python -m vharness.runner --task html --mode vharness --blind --case 001 --model glm-5.2
  python -m vharness.runner --task 3d --mode vharness --case ArmChair_seed0 --model claude-opus-4-8
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from PIL import Image

from vharness import config, gate


def _prepare_workspace(task: str, case_id: str, out_ws: Path) -> None:
    spec = config.TASK_SPECS[task]
    case_src = spec["benchmark_dir"] / "cases" / case_id
    if not case_src.is_dir():
        raise FileNotFoundError(f"Benchmark case not found: {case_src}")
    out_ws.mkdir(parents=True, exist_ok=True)

    if task == "html":
        shutil.copy2(case_src / "target.png", out_ws / "target.png")
        shutil.copy2(case_src / "provided_assets.json", out_ws / "provided_assets.json")
        if (case_src / "assets").is_dir():
            if (out_ws / "assets").exists():
                shutil.rmtree(out_ws / "assets")
            shutil.copytree(case_src / "assets", out_ws / "assets")
        render_helper = f"""# Auto-generated workspace render.py for Image-to-HTML
import sys
from pathlib import Path
sys.path.insert(0, {str(config.ROOT)!r})
from vharness.gate import render_html
ws = Path(__file__).resolve().parent
code = ws / "code.html"
if not code.is_file():
    print("render: ERR no ./code.html yet"); raise SystemExit(1)
audit = render_html(code, ws / "render.png")
print("render: ok -> render.png", audit.get("page_size"))
if audit.get("source_issues"):
    print("render: SOURCE_ISSUES", audit["source_issues"])
"""
        (out_ws / "render.py").write_text(render_helper, encoding="utf-8")

    elif task == "svg":
        shutil.copy2(case_src / "target.png", out_ws / "target.png")
        render_helper = f"""# Auto-generated workspace render.py for Image-to-SVG
import sys
from pathlib import Path
sys.path.insert(0, {str(config.ROOT)!r})
from vharness.gate import audit_svg_source, render_svg
ws = Path(__file__).resolve().parent
code = ws / "code.svg"
if not code.is_file():
    print("render: ERR no ./code.svg yet"); raise SystemExit(1)
issues = audit_svg_source(code)
if issues:
    print("render: SOURCE_ISSUES", issues)
render_svg(code, ws / "render.png")
print("render: ok -> render.png")
"""
        (out_ws / "render.py").write_text(render_helper, encoding="utf-8")

    elif task == "3d":
        shutil.copy2(case_src / "render_policy.json", out_ws / "render_policy.json")
        views = []
        for tag in config.VIEW_TAGS:
            src_v = case_src / f"target_{tag}.png"
            dst_v = out_ws / f"target_{tag}.png"
            shutil.copy2(src_v, dst_v)
            views.append(dst_v)
        # Create 2x2 target.png montage for whole-object comparisons
        imgs = [Image.open(p).convert("RGB") for p in views]
        cw, ch = imgs[0].size
        grid = Image.new("RGB", (cw * 2, ch * 2), (255, 255, 255))
        for idx, im in enumerate(imgs):
            grid.paste(im, ((idx % 2) * cw, (idx // 2) * ch))
            im.close()
        grid.save(out_ws / "target.png")

        build_py = config.VHARNESS_DIR / "renderers" / "blender_build_glb.py"
        render_views_py = config.VHARNESS_DIR / "renderers" / "blender_render_views.py"
        render_helper = f"""# Auto-generated workspace render.py for Image-to-3D (Shared Camera & Lighting Rig)
import json, shutil, subprocess, sys
from pathlib import Path
from PIL import Image

ws = Path(__file__).resolve().parent
code = ws / "code.py"
if not code.is_file():
    print("render: ERR_NOCODE no ./code.py"); raise SystemExit(1)

blender = {str(config.BLENDER_PATH)!r}
glb_out = ws / "render.glb"
build_rep = ws / ".vharness_tmp" / "build_report.json"
render_dir = ws / ".vharness_tmp" / "renders"
render_rep = ws / ".vharness_tmp" / "render_report.json"
render_dir.mkdir(parents=True, exist_ok=True)

r1 = subprocess.run(
    [blender, "--background", "--factory-startup", "--python", {str(build_py)!r}, "--",
     "--source", str(code), "--output", str(glb_out), "--report", str(build_rep)],
    capture_output=True, text=True, timeout={config.RENDER_TIMEOUT}
)
if r1.returncode != 0 or not glb_out.is_file():
    err = json.loads(build_rep.read_text()).get("error") if build_rep.is_file() else (r1.stderr[-600:] or r1.stdout[-600:])
    print("render: ERR_BUILD", err); raise SystemExit(1)

r2 = subprocess.run(
    [blender, "--background", "--factory-startup", "--python", {str(render_views_py)!r}, "--",
     "--glb", str(glb_out), "--policy", str(ws / "render_policy.json"),
     "--output", str(render_dir), "--report", str(render_rep)],
    capture_output=True, text=True, timeout={config.RENDER_TIMEOUT}
)
if r2.returncode != 0:
    err = json.loads(render_rep.read_text()).get("error") if render_rep.is_file() else (r2.stderr[-600:] or r2.stdout[-600:])
    print("render: ERR_RENDER", err); raise SystemExit(1)

tags = ("005", "015", "025", "035")
rendered = []
for t in tags:
    src = render_dir / f"Image_{{t}}.png"
    dst = ws / f"render_{{t}}.png"
    shutil.copy2(src, dst)
    rendered.append(Image.open(dst).convert("RGBA"))

bg_views = []
for im in rendered:
    bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
    bg_views.append(Image.alpha_composite(bg, im).convert("RGB"))
    im.close()
cw, ch = bg_views[0].size
montage = Image.new("RGB", (cw * 2, ch * 2), (255, 255, 255))
for i, im in enumerate(bg_views):
    montage.paste(im, ((i % 2) * cw, (i // 2) * ch))
    im.close()
montage.save(ws / "render.png")
print("render: OK n_views: 4 -> render_005..035.png, render.png, render.glb")
"""
        (out_ws / "render.py").write_text(render_helper, encoding="utf-8")


def _select_skill(task: str, mode: str, vision: bool) -> Path:
    skills = config.TASK_SPECS[task]["skills"]
    if mode == "baseline":
        if not vision:
            raise ValueError("Text-only (blind) agents cannot run in baseline mode without VHarness.")
        return skills["baseline"]
    if mode == "freestyle":
        return skills["freestyle"]
    return skills["vharness_visual" if vision else "vharness_blind"]


def _build_mcp_config(ws: Path, task: str, mode: str) -> Path:
    mcp_dir = ws / ".vharness_tmp"
    mcp_dir.mkdir(parents=True, exist_ok=True)
    mcp_path = mcp_dir / "mcp_config.json"
    env_vars = {
        "WORKSPACE": str(ws),
        "TASK": task,
        "PERCEPTION_BASE_URL": config.PERCEPTION_BASE_URL,
        "PERCEPTION_API_KEY": config.PERCEPTION_API_KEY,
        "PERCEPTION_MODEL": config.PERCEPTION_MODEL,
        "PERCEPTION_EFFORT": config.PERCEPTION_EFFORT,
    }
    if mode == "vharness":
        servers = {
            "atomic": {
                "command": config.PYTHON,
                "args": [str(config.VHARNESS_DIR / "mcp_atomic_server.py")],
                "env": env_vars,
            }
        }
    elif mode == "freestyle":
        servers = {
            "raw_mllm": {
                "command": config.PYTHON,
                "args": [str(config.VHARNESS_DIR / "mcp_freestyle_server.py")],
                "env": env_vars,
            }
        }
    else:
        servers = {}
    mcp_path.write_text(json.dumps({"mcpServers": servers}, indent=2) + "\n", encoding="utf-8")
    return mcp_path


def run_case(
    task: str,
    mode: str,
    case_id: str,
    *,
    model: str | None = None,
    effort: str | None = None,
    vision: bool = True,
    max_epochs: int | None = None,
    output_root: Path | None = None,
) -> dict[str, Any]:
    agent_model = model or config.AGENT_MODEL
    agent_effort = effort if effort is not None else config.AGENT_EFFORT
    epochs_cap = 1 if mode == "baseline" else (max_epochs or config.MAX_EPOCHS)
    ws = (output_root or config.OUTPUT_DIR) / task / agent_model.replace("/", "_") / mode / case_id
    _prepare_workspace(task, case_id, ws)

    skill_file = _select_skill(task, mode, vision)
    mcp_file = _build_mcp_config(ws, task, mode)
    hook_cmd = f'"{config.PYTHON}" "{config.VHARNESS_DIR / "sandbox_hook.py"}"'

    sandbox_env: dict[str, str] = {"WORKSPACE": str(ws)}
    if config.ANTHROPIC_BASE_URL:
        sandbox_env["ANTHROPIC_BASE_URL"] = config.ANTHROPIC_BASE_URL
    if config.ANTHROPIC_API_KEY:
        sandbox_env["ANTHROPIC_API_KEY"] = config.ANTHROPIC_API_KEY
    if config.ANTHROPIC_AUTH_TOKEN:
        sandbox_env["ANTHROPIC_AUTH_TOKEN"] = config.ANTHROPIC_AUTH_TOKEN

    settings = {
        "env": sandbox_env,
        "hooks": {
            "PreToolUse": [
                {
                    "matcher": "Bash|Write|Edit|MultiEdit|Read|Glob|Grep",
                    "hooks": [{"type": "command", "command": hook_cmd}],
                }
            ]
        },
    }

    disallowed = ["NotebookEdit", "Glob", "Grep", "Task", "Workflow", "WebFetch", "WebSearch", "Skill", "ExitPlanMode"]
    if not vision:
        disallowed.append("Read")

    code_name = config.TASK_SPECS[task]["code_name"]
    initial_prompt = f"Reproduce the target visual input in this workspace as `./{code_name}` following your instructions."
    prompt = initial_prompt
    logs_dir = ws / "logs"
    logs_dir.mkdir(exist_ok=True)

    started = time.time()
    history: list[dict[str, Any]] = []
    accepted = False

    for ep in range(1, epochs_cap + 1):
        cmd = [
            config.CLAUDE_CLI,
            "-p",
            prompt,
            "--settings",
            json.dumps(settings),
            "--append-system-prompt-file",
            str(skill_file),
            "--mcp-config",
            str(mcp_file),
            "--strict-mcp-config",
            "--dangerously-skip-permissions",
            "--disallowed-tools",
            *disallowed,
            "--output-format",
            "stream-json",
            "--verbose",
            "--model",
            agent_model,
        ]
        if agent_effort:
            cmd += ["--effort", agent_effort]

        env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
        env["WORKSPACE"] = str(ws)
        env["PYTHONIOENCODING"] = "utf-8"

        print(f"[{task}/{mode}] {case_id} — Epoch {ep}/{epochs_cap} (model={agent_model}, vision={vision})", flush=True)
        log_file = logs_dir / f"epoch_{ep}.jsonl"
        tool_counts: dict[str, int] = {}
        with log_file.open("w", encoding="utf-8") as lf:
            proc = subprocess.Popen(
                cmd,
                cwd=str(ws),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            assert proc.stdout is not None
            for line in proc.stdout:
                lf.write(line)
                lf.flush()
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                if ev.get("type") == "assistant":
                    for b in (ev.get("message") or {}).get("content", []):
                        if b.get("type") == "tool_use":
                            tname = b.get("name", "unknown")
                            tool_counts[tname] = tool_counts.get(tname, 0) + 1
            proc.wait()

        if mode != "vharness":
            # Ensure final render exists for baseline / freestyle evaluation
            if (ws / code_name).is_file() and not (ws / "render.png").is_file():
                subprocess.run([config.PYTHON, "render.py"], cwd=str(ws), capture_output=True)
            history.append({"epoch": ep, "tool_counts": tool_counts})
            accepted = (ws / code_name).is_file()
            break

        verdict = gate.check_gate(ws, task=task, epoch=ep)
        history.append({"epoch": ep, "tool_counts": tool_counts, "gate": verdict})
        if verdict["passed"]:
            accepted = True
            print(f"[{task}/{mode}] {case_id} — Gate PASSED at epoch {ep}", flush=True)
            break
        prompt = (
            "The external gate rejected your candidate. Fix every reported discrepancy below, "
            f"re-run `python render.py`, verify with your tools, and save `./{code_name}`:\n\n"
            + json.dumps(verdict["issues"], indent=2, ensure_ascii=False)
        )

    result = {
        "task": task,
        "mode": mode,
        "case_id": case_id,
        "model": agent_model,
        "vision": vision,
        "perception_model": config.PERCEPTION_MODEL if mode in ("vharness", "freestyle") else None,
        "accepted": accepted,
        "epochs_run": len(history),
        "elapsed_seconds": round(time.time() - started, 2),
        "history": history,
    }
    (ws / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--task", required=True, choices=("html", "svg", "3d"))
    ap.add_argument("--mode", default="vharness", choices=("baseline", "vharness", "freestyle"))
    ap.add_argument("--case", help="Single benchmark case_id to run (omit with --all or --split)")
    ap.add_argument("--split", choices=("subset50", "extra50", "all"), help="Run an entire benchmark split")
    ap.add_argument("--model", default=None, help="Coding agent model ID (default: env AGENT_MODEL or claude-opus-4-8)")
    ap.add_argument("--effort", default=None, choices=("low", "medium", "high", "xhigh", "max"))
    ap.add_argument("--blind", action="store_true", help="Run as a text-only coding agent (disables intrinsic Read, enables transcribe)")
    ap.add_argument("--max-epochs", type=int, default=None)
    ap.add_argument("--output-dir", type=Path, default=None)
    args = ap.parse_args()

    vision = not args.blind
    if args.case:
        cases = [args.case]
    elif args.split:
        manifest_path = config.TASK_SPECS[args.task]["benchmark_dir"] / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if args.split == "all":
            cases = [c["case_id"] for c in manifest["cases"]]
        else:
            cases = manifest[f"{args.split}_cases"]
    else:
        ap.error("Provide either --case <case_id> or --split <subset50|extra50|all>")

    for idx, cid in enumerate(cases, 1):
        print(f"\n=== [{idx}/{len(cases)}] Running {args.task} | {args.mode} | {cid} ===")
        res = run_case(
            args.task,
            args.mode,
            cid,
            model=args.model,
            effort=args.effort,
            vision=vision,
            max_epochs=args.max_epochs,
            output_root=args.output_dir,
        )
        print(f"Finished {cid}: accepted={res['accepted']} in {res['epochs_run']} epoch(s) ({res['elapsed_seconds']}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

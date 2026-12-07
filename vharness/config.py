"""Central configuration for Vision-as-a-Tool (VHarness).

All model names, endpoints, and runtime paths are environment-configurable.
No proprietary endpoints, API keys, or host-specific paths are hardcoded.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VHARNESS_DIR = Path(__file__).resolve().parent
SKILLS_DIR = ROOT / "skills"
BENCHMARKS_DIR = Path(os.environ.get("VHARNESS_BENCHMARKS_DIR", str(ROOT / "benchmarks")))
OUTPUT_DIR = Path(os.environ.get("VHARNESS_OUTPUT_DIR", str(ROOT / "outputs")))

# ── Coding Agent (Orchestrator) Configuration ──────────────────────────────
# Driven via Claude Code CLI (`claude -p`), or via anthropic_to_openai_adapter.py
# for OpenAI-compatible / text-only coding agents (e.g., GPT, GLM-5.2, GLM-5.3-Flash).
CLAUDE_CLI = os.environ.get("CLAUDE_CLI", "claude")
AGENT_MODEL = os.environ.get("AGENT_MODEL", "claude-opus-4-8")
AGENT_EFFORT = os.environ.get("AGENT_EFFORT", "high")
AGENT_VISION = os.environ.get("AGENT_VISION", "1").lower() not in ("0", "false", "no", "blind")
ANTHROPIC_BASE_URL = os.environ.get("ANTHROPIC_BASE_URL", "")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
ANTHROPIC_AUTH_TOKEN = os.environ.get("ANTHROPIC_AUTH_TOKEN", "")

# ── External Visual Utility MLLM (U_phi) Configuration ─────────────────────
# OpenAI-compatible /v1/chat/completions endpoint serving the external MLLM
# (e.g., gemini-3.8-flash, gpt-4o, claude-opus-4-8 via OpenAI-compat gateway, vLLM, etc.).
PERCEPTION_BASE_URL = os.environ.get("PERCEPTION_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai").rstrip("/")
PERCEPTION_API_KEY = os.environ.get("PERCEPTION_API_KEY", os.environ.get("OPENAI_API_KEY", ""))
PERCEPTION_MODEL = os.environ.get("PERCEPTION_MODEL", "gemini-2.5-flash")
PERCEPTION_EFFORT = os.environ.get("PERCEPTION_EFFORT", "high")
PERCEPTION_MAX_TOKENS = int(os.environ.get("PERCEPTION_MAX_TOKENS", "8192"))
GROUNDING_MAX_TOKENS = int(os.environ.get("GROUNDING_MAX_TOKENS", "16384"))
VISION_MIN_TOKENS = int(os.environ.get("VISION_MIN_TOKENS", "2048"))
MODEL_IMG_MAX_EDGE = int(os.environ.get("MODEL_IMG_MAX_EDGE", "1280"))
PERCEPTION_TIMEOUT = int(os.environ.get("PERCEPTION_TIMEOUT", "240"))

# ── Rendering Environment (Playwright & Blender 5.0+) ──────────────────────
PYTHON = os.environ.get("VHARNESS_PYTHON", sys.executable)
BLENDER_PATH = os.environ.get("BLENDER_PATH") or shutil.which("blender") or "blender"
VIEW_TAGS = ("005", "015", "025", "035")
VIEW_AZIMUTHS = (45, 135, 225, 315)
RENDER_SAMPLES = int(os.environ.get("RENDER_SAMPLES", "32"))
RENDER_RESOLUTION = int(os.environ.get("RENDER_RESOLUTION", "1024"))
RENDER_ENGINE = os.environ.get("RENDER_ENGINE", "CYCLES")
RENDER_TIMEOUT = int(os.environ.get("RENDER_TIMEOUT", "300"))

# ── Execution & Gate Parameters ────────────────────────────────────────────
MAX_EPOCHS = int(os.environ.get("MAX_EPOCHS", "3"))
CANVAS_TOL_PX = float(os.environ.get("CANVAS_TOL_PX", "8"))

TASK_SPECS = {
    "html": {
        "benchmark_dir": BENCHMARKS_DIR / "image2html",
        "code_name": "code.html",
        "render_name": "render.png",
        "target_name": "target.png",
        "skills": {
            "baseline": SKILLS_DIR / "image2html" / "baseline.md",
            "vharness_visual": SKILLS_DIR / "image2html" / "vharness-visual.md",
            "vharness_blind": SKILLS_DIR / "image2html" / "vharness-blind.md",
            "freestyle": SKILLS_DIR / "image2html" / "freestyle.md",
        },
    },
    "svg": {
        "benchmark_dir": BENCHMARKS_DIR / "image2svg",
        "code_name": "code.svg",
        "render_name": "render.png",
        "target_name": "target.png",
        "skills": {
            "baseline": SKILLS_DIR / "image2svg" / "baseline.md",
            "vharness_visual": SKILLS_DIR / "image2svg" / "vharness-visual.md",
            "vharness_blind": SKILLS_DIR / "image2svg" / "vharness-blind.md",
            "freestyle": SKILLS_DIR / "image2svg" / "freestyle.md",
        },
    },
    "3d": {
        "benchmark_dir": BENCHMARKS_DIR / "image23d",
        "code_name": "code.py",
        "render_name": "render.png",
        "target_name": "target_005.png",
        "skills": {
            "baseline": SKILLS_DIR / "image23d" / "baseline.md",
            "vharness_visual": SKILLS_DIR / "image23d" / "vharness-visual.md",
            "vharness_blind": SKILLS_DIR / "image23d" / "vharness-blind.md",
            "freestyle": SKILLS_DIR / "image23d" / "freestyle.md",
        },
    },
}

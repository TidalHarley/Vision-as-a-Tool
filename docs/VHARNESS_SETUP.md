# Building VHarness: Architecture & Design Guide

This document explains how **VHarness** instantiates the **Vision-as-a-Tool (VaaT)** paradigm on top of a standard coding agent harness (Claude Code CLI).

---

## 1. Core Design Philosophy: Thinking-with-Images vs. Vision-as-a-Tool

In standard [**Thinking-with-Images**](https://openai.com/index/thinking-with-images/) (`--mode baseline`), a multimodal coding agent $\mathcal{P}_{\theta}$ inspects images (`target.png`, `render.png`, or self-cropped patches) directly through its own `Read` tool:

$$\hat{c}_{t+1} \sim \mathcal{P}_{\theta}\big(c_{t+1} \mid x, \hat{z}_{1:t}, \hat{c}_{1:t}, \hat{v}_{1:t}, \tau(V_t)\big)$$

This couples code generation quality to the coding agent's **intrinsic visual perception**, leaving text-only coding agents unable to participate at all.

**Vision-as-a-Tool (VaaT)** (`--mode vharness`) decouples visual perception from code generation by exposing a general-purpose external MLLM $\mathcal{U}_{\phi}$ through five Bash-like atomic MCP tools:

$$\hat{c}_{t+1} \sim \mathcal{P}_{\theta}\big(c_{t+1} \mid x, \hat{z}_{1:t}, \hat{c}_{1:t}, \hat{v}_{1:t}, \tau(V_t), \mathcal{U}_{\phi}(a_t, V_t)\big)$$

Why **five structured atomic actions** rather than a single raw MLLM query (`--mode freestyle`)? As shown in our Freestyle ablation (Table 3 of the paper), free-form MLLM calls improve over `w/o VHarness` (`0.6400 -> 0.6677` SigLIP2 on Image-to-3D), but still fall far short of structured atomic actions (`0.7212` SigLIP2, `0.0035` Chamfer). Narrow, contract-typed tools mirror Unix shell utilities (`grep`, `diff`, `inspect`) and keep iterative visual debugging consistent across long trajectories.

---

## 2. Three-Layer Harness Stack

VHarness is built in three clean, modular layers:

### Layer 1: Agent Skills (`skills/<task>/`)
Each task and agent modality has a dedicated system skill injected via `--append-system-prompt-file`:
- `baseline.md`: Standard *Thinking-with-Images* instructions (`Write` -> `python render.py` -> `Read` -> `Edit`).
- `vharness-visual.md`: Augments multimodal agents (`Read` enabled) with all five on-demand atomic visual tools (`transcribe`, `grep`, `inspect`, `align`, and `diff`) plus external gate verification.
- `vharness-blind.md`: Designed for **text-only coding agents** (`Read` disabled via `--disallowed-tools Read`), exposing the exact same five atomic visual tools (`transcribe`, `grep`, `inspect`, `align`, and `diff`) so the agent offloads visual perception completely to $\mathcal{U}_{\phi}$.
- `freestyle.md`: Replaces the five atomic actions with a single `mcp__raw_mllm__call` tool for ablation studies.

### Layer 2: FastMCP Visual Utility Server (`vharness/mcp_atomic_server.py`)
Launched per workspace via `--mcp-config` and `--strict-mcp-config`, exposing `mcp__atomic__*`:
1. **`transcribe`**: Extracts a coordinate-free layout hierarchy JSON tree (`flow | row | grid`) for 2D tasks, or recovers a hierarchical 3D structural decomposition JSON (major geometric parts, primitive shapes, spatial relations, proportions, and materials) across the 4 canonical turntable views for 3D tasks.
2. **`grep(query, on)`**: Prompts $\mathcal{U}_{\phi}$ at native resolution (`[y_min, x_min, y_max, x_max]` normalized `0..1000`, converted deterministically to pixel `[x, y, w, h]`).
3. **`inspect(format, bbox, on)`**: Crops the target/render region, queries $\mathcal{U}_{\phi}$ for exact text + fixed-vocabulary typography (`serif | sans-grotesque | ...`, weight, slant, `#RRGGBB` ink color) or visual shape details, and appends a deterministic Pillow-quantized dominant color (`[measure] dominant colour ... #RRGGBB`).
4. **`align(text, bbox, on)`**: Returns a strict JSON boolean `{"match": true|false}` verifying whether a region matches a textual or semantic claim.
5. **`diff(...)`**: Compares `target` vs. `render` — returning prominence-ranked macro-to-micro discrepancies (HTML) or pairwise `[target_bbox, render_bbox]` crops saved under `diffs/` (SVG & 3D), plus 2x2 montage regression checks (`BETTER | WORSE | SAME`) for 3D checkpointing.

### Layer 3: Deterministic Rendering, Workspace Sandboxing & Gate (`vharness/gate.py`, `vharness/sandbox_hook.py`)
- **Workspace Confinement (`sandbox_hook.py`)**: Wired as a `PreToolUse` hook in Claude Code `--settings`, blocking any `Bash`, `Read`, `Write`, or `Edit` call that attempts to traverse outside `$WORKSPACE` (e.g., `..` or external ground-truth directories).
- **Deterministic Rendering (`vharness/renderers/`)**:
  - *HTML*: Headless Playwright Chromium screenshots the single `<div class="page">` container while blocking external network fonts/scripts/CSS and auditing DOM text visibility and flow positioning (`DOM_AUDIT_JS`).
  - *SVG*: Pure-vector XML audit (forbidding `<image>`, `<foreignObject>`, base64 data URIs, and hidden text) followed by 1:1 Playwright `<svg>` rasterization.
  - *3D*: Two-stage headless Blender 5.0.1 pipeline (`blender_build_glb.py` -> `.glb` -> `blender_render_views.py`) under the frozen 4-azimuth (`45°, 135°, 225°, 315°`), 3-point Area light Cycles rig, paired with an AST/regex source audit blocking camera-dependent cheats (`bpy.app.handlers`, `scene.camera`, `ShaderNodeCameraData`).

---

## 3. Adapting Non-Anthropic / Text-Only Coding Agents

Claude Code CLI speaks the Anthropic Messages API (`/v1/messages` with SSE tool-use streaming). To evaluate OpenAI-compatible or open-weight coding agents (such as GPT, GLM-5.2, GLM-5.3-Flash, or DeepSeek/Qwen hosted on vLLM/SGLang):

```bash
UPSTREAM_BASE_URL=https://open.bigmodel.cn/api/paas/v4 \
UPSTREAM_API_KEY=$ZHIPU_API_KEY \
UPSTREAM_MODEL=glm-5.2 \
LISTEN_PORT=8082 \
python vharness/adapters/anthropic_to_openai_adapter.py
```

At startup, `anthropic_to_openai_adapter.py` automatically runs a 6-digit printed-image OCR probe to verify whether the upstream endpoint genuinely forwards vision blocks or is text-only, preventing silent image-dropping bugs. Then run `vharness.runner` with `ANTHROPIC_BASE_URL=http://127.0.0.1:8082`.

<h1 align="center">Vision-as-a-Tool: Visual Harness for Multimodal Agentic Coding</h1>

<p align="center">
  <a href="https://arxiv.org/abs/2611.17797"><img src="https://img.shields.io/badge/Paper-arXiv%3A2611.17797-b31b1b.svg?style=for-the-badge&logo=arxiv&logoColor=white" alt="Paper"></a>
  &nbsp;
  <a href="https://vision-as-a-tool.github.io/"><img src="https://img.shields.io/badge/Project_Page-Demo-0969da.svg?style=for-the-badge&logo=googlechrome&logoColor=white" alt="Project Demo Page"></a>
  &nbsp;
  <a href="https://huggingface.co/datasets/TidalYang/Vision-as-a-Tool-Benchmark"><img src="https://img.shields.io/badge/Benchmark-Hugging_Face-ffd21e.svg?style=for-the-badge&logo=huggingface&logoColor=black" alt="Benchmark"></a>
</p>

<h3 align="center">
  What if a coding agent could use <b>vision as a tool</b>—just like <code>Bash</code>?
</h3>


<p align="center">
  <img src="assets/overview.png" width="92%" alt="Overview of Vision-as-a-Tool and VHarness">
</p>

---

## Overview

Current multimodal coding agents largely rely on a [**Thinking-with-Images**](https://openai.com/index/thinking-with-images/) paradigm, tightly coupling code generation to the agent's intrinsic visual perception while leaving text-only coding agents unable to perform visually grounded tasks.

**Vision-as-a-Tool (VaaT)** decouples visual perception from code generation by turning general-purpose multimodal large language models (MLLMs) into callable external utilities. We instantiate VaaT in **VHarness**, exposing five atomic visual actions over the Model Context Protocol (MCP):

| Atomic Action | Input | Output & Role |
|---|---|---|
| `transcribe` | Target image(s) (+ optional region `bbox`) | Holistic layout structure tree (HTML/SVG) or 3D structural decomposition JSON (3D) |
| `grep` | Image + natural-language `query` | Localized visual elements with tight pixel bounding boxes `[x, y, w, h]` |
| `inspect` | Image + optional region `bbox` + `format` | Exact text & typography (`text`) or fine-grained visual details (`image`) + sampled `#RRGGBB` |
| `align` | Image + optional region `bbox` + `text` | Boolean assertion check (`{"match": true \| false}`) |
| `diff` | Reference image + rendered candidate image | Prominence-ranked discrepancies or pairwise `[target_bbox, render_bbox]` region crops |

Across **Image-to-HTML**, **Image-to-SVG**, and **Image-to-3D** (100 test cases each):
- **Multimodal coding agents** (GPT-5.5, GPT-5.6-sol, Claude Opus 4.8, GLM-5.3-Flash, GPT-6-astra) consistently improve on **every perceptual, structural, and 3D geometric metric** when equipped with VHarness.
- **Text-only coding agents** (GLM-5.2) completely offload visual reasoning to VHarness and match or surpass strong multimodal baselines.

---

## Results

 **Experimental Setup**
 - **`Baseline` (`w/o VHarness`)**: Coding agent running directly inside the standard **Claude Code agent harness** (*Thinking-with-Images* via intrinsic vision and standard Python/Bash tools).
 - **`+ VHarness` (`w/ VHarness`)**: The **exact same Claude Code harness** equipped with our five atomic visual MCP tools (`transcribe`, `grep`, `inspect`, `align`, `diff`), powered by `Gemini-3.8-Flash`.
 - More ablations and experiments (including the `Freestyle` MLLM API ablation and `GPT-6-astra` scaling study) can be found in the [paper](https://arxiv.org/abs/2611.17797).

### Quantitative Comparison (100 Cases per Task)

<p align="center">
  <img src="assets/main_results.png" width="92%" alt="Main quantitative results across Image-to-HTML, Image-to-SVG, and Image-to-3D">
</p>

### Qualitative Comparison

<p align="center">
  <img src="assets/qualitative_results.png" width="92%" alt="Qualitative comparisons between VHarness and Baseline across Image-to-HTML, Image-to-SVG, and Image-to-3D">
</p>

---

## Repository Structure

```text
Vision-as-a-Tool/
├── assets/                         # Overview figure & UI assets
├── vharness/                       # Core VHarness framework & MCP servers
│   ├── config.py                   # Environment-driven model & runtime configuration
│   ├── mcp_atomic_server.py        # FastMCP server exposing the 5 atomic visual actions
│   ├── mcp_freestyle_server.py     # Single raw-MLLM MCP server for the Freestyle ablation
│   ├── runner.py                   # Unified CLI runner (baseline / vharness / freestyle, visual & blind)
│   ├── gate.py                     # Deterministic DOM/SVG/3D source audits & visual verification gate
│   ├── sandbox_hook.py             # PreToolUse workspace confinement hook for Claude Code CLI
│   ├── backends/                   # MLLM client, 5 atomic action prompts, Playwright & 3D wrappers
│   ├── renderers/                  # Headless Blender 5.0.1 GLB builder & 4-view Cycles renderer
│   └── adapters/                   # Anthropic Messages <-> OpenAI Chat SSE proxy for non-Claude agents
├── skills/                         # Exact agent skills across all 3 tasks and experimental modes
│   ├── image2html/                 # baseline.md, vharness-visual.md, vharness-blind.md, freestyle.md
│   ├── image2svg/                  # baseline.md, vharness-visual.md, vharness-blind.md, freestyle.md
│   └── image23d/                   # baseline.md, vharness-visual.md, vharness-blind.md, freestyle.md
├── evaluation/                     # Offline evaluation suite (2D Perceptual, 2D Structural, 3D Geometric)
│   ├── evaluate.py                 # Unified CLI evaluator across HTML, SVG, and 3D
│   ├── metrics_2d/                 # Tiled SigLIP2, Tiled DINOv2-L, LPIPS, Local/Global SSIM, MSE, Edge F1
│   └── metrics_3d/                 # Official 3DCodeBench 4-yaw Chamfer Distance & Uni3D cosine scorers
├── docs/VHARNESS_SETUP.md          # Detailed architecture & VHarness construction guide
├── NOTICE.md                       # Dataset provenance & third-party license attributions
├── LICENSE                         # MIT License
└── requirements.txt                # Python dependencies
```

> **Benchmark Dataset (`300 cases = 100 × 3`)**: Hosted on Hugging Face at [**TidalYang/Vision-as-a-Tool-Benchmark**](https://huggingface.co/datasets/TidalYang/Vision-as-a-Tool-Benchmark) (see download command below).

---

## Installation

### 1. Python & Headless Browser
```bash
pip install -r requirements.txt
python -m playwright install chromium
```

### 2. Claude Code CLI
Both `w/o VHarness` and `w/ VHarness` build upon the standard Claude Code CLI agent harness:
```bash
npm install -g @anthropic-ai/claude-code
```

### 3. Blender 5.0.1 (For Image-to-3D)
Install [Blender 5.0.1](https://www.blender.org/download/) and ensure `blender` is on your `PATH` (or export `BLENDER_PATH=/path/to/blender`).

### 4. Download the 300-Case Benchmark from Hugging Face
```bash
pip install huggingface_hub
hf download TidalYang/Vision-as-a-Tool-Benchmark --repo-type dataset --local-dir ./benchmarks
```

---

## Quick Start

### 1. Configure External Visual Utility ($\mathcal{U}_{\phi}$)
Export any OpenAI-compatible `/v1/chat/completions` endpoint (e.g., Gemini, OpenAI, vLLM, or OpenRouter; all knobs live in `vharness/config.py`):

```bash
export PERCEPTION_BASE_URL="https://generativelanguage.googleapis.com/v1beta/openai"
export PERCEPTION_API_KEY="YOUR_GEMINI_API_KEY"
export PERCEPTION_MODEL="gemini-2.5-flash"   # or gemini-3.8-flash
```

### 2. Run Multimodal Coding Agents
```bash
# Image-to-HTML (with pre-extracted visual assets)
python -m vharness.runner --task html --mode vharness --case 001 --model claude-opus-4-8

# Image-to-SVG (pure-vector synthesis)
python -m vharness.runner --task svg --mode vharness --case 001 --model claude-opus-4-8

# Image-to-3D (procedural Blender 5.0 script from 4 canonical views)
python -m vharness.runner --task 3d --mode vharness --case ArmChair_seed0 --model claude-opus-4-8
```
Use `--mode baseline` for standard [*Thinking-with-Images*](https://openai.com/index/thinking-with-images/) (`w/o VHarness`) or `--mode freestyle` for the single free-form MLLM ablation.

### 3. Run Text-Only (Blind) Coding Agents
Start the local Anthropic-to-OpenAI proxy for non-Anthropic / text-only models (e.g., GLM-5.2):
```bash
UPSTREAM_BASE_URL="https://open.bigmodel.cn/api/paas/v4" \
UPSTREAM_API_KEY="$ZHIPU_API_KEY" \
UPSTREAM_MODEL="glm-5.2" \
python vharness/adapters/anthropic_to_openai_adapter.py
```
Then pass `--blind` (disables intrinsic `Read` on images):
```bash
ANTHROPIC_BASE_URL="http://127.0.0.1:8082" ANTHROPIC_API_KEY="dummy" \
python -m vharness.runner --task svg --mode vharness --blind --case 001 --model claude-sonnet-4-6
```

---

## Benchmarks & Evaluation

Our [Vision-as-a-Tool Benchmark](https://huggingface.co/datasets/TidalYang/Vision-as-a-Tool-Benchmark) evaluates **300 high-complexity cases (`100 × 3`)**:
- **Image-to-HTML (`benchmarks/image2html/`)**: 100 complex webpage, magazine, poster, and slide designs (`001..100`) with 476 pre-extracted visual `assets/` and coordinate-free `provided_assets.json`.
- **Image-to-SVG (`benchmarks/image2svg/`)**: 100 intricate graphic designs (`001..100`) requiring standalone pure-vector `<svg>` code.
- **Image-to-3D (`benchmarks/image23d/`)**: 100 [3DCodeBench](https://github.com/gaoypeng/3dcodebench) cases with aligned 4-view reference renders (`target_005..035.png`), `render_policy.json`, and offline `gt_meshes/*.glb`.

Run offline evaluation across all 2D Perceptual (`SigLIP2`, `DINOv2`, `LPIPS`), 2D Structural (`SSIM local`, `SSIM global`, `Pixel MSE`, `Edge P/R/F1`), and 3D Geometric (`Chamfer`, `Uni3D`) metrics:

```bash
# Evaluate Image-to-HTML or Image-to-SVG
python evaluation/evaluate.py \
  --task svg \
  --benchmark-dir benchmarks/image2svg \
  --predictions-dir outputs/svg/claude-opus-4-8/vharness \
  --output scores_svg.json

# Evaluate Image-to-3D (2D multi-view metrics + 3D Chamfer + optional Uni3D-giant)
python evaluation/evaluate.py \
  --task 3d \
  --benchmark-dir benchmarks/image23d \
  --predictions-dir outputs/3d/claude-opus-4-8/vharness \
  --uni3d-repo /path/to/BAAI/Uni3D \
  --uni3d-ckpt /path/to/uni3d-g/model.pt \
  --output scores_3d.json
```

---

## Citation

If you find Vision-as-a-Tool, VHarness, or our benchmarks useful in your research, please cite:

```bibtex
@article{yang2026visionasatool,
  title   = {Vision-as-a-Tool: Visual Harness for Multimodal Agentic Coding},
  author  = {Yang, Haolin and Wu, Wenshan and Jiang, Jin and Cheng, Yu and Xia, Yan and Song, Ting and Huang, Yangyu and Peng, Zhiliang and Wang, Wenhui and Bao, Hangbo and Zhang, Yuzhe and Wei, Wen-Da and Lv, Tengchao and Dong, Li and Cui, Lei and Wei, Furu},
  journal = {arXiv preprint arXiv:2611.17797},
  year    = {2026}
}
```

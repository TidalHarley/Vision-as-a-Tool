# Third-Party Notices and Dataset Licenses

## 1. Source Code License
All original VHarness framework code, MCP servers, agent skills, and evaluation pipelines in this repository are released under the **MIT License** (see `LICENSE`).

## 2. Image-to-3D Benchmark (`benchmarks/image23d/` & `evaluation/metrics_3d/official_3dcodebench/`)
- **Upstream Benchmark**: [3DCodeBench](https://github.com/gaoypeng/3dcodebench) (*Gao et al., 2026*), licensed under the **Apache License 2.0** (full text preserved in `evaluation/metrics_3d/official_3dcodebench/LICENSE`).
- **Procedural Ecosystem**: Built upon [Infinigen](https://github.com/princeton-vl/infinigen) / Infinigen Indoors, licensed under the **BSD 3-Clause License**.
- **Alignment Note**: As documented in Appendix A.2 of our paper (and Issue #2 of the official 3DCodeBench repository), we re-rendered the 100 sampled ground-truth procedural scripts in headless Blender 5.0.1 under a shared 4-view camera and 3-point lighting rig (`45°, 135°, 225°, 315°` azimuths at `30°` elevation) so that reference views strictly match the exported ground-truth `.glb` meshes.

## 3. Image-to-HTML (`benchmarks/image2html/`) & Image-to-SVG (`benchmarks/image2svg/`) Benchmarks
- Curated from publicly available online documents, editorial layouts, presentation slides, and vector/graphic design repositories solely for **non-commercial academic research and multimodal coding evaluation** (fair use for scientific benchmarking).
- Each Image-to-HTML case provides `target.png`, cropped non-textual visual assets under `assets/`, and `provided_assets.json` containing only asset filenames and pixel dimensions (all spatial coordinates stripped).
- Rights holders of any individual visual specimen may open an issue on GitHub for prompt attribution update or takedown.

## 4. Pretrained Evaluation Backbones
Offline evaluation scripts download open weights directly from Hugging Face / PyTorch Hub under their respective upstream licenses:
- `google/siglip2-so400m-patch16-naflex` (Apache-2.0)
- `facebook/dinov2-large` (Apache-2.0)
- `BAAI/Uni3D` (`uni3d-g`, MIT / Apache-2.0)
- `AlexNet` LPIPS weights via `torchmetrics` (BSD-2-Clause)

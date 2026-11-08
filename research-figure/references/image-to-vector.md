# Image-first → editable vector / hybrid reconstruction

This is the **third core production route**. It accepts an image already generated and inspected by the user/host. It compiles a **source-bound layer plan** rather than pretending automatic image tracing reveals correct scientific semantics. Use it when a finished architecture diagram looks good but must have editable arrows, modules and labels while preserving complex artwork as raster crops.

## Contract

1. **Source image** (PNG/JPEG/WebP). Never regenerate it to vectorize it; preserve the original bytes. Only diagrams are eligible, not generated imitations of measured data.
2. **Explicit approval manifest** `approval.json`: `{"status":"approved","source_sha256":"<sha256 of exact source image bytes>"}`. This is an assertion supplied/confirmed by the user; it is not a cryptographic signature or independent scientific validation. Do not fabricate approval. If approval is absent, return `HOST_ACTION_REQUIRED` and request confirmation.
3. **Inspected layer plan** `layers.json`: record visible parts of the selected image as individual vector objects (`rect`, `ellipse`, `polyline`, `text`) or `bitmap` crops. Its `source_sha256` MUST match the image; its canvas pixels match the decoded, EXIF-corrected source. The host vision agent/person writes the plan **after looking at the actual image**, not from a generic prompt.
4. **FigureSpec v1** (canonical, `kind=diagram`) binds scientific labels/edges. A layer plan is geometry, not an authority to invent scientific structure.

Example layer plan for a hypothetical 480×240 synthetic source (replace hash and contents after inspecting your source):

```json
{
  "schema_version": "1.0.0",
  "source_sha256": "REPLACE_WITH_ACTUAL_64_HEX_SHA256",
  "canvas": {"width": 480, "height": 240},
  "background_color": "#FFFFFF",
  "layers": [
    {"id": "feature", "type": "bitmap", "rect": [180, 50, 100, 90]},
    {"id": "encoder-box", "type": "rect", "rect": [280, 35, 100, 80], "fill": "#E5EEFF", "stroke": "#4675A2", "stroke_width": 2, "node_id": "encoder"},
    {"id": "encoder-text", "type": "text", "rect": [294, 60, 80, 28], "text": "Encoder", "font_size": 16},
    {"id": "edge-to-encoder", "type": "polyline", "points": [[140, 80], [280, 80]], "arrow_end": true, "edge_id": "input-encoder"}
  ]
}
```

**Real raster crops and independent vectors:** `bitmap` saves only its specified original pixel region (no full-page background masquerading as a vector). Geometries and text are real SVG objects and native PowerPoint shapes; bitmap crops remain actual pixels. The raster source is snapshotted but not placed as a page-wide image. The `background_color` is a vector canvas fill (`#FFFFFF` by default; use `none` for transparent), so exported PNG/PDF contrast remains legible. Pure vector output is possible by omitting bitmap layers. Crops covering ≥95% of the canvas are rejected as effectively flattened; use an accurately labeled raster-overlay workflow instead. No mathematical formulas are required.

## Usage

```bash
# 1. Plan from an existing image (no API, no generation)
python research-figure/scripts/workflow.py plan \
  --route image-to-vector --spec /project/figure-spec.json \
  --source-image /project/approved.png

# 2. Without an approved source/layers, run creates a source-bound host handoff only
python research-figure/scripts/workflow.py run --route image-to-vector \
  --spec /project/figure-spec.json --source-image /project/approved.png \
  --out /project/jobs/vector-handoff

# 3. Once approval and inspected layers exist, render real outputs in fresh directory
python research-figure/scripts/workflow.py run --route image-to-vector \
  --spec /project/figure-spec.json --source-image /project/approved.png \
  --source-approval /project/approval.json --layer-plan /project/layers.json \
  --outputs svg,pdf,pptx,png --out /project/jobs/vector-rendered
```

Or invoke the underlying deterministic compiler:

```bash
python research-figure/scripts/vectorization_pipeline.py \
  --spec /project/figure-spec.json --source /project/approved.png \
  --approval /project/approval.json --layers /project/layers.json \
  --outputs svg,pdf,pptx,png --out /project/jobs/vector-only
```

## Deliverables and review

The new job contains exact input snapshots, accepted individual PNG crops, `figure.svg`, `figure.pdf`, `figure.pptx`, `figure.png` (depending on `--outputs`) and `vectorization-manifest.json` with hashes. The compiler also reports missing required text labels and edge IDs from FigureSpec, but this is *annotation coverage only*. Final status remains `VECTORIZED_UNREVIEWED`; scientific, visual and native-editability reviews are PENDING until someone inspects the actual exports.

Use `png` as a preview of the assembled SVG; visually compare against the approved source at intended paper column width. Inspect SVG XML objects, open PPTX in a real editor, and compare PDF rendering. PDF vector text behavior depends on fonts. Never describe a raster image inside an SVG wrapper as native-editable vector art. External SVG references, scripts and arbitrary CSS are not accepted; color inputs use a strict hex palette. Each output job uses a fresh directory; no overwrite or hidden API call.

Runtime: Python 3.10+, Pillow; optional `python-pptx` for native PPTX and `CairoSVG` for PDF/PNG previews. See [output format contract](output-formats.md) and [quality gates](quality-gates.md).

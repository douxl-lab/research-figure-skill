# Research figure production routes (v0.10.0)

A **content kind** describes scientific content; a **production route** describes how the figure is made. They are not interchangeable. Canonical `FigureSpec v1 (schema_version=1.0.0)` remains unchanged. In particular, FigureSpec `kind=hybrid` means a source-preserving scientific panel, **not** `hybrid-assembly` production. Do not put `route` inside FigureSpec unless a future schema explicitly adds it.

| Core route | Start | Process | Output / assurance |
|---|---|---|---|
| `image-first` (automatic creative default, dispatched as `design-native` / authorized provider / `image2-api`) | Verified diagram source | Entire figure rendered by real image model → visual/science review → selected edit | Raster candidate, not automatically verified science or native SVG |
| `hybrid-assembly` | Verified diagram and real asset generator | Host codes scaffold → model creates assets in slots → host composites with exact labels/connectors → actual output review | Editable scaffold + raster artwork; `HOST_ACTION_REQUIRED` until real execution |
| `image-to-vector` | **Approved, immutable source image** and canonical diagram FigureSpec | Inspect/author individual editable vector and raster-region layer plan → compile SVG, PDF, PPTX, PNG preview → review | Actual independent shapes/text plus cropped bitmap regions; see [guide](image-to-vector.md) |

Auxiliary/exact routes: `llm-svg` (host LLM authors and renders source); `tikz`; `layout` (reviewed YAML); `plot-matplotlib` (real measurements); source-preserving evidence and editable reconstruction handoffs. A request for scientific *explanation* alone is not a figure request. A request for SVG does not automatically imply expensive image API calls.

## Route selection

- An ordinary creative mechanism figure defaults to real image generation if available. The host may choose `hybrid-assembly` when structural topology, repeated reusable assets, or explicit code-first requirements dominate; it is a **core workflow**, not an error fallback.
- An existing, explicitly approved generated figure needing editable SVG/mixed output uses `image-to-vector`; **do not regenerate the diagram**. If no source image or approval is available, return `BLOCKED` or an honest preparation handoff.
- Empirical image panels/measurements use source-preserving routes; never convert invented images into research evidence.
- Existing CLI `--mode` remains valid; new alias `--route` selects the same enum. `workflow.py plan` is never image generation.

## Acceptance states

`PLANNED_NOT_EXECUTED` → (host action or actual rendering) → `GENERATED_UNREVIEWED` / `VECTORIZED_UNREVIEWED` → scientific and visual review **performed against actual saved files** → acceptance. The third route requires a matching approved-source SHA-256 and source-bound inspected layer plan. Its compiler can prove file bytes, editability structure and annotation coverage; it **cannot** prove the annotations match the source image or the scientific method. A PDF containing vector objects is not guaranteed semantically editable; only a native-object audit can substantiate deeper editability.

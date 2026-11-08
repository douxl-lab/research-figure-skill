# Output contracts: raster, hybrid, and native objects

**File extensions do not prove editability.** Declare both output container and actual object types.

| Deliverable | Actual objects | What the compiler guarantees | What it does NOT guarantee |
|---|---|---|---|
| Raster `.png` / `.jpg` | Pixel image | Stored/exported pixels | Editability of boxes, labels, arrows |
| Hybrid `.svg` | `<rect>`, `<ellipse>`, `<polyline>`, `<text>` + embedded **cropped** PNG `<image>` | Independent vector DOM objects plus exact raster crops | Accurate automatic tracing; perfect typography across viewers |
| Vector-only `.svg` | Native geometry/text; zero `<image>` layers | Scalable editable basic elements | Original texture preserved when omitted |
| Hybrid `.pdf` | SVG-derived vector paths/text + raster crops | Mixed vector/raster PDF output | Semantic editability of every glyph, or fonts on other hosts |
| Mixed `.pptx` | Native editable PowerPoint shapes/text/connectors + raster crop pictures | Independently selectable basic objects | Full faithful pixel parity before opening/rendering in the target editor |
| PNG preview | CairoSVG render of compiled SVG | Viewable raster preview | An editable artifact |

A whole source diagram embedded inside `.svg` with labels overlaid is a **raster overlay**, not our hybrid reconstruction; the compiler explicitly rejects bitmap crops covering ≥95% of the source canvas. Users who require whole-image fidelity rather than object editing should simply retain the raster source.

A reviewed `image-to-vector` source is a visual design reference, not evidence of research truth. Shape matching, arrow direction, label exactness, font/render parity and final PDF column-width quality require actual post-export review. Keep both the approved source image and the reconstruction layer plan for future regeneration.

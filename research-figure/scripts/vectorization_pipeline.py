#!/usr/bin/env python3
"""Image-first -> real editable vector/bitmap reconstruction from an inspected layer plan.

This deliberately does NOT pretend to infer diagram semantics from pixels. A host
agent/person must inspect the approved source and author a source-bound layer plan.
The code compiles independent vector shapes/text and lossless source crops; no
flattened-image-as-SVG masquerading as native editability is permitted.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import os
import json
import math
import re
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]
SVG = "http://www.w3.org/2000/svg"
XLINK = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG)
ET.register_namespace("xlink", XLINK)
COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
ID = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
TYPES = {"bitmap", "rect", "ellipse", "polyline", "text"}
OUTPUTS = {"svg", "pdf", "pptx", "png"}


def digest(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def load_json(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path.name}")
    return value


def number(value: object, *, name: str, lo: float = 0, hi: float = 100000) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or not lo <= value <= hi:
        raise ValueError(f"Invalid {name}: finite number in [{lo}, {hi}] required")
    return float(value)


def color(value: object, *, allow_none: bool = False) -> str:
    if value == "none" and allow_none:
        return "none"
    if not isinstance(value, str) or not COLOR.fullmatch(value):
        raise ValueError("Colors must be #RRGGBB (or permitted none), never CSS URLs")
    return value


def rectangle(value: object, w: int, h: int) -> tuple[float, float, float, float]:
    if not isinstance(value, list) or len(value) != 4:
        raise ValueError("rect must be [x,y,width,height]")
    x, y, rw, rh = [number(n, name="rect") for n in value]
    if rw <= 0 or rh <= 0 or x + rw > w + 1e-6 or y + rh > h + 1e-6:
        raise ValueError("Rectangle must be strictly positive and within source canvas")
    return x, y, rw, rh


def coord_pair(value: object, w: int, h: int) -> tuple[float, float]:
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError("points entries must be [x,y]")
    x, y = number(value[0], name="x"), number(value[1], name="y")
    if x > w or y > h:
        raise ValueError("Polyline point outside canvas")
    return x, y


def validate_plan(plan: dict, approval: dict, source_sha: str, size: tuple[int, int],
                  figure_spec: dict) -> list[dict]:
    w, h = size
    if approval.get("status") != "approved" or approval.get("source_sha256") != source_sha:
        raise ValueError("Explicit approved-source manifest must match exact source SHA-256")
    if plan.get("schema_version") != "1.0.0" or plan.get("source_sha256") != source_sha:
        raise ValueError("Layer plan must be versioned and bound to the approved image SHA-256")
    color(plan.get("background_color", "#FFFFFF"), allow_none=True)
    if plan.get("canvas") != {"width": w, "height": h}:
        raise ValueError("Layer plan dimensions must match actual source pixels")
    if figure_spec.get("schema_version") != "1.0.0" or figure_spec.get("kind") != "diagram":
        raise ValueError("Only verified canonical diagram FigureSpec v1 is eligible")
    if figure_spec.get("datasets"):
        raise ValueError("Measured or observational source data cannot be regenerated or inferred")
    layers = plan.get("layers")
    if not isinstance(layers, list) or not 1 <= len(layers) <= 160:
        raise ValueError("Provide 1..160 individually reconstructed layers")
    seen: set[str] = set()
    vectors = 0
    for layer in layers:
        if not isinstance(layer, dict) or layer.get("type") not in TYPES or not ID.fullmatch(str(layer.get("id", ""))):
            raise ValueError("Every layer requires a safe unique id and supported type")
        if layer["id"] in seen:
            raise ValueError("Duplicate layer id")
        seen.add(layer["id"])
        typ = layer["type"]
        if typ in {"bitmap", "rect", "ellipse", "text"}:
            x, y, ww, hh = rectangle(layer.get("rect"), w, h)
            if typ == "bitmap":
                if (ww * hh) / (w * h) >= .95:
                    raise ValueError("Whole-canvas bitmap is an annotated raster, not a hybrid reconstruction")
                if any(abs(t - round(t)) > 1e-6 for t in (x, y, ww, hh)):
                    raise ValueError("Bitmap crops require integer pixel coordinates")
        if typ == "polyline":
            pts = layer.get("points")
            if not isinstance(pts, list) or not 2 <= len(pts) <= 32:
                raise ValueError("Polyline requires 2..32 points")
            for pt in pts:
                coord_pair(pt, w, h)
            color(layer.get("stroke", "#333333"))
            number(layer.get("stroke_width", 2), name="stroke_width", lo=.1, hi=40)
            if type(layer.get("arrow_end", False)) is not bool:
                raise ValueError("arrow_end must be boolean")
        if typ in {"rect", "ellipse"}:
            color(layer.get("fill", "none"), allow_none=True)
            color(layer.get("stroke", "none"), allow_none=True)
            number(layer.get("stroke_width", 1), name="stroke_width", lo=0, hi=40)
        if typ == "text":
            if not isinstance(layer.get("text"), str) or not 1 <= len(layer["text"]) <= 400:
                raise ValueError("text layer must have 1..400 characters")
            color(layer.get("fill", "#222222"))
            number(layer.get("font_size", 16), name="font_size", lo=5, hi=80)
        if typ != "bitmap":
            vectors += 1
    if vectors == 0:
        raise ValueError("A native/hybrid vector deliverable needs actual independent vector objects")
    return layers


def text_font(value: str) -> str:
    """Use an installed CJK font for Chinese editable text on Windows."""
    if os.name == "nt" and any("\u2e80" <= c <= "\u9fff" or "\uf900" <= c <= "\ufaff" for c in value):
        return "Microsoft YaHei"
    return "Arial"


def build_svg(source: Image.Image, layers: list[dict], background: str) -> tuple[bytes, list[tuple[str, bytes]]]:
    w, h = source.size
    root = ET.Element(f"{{{SVG}}}svg", {"width": str(w), "height": str(h),
        "viewBox": f"0 0 {w} {h}", "version": "1.1"})
    ET.SubElement(root, f"{{{SVG}}}title").text = "Source-anchored scientific figure reconstruction"
    defs = ET.SubElement(root, f"{{{SVG}}}defs")
    strokes = {l.get("stroke", "#333333") for l in layers if l["type"] == "polyline" and l.get("arrow_end")}
    for stroke in sorted(strokes):
        marker = ET.SubElement(defs, f"{{{SVG}}}marker", {"id": "arrow-" + stroke.lstrip("#").lower(),
            "viewBox": "0 0 10 10", "refX": "9", "refY": "5",
            "markerWidth": "6", "markerHeight": "6", "orient": "auto"})
        ET.SubElement(marker, f"{{{SVG}}}path", {"d": "M 0 0 L 10 5 L 0 10 z", "fill": stroke})
    if background != "none":
        ET.SubElement(root, f"{{{SVG}}}rect", {"id": "rfs-background", "x": "0", "y": "0",
            "width": str(w), "height": str(h), "fill": background})
    crops: list[tuple[str, bytes]] = []
    for layer in layers:
        typ = layer["type"]
        group = ET.SubElement(root, f"{{{SVG}}}g", {"id": layer["id"], "data-rfs-kind": typ})
        if typ == "bitmap":
            x, y, ww, hh = map(int, layer["rect"])
            crop = source.crop((x, y, x + ww, y + hh))
            buf = io.BytesIO(); crop.save(buf, format="PNG"); data = buf.getvalue()
            crops.append((layer["id"] + ".png", data))
            ET.SubElement(group, f"{{{SVG}}}image", {"x": str(x), "y": str(y),
                "width": str(ww), "height": str(hh), "preserveAspectRatio": "none",
                f"{{{XLINK}}}href": "data:image/png;base64," + base64.b64encode(data).decode("ascii")})
        elif typ in {"rect", "ellipse"}:
            x, y, ww, hh = layer["rect"]
            attrs = {"fill": layer.get("fill", "none"), "stroke": layer.get("stroke", "none"),
                     "stroke-width": str(layer.get("stroke_width", 1))}
            if typ == "rect":
                attrs.update(x=str(x), y=str(y), width=str(ww), height=str(hh))
                ET.SubElement(group, f"{{{SVG}}}rect", attrs)
            else:
                attrs.update(cx=str(x + ww / 2), cy=str(y + hh / 2), rx=str(ww / 2), ry=str(hh / 2))
                ET.SubElement(group, f"{{{SVG}}}ellipse", attrs)
        elif typ == "polyline":
            attrs = {"fill": "none", "stroke": layer.get("stroke", "#333333"),
                     "stroke-width": str(layer.get("stroke_width", 2)),
                     "stroke-linecap": "round", "stroke-linejoin": "round",
                     "points": " ".join(f"{p[0]},{p[1]}" for p in layer["points"])}
            if layer.get("arrow_end", False):
                attrs["marker-end"] = "url(#arrow-" + layer.get("stroke", "#333333").lstrip("#").lower() + ")"
            ET.SubElement(group, f"{{{SVG}}}polyline", attrs)
        else:
            x, y, ww, hh = layer["rect"]
            size = layer.get("font_size", 16)
            lines = layer["text"].split("\n")
            text = ET.SubElement(group, f"{{{SVG}}}text", {"x": str(x), "y": str(y + size),
                "font-size": str(size), "font-family": text_font(layer["text"]) + ", sans-serif",
                "fill": layer.get("fill", "#222222")})
            for i, value in enumerate(lines):
                ET.SubElement(text, f"{{{SVG}}}tspan", {"x": str(x), "dy": "0" if i == 0 else "1.2em"}).text = value
    return ET.tostring(root, encoding="utf-8", xml_declaration=True), crops


def build_pptx(path: Path, source: Image.Image, layers: list[dict], crops: dict[str, bytes], background: str):
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement
    from pptx.util import Emu, Pt
    prs = Presentation()
    w, h = source.size
    def pos(n): return Emu(round(float(n) * 914400 / 96))
    prs.slide_width, prs.slide_height = pos(w), pos(h)
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    if background != "none":
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = RGBColor.from_string(background.lstrip("#"))
    for layer in layers:
        typ = layer["type"]
        if typ == "bitmap":
            x, y, ww, hh = layer["rect"]
            sh = slide.shapes.add_picture(io.BytesIO(crops[layer["id"] + ".png"]),pos(x),pos(y),width=pos(ww),height=pos(hh))
        elif typ in {"rect", "ellipse"}:
            x, y, ww, hh = layer["rect"]
            sh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE if typ == "rect" else MSO_SHAPE.OVAL, pos(x),pos(y),pos(ww),pos(hh))
            if layer.get("fill", "none") == "none": sh.fill.background()
            else: sh.fill.solid(); sh.fill.fore_color.rgb = RGBColor.from_string(layer["fill"].lstrip("#"))
            if layer.get("stroke", "none") == "none": sh.line.fill.background()
            else:
                sh.line.color.rgb = RGBColor.from_string(layer["stroke"].lstrip("#"))
                sh.line.width = pos(layer.get("stroke_width", 1))
        elif typ == "polyline":
            pts = layer["points"]
            for a, b in zip(pts, pts[1:]):
                sh = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, pos(a[0]),pos(a[1]),pos(b[0]),pos(b[1]))
                sh.line.color.rgb = RGBColor.from_string(layer.get("stroke", "#333333").lstrip("#"))
                sh.line.width = pos(layer.get("stroke_width", 2))
            if layer.get("arrow_end"):
                a, b = pts[-2:]
                deg = math.degrees(math.atan2(b[1]-a[1], b[0]-a[0])) + 90
                s = max(6, float(layer.get("stroke_width",2))*4)
                sh = slide.shapes.add_shape(MSO_SHAPE.ISOSCELES_TRIANGLE, pos(b[0]-s/2),pos(b[1]-s/2),pos(s),pos(s))
                sh.rotation = deg
                sh.fill.solid(); sh.fill.fore_color.rgb = RGBColor.from_string(layer.get("stroke", "#333333").lstrip("#"))
                sh.line.fill.background()
        else:
            x, y, ww, hh = layer["rect"]
            sh = slide.shapes.add_textbox(pos(x),pos(y),pos(ww),pos(hh))
            tf = sh.text_frame; tf.word_wrap = True
            tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
            tf.text = layer["text"]
            font_name = text_font(layer["text"])
            for paragraph in tf.paragraphs:
                for run in paragraph.runs:
                    run.font.name = font_name
                    run.font.size = Pt(layer.get("font_size",16)*0.75)
                    run.font.color.rgb = RGBColor.from_string(layer.get("fill", "#222222").lstrip("#"))
                    if font_name != "Arial":
                        # python-pptx sets a:latin only; DrawingML selects a:ea for CJK.
                        rpr = run._r.get_or_add_rPr()
                        ea = rpr.find(qn("a:ea"))
                        if ea is None:
                            ea = OxmlElement("a:ea")
                            rpr.find(qn("a:latin")).addnext(ea)
                        ea.set("typeface", font_name)
        sh.name = "rfs-" + layer["id"]
    prs.save(path)


def render(*, spec_path: Path, source_path: Path, approval_path: Path, layers_path: Path,
           out: Path, formats: tuple[str, ...] = ("svg", "pdf", "pptx", "png")) -> dict:
    paths = [spec_path, source_path, approval_path, layers_path]
    if not all(p.is_file() for p in paths):
        raise ValueError("FigureSpec, source image, approval manifest and layer plan must all exist")
    if not formats or any(f not in OUTPUTS for f in formats) or len(set(formats)) != len(formats):
        raise ValueError("Choose a nonempty unique subset of svg,pdf,pptx,png")
    out = out.resolve()
    if out == ROOT or ROOT in out.parents or out.exists():
        raise ValueError("Use a fresh output directory outside the installed Skill")
    blob = source_path.read_bytes()
    if len(blob) > 50 * 1024 * 1024:
        raise ValueError("Source image exceeds 50 MiB")
    with Image.open(io.BytesIO(blob)) as original:
        if original.format not in {"PNG", "JPEG", "WEBP"}:
            raise ValueError("Source must be PNG/JPEG/WebP")
        original.load()
        source = ImageOps.exif_transpose(original).convert("RGBA")
    w, h = source.size
    if w * h > 30_000_000 or min(w,h) < 16:
        raise ValueError("Source dimensions outside supported range")
    figure_spec, approval, plan = (load_json(p) for p in (spec_path, approval_path, layers_path))
    layers = validate_plan(plan, approval, digest(blob), (w,h), figure_spec)
    # Check runtime dependencies BEFORE creating a working directory.
    if "pptx" in formats:
        import pptx  # noqa: F401
    if "pdf" in formats or "png" in formats:
        import cairosvg  # noqa: F401
    bg = plan.get("background_color", "#FFFFFF")
    svg, crops_list = build_svg(source, layers, bg)
    crops = dict(crops_list)
    out.mkdir(parents=True)
    (out / "00-figure-spec.json").write_bytes(spec_path.read_bytes())
    (out / ("00-approved-source" + source_path.suffix.lower())).write_bytes(blob)
    (out / "00-source-approval.json").write_bytes(approval_path.read_bytes())
    (out / "00-layer-plan.json").write_bytes(layers_path.read_bytes())
    assets = out / "assets"; assets.mkdir()
    for name, data in crops_list:
        (assets / name).write_bytes(data)
    if "svg" in formats: (out / "figure.svg").write_bytes(svg)
    if "pdf" in formats:
        import cairosvg
        cairosvg.svg2pdf(bytestring=svg, write_to=str(out / "figure.pdf"))
    if "png" in formats:
        import cairosvg
        cairosvg.svg2png(bytestring=svg, write_to=str(out / "figure.png"))
    if "pptx" in formats:
        build_pptx(out / "figure.pptx", source, layers, crops, bg)
    label_texts = {l["text"] for l in layers if l["type"] == "text"}
    required_labels = [n["label"] for n in figure_spec.get("nodes", []) if isinstance(n.get("label"),str)]
    required_labels += figure_spec.get("constraints",{}).get("required_labels",[])
    missing_labels = sorted(set(required_labels) - label_texts)
    defined_edges = {e["id"] for e in figure_spec.get("edges", [])}
    annotated_edges = {l.get("edge_id") for l in layers if l["type"] == "polyline"}
    missing_edges = sorted(defined_edges - annotated_edges)
    generated = {p.name: {"sha256": digest(p.read_bytes()), "bytes":p.stat().st_size} for p in out.iterdir() if p.is_file() and p.name.startswith("figure.")}
    status = "VECTORIZED_UNREVIEWED"  # Never auto-approve science or visual appearance.
    manifest = {"format": "rfs-vectorization/1.0", "status": status, "route": "image-to-vector",
        "source_sha256": digest(blob), "spec_sha256": digest(spec_path.read_bytes()),
        "layer_plan_sha256": digest(layers_path.read_bytes()), "source_approval": "USER_DECLARED_SHA_BOUND",
        "canvas": {"width":w,"height":h}, "background_color": bg, "editability": {"svg": "NATIVE_VECTOR_AND_EMBEDDED_CROPS" if crops else "NATIVE_VECTOR",
        "pptx": "EDITABLE_SHAPES_TEXT_AND_CROPS" if crops else "EDITABLE_SHAPES_TEXT", "pdf": "VECTOR_CONTENT_WITH_CROPS" if crops else "VECTOR_CONTENT"},
        "bitmap_regions": len(crops), "independent_vector_layers": len(layers)-len(crops),
        "coverage": {"missing_node_labels":missing_labels, "missing_edge_ids":missing_edges,
                     "note":"Only annotated ID/label coverage checked; topology and appearance need human/vision review"},
        "artifacts": generated, "scientific_review":"PENDING", "visual_review":"PENDING",
        "native_editability_review":"PENDING"}
    (out / "vectorization-manifest.json").write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    for flag in ("spec", "source", "approval", "layers", "out"):
        ap.add_argument("--"+flag, required=True, type=Path)
    ap.add_argument("--outputs", default="svg,pdf,pptx,png", help="Comma-separated svg,pdf,pptx,png")
    args=ap.parse_args()
    try:
        info=render(spec_path=args.spec,source_path=args.source,approval_path=args.approval,
                    layers_path=args.layers,out=args.out,formats=tuple(x.strip() for x in args.outputs.split(",")))
        print(json.dumps(info,ensure_ascii=False,indent=2))
        return 0
    except (ValueError, OSError, ImportError) as exc:
        print(json.dumps({"status":"BLOCKED_OR_FAILED","error_type":type(exc).__name__,"message":str(exc)},ensure_ascii=False))
        return 2

if __name__ == "__main__":
    raise SystemExit(main())

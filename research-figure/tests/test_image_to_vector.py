"""Deterministic raster-to-editable-vector acceptance tests (synthetic diagrams only)."""
from __future__ import annotations

import hashlib
import io
import json
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import vectorization_pipeline as pipeline
import workflow


def caps():
    return {"design":{"root":str(ROOT/'kernels/design'),"files":{"skill/native_host.py":True,"skill/exchange.py":True}},
            "layout":{"root":str(ROOT/'kernels/layout'),"files":{"scripts/render.py":True,"scripts/validate.py":True}}}


class VectorizationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.source = self.base / "input.png"
        img = Image.new("RGBA", (480, 240), "white")
        for y in range(50, 140):
            for x in range(180, 280):
                img.putpixel((x,y),(x%250, y%250, 180, 255))
        img.save(self.source)
        self.sha = hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.approval = self.base / "approval.json"
        self.approval.write_text(json.dumps({"status":"approved","source_sha256":self.sha}))
        self.spec = ROOT / "assets/figure-spec-v1-example.json"
        self.layer_plan = self.base / "layers.json"
        self.plan = {"schema_version":"1.0.0", "source_sha256":self.sha,
            "canvas":{"width":480,"height":240}, "layers":[
                {"type":"rect", "id":"inputBox","rect":[15,40,120,85],"fill":"#EAF4F8","stroke":"#2B6C86","stroke_width":2, "node_id":"input"},
                {"type":"text", "id":"inputLabel","rect":[25,55,100,30],"text":"Input features","font_size":16},
                {"type":"bitmap", "id":"featureMap", "rect":[180,50,100,90]},
                {"type":"rect", "id":"encoderBox","rect":[298,40,90,85],"fill":"#DDDDEE","stroke":"#664499", "node_id":"encoder"},
                {"type":"text","id":"encoderLabel","rect":[309,63,75,25],"text":"Encoder","font_size":15},
                {"type":"text","id":"outputLabel","rect":[390,150,80,25],"text":"Embedding","font_size":13,"node_id":"embedding"},
                {"type":"polyline","id":"edgeOne","edge_id":"input-encoder","points":[[134,80],[180,80]],"stroke":"#334455","arrow_end":True},
                {"type":"polyline","id":"edgeTwo","edge_id":"encoder-embedding","points":[[389,120],[430,155]],"stroke":"#334455","arrow_end":True}
            ]}
        self.layer_plan.write_text(json.dumps(self.plan))

    def render(self, **override):
        return pipeline.render(spec_path=override.get('spec_path',self.spec),
            source_path=override.get('source_path',self.source),
            approval_path=override.get('approval_path',self.approval),
            layers_path=override.get('layers_path',self.layer_plan),
            out=override.get('out',self.base/'result'),
            formats=override.get('formats',('svg','pdf','pptx','png')))

    def test_compilation_creates_real_independent_vector_and_raster_objects(self):
        result=self.render()
        self.assertEqual(result['status'],'VECTORIZED_UNREVIEWED')
        self.assertEqual(result['bitmap_regions'],1)
        self.assertEqual(result['independent_vector_layers'],7)
        self.assertEqual(result['coverage']['missing_node_labels'],[])
        self.assertEqual(result['coverage']['missing_edge_ids'],[])
        for ext in ('svg','pdf','pptx','png'):
            self.assertGreater((self.base/'result'/('figure.'+ext)).stat().st_size,150)
        svg=ET.parse(self.base/'result/figure.svg').getroot()
        ns='{http://www.w3.org/2000/svg}'
        self.assertEqual(len(list(svg.iter(ns+'image'))),1)
        self.assertEqual(len([e for e in svg.iter(ns+'rect') if e.get('id')=='rfs-background']),1)
        self.assertEqual(len(list(svg.iter(ns+'text'))),3)
        self.assertEqual(len(list(svg.iter(ns+'polyline'))),2)
        href=next(svg.iter(ns+'image')).get('{http://www.w3.org/1999/xlink}href')
        self.assertTrue(href.startswith('data:image/png;base64,'))
        from pptx import Presentation
        prs=Presentation(self.base/'result/figure.pptx')
        self.assertGreater(len(prs.slides[0].shapes),7)
        self.assertEqual(sum(1 for sh in prs.slides[0].shapes if sh.shape_type==13),1)
        self.assertIn('Encoder',[sh.text for sh in prs.slides[0].shapes if sh.has_text_frame])
        import fitz
        pdf=fitz.open(self.base/'result/figure.pdf')
        self.assertEqual(pdf.page_count,1)
        self.assertTrue(pdf[0].get_images())
        self.assertGreaterEqual(len(pdf[0].get_drawings()),2)
        with Image.open(self.base/'result/figure.png') as preview:
            self.assertEqual(preview.size,(480,240))
        self.assertEqual(self.source.read_bytes(),(self.base/'result/00-approved-source.png').read_bytes())

    def test_workflow_route_is_first_class_and_requires_source(self):
        fig=json.loads(self.spec.read_text())
        self.assertEqual(workflow.make_plan(fig,caps(),mode='image-to-vector')['status'],'BLOCKED')
        p=workflow.make_plan(fig,caps(),mode='image-to-vector',source_image=self.source)
        self.assertEqual(p['status'],'HOST_ACTION_REQUIRED')
        self.assertEqual(p['mode'],'image-to-vector')
        self.assertEqual(workflow.make_plan(fig,caps(),source_image=self.source)['mode'],'image-to-vector')
        r=workflow.execute(p,self.spec,self.base/'job',source_approval=self.approval,layer_plan=self.layer_plan)
        self.assertEqual(r['status'],'VECTORIZED_UNREVIEWED')
        self.assertTrue((self.base/'job/vectorized/figure.pptx').is_file())

    def test_handoff_without_layers_does_not_claim_vectorization(self):
        fig=json.loads(self.spec.read_text())
        p=workflow.make_plan(fig,caps(),mode='image-to-vector',source_image=self.source)
        r=workflow.execute(p,self.spec,self.base/'job')
        self.assertEqual(r['status'],'HOST_ACTION_REQUIRED')
        self.assertFalse((self.base/'job/figure.svg').exists())

    def test_wrong_approval_hash_blocks_before_writing(self):
        self.approval.write_text(json.dumps({'status':'approved','source_sha256':'0'*64}))
        with self.assertRaisesRegex(ValueError,'source SHA'):self.render()
        self.assertFalse((self.base/'result').exists())

    def test_nonapproved_source_blocks(self):
        self.approval.write_text(json.dumps({'status':'pending','source_sha256':self.sha}))
        with self.assertRaises(ValueError):self.render()

    def test_plan_must_match_source_bytes(self):
        self.plan['source_sha256']='1'*64
        self.layer_plan.write_text(json.dumps(self.plan))
        with self.assertRaises(ValueError):self.render()

    def test_no_full_canvas_bitmap_fake_hybrid(self):
        self.plan['layers'][2]['rect']=[0,0,480,240]
        self.layer_plan.write_text(json.dumps(self.plan))
        with self.assertRaisesRegex(ValueError,'Whole-canvas'):self.render()

    def test_no_untrusted_css_or_script_in_svg(self):
        self.plan['layers'][0]['fill']='url(https://example.invalid/a.svg)'
        self.layer_plan.write_text(json.dumps(self.plan))
        with self.assertRaisesRegex(ValueError,'Colors'):self.render()

    def test_text_is_xml_escaped_and_editable(self):
        self.plan['layers'][1]['text']='Encoder & <token> 演示'
        self.layer_plan.write_text(json.dumps(self.plan,ensure_ascii=False))
        self.render(formats=('svg',))
        xml=(self.base/'result/figure.svg').read_text()
        self.assertIn('Encoder &amp; &lt;token&gt; 演示',xml)
        self.assertNotIn('<token>',xml)

    def test_windows_pptx_writes_latin_and_east_asian_fonts_for_editable_text(self):
        text = "Encoder 编码器"
        path = self.base / "mixed.pptx"
        layers = [{"type": "text", "id": "encoder", "rect": [10, 10, 170, 30], "text": text}]
        with Image.new("RGB", (200, 120), "white") as source:
            # Patch only the renderer's OS reference, not pathlib or python-pptx.
            with patch.object(pipeline, "os", SimpleNamespace(name="nt")):
                pipeline.build_pptx(path, source, layers, {}, "#FFFFFF")
        with ZipFile(path) as pptx:
            slide = ET.fromstring(pptx.read("ppt/slides/slide1.xml"))
        ns = {
            "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
            "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
        }
        run = slide.find("p:cSld/p:spTree/p:sp/p:txBody/a:p/a:r", ns)
        self.assertIsNotNone(run)
        self.assertEqual(run.findtext("a:t", namespaces=ns), text)
        for font_tag in ("latin", "ea"):
            self.assertEqual([font.get("typeface") for font in run.findall(f"a:rPr/a:{font_tag}", ns)],
                             ["Microsoft YaHei"])

    def test_blank_vector_plan_rejected(self):
        self.plan['layers']=[self.plan['layers'][2]]
        self.layer_plan.write_text(json.dumps(self.plan))
        with self.assertRaisesRegex(ValueError,'vector objects'):self.render()

    def test_measured_figure_cannot_be_vectorized_from_generated_pixels(self):
        with self.assertRaises(ValueError):workflow.make_plan({'schema_version':'1.0.0','kind':'plot'},caps(),mode='image-to-vector',source_image=self.source)

    def test_missing_label_is_exposed_not_claimed_as_review_pass(self):
        self.plan['layers'][1]['text']='Wrong label'
        self.layer_plan.write_text(json.dumps(self.plan))
        res=self.render(formats=('svg',))
        self.assertIn('Input features',res['coverage']['missing_node_labels'])
        self.assertEqual(res['scientific_review'],'PENDING')

    def test_existing_output_is_not_overwritten(self):
        (self.base/'result').mkdir()
        with self.assertRaisesRegex(ValueError,'fresh'):self.render()

if __name__=='__main__':unittest.main()

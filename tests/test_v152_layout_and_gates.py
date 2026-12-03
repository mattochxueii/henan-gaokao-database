"""Regression cases for whole-question pagination, split callbacks and math coverage."""
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import bootstrap
from PIL import Image
from pypdf import PdfReader
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

from core.editorial_rules import item_text
from core.practice_measurements import findings
from core.release_checks import VERSION, math_checks
from gaokao import read_json
from storage import atomic_json
from mathgen.cjk_layout import ExamParagraph
from mathgen.student_pdf import formula_image, formula_raster, normalise_tex, render


class LayoutTests(TestCase):
    def test_only_the_trailing_blank_extends_on_a_shared_page(self):
        q = {"kind":"constructed_response", "points":5, "options":{}, "parts":[], "stem":"写出推导。"}
        paper = {"layout":"math_compact", "layout_mode":"practice", "subject":"math",
                 "title":"页末验收", "total_points":10, "minutes":10,
                 "questions":[dict(q,order=1), dict(q,order=2)]}
        with TemporaryDirectory() as temp:
            pdf = Path(temp)/"paper.pdf"
            render(paper,pdf)
            receipt = pdf.with_suffix(".layout.json")
            layout = read_json(receipt)
            first, last = layout["answer_areas"]
            self.assertEqual((first["page"],last["page"]), (1,1))
            self.assertEqual(first["height_cm"], 4)
            self.assertAlmostEqual(last["y"], 1.8*cm)
            self.assertEqual(list(findings("math",paper,pdf)), [])
            # Moving just the receipt's top edge must fail the PDF corner check.
            last["height_cm"] -= 1
            atomic_json(receipt, layout)
            self.assertIn("practice_vectors", {rule for _,rule,_ in findings("math",paper,pdf)})

    def test_all_split_positions_draw_each_formula_in_source_order(self):
        font = "STSong-Light"
        pdfmetrics.registerFont(UnicodeCIDFont(font))
        style = ParagraphStyle("split", fontName=font, fontSize=10, leading=20,
                               wordWrap="CJK", allowWidows=True, allowOrphans=True)
        formulas = [f"x_{{{i}}}" for i in range(28)]
        formulas.insert(19, r"P_2\left(\frac{1+\sqrt{7}}{2},0,\frac{1+\sqrt{7}}{2}\right)")
        with TemporaryDirectory() as temp:
            chunks, pixels = [], []
            for i, formula in enumerate(formulas):
                path = Path(temp)/f"{i}.png"
                formula_image(formula, path)
                with Image.open(path) as im:
                    pixels.append(im.tobytes())
                    width, height = im.width/5, im.height/5
                tail = "．两点互异，" if i == 19 else ("<br/>" if i % 5 == 0 else " 代入得")
                chunks.append(f'由条件可得<img src="{path.as_posix()}" width="{width}" height="{height}"/>{tail}')
            markup = "".join(chunks)
            width = 160
            probe = ExamParagraph(markup, style)
            _, total = probe.wrap(width, 4000)

            for count in range(1, len(probe.blPara.lines)):
                with self.subTest(first_page_lines=count):
                    para = ExamParagraph(markup, style)
                    para.wrap(width, total)
                    head, tail = para.split(width, count * style.leading)
                    buffer = BytesIO()
                    canvas = Canvas(buffer)
                    for section in (head, tail):
                        _, h = section.wrapOn(canvas, width, total)
                        for line in section.blPara.lines:
                            self.assertFalse(line.words[0].text.startswith("．"))
                        section.drawOn(canvas, 12, 820-h)
                        canvas.showPage()
                    canvas.save()
                    drawn = []
                    for page in PdfReader(buffer).pages:
                        images = {im.name.rsplit(".", 1)[0]: im.image.tobytes() for im in page.images}
                        drawn.extend(images[args[0][1:]] for args, op in page.get_contents().operations if op == b"Do")
                    self.assertEqual(len(drawn), len(pixels))
                    self.assertTrue(all(a == b for a, b in zip(pixels, drawn, strict=True)))

    def test_oversized_question_splits_by_part_with_final_answer_area(self):
        question = {"order":19, "kind":"constructed_response", "points":17, "options":{},
                    "stem":"证明下列结论。", "parts":[
                        {"label":f"（{i}）", "text":"\n".join(["根据题设推导关系式。"] * 18)}
                        for i in range(1,4)]}
        paper = {"layout":"math_compact", "layout_mode":"practice", "subject":"math",
                 "title":"分页验收", "total_points":17, "minutes":20, "questions":[question]}
        with TemporaryDirectory() as temp:
            pdf = Path(temp)/"paper.pdf"
            render(paper, pdf)
            pages = PdfReader(pdf).pages
            self.assertGreater(len(pages), 1)
            self.assertIn("（1）", pages[0].extract_text())
            self.assertIn("（3）", pages[-1].extract_text())
            area, = read_json(pdf.with_suffix(".layout.json"))["answer_areas"]
            self.assertEqual(area["page"], len(pages))
            self.assertLessEqual(area["y"], 1.8*cm + .3)
            self.assertEqual(list(findings("math",paper,pdf)), [])

    def test_top_level_triangle_cap_height_and_preserved_subscript(self):
        small = r"S_{\triangle ABC}"
        self.assertEqual(normalise_tex(small, typeset=True), small)
        glyph = normalise_tex(r"\triangle", typeset=True)
        self.assertAlmostEqual(formula_raster(glyph).height, formula_raster("A").height, delta=3)

    def test_single_descenders_follow_printed_text_baseline(self):
        letters = "ygpqj"
        q = {"order":1, "kind":"fill_in", "points":5, "options":{}, "parts":[],
             "stem":"变量" + "、".join(r"\(" + ch + r"\)" for ch in letters) + "均有定义。"}
        paper = {"layout":"math_compact", "layout_mode":"exam", "subject":"math", "title":"基线验收",
                 "total_points":5, "minutes":5, "questions":[q]}
        with TemporaryDirectory() as temp:
            pdf = Path(temp)/"paper.pdf"
            render(paper, pdf)
            page, = PdfReader(pdf).pages
            baselines, bottoms = [], []
            def text_position(text, ctm, tm, font, size):
                if "变量" in text:
                    baselines.append(ctm[5] + tm[5])
            def image_position(op, args, ctm, tm):
                if op == b"Do":
                    bottoms.append(ctm[5])
            page.extract_text(visitor_text=text_position, visitor_operand_before=image_position)
            baseline, = baselines
            for ch, bottom in zip(letters, bottoms, strict=True):
                self.assertAlmostEqual(baseline-bottom, formula_raster(ch).depth/5, places=1)


class MathGatesTests(TestCase):
    graph = {"stem":r"将函数 \(y=\sin(2x+\pi/6)\) 的图象向左平移，求其对称中心。"}
    vector = {"stem":r"已知平面向量 \(\vec a,\vec b\) 满足 \(|\vec a|=2\)，求其数量积。"}

    def issues(self, rows, current=True):
        return [(n, rule) for n, rule, _ in math_checks(
            {"release_rules": VERSION} if current else {}, rows, [item_text(q) for q in rows]
        ) if rule in ("math_trig_coverage", "math_abstract_vector_overlap")]

    def test_trig_coverage_uses_actual_stems_and_parts(self):
        self.assertEqual(self.issues([self.graph]), [(1,"math_trig_coverage")])
        self.assertEqual(self.issues([self.graph], current=False), [])
        for stem in (r"在 \(\triangle ABC\) 中，内角的对边满足 \(a+b=2c\)，求角 C。",
                     r"已知 \(\sin\alpha=1/3\)，求 \(\cos 2\alpha\)。",
                     r"已知两锐角的余弦，求 \(\sin(\alpha+\beta)\)。", "用辅助角公式求最大值。"):
            with self.subTest(stem=stem):
                self.assertEqual(self.issues([self.graph, {"stem":"根据题设作答。","parts":[{"text":stem}]}]), [])

    def test_only_context_free_vector_metric_questions_collide(self):
        first = {"stem":"用正弦定理解三角形。"}
        second = {"stem":r"设向量 \(\boldsymbol a,\boldsymbol b\) 互相垂直，求 \(|\boldsymbol a+\boldsymbol b|\)。"}
        self.assertEqual(self.issues([first,self.vector,second]), [(3,"math_abstract_vector_overlap")])
        self.assertEqual(self.issues([first,self.vector,second], current=False), [])
        for other in ({**second,"figure":{"type":"coordinate"}}, {"stem":"在平行四边形中求两向量的数量积。"},
                      {"stem":"在平面直角坐标系中，求两向量的模长。"},
                      {"stem":r"点 P 在圆 \(O\) 上运动，求两向量的数量积。"}, {"stem":"判断平面向量是否共线。"}):
            with self.subTest(other=other):
                self.assertEqual(self.issues([first,self.vector,other]), [])

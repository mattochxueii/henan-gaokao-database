"""Printable practice papers and independent PDF geometry checks for all six subjects."""
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import bootstrap
from pypdf import PdfReader
from reportlab.lib.units import cm
from gaokao import read_json
from storage import atomic_json
from core import language_render, practice_measurements as measure
from core.release_checks import CARD, layout_evidence
from core.editorial_rules import practice_header
from mathgen import student_pdf

SUBJECTS = ("math","physics","chemistry","biology","chinese","english")
FIXTURES = ROOT/"tests/fixtures"


def render_sample(subject, target, *, contingency_table=False):
    """Read the frozen input, render a new paper, and exercise the regressions in memory."""
    source = FIXTURES/"redteam-legacy"/subject
    paper = (read_json(source/"student-text.json") if subject=="math" else read_json(source/"blind-packet.json")["paper"])
    paper["layout_mode"] = "practice"
    qs = paper["questions"]
    target.mkdir()
    pdf = target/"paper.pdf"
    if subject in ("english","chinese"):
        if subject=="english":
            qs[-2]["stem"] = "Write an announcement for your classmates."
            qs[-1]["stem"] = '续写两段。\nParagraph 1: “Can we help?” she asked.\nPara. 2:\n"It worked!" he cried.'
        language_render.render(paper,pdf.with_suffix(""))
    else:
        if subject=="math":
            qs[11]["stem"] = "所得的值为___。"
            qs[12]["stem"] = "写出最后的结果。"
            if contingency_table:
                qs[16].update(stem="两组农田的灌溉方式和产量见列联表。",
                              table={"headers":["灌溉方式","高产","非高产"],
                                     "rows":[["智能滴灌","80","20"],["传统漫灌","60","40"]]},
                              parts=[{"label":"（1）","text":"估计智能滴灌组的高产概率。"},
                                     {"label":"（2）","text":"计算独立性检验统计量。"},
                                     {"label":"（3）","text":"从非高产组随机抽取两块田，求两块灌溉方式不同的概率。"}])
        else:
            shutil.copytree(source/"figures",target/"figures")
            for q in qs:
                if fig := q.get("figure"):
                    q["figure"] = str(target/fig["path"])
            if subject in ("biology","chemistry"):
                qs[-1].pop("response_area",None)
                qs[-1]["parts"] = [{"label":"（1）","text":"说明理由___。"},
                                    {"label":"（2）","text":"请写出实验思路与预期结果___。"},
                                    {"label":"（3）","text":"写出有机合成路线___。" if subject=="chemistry" else "绘制遗传图解___。"}]
        student_pdf.render(paper,pdf)
    return paper,pdf


class PracticeTests(TestCase):
    def test_generate_defaults_to_printable_practice_and_accepts_exam(self):
        from gaokao_platform import main
        from contextlib import redirect_stdout
        from io import StringIO
        source = FIXTURES/"phase13/physics/candidates.json"
        with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            for mode,args in (("practice",[]),("exam",["--layout-mode","exam"])):
                out = Path(tmp)/mode
                self.assertEqual(main(["generate","physics","2026",str(source),str(out),*args]),0)
                self.assertEqual(read_json(out/"paper.layout.json")["mode"],mode)
                first = PdfReader(out/"paper.pdf").pages[0].extract_text()
                self.assertIn("题卡合一版" if mode=="practice" else "在试题卷上作答无效",first)

    def test_six_complete_pdfs_and_physical_spaces(self):
        with TemporaryDirectory() as tmp:
            for case in (*SUBJECTS, "math-table"):
                subject = "math" if case == "math-table" else case
                with self.subTest(sample=case):
                    paper,pdf = render_sample(subject,Path(tmp)/case,contingency_table=case=="math-table")
                    pages = PdfReader(pdf).pages
                    text = "".join("".join((p.extract_text() or "").split()) for p in pages)
                    self.assertIn(practice_header(len(paper["questions"])),text)
                    self.assertIsNone(CARD.search(text))
                    self.assertEqual(list(measure.findings(subject,paper,pdf)),[])
                    md = pdf.with_suffix(".md").read_text(encoding="utf-8")
                    self.assertIn("()" if subject=="english" else "（）",text)
                    areas = read_json(pdf.with_suffix(".layout.json"))["answer_areas"]
                    if subject in ("math", "physics"):
                        page_text = ["".join(page.extract_text().split()) for page in pages]
                        start = 15 if subject == "math" else 13
                        for q in paper["questions"][start-1:]:
                            n = q["order"]
                            prefix = f"{n}.（{q['points']}分）"
                            area, = [a for a in areas if a["number"] == n]
                            self.assertEqual(area["kind"], "blank")
                            sheet = page_text[area["page"]-1]
                            self.assertIn(prefix, sheet, (subject,n))
                            body = re.split(r"\d+\.（\d+分）", sheet.split(prefix)[1], maxsplit=1)[0]
                            for part in q["parts"]:
                                self.assertIn(part["label"], body, (subject,n))
                            if q.get("table"):
                                for cell in q["table"]["headers"]:
                                    self.assertIn(cell, body)
                        self.assertEqual(area["page"], len(pages))
                        self.assertAlmostEqual(area["y"], 1.8*cm, places=2)
                    if subject=="chinese":
                        self.assertEqual(layout_evidence(pdf),{"essay_grid_cells":1000,
                                         "essay_columns_and_rows":{20:50},"essay_800_mark":True})
                        self.assertIn("_"*24,text)
                    elif subject=="english":
                        self.assertEqual([a["lines"] for a in areas if a["number"]==67],[12,12])
                        self.assertIn("41. (  )",md)
                        self.assertIn("36. ________",md)
                        self.assertIn("56. ____________________",md)
                    else:
                        size = 5 if subject=="math" else 3.5
                        lengths = [b-a for page in pages for a,b,y in measure.horizontal_segments(page)]
                        self.assertTrue(any(size*cm-.2<=w<=size*cm+7 for w in lengths))
                        if subject=="math":
                            self.assertIn("答：____________________。",md)
                        if subject in ("biology","chemistry"):
                            self.assertEqual([(x["kind"],x["lines"]) for x in areas if
                                              x["number"]==len(paper["questions"])],[("lined",3),("lined",5),("blank",0)])

    def test_choice_width_and_independent_pdf_checks(self):
        from core.editorial_rules import choice_prompt
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        self.assertEqual(choice_prompt("选择正确的一项（　　）。"),"选择正确的一项（　　）。")
        self.assertEqual(choice_prompt("Which one? ( )",True),"Which one? (    )")
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)/"paper"
            folder.mkdir()
            paper = {"subject":"chinese", "layout_mode":"practice", "title":"读审验收",
                     "minutes":10, "points":3, "materials":{},
                     "sections":[{"id":"reading","title":"阅读"}],
                     "questions":[{"number":1, "id":"orig:chinese:q1", "kind":"single_choice",
                                   "section":"reading", "points":3, "stem":"选择正确的选项。",
                                   "options":dict(zip("ABC","甲乙丙"))}]}
            language_render.render(paper,folder/"paper")
            text = PdfReader(folder/"paper.pdf").pages[0].extract_text()
            choice_space = r"（[ \xa0]{4}）"
            self.assertRegex(text, choice_space)
            pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
            with mock.patch("mathgen.export.chinese_font", return_value="STSong-Light"):
                language_render.render(paper, folder/"cid")
            cid_text = PdfReader(folder/"cid.pdf").pages[0].extract_text()
            self.assertIn("（" + "\xa0" * 4 + "）", cid_text)
            self.assertRegex(cid_text, choice_space)
            q = {**paper["questions"][0],"number":4,"kind":"response","options":{},"stem":"结合材料分析。"}
            paper["questions"]=[q]
            language_render.render(paper,folder/"long")
            path = folder/"long.layout.json"
            meta = read_json(path)
            meta["answer_areas"][0]["y"] += 12
            atomic_json(path,meta)
            rules = {rule for _,rule,_ in measure.findings("chinese",paper,folder/"long.pdf")}
            self.assertIn("practice_vectors",rules)

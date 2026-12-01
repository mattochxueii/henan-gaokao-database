from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import bootstrap

from PIL import Image, ImageDraw
from pypdf import PdfReader
from reportlab.lib.styles import ParagraphStyle

from analysis_db import fingerprint
from core import exam_qa, language_workflow, marking_standards, release_checks
from core.chinese_corpus import catalog, plain
from core.language_render import marked_text, render
from gaokao import digest
from mathgen.cjk_layout import ExamParagraph
from mathgen.export import chinese_font
from storage import atomic_json


def release_paper(subject):
    rows = [
        {"number": n, "stem": "按要求作答。", "kind": "constructed_response", "points": 5}
        for n in range(1, release_checks.SUBJECT_COUNTS[subject] + 1)
    ]
    paper = {"title": "验收", "subject": subject, "questions": rows, "release_rules": release_checks.VERSION}
    if subject == "chinese":
        paper["materials"] = {
            "classic": {"title": "文言材料", "text": "择善而从之。"},
            "poetry": {"title": "金陵阻風即目", "text": "吳楚青蒼一水遙。"},
        }
        for n in (10, 11, 12):
            rows[n - 1]["material"] = "classic"
        rows[14]["material"] = "poetry"
    return paper


def inspect(paper, *, solutions=None, reviews=None, answers=None, figure_folder=None):
    return exam_qa.inspect(
        ROOT, paper["subject"], paper, answers or ["略"] * len(paper["questions"]), figure_folder=figure_folder,
        release_artifacts={"reviews": reviews or {}, "solutions": solutions or {}},
    )


def codes(result, key="issues"):
    return {(row["number"], row["rule"]) for row in result[key]}


class V103HardeningTests(TestCase):
    def test_corpus_has_no_bad_glyphs_or_known_transcription_errors(self):
        rows = catalog(ROOT, "classical-unfamiliar-pool.json")
        self.assertEqual(len(rows), 59)
        bad = re.compile(r"[\ue000-\uf8ff\ufffd\u3000]|一火遙|鯀障供水|雨山死|面祖|不嗚|琴聾漫")
        for row in rows:
            with self.subTest(record=row["id"]):
                self.assertIsNone(bad.search(row["text"]))
                if "characters" in row:
                    self.assertEqual(row["characters"], len(plain(row["text"])))
        passages = {r["id"]: r["text"] for r in rows}
        for number, excerpt in ((4, "居大國之間"), (5, "稷勤百穀而山死"), (8, "髡帣韝鞠跽"),
                                (52, "雨潤琴絲慢"), (59, "吳楚青蒼一水遙")):
            self.assertIn(excerpt, passages[f"classical-{number:02d}"])

    def test_both_language_reviews_reject_fractional_rubrics(self):
        for subject in ("chinese", "english"):
            with self.subTest(subject=subject), TemporaryDirectory() as tmp:
                folder = Path(tmp)
                paper = {"subject": subject, "title": "评分测试", "points": 3,
                         "sections": [{"id": "part", "title": "测试"}],
                         "questions": [{"number": 1, "points": 3, "kind": "short_answer", "section": "part"}]}
                version = fingerprint(paper)
                (folder / "paper.pdf").write_bytes(b"student")
                atomic_json(folder / "blind-packet.json", {"paper": paper, "paper_version": version})
                atomic_json(folder / "verification.json", {"paper_version": version, "expected": ["答案"],
                            "paper_sha256": digest(folder / "paper.pdf"), "listening_sha256": fingerprint({})})
                atomic_json(folder / "listening-review.json", {})
                item = {"number": 1, "ambiguity": False, "answer": "答案", "reasoning": "阅卷依据。"}
                doc = {"paper_version": version, "input_scope": "student_materials_and_listening_only",
                       "reviewer": "核对", "items": [item]}
                for partial in (1.5, 1.0, True):
                    item["rubric"] = [{"points": partial, "step": "列明依据"},
                                      {"points": 3 - partial, "step": "得出结论"}]
                    with self.assertRaisesRegex(ValueError, "正整数"):
                        language_workflow.review(folder, doc)
                self.assertFalse((folder / "independent-review.json").exists())
                item["rubric"] = [{"points": 1, "step": "列明依据"}, {"points": 2, "step": "得出结论"}]
                language_workflow.review(folder, doc)
                self.assertTrue((folder / "solutions.pdf").is_file())

    def test_chinese_templates_and_their_audit_agree(self):
        questions = release_paper("chinese")["questions"]
        fixed = {"stem": "补写李白《蜀道难》中的两句。"}
        opened = {"stem": "任选两句含“江水”的古诗词。"}
        for question, expected in ((fixed, False), (opened, True)):
            questions[16].update(question)
            rendered = {n: "\n".join(marking_standards.language_template("chinese", n, 5, question=q))
                        for n, q in enumerate(questions, 1)}
            self.assertEqual("不得照抄本卷诗句" in rendered[17], expected)
            self.assertFalse(list(marking_standards.grading_findings("chinese", questions, {}, rendered, strict=True)))
        self.assertIn("涂黑超过三处不给分", rendered[10])
        for text in ("重复的不计，最多扣3分", "残篇总分不超过20分", "明显偏题"):
            self.assertIn(text, rendered[22])
        for anchor in ("物象", "举动", "心理", "下文", "不足60字", "超过100字"):
            self.assertIn(anchor, rendered[9])
        rendered[17] = rendered[17].replace("不得照抄本卷诗句。", "")
        self.assertIn((17, "marking_template"), [(n, rule) for n, rule, _ in
                      marking_standards.grading_findings("chinese", questions, {}, rendered, strict=True)])

    def test_marks_stay_with_glyph_at_wrap_boundary(self):
        style = ParagraphStyle("text", fontName=chinese_font(), fontSize=10, leading=16, wordWrap="CJK")
        for kind in ("dot", "wave"):
            with self.subTest(kind=kind):
                para = ExamParagraph(marked_text(f"甲乙&lt;{kind}&gt;丙&lt;/{kind}&gt;；丁"), style)
                para.wrap(30, 300)
                lines = para.blPara.lines
                self.assertEqual(["".join(f.text for f in line.words) for line in lines], ["甲乙", "丙；丁"])
                fragments = lines[1].words
                position = next(i for i, f in enumerate(fragments) if hasattr(f, "cbDefn"))
                self.assertEqual(fragments[position - 1].text[-1], "丙")
                self.assertEqual(fragments[position].cbDefn.name, f"exam_{kind}")

    def test_chinese_pdf_wraps_punctuation_and_draws_dot_and_wave(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            stem = ("举杯问月" * 11 + "<dot>行</dot>；行旅尚远。" + "山间有风" * 10 +
                    "<wave>归云</wave>、暮色相接。请简述文意。")
            paper = {"subject": "chinese", "title": "语文排印样页", "points": 5, "minutes": 5,
                     "sections": [{"id": "part", "title": "阅读材料"}],
                     "questions": [{"section": "part", "number": 1, "kind": "short_answer",
                                    "points": 5, "stem": stem}]}
            render(paper, folder / "paper")
            page = PdfReader(folder / "paper.pdf").pages[0]
            extract = page.extract_text()
            self.assertIn("行；", extract)
            self.assertIn("归云、", extract)
            self.assertNotRegex(extract, r"(?m)^\s*[；。、]")
            ops = page.get_contents().operations
            self.assertTrue(any(op == b"c" for _, op in ops))  # Bézier segments for the dot.
            self.assertGreaterEqual(sum(op == b"l" for _, op in ops), 8)  # Two marked wave glyphs.

    def test_chinese_dots_and_numbered_notes_are_blocking_only_for_release(self):
        paper = release_paper("chinese")
        paper["questions"][10]["stem"] = "下列对加点词的解说，不正确的一项是"
        text = paper["materials"]["classic"]
        text["text"] = "子曰学而时习之。②\n【注】①说文。②解字。"
        expected = {(11, "chinese_missing_dots"), (10, "chinese_missing_note_refs")}
        self.assertTrue(expected <= codes(inspect(paper)))
        text["text"] = "<dot>学</dot>而<dot>时</dot><dot>习</dot><dot>之</dot>①。②\n【注】①说文。②解字。"
        self.assertTrue(expected.isdisjoint(codes(inspect(paper))))
        text["text"] = "子曰学而时习之。\n【注】①说文。"
        del paper["release_rules"]
        self.assertTrue(expected.isdisjoint(codes(inspect(paper))))

    def test_chinese_length_and_poetry_overlap_are_advisory(self):
        paper = release_paper("chinese")
        paper["questions"][16]["stem"] = "从咏怀建康的诗词中另举两句。"
        report = inspect(paper)
        expected = {(0, "chinese_total_length"), (17, "chinese_poetry_recitation_overlap")}
        self.assertTrue(expected <= codes(report, "warnings"))
        self.assertTrue(expected.isdisjoint(codes(report)))
        paper["questions"][16]["stem"] = "补写《蜀道难》中的两句。"
        self.assertFalse(list(release_checks.chinese_warnings(paper, "正文" * 4150)))

    def test_solution_formula_gaps_only_block_constructed_release_answers(self):
        for subject in ("math", "physics", "chemistry", "biology"):
            with self.subTest(subject=subject):
                paper = release_paper(subject)
                n = len(paper["questions"])
                label = (n, "solution_missing_formula")
                self.assertIn(label, codes(inspect(paper, solutions={n: "从   经绝热压缩。"})))
                self.assertIn(label, codes(inspect(paper, reviews={n: {"reasoning": "代入  得压强。"}})))
                self.assertNotIn(label, codes(inspect(paper, solutions={n: r"从 \(A\) 经绝热压缩，由 \(pV=k\) 得压强。"})))
                del paper["release_rules"]
                self.assertNotIn(label, codes(inspect(paper, solutions={n: "由  得压强。"})))
        for text in ("由 得 x", "到  再，经冷却恢复", "温度满足  ，继续计算"):
            self.assertTrue(list(release_checks.solution_formula_findings(1, text)))
        for text in ("已满足 ，可以继续", "从 经理处取出记录", "到 再生水站观察", "由公式得结论"):
            self.assertFalse(list(release_checks.solution_formula_findings(1, text)))

    def test_physics_bundled_calculation_rubric_warns_but_split_steps_do_not(self):
        paper = release_paper("physics")
        paper["questions"][12]["points"] = 10
        label = (13, "physics_bundled_rubric")
        rubric = [{"points": 2, "step": r"由 \(F=ma\) 解得 \(a=2\)"}]
        report = inspect(paper, reviews={13: {"rubric": rubric}})
        self.assertIn(label, codes(report, "warnings"))
        self.assertNotIn(label, codes(report))
        rubric = [{"points": 1, "step": r"列 \(F=ma\)"}, {"points": 1, "step": r"解得 \(a=2\)"}]
        self.assertNotIn(label, codes(inspect(paper, reviews={13: {"rubric": rubric}}), "warnings"))

    def test_print_contrast_flags_warm_strokes_not_gray_grids_or_flat_background(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for mode in ("stroke", "gray", "fill"):
                with self.subTest(mode=mode):
                    file = folder / f"{mode}.png"
                    art = Image.new("RGBA", (320, 180), (255, 255, 255, 0))
                    ink = ImageDraw.Draw(art)
                    ink.line((20, 20, 20, 155), fill="#222222", width=2)
                    if mode == "fill":
                        ink.rectangle((40, 35, 290, 145), fill="#ffe5a0")
                    else:
                        ink.line((45, 40, 285, 130), fill="#ffe5a0" if mode == "stroke" else "#dddddd", width=3)
                    art.save(file)
                    paper = release_paper("physics")
                    paper["questions"][0]["figure"] = {"path": file.name, "sha256": digest(file)}
                    report = inspect(paper, figure_folder=folder)
                    label = (1, "figure_bw_contrast")
                    self.assertEqual(label in codes(report, "warnings"), mode == "stroke")
                    self.assertNotIn(label, codes(report))

    def test_biology_terms_altitude_and_explicit_negation(self):
        paper = release_paper("biology")
        for text in ("染色体畸变", "非姐妹染色单体之间发生交叉互换"):
            self.assertIn((20, "biology_curriculum_terms"), codes(inspect(paper, solutions={20: text})))
        statement = "山麓的落叶阔叶林和山顶的亚高山草甸{}群落水平结构。"
        label = (20, "biology_altitude_structure")
        self.assertIn(label, codes(inspect(paper, reviews={20: {"reasoning": statement.format("属于")}})))
        self.assertNotIn(label, codes(inspect(paper, solutions={20: statement.format("不属于")})))
        self.assertNotIn(label, codes(inspect(paper, solutions={20: "同一草甸内随水分变化呈斑块状，这属于群落水平结构。"})))

    def test_biology_format_and_pronouns_bind_to_the_scored_blank(self):
        paper = release_paper("biology")
        paper["questions"][16]["stem"] = "光合作用中的中间产物为①____（填物质简称），光照组的变化为②____。"
        label = (17, "biology_blank_format")
        pronoun = (17, "biology_ambiguous_pronoun")
        for key in ("C₃（3-磷酸甘油酸）", "C₃或3-磷酸甘油酸"):
            report = inspect(paper, reviews={17: {"blank_answers": {"①": key, "②": "前者升高"}}})
            self.assertTrue({label, pronoun} <= codes(report))
        report = inspect(paper, reviews={
            17: {"reasoning": "前者指光照组。", "blank_answers": {"①": "C₃或C3", "②": "光照组磷酸甘油酸增多"}}
        })
        self.assertTrue({label, pronoun}.isdisjoint(codes(report)))
        paper["questions"][16]["stem"] = "该方法记作①____（填中文简称）。"
        report = inspect(paper, reviews={17: {"blank_answers": {"①": "组培（植物组织培养）"}}})
        self.assertIn(label, codes(report))

    def test_biology_fermentation_gap_is_advisory(self):
        paper = release_paper("biology")
        paper["questions"][20]["stem"] = "说明构建重组质粒的步骤。"
        report = inspect(paper)
        label = (21, "biology_fermentation_coverage")
        self.assertIn(label, codes(report, "warnings"))
        self.assertNotIn(label, codes(report))
        paper["questions"][0]["stem"] = "选择用于传统发酵的微生物。"
        self.assertNotIn(label, codes(inspect(paper), "warnings"))

    def test_new_antipatterns_load_for_their_subjects(self):
        for subject, identifiers in {
            "chinese": {"chinese.sentence-revision", "chinese.dictionary-gloss", "chinese.continuation-props",
                        "chinese.essay-source", "chinese.annotation-binding"},
            "physics": {"physics.scale-overlay", "physics.tick-spacing", "physics.instrument-range"},
            "biology": {"biology.control-reagents", "biology.blank-point-steps",
                        "biology.diagram-answer-leak", "biology.answer-reference"},
        }.items():
            self.assertTrue(identifiers | {"science.solution-formula-gap"} <=
                            {row["id"] for row in exam_qa.policies(ROOT, subject)})

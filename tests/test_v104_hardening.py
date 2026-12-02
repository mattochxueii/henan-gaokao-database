from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import bootstrap  # noqa: F401

from PIL import Image, ImageDraw
from pypdf import PdfReader
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Table

from core import (
    exam_policy,
    exam_qa,
    language_corridor,
    language_render,
    marking_standards,
    native_tables,
    release_checks,
)
from gaokao import digest, read_json
from gaokao_platform import main as cli_main
from mathgen.cjk_layout import ExamParagraph
from mathgen.export import chinese_font
from mathgen.student_pdf import (
    detach_formula_blanks,
    formula_image,
    normalise_prose_reversible,
    normalise_prose_triangles,
    normalise_tex,
    render as render_math_pdf,
)


def _release_paper(subject):
    rows = [
        {"number": n, "order": n, "stem": "按要求作答。", "kind": "constructed_response", "points": 5, "parts": [], "options": {}}
        for n in range(1, release_checks.SUBJECT_COUNTS[subject] + 1)
    ]
    return {"title": "v1.0.4验收", "subject": subject, "questions": rows, "release_rules": release_checks.VERSION}


def _english_paper(year=2027, *, release_rules=release_checks.VERSION):
    draft = read_json(ROOT / "tests/fixtures/phase26/english/candidate-final.json")
    words = (
        "When local people examine public evidence they may change priorities "
        "after hearing thoughtful testimony from three nearby communities"
    )
    for key in "ABCD":
        draft["materials"][key]["text"] = (words + ". ") * 18
    paper = {
        "title": f"{year}年英语模拟测试",
        "subject": "english",
        "minutes": 120,
        "points": 150,
        "layout_mode": "exam",
        "materials": draft["materials"],
        "questions": draft["questions"],
        "exam_policy": exam_policy.resolve(ROOT, "english", year, "河南", exam_policy.NATIONAL_SERIES),
    }
    if release_rules:
        paper["release_rules"] = release_rules
    answers = [q["answer"] for q in draft["questions"]]
    return paper, answers, draft["listening"]


def _inspect(paper, *, solutions=None, reviews=None, answers=None, header="", listening=None, figure_folder=None):
    return exam_qa.inspect(
        ROOT,
        paper["subject"],
        paper,
        answers or ["略"] * len(paper["questions"]),
        header=header,
        listening=listening,
        figure_folder=figure_folder,
        release_artifacts={"reviews": reviews or {}, "solutions": solutions or {}},
    )


def _codes(result, key="issues"):
    return {(row["number"], row["rule"]) for row in result[key]}


class EnglishHardeningTests(TestCase):
    def test_english_listening_and_reading_corridors_recalibrated(self):
        self.assertEqual(language_corridor.ENGLISH_READING_LENGTH, (1150, 1380))
        paper_2027, answers, _ = _english_paper(2027)
        self.assertEqual(release_checks.english_listening_corridor(paper_2027), (730, 980))

        def make_listening(word_count):
            return {"L01": "M: " + " ".join(["hello"] * word_count)}

        for count, should_fail in ((700, True), (840, False), (950, False), (1280, True)):
            with self.subTest(year=2027, count=count):
                rules = {r for _, r, _ in release_checks.english_checks(paper_2027, paper_2027["questions"], answers, make_listening(count))}
                self.assertEqual("english_listening_length" in rules, should_fail)

        paper_2025, answers_25, _ = _english_paper(2025)
        self.assertEqual(release_checks.english_listening_corridor(paper_2025), (820, 1020))
        for count, should_fail in ((780, True), (840, False), (1010, False), (1060, True)):
            with self.subTest(year=2025, count=count):
                rules = {r for _, r, _ in release_checks.english_checks(paper_2025, paper_2025["questions"], answers_25, make_listening(count))}
                self.assertEqual("english_listening_length" in rules, should_fail)

        # Reading A-D corridor (1150-1380)
        fields = list(language_corridor.student_fields(paper_2027))
        vol_ok = [r for _, r, _ in language_corridor.english_findings(paper_2027, answers, fields) if r == "english_volume"]
        self.assertEqual(vol_ok, [])
        paper_2027["materials"]["A"]["text"] = "Short passage only."
        vol_low = [r for _, r, _ in language_corridor.english_findings(paper_2027, answers, fields) if r == "english_volume"]
        self.assertEqual(vol_low, ["english_volume"])
        paper_2027["materials"]["A"]["text"] = "academic " * 500
        vol_high = [r for _, r, _ in language_corridor.english_findings(paper_2027, answers, fields) if r == "english_volume"]
        self.assertEqual(vol_high, ["english_volume"])

    def test_english_q66_and_q67_templates_split_and_audited(self):
        t66 = marking_standards.language_template("english", 66, 15)
        t67 = marking_standards.language_template("english", 67, 25)
        self.assertEqual(len(t66), 7)
        self.assertEqual(len(t67), 7)
        joined66 = "\n".join(t66)
        joined67 = "\n".join(t67)
        for token in ("权重40%", "题面预印格式不计分", "漏写核心内容要点最高不超过第3档", "词数少于60词"):
            self.assertIn(token, joined66)
        for token in (
            "与所给短文及段落开头语的衔接程度与情节合理性",
            "语法结构与词汇的丰富性和准确性（权重40%）",
            "所给两段开头语不计入词数",
            "续写词数少于130词",
            "只续写一段的，最高不超过第3档",
        ):
            self.assertIn(token, joined67)
        self.assertNotIn("题面预印格式不计分", joined67)

        questions = [{"points": 1}] * 65 + [{"points": 15}, {"points": 25}]
        rendered = {66: joined66, 67: joined67}
        self.assertEqual(list(marking_standards.grading_findings("english", questions, {}, rendered, strict=True)), [])
        # Copying Q66 template onto Q67 must fail strict audit.
        bad_rendered = {66: joined66, 67: joined66.replace("13～15", "21～25")}
        bad_rules = {(n, r) for n, r, _ in marking_standards.grading_findings("english", questions, {}, bad_rendered, strict=True)}
        self.assertIn((67, "marking_template"), bad_rules)

    def test_english_language_render_five_fixes_and_exam_header(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            paper = {
                "subject": "english",
                "title": "英语排印五项验收",
                "minutes": 120,
                "points": 150,
                "layout_mode": "exam",
                "sections": [
                    {"id": "listening", "title": "第一部分 听力"},
                    {"id": "reading", "title": "第二部分 阅读"},
                    {"id": "gap_match", "title": "第二节 七选五"},
                    {"id": "cloze", "title": "第三部分 完形填空"},
                    {"id": "application", "title": "第四部分 写作"},
                ],
                "materials": {
                    "L01": {"title": "Text 1", "text": "听第1段材料，回答第1题。"},
                    "A": {"title": "A", "text": "A short reading passage about museums."},
                    "G": {
                        "title": "七选五短文",
                        "text": "First sentence. [36] ____ Second sentence.",
                        "options": {"A": "Option A.", "B": "Option B.", "C": "Option C."},
                    },
                    "C": {"title": "完形短文", "text": "He [41] ____ quickly and [42] ____ away."},
                },
                "questions": [
                    {
                        "number": 1, "points": 1.5, "section": "listening", "kind": "single_choice",
                        "material": "L01", "stem": "Where does the conversation take place?",
                        "options": {"A": "At a cafe.", "B": "In a library.", "C": "At a station."},
                    },
                    {
                        "number": 21, "points": 2.5, "section": "reading", "kind": "single_choice",
                        "material": "A", "stem": "Which museum opens earliest?",
                        "options": {"A": "North Hall.", "B": "East Wing.", "C": "South Gallery.", "D": "West Annex."},
                    },
                    {
                        "number": 36, "points": 2.5, "section": "gap_match", "kind": "gap_match",
                        "material": "G", "stem": "请从上方 A–G 选项中选出能填入空白处的最佳选项。",
                    },
                    {
                        "number": 41, "points": 1, "section": "cloze", "kind": "single_choice",
                        "material": "C", "stem": "Choose the word.",
                        "options": {"A": "walked", "B": "turned", "C": "stopped", "D": "smiled"},
                    },
                    {
                        "number": 42, "points": 1, "section": "cloze", "kind": "single_choice",
                        "material": "C", "stem": "Choose the word.",
                        "options": {"A": "ran", "B": "sat", "C": "read", "D": "slept"},
                    },
                    {
                        "number": 66, "points": 15, "section": "application", "kind": "writing",
                        "stem": "假定你是李华，外教 Claire 邀请你协助策划下周校园文化展，请给她写一封邮件确认活动时间、展区布置以及志愿者分工安排。",
                    },
                ],
            }
            captured_flows = []
            orig_build = language_render.SimpleDocTemplate.build

            def spy_build(doc, flowables, *args, **kwargs):
                captured_flows.append(list(flowables))
                return orig_build(doc, flowables, *args, **kwargs)

            with mock.patch.object(language_render.SimpleDocTemplate, "build", spy_build):
                language_render.render(paper, root / "exam")

            exam_md = (root / "exam.md").read_text(encoding="utf-8")
            exam_pdf = "\n".join(p.extract_text() for p in PdfReader(root / "exam.pdf").pages)
            # 1. Standard exam header updated & compatible with CARD
            self.assertIn("请在答题卡相应位置作答，在试题卷上作答无效。", exam_md)
            self.assertIsNotNone(release_checks.CARD.search(exam_md))
            # 2. Question number space fixed
            self.assertIn("1. Where does the conversation take place?", exam_md)
            self.assertIn("21. Which museum opens earliest?", exam_md)
            self.assertNotIn("1.Where", exam_pdf)
            self.assertNotIn("21.Which", exam_pdf)
            # 3. Redundant gap_match placeholder removed in exam mode
            self.assertNotIn("请从上方 A–G 选项中选出", exam_md)
            self.assertNotIn("请从上方 A–G 选项中选出", exam_pdf)
            # 4. Cloze rendered as 5-column aligned Table
            cloze_tables = [f for f in captured_flows[0] if isinstance(f, Table) and f._ncols == 5]
            self.assertEqual(len(cloze_tables), 1)
            self.assertEqual(cloze_tables[0]._nrows, 2)
            # 5. Mixed Chinese-English paragraphs in English exam use ExamParagraph with wordWrap="CJK"
            q66_paras = [
                item for item in captured_flows[0]
                if hasattr(item, "_content")
                for item in item._content
                if isinstance(item, ExamParagraph) and "Claire" in item.text
            ]
            self.assertTrue(q66_paras)
            self.assertEqual(q66_paras[0].style.wordWrap, "CJK")

            # Practice mode keeps compact blank line for gap_match without redundant prompt
            language_render.render({**paper, "layout_mode": "practice"}, root / "practice")
            prac_md = (root / "practice.md").read_text(encoding="utf-8")
            self.assertIn("36. ________", prac_md)
            self.assertNotIn("请从上方 A–G 选项中选出", prac_md)

            # Answers mixed CJK wrapping (e.g., 第4档) also uses ExamParagraph
            ans_paper = {**paper, "release_rules": release_checks.VERSION}
            answers = {
                q["number"]: {"answer": "A", "reasoning": "解析说明。", "sample": "Dear Claire,\n" + "word " * 80}
                for q in paper["questions"]
            }
            captured_flows.clear()
            with mock.patch.object(language_render.SimpleDocTemplate, "build", spy_build), mock.patch(
                "core.language_render.english_font", return_value="Times-Roman"
            ):
                language_render.render(ans_paper, root / "solutions", answers)
            band_paras = [
                f for f in captured_flows[0]
                if isinstance(f, ExamParagraph) and "第4档" in "".join(frag.text for frag in f.frags)
            ]
            self.assertTrue(band_paras)
            self.assertEqual(band_paras[0].style.wordWrap, "CJK")
            band_paras[0].wrap(150, 500)
            self.assertTrue("".join(w.text for w in band_paras[0].blPara.lines[0].words).startswith("第4档（10～12分）"))

            # Monologue repeated speaker removal in listening-script.pdf/.md while export_tts keeps per-line labels
            listening = {
                "L01": "M: What time is it?\nW: Ten o'clock.",
                "L10": "W: Good morning, everyone.\nW: Welcome to our annual science fair.\nW: Please sign in at the desk.",
            }
            listen_paper = {
                **paper,
                "materials": {
                    "L01": {"title": "Text 1", "text": ""},
                    "L10": {"title": "Text 10", "text": ""},
                },
                "exam_policy": exam_policy.resolve(ROOT, "english", 2027, "河南", exam_policy.NATIONAL_SERIES),
            }
            language_render.render(listen_paper, root / "listening-script", listening=listening)
            script_md = (root / "listening-script.md").read_text(encoding="utf-8")
            self.assertEqual(script_md.count("W: Good morning"), 1)
            self.assertNotIn("W: Welcome to our annual", script_md)
            self.assertIn("Welcome to our annual science fair.", script_md)
            self.assertIn("M: What time is it?", script_md)
            self.assertIn("W: Ten o'clock.", script_md)
            language_render.export_tts(listening, root / "listening-tts.txt")
            tts = (root / "listening-tts.txt").read_text(encoding="utf-8")
            self.assertIn("W: Welcome to our annual science fair.", tts)
            self.assertIn("W: Please sign in at the desk.", tts)

    def test_english_gate_tags_24h_time_and_solution_asterisk_warning(self):
        paper, answers, listening = _english_paper(2027)
        paper["questions"][0]["stem"] = "Gate item: When does the train leave?"
        paper["questions"][1]["options"]["A"] = "At 14:30."
        listening = {**listening, "L01": "M: Let's meet at 09:00 tomorrow.\nW: Sure, see you then."}
        sols = {1: "Discount price is $60 * 0.85 = $51.", 2: "把关题：考查细节理解。", 3: "Use **bold** and 60 × 0.85 = 51."}
        report = _inspect(paper, answers=answers, listening=listening, solutions=sols)
        issue_codes = _codes(report)
        warn_codes = _codes(report, "warnings")
        self.assertIn((1, "terminology"), issue_codes)
        self.assertIn((2, "terminology"), issue_codes)
        self.assertIn((1, "english_listening_24h_time"), issue_codes)
        self.assertIn((2, "english_listening_24h_time"), issue_codes)
        self.assertIn((1, "english_solution_asterisk"), warn_codes)
        self.assertNotIn((3, "english_solution_asterisk"), warn_codes)
        self.assertNotIn((1, "english_solution_asterisk"), issue_codes)


class GeneralTypesettingHardeningTests(TestCase):
    def test_tex_vector_arrow_complement_triangles_reversible_and_blanks(self):
        # Multi-char vector arrow -> \overset{\longrightarrow}{...}
        self.assertEqual(normalise_tex(r"\overrightarrow{F_2 T_1}"), r"\overset{\longrightarrow}{F_2 T_1}")
        self.assertEqual(normalise_tex(r"\overrightarrow{AB}"), r"\overset{\longrightarrow}{AB}")
        self.assertEqual(normalise_tex(r"\overrightarrow{a}"), r"\overrightarrow{a}")
        # Complement -> \mathrm{C}
        self.assertEqual(normalise_tex(r"\complement_U A"), r"\mathrm{C}_U A")
        # Both render cleanly through STIX
        with TemporaryDirectory() as tmp:
            for idx, expr in enumerate((r"\overrightarrow{F_2 T_1}", r"\complement_U A", r"\rightleftharpoons")):
                out = Path(tmp) / f"f{idx}.png"
                formula_image(normalise_tex(expr), out)
                self.assertGreater(out.stat().st_size, 100)

        # Delimited full-width triangle normalization
        tri = normalise_prose_triangles(r"在△\(ABC\)、△$DEF$、△\(PF_1F_2\)与Rt△\(PO_1D\)中，保留△H和△\(H\)。")
        self.assertIn(r"\(\triangle ABC\)", tri)
        self.assertIn(r"\(\triangle DEF\)", tri)
        self.assertIn(r"\(\triangle PF_1F_2\)", tri)
        self.assertIn(r"Rt\(\triangle PO_1D\)", tri)
        self.assertIn("△H", tri)
        self.assertIn(r"△\(H\)", tri)

        # Bare Unicode ⇌ outside math wrapped as \(\rightleftharpoons\)
        rev = normalise_prose_reversible(r"可逆符号（⇌）完整；方程 \(\mathrm{A \rightleftharpoons B}\) 保持不变。")
        self.assertIn(r"可逆符号（\(\rightleftharpoons\)）", rev)
        self.assertIn(r"\(\mathrm{A \rightleftharpoons B}\)", rev)

        # Formula blanks detached outside delimiters
        self.assertEqual(detach_formula_blanks(r"已知 $a_1=________$，求 \(S_6=________\) 与 \(________\)。"),
                         r"已知 \(a_1=\)________，求 \(S_6=\)________ 与 ________。")

    def test_train_math_sequence_cli_exports_pdf_without_crash(self):
        with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            out = Path(tmp) / "sequence"
            rc = cli_main(["train", "math", str(out), "--topic", "数列", "--limit", "5"])
            self.assertEqual(rc, 0)
            self.assertTrue((out / "paper.pdf").is_file())
            self.assertGreaterEqual(len(PdfReader(out / "paper.pdf").pages), 1)
            self.assertNotIn("a_1=________", (out / "paper.md").read_text(encoding="utf-8"))

    def test_exam_header_math_equiv_dedup_practice_hint_and_reversible_pdf(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            equiv = marking_standards.MATH_EQUIVALENCE
            math_paper = {
                "title": "数学排版验收",
                "total_points": 30,
                "minutes": 120,
                "subject": "math",
                "layout": "math_compact",
                "questions": [
                    {
                        "id": "q1", "order": 1, "kind": "constructed_response", "points": 15,
                        "stem": r"证明向量 \(\overrightarrow{F_2 T_1}\) 垂直，求 \(\complement_U A\)。",
                        "parts": [{"label": "（1）", "text": "求证。"}, {"label": "（2）", "text": "求值。"}],
                        "options": {},
                        "solution_paragraphs": ["（1）略。", "评分（2）　5分　得出结果。", equiv],
                    },
                    {
                        "id": "q2", "order": 2, "kind": "constructed_response", "points": 15,
                        "stem": "继续求解。",
                        "parts": [{"label": "（1）", "text": "求通项。"}],
                        "options": {},
                        "solution_paragraphs": ["解答略。" + equiv],
                    },
                ],
            }
            # Exam mode header
            exam_pdf = root / "exam.pdf"
            render_math_pdf(math_paper, exam_pdf, layout_mode="exam")
            exam_md = exam_pdf.with_suffix(".md").read_text(encoding="utf-8")
            self.assertIn("请在答题卡相应位置作答，在试题卷上作答无效。", exam_md)
            self.assertIsNotNone(release_checks.CARD.search(exam_md))

            # Practice mode calculation area hint label
            prac_pdf = root / "practice.pdf"
            render_math_pdf(math_paper, prac_pdf, layout_mode="practice")
            prac_text = "\n".join(p.extract_text() for p in PdfReader(prac_pdf).pages)
            self.assertIn("作答与演算区", prac_text)

            # Solutions deduplicate MATH_EQUIVALENCE to a single occurrence
            sol_pdf = root / "solutions.pdf"
            render_math_pdf(math_paper, sol_pdf, solutions=True)
            sol_md = sol_pdf.with_suffix(".md").read_text(encoding="utf-8")
            self.assertEqual(sol_md.count(equiv), 1)

            # Chemistry solution renders bare ⇌ in SCIENCE_EQUIVALENCE via STIX image (not dropped glyph)
            chem_paper = {
                "title": "化学可逆符号验收",
                "total_points": 15,
                "minutes": 75,
                "subject": "chemistry",
                "layout": "science",
                "questions": [{
                    "id": "c1", "order": 1, "kind": "constructed_response", "points": 15,
                    "stem": "写出可逆反应。", "parts": [], "options": {},
                    "solution_paragraphs": ["解析：可逆符号 ⇌ 规范书写。"],
                }],
            }
            chem_sol = root / "chem-sol.pdf"
            render_math_pdf(chem_paper, chem_sol, solutions=True)
            chem_page = PdfReader(chem_sol).pages[0]
            self.assertGreaterEqual(len(chem_page.images), 1)
            self.assertIn(marking_standards.science_equivalence("chemistry"), chem_sol.with_suffix(".md").read_text(encoding="utf-8"))

    def test_long_tabled_question_splits_and_weighted_table_columns(self):
        table = {
            "headers": ["实验编号", "pH", "温度/℃", "滤液中铁的保留率/%"],
            "rows": [["1", "3.0", "25", "98.5"], ["2", "4.0", "35", "96.2"]],
        }
        widths = native_tables.column_widths(table, 500)
        self.assertAlmostEqual(sum(widths), 500 * 0.84, places=4)
        self.assertGreater(widths[3], widths[1] * 2.0)
        self.assertGreaterEqual(min(widths) / sum(widths), 0.12 - 1e-6)
        style = ParagraphStyle("tbl", fontName=chinese_font(), fontSize=10, leading=14, wordWrap="CJK")
        tbl = native_tables.pdf_table(table, lambda s: ExamParagraph(s, style), 500)
        self.assertEqual(len(tbl._colWidths), 4)
        self.assertGreater(tbl._colWidths[3], tbl._colWidths[1] * 2.0)

        # Long tabled 3-part question in math exam mode should NOT be wrapped into a single giant KeepTogether
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            filler = "已知某种实验统计数据与随机变量分布规律满足以下关系，请结合表格分析并回答。" * 10
            q_long = {
                "id": "q17", "order": 1, "kind": "constructed_response", "points": 15,
                "stem": filler,
                "table": table,
                "parts": [
                    {"label": "（1）", "text": filler},
                    {"label": "（2）", "text": filler},
                    {"label": "（3）", "text": filler},
                ],
                "options": {},
            }
            paper = {
                "title": "长题分页测试",
                "total_points": 15,
                "minutes": 120,
                "subject": "math",
                "layout": "math_compact",
                "questions": [q_long],
            }
            pdf = root / "long.pdf"
            render_math_pdf(paper, pdf, layout_mode="exam")
            # Page 1 should actually contain the stem, table, and part (1), rather than kicking the entire question to page 2.
            page1_text = PdfReader(pdf).pages[0].extract_text()
            self.assertIn("滤液中铁的保留率", page1_text)
            self.assertIn("（1）", page1_text)


class ScienceAndMathGateHardeningTests(TestCase):
    def test_chemistry_atomic_mass_table_ref_synthesis_and_terms(self):
        paper = _release_paper("chemistry")
        paper["relative_atomic_masses"] = {"C": 12, "O": 16}
        paper["questions"][0]["stem"] = r"求有机物 \(\mathrm{C_6H_{10}O_4}\) 的相对分子质量（单位 \(\mathrm{g\cdot mol^{-1}}\)）。"
        paper["questions"][1]["table"] = {"headers": ["实验", "保留率/%"], "rows": [["1", "95.2"], ["2", "91.4"]]}
        paper["questions"][1]["stem"] = "由图得实验1保留率更高。"
        paper["questions"][2]["stem"] = "设计目标产物的有机合成路线。"
        paper["questions"][3]["stem"] = "该反应中 Na+ 为旁观离子，分子构型为V形，计算酸当量。"
        paper["questions"][4]["stem"] = r"Na⁺与O²⁻互为等电子体，乙酸乙酯在NaOH溶液中发生皂化反应，且 \(p/p°=1\)。"
        paper["questions"][5]["stem"] = "CO₂与N₂O互为等电子体，油脂在NaOH溶液中发生皂化反应，采用空间结构描述。"

        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            # PNG with table-like labels also triggers chemistry_table_reference
            png = folder / "tab.png"
            im = Image.new("RGB", (200, 100), "white")
            ImageDraw.Draw(im).rectangle([20, 20, 180, 80], outline="black")
            im.save(png)
            (folder / "figure-checks.json").write_text(
                json.dumps({"7": {"figure_labels": ["实验", "保留率", "1", "2", "3", "95.2", "91.4", "88.0"]}}, ensure_ascii=False),
                encoding="utf-8",
            )
            paper["questions"][6]["stem"] = "如图所示数据如下。"

            sols = {
                3: "见下文路线，先氧化再酯化。CH₃COOH + C₂H₅OH ⇌ CH₃COOC₂H₅ + H₂O（浓硫酸、加热）",
            }
            report = _inspect(
                paper,
                header="可能用到的相对原子质量：C—12　O—16",
                solutions=sols,
                figure_folder=folder,
            )
            found = _codes(report)
            self.assertIn((1, "chemistry_atomic_masses_missing_element"), found)
            self.assertIn((2, "chemistry_table_reference"), found)
            self.assertIn((7, "chemistry_table_reference"), found)
            self.assertIn((3, "chemistry_synthesis_route_prose"), found)
            self.assertIn((3, "chemistry_trailing_condition"), found)
            self.assertIn((4, "chemistry_legacy_terms"), found)
            self.assertIn((5, "chemistry_monatomic_isoelectronic"), found)
            self.assertIn((5, "chemistry_saponification_misuse"), found)
            self.assertIn((5, "chemistry_equilibrium_notation"), found)
            # Valid polyatomic isoelectronic and true fat saponification must NOT trigger
            self.assertNotIn((6, "chemistry_monatomic_isoelectronic"), found)
            self.assertNotIn((6, "chemistry_saponification_misuse"), found)
            self.assertNotIn((6, "chemistry_legacy_terms"), found)

            # Adding H—1 clears chemistry_atomic_masses_missing_element
            paper["relative_atomic_masses"]["H"] = 1
            sols_fixed = {3: r"路线：\(\mathrm{CH_3CH_2OH \xrightarrow{O_2} CH_3CHO}\)"}
            report2 = _inspect(
                paper,
                header="可能用到的相对原子质量：H—1　C—12　O—16",
                solutions=sols_fixed,
            )
            found2 = _codes(report2)
            self.assertNotIn((1, "chemistry_atomic_masses_missing_element"), found2)
            self.assertNotIn((3, "chemistry_synthesis_route_prose"), found2)
            self.assertNotIn((3, "chemistry_trailing_condition"), found2)

        # Verify strengthened science equivalence wording
        chem_eq = marking_standards.science_equivalence("chemistry")
        self.assertIn("化学式错误或未配平不得分", chem_eq)
        self.assertIn("漏写条件、↑、↓ 或 ⇌ 扣1分", chem_eq)
        self.assertIn("专有名词错别字不得分", chem_eq)

    def test_biology_bioengineering_terms_unicode_and_fillin_rubric_warnings(self):
        paper = _release_paper("biology")
        paper["questions"][14]["stem"] = "说明中心法则与基因表达调控。"
        # Plant tissue culture alone must NOT bypass biology_bioengineering
        paper["questions"][20]["stem"] = "利用植物组织培养获得脱毒苗，比较不同取样努力、调查力度、条件归一化、基线加增量式和发放阈值。"
        paper["questions"][16]["stem"] = "测定植株吸收 CO₂ 速率（μmol·m⁻²·s⁻¹），杂交 F₁ 代和 F₂ 代分离比，结果为 ①________。"
        paper["questions"][17]["stem"] = r"写出 \(\mathrm{CO_2}\) 固定速率变化的原因：①________。"
        reviews = {
            17: {"rubric": [{"points": 1, "step": "① 列式正确"}, {"points": 1, "step": "① 得出数值 12"}]},
            18: {"rubric": [{"points": 1, "step": "① 气孔导度下降"}, {"points": 1, "step": "① 胞间二氧化碳浓度降低"}]},
        }
        report = _inspect(paper, reviews=reviews)
        found = _codes(report)
        warns = _codes(report, "warnings")
        self.assertIn((21, "biology_bioengineering"), found)
        self.assertIn((21, "biology_translationese"), found)
        self.assertIn((21, "biology_curriculum_terms"), found)
        self.assertIn((17, "science_bare_unicode_scripts"), warns)
        self.assertNotIn((18, "science_bare_unicode_scripts"), warns)
        self.assertIn((17, "fillin_unobservable_rubric"), warns)
        self.assertNotIn((18, "fillin_unobservable_rubric"), warns)
        # Non-blocking warnings stay out of hard issues
        self.assertNotIn((17, "science_bare_unicode_scripts"), found)
        self.assertNotIn((17, "fillin_unobservable_rubric"), found)

        # Adding real gene engineering / PCR passes biology_bioengineering
        paper["questions"][20]["stem"] = "设计引物进行 PCR 扩增，构建重组质粒并转入受体细胞。"
        self.assertNotIn((21, "biology_bioengineering"), _codes(_inspect(paper)))

        bio_eq = marking_standards.science_equivalence("biology")
        self.assertIn("专业术语及专有名词出现错别字不得分", bio_eq)

    def test_math_hard_gates_and_solution_warnings(self):
        paper = _release_paper("math")
        paper["questions"][0]["stem"] = r"已知曲线与 Y 轴交于点 \(A\)，满足 \(2ccosB=a\)。"
        paper["questions"][1]["stem"] = r"若 \(2sinCcosB=1\)，求 \(lnx + lgx\)。"
        paper["questions"][2]["stem"] = r"曲线与 y 轴交于点 \(A\)，满足 \(\arcsin x + \arccos x + \arctan x + \mathrm{cos} B\)，\(using\) 和 \(constant\) 不误报。"
        paper["questions"][16]["stem"] = "求随机变量 X 的分布列和数学期望。"
        paper["questions"][17]["stem"] = "已知导函数 f'(x)，讨论函数零点个数。"
        paper["questions"][18]["stem"] = "建立空间直角坐标系求二面角。"
        sols = {
            17: "由二项分布得 P(X=0)=1/4, P(X=1)=3/4。",
            18: "当 x 趋于正无穷时 f(x) 趋于正无穷，x 充分小时 f(x)<0，故存在零点。",
            19: r"建系得 B=(6,0,0)，点 P=(1,0)，法向量 \(\boldsymbol{n}=(1,0,2)\)，\(\overrightarrow{AB}=(1,2,3)\)。",
        }
        report = _inspect(paper, solutions=sols)
        found = _codes(report)
        warns = _codes(report, "warnings")
        self.assertIn((1, "math_uppercase_axis"), found)
        self.assertIn((1, "math_italic_function"), found)
        self.assertIn((2, "math_italic_function"), found)
        self.assertNotIn((3, "math_uppercase_axis"), found)
        self.assertNotIn((3, "math_italic_function"), found)
        self.assertIn((17, "math_missing_distribution_table"), warns)
        self.assertIn((18, "math_derivative_informal_limit"), warns)
        self.assertIn((19, "math_point_equals_coord"), warns)
        # Advisory warnings do not enter blocking issues
        self.assertFalse(
            {(17, "math_missing_distribution_table"), (18, "math_derivative_informal_limit"), (19, "math_point_equals_coord")}
            & found
        )

        # Clean versions clear all three warnings
        paper["questions"][16]["solution_table"] = {"headers": ["X", "0", "1"], "rows": [["P", "1/4", "3/4"]]}
        clean_sols = {
            17: "分布列如表所示。",
            18: r"当 x 趋于正无穷时，取 \(x_0=\mathrm{e}^2\)，得 \(f(x_0)>0\)，故存在零点。",
            19: r"建系得 B(6,0,0)，集合 \(A=(1,2)\)，向量 \(P=(1,0)\)，\(\overrightarrow{AB}=(1,2,3)\)。",
        }
        clean_warns = _codes(_inspect(paper, solutions=clean_sols), "warnings")
        self.assertNotIn((17, "math_missing_distribution_table"), clean_warns)
        self.assertNotIn((18, "math_derivative_informal_limit"), clean_warns)
        self.assertNotIn((19, "math_point_equals_coord"), clean_warns)

    def test_v104_anti_patterns_loaded_and_valid(self):
        expected = {
            "english": {
                "english.grammar-comma-clause",
                "english.reading-d-citation",
                "english.continuation-continuity",
                "english.motif-collision",
                "english.listening-alignment",
            },
            "chemistry": {
                "chemistry.iron-carbonate-calcination",
                "chemistry.titration-endpoint",
                "chemistry.volumetric-washing",
                "chemistry.solution-figure-topology",
                "chemistry.burette-meniscus-readability",
                "chemistry.formula-over-vague-prose",
            },
            "biology": {
                "biology.avoid-pure-arithmetic",
                "biology.tissue-culture-light",
                "biology.rate-blank-unit",
                "biology.neurotransmitter-full-term",
                "biology.rubric-no-given-premise",
            },
            "math": {
                "math.choice-scale-balance",
                "math.multi-choice-no-leak",
                "math.analytic-triple-diversity",
                "math.q19-no-spoonfeed",
                "math.solid-axes-righthand",
                "math.conic-tangent-elementary",
                "math.cond-prob-backsub",
            },
        }
        for subject, ids in expected.items():
            loaded = {row["id"]: row for row in exam_qa.policies(ROOT, subject)}
            self.assertTrue(ids <= set(loaded), (subject, ids - set(loaded)))
            if subject == "english":
                self.assertIn("730到980", loaded["english.writing_listening"]["check"])

    def test_physics_table_ref_embedded_png_labels_and_chemistry_fillin_rubric(self):
        from PIL.PngImagePlugin import PngInfo

        # 1. Physics table_reference via embedded PNG metadata (gaokao.figure_labels) and solution text
        phys = _release_paper("physics")
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            png = folder / "phys_table.png"
            im = Image.new("RGB", (220, 120), "white")
            ImageDraw.Draw(im).rectangle([20, 20, 200, 100], outline="black")
            meta = PngInfo()
            meta.add_text(
                exam_qa.LABEL_KEY,
                json.dumps(["实验", "初读数", "终读数", "1", "2", "3", "10.2", "14.5", "18.8"], ensure_ascii=False),
            )
            im.save(png, pnginfo=meta)
            phys["questions"][10]["figure"] = {"path": png.name, "sha256": digest(png)}
            report = _inspect(phys, solutions={11: "由图得实验 1 读数差为 4.3。"}, figure_folder=folder)
            self.assertIn((11, "physics_table_reference"), _codes(report))

        # 2. Chemistry header-only atomic mass parsing & multi-step unobservable fill-in rubric warning
        chem = _release_paper("chemistry")
        chem["questions"][15]["stem"] = "滴定测定样品中 FeSO₄ 摩尔质量（g·mol⁻¹），纯度为 ①________%。"
        chem["questions"][16]["stem"] = "写出计算过程并填结果：①________%。"
        reviews = {
            16: {
                "rubric": [
                    {"points": 1, "step": "① 写出 n(Fe)=5n(MnO4-) 关系式"},
                    {"points": 1, "step": "① 算得最终纯度 24.5%"},
                ]
            },
            17: {
                "rubric": [
                    {"points": 1, "step": "① 列式正确"},
                    {"points": 1, "step": "① 得出 24.5%"},
                ]
            },
        }
        chem_report = _inspect(chem, header="可能用到的相对原子质量：H—1　O—16　S—32", reviews=reviews)
        self.assertIn((16, "chemistry_atomic_masses_missing_element"), _codes(chem_report))
        self.assertIn((16, "fillin_unobservable_rubric"), _codes(chem_report, "warnings"))
        self.assertNotIn((17, "fillin_unobservable_rubric"), _codes(chem_report, "warnings"))

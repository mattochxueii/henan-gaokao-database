"""Phase 2B regressions using published records and disposable output paths."""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image as PILImage
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from core import catalog, editorial_rules, exam_policy, language_workflow, paper_intake, practice_workbook
from core.science_intake import validate_plain_question
from core.syllabus_tagging import metadata
from core.topic_assembly import badge, select
from gaokao import read_json
from gaokao_platform import main
from mathgen import student_pdf


class NationalCoreAndSciencesTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.output = Path(tmp.name)
        self.enterContext(patch.dict("os.environ", {"HOME": tmp.name, "USERPROFILE": tmp.name,
            "GAOKAO_AUDIT_KEY": str(self.output / "test.key"), "GIT_CONFIG_COUNT": "0"}))

    def test_evidence_by_year_subject_and_region(self):
        database = catalog.catalog(ROOT)
        sources = {s["id"] for s in database["entities"]["Source"] if s.get("url")}
        for year in (2024, 2025, 2026):
            for subject in ("chinese", "math", "english"):
                rows = [r for r in database["exam_uses"] if r["year"] == year and r["subject"] == subject]
                uses = {r["region"]: r["series_id"] for r in rows if r.get("series_id")}
                self.assertEqual(len(uses), 31)
                self.assertTrue(all(r.get("evidence") and set(r["evidence"]) <= sources for r in rows if r.get("series_id")))
                if year >= 2025:
                    counts = Counter(uses.values())
                    self.assertEqual((counts["cn-new-gaokao-1"], counts["cn-new-gaokao-2"]), (11, 17))
                else:
                    self.assertEqual(uses["四川"], "cn-national-a")
                    self.assertEqual(uses["西藏"], "cn-new-gaokao-2" if subject == "chinese" else "cn-national-a")

    def test_language_blueprints_match_original_questions_and_recordings(self):
        for year in (2024, 2025, 2026):
            for subject in ("chinese", "english"):
                paper = read_json(ROOT / f"data/papers/{subject}/{year}-cn-{subject}-national-2.json")
                plan = language_workflow.plan(ROOT, subject, "辽宁", year)
                self.assertEqual(plan["series"], "cn-new-gaokao-2")
                self.assertEqual([x for sec in plan["sections"] for x in sec["scores"]],
                                 [q["points"] for q in paper["questions"]])
                self.assertEqual(sum(q["points"] for q in paper["questions"]), 150)
                self.assertTrue(all(f.get("url") and len(f["sha256"]) == 64 for f in paper["source"]["files"]))
                if subject == "chinese" and year == 2026:
                    for number in (7, 20):
                        question = paper["questions"][number - 1]
                        excerpt = question["stem"].split("处：")[-1]
                        self.assertIn("<u>" + excerpt + "</u>", paper["passages"][question["passage"]])
                if subject == "english":
                    self.assertEqual(len(paper["listening_transcript"]), 10)
                    self.assertEqual(paper["listening_sha256"], paper_intake.listening_fingerprint(paper))
        self.assertEqual(language_workflow.plan(ROOT, "english", "北京", 2025)["points"], 100)

    def test_non_henan_context_selects_registered_series(self):
        for subject, region in (("chinese", "四川"), ("english", "辽宁"), ("math", "重庆")):
            result = practice_workbook.authoring_context(ROOT, subject, region=region)
            self.assertEqual((result["region"], result["series"]), (region, "cn-new-gaokao-2"))
            self.assertTrue(result["references"])
            for ref in result["references"]:
                self.assertNotIn("national-1", ref["paper_id"])
                self.assertNotIn("gaokao-1", ref["paper_id"])

    def test_selective_structure_joint_scoring_scope(self):
        beijing = catalog.use(ROOT, "physics", "北京", 2025)[0]
        self.assertEqual(beijing["exam_system_id"], "new-3+3")
        self.assertEqual([s["count"] for s in beijing["structure"]["sections"]], [14, 6])
        for region in ("吉林", "辽宁", "黑龙江", "内蒙古"):
            joint = catalog.use(ROOT, "biology", region, 2025)[0]
            self.assertEqual(joint["exam_system_id"], "new-3+1+2")
            self.assertEqual([s["points"] for s in joint["structure"]["sections"]], [30, 15, 55])
            self.assertFalse((ROOT / "data/papers/biology" / (joint["paper_id"] + ".json")).exists())
            score = exam_policy.resolve(ROOT, "biology", 2025, region, joint["series_id"])
            self.assertEqual(exam_policy.parameters(score, "multiple_choice")["partial_credit"], 1)
            later = exam_policy.resolve(ROOT, "biology", 2026, region, joint["series_id"])
            self.assertEqual(exam_policy.parameters(later, "multiple_choice"), {})

    def test_science_topics_and_elective_labels(self):
        for sub, text, tag in (("physics", "电磁感应产生的感应电动势", "电磁感应"),
                               ("chemistry", "电化学与原电池", "电化学"),
                               ("biology", "种群密度和生态系统", "生态与环境")):
            q = dict(number=1, kind="constructed_response", stem=text, source_section="选择性必修1")
            self.assertEqual(metadata(sub, q)["primary_topic"], tag)
            self.assertEqual(metadata(sub, q)["syllabus_status"], "active")
            self.assertEqual(metadata(sub, dict(q, source_section="旧理综选考"))["syllabus_status"], "legacy_elective")
        q = dict(kind="multiple_choice", options=dict(zip("ABCD", "甲乙丙丁")), answer="A", stem="判断选项")
        with self.assertRaises(ValueError):
            validate_plain_question(q, False)
        validate_plain_question(dict(q, choice_mode="one_or_more"), False)

    def test_national_comprehensive_optional_scores_and_exclusion(self):
        paper = read_json(ROOT / "data/archive/physics/2023-cn-national-b-physics.json")
        questions = paper["questions"]
        self.assertEqual([q["original_number"] for q in questions], [*range(14, 26), 33, 34])
        self.assertEqual(sum(q["points"] for q in questions) - 15, paper["points"])
        self.assertEqual([q["syllabus_status"] for q in questions[-2:]], ["legacy_elective"] * 2)
        rows, audit = select(ROOT, "physics", paper_id=paper["id"], limit=20)
        self.assertEqual(len(rows), 12)
        self.assertEqual(audit["filtered_out_of_syllabus_count"], 2)

    def test_topic_minutes_and_legacy_cli_defaults(self):
        rows, _ = select(ROOT, "physics", topic="电磁感应", limit=1)
        with patch("core.topic_assembly.select", return_value=([dict(rows[0], points=91)], {})):
            for cmd, extra, expected in (("topic-paper", [], 75), ("topic-paper", ["--minutes", "55"], 55),
                                         ("assemble", [], 30), ("train", [], 30)):
                dest = self.output / (cmd + str(expected))
                with redirect_stdout(StringIO()):
                    main([cmd, "physics", str(dest), "--topic", "电磁感应", *extra])
                result = read_json(dest / "manifest.json")
                self.assertEqual(result["minutes"], expected)
                self.assertEqual(result["practice_findings"], [])
                self.assertIn("·第", result["references"][0]["badge"])

    def test_science_topic_workbooks_render_clean_math_brackets_and_badges(self):
        empty_bracket = re.compile(r"[（(][\s\u3000\xa0]*[）)]")
        specs = (
            ("physics", "电磁感应", "【2025·河南物理·第5题】"),
            ("chemistry", "有机化学", "【2025·河南化学·第7题】"),
            ("biology", "生态与环境", "【2025·河南生物学·第11题】"),
        )
        for subject, topic, expected_badge in specs:
            with self.subTest(subject=subject, topic=topic):
                dest = self.output / f"topic-{subject}"
                with redirect_stdout(StringIO()):
                    self.assertEqual(
                        main(["topic-paper", subject, str(dest), "--topic", topic, "--preset", "standard-topic"]),
                        0,
                    )
                manifest = read_json(dest / "manifest.json")
                self.assertEqual(manifest["practice_findings"], [])
                badges = [ref["badge"] for ref in manifest["references"]]
                self.assertIn(expected_badge, badges)
                for ref in manifest["references"]:
                    self.assertEqual(ref["badge"].count(str(ref["year"])), 1, ref["badge"])
                    self.assertNotIn("普通高中学业水平选择性考试", ref["badge"])
                for pdf_name in ("paper.pdf", "solutions.pdf"):
                    pages = PdfReader(dest / pdf_name).pages
                    full_text = "\n".join(page.extract_text() or "" for page in pages)
                    self.assertNotIn("$", full_text, f"{subject}/{pdf_name} leaked raw '$'")
                for md_name in ("paper.md", "solutions.md"):
                    self.assertNotIn("$", (dest / md_name).read_text(encoding="utf-8"))
                # Verify every choice question in paper.pdf has at most one empty answer bracket (never duplicated).
                paper_compact = "".join(
                    "".join((page.extract_text() or "").split()) for page in PdfReader(dest / "paper.pdf").pages
                )
                offsets = []
                cursor = 0
                for ref in manifest["references"]:
                    token = "".join(ref["badge"].split())
                    pos = paper_compact.find(token, cursor)
                    self.assertGreaterEqual(pos, 0, f"missing badge {ref['badge']}")
                    offsets.append(pos)
                    cursor = pos + len(token)
                rows, _ = select(ROOT, subject, topic=topic, preset="standard-topic")
                for row, start, stop in zip(rows, offsets, [*offsets[1:], len(paper_compact)]):
                    if row["kind"] in ("single_choice", "multiple_choice"):
                        chunk = paper_compact[start:stop]
                        self.assertEqual(
                            len(empty_bracket.findall(chunk)),
                            1,
                            f"{subject} {row['id']} choice stem duplicated brackets: {chunk[:120]}",
                        )
                paper_md = (dest / "paper.md").read_text(encoding="utf-8")
                if subject == "chemistry":
                    self.assertIn("已知：RCHO图4图6图5图7", paper_md)
                    self.assertNotIn("\n图1\n", paper_md)
                    self.assertNotIn("\n图2\n", paper_md)
                if subject == "biology":
                    for broken in ("微\n卫星DNA", "同\n一位置", "即\n可"):
                        self.assertNotIn(broken, paper_md)

    def test_archive_math_choice_prompt_placeholders_and_badges(self):
        samples = (
            r"C$_{5}$H$_{10}$O$_{3}$",
            r"CH$_{2}$=CHC(CH$_{2}$Cl)=CH$_{2}$",
            r"$C_{10}H_{19}NO_{2}$",
            r"$A_{1}$",
            r"2B\pi r$^{2}$",
            r"2Bπr$^{2}$",
            r"$\overset{K_{2}CO_{3}}{\rightarrow}$",
            r"$\xrightarrow{K_{2}CO_{3}}$",
            r"0.1mol•L$^{﹣}$$^{1}$",
            r"m$_{线}$和$x_{盘1}=x_{球1}$",
            r"$Co^{2 +}、Co^{3 +}$",
            "$100 + 10 =\n130.0$",
        )
        for sample in samples:
            converted = practice_workbook.archive_math_text(sample)
            self.assertNotIn("$", converted, sample)
            for match in re.finditer(r"\\\((.*?)\\\)", converted, re.S):
                inner = match.group(1)
                if student_pdf._BARE_SCRIPT.match(inner):
                    continue
                student_pdf.formula_raster(student_pdf.normalise_tex(inner, typeset=True))

        cp = editorial_rules.choice_prompt
        for stem in (
            "分析可知（　　）\n图1\n图2",
            "下列说法正确的是（）\n图1 (a)\n图2",
            "下列叙述错误的是(   )\n附注：见下表",
        ):
            once = cp(stem)
            self.assertEqual(once.count("（　　）"), 1)
            self.assertEqual(cp(once), once)

        cleaned = practice_workbook._strip_figure_placeholders(
            "某实验如图1所示。\n图1\n图1 (a)\n图2.\n图1图2\n已知：RCHO图4图6图5图7\n图3图4C$_{5}$H$_{9}$NO（A）",
            ["图1", "图2", "图3", "图4", "图5", "图6", "图7"],
        )
        self.assertEqual(cleaned, "某实验如图1所示。\n已知：RCHO图4图6图5图7\n图3图4C$_{5}$H$_{9}$NO（A）")

        self.assertEqual(
            badge({"year": 2025, "paper_title": "河南省2025年普通高中学业水平选择性考试 物理", "number": 5}),
            "【2025·河南物理·第5题】",
        )
        self.assertEqual(
            badge({"year": 2026, "paper_title": "河南省2026年普通高中学业水平选择性考试 化学", "number": 7}),
            "【2026·河南化学·第7题】",
        )
        self.assertEqual(
            badge({"year": 2022, "paper_title": "2022年上海市高考物理试卷", "number": 15}),
            "【2022·上海物理·第15题】",
        )

    def test_captioned_figures_keep_together_across_page_breaks(self):
        img_dir = self.output / "keep-together-figs"
        img_dir.mkdir(exist_ok=True)
        imgs = []
        for idx in range(1, 7):
            p = img_dir / f"fig{idx}.png"
            PILImage.new("RGB", (340, 155), (40 * idx % 255, 80, 140)).save(p, format="PNG")
            imgs.append(p)

        def assert_captions_stay_with_images(pdf_path, prefix, total):
            reader = PdfReader(pdf_path)
            self.assertGreaterEqual(len(reader.pages), 2, f"{pdf_path.name} did not span multiple pages")
            seen_captions = 0
            for page_no, page in enumerate(reader.pages, 1):
                caps = re.findall(rf"{re.escape(prefix)}\d+·锚点", page.extract_text() or "")
                fig_count = sum(1 for im in page.images if im.image.size == (340, 155))
                seen_captions += len(caps)
                self.assertEqual(
                    len(caps),
                    fig_count,
                    f"{pdf_path.name} page {page_no} split caption/image: caps={caps}, figures={fig_count}",
                )
            self.assertEqual(seen_captions, total)

        # 1. archive_figures + archive_figure_captions
        archive_paper = {
            "title": "归档题图跨页防分离回归",
            "subject": "chemistry",
            "layout": "science",
            "layout_mode": "exam",
            "total_points": 12,
            "minutes": 30,
            "questions": [{
                "order": 1, "number": 1, "id": "q1", "kind": "constructed_response", "points": 12,
                "stem": "根据下列图示完成作答。\n" + ("说明文字用于将图注推至页底边界。" * 18),
                "options": {}, "parts": [],
                "archive_figures": imgs,
                "archive_figure_captions": [f"图{i}·锚点" for i in range(1, 7)],
                "solution_paragraphs": ["参考答案：略"],
                "solution_figures": [{"path": str(imgs[i - 1]), "caption": f"解图{i}·锚点"} for i in range(1, 7)],
            }],
        }
        paper_pdf = self.output / "keep-archive-paper.pdf"
        solutions_pdf = self.output / "keep-archive-solutions.pdf"
        student_pdf.render(archive_paper, paper_pdf)
        student_pdf.render(archive_paper, solutions_pdf, solutions=True)
        assert_captions_stay_with_images(paper_pdf, "图", 6)
        # 2. solution_figures with captions
        assert_captions_stay_with_images(solutions_pdf, "解图", 6)

        # 3. Shared material figures with captions
        material_paper = {
            "title": "共享材料图跨页防分离回归",
            "subject": "geography",
            "layout": "humanities",
            "layout_mode": "exam",
            "total_points": 10,
            "minutes": 30,
            "materials": {
                "mat1": {
                    "title": "材料一",
                    "text": "材料背景正文。" * 45,
                    "figure": str(imgs[0]),
                    "extra_figures": [str(p) for p in imgs[1:]],
                    "figure_captions": [f"材图{i}·锚点" for i in range(1, 7)],
                },
            },
            "questions": [{
                "order": 1, "number": 1, "id": "q1", "kind": "constructed_response", "points": 10,
                "material": "mat1", "stem": "结合材料回答问题。", "options": {}, "parts": [],
                "solution_paragraphs": ["参考答案：略"],
            }],
        }
        mat_pdf = self.output / "keep-material-paper.pdf"
        student_pdf.render(material_paper, mat_pdf)
        assert_captions_stay_with_images(mat_pdf, "材图", 6)


if __name__ == "__main__":
    unittest.main()

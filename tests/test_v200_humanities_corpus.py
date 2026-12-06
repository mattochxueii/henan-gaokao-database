import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import bootstrap  # noqa: E402, F401
from analysis_db import fingerprint
from core import paper_intake, practice_measurements, practice_workbook, topic_assembly
from core.editorial_rules import GEOGRAPHY_DRAWING_PROMPT, humanities_response
from core.science_intake import _validate_combo_options
from core.syllabus_tagging import HUMANITIES_TOPICS, metadata
from gaokao import digest, read_json
from subjects import HUMANITIES, SUBJECTS


class HumanitiesCorpusTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(TemporaryDirectory()))
        self.home = self.temp / "home"
        self.home.mkdir()
        self.enterContext(patch.dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)))
        os.environ.pop("GAOKAO_AUDIT_KEY", None)

    def test_verified_corpus_registration_and_summary(self):
        summary = read_json(ROOT / "data/archive/humanities-summary.json")
        directory = ROOT / "data/national/exam-uses/first-humanities.json"
        registration = read_json(directory)
        records = {row["paper_id"]: row for row in registration["exam_uses"]}
        sources = {row["id"]: row for row in registration["entities"]["Source"]}
        exclusions = [row["note"] for row in summary["source_checks"]]
        self.assertTrue(any("2025 河南历史整卷拒收" in note and "第4题" in note for note in exclusions))
        self.assertEqual(len(records), 12)
        self.assertEqual(len(sources), len(records))
        self.assertEqual(Counter(row["tier"] for row in summary["papers"]), {"core": 12, "archive": 7})
        self.assertEqual(sum(row["questions"] for row in summary["papers"]), 352)
        science = read_json(ROOT / "data/archive/science-summary.json")
        self.assertEqual([row["region"] for row in summary["by_region"]],
                         [row["region"] for row in science["by_province"]])
        indexed = {row["paper_id"]: row for row in summary["papers"]}
        seen, core = set(), set()
        for subject in HUMANITIES:
            for path, paper in paper_intake.documents(ROOT, subject, include_archive=True):
                with self.subTest(paper=paper["id"]):
                    recorded = indexed[paper["id"]]
                    seen.add(paper["id"])
                    self.assertEqual(paper["regions"], recorded["regions"])
                    self.assertEqual(len(paper["questions"]), recorded["questions"])
                    self.assertEqual([q["number"] for q in paper["questions"]], list(range(1, paper["question_count"] + 1)))
                    self.assertEqual(paper["content_sha256"], fingerprint(paper["questions"]))
                    self.assertEqual(recorded["practice_eligible"], sum(
                        q["usable_for_practice"] and q["syllabus_status"] == "active" for q in paper["questions"]))
                    files = paper["source"]["files"]
                    self.assertIn(paper["source"]["sha256"], [f["sha256"] for f in files])
                    self.assertTrue(files)
                    for f in files:
                        self.assertRegex(f["url"], r"^https://")
                        self.assertRegex(f["sha256"], r"^[0-9a-f]{64}$")
                    if recorded["tier"] == "core":
                        core.add(paper["id"])
                        row = records[paper["id"]]
                        self.assertEqual(row["regions"], paper["regions"])
                        self.assertEqual(row["series_id"], paper["series_id"])
                        self.assertEqual(files, sources[row["evidence"][0]]["files"])
                        for section in row["structure"]["source_details"]:
                            selected = [paper["questions"][n - 1] for n in section["numbers"]]
                            self.assertEqual([q["points"] for q in selected], section["individual_points"])
                            self.assertTrue(all(q["kind"] == section["kind"] for q in selected))
                    asset_groups = [*paper["questions"], *paper.get("passages", {}).values()]
                    for item in asset_groups:
                        for asset in item.get("asset_refs", []) + item.get("solution_asset_refs", []):
                            png = path.parent / asset["path"]
                            self.assertEqual(png.suffix, ".png")
                            self.assertLessEqual(png.stat().st_size, 2_000_000)
                            self.assertEqual(digest(png), asset["sha256"])
                    for q in paper["questions"]:
                        self.assertTrue(q["stem"].strip() and q["answer"] and q["position"])
                        self.assertNotIn("$", str(q))
                        self.assertEqual(q["version_sha256"], fingerprint({k: v for k, v in q.items() if k != "version_sha256"}))
                        if q.get("missing_points"):
                            self.assertIsNone(q["points"])
                            self.assertFalse(q["usable_for_practice"])
        self.assertEqual(seen, set(indexed))
        self.assertEqual(core, set(records))

    def test_corpus_explanations_and_answer_part_labels(self):
        options = re.compile(r"(?s)(?<![A-Za-z0-9])A[.．]\s*.+?B[.．]\s*.+?C[.．]\s*.+?D[.．]\s*\S")
        for subject in HUMANITIES:
            for _, paper in paper_intake.documents(ROOT, subject, include_archive=True):
                for question in paper["questions"]:
                    with self.subTest(paper=paper["id"], number=question["number"]):
                        for field in ("stem", "answer", "explanation"):
                            self.assertNotIn("【答案】", question[field], field)
                        self.assertNotRegex(question["explanation"], options)
                        parts = question["parts"]
                        if question["kind"] == "constructed_response" and len(parts) >= 2:
                            labels = {int(n) for n in re.findall(r"[（(]\s*(\d+)\s*[）)]", question["answer"])}
                            self.assertTrue(set(range(1, len(parts) + 1)) <= labels, labels)

    def test_drawing_space_when_source_points_are_missing(self):
        beijing = read_json(ROOT / "data/papers/geography/2025-cn-bj-geography-selective.json")
        question = next(q for q in beijing["questions"] if q["number"] == 16)
        self.assertIsNone(question["points"])
        spaces = practice_measurements.required_spaces("geography", question, 1)
        self.assertEqual(len(spaces), 3)
        self.assertEqual(spaces[2], ("blank", 5.5, 0))

    def test_nine_current_dna_profiles(self):
        self.assertEqual(len(SUBJECTS), 9)
        for subject in SUBJECTS:
            with self.subTest(subject=subject):
                profile = read_json(ROOT / "data/dna" / f"{subject}.json")
                self.assertEqual(profile["subject"], subject)
                self.assertTrue(profile.get("positions") or profile.get("profiles_by_series"))
                if subject in HUMANITIES:
                    self.assertGreaterEqual(len(paper_intake.documents(ROOT, subject)), 2)
                    current = json.loads(json.dumps(paper_intake.dna(ROOT, subject, tracked_only=True)))
                    self.assertEqual(profile, current)

    def test_authoring_context_respects_documented_regions(self):
        regions = {"politics": ("河南", "河北", "湖北", "黑龙江", "吉林", "辽宁", "内蒙古", "北京"),
                   "history": ("黑龙江", "吉林", "辽宁", "内蒙古", "北京"),
                   "geography": ("河南", "湖北", "黑龙江", "吉林", "辽宁", "内蒙古", "北京")}
        for subject, covered in regions.items():
            for region in covered:
                with self.subTest(subject=subject, region=region):
                    result = practice_workbook.authoring_context(ROOT, subject, region=region, limit=2)
                    self.assertTrue(result["references"])
            for region in ("青海", "西藏"):
                with self.subTest(subject=subject, region=region), self.assertRaisesRegex(ValueError, "禁止回退套用河南卷"):
                    practice_workbook.authoring_context(ROOT, subject, region=region)
        with self.assertRaisesRegex(ValueError, "禁止回退套用河南卷"):
            practice_workbook.authoring_context(ROOT, "history", region="河南")

    def test_weighted_humanities_topics_and_syllabus_edges(self):
        examples = (
            ("politics", "逻辑与思维", "判断这是联言判断还是选言判断", "政府制定政策加强基层治理"),
            ("history", "历史论述与史料实证", "自拟论题，写一则短文加以阐述", "工业革命后英国经济迅速发展"),
            ("geography", "地理图表与剖面分析", "绘制旱情监测系统结构框图", "当地工业产业集聚"),
        )
        self.assertEqual({subject: len(topics) for subject, topics in HUMANITIES_TOPICS.items()},
                         {"politics": 7, "history": 9, "geography": 7})
        for subject, topic, stem, passage in examples:
            q = dict(stem=stem, passage_text=passage, year=2025, number=1, kind="constructed_response")
            self.assertEqual(metadata(subject, q)["primary_topic"], topic)
        status_cases = (
            ("history", 2025, "统编教材选择性必修1所列的地方行政制度", "active"),
            ("geography", 2025, "分析环境保护措施对地区发展的影响", "active"),
            ("geography", 2022, "【地理—环境保护】简述措施", "legacy_elective"),
            ("politics", 2025, "环保部门推动保护工作，党史资料记载我国已全面建成小康社会", "active"),
            ("politics", 2025, "环境保护部门开展工作，分析合同法废止与民法典编纂的历史", "active"),
            ("politics", 2025, "用《生活与哲学》知识说明发展规律", "policy_outdated"),
            ("politics", 2020, "联系实际说明宏观调控和财政政策", "policy_outdated"),
            ("politics", 2020, "用唯物论说明物质与意识的关系", "active"),
        )
        for subject, year, stem, expected in status_cases:
            q = dict(stem=stem, year=year, number=1, kind="constructed_response")
            self.assertEqual(metadata(subject, q)["syllabus_status"], expected, stem)
        tagged = dict(stem="根据材料分析理由", number=15, year=2023,
                      kind="constructed_response", optional_groups=[{"numbers": [15, 16, 17], "choose": 1}])
        self.assertEqual(metadata("history", tagged)["syllabus_status"], "legacy_elective")

    def test_archive_electives_and_material_answer_conflict(self):
        for subject, expected in (("history", [15, 16, 17]), ("geography", [14, 15])):
            for year in (2022, 2023):
                rows = paper_intake.research(ROOT, subject, paper_id=f"{year}-cn-national-b-{subject}",
                                             include_archive=True, limit=None)
                self.assertEqual([q["number"] for q in rows if q["syllabus_status"] == "legacy_elective"], expected)
        rows = paper_intake.research(ROOT, "politics", paper_id="2023-cn-national-b-politics", include_archive=True, limit=None)
        self.assertEqual([q["number"] for q in rows if q["syllabus_status"] == "policy_outdated"], [14, 15])
        rows = paper_intake.research(ROOT, "politics", paper_id="2025-cn-hlj-jl-ln-nmg-politics-selective",
                                     include_incomplete=True, limit=None)
        self.assertEqual([q["number"] for q in rows if not q["usable_for_practice"]], [10])
        self.assertEqual(rows[10]["answer"], "A")

    def test_permutations_figure_panels_and_drawing_prompts(self):
        joint = read_json(ROOT / "data/papers/geography/2025-cn-hlj-jl-ln-nmg-geography-selective.json")
        q = joint["questions"][14]
        self.assertEqual(q["options"]["A"], "①③②④")
        _validate_combo_options(q["stem"], q["options"])
        _validate_combo_options("按时间排序", q["options"], q["stem"])
        with self.assertRaisesRegex(ValueError, "升序"):
            _validate_combo_options("①②③④", {"A": "②①", "B": "①③", "C": "②④", "D": "③④"})
        with self.assertRaisesRegex(ValueError, "重复"):
            _validate_combo_options("①②③④", {**q["options"], "C": q["options"]["A"]})
        beijing = read_json(ROOT / "data/papers/geography/2025-cn-bj-geography-selective.json")
        drawing = beijing["questions"][15]["parts"][2]
        self.assertEqual(drawing["response_area"], "drawing")
        self.assertTrue(GEOGRAPHY_DRAWING_PROMPT.search(drawing["text"]))
        self.assertTrue(beijing["questions"][15]["solution_asset_refs"])
        self.assertIn("气温较低，降水较多", beijing["questions"][17]["answer"])
        for text in ("下图为同学手绘的金银花名片", "借助人工智能绘制国家作物种质资源普查示意图",
                     "科研人员将地层界线绘制在地形图上", "在图中绘制的曲线反映海温变化"):
            self.assertEqual(humanities_response("geography", text)[0], "lined")
        self.assertEqual(humanities_response("geography", "画出示意图", response_area="lined")[0], "lined")

    def test_topic_workbooks_render_and_measure(self):
        specs = (
            ("politics", "哲学与文化", 2021, "policy_outdated"),
            ("history", "制度与治理", 2015, "legacy_elective"),
            ("geography", "产业区位与交通", 2015, "legacy_elective"),
        )
        for subject, topic, start, excluded in specs:
            with self.subTest(subject=subject):
                output = self.temp / subject
                rows, audit = topic_assembly.select(ROOT, subject, topic=topic, year_from=start, year_to=2026,
                                                    preset="standard-topic")
                clusters = defaultdict(list)
                for i, q in enumerate(rows):
                    if passage := q.get("passage"):
                        clusters[(q["kind"], q["paper_id"], passage)].append(i)
                for positions in clusters.values():
                    self.assertEqual(positions, list(range(positions[0], positions[-1] + 1)))
                if subject == "geography":
                    self.assertTrue(any(len(positions) > 1 for positions in clusters.values()))
                self.assertIn(excluded, {q["status"] for q in audit["filtered_out_of_syllabus"]})
                receipt = practice_workbook.render_archive(ROOT, subject, rows, output, title=topic, minutes=None,
                                                           selection_audit=audit)
                refs = receipt["references"]
                self.assertEqual(len(refs), 13)
                self.assertEqual(len({r["content_fingerprint"] for r in refs}), 13)
                self.assertEqual({r["syllabus_status"] for r in refs}, {"active"})
                self.assertGreater(len({r["year"] for r in refs}), 1)
                self.assertGreater(len({r["paper_id"] for r in refs}), 1)
                self.assertEqual(receipt["practice_findings"], [])
                pages = PdfReader(output / "paper.pdf").pages
                text = "".join("".join(page.extract_text().split()) for page in pages)
                for name in ("paper", "solutions"):
                    self.assertNotIn("$", (output / f"{name}.md").read_text(encoding="utf-8"))
                    self.assertNotIn("$", "".join(p.extract_text() for p in PdfReader(output / f"{name}.pdf").pages))
                for i, (q, ref) in enumerate(zip(rows, refs)):
                    badge = ref["badge"]
                    self.assertRegex(badge, r"^【\d{4}·[^·]{1,16}·第\d+题】$")
                    body = text.split(badge, 1)[1]
                    if i + 1 < len(refs):
                        body = body.split(refs[i+1]["badge"], 1)[0]
                    if q["kind"] == "single_choice":
                        self.assertEqual(len(re.findall(r"[（(][）)]", body)), 1, ref["id"])
                self.assertTrue(any(page.images for page in pages))
                if subject == "geography":
                    captions = {asset["caption"] for q in rows for asset in
                                (q.get("passage_meta") or {}).get("asset_refs", []) if asset.get("caption")}
                    self.assertTrue(captions)
                    for caption in captions:
                        self.assertTrue(any(page.images and "".join(caption.split()) in
                                            "".join(page.extract_text().split()) for page in pages), caption)

    def test_explicit_part_space_and_font_key_isolation(self):
        self.assertNotIn("GAOKAO_AUDIT_KEY", os.environ)
        self.assertEqual(Path(os.environ["HOME"]), self.home)
        self.assertEqual(Path(os.environ["USERPROFILE"]), self.home)
        question = {"kind": "constructed_response", "points": 12, "parts": [
            {"text": "描述主要特征。", "points": 8},
            {"text": "在图中标出位置。", "points": 4, "response_area": "drawing"},
        ]}
        self.assertEqual(practice_measurements.required_spaces("geography", question, 1),
                         [("lined", 3.5, 5), ("blank", 5.5, 0)])

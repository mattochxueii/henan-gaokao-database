"""Phase 2B regressions using published records and disposable output paths."""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from core import catalog, exam_policy, language_workflow, paper_intake, practice_workbook
from core.science_intake import validate_plain_question
from core.syllabus_tagging import metadata
from core.topic_assembly import select
from gaokao import read_json
from gaokao_platform import main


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


if __name__ == "__main__":
    unittest.main()

"""Phase 2A integration checks with disposable stores and original-paper fixtures."""
from contextlib import closing, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from pypdf import PdfReader
from audit_core_papers import audit
from check_release_hygiene import scan
from core import catalog, national_ops, paper_intake as store, practice_measurements, quality_audit
from core.practice_workbook import authoring_context
from core.syllabus_tagging import content_fingerprint, metadata
from core.topic_assembly import balanced, select
from gaokao import read_json
from gaokao_platform import main


def document(subject, year, name, stems, kind="constructed_response"):
    qs = [{"number": i, "points": 8, "stem": s, "kind": kind, "answer": "A" if kind.endswith("choice") else "略解",
           "position": f"第{i}题", "topic": "练习", "explanation": "依据材料作答。",
           "options": dict(zip("ABCD", "甲乙丙丁")) if kind.endswith("choice") else {}} for i, s in enumerate(stems, 1)]
    return {"id": name, "subject": subject, "year": year, "title": f"{year}年测试卷", "series_id": "test-series",
            "regions": ["北京"], "points": 8 * len(qs), "exam_kind": "official_exam", "question_count": len(qs),
            "source": {"title": "临时测试来源", "url": "https://example.invalid/test", "sha256": "a"*64},
            "written_only": True, "questions": qs}


class ArchiveAssemblyTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.enterContext(patch.dict("os.environ", {"GIT_CONFIG_COUNT": "0", "GAOKAO_AUDIT_KEY": str(self.root / "test-signing-key")}))

    def test_core_profiles_context_quality_and_audit_are_isolated(self):
        shutil.copytree(ROOT / "data", self.root / "data", ignore=shutil.ignore_patterns("archive"))
        def snapshot():
            return (authoring_context(self.root, "math", topic="数列"), store.dna(self.root, "math"),
                    quality_audit.position_reference(self.root, "math"), audit(self.root, True),
                    (self.root / "data/dna/math.json").read_bytes())
        before = snapshot()
        store.ingest(self.root, document("math", 2010, "old-dna", ["数列的通项公式是什么？"]), archive=True)
        self.assertEqual(before, snapshot())
        self.assertEqual(len(store.documents(self.root, "math", include_archive=True)), 24)

    def test_cutoff_duplicate_paper_and_missing_figure(self):
        q = document("math", 2009, "old-test", ["根据所示题图作答。"])
        q["questions"][0]["requires_figure"] = True
        with self.assertRaisesRegex(ValueError, "基准线"):
            store.ingest(self.root, q, archive=True)
        store.ingest(self.root, q, archive=True, allow_pre_cutoff=True)
        with self.assertRaisesRegex(ValueError, "已导入"):
            store.ingest(self.root, q, track=True)
        row, = store.research(self.root, "math", include_archive=True, include_incomplete=True)
        self.assertTrue(row["missing_figure"])
        self.assertFalse(row["usable_for_practice"])
        self.assertFalse(store.research(self.root, "math"))
        self.assertEqual(national_ops.coverage(self.root, subject="math", include_archive=True)["by_subject"]["math"]["papers"], 1)

    def test_removed_topics_are_explicit_and_opt_in(self):
        old = ["根据侧视图求体积", "程序框图输出什么", "求线性规划目标函数的最大值",
               "求极坐标与参数方程", "不等式选讲：解绝对值不等式", r"求 \(\int_0^1 x dx\)"]
        store.ingest(self.root, document("math", 2012, "old-topics", old + ["求数列通项公式"]), archive=True)
        rows, audit_log = select(self.root, "math", limit=10)
        self.assertEqual([r["number"] for r in rows], [7])
        self.assertEqual(audit_log["filtered_out_of_syllabus_count"], 6)
        rows, _ = select(self.root, "math", limit=10, include_out_of_syllabus=True)
        self.assertEqual(sum(q["syllabus_status"] == "out_of_current_syllabus" and bool(q["syllabus_reason"])
                             for q in rows), 6)
        conic = {"number": 20, "kind": "constructed_response", "stem": "椭圆上三线段成等差数列，求椭圆的离心率。"}
        self.assertEqual(metadata("math", conic)["primary_topic"], "圆锥曲线")
        conditional = {"number": 5, "kind": "single_choice", "stem": "设数列为等比数列，公比大于1是该数列递增的",
                       "options": {"A": "充分不必要条件", "B": "必要不充分条件", "C": "充要条件", "D": "既不充分也不必要条件"}}
        tags = metadata("math", conditional)
        self.assertEqual(tags["primary_topic"], "集合与逻辑")
        self.assertIn("数列", tags["knowledge_tags"])
        original = read_json(ROOT / store.ARCHIVE / "math/2010-archive-math-syllabus-paper-1-science.json")
        last = original["questions"][-1]
        self.assertEqual((last["original_number"], last["kind"], last["syllabus_status"]),
                         ("22", "constructed_response", "active"))
        self.assertIn("选考", last["section_review"]["tex_heading"])

    def test_fingerprints_options_preference_and_no_deduplicate(self):
        a = document("math", 2017, "test-arts", ["1. 已知数列，求和。"], "single_choice")
        b = document("math", 2018, "test-science", [r"第1题 已知数列 \quad 求和！"], "single_choice")
        for doc, track in [(a,"文"), (b,"理")]:
            doc["title"] += f"（{track}）"
            store.ingest(self.root, doc, archive=True)
        rows, report = select(self.root, "math", topic="数列")
        self.assertEqual([r["paper_id"] for r in rows], ["test-science"])
        self.assertEqual(report["deduplicated_count"], 1)
        rows, _ = select(self.root, "math", deduplicate=False)
        self.assertEqual(len(rows), 2)
        self.assertEqual(len({r["content_fingerprint"] for r in rows}), 1)
        self.assertNotEqual(content_fingerprint(rows[0]), content_fingerprint({**rows[0], "options": {"A": "不同"}}))
        for expr in ("x+1", "x-1", "1.2", "12"):
            self.assertEqual(len(content_fingerprint({"stem": expr})),64)
        self.assertNotEqual(content_fingerprint({"stem": "1.2"}), content_fingerprint({"stem": "12"}))

    def test_nine_subject_cli_source_badges_sections_and_vectors(self):
        for subject, year in store.ERA_CUTOFFS.items():
            with self.subTest(subject=subject):
                source = document(subject, year, f"old-{subject}", ["判断命题是否成立。"], "single_choice")
                other = document(subject, year+1, f"next-{subject}", ["请依据材料说明理由。"])
                if subject == "geography":
                    other["questions"][0]["response_area"] = "drawing"
                if subject == "physics":
                    other["questions"][0]["response_area"] = "calculation"
                fill = document(subject, year+1, f"fill-{subject}", ["在横线上填写答案 ____________。"], "fill_in")
                fill["title"] = f"{year+1}年填空测试卷"
                for doc in (source, fill, other):
                    store.ingest(self.root, doc, archive=True)
                out = self.root / subject
                with redirect_stdout(StringIO()):
                    self.assertEqual(main(["--root", str(self.root), "topic-paper", subject, str(out),
                                           "--topic","练习", "--year-from",str(year), "--year-to",str(year+1),
                                           "--region","北京", "--series","test-series",
                                           "--mix","single_choice:1,fill_in:1,constructed_response:1"]), 0)
                manifest = read_json(out / "manifest.json")
                self.assertEqual([r["year"] for r in manifest["references"]], [year, year+1, year+1])
                for filename in ("paper.pdf", "solutions.pdf"):
                    text = "".join("".join(p.extract_text().split()) for p in PdfReader(out / filename).pages)
                    for ref in manifest["references"]:
                        self.assertIn(ref["badge"], text)
                    self.assertIn("一、单项选择题",text)
                qs = [dict(source["questions"][0], number=1, section="single_choice"),
                      dict(fill["questions"][0], number=2, section="fill_in"),
                      dict(other["questions"][0], number=3, section="constructed_response")]
                self.assertEqual(list(practice_measurements.findings(subject, {"questions": qs}, out/"paper.pdf")), [])

    def test_index_query_mix_difficulty_and_years(self):
        shutil.copytree(ROOT/"data/national/multisubject", self.root/"data/national/multisubject")
        for y, band in [(2011, "advanced"), (2014, "foundation"), (2019, "intermediate")]:
            doc = document("math", y, f"test-{y}", [f"{y}年数列练习题"], "single_choice")
            doc["questions"][0]["difficulty_band"] = band
            store.ingest(self.root, doc, archive=True)
        index = self.root / "view.sqlite"
        catalog.rebuild(self.root, index)
        years = balanced([[{"year": y}] for y in range(2010, 2027)])
        self.assertEqual([g[0]["year"] for g in years[:3]], [2010, 2026, 2018])
        filters = dict(topic="数列", mix="single_choice:3")
        rows, log = select(self.root, "math", **filters)
        indexed, _ = select(self.root, "math", **filters, index=index)
        self.assertEqual([q["id"] for q in rows], [q["id"] for q in indexed])
        self.assertEqual([q["difficulty_band"] for q in rows], ["foundation", "intermediate", "advanced"])
        with closing(sqlite3.connect(index)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM question WHERE archive_tier='archive'").fetchone()[0],3)
            self.assertIn("question_fingerprint",{r[1] for r in db.execute("pragma index_list(question)")})
        with self.assertRaisesRegex(ValueError, "样本不足"):
            select(self.root, "math", year_from=2014, **filters)

    def test_hygiene_incremental_includes_intermediate_and_staged_blobs(self):
        def git(*args):
            return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                                            *args], cwd=self.root)
        git("init", "-q")
        (self.root/"clean").write_text("clean",encoding="utf8")
        git("add", "."); git("commit", "-qm", "base")
        base = git("rev-parse", "HEAD").decode().strip()
        self.assertTrue(scan(self.root, base)["pass"])
        token = "ghp_" + "x"*40
        (self.root/"intermediate").write_text(token,encoding="utf8")
        git("add", "."); git("commit", "-qm", "intermediate")
        git("rm", "intermediate"); git("commit", "-qm", "remove")
        (self.root/"staged").write_text(token + "y",encoding="utf8")
        git("add","staged")
        (self.root/"staged").write_text("clean",encoding="utf8")
        (self.root/"untracked").write_text(token,encoding="utf8")
        report = scan(self.root, base)
        self.assertEqual(sum(x["location"].startswith("history:") for x in report["findings"]),2)
        self.assertIn("untracked", [x["location"] for x in report["findings"]])


if __name__ == "__main__":
    unittest.main()

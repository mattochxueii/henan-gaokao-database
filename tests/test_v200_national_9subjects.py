"""Phase 1 tests for v2.0.0: 31 provinces x 9 subjects national engine and data foundation."""
import io
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image as PILImage
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from analysis_db import fingerprint  # noqa: E402
from audit_core_papers import audit as audit_papers  # noqa: E402
from core import (  # noqa: E402
    batch_planner,
    catalog,
    editorial_rules,
    exam_policy,
    exam_qa,
    expert_audit,
    language_workflow,
    marking_standards,
    national_ops,
    paper_intake,
    practice_measurements,
    practice_workbook,
    release_checks,
    review_board,
    review_probe,
    science_workflow,
)
from gaokao import digest, read_json, read_lines  # noqa: E402
from gaokao_platform import main as cli_main  # noqa: E402
from storage import atomic_json  # noqa: E402
from subjects import CORE, HUMANITIES, SCIENCES, SELECTIVES, SUBJECT_GROUPS, SUBJECTS  # noqa: E402


def _make_png(path: Path, color=(20, 40, 120)):
    path.parent.mkdir(parents=True, exist_ok=True)
    im = PILImage.new("RGB", (240, 120), "white")
    for x in range(40, 200):
        for y in range(30, 90):
            if x in (40, 199) or y in (30, 89) or abs(x - 2 * y) <= 1:
                im.putpixel((x, y), color)
    im.save(path, format="PNG")
    return digest(path)


def _run_cli(argv):
    buf = io.StringIO()
    err = io.StringIO()
    old_out, old_err = sys.stdout, sys.stderr
    try:
        sys.stdout, sys.stderr = buf, err
        code = cli_main(argv)
    finally:
        sys.stdout, sys.stderr = old_out, old_err
    return code, buf.getvalue(), err.getvalue()


def _init_temp_workspace(tmp_root: Path):
    """Copy minimal metadata (catalog, policy, blueprints, qa rules) into an isolated temp root."""
    shutil.copytree(ROOT / "data/national/catalog", tmp_root / "data/national/catalog")
    shutil.copytree(ROOT / "data/national/multisubject", tmp_root / "data/national/multisubject")
    (tmp_root / "data/national/exam-uses").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "data/exam-policy.json", tmp_root / "data/exam-policy.json")
    shutil.copyfile(ROOT / "data/language-blueprints.json", tmp_root / "data/language-blueprints.json")
    shutil.copytree(ROOT / "data/qa", tmp_root / "data/qa")
    if (ROOT / "data/classical").is_dir():
        shutil.copytree(ROOT / "data/classical", tmp_root / "data/classical")
    (tmp_root / "data/dna").mkdir(parents=True, exist_ok=True)


def _selective_structure(choice_count, choice_pts, nonchoice_pts):
    sections = [
        {"kind": "single_choice", "count": choice_count, "points": choice_count * choice_pts},
        {"kind": "constructed_response", "count": len(nonchoice_pts), "points": sum(nonchoice_pts)},
    ]
    source_details = [
        {"kind": "single_choice", "count": choice_count, "points_each": choice_pts},
        {"kind": "constructed_response", "count": len(nonchoice_pts), "individual_points": list(nonchoice_pts)},
    ]
    return {
        "question_count": choice_count + len(nonchoice_pts),
        "points": choice_count * choice_pts + sum(nonchoice_pts),
        "sections": sections,
        "source_details": source_details,
    }


def _plain_selective_doc(subject, year, region_list, series_id, paper_id, *,
                         choice_count=4, choice_pts=3, nonchoice_pts=(8, 10),
                         with_passage=False, with_combo=False, img_name=None):
    questions = []
    answer_cycle = ["A", "B", "C", "D"]
    for i in range(1, choice_count + 1):
        q = {
            "number": i,
            "kind": "single_choice",
            "points": choice_pts,
            "position": f"第{i}题",
            "topic": f"{subject}核心考点{i}",
            "stem": (
                f"结合材料判断下列关于{SUBJECTS[subject]}第{i}题的说法：①推进制度创新 ②强化法治保障 ③忽视生态底线 ④提升治理效能，其中正确的是"
                if (with_combo and i == 1)
                else f"在{year}年{region_list[0]}真实情境下，关于{SUBJECTS[subject]}第{i}题的分析正确的是"
            ),
            "options": (
                {"A": "①②", "B": "①③", "C": "②④", "D": "③④"}
                if (with_combo and i == 1)
                else {"A": f"选项甲{i}", "B": f"选项乙{i}", "C": f"选项丙{i}", "D": f"选项丁{i}"}
            ),
            "answer": answer_cycle[(i - 1) % 4],
            "explanation": f"第{i}题解析依据材料与课标要点得出。",
        }
        if with_passage and i in (1, 2):
            q["passage"] = "mat1"
        questions.append(q)
    for offset, pts in enumerate(nonchoice_pts, 1):
        n = choice_count + offset
        q = {
            "number": n,
            "kind": "constructed_response",
            "points": pts,
            "position": f"第{n}题",
            "topic": f"{subject}综合探究{offset}",
            "stem": f"阅读下列{SUBJECTS[subject]}资料，回答第{n}题相关问题。",
            "parts": [
                {"label": "（1）", "text": f"结合材料概括第{n}题核心要素。", "points": pts // 2},
                {"label": "（2）", "text": f"结合所学分析第{n}题形成机制。", "points": pts - pts // 2},
            ],
            "answer": f"第{n}题参考答案要点完整。",
            "explanation": f"第{n}题综合解析。",
        }
        if img_name and offset == 1:
            q["images"] = [img_name]
        questions.append(q)
    doc = {
        "id": paper_id,
        "subject": subject,
        "year": year,
        "title": f"{year}年{'/'.join(region_list)}{SUBJECTS[subject]}选择性考试",
        "series_id": series_id,
        "regions": list(region_list),
        "exam_kind": "official_exam",
        "question_count": len(questions),
        "points": sum(q["points"] for q in questions),
        "source": {"title": f"{year}年{region_list[0]}考试院公告", "url": f"https://example.edu.cn/{paper_id}"},
        "questions": questions,
    }
    if with_passage:
        doc["passages"] = {
            "mat1": {
                "title": "共享背景材料一",
                "text": "某流域在近二十年实施生态补水与产业转型协同治理，地表径流与城乡空间格局发生明显演替。",
                **({"images": [img_name]} if img_name else {}),
            }
        }
    return doc


def _mock_board_reports(folder, subject, paper, answers):
    """Build 3 isolated reader reports satisfying review_board + review_probe."""
    pdf_sha = digest(folder / "paper.pdf")
    pages = len(PdfReader(folder / "paper.pdf").pages)
    probe = review_probe.instructions(subject, question_count=len(paper["questions"]))
    dims = {k: f"已逐项核对{k}维度，卷面结构与学科逻辑清晰一致。" for k in review_probe.DIMENSIONS}
    diff_probe = {
        "minutes": {
            "middle": {b: 40 for b in probe["blocks"]},
            "advanced": {b: 32 for b in probe["blocks"]},
        },
        "gate_items": [
            {
                "number": n,
                "reasoning": f"第{n}题具备清晰思维层级，需结合材料与学科原理分步作答。",
                "inverted_difficulty": False,
                "recalled_routine": False,
                "repeated_model": False,
            }
            for n in probe["gate_items"]
        ],
    }
    solver_items = [
        {"number": i, "answer": answers[i - 1], "reasoning": f"独立盲解第{i}题并核对条件闭环。"}
        for i in range(1, len(paper["questions"]) + 1)
    ]
    ped_items = [
        {
            "number": i,
            "reasoning": f"第{i}题紧扣考纲与题位功能。",
            "comparison": f"对照2025年真题第{i}题，难度与立意匹配。",
            "steps": ["提取材料有效信息", "关联学科核心原理"],
            "concepts": [f"{subject}主干概念{i}", "情境迁移分析"],
        }
        for i in range(1, len(paper["questions"]) + 1)
    ]
    vis_items = [
        {"number": i, "reasoning": f"第{i}题排版清晰无遮挡，作答空间完整。"}
        for i in range(1, len(paper["questions"]) + 1)
    ]
    return [
        {
            "role": "solver", "identity": "external-solver-v2", "pdf_sha256": pdf_sha,
            "items": solver_items, "findings": [], "dimensions": dims,
        },
        {
            "role": "pedagogy", "identity": "external-pedagogy-v2", "pdf_sha256": pdf_sha,
            "items": ped_items, "findings": [], "dimensions": dims, "difficulty_probe": diff_probe,
        },
        {
            "role": "visual", "identity": "external-visual-v2", "pdf_sha256": pdf_sha,
            "items": vis_items, "pages": [{"number": p, "note": f"第{p}页版式与作答区清晰。"} for p in range(1, pages + 1)],
            "findings": [], "dimensions": dims,
        },
    ]


class NationalNineSubjectsTests(unittest.TestCase):
    def test_nine_subjects_31_provinces_and_series_registry(self):
        self.assertEqual(CORE, ("chinese", "math", "english"))
        self.assertEqual(SCIENCES, ("physics", "chemistry", "biology"))
        self.assertEqual(HUMANITIES, ("politics", "history", "geography"))
        self.assertEqual(SELECTIVES, ("physics", "chemistry", "biology", "politics", "history", "geography"))
        self.assertEqual(len(SUBJECTS), 9)
        self.assertEqual(len(paper_intake.PAPER_SUBJECTS), 9)
        self.assertEqual(set(SUBJECT_GROUPS), {"core", "sciences", "humanities"})

        code, stdout, stderr = _run_cli(["subjects"])
        self.assertEqual(code, 0, stderr)
        rows = json.loads(stdout)
        self.assertEqual(len(rows), 9)
        self.assertEqual({r["id"] for r in rows}, set(SUBJECTS))
        self.assertEqual({r["group"] for r in rows}, {"core", "sciences", "humanities"})
        self.assertTrue(all(r["status"] == "active" and r["label"] == SUBJECTS[r["id"]] for r in rows))

        regions = catalog.regions_catalog(ROOT)
        self.assertEqual(len(regions), 31)
        by_id = {r["id"]: r for r in regions}
        for prov, code2 in (("北京", "bj"), ("天津", "tj"), ("上海", "sh"), ("河南", "ha"), ("山东", "sd"), ("广东", "gd"), ("浙江", "zj")):
            self.assertIn(prov, by_id)
            self.assertEqual(by_id[prov]["code"], code2)
            self.assertEqual(catalog.region_code(ROOT, prov), code2)
        self.assertEqual(len({r["code"] for r in regions}), 31)

        series_rows = list(read_lines(ROOT / "data/national/catalog/series.jsonl"))
        self.assertEqual([r["id"] for r in series_rows[:5]], [
            "cn-new-gaokao-1", "cn-new-gaokao-2", "cn-national-1-legacy", "cn-national-b", "cn-zhejiang",
        ])
        series_ids = {r["id"] for r in series_rows}
        for sid in ("cn-new-gaokao-1:core", "cn-new-gaokao-2:core", "cn-bj-independent",
                    "cn-tj-independent", "cn-sh-independent", "pattern:provincial-selective", "pattern:joint-selective"):
            self.assertIn(sid, series_ids)

    def test_extensible_exam_uses_3plus3_joint_and_conflict_detection(self):
        with TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            _init_temp_workspace(tmp_root)
            sd_struct = _selective_structure(4, 3, (8, 10))
            joint_struct = _selective_structure(4, 3, (8, 10))
            atomic_json(tmp_root / "data/national/exam-uses/shandong-physics.json", {
                "version": 1,
                "entities": {
                    "ExamSystem": [{"id": "new-3+3", "name": "新高考 3+3", "category": "ExamSystem"}],
                    "ExamSeries": [{"id": "cn-sd-physics-selective", "name": "山东物理等级考", "subject": "physics", "category": "ExamSeries"}],
                },
                "exam_uses": [
                    {
                        "subject": "physics", "year": 2025, "region": "山东",
                        "exam_system_id": "new-3+3", "series_id": "cn-sd-physics-selective",
                        "paper_id": "2025-sd-physics", "status": "historical_selective",
                        "minutes": 90, "structure": sd_struct,
                    },
                ],
            })
            atomic_json(tmp_root / "data/national/exam-uses/joint-politics.json", {
                "version": 1,
                "entities": {
                    "ExamSeries": [{"id": "cn-joint-ne-politics-selective", "name": "吉黑政治联考", "subject": "politics", "category": "ExamSeries"}],
                },
                "exam_uses": [
                    {
                        "subject": "politics", "year": 2025, "regions": ["吉林", "黑龙江"],
                        "exam_system_id": "new-3+1+2", "series_id": "cn-joint-ne-politics-selective",
                        "paper_id": "2025-joint-ne-politics", "status": "historical_selective",
                        "minutes": 75, "structure": joint_struct,
                    },
                ],
            })
            cat = catalog.catalog(tmp_root)
            self.assertIn("new-3+3", {e["id"] for e in cat["entities"]["ExamSystem"]})
            jl = catalog.use(tmp_root, "politics", "吉林", 2025)
            hlj = catalog.use(tmp_root, "politics", "黑龙江", 2025)
            self.assertEqual(len(jl), 1)
            self.assertEqual(len(hlj), 1)
            self.assertEqual(jl[0]["paper_id"], "2025-joint-ne-politics")
            self.assertEqual(hlj[0]["regions"], ["吉林", "黑龙江"])

            report = catalog.rebuild(tmp_root, tmp_root / "view.sqlite")
            self.assertTrue(report["foreign_keys_valid"])
            self.assertEqual(report["subjects"], 9)

            # Duplicate / conflicting (subject, year, region, paper_id) must fail closed.
            atomic_json(tmp_root / "data/national/exam-uses/conflict.json", {
                "version": 1,
                "exam_uses": [
                    {
                        "subject": "physics", "year": 2025, "region": "山东",
                        "exam_system_id": "new-3+3", "series_id": "cn-sd-physics-selective",
                        "paper_id": "2025-sd-physics", "status": "historical_selective",
                        "minutes": 75, "structure": sd_struct,
                    },
                ],
            })
            with self.assertRaisesRegex(ValueError, "重复或冲突"):
                catalog.catalog(tmp_root)

    def test_import_batch_dry_run_real_import_and_coverage_report(self):
        with TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            _init_temp_workspace(tmp_root)
            struct = _selective_structure(4, 3, (8, 10))
            atomic_json(tmp_root / "data/national/exam-uses/batch-test.json", {
                "version": 1,
                "entities": {
                    "ExamSystem": [{"id": "new-3+3", "name": "新高考 3+3", "category": "ExamSystem"}],
                    "ExamSeries": [
                        {"id": "cn-sd-physics-selective", "name": "山东物理", "subject": "physics", "category": "ExamSeries"},
                        {"id": "cn-joint-ne-politics-selective", "name": "吉黑政治联考", "subject": "politics", "category": "ExamSeries"},
                    ],
                },
                "exam_uses": [
                    {
                        "subject": "physics", "year": 2025, "region": "山东",
                        "exam_system_id": "new-3+3", "series_id": "cn-sd-physics-selective",
                        "paper_id": "2025-sd-physics", "status": "historical_selective",
                        "minutes": 90, "structure": struct,
                    },
                    {
                        "subject": "politics", "year": 2025, "regions": ["吉林", "黑龙江"],
                        "exam_system_id": "new-3+1+2", "series_id": "cn-joint-ne-politics-selective",
                        "paper_id": "2025-joint-ne-politics", "status": "historical_selective",
                        "minutes": 75, "structure": struct,
                    },
                    {
                        "subject": "geography", "year": 2025, "region": "山东",
                        "exam_system_id": "new-3+3", "series_id": "cn-sd-geography-selective",
                        "paper_id": "2025-sd-geography", "status": "historical_selective",
                        "minutes": 90, "structure": struct,
                    },
                ],
            })
            staging = tmp_root / "staging"
            img_dir = staging / "imgs"
            _make_png(img_dir / "diagram.png")

            ok_phys = _plain_selective_doc(
                "physics", 2025, ["山东"], "cn-sd-physics-selective", "2025-sd-physics", img_name="diagram.png"
            )
            ok_pol = _plain_selective_doc(
                "politics", 2025, ["吉林", "黑龙江"], "cn-joint-ne-politics-selective", "2025-joint-ne-politics",
                with_passage=True, with_combo=True, img_name="diagram.png"
            )
            bad_doc = _plain_selective_doc(
                "physics", 2025, ["山东"], "cn-sd-physics-selective", "2025-sd-physics-bad",
                choice_count=3, choice_pts=3, nonchoice_pts=(8, 10)
            )
            atomic_json(staging / "sd-phys.json", ok_phys)
            atomic_json(staging / "ne-pol.json", ok_pol)
            atomic_json(staging / "bad.json", bad_doc)
            manifest = staging / "manifest.json"
            atomic_json(manifest, {
                "items": [
                    {"input": "sd-phys.json", "images": "imgs"},
                    {"input": "bad.json"},
                    {"input": "ne-pol.json", "images": "imgs"},
                ]
            })

            # Dry-run: must report 2 passed / 1 failed and leave tmp_root untouched.
            code, out, err = _run_cli(["--root", str(tmp_root), "import-batch", str(manifest), "--track", "--dry-run"])
            self.assertEqual(code, 1, err)
            dry_report = json.loads(out)
            self.assertTrue(dry_report["dry_run"])
            self.assertEqual((dry_report["total"], dry_report["passed"], dry_report["failed"]), (3, 2, 1))
            self.assertFalse((tmp_root / "data/papers/physics/2025-sd-physics.json").exists())
            self.assertFalse((tmp_root / "data/papers/politics/2025-joint-ne-politics.json").exists())

            # Real import: 2 valid papers succeed despite the 1 bad item in between.
            code, out, err = _run_cli(["--root", str(tmp_root), "import-batch", str(manifest), "--track"])
            self.assertEqual(code, 1, err)
            real_report = json.loads(out)
            self.assertFalse(real_report["dry_run"])
            self.assertEqual((real_report["passed"], real_report["failed"]), (2, 1))
            self.assertTrue((tmp_root / "data/papers/physics/2025-sd-physics.json").is_file())
            self.assertTrue((tmp_root / "data/papers/politics/2025-joint-ne-politics.json").is_file())

            # Coverage audit via CLI
            code, out, err = _run_cli(["--root", str(tmp_root), "coverage"])
            self.assertEqual(code, 0, err)
            cov = json.loads(out)
            self.assertEqual(cov["summary"]["regions_total"], 31)
            self.assertEqual(cov["summary"]["subjects_total"], 9)
            self.assertEqual(cov["by_subject"]["physics"]["papers"], 1)
            self.assertEqual(cov["by_subject"]["politics"]["papers"], 1)
            self.assertEqual(cov["matrix"]["吉林"]["politics"]["papers"], 1)
            self.assertEqual(cov["matrix"]["黑龙江"]["politics"]["papers"], 1)
            self.assertEqual(cov["matrix"]["山东"]["physics"]["answer_rate"], 1.0)
            self.assertEqual(cov["matrix"]["山东"]["physics"]["figure_complete_rate"], 1.0)
            uncollected_ids = {g["paper_id"] for g in cov["gaps"]["registered_uncollected"]}
            self.assertIn("2025-sd-geography", uncollected_ids)
            self.assertNotIn("2025-sd-physics", uncollected_ids)

    def test_non_henan_national2_core_and_3plus3_selective_e2e(self):
        with TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            _init_temp_workspace(tmp_root)

            # Part A: National II Chinese (cn-new-gaokao-2) for 辽宁
            bp = read_json(tmp_root / "data/language-blueprints.json")
            bp["chinese"]["series"]["cn-new-gaokao-2"]["years"] = {}
            bp["chinese"]["series"]["cn-new-gaokao-2"]["years"]["2025"] = {
                "points": 22,
                "minutes": 150,
                "sections": [
                    {"id": "information", "title": "现代文阅读Ⅰ", "first": 1, "scores": [3, 3, 3, 3], "kinds": ["single_choice"]},
                    {"id": "language", "title": "语言文字运用", "first": 5, "scores": [4], "kinds": ["response"]},
                    {"id": "essay", "title": "写作", "first": 6, "scores": [6], "kinds": ["writing"]},
                ],
            }
            atomic_json(tmp_root / "data/language-blueprints.json", bp)
            atomic_json(tmp_root / "data/national/exam-uses/liaoning-chinese.json", {
                "version": 1,
                "exam_uses": [
                    {
                        "subject": "chinese", "year": 2025, "region": "辽宁",
                        "exam_system_id": "new-3+1+2", "series_id": "cn-new-gaokao-2",
                        "paper_id": "2025-cn2-chinese", "status": "national_subject",
                    },
                ],
            })
            ln_ch_doc = {
                "id": "2025-cn2-chinese", "subject": "chinese", "year": 2025,
                "title": "2025年新课标二卷语文", "series_id": "cn-new-gaokao-2",
                "regions": ["辽宁", "吉林"], "exam_kind": "official_exam",
                "question_count": 6, "points": 22,
                "source": {"title": "2025全国二卷语文公开稿", "url": "https://example.edu.cn/cn2-zh-2025"},
                "passages": {"p1": "现代文阅读材料一：探讨城市更新中历史街区保护与公共空间活化的平衡路径。"},
                "questions": [
                    {"number": 1, "kind": "single_choice", "points": 3, "position": "第1题", "passage": "p1", "topic": "信息理解",
                     "stem": "下列对材料相关内容的理解和分析，正确的一项是", "options": {"A": "甲", "B": "乙", "C": "丙", "D": "丁"},
                     "answer": "A", "explanation": "依据原文判断。"},
                    {"number": 2, "kind": "single_choice", "points": 3, "position": "第2题", "passage": "p1", "topic": "推理判断",
                     "stem": "根据材料内容，下列说法不正确的一项是", "options": {"A": "甲", "B": "乙", "C": "丙", "D": "丁"},
                     "answer": "B", "explanation": "依据原文推理。"},
                    {"number": 3, "kind": "single_choice", "points": 3, "position": "第3题", "passage": "p1", "topic": "论证分析",
                     "stem": "下列选项中，最适合作为论据支撑材料观点的一项是", "options": {"A": "甲", "B": "乙", "C": "丙", "D": "丁"},
                     "answer": "C", "explanation": "依据论点匹配。"},
                    {"number": 4, "kind": "single_choice", "points": 3, "position": "第4题", "passage": "p1", "topic": "综合比较",
                     "stem": "下列关于老城微改造的表述，符合原文意思的一项是", "options": {"A": "甲", "B": "乙", "C": "丙", "D": "丁"},
                     "answer": "D", "explanation": "依据材料综合判断。"},
                    {"number": 5, "kind": "response", "points": 4, "position": "第5题", "topic": "语言运用",
                     "stem": "请将画横线句子改写为整句。", "answer": "参考改写句。", "explanation": "句式分析。"},
                    {"number": 6, "kind": "writing", "points": 6, "position": "第6题", "topic": "写作",
                     "stem": "结合材料写一篇不少于800字的文章。", "answer": "立意参考。", "explanation": "审题指导。"},
                ],
            }
            paper_intake.ingest(tmp_root, ln_ch_doc, track=True)

            # Part B: 3+3 Shandong physics (6 questions, different from Henan's 15)
            sd_struct = _selective_structure(4, 3, (8, 10))
            atomic_json(tmp_root / "data/national/exam-uses/sd-physics.json", {
                "version": 1,
                "entities": {
                    "ExamSystem": [{"id": "new-3+3", "name": "新高考 3+3", "category": "ExamSystem"}],
                    "ExamSeries": [{"id": "cn-sd-physics-selective", "name": "山东物理等级考", "subject": "physics", "category": "ExamSeries"}],
                },
                "exam_uses": [
                    {
                        "subject": "physics", "year": 2025, "region": "山东",
                        "exam_system_id": "new-3+3", "series_id": "cn-sd-physics-selective",
                        "paper_id": "2025-sd-physics", "status": "historical_selective",
                        "minutes": 90, "structure": sd_struct,
                    },
                    {
                        "subject": "physics", "year": 2027, "region": "山东",
                        "exam_system_id": "new-3+3", "series_id": "cn-sd-physics-selective",
                        "paper_id": "2027-sd-physics-pending", "status": "system_announced",
                        "minutes": 90,
                    },
                ],
            })
            sd_phys_doc = _plain_selective_doc("physics", 2025, ["山东"], "cn-sd-physics-selective", "2025-sd-physics")
            paper_intake.ingest(tmp_root, sd_phys_doc, track=True)
            audit_papers(tmp_root, write_profiles=True)

            # Verify National II Chinese DNA & authoring-context & plan
            ch_dna = read_json(tmp_root / "data/dna/chinese.json")
            self.assertIn("cn-new-gaokao-2", ch_dna["profiles_by_series"])
            self.assertGreater(ch_dna["profiles_by_series"]["cn-new-gaokao-2"]["by_year"][0]["total_passage_characters"], 0)
            ln_ctx = tmp_root / "ln-ch-ctx.json"
            code, out, err = _run_cli([
                "--root", str(tmp_root), "authoring-context", "chinese",
                "--region", "辽宁", "--series", "cn-new-gaokao-2", "--output", str(ln_ctx),
            ])
            self.assertEqual(code, 0, err)
            ln_plan = language_workflow.plan(tmp_root, "chinese", "辽宁", 2027, series="cn-new-gaokao-2")
            self.assertEqual(ln_plan["region"], "辽宁")
            self.assertEqual(ln_plan["series"], "cn-new-gaokao-2")
            self.assertEqual(ln_plan["basis_year"], 2025)
            ln_ctx_data = read_json(ln_ctx)
            ln_ch_cand = {
                "id": "ln-2027",
                "subject": "chinese",
                "title": "2027年辽宁新课标二卷语文模拟卷",
                "author_identity": "test-author-ln-ch",
                "blueprint_sha256": fingerprint(ln_plan),
                "reference_scope": "fulltext",
                "reference_notes": ["参照2025年新课标二卷语文结构，全部文本与设问均为原创。"],
                "provenance": {
                    "dna_sha256": ln_ctx_data["dna_sha256"],
                    "context_sha256": digest(ln_ctx),
                    "quality_reference_sha256": fingerprint(ln_ctx_data["quality_benchmarks"]),
                    "language_corpus_sha256": fingerprint(ln_ctx_data["language_corpus"]),
                },
                "materials": {
                    "m_info": {
                        "title": "材料一",
                        "text": "城市历史街区更新需要在保存空间肌理与回应现代公共服务之间寻找稳健平衡，通过微改造延续街巷生活。",
                    },
                    "m_lang": {
                        "title": "语言文字运用材料",
                        "text": "老城保护并非简单封存，而是在日常使用中保留历史记忆并提升居住舒适度。",
                    },
                    "m_essay": {
                        "title": "写作材料",
                        "text": "有人认为旧城改造贵在留白与渐进，也有人强调迅速引入现代设施以激发活力。",
                    },
                },
                "questions": [
                    {
                        "id": "orig:chinese:ln-2027:q01",
                        "number": 1, "section": "information", "kind": "single_choice", "points": 3, "material": "m_info",
                        "stem": "下列对材料一相关内容的理解和分析，正确的一项是",
                        "options": {"A": "微改造有助于延续街巷生活", "B": "更新必须拆除全部旧建筑", "C": "历史街区不需要现代服务", "D": "空间肌理与公共服务彻底对立"},
                        "answer": "A", "explanation": "依据材料一原文判断。",
                    },
                    {
                        "id": "orig:chinese:ln-2027:q02",
                        "number": 2, "section": "information", "kind": "single_choice", "points": 3, "material": "m_info",
                        "stem": "根据材料一内容，下列说法不正确的一项是",
                        "options": {"A": "更新强调稳健平衡", "B": "材料主张彻底拆除老城街巷", "C": "保护涉及保存空间肌理", "D": "公共服务属于现实更新需求"},
                        "answer": "B", "explanation": "材料强调保存空间肌理，B项相反。",
                    },
                    {
                        "id": "orig:chinese:ln-2027:q03",
                        "number": 3, "section": "information", "kind": "single_choice", "points": 3, "material": "m_info",
                        "stem": "下列选项中最适合佐证材料一微改造理念的一项是",
                        "options": {"A": "整体推平传统巷道建大型广场", "B": "完全封锁旧宅禁止居民进入", "C": "修缮临街老院并嵌入社区书屋", "D": "在郊区复刻一座仿古商业街"},
                        "answer": "C", "explanation": "C项兼顾肌理保护与现代服务。",
                    },
                    {
                        "id": "orig:chinese:ln-2027:q04",
                        "number": 4, "section": "information", "kind": "single_choice", "points": 3, "material": "m_info",
                        "stem": "结合材料一，关于历史街区保护与公共服务的判断正确的是",
                        "options": {"A": "二者无法在同一空间共存", "B": "保护意味着拒绝基础设施升级", "C": "只需关注外立面复古装饰", "D": "应在平衡中兼顾历史肌理与现代使用"},
                        "answer": "D", "explanation": "D项准确概括材料核心立场。",
                    },
                    {
                        "id": "orig:chinese:ln-2027:q05",
                        "number": 5, "section": "language", "kind": "response", "points": 4, "material": "m_lang",
                        "stem": "请围绕“街区保护与活化”写一句结构对称的宣传语。",
                        "answer": "留住老城肌理，焕发街巷生机。", "explanation": "对仗工整且紧扣主题。",
                    },
                    {
                        "id": "orig:chinese:ln-2027:q06",
                        "number": 6, "section": "essay", "kind": "writing", "points": 6, "material": "m_essay",
                        "stem": "阅读材料，结合自身思考，自选角度、自拟题目，写一篇不少于800字的文章。",
                        "answer": "立意围绕传承与更新辩证统一展开。", "explanation": "审题与评分思路清晰。",
                    },
                ],
            }
            ln_cand_path = tmp_root / "ln-ch-cand.json"
            ln_out_dir = tmp_root / "ln-ch-out"
            atomic_json(ln_cand_path, ln_ch_cand)
            code, out, err = _run_cli([
                "--root", str(tmp_root), "simulate", "chinese", "2027",
                str(ln_cand_path), str(ln_out_dir), "--context", str(ln_ctx),
                "--region", "辽宁", "--series", "cn-new-gaokao-2", "--layout-mode", "practice",
            ])
            self.assertEqual(code, 0, f"cn-new-gaokao-2 chinese simulate failed: {err}")
            code, out, err = _run_cli(["--root", str(tmp_root), "exam-qa", str(ln_out_dir)])
            self.assertEqual(code, 0, f"cn-new-gaokao-2 chinese exam-qa failed: {out}\n{err}")
            self.assertTrue(json.loads(out)["passed"])
            ln_paper = read_json(ln_out_dir / "blind-packet.json")["paper"]
            self.assertEqual(list(practice_measurements.findings("chinese", ln_paper, ln_out_dir / "paper.pdf")), [])

            # End-to-end Shandong 3+3 physics: authoring-context -> simulate -> exam-qa -> practice vector measurements
            sd_ctx = tmp_root / "sd-phys-ctx.json"
            code, out, err = _run_cli([
                "--root", str(tmp_root), "authoring-context", "physics",
                "--region", "山东", "--output", str(sd_ctx),
            ])
            self.assertEqual(code, 0, err)
            ctx_data = read_json(sd_ctx)
            self.assertEqual(ctx_data["region"], "山东")
            self.assertEqual(ctx_data["series"], "cn-sd-physics-selective")

            sd_candidate = {
                "subject": "physics",
                "title": "2027年山东新高考物理原创模拟卷",
                "author_identity": "test-author-sd",
                "provenance": {
                    "dna_sha256": ctx_data["dna_sha256"],
                    "context_sha256": digest(sd_ctx),
                    "quality_reference_sha256": fingerprint(ctx_data["quality_benchmarks"]),
                },
                "questions": [
                    {
                        "id": f"orig:physics:sd:2027:{i}",
                        "kind": "single_choice",
                        "points": 3,
                        "topic": f"山东力学专题{i}",
                        "stem": f"在山东某港口起重机作业场景中，关于物体受力与运动过程第{i}题的说法正确的是",
                        "options": {"A": f"过程描述甲{i}", "B": f"过程描述乙{i}", "C": f"过程描述丙{i}", "D": f"过程描述丁{i}"},
                        "verification_mode": "independent_review",
                        "proposed_answer": ["A", "B", "C", "D"][i - 1],
                        "independent_check": {
                            "checks": {"conservation": "核对动量与能量边界条件。"},
                            "parts": {"overall": f"第{i}题单选排错无误。"},
                        },
                    }
                    for i in range(1, 5)
                ] + [
                    {
                        "id": "orig:physics:sd:2027:5",
                        "kind": "constructed_response",
                        "points": 8,
                        "topic": "电磁感应",
                        "response_area": "calculation",
                        "stem": "光滑水平导轨间距为 \\(L\\)，置于竖直向下匀强磁场中，求导体棒稳定运动的速度。",
                        "parts": [
                            {"label": "（1）", "text": "求初始加速度大小。"},
                            {"label": "（2）", "text": "求稳态速度表达式。"},
                        ],
                        "verification_mode": "independent_review",
                        "proposed_answer": {"（1）": "a = F/m", "（2）": "v = FR/(B^2 L^2)"},
                        "independent_check": {
                            "checks": {"derivation": "牛顿第二定律与法拉第电磁感应定律联立。"},
                            "parts": {"（1）": "初态电流为零。", "（2）": "安培力平衡外力。"},
                        },
                    },
                    {
                        "id": "orig:physics:sd:2027:6",
                        "kind": "constructed_response",
                        "points": 10,
                        "topic": "带电粒子磁场偏转",
                        "response_area": "calculation",
                        "stem": "质量为 \\(m\\)、电荷量为 \\(q\\) 的粒子垂直射入匀强磁场区域，分析其轨迹半径与出射角。",
                        "parts": [
                            {"label": "（1）", "text": "求粒子做圆周运动的轨道半径。"},
                            {"label": "（2）", "text": "求粒子在磁场中的运动时间。"},
                        ],
                        "verification_mode": "independent_review",
                        "proposed_answer": {"（1）": "r = mv/(qB)", "（2）": "t = pi m/(qB)"},
                        "independent_check": {
                            "checks": {"dimensions": "半径量纲为长度，时间量纲为秒。"},
                            "parts": {"（1）": "洛伦兹力提供向心力。", "（2）": "半周运动对应半周期。"},
                        },
                    },
                ],
            }
            cand_path = tmp_root / "sd-phys-cand.json"
            atomic_json(cand_path, sd_candidate)
            out_dir = tmp_root / "sd-phys-out"
            code, out, err = _run_cli([
                "--root", str(tmp_root), "simulate", "physics", "2027",
                str(cand_path), str(out_dir), "--context", str(sd_ctx), "--region", "山东",
                "--layout-mode", "practice",
            ])
            self.assertEqual(code, 0, err)
            sim_res = json.loads(out)
            self.assertEqual(sim_res["questions"], 6)

            # exam-qa must pass (not falsely killed by Henan 15-question rule!)
            code, out, err = _run_cli(["--root", str(tmp_root), "exam-qa", str(out_dir)])
            self.assertEqual(code, 0, f"exam-qa failed: {out}\n{err}")
            qa = json.loads(out)
            self.assertTrue(qa["passed"], qa["issues"])

            # Verify practice PDF vector measurements pass with 0 findings.
            paper_doc = read_json(out_dir / "blind-packet.json")["paper"]
            self.assertEqual(list(practice_measurements.findings("physics", paper_doc, out_dir / "paper.pdf")), [])

    def test_humanities_politics_history_geography_e2e_and_expert_audit(self):
        with TemporaryDirectory() as tmp, patch.dict(
            os.environ, {"GAOKAO_AUDIT_KEY": str(Path(tmp) / "expert-audit.key")}
        ):
            tmp_root = Path(tmp)
            _init_temp_workspace(tmp_root)
            struct = _selective_structure(4, 3, (8, 10))
            atomic_json(tmp_root / "data/national/exam-uses/humanities-test.json", {
                "version": 1,
                "entities": {
                    "ExamSystem": [{"id": "new-3+3", "name": "新高考 3+3", "category": "ExamSystem"}],
                    "ExamSeries": [
                        {"id": "cn-sd-politics-selective", "name": "山东政治", "subject": "politics", "category": "ExamSeries"},
                        {"id": "cn-gd-history-selective", "name": "广东历史", "subject": "history", "category": "ExamSeries"},
                        {"id": "cn-sd-geography-selective", "name": "山东地理", "subject": "geography", "category": "ExamSeries"},
                    ],
                },
                "exam_uses": [
                    {
                        "subject": "politics", "year": 2025, "region": "山东", "exam_system_id": "new-3+3",
                        "series_id": "cn-sd-politics-selective", "paper_id": "2025-sd-politics",
                        "status": "historical_selective", "minutes": 90, "structure": struct,
                    },
                    {
                        "subject": "politics", "year": 2027, "region": "山东", "exam_system_id": "new-3+3",
                        "series_id": "cn-sd-politics-selective", "paper_id": "2027-sd-politics-pending",
                        "status": "system_announced", "minutes": 90,
                    },
                    {
                        "subject": "history", "year": 2025, "region": "广东", "exam_system_id": "new-3+1+2",
                        "series_id": "cn-gd-history-selective", "paper_id": "2025-gd-history",
                        "status": "historical_selective", "minutes": 75, "structure": struct,
                    },
                    {
                        "subject": "history", "year": 2027, "region": "广东", "exam_system_id": "new-3+1+2",
                        "series_id": "cn-gd-history-selective", "paper_id": "2027-gd-history-pending",
                        "status": "system_announced", "minutes": 75,
                    },
                    {
                        "subject": "geography", "year": 2025, "region": "山东", "exam_system_id": "new-3+3",
                        "series_id": "cn-sd-geography-selective", "paper_id": "2025-sd-geography",
                        "status": "historical_selective", "minutes": 90, "structure": struct,
                    },
                    {
                        "subject": "geography", "year": 2027, "region": "山东", "exam_system_id": "new-3+3",
                        "series_id": "cn-sd-geography-selective", "paper_id": "2027-sd-geography-pending",
                        "status": "system_announced", "minutes": 90,
                    },
                ],
            })
            img_dir = tmp_root / "figs"
            fig_sha = _make_png(img_dir / "geo-map.png")

            for subj, reg, sid in (
                ("politics", "山东", "cn-sd-politics-selective"),
                ("history", "广东", "cn-gd-history-selective"),
                ("geography", "山东", "cn-sd-geography-selective"),
            ):
                doc = _plain_selective_doc(
                    subj, 2025, [reg], sid, f"2025-{catalog.region_code(tmp_root, reg)}-{subj}",
                    with_passage=True, with_combo=(subj == "politics"),
                    img_name="geo-map.png" if subj == "geography" else None,
                )
                paper_intake.ingest(tmp_root, doc, images=img_dir, track=True)
            audit_papers(tmp_root, write_profiles=True)

            # End-to-end simulate -> review -> exam-qa -> practice vector measurements -> board -> expert-audit-export
            for subj, reg, sid in (
                ("politics", "山东", "cn-sd-politics-selective"),
                ("history", "广东", "cn-gd-history-selective"),
                ("geography", "山东", "cn-sd-geography-selective"),
            ):
                ctx_file = tmp_root / f"{subj}-ctx.json"
                code, out, err = _run_cli([
                    "--root", str(tmp_root), "authoring-context", subj,
                    "--region", reg, "--output", str(ctx_file),
                ])
                self.assertEqual(code, 0, f"{subj} authoring-context failed: {err}")
                ctx = read_json(ctx_file)

                # Copy a material figure for geography so shared material figure is tested
                cand_dir = tmp_root / f"cand-{subj}"
                cand_dir.mkdir(parents=True, exist_ok=True)
                mat_entry = {
                    "title": f"{SUBJECTS[subj]}共享情境材料一（供第1—2题使用）",
                    "text": f"2026年{reg}开展{SUBJECTS[subj]}专题调研，梳理区域制度演进与要素空间分异特征。",
                }
                if subj == "geography":
                    shutil.copyfile(img_dir / "geo-map.png", cand_dir / "map.png")
                    mat_entry["figure"] = {"path": "map.png", "sha256": fig_sha}

                check_dim = {
                    "politics": "policy_curriculum",
                    "history": "source_evidence",
                    "geography": "spatial_logic",
                }[subj]
                q1_stem = (
                    "结合材料一判断下列举措的意义：①完善基层民主协商机制 ②明晰多元主体权责边界 ③取消行政执法监督 ④增强社区治理协同效能。其中正确的是"
                    if subj == "politics"
                    else f"结合材料一{'及图示信息' if subj == 'geography' else ''}，下列关于{SUBJECTS[subj]}演变特征的判断正确的是"
                )
                q1_opts = (
                    {"A": "①②", "B": "①③", "C": "②④", "D": "③④"}
                    if subj == "politics"
                    else {"A": "区域中心集聚增强", "B": "要素流动趋于停滞", "C": "传统格局完全消失", "D": "单一因子主导一切"}
                )
                q6_part2_text = (
                    "在下图中补绘沿 AB 线的地形剖面图并标出陡崖位置。"
                    if subj == "geography"
                    else f"结合材料与所学，围绕{SUBJECTS[subj]}制度变迁拟定论题并展开简要论证。"
                )
                q6_part2_entry = {"label": "（2）", "text": q6_part2_text, "points": 6}
                if subj == "geography":
                    q6_part2_entry["response_area"] = "drawing"

                questions = [
                    {
                        "id": f"orig:{subj}:2027:1", "kind": "single_choice", "points": 3, "material": "m1",
                        "topic": f"{SUBJECTS[subj]}核心模块一", "stem": q1_stem, "options": q1_opts,
                        "proposed_answer": "A",
                        "independent_check": {"checks": {check_dim: "核对材料事实与课标口径。"}, "parts": {"overall": "排除错项锁定A。"}},
                    },
                    {
                        "id": f"orig:{subj}:2027:2", "kind": "single_choice", "points": 3, "material": "m1",
                        "topic": f"{SUBJECTS[subj]}核心模块二",
                        "stem": f"根据材料一，推动上述{SUBJECTS[subj]}变化的关键条件是",
                        "options": {"A": "外部偶然冲击", "B": "制度与要素协同作用", "C": "短期行政指令", "D": "单一自然扰动"},
                        "proposed_answer": "B",
                        "independent_check": {"checks": {check_dim: "核对因果链条。"}, "parts": {"overall": "材料指向协同条件B。"}},
                    },
                    {
                        "id": f"orig:{subj}:2027:3", "kind": "single_choice", "points": 3,
                        "topic": f"{SUBJECTS[subj]}核心模块三",
                        "stem": f"关于{reg}深化{SUBJECTS[subj]}实践的下列认识，正确的是",
                        "options": {"A": "忽略本土实际", "B": "照搬域外经验", "C": "立足区域特征分类施策", "D": "放弃长远规划"},
                        "proposed_answer": "C",
                        "independent_check": {"checks": {"factual_accuracy": "核对事实与逻辑。"}, "parts": {"overall": "锁定C项。"}},
                    },
                    {
                        "id": f"orig:{subj}:2027:4", "kind": "single_choice", "points": 3,
                        "topic": f"{SUBJECTS[subj]}核心模块四",
                        "stem": f"从长时段观察，下列对{SUBJECTS[subj]}趋势的推断不正确的是",
                        "options": {"A": "多元协同持续增强", "B": "结构优化稳步推进", "C": "空间联系更加紧密", "D": "历史脉络彻底断裂"},
                        "proposed_answer": "D",
                        "independent_check": {"checks": {"factual_accuracy": "逆向设问核对。"}, "parts": {"overall": "D项表述失实。"}},
                    },
                    {
                        "id": f"orig:{subj}:2027:5", "kind": "constructed_response", "points": 8,
                        "topic": f"{SUBJECTS[subj]}综合分析一",
                        "stem": f"阅读下列{reg}{SUBJECTS[subj]}调研摘录：当地通过制度微更新与技术赋能，实现效益提升。结合材料回答问题。",
                        "parts": [
                            {"label": "（1）", "text": f"概括当地推进{SUBJECTS[subj]}实践的两项主要做法。", "points": 4},
                            {"label": "（2）", "text": f"分析上述做法对区域高质量发展的意义。", "points": 4},
                        ],
                        "proposed_answer": {"（1）": "制度微更新与技术赋能双轮驱动。", "（2）": "提升协同效能并促进可持续发展。"},
                        "independent_check": {
                            "checks": {"rubric_alignment": "设问分值与采分点一一对应。"},
                            "parts": {"（1）": "两点各2分。", "（2）": "两点各2分。"},
                        },
                    },
                    {
                        "id": f"orig:{subj}:2027:6", "kind": "constructed_response", "points": 10,
                        "topic": f"{SUBJECTS[subj]}综合探究二",
                        "stem": f"阅读{SUBJECTS[subj]}区域对比资料，完成下列任务。",
                        **({"figure": {"path": "map.png", "sha256": fig_sha}} if subj == "geography" else {}),
                        "parts": [
                            {"label": "（1）", "text": "指出两地主导因素的显著差异。", "points": 4},
                            q6_part2_entry,
                        ],
                        "proposed_answer": {
                            "（1）": "两地在资源禀赋与制度基础上存在梯度差异。",
                            "（2）": "准确绘出谷地与陡崖剖面走势。" if subj == "geography" else "论题明确、史论结合、逻辑严密。",
                        },
                        "independent_check": {
                            "checks": {check_dim: "核对时空/因果/作答形式要求。"},
                            "parts": {"（1）": "对比差异4分。", "（2）": "主干论证或作图6分。"},
                        },
                    },
                ]
                cand = {
                    "subject": subj,
                    "title": f"2027年{reg}新高考{SUBJECTS[subj]}原创模拟卷",
                    "author_identity": f"author-{subj}",
                    "materials": {"m1": mat_entry},
                    "provenance": {
                        "dna_sha256": ctx["dna_sha256"],
                        "context_sha256": digest(ctx_file),
                        "quality_reference_sha256": fingerprint(ctx["quality_benchmarks"]),
                    },
                    "questions": questions,
                }
                cand_path = cand_dir / "candidate.json"
                atomic_json(cand_path, cand)
                out_dir = tmp_root / f"out-{subj}"

                code, out, err = _run_cli([
                    "--root", str(tmp_root), "simulate", subj, "2027",
                    str(cand_path), str(out_dir), "--context", str(ctx_file), "--region", reg,
                    "--layout-mode", "practice",
                ])
                self.assertEqual(code, 0, f"{subj} simulate failed: {err}")

                # Verify student PDF vector measurements
                packet = read_json(out_dir / "blind-packet.json")
                paper = packet["paper"]
                self.assertEqual(paper["layout"], "humanities")
                self.assertEqual(list(practice_measurements.findings(subj, paper, out_dir / "paper.pdf")), [])
                layout_meta = read_json(out_dir / "paper.layout.json")
                q6_areas = [a for a in layout_meta["answer_areas"] if a["number"] == 6]
                if subj == "geography":
                    self.assertEqual([a["kind"] for a in q6_areas], ["lined", "blank"])
                    self.assertEqual(q6_areas[1]["lines"], 0)
                    self.assertEqual(q6_areas[1].get("label"), "作图与作答区")
                else:
                    self.assertEqual([a["kind"] for a in q6_areas], ["lined", "lined"])
                    self.assertTrue(all(a["lines"] >= 4 for a in q6_areas))

                # Independent review -> generates solutions.pdf & solutions.md with subject marking standard
                pdf_sha = digest(out_dir / "paper.pdf")
                rev_items = []
                for q in questions:
                    item_rev = {
                        "id": q["id"],
                        "approved": True,
                        "answer": q["proposed_answer"],
                        "reasoning": f"独立核验{q['id']}：依据题面材料与学科原理完成推导。",
                        "subject_review": f"{SUBJECTS[subj]}独立学科核验通过，无史实或课标偏差。",
                        "independent_check": {
                            "checks": {"factual_accuracy": "复核题面条件、术语与唯一解闭环。"},
                            "parts": {
                                p["label"]: f"复核{p['label']}采分依据。" for p in q.get("parts", [])
                            } if q.get("parts") else {"overall": "独立复核选项排错路径。"},
                        },
                    }
                    if q["kind"] == "constructed_response":
                        pts = q["points"]
                        item_rev["rubric"] = [
                            {"step": "要点一：准确提取材料信息并规范作答", "points": pts // 2},
                            {"step": "要点二：结合学科核心原理完成阐释", "points": pts - pts // 2},
                        ]
                    rev_items.append(item_rev)
                rev_doc = {
                    "paper_version": packet["paper_version"],
                    "paper_pdf_sha256": pdf_sha,
                    "input_scope": "student_packet_only",
                    "reviewer": f"independent-reviewer-{subj}",
                    "items": rev_items,
                }
                rev_path = cand_dir / "review.json"
                atomic_json(rev_path, rev_doc)
                code, out, err = _run_cli(["--root", str(tmp_root), "review", str(out_dir), str(rev_path)])
                self.assertEqual(code, 0, f"{subj} review failed: {err}")
                sol_md = (out_dir / "solutions.md").read_text(encoding="utf-8")
                self.assertIn(marking_standards.science_equivalence(subj), sol_md)

                # exam-qa passes cleanly!
                code, out, err = _run_cli(["--root", str(tmp_root), "exam-qa", str(out_dir)])
                self.assertEqual(code, 0, f"{subj} exam-qa failed: {out}\n{err}")
                self.assertTrue(json.loads(out)["passed"])

                # Run 3-reader board-cycle (1st call exports blind inboxes; 2nd call scores after replies)
                inbox = tmp_root / f"inbox-{subj}"
                code, out, err = _run_cli(["--root", str(tmp_root), "board-cycle", str(out_dir), str(inbox)])
                self.assertEqual(code, 0, f"{subj} board-cycle init failed: {out}\n{err}")
                self.assertEqual(json.loads(out)["state"], "await_isolated_readers")
                answers = [q["proposed_answer"] for q in questions]
                for rep in _mock_board_reports(out_dir, subj, paper, answers):
                    atomic_json(inbox / rep["role"] / "reply.json", rep)
                code, out, err = _run_cli(["--root", str(tmp_root), "board-cycle", str(out_dir), str(inbox)])
                self.assertEqual(code, 0, f"{subj} board-cycle failed: {out}\n{err}")
                self.assertEqual(json.loads(out)["state"], review_board.LOCAL_QA_PASSED)

                # Mode A expert-audit-export round 1
                exp_dir = tmp_root / f"expert-{subj}-r1"
                code, out, err = _run_cli([
                    "--root", str(tmp_root), "expert-audit-export", str(out_dir), str(exp_dir), "--round", "1",
                ])
                self.assertEqual(code, 0, f"{subj} expert-audit-export failed: {err}")
                self.assertTrue((tmp_root / "expert-audit.key").is_file())
                prompt_text = (exp_dir / "prompt-round1.md").read_text(encoding="utf-8")
                self.assertIn("题卡合一版", prompt_text.splitlines()[0])
                self.assertIn("【目标考区口径校准】", prompt_text)
                self.assertIn(f"目标考区：{reg}", prompt_text)
                self.assertIn(sid, prompt_text)
                self.assertIn("并非河南卷", prompt_text)
                tmpl = read_json(exp_dir / "round1-receipt-template.json")
                self.assertEqual([x["number"] for x in tmpl["blind_answers"]], [1, 2, 3, 4, 5, 6])
                self.assertEqual(len(tmpl["scores"]), 5)

    def test_humanities_qa_catches_combo_material_ai_and_polarity_defects(self):
        bad_paper = {
            "subject": "politics",
            "title": "2027年山东思想政治模拟卷",
            "total_points": 20,
            "minutes": 75,
            "standard": True,
            "layout_mode": "practice",
            "materials": {"m1": {"text": "作为AI生成示例材料。"}, "orphan": {"text": "孤立未引用材料。"}},
            "exam_policy": {"region": "山东", "series": "cn-sd-politics-selective", "year": 2027, "rules": []},
            "questions": [
                {
                    "order": 1, "kind": "single_choice", "points": 3, "material": "m1",
                    "stem": "下列关于 ①改革 ②开放 的说法不正确的是",
                    "options": {"A": "②①", "B": "①③", "C": "②③", "D": "普通文字选项"},
                    "parts": [],
                },
                {
                    "order": 2, "kind": "single_choice", "points": 3, "material": "missing_mat",
                    "stem": "本题旨在考查如图所示内容，下列不正确的是",
                    "options": {"A": "甲", "B": "乙", "C": "丙", "D": "丁"},
                    "parts": [],
                },
                {
                    "order": 3, "kind": "single_choice", "points": 3,
                    "stem": "下列不正确的是",
                    "options": {"A": "甲", "B": "乙", "C": "丙", "D": "丁"},
                    "parts": [],
                },
                {
                    "order": 4, "kind": "single_choice", "points": 3,
                    "stem": "下列说法正确的是",
                    "options": {"A": "甲", "B": "乙", "C": "丙", "D": "丁"},
                    "parts": [],
                },
            ],
        }
        rules = {rule for _, rule, _ in release_checks.findings("politics", bad_paper, ["A", "B", "C", "D"])}
        self.assertIn("paper_total_points", rules)
        self.assertIn("humanities_negative_ratio", rules)
        self.assertIn("humanities_combo_format", rules)
        self.assertIn("humanities_missing_material", rules)
        self.assertIn("humanities_unused_material", rules)
        self.assertIn("humanities_missing_figure", rules)
        self.assertIn("humanities_ai_template", rules)

    def test_honest_fail_closed_no_henan_fallback_and_batch_pool_9subjects(self):
        # Unregistered province or subject without real papers MUST fail closed (never fall back to Henan).
        with TemporaryDirectory() as tmp:
            out_ctx = Path(tmp) / "ctx.json"
            with self.assertRaisesRegex(ValueError, "禁止回退套用河南卷"):
                practice_workbook.authoring_context(ROOT, "physics", region="西藏")
            with self.assertRaisesRegex(ValueError, "禁止回退套用河南卷"):
                practice_workbook.authoring_context(ROOT, "politics", region="河南")
            with self.assertRaisesRegex(ValueError, "禁止回退套用河南卷"):
                practice_workbook.authoring_context(ROOT, "chinese", region="天津")
            code, _, err = _run_cli(["authoring-context", "geography", "--region", "青海", "--output", str(out_ctx)])
            self.assertEqual(code, 1)
            self.assertIn("禁止回退套用河南卷", err)
            code, _, err = _run_cli(["plan", "history", "2027", "--region", "青海", "--mode", "standard"])
            self.assertEqual(code, 1)
            self.assertIn("未登记", err)

        # Verify batch_planner supports all 9 subjects for count=3
        for subj in SUBJECTS:
            sched = batch_planner.plan(subj, 3)
            self.assertEqual(sched["subject"], subj)
            self.assertEqual(len(sched["blueprints"]), 3)

        # Verify region_calibration_block prints real exam_policy.resolve() dict rules AND list fallback
        sd_policy = exam_policy.resolve(ROOT, "physics", 2027, "山东", "cn-sd-physics-selective")
        self.assertEqual(sd_policy["region"], "山东")
        sd_block = expert_audit.region_calibration_block({
            "subject": "physics", "total_points": 100, "minutes": 90, "questions": [{}] * 18,
            "exam_policy": sd_policy,
        })
        self.assertIn("无附加特殊考制规则", sd_block)
        self.assertIn("并非河南卷", sd_block)

        hn_phys_policy = exam_policy.resolve(ROOT, "physics", 2027, "河南", "cn-ha-physics-selective")
        self.assertIsInstance(hn_phys_policy["rules"], dict)
        hn_phys_block = expert_audit.region_calibration_block({
            "subject": "physics", "total_points": 100, "minutes": 75, "questions": [{}] * 15,
            "exam_policy": hn_phys_policy,
        })
        self.assertIn("multiple_choice:henan-selective-physics-multiple-choice", hn_phys_block)
        self.assertIn("保持一致", hn_phys_block)
        self.assertNotIn("并非河南卷", hn_phys_block)

        hn_eng_policy = exam_policy.resolve(ROOT, "english", 2027, "河南", "cn-new-gaokao-1")
        hn_eng_block = expert_audit.region_calibration_block({
            "subject": "english", "total_points": 150, "minutes": 120, "questions": [{}] * 67,
            "exam_policy": hn_eng_policy,
        })
        self.assertIn("english_score:henan-english-combined", hn_eng_block)
        self.assertIn("listening:national-english-listening-from-2026", hn_eng_block)

        ln_math_policy = exam_policy.resolve(ROOT, "math", 2027, "辽宁", "cn-new-gaokao-2")
        ln_math_block = expert_audit.region_calibration_block({
            "subject": "math", "total_points": 150, "minutes": 120, "questions": [{}] * 19,
            "exam_policy": ln_math_policy,
        })
        self.assertIn("multiple_choice:national-19-item-math-multiple-choice", ln_math_block)
        self.assertIn("并非河南卷", ln_math_block)

        list_block = expert_audit.region_calibration_block({
            "subject": "politics", "total_points": 100, "minutes": 90, "questions": [{}] * 20,
            "exam_policy": {
                "region": "山东", "series": "cn-sd-politics-selective", "year": 2027,
                "rules": [{"kind": "custom_rule", "id": "sd-politics-demo"}],
            },
        })
        self.assertIn("custom_rule:sd-politics-demo", list_block)

    def test_choice_prompt_multiline_combo_brackets(self):
        cp = editorial_rules.choice_prompt
        # Multiline combo stem without pre-existing brackets -> insert before \n①
        self.assertEqual(
            cp("上述举措有利于\n①完善制度 ②强化监督\n③忽视底线 ④提升效能"),
            "上述举措有利于（　　）\n①完善制度 ②强化监督\n③忽视底线 ④提升效能",
        )
        # Multiline combo stem with empty brackets on stem head -> normalize in-place, never duplicate after ④
        with_existing = cp("上述举措有利于（ ）\n①完善制度 ②强化监督\n③忽视底线 ④提升效能")
        self.assertEqual(with_existing, "上述举措有利于（　　）\n①完善制度 ②强化监督\n③忽视底线 ④提升效能")
        self.assertEqual(with_existing.count("（　　）"), 1)
        # Idempotency on already normalized multiline combo stem
        self.assertEqual(cp(with_existing), with_existing)
        # ASCII brackets + punctuation before \n①
        self.assertEqual(
            cp("上述举措有利于( )。\n①完善制度\n②强化监督"),
            "上述举措有利于（　　）。\n①完善制度\n②强化监督",
        )
        self.assertEqual(
            cp("上述举措有利于（ ）：\n①完善制度\n②强化监督"),
            "上述举措有利于（　　）：\n①完善制度\n②强化监督",
        )
        # Inline combo without newline before ① still places brackets at the end of the stem
        self.assertEqual(
            cp("结合材料判断：①甲 ②乙 ③丙 ④丁，其中正确的是"),
            "结合材料判断：①甲 ②乙 ③丙 ④丁，其中正确的是（　　）",
        )
        # Standard Chinese and English regression checks
        self.assertEqual(cp("下列正确的是( )"), "下列正确的是（　　）")
        self.assertEqual(cp("选择正确的一项（　　）。"), "选择正确的一项（　　）。")
        self.assertEqual(cp("Which is right?", english=True), "Which is right? (    )")
        self.assertEqual(cp("Which one? ( )", english=True), "Which one? (    )")

    def test_render_archive_forwards_shared_material_figure(self):
        with TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            _init_temp_workspace(tmp_root)
            struct = _selective_structure(4, 3, (8, 10))
            atomic_json(tmp_root / "data/national/exam-uses/sd-geo-archive.json", {
                "version": 1,
                "entities": {
                    "ExamSystem": [{"id": "new-3+3", "name": "新高考 3+3", "category": "ExamSystem"}],
                    "ExamSeries": [
                        {"id": "cn-sd-geography-selective", "name": "山东地理等级考", "subject": "geography", "category": "ExamSeries"},
                    ],
                },
                "exam_uses": [
                    {
                        "subject": "geography", "year": 2025, "region": "山东",
                        "exam_system_id": "new-3+3", "series_id": "cn-sd-geography-selective",
                        "paper_id": "2025-sd-geography", "status": "historical_selective",
                        "minutes": 90, "structure": struct,
                    },
                ],
            })
            img_dir = tmp_root / "imgs"
            map_sha = _make_png(img_dir / "geo-basin-map.png", color=(20, 90, 60))
            prof_sha = _make_png(img_dir / "geo-profile.png", color=(120, 50, 20))

            doc = _plain_selective_doc(
                "geography", 2025, ["山东"], "cn-sd-geography-selective", "2025-sd-geography",
                with_passage=True,
            )
            # Attach shared material figures ONLY to passages["mat1"] (shared by Q1 and Q2; no per-question images)
            doc["passages"]["mat1"]["images"] = ["geo-basin-map.png", "geo-profile.png"]
            paper_intake.ingest(tmp_root, doc, images=img_dir, track=True)

            rows = practice_workbook.selection(
                tmp_root, "geography", paper_id="2025-sd-geography",
                question_ids=["2025-sd-geography:q001", "2025-sd-geography:q002"],
            )
            self.assertEqual(len(rows), 2)
            self.assertTrue(rows[0]["passage_meta"]["asset_refs"])

            out_dir = tmp_root / "geo-archive-out"
            manifest = practice_workbook.render_archive(
                tmp_root, "geography", rows, out_dir,
                title="2025年山东地理共享材料图真题组练", minutes=20,
            )
            self.assertEqual(manifest["question_count"], 2)
            copied_map = out_dir / "figures" / f"{map_sha}.png"
            copied_prof = out_dir / "figures" / f"{prof_sha}.png"
            self.assertTrue(copied_map.is_file())
            self.assertTrue(copied_prof.is_file())
            self.assertEqual(digest(copied_map), map_sha)
            self.assertEqual(digest(copied_prof), prof_sha)

            paper_md = (out_dir / "paper.md").read_text(encoding="utf-8")
            self.assertEqual(paper_md.count(f"![材料图](figures/{map_sha}.png)"), 1)
            self.assertEqual(paper_md.count(f"![材料图](figures/{prof_sha}.png)"), 1)
            reader = PdfReader(out_dir / "paper.pdf")
            embedded_images = sum(len(page.images) for page in reader.pages)
            self.assertGreaterEqual(embedded_images, 2)


if __name__ == "__main__":
    unittest.main()

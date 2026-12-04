"""Operational national 31-province x 9-subject coverage audit and isolated batch intake."""
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from core.catalog import CATALOG_DIR, DATA, EXAM_USES_DIR, LOCAL as BUNDLE_LOCAL, catalog, regions_catalog
from core.paper_intake import ARCHIVE, CORE, LOCAL as PAPER_LOCAL, PAPER_SUBJECTS, PUBLIC, documents, ingest
from core.science_intake import import_electronic, import_plain
from gaokao import read_json, read_lines, require
from local_archive import read_bundle
from subjects import HUMANITIES, SCIENCES, SELECTIVES, SUBJECT_GROUPS, SUBJECTS


def math_plan(root, region, year, series, mode, topics):
    uses = [row for row in catalog(root)["exam_uses"] if row["subject"] == "math"
            and row["region"] == region and (not series or row["series_id"] == series)]
    require(uses, f"缺少{region}数学实际用卷记录")
    basis = min(year, max(row["year"] for row in uses))
    mapped = {row["paper_id"]: row for row in uses if row["year"] == basis}
    require(len(mapped) == 1, f"{region} {basis} 年缺少唯一的数学卷型")
    paper_id, evidence = next(iter(mapped.items()))
    papers = dict((p["id"], p) for _, p in documents(root, "math"))
    require(paper_id in papers, f"核心层缺少已登记的数学原卷 {paper_id}")
    paper = papers[paper_id]
    sections = {}
    for q in paper["questions"]:
        sections.setdefault(q["kind"], []).append(q["points"])
    return {"subject": "math", "year": year, "basis_year": basis, "region": region, "mode": mode,
            "series": evidence["series_id"], "mapping": evidence, "paper_id": paper_id,
            "points": sum(sum(scores) for scores in sections.values()), "requested_topics": list(topics),
            "sections": [{"kind": k, "scores": v} for k, v in sections.items()],
            "source": paper["source"], "content_sha256": paper["content_sha256"]}


def _answer_present(value):
    if isinstance(value, dict):
        if "reference_answer" in value:
            return bool(value["reference_answer"])
        if "explanation" in value or "raw_solution_latex" in value:
            return bool(value.get("explanation") or value.get("raw_solution_latex"))
        return bool(value)
    return value not in (None, "", [])


def _subject_group(subject):
    for group, members in SUBJECT_GROUPS.items():
        if subject in members:
            return group
    return "other"


def coverage(root, *, subject=None, region=None, year=None, series=None, include_archive=False):
    """Report national 31-province x 9-subject corpus coverage, completion rates, and gaps."""
    require(subject is None or subject in SUBJECTS, f"未知学科：{subject}")
    all_regions = regions_catalog(root)
    region_by_name = {r["id"]: r for r in all_regions}
    if region is not None:
        require(not region_by_name or region in region_by_name, f"未在全国 31 省目录中登记地区：{region}")
        selected_regions = [region_by_name.get(region, {"id": region, "name": region, "code": None})]
    else:
        selected_regions = all_regions
    selected_subjects = [subject] if subject else list(PAPER_SUBJECTS)

    # Collect registered exam_uses (including math paper-regions when available).
    registered = []
    try:
        for row in catalog(root)["exam_uses"]:
            if row["subject"] not in selected_subjects:
                continue
            if region is not None and row["region"] != region:
                continue
            if year is not None and row["year"] != year:
                continue
            if series is not None and row.get("series_id") != series:
                continue
            registered.append(row)
    except FileNotFoundError:
        pass
    if "math" in selected_subjects:
        pr_path = root / CATALOG_DIR / "paper-regions.jsonl"
        papers_path = root / CATALOG_DIR / "papers.jsonl"
        if pr_path.is_file():
            math_series = {p["id"]: p.get("series_id") for p in read_lines(papers_path)} if papers_path.is_file() else {}
            existing_keys = {(r["subject"], r["year"], r["region"], r["paper_id"]) for r in registered}
            for row in read_lines(pr_path):
                if row.get("subject") != "math" or row.get("usage_status") == "candidate_requires_independent_source":
                    continue
                sid = math_series.get(row["paper_id"])
                if region is not None and row["region_id"] != region:
                    continue
                if year is not None and row["year"] != year:
                    continue
                if series is not None and sid != series:
                    continue
                key = ("math", row["year"], row["region_id"], row["paper_id"])
                if key not in existing_keys:
                    existing_keys.add(key)
                    registered.append({
                        "subject": "math", "year": row["year"], "region": row["region_id"],
                        "paper_id": row["paper_id"], "series_id": sid, "status": "national_subject",
                    })

    # Collect ingested papers (plaintext + local bundles).
    ingested_papers = []
    seen_paper_ids = set()
    for subj in selected_subjects:
        for path, doc in documents(root, subj, include_archive=include_archive):
            if year is not None and doc["year"] != year:
                continue
            if series is not None and doc["series_id"] != series:
                continue
            if region is not None and region not in doc["regions"]:
                continue
            questions = doc["questions"]
            missing_figs = sum(1 for q in questions if q.get("missing_figure"))
            fig_needed = sum(1 for q in questions if q.get("requires_figure") or q.get("asset_refs") or q.get("missing_figure"))
            fig_present = sum(1 for q in questions if (q.get("requires_figure") or q.get("asset_refs")) and not q.get("missing_figure"))
            answers = sum(1 for q in questions if _answer_present(q.get("reviewed_answer") or q.get("answer")) and not q.get("missing_answer"))
            usable = sum(1 for q in questions if q.get("usable_for_practice"))
            ingested_papers.append({
                "id": doc["id"], "subject": subj, "year": doc["year"], "series_id": doc["series_id"],
                **({"archive_tier": "archive" if path.is_relative_to(root / ARCHIVE) else "core"} if include_archive else {}),
                "regions": list(doc["regions"]), "exam_kind": doc["exam_kind"],
                "question_count": len(questions), "expected_question_count": doc["question_count"],
                "usable_questions": usable, "answers": answers,
                "missing_numbers": list(doc.get("missing_numbers", [])),
                "missing_figures": missing_figs, "figure_required": fig_needed, "figure_present": fig_present,
            })
            seen_paper_ids.add((subj, doc["id"]))

    bundle_dir = root / BUNDLE_LOCAL
    if bundle_dir.is_dir():
        for folder in sorted(bundle_dir.glob("*")):
            if not folder.is_dir() or folder.name.startswith("."):
                continue
            _, tables, questions = read_bundle(folder)
            reg_map = {}
            for m in tables["paper-regions"]:
                reg_map.setdefault(m["paper_id"], []).append(m["region_id"])
            for p in tables["papers"]:
                subj = p["subject"]
                if subj not in selected_subjects or (subj, p["id"]) in seen_paper_ids:
                    continue
                rlist = reg_map.get(p["id"], [p.get("region_id")] if p.get("region_id") else [])
                if year is not None and p["year"] != year:
                    continue
                if series is not None and p.get("series_id") != series:
                    continue
                if region is not None and region not in rlist:
                    continue
                p_qs = [q for q in questions if q["paper_id"] == p["id"]]
                answers = sum(1 for q in p_qs if _answer_present(q.get("answer")))
                usable = sum(1 for q in p_qs if q.get("practice_reviewed") is True and q.get("conflict_severity", "minor") == "minor")
                fig_needed = sum(1 for q in p_qs if q.get("asset_refs"))
                ingested_papers.append({
                    "id": p["id"], "subject": subj, "year": p["year"], "series_id": p.get("series_id"),
                    "regions": rlist, "exam_kind": "official_exam",
                    "question_count": len(p_qs), "expected_question_count": p.get("question_count", len(p_qs)),
                    "usable_questions": usable, "answers": answers,
                    "missing_numbers": [], "missing_figures": 0,
                    "figure_required": fig_needed, "figure_present": fig_needed,
                })
                seen_paper_ids.add((subj, p["id"]))

    def rate(num, den):
        return round(num / den, 4) if den else None

    by_subject = {}
    for subj in selected_subjects:
        sp = [p for p in ingested_papers if p["subject"] == subj]
        q_total = sum(p["question_count"] for p in sp)
        u_total = sum(p["usable_questions"] for p in sp)
        a_total = sum(p["answers"] for p in sp)
        f_req = sum(p["figure_required"] for p in sp)
        f_ok = sum(p["figure_present"] for p in sp)
        by_subject[subj] = {
            "label": SUBJECTS[subj], "group": _subject_group(subj),
            "papers": len(sp), "questions": q_total, "usable_questions": u_total,
            "answers": a_total, "answer_rate": rate(a_total, q_total),
            "missing_figures": sum(p["missing_figures"] for p in sp),
            "figure_complete_rate": rate(f_ok, f_req),
            "covered_regions": sorted({r for p in sp for r in p["regions"]}),
            "covered_series": sorted({p["series_id"] for p in sp if p.get("series_id")}),
        }

    matrix = {}
    by_region = {}
    for r_entry in selected_regions:
        rname = r_entry["id"]
        matrix[rname] = {}
        r_papers = [p for p in ingested_papers if rname in p["regions"]]
        covered_subjects = []
        missing_subjects = []
        for subj in selected_subjects:
            cell_papers = [p for p in r_papers if p["subject"] == subj]
            cell_reg = [u for u in registered if u["subject"] == subj and u["region"] == rname]
            q_total = sum(p["question_count"] for p in cell_papers)
            u_total = sum(p["usable_questions"] for p in cell_papers)
            a_total = sum(p["answers"] for p in cell_papers)
            f_req = sum(p["figure_required"] for p in cell_papers)
            f_ok = sum(p["figure_present"] for p in cell_papers)
            matrix[rname][subj] = {
                "papers": len(cell_papers), "questions": q_total, "usable_questions": u_total,
                "answer_rate": rate(a_total, q_total), "figure_complete_rate": rate(f_ok, f_req),
                "registered_uses": len(cell_reg),
            }
            if cell_papers:
                covered_subjects.append(subj)
            else:
                missing_subjects.append(subj)
        by_region[rname] = {
            "code": r_entry.get("code"), "name": r_entry.get("name", rname),
            "papers": len(r_papers), "questions": sum(p["question_count"] for p in r_papers),
            "usable_questions": sum(p["usable_questions"] for p in r_papers),
            "covered_subjects": covered_subjects, "missing_subjects": missing_subjects,
        }

    # Build explicit gap lists: (1) registered exam_uses missing ingested papers; (2) incomplete papers.
    registered_gaps = []
    for u in registered:
        if u.get("status") not in ("historical_selective", "national_subject"):
            continue
        if (u["subject"], u["paper_id"]) not in seen_paper_ids:
            registered_gaps.append({
                "kind": "uncollected_registered_paper",
                "subject": u["subject"], "region": u["region"], "year": u["year"],
                "paper_id": u["paper_id"], "series_id": u.get("series_id"), "status": u.get("status"),
            })
    incomplete_papers = [
        {"kind": "incomplete_ingested_paper", "subject": p["subject"], "paper_id": p["id"],
         "year": p["year"], "series_id": p["series_id"], "regions": p["regions"],
         "missing_numbers": p["missing_numbers"], "missing_figures": p["missing_figures"],
         "unusable_questions": p["question_count"] - p["usable_questions"]}
        for p in ingested_papers
        if p["missing_numbers"] or p["missing_figures"] or p["usable_questions"] < p["question_count"]
    ]

    total_q = sum(p["question_count"] for p in ingested_papers)
    total_u = sum(p["usable_questions"] for p in ingested_papers)
    total_a = sum(p["answers"] for p in ingested_papers)
    total_freq = sum(p["figure_required"] for p in ingested_papers)
    total_fok = sum(p["figure_present"] for p in ingested_papers)
    return {
        "filters": {"subject": subject, "region": region, "year": year, "series": series},
        "summary": {
            "regions_total": len(selected_regions),
            "subjects_total": len(selected_subjects),
            "papers": len(ingested_papers),
            "questions": total_q,
            "usable_questions": total_u,
            "answers": total_a,
            "answer_rate": rate(total_a, total_q),
            "figure_required": total_freq,
            "figure_present": total_fok,
            "figure_complete_rate": rate(total_fok, total_freq),
            "registered_uses": len(registered),
            "registered_gaps_count": len(registered_gaps),
            "incomplete_papers_count": len(incomplete_papers),
        },
        "by_subject": by_subject,
        "by_region": by_region,
        "matrix": matrix,
        "gaps": {
            "registered_uncollected": registered_gaps,
            "incomplete_papers": incomplete_papers,
        },
    }


def _dispatch_single_import(target_root, input_path, markdown_path, images_path, track):
    doc = read_json(input_path)
    subject = doc.get("subject")
    require(subject in PAPER_SUBJECTS, f"未知学科：{subject}")
    if subject in CORE:
        return ingest(target_root, doc, markdown_path, images_path, track=track)
    if track or doc.get("id"):
        return import_plain(target_root, doc, markdown_path, images_path, track=track)
    return import_electronic(target_root, input_path, markdown_path, images_path)


def _prepare_dry_run_root(src_root, dst_root):
    for rel in ("data/national", "data/exam-policy.json", "data/language-blueprints.json"):
        src = src_root / rel
        if src.is_dir():
            shutil.copytree(src, dst_root / rel)
        elif src.is_file():
            dst = dst_root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
    for base in (PUBLIC, PAPER_LOCAL):
        src_base = src_root / base
        if not src_base.is_dir():
            continue
        for subj_dir in src_base.iterdir():
            if not subj_dir.is_dir():
                continue
            dst_subj = dst_root / base / subj_dir.name
            dst_subj.mkdir(parents=True, exist_ok=True)
            for jf in subj_dir.glob("*.json"):
                shutil.copyfile(jf, dst_subj / jf.name)
    src_bundles = src_root / BUNDLE_LOCAL
    if src_bundles.is_dir():
        shutil.copytree(src_bundles, dst_root / BUNDLE_LOCAL)


def import_batch(root, manifest_path, *, track=False, dry_run=False):
    """Validate and import multiple papers from a manifest; single failures never pollute other papers."""
    manifest_path = Path(manifest_path).resolve()
    raw = read_json(manifest_path)
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, dict):
        items = raw.get("items") if "items" in raw else raw.get("papers")
    else:
        items = None
    require(isinstance(items, list) and items, "批量导入清单须为非空数组或含 items/papers 列表")
    base_dir = manifest_path.parent

    def resolve_opt(val):
        if not val:
            return None
        p = Path(val)
        return p if p.is_absolute() else (base_dir / p).resolve()

    def run_against(target_root):
        results = []
        passed = 0
        failed = 0
        for index, entry in enumerate(items, 1):
            try:
                require(isinstance(entry, dict) and entry.get("input"), "清单条目缺少 input 路径")
                input_path = resolve_opt(entry["input"])
                markdown_path = resolve_opt(entry.get("markdown"))
                images_path = resolve_opt(entry.get("images"))
                item_track = entry.get("track", track)
                require(type(item_track) is bool, "track 字段须为布尔值")
                outcome = _dispatch_single_import(target_root, input_path, markdown_path, images_path, item_track)
                results.append({"index": index, "input": str(entry["input"]), "status": "ok", "result": outcome})
                passed += 1
            except (KeyError, OSError, ValueError, TypeError) as exc:
                results.append({"index": index, "input": str(entry.get("input", "") if isinstance(entry, dict) else ""),
                                "status": "error", "error": str(exc)})
                failed += 1
        return {"dry_run": dry_run, "track": track, "total": len(items),
                "passed": passed, "failed": failed, "results": results}

    if dry_run:
        with TemporaryDirectory(prefix="gaokao-batch-dryrun-") as tmp:
            sim_root = Path(tmp)
            _prepare_dry_run_root(root, sim_root)
            return run_against(sim_root)
    return run_against(root)

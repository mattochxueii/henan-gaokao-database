"""Subject-aware, versioned views over the legacy archive and national 9-subject additions."""

from contextlib import closing
from pathlib import Path
import re
import shutil
import sqlite3
from tempfile import TemporaryDirectory

from analysis_db import fingerprint
from gaokao import dumps, read_json, read_lines, require
from local_archive import public_edition, read_bundle
from subjects import CORE, HUMANITIES, SCIENCES, SELECTIVES, SUBJECTS

DATA = Path("data/national/multisubject")
EXAM_USES_DIR = Path("data/national/exam-uses")
CATALOG_DIR = Path("data/national/catalog")
LOCAL = Path(".local-data/subject-imports")
HASH = re.compile(r"[0-9a-f]{64}\Z")
EXAM_SYSTEMS = ("new-3+1+2", "new-3+3", "legacy-3+x")
SELECTIVE_SYSTEMS = ("new-3+1+2", "new-3+3")


def regions_catalog(root):
    path = root / CATALOG_DIR / "regions.jsonl"
    if not path.is_file():
        return []
    return list(read_lines(path))


def region_code(root, region):
    for row in regions_catalog(root):
        if row["id"] == region or row.get("name") == region:
            return row.get("code")
    return None


def _normalize_exam_use(entry):
    subject = entry.get("subject")
    year = entry.get("year")
    paper_id = entry.get("paper_id")
    system = entry.get("exam_system_id")
    require(subject in SUBJECTS and type(year) is int and 1952 <= year <= 2200 and paper_id,
            f"用卷记录缺少合法学科、年份或试卷 ID：{entry}")
    require(system in EXAM_SYSTEMS, f"不支持的考制类型：{system}")
    raw_regions = entry.get("regions")
    raw_region = entry.get("region")
    if raw_regions is not None:
        require(isinstance(raw_regions, list) and raw_regions
                and len(raw_regions) == len(set(raw_regions))
                and all(isinstance(r, str) and r.strip() for r in raw_regions),
                f"联考/适用地区列表无效：{paper_id}")
        if raw_region is not None:
            require(raw_region in raw_regions, f"用卷单省字段与多省列表冲突：{paper_id}")
        target_regions = list(raw_regions)
    else:
        require(isinstance(raw_region, str) and raw_region.strip(), f"用卷记录缺少地区：{paper_id}")
        target_regions = [raw_region]
    return [{**entry, "region": r, "regions": target_regions} for r in target_regions]


def catalog(root):
    base_path = root / DATA / "catalog.json"
    ext_dir = root / EXAM_USES_DIR
    ext_files = sorted(ext_dir.glob("*.json")) if ext_dir.is_dir() else []
    if base_path.is_file():
        raw_base = read_json(base_path)
        require(raw_base["version"] == 1, "学科目录版本不符")
    elif ext_files:
        raw_base = {"version": 1, "entities": {}, "exam_uses": []}
    else:
        raw_base = read_json(base_path)  # Raise FileNotFoundError as before when nothing exists.
    entities = {kind: list(records) for kind, records in raw_base.get("entities", {}).items()}
    entity_index = {(kind, row["id"]): row for kind, records in entities.items() for row in records}
    exam_uses = []
    seen_uses = {}

    def ingest_uses(rows, source_label):
        for entry in rows:
            for expanded in _normalize_exam_use(entry):
                key = (expanded["subject"], expanded["year"], expanded["region"], expanded["paper_id"])
                require(key not in seen_uses,
                        f"用卷实证目录存在重复或冲突记录：{key}（来源：{seen_uses.get(key)} 与 {source_label}）")
                seen_uses[key] = source_label
                exam_uses.append(expanded)

    ingest_uses(raw_base.get("exam_uses", []), "multisubject/catalog.json")
    for path in ext_files:
        ext = read_json(path)
        require(isinstance(ext, dict) and ext.get("version") == 1, f"扩展用卷目录版本不符：{path.name}")
        for kind, records in ext.get("entities", {}).items():
            target = entities.setdefault(kind, [])
            for row in records:
                ekey = (kind, row["id"])
                if ekey in entity_index:
                    require(entity_index[ekey] == row, f"扩展目录实体冲突：{kind}:{row['id']}（{path.name}）")
                else:
                    entity_index[ekey] = row
                    target.append(row)
        ingest_uses(ext.get("exam_uses", []), path.name)
        for row in ext.get("series_confirmations", []):
            key = (row["subject"], row["year"], row["region"], row["paper_id"])
            match = next((item for item in exam_uses if
                          (item["subject"], item["year"], item["region"], item["paper_id"]) == key), None)
            require(match and match["status"] == "national_subject" and not match.get("series_id")
                    and row.get("series_id") and row.get("evidence")
                    and all(("Source", ref) in entity_index for ref in row["evidence"]),
                    f"补证必须指向已登记但尚未确认卷系的用卷记录：{key}")
            match.update(series_id=row["series_id"], evidence=list(dict.fromkeys(match["evidence"] + row["evidence"])),
                         scope_note="已根据该年度分科用卷资料补证。")
    return {"version": 1, "entities": entities, "exam_uses": exam_uses}


def use(root, subject, region, year, *, series=None):
    items = [x for x in catalog(root)["exam_uses"] if
             (x["subject"], x["region"], x["year"]) == (subject, region, year)
             and (series is None or x.get("series_id") == series)]
    if subject == "math" and not items:
        # Math keeps its existing provincial usages, tracks and series IDs.
        folder = root / "data/national/catalog/paper-regions.jsonl"
        if folder.is_file():
            paper_series = {}
            papers_file = root / "data/national/catalog/papers.jsonl"
            if papers_file.is_file():
                for p in read_lines(papers_file):
                    paper_series[p["id"]] = p.get("series_id")
            items = [
                ({**x, "series_id": paper_series.get(x["paper_id"])} if x["paper_id"] in paper_series and "series_id" not in x else x)
                for x in read_lines(folder)
                if (x["subject"], x["region_id"], x["year"]) == ("math", region, year)
                and x["usage_status"] != "candidate_requires_independent_source"
                and (series is None or paper_series.get(x["paper_id"]) == series)
            ]
        else:
            src_cat = root / "data/national/source-catalog.jsonl"
            if src_cat.is_file():
                for p in read_lines(src_cat):
                    if p["subject"] == "math" and p["year"] == year and (series is None or p.get("series_id") == series):
                        items.extend({**p, **u} for u in p["regions"]
                                     if u["region_id"] == region and
                                     u["usage_status"] != "candidate_requires_independent_source")
    require(items, f"未登记该年度、地区和科目的用卷证据：{region} {year} {subject}")
    return items


def science_evidence(root, subject, year, number=None, *, region="河南"):
    require(subject in SCIENCES, "该入口仅查询理科逐题证据")
    use(root, subject, region, year)
    path = root / DATA / f"{subject}-evidence.json"
    require(path.is_file(), "该学科逐题证据目录尚未安装")
    document = read_json(path)
    papers = [p for p in document["papers"] if (p["year"], p["region"]) == (year, region)]
    require(len(papers) == 1, "该地区和年度暂无逐题证据")
    items = [q for q in document["items"] if (q["year"], q["region"]) == (year, region)
             and (number is None or q["number"] == number)]
    require(items, "未登记该题号")
    return {"paper": papers[0], "items": items}


def physics_evidence(root, year, number=None, *, region="河南"):
    return science_evidence(root, "physics", year, number, region=region)


def science_record(root, row):
    subject = row["subject"]
    if subject not in SCIENCES:
        return None
    path = root / DATA / f"{subject}-evidence.json"
    if not path.is_file():
        return None
    return next((item for item in read_json(path)["items"] if item["paper_id"] == row["paper_id"]
                 and item["number"] == row["number"]), None)


def practice_tier(row, historical):
    # A local clean transcription can resolve an old candidate-page gap. An explicitly
    # material or unresolved conflict on the current version still excludes that version.
    usable = row.get("practice_reviewed") is True and row.get("conflict_severity", "minor") == "minor"
    blocked = row.get("review_status") == "quarantined" or row.get("conflict_severity") == "material"
    blocked |= not usable and (historical or {}).get("state") == "quarantined"
    note = row.get("conflict_note")
    if not note and historical and historical.get("state") == "quarantined":
        note = "先前候选存在冲突或缺项；详见逐题证据，当前版本单独判定。"
    return {"usable_for_practice": usable and not blocked,
            "strict_official_verified": usable and not blocked and bool(row.get("official_page_sha256")),
            "conflict_note": note, "review_status": "quarantined" if blocked else
            "practice_reviewed" if usable else "local_unreviewed"}


def import_selective(root, bundle):
    """Admit locally owned selective-exam copies (6 subjects, 3+1+2 / 3+3, single or joint province)."""
    manifest, tables, rows = read_bundle(bundle, check_files=True)
    require(manifest["distribution"] == "local-only" and
            manifest["version_scheme"] == "normalized-question", "真题导入须为绑定题面版本的本地资料包")
    sources = {s["id"]: s for s in tables["sources"]}
    papers = {p["id"]: p for p in tables["papers"]}
    uses = tables["paper-regions"]
    require(papers and all(p["subject"] in SELECTIVES for p in papers.values()),
            "本入口仅接收六门选考科目（物理、化学、生物学、思想政治、历史、地理）")
    for p in papers.values():
        matches = [m for m in uses if m["paper_id"] == p["id"]]
        require(len(matches) >= 1 and len({m.get("region_id") for m in matches}) == len(matches),
                "每份选择性考试卷须绑定至少一个且不重复的有证据地区")
        require(p.get("exam_system_id") in SELECTIVE_SYSTEMS, "选考真题导入仅允许 new-3+1+2 或 new-3+3 考制")
        for m in matches:
            require(m.get("subject") == p["subject"] and m.get("year") == p["year"]
                    and m.get("exam_system_id") == p.get("exam_system_id")
                    and m.get("exam_system_id") in SELECTIVE_SYSTEMS,
                    "试卷与学科、年份或制度映射冲突")
            if len(matches) == 1 and p.get("region_id") is not None:
                require(m.get("region_id") == p.get("region_id"), "试卷与适用地区映射冲突")
            if p.get("regions") is not None:
                require(m.get("region_id") in p["regions"], "联考试卷与适用地区映射冲突")
            match = next((e for e in use(root, p["subject"], m["region_id"], p["year"])
                          if e.get("paper_id") == p["id"] and e["series_id"] == p["series_id"]
                          and e["status"] == "historical_selective"), None)
            require(match and m.get("evidence"), "地区、年份与省级/联考卷型不能从考试制度推断")
    quarantined = 0
    for q in rows:
        source = sources[q["source_locator"]["source_id"]]
        require(source.get("rights") == "local_copy_authorized" and source.get("rights_basis"),
                "需记录该原文副本的合法取得与本地处理依据")
        require(type(q.get("content_complete")) is bool and q["content_complete"],
                "完整题面包缺少完整性证明")
        evidence = science_record(root, q)
        tier = practice_tier(q, evidence)
        blocked = tier["review_status"] == "quarantined"
        if official_sha := q.get("official_page_sha256"):
            require(source.get("authority") == "official" and source.get("url", "").startswith("https://")
                    and q["source_locator"].get("page")
                    and any(a.get("sha256") == official_sha and a.get("role") == "official_page"
                            for a in q["asset_refs"]), "官方分级须绑定官方来源、原页与图像校验值")
        quarantined += int(blocked)
        if evidence and not blocked:
            require(evidence["verification"]["figure"] == "not_required"
                    or any(a.get("role") != "official_page" for a in q["asset_refs"]),
                    "本题在来源记录中包含必要图表，请随全文提供")
        require(q["answer"] is not None and q["answer"] != "" and q["answer"] != {},
                "缺少已绑定的答案")
    dst = root / LOCAL / manifest["dataset_id"]
    require(not dst.exists(), "资料包 ID 已存在")
    conflicts = {(r["paper_id"], r["number"]) for r in all_selective_rows(root) if r["record_type"] == "full_text"}
    require(not conflicts.intersection((r["paper_id"], r["number"]) for r in rows), "同卷题号已有本地原文")
    require(not any(Path(f["path"]).suffix.lower() in (".key", ".env", ".enc", ".part")
                    for f in manifest["files"]), "资料包含敏感文件")
    dst.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".intake-", dir=dst.parent) as folder:
        staging = Path(folder) / "data"
        shutil.copytree(bundle, staging)
        read_bundle(staging, check_files=True)
        staging.rename(dst)
    return {"installed": len(rows), "quarantined": quarantined}


def import_science(root, bundle):
    """Backward-compatible entry point delegating to generalized selective intake."""
    return import_selective(root, bundle)


def all_selective_rows(root):
    from core.paper_intake import research as plaintext_research

    path = root / DATA / "research-samples.json"
    rows = list(read_json(path)) if path.is_file() and not public_edition(root) else []
    for subject in SELECTIVES:
        for kind in ("official_exam", "adaptation_exam"):
            for q in plaintext_research(root, subject, limit=None, exam_kind=kind, include_incomplete=True):
                rows.append({
                    **q, "source_url": q["source"]["url"], "rights": "private_research",
                    "answer_version_sha256": q["version_sha256"],
                    "review_status": ("practice_readable" if q["usable_for_practice"] else "quarantined"),
                    "strict_official_verified": False,
                })
    for p in sorted((root / LOCAL).glob("*")):
        if not p.is_dir() or p.name.startswith("."):
            continue
        _, tables, questions = read_bundle(p)
        regions_map = {}
        for m in tables["paper-regions"]:
            regions_map.setdefault(m["paper_id"], []).append(m["region_id"])
        series_map = {paper["id"]: paper.get("series_id") for paper in tables["papers"]}
        sources = {s["id"]: s for s in tables["sources"]}
        for q in questions:
            source = sources[q["source_locator"]["source_id"]]
            rlist = regions_map[q["paper_id"]]
            rows.append({
                **q, "region": rlist[0], "regions": rlist,
                "series_id": series_map.get(q["paper_id"]),
                "source_url": source.get("url"),
                "rights": source["rights"], "record_type": "full_text",
                "local_bundle_path": p.relative_to(root).as_posix(),
                "answer_version_sha256": q["version_sha256"],
                **practice_tier(q, science_record(root, q)),
            })
    for row in rows:
        require(row["subject"] in SELECTIVES and HASH.fullmatch(row["version_sha256"]), "题面版本或学科无效")
        if row.get("answer") is not None:
            require(row["answer_version_sha256"] == row["version_sha256"], "答案与题目版本不符")
    return rows


def all_science_rows(root):
    return all_selective_rows(root)


def query(root, subject, *, year=None, region=None, topic=None, limit=10,
          verified_only=False, strict=False, official_only=False, series=None):
    require(subject in SUBJECTS and type(limit) is int and limit > 0, "学科或数量无效")
    require(not official_only or subject in SELECTIVES, "官方原页分级适用于六门选考科目")
    require(not strict or subject == "chemistry", "严格逐题证据模式当前支持化学")
    if subject == "math":
        from subjects.math import research
        rows = research(root, year=year, region=region, topic=topic, limit=limit, verified_only=verified_only)
        if series:
            rows = [r for r in rows if r.get("series_id") == series]
        return rows[:limit]
    if subject in ("chinese", "english"):
        from core.paper_intake import research as plaintext_research
        return plaintext_research(root, subject, year=year, region=region, topic=topic,
                                  limit=limit, verified_only=verified_only, series=series)
    result = []
    for q in all_selective_rows(root):
        if (q["subject"] != subject or q.get("exam_kind") == "adaptation_exam"
                or (year is not None and q["year"] != year)
                or (region and region != q.get("region") and region not in q.get("regions", ()))
                or (series and q.get("series_id") != series)):
            continue
        if q.get("review_status") == "quarantined" or verified_only and q.get("review_status") not in (
            "source_and_solution_reviewed", "independently_solved_summary", "practice_reviewed",
        ):
            continue
        if official_only and not q.get("strict_official_verified"):
            continue
        if strict:
            evidence = science_record(root, q) or {}
            if (q["record_type"] != "semantic_summary" or evidence.get("state") != "candidate_strict_reviewed"
                    or evidence.get("summary_version_sha256") != q["version_sha256"]):
                continue
        if topic and not any(topic in str(q.get(field, "")) for field in ("topic", "features", "stem")):
            continue
        result.append(q)
    unique = {}
    for q in sorted(result, key=lambda q: q["record_type"] != "full_text"):
        unique.setdefault((q["year"], q["paper_id"], q["number"]), q)
    return [unique[k] for k in sorted(unique)][:limit]


def rebuild(root, output, *, include_archive=True):
    """Materialize a disposable relational index without mutating the source archive."""
    import os
    require(not output.exists(), "索引路径已存在")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        built = Path(tmp) / "index.sqlite"
        report = _build_index(root, built, include_archive)
        try:
            os.link(built, output)
        except FileExistsError:
            raise ValueError("索引路径已存在") from None
        except OSError:
            # Volumes without hard links still support exclusive creation.
            with output.open("xb") as dest:
                try:
                    with built.open("rb") as src:
                        shutil.copyfileobj(src, dest)
                except OSError:
                    dest.close()
                    output.unlink()
                    raise
    return report


def _build_index(root, output, include_archive):
    from core.paper_intake import research as plaintext_research
    from national_db import available as math_available, rows as math_archive
    selective = all_selective_rows(root)
    languages = []
    for subject in ("chinese", "english"):
        for kind in ("official_exam", "adaptation_exam"):
            for q in plaintext_research(root, subject, limit=None, exam_kind=kind, include_incomplete=True):
                languages.append({
                    **q,
                    "review_status": ("practice_readable" if q["usable_for_practice"] else "quarantined"),
                })
    from math_calibration import grade
    math_ready = math_available(root)
    math = [x for x in math_archive(root) if x["subject"] == "math"] if math_ready else []
    source_data = catalog(root)
    from core.syllabus_tagging import metadata
    from core.paper_intake import PAPER_SUBJECTS
    plain = []
    for subject in PAPER_SUBJECTS:
        plain.extend(plaintext_research(root, subject, limit=None, include_incomplete=True, exam_kind=None,
                                        include_archive=include_archive, with_metadata=True))
    schema = """
CREATE TABLE subject(id TEXT PRIMARY KEY,label TEXT NOT NULL);
CREATE TABLE entity(kind TEXT, id TEXT, payload TEXT NOT NULL, PRIMARY KEY(kind,id));
CREATE TABLE exam_use(subject TEXT REFERENCES subject(id), year INTEGER, region TEXT,
    series_id TEXT, paper_id TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(subject,year,region,paper_id));
CREATE TABLE question(id TEXT, master_id TEXT, paper_id TEXT, subject TEXT REFERENCES subject(id),
    year INTEGER, number INTEGER, version TEXT NOT NULL, state TEXT, payload TEXT NOT NULL,
    archive_tier TEXT NOT NULL, primary_topic TEXT, syllabus_status TEXT, content_fingerprint TEXT, PRIMARY KEY(id,version));
CREATE TABLE answer(question_id TEXT, version TEXT, payload TEXT NOT NULL, PRIMARY KEY(question_id,version),
    FOREIGN KEY(question_id,version) REFERENCES question(id,version));
CREATE INDEX question_topic ON question(subject,primary_topic,syllabus_status,year);
CREATE INDEX question_syllabus ON question(subject,syllabus_status);
CREATE INDEX question_fingerprint ON question(content_fingerprint);
CREATE TABLE question_tag(tag TEXT, question_id TEXT, version TEXT, PRIMARY KEY(tag,question_id,version),
    FOREIGN KEY(question_id,version) REFERENCES question(id,version));
CREATE INDEX question_subject_year ON question(subject,year,paper_id,number);
"""
    entities = source_data["entities"]
    for subject in SCIENCES:
        evidence = root / DATA / f"{subject}-evidence.json"
        if evidence.is_file():
            entities[subject.title() + "SourceIndex"] = [
                {**q, "id": f'{q["paper_id"]}:evidence:{q["number"]:02}'} for q in read_json(evidence)["items"]
            ]
    index = root / DATA / "generated-index.json"
    if index.is_file():
        for kind, records in read_json(index).items():
            entities.setdefault(kind, []).extend(records)
    math_targets = root / "forecast/targets.json"
    if math_targets.is_file():
        entities.setdefault("ForecastTarget", []).extend({**x, "subject": "math"} for x in read_json(math_targets)["targets"])
    for snapshot in sorted((root / "forecast/frozen").glob("*.json")):
        doc = read_json(snapshot)
        if "payload" in doc and fingerprint(doc["payload"]) == doc.get("payload_sha256"):
            entities.setdefault("Forecast", []).append({"id": snapshot.stem, "subject": "math", "payload": doc["payload"],
                                                        "version": doc["payload_sha256"]})
    with closing(sqlite3.connect(output)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript(schema)
        db.executemany("INSERT INTO subject VALUES (?,?)", SUBJECTS.items())
        for kind, records in entities.items():
            db.executemany("INSERT OR IGNORE INTO entity VALUES (?,?,?)", [(kind, x["id"], dumps(x)) for x in records])
        for m in source_data["exam_uses"]:
            db.execute("INSERT INTO exam_use VALUES (?,?,?,?,?,?)",
                       (m["subject"], m["year"], m["region"], m.get("series_id"), m["paper_id"], dumps(m)))
        for name, kind in (("series", "ExamSeries"), ("regions", "Region"), ("systems", "ExamSystem"), ("curricula", "Curriculum")):
            cat_file = root / "data/national/catalog" / (name + ".jsonl")
            if cat_file.is_file():
                for row in read_lines(cat_file):
                    db.execute("INSERT OR IGNORE INTO entity VALUES (?,?,?)", (kind, row["id"], dumps(row)))
        math_series = {}
        math_papers = root / "data/national/catalog/papers.jsonl"
        paper_sources = (
            [p for p in (math_papers, root / "data/national/catalog/legacy-papers.jsonl") if p.is_file()]
            if math_papers.is_file()
            else [p for p in (root / "data/national/source-catalog.jsonl",) if p.is_file()]
        )
        for path in paper_sources:
            for row in read_lines(path):
                db.execute("INSERT OR IGNORE INTO entity VALUES (?,?,?)", ("Paper", row["id"], dumps(row)))
                math_series[row["id"]] = row["series_id"]
                if path.name == "source-catalog.jsonl" and row["subject"] == "math":
                    for usage in row["regions"]:
                        db.execute("INSERT OR IGNORE INTO exam_use VALUES (?,?,?,?,?,?)",
                                   ("math", row["year"], usage["region_id"], row["series_id"], row["id"], dumps(usage)))
        paper_regions = root / "data/national/catalog/paper-regions.jsonl"
        if paper_regions.is_file():
            for row in read_lines(paper_regions):
                if row["subject"] == "math":
                    db.execute("INSERT OR IGNORE INTO exam_use VALUES (?,?,?,?,?,?)",
                               ("math", row["year"], row["region_id"], math_series.get(row["paper_id"]), row["paper_id"], dumps(row)))
        by_version = {}
        for row in [*math, *selective, *languages, *plain]:
            key = row.get("occurrence_id", row["id"]), row["version_sha256"]
            by_version.setdefault(key, {}).update(row)
        for q in by_version.values():
            identity = q.get("occurrence_id", q["id"])
            version = q["version_sha256"]
            if not q.get("content_fingerprint"):
                derived = (metadata(q["subject"], q) if q.get("stem") else
                           {"primary_topic": q.get("topic"), "syllabus_status": None,
                            "content_fingerprint": None, "knowledge_tags": []})
                q = {**q, **derived}
            status = grade(q) if q["subject"] == "math" else q.get("review_status", "practice_readable" if q.get("usable_for_practice") else "quarantined")
            db.execute("INSERT INTO question VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (identity, q.get("question_id", q["id"]), q["paper_id"], q["subject"], q["year"], q["number"],
                        version, status, dumps({k: v for k, v in q.items() if k != "answer"}),
                        q.get("archive_tier","core"), q["primary_topic"], q["syllabus_status"], q["content_fingerprint"]))
            db.executemany("INSERT INTO question_tag VALUES (?,?,?)",
                           [(tag, identity, version) for tag in q["knowledge_tags"]])
            if q.get("answer") is not None:
                db.execute("INSERT INTO answer VALUES (?,?,?)", (identity, version, dumps(q["answer"])))
            for key, kind in (("national_analysis", "Analysis"), ("calibration", "Verification"), ("verification", "Verification")):
                if q.get(key):
                    db.execute("INSERT OR REPLACE INTO entity VALUES (?,?,?)",
                               (kind, identity, dumps({"subject": q["subject"], "version": version, "record": q[key]})))
        science_count = sum(1 for q in selective if q["subject"] in SCIENCES)
        humanities_count = sum(1 for q in selective if q["subject"] in HUMANITIES)
        report = {"subjects": len(SUBJECTS), "math": len(math), "science": science_count,
                  "humanities": humanities_count, "selective": len(selective), "languages": len(languages),
                  "archive_questions": sum(q.get("archive_tier") == "archive" for q in plain),
                  "math_archive_available": math_ready,
                  "math_version_binding": fingerprint(sorted((q["occurrence_id"], q["version_sha256"]) for q in math))
                                         if math_ready else None,
                  "foreign_keys_valid": not list(db.execute("PRAGMA foreign_key_check"))}
        require(report["foreign_keys_valid"], "关系索引校验失败")
    return report

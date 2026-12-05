"""Plain-text paper store shared by research and authoring across all 9 subjects."""
from pathlib import Path
from collections import Counter
from urllib.parse import urlsplit
import re
import shutil

from analysis_db import fingerprint
from gaokao import digest, intake_lock, read_json, relative_path, require
from storage import atomic_json
from subjects import CORE, HUMANITIES, SCIENCES, SELECTIVES

PAPER_SUBJECTS = (*CORE, *SELECTIVES)
PUBLIC = Path("data/papers")
ARCHIVE = Path("data/archive")
ERA_CUTOFFS = {"math": 2010, "physics": 2013, "chemistry": 2013, "biology": 2013,
               "chinese": 2015, "history": 2015, "geography": 2015, "english": 2014, "politics": 2021}
LOCAL = Path(".local-data/papers")
SAFE_ID = re.compile(r"[a-z0-9][a-z0-9-]{2,99}\Z")


def archive_questions(questions):
    """Remove only derivatives from a comparison with the old local math snapshot."""
    normalized = []
    for q in questions:
        row = {**q, "asset_refs": [{k: v for k, v in asset.items() if k not in ("plaintext_path", "plaintext_sha256")}
                                   for asset in q.get("asset_refs", [])]}
        if row.pop("practice_review", None):
            row["usable_for_practice"] = False
        normalized.append(row)
    return normalized


def listening_fingerprint(doc):
    return fingerprint({key: doc[key] for key in
                        ("listening_groups", "listening_transcript", "listening_source")})


def documents(root, subject, *, include_archive=False):
    by_id = {}
    for base in ((PUBLIC, LOCAL, ARCHIVE) if include_archive else (PUBLIC, LOCAL)):
        folder = root / base / subject
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.json")):
            doc = read_json(path)
            require(doc["subject"] == subject and doc["content_sha256"] == fingerprint(doc["questions"]),
                    "明文库校验失败：" + str(path))
            if base == ARCHIVE:
                require(path.stem == doc["id"], "归档文件名与试卷标识不符")
            if "listening_sha256" in doc:
                require(doc["listening_sha256"] == listening_fingerprint(doc),
                        "听力文本或来源校验失败：" + str(path))
            if prior := by_id.get(doc["id"]):
                previous = prior[1]
                same = previous["content_sha256"] == doc["content_sha256"]
                if not same and previous.get("compatibility") == doc.get("compatibility") == "national-math-v1":
                    same = archive_questions(previous["questions"]) == archive_questions(doc["questions"])
                require(prior[0].is_relative_to(root / PUBLIC) and base == LOCAL and same,
                        "重复或冲突的明文试卷：" + doc["id"])
                continue
            by_id[doc["id"]] = (path, doc)
    return list(by_id.values())


def _stage_images(names, captions_map, images_dir, assets):
    refs = []
    for name in names:
        require(images_dir is not None, "须指定本地图件目录")
        image = relative_path(images_dir, name)
        require(image.is_file() and not image.is_symlink() and image.suffix.lower() in (".png", ".jpg", ".jpeg")
                and image.stat().st_size <= 2_000_000, "只接受轻量PNG/JPEG图件")
        from PIL import Image
        with Image.open(image) as img:
            require(img.format in ("PNG", "JPEG"), "题图格式不符")
            img.verify()
        sha = digest(image)
        file = "assets/" + sha + image.suffix.lower()
        assets[file] = image
        ref = {"path": file, "sha256": sha}
        if caption := (captions_map or {}).get(name):
            ref["caption"] = caption
        refs.append(ref)
    return refs


def _passage_text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return value.get("text") or ""
    return ""


def _syllabus_context(doc, passage):
    return {"year": doc["year"], "passage_text": _passage_text(passage),
            "passage_meta": passage if isinstance(passage, dict) else None,
            "optional_groups": doc.get("optional_groups", [])}


def ingest(root, doc, markdown=None, images=None, *, track=False, archive=False, allow_pre_cutoff=False):
    (root / "data/metadata").mkdir(parents=True, exist_ok=True)
    with intake_lock(root):
        return _ingest(root, doc, markdown, images, track, archive, allow_pre_cutoff)


def _ingest(root, doc, markdown, images, track, archive, allow_pre_cutoff):
    from core.science_intake import markdown_questions, validate_plain_identity, validate_plain_question
    doc = {**doc}
    subject, year, identifier = doc["subject"], doc["year"], doc["id"]
    selective = subject in SELECTIVES
    require(subject in PAPER_SUBJECTS and SAFE_ID.fullmatch(identifier) and type(year) is int and 1952 <= year <= 2100,
            "明文卷须有合法的学科、年份及稳定ID")
    require(not archive or allow_pre_cutoff or year >= ERA_CUTOFFS[subject], "年份早于该学科归档基准线")
    require(doc["exam_kind"] in ("official_exam", "adaptation_exam"), "适应性演练须单独分类")
    require(doc["series_id"] and doc["title"] and isinstance(doc["regions"], list) and doc["regions"],
            "缺卷系、卷名或适用地区")
    source = dict(doc["source"])
    url = urlsplit(source["url"])
    require(source["title"].strip() and url.scheme in ("http", "https") and url.hostname,
            "缺少来源标题或可追溯网址")
    source["rights_basis"] = "仅用于个人学习与教研归档"
    doc["source"] = source
    require(not any(p for base in (PUBLIC, LOCAL, ARCHIVE) for p in (root / base).glob("*/" + identifier + ".json")), "该试卷已导入")
    if not archive:
        require(all(d["id"] != identifier for _, d in documents(root, subject)), "该试卷已导入")
    if archive:
        require(re.fullmatch(r"[a-f0-9]{64}", source.get("sha256", ""))
                or re.fullmatch(r"[a-f0-9]{40}", source.get("git_blob_sha", "")), "历史卷缺来源文件哈希")
    questions = doc["questions"]
    from_text = markdown_questions(markdown) if markdown else {}
    require(not markdown or set(from_text) == {q["number"] for q in questions}, "Markdown题号不匹配")
    first = 21 if subject == "english" and doc.get("written_only") is True and questions and questions[0]["number"] == 21 else 1
    require(type(doc["question_count"]) is int and doc["question_count"] > 0, "缺少已核题数")
    numbers = list(range(first, first + doc["question_count"]))
    missing = doc.get("missing_numbers", [])
    require(isinstance(missing, list) and (not missing or selective) and missing == sorted(set(missing))
            and all(type(n) is int and n in numbers for n in missing), "缺题清单无效")
    require(questions and [q["number"] for q in questions] == [n for n in numbers if n not in missing],
            "题号与已核题量或缺题清单不符")
    if selective and not archive:
        validate_plain_identity(root, doc)
    if subject in ("chinese", "english") and doc["exam_kind"] == "official_exam":
        from core.language_workflow import series_blueprint
        bp_path = root / "data/language-blueprints.json"
        if bp_path.is_file():
            historical, _, _ = series_blueprint(root, subject, doc["series_id"])
            if str(year) in historical:
                scores = [x for section in historical[str(year)]["sections"] for x in section["scores"]]
                require([q["points"] for q in questions] == scores[first - 1:], "该卷题量或逐题分值与历史蓝图不符")
    doc["distribution"] = "private-research" if track or archive else "local-only"
    path = root / (ARCHIVE if archive else PUBLIC if track else LOCAL) / subject / (identifier + ".json")
    raw_passages = doc.get("passages", {})
    require(isinstance(raw_passages, dict), "阅读材料必须为字典映射")
    assets = {}
    passages = {}
    for pkey, pval in raw_passages.items():
        if isinstance(pval, str):
            require(bool(pval.strip()), "阅读材料必须完整")
            passages[pkey] = pval
        elif isinstance(pval, dict) and selective:
            pcopy = {**pval}
            p_refs = _stage_images(pcopy.pop("images", []), pcopy.pop("image_captions", None), images, assets)
            if p_refs:
                pcopy["asset_refs"] = p_refs
            require(bool((pcopy.get("text") or "").strip()) or bool(p_refs) or bool(pcopy.get("table")),
                    "共享材料须包含完整文字、图件或表格")
            passages[pkey] = pcopy
        else:
            require(False, "阅读材料必须完整")
    if passages or "passages" in doc:
        doc["passages"] = passages
    require(subject != "english" or doc.get("listening_transcript") or doc.get("written_only") is True,
            "英语完整卷缺听力文本")
    normalized = []
    for raw in questions:
        q = {**raw, **from_text.get(raw["number"], {})}
        answer = q.get("answer")
        answer_missing = answer in (None, "", {}, [])
        require(isinstance(q["stem"], str) and q["stem"].strip()
                and (not answer_missing or ((selective or archive) and q.get("missing_answer") is True))
                and ((type(q["points"]) in (int, float) and q["points"] > 0)
                     or ((selective or archive) and q["points"] is None and q.get("missing_points") is True)),
                "题面、答案或分值不完整")
        require(not q.get("passage") or q["passage"] in passages, "缺共享阅读材料")
        require(q.get("position") or q.get("page"), "须提供原题来源定位")
        options = q.get("options", {})
        raw_passage = passages.get(q.get("passage"))
        if selective:
            passage_text = _passage_text(raw_passage)
            if isinstance(raw_passage, dict) and raw_passage.get("table"):
                passage_text += " ".join(str(row) for row in raw_passage["table"].get("rows", []))
            validate_plain_question(q, answer_missing, passage_text)
        elif q["kind"] == "single_choice":
            require(isinstance(options, dict) and len(options) >= 3 and (answer_missing and archive or answer in options)
                    and all(isinstance(o, str) and o.strip() for o in options.values()), "客观题缺选项或答案无效")
        refs = _stage_images(q.pop("images", []), q.pop("image_captions", None), images, assets)
        solution_refs = _stage_images(q.pop("solution_images", []), q.pop("solution_image_captions", None),
                                      images, assets)
        if solution_refs:
            q["solution_asset_refs"] = solution_refs
        if (selective or archive) and q.get("requires_figure") and not refs:
            # Shared passage figure may satisfy requires_figure if present on the passage.
            if not (isinstance(raw_passage, dict) and raw_passage.get("asset_refs")):
                q["missing_figure"] = True
        else:
            require(selective or archive or not q.get("requires_figure") or refs, "缺必要图件")
        q.update(asset_refs=refs, id=f'{identifier}:q{q["number"]:03d}',
                 usable_for_practice=q.get("conflict_severity") != "material"
                 and not ((archive or selective) and (q.get("missing_figure") or q.get("missing_answer") or
                                         (q.get("missing_points") and not (archive and subject == "math" and q.get("source_points_unreported"))) or q.get("incomplete_text"))),
                 source_and_solution_reviewed=False)
        normalized.append(q)
    actual = sum(q["points"] or 0 for q in normalized)
    if "optional_groups" in doc:
        require(archive and isinstance(doc["optional_groups"], list), "选考分组仅适用于历史归档")
        scores = {q["number"]: q["points"] for q in normalized}
        grouped = set()
        for group in doc["optional_groups"]:
            nums, choose = group["numbers"], group["choose"]
            require(isinstance(nums, list) and all(type(n) is int and n in scores for n in nums)
                    and len(set(nums)) == len(nums) and not grouped.intersection(nums)
                    and type(choose) is int and 0 < choose < len(nums)
                    and scores[nums[0]] and len({scores[n] for n in nums}) == 1, "选考题须互斥且同分")
            actual -= (len(nums) - choose) * scores[nums[0]]
            grouped.update(nums)
    unknown_points = missing or any(q.get("missing_points") for q in normalized)
    require((archive and unknown_points and doc["points"] is None) or (actual < doc["points"] if unknown_points else actual == doc["points"]), "分值总和不符")
    for q in normalized:
        if archive or selective:
            from core.syllabus_tagging import metadata
            context = _syllabus_context(doc, passages.get(q.get("passage")))
            q.update(metadata(subject, {**q, **context}, len(numbers)))
        q["version_sha256"] = fingerprint(q)
    doc["questions"] = normalized
    doc["content_sha256"] = fingerprint(normalized)
    require(not archive or all(p.endswith(".png") for p in assets), "归档题图须转换为轻量 PNG")
    for file, image in assets.items():
        dest = path.parent / file
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            shutil.copyfile(image, dest)
        require(digest(dest) == digest(image), "题图校验失败")
    atomic_json(path, doc)
    return {"installed": len(normalized), "path": path.relative_to(root).as_posix(),
            "eligible": sum(q["usable_for_practice"] for q in normalized)}


def research(root, subject, *, year=None, region=None, topic=None, limit=10,
             verified_only=False, exam_kind="official_exam", exclude_compatible_math=False,
             include_incomplete=False, paper_id=None, series=None, include_archive=False, year_from=None, year_to=None, with_metadata=False):
    from national_quality import practice_view

    result = []
    for path, doc in documents(root, subject, include_archive=include_archive):
        if exclude_compatible_math and doc.get("compatibility") == "national-math-v1":
            continue
        if ((year is not None and doc["year"] != year) or (region and region not in doc["regions"])
                or (year_from is not None and doc["year"] < year_from) or (year_to is not None and doc["year"] > year_to)
                or (series and doc["series_id"] != series)
                or (exam_kind and doc["exam_kind"] != exam_kind) or (paper_id and doc["id"] != paper_id)):
            continue
        for q in doc["questions"]:
            if ((not include_incomplete and not q.get("usable_for_practice", False))
                    or (verified_only and not q.get("source_and_solution_reviewed"))):
                continue
            if topic and not (include_archive or with_metadata) and not any(
                    topic in str(q.get(field, "")) for field in ("topic", "features", "stem", "knowledge_tags")):
                continue
            raw_passage = doc.get("passages", {}).get(q.get("passage"))
            passage_text = _passage_text(raw_passage) if raw_passage is not None else None
            row = {**practice_view(q), "subject": subject, "year": doc["year"], "paper_id": doc["id"],
                   "source": doc["source"], "record_type": "full_text",
                   **({"region": doc["regions"][0], "regions": doc["regions"], "series_id": doc["series_id"],
                       "exam_kind": doc["exam_kind"]} if subject in SELECTIVES else {}),
                   "passage_text": passage_text,
                   "listening_text": doc.get("listening_transcript", {}).get(q.get("listen_group")),
                   "asset_root": path.parent.relative_to(root).as_posix()}
            if isinstance(raw_passage, dict):
                row["passage_meta"] = raw_passage
            if include_archive or with_metadata:
                row["exam_kind"] = doc["exam_kind"]
                from core.syllabus_tagging import metadata
                row.update(paper_title=doc["title"], series_id=doc["series_id"], regions=doc["regions"],
                           archive_tier="archive" if path.is_relative_to(root / ARCHIVE) else "core")
                if row["archive_tier"] == "core" or not q.get("content_fingerprint"):
                    row.update(metadata(subject, {**row, **_syllabus_context(doc, raw_passage)}, doc["question_count"]))
                if topic and topic not in row["knowledge_tags"] and topic not in row["stem"]:
                    continue
            result.append(row)
    return result[:limit]


def dna(root, subject, *, tracked_only=False):
    from core.paper_dna import official_first_profiles, profiles_by_series
    stats = {}
    times = Counter()
    references = []
    files = [(path, doc) for path, doc in documents(root, subject)
             if not tracked_only or path.is_relative_to(root / PUBLIC)]
    if subject in SELECTIVES:
        from core.science_dna import science_profile
        return science_profile(subject, [paper for _, paper in files])
    papers = [paper for _, paper in files]
    for paper in papers:
        if paper["exam_kind"] != "official_exam":
            continue
        for q in paper["questions"]:
            if not q.get("usable_for_practice"):
                continue
            entry = stats.setdefault(q["number"], {
                "topics": Counter(), "kinds": Counter(), "features": Counter(), "points": Counter(),
                "scores": Counter(), "texts": [],
            })
            for val in q.get("features", []):
                entry["features"][val] += 1
            entry["topics"].update(q.get("topic_flags", []))
            if q.get("topic"):
                entry["topics"][q["topic"]] += 1
            entry["kinds"][q["kind"]] += 1
            entry["points"][str(q["points"])] += 1
            if rubric := q.get("rubric"):
                entry["scores"][str(len(rubric))] += 1
            if p := _passage_text(paper.get("passages", {}).get(q.get("passage"))):
                length = len(p.split()) if subject == "english" else len(re.sub(r"\s", "", p))
                entry["texts"].append(length)
            times[str(paper["year"])] += 1
            references.append({"paper_id": paper["id"], "number": q["number"], "version_sha256": q["version_sha256"]})
    for position in stats.values():
        lengths = position.pop("texts")
        position["passage_length_range"] = [min(lengths), max(lengths)] if lengths else None
    return {"subject": subject, "eligible_rows_by_year": times, "positions": stats, "references": references,
            "tags_are_editorial": True,
            "national_first_profile": official_first_profiles(subject, papers),
            "profiles_by_series": profiles_by_series(subject, papers),
            "scope": "仅统计可读完整题及现有审定的结构标签；无标注不推断难度、考点或干扰项。"}

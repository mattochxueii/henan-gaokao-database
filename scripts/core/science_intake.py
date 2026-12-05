"""Convert reviewed electronic selective-exam questions (6 subjects) to local or tracked stores."""

from pathlib import Path
import re
from urllib.parse import urlsplit
import shutil
from tempfile import TemporaryDirectory

from PIL import Image

from analysis_db import fingerprint
from core.catalog import catalog, import_selective, use
from gaokao import digest, read_json, relative_path, require
from local_archive import TABLES, write_bundle
from subjects import SELECTIVES


SCIENCE_KINDS = ("single_choice", "multiple_choice", "fill_in", "constructed_response")
CIRCLED_ORDER = "①②③④⑤⑥⑦⑧⑨⑩"
COMBO_OPTION = re.compile(r"^[①②③④⑤⑥⑦⑧⑨⑩]+$")


def _validate_structure_against_ref(doc, ref):
    structure = (ref.get("structure") or {}).get("sections") or []
    if not structure:
        return
    require(doc["question_count"] == sum(s["count"] for s in structure)
            and doc["points"] == sum(s["points"] for s in structure),
            f"与已登记的 {ref['series_id']} 卷题量或总分不符")
    expected = {}
    for section in ref["structure"].get("source_details", []):
        kind = section["kind"]
        if kind in ("experiment", "calculation"):
            kind = "constructed_response"
        numbers = section.get("numbers")
        if numbers is None:
            first = len(expected) + 1
            numbers = range(first, first + section.get("count", section.get("questions", 0)))
        scores = section.get("individual_points", section.get("individual"))
        base = section.get("points_each", section.get("each"))
        for i, n in enumerate(numbers):
            expected[n] = (kind, scores[i] if scores is not None else base)
    for q in doc["questions"]:
        if q["number"] in expected:
            kind, points = expected[q["number"]]
            require(q["kind"] == kind and (points is None or q["points"] == points),
                    f"与已登记的 {ref['series_id']} 卷逐题题型或分值不符")


def validate_plain_identity(root, doc):
    """Bind registered provincial or joint selective identifiers independently of the source title."""
    subject, year, regions = doc["subject"], doc["year"], doc["regions"]
    require(isinstance(regions, list) and len(regions) >= 1 and len(regions) == len(set(regions))
            and all(isinstance(r, str) and r.strip() for r in regions),
            "选择性考试须登记至少一个且不重复的明确适用地区")
    henan_series = f"cn-ha-{subject}-selective"
    if not (regions == ["河南"] and doc["exam_kind"] == "official_exam"):
        require(doc["series_id"] != henan_series and not doc["id"].endswith(henan_series),
                "演练卷及外省卷须与河南正式卷分开编号")
    all_uses = []
    try:
        all_uses = catalog(root)["exam_uses"]
    except FileNotFoundError:
        all_uses = []
    if doc["exam_kind"] == "adaptation_exam":
        formal_series = {row["series_id"] for row in all_uses
                         if row["subject"] == subject and row["status"] == "historical_selective" and row.get("series_id")}
        require(doc["series_id"] not in formal_series, "演练卷须与正式选考卷系分开编号")
        return
    if regions == ["河南"]:
        refs = use(root, subject, "河南", year)
        require(len(refs) == 1 and refs[0]["status"] == "historical_selective"
                and (doc["id"], doc["series_id"]) == (refs[0]["paper_id"], refs[0]["series_id"]),
                "河南正式卷的年份、卷系或试卷 ID 与已核口径不符")
        _validate_structure_against_ref(doc, refs[0])
        return
    # Any non-Henan province or multi-province joint exam registered as historical_selective
    # receives the exact same strict series, question-count, kind, and points verification.
    by_region = {
        r: [row for row in all_uses
            if row["subject"] == subject and row["year"] == year and row["region"] == r
            and row["status"] == "historical_selective"]
        for r in regions
    }
    by_identity = [
        row for row in all_uses
        if row["subject"] == subject and row["year"] == year and row["status"] == "historical_selective"
        and (row.get("series_id") == doc["series_id"] or row.get("paper_id") == doc["id"])
    ]
    if any(by_region.values()) or by_identity:
        matched_refs = []
        for r in regions:
            refs = by_region[r]
            require(len(refs) == 1
                    and (doc["id"], doc["series_id"]) == (refs[0]["paper_id"], refs[0]["series_id"]),
                    f"{r} {year} 年正式卷的卷系或试卷 ID 与已登记用卷实证不符")
            matched_refs.append(refs[0])
        expected_regions = set(matched_refs[0].get("regions") or [matched_refs[0]["region"]])
        require(set(regions) == expected_regions,
                f"试卷适用地区 {regions} 与已登记的同卷适用地区 {sorted(expected_regions)} 不符")
        _validate_structure_against_ref(doc, matched_refs[0])


def _validate_combo_options(stem, options, passage_text=""):
    cleaned = {k: re.sub(r"[\s、，,]+", "", v) for k, v in options.items()}
    if not all(COMBO_OPTION.fullmatch(v) for v in cleaned.values()):
        return
    # A figure-identification question can offer four individual numbered panels.
    individual_panels = all(len(value) == 1 for value in cleaned.values())
    is_permutation = (all(len(value) >= 3 for value in cleaned.values())
                      and len({frozenset(value) for value in cleaned.values()}) == 1)
    seen_orders = set()
    prompts = stem + passage_text
    for key, val in cleaned.items():
        require((individual_panels or len(val) >= 2) and len(set(val)) == len(val),
                f"组合选择题选项 {key} 序号重复或不足两项")
        order = [CIRCLED_ORDER.index(ch) for ch in val]
        require(is_permutation or order == sorted(order), f"组合选择题选项 {key} 须按①②③④升序排列")
        require(all(ch in prompts for ch in val), f"组合选择题选项 {key} 引用了题干未出现的题肢序号")
        sig = tuple(order)
        require(sig not in seen_orders, f"组合选择题选项 {key} 与其他选项重复")
        seen_orders.add(sig)


def validate_plain_question(q, answer_missing, passage_text=""):
    kind, options = q["kind"], q.get("options", {})
    require(kind in SCIENCE_KINDS and q.get("conflict_severity", "minor") in {"minor", "material"},
            "选考题型或冲突状态无效")
    parts = q.get("parts", [])
    require(isinstance(parts, list) and all(isinstance(p, dict) and all(isinstance(p.get(k), str)
                and p[k].strip() for k in ("label", "text")) for p in parts), "子问须提供题标与完整内容")
    for part in parts:
        if "response_area" in part and part["response_area"] is not None:
            require(part["response_area"] in {"lined", "drawing", "calculation"}, "无效的子问作答区类型")
    if "response_area" in q and q["response_area"] is not None:
        require(q["response_area"] in {"lined", "drawing", "calculation"}, "无效的题目作答区类型")
    if kind in SCIENCE_KINDS[:2]:
        require(isinstance(options, dict) and (set(options) == set("ABCD") or q.get("incomplete_text") is True)
                and all(isinstance(v, str) and v.strip() for v in options.values()), "选考选择题选项不完整")
        if set(options) == set("ABCD") and not q.get("incomplete_text"):
            _validate_combo_options(q["stem"], options, passage_text)
        if not answer_missing:
            key = q["answer"]
            require(isinstance(key, str) and set(key) <= set("ABCD") and len(key) == len(set(key))
                    and (len(key) == 1 if kind == "single_choice"
                         else len(key) >= (1 if q.get("choice_mode") == "one_or_more" else 2)), "选考客观题题键无效")
    else:
        require(not options, "选考非选择题不能含选择项字段")
    if "figure_source" in q:
        require(q["figure_source"] in {"source_image", "reconstructed_from_text"}, "未知的题图来源")


def import_plain(root, doc, markdown=None, images=None, *, track=False):
    from core.paper_intake import ingest

    if not doc.get("id"):
        subject, year = doc["subject"], doc["year"]
        target_regions = doc.get("regions") or [doc.get("region", "河南")]
        require(isinstance(target_regions, list) and target_regions, "缺少适用地区")
        first_mapping = use(root, subject, target_regions[0], year)
        require(len(first_mapping) == 1 and first_mapping[0]["status"] == "historical_selective", "卷型未获确认")
        current = first_mapping[0]
        for r in target_regions[1:]:
            other = use(root, subject, r, year)
            require(len(other) == 1 and other[0]["status"] == "historical_selective"
                    and other[0]["paper_id"] == current["paper_id"]
                    and other[0]["series_id"] == current["series_id"], "联考地区卷型映射不一致")
        require(doc.get("paper_id", current["paper_id"]) == current["paper_id"], "来源所报试卷身份不符")
        qs = [{**q, "position": q.get("position") or f'电子版第 {q["number"]} 题'} for q in doc["questions"]]
        structure = current.get("structure", {}).get("sections") or []
        count = sum(s["count"] for s in structure) or len(qs)
        total = sum(s["points"] for s in structure) or sum(q["points"] for q in qs)
        doc = {**doc, "id": current["paper_id"], "series_id": current["series_id"],
               "regions": list(target_regions), "exam_kind": "official_exam",
               "question_count": count, "points": total, "questions": qs,
               "missing_numbers": sorted(set(range(1, count + 1)) - {q["number"] for q in qs})}
    return ingest(root, doc, markdown, images, track=track)


def markdown_questions(path):
    text = path.read_text(encoding="utf-8-sig")
    blocks = re.split(r"(?m)^##[ \t]+(\d+)[ \t]*$", text)
    result = {}
    for number, block in zip(blocks[1::2], blocks[2::2], strict=True):
        number = int(number)
        pieces = re.split(r"(?m)^###[ \t]+答案[ \t]*$", block)
        require(number not in result and len(pieces) == 2 and all(x.strip() for x in pieces),
                "Markdown 每题须有唯一的 ## 题号和 ### 答案")
        result[number] = dict(zip(("stem", "answer"), (x.strip() for x in pieces), strict=True))
    require(result, "Markdown 中没有题目")
    return result


def import_electronic(root, path, markdown=None, images=None):
    doc = read_json(path)
    subject, year = doc["subject"], doc["year"]
    require(subject in SELECTIVES, "电子快导接收六门选考科目（物理、化学、生物学、思想政治、历史、地理）")
    target_regions = doc.get("regions") or [doc.get("region", "河南")]
    require(isinstance(target_regions, list) and target_regions and len(target_regions) == len(set(target_regions)),
            "适用地区列表无效")
    mappings = use(root, subject, target_regions[0], year)
    require(len(mappings) == 1 and mappings[0]["status"] == "historical_selective",
            "只可导入已登记为该省当年实际使用的选择性考试卷")
    mapping = mappings[0]
    for r in target_regions[1:]:
        other = use(root, subject, r, year)
        require(len(other) == 1 and other[0]["status"] == "historical_selective"
                and other[0]["paper_id"] == mapping["paper_id"]
                and other[0]["series_id"] == mapping["series_id"]
                and other[0]["exam_system_id"] == mapping["exam_system_id"],
                "联考多省用卷映射不一致")
    paper_id = mapping["paper_id"]
    require(doc.get("paper_id", paper_id) == paper_id, "导入文件的试卷身份与卷型不符")
    source = doc["source"]
    require(isinstance(source.get("rights_basis"), str) and source["rights_basis"].strip()
            and isinstance(source.get("title"), str) and source["title"].strip(), "缺少来源标题或本地使用依据")
    if source_url := source.get("url"):
        parsed_url = urlsplit(source_url)
        require(parsed_url.scheme in ("http", "https") and parsed_url.hostname, "来源 URL 无效")
    source_id = doc["dataset_id"] + ":source"
    questions = doc["questions"]
    require(isinstance(questions, list) and questions, "缺少题目")
    passages = doc.get("passages", {})
    require(isinstance(passages, dict), "共享材料须为字典")
    source_text = markdown_questions(markdown) if markdown else {}
    if markdown:
        require(source_text.keys() == {x["number"] for x in questions}, "Markdown 与元数据题号不一致")
    tables = {table: [] for table in TABLES}
    paper_entry = {"id": paper_id, "subject": subject, "year": year, "series_id": mapping["series_id"],
                   "reported_name": doc["title"], "question_count": len(questions),
                   "component": "selective_provincial", "region_id": target_regions[0],
                   "exam_system_id": mapping["exam_system_id"], "authoring_body": mapping["authoring_body"],
                   "curriculum_id": mapping.get("curriculum_id")}
    if len(target_regions) > 1:
        paper_entry["regions"] = list(target_regions)
    tables["papers"].append(paper_entry)
    for r in target_regions:
        tables["paper-regions"].append({"paper_id": paper_id, "subject": subject, "year": year, "region_id": r,
                                        "exam_system_id": mapping["exam_system_id"], "evidence": mapping["evidence"]})
    tables["sources"].append({**source, "id": source_id, "rights": "local_copy_authorized"})
    with TemporaryDirectory(prefix="gaokao-electronic-") as tmp:
        folder = Path(tmp)
        for entry in questions:
            question = {**entry, **source_text.get(entry["number"], {})}
            number = question["number"]
            require(type(number) is int and number > 0, "题号须为正整数")
            typed = question["kind"]
            require(typed in {"single_choice", "multiple_choice", "fill_in", "constructed_response"}, "无效题型")
            stem, parts, answer = question["stem"], question.get("parts", []), question["answer"]
            require(isinstance(stem, str) and stem.strip(), "缺少完整题干")
            require(isinstance(parts, list) and all(isinstance(part, dict)
                    and all(isinstance(part.get(k), str) and part[k].strip() for k in ("label", "text"))
                    for part in parts), "子问须提供题标与完整内容")
            require((isinstance(answer, str) and answer.strip()) or
                    (isinstance(answer, dict) and answer and all(
                        isinstance(v, str) and v.strip() for v in answer.values())), "缺少可读答案")
            if pkey := question.get("passage"):
                require(pkey in passages, "缺共享阅读材料")
            options = question.get("options", {})
            if typed in ("single_choice", "multiple_choice"):
                key = answer
                require(isinstance(options, dict) and set(options) == set("ABCD")
                        and all(isinstance(v, str) and v.strip() for v in options.values())
                        and isinstance(key, str) and key and set(key) <= set(options)
                        and len(key) == len(set(key)) and (len(key) == 1) == (typed == "single_choice"),
                        "选择题须含全部选项和有效答案键")
                _validate_combo_options(stem, options)
            else:
                require(not options, "非选择题不应提供选择题选项")
            severity = question.get("conflict_severity", "minor")
            require(severity in {"minor", "material"}, "不支持的冲突程度")
            assets = []
            for role, name in [("figure", x) for x in question.get("images", [])] + (
                [("official_page", question["official_page"])] if question.get("official_page") else []
            ):
                require(images is not None, "请指定本地图片目录")
                asset = relative_path(images, name)
                require(asset.is_file() and not asset.is_symlink() and asset.suffix.lower() in (".png", ".jpg", ".jpeg"),
                        "原页或题图缺失，或不是 PNG/JPEG")
                try:
                    with Image.open(asset) as image:
                        require(image.format in ("PNG", "JPEG"), "实际图片格式须为 PNG 或 JPEG")
                        image.verify()
                except OSError as exc:
                    raise ValueError(f"图片无法读取：{name}") from exc
                sha = digest(asset)
                dest = folder / "assets" / (sha + asset.suffix.lower())
                dest.parent.mkdir(exist_ok=True)
                shutil.copyfile(asset, dest)
                assets.append({"path": dest.relative_to(folder).as_posix(), "sha256": sha, "role": role})
            require(not question.get("requires_figure") or any(a["role"] == "figure" for a in assets), "缺少解题必需图表")
            identifier = f"{paper_id}:q{number:03d}"
            payload = {"id": identifier, "stem": question["stem"], "options": options, "parts": question.get("parts", []),
                       "formulas": question.get("formulas", []), "asset_refs": assets, "topic": question.get("topic"),
                       "practice_reviewed": True, "conflict_note": question.get("conflict_note"), "conflict_severity": severity}
            if pkey := question.get("passage"):
                payload["passage"] = pkey
                payload["passage_text"] = passages[pkey] if isinstance(passages[pkey], str) else passages[pkey].get("text", "")
            if page_sha := next((a["sha256"] for a in assets if a["role"] == "official_page"), None):
                payload["official_page_sha256"] = page_sha
            version = fingerprint(payload)
            tables["questions"].append(payload)
            locator = {"source_id": source_id, "position": question.get("position") or f"电子版第 {number} 题"}
            if "page" in question:
                require(type(question["page"]) is int and question["page"] > 0, "原页页码须为正整数")
                locator["page"] = question["page"]
            tables["occurrences"].append({"id": identifier, "question_id": identifier, "paper_id": paper_id,
                                          "number": number, "points": question["points"], "kind": typed,
                                          "answer_id": identifier + ":answer", "version_sha256": version,
                                          "source_locator": locator, "content_complete": True})
            tables["answers"].append({"id": identifier + ":answer", "occurrence_id": identifier, "version_sha256": version,
                                      "payload": question["answer"]})
        write_bundle(folder, doc["dataset_id"], "local-only", tables)
        return import_selective(root, folder)

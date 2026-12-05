"""Select traceable original questions, keeping linked language exercises indivisible."""
from collections import Counter, defaultdict
import re
import json
import sqlite3
from contextlib import closing

from core.paper_intake import ERA_CUTOFFS, research
from core.syllabus_tagging import BANDS, MATH_TOPICS
from gaokao import require
from subjects import HUMANITIES

KINDS = ("single_choice", "multiple_choice", "fill_in", "constructed_response")
LABELS = dict(zip(KINDS, ("单项选择题", "多项选择题", "填空题", "解答题")))
ALIASES = {"optional_response": "constructed_response", "short_answer": "fill_in",
           "response": "constructed_response", "grammar_gap": "fill_in", "recitation": "fill_in",
           "gap_match": "fill_in", "writing": "constructed_response", "essay": "constructed_response",
           "punctuation_marking": "constructed_response"}


def kind_of(q):
    kind = q["kind"]
    return kind if kind in KINDS else ALIASES.get(kind, "single_choice" if q.get("options") else "constructed_response")


def identity(q):
    return q.get("occurrence_id", q["id"])


def badge(q):
    year = str(q["year"])
    title = re.sub(r"^\s*\d{4}\s*年?\s*", "", q["paper_title"]).replace("新高考", "新课标")
    if re.fullmatch(r"-cn-math-national-1", title):
        title = "全国Ⅰ卷"
    title = re.sub(rf"(?:省|市|自治区)?\s*{re.escape(year)}\s*年\s*", "", title)
    title = re.sub(r"普通高中学业水平(?:选择性|等级性?)考试\s*", "", title)
    title = re.sub(r"普通高校招生选考科目考试\s*", "", title)
    title = re.sub(r"高考综合改革适应性演练\s*", "适应性演练", title)
    title = re.sub(r"^([\u4e00-\u9fff]{2,3})(?:省|市|自治区)高考(.+?)试卷$", r"\1\2", title)
    title = re.sub(r"\s+", "", title)
    title = title.replace("III卷", "Ⅲ卷").replace("II卷", "Ⅱ卷").replace("I卷", "Ⅰ卷").replace("Ｉ卷", "Ⅰ卷")
    title = title.replace("（", "(").replace("）", ")")
    title = title.replace("(秋文)", "(文)").replace("(秋理)", "(理)").removesuffix("(秋)")
    return f'【{q["year"]}·{title}·第{q.get("original_number", q["number"])}题】'


def parse_mix(spec):
    result = {}
    for term in spec.split(","):
        name, _, value = term.strip().partition(":")
        require(name in KINDS and name not in result and re.fullmatch(r"[0-9]+", value), "题型配比无效")
        result[name] = int(value)
    require(sum(result.values()) > 0, "题型配比不能全为零")
    return result


def preference(q):
    series = q["series_id"]
    track = q.get("track") or ("liberal" if "文" in q["paper_title"] else
                               "science" if "理" in q["paper_title"] else "unified")
    return ("new-gaokao" in series or "新课标" in q["paper_title"], track == "unified",
            track == "science", bool(q.get("explanation")), q["year"], identity(q))


def balanced(units):
    years = defaultdict(list)
    for unit in units:
        years[unit[0]["year"]].append(unit)
    remaining = sorted(years)
    order = remaining[:1]
    # Cover the widest unrepresented interval first, including its middle years.
    for _ in range(1, len(remaining)):
        year = max(remaining, key=lambda y: min(abs(y - seen) for seen in order))
        order.append(year)
    return [years[y][i] for i in range(max(map(len, years.values()), default=0))
            for y in order if i < len(years[y])]


def take(units, count, exact):
    if exact and count == 0:
        return []
    if exact and all(len(g) == 1 for g in units) and count <= len(units):
        return units[:count]
    if not exact:
        picked = []
        size = 0
        for unit in units:
            if size >= count:
                break
            picked.append(unit)
            size += len(unit)
        return picked
    # Linked passages can contain several gaps. Find an exact combination or report the shortfall.
    paths = {0: []}
    for unit in units:
        for size, prev in list(paths.items()):
            new = size + len(unit)
            if new <= count and new not in paths:
                paths[new] = [*prev, unit]
        if count in paths:
            return paths[count]
    raise ValueError(f"题型样本不足或题组不可拆分：要求 {count}，可选 {sum(map(len, units))}")


def indexed_pool(index, subject, start, end, year, region, series, paper_id, exam_kind, topic):
    require(index.is_file(), "组卷索引缺失")
    clauses, values = ["q.subject=?", "year>=?", "json_extract(q.payload,'$.exam_kind')=?"], [subject, start, exam_kind]
    for column, value in (("year<=?", end), ("year=?", year), ("paper_id=?", paper_id),
                          ("json_extract(q.payload,'$.series_id')=?", series)):
        if value is not None:
            clauses.append(column)
            values.append(value)
    if subject == "math" and topic in MATH_TOPICS:
        clauses.append("primary_topic=?")
        values.append(topic)
    sql = ("SELECT q.payload, a.payload FROM question q LEFT JOIN answer a ON "
           "a.question_id=q.id AND a.version=q.version WHERE " + " AND ".join(clauses) +
           " ORDER BY archive_tier DESC,paper_id,number")
    rows = []
    with closing(sqlite3.connect(index.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for payload, answer in db.execute(sql, values):
            q = json.loads(payload)
            if "asset_root" in q and (not region or region in q.get("regions", [])):
                rows.append({**q, "answer": json.loads(answer) if answer is not None else None})
    return rows


def select(root, subject, *, year=None, year_from=None, year_to=None, region=None, series=None, kind=None,
           topic=None, question_ids=(), limit=6, adaptation=False, paper_id=None, mix=None, preset=None,
           sort="difficulty", include_out_of_syllabus=False, deduplicate=True, index=None):
    start = ERA_CUTOFFS[subject] if year_from is None else year_from
    require(year_to is None or year_to >= start, "年份区间无效")
    require(limit > 0 and sort in ("difficulty", "year_asc", "year_desc"), "题数或排序无效")
    require(not (mix and preset) and not (question_ids and (mix or preset)), "按题号选题与配比须分别使用")
    quotas = parse_mix(mix) if mix else None
    exam_kind = "adaptation_exam" if adaptation else "official_exam"
    pool = (indexed_pool(index, subject, start, year_to, year, region, series, paper_id, exam_kind, topic)
            if index else research(root, subject, year=year, year_from=start, year_to=year_to, region=region,
                                   series=series, exam_kind=exam_kind, paper_id=paper_id, limit=None,
                                   include_archive=True, include_incomplete=True))
    groups = defaultdict(list)
    for q in pool:
        link = q.get("passage") or q.get("listen_group")
        linked = link and q.get("topic") in ("七选五", "语法填空", "完形填空", "听力")
        groups[q["paper_id"], link if linked else identity(q)].append(q)
    rejected, duplicates, units = [], [], []
    for group in groups.values():
        if kind and all(kind not in (q["kind"], kind_of(q)) for q in group):
            continue
        if topic and not any(topic == q["primary_topic"] if subject == "math" and topic in MATH_TOPICS
                             else topic in q["knowledge_tags"] or topic in q["stem"] for q in group):
            continue
        inactive = [q for q in group if q["syllabus_status"] != "active"]
        if inactive and not include_out_of_syllabus:
            rejected.extend({"id": identity(q), "badge": badge(q), "status": q["syllabus_status"], "reason": q["syllabus_reason"]}
                            for q in inactive)
            continue
        if all(q["usable_for_practice"] and not q.get("missing_figure") for q in group):
            units.append(group)
    if question_ids:
        by_id = {identity(q): group for group in units for q in group}
        require(len(set(question_ids)) == len(question_ids) and all(k in by_id for k in question_ids),
                "指定题目重复、不在筛选范围内或已隔离")
        units = list({id(by_id[k]): by_id[k] for k in question_ids}.values())
    if deduplicate:
        seen, unique = {}, []
        for group in sorted(units, key=lambda g: preference(g[0]), reverse=True):
            local, conflicts = {}, []
            for q in group:
                fp = q["content_fingerprint"]
                if fp in seen or fp in local:
                    conflicts.append({"id": identity(q), "badge": badge(q), "kept": seen.get(fp, local.get(fp)),
                                      "content_fingerprint": fp})
                local[fp] = identity(q)
            if conflicts:
                duplicates.extend(conflicts)
                continue
            seen.update(local)
            unique.append(group)
        units = unique
    if not question_ids:
        units.sort(key=lambda g: (bool(topic and g[0]["primary_topic"] != topic),
                                  len(g[0]["knowledge_tags"]) if topic else 0,
                                  g[0]["paper_id"], g[0]["number"]))
    units = (balanced(units) if sort == "difficulty" else
             sorted(units, key=lambda g: g[0]["year"], reverse=sort == "year_desc"))
    by_kind = defaultdict(list)
    for group in units:
        by_kind[kind_of(group[0])].append(group)
    if sort == "difficulty" and (quotas or preset):
        by_kind = {name: balanced(by_kind[name]) for name in KINDS}
    if quotas is not None:
        chosen = []
        for name, count in quotas.items():
            try:
                chosen.extend(take(by_kind[name], count, exact=True))
            except ValueError as exc:
                raise ValueError(f"{name} {exc}") from exc
    elif question_ids:
        chosen = units
    elif preset:
        require(preset == "standard-topic", "未知专题预设")
        chosen = [g for name, count in zip(KINDS, (6, 2, 2, 3)) for g in take(by_kind[name], count, False)]
        remaining = 13 - sum(map(len, chosen))
        if remaining > 0:
            used = {id(g) for g in chosen}
            chosen.extend(take([g for g in units if id(g) not in used], remaining, False))
    else:
        chosen = take(units, limit, False)
    require(chosen, "没有符合条件且可用于练习的真题")
    if sort == "difficulty":
        chosen.sort(key=lambda g: (KINDS.index(kind_of(g[0])), BANDS.index(g[0]["difficulty_band"])))
    else:
        chosen.sort(key=lambda g: (KINDS.index(kind_of(g[0])), g[0]["year"] * (-1 if sort == "year_desc" else 1)))
    rows = [q for group in chosen for q in group]
    if subject in HUMANITIES:
        clusters = {}
        for q in rows:
            passage = q.get("passage")
            key = (kind_of(q), q["paper_id"], passage) if passage else (None, identity(q))
            clusters.setdefault(key, []).append(q)
        rows = [q for cluster in clusters.values() for q in cluster]
    audit = {"year_from": start, "year_to": year_to, "year": year, "region": region, "series": series,
             "topic": topic, "kind": kind, "paper_id": paper_id, "question_ids": list(question_ids),
             "mix": quotas, "preset": preset, "sort": sort, "deduplicate": deduplicate,
             "include_out_of_syllabus": include_out_of_syllabus, "limit": limit, "exam_kind": exam_kind,
             "filtered_out_of_syllabus": rejected, "filtered_out_of_syllabus_count": len(rejected),
             "duplicates": duplicates, "deduplicated_count": len(duplicates),
             "selected_by_kind": dict(Counter(map(kind_of, rows)))}
    return rows, audit

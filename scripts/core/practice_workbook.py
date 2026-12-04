"""Compose traceable practice papers from the shared plaintext archive."""
import json
from pathlib import Path
import re
from shutil import copyfile

from analysis_db import fingerprint
from core.paper_intake import PAPER_SUBJECTS, dna, research
from gaokao import digest, read_json, relative_path, require
from storage import atomic_json
from subjects import CORE, HUMANITIES, SCIENCES, SELECTIVES, SUBJECTS


def _resolve_context_target(root, subject, region, series):
    from core.catalog import catalog
    from core.exam_policy import INDEPENDENT_CORE_SERIES

    target_region = region or "河南"
    if series:
        return target_region, series
    if subject in SELECTIVES:
        rows = [
            row for row in catalog(root)["exam_uses"]
            if row["subject"] == subject
            and (row["region"] == target_region or target_region in (row.get("regions") or ()))
            and row["status"] in ("historical_selective", "system_announced")
        ]
        if rows:
            return target_region, max(rows, key=lambda r: r["year"])["series_id"]
        if target_region == "河南" and subject in SCIENCES:
            return target_region, f"cn-ha-{subject}-selective"
        require(False, f"{target_region} {SUBJECTS[subject]} 尚未在 exam_uses 中登记选考卷系与卷面结构，禁止回退套用河南卷")
    # Core subjects: chinese, math, english
    if target_region == "河南":
        return target_region, "cn-new-gaokao-1"
    rows = [
        row for row in catalog(root)["exam_uses"]
        if row["subject"] == subject
        and (row["region"] == target_region or target_region in (row.get("regions") or ()))
        and row.get("series_id")
    ]
    if rows:
        return target_region, max(rows, key=lambda r: r["year"])["series_id"]
    if target_region in INDEPENDENT_CORE_SERIES:
        return target_region, INDEPENDENT_CORE_SERIES[target_region]
    require(False, f"{target_region} {SUBJECTS[subject]} 尚未在 exam_uses 中登记适用卷系，请先登记或显式指定 --series，禁止回退套用河南卷")


def authoring_context(root, subject, *, topic=None, source_id=None, limit=12, region="河南", series=None):
    require(subject in PAPER_SUBJECTS, f"未知学科：{subject}")
    require(type(limit) is int and limit > 0, "对照样本数须为正整数")
    profile = root / "data/dna" / f"{subject}.json"
    current = dna(root,subject,tracked_only=True)
    require(profile.is_file() and fingerprint(read_json(profile)) == fingerprint(json.loads(json.dumps(current))),
            "命题画像缺失或过期，先运行 audit_core_papers.py --write-profiles")
    target_region, target_series = _resolve_context_target(root, subject, region, series)
    is_henan_legacy_6 = (
        target_region == "河南"
        and subject not in HUMANITIES
        and target_series == (f"cn-ha-{subject}-selective" if subject in SCIENCES else "cn-new-gaokao-1")
    )
    if is_henan_legacy_6:
        pool = research(root,subject,topic=topic,limit=None,series=target_series)
        if source_id and subject in SCIENCES:
            pool += research(root,subject,topic=topic,limit=None,exam_kind="adaptation_exam")
        evidence = current["henan_selective_profile"] if subject in SCIENCES else current["national_first_profile"]
    else:
        if subject in SELECTIVES:
            from core.catalog import catalog

            hist = [
                row for row in catalog(root)["exam_uses"]
                if row["subject"] == subject and row["series_id"] == target_series
                and row["status"] == "historical_selective"
                and (row.get("structure") or {}).get("sections")
                and (series or row["region"] == target_region or target_region in (row.get("regions") or ()))
            ]
            require(hist, f"{target_region}（卷系 {target_series}）在 exam_uses 中缺少已核 historical_selective 卷面结构，禁止回退套用河南卷")
        evidence = (current.get("profiles_by_series") or {}).get(target_series)
        require(evidence and evidence.get("by_year"),
                f"{target_region}（卷系 {target_series}）尚缺已入库正式真题，无法生成 {SUBJECTS[subject]} authoring-context，禁止回退套用河南卷")
        pool = research(root, subject, topic=topic, region=None if series or subject == "math" else target_region,
                        series=target_series, limit=None)
        if subject == "math" and not series:
            from core.catalog import catalog
            mapped = {r["paper_id"] for r in catalog(root)["exam_uses"] if r["subject"] == "math"
                      and r["region"] == target_region and r["series_id"] == target_series}
            pool = [q for q in pool if q["paper_id"] in mapped]
        if source_id and subject in SELECTIVES:
            pool += research(root, subject, topic=topic, region=None if series else target_region,
                             series=target_series, limit=None, exam_kind="adaptation_exam")
    if source_id:
        references = [q for q in pool if q.get("occurrence_id",q["id"]) == source_id]
        require(len(references)==1,"指定原题不存在、处于隔离或不在正式卷范围")
    else:
        recent = [row for row in evidence["by_year"] if row["year"] >= 2024]
        if not recent and not is_henan_legacy_6:
            recent = list(evidence["by_year"])
        require(recent, f"{target_region}（卷系 {target_series}）没有目标卷系的近年正式真题正文")
        strata = [[q for q in pool if q["paper_id"] == row["paper_id"]] for row in recent]
        strata = [group for group in strata if group]
        if strata and limit < sum(map(len, strata)):
            slots, remaining = divmod(limit, len(strata))
            representative = []
            for i, group in enumerate(strata):
                count = min(len(group), slots + (i < remaining))
                if count == 1:
                    representative.append(group[:1])
                elif count > 1:
                    representative.append([group[j * (len(group) - 1) // (count - 1)] for j in range(count)])
            strata = representative
        references = [group[i] for i in range(max(map(len,strata),default=0))
                      for group in strata if i<len(group)][:limit]
    require(references,"找不到该考点的可用正文")
    answer_fields = {"answer", "reviewed_answer", "curation", "explanation", "analysis", "solution_asset_refs",
                     "candidate", "rubric", "answer_variants", "scoring", "legacy"}
    query_meta = {"topic": topic, "source_id": source_id, "limit": limit}
    if not is_henan_legacy_6:
        query_meta.update(region=target_region, series=target_series)
    result = {"subject":subject,"dna_sha256":digest(profile),
            "query":query_meta,
            "guidance":evidence["aggregate"]["authoring"],
            "references":[{k:v for k,v in q.items() if k not in answer_fields} for q in references]}
    if not is_henan_legacy_6:
        result["region"] = target_region
        result["series"] = target_series
    if not topic and not source_id:
        from core.quality_audit import position_reference
        from core.publication_ledger import history

        from core.exam_qa import policies
        result["publication_history"] = history(root,subject)
        result["anti_patterns"] = policies(root, subject)
        result["quality_benchmarks"] = (
            position_reference(root, subject) if is_henan_legacy_6
            else position_reference(root, subject, region=target_region, series=target_series)
        )
        if not is_henan_legacy_6:
            require(result["quality_benchmarks"] is not None,
                    f"{target_region}（卷系 {target_series}）尚缺已入库正式真题题位画像，禁止回退套用河南卷")
        if subject in ("chinese","english"):
            from core.language_workflow import fulltext_corpus

            corpus = (
                fulltext_corpus(root, subject) if is_henan_legacy_6
                else fulltext_corpus(root, subject, series=target_series, region=target_region)
            )
            if not is_henan_legacy_6:
                require(corpus, f"{target_region}（卷系 {target_series}）尚缺完整已入库语英真题全文，禁止回退套用河南卷")
            result["language_corpus"] = corpus
            if subject=="chinese":
                from core.chinese_corpus import manifest

                result["classical_corpus"]=manifest(root)
            if is_henan_legacy_6:
                result["rehearsal_references"] = [
                    {k: v for k, v in q.items() if k not in answer_fields}
                    for q in research(root, subject, year=2025, region="河南", limit=None,
                                      exam_kind="adaptation_exam")
                    if q["paper_id"] == f"2025-ha-{subject}-adaptation"
                    and q["asset_root"] == f"data/papers/{subject}"
                ] if corpus else []
            else:
                latest_id = corpus[-1]["id"]
                result["rehearsal_references"] = [
                    {k: v for k, v in q.items() if k not in answer_fields}
                    for q in research(root, subject, series=target_series, limit=None,
                                      exam_kind=corpus[-1]["exam_kind"])
                    if q["paper_id"] == latest_id
                ]
    if subject in SELECTIVES:
        result["paper_layout"] = evidence["aggregate"]["paper_layout"]
    return result



def validate_authoring_context(root, subject, context_file, candidate, *, region=None, series=None):
    from core.quality_audit import bound_reference

    packet = read_json(context_file)
    bound_region = packet.get("region", "河南")
    bound_series = packet.get("series") or (packet.get("quality_benchmarks") or {}).get("series")
    if region is not None:
        require(region == bound_region, f"命令行 --region（{region}）与 context 绑定考区（{bound_region}）不一致")
    if series is not None and bound_series is not None:
        require(series == bound_series, f"命令行 --series（{series}）与 context 绑定卷系（{bound_series}）不一致")
    actual = authoring_context(root, subject, **packet["query"])
    is_henan_legacy_6 = (
        bound_region == "河南"
        and subject not in HUMANITIES
        and bound_series == (f"cn-ha-{subject}-selective" if subject in SCIENCES else "cn-new-gaokao-1")
    )
    if is_henan_legacy_6:
        years = {2025, 2026} if subject in SCIENCES else {2024, 2025, 2026}
        years_ok = years <= {q["year"] for q in packet["references"]}
    else:
        years_ok = bool(packet["references"])
    require(fingerprint(actual) == fingerprint(packet) and packet["subject"] == subject
            and not packet["query"]["topic"] and not packet["query"]["source_id"]
            and years_ok,
            "整卷上下文须覆盖目标卷系完整年份范围，并绑定当前命题画像")
    proof = candidate.get("provenance",{})
    require(proof.get("dna_sha256") == actual["dna_sha256"]
            and proof.get("context_sha256") == digest(context_file), "候选须绑定当前命题上下文")
    return bound_reference(actual,candidate)


def selection(root, subject, **filters):
    from core.topic_assembly import select
    return select(root, subject, **filters)[0]


def clean_english_passage(text):
    # Preserve headings and adjoining copy from line-wrapped PDF transcriptions.
    lines=[line.strip() for line in text.splitlines() if line.strip()
           and re.sub(r"\s","",line)!="学科网（北京）股份有限公司"]
    result=[]
    paragraph=[]
    for line in lines:
        heading = (" — " in line and line.split(" — ",1)[0].isupper()) or line.startswith("[Chart:")
        if paragraph and (heading or paragraph[-1].endswith((".", "?", "!", "]"))):
            result.append(" ".join(paragraph))
            paragraph=[]
        paragraph.append(line)
    if paragraph:
        result.append(" ".join(paragraph))
    return "\n".join(result)



ARCHIVE_MATH = re.compile(r"\\\((.*?)\\\)|(?<!\\)\$([^$]+)\$", re.S)
_ADJACENT_SCRIPT = re.compile(r"(?<!\\)\$([_^])\{([^{}$]+)\}\$\$\1\{([^{}$]+)\}\$")
_BARE_PROSE_TEX = re.compile(
    r"\\(pi|alpha|beta|gamma|delta|theta|lambda|mu|omega|phi|psi|rho|sigma|tau|eta|"
    r"Delta|Omega|Phi|Sigma|times|cdot|pm|mp|leq|geq|neq|approx|rightarrow|leftarrow|"
    r"rightleftharpoons)(?![A-Za-z])(?:[ \t](?=[A-Za-z0-9]))?"
)
ARCHIVE_TEXT = re.compile(
    r"([_^])\{([^{}]*[\u3400-\u9fff][^{}]*)\}"
    r"|\\text\{([^{}]*[\u3400-\u9fff][^{}]*)\}"
    r"|([\u3400-\u9fff]+)"
    r"|([，。、：；！？])"
)
_FIG_PLACEHOLDER_UNIT = re.compile(
    r"图\s*(\d+)(?:\s*[.。．:：])?(?:\s*[（(]\s*[A-Za-z0-9甲乙丙丁①-⑩]\s*[）)])?"
)
_FIG_PLACEHOLDER_LINE = re.compile(
    rf"^(?:{_FIG_PLACEHOLDER_UNIT.pattern})(?:\s*(?:{_FIG_PLACEHOLDER_UNIT.pattern}))*$"
)
_ROMAN_PLAIN = str.maketrans({"Ⅰ": "I", "Ⅱ": "II", "Ⅲ": "III", "Ⅳ": "IV"})


def _read_brace_group(text, start):
    while start < len(text) and text[start].isspace():
        start += 1
    if start >= len(text) or text[start] != "{":
        return None, start
    depth = 1
    end = start + 1
    while end < len(text) and depth:
        if text[end] == "{":
            depth += 1
        elif text[end] == "}":
            depth -= 1
        end += 1
    if depth != 0:
        return None, start
    return text[start + 1 : end - 1], end


def _read_bracket_group(text, start):
    while start < len(text) and text[start].isspace():
        start += 1
    if start >= len(text) or text[start] != "[":
        return None, start
    depth = 1
    end = start + 1
    while end < len(text) and depth:
        if text[end] == "[":
            depth += 1
        elif text[end] == "]":
            depth -= 1
        end += 1
    if depth != 0:
        return None, start
    return text[start + 1 : end - 1], end


def _adapt_archive_commands(value):
    """Rewrite unsupported or legacy TeX reaction/array macros into matplotlib-safe forms."""
    # Convert pandoc/Word reaction-condition array blocks like \begin{array}{r}\underset{\_}{\underset{\_}{COND}} \\ \end{array}.
    def replace_array(match):
        body = match.group(1)
        idx = body.find(r"\underset")
        if idx >= 0:
            u1, pos = _read_brace_group(body, idx + len(r"\underset"))
            inner, _ = _read_brace_group(body, pos)
            if u1 is not None and inner is not None and u1.strip() in (r"\_", "_"):
                if inner.lstrip().startswith(r"\underset"):
                    u2, pos2 = _read_brace_group(inner, inner.find(r"\underset") + len(r"\underset"))
                    cond, _ = _read_brace_group(inner, pos2)
                    if u2 is not None and cond is not None and u2.strip() in (r"\_", "_"):
                        return r"\overset{" + cond.strip() + r"}{\longrightarrow}"
                return r"\overset{" + inner.strip() + r"}{\longrightarrow}"
        cleaned = re.sub(r"\\\\|&", " ", body)
        return " ".join(cleaned.split())

    value = re.sub(r"\\begin\{array\}(?:\{[^{}]*\})?(.*?)\\end\{array\}", replace_array, value, flags=re.S)

    out = []
    at = 0
    while at < len(value):
        m = re.match(r"\\(xrightarrow|xleftarrow|overset|underset)(?![A-Za-z])", value[at:])
        if not m:
            out.append(value[at])
            at += 1
            continue
        cmd = m.group(1)
        pos = at + len(m.group(0))
        if cmd in ("xrightarrow", "xleftarrow"):
            below, pos = _read_bracket_group(value, pos)
            above, end = _read_brace_group(value, pos)
            if above is None:
                out.append(value[at])
                at += 1
                continue
            arrow = r"\longrightarrow" if cmd == "xrightarrow" else r"\longleftarrow"
            above = _adapt_archive_commands(above)
            if below is not None:
                below = _adapt_archive_commands(below)
            if re.search(r"[\u3400-\u9fff]", above) or (below and re.search(r"[\u3400-\u9fff]", below)):
                note = re.sub(r"\\text\{([^{}]*)\}", r"\1", above).strip()
                if below:
                    note += "、" + re.sub(r"\\text\{([^{}]*)\}", r"\1", below).strip()
                out.append(f"{arrow}（{note}）")
            elif below:
                out.append(rf"\overset{{{above}}}{{\underset{{{below}}}{{{arrow}}}}}")
            else:
                out.append(rf"\overset{{{above}}}{{{arrow}}}")
            at = end
            continue
        first, pos1 = _read_brace_group(value, pos)
        second, pos2 = _read_brace_group(value, pos1)
        if first is None or second is None:
            out.append(value[at])
            at += 1
            continue
        first = _adapt_archive_commands(first)
        second = _adapt_archive_commands(second)
        if cmd == "overset" and second.strip() in (r"\rightarrow", r"\to"):
            second = r"\longrightarrow"
        elif cmd == "overset" and second.strip() == r"\leftarrow":
            second = r"\longleftarrow"
        if re.search(r"[\u3400-\u9fff]", first) or re.search(r"[\u3400-\u9fff]", second):
            clean_first = re.sub(r"\\text\{([^{}]*)\}", r"\1", first).strip()
            clean_second = re.sub(r"\\text\{([^{}]*)\}", r"\1", second).strip()
            if cmd == "overset":
                out.append(f"{clean_second}（{clean_first}）")
            else:
                out.append(f"{clean_second}（{clean_first}）")
        else:
            out.append(rf"\{cmd}{{{first}}}{{{second}}}")
        at = pos2
    return "".join(out)


def _strip_figure_placeholders(stem, captions):
    cap_norm = {re.sub(r"\s+", "", c) for c in captions if isinstance(c, str) and c.strip()}
    if not cap_norm:
        return stem
    kept = []
    for line in stem.splitlines():
        stripped = line.strip()
        if stripped:
            if re.sub(r"\s+", "", stripped) in cap_norm:
                continue
            if _FIG_PLACEHOLDER_LINE.fullmatch(stripped):
                refs = [f"图{m.group(1)}" for m in _FIG_PLACEHOLDER_UNIT.finditer(stripped)]
                if refs and all(ref in cap_norm for ref in refs):
                    continue
        kept.append(line)
    return "\n".join(kept).rstrip("\n")


def archive_math_text(text, *, bare_formula=False):
    """Adapt legacy TeX and unsupported glyphs at export time only."""
    from mathgen.export import SUBSCRIPTS

    while True:
        merged = _ADJACENT_SCRIPT.sub(r"$\1{\2\3}$", text)
        if merged == text:
            break
        text = merged

    def prose(value):
        value = re.sub(
            r"([A-Za-z0-9Α-Ωα-ω]?)([₀₁₂₃₄₅₆₇₈₉ₙₖⱼᵢ₊₋]+)",
            lambda match: r"\(" + (match[1] or "{}") + "_{" + match[2].translate(SUBSCRIPTS) + r"}\)",
            value,
        )
        value = _BARE_PROSE_TEX.sub(lambda match: r"\(" + "\\" + match[1] + r"\)", value)
        return re.sub(r"∛(\d+|[A-Za-z])",r"\\(\\sqrt[3]{\1}\\)",value.replace("−","-"))

    def formula(value):
        if ARCHIVE_TEXT.search(value):
            # Sizing commands require both ends in one math span. The delimiter
            # characters themselves must survive a split around Chinese text.
            value = re.sub(r"\\(?:left|right)\b","",value)
        pieces = []
        start = 0
        for match in ARCHIVE_TEXT.finditer(value):
            if fragment := value[start:match.start()].strip():
                pieces.append(r"\("+fragment+r"\)")
            if match[1] is not None:
                pieces.append(r"\(" + match[1] + "{" + match[2] + r"}\)")
            else:
                pieces.append(prose(match[3] or match[4] or match[5]))
            start = match.end()
        if fragment := value[start:].strip():
            pieces.append(r"\("+fragment+r"\)")
        return "".join(pieces)

    def math_fragment(value):
        value = _adapt_archive_commands(value)
        value = re.sub(r"\s*\n\s*", " ", value)
        value = (
            value.replace("−", "-")
            .replace("﹣", "-")
            .replace("－", "-")
            .replace("＝", "=")
            .replace("＋", "+")
            .replace("＜", "<")
            .replace("＞", ">")
            .replace("℃", r"^{\circ}\mathrm{C}")
            .replace("∛", r"\sqrt[3]")
            .replace("⇌", r"\rightleftharpoons ")
            .replace(r"\lbrack", "[")
            .replace(r"\rbrack", "]")
        )
        value = re.sub(r"(?<!\\)%", r"\\%", value)
        value = re.sub(r"[_^]\{\s*\}", "", value)
        if re.fullmatch(r"\s*[_^]\{[^{}\\]+\}\s*", value):
            value = value.translate(_ROMAN_PLAIN)
        else:
            for roman, ascii_roman in (("Ⅰ", r"\mathrm{I}"), ("Ⅱ", r"\mathrm{II}"), ("Ⅲ", r"\mathrm{III}"), ("Ⅳ", r"\mathrm{IV}")):
                value = value.replace(roman, ascii_roman)
            value = value.replace("•", r"\cdot ").replace("·", r"\cdot ").replace("×", r"\times ")
        return formula(value)

    if bare_formula and not ARCHIVE_MATH.search(text) and (
        re.search(r"\\[A-Za-z]+",text)
        or (not re.search(r"[\u3400-\u9fff]",text) and re.search(r"(?<!_)_(?!_)|\^",text))
    ):
        return math_fragment(text)
    pieces = []
    start = 0
    for match in ARCHIVE_MATH.finditer(text):
        pieces.extend((prose(text[start:match.start()]),math_fragment(match[1] or match[2])))
        start = match.end()
    return "".join((*pieces,prose(text[start:])))


def snapshot_solution(text):
    """Typeset ASCII-style powers and subscripts used in the older reviewed math keys."""
    def convert(match):
        term = match[0]
        if not any(c in term for c in "_^Σ"):
            return term
        term = term.replace("−", "-").replace("′", "'").replace("Σ", r"\sum ")
        term = re.sub(r"([_^])\(([^()]*)\)", r"\1{\2}", term)
        if term.startswith("{") and term.endswith("}"):
            term = r"\{" + term[1:-1] + r"\}"
        return r"\(" + term + r"\)"
    if not re.search(r"\\|\$", text):
        return re.sub(r"[A-Za-z0-9_=+*/^Σ′'−{}\[\]().-]+", convert, text)
    return text


def archive_math_answer(answer, reasoning):
    if not isinstance(answer,str) or answer.strip().casefold()!="corrected":
        return archive_math_text(answer) if isinstance(answer,str) else answer
    # Use an explicit final selection. For worked answers leave the key empty and use the full explanation.
    if match := re.search(r"(?:故选|应选|选)\s*([A-D]{1,4})[。.!]?\s*$",reasoning or ""):
        return match[1]
    return None


def render_archive(root, subject, rows, output, *, title, minutes, reference=None, changes=None, layout_mode="practice", selection_audit=None):
    from tempfile import TemporaryDirectory
    require(not output.exists(), "试卷输出必须使用新目录")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        folder = Path(tmp) / "book"
        result = _render_archive(root, subject, rows, folder, title, minutes, reference, changes, layout_mode, selection_audit)
        folder.rename(output)
    return result


def _render_archive(root, subject, rows, output, title, minutes, reference, changes, layout_mode, selection_audit):
    from core.topic_assembly import LABELS, badge, kind_of
    require(layout_mode in ("exam", "practice"), "排版模式无效")
    require(not output.exists(),"试卷输出必须使用新目录")
    require((minutes is None or type(minutes) is int and minutes > 0) and title.strip(),"缺试卷标题或用时")
    output.mkdir(parents=True)
    source_records=[]
    materials={}
    questions=[]
    keys=[]
    listening={}
    math_or_selective = subject == "math" or subject in SELECTIVES
    for n,q in enumerate(rows,1):
        original=q.get("occurrence_id",q["id"])
        provenance={"number":n,"id":original,"version_sha256":q["version_sha256"],
                    "position":q.get("position") or q.get("source_locator"),"url":q["source"]["url"]}
        provenance.update(year=q["year"], paper_id=q["paper_id"], original_number=q.get("original_number", q["number"]),
                          badge=("【改编题】" if changes else badge(q)), source=q["source"], original_points=q["points"],
                          **{k: q.get(k) for k in ("primary_topic", "knowledge_tags", "archive_tier", "syllabus_status",
                                                    "content_fingerprint", "difficulty_band")})
        source_records.append(provenance)
        item={"number":n,"order":n,"id":q["id"],"stem":q["stem"],"points":q["points"],
              "kind":q["kind"],"options":q.get("options") or {},"section":kind_of(q), "archive_section":kind_of(q), "source_badge": provenance["badge"]}
        if item["points"] is None:
            item["points"] = {"constructed_response": 12, "multiple_choice": 6}.get(kind_of(q), 5)
            provenance["worksheet_points"] = item["points"]
        for field in ("table", "response_area"):
            if field in q:
                item[field] = q[field]
        if subject == "physics" and kind_of(q) == "constructed_response" and q["number"] >= 13:
            item.setdefault("response_area", "calculation")
        if subject == "english" and q["kind"] == "writing":
            item["section"] = "continuation" if q.get("topic") == "读后续写" else "application"
        if subject == "chinese" and q["kind"] == "essay":
            item["section"] = "essay"
        if q.get("listening_text"):
            grouped=f'{q["paper_id"]}:{q["listen_group"]}'
            materials.setdefault(grouped,{"title":f'{q["year"]} 年听力原题组',
                                          "text":"请根据本组录音作答。"})
            item["material"]=grouped
            listening[grouped]=q["listening_text"]
        passage = q.get("passage_text")
        passage_meta = q.get("passage_meta") if isinstance(q.get("passage_meta"), dict) else None
        if passage or passage_meta:
            key = q["paper_id"] + ":" + (q.get("passage") or f"q{q['number']}")
            if key not in materials:
                caption = (
                    passage_meta["title"]
                    if passage_meta and isinstance(passage_meta.get("title"), str) and passage_meta["title"].strip()
                    else f'{q["year"]} 年原卷材料 · 原题 {q["number"]}'
                )
                entry = {"title": caption}
                if passage:
                    if subject == "english":
                        entry["text"] = clean_english_passage(passage)
                    elif math_or_selective and not changes:
                        entry["text"] = archive_math_text(passage)
                    else:
                        entry["text"] = passage
                elif not math_or_selective:
                    entry["text"] = ""
                if passage_meta and passage_meta.get("table"):
                    entry["table"] = passage_meta["table"]
                if passage_meta and passage_meta.get("asset_refs"):
                    mat_figs = []
                    mat_caps = []
                    for asset in passage_meta["asset_refs"]:
                        rel = asset.get("path")
                        require(rel, "档案共享材料图没有可排版衍生文件")
                        image = relative_path(root / q["asset_root"], rel)
                        require(image.suffix.lower() in (".png", ".jpg", ".jpeg"), "该档案共享材料图目前需导出 PNG")
                        require(image.is_file(), "档案共享材料图缺失")
                        if asset.get("sha256"):
                            require(digest(image) == asset["sha256"], "档案共享材料图哈希不符")
                        image_output = output / "figures" / image.name
                        image_output.parent.mkdir(exist_ok=True)
                        if image_output.exists() and digest(image_output) != digest(image):
                            image_output = output / "figures" / f"{digest(image)[:12]}-{image.name}"
                        if not image_output.exists():
                            copyfile(image, image_output)
                        mat_figs.append("figures/" + image_output.name)
                        mat_caps.append(asset.get("caption"))
                    if mat_figs:
                        entry["figure"] = mat_figs[0]
                        if len(mat_figs) > 1:
                            entry["extra_figures"] = mat_figs[1:]
                        if any(mat_caps):
                            entry["figure_captions"] = mat_caps
                materials[key] = entry
            item["material"] = key
        figures=[]
        captions=[]
        solution_figures = []
        for asset, solution_only in ([(a, False) for a in q.get("asset_refs", [])] +
                                     [(a, True) for a in q.get("solution_asset_refs", [])]):
            rel=asset.get("plaintext_path") if subject=="math" and q.get("legacy") is not None else asset.get("path")
            require(rel, "档案题图没有可排版衍生文件")
            image=relative_path(root / q["asset_root"],rel)
            require(image.suffix.lower() in (".png",".jpg",".jpeg"),"该档案题图目前需导出 PNG")
            expected = asset.get("plaintext_sha256") or asset.get("sha256")
            require(image.is_file() and (not expected or digest(image) == expected), "档案题图缺失或哈希不符")
            image_output=output/"figures"/image.name
            image_output.parent.mkdir(exist_ok=True)
            if not image_output.exists():
                copyfile(image,image_output)
            if solution_only:
                solution_figures.append({"path": str(image_output), "caption": asset.get("caption")})
                continue
            figures.append(image_output)
            captions.append(asset.get("caption"))
        if solution_figures:
            item["solution_figures"] = solution_figures
        if figures:
            item["archive_figures"]=figures
            item["archive_figure_captions"]=captions
        answer=q.get("reviewed_answer") or q.get("answer")
        reasoning=q.get("explanation")
        if isinstance(answer,dict):
            reasoning=answer.get("explanation") or reasoning
            answer=answer.get("reference_answer") or answer.get("option") or answer.get("value_latex")
        if figures and not changes:
            item["stem"] = _strip_figure_placeholders(item["stem"], captions)
        if math_or_selective and not changes:
            stem = item["stem"]
            if subject == "math":
                stem = re.sub(r"\s*\[图[：:][^\]\r\n]+\]", "", stem)
                if q.get("parts"):
                    stem = re.split(r"[（(]\s*子[项項]\s*[）)]",stem,maxsplit=1)[0].rstrip()
                if item["options"]:
                    stem = re.sub(r"[（(]\s*\\(?:q?quad)\s*[）)]","",stem)
            item["stem"] = archive_math_text(stem)
            item["options"] = {key:archive_math_text(value,bare_formula=True)
                               for key,value in item["options"].items()}
            if subject == "math":
                answer = archive_math_answer(answer,reasoning)
            elif isinstance(answer, str):
                answer = archive_math_text(answer)
            elif isinstance(answer, list):
                answer = [archive_math_text(v) if isinstance(v, str) else v for v in answer]
            reasoning = archive_math_text(reasoning or "")
            if subject == "math":
                reasoning = re.sub("（子项）", lambda _, nums=iter(range(1, reasoning.count("（子项）")+1)):
                                   f"（{next(nums)}）", reasoning)
        if kind_of(q) == "fill_in" and not re.search(r"_{3,}", item["stem"]) and not q.get("passage"):
            item["stem"] += " ____________"
        keys.append({"number":n,"answer":answer,"reasoning":reasoning or "",
                     "points":item["points"],"reference":provenance})
        require(answer is not None or reasoning,"原题答解空缺")
        if math_or_selective:
            item["parts"]=[{"label":v.get("label",f"（{i}）") if isinstance(v,dict) else f"（{i}）",
                            "text":v if isinstance(v,str) else v["text"]}
                           for i,v in enumerate(q.get("parts") or [],1)]
            for part, raw in zip(item["parts"], q.get("parts") or []):
                if isinstance(raw, dict):
                    part.update({k: raw[k] for k in ("points", "response_area") if k in raw})
            if not changes:
                for part in item["parts"]:
                    part["text"] = archive_math_text(part["text"])
        questions.append(item)
    section_kinds = dict.fromkeys(item["archive_section"] for item in questions)
    sections = [{"id": key, "title": "一二三四五六七八九十"[i] + "、" + LABELS[key]}
                for i, key in enumerate(section_kinds)]
    total_points = sum(q["points"] for q in questions)
    if minutes is None:
        minutes = max(20, min(120, round(total_points * 0.8 / 5) * 5))
    paper={"title":title,"subject":subject,"sections":sections, "layout_mode":layout_mode,
           "worksheet_scoring":any("worksheet_points" in r for r in source_records),
           "minutes":minutes,"points":total_points,"questions":questions,
           "materials":materials,"archive_practice":True,"check_source_fields":not changes}
    if math_or_selective:
        from mathgen.student_pdf import render
        paper["total_points"]=paper["points"]
        paper["layout"] = "math_compact" if subject == "math" else "humanities" if subject in HUMANITIES else "science"
        for item, key in zip(questions, keys):
            item["kind"] = kind_of(item)
            value = key["answer"]
            if isinstance(value, list):
                value = "、".join(map(str, value))
            paragraphs = [s for s in (("参考答案：" + str(value)) if value else "",
                                      key["reasoning"] or "来源仅提供参考答案。") if s]
            if not changes:
                paragraphs = [archive_math_text(s) for s in paragraphs]
            if subject == "math" and rows[item["number"] - 1].get("legacy"):
                paragraphs = [snapshot_solution(s) for s in paragraphs]
            item["solution_paragraphs"] = paragraphs
        render(paper,output/"paper.pdf")
        render(paper,output/"solutions.pdf",solutions=True)
    else:
        from core.language_render import render
        render(paper,output/"paper")
        render(paper,output/"solutions",answers={k["number"]:k for k in keys})
        if listening:
            render(paper,output/"listening-script",listening=listening)
    findings = None
    if layout_mode == "practice":
        from core.practice_measurements import findings as measure
        findings = list(measure(subject, paper, output / "paper.pdf"))
        require(not findings, f"真题卷作答区校验失败 {findings}")
    atomic_json(output/"answer-packet.json",keys)
    manifest={"subject":subject,"title":title,"points":paper["points"],"minutes":minutes,
              "question_count":len(keys),"paper_sha256":digest(output/"paper.pdf"),
              "mode":"adaptation" if changes else "archive_selection","references":source_records,
              "source_context":reference,"changes":changes,"answers_sha256":fingerprint(keys)}
    manifest.update(layout_mode=layout_mode, practice_findings=findings, solutions_sha256=digest(output/"solutions.pdf"),
                    selection=selection_audit or {})
    atomic_json(output/"manifest.json",manifest)
    return manifest


def adaptive_workbook(root,subject,packet,output,figure_root=None):
    source_id=packet["source_id"]
    target_region=packet.get("region","河南")
    target_series=packet.get("series")
    context=authoring_context(root,subject,source_id=source_id,region=target_region,series=target_series)
    require(packet["dna_sha256"]==context["dna_sha256"],"改编未绑定当前命题画像")
    source=context["references"][0] if subject in SELECTIVES else {}
    row=selection(root,subject,question_ids=[source_id],adaptation=source.get("exam_kind")=="adaptation_exam")[0]
    require(packet["source_version_sha256"]==row["version_sha256"],"改编引用的原题版本已改变")
    change=packet["comparison"]
    require(all(isinstance(change.get(k),str) and change[k].strip() for k in
                ("preserved_thinking","changed_condition_or_context","difficulty_basis")),
            "改编缺少思维、实质变化与难度依据")
    items=packet["questions"]
    require(items and all(q.get("stem") and q.get("answer") not in (None,"",[],{})
                          and q.get("explanation") and q.get("points",0)>0 for q in items),
            "改编题缺少题面、答案、解析或分值")
    def text_shape(stem):
        return re.sub(r"[\d０-９]+(?:[.．][\d０-９]+)?|\s+", "",stem)

    require(all(text_shape(q["stem"])!=text_shape(row["stem"]) for q in items),
            "题干与原题相同或只替换了数字")
    require(all(not q.get("passage") or packet.get("passages",{}).get(q["passage"]) for q in items),
            "改编共享材料缺失")
    if subject in SELECTIVES:
        from core.science_workflow import plan, prepare

        candidate={**packet,"subject":subject,
                   "questions":[{**q,"id":f"orig:{subject}:adapt:{source_id}:{i}",
                                 "proposed_answer":q["answer"]} for i,q in enumerate(items,1)]}
        blueprint=plan(root,subject,target_region,packet.get("target_year",row["year"]),"targeted",series=target_series)
        result=prepare(root,blueprint,candidate,output,figure_root)
        atomic_json(output/"adaptation.json",{"source_id":source_id,"source_version_sha256":row["version_sha256"],
                    "source_url":row["source"]["url"],"comparison":change,"dna_sha256":context["dna_sha256"]})
        return result
    practice=[{**q,"number":i,"paper_id":"adapted","id":f"orig:adapt:{source_id}:{i}",
               "version_sha256":fingerprint(q),"position":f"改编第 {i} 题",
               "source":row["source"],"passage_text":packet.get("passages",{}).get(q.get("passage")),
               "year":row["year"]}
              for i,q in enumerate(items,1)]
    return render_archive(root,subject,practice,output,title=packet["title"],minutes=packet["minutes"],
                          reference={"id":source_id,"version_sha256":row["version_sha256"],
                                     "position":row.get("position") or row.get("source_locator"),"url":row["source"]["url"]},
                          changes=change)


def review_workbook(output,review):
    manifest=read_json(output/"manifest.json")
    keys=read_json(output/"answer-packet.json")
    require(not (output/"publication.json").exists(),"试卷已有核对记录")
    require(review["paper_sha256"]==manifest["paper_sha256"]==digest(output/"paper.pdf")
            and fingerprint(keys)==manifest["answers_sha256"],"题面或参考答解版本不符")
    require(review["input_scope"]=="student_pdf" and
            [x["number"] for x in review["items"]]==list(range(1,len(keys)+1)),
            "缺考生卷逐题核对")
    solutions={}
    for key,row in zip(keys,review["items"],strict=True):
        require(row.get("answer") and row.get("reasoning") and row.get("consistent") is True,
                "存在缺失或未核对的题目")
        original=key["answer"]
        if isinstance(original,str) and re.fullmatch(r"[A-G]{1,4}",original):
            require(original==row["answer"],"独立选择与档案答案不符")
        steps=row.get("rubric",[])
        require(not steps or sum(x["points"] for x in steps)==key["points"],"评分分值不匹配")
        solutions[key["number"]]={**row,"points":key["points"]}
    if manifest["subject"]=="math" or manifest["subject"] in SELECTIVES:
        from mathgen.student_pdf import render
        questions=[{"id":str(r["number"]),"order":r["number"],"kind":"constructed_response","points":r["points"],
                    "solution_paragraphs":[r["answer"],r["reasoning"],
                        *[f'{step["points"]:g}分　{step["step"]}' for step in r.get("rubric",[])]]}
                   for r in solutions.values()]
        if (manifest["subject"]=="math" or manifest["subject"] in SELECTIVES) and manifest["mode"]=="archive_selection":
            for question in questions:
                question["solution_paragraphs"] = [archive_math_text(text) for text in question["solution_paragraphs"]]
        render({"title":manifest["title"],"questions":questions},output/"solutions.pdf",solutions=True)
    else:
        from core.language_render import render
        blocks=[{"number":n,"points":r["points"],"section":"practice"} for n,r in solutions.items()]
        render({"title":manifest["title"],"subject":manifest["subject"],"archive_practice":True,
                "sections":[{"id":"practice","title":"逐题答解"}],"questions":blocks},output/"solutions",solutions)
    atomic_json(output/"review.json",review)
    result={**manifest,"answer_pdf_sha256":digest(output/"solutions.pdf"),"review_sha256":fingerprint(review)}
    atomic_json(output/"publication.json",result)
    return result

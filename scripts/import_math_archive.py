"""Rebuild the 2010–2026 archive from two pinned checkouts. Keep source PDFs outside Git.

python scripts/import_math_archive.py TEX_CHECKOUT PDF_CHECKOUT [--pdf-files EXPORTED_PDF_TREE]
The optional export can be used with a blobless PDF checkout. Verify every consumed file
against its pinned Git tree before parsing it. The report lists all exceptions.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
from io import BytesIO
import unicodedata
from pypdf import PdfReader
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import quote

from PIL import Image, ImageChops
from core.paper_intake import ARCHIVE, PUBLIC, ingest
from gaokao import ROOT, digest, read_json, relative_path, require
from national_quality import source_issues
from national_tex import parse
from storage import atomic_json

TEX_REPO = "DxAThing/Gaokao-Math-Problems-Compilation"
TEX_REV = "eb6a0f156948155093f0cc2e5344e03bbb764856"
PDF_REPO = "deekur/gaokaomath"
PDF_REV = "341e6daed9739013a0abe144ceaa0ffcd5f0ead3"
LICENSE = "https://creativecommons.org/licenses/by-sa/4.0/"
PROVINCES = {"beijing": "北京", "shanghai": "上海", "tianjin": "天津", "zhejiang": "浙江",
             "jiangsu": "江苏", "anhui": "安徽", "chongqing": "重庆", "fujian": "福建",
             "guangdong": "广东", "hubei": "湖北", "hunan": "湖南", "jiangxi": "江西",
             "liaoning": "辽宁", "shaanxi": "陕西", "shandong": "山东", "sichuan": "四川"}


def git_tree(repo, rev, *prefix):
    raw = subprocess.check_output(["git", "-C", repo, "ls-tree", "-rz", rev, "--", *prefix])
    tree = {}
    for entry in raw.decode().split("\0"):
        if entry:
            header, name = entry.split("\t", 1)
            tree[name] = header.split()[-1]
    return tree


def verified(base, name, tree):
    data = relative_path(base, name).read_bytes()
    if name.endswith(".tex") and b"\r\n" in data:
        # Git for Windows may convert checkout line endings. Hash the canonical Git bytes.
        canonical = data.replace(b"\r\n", b"\n")
        if hashlib.sha1(f"blob {len(canonical)}\0".encode() + canonical).hexdigest() == tree[name]:
            data = canonical
    oid = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
    require(oid == tree[name], f"上游 Git blob 校验失败 {name}")
    return data


def source(repo, rev, name, tree, data):
    return {"url": f"https://github.com/{repo}/blob/{rev}/{quote(name)}", "commit": rev, "path": name,
            "git_blob_sha": tree[name], "sha256": hashlib.sha256(data).hexdigest()}


def pdf_key(title):
    for a, b in (("III", "3"), ("II", "2"), ("I", "1"), ("秋", ""), ("（", ""), ("）", ""),
                 ("年", ""), ("卷", "")):
        title = title.replace(a, b)
    return title.replace("2024全国甲", "2024全国")


def original_numbers(tex):
    count = 0
    for m in re.finditer(r"\\setcounter\{probnum\}\{(\d+)\}|\\reuseproblemnumber|\\begin\{problem\}(?:\[([A-Z]+)\])?", tex):
        if m[1]:
            count = int(m[1])
        elif m[0] == r"\reuseproblemnumber":
            count -= 1
        else:
            count += 1
            yield str(count) + (m[2] or "")


def figure(tex_dir, tree, asset, dest):
    path = Path(asset)
    if asset.startswith("img_repaint/") and path.suffix == ".tex":
        path = Path("img", *path.parts[1:]).with_suffix(".png")
    name = path.as_posix()
    if name not in tree or path.suffix.lower() not in (".png", ".jpg", ".jpeg"):
        return None
    verified(tex_dir, name, tree)
    with Image.open(tex_dir / name) as img:
        base = Image.new("RGB", img.size, "white")
        rgba = img.convert("RGBA")
        base.paste(rgba, mask=rgba.getchannel("A"))
        bbox = ImageChops.difference(base, Image.new("RGB", base.size, "white")).getbbox()
        if not bbox:
            return None
        base = base.crop(bbox)
        base.thumbnail((1000, 1000), Image.Resampling.LANCZOS)
        # Lossless palette compression for monochrome and indexed diagrams.
        if base.getcolors(256):
            base = base.convert("P", palette=Image.Palette.ADAPTIVE, colors=256)
        local = dest / (tree[name] + ".png")
        base.save(local, optimize=True)
    return local.name, {"path": name, "git_blob_sha": tree[name], "png_sha256": digest(local)}


def pdf_pages(data):
    return [re.sub(r"[^\u3400-\u9fff]", "", unicodedata.normalize("NFKC", page.extract_text() or ""))
            for page in PdfReader(BytesIO(data)).pages]


def matching_page(stem, pages):
    # A locator only. Shared Chinese phrases do not independently verify formulas or answers.
    runs = re.findall(r"[\u3400-\u9fff]{4,}", stem)
    anchors = {run[i:i + 4] for run in runs for i in range(len(run) - 3)}
    scores = [sum(a in page for a in anchors) for page in pages]
    best = max(scores, default=0)
    if best >= 2 and scores.count(best) == 1:
        return scores.index(best) + 1
    return None


def question(row, original, tex_dir, tree, temp, section):
    answer = row["reference_answer"]
    reason = row["explanation"] or ""
    q = {"number": row["number"], "original_number": original, "kind": row["kind"],
         "stem": row["stem"], "options": row["options"], "answer": answer,
         "explanation": reason, "position": {**row["source_lines"], "answer_lines": row["answer_lines"]},
         "points": None, "missing_points": True, "source_points_unreported": True}
    if row["parts"]:
        # The complete stem preserves nested enumerations and their order.
        q["stem"] = re.sub(r"（子项）", lambda _, seq=iter(range(1, 100)): f"（{next(seq)}）", q["stem"])
    if original[-1].isalpha():
        q["stem"] = re.sub(r"^\[[A-Z]+\]\s*", "", q["stem"])
    if re.search("选[考做]|附加", section):
        q.update(syllabus_status="legacy_elective", syllabus_reason="原卷" + section)
    if row["kind"] in ("single_choice", "multiple_choice"):
        key = re.sub(r"[\s、,，.。]", "", answer or "")
        choices = [k for k, v in row["options"].items() if re.sub(r"\s", "", v) == re.sub(r"\s", "", answer or "")]
        tail = re.search(r"(?:故选|应选|答案为|正确选项为)\s*[:：]?\s*([A-D]+)[.。．\s]*$", reason)
        if re.fullmatch(r"[A-D]{1,4}", key):
            q["answer"] = key
            if tail and tail[1] != key:
                q["conflict_severity"] = "material"
        elif len(choices) == 1 or tail:
            q["answer"] = choices[0] if choices else tail[1]
            q["source_answer"] = answer
            if tail and choices and tail[1] != choices[0]:
                q["conflict_severity"] = "material"
        else:
            q.update(source_answer=answer, answer=None, missing_answer=True)
    elif not answer:
        q["answer"] = "见解析" if reason else None
    if not q["answer"] or (not reason and re.fullmatch(r"略|见解析|详见解析|证明略", str(q["answer"]))):
        q["missing_answer"] = True
    if source_issues("", (answer or "") + reason):
        q["conflict_severity"] = "material"
    images, parents, captions = [], [], {}
    for i, asset in enumerate(dict.fromkeys(row["assets"]), 1):
        converted = figure(tex_dir, tree, asset, temp)
        if not converted:
            q["missing_figure"] = True
            continue
        name, parent = converted
        label = f"图{i}"
        images.append(name)
        parents.append(parent)
        captions[name] = label
        marker = "[图：" + asset + "]"
        q["stem"] = q["stem"].replace(marker, label)
        q["options"] = {k: v.replace(marker, label) for k, v in q["options"].items()}
    if images:
        q.update(images=images, image_sources=parents, image_captions=captions)
    if row["assets"] or re.search("如图|下图|图[中示]|框图如下", q["stem"]):
        q["requires_figure"] = True
    if any(p["children"] for p in row["subquestion_tree"]) or row["tables_latex"] or re.search(
            r"\\begin\{(?:circlelist|tikzpicture|tabular)\}|\\item\[", row["raw_problem_latex"]):
        q.update(raw_problem_latex=row["raw_problem_latex"], incomplete_text=True)
    if r"\begin{tikzpicture}" in q["stem"]:
        q.update(requires_figure=True, missing_figure=True)
    if row["answer_assets"]:
        q["solution_figure_unavailable"] = True
    if row["answer_assets"] or re.search(r"\\begin\{", q["stem"] + reason + str(answer)):
        # Embedded tables, piecewise arrays and matrices need structured rendering.
        q.update(incomplete_text=True, layout_review_required=True)
    return q


def run(root, tex_dir, pdf_repo, pdf_files):
    tex = git_tree(tex_dir, TEX_REV, "content", "img", "img_repaint")
    pdf = git_tree(pdf_repo, PDF_REV, "普通高考")
    pdf_names = {Path(p).stem.split("(")[0]: p for p in pdf if p.endswith(".pdf")}
    core = {p.stem for p in (root / PUBLIC / "math").glob("*.json")}
    core_paths = {r["tex"]["path"] for r in read_json(root / "data/national/acquisition.json")["records"]
                  if r["id"] in core}
    for y in (2025, 2026):
        if f"{y}-cn-math-national-1" in core:
            core_paths.add(f"content/{y}/national_paper_1.tex")
    skipped, tracked = [], []
    for path in sorted(tex):
        if not re.fullmatch(r"content/(?:201\d|202[0-6])/[^/]+\.tex", path):
            continue
        if path in core_paths or path.endswith("_spring.tex"):
            skipped.append({"path": path, "reason": "core" if path in core_paths else "春季单独招生"})
            continue
        data = verified(tex_dir, path, tex)
        body = data.decode("utf-8-sig")
        title = re.search(r"\\chapter\{([^}]+)\}", body)[1]
        other = pdf_names.get(pdf_key(title))
        if not other:
            skipped.append({"path": path, "reason": "未能唯一对应普通高考 PDF"})
            continue
        pdf_data = verified(pdf_files, other, pdf)
        pages = pdf_pages(pdf_data)
        try:
            rows = parse(body)
        except ValueError as exc:
            skipped.append({"path": path, "reason": str(exc)})
            continue
        year, stem = int(Path(path).parent.name), Path(path).stem
        series = re.sub(r"_(?:liberal|science)$", "", stem)
        track = stem.rsplit("_", 1)[-1]
        regions = re.search(r"\(([^)]+)\)", other)
        region_names = list(dict.fromkeys(filter(None, re.split(r"[,，.、]", regions[1])))) if regions else [PROVINCES[series]]
        identifier = f"{year}-archive-math-" + stem.replace("_", "-")
        src = source(TEX_REPO, TEX_REV, path, tex, data)
        src.update(title=title, attribution="DxAThing and contributors", license=LICENSE,
                   comparison_pdf=source(PDF_REPO, PDF_REV, other, pdf, pdf_data))
        src["comparison_pdf"].update(attribution="deekur/gaokaomath", license="https://creativecommons.org/licenses/by/4.0/")
        by_line = body.splitlines()
        output = root / ARCHIVE / "math" / (identifier + ".json")
        # Some 大纲 transcriptions add a generic elective heading above the sole final question.
        # The companion paper numbers 17–22 in a single constructed-response section.
        final_compulsory = (stem.startswith("syllabus_") and len(rows) == 22 and
                            [r["number"] for r in rows if r["kind"] == "optional_response"] == [22] and
                            "".join(pages).count("解答题") == 1 and
                            not re.search("选考题|任选|选做|选答", "".join(pages)))
        with TemporaryDirectory() as folder:
            questions = []
            for row, num in zip(rows, original_numbers(body), strict=True):
                section = next(re.search(r"\\section\{([^}]+)\}", line)[1] for line in
                               reversed(by_line[:row["source_lines"]["start"]]) if r"\section{" in line)
                if final_compulsory and num == "22":
                    q = question({**row, "kind": "constructed_response"}, num, tex_dir, tex, Path(folder), "解答题")
                    q["section_review"] = {"tex_heading": section, "comparison_pdf_heading": "三、解答题"}
                else:
                    q = question(row, num, tex_dir, tex, Path(folder), section)
                if page := matching_page(row["stem"], pages):
                    q["position"]["comparison_pdf_page"] = page
                questions.append(q)
            doc = {"id": identifier, "subject": "math", "title": title, "year": year, "exam_kind": "official_exam",
                   "series_id": "cn-" + series.replace("_paper", "").replace("_", "-"), "regions": region_names,
                   "track": track if track in ("liberal", "science") else "unified",
                   "source": src, "questions": questions, "question_count": len(rows), "points": None}
            if not output.exists():
                ingest(root, doc, images=Path(folder), archive=True)
            else:
                check_root = Path(folder) / "verify"
                ingest(check_root, doc, images=Path(folder), archive=True)
                candidate = check_root / ARCHIVE / "math" / output.name
                require(read_json(candidate) == read_json(output), f"归档内容或来源改变 {identifier}")
                for png in (candidate.parent / "assets").glob("*.png"):
                    require(digest(output.parent / "assets" / png.name) == png.stem, "已入库题图校验失败")
        tracked.append(read_json(output))
    return summarize(root, tracked, skipped)


def summarize(root, tracked, skipped):
    groups = defaultdict(Counter)
    totals = Counter()
    seen, tracks = set(), defaultdict(set)
    for doc in tracked:
        counts = Counter(papers=1, questions=len(doc["questions"]))
        for q in doc["questions"]:
            fp = q["content_fingerprint"]
            counts["active" if q["syllabus_status"] == "active" else "inactive"] += 1
            counts["usable"] += int(q["usable_for_practice"])
            counts["active_and_usable"] += int(q["usable_for_practice"] and q["syllabus_status"] == "active")
            counts["missing_figure"] += int(bool(q.get("missing_figure")))
            counts["duplicate_occurrences"] += int(fp in seen)
            counts["cross_track_duplicates"] += int(("liberal" if doc["track"] == "science" else "science")
                                                    in tracks[fp] and doc["track"] in ("science", "liberal"))
            seen.add(fp)
            tracks[fp].add(doc["track"])
        totals.update(counts)
        groups[doc["year"], doc["series_id"]].update(counts)
    years, series = defaultdict(Counter), defaultdict(Counter)
    for (year, name), counts in groups.items():
        years[year].update(counts)
        series[name].update(counts)
    report = {"by_year": dict(sorted(years.items())), "by_series": dict(sorted(series.items())),
              "sources": {TEX_REPO: TEX_REV, PDF_REPO: PDF_REV}, "totals": totals,
              "year_series": [{"year": y, "series": s, **counts} for (y, s), counts in sorted(groups.items())],
              "skipped": skipped}
    atomic_json(root / ARCHIVE / "math-summary.json", report)
    print(dict(totals))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("tex", type=Path)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--pdf-files", type=Path)
    args = parser.parse_args()
    run(args.root, args.tex.resolve(), args.pdf, (args.pdf_files or args.pdf).resolve())

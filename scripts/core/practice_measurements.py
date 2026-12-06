"""Compare practice layout receipts with stroked paths in the actual student PDF."""
import re

from pypdf import PdfReader, Transformation
from reportlab.lib.units import cm

from gaokao import digest, read_json
from core.editorial_rules import calculation_height, humanities_response, practice_header, science_response
from subjects import HUMANITIES


def horizontal_segments(page):
    matrix = Transformation()
    stack, path, lines = [], [], []
    start = None
    for args, op in page.get_contents().operations:
        if op == b"q":
            stack.append(matrix)
        elif op == b"Q":
            matrix = stack.pop()
        elif op == b"cm":
            matrix = Transformation(tuple(map(float,args))).transform(matrix)
        elif op in (b"m", b"l"):
            end = matrix.apply_on(tuple(map(float,args)))
            if op == b"l" and start and abs(end[1]-start[1]) < .1:
                path.append((min(start[0],end[0]),max(start[0],end[0]),end[1]))
            start = end
        elif op in (b"S", b"s", b"n"):
            if op != b"n":
                lines.extend(path)
            path, start = [], None
    return lines


def required_spaces(subject, q, number):
    from core.language_render import chinese_space

    if q["kind"] == "constructed_response":
        if subject == "math" or subject == "physics" and (number >= 13 or q.get("response_area")=="calculation"):
            return [("blank",calculation_height(q["points"]),0)]
        if subject in ("chemistry","biology"):
            if q.get("response_area") == "calculation":
                return [("blank",5.5,0)]
            parts = q.get("parts")
            expected = []
            for text in ([p["text"] for p in parts] if parts else [q["stem"]]):
                if space := science_response(text, whole=not parts):
                    kind, height = space
                    rows = 5 if height>=3.4 else 2
                    expected.append((kind, height, rows if kind=="lined" else 0))
            return expected
        if subject in HUMANITIES:
            if q.get("response_area") in ("drawing", "calculation"):
                return [("blank", 5.5, 0)]
            parts = q.get("parts")
            if parts:
                expected = []
                default_part_pts = (q["points"] / len(parts)) if q.get("points") is not None else None
                for part in parts:
                    kind, height = humanities_response(
                        subject,
                        part["text"],
                        points=part.get("points", default_part_pts),
                        response_area=part.get("response_area"),
                        whole=False,
                    )
                    rows = len(range(8, int(height * cm + 8) - 3, 20)) if kind == "lined" else 0
                    expected.append((kind, height, rows))
                return expected
            kind, height = humanities_response(
                subject,
                q["stem"],
                points=q.get("points"),
                response_area=q.get("response_area"),
                whole=True,
            )
            rows = len(range(8, int(height * cm + 8) - 3, 20)) if kind == "lined" else 0
            return [(kind, height, rows)]
    elif subject == "english":
        if q["section"] == "application":
            return [("lined",7.8,11)]
        if q["section"] == "continuation":
            return [("lined",8.2,12)]*2
    elif subject == "chinese":
        space = chinese_space(q)
        if space and space[0] != "small_grid":
            return ([("lined",2.8,4)]*2 if space[0]=="translation" else
                    [("lined",space[1],6 if space[1]>=4 else 2)])
    return []


def archive_fields(subject, questions, pages):
    # Map each extracted character to its actual text baseline in reading order.
    chars, locations, rules = [], [], []
    for index, page in enumerate(pages):
        def collect(text, cmatrix, tmatrix, font, size):
            at = Transformation(tuple(tmatrix)).transform(Transformation(tuple(cmatrix))).apply_on((0, 0))
            for char in text:
                if not char.isspace():
                    chars.append(char)
                    locations.append((index, -at[1]))
        page.extract_text(visitor_text=collect)
        rules.extend((index, -y, right-left) for left, right, y in horizontal_segments(page))
    compact = "".join(chars)
    offset, starts = 0, []
    for q in questions:
        badge = "".join(q["source_badge"].split())
        at = compact.find(badge, offset)
        if at < 0:
            yield q["number"], "archive_badge", "原卷出处未按顺序印入学生卷"
            return
        starts.append(at)
        offset = at + len(badge)
    for q, start, stop in zip(questions, starts, [*starts[1:], len(compact)]):
        if q["kind"] in ("single_choice", "multiple_choice") and not re.search("[（(][)）]", compact[start:stop]):
            yield q["number"], "practice_choice", "选择题缺作答括号"
        if q["kind"] in ("fill_in", "grammar_gap", "recitation", "gap_match"):
            floor = (5 if subject == "math" else 3.5) * cm
            end = locations[stop] if stop < len(locations) else (len(pages), 0)
            count = sum(locations[start] <= (i, y) < end and floor - 1 <= w < 400 for i, y, w in rules)
            required = max(1, len(re.findall(r"_{3,}", q["stem"])))
            if count < required:
                yield q["number"], "practice_fill", "填空题缺足够物理宽度的作答横线"


def findings(subject, paper, pdf):
    meta = pdf.with_suffix(".layout.json")
    if not meta.is_file():
        yield 1,"practice_layout","缺学生卷作答区测量记录"
        return
    layout = read_json(meta)
    if layout.get("paper_sha256") != digest(pdf) or layout.get("mode") != "practice":
        yield 1,"practice_layout","作答区记录与学生卷版本不符"
        return
    pages = PdfReader(pdf).pages
    if paper.get("archive_practice") and paper.get("check_source_fields"):
        yield from archive_fields(subject, paper["questions"], pages)
    from core.release_checks import CARD
    text = ["".join((page.extract_text() or "").split()) for page in pages]
    if CARD.search("".join(text)):
        yield 1,"practice_answer_card","学生 PDF 残留分离版作答提示"
    header = text[0]
    if practice_header(len(paper["questions"])) not in header:
        yield 1,"practice_header","卷头缺题卡合一版作答说明"
    vectors, measured, seen = {}, {}, set()
    for area in layout["answer_areas"]:
        n, page = area["number"], area["page"]
        if not 1 <= page <= len(pages):
            yield n,"practice_layout","作答区页码越界"
            continue
        if page not in vectors:
            vectors[page] = horizontal_segments(pages[page-1])
        x, y, w, h = area["x"], area["y"], area["width"], area["height_cm"]*cm
        box = page,x,y,w,h
        bounds = pages[page-1].mediabox
        if (box in seen or w < 420 or x < 0 or y < 0 or
                x+w > float(bounds.width)+.1 or y+h > float(bounds.height)+.1):
            yield n,"practice_layout","作答区缺通栏宽度、重复或落在页外"
            continue
        seen.add(box)
        lines = vectors[page]
        full = sorted({round(at,1) for left,right,at in lines if
                       abs(left-x)<1 and abs(right-x-w)<1 and y-.3 <= at <= y+h+.3})
        if area["kind"] == "blank":
            # Corner coordinates in the PDF and the receipt describe the final
            # stretched box; calculation_height is only its minimum height.
            valid = not full and all(any(abs(left-edge)<.3 and abs(right-left-9)<.3 and abs(at-level)<.4
                           for left,right,at in lines) for edge in (x,x+w-9) for level in (y,y+h))
        else:
            valid = (area["kind"] == "lined" and len(full) == area["lines"] and full and
                     full[0]-y < 20 and y+h-full[-1] < 22 and
                     all(17 < b-a < 21 for a,b in zip(full,full[1:])))
        if not valid:
            yield n,"practice_vectors","PDF 实际横线或空白角标与作答区记录不符"
            continue
        if area.get("continuation") and area["kind"] == "lined" and measured.get(n) and measured[n][-1][0] == "lined":
            prev_kind, prev_h, prev_lines = measured[n][-1]
            measured[n][-1] = (prev_kind, prev_h + h / cm, prev_lines + len(full))
        else:
            measured.setdefault(n,[]).append((area["kind"], h/cm, len(full)))
    for i,q in enumerate(paper["questions"],1):
        n = q.get("number",q.get("order",i))
        expected = required_spaces(subject,q,n)
        actual = measured.get(n,[])
        if expected and (len(actual)!=len(expected) or any(
                a!=b or h+.01<min_h or rows<min_rows
                for (a,h,rows),(b,min_h,min_rows) in zip(actual,expected))):
            yield n,"practice_writing_space","PDF 缺少足量且独立的作答区"

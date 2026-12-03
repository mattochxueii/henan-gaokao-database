"""Deterministic preflight checks for a standard paper and its actual artifacts."""
import re
from collections import Counter
from fractions import Fraction
from math import pi, sqrt
from pathlib import Path

from gaokao import read_json, require
from core import marking_standards as marking
from core.editorial_rules import item_text

VERSION = "henan-standard-release-v1"
SUBJECT_COUNTS = {"chinese":22,"math":19,"english":67,"physics":15,"chemistry":18,"biology":21}
SCIENCE = {"physics","chemistry","biology"}
HUMANITIES = {"politics","history","geography"}
SELECTIVE = SCIENCE | HUMANITIES


def is_henan_standard(subject, paper):
    """Return True when the paper uses the legacy Henan 6-subject standard structure."""
    if subject not in SUBJECT_COUNTS:
        return False
    policy = (paper or {}).get("exam_policy") or {}
    region = policy.get("region")
    series = policy.get("series")
    if region and region != "河南":
        return False
    if series:
        expected = f"cn-ha-{subject}-selective" if subject in SCIENCE else "cn-new-gaokao-1"
        if series != expected:
            return False
    return True


CARD = re.compile(r"(?:请)?(?:按(?:如下格式)?)?在答题卡(?:的)?相应位置作答(?:[，,]?\s*在试题卷上作答无效)?|在试题卷上作答无效|请将答案填在答题卡的相应位置")
TERMS = ("氧化数","气体活度","伯碳原子","同源体","居群","腐屑","生产者现存量","连锁相位",
         "水平磁力","项目参考评分","候选答","主语域","示文","自行扣扣","监考：",
         "数量投影","项目自拟评分","校核独立核定答案","Gate item:","把关题：")
WORDS = re.compile(r"[A-Za-z]+(?:['’-][A-Za-z]+)*")
SPEAKER = re.compile(r"^(?:M|W):\s*",re.M)
CIRCLE = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫"
HEAD = re.compile(r"^#{2,4}\s+(?:第\s*)?(\d+)\s*(?:[.．、（(]|题)",re.M)
HEDGE = re.compile(r"支持|有助于|提供了证据|仍需.{0,20}证据|不能确定")
TOPICS = {
    "periodic":r"元素周期表|元素周期律|同主族|电子排布|价电子排布|原子序数.{0,28}元素",
    "molecular_genetics":r"中心法则|基因表达|转录.{0,40}翻译|mRNA|DNA复制|染色体变异|基因突变|表观遗传",
    "bioengineering":r"载体.{0,30}(?:连接|构建)|双酶切|重组质粒|PCR|引物|基因工程|转基因|凝胶电泳",
    "ac":r"交变电流|正弦交流|变压器|交流电源",
    "oscillation":r"简谐|振动图|波形|位移.{0,14}周期|机械波.{0,20}波长",
    "induction_rod":r"(?:导体棒|金属棒).{0,130}(?:感应|切割|安培力|磁场)|(?:切割|感应).{0,90}(?:导体棒|金属棒)",
    "projectile_or_circle":r"平抛|抛体|向心力|圆周运动|半周|圆轨道",
}
MATH_TECHNIQUE = re.compile(r"[a-z][a-z0-9_-]{2,63}")
CORE_ENGLISH = frozenset("""the a an and or but at in on with by from to of for about from as is are was were be been
 have has had do does did can could may might must should will would i we you he she it they their them
 this that these those not no yes all some any much many most more less only then when what where while
 if even also often always never usually other another one two three first last here there just very
 each both own your our its my who which such because so how over under up out before after through
 during into just make made get got go went come came take took look see saw know give think say tell
 keep use need want find leave put read write work time day place year people man woman child school
 book home house room part way thing great good bad new old long short little large big high low next
 help start stop end light water city town right left live life group small change different important
 same show mean let try call set well early open close move play answer meet around without still""".split())


def numbered_sections(text):
    headings=list(HEAD.finditer(text))
    return {int(h[1]): text[h.end():(headings[i+1].start() if i+1<len(headings) else len(text))]
            for i,h in enumerate(headings)}


def listening_words(listening):
    # Count numerals/times as spoken tokens, contractions as words, and exclude speaker labels.
    return len(re.findall(r"\b[A-Za-z0-9]+(?:['’:-][A-Za-z0-9]+)*",
                          SPEAKER.sub("", "\n".join(listening.values()))))


def layout_evidence(pdf):
    """Read the actual 25×36 legacy or 20×50 new manuscript grid drawn by ReportLab."""
    if pdf is None or not pdf.is_file():
        return {}
    from pypdf import PdfReader

    marker = False
    # Count independent stroked drawing paths. A valid grid is one path with 21/26 verticals and 2 horizontals.
    counts = Counter()
    for page in PdfReader(pdf).pages:
        content = page.get_contents()
        if content is None:
            continue
        strokes = []
        grid_right_edges = []
        start = None
        for coords, op in content.operations:
            if op == b"m":
                start = tuple(map(float,coords))
            elif op == b"l" and start is not None:
                end = tuple(map(float,coords))
                strokes.append((start,end))
                start = end
            elif op in (b"S",b"s",b"n"):
                vertical = [(a,b) for a,b in strokes if abs(a[0]-b[0])<1e-5 and abs(a[1]-b[1])>4]
                flat = [(a,b) for a,b in strokes if abs(a[1]-b[1])<1e-5 and abs(a[0]-b[0])>400]
                if len(strokes)==len(vertical)+2 and len(vertical) in (21,26) and len(flat)==2:
                    counts[len(vertical)-1]+=1
                    grid_right_edges.append((max(a[0] for a,_ in vertical), min(a[1] for a,_ in flat)))
                strokes = []
                start = None
        if grid_right_edges:
            def locate(text, user_matrix, text_matrix, font, size):
                nonlocal marker
                x, y = text_matrix[4:6]
                # A font subset may split the digits and the CJK suffix into separate operators.
                if re.fullmatch(r"\s*▲?\s*800\s*字?\s*",text) and any(
                    0 <= x-right <= 12 and abs(y-base) <= 5 for right,base in grid_right_edges
                ):
                    marker = True

            page.extract_text(visitor_text=locate)
    return {"essay_grid_cells":sum(width*count for width,count in counts.items()),
            "essay_columns_and_rows":dict(counts),
            "essay_800_mark":marker}


def from_folder(folder, pdf):
    def read(name):
        path=folder/name
        return path.read_text(encoding="utf-8-sig") if path.is_file() else ""
    path = folder/"independent-review.json"
    items = read_json(path).get("items",[]) if path.is_file() else []
    rendered=numbered_sections(read("solutions.md"))
    if not rendered and (candidate:=folder/"raw-ai-candidate.json").is_file():
        rendered={n:"\n".join(q["solution"]["paragraphs"])
                  for n,q in enumerate(read_json(candidate)["questions"],1)}
    return {"student_md":read("paper.md"),"solutions":rendered,"solutions_md":read("solutions.md"),
            "listening_md":read("listening-script.md"),
            "reviews":{i.get("number",n):i for n,i in enumerate(items,1)},
            "student_pdf":pdf,"figure_folder":folder}


def choice_findings(rows, answers, subject):
    # Listening and written single-choice sections have different option alphabets.
    keys=[(n,key) for n,(q,key) in enumerate(zip(rows,answers,strict=True),1)
          if q["kind"]=="single_choice" and isinstance(key,str) and len(key)==1]
    groups=[keys]
    if subject=="english":
        groups=[[r for r in keys if r[0]<=20],[r for r in keys if r[0]>20]]
    for group in groups:
        if not group:
            continue
        total=len(group)
        cap=3 if total in (8,9) else 5 if total in (14,15,16) else total
        for key,count in Counter(key for _,key in group).items():
            if count>cap or count/total>.45:
                yield next(n for n,k in group if k==key),"answer_distribution",f"单选{key}有{count}/{total}题，超过上限"
        for start in range(len(group)-3):
            run=group[start:start+4]
            if len({k for _,k in run})==1 and run[-1][0]-run[0][0]==3:
                yield run[0][0],"answer_streak",f"第{run[0][0]}至{run[-1][0]}题连续选{run[0][1]}"
        if total >= 10:
            observed = {opt for n, _ in group for opt in (rows[n - 1].get("options") or ())}
            alphabet = (
                sorted(observed) if observed
                else (["A", "B", "C"] if subject == "english" and group[0][0] <= 20 else ["A", "B", "C", "D"])
            )
            for opt in alphabet:
                streak_start = None
                streak_len = 0
                for idx, (n, key) in enumerate(group):
                    if key != opt:
                        if streak_len == 0:
                            streak_start = n
                        streak_len += 1
                    else:
                        if streak_len >= 10:
                            yield streak_start, "answer_option_absent_streak", f"第{streak_start}至{group[idx - 1][0]}题连续{streak_len}题缺失选项{opt}"
                            break
                        streak_len = 0
                else:
                    if streak_len >= 10:
                        yield streak_start, "answer_option_absent_streak", f"第{streak_start}至{group[-1][0]}题连续{streak_len}题缺失选项{opt}"
    if subject == "math":
        multi = [
            (n, "".join(key) if isinstance(key, list) else key)
            for n, (q, key) in enumerate(zip(rows, answers, strict=True), 1)
            if q.get("kind") == "multiple_choice" and key
        ]
        if len(multi) >= 3:
            sizes = {len(set(k)) for _, k in multi if isinstance(k, str)}
            if sizes and not ({2, 3} <= sizes):
                yield multi[0][0], "math_multiple_choice_mix", f"数学多选题正解项数均为{sorted(sizes)}项，须同时包含2选与3选"
    if subject != "english":
        sc_with_stem = [(n, q) for n, q in enumerate(rows, 1) if q.get("kind") == "single_choice" and q.get("stem")]
        if len(sc_with_stem) >= 14:
            neg = [
                n for n, q in sc_with_stem
                if re.search(
                    r"错误的|不正确的|不合理的|不符合|不恰当的|有误的|不能(?:达到|实现|用|共存)|不包括|不属于|不成立",
                    q["stem"],
                )
            ]
            if len(neg) < 2:
                yield sc_with_stem[0][0], "choice_prompt_polarity", (
                    f"{len(sc_with_stem)}道单选仅{len(neg)}道逆向设问（错误的/不正确的是），禁止清一色全问“正确的是”"
                )


def chinese_checks(paper, rows, texts, metrics):
    materials=paper["materials"]
    images=set("犬马风月火雁鹤舟柳蝉雪梅猿")
    poem=materials[rows[14]["material"]]["text"].split("【")[0]
    oral=rows[16]["stem"].split("（3）")[-1]
    shared=[i for i in sorted(images) if i in poem and i in oral]
    if shared:
        yield 17,"chinese_imagery","古诗和开放默写重复意象："+ "、".join(shared)
    for n,q in enumerate(rows,1):
        stem=q["stem"]
        if q.get("material") not in materials:
            continue
        chunks=[t.strip() for t in re.split(r"\n\s*\n",materials[q["material"]]["text"]) if t.strip()]
        for match in re.finditer(r"((?:首段?[、和及与，]?末(?:两)?|首|末|第\s*[0-9一二三四五六七八九十]+\s*)段)[^。“”]{0,20}?(?:(一|两|三|\d+)处|中的?|的|原词)“([^”]{1,18})”",stem):
            where,count,word=match.groups()
            indices=[0,-1] if "首" in where and "末" in where else [0] if "首" in where else [-1] if "末" in where else []
            if not indices:
                raw=re.search(r"[0-9一二三四五六七八九十]+",where)[0]
                indices=[int(raw)-1 if raw.isdigit() else "一二三四五六七八九十".find(raw)]
            counts=[chunks[i].count(word) if -len(chunks)<=i<len(chunks) else 0 for i in indices]
            minimum={"一":1,"两":2,"三":3}.get(count, int(count) if count and count.isdigit() else 1)
            if any(x==0 for x in counts) or sum(counts)<minimum:
                yield n,"chinese_paragraph_quote",f"“{word}”在{where}分别出现{counts}次"
    if not any(re.search(r"词语|成语|语病|病句|修改|修辞|标点|衔接|用词|辨析",t)
               for t in texts[17:21]):
        yield 18,"chinese_language_coverage","四道语用题缺词语、病句、修辞、标点或衔接"
    if paper.get("layout_mode")=="practice" and metrics:
        n=metrics["essay_grid_cells"]
        if metrics["essay_columns_and_rows"]!={20:50} or not metrics["essay_800_mark"]:
            yield 22,"chinese_essay_grid",f"实际作文稿纸{n}格，800字标尺{'有' if metrics['essay_800_mark'] else '缺失'}"
    if paper.get("release_rules")==VERSION:
        # The theme identifiers declare the material's main conflict, rather than tagging repeated surface words.
        themes=[v.get("theme_id") for k,v in materials.items() if k in
                {rows[n-1].get("material") for n in (1,6,18,22)}]
        if len(themes)!=4 or any(not t for t in themes) or len(set(themes))!=4:
            yield 1,"chinese_theme_overlap","四组原创材料需登记各自不同的核心冲突主题"
        question = rows[10]
        if re.search(r"加点|加點", question["stem"]):
            text = materials.get(question.get("material"), {}).get("text", "").split("【注】", 1)[0]
            marks = re.findall(r"<dot>[\u3400-\u9fff，。；、！？：]+</dot>", text)
            if len(marks) < 4:
                yield 11, "chinese_missing_dots", f"文言词语题要求辨析加点词，材料只有{len(marks)}处有效着重号，应至少有4处"
        for name, material in materials.items():
            body, heading, notes = material["text"].partition("【注】")
            if not heading:
                continue
            marks = set(re.findall(r"[①-⑳]", notes))
            missing = sorted(marks.difference(body))
            if missing:
                number = next((n for n, q in enumerate(rows, 1) if q.get("material") == name), 0)
                yield number, "chinese_missing_note_refs", "材料正文缺少注释标记："+"、".join(missing)


def chinese_warnings(paper, student_text):
    from core.chinese_corpus import plain
    from core.language_corridor import student_fields

    if not student_text:
        student_text = "\n".join(text for _, text in student_fields(paper))
    count = len(plain(student_text))
    if count < 8300:
        yield 0, "chinese_total_length", f"学生卷约{count}个汉字，低于8300字，建议核对阅读和题面体量"
    rows = paper["questions"]
    if len(rows) < 17:
        return
    poetry = paper.get("materials", {}).get(rows[14].get("material"), {})
    poem_text = poetry.get("title", "") + "\n" + poetry.get("text", "")
    dictation = rows[16]["stem"]
    for pattern in (r"金陵|建康|六朝|石头城|台城", r"长安|关中|咸阳", r"洛阳|洛邑",
                    r"汴京|汴梁|汴州", r"临安|钱塘", r"姑苏|吴门", r"怀古|咏史|吊古"):
        poem = re.search(pattern, poem_text)
        memory = re.search(pattern, dictation)
        if poem and memory:
            yield 17, "chinese_poetry_recitation_overlap", f"第15题古诗与第17题默写的地点或题材重叠（{poem[0]}／{memory[0]}）"
            break


_ENGLISH_24H_TIME = re.compile(r"(?<![\d:])(?:0\d|1[3-9]|2[0-3]):[0-5]\d(?![\d:])")
_ENGLISH_ASTERISK = re.compile(
    r"(?:[$£€¥]\s*)?\d+(?:\.\d+)?\s*\*(?!\*)\s*(?:[$£€¥]\s*)?\d+(?:\.\d+)?"
)


def english_listening_corridor(paper):
    from core.exam_policy import parameters

    sections = parameters(paper.get("exam_policy"), "listening").get("sections", [])
    all_twice = all(s.get("repeats") == 2 for s in sections) if sections else True
    return (730, 980) if all_twice else (820, 1020)


def english_checks(paper, rows, answers, listening):
    words=listening_words(listening)
    low, high = english_listening_corridor(paper)
    if not low<=words<=high:
        yield 1,"english_listening_length",f"有效朗读{words}词，要求{low}～{high}词"
    if paper.get("release_rules") == VERSION:
        material_first = {}
        for n, q in enumerate(rows[:20], 1):
            if mat := q.get("material"):
                material_first.setdefault(mat, n)
        for mat, script in listening.items():
            if m := _ENGLISH_24H_TIME.search(script):
                yield material_first.get(mat, 1), "english_listening_24h_time", (
                    f"听力朗读稿出现24小时制/前导零钟点 {m[0]}，口语对话应改用12小时制"
                )
        for n, q in enumerate(rows[:20], 1):
            probe = "\n".join((q.get("stem", ""), *(q.get("options") or {}).values()))
            if m := _ENGLISH_24H_TIME.search(probe):
                yield n, "english_listening_24h_time", (
                    f"听力题干或选项出现24小时制/前导零钟点 {m[0]}，应改用12小时制"
                )
    materials=paper["materials"]
    gram=materials[rows[55]["material"]]["text"]
    prompts=re.findall(r"\[(5[6-9]|6[0-5])\]\s*_{2,}\s*\(([A-Za-z][A-Za-z '-]*)\)",gram)
    if len(set(prompts)) not in (6,7) or len({n for n,_ in prompts})!=len(prompts):
        yield 56,"english_grammar_prompts",f"有提示词{len(prompts)}空，无提示词{10-len(prompts)}空，要求6～7与3～4"
    reading={}
    for n,q in enumerate(rows,1):
        if q.get("section","").startswith("reading"):
            key=q.get("material")
            reading[key]=reading.get(key,"")+ " "+materials[key]["text"]+" "+q.get("options",{}).get(answers[n-1],"")
    reading_vocab=set(WORDS.findall(" ".join(reading.values()).casefold()))
    for n in range(41,66):
        q=rows[n-1]
        word=q.get("options",{}).get(answers[n-1],"") if n<56 else answers[n-1]
        if isinstance(word,str) and word.casefold() not in CORE_ENGLISH|{"which","between","therefore","whether",
                "although","unless","against","within","without","throughout","among","whose"} and \
                re.fullmatch("[A-Za-z]{5,}",word) and word.casefold() in reading_vocab:
            yield n,"english_cross_item_leak",f"正确实词 {word} 已出现在本卷阅读材料或正确项"
    for key,data in materials.items():
        if data.get("title") in ("C","D") or key in {rows[n]["material"] for n in (27,31)}:
            fraction, variety = reading_register(data["text"])
            if fraction < .11 or variety < .06:
                yield 28 if key==rows[27]["material"] else 32,"english_reading_register",(
                    f"{key}较长非基础词占比{fraction:.1%}，去重后占比{variety:.1%}，下限分别为11%与6%")
    sections={}
    for n,q in enumerate(rows,1):
        section=q["section"]
        material=q.get("material")
        include=(listening.get(material) or materials.get(material,{}).get("text",""))+" "+q["stem"]
        group="reading" if section.startswith("reading") else section
        sections[group]=sections.get(group,"")+" "+include
    for expression in (r"\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b",
                       r"\b(?:community (?:garden|volunteer\w*)|volunteer(?:s|ing)?)\b"):
        matches={}
        for part,text in sections.items():
            for token in set(re.findall(expression,text,re.I)):
                key="community volunteer" if "volunteer" in token.casefold() else token.casefold()
                matches.setdefault(key,set()).add(part)
        for token,parts in matches.items():
            if len(parts)>=3:
                yield 1,"english_theme_overlap",f"{token}在{len(parts)}个板块出现（{', '.join(sorted(parts))}）"


def english_warnings(rows, artifacts):
    solutions = artifacts.get("solutions", {})
    reviews = artifacts.get("reviews", {})
    for n in range(1, len(rows) + 1):
        text = "\n".join(filter(None, (reviews.get(n, {}).get("reasoning"), solutions.get(n))))
        if text and (m := _ENGLISH_ASTERISK.search(text)):
            yield n, "english_solution_asterisk", f"解析算式“{m[0]}”误用编程星号 *，请改为乘号 ×"


def reading_register(text):
    tokens=WORDS.findall(text.casefold())
    noncore=[t for t in tokens if len(t)>=7 and t not in CORE_ENGLISH]
    size=max(len(tokens),1)
    return len(noncore)/size, len(set(noncore))/size


def math_surface_findings(rows, texts):
    interval = re.compile(r"[\[(]\s*([-−+]?\d+(?:\.\d+)?)\s*[,，]\s*([-−+]?\d+(?:\.\d+)?)\s*[\])]")
    for n,(row,text) in enumerate(zip(rows,texts,strict=True),1):
        plain = re.sub(r"\\(?:left|right)(?![A-Za-z])","",text)
        if re.search(r"\[\s*[a-z]\s*[,，][^\]\n]{1,60}\]",plain) and re.search(r"(?:≠\s*∅|\\ne(?:q)?\s*\\(?:emptyset|varnothing))",plain):
            yield n,"math_parameter_interval","含参端点和非空条件须改写为集合描述法"
        if row.get("kind")=="single_choice":
            endpoints = []
            for option in row.get("options",{}).values():
                option = re.sub(r"\\(?:left|right)(?![A-Za-z])|\\[()]", "", option).strip()
                if match := interval.fullmatch(option):
                    endpoints.append(tuple(float(x.replace("−","-")) for x in match.groups()))
            if any(count>=3 for count in Counter(endpoints).values()):
                yield n,"math_interval_options","至少三个选项使用相同的数值端点，作答范围被选项泄露"


_CONTINGENCY_MENTION = re.compile(
    r"(?:得到|如下|下表|制成|整理|列出|补全|填写|给出|绘制)[^。；\n]{0,24}列联表|列联表(?:如下|所示)"
)
_MATH_AI_OPENER = re.compile(
    r"^\s*本题(?:研究|考察|考查|旨在|探讨|讨论|通过|结合|主要|聚焦|围绕|涉及)"
)
_MATH_INTERVAL_SPOILER = re.compile(
    r"(?:取值范围|范围|解集|区间)\s*(?:为|是)\s*[\[(]\s*"
    r"(?:[-−+]?\\?infty|[-−+]?∞|-?\d+(?:\.\d+)?|[a-zA-Z])\s*[,，]\s*"
    r"(?:[-−+]?\\?infty|[-−+]?∞|-?\d+(?:\.\d+)?|[a-zA-Z])\s*[\])]"
    r"[^。？\n]{0,20}(?:其中|则)\s*[a-zA-Z]\s*(?:等于|的值为|的值是|为|=|是)"
)
_MATH_LINE_CIRCLE = re.compile(
    r"(?<![椭])圆(?![柱锥台弧周])[^。；\n]{0,24}(?:方程|切线|弦长|相切|相交|相离|圆心|半径)"
    r"|直线[^。；\n]{0,20}与(?<![椭])圆(?![柱锥台])"
    r"|圆的方程"
    r"|\(\s*x\s*[+-][^)]+\)\s*\^2\s*\+\s*\(\s*y\s*[+-][^)]+\)\s*\^2"
    r"|x\^2\s*\+\s*y\^2\s*[+-]\s*\d*\s*[xy]"
)
_MATH_REVOLUTION_SOLID = re.compile(
    r"外接球|内切球|球面|球体|半球|球心|球的(?:表面积|体积|半径)|圆柱|圆锥|圆台|旋转体"
)


def covers_triangle_or_identity(text):
    text = re.sub(r"\\[()]|\$", "", text)
    if re.search(r"正弦定理|余弦定理|解三角形|边角关系|三角恒等变换|两角[和差]|二倍角|倍角公式|辅助角", text):
        return True
    triangle = re.search(r"三角形|△|\\triangle\b", text)
    if triangle and re.search(r"对边|所对的角|内角|外接圆半径|\\(?:sin|cos|tan)\s*[ABC]\b|"
                              r"(?:求|已知).{0,16}(?:边长|角\s*[ABC]|\\angle)", text):
        return True
    if triangle and re.search(r"(?<![A-Za-z])(?:[abc]|[ABC]{2})\s*=", text) and re.search(r"\\angle|[ABC]\s*=", text):
        return True
    compact = re.sub(r"\\(?:left|right)\b|\s+", "", text)
    angle = r"(?:\\(?:alpha|beta|theta|varphi|pi)|[αβθφπABCxy])"
    trig = r"\\?(?:sin|cos|tan)"
    coefficient = r"(?:\d+|\\sqrt\{[^}]+\})?"
    if any(re.search(first + "(" + angle + ")[+-]" + coefficient + second + r"\1(?![A-Za-z])", compact)
           for first, second in ((r"\\?sin", r"\\?cos"), (r"\\?cos", r"\\?sin"))):
        return True
    # A given sinusoid's period or phase shift alone needs no identity.
    if re.search(r"图[象像]|平移|最小正周期", text) and not re.search(r"化简|恒等|展开", text):
        return False
    return bool(re.search(trig + r"[({]*(?:2" + angle + "|" + angle + "[+-]" + angle + ")", compact))


def abstract_vector_metric(q, text):
    if q.get("figure") or re.search(
        r"坐标系|坐标平面|坐标原点|横坐标|纵坐标|的坐标|三角形(?!不等式)|△|\\triangle\b|四边形|"
        r"正方形|矩形|菱形|梯形|平行四边形|多边形|棱[柱锥台]|立方体|正方体|长方体|"
        r"空间向量|线段|三点共线|中点|直径|半径|弦长|圆心|圆周|单位圆|[内外]接圆|"
        r"圆(?:上|内|外)|圆\s*(?:\\\(|\$)?[A-Z]|\\odot\b|椭圆|双曲线|抛物线", text
    ):
        return False
    # A given coordinate pair also establishes a coordinate model without a figure.
    if re.search(r"(?:=|(?<![A-Za-z])[A-Z])\s*(?:\\left)?\(\s*[-+]?(?:\d+(?:\.\d+)?|[a-z])\s*[,，]", text):
        return False
    vector = "向量" in (q.get("module") or "") or re.search(r"向量|\\(?:vec|boldsymbol|overrightarrow)\b", text)
    metric = re.search(r"数量积|点积|内积|模长|的模|长度|单位向量|\\(?:cdot|lvert|lVert|Vert)\b|[·⋅|‖]", text)
    return bool(vector and metric)


def math_checks(paper, rows, texts):
    def has_progression(question):
        # Compiled subquestions keep labels and content in separate fields.
        parts=question.get("parts",[])
        return len(parts)>=3 and all(
            re.fullmatch(rf"[(（]\s*{n}\s*[)）]",part.get("label","")) and part.get("text","").strip()
            for n,part in enumerate(parts[:3],1))

    if not any(has_progression(question) for question in rows[17:19]):
        yield 18,"math_progression","第18、19题均无第三问递进"
    conics=[name for name in ("椭圆","双曲线","抛物线") if any(name in t for t in texts)]
    if len(conics)<2:
        yield 18,"math_conic_coverage","全卷圆锥曲线仅覆盖："+("、".join(conics) or "无")
    if not any(re.search(r"正态|回归|独立性检验|百分位数|置信|成对数据",t) for t in texts):
        yield 10,"math_inference_coverage","缺现代统计推断或数据分位分析"
    if sum(bool(re.search(r"数列|递推|等差|等比",t)) for t in texts)==0:
        yield 14,"math_sequence_coverage","缺数列考查"
    yield from math_surface_findings(rows,texts)
    yield from math_overlap_findings(rows,texts)
    if not any(re.search(r"指数函数|对数函数|指数式|对数式|抽象函数|\\ln\b|\\log\b|e\^|\\mathrm\{e\}\^",t)
               or (re.search(r"函数",t) and re.search(r"奇函数|偶函数|周期函数|奇偶性|对称中心",t))
               for t in texts[:14]):
        yield 14,"math_short_function","选填题缺指对数或抽象函数性质"
    if not any(re.search(r"二面角|线面角|异面直线.{0,18}(?:角|夹角)|直线.{0,40}与平面.{0,20}(?:夹角|所成的角)",t)
               for t in texts[14:]):
        yield 16,"math_spatial_angle","解答题未考查空间角"
    if not any(re.search(r"分布列|数学期望|随机变量.{0,45}(?:期望|分布)|\\mathrm\{E\}[ ({]",t) for t in texts):
        yield 17,"math_random_variable","缺随机变量分布列或数学期望"
    for n,(q,t) in enumerate(zip(rows,texts,strict=True),1):
        if marking.DEFENSIVE_VARIANCE.search(t):
            yield n,"math_defensive_variance","普通高中方差无需指定按1/n作为方差"
        if _CONTINGENCY_MENTION.search(t) and not q.get("table"):
            yield n,"math_missing_contingency_table","题干提及列联表但未提供原生 table: {headers, rows}"
        stem = q.get("stem", "")
        if q.get("kind") == "constructed_response" and _MATH_AI_OPENER.search(stem):
            yield n,"math_ai_stem_opener","解答题题干开头禁止使用“本题研究……”等 AI 导语"
        if q.get("kind") == "single_choice":
            plain_stem = re.sub(r"\\(?:left|right)(?![A-Za-z])|\\[()]|\$", "", stem)
            if _MATH_INTERVAL_SPOILER.search(plain_stem):
                yield n,"math_interval_spoiler","单选题禁止将区间设问强改为“取值范围为 (m, +∞)，其中 m 等于”的剧透句式"
    if paper.get("release_rules")==VERSION:
        if not any(covers_triangle_or_identity(t) for t in texts):
            n = next((i for i,t in enumerate(texts,1) if re.search(r"三角函数|\\(?:sin|cos|tan)\b", t)), 1)
            yield n,"math_trig_coverage","全卷缺解三角形或三角恒等变换"
        first_vector = None
        seen={}
        for n,(q,t) in enumerate(zip(rows,texts,strict=True),1):
            if abstract_vector_metric(q,t):
                if first_vector is None:
                    first_vector = n
                else:
                    yield n,"math_abstract_vector_overlap",f"与第{first_vector}题重复考查无几何背景的抽象平面向量数量积或模长"
            key=q.get("math_technique","")
            if not isinstance(key,str) or not MATH_TECHNIQUE.fullmatch(key):
                yield n,"math_technique_missing","缺可比较的核心解题方法代码"
            elif key in seen:
                yield n,"math_technique_overlap",f"核心方法{key}与第{seen[key]}题相同"
            else:
                seen[key]=n


_MATH_ENGLISH_WORDS = frozenset(
    "using basin resin cousin raisin tacos discos cosy cost costs const constant constants "
    "cosine sine since single sing sings assign design sign signs tans tank tanning tangent "
    "sultan titan tartan stand stands standing standard distance distances instance instances "
    "instant understand kiln line lines linear link align along belong prolong long longer longest "
    "logs logic logical dialog analog catalog blog flag flags alg algorithm".split()
)
_MATH_ELEM_FUNC = re.compile(r"(sin|cos|tan|ln|lg|log)")
_MATH_UPPERCASE_AXIS = re.compile(r"(?<![A-Za-z])(?:\\\(\s*|\$\s*)?[XY]\s*(?:\\\)|\$)?\s*轴")
_MATH_DERIVATIVE_CUE = re.compile(r"导数|导函数|极值|零点|单调|f'\(|g'\(|h'\(|\\ln\b|e\^|\\mathrm\{e\}\^")
_MATH_INFORMAL_LIMIT = re.compile(r"趋于.{0,12}(?:∞|\\infty|无穷)|充分大|充分小")
_MATH_EXPLICIT_POINT = re.compile(r"(?:取|令)\s*(?:\\\(\s*|\$\s*)?[xtXT](?:_\{?[0-9]+\}?|[0-9]+)?\s*=")
_MATH_POINT_EQ_COORD = re.compile(
    r"(?<![A-Za-z\\])([A-Z](?:_\{?[0-9]+\}?|[0-9]+|'+)?)\s*=\s*"
    r"(?:\\left\s*)?\(\s*([^(),;\n]+?)\s*,\s*([^(),;\n]+?)(?:\s*,\s*([^(),;\n]+?))?\s*(?:\\right\s*)?\)"
)
_MATH_INTERVAL_CUE = re.compile(r"集合|区间|解集|取值范围|\\cap\b|\\cup\b|\\complement\b|\\infty\b|∞")


def _unescaped_math_function(inner):
    stripped = re.sub(r"\\(?:mathrm|text|operatorname|mbox)\s*\{[^{}]*\}|\\[A-Za-z]+", " ", inner)
    for word_m in re.finditer(r"[A-Za-z]+", stripped):
        word = word_m.group(0)
        if word.lower() in _MATH_ENGLISH_WORDS:
            continue
        for op_m in _MATH_ELEM_FUNC.finditer(word):
            op = op_m.group(1)
            before = word[:op_m.start()]
            after = word[op_m.end():]
            if re.match(r"[a-z]{2,}", after) and not re.match(r"(?:sin|cos|tan|ln|lg|log)", after):
                continue
            if len(before) >= 2 and before.islower() and after and after[0].islower():
                continue
            return op
    return None


def math_notation_findings(number, text, *, strict=True):
    patterns = {
        "math_script_notation": (r"!=|>=|<=|(?<!\.)\.\.(?!\.)", "改用规范的数学关系符或省略号"),
        "math_combination_notation": (r"\\[dt]?binom\b", r"组合数用 \mathrm{C}_n^m"),
        "math_complement_notation": (r"\\mathbb\s*(?:\{\s*C\s*\}|C)\s*_|ℂ", r"补集用 \complement_U"),
        "math_line_typo": (r"直线\s*(?:\\\(\s*|\$)?1\s*(?:\\\)|\$)?\s*(?:恒过|交于|与)", "检查直线编号 1 是否误写了字母 l"),
        "math_dihedral_term": (r"锐\s*二面角", "两平面所成锐角用“两平面夹角”表述"),
        "math_acute_prime": ("\u00b4", "重音符 ´ 不可冒充导数或顶点撇号，请改用 ' 或 ′"),
        "math_set_colon": (
            r"\\?\{\s*(?:[A-Za-z]|\(\s*[A-Za-z]\s*,\s*[A-Za-z]\s*\))\s*(?:(?:\\in|∈)[^}:|\n]{1,40})?\s*:",
            r"集合描述法用 \mid 或 |，不用冒号",
        ),
        "math_period_before_ze": (r"。\s*则", "“则”前误用句号，请改为逗号“，则”"),
        "math_abs_typo": (
            r"(?<!\\)(?<!\|)\|\|\s*[A-Za-z][A-Za-z0-9_{}^\\]*\s*\|(?!\|)"
            r"|(?<!\\)(?<!\|)\|\s*[A-Za-z][A-Za-z0-9_{}^\\]*\s*\|\|(?!\|)",
            "绝对值/模长竖线不配对（疑似笔误如 ||AB|）",
        ),
        "math_mode_hyphen": (
            r"\\\(\s*[A-Za-z0-9]+\s*-\s*\\\)|(?<!\\)\$\s*[A-Za-z0-9]+\s*-\s*\$",
            r"连字符不可置于数学模式内（会印成减号），请改为 \(k\)- 形式",
        ),
        "math_axis_vector": (
            r"\\(?:overrightarrow|vec)\s*\{\s*[A-Z](?:_\{?[0-9]+\}?|[0-9]+)?[xyz]\s*\}",
            "非定点坐标轴字母不可加向量箭头（如 \\overrightarrow{Cz}）",
        ),
    }
    for rule,(pattern,instruction) in patterns.items():
        if match := re.search(pattern,text):
            yield number,rule,f"{match[0]}：{instruction}"
    if strict and (axis_m := _MATH_UPPERCASE_AXIS.search(text)):
        yield number, "math_uppercase_axis", f"{axis_m[0]}：坐标轴字母须用小写（x 轴/y 轴）"
    for m in re.finditer(r"\\\((.*?)\\\)|(?<!\\)\$([^$\n]+)\$", text, re.S):
        inner = m.group(1) if m.group(1) is not None else m.group(2)
        if bad := _unescaped_math_function(inner):
            yield number, "math_italic_function", f"{bad}：公式内函数漏写反斜杠，应写为 \\{bad}"
            break


def math_coverage_warnings(rows):
    texts = [item_text(q, options=True) for q in rows]
    if not any(_MATH_LINE_CIRCLE.search(t) for t in texts):
        yield 0, "math_line_circle_missing", "全卷“直线与圆”为 0 分缺失，建议评估是否补入选填题位"
    if not any(_MATH_REVOLUTION_SOLID.search(t) for t in texts):
        yield 0, "math_revolution_solid_missing", "全卷“旋转体（球/圆柱/圆锥/圆台）”为 0 分缺失，建议评估是否补入立体几何选填"


def math_solution_warnings(rows, artifacts):
    solutions = artifacts.get("solutions", {})
    reviews = artifacts.get("reviews", {})
    has_any_solution = bool(solutions or reviews or artifacts.get("solutions_md"))
    for n, q in enumerate(rows, 1):
        stem = item_text(q)
        review = reviews.get(n, {})
        sol = "\n".join(filter(None, (review.get("reasoning"), solutions.get(n))))
        if not sol and q.get("solution_paragraphs"):
            sol = "\n".join(q["solution_paragraphs"])
        if sol:
            if q.get("kind") == "constructed_response" and _MATH_DERIVATIVE_CUE.search(stem + "\n" + sol):
                if _MATH_INFORMAL_LIMIT.search(sol) and not _MATH_EXPLICIT_POINT.search(sol):
                    yield n, "math_derivative_informal_limit", (
                        "导数解答出现“趋于无穷/充分大/充分小”却未见显式取点构造，建议补齐高中规范取点证明"
                    )
            cleaned_vec = re.sub(
                r"\\(?:overrightarrow|vec|mathbf|boldsymbol)\s*\{[^{}]*\}",
                " VEC ",
                sol,
            )
            for m in _MATH_POINT_EQ_COORD.finditer(cleaned_vec):
                prefix = cleaned_vec[max(0, m.start() - 12):m.start()]
                prefix_plain = re.sub(r"\\[()]|\$|\s+", "", prefix)
                if prefix_plain.endswith("向量"):
                    continue
                if m.group(4) is None:
                    clause_start = max(
                        cleaned_vec.rfind(sep, 0, m.start()) for sep in ("。", "；", "\n")
                    ) + 1
                    clause = cleaned_vec[clause_start:m.end() + 20]
                    if not prefix_plain.endswith("点") and _MATH_INTERVAL_CUE.search(clause):
                        continue
                yield n, "math_point_equals_coord", f"解析出现带等号的点坐标 {m[0]}，建议改为点名紧接坐标（如 P(1,0)）"
                break
        if q.get("kind") == "constructed_response" and "分布列" in stem and (has_any_solution or sol):
            has_table = bool(
                q.get("solution_table")
                or review.get("solution_table")
                or re.search(r"(?m)^\|\s*.*\|\s*\n\|\s*---", sol)
            )
            if not has_table:
                yield n, "math_missing_distribution_table", "题干要求分布列，但答案未附原生分布列表格 solution_table"


def _eval_simple_fraction(raw):
    """Safely evaluate a pure numeric/fraction/power TeX or arithmetic expression to Fraction."""
    import ast

    expr = raw.strip()
    if not expr:
        return None, None
    dp = None
    if m := re.fullmatch(r"[-+]?\d+\.(\d+)", expr):
        dp = len(m.group(1))
    expr = expr.replace("−", "-").replace("×", "*").replace("⋅", "*")
    expr = re.sub(r"\\(?:left|right)\b|\\[,;!]", "", expr)
    expr = re.sub(r"\\(?:times|cdot)\b", "*", expr)
    expr = expr.replace("²", "**2").replace("³", "**3")
    expr = re.sub(r"\^\{([^}]+)\}", r"**(\1)", expr)
    expr = re.sub(r"\^(\d+)", r"**\1", expr)
    for _ in range(4):
        updated = re.sub(r"\\[dt]?frac\s*\{([^{}]+)\}\s*\{([^{}]+)\}", r"((\1)/(\2))", expr)
        if updated == expr:
            break
        expr = updated
    expr = expr.replace("{", "(").replace("}", ")")
    expr = re.sub(r"(\d)\s*\(", r"\1*(", expr)
    expr = re.sub(r"\)\s*(\d|\()", r")*\1", expr)
    if not re.fullmatch(r"[0-9.\s+\-*/()]+", expr):
        return None, None
    try:
        tree = ast.parse(expr, mode="eval").body
    except SyntaxError:
        return None, None

    def _walk(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return Fraction(str(node.value))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            val = _walk(node.operand)
            return -val if isinstance(node.op, ast.USub) else val
        if isinstance(node, ast.BinOp):
            left, right = _walk(node.left), _walk(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                if right == 0:
                    raise ZeroDivisionError
                return left / right
            if isinstance(node.op, ast.Pow):
                if right.denominator != 1 or abs(right.numerator) > 12:
                    raise ValueError
                return left ** right.numerator
        raise ValueError

    try:
        return _walk(tree), dp
    except (ValueError, ZeroDivisionError, OverflowError):
        return None, None


def _extract_2x2_table(table):
    if not isinstance(table, dict):
        return None
    headers = table.get("headers") or []
    rows = table.get("rows") or []
    if len(rows) < 2 or len(headers) < 3:
        return None
    # Drop trailing summary row/column labeled 合计/总计.
    col_indices = [i for i in range(1, len(headers)) if not re.search(r"合计|总计", headers[i])]
    data_rows = [r for r in rows if not re.search(r"合计|总计", r[0])]
    if len(data_rows) != 2 or len(col_indices) != 2:
        return None
    cells = []
    for r in data_rows:
        row_vals = []
        for c in col_indices:
            token = re.sub(r"\\[()]|\$|\s+", "", r[c])
            if not re.fullmatch(r"\d+", token):
                return None
            row_vals.append(int(token))
        cells.append(row_vals)
    a, b = cells[0]
    c, d = cells[1]
    if min(a, b, c, d) < 0 or (a + b) == 0 or (c + d) == 0 or (a + c) == 0 or (b + d) == 0:
        return None
    return a, b, c, d


_CHI2_NUM = r"(\d+)\s*\*?\s*[(|]\s*(\d+)\s*\*\s*(\d+)\s*-\s*(\d+)\s*\*\s*(\d+)\s*[)|]\s*\^\s*\{?2\}?"
_CHI2_DEN = r"(\d+)\s*\*\s*(\d+)\s*\*\s*(\d+)\s*\*\s*(\d+)"
_CHI2_EXPR = re.compile(
    rf"(?:\\frac\s*\{{\s*{_CHI2_NUM}\s*\}}\s*\{{\s*{_CHI2_DEN}\s*\}})"
    rf"|(?:{_CHI2_NUM}\s*/\s*\(\s*{_CHI2_DEN}\s*\))"
)


def math_chi_square_findings(number, question, solution_text):
    """Deterministically recalculate 2x2 chi-square expressions and enforce 0 <= chi2 <= n."""
    if not solution_text:
        return
    norm = solution_text.replace("−", "-").replace("×", "*").replace("⋅", "*").replace("²", "^2")
    norm = re.sub(r"\\(?:left|right)\b|\\[,;!]", "", norm)
    norm = re.sub(r"\\(?:dfrac|tfrac)\b", r"\\frac", norm)
    norm = re.sub(r"\\(?:times|cdot)\b", "*", norm)
    found_formula = False
    for m in _CHI2_EXPR.finditer(norm):
        found_formula = True
        groups = m.groups()[:9] if m.group(1) is not None else m.groups()[9:]
        n_val, a, d, b, c, m1, m2, m3, m4 = map(int, groups)
        if min(m1, m2, m3, m4) <= 0:
            yield number, "math_chi_square_mismatch", "2×2列联表卡方分母含非正数"
            continue
        if a + b + c + d != n_val or sorted([m1, m2, m3, m4]) != sorted([a + b, c + d, a + c, b + d]):
            yield number, "math_chi_square_marginals", (
                f"2×2列联表卡方公式边缘和不一致：n={n_val}，四格=({a},{b},{c},{d})，分母=({m1},{m2},{m3},{m4})"
            )
            continue
        exact = Fraction(n_val * (a * d - b * c) ** 2, m1 * m2 * m3 * m4)
        tail = norm[m.end():]
        # Stop scanning at sentence/formula boundary or inequality comparison.
        stop = re.search(r"\\\)|\$|\n|[，。；]|\\(?:le|ge|lt|gt)\b|[<>]", tail)
        chain = tail[:stop.start()] if stop else tail
        tokens = re.split(r"(=|\\approx|≈)", chain)
        for idx in range(1, len(tokens) - 1, 2):
            op, rhs_raw = tokens[idx], tokens[idx + 1].strip()
            val, dp = _eval_simple_fraction(rhs_raw)
            if val is None:
                continue
            if val < 0 or val > n_val:
                yield number, "math_chi_square_bound", (
                    f"2×2列联表卡方值 {rhs_raw} 超出数学上界 [0, {n_val}]（精确值应为 {exact}≈{float(exact):.4f}）"
                )
            elif op == "=":
                if val != exact:
                    yield number, "math_chi_square_mismatch", (
                        f"2×2列联表卡方精确重算为 {exact}（约 {float(exact):.4f}），解析误算为 {rhs_raw}"
                    )
            else:
                tol = max(0.005, 0.6 * (10 ** (-dp))) if dp is not None else 0.55
                if abs(float(val) - float(exact)) > tol:
                    yield number, "math_chi_square_mismatch", (
                        f"2×2列联表卡方约值应为 {float(exact):.4f}（精确 {exact}），解析误写为 {rhs_raw}"
                    )
    # Cross-check against a native 2x2 table even when the solution omits the expanded fraction.
    if not found_formula and question and question.get("table") and re.search(r"\\chi\^|χ|K\^2|K²|独立性检验", solution_text):
        cells = _extract_2x2_table(question["table"])
        if cells:
            a, b, c, d = cells
            n_val = a + b + c + d
            exact = Fraction(n_val * (a * d - b * c) ** 2, (a + b) * (c + d) * (a + c) * (b + d))
            for m in re.finditer(
                r"(?:\\chi\s*\^\s*\{?2\}?|χ\s*\^2|K\s*\^\s*\{?2\}?)\s*(=|\\approx|≈)\s*"
                r"(\\frac\s*\{\s*\d+\s*\}\s*\{\s*\d+\s*\}|\d+(?:\.\d+)?(?:/\d+)?)",
                norm,
            ):
                op, rhs_raw = m.group(1), m.group(2).strip()
                val, dp = _eval_simple_fraction(rhs_raw)
                if val is None:
                    continue
                if val < 0 or val > n_val:
                    yield number, "math_chi_square_bound", (
                        f"2×2列联表卡方值 {rhs_raw} 超出数学上界 [0, {n_val}]（由题表重算为 {exact}≈{float(exact):.4f}）"
                    )
                elif op == "=" and val != exact:
                    yield number, "math_chi_square_mismatch", (
                        f"由2×2列联表重算卡方为 {exact}（约 {float(exact):.4f}），解析误算为 {rhs_raw}"
                    )
                elif op != "=":
                    tol = max(0.005, 0.6 * (10 ** (-dp))) if dp is not None else 0.55
                    if abs(float(val) - float(exact)) > tol:
                        yield number, "math_chi_square_mismatch", (
                            f"由2×2列联表重算卡方约 {float(exact):.4f}，解析误写为 {rhs_raw}"
                        )


def math_point_warnings(rows, rendered):
    # Only compare points explicitly named by constructions. Given vertices and
    # mere references to a point in a rubric do not count as new constructions.
    name = re.compile(r"(?:交|相交|垂足|取交点)(?:于|为|记作)\s*(?:\\\(\s*|\$)?([A-Z])\b")
    rubric_point = re.compile(r"(?:交点|垂足|辅助点)\s*(?:\\\(\s*|\$)?([A-Z])\b")
    for n,q in enumerate(rows,1):
        if q["kind"]!="constructed_response":
            continue
        solution,_,rubric = rendered.get(n,"").partition("\n评分")
        given = {x for x in name.findall(item_text(q))}
        derived = set(name.findall(solution))-given
        marked = (set(name.findall(rubric))|set(rubric_point.findall(rubric)))-given
        if derived and marked and marked-derived:
            yield n,"math_auxiliary_point",f"解析辅助交点 {sorted(derived)}，评分细则另写 {sorted(marked-derived)}，请核对"


FILL_TOPICS = {
    "计数与组合":r"排列组合|计数原理|二项式|展开式.{0,20}系数|放入.{0,25}方法|排成一列.{0,30}(?:方法|种)",
    "数列求和":r"(?:数列|递推|等差|等比).{0,100}(?:前\s*.{1,12}项和|求和)",
    "向量数量积":r"向量.{0,100}(?:数量积|\\cdot)",
    "导数与切线":r"切线.{0,30}(?:斜率|方程)|(?:斜率|方程).{0,16}切线",
}


def math_overlap_findings(rows,texts):
    templates = {}
    fill_in = {}
    tangents = []
    for n,(q,t) in enumerate(zip(rows,texts,strict=True),1):
        kind = q.get("kind")
        if kind=="fill_in":
            for topic,pattern in FILL_TOPICS.items():
                if re.search(pattern,t):
                    if topic in fill_in:
                        yield n,"math_fill_topic_overlap",f"两道填空均考{topic}（第 {fill_in[topic]}、{n} 题）"
                    else:
                        fill_in[topic]=n
        if re.search(r"切线",t) and re.search(r"导数|导函数|函数|曲线",t) \
                and re.search(r"斜率|方程|求.{0,12}切线|写出.{0,10}切线",t):
            tangents.append(n)
        new = []
        if re.search(r"三角形|\\triangle",t):
            # Match labelled, defining triangle data. ABC alone identifies no model.
            conditions = re.findall(r"(?<![A-Za-z])(?:[abcABC]|[A-C]{2})\s*=\s*(?:-?\d+|\\frac\{[^{}]+\}\{[^{}]+\}|\\sqrt\{[^{}]+\})",t)
            if len(set(conditions))>=2:
                new.append(("三角形",tuple(sorted({re.sub(r"\s+","",c) for c in conditions}))))
        formulae = re.findall(r"\\\((.*?)\\\)|\$([^$\n]+)\$",t)
        for left,right in formulae:
            defined = re.match(r"[a-z]\s*\(\s*[a-z]\s*\)\s*=\s*(.+)",left or right)
            if not defined:
                continue
            # Normalize whitespace, variable names, and numeric coefficients; retain exponents.
            model = re.sub(r"\s+|\\(?:left|right)\b","",defined[1].split(r"\quad")[0])
            if re.search(r"[\u3400-\u9fff]",model):
                continue
            model = re.sub(r"\\[A-Za-z]+|\^\{\d+\}|\^\d+|\d+(?:\.\d+)?|[a-z]",
                lambda m:m[0].replace("{","").replace("}","") if m[0].startswith(("^","\\")) else
                "" if m[0][0].isdigit() and m.end()<len(model) and model[m.end()].isalpha()
                else "#" if m[0][0].isdigit() else "x",model)
            if len(model)>=4:
                new.append(("函数",model))
        for signature in set(new):
            previous = templates.setdefault(signature,{})
            other = previous.get(kind!="constructed_response")
            if other is not None:
                yield n,"math_cross_section_model",f"第 {other}、{n} 题跨题型复用{signature[0]}核心模型"
            previous.setdefault(kind=="constructed_response",n)
        if kind=="single_choice":
            opts = q.get("options",{})
            values = [numeric_option(value) for value in opts.values()]
            if len(values)==4 and all(value is not None for value in values) and \
                    values not in (sorted(values),sorted(values,reverse=True)):
                yield n,"math_numeric_order","四个纯数值选项须按升序或降序排列"
        yield from unused_function_findings(n,q)
    if len(tangents)>1:
        yield tangents[-1],"math_tangent_overlap",f"同卷重复考查由函数求切线（题号 {tangents}）"


def numeric_option(text):
    text = re.sub(r"\\[()]|\$|\s+","",text).replace("−","-")
    fraction = re.fullmatch(r"([+-]?)\\[dt]?frac\{([+-]?\d+)\}\{(\d+)\}",text)
    if fraction and int(fraction[3]):
        return Fraction(int(fraction[2])*(-1 if fraction[1]=="-" else 1),int(fraction[3]))
    if re.fullmatch(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:/[1-9]\d*)?",text):
        try:
            return Fraction(text)
        except ValueError:
            return None
    if radical := re.fullmatch(r"([+-]?\d*)\\sqrt\{(\d{1,12}(?:\.\d{1,8})?)\}",text):
        return int(radical[1]+"1" if radical[1] in ("","-","+") else radical[1])*sqrt(float(radical[2]))
    if circle := re.fullmatch(r"([+-]?\d*)(?:\\pi|π)(?:/([1-9]\d*))?",text):
        return int(circle[1]+"1" if circle[1] in ("","-","+") else circle[1])*pi/int(circle[2] or 1)
    return None


def unused_function_findings(number,q):
    stem = re.sub(r"\\[()]|\$|\s+","",q.get("stem","")).replace("′","'")
    later = re.sub(r"\\[()]|\$|\s+",""," ".join(
        [p["text"] for p in q.get("parts",[])]+list(q.get("options",{}).values()))).replace("′","'")
    declarations = (
        r"([a-z]'?\([a-z]\))(?:为|表示)(?:其|该函数的)?(?:导函数|函数)",
        r"(?:设|记|定义)(?:函数|导函数)([a-z]'?\([a-z]\))=[^，。；;]+",
    )
    for match in (m for pattern in declarations for m in re.finditer(pattern,stem)):
        symbol = match[1].split("(")[0]
        usage = rf"(?<![A-Za-z]){re.escape(symbol)}(?:\(|(?=的|是|为|$))"
        if not re.search(usage,stem[match.end():]+later):
            yield number,"math_unused_function",f"已引入 {match[1]}，后续题面与选项未使用"


def leaked_blanks(q, keys):
    texts=[p["text"] for p in q.get("parts",[])]
    for i,key in enumerate(keys):
        if i>=len(CIRCLE) or not isinstance(key,str):
            continue
        topic=key.removesuffix("反应")
        if not re.fullmatch(r"[\u4e00-\u9fff]{2,8}",topic):
            continue
        for text in texts:
            if m:=re.search(re.escape(CIRCLE[i])+r"_{2,}",text):
                cue=text[:m.start()].rsplit("。",1)[-1]
                if topic in cue:
                    yield CIRCLE[i],key
                step=re.search(r"(?:步骤|反应)\s*[ⅠⅡⅢ\d]+",cue)
                if step:
                    clauses=re.split("[。；，]",q["stem"].split("已知：",1)[0])
                    if any(step[0] in clause and topic in clause for clause in clauses):
                        yield CIRCLE[i],key


_FORMULA_GAP = re.compile(
    r"从[ \t\u3000]{2,}经(?!理|济)|从[ \t\u3000]+经(?:过|绝热|等温|等压|等容)"
    r"|(?:由|代入)[ \t\u3000]+(?:可)?得"
    r"|到[ \t\u3000]{2,}再(?!生)|到[ \t\u3000]+再(?=[，。；]|从|经|代入|得|求|取|进|压|释)"
    r"|(?<!条件)(?<!已)(?<!均)(?<!都)(?<!也)满足[ \t\u3000]+(?=[，。；])"
)


def solution_formula_findings(number, text):
    if gap := _FORMULA_GAP.search(text):
        yield number, "solution_missing_formula", f"解析“{gap[0]}”中疑似漏印公式、初末状态或代入量，请补全再发布"


def physics_rubric_warnings(rows, reviews):
    for n, q in enumerate(rows, 1):
        if not (13 <= n <= 15 and q["kind"] == "constructed_response" and q["points"] >= 10):
            continue
        rubric = reviews.get(n, {}).get("rubric", [])
        for i, step in enumerate(rubric, 1):
            text = step["step"]
            result = re.search(r"解得|代入得|代入后得|求得|算得", text)
            if step["points"] >= 2 and result and re.search(r"[=＝]", text[:result.start()]):
                yield n, "physics_bundled_rubric", (f"第{i}步（{step['points']}分）将规律方程与结果捆绑给分。"
                        "建议分别给方程和计算结果赋分，并注明等价解法给分")


_ALTITUDE_LEVEL = re.compile(r"山麓|山腰|山顶|山脚|亚高山|高海拔|低海拔")
_ALTITUDE_GRADIENT = re.compile(r"(?:不同|各|随|随着)海拔|海拔(?:变化|升高|降低)|垂直地带|海拔梯度")
_ALTITUDE_ZONE = re.compile(r"植被带|群落类型|森林|草甸|灌丛|针叶林|针阔混交林|阔叶林|苔原")
_HORIZONTAL_ASSERTION = re.compile(r"(?<!不)(?<!非)(?:属于|表现为|体现了?|反映了?|具有|呈现|构成|称为|是|为)\s*(?:该|同一)?群落(?:的)?水平结构")
_NOT_HORIZONTAL = re.compile(r"(?:而非|并非|不[是属]|不能|不反映|不体现|不表现为|不宜|有别于|区别于|不同于|误把|误判|误称|误认为|误作|不应把)[^，,。；\n]{0,50}$")
_BIOLOGY_BLANK = re.compile(r"([①-⑳])_{3,}")
_ABBREVIATION = re.compile(r"[（(]\s*填(物质简称|中文简称)\s*[）)]")


def altitude_distribution(text):
    return _ALTITUDE_ZONE.search(text) and (
        _ALTITUDE_GRADIENT.search(text) or len(set(_ALTITUDE_LEVEL.findall(text))) >= 2
        or len(set(re.findall(r"海拔\s*(\d+)", text))) >= 2
    )


def biology_term_findings(number, text, *, stem=""):
    for old, current in (
        ("交叉互换", "互换或染色体互换"),
        ("染色体畸变", "染色体变异"),
        ("发放阈值", "产生动作电位/阈电位/兴奋性"),
    ):
        if old in text:
            yield number, "biology_curriculum_terms", f"“{old}”须改为课标术语“{current}”"
    for bad, repl in (
        ("取样努力", "取样强度或样方数量/样本量"),
        ("调查力度", "调查范围或样方数量"),
        ("条件归一化", "对照校正或相对定量"),
        ("基线加增量式", "基础值加增量或叠加调节"),
    ):
        if bad in text:
            yield number, "biology_translationese", f"“{bad}”属英文直译腔，须改为教材规范表述“{repl}”"
    previous = stem
    for sentence in re.split(r"[。；！？\n]+", text):
        context = altitude_distribution(sentence) or (
            re.search(r"该分布|该现象|这种分布|上述分布|这些植被带", sentence) and altitude_distribution(previous)
        )
        if context and any(not _NOT_HORIZONTAL.search(sentence[:match.start()])
                           for match in _HORIZONTAL_ASSERTION.finditer(sentence)):
            yield number, "biology_altitude_structure", "不同海拔的植被带是群落类型随海拔的分布，不能判作同一群落的水平结构"
            break
        previous = sentence


def biology_blank_findings(number, q, answer, review):
    slots = {}
    for text in (q["stem"], *(part["text"] for part in q.get("parts", []))):
        for match in _BIOLOGY_BLANK.finditer(text):
            after = text[match.end():]
            qualifier = _ABBREVIATION.match(after.lstrip())
            if qualifier is None:
                before = text[:match.start()].rstrip()
                qualifier = next((item for item in _ABBREVIATION.finditer(before) if item.end() == len(before)), None)
            slots[match[1]] = qualifier[1] if qualifier else None
    keys = review.get("blank_answers") or review.get("independent_blank_answers") or answer
    if isinstance(keys, list) and len(keys) == len(slots):
        keys = dict(zip(slots, keys, strict=True))
    if isinstance(keys, str):
        keys = dict.fromkeys(slots if len(slots) == 1 else ("",), keys)
    if not isinstance(keys, dict):
        return
    for slot, key in keys.items():
        if not isinstance(key, str):
            continue
        if re.search(r"前者|后者|後者", key):
            yield number, "biology_ambiguous_pronoun", f"空{slot}的标准答案用“前者/后者”指代，请写出具体生物学对象"
        if not slots.get(slot):
            continue
        for match in re.finditer(r"[（(]([^（）()]*)[）)]|(?:或|也可写作)\s*([^；。/、]+)", key):
            alias = (match[1] or match[2]).strip().removeprefix("或").strip()
            name = re.sub(r"^(?:即|也可写作|也可填|全称[为是]?)\s*", "", alias)
            if (re.search(r"[\u3400-\u9fff]{3,}", name) and
                    (slots[slot] == "物质简称" or alias != name or
                     len(re.findall(r"[\u3400-\u9fff]", name)) > len(re.findall(r"[\u3400-\u9fff]", key[:match.start()])))):
                yield number, "biology_blank_format", f"空{slot}限定填{slots[slot]}，答案夹带全称“{name}”"
                break


def biology_fermentation_warnings(rows):
    texts = [item_text(q, options=True) for q in rows]
    engineering = re.compile(TOPICS["bioengineering"] + r"|植物组织培养|细胞工程|动物细胞融合|单克隆抗体")
    evidence = next((n for n, text in enumerate(texts, 1) if engineering.search(text)), None)
    if evidence and not any(re.search(r"发酵|培养基|无菌|菌落|稀释涂布|平板划线|微生物培养", text) for text in texts):
        yield evidence, "biology_fermentation_coverage", "全卷有基因或细胞工程，未涉及发酵、微生物培养或平板计数"


_MATH_STRIP_ALL = re.compile(r"\\\[.*?\\\]|\$\$.*?\$\$|\\\(.*?\\\)|(?<!\\)\$[^$\n]+\$", re.S)
_BARE_UNICODE_SCIENCE = re.compile(
    r"(?:[A-Za-zμΩ·⋅/%()\[\]]*[₀₁₂₃₄₅₆₇₈₉⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+)+"
)
_PROCESS_REQUEST = re.compile(r"写出(?:计算|推导|推理)过程|列式计算|写出过程")
_OPEN_EXPLAIN_CUE = re.compile(r"原因|理由|解释|说明|机理|思路|步骤|措施|目的|作用|意义|影响|现象|过程")
_UNOBSERVABLE_PROCESS = re.compile(r"列式|代入|公式|计算式|关系式|中间量|中间值|换算|推导")


def science_unicode_script_warnings(rows):
    for n, q in enumerate(rows, 1):
        prose = _MATH_STRIP_ALL.sub(" ", item_text(q, options=True))
        hits = []
        for m in _BARE_UNICODE_SCIENCE.finditer(prose):
            tok = m.group(0).strip("()[]·⋅/%")
            if re.search(r"[A-Za-zμΩ]", tok) and tok not in hits:
                hits.append(tok)
        if hits:
            yield n, "science_bare_unicode_scripts", (
                f"正文含未包裹公式的裸 Unicode 上下标（{'、'.join(hits[:4])}），建议改用 \\(...\\) 公式模式规范排版"
            )


def fillin_unobservable_rubric_warnings(rows, reviews):
    for n, q in enumerate(rows, 1):
        if q.get("kind") != "constructed_response":
            continue
        rubric = reviews.get(n, {}).get("rubric", [])
        if not rubric:
            continue
        segments = [q.get("stem", ""), *(p.get("text", "") for p in q.get("parts", []))]
        blank_contexts = {}
        for seg in segments:
            for m in _BIOLOGY_BLANK.finditer(seg):
                blank_contexts[m.group(1)] = seg
        if not blank_contexts:
            continue
        non_process_slots = {
            slot: ctx for slot, ctx in blank_contexts.items() if not _PROCESS_REQUEST.search(ctx)
        }
        if not non_process_slots:
            continue
        warned = False
        by_slot = {}
        for row in rubric:
            step = str(row.get("step", ""))
            slots_in_step = list(dict.fromkeys(re.findall(r"[①-⑳]", step)))
            if re.search(r"列式正确|列式.{0,4}(?:得|给)\s*\d+\s*分", step):
                if not slots_in_step or any(s in non_process_slots for s in slots_in_step):
                    yield n, "fillin_unobservable_rubric", (
                        "单格纯结果填空在评分细则中出现“列式正确”等不可观测过程分，建议改为“准确数值+等价白名单”一次性给分"
                    )
                    warned = True
                    break
            for s in slots_in_step:
                if s in non_process_slots:
                    by_slot.setdefault(s, []).append(step)
        if warned:
            continue
        for slot, steps in by_slot.items():
            if len(steps) < 2:
                continue
            ctx = non_process_slots[slot]
            if not _OPEN_EXPLAIN_CUE.search(ctx) or any(_UNOBSERVABLE_PROCESS.search(st) for st in steps):
                yield n, "fillin_unobservable_rubric", (
                    f"空{slot}为单格纯结果填空却拆成{len(steps)}条不可观测过程分，建议改为“准确数值+等价白名单”一次性给分"
                )
                break


PHYSICS_PROSE_SYMBOL = re.compile(
    r"(?:周期|板长|磁感应强度|质量|速度|重力加速度|引力常量|电流|电压|电阻|长度|位移|半径|间距)"
    r"(?:分别|大小)?(?:为|是|取|记为|等于)?\s*([a-zA-Z])(?![A-Za-z0-9_])"
)


def physics_notation_findings(number, question, solution):
    fields = [question["stem"], *(p["text"] for p in question.get("parts",[]))]
    prose = [re.sub(r"\\\(.*?\\\)|(?<!\\)\$[^$\n]+\$", " ■ ",text,flags=re.S) for text in fields]
    loose = {m[1] for text in prose for m in PHYSICS_PROSE_SYMBOL.finditer(text)
             if text[m.end():].lstrip()[:1] not in ("点","端","板")}
    if loose:
        yield number,"physics_italic_quantity","正文物理量未用公式斜体："+ "、".join(sorted(loose))
    if question.get("kind")!="constructed_response" or number<13:
        return
    text = " ".join(fields)
    declarations = {"g":r"(?:重力加速度|自由落体加速度)[^，。；]{0,28}(?<![A-Za-z])g(?![A-Za-z])",
                    "G":r"(?:万有引力常[量数]|引力常[量数])[^，。；]{0,28}(?<![A-Za-z])G(?![A-Za-z])"}
    expressions = [
        re.sub(r"\\(?:mathrm|text)\{[^{}]*\}|\\[A-Za-z]+","",match[-1].split("=")[-1])
        for line in re.split(r"[，。；\n]", solution)
        if (match:=re.findall(r"\\\((.*?)\\\)",line))
    ]
    for symbol, declaration in declarations.items():
        if any(symbol in expr for expr in expressions) and not re.search(declaration,text):
            yield number,"physics_undeclared_constant",f"字母结果含 {symbol}，题面未声明对应常量"


_CHEM_ORGANIC_SCAFFOLDS = {
    "呋喃二甲酸": r"呋喃二甲酸|FDCA",
    "羟甲基糠醛": r"羟甲基糠醛|HMF",
    "糠醛": r"(?<!羟甲基)糠醛",
    "香豆素": r"香豆素",
    "水杨酸/阿司匹林": r"阿司匹林|乙酰水杨酸|水杨酸",
    "布洛芬": r"布洛芬",
    "对苯二甲酸": r"对苯二甲酸|\bPTA\b",
    "苯并杂环": r"苯并[噁恶噻咪吡][唑嗪啶]",
    "噁嗪酮": r"[噁恶]嗪酮",
    "吡啶甲酸": r"吡啶[二]?甲酸",
    "噻吩甲酸": r"噻吩[二]?甲酸",
    "喹啉": r"喹啉",
    "吲哚": r"吲哚",
    "咔唑": r"咔唑",
    "吩嗪/吩噻嗪": r"吩[噻噁恶]?嗪",
    "己内酰胺": r"己内酰胺",
    "顺丁烯二酸酐/马来酸酐": r"顺丁烯二酸酐|马来酸酐",
    "肉桂酸/肉桂醛": r"肉桂[酸醛]",
    "扁桃酸": r"扁桃酸",
    "咖啡酸": r"咖啡酸",
    "白藜芦醇": r"白藜芦醇",
    "黄酮": r"黄酮",
    "姜黄素": r"姜黄素",
    "绿原酸": r"绿原酸",
    "青蒿素": r"青蒿素",
    "双酚A": r"双酚\s*A",
    "环戊二烯": r"环戊二烯",
    "降冰片烯": r"降冰片烯",
}
_CHEM_DYNAMIC_SCAFFOLD = re.compile(r"[\u4e00-\u9fff]{2,8}(?:二甲酸|三甲酸|二酸酐|嗪酮)")
_CHEM_ACID_SALT_FAMILIES = {
    "草酸/草酸盐": r"草酸|乙二酸|H_?\{?2\}?C_?\{?2\}?O_?\{?4\}?|H₂C₂O₄|C_?\{?2\}?O_?\{?4\}?\^?\{?2[-−]\}?|C₂O₄",
    "硫代硫酸/硫代硫酸盐": r"硫代硫酸|S_?\{?2\}?O_?\{?3\}?\^?\{?2[-−]\}?|S₂O₃",
    "过二硫酸/过硫酸盐": r"过二硫酸|过硫酸|S_?\{?2\}?O_?\{?8\}?|S₂O₈",
    "重铬酸/重铬酸盐": r"重铬酸|Cr_?\{?2\}?O_?\{?7\}?|Cr₂O₇",
    "磷酸/磷酸盐": r"磷酸(?!铁锂)|H_?\{?3\}?PO_?\{?4\}?|H₃PO₄|PO_?\{?4\}?\^?\{?3[-−]\}?|PO₄",
    "亚硫酸/亚硫酸盐": r"亚硫酸|H_?\{?2\}?SO_?\{?3\}?|H₂SO₃|SO_?\{?3\}?\^?\{?2[-−]\}?|SO₃²⁻",
    "次氯酸/次氯酸盐": r"次氯酸|HClO|ClO\^?\{?[-−]\}?|ClO⁻",
    "硼酸/硼酸盐": r"硼酸|H_?\{?3\}?BO_?\{?3\}?|H₃BO₃|B\(OH\)_?\{?3\}?",
    "柠檬酸/柠檬酸盐": r"柠檬酸",
    "酒石酸/酒石酸盐": r"酒石酸",
    "丙二酸/丙二酸盐": r"丙二酸",
    "乳酸/乳酸盐": r"乳酸",
    "硫氰酸/硫氰酸盐": r"硫氰酸|KSCN|SCN\^?\{?[-−]\}?|SCN⁻",
}
_CHEM_MOLAR_UNIT = r"(?:g\s*/\s*mol|g\s*·\s*mol\s*(?:\^?\s*\{?-1\}?|-1))"
_CHEM_MOLAR_AFTER = re.compile(
    rf"([A-Za-z0-9()\[\]·]+)\s*[（(,，]?\s*(?:M|摩尔质量)\s*(?:=|为)\s*(\d+(?:\.\d+)?)\s*{_CHEM_MOLAR_UNIT}"
)
_CHEM_MOLAR_FUNC = re.compile(
    rf"(?<![A-Za-z])M\s*[（(]\s*([A-Za-z0-9()\[\]·]+)\s*[）)]\s*=\s*(\d+(?:\.\d+)?)\s*{_CHEM_MOLAR_UNIT}"
)


def _norm_chem_text(text):
    value = text.replace(r"\(", " ").replace(r"\)", " ").replace("$", " ")
    value = re.sub(r"\\(?:left|right)\b", "", value)
    value = re.sub(r"\\[,;! ]", " ", value)
    value = re.sub(r"\\(?:cdot|bullet)\b", "·", value)
    for _ in range(4):
        updated = re.sub(r"\\(?:mathrm|text|rm)\s*\{([^{}]*)\}", r"\1", value)
        if updated == value:
            break
        value = updated
    value = value.replace("⋅", "·").replace("•", "·").replace("−", "-")
    value = value.translate(str.maketrans("₀₁₂₃₄₅₆₇₈₉⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "01234567890123456789+-"))
    value = re.sub(r"_\{(\d+)\}", r"\1", value)
    value = re.sub(r"_(\d)", r"\1", value)
    return value


def chemistry_molar_mass_findings(number, text, paper_masses=None):
    """Verify declared chemical formula molar masses (M = ... g/mol) within 1 g/mol tolerance."""
    from core.chemistry_data import formula_molar_mass

    if not text or not re.search(r"g\s*/\s*mol|g\s*(?:\\cdot|[·⋅])\s*mol|mol\^?\{?[-−]1|mol⁻¹", text):
        return
    norm = _norm_chem_text(text)
    seen = set()
    for pattern in (_CHEM_MOLAR_AFTER, _CHEM_MOLAR_FUNC):
        for m in pattern.finditer(norm):
            formula, claimed_str = m.group(1).strip(), m.group(2)
            # Trim unmatched leading parenthesis from prose like "（莫尔盐(NH4)2...（M=...）"
            while formula.startswith("(") and formula.count("(") > formula.count(")"):
                formula = formula[1:]
            while formula.endswith(")") and formula.count(")") > formula.count("("):
                formula = formula[:-1]
            key = (formula, claimed_str)
            if key in seen:
                continue
            std_mass = formula_molar_mass(formula)
            if std_mass is None:
                continue
            seen.add(key)
            claimed = float(claimed_str)
            diff = abs(claimed - std_mass)
            if paper_masses:
                hdr_mass = formula_molar_mass(formula, paper_masses)
                if hdr_mass is not None:
                    diff = min(diff, abs(claimed - hdr_mass))
            if diff > 1.0:
                yield number, "chemistry_molar_mass", (
                    f"{formula} 理论摩尔质量约 {std_mass:.2f} g/mol，题面标称 {claimed:g} g/mol，偏差超 1 g/mol"
                )


def chemistry_convention_findings(number, text):
    """Check 2019 PEP chemistry textbook conventions and bare unrendered N_A."""
    if not text:
        return
    if m := re.search(r"(?<![A-Za-z])(?:AlO(?:_\{?2\}?|2|₂)\s*(?:\^\{?[-−]\}?|[-−⁻])|NaAlO(?:_\{?2\}?|2|₂)(?![0-9]))", text):
        yield number, "chemistry_legacy_aluminate", f"{m[0]}：2019人教版须使用 [Al(OH)4]- / Na[Al(OH)4]"
    if m := re.search(r"分子(?:的)?杂化方式|分子杂化类型", text):
        yield number, "chemistry_molecular_hybridization", f"{m[0]}：应规范表述为“中心原子的杂化方式”"
    if "价层排布式" in text:
        yield number, "chemistry_valence_config_term", "价层排布式：应规范表述为“价层电子排布式”"
    if "恶嗪酮" in text:
        yield number, "chemistry_oxazinone_typo", "恶嗪酮：全国名词委规范用字应为“噁嗪酮”"
    prose = re.sub(r"\\\(.*?\\\)|(?<!\\)\$[^$\n]+\$", " ", text, flags=re.S)
    if re.search(r"(?<![A-Za-z0-9_])N_A(?![A-Za-z0-9_])", prose):
        yield number, "chemistry_bare_na", r"裸露未渲染的 N_A，请包裹为公式 \(N_{\mathrm{A}}\) 或 \(N_A\)"


_RXN_CONNECTOR = re.compile(
    r"=|⇌|→|\\(?:rightleftharpoons|leftrightarrow|to|rightarrow|longrightarrow|xlongequal|xrightarrow|overset)\b"
)
_RXN_CONDITION_WORD = re.compile(r"^(?:Δ|△|高温|加热|通电|电解|点燃|催化剂|光照|浓硫酸|稀硫酸)$")


def _split_species_tokens(clause):
    """Split a reaction-like clause into whitespace/plus-delimited tokens, preserving ion charges."""
    spaced = re.sub(r"([\u3400-\u9fff])([A-Za-z0-9(\[])", r"\1 \2", clause)
    spaced = re.sub(r"([A-Za-z0-9)\]+↑↓])([\u3400-\u9fff])", r"\1 \2", spaced)
    # Separate binary '+' between species without splitting ion charges like Fe2+ or SO4^2-.
    spaced = re.sub(r"\+(?=[A-Za-z0-9(\[])", " + ", spaced)
    spaced = re.sub(r"(?<=[A-Za-z0-9)\]])\+(?=\s)", " + ", spaced)
    return [tok for tok in re.split(r"\s+", spaced.strip()) if tok]


def _missing_symbol_in_clause(clause):
    from core.chemistry_data import is_chemical_species

    if _RXN_CONNECTOR.search(clause):
        return False
    if re.search(r"[<>]|\\(?:le|ge|leq|geq|approx|ne|neq|times|frac)\b", clause):
        return False
    if "+" not in clause:
        return False
    tokens = _split_species_tokens(clause)
    if "+" not in tokens or len(tokens) < 4:
        return False
    # Verify at least one '+' actually joins two valid chemical species.
    has_binary_species_plus = any(
        tokens[i] == "+" and i > 0 and i + 1 < len(tokens)
        and is_chemical_species(tokens[i - 1]) and is_chemical_species(tokens[i + 1])
        for i in range(len(tokens))
    )
    if not has_binary_species_plus:
        return False
    # Look for two chemical species separated only by whitespace (or a bare condition word).
    for i in range(len(tokens) - 1):
        left = tokens[i]
        if left == "+" or not is_chemical_species(left, require_structure=True):
            continue
        nxt = tokens[i + 1]
        if nxt == "+":
            continue
        if is_chemical_species(nxt):
            return True
        if _RXN_CONDITION_WORD.match(nxt) and i + 2 < len(tokens) and tokens[i + 2] != "+" and is_chemical_species(tokens[i + 2]):
            return True
    return False


def chemistry_equation_integrity_findings(number, text):
    """Detect chemical equations missing = / ⇌ / → between reactants and products."""
    if not text:
        return
    # 1. Inspect every math span \(...\) and $...$.
    for m in re.finditer(r"\\\((.*?)\\\)|(?<!\\)\$([^$\n]+)\$", text, re.S):
        inner = m.group(1) if m.group(1) is not None else m.group(2)
        norm = re.sub(r"\\(?:quad|qquad|enspace|hspace\{[^{}]*\})\b", " ", inner)
        norm = _norm_chem_text(norm)
        if _missing_symbol_in_clause(norm):
            yield number, "chemistry_missing_reaction_symbol", f"化学方程式疑似丢失等号/可逆/箭头符号：{inner.strip()}"
            return
    # 2. Inspect plain prose/solution clauses outside math spans.
    prose = re.sub(r"\\\(.*?\\\)|(?<!\\)\$[^$\n]+\$", "\n", text, flags=re.S)
    for clause in re.split(r"[，。；;、\n：:]+", prose):
        norm = _norm_chem_text(clause)
        if _missing_symbol_in_clause(norm):
            yield number, "chemistry_missing_reaction_symbol", f"化学方程式疑似丢失等号/可逆/箭头符号：{clause.strip()}"
            return


def _canonical_reversible_reactions(text):
    from math import gcd
    from core.chemistry_data import parse_formula_counts

    if not text or not re.search(r"⇌|\\(?:rightleftharpoons|leftrightarrow)\b", text):
        return []
    # Extract equation candidates from math spans and reversible-arrow lines.
    candidates = [m.group(1) if m.group(1) is not None else m.group(2)
                  for m in re.finditer(r"\\\((.*?)\\\)|(?<!\\)\$([^$\n]+)\$", text, re.S)]
    prose = re.sub(r"\\\(.*?\\\)|(?<!\\)\$[^$\n]+\$", "\n", text, flags=re.S)
    candidates.extend(re.split(r"[。；;\n，,]+", prose))
    results = []
    for raw in candidates:
        if not re.search(r"⇌|\\(?:rightleftharpoons|leftrightarrow)\b", raw):
            continue
        cleaned = re.split(r"\\quad|\\Delta\s*H|ΔH|[;；,，。]", raw, maxsplit=1)[0]
        cleaned = re.sub(r"\\(?:rightleftharpoons|leftrightarrow)\b", " ⇌ ", cleaned)
        cleaned = _norm_chem_text(cleaned)
        parts = cleaned.split("⇌")
        if len(parts) != 2:
            continue
        lhs_raw = re.sub(r"^.*[\u3400-\u9fff：:]", "", parts[0])
        rhs_raw = re.sub(r"[\u3400-\u9fff：:].*$", "", parts[1])
        sides = []
        all_coeffs = []
        valid = True
        for side in (lhs_raw, rhs_raw):
            norm_side = side
            # Remove phase markers (g)/(l)/(s)/(aq) and arrows ↑↓.
            norm_side = re.sub(r"\((?:g|l|s|aq)\)|[↑↓]", "", norm_side)
            # Split on binary '+' (not charge trailing '+' before end/space).
            tokens = [t.strip() for t in re.split(r"\s*\+(?=\s*[A-Za-z0-9(\[])\s*", norm_side.strip()) if t.strip()]
            parsed_side = []
            for tok in tokens:
                tok = re.sub(r"\s+", "", tok)
                m = re.match(r"^(\d+)?(.*)$", tok)
                coeff = int(m.group(1)) if m and m.group(1) else 1
                species = m.group(2) if m else tok
                core = re.sub(r"\^?\{?\d*[+-]\}?$", "", species)
                if not species or not parse_formula_counts(core):
                    valid = False
                    break
                parsed_side.append((coeff, species))
                all_coeffs.append(coeff)
            if not valid or not parsed_side:
                valid = False
                break
            sides.append(parsed_side)
        if not valid or not all_coeffs:
            continue
        g = 0
        for c in all_coeffs:
            g = gcd(g, c)
        g = g or 1
        norm_sides = [tuple(sorted((c // g, sp) for c, sp in side)) for side in sides]
        sig = frozenset(norm_sides)
        # Ignore trivial pure water autoionization.
        if sig == frozenset({((1, "H2O"),), ((1, "H+"), (1, "OH-"))}):
            continue
        total_species = sum(len(s) for s in norm_sides)
        if total_species < 2:
            continue
        display = " + ".join(f"{'' if c == 1 else c}{sp}" for c, sp in norm_sides[0]) + " ⇌ " + \
                  " + ".join(f"{'' if c == 1 else c}{sp}" for c, sp in norm_sides[1])
        results.append((sig, display))
    return results


def chemistry_overlap_findings(rows, texts, rendered=None):
    """Detect choice/nonchoice duplicate reversible reactions, repeated organic scaffolds, and acid/salt clusters."""
    rendered = rendered or {}
    full_texts = [
        "\n".join((t, *(q.get("options") or {}).values()))
        for q, t in zip(rows, texts, strict=True)
    ]
    # 1. Duplicate core reversible reaction between choice and non-choice questions.
    choice_rxns = {}
    nonchoice_rxns = {}
    for n, (q, full) in enumerate(zip(rows, full_texts, strict=True), 1):
        is_choice = q.get("kind") in ("single_choice", "multiple_choice")
        target = choice_rxns if is_choice else nonchoice_rxns
        for sig, display in _canonical_reversible_reactions(full + "\n" + rendered.get(n, "")):
            target.setdefault(sig, (n, display))
    for sig, (nc_n, display) in nonchoice_rxns.items():
        if sig in choice_rxns:
            c_n, _ = choice_rxns[sig]
            yield nc_n, "chemistry_duplicate_reversible_reaction", (
                f"第{c_n}题（选择）与第{nc_n}题（非选择）复用同一核心可逆反应：{display}"
            )
    # 2. Same-paper >=2 questions reusing the same characteristic organic scaffold.
    scaffold_hits = {}
    for name, pat in _CHEM_ORGANIC_SCAFFOLDS.items():
        found = [n for n, full in enumerate(full_texts, 1) if re.search(pat, full)]
        if len(found) >= 2:
            scaffold_hits[name] = found
    dynamic_hits = {}
    for n, full in enumerate(full_texts, 1):
        for tok in set(_CHEM_DYNAMIC_SCAFFOLD.findall(full)):
            canon = tok.replace("恶嗪酮", "噁嗪酮")
            dynamic_hits.setdefault(canon, []).append(n)
    for name, found in dynamic_hits.items():
        if len(found) >= 2 and not any(set(found) == set(existing) for existing in scaffold_hits.values()):
            scaffold_hits[name] = found
    for name, found in scaffold_hits.items():
        yield found[-1], "chemistry_organic_scaffold_overlap", f"同卷第{found}题复用同一特征有机母体：{name}"
    # 3. Same-paper >=3 questions clustering on the same characteristic acid/salt family.
    for family, pat in _CHEM_ACID_SALT_FAMILIES.items():
        found = [n for n, full in enumerate(full_texts, 1) if re.search(pat, full)]
        if len(found) >= 3:
            yield found[-1], "chemistry_acid_salt_cluster", f"同卷第{found}题扎堆同一特征酸/盐系：{family}"


_COMMON_MASS_ELEMENTS = frozenset({"H", "C", "N", "O", "Na", "S", "Cl", "K", "Ca", "Fe", "Cu", "Li", "Ag"})
_MASS_CALC_CUE = re.compile(
    r"相对分子质量|相对质量|式量|摩尔质量|g\s*/\s*mol|g\s*(?:\\cdot|[·⋅])\s*mol|mol\^?\{?[-−]1\}?|mol⁻¹"
)
_FORMULA_TOKEN = re.compile(r"(?<![A-Za-z0-9.])([A-Z][A-Za-z0-9()\[\]·]*)(?![A-Za-z0-9])")
_HEADER_MASS_ENTRY = re.compile(r"(?<![A-Za-z])([A-Z][a-z]?)\s*[—–\-:=]\s*\d+(?:\.\d+)?")
_CHEM_TRAILING_COND = re.compile(
    r"(?:[A-Za-z0-9₀-₉↑↓)\]}]|\\\)|\$)\s*[（(]\s*"
    r"([^（）()]{0,36}(?:浓硫酸|稀硫酸|催化剂|加热|高温|光照|通电|电解|点燃|醇溶液|水溶液|水浴|一定条件|Δ|△)[^（）()]{0,20})"
    r"\s*[）)]"
)
_MONATOMIC_ION = re.compile(
    r"(?<![A-Za-z0-9])(?:Li|Be|N|O|F|Na|Mg|Al|P|S|Cl|K|Ca|Fe|Cu|Zn|Br|Ag|I)"
    r"(?:\s*\^\{?[1-4]?[+-]\}?|[1-4]?[+-](?![A-Za-z0-9(\[]))"
)
_TABLE_LABEL_CUES = re.compile(
    r"表现型|网袋|浓度|指标|处理组|浸泡|相对量|标记碳|实验|元素|第一层|转化率|初读数|终读数|保留率"
)
_FIGURE_REF_CUE = re.compile(r"如图|图示|图中|下图|见图|由图")


def _declared_mass_elements(paper, printed):
    from core.chemistry_data import ELEMENT_SYMBOLS

    declared = {el for el in (paper.get("relative_atomic_masses") or {}) if el in ELEMENT_SYMBOLS}
    if printed and (hdr := re.search(r"可能用到的相对原子质量[：:]([^\n]+)", printed)):
        for m in _HEADER_MASS_ENTRY.finditer(hdr.group(1)):
            if m.group(1) in ELEMENT_SYMBOLS:
                declared.add(m.group(1))
    return declared


def _formula_elements_in_text(text):
    from core.chemistry_data import is_chemical_species, parse_formula_counts

    norm = re.sub(r"\s*·\s*", "·", _norm_chem_text(text))
    elements = set()
    for m in _FORMULA_TOKEN.finditer(norm):
        tok = m.group(1).strip("()[]·")
        if not tok:
            continue
        if not (len(tok) >= 3 or re.search(r"[\d+-]", tok) or tok in {"CO", "NO", "HF", "HI"}):
            continue
        if not is_chemical_species(tok, require_structure=True):
            continue
        core = re.sub(r"\^?\{?\d*[+-]\}?$", "", tok)
        if counts := parse_formula_counts(core):
            elements.update(counts)
    return elements


def chemistry_atomic_mass_coverage_findings(paper, rows, texts, rendered, reviews, printed):
    from core.chemistry_data import ATOMIC_NUMBERS

    declared = _declared_mass_elements(paper, printed)
    if not declared:
        return
    for n, t in enumerate(texts, 1):
        q = rows[n - 1]
        combined = "\n".join(filter(None, (
            t,
            *(q.get("options") or {}).values(),
            reviews.get(n, {}).get("reasoning", ""),
            rendered.get(n, ""),
        )))
        if not _MASS_CALC_CUE.search(combined):
            continue
        cue_clauses = [c for c in re.split(r"[。；;\n]+", combined) if _MASS_CALC_CUE.search(c)]
        needed = set()
        for clause in cue_clauses:
            needed.update(_formula_elements_in_text(clause))
        if not needed:
            needed.update(_formula_elements_in_text(combined))
        missing = sorted(
            (needed & _COMMON_MASS_ELEMENTS) - declared,
            key=lambda el: ATOMIC_NUMBERS.get(el, 999),
        )
        if missing:
            yield n, "chemistry_atomic_masses_missing_element", (
                f"第{n}题涉及相对质量或摩尔质量计算，但卷头相对原子质量缺少：{'、'.join(missing)}"
            )


def chemistry_strict_term_findings(number, text):
    if not text:
        return
    if "旁观离子" in text:
        yield number, "chemistry_legacy_terms", "旁观离子：非课标规范用语，应写为“未参与反应”"
    if m := re.search(r"分子形状|分子构型", text):
        yield number, "chemistry_legacy_terms", f"{m[0]}：2019人教版统一规范为“空间结构”"
    if "酸当量" in text:
        yield number, "chemistry_legacy_terms", "酸当量：已淘汰概念，高中化学试卷禁止使用"
    if "等电子" in text:
        for sentence in re.split(r"[。；！？\n]+", text):
            if "等电子" not in sentence:
                continue
            if re.search(r"不[是属]等电子|并非等电子|误称等电子|不能称作?等电子", sentence):
                continue
            norm = _norm_chem_text(sentence)
            if _MONATOMIC_ION.search(norm) or re.search(r"单核离子|简单离子|(?:钠|镁|铝|氧|氟|氯|硫|钾|钙)离子", sentence):
                yield number, "chemistry_monatomic_isoelectronic", "单核离子不可误称“等电子/等电子体”，应写为“核外电子排布相同”"
                break
    if ("皂化" in text
            and re.search(r"甲酯|乙酯|丙酯|丁酯|肉桂酸|水杨酸", text)
            and not re.search(r"油脂|甘油三酯|高级脂肪酸甘油酯|三酰甘油", text)
            and not re.search(r"不属于皂化|不是皂化|并非皂化|不能称作?皂化", text)):
        yield number, "chemistry_saponification_misuse", "非油脂简单酯不可滥用“皂化”，应写为“碱性水解”"


def chemistry_synthesis_and_condition_findings(number, stem_text, q, review, rendered_text):
    sol = "\n".join(filter(None, (review.get("reasoning"), rendered_text)))
    if "合成路线" in stem_text and sol.strip():
        ans_blob = "\n".join(filter(None, (
            str(review.get("answer", "")) if review.get("answer") is not None else "",
            str(review.get("blank_answers", "")) if review.get("blank_answers") else "",
            sol,
        )))
        has_fig = bool(review.get("solution_figures") or q.get("solution_figures") or "![答案图](" in rendered_text)
        has_arrow = bool(re.search(r"→|⟶|\\(?:xrightarrow|longrightarrow|rightarrow|to)\b", sol))
        if not has_fig and not has_arrow and (
            re.search(r"见下文路线|见下[方文]?(?:合成)?路线|见(?:参考)?路线", ans_blob)
            or re.search(r"合成路线|路线|先.{1,15}再", sol)
        ):
            yield number, "chemistry_synthesis_route_prose", (
                "题干要求写出有机合成路线，但答解既未绑定路线图（solution_figures）又无反应箭头链"
            )
    combined = "\n".join(filter(None, (stem_text, *(q.get("options") or {}).values(), sol)))
    for clause in re.split(r"[\n。；;]+", combined):
        if not re.search(r"[+=⇌→]|\\(?:rightleftharpoons|rightarrow|longrightarrow|xrightarrow|to)\b", clause):
            continue
        if m := _CHEM_TRAILING_COND.search(clause):
            yield number, "chemistry_trailing_condition", (
                f"化学方程式末尾禁止用括号尾注反应条件：{m[0].strip()}"
            )
            break


def science_table_reference_findings(subject, rows, texts, rendered, artifacts, strict):
    base = artifacts.get("figure_folder")
    studio = base / "figure-checks.json" if base else None
    labels_map = read_json(studio) if studio and studio.is_file() else {}
    reviews = artifacts.get("reviews", {})
    for n, q in enumerate(rows, 1):
        tags = labels_map.get(str(n), {}).get("figure_labels", [])
        if not tags and base and isinstance(q.get("figure"), dict) and q["figure"].get("path") and q["figure"].get("sha256"):
            from core.exam_qa import printed_figure_labels
            from gaokao import relative_path

            try:
                fig_file = relative_path(base, q["figure"]["path"])
                if fig_file.is_file():
                    tags = printed_figure_labels(q["figure"], base) or []
            except Exception:
                tags = []
        is_table_png = (
            sum(bool(re.fullmatch(r"\d+(?:\.\d+)?", s.strip())) for s in tags) >= 6
            and any(_TABLE_LABEL_CUES.search(s) for s in tags)
        )
        is_table = (bool(q.get("table")) and not q.get("figure")) or is_table_png
        if not is_table:
            continue
        probe = texts[n - 1]
        if strict:
            probe = "\n".join(filter(None, (probe, reviews.get(n, {}).get("reasoning"), rendered.get(n))))
        if _FIGURE_REF_CUE.search(probe):
            yield n, f"{subject}_table_reference", "该数据为表格，题干或解析仍指称“图”"


def science_checks(subject, paper, rows, texts, answers, rendered, artifacts, *, printed=""):
    def hits(pattern):
        return [n for n,t in enumerate(texts,1) if re.search(pattern,t)]
    strict = paper.get("release_rules") == VERSION
    reviews = artifacts.get("reviews", {})
    for n,q in enumerate(rows,1):
        review = reviews.get(n, {})
        if q["kind"] not in ("single_choice","multiple_choice"):
            keys=review.get("independent_blank_answers") or list(review.get("blank_answers",{}).values())
            for symbol,answer in sorted(set(leaked_blanks(q,keys))):
                yield n,"answer_leak",f"题干已给出空{symbol}的答案线索“{answer}”"
            if strict and subject == "biology":
                yield from biology_blank_findings(n, q, answers[n-1], review)
        if strict and subject == "biology":
            options = "\n".join(q.get("options", {}).values())
            yield from biology_term_findings(n, "\n".join((texts[n-1], options)))
            explanation = "\n".join(filter(None, (review.get("reasoning"), rendered.get(n))))
            yield from biology_term_findings(n, explanation, stem=texts[n-1])
    if subject == "biology" or strict:
        yield from science_table_reference_findings(subject, rows, texts, rendered, artifacts, strict)
    if subject=="physics":
        dc=[n for n in hits(r"光伏|欧姆定律|伏安法|内阻|直流|电压表.{0,60}电流表|供电导线.{0,45}电阻")
            if rows[n-1].get("physics_module","electrostatics_circuits")=="electrostatics_circuits"]
        points=sum(rows[n-1]["points"] for n in dc
                   if not any(re.search(TOPICS[k],texts[n-1]) for k in ("ac","induction_rod")))
        if points>14:
            yield dc[-1],"physics_dc_share",f"纯直流电路{points}分（相关题号{dc}），上限14分"
        missing=[topic for topic in ("ac","oscillation","induction_rod","projectile_or_circle")
                 if not hits(TOPICS[topic])]
        if len(missing)>1:
            yield 13,"physics_core_topics","高频核心缺："+ "、".join(missing)
        for n in range(13,16):
            if n in dc and not re.search(TOPICS["induction_rod"],texts[n-1]):
                yield n,"physics_dc_calculation","计算题使用纯直流模型"
        archetypes = [q.get("experiment_archetype") for q in rows[10:12]]
        reverse = [bool(re.search(r"零偏|偏置|零点|零误差|零位偏差|常量偏差",t) and
                        re.search(r"换向|反向|两方向|方向相反|正向|两个方向|分别向右、向左",t)) for t in texts[10:12]]
        if all(reverse) or (all(archetypes) and len(set(archetypes))==1):
            yield 12,"physics_experiment_overlap","第11、12题共用实验范式（零偏与换向抵消或相同范式代码）"
        if paper.get("release_rules")==VERSION:
            if not all(archetypes):
                yield 11,"physics_experiment_archetype","两道实验题须分别登记实验范式"
            if not any(re.search(r"纸带|刻度尺|读数|电表|电流表|刻度|接线",t) for t in texts[10:12]):
                yield 11,"physics_experiment_instrument","实验缺实物读数或实操"
        for n,q in enumerate(rows,1):
            if any(re.search(r"\\sqrt\s*\{\s*\d+\.\d+\s*\}",s) for s in q.get("options",{}).values()):
                yield n,"physics_radical_decimal","选择题速率等结果根号内直接保留小数"
            solution=rendered.get(n,"")
            yield from physics_notation_findings(n,q,solution)
            energies=[float(e) for group in re.findall(
                r"((?:\d+(?:\.\d+)?,\s*)*\d+(?:\.\d+)?)\s*(?:\\,)?(?:\\mathrm\{)?eV",solution)
                      for e in group.split(",")]
            # Violet extends below 400 nm, so an absolute 3.1 eV cutoff would reject visible violet.
            if energies and max(energies)>1239.842/380 and "可见" in solution and "探测" in q["stem"] and \
               not re.search(r"紫外|不可见|可见光.{0,15}范围|不等于.{0,10}可见",solution):
                yield n,"physics_visible_uv",f"把仪器可检出的最高{max(energies):g} eV谱线归入可见谱线"
    elif subject=="chemistry":
        if not hits(TOPICS["periodic"]):
            yield 1,"chemistry_periodic","缺原子结构与元素周期律推断"
        if not hits(r"离子方程式.{0,18}(?:正确|错误|不正确)|能用.{0,16}离子方程式.{0,16}(?:表示|解释)"):
            yield 5,"chemistry_ionic_judgment","缺离子方程式正误判断题"
        if strict:
            yield from chemistry_atomic_mass_coverage_findings(paper, rows, texts, rendered, reviews, printed)
        paper_masses = paper.get("relative_atomic_masses")
        for n,t in enumerate(texts,1):
            q=rows[n-1]
            review = reviews.get(n, {})
            solution=rendered.get(n,"")
            combined="\n".join(filter(None, (t, *(q.get("options") or {}).values(), review.get("reasoning", ""), solution)))
            yield from chemistry_molar_mass_findings(n, combined, paper_masses=paper_masses)
            yield from chemistry_convention_findings(n, combined)
            yield from chemistry_equation_integrity_findings(n, combined)
            if strict:
                yield from chemistry_strict_term_findings(n, combined)
                yield from chemistry_synthesis_and_condition_findings(n, t, q, review, solution)
                if m := re.search(r"(?<![A-Za-z])[pP]\s*°", combined):
                    yield n, "chemistry_equilibrium_notation", rf"标准压强符号“{m[0]}”误用角度符°，请改用 p^{{\ominus}} 或 p⊖"
            if re.search(r"有机|合成路线|苯乙酮",t):
                continue
            for eq in re.findall(r"\\\((.*?)\\\)",t+" "+solution):
                if re.search(r"\\(?:to|longrightarrow|rightarrow)\b|→",eq) and "+" in eq and r"\mathrm" in eq:
                    yield n,"chemistry_inorganic_arrow","无机方程式使用箭头："+eq
                    break
            if re.search(r"离子方程式|滴定",t) and re.search(
                r"\\(?:to|longrightarrow|rightarrow)\s*\\mathrm\{(?:CO_2|H_2)\}\+",solution):
                yield n,"chemistry_gas_marker","生成气体的方程式缺↑"
            if re.search(r"K_\{?p",t+solution) and re.search(r"p_i/p\^|K\^\\ominus",t+solution):
                yield n,"chemistry_equilibrium_notation","标准分压比的无量纲常数与Kp记号混用"
            if re.search(r"醋酸|乙酸",t) and "电离焓" in t and re.search(r"\b6\.7\b",t):
                yield n,"chemistry_acetic_enthalpy","乙酸电离焓与常用教学条件不符，需核查条件与来源"
        yield from chemistry_overlap_findings(rows, texts, rendered)
    else:
        for name in ("molecular_genetics","bioengineering"):
            if not hits(TOPICS[name]):
                yield 15 if name=="molecular_genetics" else 21,"biology_"+name,"缺相应主干考查"
        selected=[(n,q.get("options",{}).get(key,"")) for n,(q,key) in
                  enumerate(zip(rows,answers,strict=True),1)
                  if q["kind"]=="single_choice" and isinstance(key,str)]
        hedge=[n for n,line in selected if HEDGE.search(line)]
        if len(hedge)>.35*len(selected):
            yield hedge[0],"biology_hedged_keys",f"{len(hedge)}/{len(selected)}道单选正解使用对冲句式，题号{hedge}"


_HUMANITIES_AI_SLOP = re.compile(
    r"作为(?:一[个名])?(?:AI|人工智能)|让我们一起来(?:探讨|思考)|作为语言模型|AI生成|此处省略正文",
    re.I,
)
_HUMANITIES_AI_OPENER = re.compile(
    r"^\s*本题(?:研究|考察|考查|旨在|探讨|讨论|通过|结合|主要|聚焦|围绕|涉及)"
)
_HUMANITIES_NEG_PROMPT = re.compile(
    r"错误的|不正确的|不合理的|不符合|不恰当的|有误的|不能(?:达到|实现|用|共存)|不包括|不属于|不成立"
)
_COMBO_CIRCLE_ORDER = {ch: idx for idx, ch in enumerate("①②③④⑤⑥", 1)}


def _closure_checks(paper, rows):
    expected_total = paper.get("total_points", paper.get("points"))
    actual_total = sum(q["points"] for q in rows)
    if expected_total is not None and actual_total != expected_total:
        yield 1, "paper_total_points", f"逐题分值之和为 {actual_total}，与卷面总分 {expected_total} 不符"
    orders = [q.get("order", q.get("number", i)) for i, q in enumerate(rows, 1)]
    if orders != list(range(1, len(rows) + 1)):
        yield 1, "paper_numbering", f"题号不连续：{orders}"


def humanities_checks(subject, paper, rows, texts, answers, rendered, artifacts, *, printed=""):
    yield from _closure_checks(paper, rows)
    sc_with_stem = [(n, q) for n, q in enumerate(rows, 1) if q.get("kind") == "single_choice" and q.get("stem")]
    if len(sc_with_stem) >= 4:
        neg = [n for n, q in sc_with_stem if _HUMANITIES_NEG_PROMPT.search(q["stem"])]
        if len(neg) > len(sc_with_stem) / 2:
            yield neg[0], "humanities_negative_ratio", f"{len(sc_with_stem)}道单选有{len(neg)}道逆向设问，超过50%上限"
    materials = paper.get("materials") or {}
    used_mats = set()
    reviews = artifacts.get("reviews", {})
    for n, q in enumerate(rows, 1):
        stem = q.get("stem", "")
        full_q_text = texts[n - 1]
        if q.get("kind") in ("single_choice", "multiple_choice"):
            options = q.get("options") or {}
            circled = [re.findall(r"[①②③④⑤⑥]", str(v)) for v in options.values()]
            if any(circled):
                stem_circles = set(re.findall(r"[①②③④⑤⑥]", stem))
                if not all(
                    c and re.fullmatch(r"\s*[①②③④⑤⑥](?:[、,，\s]*[①②③④⑤⑥])+\s*", str(v))
                    for c, v in zip(circled, options.values())
                ):
                    yield n, "humanities_combo_format", "组合型选择题四个选项格式须统一为规范圈号组合（如 ①②）"
                else:
                    for key, nums in zip(options.keys(), circled):
                        idx_list = [_COMBO_CIRCLE_ORDER[c] for c in nums]
                        if idx_list != sorted(set(idx_list)):
                            yield n, "humanities_combo_order", f"组合型选项 {key} 圈号须严格升序且无重复"
                        missing_in_stem = sorted(set(nums) - stem_circles, key=_COMBO_CIRCLE_ORDER.__getitem__)
                        if missing_in_stem:
                            yield n, "humanities_combo_missing_stem", (
                                f"组合型选项 {key} 引用了题干未出现的圈号：{'、'.join(missing_in_stem)}"
                            )
        mkey = q.get("material")
        mat = None
        if mkey:
            if mkey not in materials:
                yield n, "humanities_missing_material", f"引用了未登记的共享材料：{mkey}"
            else:
                used_mats.add(mkey)
                mat = materials[mkey]
        has_fig = bool(
            q.get("figure") or q.get("archive_figures") or q.get("figures")
            or (isinstance(mat, dict) and mat.get("figure"))
        )
        has_table = bool(q.get("table") or (isinstance(mat, dict) and mat.get("table")))
        if _FIGURE_REF_CUE.search(full_q_text) and not has_fig:
            if has_table:
                yield n, f"{subject}_table_reference", "该数据为表格，题干仍指称“图”"
            else:
                yield n, "humanities_missing_figure", "题干引用图示但题面与共享材料均无图件"
        if q.get("kind") in ("single_choice", "multiple_choice") and q.get("figure") and "图" not in stem:
            yield n, "humanities_figure_unreferenced", "选择题配图但题干未指向图示条件"
        sol_text = "\n".join(filter(None, (reviews.get(n, {}).get("reasoning"), rendered.get(n))))
        if _HUMANITIES_AI_SLOP.search(full_q_text) or _HUMANITIES_AI_SLOP.search(sol_text):
            yield n, "humanities_ai_template", "题面或解析含 AI 生成模板腔"
        if _HUMANITIES_AI_OPENER.search(stem):
            yield n, "humanities_ai_template", "题干开头禁止使用“本题旨在/聚焦……”等 AI 模板导语"
    for mkey, mval in materials.items():
        mtext = mval if isinstance(mval, str) else (mval.get("text") or "")
        if _HUMANITIES_AI_SLOP.search(mtext):
            yield 1, "humanities_ai_template", f"共享材料 {mkey} 含 AI 生成模板腔"
    unused = sorted(set(materials) - used_mats)
    if unused:
        yield 1, "humanities_unused_material", "存在未被任何题目引用的共享材料：" + "、".join(unused)


def findings(subject,paper,answers,*,header="",listening=None,artifacts=None):
    rows=paper["questions"]
    henan_std = is_henan_standard(subject, paper)
    if henan_std:
        if len(rows)!=SUBJECT_COUNTS[subject]:
            return
    else:
        if not rows:
            return
        if not (paper.get("standard") or paper.get("layout_rules") is not None or paper.get("release_rules") == VERSION):
            return
    artifacts=artifacts or {}
    rendered=artifacts.get("solutions",{})
    texts=[item_text(q) for q in rows]
    yield from choice_findings(rows,answers,subject)
    review_map=artifacts.get("reviews",{})
    strict = paper.get("release_rules") == VERSION
    yield from marking.grading_findings(subject,rows,review_map,rendered,strict=strict)
    for n,t in enumerate(texts,1):
        q=rows[n-1]
        combined="\n".join(filter(None, (t, *q.get("options",{}).values(), review_map.get(n, {}).get("reasoning", ""), rendered.get(n,""))))
        terms=[word for word in TERMS if word in combined]
        if terms:
            yield n,"terminology","不规范用语："+ "、".join(terms)
        if subject=="math":
            yield from math_notation_findings(n,combined,strict=strict)
            if q.get("kind")=="constructed_response":
                yield from math_chi_square_findings(n,q,rendered.get(n,""))
        if strict and subject in SCIENCE | {"math"} and q.get("kind") == "constructed_response":
            explanation = "\n".join(filter(None, (review_map.get(n, {}).get("reasoning"), rendered.get(n))))
            yield from solution_formula_findings(n, explanation)
    answer_titles = [line for line in artifacts.get("solutions_md","").splitlines() if line.startswith("# ")]
    if any("项目自拟评分" in title for title in answer_titles):
        yield 1,"terminology","答案标题含内部模板用语：项目自拟评分"
    printed=header+"\n"+artifacts.get("student_md","")
    if subject in {"chemistry","biology"} and re.search(r"计算题须写出",printed):
        yield 1,"science_wrong_instructions","化学生物卷误印物理计算题导语"
    if paper.get("layout_mode")=="practice" and CARD.search("".join(printed.split())):
        yield 1,"practice_answer_card","自印练习版含答题卡作答指令"
    if paper.get("release_rules")==VERSION:
        if paper.get("layout_mode")=="practice" and artifacts.get("student_pdf"):
            from core import practice_measurements
            yield from practice_measurements.findings(subject,paper,artifacts["student_pdf"])
        if paper.get("layout_mode")=="exam" and not CARD.search(printed):
            yield 1,"exam_answer_card","考场版缺答题卡作答指令"
        if subject=="chemistry" and not re.search(r"可能用到的相对原子质量",printed):
            yield 1,"chemistry_atomic_masses","化学卷头缺相对原子质量表"
        if subject in SELECTIVE and (rendered or artifacts.get("solutions_md")):
            sol_text = artifacts.get("solutions_md", "") or "\n".join(rendered.values())
            expected_equiv = marking.science_equivalence(subject)
            last_n = SUBJECT_COUNTS[subject] if henan_std else len(rows)
            if expected_equiv not in sol_text:
                yield last_n,"science_quantity_equivalence","答案卷非选择题开头缺对应学科评分总则"
            elif sol_text.count(expected_equiv) > 1:
                yield last_n,"science_quantity_equivalence","学科评分总则仅须在非选择题开头印一次，禁止逐题重复粘贴"
    if subject in HUMANITIES:
        yield from humanities_checks(subject,paper,rows,texts,answers,rendered,artifacts,printed=printed)
    elif henan_std:
        if subject=="chinese":
            yield from chinese_checks(paper,rows,texts,layout_evidence(artifacts.get("student_pdf")))
        elif subject=="english":
            yield from english_checks(paper,rows,answers,listening or {})
            if "监考：" in artifacts.get("listening_md",""):
                yield 1,"english_invigilator","听力朗读稿使用“监考：”"
        elif subject=="math":
            yield from math_checks(paper,rows,texts)
        else:
            if not artifacts:
                artifacts={"reviews":{}}
            yield from science_checks(subject,paper,rows,texts,answers,rendered,artifacts,printed=printed)
    else:
        yield from _closure_checks(paper, rows)
        for n, t in enumerate(texts, 1):
            if _HUMANITIES_AI_SLOP.search(t):
                yield n, "ai_template_slop", "题面含 AI 生成模板腔"
        if subject in SCIENCE:
            if not artifacts:
                artifacts = {"reviews": {}}
            yield from science_table_reference_findings(subject, rows, texts, rendered, artifacts, strict)


def is_frozen_sample(root,folder):
    path=folder.resolve()
    base=(root/"tests/fixtures/redteam-legacy").resolve()
    return path.parent==base and path.name in SUBJECT_COUNTS


def require_release(root,folder):
    from core.review_board import evidence

    state=evidence(root,folder,enforce_release=True)
    issues=state["preflight"]["issues"]
    require(not issues,"标准发布硬安检失败："+ "；".join(
        f"第{x['number']}题 {x['rule']} {x['evidence']}" for x in issues))

"""Publication marking conventions for the six-subject study platform."""
import re

from gaokao import require

CHINESE_BANDS = [(20,16),(15,11),(10,6),(5,0)]
PENALTIES = ("缺标题扣2分。不足800字，每少50字扣1分。每1个错别字扣1分，重复的不计，最多扣3分。"
             "不足400字的残篇总分不超过20分，不再扣字数分。明显偏题的作文内容项按四等给分，最高5分。")
ENGLISH_BANDS = {15: [(13,15),(10,12),(7,9),(4,6),(1,3)],
                 25: [(21,25),(16,20),(11,15),(6,10),(1,5)]}
LANGUAGE_WEIGHT = 40
ENGLISH_LEVELS = (
    "完全完成了试题规定的任务，覆盖所有内容要点。用词和句式丰富准确，表达自然，衔接连贯。",
    "完成了试题规定的主要任务，内容较充分。用词和句式较丰富，个别错误不影响理解，衔接清楚。",
    "基本完成了试题规定的任务。用词和句式较简单，部分错误影响流畅度，整体可以理解。",
    "未恰当完成试题规定的任务，漏掉主要内容。语言重复或错误较多，衔接薄弱，部分意思难以理解。",
    "未完成试题规定的任务，产出内容很少。语言错误频繁，难以形成连贯表达。",
)
ENGLISH_CONTINUATION_LEVELS = (
    "与所给短文融洽度高，与所提供各段落开头语衔接合理，情节推进自然可信。内容丰富，语法结构和词汇丰富准确，可能有些许错误但不影响意义表达，上下文连贯紧凑。",
    "与所给短文融洽度较高，与所提供各段落开头语衔接较为合理，情节基本合乎逻辑。内容较丰富，语法结构和词汇较丰富准确，个别错误不影响意义表达，上下文连贯。",
    "与所给短文关系较为密切，与所提供各段落开头语有一定衔接。写出若干有关内容，语法结构和词汇能满足任务要求，部分错误不影响主要意义，全文基本连贯。",
    "与所给短文有一定关系，与所提供各段落开头语衔接较弱。写出部分有关内容，语法结构单调、词汇有限，语言错误较多，影响意义表达，上下文缺少连贯性。",
    "与所给短文和开头语衔接较差，产出内容很少。语法结构单调、词汇贫乏，语言错误频繁，严重影响意义表达，全文不连贯。",
)
RANGES = re.compile(r"(\d+)\s*[-–—～~至]\s*(\d+)")
PRINTED_FORMAT = re.compile(r"称呼|署名|落款|结束语|salutation|sign.?off|signature", re.I)
AWARDED = re.compile(r"(?:给|得|计|占)\s*(?:\d+|[一二三])\s*分")
SCIENCE_EQUIVALENCE_BY_SUBJECT = {
    "physics": "评分总则：物理量的等价单位和准确数值可同样给分；题目规定精度时，以规定的有效数字或小数位数为准；题目未限定形式时，等值分数与小数可同样给分。",
    "chemistry": "评分总则：化学方程式与离子方程式须配平正确，反应条件、气体（↑）与沉淀（↓）符号及可逆符号（⇌）规范完整；化学式错误或未配平不得分，漏写条件、↑、↓ 或 ⇌ 扣1分，专有名词错别字不得分；有机物的等价结构简式可同样给分；定量计算结果在准确数值及规定有效数字范围内同等给分。",
    "biology": "评分总则：生物学专业术语须书写规范准确，专业术语及专有名词出现错别字不得分，语义一致的专业术语等价表述可同样给分；实验分析与机理阐释要点完整、逻辑清晰即可得分。",
    "politics": "评分总则：思想政治非选择题按知识模块与设问限定分点赋分，须坚持原理准确、术语规范、材料事实与理论逻辑有机结合；意思相近、紧扣课标与现行权威口径的等价表述可同样给分，脱离材料空谈原理或观点错误不得分。",
    "history": "评分总则：历史非选择题按史实准确、论从史出、史论结合分点或分层次赋分；开放性论述题按论题明确度、史实支撑度、论证逻辑与表述规范综合定档；史实准确且符合历史语境的等价表述可同样给分，杜绝以今律古与无据空议。",
    "geography": "评分总则：地理非选择题须紧扣区域尺度、自然与人文要素综合及人地协调逻辑，因果链条完整、空间方位与地理术语准确即可按点给分；绘图与补绘类设问以图例规范、趋势准确、关键地理要素位置合理为准；语义一致的规范等价表述可同样给分。",
}
SCIENCE_EQUIVALENCE = SCIENCE_EQUIVALENCE_BY_SUBJECT["physics"]
ADH_EQUIVALENCE = "抗利尿激素经垂体释放。答“垂体后叶”或“垂体”均可。"
MATH_EQUIVALENCE = "使用高中课程内的常规通法，论证与计算等价的同样给分。"
DEFENSIVE_VARIANCE = re.compile(r"按\s*(?:\\\(\s*)?(?:\\(?:d|t)?frac\s*\{?1\}?\s*\{?n\}?|1\s*/\s*n)(?:\s*\\\))?\s*作为方差")


def science_equivalence(subject):
    return SCIENCE_EQUIVALENCE_BY_SUBJECT.get(subject, SCIENCE_EQUIVALENCE)


def open_recitation(question):
    stem = question.get("stem", "")
    return bool(re.search(r"(?:任(?:写|举|选|意)|自选|另(?:写|举))[^。；\n]{0,30}(?:诗|文|句)"
                          r"|不限(?:作者|篇目)|开放(?:式)?默写|(?:古诗文|古诗词|古代诗歌)中[^。；\n]{0,30}(?:两句|诗句)", stem))


def language_template(subject, number, points, *, question=None):
    if subject == "chinese":
        if number == 22:
            bands = " / ".join(f"{a}～{b}" for a,b in CHINESE_BANDS)
            return [f"作文评分。内容、表达、发展各20分。四等区间为{bands}。",
                    "综合判断题意、论证或叙述、篇章结构、语言及发展表现，各维度独立定档。",
                    PENALTIES]
        if number == 17:
            rule = "每空1分。有错字、漏字、添字，该空不给分。"
            return [rule + ("不得照抄本卷诗句。" if open_recitation(question or {}) else "")]
        return {
            9: ["综合评分。7～8分：原文物象得到呼应，人物举动与心理相符，结尾自然触发下文。",
                "5～6分：承接主要情境，举动与心理基本连贯，物象呼应或衔接稍弱。",
                "3～4分：只承接部分情境，举动或心理失据，未能引出下文。0～2分：与原文脱节或难以理解。",
                "根据完成质量先整体定档。不足60字或超过100字，每相差满10字扣1分，扣至0分为止。"],
            10: ["每个正确断点1分。涂黑超过三处不给分。"],
            16: ["结合诗句说明艺术手法及其表达效果。合理的不同手法维度可等价给分。"],
        }.get(number, [])
    if subject == "english" and number == 66:
        return [
            "按五档整体评分。综合考查内容完成、语言丰富性与准确性（权重40%）以及连贯与得体。题面预印格式不计分。漏写核心内容要点最高不超过第3档；词数少于60词的，从总分中酌情扣2分。",
            *(f"第{5-i}档（{lo}～{hi}分） {desc}" for i, ((lo, hi), desc) in
              enumerate(zip(ENGLISH_BANDS[points], ENGLISH_LEVELS, strict=True))),
            "零分：未作答，或内容无法辨认、与任务无关。",
        ]
    if subject == "english" and number == 67:
        return [
            "按五档整体评分。综合考查与所给短文及段落开头语的衔接程度与情节合理性、内容丰富性、语法结构与词汇的丰富性和准确性（权重40%）、上下文连贯性。所给两段开头语不计入词数；续写词数少于130词的，酌情扣2分；只续写一段的，最高不超过第3档。",
            *(f"第{5-i}档（{lo}～{hi}分） {desc}" for i, ((lo, hi), desc) in
              enumerate(zip(ENGLISH_BANDS[points], ENGLISH_CONTINUATION_LEVELS, strict=True))),
            "零分：未作答，或所写内容太少、无法辨认，或与所给短文及开头语完全无关。",
        ]
    return []


def generated_only(subject, number):
    return (subject == "chinese" and number in {9,10,17,22}
            or subject == "english" and number in {66,67})


def math_choice(kind, key, points):
    if kind == "single_choice":
        return f"选对得{points}分，选错或不选得0分。"
    if kind == "multiple_choice" and points == 6:
        require(isinstance(key,str) and len(set(key)) == len(key) and len(key) in (2,3),
                "6分多选题须有2项或3项正解")
        partial = "只选对1项得3分" if len(key)==2 else "只选对1项得2分，只选对2项得4分"
        return f"全部选对得6分，{partial}，有选错或不选得0分。"
    return ""


def science_note(subject, question):
    if subject == "biology" and re.search(r"抗利尿激素.{0,45}释放", question.get("stem","")+" ".join(
            p["text"] for p in question.get("parts",[]))):
        return ADH_EQUIVALENCE
    return ""


def grading_findings(subject, questions, reviews, rendered, *, strict=False):
    """Audit old or newly rendered keys. The new renderers do not accept a custom writing rubric."""
    for n,q in enumerate(questions,1):
        row = reviews.get(n,{})
        rub = row.get("rubric",[])
        rules = " ".join(str(r.get("step", "")) for r in rub)
        text = rendered.get(n,"")
        if subject == "chinese" and n == 22 and (rules or text):
            if re.search(r"一等\s*17\s*[–—～-]\s*20", rules+text):
                yield n,"chinese_essay_bands","作文使用17～20，要求20～16／15～11／10～6／5～0"
            elif not set(CHINESE_BANDS) <= {tuple(map(int,p)) for p in RANGES.findall(rules+text)}:
                yield n,"chinese_essay_bands","作文四等区间缺失或分界有误"
        if subject == "chinese" and n in (9,10,16,17,22) and text:
            required = {9:("综合评分","60字","100字","扣"),10:("超过三处不给分",),
                        16:("手法","等价"),17:("错字","漏字","添字"),
                        22:("缺标题扣2分","每少50字扣1分","每1个错别字扣1分")}[n]
            if n == 17 and open_recitation(q):
                required += ("不得照抄",)
            if strict:
                required += {9:("物象", "举动", "心理", "下文"), 10:("涂黑超过三处不给分",),
                             22:("重复的不计", "最多扣3分", "残篇", "偏题", "四等")}.get(n, ())
            if not all(s in text for s in required):
                yield n,"marking_template","评分参考未完整采用本题的印刷规则"
        if subject == "english" and n in (66,67) and (rules or text):
            total = q["points"]
            explicit = re.search(r"(?:语言|语法结构与词汇).{0,20}权重\s*(\d+)\s*%",text)
            # Old point-by-point schemes supply an upper bound: award all points of mixed rows to language.
            language = sum(r["points"] for r in rub if re.search(r"语言|句法|词汇|语法|拼写|语气|表达",r["step"]))
            weight = int(explicit[1]) if explicit else round(100*language/total)
            if weight < LANGUAGE_WEIGHT:
                yield n,"english_language_weight",f"语言评分权重至多{weight}%，最低{LANGUAGE_WEIGHT}%"
            found = {tuple(sorted(map(int,p))) for p in RANGES.findall(text)}
            if "整体评分" not in text or not set(ENGLISH_BANDS[total]) <= found:
                yield n,"english_writing_bands","写作未采用对应总分的五档整体评分"
            if any(PRINTED_FORMAT.search(r["step"]) and (AWARDED.search(r["step"]) or
                    not re.search(r"不计分|不给分|不赋分",r["step"])) for r in rub):
                yield n,"english_printed_credit","向预印称呼、署名或结束语赋分"
            if strict and text:
                if n == 66 and not all(s in text for s in ("题面预印格式不计分", "不超过第3档", "少于60词")):
                    yield n, "marking_template", "第66题应用文评分参考未完整采用印刷规则"
                if n == 67 and ("题面预印格式不计分" in text or not all(
                        s in text for s in ("开头语不计入词数", "少于130词", "只续写一段", "衔接"))):
                    yield n, "marking_template", "第67题读后续写评分参考未完整采用读后续写印刷规则"
        if subject == "math" and q["kind"]=="single_choice" and "可接受数学等价写法" in text:
            yield n,"math_choice_equivalence","单选评分误印“可接受数学等价写法”"
        if subject == "math" and q["kind"] in ("fill_in","constructed_response"):
            for line in text.splitlines():
                math = re.findall(r"\\\((.*?)\\\)",line)
                if re.search(r"/\s*√",line):
                    yield n,"math_radical","解析使用未有理化的根式分母"
                    break
                if math:
                    candidate = math[-1].split("=")[-1]
                    if re.search(r"/\s*(?:\\sqrt|√)|\\(?:d|t)?frac\s*(?:\{[^{}]*\}|[0-9])\s*\{\s*\\sqrt",candidate):
                        yield n,"math_radical","解析的终式分母含根式："+candidate
                        break
        if subject in {"physics","chemistry","biology"} and text and science_note(subject,q):
            if ADH_EQUIVALENCE not in text:
                yield n,"science_equivalence","抗利尿激素题缺垂体与垂体后叶等价评分说明"

"""Derived, deterministic syllabus and retrieval metadata for original exam questions."""
import hashlib
import json
import re
import unicodedata

STATUSES = {"active", "out_of_current_syllabus", "legacy_elective", "deprecated_kind", "policy_outdated"}
BANDS = ("foundation", "intermediate", "advanced")
MATH_TOPICS = {
    "数列": r"数列|通项公式|前\s*.{0,10}项和|公差|公比",
    "函数与导数": r"函数|导数|零点|单调性|极值点|切线方程",
    "圆锥曲线": r"圆锥曲线|椭圆|抛物线|双曲线|离心率|准线",
    "立体几何": r"立体几何|棱[柱锥台]|球体|四面体|二面角|空间直角|正方体|平面.{0,12}垂直",
    "概率与统计": r"概率|随机|分布列|期望|方差|频率|抽样|回归|列联表|标准差",
    "三角函数与解三角形": r"三角函数|解三角形|三角形|余弦定理|正弦定理|\\(?:sin|cos|tan)\b",
    "平面向量": r"向量|数量积|overrightarrow",
    "集合与逻辑": r"集合|充分条件|必要条件|命题|子集",
    "复数": r"复数|虚部|共轭|复平面|虚数",
    "不等式与计数原理": r"不等式|排列|组合数|计数原理|二项式|展开式",
}
SCIENCE_TOPICS = {
    "physics": {
        "电磁感应": r"电磁感应|楞次|法拉第|磁通量|感应电动势|感应电流|切割磁感线|自感电动势",
        "动量与碰撞": r"动量|冲量|碰撞|反冲",
        "万有引力与天体": r"万有引力|天体|卫星|开普勒|近地点|远地点|引力常量",
        "静电场": r"静电|电势|电场强度|电场线|库仑|电容器|点电荷",
        "恒定与交变电路": r"电路|电阻|欧姆|变压器|交变电流|交流电|电源内阻",
        "磁场与洛伦兹力": r"洛伦兹|安培力|匀强磁场|磁感应强度|回旋加速器",
        "热学": r"热力学|理想气体|内能|热平衡|分子动理论|气缸|活塞",
        "光学与机械波": r"折射|光速|干涉|衍射|光波|简谐|机械波|波长|波速|全反射",
        "原子物理": r"原子核|能级|跃迁|光电效应|核反应|衰变|半衰期",
        "物理实验": r"实验装置|实验器材|实验步骤|测量.{0,8}(?:电阻|加速度)|测定|游标卡尺|螺旋测微器",
        "牛顿与功能": r"牛顿|合力|摩擦力|动能|机械能|做功|功率|功能关系",
        "力学与运动": r"加速度|位移|速度|平抛|直线运动|圆周运动|自由落体",
    },
    "chemistry": {
        "电化学": r"电化学|原电池|电解|电池|阳极|阴极|电极反应",
        "化学反应速率与平衡": r"反应速率|化学平衡|平衡常数|转化率|活化能|反应历程",
        "水溶液离子平衡": r"电离平衡|水解|溶度积|滴定|缓冲溶液|沉淀溶解|[pP]H",
        "工艺流程": r"工艺流程|工艺路线|浸出|焙烧|滤渣|浸取|母液",
        "有机化学": r"有机|同分异构|官能团|手性碳|合成路线|聚合反应|苯环",
        "实验综合": r"实验装置|实验操作|实验方案|实验现象|仪器|蒸馏|分液",
        "物质结构与周期律": r"周期表|周期律|电子排布|原子结构|价层电子|晶胞|杂化|共价键|电负性",
        "阿伏伽德罗与离子反应": r"阿伏[伽加]德罗|离子方程|离子反应|物质的量|粒子数|离子共存",
    },
    "biology": {
        "生态与环境": r"生态|种群|群落|食物网|食物链|环境容纳量|能量流动|生物多样性",
        "生命活动调节": r"激素|神经|免疫|内环境|稳态|反射弧|反馈调节",
        "细胞增殖与遗传": r"细胞分裂|有丝分裂|减数分裂|染色体|孟德尔|杂交|显性|隐性",
        "分子遗传与变异": r"遗传信息|基因突变|转录|翻译|DNA复制|碱基互补|遗传密码",
        "生物技术与工程": r"生物技术|组织培养|发酵工程|基因工程|细胞工程|胚胎工程",
        "细胞结构与代谢": r"细胞器|叶绿体|线粒体|光合作用|细胞呼吸|细胞膜|酶活性|ATP|代谢",
    },
}
REMOVED = {
    "三视图": r"三视图|[正侧俯主左右]视图|[正侧]（[主左右]）视图",
    "程序框图": r"程序框图|算法框图|程序流程图",
    "线性规划": r"线性规划|可行域|约束条件.{0,180}(?:目标函数|最大值|最小值)|目标函数.{0,120}约束条件",
    "极坐标与参数方程（选修4-4）": r"极坐标|极径|极轴|参数方程|选修\s*4\s*[-－—]\s*4",
    "不等式选讲（选修4-5）": r"不等式选讲|选修\s*4\s*[-－—]\s*5|绝对值不等式.{0,12}选[做考]",
    "定积分": r"定积分|微积分|\\int\s*(?:\\limits\s*)?_",
    "几何证明选讲": r"几何证明选讲|选修\s*4\s*[-－—]\s*1",
}


def normalized(text):
    text = unicodedata.normalize("NFKC", str(text))
    text = re.sub(r"^\s*(?:第\s*\d+\s*题[.、:：]?|\d{1,3}[、．]|\d{1,3}\.(?!\d))\s*", "", text)
    text = re.sub(r"\\(?:qquad|quad|left|right)\b|\\[,;! ]|\\[()[\]]|\$", "", text)
    text = text.replace(r"\dfrac", r"\frac").replace("−", "-")
    text = re.sub(r"([_^])\{([A-Za-z0-9])\}", r"\1\2", text)
    text = re.sub(r"\s+", "", text)
    text = re.sub(r"(?<=[\u3400-\u9fff])[,.:!;]|[,.:;](?=[\u3400-\u9fff])", "", text)
    # Preserve decimals, factorials, interval endpoints and coordinate pairs.
    return re.sub(r"[。？?、]|[.]$|[,;:]$|\(\)$", "", text)


def content_fingerprint(q):
    raw = q["stem"]
    markers = iter(range(1, raw.count("（子项）") + 1))
    raw = re.sub("（子项）", lambda _: f"（{next(markers)}）", raw)
    if q.get("asset_refs"):
        raw = re.sub(r"\[图[：:][^\]\n]+\]", "", raw)
    stem = normalized(raw)
    options = [normalized(value) for _, value in sorted((q.get("options") or {}).items())]
    parts = [normalized(p["text"] if isinstance(p, dict) else p) for p in q.get("parts") or ()]
    parts = [part for part in parts if part not in stem]
    assets = [a.get("plaintext_sha256") or a.get("sha256") for a in q.get("asset_refs", ())]
    material = q.get("passage_meta") or q.get("passage_text") or q.get("listening_text") or ""
    value = [stem, options, parts, assets, material]
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def topic_name(subject, name):
    name = unicodedata.normalize("NFKC", name).strip()
    if subject == "math":
        return {"概率统计": "概率与统计", "函数导数": "函数与导数", "三角与解三角形": "三角函数与解三角形",
                "等差数列": "数列", "等比数列": "数列"}.get(name, name)
    return name


def metadata(subject, q, count=None):
    parts = [p.get("text", "") if isinstance(p, dict) else p for p in q.get("parts") or ()]
    stem = " ".join([q["stem"], *parts])
    topic = topic_name(subject, q.get("topic") or "")
    supplied = q.get("knowledge_tags") or []
    if not isinstance(supplied, list) or not all(isinstance(tag, str) and tag.strip() for tag in supplied):
        raise ValueError("知识点标签须为非空字符串列表")
    tags = list(dict.fromkeys(topic_name(subject, tag) for tag in supplied))
    primary = topic_name(subject, q.get("primary_topic") or "")
    status = q.get("syllabus_status", "active")
    reason = q.get("syllabus_reason", "")
    if subject == "math":
        score = {k: len(re.findall(pattern, stem)) for k, pattern in MATH_TOPICS.items()}
        # Named sequence data and an explicit request for a general term outweigh incidental vocabulary.
        if re.search(r"(?:等差|等比)数列|通项公式|数列.{0,22}前.{0,10}项和", stem):
            score["数列"] += 3
        if score["圆锥曲线"] and re.search(r"求.{0,35}(?:离心率|[椭圆双曲线抛物线]的方程)|焦点.{0,12}轨迹", stem, re.S):
            score["圆锥曲线"] += 6
        if re.search(r"成(?:等差|等比)数列", stem) and not re.search(r"通项|项和|数列.{0,24}第.{0,7}项", stem):
            score["数列"] = min(score["数列"], 1)
        options = (q.get("options") or {}).values()
        if len(options) >= 3 and all(re.search("充分|必要|充要", value) for value in options):
            score["集合与逻辑"] = max(score.values()) + 1
        for k in sorted(score, key=score.get, reverse=True):
            if score[k] and k not in tags:
                tags.append(k)
        for label, pattern in REMOVED.items():
            if re.search(pattern, topic + " " + stem, re.S):
                status, reason = "out_of_current_syllabus", label
                break
        if (q["kind"] == "optional_response" or status == "legacy_elective") and status != "out_of_current_syllabus" and (
                "不等式" in stem or "|" in stem or "绝对值" in stem):
            status, reason = "out_of_current_syllabus", "不等式选讲（旧卷选考）"
        if status == "legacy_elective" and re.search("圆.{0,60}切线|弦切角|圆内接四边形|相交弦", stem):
            status, reason = "out_of_current_syllabus", "几何证明选讲"

    elif subject == "english" and re.search("短文改错|short_passage_correction", topic + stem + q["kind"]):
        status, reason = "deprecated_kind", "旧英语短文改错"
    elif subject in SCIENCE_TOPICS:
        scores = {name: len(re.findall(pattern, stem)) + 3 * len(re.findall(pattern, topic))
                  for name, pattern in SCIENCE_TOPICS[subject].items()}
        for name in sorted(scores, key=scores.get, reverse=True):
            if scores[name] and name not in tags:
                tags.append(name)
        heading = unicodedata.normalize("NFKC", " ".join((q.get("source_section") or "", topic, stem)))
        marker = re.search(r"(?<!选择性)选修\s*(?:模块\s*)?[1-6一二三四五六](?:\s*[-－—]\s*\d)?|旧理综选考|选考模块", heading)
        if marker:
            status, reason = "legacy_elective", "原卷旧选考模块：" + marker.group()
    if topic and topic not in tags:
        tags.append(topic)
    primary = primary or next(iter(tags), "综合")
    band = q.get("difficulty_band")
    if not band:
        ratio = q["number"] / max(count or 22, 1)
        band = BANDS[2 if ratio >= .83 else 1 if ratio >= .4 else 0]
    if status not in STATUSES or band not in BANDS:
        raise ValueError("未知课标状态或难度")
    return {"primary_topic": primary, "knowledge_tags": list(dict.fromkeys([primary, *tags])),
            "syllabus_status": status, "syllabus_reason": reason, "difficulty_band": band,
            "content_fingerprint": content_fingerprint(q)}

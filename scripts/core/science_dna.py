"""Per-series and Henan observed selective-exam profiles across all 6 selective subjects."""
from collections import Counter


STANDARD_LAYOUT = {
    "physics": {"choice_figures_minimum": 6, "choice_figures_target": [6, 8],
                "nonchoice_figures_minimum": 5, "required_figure_positions": [11, 12, 13, 14, 15],
                "embedded_blanks": [11, 12], "extended_calculations": [13, 14, 15]},
    "chemistry": {"choice_figures_minimum": 7, "choice_figures_target": [8, 10],
                  "nonchoice_figures_minimum": 4, "required_figure_positions": [15, 16, 17, 18],
                  "embedded_blanks": [15, 16, 17, 18]},
    "biology": {"choice_figures_minimum": 4, "choice_figures_target": [4, 5],
                "nonchoice_figures_minimum": 3, "nonchoice_figures_target": [3, 5],
                "required_figure_positions": [], "embedded_blanks": [17, 18, 19, 20, 21]},
}


DESIGN = {
    "physics": {
        "single_choice": "以一道完整的受力、运动、场或波动模型组织判断，干扰项分别对应一个物理量或模型条件的混淆。",
        "multiple_choice": "让各选项考查不同的时间区间、守恒条件或图像推论，逐项验证方向和适用条件。",
        "experiment": "保留仪器量程、变量控制和数据起点，分开评价读数、作图、误差方向与结论。",
        "calculation": "依据运动阶段分别写约束和动力学方程，验证衔接状态是否落在有效区域。",
    },
    "chemistry": {
        "single_choice": "让各选项围绕物质结构、化学用语、实验条件或反应原理，分别可被题面证据检验。",
        "constructed_response": "让前问的分离条件、物料衡算、速率或结构证据驱动下一问；核对原子、电荷与实验对照。",
    },
    "biology": {
        "single_choice": "围绕概念、适用范围和图表证据分别构造选项；不能由相关性直接推出因果。",
        "constructed_response": "分开评价读图结论、变量与对照、机制推导；解释题要求条件、过程和被观测结果对应。",
    },
    "politics": {
        "single_choice": "紧扣时政与课标核心概念设置组合型或情境选择题，各错项须精准对应主体错位、传导断裂或概念混淆。",
        "constructed_response": "明确设问主体与限定教材模块，要求原理逻辑与材料事实双向互证，按思维层次分点赋分。",
    },
    "history": {
        "single_choice": "坚持史料实证与时空定位，选项须紧扣给定史料推论，严禁脱离材料硬套通史结论或以今律古。",
        "constructed_response": "区分材料信息概括与开放性论述题；论述题须给出清晰论题约束、史实支撑与等级量表。",
    },
    "geography": {
        "single_choice": "以真实区域与图文组题呈现地理要素演变，各题承接同一区域尺度下的自然或人文过程链。",
        "constructed_response": "沿“区域条件→地理过程→人地响应”设问，兼顾空间尺度转换、数据图件判读及规范绘图要求。",
    },
}


def paper_observation(paper):
    rows = []
    for q in paper["questions"]:
        rows.append({"number": q["number"], "id": q["id"], "version_sha256": q["version_sha256"],
                     "position": q.get("position", q.get("page")), "kind": q.get("section_kind", q["kind"]),
                     "points": q["points"], "topic": q.get("topic"), "features": q.get("features", []),
                     "subquestions": len(q.get("parts", [])), "figures": len(q.get("asset_refs", [])),
                     "practice_eligible": q["usable_for_practice"]})
    return {"paper_id": paper["id"], "year": paper["year"], "regions": paper["regions"],
            "series_id": paper["series_id"], "exam_kind": paper["exam_kind"], "source_url": paper["source"]["url"],
            "question_count": paper["question_count"], "points": paper["points"], "minutes": paper.get("minutes"),
            "missing_numbers": paper.get("missing_numbers", []), "items": rows}


def _aggregate_series(subject, series_id, rows):
    by_position = {}
    for paper in rows:
        for q in paper["items"]:
            slot = by_position.setdefault(q["number"], {"samples": [], "topic_counts": Counter(),
                                                        "feature_counts": Counter(), "kinds": Counter()})
            slot["samples"].append({"year": paper["year"], **q})
            slot["kinds"][q["kind"]] += 1
            if q["practice_eligible"]:
                if q["topic"]:
                    slot["topic_counts"][q["topic"]] += 1
                slot["feature_counts"].update(q["features"])
    design = [{"kind": kind, "guidance": guidance,
               "evidence": [{"year": paper["year"], "id": q["id"], "version_sha256": q["version_sha256"]}
                            for paper in rows for q in paper["items"]
                            if q["kind"] == kind and q["practice_eligible"] and q["features"]]}
              for kind, guidance in DESIGN[subject].items()]
    observed_layout = [
        {"year": paper["year"], "paper_id": paper["paper_id"],
         "choice_count": sum(q["kind"] in ("single_choice", "multiple_choice") for q in paper["items"]),
         "figured_choice_numbers": [q["number"] for q in paper["items"]
                                    if q["kind"] in ("single_choice", "multiple_choice") and q["figures"]],
         "figured_nonchoice_numbers": [q["number"] for q in paper["items"]
                                       if q["kind"] not in ("single_choice", "multiple_choice") and q["figures"]]}
        for paper in rows
    ]
    if series_id == f"cn-ha-{subject}-selective" and subject in STANDARD_LAYOUT:
        standard_mock = STANDARD_LAYOUT[subject]
        guidance = ("选择题同行起排，组别与评分说明随栏目印一次。题图承担可用于作答的条件或证据。"
                    "指定非选择题采用嵌入式填空，配套解析按圈号逐空对应。")
    else:
        choice_figs = [len(o["figured_choice_numbers"]) for o in observed_layout]
        nonchoice_figs = [len(o["figured_nonchoice_numbers"]) for o in observed_layout]
        standard_mock = {
            "choice_figures_observed_range": [min(choice_figs), max(choice_figs)] if choice_figs else [],
            "nonchoice_figures_observed_range": [min(nonchoice_figs), max(nonchoice_figs)] if nonchoice_figs else [],
        }
        guidance = "按本卷系实际已入库真题结构与卷面图件观察排布；非选择题依据学科特点配置通栏作答横线或空白作图/演算区。"
    layout = {
        "observations": observed_layout,
        "standard_mock": standard_mock,
        "guidance": guidance,
    }
    return {"positions": by_position, "authoring": design, "paper_layout": layout}


def science_profile(subject, papers):
    formal, adaptations, other = [], [], []
    by_series = {}
    henan_series = f"cn-ha-{subject}-selective"
    for paper in sorted(papers, key=lambda p: (p["year"], p["id"])):
        row = paper_observation(paper)
        if paper["exam_kind"] == "adaptation_exam":
            adaptations.append(row)
        else:
            by_series.setdefault(paper["series_id"], []).append(row)
            if paper["regions"] == ["河南"] and paper["series_id"] == henan_series:
                formal.append(row)
            else:
                other.append(row)
    profiles = {
        sid: {"series_id": sid, "by_year": srows, "aggregate": _aggregate_series(subject, sid, srows)}
        for sid, srows in sorted(by_series.items())
    }
    return {"subject": subject, "version": "henan-science-v2",
            "henan_selective_profile": {"by_year": formal, "aggregate": _aggregate_series(subject, henan_series, formal)},
            "profiles_by_series": profiles,
            "supplement": {"adaptation": adaptations, "other_regions": other},
            "scope": "题号与分值为卷面观察。题材与考查动作来自编辑标签。演练及外省卷不进入河南正式统计，各卷系在 profiles_by_series 独立统计，缺项不推断为从未考查。"}

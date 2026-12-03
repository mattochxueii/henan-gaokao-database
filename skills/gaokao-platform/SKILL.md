---
name: gaokao-platform
description: 河南新高考 v1.0.x 轻量维护版六科命题入口。使用高考真题研究、拼卷、改编或专项训练，按目标年份模拟整卷，分块创作语英，批量避免模型重复，组织本地和外部盲审。
---

# 高考真题研究与模拟命题

直接说你想练什么，例如“用 gaokao-platform 抽五道数列真题”或“出一套 2027 河南新高考物理卷，自印版，学生卷和答案分开”。先确定学科、年份和用途，再按下方流程执行。

单次会话或单轮任务只命制一个学科的一套试卷。返工保持同一个卷 ID。批量任务只能指定一个学科，每套独立安检、盲审和发布。

在仓库根目录使用 `python scripts/gaokao_platform.py`。用 `python scripts/install_skill.py` 安装到项目的 `.agents/skills/gaokao-platform`，或用 `--destination <宿主技能目录>` 指定其他宿主。安装后用 `scripts/run.py` 转发同一套命令，也可用 `--database <项目根目录>` 定位真题库。

## 单卷（三步本地流程）

`release/v1.0-lite` 自 `v1.0.5` 起维护低额度日常出卷流程。此分支不含模式 A。需要两轮隔离专家终审时，切到 `main` 的 `v1.5.x` 并安装对应 Skill。

原创模拟必须走 simulate 与后续安检、盲审和发布。禁止以 assemble、train 导出的真题或 template 备用模板冒充原创卷。

1. **出卷。** 用 `authoring-context`、`exam-policy` 和标准蓝图确定年份、题位与计分，按[标准卷约束](references/standard.md)创作。运行 `simulate <学科> <年份> <候选.json> <新目录> --context context.json`。六科默认 `practice` 题卡合一版，另配答题卡时传 `--layout-mode exam`。同一卷 ID 沿用同一会话凭据。
2. **本地盲审。** 先跑 `exam-qa <卷目录>`，再跑 `board-cycle <卷目录> <分离审稿邮箱>`。三位读审分别核对独立解题、教学难度和卷面，达到 `LOCAL_QA_PASSED`。按题号返工时锁定其余题位，另存新目录。需要异构审稿时按下方“外部盲审”离线导出。
3. **核对与交付。** 按最终学生 PDF 独立重解，完成[逐题质量审稿](references/quality-audit.md)。语英、理化生用 `review` 生成答案，逐页检查学生卷、答案和英语朗读稿后 `publish`。数学用 `math publish <卷目录> --student-review <核对.json> --math-comparison <数学核对.json>` 生成已核对的答案及发布记录，交付前逐页查看最终 PDF。

评分模板由程序生成。语文第9、10、17、22题、英语第66、67题的审查回执保留解析与范文。数学逐题填 `math_technique`，物理实验逐题填 `experiment_archetype`。中文题面用 `<dot>`、`<wave>` 标记文言文字。科学数据表用 `table: {headers, rows, caption}`。化学注明 `relative_atomic_masses`。在 `ledger_topics` 中登记主题、实验、压轴、诗文篇目或英语材料词。发布更新 `data/ledger/`，新卷上下文读取台账。语文默写核对 `data/corpus/chinese/` 中的整理本。英语输出 `listening-tts.txt`。新版英语 PDF 需要本机 Times New Roman，可用 `GAOKAO_TIMES_NEW_ROMAN` 配置字体。

## 语文、英语分块

三个独立创作任务共用同一目标年份、卷 ID 和真题上下文。语文分现代文双阅读、文言古诗默写、语用作文。英语分十段听力、阅读与七选五、完形语填写作。用 `merge-sections <chinese|english> <年份> <候选.json> <part1.json> <part2.json> <part3.json> --context context.json` 校验合并，再进入单卷流程。材料与答案按题号在片段内配对。

## 批量

用 `batch-plan <学科> plan.json --count N` 预留互斥的实验、情境和压轴模型。物理各卷独立达到三大板块分值范围，再在同板块换模型。用 `batch-check` 比较实际候选，可用 `batch-run plan.json <年份> context.json <工作目录>` 恢复批量生产。各轮仍执行单卷安检与独立审阅。文件布局及修订约定见 [批量与盲审](references/batch.md)。

## 外部盲审

用 `export-external-review <卷目录> <新目录>` 生成学生 PDF、Markdown、政策表、两年题位摘要、提示词和回执模板。英语另有只供播放的朗读文本。外部模型使用导出目录材料独立挑错。收到 JSON 后运行 `import-external-review <卷目录> <回执.json>`，查看承接题号并从新的试卷目录用 `board-cycle <修订卷目录> <新邮箱> --previous <原卷目录>` 复核。模型身份、PDF、缺陷证据与修订均需绑定版本。

## 真题与专项

- `research <学科> --region 河南 --year <年份> [--topic <主题>]` 查题面、版本与来源。演练卷加 `--adaptation`，排查缺图或隔离加 `--include-incomplete`。
- `assemble <学科> <新目录> [--year <年份>]` 拼卷，`train <学科> <新目录> --topic <弱项>` 抽题训练。带材料题按组输出，完成独立核对后用 `workbook-review` 生成分离答案。
- 用 `authoring-context <学科> --source-id <原题ID> --output <对照.json>` 研究同构改编，再运行 `adapt <学科> <改编候选.json> <新目录>`。保留核心推理，实质改变条件、情境或设问。[改编与核对](references/practice.md)
- 数学趋势专题只在明确需要时使用 `trend-pack`，逐题绑定冻结证据与题位。正式标准卷按目标蓝图、真题和 DNA 创作。趋势卡在项目根目录的 `forecast/preregistered/2027-math-trends.md`。

真题导入用 `import-electronic <试卷.json> --images <题图目录> --track`。理科必要图缺失时保留文字并登记单题缺图。导入后用 `python scripts/audit_core_papers.py --write-profiles` 更新画像。

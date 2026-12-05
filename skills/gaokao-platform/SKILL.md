---
name: gaokao-platform
description: 本仓库唯一官方六科命题入口。使用高考真题研究、拼卷、改编或专项训练，按目标年份模拟整卷，分块创作语英，批量避免模型重复，组织本地和外部盲审。
---

# 高考真题研究与模拟命题

直接说你想练什么，例如“用 gaokao-platform 抽五道数列真题”或“出一套 2027 河南新高考物理卷，自印版，学生卷和答案分开”。先确定学科、年份和用途，再按下方流程执行。

单次会话或单轮任务只命制一个学科的一套试卷。返工保持同一个卷 ID。批量任务只能指定一个学科，每套独立安检、盲审和发布。

在仓库根目录使用 `python scripts/gaokao_platform.py`。用 `python scripts/install_skill.py` 安装到项目的 `.agents/skills/gaokao-platform`，用 `--host grok|claude|gemini` 安装到对应宿主预设目录（如 Grok Build 的 `.grok/skills/gaokao-platform`），或用 `--destination <宿主技能目录>` 指定其他宿主。安装后用 `scripts/run.py` 转发同一套命令，也可用 `--database <项目根目录>` 定位真题库。

## 单卷

原创模拟必须走 simulate 与后续安检、盲审和发布。禁止以 assemble、train 导出的真题或 template 备用模板冒充原创卷。

### 标准省额度流程（日常默认）

1. **出卷。** 用 `authoring-context` 读取真题与两年同题位依据，核对 `exam-policy` 及标准蓝图，按[标准卷约束](references/standard.md)创作。用 `simulate <学科> <年份> <候选.json> <新目录> --context context.json` 生成。六科默认 `practice` 题卡合一版；明确要求独立答题卡时传 `--layout-mode exam`。同一卷 ID 沿用同一会话凭据。
2. **本地盲审与初版答案。** 执行 `exam-qa`、`board-cycle`，三位读审独立核对题面、教学难度与视觉证据，取得 `LOCAL_QA_PASSED`。语英和理化生用 `review` 生成初版答案，数学用 `math draft-solutions <卷目录> --student-review <核对.json> --math-comparison <数学核对.json>`。按终版学生 PDF 和答案完成 [quality-audit 逐题质量审稿](references/quality-audit.md)。
3. **视觉终验与输出。** 逐页核对最终学生卷、答案及英语朗读稿。语英、理化生执行 `publish <卷目录> <逐页复核.json>`，数学执行 `math publish` 并传入同一份学生审查与数学对照。需要 Word 时用 `docx` 导出。常规发布复用已核对的答案。数学答案目视发现断行异常时，才补跑 `math solution-edition` 并复查。

需要另一模型盲审时，随时用 `export-external-review` 离线导出。

### 深度终审模式（按需开启）

用户明确要求“开启模式 A”“深度终审”或“精品卷”时，在初版答案生成后、视觉终验前加入以下两步。

1. **两轮隔离专家终审。** 必须派发全新的零历史审稿子代理，仅挂载导出包或直接传包内附件，限制其文件工具只能读取白名单材料，与命题及本地读审身份分开。先让它阅读 `expert-audit-export --round 1` 的学生卷、默认 200 DPI 图页（`--dpi` 可选 150–300）与提示词，登记盲解回执后，同一子代理才接收 `--round 2` 的答案卷、图页和英语听力稿。主对话只接收精简回执与 Top 3 改稿单；学科长提示词和完整报告由子代理直接读写。宿主缺少隔离能力时保留当前进度。
2. **一轮仲裁与定向修改。** 按[回执与仲裁示例](references/expert-audit.md)逐项处理全部 P0 和 Top 3。驳回 P0 必须有可复算或局部视觉证据。只改解析用 `--revise`，改题用新目录和 `board-cycle --previous`。登记仲裁，修订限一次。

评分模板由程序生成。语文第9、10、17、22题、英语第66、67题的审查回执保留解析与范文。数学逐题填 `math_technique`，物理实验逐题填 `experiment_archetype`。中文题面用 `<dot>`、`<wave>` 标记文言文字。科学数据表用 `table: {headers, rows, caption}`。化学注明 `relative_atomic_masses`。在 `ledger_topics` 中登记主题、实验、压轴、诗文篇目或英语材料词。发布更新 `data/ledger/`，新卷上下文读取台账。语文默写核对 `data/corpus/chinese/` 中的整理本。英语输出 `listening-tts.txt`。新版英语 PDF 需要本机 Times New Roman，可用 `GAOKAO_TIMES_NEW_ROMAN` 配置字体。

## 语文、英语分块

三个独立创作任务共用同一目标年份、卷 ID 和真题上下文。语文分现代文双阅读、文言古诗默写、语用作文。英语分十段听力、阅读与七选五、完形语填写作。用 `merge-sections <chinese|english> <年份> <候选.json> <part1.json> <part2.json> <part3.json> --context context.json` 校验合并，再进入单卷流程。材料与答案按题号在片段内配对。

## 批量

用 `batch-plan <学科> plan.json --count N` 预留互斥的实验、情境和压轴模型。物理各卷独立达到三大板块分值范围，再在同板块换模型。用 `batch-check` 比较实际候选，可用 `batch-run plan.json <年份> context.json <工作目录>` 恢复批量生产。各轮仍执行单卷安检与独立审阅。文件布局及修订约定见 [批量与盲审](references/batch.md)。

## 外部盲审

用 `export-external-review <卷目录> <新目录>` 生成学生 PDF、Markdown、政策表、两年题位摘要、提示词和回执模板。英语另有只供播放的朗读文本。外部模型使用导出目录材料独立挑错；配置了 `XAI_API_KEY` 或 `OPENAI_API_KEY` 时，也可用 `run-external-review <导出目录> <回执.json> --provider xai --model grok-4.7`（先加 `--dry-run` 可零开销校验载荷）自动执行版本绑定的盲审。收到 JSON 后运行 `import-external-review <卷目录> <回执.json>`，查看承接题号并从新的试卷目录用 `board-cycle <修订卷目录> <新邮箱> --previous <原卷目录>` 复核。模型身份、PDF、缺陷证据与修订均需绑定版本。

## 真题与专项

- `research <学科> --region 河南 --year <年份> [--topic <主题>]` 查题面、版本与来源。演练卷加 `--adaptation`，排查缺图或隔离加 `--include-incomplete`。
- `assemble <学科> <新目录> [--year <年份>]` 拼卷，`train <学科> <新目录> --topic <弱项>` 抽题训练。带材料题按组输出，完成独立核对后用 `workbook-review` 生成分离答案。
- 用 `authoring-context <学科> --source-id <原题ID> --output <对照.json>` 研究同构改编，再运行 `adapt <学科> <改编候选.json> <新目录>`。保留核心推理，实质改变条件、情境或设问。[改编与核对](references/practice.md)
- 数学趋势专题只在明确需要时使用 `trend-pack`，逐题绑定冻结证据与题位。正式标准卷按目标蓝图、真题和 DNA 创作。趋势卡在项目根目录的 `forecast/preregistered/2027-math-trends.md`。

真题导入用 `import-electronic <试卷.json> --images <题图目录> --track`。理科必要图缺失时保留文字并登记单题缺图。导入后用 `python scripts/audit_core_papers.py --write-profiles` 更新画像。

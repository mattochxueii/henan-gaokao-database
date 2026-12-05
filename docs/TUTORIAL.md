中文 | [English](TUTORIAL.en.md)

# 中文使用教程

## 安装

先装 Python 3.11 或更新版本。克隆仓库后，在项目根目录运行：

~~~powershell
.\install.ps1
~~~

Windows 默认从清华镜像安装。镜像超时时运行 **.\install.ps1 -OfficialPyPI**。macOS 或 Linux 运行：

~~~bash
python3 -m pip install -r requirements.txt
python3 scripts/install_skill.py
~~~

**Grok Build** 会自动读取根目录 **AGENTS.md**，并同时发现 **.grok/skills/gaokao-platform**（运行 `python scripts/install_skill.py --host grok` 或 Windows `.\install.ps1 -HostAgent grok`）与默认的 **.agents/skills/gaokao-platform**。Codex 在项目目录可读取默认安装的 **.agents/skills/gaokao-platform**。Claude Code 可用 **python scripts/install_skill.py --host claude**，Gemini CLI 可用 **--host gemini**。Antigravity 等宿主用 **--destination** 指定它实际扫描的技能目录。若宿主版本无法自动识别，在对话中让助手先读取 **skills/gaokao-platform/SKILL.md**。移动仓库后重新运行安装。

每次 `git pull` 后再运行一次 `python scripts/install_skill.py`。装到自定义目录的，沿用原来的 `--destination`。下表的物理实测没有拉取新版，实际跑的还是 v1.0.1，排查前先确认代码和 Skill 副本都已更新。

## 一句话出卷

“用 gaokao-platform 给我出一套 2027 河南新高考数学卷，考场版，学生卷与答案分开，按流程做完盲审。”

助手会读取目标年份政策和真题依据，创作、安检、独立求解，再排印和送审。每轮只命制一个学科。日常练习也可以直接用命令：

~~~bash
python scripts/gaokao_platform.py assemble math output/math-2024 --paper-id 2024-cn-math-new-gaokao-1 --limit 100
python scripts/gaokao_platform.py train math output/sequence --topic 数列 --limit 5
python scripts/gaokao_platform.py adapt english candidate.json output/english-adapt
python scripts/math_trends.py
~~~

**assemble** 可按年份、卷 ID、题型或知识点抽题。**train** 选弱项。**adapt** 需要绑定一道原题的原创候选，通常由助手准备。拼卷先生成学生 PDF 和答案数据，经 **workbook-review** 独立核对再生成解析。**math_trends.py** 核验冻结卡的版本，取得考后逐题证据后可传 **--score**。

## 选择排版

六科默认 **practice（题卡合一版）**，打印后直接作答。选择题留括号，语英长答配横线，语文作文配千格稿纸。数理推导和理科绘图留纯空白。另配答题卡时传 `--layout-mode exam`。

## 标准省额度流程

日常默认走**标准省额度流程**。用 `practice` 出卷，经 `exam-qa` 和 `board-cycle` 本地盲审后生成答案、完成 `quality-audit`，逐页视觉终验后 `publish`。需要异构盲审时可用 `export-external-review` 离线导出。

仓库同步维护 `release/v1.0-lite` 轻量省额度分支（自 `v1.0.5` 起），日常出卷使用本地盲审和离线外审。需要模式 A 深度终审时请选择主线 `v1.5.x`。

## 模式 A 专家终审

明确要求“开启模式 A”“深度终审”或“精品卷”时，在初版答案后加入两轮隔离专家终审和一轮仲裁修订。A4 图页默认 200 DPI（约 1654 × 2339 像素），比 300 DPI 少约 56% 像素。首次导出该轮材料时可用 `--dpi` 选择 150–300 的整数。常规发布复用已核对的答案，仅在数学答案目视发现断行异常时补跑 `math solution-edition`。

出卷后先跑 `exam-qa` 和 `board-cycle`，独立解题并生成答案初稿。语英、理化生用 `review`，数学用 `math draft-solutions`。宿主派一名全新隔离审稿人按顺序读两包材料。第一轮只有学生卷，第二轮才能看答案、英语听力稿和自己已锁定的盲解。

~~~bash
python scripts/gaokao_platform.py expert-audit-export output/paper output/r1 --round 1
python scripts/gaokao_platform.py expert-audit-record output/paper --round 1 r1.json
python scripts/gaokao_platform.py expert-audit-export output/paper output/r2 --round 2
python scripts/gaokao_platform.py expert-audit-record output/paper --round 2 r2.json
python scripts/gaokao_platform.py expert-audit-adjudicate output/paper adjudication.json
~~~

第二轮登记后、仲裁落盘前，只改一次。只改解析用原命令加 `--revise`。改题面、图件或答案键时另建卷目录，在新目录跑 `board-cycle --previous 原卷目录`。逐页核对终版学生卷、答案及英语听力稿后发布。[回执与仲裁示例](../skills/gaokao-platform/references/expert-audit.md)

## 英语听力

英语卷独立输出朗读稿和 **listening-tts.txt**。将纯文本交给配音工具，按 **M:**、**W:** 分配声音，再按朗读稿中的目标年度规则拼接重复和停顿。作答前只发学生卷，朗读稿留给播放端。

## 外部盲审与排雷库

~~~bash
python scripts/gaokao_platform.py export-external-review output/paper output/blind
# 可选：离线预检或调用 xAI Grok / OpenAI Responses API 执行版本绑定盲审
python scripts/gaokao_platform.py run-external-review output/blind external-findings.json --provider xai --model grok-4.7 --dry-run
python scripts/gaokao_platform.py import-external-review output/paper external-findings.json
~~~

把 **output/blind** 给另一模型，让它按模板返回逐题缺陷 JSON；配置 `XAI_API_KEY`（或 `OPENAI_API_KEY`）后也可用 `run-external-review --provider xai --model grok-4.7 --import-to output/paper` 自动完成校验与导入（加 `--dry-run` 可零花销离线检查隔离性与载荷）。导入后沿用原卷 ID，修订对应题位，再启动 **board-cycle**。同科批处理先用 **batch-plan**，随后由 **batch-run** 逐卷核验。

新问题可在 **data/qa/anti-patterns.json** 的 **entries** 中加一项。写明唯一 **id**、学科 **subject**、严重度 **fatal** 或 **major**、检查要点 **check** 及反例 **counterexample**。规则自动进入创作与盲审上下文。需要机器阻断的规则还需写校验代码和测试。

## 模型选择与 10 秒验货

### 按任务选模型

- 原创模拟整卷：优先选能跑完长流程和工具调用的强推理编码 Agent，再用 `export-external-review` 换另一家模型盲挑一遍错，按题号返工。
- 常规强模型也能跑通链路，但单跑质量不够稳，需要配合异构盲审，不要直接凭自审分数发卷。
- 轻量或免费快速模型：更适合 `research` 查题、`assemble` 拼真题和 `train` 做专项练习。

### 19 次整卷异构外审记录

记录覆盖语文、数学、英语、物理、化学、生物学，六科已全部测通。外审按六项 10 分制打分，P0 指必须修复的硬伤。括号内注明实际使用的仓库版本和有记录的出卷耗时，作答时间为审稿估时。

| 模型、学科与版本 | 实际流程 | 外审均分 | P0、估时与实测情况 |
| --- | --- | ---: | --- |
| 豆包免费版｜数学（`v1.0.0`，3 分 15 秒） | 跳过正式链路，调用旧 `template` | 2.9 / 10 | 6 处 P0。尖子生估时 29–37 分钟。有超纲词、符号冲突、压轴偏浅和乱码，不能用于实考。 |
| Qwen4-Max｜数学（`v1.0.0`） | 完整跑通原创链路 | 7.1 / 10 | 0 P0。尖子生估时 42–52 分钟。外审没查出错题，整体偏一轮基础。 |
| Qwen4-Max｜数学（`v1.0.1`，35 分 3 秒） | 跑通链路，自审打 96 分 | 4.0 / 10 | 3 处 P0，含卡方算错 10 倍、配图泄题、漏竖直弦。尖子生估时 37–42 分钟。 |
| Qwen4-Max｜化学（`v1.0.1`，22 分 26 秒） | 跑通链路，自审打 100 分 | 3.6 / 10 | 6 处 P0，含莫尔盐摩尔质量算漏结晶水、假滴定曲线、图内直接印答案。尖子生估时 25–32 分钟。 |
| Gemini 4 Neon XHigh｜数学（`v1.0.0`） | 原创 + 3 轮隔离盲审 | 7.2 / 10 | 0 P0。尖子生估时 74–95 分钟。 |
| Gemini 4 Neon XHigh｜数学（`v1.0.1`） | 原创 + 盲审 | 7.8 / 10 | 0 P0，答案与评分 9.0。尖子生估时 73–91 分钟。 |
| Gemini 4 Neon XHigh｜化学（`v1.0.1`） | 2 轮盲审真实退回返工（自审 86 分） | 7.2 / 10 | 1 处解析“4 个面心”措辞 P0；全部 18 题终答和复杂平衡、异构体计算零算错。中等生估时 75–77 分钟，尖子生 55 分钟。 |
| GLM 5.3-Max｜数学（`v1.0.2`） | 绕开 Skill，手写 XeLaTeX | 5.0 / 10 | 2 处 P0。多选计分与第 9 题两选答案 AD 矛盾，第 9 题 B 项把 n⊂α 解作直线与平面相交。77 分解答题没有评分细则，缺导数压轴和概率统计。尖子生估时不到 60 分钟。 |
| Gemini 4 Neon XHigh｜物理（实际 `v1.0.1`） | 工作区未拉取 v1.0.2 | 7.4 / 10 | 0 P0。15 题的数值与推导均核对准确，含第 15 题无场区漂移时间。扣分集中在旧版公式与排版、方程与结果捆绑赋分、浅色线条不便复印、红线遮刻度。 |
| Gemini 4 Neon XHigh｜生物学（`v1.0.2`） | 走仓库出卷流程 | 7.2 / 10 | 16 道单选与 44 空逐项核对正确，图件 8.5 分，为这批实测最高。2 处 P0 都在第 18 题参考答案。“前者/后者”写反，实验各组总体积不等且使用了题干未提供的缓冲液。 |
| Gemini 4 Neon XHigh｜语文（`v1.0.2`） | 走仓库出卷流程 | 6.0 / 10 | 1 处 P0 来自语料误录“一火遙”。另有 1.5 分赋分、孤立行首标点、固定默写套话、文言加点和注释漏标。v1.0.3 已分别校正底本、模板、排版和检查。 |
| Gemini 4 Neon XHigh｜英语（`v1.0.3`） | 走仓库出卷流程 | 5.8 / 10 | 64/65 道客观与填空准确，两篇范文 8.5 分。2 处 P0 中，听力 1,304 词超时达 25 分钟由仓库旧走廊 `1050–1300` 逼出，另 1 处为语填第 60 空 `which/and` 双解；读后续写误套应用文模板，另有 6 处英文排版和标签问题。v1.0.4 已按 2026 真题重标定走廊并修补模板与排印。 |
| GPT 6.2 Sol XHigh｜化学（`v1.0.3`，30 分钟） | 走仓库练习版流程 | 6.0 / 10 | 18 题终答零算错，压轴双平衡推导严密。1 处 P0 为卷头漏印 `H—1`；另扣在多处指表为图、散文写合成路线、评分细则偏薄以及“皂化/旁观离子”用语。v1.0.4 已补对应门禁。 |
| GPT 6.2 Sol XHigh｜生物学（`v1.0.3`，26 分钟） | 走仓库练习版流程 | 6.2 / 10 | 0 P0，21 题终答全对，但整体偏保守算术化，尖子生估时 35 分钟打穿，且仅凭植物组织培养绕开了基因工程与 PCR；另有“取样努力/条件归一化”等直译词和等宽下标。v1.0.4 已收紧分子工程门禁并拦机翻词。 |
| GPT 6.2 Astra-Max｜数学（`v1.0.3`，36 分钟） | 走仓库考场版流程 | 7.3 / 10 | 0 P0，19 题全对、逻辑严谨 9.0；尖子生估时 72–80 分钟。扣分集中在压轴母题偏熟，以及解答卷偏大学分析简案腔（不显式找点、跳过切线推导与左手系）。 |
| Gemini 4 Neon XHigh｜数学（`v1.0.3`） | 走仓库考场版流程 | 7.6 / 10 | 0 P0，19 题全对、零超纲伪证，中等生估时 110–120 分钟、尖子生 84–102 分钟。与上条一起暴露仓库补集字形、全角 `△` 与多字母向量箭头渲染缺陷，v1.0.4 已统一修复。 |
| GPT 6.2 Sol-Max｜化学（`v1.0.3`） | 走仓库练习版流程 | 5.3 / 10（复核约 6.7） | 复核确认学生卷第 16 题乙图 26.80 mL 液面实际存在、属外审漏看，剔除误判后学生卷 0 P0、实效约 6.7 / 10。真实 P0 为答案配图把七元内酯错画成六元内酯；另暴露纯填空滥设假步骤分、容量瓶细则漏规格与正文 `⇌` 宋体吞字。 |
| GPT 6.2 Astra-Max｜物理（`v1.0.3`） | 走仓库出卷流程 | 7.7 / 10 | 0 P0，全部 15 题（单选、多选、2 道实验 8 空、3 道计算 9 小问）与独立盲解 100% 一致。图件规范 8.5 分，创物理实测新高。第 8、14、15 题共 35 分集中在一维动量模型，第 14、15 题的计算评分细则偏单一路径，缺少等价解法分步说明。 |
| Gemini 4 Neon XHigh｜数学（`v1.5.1`，第 19 次） | 模式 A 深度终审，约占 115% 五小时额度 | 7.5 / 10（复核约 7.8） | 像素复核排除答案第 12 页 `f'(x_k)` 漏看等 3 处误判。终版双卷 0 P0，19/19 全对，逻辑严谨 9.0，答案细则 8.5+。第二轮拦下初稿第 18（2）题水平弦斜率积符号 P0。主要扣分来自 v1.5.0 合一版第 16–19 题跨页与全卷漏考解三角形，v1.5.2 已修复分页并补齐主干门禁。 |

两份自审在 96–100 分的试卷，外审分别是 4.0 和 3.6 分。发给学生前看实际卷面和逐题解析，必要时换一家模型盲审。

只说“出一套数学卷子”，助手可能会用 `assemble` 拼历年真题。要新题，明确说“按 Skill 原创模拟整卷”。

### 10 秒验货

1. **看交卷目录。** 确认有仓库生成的 `publication.json` 和本地盲审、答案、质量审稿、逐页终验记录。选择深度终审时，再核对两轮专家回执和仲裁记录。只给一份临时写的 XeLaTeX 或 Word，先退回。
2. **看卷头和页脚。** 出现“template模板备用模式”“研究审阅版”或“审阅用”，退回。数学卷顺手比对多选计分与答案项数。
3. **看答案卷。** 解答题应有逐分评分细则。缺评分步骤或印出 `programmatically_verified` 等内部状态，退回。

> 请严格按 `skills/gaokao-platform/SKILL.md` 命制一套原创模拟卷，依次完成 `authoring-context → simulate → exam-qa + board-cycle → 答案与 quality-audit → 逐页视觉终验 → publish` 并交付核验记录。禁止使用 `template`，禁止用 `assemble` 或 `train` 代替原创整卷。

## 常见问题

| 现象 | 处理 |
| --- | --- |
| 找不到 Python 或版本太旧 | 安装 Python 3.11+。Windows 安装时勾选加入 PATH，再重开终端。 |
| 依赖下载超时 | Windows 用 **.\install.ps1 -OfficialPyPI**，其余系统用可访问的 PyPI 源。 |
| 英语正式卷缺 Times New Roman | 将环境变量 **GAOKAO_TIMES_NEW_ROMAN** 设为本机合法字体的实际 **times.ttf** 文件。 |
| 助手没有加载 Skill | 检查安装位置并重开项目，或让助手先读取仓库的 **SKILL.md**。 |
| 安检或盲审未通过 | 看具体题号和规则，修题或改版后另存目录，再走核验。 |
| 卷头写模板备用，或几分钟交卷却没有核验记录 | 退回，要求按 Skill 重跑原创与盲审流程，或换能完整执行流程的强推理模型。 |
| 某套真题导出少题 | 查源记录。缺图、隔离或不完整的题会从练习卷排除。 |

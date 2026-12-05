中文 | [English](README.en.md)

# 中国高考真题库与 AI 命题 Skill

> **English readers & xAI / Grok Build users:** Read [README.en.md](README.en.md) and [docs/TUTORIAL.en.md](docs/TUTORIAL.en.md). On `main`, this repository provides a **31-province × 9-subject** corpus (**371 papers / 8,571 questions**), deterministic Python QA gates, vector-verified PDF typesetting, an Agent Skill ([`gaokao-platform`](skills/gaokao-platform/SKILL.md)), repo-root [`AGENTS.md`](AGENTS.md) + `--host grok` install for **Grok Build**, and a stdlib-only **xAI Responses API** blind-review runner (`run-external-review --provider xai --model grok-4.7`).

仓库在 `main` 分支（`v2.0.0` 开发线）已扩展为覆盖全国 31 省 × 9 学科的引擎与双池真题库，合计 **371 卷、8,571 道结构化试题**（核心命题库 60 卷 / 1,737 题 + 历史专题归档库 311 卷 / 6,834 题；最新已打标签基线 `v1.5.2` 为河南六科 48 卷 / 1,297 题）。AI 可以查真题、按考纲跨年拼专题卷、改编题目或命制原创模拟卷；程序通过确定性 Python 门禁检查考制、评分与矢量排版，分别输出学生卷和答案。

## 仓库和 Skill 怎么配合

仓库放真题、确定性安检门禁和排印工具。[gaokao-platform](skills/gaokao-platform/SKILL.md) 教 AI 编程 Agent 怎么查题、出题、本地盲审和外审；根目录 [AGENTS.md](AGENTS.md) 供 Grok Build、Codex 等宿主自动读取项目规范。装好后，直接用中文或英文说明你想练什么即可。

## 真题库（`main` 双池概览）

| 学科 | 核心库（`data/papers/`） | 历史归档（`data/archive/`） | 合计 | 年份范围 |
| --- | ---: | ---: | ---: | --- |
| 语文 | 12 卷 / 274 题 | — | 12 / 274 | 2020–2026 |
| 数学 | 23 卷 / 496 题 | 307 卷 / 6,753 题 | 330 / 7,249 | 2010–2026 |
| 英语 | 13 卷 / 745 题 | — | 13 / 745 | 2020–2026 |
| 物理 | 4 卷 / 65 题 | 2 卷 / 34 题 | 6 / 99 | 2022–2026 |
| 化学 | 4 卷 / 73 题 | 1 卷 / 24 题 | 5 / 97 | 2022–2026 |
| 生物学 | 4 卷 / 84 题 | 1 卷 / 23 题 | 5 / 107 | 2023–2026 |
| 政史地（引擎已并入） | 0 / 0 | 0 / 0 | 0 / 0 | 待入库真题 |
| **合计** | **60 卷 / 1,737 题** | **311 卷 / 6,834 题** | **371 / 8,571** | **2010–2026** |

<details>
<summary>查看收录说明与双池隔离机制</summary>

- 核心命题库（`data/papers/`，含 310 个题图）仅收录近年的全国卷与代表性省卷，是 `authoring-context` 和 `dna` 唯一读取的数据池，避免旧年考制污染新高考模拟卷。
- 历史归档库（`data/archive/`，含 1,781 个题图）涵盖 2010–2026 年全国 31 省数学及首批省域理化生真题，专供 `research --include-archive`、`topic-paper`、`assemble` 与 `train` 跨年抽题，默认自动过滤已删考纲内容并去除文理重题。
- 最新已打标签发布版 `v1.5.2` 为此前河南六科基线（48 卷 / 1,297 题）；详细盘点见 [README.en.md](README.en.md) 或运行 `python scripts/gaokao_platform.py coverage --include-archive`。

</details>

真题以 JSON 保存，缺图或版本争议会逐题标明。零 AI 额度即可按考纲跨年拼出可打印专题卷（学生卷 + 答案）：

```bash
python scripts/gaokao_platform.py topic-paper math output/math-sequences \
  --topic 数列 --year-from 2010 --year-to 2026 --preset standard-topic
```

## 三步上手

1. 克隆仓库并进入项目目录。

   ```bash
   git clone https://github.com/mattochxueii/henan-gaokao-database.git
   cd henan-gaokao-database
   ```

2. 安装依赖和 Skill。

   Windows

   ```powershell
   .\install.ps1
   ```

   macOS / Linux

   ```bash
   python3 -m pip install -r requirements.txt
   python3 scripts/install_skill.py           # 默认安装到 .agents/skills（Codex / Grok Build 可直接发现）
   python3 scripts/install_skill.py --host grok  # 或显式安装到 .grok/skills（也支持 claude / gemini）
   ```

3. 在 **Grok Build**、**Codex**、**Claude Code**、**Gemini CLI** 或 **Antigravity** 中打开项目，说：“请用 gaokao-platform 为我命制一套 2027 年河南新高考物理模拟卷。”

> **关于 Grok Build / xAI API 接入状态（如实说明）：** 仓库已内置根目录 [`AGENTS.md`](AGENTS.md)、`--host grok` 技能安装预设、标准库实现的 `XAIProvider`（`scripts/mathgen/ai_provider.py`）以及 `run-external-review --provider xai --model grok-4.7` 盲审执行器，并全部通过离线 Mock HTTP 单元测试（`tests/test_grok_integration.py`）与 `--dry-run` 预检。因作者当前尚无付费 xAI API / Ultra 额度，现有 19 次整卷实测均来自其他模型家族，尚未运行 Grok 4.7 / Grok Build 的在线实测（计划作为第 20 轮实测补充）。

每轮命制一个学科的一套卷。原创整卷建议用能跑完长流程和工具调用的强推理编码 Agent。交卷前可用 `export-external-review` 换另一家模型盲审。轻量或免费快速模型更适合用 `research` 查题、用 `assemble` 或 `train` 拼练习。六科 19 次实测见[模型选择与 10 秒验货](docs/TUTORIAL.md#模型选择与-10-秒验货)。

六科默认使用 **practice（题卡合一版）**，打印后即可在卷面作答。语文作文有千格稿纸，数学推导和理科绘图留纯空白。配独立答题卡时传 `--layout-mode exam`。

日常默认走**标准省额度流程**。用 `practice` 出卷，经 `exam-qa` 和 `board-cycle` 本地盲审后生成答案、完成 `quality-audit`，逐页视觉终验后 `publish`。需要异构盲审时可用 `export-external-review` 离线导出。

明确要求“开启模式 A”“深度终审”或“精品卷”时，在初版答案后加入两轮隔离专家终审。第一轮只看学生卷，盲解封存后，同一审稿人才能看答案和英语听力稿。按题号处理 P0 和终版三项修改建议，限一轮仲裁修订，再逐页核对终版 PDF。图页默认 200 DPI，按需可选 150–300 DPI。仅在目视发现数学答案断行异常时补跑 `math solution-edition`。

最近一次物理外审（GPT 6.2 Astra-Max，v1.0.3）得 7.7 / 10，15 题盲解全对、0 P0，图件得 8.5 分。扣分集中在一维动量模型重复和等价解法评分说明。

第 19 次实测为 Gemini 4 Neon XHigh 数学卷（`v1.5.1`，模式 A 深度终审），约占五小时额度的 115%。外审原分 7.5 / 10，逐像素复核排除答案第 12 页 `f'(x_k)` 漏看等 3 处误判后，实效约 7.8 / 10。终版双卷 0 P0，19/19 题全对，逻辑严谨 9.0，答案细则 8.5+。第二轮拦下了初稿第 18（2）题水平弦斜率积符号错误（P0）。主要扣分来自 v1.5.0 题卡合一排版使第 16–19 题跨页，以及全卷漏考解三角形。v1.5.2 修复了分页，并新增三角主干覆盖门禁。

仓库同步维护 `release/v1.0-lite` 轻量省额度分支（自 `v1.0.5` 起），日常出卷使用本地盲审和离线外审。需要模式 A 深度终审时请选择主线 `v1.5.x`。


## 命令速查

在仓库根目录输入 `python scripts/gaokao_platform.py`，后面接下表中的命令和参数。

| 命令和参数 | 用途 |
| --- | --- |
| `expert-audit-export 卷目录 新目录 --round 1`（第二轮传 `2`） | 导出本轮 PDF、默认 200 DPI 图页（可用 `--dpi 300` 提高清晰度）和回执模板 |
| `expert-audit-record 卷目录 --round 1 回执.json`（第二轮传 `2`） | 验证、封存回执，第二轮给出修改范围 |
| `expert-audit-adjudicate 卷目录 仲裁.json` | 登记一次修订，绑定最终学生卷和答案卷 |
| `topic-paper math output/seq --topic 数列 --year-from 2010 --year-to 2026 --preset standard-topic` | 跨年按考纲拼标准专题卷（自动去重、过滤删纲题并印真题出处） |
| `coverage --include-archive` | 输出全国 31 省 × 9 科入库覆盖率与登记缺口审计报表 |
| `research math --include-archive --year 2026` | 按学科、年份或考点查真题 |
| `assemble math output/math-practice --year 2024` | 按卷或按条件拼题，输出学生卷 PDF |
| `train math output/sequence --topic 数列 --limit 5` | 按薄弱知识点抽专项练习 |
| `export-external-review output/mock output/blind` | 导出已生成模拟卷的盲审包，交给另一模型挑错 |
| `run-external-review output/blind output/grok.json --provider xai --model grok-4.7 --dry-run` | 离线校验盲审包隔离性与 xAI `/v1/responses` 请求载荷（配置 `XAI_API_KEY` 后去掉 `--dry-run` 即可执行） |

## 目录看哪里

| 位置 | 用途 |
| --- | --- |
| [AGENTS.md](AGENTS.md) | 供 Grok Build / Codex 等编码 Agent 自动加载的项目规范 |
| [data/papers/](data/papers/) | 核心命题真题库（60 卷 / 1,737 题 JSON 与题图） |
| [data/archive/](data/archive/) | 历史专题归档库（311 卷 / 6,834 题 JSON 与题图，与原创 DNA 隔离） |
| [scripts/gaokao_platform.py](scripts/gaokao_platform.py) | 主命令入口 |
| [skills/gaokao-platform/](skills/gaokao-platform/) | AI 助手的 Skill |
| [docs/TUTORIAL.md](docs/TUTORIAL.md) | 详细用法、模型选择与 19 次实测记录（英文版见 [docs/TUTORIAL.en.md](docs/TUTORIAL.en.md)） |

其余目录和脚本用于内部数据、安检或排版，日常使用不用碰。

仅供个人学习与教研参考，不作高考押题承诺。

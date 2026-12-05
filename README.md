中文 | [English](README.en.md)

# 河南新高考真题库与 AI 命题 Skill

这里收录六门学科共 48 卷、1,297 道结构化试题。AI 可以查真题、拼练习、改编题目或命制原创模拟卷。程序检查考制、评分和排版，分别输出学生卷和答案。

## 仓库和 Skill 怎么配合

仓库放真题和出卷工具。[gaokao-platform](skills/gaokao-platform/SKILL.md) 教 AI 助手怎么查题、出题和检查试卷。装好后，在助手里用中文说你想练什么。

## 真题库

| 学科 | 卷数 | 题数 | 年份范围 |
| --- | ---: | ---: | --- |
| 语文 | 8 | 183 | 2020–2026 |
| 数学 | 23 | 496 | 2020–2026 |
| 英语 | 8 | 456 | 2020–2026 |
| 物理 | 3 | 45 | 2025–2026 |
| 化学 | 3 | 54 | 2025–2026 |
| 生物学 | 3 | 63 | 2025–2026 |
| 合计 | **48** | **1,297** | |

<details>
<summary>查看各科具体收录卷目</summary>

- 语文、英语各含 2020–2026 年新高考Ⅰ卷和 2025 年河南适应性演练。
- 数学包括 2020–2026 年新高考Ⅰ、Ⅱ卷，2020 年旧全国Ⅰ卷和 2021–2023 年全国乙卷的文、理科卷，以及 2022 年浙江卷。
- 物理、化学、生物学各含 2025 年河南适应性演练和 2025–2026 年河南正式选择性考试卷。

</details>

真题以 JSON 保存，另有 240 个题图。缺图或版本争议会逐题标明。导出 2024 年新高考Ⅰ卷数学的可用题（Bash 示例）：

```bash
python scripts/gaokao_platform.py assemble math output/math-2024 \
  --paper-id 2024-cn-math-new-gaokao-1 --limit 100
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
   python3 scripts/install_skill.py
   ```

3. 在 Codex、Claude Code、Gemini CLI 或 Antigravity 中打开项目，说：“请用 gaokao-platform 为我命制一套 2027 年河南新高考物理模拟卷。”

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
| `research math --year 2026` | 按学科、年份或考点查真题 |
| `assemble math output/math-practice --year 2024` | 按卷或按条件拼题，输出学生卷 PDF |
| `train math output/sequence --topic 数列 --limit 5` | 按薄弱知识点抽专项练习 |
| `export-external-review output/mock output/blind` | 导出已生成模拟卷的盲审包，交给另一模型挑错 |

## 目录看哪里

| 位置 | 用途 |
| --- | --- |
| [data/papers/](data/papers/) | 六科真题主库，含 JSON 与题图 |
| [scripts/gaokao_platform.py](scripts/gaokao_platform.py) | 主命令入口 |
| [skills/gaokao-platform/](skills/gaokao-platform/) | AI 助手的 Skill |
| [docs/TUTORIAL.md](docs/TUTORIAL.md) | 详细用法、模型选择与 19 次实测记录 |

其余目录和脚本用于内部数据、安检或排版，日常使用不用碰。

仅供个人学习与教研参考，不作高考押题承诺。

# 模式 A 的回执与仲裁

以下命令均从仓库根目录使用 `python scripts/gaokao_platform.py` 调用。一次任务保留原卷目录、两轮导出包和修订目录。宿主用任务或会话标识区分命题人与审稿人，同一个模型可以承担不同会话。命题候选可登记 `author_identity`。生成时同时记录可用的宿主会话身份，普通终端可回退到当前系统用户。旧卷缺命题身份时从制作记录补入 `creation-record.json` 的 `authored_by`。

## 两轮交接

1. 本地三读取得 `LOCAL_QA_PASSED`，完成学生视角重解和初版答案。数学使用 `math draft-solutions 卷目录 --student-review 核对.json --math-comparison 数学核对.json`。
2. `expert-audit-export 卷目录 新目录1 --round 1`。新建零历史子代理，只交付该目录。核对模板内 `page_sha256`、`prompt_sha256` 与收到的图页和提示词，按页看默认 200 DPI 图（可在该轮首次导出时用 `--dpi` 指定 150–300），保留其独立作答。英语听力先记录题面可见事实。
3. `expert-audit-record 卷目录 --round 1 回执1.json --report 完整报告1.md`。报告可省略。回执的 `paper_version`、`paper_pdf_sha256` 来自模板。填独立身份 `reviewer_identity` 与 `isolated_session: true`。按题号填 `blind_answers`，客观题、压轴及有疑点的题均须覆盖。前五维 `scores` 逐项填 0–10 分和事实依据。每条 `issues` 和三条 `top3_round1` 填题号、严重度、证据、最小改法。
4. `expert-audit-export 卷目录 新目录2 --round 2`。同一专家接收解析图页、第一轮锁定盲解，英语另附朗读稿及图页。保持模板中的第一轮回执和 PDF 哈希。填 `discrepancies`，逐项给出题号、封存的 `blind`、`official`、证据和裁定 `official_wrong`、`question_ambiguous` 或 `blind_oversight`。填 `solution_issues`、第六维 `dimension6_score`，并提出三条不同的 `top3_upgrades`。
5. `expert-audit-record 卷目录 --round 2 回执2.json`。各项使用唯一 ID、1 起算题号、P0–P3、可定位证据和最小改法。每条终版建议注明范围，题面、题图和答案键归 `paper`，解析、答案插图、评分或范文归 `solution_only`。主会话读取精简改稿单。第二轮命令返回的 `p0_items` 汇总两轮 P0，含自动编号的差异项；与 `top3_upgrades` 合起来就是必须逐项裁定的清单。

## 一次修订

- 纯答案修改沿用原学生卷，编辑独立复核或数学对照的副本，执行 `review 卷目录 新核对.json --revise` 或 `math draft-solutions 卷目录 --student-review 核对.json --math-comparison 新数学核对.json --revise`。旧稿保存在 `expert-audit/draft-archive/`。若第二轮原判需改题，但经逐项举证后没有采纳任何题面改动，同时传 `--decisions 仲裁.json`，落盘时使用同一组决定。
- 改题在新目录完成同一卷 ID 的定向修订，限 `rewrite_numbers` 中的题号。用 `board-cycle 新卷目录 新邮箱 --previous 原卷目录` 核对锁定题位。生成修订卷初版答案，仲裁中设置 `revised_folder` 指向新卷。该卷随原卷终审链发布。
- 仲裁始终对原卷执行 `expert-audit-adjudicate 原卷目录 仲裁.json`。第二轮标准答案错误或题面歧义形成的分歧，按差异数组从 1 编号为 `discrepancy-1` 等 P0 项。完整覆盖两轮 P0 和三项终版建议。低优先级延期只适用于 P2、P3。扣除有硬证据驳回的项后，Top 3 至少采纳两条，有效条目不足两条时全部采纳。

以下为一份三项均属解析的仲裁示例，`round2_sha256` 使用第二轮登记命令返回的 `sha256`，即宿主封存的 `原卷/expert-audit/round2-receipt.json` 的文件哈希。

```json
{
  "round2_sha256": "<第二轮回执文件 SHA-256>",
  "revision_round": 1,
  "decisions": [
    {"id":"u1","status":"accepted","evidence":"原评分只列能量法","location":"第14题评分第2步","result":"补入动量法等价给分"},
    {"id":"u2","status":"accepted","evidence":"原文跳过边界代入","location":"第15题解析末段","result":"补入临界值与适用区间"},
    {"id":"u3","status":"deferred_low_priority","evidence":"P3，现有两个符号在首段均已定义"}
  ]
}
```

数值、数学、公式和守恒分歧用 `disputed_with_code`，填 `domain`（math、numeric、formula 或 conservation）、具体证据、`expression` 和实际 `output`。例如 `Rational(3,4)*8` 的输出是 `6`。核验器支持有界四则运算、幂、平方根、有理数和简单符号化简。图件、刻度、结构图或版式用 `disputed_with_visual`，填 `domain`（figure、scale、structure 或 layout）、`artifact`、送审 PDF 哈希 `sha256`、1 起算页码、左下为原点的 PDF 点坐标 `bbox: [x0,y0,x1,y1]` 和该局部实际观察 `observation`。

签名由宿主保管。默认密钥在当前用户的 `.gaokao/expert-audit.key`，迁移或测试时可用 `GAOKAO_AUDIT_KEY` 指向同一受控密钥。导出包不含密钥。签名绑定所登记的回执，隔离会话、专业判断与逐页核查仍由宿主和审稿人完成。

数学的终版逐页复核保存为 `visual-check.json`，写入 `paper_version`、`reviewer`，以及 `artifacts.paper` 与 `artifacts.solutions` 的 `sha256`、逐页观察数组 `pages`。

最后阅读 `expert-audit/audit-summary.md`，逐页视觉签核，再运行对应学科的 `publish`。已进入终审的卷须在出版记录中保留 `expert_audit_sha256`。

# 历年真题归档

`math/` 按原卷保存正文和答案。每卷的 `source` 固定 TeX 与对照 PDF 的提交、文件路径、Git blob SHA 和 SHA-256。题目以 `position` 记录 TeX 原题及答案行号；可由中文片段唯一定位的题目另有对照 PDF 页码。页码只用于定位。答案和解析沿用上游第三方版本。索引摘要见 [按年份及卷系统计](math-summary.json)。

数学转录与题图来自 DxAThing and contributors，项目创作部分及本目录对其所作的结构化、图像裁切和标签改编采用 CC BY-SA 4.0。deekur 提供 CC BY 4.0 对照资料。底层试题和第三方内容按各自权利声明使用。[TeX 汇编及声明](https://github.com/DxAThing/Gaokao-Math-Problems-Compilation/blob/eb6a0f156948155093f0cc2e5344e03bbb764856/LICENSE) · [对照库及声明](https://github.com/deekur/gaokaomath/blob/341e6daed9739013a0abe144ceaa0ffcd5f0ead3/LICENSE) · [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

## 复现与组卷

2010–2014 年有 9 份大纲卷的 TeX 将末题单列为“选考题”。对应 PDF 将第 17–22 题连续编在“三、解答题”，全卷也没有其他可选题。归档采用 PDF 的题型，并在该题的 `section_review` 同时保留两处栏目名称。

检出上述两个固定提交后，运行 `python scripts/import_math_archive.py <TeX库> <PDF库>`。导入器核对 Git 对象，排除核心层已收录的卷，提取题目所用的 PNG 并按内容哈希存储。原卷的共用题号及选做后缀保存在 `original_number`。原始分值未刊载时保留空值，组卷器在清单里单列练习分值。缺必要题图、缺答或不能可靠呈现的题目保留原卷定位并退出可练习池。

```sh
python scripts/gaokao_platform.py topic-paper math work/sequence --topic 数列 --year-from 2010 --year-to 2026 --mix single_choice:6,multiple_choice:2,fill_in:2,constructed_response:3
python scripts/gaokao_platform.py index work/archive.sqlite
python scripts/gaokao_platform.py train math work/sequence-indexed --index work/archive.sqlite --topic 数列 --preset standard-topic
```

`research` 和 `coverage` 接受 `--include-archive`。SQLite 默认收录两个库，`--no-include-archive` 可建立核心层索引。更新原卷后请重建快照。专题卷的筛除、去重明细以年份、地区、卷系和专题限定后的候选集为统计范围。文理重复按题目出现次数统计。作答区测量和题卡合一版学生卷一同输出。

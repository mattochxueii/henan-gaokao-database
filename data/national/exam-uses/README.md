# 全国年度用卷实证扩展目录（`data/national/exam-uses/`）

本目录用于在不改动 `data/national/multisubject/catalog.json` 原有记录的前提下，按学科或省份扩展登记经核验的全国 31 省 × 9 科年度用卷实证。

## 文件格式（`*.json`）

每个 `*.json` 文件须满足 `"version": 1`，并包含 `exam_uses` 数组（可附可选 `entities` 字典登记 `Source` / `KnowledgePoint` / `Paper`）：

```json
{
  "version": 1,
  "entities": {
    "Source": []
  },
  "exam_uses": [
    {
      "subject": "geography",
      "year": 2026,
      "paper_id": "2026-cn-sd-geography-selective",
      "series_id": "cn-sd-geography-selective",
      "region": "山东",
      "exam_system_id": "new-3+3",
      "authoring_body": "山东省统一命题",
      "status": "historical_selective",
      "points": 100,
      "minutes": 90,
      "evidence": ["source-id"],
      "structure": {
        "sections": [
          {"kind": "single_choice", "count": 15, "points": 45},
          {"kind": "constructed_response", "count": 4, "points": 55}
        ],
        "source_details": []
      }
    }
  ]
}
```

## 规范要求

1. **三种考制**：`exam_system_id` 仅允许 `new-3+1+2`、`new-3+3`（京/津/沪/浙/鲁/琼）、`legacy-3+x`。
2. **一卷多省联考**：联考卷使用 `"regions": ["省1", "省2", ...]`，卷系命名遵循 `cn-joint-<slug>-<subject>-selective`；独立省卷遵循 `cn-<code2>-<subject>-selective`。
3. **唯一键冲突检测**：合并加载 `catalog.json` 与本目录全部 `*.json` 时，按 `(subject, year, region, paper_id)` 执行唯一性校验，发现重复或冲突即拒绝加载。
4. **实证底线**：严禁写入未经核验的假用卷记录或从考制推断卷型。

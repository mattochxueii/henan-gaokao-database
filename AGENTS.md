# Repository Guidelines for Coding Agents

This repository (`henan-gaokao-database`) is a structured Chinese Gaokao past-paper corpus (31 provinces × 9 subjects; 371 papers / 8,571 questions on `main`) paired with deterministic Python QA gates, vector-verified PDF typesetting, an Agent Skill (`skills/gaokao-platform/SKILL.md`), and cross-model blind-review workflows.

Compatible with **Grok Build**, **Codex**, **Claude Code**, **Gemini CLI**, and **Antigravity**.

## Quick Orientation

- **Core authoring corpus:** `data/papers/` (60 papers / 1,737 questions). `authoring-context` and `dna` read **only** this pool so legacy exam formats never leak into modern mock-exam authoring.
- **Historical assembly archive:** `data/archive/` (311 papers / 6,834 questions). Used only by `research --include-archive`, `topic-paper`, `assemble`, and `train`.
- **Unified CLI entry point:** `python scripts/gaokao_platform.py <command> ...`
- **Official Agent Skill:** `skills/gaokao-platform/SKILL.md`
  - Install for **Grok Build**: `python scripts/install_skill.py --host grok` (writes `.grok/skills/gaokao-platform`; Grok Build also discovers `.agents/skills/gaokao-platform` natively).
  - Install for **Codex** / default: `python scripts/install_skill.py` (writes `.agents/skills/gaokao-platform`).
  - Install for **Claude Code** / **Gemini CLI**: `python scripts/install_skill.py --host claude` or `--host gemini`.

## Essential Commands

```bash
# Run the full regression suite
python -m unittest discover -s tests -v

# Check release hygiene (secrets, private filenames, local absolute paths)
python scripts/check_release_hygiene.py

# Inspect 31-province x 9-subject corpus coverage
python scripts/gaokao_platform.py coverage --include-archive

# Assemble a cross-year topic workbook (zero LLM quota)
python scripts/gaokao_platform.py topic-paper math output/math-sequences \
  --topic 数列 --year-from 2010 --year-to 2026 --preset standard-topic

# Dry-run an automated xAI / Grok external blind review (zero API spend)
python scripts/gaokao_platform.py run-external-review output/blind output/grok-findings.json \
  --provider xai --model grok-4.7 --dry-run
```

## Non-Negotiable Workflow Rules

1. **Always read `skills/gaokao-platform/SKILL.md` first** before authoring or reviewing exam papers.
2. **Never shortcut original exam authoring:**
   - Do not substitute `assemble`, `train`, or legacy `template` fallback mode when asked for an original mock exam.
   - Follow `authoring-context -> simulate -> exam-qa + board-cycle -> review / draft-solutions -> quality-audit -> page-by-page visual check -> publish` in order, one subject per run.
   - Do not bypass deterministic QA gates or hand-write standalone LaTeX/Word papers outside the repo pipeline.
3. **Preserve blind-review isolation:**
   - Local `board-cycle`, offline `export-external-review`, API `run-external-review`, and Mode A `expert-audit-export --round 1` must never expose draft solutions, answer keys, or authoring notes to the blind reviewer.
4. **Keep repository hygiene green:**
   - Never commit API keys, `.key` / `.env` files, or local machine absolute paths.
   - Keep `requirements.txt` minimal; prefer Python standard library (`urllib`, `json`, `sqlite3`, etc.) for transport and CLI glue.
   - Re-run `python -m unittest discover -s tests -v` and `python scripts/check_release_hygiene.py` before finishing changes.

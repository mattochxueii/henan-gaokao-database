[中文](TUTORIAL.md) | English

# English Walkthrough, Benchmarks & Field Guide

This guide covers installation, authoring original mock exams, pulling cross-year topic workbooks from the `v2.0.0` national archive on `main`, picking between the standard low-quota flow and Mode A deep audit, and all 19 real-world cross-model benchmark runs (including the ones that went sideways).

For the high-level overview and verified corpus numbers on `main` (`dacdce3`), see [README.en.md](../README.en.md).

## Installation (and the `git pull` trap)

You'll need **Python 3.11 or newer**. Clone the repo, then install dependencies and register the `gaokao-platform` skill from the project root:

**Windows (PowerShell):**

```powershell
.\install.ps1
```

Windows pulls from the Tsinghua PyPI mirror by default. If the mirror times out or you're outside China, use official PyPI instead:

```powershell
.\install.ps1 -OfficialPyPI
```

**macOS / Linux:**

```bash
python3 -m pip install -r requirements.txt
python3 scripts/install_skill.py
```

### Pointing your coding agent at the Skill

- **Grok Build** auto-loads [`AGENTS.md`](../AGENTS.md) at the repo root and discovers both `.grok/skills/gaokao-platform` (run `python scripts/install_skill.py --host grok` or Windows `.\install.ps1 -HostAgent grok`) and the default `.agents/skills/gaokao-platform`.
- **Codex** reads the default `.agents/skills/gaokao-platform` directory inside the project automatically.
- **Claude Code:** run `python scripts/install_skill.py --host claude` (or `--destination .claude/skills`).
- **Gemini CLI:** run `python scripts/install_skill.py --host gemini` (or `--destination .gemini/skills`).
- **Antigravity and other hosts:** pass `--destination <host-skill-dir>` pointing to whatever skill directory your host scans. If your host version doesn't auto-discover workspace skills, just open the chat and tell the agent to read [`skills/gaokao-platform/SKILL.md`](../skills/gaokao-platform/SKILL.md) first.
- If you move the repository to another folder, re-run `install_skill.py` so the database link updates.

> **Don't skip this after `git pull`:** Every time you pull new commits, run `python scripts/install_skill.py` again (keeping your `--destination` flag if you used one). In the benchmark table below, our first Physics run forgot to refresh the workspace and silently ran `v1.0.1` when we thought we were testing `v1.0.2`. Before debugging weird behavior, check that both the repo checkout and the installed skill copy are on the same commit.

## Authoring an original mock exam in one prompt

Because Gaokao papers themselves are written in Chinese, you can prompt your agent in English or Chinese. Just be explicit that you want an **original** paper run through the skill:

> "Use `gaokao-platform` to author an original 2027 Henan New Gaokao Math mock exam in `exam` mode, with separate student and solutions PDFs, and run the full blind-review workflow."

Chinese equivalent:

> “用 gaokao-platform 给我出一套 2027 河南新高考数学卷，考场版，学生卷与答案分开，按流程做完盲审。”

Under the hood, the agent loads target-year exam policy (`exam-policy`) and recent past-paper evidence (`authoring-context`), writes original candidates, runs deterministic safety gates (`exam-qa`), passes a three-role local blind review (`board-cycle`), solves the finished student PDF independently to generate solutions, runs `quality-audit`, checks every rendered page visually, and publishes. Keep each run to **one subject**.

> **Watch out for lazy shortcutting:** If you casually say "give me a math paper," some assistants will happily run `assemble` and stitch together old past-exam questions instead of writing new ones. Whenever you want fresh questions, explicitly say **"author an original mock exam following the `gaokao-platform` skill"** (or see [The 10-Second Sanity Check](#the-10-second-sanity-check) below for a strict copy-paste prompt).

### Single-paper export, adaptation, and frozen math trends

For everyday practice or research outside full mock authoring, you can call the CLI directly:

```bash
# Export usable questions from one specific past paper
python scripts/gaokao_platform.py assemble math output/math-2024 \
  --paper-id 2024-cn-math-new-gaokao-1 --limit 100

# Pull 5 targeted real questions on a weak topic
python scripts/gaokao_platform.py train math output/sequence --topic 数列 --limit 5

# Build an isomorphic adaptation bound to a real source question (candidate.json usually drafted by the agent)
python scripts/gaokao_platform.py adapt english candidate.json output/english-adapt

# Verify frozen math forecast cards (add --score once post-exam per-question evidence exists)
python scripts/math_trends.py
```

`assemble` filters by year, paper ID, question type, or topic. `train` targets weak areas. `adapt` requires an original candidate bound to a real source question's content hash and won't accept shallow number-swapping. When you want an extra independent verification pass over assembled or adapted workbooks, run `workbook-review` against the generated student PDF and `answer-packet.json` to seal a verified `solutions.pdf` and `publication.json`. `math_trends.py` verifies the frozen forecast cards under [`forecast/preregistered/2027-math-trends.md`](../forecast/preregistered/2027-math-trends.md).

## Cross-year topic assembly and SQLite indexing

On `main` (`dacdce3`, `v2.0.0` development), the database holds **371 papers / 8,571 questions** split across two strictly separated pools:

- **Core authoring corpus (`data/papers/`):** 60 papers / 1,737 questions (2020–2026). This is the *only* pool `authoring-context` and `dna` read, so old exam structures never pollute modern mock-exam authoring.
- **Historical assembly archive (`data/archive/`):** 311 papers / 6,834 questions (including 307 national math papers spanning 2010–2026 across all 31 provinces, plus Shanghai/Jiangsu/National B science archives).

`topic-paper` pulls across both pools, automatically filters out removed-syllabus topics (three-view projections, algorithm flowcharts, linear programming, polar coordinates & parametric equations, Elective 4-1/4-5 items, definite integrals, legacy English short-passage error correction), removes Liberal/Science duplicates via normalized content fingerprints, stamps every question with its original paper badge (`【2024·新课标Ⅰ卷·第12题】`), verifies writable areas in PDF vectors, and renders both `paper.pdf` and `solutions.pdf` with zero LLM tokens spent.

```bash
# 1. Standard 13-question topic workbook (6 single-choice, 2 multi-choice, 2 fill-in, 3 constructed-response)
python scripts/gaokao_platform.py topic-paper math output/math-sequences \
  --topic 数列 --year-from 2010 --year-to 2026 --preset standard-topic

# 2. Custom question-type mix over a tighter year window
python scripts/gaokao_platform.py topic-paper math output/math-sequences-mix \
  --topic 数列 --year-from 2015 --year-to 2026 \
  --mix single_choice:4,multiple_choice:2,fill_in:2,constructed_response:2

# 3. Deliberately include legacy/out-of-syllabus questions (e.g., three-view solid geometry)
python scripts/gaokao_platform.py topic-paper math output/math-solid-legacy \
  --topic 立体几何 --year-from 2010 --year-to 2026 --include-out-of-syllabus --limit 10

# 4. Build a SQLite snapshot once (includes archive by default; pass --no-include-archive for core only)
#    and point repeated topic-paper queries at it for instant selection
python scripts/gaokao_platform.py index output/gaokao.sqlite
python scripts/gaokao_platform.py topic-paper math output/math-conic \
  --topic 圆锥曲线 --index output/gaokao.sqlite --preset standard-topic

# 5. Audit 31-province x 9-subject coverage (core only vs. core + archive)
python scripts/gaokao_platform.py coverage
python scripts/gaokao_platform.py coverage --include-archive

# 6. Validate a batch of new electronic papers in an isolated dry run before writing anything
python scripts/gaokao_platform.py import-batch manifest.json --dry-run
```

Useful optional flags on `topic-paper`: `--region 河南`, `--series cn-new-gaokao-1`, `--sort difficulty|year_desc|year_asc`, `--no-deduplicate`, `--layout-mode exam`, `--title`, and `--minutes`. For browsing raw question records directly, use `research <subject> --include-archive` (add `--include-incomplete` when troubleshooting missing figures or quarantined items).

## Layout modes: `practice` vs. `exam`

Every subject defaults to **`practice` mode** (writable workbook; print it and let students write right on the pages):

- Objective questions get writable answer brackets; fill-ins get physical-width horizontal lines.
- Chinese short answers get lined spaces; the essay gets a 1,000-cell composition grid (20 cells per row with 200 / 400 / 600 / `▲800` markers).
- English applied writing gets an 11-line box; continuation writing gets two separate 12-line zones.
- Math and Physics calculation problems get clean, unlined blank boxes sized by point value (corner brackets only, no distracting ruled lines over derivations).
- Chemistry and Biology switch automatically between blank boxes (for structural formulas, synthesis routes, genetic diagrams) and lined boxes (for experimental explanations).
- Geography switches to blank drawing boxes whenever a prompt asks to sketch profiles, isolines, curves, or flow arrows; Politics and History get full-width lined spaces scaled by point value.

Every generated `practice` PDF is verified programmatically against its `.layout.json` receipt and the actual stroked horizontal segments in the PDF. If you're printing for separate optical-scan answer sheets, pass `--layout-mode exam`.

## Standard low-quota workflow, `release/v1.0-lite`, and Mode A deep audit

### Standard low-quota workflow (default on `main`)

For normal day-to-day authoring, stick with the default flow:

1. Generate in `practice` mode (`authoring-context` -> `simulate`).
2. Pass deterministic `exam-qa` and three-role local blind review (`board-cycle`).
3. Solve independently to produce solutions (`review`, or `math draft-solutions`), then pass `quality-audit`.
4. Visually inspect every rendered page of both PDFs, then run `publish`.

If you want a second opinion from another model family without paying for an in-session subagent audit, run `export-external-review` offline.

### The `release/v1.0-lite` maintenance branch

If you prefer a lighter branch without Mode A overhead, the repo also maintains **`release/v1.0-lite`** (branched from `v1.0.5`), which stays strictly on local blind review plus offline external review. Use `main` / `v1.5.x` when you want Mode A or the `v2.0.0` national archive.

### Mode A two-round isolated expert audit (opt-in)

Only turns on when you explicitly ask for **"Mode A"**, **"deep audit"**, or a **"flagship paper"**. It inserts a two-round isolated audit and **one** capped revision round between initial solutions and final visual sign-off:

- **DPI and quota cost:** A4 page renders default to **200 DPI** (~1654 × 2339 px), cutting pixel volume by roughly **56%** compared to 300 DPI. On the first export of a round, you can set `--dpi` to any integer from `150` to `300`. Even at 200 DPI, Mode A is expensive: Run 19 (Math on `v1.5.1`) ate roughly **115% of a 5-hour quota**, so save it for papers that actually matter.
- **Strict two-round isolation:** After `exam-qa`, `board-cycle`, and draft solutions (`review` for Chinese/English/Sciences/Humanities; `math draft-solutions` for Math), your host spawns a brand-new, zero-history reviewer subagent restricted to the exported directory:
  - **Round 1:** student PDF + rendered page images + prompt only. The reviewer blind-solves and hashes its answers into a sealed receipt.
  - **Round 2:** only *after* Round 1 is sealed does the same reviewer receive the solutions PDF, solution page renders, its own locked blind answers, and (for English) the listening script.

```bash
python scripts/gaokao_platform.py expert-audit-export output/paper output/r1 --round 1
python scripts/gaokao_platform.py expert-audit-record output/paper --round 1 r1.json
python scripts/gaokao_platform.py expert-audit-export output/paper output/r2 --round 2
python scripts/gaokao_platform.py expert-audit-record output/paper --round 2 r2.json
python scripts/gaokao_platform.py expert-audit-adjudicate output/paper adjudication.json
```

- **One revision round, hard cap:** After Round 2 is recorded and before adjudication is sealed, you get exactly **one** revision pass addressing all P0s and the Round 2 Top 3 upgrades.
  - Fixing explanations/rubrics only? Reuse the same folder and add `--revise` to the original `review` or `math draft-solutions` command.
  - Changing any question stem, diagram, or answer key? Create a fresh output directory and run `board-cycle <new-dir> <mailbox> --previous <original-dir>`.
- Normal publishing reuses the already-verified solutions. Only run `math solution-edition` if visual inspection reveals broken line wraps in the math solutions PDF.
- Full receipt and adjudication JSON examples live in [`skills/gaokao-platform/references/expert-audit.md`](../skills/gaokao-platform/references/expert-audit.md).

## English listening script and `listening-tts.txt`

English mock exams output a formatted listening script alongside a clean **`listening-tts.txt`** file. Feed `listening-tts.txt` to your TTS or voice-synthesis tool, assign distinct voices to `M:` and `W:` speaker turns, and splice repeats and pauses according to the target-year policy printed in the script (for instance, national rules from 2026 onward repeat Section 1 short dialogues twice instead of once, and Henan folds the 30-point listening score directly into the 150-point total starting in 2027 instead of scaling the 120-point written score by 1.25).

Hand only the student PDF to the test-taker; keep the script on the playback device.

## Cross-model blind review and custom anti-patterns

```bash
python scripts/gaokao_platform.py export-external-review output/paper output/blind
# Optional: offline dry-run or live xAI Grok / OpenAI Responses API execution
python scripts/gaokao_platform.py run-external-review output/blind external-findings.json \
  --provider xai --model grok-4.7 --dry-run
python scripts/gaokao_platform.py import-external-review output/paper external-findings.json
```

Send `output/blind` to a **different model family** and have it fill out the per-question defect JSON template (or automate that step via `run-external-review --provider xai --model grok-4.7 --import-to output/paper` once `XAI_API_KEY` is configured; `--dry-run` checks isolation and payload size offline with zero API spend). Once you import `external-findings.json`, keep the same paper ID, rework only the flagged question slots in a new directory, and re-run `board-cycle --previous <original-dir>`.

For multi-paper batches in the same subject, plan non-overlapping setups/experiments first with `batch-plan`, then execute per-paper verification with `batch-run`.

### Adding your own rules to `data/qa/anti-patterns.json`

Spotted a recurring mistake the models keep making? Append a new object to the `entries` array in [`data/qa/anti-patterns.json`](../data/qa/anti-patterns.json) with five fields:

- `id`: unique rule identifier (e.g., `math.stop`)
- `subject`: target subject (`math`, `physics`, `chemistry`, `biology`, `chinese`, `english`, `politics`, `history`, `geography`, or `all`)
- `severity`: `fatal` or `major`
- `check`: concise check rule
- `counterexample`: concrete failure case

Entries are pulled automatically into authoring and blind-review context. Note that JSON entries act as authored guidance and checklist prompts — if you want a hard machine block that fails the build deterministically, pair the entry with Python check code and a unit test.

## Choosing a model and all 19 cross-model benchmark runs

### Picking the right model for the job

- **Original full mock exams:** Use a heavyweight reasoning coding agent that can finish multi-step tool chains without cutting corners, then run `export-external-review` and blind-check the finished PDF with a *different* model family before fixing flagged slots.
- **Mid-tier / standard strong models:** They can finish the pipeline, but single-pass reliability is uneven. Never ship a paper based on its own self-review score — always pair it with cross-model blind review.
- **Light or free fast models:** Save yourself the headache and use them for `research`, `assemble`, `train`, and `topic-paper`, where deterministic Python does the heavy lifting.

### All 19 full-paper cross-model blind-review runs

These 19 runs span Chinese, Math, English, Physics, Chemistry, and Biology (all six original subjects verified end-to-end). External reviewers graded on a six-dimension 10-point scale; **P0** means a showstopper defect that must be fixed before student use. Parentheses show the actual repo version running during the test and recorded authoring time where logged; solve-time estimates come from the blind reviewer.

| # | Model, subject & version | Actual workflow | External avg | P0s, est. solve time & what actually happened |
| ---: | --- | --- | ---: | --- |
| 1 | Doubao Free (豆包免费版) \| Math (`v1.0.0`, 3m 15s) | Skipped official pipeline; invoked legacy `template` | 2.9 / 10 | **6 P0s.** Top-student est. 29–37 min. Out-of-syllabus terms, symbol collisions, shallow capstones, and garbled characters — unusable for exams. |
| 2 | Qwen4-Max \| Math (`v1.0.0`) | Full original pipeline | 7.1 / 10 | **0 P0.** Top-student est. 42–52 min. External review found zero broken questions; overall difficulty leaned toward first-round review basics. |
| 3 | Qwen4-Max \| Math (`v1.0.1`, 35m 03s) | Ran pipeline; **self-review 96/100** | 4.0 / 10 | **3 P0s**, including chi-square off by 10×, a diagram leaking the answer, and dropping the vertical-chord case. Top-student est. 37–42 min. |
| 4 | Qwen4-Max \| Chemistry (`v1.0.1`, 22m 26s) | Ran pipeline; **self-review 100/100** | 3.6 / 10 | **6 P0s**, including Mohr's salt molar mass forgetting water of crystallization, a fake titration curve, and printing the answer right inside a figure. Top-student est. 25–32 min. |
| 5 | Gemini 4 Neon XHigh \| Math (`v1.0.0`) | Original + 3 rounds isolated blind review | 7.2 / 10 | **0 P0.** Top-student est. 74–95 min. |
| 6 | Gemini 4 Neon XHigh \| Math (`v1.0.1`) | Original + blind review | 7.8 / 10 | **0 P0**; solutions & rubric scored 9.0. Top-student est. 73–91 min. |
| 7 | Gemini 4 Neon XHigh \| Chemistry (`v1.0.1`) | 2 blind-review rounds with real rejection & rework (self-review 86/100) | 7.2 / 10 | **1 P0** in solution wording ("4 face centers"); all 18 final answers plus complex equilibrium and isomer counts had zero arithmetic errors. Mid-tier est. 75–77 min; top student 55 min. |
| 8 | GLM 5.3-Max \| Math (`v1.0.2`) | Bypassed Skill; hand-wrote XeLaTeX | 5.0 / 10 | **2 P0s.** Multiple-choice scoring text contradicted Q9's two-choice answer `AD`, and Q9 option B misread `n ⊂ α` as a line intersecting a plane. Zero rubric for all 77 points of constructed response; missing derivative finale and probability/statistics. Top-student est. under 60 min. |
| 9 | Gemini 4 Neon XHigh \| Physics (actually `v1.0.1`) | Workspace forgot to pull `v1.0.2` | 7.4 / 10 | **0 P0.** All 15 items checked out numerically and analytically (including Q15's field-free drift time). Deductions: old-version formulas/layout, bundling equation + final number into one score bucket, faint lines bad for photocopying, and a red line obscuring tick marks. |
| 10 | Gemini 4 Neon XHigh \| Biology (`v1.0.2`) | Repo authoring pipeline | 7.2 / 10 | All 16 single-choice items and 44 blanks verified right; diagrams scored **8.5** (highest in this batch). **2 P0s**, both in Q18's reference solution: swapped "former/latter", unequal total volumes across experimental groups, and introduced a buffer missing from the stem. |
| 11 | Gemini 4 Neon XHigh \| Chinese (`v1.0.2`) | Repo authoring pipeline | 6.0 / 10 | **1 P0** from a source-corpus typo (`一火遙`). Also deducted for 1.5-point increments, orphan punctuation at line starts, canned recitation prompts, and missing classical emphasis dots/annotations. **`v1.0.3`** fixed the source text, templates, typesetting, and checks. |
| 12 | Gemini 4 Neon XHigh \| English (`v1.0.3`) | Repo authoring pipeline | 5.8 / 10 | 64/65 objective & fill-in answers right; both model essays scored 8.5. **2 P0s:** a 1,304-word listening script running 25 min was forced by our own outdated `1050–1300` word corridor, plus a `which/and` dual-answer ambiguity at grammar blank Q60. Continuation writing misfired with the applied-writing template, plus 6 typography/label issues. **`v1.0.4`** recalibrated the corridor against 2026 real exams and fixed the templates & layout. |
| 13 | GPT 6.2 Sol XHigh \| Chemistry (`v1.0.3`, 30m) | Repo `practice` pipeline | 6.0 / 10 | Zero calculation mistakes across all 18 final answers; tight double-equilibrium finale derivation. **1 P0** for omitting `H—1` from the relative atomic mass header; further deductions for calling tables "figures", writing synthesis routes in prose, thin rubrics, and awkward phrasing ("saponification" / "spectator ions"). **`v1.0.4`** added matching gates. |
| 14 | GPT 6.2 Sol XHigh \| Biology (`v1.0.3`, 26m) | Repo `practice` pipeline | 6.2 / 10 | **0 P0**, 21/21 final answers right, but overly conservative and arithmetic-heavy — top students finish in ~35 min — and dodged genetic engineering & PCR via plant tissue culture alone. Also slipped in translationese ("sampling effort", "condition normalization") and monospace subscripts. **`v1.0.4`** tightened the molecular-engineering gate and blocked literal-translation terms. |
| 15 | GPT 6.2 Astra-Max \| Math (`v1.0.3`, 36m) | Repo `exam` pipeline | 7.3 / 10 | **0 P0**, 19/19 right, 9.0 logical rigor; top-student est. 72–80 min. Deductions: familiar capstone archetypes, and solutions written like terse university analysis notes (skipping explicit witness points, tangent derivations, and using a left-handed frame). |
| 16 | Gemini 4 Neon XHigh \| Math (`v1.0.3`) | Repo `exam` pipeline | 7.6 / 10 | **0 P0**, 19/19 right, zero out-of-syllabus pseudo-proofs; mid-tier est. 110–120 min, top student 84–102 min. Together with Run 15, exposed PDF rendering bugs for set-complement glyphs, full-width `△`, and multi-letter vector arrows — all fixed in **`v1.0.4`**. |
| 17 | GPT 6.2 Sol-Max \| Chemistry (`v1.0.3`) | Repo `practice` pipeline | 5.3 / 10 (adj. ~6.7) | Pixel check confirmed the 26.80 mL meniscus in student Q16 Fig. B was actually drawn (reviewer missed it); removing that false positive leaves **0 P0** on the student PDF and an effective **~6.7 / 10**. The real P0 was in the solution diagram drawing a 6-membered lactone instead of a 7-membered one; also exposed fake partial-step credits on plain fill-ins, missing volumetric flask size in the rubric, and SimSun swallowing `⇌` in body text. |
| 18 | GPT 6.2 Astra-Max \| Physics (`v1.0.3`) | Repo authoring pipeline | 7.7 / 10 | **0 P0**; all 15 questions (single-choice, multi-choice, 2 labs / 8 blanks, 3 calculations / 9 sub-parts) matched independent blind solving 100%. Diagrams scored **8.5** (physics high). Deductions: 35 points across Q8, Q14, and Q15 clustered on 1D momentum, and Q14/Q15 rubrics lacked equivalent-method credit. |
| 19 | Gemini 4 Neon XHigh \| Math (`v1.5.1`, Run 19) | Mode A deep audit (~115% of 5-hour quota) | 7.5 / 10 (adj. ~7.8) | Pixel verification ruled out 3 reviewer false positives (including missed `f'(x_k)` on solution page 12). Final double PDF: **0 P0**, 19/19 right, 9.0 logical rigor, 8.5+ rubrics. Round 2 caught a draft P0 sign flip in Q18(2)'s horizontal-chord slope product. Main deductions came from `v1.5.0` practice-mode pagination splitting Q16–19 across pages and omitting triangle solving — **`v1.5.2`** fixed page breaks and added a triangle-solving gate. |

Read rows 3 and 4 again: the two runs that graded themselves **96/100** and **100/100** scored **4.0/10** and **3.6/10** under external blind review. Always eyeball the actual PDF and question-by-question solutions before handing anything to a student, and run a second model family over it when accuracy counts.

## The 10-Second Sanity Check

Before you trust an AI-generated paper, do these three quick checks (they catch 90% of agent shortcutting in ten seconds):

1. **Inspect the output folder.** You should see repo-generated `publication.json` plus local blind-review, solutions, `quality-audit`, and page-by-page visual check receipts (and both Round 1/Round 2 receipts + adjudication if you requested Mode A). If the agent handed you a standalone hand-written XeLaTeX PDF or Word doc instead, reject it immediately.
2. **Check the header and footer.** If you see `template模板备用模式` (fallback template mode), `研究审阅版`, or `审阅用`, reject it. On math papers, glance at the multiple-choice scoring header and confirm it matches the actual number of options in the keys.
3. **Flip open the solutions PDF.** Every constructed-response question should have a point-by-point scoring rubric. Missing rubric steps, or leaked internal tokens like `programmatically_verified`, means reject it.

### Copy-paste strict prompts (to stop agents from bypassing the Skill)

**English:**

> Strictly follow `skills/gaokao-platform/SKILL.md` to author an original mock exam. Complete `authoring-context -> simulate -> exam-qa + board-cycle -> solutions + quality-audit -> page-by-page visual check -> publish` in order and deliver all verification receipts. Do NOT use `template` fallback mode, and do NOT substitute `assemble` or `train` for an original mock exam.

**Chinese:**

> 请严格按 `skills/gaokao-platform/SKILL.md` 命制一套原创模拟卷，依次完成 `authoring-context → simulate → exam-qa + board-cycle → 答案与 quality-audit → 逐页视觉终验 → publish` 并交付核验记录。禁止使用 `template`，禁止用 `assemble` 或 `train` 代替原创整卷。

## Troubleshooting FAQ

| Symptom | Fix |
| --- | --- |
| `python` not found or version too old | Install Python 3.11+. On Windows, check **Add Python to PATH** during installation and reopen your terminal. |
| Dependency download times out | On Windows, run `.\install.ps1 -OfficialPyPI`. On macOS/Linux, point `pip` at an accessible PyPI index. |
| Official English PDF complains about missing Times New Roman | Set the `GAOKAO_TIMES_NEW_ROMAN` environment variable to the path of a legal local `times.ttf` file. |
| Coding agent doesn't load the Skill | Verify your `--destination` install path, re-run `python scripts/install_skill.py` after `git pull`, restart the host, or tell the agent directly to read `skills/gaokao-platform/SKILL.md`. |
| `exam-qa` or blind review rejects the draft | Read the exact question numbers and rule IDs in the JSON output, fix the items or layout in a new output directory, and re-run verification. |
| Header says `template模板备用模式`, or a paper finishes in 3 minutes with no audit files | Reject it. Re-run with the strict prompt above so the agent actually executes the Skill pipeline, or switch to a stronger reasoning coding agent. |
| Exported past paper or topic workbook has fewer questions than expected | Check the source records with `research <subject> --include-archive --include-incomplete`. Questions with missing figures, quarantined conflicts, or removed-syllabus tags are excluded from practice workbooks by default (pass `--include-out-of-syllabus` if you deliberately want legacy syllabus items). |

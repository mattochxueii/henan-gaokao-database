[中文](README.md) | English

# Chinese Gaokao Past-Paper Database & AI Exam-Authoring Skill

A structured Chinese Gaokao past-paper corpus paired with deterministic Python QA gates, print-ready PDF typesetting, and an Agent Skill ([`gaokao-platform`](skills/gaokao-platform/SKILL.md)) for building cross-year topic workbooks or authoring original mock exams.

## What this actually is and why I built it

If you didn't grow up in China, quick context: the **Gaokao** is China's high-stakes national college entrance exam. Across 31 provinces and 9 subjects, it runs under multiple regional exam systems (`3+1+2`, `3+3`, and legacy tracks) with strict provincial scoring rules, multi-part technical diagrams, tight syllabus boundaries, and very specific print-shop formatting conventions.

If you open a frontier LLM and ask it to "write a 2027 Henan Gaokao physics or math mock exam," the first draft looks convincing from across the room. Then you actually sit down and work through the problems:

- A chi-square statistic is off by a factor of 10.
- The molar mass of Mohr's salt drops its six molecules of water of crystallization.
- A chemistry titration curve is fake, or the answer is literally printed inside the diagram.
- A 2027 mock paper pastes 2023 multiple-choice scoring instructions into the header.

The nastiest part isn't that models make those mistakes — it's that they can't see their own. Across our benchmark runs, two papers that graded themselves **96/100** and **100/100** in self-review cratered to **4.0/10** and **3.6/10** the moment we handed the exact same PDFs to a different model family for blind review.

That gap is why this repository exists. Instead of asking a model to wing a whole exam from memory, it grounds authoring in a real past-exam corpus, enforces exam policies and anti-patterns in deterministic Python code, renders print-ready student and solution PDFs with vector-verified writing areas, and requires isolated blind solving before anything gets marked publishable.

> **Why is the repo still called `henan-gaokao-database`?**
> It started out focused on Henan's 6-subject New Gaokao reform. On `main`, the engine has since grown to cover all 31 provinces × 9 subjects, and the archive is up to 371 papers. I'm keeping the original repository name so existing clones, remotes, and bookmarks don't break.

## What's inside the database right now

Two versions matter depending on what you're looking at:

- **`main` (active `v2.0.0` development):** holds the 31-province × 9-subject engine, **371 papers / 8,571 questions** across two isolated pools, the cross-year `topic-paper` assembler, and Grok Build / xAI Responses API integration.
- **Latest tagged release (`v1.5.2`):** the earlier Henan 6-subject baseline (**48 papers / 1,297 questions**).

All numbers below come straight from running `python scripts/gaokao_platform.py coverage` and `python scripts/gaokao_platform.py coverage --include-archive` on `main`:

| Subject | Core corpus (`data/papers/`) | Historical archive (`data/archive/`) | Combined total | Year span | Current status on `main` |
| --- | ---: | ---: | ---: | --- | --- |
| Chinese (`chinese`) | 12 papers / 274 Qs | — | 12 / 274 | 2020–2026 | National I & II + Beijing + Henan adaptation; tested end-to-end |
| Math (`math`) | 23 papers / 496 Qs | 307 papers / 6,753 Qs | 330 / 7,249 | 2010–2026 | All 31 provinces / 30 series in archive; most heavily tested |
| English (`english`) | 13 papers / 745 Qs | — | 13 / 745 | 2020–2026 | National I & II + Beijing + Henan adaptation; tested end-to-end |
| Physics (`physics`) | 4 papers / 65 Qs | 2 papers / 34 Qs | 6 / 99 | 2022–2026 | Henan & Beijing core + Shanghai & National B archive |
| Chemistry (`chemistry`) | 4 papers / 73 Qs | 1 paper / 24 Qs | 5 / 97 | 2022–2026 | Henan & Hubei core + Shanghai archive |
| Biology (`biology`) | 4 papers / 84 Qs | 1 paper / 23 Qs | 5 / 107 | 2023–2026 | Henan & Beijing core + Jiangsu archive |
| Politics (`politics`) | 0 / 0 | 0 / 0 | 0 / 0 | — | Engine, PDF layout, QA gates, anti-patterns & audit prompts merged; first real papers queued |
| History (`history`) | 0 / 0 | 0 / 0 | 0 / 0 | — | Engine, PDF layout, QA gates, anti-patterns & audit prompts merged; first real papers queued |
| Geography (`geography`) | 0 / 0 | 0 / 0 | 0 / 0 | — | Engine, PDF layout, QA gates, anti-patterns & audit prompts merged; first real papers queued |
| **Total** | **60 papers / 1,737 Qs** | **311 papers / 6,834 Qs** | **371 / 8,571** | **2010–2026** | **7,408 practice-usable Qs · 99.17% answer rate · 97.58% figure completeness** |

**What's actually covered nationally (and what isn't yet):**

- The coverage matrix tracks all **31 provinces × 9 subjects**, backed by **279 evidenced 2024–2026 core-subject usage records** (`31 provinces × 3 core subjects × 3 years`, out of 436 total registered exam uses).
- **National Paper I and Paper II** cover Chinese, Math, and English for **28 provinces** (Beijing, Shanghai, and Tianjin run independent core exams).
- Regional selective science papers are already landing across **Henan, Beijing, Hubei, Shanghai, and Jiangsu** (plus 2023 National B Physics).
- **Honest testing boundary:** Henan's 6 subjects and National I core exams have been put through 19 full-paper cross-model blind reviews. Newer regional series and the three humanities subjects (Politics, History, Geography) already have their engine, PDF rendering, QA, and audit code merged, while their real-exam pools are still being filled in.

<details>
<summary>Exact paper inventory and how two-pool isolation works</summary>

**Core authoring corpus (`data/papers/`: 60 papers, 1,737 questions, 310 figure files):**

- **Chinese (12):** 2020–2026 National I, 2024–2026 National II, 2025 Beijing Independent, 2025 Henan Adaptation.
- **Math (23):** 2020–2026 New Gaokao / National I & II, 2020 Legacy National I (Liberal & Science), 2021–2023 National B (Liberal & Science), 2022 Zhejiang.
- **English (13):** 2020–2026 National I, 2024–2026 National II, 2024–2025 Beijing Independent, 2025 Henan Adaptation.
- **Physics (4):** 2025 Henan Adaptation, 2025–2026 Henan Selective, 2025 Beijing Selective.
- **Chemistry (4):** 2025 Henan Adaptation, 2025–2026 Henan Selective, 2024 Hubei Selective.
- **Biology (4):** 2025 Henan Adaptation, 2025–2026 Henan Selective, 2025 Beijing Selective.

**Historical assembly archive (`data/archive/`: 311 papers, 6,834 questions, 1,781 figure files):**

- **Math (307):** 2010–2026 national and provincial papers across all 31 provinces and 26 archive series (Beijing, Tianjin, Shanghai, Zhejiang, Shandong, Sichuan, Anhui, Chongqing, Fujian, Guangdong, Hubei, Hunan, Shaanxi, Jiangsu, National A/B/I/II/III, New Curriculum, etc.).
- **Physics (2):** 2022 Shanghai Selective, 2023 National B Comprehensive Science (Physics).
- **Chemistry (1):** 2022 Shanghai Selective.
- **Biology (1):** 2023 Jiangsu Selective.

**Why there are two separate pools:**

- `authoring-context` and `dna` read **only** from `data/papers/`. Historical 2010–2019 archive papers exist strictly for cross-year search (`research --include-archive`) and topic-workbook assembly (`topic-paper`, `assemble`, `train`), so decade-old paper structures never leak into 2024–2026 mock-exam DNA.
- **Automatic syllabus filtering:** Out-of-syllabus topics removed in the current curriculum (three-view orthographic projections / 三视图, algorithm flowcharts / 程序框图, linear programming / 线性规划, polar coordinates & parametric equations / Elective 4-4, inequality electives / Elective 4-5, definite integrals / 定积分, geometry proof electives / Elective 4-1, and legacy English short-passage error correction) are deterministically tagged and skipped by default (pass `--include-out-of-syllabus` if you deliberately want them).
- **Liberal/Science deduplication:** Older Gaokao tracks often reused identical problems across Liberal Arts (文科) and Science (理科) math papers. Assembly fingerprints normalized stems, options, and assets to drop duplicates automatically (`--no-deduplicate` disables this), keeping the cleaner unified/New Gaokao/science copy with fuller explanations.

</details>

## Two main ways people use it

### 1. Instant cross-year topic workbooks (near-zero AI quota)

You don't need an LLM at all to turn the archive into printable drills. One Python command queries 2010–2026 real Gaokao questions by topic, filters deleted-syllabus items, removes Liberal/Science duplicates, stamps every problem with its original exam provenance badge (e.g., `【2024·新课标Ⅰ卷·第12题】`), verifies writing areas directly against the PDF vector paths, and outputs separate `paper.pdf` (student workbook) and `solutions.pdf` (answer key).

```bash
# Build a 13-question Sequences workbook from 2010–2026 national real math exams
# (6 single-choice, 2 multiple-choice, 2 fill-in, 3 constructed-response; deduplicated)
python scripts/gaokao_platform.py topic-paper math output/math-sequences \
  --topic 数列 --year-from 2010 --year-to 2026 --preset standard-topic

# Or specify an exact question-type mix
python scripts/gaokao_platform.py topic-paper math output/math-sequences-mix \
  --topic 数列 --year-from 2015 --year-to 2026 \
  --mix single_choice:4,multiple_choice:2,fill_in:2,constructed_response:2

# Pull an Electromagnetic Induction physics drill
python scripts/gaokao_platform.py topic-paper physics output/physics-em \
  --topic 电磁感应 --limit 6

# Export all usable questions from a single past paper
python scripts/gaokao_platform.py assemble math output/math-2024 \
  --paper-id 2024-cn-math-new-gaokao-1 --limit 100
```

### 2. Authoring original mock exams via Agent Skill

The repository stores the corpus, policy tables, Python checkers, and PDF renderers; [`skills/gaokao-platform/SKILL.md`](skills/gaokao-platform/SKILL.md) teaches your coding agent how to query evidence, author candidates, run deterministic QA, blind-solve, and publish.

Three steps to get going:

1. **Clone the repository**

   ```bash
   git clone https://github.com/mattochxueii/henan-gaokao-database.git
   cd henan-gaokao-database
   ```

2. **Install Python dependencies (3.11+) and the Skill**

   Windows (uses Tsinghua PyPI mirror by default; pass `-OfficialPyPI` if it times out):

   ```powershell
   .\install.ps1
   ```

   macOS / Linux:

   ```bash
   python3 -m pip install -r requirements.txt
   python3 scripts/install_skill.py              # default: .agents/skills/gaokao-platform
   python3 scripts/install_skill.py --host grok  # Grok Build: .grok/skills/gaokao-platform
   ```

   **Grok Build** reads [`AGENTS.md`](AGENTS.md) at the repo root automatically and discovers both `.grok/skills/gaokao-platform` (`--host grok`, or Windows `.\install.ps1 -HostAgent grok`) and `.agents/skills/gaokao-platform`. **Codex** picks up `.agents/skills/gaokao-platform` automatically. For **Claude Code**, **Gemini CLI**, or **Antigravity**, pass `--host claude`, `--host gemini`, or `--destination <host-skill-dir>`. Re-run `install_skill.py` after every `git pull`.

3. **Prompt your coding agent**

   Open the repo in **Grok Build**, **Codex**, **Claude Code**, **Gemini CLI**, or **Antigravity** and ask for one subject at a time (exam outputs are in Chinese, so either an English or Chinese prompt works):

   > "Use the `gaokao-platform` skill to author an original 2027 Henan New Gaokao Physics mock exam, following the full `authoring-context -> simulate -> exam-qa + board-cycle -> quality-audit -> visual check -> publish` flow."

   Full-paper original authoring requires a strong reasoning coding agent that won't skip tool calls halfway through; before handing a paper to students, use `export-external-review` to have a *different* model family blind-check it. Lighter or free fast models are much better suited to `research`, `assemble`, `train`, and `topic-paper`. See [Choosing a model and all 19 cross-model benchmark runs](docs/TUTORIAL.en.md#choosing-a-model-and-all-19-cross-model-benchmark-runs) in the tutorial for the full scorecard and a 10-second sanity check.

## Print layout, quota reality, and branches

### Writable `practice` layout vs. `exam` layout

All subjects default to **`practice` mode** (question-and-answer-in-one workbook; print it and write straight on the pages):

- **Chinese:** lined short-answer spaces plus a 1,000-cell composition grid (20 cells/row with 200 / 400 / 600 / `▲800` markers).
- **English:** lined response box for applied writing and two separate lined zones for continuation writing.
- **Math & Physics:** clean unlined blank calculation boxes (with corner brackets, never cluttered ruled lines) sized by point value.
- **Chemistry & Biology:** blank boxes for structural formulas, synthesis routes, and genetic diagrams; lined areas for experimental explanations.
- **Geography, Politics & History:** blank drawing boxes whenever a geography prompt asks to sketch curves, profiles, or arrows; full-width lined spaces for politics and history essays.

Every student PDF is checked programmatically against its `.layout.json` receipt and the actual stroked vector paths in the PDF (`scripts/core/practice_measurements.py`), so missing lines or clipped boxes fail the build. If you use separate optical-scan answer sheets, pass `--layout-mode exam`.

### Three working tracks (and why defaults changed)

1. **Standard low-quota flow (default on `main`)**
   Author in `practice` mode -> run `exam-qa` and `board-cycle` local blind review -> generate solutions -> run `quality-audit` -> check every rendered page visually -> `publish`. Whenever you want heterogeneous blind review from another model family, run `export-external-review` offline.

2. **Mode A two-round isolated expert audit (opt-in on `main` / `v1.5.x`)**
   Triggered only when you explicitly ask for "Mode A", "deep audit", or a "flagship paper". After the initial solutions draft, a brand-new zero-history reviewer gets **only** the student PDF + 200 DPI page renders (configurable 150–300 DPI) in Round 1 and cryptographically locks its blind answers. Only in Round 2 does that same reviewer see the solutions and English listening script, followed by **one** capped adjudication revision round.

   Here's the honest cost/benefit from **Run 19** (Gemini 4 Neon XHigh Math on `v1.5.1`): Mode A really did its job. Round 2 caught a fatal P0 sign flip in Q18(2)'s horizontal-chord slope product before publication. The final double PDF scored **7.5/10** externally (**~7.8/10** after pixel-level verification eliminated 3 reviewer misreads, including a missed `f'(x_k)` on solution page 12), with **0 P0**, **19/19** solved accurately, **9.0** logical rigor, and **8.5+** rubric quality. The catch? **That single run burned ~115% of a 5-hour quota.** That's why everyday authoring defaults back to the low-quota flow, while `v1.5.2` fixed the Q16–19 page-split regression from `v1.5.0` and added a triangle-solving coverage gate.

3. **`release/v1.0-lite` lightweight branch (maintained since `v1.0.5`)**
   If you want a lean maintenance branch without Mode A machinery, check out `release/v1.0-lite`. It stays on local blind review plus offline `export-external-review`. Stay on `main` / `v1.5.x` when you want Mode A or the `v2.0.0` national archive and topic assembler.

> **Best physics run so far (Run 18, `v1.0.3`):** GPT 6.2 Astra-Max Physics scored **7.7/10** under external blind review with **0 P0**, **15/15** problems matching independent blind solving, and **8.5/10** on diagrams (highest physics diagram score to date). Deductions came down to clustering 35 points around 1D momentum across Q8/Q14/Q15 and single-path scoring rubrics lacking equivalent-method credit.

## Grok Build & xAI Responses API integration

Because this harness stresses long multi-step tool-calling chains, deterministic Python/SymPy/PDF-vector verification, and cross-model blind review, the repo ships first-class **Grok Build** and **xAI Responses API** (`https://api.x.ai/v1/responses`) plumbing with zero extra pip dependencies (Python stdlib `urllib.request`):

- **Grok Build native setup:** repo-root [`AGENTS.md`](AGENTS.md) + `python scripts/install_skill.py --host grok` (installs to `.grok/skills/gaokao-platform`; `.grok/` is gitignored).
- **Automated cross-model blind review (`run-external-review`):** sends a whitelisted student-only blind packet (programmatically rejecting leaked solution files or tampered PDF hashes) to `https://api.x.ai/v1/responses` (default model `grok-4.7`, overridable with `--model` / `XAI_BASE_URL`), validates the structured JSON receipt, and optionally auto-imports repair slots via `--import-to`:

  ```bash
  # 1. Dry-run offline (zero API spend): verifies isolation, PDF SHA-256, and request payload
  python scripts/gaokao_platform.py run-external-review output/blind output/grok-findings.json \
    --provider xai --model grok-4.7 --dry-run

  # 2. Live execution once XAI_API_KEY is configured (optionally auto-importing into output/mock)
  python scripts/gaokao_platform.py run-external-review output/blind output/grok-findings.json \
    --provider xai --model grok-4.7 --import-to output/mock
  ```

- **Math proposal transport (`XAIProvider`):** [`scripts/mathgen/ai_provider.py`](scripts/mathgen/ai_provider.py) implements `XAIProvider` alongside `OpenAIProvider` and routes `grok*` models automatically when `XAI_API_KEY` is present.

> **Honest verification boundary:** All Grok Build installation paths, `XAIProvider`, blind-packet leak guards, secret-redaction checks, and `run-external-review` round-trips are verified offline via mocked HTTP transports in [`tests/test_grok_integration.py`](tests/test_grok_integration.py) and `--dry-run`. All 19 historical live benchmark runs used other model families — I do not currently have paid xAI API / Ultra credits, so **no live Grok 4.7 or Grok Build score is claimed yet**. Live end-to-end authoring and cross-model blind review with Grok Build & Grok 4.7 is queued as **Benchmark Run 20** as soon as access is available.

## Command cheatsheet

Run all commands from the repository root as `python scripts/gaokao_platform.py <command> ...`:

| Command & arguments | What it does |
| --- | --- |
| `topic-paper math output/seq --topic 数列 --year-from 2010 --year-to 2026 --preset standard-topic` | Assemble a cross-year topic workbook (`paper.pdf` + `solutions.pdf`) with syllabus filtering, deduplication, and origin badges |
| `research math --include-archive --year 2024 --topic 数列` | Query structured past-exam questions by subject, year, region, series, or topic |
| `assemble math output/math-2024 --paper-id 2024-cn-math-new-gaokao-1 --limit 100` | Export usable questions from a specific past paper or filter set |
| `train math output/sequence --topic 数列 --limit 5` | Pull a short targeted drill on a weak topic |
| `coverage [--include-archive] [--subject math] [--region 河南]` | Audit 31-province × 9-subject corpus counts, answer/figure rates, and registered gaps |
| `index output/gaokao.sqlite` | Build a read-only SQLite snapshot (includes archive by default; pass `--no-include-archive` for core only) for fast `topic-paper --index` queries |
| `export-external-review output/mock output/blind` | Export a version-bound student blind-review packet to hand to a different model family |
| `run-external-review output/blind output/grok.json --provider xai --model grok-4.7 [--dry-run]` | Run (or offline dry-run) a version-bound blind review over the xAI / OpenAI Responses API (`--import-to` auto-records findings) |
| `import-external-review output/mock findings.json` | Record external defect JSON and assign locked rewrite slots for the next revision |
| `expert-audit-export output/paper output/r1 --round 1` | Export Mode A Round 1 (or `--round 2`) PDFs, 200 DPI page images (`--dpi 150..300`), and receipt template |
| `expert-audit-record output/paper --round 1 r1.json` | Validate and hash-seal Round 1 (or `--round 2`) receipts; Round 2 emits the mandatory revision scope |
| `expert-audit-adjudicate output/paper adjudication.json` | Record the single capped Mode A revision decision and bind the final student/solution PDFs |

## Repo map

| Path | What lives here |
| --- | --- |
| [`AGENTS.md`](AGENTS.md) | Repository conventions auto-loaded by Grok Build and Codex |
| [`data/papers/`](data/papers/) | Core authoring corpus (60 papers / 1,737 questions JSON + 310 figure files) |
| [`data/archive/`](data/archive/) | Historical assembly archive (311 papers / 6,834 questions JSON + 1,781 figure files; isolated from mock DNA) |
| [`data/national/`](data/national/) | 31-province catalog, exam-series registry, and evidenced annual `exam-uses/` records |
| [`scripts/gaokao_platform.py`](scripts/gaokao_platform.py) | Unified CLI entry point for assembly, authoring, QA, indexing, and auditing |
| [`skills/gaokao-platform/`](skills/gaokao-platform/) | Official Agent Skill (`SKILL.md` + workflow references) |
| [`docs/TUTORIAL.en.md`](docs/TUTORIAL.en.md) | Full walkthrough: installation, topic assembly, Mode A, all 19 benchmark runs, 10-second sanity check, and FAQ |

Everything else under `scripts/` and `data/` handles internal schemas, deterministic gates, DNA profiles, and PDF typesetting. You normally don't need to touch those directly.

## Disclaimer

This repository is strictly for personal study, teaching preparation, and exam research. Nothing here is affiliated with any official examination authority, and it makes zero promises about predicting future Gaokao questions.

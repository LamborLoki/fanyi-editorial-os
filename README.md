# Fanyi Editorial OS

> **A Self-Evolving Editorial Operating System for Literary EPUB Translation (Traditional Chinese · Taiwan)**  
> **為文學長篇翻譯而生的「AI 總編輯作業系統」— 會自我解剖錯誤率、帶對抗盲測、零外部依賴的 EPUB 3 出版工作流**

[![License: MIT](https://img.shields.io/badge/License-MIT-e6ff00.svg)](LICENSE)
[![Python 3.10+ Stdlib Only](https://img.shields.io/badge/Python-3.10%2B%20Stdlib%20Only-00a6ff.svg)](tools/gb.py)
[![Built for Claude Code](https://img.shields.io/badge/Claude%20Code-Editorial%20Harness-ff0088.svg)](CLAUDE.md)

Most AI book-translation tools treat translation as a stateless batch prompt job ("throw chapter X at an LLM, stitch text back together").  
**Fanyi Editorial OS** encodes the full discipline of a traditional publishing house — **lead editor + sequential chapter translator + proofreader + blind auditor + statistics-driven rule loop** — directly into a deterministic `Claude Code` agent harness and a zero-dependency Python 3 EPUB builder (`tools/gb.py`).

---

## Why This Exists / 這套架構有什麼不一樣？

1. **Sequential Context Inheritance + Every-5-Chapter Reconciliation (`中途整理`)**  
   Instead of parallelizing blindly and letting character voices drift across 30 chapters, chapters run sequentially with living glossaries (`譯名表.md`) and a strictly capped **30-line operational style memory (`筆記.md`)** including an honorific/register matrix (`您`/`你`, catchphrases, dialect markers). Every 5 chapters, a reconciliation pass cross-checks guessed glossary rules against already-translated prose and fixes drift early.
2. **Adversarial 12-Passage Blind Audit (`gb sample`)**  
   Automated regex checks cannot catch subtle flattening, tone drift, or hallucinated additions. After full-book proofreading, `gb.py sample` randomly pairs 12 source/target passages side-by-side (`盲測.md`) and dispatches a **fresh subagent that did not participate in translation** to audit fidelity blind.
3. **Closed-Loop Self-Evolving Principles (`改動表` → `gb score` → `十條通則`)**  
   Every single revision during mid-flight cleanup and full proofreading is logged into `改動表.md` with its error category and which of the **10 Editorial Principles** (`manuals/翻譯心得.md`) would have prevented it. At the end of each book, `gb.py score` calculates **revisions per 10,000 words** and produces a "cases the 10 principles still couldn't catch" report — empirically driving revisions to the manual itself.
4. **Anti-Smoothing Editorial Discipline (`不魔改作者`)**  
   Explicitly prohibits "polishing away" an author's awkward syntax, deliberate repetition, ambiguity, or period phrasing: if the grammar is valid Chinese and preserves meaning, leave the author's rough edges intact (`翻譯規則.md` #2–#4).
5. **Honest Line-Pinned Omissions (`〔略〕` + `gb omit`)**  
   If a passage cannot/should not be rendered, the system never silently drops or paraphrases it away. Every omission inserts `〔略〕`, attaches a one-line neutral `【譯註】` with word count & source URL, and uses `gb.py omit` to pin exact start/end line numbers in the original source text alongside a bundled reference archive.
6. **Zero-Dependency Python 3 EPUB 3 Builder (`tools/gb.py`)**  
   Built purely on Python's standard library (`zipfile`, `re`, `json`, `xml.dom.minidom`). Automatically builds EPUB 3 navigation, title/copyright/intro pages, `＊　＊　＊` scene breaks, and injects **parenthetical original terms on first appearance** (`達爾文（Darwin）`) from `譯名表.md` — while outputting `括號原文.txt` to catch false-positive common nouns.

---

## Empirical Validation (Real 10-Book Rule Audit)

Inside [`manuals/翻譯心得.md`](manuals/翻譯心得.md), each of the 10 principles is tracked against real production batches ("in a 10-book batch, how many books still hit an edit related to this principle during full proofreading?"):

| Principle | First 10-Book Hits | Engineering Root-Cause Adjustment |
| :--- | :---: | :--- |
| **#1 先定再譯** (Decide before translating) | `9 / 10` | Moved from prose reminder to mandatory pipeline artifacts: typed glossary (`專名` vs `詞`), character address table, and code-injected first-mention originals |
| **#2 同則同，異則異** (Same sense = same term) | `8 / 10` | Tested forcing strict 1-to-1 glossing -> caused 40+ false edits on ordinary verbs per book -> reverted rule scope strictly to recurring concepts & roles |
| **#8 口氣是內容** (Register is plot content) | `7 / 10` | Locked Chinese pronoun taxonomy (`他/她/牠/它`) & mandatory dialogue honorific matrix at first occurrence |
| **#10 對原文** (Verify negation, logic, numbers, bookends) | `9 / 10` | Proofreading consistently caught 3–8 errors/book; added **`gb.py sample` 12-passage blind audit** to measure unseen misses |

---

## Workflow Architecture / 全書生產流程

```
pg<id>.txt / source text
   │
   ▼  tools/gb.py prep
book/底本.txt + book/書.json + 標題候選.txt + 大寫詞.txt + blank audit tables
   │
   ▼  tools/gb.py split   (>5,000 words auto-split into NNa, NNb at paragraph bounds)
book/原文/01.txt .. NN.txt + pre-locked 譯名表.md
   │
   ▼  Sequential Chapter Subagents (CLAUDE.md Step 2 + Step 2.5 every 5 chapters)
book/譯文/01.md .. NN.md + 筆記.md (<=30 lines) + 譯名表.md + 問題表.md + 略去表.md
   │  └─ gb.py check (mid-flight term consistency & missing proper noun scan)
   ▼  Full-Book Proofread + Deterministic Audit + Blind Test (CLAUDE.md Step 4)
gb.py check --full     # checks missing chapters, paragraph mismatch, leftover Latin sentences,
                       # orphan 【譯註】, bold overflow, inline parentheticals, CN/TW punctuation
gb.py sample 12        # exports 盲測.md for independent blind evaluation
   │
   ▼  Prefaced Introduction + EPUB 3 Assembly + Post-Mortem Scorecard
CLAUDE.md Step 5       # 500-600 zh-TW word intro (9-angle choice, zero spoilers/preaching)
gb.py build            # EPUB 3 + first-mention original parentheticals + 括號原文.txt review
gb.py omit / pack      # pins line spans for any 〔略〕 & packages deliverables
gb.py score            # computes edits per 10,000 words & breakdown across the 10 principles
```

---

## CLI Reference (`tools/gb.py`)

No `pip install` required — Python 3.10+ standard library only:

| Command | Description |
| :--- | :--- |
| `gb.py path <id>` | Print expected local Project Gutenberg path (`$GUTENBERG_DIR`, default `./gutenberg_library`) |
| `gb.py prep <txt> <id>` | Freeze `底本.txt`, detect body bounds, count words, extract `標題候選.txt` & `大寫詞.txt`, scaffold all tables |
| `gb.py split [cutfile]` | Split source into `原文/NN.txt` per `切章.txt`; auto-chunks chapters > ~5,000 words (`03a`, `03b`) |
| `gb.py check [--full]` | Mid-flight term consistency check; `--full` runs full-book structural & punctuation audit -> `檢查結果.txt` |
| `gb.py sample [N]` | Export `N` (default 12) random aligned source/target passages to `盲測.md` for blind evaluation |
| `gb.py build` | Assemble styled EPUB 3 in `book/out/`, inject first-mention original terms, dump `括號原文.txt` |
| `gb.py omit [id "a" "b"]` | Pin omitted passages (`〔略〕`) back to exact line ranges in `底本.txt` |
| `gb.py pack` | Package final deliverables (standalone `.epub` or 3-file omission bundle) into `book/out/` |
| `gb.py score` | Compute total edits, edits per 10,000 words, error categories, and principle hit counts from `改動表.md` |

---

## Quick Start / 快速開始

1. **Clone & configure attribution (never commit `tools/署名.json`):**
   ```bash
   git clone https://github.com/LamborLoki/fanyi-editorial-os.git
   cd fanyi-editorial-os
   cp tools/署名.example.json tools/署名.json
   ```
   Edit `tools/署名.json` with your editor name, publisher label, and contact email.

2. **(Optional) Point to your local Project Gutenberg mirror or custom preferences:**
   ```bash
   export GUTENBERG_DIR="/path/to/gutenberg"
   cp manuals/譯名偏好.example.md manuals/譯名偏好.md
   ```
   *(If no local mirror exists, [`CLAUDE.md`](CLAUDE.md) automatically fetches UTF-8 plain text directly from Project Gutenberg.)*

3. **Verify CLI:**
   ```bash
   python -X utf8 tools/gb.py --help
   ```

4. **Translate a book with Claude Code:**
   Open this folder in Claude Code and pass a Project Gutenberg ID (e.g., `書的編號：43`). Claude follows [`CLAUDE.md`](CLAUDE.md), [`manuals/翻譯規則.md`](manuals/翻譯規則.md), and [`manuals/翻譯心得.md`](manuals/翻譯心得.md) end-to-end.

---

## Repository Layout

```text
fanyi-editorial-os/
├── CLAUDE.md                        # Full Step 1–6 Editorial & Agent Orchestration SOP
├── manuals/
│   ├── 翻譯規則.md                  # Non-negotiable fidelity, punctuation & note rules
│   ├── 翻譯心得.md                  # 10 Empirical Editorial Principles + combination matrix
│   └── 譯名偏好.example.md          # Optional personal glossary preference template
├── tools/
│   ├── gb.py                        # Zero-dependency Python stdlib CLI & EPUB 3 builder
│   └── 署名.example.json            # Colophon attribution template (copy to tools/署名.json)
├── LICENSE                          # MIT License
└── .gitignore                       # Blocks working books, EPUBs & 署名.json from git
```

---

Made by **LamborLoki / GEBO LAB** ([gebolab.com](https://gebolab.com))

---
name: akshara-wave-swarm
description: >-
  Standard operating playbook for running overnight multi-book archival digitization waves in
  akshara_new with /swarm: Loop 1 Gemini Batch digitization (akshara-book), 5-vector
  cross-family adversarial proofing (akshara-audit), @verifier blind-first 300-DPI pixel
  adjudication, Cross-Book Empirical Failure Ledger, and strictly gated >=3-book Loop 2
  pipeline hardening (akshara-change + blind D74 @adversary).
---

# Akshara Wave Swarm Operations Playbook

Orchestrate multi-book archival digitization waves in `akshara_new` with `/swarm`. Read `AGENTS.md` (supreme law), `akshara-book`, `akshara-audit`, `akshara-change`, `verify-before-claiming`, and `docs/HARD_WON_LESSONS.md`; this skill adds wave coordination and post-compile proofing without duplicating single-book CLI boilerplate.

> **North Star (Surpassing Project Gutenberg & Standard Ebooks):** 100% diplomatic fidelity to 18th–early-20th-century South Asian print — preserving archaic spelling (`shew`, `connexion`), Hunterian acutes, IAST macrons/underdots, Indic/Perso-Arabic/Greek spans, lexical ligatures (`æ`, `œ`, `ſ`), and confirmed compositor errata — paired with 1:1 linked footnotes/margin notes, arithmetic-checked statistical tables + Tidy CSVs, upright caption-verified plates, and publication-grade Web, EPUB 3, Typst Print PDF, One-Page HTML, Markdown, and TEI P5 XML.

---

## 1. Topology, Isolation & Model Routing ("Many Critics, One Writer")

- **Git & concurrency safety:** Start from a clean tree on feature branch `swarm/wave-<YYYY-MM-DD>`. Never run two swarms in one checkout (use a `git worktree` symlinking `sources/` if needed); never merge to `main` or push unattended overnight.
- **Pre-authorized overnight bounds (`AGENTS.md` §B6):** The `/swarm` prompt must pre-authorize target books/IA IDs, a hard total + per-book `--cost-ceiling-usd` cap, and whether Phase 5 Loop 2 is enabled on the feature branch or stops at the Empirical Failure Ledger.
- **Big Mode Roster** *(run `swarm(action="models")` at startup to pin exact live IDs; for quota-frugal waves swap Hydrogen/Neon book-runners & scouts for Flash 3.8 while keeping Carbon/Neon Coordinator + `@verifier` and cross-family `@adversary`)*:

| Role | Model (Big Mode) | Workspace | Owns / Hard Boundary |
| :--- | :--- | :--- | :--- |
| **Coordinator** | `Gemini 4 Carbon (High)` | `inherit` | Gates, whole-book coherence pass, Empirical Failure Ledger, commits, morning report |
| **Book-runners** *(1/book, Phases 1–2)* | `Gemini 4 Hydrogen (Medium)` *(or `Flash 3.8 High`)* | `inherit` | Disjoint `book_id`s only; `src/akshara/`, `prompts/`, `schemas/`, `CATALOG_STATUS.md` READ-ONLY |
| **5-Vector Scouts** *(Phase 3)* | `Hydrogen (High)` (`apparatus`/`structure`/`tables`), `Neon (High)` (`glyphs-witness`), `Claude Opus (High)` (`visual-standards`) | `inherit` | Read-only output-vs-scan audit; append findings to `<scratch>/findings.jsonl` |
| **`@verifier`** *(Phase 4, fresh context)* | `Gemini 4 Neon (High)` | `inherit` | Blind-first 300-DPI crop adjudication; writes Plane-2 `corrections/` & `scan_checks/` only |
| **`@builder` + Blind `@adversary`** *(Phase 5)* | `@builder`: `Carbon (High)` or `Opus (High)` · `@adversary`: `Claude Opus (High)` | `share` / `inherit` | Single writer for `src/akshara/`; blind cross-family `D74` review (`max 2` rounds) |

- **Extraction Reader Law (`D9`/`D24`/`D27`/`D28`/`D84`):** Book extraction is Gemini-only (`gemini-3.8-flash` for `english_prose`, `gemini-4-hydrogen` for `transliteration`/`tables`/`indic_script`, `gemini-4-neon` for surgical hotspots; `--batch` + 48h cache; keep extraction `thinking_level="low"` + `max_output_tokens=65536`).

---

## 2. Five-Phase Wave Execution

### Phase 0 — Baseline Freeze (`$0.00`, Coordinator)
Create `swarm/wave-<YYYY-MM-DD>` and run `./verify`, `uv run akshara benchmark --corpus --save-snapshot <scratch>/corpus_before.json`, `uv run akshara validate-edition --all --strict-shelf`, `uv run akshara doctor`, and `uv run akshara size-budget --fail`. Abort if any gate fails.

### Phase 1 — Loop 1 Ingest, Triage & Canary Kill-Switch (`src/akshara/`, `prompts/`, `schemas/` READ-ONLY)
Follow `akshara-book` §§1–3 per book: verify worldwide PD + unrestricted continuous-tone `_jp2.zip` + `scandata` (avoid DLI/Google bitonal unless approved with a `D23` figures canary); inspect title, imprint, TOC, and 2 content leaves visually; run a 10-page stratified canary (2-reader Flash vs. Hydrogen per `D28` whenever simplified transliteration or dense tables appear).
- **Canary Kill-Switch (before Batch spend):** If Flash drops/invents `>= 2` diacritics or misses `>= 1` table row/structure on the canary, switch `book.toml` to `gemini-4-hydrogen`. If Hydrogen still hits a systemic layout/script failure, verdict `QUARANTINE_FOR_LOOP_2` and skip Batch.

### Phase 2 — Batch Extraction, Compile & `$0` Visual Artifacts (`src/akshara/` READ-ONLY)
Follow `akshara-book` §§4–5 (`--batch --cost-ceiling-usd`, `compile --set-active`, `passport`, `review-sheets`, `review-plates`, and bounded `verify-hotspots` + `record-rereads`; log spend in `docs/LAB_NOTEBOOK.md`).

### Phase 3 — Post-Compile Adversarial Proofing (`$0.00` API spend, Read-Only)
1. **Risk-ranked manifest per book:** All open hotspots, `<unclear>` spans, diacritic/table warnings, high footnote/table density pages, **whole-book IA OCR-witness vs. `ir/blocks.json` character/numeral divergence** (catches silent line drops or VLM loops on `100.0`-rubric pages), plus `>= 8` stratified random pages.
2. **Whole-Book Long-Context Coherence Sweep (Coordinator on Carbon):** Read each book's compiled Markdown, TOC, heading tree, and index in one pass to flag chapter-level heading drift, missing TOC chapters, singleton proper-noun/diacritic outliers (e.g., `Bhumíswara` vs. `Bhumiswara`), and broken `#page-N` index/cross-references — emit exact page/block targets for scan confirmation.
3. **5-Vector Scouts:** Follow `akshara-audit`. Every suspect must be checked on a 300-DPI crop (`render_page.py --crop x0,y0,x1,y1 --dpi 300` + `read_file`) and appended as one JSONL line to `<scratch>/findings.jsonl` (`{book_id, pdf_page, folio, block_id, crop_bbox, vector, published, scan_shows, expected_diplomatic, bucket}`):
   - **`@audit-apparatus`**: 1:1 callout↔note parity; body-vs-footnote leakage (hunt by `bbox`, never trust block `type`); multi-paragraph critical footnotes (e.g., H. H. Wilson on Mill), two-up/figure-split/cross-page notes, margin `locus`/`gloss` notes (`BOOK II. CHAP. 3.`), back-of-book endnotes.
   - **`@audit-structure`**: Frontmatter/TOC slicing (`chapter_map.json`), book-wide heading levels, severed paragraphs across turns/plates/ornaments, running-header & gathering-signature leaks, verse/epigraph/blockquote layout, multi-level indexes & `#page-N` folio links.
   - **`@audit-tables-numerals`**: 2D `colspan`/`rowspan` grids, `Rs. a. p.`/`£ s. d.`/lakh arithmetic, mixed vulgar fractions (`72 1/2`), sideways broadsides, Diplomatic vs. Tidy CSV parity, `1`/`I`/`l` & `3`/`8` numeral checks, `<formula>`/`$...$` TeX survival.
   - **`@audit-glyphs-witness`**: Hunterian acutes, Geneva IAST, Indic/Perso-Arabic/Greek spans, lexical ligatures (`æ`, `œ`, `ſ`), authentic compositor errata (never modernize), and **every OCR-witness divergence leaf**.
   - **`@audit-visual-standards` *(cross-family)*:** **Paired Visual Diffing** — open `[source_scan.png, rendered_typst_pdf_page.png]` side-by-side in one turn for the 8–10 hardest pages per book (title, TOC, dense footnotes, tables, plates, index) to catch clipped tables, flattened note paragraphs, font fallbacks, or widows/orphans; check plate orientation (`review-plates`) and **caption-to-image match against scans**; verify EPUB 3 (`epubcheck`), TEI P5 RelaxNG, `validate-edition --all --strict-shelf`, and `book.toml`/`dossier.md` (including rebinder/missing leaves).

### Phase 4 — Blind-First `@verifier` Adjudication, Plane-2 Fixes & Empirical Failure Ledger (`src/akshara/` STILL READ-ONLY)
1. `@verifier` processes `<scratch>/findings.jsonl`. For every high-stakes suspect (table digits, `<unclear>`, diacritics, 6pt footnotes), render the 300-DPI crop with 1 line of context (`HARD_WON_LESSONS.md` §6.7) and **transcribe the target span blind before reading the scout's claim**, assigning: `CONFIRMED_DEFECT`, `AUTHENTIC_COMPOSITOR_INK`, `FALSE_ALARM`, or `UNRESOLVED`.
2. Confirmed compositor ink → `books/<id>/scan_checks/<date>.json` + `uv run akshara record-scan-checks`. Confirmed book defects → Plane 2 only (`books/<id>/corrections/canonical.json` via `uv run akshara intake`, using ops in `schemas/correction_and_proof.schema.json`, `generated_by` set, `anchor_text >= 12` chars, **never** human `page_signoff`/`page_signoffs`; or `chapter_map.json`).
3. `$0` recompile, refresh `passport`/`review-sheets`, run `validate-edition --all --strict-shelf` + `doctor`, and land **Commit 1 (Loop 1 Wave Content + Plane-2 Fixes)**.
4. Compute exact `confirmed / checked` false-alarm rates and the **Cross-Book Empirical Failure Ledger** across wave + shelf by script from `<scratch>/findings.jsonl`. Nominate 1–2 scan-verified hard spreads per wave as candidate fixtures for `benchmarks/` (Assembly Answer Key).

### Phase 5 — Strictly Gated Loop 2 Pipeline Hardening (`@builder` + Blind `@adversary`)
Stop after Commit 1 + Ledger unless Loop 2 was pre-authorized in the launch prompt.
- **Zero-Hacks Promotion Gate (`AGENTS.md` §B2, `D38`):** Enter `src/akshara/` ONLY for (a) a broken always-true invariant (`AGENTS.md` §C2) or (b) a failure class empirically proven across **`>= 3` independent books** with positive cases, negative leave-alone cases, and a sunset condition. Zero `book_id` branches, zero content-word regex hacks, zero single-renderer patches for upstream bugs.
- Single `@builder` follows `akshara-change` (one class/commit, failing real-block test first, `size-budget`, detached `git worktree` whole-shelf `BookAST` diff + visual check of changed passages/PDFs, `./verify`, `benchmark --corpus --diff-snapshot`, `benchmark --assembly-key --check`, `validate-edition --all --strict-shelf`, `doctor`; re-verify any invalidated `proof_ledger.json` page on the scan — never blind re-hash).
- **Blind cross-family `@adversary` (`D74`):** Receives ONLY `git diff`, whole-shelf passage diff, command outputs, and scan/render PNGs. Cap at **2 rounds**; on second failure, revert, keep the Plane-2 fix, and escalate.
- Record in `DECISIONS.md` (with rejected ideas) + `docs/HARD_WON_LESSONS.md`. Land **Commit 2 (Loop 2 Hardening)** and **Commit 3 (Shelf Recompile, `uv run akshara status`, `docs/LAB_NOTEBOOK.md`)**.

---

## 3. Hygiene & Morning Report

- Keep scratch scripts and `findings.jsonl` strictly in `<appDataDir>/brain/<conversation-id>/scratch/`, never repo root or `docs/` (`doctor` enforces `AGENTS.md` §E).
- **Morning report:** Before→After shelf table + spend vs. cap; per-book Passport links + `SHIP`/`HOLD`/`QUARANTINE_FOR_LOOP_2`; confirmed/false-alarm rates from `findings.jsonl`; Empirical Failure Ledger + Loop 2 commits & `@adversary` verdicts; nominated Assembly Answer Key spreads; rejected ideas; explicit **"Not checked"** list; clean feature-branch confirmation.

# Akshara Empirical Lab Notebook (`docs/LAB_NOTEBOOK.md`)

> **Anti-Sprawl Protocol**:
> - This file is the **single reverse-chronological learning log** for experiments, model bake-offs, prompt probes, and pipeline benchmarks in `akshara_new`.
> - **Never** create standalone report/experiment `.md` files in the repo root or `docs/` (`akshara doctor` enforces the canonical Markdown file cap).
> - Each entry is compact (`<= 15` lines): **Date**, **Question**, **Setup & Run ID(s)**, **Quantitative Result & Spend**, and **Decision / Promoted Law**.
> - When a finding becomes a permanent architectural rule, promote the distilled invariant into [`docs/HARD_WON_LESSONS.md`](HARD_WON_LESSONS.md) and/or [`AGENTS.md`](../AGENTS.md); keep book-specific notes in `books/<book_id>/dossier.md`.

---

## 2026-11-11 — Donor PDF Resolution & MRC Layer Audit Across Archive.org Sources
- **Question**: Why does manual DPI selection fail unpredictably across Internet Archive books, and what is the zero-decision engineering fix?
- **Setup**: Inspected `page.rect` (PDF points) vs. `page.get_image_info()` (native embedded scan pixels) across 9 donor PDFs and `.originals.pdf` files in `../akshara_rebuild/`.
- **Quantitative Result**:
  - Derivative `.pdf` files carry split MRC layers (`584x888 px` = `120 DPI` color background on Gandhi; `461x763 px` = `100 DPI` on *Behar Proverbs*) or low-res single-layer `150 DPI` scans (`725x1293 px` on *Indian Nights' Entertainment*).
  - Rebuilt `.originals.pdf` (from `_jp2.zip`) embeds clean `1753x2665 px` (`360 DPI`) camera scans on a `350.6x533.0 pt` page rect — meaning fixed `render_dpi=300` (`1461x2221 px`) downsampled native camera pixels by `17%`, while `img2pdf` `1 pt = 1 px` PDFs would explode to `150 MP`.
- **Decision / Next-Chat Backlog**: Promoted Law #17 in `docs/HARD_WON_LESSONS.md`. Next session: wire (1) native-pixel adaptive rendering (`2200–3840 px` long-edge clamp) in `pdf_ingest.py`, (2) optical DPI + MRC split-layer detector in `triage-pdf`, and (3) one-command `akshara fetch-archive <book_id>` downloader (`_jp2.zip` + `.pdf` + `_scandata.xml` -> `.originals.pdf`).

## 2026-11-11 — Observability, 3-Tier Edition Reports, Experiment Isolation & `akshara gc`
- **Question**: How do we prevent multi-MB `REPORT.md` debug dumps, accidental canary overwrites of `library/`, silent long-running extractions, and multi-GB PNG render bloat across dozens of books?
- **Setup**: Inspected the newer `Oct 6, 2026` Gandhi run in `../akshara_rebuild/workspace/runs/mahatma-gandhi-his-own-story/full-g37-pro-v1/review/` (`EDITORIAL_NOTE.md` + `PUBLICATION_REVIEW_PACKET.md`) and implemented `RunLogger`, `reports.py`, `maintenance.py`, and preview build routing.
- **Result**:
  - Replaced monolithic debug dumps with three `<20 KB` `$0` reports: `EDITORIAL_NOTE.md` (scholarly colophon), `EDITION_REPORT.md` (mirrored to `run_dir/REPORT.md`, adding 1-digit OCR witness numeric near-misses, `gemini-4-argon` adjudication deltas, sideways rotation tracking, suppressed flyleaf snippets, unattested line-wrap hyphens, and distinct non-ASCII glyphs), and `PROOFING_BRIEFING.md` (+ interactive **Field Guide & Missions** `<dialog>` in Proofing Studio).
  - `--kind experiment` and partial-page runs automatically compile to `workspace/builds/previews/<book_id>/<run_id>/` and are blocked from `akshara publish`.
  - Added `CATALOG_STATUS.md` (`akshara status`), safe dry-run-first `akshara gc` (reclaiming regenerable PNG renders while preserving `ir/blocks.json`, `raw_pages/`, `books/`, and `library/`), and `akshara doctor` (including Markdown sprawl guard).

## 2026-11-11 — Complex Table Adjudicator Bake-Off: `gemini-4-argon` vs `gemini-4-carbon` vs `gemini-3.1-pro`
- **Question**: Which frontier model resolves dense colonial `Rs.` / `£` multi-column statistical mismatches most accurately and cheaply without reasoning-token truncation?
- **Setup**: Benchmarked Dutt (1900) p. 314 (15-row, 5-column Appendix statistical ledger) across `gemini-4-argon`, `gemini-4-carbon`, and `gemini-3.1-pro-preview` (`workspace/experiments/famines-and-land-assessments/canary-g38-argon-p314`).
- **Quantitative Result & Spend**:
  - At `max_output_tokens=16384` + default `high` thinking, Gemini 4 spent `16,247` tokens on internal reasoning and truncated JSON mid-stream (`Invalid JSON`).
  - Lowering to `thinking_level="low"` + `max_output_tokens=32768`: **`gemini-4-argon`** used only `1,401` thought tokens, completed in `~18s` for **`$0.0327/table`**, and resolved all column totals to **`0` arithmetic mismatches** (`35%` cheaper than `gemini-3.1-pro-preview` and `25%` cheaper than `gemini-4-carbon`).
- **Decision**: Promoted `gemini-4-argon` (`thinking_level="low"`, `max_output_tokens=32768`) as default `complex_rescue_model` in `collections/indian-economic-history.toml` and `AGENTS.md` Rule 5.

## 2026-11-11 — Anti-Recitation `[L01]` Scanline Indexing & Secondary Fallback (`gemini-3-flash-preview`)
- **Question**: Can we suppress Gemini `FinishReason.RECITATION` blocks on verbatim public-domain prose without two-pass bbox overhead, and pair `gemini-3.8-flash` with a fast same-API fallback before cross-provider rescue?
- **Setup**: Added mandatory `[L01]`, `[L02]` physical scanline markers in `prompts/page_extract.md` (stripped deterministically in `extraction/normalize.py` before offset calculation) and tested `gemini-3-flash-preview` (`minimal` thinking floor allowed) on Dutt (1900) p. 10 (`canary-g3flash-preview-p10`).
- **Quantitative Result & Spend**:
  - `[L01]` prefixing eliminated recitation blocks across all tested Dutt & Naoroji pages (`0` `RECITATION` triggers) with zero extra API calls.
  - `gemini-3-flash-preview` extracted Dutt p. 10 cleanly in `10.1s` for **`$0.0040/page`** (`1,929` input tokens, `616` output tokens, `0` schema errors).
- **Decision**: Locked 3-tier primary cascade: `gemini-3.8-flash` -> `gemini-3-flash-preview` (`secondary_fallback_model`) -> `qwen3.7-flash` (`recitation_fallback_model` disjoint witness).

## 2026-11-11 — Explicit Context Caching + 8-Page Stratified Canary on Dutt (1900)
- **Question**: Does Explicit Context Caching (`client.caches.create`) + `[ymin, xmin, ymax, xmax]` coordinate normalization + binder-signature filtering hold across prose, footnotes, and tables on Romesh Chunder Dutt's *Famines and Land Assessments in India* (1900)?
- **Setup**: Extracted 8 stratified leaves (`9,10,59,81,137,314,315,317`) via `gemini-3.8-flash` (`MEDIA_RESOLUTION_ULTRA_HIGH`, `thinking_level="low"`) in `workspace/experiments/famines-and-land-assessments/canary-g38-8p`.
- **Quantitative Result & Spend**:
  - Explicit Context Cache (`cachedContents/...`) hit **`49.6%` cached input tokens** (`19,536 / 39,405` input tokens cached at 90% discount); total 8-page run cost **`$0.0398`** (`~$0.0050/page`, projecting **`~$0.80–$1.45`** for a 350-page book with Batch API).
  - Fixed transposed VLM bbox coordinates (`[ymin, xmin, ymax, xmax]` -> `[xmin, ymin, xmax, ymax]`), printer gathering signature (`b 2`) poisoning folio interpolation, and borderless colonial statistical table promotion.
- **Decision**: Promoted coordinate auto-transposition, gathering-mark filtering, and borderless table promotion into `src/akshara/extraction/normalize.py`.

## 2026-11-11 — Hostile Statistical Benchmark: Naoroji (1901) p. 501 (`168/168` Exact Cell Match)
- **Question**: Can the lean 2D `cells[]` wire contract + `gemini-3.8-flash` (`MEDIA_RESOLUTION_ULTRA_HIGH`) achieve exact cell accuracy on Dadabhai Naoroji's multi-header Import/Export & Bullion statistical ledger?
- **Setup**: Extracted `poverty-and-un-british-rule` leaf 501 (`workspace/experiments/poverty-and-un-british-rule/g38-ultra-p501`) and scored via `akshara benchmark` against `benchmarks/naoroji_p501_table.ground_truth.json`.
- **Quantitative Result & Spend**:
  - **`168 / 168` cells exact (`100.0%` cell accuracy)**, **`24 / 24` rows exact**, **`0` numeric cell errors**, single pass, **`$0.0110`** total spend.
- **Decision**: Confirmed structured `cells[]` in `schemas/page_extract_wire.schema.json` eliminates fragile pipe-splitting and column-shift bugs on colonial statistical tables.

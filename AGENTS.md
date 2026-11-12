# AGENTS.md — Operating Rules for `akshara_new`

Read this file first before modifying code, schemas, prompts, or book configurations.

## Core Architectural Invariants

1. **Five-Plane Storage Discipline**:
   - **Never** store human corrections, `chapter_map.json`, or `proof_ledger.json` inside `workspace/runs/`. Canonical book state lives exclusively in `books/<book_id>/` (Git-tracked) so re-extractions never orphan human work.
   - **Never** mix canary/probe runs with canonical book runs: `--kind experiment` writes to `workspace/experiments/<book_id>/<run_id>/`; `--kind canonical` writes to `workspace/runs/<book_id>/<run_id>/`.
   - **Never** mutate `evidence/` inside a run directory once written. Corrections apply deterministically during `BlockIR -> BookAST` compilation.
2. **Lean Observation Wire Contract**:
   - Models emit **visual observations only** (`schemas/page_extract_wire.schema.json`): block type, normalized `bbox`, text with constrained inline tags (`<i>`, `<b>`, `<sc>`, `<sup>`, `<sub>`, `<unclear>`), structured 2D `cells[]` for `table_row`, `note_label`, and `continues_from_prev` / `continues_to_next`.
   - **Never** ask an LLM to compute 0-based Unicode character offsets or populate compiler bookkeeping fields.
3. **Single Unified `BookAST`**:
   - Every publication format (Web HTML, Hugo Markdown, EPUB 3, Print HTML/PDF, Markdown, Diplomatic & Tidy CSV/JSON table exports, and the Assembled Proofing View) MUST render from `akshara.compiler.book_ast.BookAST`. Never duplicate footnote linking, cross-page continuation, heading hierarchy, or dehyphenation inside individual format renderers.
4. **Archival Honesty**:
   - Prompts and code must **never** silently modernize archaic spellings, normalize 19th-century transliteration (`Rájput` -> `Rajput`), invent missing text, or reconcile table totals to misread addends.
   - Fail-closed or unextracted pages must emit a visible `[Page N unavailable — inspect source scan]` banner in `BookAST`, never silently disappear.
5. **Spend Safety & Gemini Optimization**:
   - Every model route must exist in `config/pricing.json` (fail closed on unpriced models; supports `scheduled_rates` effective dates).
   - `CostLedger` is thread-safe (`threading.Lock` + cancellation `Event`) and must remain active alongside `max_workers` concurrency.
   - Never pass `temperature=0.0` to Gemini 3.x or 4.x models; enforce `_THINKING_LEVEL_FLOORS` (`low` floor on `gemini-3.7*` and `gemini-3.8*`; `minimal` allowed on `gemini-3.6-flash` / `gemini-3.5-flash-lite`); apply archival `BLOCK_NONE` `safety_settings` and identical `_veto_corrupted_wire_page` quality vetoes across Live, Batch, and Rescue requests; use `thinking_level="low"` + `max_output_tokens=32768` on Gemini 4 (`gemini-4-argon` / `gemini-4-carbon`) table adjudication so reasoning tokens never starve JSON output; place static prompt text **before** variable image bytes; prefer Explicit Context Caching (`client.caches`, `ttl="86400s"` for Batch) + Batch API (`client.batches`) for full-book runs.
6. **UI & Aesthetic Standard**:
   - Web reader and static proofing interfaces must follow a **High-End Editorial + Modern Digital Art** aesthetic (fine serif book typography, architectural grids, subtle glassmorphic facsimile drawers via native `<dialog>`, organic SVG ornaments, tabular numerals) with zero generic SaaS cards or neon chrome.
   - **Browser Support Policy**: Assume Baseline Widely Available + progressive enhancement (`@supports (animation-timeline: scroll())`) with zero external JS framework dependencies.
7. **Solo-Operator Flash Economics & Donor Repository Boundary**:
   - Akshara is a solo, self-funded "Project Gutenberg for India" effort (see `docs/MANIFESTO_AND_EVOLUTION.md`): always ingest Archive.org JP2 camera scans via `akshara fetch-archive` (rendered at 1:1 native optical DPI) and keep **Gemini Flash-family models** (`gemini-3.8-flash` / `gemini-3.6-flash` / `gemini-3.5-flash-lite`) + Batch API + Explicit Context Caching as the primary workhorses, using heavyweight frontier models (`gemini-4-argon` / `gemini-4-carbon`) strictly for surgical rescue/adjudication on flagged pages.
   - `../akshara_rebuild/` (located on this machine at `/home/bebhuvan/Documents/Bhuvan/Akshara/akshara_flash/Akshara Flash 5 (5.5 GPT)/akshara_rebuild/`) is a **strictly read-only** historical donor repository. Never modify or delete files in it.
8. **Anti-Sprawl Documentation, Learning Log & Workspace Hygiene**:
   - **Strict Markdown Cap** (enforced by `uv run akshara doctor`): Keep only `README.md`, `AGENTS.md`, and auto-generated `CATALOG_STATUS.md` at repo root, and only the 6 canonical files in `docs/` (`MANIFESTO_AND_EVOLUTION.md`, `DIGITIZATION_RUBRIC.md`, `ARCHITECTURE.md`, `HARD_WON_LESSONS.md`, `BUILD_PLAN.md`, `LAB_NOTEBOOK.md`). Never create ad-hoc `.md` summary files.
   - **Experiment Logging**: Whenever running paid probes, model bake-offs, or prompt experiments, append a concise (`<= 15` lines) reverse-chronological entry to `docs/LAB_NOTEBOOK.md` with run IDs, quantitative metrics, and `$` spend. Promote durable cross-book laws to `docs/HARD_WON_LESSONS.md`, and record book-specific quirks in `books/<book_id>/dossier.md`.
   - **Preview Isolation & Cleanup**: `--kind experiment` and partial-page runs compile exclusively to `workspace/builds/previews/<book_id>/<run_id>/` (never overwriting canonical `library/`). Use `uv run akshara status` to refresh `CATALOG_STATUS.md` and `uv run akshara gc` (dry-run by default; `--apply` to delete) to reclaim regenerable PNG renders while preserving `books/`, `sources/`, `library/`, and paid VLM JSON evidence.

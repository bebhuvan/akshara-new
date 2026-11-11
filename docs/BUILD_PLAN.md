# Build Topology & Operational Guide (`akshara_new`)

## 1. Focused Module Map (`src/akshara/`)

Instead of 246 scattered modules and 127 standalone scripts, `akshara_new` organizes the entire compiler into **7 cohesive subpackages + top-level CLI, rubric & maintenance (~30 modules)** behind one unified CLI (`akshara`):

| Subpackage | Modules | Responsibility |
| :--- | :--- | :--- |
| `akshara` (top) | `cli`, `rubric`, `maintenance` | Unified 15-command `akshara` CLI, deterministic `C1`–`C4` PDF complexity profiler & 100-Point Edition Quality Rubric scorer, `CATALOG_STATUS.md` portfolio/run ledger (`status`), safe workspace garbage collector (`gc`), and repository/sprawl health check (`doctor`). |
| `akshara.core` | `paths`, `config`, `atomic`, `hashes`, `env`, `schema`, `scripts`, `tags`, `pricing`, `cost`, `run_log` | 5-plane + preview path resolution, TOML book/collection loading (`active_run_id`), inline semantic tag parser (`<i>`/`<b>`/`<sc>`/`<sup>`/`<sub>`/`<unclear>`), Unicode script tables, fail-closed pricing (`scheduled_rates`), thread-safe `CostLedger`, and live `stderr` + `run.log` + `events.jsonl` progress telemetry (`RunLogger`). |
| `akshara.source` | `archive_originals`, `pdf_ingest`, `sideways_table` | Archive.org JP2 de-blotting (including rotated leaves), PyMuPDF page rendering + OCR witness extraction + figure cropping, blank/tissue-guard preflight, and `MinFilter(3)` rule-preserving sideways broadside detection & de-rotation. |
| `akshara.providers` | `base`, `gemini`, `openai_compat` | Native `google-genai` engine (`gemini-3.8-flash`, `gemini-3-flash-preview`, `gemini-3.5-flash-lite`, `gemini-4-argon` / `gemini-4-carbon`, Batch API 50% discount, Explicit Context Caching, prefix-ordered parts, Files API up to 2 GB, `_THINKING_LEVEL_FLOORS`, 429/503 exponential backoff) + OpenAI-compatible disjoint witness adapter (`qwen_cloud` via `QWEN_CLOUD_API_KEY` or `DASHSCOPE_API_KEY`, DeepSeek, OpenRouter). |
| `akshara.extraction` | `normalize`, `line_wraps`, `pipeline`, `legacy_import` | Lean Wire -> `BlockIR` normalization (`[L01]` scanline-marker stripping, `[ymin, xmin, ymax, xmax]` coordinate auto-transposition, binder-signature filtering & monotonic folio interpolation, colonial table promotion), corpus-attested end-of-line dehyphenation, concurrent/batch extraction + Blind Totals Strip Witness + surgical `gemini-4-argon` table adjudication + Selective 2-Page Continuation Arbiter + compact `run_summary.json`, and one-way importer for `../akshara_rebuild/workspace/runs/`. |
| `akshara.validation` | `tables`, `scripts_and_orthography`, `apparatus_and_integrity`, `benchmarks` | `Rs. a. p.` / `£ s. d.` / lakh / subtotal-collapsing table arithmetic + `1`->`I` cell localizer, IAST + Hunterian script & intra-book orthographic drift validator, NFD diacritic-loss rescue veto, apparatus parity, acceptance tiers, and ground-truth benchmark/rerun scorers. |
| `akshara.compiler` | `book_ast`, `covers`, `reports`, `render_web`, `render_epub`, `render_print_and_data`, `library_staging` | Single canonical `BookAST` builder -> High-End Editorial Web HTML + Hugo, semantic EPUB 3, Archival Print HTML/PDF, Scholarly Markdown, Dual-Layer Diplomatic + Tidy CSV/JSON datasets (`datapackage.json`), SVG/PNG series covers, 3-tier `$0` verification reports (`EDITORIAL_NOTE.md`, `EDITION_REPORT.md`, `PROOFING_BRIEFING.md`), experiment-preview isolation (`workspace/builds/previews/`), and `<50 MB` `akshara-library` release staging. |
| `akshara.proofing` | `corrections`, `proofing_site` | Book-scoped anchor-matched correction replay (`set_text`, `set_type`, `set_cells`, `split_block`, `merge_with_next`, `drop_residue`), page-scoped `proof_ledger.json`, `akshara intake` CLI, and zero-storage Internet Archive scan-streaming static Proofing Studio (`pages/pNNNN.json` lazy shards + interactive **Field Guide & Missions** `<dialog>`) integrated with `workers/pr_relay/worker.js`. |

---

## 2. Six Canonical JSON Schemas (`schemas/`) & Seven Prompts (`prompts/`)

### Schemas (`schemas/`)
1. `page_extract_wire.schema.json` — Lean VLM observation wire contract (structured 2D `cells[]`, inline tags, `continues_from_prev` / `continues_to_next`).
2. `continuation_arbiter.schema.json` — Unified 2-page continuation & same-page apparatus linking contract.
3. `book_map.schema.json` — Whole-PDF structural & orthographic advisory pass contract.
4. `block_ir.schema.json` — Normalized `BlockIR` & page evidence contract.
5. `book_ast.schema.json` — Canonical assembled `BookAST` contract.
6. `correction_and_proof.schema.json` — Anchor-matched corrections & page-scoped `proof_ledger.json` contract.

### Prompts (`prompts/`)
1. `page_extract_system.md` — Cached archival transcription constitution & orthographic preservation laws.
2. `page_extract.md` — Primary observation handbook (2D tables, apparatus, `[L01]` scanline anti-recitation prefixing, marginalia filtering).
3. `recitation_retry.md` — Line-indexed documentary inventory retry prompt for verbatim public-domain passages.
4. `crop_recheck.md` — 450-DPI Blind Totals Strip & isolated cell verification prompt.
5. `table_adjudicate.md` — Closed-loop surgical table re-inspection prompt (`gemini-4-argon`, `thinking_level=low`, `32k` max tokens).
6. `continuation_and_apparatus.md` — Selective 2-page split-footnote, multi-page table, and sidenote linker prompt.
7. `book_map.md` — Whole-PDF structural & orthographic survey prompt (`client.files.upload`).

---

## 3. Standard Solo-Operator Workflow (All 15 CLI Subcommands)

```bash
# Step 1: Register book in a thematic collection (with Internet Archive ID for zero-storage scan streaming)
uv run akshara init-book famines-and-land-assessments \
  --title "Famines and Land Assessments in India" \
  --author "Romesh Chunder Dutt" --year 1900 \
  --collection indian-economic-history \
  --archive-id "cu31924023508421"

# Step 2: Prepare clean JP2 source PDF & run deterministic C1-C4 triage + canary selector
uv run akshara prepare-source famines-and-land-assessments \
  --pdf ../input/dutt.pdf --jp2-zip ../input/dutt_jp2.zip --scandata ../input/scandata.xml
uv run akshara triage-pdf sources/famines-and-land-assessments.originals.pdf

# Step 3: Run canary in isolated workspace/experiments/ plane (live progress in stderr + run.log + events.jsonl)
uv run akshara extract famines-and-land-assessments \
  --kind experiment --run-id canary-g38 --pages 9,10,59,81,137,314,315,317 --cost-ceiling-usd 0.35

# Step 4: Run canonical extraction (Batch API 50% off + Explicit Context Cache) or import legacy run
uv run akshara extract famines-and-land-assessments \
  --kind canonical --run-id g38-batch-v1 --batch --cost-ceiling-usd 2.50
# (Optional legacy import: uv run akshara import-legacy famines-and-land-assessments --legacy-run ...)

# Step 5: Compare two runs or score against adjudicated table ground truth
uv run akshara diff-runs famines-and-land-assessments --old-run legacy-full-qwen37-primary-v1 --new-run g38-batch-v1
uv run akshara benchmark poverty-and-un-british-rule --run-id g38-ultra-p501 \
  --ground-truth benchmarks/naoroji_p501_table.ground_truth.json

# Step 6: Compile all formats + 3 Edition Reports + Rubric + Zero-Storage Proofing Studio (pinning active_run_id)
uv run akshara compile famines-and-land-assessments --run-id g38-batch-v1 --set-active
uv run akshara rubric famines-and-land-assessments
uv run akshara proof-site famines-and-land-assessments

# Step 7: Ingest community proofreading proposals & stage <50MB public akshara-library bundle
uv run akshara intake famines-and-land-assessments --proposal path/to/proposal.json
uv run akshara publish famines-and-land-assessments --staging-dir workspace/builds/public_stage

# Step 8: Portfolio observability (`CATALOG_STATUS.md`), repo health check, & safe disk cleanup
uv run akshara status
uv run akshara doctor
uv run akshara gc          # dry-run preview; pass --apply to delete regenerable PNG renders
```

---

## 4. Current Project Status & Next-Session Handoff (`2026-11-11`)

### Completed & Verified (`31 passed` in `uv run pytest -q`, `akshara doctor` healthy)
- **Clean-Slate 5-Plane Compiler (`src/akshara/`, 30 modules, 15 CLI subcommands)**:
  - `collections/`, `books/`, `sources/`, `workspace/` (`runs/`, `experiments/`, `builds/previews/`), and `library/` cleanly segregated; `--kind experiment` and partial-page runs never overwrite canonical `library/`.
- **Optimized Frontier VLM Stack & Spend Safety**:
  - Primary `gemini-3.8-flash` (`MEDIA_RESOLUTION_ULTRA_HIGH`, `thinking_level="low"`, Explicit Context Caching `49.6%` cached input hit rate + Batch API 50% discount, `~$0.80–$1.45` per 350-page book) $\rightarrow$ secondary same-API fallback `gemini-3-flash-preview` (`minimal` thinking allowed) $\rightarrow$ disjoint recitation witness `qwen_cloud/qwen3.7-flash` (`DASHSCOPE_API_KEY`).
  - `[L01]` scanline-marker anti-recitation prefixing (`0` `RECITATION` blocks live; stripped deterministically in `normalize.py`), `[ymin, xmin, ymax, xmax]` bbox auto-transposition, 450-DPI Blind Totals Strip Witness, and `gemini-4-argon` (`thinking_level="low"`, `max_output_tokens=32768`) surgical table adjudication (`168/168` = `100%` exact cells on Naoroji p. 501; `0` arithmetic mismatches on Dutt p. 314).
- **Unified `BookAST`, Multi-Format Rendering & Zero-Storage Community Proofing**:
  - Single `BookAST` renders High-End Editorial Web HTML + Hugo, semantic EPUB 3, Print HTML/PDF, Scholarly Markdown, Diplomatic + Tidy CSV/JSON datasets (`datapackage.json`), SVG covers, and the Internet Archive scan-streaming Proofing Studio + stateless Cloudflare Worker PR relay (`workers/pr_relay/worker.js`).
  - Four Indian Economic History volumes imported, pinned via `active_run_id`, and compiled in `library/indian-economic-history/` (`famines-and-land-assessments`, `poverty-and-un-british-rule`, `journey-from-madras-vol-i`, `musalmans-and-money-lenders` — see [`CATALOG_STATUS.md`](../CATALOG_STATUS.md)).
- **Observability, 3-Tier Reports & Workspace Hygiene**:
  - Live progress (`RunLogger` $\rightarrow$ `stderr` + `run.log` + `events.jsonl` + `run_summary.json`), 3 deterministic `<20 KB` `$0` reports (`EDITORIAL_NOTE.md`, `EDITION_REPORT.md`, `PROOFING_BRIEFING.md` + interactive **Field Guide & Missions** `<dialog>`), auto-refreshed `CATALOG_STATUS.md` (`akshara status`), safe dry-run-first `akshara gc`, `akshara doctor` Markdown sprawl guard, and `docs/LAB_NOTEBOOK.md`.

### Queued Next-Session Priorities
1. **Zero-Decision Page Resolution Automation** (see Law #17 in [`docs/HARD_WON_LESSONS.md`](HARD_WON_LESSONS.md)):
   - **Native-Pixel Adaptive Rendering** in `src/akshara/source/pdf_ingest.py`: inspect `page.get_image_info()` and render 1:1 with embedded JP2 camera sensor pixels (clamped to `2200–3840 px` long edge; `4000 px` on rotated broadsides) instead of blind `zoom = dpi / 72.0` (which downsamples `360 DPI` octavo JP2s by 17% and blows up `img2pdf` pages).
   - **Optical DPI & MRC Split-Layer Detector** in `akshara triage-pdf` (`src/akshara/rubric.py`): report true embedded optical DPI, detect Archive.org MRC split layers / `<220 DPI` derivative PDFs before any paid VLM call, and auto-recommend `MEDIA_RESOLUTION_HIGH` (`C1`) vs. `MEDIA_RESOLUTION_ULTRA_HIGH` (`C2`–`C4`).
   - **One-Command Archive Ingest (`akshara fetch-archive <book_id>`)**: download `<archive_id>.pdf` + `<archive_id>_jp2.zip` + `<archive_id>_scandata.xml` into `sources/` and run `build_originals_pdf` automatically.
2. **First Native Full-Book `gemini-3.8-flash` Canonical Batch Run**:
   - Run full JP2-deblotted `.originals.pdf` extraction on `famines-and-land-assessments` (or a brand-new 5th Indian Economic History volume) using `--kind canonical --batch`, compare against `legacy-full-qwen37-primary-v1` via `akshara diff-runs`, and promote when Rubric score improves from `76.0` $\rightarrow$ `90+`.
3. **Public Deployment Wiring**:
   - Push staged `akshara-library` static bundle + deploy `workers/pr_relay/worker.js` for end-to-end live browser PR creation.

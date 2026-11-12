# Build Topology & Operational Guide (`akshara_new`)

## 1. Focused Module Map (`src/akshara/`)

Instead of 246 scattered modules and 127 standalone scripts, `akshara_new` organizes the entire compiler into **7 cohesive subpackages + top-level CLI, rubric & maintenance (~30 modules)** behind one unified CLI (`akshara`):

| Subpackage | Modules | Responsibility |
| :--- | :--- | :--- |
| `akshara` (top) | `cli`, `rubric`, `maintenance` | Unified 16-command `akshara` CLI (`fetch-archive`, `extract --model`, etc.), deterministic `C1`–`C4` optical-DPI/MRC PDF profiler & 100-Point Edition Quality Rubric scorer, `CATALOG_STATUS.md` portfolio/run ledger (`status`), safe workspace garbage collector (`gc`), and repository/sprawl health check (`doctor`). |
| `akshara.core` | `paths`, `config`, `atomic`, `hashes`, `env`, `schema`, `scripts`, `tags`, `pricing`, `cost`, `run_log` | 5-plane + preview path resolution, TOML book/collection loading (`active_run_id`), inline semantic tag parser (`<i>`/`<b>`/`<sc>`/`<sup>`/`<sub>`/`<unclear>` with vulgar-fraction & Georgian-ordinal guards), Latin/Orientalist/Indic/Perso-Arabic Unicode script tables, fail-closed pricing (`scheduled_rates`), thread-safe `CostLedger`, and live `stderr` + `run.log` + `events.jsonl` progress telemetry (`RunLogger`). |
| `akshara.source` | `archive_originals`, `pdf_ingest`, `sideways_table` | One-command Archive.org `_jp2.zip` + `scandata` `.originals.pdf` builder (handling rotated leaves & blank flyleaves), Native-Pixel Adaptive DPI PyMuPDF page rendering (`1:1` camera px bounded to `2200–3600 px` portrait / `4000 px` landscape) + OCR witness extraction + figure cropping, blank/tissue-guard preflight, and `MinFilter(3)` rule-preserving sideways broadside detection & de-rotation. |
| `akshara.providers` | `base`, `gemini`, `openai_compat` | Native `google-genai` engine (`gemini-3.8-flash`, `gemini-3.6-flash`, `gemini-3.5-flash-lite`, `gemini-4-argon` / `gemini-4-carbon`, archival `BLOCK_NONE` safety settings, Batch API 50% discount + 24h Context Cache TTL, prefix-ordered parts, Files API up to 2 GB, `_THINKING_LEVEL_FLOORS`, 429/503 exponential backoff) + OpenAI-compatible disjoint witness adapter (`qwen_cloud` with `vl_high_resolution_images=True` & `enable_thinking=False`, DeepSeek, OpenRouter). |
| `akshara.extraction` | `normalize`, `line_wraps`, `pipeline`, `legacy_import` | Lean Wire -> `BlockIR` normalization (`[L01]` scanline-marker stripping, `[ymin, xmin, ymax, xmax]` coordinate auto-transposition, binder-signature filtering & monotonic folio interpolation, colonial table promotion), corpus-attested end-of-line dehyphenation, concurrent/batch extraction + Blind Totals Strip Witness + surgical `gemini-4-argon` table adjudication + Selective 2-Page Continuation Arbiter + compact `run_summary.json`, and one-way importer for `../akshara_rebuild/workspace/runs/`. |
| `akshara.validation` | `tables`, `scripts_and_orthography`, `apparatus_and_integrity`, `benchmarks` | `Rs. a. p.` / `£ s. d.` / lakh / subtotal-collapsing table arithmetic + `1`->`I` cell localizer, IAST + Hunterian script & intra-book orthographic drift validator, NFD diacritic-loss rescue veto, apparatus parity, acceptance tiers, and ground-truth benchmark/rerun scorers. |
| `akshara.compiler` | `book_ast`, `collection_portal`, `covers`, `reports`, `render_web`, `render_epub`, `render_print_and_data`, `library_staging` | Single canonical `BookAST` builder -> High-End Editorial Web HTML + Hugo, semantic EPUB 3, Archival Print HTML/PDF, Scholarly Markdown, Dual-Layer Diplomatic + Tidy CSV/JSON datasets (`datapackage.json`), Thematic Collection Portals + Cross-Book Statistical Tables Atlas (`akshara shelf`), SVG/PNG series covers, 3-tier `$0` verification reports (`EDITORIAL_NOTE.md`, `EDITION_REPORT.md`, `PROOFING_BRIEFING.md`), experiment-preview isolation (`workspace/builds/previews/`), and `<50 MB` `akshara-library` release staging. |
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

## 3. Standard Solo-Operator Workflow (All 16 CLI Subcommands)

```bash
# Step 1: Register book in a thematic collection (with Internet Archive ID for JP2 ingest & zero-storage scan streaming)
uv run akshara init-book early-history-tea-industry \
  --title "The Early History of the Tea Industry in North-East India" \
  --author "Harold H. Mann" --year 1918 \
  --collection indian-economic-history \
  --archive-id "cu31924013772441"

# Step 2: One-command Archive.org JP2 + scandata download -> .originals.pdf (or manual prepare-source) & optical-DPI triage
uv run akshara fetch-archive early-history-tea-industry
uv run akshara triage-pdf sources/early-history-tea-industry.originals.pdf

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

## 4. Current Project Status & Next-Session Handoff (`2026-11-12`)

### Completed & Verified (`53 passed` in `pytest -q`, `akshara doctor` `"ok": true`)
- **Clean-Slate 5-Plane Compiler (`src/akshara/`, 32 modules, 18 CLI subcommands)**:
  - `collections/`, `books/`, `sources/`, `workspace/` (`runs/`, `experiments/`, `builds/previews/`), and `library/` cleanly segregated; `--kind experiment`, `--model <provider/model>`, `verify-hotspots`, and partial-page runs never overwrite canonical `library/` or mutate completed `evidence/`.
  - **Zero-Decision Resolution & Archive Ingest**: `akshara fetch-archive <book_id>` downloads Archive.org `_jp2.zip` + `scandata` + `.pdf` and builds verified `.originals.pdf`; `pdf_ingest.py` renders `1:1` native camera pixels (`2200–3600 px` portrait / `4000 px` landscape); `triage-pdf` audits true optical DPI and MRC derivative layers before any paid call.
- **Optimized Frontier VLM Stack, Stage 2.5 Surgical 450-DPI Hotspot Verifier & Spend Safety**:
  - Primary `gemini-3.8-flash` (`MEDIA_RESOLUTION_ULTRA_HIGH`, `thinking_level="low"`, `BLOCK_NONE` archival safety settings, Explicit Context Caching `77–88%` cached input hit rate + Batch API 50% discount on both Stage 2 Primary and Stage 4 Continuation Arbiter with 24h cache TTL) $\rightarrow$ secondary same-API fallback `gemini-3.6-flash` $\rightarrow$ disjoint recitation witness `qwen_cloud/qwen3.7-flash` (`vl_high_resolution_images=True`, `enable_thinking=False`).
  - **Stage 2.5 Surgical 450-DPI Hotspot & Witness Verifier (`akshara verify-hotspots`)**: Combines `$0` OCR-witness numeric & book-singleton proper-noun 1-char diffs, singleton bleed-through diacritic flecks (`compute_singleton_accent_flecks`), and internal `table_row` `tagged_text`-vs-`cells` parity (`compute_table_row_internal_disagreements`) with tight single-row `450 DPI` crops (`pad_norm=3`) and apparatus-band splits.
  - HMSO Bluebook & colonial statistical engine support: mixed vulgar fraction space/numeric preservation (`72 1/2 -> 72.5`, `123 3/7 -> 123.428571`), parenthesized `(a)`..`(z)` table-cell footnote promotion, shared-footnote multi-callout parity, `- - -` leader/spacer column stripping, corpus-attested multi-line cell dehyphenation & single-line GFM pipe-table enforcement, and `rowspan=2` stub subheader alignment.
- **Two-Layer Publishing Architecture & Collection Portals Across All `10/10` Library Editions**:
  - **Layer 1 (Standalone Public-Domain Editions & Master Library Front Door)**: `library/index.html` + per-collection `Editions Shelf` (`library/<collection>/index.html`) + CC0 Download Shelf on every book (`EPUB 3`, typeset `Archival PDF`, `Scholarly Markdown`, `Economic Datasets (CSV · JSON)`, `Living-Book AST (JSON)`, and `Editorial Colophon`).
  - **Layer 2 (Thematic Sub-Projects & Cross-Book Statistical Atlas)**: `akshara shelf` (also auto-triggered by `compile` & `publish`) compiles `tables_atlas.json` (`297` tables / `13,036` Tidy observations in `indian-economic-history`), `sections_index.json`, and unified cross-book Tidy datasets (`datasets/certified_observations.tidy.csv`, `all_observations.tidy.csv`, `datapackage.json`).
  - **Five `100.0 / 100.0` `Source-Certified` Editions (`238` Certified Leaves Across `2` Collections)**:
    1. `early-history-tea-industry` (Harold H. Mann, 1918, `40/40` `P1 -> P2` verified pages, `100.0 / 100.0` Rubric),
    2. `peishwas-diaries-intro` (Mahadev Govind Ranade, 1900, `48/48` `P1 -> P2` verified pages, `100.0 / 100.0` Rubric),
    3. `east-india-exchange-currency-1920` (`Cmd. 626`, India Office, 1920, `8/8` `P1 -> P2` verified pages, `100.0 / 100.0` Rubric),
    4. `truth-about-indian-opium` (G. Graham Dixon, India Office, 1922, `50/50` `P1 -> P2` verified pages, `13` statistical tables, `100.0 / 100.0` Rubric),
    5. `mughal-administration` (Jadunath Sarkar, 1920, `92/92` leaves, `100.0 / 100.0` Rubric),
    alongside `5` `Community` editions (`2,112` pages total — see [`CATALOG_STATUS.md`](../CATALOG_STATUS.md)).

### Queued Next-Session Priorities
1. **Scale `verify-hotspots` & Certification to Mid-Size Monographs (`mughal-administration` 92 pp. & `musalmans-and-money-lenders` 212 pp.)**:
   - Run Stage 2.5 surgical 450-DPI verification on `mughal-administration` (`97.0/100`, 1 hotspot on p. 41) and `musalmans-and-money-lenders` (Thorburn 1886, `indian-economic-history`, `75.0/100`) to continue scaling solo-operator certification.
2. **Certify Epigraphic/Multiscript Benchmark (`palas-of-bengal` — Banerji 1915, 126 pp.)**:
   - Run `verify-hotspots` on `palas-of-bengal` (`77.2/100`) to measure 450-DPI surgical resolution on IAST/Devanagari/Bengali epigraphic hotspots.
3. **Expand the `indian-economic-history` Primary-Source Canon & Living-Book Synthesis**:
   - Curate and ingest the next wave of neglected public-domain Indian economic history monographs/bluebooks via `fetch-archive` + `--batch` extraction (`~$0.003/page`), and build the collection-level `indian-economic-history` Living-Book portal & cross-volume citation/dataset index over `book_ast.json` + `datapackage.json`.

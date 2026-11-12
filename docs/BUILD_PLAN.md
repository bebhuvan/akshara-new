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

### Completed & Verified (`45 passed` in `pytest -q`, `0` ruff errors, `akshara doctor` `"ok": true`)
- **Clean-Slate 5-Plane Compiler (`src/akshara/`, 30 modules, 16 CLI subcommands)**:
  - `collections/`, `books/`, `sources/`, `workspace/` (`runs/`, `experiments/`, `builds/previews/`), and `library/` cleanly segregated; `--kind experiment`, `--model <provider/model>`, and partial-page runs never overwrite canonical `library/`.
  - **Zero-Decision Resolution & Archive Ingest**: `akshara fetch-archive <book_id>` downloads Archive.org `_jp2.zip` + `scandata` + `.pdf` and builds verified `.originals.pdf`; `pdf_ingest.py` renders `1:1` native camera pixels (`2200–3600 px` portrait / `4000 px` landscape); `triage-pdf` audits true optical DPI and MRC derivative layers before any paid call.
- **Optimized Frontier VLM Stack, Batch/Live Quality-Veto Parity & Spend Safety**:
  - Primary `gemini-3.8-flash` (`MEDIA_RESOLUTION_ULTRA_HIGH`, `thinking_level="low"`, `BLOCK_NONE` archival safety settings, Explicit Context Caching `77–88%` cached input hit rate + Batch API 50% discount on both Stage 2 Primary and Stage 4 Continuation Arbiter with 24h cache TTL) $\rightarrow$ secondary same-API fallback `gemini-3.6-flash` $\rightarrow$ disjoint recitation witness `qwen_cloud/qwen3.7-flash` (`vl_high_resolution_images=True`, `enable_thinking=False`).
  - Identical quality vetoes (`csx_mojibake_veto`, `degenerate_repetition_loop`, `catastrophic_prose_omission`) across Live, Batch, and Rescue passes + `$0` post-extraction `suspected_text_omission` validator (`witness_alpha_chars`).
  - Head-to-head 5-model bake-off (`gemini-3.8-flash`, `gemini-3.5-flash-lite`, `qwen3.7-flash`, `qwen3.8-flash`, `deepseek-flash`) confirmed `gemini-3.8-flash` is the sole model combining `100%` diplomatic spelling preservation (`'twentynine'`, `'treament'`) with `100%` statistical table row/numeral fidelity.
- **Unified `BookAST`, Distributed Proofreaders (`P1 -> P2`) Studio & 8-Volume Compiled Catalog**:
  - Eight public-domain Indian history & Indology volumes (`2,054` pages; `$3.0710` cumulative tracked spend) compiled in `library/` across `indian-economic-history` and `general-heritage`: four legacy volumes upgraded at `$0` (`famines-and-land-assessments`, `poverty-and-un-british-rule`, `journey-from-madras-vol-i`, `musalmans-and-money-lenders`) plus four full-book native `gemini-3.8-flash` editions (`early-history-tea-industry` `97.0/100`, `peishwas-diaries-intro` `100.0/100`, `mughal-administration` `97.0/100`, and `palas-of-bengal` `77.2/100` — see [`CATALOG_STATUS.md`](../CATALOG_STATUS.md)).
  - Contributor-ready `[Plate / Map / Illustration: <Title> (p. <folio>, scan leaf <N>)]` markers and `[Unlinked note, p. <folio>]` provenance emitted uniformly across Web HTML, Hugo, EPUB 3, Print HTML, and Markdown; Proofing Studio (`9,771/9,771` clickable prose blocks) ships scan bbox highlight/auto-scroll, `Alt+←/→`/`Alt+H`/`Alt+V` shortcuts, Two-Round `P1 -> P2` sign-offs, multi-page `page_signoffs[]` PR relay support, and `.github/workflows/validate-proposal.yml` CI validation.

### Queued Next-Session Priorities
1. **End-to-End Walkthrough / Source-Certification on `early-history-tea-industry` (`cu31924013772441`, 44 pp.)**:
   - Already registered in `books/early-history-tea-industry/` with verified `sources/early-history-tea-industry.originals.pdf` on disk and live run `g38-canonical-v1` (`97.0/100` Rubric, 1 hotspot on leaf 36 where the 1918 compositor omitted lead numeral slug `21`).
   - Next session can either: (a) walk through/adjudicate leaf 36 + Two-Round `P1 -> P2` proofing in `library/indian-economic-history/early-history-tea-industry/proofing/index.html` (`akshara intake` -> `akshara compile` -> `100.0/100` `Source-Certified`), **or** (b) run a fresh `--batch` extraction (`--run-id g38-batch-v2 --batch`, `~$0.13`) to exercise the full hardened Gemini Batch + Batch Arbiter pipeline end-to-end.
2. **Closed-Loop Surgical VLM Hotspot Adjudicator (Extending Stage 2.5 Beyond Tables so "VLMs Replace the Army")**:
   - Currently Stage 2.5 re-invokes a surgical VLM pass only on `table_total_mismatch` pages, leaving prose/apparatus validator warnings (`footnote_marker_mismatch`, `orthographic_diacritic_drift`, `script_anomaly`, `<unclear>`) in the human queue (`38` hotspots on `palas-of-bengal`).
   - Extend surgical 450-DPI zoomed crop + VLM verification (`~$0.02–$0.08/book`) to automatically re-read those `2–8%` validator-flagged blocks/pages — auto-fixing genuine VLM slips (`Rajput` -> `Rájput` when the acute accent is on the scan) while stamping authentic physical print defects (like Mann p. 36 missing slug `21` or Sarkar p. 41 broken dotless `ı`) as VLM-verified printer anomalies so solo human review takes `<2` minutes per book; evaluate enabling Stage 0 `book_map` (`--book-map`) on `C3`/`C4` polyglot books for book-wide orthographic/chapter context.
3. **Batch-API Re-Extraction of Remaining Legacy Volumes & Public Deployment**:
   - Run `akshara fetch-archive` + `akshara extract --kind canonical --batch` on `journey-from-madras-vol-i` and `poverty-and-un-british-rule` (`95+` Rubric target), then push staged `akshara-library` + deploy `workers/pr_relay/worker.js`.

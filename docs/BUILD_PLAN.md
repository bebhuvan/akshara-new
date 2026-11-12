# Build Topology & Operational Guide (`akshara_new`)

## 1. Focused Module Map (`src/akshara/`)

Instead of 246 scattered modules and 127 standalone scripts, `akshara_new` organizes the entire compiler into **7 cohesive subpackages + top-level CLI, rubric & maintenance (41 modules)** behind one unified CLI (`akshara`):

| Subpackage | Modules | Responsibility |
| :--- | :--- | :--- |
| `akshara` (top) | `cli`, `rubric`, `maintenance` | Unified 19-command `akshara` CLI (`fetch-archive`, `extract --model`, `verify-hotspots`, `validate-edition`, `shelf`, etc.), deterministic `C1`–`C4` optical-DPI/MRC PDF profiler & 100-Point Edition Quality Rubric scorer, `CATALOG_STATUS.md` portfolio/run ledger (`status`), safe workspace garbage collector (`gc`), and repository/sprawl health check (`doctor`). |
| `akshara.core` | `paths`, `config`, `atomic`, `hashes`, `env`, `schema`, `scripts`, `tags`, `pricing`, `cost`, `run_log` | 5-plane + preview path resolution, TOML book/collection loading (`active_run_id`), NFC + presentation-ligature (`U+FB00..U+FB06`) + VLM UTF-8 percent-escape normalization (`hashes`), inline semantic tag parser + HTML/EPUB/TEI serializers (`<i>`/`<b>`/`<sc>`/`<sup>`/`<sub>`/`<unclear>` with vulgar-fraction & Georgian-ordinal guards), Latin/Orientalist/Indic/Perso-Arabic Unicode script tables, fail-closed pricing (`scheduled_rates`), crash-durable `CostLedger`, and live `stderr` + `run.log` + `events.jsonl` progress telemetry (`RunLogger`). |
| `akshara.source` | `archive_originals`, `pdf_ingest`, `sideways_table` | One-command Archive.org `_jp2.zip` + `scandata` `.originals.pdf` builder (handling rotated leaves & blank flyleaves), Native-Pixel Adaptive DPI PyMuPDF page rendering (`1:1` camera px bounded to `2200–3600 px` portrait / `4000 px` landscape) + OCR witness extraction + figure cropping, blank/tissue-guard preflight, and `MinFilter(3)` rule-preserving sideways broadside detection & de-rotation. |
| `akshara.providers` | `base`, `gemini`, `openai_compat` | Native `google-genai` engine (`gemini-3.8-flash`, `gemini-3.6-flash`, `gemini-3.5-flash-lite`, `gemini-4-argon` / `gemini-4-carbon`, archival `BLOCK_NONE` safety settings, streaming sharded Batch API 50% discount + 48h Context Cache TTL, prefix-ordered parts, Files API cleanup, `_THINKING_LEVEL_FLOORS`, 429/503 exponential backoff) + OpenAI-compatible disjoint witness adapter (`qwen_cloud` with `vl_high_resolution_images=True` & `enable_thinking=False`, DeepSeek, OpenRouter). |
| `akshara.extraction` | `normalize`, `line_wraps`, `pipeline`, `hotspot_verifier`, `legacy_import` | Lean Wire -> `BlockIR` normalization (`[L01]` scanline-marker stripping, `[ymin, xmin, ymax, xmax]` coordinate auto-transposition, binder/volume-signature filtering & monotonic folio interpolation, colonial table promotion), witness-excluded corpus-attested end-of-line dehyphenation across prose/lists/captions/indexes, concurrent/batch extraction + Blind Totals Strip Witness + Stage 2.5 450-DPI surgical hotspot verifier (`verify-hotspots`) + Selective 2-Page Continuation Arbiter, and one-way importer for `../akshara_rebuild/workspace/runs/`. |
| `akshara.validation` | `tables`, `scripts_and_orthography`, `apparatus_and_integrity`, `compiled_edition`, `benchmarks` | 2D `colspan`/`rowspan` (`expand_table_grid_2d`) + `Rs. a. p.` / `£ s. d.` / lakh / subtotal-collapsing table arithmetic + `1`->`I` cell localizer, IAST + Hunterian script & intra-book orthographic drift validator, NFD diacritic-loss rescue veto, apparatus parity, 4-tier provenance gates (`blocked` < `community` < `scan_audited` < `source_certified`), post-compile output audit (`validate_compiled_edition`), and ground-truth benchmark/rerun scorers. |
| `akshara.compiler` | `book_ast`, `collection_portal`, `covers`, `reports`, `render_web`, `render_epub`, `render_print_and_data`, `render_tei`, `library_staging` | Single canonical `BookAST` builder (semantic `epigraph`/`list_item`/`#page-N` `index_entry`, vertical-containment `locus`/`gloss` marginalia) -> High-End Editorial Web HTML + Hugo, semantic EPUB 3, Archival Print HTML/PDF, Scholarly Markdown, zero-dependency **TEI P5 XML** (`tei/<book_id>.tei.xml`), Dual-Layer Diplomatic + Two-Up Unpivoted Tidy CSV/JSON datasets (`datapackage.json`), Thematic Collection Portals + Cross-Book Statistical Atlas (`akshara shelf`), SVG/PNG series covers, 3-tier `$0` reports, preview isolation, and `<50 MB` `akshara-library` release staging. |
| `akshara.proofing` | `corrections`, `proofing_site` | Book-scoped anchor-matched correction replay + shared post-correction block pipeline (`prepare_post_correction_blocks`), page-scoped `proof_ledger.json`, `akshara intake` CLI, and zero-storage Internet Archive scan-streaming static Proofing Studio (`pages/pNNNN.json` lazy shards, clickable `margin_notes`/`list_item`/`epigraph`/`index_entry`, + interactive **Field Guide & Missions** `<dialog>`) integrated with `workers/pr_relay/worker.js`. |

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

## 3. Standard Solo-Operator Workflow (All 19 CLI Subcommands)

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

# Step 4: Run canonical extraction (Batch API 50% off + Explicit Context Cache), optional Stage 2.5 hotspot verify, or import legacy run
uv run akshara extract famines-and-land-assessments \
  --kind canonical --run-id g38-batch-v1 --batch --cost-ceiling-usd 2.50
uv run akshara verify-hotspots famines-and-land-assessments --verify-id surgical-verify-v1 --cost-ceiling-usd 0.05
# (Optional legacy import: uv run akshara import-legacy famines-and-land-assessments --legacy-run ...)

# Step 5: Compare two runs or score against adjudicated table ground truth
uv run akshara diff-runs famines-and-land-assessments --old-run legacy-full-qwen37-primary-v1 --new-run g38-batch-v1
uv run akshara benchmark poverty-and-un-british-rule --run-id g38-ultra-p501 \
  --ground-truth benchmarks/naoroji_p501_table.ground_truth.json

# Step 6: Compile all formats (Web, EPUB 3, PDF, Markdown, TEI P5 XML, CSVs) + Proofing Studio + Collection Shelves + Strict Audit
uv run akshara compile famines-and-land-assessments --run-id g38-batch-v1 --set-active
uv run akshara rubric famines-and-land-assessments
uv run akshara proof-site famines-and-land-assessments
uv run akshara shelf
uv run akshara validate-edition --all --strict-shelf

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

### Completed & Verified (`67 passed` in `pytest -q`, `validate-edition --all --strict-shelf` `valid: true`, `akshara doctor` `"ok": true`)
- **Clean-Slate 5-Plane Compiler (`src/akshara/`, 41 modules, 19 CLI subcommands, 5 Python dependencies)**:
  - `collections/`, `books/`, `sources/`, `workspace/` (`runs/`, `experiments/`, `builds/previews/`), and `library/` cleanly segregated; `--kind experiment`, `--model <provider/model>`, `verify-hotspots`, and partial-page runs never overwrite canonical `library/` or mutate completed `evidence/`.
  - **Zero-Decision Resolution, Multi-Shard Batch & Concurrency Hardening**: `akshara fetch-archive <book_id>` builds verified `.originals.pdf` from `_jp2.zip` + `scandata`; `pdf_ingest.py` renders `1:1` native camera pixels (`2200–3600 px` portrait / `4000 px` landscape, immutable `.oriented.png` for sideways transpositions); `gemini.py` streams `<= 450 MiB` JSONL shards with 48h cache TTL + Files API cleanup, `cost_ledger.jsonl` crash recovery, and `run.lock` / `.portal.lock` flock safety.
- **Generalizable Archival Typography, Apparatus, Marginalia & Multi-Format Compiler**:
  - Presentation ligatures (`U+FB00..U+FB06`) decompose and VLM multi-byte UTF-8 percent-escapes decode inside `nfc_text()` while keeping lexical `æ`, `œ`, `ſ`, and IAST/Hunterian diacritics 100% diplomatic; witness-excluded corpus dehyphenation joins soft wraps across `body`, `blockquote`, `footnote`, `list_item`, `caption`, `epigraph`, `index_entry`, and `toc_entry` while preserving genuine English, Perso-Arabic clitic, and fiscal/material compounds.
  - Semantic `epigraph`, grouped `list_item`, and `#page-N`-linked `index_entry` nodes, plus vertical-containment shoulder/margin anchoring (`_margin_vertical_distance`) with `locus` (`[p. 42a]`, `fol. 14b`, `A.D. 1030`) vs `gloss` styling for complex Orientalist layouts (e.g. Sachau's *Alberuni's India*).
- **Two-Layer Publishing Architecture Across All `11/11` Library Editions (`2,454` Pages, `296` Tables, `12,794` Tidy Observations)**:
  - Every volume exports **Web HTML**, **Hugo**, **EPUB 3** (progressive JPEG + `cover.png`), **Archival PDF**, **Scholarly Markdown**, **TEI P5 XML** (`tei/<book_id>.tei.xml`), **2D Rectangular Diplomatic & Two-Up Unpivoted Tidy CSV/JSON Datasets** (`datapackage.json`), and a **Zero-Storage Static Proofing Studio**, all gated by `validate_compiled_edition`.
  - **Honest 4-Tier Portfolio (`0` Blocked, `5` `Scan-Audited` at `100.0/100`, `6` `Community` — see [`CATALOG_STATUS.md`](../CATALOG_STATUS.md))**:
    1. `early-history-tea-industry` (Harold H. Mann, 1918, `44` pp., `100.0/100`, `scan_audited`),
    2. `peishwas-diaries-intro` (Mahadev Govind Ranade, 1900, `48` pp., `100.0/100`, `scan_audited`),
    3. `east-india-exchange-currency-1920` (`Cmd. 626`, India Office, 1920, `8` pp., `100.0/100`, `scan_audited`),
    4. `truth-about-indian-opium` (G. Graham Dixon, India Office, 1922, `50` pp., `100.0/100`, `scan_audited`),
    5. `mughal-administration` (Jadunath Sarkar, 1920, `92` pp., `100.0/100`, `scan_audited`),
    6. `periplus-erythraean-sea` (Wilfred H. Schoff, 1912, `342` pp., `34` plates/maps, `100.0/100`, `community`),
    alongside `palas-of-bengal` (`80.2/100`), `famines-and-land-assessments` (`71.0/100`), `musalmans-and-money-lenders` (`62.0/100`), `journey-from-madras-vol-i` (`60.0/100`), and `poverty-and-un-british-rule` (`59.0/100`).

### Queued Next-Session Priorities
1. **Ingest & Extract Next Priority Volume (Curated via `akshara_radar` or Marginalia-Heavy Orientalist Classics like Sachau's *Alberuni's India*)**:
   - Register via `akshara init-book`, fetch clean `_jp2.zip` via `akshara fetch-archive`, validate an 8–12 page `--kind experiment` canary, and run full `--kind canonical --batch` extraction.
2. **Surgical 450-DPI Hotspot Pass on Remaining `Community` Volumes (`palas-of-bengal` 126 pp. & `musalmans-and-money-lenders` 216 pp.)**:
   - Run `akshara verify-hotspots` to resolve remaining footnote/table hotspots toward `scan_audited` (`>= 96/100`), while open Proofing Studios gather independent `P1 -> P2` human sign-offs toward `source_certified`.

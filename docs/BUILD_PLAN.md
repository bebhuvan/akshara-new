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

## 3. Standard Solo-Operator Workflow (CLI Subcommands)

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

## 4. Current Status (2026-11-13): what the exam says is weakest, and what to fix next

Measured on the fixed 54-page exam (`benchmarks/exam/`, `akshara benchmark --exam`), primary read only,
answer keys checked by AI against the scans (not yet by a person). Error rates, lower is better.

**Model comparison** (54 pages each; cost of one live read of all 54 pages):

| Reader | Cost | Pages read | Wrong diacritics | Diacritic words altered | Notes |
|---|---|---|---|---|---|
| gemini-4-hydrogen | $2.42 | 54 | 3% | 3.4% | Best reader overall |
| gemini-3.8-flash | $0.88 | 54 | 5% | 6.0% | Slightly better on tables and plates |
| qwen3.7-flash | $0.22 | 44 | 15-19% | ~20% | Folds ṁ to m, adds marks |
| qwen3.8-flash | $0.15 | 34 | 13-50% | ~20% | Many empty/invalid replies |
| deepseek-flash | $0.86 | 33 | 46-84% | 25% | Modernizes: `bar-ámad-navisán` -> `bar-āmad-navīsān`; often truncates |

"Wrong diacritics" counts pages a reader failed on as total misses; "diacritic words altered" counts
only the words a reader returned, so it isolates folding and modernizing.

**Weakest, in order** (best Gemini figures):
1. Statistical tables: 25-28% of cells wrong, 8-9% of characters. Some of this is contested answer-key
   convention (hyphen vs en dash in ranges, ditto marks), which needs a person to settle.
2. "Continues on the next page" flags: wrong about as often as they are right (Hydrogen worse than Flash).
3. Block types on Indic/Arabic pages: 24-30% wrong (colophon lines and side-heads typed as body).
4. Diacritics: 3% (Hydrogen) to 5% (Flash) of marked letters wrong, mostly Sanskrit anusvāra (ṁ vs ṃ vs m)
   and acute vs macron in 19th-century spellings.
5. Italics/small caps: 12-20% of styled words wrong.
6. Plates and maps: about 10% of caption/legend characters (partly unreadable small map text).
Footnote callout-to-note linking: no errors with either Gemini.

**Fix next, in order:**
1. Decide the primary reader: Hydrogen cuts diacritic errors by about 40% at about 2.7x Flash's cost
   (about $0.045 vs $0.016 per page live; Batch halves both). This is Bhuvanesh's call.
2. Have a person settle the three lowest-confidence answer keys (Dutt p. 314 digits, Buchanan map p. 21,
   Elliot V Persian p. 305) and the table conventions, then promote checked pages to `human_verified`.
3. Re-run the exam with the full pipeline (table double-check, Argon adjudicator, continuation arbiter)
   to measure whether those stages actually fix items 1-3, before paying for them on whole books.
4. Stop trusting model continuation flags; let the compiler/arbiter decide and score it on the exam.
5. Use Flash as a cross-reader on Hydrogen output only to flag spots for a look at the scan
   (26% of its flags are real errors; it catches 44% of Hydrogen's word errors). Never use DeepSeek or
   Qwen text; their flags are about 90% noise.
6. Split the six source files over 1,000 lines (`akshara size-budget`), then turn on `--fail`.

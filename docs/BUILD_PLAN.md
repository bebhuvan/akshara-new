# Build Topology & Operational Guide (`akshara_new`)

## 1. Focused Module Map (`src/akshara/`)

Instead of 246 scattered modules and 127 standalone scripts, `akshara_new` organizes the entire compiler into **9 cohesive subpackages + top-level CLI, rubric, size budget & maintenance** (strict 12-rank acyclic DAG, `D92`) behind one unified CLI (`akshara`), mirrored by **`tests/{core,source,extraction,validation,compiler,proofing,governance}/`** while keeping active `reviews/*.md <= 5` (completed briefs archived in `reviews/archive/`):

| Subpackage | Modules | Responsibility |
| :--- | :--- | :--- |
| `akshara` (top) | `cli`, `rubric`, `maintenance`, `size_budget` | Unified `akshara` CLI (`uv run akshara --help` lists every command) (`fetch-archive`, `extract --model`, `verify-hotspots`, `review-sheets`, `record-rereads`, `record-scan-checks`, `validate-edition`, `shelf`, `books`, `benchmark --corpus`, `size-budget --fail`, etc.), deterministic `C1`–`C4` optical-DPI/MRC PDF profiler & 100-Point Edition Quality Rubric scorer, `CATALOG_STATUS.md` digitized/queued catalog (`status`, `books`), safe workspace garbage collector (`gc`), and repository/sprawl health check (`doctor`). |
| `akshara.core` | `paths`, `config`, `atomic`, `hashes`, `env`, `schema`, `scripts`, `tags`, `pricing`, `cost`, `run_log`, `reader_profiles`, `cli_parser` | 5-plane + preview path resolution, TOML book/collection loading (`active_run_id`), declarative `reader_profile` routing, NFC + presentation-ligature (`U+FB00..U+FB06`) + VLM UTF-8 percent-escape normalization (`hashes`), inline semantic tag parser + HTML/EPUB/TEI serializers (`<i>`/`<b>`/`<sc>`/`<sup>`/`<sub>`/`<unclear>`), Unicode script tables, fail-closed pricing (`scheduled_rates`), crash-durable `CostLedger`, and live `RunLogger`. |
| `akshara.ir` | `types`, `wire_text`, `folios`, `block_upgrades`, `colonial_numbers`, `line_wraps`, `line_wrap_lexicons`, `hyphen_policy`, `table_grid`, `apparatus_order`, `ledger_hashes`, `ast_shapes` | Closed `ReviewCategory`/`TypedDict` contracts, pure `[L01]`/control-char wire cleanup, monotonic folio interpolation, colonial table promotion & numeral parsing, corpus-attested end-of-line dehyphenation, 2D `colspan`/`rowspan` grid expansion, and cryptographic page-text/ledger hashing (`0` disk/PDF I/O, Zone A). |
| `akshara.source` | `archive_originals`, `pdf_ingest`, `sideways_table`, `scan_record`, `witness_io` | One-command Archive.org `_jp2.zip` + `scandata` `.originals.pdf` builder, Native-Pixel Adaptive DPI PyMuPDF page rendering (`1:1` camera px bounded to `2200–3600 px` portrait / `4000 px` landscape) + OCR witness extraction + figure cropping, blank/tissue-guard preflight, and `MinFilter(3)` rule-preserving sideways broadside detection & de-rotation. |
| `akshara.providers` | `base`, `gemini`, `openai_compat`, `anthropic` | Native `google-genai` engine (`gemini-3.8-flash`, `gemini-4-hydrogen`, `gemini-4-neon`, archival `BLOCK_NONE` safety settings, streaming sharded Batch API 50% discount + Context Cache TTL, prefix-ordered parts, Files API cleanup, `_THINKING_LEVEL_FLOORS`, 429/503 exponential backoff), disjoint witness adapters (`qwen_cloud`, DeepSeek, OpenRouter), and Anthropic Message Batches adapter (`D91`). |
| `akshara.validation` | `tables`, `table_visuals`, `colonial_numbers`, `scripts_and_orthography`, `rare_characters`, `apparatus_and_integrity`, `assembly_integrity`, `compiled_edition`, `compiled_edition_surfaces` | 2D `colspan`/`rowspan` + `Rs. a. p.` / `£ s. d.` / lakh / subtotal-collapsing table arithmetic + `1`->`I` cell localizer, IAST + Hunterian script & intra-book orthographic drift validator, NFD diacritic-loss rescue veto, apparatus & block-conservation parity, 4-tier provenance gates (`blocked` < `community` < `machine_checked` < `source_certified`), and post-compile output audit (`validate_compiled_edition`). |
| `akshara.proofing` | `corrections`, `ledger`, `human_pages`, `proofing_shards`, `review_sheets`, `plate_sheet`, `passport` | Book-scoped anchor-matched correction replay + lossless `books/<id>/human_pages/pNNNN.json` (`D43`) + headless shard exporter (`proofing_shards`, `D44`) + shared post-correction block pipeline (`prepare_post_correction_blocks`), page-scoped `proof_ledger.json`, `intake` / `intake-proofs` / `signoff-page` / `export-proofing-shards` CLIs, `$0` contact sheets (`review-sheets`, `review-plates`), and `$0` 1-page Book Passports (`passport`, `D83`). |
| `akshara.compiler` | `book_ast`, `section_assembler`, `chapter_map`, `toc_anchoring`, `ast_note_linking`, `collection_portal`, `portal_views`, `portal_assets`, `covers`, `taxonomy`, `reports`, `inline_markers`, `reading_edition`, `reading_html`, `house_type`, `render_web`, `render_hugo`, `render_epub`, `render_typst`, `render_onepage`, `render_markdown`, `render_datasets`, `render_tei`, `library_staging` | Single canonical `BookAST` builder + decoupled leaf renderers (`0` `render_* -> render_*` imports): Editorial Web HTML + Hugo, semantic EPUB 3, Typst print PDF and one-page HTML in EB Garamond (`D61`), Scholarly Markdown, zero-dependency **TEI P5 XML** (`tei/<book_id>.tei.xml`), Diplomatic + Tidy CSV/JSON datasets (`datapackage.json`), Collection Portals (`akshara shelf`), SVG/WebP covers, `taxonomy-v1`, 3-tier `$0` reports, and `<50 MB` `akshara-library` staging. |
| `akshara.extraction` | `normalize`, `spelling_note`, `pipeline`, `batch_runner`, `live_runner`, `page_requests`, `page_rescue`, `rescue_policy`, `book_map_and_witness`, `table_witness`, `continuation_arbiter`, `hotspot_verifier`, `hotspot_detectors`, `hotspot_zoom_helpers`, `post_assembly_audit`, `legacy_import` | Zone B Lean Wire -> `BlockIR` normalization, concurrent/batch extraction + Blind Totals Strip Witness + Stage 2.5 450-DPI surgical hotspot verifier (`verify-hotspots`) + Selective 2-Page Continuation Arbiter + post-assembly structural audit (`audit-book`), and legacy run importer. |
| `akshara.qa` | `exam`, `exam_layouts`, `exam_runner`, `exam_import`, `benchmarks`, `assembly_key`, `corpus_replay` | Fixed 54-page hard-page exam (`exam-v1`), 47-spread Assembly Answer Key (`benchmark --assembly-key`), and `$0` full-corpus replay + zero-firing heuristic telemetry (`benchmark --corpus`). |

---

## 2. JSON Schemas (`schemas/`) & Prompts (`prompts/`)

### Schemas (`schemas/`)
1. `page_extract_wire.schema.json` — Lean VLM observation wire contract (structured 2D `cells[]`, inline tags, `continues_from_prev` / `continues_to_next`).
2. `continuation_arbiter.schema.json` — Unified 2-page continuation & same-page apparatus linking contract.
3. `book_map.schema.json` — Whole-PDF structural & orthographic advisory pass contract.
4. `block_ir.schema.json` — Normalized `BlockIR` & page evidence contract.
5. `book_ast.schema.json` — Canonical assembled `BookAST` contract.
6. `correction_and_proof.schema.json` — Anchor-matched corrections & page-scoped `proof_ledger.json` contract.
7. `human_page.schema.json` — One person's lossless proofread of a page (`books/<id>/corrections/human_pages/`).
8. `post_assembly_structural_audit.schema.json` — `akshara audit-book` structural findings (D49).
9. `tei_all.rng` — TEI P5 RelaxNG schema used to validate TEI output.

### Prompts (`prompts/`)
1. `page_extract_system.md` — Cached archival transcription constitution & orthographic preservation laws.
2. `page_extract.md` — Primary observation handbook (2D tables, apparatus, `[L01]` scanline anti-recitation prefixing, marginalia filtering).
3. `recitation_retry.md` — Line-indexed documentary inventory retry prompt for verbatim public-domain passages.
4. `crop_recheck.md` — 450-DPI Blind Totals Strip & isolated cell verification prompt.
5. `table_adjudicate.md` — Closed-loop surgical table re-inspection prompt (`gemini-4-neon`, `thinking_level=low`, `65536` max tokens).
6. `continuation_and_apparatus.md` — Selective 2-page split-footnote, multi-page table, and sidenote linker prompt.
7. `book_map.md` — Whole-PDF structural & orthographic survey prompt (`client.files.upload`).
8. `post_assembly_structural_audit.md` — `audit-book` Pass A: whole-book structure check from a digest of flagged spots (D49).
9. `post_assembly_crop_adjudicate.md` — `audit-book` Pass B: close-up scan crops of flagged spots (D49).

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

# Step 6: Compile all formats (Web, EPUB 3, PDF, Markdown, TEI P5 XML, CSVs) + $0 Review Sheets + Proofing Studio + Strict Audit
uv run akshara compile famines-and-land-assessments --run-id g38-batch-v1 --set-active
uv run akshara rubric famines-and-land-assessments
uv run akshara review-sheets famines-and-land-assessments
uv run akshara export-proofing-shards famines-and-land-assessments
uv run akshara shelf
uv run akshara validate-edition --all --strict-shelf

# Step 7: Ingest community proofreading proposals & stage <50MB public akshara-library bundle
uv run akshara intake famines-and-land-assessments --proposal path/to/proposal.json
uv run akshara publish famines-and-land-assessments --staging-dir workspace/builds/public_stage

# Step 8: Instant book finder, portfolio observability (`CATALOG_STATUS.md`), repo health, & safe disk cleanup
uv run akshara books [query]
uv run akshara benchmark --corpus
uv run akshara status
uv run akshara doctor
uv run akshara gc          # dry-run preview; pass --apply to delete regenerable PNG renders
```

---

## 4. How a new book is done

**State.** Live numbers (books, tiers, pages, spend) are generated in [`CATALOG_STATUS.md`](../CATALOG_STATUS.md) by `uv run akshara status`; they are deliberately not copied here (they go stale).

**Readers** (`DECISIONS.md` D28; the profile is a default, not a law):
- `english_prose` -> `gemini-3.8-flash`; `transliteration` / `indic_script` / `tables` -> `gemini-4-hydrogen`.
- Books in a simplified transliteration get a two-reader canary first (`D28`); rescue uses `gemini-4-neon` -> `gemini-3.8-flash` (`D46`).
- Non-Gemini readers never supply text (`D9`, `D24`, `D27`).

**Loop 1 Book Conveyor (single source of truth):** Follow the [`akshara-book`](../.claude/skills/akshara-book/SKILL.md) skill end-to-end (rights & JP2 check -> `init-book` / `fetch-archive` / `fetch-scan-record` -> cost-capped 10-page canary -> Batch `--set-active` compile -> `uv run akshara passport <book_id>` + `review-sheets` + `verify-hotspots` -> `SHIP` / `HOLD` / `QUARANTINE_FOR_LOOP_2` without editing `src/akshara/`, `prompts/`, or `schemas/`).

**Code size & complexity (`D52`, `D92`).** Every file in `src/akshara/` is capped at **1,000 lines** (`akshara size-budget --fail`; `config/size_ratchet.json` is `{}`), every function is capped at **McCabe complexity <= 25** (`ruff check`), and static types across `src`, `tests`, and `benchmarks` are checked by `ty check` inside `./verify`. When touching a large file, split cohesive passes into focused modules so headroom stays generous.

**Candidate status for the Indian economic history collection** (`reviews/archive/2026-11-18-master-canon-110-books-economic-and-general-heritage.md`, checked 2026-11-19).
1. Already compiled in `akshara_new`: all 12 volumes of *The English Factories in India* (`vol-01..vol-12`), Shafaat Ahmad Khan (*The East India Trade in the 17th Century*, 100.0), Dutt's *Early British Rule* (100.0) & *Victorian Age* (95.5), Lajpat Rai's *England's Debt to India* (99.0), and Moreland's *India at the Death of Akbar* (100.0).
2. Registered and awaiting next wave (`--kind experiment` canary -> `--kind canonical --batch`): `land-systems-british-india-vol-1` (Baden-Powell 1892), `early-revenue-history-bengal-fifth-report` (F. D. Ascoli 1917 — check Ascoli's death year before treating as PD in India), and 30 additional registered volumes (`CATALOG_STATUS.md`).

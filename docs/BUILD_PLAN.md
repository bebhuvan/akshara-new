# Build Topology & Operational Guide (`akshara_new`)

## 1. Focused Module Map (`src/akshara/`)

Instead of 246 scattered modules and 127 standalone scripts, `akshara_new` organizes the entire compiler into **7 cohesive subpackages + top-level CLI, rubric, size budget & maintenance ** behind one unified CLI (`akshara`), mirrored 1-for-1 by **`tests/{core,source,extraction,validation,compiler,proofing,governance}/`** (`25` subsystem test modules + `tests/conftest.py`) while keeping active `reviews/*.md <= 5` (completed briefs archived in `reviews/archive/`):

| Subpackage | Modules | Responsibility |
| :--- | :--- | :--- |
| `akshara` (top) | `cli`, `rubric`, `maintenance`, `size_budget` | Unified `akshara` CLI (`uv run akshara --help` lists every command) (`fetch-archive`, `extract --model`, `verify-hotspots`, `review-sheets`, `record-rereads`, `record-scan-checks`, `validate-edition`, `shelf`, `books`, `benchmark --corpus`, `size-budget`, etc.), deterministic `C1`–`C4` optical-DPI/MRC PDF profiler & 100-Point Edition Quality Rubric scorer, `CATALOG_STATUS.md` digitized/queued catalog (`status`, `books`), safe workspace garbage collector (`gc`), and repository/sprawl health check (`doctor`). |
| `akshara.core` | `paths`, `config`, `atomic`, `hashes`, `env`, `schema`, `scripts`, `tags`, `pricing`, `cost`, `run_log` | 5-plane + preview path resolution, TOML book/collection loading (`active_run_id`), NFC + presentation-ligature (`U+FB00..U+FB06`) + VLM UTF-8 percent-escape normalization (`hashes`), inline semantic tag parser + HTML/EPUB/TEI serializers (`<i>`/`<b>`/`<sc>`/`<sup>`/`<sub>`/`<unclear>` with vulgar-fraction & Georgian-ordinal guards), Latin/Orientalist/Indic/Perso-Arabic Unicode script tables, fail-closed pricing (`scheduled_rates`), crash-durable `CostLedger`, and live `stderr` + `run.log` + `events.jsonl` progress telemetry (`RunLogger`). |
| `akshara.source` | `archive_originals`, `pdf_ingest`, `sideways_table` | One-command Archive.org `_jp2.zip` + `scandata` `.originals.pdf` builder (handling rotated leaves & blank flyleaves), Native-Pixel Adaptive DPI PyMuPDF page rendering (`1:1` camera px bounded to `2200–3600 px` portrait / `4000 px` landscape) + OCR witness extraction + figure cropping, blank/tissue-guard preflight, and `MinFilter(3)` rule-preserving sideways broadside detection & de-rotation. |
| `akshara.providers` | `base`, `gemini`, `openai_compat`, `anthropic` | Native `google-genai` engine (`gemini-3.8-flash`, `gemini-4-hydrogen`, `gemini-4-neon`, `gemini-3.6-flash`, `gemini-3.5-flash-lite`, archival `BLOCK_NONE` safety settings, streaming sharded Batch API 50% discount + Context Cache TTL, prefix-ordered parts, Files API cleanup, `_THINKING_LEVEL_FLOORS`, 429/503 exponential backoff), disjoint witness adapters (`qwen_cloud`, DeepSeek, OpenRouter), and quarantined `anthropic` benchmark adapter. |
| `akshara.extraction` | `normalize`, `line_wraps`, `wire_text`, `reader_profiles`, `spelling_note`, `pipeline`, `hotspot_verifier`, `legacy_import` | Lean Wire -> `BlockIR` normalization (`[L01]` scanline-marker stripping, `[ymin, xmin, ymax, xmax]` coordinate auto-transposition, binder/volume-signature filtering & monotonic folio interpolation, colonial table promotion), witness-excluded corpus-attested end-of-line dehyphenation across prose/lists/captions/indexes, concurrent/batch extraction + Blind Totals Strip Witness + Stage 2.5 450-DPI surgical hotspot verifier (`verify-hotspots`) + Selective 2-Page Continuation Arbiter, and one-way importer for `../akshara_rebuild/workspace/runs/`. |
| `akshara.validation` | `tables`, `scripts_and_orthography`, `rare_characters`, `apparatus_and_integrity`, `compiled_edition`, `benchmarks`, `corpus_replay`, `exam`, `exam_layouts`, `exam_runner` | 2D `colspan`/`rowspan` (`expand_table_grid_2d`) + `Rs. a. p.` / `£ s. d.` / lakh / subtotal-collapsing table arithmetic + `1`->`I` cell localizer, IAST + Hunterian script & intra-book orthographic drift validator, NFD diacritic-loss rescue veto, apparatus parity, 4-tier provenance gates (`blocked` < `community` < `machine_checked` < `source_certified`), post-compile output audit (`validate_compiled_edition`), `$0` full-corpus replay gate (`corpus_replay`), and hard-page exam / benchmark scorers. |
| `akshara.compiler` | `book_ast`, `collection_portal`, `covers`, `taxonomy`, `reader_statement`, `reports`, `render_web`, `render_epub`, `reading_edition`, `reading_html`, `render_typst`, `render_onepage`, `house_type`, `render_print_and_data`, `render_datasets`, `render_tei`, `library_staging` | Single canonical `BookAST` builder (semantic `epigraph`/`list_item`/`#page-N` `index_entry`, vertical-containment `locus`/`gloss` marginalia) -> High-End Editorial Web HTML + Hugo, semantic EPUB 3, Typst print PDF and one-page HTML in EB Garamond (D61), Scholarly Markdown, zero-dependency **TEI P5 XML** (`tei/<book_id>.tei.xml`), Dual-Layer Diplomatic + Two-Up Unpivoted Tidy CSV/JSON datasets (`datapackage.json`), Thematic Collection Portals + Cross-Book Statistical Atlas (`akshara shelf`), SVG/PNG series covers, `taxonomy-v1` & reader statements, 3-tier `$0` reports, preview isolation, and `<50 MB` `akshara-library` release staging. |
| `akshara.proofing` | `corrections`, `human_pages`, `proofing_shards`, `review_sheets` | Book-scoped anchor-matched correction replay + lossless `books/<id>/human_pages/pNNNN.json` (`D43`) + headless shard exporter (`proofing_shards`, `D44`) + shared post-correction block pipeline (`prepare_post_correction_blocks`), page-scoped `proof_ledger.json`, `akshara intake` / `intake-proofs` / `signoff-page` / `export-proofing-shards` CLIs, and `$0` numbered 400-DPI visual contact sheets (`akshara review-sheets`). |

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
5. `table_adjudicate.md` — Closed-loop surgical table re-inspection prompt (`gemini-4-argon`, `thinking_level=low`, `65536` max tokens).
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
- `english_prose` -> gemini-3.8-flash; `transliteration` / `indic_script` / `tables` -> gemini-4-hydrogen.
- Books in a simplified transliteration get a two-reader canary first (Smith: Flash matched the print 20:10).
- Qwen, DeepSeek and Claude never supply text (D9, D24, D27).

**A new book, step by step** (ask Bhuvanesh before each paid step, with a figure):
1. Rights (India life+60, US pre-1930 or other PD status, UK life+70) and scan: archive.org item with a
   `_jp2.zip`, page count, ppi, access not restricted. Radar (`../akshara_radar`, `data/radar.db`) lists scored
   candidates. Free.
2. `akshara init-book` (book.toml: profile with a one-line reason, taxonomy), then `akshara fetch-archive`
   (downloads JP2s, builds `.originals.pdf`, checks every page matches). Free; the download needs his OK. Then `akshara fetch-scan-record` (the Internet Archive's record of the scan, for the source page every reading form opens with; D61).
3. Canary: 10 hand-picked content pages (dense notes, accents, a table, the index), both readers, `--kind
   experiment`. Diff accents/figures, crop every disagreement from the originals PDF, judge on the scan. ~$0.65.
4. Full read: `akshara extract <book> --kind canonical --batch --cost-ceiling-usd <cap>`. Flash ~$0.007/page,
   Hydrogen ~$0.02/page in batch. Then set `active_run_id` and `akshara compile`.
5. `akshara verify-hotspots` (cap ~$1.50): close-up re-reads of flagged spots. Check every proposal on the scan
   before `akshara intake`; re-label verdicts honestly if needed (D29).
6. Review every open item on the scan (`uv run akshara review-sheets <book>` builds the numbered 400-DPI contact sheet automatically): Reading slips
   become corrections (`books/<id>/corrections/canonical.json`); printer's own spellings go in
   `books/<id>/scan_checks/<date>.json` and `akshara record-scan-checks` (D30). Recompile, `./verify`, commit.
   Expect a 55–75 first pass rising to the 80s (Smith 54.8 -> 83.8).

**Code size.** Files already over 1,000 lines may shrink but never grow (`config/size_ratchet.json`, enforced by `./verify`; D52). Split them when a change touches them, as done for `compiler/margin_notes.py` and `proofing/ledger.py`.

**Candidate status for the Indian economic history collection** (`reviews/archive/2026-11-18-master-canon-110-books-economic-and-general-heritage.md`, checked 2026-11-19).
1. Already compiled in `akshara_new`: all 12 volumes of *The English Factories in India* (`vol-01..vol-12`), Shafaat Ahmad Khan (*The East India Trade in the 17th Century*, 100.0), Dutt's *Early British Rule* (100.0) & *Victorian Age* (95.5), Lajpat Rai's *England's Debt to India* (99.0), and Moreland's *India at the Death of Akbar* (100.0).
2. Registered and awaiting next wave (`--kind experiment` canary -> `--kind canonical --batch`): `land-systems-british-india-vol-1` (Baden-Powell 1892), `early-revenue-history-bengal-fifth-report` (F. D. Ascoli 1917 — check Ascoli's death year before treating as PD in India), and 30 additional registered volumes (`CATALOG_STATUS.md`).

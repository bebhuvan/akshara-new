# Akshara Architecture (`akshara_new`)

## 1. System Overview

```mermaid
flowchart TD
    subgraph P1["Plane 1: Immutable Sources & Book State"]
        PDF["sources/<book_id>.originals.pdf\n(JP2 De-Blotted + Embedded OCR Witness)"]
        BOOK["books/<book_id>/\nbook.toml | chapter_map.json\ncorrections/*.json | proof_ledger.json"]
        COLL["collections/<name>.toml\n(e.g. indian-economic-history.toml)"]
    end

    subgraph P2["Plane 2: Gemini-Optimized Extraction Pipeline"]
        PRE["Deterministic Preflight\n(Blank/Tissue-Guard, Skew, Sideways Rules, BookMap via Files API)"]
        EXT["Primary Extraction (Gemini 3.8 Flash / 3.5 Flash-Lite)\nExplicit Context Cache + Batch API (50% Off)\nLean Observation Wire + [L01] Anti-Recitation"]
        RES["Targeted Rescue & Table Totals Strip Witness\n(Gemini 3.6 Flash, Gemini 4 Argon Table Adjudicator,\nBlind 450-DPI Totals Strip)"]
        ARB["Selective 2-Page Continuation & Apparatus Arbiter\n(Split Footnotes, Multi-Page Tables, Margin Sidenotes)"]
    end

    subgraph P3["Plane 3: Typed IR & Deterministic Validators"]
        IR["Normalized BlockIR + Corpus Line-Wrap Dehyphenator"]
        VAL["Validators: Table Arithmetic (Rs.a.p. / £.s.d. / Lakhs / 1->I),\nIAST + Hunterian Script & Orthographic Drift, Apparatus Parity"]
    end

    subgraph P4["Plane 4: Unified BookAST, Multi-Format Renderers & Output Gate"]
        AST["Canonical BookAST\n(Replays Anchor-Matched Corrections, Headings H1-H3,\nCross-Page Footnotes/Tables, Cropped Figures, [p. N] Folios)"]
        WEB["Editorial Web HTML + Hugo\n(Glassmorphic Scan Drawer + Diacritic Search)"]
        EPUB["Semantic EPUB 3\n(OPF + Pop-up Notes + Progressive JPEG ZIP_STORED)"]
        PRINT["Archival Print HTML / PDF / Markdown\n(Noto Polyglot Stack + Landscape Broadsides)"]
        TEI["TEI P5 XML (tei/<book_id>.tei.xml)\n(Archival Preservation + Pandoc/DOCX Ready)"]
        CSV["2D Rectangular Diplomatic & Two-Up Unpivoted Tidy Datasets\n+ Frictionless datapackage.json"]
        PROOF["Static Proofing Site (#page-N Deep Links)\n+ Stateless Cloudflare Worker PR Relay"]
        GATE["Post-Compile Output Validator\n(validate_compiled_edition: Zero 404s / Valid XML & TEI / Rectangular CSVs)"]
    end

    PDF --> PRE
    BOOK --> PRE
    COLL --> PRE
    PRE --> EXT --> RES --> ARB --> IR --> VAL --> AST
    BOOK --> AST
    AST --> WEB & EPUB & PRINT & TEI & CSV & PROOF --> GATE
    PROOF -. "Atomic GitHub PR" .-> BOOK
```

---

## 2. Five-Plane Storage Contract

Every file belongs to one of five strictly separated planes so solo operation stays effortless and re-extractions never destroy human work:

| Plane | Path | Git Tracked? | Mutability & Purpose |
| :--- | :--- | :---: | :--- |
| **1. Sources** | `sources/` | No (SHA-pinned in `book.toml`) | Raw scans + `.originals.pdf` rebuilt from Archive.org `_jp2.zip` (camera JP2s drawn over the derivative PDF). Written once. Extraction refuses any page whose visible text comes from a JBIG2 mask, which can swap digits (`DECISIONS.md` D23). |
| **2. Canonical Book State** | `books/<book_id>/` | **Yes** | Durable intellectual state of a book: `book.toml`, `dossier.md`, `chapter_map.json`, anchor-matched `corrections/*.json`, and page-scoped `proof_ledger.json`. Survives every model upgrade and rerun. |
| **3. Collection Presets** | `collections/*.toml` | **Yes** | Declarative extraction, validation, cover palette, and dataset export presets (`indian-economic-history.toml`, `general-heritage.toml`). |
| **4. Ephemeral Workspace** | `workspace/runs/<book>/<run>/`<br>`workspace/experiments/<book>/<exp>/`<br>`workspace/builds/` | No | Immutable extraction evidence (`evidence/`), normalized `ir/blocks.json`, `validation/review_queue.json`, and isolated canary/benchmark experiments. Safe to prune anytime. |
| **5. Published Library** | `library/<collection>/<book_id>/` | Exported to `akshara-library` | Canonical multi-format editions (`web/`, `epub/`, `pdf/`, `markdown/`, `tei/`, `datasets/`, `proofing/`) + `<50 MB` Git repo staging and GitHub Release binary bundles. |

---

## 3. Three-Layer Data Representation

### 3.1 Layer 1: Lean Observation Wire Schema (`schemas/page_extract_wire.schema.json`)
VLMs are phenomenal visual observers and terrible character-offset accountants. Instead of asking the model for 14 compiler fields and 0-based Unicode codepoint offsets:
- Each block carries `type`, `bbox: [x0, y0, x1, y1]` (`0..1000`), `text` with **constrained semantic inline tags** (`<i>`, `<b>`, `<sc>`, `<sup>`, `<sub>`, `<unclear>`), and optional sparse attributes (`heading_level`, `note_label`, `continues_from_prev`, `continues_to_next`, `table_role`, and structured 2D `cells: [{text, colspan, rowspan}]` for `table_row`).
- Cuts JSON output tokens by **45–60%**, eliminates `MAX_TOKENS` failures on dense tables of contents and indexes, and removes 500+ lines of offset-guessing repair code.

### 3.2 Layer 2: Normalized `BlockIR` (`schemas/block_ir.schema.json`)
`akshara.extraction.normalize` deterministically strips `[L01]`..`[L999]` scanline prefixes while preserving `\n` line breaks, decomposes typographic presentation ligatures (`U+FB00..U+FB06`) and repairs VLM multi-byte UTF-8 percent-escapes (`%C3%A6 -> æ`, `%E2%80%94 -> —`) inside `nfc_text()` while preserving lexical ligatures (`æ`, `œ`, `ſ`), auto-transposes Gemini-native `[ymin, xmin, ymax, xmax]` coordinates into `[x0, y0, x1, y1]`, filters bottom-margin octavo gathering signatures (scoping `"C"`/`"L"` to frontmatter `page_number < 45`) and `VOL. I.` markers, scopes grouping-brace stripping strictly to line ends (guarding `\frac`/`<formula>`) and guards bracketed subheaders against premature colon splitting, interpolates monotonic printed folios, upgrades dot-leader/multi-space tabular blocks, parses inline tags (`akshara.core.tags`, coalescing adjacent/whitespace-separated `<i>`/`<b>`/`<sc>` spans while keeping `<sup>`/`<sub>`/`<unclear>` distinct) into NFC-normalized plain text + exact typed `StyleSpan`s AND preserves canonical tagged text, assigns deterministic `block_id`s (`p0042-b0003`) and `reading_order`, records provenance hashes, and runs corpus-attested + OCR/IR-witnessed end-of-line dehyphenation (`akshara.extraction.line_wraps`, suppressing self-attestation of prior collapsed joins so `prior_reeval` can restore retained compounds, requiring left-word attestation on `corpus_compound_head_family`, and preserving archaic `to-`, double-vowel, clitic, and multi-hyphen compounds alongside `_CLOSED_SINGLE_WORD_COMPOUNDS`).

### 3.3 Layer 3: Unified `BookAST` (`schemas/book_ast.schema.json`)
`akshara.compiler.book_ast` is the **single point of assembly** for every output renderer (including zero-dependency **TEI P5 XML** via `akshara.compiler.render_tei`, from which `.docx` can be generated on demand via `pandoc book.tei.xml -o book.docx`):
1. Replays book-scoped **anchor-matched corrections** (`set`, `split`, `merge`, `structure`, `drop_residue`), legacy IR inline tag refresh (`_normalize_ir_block_orthography`), and post-correction dehyphenation (`prepare_post_correction_blocks`) against `BlockIR` — surviving re-extractions even when block numbering shifts.
2. Applies `chapter_map.json` (or TOC-anchored / heading-hierarchy logical section slicing with alphabetical-index rejection, `I. 1.` -> `I.` + numbered analytic sub-entry filtering, dual-paginated folio `1` candidate overlap disambiguation, distinct-numeral `I.—` guard on `CHAPTER N.` interleaving, `table_caption` and title-like `margin_note` target matching, `[target_p - 3, target_p + 3]` exact-heading/sub-number lookaround with mid-sentence continuation fallback advance, pre-/post-`CONTENTS` `PREFACE`/`INTRODUCTION`/`PRELIMINARY REMARKS`/`MEMOIR`/`BIOGRAPHICAL SKETCH` preservation, and publisher price-catalog backmatter consolidation) while stripping outer-flyleaf scanner/library boilerplate and suppressing repeated outer-margin shoulder headers (`CHAPTER I.`, `CHAPTER I. ~~~`) across mid-sentence page turns.
3. Applies **2-Page Continuation & Apparatus Arbiter** decisions: preserves semantic `epigraph`, `list_item`, and `index_entry` (with verified `#page-N` folio hyperlinks) nodes, stitches cross-page split footnotes (`continues_from_prev=true`) onto their originating anchor's note body with inline tag coalescing, merges multi-page and 2-page horizontal spread tables under unified `<thead>` column headers, joins cross-page paragraphs, blockquotes, and list items via `_judge_pair` + `_has_adjacent_compound_hyphen` + `_joined_form_attested` (placing inline `[[FOLIO:N:label]]` / `[p. N]` markers cleanly *after* completed dehyphenated or retained hyphenated words), links numbered/symbol/grouped footnote callouts across prose, tables, captions, and `list_item`s (while excluding vulgar fraction numerators and Georgian ordinals, and tagging genuine orphans with `[Unlinked note, p. <folio>]`), and anchors shoulder/margin notes via vertical bounding-box containment with `locus` vs `gloss` role classification.
4. Crops `illustration` regions from `.originals.pdf` into `figures/` (single-pass bounding-box rotation, `max_dim=1800`, automatic grayscale compression for low-saturation monochrome plates, and combined above+below `caption` attachment), emitting contributor-ready `[Plate / Map / Illustration: <Title> (p. <folio>, scan leaf <N>)]` markers across Web, Hugo, EPUB 3, Print HTML, and Markdown.
5. Inserts an explicit `[Page N unavailable — inspect source scan]` banner if any page failed closed, and runs a mandatory **Post-Compile Output Gate** (`akshara.validation.compiled_edition.validate_compiled_edition`, CLI `akshara validate-edition`) verifying every local HTML/EPUB asset & `#fragment` backlink, strict XHTML and TEI P5 XML (`tei/<book_id>.tei.xml`) well-formedness + unique `xml:id`s, zero leaked `[[FOLIO:...]]`/`[[NOTE:...]]` placeholders, and strictly rectangular/non-empty CSV exports before any edition ships.

---

## 4. Squeezing Maximum Quality, Concurrency Safety & Cost Efficiency from Gemini

`akshara.providers.gemini` and `akshara.extraction.pipeline` are engineered around the native `google-genai` SDK for parallel multi-book waves:
1. **Streaming Sharded Gemini Batch API (`client.batches.create`) & Quality-Veto Parity**: Full-book primary extraction and Stage 4 2-page continuation passes (`>= 4` ambiguous boundaries) stream base64 JSONL shards directly to temporary disk files (`submit_batch_jobs`, avoiding multi-GB in-RAM lists on 800-page scans) at a **flat 50% token discount**, poll with exponential backoff on transient transport errors, and automatically `client.files.delete(...)` remote input/output JSONLs once collected so the 20 GB project Files API quota never fills up across 50-book waves. Identical quality vetoes (`_veto_corrupted_wire_page`) guard Live primary, Batch primary, and Rescue passes alike — backed by a `$0` post-extraction `suspected_text_omission` validator (`< 58%` [`< 45%` with illustrations] alpha coverage on `>= 250`-alpha witnesses).
2. **48-Hour Explicit Context Caching (`client.caches.create`) + `--resume` Reuse**: Batch runs create a `48h` (`172800s`) context cache persisted in `batch_manifest.json`, reuse it across `--resume`, and delete it only after all batch shards succeed. Uncached interactive requests always place **static prompt text before variable image bytes** so Gemini's implicit prefix cache hits automatically.
3. **Model, Anti-Recitation & Parameter Discipline**:
   - Never sets `temperature=0.0` on Gemini 3.x / 4.x models.
   - Enforces `_THINKING_LEVEL_FLOORS` (`low` floor on `gemini-3.7*` and `gemini-3.8*` so `minimal` never triggers HTTP 400).
   - Eliminates public-domain `RECITATION` halts via a **3-layer defense**: (1) proactive `[L01]` physical scanline prefixing on multi-line prose/footnotes (deterministically stripped in `normalize_wire_page`), (2) fast same-key `gemini-3.6-flash` (`thinking_level=minimal`) retry, and (3) clean inter-line 2-band horizontal splitting. A page none of these can read fails closed with a visible banner; non-Gemini readers may not supply text (D9).
   - Uses `MEDIA_RESOLUTION_ULTRA_HIGH` (`2,240` image tokens per page) across `C1–C4` historical volumes (`rubric.py`, `AGENTS.md` Rule 4), `MEDIA_RESOLUTION_MEDIUM` (`560` tokens/page) on whole-PDF `book_map` passes, and 450-DPI isolated crops + closed-loop surgical `gemini-4-argon` (`$2.00/$10.00` intro, `$0.10` cached per `config/pricing.json` `scheduled_rates`) re-inspection on flagged table pages.
4. **Crash-Durable O(1) Spend (`CostLedger`) & Multi-Process Locking**: `CostLedger` appends each transaction in O(1) time to `cost_ledger.jsonl` (recovering exact spend even after an abrupt kill) and writes periodic `cost_ledger.json` snapshots. Exclusive `fcntl.flock` locks guard active runs (`run.lock`, respected by `akshara gc`), `sources/archive_cache/<ia_id>/.lock` downloads, collection shelf builds (`.portal.lock`), and `CATALOG_STATUS.md` updates — while keeping `renders/page_NNNN.png` immutable (`page_NNNN.oriented.png` for sideways transpositions) so `--resume` never invalidates `source_page_sha256`.

---

## 5. Thematic Collections & Indian Economic History

Collections live in `collections/<slug>.toml`. Assigning `collection = "indian-economic-history"` in `books/<book_id>/book.toml` automatically activates:
- **Mandatory Archive.org JP2 source check** and **sideways broadside table detection**.
- **Blind Totals Strip Verification** + **Dual-Witness Table Checks** on pages emitting `table_row` blocks.
- **Colonial & Indian Financial Table Validators**: Pre-decimal **`Rs. a. p.`** (`1 Rupee = 16 Annas, 1 Anna = 12 Pies`), **`£ s. d.`** (`1 Pound = 20 Shillings, 1 Shilling = 12 Pence`), Indian **lakh/crore** digit grouping (`12,34,567`), subtotal-tier collapsing, and pinpoint **`1` -> `I` / `0` -> `o` OCR cell localization**.
- **Dual-Layer Structured Dataset Export**: Every table in `BookAST` is exported to `library/indian-economic-history/<book_id>/datasets/` in two complementary representations alongside a Frictionless Data `datapackage.json` and `tables_manifest.json`:
  1. **Diplomatic (`tables/*.csv` & `tables/*.json`)**: Strictly rectangular 2D grid (`expand_table_grid_2d` tracking both `colspan` and `rowspan` occupancy), exact pre-decimal strings, and headers as typeset on the page.
  2. **Tidy Long-Format (`tidy/*.tidy.csv` & `tidy/*.tidy.json`)**: Analysis-ready observations with automatic **two-up side-by-side table unpivoting**, standalone `"do."` carry-down, `"Nil"` -> `0.0`, footnote-callout stripping (`strip_footnote_callouts_plain` preserving mixed vulgar fractions `2 1/16`), currency-guarded `Rs. a. p.` / `£ s. d.` / `annas_pies` unit inference, explicit `subtotal`/`summary`/`carry_forward` `row_role`s, and honest `arithmetic_verified` (`True` only when explicit `TOTAL` rows reconcile).
- **Series Identity**: Burgundy-ledger cover typography and collection catalog facets (`period_covered`, `regions`, `subjects`, `has_statistical_tables`), plus diacritic/ligature-normalized search (`Poppaea` -> `Poppæa`, `Karur` -> `Karūr`) across both collection shelves and per-book `[Ctrl+K]` search modals.

---

## 6. Distributed Proofreading & Four-Tier Provenance Governance

Akshara blends Wikisource's low-ceremony single-page editing with Distributed Proofreaders' scan-beside-text rigor — **without maintaining a database, image CDN bill, or user-auth backend**:

1. **Honest Four-Tier Provenance Hierarchy (`blocked` < `community` < `machine_checked` < `source_certified`)**:
   - Every `proof_ledger.json` page record carries a positive `signoff_method`: `human` (came from a community proposal file; `attestation` holds that file's sha256), `machine_reread` (a `verify-hotspots` run re-read flagged passages on that page, or the AI lead checked them against scan crops in a committed `books/<id>/scan_checks/*.json` file; `evidence` holds the kind, blocks and that file's sha256, and a second kind sits in `additional_evidence`; D30). The verifier calls a block confirmed only when its close-up agrees; otherwise `zoom_differs_unresolved`, with no re-read credit (D29), or `legacy_unevidenced` (old stamps with no evidence, kept verbatim under `legacy_stamp`, counting for nothing). Reviewer names are labels only and decide nothing. Automated proposals carry `generated_by` and may never carry page sign-offs.
   - **`Machine-Checked Edition`** (`machine_checked`) means zero open validator hotspots; its label always states "N of M pages had flagged passages re-read; no pages yet checked by a person". **`Source-Certified Edition`** (`source_certified`) requires every page `verified` by **two distinct people (`P1 != P2`)**. See `DECISIONS.md` D4.
2. **Zero-Storage Static Editorial Proofing UI (`akshara.proofing.proofing_site`)**:
   - Hosted statically on Cloudflare Pages (`proof.akshara.ink`) with `#page-N` URL hash deep-linking from every Web Reader chapter and `[p. N]` scan drawer.
   - **Zero-Storage Scan Streaming**: When `archive_id` is configured in `book.toml`, page scans stream directly from the Internet Archive BookReader service (`https://archive.org/download/{archive_id}/page/n{page_number - 1}_w1400.jpg`, `scans_bundled: 0`), keeping full-book Git staging bundles under `~10 MB` (`--bundle-scans` available for non-IA PDFs).
   - **Lazy Per-Page Shards & Scan BBox Sync**: Emits lightweight `pages/pNNNN.json` shards alongside `BookAST` **Assembled Reading View** (default, with clickable `block_id`s across multi-page paragraphs and footnotes) + **Block Diagnostics View**, **Scan Bounding-Box Highlight & Auto-Scroll** on hover/edit/hotspot jump, **"Needs A Pair of Eyes" hot-spot queue** (`Alt+H` cycling), an inline editor (2D `set_cells` table editing + IAST/Hunterian/Indo-Persian/Vedic diacritic palette), and **Two-Round Distributed Proofreaders (`P1 -> P2`) Sign-Off** (`Alt+V`, `p1_proofed -> verified` preserving `p1_reviewer` credit, exported as multi-page `page_signoffs[]`).
2. **Stateless Cloudflare Worker PR Relay (`workers/pr_relay/worker.js`)**:
   - Zero-database Worker holding a single repo-scoped GitHub token (`GITHUB_APP_OR_PAT_TOKEN`).
   - Enforces `ALLOWED_ORIGIN` CORS checks, per-IP sliding-window rate limits, `128 KB` payload cap, strict slug/SHA-256/`correction-v2` op allowlists (`set_text`, `set_type`, `set_cells`, `split_block`, `merge_with_next`, `drop_residue`) and plural `page_signoffs` (`p1_proofed` / `verified`), creates branch `proof/<book_id>/p<NNNN>-<hash>`, commits `books/<book_id>/proposals/<id>.json`, and opens an atomic GitHub Pull Request — with automatic fallback to a prefilled GitHub Issue URL if offline.
3. **GitHub Actions Gate (`.github/workflows/validate-proposal.yml`)**:
   - Validates JSON schema (`uv run pytest` + `akshara intake` dry-run), verifies `source_page_sha256`, and lets Bhuvan merge from mobile in one tap.

---

## 7. Who Reads Each Book (`reader_profile`)

Each book declares a `reader_profile` in `books/<id>/book.toml` (`src/akshara/extraction/reader_profiles.py`, `DECISIONS.md` D15): `transliteration` / `indic_script` / `tables` -> gemini-4-hydrogen (tables since D28); `english_prose` -> gemini-3.8-flash with the book spelling note on prose pages (`spelling_note.py`; never on table pages, never with Gemini 4, never used to change text). Explicit book settings override the profile. Profiles are defaults: a book in a simplified transliteration gets a two-reader canary first, and Smith's *Early History of India* is read by Flash because Hydrogen added marks its printer omitted (`docs/HARD_WON_LESSONS.md` §6). Edition reports state which model read the pages. The `rare_characters` validator flags letters seen at most twice in a book for a look at the scan.

---

## 8. The Hard-Page Exam (`benchmarks/exam/`, `akshara benchmark --exam`)

No engine change, prompt change or model swap lands unless the exam holds or improves (`DECISIONS.md` D5).
- **54 fixed pages** across eight hard classes (diacritics and ligatures; Indic, Arabic and Persian script; footnotes; cross-page joins; dense small type; margin headings; plates and maps; statistical tables): 31 from this repo's books and 23 from the generation-5 donor repo's hardest documented pages. Each page records its source PDF, page and SHA-256, plus a stored greyscale JPEG.
- **Answer key** in `references/<id>.json`: `adjudicated` means the best machine reading was checked against the scan at high zoom by an AI adjudicator, with every correction and every doubt listed in `notes`; `human_verified` may only ever be set by a person. Contested spots are wrapped in `<unclear>`.
- **Stored outputs** in `outputs/<candidate>/<id>.json` are raw model wire pages. Scoring re-runs today's `normalize_wire_page` on them, so it is free, offline, and also catches regressions in our own normalizer.
- **Per-class error rates** (lower is better): characters, special characters (diacritics, ligatures, non-Latin letters), markup (italics/bold/small caps, word by word), footnote callout-to-note links, continuation flags, block types (e.g. a side-head read as body), and table cells. Spaces before `; : ! ?`, the number of dots in a leader row, and small-caps letter case are ignored, as they are layout rather than reading.
- New readers are run on the exam as the book `exam-v1` (all 54 pages in one PDF, primary read only, fallbacks off), then `akshara benchmark --exam --import-run <run_id> --candidate <name>` copies the run in; pages a reader fails on count as total misses, pages skipped by a cost ceiling are listed as not run. Every candidate with a committed baseline is guarded by the tests.
- `akshara benchmark --exam [--candidate NAME]` writes `scorecards/<candidate>.json`; `--check` fails if any class is worse than `baselines/<candidate>.json`; `--write-baseline` deliberately moves the baseline (commit it with the reason).

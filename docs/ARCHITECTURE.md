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
        EXT["Primary Extraction (Gemini 3.8 Flash / Gemini 4 Hydrogen)\nExplicit Context Cache + Batch API (50% Off)\nLean Observation Wire + [L01] Anti-Recitation"]
        RES["Targeted Rescue & Table Totals Strip Witness\n(Gemini 4 Neon -> Gemini 3.8 Flash Rescue Chain,\nBlind 450-DPI Totals Strip; D22 Adjudicator Off by Default)"]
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
        PRINT["Typst Print PDF / One-Page HTML / Markdown\n(EB Garamond, D61)"]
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
| **2. Canonical Book State** | `books/<book_id>/` | **Yes** | Durable intellectual state of a book: `book.toml`, `dossier.md`, `chapter_map.json`, anchor-matched `corrections/*.json`, lossless human-proofread `human_pages/pNNNN.json` (`D43`), and page-scoped `proof_ledger.json`. Survives every model upgrade and rerun. |
| **3. Collection Presets** | `collections/*.toml` | **Yes** | Declarative extraction, validation, cover palette, and dataset export presets (`indian-economic-history.toml`, `general-heritage.toml`). |
| **4. Ephemeral Workspace** | `workspace/runs/<book>/<run>/`<br>`workspace/experiments/<book>/<exp>/`<br>`workspace/builds/` | No | Immutable extraction evidence (`evidence/`), normalized `ir/blocks.json`, `validation/review_queue.json`, and isolated canary/benchmark experiments. Safe to prune anytime. |
| **5. Published Library** | `library/<collection>/<book_id>/` | Exported to `akshara-library` | Canonical multi-format editions (`web/`, `epub/`, `print/`, `markdown/`, `tei/`, `datasets/`, `proofing/`) + `<50 MB` Git repo staging and GitHub Release binary bundles. |

---

## 3. Three-Layer Data Representation

### 3.1 Layer 1: Lean Observation Wire Schema (`schemas/page_extract_wire.schema.json`)
VLMs are phenomenal visual observers and terrible character-offset accountants. Instead of asking the model for 14 compiler fields and 0-based Unicode codepoint offsets:
- Each block carries `type`, `bbox: [x0, y0, x1, y1]` (`0..1000`), `text` with **constrained semantic inline tags** (`<i>`, `<b>`, `<sc>`, `<sup>`, `<sub>`, `<unclear>`), and optional sparse attributes (`heading_level`, `note_label`, `continues_from_prev`, `continues_to_next`, `table_role`, and structured 2D `cells: [{text, colspan, rowspan}]` for `table_row`).
- Cuts JSON output tokens by **45–60%**, eliminates `MAX_TOKENS` failures on dense tables of contents and indexes, and removes 500+ lines of offset-guessing repair code.

### 3.2 Layer 2: Normalized `BlockIR` (`schemas/block_ir.schema.json`)
`akshara.extraction.normalize` + pure `akshara.ir.*` passes (`wire_text`, `folios`, `block_upgrades`, `line_wraps`, `hyphen_policy`, `colonial_numbers`, `table_grid`, `apparatus_order`, `ledger_hashes`) deterministically strip `[L01]`..`[L999]` scanline prefixes while preserving `\n` line breaks, decompose typographic presentation ligatures (`U+FB00..U+FB06`) and repair VLM multi-byte UTF-8 percent-escapes (`%C3%A6 -> æ`, `%E2%80%94 -> —`) inside `nfc_text()` while preserving lexical ligatures (`æ`, `œ`, `ſ`), auto-transpose Gemini-native `[ymin, xmin, ymax, xmax]` coordinates into `[x0, y0, x1, y1]`, filter bottom-margin octavo gathering signatures (scoping `"C"`/`"L"` to frontmatter `page_number < 45`) and `VOL. I.` markers, scope grouping-brace stripping strictly to line ends (guarding `\frac`/`<formula>`) and guard bracketed subheaders against premature colon splitting, interpolate monotonic printed folios, upgrade dot-leader/multi-space tabular blocks, parse inline tags (`akshara.core.tags`, coalescing adjacent/whitespace-separated `<i>`/`<b>`/`<sc>` spans while keeping `<sup>`/`<sub>`/`<unclear>` distinct) into NFC-normalized plain text + exact typed `StyleSpan`s AND preserve canonical tagged text, assign deterministic `block_id`s (`p0042-b0003`) and `reading_order`, record provenance hashes, and run corpus-attested + OCR/IR-witnessed end-of-line dehyphenation (`akshara.ir.line_wraps`, suppressing self-attestation of prior collapsed joins so `prior_reeval` can restore retained compounds, requiring left-word attestation on `corpus_compound_head_family`, and preserving archaic `to-`, double-vowel, clitic, and multi-hyphen compounds alongside `_CLOSED_SINGLE_WORD_COMPOUNDS`).

### 3.3 Layer 3: Unified `BookAST` (`schemas/book_ast.schema.json`)
`akshara.compiler.book_ast` is the **single point of assembly** for every output renderer (including zero-dependency **TEI P5 XML** via `akshara.compiler.render_tei`, from which `.docx` can be generated on demand via `pandoc book.tei.xml -o book.docx`):
1. Replays book-scoped **anchor-matched corrections** (`set`, `split`, `merge`, `structure`, `drop_residue`), legacy IR inline tag refresh (`_normalize_ir_block_orthography`), and post-correction dehyphenation (`prepare_post_correction_blocks`) against `BlockIR` — surviving re-extractions even when block numbering shifts.
2. Applies `chapter_map.json` (or TOC-anchored / heading-hierarchy logical section slicing with alphabetical-index rejection, `I. 1.` -> `I.` + numbered analytic sub-entry filtering, dual-paginated folio `1` candidate overlap disambiguation, distinct-numeral `I.—` guard on `CHAPTER N.` interleaving, `table_caption` and title-like `margin_note` target matching, `[target_p - 3, target_p + 3]` exact-heading/sub-number lookaround with mid-sentence continuation fallback advance, pre-/post-`CONTENTS` `PREFACE`/`INTRODUCTION`/`PRELIMINARY REMARKS`/`MEMOIR`/`BIOGRAPHICAL SKETCH` preservation, and publisher price-catalog backmatter consolidation) while stripping outer-flyleaf scanner/library boilerplate and suppressing repeated outer-margin shoulder headers (`CHAPTER I.`, `CHAPTER I. ~~~`) across mid-sentence page turns.
3. Applies **2-Page Continuation & Apparatus Arbiter** decisions: preserves semantic `epigraph`, `list_item`, and `index_entry` (with verified `#page-N` folio hyperlinks) nodes, stitches cross-page split footnotes (`continues_from_prev=true`) onto their originating anchor's note body with inline tag coalescing, merges multi-page and 2-page horizontal spread tables under unified `<thead>` column headers, joins cross-page paragraphs, blockquotes, and list items via `_judge_pair` + `_has_adjacent_compound_hyphen` + `_joined_form_attested` (placing inline `[[FOLIO:N:label]]` / `[p. N]` markers cleanly *after* completed dehyphenated or retained hyphenated words), links numbered/symbol/grouped footnote callouts across prose, tables, captions, and `list_item`s (while excluding vulgar fraction numerators and Georgian ordinals, and tagging genuine orphans with `[Unlinked note, p. <folio>]`), and anchors shoulder/margin notes via vertical bounding-box containment with `locus` vs `gloss` role classification.
4. Crops `illustration` regions from `.originals.pdf` into `figures/` (single-pass bounding-box rotation, `max_dim=1800`, automatic grayscale compression for low-saturation monochrome plates, and combined above+below `caption` attachment), emitting contributor-ready `[Plate / Map / Illustration: <Title> (p. <folio>, scan leaf <N>)]` markers across Web, Hugo, EPUB 3, the print PDF, the one-page HTML, and Markdown.
5. Inserts an explicit `[Page N unavailable — inspect source scan]` banner if any page failed closed, and runs a mandatory **Post-Compile Output Gate** (`akshara.validation.compiled_edition.validate_compiled_edition`, CLI `akshara validate-edition`) verifying every local HTML/EPUB asset & `#fragment` backlink, strict XHTML and TEI P5 XML (`tei/<book_id>.tei.xml`) well-formedness + unique `xml:id`s, zero leaked `[[FOLIO:...]]`/`[[NOTE:...]]` placeholders, and strictly rectangular/non-empty CSV exports before any edition ships.

**The reading copy (`D60`).** The forms people read (Hugo chapters, the web reader, EPUB 3, the Typst print PDF, the one-page HTML) render
from `akshara.compiler.reading_edition.build_reading_edition(book_ast)`, a deep copy that changes presentation only:
stanza numbers become stanza labels, stanzas cut by a page turn are joined with the page mark inside, the
compositor's space before `! ? ; :` is closed, and sections a book lists under `[reading] original_volume` move to
the end. TEI, scholarly Markdown, datasets and the validators keep the master. The house face is EB Garamond (`akshara.compiler.house_type`, D61, backed by conditional vendored SIL OFL 1.1 Noto multi-script and paleographic WOFF2 subsets in `assets/fonts/noto/`, D94), embedded across EPUB 3, Typst print PDF (with collision-free outer-margin sidenotes and `cover.svg` fallback), one-page HTML, and the Editorial Web Reader. Since D61 the print PDF is set by Typst (`render_typst`), the one-page HTML
and the EPUB share their markup (`reading_html`), printed frontmatter `toc_entry` lines gain live folio hyperlinks (`toc_links`), and every reading form opens with a page on Akshara and on the
source, credited from the Internet Archive's own scan record (`books/<id>/scan_record.json`).

---

## 4. Squeezing Maximum Quality, Concurrency Safety & Cost Efficiency from Gemini

`akshara.providers.gemini` and `akshara.extraction.pipeline` are engineered around the native `google-genai` SDK for parallel multi-book waves:
1. **Streaming Sharded Gemini Batch API (`client.batches.create`) & Quality-Veto Parity**: Full-book primary extraction and Stage 4 2-page continuation passes (`>= 4` ambiguous boundaries) stream base64 JSONL shards directly to temporary disk files (`submit_batch_jobs`, avoiding multi-GB in-RAM lists on 800-page scans) at a **flat 50% token discount**, poll with exponential backoff on transient transport errors, and automatically `client.files.delete(...)` remote input/output JSONLs once collected so the 20 GB project Files API quota never fills up across 50-book waves. Identical quality vetoes (`_veto_corrupted_wire_page`) guard Live primary, Batch primary, and Rescue passes alike — backed by a `$0` post-extraction `suspected_text_omission` validator (`< 58%` [`< 45%` with illustrations] alpha coverage on `>= 250`-alpha witnesses).
2. **48-Hour Explicit Context Caching (`client.caches.create`) + `--resume` Reuse**: Batch runs create a `48h` (`172800s`) context cache persisted in `batch_manifest.json`, reuse it across `--resume`, and delete it only after all batch shards succeed. Uncached interactive requests always place **static prompt text before variable image bytes** so Gemini's implicit prefix cache hits automatically.
3. **Model, Anti-Recitation & Parameter Discipline**:
   - Never sets `temperature=0.0` on Gemini 3.x / 4.x models.
   - Enforces `_THINKING_LEVEL_FLOORS` (`low` floor on `gemini-3.7*` and `gemini-3.8*` so `minimal` never triggers HTTP 400).
   - Eliminates public-domain `RECITATION` halts via a **defense-in-depth rescue ladder**: (1) proactive `[L01]` physical scanline prefixing on multi-line prose/footnotes (deterministically stripped in `normalize_wire_page`), (2) primary `recitation_retry` + clean 2-band vertical/horizontal splitting, and (3) an upgrade-first same-key fallback chain (`gemini-4-neon` full + 2-band split, then `gemini-3.8-flash` cross-generation rescue at `thinking_level=low`, `D46`). A page none of these can read fails closed with a visible banner; non-Gemini readers may not supply text (`D9`, `D24`, `D27`).
   - Uses `MEDIA_RESOLUTION_ULTRA_HIGH` (`2,240` image tokens per page) across `C1–C4` historical volumes (`rubric.py`, `AGENTS.md` §D4), `MEDIA_RESOLUTION_MEDIUM` (`560` tokens/page) on whole-PDF `book_map` passes, and 450-DPI isolated crops + surgical `gemini-4-neon` re-inspection (`D36`; opt-in whole-page table adjudication off by default since `D22`) on flagged table pages.
4. **Crash-Durable O(1) Spend (`CostLedger`) & Multi-Process Locking**: `CostLedger` appends each transaction in O(1) time to `cost_ledger.jsonl` (recovering exact spend even after an abrupt kill) and writes periodic `cost_ledger.json` snapshots. Exclusive `fcntl.flock` locks guard active runs (`run.lock`, respected by `akshara gc`), `sources/archive_cache/<ia_id>/.lock` downloads, collection shelf builds (`.portal.lock`), and `CATALOG_STATUS.md` updates — while keeping `renders/page_NNNN.png` immutable (`page_NNNN.oriented.png` for sideways transpositions) so `--resume` never invalidates `source_page_sha256`.

---

## 5. Thematic Collections & Indian Economic History

Collections live in `collections/<slug>.toml`. Assigning `collection = "indian-economic-history"` in `books/<book_id>/book.toml` automatically activates:
- **Mandatory Archive.org JP2 source check** and **sideways broadside table detection**.
- **Blind Totals Strip Verification** on pages emitting `table_row` blocks (whole-page `dual_witness_on_tables` adjudicator remains opt-in `false` by default per `DECISIONS.md` D22).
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
   - **`Machine-Checked Edition`** (`machine_checked`) means zero open validator hotspots; its label always states "N of M pages had flagged passages re-read; no pages yet checked by a person". **`Source-Certified Edition`** (`source_certified`) requires 100% of extracted pages `verified` against the scan by at least one named human reviewer (`signoff_method = "human"`, backed by an attested proposal/export matching `source_page_sha256` and `page_text_sha256`), with optional independent second human review (`P2 != P1`) explicitly credited and labels reporting the actual reviewer count honestly (`DECISIONS.md` D4, D37).
2. **Dedicated D1-Backed Proofing Studio (`../akshara_proofing` + `akshara.proofing.proofing_shards`)**:
   - Hosted on Cloudflare Workers + D1 + Static Assets (`https://akshara-proofing.r-bhuvanesh2007.workers.dev`) with `#book/<book_id>` and `#desk/<book_id>/<page>` deep-linking from every Web Reader chapter, `[p. N]` scan drawer, and Collection Portal (`D43`, `D44`).
   - **Zero-Storage Scan Streaming**: Streams `2400px` full-resolution Internet Archive BookReader camera scans (`https://archive.org/download/{archive_id}/page/n{page_number - 1}_w2400.jpg`) directly into OpenSeadragon (`drawer: "html"`), with exact `.originals.report.json` IIIF v3 camera-leaf fallback.
   - **Lossless Block-Anchored Codec & Cursor Export (`D37`/`D43`)**: Exports lossless `[@block_id ...]` DP shards via `export_proofing_shards()`, enforces `D37` single-step `save_and_verify` (`0s` dwell for maintainer, 1-person vs 2-person `verification_level`) and `Origin`/`Sec-Fetch-Site` CSRF guards in D1, and ingests cursor-paginated `/api/export` pulls into `books/<id>/human_pages/pNNNN.json` + `proof_ledger.json` via `akshara intake-proofs` (or solo local `akshara signoff-page`).
3. **GitHub Actions Gate (`.github/workflows/validate-proposal.yml`)**:
   - `.github/workflows/validate-proposal.yml` validates every proposal, correction and ledger file against `schemas/correction_and_proof.schema.json`, parses their inline tags, and runs the test suite; the owner reviews and merges.

---

## 7. Who Reads Each Book (`reader_profile`)

Each book declares a `reader_profile` in `books/<id>/book.toml` (`src/akshara/core/reader_profiles.py`, `DECISIONS.md` D15): `transliteration` / `indic_script` / `tables` -> gemini-4-hydrogen (tables since D28); `english_prose` -> gemini-3.8-flash with the book spelling note on prose pages (`spelling_note.py`; never on table pages, never with Gemini 4, never used to change text). Explicit book settings override the profile. Profiles are defaults: a book in a simplified transliteration gets a two-reader canary first, and Smith's *Early History of India* is read by Flash because Hydrogen added marks its printer omitted (`docs/HARD_WON_LESSONS.md` §6). Edition reports state which model read the pages. The `rare_characters` validator flags letters seen at most twice in a book for a look at the scan.

---

## 8. The Hard-Page Exam (`benchmarks/exam/`, `akshara benchmark --exam`)

No engine change, prompt change or model swap lands unless the exam holds or improves (`DECISIONS.md` D5).
- **54 fixed pages** across eight hard classes (diacritics and ligatures; Indic, Arabic and Persian script; footnotes; cross-page joins; dense small type; margin headings; plates and maps; statistical tables): 31 from this repo's books and 23 from the generation-5 donor repo's hardest documented pages. Each page records its source PDF, page and SHA-256, plus a stored greyscale JPEG.
- **Answer key** in `references/<id>.json`: `adjudicated` means the best machine reading was checked against the scan at high zoom by an AI adjudicator, with every correction and every doubt listed in `notes`; `human_verified` may only ever be set by a person. Contested spots are wrapped in `<unclear>`.
- **Stored outputs** in `outputs/<candidate>/<id>.json` are raw model wire pages. Scoring re-runs today's `normalize_wire_page` on them, so it is free, offline, and also catches regressions in our own normalizer.
- **Per-class error rates** (lower is better): characters, special characters (diacritics, ligatures, non-Latin letters), markup (italics/bold/small caps, word by word), footnote callout-to-note links, continuation flags, block types (e.g. a side-head read as body), and table cells. Spaces before `; : ! ?`, the number of dots in a leader row, and small-caps letter case are ignored, as they are layout rather than reading.
- New readers are run on the exam as the book `exam-v1` (all 54 pages in one PDF, primary read only, fallbacks off), then `akshara benchmark --exam --import-run <run_id> --candidate <name>` copies the run in; pages a reader fails on count as total misses, pages skipped by a cost ceiling are listed as not run. Every candidate with a committed baseline is guarded by the tests.
- `akshara benchmark --exam [--candidate NAME]` writes `scorecards/<candidate>.json`; `--check` fails if any class is worse than `baselines/<candidate>.json`; `--write-baseline` deliberately moves the baseline (commit it with the reason).

---

## 9. Overarching Engineering Philosophy: Permanent Spine vs. Disposable Scaffolding (`D38`)

Generation 5 collapsed at 382 files because VLM quirks and per-book print exceptions turned into permanent Python code. Generation 6 prevents this permanently by enforcing a **Two-Speed Architecture** across the `BlockIR` firewall:

- **Zone A — Permanent Archival Spine** (`sources/`, `books/<id>/`, `core/`, `ir/`, `validation/`, `proofing/`, `compiler/`, standards renderers, and external gates): Holds immutable camera scans, Git-tracked declarative book state, closed JSON schemas + `TypedDict` contracts (`ir/types.py`), pure deterministic IR/validator/compiler passes (`0` hidden disk/PDF I/O, `0` wall-clock or `os.environ` leaks), decoupled format renderers (`0` `render_* -> render_*` imports), and objective validators (`exam-v1`, `akshara benchmark --corpus`, `validate-edition`, `xmllint --relaxng`, `epubcheck`). **Invariant:** Zone A (`core/`, `ir/`, `source/`, `validation/`, `proofing/`, `compiler/`) never imports `akshara.providers` or `akshara.extraction`, the entire 12-rank package graph is strictly acyclic (Tarjan SCC = `0` cycles), and `src/akshara/` never hardcodes `book_id` slugs.
- **Zone B — Disposable Extraction Adapters** (`providers/`, `extraction/`, `prompts/`): Holds model-specific adapters and temporary workarounds compensating for today's VLM failure modes. Every Zone B scaffold has a documented failure proof and a concrete sunset condition so code shrinks over time as frontier models pass `exam-v1` without it.

### Division of Labor ("Smart Model, Small Paranoid Compiler")

| Responsibility | **VLMs Do the Heavy Lifting** | **Deterministic Python Enforces Invariants** |
|---|---|---|
| **Visual Glyph & Layout Reading** | Read `1:1` camera pixels (`MEDIA_RESOLUTION_ULTRA_HIGH`) via `page_extract_wire.schema.json`: blocks, inline tags, 2D `cells[]`, `note_label`, continuation flags. | Never ask VLMs for 0-based Unicode offsets or compiler bookkeeping; parse constrained tags in `core/tags.py`. |
| **Book Structure & TOC Slicing** | Draft `chapter_map.json` / identify visual section boundaries where needed. | Validate strict monotonic leaf coverage, non-overlapping slices, and deterministic `BookAST` assembly. |
| **Optical & Scan Physics** | Never let models guess digits through compressed masks. | Enforce optical truth (`D23`, `D25`): refuse JBIG2 `/SMask` pages, overlay `_jp2.zip`, preserve `0°/90°/180°/270°` rotation, upload lossless WebP. |
| **Script & Orthography Integrity** | Transcribe exact diplomatic ink across declared scripts without normalizing spellings or accents. | Admit standard NFC letters + paleography; veto proven wire corruptions (raw C0/C1 control bytes, CSX mojibake, Cyrillic slips, undeclared CJK leaks, 6x loops) and flag drift without silently rewriting ink. |
| **Tables & Mathematical Apparatus** | Re-read isolated `450-DPI` strips (`blind_totals_strip`, column strips) with totals physically masked. | Check page conservation (`extracted + blank + fail_closed == pdf_leaves`), 2D grid occupancy, callout parity, and colonial arithmetic strictly as review hotspots (`D22`). |
| **Spend & Provenance Safety** | None — models never decide spend limits or certification tiers. | Thread-safe pre-call slot reservation (`CostLedger`), fail-closed `pricing.json`, and cryptographic `source_pdf_sha256` -> `source_page_sha256` -> `page_text_sha256` chains (`D4`, `D32`, `D37`). |

### VLM Scaffolding Sunset Registry

| Zone B Adapter (`extraction/`) | Failure Mode Proven In | Exact `exam-v1` / Batch Sunset Condition |
|---|---|---|
| `[L01]` scanline anti-recitation prefixing (`pipeline.py`, `normalize.py`) | `RECITATION` halts on memorized prose (`HARD_WON_LESSONS.md` §2.7) | Delete when primary Batch & Live extractors pass `exam-v1` `54/54` with `0` `RECITATION` halts without `[L01]` |
| `[ymin, xmin, ymax, xmax]` coordinate auto-transposition (`normalize.py`) | Gemini native `y/x` bbox ordering (`HARD_WON_LESSONS.md` §2.7) | Delete once primary models adhere strictly to schema `[x0, y0, x1, y1]` across `54/54` exam pages |
| Wire quality vetoes (`_veto_corrupted_wire_page`: CSX, Cyrillic, CJK leak, raw control chars, 6x loop) | Pretraining leaks & decoder loops (`D20`, `D29`, Stage 1) | Retire individual checks once `0` slips occur across a full multi-book Batch wave + `exam-v1` |
| 2-band horizontal & 2-col vertical recitation split (`_rescue_recitation_split_bands`) | Dense page `RECITATION` / `65k` token overflow fallback | Delete once primary `65k` read finishes `exam-v1` + dense 2-col lexicons (`wilson-1855`, `watt-1908`) with `0` fallbacks |
| Book `spelling_note` (`spelling_note.py`) | Flash accent normalization on English prose (`D12`, `D15`) | Delete once Flash matches Hydrogen's held-out `special_character` rate without added marks |
| Selective 2-Page `continuation_arbiter` (`pipeline.py`) | Ambiguous cross-page footnote/table splits | Simplify or retire once single-turn spread/pair context eliminates cross-page join errors on `exam-v1` |

### Anti-Sprawl & Anti-Hack Laws
- **Declarative-First & Rule of Three:** Print quirks observed in 1–2 books live declaratively in `books/<id>/` (`book.toml`, `chapter_map.json`, `corrections/`, `scan_checks/`). Compiler/validator generalizations are admitted only on the **3rd independent book** showing the same structural pattern, backed by an invariant test in [`tests/compiler/test_corpus_invariants.py`](../tests/compiler/test_corpus_invariants.py).
- **One-In, One-Out + Size Ratchet:** Retire superseded layers (`proofing_site.py`, duplicate export logic) once replacements pass validation, and enforce `akshara size-budget` + [`tests/governance/test_evidence_and_anti_hack_gates.py`](../tests/governance/test_evidence_and_anti_hack_gates.py) in CI (`0` hardcoded `book_id` slugs, `0` Zone A -> `providers` imports).

### Anti-Cruft Rules: How the Pipeline Stays Small While It Gets Better (`D52`)

Each audit finds new defects; the danger is answering each one with another special case until the
compiler becomes the generation-5 tangle again. These rules decide what may enter the code.

1. **Measure the reader's book, not the pipeline's opinion of it.** Quality claims come from the published
   output checked against the scan, an answer key, or an always-true corpus counter. The rubric counts known
   problems; it is never evidence that a book is correct.
2. **Invariants are cheap; heuristics are debt.** An invariant states something true of every book (every
   extracted block lands somewhere; every callout links). Add those freely, in `validation/`, with a corpus
   counter. A heuristic guesses meaning from layout; it costs a test, a counter, three independent books of
   evidence, a list of cases it must leave alone, and a retirement condition, or it does not go in.
3. **Every rule earns its keep in numbers.** A compiler or validator rule must be visible in
   `benchmark --corpus` (`heuristic_telemetry`, reporting how often each validator category, discard reason, and line-wrap basis fires alongside `zero_firing_*` lists) and in a test built from a real page. A rule that fires zero
   times across the corpus for two waves is a deletion candidate.
4. **Fix the cause at the lowest layer that owns it.** Model slips are cleaned once where text enters
   (`core/hashes.nfc_text`, `ir/wire_text.py`); book quirks live in `books/<id>/`; assembly logic lives
   in the compiler once. Never patch a renderer or a published file to hide an upstream error.
5. **Hard 1,000-line ceiling, McCabe <= 25, & static typing (`./verify`, `D92`).** `config/size_ratchet.json` is `{}` and
   `./verify` enforces `akshara size-budget --fail` (`0` Python files over 1,000 lines), Ruff `E/F/W/B/SIM/UP/RUF/I/C90` (`max-complexity = 25`), `slots=True` on every `@dataclass`, closed JSON schemas, and Astral `ty check src tests benchmarks`. New behaviour goes into a focused module
   or replaces lines.
6. **Deletion is progress.** A change that removes a special case, a scaffold past its sunset, or duplicate
   logic while the corpus counters hold is as valuable as a new feature. Reports state lines added and removed.
7. **One writer, many critics.** Only one agent edits pipeline code at a time; independent models review,
   and every claim from any reviewer is checked on the data before it changes anything.
8. **No paid change without a free rehearsal.** Prompt, reader or model changes are rehearsed on the exam
   and a stratified canary before any batch; the owner approves spend.

---

## 10. Philosophy of Documentation & Clean Repository Topology (D39)

Documentation in `akshara_new` follows a **Single-Home Lifecycle Contract**: each artifact has one strict job so maintainers never hunt across duplicate summaries or allow docs to drift out of sync with code.

### Single-Home Documentation Matrix

| Document / Location | Role & Lifespan | Update Discipline | Enforced By |
| :--- | :--- | :--- | :--- |
| `README.md` | Project front door & 5-plane quickstart | Update in place when top-level CLI or layout changes | `akshara doctor` + CI |
| `AGENTS.md` | Non-negotiable architectural invariants & hygiene rules | Update in place alongside new `DECISIONS.md` rules | `akshara doctor` + CI |
| `CATALOG_STATUS.md` | Master book index (Digitized vs. Queued, shelf links, spend) | **Auto-generated** via `uv run akshara status` (never hand-edited) | `maintenance.py` + CI |
| `DECISIONS.md` | Immutable architectural decision ledger (`D1`..`D39+`) | **Append-only**; record rationale & rejected alternatives | Human + CI review |
| `docs/*.md` (`7` files flat) | Living architecture, rubric, empirical laws, experiments, build map | **Edit in place** (except `LAB_NOTEBOOK.md` reverse-chronological entries); zero subdirs | `akshara doctor` (`== 7`, no subdirs) |
| `books/<id>/dossier.md` | Per-book provenance, scan quality & editorial notes | Owned declaratively with each book's `book.toml` | `books/` layout |
| `reviews/*.md` + `reviews/archive/` | External audits, wave handovers, and curatorial master plans | Cap active `reviews/*.md` at **`<= 5`**; `git mv` superseded briefs to `reviews/archive/` | `akshara doctor` + CI (`<= 5`) |
| `src/**/*.py`, `tests/**/*.py` | Code & test behavior documentation | Docstrings only; **`0` `.md` files** allowed inside `src/` or `tests/` | `akshara doctor` + CI (`== 0`) |

**Anti-Rot Law:** Never copy-paste findings or metrics across multiple Markdown files. Put architectural rules in `ARCHITECTURE.md` / `DIGITIZATION_RUBRIC.md`, empirical lessons in `HARD_WON_LESSONS.md`, exam/tuning numbers in `EXPERIMENTS.md`, dated run summaries in `LAB_NOTEBOOK.md`, and operational portfolio state exclusively in generated `CATALOG_STATUS.md`.

### 1-to-1 `src/akshara/` <-> `tests/` Domain Map (12-Rank Acyclic Package DAG, `D92`)

| Production Package (`src/akshara/`) | Test Domain (`tests/`) | Owns & Verifies |
| :--- | :--- | :--- |
| `core/` (`paths`, `config`, `atomic`, `hashes`, `scripts`, `tags`, `pricing`, `cost`, `schema`, `env`, `run_log`, `reader_profiles`) | `tests/core/` | Closed JSON schemas, inline tags, Unicode/script tables, pricing, cost ledger, declarative reader profiles |
| `ir/` (`types`, `wire_text`, `folios`, `block_upgrades`, `colonial_numbers`, `line_wraps`, `hyphen_policy`, `table_grid`, `apparatus_order`, `ledger_hashes`, `ast_shapes`) | `tests/core/`, `tests/extraction/` | Closed `ReviewCategory`/`TypedDict` contracts, pure wire/folio/table/dehyphenation transforms (`0` I/O, Zone A) |
| `source/` (`archive_originals`, `pdf_ingest`, `sideways_table`, `witness_io`) | `tests/source/` | Archive.org JP2 ingest, JBIG2 paint-order guard, `0/90/180/270` rotation, DPI, broadsides, PDF text witness |
| `validation/` (`tables`, `tables_subtotals`, `scripts_and_orthography`, `apparatus_and_integrity`, `compiled_edition`, `compiled_edition_surfaces`, `assembly_integrity`, `assembly_suspects`) | `tests/validation/` | Table `colspan`/`rowspan` & subtotal arithmetic, orthography drift, 15-type block conservation, post-compile & PDF overlap gates |
| `proofing/` (`corrections`, `human_pages`, `proofing_shards`, `passport`, `plate_sheet`, `review_sheets`) | `tests/proofing/` | Anchor-matched correction replay, lossless `human_pages`, cryptographic `proof_ledger.json`, DP shards, `$0` sheets |
| `compiler/` (`book_ast`, `section_assembler`, `chapter_map`, `toc_anchoring`, `toc_links`, `index_links`, `dropcaps`, `ast_note_linking`, `reading_edition`, `reading_quotes`, `collection_portal`, `portal_views`, `portal_assets`, `reports`, `taxonomy`, `inline_markers`, `render_*`) | `tests/compiler/` | In-memory `compile_book_ast` (`plate_figures` when cropping), decoupled format renderers (Web/Hugo/EPUB/Typst/TEI/Markdown/CSV), cross-corpus invariants |
| `providers/` & `extraction/` (`gemini`, `anthropic`, `openai_compat`, `pipeline`, `batch_runner`, `live_runner`, `page_requests`, `page_rescue`, `book_map_and_witness`, `table_witness`, `continuation_arbiter`, `hotspot_verifier`, `hotspot_detectors`, `normalize`) | `tests/extraction/` | Zone B VLM/Batch adapters, prompt contracts, caching, blind totals, surgical hotspots, post-assembly audits |
| `qa/` (`exam`, `exam_runner`, `exam_import`, `benchmarks`, `assembly_key`, `corpus_replay`) | `tests/validation/` | Held-out 54-page `exam-v1` scorer, assembly answer key, `$0` corpus evidence replay + zero-firing heuristic telemetry |
| Root orchestrators (`cli.py`, `core/cli_parser.py`, `maintenance.py`, `rubric.py`, `size_budget.py`) & repo governance | `tests/governance/` | Acyclic 12-rank DAG, functional-core purity, `size-budget --fail`, `ty check`, `doctor`, `gc`, `CATALOG_STATUS.md` |

All test root resolutions use `RepoPaths.from_root().root` (via `tests/conftest.py` or direct import), never directory-depth `Path(__file__).parents[...]`. Test filenames must describe the subsystem or invariant under test; CI rejects flat root `tests/test_*.py` files and chronological wave/stage/audit grab-bag filenames.

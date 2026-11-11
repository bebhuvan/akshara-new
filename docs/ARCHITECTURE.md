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
        RES["Targeted Rescue & Table Totals Strip Witness\n(Gemini 3 Flash Preview, Gemini 4 Argon Table Adjudicator,\nBlind 450-DPI Totals Strip, Qwen 3.7 Flash Escape Hatch)"]
        ARB["Selective 2-Page Continuation & Apparatus Arbiter\n(Split Footnotes, Multi-Page Tables, Margin Sidenotes)"]
    end

    subgraph P3["Plane 3: Typed IR & Deterministic Validators"]
        IR["Normalized BlockIR + Corpus Line-Wrap Dehyphenator"]
        VAL["Validators: Table Arithmetic (Rs.a.p. / £.s.d. / Lakhs / 1->I),\nIAST + Hunterian Script & Orthographic Drift, Apparatus Parity"]
    end

    subgraph P4["Plane 4: Unified BookAST & Multi-Format Renderers"]
        AST["Canonical BookAST\n(Replays Anchor-Matched Corrections, Headings H1-H3,\nCross-Page Footnotes/Tables, Cropped Figures, [p. N] Folios)"]
        WEB["Editorial Web HTML + Hugo\n(Glassmorphic Scan Drawer)"]
        EPUB["Semantic EPUB 3\n(OPF + Pop-up Notes + Tables + Figures)"]
        PRINT["Archival Print HTML / PDF / Markdown"]
        CSV["Diplomatic & Tidy Datasets + Frictionless datapackage.json\n(Indian Economic History)"]
        PROOF["Static Proofing Site + Stateless Cloudflare Worker PR Relay"]
    end

    PDF --> PRE
    BOOK --> PRE
    COLL --> PRE
    PRE --> EXT --> RES --> ARB --> IR --> VAL --> AST
    BOOK --> AST
    AST --> WEB
    AST --> EPUB
    AST --> PRINT
    AST --> CSV
    AST --> PROOF
    PROOF -. "Atomic GitHub PR" .-> BOOK
```

---

## 2. Five-Plane Storage Contract

Every file belongs to one of five strictly separated planes so solo operation stays effortless and re-extractions never destroy human work:

| Plane | Path | Git Tracked? | Mutability & Purpose |
| :--- | :--- | :---: | :--- |
| **1. Sources** | `sources/` | No (SHA-pinned in `book.toml`) | Raw scans + `.originals.pdf` rebuilt from Archive.org `_jp2.zip`. Written once. |
| **2. Canonical Book State** | `books/<book_id>/` | **Yes** | Durable intellectual state of a book: `book.toml`, `dossier.md`, `chapter_map.json`, anchor-matched `corrections/*.json`, and page-scoped `proof_ledger.json`. Survives every model upgrade and rerun. |
| **3. Collection Presets** | `collections/*.toml` | **Yes** | Declarative extraction, validation, cover palette, and dataset export presets (`indian-economic-history.toml`, `general-heritage.toml`). |
| **4. Ephemeral Workspace** | `workspace/runs/<book>/<run>/`<br>`workspace/experiments/<book>/<exp>/`<br>`workspace/builds/` | No | Immutable extraction evidence (`evidence/`), normalized `ir/blocks.json`, `validation/review_queue.json`, and isolated canary/benchmark experiments. Safe to prune anytime. |
| **5. Published Library** | `library/<collection>/<book_id>/` | Exported to `akshara-library` | Canonical multi-format editions (`web/`, `epub/`, `pdf/`, `markdown/`, `datasets/`, `proofing/`) + `<50 MB` Git repo staging and GitHub Release binary bundles. |

---

## 3. Three-Layer Data Representation

### 3.1 Layer 1: Lean Observation Wire Schema (`schemas/page_extract_wire.schema.json`)
VLMs are phenomenal visual observers and terrible character-offset accountants. Instead of asking the model for 14 compiler fields and 0-based Unicode codepoint offsets:
- Each block carries `type`, `bbox: [x0, y0, x1, y1]` (`0..1000`), `text` with **constrained semantic inline tags** (`<i>`, `<b>`, `<sc>`, `<sup>`, `<sub>`, `<unclear>`), and optional sparse attributes (`heading_level`, `note_label`, `continues_from_prev`, `continues_to_next`, `table_role`, and structured 2D `cells: [{text, colspan, rowspan}]` for `table_row`).
- Cuts JSON output tokens by **45–60%**, eliminates `MAX_TOKENS` failures on dense tables of contents and indexes, and removes 500+ lines of offset-guessing repair code.

### 3.2 Layer 2: Normalized `BlockIR` (`schemas/block_ir.schema.json`)
`akshara.extraction.normalize` deterministically strips `[L01]`..`[L999]` scanline prefixes while preserving `\n` line breaks, auto-transposes Gemini-native `[ymin, xmin, ymax, xmax]` coordinates into `[x0, y0, x1, y1]`, filters bottom-margin octavo gathering signatures (`b`, `G`, `H`, `2 A`) and interpolates monotonic printed folios, upgrades dot-leader/multi-space tabular blocks, parses inline tags (`akshara.core.tags`) into NFC-normalized plain text + exact typed `StyleSpan`s AND preserves canonical tagged text, assigns deterministic `block_id`s (`p0042-b0003`) and `reading_order`, records provenance hashes, and runs corpus-attested end-of-line dehyphenation (`akshara.extraction.line_wraps`).

### 3.3 Layer 3: Unified `BookAST` (`schemas/book_ast.schema.json`)
`akshara.compiler.book_ast` is the **single point of assembly** for every output renderer:
1. Replays book-scoped **anchor-matched corrections** (`set`, `split`, `merge`, `structure`, `drop_residue`) against `BlockIR` — surviving re-extractions even when block numbering shifts.
2. Applies `chapter_map.json` (or TOC-anchored / heading-hierarchy logical section slicing with alphabetical-index rejection, analytic Part consolidation, interleaved `CHAPTER N.` TOC heading pairing, `page 1` / `start—end` page-span anchoring, neighbor-folio interpolation for unfolioed/misprinted chapter openings, pre-`CONTENTS` `PREFACE`/`INTRODUCTION` preservation, and publisher price-catalog backmatter consolidation) while stripping outer-flyleaf scanner/library boilerplate and suppressing repeated outer-margin shoulder headers (`CHAPTER I.`) across mid-sentence page turns.
3. Applies **2-Page Continuation & Apparatus Arbiter** decisions: stitches cross-page split footnotes (`continues_from_prev=true`) onto their originating anchor's note body, merges multi-page and 2-page horizontal spread tables under unified `<thead>` column headers, joins cross-page paragraphs and blockquotes (including soft-hyphen word joins) with inline `[p. N]` folio markers, links numbered/symbol/grouped footnote callouts across prose, tables, captions, and `list_item`s (while excluding vulgar fraction numerators and Georgian ordinals, and tagging genuine orphans with `[Unlinked note, p. <folio>]`), and anchors shoulder/margin notes to their target paragraphs.
4. Crops `illustration` regions from `.originals.pdf` into `figures/` (filtering decorative printer rules and full-leaf cover artifacts), attaches above- or below-plate `caption` blocks, and emits contributor-ready `[Plate / Map / Illustration: <Title> (p. <folio>, scan leaf <N>)]` markers across Web, Hugo, EPUB 3, Print HTML, and Markdown.
5. Inserts an explicit `[Page N unavailable — inspect source scan]` banner if any page failed closed, making silent text loss impossible.

---

## 4. Squeezing Maximum Quality & Cost Efficiency from Gemini

`akshara.providers.gemini` is engineered around the native `google-genai` SDK:
1. **Gemini Batch API (`client.batches.create`) & Quality-Veto Parity**: Full-book primary extraction and Stage 4 2-page continuation passes (`>= 4` ambiguous boundaries) submit JSONL batch requests at a **flat 50% token discount** without burning interactive RPM quotas. Identical quality vetoes (`_veto_corrupted_wire_page`: CSX mojibake, `>= 24`-char `6x` decoder repetition loops, and `< 12%` catastrophic prose omission against clean `>= 800`-alpha embedded OCR witnesses) guard Live primary, Batch primary, and Rescue passes alike — backed by a `$0` post-extraction `suspected_text_omission` validator (`< 55%` alpha coverage on `>= 900`-alpha witnesses).
2. **Explicit Context Caching (`client.caches.create`) + Prefix-Ordered Parts**: Shared system instructions and extraction handbooks are cached via `CreateCachedContentConfig(ttl=...)`, and uncached interactive requests always place **static prompt text before variable image bytes** so Gemini's implicit prefix cache (1,024-token threshold on Flash) hits automatically.
3. **Model, Anti-Recitation & Parameter Discipline**:
   - Never sets `temperature=0.0` on Gemini 3.x / 4.x models.
   - Enforces `_THINKING_LEVEL_FLOORS` (`low` floor on `gemini-3.7*` and `gemini-3.8*` so `minimal` never triggers HTTP 400).
   - Eliminates public-domain `RECITATION` halts via a **4-layer defense**: (1) proactive `[L01]` physical scanline prefixing on multi-line prose/footnotes (deterministically stripped in `normalize_wire_page`), (2) fast same-key `gemini-3-flash-preview` (`$0.50/$3.00`, `thinking_level=minimal`) retry, (3) clean inter-line 2-band horizontal splitting, and (4) disjoint non-Gemini fallback (`qwen3.7-flash` via `DASHSCOPE_API_KEY`).
   - Uses `MEDIA_RESOLUTION_ULTRA_HIGH` (`2,240` image tokens per page) on `indian-economic-history` statistical ledgers (`MEDIA_RESOLUTION_HIGH` on clean prose), `MEDIA_RESOLUTION_MEDIUM` (`560` tokens/page) on whole-PDF `book_map` passes, and 450-DPI isolated crops + closed-loop surgical `gemini-4-argon` (`$2.00/$10.00` intro, `$0.10` cached; `gemini-4-carbon` and `gemini-3.1-pro-preview` also priced) re-inspection on flagged table pages.
   - Uploads full PDFs up to **2 GB** via `client.files.upload` for the single-call `book_map` structural & orthographic survey.
   - Preserves `api_version` alongside `timeout` inside `types.HttpOptions`, with exponential backoff + jitter on HTTP 429/503/504.
4. **Thread-Safe Bounded Spend (`CostLedger`)**: `max_workers` concurrency stays active when `--cost-ceiling-usd` is set; worker threads atomically check and record spend under a lock and halt cleanly via a shared cancellation `Event`.

---

## 5. Thematic Collections & Indian Economic History

Collections live in `collections/<slug>.toml`. Assigning `collection = "indian-economic-history"` in `books/<book_id>/book.toml` automatically activates:
- **Mandatory Archive.org JP2 source check** and **sideways broadside table detection**.
- **Blind Totals Strip Verification** + **Dual-Witness Table Checks** on pages emitting `table_row` blocks.
- **Colonial & Indian Financial Table Validators**: Pre-decimal **`Rs. a. p.`** (`1 Rupee = 16 Annas, 1 Anna = 12 Pies`), **`£ s. d.`** (`1 Pound = 20 Shillings, 1 Shilling = 12 Pence`), Indian **lakh/crore** digit grouping (`12,34,567`), subtotal-tier collapsing, and pinpoint **`1` -> `I` / `0` -> `o` OCR cell localization**.
- **Dual-Layer Structured Dataset Export**: Every table in `BookAST` is exported to `library/indian-economic-history/<book_id>/datasets/` in two complementary representations alongside a Frictionless Data `datapackage.json` and `tables_manifest.json`:
  1. **Diplomatic (`tables/*.csv` & `tables/*.json`)**: Exact printed grid, column spans, pre-decimal strings, and headers as typeset on the page.
  2. **Tidy Long-Format (`tables/*.tidy.csv` & `tables/*.tidy.json`)**: Analysis-ready observations carrying `row_hierarchy_path`, `column_header_path`, `raw_text`, parsed `value_numeric`, decimalized `currency_rs_decimal` (`Rs. a. p.`) / `currency_gbp_decimal` (`£ s. d.`), `unit`, and `is_total_or_subtotal`.
- **Series Identity**: Burgundy-ledger cover typography and collection catalog facets (`period_covered`, `regions`, `subjects`, `has_statistical_tables`).

---

## 6. Distributed Proofreading Architecture

Akshara blends Wikisource's low-ceremony single-page editing with Distributed Proofreaders' scan-beside-text rigor — **without maintaining a database, image CDN bill, or user-auth backend**:

1. **Zero-Storage Static Editorial Proofing UI (`akshara.proofing.proofing_site`)**:
   - Hosted statically on Cloudflare Pages (`proof.akshara.ink`).
   - **Zero-Storage Scan Streaming**: When `archive_id` is configured in `book.toml`, page scans stream directly from the Internet Archive BookReader service (`https://archive.org/download/{archive_id}/page/n{page_number - 1}_w1400.jpg`, `scans_bundled: 0`), keeping full-book Git staging bundles under `~10 MB` (`--bundle-scans` available for non-IA PDFs).
   - **Lazy Per-Page Shards & Scan BBox Sync**: Emits lightweight `pages/pNNNN.json` shards alongside `BookAST` **Assembled Reading View** (default, with clickable `block_id`s across multi-page paragraphs and footnotes) + **Block Diagnostics View**, **Scan Bounding-Box Highlight & Auto-Scroll** on hover/edit/hotspot jump, **"Needs A Pair of Eyes" hot-spot queue** (`Alt+H` cycling), an inline editor (2D `set_cells` table editing + IAST/Hunterian/Indo-Persian/Vedic diacritic palette), and **Two-Round Distributed Proofreaders (`P1 -> P2`) Sign-Off** (`Alt+V`, `p1_proofed -> verified` preserving `p1_reviewer` credit, exported as multi-page `page_signoffs[]`).
2. **Stateless Cloudflare Worker PR Relay (`workers/pr_relay/worker.js`)**:
   - Zero-database Worker holding a single repo-scoped GitHub token (`GITHUB_APP_OR_PAT_TOKEN`).
   - Enforces `ALLOWED_ORIGIN` CORS checks, per-IP sliding-window rate limits, `128 KB` payload cap, strict slug/SHA-256/`correction-v2` op allowlists (`set_text`, `set_type`, `set_cells`, `split_block`, `merge_with_next`, `drop_residue`) and plural `page_signoffs` (`p1_proofed` / `verified`), creates branch `proof/<book_id>/p<NNNN>-<hash>`, commits `books/<book_id>/proposals/<id>.json`, and opens an atomic GitHub Pull Request — with automatic fallback to a prefilled GitHub Issue URL if offline.
3. **GitHub Actions Gate (`.github/workflows/validate-proposal.yml`)**:
   - Validates JSON schema (`uv run pytest` + `akshara intake` dry-run), verifies `source_page_sha256`, and lets Bhuvan merge from mobile in one tap.

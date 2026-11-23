# Specification: Post-Assembly Secondary Audit & Adjudication Pass (`D49` — `akshara audit-book`)

> **Status:** Implementation-Ready Specification (`2026-11-22`, Post-`D48` Baseline)  
> **Scope:** Isolated Zone B post-assembly VLM structural & scan-crop adjudication writing strictly through the declarative `books/<book_id>/` firewall (`corrections/auto_qa.json`, `chapter_map.json`, `scan_checks/`), followed by deterministic `$0.00` `akshara compile`.

---

## 1. Empirical Problem Statement & Residual Backlog (`Post-D48` Baseline)

Following `D47` and `D48`, all **51 compiled editions** (`177,672` blocks) pass deterministic compilation, RelaxNG TEI, and EPUBCheck with **`0` `critical` blockers** (`13` `machine_checked`, `38` `community`, `0` `blocked`). What remains is the exact class of defects that single-page extraction (`1–2` pages in isolation) + deterministic rules cannot resolve alone:

### 1.1 Quantified Open Validator Backlog (`986` `review` items across `38` books)

| Residual Category | Open Count | Books Affected | Primary Resolution Mechanism in `audit-book` |
| :--- | ---: | ---: | :--- |
| `unclear_ink_span` | `615` | `17` | **Pass B** 450-DPI tight word/line crop -> `set_text` if unambiguous, else preserve `<unclear>` for human review |
| `table_total_mismatch` | `142` | `8` | **Pass B** `D22` Total-masked column strip + isolated Total crop -> `set_cells` (misread) or `printed_as_read` (compositor sic) |
| `footnote_marker_mismatch` | `76` | `9` | **Pass B** 450-DPI apparatus band + citing-prose callout crop -> `split_block` / `set_text` / `printed_as_read` |
| `script_anomaly` (`ġ`/`ħ`/`Ő`/`Ġ`) | `56` | `13` | **Pass B** 450-DPI token crop -> token-locked `set_text` or paleographic `printed_as_read` |
| `orthographic_diacritic_drift` | `34` | `4` | **Pass B** 450-DPI token crop -> token-locked `set_text` or compositor variant `printed_as_read` |
| `table_ragged_columns` | `24` | `6` | **Pass B** 450-DPI row-window + header strip crop -> `set_cells` restoring omitted empty stubs/spans |
| `table_collapsed_rows` | `12` | `7` | **Pass B** 450-DPI table-band crop (`max_output_tokens=32768`) -> `set_cells` / `split_block` |
| `control_characters_removed` | `11` | `10` | **Pass B** 450-DPI line crop verifying no dropped glyph at stripped control-char locus |
| `column_reading_order_zigzag` | `10` | `3` | **Pass A + B** 2-column / shoulder-note seam crop -> `set_type` / `split_block` |
| `table_blind_total_disagreement` | `3` | `3` | **Pass B** isolated 450-DPI Total row verification -> `set_cells` or `printed_as_read` |
| `unlabelled_footnote` | `2` | `1` | **Pass B** 450-DPI apparatus band -> `set_text` (`replacement_note_label`) if slug visible, else leave `null` |
| `suspected_text_omission` | `1` | `1` | **Pass B** 450-DPI full-band re-observation -> `set_text` / `split_block` |

### 1.2 Unflagged Whole-Book Structural Residuals (Visible Only Post-Assembly)
1. **Paragraph-into-Margin-Note Collapses & Inverse (`sidenote` <-> `body`):** Multi-sentence body prose misclassified as `sidenote` (rendering inside margin callout blocks on dense *Gazetteer* leaves), or short marginal shoulder headings misclassified as standalone `body` paragraphs.
2. **Fused Margin + Body Bounding Boxes:** Extraction fused an outer-margin shoulder note directly into the left/right edge of a `body` line (`split_block` needed after scan crop).
3. **Broken Section / Heading Hierarchy:** Missing `chapter_map.json` splits where an Appendix, Index, or Part heading was typed as `body` or wrong heading level (`h3` above `h2`), plus the `21` unlinked `BookAST` footnotes lacking inline `<sup>` callouts.

---

## 2. Architecture & State Firewall (`books/<book_id>/`)

- **Strict Execution Isolation:** `akshara audit-book` lives in Zone B (`src/akshara/extraction/post_assembly_audit.py`). It **never** mutates `library/` (`HTML`, `MD`, `EPUB`, `TEI`, `PDF`, `CSV`, `book_ast.json`) or `workspace/runs/<id>/evidence/`, and adds **0** lines of provider coupling to Zone A (`compiler/`, `validation/`, `proofing/`).
- **Deterministic 4-Layer Precedence Stack** (backed by `sorted(corr_dir.glob("*.json"))` in `src/akshara/proofing/corrections.py:29-39` and `active_human` locking at `:380-420`):
  1. **Layer 0 (Lowest):** Raw `workspace/runs/<book_id>/<run_id>/ir/blocks.json` (immutable).
  2. **Layer 1:** `books/<book_id>/corrections/auto_qa.json` (`"version": "correction-v2"`, `"generated_by": "audit-book:gemini-4-neon"` — sorts alphabetically *before* `canonical.json`; forbidden from carrying `page_signoffs`).
  3. **Layer 2:** `books/<book_id>/corrections/canonical.json` (curated editorial & community intake fixes — sorts *after* `auto_qa.json`, winning on collision; `audit-book` also skips blocks already targeted by `canonical.json` unless `--recheck-canonical` is passed).
  4. **Layer 3 (Highest):** `books/<book_id>/corrections/human_pages/pNNNN.json` & `proof_ledger.json` pages with `signoff_method == "human"` (never touched by `audit-book`).
- **Instant Rollback:** `rm books/<book_id>/corrections/auto_qa.json && uv run akshara compile <book_id>` cleanly reverts the entire machine pass in `< 3` seconds at `$0.00`.

---

## 3. Detailed Two-Pass Mechanics & Safety Gates

### 3.1 Pass A — Whole-Book `BookAST` Structural Skeleton Audit (Text-Only)
- **Input Digest (`build_ast_structural_digest`):** Compact JSON (`~25k–65k` tokens/book; chunked at section boundaries with 2-page overlap only when `> 90k` tokens) containing:
  1. Extracted frontmatter TOC lines vs. assembled `book_ast.json` `sections[]`.
  2. Full heading tree (`block_id`, `page_number`, `level`, `text`, `bbox`).
  3. Suspicious `sidenote` blocks (`word_count > 18`, sentence-internal stops, or `bbox` width `> 380`) and suspicious short `body` blocks (`word_count <= 8` near outer margins or chapter starts).
  4. Cross-block paragraph seams (first/last `70` chars + `bbox` around every `sidenote`, `illustration`, page break, and `column_reading_order_zigzag` page).
  5. Unlinked `BookAST` footnotes paired with candidate citing blocks on `page_number` and `page_number - 1`.
- **Outputs (`schemas/post_assembly_structural_audit.schema.json`):**
  - `structural_corrections` (`set_type`, `merge_with_next`, `split_block`).
  - `chapter_map_proposal` (**3-Part Curatorial Safety Rule**):
    1. **Prefer `auto_qa.json` `set_type: "heading"` first** so `_resolve_section_specs` (`book_ast.py:1488`) slices missed chapters/appendices/indexes via anchor-matched blocks that survive future re-extractions.
    2. **Never touch human-curated maps (`17` existing books):** Any existing `books/<id>/chapter_map.json` lacking a top-level `"generated_by"` key is **human-locked** and never overwritten.
    3. **`"generated_by"` fallback only for unheaded / TOC-mismatched books:** Write `books/<id>/chapter_map.json` stamped with `"generated_by": "audit-book:<model>"` *only* when no human-locked map exists AND post-`set_type` `BookAST` still collapses a multi-part book into `1` monolithic section or misses printed TOC divisions (verified for contiguous `0..len(clean_blocks)` block coverage with `0` dropped blocks).
  - `crop_escalations` (`{page_number, block_id, mode, rationale}` queued into Pass B).
- **Hard Gate 1 — Non-Whitespace Character-Conservation Invariant:**
  Every Pass A structural op must preserve **100% of non-whitespace Unicode characters and inline tags** on the page (`re.sub(r"\s+", "", b["tagged_text"])` concatenation invariant). Any 1-character deviation rejects the op and escalates the block to Pass B crop verification.

### 3.2 Pass B — Surgical 450-DPI Scan-Crop Adjudicator (`MEDIA_RESOLUTION_ULTRA_HIGH`)
Deduplicates open `review_items`, unlinked `BookAST` footnotes, and Pass A `crop_escalations` across 5 crop modes:
1. **`table_reconstruct` (`table_collapsed_rows`, `table_ragged_columns`):** 450-DPI upright row-window stitched beneath header band; `thinking_level="low"`, `max_output_tokens=32768`; requires `sum(colspan) == target_cols` and strictly fewer `validate_tables` issues -> `set_cells` / `split_block`.
2. **`table_arithmetic` (`table_total_mismatch`, `table_blind_total_disagreement`):** Enforces **Law `D22`** — renders 450-DPI Set-of-Mark column strip **with `Total`/`Subtotal` row masked out** + separate isolated `Total` crop -> `set_cells` on misread digit or `printed_as_read` in `books/<id>/scan_checks/audit_<verify_id>.json` when compositor arithmetic discrepancy is genuine.
3. **`apparatus_pair` (`footnote_marker_mismatch`, `unlabelled_footnote`, unlinked footnotes):** 450-DPI apparatus band + citing body crop -> `split_block` on merged notes (keeping `note_label: null` if unprinted per Rule 4) or `set_text` inserting visually confirmed `<sup>...</sup>` callouts.
4. **`token_glyph` (`unclear_ink_span`, `script_anomaly`, `orthographic_diacritic_drift`, `control_characters_removed`):** Tight 450-DPI block crop (`pad_norm=10`). **Hard Gate 2 (Token-Scoped Opcode Veto):** `SequenceMatcher` word-level diff may *only* modify flagged/unclear tokens; out-of-scope edits (`shew -> show`, `connexion -> connection`, `Rájput -> Rājput`) are deterministically rejected. Truly damaged ink remains `<unclear>`.
5. **`layout_seam` (`column_reading_order_zigzag`, `suspected_text_omission`, Pass A `sidenote`<->`body` escalations):** 350–450 DPI block + margin context crop (`pad_norm=35`) -> `set_type` or character-conserving `split_block` separating fused margin/body text.

### 3.3 Gate 3 — Transactional Compile & Non-Regression Bisect
Stages `auto_qa.json` + `scan_checks/`, runs in-memory `build_book_ast` + `validate_compiled_edition` + `evaluate_rubric`, and requires `unmatched == 0`, `critical_blockers == 0`, `ast_thead_rowspan_overflows == 0`, `new_rubric_score >= baseline`, and `new_open_hotspots <= baseline`. Any offending `correction_id` is automatically bisected and dropped before compiling `library/` and recording `machine_reread` hashes in `proof_ledger.json`.

---

## 4. Provider Configuration, Cost Budget & Module Layout

- **Model Route (`config/pricing.json`):** `gemini/gemini-4-neon` Batch (`$1.50`/1M input, `$7.50`/1M output & thoughts after `0.5` Batch discount; no Dec 1 or Jan 1 rate cliff; `thinking_level="low"`, archival `BLOCK_NONE`, static prompt prefix first for stateless implicit caching, no `client.caches.create`).
- **Estimated Spend:** **`~$0.35–$0.48 / community book`** (`~$0.10` Pass A + `~$0.25–$0.38` Pass B for `~26` crops avg) -> **`~$15–$21` total** across the entire 51-book portfolio (`8x–20x` cheaper than extraction).
- **Module & `1,000`-LOC Budget Discipline (`files_over_budget_count <= 8`):**
  - Create `src/akshara/extraction/post_assembly_audit.py` (`~650–800` LOC; do **not** bloat `hotspot_verifier.py` [`1,606` LOC], `proofing/corrections.py` [`992` LOC], or `proofing/review_sheets.py` [`946` LOC]).
  - Add `schemas/post_assembly_structural_audit.schema.json`, `prompts/post_assembly_structural_audit.md`, `prompts/post_assembly_crop_adjudicate.md`, CLI `akshara audit-book` in `src/akshara/cli.py` (`869 -> ~905` LOC), and offline mock suite `tests/extraction/test_post_assembly_audit.py`.

---

## 5. Staged Execution Plan for Next Session

1. **Offline Build & Gate (`$0.00`):** Implement `post_assembly_audit.py` + schema + prompts + CLI + `MockProvider` unit tests; pass `./verify`, `size-budget` (`8` over budget), and `akshara doctor`.
2. **3-Book Stratified Canary (`~$1.20` Batch):** Run on `imperial-gazetteer-of-india-vol-01-descriptive` (margin/body + tables), `early-history-of-india-1924` (diacritics + apparatus + `script_anomaly`), and `memorandum-indian-wheat-1879` / `prices-and-wages-in-india-1894` (`table_collapsed_rows` + arithmetic); inspect **100%** of diffs via `$0` `akshara review-sheets`.
3. **Portfolio Batch Rollout (`~$15–$20` Batch):** Run `akshara audit-book --all-community --batch`, verify `validate-edition --all --strict-shelf` + `benchmark --corpus --diff-snapshot`, update `CATALOG_STATUS.md` + `DECISIONS.md` (`D49`) + `docs/LAB_NOTEBOOK.md`.

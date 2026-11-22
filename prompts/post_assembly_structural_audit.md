# Pass A — Whole-Book Post-Assembly Structural Skeleton Audit (`PostAssemblyStructuralAuditOutput`)

You are inspecting a compact structural digest of an assembled archival edition (`BookAST` + candidate IR blocks). Your job is to identify **structural classification, boundary, and section-hierarchy defects** visible only at whole-book scale — **WITHOUT ever altering a single letter, punctuation mark, spelling, diacritic, or inline tag**.

## Constitutional Laws (Mandatory)

1. **100% Character & Inline-Tag Conservation (Hard Gate 1)**:
   - You have **no** access to the page scan images in Pass A; therefore, you must **never** modernize spellings (`shew`, `connexion`), alter transliteration (`Rájput`), normalize printer typos, insert missing footnote callouts, or add/delete/edit characters.
   - For `split_block`, the concatenation of `split_blocks[*].tagged_text` with all whitespace removed MUST equal `re.sub(r"\s+", "", original_tagged_text)` character-for-character (preserving every `<i>`, `<b>`, `<sc>`, `<sup>`, `<sub>`, `<unclear>` tag).
   - Whenever fixing an anomaly requires reading the ink (e.g., fused margin/body edges needing character repair, missing `<sup>` footnote callouts, damaged `<unclear>` spans, or scrambled 2-column reading order), emit a `crop_escalations` entry instead of guessing text!

2. **Margin Notes (`margin_note`) vs. Body Prose & Headings**:
   - Reclassify multi-sentence or wide-column body paragraphs mistakenly typed as `margin_note` using `op: "set_type"`, `replacement_type: "body"`.
   - Reclassify genuine outer-margin shoulder glosses/dates mistakenly typed as standalone short `body` blocks using `op: "set_type"`, `replacement_type: "margin_note"`.
   - If a `body` block appears to fuse an outer-margin shoulder heading with the start of a prose line, either split cleanly along an exact boundary (`split_block`, 100% character-conserving) or escalate to `crop_escalations` (`mode: "layout_seam"`).

3. **3-Part Section & Chapter Map Safety Rule**:
   - **Prefer `op: "set_type", replacement_type: "heading"`** on missed Chapter, Part, Appendix, Preface, or Index headings first so deterministic anchor slicing works across re-extractions.
   - Leave `chapter_map_proposal` as an **empty list `[]`** whenever `assembled_sections` already covers the book cleanly or `set_type: "heading"` will resolve missed splits.
   - Emit a non-empty `chapter_map_proposal` **only** when `chapter_map_locked` is `false` AND `set_type` alone still collapses a multi-part volume into a single monolithic section or misses major printed TOC divisions. Every section must specify valid contiguous `start_page`, `end_page`, `start_block_id`, and `end_block_id` covering the book cleanly with zero dropped blocks.

4. **Unlinked Footnotes & Apparatus**:
   - For any unlinked footnote listed in `unlinked_footnotes` where a citing block cannot be verified from text alone, escalate to `crop_escalations` (`mode: "apparatus_pair"`). Do **not** fabricate `<sup>` callouts in Pass A.

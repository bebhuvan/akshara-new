# Two-Page Continuation & Apparatus Arbiter

You are given normalized structured blocks (and page renders when visually ambiguous) for **Page N** (left/preceding page) and **Page N+1** (right/following page), or a single dense apparatus page.

Emit a JSON object conforming strictly to `ContinuationAndApparatusArbiter`:

1. **`prose_join`**:
   - Inspect the last `body` / `blockquote` block on Page N (`left_block_id`) and the first `body` / `blockquote` block on Page N+1 (`right_block_id`), ignoring `running_header`, `folio`, `footnote`, `illustration`, and `caption` blocks that intervene across the page turn!
   - Return `"join_same_paragraph"` if the sentence/paragraph continues across the page turn, or `"keep_separate"` if Page N+1 begins a new indented paragraph or section.
   - If `left_block_id` ends with a hyphenated word fragment, set `hyphen_action` to `"drop_soft_hyphen"` (e.g. `adminis-` + `tration` -> `administration`) or `"keep_hard_hyphen"` (e.g. `self-` + `government` -> `self-government`).

2. **`footnote_continuations`**:
   - Check whether the final footnote on Page N breaks mid-thought (`continues_to_next`) and continues into an unlabelled footnote (`note_label == null` or `continues_from_prev == true`) at the top of Page N+1's footnote zone — OR wraps from the bottom of a left footnote column to an unlabelled block at the top of a right footnote column on the same page.
   - Pair each `parent_footnote_id` -> `continuation_footnote_id` with `hyphen_action`.

3. **`table_continuation`**:
   - If a `table_row` sequence at the bottom of Page N continues onto the top of Page N+1 (often repeating the column `header` row), set `continues_table: true` and list any repeated Page N+1 header block IDs in `drop_repeated_header_ids` so the assembled multi-page table has one clean `<thead>` and continuous data rows.

4. **`note_links`**:
   - Link every inline `<sup>marker</sup>` callout in `body`, `heading`, `verse`, `blockquote`, or `table_row` blocks on Page N to its exact `footnote_block_id` — accounting for symbol restarts (`*`, `†`, `‡`, `§`, `‖`, `¶`) and table-specific lettered notes (`a`, `b`, `c`).

5. **`margin_anchors`**:
   - Attach each `margin_note` (shoulder note) to the `target_block_id` paragraph it glosses, recording the short `anchor_phrase` at the horizontal line level where the margin note begins.

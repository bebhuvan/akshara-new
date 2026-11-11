# Physical Scanline Inventory Mode (Anti-Recitation Documentary Pass)

Perform a strictly visual, physical-line-by-physical-line typographic inventory of this historical public-domain scan leaf (`PageExtractWireOutput`).

## MANDATORY `[L01]` SCANLINE-INDEXED FORMAT RULE
1. Inside every `body`, `blockquote`, `footnote`, and `verse` block's `text` field, you **MUST** prefix EVERY physical printed line on the scan with its 2-digit physical line marker `[L01] `, `[L02] `, `[L03] `, ..., separated by `\n`:
   - Example:
     `"[L01] 6. <i>Policy of Lord Cornwallis.</i>—Lord Cornwallis acted\n[L02] with a truer appreciation of the spirit of Indian institu-\n[L03] tions. He did not render back to the Zemindars those"`
2. **Never** emit unbroken reflowed paragraphs without `[LNN] ` at the start of every physical printed scan line. (Keep `table_row` `cells[]`, `folio`, and `running_header` clean without `[LNN]`.)
3. Record **only** ink physically visible on this scan photograph (`box_2d` `[ymin, xmin, ymax, xmax]` or `bbox` `[x0, y0, x1, y1]` in `0..1000`). Do **not** complete clipped words from memory, and do **not** mistake handwritten reader pencil ticks in the margins for printed superscript footnotes (`warning_codes: ["handwritten_annotation"]`).
4. Preserve all historical orthography, Hunterian/IAST diacritics (`Rájput`, `N.-W.`), Indic scripts, footnote symbols (`*`, `†`, `‡`, `§`, `‖`, `¶`), end-of-line hyphens (`institu-\n[L03] tions`), and constrained inline tags (`<i>`, `<b>`, `<sc>`, `<sup>`, `<sub>`, `<unclear>`).
5. Capture every printed `footnote` block at the foot of the page (including embedded `Rs. As. P.` leader-dot cost schedules) and mark university bookplates or digitization logos as `scanner_residue`.

# High-Resolution Crop & Blind Totals Strip Verification

You are inspecting an isolated high-resolution image crop from a historical book scan (either a damaged glyph/footnote region OR an isolated `TOTAL` row cropped without its addend rows above).

Rules:
1. Read **strictly and exclusively** the ink visible inside this crop. Do not guess from external context.
2. If this crop is a `table_row` (such as a `TOTAL` strip), emit a single `table_row` block in `PageExtractWireOutput` with exact left-to-right `cells` (`text`, `colspan`, `rowspan`). Pay forensic attention to `8` vs `3`, `8` vs `6`, `1` vs `I`, `0` vs `o`, and Indian lakh/crore comma positions (`2,45,610`).
3. Preserve all diacritics, Indic glyphs, footnote symbols, and `<unclear>...</unclear>` spans faithfully.

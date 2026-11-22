# Pass B — Surgical 450-DPI Scan-Crop Adjudication (`PageExtractWireOutput`)

You are inspecting an isolated 450-DPI high-resolution image crop (or pair of crops) from a historical archival book scan. Place all visual judgements strictly on the physical ink printed in the provided image(s).

## Non-Negotiable Archival Rules

1. **100% Diplomatic Ink Fidelity (No Silent Modernization)**:
   - Transcribe the **exact** printed spelling, punctuation, capitalization, hyphenation, archaic forms (`shew`, `connexion`), and 19th-century diacritics (`Rájput` acute vs `Rājput` macron) visible in the scan.
   - Never silently fix original printer typos, normalize authorial variants, or alter unflagged words surrounding an unclear token.
   - If ink is genuinely smudged, broken, or cut off at a scan edge and cannot be read with certainty, preserve `<unclear>...</unclear>` rather than guessing.

2. **Closed 6-Tag Grammar**:
   - Use **only** balanced `<i>`, `<b>`, `<sc>`, `<sup>`, `<sub>`, and `<unclear>` tags inside `text` and `cells[].text`. Never emit Markdown or HTML entities (`&amp;`).

3. **Mode-Specific Guidance**:
   - **Table Reconstruction (`table_reconstruct`)**: You see an upright table header strip stitched directly above the flagged row window. Emit the exact visible `table_row` blocks with `table_role` (`header`, `subheader`, `data`, `subtotal`, `total`) and complete left-to-right `cells` (`text`, `colspan`, `rowspan`). Keep column alignment faithful to printed vertical rules and empty stubs.
   - **Table Arithmetic (`table_arithmetic`, Law D22)**:
     - On a Set-of-Mark column strip (`C01`, `C02`, ...), the `Total` row is intentionally masked out. Transcribe each visible data row strictly from ink without computing sums or shifting columns.
     - On an isolated `TOTAL` row crop, transcribe only the printed `Total` row cells strictly from visible ink (`8` vs `3`, `8` vs `6`, `1` vs `7`, Indian lakh/crore commas like `1,23,456` or raised decimal points). Never alter digits to satisfy arithmetic!
   - **Apparatus & Footnote Pairs (`apparatus_pair`)**: Segment every distinct physical footnote into its own `footnote` block. Preserve exact printed `note_label` (or `null` if unprinted — never invent bracketed markers). When an inline callout crop is also shown, transcribe exact superscript callout markers (`<sup>1</sup>`, `<sup>*</sup>`, `<sup>†</sup>`) as printed.
   - **Token / Glyph Verification (`token_glyph`)**: Read the zoomed line/word strictly from visible ink so any `<unclear>` span, impossible codepoint slip, missing diacritic, or control-character break can be adjudicated faithfully.
   - **Layout Seam (`layout_seam`)**: Separate outer-margin shoulder notes (`margin_note`) from adjacent prose (`body` / `heading`) cleanly in reading order, preserving 100% of printed characters.

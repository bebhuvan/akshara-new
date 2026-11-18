# Single-Page Diplomatic Observation Handbook (`PageExtractWireOutput`)

Inspect the supplied historical book scan leaf carefully and emit a single JSON object conforming strictly to `PageExtractWireOutput`. Do not compute character offsets or invent compiler IDs; report pure visual layout, block classification, structured 2D table cells, apparatus links, and exact diplomatic text.

---

## 1. Global Page Metadata (`printed_folio`, `page_orientation`, `warning_codes`)
- `printed_folio`:
  - Exact printed page number string on this leaf (e.g. `"viii"`, `"xii"`, `"1"`, `"314"`), or `null` if the leaf is unnumbered (half-title, title page, blank verso, plate leaf, or unnumbered chapter opening).
  - Do **not** include running header words in `printed_folio` (if the top line reads `"FAMINES IN INDIA.   45"`, emit a `running_header` block for `"FAMINES IN INDIA."`, a `folio` block for `"45"`, and set `"printed_folio": "45"`).
  - Do **not** mistake octavo binder signatures at the bottom margin (`b`, `B`, `G`, `H`, `2B`) for `printed_folio`.
- `page_orientation`:
  - `"upright"` when the main text, plate, or table reads normally left-to-right.
  - `"rotated_cw_90"` (printed rotated 90° clockwise: lines read top-to-bottom) or `"rotated_ccw_90"` (printed rotated 90° counter-clockwise: lines read bottom-to-top) if a broadside table, map, or plate is printed sideways on the leaf; `"upside_down"` if inverted.
- `warning_codes`:
  - Include only applicable flags from: `"blank_page"`, `"tissue_guard"`, `"illegible_region"`, `"clipped_margin"`, `"dense_apparatus"`, `"sideways_table"`, `"multi_column"`, `"handwritten_annotation"`.

---

## 2. Exact Reading Order & Bounding Boxes (`bbox`)
- Every block requires `"bbox": [x0, y0, x1, y1]` in normalized `0..1000` integer coordinates (`x0 < x1`, `y0 < y1`, where `[0, 0]` is top-left and `[1000, 1000]` is bottom-right of the supplied image).
- Emit `blocks` in strict scholarly reading order:
  1. **Top page furniture**: `running_header` and top `folio` (if present).
  2. **Main text / table / plate zone**:
     - Single-column pages: strictly top-to-bottom.
     - Multi-column pages (two-column appendices, glossaries, indexes): read **all of Column 1 top-to-bottom** first, then **all of Column 2 top-to-bottom**. Never zig-zag horizontally across columns!
     - **Outer / shoulder marginalia (`margin_note`)**: place each printed side-note immediately before or after the `body` paragraph whose vertical `y` range overlaps the top of the marginal note. Do not merge shoulder notes into body prose sentences.
  3. **Bottom apparatus zone (`footnote`)**:
     - Single-column footnotes: top-to-bottom below the dividing rule or whitespace gap.
     - Two-column footnotes at the foot of the page: read **all of the left footnote column top-to-bottom**, then **all of the right footnote column top-to-bottom**, even if the right footnote column begins slightly higher on the page than the left column.
  4. **Bottom furniture**: bottom-centered chapter-opening `folio` (if present), followed by any printer gathering signature (`noise`) or library stamp (`scanner_residue`).

---

## 3. Structural Block Types, Headings, Frontmatter & Plates
- `heading` (with mandatory `heading_level` `1..4`):
  - `heading_level: 1` — Book title on title/half-title page, Part division (`PART II.`), Major Letter (`LETTER I.`), Chapter number/title (`CHAPTER IV.`), or Appendix header (`APPENDIX E.`). When a chapter number (`CHAPTER IV.`) and its title (`LAND REVENUE IN MADRAS.`) are stacked as two distinct display lines, emit either one combined `heading` (`heading_level: 1` with `\n`) or `heading_level: 1` followed by `heading_level: 2`.
  - `heading_level: 2` — Major section heading within a chapter or sub-title of an appendix (`SIR THOMAS MUNRO'S RYOTWARI SETTLEMENT.`).
  - `heading_level: 3` — Numbered or italic subsection heading (`I. — Assessment of Dry Lands.`).
  - `heading_level: 4` — Minor analytic or run-in subheading.
- `toc_entry`:
  - Emit each row of a Table of Contents (`CONTENTS.`) or List of Appendices as a separate `toc_entry` block, preserving ditto marks (`„`) and the trailing printed page reference (`LETTER I. Central Provinces ... 1`, `APPENDIX W. Pensions in India ... 302`).
- `index_entry`:
  - Emit each entry in a back-of-book alphabetical Index as `index_entry` (reading Column 1 completely before Column 2).
- `blockquote`, `verse`, `epigraph`, `list_item`, `imprint`:
  - Use `blockquote` for indented extracts/correspondence quotes set in smaller type; `verse` for poetry/shlokas (preserving line breaks `\n`); `epigraph` for mottoes on title/chapter pages; `imprint` for publisher/printer colophons (`LONDON: KEGAN PAUL, TRENCH, TRÜBNER & CO., LTD.`).
  - Transcribed inscriptions, copper plates, colophons and manuscript extracts printed as numbered lines (`1.`, `(2)`) are `verse`: emit **one `verse` block per numbered line**, keeping its printed number and any indented turnover line (joined with `\n`) inside that block.
- `illustration` & `caption`:
  - Tightly frame genuine engravings, photographic plates, maps, diagrams, coats of arms, seals, or charts as `illustration` (with a concise factual description in `text`, e.g. `"Map of famine tracts in the Central Provinces, 1897"` — do **not** prefix `"[Illustration]"` inside `text`), and emit any printed title, legend, or plate number (`PLATE IV.`, `FIG. 2.`) printed **above or below** the graphic as a separate `caption` block.
  - Never classify tiny decorative printer rules, short typographic dividers (`— * —`), library stamps, or digitization logos as `illustration` — classify printer rules/dividers as `noise` and library stamps/logos as `scanner_residue`.

---

## 4. Footnotes, Callout Markers & Cross-Page Continuations
- **Inline & Tabular Callout Markers**:
  - Wrap **every** printed footnote reference marker in `body`, `heading`, `blockquote`, `verse`, `table_caption`, and `table_row` `cells` inside `<sup>...</sup>`:
    - Numeric callouts: `<sup>1</sup>`, `<sup>2</sup>`, or parenthesized/bracketed callouts `<sup>(1)</sup>`, `<sup>[1]</sup>`.
    - Typographic symbol callouts: `<sup>*</sup>`, `<sup>†</sup>`, `<sup>‡</sup>`, `<sup>§</sup>`, `<sup>‖</sup>`, `<sup>¶</sup>`, doubled `<sup>**</sup>`, `<sup>††</sup>`.
    - Alphabetic callouts: `<sup>a</sup>`, `<sup>b</sup>`.
  - Even when Victorian lead type prints an asterisk `*` or dagger `†` at cap-height without superscript reduction — whether before a figure (`*8,875`), trailing a number (`18,770,551*`), after punctuation (`districts,*`), or before a colon/dash (`says* :—`) — ALWAYS wrap the callout symbol in `<sup>...</sup>` (`<sup>*</sup>8,875`, `18,770,551<sup>*</sup>`, `districts,<sup>*</sup>`, `says<sup>*</sup> :—`) so deterministic apparatus linking pairs it with its footnote! (Do not wrap multiplication signs or decorative `* * *` section breaks in `<sup>`.)
- **`footnote` Block Fields**:
  - Standard labelled footnote: set `"note_label"` to the bare marker string (`"1"`, `"(1)"`, `"*"`, `"†"`, `"‡"`, `"§"`, `"‖"`, `"¶"`, `"a"`, or comma-joined `"*, †"` when a single consolidated note explicitly explains multiple symbols on that page) AND retain the marker wrapped in `<sup>...</sup>` at the start of `text` (e.g. `"note_label": "*"`, `"text": "<sup>*</sup> <i>Fifth Report from the Select Committee</i>, 1812, p. 84."`).
  - **Unlabelled Cross-Page or Cross-Column Split Footnote Continuation**:
    - Historical books frequently start a long footnote near the bottom of Page *N* and continue it onto the foot of Page *N+1* (or top of Footnote Column 2) **without repeating a marker**.
    - Whenever a block in the footnote zone begins mid-sentence or without a leading footnote marker because it continues an earlier footnote, you MUST set `"type": "footnote"`, `"note_label": null`, and `"continues_from_prev": true`!
  - **Multi-Paragraph Single Footnote**:
    - If a single long footnote spans two or more indented paragraphs on the same page where the second paragraph has no new marker, either keep both paragraphs inside one `footnote` block separated by `\n` OR emit the second paragraph with `"type": "footnote"`, `"note_label": null`, and `"continues_from_prev": true`.
  - **Unnumbered Apparatus Note (`Note.—` / `N.B.—`)**:
    - If a printed note at the foot of a table or page begins with `Note.—` or `N.B.—` and has no inline symbol/number callout in the body, emit `"type": "footnote"`, `"note_label": null`, `"continues_from_prev": false`, preserving `"<i>Note.</i>—..."` in `text`.
- **Cross-Page Continuation Flags (`continues_from_prev` / `continues_to_next`)**:
  - Set `"continues_to_next": true` on the final `body`, `blockquote`, `footnote`, or `table_row` of a page when the sentence or table continues onto the next page.
  - Set `"continues_from_prev": true` on the opening `body`, `blockquote`, `footnote`, or `table_row` of a page when it continues directly from the previous page.

---

## 5. Statistical, Revenue & Colonial Ledger Tables (`table_caption` + `table_row`)
Historical Indian economic and administrative tables require exact 2D structural decomposition:

1. **Table Titles & Headnotes**:
   - Emit table numbers and titles above a table (`TABLE IV.—Land Revenue and Remissions, 1871–1899.`) as `"type": "table_caption"`.
2. **Every Row is a `table_row` with Structured `cells[]`**:
   - Set `"table_role"` accurately on every `table_row`:
     - `"header"` — column header rows at the top of the table (including multi-tier spanning super-headers and unit rows like `Rs. | As. | P.` or `£ | s. | d.`).
     - `"subheader"` — full-width or grouped regional/period banner rows inside the table body (e.g. `<i>BENGAL PRESIDENCY.</i>` or `1890–91.`).
       A section heading printed on its own line inside a table (a department or category name with no figures beside it, often ending in a colon) is its own `subheader` row with blank cells. Figures printed on the following line belong to the following row: never move them up onto the heading's row, and never fold the heading into the next row's label.
     - `"data"` — normal observation/line-item rows.
     - `"subtotal"` — intermediate group sums (`Total N.-W. Provinces`, `Carried over`).
     - `"total"` — grand total, final summary, or bottom `TOTAL` row (`Total`, `Grand Total`).
   - Populate `"cells"` as an ordered left-to-right list of `{"text": "...", "colspan": 1, "rowspan": 1}` objects:
     - **Multi-Row Spanning Headers (`colspan` / `rowspan`)**: When a super-header such as `"European Officers."` spans two subcolumns `"No."` and `"Amount."` beneath it, emit `"colspan": 2` on `"European Officers."` in Header Row 1 so total effective column width is identical across all header and data rows!
     - **Leader-Dot Single-Statement Tables (`Item ........ Rs. As. P.`)**: Many 19th-century budgets and peasant household accounts omit vertical ink rules and connect item labels to amounts with leader dots (`Value of a pair of bullocks ........ 25  8  0`). Do **NOT** dump the entire line into a 1-cell row! Strip purely decorative leader dots (`......`) and emit separate cells matching the semantic columns: `[{"text": "Value of a pair of bullocks"}, {"text": "25"}, {"text": "8"}, {"text": "0"}]`.
     - **Pre-Decimal Currency Triplets (`Rs. As. P.` and `£ s. d.`)**: Whenever Rupees, Annas, and Pies (`Rs. | a. | p.` or `Rs. | As. | P.`) or Pounds, Shillings, and Pence (`£ | s. | d.`) appear in separate vertical alignments, emit 3 separate cells (`"25"`, `"8"`, `"0"`), never concatenated into one string.
     - **Blank & Nil Cells**: Always emit an explicit cell (`{"text": ""}` or `{"text": "—"}` or `{"text": "..."}`) for every empty or leader-dashed column position so rightward numbers never slide left into the wrong column!
     - **Stacked / Footnoted Numbers Inside a Single Cell**: Some colonial tables print a footnote figure or secondary sub-entry on a second line inside the same ruled box (e.g. `137,196` on line 1 and `*551` directly below it inside the same cell). Preserve the newline `\n` and `<sup>` inside that cell's `text` (`"137,196\n<sup>*</sup>551"`), or if they belong to two distinct horizontal rows, emit two `table_row` blocks — **never** fuse `137,196` and `551` into `137,196551`!
     - **Two-Page Horizontal Spreads (Verso + Recto)**: When a wide statistical statement stretches horizontally across a left (verso) page and its facing right (recto) page, extract all columns physically visible on the current leaf cleanly in left-to-right order (including any repeated stub index number on the recto leaf).
   - Set `"text"` on every `table_row` to the pipe-joined summary of `cells` (e.g. `"Berar | 2,45,610 | 8 | 0"`).

---

## 6. Scanline-Indexed Prose (`[L01]`) & End-of-Line Hyphenation
- **Physical Scanline Prefixing (`[L01]`, `[L02]`, ...)**:
  - For every multi-line `body`, `blockquote`, `footnote`, and `verse` block, prefix each physical printed line on the scan with `[L01] `, `[L02] `, `[L03] `, ... separated by `\n` (for example: `"[L01] The principle accepted is that <i>one-half of the net produce\n[L02] of the soil</i> is due to the Government as revenue, and\n[L03] this net produce is ascertained by deducting..."`).
  - When an inline tag (`<i>`, `<b>`, `<sc>`) continues across a line break, keep a single tag open across `\n[LXX]` rather than closing and re-opening it on every line.
  - Do **not** put `[LNN]` prefixes inside `table_row` `cells[]`, `folio`, `running_header`, or `toc_entry`.
  - Prefixing physical scan lines preserves exact 1-to-1 scanline geometry for deterministic end-of-line dehyphenation and prevents false streaming recitation halts on public-domain classics.
- **End-of-Line Hyphenation**:
  - When a word is hyphenated at the right margin across a line break inside a block (or at the very end of the last word on a page), preserve the printed hyphen + newline (`"[L04] calcula-\n[L05] tions"`, `"[L08] Rájput-\n[L09] ána"`) so the corpus-attested line-wrap resolver can distinguish soft end-of-line hyphens from genuine compound hyphens (`"North-Western"`, `"land-tax"`).
- **Handwritten Reader Marks vs. Printed Superscripts**:
  - Archival library copies often contain faint pencil ticks, vertical strokes, or brackets added by readers (e.g. `/` or `'` in prose). Never transcribe handwritten pencil ticks as printed `<sup>1</sup>` footnote callouts unless a matching printed `1` footnote or printed superscript numeral exists; instead add `"handwritten_annotation"` to `warning_codes`.

---

## 7. Worked Wire Examples

### Example A: Colonial Statistical Table with Spanning Headers, `Rs. As. P.`, Stacked Cell Callout, Split Footnote & Binder Signature
```json
{
  "printed_folio": "218",
  "page_orientation": "upright",
  "warning_codes": ["dense_apparatus"],
  "blocks": [
    {
      "type": "running_header",
      "bbox": [280, 52, 718, 74],
      "text": "STATISTICAL APPENDICES."
    },
    {
      "type": "folio",
      "bbox": [858, 52, 904, 74],
      "text": "218"
    },
    {
      "type": "heading",
      "heading_level": 1,
      "bbox": [370, 102, 628, 128],
      "text": "APPENDIX B."
    },
    {
      "type": "table_caption",
      "bbox": [140, 142, 860, 182],
      "text": "<i>Statement of Land Revenue Establishments, 1891–92.</i>"
    },
    {
      "type": "table_row",
      "table_role": "header",
      "bbox": [95, 195, 905, 232],
      "text": "Department. | European Officers. | Native Officers.",
      "cells": [
        { "text": "Department.", "colspan": 1, "rowspan": 2 },
        { "text": "European Officers.", "colspan": 2, "rowspan": 1 },
        { "text": "Native Officers.", "colspan": 3, "rowspan": 1 }
      ]
    },
    {
      "type": "table_row",
      "table_role": "header",
      "bbox": [95, 233, 905, 265],
      "text": "No. | Amount (Rs.). | Rs. | As. | P.",
      "cells": [
        { "text": "No.", "colspan": 1, "rowspan": 1 },
        { "text": "Amount (Rs.).", "colspan": 1, "rowspan": 1 },
        { "text": "Rs.", "colspan": 1, "rowspan": 1 },
        { "text": "As.", "colspan": 1, "rowspan": 1 },
        { "text": "P.", "colspan": 1, "rowspan": 1 }
      ]
    },
    {
      "type": "table_row",
      "table_role": "data",
      "bbox": [95, 270, 905, 322],
      "text": "Land Revenue | 412 | 137,196\n<sup>*</sup>551 | 84,210 | 12 | 6",
      "cells": [
        { "text": "Land Revenue", "colspan": 1, "rowspan": 1 },
        { "text": "412", "colspan": 1, "rowspan": 1 },
        { "text": "137,196\n<sup>*</sup>551", "colspan": 1, "rowspan": 1 },
        { "text": "84,210", "colspan": 1, "rowspan": 1 },
        { "text": "12", "colspan": 1, "rowspan": 1 },
        { "text": "6", "colspan": 1, "rowspan": 1 }
      ]
    },
    {
      "type": "table_row",
      "table_role": "data",
      "bbox": [95, 325, 905, 355],
      "text": "Forests | 89 | 31,404 | 12,090 | 3 | 6",
      "cells": [
        { "text": "Forests", "colspan": 1, "rowspan": 1 },
        { "text": "89", "colspan": 1, "rowspan": 1 },
        { "text": "31,404", "colspan": 1, "rowspan": 1 },
        { "text": "12,090", "colspan": 1, "rowspan": 1 },
        { "text": "3", "colspan": 1, "rowspan": 1 },
        { "text": "6", "colspan": 1, "rowspan": 1 }
      ]
    },
    {
      "type": "table_row",
      "table_role": "total",
      "bbox": [95, 360, 905, 395],
      "text": "Total | 501 | 169,151 | 96,301 | 0 | 0",
      "cells": [
        { "text": "Total", "colspan": 1, "rowspan": 1 },
        { "text": "501", "colspan": 1, "rowspan": 1 },
        { "text": "169,151", "colspan": 1, "rowspan": 1 },
        { "text": "96,301", "colspan": 1, "rowspan": 1 },
        { "text": "0", "colspan": 1, "rowspan": 1 },
        { "text": "0", "colspan": 1, "rowspan": 1 }
      ]
    },
    {
      "type": "footnote",
      "bbox": [95, 760, 905, 815],
      "note_label": null,
      "continues_from_prev": true,
      "continues_to_next": false,
      "text": "settlement officers in the North-Western Provinces, as shewn in Parliamentary Return No. 312."
    },
    {
      "type": "footnote",
      "bbox": [95, 820, 905, 868],
      "note_label": "*",
      "continues_from_prev": false,
      "continues_to_next": true,
      "text": "<sup>*</sup> Exchange compensation allowance paid to Covenanted Officers in Rájputána and"
    },
    {
      "type": "noise",
      "bbox": [790, 912, 825, 934],
      "text": "X 2"
    }
  ]
}
```

### Example B: Scholarly Prose with Shoulder Marginalia, Hunterian/IAST Diacritics, Inline Devanagari & End-of-Line Hyphenation
```json
{
  "printed_folio": "45",
  "page_orientation": "upright",
  "warning_codes": [],
  "blocks": [
    {
      "type": "running_header",
      "bbox": [240, 58, 760, 80],
      "text": "LAND ASSESSMENTS IN MADRAS."
    },
    {
      "type": "folio",
      "bbox": [865, 58, 902, 80],
      "text": "45"
    },
    {
      "type": "margin_note",
      "bbox": [72, 138, 195, 224],
      "text": "Sir T. Munro's Minute of 31st Dec. 1824."
    },
    {
      "type": "body",
      "bbox": [210, 135, 902, 460],
      "continues_from_prev": false,
      "continues_to_next": true,
      "text": "[L01] In the Baramahal and Carnatic districts, the ancient <i>mirásdárs</i> (मिरासदार)\n[L02] and village communities were set aside in favour of a direct <i>ryotwari</i>\n[L03] settlement<sup>1</sup> with each individual cultivator. As <sc>Sir Thomas Munro</sc> candidly\n[L04] observed in connexion with Rájputána and Canara, no assessment exceeding\n[L05] one-third of the gross produce could be levied without impoverishing the husband-\n[L06] man."
    },
    {
      "type": "footnote",
      "bbox": [210, 810, 902, 890],
      "note_label": "1",
      "continues_from_prev": false,
      "continues_to_next": false,
      "text": "<sup>1</sup> <i>Vide</i> Selection of Papers from the Records at the East-India House, vol. iii., p. 602."
    }
  ]
}
```

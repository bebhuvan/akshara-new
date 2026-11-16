# A Journey from Madras through the Countries of Mysore, Canara, and Malabar, Vol. II (1807)

- **Author**: Francis Buchanan-Hamilton (1762–1829)
- **Imprint**: London: T. Cadell and W. Davies (By Authority of the East India Company), 1807
- **Collection**: `indian-economic-history`
- **Source Provenance**: Internet Archive `journeyfrommadra02hami_2` (Princeton Theological Seminary Library copy, 598 PDF leaves, `350.1` optical DPI colour JP2 camera scans; `sources/journey-from-madras-vol-ii.originals.pdf` built with `min_match=0.9821`, clearing compression blots on 82 leaves; backup Wellcome Library `b30455091_0002`).
- **Complexity Class**: `C2`/`C3` (1807 Bulmer quarto typography, pre-decimal `Vir'-Ráya Fanams` / `£ s. d.` / continental decimal-comma tables, 8 copperplate engravings Plates XIII–XX including *wootz* steel furnace on leaf 34, curly-brace rice classifications, outer-margin itinerary/date glosses, and Hunterian acute romanization).
- **Rights**: Public domain globally (`PD-India+US+UK`, published 1807, author died 1829).

## Reader Choice (Canary 2026-11-16, `$0.71`)

- Ten hostile pages (`7, 8, 14, 34, 43, 278, 333, 384, 506, 592`) compared on `canary-flash` (`gemini-3.8-flash`, `$0.16`) vs `canary-hydrogen` (`gemini-4-hydrogen`, `$0.54`).
- Checked against 350-DPI `.originals.pdf` scans, **Hydrogen won 9–0 on substantive errors**:
  - **Tables & fractions**: On leaf 333, Flash merged the rule between `Bushels.` (`47,35`) and `£.` (`2`), inventing `47,352`, `47,351`, `47,352`, `39,461`; Hydrogen read all four rows accurately (`47,35 | 2 8 1`, etc.). Hydrogen also read `14 10¾` and `3 8½` on leaf 278 (Flash: `10 1/2`, `8 3/4`) and `154¼` on leaf 384 (Flash: `154½`).
  - **Accents & orthography**: Hydrogen preserved `Vírika` on leaf 43 (Flash: `Virika`), `Kiriim` on leaf 8 (Flash: `Kirïim`), and `Bazar Siliga,` on leaf 333.
  - **Layout**: Hydrogen classified `CONTENTS` (leaf 7) as `toc_entry` (Flash: `heading`) and curly-brace rice groups (leaf 592) as `list_item` with `}` (Flash interleaved `┐│├┘` box-drawing characters mid-sentence).
- **Known book quirks**:
  - Leaf 592 vertical en-fractions (`91¼`, `1, 864/1000`, `18½`, `9¼`, `17 49/50`) are emitted by Hydrogen as `<sup>num</sup><sub>den</sub>` without a slash.
  - Leaf 506 prints continental decimal commas (`8,715`, `4,8639`) and splits `£. | s. | d.` across three columns (`£3 10s. 8¾d.` balances exactly with `12d`/`20s` carries; `39,6448` is an authentic 1807 compositor slip for `36,6448`).
  - Leaf 594 prints folio `556` for sequential page `566`.

## Canonical Extraction & Scan Audit (`g4-hydrogen-batch-v1` + `surgical-verify-v1`, 2026-11-16, `$11.49`)

- **Run**: `g4-hydrogen-batch-v1` (`gemini-4-hydrogen --batch`, `598` leaves -> `584` extracted by Hydrogen, `14` blank/tissue skipped, `0` failed, `0` fallbacks; `$10.33` batch pages + `$0.45` 450-DPI blind totals + `$0.23` Stage 4 continuation arbiter = **`$11.0055`**) + `surgical-verify-v1` (`33` 450-DPI surgical crops across `28` leaves = **`$0.4882`**; **`33/33` = `100%` confirmed full-page Hydrogen accuracy** against ABBYY OCR near-misses including `2800` on leaf 115, `7000` on leaf 118, `140` on leaf 132, `174` on leaf 140, `141` on leaf 167, and `4 198/1000` on leaf 173).
- **Structure & Apparatus**: All 9 divisions (`Frontmatter`, `CONTENTS`, `CHAPTER VII`–`CHAPTER XIII`), `64` statistical tables, `22` cropped WebP copperplate figures (`fig-001`..`fig-022`, including *wootz* steel & Malabar iron furnaces, Mysore/Seringapatam cattle, sheep, ploughs, and hoes), and `407` cross-page prose joins (`25/25` Structural + `25/25` Apparatus).
- **Camera-JP2 Scan Audit (`scan_checks/2026-11-16.json` & `corrections/canonical.json`)**:
  - Visually verified all `15/15` flagged accent-drift words at 250–350 DPI on `.originals.pdf` — every single one was printed unaccented by the 1807 London compositor (Hydrogen `15/15` faithful).
  - Declared Homer's Greek quote on leaf 413 (`Αυτος γαρ εφελκεται ανδρα σιδηρος.`), verified Roman Tiberius coin epigraphy on leaf 339 (`TI CAESAR DIVI ΛVC F ΛVCVSTVS`) and 1807 italic cedilla `(Jenmçars)` on leaf 552, repaired 2 paper-speck false accents (`Vishńu -> Vishnu` leaf 170, `Alvangherì -> Alvangheri` leaf 449), and fixed leaf 333's 16-column header `rowspan`.
  - Verified `<unclear>` spans reflect physical 1807 defects on the Princeton witness (e.g., wormhole through `to` on leaf 405, margin ink blot on `Wa-cul` leaf 443, faint press impression on leaves 588–589).

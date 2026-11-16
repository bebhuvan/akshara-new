# A Journey from Madras through the Countries of Mysore, Canara, and Malabar, Vol. I (1807)

- **Author**: Francis Buchanan-Hamilton (1762–1829)
- **Imprint**: London: T. Cadell and W. Davies (By Authority of the East India Company), 1807
- **Collection**: `indian-economic-history`
- **Source Provenance**: Internet Archive `journeyfrommadra01hami_2` (Princeton Theological Seminary Library copy, 476 PDF leaves, `350.3` optical DPI colour JP2 camera scans; `sources/journey-from-madras-vol-i.originals.pdf` built with `min_match=0.9794`, clearing compression blots on 60 leaves; backup Wellcome Library `b30455091_0001`).
- **Complexity Class**: `C3` (1807 archaic typography with ligatures, pagodas/fanams/cash pre-decimal tables including sideways broadsides on pp. 414 & 450, copperplate engravings, marginalia/shoulder dates, and pre-IAST Orientalist romanization).
- **Rights**: Public domain globally (`PD-India+US+UK`, published 1807, author died 1829).

## Canonical Redo & Camera-JP2 Scan Audit (`g4-hydrogen-batch-v1`, 2026-11-16, `$8.65`)

- **Why redone**: Replaced `legacy-full-g37-pro-qwen-v1` (`60.0/100`), which read a `/Mask /JBIG2Decode` PDF (violating D23), relied on 21 Qwen-rescued pages (violating D9/D24), pointed to non-existent `journeyfrommadra01buch`, and extracted `0` copperplates.
- **Run**: `g4-hydrogen-batch-v1` (`gemini-4-hydrogen --batch`, `476` leaves -> `457` extracted 100% by Hydrogen, `19` blank/tissue skipped, `0` failed, `0` fallbacks; `$8.02` batch pages + `$0.12` same-reader `max_tokens_retry` + `$0.07` failed batch attempt + `$0.19` 450-DPI blind totals + `$0.25` Stage 4 continuation arbiter = **`$8.6484`**).
- **Structure, Plates & Apparatus**: All 9 divisions (`Frontmatter`, `INTRODUCTION`, `CONTENTS`, `CHAPTER I`–`CHAPTER VI`), `43` statistical tables, **`37` cropped WebP copperplate figures & maps** (`fig-001`..`fig-037`, including portraits of *Krishna Raja* and *Nandi Raja*, folding *Map Explanatory of THE ROUTE* on leaf 21, *Mysore still*, *Brahman with his wife and son*, glass/sugar/iron smelting & forging furnaces, *Oil-mill of Bangalore*, and *Single Yatam*), and `316` cross-page prose joins (`25/25` Structural + `25/25` Apparatus).
- **Camera-JP2 Scan Audit (`scan_checks/2026-11-16.json` & `corrections/canonical.json`)**:
  - Visually verified all `26/26` flagged accent-drift words at 250–280 DPI on `.originals.pdf` — every single one was printed unaccented by the 1807 London compositor, including intra-paragraph alternations (`Súdra`/`Sudra` on leaf 47, `Sannyasis`/`Sannyásis` on leaf 290; Hydrogen `26/26` faithful).
  - Verified authentic 1807 distinctions on leaves 167, 178 & 350 (`Beü Cullu`, `Para Brahmă` [breve] vs. `Brahmā` [macron] vs. `Brahmá` [acute]), repaired 1 margin-note paper speck (`Ghàts. -> Ghats.` on leaf 51), and set outer category `rowspan`s (`Fruits.` `4`, `Roots and Leaves.` `18`) on leaf 144's botanical table (`81.4 / 100` Rubric, `community`, `22` open review items).

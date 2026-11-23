# Dossier: *The Early History of the Tea Industry in North-East India* (`early-history-tea-industry`)

- **Author & Imprint**: Harold H. Mann, D.Sc. (Calcutta: Printed by D. L. Monro at The Calcutta General Printing Co., Ltd., Edinburgh Press, 300 Bowbazar Street, 1918; reprinted from the *Bengal Economic Journal* for private circulation).
- **Source Provenance**: Internet Archive `cu31924013772441` (Cornell University Library copy, 44 PDF leaves / 37 numbered pamphlet pages, `300.4` optical DPI; `.originals.pdf` rebuilt from `_jp2.zip` with `min_match=0.9737`, eliminating `2.50M` compression-blot pixels across 34 pages).
- **Canonical Run & Verification**: `g38-canonical-v1` (`gemini/gemini-3.8-flash`, `$0.2456`) + Stage 2.5 Surgical 450-DPI VLM Hotspot Verifier `surgical-verify-v1` (`$0.0350`, 8 zoomed crops) + Two-Round `P1 -> P2` diplomatic scan verification (`40/40` extracted leaves checked by machine and AI scan re-reads; current rubric and tier are in `CATALOG_STATUS.md`. No book is `source_certified` yet: that needs one named human per page, D37).
- **Architectural Structure (`chapter_map.json`)**:
  - `01` — *Title & Imprint* (leaves 1–4, folios 1–2)
  - `02` — *Part I — Government Experiments (1834–1840)* (leaves 5–20, folios 3–18, footnotes `1–23`)
  - `03` — *Part II — The Assam Company (1839–1856)* (leaves 21–44, folios 19–37, footnotes `1–22`, 3 statistical tables)
- **Verified Diplomatic Printing Quirks (Preserved Verbatim per AGENTS.md §D4)**:
  - **Edinburgh Press Foul-Case `8`-for-`3` Lead Numeral Slugs (3 Occurrences)**:
    1. **Leaf 6 (folio 4, fn. 1)**: Prints `Vol. 29 (1889), p. 53` (foul-case `1889` for `1839`; preserved diplomatically).
    2. **Leaf 10 (folio 8, fn. 8)**: Prints `on 8rd February 1835.` (foul-case `8rd` for `3rd`; preserved diplomatically).
    3. **Leaf 38 (folio 36, Table 3 row 2)**: 800-DPI JP2 sensor pixels and isolated single-row 450-DPI VLM crop (`surgical-verify-v1`) confirm the compositor literally set `1858` (closed figure-`8` slug) between `1852` and `1854` (historically `1853`; full-page VLM had smoothed `1858 -> 1853` from adjacent rows). Preserved diplomatically as `1858` in text and datasets.
  - **Leaf 17 (folio 15)**: Original Edinburgh Press compositor typo `'treament'` (for `'treatment'`) preserved verbatim; end-of-line hyphenated cardinal compound `twenty-\nnine cubits high` retained as `twenty-nine` matching Mann's house style (`twenty-five`, `twenty-two`, `eighty-five`).
  - **Leaf 29 (folio 27)**: Assam tea garden proper noun `Rokanhabbi` (`Rokanhabbi had 350 poorahs`) verified via `$0` OCR-witness singleton diff + 450-DPI surgical crop (`Rokanhahbi -> Rokanhabbi`).
  - **Leaf 36 (folio 34, fn. `[21]`)**: Body text prints inline `<sup>21</sup>` (`season²¹`), and the apparatus prints `Report dated May 6th, 1853.` on its own physical line below `²⁰ Report dated May 7th, 1852.`, **but the 1918 compositor omitted the lead numeral slug `21`**. Linked and rendered in square editorial brackets as `[21]` (`note_label="[21]"`).

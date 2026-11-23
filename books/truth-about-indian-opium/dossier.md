# Book Dossier — `truth-about-indian-opium`

- **Title**: *The Truth About Indian Opium*
- **Author**: G. Graham Dixon (Industries and Overseas Department, India Office, Whitehall)
- **Publication Year**: 1922 (London: His Majesty's Stationery Office)
- **Collection**: `indian-economic-history`
- **Internet Archive ID**: `truthaboutindian00grearich` (University of California Libraries, Documents Dept., Gift May 29, 1922)
- **Physical Extent**: 50 scan leaves (`2684 x 4244 px` = `500.1` optical DPI clean `.originals.pdf` rebuilt from `_jp2.zip`, eliminating `4.0M+` MRC blot pixels across 46/50 derivative PDF pages; `min_match = 0.9829`); printed pagination pp. `[i–ii]`, `1`–`43` (Leaves 3–47).
- **Edition Tier & Rubric Score**: **`Source-Certified` (`100.0 / 100.0`, `50/50` `P1 -> P2` verified leaves, `13/13` tables verified, `0` open hotspots)**

## Historical Significance & Quantitative Datasets (`13` Tables)
Official India Office statistical and policy monograph defending Government of India opium administration following the cessation of the China trade (1913) and the ratification of the Hague Opium Convention (1912) before the League of Nations. Ships **13 diplomatic + Tidy statistical datasets** (`datasets/datapackage.json`), including:
- **`tbl-001`–`tbl-005` (Leaves 11–12 / pp. 7–8)**: Ghazipur factory acreage & provision opium chests (`1905–06` to `1920–21`), Malwa opium purchases (`123 3/7 lbs.` excise chests), UP special cultivation, British India excise chest output, and Indian States poppy acreage (`1905–06` to `1919–20`).
- **`tbl-006`–`tbl-009` (Leaves 15, 16, 18 / pp. 11, 12, 14)**: British India internal excise consumption & sterling revenue (`1911–12` to `1919–20`), provincial issue prices per seer (`2·2 lbs.`), and provincial private possession limits in tolas (`180 grains`) for raw and prepared smoking opium (`1911–12` vs `1920–21`).
- **`tbl-010` (Leaf 31 / p. 27 — 90°-Rotated Landscape Broadside)**: Complete `22 x 17` (`374`-cell) export matrix of Indian opium chests by destination (`China/Hong Kong/Macao`, `Straits Settlements`, `UK`, `East Coast of Africa`, `Mauritius`, `Natal`, `Reunion`, `Aden`, `Ceylon`, `French Indo-China`, `Dutch East Indies`, `Philippines`, `Australia`, `Other Countries`, `Total`) from `1870–71` through `1919–20`.
- **`tbl-011`–`tbl-013` (Leaves 32–33 / pp. 28–29)**: Exports to Japan (`1911–12` to `1919–20`), gross sterling export sales revenue (`1910–11` to `1920–21`), and total opium revenue (`Excise + Export`) vs Gross Revenue of British India (`1910–11` to `1918–19`).

## Diplomatic Verification & Attested 1922 HMSO Arithmetic Slips (AGENTS.md §D4)
- **Primary Canonical Run (`g38-canonical-v1`) & Surgical Verification (`surgical-verify-v1`)**: `50/50` leaves extracted (`$0.4822` USD); `8/8` Stage 2.5 450-DPI witness-diff crops confirmed **`100%` original compositor ink** (`$0.0398` USD).
- **Curated Corrections (`corrections/canonical.json`, 4 entries)**:
  1. `p0012-b0003` (`tbl-004` header): Restored `123 3/7 lbs.` (`60` Indian seers) where VLM misread tiny vertical denominator `7` as Unicode `⅗` (`3/5`).
  2. `p0012-b0015` (`tbl-005`, `1907–08` Indian States acreage): Reconciled `cells[2]` (`1917,714`) to scan-verified **`191,714`** (matching `tagged_text`, caught by our `$0` `compute_table_row_internal_disagreements` guard).
  3. `p0047-b0002` & `p0047-b0004` (Bibliography, folio 43): Split run-on blocks into the `5` general and `6` Parliamentary Papers hanging-indent `list_item` entries matching folio 42.
- **Preserved 1922 HMSO Source Arithmetic Discrepancies (Verified at 500 DPI — Never Silently Altered)**:
  - **`tbl-010` (p. 27 sideways broadside)**: Every single one of the `374` cells matches the 1922 scan digit-for-digit. Four rows exhibit genuine 1922 HMSO horizontal sum discrepancies between itemized columns and printed `Total.`: `1885–86` (itemized `87,955` vs printed `87,956`), `1895–96` (itemized `60,836` vs printed `60,860`), `1900–01` (itemized `69,609` vs printed `69,708`), and `1916–17` (itemized `12,825` vs printed `12,829`).
  - **`tbl-013` (p. 29)**: Row `1913–14` prints `£2,635,444` for `Excise Revenue plus Sales for Export`, whereas `£1,356,066` (`tbl-006`) + `£1,279,478` (`tbl-012`) = `£2,635,544` (a genuine `£100` addition slip in the 1922 HMSO print).

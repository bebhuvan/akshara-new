# Imperial Gazetteer (1907–1909), Gazettes, District Gazetteers & SHRUG District Census Handbooks — Master Reference & High-PPI Scan Map (2026-11-18)

Permanent reference guide answering three curatorial questions for **Akshara**:
1. **Should we redo *The Imperial Gazetteer of India* (1907–1909) with our current VLM pipeline, and where are the `400–500 PPI` Western scans + historical/economic goldmines?**
2. **Which exact volumes across the other Gazette & Gazetteer families (*Selections from Calcutta Gazettes*, Walter Hamilton 1828, Thornton 1854, Campbell’s *Bombay Presidency Gazetteers*, *Provincial Series*, and *Madras/Bengal/UP District Gazetteers*) have verified Tier-S1 Western scans?**
3. **How do Paul Novosad / DevDataLab’s *District Census Handbooks (DCHBs, 1951–2011)* differ from colonial *District Gazetteers (1877–1930s)*?**

---

## 1. *The Imperial Gazetteer of India* (New Edition, 1907–1909, 26 Vols.)

### Why Redoing Vol. I and Digitizing Vols. II–IV Is High-Priority

- **Scan Quality & Triple-Redundant Western Provenance:** We verified clean Canon EOS 5D Mark II / Canon 5D colour Scribe `_jp2.zip` scans across **all 26 volumes**:
  - **Robarts – University of Toronto (`500 PPI`):** [`imperialgazette01hunt`](https://archive.org/details/imperialgazette01hunt) through [`imperialgazette05hunt`](https://archive.org/details/imperialgazette05hunt) (plus Vol. 11 [`imperialgazette11hunt`](https://archive.org/details/imperialgazette11hunt) & Vol. 19 [`imperialgazettee19hunt`](https://archive.org/details/imperialgazettee19hunt)). *(Note: UofT volumes carry a physical `"MICROFORMED BY PRESERVATION SERVICES"` library stamp on their endpaper, but visual inspection confirms the Archive.org scans themselves are crisp `500 PPI` original paper colour camera photographs.)*
  - **University of California Libraries (`400 PPI`):** `imperialgazettee01grea`, `03grea`–`10grea`, `12grea`–`25grea`.
  - **Robarts – UofT (`400 PPI`):** `imperialgazettee06greauoft`–`imperialgazettee25greauoft`.
  - **Atlas (`360 PPI`):** [`imperialgazettee26unse`](https://archive.org/details/imperialgazettee26unse) (includes Vol. 26 Revised 1931 Atlas plates).
- **Rights & Project Gutenberg Status:** `PD-Worldwide` (1907–1909 Clarendon Press imprints under Secretary of State for India; **`0` Project Gutenberg hits** in the `79,769`-row `pg_catalog.csv`).
- **Workspace Status:** Although an older-generation run of *Vol. I* existed historically, `imperial-gazetteer` is **not** yet re-compiled in the current `akshara_new` [`library/`](file:///home/bebhuvan/Documents/Akshara%20wokspace/akshara_new_portable/akshara_new/library/) portals (`general-heritage` / `indian-economic-history`). Re-extracting **Vol. I** on `gemini-3.8-flash` / `gemini-4-hydrogen` alongside **Vols. II, III, and IV** builds the flagship 4-volume *Indian Empire* suite.

---

### 1.1 Exact Economic & Historical Contents Inside Volumes I–IV (*The Indian Empire*)

All four introductory volumes are **continuous thematic monographs** written by leading specialists — **not** alphabetical dictionary entries:

| Vol. | Subtitle & Best Scan (`500 PPI` Primary + `400 PPI` Backup) | Chapter Breakdown (Verified from Printed TOC) & Core Economic / Historical Insights | Recommended Collection & Model |
| :--- | :--- | :--- | :--- |
| **Vol. I** *(1907)* | **Descriptive** (`614` pp.)<br>Primary: [`imperialgazette01hunt`](https://archive.org/details/imperialgazette01hunt) (`500 PPI`)<br>Backup: [`imperialgazettee01grea`](https://archive.org/details/imperialgazettee01grea) (`400 PPI`) | • Ch. I Physical Aspects (`pp. 1–49`)<br>• Ch. II Geology (`pp. 50–103`, **economic mineral belts**)<br>• Ch. III Meteorology (`pp. 104–156`, monsoon variability & drought zones)<br>• Ch. IV Botany (`pp. 157–212`, timber & cash-crop flora)<br>• Ch. V Zoology (`pp. 213–282`)<br>• **Ch. VI Ethnology and Caste (`pp. 283–348`, Sir Herbert Risley)**<br>• **Ch. VII Languages (`pp. 349–401`, Sir George Grierson)**<br>• **Ch. VIII Religions (`pp. 402–446`, William Crooke)**<br>• **Ch. IX Population (`pp. 447–499`, E. A. Gait — 1901 Census density, urban vs. rural ratios, occupational & internal migration stats)**<br>• Ch. X Public Health & Vital Statistics (`pp. 500–535`) | `general-heritage`<br>(`gemini-3.8-flash` Batch; escalate Ch. VI–VII linguistic tables if needed) |
| **Vol. II** *(1908)* | **Historical** (`624` pp.)<br>Primary: [`imperialgazette02hunt`](https://archive.org/details/imperialgazette02hunt) (`500 PPI`) | • **Ch. I Epigraphy (`pp. 1–88`, J. F. Fleet — royal land-grant copperplates & guild inscriptions)**<br>• Ch. II Prehistoric Antiquities (`pp. 89–100`)<br>• Ch. III Archaeology of Historical Period (`pp. 101–134`)<br>• **Ch. IV Numismatics (`pp. 135–154`, Vincent A. Smith — punch-marked coins, Kushan, Gupta & Sultanate coinage)**<br>• Ch. V Architecture (`pp. 155–205`, James Burgess)<br>• Ch. VI Sanskrit Literature (`pp. 206–269`, A. A. Macdonell)<br>• Chs. VII–X Early & Medieval North/South & Muhammadan India (`pp. 270–413`, V. A. Smith, R. Sewell, William Irvine)<br>• Ch. XI Vernacular Literature (`pp. 414–438`, G. A. Grierson)<br>• Chs. XII–XIV Marathas, European Settlements & British Rule (`pp. 439–530`) | `general-heritage`<br>(`gemini-3.8-flash`; escalate Ch. VI/XI Sanskrit/vernacular passages to Hydrogen) |
| **Vol. III** *(1907)* | **Economic** (`568` pp.)<br>Primary: [`imperialgazette03hunt`](https://archive.org/details/imperialgazette03hunt) (`500 PPI`)<br>Backup: [`imperialgazettee03grea`](https://archive.org/details/imperialgazettee03grea) (`400 PPI`) | **THE Single-Volume Economic Masterpiece:**<br>• **Ch. I Agriculture (`pp. 1–101`):** Crop belts, *kharif/rabi* cycles, irrigation wells/tanks/canals, **agricultural capital & rural indebtedness, Takkavi loans, co-operative credit societies**, cattle & crop yields.<br>• Ch. II Forests (`pp. 102–127`) & **Ch. III Mines & Minerals (`pp. 128–167`, Raniganj/Jharia coal, Kolar gold, Burma oil, salt, iron)**.<br>• **Ch. IV Arts and Manufactures (`pp. 168–256`, Sir George Watt):** Handloom weaving, Dacca muslin, silks, brocades, carpets, brassware, jute & cotton mills, artisan guilds & factory wages.<br>• **Ch. V Commerce and Trade (`pp. 257–315`, J. E. O'Conor):** Pre-colonial & EIC trade, Suez Canal & railways, sea-port exports/imports, tariffs, & balance of trade.<br>• **Ch. VI Irrigation and Navigation (`pp. 316–364`)** & **Ch. VII Railways and Roads (`pp. 365–417`)**.<br>• Ch. VIII Posts and Telegraphs (`pp. 418–446`).<br>• **Ch. IX Rents, Prices, and Wages (`pp. 447–474`):** Grain-rent vs. cash-rent transition, retail foodgrain price series (1861–1904), rural & urban wage indices.<br>• **Ch. X Famine (`pp. 475–502`, S. H. Butler):** Historical chronology of Indian famines, Famine Codes, mortality, and economic recovery. | **`indian-economic-history`** *(Top Priority!)*<br>(`gemini-3.8-flash` + table hotspots to Hydrogen) |
| **Vol. IV** *(1907)* | **Administrative** (`596` pp.)<br>Primary: [`imperialgazette04hunt`](https://archive.org/details/imperialgazette04hunt) (`500 PPI`)<br>Backup: [`imperialgazettee04grea`](https://archive.org/details/imperialgazettee04grea) (`400 PPI`) | **Fiscal, Land Revenue & Monetary History:**<br>• Chs. I–V Govt., Administrative Divisions, Native States, Foreign Relations, Legislation & Justice (`pp. 1–159`).<br>• **Ch. VI Finance (`pp. 160–203`, Sir William Meyer):** Mughal vs. British budgets, Home Charges, public debt, provincial contracts (`Mayo`–`Curzon` decentralizations), railway & military budgets.<br>• **Ch. VII Land Revenue (`pp. 204–241`, Sir Edward Maclagan):** Pre-colonial share (*Kharaj*/*Bhaga*), *Zamindari* Permanent Settlement, *Mahalwari*, *Ryotwari*, settlement surveys, & assessment incidence.<br>• **Ch. VIII Miscellaneous Revenue (`pp. 242–277`):** Opium monopoly, Salt tax, Excise (*Abkari*), Customs, Stamp & Income taxes.<br>• Chs. IX–XV Municipal Govt., Public Works, Army, Police, Education, Medical, Surveys (`pp. 278–512`).<br>• **Ch. XVI Currency and Banking (`pp. 513–526`, Sir William Meyer):** Mughal *muhrs/rupees*, 1835 silver rupee, post-1873 silver depreciation, **1893 closure of the mints, Gold Exchange Standard, Paper Currency, Presidency Banks & indigenous bankers**. | **`indian-economic-history`** *(Do right after Vol. III!)*<br>(`gemini-3.8-flash` + table hotspots) |

---

### 1.2 Complete 26-Volume Verified High-PPI Scan Map (`Vols. I–XXVI`, 1907–1909)

*(Do NOT use the 1881 1st ed. or 1885–87 2nd ed. copies like `imperialgazette01huntuoft` or `cu31924081223202` — all of them are superseded by the 1907–1909 26-volume 3rd edition below.)*

| Vol. | Contents / Alphabetical Span | Primary Scan (`500 PPI` / `400 PPI`) | Leaves | PPI | Verified Backup Scan (`400 PPI` JP2) | Priority |
| :---: | :--- | :--- | :---: | :---: | :--- | :--- |
| **I** | *The Indian Empire: Descriptive* | [`imperialgazette01hunt`](https://archive.org/details/imperialgazette01hunt) (UofT) | `614` | `500` | [`imperialgazettee01grea`](https://archive.org/details/imperialgazettee01grea) (UC `400`, `610` pp.) | **Tier 1 (Redo)** |
| **II** | *The Indian Empire: Historical* | [`imperialgazette02hunt`](https://archive.org/details/imperialgazette02hunt) (UofT) | `624` | `500` | — | **Tier 1** |
| **III** | ***The Indian Empire: Economic*** | [`imperialgazette03hunt`](https://archive.org/details/imperialgazette03hunt) (UofT) | `568` | `500` | [`imperialgazettee03grea`](https://archive.org/details/imperialgazettee03grea) (UC `400`, `570` pp.) | **Tier 1 (#1 Pick)** |
| **IV** | ***The Indian Empire: Administrative*** | [`imperialgazette04hunt`](https://archive.org/details/imperialgazette04hunt) (UofT) | `596` | `500` | [`imperialgazettee04grea`](https://archive.org/details/imperialgazettee04grea) (UC `400`, `594` pp.) | **Tier 1** |
| **V** | *Abāzai to Arcot* | [`imperialgazette05hunt`](https://archive.org/details/imperialgazette05hunt) (UofT) | `460` | `500` | [`imperialgazettee05grea`](https://archive.org/details/imperialgazettee05grea) (UC `400`, `462` pp.) | Skip for now *(A–Z ref)* |
| **VI** | *Argaon to Bardwān* | [`imperialgazettee06grea`](https://archive.org/details/imperialgazettee06grea) (UC) | `452` | `400` | [`imperialgazettee06greauoft`](https://archive.org/details/imperialgazettee06greauoft) (UofT `400`, `452` pp.) | Skip for now |
| **VII** | *Bareilly to Berasiā* | [`imperialgazettee07grea`](https://archive.org/details/imperialgazettee07grea) (UC) | `446` | `400` | [`imperialgazettee07greauoft`](https://archive.org/details/imperialgazettee07greauoft) (UofT `400`, `444` pp.) | Skip for now |
| **VIII** | *Berhampore to Bombay* | [`imperialgazettee08grea`](https://archive.org/details/imperialgazettee08grea) (UC) | `454` | `400` | [`imperialgazettee08greauoft`](https://archive.org/details/imperialgazettee08greauoft) (UofT `400`, `444` pp.) | Skip for now |
| **IX** | *Bomjur to Central India* | [`imperialgazettee09grea`](https://archive.org/details/imperialgazettee09grea) (UC) | `412` | `400` | [`imperialgazettee09greauoft`](https://archive.org/details/imperialgazettee09greauoft) (UofT `400`, `414` pp.) | Skip for now |
| **X** | *Central Provinces to Coompta* | [`imperialgazettee10grea`](https://archive.org/details/imperialgazettee10grea) (UC) | `414` | `400` | [`imperialgazettee10greauoft`](https://archive.org/details/imperialgazettee10greauoft) (UofT `400`, `412` pp.) | Skip for now |
| **XI** | *Coondapoor to Edwardesābād* | [`imperialgazette11hunt`](https://archive.org/details/imperialgazette11hunt) (UofT) | `426` | `500` | [`imperialgazettee11greauoft`](https://archive.org/details/imperialgazettee11greauoft) (UofT `400`, `422` pp.) | Skip for now |
| **XII** | *Einme to Gwālior* | [`imperialgazettee12grea`](https://archive.org/details/imperialgazettee12grea) (UC) | `462` | `400` | [`imperialgazettee12greauoft`](https://archive.org/details/imperialgazettee12greauoft) (UofT `400`, `466` pp.) | Skip for now |
| **XIII** | *Gyāraspur to Jais* | [`imperialgazettee13grea`](https://archive.org/details/imperialgazettee13grea) (UC) | `422` | `400` | [`imperialgazettee13greauoft`](https://archive.org/details/imperialgazettee13greauoft) (UofT `400`, `424` pp.) | Skip for now |
| **XIV** | *Jaisalmer to Karā* | [`imperialgazettee14grea`](https://archive.org/details/imperialgazettee14grea) (UC) | `438` | `400` | [`imperialgazettee14greauoft`](https://archive.org/details/imperialgazettee14greauoft) (UofT `400`, `436` pp.) | Skip for now |
| **XV** | *Karāchi to Kotāyam* | [`imperialgazettee15grea`](https://archive.org/details/imperialgazettee15grea) (UC) | `446` | `400` | [`imperialgazettee15greauoft`](https://archive.org/details/imperialgazettee15greauoft) (UofT `400`, `448` pp.) | Skip for now |
| **XVI** | *Kotchāndpur to Mahāvinyaka* | [`imperialgazettee16grea`](https://archive.org/details/imperialgazettee16grea) (UC) | `458` | `400` | [`imperialgazettee16greauoft`](https://archive.org/details/imperialgazettee16greauoft) (UofT `400`, `464` pp.) | Skip for now |
| **XVII** | *Mahbūbābād to Morādābād* | [`imperialgazettee17grea`](https://archive.org/details/imperialgazettee17grea) (UC) | `448` | `400` | [`imperialgazettee17greauoft`](https://archive.org/details/imperialgazettee17greauoft) (UofT `400`, `450` pp.) | Skip for now |
| **XVIII** | *Moram to Nayāgarh* | [`imperialgazettee18grea`](https://archive.org/details/imperialgazettee18grea) (UC) | `450` | `400` | [`imperialgazettee18greauoft`](https://archive.org/details/imperialgazettee18greauoft) (UofT `400`, `452` pp.) | Skip for now |
| **XIX** | *Nāyakanhatti to Parbhani* | [`imperialgazettee19hunt`](https://archive.org/details/imperialgazettee19hunt) (UofT) | `440` | `500` | [`imperialgazettee19grea`](https://archive.org/details/imperialgazettee19grea) / `19greauoft` (`400`, `436`/`438` pp.) | Skip for now |
| **XX** | *Pārdi to Pusad* | [`imperialgazettee20grea`](https://archive.org/details/imperialgazettee20grea) (UC) | `446` | `400` | [`imperialgazettee20greauoft`](https://archive.org/details/imperialgazettee20greauoft) (UofT `400`, `448` pp.) | Skip for now |
| **XXI** | *Pushkar to Salween* | [`imperialgazettee21grea`](https://archive.org/details/imperialgazettee21grea) (UC) | `446` | `400` | [`imperialgazettee21greauoft`](https://archive.org/details/imperialgazettee21greauoft) (UofT `400`, `446` pp.) | Skip for now |
| **XXII** | *Samadhiāla to Singhāna* | [`imperialgazettee22grea`](https://archive.org/details/imperialgazettee22grea) (UC) | `458` | `400` | [`imperialgazettee22greauoft`](https://archive.org/details/imperialgazettee22greauoft) (UofT `400`, `458` pp.) | Skip for now |
| **XXIII** | *Singhbhum to Trashi-Chöd-Zong* | [`imperialgazettee23grea`](https://archive.org/details/imperialgazettee23grea) (UC) | `458` | `400` | [`imperialgazettee23greauoft`](https://archive.org/details/imperialgazettee23greauoft) (UofT `400`, `456` pp.) | Skip for now |
| **XXIV** | *Travancore to Zīra* | [`imperialgazettee24grea`](https://archive.org/details/imperialgazettee24grea) (UC) | `458` | `400` | [`imperialgazettee24greauoft`](https://archive.org/details/imperialgazettee24greauoft) (UofT `400`, `460` pp.) | Skip for now |
| **XXV** | *General Index* | [`imperialgazettee25grea`](https://archive.org/details/imperialgazettee25grea) (UC) | `678` | `400` | [`imperialgazettee25greauoft`](https://archive.org/details/imperialgazettee25greauoft) (UofT `400`, `678` pp.) | Skip (Index only) |
| **XXVI** | *Atlas (Maps)* | [`imperialgazettee26unse`](https://archive.org/details/imperialgazettee26unse) | `326` | `360` | — | Image Atlas only |

---

## 2. Other High-Value Gazettes & Gazetteer Families (All Verified on IA & Checked Against PG)

### Family A: *Selections from Calcutta Gazettes (1784–1823)* (5 Vols., ed. W. S. Seton-Karr & H. D. Sandeman)
Never digitize the 1,000+ raw weekly government gazettes (*The Gazette of India* / *Calcutta Gazette*). Instead, these **5 curated volumes** extract every historically valuable news item, shipping price-current, commodity auction, social letter, and Mysore/Maratha war bulletin from 1784–1823.

- **Project Gutenberg Status:** Verified **`0` PG hits** across all 5 volumes *(note: Archive.org's `selectionsfromca49366gut` / PG `#49366` is "Selections from Cassell & Company", NOT Calcutta Gazettes)*.

| Vol. | Period Covered | Editor & Pub. Year | Best Archive.org Scan(s) | Leaves | PPI | Target Pipeline |
| :---: | :--- | :--- | :--- | :---: | :---: | :--- |
| **Vol. 1** | **1784–1788** | W. S. Seton-Karr (1864) | [`b29353142_0001`](https://archive.org/details/b29353142_0001) (Wellcome)<br>Alt: [`india.history.resource.85113`](https://archive.org/details/india.history.resource.85113) | `316` | `300` | `indian-economic-history` / `general-heritage` |
| **Vol. 2** | **1789–1797** | W. S. Seton-Karr (1865) | [`selectionsfromca02setoiala`](https://archive.org/details/selectionsfromca02setoiala) (UC Libs)<br>Backup: [`b29353142_0002`](https://archive.org/details/b29353142_0002) (Wellcome `300`, `646` pp.) | `654` | `400` | `indian-economic-history` |
| **Vol. 3** | **1798–1805** | W. S. Seton-Karr (1868) | [`selectionsfromc00kargoog`](https://archive.org/details/selectionsfromc00kargoog) (Google)<br>Backup: [`india.history.resource.108206`](https://archive.org/details/india.history.resource.108206) (`300 PPI`) | `626` | `300`+ | `indian-economic-history` |
| **Vol. 4** | **1806–1815** | H. D. Sandeman (1868) | [`selectionsfromca04seto`](https://archive.org/details/selectionsfromca04seto) (UC Libs) | `582` | `400` | `indian-economic-history` |
| **Vol. 5** | **1816–1823** | H. D. Sandeman (1869) | [`in.ernet.dli.2015.207229`](https://archive.org/details/in.ernet.dli.2015.207229) *(check [`selectionsfromc01unkngoog`](https://archive.org/details/selectionsfromc01unkngoog) `574` pp., `600 PPI` first via canary to confirm vol)* | `—` | `600` | `indian-economic-history` |

---

### Family B: Early Standalone Gazetteers — Walter Hamilton (1828) & Edward Thornton (1854)

- **Walter Hamilton, *The East-India Gazetteer* (2nd rev. ed., 2 vols., 1828, `0` PG hits):**
  - **Vol. 1 (`A–H`, `710` leaves, `500 PPI` Getty):** [`eastindiagazette01hami`](https://archive.org/details/eastindiagazette01hami) + Wellcome `500 PPI` backup [`b29329772_0001`](https://archive.org/details/b29329772_0001) (`714` pp.).
  - **Vol. 2 (`I–Z`, `790` leaves, `500 PPI` Getty):** [`eastindiagazette02hami`](https://archive.org/details/eastindiagazette02hami) + Wellcome `500 PPI` backup [`b29329772_0002`](https://archive.org/details/b29329772_0002) (`788` pp.).
  - *Note:* Use an alphabetical `chapter_map.json` (`Preface`, `Letter A`–`Letter H` for Vol. 1; `Letter I`–`Letter Z` for Vol. 2) so `book_ast.py` groups articles cleanly without splitting on running headers (`ACHEEN.`).
- **Edward Thornton, *A Gazetteer of the Territories Under the Government of the East-India Company* (1854 / 1857, `0` PG hits):**
  - Optional Phase-2 pre-1857 Revolt benchmark: [`agazetteerterri00thorgoog`](https://archive.org/details/agazetteerterri00thorgoog) (`785` pp.).

---

### Family C: Sir James MacNabb Campbell (1846–1903), *Gazetteer of the Bombay Presidency* — Complete 21-Volume Cornell `300 PPI` Shelf

Unlike ordinary administrative handbooks, Campbell turned the *Bombay Gazetteer* into monumental economic and social history monographs. Nearly every district volume shares a standardized chapter template where **Chapters IV–VI** are gold for `indian-economic-history`:
- **Ch. III Population:** Detailed ethnography of merchant castes (*Vanis*, *Bhatias*, *Lohanas*, *Parsis*), artisan guilds, and village communities.
- **Ch. IV Agriculture & Famines:** Crop patterns, black-soil cotton cultivation, irrigation wells, and famine chronologies from the 17th–19th centuries.
- **Ch. V Capital, Bankers, Moneylenders, Wages & Prices:** Interest rates, *Hundis*, indigenous banking firms, the **1875 Deccan Riots**, Deccan Agriculturists' Relief Act, artisan wages, and historical grain price tables.
- **Ch. VI Trade & Crafts:** Pre-colonial caravan/sea trade (`100 BCE–1882`), fairs, guilds (*mahajans/panchayats*), handloom weaving, silk/copper crafts.

> [!CAUTION]
> **Project Gutenberg Check:** *Vol. I, Part I: History of Gujarát* (`1896`) IS already on Project Gutenberg as **PG `#54652`** — exclude it. Every one of the **21 Cornell district/Bombay City volumes below has `0` PG hits**.

#### Priority Picks Inside Campbell’s Bombay Shelf
1. **Vol. XXVI, Parts I–III: *Materials Towards a Statistical Account of the Town and Island of Bombay* (1893–1894)** (`cu31924070623768`, `cu31924070623776`, `cu31924070623784`) — History, trade, docks, shipping, marine, gunpowder, and EIC revenue of Mumbai (`1664–1894`)!
2. **Vol. XVIII, Parts I & II: *Poona* (1885)** (`cu31924070623677`, `cu31924070623685`) — Detailed chapter on the 1875 Deccan Riots, moneylenders, wages, prices, and Peshwa-era agrarian history!
3. **Vol. XIII, Parts I–II & Vol. XIV: *Thana* (1882)** (`cu31924084672942`, `cu31924070623610`, `cu31924070623628`) — Konkan ports (Bassein, Chaul, Kalyan), salt works, Shivaji’s Konkan wars, and Portuguese archives!

#### Full Map of Cornell’s `300 PPI` *Bombay Gazetteer* Collection

| Archive.org ID (`300 PPI` JP2) | Vol. | District / Subject | Pub. Year | Leaves |
| :--- | :--- | :--- | :---: | :---: |
| [`cu31924070623198`](https://archive.org/details/cu31924070623198) | **Vol. III** | *Kaira and Panch Mahals* | 1879 | `354` |
| [`cu31924070623537`](https://archive.org/details/cu31924070623537) | **Vol. V** | *Cutch, Palanpur, and Mahi Kantha* | 1880 | `496` |
| [`cu31924070623545`](https://archive.org/details/cu31924070623545) | **Vol. VI** | *Rewa Kantha, Narukot, Cambay, and Surat States* | 1880 | `302` |
| [`cu31924070623578`](https://archive.org/details/cu31924070623578) | **Vol. X** | *Ratnagiri and Savantvadi* | 1880 | `518` |
| [`cu31924070623594`](https://archive.org/details/cu31924070623594) | **Vol. XII** | *Khandesh* | 1880 | `652` |
| [`cu31924084672942`](https://archive.org/details/cu31924084672942) | **Vol. XIII, Pt. I** | *Thana (Geography, Castes, Agriculture, Capital & Trade)* | 1882 | `422` |
| [`cu31924070623610`](https://archive.org/details/cu31924070623610) | **Vol. XIII, Pt. II** | *Thana (History, Sub-Divisions & Revenue)* | 1882 | `372` |
| [`cu31924070623628`](https://archive.org/details/cu31924070623628) | **Vol. XIV** | *Thana: Places of Interest* (Elephanta, Kanheri, Bassein) | 1882 | `472` |
| [`cu31924070623644`](https://archive.org/details/cu31924070623644) | **Vol. XV, Pt. II** | *Kanara* (Pepper/spice ports, Honavar, Karwar trade `100 BCE–1882`) | 1883 | `390` |
| [`cu31924070623651`](https://archive.org/details/cu31924070623651) | **Vol. XVI** | *Nasik* | 1883 | `706` |
| [`cu31924070623677`](https://archive.org/details/cu31924070623677) | **Vol. XVIII, Pt. I** | *Poona (Geology, Botany, Population & Castes)* | 1885 | `598` |
| [`cu31924070623685`](https://archive.org/details/cu31924070623685) | **Vol. XVIII, Pt. II** | *Poona (Agriculture, Capital, Deccan Riots, Wages, Prices & Trade)* | 1885 | `550` |
| [`cu31924070623701`](https://archive.org/details/cu31924070623701) | **Vol. XIX** | *Satara* | 1885 | `700` |
| [`cu31924070623719`](https://archive.org/details/cu31924070623719) | **Vol. XX** | *Sholapur* | 1884 | `562` |
| [`cu31924070623727`](https://archive.org/details/cu31924070623727) | **Vol. XXI** | *Belgaum* | 1884 | `652` |
| [`cu31924070623743`](https://archive.org/details/cu31924070623743) | **Vol. XXIII** | *Bijapur* | 1884 | `722` |
| [`cu31924070623750`](https://archive.org/details/cu31924070623750) | **Vol. XXV** | *Botany of the Bombay Presidency* | 1886 | `432` |
| [`cu31924070623768`](https://archive.org/details/cu31924070623768) | **Vol. XXVI, Pt. I** | *Materials Towards a Statistical Account of Bombay Town & Island: History* | 1893 | `522` |
| [`cu31924070623776`](https://archive.org/details/cu31924070623776) | **Vol. XXVI, Pt. II** | *Bombay Town & Island: Trade, Docks, Shipping & Fortifications* | 1894 | `554` |
| [`cu31924070623784`](https://archive.org/details/cu31924070623784) | **Vol. XXVI, Pt. III** | *Bombay Town & Island: Marine, Revenue & Finance (1664–1894)* | 1894 | `709` |
| [`cu31924070623792`](https://archive.org/details/cu31924070623792) | **Vol. XXVII** | *General Index to the Gazetteer of the Bombay Presidency* | 1904 | `424` |

*(Additional high-value Google scans of Campbell’s Bombay series include [`gazetteerbombay14enthgoog`](https://archive.org/details/gazetteerbombay14enthgoog) `450 PPI` `808` pp.)*

---

### Family D: *Imperial Gazetteer Provincial Series* & Other Flagship *District Gazetteers*

- **Imperial Gazetteer Provincial Series (1908–1909):** Condensed 1–2 volume syntheses per province (`600 PPI` Google scans [`imperialgazette05unkngoog`](https://archive.org/details/imperialgazette05unkngoog) `485` pp., [`imperialgazette06unkngoog`](https://archive.org/details/imperialgazette06unkngoog) `543` pp.; Bengal Vols. 1–2 [`imperial_gazetteer_of_india_provincial_series_bengal_1`](https://archive.org/details/imperial_gazetteer_of_india_provincial_series_bengal_1) & [`bengal_2`](https://archive.org/details/imperial_gazetteer_of_india_provincial_series_bengal_2)).
- **Madras District Gazetteers:** `600 PPI` Google scan [`madrasdistrictg00baligoog`](https://archive.org/details/madrasdistrictg00baligoog) (`437` pp., 1908) — look for the A-Volumes of **Tanjore** (F. R. Hemingway, 1906) and **Malabar** (C. A. Innes, 1908).

---

## 3. Paul Novosad / SHRUG’s *District Census Handbooks (DCHBs)* vs. *District Gazetteers*

You asked about [DevDataLab’s India Population Census District Handbook Archive (1951–2011)](https://census.devdatalab.org/district-handbooks-archive/) led by Paul Novosad and Sam Asher (**SHRUG**). **Yes — District Census Handbooks (DCHBs) and District Gazetteers are two completely different types of books**, even though both are organized one district at a time.

### What DCHBs Are Historically (and How They Relate to Colonial Gazetteers)
In British India, each district actually had **two** companion volumes:
1. **The "A-Volume" (*District Gazetteer*, narrative prose):** Published once every 25–30 years; chapters on physical geography, regional history, castes, agriculture, moneylending, handicrafts, land revenue, and towns.
2. **The "B-Volume" (*Statistical Tables*) & Provincial *Village Statistics*:** Thin tabular supplements updated every 10 years after the census.

After Independence in **1951**, the Census of India replaced those decennial colonial B-Volumes / *Village Statistics* with the **District Census Handbook (DCHB)**, published every census year (`1951, 1961, 1971, 1981, 1991, 2001, 2011`), while state governments separately published narrative *State/District Gazetteers* in the 1950s–1980s.

### Side-by-Side Comparison

| Dimension | Colonial **District Gazetteers** (*"A-Volumes"*, 1877–1930s) | Paul Novosad / SHRUG **District Census Handbooks (DCHBs)** (1951–2011) |
| :--- | :--- | :--- |
| **Content & Format** | **90% narrative prose** (plus summary chapter tables) — history, revenue settlements, trade routes, craft descriptions, wages, prices, castes, famines. | **90% wide numerical & code tables** (*Village Directory*, *Town Directory*, *Primary Census Abstract*) with a short introductory note. |
| **Spatial Granularity** | **District and Taluka/Tehsil** level (plus individual descriptive articles on major towns and historical monuments). | **Every single village and town** (`1,000–3,000` village rows per book; `~600,000` villages across India) mapped to census location codes. |
| **Typical Metrics Recorded** | Interest rates, land-tenure custom, weaving castes, soil classes, historical famines, ancient/Mughal/Maratha inscriptions and dynasties. | Per-village hectares, households, male/female population, SC/ST, literacy, cultivators vs. agricultural labourers, school/medical/water/power/road codes. |
| **Gate 0 Copyright Status** | **100% Public Domain Worldwide (`1877–1930`)** — clean for Akshara. | **1951–2011 imprints** (`> 1930` US cutoff; `1971–2011` still within India's 60-yr government copyright term under s. 28, though released as open public data by DevDataLab). |
| **Best Pipeline & End-Use** | **Akshara (`akshara_new`):** Readable digital editions & semantic search across India's regional economic & social history. | **SHRUG / Econometric CSVs:** DevDataLab is already extracting these tables into harmonized longitudinal CSV/GIS panels extending SHRUG back to 1951. |

**Bottom Line:** Do **not** duplicate DevDataLab’s work on the 1951–2011 tabular DCHBs (`census.devdatalab.org` is built specifically for village-level econometric panels). Instead, focus Akshara on **Walter Hamilton (1828)**, ***The Imperial Gazetteer* Vols. I–IV (1907–1909)**, ***Selections from Calcutta Gazettes* (1784–1823)**, and **Campbell’s *Bombay Presidency Gazetteers* (`Vol. XXVI Bombay City`, `Vol. XVIII Poona`, `Vols. XIII–XIV Thana`)** — the narrative historical and economic treasures that modern tabular pipelines don't touch.


---

## 4. Should We Digitize District Census Handbooks (DCHBs), Are They on Archive.org, and What Other "Handbooks & Manuals" Are Worth Doing?

### 4.1 Direct Answer on Post-1951 *District Census Handbooks (DCHBs)*

1. **Are all the District Census Handbooks on Archive.org?**
   **No.** A search for `title:"District Census Handbook"` on Archive.org returns only **`28` scattered items** (mostly individual Punjab districts like Ludhiana/Firozpur 1961–1981 and random 2011 PDFs). The bulk collection (`2,000+` district volumes across seven decennial censuses `1951–2011`) lives on **Paul Novosad & DevDataLab’s own archive** ([census.devdatalab.org/district-handbooks-archive](https://census.devdatalab.org/district-handbooks-archive/)):
   - **1951:** `309` districts (`258` complete, `27` partial gaps, `24` missing)
   - **1961:** `340` districts (`308` complete, `2` partial, `30` missing)
   - **1971:** `356` districts (`270` complete, `79` partial, `7` missing)
   - **1981:** `412` districts (`365` complete, `23` partial, `24` missing)
   - **1991:** `452` districts (`110` complete, `9` partial, `333` missing)
   - **2001:** `592` districts (`488` complete, `6` partial, `98` missing)
   - **2011:** `640` districts (`639` complete, `1` partial)

2. **Should We Digitize These Post-1951 DCHBs on Akshara?**
   **No — for three clear reasons:**
   - **Not Reading Books:** DCHBs are `90%+` dense multi-column village-directory and primary-census-abstract code spreadsheets (`1,000–3,000` village rows per book) meant to be queried in SQL/Stata/R, **not** read as books in an e-reader portal.
   - **Duplicate Effort vs. DevDataLab:** DevDataLab’s stated roadmap on that page is explicitly: *"Digitise village and town tables (Extract the Primary Census Abstract and Village Directory into structured data)"* and link them into the open **SHRUG** panel dataset back to 1951. Running VLM extraction across 2,000+ huge tabular PDFs on Akshara would spend thousands of dollars to produce prose HTML for spreadsheets that economists are already turning into clean CSVs.
   - **Gate 0 Copyright Constraints:** `1951–2011` DCHBs fail our strict `<= 1930` US Public Domain rule (`1971–2011` DCHBs are also still within India's 60-year government copyright window under s. 28).

---

### 4.2 Four Families of Pre-1930 Indian *Handbooks & Manuals* (`0` PG Hits Verified) That ARE Worth Digitizing

Whereas post-1951 Census Handbooks are raw village spreadsheets, **19th- and early-20th-century Indian "Manuals" and "Handbooks"** (`1859–1924`) are **extraordinary narrative and economic works**, all `PD-Worldwide` (`<= 1930` US + India s. 22/28) and absent from Project Gutenberg (`pg_catalog.csv` verified).

#### Family 1: *Madras District & Presidency Manuals* (`1868–1895`, precursors to the District Gazetteers)
Before the *Madras District Gazetteers* began in 1906, senior Collector-scholars wrote exhaustive **"District Manuals"** — several of which have **broken Tamil Tesseract OCR on Archive.org (`tdl.*`)**, so Akshara’s VLM pipeline will recover their first searchable English editions:

| Author & Year | Title | Economic & Historical Highlights | Verified Archive.org Scan(s) | PPI / Pages |
| :--- | :--- | :--- | :--- | :---: |
| **William Logan** (1887 / 1891) | ***Malabar* (*The Malabar Manual*, Vols. 1–2) & *Collection of Treaties Relating to British Affairs in Malabar*** | The unmatched Bible of Kerala history, *Janmam/Kanam* tenures, spice monopolies, Zamorins, and Mapilla agrarian history (`0` PG hits). | Vol. 1: [`MalabarLogan`](https://archive.org/details/MalabarLogan) (`400 PPI`)<br>Vol. 2: [`malabar_manual_volume2`](https://archive.org/details/malabar_manual_volume2) (`300 PPI`, `444` pp.)<br>Treaties: [`collectionoftrea00loga`](https://archive.org/details/collectionoftrea00loga) (`300 PPI`, `496` pp.) | `300–400 PPI` |
| **J. H. Nelson** (1868) | ***The Madura Country: A Manual* (Parts I–V)** | Landmark 1868 synthesis of Pandya, Nayak of Madurai, and Marava history, Poligar tenures, and temple endowments *(corrupt Tamil OCR on `tdl.*`)*. | [`tdl.37543-the-madura-country-a-manual-compiled-by-order-of-the-madras-government`](https://archive.org/details/tdl.37543-the-madura-country-a-manual-compiled-by-order-of-the-madras-government) (`400 PPI`)<br>[`MaduraCountryManualJHNelson`](https://archive.org/details/MaduraCountryManualJHNelson) (`600 PPI`) | `400–600 PPI` |
| **C. S. Crole** (1879) | ***The Chingleput, Late Madras, District: A Manual*** | Contains the classic historical treatise on Tamil ***Mirasi* hereditary village rights**, Pallava/Chola relics at Mamallapuram & Kanchipuram, and weaving villages. | [`wbsl.16053`](https://archive.org/details/wbsl.16053) / [`the-chingleput-late-madras-district`](https://archive.org/details/the-chingleput-late-madras-district) | `600 PPI` |
| **H. Le Fanu** (1883) | ***A Manual of the Salem District in the Presidency of Madras*** | Direct 1883 continuation of Munro & Read’s 1790s *Baramahal Records* (iron smelting, textiles, ryotwari assessments). | [`amanualsalemdis00fanugoog`](https://archive.org/details/amanualsalemdis00fanugoog) | `540` pp. |
| **A. J. Stuart** (1879) | ***A Manual of the Tinnevelly District in the Presidency of Madras*** | Tirunelveli black-cotton soil economy, Tamiraparani river anicuts, pearl fishery, and Poligar wars *(corrupt Tamil OCR on `tdl.*`)*. | [`tdl.49036-a-manual-of-the-tinnevelly-district-in-the-presidency-of-madras`](https://archive.org/details/tdl.49036-a-manual-of-the-tinnevelly-district-in-the-presidency-of-madras) | `500 PPI` |
| **Sir F. A. Nicholson** (1887) | ***Manual of the Coimbatore District in the Presidency of Madras*** | Written by the author of the 1895 *Agricultural Banks* report; deep study of Kongu well-irrigation, cotton, and cattle economy. | [`ManualOfTheCoimbatoreDistrictInThePresidencyOfMadras`](https://archive.org/details/ManualOfTheCoimbatoreDistrictInThePresidencyOfMadras) | `—` |
| **C. D. Maclean** (1885–1893) | ***Manual of the Administration of the Madras Presidency* (3 vols.)** | Institutional anatomy + **Vol. III Glossary** explaining every South Indian revenue, agricultural, and caste term. | [`india.history.resource.78017`](https://archive.org/details/india.history.resource.78017) & [`77906`](https://archive.org/details/india.history.resource.77906) (`300 PPI`) | `300 PPI` |

#### Family 2: Commercial, Agricultural & Craft Handbooks (`indian-economic-history`)
| Author & Year | Title | Economic & Historical Highlights | Verified Archive.org Scan(s) | Leaves / PPI |
| :--- | :--- | :--- | :--- | :---: |
| **Sir George Watt** & **Percy Brown** (1903) | ***Indian Art at Delhi, 1903* (Official Exhibition Handbook)** | Watt’s definitive handbook of **Indian artisans and crafts** (metalwork, enamel, ivory, kincobs, carpets, calicoes, woodcarving) with workshops and prices across all regions. | [`indianartatdelhi00indiuoft`](https://archive.org/details/indianartatdelhi00indiuoft) (UofT `500 PPI`, `800` pp.)<br>Backup: [`cu31924010093056`](https://archive.org/details/cu31924010093056) (Cornell `300`, `786` pp.) | `800` pp. / `500 PPI` |
| **C. W. E. Cotton** (1919) | ***Handbook of Commercial Information for India*** | Collector of Customs’ commodity-by-commodity reference for India's trade (jute, raw cotton, tea, hides, oilseeds, shellac, mica, manganese, ports, weights, currency). | [`india.history.resource.117297`](https://archive.org/details/india.history.resource.117297) (`300 PPI`)<br>[`tdl.42942-handbook-of-commercial-information-for-india`](https://archive.org/details/tdl.42942-handbook-of-commercial-information-for-india) (`300 PPI`) | `300 PPI` |
| **Nitya Gopal Mukerji** (3rd ed., 1915) | ***Handbook of Indian Agriculture*** | Exhaustive agronomic manual by a Bengali agricultural scientist covering soils, traditional ploughs/drills, crop rotations, silk cultivation, cattle, and famine crops. | [`handbookofindian030505mbp`](https://archive.org/details/handbookofindian030505mbp) | `643` pp. |
| **Lt.-Col. Heber Drury** (2nd ed., 1873) | ***The Useful Plants of India; With Notices of Their Chief Value in Commerce, Medicine, and the Arts*** | Botanical-economic dictionary detailing dye plants, fibres, oilseeds, timbers, resins, and medicinal trade products. | [`usefulplantsofin00drur`](https://archive.org/details/usefulplantsofin00drur) | `542` pp. / `360 PPI` |
| **B. H. Baden-Powell** (1868–1872) | ***Hand-Book of the Economic Products of the Punjab* (Vol. I) & *Manufactures and Arts of the Punjab* (Vol. II)** | Before writing *Land-Systems of British India*, Baden-Powell compiled this unmatched survey of Punjab agriculture, Kashmiri shawls, metalwork, and bazaar goods. | Vol. I: [`in.ernet.dli.2015.31489`](https://archive.org/details/in.ernet.dli.2015.31489) (`600 PPI`, DLI canary needed)<br>Vol. II: [`india.history.resource.112245`](https://archive.org/details/india.history.resource.112245) (`300 PPI`) | `300–600 PPI` |

#### Family 3: *John Murray’s* 19th-Century Historical Route Handbooks (Edward B. Eastwick & H. G. Keene)
Unlike flimsy tourist leaflets, **Edward B. Eastwick’s** Murray Handbooks (`1859–1882`) were written by a major Orientalist scholar and record pre-railway routes, town populations, local manufactures, forts, and inscriptions across India (`0` PG hits):
- ***A Handbook for India (Part I: Madras; Part II: Bombay)* (1859):** [`ahandbookforind00firgoog`](https://archive.org/details/ahandbookforind00firgoog) (`600 PPI`, `399` pp.)
- ***Handbook of the Madras Presidency* (2nd ed., 1879):** [`handbookmadrasp00firgoog`](https://archive.org/details/handbookmadrasp00firgoog) (`508` pp.)
- ***Handbook of the Bengal Presidency, with an Account of Calcutta City* (1882):** [`handbookbengalp00firgoog`](https://archive.org/details/handbookbengalp00firgoog) (`471` pp.)
- ***A Handbook for Travellers in India, Burma, and Ceylon* (1901 / 1903):** [`ahandbookfortra52firgoog`](https://archive.org/details/ahandbookfortra52firgoog) (`600 PPI`, `659` pp.) / [`ahandbookfortra30firgoog`](https://archive.org/details/ahandbookfortra30firgoog) (`600 PPI`, `664` pp.)
- **H. G. Keene (1899), *A Handbook for Visitors to Agra and Its Neighbourhood*:** [`ahandbookforvis00keengoog`](https://archive.org/details/ahandbookforvis00keengoog) (`240` pp.)

#### Family 4: *The Heritage of India Series* Short Cultural Handbooks (`1915–1925`, `C1`)
Written specifically as concise, readable `~150`-page introductory handbooks for general Indian & international readers (`C. J. Brown`'s *Coins of India* is PG `#75542`, so skip it, but the rest of the series has **`0` PG hits**):
- **Percy Brown (1872–1955), *Indian Painting* (1920):** [`indianpainting00brow`](https://archive.org/details/indianpainting00brow) (`400 PPI`, `170` pp., `PD-Worldwide`, `0` PG hits).

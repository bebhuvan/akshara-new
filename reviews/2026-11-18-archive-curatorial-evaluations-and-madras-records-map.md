# Archive.org Curatorial Evaluations, Pipeline Notes & Madras Government Records Map (2026-11-18)

Permanent curatorial & technical dossier capturing Archive.org book evaluations, scan-witness audits, Gate 0 copyright/overlap checks, pipeline routing (`akshara_new` vs. `Paper Lanterns New`), and the complete 3-series map + 19-volume shortlist of the **Madras Government Records**. Written so future agents in the repository can pick up approved books directly into `books/` without re-auditing scans, rights, or code compatibility.

---

## Evaluation Framework & Verification Basis

Every candidate below was evaluated against the 4-Gate digitization standard:

1. **Gate 0 — Rights, Overlap & Scan Witness:**
   - **India Public Domain:** Author (and any editor/reviser/translator) died `<= 1965` (`life + 60`), or `Crown-Expired` under Section 28 of the Indian Copyright Act for government works published `<= 1965`.
   - **US Public Domain:** Published `<= 1930` (checked against actual title-page imprint, not just Archive.org catalog metadata).
   - **UK / EU Public Domain:** Author/editor died `<= 1955` (`life + 70`).
   - **Existing Transcriptions (`0` PG/WS Overlap):** Checked against Project Gutenberg and Wikisource. *(Tooling rule: when `gutendex.com` times out or returns `None`, always cross-check via web search — see Brown's Coins of India in §3.4.)*
   - **Tier-S1 Scan Quality:** Verified `_jp2.zip` camera scans (`>= 267–600 PPI`), uncompressed/non-restricted, inspecting `scandata.xml` and page images for missing leaves, duplicate scans, or PDF-derivative flags.

2. **Gate 1 — Complexity Tier (`C1`–`C4`), Reader Profile & Pipeline Routing:**
   - **`akshara_new`:** Single-author treatises, travelogues, reference glossaries, and official economic/revenue reports/selections routed to `indian-economic-history`, `general-heritage`, or `indian-philosophy-sanskrit`.
     - Standard prose/tables: `english_prose` on `gemini-3.8-flash` (Batch).
     - Dense transliteration / multi-script / complex tabular pages: escalate hotspots or chapter slices to `gemini-4-hydrogen`.
   - **`Paper Lanterns New`:** Epistolary works and state-paper correspondence collections routed to `indian-epistolary-heritage` (`claude_sonnet_epistolary`).

3. **Code-Path Verification:**
   - Typographic and structural edge cases were checked against `akshara_new/src/akshara/ocr/normalize.py`, `src/akshara/ocr/hashes.py`, `src/akshara/compiler/line_wraps.py`, `src/akshara/compiler/book_ast.py`, `src/akshara/compiler/tables.py`, and `prompts/page_extract_system.md`, alongside `Paper Lanterns New` equivalents.

---

## Part I: Individual Candidate Books Approved (or Existing Books Requiring Metadata Fixes)

### Quick Summary Table

| # | Author & Title (Year) | Pipeline & Collection | Primary Archive.org ID (+ Backup) | Leaves / PPI | Rights & PG/WS | Est. Batch Cost / Model | Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1.1** | **John Forbes Watson**, *The Textile Manufactures and the Costumes of the People of India* (1866) | `akshara_new` (`indian-economic-history`) | [`gri_33125008608495`](https://archive.org/details/gri_33125008608495)<br>Backup: [`textilemanufactu00watsrich`](https://archive.org/details/textilemanufactu00watsrich) | `224` leaves (Getty Phase One P40+) / `234` (`300 PPI` UCB) | `PD-Worldwide`<br>0 PG/WS | `C2` (`english_prose` on `gemini-3.8-flash`; escalate dense tables if needed) | **Crown Jewel — Strong Yes** |
| **1.2** | **Hon. Mountstuart Elphinstone**, *An Account of the Kingdom of Caubul* (3rd rev. ed., 1839, 2 vols.) | `akshara_new` (`general-heritage`) | Vol. 1: [`b29331791_0001`](https://archive.org/details/b29331791_0001)<br>Vol. 2: [`b29331791_0002`](https://archive.org/details/b29331791_0002) | `468` + `464` leaves (`300 PPI` Wellcome colour JP2) | `PD-Worldwide`<br>0 PG/WS | `~$4.00` total on Flash Batch (`C2`, `english_prose`) | **Strong Yes (Queue Both Vols.)** |
| **1.3** | **Major John Taylor**, *Travels from England to India, in the Year 1789* (1799, 2 vols.) | `akshara_new` (`general-heritage`) | Vol. 1: [`b28770456_0001`](https://archive.org/details/b28770456_0001)<br>Vol. 2: [`b28770456_0002`](https://archive.org/details/b28770456_0002) | `472` + `442` leaves (`300 PPI` Wellcome colour JP2) | `PD-Worldwide`<br>0 PG/WS | `~$3.20` total on Flash Batch (`C2`, `english_prose`) | **Strong Yes (Queue Both Vols.)** |
| **1.4** | **Victor Jacquemont**, *Letters from India... 1828–1831* (English 2nd ed., 1835, 2 vols.) + French *Correspondance* | `Paper Lanterns New` (`indian-epistolary-heritage`) | EN V1: [`lettersfromindia01jacquoft`](https://archive.org/details/lettersfromindia01jacquoft)<br>EN V2: [`lettersfromindia02jacquoft`](https://archive.org/details/lettersfromindia02jacquoft)<br>FR V1: [`correspondanced05jacqgoog`](https://archive.org/details/correspondanced05jacqgoog) or [`correspondancea00jacqgoog`](https://archive.org/details/correspondancea00jacqgoog)<br>FR V2: [`correspondancede02jacq`](https://archive.org/details/correspondancede02jacq) | EN: `418` + `392` (`500 PPI` UofT)<br>FR V2: `388` (`500 PPI`) | `PD-Worldwide`<br>0 PG/WS *(WS "Letters from India" is Emily Eden 1872)* | `claude_sonnet_epistolary` | **Strong Yes (Do EN 2-Vol Set First)** |
| **1.5** | **William Perry Fogg**, *“Round the World.” Letters from Japan, China, India, and Egypt* (1872) | `akshara_new` (`general-heritage`) | [`roundworldletter00fogg`](https://archive.org/details/roundworldletter00fogg) | `338` leaves (`500 PPI` Getty colour JP2) | `PD-Worldwide`<br>0 PG/WS | `~$1.10` total on Flash Batch | **Strong Yes (`akshara_new`, NOT `Paper Lanterns`)** |
| **1.6** | **Lt.-Col. W. E. Marshall & Rev. G. U. Pope**, *A Phrenologist Amongst the Todas* (1873) | `akshara_new` (`general-heritage`) | **Primary:** [`phrenologistamon00marsrich`](https://archive.org/details/phrenologistamon00marsrich) (UC Berkeley)<br>Backup *(has dupe leaf)*: [`phrenologistamon00mars`](https://archive.org/details/phrenologistamon00mars) | `342` leaves (`500 PPI` UCB) / `338` (`500 PPI` Getty) | `PD-Worldwide`<br>0 PG/WS | `~$1.15` total on Flash Batch (route Ch. XXIX Tuda Grammar hotspots to Hydrogen if needed) | **Yes (MUST Use UCB Scan as Primary)** |
| **1.7** | **H. Nelson Wright**, *Catalogue of the Coins in the Indian Museum, Calcutta — Vol. III: Mughal Emperors of India* (1908) | `akshara_new` (`indian-economic-history`) | [`catalogueofcoins03indi`](https://archive.org/details/catalogueofcoins03indi) | `500` total; **Part I = `leaves 5–102`** (`500 PPI` Getty) | `PD-Worldwide`<br>0 PG/WS | `~$1.80` on `gemini-4-hydrogen` (Part I only) | **Split Book: Digitize Part I Only; Defer Part II** |
| **1.8** | **Sir George W. Forrest (ed.)**, *Selections from the Letters, Despatches, and Other State Papers Preserved in the Bombay Secretariat* (1885) | `Paper Lanterns New` (`forrest-bombay-state-papers-1885`) | [`b29352630_0001`](https://archive.org/details/b29352630_0001) | `792` leaves (`350 PPI` Wellcome JP2) | `PD-Worldwide`<br>0 PG/WS | Already registered (Wave 3, Radar Rank #13 `95.5/100`) | **Already Registered — Metadata Subtitle Bug Caught** |

---

### 1.1 John Forbes Watson (1827–1892), *The Textile Manufactures and the Costumes of the People of India* (India Office, London, 1866)

- **Verdict:** **Crown Jewel — Strong Yes (`akshara_new`, collection `indian-economic-history`)**
- **Primary Scan:** Getty Research Institute [`gri_33125008608495`](https://archive.org/details/gri_33125008608495) (`224` leaves, Phase One P40+ camera scan).
- **Mandatory Backup Scan (`backup_archive_ids`):** UC Berkeley [`textilemanufactu00watsrich`](https://archive.org/details/textilemanufactu00watsrich) (`234` leaves, `300 PPI`).
- **Rights & Overlap:** `PD-Worldwide` (published 1866; Watson died 1892). `0` Gutenberg/Wikisource hits.
- **Complexity & Reader:** `C2` (`english_prose` on `gemini-3.8-flash`, escalating dense multi-column fabric specification tables to `gemini-4-hydrogen` if needed).
- **Why We Chose It:** The companion analytical volume to Watson's famous 18-volume "portable industrial museum" of 700 physical Indian textile swatches distributed across British manufacturing towns and Indian Chambers of Commerce in 1866. It contains exhaustive **11-column specification tables** (`Vol. | No. | Description | Length (yds. in.) | Width (yds. in.) | Weight (lbs. oz.) | Cost (£ s. d.) | Place of Manufacture`) covering all 700 fabrics (Dacca muslins, Kincobs, turbans, saris, woollens, and silks), plus economic commentary on weavers' wages, indigenous dyes, and loom dimensions.
- **Technical & Canary Notes for Future Agents:**
  1. *Getty Derivative PDF Warning:* Getty's IA metadata carries `"pdf_degraded": "invalid-jp2-headers"` on its derivative PDF; `akshara_new` downloads `_jp2.zip` directly (so the PDF bug does not block extraction), and UC Berkeley `textilemanufactu00watsrich` must be listed in `backup_archive_ids`.
  2. *Analytic HMSO TOC on `page/n6`:* The Contents page uses Victorian HMSO dash-separated analytical summaries (`- - -`) rather than modern chapter titles. Supply a clean ~12-section `chapter_map.json` before `compile` so `book_ast.py` does not over-slice the book into ~60 tiny subsections.
  3. *Multi-Unit Tabular Headers:* The 11-column fabric tables nest compound sub-units (`yds. in.`, `lbs. oz.`, `£ s. d.`). Include at least 2 fabric-table leaves in the 15-page canary (`build-canary`) to verify `tables.py` header spanning and column alignment.

---

### 1.2 Hon. Mountstuart Elphinstone (1779–1859), *An Account of the Kingdom of Caubul, and Its Dependencies, in Persia, Tartary, and India* (Revised 2-Vol. 3rd Ed., London: Richard Bentley, 1839)

- **Verdict:** **Strong Yes — Queue Vols. 1 & 2 Together (`akshara_new`, collection `general-heritage`, `~$4.00` total on Flash Batch)**
- **Primary Scans:**
  - **Vol. 1:** Wellcome Library [`b29331791_0001`](https://archive.org/details/b29331791_0001) (`468` leaves, `300 PPI` colour JP2).
  - **Vol. 2:** Wellcome Library [`b29331791_0002`](https://archive.org/details/b29331791_0002) (`464` leaves, `300 PPI` colour JP2).
- **Scan Trap to Avoid:** Do **not** use the University of Toronto copies (`accountofkingdom01elphuoft` / `02`) — they lack `_jp2.zip` files on Archive.org.
- **Rights & Overlap:** `PD-Worldwide` (published 1839; Elphinstone died 1859). `0` Gutenberg/Wikisource hits.
- **Complexity & Reader:** `C2` (`english_prose` on `gemini-3.8-flash`).
- **Why We Chose It:** The foundational early-19th-century geopolitical, ethnographic, and caravan-trade survey of Afghanistan, Peshawar, Kashmir borderlands, and the Durrani empire based on Elphinstone's 1808–1809 embassy. The 1839 2-volume revised edition incorporates Elphinstone's own corrections and preserves the full scholarly apparatus.
- **Technical & Canary Notes for Future Agents:**
  1. *Gilchrist Phonetic Orthography:* Elphinstone intentionally uses John Borthwick Gilchrist's early-19th-century phonetic spellings (`Caubul`, `Peshawer`, `Afghaun`, `Dourannee`, `Oolooss`). Do **not** normalize these to modern spellings; `prompts/page_extract_system.md`'s verbatim rule preserves them intact.
  2. *Outer-Margin Shoulder Notes:* Pages print concise topical shoulder notes in the outer margin. Ensure on the canary that the VLM classifies them as `marginalia` (or folds them cleanly without mid-sentence paragraph breaks in `book_ast.py`).
  3. *Hand-Coloured Aquatint Frontispieces (`page/n5`) & Foldout Map:* Crop cleanly via `figures.py` (`illustration` block type).
  4. *Appendix E (Pushtoo Vocabulary, Vol. 2):* Multi-column English–Pashto (Romanized) vocabulary table; include 1 page in the canary to verify 2-column vocabulary table extraction.

---

### 1.3 Major John Taylor (d. 1808), *Travels from England to India, in the Year 1789, by the Way of the Tyrol, Venice, Scandaroon, Aleppo, and Over the Great Desart to Bussora; with Instructions for Travellers; and an Account of the Expense of Travelling* (London: S. Low, 1799, 2 Vols.)

- **Verdict:** **Strong Yes — Queue Vols. 1 & 2 Together (`akshara_new`, collection `general-heritage`, `~$3.20` total on Flash Batch)**
- **Primary Scans:**
  - **Vol. 1:** Wellcome Library [`b28770456_0001`](https://archive.org/details/b28770456_0001) (`472` leaves, `300 PPI` colour JP2).
  - **Vol. 2:** Wellcome Library [`b28770456_0002`](https://archive.org/details/b28770456_0002) (`442` leaves, `300 PPI` colour JP2).
- **Rights & Overlap:** `PD-Worldwide` (published 1799; Taylor died 1808). `0` Gutenberg/Wikisource hits.
- **Complexity & Reader:** `C2` (18th-century typography with **long s `ſ`**, catchwords, and overland trade/expense tables; `english_prose` on `gemini-3.8-flash`).
- **Why We Chose It:** Rare 1799 East India Company officer's overland route handbook detailing Red Sea vs. Syrian Desert caravan logistics, Levant/Basra trade, bullion/bill-of-exchange costs, and travel expenditure tables between London and Bombay.
- **Technical & Canary Notes for Future Agents:**
  1. *18th-Century Long `s` (`ſ`, `U+017F`) vs. `f`:* In 1799 Caslon/Baskerville type, medial/initial lowercase `s` is printed as `ſ` (no right crossbar, or only a left nub), while round `s` appears at word-ends (`success` -> `ſucceſs`). `akshara_new` already has full end-to-end support:
     - `prompts/page_extract_system.md` explicitly instructs the VLM to handle `ſ` accurately without confusing `ſ` with `f` (proven on `donor-ferishta-dekkan-p0040` in the exam suite on both `gemini-3.8-flash` and `gemini-4-hydrogen`).
     - `src/akshara/ocr/hashes.py` decomposes the `ﬅ` (`U+FB05`) ligature to `ſt` under NFKC.
     - `src/akshara/compiler/line_wraps.py` uses `.casefold()` (`"ſ".casefold() == "s"`), so hyphenated line-wraps across lines/pages join accurately.
     - The static search index normalizes `ſ -> s` so readers searching modern English words match `ſ` text automatically.
  2. *Bottom-Right 18th-Century Catchwords (Mandatory Canary Check):* Every page in 1799 prints a **catchword** at the bottom-right below the last line (repeating the first word of the next page). On the 15-page canary, verify that `gemini-3.8-flash` tags the catchword as `running_header` / `noise` (or drops it) and **never** appends it to the last `body` block, which would duplicate a word at every page join in `book_ast.py`.

---

### 1.4 Victor Jacquemont (1801–1832), *Letters from India; Describing a Journey in the British Dominions of India, Tibet, Lahore, and Cashmere, During the Years 1828, 1829, 1830, 1831* (English 2nd Ed., London: Edward Churton, 1835, 2 Vols.) & *Correspondance de Victor Jacquemont* (French Ed., 2 Vols.)

- **Verdict:** **Strong Yes for `Paper Lanterns New` (collection `indian-epistolary-heritage`, reader `claude_sonnet_epistolary`)**
- **Primary Scans (English 2-Vol. Set — Do First):**
  - **Vol. 1 (1835):** University of Toronto [`lettersfromindia01jacquoft`](https://archive.org/details/lettersfromindia01jacquoft) (`418` leaves, `500 PPI` JP2).
  - **Vol. 2 (1835):** University of Toronto [`lettersfromindia02jacquoft`](https://archive.org/details/lettersfromindia02jacquoft) (`392` leaves, `500 PPI` JP2).
- **Primary Scans (French 2-Vol. Set — Optional Multilingual Follow-Up):**
  - **Vol. 2 (1869):** [`correspondancede02jacq`](https://archive.org/details/correspondancede02jacq) (`388` leaves, `500 PPI` JP2).
  - **Vol. 1 Pairings (`correspondancede01jacq` does NOT exist on IA):** Use [`correspondanced05jacqgoog`](https://archive.org/details/correspondanced05jacqgoog) (1833, `600 PPI`) or [`correspondancea00jacqgoog`](https://archive.org/details/correspondancea00jacqgoog) (1841, `600 PPI`).
- **Rights & Overlap:** `PD-Worldwide` (Jacquemont died in Bombay in 1832). `0` Gutenberg/Wikisource hits for the English translation *(Note: English Wikisource's "Letters from India Volume I" is Emily Eden's 1872 book, NOT Victor Jacquemont's)*.
- **Why We Chose It & Pipeline Notes:** Unusually sharp, irreverent letters by the young French botanist-geologist who befriended William Bentinck, Rammohun Roy's circle, and Maharaja Ranjit Singh while collecting across Bengal, the Himalayas, Ladakh/Tibet borderlands, Punjab, and Kashmir (1828–1831). Start with the 1835 English 2-volume edition (which includes extra letters originally written in English by Jacquemont in India). True epistolary structure (`To Monsieur ...`, datelines, salutations, valedictions) maps natively to `Paper Lanterns New` (`claude_sonnet_epistolary`).

---

### 1.5 William Perry Fogg (1826–1909), *“Round the World.” Letters from Japan, China, India, and Egypt* (Cleveland, Ohio, 1872)

- **Verdict:** **Strong Yes for `akshara_new` (collection `general-heritage`, `~$1.10` total on Flash Batch)**
- **Primary Scan:** Getty Research Institute [`roundworldletter00fogg`](https://archive.org/details/roundworldletter00fogg) (`338` leaves, `500 PPI` colour JP2).
- **Rights & Overlap:** `PD-Worldwide` (published 1872; Fogg died 1909). `0` Gutenberg/Wikisource hits.
- **Why We Chose It:** Privately printed travelogue by the Cleveland merchant-traveller often cited as a real-life inspiration for Jules Verne's Phileas Fogg; Letters 19–27 (`pp. 129–200`) give a vivid 1870 American perspective on Calcutta, Benares, Agra, Cawnpore, Lucknow, Delhi, and Bombay right as the Suez Canal opened and the Great Indian Peninsula Railway completed the Bombay–Calcutta link.
- **Technical & Pipeline Routing Notes:**
  1. *Route to `akshara_new`, NOT `Paper Lanterns New`:* Despite the subtitle *"Letters from..."*, the chapters are travelogue dispatches originally serialized in the *Cleveland Daily Leader* headed `NUMBER ONE` through `NUMBER THIRTY-THREE` with topical titles and **no** personal-letter addressees, salutations, or signatures.
  2. *2-Page 4-Column `ERRATA` Table (`page/n17`–`n18`):* Fogg bound a 2-page 4-column `ERRATA` leaf (`Page | Line | Incorrect | Correct`) into the frontmatter correcting newspaper compositor typos. Keep `n17`–`n18` as frontmatter (`table` block) — do **not** auto-mutate body text during OCR, since `akshara_new`'s contract is diplomatics/verbatim fidelity to the printed body page.
  3. *26 Inserted Albumen Photograph / Lithograph Plates (`unnumbered leaves`):* `scandata.xml` marks the unnumbered plate leaves (`Tissue` / `Illustration`); `figures.py` extracts the plates cleanly.

---

### 1.6 Lt.-Col. William Elliot Marshall (1830–1880) & Rev. G. U. Pope (1820–1908), *A Phrenologist Amongst the Todas, or the Study of a Primitive Tribe in South India* (London: Longmans, Green, and Co., 1873)

- **Verdict:** **Yes for `akshara_new` (collection `general-heritage`, `~$1.15` total on Flash Batch) — MUST Use UC Berkeley Scan as Primary!**
- **Primary Scan (MANDATORY):** UC Berkeley [`phrenologistamon00marsrich`](https://archive.org/details/phrenologistamon00marsrich) (`342` leaves, `500 PPI` JP2).
- **Backup Scan (Defect Logged Below):** Getty [`phrenologistamon00mars`](https://archive.org/details/phrenologistamon00mars) (`338` leaves, `500 PPI` JP2).
- **Rights & Overlap:** `PD-Worldwide` (published 1873; Marshall died 1880, Pope died 1908). `0` Gutenberg/Wikisource hits.
- **Technical & Canary Notes for Future Agents:**
  1. *Duplicate-Leaf Defect in Getty `phrenologistamon00mars` (`page/n14`):* Inspection of `page/n14` proved that the Getty camera operator **double-scanned Preface pp. `viii–ix`** across `leaves 12–13` and `leaves 14–15` and failed to mark the duplicate leaf `Delete` in `scandata.xml`. Ingesting `phrenologistamon00mars` directly would duplicate two full pages of the Preface in the compiled book. Always set UC Berkeley `phrenologistamon00marsrich` as primary `archive_id`.
  2. *Valuable Non-Phrenological Content:* Beyond the dated Victorian anthropometry, Chapters IV–XXVIII preserve early Nilgiri demographic/census tables supplied by the Madras Revenue Department, 26 permanent Autotype plates of Toda *mands* (villages), and **Chapter XXIX (`pp. 239–269`): Rev. G. U. Pope's *Outlines of the Tuda Grammar*** with bilingual Dravidian vocabulary and paradigm tables (route Ch. XXIX hotspots to `gemini-4-hydrogen` if transliteration diacritics appear).

---

### 1.7 H. Nelson Wright (1869–1941), *Catalogue of the Coins in the Indian Museum, Calcutta — Vol. III: Mughal Emperors of India* (Oxford: Clarendon Press, 1908) — SPLIT VOLUME: Digitize Part I Only (`pp. i–lxxxiv`)

- **Verdict:** **Digitize Part I (`leaves 5–102`, *Notes on the Mughal Mint Towns*, `~$1.80` on Hydrogen) for `akshara_new` (`indian-economic-history`); Defer Part II (`pp. 1–360`, Coin Tables)**
- **Primary Scan:** Getty [`catalogueofcoins03indi`](https://archive.org/details/catalogueofcoins03indi) (`500` leaves total; **Part I = `leaves 5–102`**, `500 PPI` JP2).
- **Rights & Overlap:** `PD-Worldwide` (published 1908; Wright died 1941). `0` Gutenberg/Wikisource hits.
- **Technical Rationale for Splitting Part I vs. Part II:**
  - **Part I (`pp. i–lxxxiv`, `leaves 5–102`, *Historical Notes on the 76 Mughal Mint Towns from Akbar to Bahadur Shah II*):** Pure narrative prose + inline Persian/Arabic script + scholarly Roman transliteration (`Āgra`, `Ahmadābād`, `Burhānpūr`, `Sūrat`, etc.). Fits `akshara_new`'s `scholarly_transliteration` reader (`gemini-4-hydrogen`) cleanly via a custom `chapter_map.json` scoped to `leaves 5–102`.
  - **Part II (`pp. 1–360`, `leaves 103–462`, 2,560-Coin Epigraphic Tables):** Uses 2D spatial Persian coin-die boxes (`Area` vs. `Margin`, `Right` vs. `Left`, retrograde/vertical die alignments) and custom Clarendon Press Private-Use glyph drawings for 118 Mughal *Mint Marks* (`M. 1`..`M. 118`) that do not exist in Unicode. Defer Part II until `akshara_new` adds an epigraphic cell-crop/SVG mode.

---

### 1.8 Metadata Fix Logged for Existing Registered Book: Sir George W. Forrest (1885), `b29352630_0001` (`forrest-bombay-state-papers-1885`)

- **Status:** Already registered in [`Paper Lanterns New/books/forrest-bombay-state-papers-1885/book.toml`](file:///home/bebhuvan/Documents/Akshara%20wokspace/Paper%20Lanterns%20New/books/forrest-bombay-state-papers-1885/book.toml#L3) (Wave 3, Radar Rank #13 `95.5/100`).
- **Bug Caught During Inspection of `b29352630_0001/page/78`:** Both [`Paper Lanterns New/books/forrest-bombay-state-papers-1885/book.toml`](file:///home/bebhuvan/Documents/Akshara%20wokspace/Paper%20Lanterns%20New/books/forrest-bombay-state-papers-1885/book.toml#L3) (line 3) and [`akshara_new/reviews/2026-11-16-indian-economic-history-corpus-pipeline.md`](file:///home/bebhuvan/Documents/Akshara%20wokspace/akshara_new_portable/akshara_new/reviews/2026-11-16-indian-economic-history-corpus-pipeline.md#L137) (line 137) label `b29352630_0001` (1885, 792 leaves) as **`(Home Series, Vol. I)`**. In fact, `b29352630_0001` is **`(Maratha Series, Vol. I)`** (containing Capt. William Gordon's 1739 journal at Satara/Bassein with Shahu Raja & Bajirao I on pp. 78–79, the Siege of Bassein, Mahadji Scindia, Nana Phadnavis, and the First Anglo-Maratha War; Forrest's *Home Series* was published two years later in 1887 in 2 vols.). Future agents should update the subtitle in `book.toml` to `(Maratha Series, Vol. I)`.

---

## Part II: Complete Map & 19-Volume Curated Shortlist of the Madras Government Records

Audited across **412 Archive.org scans** (~**287 unique volumes** out of **~542 historically published**) across four distinct Madras Government Record families (`UCLA`, `Cornell`, `Wellcome`, `IndiaHistory`, and `TamilVirtualAcademy`/`tdl.*`). **~93% should be skipped** (14 untranslated Dutch volumes, ~240 routine shipping/garrison *Fort St. George* logs, and post-1930/1965 volumes); **19 high-signal English volumes** (`~3,500` leaves in Tiers 1–3, `~\$11.50` total on Flash Batch) are genuinely worth digitizing.

---

### 2.1 Master Inventory of the 4 Madras Record Families on Archive.org

| Series / Sub-Series | Historically Published | Scans on Archive.org | Unique Volumes on IA | Body Language | Curatorial Action |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1. *Selections from the Records of the Madras Government: Dutch Records* (1908–1911)** *(Family containing `selectionsfromre13madr`)* | **15 vols.** (`Nos. 1–15`) | **36 scans** | **15 / 15** | **1 English** (`No. 13`), **14 Dutch** (`Nos. 1–12, 14–15`) | Digitize **No. 13** (`selectionsfromre13madr`) only |
| **2. *Selections from the Records of the Madras Government: General / Revenue / Public Works* (1854–1895)** *(+ landmark 1816 & 1895 Special Commissions)* | **~165 vols.** | **27+ scans** | **~22 unique vols.** | **100% English** | Digitize **7 Crown Jewels** (Tier 1) |
| **3. *The Baramahal Records* (1907–1933)** *(Sir Thomas Munro & Capt. Alexander Read's 1792–1799 Ryotwari field records)* | **22 vols.** (`Secs. I–XXII`, several middle secs. unprinted) | **12 scans** | **10 unique sections** (`I, II, III, IV, V, VI, VII, XV, XVII, XXI/XXII`) | **100% English** *(broken Tamil OCR on IA!)* | Digitize **6 Economic Sections** (Tier 2) |
| **4. *Records of Fort St. George* (1873–1946)** *(Diary & Consultations, Despatches From/To England, Letters From/To Fort St. George, Country Correspondence, Factory/Court/Sundry Books)* | **~340 vols.** | **337 scans** | **~240 unique vols.** | **100% English** | Skip routine logs; digitize **6 high-signal volumes** (Tier 3) |
| **Total** | **~542 vols.** | **412 scans** | **~287 unique vols.** | **~273 English, 14 Dutch** | **19 Volumes Approved (Tiers 1–3)** |

---

### 2.2 Complete 15-Volume Map of *Madras Selections — Dutch Records* (Nos. 1–15, 1908–1911)

- **Critical Language Split:** Only **No. 13** is written/translated in **English** (specifically translating Nos. 1 & 2 with A. Galletti's English introduction and notes). **Nos. 1–12 and 14–15** have English title/preface pages, but their main text is printed verbatim in 17th/18th-century Dutch (edited by Rev. P. Groot & Rev. A. J. van der Burg).

| No. | Year | Title / Subject | Body Language | Leaves | Verified Tier-S1 Archive.org ID(s) (`300 PPI` JP2) | Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **No. 1** | 1908 | *Memoir on the Malabar Coast, composed in 1743 A.D. by Julius Valentijn Stein van Gollenesse* | **18th-c. Dutch** | 44 | [`india.history.resource.117760`](https://archive.org/details/india.history.resource.117760) | **Skip** (Translated into English in **No. 13**) |
| **No. 2** | 1908 | *Memoir written in 1781 A.D. by Adriaan Moens, Extraordinary Member of the Batavia Council, Governor and Director of the Malabar Coast* | **18th-c. Dutch** | 222 | [`india.history.resource.109772`](https://archive.org/details/india.history.resource.109772) | **Skip** (Translated into English in **No. 13**) |
| **No. 3** | 1908 | *Memoir of Commander Fredrik Cunes delivered to his successor Caspar de Jong on 31st Dec. 1756* | **18th-c. Dutch** | 52 | [`selectionsfromre03madr`](https://archive.org/details/selectionsfromre03madr) (UCLA)<br>Backup: [`india.history.resource.74665`](https://archive.org/details/india.history.resource.74665) | Defer (Dutch text) |
| **No. 4** | 1908 | *Memoir of Johan Gerard van Angelbeek, delivered to Jan Lambertus van Spall in 1793* | **18th-c. Dutch** | 32 | [`selectionsfromre04madr`](https://archive.org/details/selectionsfromre04madr) (UCLA) | Defer (Dutch text) |
| **No. 5** | 1908 | *Historical Account of Nawab Hyder Ali Khan (from 1763) / Verhaal van den Nabab Aider Alij Chan* | **18th-c. Dutch** | 46 | [`selectionsfromre05madr`](https://archive.org/details/selectionsfromre05madr) (UCLA)<br>Backup: [`india.history.resource.74664`](https://archive.org/details/india.history.resource.74664) | Defer (Dutch text) |
| **No. 6** | 1909 | *List of Dutch Manuscripts, Letters, and Official Documents (copied by Rev. P. Groot)* | **English & Dutch** (Archival catalog) | 50 | [`selectionsfromre06madr`](https://archive.org/details/selectionsfromre06madr) (UCLA)<br>Backup: [`india.history.resource.117776`](https://archive.org/details/india.history.resource.117776) | Optional finding aid (`~$0.15` Flash) |
| **No. 7** | 1909 | *Memoir of departing Commander Cornelius Breekpot, delivered to Christian Lodewijk Senff (Feb. 1769)* | **18th-c. Dutch** | 58 | [`selectionsfromre07madr`](https://archive.org/details/selectionsfromre07madr) (UCLA)<br>Backup: [`india.history.resource.117772`](https://archive.org/details/india.history.resource.117772) | Defer (Dutch text) |
| **No. 8** | 1909 | *Diary kept during the Expedition against the Zamorin from 4th Dec. 1716 to 25th April 1717* | **18th-c. Dutch** | 196 | [`selectionsfromre08madr`](https://archive.org/details/selectionsfromre08madr) (UCLA) | Defer (Dutch text) |
| **No. 9** | 1909 | *Extracts from General Inventories and Establishment Lists of the Years 1743, 1761 & 1780* | **Dutch** (Salary, garrison & cannon tables) | 54 | [`selectionsfromre09madr`](https://archive.org/details/selectionsfromre09madr) (UCLA) | Defer (Dutch tabular lists) |
| **No. 10** | 1909 | *Diary of Captain Hackert written during the Campaign against the King of Travancore (Oct. 1739 – June 1740)* | **18th-c. Dutch** | 36 | [`selectionsfromre10madr`](https://archive.org/details/selectionsfromre10madr) (UCLA) | Defer (Dutch text) |
| **No. 11** | 1910 | *Memoir of Commandeur Caspar de Jong delivered to Godefridus Weijerman (7th March 1761)* | **18th-c. Dutch** | 70 | [`selectionsfromre11madr`](https://archive.org/details/selectionsfromre11madr) (UCLA)<br>Backup: [`india.history.resource.117767`](https://archive.org/details/india.history.resource.117767) | Defer (Dutch text) |
| **No. 12** | 1910 | *Memoir of Commandeur Godefridus Weijerman delivered to Cornelis Breekpot (22nd Feb. 1765)* | **18th-c. Dutch** | 78 | [`selectionsfromre12madr`](https://archive.org/details/selectionsfromre12madr) (UCLA)<br>Backup: [`india.history.resource.117761`](https://archive.org/details/india.history.resource.117761) | Defer (Dutch text) |
| **No. 13** | 1911 | ***The Dutch in Malabar: Being a Translation of Selections Nos. 1 and 2, with Introduction and Notes*** | **100% English** | 304 | [`selectionsfromre13madr`](https://archive.org/details/selectionsfromre13madr) (UCLA)<br>Backup: [`cu31924023942828`](https://archive.org/details/cu31924023942828) (Cornell `306` pp.) | **Strong Yes (`indian-economic-history`)** |
| **No. 14** | 1911 | *Memoir written in 1677 A.D. by Hendrik Adriaan van Rheede for his successor Jacob Lobs* | **17th-c. Dutch** | 62 | [`selectionsfromre14madr`](https://archive.org/details/selectionsfromre14madr) (UCLA)<br>Backup: [`india.history.resource.74661`](https://archive.org/details/india.history.resource.74661) | Defer (Dutch text unless translated later) |
| **No. 15** | 1911 | *Accompaniments to Letters from Negapatam (1748–1750 and 1757–58)* | **18th-c. Dutch** | 222 | [`selectionsfromre15madr`](https://archive.org/details/selectionsfromre15madr) (UCLA)<br>Backup: [`india.history.resource.116996`](https://archive.org/details/india.history.resource.116996) | Defer (Dutch text) |

---

### 2.3 Tier 1 Shortlist — The 7 Crown Jewels of Madras Economic, Agrarian, Banking & Revenue History (`akshara_new` `indian-economic-history`)

All 7 are 100% English, `PD-Worldwide` (`1816–1911`), `0` Gutenberg/Wikisource hits, and `300 PPI` JP2 scans (`1,622` leaves total, `~$5.35` on Flash Batch):

| # | Year | Author / Series | Title & Why It Is Worth Digitizing | Leaves | PPI | Verified Archive.org ID(s) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | **1895** | **Sir Frederick Augustus Nicholson** | ***Report Regarding the Possibility of Introducing Land and Agricultural Banks into the Madras Presidency, Vol. I*** — **Must-Have (`C2`)**: The founding text of India's cooperative credit movement (*"Find Raiffeisen!"*); definitive empirical survey of South Indian indigenous credit (*Nidhis*, *Chits*, rural moneylending rates, peasant mortgage debt). | `308` | `300` | [`cu31924091892178`](https://archive.org/details/cu31924091892178) (Cornell) |
| **2** | **1911** | **A. Galletti, Rev. A. J. van der Burg & Rev. P. Groot** (*Dutch Records No. 13*) | ***The Dutch in Malabar: Being a Translation of Selections Nos. 1 and 2, with Introduction and Notes*** — Only English volume in the 15-vol. Dutch series; translates Stein van Gollenesse's (1743) and Adriaan Moens's (1781) VOC Malabar memoirs on pepper monopolies, spice contracts, and Kerala kingdoms. | `304` | `300` | [`selectionsfromre13madr`](https://archive.org/details/selectionsfromre13madr) (UCLA)<br>Backup: [`cu31924023942828`](https://archive.org/details/cu31924023942828) (Cornell) |
| **3** | **1816** | **Dr. Whitelaw Ainslie, A. Smith & M. Christy** | ***Medical, Geographical, and Agricultural Report of a Committee Appointed by the Madras Government to Inquire into the Causes of the Epidemic Fever in the Provinces of Coimbatore, Madura, Dindigul, & Tinnivelly (1809–1811)*** — One of the earliest empirical surveys of South Indian dry/wet farming, village housing, diet, and climate. | `188` | `300` | [`b29314689_0001`](https://archive.org/details/b29314689_0001) (Wellcome) |
| **4** | **1858** | **Madras Selections, No. LIII** | ***Papers Relating to the General Revenue Survey of the Madras Presidency*** — Core blueprint of the Madras *Ryotwari* cadastral survey, soil classification, and grain-commutation assessment methodology. | `493` | `300` | [`india.history.resource.109867`](https://archive.org/details/india.history.resource.109867)<br>Backups: [`dli.csl.5502`](https://archive.org/details/dli.csl.5502), [`tdl.11546-selections-from-the-records-of-the-madras-government-no-liii-papers-re`](https://archive.org/details/tdl.11546-selections-from-the-records-of-the-madras-government-no-liii-papers-re) |
| **5** | **1855** | **Madras Selections, No. XVI** | ***Memorandum on Salt*** — Primary dossier on the Madras Presidency salt monopoly, coastal salt-pan manufacture, taxation, pricing, and consumption. *(Note: Archive.org OCR is broken Tamil Tesseract; our VLM pipeline will make it readable for the first time.)* | `211` | `300` | [`tdl.11515-selections-from-the-records-of-the-madras-government-memorandum-on-sal`](https://archive.org/details/tdl.11515-selections-from-the-records-of-the-madras-government-memorandum-on-sal) |
| **6** | **1856** | **Madras Selections, No. I** (**Major F. C. Cotton**) | ***Report on the Navigation of the Godavery*** — Compact engineering/economic dossier on the Godavari delta irrigation and inland navigation project. | `70` | `300` | [`india.history.resource.109878`](https://archive.org/details/india.history.resource.109878) |
| **7** | **1858** | **Madras Selections, No. XLIX** | ***Collection of Decrees Illustrating the Mutual Rights of Land-Holders and Tenants in Malabar*** — Judicial & customary-law foundation codifying *Janmam*, *Kanam*, and *Verumpattam* agrarian tenures in Kerala. | `48` | `300` | [`india.history.resource.109590`](https://archive.org/details/india.history.resource.109590) |

*(Additional optional district-level study noted during survey: **1869 Settlement Volume**, *Papers Relating to the Survey and Settlement of the Chellumbrum and Manargoody Talooks of the South Arcot District*, `313` leaves, `300 PPI` — [`india.history.resource.89508`](https://archive.org/details/india.history.resource.89508).)*

---

### 2.4 Tier 2 Shortlist — *The Baramahal Records* (Sir Thomas Munro & Capt. Alexander Read, 1792–1799; pub. 1907–1920 — 6 Economic Sections)

- **Why These 6 Are Highest-Impact:** Original 1790s field records from Salem/Dharmapuri where Capt. Alexander Read and **Sir Thomas Munro** created the *Ryotwari* settlement system after the 1792 treaty with Tipu Sultan.
- **Technical Discovery — Broken Tamil Tesseract OCR on `tdl.*`:** The Tamil Virtual Academy scanned these **English-language** volumes cleanly at `267–300 PPI` JP2, but accidentally ran **Tamil-script Tesseract (`tam`)** on them, turning every `_djvu.txt` on Archive.org into unreadable Tamil gibberish (`நூல் ... ஈஸா 0 00வரறநுரக`). Because `akshara_new` runs `gemini-3.8-flash` directly on the JP2 images (ignoring Archive.org OCR), digitizing these 6 volumes (`1,091` leaves total, `~$3.60` on Flash Batch) will unlock the **first searchable English text of *The Baramahal Records* anywhere online**.

| # | Section | Title & Economic Contents | Leaves | PPI | Verified Archive.org ID |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **8** | **Section I** (1907) | ***Management*** — Read & Munro's founding administrative correspondence setting up the Baramahal revenue settlement (1792–1799). | `238` | `300` | [`tdl.11518-the-baramahal-records-section-i-management`](https://archive.org/details/tdl.11518-the-baramahal-records-section-i-management) |
| **9** | **Section III** (1907) | ***Inhabitants*** — 1790s caste, occupational, and village demographic surveys of the Baramahal districts. | `195` | `288` | [`tdl.11493-the-baramahal-records-section-iii-inhabitants`](https://archive.org/details/tdl.11493-the-baramahal-records-section-iii-inhabitants) |
| **10** | **Section IV** (1912) | ***Products*** — Empirical survey of 1790s South Indian agriculture, cotton/silk weavers, oil-pressers, and iron-smelting. | `161` | `288` | [`tdl.10069-the-baramahal-records-section-iv-products`](https://archive.org/details/tdl.10069-the-baramahal-records-section-iv-products) |
| **11** | **Section V** | ***Property*** — *Mirasi*, *Inam*, and peasant land-transfer rights in late-18th-century Tamil country. | `184` | `300` | [`tdl.10417-the-baramahal-records-section-5-property-property`](https://archive.org/details/tdl.10417-the-baramahal-records-section-5-property-property) |
| **12** | **Section VII** (1920) | ***Imposts*** — Internal transit duties (*Sayer*), loom taxes, shop taxes, and customs comparing Tipu Sultan's fiscal regime with early EIC rule. | `171` | `300` | [`tdl.11520-the-baramahal-records-section-7-imposts`](https://archive.org/details/tdl.11520-the-baramahal-records-section-7-imposts) |
| **13** | **Section XIX** | ***Money*** — Extraordinary 1790s monetary tables detailing gold *Star Pagodas*, Tipu's *Sultani Fanams*, Arcot rupees, bazaar exchange rates, and *shroff* discounts. | `142` | `267` | [`tdl.28200-the-baramahal-records-section-19-money`](https://archive.org/details/tdl.28200-the-baramahal-records-section-19-money) |

*(Other non-economic *Baramahal Records* scans verified on IA and deferred for `indian-economic-history`: Sec. XVII **Justice** [`tdl.11519-the-baramahal-records-section-xvii-justice`](https://archive.org/details/tdl.11519-the-baramahal-records-section-xvii-justice) `245` leaves `300 PPI`; Sec. XXII **Revenue/Misc.** [`tdl.28202-the-baramahal-records-section-22`](https://archive.org/details/tdl.28202-the-baramahal-records-section-22) `220` leaves `267 PPI`; and [`tdl.13580-the-baramahal-records`](https://archive.org/details/tdl.13580-the-baramahal-records) `75` leaves `300 PPI`.)*

---

### 2.5 Tier 3 Shortlist — The 6 High-Signal Standouts from *Records of Fort St. George* (`910` leaves, `~$3.00` Flash Batch)

Skip the ~240 routine annual consultation/shipping logs and harvest only these high-signal volumes:

| # | Year | Author / Volume Title | Why It Stands Out | Leaves | PPI | Verified Archive.org ID(s) | Target Pipeline |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **14** | **1873** | **J. Talboys Wheeler**, *Notes on and Extracts from the Government Records in Fort Saint George (1670–1681)* | Curated 62-page digest of the best 17th-century entries (Shivaji's Karnatak campaign, Golconda diamond trade, Madras calico merchant contracts). | `62` | `300` | [`cu31924023929718`](https://archive.org/details/cu31924023929718) (Cornell) | `akshara_new` (`indian-economic-history`) |
| **15** | **1913** | ***Sundry Book of 1686: Affairs in Bengal*** | Bite-sized 28-page primary dossier on Job Charnock and the outbreak of the 1686 Anglo-Mughal War in Bengal as reported to Madras. | `28` | `300` | [`india.history.resource.106565`](https://archive.org/details/india.history.resource.106565) | `akshara_new` (`general-heritage`) |
| **16–18** | **1908–1909** | ***Country Correspondence (Public Dept.): 1740, 1748 & 1749*** *(3 slim volumes)* | Translated diplomatic letters between the Governor of Madras and the Nawab of Arcot, Nizam of Hyderabad, Chanda Sahib, and Dupleix during the Carnatic Wars (plus optional **1751** follow-up [`india.history.resource.93992`](https://archive.org/details/india.history.resource.93992), `100` leaves). | `264` (`74` + `108` + `82`) | `300` | • **1740:** [`india.history.resource.106620`](https://archive.org/details/india.history.resource.106620)<br>• **1748:** [`india.history.resource.106631`](https://archive.org/details/india.history.resource.106631)<br>• **1749:** [`india.history.resource.106642`](https://archive.org/details/india.history.resource.106642) | `Paper Lanterns New` (`indian-epistolary-heritage`) |
| **19** | **1922** | ***The Mapilla Rebellion, 1921–1922*** | Official Madras Government correspondence, agrarian background, and judicial inquiry into the 1921 Malabar rebellion (`PD-Worldwide`, 1922 imprint). | `456` | `300` | [`cu31924023929700`](https://archive.org/details/cu31924023929700) (Cornell) | `akshara_new` (`general-heritage`) |

*(Note: Count sums `62 + 28 + 264 + 456 = 810` leaves for `#14–19`, or `910` leaves including the optional `1751` *Country Correspondence* volume `india.history.resource.93992` `100` leaves.)*

---

### 2.6 Gate 0 Copyright Trap Warning on Cornell's Generic `"Records of the Madras government"` Uploads

Cornell University Library uploaded five identically titled volumes (`"Records of the Madras government"`) whose Archive.org metadata falsely claims `date: [191?]`. Title-page OCR inspection proves **three of the five are 1964–1971 reprints**, two of which are still in copyright:

| Cornell IA Identifier | Metadata Date Claim | **Actual Imprint on Title Page** | Actual Volume Inside | Gate 0 Rights Status |
| :--- | :--- | :--- | :--- | :--- |
| [`cu31924023929718`](https://archive.org/details/cu31924023929718) | `[191?]` | **1873** | *Notes & Extracts: Public Consultation 1679–81* (`62` pp.) | **Safe (`PD-Worldwide`)** |
| [`cu31924023929700`](https://archive.org/details/cu31924023929700) | `[191?]` | **1922** | *The Mapilla Rebellion, 1921–1922* (`456` pp.) | **Safe (`PD-Worldwide`)** |
| [`cu31924023929650`](https://archive.org/details/cu31924023929650) | `[191?]` | **1964** | *Public Despatches from England 1753–1754, Vol. 57* (`202` pp.) | `Crown-Expired` in India (`1964 + 60 = 2025`), **NOT PD-US** |
| [`cu31924073085288`](https://archive.org/details/cu31924073085288) | `[191?]` | **1970** (Govt. of Tamil Nadu) | *Public Despatches from England 1755–1756, Vol. 59* (`236` pp.) | **IN COPYRIGHT** in India (until **Jan 1, 2031**) and US — **DO NOT INGEST** |
| [`cu31924073085247`](https://archive.org/details/cu31924073085247) | `[191?]` | **1971** (Govt. of Tamil Nadu) | *Public Despatches from England 1756–1757, Vol. 60* (`364` pp.) | **IN COPYRIGHT** in India (until **Jan 1, 2032**) and US — **DO NOT INGEST** |

Similarly, avoid the 1940–1946 *Manilha Consultations* (`india.history.resource.94054`, `106586`–`106592`) and hold post-1930 *Tellicherry Consultations* (e.g., 1933 Vol. II `india.history.resource.116955`) if strict `<= 1930` US PD is required.

---

## Part III: Books Deferred, Held on Copyright Clock, or Rejected (Do Not Re-Audit)

### 3.1 R. B. Whitehead (1879–1967), *The Pre-Mohammedan Coinage of Northwestern India* (ANS *Numismatic Notes and Monographs* No. 13, New York, 1922)

- **Scan:** [`premohammedancoi13whit`](https://archive.org/details/premohammedancoi13whit) (`98` leaves, `500 PPI` Getty JP2).
- **Status:** **Hold for strict `PD-India` until Jan 1, 2028** (`~$0.30` on Flash once cleared). Whitehead died **March 4, 1967**, which is 2 years past our `<= 1965` 60-year India copyright cutoff (already `PD-US`, enters India PD on Jan 1, 2028).
- **Technical Note for 2028 Canary:** Every text page (`pp. 1–56`) prints a centered 2-line boxed running footer (`NUMISMATIC NOTES` / `AND MONOGRAPHS`) at `bbox[1] >= 840`. In [`src/akshara/compiler/book_ast.py`](file:///home/bebhuvan/Documents/Akshara%20wokspace/akshara_new_portable/akshara_new/src/akshara/compiler/book_ast.py#L1018-L1025), `_is_repeated_section_furniture` only checks top-of-page headers (`bbox[1] <= 95`). When queued in 2028, verify on the canary that the VLM tags that bottom footer as `running_header` / `noise` rather than `heading` or `body`.

### 3.2 Surgeon-General Edward Green Balfour (1813–1889), *The Cyclopædia of India and of Eastern and Southern Asia* (3rd Ed., London: Bernard Quaritch, 1885, 3 Vols.)

- **Scans:** [`b28710290_0001`](https://archive.org/details/b28710290_0001) (`1,298` pp. in Vol. 1), [`b28710290_0002`](https://archive.org/details/b28710290_0002), [`b28710290_0003`](https://archive.org/details/b28710290_0003) (`~3,630` dense 2-col pages total, Wellcome JP2s).
- **Rights & Overlap:** `PD-Worldwide` (published 1885; Balfour died 1889). `0` PG/WS hits.
- **Status:** **Deferred to Phase-2 Reference Backlog** until after single-volume reference works (**George Watt 1908 *Commercial Products of India***, `1,212` pp., and **H. H. Wilson 1855 *Glossary***, `766` pp.) are compiled. Requires an explicit letter-sliced `chapter_map.json` (`Letter A`..`Z`) and carries high output-token density + intra-book diacritic-drift risk across ~35,000 compiled entries.

### 3.3 C. H. Forbes-Lindsay (1860–1923), *India, Past and Present* (Philadelphia: Henry T. Coates & Co., 1903, 2 Vols.)

- **Scans:** Vol. 1 [`indiapastpresent01forb`](https://archive.org/details/indiapastpresent01forb) + Vol. 2 Getty [`gri_000233125012642746`](https://archive.org/details/gri_000233125012642746) (`~440–460` leaves/vol).
- **Status:** **Pass / Low Priority** — Derivative popular American gift-book with zero footnotes or primary economic data.
- **Technical Traps Logged (if ever revisited):**
  1. `indiapastpresent02forb` on Archive.org is a broken/empty stub lacking JP2s (use Getty `gri_000233125012642746` or Google `indiapastandpre00unkngoog` if ever needed).
  2. Each of the 50 photogravures prints its red-ink caption (`"The Temple — Tanjore"` on `page/n9`) on a **separate facing tissue-guard leaf (`leaf N`)** while the plate sits on `leaf N+1`. In [`src/akshara/compiler/book_ast.py`](file:///home/bebhuvan/Documents/Akshara%20wokspace/akshara_new_portable/akshara_new/src/akshara/compiler/book_ast.py#L583-L604), captions only attach to figures on the *same* page, leaving 50 orphan caption paragraphs and flushing `open_paragraph` whenever a plate + tissue guard interrupts a sentence mid-page.

### 3.4 C. J. Brown (1886–1945), *The Coins of India* (*The Heritage of India Series*, Calcutta: Association Press / OUP, 1922)

- **Scan:** [`coinsofindia00brow_0`](https://archive.org/details/coinsofindia00brow_0) (`168` leaves, `500 PPI` Getty JP2).
- **Status:** **Skip / Deprioritize — Already on Project Gutenberg as [eBook #75542](https://www.gutenberg.org/ebooks/75542)** (released March 2025).
- **Tooling Lesson for Future Agents:** `check_project_gutenberg()` (`gutendex.com`) timed out and returned `None` (`[]`), which initially masked the PG edition until web search caught **eBook #75542**. Always cross-check `search_web` when `gutendex.com` fails or times out.

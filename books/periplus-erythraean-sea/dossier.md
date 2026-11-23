# Dossier: *The Periplus of the Erythræan Sea* (`periplus-erythraean-sea`)

- **Title**: *The Periplus of the Erythræan Sea: Travel and Trade in the Indian Ocean by a Merchant of the First Century*
- **Translator & Annotator**: Wilfred H. Schoff, A.M., Secretary of the Commercial Museum, Philadelphia (1874–1932)
- **Imprint**: New York: Longmans, Green, and Co., 1912 (`342` leaves in reconstructed JP2 master; `331` printed leaves + `11` blank flyleaf/plate-verso leaves)
- **Rights Status**: Public Domain worldwide (published 1912; translator died 1932, 94 years p.m.a.).
- **Source Provenance**:
  - Internet Archive `b29353051` (Wellcome Library continuous-tone JP2 master scan, `2670 × 4447` native portrait pixels / `300.1` median optical DPI, including the unfolded `3899 × 3179` color Indian Ocean trade-route map on leaf 335).
  - Rebuilt via `akshara fetch-archive` (`min_match = 0.974`), rescuing **170+ Archive.org derivative PDF blot pages** directly from `_jp2.zip`.
  - Selected over `cu31924030139236` (Cornell `1453 × 2391` thresholded scan with binarization punctuation dropout) and `periplusoferythr00schouoft` (Toronto Robarts soft-focus copy). Noticeably absent from Project Gutenberg and Standard Ebooks; Wikisource had only transcribed `pp. 32–59` (`§§ 1–66`), leaving the entire 260-page commodity/port commentary (`pp. 60–323`) undigitized.
- **Extraction & Surgical Verification Audit (`g38-batch-v1` + `surgical-verify-v1`)**:
  - Extracted across two concurrent `<=450 MiB` Gemini Batch shards (`gemini-3.8-flash` + Context Cache): `331/331` active leaves succeeded (`0` failed pages, `4,953` blocks, `1,108` dehyphenated line-wrap sites, `12` TOC-partitioned sections, `34` cropped WebP illustrations/maps, `4` comparative metrology & chronological tables, `$1.6086` primary batch spend).
  - Stage 2.5 `verify-hotspots` audited `65` 450-DPI crops across `41` pages (`$0.2725`), followed by 400-DPI visual verification of all review items and sideways plates:
    - Applied `10` scan-verified corrections in `corrections/canonical.json` (`Kataban` on leaf 116, `Mendesian` on leaf 122, `Ras Hasik` on leaf 150, `Karūr`/`Parūr` on leaf 225, `§ 32` on leaf 228, `India and` on leaf 237, `§ 44` on leaf 255, `Karuvūr` on leaf 318, plus exact full-frame upright framing for the Pomponius Mela world map on leaf 110 and *Tabula Peutingeriana* on leaf 216).
    - Confirmed all intra-book proper-noun macron variations (`Kathiawar` vs `Kāthiāwār`, `Nepal` vs `Nepāl`, `Ghats` vs `Ghāts`, `Purana` vs `Purāna`, `Uraiyur` vs `Uraiyūr`, `Tamra-lipti` vs `Tāmralipti`) against 400-DPI scans as authentic 1912 compositor orthography preserved under AGENTS.md §D4.

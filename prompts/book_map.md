# Global Book Structural & Orthographic Survey (`BookMapOutput`)

Inspect the complete PDF of this historical volume and produce `BookMapOutput`:

1. Identify bibliographic metadata from the title and imprint leaves (`title`, `subtitle`, `authors`, `imprint`, `publication_year`).
2. Classify `romanization_convention`:
   - `"plain_english"` — bare Latin proper nouns without diacritics
   - `"hunterian_jonesian"` — 19th-century acute/circumflex transliteration (`Rájput`, `Bráhman`, `Muhammadí`, `Kâshmîr`)
   - `"iast"` — Geneva/IAST macrons and underdots (`Rājput`, `Śūdra`, `ṛ`, `ṭ`, `ṣ`)
   - `"mixed_historical"` — combines Hunterian and IAST or archaic conventions
3. List any East Asian scripts (`han`, `hiragana`, `katakana`, `hangul`) legitimately printed in the source under `declared_scripts` (leave `[]` unless actually printed).
4. Record all 1-based PDF page numbers containing 90-degree rotated broadside tables in `sideways_table_pages`.
5. Partition the entire PDF (`1..page_count`) into contiguous `sections` (`flyleaf_residue`, `half_title`, `frontispiece`, `title_page`, `imprint_page`, `dedication`, `preface`, `contents`, `list_of_illustrations`, `introduction`, `part`, `chapter`, `appendix`, `glossary`, `index`, `colophon`) with accurate `start_pdf_page`, `end_pdf_page`, and `printed_start_folio`.
6. Record up to 40 high-frequency Indological/economic proper nouns in their canonical book spelling in `recurring_proper_nouns`.

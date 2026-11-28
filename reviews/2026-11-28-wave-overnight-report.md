# Overnight wave report: 5-book digitization, blind scan audit, and Loop 2 fixes (2026-11-28)

Branch: `swarm/wave-2026-11-27` (not merged to `main` at `8fd6a4f`, not pushed). Wave API spend: **`$10.7524`** across 5 books (`1,972` PDF leaves: `1,937` extracted + `35` blank preflight; `$0.00` spent on Phases 3–5 proofing, blind scan verification, and Loop 2 compiler hardening; cumulative tracked portfolio spend `$313.3653`). Decision: `D87` in `DECISIONS.md`.

## In plain words

Five archival books (`1804`–`1922`) were digitized, audited across five defect classes, checked pixel-by-pixel against 300/600-DPI camera scans before reading the audit claims, and compiled onto the shelf (`67 -> 72` compiled editions). Four of the five new volumes ship cleanly (`1` `machine_checked` at `100.0`, `3` `community` at `85.0`–`95.6`), while Colebrooke's 1804 Bengal treatise (`58.0`) is quarantined for future footnote-container work rather than forced through with brittle hacks. Four general compiler fixes proven across all 72 books (`$0.00` API spend) were reviewed cold by an independent blind adversary (`4/4 PASS`, `0` blocking defects) and landed as separate commits; five tempting but unsafe or under-evidenced heuristics were rejected after whole-shelf testing showed one would corrupt biblical citations (`1 Kings iii. 25`).

## 1. Shelf before -> after & the 5 wave books

| Portfolio metric | Before wave (`67` books) | After wave + Loop 2 (`72` books) | Delta |
|---|---:|---:|---:|
| Compiled editions (`machine_checked` / `community` / `blocked`) | `67` (`34` / `33` / `0`) | `72` (`35` / `37` / `0`) | `+5` (`+1` `machine_checked`, `+4` `community`) |
| Extracted pages (+ blank preflight leaves) | `24,020` (`+631` blank) | `25,957` (`+666` blank) | `+1,937` extracted (`+35` blank = `1,972` leaves) |
| Compiled tables (arithmetic-verified) | `1,310` (`311`) | `1,343` (`318`) | `+33` tables (`+7` arithmetic-verified) |
| Compiled footnotes | `14,175` | `16,325` | `+2,150` footnotes |
| Wave API spend (`canary` + `g38-batch-v1` + `hotspot-v1`) | — | **`$10.7524`** | `$0.00` spent in Phases 3–5 |

| Book (`book_id`) | Leaves | Spend | Rubric (Before -> After) | Tier & Hotspots (Before -> After) | Verdict & Links |
|---|---:|---:|---|---|---|
| **The Commentary of Father Monserrate, S.J.** (1922)<br>`commentary-of-father-monserrate-1922` | 308 | `$1.6049` | `79.0 -> 85.0` (`+6.0`) | `community`, hotspots `13 -> 5` | **`SHIP`** · [Web](../library/general-heritage/commentary-of-father-monserrate-1922/web/index.html) · [Print](../library/general-heritage/commentary-of-father-monserrate-1922/print/commentary-of-father-monserrate-1922.pdf) · [Passport](../workspace/builds/passports/commentary-of-father-monserrate-1922.html) · [Dossier](../books/commentary-of-father-monserrate-1922/dossier.md) |
| **Govinda Samanta, or The History of a Bengal Raiyat** (1874)<br>`govinda-samanta-lal-behari-day-1874` | 398 | `$1.6565` | `75.0 -> 85.0` (`+10.0`) | `community`, hotspots `102 -> 95` (`79` tight IA left-margin `<unclear>` crops + `16` drift clusters) | **`SHIP`** · [Web](../library/general-heritage/govinda-samanta-lal-behari-day-1874/web/index.html) · [Print](../library/general-heritage/govinda-samanta-lal-behari-day-1874/print/govinda-samanta-lal-behari-day-1874.pdf) · [Passport](../workspace/builds/passports/govinda-samanta-lal-behari-day-1874.html) · [Dossier](../books/govinda-samanta-lal-behari-day-1874/dossier.md) |
| **The History of British India, Vol. I** (1840)<br>`history-of-british-india-mill-vol-1` | 592 | `$3.2507` | `73.8 -> 100.0` (`+26.2`) | `community -> machine_checked`, hotspots `11 -> 0` | **`SHIP`** · [Web](../library/general-heritage/history-of-british-india-mill-vol-1/web/index.html) · [Print](../library/general-heritage/history-of-british-india-mill-vol-1/print/history-of-british-india-mill-vol-1.pdf) · [Passport](../workspace/builds/passports/history-of-british-india-mill-vol-1.html) · [Dossier](../books/history-of-british-india-mill-vol-1/dossier.md) |
| **A History of the Sikhs** (1853)<br>`history-of-the-sikhs-cunningham-1853` | 458 | `$2.7860` | `57.4 -> 95.6` (`+38.2`) | `blocked_draft -> community`, hotspots `30 -> 8` (App. XL–XLI genealogical foldouts upright; App. XXII `pp. 399–400` folded-shut IA witness gap documented) | **`SHIP`** · [Web](../library/general-heritage/history-of-the-sikhs-cunningham-1853/web/index.html) · [Print](../library/general-heritage/history-of-the-sikhs-cunningham-1853/print/history-of-the-sikhs-cunningham-1853.pdf) · [Passport](../workspace/builds/passports/history-of-the-sikhs-cunningham-1853.html) · [Dossier](../books/history-of-the-sikhs-cunningham-1853/dossier.md) |
| **Remarks on the Husbandry and Internal Commerce of Bengal** (1804)<br>`remarks-husbandry-commerce-bengal-1804` | 216 | `$1.4543` | `48.0 -> 58.0` (`+10.0`) | `community` (`recommended_gate: blocked_draft`), hotspots `103 -> 79` (`47` `(N)` callout mismatches + `27` table total/blind-total items) | **`QUARANTINE_FOR_LOOP_2`** · [Web](../library/indian-economic-history/remarks-husbandry-commerce-bengal-1804/web/index.html) · [Print](../library/indian-economic-history/remarks-husbandry-commerce-bengal-1804/print/remarks-husbandry-commerce-bengal-1804.pdf) · [Passport](../workspace/builds/passports/remarks-husbandry-commerce-bengal-1804.html) · [Dossier](../books/remarks-husbandry-commerce-bengal-1804/dossier.md) |

## 2. Five-vector audit & blind 300-DPI scan adjudication (`$0.00`)

Five specialist scouts audited the wave books across apparatus, structure, tables, glyphs/diacritics, and visual layout (`225` total findings). Every finding was checked blind on 300/600-DPI scan crops before reading the scout's claim; `hotspot-v1` proposals that stripped valid table columns or modernized historical spellings were rejected, and authentic 19th-century compositor spellings/numbers (`Bhopal` duplicate, `24,000,000`, `12129`, `15.22,627`, `Víjagaṉita`/`háṉḍi`, `aud`) were preserved via `scan_checks/2026-11-28.json`.

| Audit vector | Checked | Confirmed defect | Authentic compositor ink | False alarm | False-alarm rate |
|---|---:|---:|---:|---:|---:|
| `apparatus` (footnotes & callouts) | `66` | `49` | `14` | `3` | `4.55%` |
| `structure` (chapters, seams, headers) | `37` | `32` | `4` | `1` | `2.70%` |
| `tables` (grids & colonial arithmetic) | `31` | `27` | `4` | `0` | `0.00%` |
| `glyphs` (diacritics, paleography, `<unclear>`) | `61` | `45` | `16` | `0` | `0.00%` |
| `visual` (plates, foldouts, Print PDF/Web) | `30` | `30` | `0` | `0` | `0.00%` |
| **Total (`146` Plane-2 + `37` Loop-2 confirmed)** | **`225`** | **`183` (`81.33%`)** | **`38` (`16.89%`)** | **`4` (`1.78%`)** | **`1.78%`** |

## 3. Loop 2 pipeline fixes landed (`D87`, `$0.00`, Blind `@adversary` `4/4 PASS`)

Every change was tested fail-first (`tests/compiler/test_reading_and_slicing_invariants.py`), measured on a full 72-book before/after build (`0` unintended `BookAST` node, footnote, slug, or page-boundary diffs), visually checked on rendered PNGs against camera scans, and reviewed cold under `D74` with zero author rationale (`0` blocking defects):

| Commit | Class (`failure_ledger` ID) | Shelf impact & proof |
|---|---|---|
| `8dc1363` | **Unicode mid-word Roman folio guard** (`L2-01`, `index_links.py`) | Stops transliterated glossary/index words ending in Roman letters (`Anjidīv.`, `Kūārī Sarāi.`, `Hánḍi.`, `Pitṛi.`) from turning into broken `#page-N` links; removes `3` false links across `3` books while keeping all `2,116` valid Roman folio links intact across HTML and Typst. |
| `05950ed` | **Display-title delimiter & full `1..3999` Roman range** (`L2-02`, `reading_edition.py`) | Requires a real delimiter after `CHAPTER`/`PART` numerals so bare `"CHAPTER II"`..`"CHAPTER IX"` never bisect into `"CHAPTER I — I"` / `"CHAPTER I — V"`, and extends Roman title-casing to `L`/`C`/`D`/`M` so `"APPENDIX XL"`/`"XLI"` render `"Appendix XL"`/`"Appendix XLI"` (`8` Cunningham titles fixed, `0` other books altered). |
| `077d00a` | **Editorial `<unclear>` styling parity** (`L2-04`, `typst_template.py`, `render_epub.py`, `render_onepage.py`) | Replaces Typst's silent no-op `#let unclear(body) = body` with subtle burgundy highlight + dashed underline matching Web/EPUB/One-Page CSS across all `648` `<unclear>` spans in `20/72` books (`0` new PDF overlaps or off-page overflows). |
| `3b5ab58` | **Word-boundary section-title clipping & size ratchet** (`L2-05`, `section_slicing.py`, `book_ast.py`, `size_ratchet.json`) | Replaces all `7` raw `[:130]` character slices with `clip_section_title`, fixing `11` mid-word/trailing-space fallback titles across `7/72` books (`"...Sir H. B"` -> `"...Sir H."`, `"...committed s"` -> `"...committed"`) while leaving `<= 130`-char titles and `chapter_map.json` titles byte-identical, and tightens `book_ast.py` from `1,528` to `1,523` lines. |

## 4. Rejected & deferred candidates

- **`L2-06` — Stripping leading `'1 '` from footnote text when `fn["label"] == "1"` (Rejected):** Whole-shelf testing proved this heuristic would silently corrupt genuine biblical citations starting with `'1 Kings'` (`'1 Kings iii. 25.'` in *India: What Can It Teach Us?* and `'1 Kings ix. 26, 27, 28'` in *Indian Shipping*).
- **`L2-03` — Lowercasing all-caps `<sc>UPPER</sc>` inside Typst `#smallcaps[...]` (Rejected):** VLM all-caps `<sc>` spans mix genuine all-small-caps abbreviations (`<sc>A.D.</sc>`, `<sc>B.C.</sc>`, already handled via `#smallcaps(all: true)[...]`) with mixed initial-cap names (`<sc>QUEEN VICTORIA</sc>`); blind lowercasing would shrink initial capitals on acronyms.
- **`L2-07`, `L2-08`, `L2-09` — Consecutive identical `locus` margin notes (Mill) and parenthetical `(N)` callouts + footnote-embedded accounting tables (Colebrooke 1804) (Held below `>= 3`-book `D38` gate):** Observed in `1–2` books; Colebrooke remains quarantined until structured footnote-table containers are built against an expanded answer key.

## 5. Nominated Assembly Answer Key spreads (`2` spreads)

1. **`history-of-british-india-mill-vol-1` PDF pp. `245–246` (folios `189–190`):** Multi-page, multi-paragraph 8pt scholarly footnote spillover (*Laws of Menu* quotations with `—M.`/`—W.` editorial signatures) continuing across a page turn directly above fresh numbered footnotes `1` and `2` without severing the main-body sentence join.
2. **`remarks-husbandry-commerce-bengal-1804` PDF pp. `190–191` (folios `178–179`):** Simultaneous 1804 Calcutta hazards — parenthetical `(7)` inline callout/note pairing, two multi-column `£ s. d.` saltpetre accounting tables embedded inside Footnote `(7)`, `—————— Price` catchword, long-`ſ` orthography, and mid-word body prose turn.

## 6. Final gates & what was not checked

**Gates verified on clean branch `swarm/wave-2026-11-27`:** `./verify` (`674 passed`, ruff format/lint clean, exam guard clean, `uv audit` `0` vulnerabilities, `size-budget` `50,955` lines across `109` Python files with `book_ast.py` tightened `1,528 -> 1,523`), `benchmark --corpus --diff-snapshot` against the 72-book pre-Loop-2 baseline (`ok: true`, `0` regressions, `0` hardcoded `book_id`s or book-specific literals), `benchmark --assembly-key --check` (`47/47` spreads across `23` books `PASS`), `validate-edition --all --strict-shelf` (`72/72` valid, TEI RelaxNG + EPUBCheck clean, `0` stale `proof_ledger.json` sign-offs), and `akshara doctor` (`ok: true`, `72` compiled editions, `0` blocked).

**Not checked:**
- The `47` untouched shelf editions whose `BookAST`, `<unclear>` spans, display titles, and index links had zero changes were not re-rendered on disk (`25` editions — all `22` Loop-2-affected books plus all `5` wave books — were freshly recompiled on disk, while all `72/72` `BookAST`s were built and diffed in memory and all `72/72` shelf bundles passed `--strict-shelf`).
- Visual PNG inspection covered `37` targeted before/after/scan renders across the changed wave and Loop 2 pages (Cunningham, Govinda Samanta, English Factories II, and the `11` word-boundary title books), not every page of the `25,957`-page shelf.
- Human `Source-Certified` (`signoff_method="human"`) page-by-page proofreading was not run (`0` `Source-Certified` editions).
- Synthetic non-blocking edge cases noted by Blind `@adversary` (`#51`): rare all-Roman English words (`MIX`, `DIV`, `LIV` — `0` on shelf), pre-existing ASCII-hyphen Roman index ranges (`xxiv-xxv`, `9` entries in `4` books), subtle dark-mode `.unclear` background tint, conservative `clip_section_title` word drop when character `130` falls on punctuation, and a pre-existing unclosed `(` in clipped `report-past-famines-bombay-etheridge-1868` sec 10.
- Quarantined items in `remarks-husbandry-commerce-bengal-1804` (`47` `(N)` callout mismatches, `25` table total mismatches, `2` blind-total disagreements) remain open pending dedicated Loop 2 container work.

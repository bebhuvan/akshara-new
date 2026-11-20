# The Akshara Digitization Rubric & Solo-Operator Framework

**How One Person Sustainably Builds Project Gutenberg for India**

Institutional digitization programs rely on armies of paid keyboarders, custom scanning labs, and multi-round human proofreaders. A solo operator has none of those resources — and cannot afford to spend three weeks hand-fixing a single 400-page volume or burning API credits on unvetted scans.

To scale from **dozens** of books to **thousands** without sacrificing scholarly integrity, every book entering Akshara passes through a **4-Gate Systematic Rubric**:

```text
Gate 0: Rights & Scan Provenance  ->  Gate 1: Complexity Tier (C1-C4)  ->  Gate 2: Stratified Canary  ->  Gate 3: 100-Point Edition Rubric
```

---

## Gate 0: Public-Domain Rights & Scan Provenance Gate

Never extract a single page until both legal clearance and scan hygiene pass.

### 0.1 Copyright Clearance Checklist (India + Global Hosting)

| Check | Rule | Pass Requirement |
|---|---|---|
| **Primary Author Clock (India)** | Indian Copyright Act, 1957 (s. 22): **60 years** from Jan 1 following the year of the author's death | Author died in or before `current_year - 61` (e.g., $\le 1965$ in 2026) |
| **Government / Crown Reports** | Official Gazetteers, Famine Commissions, Census Reports, Settlement Reports (s. 28) | 60 years from **first publication** ($\le 1965$) |
| **Separate Clocks Trap** | Modern introductions, translations, critical apparatus, or newly commissioned illustrations carry their **own** copyright clock | Either whole volume predates cutoff, OR modern foreword/apparatus pages are explicitly excluded in `chapter_map.json` |
| **US / Global Mirror Rule** | Books published anywhere before **January 1, 1931** (as of 2026) are public domain in the United States | Record `rights_jurisdiction` (`PD-India`, `PD-India+US`, or `Crown-Expired`) in `books/<id>/dossier.md` |

### 0.2 Source Scan Selection Hierarchy

When 3–6 scans of the same historical Indian title exist on Archive.org, Google Books, HathiTrust, or Gokhale Institute (`dspace.gipe.ac.in`), select strictly in this order:

1. **Tier S1 — Archive.org `_jp2.zip` + `scandata.xml` continuous-tone grayscale/color** fetched & rebuilt in one command via `akshara fetch-archive <book_id>` (or manual `akshara prepare-source`). Eliminates Archive.org's notorious bitonal JB2/MRC PDF recompression blots (`1,88,175` turning into `1,83,175`) while retaining the embedded OCR layer as a `$0` witness. (`triage-pdf` flags JBIG2 risk only when `/JBIG2Decode` streams/masks are actually detected on `jbig2_pages`.)
2. **Tier S2 — High-resolution ($\ge 300$ PPI) continuous-tone PDF** with intact serif terminals, visible superscripts (`* † ‡ §`), and unclipped inner gutter margins.
3. **Tier S3 — Clean Google Books bitonal scan** (acceptable for `C1`/`C2` English prose; inspect table numerals and Sanskrit diacritics closely on canary pages).
4. **Reject (`DO NOT EXTRACT`)** — Any scan with inner-gutter text clipping, heavy skew $>4^\circ$, missing leaves without an alternate witness scan, or severe 1-bit thresholding that fuses `c`/`e`, `3`/`8`, or `ṛ`/`r`. Finding a better scan takes 5 minutes; rescuing a bad scan takes 15 hours.

---

## Gate 1: Book Complexity Classification (`C1`–`C4`)

Run `uv run akshara triage-pdf <pdf_path>` before configuring a book. Every book is assigned to one of four complexity classes, which deterministically selects extraction DPI, Gemini thinking level, media resolution, and verification passes:

| Class | Archetype | Typical Signatures | Pipeline Configuration (`rubric.py` & `reader_profiles.py`) | Est. Gemini Batch Cost (350 pp.) |
|---|---|---|---|---|
| **`C1` — Clean Narrative** | 19th/20th-c. English biographies, speeches, essays, simple literary prose (`english_prose`) | Single column, sparse numbered footnotes, `<3` tables, Latin script | `gemini-3.8-flash`, `300 DPI`, `thinking=low`, `media_resolution=ultra_high`, Batch API + Context Cache + book spelling note on prose pages | **~$0.70 – $1.00** |
| **`C2` — Statistical & Ledger** | **Indian Economic History**: Settlement Reports, Famine Inquiries, Trade & Revenue Ledgers (`tables`) | `>=4` estimated table pages or sideways broadsides, `Rs. a. p.` (`1:16:12`) / `£ s. d.` / lakhs, subtotals | `gemini-4-hydrogen`, `300 DPI`, `thinking=low`, `media_resolution=ultra_high`, **Blind Totals Strip (`450 DPI`)**, Stage 2.5 `verify-hotspots` (450-DPI column strips), Continuation Arbiter | **~$1.90 – $2.60** |
| **`C3` — Polyglot & Heavy Apparatus** | Orientalist editions, Indology, legal digests, gazetteers with dense diacritics (`transliteration`) | Dense diacritic pages + heavy footnote apparatus, `* † ‡ § ‖ ¶`, IAST (`ā ī ū ṛ ś ṣ ṃ ḥ`) or Hunterian (`á í ú`), embedded Devanagari quotes (simplified-IAST books run a 2-reader canary first; D28) | `gemini-4-hydrogen`, `300 DPI`, `thinking=low`, `media_resolution=ultra_high` + Selective 2-Page Arbiter + Intra-Book Orthographic Drift Detector + Stage 2.5 `verify-hotspots` | **~$1.90 – $2.60** |
| **`C4` — Primary Indic / Hostile Typography** | Primary Sanskrit, Tamil, Bengali, Modi/archaic Devanagari ligatures, bilingual parallel columns, worm-holed lithography (`indic_script`) | Non-Latin primary script `>=20%`, complex conjuncts, commentary rings (*ṭīkā* surrounding *mūla*) | `gemini-4-hydrogen` at `350 DPI` (`thinking=low`, `media_resolution=ultra_high`; `gemini-4-neon` surgical rescue / `gemini-4-argon` opt-in table adjudication with `thinking=low`, `32k`), higher `<unclear>` tolerance, mandatory human proof before Tier 3 | **~$1.90 – $3.80** |

---

## Gate 2: Mandatory Stratified Canary Protocol

**Rule**: Never run full-book extraction without passing an **8–12 page stratified canary** (`--kind experiment`) capped at `$0.35`.

`akshara triage-pdf` automatically selects a stratified canary sample covering:
1. **Outer Flyleaf / Half-Title / Title Page** — verifies library stamps (`SAGE ENDOWMENT FUND`, `Digitized by Google`) classify as `scanner_residue`, not `illustration` or `body`.
2. **Table of Contents** — verifies `toc_entry` leader dots and Roman/Arabic folios.
3. **Chapter Opening Page** — verifies heading hierarchy and unnumbered drop-cap / small-caps opening lines.
4. **Densest Footnote Page** — verifies callout-to-note linking (`<sup>*</sup>`) and cross-page split-note flags (`continues_from_prev` / `continues_to_next`).
5. **Densest Ruled / Sideways Table Page** — verifies column alignment, `Rs. a. p.` / lakh parsing, and Blind Totals Strip concordance.
6. **Multi-Script / Diacritic-Dense Page** — verifies zero silent modernization (`Rájput` stays `Rájput`, `Śaṅkara` keeps macrons and overdots).
7. **Index / Appendix Sample** — verifies 2-column reading order without horizontal zig-zagging.

### Canary Pass Criteria
- `0` schema errors and `0` dropped content pages.
- Library stamps and tissue guards cleanly suppressed (`$0` preflight skip on blank leaves).
- Table column count matches scan and arithmetic validator runs cleanly.
- Zero stripped diacritics or modernized archaic spellings (`honour`, `shew`, `Musalmán`).

Only when the canary passes do you run `--kind canonical --batch`.

---

## Gate 3: The 100-Point Quantitative Edition Quality Rubric

Every compiled book receives an objective, reproducible **0–100 Edition Quality Score** (`rubric_score.json` via `akshara compile` or `akshara rubric`) divided equally across four 25-point scholarly pillars:

### Pillar 1 — Structural & Page Completeness (25 points)
- **Page Accounting & Witness Coverage (15 pts)**: 100% of non-blank source pages extracted and accounted for (`-15` immediately for any fail-closed / missing content page; `-3` [`max -12`] per `suspected_text_omission` where extracted prose drops below `< 58%` [`< 45%` on illustrated pages] of a `>= 250`-alpha OCR witness; `-5` [`max -15`] per post-compile `compiled_edition_defect`).
- **Hierarchy & Sectioning (5 pts)**: Valid frontmatter/chapter/appendix boundaries (`chapter_map.json` completeness guard or clean heading hierarchy, with automatic demotion of `> 220`-char multi-sentence commentary misclassified as `overlong_heading`) and zero orphan empty sections (`-2.5` per empty section, max `-5.0`).
- **Reading Order Integrity (5 pts)**: Zero `column_reading_order_zigzag` warnings (`-2` per affected multi-column page, max `-5.0`).

### Pillar 2 — Scholarly Apparatus & Continuation Fidelity (25 points)
- **Footnote Callout & Backlink Parity (15 pts)**: Every inline `<sup>` callout (and tabular/italic baseline `(a)`..`(z)` callout) across prose, tables, captions, and lists resolves 1-to-1 to a footnote body AND backlink `#ref-*` anchor (`-3` per unresolved `footnote_marker_mismatch` or `unlabelled_footnote`, max `-15.0`).
- **Cross-Page Stitching (5 pts)**: Split paragraphs, `paragraph <-> blockquote` continuations, multi-page tables, and split footnotes seamlessly stitched with `[p. N]` folio preservation.
- **Paratext Hygiene (5 pts)**: Running headers, page folios, and library/scanner stamps cleanly separated from reading text.

### Pillar 3 — Tabular & Numerical Accuracy (25 points)
*(Full 25/25 awarded automatically if the book has 0 tables; heavily weighted for Indian Economic History)*
- **Arithmetic & Blind-Strip Concordance (15 pts)**: Column totals (after `strip_footnote_callouts_plain` strips `<sup>1</sup>` callouts while preserving vulgar fractions `2 1/16`) match printed `TOTAL` rows AND match the 450-DPI Blind Totals Strip witness (`-5` per `table_blind_strip_conflict`, `-4` per `table_total_mismatch`).
- **OCR Digit Hygiene (5 pts)**: Zero `table_suspect_ocr_digit` confusions (`I,240`, `8o`, `l00`; `-2` per suspect cell) and zero internal `tagged_text` vs `cells` numeric disagreements.
- **2D Geometry & Multi-Page Continuation (5 pts)**: Strictly rectangular 2D grids (`expand_table_grid_2d` tracking both `colspan` and `rowspan` even on tables without a `TOTAL` row; `-1.5` per `table_ragged_columns` or `table_header_ragged`, max `-5.0`) and clean Diplomatic + Tidy CSV export.

### Pillar 4 — Orthographic, Script & Diacritic Fidelity (25 points)
- **Script Purity, Encoding & Homoglyph Integrity (10 pts)**: Critical blocker on `U+FFFD` replacement characters, Private Use Area (`U+E000..U+F8FF`), or C1 control bytes; review deductions (`-3` each, max `-10`) on undeclared scripts, impossible transliteration characters (`impossible_transliteration_letter`), and cross-script Latin/Cyrillic/Greek homoglyphs (`Tippoо` with Cyrillic `U+043E`), plus `-2` each (`max -8`) on `garbled_indic_marks` / `fused_indic_scripts`.
- **Intra-Book Diacritic Consistency (10 pts)**: Zero silent diacritic drops (`Rájput` vs `Rajput`) and zero isolated `ḿ`-for-`ṁ` anusvara OCR slips in volumes that consistently print `ṁ` (`-2` per `orthographic_diacritic_drift`).
- **Legibility & Ink Clarity (5 pts)**: `<unclear>` span density $\le 0.5\%$ of blocks (`-0.2` per unresolved `<unclear>` span via `round(unclear_spans / 5.0, 1)`, max `-5.0`).

---

## Publication Tier Gates (4-Tier Provenance Hierarchy)

| Tier | Badge Shown to Readers | Objective Requirement | Purpose |
|---|---|---|---|
| **Blocked (`blocked` / publish gate `blocked_draft`)** | *Blocked — Critical Issues* | `critical > 0` (e.g. `U+FFFD` mojibake, `compiled_edition_defect`, missing content page) OR Rubric Score `< 70` (`recommended_gate="blocked_draft"`) | Prevents structurally or textually broken/un-triaged editions from shipping via `akshara publish` unless explicitly overridden |
| **Tier 1: `Community Edition` (`community`)** | *"Machine-transcribed & deterministically verified; side-by-side scans attached"* | `critical == 0`, `0` missing content pages, Rubric Score **$\ge 70 / 100$** | **Default Solo-Operator Ship Target.** Publishes valuable public-domain works immediately with complete honesty + 1-click `#page-N` proofing links |
| **Tier 2: `Machine-Checked Edition` (`machine_checked`)** | *"Machine-checked; N of M pages had flagged passages re-read against the scan; no pages yet checked by a person"* (the counts are always printed) | Rubric Score **$\ge 95 / 100$**, `0` critical blockers, `0` open review hotspots | Says only what machines did. Page counts come strictly from recorded `verify-hotspots` or committed `scan_checks/*.json` (`akshara record-scan-checks`) evidence in `proof_ledger.json` with post-correction `page_text_sha256` verification and narrow `_SCAN_CONFIRMED_UPGRADES` (D4, D30, D32) |
| **Tier 3: `Source-Certified Edition` (`source_certified`)** | *"Verified against the scan by a person"* (or *"independently by two people"* when `P2 != P1` exists) | Rubric Score **$\ge 96 / 100$**, `0` unresolved warnings, **100% of extracted pages** signed off (`verified`) against the scan by at least one named human proofreader (`signoff_method = "human"`, verified `source_page_sha256` & `page_text_sha256`) in `proof_ledger.json`; optional `P2 != P1` pass explicitly credited (`D37`) | Gold-standard human scan-certified benchmark (`D37`: 1 named human suffices; never claims two people when one person checked) |

---

## The Solo-Operator Weekly Playbook (5–8 Books / Week Without Burnout)

1. **Monday (Sourcing & Triage — 60 mins)**:
   - Pick 5–8 public-domain titles for a focused collection (e.g., *Indian Economic History*).
   - Register via `akshara init-book ... --archive-id <ia_id>` and run `akshara fetch-archive <book_id>` + `akshara triage-pdf` (audits optical DPI & MRC split layers automatically; pages render at `1:1` native camera sensor pixels).
   - Record provenance in `books/<id>/dossier.md` and `book.toml`.
2. **Tuesday (Canary Gate — 45 mins)**:
   - Run 10-page `--kind experiment` canaries (`~$0.15`–`$0.30` each).
   - Inspect canary diagnostics; if clean, submit overnight `--kind canonical --batch` jobs (50% Gemini Batch API discount + Context Cache).
3. **Wednesday–Thursday (Compile & Hotspot Triage — 90 mins)**:
   - Run `akshara compile <book_id> --run-id <run_id>` and `akshara rubric <book_id>`.
   - Open the `$0` Visual Contact Sheets (`akshara review-sheets`) or `akshara_proofing` queue (`#book/<book_id>`) to inspect flagged passages beside the scan.
   - Instead of reading 2,500 pages line-by-line, spend **10–15 minutes per book** resolving only the 5–20 flagged hotspots (`table_total_mismatch`, `table_suspect_ocr_digit`, `footnote_marker_mismatch`, `<unclear>`).
4. **Friday (Publish & Community Intake — 30 mins)**:
   - Re-run `akshara compile` (all anchor-matched corrections replay in `<3` seconds for `$0` API spend) and `akshara validate-edition --all --strict-shelf`.
   - Stage clean `<50 MB` bundles via `akshara publish` to `akshara.ink` with Web HTML, EPUB 3, Scholarly Markdown, TEI P5 XML, Archival PDF, CSV statistical tables, and live community proofing links.
   - Review any incoming community PRs (`akshara intake`) in 2 minutes.

---

## Framework for Evidence-Based Evolution: Failure Taxonomy & Change Rubric (`D38`)

### 1. The 7 Failure Modes of VLM Historical Digitization (and Architectural Countermeasures)

1. **Optical & Scan-Physics Corruption:** Derivative PDFs draw letters through lossy 1-bit JBIG2 `/SMask` layers swapping digits (`3 <-> 8`, `D23`), downsample MRC layers to `100–167 DPI`, squash `90°/270°` rotated leaves, or hallucinate ink over protective tissue guards. *Countermeasures:* rebuild `.originals.pdf` from camera `_jp2.zip` (`fetch-archive`), paint-order JBIG2 refusal before spend, `1:1` native-pixel renders + lossless WebP (`D25`), `0°/90°/180°/270°` rotation preservation, and blank/tissue ink preflight.
2. **Pretraining Prior Override & Memorization Slips:** VLMs silently modernize spellings (`shew -> show`, `treament -> treatment`), convert 19th-century Hunterian acutes into IAST macrons (`D9`), recall CSX->CP1250 mojibake (`Kashmģr`, `PŁros`, `D20`/`D29`), leak Cyrillic/undeclared CJK/IPA small-caps (`Dᴇᴄᴇᴍʙᴇʀ`), or halt on `RECITATION`. *Countermeasures:* Gemini-only text sourcing (`D9`, `D24`, `D27`), explicit `reader_profile` (`D15`, `D28`), `[L01]` scanline framing, uniform Live/Batch/Rescue wire vetoes, and intra-book orthographic drift detectors.
3. **Autoregressive Self-Reconciliation & Sequence Smoothing:** Full-page decoding rewrites printed `TOTAL`s to match misread addends, smooths foul-case year slugs (`1858 -> 1853`), or—when naively adjudicated—rewrites figures to balance arithmetic (`D22`). *Countermeasures:* `450-DPI` isolated `Blind Totals Strip` + paper-masked column strips (`D31`) and `$0` OCR-witness numeric diffs — flagging anomalies as human/scan hotspots without ever rewriting printed ink.
4. **Token-Budget Starvation & Silent Omission:** Reasoning tokens starve `16k` output caps on dense 2-col glossaries and tables, models summarize multi-row tables (`D27`), or failed pages disappear silently. *Countermeasures:* `thinking_level="low"` + `32k -> 65k` output caps, `$0` witness alpha-coverage omission checks (`< 58%`), and mandatory conservation banners (`[Page N unavailable — inspect source scan]`).
5. **Layout, Coordinate & Apparatus Mis-Association:** Two-column pages zig-zag horizontally, Gemini emits `[ymin, xmin, ymax, xmax]` boxes, unnumbered cross-page footnotes detach (`D32`), facing bilingual ledgers cross-stitch, or running headers/gathering signatures enter prose joins. *Countermeasures:* Lean Wire Schema (inline tags, zero LLM offsets), coordinate transposition & vertical 2-col band splitting, 2-page Continuation Arbiter (disabled on facing bilingual spreads), and declarative `chapter_map.json`.
6. **Compiler Overfitting & Book-Specific Hack Sprawl:** Ad-hoc single-book regexes, unconstrained Unicode letter allowlists, and book-ID branches grow toward Generation 5's `382`-file collapse while silently masking corruptions. *Countermeasures:* Declarative-First (`books/<id>/`), Rule of Three (compile-time rule only on the 3rd independent book), CI AST anti-hack checks, and `$0` `akshara benchmark --corpus` replay.
7. **Goodharted Internal Metrics & Downstream Renderer Drift:** `100/100` internal scores coexist with unjudged `"Arithmetic-Checked"` table badges, multi-line `verse`/`epigraph` style drops, TEI `<divTop>` schema failures, or unhashed ledger stamps (`D4`, `D32`). *Countermeasures:* Cryptographic `proof_ledger.json` hash chains (`D4`, `D32`, `D37`), `akshara benchmark --corpus`, `validate-edition --all --strict-shelf`, and independent external schemas (`xmllint --relaxng`, W3C `epubcheck`).

### 2. The 4-Trigger Change-Qualification Matrix (Zero Vibes, Only Evidence)

| Change Trigger | Where Change Lives | Mandatory Evidence Before Merging | Automatic Kill Criterion |
|---|---|---|---|
| **1. Hostile / New-Archetype Book** *(e.g. `wilson-1855`, `watt-1908`, `zumeendaree-1839`)* | Declaratively in `books/<id>/` (`book.toml`, `chapter_map.json`, `corrections/`, `scan_checks/`) first; engine code only on **3rd independent book** | `fetch-archive` + `triage-pdf` (`$0`) -> `6–10` page `--kind experiment` canary inspected leaf-by-leaf against `.originals.pdf` crops & `cost_ledger.jsonl` | Any unverified `source_pdf`, missing Gate-0 PD check, or book-ID branch inside `src/akshara/` |
| **2. Model Upgrade, Prompt Edit, or Reader Routing** | `config/pricing.json`, `extraction/reader_profiles.py`, `prompts/`, or `books/<id>/book.toml` | Run `exam-v1` (`27` tuning / `27` held-out) against `flash-repeat` noise (`docs/EXPERIMENTS.md` §2); keep exam text out of prompts | Tuning-only gain inside repeat noise, failure to confirm on held-out, or any rise in spurious added diacritics |
| **3. Normalizer, Validator, or `BookAST` Rule** | `extraction/` (Zone B) or `compiler/` / `validation/` (Zone A, respecting `BlockIR` firewall) | `akshara benchmark --corpus --save-snapshot` -> apply change -> `akshara benchmark --corpus --diff-snapshot` + `./verify` + `tests/compiler/test_corpus_invariants.py` | Any corpus metric regression, `> 0` `hardcoded_book_id_count` / `zone_a_provider_import_count`, or `< 3` independent books for a compiler rule |
| **4. Output Renderer or Format Standard** *(Web, EPUB 3, TEI P5, Print, CSV)* | `compiler/render_*.py` reading strictly from unified `BookAST` | `akshara validate-edition --all --strict-shelf` + external standards checks (`xmllint --relaxng` on TEI P5 XML, W3C `epubcheck` on EPUB 3) + corpus diff | Any `validate-edition` error, external schema/EPUB error, or duplicated assembly logic outside `BookAST` |

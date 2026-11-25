# Akshara Empirical Lab Notebook (`docs/LAB_NOTEBOOK.md`)

> **Anti-Sprawl Protocol**:
> - This file is the **single reverse-chronological learning log** for experiments, model bake-offs, prompt probes, and pipeline benchmarks in `akshara_new`.
> - **Never** create standalone report/experiment `.md` files in the repo root or `docs/` (`akshara doctor` enforces the canonical Markdown file cap).
> - Each entry is compact (`<= 15` lines): **Date**, **Question**, **Setup & Run ID(s)**, **Quantitative Result & Spend**, and **Decision / Promoted Law**.
> - When a finding becomes a permanent architectural rule, promote the distilled invariant into [`docs/HARD_WON_LESSONS.md`](HARD_WON_LESSONS.md) and/or [`AGENTS.md`](../AGENTS.md); keep book-specific notes in `books/<book_id>/dossier.md`.

---

## 2026-11-25 — Milestone 6: Gated Paid Re-Reads (`E1`–`E2`) & Planted-Defect E3 Rehearsal (`D80`, `$3.4225` total)
- **Question**: Do selective `--kind experiment` re-reads recover the 8 damaged E1 table/index pages and E2 *Famines* Appendix R (`pp. 238–247`), and what Recall/FPR/`$/page` does a "fresh eyes" whole-page E3 sweep achieve across 3 Gemini tiers?
- **E1 Runs (`$2.2958` <= `$2.50` cap; `8` pages across `7` books, canonical `workspace/runs/` untouched)**:
  - `gemini-4-neon` (`m6-e1-neon-v1`): `essays-speeches-addresses-writings-naoroji-1887` p. 74 (`$0.2227`, 42 annual rows); `economic-history-india-early-british-dutt` p. 430 (`$0.2083`, 24 rows); `famines-and-land-assessments` p. 310 (`$0.2401`, 17 rows -> auto-stitched `pp. 310–311` 25-col spread `tbl-021`, with p. 311 binding-gutter clipped counts marked diplomatically as `[…]5`/`[…]1`); `imperial-gazetteer-of-india-vol-01-descriptive` p. 432 (`$0.1698`, 33 blocks); `economic-history-india-victorian-age-dutt` p. 579 (`$0.0925`, 14 canal rows); `imperial-gazetteer-of-india-vol-02-historical` pp. 577 & 599 (`$0.2276`, 41 index entries via Neon + `D46` rescue); `journey-from-madras-vol-iii` p. 121 halted at `$0.60` ceiling (`$0.5259`), rescued cleanly by `gemini-4-hydrogen` (`m6-e1-hydrogen-v1`, `$0.6089`, 48 blocks across all 3 fold-out tables, `0` header overflows; integer/decimal figures verified against the native 150-ppi scan while tiny fractions remain unverifiable at native 150 ppi).
  - **Outcome**: All fixes scan-verified and landed in `books/<id>/corrections/canonical.json` + `scan_checks/2026-11-25-m6.json` (`0` unmatched); `naoroji-p0074-appendix-b-row-collapse` promoted -> **`47/47` Assembly Key PASS (`0` stale, `0` open)**.
- **E2 Run (`$0.7383` <= `$1.50` cap; `10` pages)**: `famines-and-land-assessments` pp. 238–247 (`m6-e2-neon-v1`, `gemini-4-neon`, `10/10` complete) verified on 300-DPI scans and unified into one 2-column Appendix R comparative table (`tbl-017`, pp. 238–248, `24` body rows, `0` repeated mid-prose headers).
- **E3 Rehearsal (`$0.3884` <= `$1.00` cap; `m6-e3-rehearsal-v1` under `english-factories-india-1655-1660-vol-10`, `12` pp. = `6` clean controls + `6` real/planted defect pp. × `3` tiers; `$0.2048` v1 fenced-JSON debug + `$0.1836` clean v2)**:
  - `gemini-3.1-flash-lite-preview`: Recall `4/6` (`66.7%`), Clean FPR `4/6` (`66.7%`, `10` FPs), `$0.00070/p` batch (`$11.28` Flash / `$16.70` all) — unusable.
  - `gemini-3.8-flash`: Recall `5/6` (`83.3%`, missed un-totaled table digit swap `181,765->181,756`), Clean FPR `2/6` (`33.3%`, `3` FPs incl. diplomatic override `84,3000->84,300` & prior-hallucinated `Bhaṇḍarkar`), `$0.00106/p` batch (`$17.09` Flash / `$25.29` all) — too noisy.
  - **`gemini-4-hydrogen`**: **Recall `6/6` (`100.0%`, `8/8` individual defects), Clean FPR `0/6` (`0.0%`, `0` FPs anywhere)**, `$0.01178/p` live / **`$0.00589/p` batch** -> **`$95.00` batch** for `47` Flash-read books (`16,127` pp.) or **`$140.60` batch** for all `66` books (`23,867` pp.).
- **Decision (`D80`) & Stop Gate**: Tracked spend `$293.5413 -> $296.9638` (`+$3.4225`; `136` experiments); all 6 gates green. **STOPPING** before any broader E3 sweep; recommend a `~$1.38–$2.77` batch stratified `gemini-4-hydrogen` prevalence probe (`5–10` pp./book across `47` Flash books) before committing `$95`+.

## 2026-11-23 — Assembly audit and fixes, two-agent diagnosis + adversarial reviews (`D50`–`D53`, `$0.00`)
- **Question**: Why does each audit find new assembly defects, and can they be fixed with evidence rather than new special cases?
- **Setup**: Claude and Gemini diagnosed independently; findings verified on scans (`reviews/2026-11-23-assembly-quality-diagnosis.md`). New corpus counters (`validation/assembly_integrity.py`). Every compiler change measured with a whole-shelf before/after `BookAST` build; reviews by an adversarial Claude subagent, two Sonnet subagents and Gemini 4 Neon (sandbox copy, read-only).
- **Result** (verified after rebuilding all 66 editions): footnote spills fixed `21` (one more withdrawn, see D53); `suspected_severed_paragraphs` `173 -> 13`; margin notes recovered `37`; title-page titles restored `29`; `ast_content_blocks_missing` `9 -> 1` (an intentional D48 dedupe; the check is now id-exact); escaped `\n` `171 -> 0`; Dutt opening paragraph restored; 1,668 corrections all applying; stale sign-offs `0`. Adversarial review found 3 defects in the evening's own fixes; all fixed.
- **Decision**: D50 (agent rules), D51, D52 (anti-cruft + size ratchet), D53. Lessons in `HARD_WON_LESSONS.md` §8.

## 2026-11-23 — Wave 3 Stage-One Supersession: Beveridge Vol. I & II (`100.0` `machine_checked`, `$33.41` total)
- **Question**: Can the final `2` Stage-One heavy volumes (`comprehensive-history-india-v1` & `v2`, Henry Beveridge, 1862, d. 1863 — clear `PD-India+US+UK`) be upgraded from poor/modern DLI scans to camera-original Toronto Robarts JP2s (`comprehensivehis01beve`, `comprehensivehis02beveuoft`) and compiled to `100.0` `machine_checked`?
- **Canaries & Canonical Batch (`$33.4133`: canaries `$0.9803`, canonical `$30.8128`, D49 `$1.6197`)**: Stratified `10`-page canaries decisively favored `gemini-4-hydrogen` (`$0.3930` / `$0.4011`) over `gemini-3.8-flash` (`$0.0910` / `$0.0952`), which split ornate drop-caps, broke paragraphs at illustrations, and dropped small caps. Full canonical batches extracted `733` (`13` blank, `$14.1172`) and `876` (`16` blank, `$16.6956`) leaves (`0` failed); `d49-audit-v1` + visual scan inspection applied `30` (`12` canonical) & `33` (`20` canonical) anchored fixes plus `printed_as_read` scan checks (`p.313` Bruce's *Annals* Credit discrepancy; `p.742` overflow fn. `2`), raising both from `84.4`/`91.6` -> **`100.0` `machine_checked`** (`35` & `28` sections via `chapter_map.json`, `185` & `204` WebP plates).
- **Compiler Fix (`render_print_and_data.py:475,490`) & Verification**: Scoped Chromium's `TMPDIR` to `/tmp` when inherited `TMPDIR` > `50` chars (avoiding the 108-byte `sun_path` `SingletonSocket` abort) and bumped Chromium `--print-to-pdf` timeout `90s -> 300s`, yielding compressed Print PDFs (`36 MB` Vol. I, `39 MB` Vol. II). `validate-edition --strict-shelf` (`0` errors on both), `shelf` (`66` compiled: `33` `machine_checked`, `33` `community`; `24,491` pp., `1,322` tables), `doctor` (`ok=true`), and `./verify` all pass.

## 2026-11-23 — Wave 2 Stage-One Supersession (`6` Books -> `100.0` `machine_checked`, `$25.91` total)
- **Question**: Do the `6` Wave 2 Stage-One books clear India/US PD verification and reach `100.0` `machine_checked` after upgrading poor DLI/Google scans to clean Archive.org camera-original JP2s and fixing compiler/table edge cases?
- **Rights & Scans**: Cleared `A. C. Clayton` (d. `1956`; India life+60 `2017`) and `Harihar Das` (d. `1950`; India `<=2013`, UK `<=2023`, Foreword H. A. L. Fisher d. `1940`). Replaced poor scans on `lays-of-ancient-india` (`laysofancientind00dutt`), `brief-history-indian-peoples` (`briefhistoryofin00hunt`, 1907), `rig-veda-vedic-religion` (`rigvedavedicreli00clayiala`), `speeches-writings-sarojini-naidu` (`speecheswritings00naiduoft`, 1925 portrait frontispiece), and `life-and-letters-of-toru-dutt` (`lifelettersoftor00duttuoft`, 16 plates incl. upright `p.45` & `Cedars of Lebanon` MS `p.332–333`); kept grayscale `bub_gb_HMFw5dFAEK8C` for `letters-from-malabar`.
- **Quantitative Result & Spend (`$25.9055`: canaries `$1.6785`, canonical `$22.2630`, D49 `$1.9640`)**: `6/6` compiled to `100.0` `machine_checked` (`0` errors, `0` hotspots; shelf `64` books: `31` `machine_checked`, `33` `community`; `22,853` pages, `1,320` tables). Reclaimed `11.1 GB` via `akshara gc --apply` (`23 GB` free).
- **Pipeline Enhancements (`$0`)**: `apparatus_and_integrity.py` (`epigraph` in `FOOTNOTE_CALLOUT_CARRIERS`), `tables.py` (`per sq. mile` / `density` intensive header & grouping-brace blind-total normalization), and `book_ast.py` + `reports.py` (`chapter_map.json` multi-segment bindery signature reordering for Hunter 1907 signatures `P`/`Q`, plus up to 6-leaf prose-free plate stitch across Toru Dutt `p.330->335`).

## 2026-11-23 — Wave 1 Stage-One Re-Digitization (`7` books -> `100.0` `machine_checked`, `$41.17` total)
- **Question**: Can `akshara_new` v6 + D49 `audit-book` re-digitize all `7` clean-JP2 Wave 1 Stage-One books to `machine_checked` (`100.0`) with zero validator hotspots?
- **Setup & Runs**: `g4-hydrogen-batch-v1` on `india-what-can-it-teach-us` (`350` pp., `$7.87`), `indian-shipping` (`358` pp., `$6.52`), `modern-religious-movements-india` (`518` pp., `$9.57`), `people-of-india` (`682` pp., `$13.54`); `g38-batch-v1` on `life-in-an-indian-village` (`228` pp., `$0.66`), `while-sewing-sandals` (`362` pp., `$1.18`), `religion-of-the-veda` (`334` pp., `$1.83`). Followed by `d49-wave1-v1` (`gemini-4-neon`), review-sheet/3x PDF inspection, `chapter_map.json`, and anchored canonical corrections.
- **Quantitative Result (`$41.1675` canary+batch+D49)**: All `7/7` compiled to `100.0` `machine_checked` (`0` open hotspots; shelf `58` books: `25` `machine_checked`, `33` `community`; `20,907` pages, `1,308` tables). Verified `126` archival plates in `people-of-india` and portrait/architectural plates in `modern-religious-movements-india`, `indian-shipping`, and `life-in-an-indian-village` upright and unclipped (later Phase 0 scan audit found 3 inverted sideways plates in `while-sewing-sandals` pp. 68, 191, 244, corrected under `D63`).
- **Pipeline Fixes Landed**: `pipeline.py` (CSX `š`/`Š` guard), `scripts_and_orthography.py` (shared Indic punctuation `।`/`॥`/`॰`/`ऽ` across scripts), `validation/__init__.py` (`scan_checks` upgrade for `script_anomaly`, `suspected_text_omission`, `footnote_marker_mismatch`), `pdf_ingest.py` (`crop_normalized_bbox` preserving non-`upright` transpose on falsely pre-rotated pages), and `book_ast.py` (disabling landscape-bbox heuristic and upright-only caption forcing on rotated plates).

## 2026-11-22 — Wave 1 Stage-One Re-Digitization Canaries (`7` books, `$2.24` live)
- **Question**: Which `reader_profile` (`gemini-3.8-flash` `english_prose` vs. `gemini-4-hydrogen` `transliteration`/`indic_script`) best balances diacritic/script fidelity against cost across the `7` Wave 1 Stage-One upgrades?
- **Setup & Run IDs**: `10`-page live canaries per book (`canary-g38` and/or `canary-g4h`): `life-in-an-indian-village` (`g38`, `$0.0441`), `while-sewing-sandals` (`g38`, `$0.0540`), `india-what-can-it-teach-us` (`g38` `$0.0877` vs. `g4h` `$0.3811`), `indian-shipping` (`g4h`, `$0.3243`), `modern-religious-movements-india` (`g4h`, `$0.3947`), `people-of-india` (`g4h`, `$0.5374`), `religion-of-the-veda` (`g38` `$0.0736` vs. `g4h` `$0.3438`). Total spend: `$2.2407` (`90/90` active leaves extracted, `0` failed).
- **Findings & Reader Decisions**: Hydrogen won clearly on Max Müller's italic transliteration (`Par<i>g</i>anya`, `Pit<i>r</i>is`), Mookerji's Devanagari *Yuktikalpataru* footnotes (`p.55`), Farquhar's IAST glossary/abbreviations (`ā, ī, ṇ, Ś, ṛ`), and Risley's giant `2767x2861` Appendix III measurement table (`p.453`, `$0.2492`). On `religion-of-the-veda`, Flash preserved all `3` `ṇ` underdots in `Brāhmaṇa`/`Āraṇyakas` (p. 23) and `ṅ` in `Atharvāṅgirasaḥ` (p. 319) that Hydrogen dropped, so it switched to `english_prose` (`g38-batch-v1`); the other `6` keep their planned profiles (`4` Hydrogen, `2` Flash).

## 2026-11-22 — D49 Phase 3 Shelf-Wide Audit Across 35 Community Books (`$16.01` batch)
- **Question**: Does bounded-wave `akshara audit-book --batch` (`gemini/gemini-4-neon`, `d49-shelf-v1`) safely scale across all `35` remaining `community`-tier books within the `~$16.45` budget without introducing regressions or diplomatic drift?
- **Setup**: 3 concurrency-bounded waves with checkpoint crop audits: Wave 1 (`15` smallest, `$1.8117`), Wave 2 (`14` medium, `$4.2077`), Wave 3 (`6` heaviest, `$9.9939`), plus `$0.00` cached replays after hardening edge gates.
- **Quantitative Result (`$16.0132` Phase 3; `$17.9128` Phases 2+3 across `38` books)**: `35/35` completed (`0` failed); open hotspots `939 -> 833` (`-106`; `986 -> 857` combined); `180` kept (`114` Pass A, `66` Pass B), `0` dropped, `37` `printed_as_read` `scan_checks` (`227` kept / `38` checks combined); `15` rubric gains (`english-factories-vol-02` `77.0->85.0`, `palas-of-bengal` `80.2->86.4`, `eic-first-letter-book` `91.8->96.8`); **`5` books promoted to `machine_checked`** (`faridpur-1916`, `factories-vol-07/08/09`, `periplus`), raising shelf totals to `18` `machine_checked` / `33` `community` (`verified_tidy_observations`: `1,934 -> 3,148`).
- **Checkpoint Catches & Verification**: Wave 2 caught & `$0`-replayed unreduced `<unclear>` `outside_toks` substitution (`etheridge-1868` p. 98) and `"PAGE" -> heading` (`vol-02`/`vol-04`); Wave 3 caught & `$0`-replayed over-wide strip column shifts and clipped-edge `''` blanking (`madras-vol-i/ii/iii`). Final `./verify`, `validate-edition --all --strict-shelf`, `benchmark --corpus --diff-snapshot`, `size-budget` (`8`), and `doctor` all pass.

## 2026-11-22 — Post-Assembly Multimodal Self-Audit & 3-Book Canary (`D49`, `$1.90` batch)
- **Question**: Can Pass A (`BookAST` skeleton audit) + Pass B (450-DPI scan-crop adjudication) + Gate 3 (`ddmin` transactional compile/RelaxNG/EPUBCheck) resolve post-assembly hotspots safely without diplomatic drift or regressions?
- **Setup**: Implemented `akshara audit-book` ([`post_assembly_audit.py`](../src/akshara/extraction/post_assembly_audit.py), `840` LOC; `files_over_budget_count = 8`) with `gemini/gemini-4-neon` `--batch` (`thinking_level="low"`), 4-layer lock precedence, Hard Gates 1 & 2, and `7` offline `MockProvider` tests.
- **Quantitative Result (`$1.8996` batch across `d49-canary-v1`)**:
  - `vol-01-descriptive` (`$0.7027`): rubric `73.0 -> 80.0`, open hotspots `20 -> 7`, `13` kept (`2` Pass A, `11` Pass B: 2 collapsed tables + 9 `ī` mojibake fixes `Nīlgiris`/`Kashmīr`/`Bhīls`/etc.).
  - `early-history-of-india-1924` (`$0.5704`): rubric `78.8 -> 86.3`, open hotspots `14 -> 8`, `10` kept (`4` Pass A merges/captions, `6` Pass B: `p0100` table `1->0`, `Őaka -> Śaka`, `Kashmīr`, `Srīnivāsa`).
  - `vol-03-economic` (`$0.6265`): rubric `84.0 -> 84.0`, open hotspots `13 -> 9`, `24` Pass A fixes, `1` `printed_as_read` check (`p0059-b0013`), `0` dropped across all 3 books.
- **Visual Audit & Next**: 100% crop inspection caught & fixed consecutive `table_caption` overwrites (`TABLE I`..`XIII` kept in `BookAST`), Clarendon `·` decimal preservation (`27·64`..`51·59`), and `RECITATION` replay caching (`$0.00` replay verified). Remaining `35` `community` books estimate `~$16.45` `--batch` (`41` Pass A chunks, `559` Pass B crops); pausing at Phase 2 gate before `--all-community`.

## 2026-11-22 — Output-First 51-Book Corpus Audit & Re-Audit Remediation (`D47` + `D48`, `$0.00` spend)
- **Question**: Can deterministic, zero-hack Zone A compiler/validator upgrades eliminate cross-format assembly defects and post-`D47` edge-case regressions across all `51` compiled editions (`17,724` extracted pages, `177,672` blocks) at `$0.00` API spend?
- **Setup**: Full scan-vs-output audit + adversarial re-audit across Web, Hugo, EPUB 3, TEI P5 XML, Print PDF, Markdown, CSVs, and `ir/blocks.json`, followed by offline 51-book recompile (`0` provider imports, `0` book-specific literals, `files_over_budget_count = 8`).
- **Quantitative Result (`$0.00` spend)**: `ast_thead_rowspan_overflows` `5 -> 0`; `unlinked_ast_footnotes` `30 -> 21` (`43` stale `cont_map` mislinks blocked, `<sup>1,2</sup>` & seal callouts linked, `Gazetteer Vol. IV` p. 405 repeated header note deduplicated, `Vol. II` p. 114 Note 1 inferred); `ast_tables` `1,241 -> 1,242` (`guide-to-india-office-records-1919` 20-row *Court Minutes* table recovered -> `machine_checked`); `17 -> 0` plate-credit hijacks (`13` severed pre-plate sentences recovered); `23 -> 0` `:—`/`.)` margin-seam false merges; `30 -> 0` `B.C.`/`A.D.` Index links (`140,079` valid links kept); `8/8` mid-word OCR glitches caught & scan-fixed (`Go4t -> Goût`, `R1ja -> Rāja`, `str%1ta -> strata`, `Y0e-chi -> Yüe-chi`/`Hūna`); `52/52` `ġ`/`ħ`/`Ő`/`Ġ` slips flagged (`0` false positives); `0` stale proof pages.
- **Verification & Decision (`D47`–`D48`)**: `./verify`, `benchmark --corpus --diff-snapshot` (`ok=true`, `regressed={}`), `benchmark --exam --check`, `validate-edition --all --strict-shelf` (`51/51` RelaxNG + EPUBCheck `0` errors), and `doctor` (`ok=true`, `issues=[]`) all pass.

## 2026-11-21 — Wave 5A Complete: *Imperial Gazetteer* Vols. I–IV (*The Indian Empire*) (`$23.73` canonical)
- **Question**: Does sequential Wave 5A execution with the mixed profile (`english_prose` = `gemini-3.8-flash --batch` on Vols. I, III, IV; `transliteration` = `gemini-4-hydrogen --batch` on Vol. II) + `$0` scan-crop QA clear strict shelf/TEI/EPUB validation within budget?
- **Canonical Runs (`2,368` extracted / `26` blank / `0` failed across `2,394` leaves; `$23.7285` total)**:
  - `vol-01-descriptive` (`g38-batch-v1`): `607` Flash (`$3.2901`, `73.8%` cached), `15` sections, `52` fixes, `34` scan checks (`26` pp.) -> **`97.0 / 100`** (`community`).
  - `vol-02-historical` (`g4-hydrogen-batch-v1`): `587` Hydrogen + `27` `3.6-flash` (`$12.9556`, `3.4%` cached), `18` upright plates, `19` sections, `2` fixes, `75` scan checks (`45` pp.) -> **`96.8 / 100`** (`community`).
  - `vol-03-economic` (`g38-batch-v1`): `561` Flash (`$4.4444`, `72.0%` cached), `16` sections, `50` fixes (incl. `9` `ī -> ġ/ħ`/`Ṭ` & `p. 143`/`474` apparatus), `39` scan checks (`22` pp.) -> **`100.0 / 100`** (`machine_checked`).
  - `vol-04-administrative` (`g38-batch-v1`): `584` Flash + `2` `3.6-flash` (`$3.0384`, `73.2%` cached), `21` sections, `55` fixes (incl. `13` `ī -> ġ/ħ`, `4` specks, `pp. 418–419` headers), `25` scan checks (`23` pp.) -> **`100.0 / 100`** (`machine_checked`).
- **Verification & Decision**: `akshara shelf` (`51` compiled: `22` `machine_checked`, `29` `community`, `0` `blocked`), `validate-edition --all --strict-shelf` (`51/51` `valid=true`, `0` TEI/EPUBCheck errors), `doctor` (`ok=true`, `issues=[]`), `./verify` (`358 passed`), and GC (`35 GB` free) all pass. Watch for Flash `ī -> ġ/ħ` substitutions via a mandatory non-ASCII IR sweep before compiling.

## 2026-11-21 — Wave 5A Vol. III (*Economic*) 13-Page 2-Reader Canary (`Flash` vs. `Hydrogen`) ($1.22)
- **Question**: How do `gemini-3.8-flash` vs. `gemini-4-hydrogen` and the post-`D38–D45` pipeline perform on 1907 *Imperial Gazetteer* Vol. III (`imperialgazette03hunt`, `566` leaves, `500.0` median DPI, `0` JBIG2, `min_match=0.9946`, `C2`)?
- **Setup (`13` pages: `6,139,140,240,241,242,350,351,356,457,494,495,514`)**: `canary-flash-v1` (`13/13`, `0` failed, `78.3%` explicit cache hit, `deleted=true`, `$0.2828` live: `$0.0090/p` prose, `$0.0277/p` table) vs. `canary-hydrogen-v1` (`13/13`, `0` failed, Flash-routed arbiter, `$0.9396` live: `$0.0424/p` prose, `$0.0879/p` table; `3.5×` primary cost).
- **Preview Compile & External Gates (`--no-shelf`, `library/` untouched)**: Both `valid: true` (`0` errors, Rubric `80.5` Flash / `80.0` Hydrogen), `tei_all.rng` `0` errors, W3C `epubcheck` `0` FATAL/ERROR/WARNING, upright unclipped Bartholomew foldout `fig-001_p0006.webp` (`1.3 MB`), `$0` `review-sheets` clean (`7` / `6` items).
- **Scan-Crop Adjudication**: **`504/504` (`100%`) numeric tokens digit-identical** across all 8 table leaves (both kept printed 1907 quirks `1,14,847,322` p. 351 & `834` p. 457; Flash kept raised `·` on p. 495 where Hydrogen normalized to `.`). Diacritics **`118/119` (`99.2%`) identical** (sole diff p. 241: print `ghāti`, Hydrogen right, Flash added `ghātī`). Hydrogen won cleanly on table/continuation structure: merged `TABLE II` (`350->351`) into 1 74-row CSV vs. Flash split; detected `p. 514` `rotated_ccw_90` + aligned 9 cols vs. Flash `rotated_cw_90` + shifted header; typed `TABLE` headers as `table_caption` vs. Flash `heading` (spurious chapters); stripped cell dot leaders; caught 3 prose continuation flags; linked `p. 495` `<sup>*</sup>` table callouts.
- **Decision (Pending Owner Choice)**: Projected Vol. III `--batch`: Flash `~$2.60–$3.40` (Wave 5A `~$11–$14` pre-`2027-01-01`) vs. Hydrogen `~$10.75–$14.00` (Wave 5A `~$44–$56`). Pausing for Bhuvanesh's reader selection before full Vol. III `--batch`.

## 2026-11-21 — Stage 0–1 Live Pre-Flight Canaries (Live Flash, Batch Flash, Live Hydrogen) ($0.52)
- **Question**: Do Stage 0–1 + `D38–D45` changes (Explicit Context Caching, Batch+Cache, Flash-routed `continuation_arbiter`, `1200px` arbiter thumbs, preview compile, `$0` review sheets) pass end-to-end before new canonical books?
- **Live Flash (`preflight-s1-flash-live`, `faridpur-1916` pp. `92,154,155,156`)**: `4/4` extracted (`71` blocks, `110.3s`), `$0.086624` (`page_extract` `$0.050992`), `7,999/10,209` (`78.4%`) explicit cache hit on all 4 pages, `context_cache.json` `deleted=true` (`ttl=14400`); `--no-shelf` preview compile `is_preview=true` (`rubric_score=75.0`, `library/` untouched).
- **Batch Flash (`preflight-s1-flash-batch`, same 4 pages, `--batch`)**: `4/4` extracted (`71` blocks, `478.65s`), `$0.061530` (`page_extract_batch` `$0.029504`), `batch_job.json` `complete=true`, `7,999/10,209` (`78.4%`) explicit cache hit on all 4 pages, `context_cache.json` `deleted=true` (`ttl=172800`).
- **Live Hydrogen (`preflight-s1-hydrogen-live`, `punjab-wilson-1910` pp. `53,54,57,58`)**: `4/4` extracted (`115` blocks, `111.72s`), `$0.370669` (`implicit_prefix_only`), `continuation_arbiter` routed to `gemini-3.8-flash` (`3` pairs, `$0.016384`), `4` arbiter thumbs `709×1200` (`1200px` max), `$0` `review-sheets` rendered `5` open hotspots.
- **Disk, Deployment Guards & Verdict (`PASS`)**: `akshara gc --prune-archive-cache --apply` reclaimed `8,530.6 MB` (`akshara_new` `20G -> 12G`); `akshara_proofing` `.assetsignore` (`15,758 -> 76` deployed assets, 6/6 gates) + `--book` sync and `akshara_site_v2` `_should_skip_edition` verified; total live spend `$0.5188` — cleared for new canonical runs.

## 2026-11-19 — Wave B GC & Wave C completion (`vol-02`, `vol-08..vol-10`; 12/12 English Factories compiled) ($8.25)
- **Wave B Cleanup**: `akshara gc --apply` reclaimed `20,691.70 MB` (`28` Wave B + Neon render/batch artifacts).
- **Wave C Canonical Batch (`g38-batch-v1`, `$8.2477` total, `1,666` leaves, `0` failed after 1 live resume on `vol-02` `p. 318`) + `$0` Scan-Crop Audits**:
  - `vol-08` (`$1.8144`, `400` extracted, `6` blank): `10` annual sections (`chapter_map.json`), `2` upright plates, `2` fixes (`p. 77` `ennemies`, `p. 210` `Wazīr`/`Mahmūd Taqī`), `4` scan-checked compositor variants -> **`100.0` `machine_checked`**.
  - `vol-09` (`$1.8734`, `368` extracted, `6` blank): `8` annual sections (`chapter_map.json`), `2` upright plates, `2` fixes (`p. 56` `<sup>1..4</sup>`, `p. 70` Cyrillic `объaccordation`), `5` compositor variants, plus `øØ`/`åÅ` added to `TRANSLITERATION_LATIN` (`scripts_and_orthography.py`) for Danish `De Dansk-Østindiske Koloniers Historie` (`p. 264`) -> **`100.0` `machine_checked`**.
  - `vol-10` (`$2.0849`, `450/450` Flash, `6` blank): `33` TOC-sliced sections, `2` upright plates, `8` fixes (`p. 243` `совмеabouts`, `p. 262` `часть`, `p. 312` `Mħrza`, `p. 431` 2-col refs `list_item`, `p. 444` `Lahrībandar`), `12` scan-checked pages (incl. `p. 366` compositor-omitted fn. `1`) -> **`100.0` `community`** (`1` harmless p. 269 control-char note).
  - `vol-02` (`$2.4750`, `430/430` extracted): `7` annual sections (`chapter_map.json`), `1` upright Ormus map, `18` scan-verified fixes (`p. 279`, `p. 303`, `p. 316`, `p. 335`, `p. 346` 4-col total row, `p. 382` `негоes`, `p. 397` `Dabhoi`, `p. 403` 10 blocks), `7` compositor variants -> **`87.0` `community`** (`tdl.46404` bitonal scan has ~28 physically washed-out/occluded leaves preserved honestly per `D32`, documented in `dossier.md`).
- **Portfolio Check**: `akshara shelf` & `status` (`47` compiled: `20` `machine_checked`, `27` `community`, `0` `blocked`, `$138.1898` total spend); `validate-edition --all --strict-shelf` (`47/47`), `doctor` (`ok: true`), and `./verify` (`314` offline tests) all pass.

## 2026-11-19 — Gemini 4 Neon full 54-page exam (tuning + held-out) & Gemini Decision 1 probe ($5.26, D36)
- **Question**: Does `gemini-4-neon` (`$3/$15`, 2× Hydrogen) beat Hydrogen on `exam-v1`, and where does `gemini-decision-1` (`$0.10/1M in`, `$0 out`, `v1beta/decisions`) help?
- **Neon Full Exam (`exam-g4-neon-tuning` `$2.6471` + `exam-g4-neon-heldout` `$2.5962` = `$5.2433`, `54/54` pp., `thinking_level=low`, `0` failed; `g4-neon-exam-v1`)**: All 54 vs Hydrogen (`$2.42`): char `0.38%` (406) vs `0.58%` (629), special_char `3.91%` (105) vs `3.96%` (106), **markup `10.05%` (208) vs `17.64%` (375)**, table_cell `3.29%` vs `2.76%`, numeric `1.45%` vs `1.06%`, spurious added accents `23` vs `19`. Held-out 27 confirmed char (`0.32%` vs `0.59%`), markup (`14.55%` vs `15.83%`), and numeric cells (`1.00%` vs `1.67%`); 31 identical-scan current-book pp.: char `0.27%` vs `0.49%`, markup `5.18%` vs `9.84%`.
- **Decision 1 Probe (`$0.0148`, 125 calls)**: Table detection `100%` (`54/54`), diacritics `96.2%` rec / `77.8%` acc, plates `90.7%` acc; failed orientation (`67.5%`, 40 rotated scans), single-page continuations (`72–74%` acc, `44–58%` rec), and micro-glyph diacritic choice (`54.8%`, `17/31` at `ultra_high`).
- **Decision (D36)**: Switched default `complex_rescue_model` in `pipeline.py` & `maintenance.py` from `gemini-4-argon` to `gemini-4-neon` (better fidelity + 25% cheaper than Argon/Carbon after Dec 1's `$4/$20` jump); kept Flash/Hydrogen as bulk defaults; skipped `gemini-decision-1` integration.

## 2026-11-19 — Wave A GC, Vol. 2 source fix, and Wave B (`vol-05..vol-07` at 100.0) ($5.97)
- **Wave A Cleanup & Vol. 2 Re-point**: `akshara gc --apply` reclaimed `20,059.73 MB` (`24` Wave A render/batch artifacts). Updated `english-factories-india-1622-1623-vol-02` (`book.toml`, `dossier.md`, `tests/test_corpus_harness_invariants.py:665`) from `englishfactories02fost` to `tdl.46404-the-english-factories-in-india-1622-1623-a-calendar-of-documents-in-th`; `fetch-archive` + `triage-pdf` verified `430` pp., `0` JBIG2 pages, `533.1` median DPI, `min_match 0.9989`, `complexity_class C1` ready for Wave C.
- **Wave B Canonical Batch (`g38-batch-v1`, `$5.9662` total, `failed=0`) + `$0` Scan-Crop Audits**: Added annual `chapter_map.json` slicing, scan-crop `corrections/canonical.json` (`applied`/`unmatched=0`), and `scan_checks/2026-11-19.json` across `vol-05` (`$2.1948`, `8` sections, `4` fixes, `10` check pp. -> `100.0` `machine_checked`), `vol-06` (`$1.9145`, `9` sections, `3` fixes incl. upright CCW 90° `p0006` tomb plate, `10` check pp. -> `100.0` `community` with `1` harmless p. 314 `\x00` review item), and `vol-07` (`$1.8569`, `9` sections, `8` fixes incl. CJK `無料` -> `indicoes` + `<sc>` drop-caps, `9` check pp. -> `100.0` `machine_checked`).
- **Portfolio Check**: Built `shelf` & `CATALOG_STATUS.md` (`43` compiled: `18` `machine_checked`, `25` `community`, `$124.6988` total spend); `validate-edition --all --strict-shelf` (`43/43` valid), `doctor` (`ok: true`), and `./verify` (`308` offline tests) all pass.

## 2026-11-18 — Two-pair-of-eyes invariant audit (H1–H4) & 37-edition $0 recompile ($0.00, D33)
- **Hypotheses & Audit**: Audited four harness failure classes across the 54-page exam + 37 compiled books (`H1` adjacent split inline tags, `H2` dehyphenation prefix/compound rules + `prior_reeval` + cross-page `[[FOLIO]]` placement, `H3` scoped binder/brace/subheader guards, `H4` `I. 1.` / `PRELIMINARY REMARKS` / `BIOGRAPHICAL SKETCH` / `I.—` / `(2)` lookaround section invariants + dead `"Active"+"rvice"` removal).
- **Changes & Tests (`$0.00`)**: Updated [`tags.py`](../src/akshara/core/tags.py), [`corrections.py`](../src/akshara/proofing/corrections.py), [`prompts/page_extract.md`](../prompts/page_extract.md), [`line_wraps.py`](../src/akshara/extraction/line_wraps.py), [`normalize.py`](../src/akshara/extraction/normalize.py), and [`book_ast.py`](../src/akshara/compiler/book_ast.py); added [`tests/test_corpus_harness_invariants.py`](../tests/test_corpus_harness_invariants.py) (`297` offline tests passing, exam guard holding with `0` class regressions).
- **Corpus Impact (`$0.00`)**: Synced all `10` `verify_hotspots` + `23` `scan_checks` ledger hashes and recompiled all `37/37` editions cleanly (`0` split same-style tags across all 37 ASTs down from `1,365`, `0` stale proof pages; Smith `sec-04` Ch. I -> `88.8` Rubric, Naoroji 1887 `BIOGRAPHICAL SKETCH` + `I.—` essays + Grant Duff `(2)` p. 583 -> `89.4`, Rammohun `Preliminary Remarks`).

## 2026-11-18 — English Factories Vols. I–II (1618–1623) completion & 37-edition D32 hardening (`$4.00` batch reads; `$0.00` audit)
- **Runs**: Completed `english-factories-india-1618-1621-vol-01` (`g38-batch-v1`, `438` leaves: `435` `gemini-3.8-flash`, `3` blank, `0` failed; `$2.4051`) and `english-factories-india-1622-1623-vol-02` (`g38-batch-v1`, `374` leaves: `367` Flash + `1` `gemini-3.6-flash`, `6` blank, `0` failed; `$1.5993`), then cleanly halted the batch loop before `vol-03`. Note: both Foster Record-Type editions still await hotspot/scan triage (`54.0` / `55.5`, `recommended_gate="blocked_draft"` blocked on `akshara publish`); additionally IA scan `b29352678_0002` extracted under `vol-02` is Wellcome's 1665–1667 volume (`dossier.md` noted).
- **Zero-Trust Corpus & Compiler Hardening (`$0.00`, D32)**: Three adversarial audit subagents + targeted fixes hardened anti-Goodharting (`_SCAN_CONFIRMED_UPGRADES` narrowed; `page_text_sha256` enforced and backfilled across `23/23` `scan_checks/` books; `105` deleted boilerplate entries pruned in `loveday-1914`), restored `eic-first-letter-book-1600-1619` paleography (`628 -> 59` genuine edits), fixed `BookAST` TOC/chapter slicing & `(a)`..`(z)` + table-interleaved apparatus (`naoroji-1887`, `naoroji-1918`, `early-british-dutt`, `loveday-1914`, `musalmans`, `palas-of-bengal`, `peishwas`, `etheridge`), visually verified 29 plate crops across 4 books, gated `stage_public_library` against `"blocked_draft"`, and fixed D31 resume/`archive_originals`/JBIG2/`hotspot_verifier` edge cases.
- **Verification**: Recompiled all `37` editions (`13` `machine_checked`, `24` `community` [`3` `blocked_draft` on publish gate], `37/37` `validate-edition --all --strict-shelf` passing), reclaimed `34.48 GB` via `akshara gc --apply`, `doctor` clean, `./verify` passing (`293` tests).

## 2026-11-17 — Buchanan *Journey from Madras* Vol. III (1807) extraction, gatefold `64k` rescue & scan audit (`$16.30`, approved)
- **Run**: `g4-hydrogen-batch-v1` (`gemini-4-hydrogen --batch`, `596` leaves on JP2 `.originals.pdf` [`min_match=0.9675`, `160` blot leaves rescued] -> `570` extracted [`568` Hydrogen, `2` `gemini-3.6-flash` on `pp. 13 & 121`], `26` blank skipped, `0` failed; `$16.3003`), completing the 3-volume 1,670-leaf 1807 Buchanan trilogy.
- **Gatefold `MAX_TOKENS` Rescue (`pipeline.py`)**: Unfolded 130-row × 33-col Mangalore Sea-Customs gatefold ledgers (`pp. 11 & 15`, `~4,290` cells / `~55k` JSON tokens) overflowed `32,768` output tokens; added `max_output_tokens=65536` (`max_tokens_64k_retry`) + Step A3 2-band inter-line split + resume deduplication, extracting `p. 11` (`129/129` rectangular 37-col rows) and `p. 15` intact on Hydrogen.
- **Compiled Edition & Scan Audit (`$0`, D30)**: All `11` divisions (`Frontmatter`, `CONTENTS`, `CHAPTER XIV`–`XX`, `APPENDIX` `pp. 529–559`, `GENERAL INDEX` `pp. 561–596`), `70` tables, `21` WebP copperplates, `338` prose joins (`25/25` Structural, `25/25` Apparatus, **`78.0 / 100` Rubric**, `0` post-compile errors). Visually checked all `42/42` accent-drift words (`scan_checks/2026-11-17.json` — **`83/83` = `100%` authentic 1807 print across Vols. I–III**), fixed 4 paper specks + p. 15 rule-burr + 3 Stage-3-caught `3.6-flash` total-row slips (`pp. 13 & 121`), and added Bahadury `Pagodas | Fanams | Anas` (`1:10:16`) currency validation + `GENERAL INDEX`/`APPENDIX` slicing + upright sideways Stage-3 cropping.

## 2026-11-16 — Buchanan *Journey from Madras* Vol. I (1807) clean JP2 + Hydrogen redo & scan audit (`$8.65`, approved)
- **Run**: `g4-hydrogen-batch-v1` (`gemini-4-hydrogen --batch`, `476` leaves on JP2 `.originals.pdf` -> `457` extracted 100% by Hydrogen, `19` blank/tissue skipped, `0` failed, `0` fallbacks; `$8.02` batch + `$0.19` same-reader `max_tokens` retry + `$0.19` blind totals + `$0.25` Stage 4 arbiter = `$8.6484`), replacing legacy `60.0/100` JBIG2 + 21-Qwen-page import.
- **Compiled Edition**: All 9 divisions (`Frontmatter`, `INTRODUCTION`, `CONTENTS`, `CHAPTER I`–`VI`), `43` statistical tables, **`37` cropped WebP copperplates & folding Route Map** (vs `0` in legacy), `316` cross-page prose joins (`25/25` Structural, `25/25` Apparatus, `23.4/25` Orthographic, **`81.4 / 100` Rubric**, `0` post-compile errors).
- **Camera-JP2 Scan Audit (`$0`, D30)**: Visually verified all `26/26` accent-drift words on `.originals.pdf` — all 26 are unaccented in the 1807 print (`scan_checks/2026-11-16.json`; **`41/41` = `100%` across Vols. I & II**); confirmed authentic 1807 `Beü Cullu` (p. 167) and `Para Brahmă` (breve) vs `Brahmā` (macron) vs `Brahmá` (pp. 178, 350); fixed p. 51 paper speck (`Ghàts. -> Ghats.`) and p. 144 botanical category `rowspan`s (`Fruits.` `4`, `Roots and Leaves.` `18`).
- **Engine Upgrades**: Exempted pure plate/map leaves (e.g. p. 21 folding Route Map, p. 64 Plate II) from `suspected_text_omission` (`apparatus_and_integrity.py`) and normalized unit-dot cell splits (`['', 'lb. 58']` vs `['lb.', '58']`) in `totals_cells_materially_disagree` (`tables.py`).

## 2026-11-16 — Buchanan *Journey from Madras* Vol. II (1807) canonical extraction & scan audit (`$11.49`, approved)
- **Run**: `g4-hydrogen-batch-v1` (`gemini-4-hydrogen --batch`, `598` leaves on JP2 `.originals.pdf` -> `584` extracted 100% by Hydrogen, `14` blank/tissue skipped, `0` failed, `0` fallbacks; `$10.33` batch pages + `$0.45` blind totals + `$0.23` Stage 4 multi-shard arbiter = `$11.0055`) + `surgical-verify-v1` (`33` 450-DPI surgical crops across `28` pages = `$0.4882`).
- **Compiled Edition**: All 9 divisions (`Frontmatter`, `CONTENTS`, `CHAPTER VII`–`XIII`), `64` statistical tables, `22` cropped WebP copperplate figures (`fig-001`..`fig-022`), `407` cross-page prose joins (`25/25` Structural, `25/25` Apparatus, `post_compile_validation` `0` errors).
- **Camera-JP2 Scan Audit (`$0`, D29/D30)**: `33/33` (`100%`) surgical hotspot blocks confirmed full-page Hydrogen beat ABBYY OCR on every single number (`2800` p. 115, `7000` p. 118, `140` p. 132, `174` p. 140, `141` p. 167, `4 198/1000` p. 173 — sole verifier proposal `2800 -> 2500` on p. 115 rejected after scan check). Visually checked all `15/15` accent-drift tokens (`scan_checks/2026-11-16.json`), repaired 2 paper-speck false accents (`Vishńu -> Vishnu` p. 170, `Alvangherì -> Alvangheri` p. 449) and p. 333's 16-col header `rowspan`, and declared Greek (`p. 413` Homer).
- **Engine Upgrades**: Stripped `- - - - page` TOC leaders (`book_ast.py`) and normalized hyphen-leaders/fifths-sixths/cell-splits in `totals_cells_materially_disagree` (`tables.py`), cutting false blind-total flags `11 -> 1` and raising Rubric `54.0 -> 75.0` (`community`, `22` pages re-read against scan).

## 2026-11-16 — Qwen 4 (`qwen4-max`) bake-off on `exam-v1` tuning half (`$0.98`, approved)
- **Question**: Does newly launched `qwen4-max` (`thinking_level="low"` -> `reasoning_effort="low"`) fix Qwen 3.x's ~20–50% diacritic corruption and beat Gemini on the 27-page `exam-v1` tuning split?
- **Runs**: `workspace/experiments/exam-v1/exam-qwen4-max-tuning` via `openrouter/qwen/qwen4-max` (`$0.0553` p. 3 smoke + `$0.8687` remaining 26 pages = `$0.9240` ledger total; 53–77% implicit cache hits; `26/27` extracted, `1` `fail_closed` on sideways 279-cell `donor-naoroji-poverty-p0501` from twice-repeated `SCHEMA_INVALID`).
- **Result vs Qwen 3.x & Gemini (27 tuning pages)**: Massive generational leap over `qwen3.7-flash` / `qwen3.8-flash` (char `2.71%` [`0.61%` on 26 extracted] vs `21.1%`/`45.5%`; special-char `4.65%` vs `22.4%`/`49.2%`; markup `16.3%` vs `64.7%`/`52.4%`). Beats `gemini-4-hydrogen` on `indic_or_arabic_script` (`0.39%` char / `3.94%` special vs `1.05%` / `9.54%`), markup (`11.35%` vs `13.81%` on 26 pp.), and continuation flags (`20.7%` vs `55.8%`).
- **Why Gemini stays primary**: Across 761 accented words on the 26 extracted pages, `qwen4-max` still missed/altered `8.15%` (`62/761`) vs `gemini-4-hydrogen` `4.47%` (`34/761`) and `gemini-3.8-flash` `6.44%` (`49/761`). On tables (`57.5%` numeric cell error vs Hydrogen `0.66%`, Flash `7.71%`), it failed schema on Naoroji p. 501 and misread old-style `0` as `'o'` 16x on Alberuni p. 225; and with no Batch API yet (`~$0.034/pg`), it costs ~1.7x Hydrogen `--batch` and ~4.5x Flash `--batch`.
- **Decision**: Keep D9/D28 (`gemini-4-hydrogen` / `gemini-3.8-flash` primary); skip held-out half for now; note `qwen4-max` as top non-Google witness for Indic/Perso-Arabic script and re-evaluate when `qwen4-flash` / Batch lands.

## 2026-11-16 — Flash `thinking_level="medium"` probe on Buchanan Vol. II: rejected (`$0.48`, approved)
- **Run**: `workspace/experiments/journey-from-madras-vol-ii/canary-flash-medium` (`gemini-3.8-flash`, `thinking_level=medium`, same 10 pages).
- **Result**: halted at ceiling with only `6/10` pages completed (`$0.4810` vs Hydrogen's `$0.5427` for all `10/10`). Flash `medium` spiraled to `11,574` thinking tokens on a 7-line TOC (`p. 7`, `$0.0481` vs Hydrogen `$0.0315`), hit `16k` `MAX_TOKENS` truncations on all 4 table pages (`$0.318` wasted), and still misread `154¼`->`154½` on `p. 384` (though prose `p. 43` `Vírika`, `p. 8` `Kiriim`, and `p. 7` `toc_entry` improved).
- **Decision**: reject `thinking_level="medium"` on `gemini-3.8-flash`; `gemini-4-hydrogen` (`low`) is faster, more reliable on tables, and comparable in real cost once Flash's `MAX_TOKENS` retries are counted.

## 2026-11-16 — Buchanan *Journey from Madras* Vol. II (1807) canary: Hydrogen beats Flash 9:0 (`$0.71`, approved)
- **Runs**: `workspace/experiments/journey-from-madras-vol-ii/canary-{flash,hydrogen}` (`$0.1624` + `$0.5427`), 10 pages (`7,8,14,34,43,278,333,384,506,592`) on JP2 `.originals.pdf` (`min_match=0.9821`).
- **Scan check**: Hydrogen right on all 9 substantive disagreements: p. 333 Flash merged column rule (`47,35 | 2 8 1` -> `47,352 | 8 1` x4); p. 278 Flash misread `10¾`->`10 1/2` & `8½`->`8 3/4`; p. 384 `154¼`->`154½`; p. 43 Flash dropped accent on `Vírika`; p. 8 `Kiriim`->`Kirïim`; p. 7 TOC `[heading]` vs `[toc_entry]`; p. 592 Flash injected `┐│├┘` box-drawing art mid-sentence vs Hydrogen `[list_item]`.
- **Quirks found**: Hydrogen emits vertical en-fractions on p. 592 as `91<sup>1</sup><sub>4</sub>` (no slash -> `9114` in plain text and false footnote callout flag); p. 506 multi-column `£ | s. | d.` sums exact (`£3 10s. 8¾d.`) once `12d`/`20s` carries are applied; continental decimal commas (`8,715`, `4,8639`).
- **Decision**: keep `reader_profile = "transliteration"` (`gemini-4-hydrogen`) for Buchanan Vols. I & II.

## 2026-11-15 — Smith full read, hotspot pass and scan review (`$4.76`: read $3.27, hotspots $1.49, approved)
- **Read**: `g38-batch-v1`, Flash batch, 575 pages, none failed; 16 vetoed pages fell back to 3.6-flash.
- **Found**: a second CSX mojibake variant (`PŁros`, `Mahmšd`) on 17 pages, now vetoed; the hotspot verifier called
  360 of 368 close-ups "confirmed" although many disagreed (D29, fixed; honest count 102).
- **Scan review**: 47 corrections, all checked on the scan; of 105 drift words only 7 were reading slips, 98 are
  the printer's own spellings (recorded as `scan_check` evidence, D30). Unnumbered notes heading a page now join
  the previous note across plates. Score 54.8 -> 74.8 (community); 14 review items open.

## 2026-11-14 — Smith *Early History of India* (1924) canary: Flash beats Hydrogen on this book (`$0.64`, approved)
- **Runs**: `workspace/experiments/early-history-of-india-1924/canary-{hydrogen,flash}`, same 10 content pages.
- **Result**: accent disagreements checked on the scan, Flash right 20, Hydrogen right 10. Hydrogen added marks the
  book's simplified transliteration omits and fixed a misprint (`Rāmesvarum`); Flash dropped a few printed marks.
- **Lesson**: D28's "Hydrogen for transliteration" is a default, not a law. Simplified-IAST books need a two-reader
  canary; the book overrides `primary_model` to Flash (dossier has the details).

## 2026-11-14 — Claude bake-off on the exam (`$11.49`, approved by Bhuvanesh)
- **Question**: do Claude models read the 54 hard pages better than Gemini (D26 reader, effort low, primary read only)?
- **Runs**: `exam-claude-haiku55` $0.15, `exam-claude-sonnet55` $2.68, `exam-claude-opus55` (native strips) $5.30,
  `exam-claude-opus55-page` (one downscaled image) $3.35; probes $0.01. All 54 pages read by each, none failed.
- **Result** (char / special / markup / numeric cells): Hydrogen 0.58 / 3.96 / 17.6 / 1.1%; Sonnet 1.63 / 8.22 /
  14.9 / 38.9%; Opus single image 2.20 / 12.4 / 15.9 / 13.4%; Opus strips 7.84 / 16.0 / 21.5 / 33.2%; Haiku 3.89 /
  15.7 / 43.7 / 44.2%. No Claude reader beats Hydrogen or Flash on letters or accents; Sonnet beats both on markup
  and block types (4.2% vs Hydrogen 14.5%).
- **Why**: not modernisation — Opus changed or stripped accents on 33 of 1,531 accented words (Hydrogen 43). It
  leaves text out: 119 accented words missing (Hydrogen 19), and once wrote "Standard–1663 rows" in place of a
  ~50-row table. Effort low gave zero thinking tokens on every page. Strips made Opus worse (it stopped early and
  mislocated boxes), so the single image is the better way to show pages to Claude.
- **Decision**: D27 — Claude supplies no text; strips are no longer the default. Next test, if wanted: Opus at
  effort high on the tuning half (thinking on), single image.

## 2026-11-14 — Akbar editions rebuilt from stored evidence (`$0`)
- **Why**: D22 switched the table adjudicator off, but its saved rewrites of Akbar-to-Aurangzeb pp. 151, 285 and
  India-at-the-Death-of-Akbar p. 149 were still live (e.g. `Acces-sion.`, leader dots dropped, `'` -> `’`).
- **How**: re-ran both `g38-batch-v1` runs with providers that refuse every call; ledgers unchanged (372, 422 entries).
  The attempt found two resume bugs that would have paid again (no-note table re-reads; unsaved totals strips), fixed.
- **Result**: the three pages are Flash's reading again (no figure differed); split italics mended (`Tabakat-i-Akbari`,
  `Hobson-Jobson`, `Barbosa`, `Houtman`); several compounds restored (`hill-country`, `water-supply`); a multi-hyphen
  wrap rule fixed after it produced `land-measure-ment`. Library recompiled locally; nothing published.

## 2026-11-14 — JBIG2 masks in Internet Archive PDFs swap digits (`$0`)
- **Question**: does Gemini's claim hold that Dutt's PDF hides a JBIG2 mask that changed figures?
- **Result**: yes. Every page of every IA-derived PDF here has a 1-bit `/JBIG2Decode` soft mask. Against the raw
  camera JP2 (same 1,283 x 2,100 px), the PDF draws 15,048 for printed 15,043 (p. 314) and ten wrong figures on
  p. 316. The 2026-11-13 entry below compared two renders that both drew the mask; the originals PDF renders
  the print correctly. Batch JPEG Q92 is real but not shown to cause Naoroji's `65*82` (22 other JPEG pages read
  276 raised decimals correctly).
- **Decision**: D23 — masked pages refused at extraction; Dutt repointed; exam and table-check donor pages to be
  rebuilt from JP2s.
- **Exam rebuilt** (`benchmarks/exam/rebuild_donor_scans.py`, a few MB from archive.org): all 23 donor pages now
  carry their camera leaf (correlation >= 0.99). Keys re-checked where they differ from archive.org's OCR by a
  JBIG2-type swap, on old vs new images: only Dutt p. 314 held mask values (15,048 -> 15,043; 82,608 -> 32,608).
  Stored outputs were read from the masked pages, so the rescored baselines are slightly worse; Phase 2 re-reads.

## 2026-11-13 — Better-scan test for Dutt *Famines* (`$0`, download approved)
- **Question**: do archive.org's original camera images (`cu31924022938264_jp2.zip`, 139 MB) resolve Dutt's 3-vs-8 figures?
- **Result**: no. The originals are 1,283 x 2,100 px, the same images already inside the PDF; p. 316 crops are identical. `book.toml` left unchanged (the build was run without repointing the source).
- **Decision**: the contested Dutt figures stay `<unclear>`/unsettled until a person checks a physical copy or another scan (HathiTrust, Google Books). Check `original_px` before fetching originals for other books.

## 2026-11-13 — Re-reads of Dutt *Famines* and Naoroji *Poverty* with Flash (`$5.10`, approved)
- **Runs**: `workspace/experiments/{famines-and-land-assessments,poverty-and-un-british-rule}/g38-batch-v1`; $1.88 and $3.23 (Flash batch $1.11 + $3.02; gemini-4-argon table adjudicator $0.76 + $0.21, unbudgeted). All pages read; both halted at their ceilings in Stage 2.5.
- **Result**: 99.8% word agreement with the library editions. New readings fix line-break hyphens and a few words and mark `<unclear>`; new Naoroji writes `*` for the raised decimal point 60 times (old edition: 886 correct `·`).
- **Bug**: BEL control character in model output broke EPUB; now removed and flagged at entry.
- **Decision**: D21 — library editions kept; previews only.

## 2026-11-13 — Accent check on real pages and two prompt rules (`$2.05`, approved)
- **Accent check** (`benchmarks/accent_check/`, $1.15): 20 accent-dense pages (Palas 12, Periplus 8), both readers; 33 accent disagreements in ~838 marked words, checked on scans: Hydrogen right 19, Flash 12, 2 unverified. Periplus 6-0 Hydrogen; Palas 13-12.
- **Prompt rules** (`flash-rules`, $0.88 + $0.03 repeat): inscription block-type errors 28/14 -> 0 (tuning), 15/0 -> 0 (held-out); table rule within noise.
- **Noise mode seen**: Flash flipped anusvara `ṁ` -> `ṃ` for a whole page once (p. 79 accents 38); a repeat read it correctly (12).
- **Decision**: D20 — Mughal Administration to Flash; Hydrogen stays for Palas and Periplus; both rules kept (inscription proven, table not proven).

## 2026-11-13 — First real Hydrogen batch re-read: Mughal Administration (`$1.48`, approved)
- **Question**: does the batch path work end to end with Hydrogen, and does Hydrogen improve a lightly accented book (0.6% marked words, profile `transliteration`)?
- **Run**: `workspace/experiments/mughal-administration/g4-hydrogen-batch-v1` (experiment; preview build only, library untouched). 88 pages read, 4 blank, 0 failed, 641 s; $1.45 pages + $0.03 continuation checks (Flash live read of the book: $0.56).
- **Result**: vs the Flash run, only 6 words differ in accents (Hydrogen dropped 4 printed marks, e.g. `jotedār`, `rākumat`; added 1). The other 364 word differences are mostly line-end hyphen joins and apostrophe style. Bug found: Hydrogen wraps footnote labels as `"*"` or `<sup>*</sup>`, breaking 3 callout links; fixed in `normalize.py` (preview review items 4 -> 1, rubric 90.8 -> 99.8).
- **Decision**: keep the Flash edition of this book; the batch path is sound. D17.

## 2026-11-13 — Table check on real books, Flash vs Hydrogen (`$1.74`, approved)
- **Question**: does Hydrogen's table lead on the exam (D16) hold on table pages from the table-heavy books?
- **Setup**: 20 table pages (Naoroji 8, Akbar to Aurangzeb 6, Dutt *Famines* 4, Opium 2; no exam page or neighbour), chosen by `benchmarks/table_check/select_pages.py`; both readers, primary read only, exam settings (`read_pages.py`). Flash $0.46, Hydrogen $1.28.
- **Result**: 1,930 aligned cells, 92% identical. Every figure disagreement checked on the scan (`benchmarks/table_check/adjudication.json`): figures misread Flash 2, Hydrogen 10 (9 of them on one low-resolution Dutt scan, reading 8 where the printed totals need 3); figures on the wrong row Flash 10 (section heads merged, as on exam Dutt p. 314), Hydrogen 2.
- **Decision**: no reason to pay 2.7x for tables; the `tables` profile stays on Flash (D17). Hydrogen's 3->8 habit on poor scans is a new caution for Dutt-like scans.

## 2026-11-13 — Quality levers on the exam (`$10.01`, approved)
- **Question**: Which levers raise quality on hard pages, beyond noise? Tuned on 27 pages, winners confirmed on 27 held-out pages (`DECISIONS.md` D10, D12).
- **Noise**: a plain Flash repeat moves character errors 1,485->1,962 and table cells 136->240, but diacritic errors only 54->57. Judge by diacritics and italics.
- **Winners**: Hydrogen as reader (diacritic errors -28% tuning, -50% held-out); book spelling note for Flash (-19% on both halves, no extra marks added, but hurts tables); rare-character flag (71% precise, low reach).
- **Losers**: zoomed re-reads (add marks), tiebreak, table re-read, formatting prompt/pass, high thinking (Flash truncates on 18/27 pages), continuation rules, accent-variant trigger.
- **Mistake**: first crop round ($1.74) was invalid: loose block outlines made crops include neighbouring paragraphs, which replaced the original text. Fixed by trimming re-reads to the matching passage and requiring 85% similarity.
- **Spend**: crop levers $1.74 (invalid) + $1.51 + $1.24; whole-page variants $3.68; held-out confirmation $0.66; Hydrogen+note $1.17.

## 2026-11-13 — Hard-page exam, five readers (`$4.54` total incl. `$0.014` rehearsal slip)
- **Question**: On the fixed 54-page exam, how do gemini-3.8-flash, gemini-4-hydrogen, qwen3.8-flash, qwen3.7-flash and deepseek-flash compare, primary read only (no rescue, fallbacks off)?
- **Runs** (`workspace/experiments/exam-v1/`): `exam-g38-flash` $0.882 (54/54 read), `exam-g4-hydrogen` $2.422 (54/54), `exam-qwen38-flash` $0.153 (34/54; empty/invalid JSON, 4 images over its size limit), `exam-qwen37-flash` $0.224 (44/54), `exam-deepseek-flash` $0.572 + `-rest` $0.283 (33/54; 20 truncated, overshot its $0.50 cap by $0.07 with 8 workers in flight).
- **Result**: Hydrogen best on reading (special-character errors 3% vs Flash 5%; altered diacritic words 3.4% vs 6.0%); Flash slightly better on tables/plates and on continuation flags. Qwen alters ~20% of marked words; DeepSeek 25%, converting Hunterian acutes to IAST macrons (`navisán` -> `navīsān`). As a flagger on Hydrogen, Flash is best (26% of flags real, catches 44% of errors).
- **Scoring changes made during analysis** (all baselines regenerated): note/margin order ignored with exclusive matching; italics compared word by word; leader dots, small-caps case and space before `;:` ignored.
- **Decision**: see `DECISIONS.md` D9; primary-model switch left to Bhuvanesh. Status rewritten in `docs/BUILD_PLAN.md` §4.

## 2026-11-13 — Accidental paid call during a "free" mock rehearsal (`$0.0144`)
- **What happened**: `akshara extract exam-v1 --model mock/mock-v1 --pages 1,2 --cost-ceiling-usd 0.01` (run `exam-mock-rehearsal`) was meant to test plumbing for free. The mock's empty page was vetoed, and the pipeline fell back to a real `gemini-3.6-flash` call on page 1: `$0.01439`, over the `$0.01` cap because the ceiling is checked after each call.
- **Fix**: mock runs never build fallback or rescue providers; books can set `allow_fallback_models = false` (the exam book does, so each page is read only by the model under test). Regression test: `tests/test_spend_free_runs.py`.
- **Still true**: a cost ceiling can be overshot by up to one call's cost. Ceilings for paid runs are set with that margin.

## 2026-11-13 — Proof-ledger honesty audit (free, `$0` spend)
- **Question**: Were the "Scan-Audited, 100% audited" stamps of 2026-11-12 backed by any record of re-reading?
- **Finding**: No. 298 ledger records over 7 books were written in about a second per book under invented reviewer names; the only real evidence is the 8 `surgical-verify-v1` runs (137 pages, flagged passages only, e.g. 26 of 92 pages of `mughal-administration`).
- **Result**: Stamps kept as `legacy_unevidenced`; real runs recorded as `machine_reread`. 6 books stay `machine_checked`; `periplus-erythraean-sea` (98.0) and `from-akbar-to-aurangzeb` (96.0) drop to `community` because stamps had silenced a diacritic-drift and a table-total warning.
- **Decision**: `DECISIONS.md` D4. Never trust a page count that is not backed by stored evidence.

## 2026-11-12 — *From Akbar to Aurangzeb* (Moreland 1923, 394 Leaves, `100.0 / 100.0`) & Rowspan/Index-Table/Shelfmark/Line-Wrap Laws
- **Question**: What new structural, statistical, paleographic, and hyphenation invariants emerge on Moreland's companion 1923 monograph (*From Akbar to Aurangzeb*, `bwb_KV-449-199`, `360 PPI`, `27` tables, Dutch *Koloniaal Archief* citations, and 2 folding maps)?
- **Setup & Run IDs**: Extracted `394` leaves (`386` content, `8` blank/tissue at `$0.00`) via `gemini-3.8-flash` (`g38-batch-v1`, `$1.8089`, `76.0%` cached input; `canary-g38` `$0.0706`), ran `56` 450-DPI surgical verifications across `30` leaves (`surgical-verify-v1`, `$0.2576` — `43/43` OCR witness numeric diffs confirmed `gemini-3.8-flash` beat IA Tesseract on every number), applied `24` scan-verified corrections (`2` upright maps, `p. 115` shifted `Probable Source.` cells, `p. 154`/`358` cell spans, `4` CSX/fraction repairs), and preserved `4` verified 1923 compositor variants (`p. 151` `66,641` sum slip, `p. 218` `"Ali Mardan Khan"`, `p. 221` `Diwan`, `p. 254` `us uallyaccorded`).
- **Quantitative Result & Spend** (**`$2.1371` total API spend**; `70/70` `pytest` passing; `13/13` `validate-edition --all --strict-shelf` `valid: true`):
  - **`100.0 / 100.0` Rubric Score**, `0` critical, `0` review, `3` informational Rule-4 notes, `20` sections (`Frontmatter`, `PREFACE`, `CONTENTS`, `CHAPTER I`–`X`, `APPENDIX A`–`E`, `Index`, `Publisher's Advertisements`), `195/195` linked footnotes (`0` unlinked), `27` tables, `259` cross-page prose joins, and `2` crisp upright WebP maps.
  - Shipped 6 strictly generalizable engine upgrades: `rowspan`-aware `normalize_table_header_colspans` + Base-100 index-number table detection + colonial ditto equivalence (`„` == `,,`) + Rule-4 `table_compositor_arithmetic_variant` (`tables.py`, `validation/__init__.py`); unlabelled indented numeric total-row left-stub padding (`normalize.py`); archival shelfmark/abbreviation superscript exclusion (`DD<sup>i</sup>`, `f<sup>o</sup>`, `N<sup>o</sup>` in `tags.py`); split corner running-header shoulder suppression (`<sc>chap.</sc>`, `<sc>iv</sc>` in `book_ast.py`); and multi-hyphen compound retention (`farmers-in-chief`, `matter-of-fact`), witness wrap multiplicity accounting (`pirate-king`), and morphological-family attestation (`master-workman`, `extra-territorial`) in `line_wraps.py`.
- **Decision / Promoted Law**: Promoted Law #28 in `docs/HARD_WON_LESSONS.md`.

## 2026-11-12 — *India at the Death of Akbar* (Moreland 1920, 354 Leaves, `100.0 / 100.0`) & Composite-Witness / Scholarly Apparatus Upgrades
- **Question**: Can we assemble a complete 400-PPI color archival witness when the cleanest scan (`indiaatdeathofak00moreuoft`) has rebinder stubs on 3 frontmatter leaves (`pp. x–xi` + unfolded Map 1), and what generalizable table/TOC/footnote invariants surface on a 1920 Macmillan economic monograph?
- **Setup & Run IDs**: Spliced Cornell `cu31924022895001` leaves `n13, n14, n16` 1-for-1 into Univ. of Toronto `indiaatdeathofak00moreuoft` (`354` leaves), extracted via `gemini-3.8-flash` (`g38-batch-v1`, `$1.4652`), verified `18` hotspots across `17` leaves at `450 DPI` (`surgical-verify-v1`, `$0.0812`), applied `7` scan-verified corrections (`Fernandus`, `Sūbas`, `Sūwar`, upright Map 2 orientation, engraver plate imprints), and compiled all formats.
- **Quantitative Result & Spend** (**`$1.5464` total API spend**; `69/69` `pytest` passing; `12/12` `validate-edition --all --strict-shelf` `valid: true`):
  - **`100.0 / 100.0` Rubric Score**, `0` critical/review/info items, `18` sections (`Frontmatter`, `PREFACE`, `CONTENTS`, `CHAPTER I`–`VIII`, `APPENDIX A`–`E`, `Index`, `Publisher's Advertisements`), `158/158` linked footnotes (`0` unlinked), `5` statistical tables, and `2` crisp upright WebP maps.
  - Shipped 5 zero-hack engine upgrades: `rowspan` shadow-cell pruning (`prune_redundant_rowspan_shadow_cells`), convex-hull verification for weighted-mean/rate summary rows + leader-dot-invariant blind-total diffs (`tables.py`), deterministic cross-page footnote continuation propagation (`corrections.py`), Macmillan/OUP analytic-TOC sub-entry filtering + `APPENDICES`/`MAPS` group tracking + post-`INDEX` publisher-catalog slicing (`book_ast.py`), and `ť`/`Ť` (`U+0165`/`U+0164`) CSX mojibake veto (`pipeline.py`).
- **Decision / Promoted Law**: Promoted Law #27 in `docs/HARD_WON_LESSONS.md`.

## 2026-11-12 — `$0` Catalog-Wide Archival Typography, Dehyphenation, `locus` Marginalia, Semantic AST & Native TEI P5 XML Upgrade (`11/11` Editions)
- **Question**: Can a strictly generalizable `$0` compiler & orthography pass eliminate presentation-ligature/UTF-8-escape glitches, wrap self-attestation, mid-paragraph marginalia mis-anchoring, and semantic AST flattening across all 11 books — while shipping archival TEI P5 XML without new dependencies?
- **Setup**: Upgraded `hashes.py` (`U+FB00..U+FB06` decomposition + VLM multi-byte UTF-8 percent-escape decoder), `line_wraps.py` (`prior_wrap_sites` self-attestation exclusion + `list_item`/`caption`/`epigraph`/`index_entry`/`toc_entry` soft-wrap joins), `book_ast.py` (semantic `epigraph`/`list_item`/`#page-N` `index_entry` + vertical-containment `locus`/`gloss` marginalia), `corrections.py` (`prepare_post_correction_blocks`), and `render_tei.py`; recompiled all `11` books + Proofing Studios + shelves.
- **Quantitative Result & Spend** (**`$0.00` API spend**; `67/67` `pytest` passing; `11/11` `validate-edition --all --strict-shelf` `valid: true`):
  - Repaired `20` VLM UTF-8 percent-escapes on *Periplus* p. 76 (`Alal%C3%A6i Islands.%E2%80%94 -> Alalæi Islands.—`), resolved `100+` previously skipped list/caption/index soft wraps (`depart-ments -> departments`, `Muzi-ris -> Muziris`) while preserving genuine compounds (`shoulder-baskets`, `baz-yáft-i-musá‘idát`), fixed CommonMark 4-space verse code-blocks, and exported validated `.tei.xml` across all `11` volumes (`2,454` pages, `5` `scan_audited` at `100.0/100`, *Periplus* at `100.0/100`).
- **Decision / Promoted Law**: Promoted Law #26 in `docs/HARD_WON_LESSONS.md`.

## 2026-11-12 — *Periplus of the Erythræan Sea* (`b29353051`, 342 Leaves, `100.0 / 100.0`) & Multi-Shard Color-JP2 Scale Hardening
- **Corpus Expansion**: Rebuilt Wellcome Library JP2 master `b29353051` of Wilfred H. Schoff's *The Periplus of the Erythræan Sea* (1912, `342` leaves, rescuing `170+` derivative PDF blot pages), extracted via `gemini-3.8-flash` (`g38-batch-v1`, `$1.6086`), verified `65` hotspots at `450 DPI` (`surgical-verify-v1`, `$0.2725`), applied `10` scan-verified corrections, and compiled all `12` sections, `34` plates/maps (including p. 120 Punt Reliefs, p. 206 *Tabula Peutingeriana*, and leaf 335 foldout Indian Ocean trade map), and `4` metrology/chronological tables (`100.0 / 100.0` Rubric Score).
- **Key Engine Upgrades (`54 passed` in `pytest`)**:
  - **Multi-Shard Gemini Batch Upload (`<= 450 MiB` / shard) + 4:4:4 JPEG Wire Encoding (`gemini.py`, `pipeline.py`)**: Prevents `HTTP 413 Media is too large (Limit: 2 GiB)` on 300+ page continuous-tone RGB camera scans while keeping on-disk `renders/*.png` lossless.
  - **Paper-Background-Anchored Ink Preflight & Coordinate-Aligned Sideways Plates (`pdf_ingest.py`, `book_ast.py`, `render_print_and_data.py`)**: Anchored blank/sideways thresholding to the 90th-percentile paper gray (skipping `11` cream flyleaves at `$0.00` without rotating landscape foldout maps), added geometric caption-side auto-uprighting + `replacement_bbox`/`replacement_orientation` figure overrides, added `--no-sandbox` + PyMuPDF image compression for compact Archival PDFs, and downgraded scan-verified compositor spelling variants (`orthographic_compositor_variant`) once signed off in `proof_ledger.json`.

## 2026-11-12 — Multi-Line Table Cell Dehyphenation, `mughal-administration` Scan-Audit (`100.0/100`), & Two-Layer Collection Portals
- **Multi-Line Table Cell Dehyphenation & GFM Pipe-Table Invariant (`line_wraps.py`, `book_ast.py`, `render_print_and_data.py`)**:
  - Added `normalize_multiline_cell_tagged` + `_BOUND_SOFT_WRAP_TAILS` so soft-wrapped table cells (`"North-West Frontier Pro-\nvince"`, `"Straits\nSettle-\nments."`, `"United\nKing-\ndom."`, `"Mau-\nritius."`) join cleanly while preserving true compounds (`"French Indo-China."`, `"Opium-smoking"`), and enforced single-line cell sanitization in `_table_to_markdown`.
- **Audited `mughal-administration` (`92` Leaves, Jadunath Sarkar 1920 -> `100.0 / 100.0` `scan_audited`, `$0.1158` Stage 2.5 spend)**:
  - Ran `verify-hotspots` across 29 witness/validator candidates on 26 pages: 28/29 confirmed `gemini-3.8-flash` primary accuracy; 400–450 DPI scan verification resolved all 5 book-wide items (`p. 4` Registrar flyleaf slip -> `scanner_residue`, `p. 18` `§ 6. Law and Justice.`, `p. 31` `Dastur-ul-aml.`, `p. 41` unaccented `(khalsa)` and italic `Fotahdar`).
- **Built Flagship Two-Layer Collection Portals & Unified Statistical Atlas (`collection_portal.py`, `akshara shelf`)**:
  - Compiles `library/index.html` + `library/catalog.json` and per-collection `index.html`, `collection_catalog.json`, `tables_atlas.json` (`296` tables / `12,794` Tidy observations), `sections_index.json`, and unified cross-book Frictionless CSVs (`datasets/certified_observations.tidy.csv`, `all_observations.tidy.csv`, `datapackage.json`) (`53 passed` in `pytest`).

## 2026-11-12 — HMSO India Office Bluebooks Scan-Audited (`east-india-exchange-currency-1920` & `truth-about-indian-opium`, `100.0 / 100.0`)
- **Corpus Expansion**: Rebuilt clean `.originals.pdf` sources from Archive.org `_jp2.zip` + `scandata`, extracted via `gemini-3.8-flash`, verified hotspots at `450 DPI`, and promoted both **#3 `east-india-exchange-currency-1920`** (`Cmd. 626`, 1920, 8 leaves, `$0.0505` extract + `$0.0250` verify) and **#4 `truth-about-indian-opium`** (G. Graham Dixon, India Office, 1922, 50 leaves, 13 statistical tables including the 90°-sideways `22 x 17` opium export broadside `tbl-010`, `$0.4822` extract + `$0.0398` verify) to **`100.0 / 100.0` (`scan_audited`)**.
- **Key Findings & Reusable Engine Upgrades**:
  - `gemini-3.8-flash` extracted all `374` cells of the unrotated 90°-sideways broadside `tbl-010` (`p. 27`) with `100%` digit fidelity; `$0` horizontal row-sum auditing surfaced 4 genuine 1922 HMSO addition discrepancies (`1885–86`, `1895–96`, `1900–01`, `1916–17`) plus a `£100` 1922 HMSO slip in `tbl-013` (`1913–14`), all preserved diplomatically under Rule 4 and documented in `dossier.md`.
  - Added `$0` `compute_table_row_internal_disagreements` after catching a single self-contradiction across all 10 catalog books (`p0012-b0015`: `tagged_text` `191,714` vs `cells[2]` `1917,714`), fixed mixed vulgar fraction spacing/parsing (`72 1/2 -> 72.5` instead of `Rs.a.p.` `72.0729`), wired HMSO `(a)` table-cell callouts + shared multi-callout footnote parity, pruned pure leader-hyphen spacer columns, and padded `rowspan=2` stub subheaders in `_apply_ast_header_colspans` (`51 passed` in `pytest`).

## 2026-11-12 — Second `100.0 / 100.0` Edition (`peishwas-diaries-intro`, `$0.0399` Spend) & Catalog-Wide Living-Edition Upgrade
- **Question**: Does `akshara verify-hotspots` generalize cleanly to dense 1900 Poona Maratha fiscal/judicial prose (`peishwas-diaries-intro`, Ranade 1900, 48 leaves, 49 cut-in shoulder notes), and what structural edge cases appear when auditing compiled Markdown against 500-DPI camera scans?
- **Setup & Run ID**: Ran `verify-hotspots peishwas-diaries-intro --verify-id surgical-verify-v1 --cost-ceiling-usd 0.05` against `g38-canonical-v1`; upgraded `line_wraps.py` (`_FISCAL_COMPOUND_HEADS`), `normalize.py` (`solve_monotonic_folios` accession-stamp outlier filter), and `book_ast.py` (same-page mid-sentence cut-in `margin_note` paragraph stitching); recompiled all `8` catalog books.
- **Quantitative Result & Spend** (`9` 450-DPI crops, **`$0.0399` USD**; `17` crops / `$0.0749` combined across Books #1–#2):
  - **`100%` surgical precision (`2/2` true ink fixes, `7/7` ABBYY OCR false alarms rejected)**: fixed `p0006-b0003` (`Dafter -> Daftar`) and `p0036-b0003` (`Yajuas -> Yajnas`) while confirming `Rs. 55,000`, `Banjaris`, `Maruti`, `Puntamba`, and `Authorities`.
  - Scan audit uncovered and fixed 3 reusable engine patterns: (1) UC Library rubber accession stamp `431` on unnumbered folio 1 (`p. 5`) poisoning `sorted_arabic` interpolation, (2) cut-in `margin_note` headings splitting single sentences (`Besides granting remis-` + `Tagai advances.` + `sions,`), and (3) hyphenated fiscal compounds (`shop-tax`, `maintenance-allowances`) across wraps — while preserving 1900 Poona compositor ink (`'chiet'`, `'dimunition'`, `'improvemets'`, `'tobaco'`, `'lievs'`, `'villaage'`, `'Balâji Vihvanath'`).
  - Certified `peishwas-diaries-intro` at **`100.0 / 100.0` (`source_certified`, `48/48` `P1 -> P2` leaves)** and upgraded all **`8/8`** `library/` volumes with real Archival PDFs + CC0 Download Shelves (`$0.00` recompile).
- **Decision / Promoted Law**: Enriched Laws #16 and #23 in `docs/HARD_WON_LESSONS.md`.

## 2026-11-12 — Stage 2.5 Surgical 450-DPI Hotspot Verifier & First `100.0 / 100.0` `Source-Certified` Edition (`$0.0350` Spend)
- **Question**: Can `$0` OCR-witness numeric/singleton-proper-noun diffs + 450-DPI surgical VLM crops (`gemini-3.8-flash`) catch subtle full-page VLM smoothing and compositor quirks on `early-history-tea-industry` (Mann 1918) under `$0.05`?
- **Setup & Run ID**: Built `akshara verify-hotspots` (`hotspot_verifier.py`) + compiler upgrades (`twenty-nine` line-wrap retention, `[21]` bracketed footnotes, leader-dot/ditto table column normalization, Tidy unit/ditto parser, Chromium PDF export, and Standard-Ebooks Web Download Shelf); ran `surgical-verify-v1` against `g38-canonical-v1` (`--cost-ceiling-usd 0.05`).
- **Quantitative Result & Spend** (`8` 450-DPI crops, **`$0.0350` USD**):
  - Autonomously emitted `4/4` verified corrections while rejecting ABBYY noise (`Mackie` vs `Maekie` confirmed original ink): (1) `p0029-b0002` `Rokanhahbi -> Rokanhabbi`, (2) `p0036-b0014` split into `20` and diplomatic `[21]`, (3) `p0038-b0006` isolated single-row crop defeated chronological sequence smoothing to recover Edinburgh Press foul-case slug `1858` (matching `1889` p. 6 & `8rd` p. 10), and (4) `p0038-b0010` restored terminal period.
  - Paired with `chapter_map.json` (`Part I` notes `1–23`, `Part II` notes `1–22`), `2` scan refinements (`twenty-nine`, `<i>poorah</i> varies.`), and `40/40` `P1 -> P2` sign-offs, Mann (1918) compiled to **`100.0 / 100.0` Rubric (`source_certified`)** across Web, EPUB 3, Archival PDF, Markdown, and 3 Tidy CSV/JSON tables.
- **Decision / Promoted Law**: Promoted Law #23 in `docs/HARD_WON_LESSONS.md`.

## 2026-11-11 — End-to-End Pipeline Hardening, Quarto Slicing & Distributed Proofreaders Studio (`$0.00` Spend)
- **Question**: What remaining pipeline asymmetries, cross-page assembly traps, and Proofing Studio UX gaps stand between the 8-volume catalog and frictionless Distributed Proofreaders scale?
- **Setup**: Audited Live vs. `--batch` extraction parity (`pipeline.py`), embedded OCR witness alpha coverage across all `310` `.originals.pdf` leaves, `BookAST` quarto slicing on Buchanan (1807) & Banerji (1915), and `proofing_site.py` / `corrections.py` / `worker.js`.
- **Quantitative Result & Spend** (`$0.00` API spend; `45/45` `pytest` passing):
  - **Extraction & `$0` Omission Guard**: Unified `_veto_corrupted_wire_page` (CSX mojibake, `>= 24`-char `6x` repetition loops, `< 12%` catastrophic prose omission) across Live, Gemini Batch, and Rescue passes; added `--batch` Stage 4 Continuation Arbiter (`>= 4` pairs @ `50%` off) and `$0` `suspected_text_omission` validator (`0` false positives across all `310` `.originals.pdf` leaves, including `39` plates).
  - **Quarto Slicing & Cross-Page Joins**: Neighbor-folio interpolation + interleaved TOC pairing + shoulder-header suppression recovered `INTRODUCTION (11–18)` and all 6 chapters (`CHAPTER I..VI`, `23–476`) on Buchanan (1807) while consolidating Asiatic Society `(Price Rs. ...)` catalogs into `backmatter` on Banerji (1915).
  - **Proofing Studio (`9,771/9,771` = `100%` clickable prose blocks, `671/671` footnote markers across 8 books)**: Added scan bbox highlight + smooth auto-scroll on hover/edit/hotspot jump, `Alt+←/→`/`Alt+H`/`Alt+V` shortcuts, Two-Round `P1 -> P2` (`p1_proofed -> verified` preserving `p1_reviewer`) sign-offs, multi-page `page_signoffs[]` export, and `.github/workflows/validate-proposal.yml`.
- **Decision / Promoted Law**: Promoted Laws #21 and #22 in `docs/HARD_WON_LESSONS.md`.

## 2026-11-11 — Four Full-Book Public-Domain Extractions (`310` Pages, `$2.35` Total) & Sanskrit CSX Mojibake Veto
- **Question**: Can the upgraded native-pixel JP2 pipeline + `gemini-3.8-flash` digitize four diverse full public-domain Indian history books end-to-end under `$2.50` — spanning colonial statistics, Mughal Perso-Arabic, Maratha revenue prose, and Sanskrit/Devanagari/Bengali epigraphy with 12 archaeological plates?
- **Setup & Run IDs**: Built verified `.originals.pdf` via `akshara fetch-archive` (`min_match >= 0.9737`, eliminating `13.1M+` compression-blot px) and ran `--kind canonical --run-id g38-canonical-v1` across:
  1. `early-history-tea-industry` (`cu31924013772441`, Mann 1918, `44` pp., `300.4` DPI),
  2. `peishwas-diaries-intro` (`introductiontope00ranarich`, Ranade 1900, `48` pp., `500.6` DPI),
  3. `mughal-administration` (`mughaladministra00sarkuoft`, Sarkar 1920, `92` pp., `500.0` DPI),
  4. `palas-of-bengal` (`cu31924096224476`, Banerji 1915, `126` pp., `300.0` DPI, `21` tissue leaves skipped, `7` sideways plates rotated).
- **Quantitative Result & Spend**:
  - **100% Community-Edition Ready (`0` failed pages, `0` blind-totals disagreements, `77–88%` Explicit Context Cache hit rate)**:
    - *Peishwa's Diaries*: **`100.0 / 100.0`** Rubric (`0` open hotspots, `$0.3367`).
    - *Early History of the Tea Industry*: **`97.0 / 100.0`** Rubric (`$0.2456`; sole hotspot on p. 36 is a verified 1918 Calcutta compositor missing lead slug `21`).
    - *Mughal Administration*: **`97.0 / 100.0`** Rubric (`$0.5624`; `23/23` footnotes linked including `list_item` callouts; `1—12`..`66—76` TOC spans anchored to all 6 Lectures; sole hotspot is broken type dot `Fotahdır` on p. 41).
    - *The Pālas of Bengal*: **`77.2 / 100.0`** Rubric (`$1.2042`; `275/277` = `99.3%` footnotes linked including two-up horizontal notes; `39` epigraphic plates/genealogical diagrams cropped; `9,326` non-ASCII IAST/epigraphic glyphs). Discovered & vetoed 1990s CSX$\rightarrow$CP1250 pretraining mojibake (`Mahģpāla`, `Raṇaœţra`, `Rāḃhā`) on `3/105` Sanskrit pages (`50 -> 2` script anomalies, `-96%`).
- **Decision / Promoted Law**: Promoted `_wire_has_csx_mojibake` veto (`pipeline.py`), Sanskrit candrabindu `U+0310` / Fleet `ḿ` / Hungarian `ő`/`ű` (`scripts_and_orthography.py`), two-up horizontal footnote splitting (`normalize.py`), and `list_item` / TOC page-span / running-`INDEX` consolidation (`book_ast.py`) into Law #20.

## 2026-11-11 — 5-Model Flash Bake-Off on Mann (1918): Diplomatic Orthography vs. Statistical Tables
- **Question**: How do `gemini-3.8-flash`, `gemini-3.5-flash-lite`, `qwen_cloud/qwen3.7-flash`, `qwen_cloud/qwen3.8-flash`, and `deepseek/deepseek-flash` compare head-to-head on diplomatic spelling fidelity, multi-column statistical tables, and compositor-defective footnotes?
- **Setup & Run IDs**: Extracted 8 stratified leaves (`3,5,9,17,22,31,36,38`) of `early-history-tea-industry` (`g38-canonical-v1`, `bakeoff-g35-flash-lite`, `bakeoff-qwen37-flash`, `bakeoff-qwen38-flash`, `bakeoff-deepseek-flash`; total bake-off spend **`$0.1907`**).
- **Quantitative Result & Spend**:
  - **`gemini-3.8-flash`** (`8/8` pass, `$0.0061/pg` live / `~$0.0031/pg` batch): **only model** achieving `100%` diplomatic spelling preservation (`'twentynine'` p. 9, `'treament'` p. 17), `6/6` p. 38 table rows with faded numeral **`1853` read accurately**, and honest unlabelled reporting of p. 36 missing-slug note `21`.
  - **`gemini-3.5-flash-lite`** (`8/8` pass, `21.8s`, `$0.0035/pg` live): preserved `'treament'`, **but** collapsed all 6 rows of p. 38 table into 1 cell, misread `1853` as `1858`, and **hallucinated `note_label="21"`** on p. 36.
  - **`qwen3.7-flash`** (`8/8` pass, `37.1s`, `$0.0038/pg` via DashScope `vl_high_resolution_images=True`): preserved `'treament'` and left p. 36 note unlabelled, **but** dropped table header rows and misread `1853` as `1858`.
  - **`qwen3.8-flash`** (`6/8` pass, `$0.0440` with 2 `gemini-3.6-flash` rescues) & **`deepseek-flash`** (`8/8` pass, `114.5s`, `$0.0111/pg`): **both silently modernized `'treament'` $\rightarrow$ `'treatment'`**; `deepseek-flash` also misread `1853` as `1858`.
- **Decision / Promoted Law**: Locked `gemini-3.8-flash` primary (`gemini-3.6-flash` fallback, `qwen3.7-flash` disjoint recitation witness); rejected `qwen3.8-flash` and `deepseek-flash` for archival transcription (Law #18).

## 2026-11-11 — `$0` Compiler & Apparatus Upgrade Across Four Pre-Existing Canonical Books
- **Question**: How much quality gain is achievable at `$0.00` API spend across the 4 imported canonical volumes by fixing vulgar-fraction/ordinal superscripts, cap-height symbol callouts, and analytic TOC consolidation?
- **Setup**: Re-compiled `journey-from-madras-vol-i` (1807), `musalmans-and-money-lenders` (1886), `poverty-and-un-british-rule` (1901), and `famines-and-land-assessments` (1900) after upgrading `tags.py`, `normalize.py`, and `book_ast.py`.
- **Quantitative Result & Spend** (`$0.00` API spend):
  - *Buchanan (1807)*: Rubric **`53.0 -> 65.0` (`+12.0` pts)**; vulgar-fraction (`43<sup>4</sup>⁄₁₀`) & Georgian-ordinal (`2<sup>d</sup>`) footnote mismatches dropped **`14 -> 1`**; figures cleaned `24 -> 16` genuine plates/maps.
  - *Thorburn (1886)*: Linked footnotes jumped **`0/73 -> 69/73` (`94.5%`)**; `footnote_marker_mismatch` dropped **`58 -> 5` (`-91.4%`)**; alphabetical `INDEX TO CONTENTS` rejected in favor of all `23` `CHAPTER I..XIII` + `APPENDIX A..H` sections.
  - *Naoroji (1901)*: Consolidated `113` analytic TOC fragments into `10` true Part sections (`168/187` = `89.8%` footnotes linked).
- **Decision / Promoted Law**: Promoted Law #19 in `docs/HARD_WON_LESSONS.md`.

## 2026-11-11 — Donor PDF Resolution & MRC Layer Audit Across Archive.org Sources
- **Question**: Why does manual DPI selection fail unpredictably across Internet Archive books, and what is the zero-decision engineering fix?
- **Setup**: Inspected `page.rect` (PDF points) vs. `page.get_image_info()` (native embedded scan pixels) across 9 donor PDFs and `.originals.pdf` files in `../akshara_rebuild/`.
- **Quantitative Result**:
  - Derivative `.pdf` files carry split MRC layers (`584x888 px` = `120 DPI` color background on Gandhi; `461x763 px` = `100 DPI` on *Behar Proverbs*) or low-res single-layer `150 DPI` scans (`725x1293 px` on *Indian Nights' Entertainment*).
  - Rebuilt `.originals.pdf` (from `_jp2.zip`) embeds clean `1753x2665 px` (`360 DPI`) camera scans on a `350.6x533.0 pt` page rect — meaning fixed `render_dpi=300` (`1461x2221 px`) downsampled native camera pixels by `17%`, while `img2pdf` `1 pt = 1 px` PDFs would explode to `150 MP`.
- **Decision / Next-Chat Backlog**: Promoted Law #17 in `docs/HARD_WON_LESSONS.md`. Next session: wire (1) native-pixel adaptive rendering (`2200–3840 px` long-edge clamp) in `pdf_ingest.py`, (2) optical DPI + MRC split-layer detector in `triage-pdf`, and (3) one-command `akshara fetch-archive <book_id>` downloader (`_jp2.zip` + `.pdf` + `_scandata.xml` -> `.originals.pdf`).

## 2026-11-11 — Observability, 3-Tier Edition Reports, Experiment Isolation & `akshara gc`
- **Question**: How do we prevent multi-MB `REPORT.md` debug dumps, accidental canary overwrites of `library/`, silent long-running extractions, and multi-GB PNG render bloat across dozens of books?
- **Setup**: Inspected the newer `Oct 6, 2026` Gandhi run in `../akshara_rebuild/workspace/runs/mahatma-gandhi-his-own-story/full-g37-pro-v1/review/` (`EDITORIAL_NOTE.md` + `PUBLICATION_REVIEW_PACKET.md`) and implemented `RunLogger`, `reports.py`, `maintenance.py`, and preview build routing.
- **Result**:
  - Replaced monolithic debug dumps with three `<20 KB` `$0` reports: `EDITORIAL_NOTE.md` (scholarly colophon), `EDITION_REPORT.md` (mirrored to `run_dir/REPORT.md`, adding 1-digit OCR witness numeric near-misses, `gemini-4-argon` adjudication deltas, sideways rotation tracking, suppressed flyleaf snippets, unattested line-wrap hyphens, and distinct non-ASCII glyphs), and `PROOFING_BRIEFING.md` (+ interactive **Field Guide & Missions** `<dialog>` in Proofing Studio).
  - `--kind experiment` and partial-page runs automatically compile to `workspace/builds/previews/<book_id>/<run_id>/` and are blocked from `akshara publish`.
  - Added `CATALOG_STATUS.md` (`akshara status`), safe dry-run-first `akshara gc` (reclaiming regenerable PNG renders while preserving `ir/blocks.json`, `raw_pages/`, `books/`, and `library/`), and `akshara doctor` (including Markdown sprawl guard).

## 2026-11-11 — Complex Table Adjudicator Bake-Off: `gemini-4-argon` vs `gemini-4-carbon` vs `gemini-3.1-pro`
- **Question**: Which frontier model resolves dense colonial `Rs.` / `£` multi-column statistical mismatches most accurately and cheaply without reasoning-token truncation?
- **Setup**: Benchmarked Dutt (1900) p. 314 (15-row, 5-column Appendix statistical ledger) across `gemini-4-argon`, `gemini-4-carbon`, and `gemini-3.1-pro-preview` (`workspace/experiments/famines-and-land-assessments/canary-g38-argon-p314`).
- **Quantitative Result & Spend**:
  - At `max_output_tokens=16384` + default `high` thinking, Gemini 4 spent `16,247` tokens on internal reasoning and truncated JSON mid-stream (`Invalid JSON`).
  - Lowering to `thinking_level="low"` + `max_output_tokens=32768`: **`gemini-4-argon`** used only `1,401` thought tokens, completed in `~18s` for **`$0.0327/table`**, and resolved all column totals to **`0` arithmetic mismatches** (`35%` cheaper than `gemini-3.1-pro-preview` and `25%` cheaper than `gemini-4-carbon`).
- **Decision**: Promoted `gemini-4-argon` (`thinking_level="low"`, `max_output_tokens=32768`) as default `complex_rescue_model` in `collections/indian-economic-history.toml` and `AGENTS.md` Rule 5.

## 2026-11-11 — Anti-Recitation `[L01]` Scanline Indexing & Secondary Fallback (`gemini-3-flash-preview`)
- **Question**: Can we suppress Gemini `FinishReason.RECITATION` blocks on verbatim public-domain prose without two-pass bbox overhead, and pair `gemini-3.8-flash` with a fast same-API fallback before cross-provider rescue?
- **Setup**: Added mandatory `[L01]`, `[L02]` physical scanline markers in `prompts/page_extract.md` (stripped deterministically in `extraction/normalize.py` before offset calculation) and tested `gemini-3-flash-preview` (`minimal` thinking floor allowed) on Dutt (1900) p. 10 (`canary-g3flash-preview-p10`).
- **Quantitative Result & Spend**:
  - `[L01]` prefixing eliminated recitation blocks across all tested Dutt & Naoroji pages (`0` `RECITATION` triggers) with zero extra API calls.
  - `gemini-3-flash-preview` extracted Dutt p. 10 cleanly in `10.1s` for **`$0.0040/page`** (`1,929` input tokens, `616` output tokens, `0` schema errors).
- **Decision**: Locked 3-tier primary cascade: `gemini-3.8-flash` -> `gemini-3-flash-preview` (`secondary_fallback_model`) -> `qwen3.7-flash` (`recitation_fallback_model` disjoint witness).

## 2026-11-11 — Explicit Context Caching + 8-Page Stratified Canary on Dutt (1900)
- **Question**: Does Explicit Context Caching (`client.caches.create`) + `[ymin, xmin, ymax, xmax]` coordinate normalization + binder-signature filtering hold across prose, footnotes, and tables on Romesh Chunder Dutt's *Famines and Land Assessments in India* (1900)?
- **Setup**: Extracted 8 stratified leaves (`9,10,59,81,137,314,315,317`) via `gemini-3.8-flash` (`MEDIA_RESOLUTION_ULTRA_HIGH`, `thinking_level="low"`) in `workspace/experiments/famines-and-land-assessments/canary-g38-8p`.
- **Quantitative Result & Spend**:
  - Explicit Context Cache (`cachedContents/...`) hit **`49.6%` cached input tokens** (`19,536 / 39,405` input tokens cached at 90% discount); total 8-page run cost **`$0.0398`** (`~$0.0050/page`, projecting **`~$0.80–$1.45`** for a 350-page book with Batch API).
  - Fixed transposed VLM bbox coordinates (`[ymin, xmin, ymax, xmax]` -> `[xmin, ymin, xmax, ymax]`), printer gathering signature (`b 2`) poisoning folio interpolation, and borderless colonial statistical table promotion.
- **Decision**: Promoted coordinate auto-transposition, gathering-mark filtering, and borderless table promotion into `src/akshara/extraction/normalize.py`.

## 2026-11-11 — Hostile Statistical Benchmark: Naoroji (1901) p. 501 (`168/168` Exact Cell Match)
- **Question**: Can the lean 2D `cells[]` wire contract + `gemini-3.8-flash` (`MEDIA_RESOLUTION_ULTRA_HIGH`) achieve exact cell accuracy on Dadabhai Naoroji's multi-header Import/Export & Bullion statistical ledger?
- **Setup**: Extracted `poverty-and-un-british-rule` leaf 501 (`workspace/experiments/poverty-and-un-british-rule/g38-ultra-p501`) and scored via `akshara benchmark` against `benchmarks/naoroji_p501_table.ground_truth.json`.
- **Quantitative Result & Spend**:
  - **`168 / 168` cells exact (`100.0%` cell accuracy)**, **`24 / 24` rows exact**, **`0` numeric cell errors**, single pass, **`$0.0110`** total spend.
- **Decision**: Confirmed structured `cells[]` in `schemas/page_extract_wire.schema.json` eliminates fragile pipe-splitting and column-shift bugs on colonial statistical tables.

## 2026-11-22 — D47 Output-First 51-Book Audit Remediation (`$0.00` API Spend)
- **Setup**: Audited compiled outputs across all `51` books (`17,724` pages, `1,241` tables, `11,622` footnotes) against camera scans; fixed Zone A compiler/validator bugs & post-correction `word- fragment` wraps (`src/` stays at `8` over-budget files, `0` hardcoded IDs).
- **Results**:
  - `akshara benchmark --corpus --diff-snapshot` (`pre_d46.json` baseline): `ok: true`, `0` regressions, all `5` new corpus metrics at `0`, `adjacent_uncoalesced_style_tags: 0`, `3,516` raised-middot Tidy values parsed (`0` standalone unparsed), `12/12` `table_collapsed_rows` detected (`tables_marked_arithmetic_verified: 315 -> 304`).
  - `validate_scripts_and_orthography` + `resolve_book_line_wraps`: `52/52` true `ġ`/`Ġ`/`ħ`/`Ő` slips (`0` false positives), `137` attested `word- fragment` joins + `2` compound closes (`0` false positives, `0` stale human pages).
  - Full `./verify`, `akshara validate-edition --all --strict-shelf` (`51/51` RelaxNG + EPUBCheck), `akshara doctor` (`ok=true`), & visual PDF checks (`madras3`, `faridpur`, `etheridge`, `smith`, `efi1`, `palas`) all passed.
- **Decision**: Recorded architectural decisions and remediation invariants in `DECISIONS.md` (`D47`); committed offline improvements cleanly on `main`.

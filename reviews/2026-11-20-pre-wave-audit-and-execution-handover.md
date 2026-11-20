# Pre-Wave Cross-Model Audit, Architectural Guardrails & Execution Handover (`2026-11-20`)

> **Methodology & Provenance:** Synthesized on `2026-11-20` from a 100% read-only, zero-API-spend (`$0.00`) three-stage review:
> - **Neon Pass 1:** Three parallel domain audits covering Extraction/Ingest/Models/Cost, Assembly/BookAST/Validators/Rubric, and Outputs/Proofing/Ecosystem across all 80 registered books and 47 compiled editions.
> - **Neon Pass 2:** Two independent adversarial verifiers challenging every Pass-1 line citation, count, root cause, and ROI claim against source code, `DECISIONS.md` (`D1–D36`), `docs/EXPERIMENTS.md`, official Gemini API docs, in-memory PyMuPDF tests, and live `archive.org` metadata.
> - **Gemini 4 Carbon (High) Review:** Independent cross-model challenge on rubric calibration, `D37` proofing architecture, pre-`2027-01-01` scope discipline, next-wave risks, and high-stakes spot-checks (`#3` on swarm board).
>
> **Workspace Snapshot at Handover:**
> - `akshara_new`: `HEAD` `1ddc6bb` + uncommitted Wave C state (`english-factories-india` `vol-02/08/09/10`, `CATALOG_STATUS.md`, `docs/BUILD_PLAN.md`, `docs/LAB_NOTEBOOK.md`, `scripts_and_orthography.py`, `test_corpus_harness_invariants.py`) + newly appended `D37` (`DECISIONS.md`).
> - `akshara_library`: `43` editions staged (`collections/`), `0` git commits (`main` unborn), `4` EFI volumes behind (`vol-02/08/09/10`), `/home/bebhuvan/` path in `scripts/publish_github_releases.py:812`.
> - `akshara_site_v2`: `61` book directories (`43` v6 + `18` legacy `v1`), massive uncommitted local sync; **`origin/main` live on `akshara.ink`** still serves active-copyright books and broken IA links.
> - `akshara_proofing`: `HEAD` `cc29ba8` + untracked Phase 1/2 Worker/D1 prototype + newly appended `#20` (`DECISIONS.md`).
> - `akshara_radar`: `HEAD` `597c6b8` + dirty `src/akshara_radar/config.py` (frozen since Nov 12).
> - `akshara_new-claude`: `83036da` (`2.0 GB` linked worktree, `0` commits ahead and `27` behind `akshara_new` — safe to remove).

---

## 1. Baseline State & Empirical Economics

### 1.1 Portfolio & Verification Snapshot
- **Catalog (`akshara_new/books/` & `library/`):** **80** registered entries = **47** compiled active canonical editions (`20` `machine_checked` at `100.0`, `27` `community` scoring `75.0–100.0`, `0` `blocked`), **1** `exam-v1` benchmark book (`54` hard pages), and **32** uncompiled registered books queued for upcoming waves.
- **Canonical Extraction Footprint:** **51** canonical run directories (`workspace/runs/`) and **40** experiments (`workspace/experiments/`). Across the 47 active runs: **`15,356` extracted pages + `325` blank/tissue pages (`0` `fail_closed`)**; **`0`** `[[FOLIO:]]`/`[[NOTE:]]`, `[Lnn]`, `%XX`, `U+FFFD`, PUA, or unbalanced-tag leaks in `book_ast.json`; **`0`** human-verified pages (`proof_ledger.json`: `657` `machine_reread`, `0` `human`).
- **Tracked API Spend:** **`$138.1898`** (`$115.9561` canonical + `$22.2337` experiments).
- **Offline Gate & Code Size (`./verify`, `akshara doctor`, `akshara size-budget`):**
  - `./verify`: **314/314** offline tests passing, `ruff format --check` (`198` files) & `ruff check` clean, `uv audit` (`62` packages) clean, `exam-v1` baseline guard passing.
  - `akshara doctor`: `"ok": true`, `"issues": []`.
  - `akshara size-budget`: **`31,300` lines across `60` Python files** (`9` files over `1,000`-line budget: `book_ast.py` `2,938`, `pipeline.py` `2,704`, `proofing_site.py` `2,382`, `collection_portal.py` `1,696`, `tables.py` `1,674`, `render_web.py` `1,552`, `hotspot_verifier.py` `1,430`, `normalize.py` `1,269`, `line_wraps.py` `1,163`).
- **Disk Usage (`~44 GB` across workspace):** `akshara_new` = `40 GB` (`workspace/` `21,836.86 MB`, of which **`20,616.54 MB`** is regenerable PNG/JSONL renders reclaimable via `akshara gc`; `sources/` `17 GB`; `library/` `1,113.93 MB`), plus `2.0 GB` dead `akshara_new-claude`.

### 1.2 Empirical Cost Reality & Upcoming Rate Cliffs (`config/pricing.json`)
Actual cost telemetry across `15,087` primary batch pages (`cost_ledger.jsonl`):
- **`gemini-3.8-flash` Batch (`33` runs, `12,266` pp.):** Averages **`$0.00387/page`** (`10,128` input at **`78.2%` explicit context cache hit**, `1,453` output, `0` thinking tokens).
  - **RATE CLIFF (`2027-01-01` — 42 days away):** `config/pricing.json:45,61,77` doubles `gemini-3.{6,7,8}-flash` from `$0.75/$3.75` to **`$1.50/$7.50`** (`~$0.0077–$0.0085/page` post-Jan 1; still ~2.4× cheaper than Hydrogen because of Explicit Caching + `~0` thinking tokens).
- **`gemini-4-hydrogen` Batch (`8` runs, `2,537` pp.):** Averages **`$0.01874/page`** (`11,362` input at only **`9.9%` implicit cache hit**, `1,710` output, **`1,229` avg thinking tokens**; `madras-vol-iii` / `poverty` hit `$0.022–$0.029/page` with retries).
  - **Why Hydrogen is `4.84×` Flash (not `2.7×` as estimated in `D28` / `rubric.py:178`):** Official Gemini API docs + `providers/gemini.py:89-92` confirm Gemini 4 does **not** support Explicit Context Caching (`client.caches.create`) — only stateless implicit caching (`11–18%` hit rate in Batch, where warm replicas cache `80.6%`), and thinking + output tokens drive ~59% of Hydrogen's bill. **No Jan 1 price hike on Hydrogen.**
- **`gemini-4-argon` / `gemini-4-carbon` Rate Cliff (`2026-12-01` — 11 days away):** Doubles from `$2.00/$10.00` to **`$4.00/$20.00`** (`config/pricing.json:98-122`).

---

## 2. Governing Decisions & Architectural Constitution (`2026-11-20`)

### 2.1 `D37` & `#20` — Single-Human Verification
Appended on `2026-11-20` to `akshara_new/DECISIONS.md` (`D37`) and `akshara_proofing/DECISIONS.md` (`#20`):
1. **One named human reviewer is sufficient for `verified` / `source_certified`** (`signoff_method = "human"`, backed by a reviewable proposal/export with verified `source_page_sha256` and post-correction `page_text_sha256`).
2. **Optional second independent human review (`P2 != P1`)** remains supported and explicitly credited; provenance labels must honestly report 1-person vs. 2-person verification and never claim "two people" when one person checked.
3. Machine re-reads (`verify-hotspots`, `scan_checks/*.json`) remain `signoff_method = "machine_reread"` (`D4`, `D30`) and never count as human verification.

### 2.2 Anti-Complexity Guardrails ("No 7th Rewrite")
1. **Separate the Permanent Spine from Disposable Model Scaffolding:**
   - *Permanent Spine:* Immutable camera JP2 sources (`sources/`), durable book state (`books/<id>/`), slim typed `BookAST`, pure standards-compliant format renderers, and objective external gates (`exam-v1`, `epubcheck`, TEI RelaxNG).
   - *Disposable Extraction Adapter:* Keep VLM workarounds (`[L01]`, CSX vetoes, coordinate transposition, retry ladders, arbiter, verifier) strictly inside `extraction/` behind `BlockIR`. As frontier VLMs improve, delete obsolete scaffolding so the codebase **shrinks** over time.
2. **"Smart Model, Small Paranoid Compiler":** Let VLMs perform visual perception, layout classification, and structure drafting (`chapter_map.json`); restrict Python strictly to ingest physics, spend/provenance accounting, tiny alien-slip tripwires, math/apparatus parity, durability, and output rendering — never trying to out-guess natural language with brittle regexes.
3. **Rule of Three + Declarative Book Data:** Never add Python regexes or per-language character whitelists for 1–2 books. Encode book quirks declaratively in `books/<id>/` (`chapter_map.json`, `book.toml`, `scan_checks/`). Replace growing Unicode character allowlists (`ø`, `å`, `ő`, `ű`, `ł`, `ꝑ`...) with standard Unicode letters (NFC) + a tiny verified corruption denylist.
4. **One-In, One-Out Deletion:** Retire dead/duplicate layers cleanly once replacements are validated (`proofing_site.py`, `workers/pr_relay/`, `book_map`, dead `pro_table_adjudicate`, duplicate Hugo renderer).

### 2.3 Frontmatter, TOC, Lists of Plates/Places & Errata Policy
- **Strip Scanner/Copy Detritus:** Google Books `"Usage guidelines"` (currently leaking into `essays-speeches-addresses-writings-naoroji-1887` pp. 1–13), IA scan cards, university bookplates, accession stamps, and post-index publisher ads belong in `scanner_residue` (raw `BlockIR` only), **excluded** from reading editions.
- **Keep Frontmatter Prose Verbatim:** Title Page, Original Imprint/Colophon, Dedication, Epigraph, Preface(s), Introduction, and Note on Transliteration remain 100% verbatim in clean `<front>` sections.
- **Never Turn TOC, List of Plates, List of Maps, or List of Places Into `<table>`s:** Keep them as semantic lists (`toc_entry` / `list_item` -> CSS Flexbox/Grid with clickable `#sec-N` / `#fig-N` / `#page-N` links). Turning them into `<table>` pollutes `tables_manifest.json` / Tidy CSVs, triggers `validate_tables` false positives, and breaks Kindle/mobile reflow.
- **Preserve `ERRATA` / `CORRIGENDA` Verbatim:** Keep in its own dedicated section (`frontmatter` or `backmatter`); **never** silently apply author/printer errata into diplomatic body text, and never feed errata into statistical tables (render as `list_item` / `paragraph` or non-statistical `role="errata"` visual layout with clickable `#page-N` links).

---

## 3. Complete Validated Findings Ledger (Neon + Carbon Reconciled)

### 3.1 Immediate Live Legal & Hygiene Exposure (`Stage 0`)
Verified against `akshara_site_v2` `origin/main` (live on `akshara.ink` per `wrangler.toml:19-24` and `.github/workflows/deploy.yml:64`):
1. **`foreign-notices-south-india` (1939, ed. K. A. Nilakanta Sastri, d. 1975):** Protected in India until **2036** (and US URAA **2035**). Currently set as homepage `featured_book` in `hugo.toml:73` and hardcoded in `scripts/sync_from_pipeline.py:256`, AND its `archive_url` (`in.ernet.dli.2015.87764`) actually points to Snorri Sturluson's *The Stories of the Kings of Norway* (1893). -> **Quarantine/remove before deploy; replace `featured_book` with a clean `100.0` `machine_checked` v6 book.**
2. **`life-and-letters-raja-rammohun-roy` (1962 3rd ed., eds. Dilip Kumar Biswas d. 2003 & P. C. Ganguli d. 1974):** Protected in India until **2064** (US **2058**), also contains leaked LLM preamble at `10-additions-corrections.md:18-20`, while linking to the 1913 scan `in.ernet.dli.2015.41803`. -> **Remove 1962 ed. (replace only with PD 1900/1913 scan).**
3. **`comprehensive-history-india-v1/00-guha-introduction.md` (Carbon catch):** Verbatim 3,157-word modern introduction (*"On Reading Beveridge's History of India"* by J. P. Guha) from the **1974 reprint** (`_index.md:19`) — copyrighted. *(Also fix `content/authors/henry-beveridge.md`, which conflates 1862 author Henry Beveridge `1799–1863` with ICS orientalist Henry Beveridge `1837–1929`.)*
4. **`imperial-gazetteer-india-v1`:** Book itself (1909 Crown/Government ed.) **IS Public Domain** (per Carbon check — UK/India §28 expired 1970, contributors d. <= 1950); **fix only its wrong IA link** (`in.ernet.dli.2015.206965` currently points to Henry Cust's *Gentlemen Errant*).
5. **Queued Next-Wave Copyright Holds (`Gate 0` before extraction):**
   - `land-and-labour-deccan-village-study-1` (1917; co-author **N. V. Kanitkar lived `1887–1971`** -> India §22 runs to **2032** unless institutional University of Bombay copyright under §17(dd)/§28 is confirmed).
   - `some-south-indian-villages-slater-1918` (1918; student contributors **P. J. Thomas d. 1965**, **P. S. Lokanathan d. 1971** -> **2032** unless institutional/crown).

### 3.2 Extraction, Ingest & Cost-Safety Fixes (`Stage 1` — Pre-Wave Mandatory)
1. **`ING-02` Rotated-Leaf Squash (`src/akshara/source/archive_originals.py:394-402`, P1):**
   - *Bug:* `target.set_rotation(0)` followed by `insert_image(target.rect, ..., keep_proportion=False, rotate=rot)` without restoring `target.set_rotation(rot)` squashes `90°`/`270°` leaves (`post_corr = 0.0176 / -0.0071`) and drops `/Rotate 180` from the embedded OCR text layer. (`0` existing `.originals.report.json` files had rotated pages, so `0` past damage, **but will corrupt the first rotated foldout**.)
   - *Fix:* `if rot: target.set_rotation(0)` -> `insert_image(..., rotate=0)` -> `if rot: target.set_rotation(rot)` (verified in-memory: **`corr = 1.0000`** across `90°/180°/270°` with OCR text box aligned); assert post-build correlation on rotated leaves. Also fix `_select_scandata_entry` (`L251-260`) to match Scribe3 `*_scandata.xml.gz` and filter `__MACOSX` / `._*` (`L360, 710`).
2. **`ING-03` Live Post-`gc` Sideways Bbox Corruption (`pipeline.py`, `book_ast.py:710`, `hotspot_verifier.py:865-871`, P1):**
   - *Live Bug:* **19 of 35 rotated pages across 9 active runs** record `page_orientation: "upright"` with no persisted pre-rotation flag; once `akshara gc` deletes `.oriented.png` (`43/47` runs), `book_ast.py` & `hotspot_verifier.py` fall back to portrait PDF with landscape bboxes!
   - *Fix:* Persist `pre_rotation_applied` (`"rotated_cw_90"` / `"rotated_ccw_90"` / `"upside_down"`) on `page_record` in `ir/blocks.json` (updated in `_fix_upside_down_prerotated_page`), and honor it in `book_ast.py` & `hotspot_verifier.py`.
3. **Batch `max_output_tokens` & Live Escalation Cascade (`pipeline.py:1019, 1847-1900`, P1):**
   - *Bug:* Hardcoded `16,384` primary cap leaves minimal room after `1,200–2,500` Gemini 4 thinking tokens (`$3.34` wasted on 10 Hydrogen table pages; `madras-vol-iii` spent `$3.14` = `20%` of book cost on 9 truncated pages). Dense 2-col 12-script pages (`wilson-1855`, `watt-1908`) will cascade into `$0.19–$0.39/p` live retries.
   - *Fix:* Un-hardcode `L1019` to `int(settings.get("max_output_tokens", 32768))` (`$0` extra when unused) **AND** update `_rescue_failed_page` (`L1847-1900`) to skip live `32768` retry and jump straight to `65536` whenever primary cap `>= 32768` (or `out + th >= 30000`).
4. **Extraction Vetoes vs. `D34` & Unvetoed Alien Slips (`pipeline.py:1042, 1100-1201, 1696`, P1):**
   - Remove **only lowercase `"ł"`** from `_UNAMBIGUOUS_CSX_CHARS` (`L1100`) so `eic-first-letter-book`'s `84` legal `D34` paleographic pages aren't falsely vetoed, while keeping uppercase `"Ł"` (real CSX `PŁros`).
   - Broaden `_veto_corrupted_wire_page` (`L1163-1201`) to veto: (a) **Cyrillic** (`[\u0400-\u04FF]`, `8/8` true VLM slips like `негоes`, `объaccordation`, `совмеabouts`), (b) **standalone Han/Kana/Hangul only when not in `normalize_declared_scripts(book.declared_scripts)`** (`5` slipped leaks like `無料,`), and (c) **raw control bytes matching `_CONTROL_CHARS_RE` BEFORE `normalize_wire_page` strips them** (`17/17` real corruptions like `Shw\x00e9 -> Shwe9`, `S. Thom\x00\x89\x80\x94 -> S. Thom`; `0` false positives across `15,356` raw pages).
   - Wire `_veto_corrupted_wire_page` into `_run_pro_table_adjudicator` (`L1696`), add Arabic Extended (`0750-077F`, `08A0-08FF`, `FB50-FDFF`, `FE70-FEFF`) to `_CLEAN_ALPHA_WORD_RE` (`L1042`), and add `Modi` to `prompts/page_extract_system.md:18`.
5. **Retry Cache Preservation & Flash Arbiter Routing (`pipeline.py:1800, 1856, 1904, 1957, 2160, 2448, 2544`, P1):**
   - Propagate `cache_name` + `service_tier` **strictly** to retries using the cached `page_extract` prompt (`max_tokens_retry`, `max_tokens_64k_retry`, `primary_quality_retry`, and `split_bands` when `prompt_name == "page_extract"` — **NEVER** `recitation_retry`, which conflicts with the cached prompt), passing **`prompt=""`** (so `extract_prompt` isn't billed twice!) with expired-cache fallback on `--resume`.
   - Route `continuation_arbiter` to `gemini-3.8-flash` even on Hydrogen books (`$0.00175/call` vs `$0.0086/call`, **~80% savings**) and downscale arbiter PNGs to `1200 px` long edge (shrinks multi-GB JSONL shards ~6×).
   - Batch `blind_totals_strip` only when `len(pending_strips) >= 15` (saves 50% on heavy statistical books without adding Batch polling latency for 5-strip books).
   - Fix `pipeline.py:2055-2062` (`secondary_gemini_rescue`) missing token kwargs (`45/45` canonical rows logged `0` tokens on `$0.69`).
6. **Crash, Speed, Cost-Safety & Resume Reliability (`hotspot_verifier.py`, `cost.py`, `pdf_ingest.py`, `collections/*.toml`, `rubric.py`):**
   - **P0 Crash Fix (`hotspot_verifier.py:553`):** Remove invalid `error=` kwarg from `CostLedger.release_and_record()` call (guaranteed `TypeError` on first billed `ProviderError`); raise `max_output_tokens` `2048 -> 8192` (`L910, 1256`), fix witness path (`L226-228` -> `evidence/witnesses`), log `cached_input_tokens` + call `ledger.flush()`, and fix `EXT-09` bugs (`L976` stale `c_txt`, `L1039` word-boundary/break, `L1057` prose comma loss, `L1063-1066` `<unclear>` whole-paragraph overwrite).
   - **Fast Paint-Order `ING-01` JBIG2 Preflight (`pdf_ingest.py` / `pipeline.py:171`):** Replace per-page `page.get_image_info(xrefs=True)` (`~22.7 min` extrapolated on `926p` Naoroji PDF!) with `get_images(full=False)` quick-exit + `/Do` paint-order check via `read_contents()` (`0.02s`, falling back to `inspect_page_optical_dpi` only on Form XObjects), plus `<45%` strip & Form XObject `/G` coverage.
   - **`cost.py:76-83` Premature Cancellation:** Do not trip `cancelled_event.set()` when `_spent_usd < ceiling_usd` and only transient in-flight `_reserved_usd` fills the ceiling (use `threading.Condition` wait / retry).
   - **`EXT-06` & `ING-04`:** Record/validate `model`, `prompt_sha256`, `expires_at`, `candidate_pages`, and `"deleted"` in `context_cache.json` & `batch_job.json`; raise live cache TTL `3600 -> 14400s`; verify `compute_pdf_sha256(pdf_path)` against `book.source_pdf_sha256` at `pipeline.py:662`.
   - **D36 Config & Calibrated Estimates:** Update `collections/{indian-economic-history,general-heritage}.toml` `complex_rescue_model` from `"gemini-4-argon"` -> `"gemini-4-neon"`, add `2026-12-01` `scheduled_rates` to `openrouter/google/gemini-4-{argon,carbon}` in `config/pricing.json:219-230`, and update `rubric.py:178-203` & `pipeline.py:1465, 2544` to empirical corpus averages (`Flash Batch $0.0040/p`, `Hydrogen Batch $0.019–$0.022/p`).
7. **2-Column Band-Split Guard (Before Wilson 1855 / Watt 1908):**
   - `_rescue_recitation_split_bands` (`pipeline.py:2124-2270`) currently cuts pages horizontally (`top` + `bot`), which scrambles 2-column layouts (`[Col1-top, Col2-top, Col1-bot, Col2-bot]`). Detect central vertical gutters (`x in 440..560`) and split **vertically** (`left` / `right` columns) on multi-column leaves.

### 3.3 Next-Wave Book-Specific Risks (`Stages 2–3`)
- **Pre-Flash Re-Routing Check (`english_prose` -> canary/re-profile before `2027-01-01`):** Audit/canary `land-systems-british-india-vol-1` (Hunterian diacritics + tables/maps -> likely `transliteration`), `remarks-husbandry-commerce-bengal-1804` (tables + `ſ`, where Flash's `spelling_note` hurts tables), `travels-in-mogul-empire-bernier-1916`, `tavernier-vol-1/2`, `gold-treasure-of-india-daniell-1884`, `some-south-indian-villages-slater-1918`.
- **`commercial-products-of-india-watt-1908` (`1,212` leaves):** Currently `tables` (`~$27–$32` Hydrogen); mostly 2-col prose encyclopedia -> run 10-page Flash vs. Hydrogen canary (`~$0.65`) first (potential `~$20` savings). Watch `>25 MB` `book_ast.json` limit at `library_staging.py:302`.
- **`glossary-judicial-revenue-terms-wilson-1855` (`766` leaves, 12 scripts):** Set `render_dpi = 350` + `32k` cap; run 10-page canary especially testing 1855 **Modi** type; before compiling, fix punctuation-splitting in `_validate_indic_script_consistency` (`scripts_and_orthography.py:317`), `_validate_latin_homoglyphs` (`L354`), RTL `<bdi dir="rtl">` (`C-08`), Syriac/Thaana split (`core/scripts.py:8`), same-page Col 1->2 continuation (`book_ast.py:1011`), `A..Z` slicing vs `is_binder_signature`, and multilingual `_backup_page_matches_primary` (`pipeline.py:762`).
- **`zumeendaree-accounts-carmichael-smyth-1839` (`154` leaves, `["Latin", "Bengali"]`):** Run 8-page canary (`enable_continuation_arbiter = false`); add script-mismatch guard in `_boundary_needs_vlm_arbiter` & `tables.py:311-346` (`is_horizontal_spread_pair`) so facing Bengali-verso + English-recto accounts never stitch into one table; support Bengali `০–৯` / Perso-Arabic `۰–۹` numerals, `U+09F9` (`৹`), and Bengali `টাকা/আনা/গণ্ডা/কড়া` headers in `tables.py`.
- **`tdl.*` / Gazetteers (`archive_id` & `backup_archive_ids`):** Wire verified `backup_archive_ids` for queued books (`0/32` set today); add script-mismatch guard on `catastrophic_prose_omission` (`pipeline.py:1187`) in case any future `tdl.*` English volume carries Tamil OCR text.

### 3.4 Compiler, Validators, Rubric & Output Standards (`Stage 4a` — `$0` Offline Recompile)
1. **`C-01` Silent `fail_closed` Page Drop (`book_ast.py:313-324`):** Assign every `fail_closed` page to its enclosing/next section (`fp < next_sec_first_page` or last section), expanding `start_p`/`end_p` *without* shrinking `end_p` below `present_pages[-1]` (preserves shared-page splits and partial `--pages` runs), and assert `emitted_fail_pages == set(fail_pages)` + `compiled_edition.py` banner parity.
2. **Multi-Line `verse`/`epigraph`/`index_entry` Style Drop (`320` nodes across `27/47` books):** Add `split_tagged_lines(tagged_text)` in `core/tags.py` (reopening active spans across `\n`, preserving blank stanza breaks) and call it across all 5 renderers (`render_{web,epub,tei,print_and_data}.py`). Preserve verse indentation after `[LNN] ` (`normalize.py:57`), emitting leading `\u00A0` in Markdown `> ` to avoid CommonMark 4-space `<pre><code>` blocks, and enable `continues_from_prev` cross-page `verse` joins (`book_ast.py:765, 1013`).
3. **`72` Silently Dropped Archival `margin_note` Blocks (`book_ast.py:504-615, 2869`):** Allow attachment to `table`/`heading`/`figure` nodes or emit unattached non-furniture `margin_note`s standalone in reading order (recovers genuine marginalia in `journey-vol-i/ii/iii`, `eic-first-letter-book`, `naoroji-1887`).
4. **Tables, Raised Decimals & Honest Verification Badges (`VAL-02`, `tables.py`, `render_print_and_data.py:222-228`, `taxonomy.py:276-308`):**
   - Scope `·` (`U+00B7`) conversion strictly to numeric context (`(?<=\d)·(?=\d)`, `(?:^|(?<=\s))·(?=\d)`, `(?<=\d)·(?=$|\s)` — validated on `1,628/1,629` middot cells across 12 books while sparing `· United States`).
   - Stop stripping mid-number `*` (`65*82` -> `table_suspect_ocr_digit`); guard `_TOTAL_LABEL_RE` against `"Total population"`; validate `20` standalone horizontal `Total` columns; avoid fusing `group_table_blocks` across `footnote` sub-tables (`VAL-07`).
   - Have `validate_tables` emit positive `checked_table_block_ids` + `compositor_variant` status directly. Require `checked_table_block_ids` **and** zero review/compositor variants before stamping `arithmetic_verified=True` / `verified_total` (eliminates `148/375` false `verified_total` stamps: `86–98` unjudged + `91–107` compositor mismatches), add `verification_status` + `has_unclear` (`3,406` tidy rows) to Tidy CSVs, and fix `taxonomy.py:276-308` (`8` books with `0` verified-total tables currently badge `"100% Arithmetic-Checked"`).
5. **Reconciled Rubric & `D37` Provenance (`rubric.py`, `validation/__init__.py`, `apparatus_and_integrity.py`, `proofing/corrections.py`, `reports.py:309`, `rare_characters.py`):**
   - **One unified tier function**, separating *diplomatic/scan review items* (`unclear_ink_span`, `orthographic_diacritic_drift`, `table_total_mismatch`, `footnote_marker_mismatch`, `control_characters_removed` — never block `community`) from *machine/structural corruption* (block `blocked_draft` on `critical > 0`, `failed_pages > 0`, `compiled_edition_defect > 0`, `unmatched_corrections > 0`, `script_garble + fused_indic_scripts + impossible_transliteration_letter >= 5`, `column_zigzag >= 5`, `suspected_text_omission >= 3`, `p1 < 15.0`, or `total_score < 50.0`). Prevents `total_score < 70` from blocking damaged `community` books while closing Carbon's `P1=25, P4=0` loophole!
   - **Unlock `source_certified` under `D37`:** Hash-matched `pnum in verified_set` (`signoff_method == "human"`) must clear page-level `review` items (`D4` rule, fixing the Carbon-caught `validation/__init__.py:84-124` lockout on `control_characters_removed` / `table_ragged_columns` / `unlabelled_footnote` / `suspected_text_omission`). Align `is_human_verified_record()` & `record_page_proof()` (`corrections.py:492-609`) with `D37` (1 human = `verified`, fail-closed empty `page_text_sha256` & `source_page_sha256`, reject `"community"`), fix `reports.py:309` (`human_verified_pages`), and resolve the `6` `100.0` `community` paradox books (`control_characters_removed`).
   - Flag duplicate sibling section titles (`jevons-1915`) and `; \d+` garbled TOC titles (`guide-to-india-office-records-1919`) in Pillar 1; strip footnote callouts in `rare_characters.py`; enforce `1 <= colspan, rowspan <= 64` (`C-04`); harden fuzzy-anchor matching (`>= 12` chars + unambiguous match, `C-10`) and `—f<sup>o</sup>`/`C<sup>o</sup>`/`L<sup>d</sup>`/`y<sup>e</sup>` (`core/tags.py:404-437`).
6. **Project Gutenberg / Standard Ebooks / TEI P5 Output Standards:**
   - **TEI P5 (`render_tei.py`):** Level-aware `<div type="subsection">` stack (`5,455` `divTop` errors), `<cit type="epigraph"><quote>` (`16` mid-div errors), `<list type="footnotes"><item><note .../></item></list>` (`527` invalid `<div type="apparatus">` blocks!), valid TEI `<row role>` (`L463`), `<facsimile>` / direct IA `facs` URIs (`15,411` dangling `edRef`s), `<front>`/`<body>`/`<back>`, `<encodingDesc><editorialDecl>`, `type="unlinked"`. Gate all compiled books against **`tei_all.rng`** (`0` errors).
   - **EPUB 3 (`render_epub.py`):** W3C EPUB Accessibility 1.1 metadata (`schema:accessMode*`, `accessibilityFeature`, `accessibilityHazard`, `accessibilitySummary`), DPUB-ARIA roles (`doc-noteref`, `doc-footnote`, `doc-backlink`, `doc-chapter`/`doc-preface`/`doc-index`), `<nav epub:type="landmarks">`, rich Dublin Core (`dc:source`, `dc:rights`, `dc:date`, `dc:subject`, `file-as`), remove hardcoded `#181614` body text color (dark-mode safe), style `.verse`/`.toc-line`/`.imprint`, downsize non-map plates (`1000 px / q68`, maps `1600 px` -> halves `periplus`'s `16.6 MB` EPUB). Gate all compiled books with **W3C `epubcheck`** (`0` FATAL/ERROR).
   - **Markdown, Print HTML & Path Hygiene:** Preserve `[[NOTE:...]]` inside Markdown table cells (`187`) AND table captions (`7`, `render_print_and_data.py:956`), move edge spaces outside `*...*`, add `#anchor` + `[p. folio]` links to Print endnotes (`47/47`), scrub `/home/bebhuvan/` from `edition_manifest.json` (`compiled_edition.py:330`), emit `data-fallback-scan` only when local scans exist.
   - **`$0` `akshara review-sheets`:** Build numbered visual contact sheets from open hotspots, non-ASCII `rare_character` outliers (`vol-01` `Jahāngġr’s`/`qabġl`), and high-precision `witness_numeric_diffs` restricted to flagged tables (`4,158` diffs on disk).

### 3.5 Proofing & Publishing Unification (`Stage 4b`)
1. **Finish `akshara_proofing` under `D37`/`#20` before deleting `proofing_site.py`:**
   - Extract a ~120-LOC headless `export_proofing_shards()` (seeded directly from `prepare_post_correction_blocks` so shards stay 100% self-contained per leaf with exact `page_text_sha256`), and repoint Web Reader proofing links BEFORE retiring `proofing_site.py` (`2,382` LOC) + `workers/pr_relay/worker.js` (`validate-edition --strict-shelf` safety).
   - Fix `seed_from_pipeline.py:229`: `${pnum - 1}` IA IIIF leaf index (or `originals.report.json` mapping), default `useOpenSeadragon: true`, seed all 47 books (`all` pages, non-destructive incremental DB update).
   - Fix `src/worker.ts:340`: cursor-paginated `/api/export?after_event_id=N` (fixes the 1,000-event stall) + `Origin` checks on cookie `POST`s + flag rate-limit.
   - Update `src/engine.ts` (`L297, 305, 378, 462-467`) for `D37`: single-step `save_and_verify` for `trusted`/`maintainer` (`0s` dwell and no 60-page/day cap for `maintainer`), distinguishing 1-person vs 2-person verification cleanly.
   - **Replace lossy `page_text_codec.py` with lossless `books/<id>/human_pages/pNNNN.json` + `proof_ledger.json`** (retaining `[@block_id]`, footnotes, sidenotes, and 2D table `colspan`/`rowspan`/`role`; when `source_page_sha256` matches, `prepare_post_correction_blocks` loads human blocks directly per Decision `#9`) + add local `akshara signoff-page` CLI + Miniflare/Vitest tests on `src/worker.ts`/`src/engine.ts` + provision D1 & commit.
2. **Unify Publishing (`akshara_new` -> `akshara_library` -> `akshara_site_v2`):**
   - Move Hugo chapter generation (with `margin_notes` & `page_anchor`s) + 8-archetype covers cleanly into `akshara_new` so `akshara_site_v2/scripts/sync_from_pipeline.py` (`1,488` LOC) shrinks to a thin manifest copier.
   - Sync all compiled editions, initialize/commit `akshara_library`, preview locally, and deploy `akshara_site_v2`.

---

## 4. Explicitly Cut or Deferred (Do Not Waste Solo Budget Here)

| Cut / Deferred Item | Why (Evidence-Backed) |
|---|---|
| **Trimming `prompts/page_extract.md` examples** | **CUT.** Saves only `~1,850` tokens (`$0.00138/p`, `~$4.15` across 3k Hydrogen pp.) — less than `$4.84` needed to re-run `D5`/`D10` exam, while risking 4 structural demonstrations (`rowspan` shadow, stacked cell, unlabelled split fn, `[L01]` + Devanagari). |
| **`EXT-10` `cells`-only wire schema** | **DEFER.** Empirical replay across all `15,356` raw pages showed `text` omission saves only `13.8%` on table pages (`1.3%` corpus-wide, `<$0.25`/book) vs `$3.30` exam cost. |
| **Naive generic 10-page canary `spelling_note`** | **CUT as generic.** Testing `derive_spelling_note` (`MIN_OCCURRENCES=3`) across 8 `english_prose` books yielded only `0–3` words; use hand-picked accent-dense canary pages (`14–43` words) or ~25-page mini-pass. |
| **`fonttools` EPUB font subsetting** | **DEFER.** Not installed; device serifs + CSS fallback handle Latin books cleanly; revisit only for `C4` primary Indic EPUBs if tofu appears. |
| **Big-bang `size-budget` file splits** | **DEFER.** Retiring `proofing_site.py` drops `2,382` LOC immediately; split `book_ast.py`/`pipeline.py` incrementally as touched rather than risking pre-wave regressions. |
| **`akshara_proofing` public signups & R2 mirrors** | **DEFER.** Keep invite-only (`DECISIONS.md` #17) until `>3` active external volunteers exist. |
| **Expanding paid `verify-hotspots` or `akshara_radar` overhaul** | **DEFER.** Replace paid prose verification with `$0` `akshara review-sheets` + D30 scan crops; keep `akshara_radar` paused until next sourcing sprint (fix `E-02` rights checks before next harvest). |

---

## 5. Staged Execution Roadmap & 3-Ring Cross-Archetype Validation

Never push unverified bulk edits onto `main` or test on 1–2 synthetic samples alone:

1. **Stage 0 — Live Risk Takedown & Disk Cleanup (`20 mins`, `$0.00`):**
   - Clean `akshara_site_v2` `origin/main` (remove 3 copyrighted items, fix `imperial-gazetteer` IA link + `henry-beveridge.md`), verify Hugo build, deploy `akshara.ink` with Bhuvanesh's OK; run `akshara gc --apply` (`20.6 GB`) + `git worktree remove` on `akshara_new-claude` (`2.0 GB`).
2. **Stage 1 — Lean Extraction/Ingest Patch (Branch, `$0.00`):**
   - Land *only* Section 3.2 extraction/ingest/cost fixes.
   - **Validation Gate:** `./verify` (`314+` tests), in-memory PyMuPDF `90°/180°/270°` proofs (`corr >= 0.99`), `ING-01` fast check 100% parity across all cached masked PDFs, corpus replay of corruption vetoes across all `15,356` raw pages (`100%` slip recall, `0` false positives on `eic`/`vol-09`/`palas`/`vol-04`), and `cost.py` concurrency proof.
3. **Ring 3 — Multi-Archetype Live Canary Matrix (`~$2–$3`, with Bhuvanesh's explicit OK per run):**
   - Run 6–10 page `--kind experiment` canaries across 5 distinct upcoming archetypes before full waves: (1) clean `english_prose`, (2) transliteration/apparatus (`land-systems-vol-1` or `remarks-husbandry-1804`), (3) `watt-1908` 2-col Flash vs Hydrogen, (4) `wilson-1855` 350 DPI 12-script + Modi, (5) `zumeendaree-1839` bilingual Bengali/English. Inspect every leaf against scans & `cost_ledger.jsonl`.
4. **Stage 2 — Bank Half-Price `english_prose` Flash Wave Before `2027-01-01`:**
   - Gate-0 copyright clear each book -> `fetch-archive` -> `triage-pdf` -> canary -> `--kind canonical --batch` at `$0.0039/p`.
5. **Stage 3 — Hydrogen Wave (`wilson-1855`, `zumeendaree-1839`, `tables`, Gazetteers):**
   - Run after Flash wave or once Stage 1 + Ring 3 canaries clear (no Jan 1 price increase).
6. **Stage 4a — `$0` Archival Compiler, Rubric & External Standards (Branch, Full 47+ Book Replay):**
   - Land Section 3.4 upgrades + optional `$0.05` 10-book A/B test of LLM-drafted `chapter_map.json` (kill criterion: `>2/10` errors).
   - **Validation Gate:** `./verify` + `validate-edition --all --strict-shelf` + **official W3C `epubcheck` (`0` FATAL/ERROR on all books)** + **official `tei_all.rng` (`0` errors on all books)** + full before/after corpus diff across all compiled editions verifying `320 -> 0` multi-line style drops, `72 -> 0` dropped margin notes, `194 -> 0` dropped MD table/caption footnotes, `148 -> 0` false `verified_total` tables, `8 -> 0` false arithmetic badges, `0` unexpected prose diffs.
7. **Stage 4b — D37 Proofing Cutover, Dead-Code Deletion & Public Deploy (`$0.00`):**
   - Fix `akshara_proofing` + Miniflare/Vitest runtime tests -> preview deploy -> proof 3 real pages end-to-end (IA IIIF -> save/verify -> cursor export -> `akshara intake` -> recompile + re-extract survival test) -> retire `proofing_site.py` + `pr_relay` -> unify Hugo export -> commit & push `akshara_library` and `akshara_site_v2`.

---

## 6. Cross-Model Workflow ("Carbon Builds, Neon Verifies")

- **Recommended split:** Open a fresh **Gemini 4 Carbon (High)** session to implement each small slice cleanly on a feature branch; pair it with **Orchestrator (Neon)** as an independent adversarial verifier (running `./verify`, full-corpus diffs, PyMuPDF/JSON proofs, `epubcheck`, and `tei_all.rng`) before merging each slice to `main`.
- **Copy-paste starter prompt for the fresh Carbon session:**

```text
Read:
1. akshara_new/AGENTS.md
2. akshara_new/DECISIONS.md (especially D31–D37)
3. akshara_new/reviews/2026-11-20-pre-wave-audit-and-execution-handover.md

We are executing the handover plan one small, test-gated slice at a time — do NOT rewrite everything at once, and ask for explicit approval before any remote git push, destructive deletion, or paid API run.

Start with Stage 0 (live copyright cleanup in akshara_site_v2, akshara gc --apply, and inspecting/removing dead akshara_new-claude), verify everything locally, and report exact diffs before we move to Stage 1 on a clean branch.
```

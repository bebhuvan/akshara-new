# Hard-Won Empirical Lessons (`akshara_rebuild` -> `akshara_new`)

Every rule below was paid for across **444 extraction runs, 39 historical Indian books, and `$181.11` of API spend** in `akshara_rebuild`. Future contributors and AI agents must read this file before changing prompts, validators, or model routing.

---

## 1. Source Scan & Pre-Processing Laws

1. **Archive.org "Text PDFs" Blot Small Type — Always Rebuild from `_jp2.zip`**:
   - Archive.org's downloadable PDF compresses text masks aggressively, turning 6pt footnote numerals, superscripts, and short words into solid dark blobs (measured on Gandhi's *His Own Story*, scoring 36–310 blot pixels per page). Models reading the PDF render either hallucinate under the blot or drop the word.
   - *Law*: Always rebuild `.originals.pdf` by overlaying the clean `<id>_jp2.zip` camera leaves onto the original PDF geometry (preserving the embedded OCR layer as a secondary text witness while ensuring visual renders come from unblotted JP2 pixels), verified page-by-page via `scandata.xml` (`addToAccessFormats != false`) and >=0.90 thumbnail correlation.
2. **Tissue Guards Over Plates Produce Bilingual Ghost Hallucinations**:
   - Protective tissue leaves facing frontispiece portraits carry faint mirror-image ink transfer (`global ink < 0.5%`, localized smudge patch). VLMs asked to transcribe them invent plausible Victorian captions out of thin air.
   - *Law*: Pages with very low global ink and sparse local ink that have no printed folio fail closed as `blank` / `tissue_guard` before any model call.
3. **Outer Flyleaves Carry Library Residue Masked as Illustrations**:
   - University bookplates (e.g., Cornell University Library on p. 4 of Dutt's *Famines*), accession stamps, and Google/Microsoft scan notices are often typed as `illustration` or `caption` rather than `noise`.
   - *Law*: Outer flyleaves matching library/digitization watermark patterns are tagged `scanner_residue` and excluded from reader prose/figures in `BookAST` while preserved in `BlockIR` evidence.
4. **Sideways Broadside Tables Need Visual Verification, Not Blind Rotation**:
   - Broadside tables printed rotated 90° (e.g., Naoroji p. 501, Dutt p. 317) frequently carry <35 chars in the embedded OCR layer. Rule-slicing helps single-table leaves, **except** when two tables sit side-by-side on one rotated leaf (where vertical rules slice across the twin headers).
   - *Law*: De-rotate sideways pages to reading orientation before extraction, guard against multi-table splits, and emit a visual preview artifact.

---

## 2. Vision-Language Model Behavior Laws

5. **Models Are Great Readers and Terrible Character-Offset Accountants**:
   - Asking a VLM to emit 0-based Unicode codepoint offsets (`start`, `end`) for `style_spans` wasted ~50% of output tokens, caused `MAX_TOKENS` truncations on dense TOCs/indexes, and leaked offset arithmetic into `note_label` (Horrwitz p. 119).
   - *Law*: Models emit constrained inline tags (`<i>`, `<b>`, `<sc>`, `<sup>`, `<sub>`, `<unclear>`); deterministic Python code computes spans.
6. **Autoregressive Table-Total Self-Reconciliation Is Real and Deadly**:
   - On Dutt p. 314, both Gemini 3.7 Flash and Qwen 3.7 Flash misread smudged `1,88,175` as `1,83,175` — and then **5 out of 6 passes rewrote the printed total `3,38,502` as `3,33,502`**, silently reconciling the printed total to match their own misread addend! Cross-model agreement and column-sum checks both passed the wrong numbers!
   - *Law*: Never rely solely on full-page top-to-bottom decoding for statistical totals. Crop the `TOTAL` row in isolation (**Blind Totals Strip Witness**) so the model cannot see the addends above when reading the printed total; compare that blind total against the column sum of the full-page addends!
7. **Gemini 3.x & 4.x Model Quirks That Cost Real Money**:
   - `gemini-3.7-flash` and `gemini-3.8-flash` reject `thinking_level="minimal"` with HTTP 400 (causing 18 silent fallbacks to expensive rescue models on an anthology run). Enforce floor `"low"` on `3.7*`/`3.8*` (`gemini-3-flash-preview` supports `"minimal"` cleanly and serves as a `5.9s` / `$0.0068` secondary fallback).
   - Never set `temperature=0.0` on Gemini 3.x or 4.x models (degrades reasoning and loops on dense layouts); omit temperature to keep model-native sampling.
   - **Gemini 4 Thinking-Budget Starvation on Dense Tables**: On 40-row statistical appendices (`Dutt p. 314`), running `gemini-4-argon` or `gemini-4-carbon` with `thinking_level="high"` and `max_output_tokens=16384` burns the token budget on internal reasoning tokens and truncates JSON output (`0` output chars on `carbon`). Always pair `thinking_level="low"` with `max_output_tokens=32768` on surgical table adjudication (`gemini-4-argon` achieved the best `2`-mismatch score on `p. 314`).
   - **Eliminating Gemini `RECITATION` via `[L01]` Scanline Prefixing**: Gemini's output-stream recitation filter trips on consecutive memorized n-grams of 19th-century books (`100%` `RECITATION` on Dutt `pp. 59 & 81` without prefixing). Prefixing multi-line prose/footnote lines with `[L01] `, `[L02] `, ... breaks sliding n-gram windows every ~10 words (`100% -> 0%` `RECITATION` live), and `strip_scanline_markers` strips `[L01]`..`[L999]` deterministically at ingest while preserving `\n` line breaks. Back this with `gemini-3-flash-preview`, inter-line 2-band horizontal splitting, and disjoint `qwen_cloud/qwen3.7-flash` (`DASHSCOPE_API_KEY`; avoid OpenRouter `qwen3.8-flash`, which burns `8,191` reasoning tokens and hits `length`).
   - **Native `[ymin, xmin, ymax, xmax]` Coordinate Transposition**: Gemini 3.x and 4.x models natively emit `[ymin, xmin, ymax, xmax]` even inside `"bbox"` fields documented as `[x0, y0, x1, y1]`. `_detect_yx_swapped_wire_bboxes` in `normalize.py` detects page-wide swapped boxes and transposes them automatically so 450-DPI Blind Totals Strip crops never slice vertical strips instead of horizontal `TOTAL` rows.
   - Transient HTTP `429` / `503` must use exponential backoff + jitter on the primary route — never immediately burn an expensive rescue call or switch vendors on a rate-limit hiccup.
8. **Output-Derived Routing Beats Embedded-OCR Pre-Routing**:
   - PyMuPDF extracts ruled tables one cell per line, so regexes looking for intra-line whitespace gaps missed **9 out of 9** ruled statistical tables in Dutt while flagging 338/352 prose pages as poetry!
   - *Law*: Route specialized passes (table dual-witness, blind totals strip, 2-page continuation/apparatus arbiter) from the **primary VLM's structured block types**, never from brittle OCR-layer regex heuristics.

---

## 3. Diacritics, Scripts, and Rescue Veto Laws

9. **19th-Century Indology Uses Acute & Circumflex, Not Just Modern IAST Macrons**:
   - Books printed before ~1905 (Elphinstone, Hunter, Wheeler, Grierson) use Jonesian/Hunterian accents (`Rájput`, `Muhammadí`, `Súdra`, `Bráhman`, `Kâshmîr`).
   - *Law*: Both prompts and validators must treat IAST macrons/dots AND Hunterian acutes/circumflexes as first-class orthography, and the **Intra-Book Orthographic Drift Detector** flags pages where a word consistently accented across the book (`Rájput` x42) suddenly appears bare (`Rajput`) due to silent model normalization.
10. **NFD Diacritic-Loss Veto on Rescues**:
    - An alternate-vendor rescue pass (e.g., Qwen or DeepSeek) may resolve a structural warning while silently stripping 30 IAST diacritics on the page.
    - *Law*: Before replacing a primary extraction with a rescue candidate, compare NFD combining-mark counts (`unicodedata.normalize("NFD", text)`). Veto any rescue that drops significant diacritics unless explicitly approved.
11. **Indic Combining Marks Survive NFC — Never Flag Normal Matras as Garble**:
    - Unlike Latin accents, Devanagari/Kannada/Tamil vowel matras and viramas remain combining codepoints after NFC. A naive combining-mark density check flags every legitimate Sanskrit or Hindi verse as OCR garble.
    - *Law*: A combining mark is "stray" only when its Unicode script disagrees with its base character's script or fails to NFC-compose onto a Latin base.

---

## 4. Footnotes, Page Boundaries, and Compilation Laws

12. **Symbol Sequences Restart and Include `‖` and `¶`**:
    - Period printers use `* † ‡ § ‖ ¶` (and doubled `**`, `††`), often restarting at `*` mid-page or using superscript letters (`a`, `b`, `c`) inside tables while numbered notes run in body prose. Two-column footnotes also wrap from bottom-left to top-right (`y_right < y_left`), so sorting purely by vertical `y0` scrambles note order.
13. **Cross-Page Split Footnotes Are Unlabelled on Page `N+1`**:
    - When a long footnote spills onto the bottom of the next page above that page's own numbered footnotes, the continuation has **no `note_label`**. Treating `note_label=null` as an error leaves half the note orphaned.
    - *Law*: Footnotes carry `continues_to_next` / `continues_from_prev`; the 2-Page Continuation Arbiter merges the unlabelled top-of-apparatus continuation on page `N+1` directly onto the open trailing footnote of page `N`.
14. **Single-Column Disqualification Hides `1` -> `I` Table Errors**:
    - Skipping an entire table column when one cell contains non-numeric text (`I,240` for `1,240` or `8o` for `80`) silences `table_arithmetic` on the exact column containing an OCR defect!
    - *Law*: When >=75% of a column's data cells are numeric and 1–2 cells contain digit-lookalike letters (`I`, `l`, `O`, `o`, `S`, `B`), emit a high-priority `table_suspect_ocr_digit` hot-spot on that exact cell AND test column reconciliation under the candidate digit reading.
15. **Decouple Human Proofing from Ephemeral Runs & Full-Book Hashes**:
    - Hashing the whole book's `blocks.json` invalidated 400 pages of human proofreading when one typo on page 12 was fixed; keying `split` corrections only by `p0012-b0004` broke replay on re-extraction.
    - *Law*: Store corrections in `books/<book_id>/corrections/` with text-anchor matching (`anchor_prefix`, `anchor_suffix`, normalized text hash) and track human sign-off per page in `books/<book_id>/proof_ledger.json` (`source_page_sha256` + `page_text_sha256`).
16. **Reader Pencil Ticks & Octavo Gathering Signatures Masquerade as Apparatus and Folios**:
    - Library copies carry faint diagonal pencil ticks (`/` or `'` beside sentences, e.g., Cornell reader marks on Dutt `p. 81`) that VLMs misread as `<sup>1</sup>` callouts on pages with zero footnotes, and bottom-margin printer's gathering signatures (`b`, `G`, `H`, `2 A`) get transcribed as `page_number` folios.
    - *Law*: Prompts explicitly forbid mistaking handwritten marginal pencil strokes for printed superscripts, and `normalize.py` filters binder signatures (`is_binder_signature`) while interpolating unnumbered chapter openings via piecewise-constant leaf-to-folio offsets (`solve_monotonic_folios`).
17. **The Three-Stage Page Resolution Trap (Archive File Choice vs. PDF Point Metadata vs. VLM Tokenizer Budget)**:
    - Resolution bottlenecks occur independently at three stages:
      1. *Source File*: Archive.org `_bw.pdf` (1-bit JBIG2) destroys diacritics and digits (`3`->`8`); standard derivative `.pdf` uses MRC split layers (`100–167 DPI` color background like `584x888 px` on Gandhi or `461x763 px` on *Behar Proverbs* + lossy foreground mask) or `150 DPI` scans (`725x1293 px` on *Indian Nights' Entertainment*). Rendering a `150 DPI` derivative PDF at `400 DPI` creates empty magnification, whereas `_jp2.zip` holds clean `300–400 DPI` (`~1750x2700` to `2600x4000 px`) camera scans.
      2. *PDF Render Scale*: Blind `zoom = dpi / 72.0` trusts arbitrary PDF `page.rect` metadata — downsampling `360 DPI` JP2 scans by 17% on `350x533 pt` octavo trims (`1753x2665 px` -> `1461x2221 px` at `300 DPI`) while exploding `1 pt = 1 px` (`img2pdf`) pages to `10,000x15,000 px` (`150 MP`).
      3. *VLM Vision Budget*: Even crisp PNGs get downsampled inside Gemini unless `media_resolution="MEDIA_RESOLUTION_ULTRA_HIGH"` (`~2,240` tokens/page, only `+$0.0005/page` on `gemini-3.8-flash` Batch API) preserves 6pt footnotes, diacritics, and `Rs. a. p.` numerals.
    - *Law*: (a) Always ingest `_jp2.zip` + `.pdf` + `_scandata.xml` -> `.originals.pdf` when `archive_id` exists (`akshara fetch-archive`), treating matching zero-variance blank/marbled flyleaves (`std -> 0`) as `1.0` correlation rather than zero-norm `0.0`; (b) render pages 1:1 with native embedded sensor pixels (`page.get_image_info()`, bounded to `2200–3600 px` portrait / `4000 px` landscape) rather than blind `DPI`, using `450 DPI` / 1:1 unscaled crops on `Blind Totals Strip` rechecks; and (c) audit true optical DPI & MRC split layers up front in `triage-pdf` while keeping `MEDIA_RESOLUTION_ULTRA_HIGH` as the default for `C2`–`C4` historical volumes.
18. **Gemini Archival Safety Blocks, Batch 24h Cache TTL, & Chinese Flash Model Bake-Off Laws**:
    - 19th-century historical treatises describing famines, rebellions, caste/penal codes, and colonial warfare can trigger default Gemini civic/harassment filters unless `safety_settings` explicitly sets `BLOCK_NONE` across `HARM_CATEGORY_HARASSMENT`, `HATE_SPEECH`, `SEXUALLY_EXPLICIT`, and `DANGEROUS_CONTENT` on both live and Batch JSONL requests; Batch Context Caches must also request `ttl="86400s"` (24h) so queued batch jobs never expire mid-flight.
    - Head-to-head 5-model Flash bake-off on Mann (1918, *Early History of the Tea Industry*):
      - **`gemini-3.8-flash`** (`100%` schema pass, `$0.0061/pg` live / `~$0.0031/pg` batch): **100% diplomatic fidelity** (preserved 1918 `'twentynine'` and printer typo `'treament'`), **100% table row/numeral accuracy** (`1853` read cleanly on p. 38), and honest unnumbered footnote reporting on p. 36 (exposing a real 1918 Calcutta compositor missing lead slug `21`).
      - **`gemini-3.5-flash-lite`** (`$0.0035/pg` live): fast for `C1` plain prose, **but** collapsed multi-row p. 38 statistical data into a single newline-joined cell, misread `1853` as `1858`, and **hallucinated `note_label="21"`** on p. 36 by inferring sequential numbering not printed in the ink.
      - **`qwen_cloud/qwen3.7-flash`** (DashScope requires `vl_high_resolution_images=True` + `enable_thinking=False`, `$0.0038/pg`): strong disjoint prose witness that preserved `'treament'`, **but** dropped table header rows and misread `1853` as `1858`.
      - **`qwen_cloud/qwen3.8-flash` & `deepseek/deepseek-flash`**: **both silently modernized `'treament'` -> `'treatment'`**; `qwen3.8-flash` failed strict JSON schema on `25%` of pages (`2/8`), while `deepseek-flash` was `3x` slower (`114.5s`), `1.8x` costlier (`$0.0111/pg`), and misread `1853` as `1858`.
    - *Law*: Keep **`gemini-3.8-flash`** as the canonical primary model (`gemini-3.6-flash` same-API fallback, `qwen3.7-flash` disjoint recitation witness with NFD diacritic-loss veto); never use `qwen3.8-flash` or `deepseek-flash` as primary archival extractors.
19. **Cap-Height Asterisks, Vulgar Fractions (`43<sup>4</sup>⁄₁₀`), Georgian Ordinals (`2<sup>d</sup>`), & Orphan Provenance**:
    - 18th/19th-century compositors (Buchanan 1807, Thorburn 1886, Sarkar 1920) set `*`/`†` callouts at cap-height after punctuation (`districts,*`), at the start of sub-paragraphs (`† From 40 to 50 per cent.`), inside `list_item` inventories, or consolidated as `note_label="*, †"`, while printing vulgar fraction numerators (`3<sup>223</sup>⁄₁₀₀₀`, `43<sup>4</sup>/10`) and Georgian ordinals (`1<sup>st</sup>`, `2<sup>d</sup>`, `3<sup>d</sup>`) in superscript.
    - *Law*: Exclude fraction numerators (`⁄`/`/`/`₁..₉` suffix) and ordinals (`st|nd|rd|th|d` after digits) from `extract_inline_markers` and `INLINE_CALLOUT_SUP_RE`; promote attested bare symbols across `body`, `heading`, `blockquote`, `verse`, `table_row`, `caption`, and `list_item`; render genuine unlinked notes with explicit `[Unlinked note, p. <folio>]` provenance; and emit contributor-ready `[Plate / Map / Illustration: <Title> (p. <folio>, scan leaf <N>)]` markers across all reader formats.
20. **CSX$\rightarrow$CP1250 Sanskrit Pretraining Mojibake Leak & Two-Up Horizontal Footnotes**:
    - On dense Sanskrit epigraphic pages (e.g. Banerji 1915, *The Pālas of Bengal*, `3/105` leaves), frontier VLMs occasionally slip from visual reading into memorized 1990s INDOLOGY web scrapes whose 8-bit CSX+ encoding was corrupted into CP1250/Baltic mojibake (`ģ` `U+0123` for `ī`, `ţ` `U+0163` for `ū`, `ř` `U+0159` for `ś`, `ḃ` `U+1E03` for `ḍ` — e.g. `Mahģpāla`, `Raṇaœţra`, `Rāḃhā`), while legitimate Indological texts use `U+0310` (`COMBINING CANDRABINDU` `om̐`), Fleet/*Epigraphia Indica* `ḿ` (`U+1E3F`), and Hungarian Orientalist `ő`/`ű` (*Csoma de Kőrös*). Meanwhile, Asiatic Society printers set short consecutive footnotes two-up on one line (`<sup>6</sup> J.A.S.B...    <sup>7</sup> Cat. Bodleian...`).
    - *Law*: Veto any primary extraction containing $\ge 2$ CSX mojibake codepoints (`_wire_has_csx_mojibake` in `pipeline.py`) to force a clean visual re-read, allow `U+0310` / `ḿḾ` / `őŐűŰ` in `scripts_and_orthography.py`, and split sequential multi-space horizontal footnotes (`N -> N+1`) in `normalize.py`.
21. **Unfolioed Chapter Openings, Misprinted Folios, Outer-Margin Shoulder Furniture, & Publisher Price Catalogs**:
    - Georgian and Victorian quartos (e.g. Buchanan 1807, *Journey from Madras*) routinely (a) place `INTRODUCTION.` *before* `CONTENTS.`, (b) print interleaved `CHAPTER I.` headings above `>160`-char geographic itinerary TOC rows (`| page 1`), (c) omit the printed folio on `CHAPTER I` p. 1 (`fol=None` before `fol=2`) or misprint a single folio (`136`, `157`, `138` where `CHAPTER III` starts on `137`), and (d) repeat outer-margin shoulder headers (`CHAPTER\nI.`) on every verso/recto leaf — breaking mid-sentence cross-page continuation (`"...and in these" -> "have been formed rice fields..."`). Meanwhile, journal monographs (*Memoirs of the Asiatic Society of Bengal*) bind multi-page `(Price Rs. ...)` wrapper catalogs at chapter/index boundaries.
    - *Law*: Interpolate missing or misprinted TOC target folios from neighbor leaves (`p_neighbor - delta` for `delta in (-1, 1, -2, 2)`), pair interleaved TOC headings and strip `page `/`p. ` prefixes, preserve pre-`CONTENTS` `PREFACE`/`INTRODUCTION` sections, suppress repeated bare shoulder headers (`_is_repeated_section_furniture`) across continuation leaves (`pnum > start_p`), and consolidate `>= 3` `(Price `-entry publisher catalogs into `backmatter`.
22. **Batch vs. Live Veto Parity, `$0` Witness Omission Detection, & Proofing Studio `BookAST` Key Alignment**:
    - Any quality gate wired only to Live interactive extraction creates a silent quality regression the moment full books run via `--batch` (`50%` discount); similarly, silent partial-page VLM omissions go unnoticed unless cross-checked against the embedded `.originals.pdf` OCR witness, and schema-key drift between `BookAST` (`block_ids`, `label`, `source_block_ids`) and downstream UIs breaks click-to-edit on `Assembled Reading` paragraphs.
    - *Law*: Wire `_veto_corrupted_wire_page` (CSX mojibake, `>= 24`-char `6x` decoder loops exempting dotted TOC leaders, and `< 12%` catastrophic prose omission) identically across Live primary, Gemini Batch primary, and Rescue passes; enforce a `$0` `suspected_text_omission` validator (`< 55%` alpha coverage on `>= 900`-alpha witnesses); project `BookAST` `block_ids` per page across `[[FOLIO:p:f]]` turns so `100%` of `Assembled Reading` blocks and footnotes remain clickable in Proofing Studio; and batch multi-page `P1 -> P2` (`p1_proofed -> verified`) sign-offs via `page_signoffs[]`.

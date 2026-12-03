# Experiments: the canonical record (`docs/EXPERIMENTS.md`)

The one living record of every quality experiment in this repository: why it was run, how, what it
cost, what it showed, and what was decided. Keep it current; when a result changes, edit the result here
and add a dated line to the change log at the bottom. Short per-run entries with run IDs and spend still go
in `docs/LAB_NOTEBOOK.md`; decisions (with reasons and rejected options) go in `DECISIONS.md`; durable
laws go in `docs/HARD_WON_LESSONS.md`. This file ties them together.

Last updated: 2026-11-29.

---

## 1. What we are trying to do

Make faithful editions of public-domain Indian books from scans: every letter, accent, italic, footnote
and table cell as printed, nothing modernized, nothing "corrected" (see `AGENTS.md` rule 4). The aim of
experiments is to raise that fidelity on the hardest pages without adding fragile machinery, and to know
by measurement, not by impression, whether a change helps.

Two failure modes this record exists to prevent:
1. **Claims without evidence.** Generation 6 reported "100/100" and "Scan-Audited" on books that had real
   errors and had not been checked page by page (`DECISIONS.md` D4, D5). Every claim here must point at a
   scorecard or a run.
2. **Rewrites instead of measured fixes.** Change one thing, measure it on the exam, keep it only if it wins.

---

## 2. How to run an experiment (protocol)

1. **State the question and the class it targets** (e.g. "fewer diacritic errors on transliteration-heavy
   prose"). Say what would count as a win before running.
2. **Estimate the cost and get Bhuvanesh's explicit OK** for any paid call, with a hard cap per run. Caps
   are checked after each call, so with 8 calls in flight they can overshoot by a few calls.
3. **Tune on the tuning half only** (`set: "tuning"` in `benchmarks/exam/exam.json`, 27 pages). Never put
   exam pages, or text from their answer keys, into a prompt.
4. **Measure noise**: if the change is a re-read, compare against a plain repeat of the base read
   (`flash-repeat`), not only the original run. Character and table-cell counts swing by about a third
   between identical runs; diacritic errors barely move (section 6.1).
5. **Judge mainly by diacritic ("special character") and italics errors per class, plus added marks**
   (words where the reading has an accent the print does not). A lever that adds marks fails the fidelity
   rule even if other numbers improve.
6. **Confirm on the held-out half** (27 pages) before anything becomes a default.
7. **Record**: scorecard committed (`benchmarks/exam/scorecards/`), a `LAB_NOTEBOOK.md` entry, a
   `DECISIONS.md` entry, a row in section 6 here, and a law in `HARD_WON_LESSONS.md` if it is durable.
8. **No gimmicks.** Not allowed: tuning scoring rules until a preferred model wins; prompts containing exam
   text; "fixes" that guess or normalize text; voting that picks a reading without looking at the image;
   anything that only helps on exam pages. Allowed: reading the print better (model, image, instructions
   grounded in what is printed), structure decided from evidence, and flags that send a person to look.

---

## 3. The exam (`benchmarks/exam/`)

**Pages.** 54 fixed pages: 31 from this repo's books, 23 from generation 5's documented failures (read-only
donor repo). Classes (a page can have several): diacritics/ligatures 26, footnotes 14, dense small type 8,
statistical tables 8, cross-page joins 7, Indic/Arabic/Persian script 7, plates/maps 7, margin headings 6.
Each page records the source PDF, page, SHA-256 and a stored 2000-px greyscale JPEG (`scans/`). All 54 are
also combined, in manifest order, into the book `exam-v1` (`sources/exam-v1.pdf`, sha-pinned) so a reader
can be run on the whole exam with one command, primary read only (fallbacks, rescues, table double-checks
and the continuation arbiter are switched off in `books/exam-v1/book.toml`).

**Answer key** (`references/<id>.json`). Status `adjudicated`: the best machine reading (or, for donor
pages, a fresh transcription) checked line by line against high-zoom crops by AI adjudicators. **No page is
yet `human_verified`** (only a person may set that). Every correction and doubt is in the file's `notes`;
contested characters are in `<unclear>`. Known fragile keys: Dutt p. 314 digits (3 vs 8), Buchanan map
p. 21 small text, Elliot V p. 305 Persian, table conventions (hyphen vs en dash in ranges, ditto marks).

**Disputed earlier "known answers"** (found while building the key):
- Behar Proverbs p. 164 prints `नहोँ` (o-matra + chandrabindu), not `नहों` as the old glyph seed said.
- Dutt's *Famines* p. 314: the old repo adjudicated `1,88,175` and total `3,38,502` and built a law on it
  (`HARD_WON_LESSONS.md` law 6). On this scan 3 and 8 are nearly identical, and the columns balance only
  with 3s (`1,15,415 + 28,956 + 38,804 = 1,83,175`; `1,83,175 + 1,50,327 = 3,33,502`; the same holds in two
  other columns). The key now has the 3s inside `<unclear>`. A person with a better scan must settle it.

**Metrics** (per class, error rates, lower is better; invented items count in the totals so rates stay
within 0..1, except character error rate which uses the usual definition):
character; special character (letters/marks outside ASCII); markup (italic/bold/small caps, word by word);
footnote callout-to-note links; continuation flags; block types; table cells.

**Comparison rules** (what counts as the same reading). Each was added on 2026-11-13 after a result exposed
it; the reason is given because rules changed after seeing results deserve suspicion:
| Rule | Reason |
|---|---|
| Space before `; : ! ?` ignored | adjudicators recorded compositor spacing inconsistently |
| Dot-leader length ignored | layout, not reading; counted inconsistently |
| Small-caps letter case ignored (`<sc>Roman</sc>` = `ROMAN`) | same print; the markup metric still scores the style |
| Footnote and margin-note order ignored (order-free, each character credited once) | two-column notes read across vs down are the same text |
| Line-end hyphenation ignored (a printed `-` + line break may be kept or joined either way); since D16 a hyphen **inside** a line (`shop-tax`, `bar-ámad`) is scored | later stages join line-end hyphens; the key keeps printed breaks. The earlier rule also forgave dropped mid-line hyphens, which hid real errors |
| Italics compared per character, word by word | a misread letter inside a long italic run counted twice before |
| Characters inside a reference `<unclear>` are not charged whatever the reader wrote there (extra length still is), and are left out of the denominator (D16) | the adjudicator could not settle them; charging any reading would score the key's guess, not the reader |
| Markup compared on case- and accent-folded words (D16) | a misread accent inside an italic word was charged twice, once as a reading error and again as a markup error |
| A single-character fraction equals its markup form (`½` = `<sup>1</sup>/<sub>2</sub>`) (D16) | same print, two encodings |
| In table cells only: trailing leader dots on labels ignored; `„ “ ”` compared as one ditto mark; hyphen and en dash between digits compared equal (D16) | the prompt asks for leaders to be dropped; dittos and range dashes were keyed inconsistently |
| Numeric table cells scored separately (`table_numeric_cell_error_rate`) (D16) | separates reading figures from labelling and layout |
| In the character metric a table row is its non-blank cells joined by spaces (D19) | the ` \| ` dividers and blank cells were charged again as character errors; layout is scored by the table metrics (Dutt p. 314: Hydrogen 363 -> 90) |
| Tables aligned in 2D: `colspan`/`rowspan` expanded, rows matched by least cell error (D16) | a merged or split heading row shifted every later row and charged each cell again |
| An answer key may list `alternative_blocks`, equally faithful table layouts; a reader is scored against the one it matches best. Each must hold exactly the same letters, digits and marks (checked when the exam loads) (D16) | a key written in one reader's layout rewarded that reader for layout, not reading (Opium p. 15, Naoroji p. 501, Dutt p. 314) |
| Prompts may not quote the answer keys: `tests/governance/test_prompts_carry_no_exam_answers.py` fails if a prompt holds a distinctive exam word, a 5-digit figure or an 8-word run from a key (D16) | an outside review had copied exam misprints into the system prompt |

**Split.** 27 tuning / 27 held-out pages, each class within one or two pages of even, the three cross-page
pairs kept together (`DECISIONS.md` D10). **Guard.** `akshara benchmark --exam --check` fails if a class gets
worse than its committed baseline; `tests/validation/test_exam_scorer_and_baselines.py` checks every baseline; `./verify` runs on every push.

**Commands.**
```bash
uv run akshara benchmark --exam --candidate g38-flash-exam-v1            # score stored outputs (free)
uv run akshara extract exam-v1 --kind experiment --run-id RUN --model MODEL --cost-ceiling-usd N   # paid
uv run akshara benchmark --exam --import-run RUN --candidate NAME        # copy a run in, then score
uv run python benchmarks/exam/levers/fullpage.py VARIANT --set tuning --cap-usd N     # paid levers
uv run python benchmarks/exam/levers/reread.py LEVER --set tuning --cap-usd N
```

---

## 4. Candidates on record (`benchmarks/exam/outputs/`)

| Candidate | What it is |
|---|---|
| `gemini-3.8-flash` | the canonical runs' original Flash reads of the 31 current-book pages (with book-level context) |
| `g38-flash-exam-v1`, `g4-hydrogen-exam-v1`, `qwen37-flash-exam-v1`, `qwen38-flash-exam-v1`, `deepseek-flash-exam-v1` | primary reads of all 54 pages as book `exam-v1` |
| `stage1-run-ir` … `stage4-continuations` | the 31 current-book pages after each later pipeline stage (from stored runs) |
| `flash-repeat` | Flash read again (noise measurement), both halves |
| `flash-rules`, `flash-rules-repeat` | Flash with the D20 prompt rules (repeat: two held-out pages only) |
| `flash-format`, `flash-formatpass`, `flash-conventions`, `flash-high`, `hydrogen-high`, `hydrogen-conventions` | whole-page levers |
| `g38-flash-exam-v1+content`, `g4-hydrogen-exam-v1+tiebreak`, `g38-flash-exam-v1+tables` | crop re-read levers (tuning half) |

---

## 5. Experiments in order

| # | Date | Question | Cost | Result in one line | Decision |
|---|---|---|---|---|---|
| E1 | 11-13 | Do the proof-ledger "verified" stamps have evidence? | $0 | 298 stamps written in seconds under invented names; real re-reads covered 137 pages | D4 |
| E2 | 11-13 | How do five readers compare on the exam? | $4.54 | Hydrogen best; Flash close; Qwen/DeepSeek unfit as text sources | D9 |
| E3 | 11-13 | What do the existing pipeline stages add? | $0 | Almost nothing automatic; careful re-reading against scans is what helped | D11 |
| E4 | 11-13 | Which quality levers help beyond noise? | $10.01 | Hydrogen; book spelling note for Flash on prose; rare-character flag | D12 |
| E5 | 11-13 | Does Hydrogen's table lead hold on 20 real table pages? | $1.74 | No: Flash misread 2 figures, Hydrogen 10 (mostly 3 read as 8 on a poor scan) | D17 |
| E6 | 11-13 | First Hydrogen batch re-read of a whole book (Mughal Administration) | $1.48 | Path works; only 6 accent differences from Flash; footnote-label bug fixed | D17 |
| E7 | 11-13 | Hydrogen vs Flash on 20 accent-dense real pages | $1.15 | Hydrogen right 19, Flash 12 of 33 disagreements; tie on Palas, Hydrogen on Periplus | D20 |
| E8 | 11-13 | Prompt rules: numbered inscription lines; section headings in tables | $0.93 | Inscription block types 28->0; table rule not proven beyond noise | D20 |
| E9 | 11-14 | Do Claude models (Haiku/Sonnet/Opus 5.5) read the exam better? | $11.49 | No: all behind Hydrogen and Flash on letters and accents; they omit text rather than modernise; native strips hurt | D27 |
| E10 | 11-19 | Do Gemini 4 Neon and Gemini Decision 1 help on Akshara vision tasks? | $5.26 | Neon halves char (0.58->0.38%) & markup (17.6->10.1%) errors at 2.2x Hydrogen cost, ties on diacritics/tables; Decision 1 aces tables (100%) but fails orientation (67.5%) & micro-glyphs (54.8%) | D36 |
| E11 | 11-29 | Flash low/medium/prompt vs Hydrogen vs Flash+H Audit vs NVIDIA OCR/VL (32 pp.) | $2.44 | Hydrogen cuts S0+S1 84% (25->4, ZWEP 90.6%); Flash+H Audit wins quirky prose at 96.3% prec ($0.0086/p prod); Flash med (0% held-out gain) & prompt addendum rejected | D89 |
| E12 | 11-29 | Do single-page Claude Haiku/Sonnet/Opus 5.5 beat Flash on clean Modern English books (12 pp.)? | $1.77 | 0 omissions in single-page mode: Opus low leads fidelity (100% ZWEP, 91.7% ZDEP, $0.0229/p Batch); Sonnet 100% ZWEP but margin-hyphen bug; Haiku (58.3%) unfit; default routing unchanged | — |

---

## 6. Results

### 6.1 Noise (E4)
Flash reading the same pages twice: tuning half — characters 1,485 vs 1,962, table cells 136 vs 240,
diacritics 54 vs 57, italics 334 vs 351; held-out half — diacritics 78 vs 82. Treat character and table
differences under about 30% as noise.

### 6.2 Readers (E2; all 54 pages, primary read only)
| Reader | Cost (54 pp) | Pages read | Char | Diacritic | Italics | Table cells | Marked words altered* |
|---|---|---|---|---|---|---|---|
| gemini-4-hydrogen (low) | $2.42 | 54 | 2.0% | 3.1% | 19.7% | 24.4% | 3.4% |
| gemini-3.8-flash (low) | $0.88 | 54 | 2.0% | 5.2% | 23.3% | 28.6% | 6.0% |
| qwen3.7-flash | $0.22 | 44 | 22.0% | 18.0% | 71.5% | 84.0% | ~20% |
| qwen3.8-flash | $0.15 | 34 | 44.8% | 42.7% | 59.3% | 97.1% | ~20% |
| deepseek-flash | $0.86 | 33 | 46.9% | 73.6% | 85.7% | 93.4% | 25% |

\* among marked words the reader returned. Failed pages count as total misses in the rates. DeepSeek reads
plain text and cells well on pages it finishes but turns 19th-century acutes into modern macrons
(`bar-ámad-navisán` -> `bar-āmad-navīsān`) and truncates on many pages. As a disagreement flagger on
Hydrogen, Flash is best (29% of flags real, catches 46% of Hydrogen's word errors); Qwen and DeepSeek flags
are about 90% false alarms. Hydrogen vs Flash diacritic errors by half: tuning 39 vs 54, held-out 40 vs 78.

### 6.3 Existing pipeline stages (E3; 31 pages with stored runs)
Run-time stages (rescues, Argon table adjudicator, normalization): 0 errors removed, 12 added; the
adjudicator never triggered on these pages. Hotspot verifier: 3 removed. Stored corrections by earlier AI
sessions working from scans: 215 removed, 43 added (38 from one convention clash on a map page).
Continuation arbiter: no measurable effect. A perfect tiebreak between Hydrogen and Flash could fix at
most 33% of Hydrogen's word errors; the rest are errors both make.

### 6.4 Levers (E4; tuning half unless noted)
| Lever | Base | Diacritic errors | Other effects | Cost/page | Verdict |
|---|---|---|---|---|---|
| Hydrogen as reader | Flash | 54->39; held-out 78->40 | italics better; tables a wash | +$0.029 | **adopt** for transliteration-heavy books |
| Book spelling note | Flash | 43->35 (repeat 49); held-out 47->38 (repeat 49) | added marks 13->10; italics better; table cells worse (38->70 vs repeat) | ~$0 (+ first pass) | **adopt** on prose pages only |
| Book spelling note | Hydrogen | 30->28; held-out 22->28 | more added marks | ~$0 | reject |
| Rare-character trigger (<=2 in book) | Flash | — | 71% of flags real; catches 3% | $0 | **adopt** as review flag |
| Zoomed re-read of dense/footnote/non-Latin blocks | Flash | 54->70 | adds marks 17->28; better on Indic pages | +$0.010 | reject |
| Tiebreak: Hydrogen re-reads crops where Flash differs | Hydrogen | 39->46 | better on footnotes and Indic | +$0.036 | reject |
| Whole-table re-read from crop | Flash | — | cells 122->199 | +$0.019 | reject |
| Italics prompt note / formatting-only pass | Flash | 54->52 / 54->54 | italics no better | ~$0 / +$0.014 | reject |
| High thinking | Flash / Hydrogen | — / 39->45 | Flash truncates on 18/27 pages | +$0.037 / +$0.022 | reject |
| Continuation flags by rules in code | models | — | held-out flag errors 22/55 -> 54/84 | $0 | reject |
| Accent-variant trigger | Flash | — | 95% false alarms | $0 | reject |
| Media resolution | — | — | already maximum everywhere | — | pointless |

### 6.5 Re-scored with the D16 scorer and layout-neutral keys (free)
Same stored reads, corrected scorer (2D tables, alternative layouts, rules in §3). Flash -> Hydrogen: accents
54->37 tuning, 67->29 held-out; table cells 53->6 and 131->30; numeric cells 36->3 and 11->4. Flash's own
repeat swings table cells 53 vs 126 (tuning). The table gap comes mostly from three pages (Dutt p. 314,
Naoroji p. 501, Watters p. 15). Spelling note vs a plain Flash repeat: accents 49->34 and 47->36, table cells
9->22 (held-out). Tables in §6.2 and §6.4 were measured on the older scorer. Full table in `DECISIONS.md` D16.

### 6.6 Re-scored after D23 and the 2026-11-14 scorer fixes (free)
Same stored reads. Changes: Dutt p. 314 key corrected from the camera image (15,043; 32,608); apostrophes and
double quotes compare equal (keys mix them by typist; the Wade-Giles `‘` stays distinct); italic headwords next
to a dash or superscript are now measured; `· ′ ″ । ॥ † ‡ £` count as special characters.

| Reader (54 pp) | Char | Special | Markup | Table cells | Numeric cells |
|---|---|---|---|---|---|
| gemini-4-hydrogen | 0.58% | 3.96% | 17.6% | 2.8% | 1.1% |
| gemini-3.8-flash | 0.64% | 6.41% | 20.1% | 13.7% | 6.3% |
| gemini-3.8-flash (repeat) | 1.04% | 7.04% | 20.3% | 19.1% | 14.7% |

Caveat: these reads were made before D23, so 23 donor pages were read from JBIG2-masked images. Flash's own
repeat moves table cells by 5 points, so routing is re-decided only after fresh reads of the rebuilt pages.

### 6.7 Claude readers (E9; all 54 pages, primary read only, effort low, 2026-11-14)

| Reader (54 pp) | Char | Special | Markup | Table cells | Numeric cells | Cost |
|---|---|---|---|---|---|---|
| gemini-4-hydrogen (§6.6) | 0.58% | 3.96% | 17.6% | 2.8% | 1.1% | $2.42 |
| claude-sonnet-5-5 (strips) | 1.63% | 8.22% | 14.9% | 26.8% | 38.9% | $2.68 |
| claude-opus-5-5, one image | 2.20% | 12.4% | 15.9% | 12.8% | 13.4% | $3.35 |
| claude-opus-5-5 (strips) | 7.84% | 16.0% | 21.5% | 41.9% | 33.2% | $5.30 |
| claude-haiku-5-5 (strips) | 3.89% | 15.7% | 43.7% | 43.1% | 44.2% | $0.15 |

Accented words (1,531 in the keys): missing / accents stripped / accents changed — Hydrogen 19 / 9 / 34, Sonnet
62 / 25 / 36, Opus one image 119 / 10 / 23. Claude does not modernise like DeepSeek (D9); it leaves text out
(summarised a ~50-row table as one line once) and did no thinking at effort low. Sonnet has the best markup and
block types of any reader (block types 4.2% vs Hydrogen 14.5%). Caveat: the Gemini reads predate D23 (masked donor
images), the Claude reads used the rebuilt exam, which if anything favours Claude.

### 6.8 Gemini 4 Neon & Gemini Decision 1 (E10; all 54 pages, `thinking_level=low`, 2026-11-19)

| Reader (54 pp) | Char | Special | Markup | Table cells | Numeric cells | Cost |
|---|---|---|---|---|---|---|
| gemini-4-neon (`g4-neon-exam-v1`) | 0.38% | 3.91% | 10.05% | 3.29% | 1.45% | $5.24 |
| gemini-4-hydrogen (§6.6) | 0.58% | 3.96% | 17.64% | 2.76% | 1.06% | $2.42 |
| gemini-3.8-flash (§6.6) | 0.64% | 6.41% | 20.10% | 13.68% | 6.27% | $0.88 |

Held-out 27 pages confirmed Neon's lead on characters (0.32% vs 0.59%), markup (14.55% vs 15.83%), and numeric table
cells (1.00% vs 1.67%), while Hydrogen edged diacritics (2.21% vs 2.56%). On the 31 identical-scan current-book pages,
Neon cut character errors 0.49% -> 0.27% and markup 9.84% -> 5.18%. Adopted as default `complex_rescue_model` (D36);
bulk defaults stay Flash/Hydrogen. `gemini-decision-1` ($0.015, 125 calls): 100% table detection (54/54), 96% diacritic
recall, but failed orientation (67.5%), single-page continuations (72–74%), and micro-glyph choice (54.8%); not adopted.

### 6.9 Flash vs. Hydrogen 32-Page Stress Bake-Off & NVIDIA Contrast (E11; 2026-11-29)

Isolated 32-page stress panel (`16` tuning / `16` held-out; `12,413` gold words across 17th-c. prose, IAST/epigraphy, 1792/1804 long-`ſ`, colonial tables, multi-script Indic/Arabic, D5 Persian dict, and 2-col glossaries; `$2.4358` across 184 Gemini Batch calls + 64 free NVIDIA calls; `100%` crop-adjudicated under `D84` settings `max_output_tokens=65536`, `MEDIA_RESOLUTION_ULTRA_HIGH`, `BLOCK_NONE`; full report in `workspace/experiments/_bakeoff_g38_vs_g4h_20261129/REPORT.md`):

| Arm (32 stress pages) | S0+S1 | S0+S1+S2 | ZWEP% | WER / CER | Order-Free Tok Err | Long-`ſ` Ratio | Non-Latin Ratio | Stress `$/p` | Verdict (`D89`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `gemini-3.8-flash` (`low`, Batch+Cache) | 25 | 71 | 59.4% | 14.66% / 10.48% | 6.95% | 0.639 | 0.993 | $0.00601 | Clean post-1890 prose (`english_prose`, $0.0031/p prod) |
| `gemini-3.8-flash` (`medium`, Batch+Cache) | 19 | 57 | 68.8% | 8.57% / 4.09% | 5.36% | 1.027 | 0.988 | $0.01954 | **Reject**: `3.25x` cost, `0%` held-out `S0+S1` gain (`13` vs `13`), adds diacritic hallucinations |
| `gemini-4-hydrogen` (`low`, Batch) | **4** | **29** | **90.6%** | **0.31% / 0.19%** | **0.31%** | **1.007** | **1.004** | $0.02674 | **Default** for pre-1830 long-`ſ`, tables, 2-col glossaries, heavy diacritics/Indic (`$0.0168/p` prod) |
| `Flash low + Hydrogen Batch Diff-Audit` | 19 | 52 | 68.8% | 14.19% / 10.39% | 6.44% | 0.667 | 0.993 | $0.01647 | **`96.3%` precision (`79/82`, `2.4%` FPR)**; wins quirky pre-1890/17c prose (`english_prose_audited`, `$0.0086/p` prod) |
| `nvidia/nemotron-ocr-v1` | — | — | — | 51.18% / 41.53% | 18.09% | 0.000 | 0.192 | $0.00000 | **Reject**: unusable on tables, Indic/Arabic, 2-col order, and long-`ſ` |
| `nvidia/nemotron-3.5-super-vl-120b` | — | — | — | 16.82% / 6.74% | 14.45% | 0.000 | 0.831 | $0.00000 | **Reject as reader**: modernizes prose, drops Persian headwords, strips markup |

Also rejected on the `16`-page `tuning` split (`$0.0928`, `$0.00580/p`): `Flash low` + 4-rule precision prompt addendum, which over-inserted long-`ſ` (`1.566x` gold), hallucinated `h̄`, broke table alignment, and still modernized `dispeeded -> speeded`.

### 6.10 Claude Single-Page Modern English Books Bake-Off (E12; 2026-11-29)

Isolated 12-page Modern English panel across 6 volumes (`1891–1925`, `~3,627` words; `5` pure prose + `7` apparatus-rich; `$1.7698` across 60 Anthropic single-page lossless WebP calls using cached `13,512`-token prompts, `0` errors; `$0.00` Gemini spend reusing canonical Flash IR; `100%` visually checked against 300-DPI scans; full report in `workspace/experiments/_bakeoff_claude_modern_english_20261129/REPORT.md`):

| Arm (12 Modern English pp.) | Omissions | S0 | S1 | S0+S1 | S2 | S0–S2 | S3 | ZWEP% | ZDEP% | Batch `$/p` *(proj.)* | 300-p Book |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `gemini-3.8-flash` (`low`, canonical) | 0 | 1 | 0 | **1** | 4 | **5** | 11 | 91.7% | 66.7% | `$0.0031` | `$0.93` |
| `claude-haiku-5-5` (`low`, single-page) | 0 | 2 | 3 | **5** | 3 | **8** | 10 | 58.3% | 41.7% | `$0.0006` | `$0.18` |
| `claude-sonnet-5-5` (`low`, single-page) | 0 | **0** | **0** | **0** | 3 | **3** | 6 | **100.0%** | 83.3% | `$0.0114` | `$3.43` |
| `claude-sonnet-5-5` (`medium`* , single-page) | 0 | 0 | 1 | **1** | 3 | **4** | 5 | 91.7% | 75.0% | `$0.0115` | `$3.44` |
| **`claude-opus-5-5` (`low`, single-page)** | **0** | **0** | **0** | **0** | **1** | **1** | **2** | **100.0%** | **91.7%** | `$0.0229` | `$6.87` |
| `claude-opus-5-5` (`medium`* , single-page) | 0 | 0 | 0 | **0** | 2 | **2** | 2 | 100.0% | 83.3% | `$0.0230` | `$6.90` |

*\*Technical note:* `AnthropicProvider` (`src/akshara/providers/anthropic.py`) sends `output_config.effort` without `thinking: {type: "adaptive"}`, so `thoughts_tokens=0` on both `medium` runs. Single-page images eliminated E9's omissions (`0/60`); `opus_low` caught Flash's silent `deligations -> delegations` fix, `POST-SCRIPTUM` running-header leak, `north-west -> northwest` dehyphenation, and `dutt_p0034` despatches, while Sonnet/Opus collapsed numeric en-dashes (`1780-96`) and Sonnet hallucinated 5–7 right-margin hyphens (`be-`, `make-`) on `naidu_p0026`. Default `english_prose` stays on `gemini-3.8-flash` (`7.4x` cheaper than Opus Batch); Opus single-page suits optional credit-funded modern English reads or cross-family audits.

---

## 7. Open questions and next experiments

1. A person checks the fragile answer keys first (Dutt p. 314, Buchanan p. 21, Elliot V p. 305), then the
   pages where Hydrogen and Flash disagree most.
2. Tables: no lever helped. Hydrogen leads on the exam but not on 20 real table pages (E5); Flash's remaining
   weakness is merging section-head rows into data rows. Next: a prompt or check aimed at that, measured.
3. A zoomed re-read limited to non-Latin blocks (both crop levers helped those pages) — **tested & promoted as `CROP_SPAN_CHECK_V1` in `E13`/`D96`** (`95–97%` `TP/(TP+FP)`, `86%` strict on locked held-out using minimal anchored span edits instead of whole-block overwrites).
4. Hydrogen at thinking "medium" (only low and high were tried) — **tested & permanently rejected in `E13`/`D96`** (`+23` added-mark hypercorrection regressions, worse `S0` `+2/-5`, only `+17` net substantive fixes on tuning).
5. A hyphenation metric, so wrong joins are scored again.
8. Answer-key audit (D19, free): (a) numbered inscription/manuscript lines are keyed `verse` on Palas pp. 48, 51,
   66, 79 but `list_item` on p. 81, and readers split between `blockquote`, `body`, `list_item`; the prompt has no
   rule for them (about 75 of Hydrogen's 120 block-type errors). Done in D20: one convention in the prompt
   and the keys; Flash's inscription block-type errors fell to 0. (b) Palas p. 122 keys a publisher's series list as `toc_entry`; the prompt
   reserves that for a book's own contents; both readers say `list_item`. (c) Real reader misses: small
   capitals in table headings (Naoroji p. 501, 78 words, both readers); Flash bolds 73 words on Kashmiri p. 13.
   (d) Left as judgment calls: Behar p. 307 entry numbers keyed bold; Buchanan p. 21 map lettering.
6. Repeat each main reader at least once to put error bars on every number above.
7. Derive the spelling note from a canary sample instead of a full first pass (cheaper, and avoids using the
   page's own first-pass reading).
9. Claude (D26, D27): run as E9, lost. Worth one more test only if wanted: Opus at effort high (thinking on), one
   image per page, tuning half (~$3), to see whether thinking stops the omissions. Sonnet's block-type lead could
   be tested as a structure-only second opinion; it must never supply text.

---

## 8. Change log
- 2026-11-13: created from the day's work (E1–E4); comparison rules and their reasons recorded.
- 2026-11-13: E4 winners adopted (D15): reader profiles, spelling note for Flash prose pages, rare-character flag; held-out wins are guarded by `tests/validation/test_exam_scorer_and_baselines.py`.
- 2026-11-14: D23: donor exam pages rebuilt from camera JP2s; Dutt p. 314 key corrected; scorer fixes; re-scored (§6.6).
- 2026-11-13: D16: outside review triaged; scorer rules added (§3) with reasons; layout-neutral keys; prompt leak guard; re-scored results (§6.5).
- 2026-11-13: E5 (table check) and E6 (Mughal Hydrogen batch re-read) recorded; D17.
- 2026-11-13: D19: table dividers no longer counted as character errors; answer-key audit findings (§7.8).
- 2026-11-13: E7 accent check and E8 prompt rules recorded; D20.
- 2026-11-14: D26: Claude reader added as a bake-off candidate; bake-off prepared (§7.9), not run.
- 2026-11-14: E9 Claude bake-off run ($11.49) and recorded (§6.7); D27.
- 2026-11-19: E10 Gemini 4 Neon full 54-page exam ($5.24) and Gemini Decision 1 probe ($0.015) recorded (§6.8); D36.
- 2026-11-29: E11 32-page Flash (`low`/`medium`/prompt) vs Hydrogen vs Flash+Hydrogen Diff-Audit vs NVIDIA OCR/VL stress bake-off ($2.44) recorded (§6.9); 3-bucket `reader_profile` routing (`english_prose`, `english_prose_audited`, `historic_print`) codified in D89.
- 2026-11-29: E12 12-page Claude single-page Modern English Books bake-off ($1.77) recorded (§6.10); 0 omissions in single-page mode, Opus `low` led fidelity (91.7% ZDEP, $0.0229/p Batch), default Flash routing kept.
- 2026-12-03: E13 6-book unseen 48-page Zone B bake-off (`_zone_b_hard_unseen_20261203`, `$9.6429` total; D74 `PASS_WITH_CAVEATS`, `9/10` visual spot-check): rejected `g4-hydrogen medium` (`23` added-mark hypercorrections) and full-page Claude diff-audits (`21%`/`58%` prec); confirmed & promoted opt-in `TRIGGER_NEON_V1` (`+102` net on locked held-out at `45.8%` pages, `$0.0080/net` post-A) and `CROP_SPAN_CHECK_V1` (`95.0–96.9%` `TP/(TP+FP)` / `86%` strict on `69` native 1:1 held-out crops) in `D96`.

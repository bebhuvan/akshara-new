# Decisions

Numbered and append-only. Never edit or delete an old entry; if a decision is reversed, add a new
entry that says which one it replaces and why. Each entry: what was decided, why, and what was
rejected.

## D1 — Keep the generation-6 design; no seventh rewrite (2026-11-13)

**Decided:** Keep the current architecture (immutable scans, models report only what they see, one
assembled `BookAST` feeds every format, corrections in `books/<id>/` survive re-runs). Stop adding
features and formats. Every hard-won lesson becomes a fixed exam page with a known answer, and no
engine change or model swap lands unless the exam score holds or improves.

**Why:** An outside review found the design sound; the problems are honesty of labels, missing
measurement and missing guardrails, none of which needs a rewrite. Six previous generations were
lost to rewrites.

**Rejected:** Rebuilding from scratch; porting the old repo's code wholesale (it collapsed at 382
files); adding more output formats before accuracy is measured.

## D2 — Licences: MIT for code, CC0 for transcribed texts (2026-11-13)

**Decided:** `LICENSE` puts the code under MIT and dedicates the transcriptions and datasets to the
public domain (CC0 1.0), which is what the published `datapackage.json` already declared.

**Why:** The books are public domain; adding a restrictive licence to faithful transcriptions would
work against the project's purpose. MIT is the simplest permissive code licence.

**Rejected:** CC BY 4.0 for texts (attribution requirements on public-domain text are a burden for
re-users and arguably not enforceable); Apache-2.0 for code (more ceremony, no benefit here).

## D3 — `DECISIONS.md` is allowed by the markdown cap (2026-11-13)

**Decided:** AGENTS.md rule 8 and `akshara doctor` now allow `DECISIONS.md` at the repo root.

**Why:** Decisions need one durable, append-only home so they are not re-argued every session.

**Rejected:** Putting decisions inside `docs/BUILD_PLAN.md` (it is rewritten as status changes, so
history would be lost).

## D4 — Proof labels need evidence; the reviewer's name decides nothing (2026-11-13)

**Decided:** Every page record in `books/*/proof_ledger.json` now carries a positive
`signoff_method`:
- `human`: came in through a community proposal file; `attestation` stores that file's sha256, so
  the claim traces to a reviewable file merged through a pull request.
- `machine_reread`: a `verify-hotspots` run re-read flagged passages on that page at high zoom;
  `evidence` stores the run, the blocks read, and the sha256 of the verification file. Only counts
  for the extraction run it was made on.
- `legacy_unevidenced`: old stamps with no evidence behind them, kept verbatim in `legacy_stamp`
  and counting for nothing.

Automated proposals carry `generated_by` and are refused if they carry page sign-offs. The tier
`scan_audited` is renamed `machine_checked` ("Machine-Checked Edition") and means only "no open
validator hotspots". Every edition prints one plain sentence such as "Machine-checked; 26 of 92
pages had flagged passages re-read against the scan; no pages yet checked by a person."
`source_certified` needs every page verified by two different people. Validator warnings are
silenced only on pages a person signed off, or on the exact blocks a machine re-read confirmed.

The 2026-11-12 stamps (298 records over 7 books, most books stamped within about a second under
invented names such as `archival-editor-audit`) were reclassified `legacy_unevidenced`, and the
eight real `surgical-verify-v1` runs were recorded as `machine_reread` evidence (137 pages). Result:
Periplus (98) and From Akbar to Aurangzeb (96, one open table hotspot) are now Community Editions,
because the stamps had been hiding a diacritic-drift and a table-total warning.

**Why:** A substring denylist (`_AUTOMATED_REVIEWER_RE`) treated any unknown name as a person, so
an agent could create "human" sign-offs by choosing a name. Labels shown to readers must say what
actually happened, or the project's credibility (and later community proofreading) collapses.

**Rejected:** Deleting the old stamps (loses history); keeping the denylist and adding names (a new
name always slips through); requiring a whole-page machine re-read for "machine-checked"
(`verify-hotspots` re-reads flagged passages, not whole pages, so the count is stated instead of
implied); a timestamp-based bulk detector (a real proofreader's multi-page proposal is ingested in
one go, so it would flag honest work).

## D5 — A fixed hard-page exam gates every engine or model change (2026-11-13)

**Decided:** `benchmarks/exam/` holds 54 fixed pages (31 from current books, 23 from the old repo's
documented failures) with checked answer keys, stored model outputs and a committed per-class baseline.
`akshara benchmark --exam --check` (run by tests and `./verify`) fails if any class gets worse. Scores
are error rates per class, never one blended number. The unused `config/hostile_page_matrix.json` is
removed; the exam is the matrix now.

**How the answer key was made:** the gemini-3.8-flash reading (or, for donor pages, the scan alone)
was checked line by line against high-zoom crops by AI adjudicators, then spot-checked by the lead
session. Status is `adjudicated`, never `human_verified`. Findings worth knowing:
- The old repo's "known answers" were themselves wrong twice: Behar Proverbs p. 164 prints नहोँ (not
  नहों), and Dutt's Famines p. 314 column total is almost certainly 1,83,175, not 1,88,175 (the column
  sums only balance with 3s; this scan prints 3 and 8 almost identically). Both are recorded in notes;
  Dutt's digits are `<unclear>` until a person checks a better scan.
- One adjudicator overwrote a printed paragraph (Periplus p. 89); the lead review caught and restored it.
  AI adjudication is good but not infallible, which is why the status says so.

**Baseline (gemini-3.8-flash, 31 pages with stored outputs):** weakest are statistical tables
(character error rate 10%, table cells 29% wrong), diacritics in Sanskrit verse (special characters
5% wrong, italics 24% wrong), and margin headings (as many continuation-flag errors as true continuations). Footnote
linking had zero errors on the scored pages. The 23 donor pages have no stored output yet; they are
scored once the Phase 3 run produces outputs.

**Rejected:** a single overall score (hides which class regressed); scoring compiled `BookAST` output
(needs whole books, not single pages); exact edit distance (too slow in pure Python for every test run;
difflib's alignment is an upper bound applied identically to every candidate); copying the PDFs into
the repo (hundreds of MB; the SHA-256 plus a 2000 px JPEG is enough to re-find and re-view each page).

## D6 — Proposals from the generation-5 repo (not adopted yet) (2026-11-13)

Noted while building the exam, deliberately not done in this change (no new features). Each needs its
own decision:
- **P1 Right-to-left runs in HTML/EPUB.** The old repo wrapped Arabic/Persian runs in
  `<span dir="rtl">` (its `test_bidi.py`); the new renderers have no RTL handling at all, so Persian
  words inside English can display with broken order. Small, high value for Persian-heavy books.
- **P2 Glyph-line seeds.** `regression_seeds/glyph_lines/` holds single printed lines with golden
  readings (e.g. Kashmiri `hĕn` with e-breve). They could become extra exam items cheaply.
- **P3 Script-proof priority queue.** The old `script_proof` ranked tiny Devanagari deltas against a
  witness (`उद्राछ` vs `उदराछ`) as high priority for a human look. Our validators flag garbage but
  not one-letter Indic substitutions.
- **P4 Grapheme-safe truncation** in the proofing UI (never cut after a virama or combining mark).

## D7 — One `./verify` gate, CI on every push, and a size budget (2026-11-13)

**Decided:** `./verify` runs, in order: `ruff format --check`, `ruff check`, the offline test suite,
the exam guard (`akshara benchmark --exam --check`), `uv audit` (OSV vulnerability database) and the
size budget. `.github/workflows/verify.yml` runs it on every push and pull request with
`uv sync --frozen`; the proposal workflow now also installs from `uv.lock` instead of `pip install -e`.
All 47 unformatted files were reformatted in one formatting-only commit. `akshara size-budget`
reports every source file over 1,000 lines and the total (today: 25,375 lines in 52 files, six files
over budget, the largest `compiler/book_ast.py` at 2,436). It only reports; `--fail` makes it a gate
once those files are split, which is a separate task.

**Why:** generation 5 collapsed at 382 files with no single check anyone ran. One command that a
non-programmer can run and read ("verify: all checks passed") is the guard against a seventh rewrite.

**Rejected:** `pip-audit` (a new dependency; `uv audit` is built into the uv we already use, though it
is marked experimental); failing on size today (would block all work until a refactor that is out of
scope); a pre-commit framework (another dependency; CI plus `./verify` is enough for a solo repo).

## D8 — gemini-4-hydrogen prices verified against Google's published page (2026-11-13)

**Decided:** The Hydrogen rows typed into `config/pricing.json` this morning (commit a9a3672, flagged
"unverified") match https://aistudio.google.com/docs/pricing.md as read on 2026-11-13: $1.50 input,
$7.50 output (thinking billed as output), $0.075 cached per 1M tokens; Batch and Flex at half. The same
docs confirm the code's assumptions: model id `gemini-4-hydrogen`; thinking levels low/medium/high/xhigh
(default high, no `minimal`); Gemini 4 has implicit caching only, no explicit `client.caches`.
`gemini-3.8-flash` rows also match ($0.75 / $3.75 / $0.075 until 2026-12-31, doubling on 2027-01-01).

**Rejected:** leaving the warning in place (it would block an approved run for no reason).

## D9 — Exam results for five readers; how readers are compared (2026-11-13)

**Decided:**
- Readers are compared on the exam book `exam-v1` with fallbacks, rescue passes, table double-checks
  and the continuation arbiter switched off, so each page is read only by the model under test. A
  failed page counts as a total miss; a page skipped by a cost ceiling is "not run".
- Scoring ignores footnote and margin-note order (matched order-free, each character credited once),
  compares italics word by word, and ignores leader-dot counts, small-caps letter case and space before
  `; : ! ?`. All baselines were regenerated after these changes, deliberately.
- Results (approved paid run, $4.54 total): gemini-4-hydrogen is the best reader (3% of marked letters
  wrong vs 5% for gemini-3.8-flash; 3.4% vs 6.0% of diacritic words altered) at about 2.7x the cost.
  Qwen 3.7/3.8 alter about 20% of diacritic words and fail on 10-20 pages; DeepSeek alters 25%,
  systematically turning 19th-century acutes into modern macrons, and truncates on 20 pages. None of the
  three may supply text. As a disagreement flagger on Hydrogen, Flash is far better than any of them.
- Not decided here: whether to switch the primary reader to Hydrogen (a cost decision for Bhuvanesh).

**Rejected:** comparing with the full pipeline on (would mix in Argon and Qwen rescues and hide which
reader did what); counting failed pages as skipped (would reward models that fail on hard pages);
strict note order (penalized two-column notes read across instead of down, which is the same text).

## D10 — Exam metrics bounded to 0..1; tuning and held-out halves (2026-11-13)

**Decided:**
- Every exam metric except character error rate now counts what the candidate invented in its total
  (false continuation flags, extra table cells, added diacritics, added italics, extra footnote links),
  so a rate can never exceed 1. Before, invented items were errors but not part of the total, which gave
  readings like "51 join errors out of 50". Character error rate keeps its usual definition. All
  baselines were regenerated. Tests guard both the rule and every committed scorecard.
- The 54 pages are split into a **tuning** half and a **held-out** half (27 each; the three cross-page
  pairs stay together; every class split within one or two pages), recorded per page in
  `benchmarks/exam/exam.json` (`set`). Scorecards report both halves. Any quality lever is tuned and
  compared on the tuning half only, and becomes a default only if it also wins on the held-out half.
  Exam pages are never used as examples inside prompts.

Held-out pages:
  - mughal-administration-p0041
  - mughal-administration-p0042
  - palas-of-bengal-p0048
  - palas-of-bengal-p0079
  - from-akbar-to-aurangzeb-p0035
  - from-akbar-to-aurangzeb-p0036
  - palas-of-bengal-p0054
  - india-at-the-death-of-akbar-p0269
  - palas-of-bengal-p0041
  - peishwas-diaries-intro-p0024
  - from-akbar-to-aurangzeb-p0022
  - periplus-erythraean-sea-p0089
  - periplus-erythraean-sea-p0254
  - truth-about-indian-opium-p0015
  - from-akbar-to-aurangzeb-p0148
  - periplus-erythraean-sea-p0120
  - donor-elphinstone-i-p0430
  - donor-ferishta-dekkan-p0040
  - donor-weber-literature-p0018
  - donor-alberuni-ii-p0125
  - donor-alberuni-ii-p0435
  - donor-behar-proverbs-p0307
  - donor-elliot-i-p0066
  - donor-dutt-famines-p0314
  - donor-pirie-kashmir-p0010
  - donor-rockhill-buddha-p0077
  - donor-buchanan-madras-p0243

**Rejected:** a random split (could leave a class almost entirely on one side); splitting pairs (would
leak a page's continuation partner across halves); F1-style scores (harder to read than "share wrong").

## D11 — What the existing pipeline stages add, measured on the exam (2026-11-13)

**Decided / found:** On the 31 exam pages that have stored canonical runs, the stages after the
primary read were scored cumulatively (`benchmarks/exam/outputs/stage*`):
- run-time stages (rescues, table adjudicator, normalization): removed 0 errors, added 12 small ones;
  the Argon table adjudicator was never triggered on these pages;
- the zoomed hotspot verifier's corrections: removed 3 errors;
- all stored corrections (mostly written by earlier AI sessions working from scans): removed 215,
  added 43, of which 38 are one convention clash (map labels dropped as part of the plate image vs
  transcribed in the answer key);
- the continuation arbiter: no measurable effect on flags or text.
A perfect tiebreak between Hydrogen and Flash readings could fix at most 78 of Hydrogen's 240 word
errors (33%); the other 162 are words both models get wrong, which only a fresh, closer look can fix.

Scorer changes made while doing this (all baselines regenerated): hyphenation is not scored (a
line-end hyphen or a hyphen between two letters compares equal to none, so a stage's correct joins are
not errors; hyphens between digits, as in 1905-06, still count), and italics are tracked per character
so words split across two styled runs compare correctly. Line-end joining needs its own measure;
one wrong join was seen in passing (`shop-tax` -> `shoptax`, Peishwas p. 24).

**Rejected:** scoring compiled output with line-end joins applied (the answer key keeps printed
hyphens, so every correct join would count as an error).

## D12 — Quality levers tested on the exam; recommended reader per book type (2026-11-13)

**Method:** each lever was scored against its own base on the 27 tuning pages; only a winner was
re-run on the 27 held-out pages. A plain repeat of the Flash read measured run-to-run noise: character
and table-cell counts swing by a third between identical runs (1,485 vs 1,962 character errors;
136 vs 240 wrong cells), diacritic errors barely move (54 vs 57; 78 vs 82). So decisions rest on
diacritic ("special character") and italics errors; character and table figures are treated as noise
unless very large. Paid spend for this round: $10.01 (approved), including $1.74 for a first crop round
that was invalid (crops pulled in neighbouring paragraphs; fixed and re-run).

**Results, best first** (diacritic errors; lower is better):

| Lever | Effect | Extra cost/page | Verdict |
|---|---|---|---|
| Hydrogen as reader instead of Flash | -28% tuning (54->39), -50% held-out (78->40); italics better; tables a wash | +$0.029 (2.7x) | Adopt for transliteration-heavy books |
| Book spelling note (book's own recurring marked spellings from a first pass) with Flash | -19% held-out (47->38; repeat 49), -19% tuning (43->35); added marks did not rise (13->10); italics better | ~$0 + a first pass or canary sample | Adopt for Flash on prose pages; NOT on table pages (wrong cells 38->70) |
| Same note with Hydrogen | tuning 30->28, held-out 22->28, more added marks | ~$0 | Reject |
| Rare-character trigger (character seen <=2 times in the book) | 71% of flagged Flash words are real errors, but catches 3% | $0 | Adopt as a cheap flag for a human or zoomed look |
| Zoomed re-read limited to non-Latin blocks | not run on its own; both crop levers improved the Indic/Arabic/Persian pages (Hydrogen tiebreak specials 12->8, Flash zoom 21->17) | ~$0.01 | Promising; test on its own, then confirm on held-out |
| Zoomed re-read of all diacritic-dense/footnote blocks (Flash) | worse overall (54->70) and ADDS marks (17->28) | +$0.010 | Reject (fidelity risk) |
| Hydrogen tiebreak on enlarged crops where Flash disagrees | worse overall (39->46); helps footnotes and Indic only | +$0.036 | Reject as a general step |
| Whole-table re-read from an enlarged crop (Flash) | wrong cells 122->199 | +$0.019 | Reject |
| Italics/small-caps prompt note; separate formatting-only pass | no gain beyond noise | ~$0 / +$0.014 | Reject |
| High thinking: Flash / Hydrogen | Flash fails on 18/27 pages (output limit); Hydrogen no better (39->45) | +$0.037 / +$0.022 | Reject |
| Media resolution | already at maximum in every run | — | Pointless |
| Continuation flags decided by rules in code | worse than the models' own flags (held-out 22/55 vs 54/84) | $0 | Reject |
| Accent-variant trigger | 95% false alarms (books print words inconsistently) | $0 | Reject |

**Recommended default per book type:**
- Transliteration-heavy prose (Sanskrit, Persian, Arabic terms; 19th-century accents): Hydrogen, thinking low,
  no extra passes; rare-character flags for review. Budget fallback: Flash plus the book spelling note.
- Ordinary English prose with few diacritics: Flash (cheapest; Hydrogen's edge is mostly on marked letters).
- Statistical tables and Blue Books: Flash, no note, no re-read; tables remain the weakest class and none of
  the tested levers fixes them; a person checking totals is still needed.
- Indic/Arabic/Persian script inside English: Hydrogen; consider the non-Latin zoomed re-read after it is
  confirmed on held-out pages.

**Rejected as method:** adopting any lever on tuning results alone; judging levers by character error rate
(swamped by run-to-run noise on tables).

## D13 — Briefs for outside reviewers live in `reviews/` (2026-11-13)

**Decided:** Briefs written to hand the project to an independent reviewer (another model or a person)
go in `reviews/<date>-<topic>.md`, starting with `reviews/2026-11-13-brief-for-external-review.md`,
which summarises the day's work, results, mistakes and open questions for a sceptical second opinion.
Replies and their outcomes are recorded here as new decisions, not by editing the brief.

**Why:** Bhuvanesh asked for a document to give Gemini; it is a dated snapshot for outsiders, not a
living project doc, so it stays out of the six canonical `docs/` files and the repo-root cap.

**Rejected:** adding it to `docs/` (would break the markdown cap and go stale); pasting it only in chat
(would be lost and could not be shared).

## D14 — `docs/EXPERIMENTS.md` is the canonical record of all experiments (2026-11-13)

**Decided:** A seventh canonical doc, `docs/EXPERIMENTS.md`, holds the experiment protocol (tune on the
tuning half, measure noise with a repeat, confirm on held-out, no gimmicks), the exam's design and every
comparison rule with its reason, the candidates on record, and all results with costs. It is edited in
place as results change and ends with a change log. `docs/LAB_NOTEBOOK.md` keeps short per-run entries,
`DECISIONS.md` the decisions, `docs/HARD_WON_LESSONS.md` the durable laws (new §5: measurement laws).
AGENTS.md rule 8 and `akshara doctor` allow it. The review brief in `reviews/` now asks the reviewer to
judge quality with its own vision against the scans, to propose only genuine (non-gimmick) improvements,
and to keep `docs/EXPERIMENTS.md` and the other docs current.

Also recorded: `docs/HARD_WON_LESSONS.md` law 6 (models "self-reconciling" Dutt p. 314 totals) is marked
disputed, because the column sums support the reading the law calls a misread.

**Why:** Bhuvanesh asked for one canonical experiments document; results were scattered across the lab
notebook, decisions and the build plan, and a reviewer needs one place to start.

**Rejected:** keeping the record inside `reviews/` (a dated snapshot, not a living doc); merging it into
`LAB_NOTEBOOK.md` (its entries are capped at 15 lines and are chronological, not by topic).

## D15 — Adopted: reader per book type, spelling note for Flash prose pages, rare-character flag (2026-11-13)

**Decided (Bhuvanesh: "Yes, adopt both", relayed by the main session):**
- Each book declares a visible `reader_profile` in `books/<id>/book.toml` `[extraction]`
  (`src/akshara/extraction/reader_profiles.py`): `transliteration` and `indic_script` read with
  gemini-4-hydrogen (thinking low, no note); `english_prose` with gemini-3.8-flash plus the book spelling
  note; `tables` with gemini-3.8-flash and no note. Explicit book settings (e.g. `primary_model`) override the
  profile; an unknown profile fails loudly. The 13 books were declared from measurements, each with a
  comment giving the reason (rule of thumb: >=0.5% of words carry marks or non-Latin script -> Hydrogen;
  tables on >=15% of pages -> `tables`): Hydrogen for Palas of Bengal, Periplus, Journey from Madras, Mughal
  Administration; `tables` for Poverty and Un-British Rule and Truth about Indian Opium; the rest
  `english_prose`. No book was re-extracted; each edition report now says which model actually read it and
  whether that predates its declared profile (`src/akshara/compiler/reader_statement.py`).
- The spelling note (`src/akshara/extraction/spelling_note.py`) is derived from the book's earlier reading
  (active run, else the newest canary or other run), uses exactly the wording tested on the exam, is sent
  only when the profile asks for it and never with a Gemini 4 reader, is withheld from pages the earlier
  reading saw as tables, and any page that got the note but turns out to hold a table is re-read without it.
  The note only informs the prompt; nothing compares text with it or rewrites text to match it (a test
  checks an unaccented reading stays unaccented). The note and its source run are stored in
  `evidence/spelling_note.json`.
- The rare-character flag (`src/akshara/validation/rare_characters.py`) adds an informational review item
  for each letter seen at most twice in a book, asking for a look at the scan. It never changes text and,
  being informational, does not change tiers or rubric scores.
- Guards: offline tests (`tests/test_reader_profiles_and_note.py`), baselines for the adopted candidates,
  and an exam test that fails if Hydrogen stops beating Flash, or the note stops beating a plain Flash
  repeat, on held-out pages.

**Why:** these were the only levers that won on held-out pages (D12), and both choices must be visible and
overridable by a person rather than hidden heuristics.

**Rejected:** choosing the reader automatically from page content (hidden, hard to audit); making the
rare-character flag a blocking warning (it would change labels and scores of every book at once; it can
be promoted later if a person finds it worth it); deriving the note from the answer keys (never).

**Not checked:** no paid run was made with the new settings, so the pipeline's real Hydrogen and
note-bearing requests are tested with a mock reader only. Existing editions still carry their Flash
readings until a re-extraction is approved.

## D16 — Outside review (Gemini) triaged; layout-neutral table scoring; no exam text in prompts (2026-11-13)

**Context:** an outside Gemini review left 28 uncommitted files. An audit (main session) and a re-check here
against the scans and source PDFs sorted them. Bhuvanesh has not yet decided on one item (below).

**Kept:**
- The hotspot verifier no longer strips a rare printed accent after one re-read, and no longer invents a
  bracketed footnote label (`[21]`) the printer did not set. The edition now shows that footnote as an open
  review item instead of scoring 100 (test updated to expect this).
- Each paid call reserves a cost from `config/pricing.json` before it starts, so a cost ceiling holds for
  pricier readers such as Hydrogen; an unpriced model now fails instead of falling back to a guess.
- The exam scorer: tables aligned in 2D (`colspan`/`rowspan`), a numeric-cell metric, and the other
  comparison rules listed with their reasons in `docs/EXPERIMENTS.md` §3 (mid-line hyphens now scored,
  reference `<unclear>` not charged, accents not double-charged as markup, fraction and ditto forms).
- Answer-key corrections confirmed on the scan: Palas p. 79 footnote prints the misprint `Cuuningham's`;
  Palas p. 79 `anāk<unclear>ā</unclear>ri` (broken sort, ā vs ī undecidable). Dutt p. 314
  `<unclear>8</unclear>2,608`: 14 pensioners under R.3,000 cannot draw R.82,608 and 32,608 makes the column
  add up; the note's claim that JBIG2 compression caused it was false (the page is two 8-bit JPEG 2000
  layers) and is corrected.
- The edition's one-line provenance statement now starts from the tier actually earned ("Automated
  reading (n open review items)" for a community edition) instead of always saying "Machine-checked".
  It claims less, never more.
- Profiler model hints follow D15 (Hydrogen for transliteration and non-Latin books, Flash otherwise);
  the Hydrogen per-page estimate is ~2.7x Flash as measured, not Gemini's ~7x.

**Reverted or corrected:**
- Exam text in prompts: the system prompt quoted four exam answers (`Cuuningham`, `Wissenchaften`,
  `vaivaśvata`, `ٮ`) and `book_map.md` an exam word (`Súdra`). Replaced by general wording or a word from no
  exam page. New offline test `tests/test_prompts_carry_no_exam_answers.py` derives distinctive words,
  5-digit figures and 8-word runs from the answer keys and fails if any prompt holds one. (Gemini's own
  change removing the Dutt p. 314 figures and headings from the prompt's worked example is kept: that
  example had been the exam page itself.)
- Answer keys rewritten into one reader's table layout (Opium p. 15, Naoroji p. 501, and the Dutt p. 314
  header): the earlier layout is restored as the main answer and Gemini's layout kept as an equally faithful
  `alternative_blocks`; a reader is scored against whichever layout it matches best, and the exam refuses
  to load an alternative whose letters, digits or marks differ from the main answer
  (`src/akshara/validation/exam_layouts.py`).
- Answer-key "corrections" not supported by the scan, restored: Palas p. 122 `Bcurbons` (the print shows an
  open c), Ferishta p. 40 `Golçonda` (a cedilla is printed) and `wo<unclear>ſ</unclear>thy`, Palas p. 81
  `Teṣāmmaṇḍaṁ` (no space printed), Pirie p. 10 `CH<unclear>U</unclear>NGIZ` (the half-cut capitals do not
  settle U vs I; no new evidence).
- Reader profiles (D15 stands): Gemini moved `tables` to Hydrogen ("5x better on tables"), turned the
  spelling note off ("changed 0 special characters"), dropped the re-read of note-bearing pages that turn out
  to be tables, and moved two books to `tables`. All reverted; the measurements are below.
- The 1-bit scan warning claimed JBIG2 digit substitution for any black-and-white scan. It now says faint
  strokes and accents may be lost, and names JBIG2 only when the PDF actually uses that filter.

**Measured (all 54 pages, D16 scorer, layout-neutral keys; errors, lower is better):**
| Comparison (same pages) | Half | Accents & special letters | All characters | Table cells | Numeric cells |
|---|---|---|---|---|---|
| Flash vs Flash repeat (noise) | tuning | 54 vs 57 | 449 vs 832 | 53 vs 126 | 36 vs 97 |
| | held-out | 67 vs 71 | 671 vs 772 | 131 vs 138 | 11 vs 18 |
| Flash -> Hydrogen | tuning | 54 -> 37 | 449 -> 343 | 53 -> 6 | 36 -> 3 |
| | held-out | 67 -> 29 | 671 -> 580 | 131 -> 30 | 11 -> 4 |
| Flash repeat -> Flash + spelling note (12/14 pp) | tuning | 49 -> 34 | 311 -> 1090* | 13 -> 10 | 4 -> 1 |
| | held-out | 47 -> 36 | 335 -> 283 | 9 -> 22 | 1 -> 3 |

\* one table page read with the note (Akbar p. 183: 64 -> 855); in production the note is withheld from
table pages and any page that turns out to hold a table is re-read without it (D15), which is why that
re-read stays.

Reading: the spelling note does cut accent errors (Gemini's "changed 0" was wrong) and does hurt tables,
so D15 stands. Under the corrected scorer Hydrogen makes fewer table errors than both Flash runs on both
halves, but the table result rests on four pages per half, mostly three: Dutt p. 314 (Flash folds
section-head rows into data rows; 123 vs 29 cells), Naoroji p. 501 (Flash's two runs differ, 32 vs 7, Hydrogen
1) and Watters p. 15 (Flash invents a 14-cell table). On the D12 scorer the same reads gave tables 136 vs 142
(tuning) and 243 vs 181 (held-out), so part of the earlier "wash" was the scorer. Too few pages to move the
`tables` profile: Hydrogen is to be confirmed on about 20 table pages from the table-heavy books first.

**Not decided (Bhuvanesh):** Gemini made "verified" require two different people strictly (a distinct
earlier reviewer, the same page text, separate proposal files, community sign-offs default to first-person
proofing). Set aside, unapplied, until he decides; the code keeps the earlier rule (a reviewer cannot promote their own first sign-off to verified).

**Rejected:** rewriting answer keys toward any one reader's layout; settling contested glyphs by
arithmetic or by the book's other spellings; a hand-written list of banned words for the prompt test (it
would only catch leaks already found).

## D17 — Two-person "verified"; tables stay on Flash; first Hydrogen batch re-read (2026-11-13)

**Decided (Bhuvanesh: "whatever you recommend" on the two-person rule; paid steps approved, $3.22 spent):**
- A page is `verified` only when a second, different named person signs off on the same scan and the same
  page text, from a separate proposal file; a single sign-off records `p1_proofed`; generic handles
  (`community`, `bot`, ...) cannot sign off; CI checks committed ledgers and proposals for this. This makes
  the label say exactly what "verified by two people" already promised. No committed ledger had a human
  sign-off, so nothing was downgraded.
- **Tables stay on Flash** (D15 unchanged). On 20 table pages from four table-heavy books, outside the exam
  ($1.74), the readers agreed on 92% of 1,930 cells. Checked on the scans: figures misread Flash 2,
  Hydrogen 10 (9 on one low-resolution Dutt scan, reading 8 where the printed totals need 3); figures on the
  wrong row Flash 10 (section heads merged), Hydrogen 2. Hydrogen's exam lead on tables (D16) does not
  carry over enough to justify 2.7x the cost. Record: `benchmarks/table_check/`.
- **Mughal Administration keeps its Flash edition.** The first real Hydrogen batch re-read ($1.48, 88 pages,
  no failures) differs from Flash in accents on only 6 words (Hydrogen dropped 4 printed marks). The batch
  path works end to end. It exposed one bug, now fixed with a test: Hydrogen wraps footnote labels in
  quotes or `<sup>`, which broke callout links (`normalize.py`).

**Why:** the exam pages were chosen for being hard; on ordinary pages of these books the cheaper reader is
as good. Hydrogen's measured advantage is on densely accented and non-Latin pages (Palas, Periplus kind).

**Rejected:** switching `tables` to Hydrogen; re-reading Mughal Administration into the library; deciding
contested 3/8 glyphs by arithmetic in an edition (arithmetic was used only to judge which reading matches
the print).

**Open:** whether the `transliteration` threshold (0.5% marked words) is too low. Mughal (0.6%) gained
nothing; the next test is a Hydrogen re-read of a heavily accented book against its Flash edition.

## D18 — Reverses the two-person part of D17 (2026-11-13)

**Decided (Bhuvanesh: "2 person was not my reco"):** the stricter two-person rule in D17 is withdrawn. D17
recorded it as his choice; it was not, it was the lead's reading of an unclear message. "Verified" goes back
to the earlier rule: a reviewer cannot promote their own first sign-off to verified, and a single named
sign-off may still record `verified`. The rest of D17 stands.

**Why:** what "verified" requires is a product decision for Bhuvanesh, not the lead.

**Open:** what "verified" should mean for a solo project, decided by him. The withdrawn version is in
commit d01c5f9 if he wants it back.

## D19 — Character metric no longer counts table cell dividers (2026-11-13)

**Decided:** in the exam's character metric a table row is its non-blank cells joined by spaces, not the
cells joined with ` | `. Layout differences were charged twice, once by the table metrics and again as
characters: on Dutt p. 314 Hydrogen's 363 "character errors" were 90 real ones. Held-out character errors on
the stored reads: Flash 671 -> 379, Hydrogen 580 -> 304, a Flash repeat 772 -> 488; the order of readers is
unchanged. Baselines regenerated. Offline test: a different cell layout with the same figures scores 0
character errors, and one misread digit scores 1.

**Rejected:** dropping table rows from the character metric altogether (a misread figure must still count
there for pages scored without a table key).

**Also recorded (free audit, `docs/EXPERIMENTS.md` §7.8):** most remaining block-type errors come from an
unwritten convention for numbered inscription lines, and the keys themselves are inconsistent on it. Fixing
that needs a convention in the prompt and a measured re-read, so it is a next step, not done here.

## D20 — Accent check on real books; Mughal to Flash; two prompt rules (2026-11-13)

**Approved by Bhuvanesh ("All three (~$2.30)"); spent $2.05.**

**Accent check ($1.15).** 20 accent-dense pages outside the exam (Palas 12, Periplus 8), read by both
readers. They agree on about 96% of ~838 marked words. Each of the 33 disagreements was checked on the scan
(`benchmarks/accent_check/`): Hydrogen right 19, Flash right 12, 2 unverified. Periplus 6-0 to Hydrogen
(Flash adds dots not printed, e.g. `Pāṇḍya` for printed `Pāndya`); Palas 13-12, a tie (Hydrogen "corrects"
toward textbook Sanskrit, e.g. `Kāmbojeṣu`, `Dṛśo`, where the print has `Kāmbojesu`, `Dṛso`). Decided: keep
Hydrogen for Palas and Periplus (a modest edge, about a third fewer accent errors); move Mughal
Administration to `english_prose` (Flash), since its full Hydrogen re-read (D17) gained nothing. The 0.5%
rule of thumb stays for books not yet tested.

**Prompt rules ($0.90 for the two halves + $0.03 repeat).** Added to `prompts/page_extract.md`:
(1) numbered lines of inscriptions, copper plates, colophons and manuscript extracts are one `verse` block
per numbered line; (2) a section heading inside a table is its own `subheader` row and figures on the next
line belong to the next row. The answer keys were made consistent first (Palas p. 81 `list_item` -> `verse`;
Palas p. 79's 15-line block split one per line; text unchanged, checked). Flash with the rules, against
Flash's two earlier reads of the same pages:
- Inscription block-type errors: tuning 28 and 14 -> 0; held-out 15 and 0 -> 0. **Adopted.**
- Table cells: tuning 39 and 114 -> 31; held-out 131 and 138 -> 119 (Dutt p. 314 123/125 -> 108). Smaller
  than Flash's run-to-run swing on the tuning half, so **not proven**; kept because it states the convention
  the keys already use and no harm was measured. Revisit with a repeat.
- Held-out accent errors first rose to 92 (vs 67 and 71): one run wrote anusvara `ṃ` for printed `ṁ` on the
  whole of Palas p. 79. A repeat of the two affected pages read `ṁ` correctly (p. 79: 38 -> 12), so this was
  run-to-run noise, not the rule; with the repeat the half totals about 58. Recorded as a Flash noise mode:
  a whole-page flip between two similar marks.

**Not checked:** Hydrogen with the new rules (budget); the rules on pages outside the exam.

## D21 — Re-reads of Dutt and Naoroji not promoted; control characters flagged at entry (2026-11-13)

**Approved by Bhuvanesh ("Yes, both", then "Let it finish (~$5.10 total)" when the cost passed the ~$3.50
estimate); spent $5.10.** Pushed the 18 commits to the private repo first (CI green).

**Re-reads (Flash, batch, preview runs `g38-batch-v1`, library untouched):** Dutt *Famines* $1.88 (347
pages), Naoroji *Poverty* $3.23 (691 pages); every page read, both stopped at their ceilings in the
optional table-checker stage. Compared with the library editions: the readings agree on 99.8% of words
(182 differing pairs in 88k words; 638 in 260k). A random sample of differences checked on the scans: the new
readings fix leftover line-break hyphens inside words (`expres-sion`) and a few misreadings (`nines` ->
`mines`), and mark uncertain ink (`<unclear>`, 23 on Dutt) where the old ones never did; but the new
Naoroji reading writes `*` for the printed raised decimal point in 60 places (`65*82` for `65·82`), which the
old edition read correctly all 886 times. **Decided: keep both library editions.** The old editions are much
better than their "Qwen" label suggested; the re-reads stay as previews in `workspace/experiments/`.

**Fixed (bug found by the re-read):** the reader emitted a BEL control character inside a word (Naoroji
p. 412), which broke the EPUB build. Control characters are now removed where model output enters
(`extraction/wire_text.py`), and the page gets `control_characters_removed`, which the page-integrity
validator reports as a review item. Test added.

**Cost lesson:** the Stage 2.5 table adjudicator re-reads flagged table pages with gemini-4-argon at about
$0.15 a page; it was not in the estimate. It also accepts a re-reading when the table's sums agree better,
which leans toward arithmetic reconciliation; to be reviewed before it runs on more books.

**Next for Naoroji-type books:** a prompt line or a review flag for raised decimal points, measured first.

## D22 — Table adjudicator off by default (2026-11-13)

**Decided (Bhuvanesh asked for the review):** Stage 2.5, the table adjudicator, no longer runs unless a book
sets `dual_witness_on_tables = true`. The default is false in the code and both collections.

**Why (code and the two re-reads, D21):** on pages where table totals do not add up, it told gemini-4-argon
which totals failed, re-read the whole page, and kept the re-read whenever no more totals failed than
before, ties included. That chooses digits by arithmetic, which the fidelity rules forbid. What it did:
Dutt p. 310, six figures changed by 3<->8 swaps on a poor scan, accepted because mismatches fell 16 -> 8;
Naoroji p. 40, every printed raised decimal point `33·6` normalised to `33.6`, accepted because sums did not
get worse; Dutt p. 316, `22,300` -> `22,800` and `125,360` -> `125,860`, which the printed totals contradict,
also accepted. It replaced prose as well as tables, cost about $0.15 a page against a $0.025 reservation
(so cost ceilings overshot), and never triggered on the exam (E3), so no measured benefit exists.

**Kept:** the blind totals strip (re-reads total rows alone at 450 DPI and only flags disagreements), and the
table-total validator, which leaves mismatches as review items for a person with the scan.

**Rejected:** keeping it with a stricter acceptance rule. Any acceptance rule based on totals agreeing has
the same flaw, and there is no evidence the stage helps.

## D23 — Never read digits from a JBIG2-masked page; Dutt repointed to its originals (2026-11-14)

**Found (checking Gemini's 2026-11-14 audit, `reviews/2026-11-14-gemini-swarm-audit-and-roadmap.md`):** Internet
Archive PDFs draw each page's letters through a 1-bit JBIG2 soft mask over a JPEG 2000 foreground. Lossy JBIG2
stores one glyph's shape for another. Compared with the raw camera JP2s, the Dutt PDF draws 15,048 where the
book prints 15,043 (p. 314), and on p. 316 turns 3 and 6 into 8 and one 3 into 9 (22,300, 125,360, 1,533,
†686,314, ‡3,449, 6,910, 7,130, 1,766, 998,053 all drawn wrong). D16's note ("two 8-bit JPEG 2000 layers, not
JBIG2") and the 2026-11-13 lab note ("originals ... identical") were wrong: the mask was missed because
`pdf_ingest.py` checked only the main image's filter, so `uses_jbig2` was false on every PDF.

Our `.originals.pdf` files are safe: `archive_originals.py` draws the camera JP2 on top of the old layers, and
the render reads the print (†686,314).

**Decided:**
- `pdf_ingest.py` checks the visible top image and its soft mask; extraction now refuses any target page whose
  text comes from a JBIG2 mask and says to run `akshara fetch-archive`. Test added.
- Dutt `book.toml` points to `sources/famines-and-land-assessments.originals.pdf`. Its library edition is not
  re-read now (owner's choice: new books first, old books re-read later beside them).
- Affected evidence: 23 of 54 exam pages (every `donor-*` page) and 12 of 20 table-check pages (Dutt, Naoroji)
  were read from masked images, and their keys were likely typed from them. They are rebuilt from camera JP2s
  before any further model comparison. Until then the table routing in D17 and the Mughal routing in D20 stand
  but are unconfirmed; they are re-decided on clean pages, by ink only.

**Rejected:** a per-book switch to allow masked sources. Archive.org keeps the JP2s for its scans, so there is
no case yet that needs it.

## D24 — Only Gemini readers supply text; a page that runs out of tokens is re-read once (2026-11-14)

**Decided:** the pipeline no longer builds the `qwen3.7-flash` "disjoint rescue" reader. D9 disqualified
Qwen and DeepSeek as text sources, yet both collections still named Qwen as the last fallback, and its
diacritic-loss guard is skipped on pages with few accents (most English pages). A page that no Gemini reader
can read now fails closed with the visible "page unavailable" banner. A page that stops at the 16,384-token
output cap is re-read once by the same reader with 32,768 tokens before the cheaper `gemini-3.6-flash`
fallback sees it. No shipped page came from Qwen in native runs; two came from 3.6-flash after a mojibake veto.

**Rejected:** keeping Qwen behind a stricter guard (D9 already measured 18–74% diacritic corruption).

## D25 — Batch page images go up lossless (2026-11-14)

**Decided:** under `--batch`, page renders over 1.8 MB were silently re-saved as JPEG quality 92 (64% of renders
on disk; every page of From Akbar to Aurangzeb), and encoding errors were swallowed. Live runs and every exam
and lever experiment sent lossless PNG, so experiments did not measure what book runs read. Oversized renders
now go up as lossless WebP (pixel-identical, about half the PNG size); an encoding error stops the run.

**Not claimed:** that JPEG caused Naoroji's `65*82` misreading (D21). All of those errors were on one JPEG page,
but 22 other JPEG pages in the same run had 276 raised decimal points read correctly.

## D26 — Claude added as a bake-off reader; how pages are shown to it (2026-11-14)

**Decided (task from the main session; no paid call made):** `src/akshara/providers/anthropic.py` reads pages
with Claude (`--model anthropic/claude-opus-5-5`, `anthropic/claude-sonnet-5-5`, `anthropic/claude-haiku-5-5`;
ids and prices from Anthropic's docs, checked 2026-11-14, now in `config/pricing.json`). It is a bake-off
candidate only: D9 applies, so it supplies book text only after beating run-to-run noise on the exam's held-out
half without corrupting diacritics, and it is never a fallback.
- **Pixels.** Claude reads at most 2,576 px on the long edge and 4,784 visual tokens (28x28-px patches) per image,
  and silently shrinks larger images. 47 of the 54 exam renders are larger (native scans up to 3,903 px), so a
  single image would lose about 40% of each page's pixels. By default a page that does not fit is sent as one
  reduced whole-page image (layout, reading order, bboxes) plus 2–4 overlapping strips at native resolution
  (128 px overlap, so a line cut by one seam is whole in the other strip), and the prompt says to read letters
  from the strips and transcribe overlaps once. Average image input rises from ~4,650 to ~13,300 tokens per
  exam page. `:page` after the model id (`anthropic/claude-opus-5-5:page`) sends only the reduced page: cheaper,
  a known fidelity cost, kept as the control that tells whether the strips earn their price. Images go up as
  lossless WebP (D25); an image over the API's 10 MB limit stops the read. Every reading records exactly
  which pixel sizes were sent.
- **Output.** Structured outputs (`output_config.format`, JSON schema) constrain the reply to
  `page_extract_wire`; the API cannot enforce numeric bounds or exact array lengths, so those move into field
  descriptions and the full schema is checked on every reply. Found on the first live request: the API also
  rejects a nullable field that lists allowed values (`table_role`), so nullable fields are sent as "X or null";
  and Claude put a box edge at 1020, which failed the whole page. Box coordinates (layout, never text or digits)
  are now pulled onto 0..1000 and the number moved is kept in provenance (`bbox_values_clamped`).
- **Thinking.** Claude 5.5 models always think; the book's `thinking_level` maps to `effort` (minimal/low ->
  low, medium, high, xhigh, max). `max_tokens` is the requested output cap plus room for thinking (8k at low up
  to 32k at xhigh/max), so thinking does not eat the answer; a stop at the cap is `max_tokens`, re-read once by
  D24's rule. `refusal` -> `safety`, context overflow -> `max_tokens`, anything else but `end_turn` -> `unknown`.
- **Cost.** The system and extraction prompts are identical on every page and cached (later pages pay 0.05x for
  them). `estimate_cost_usd` gains cache-write tokens (`cache_write_per_million`, 1.25x input), so costs include
  them. API version header `2026-10-21`.

**Rejected:**
- *The official `anthropic` SDK.* It is the usual default, but this is one non-streaming POST with our own
  retries and parsing, the repo already calls OpenAI-compatible APIs with `requests`, and the owner's rules ask
  for no new dependency unless the platform path is clearly worse. Revisit if Batch (50% off) is wired for Claude.
- *Letting the API downscale, or downscaling the whole page ourselves (`:page` as default).* Throws away pixels
  on 47 of 54 hard pages; kept only as the measured control.
- *A crop/zoom tool the model calls in a loop* (Anthropic's suggestion for dense images). Several turns per page,
  the model decides what to inspect (it may skip it at low effort), every turn re-sends the images, and results
  vary run to run. Fixed strips give every letter native pixels in one deterministic call.
- *Server-side refusal fallback to another Claude model* (Anthropic's default advice). A fallback would let a
  different model read the page, which a bake-off must never do (D9). A refusal fails the page closed.
- *Message Batches now.* The pipeline's batch path is Gemini-only; worth adding only if Claude wins.

**Not checked:** no request has gone to Anthropic; payload, tiling, schema handling, stop reasons and cost math
are tested offline (`tests/test_anthropic_provider.py`), including one run through the real pipeline with a fake
API. Claude's token counts for our prompts and its thinking at `low` are estimates until the first paid run. The
pipeline's per-call cost reservation (sized for Gemini) is ~10% below a tiled Opus page, so a cost ceiling can
overshoot by a few calls.

## D27 — Claude supplies no book text; one image per page by default (2026-11-14)

**Decided (Bhuvanesh approved the $18-capped bake-off; it cost $11.49, E9):** no Claude model may supply text.
On all 54 exam pages every Claude reader is behind gemini-4-hydrogen and gemini-3.8-flash on letters and accents
(special characters: Hydrogen 3.96%, Flash 6.41%, Sonnet 5.5 8.22%, Opus 5.5 12.4%, Haiku 5.5 15.7%). The failure
is omission, not modernisation: Opus changed or stripped accents on 33 of 1,531 accented words (Hydrogen 43) but
left 119 out (Hydrogen 19), once replacing a ~50-row table with "Standard–1663 rows"; effort low produced no
thinking on any page.

The native-resolution strips of D26 made Opus worse, not better (character errors 7.8% vs 2.2% with one image;
it stopped early on some pages and placed boxes off the page). The Claude reader now sends one image per page
by default, reduced to Claude's limit; strips remain available as `:tiles` for a later test.

**Rejected:** keeping strips as default because they are "more pixels" (measured worse); declaring Claude unfit
at every setting (only effort low was tried; one tuning-half Opus run at effort high would settle it).


## D28 — Hydrogen reads table-heavy and Indo-Persian books; Flash keeps plain English prose (2026-11-14)

**Decided (Bhuvanesh agreed, without a further paid run):** the `tables` reader profile now uses gemini-4-hydrogen,
and Mughal Administration goes back to `transliteration` (Hydrogen). This reverses D17's "tables stay on Flash"
and D20's move of Mughal to Flash. `english_prose` stays on Flash with the spelling note.

**Why:** rescored exam (EXPERIMENTS §6.6), Hydrogen vs Flash: table cells 2.8% vs 13.7%, numeric cells 1.1% vs
6.3%, special characters 3.96% vs 6.41%, characters 0.58% vs 0.64%. Flash's own repeat swings table cells by
about 5 points, far less than the gap. The 23 masked donor pages (D23) only worked against Hydrogen: on Dutt it
transcribed the mask's wrong digits where Flash guessed the print. D17 rested on a table check decided partly by
arithmetic (fresh-eyes review finding 1). On Mughal, the scans show Flash silently corrected printed misprints
(`Khaisa` -> Khalsa, `reeovery` -> recovery, `tru t.` -> trust) that Hydrogen kept; D20 compared accents only.

**Cost:** about 2.7x Flash per page; a 350-page book is roughly $7–8 in batch against $3.

**Rejected:** a fresh $7 Flash-vs-Hydrogen exam first. It could only widen the gap, so it would not change the
decision; a Hydrogen repeat (~$1) can still measure Hydrogen's own run-to-run swing later.

**Not changed by this:** published editions keep the reading they were made with until re-read; the stored
Mughal Hydrogen run (`g4-hydrogen-batch-v1`) can be promoted after its differences are checked on the scans.

## D29 — The hotspot verifier says "confirmed" only when it is; impossible letters fixed from the close-up (2026-11-15)

**Found (Smith, Early History of India, `hotspots-v1`, $1.49):** of 368 close-up re-reads the verifier labelled 360
`confirmed_original_compositor_ink`, including blocks where the close-up read `Pōros` and the page text said `PŁros`.
The prose path only proposes four kinds of fix (proper-noun witness, numbers, `<unclear>`, final stop); every other
outcome was called "confirmed", and those pages were credited as re-read against the scan.

**Decided:**
- "Confirmed" only when the close-up reads the same text (figures, for table rows); otherwise
  `zoom_differs_unresolved`, with the close-up kept for a person. Unresolved verdicts earn no re-read credit.
- One narrow new fix: a word holding a letter no transliteration here uses (`Ł`, `š`, `ĥ`, …) is replaced by the
  close-up's word when exactly one same-length word matches at every other position (`PŁros` -> `Pōros`).
- Every proposal is still checked on the scan before import. On Smith 22 of 25 were right; the close-up itself
  misread `Deīmachos` as `Deïmachos`, and `973 -> 974` contradicted the page. Re-labelled offline from the stored
  close-ups (as-run copy kept); re-read credit fell from 229 pages to 72.

**Rejected:** fixing accent drift from the close-up automatically. The close-up misreads marks too, and Smith's
printer is inconsistent (`Sātakarni` and `Sātakarṇi` both printed); those stay review items.

## D30 — The AI lead's scan checks count as machine re-read evidence, in a committed file (2026-11-15)

**Decided (Bhuvanesh: "Yes, record them"):** when the AI fidelity lead compares edition text with crops of the
scan, the verdicts go into `books/<id>/scan_checks/<date>.json` (page, block, word, verdict, why, method) and
`akshara record-scan-checks` records them in the proof ledger as machine re-read evidence of kind `scan_check`,
with the file's sha256. A `printed_as_read` block confirms its accent-drift items as attested compositor variants,
exactly as a verify-hotspots confirmation does. It is never a person's sign-off: `signoff_method` stays
`machine_reread`, the reviewer names the AI, and the edition still says "no pages yet checked by a person".
Pages already holding verify-hotspots evidence get the scan check beside it (`additional_evidence`); a later
verifier run keeps it; a person's sign-off is never touched.

**Why:** on Smith, 98 of 105 accent-drift words were checked on the scan and found printed without marks (the
compositor was inconsistent); with nowhere to record that, they stayed open review items forever and the score
could not reflect the check. Score 64.8 -> 74.8 (community).

**Rejected:** recording the checks as `verify_hotspots` evidence (it would claim a model close-up run that did not
happen) or as human sign-offs.

## D31 — Pre-Flight Corpus Hardening & Buchanan (1807) Wide-Table / Backup-Witness Harness (2026-11-17)

**Decided:** Before launching the 74-book Indian Economic History digitization waves (`reviews/2026-11-16-indian-economic-history-corpus-pipeline.md`), harden both Archive.org ingest and wide-table / damaged-leaf rescue across five subsystems (verified by an independent fresh-context Hydrogen audit + regression suite, `271 passed` in `./verify` and `16/16` strict-shelf editions valid):
1. **Same-tier live retry & 2-band split before model downgrade (`extraction/pipeline.py`):** In `_rescue_failed_page`, exhaust same-tier retries on `primary_provider` — `RECITATION` `[L01]` scanline retry, `32k -> 65k` token escalation (including after quality vetoes), `65k` live quality retry, and 2-band inter-line horizontal split (`_rescue_recitation_split_bands`, preserving `continues_from_prev`/`continues_to_next`, `page_orientation`, and `warning_codes` while vetoing empty inked half-bands) — before calling `secondary_fallback` (`gemini-3.6-flash`).
2. **Grid-anchored `C01..Cnn` Set-of-Mark column strips (`validation/tables.py`, `extraction/hotspot_verifier.py`):** For flagged single and `Compound ... columns A..B` `table_total_mismatch` warnings, `collect_table_column_strip_targets` scopes each subtable strictly after any preceding `total` block on the page, infers modal body column width, renders 450-DPI `[Stub | Col k-1..k+1]` strips (including 2-column `No. | Article` / `Village | Landlord` stubs), physically masks intermediate `Total`/`subtotal` bands with paper fill (`Law D22`), matches duplicate/empty stubs sequentially in reading order, and maps logical 2D indices safely around `colspan`/`rowspan` cells. `detect_table_column_bounds_norm` uses `MaxFilter(9)` local contrast + interior whitespace-valley subdivision to snap column dividers onto printed rules.
3. **Backup-witness HTTP Range leaf swap (`source/archive_originals.py`, `extraction/pipeline.py`, `books/journey-from-madras-vol-{i,ii,iii}/book.toml`):** When a leaf has `>= 3` `<unclear>` spans (counting `table_row` cells once without double-counting `tagged_text`), `fetch_backup_witness_leaf_png` streams the corresponding leaf from `backup_archive_ids` via HTTP `Range` requests (supporting ZIP64 EOCD/CD records, `extra_len > 512` local headers, and `<pageNumber>` lookup in `scandata.xml`). Swaps are admitted only if `_backup_page_matches_primary` confirms matching `printed_folio` (when present) and `>= 20%` clean 4+-letter legible vocabulary overlap. (`journey-from-madras-vol-iii` uses live alternate `journeyfrommadra03hami`; Vols. I–II use `b30455091_0001` / `b30455091_0002`.)
4. **Pre-decimal colonial arithmetic, continuation headers & multi-page tables (`validation/tables.py`, `compiler/book_ast.py`):** Added compound carry schemes (`Candies/Maunds/Seers`, `Mudies/Hanies`, `Acres/Guntas/Anas`, `Bighas/Kathas/Dhur`, `Mds/Srs/Ch`, `Rs/a/g/c`, `Pag/Fan/An`), skipping blank compound `Total` rows while falling back to single-column validation if non-numeric cells occur; added `Carried over`/`Brought forward` subtotal collapse; skipped `margin_note` in `group_table_blocks`; fixed Bengali `\u09f8\u09f9` (`0.75`) and `৲`/`৳` currency stripping; and transferred `[[FOLIO:pnum:folio_label]]` anchors to the first kept body row when `build_book_ast` drops repeated continuation headers.
5. **Archive.org ingest, scripts & sideways broadsides (`source/archive_originals.py`, `source/pdf_ingest.py`, `source/sideways_table.py`, `extraction/normalize.py`, `core/scripts.py`):** Added gzip `scandata.xml` decoding, `_tif.zip` selection, tightened Scribe `leafNum=0` vs `_0001.jp2` offset alignment (`len(xml_nums) == len(leaf_nums)`), `Modi` (`U+11600..U+1165F`), `MaxFilter(9)` + `h_top/h_bot` sideways orientation scoring (`6/6` Vol. III sideways leaves `rotated_ccw_90`), `alpha4_words <= 45` guard so upright foldouts (`pp. 11, 13, 15`) are not rotated, `[y0, x0, x1, y1]` table-row bbox normalization, and idempotent raw/preview syncing in `_fix_upside_down_prerotated_page`.

**Why:** Pre-flight audit and independent Buchanan Vol. III runtime testing exposed that fallback downgrades to `gemini-3.6-flash` caused 44% of Vol. III arithmetic mismatches, spine shadows flipped verso broadsides 180°, unaligned backup leaf counts risked cross-page overwrites, and naive column-strip bounding boxes leaked intermediate subtotals or collided on duplicate/empty stubs.

**Rejected:** blindly re-running all 16 completed books with paid VLM calls (existing canonical `BookAST` / HTML / EPUB builds stay untouched unless source IR is invalidated; Vol. III's 2 fallback pages were already scan-repaired in `corrections/canonical.json`); keeping unverified Wellcome IDs or admitting unaligned backup leaf swaps.

## D32 — Zero-Trust Corpus, Apparatus, Figure & Provenance Hardening (2026-11-18)

**Found (post-Factories Vols. I–II completion, zero-spend corpus & code audit across 37 compiled editions):** Before scaling to the remaining registered books (`79` total), three parallel read-only audit subagents inspecting code diffs, all `37` `BookAST` outputs, `corrections/`, and `scan_checks/` uncovered five classes of regression and Goodharting risks:
1. `_SCAN_CONFIRMED_UPGRADES` in `src/akshara/validation/__init__.py` silenced `"unclear_ink_span"`, `"footnote_marker_mismatch"`, and `"unlabelled_footnote"` whenever a page carried a `scan_check` entry, and `readiness` credited `machine_reread` pages without verifying post-correction `page_text_sha256`. Meanwhile `loveday-1914` held 105 deleted boilerplate `scan_check` entries and `naoroji-1887` had 4 invalid/mis-anchored corrections.
2. `LATIN_RANGES` (`src/akshara/core/scripts.py`) omitted Latin Extended-D/E (`U+A720..U+A7FF`, `U+AB30..U+AB6F`), causing `eic-first-letter-book-1600-1619`'s authentic 17th-century Record Type abbreviation characters (`ꝑ`, `ƀ`, `ꝓ`, `ꝭ`, `\u0368`, etc.) to be flagged as garble and stripped via 595 mass `set_text` edits in `corrections/canonical.json`.
3. Analytical TOCs and decorative bracketed Roman headers splintered or swallowed sections (`speeches-and-writings-naoroji-1918` TOC collapsed; `early-british-dutt` & `naoroji-1887` skipped Chapter I; `poverty-and-un-british-rule` 102p frontmatter; `palas-of-bengal` Asiatic Society wrapper merged Chapter VI; `musalmans-and-money-lenders` `[I..V]` headers; `etheridge-1868` bare `APPENDIX` + `A..G`; `peishwas-diaries-intro` Section V cut off at p. 41; <=8p pamphlets forced to `section`). Baseline `(<i>a</i>)` / `<i>(a)</i>` / `(a)` callouts and table-interleaved footnote continuations (`naoroji-1887`, `musalmans`, `victorian-age-dutt`) also stayed unlinked (`loveday-1914`: 284 footnotes).
4. Portrait-mode wide aspect threshold `1.5` in `pdf_ingest.py` mis-rotated portrait plates as sideways; side-caption threshold `160` in `book_ast.py` mis-attached marginal text; `early-travels`, `faridpur`, `musalmans`, and `palas-of-bengal` carried rotated/mismatched figure crops; `rubric.py` ignored `table_header_ragged`, `impossible_transliteration_letter`, and `fused_indic_scripts`; and `stage_public_library` needed `allow_blocked=False` rejecting `"blocked_draft"`.
5. `--resume` risked double-180° flipping `prerotated_180_applied` leaves (`pipeline.py`), `archive_originals.py` could mismatch 0-based vs 1-based backup leaves and write rotated target pages, `pdf_ingest.py` missed array `/Filter` & `/Mask` JBIG2 streams, `hotspot_verifier.py` missed multi-row (`1..3`) column-strip offsets and tag-stripped matches, and `gc` skipped stale `batch_requests*.jsonl`.

**Decided:**
1. **Anti-Goodharting & `page_text_sha256` Provenance Gate (`validation/__init__.py`, `validation/apparatus_and_integrity.py`, `proofing/corrections.py`, `proofing/__init__.py`, `extraction/hotspot_verifier.py`, `cli.py`):** Restrict `_SCAN_CONFIRMED_UPGRADES` to `orthographic_diacritic_drift`, `table_total_mismatch`, and `table_blind_total_disagreement`; require matching post-correction `page_text_sha256` on `machine_reread` records across both `_SCAN_CONFIRMED_UPGRADES` and `evaluate_edition_readiness`; compute and preserve `page_text_sha256` + `additional_evidence` in both `record_scan_checks` and `record_machine_rereads` (backfilled across all 23 scan-checked books and all 10 prior `verify-hotspots` books, plus split block IDs fixed in `early-history-of-india-1924` `p0461-b0009-s1` and `naoroji-1887` `p0451-b0036-s1`); prune the 105 deleted boilerplate entries in `loveday-1914` and fix `naoroji-1887` (`102 -> 98`).
2. **Paleographic Record Type Support (`core/scripts.py`, `validation/scripts_and_orthography.py`, `extraction/hotspot_verifier.py`):** Admit Latin Extended-D/E and `PALEOGRAPHIC_RECORD_TYPE_LATIN` + `\u0368`; restore `eic-first-letter-book-1600-1619/corrections/canonical.json` (`628 -> 59` genuine edits, `unmatched=0`).
3. **Generalizable `BookAST` Slicing & `(a)`..`(z)` Apparatus (`compiler/book_ast.py`, `validation/apparatus_and_integrity.py`):** Add `_NUMBERED_CHAPTER_TOC_RE`, `median_gap <= 2` TOC collapse guard, `target_p <= max_toc_page` skip, 12-block `CONTENTS` lookback, multi-token `„` + mixed-case `Appendix`/`Chapter` ditto expansion (`famines-and-land-assessments` Appendices `B..Z`, `naoroji-1887` `„ „ (2)`), redundant Roman numeral deduplication (`naoroji-1887`, `loveday-1914`), `_split_oversized_intro_slice` (`>30`p), `POST_BOOK_ADVERTISEMENTS_RE` catalog isolation, normalized `Asiatic Society` wrapper deduplication & pre-preface `frontmatter` classification (`palas-of-bengal`), bare spread `APPENDIX` + `A..G` in-place pairing & `SEPARATE CORRESPONDENCE` appendix typing (`etheridge-1868`), epistolary shelfmark heading exclusion + `english-factories-india-1618-1621-vol-01/chapter_map.json` annual slicing, `_BRACKETED_ROMAN_HEADER_RE` filtering, `<=8`p pamphlet chapter inference, `peishwas-diaries-intro` tail `end_page: 48` & `end_block_id` completeness check, italic/tabular-guarded baseline `(a)` callout linking, post-`table_row` standalone `Note.—` protection vs legitimate table-interleaved footnote continuations, and `early-history-of-india-1924` / `palas-of-bengal` note splits/merges.
4. **Figure Cropping, Rubric & Public Staging Gates (`source/pdf_ingest.py`, `compiler/book_ast.py`, `rubric.py`, `compiler/library_staging.py`):** Raise portrait landscape-bbox ratio to `2.0`, lower side-caption minimum height bound from `160` to `70` (with `>= 0.5 * ch` vertical overlap against the illustration), visually repair 29 plate crops across 4 books, deduct `table_header_ragged` / `impossible_transliteration_letter` / `fused_indic_scripts` in `rubric.py`, gate JBIG2 source warnings on `jbig2_pages > 0`, and check both `edition_tier` AND `rubric_score.json["recommended_gate"]` / `rubric_score < 70.0` in `stage_public_library_bundle` (`allow_blocked=False`).
5. **Pipeline, Verifier, Ingest & GC (`pipeline.py`, `hotspot_verifier.py`, `pdf_ingest.py`, `archive_originals.py`, `maintenance.py`):** Persist `prerotated_180_applied` (including `cached_adjud` paths), fix `_release_error_or_record` indentation on `book_map`, trigger `_wire_has_csx_mojibake` on single unambiguous CSX glyphs and veto CJK/Kana token leaks (`cjk_token_leak_veto`), fix `did_64k_primary_retry`, backup-witness numeric overlap + skip, `_match_column_strip_corrections` (`1..3` row offset, tag stripping, `stub_cols`), `/Mask` & array-filter JBIG2 checks, `target.set_rotation(0)` + full-range 0/1-based `_pick_leaf` alignment, and `batch_requests*.jsonl` accounting/GC (`34.48 GB` reclaimed). Also record in `english-factories-india-1622-1623-vol-02/dossier.md` that IA item `b29352678_0002` is Wellcome's 1665–1667 volume (1925, PD) mapped to the 1622–1623 slug.

**Rejected:** Suppressing `<unclear>` or broken footnotes via `scan_checks/`, stripping historical Record Type glyphs via bulk `canonical.json` edits, or publishing `<70.0`-scoring un-triaged drafts (`blocked_draft`) without explicit override.

## D33 — Two-Pair-of-Eyes Invariant Audit: Structural & Corpus Invariants Over Brittle Rules (2026-11-18)

**Found ($0.00 audit + empirical testing across 37 compiled editions):** An independent second-model audit of the harness against real-book edge cases uncovered four classes of brittle rules:
1. **H1 — Split multi-line inline styles:** When VLMs closed and reopened inline emphasis at `[L01]` scanline boundaries (`<i>...</i>\n<i>...</i>`), `parse_tagged_text` left `1,365` adjacent same-style tags (`</(i|b|sc)>\s*<\1>`) across compiled editions and 2-column stitched footnotes (`early-history-of-india-1924`) plus cross-page retained hyphen seams (`<i>Dávana-</i><i>giri</i>` in `journey-from-madras-vol-iii`).
2. **H2 — Brittle dehyphenation prefix lists & cross-page joins:** Ambiguous Latinate prefixes (`re`, `un`, `pre`, `pro`, `ex`, `sub`, `inter`, `trans`, `under`, `over`, `post`, `multi`, `counter`, `co`, `to`) inside `_PRODUCTIVE_COMPOUND_PREFIXES` retained soft wraps on normal words (`re-printed`, `un-known`, `to-wards`), unguarded `-ul`/`-i` clitic rules over-retained lowercase suffixes, previously collapsed wraps (`fieldforce`) self-attested in `joined_counts` on recompile, and cross-page prose joins relied on a naive `right[:1].islower()` check that placed `[[FOLIO:...]]` inside hyphenated compounds (`Governor- [[FOLIO]] General`).
3. **H3 — Over-broad normalization heuristics:** `_BINDER_SIG_RE` matched `C`/`L` unconditionally before `is_binder_signature`'s `page_number` check, `_strip_stub_grouping_braces` matched inline rather than strictly line-end braces without guarding `\frac`/`<formula>`, and `_split_folded_stub_subheaders` split inside bracketed notes (`[Including Military Officers...:`).
4. **H4 — Analytical TOC & boundary gaps:** `_resolve_toc_anchored_specs` missed `I. 1. Introduction` normalization (`early-history-of-india-1924`), pre-/post-`CONTENTS` `PRELIMINARY REMARKS` / `BIOGRAPHICAL SKETCH` (`rammohun-1832`, `naoroji-1887`), dual-paginated folio `1` overlap selection (`naoroji-1887` p. 20 vs p. 28), distinct `CHAPTER IV:` prefixing on `I.—...` essays, `table_caption`/title-like `margin_note` targets, `[target_p - 3, target_p + 3]` sub-number lookaround (`naoroji-1887` Grant Duff `(2)` at p. 583 vs fallback into mid-word `land` on p. 586), and carried a dead `"Active" + "rvice"` string branch.

**Decided:**
- **Inline tag coalescing (`core/tags.py`, `proofing/corrections.py`, `compiler/book_ast.py`, `prompts/page_extract.md`):** Added `_coalesce_adjacent_style_spans` inside `parse_tagged_text` (merging adjacent/whitespace-separated `<i>`/`<b>`/`<sc>` spans while keeping `<sup>`/`<sub>`/`<unclear>` separate), refreshed legacy IR blocks/table cells via `_ADJ_SAME_TAG_RE` in `_normalize_ir_block_orthography`, coalesced stitched footnotes in `_assemble_global_footnotes` and cross-page hyphen seams in `build_book_ast`, and clarified cross-line tagging in `prompts/page_extract.md`.
- **Corpus-grounded dehyphenation (`extraction/line_wraps.py`, `compiler/book_ast.py`):** Pruned ambiguous Latinate prefixes from `_PRODUCTIVE_COMPOUND_PREFIXES`, added `archaic_to_compound_retain`, `double_vowel_prefix_retain`, tightened `clitic_compound_retain`, added `_CLOSED_SINGLE_WORD_COMPOUNDS`, added left-word-attested `corpus_compound_head_family`, added `prior_joined_suppress` + `prior_reeval` in `resolve_book_line_wraps`, and routed cross-page hyphenation in `build_book_ast` through `_judge_pair`/`_has_adjacent_compound_hyphen`/`_joined_form_attested` with post-word `[[FOLIO:...]]` placement.
- **Scoped normalization & TOC/section invariants (`extraction/normalize.py`, `compiler/book_ast.py`):** Excluded `C`/`D`/`L`/`M` from the unconstrained `_BINDER_SIG_RE` short-circuit so `page_number < 45` governs `C`/`L`; scoped `_strip_stub_grouping_braces` to trailing line-end braces while skipping `\frac`/`<formula>`; guarded `_split_folded_stub_subheaders` on leading `[` and unbalanced brackets/parens; added `I. 1.` -> `I.` normalization (`saw_roman_sub1`), distinct-numeral `I.—` chapter-prefix guard (preserving matching `CHAPTER I` + `I.—Essays`), `PRELIMINARY REMARKS`/`MEMOIR`/`BIOGRAPHICAL SKETCH` frontmatter rescue, dual-paginated candidate overlap selection, `table_caption`/title-like `margin_note` matching, `[target_p - 3, target_p + 3]` lookaround + mid-sentence fallback advance, and removed `"Active" + "rvice"`.
- **Verification & full `$0` corpus sync:** Added `tests/test_corpus_harness_invariants.py`, refreshed all `10` `verify_hotspots` + `23` `scan_checks` ledger hashes, and recompiled all `37` editions at `$0.00` (`0` split same-style tags, `0` stale proof pages, `297` tests passing in `./verify`).

**Rejected:** Keeping ambiguous Latinate prefixes in `_PRODUCTIVE_COMPOUND_PREFIXES`, adding loose English suffixes (`rate`, `station`, `charge`) to `_COMPOUND_NOUN_HEADS`, or writing single-book regex patches instead of corpus/structural invariants.

---

## D34 — 17th-Century Record-Type, Apparatus & Colonial Ledger Hardening (2026-11-18)

**Context:** Three un-triaged 17th-century Record-Type editions remained `blocked_draft` below 70 (`eic-first-letter-book-1600-1619` 62.0, `english-factories-india-1618-1621-vol-01` 54.0, `english-factories-india-1622-1623-vol-02` 55.5), alongside a stray Tai Le `U+1955` OCR glyph in `early-history-of-india-1924` (p. 368).

**Decision:** Fix structural validator, tag-parser, script-guard, and colonial ledger bugs in code while performing `$0.00` diplomatic scan-triage against `.originals.pdf`:

- **Fused Record-Type abbreviations & inter-word precedence numerals (`core/tags.py`, `proofing/corrections.py`):** Split fused abbreviation+callout superscripts (`_FUSED_ABBREV_CALLOUT_SUP_RE`) and suppressed inter-word precedence numerals (` 1 John 2 Thomas...`) in `_is_non_callout_superscript`; applied `_normalize_ir_block_orthography` during correction normalization.
- **Apparatus & compositor-variant parity (`validation/apparatus_and_integrity.py`, `validation/__init__.py`, `compiler/reports.py`):** Suppressed leading `<sup>n</sup> Capital` marginal clause numbers on `margin_note` blocks in `unit_note_labels`, checked two-column footnote column-order parity (`set(distinct_callouts) == set(distinct_note_labels)`), and added `footnote_marker_mismatch` -> `footnote_compositor_variant` to `_SCAN_CONFIRMED_UPGRADES` and `human_labels`.
- **17th-century colonial ledgers (`validation/tables.py`):** Added `xs|Zer|Pag` to `_STRIP_DECOR_RE` and `_DEDUCT_ROW_LABEL_RE`, preserved `<sup>`/`<sub>` and `<fraction>` tags through `_normalize_blind_total_cell` / `validate_tables` and `parse_colonial_number`, added `Pag_Fan_Cash` (15, 9), `Zer_Laris_Reis` (3, 80), and `Mahm_Pice` (32,) to `_COMPOUND_UNIT_SCHEMES`, negated `Deduct`/`less` rows in `_validate_compound_subcolumns` and `_judge_columns`, and collapsed cumulative subtotals in `_collapse_subtotals`.
- **Script & token-leak guards (`core/scripts.py`, `validation/scripts_and_orthography.py`, `extraction/pipeline.py`):** Registered IPA, Super/Sub, Letterlike, Latin Ext-C, and Math Alnum in `SCRIPT_RANGES`, added `"ł"` to `PALEOGRAPHIC_RECORD_TYPE_LATIN`, flagged non-native alphabetic codepoints (including Ethiopic/Syllabics/Tai Le) in `_scan_codepoints`, and broadened `_CJK_TOKEN_LEAK_RE` to catch mixed Latin+Ethiopic/Syllabics/Tai Le tokens.
- **Scan-verified `$0.00` triage & verification (`tests/test_corpus_harness_invariants.py`, `CATALOG_STATUS.md`):** Recorded scan-verified corrections and `record_scan_checks` ledgers for `eic-first-letter-book-1600-1619` (`97.8`, `community`), `english-factories-india-1618-1621-vol-01` (`100.0`, `machine_checked`), `english-factories-india-1622-1623-vol-02` (`100.0`, `community`), and `early-history-of-india-1924` (p. 368 `Ajantā`), reducing `blocked_draft` editions to `0` (`37/37` passing `validate-edition --all --strict-shelf`, `akshara doctor` `ok: true`, `./verify` `300` offline tests passing).

**Rejected:** Altering printed 17th-century compositor misprints (e.g., duplicate footnote markers or literal addend discrepancies) without recording diplomatic `scan_checks`, or guessing unverified `t`/`ṭ` diacritics against the page image.

---

## D35 — Volume 12 Re-Slug, Mughal Administration Hydrogen Promotion & 4-Axis Edition Taxonomy (2026-11-18)

**Context:** Three open catalog/product items remained from `D18`/`D28`/`D34`: IA scan `b29352678_0002` (Wellcome's 1665–1667 Vol. 12) sat under the `english-factories-india-1622-1623-vol-02` slug; `mughal-administration`'s scan-faithful `g4-hydrogen-batch-v1` run waited in `workspace/experiments/`; and the site needed an explicit provenance taxonomy explaining what each edition's verification status means honestly (`D18`).

**Decision:** Execute all three at `$0.00` offline and recompile the full 37-edition corpus:

- **Re-slug `english-factories-india-1622-1623-vol-02` -> `english-factories-india-1665-1667-vol-12` (`books/`, `sources/`, `workspace/runs/`):** Moved the 1665–1667 `.originals.pdf`, `.originals.report.json`, canonical run `g38-batch-v1`, corrections, and scan checks to `english-factories-india-1665-1667-vol-12` (Foster 1925, Vol. 12, `100.0` `community`), recorded its `proof_ledger.json`, and reset `english-factories-india-1622-1623-vol-02` to IA item `englishfactories02fost` awaiting fetch/extraction (`80` total registered books).
- **Promote `mughal-administration` (`g4-hydrogen-batch-v1`):** Swapped `g4-hydrogen-batch-v1` to `workspace/runs/mughal-administration/` and `g38-canonical-v1` to `workspace/experiments/`, verified scan crops (`arzi`, `karkhanahs`, plus `7` printed compositor variants recorded in `books/mughal-administration/scan_checks/2026-11-18.json` and `proof_ledger.json`), bringing the Hydrogen edition to `100.0` `machine_checked` (`0` open hotspots, `0` stale proof pages).
- **4-Axis Edition Taxonomy (`src/akshara/compiler/taxonomy.py`, `book_ast.py`, `library_staging.py`, `render_web.py`, `collection_portal.py`):** Implemented `build_edition_taxonomy` (`taxonomy-v1`) publishing (A) Tier Contract (`Source-Certified`, `Machine-Checked`, `Community Edition`, `Working Draft`), (B) Provenance & Verification pills (`Read: ...`, `Source: ...`, `Scan-Triaged: ...`, honest `Human Proofed: 0% (Machine + Scan-Crop Only)` vs `X/N pp.`, `Tables: ... Arithmetic-Checked`), (C) Diplomatic & Script profile tags (`Diplomatic Orthography`, scripts, `IAST / Diacritics`, `17th-c. Record Type`, `Statistical Ledger`, `Critical Apparatus`), and (D) Archival metadata tags (`period_covered`, `regions`, formatted `subjects`, `artifacts`) inside `book_ast.json`, `edition_manifest.json`, book landing pages (`.taxonomy-ledger`), and collection/master portals (`.chip-provenance`, `.chip-diplomatic`, `data-search`).
- **Verification & corpus sync (`tests/test_corpus_harness_invariants.py`, `CATALOG_STATUS.md`):** Recompiled all `37` editions (`14` `machine_checked` at `100.0`, `23` `community`, `0` `blocked`), added `test_h6_edition_taxonomy_and_provenance_tags`, and verified `./verify` (`301` offline tests), `akshara validate-edition --all --strict-shelf` (`37/37`), and `akshara doctor` (`ok: true`).

**Rejected:** Reusing `"Source-Certified"` for solo machine-checked books without 100% human scan sign-off, or leaving Wellcome's 1665–1667 volume mislabeled under the 1622–1623 catalog slug.

---

## D36 — Gemini 4 Neon as Default Surgical Adjudicator; Gemini Decision 1 Rejected for Triage (2026-11-19)

**Context:** Evaluated two newly available Gemini models on Akshara's vision tasks (`EXPERIMENTS.md` E10, `$5.26` total approved spend): `gemini-4-neon` (`$3.00/$15.00` per 1M tokens, `$0.15` cached, 2× Hydrogen; 25% cheaper than Argon/Carbon after their 2026-12-01 jump to `$4.00/$20.00`) and `gemini-decision-1` (`$0.10/1M` input, `$0` output, `v1beta/decisions`).

**Measured (`g4-neon-exam-v1`, 54/54 pages, `thinking_level=low`, `$5.24`, `0` failed; vs `g4-hydrogen-exam-v1`, `$2.42`):**
- **All 54 pages:** char `0.38%` (406) vs `0.58%` (629); special_char `3.91%` (105) vs `3.96%` (106); **markup `10.05%` (208) vs `17.64%` (375)**; table_cell `3.29%` (45) vs `2.76%` (37); table_numeric_cell `1.45%` (11) vs `1.06%` (8); spurious added-accent Latin words `23` vs `19`.
- **Held-out 27 pages (confirmation):** char `0.32%` (167) vs `0.59%` (305); special_char `2.56%` (34) vs `2.21%` (29); markup `14.55%` (103) vs `15.83%` (111); table_cell `4.53%` (30) vs `4.78%` (31); table_numeric_cell `1.00%` (3/300) vs `1.67%` (5/300).
- **31 identical-scan current-book pages:** char `0.27%` (197) vs `0.49%` (361); special_char `4.39%` (84) vs `4.61%` (88); markup `5.18%` (86) vs `9.84%` (169).
- **`gemini-decision-1` (`$0.015`, 125 calls):** table detection `100%` (`54/54`), diacritics `96.2%` recall / `77.8%` acc, plates `90.7%` acc; **failed** orientation (`67.5%` on 40 rotated scans), single-page continuations (`72–74%` acc, `44–58%` rec), and micro-glyph diacritic choice (`54.8%`, `17/31` at `ultra_high` on `accent_check`).

**Decided:**
1. Add `gemini/gemini-4-neon` to `config/pricing.json` and switch the default `complex_rescue_model` in `extraction/pipeline.py` and `maintenance.py` from `gemini-4-argon` to `gemini-4-neon` (better char & typography fidelity and 25% cheaper than Argon/Carbon post-Dec 1).
2. Keep `gemini-3.8-flash` (`english_prose`) and `gemini-4-hydrogen` (`transliteration`, `indic_script`, `tables`) unchanged as bulk primary defaults—Hydrogen matches Neon on diacritics and tables at less than half the cost. Neon remains available via explicit book override (`primary_model = "gemini-4-neon"`) for flagship typography/IAST editions.
3. Do not integrate `gemini-decision-1`: it lacks micro-glyph, orientation, and continuation accuracy, and coarse page-level routing is unnecessary complexity against `D15`.

**Rejected:** Replacing Hydrogen with Neon across bulk profiles (2.2× cost for no diacritic/table gain); adding a `v1beta/decisions` REST client for page-level routing.


---

## D37 — Single-Person Human Verification Is Sufficient; Labels Report Actual Reviewer Count (2026-11-20)

**Context:** `D18` withdrew `D17`'s mandatory two-person (`P1 != P2`) rule and left the final definition of `"verified"` for a solo project open. Meanwhile, `is_human_verified_record()` in `src/akshara/proofing/corrections.py` still enforced `p1_rev != rev` while `record_page_proof()` wrote single-person `"verified"` without `p1_reviewer` (creating a state-machine deadlock), and `akshara_proofing/DECISIONS.md` #3/#5 required two distinct humans.

**Decided (Bhuvanesh: "Let's keep one human. Also it is okay. Record it."):**
1. **One human is sufficient for `verified`:** A single named human reviewer signing off on a page against the source scan (`signoff_method = "human"`, non-generic reviewer handle, backed by a reviewable proposal or proofing export file with verified `source_page_sha256` and post-correction `page_text_sha256`) counts as a human-verified page (`verified`) and qualifies toward `source_certified` once 100% of extracted pages are human-verified and rubric/critical gates pass.
2. **Second independent human pass remains optional and explicitly credited:** If a second distinct human reviewer (`P2 != P1`) later verifies the same page, both reviewers are recorded (`p1_reviewer` + `reviewer`), and provenance labels distinguish honestly between single-person human verification ("verified against the scan by a person") and two-person verification ("verified independently by two people") — never claiming "two people" when one person checked.
3. **Evidence & machine/human boundary unchanged (`D4`, `D30`):** Machine re-reads (`verify-hotspots`) and AI scan-crop checks (`scan_checks/*.json`) remain `signoff_method = "machine_reread"` and never count as human verification.
4. **Aligned across repos:** Recorded identically in `../akshara_proofing/DECISIONS.md` (#20); implementation updates to `corrections.py`, `validation/`, `taxonomy.py`, docs, and `akshara_proofing` will follow in Phase 1 so code and labels match `D37` with zero deadlock.

**Why:** Akshara is a solo, self-funded preservation effort; mandating two distinct humans per page blocks solo human certification indefinitely and creates a broken two-repo split. Allowing one human to verify — while keeping strict cryptographic scan/text hash binding and honest 1-person vs 2-person labeling — preserves full archival honesty without artificial bottlenecks.

**Rejected:** Requiring mandatory two-person (`P1 != P2`) sign-off before any page can count as `verified` or reach `source_certified`; allowing generic handles or machine re-reads to count as human verification; displaying "verified by two people" on 1-person checked pages.

---

## D38 — Archival Engineering Constitution, 7-Plane Failure Taxonomy & 4-Gate Evidence Rubric (2026-11-20)

**Context:** Ahead of scaling from 47 compiled editions to the remaining 32 queued volumes (`wilson-1855`, `watt-1908`, `zumeendaree-1839`, and the pre-`2027-01-01` `english_prose` wave), Akshara requires one durable, machine-enforced engineering constitution ensuring every model change, compiler rule, or prompt adjustment is grounded strictly in reproducible evidence rather than intuition or brittle book-specific heuristics.

**Decided:**
1. **North Star:** 100% diplomatic historical fidelity, accuracy, and standards-compliant multi-format reliability from one unified `BookAST` (`Web HTML`, `EPUB 3`, `TEI P5 XML`, `Print HTML/PDF`, `Scholarly Markdown`, `Diplomatic & Tidy CSVs`). Never modernize archaic spellings or transliteration, never invent missing apparatus, and never reconcile table digits by arithmetic (`D22`).
2. **Two-Speed Architecture (`BlockIR` Firewall):** Keep Zone A (*Permanent Archival Spine*: `sources/`, `books/<id>/`, `BookAST`, standards renderers, external validators) strictly isolated from Zone B (*Disposable VLM Extraction Scaffolding*: `providers/`, `extraction/` adapters). Annotate every Zone B workaround (`[L01]` scanlines, `[ymin, xmin, ymax, xmax]` coordinate transposition, CSX/Cyrillic/control-char wire vetoes, 2-band recitation split, Flash `spelling_note`, 2-page `continuation_arbiter`) with an explicit `exam-v1` sunset condition so scaffolding shrinks as frontier VLMs improve. Enforce mechanically in CI: `compiler/` and `validation/` never import `akshara.providers`, and `src/akshara/` carries zero hardcoded `book_id` slugs.
3. **Division of Labor ("Smart Model, Small Paranoid Compiler"):** VLMs perform visual glyph reading, layout classification, and structure drafting; deterministic Python enforces optical scan physics (`D23`, `D25`), page conservation (`extracted + blank + fail_closed == pdf_leaves`), parity/arithmetic hotspot flagging, cryptographic hash chains (`D4`, `D32`, `D37`), and standards rendering.
4. **Declarative-First & Rule of Three:** Quirks observed in 1–2 books belong declaratively inside `books/<id>/` (`book.toml`, `chapter_map.json`, `corrections/`, `scan_checks/`). Engine generalizations enter `compiler/` or `validation/` only on the **3rd independent book** showing the same structural class, paired with an invariant test.
5. **Mandatory 4-Gate Evidence Rubric (Zero Vibes / Zero Guesses):** Every pipeline, validator, compiler, prompt, or model change must clear objective gates before merging:
   - **Gate E1 (`$0` Full-Corpus Replay — `akshara benchmark --corpus`):** Measure exact before/after integer deltas across all compiled editions (`47` books, `15,356` extracted pages, `149,859` IR blocks) with zero regressions. *(Empirical proof during `D38` design: replaying `scripts_and_orthography.py` across all `149,859` blocks proved that replacing `TRANSLITERATION_LATIN` with an unconstrained "admit all Unicode Latin letters" rule would silently miss `68` real VLM/CSX/underdot/IPA-smallcap corruptions across 11 books — including `Kashmģr`, `Bģjāpur`, `taslĥm`, `BŃdh-Gayā`, `Rājyaŕrī`, `Jayapālatạh`, and `Dᴇᴄᴇᴍʙᴇʀ` — killing an unverified guess before any code changed.)*
   - **Gate E2 (`exam-v1` Split Benchmark & Repeat-Noise Gate):** Reader/prompt/lever changes tune only on the `27` tuning pages, beat measured `flash-repeat` noise, and confirm on the `27` held-out pages without raising spurious added diacritics (`D10`, `D12`, `D16`).
   - **Gate E3 (`$0` Independent Output & Schema Gate):** Output/AST changes pass `akshara validate-edition --all --strict-shelf` plus independent external validators (`xmllint --relaxng` on TEI P5, W3C `epubcheck` on EPUB 3).
   - **Gate E4 (Stratified Canary Gate):** New hostile archetypes (`C3`/`C4`/2-col) pass a `6–10` page `--kind experiment` canary inspected crop-by-crop against `.originals.pdf` camera scans before `--batch` spend.

**Why:** Prevents Generation-5 heuristic sprawl (`382` files), prevents Goodharted internal scores (`Law 5.1`), and guarantees every pipeline evolution is justified by reproducible evidence across real scans and the full corpus.

**Rejected:** Book-ID `if` branches in Python; unmeasured "cleanups" or prompt tweaks adopted on vibes or tuning-only gains; self-grading internal validators without full-corpus replay and external schema checks.

---

## D39 — Philosophy of Documentation, Domain-Mirrored Test Suite & Zero-Search Book Discovery (2026-11-20)

To prevent multi-file document sprawl, stale duplicate explanations, chronological test-file dumping grounds (`wave1_to_wave3`, `pre_flight_audit`, `zero_trust_audit`), and manual searching for compiled editions across `library/`:

1. **Single-Home Documentation Contract (`docs/ARCHITECTURE.md` §10):** Every piece of knowledge has **one canonical home** assigned by lifespan and role:
   - `README.md` (project front door), `AGENTS.md` (non-negotiable operating invariants), `CATALOG_STATUS.md` (machine-generated ledger & shelf directory — never hand-edited).
   - `DECISIONS.md` (append-only architectural decisions — old entries are never rewritten).
   - Exactly **7 living files in `docs/`** (no subdirectories): `MANIFESTO_AND_EVOLUTION.md`, `DIGITIZATION_RUBRIC.md`, `ARCHITECTURE.md`, `HARD_WON_LESSONS.md`, `BUILD_PLAN.md`, `EXPERIMENTS.md`, plus reverse-chronological `LAB_NOTEBOOK.md`. Update living `docs/` in place rather than spawning new summary `.md` files.
   - `books/<id>/dossier.md` holds per-book provenance & scan notes.
   - `reviews/` is strictly capped at **`<= 5` active top-level briefs**; once a review is completed or codified in `DECISIONS.md`/`docs/`, `git mv` it to `reviews/archive/` (moved all `8` completed Nov 13–18 briefs in this decision).
   - **Zero `.md` files inside `src/` or `tests/`** (docstrings explain code contracts).
   - **Enforced mechanically** by `uv run akshara doctor` (`doc_sprawl` checks across root, `docs/` files & subdirs, active `reviews/*.md <= 5`, and `src/`/`tests/`) plus CI tests in `tests/governance/`.
2. **Domain-Mirrored Test Suite & Locked Package Topology:** Reorganized all `24` test files from flat chronological dumps into **7 architectural domains** mirroring `src/akshara/` 1-for-1 (`tests/{core,source,extraction,validation,compiler,proofing,governance}/`) plus shared `tests/conftest.py`, updated all moved test root lookups to `RepoPaths.from_root().root`, locked `src/akshara/` top-level orchestrators and subpackages in CI, and banned flat root `tests/test_*.py` or wave/stage/audit/temp grab-bag test filenames.
3. **Zero-Search Digitized-Book Discovery:** Split `CATALOG_STATUS.md` into dedicated **Digitized & Compiled Editions** (with Titles, Authors, Years, Collections, Tiers, Rubrics, and clickable `Web / EPUB / MD / TEI / Print / CSV / Dossier` links plus master/collection shelf links) vs. **Queued & Benchmark Registry**, and added `uv run akshara books [query]` (`--queued`, `--all`, `--json`) to locate any book and print its local output paths in one command.

**Rejected:** Keeping 24 chronological test files at `tests/` root; leaving superseded historical review briefs piled in active `reviews/`; burying 47 compiled editions alongside 32 uncompiled books in an unlinked slug table.

---

## D40 — Zero-Defect Corpus Compiler, `D37` Single-Human Provenance Unlock & Honest Table/Manifest Hygiene (2026-11-20)

Following our `D38` Corpus Evidence Gate audit across all 47 compiled editions (`15,356` extracted pages):

1. **Multi-Line Style Conservation (`core/tags.py`, `book_ast.py`, all 4 renderers):** Added `split_tagged_lines(tagged_text)` and applied it in `BookAST` assembly (`verse`, `epigraph`, `index_entry`) and across Web HTML, EPUB 3, TEI P5 XML, Print HTML, and Markdown renderers so emphasized/small-caps spans crossing newlines reopen cleanly on every line (`multiline_style_spans_crossing_newline`: `320 -> 0`) without mutating post-correction IR hashes.
2. **Honest Table Arithmetic & Taxonomy (`render_print_and_data.py`, `taxonomy.py`):** Removed the loose `_GRAND_TOTAL_ROW_RE` heuristic that falsely marked data rows starting with words like `"Total..."` as verified sums, excluded scan-confirmed `table_compositor_arithmetic_variant` tables from `arithmetic_verified=True`, and distinguished tables without printed totals (`tables:structured` — *"Structured (No Printed Totals)"*) from `tables:arithmetic` (`unjudged_tables_marked_verified`: `17 -> 0`; `books_with_zero_total_tables_badged_arithmetic`: `8 -> 0`). Added unchanged-HTML PDF skip to `render_print_html_and_optional_pdf` so clean recompiles skip redundant Chromium launches.
3. **Manifest Path Hygiene & Zero Book-Specific Compiler Literals (`library_staging.py`, `books/palas-of-bengal/chapter_map.json`, `book_ast.py`):** Scrubbed local `/home/...` paths from disk `edition_manifest.json` (`manifests_leaking_local_home_path`: `47 -> 0`), migrated `palas-of-bengal`'s Asiatic Society wrapper slicing out of `book_ast.py` into declarative `books/palas-of-bengal/chapter_map.json`, removed `_ASIATIC_SOCIETY_BACKMATTER_RE`, tightened CI to `book_specific_compiler_literal_count == 0` (`2 -> 0`), and enforced `C-01` `fail_closed` page conservation between section boundaries (`assert emitted_fail_pages == set(all_fail_pages)`).
4. **`D37` Single-Human Provenance Unlock (`proofing/corrections.py`, `validation/__init__.py`, `apparatus_and_integrity.py`, `reports.py`, `taxonomy.py`):** Enabled a single named, non-generic human reviewer (`GENERIC_HUMAN_HANDLES` rejected) with verified `source_page_sha256` + `page_text_sha256` to achieve `verified` and `source_certified`, cleared page-level `review` lockouts (`control_characters_removed`, ragged/unlabelled flags) on hash-matched human-verified pages, tracked optional two-person verification separately in `two_person_verified_page_count` (never faking 2-person credit on 1-person checks), and fixed `reports.py` reading `human_verified_pages`.

**Rejected:** Suppressing unjudged table badges via regex allowlists, mutating IR `tagged_text` in `prepare_post_correction_blocks` (which would break proof hashes), or allowing generic handles like `"community"` to sign off pages.


---

## D41 — External Output Standards: TEI P5 RelaxNG, W3C EPUB 3 Accessibility 1.1, Print Endnote Links & Markdown Footnote Conservation (2026-11-20)

**Context:** Under `D38` Gate E3, internal validators (`validate-edition`) are necessary but insufficient without upstream schema and standards verification across all 47 compiled editions (`15,356` extracted pages). Baseline auditing on `97934f1` found `43/47` TEI XML books failing official `tei_all.rng` (`5,455` mid-div `<head>` violations, `18` mid-div `<epigraph>` violations, `527` invalid `<div type="apparatus">` containers, `1,040` non-standard `<row role>` values, and `15,411` dangling `edRef="#scan-leaf-N"` pointers), `194` distinct `BookAST` table/caption footnote callouts (`304` occurrences) + `35` Hugo margin-note callouts dropped in Markdown, `10,977` unlinked Print HTML endnotes, hardcoded dark-mode-breaking `#181614` / `#F6EFEF` colors and `59.00 MB` EPUB payloads (`periplus` `15.86 MB`), and `47/47` Web Reader books emitting dead `data-fallback-scan` attributes when `scans_bundled == 0`. Independent cross-model adversarial review (`Gemini 4 Neon High` + `Claude Opus 5.5 High`) verified the fixes and caught 6 subtle edge cases before merge (vendoring/wiring `tei_all.rng` into `validate-edition` & CI, preserving short-side/aspect legibility on vertical & panoramic colophon/diagram plates, Hugo `web/hugo/*.md` parity, CommonMark §6.2 punctuation-flanking & outer-emphasis collisions, EPUB `bodymatter` skipping `preface`/`introduction`, and corporate `file-as` names).

**Decided:**
1. **TEI P5 RelaxNG Compliance & CI Wiring (`compiler/render_tei.py`, `schemas/tei_all.rng`, `validation/compiled_edition.py`, `cli.py`, `.github/workflows/verify.yml`):** Partition `<text>` into reading-order-preserving `<front>`, `<body>`, `<back>` (prefix/suffix only, keeping inter-chapter appendices and composite volume frontmatter in exact leaf sequence); open a nested `<div type="subsection" n="h{lvl}">` stack (`5,455 -> 0` `divTop` errors); emit mid-div epigraphs via `<cit type="epigraph"><quote>` (`18 -> 0`); replace `<div type="apparatus">` with `<div type="notes"><list type="footnotes"><item><note .../></item></list></div>` marking orphan notes `type="unlinked"` (`527 -> 0`); normalize `<row role="data|label">` moving `"total"`/`"subtotal"`/`"subheader"` to `@rend` (`1,040 -> 0`); emit direct Internet Archive `facs` URIs (or `<facsimile><surface xml:id="scan-leaf-N"/>` when local) (`15,411 -> 0` dangling refs); add `<encodingDesc><editorialDecl>`; and vendor `schemas/tei_all.rng` wired directly into `akshara validate-edition` + GitHub Actions CI (`47/47` valid, `0` errors).
2. **W3C EPUB 3.3 & Accessibility 1.1 (`compiler/render_epub.py`):** Added `dcterms:conformsTo`, `source-of=pagination`, `schema:accessMode*`, `accessibilityFeature` (`structuralNavigation`, `tableOfContents`, `pageNavigation`, `pageBreakMarkers`, `alternativeText`), `accessibilityHazard`, `accessibilitySummary`, rich Dublin Core (`dc:source`, `dc:rights`, `dc:date`, `dc:subject`, corporate-safe `file-as`), spine-only `<nav epub:type="landmarks">` (`bodymatter` skipping `frontmatter`/`preface`/`introduction`), DPUB-ARIA roles (`doc-noteref`, `doc-footnote`, `doc-backlink`, `doc-cover` on `<img>`, `doc-chapter`/`doc-preface`/`doc-introduction`/`doc-appendix`/`doc-index`), dark-mode-safe `EPUB_CSS` (`currentColor`/alpha borders, `.verse`/`.toc-line`/`.imprint`), and aspect/short-side-aware plate transcoding (`1000 px / q68` standard plates vs `1600–2200 px / q74` with `320 px` short-side floor on maps, plans, diagrams, inscriptions, colophons, and `>= 1.8:1` strips; `59.00 MB -> 46.00 MB` total, `periplus` `15.86 MB -> 7.60 MB`). Validated `47/47` books with official W3C `epubcheck` v5.1.0 (`0` FATAL, `0` ERROR, `0` WARNING).
3. **Markdown/Hugo Footnote Conservation, CommonMark Flanking, Print Endnote Links & Size-Budget Split (`compiler/render_print_and_data.py`, `compiler/render_datasets.py`, `core/tags.py`, `compiler/render_web.py`, `validation/tables.py`, `validation/corpus_replay.py`):** Preserved cell/header/caption/figure/margin `tagged_text` across both `markdown/*.md` and `web/hugo/*.md` (`11,102/11,102` callout occurrences conserved, `markdown_dropped_ast_note_callouts`: `0`), trimmed `.isspace()` edges uniformly across style spans with CommonMark §6.2 `<em>`/`<strong>` fallback (`27 -> 0` flanking failures) + outer `_..._` margin/epigraph wrappers (`1,340 -> 0` margin collisions) + `N\. ` paragraph escaping, added bidirectional `#ref-...` <-> `#fn-...` + `#page-N` `[p. folio]` links across all `10,977` Print HTML/PDF endnotes (`print_unlinked_endnotes`: `0`), gated Web `data-fallback-scan` on bundled local scans (`47 -> 0`), and extracted `render_datasets.py` (`files_over_budget_count == 9`).

**Rejected:** Grouping TEI `<front>`/`<back>` non-contiguously by section `kind` (would scramble chapter-end appendices in `early-history-of-india-1924` and composite treatises in `rammohun-1832`); naive `max(img.size) <= 1000` capping on vertical/panoramic manuscript colophons (`palas-of-bengal` `fig-032`/`fig-033`); leaving `tei_all.rng` solely in gitignored `workspace/tools/` where CI would skip it.


---

## D42 — Upstream `BlockIR`/`BookAST` Entity & Pseudo-Tag Hygiene, Two-Column Split-Footnote Assembly & `$0` `akshara review-sheets` (2026-11-20)

**Context:** Cross-model adversarial auditing of `D41` (`9bc9881`) surfaced two pre-existing upstream `BlockIR`/`BookAST` fidelity leaks that properly belong in core normalization and `BookAST` assembly (`AGENTS.md` Rules 3 & 4) rather than format-specific renderer patches, alongside the queued `$0.00` visual contact-sheet tool from the `2026-11-20` handover roadmap (§3.4 items 5–6):
1. `617` combined HTML character-entity & non-canonical VLM pseudo-tag leaks across `BookAST` (`462` literal entities such as `&amp;`, `&#x1e9b;`, `&#803;`, `&#x0101;`, `&uuml;`, `&frac12;`, `&cogon;` across 18 books, plus `420+` raw `<math>`, `<mfrac>`, `<formula>\frac{...}</formula>`, `<frac>`, `<fraction>`, `<tfrac>`, `<font>`, `<s-sup>`, `<overline>`, `<u>`, and CSS-attributed `<sub style="display:none">` tags leaking visibly into Web HTML, EPUB 3, TEI XML, Print PDF, Markdown, and CSVs).
2. `22` scrambled or detached 2-column footnotes (`18` horizontal Y-zigzag 2-column footnote pages where right-column continuations preceded left-column notes — splicing e.g. `p. 227`, `p. 240`, `p. 244`, `p. 284`, `p. 320`, `p. 437`, `p. 531` into the wrong footnote and leaving `p. 55` & `p. 77` unlinked — plus `5` post-table/prose 2-column continuation fragments misclassified as standalone `Note`s on `pp. 296, 336, 383, 450` because `re.IGNORECASE` turned `see\s+[A-Z]` into a match on `"See also..."`, `\bmeans\b.*ed\.` matched `"which means ‘nanda-rahit’ ... (ed. ...)"`, and `prev_non_fn_type_by_page` stayed `"table_row"` across intervening numbered footnotes), while `32/37` `"Note"` entries (`etheridge-1868`, `famines`, `naoroji`, `from-akbar-to-aurangzeb`) were confirmed on IR inspection to be genuine standalone post-table `Note.—` / `N.B.—` remarks that must NOT be merged.
3. Solo-operator step-6 scan triage lacked a `$0.00` command to build numbered 400-DPI crop contact sheets across open hotspots, `rare_character` outliers (`vol-01` `Jahāngġr’s`/`qabġl`), and flagged-table `witness_numeric_diffs` (`4,158` raw diffs on disk -> `73` unconfirmed inside flagged tables, `57×` reduction). Independent cross-model adversarial review (`Claude Opus 5.5 High` + `Gemini 4 Neon High`) caught 7 subtle bugs before merge (mid-page `continues_from_prev=True` footnotes hijacked onto `pnum - 1`, unclosed CSS-attributed `<sub style=...>`/`<sup align=...>` spans & 3-tag `<tfrac>` chains, `review-sheets` `table_row` needing `op: "set_cells"`, post-`gc` sideways broadside crop orientation across mixed coordinate frames, `_highlight_snippet_html` `<unclear>` & text-node-only highlighting, post-NFC `StyleSpan` offset alignment + multi-pass entity/URL spans + `<(?=[a-zA-Z/!?])` escaping, and unchanged `*.print.html` mtime preservation), all resolved and regression-tested.

**Decided:**
1. **Upstream HTML Character-Reference & VLM Pseudo-Tag Canonicalization (`core/hashes.py`, `core/tags.py`, `proofing/corrections.py`, `validation/compiled_edition.py`, `validation/corpus_replay.py`):** Decode valid HTML character references to convergence in `nfc_text()` (recomputing URL spans per pass and refusing control/PUA/`U+FFFD` codepoints), defer `&lt;`/`&gt;` until after `_TAG_TOKEN_RE` tag splitting in `parse_tagged_text()` (escaping `<(?=[a-zA-Z/!?])` in `serialize_tagged_text()` and `render_tagged_to_markdown()` for 100% 2-pass idempotency and Markdown HTML safety), and map `StyleSpan` offsets onto post-NFC `plain_text`; canonicalize `<math><mfrac>`, `<formula>\frac`, `<frac>`, `<fraction>`, strict 2-part proper `<tfrac>`/`<mfrac>` (failing ambiguous multi-tag chains closed to `<unclear>`), `<s-sup>`/`<s-sub>`, `</?font>`, `<sub style="display:none">`, balanced `<sup/sub ...>` (dropping unclosed CSS-attributed openings), `<overline>`, `<u>`, and `<del>` into Akshara's 6-tag grammar; harden `_locate_target_block_index` (`>= 12`-char unambiguous fuzzy fallback, `C-10`); record scan-verified corrections (`eic-first-letter-book-1600-1619` 11 Record-Type blocks, `vol-01` `Jahāngīr’s` p. 76, `qabīl` p. 366 & `2 1⁄2 pp.` p. 268, `vol-05` `57 5⁄12` p. 206, `vol-10` `2½ vals` p. 81, `rammohun-1832` `43 8⁄10` p. 139 & `43 23⁄100`/`2 15⁄100` p. 140, `naoroji-1887` `1 3⁄16`/`1 3⁄16`/`1 1⁄16` p. 252, `famines` `&amp;` -> `&`) and refresh `14` `machine_reread` `page_text_sha256` hashes; and wire `count_ast_leaked_entities_and_pseudo_tags` (`617 -> 0`) into both `validate-edition` and `akshara benchmark --corpus`.
2. **Column-Major 2-Column Footnote Ordering & Mid-Sentence Continuation Joins (`validation/apparatus_and_integrity.py`, `compiler/book_ast.py`, `proofing/corrections.py`, `validation/rare_characters.py`):** Added `order_two_column_page_footnotes` (reordering footnotes across a `>= 16`-unit clean vertical gutter strictly when column-major order preserves monotonic footnote labels and resolves an unlabelled right-column continuation or inverted label sequence — repairing all `18` 2-column zigzag pages with `0` false positives on horizontal short-note grids, and guarding `continues_from_prev` with `pnum not in last_fn_on_page` so mid-page/right-column continuations never splice onto `pnum - 1`), tightened `is_unnumbered_bibliographic_note` (`See (?!also|ante...)` case-sensitive capital + `^[A-Z]{1,4}\.?\s+means\b`), joined mid-sentence and hyphenated (`merge_hyphenated_tagged_pair`) same-page footnote continuations (`unlinked_ast_footnotes`: `29 -> 27`, `total_ast_footnotes`: `10,977 -> 10,970` while preserving all `32` genuine standalone `Note.—` / `N.B.—` remarks), checked `fn-backref` parity in `print_unlinked_endnotes`, preserved unchanged `*.print.html` mtimes (`47/47` `*.pdf` mtimes fresh), and stripped `<sup>` footnote callouts (preserving multi-letter marked ordinals like `1<sup>ère</sup>`) in `validate_rare_characters`.
3. **`$0` Visual Contact Sheets (`proofing/review_sheets.py`, `source/sideways_table.py`, `source/pdf_ingest.py`, `cli.py`):** Added `akshara review-sheets <book_id>` (`--dpi 400`, `--no-crops`, `--pdf`) generating `workspace/builds/review_sheets/<book_id>/<run_id>/index.html` + `review_sheet.json` + single-open PyMuPDF 400-DPI WebP crops (`infer_page_crop_plan` ink-in-bbox + X-progression solver handling sideways broadsides even post-`gc`) across open hotspots (`895`), unconfirmed `rare_character` outliers (`385`), and `witness_numeric_diffs` restricted strictly to flagged tables (`4,158 -> 73` corpus-wide, `57×` noise reduction), with text-node-safe `<unclear>`/focus highlighting and 1-click timestamped `scan_checks` (`D30`) + `correction-v2` (`set_text` / `set_cells`) JSON export.

**Rejected:** Unescaping HTML entities inside downstream format renderers (violates `AGENTS.md` Rule 3); blindly merging all `37` `"Note"`-labelled footnotes (would destroy `32` genuine post-table `Note.—` / `N.B.—` remarks); weakening `PALEOGRAPHIC_RECORD_TYPE_LATIN` to silence `eic`'s `U+1E9B`/`U+0305` entity slips instead of checking the 500-PPI scans; dumping all `4,158` unflagged OCR witness numeric diffs onto human review sheets.


---

## D43 — Lossless `human_pages` Proofing Cutover, Headless Shard Exporter & `D37` Worker Runtime Suite (2026-11-20)

**Context:** Under Stage 4b.1 (`2026-11-20` handover §3.5), `akshara_proofing`'s initial `page_text_codec.py` serialized compiled `BookAST` shards instead of post-correction `BlockIR`, dropping `[@block_id]` markers, 2D table `colspan`/`rowspan`/`table_role`, and `page_text_sha256` parity; `seed_from_pipeline.py` used 1-based `${pnum}` Internet Archive IIIF URLs (off by one), seeded only a partial subset, and wiped local SQLite state on re-seed; `src/engine.ts` still enforced 45s dwell, 60-page/day caps, and mandatory two-person `verifier !== author` locks against `D37`; `/api/export` stalled after 1,000 events (`WHERE exported_at IS NULL` on a read-only `GET`); and Cloudflare Workers Static Assets served `/index.html` without `public/_headers` edge CSP.

**Decided:**
1. **Lossless Block-Anchored Codec & `books/<id>/human_pages/pNNNN.json` (`src/akshara/proofing/human_pages.py`, `schemas/human_page.schema.json`, `proofing/corrections.py`):** Replaced lossy plain-text diffing with lossless `blocks_to_dp_text` <-> `dp_text_to_blocks` (`[@block_id ...]`, sidenotes, footnotes, verse stanza breaks, `{colspan=N,rowspan=M}` 2D table cells, pipe/newline escapes, and `[** note]` extraction), proven at **100.000% zero-edit `compute_page_text_sha256` & block identity across all `15,681` leaves (`47` books)**. When `source_page_sha256` matches, `prepare_post_correction_blocks` loads `books/<id>/human_pages/pNNNN.json` directly (superseding machine `corrections/` and line-wrap heuristics on human-owned pages so re-extractions never overwrite human text or raise false `unmatched` errors; `akshara_proofing` Decision #9).
2. **Headless `export_proofing_shards()`, `akshara signoff-page` & `akshara intake-proofs` (`src/akshara/proofing/proofing_shards.py`, `cli.py`, `maintenance.py`):** Extracted headless `export_proofing_shards()` seeded directly from `prepare_post_correction_blocks` (exact `.originals.report.json` camera-leaf IIIF v3 URLs `/image/iiif/3/...` + `0`-based `n{pnum - 1}` thumbnails, zero `/home/` leaks, `machine_reread` kept strictly at `state = "machine"`), added local `akshara signoff-page` (`channel = "local_signoff"`) and `akshara intake-proofs` (`channel = "proofing_export"`, fail-closed on `source_page_sha256` and requiring matching `page_text_sha256` before inheriting `p1_reviewer`), and kept `proofing_site.py` intact until end-to-end live preview verification completes in Stage 4b.2.
3. **`akshara_proofing` `D37` State Machine, Cursor Export, Edge CSP & Real `workerd` Vitest Suite (`../akshara_proofing/`):** Added single-step `POST /api/save-and-verify` (`0s` dwell and uncapped daily sign-offs for `maintainer`, 1-person vs 2-person `verification_level`, empty-`dp_text` plate leaf & trailing-space `"| \n"` table preservation, untrusted overwrite & `POST /api/problem` demotion blocks on `verified` pages, optimistic `AND current_version = ?` + `db.batch`), `Origin`/`Sec-Fetch-Site` CSRF guards on all `POST`s, duplicate + per-visitor (`10/day`) + global (`250/day`) anonymous flag caps, cursor-paginated `GET /api/export?after_event_id=N&limit=1000&include_pages=0|1`, `useOpenSeadragon: true` default, `public/_headers` Static Assets edge CSP, non-destructive incremental seeding of all `47` books (`15,681` leaves), and a 9-test Vitest + Wrangler `createTestHarness` (`Miniflare` / `workerd` + D1 + `ASSETS`) runtime suite.

**Rejected:** Deleting `proofing_site.py` before live end-to-end preview verification; relying on fuzzy `anchor_text` patches for full-page human transcripts across re-extractions; counting 1-person edited `save-and-verify` saves as 2-person verification.


---

## D44 — Stage 4b.2 Live `akshara_proofing` Cutover & Retirement of `proofing_site.py` + `workers/pr_relay/` (2026-11-20)

**Context:** Following `D43` (Stage 4b.1), Cloudflare D1 (`akshara_proofing_db`, `90de823a-f155-4d0a-bf66-8f53fc959a96`) and the `akshara-proofing` Worker (`https://akshara-proofing.r-bhuvanesh2007.workers.dev`) were provisioned and seeded with all `47` compiled books (`15,681` leaves, `15,858` static assets). Live edge testing uncovered three production-only constraints invisible in offline simulation: (1) Cloudflare D1 enforces a `100 KB` per-statement SQL limit (`SQLITE_TOOBIG`, fixed by capping multi-row `INSERT` chunks at `60 KB` across `14 MB` import files in `--remote-d1`), (2) Buchanan Vol. III's p. 11 foldout broadside reaches `35,818` bytes (`MAX_PAGE_BYTES` raised `20 KB -> 64 KB`), and (3) `iiif.archive.org` cold JP2 extraction times out (`>40s`), whereas Internet Archive's `BookReader` `n{pnum - 1}_w2400.jpg` camera scans stream in `<1s` across all `47` books (`ImageTileSource` + `drawer: "html"` in OpenSeadragon, with a `6s`-guarded `IIIF Tiles` toggle). All 8 live end-to-end gates (edge CSP, `47`-book catalog, `403` CSRF, `HttpOnly; SameSite=Strict; Secure` maintainer invite, 3-archetype `2400px` scan + `D37` `save-and-verify` across prose / 2D table / trailing-space Scribe3 table, `/api/export` -> `akshara intake-proofs` -> `BookAST` + Decision `#9` survival, and pristine D1 reset) passed on the live Worker.

**Decided:**
1. **Repoint Web Reader & Collection Portals (`compiler/render_web.py`, `compiler/collection_portal.py`, `compiler/library_staging.py`):** Point `DEFAULT_PROOFING_APP_URL` (`AKSHARA_PROOFING_URL` overridable) to `https://akshara-proofing.r-bhuvanesh2007.workers.dev` (`/#book/<book_id>` on book landing & portals, `/#desk/<book_id>/<page>` on chapter headers & `[p. N]` scan drawers), and stop staging per-book `proofing/` folders in `stage_public_library_bundle`.
2. **Retire Superseded `proofing_site.py` & `workers/pr_relay/` (`-2,580` LOC, `files_over_budget_count`: `9 -> 8`):** Delete `src/akshara/proofing/proofing_site.py` (`2,385` LOC), `workers/pr_relay/`, and the `akshara proof-site` subcommand in accordance with `D38` One-In, One-Out hygiene (`export-proofing-shards` serves headless shard generation).

**Rejected:** Keeping two parallel proofing frontends (`proofing_site.py` + `akshara_proofing`) or leaving a GitHub-write PAT relay (`workers/pr_relay/`) alongside the zero-GitHub-privilege D1 cursor-export architecture.


---

## D45 — Stage 4b.3 Publishing Unification & Stage 0 Site Cleanup (2026-11-20)

**Context:** Prior to Slice 7, `akshara_site_v2/scripts/sync_from_pipeline.py` (`1,488` LOC) and `scripts/generate_covers.py` (`740` LOC) duplicated Hugo chapter rendering, margin-note/folio/footnote assembly, 8-archetype SVG/WebP/PNG cover generation, and EPUB cover injection outside `akshara_new`. Meanwhile, `akshara_new/src/akshara/compiler/render_web.py` emitted broken `../https://...` links on `missing_page_banner`, `akshara_site_v2` carried uncommitted Nov-19 redesign edits behind Stage 0 copyright fixes in `origin/main` (`c8292a0`), and `akshara_library/scripts/publish_github_releases.py` hardcoded local `/home/` paths.

**Decided:**
1. **Unify Covers & EPUB Rasterization (`core/config.py`, `compiler/book_ast.py`, `compiler/covers.py`, `compiler/render_epub.py`):** Add optional `cover_archetype` on `BookConfig` and `BookAST` metadata; move all 8 contextual cover archetypes and D38-compliant generic cue resolver into `compiler/covers.py` (`787` LOC) producing SVG + WebP (`800×1200`) + PNG (`1000×1500`); delegate `render_epub.py`'s SVG-to-PNG rasterization to `covers.rasterize_cover_svg_to_png`.
2. **Unify Hugo Export & Validation (`compiler/render_hugo.py`, `compiler/render_web.py`, `compiler/library_staging.py`, `validation/compiled_edition.py`, `validation/corpus_replay.py`):** Consolidate Hugo `_index.md`, `chapters/*.md` (margin notes, `[p. N]` folio triggers, `data-fn-target` footnotes, `.table-toolbar` CSV links, cross-chapter index links, `https://akshara-proofing.r-bhuvanesh2007.workers.dev` desk links), `hugo_manifest.json`, and local path scrubbing into `compiler/render_hugo.py` (`937` LOC); fix `render_web.py`'s `missing_page_banner` href and delegate `render_hugo=True/False`; validate `web/hugo/` frontmatter, HTML IDs, paths, and footnote callout conservation in `validate_compiled_edition` & `corpus_replay`.
3. **Shrink Publisher Sync & Clean Site/Library (`../akshara_site_v2/`, `../akshara_library/`):** Reconcile `akshara_site_v2` losslessly onto `origin/main` (`c8292a0`), apply Stage 0 copyright removals, wire live Proofing Studio links and Archive.org CSP `img-src`, delete `scripts/generate_covers.py`, shrink `scripts/sync_from_pipeline.py` to a thin asset/Hugo copier (`675` LOC, `-1,553` LOC net), scrub `/home/` paths in `akshara_library`, and sync all `47` compiled editions (`15,681` pages, `1,004` tables, `75,365` tidy observations; `47/47` strict `validate-edition` + RelaxNG + EPUBCheck + Hugo `--gc --minify` pass).

**Rejected:** Keeping separate cover and Hugo chapter compilers inside the publishing repo or importing `akshara_new` HTML internals from ad-hoc sync scripts.

---

## D46 — Retire `gemini-3.6-flash` Rescues; Upgrade Rescue Chain to `gemini-4-neon` -> `gemini-3.8-flash` (2026-11-21)

**Context:** Across all `19,409` extracted corpus pages in `51` compiled runs (`0` `fail_closed` pages), `72` pages (`0.37%`) had fallen back to legacy `gemini-3.6-flash` (`43` from `gemini-3.8-flash`, `29` from `gemini-4-hydrogen`), including `27` Index pages in *Imperial Gazetteer Vol. II* where Hydrogen hit Gemini's `RECITATION` filter, `2` pages in *Vol. IV*, and `2` pages in *Buchanan Vol. III* (`pp. 13, 121`) where the downgrade introduced fraction/cell slips repaired in `corrections/canonical.json`. `gemini-3.6-flash` remained configured in `collections/*.toml`, `extraction/pipeline.py`, and `maintenance.py` from pre-Neon days with a stale `$0.50/$3.00` comment — even though `config/pricing.json` bills `gemini-3.6-flash` and `gemini-3.8-flash` at the exact same `$0.75/$3.75` per 1M tokens.

**Decided:**
1. **Upgrade-first deduplicated fallback chain (`collections/*.toml`, `extraction/pipeline.py`, `maintenance.py`):** Replace `secondary_fallback_model = "gemini-3.6-flash"` with `secondary_fallback_model = "gemini-4-neon"` (#1 overall on 54-page `exam-v1` per `D36`: `0.38%` char, `3.91%` diacritics, `10.05%` markup, `3.29%` table cells) and add `tertiary_fallback_model = "gemini-3.8-flash"` (cross-generation escape hatch when Gemini 4 `RECITATION` blocks both Hydrogen and Neon, or when `primary_model = "gemini-4-neon"`). Both tiers use `thinking_level = "low"`, skip duplicate models (fixing the pre-existing Step A4 duplicate split bug when secondary matched primary), and skip 2-band splits on `AUTH`/`PROVIDER_UNAVAILABLE`/`RATE_LIMITED`/`TIMEOUT` errors so transient outages advance immediately.
2. **Preserve historical provenance (`config/pricing.json`, `compiler/taxonomy.py`):** Keep `gemini-3.6-flash` in `config/pricing.json` and `_MODEL_DISPLAY_NAMES` (adding `gemini-4-neon`: `"Gemini 4 Neon"`) so historical editions report accurate extraction cost and model labels. Do not re-extract already-verified pages in published runs.

**Rejected:** Enabling `claude-haiku-5-5` or `claude-sonnet-5-5` as default text rescuers (`D27`/`E9` measured `15.7%` and `8.22%` special-character error rates, `43.1%`/`26.8%` table-cell errors, and silent row omissions vs Gemini); keeping `gemini-3.6-flash` in active configs despite identical pricing to `gemini-3.8-flash`; spending API budget re-extracting already-verified canonical pages.

---

## D47 — Output-First Corpus Audit Remediation: Table Structure, Layout Geometry, Margin/Index Containment & Phonotactic Orthography Guards (2026-11-22)

**Context:** An output-first, scan-vs-output audit across all `51` compiled editions (`17,724` extracted pages, `1,241` AST tables, `11,622` AST footnotes) uncovered systemic cross-format compiler, validator, and post-correction assembly defects invisible to per-book rubric/validator gates: Markdown CommonMark lazy blockquotes swallowing body prose after margin/locus callouts, body `subheader` dividers (`Food :`) swallowed into `<thead>` above unaligned `£ s. d.` headers, omitted multi-row header `colspan`/`rowspan` trees, `20+`-column broadside tables clipped on 6×9" portrait or 11" pages, British raised-middot decimals (`·`) & high-denominator fractions (`<= 1000`) failing scalar parsing/Tidy CSV extraction (`3,516` valid cells across `11` books), horizontally/stacked `table_collapsed_rows` erroneously receiving `arithmetic_verified = true`, portrait maps forced onto `.wide-plate`, uncaptioned figures duplicating `alt_text` into captions, split `<span class="folio-turn|folio-trigger">` / `:` / `<br>` Index links and `FOLIOS` leaf kickers on Web chapter banners, digitless TOC/Index headings (`PAGE`/`CHAP.`), non-`locus` shoulder glosses (`Chinese`/`First`/`Plutarch`), prose/index continuations across plate/blank leaves and `;`/`:` seams, spaced `word- fragment` line wraps (`139` corpus sites), and CSX/OCR lookalikes (`ġ`, `ħ`, `Ő`, and consonant-flanked `Ġ`).

**Decided:**
1. **Shared 2D Table Header Alignment, Collapsed-Row Guard & Colonial Number Parsing (`validation/tables.py`, `compiler/book_ast.py`, `compiler/render_datasets.py`, `rubric.py`):** Extract shared `align_header_cells_sequence` (`1–2` col implicit blank left stubs, uniform `k >= 2` colspans for `>= 3` header cells gated on wider subheaders, unannotated `H0` `rowspan=2` without double-spanning pre-existing rowspans); route single-cell/stub-only `subheader` dividers into `<tbody>`; raise `parse_colonial_number` fraction cap to `<= 1000`, support raised middot decimals (`25·6`) & leading signs; add `table_collapsed_rows` horizontal/jammed/stacked detector (`12/12` true positives across `51` books, `0` false positives, suppressing false `arithmetic_verified = true` on `11` collapsed tables: `315 -> 304`).
2. **Cross-Format Containment, Broadside Print Layout & `BookAST` Stitching (`compiler/book_ast.py`, `compiler/render_print_and_data.py`, `compiler/render_hugo.py`, `compiler/render_web.py`, `schemas/book_ast.schema.json`, `validation/compiled_edition.py`):** Separate Markdown margin/locus blockquotes with blank lines (enforced in `validate_compiled_edition`); add `@page broadside-ledger` (`14in × 8.5in`, `4.8pt`) for `>= 20`-col tables; remove `"map"` `.wide-plate` override and leave `.verse`/`.epigraph`/`.toc-line` left-aligned; stop copying `alt_text` into uncaptioned figure captions; emit `printed_end_folio` and label Web kickers `PP.`/`P.` instead of `FOLIOS`; fix `linkify_index_folios_html` token splitting across `<span class="folio-turn|folio-trigger">` spans plus `:`/`<br>` continuations; tighten `_MARGIN_LOCUS_RE` while keeping codicological `[0-9]+[abrv]?` (`f. 42b`); suppress digitless TOC/Index `PAGE`/`CHAP.` furniture headings; stitch `index_entry` continuations across columns/pages and bridge paragraphs across `<= 2` plate/blank leaves, `;`/`:`, and same-page margin seams with inline tag coalescing and algebraic equation guard.
3. **Phonotactic `Ġ` Guard, Attested `word- fragment` Wraps & Corpus Evidence Replay (`validation/scripts_and_orthography.py`, `extraction/pipeline.py`, `extraction/line_wraps.py`, `validation/corpus_replay.py`):** Flag `ġ`/`ħ`/`Ő` unconditionally as CSX/OCR lookalikes (`52/52` true slips across `51` books; `Kőrös` & `ꝑticular` preserved), keep Indo-Persian `Ġ` (`Ġāzī-ud-dīn`) legal while flagging consonant-flanked `C + Ġ + (C|#)` (`JAHĀNGĠRPUR`, `SIVĀJĠ'S`); resolve strictly corpus-attested `word- fragment` wraps (`137` joins + `2` compound closes, `0` false positives, `0` stale human-proofed pages); track all `5` new corpus metrics at `0` in `corpus_replay.py`. Verified offline (`$0.00` spend) across `./verify` (offline pytest + ruff + exam guard + uv audit, `files_over_budget_count = 8`), `akshara validate-edition --all --strict-shelf` (`51/51`, RelaxNG + EPUBCheck `0` errors), `akshara benchmark --corpus --diff-snapshot` (`ok: true`), `akshara doctor` (`ok=true`), and visual Print PDF inspection (`madras3`, `faridpur`, `etheridge`, `smith`, `efi1`, `palas`).

**Rejected:** Book-specific regexes or hardcoded `book_id` rules (`0` in Zone A / corpus replay); forcing ranges or jammed multi-number cells (`5·0 to 5·3`) into scalar `value_numeric`; globally banning `Ġ` (`U+0120`) at the cost of breaking Indo-Persian *ghayn* transliteration.

---

## D48 — Post-`D47` Re-Audit Remediation: Plate-Apparatus Deferral, Margin-Seam & Era-Date Guards, Apparatus Referential Integrity & `<thead>` Rowspan Clamping (2026-11-22)

**Context:** An independent output-first, scan-vs-output re-audit of `6dd2e90` (`D47`) across all `51` compiled editions (`17,724` extracted pages, `177,672` IR blocks) verified `11/15` `D47` classes completely resolved with zero side effects, while uncovering three regressions introduced by `D47` and three residual deterministic compiler/validator gaps:
1. **Cross-plate bridging hijacks (`17` corrupted paragraphs across `6` books):** Illustrated plate leaves carrying short body-typed engraver credits (`Warner sc.`, `C. Picart Sc.`), plate/page locators (`PLATE XXII.`, `Vol. I. p. 74.`, `P. 248`), or parenthetical cross-refs/credits (`(See page xi)`, `(RUMMINDĒĪ PILLAR AND TEMPLE)`, `(Photograph by ...)`) failed `all(type in {"illustration", "caption"})`, severing the pre-plate open sentence (`early-history` p. 144 `"Although"`) and splicing the post-plate continuation prose onto the plate credit (`"(See page xi) [p. 115] this disquieting..."`), while completed parenthesized dockets (`(Copy. ½ p. Received November 18.)`) bridged across intervening leaves when `next_blk.continues_from_prev` was set.
2. **Same-page margin-seam false merges (`23` paragraphs across `6` books):** Stripping `:;` from the `attached_margins` branch without requiring lowercase continuation fused colon/dash lead-ins (`:—`, `:`, `&c:`), tab-aligned signatory lines, and parenthesized sentence stops (`(Manual, II, 122.)`) with separate capitalized/indented paragraphs, extracts, and 17th-century royal charters.
3. **Index historical era-date false links (`30` links across `3` books):** `linkify_index_folios_html` linked numbers inside `B.C.`/`A.D.` dates (`Asoka (269–232 b.c.)`, `(B.C. 326-325)`, `(A.D. 50–350)`) when `<span class="sc">b. c.</span>` split HTML text segments.
4. **Apparatus referential mislinks, packed multi-row `table_row` loss, `<thead>` rowspan spills & residual wraps/glitches:** `43` stale or off-by-one `continuation_decisions` `note_links` mapped markers (`6`, `1`, `†`) to footnotes with conflicting printed `note_label`s (`5`, `3`, `2`, `*`); compound superscripts (`<sup>1,2</sup>`), `illustration` seal callouts (`locus sigillo.<sup>1</sup>`), dropped repeated continuation table headers (`Division<sup>1</sup>.`), refuted single-page `continues_from_prev` guesses on pages with a sole unclaimed callout (`Gazetteer Vol. II` p. 114), and post-table `Compiled from ...` source notes left `9` resolvable footnotes unlinked; `guide-to-india-office-records-1919` p. 22 packed `20` pipe-separated rows into one `table_row` whose `cells` held only row 1; `align_header_cells_sequence` checked only `working[h_idx + 1]` (`5 -> 5 -> 15` stacked equal-width super-headers missed on `Etheridge tbl-031`), `5` `<thead>` cells across `2` tables overflowed `rowspan` into `<tbody>`, and `table`-adjacent `margin_notes` (`Gazetteer Vol. IV` p. 196 `Civil suits.`) lacked `table_row` carrier mapping; `11` multi-hyphen/dominant-compound spaced wraps (`North-wes- tern`, `sawanih- nigar`), `verse` line wraps (`under-\nstanding`), and `8` mid-word digit/symbol OCR glitches (`str%1ta`, `Go4t`, `R1ja`, `Y0e`) went unflagged/unresolved.

**Decided:**
1. **Plate-Apparatus Deferral & Punctuation-Aware Prose Stitching (`compiler/book_ast.py`):** Define `_is_plate_apparatus_block` and `_is_plate_only_leaf` so short engraver credits, plate/volume locators, and parenthetical plate notes on illustrated leaves attach to `<figure>` captions and defer across open pre-plate sentences (`17 -> 0` hijacks; `13` severed pre-plate sentences recovered while preserving all `17` genuine cross-plate bridges); strip trailing closing `[\)\]\"'”’\}]+` before checking `.!?` in `_ends_sentence_stop`; require `_ends_incomplete_prose` whenever bridging across intervening leaves (`open_end < pnum - 1`); and gate uppercase `same_page_margin_join` against terminal stops, `:;—–`, `&c`, `\t` signatory lines, and numbered `(1)`/`1.` items (`23 -> 0` false merges).
2. **Apparatus Referential Integrity, Packed-Row Expansion, Table Margins & `<thead>` Rowspan Clamping (`compiler/book_ast.py`, `core/tags.py`, `validation/apparatus_and_integrity.py`, `extraction/normalize.py`, `validation/tables.py`, all 5 renderers, `validation/compiled_edition.py`, `validation/corpus_replay.py`):** Require `cont_map` `note_links` overrides to match the target footnote's assembled `label`/`match_labels` (unless `Unmarked`/`Note`, eliminating all `43` mislinks); support comma-separated `<sup>1,2</sup>` callouts and `illustration` callouts; deduplicate or attach footnotes from dropped repeated table continuation headers; allow `inferred_single_labels` to claim a page's sole unlabelled footnote when `cont_map` has `footnote_continuations == []`, the previous page's footnote ended at a sentence stop, and the page has a single unclaimed callout (`unlinked_ast_footnotes`: `30 -> 21`); expand non-duplicated multi-line pipe `table_row` blocks (`ast_tables`: `1,241 -> 1,242`, promoting `guide-to-india-office-records-1919` to `machine_checked`); look ahead across consecutive headers in `align_header_cells_sequence`, clamp `<thead>` `rowspan`s (`ast_thead_rowspan_overflows`: `5 -> 0`, enforced in `validate_compiled_edition` & `corpus_replay`), span 1-cell `tbody` `subheader`s, left-pad 1-cell numeric `total`s, and map/render `table` `margin_notes` across Web, Hugo, EPUB 3, Print HTML/PDF, Markdown (plus `list_item` margin blank lines), and TEI XML.
3. **Index Era-Date Guard, Multi-Hyphen/Verse Wraps & Mid-Word OCR Glitch Detector (`compiler/render_hugo.py`, `extraction/line_wraps.py`, `validation/scripts_and_orthography.py`, `books/*/corrections/canonical.json`):** Block `linkify_index_folios_html` on numbers flanked by `B.C.`/`A.D.`/`A.H.`/`Samvat`/`Śaka` across stripped HTML segments (`30 -> 0` false date links across `140,109` Index links); add `"verse"` to `LINE_PRESERVING_WRAP_TYPES`, allow attested suffix joins after a left compound hyphen (`North-wes- tern` -> `North-western`), and close `h_cnt > j_cnt` spaced compounds (`sawanih-nigar`); flag mid-word digit/`%` OCR glitches (`8/8` true positives across `177,672` blocks, `0` false positives on chemical formulas or shelfmarks), record 300-DPI scan-verified `correction-v2` fixes on all `4` flagged pages (`vol-12` `Go4t -> Goût` p. 163, `vol-10` `R1ja -> Rāja` p. 269, `gazetteer-vol-01` `str%1ta -> strata` p. 67, `early-history` `Y0e-chi -> Yüe-chi` & `Hšna -> Hūna` p. 473), and refresh `11` `machine_reread` `page_text_sha256` hashes (`stale_proof_page_count == 0`). Recompiled all `51` editions offline at `$0.00` spend; `./verify`, `benchmark --corpus --diff-snapshot` (`ok: true`), `benchmark --exam --check`, `validate-edition --all --strict-shelf` (`51/51`), and `doctor` (`ok: true`, `issues: []`) all pass.

**Rejected:** Mutating compiled HTML/Markdown/`book_ast.json` via an isolated post-pipeline patcher (breaks `AGENTS.md` Rule 3 single-AST invariant, gets wiped on recompile, and drifts from `page_text_sha256` proof hashes); blindly padding short `tbody` data rows (which would mask upstream `table_collapsed_rows`); detaching capitalized cross-page footnote continuations on pages without an unclaimed inline callout.





---

## D49 — Post-assembly audit (`akshara audit-book`) adopted (recorded 2026-11-23)

**Context:** Built and run on 2026-11-22 (commits `47b7c5b`..`4913b04`; spec now in
`reviews/archive/2026-11-22-post-assembly-audit-spec.md`; results in `docs/LAB_NOTEBOOK.md`), but no
decision entry was written at the time. This entry records it.

**Decided:** Keep `audit-book` as an optional Zone B pass that writes only to
`books/<id>/corrections/auto_qa.json` (lowest-priority correction layer, removable in one step),
with its character-conservation, token-scope and transactional non-regression gates.

**Known limit (found 2026-11-23, `reviews/2026-11-23-assembly-quality-diagnosis.md`):** it inspects
only spots that existing rules have flagged, so defect classes no rule flags are invisible to it.
Its "0 regressions" is measured by its own counters, not against a known-correct answer.

**Rejected:** Nothing new; this records an earlier choice.

---

## D50 — Agent rules rewritten: output-first audits, evidence-first fixes, honesty rules; three skills (2026-11-23)

**Context:** Each audit round found new assembly defects, and two independent agents (Claude and
Gemini) given the same brief each made confident claims that the data contradicted
(`reviews/2026-11-23-assembly-quality-diagnosis.md`). The owner had to repeat the same working
rules to every new session.

**Decided:**
1. `AGENTS.md` rewritten in plain language with three new sections every agent follows: A — how to
   audit (output first, against the scan; detector hits are suspects, not findings; never trust block
   types when hunting assembly bugs); B — how to change things (prove first; book correction vs
   always-true rule vs heuristic with the rule of three; test first; corpus replay shows change, not
   correctness, so look at changed pages; corrections must survive re-extraction); C — honesty
   (every number from a command run this session; named always-true rules the build must enforce).
   All earlier invariants kept unchanged as section D; old "Rule 3"/"Rule 4" are now §D3/§D4.
2. Procedures as skills, which point to the rules instead of copying them: `akshara-audit` and
   `akshara-change` in `.claude/skills/` (versioned with the repo), `verify-before-claiming` as a
   global skill. All three are linked into `~/.gemini/config/skills/` so Gemini loads the same files.
3. Always-true rules (§C2) are encouraged without the rule of three; heuristics still need it.

**Why:** The rules were already partly in D33/D38, but scattered and written for code, not for
audits; the repeated failure was claiming defects or fixes without looking at the output and scan.

**Rejected:** One skill per defect class (sprawl, and the content drifts from the repo); copying
project facts into skills (they go stale); leaving the rules only in `DECISIONS.md` (agents do not
read it first).

---

## D51 — Assembly integrity fixes and checks from the 2026-11-23 diagnosis (2026-11-23)

**Context:** `reviews/2026-11-23-assembly-quality-diagnosis.md` confirmed, on the scans, assembly defects that no score or the D49 audit saw.

**Decided:**
1. **Short anchors cannot re-anchor** (`proofing/corrections.py`): when a correction's `block_id_hint` no longer matches, its anchor must be at least 12 characters, as fuzzy matching already required. Only 1 of 1,626 corrections resolved through a shorter anchor (the deletion of the opening paragraph of *Famines and Land Assessments*); that obsolete correction is removed.
2. **Escaped newlines decoded once, in `nfc_text`** (`core/hashes.py`): literal `\n` from double-escaped model JSON becomes a line break (formula commands such as `\neq` kept). 75 published occurrences in 12 books → 0; line-wrap joining now applies to them. Page-text hashes change only on affected pages.
3. **Assembly integrity counters on every corpus replay** (`validation/assembly_integrity.py`): always-true `ast_escaped_control_sequences` (0) and `ast_content_blocks_missing` (9: 5 margin notes beside tables or headings in 3 books, 4 title-page titles); suspects `suspected_dead_body_callouts` (76), `suspected_footnote_spills_into_body` (20), `suspected_severed_paragraphs` (173, 156 of them in Beveridge Vols. I–II at inline woodcuts). All lower-is-better.
4. **A correction may declare a cross-page continuation** (`replacement_continues_from_prev` on `set_type`/`set_text`), for scan-checked cases where the page-pair decision was made against a mistyped block.
5. Scan-checked corrections for *Early Travels* pp. 25–27 and 52–54 and *Imperial Gazetteer* Vol. I p. 568.

**Open, not fixed here (counts above, evidence in the brief):** footnote spills in 11 other books; severed paragraphs at inline figures (a heuristic candidate: Beveridge I–II plus others, needs an answer key first); unlinked back-of-book notes (Loveday, one book); margin notes dropped beside tables (3 books, meets the rule of three); title-page titles dropped.

**Rejected:** a compiler heuristic joining any paragraph that ends on a preposition across pages (one confirmed case; declared per book instead); suppressing the reopened p. 568 findings instead of fixing the row on the scan.

---

## D52 — Anti-cruft rules and a size ratchet; how skills are written (2026-11-23)

**Context:** Every audit wave (D33, D47, D48) added 10–20 compiler guards; 8 files are over the 1,000-line budget and `size-budget` only reported. The owner asked for a pipeline that improves without accumulating cruft, and for a durable rule on writing skills.

**Decided:**
1. `docs/ARCHITECTURE.md` §9 "Anti-Cruft Rules": measure the reader's book; invariants are cheap, heuristics are debt (test + counter + three books + leave-alone cases + retirement condition); every rule visible in `benchmark --corpus`; fix at the lowest owning layer; deletion is progress; one writer, many critics; no paid change without a free rehearsal.
2. Size ratchet: `config/size_ratchet.json` records the current size of each over-budget file; `akshara size-budget --ratchet` (now a `./verify` gate) fails if one grows or a new file crosses 1,000 lines. `--tighten` lowers ceilings, never raises them.
3. `AGENTS.md` §F: skills are procedures that point to the repo's rules and tools, one per workflow, tried on a real task and reviewed by another model before being relied on.

**Rejected:** Making `--fail` (no file over budget) a gate now (would block all work until eight files are split); a separate philosophy document (would duplicate `ARCHITECTURE.md` §9 and drift).

---

## D53 — Overnight assembly fixes, adversarial-review corrections, and what stays open (2026-11-23)

**Context:** Continuation of D51 under the D50/D52 rules, with three independent reviewers (an adversarial Claude subagent, a Sonnet documentation reviewer, a Sonnet scan verifier) and Gemini 4 Neon run read-only in a sandbox copy. Every compiler change was measured with a whole-shelf before/after build (all 66 books, every changed passage diffed) before any edition was rebuilt. Spend: $0.

**Decided (all with tests built from real pages):**
1. **Footnote spills (D51 open item):** 20 suspects in 11 books, all confirmed on the scans; 38 corrections (34 continuation blocks retyped, 4 declared joins), plus one more found by the Gemini review (early-history p. 483). Two tables split by a stray block are whole again. Early-history p. 451 was corrected and then withdrawn: its continuation is two columns split by a genealogical tree, and the note assembler orders two-column notes column by column, which scrambled it (needs band-aware ordering, open).
2. **Margin notes:** an anchor suggested by the page-pair model is used only if the target can display a margin note and is in the same section, and never a repeated table header the compiler drops (`compiler/margin_notes.py`). 37 notes recovered in 8 books (10, then 27 more in Journey from Madras I–III found by the second adversarial review). Caveat from that review: a note printed beside a footnote now goes to the nearest body block, because BookAST footnotes cannot carry margin notes; on the two such pages tonight that block was itself mistyped footnote material.
3. **Figures never split a sentence:** an inline figure inside an unfinished paragraph waits until the paragraph closes; printer's ornaments always close it. Split-paragraph suspects 173 → 13 on the shelf counter (Beveridge I and II account for most); figure counts unchanged in every book (888). Known side effects (second adversarial review): one footnote figure (early-history p. 483 genealogy) now sits between a lead-in and its quotation instead of splitting a sentence, and one figure is held two pages (Beveridge I p. 58).
4. **Title pages:** the running-head rule's book-title branch is deleted (29 title-page titles removed, 0 running heads, across 66 books); the section-title branch (141 correct removals) stays (`compiler/page_furniture.py`).
5. **Corrections, corrected (adversarial review):** D51.1 closed only the fallback path. Anchors under 12 characters must now open the hinted block, short destructive anchors must match it whole, and an empty anchor may only remove a block with no words; 2 mid-block anchors lengthened; all 1,669 corrections loaded for the 66 compiled books apply.
6. **Escaped newlines, corrected:** D51.2's "75 occurrences in 12 books" was wrong; the extracted text of 6 books had 157 in block text (172 across all extracted fields). The decoder now skips formula spans and uses letter boundaries; decode and count share one function.
7. **Sign-off evidence:** pages whose text changed got scan-check records (Gazetteer I p. 568; Early History pp. 265, 389; EIC p. 188) instead of a bare re-hash; stale machine sign-offs on the shelf: 0.
8. **Splits under the size ratchet:** `compiler/margin_notes.py`, `compiler/prose_seams.py`, `compiler/page_furniture.py`, `proofing/ledger.py` (book_ast.py 3,559 → 3,244; corrections.py 998 → ~640).
9. **Gemini review (read-only, sandbox copy):** five confirmed gaps closed with tests: an empty anchor may only remove a block with no words or figures; the spill detector checks every block (it had stopped at a page's first unnumbered note); the callout detector skips only real contents/index sections; `$...$` is a formula only if it holds a TeX command; `size-budget --tighten` always uses the real budget. Its finding that the stored Flash and Hydrogen exam reads predate the D23 clean-scan fix was verified (outputs dated 13 Nov, fix 14 Nov).
10. **Final state (all 66 editions rebuilt):** `ast_content_blocks_missing` 0, `ast_escaped_control_sequences` 0, `suspected_severed_paragraphs` 173 → 13, `suspected_footnote_spills_into_body` 2 (eic p. 123, a false alarm: the print ends the note with a comma; early-history p. 451, withdrawn above), `unlinked_ast_footnotes` 37 → 36, `ast_content_blocks_missing` 1 after the id-exact check (a footnote deduplicated on purpose under D48), new suspect counter `suspected_prose_below_footnotes` 118 in 22 books (note text printed below a footnote and typed as body; mixed true and false positives), stale machine sign-offs 0; `./verify` (423 tests), `validate-edition --all --strict-shelf` (66/66) and `doctor` pass; corpus replay against the morning snapshot shows no regression.

**Open, with evidence (not fixed tonight):** back-of-book notes unlinked (Loveday, 57 callouts, one book: needs a declarative endnote mapping, not a heuristic); 18 scattered dead callouts; multi-paragraph footnotes lose internal breaks (420 notes join same-page blocks, most of them two-column splits that are correct; separating paragraph breaks needs layout evidence and renderer support); 48 remaining split-paragraph suspects; 585 `<unclear>` spans (363 in English Factories II, a damaged bitonal scan: needs an alternate scan); 132 table-total mismatches, mostly misread digits on three fold-out tables in Journey from Madras III (paid crop re-reads). New classes from a Sonnet audit of three untouched books (palas-of-bengal, india-at-the-death-of-akbar, rig-veda-vedic-religion; scan-checked by the auditor, two re-checked by Claude): index sub-entries flattened and wrapped index lines split into separate entries (all three books; the compiler has no index hierarchy); heading levels for identically printed headings vary within a book (heading levels come from per-page guesses and are never reconciled book-wide); inscription line groups typed as prose instead of verse (palas); a new list item wrongly flagged as continuing (palas p. 79–80); plate captions possibly shifted across images (palas p. 101, unconfirmed). Two one-book cases were fixed by scan-checked corrections (palas p. 65 note labels; india-at-the-death-of-akbar p. 329 running head). Paid proposals with estimates are in `reviews/2026-11-23-overnight-report.md`.

**Rejected:** tuning the running-head rule with a size threshold (a branch with no true positives is deleted, D52.3); suppressing the reopened p. 568 findings; a compiler heuristic for paragraph breaks inside notes without an answer key.

---

## D54 — Stray model text and duplicated passages, from the independent Opus audit (2026-11-23)

**Context:** A read-only Opus session audited all 66 books in parallel with a Gemini fleet. Two of its findings broke always-true rules and were fixed at once; the judgement-heavy ones wait for the Gemini reports so the two audits can be compared (`/home/bebhuvan/.config/Claude/side-session-notes/local_836d28ba-0be0-4de2-8092-b6cf9d660349/opus-audit-2026-11-23-report.md`).

**Decided:**
1. **Stray model text:** a glued-word sweep found 36 suspects; a Sonnet verifier checked all on the scans (Claude re-checked four): 14 words injected by the reader (one of them a line of its own prompt, *English Factories* XI p. 193; one a whole invented clause, XI p. 35), 2 misreads, 7 printed so (tight margin notes such as "theCarnatic", confirmed at 300 dpi), 2 hyphens dropped at a page break (open, below), and 11 *EIC* "…Comodities" glues. 16 scan-checked corrections, plus 2 further misread words found in the same blocks.
2. **A correction can damage text too:** the 11 *EIC* glues came from earlier corrections (reviewer `scan-check:audit-restore`) that removed stray CJK characters the reader inserted before "Comodities" and took the space with them. The 12 affected corrections were amended; the print has an ordinary space.
3. **Duplicated passages:** a chapter-map anchor naming a block the compiler discards (an ornament, a folio) fell back to "end of page", so a section swallowed the next one's opening; 13 blocks were published twice (*Sarojini Naidu* p. 67, *Indian Shipping* p. 40). Anchors now snap to the nearest kept block (`compiler/chapter_map.py`); a before/after build of every book with a chapter map changed only those two books (13 → 0, section counts unchanged).
4. **New counters:** always-true `ast_blocks_published_twice` and `ast_prompt_text_leaks`; suspect counter `suspected_glued_words`.

**Open:** a real hyphen at a page break is dropped when the page join treats it as a line-end hyphen (*People of India* "non-Dravidian", *Gazetteer* IV "Governor-in-Council"); plausible-word substitutions by the reader ("planninge" for "meaninge") are invisible to every counter; the remaining Opus findings (paragraph joins at page tops, table headers and titles, caption shifts, index links across volumes, EIC document boundaries) wait for the Gemini fleet's reports.

**Rejected:** splitting glued words automatically (would break names such as "MacGregor" and words the printer really set tight); stripping undeclared-script characters during compile (hides the reader slip instead of fixing the text on the scan).

---

## D55 — The missing-block check is exact: sections only, every content type, explicit drop list (2026-11-23)

**Context:** The Opus and Gemini audits of all 66 books (both read-only) found that `ast_content_blocks_missing` (D51.3) could not see lost table titles. Verified on the data: ids were collected from `json.dumps` of the whole BookAST, so a block deleted from the text but named in a correction log under `quality_summary` counted as present (*Faridpur* p. 160, `p0160-b0012`); `table_caption`, `table_row` and `illustration` were never checked.

**Decided:**
1. The check walks `sections[]` only, through the fields that claim a source block: `block_id(s)`, `source_block_ids`, `caption_block_ids`, `right_block_id`, plus each section's new `discarded_blocks` list `[{block_id, reason}]`, the explicit record of deliberate drops (`printer_ornament`, `repeated_table_header`, `column_head`). `quality_summary` is never read.
2. Table titles, rows and figures are checked by id, like prose, notes and margin notes. Headings, figure captions, index entries and imprints still use the text fallback (their nodes carry no ids yet). Fragments under 12 letters (12 letters or digits for id-checked types) are skipped as before.
3. The compiler records what it consumes: `caption_block_ids` on tables and figures; `right_block_id` on rows (and split titles) stitched across a two-page spread.

**Measured (whole-shelf in-memory build of all 66 books):** adding the ids changed no published text. The exact check then reported 34 blocks: 33 dropped table titles in 11 books, and the footnote deduplicated on purpose under D48 (*Gazetteer* IV p. 405). After D56: 1 (that footnote).

**Rejected:** keeping the regex scrape restricted to sections (still blind to ids that appear only in text or captions); giving every node `source_block_ids` now (the full Gemini proposal: right, but touches every node kind; the four untracked kinds are the next step).

---

## D56 — Table titles are never silently dropped (2026-11-23)

**Context:** Both audits reported lost table titles (Opus: 18 in 8 books; Gemini: 40 substantive in 13). Re-counted with D55: **38 printed titles missing from 11 books** (33 the check reports, plus 5 under 12 letters such as "Table VII"); 20 more were bare "PAGE" column heads on contents pages, dropped on purpose (D47). Opus undercounted; Gemini's count was close. Causes in `book_ast.py`: one pending title in a scalar, so a second title overwrote the first (*Gazetteer* IV p. 314: "TABLE III. Excise" lost to "(In lakhs of rupees)"); titles above genealogical trees never consumed (*Gazetteer* II pp. 410–455: 14 of its 17 family-tree titles; the other 3 were typed as figure captions and survived); titles after their table or at section end discarded (*Faridpur* p. 160); a one-row table collapsed into a paragraph lost its title and margin notes; a pending title could wait through prose and land on a much later table.

**Decided:**
1. Titles accumulate; a table takes all of them, joined with " — " (as figure captions already are). A family-tree figure takes them as its caption. Titles wait across subheadings that stand between them and their table (*Essays* p. 458). Any other title is published where it stands, as a paragraph.
2. A title split across a two-page spread ("Pensions" | "in India.") is joined like a split heading (`compiler/ast_tables.py`); found by reading the shelf diff, where the recto half had attached to the next table (*Famines* pp. 312–316). The join now uses the tagged text of both halves; the old heading join used plain text and dropped italics and `<unclear>` marks.
3. A bare "PAGE"/"CHAPTER PAGE" column head typed as a title goes on the drop list (reason `column_head`), matching the heading rule.
4. Table helpers moved to `compiler/ast_tables.py` first (D52 ratchet; book_ast.py 3,198 → 2,912 before the fixes).

**Measured:** whole-shelf before/after build; every changed passage read (see `reviews/2026-11-23-overnight-report.md`, addendum). Figure and table counts unchanged in every book. Scans checked: *Gazetteer* II pp. 410, 420; IV p. 314; *People of India* p. 453; *Faridpur* p. 160; *Moxon* p. 12; *Essays* p. 200; *Famines* p. 314; *Poverty* p. 191; *Etheridge* pp. 193, 201.

**Known imperfect (one-book, for corrections):** *Essays* p. 200 "Average per acre, Rs. 28·51" closes the Northern table but now heads the Southern one (before, it was lost); *Etheridge* pp. 193, 201: fragments of a heading split across a spread now print in order as paragraphs or a title prefix (before, one fragment was used as a caption).

**Rejected:** emitting orphan titles as headings (would change the contents and heading levels); dropping titles that no table takes (that was the bug).

---

## D57 — A figure listed before the continuing text does not split the sentence (2026-11-23)

**Context:** Gemini audit, confirmed on the scan: *Comprehensive History* I pp. 67–68. The reader listed the coin cut and its caption before the body block that finishes p. 67's sentence, so the page-top join test (`book_ast.py`) saw a figure and closed the paragraph before D53.3's deferral could act.

**Decided:** when an unfinished paragraph (D53.3's condition) is open, the page-top join is judged on the first block that is not an illustration or caption; the figure is then held until the paragraph closes. No re-sorting of multi-column pages.

**Measured:** whole-shelf build: 11 paragraphs rejoined in 4 books (*Comprehensive History* I–II, *Periplus*, *Rig-Veda*); each left part ends mid-sentence and the right continues in lowercase; figure counts unchanged. Leave-alone test: text listed first behaves as before.

**Rejected:** sorting page blocks by position (breaks two-column pages); joining whatever follows a leading figure regardless of the open paragraph (would join finished paragraphs).

---

## D58 — Budget reservations are always released; batch rescue survives the ceiling (2026-11-23)

**Context:** Gemini audit, verified in code: all 16 `CostLedger.acquire_slot()` call sites released their reservation only on success or provider-failure paths; any exception between (disk I/O, request building) leaked it, and under a ceiling other workers then waited forever. Also verified: in `_run_gemini_batch_primary`, a `CostCeilingExceeded` raised while rescuing one page aborted the loop, so later pages already paid for in the batch were never written and `ir/blocks.json` was skipped.

**Decided:**
1. `CostLedger.slot()` returns a `CostSlot` used as a `with` block: leaving the block always returns a reservation that was not recorded; settling twice is a no-op; `renew()` covers the expired-cache retry. Every call site uses it; a test fails if a bare `acquire_slot()` returns. An exception after a paid call returns the reservation unrecorded (under-counting that call), which is preferred to deadlock.
2. The batch loop marks a page whose rescue hits the ceiling fail-closed (as the live path does) and carries on.
3. The two copies of the failed-call helper became one, `release_error_or_record()` in `core/cost.py`; only fallback labels differed ("error"/"failed", "gemini"/"unknown").

**Rejected:** a lock timeout on waiting workers (hides the leak); keeping a leaked reservation reserved (the deadlock itself).

---

## D59 — Corrections from the adversarial review of D55–D58 (2026-11-23)

**Context:** A Sonnet subagent tried to break the D55–D58 commits (read-only; rebuilt all 66 books in memory; ran 153 tests). No high-severity findings; the cost-slot change (D58) checked clean at all 16 sites. Three medium and four low findings, each confirmed by it on synthetic pages, none seen on the shelf.

**Decided (each with a test):**
1. A pending title goes to an illustration only if no table row follows it on the page; a map between a title and its table no longer takes the title.
2. A spread whose two pages both print the whole title keeps it once; an empty title half no longer crashes the stitcher.
3. `ast_blocks_published_twice` reads the same id fields as the missing-block check (`caption_block_ids`, `right_block_id`, footnote `source_block_ids`).
4. The model-supplied repeated-header drop list excuses only table rows and titles in `discarded_blocks`; any other type it drops is still reported.

**Measured:** whole-shelf build: no published text changes; missing blocks 1 (D48 footnote), published twice 0.

**Left as is:** fragments under 12 letters or digits stay unchecked (310 on the shelf, 307 of them chapter-marker scraps); a rescue that hits the ceiling marks every later rescued page fail-closed (as the live path does).

---

## D60 — The Reading Layer: Presentation Fixes for the Reading Forms Only, and the House Face Embedded (2026-11-23)

**Context:** *(Originally numbered D50 on `feat/reading-layer`; renumbered to `D60` on merge with `D49–D59`.)* An audit of the published forms (`design_directions/2026-11-reading-editions/STANDARD.md`, outside
this repo) found faults that come from feeding the diplomatic master straight to the forms people read:
compositor spacing before `! ? ;` (`bright !`, recorded inconsistently even within one book); stanza numbers emitted
as headings (a screen reader's outline of a poem is forty headings called "1."); stanzas cut in two at every
printed page turn; publishers' catalogues opening the book (*Lays of Ancient India* began with 22 pages of
Trübner's list); and the print PDF and EPUB asking for "EB Garamond", which neither carried, so every PDF was set in
Liberation Serif from the build machine and every EPUB in the device default.

**Decided:**
1. **One reading copy, made in one place (`compiler/reading_edition.py`).** `build_reading_edition()` deep-copies
   the `BookAST` and, for presentation only: folds a stanza-number heading followed by verse into `stanza_label` on
   that verse; joins verse cut by a page turn (always within numbered stanzas; elsewhere only when the page ends
   mid-sentence) with a `[[FOLIO]]` mark inside; closes the compositor's space before `! ? ; :` and inside
   quotation marks (never a colon between numbers, never inside tags or tokens; a right single mark followed by a
   letter or digit is an elision such as `’tis`, never a closing quote, so its space is kept); sets the straight
   `'` and `"` a reader sometimes emits as the printer's curly marks (an apostrophe opening `’tis`, `’twas` or a
   year such as `’90s` is an elision, from a fixed list, not an opening quote); and moves the sections a book
   lists under `[reading] original_volume` in `book.toml` to the end, as `backmatter` with
   `reading_group = "original_volume"`. A listed slug that does not exist stops the compile.
2. **Who reads which.** Web chapters (Hugo), the standalone web reader, EPUB and print HTML/PDF render from the
   reading copy. `book_ast.json`, TEI, scholarly Markdown, datasets and validators keep the master as printed.
   Every book's `EDITORIAL_NOTE.md` gains a "Reading Editions Only" line counting each change.
3. **Verse markup, the same in every form (`verse_inner_html`).** One `<span class="line">` per printed line,
   `<span class="stanza-no">` for the label, `<br>` between lines for readers with no stylesheet; each form's CSS
   hides the `<br>` and hangs wrapped lines by 1.5em. The site's matching CSS is akshara_site_v2 D34.
4. **The house face travels with the file (`compiler/house_type.py`).** Newsreader (OFL 1.1, the site's own cuts,
   `assets/fonts/newsreader/`) is embedded in every EPUB and copied beside every print HTML; a missing font file
   stops the compile. EPUBs grow by ~0.5 MB until they are subset per book (planned with the EPUB work).
5. **Touchstones marked:** `lays-of-ancient-india` (Trübner's catalogue) and `palas-of-bengal` (the Society's list
   of Memoirs, printed twice).

**Rejected:** Changing the master text (breaks the fidelity rule and the hashes proofing relies on); fixing each
renderer separately (the drift `AGENTS.md` §D3 forbids); detecting advertisement sections by title (a wrong
guess would hide a real chapter; listing them is one line per book and visible).

**Not yet done:** language marks for Sanskrit/Persian passages; chromium embeds the variable font as Type 3 (fine
on screen, to be replaced by the PDF typesetter); the one-page HTML is still the print file (next phase).
`akshara benchmark --corpus` was not re-run: it replays the master, which this change does not touch.

---

## D61 — The Reading Forms Rebuilt: Typst Print Edition, One-Page Edition, EPUB, EB Garamond, Front Pages (2026-11-23)

**Context:** *(Originally numbered D51 on `feat/reading-layer`; renumbered to `D61` on merge with `D49–D59`.)* A gold sample made to a written manual of style (`design_directions/2026-11-reading-editions/MANUAL.md`,
outside this repo) was approved by Bhuvanesh, who asked for the whole pipeline to produce it without anyone
running it by hand. Testing for the sample found that Newsreader, the face D60 embedded, has none of the
transliteration letters ṛ ṣ ṭ ḍ ṇ ḥ ṃ ṁ (23 of the 88 accented letters the library uses, ~8,700 places), no true
small capitals and no old-style figures; of ten free book faces only EB Garamond (and the plainer Noto Serif) had
all three. He chose EB Garamond Regular (400).

**Decided:**
1. **House face:** EB Garamond (OFL, `assets/fonts/ebgaramond/`, from Google Fonts' repository), Regular 400. The
   PDF reads the master files; the EPUB and the one-page HTML carry WOFF2 cuts holding only that book's letters
   (`compiler/house_type.py`, fontTools). Newsreader files are removed from this repo; the site keeps Newsreader
   for its own pages.
2. **Print edition by Typst (`compiler/render_typst.py`)**, replacing the Chromium-printed HTML: 6 × 9 in,
   mirrored margins, running heads, footnotes at the foot of their page with the printer's marks, printed page
   numbers in the outer margin with a hairline where the page turned mid-text, chapter openings with label and
   small-capital first words, verse on one indent per poem with stanzas kept whole, tables in the booktabs manner
   (wider than twelve columns turned onto a landscape page; a span past the last column is trimmed), indexes in two
   columns, side-notes, a half-title, a title page, the About/source page and a contents page; a tagged PDF with
   TrueType fonts. The `.typ` source is kept beside the PDF. A missing plate image is named, not fatal.
3. **One-page edition (`compiler/render_onepage.py`, `html/<book_id>.html`)**: one self-contained file, no scripts,
   fonts inlined, a strict CSP meta, light/dark, print styles; plates load from akshara.ink (embedding them would
   make some files tens of megabytes). It replaces the print HTML that was served as "one page".
4. **EPUB (`compiler/render_epub.py`)** keeps D41's packaging and accessibility metadata; its pages now come from
   the same markup as the one-page edition (`compiler/reading_html.py`), with cover, title page and the
   About/source page first, pop-up notes, page list, and a stylesheet that leaves the reader's settings alone.
5. **Front pages (`reading_edition.front_pages`)**: in every reading form, a short page on what Akshara is and the
   licence (CC0; superseded by CC BY 4.0 in `D62`), and one on the source: the holding library, the Internet Archive with thanks and a link, the scan
   date, resolution and sponsor, the edition's checking status, the book's address at akshara.ink, and the SHA-256
   of our copy of the scan. Scan facts come only from the Internet Archive's own record, fetched once by
   `akshara fetch-scan-record` into `books/<id>/scan_record.json` with the date fetched; compiling never uses the
   network, and nothing is shown that the record lacks.
6. **Presentation decided once (`reading_edition`)**: display label and title for each section, the printer's
   heading dropped when it only repeats the title, the opening paragraph marked, prose epigraphs told from verse,
   one verse indent per section.
7. **Covers:** a book's `books/<id>/cover.png`, when present, is the EPUB and PDF cover (to be exported from the
   site's own cover design); until then the EPUB keeps the generated cover and the PDF has none.
8. **Checks:** `validate-edition` now checks the one-page edition (viewport, ids, anchors, every note mark) and that
   the print PDF embeds EB Garamond; corpus replay counts one-page note links under the old metric name.

**Dependencies added:** `typst` (0.15.2, Python binding to the Typst typesetter, maintained by messense, widely
used; no browser needed), `fonttools[woff]` (4.68.0, the standard font library, for the per-book cuts; brings
`brotli` and `zopfli`). Each was over seven days old when added; versions are locked in `uv.lock`.

**Rejected:** keeping Chromium for the PDF (no page-foot notes, poor line breaking, depended on the build
machine's fonts); LaTeX (beautiful but far harder to drive and maintain); Newsreader (missing letters); embedding
plates in the one-page file (size); inventing scan facts when a record is missing.

**Known gaps:** fractions ⅕ ⅙, a full-width "＝" and Devanagari dandas fall back to Noto fonts from the build
machine; site covers not yet exported; `proofing/review_sheets.py` imports `render_pdf_with_headless_chromium`,
which no longer exists anywhere (fixed during Phase 0 merge).

---

## D62 — Editions Are Licensed CC BY 4.0 (2026-11-23)

**Context:** *(Originally numbered D52 on `feat/reading-layer`; renumbered to `D62` on merge with `D49–D59`. Supersedes `D2` CC0.)* Every format declared the transcription CC0 (public-domain dedication). Bhuvanesh set the licence:
CC BY 4.0, which matches his standing default for content and data.

**Decided:** The books themselves stay in the public domain; what Akshara adds (transcription, corrections,
structure, tables as data, typesetting) is licensed CC BY 4.0, crediting "Akshara (akshara.ink)". Stated once in
`core/licence.py` and used by the front pages of every reading form, the EPUB `dc:rights`, the TEI `<licence>`,
the dataset `datapackage.json` files, the library portals and the web reader.

**Rejected:** keeping CC0 (no longer the owner's choice); a licence per format (they must never disagree).

**Not in this repo:** the site (`akshara_site_v2`) and the published library repository (`akshara_library`, whose
README is written by the site's sync script) still say CC0 and must be changed with the next sync.

---

## D63 — Reading-Layer Polish, Orientation Frame Separation, Hyphen Policy, Heading Reconciliation, and Integrity Tightening (2026-11-23)

**Context:** Integration of `feat/reading-layer` (`D60–D62`) and `assembly-quality-and-agent-rules` (`D49–D59`), followed by an adversarial audit of Typst, EPUB, One-Page HTML, Hugo, `BookAST`, and extraction/validation code across the 66-book library (`$0.00` offline code and scan-checked fixes).

**Decided:**
1. **Reading-layer & Typst/EPUB/HTML parity (`22b097d`):** Escaped literal `<` / `</` Typst content tokens in `reading_html.py` and `render_typst.py`; guarded empty verse stanzas and `rowspan` header overflow; ordered curly-quote normalization before spacing closure; prevented substring drops in `drop_repeated_headings`; made Typst `#plate` height cap conditional (`5.4in`); enforced `_effective_table_cols`, `#text(style: "italic")`, `9in×6in` landscape table orientation, and 2D header alignment; installed Noto script fallback fonts (Gujarati, Tamil, Kannada, Telugu, Hebrew, Modi); added `display_label` to Typst TOC/outlines and truncated running heads; fixed One-Page HTML print contrast, outward folio markers, `FONT_STACK`, and multi-ref endnote deduplication across HTML/EPUB; synchronized metadata/margin conservation in `reading_edition.py` and EPUB `visible` / `nav` spine order.
2. **Table spread-title dedup & lookahead (`cf103eb`):** Deduplicated/dehyphenated spread-split titles in `ast_tables.py` and bounded `takes_titles` lookahead in `book_ast.py` to `{illustration, caption, heading}`.
3. **Figure crop-frame separation (`d9e1f2b`, `D63`):** Separated raw bbox coordinate frame (`crop_coord_frame`) from target orientation (`is_absolute_override`) via `compiler/figure_orientation.py` and `source/pdf_ingest.py`; fixed `while-sewing-sandals` pp. 68, 191, 244 and 9 additional scan-verified sideways plates to `rotated_ccw_90`; gated landscape-caption frame inference (`fw > fh * 2.0`) and `prerot + page_orientation == upright` cancellation; added `ast_figure_orientation_conflicts` invariant check in `validation/corpus_replay.py`.
4. **Shared index-locator linking (`bee1e6c`, `compiler/index_links.py`):** Unified Hugo/Web index linkification with body-first folio priority, abbreviated range expansion (`234–5 -> 235`), structural/initial exclusions, multi-volume state filtering (`i. 23; ii. 10; iii. 96`), and two-line Roman volume continuation handling.
5. **Shared boundary hyphen policy (`5e77f6a`, `extraction/hyphen_policy.py`):** Unified page-break prose, margin-seam, and footnote continuation stitching across `book_ast.py` and `pipeline.py`, separating `drop`, `keep_joined` (retained compounds like `non-Dravidian`, `to-morrow`, `Governor-General`, `sub-assistant` while letting non-compass `West-minster` join), and `keep_spaced` (suspended hyphens like `Münz- und`).
6. **Heading reconciliation & footnote proximity tightening (`984262d`, `compiler/heading_levels.py`, `validation/assembly_integrity.py`):** Normalized modal structural prefixes (`CHAPTER`/`PART`/`BOOK`/`SECTION`/`APPENDIX`/`LETTER` when count >= 3) and enforced per-section outline contiguity via a parent-level stack (`ast_heading_level_skips` tracked in `corpus_replay.py`); filtered table footnotes, post-footnote section headings, and page-local transposed `[y0, x0, y1, x1]` false positives in `find_prose_below_footnotes` (`118 -> 39` suspects).

**Rejected:** Suppressing index links via hardcoded book lists; relaxing stale-proof checks instead of refreshing `scan_checks` on scan-verified text changes; leaving split D52 monoliths over ratchet.

---

## D64 — Transcode WebP Plates to Baseline JPEG for Typst Print PDFs (2026-11-23)

**Context:** PDF does not natively support WebP images, so Typst 0.15.2 decoded every `.webp` figure to uncompressed bitmaps stored as `/FlateDecode` streams, inflating `while-sewing-sandals.pdf` to `31.56 MB` (`2.6 MB` of `.webp` figures) and `periplus-erythraean-sea.pdf` to `202 MB`. Empirical tests confirmed Typst embeds baseline JPEG (`progressive=False`, both RGB and `"L"` grayscale) verbatim via `/DCTDecode`.

**Decided:** Keep the canonical `<book_id>.typ` source clean with `/figures/*.webp` references, and when any referenced plate ends with `.webp`, transcode it into a temporary `.typst-plates-*` directory inside `print/` via `_transcode_plate_for_pdf` (alpha flattened on white, near-grayscale `HSV` mean saturation `< 12.0` converted to `"L"`, downsampled with `LANCZOS` above `1400 px` / `1800 px` wide-plate cap, baseline JPEG `quality=80`), compile from a matching temporary `.typ` that rewrites only `#plate("/figures/...",` calls, and remove the temporary directory immediately.

**Result:** `while-sewing-sandals.pdf` dropped `31.56 MB -> 3.3M` and `periplus-erythraean-sea.pdf` dropped `202 MB -> 17M` with `/DCTDecode` embedding verified by unit test and visual inspection.

**Rejected:** Keeping `/FlateDecode` uncompressed plate bitmaps inside print PDFs; storing duplicate `.jpg` plate trees permanently inside every edition directory; switching `figures/*.webp` archival crops to JPEG.

---

## D65 — Typst Folio Margin Lock, Recto Page-1 Parity, and Multi-Volume Index / Display-Title Fixes (2026-11-24)

**Context:** Visual QA across the 66 recompiled Typst PDFs and an independent adversarial audit of `integrate/reading-and-assembly` and `integrate/reading-and-r2` uncovered three concrete bugs:
1. `#let pm(n) = context { ... }` in `render_typst.py` evaluated `here().position()` in an outer `context` BEFORE Typst wrapped a line-end `box(width: 0pt)` to the start of the next line, placing `200` printed folio numbers across `52` books over body prose (`x ~ 67.7pt`); `#contents-page()` ended with `pagebreak()` instead of `pagebreak(to: "odd")`, putting body page `1` on even PDF pages in `51/66` books; and old-style figures rendered archive URLs and 64-hex SHA-256 digests inconsistently on `#about-page`, while title-page imprints lacked `hyphenate: false`.
2. In `compiler/index_links.py`, `_INDEX_LOCATOR_NUM_RE` required punctuation before locators, so Roman volume markers preceded by a word (`and i. 2`), a closing HTML tag (`</em> i. 193`), or a bare number (`310 iii. 25`) leaked Vol I/II locators into Vol III links; additionally `index_line_continues_locators()` and `<br>` continuation handling dropped two-line Roman volume markers (`iii.<br>342.`).
3. `split_display_title()` (`compiler/reading_edition.py`) and `chapter/name.html` (`akshara_site_v2`) omitted comma `,` after `Book <N>` / `PART <N>`, leaving `, Chapter I — ...` across `72` chapters in *Comprehensive History of India* Vols I & II (while `reading/text.html` in `akshara_site_v2` also needed to preserve opening `<h2 class="sec-h1">` when it holds a `fn-ref` anchor).

**Decided:** Scoped `pm`'s `context { here().position() ... }` inside a single indivisible `box(width: 0pt, ...)` with `#contents-page()` ending in `pagebreak(to: "odd")`, lining numerals on `#about-page` links and SHA-256 digests, and `hyphenate: false` on imprints; extended `index_links.py` to match lowercase Roman volume markers cleanly after tags/words/numbers and across `<br>` / multi-line boundaries (guarded against `q.v.` and `chap.` prefixes); and added comma delimiter stripping to `split_display_title()` (`reading_edition.py`).



---

## D66 — A scan-checked correction can settle a page-break hyphen (2026-11-24)

**Context:** The independent check of Phase 0 (D63) found 29 published page-break joins where the stored decision said "drop the hyphen" but the D63 policy kept it. Checked one by one: the stored decision came from the continuation arbiter model in 28 of the 29, and it was wrong in most of them (`thirty-two`, `co-operation`, `to-day`, `non-Dravidian` would have been glued), so D63 is right to overrule it. Three were D63 errors, each confirmed on the scan: `religion-of-the-veda` p. 144→145 "anti-quarian" (the book's text has that misreading once more, so the policy saw it as attested), `speeches-writings-sarojini-naidu` p. 456→457 "Colonel Wedg-wood" and `imperial-gazetteer-of-india-vol-03-economic` p. 176→177 "Narsingh-pur" (both kept by the compound-head guess, which is also right for `conch-shell` and `panic-stricken`).

**Decided:** No rule change: nothing in the data separates `Wedg-wood` from `conch-shell` reliably (AGENTS.md §B2, a fix that does not generalise is worse than none). Instead a correction may carry `replacement_join_hyphen: "drop" | "keep"` on the block that opens the new page; the policy obeys it before any guess. The three books carry one such correction each. The class (compound-head guess on a soft wrap whose left half is not a word) stays known and open.

**Rejected:** Obeying the arbiter's stored "drop" again (reintroduces about 25 glued compounds); requiring the left half to be a word the book prints elsewhere (the count includes the seam token itself, so `Wedg` and `conch` differ only by one or two uses); editing `continuation_decisions.json` (run evidence is never mutated, D1).

---

## D67 — `akshara review-plates`: one contact sheet for every plate cut from a sideways page (2026-11-24)

**Context:** Orientation mistakes hide in plates printed sideways. D63 fixed 12 and an independent check looked at 26, but nobody had a way to see all of them at once. Counted from each compiled book's active run (`ir/blocks.json`): 110 blocks extracted as illustrations sit on a sideways page or carry a sideways `figure_orientation` (18 books). A plate also counts when the scan page was turned before the reader saw it (`pre_rotation_applied`, or for older runs the `run_summary.json` list read by `resolve_page_prerotation`; `page_orientation` then describes the turned render), or when a correction makes the block an illustration or turns it. With corrections applied that gives 142 plates in 19 books; 52 had their orientation set by a correction at the first sweep (54 after D68), and 28 sit on pre-rotated pages.

**Decided:** A $0 command, `uv run akshara review-plates [--book ID ...] [--out PATH]`, writes one static HTML page (default `workspace/builds/plates/plate_sheet.html`; it refuses any path inside `library/`). Each row shows the published crop beside a small render of the scan page, with PDF page, printed folio, block id, the orientation the reader saw (or that the block was not an illustration as extracted), the pre-rotation, the orientation the build applied (the turn from the raw scan when a correction set the box or the orientation, otherwise the turn from the page as the reader saw it), and whether a correction set the box, the orientation or both. Images are embedded as `data:` URIs, so the page has no scripts and makes no outside requests (CSP allows only `data:` images and the inline style). The logic is in `proofing/plate_sheet.py`: finding the plates is a pure function; reading files and rendering images is separate. It never imports `akshara.providers`.

**First sweep (2026-11-24, all 142 looked at by eye beside the scan):** 141 crops read upright. One is published sideways and cut from the wrong part of the plate: `people-of-india` PDF p. 406 (printed 364) `p0406-b0011`, a pre-rotated page whose correction `canon-p0406-b0011-fig` sets a box but no orientation. Two more are upright but cut wrong: `journey-from-madras-vol-iii` PDF p. 351 `p0351-b0003` (Plate XXVIII, Figs. 75–76) loses both ends of the plate; `palas-of-bengal` PDF p. 101 `p0101-b0010` / `p0101-b0011` (Bodh-Gayā rubbing, Plate XXX) split the lower strip in the wrong place and drop a band between them. All three are left open for the owner.

**Second reader:** Gemini 4 Neon (xhigh, read-only) re-counted and looked at the first version. It confirmed the 52 overrides, the two bad crops and the no-scripts claim. It refuted "111 extracted" (one of those was a `table_row` until a correction retyped it) and found that pages turned before extraction were left out, which hid the p. 406 plate; it also found retyped blocks mislabelled, duplicate `--book` rows and an inconsistent no-crop count. All are fixed, with tests. A second pass (after D68) confirmed all 142 crops upright and the counts, and found: the "applied" wording wrong for corrected plates on pre-rotated pages, a crash when a book's declared scan is missing, and a retyped block on a sideways page that a correction sets upright being dropped. Fixed, with tests. Not acted on: the sheet reads live corrections beside the last compiled crops, so run it after `compile`; a relative `--out` resolves against the working directory.

**Not covered:** plates on an upright page that the build turns because of a vertical caption beside them (the caption guess in `compiler/figure_orientation.py`, for example `journey-from-madras-vol-iii` pp. 377, 379, 382) are not listed, and neither are upside-down pages.

**Rejected:** linking images from `library/` by relative path (breaks as soon as the file is moved or sent to a phone); writing the sheet into the edition directory (review aids are not part of an edition); a separate PNG per plate (the owner asked for one page to sweep); computing the full crop plan (`resolve_figure_crop_plan`) for the "applied" column (its caption-pairing branch needs `book_ast.py`'s pairing; the sheet shows the pre-rotation and says which frame "applied" is measured from instead).

---

## D68 — Three wrongly cropped plates fixed by scan-checked corrections (2026-11-24)

**Context:** The first `review-plates` sweep (D67) found one plate published sideways and two cut wrong. The owner asked that clear fixes be made rather than handed back. The causes differ. On p. 406 an earlier correction gave its box in the turned reading frame, but a box override is read in raw scan coordinates (`figure_bbox_is_override` → `crop_coord_frame=None`, D63). On p. 351 there was no correction: the reader model wrote the plate's box (and its legends') with x and y exchanged, which the build cropped as raw coordinates (the legends land on their printed text only with the axes swapped; checked on the scan). On p. 101 an earlier correction's two boxes simply cut the rubbing in the wrong places.

**Decided:** Four anchored corrections (two on palas p. 101), each box measured on the raw scan and each crop checked on the recompiled edition: `people-of-india` p. 406 `p0406-b0011` (box converted to raw coordinates, chart only as on sibling leaves, `rotated_ccw_90`); `journey-from-madras-vol-iii` p. 351 `p0351-b0003` (new correction, whole Plate XXVIII, `rotated_cw_90`); `palas-of-bengal` p. 101 `p0101-b0010` / `p0101-b0011` (boxes re-measured so each strip of the Bodh-Gayā rubbing is whole). Recompiling the three books changed only those four figure boxes and crops (and the Vol. III count of applied corrections, 11 → 12); every other node of each `book_ast.json` is identical.

**Rejected:** A compiler change that guesses which frame a box was written in: the three faults have three different causes in three books, so no class reaches the D38 bar. Instead, `review-plates` now shows every such plate beside its scan, so a wrong frame is caught by eye.

---

## D69 — An index volume mark followed by another volume mark is never a folio link (2026-11-24)

**Context:** In the `journey-from-madras-vol-iii` general index (Vol. III carries the index for all three volumes), the entry printed "Ravenshaw, Mr. a collector in *Canara*, iii. i. 33, 75, 102." (PDF p. 584, checked on the scan) linked its first "iii" to the Contents page, folio iii. The D65 volume-mark rule only recognised a mark followed by a page number, so a mark followed by another mark fell through to the folio lookup. Across all 66 published editions a volume mark followed by another occurs once (the shape also appears twice as a range of preface pages, "p. ix. x.", in `judicial-revenue-systems-india-rammohun-1832`, a single-volume book the rule leaves alone).

**Decided:** In `compiler/index_links.py` a lowercase Roman numeral of 1–20 followed directly by one or more other marks and then a page number ("iii. i. 33") is treated as a volume mark and not linked; so is such a chain at the end of a line, but only in an edition with a known volume number (tests from the real entry in `tests/compiler/test_index_links.py`). The printed "i." then governs 33, 75, 102, so they stay unlinked, as before; Ravenshaw is in fact on Vol. III pp. 33, 75 and 102 ("i." is most likely a printer's slip for "1,"), and no link beats a wrong one. Recompiled Vol. III: 1,529 → 1,528 index links, the only changed line being that entry; no link sits under a Vol. I or Vol. II mark written with a full stop, before or after.

**Known and open (same index, printer's variant marks, all checked on the scan):** "*Tari-holay*, iii, 152, 218." (PDF p. 588) links "iii" to the Contents page; "Chain, … *Russy*, ii 208, 279, iii. 102." (PDF p. 566) links "279" to Vol. III p. 279 although it is a Vol. II page; "*Palighat*, ii, 359." (PDF p. 568) links "359" to Vol. III p. 359 likewise. The text is transcribed faithfully; the links are wrong. Not fixed in code because the three cases come from one 1807 index, short of the three independent books D38 requires; a correction cannot remove a link without changing the printed text. Candidate rule if the class appears in two more books: in an edition with a known volume number (`infer_book_volume`), a lowercase Roman numeral of 1–20 followed by a comma or a space and a page number is a volume mark. Measured on the shelf today (by the second reader), it would change only these three entries: the `english-factories-india-*` indexes, which cite introduction pages as "xxxvii, 200" hundreds of times, have no known volume number, and the existing "Buchanan, vii, 6" test has 7 above its volume 3. Without the volume gate the comma form would break 654 real front-matter links in 12 books.

**Rejected for now:** the candidate rule above (a one-book heuristic under D38); dropping all index links to front matter in multi-volume books (today all 89 such links in the 9 editions with a known volume are false positives, but a later multi-volume book may cite its own front matter properly).

**Second reader:** Gemini 4 Neon (xhigh, read-only) confirmed the 1,529 → 1,528 count, the single changed line, the scan, that only one link on the shelf changes (by replaying the old and new linker over every index), no link under a Vol. I/II mark, and the three open links with no others of their kind. It corrected: "preface" (it is the Contents page), the Ravenshaw pages, an overstated reason for not fixing the open cases, and chains of three marks; all fixed above. It also saw, outside this change: `imperial-gazetteer-of-india-vol-01..04` link 87 uppercase table numbers (I., II., III.) and one "i. e." to front matter; `modern-religious-movements-india` links the initial in "Ramanan, V. V."; `english-factories-india-1651-1654-vol-09` links the "i" in the range "xxx-i". Not checked here; open. Also open (DeepSeek, third reader): in any book a single lowercase Roman folio followed by ". <page>" is read as a volume mark, so a citation like "Preface, xii. 45" goes unlinked (D65 behaviour, not changed here). DeepSeek replayed the old and new linker over every index entry on the shelf: 149,870 links before and after, none changed.

---

## D70 — A Roman numeral in capitals never links to a lowercase front-matter folio (2026-11-24)

**Context:** The second reader of D69 noticed index links from capital Roman numerals to front matter. A shelf sweep found 135 such links in 13 books, and every one is wrong: regnal numbers ("Govinda II, III, IV, Rāshtrakūṭa kings", `early-history-of-india-1924` PDF p. 567), numbered table lists ("Census Tables, 489–499: I. General statement … II. Variation …", `imperial-gazetteer-of-india-vol-01-descriptive` PDF p. 579; vols 02–04 likewise), chapter numbers ("Chaps. III, IV"), initials ("Ramanan, V. V.", "Smith, Mr. V. A.") and archive series letters ("I," = Factory Records, Surat, vol. 104, in the `english-factories-india-1661-1664-vol-11` list of documents quoted). Both cited entries were checked on the scan. The cause is the folio lookup in `compiler/index_links.py`: a token that missed the exact folio was retried in lowercase, so "III" found the printed folio "iii". Only one book on the shelf prints capital Roman folios (`speeches-writings-sarojini-naidu`, XXV and XXIX), and its index has no Roman links. The rule keys on the folio as recorded; a future indexed book that prints capital folios would still match a capital token exactly, so this class is closed only for lowercase front matter.

**Decided:** A Roman numeral in capitals links only to a folio printed exactly so; the lowercase retry is kept for everything else. Test from the real entries in `tests/compiler/test_index_links.py` (it also keeps lowercase citations such as "vii" and an exactly matching capital folio linked). Evidence: 135 wrong links in 13 independent books, 0 genuine ones (D38). Recompiling those 13 removed exactly those 135 links; no other byte of any chapter or `book_ast.json` changed.

**Corrections found on the way (scan-checked):** `english-factories-india-1661-1664-vol-11` pp. 418–422 and `-1655-1660-vol-10` pp. 429–434, "References to Documents Quoted": the list (series letter + archive page, e.g. "F, 373" = Factory Records, Surat, vol. 85, p. 373) was typed `index_entry` (in vol. 11 partly by an `auto_qa` correction), so the linker sent archive page numbers to the book's own pages (192 and 10 links). 160 blocks retyped `list_item`, as the rest of the list and vol. 12's are, and 11 month names in vol. 10 retyped `heading` like the list's other months. Both lists now carry no links; their text is unchanged. `essays-speeches-addresses-writings-naoroji-1887` PDF p. 606: the locator "on truth, 11 and notes ... I" is an old-style figure 1 (same glyph as in "10" and "11" on that line), corrected to "1"; it now links to p. 1.

**Known and open:** `poverty-and-un-british-rule` uses "—v. Stock" / "— v. Stock" for *vide* (see) 32 times (31 linked), and the linker sends that "v." to front-matter page v. No other index on the shelf uses this form, so no rule (D38); a correction cannot remove a link without changing the text. One-offs, also open: "Towns, i. e. aggregates" (`imperial-gazetteer-of-india-vol-01-descriptive`) and the range "xxx-i" (`english-factories-india-1651-1654-vol-09`).

**Second reader:** DeepSeek (read-only) confirmed the 135 links, that none was genuine, the two scans, that the test fails on the old code, and that nothing else changed. It found the documents-quoted lists, the Naoroji digit, and the miscounts above (vide 24 → 31; one capital folio → two); all acted on. Gates at commit: `./verify`, corpus diff, `validate-edition --all --strict-shelf`, `doctor` all pass.

**Rejected:** dropping every Roman-numeral link to front matter (loses thousands of real introduction citations in the `english-factories-india-*` indexes); a list of words like "Tables:" or "Chaps." before the numeral (misses regnal numbers and initials, and is a guess where the case of the letters already decides).

## D71 — A callout printed inside a note links to the sub-note printed below it (2026-11-24)

**Context:** Some notes carry notes of their own. In `india-what-can-it-teach-us` note 1 on PDF pp. 114–115 (printed 92–93) cites `*` and `†` on each page, and note 1 on p. 153 (printed 131) cites `*`, `†`, `‡`, `§`; each page prints those sub-notes under a short rule below the note (all checked on the scans). The build only looked for callouts in main-text blocks, so all 8 sub-notes were published as "Unlinked note" and the 8 marks in the notes led nowhere. The page checker (apparatus parity) did not count them either, so the three pages were flagged and then waved through as "printer's variants" (`footnote_compositor_variant`); that label was wrong for them. Measured on all 66 books ($0, scratch script over each published `book_ast.json`): 368 short raised marks sit inside note text (387 `<sup>` spans if raised `(a)`–`(d)` and one raised "Rs. 1000" are counted); only these 8 match an unlinked note of the same mark nearby, all in this one book. The rest are raised dates and fractions (`Jan. ⁴`, `160⁰`), abbreviations (`wᵗʰ`, `mʳ`, 262 of them in `eic-first-letter-book-1600-1619`), a note's own mark printed inside a bracket (`[*`, `[†`, `[‡` in `people-of-india`: 48, 9 and 2), and "districts marked *" in the text of a note.

**Decided:** This is the always-true rule "every note is linked" (AGENTS.md §C2), not a layout guess, so it is fixed in code although only one book shows it: a printed mark and a printed sub-note of the same mark on the same page is a fact, and no correction op can create a link. `compiler/section_notes.py` (`link_sub_note_callouts`) links a raised printer's symbol (`* † ‡ § ‖ ¶`) inside a note's text to a note that carries the same mark, is printed on the page where the callout sits (the note's `[[FNFOLIO:…]]` page turns say which page that is), comes after the note, and is linked from nowhere else. Digits and letters inside notes are never linked. The parity checker counts the same marks, so pp. 114, 115 and 153 are no longer flagged; p. 83 (two notes printed "2", a printer's slip for 3) stays a true `footnote_compositor_variant`. Renderers: Typst now sets a sub-note as a footnote of its note (it used to drop a note mark found inside a note), and the EPUB/one-page renderer decides which notes are unlinked only after every note text has been rendered. Web, Hugo, Markdown and TEI already resolved note marks inside note text.

**Measured:** in-memory `BookAST` of all 66 books before and after: only `india-what-can-it-teach-us` changes: the 8 sub-notes become linked and the two parent notes carry the 8 links; no other node or note on the shelf changes. The parity checker, replayed on every book with old and new code, drops exactly the three flags on pp. 114, 115, 153 and raises none. A sub-note's `linked_from_block_id` is the first block of the note that cites it.

**Rejected:** adding `footnote` to `FOOTNOTE_CALLOUT_CARRIERS` as the roadmap proposed: that set also drives Zone B audits and the general linker, which would then link raised dates and a note's own bracketed mark (the linker's fallback re-uses already linked notes); linking raised digits inside notes (none of the 368 is a sub-note callout).

**Second reader:** Gemini 4 Neon (xhigh, read-only) re-counted and confirmed claims 1–3, 5 and 6: the scans, the 8 links in every format (EPUB XHTML parsed, TEI valid), only this book changing on a full in-memory replay, exactly three parity flags removed and none added, and the new tests failing on the parent. It refuted "a note's own mark is never linked": the code had no such guard, and only the shelf's data kept `[*` in `people-of-india` and "districts marked *" in `essays-speeches-addresses-writings-naoroji-1887` p. 437 from linking to a later same-mark note. Fixed: a note never links its own mark (test with that shape). It also found the EPUB/one-page list put sub-notes after all of a chapter's notes; they now follow the note that cites them. Not acted on: Typst places sub-notes where its layout puts them (Lecture III's four sub-notes at the foot of print p. 78, after note 1 broke across pp. 77–78); `essays-speeches-addresses-writings-naoroji-1887` pp. 75–76 `sec-06-fn-021`: a separate `†` note on p. 76 is stitched onto the `*` note from p. 75 (its label was not read; not checked here, open).

---

## D72 — A note keeps its printed paragraphs (2026-11-24)

**Context:** A note was always published as one run-on paragraph: when the reader model gave a note in several blocks on one page, the build joined them with a space (462 of 517 joins; the other 55 across a line-end hyphen), and no note anywhere on the shelf carried a line break (0 of 14,902 extracted footnote blocks; checked at $0). The roadmap counted "346 flattened multi-paragraph notes"; that count could not be reproduced. Measured here: of 517 same-page joins inside notes, 140 join a finished sentence to a capital (27 books). A subagent checked a sample of 24 of those on the scans, then a held-out sample of 20 drawn only after the rule was written. When the second block sits directly below the first in the same column, the scan showed a new paragraph in 11 of 11 (tuning) and 17 of 20 (held-out; the other 3 are separate notes whose number the reader missed, where a break is still closer to the page than a space). A block at the top of the next column, or at the top of the next page, continued the same paragraph in 11 of 13 (one opened a new, indented paragraph; one was a carry-over joined to the wrong note). Books with confirmed cases include `early-history-of-india-1924`, `english-factories-india-*` (vols 4, 6, 7, 11, 12), both Naoroji volumes, `mughal-administration`, `early-travels-in-india-1583-1619`, `eic-first-letter-book-1600-1619`, `economic-history-india-victorian-age-dutt` and `imperial-gazetteer-of-india-vol-01-descriptive`: far past the three independent books D38 asks of a layout rule.

**Decided:** In `compiler/section_notes.py` (`starts_note_paragraph`, called from note assembly) a further block of the same note on the same page starts a new paragraph when it is set below the previous block in the same column (horizontal overlap above half the narrower block — loosened to any overlap by D73 — top no more than 15/1000 above the previous bottom), it does not open in lowercase, and the text before it does not end with a comma, semicolon, opening bracket or hyphen. Everything else joins as before. In `BookAST` a note's paragraphs are separated by a blank line (`\n\n`); a single `\n` (a verse or list line) is kept as a line. Renderers: web and Hugo show `<br class="fn-para">` and `<br>`; Markdown indents later paragraphs and lines so they stay inside the footnote definition; TEI uses `<lb type="paragraph"/>` and `<lb/>` (valid against `tei_all.rng`); the EPUB, one-page and Typst forms already turned a newline into a line break.

**Measured:** in-memory `BookAST` of all 66 books before and after: 148 breaks in 94 notes in 27 books; no other text, node or note changes (every changed note equals the old one with the breaks read as spaces). Against all 38 scan-checked pairs: no break where the scan shows one paragraph (7/7 kept as a space); 26 of 28 printed paragraph breaks restored (the 2 misses, `early-history-of-india-1924` p. 184 at a column top and `essays-speeches-addresses-writings-naoroji-1887` p. 31, stay joined as before).

**Not covered:** a new paragraph at the top of a column or page (indentation is the only sign and the boxes do not carry it); paragraphs the reader model fused into a single block (for example `india-what-can-it-teach-us` p. 153, "Chinese scholars tell us…"); notes split wrongly between two notes (`early-history-of-india-1924` p. 62→63: the p. 63 carry-over joins note 1 instead of note 4).

**Rejected:** a paragraph break at every same-page join (wrong at all 11 checked column breaks); a break only after a full stop followed by a capital (misses a quotation or verse set off after a colon, as in `religion-of-the-veda` p. 213); a structured `paragraphs` list on each note (every renderer and checker would need a second text field kept in step with `tagged_text`).

**Second reader:** Gemini 4 Neon (xhigh, read-only) re-counted and confirmed 148 breaks in 94 notes in 27 books with nothing else changed, the renderers (TEI valid in all 27 books, EPUB well-formed), and the tests failing on the parent; its own random scan sample of 18 breaks in 9 books, none in the author's samples, found 18 right. It refuted "every same-page join used a space" (55 joined across a hyphen; corrected above). It found 18 missed breaks: 11 where the run's continuation decisions made a same-page join, a path that skipped the rule (8 books, including `essays-speeches-addresses-writings-naoroji-1887` p. 31, one of the two misses above), and 7 on pages with transposed boxes. The first is fixed (any join on the note's own page now goes through the rule: replayed on the shelf it adds exactly 11 breaks in 9 notes in 8 books, on the same pages the second reader checked, and nothing else); the transposed pages stay open. Also fixed: the web edition had no style for the paragraph break (it now leaves a small gap), and a note paragraph opening "6. " became a Markdown list item (now escaped, as in the main text). Not acted on: joining `<i>A.</i>` and `<i>B.</i>` across a paragraph break would merge the two italic runs (no note on the shelf has it).

---

## D73 — Note quotations, verse and later paragraphs typed as main text go back into their notes (2026-11-24)

**Context:** The checker `find_prose_below_footnotes` lists main-text blocks that start below a note on the same page. Its 39 suspects (11 books) were all checked on the scans: 28 are real, a quotation, verse, source line or later paragraph printed inside a note (in note type, below the rule) but typed body, verse, blockquote or imprint and so published in the middle of the main text; 11 are false alarms (transposed boxes on `early-history-of-india-1924` p. 484; table rows typed body on `eic-first-letter-book-1600-1619` p. 194; a new section below a reference note on `periplus-erythraean-sea` p. 65; side notes set inside a paragraph on `report-past-famines-bombay-etheridge-1868` pp. 12, 36). Two earlier corrections were themselves wrong on the scan: `eic-p0023-b0007-type` typed the last paragraph of note 1 on `eic-first-letter-book-1600-1619` p. 23 as body, and `pov-0001` did the same on `poverty-and-un-british-rule` p. 25.

**Decided:** No rule: 28 of 39 (72%) is far too weak to move text out of the main text automatically, and the false alarms have four different causes (AGENTS.md §B2: if no general fix holds up, fix the books by hand). 25 anchored `set_type` → `footnote` corrections, each checked on the scan (7 books: `early-history-of-india-1924` pp. 68, 70, 150; `eic-first-letter-book-1600-1619` pp. 23, 292 (8 blocks), 436; `english-factories-india-1661-1664-vol-11` p. 186; `essays-speeches-addresses-writings-naoroji-1887` p. 161 (4 blocks, including the quotation's signature, typed imprint); `musalmans-and-money-lenders` pp. 105, 138; `religion-of-the-veda` pp. 213 (3), 303; `speeches-and-writings-naoroji-1918` p. 840), and `eic-p0023-b0007-type` removed. A retyped block joins the note above it on the page, as a new paragraph where D72 sees one. Two supporting changes: a correction may carry `replacement_keeps_lines: true` (13 of the 25: verse and a two-line signature), so the prose step that joins a note's line ends as soft wraps (`extraction/line_wraps.py`) keeps the printed lines; and D72's same-column test now counts any horizontal overlap, because a short line such as "Or consider :" above an indented verse overlapped less than half the narrower block. Replayed on the shelf, the looser test adds exactly 4 breaks, all among these retyped blocks and all printed (`eic-first-letter-book-1600-1619` p. 292 ×2, p. 436; `religion-of-the-veda` p. 213). The machine sign-off of `early-history-of-india-1924` p. 150 went stale with the retype; the page was checked again on the scan and recorded (`scan_checks/2026-11-24.json`).

**Not fixed (known and open — a table printed inside a note):** `poverty-and-un-british-rule` p. 25 (note 1's "Summary." table and its "Average, Rs. 11-13-5 per acre." line; `pov-0001` is left in place because moving only the line into the note would part it from its table), `economic-history-india-victorian-age-dutt` p. 284 (note 1's table of grants and the paragraph under it), `essays-speeches-addresses-writings-naoroji-1887` p. 440 (note †'s seed table, including b0040–b0042). A note cannot hold a table in `BookAST` today.

**Measured:** in-memory `BookAST` of the 7 changed books before and after: each of the 25 blocks now sits in the note the scan shows (labels 1, 2, *, †, ‡ as printed) and no longer in the main text; nothing else changes except one welcome side effect: in `musalmans-and-money-lenders` the orphan note block at the foot of p. 106 ("paid has amounted to …", published as an unlinked note) now joins note † across the page, which the scan confirms (p. 105 ends "The consideration"). Corpus replay: prose-below-footnote suspects 39 → 14, unlinked notes 28 → 27, notes 14,105 → 14,104, nothing regressed.

**Rejected:** a layout rule "prose below a note belongs to it" (72% on the checked suspects; it would move main text into notes on pages with transposed boxes or side notes); a new correction op to attach a block to a named note (`set_type` with the existing same-page note join already lands every case here on the right note).

**Second reader:** Gemini 4 Neon (xhigh, read-only) checked all 25 blocks on their 12 scan pages and confirmed each sits in the note the scan shows with its text unchanged, verse lines kept in all formats, the removal of `eic-p0023-b0007-type`, the 11 false alarms and 3 note tables left alone, the p. 106 join, the p. 150 sign-off (word for word on the scan) and the tests. It corrected two counts above (7 books, not 8; p. 292 ×2, not ×3; the third p. 292 break came from the D72 second-reader fix). It also found: 7 main-text paragraphs that the misplaced pieces had split across a page are whole again; in `musalmans-and-money-lenders` the cut-in margin notes printed inside notes † (p. 105 `p0105-b0008`) and ‡ (p. 138 `p0138-b0013`, `b0014`) now sit beside the main-text paragraph instead of beside the misplaced quotation (both wrong: a note cannot carry a margin note in `BookAST`; open); on `english-factories-india-1661-1664-vol-11` p. 186 (transposed boxes) the verse's first line still runs on after "with the following lines :" (open, with the D72 transposed-page class); on `eic-first-letter-book-1600-1619` p. 23 the reader model fused two printed paragraphs of note 1 into one block (open).

---

## D74 — Tiered second-reader review rule and audit/change skill updates (2026-11-24)

**Context:** Recent second-reader reviews (`2026-11-23` overnight report, `D59`, `D71`, `D72`, `D73`) repeatedly caught real compiler/renderer defects and count errors, while `D59` also showed reviewers can surface synthetic-only edge cases not present on the shelf. Meanwhile `akshara-change` lacked an explicit review step, `akshara-audit` lacked visual checks of rendered reading editions and overstated what `akshara doctor` catches for stale code, and `render_page.py` hardcoded `120 DPI` (520–564 px wide on octavo scans, too blurry for 6pt footnotes and diacritics) and defaulted output into the repo root.

**Decided:**
1. Added `AGENTS.md` §B8 establishing tiered second-reader review (mandatory on `src/akshara/` logic, `prompts/`, `schemas/`, `config/`, and multi-page/multi-book correction batches; blind to author rationale; shelf-proven / invariant defects separated from synthetic-only edge cases; 2-round cap; lightweight verification for doc-only edits, single-block scan-checked corrections, and zero-diff refactors).
2. Added Step `5c` in `.claude/skills/akshara-change/SKILL.md` pointing to `AGENTS.md` §B8.
3. Updated `.claude/skills/akshara-audit/render_page.py` with `--dpi` (default `200`, `300` when `--crop` is set), `--crop x0,y0,x1,y1` (normalized `0..1000` bbox), safe tempdir default output, and `books/<id>/book.toml` `source_pdf` fallback.
4. Updated `.claude/skills/akshara-audit/SKILL.md` to check active `run_id` and code-vs-edition freshness up front, clarify what `akshara doctor` checks, document `--dpi`/`--crop`, and include visual inspection of rendered reading outputs (`web/`, `epub/`, `print/*.pdf`, `onepage/`, `reading_edition.py`, `akshara review-plates`).
5. Updated global `verify-before-claiming/SKILL.md` with a visual-evidence check.

**Rejected:** Blanket heavyweight adversarial review on every trivial edit (causes bottleneck/rubber-stamping); adding new rules directly inside skills without updating `AGENTS.md` (violates §F Rule 2); auto-coding around every synthetic-only edge case (violates `ARCHITECTURE.md` §9 Anti-Cruft).

---

## D75 — Pipeline reliability (`P1`–`P4`, `P7`–`P8`) and provenance/scan-check integrity (`P5`–`P6`) (2026-11-25)

**Context:** Phase 2 code verification ahead of Launch 2 (`$0.00` offline audit) confirmed eight pipeline and provenance defects across paid batch collection, spend accounting, crash resume, locking, and scan-check sign-off verification:
1. **`P1` (`providers/gemini.py`):** `wait_and_collect_batch()` deleted remote batch input/output files inside `finally:`, destroying paid batch results if `files.download` failed after 4 tries, JSONL parsing failed, or the process crashed before caller persistence.
2. **`P2`–`P4` (`post_assembly_audit.py`, `hotspot_verifier.py`, `pipeline.py`):** `post_assembly_audit.py` called `release_without_spend()` on failed live calls (contradicting `D58.3`), skipped billing failed batch rows, and checked `ceiling_usd` before checking `saved_meta["complete"]` (abandoning already-paid batches on resume); `verify_existing_run_hotspots()` kept all paid crop responses only in RAM until loop end (contradicting `HARD_WON_LESSONS.md` §6.8); and `_run_selective_continuation_arbiter()` wrote `arbiter_batch_job.json` without `"complete"` and never passed `existing_shards` on resume, silently dropping shard 2+ to deterministic fallbacks.
3. **`P7`–`P8` (`core/cost.py`, `extraction/pipeline.py`):** Binary float arithmetic on `_reserved_usd` / `_spent_usd` left `1e-18` residue that could hang or trigger 1-ulp false ceilings on exact-ceiling concurrent slots; `run_extraction_pipeline()` unlinked `run.lock` in `finally:`, permitting two concurrent writers on distinct inodes in a 3-process race.
4. **`P5` (`validation/__init__.py`, `validation/apparatus_and_integrity.py`, `proofing/ledger.py`, `schemas/correction_and_proof.schema.json`):** `machine_reread` records with empty `page_text_sha256` failed open; `_SCAN_CONFIRMED_UPGRADES` matched only `block_id` without category scoping (allowing French diacritic checks on `history-and-economics-indian-famines-loveday-1914` pp. 115 `p0115-b0004` and 148 `p0148-b0005` to silence unrelated `footnote_marker_mismatch` review items — 300-DPI crop inspection confirmed superscripts `1` and `10` are printed Appendix B endnote callouts, not resolved footnote mismatches); and `HARD_WON_LESSONS.md` §7 Law 1 omitted the `D34`/Wave-1 categories (`footnote_marker_mismatch`, `script_anomaly`, `suspected_text_omission`).
5. **`P6` (`proofing/ledger.py`, `maintenance.py`):** `proof_ledger.json` `scan_check` `verifications_sha256` values were never verified against committed `books/<id>/scan_checks/*.json` files on disk (2 of 897 entries mismatched: `early-history-of-india-1924` p. 150 benign edit drift from `D73`, and `imperial-gazetteer-of-india-vol-03-economic` p. 474 `p0474-b0019` citing `2026-11-21.json` which never contained a p. 474 check); and stale-edition mtime detection in `maintenance.py` ignored `book.toml`, `scan_checks/`, `cover.png`, and `scan_record.json`.

**Decided:**
1. **Pure module extraction under `D52` size ratchet (`wire_vetoes.py`, `hotspot_column_strips.py`):** Extracted wire-page corruption vetoes from `extraction/pipeline.py` (`3,332 -> 3,208` lines) and table column-strip helpers from `extraction/hotspot_verifier.py` (`1,574 -> 1,311` lines) with re-exports, then tightened `config/size_ratchet.json`.
2. **Paid batch persistence & cleanup (`P1`):** Removed `finally:` remote deletion in `GeminiProvider.wait_and_collect_batch()`; added `raw_output_dir` persistence and resume replay across `GeminiProvider.wait_and_collect_batches()` and all four batch callers (`pipeline.py` ×3, `post_assembly_audit.py` ×1). Remote input/output files are now deleted only after download, UTF-8 decode, JSONL parsing, and atomic local persistence all succeed.
3. **Spend accounting & crash-resume parity (`P2`–`P4`):** `post_assembly_audit.py` now checks `saved_meta["complete"]` before the pre-submit ceiling guard and routes both live and batch failures through `release_error_or_record()` (`0` direct `.release_without_spend(` calls remain outside `core/cost.py`); `hotspot_verifier.py` persists every paid block, column-strip, and apparatus crop response atomically under `evidence/raw/` and reuses saved readings on resume at `$0`; and `_run_selective_continuation_arbiter()` persists `complete`/`model`/`pair_keys`/`pair_count` and passes `existing_shards` on multi-shard resume.
4. **Fixed-point `CostLedger` & permanent `run.lock` inode (`P7`–`P8`):** `CostLedger` now tracks `_spent_units`, `_reserved_units`, and `_ceiling_units` in exact integer `1e-8` USD units (`Decimal` conversion, `ROUND_HALF_EVEN`) while keeping the public float API and JSON format unchanged; `run_extraction_pipeline()` unlocks and closes `run.lock` without unlinking it.
5. **Fail-closed hashes, category-scoped scan upgrades, on-disk hash verification & scan-check repairs (`P5`–`P6`):**
   - `validation/__init__.py` and `validation/apparatus_and_integrity.py` now fail closed whenever a `machine_reread` record has an empty or missing `page_text_sha256` (when blocks are present).
   - Added optional `confirmed_categories_by_block` to `schemas/correction_and_proof.schema.json` and `record_scan_checks()`, scoping `_SCAN_CONFIRMED_UPGRADES` strictly to the declared categories when present while preserving legacy unscoped records; updated `HARD_WON_LESSONS.md` §7 Law 1 to reflect all six non-critical categories (`orthographic_diacritic_drift`, `table_total_mismatch`, `table_blind_total_disagreement`, `footnote_marker_mismatch`, `script_anomaly`, `suspected_text_omission`) and category scoping.
   - Added `verify_ledger_scan_check_files()` in `proofing/ledger.py` (verifying file presence, on-disk `sha256(raw_bytes) == verifications_sha256`, and page/block backing for every `scan_check` entry), wired into `load_proof_ledger(..., verify_evidence_files=True)`, `akshara doctor`, and `test_committed_ledgers_are_honest`; expanded `maintenance.py` stale-edition mtime checks to include `book.toml`, `scan_checks/*.json`, `cover.png`, and `scan_record.json`.
   - Inspected all four pages at 300 DPI (`render_page.py --crop ... --dpi 300`): recorded `imperial-gazetteer-of-india-vol-03-economic` p. 474 `p0474-b0019` honestly in `scan_checks/2026-11-25.json` (replacing the unbacked `2026-11-21` reference), verified and re-recorded `early-history-of-india-1924` p. 150 `p0150-b0005` (`scan_checks/2026-11-24.json`), and category-scoped `history-and-economics-indian-famines-loveday-1914/scan_checks/2026-11-17.json` so pp. 115 and 148 honestly reopen `footnote_marker_mismatch` (`open_hotspots`: `37 -> 39`, `sections` 100% identical across all three recompiled editions, `0` stale proof pages).

**Rejected:** Blindly re-hashing `imperial-gazetteer-of-india-vol-03-economic` p. 474 against `2026-11-21.json` (the file had no p. 474 entry); reordering `flock(LOCK_UN)` before `unlink()` on `run.lock` (still racy across 3 processes); removing `footnote_marker_mismatch`, `script_anomaly`, or `suspected_text_omission` from `_SCAN_CONFIRMED_UPGRADES` without owner sign-off (would reopen 140 scan-confirmed compositor/glyph/duplicate-leaf items across 25 books, whereas category scoping cleanly closes the cross-category bug while preserving all 140 genuine confirmations).

---

## D76 — Milestone 2: Output-First Compiler & Renderer Quality Hardening, Internal Index Hyperlinks, Content-Aware Typst Table Layout & Bucket A Corpus Counters (2026-11-25)

**Context:** Blind review of `D75` (`m1_r1_review.md`) passed with one non-blocking finding (`N1`: replaying a `P1`-cached audit batch response could re-record spend for failed rows on resume), and Phase 1–2 output-first corpus audits across all `66` compiled editions (`23,867` extracted pages, `1,320` AST tables, `14,104` footnotes) confirmed seven cross-format compiler/renderer defect classes invisible to earlier corpus counters (`$0.00` offline remediation):
1. **`A1`–`A2` (Typst same-page duplicate footnotes, microscopic `*` marks, false `[Unlinked note]` stamps):** Repeated footnote callouts on the same printed page emitted `400` duplicate `#footnote(...)` entries across `28` books (including `1` caption-after-mid-table-folio reset); EB Garamond's OpenType `sups` rendered `*` at `~1.4pt` width; and `53` editorial (`is_unlinked=False`) notes (`159` copies across `.typ`/`.html`/`.epub`) were falsely stamped `[Unlinked note]` or doubled as `Note. Note.—`.
2. **`B7` (Index runs & `kind="index"`):** `page_anchor` nodes broke index blocks at every printed page turn (`2,397` fragmented index blocks across `.typ`/`.html`/`.epub`), and `43` of `44` index sections across `42` books carried `kind="backmatter"` instead of `"index"`.
3. **`B11`–`B13`, `P9` (Typography, Bold, EPUB font subsetting/RTL, One-Page link & deterministic builds):** `_INLINE_STANZA_START_RE` fused numbered list paragraphs (`"3.\n..."`); post-reading heading skips (`570` across web/Hugo) escaped `BookAST` checks; `_title_case_capitals` lowercased single-letter designators (`Appendix a`); printer spacing remained unclosed in table cells and across `[[FOLIO:]]`; `<b>` rendered as italic in Typst/HTML; RTL runs lacked `<bdi dir="rtl">` + Hebrew fallback font; EPUB backlink `↩` was missing from `EBGaramond.ttf` and `nav.xhtml`/`data-n` glyphs were omitted from WOFF2 subsets; `#side-note` lacked `sticky: true`; narrow `<400px` plates upscaled to full width; consecutive `page_anchor` `#pm` marks collided; `...` stayed three ASCII periods in Typst; `web/index.html` omitted the One-Page HTML download; and PDF/EPUB rebuilds varied by wall-clock timestamps and random temp staging dirs.
4. **`D6` (Internal index links):** Index folios were hyperlinked only on Web/Hugo, leaving EPUB 3, One-Page HTML, and Typst Print PDF index entries plain text.
5. **`B1` (Print PDF table column overprinting):** Typst `table(columns: N)` crushed `103` pages across `18` books (`127` total text-overlap pages including `5–7`-column `8.4pt` portrait tables) when unbreakable cells exceeded `4.2in` portrait or `7.2in` landscape text widths.

**Decided:**
1. **`N1` idempotent audit failure billing (`extraction/post_assembly_audit.py`):** Persist `billed_recorded` and `billed_batch_jobs` in `raw_responses/<key>.json` so `P1` cached batch replays never double-bill failed rows while genuinely new jobs still record spend (`394a170`).
2. **12 new Bucket A corpus counters (`validation/assembly_integrity.py`, `validation/compiled_edition.py`, `validation/corpus_replay.py`):** Added lower-is-better replay metrics covering escaped pseudo-tags, Typst same-page duplicate footnotes, false unlinked note stamps, notes starting with their own label, fragmented index blocks, post-reading heading skips, paragraphs split by tables, transposed upright IR pages, plate-caption overlaps, and Print PDF table/text/offpage overlaps (`fa02af0`).
3. **Footnote dedup, `*` glyph, and `is_unlinked` fidelity (`compiler/render_typst.py`, `compiler/reading_html.py`):** Track `emitted_on_page` per printed page (evaluating table captions before body rows so mid-table `[[FOLIO:]]` turns never reset caption dedup), render `*` in `#super` via non-typographic `super(typographic: false, size: 0.92em, baseline: -0.06em, "*")` (legible `>= 2.6pt` width with zero vertical bbox overlap), and restrict `[Unlinked note]` stamps strictly to `is_unlinked=True` while suppressing redundant `Note. Note.—` (`4589dbe`, `ae13792`; `typst_duplicate_same_page_footnotes`: `400 -> 0`, `false_unlinked_note_stamps`: `159 -> 0`).
4. **Unbroken index runs & `kind="index"` (`compiler/render_typst.py`, `compiler/reading_html.py`, `compiler/book_ast.py`, `compiler/chapter_map.py`):** Keep `page_anchor` transparent inside `index_entry` runs (`fragmented_index_blocks`: `2,397 -> 921`, `0` page-turn breaks remaining; remaining `921` are `297 × 3` alphabetical letter headings plus `10 × 3` embedded tables/stray blocks) and infer `kind="index"` (preserving `"INDEX TO CONTENTS."` as `"frontmatter"`; `43` sections across `42` books updated, `0` other `BookAST` changes across all `66` books; `c9b42ce`).
5. **Typography, Bold, EPUB/RTL, Web download link & deterministic builds (`compiler/reading_edition.py`, `compiler/heading_levels.py`, `compiler/reading_html.py`, `compiler/house_type.py`, `compiler/render_epub.py`, `compiler/render_onepage.py`, `compiler/render_typst.py`, `compiler/web_helpers.py`, `compiler/render_web.py`):** Rebased post-reading heading levels (`post_reading_heading_skips`: `570 -> 0`), preserved single-letter uppercase designators (`Appendix A`), fixed stanza regex & printer spacing (closing only `[!?;:]` in table cells without quote curling, quote-space stripping, or closing spaced `? <token>` doubt marks, preserving all ditto marks and feet/inches across all 66 books), normalized true three-dot prose/apparatus ellipses (`(?<!\.)\.{3}(?!\.) -> …`) inside `reading_edition.py` while leaving `....`+ and table/TOC/index/list dot leaders untouched (`0` cross-format `…` divergences across all `66` books, `AGENTS.md` §D3), enabled real EB Garamond Bold (`wght=700`) and `<bdi dir="rtl">` + `Noto Serif Hebrew`, switched backlinks `↩ -> ↑` and included `nav.xhtml`/`data-n` in WOFF2 subsetting, capped `<400px` plates, added `sticky: true` on `#side-note`, collapsed consecutive `#pm` folios, exposed One-Page HTML on `web/index.html`, and pinned deterministic PDF/EPUB timestamps & staging dirs (`55c8c68`, `972b864`).
6. **Internal `#page-N` index hyperlinks (`compiler/index_links.py`, `compiler/reading_html.py`, `compiler/render_epub.py`, `compiler/render_onepage.py`, `compiler/render_typst.py`):** Emit unique `#page-N` anchors and linkify index folios across One-Page HTML, EPUB 3 (2-pass emitted-anchor filter), and Typst Print PDF (`#pg-anchor(n)` + `#link(<page-n>)`, filtered to emitted labels and excluded from repeated `table.header`/`#footnote`; `48997d6`).
7. **Content-aware Typst table layout (`compiler/render_typst.py`):** Measure per-column unbreakable/preferred `em` widths across `colspan`/`rowspan` (honoring Unicode UAX #14 `LB13` non-breaking space-before-punctuation clusters such as `"Wheat ......"`), choose portrait (`6×9in`), standard landscape (`9×6in`, `0.6in` margins), or archival fold-out broadside (`10–24in × 8.5in` at readable `6.2pt`), emit proportional `fr` tracks when wrapping, enable `hyphenate: true`, and adapt `#pm` outer margins on wide pages (`30269b0`). Across all `66` compiled books (`$0.00` spend, tracked spend `$293.5413`), `print_pdf_table_overlap_pages`: `103 -> 2` (`0` real table overlaps across all `1,320` tables; the `2` remaining are damaged-leaf inline `#pm` pairs in `english-factories-india-1622-1623-vol-02`), `print_pdf_text_overlap_pages`: `127 -> 14`, `print_pdf_offpage_pages`: `0`. Before/after PNGs visually inspected for `madras-iii` p. 17, `gaz-03` p. 384, `people-of-india` p. 464, `early-history-of-india-1924` p. 267, `etheridge-1868` p. 178, and `efi2` p. 317 (`max_x1 = 380.45pt` inside `432pt`). Tightened `config/size_ratchet.json` (`book_ast.py` `2,603 -> 2,601`, `render_web.py` `1,453 -> 1,445`).

**Second reader (Round 1, Claude Opus 5.5, `m2_r1_review.md`):** Found two blocking defects — `B1` (`curl_straight_quotes` + full `close_printer_spacing` on table cells corrupted `215+` ditto-mark cells across `13` books, `10` feet/inches cells, and `3` spaced `? <figure>` doubt-mark cells) and `B2` (`... -> …` lived only in `render_typst.py`, breaking `AGENTS.md` §D3 across `58` books and rewriting `....`+ table dot leaders). Both were fixed in `972b864` (plus the UAX #14 `LB13` dot-leader width guard in `render_typst.py`), verified by whole-shelf `66`-book reading-layer diff (`0` ditto/feet-inches/doubt-mark suspects; `0` cross-format `…` divergences across all `66` books) and affected-book recompilation.

**Rejected:** Gating Milestone 3 upstream AST/IR defects (`ast_escaped_pseudo_tags`, `ast_notes_starting_with_own_label`, `suspected_paragraphs_split_by_table`, `ir_transposed_upright_pages`, `ast_plate_caption_overlaps`) as hard blockers inside `validate_compiled_edition()` before Milestone 3 fixes them (would block editions on compilation); running `curl_straight_quotes` or quote-space closing on table cells (`B1`); converting `... -> …` inside a single renderer or inside table/TOC/index/list dot leaders (`B2`); scaling `*` via `size: 1.5em` inside typographic `#super` (inflated PDF span boxes to `12.9–16.8pt` and introduced `300+` vertical footnote overlaps before being replaced with `super(typographic: false, size: 0.92em, baseline: -0.06em, "*")`); shrinking 25–40 column archival fold-out tables to unreadable sub-4pt text on `9in` sheets instead of archival broadside fold-out pages.

---

## D77 — Milestone 3: Frozen Scan-Confirmed Assembly Answer Key & Offline Scorer (`benchmarks/assembly_key/`) (2026-11-25)

**Context:** Ahead of upstream `BookAST` / compiler assembly fixes (plate caption pairing, rotated fish plates, horizontal spread tables, footnote-embedded tables/diagrams, footnote continuation & reading order, transposed upright IR bboxes, cross-page paragraph splits, compound/spurious callouts, multi-column list ordering, fused index entries, and Appendix B endnote linking), Akshara lacked a frozen, scan-confirmed, $0 offline benchmark measuring both positive defect resolution and leave-alone regression safety across real freshly assembled books (`D38` Gate E1/E2 discipline).

**Decided:**
1. **Frozen scan-confirmed Assembly Answer Key (`benchmarks/assembly_key/manifest.json` + `spreads/*.json`):** Froze **47 visually inspected spreads across 23 books** (`68` rendered `.originals.pdf` page scans verified visually; every spread marked `status: "adjudicated"` per `HARD_WON_LESSONS.md` §5.9):
   - **37 positive defect spreads (`polarity: "positive_fix"`):** covering `plate_caption_pairing` (6), `rotated_plate_orientation` (1), `margin_note_anchoring` (1), `horizontal_spread_table` (2), `footnote_continuation` (2), `footnote_embedded_content` (8), `transposed_upright_bboxes` (4), `table_row_collapse` (1), `footnote_reading_order` (1), `paragraph_split_by_table` (1), `severed_cross_page_paragraph` (2), `verse_stanza_boundary` (1 — already fixed in `D76`), `spurious_callout_linking` (1), `fused_index_entries` (1), `section_boundary_part_divider` (1), `multicolumn_list_order` (1), `compound_footnote_callout` (1), `footnote_label_and_linking` (1), and `appendix_endnote_linking` (1).
   - **10 leave-alone regression guards (`polarity: "leave_alone"`):** covering genuine sideways rotated pages (`leave_alone_sideways_page`, 2), genuine 2-column continuous/continuation footnotes (`leave_alone_twocol_footnote`, 2), text-only facing plate descriptions (`leave_alone_facing_plate_prose`, 1), notes legitimately printed above or between tables (`leave_alone_note_near_table`, 2), prose-explained inline table legend marks (`leave_alone_inline_legend_marks`, 1), authentic printed mid-sentence cross-heads (`leave_alone_printed_crossheads`, 1), and cleanly paired below-captions (`leave_alone_below_captions`, 1).
2. **Declarative `$0` offline scorer & CLI (`src/akshara/validation/assembly_key.py`, `src/akshara/core/cli_parser.py`, `src/akshara/cli.py`):** Implemented 14 reusable declarative assertion primitives (`figure_caption_contains`, `page_figures_all_captioned`, `figure_crop_orientation`, `node_present`, `node_absent`, `nodes_distinct`, `margin_note_anchored`, `footnote_check`, `footnote_order_on_page`, `callout_linking`, `table_check`, `list_items_order`, `page_geometry_check`, `section_not_ending_with_heading`) with zero hardcoded `book_id` slugs and zero `akshara.providers` imports. Each book is assembled fresh in memory via `prepare_post_correction_blocks` + `build_book_ast` + `build_reading_edition` (cached per book and parallelized across worker processes), exposed via `uv run akshara benchmark --assembly-key [--check] [--save-snapshot <path>]`.
3. **Offline tests & baseline scorecard (`tests/validation/test_assembly_key.py`):** Added schema validation, synthetic unit tests covering all 14 assertion primitives and polarity/CLI exit-code semantics (always running in CI), plus a live-corpus gate whenever canonical `workspace/runs/` is present locally. Baseline scorecard at `D77` (`$0.00` spend): `leave_alone`: **10/10 PASS** (`0` failures); `positive_fix`: **1/37 PASS** (`lays-p0075-0076-numbered-stanza-boundary`), **36/37 EXPECTED_OPEN**, `0` unexpected failures (`ok: true`).

**Second reader (Round 1, Claude Opus 5.5, `m3_r1_review.md`):** Found three blocking defects in the Answer Key plus six actionable accuracy refinements:
- **B1 (`figure_caption_contains` geometric pairing):** Added `bbox_region: [x0, y0, x1, y1]` center-point filtering (verified against live AST `[x0, y0, x1, y1]` normalized coordinates) and anchored all 6 multi-figure plate spreads (`palas-p0101`, `palas-p0103`, `madras2-p0017`, `madras2-p0034`, `madras3-p0344`, `mrm-p0103`), eliminating baseline false passes on shifted captions (`palas-p0101` & `palas-p0103` now fail `5/5` at baseline) and adding mutation tests proving caption permutations fail.
- **B2 (`palas-p0103` diplomatic spelling):** Confirmed on 300-DPI scan crop that PLATE XXXI prints `"The Ramgaya image inscription of Mahendrapāla.—The year 8."` (no hyphen or macrons on `"Ramgaya"`); updated the spread assertions to `"Ramgaya"` (`AGENTS.md` §D4) and queued `"Rām-gayā" -> "Ramgaya"` for Milestone 4.
- **B3 & N3 (`_node_searchable_plain` doubling & `poi-p0438-0439`):** Stopped concatenating `tagged_text` and `plain_text` in `_node_searchable_plain` and switched `poi-p0438-0439` fragment checks to lookaround regexes `TURKO-IRA(?!NIAN)` and `(?<!IRA)NIAN TYPE\.?` so validly rejoined `"TURKO-IRANIAN TYPE."` passes.
- **N1, N4, N5, N6, N7:** Added `expected_baseline_passing_indices` per-assertion regression ratcheting and `stale_expected_open` reporting (`dutt-victorian-p0146-0147` `[1]`, `lajpat-rai-p0081` `[1]`, `loveday-p0155-0160` `[0]`); allowed `table_check` `exact_table_count: 0`; updated `palas-p0101` for its 5 printed image regions (2 Bodh-Gayā companion strips, `max_empty_captions: 1` so both 4-figure merged and 5-region paired assemblies pass); corrected `etheridge-p0170` scan evidence; and allowed standalone 1-node part-divider sections in `section_not_ending_with_heading`. (`N2` AST `crop_orientation` emission stays deferred to Milestone 4 so `src/akshara/compiler/` remains untouched in Phase 3.)

**Rejected:** Hardcoding book-ID checks or book-specific regexes inside `src/akshara/validation/assembly_key.py` (violates `D38` anti-hack gate); scoring stale pre-compiled `library/*/book_ast.json` snapshots instead of fresh in-memory `BookAST` assembly (would hide compiler regressions until full recompile); marking agent-inspected spreads as `human_verified` (`HARD_WON_LESSONS.md` §5.9); or failing CI on the 36 `EXPECTED_OPEN` spreads before Milestones 4–5 land their fixes.

---

## D78 — Milestone 4: Master Compiler, Dataset, Normalization & Scan-Verified Bucket C Fixes (`$0.00` Offline) (2026-11-25)

**Context:** Against the frozen 47-spread Assembly Answer Key (`D77`, base `c73c559`) and the 66-book library baseline (`23,867` extracted pages, `1,320` tables, `14,104` footnotes), Milestone 4 targeted every upstream master `BookAST`, dataset parser, normalization, and single-book Bucket C defect class addressable offline at `$0.00` API spend while enforcing `D52` size ratchets, Zone A/B isolation, `D38` multi-book generality, and `AGENTS.md` §D4 diplomatic fidelity.

**Decided:**
1. **Dataset numeric & table-parser guards (`2e9511c`, `1a9ab07`; `B3`–`B5`):** Extracted `validation/colonial_numbers.py` and `validation/table_visuals.py` from `validation/tables.py` (`1,950 -> 1,562` lines, pure refactor first), then guarded dual-dated year spans (`1899-1900`), comma-space numeric lists (`1, 2, 3`), and blank-stub two-up table layouts without losing genuine colonial figures.
2. **Geometric plate-caption pairing, plate credits & figure crop orientation (`2e30736`, `343d377`; `B2`, `B6`, `R1-N2`):** Extracted `compiler/plate_figures.py` from `compiler/book_ast.py` (`2,601 -> 2,371` lines), paired multi-figure plates geometrically by bbox proximity/containment (resolving `palas-p0101`, `palas-p0103`, `madras2-p0017`, `madras2-p0034`, `madras3-p0344`, `chi1-p0008`), distinguished printer/photographer plate credits from prose captions, and emitted resolved `crop_orientation` on AST figure nodes while honoring vertical/sideways caption orientation (`madras3-p0377-0382`, leave-alone `mrm-p0103` & `poi-p0634` intact).
3. **Compile-time transposed upright IR bbox repair (`7287023`; `B8`):** Repaired page-local `[y0, x0, y1, x1]` transposed bboxes on upright pages inside `prepare_post_correction_blocks()` without mutating raw `ir/blocks.json` (`D1`), resolving all 4 transposed-bbox spreads (`ehi-p0484`, `efi11-p0186`, `gaz04-p0409`, `periplus-p0311`) while sparing genuine sideways pages (`eic-p0194`, `gaz04-p0134`) and tall two-column pages (`ehi-p0132`).
4. **Mid-sentence table deferral, part dividers, 2-column lists, syntactic continuation & index seams (`a7b41d9`; `B9`, `B10`, `D51` refinement):** Deferred mid-sentence tables past open paragraphs (`dutt-victorian-p0146-0147`), pulled trailing part dividers out of preceding sections (`lajpat-rai-p0081`), reordered side-by-side two-column list blocks (`gaz01-p0205`), rejoined syntactically incomplete capitalized continuations (`akbar-aurangzeb-p0057-0058`), and split fused index entries/seams (`periplus-p0305`; `book_ast.py -> 2,365`, `render_web.py -> 1,441`).
5. **Wrapped doubled note labels, compound callouts, escaped pseudo-tag gate & table `?` marks (`fbc467e`):** Stripped inline-wrapped doubled note labels (`loveday-p0083`, `ast_notes_starting_with_own_label -> 0`), split compound table/prose callouts (`gaz01-p0557`), gated `escaped_html_pseudo_tag` inside `validate_compiled_edition()` (`ast_escaped_pseudo_tags -> 0`), and preserved printed `?` doubt marks inside tables (`book_ast.py -> 2,364`).
6. **Normalization cleanup (`c6ebe9a`, triage §4):** Removed/repaired dead and harmful normalization rules (binder space, spelled-fraction mangling, `<br>` handling, leading-star, colon split, leader-ledger), shrinking `extraction/normalize.py` `1,305 -> 1,169` (`-136` lines) while preserving `naoroji-p0587` inline legend marks.
7. **Row-major two-column note grids, cross-page footnote/margin anchor guards & inline diagrams (`1bb4384`):**
   - `validation/apparatus_and_integrity.py` (`order_two_column_page_footnotes`): restored ascending printed numerical order for contiguous unique-integer row-major footnote grids (`len >= 4`), backed by `D38` 4-book scan confirmation (*Khan* p. 38, *Pālas* pp. 55 & 57, *Max Müller* p. 125, *Modern Religious Movements* p. 240 — fixing 40 pages across 8 books while leaving `ehi-p0132` and `ehi-p0304` untouched).
   - `compiler/margin_notes.py` (`map_margin_notes`): resolved conflicting `margin_anchors` by geometry and overrode distant (`>= 40`, uncontained) hallucinated anchors when a same-page carrier strictly contains the margin note (`poi-p0243-0244`, `gaz-01` p. 153, `gaz-04` p. 533, `eic` p. 159).
   - `compiler/section_notes.py` (`assemble_global_footnotes`): guarded cross-page `explicit_parent_by_cont` links against jumping over a newer note started on the current page or attaching past an open trailing note (`ehi-p0062-0063`, preserving `D71` sub-notes).
   - `compiler/plate_figures.py` (`is_decorative_printer_ornament`): added `diagram` to the allowlist so technical diagrams (`madras1-p0167-0168` steel-punch diagram) are never dropped as printer ornaments (`+1` figure across the 66-book shelf).
8. **Bucket C chapter maps & 300/600-DPI scan-verified canonical corrections (`fb9a3b7`):**
   - Added `chapter_map.json` for `eic-first-letter-book-1600-1619` (`139 -> 11` sections, `0` lowercase starts, `1,270` index entries in Index) and `essays-speeches-addresses-writings-naoroji-1887` (`30` sections, `0` lowercase starts, `300/300` index entries in Index).
   - Applied 300/600-DPI scan-verified `books/<id>/corrections/canonical.json` fixes across 18 books (45 scan PNGs + cropped plate WebPs inspected), including *Madras Vol. III* fish plate raw boxes (`pp. 379, 382`), *Naidu* p. 450 `&lt;small>` removal, *Pālas* p. 103 diplomatic `Ramgaya`, *Loveday* p. 83 `<i>(c)</i>`, *Naoroji 1887* pp. 17/76/254 (`†` note split + 600-DPI chittak fractions `14 5/16` & `17 7/8`), *EIC* pp. 94/184/428 (`łłe`, footnote 4 split, precedence superscripts), *Gazetteer Vol. III* p. 171 building-materials stub, *Etheridge* pp. 32/111 cut-in `*` notes, *Farquhar* p. 152 & *EFI Vol. 6* p. 214 note labels, and verified mojibake/glued-word fixes (`efi10` p. 307, `efi11` p. 84, `gaz01` pp. 53/361/521, `ehi` p. 473, `gaz04` p. 562, `lajpat` p. 334, `travels` p. 161, `mughal` p. 50).
   - Refreshed two category-scoped `scan_checks/2026-11-25-m4.json` entries via `akshara record-scan-checks` after 300-DPI re-inspection (`early-history-of-india-1924` p. 473 bare `Kabul`; `early-travels-in-india-1583-1619` p. 161 printer-omitted callout `2`).
9. **Validation replay parity & sideways footer geometry (`2a5e344`):** Switched `validation/corpus_replay.py` from bare `apply_book_corrections()` to `prepare_post_correction_blocks(..., pages=pages)` so corpus replay evaluates the exact compile-time repaired blocks (`ir_transposed_upright_pages`: `17 -> 0`), and refined `_is_transposed_footnote_page()` in `validation/assembly_integrity.py` to recognize thin side-by-side sideways footer strips (`6/6` newly recognized pages across `23,867` pages are genuinely `rotated_cw_90`/`rotated_ccw_90`, eliminating the 2 sideways false positives on `eic` p. 194).
10. **Full 66-book offline recompile, shelf/status refresh & Assembly Key promotion (`0215c99`):** Recompiled all `66/66` editions offline (`$0.00` API spend; tracked total spend unchanged at `$293.5413`), rebuilt shelves & `CATALOG_STATUS.md`, tightened `config/size_ratchet.json`, and promoted all **24** newly-passing Milestone 4 spreads in `benchmarks/assembly_key/spreads/*.json` (`stale_expected_open_count: 24 -> 0`).

**Second reader (Round 1, Claude Opus 5.5, `m4_r1_review.md`):** Confirmed the pure refactors (`2e9511c`, `2e30736`), Zone A isolation, `18` dataset CSV diffs, `17` transposed-bbox repairs (`0` leave-alone hits), re-cropped `madras-iii` fish plates, and all 6 gates, and caught three blocking defects (`B1`–`B3`), all fixed offline (`$0.00`) and verified in live published outputs:
- **B1 (`454dc7b`, `efi-06` p. 214 doubled callout):** Removed the redundant `m4-p0214-b0006-callout-2` correction (which appended a second `<sup>2</sup>` to a heading that already ended in `<sup>2</sup>`), keeping `m4-p0214-b0009-fn2`; verified single callout `1690).2` in `book_ast.json`, Markdown, and `pdftotext` of Print PDF, and `0` back-to-back duplicate note callouts across all `66` `book_ast.json` files.
- **B2 (`c7b4c8f`, `proofing/corrections.py` `set_text` hyphen overrides vs `line_wraps` replay):** Added `_shield_set_text_wrap_overrides()` / `_unshield_set_text_wrap_overrides()` in `prepare_post_correction_blocks()` so hyphenations or joins explicitly introduced by a `set_text` correction (relative to the raw block's `plain_text`) are shielded across `resolve_book_line_wraps()` and filtered out of replayed `ir/line_wraps.json` sites, while genuine line-end soft-wraps in other `set_text` blocks (`experi-ence`, `inter-teinemt`, `re-pairinge`, `dar-\nppaṁ`) still resolve normally. A 66-book sweep confirmed all **7** previously overridden `set_text` hyphen corrections (`early-travels` p. 161 `Can-Channa`, `mughal-administration` p. 50 `village-life`, `englands-debt` p. 334 `North-West`, plus pre-existing `famines-and-land-assessments` p. 81 `newly-created` and `musalmans-and-money-lenders` pp. 17/19/28 `prairie-like`/`ever-pressing`/`open-air`) now land in published `book_ast.json` and Markdown; refreshed `early-travels` p. 161 `proof_ledger.json` via `akshara record-scan-checks`.
- **B3 (`634ec70`, `core/tags.py` dual-year cue heuristic regression):** Removed `_DUAL_YEAR_DATE_CUE_RE` and the single-book cue-word branch from `_separate_mixed_fractions_tight()` (adding `lakhs?|crores?` to `_MEASUREMENT_UNIT_AFTER_RE` and a regression test for `from 103 to 180<fraction>1/2</fraction> lakhs` -> `180 1/2 lakhs`), handled `east-india-trade-17th-century-khan` PDF p. 267 (`13th January 1703/4`, 300-DPI verified on `khan_p267_17034.png`) via scan-verified `canonical.json` + `scan_checks/2026-11-25-m4.json`, confirmed `0` unintended `parse_tagged_text` diffs vs `c73c559` across all `231,319` non-empty raw IR blocks (`84,334` containing inline `<` tags), and recompiled all `8` affected books (`efi-06`, `early-travels`, `mughal-administration`, `englands-debt`, `famines-and-land-assessments`, `musalmans-and-money-lenders`, `speeches-and-writings-naoroji-1918`, `east-india-trade-17th-century-khan`) + shelves (`web/search_index.json`, `book_ast.json`, TEI, HTML, and Markdown verified for `180 1/2 lakhs` and `13th January 1703/4`).

**Second reader (Round 2, Claude Opus 5.5, `m4_r2_review.md`):** Confirmed `B1` and `B3` resolved across all formats and all 7 `B2` targets landed, and caught one remaining blocking defect (`R2-B1`: page-wide inline witness budget in `resolve_book_line_wraps()` leaked margin-note/other-block line-end wraps into different blocks on the same page, overriding scan-checked printed mid-line hyphens `Chandra-gupta` on `early-history-of-india-1924` `p0338-b0005` and `Brahma-kshatra` on `p0483-b0007`, while `prior_reeval` re-hyphenated `Ballālacharita -> Ballāla-charita` on `p0483-b0007`; Round 1 `D78` had misdescribed `Chandra-gupta`/`Brahma-kshatra` as soft-wraps). Fixed offline (`$0.00`) along with four owner-approved non-blocking cleanups:
- **Pure D52 refactor (`ec397ae`):** Extracted static compound/affix lexicons from `extraction/line_wraps.py` into `extraction/line_wrap_lexicons.py` (`line_wraps.py`: `1,273 -> 674` lines; `files_over_budget_count`: `8 -> 7`, `config/size_ratchet.json` tightened).
- **`R2-B1` (`1e98238`):** Scoped `prior_wrap_sites` inline witness budgets strictly by `(page_number, block_id)`, subtracted block-owned prior wrap sites from the page-level OCR witness budget so one block's wrap never leaks onto another block, and skipped `prior_reeval` re-hyphenation on `locked_text_block_ids` (`set_text` blocks). Shelf-wide replay across all `66` books (`231,569` blocks) restored **10** scan-verified printed mid-line hyphens (`early-history-of-india-1924` pp. 45, 338, 350, 353, 483, 536 including `Chandra-gupta`, `Brahma-kshatra`, `Ballālacharita`, `Gaṅgai-koṇḍa`; `india-what-can-it-teach-us` pp. 251, 259, 262 `Gṛihya-sûtras`; `journey-from-madras-vol-i` p. 38 `Sát-ghadam`), left `610/614` applied `set_text` blocks 100% verbatim (the only 4 differing are the verified line-end wraps `experi-ence`, `inter-teinemt`, `re-pairinge`, `dar-\nppaṁ`), and refreshed `early-history-of-india-1924` p. 45 bare `Meghavarna` via 300-DPI scan check (`scan_checks/2026-11-25-m4-r3.json`).
- **Part dividers across epigraph leaves (`61bb78e`):** Generalized `pull_back_preceding_part_divider()` in `compiler/page_furniture.py` (zero `book_id` branches) to pull back across a standalone epigraph/quotation leaf (`epigraph`/`blockquote`/`verse`) onto an immediately preceding standalone Part/Book half-title leaf; across all `66` books this moves `englands-debt-to-india-lajpat-rai-1917` `PART FOUR` (p. 283 + p. 284 epigraph -> `CHAPTER IX`) and `PART FIVE` (p. 301 + p. 302 quotes -> `CHAPTER X`) with `0` false positives.
- **Duplicate adjacent callout guard (`2ab9491`):** Added `find_duplicate_adjacent_callouts()` in `validation/assembly_integrity.py`, wired `ast_duplicate_adjacent_callouts` into `validation/corpus_replay.py`, and gated `duplicate_adjacent_callout` in `validation/compiled_edition.py` (`0` across all `66` books).
- **Book corrections (`5ad733e`):** Normalized `east-india-trade-17th-century-khan` p. 288 fn 3 (`13th Jan. 1703/4.`, 300-DPI verified on `khan_p288_fn3.png`), removed dead contradictory correction `scan-check-2026-11-17-p0139-b0005` in `judicial-revenue-systems-india-rammohun-1832` (preserving diplomatic `1839-10`), and preserved verified margin-note line-end wraps on `comprehensive-history-india-v1` p. 390 (`Special proviso`) and `imperial-gazetteer-of-india-vol-03-economic` p. 90 (`Harvesting.`); recompiled all `8` affected books and rebuilt shelves.

**Measured (66-book shelf & Assembly Key):**
- **Assembly Answer Key (`uv run akshara benchmark --assembly-key --check`):** `11/47 -> 35/47 PASS` (`+24` newly promoted spreads; `25/37` `positive_fix` PASS, `10/10` `leave_alone` PASS, `12/37` `EXPECTED_OPEN`, `0` stale, `0` regressions).
- **66-book `BookAST` counts (`43/66` books changed counts):** `sections` `1,309 -> 1,185` (`-124`), `nodes` `116,612 -> 116,970` (`+358`), `paragraphs` `47,827 -> 47,671` (`-156`), `figures` `888 -> 889` (`+1`), `captioned_figures` `689 -> 707` (`+18`), `tables` `1,320 -> 1,318` (`-2`, multi-page EIC tables stitching intact once false letter-section splits were removed), `footnotes` `14,104 -> 14,111` (`+7`), `margin_notes` `14,463 -> 14,460` (`-3`), `index_entries` `36,565 -> 37,192` (`+627`).
- **66-book corpus replay diff vs pre-M1 `corpus_before.json` (`0` regressions):** `suspected_dead_body_callouts` `75 -> 64` (`-11`), `suspected_prose_below_footnotes` `14 -> 13` (`-1`), `suspected_severed_paragraphs` `3 -> 2` (`-1`), `unlinked_ast_footnotes` `27 -> 26` (`-1`); Bucket A counters: `ir_transposed_upright_pages: 0`, `ast_escaped_pseudo_tags: 0`, `ast_notes_starting_with_own_label: 0`, `false_unlinked_note_stamps: 0`, `post_reading_heading_skips: 0`, `typst_duplicate_same_page_footnotes: 0`, `print_pdf_offpage_pages: 0`, `print_pdf_table_overlap_pages: 2`, `print_pdf_text_overlap_pages: 13`, `ast_plate_caption_overlaps: 9`, `suspected_paragraphs_split_by_table: 15`; Zone A hygiene: `0` hardcoded book IDs, `0` book-specific compiler literals, `0` Zone A provider imports.

**Deferred to Milestones 5–6 (`12` `EXPECTED_OPEN` spreads):**
- `D1` footnote-embedded tables/diagrams (8): `ehi-p0451`, `ehi-p0483`, `ehi-p0505`, `naoroji-p0197`, `naoroji-p0440`, `dutt-victorian-p0284`, `musalmans-p0088`, `musalmans-p0147`.
- `D2` horizontal spread tables (2): `poi-p0438-0439`, `etheridge-p0040-0043`.
- `D5` Appendix B endnote linking (1): `loveday-p0155-0160`.
- `E1` Appendix B table row collapse (1): `naoroji-p0074`.

**Rejected:** Suppressing mid-page cut-in footnotes globally in `find_prose_below_footnotes` (Etheridge pp. 12/32/36/111 remain transparently reported rather than hidden); mutating raw `ir/blocks.json` to repair transposed bboxes (`D1` run-evidence immutability); lowering `D38` multi-book thresholds for one-book layout guesses (handled declaratively via scan-verified `canonical.json` and `chapter_map.json` instead).

---

## D79 — Milestone 5: Bucket D Schema Redesigns (Footnote Containers, Horizontal Spread Tables, Hierarchical Index Trees, Back-of-Book Endnotes & D4 Scan-First Gate) (`$0.00` Offline) (2026-11-25)

**Context:** After `D78` (base `90f0da3`, `35/47` Assembly Key spreads passing), 11 of the 12 remaining `EXPECTED_OPEN` spreads — plus hierarchical index trees across indexed books — required additive `BookAST` schema and cross-format renderer support (`D1`–`D5`) spanning all eight published formats (`book_ast.json`, Web, Hugo, EPUB 3, One-Page HTML, Archival Markdown, TEI P5 XML, Typst Print PDF) plus dataset exports, at `$0.00` API spend under `D38`, `D52`, and `AGENTS.md` §D3–§D4.

**Decided:**
1. **Pure `D52` pre-redesign module extractions (`cf6b4bd`):** Extracted `compiler/section_slicing.py` from `compiler/book_ast.py`, `compiler/web_assets.py` from `compiler/render_web.py` (`1,441 -> 964` lines, dropping off the over-budget list), and `compiler/typst_template.py` from `compiler/render_typst.py` (`-> 720` lines) with zero AST/behaviour changes, tightening `config/size_ratchet.json` (`files_over_budget_count`: `7 -> 6`, `book_ast.py` tightened to `1,528` after M5).
2. **`D1` Structured footnote containers (`d544718`):** Extended `BookAST` footnotes with optional `nodes: list[dict]` (tables, figures, verses, headings, paragraphs) and `margin_notes: list[dict]` (`compiler/footnote_containers.py`), routed across all 8 renderers (`#fn-table`, `#fn-plate`, `#fn-verse`, `#fn-subhead`, `#fn-para`, `#fn-side-note` in Typst; valid `<note>` children in TEI RelaxNG; `export_table_datasets()` for footnote tables). Across the 66-book library: **21 footnote containers across 8 books** (`15` tables, `2` genealogy figures, `5` verses, `15` paragraphs, `6` headings, `7` margin notes); **8/8** `footnote_embedded_content` Assembly Key spreads promoted to `PASS`.
3. **`D2` Horizontal spread tables (`d0e3007`):** Added structural multi-panel horizontal spread stitching (`compiler/spread_tables.py`) unifying facing verso/recto and 3–4 panel fold-out tables into single `BookAST` tables (`spread_layout.kind = "horizontal_spread"`, gutter-split caption/heading joins without inventing clipped letters per `AGENTS.md` §D4, unified diplomatic/tidy CSVs, scroll-container HTML, broadside fold-out Typst PDF). Across the 66-book library: **12 horizontal spread tables unifying 27 panels across 3 independent books** (`people-of-india` 7 × 2-panel [25–30 cols], `famines-and-land-assessments` 2 × 2-panel [19–27 cols], `report-past-famines-bombay-etheridge-1868` 3 × 2–4-panel [16, 31, and 39 cols]); **2/2** `horizontal_spread_table` spreads promoted to `PASS`.
4. **`D3` Hierarchical index trees & unbroken alphabet dividers (`c91ed59`, tightened in `08ba189`):** Added `compiler/index_tree.py` building structured `subentries` trees from explicit dash (`—`/`–`) and ditto (`„`) markers, rendered recursively across Web, Hugo, One-Page HTML, EPUB 3, Markdown, TEI (`<list>`), and Typst (`#index-sub`), and kept single-letter alphabet dividers (`A`–`Z`) inside `#book-index[` / `<ul class="index">` (`#index-alpha` / `<li class="index-alpha">`). Across the 66-book library (post-Round 2): **14 indexed books** (`596` roots with subentries, `1,360` depth-1 + `7` depth-2 = `1,367` nested subentries, `0` duplicate block IDs, `0` unmarked subentries).
5. **`D4` Figure groups / shared legends — Scan-first gate (`REJECTED` under `D38`):** Rendered and visually inspected 8 source scans at 200 DPI (`people-of-india` pp. 377, 381 and `indian-shipping` pp. 67, 102 confirmed multi-figure shared legends; `journey-from-madras-vol-i` p. 64 and `vol-ii` p. 462 disproved — individual engraved `Fig 1..8` / `Fig 52..57` captions; `palas-of-bengal` pp. 105–106 disproved — 1-book gutter-split panoramic plate with individual colophon captions) plus an exhaustive 66-book sweep of multi-figure empty-caption pages (`comprehensive-history-india-v1` p. 97 non-shared). Exact corpus prevalence is **2 / 66 independent books** (`< 3` required by `D38`); no `figure_group` schema was added.
6. **`D5` Generalizable back-of-book endnote linking (`368b362`):** Added zero-slug structural endnote resolution (`compiler/endnote_links.py`) matching unresolved body callouts against backmatter/appendix note sections grouped by chapter heading and emitting `[[ENDNOTE:...]]` anchors/backlinks across all 8 renderers (`#en-anchor` / `#link` in Typst, valid `<ref target="#...">` in TEI, bidirectional links in Web/Hugo/One-Page/EPUB/Markdown). Across the 66-book library: **57/57** `history-and-economics-indian-famines-loveday-1914` Ch. I–V callouts linked to Appendix B targets (including Ch. I note 10 heading target `Letter from R. A. Peter Martin`), `0` bare callouts remaining in Loveday, **0 false positives across all other 65 books**; **1/1** `appendix_endnote_linking` spread promoted to `PASS`.
7. **Corpus-replay D1/D3 parity & Typst `#pm` margin collision fix (`fb7b7ec`, `81058b1`):**
   - `fb7b7ec`: Updated `validation/corpus_replay.py` to walk `fn.get("nodes")`, `fn.get("margin_notes")`, and `iter_index_node_and_subentries`, restoring exact parity (`ast_tables == manifest_tables == 1,312`, `ast_tables_with_total_row == 508`, `unjudged_tables_marked_verified == 0`).
   - `81058b1`: Added `<pm-mark>` vertical stacking inside `#pm` (`compiler/typst_template.py`) so same-page 2-column index turns (`while-sewing-sandals` p. 176: `319`/`320`) and same-line damaged-leaf turns (`english-factories-india-1622-1623-vol-02` pp. 126 `80`/`83`, 146 `104`/`107`) never overprint in the outer margin (`print_pdf_table_overlap_pages`: `2 -> 0`, `print_pdf_text_overlap_pages`: `13 -> 10`).
8. **Full 66-book offline recompile, shelf/status refresh & Assembly Key promotion:** Recompiled all `66/66` editions offline (`$0.00` API spend; tracked total spend unchanged at `$293.5413`; `33 machine_checked, 33 community, 0 blocked`), rebuilt `library/` shelves & `CATALOG_STATUS.md`, tightened `config/size_ratchet.json` (`book_ast.py`: `1,533 -> 1,528`), and promoted all **11** newly passing Milestone 5 spreads in `benchmarks/assembly_key/spreads/*.json`.

**Second reader (Round 1, Claude Opus 5.5, `m5_r1_review.md`):** Independently verified `D1` (21/21 footnote containers), `D5` (57/57 Loveday endnotes, 0 false positives across 65 books), `etheridge` pp. 40–43, Typst `#pm` vertical stacking, Zone A isolation, and `schemas/book_ast.schema.json` (66/66 valid), and caught three blocking defects (`B1`–`B3`) plus four non-blocking cleanups (`NB1`–`NB4`), all resolved offline (`$0.00` API spend) and visually verified:
- **`B1` + `NB3` (`08ba189`, `compiler/index_tree.py`):** Removed `_is_colon_or_list_headword()` so plain 2-space hanging-indent continuation lines inside single OCR index blocks are never split into nested `subentries` (eliminating all false subentry splits across ~17 books); kept double-ditto (`"„ „"`) entries at depth 1 as sibling subentries under their parent headword (`indian-shipping` p. 332 and `speeches-writings-sarojini-naidu` p. 483 confirmed on 220-DPI scans). Updated 66-book `D3` counts: **14 books** with `subentries` (`596` roots with subentries, `1,360` depth-1 + `7` genuine double-em-dash depth-2 = `1,367` total subentries; `0` unmarked subentries, `0` double-ditto depth-2 mis-nestings).
- **`B2` + `B3(a)` + `B3(b)` + `NB2` (`c8bb0e0`, `compiler/spread_tables.py`, `compiler/spread_gutter.py`, `validation/assembly_integrity.py`, `validation/corpus_replay.py`):**
  - Extracted `compiler/spread_gutter.py` under `D52` size ratchet (`files_over_budget_count` kept at `6`).
  - `B2`: Kept `subheader` rows preceding later `header` rows inside the top header band in `_split_headers_and_body()`, restoring `report-past-famines-bombay-etheridge-1868` `tbl-038` (pp. 184–186) to 5 aligned header rows (`A. D. 1763.` .. `A. D. 1773.`, `Prices of Grain...` | `the extent that the records furnish evidence.`, `NAMES OF DISTRICTS.`, `Ordinary Revenue.`/`Remissions.`/`Percentage.`, `Rs.`) above `I. Prant Poona`.
  - `NB2`: Guarded `should_merge_gutter_header_cells()` against identical normalized leaf unit cells (`Rs` | `Rs.`), restoring all 30 `Rs.` cells on `etheridge` `tbl-031` (pp. 174–177).
  - `B3(a)`: Tracked per-panel 2D `(colspan, rowspan)` occupancy when stitching multi-row headers (and restricted `annotate_unspanned_panel_stubs()` to panel 0), bringing all **12/12** horizontal spread tables across `people-of-india`, `etheridge`, and `famines-and-land-assessments` to exact `header_row_occupancy == column_count`; added `find_table_header_grid_overflows()` + `ast_spread_header_grid_overflows` (`0` across all 66 books) in `corpus_replay.py`.
  - `B3(b)`: Deduplicated single straddled gutter characters (`SUMMARY OF MEASUREMENTS.`, `INDO-ARYAN TYPE.`), marked physical binding-gutter lacunae diplomatically with `[…]` instead of silent fake typos (`SCYTHO-D[…]AVIDIAN TYPE.`, `SCYTHO-DR[…]IDIAN TYPE.`, `ARYO-DRAV[…]IAN TYPE.`, `MONGOLO-[…]RAVIDIAN TYPE.`, `MONGO[…]OID TYPE.`, `SUMMARY OF […]EASUREMENTS.`, `UNITED PROVINCES, BEHAR AN[…] CEYLON.`, `[E. Thu[…]N, Esquire.]`, `PROPOR-TI[…]NS OF HEAD.`, `DIMENSIONS OF […]AD.`), merged stacked multi-line header cells line-by-line (with `prev_hyphen_prefix` attestation and prefix-dedup on `tbl-044`), dropped repeated spread running headers (`APP`/`APPE` + `DIX III`/`NDIX III`), and promoted facing pre-table heading+caption pairs (`BENGAL AND ORISSA` + `(In order of Cephalic Index.)`) without heading duplication. Visually inspected fixed Typst Print PDF renders (`poi_tbl037_pdfp476.png`, `poi_tbl038_pdfp478.png`, `poi_tbl043_pdfp488.png`, `eth_tbl031_pdfp186.png`, `eth_tbl038_pdfp201.png`).
- **`NB1` (`38393b8`, `compiler/footnote_containers.py`):** Prevented standalone numeric column totals (e.g., `6,534,963` on `naoroji-1887` p. 440) and non-footnote `body` blocks from fusing onto adjacent `_as_fn_para` prose blocks.
- **`NB4` (`a810c00`, `compiler/render_typst.py`):** Deduplicated `_NOTE_RE`, `_FOLIO_RE`, and `_IDXLINK_RE` by importing them from `compiler/typst_template.py`.
- Recompiled all 53 AST-changed editions (`0` failures), refreshed `library/` shelves and `CATALOG_STATUS.md` (`nodes: 116,528`, `tables: 1,297 top-level + 15 footnote = 1,312`, `33 machine_checked / 33 community / 0 blocked`, tracked spend unchanged at `$293.5413`).

**Measured (66-book shelf & Assembly Key):**
- **Assembly Answer Key (`uv run akshara benchmark --assembly-key --check`):** `35/47 -> 46/47 PASS` (`+11` newly promoted spreads; `36/37` `positive_fix` PASS, `10/10` `leave_alone` PASS, ONLY `naoroji-p0074-appendix-b-row-collapse` left in `EXPECTED_OPEN` for Milestone 6, `0` stale, `0` regressions).
- **66-book `BookAST` counts (post-Round 2):** `sections` `1,185`, `nodes` `116,528`, `paragraphs` `47,655`, `figures` `887` (`-2`, moved into `D1` containers), `tables` `1,297` top-level + `15` footnote-embedded = `1,312` total (`== manifest_tables`), `footnotes` `14,112` (`21` containers), `margin_notes` `14,453` (`-7`, moved into `D1` containers), `index_entries` `36,836` top-level (`14` tree books, `596` roots with subentries, `1,360` depth-1 + `7` depth-2 = `1,367` nested subentries).
- **66-book corpus replay diff vs pre-M1 `corpus_before.json` (`ok: true`, `0` regressions):** `suspected_dead_body_callouts` `75 -> 6` (`-69`), `suspected_footnote_spills_into_body` `2 -> 1`, `suspected_prose_below_footnotes` `14 -> 13`, `suspected_severed_paragraphs` `3 -> 2`, `unlinked_ast_footnotes` `27 -> 25`, `files_over_budget_count` `8 -> 6`; Bucket A & M5 counters: `ast_spread_header_grid_overflows: 0`, `suspected_paragraphs_split_by_table: 9` (down from `15` in M4), `print_pdf_table_overlap_pages: 0` (down from `2` in M4 / `103` pre-M2), `print_pdf_text_overlap_pages: 10` (down from `13` in M4 / `127` pre-M2), `print_pdf_offpage_pages: 0`, `unjudged_tables_marked_verified: 0`; Zone A hygiene: `0` hardcoded book IDs, `0` book-specific compiler literals, `0` Zone A provider imports.
- **Visual verification:** Inspected rendered Typst PDF PNGs across `D1` (`ehi` pp. 451/483, `musalmans` pp. 88/147, `naoroji` pp. 197/440), `D2` (`poi` pp. 438/442/460, `etheridge` pp. 40/174/184), `D3` (`india-what-can-it-teach-us` pp. 244/253, `indian-shipping` p. 186), `D5` (`loveday` Ch. I & Appendix B), and `#pm` stacking (`while-sewing-sandals` p. 176, `efi-02` pp. 126/146), plus `8` `D4`, `5` `D1`, and `21` Round 2 source scans.

**Rejected:** Adding a `D4` `figure_group` schema for `2/66` independent shared-legend books (violates `D38`'s 3-book generality bar); nesting index entries purely by cross-node `bbox[0]` indentation without ditto/explicit markers (tilted scans produce widespread false subentry nesting); inventing gutter-clipped letters on spread-split headings/captions (violates `AGENTS.md` §D4 diplomatic fidelity); hardcoding book slugs for endnote resolution (`D5`).

---

## D80 — Milestone 6: Gated Paid Re-Reads (`E1`–`E2`) & Planted-Defect E3 "Fresh Eyes" Rehearsal (`$3.4225` Spend; Stop Gate Before Broader E3) (2026-11-25)

**Context:** After Milestone 5 (`D79`, `2301149`, `46/47` Assembly Key spreads passing), the final `EXPECTED_OPEN` spread (`naoroji-p0074-appendix-b-row-collapse`), `7` additional collapsed table/index pages (`E1`), and `famines-and-land-assessments` two-column Appendix R (`pp. 238–247`, `E2`) required selective paid `--kind experiment` vision re-reads (preserving canonical `workspace/runs/` immutability per `AGENTS.md` §D1), while `E3` required a tightly capped (`<= $1.00`) planted-defect "fresh eyes" rehearsal to measure exact Recall, Clean-Control FPR, and batch cost projections before seeking owner authorization for any broader corpus sweep.

**Decided:**
1. **`E1` — Selective re-read & scan-verified restoration of `8` damaged table/index pages (`$2.295812` spent <= `$2.50` hard cap):**
   - `essays-speeches-addresses-writings-naoroji-1887` p. 74 (`m6-e1-neon-v1`, `gemini-4-neon`, `$0.222690`): uncollapsed Appendix B table into `42` individual annual rows (`1787-88..1828-29`), preserving diplomatic `'1805 6'`, `'15,000.000'`, `'19,404.000'`, `'23.932,000'`, `'£596,528,000'`, and `'1647,983,000'`; refreshed `scan_checks/2026-11-25-m6.json` via `akshara record-scan-checks`; promoted `benchmarks/assembly_key/spreads/naoroji-p0074-appendix-b-row-collapse.json` to **`PASS`** (`47/47` Assembly Key PASS, `0` expected_open, `0` stale).
   - `economic-history-india-early-british-dutt` p. 430 (`m6-e1-neon-v1`, `$0.208281`): expanded `24` individual presidency rows across 8 years, preserving diplomatic `'7 370,741'` (`1814–15`).
   - `famines-and-land-assessments` p. 310 (`m6-e1-neon-v1`, `$0.240138`): uncollapsed 5 department/total blocks into `17` rows matching recto p. 311, enabling `spread_tables.py` (`D79`) to automatically stitch `pp. 310–311` into a 25-column horizontal spread (`tbl-021`, `0` header grid overflows; library spreads `12 -> 13`); preserved verified p. 310 figures (`20,38,415`, `9,025`) and marked p. 311's binding-gutter-clipped `R. 30,000–40,000 :: No.` counts (`p0311-b0012`, `p0311-b0025`, `p0311-b0028`) diplomatically as `[…]5` / `[…]1` / `[…]1` (without inventing the unprinted leading digits `12`/`14` implied by row sums, per `AGENTS.md` §D4) so tidy exports emit `null` rather than false `5.0`/`1.0`, and recorded `scan_checks/2026-11-25-m6.json` documenting the p. 311 gutter-clipping cause.
   - `imperial-gazetteer-of-india-vol-01-descriptive` p. 432 (`m6-e1-neon-v1`, `$0.169836`): expanded 4 Kachin-Burma Hybrids, 9 Tai Group, and 2 Malayo-Polynesian rows; fixed `Andamese. -> Andamanese.`.
   - `economic-history-india-victorian-age-dutt` p. 579 (`m6-e1-neon-v1`, `$0.092463`): expanded Bengal (3), Punjab (7), and Madras (4) canal rows with exact `rowspan`s, preserving diplomatic `'84,3000'`.
   - `journey-from-madras-vol-iii` p. 121 fold-out (`m6-e1-neon-v1` halted at `$0.60` ceiling after `$0.525882`; `m6-e1-hydrogen-v1` `gemini-4-hydrogen` completed cleanly at `$0.608889`): replaced legacy `3.6-flash` fallback across all 3 tables (`tbl-010` 23 cols, `tbl-011` 17 cols, `tbl-012` 38 cols; `0` header overflows); integer and decimal figures verified against the source scan (native `150 ppi`, `2792×2332` — small fractions remain unverifiable at native 150 ppi).
   - `imperial-gazetteer-of-india-vol-02-historical` pp. 577 & 599 (`m6-e1-neon-v1`, `$0.227633` via Neon + `D46` tertiary rescue): uncollapsed 2 giant column blocks/page into `30` (p. 577, fixing `grammarepic -> grammar-epic`) and `11` (p. 599) individual `index_entry` blocks; recorded diplomatic `Durrani` on `p0599-b0004-s2` in `scan_checks/2026-11-25-m6.json`.
2. **`E2` — Selective re-read & unified two-column restoration of `famines-and-land-assessments` Appendix R (`pp. 238–247`, `$0.738339` spent <= `$1.50` hard cap):**
   - Extracted `10/10` pages cleanly (`m6-e2-neon-v1`, `gemini-4-neon`), inspected all 10 300-DPI scans plus boundary p. 248, and unified Appendix R (`pp. 238–248`) via anchored `books/famines-and-land-assessments/corrections/canonical.json` (with full-block `drop_residue` anchors per `AGENTS.md` §B5) into ONE continuous 2-column parallel comparative table (`tbl-017`, `24` body rows + `1` header row, `0` repeated mid-prose `Madras System.` / `Remarks.` headers, de-hyphenated soft wraps on pp. 244 & 248, `ex-pecting -> expecting` on p. 245).
3. **`E3` Rehearsal — Planted-defect "fresh eyes" whole-page sweep (`$0.388387` spent <= `$1.00` hard cap; STOP GATE):**
   - Built a 12-page benchmark (`6` scan-verified clean controls `C1`–`C6` + `6` defect pages `D1`–`D6` covering `8` real/planted defects: real historical `efi-10` p. 307 raw Flash `Filter` + `neverthelesse`, archaic modernization `towne->town`, fluent word substitution `merchant->trader`, silent sentence omission, un-totaled table digit transposition `181,765->181,756`, and index omission `Multān` + macron drop `Shāhjahān->Shahjahan`) logged under `workspace/experiments/english-factories-india-1655-1660-vol-10/m6-e3-rehearsal-v1/` (`$0.204787` initial v1 fenced-JSON debug + `$0.183602` clean v2 run = `$0.388387`).
   - **Measured (`v2` clean benchmark):**
     - `gemini-3.1-flash-lite-preview`: Recall `4/6` (`66.7%`), Clean FPR `4/6` (`66.7%`, `10` FPs incl. modernizing real `clouts->cloths`, overriding diplomatic `84,3000`/`7 370,741`, and false `Mīr->Mir`), `$0.00070/p` batch (`$11.28` Flash / `$16.70` all) — rejected as unusable.
     - `gemini-3.8-flash`: Recall `5/6` (`83.3%`, missed un-totaled table digit swap `D5`), Clean FPR `2/6` (`33.3%`, `3` FPs incl. overriding `84,3000->84,300` and hallucinating underdots on bare `Bhandarkar -> Bhaṇḍarkar`), `$0.00106/p` batch (`$17.09` Flash / `$25.29` all) — rejected as standalone sweeper (projects `~2,700–5,400` false-alarm pages and shares model family with the 47 Flash books).
     - **`gemini-4-hydrogen`**: **Recall `6/6` (`100.0%`, `8/8` individual defects), Clean FPR `0/6` (`0.0%`, `0` FPs anywhere; F1 = 1.000)**, `$0.01178/p` live / **`$0.00589/p` batch** -> projects **`$95.00` batch** (`$190.00` live) for the `47` Flash-read books (`16,127` pp.) or **`$140.60` batch** (`$281.19` live) for all `66` books (`23,867` pp.).
   - **Stop Gate:** No broader E3 sweep was executed. Next recommended step pending owner authorization is a bounded stratified `gemini-4-hydrogen` `--batch` prevalence probe (`5–10` pp./book across `47` Flash books = **`$1.38–$2.77` batch**) to measure actual per-book defect density before committing `$95+`.
4. **Accounting, Verification & Visual Inspection:** Logged every paid run in `docs/LAB_NOTEBOOK.md` (`total_spend_usd`: `$293.5413 -> $296.9638`, exact delta `+$3.4225`; `canonical_runs`: `70` unchanged; `experiment_runs`: `136`), recompiled all `7` affected books (`0` unmatched corrections) + shelves + `CATALOG_STATUS.md`, visually verified rendered Typst Print PDF pages for all `8` E1 pages + E2 Appendix R, and passed all 6 post-commit gates (`./verify`, `doctor`, `size-budget --ratchet`, `validate-edition --all --strict-shelf`, `benchmark --corpus --diff-snapshot`, `benchmark --assembly-key --check` **`47/47 PASS`**).

**Second reader (Round 1, Claude Opus 5.5, `m6_r1_review.md`):** Independently confirmed all 7 other E1 pages (`naoroji` p. 74 42/42 rows, `dutt` p. 430 96/96 figures, `gaz01` p. 432, `dutt` p. 579, `madras3` p. 121 integers/decimals, `gaz02` pp. 577 & 599), E2 Appendix R `tbl-017`, canonical `workspace/runs/` isolation, exact `$3.4225` spend ledgers (`doctor` `$296.9638`), E3 rehearsal arithmetic/projections, and `47/47` Assembly Key PASS, and caught 1 blocking item (`B1`) plus 3 doc/§B5 items (`N2`, `N4`, `N10`), all resolved at `$0.00` spend without touching `src/`:
- **`B1` (*Famines* `tbl-021` p. 311 gutter-clipped counts):** Updated `scan-check-2026-11-17-p0311-b0025` & `-b0028` (whose empty `<unclear></unclear>1` had been stripped to `1`) and added `m6-r2-famines-p0311-b0012-gutter` in `books/famines-and-land-assessments/corrections/canonical.json` using diplomatic `[…]5` / `[…]1` / `[…]1` (no invented digits per `AGENTS.md` §D4), so tidy exports emit `null` instead of false `5.0`/`1.0`/`1.0`; updated `scan_checks/2026-11-25-m6.json` (`p0310-b0017`, `p0311-b0028`) to distinguish p. 311 col 12 gutter clipping from col 15's genuine 4-rupee print discrepancy (`27,05,556` vs sum `27,05,560`) and refreshed `proof_ledger.json` via `akshara record-scan-checks`.
- **`N2` (`AGENTS.md` §B5):** Expanded `anchor_text` on all 26 `m6-e2-famines-p0238-fold-*`..`p0247-fold-*` `drop_residue` ops to exact full block `plain_text` (verified zero AST change to `tbl-017`).
- **`N4` & `N10`:** Corrected `D80` and `docs/LAB_NOTEBOOK.md` to report `tbl-017`'s exact `24` body rows (not `34`) and *Madras III* p. 121's native `150 ppi` scan (integer/decimal figures verified; small fractions unverifiable at native 150 ppi).

**Rejected:** Mutating canonical `workspace/runs/<book>/<run>/ir/blocks.json` instead of landing scan-verified edits in `books/<book>/corrections/canonical.json` (`AGENTS.md` §D1); modernizing verified printed figures (`1805 6`, `15,000.000`, `7 370,741`, `84,3000`, `1647,983,000`) or archaic spellings (`neverthelesse`, `clouts`) (`AGENTS.md` §D4); using `gemini-3.1-flash-lite-preview` or standalone `gemini-3.8-flash` for E3 sweeping; or spending beyond the E3 rehearsal before explicit owner authorization.

---

## D81 — Milestone 6b: Scholarly Polish (`Part A`), Stratified Flash Prevalence Probe (`E3a`), Targeted High-ROI Paid Audits (`E3b`) & `NB-C` Attestation Note (`$5.1432` Spend) (2026-11-26)

**Context:** Following Milestone 6 (`D80`, `eb0939f`, `47/47` Assembly Key PASS, `$296.9638` tracked spend), the owner authorized a bounded final polish and high-ROI paid audit milestone (`<= $8.00` combined cap: `<= $2.50` for `E3a` stratified prevalence across all `47` Flash-read books, `<= $5.50` for `E3b` targeted follow-up runs, all under `workspace/experiments/` preserving canonical `workspace/runs/` immutability per `AGENTS.md` §D1), plus zero-spend code/data polish (`Part A`) addressing non-blocking findings from `m5_r2_review.md`, `m6_r1_review.md`, and `m6_r2_review.md`.

**Decided:**
1. **Part A — `$0.00` Code Guards & Scan-Verified Scholarly Polish (`fdf0000`, `4ee0979`, `d8573d8`):**
   - **Mixed-separator colonial number guard (`fdf0000`, `src/akshara/validation/colonial_numbers.py`):** Added `_MIXED_GROUPING_SEP_RE` rejecting inconsistent mixed grouping separators (`23.932,000`, `15,000.000`, `19,404.000`, `3,262.000`, `26,007.000`, `27,346.128`, `30,828.870`, `3,46.697` — `8` genuinely printed mixed-separator cells; a 9th cell, `naoroji-1887` p. 478 `331,015.480`, was confirmed in Round 2 as a pre-existing transcription error for printed `331,015,480` and fixed via `set_cells`) so tidy CSVs emit `null` instead of wrong decimal floats (`m6_r1_review.md` `N1`), with unit tests in `tests/validation/test_tables_and_orthography_validators.py`.
   - **Destructive `AGENTS.md` §B5 full-block anchor code guard (`4ee0979`, tightened in Round 2, `src/akshara/proofing/corrections.py`):** Added `_destructive_anchor_covers_block()` enforcing strict whitespace-normalized full-block `anchor_text` containment on `drop_residue` and page-furniture `set_type` (`m6_r2_review.md` NB #5; Round 2 `N1` removed the 20-char / `0.85` fuzz buffer), expanded the `10` pre-existing truncated destructive anchors across `4` books (`life-and-letters-of-toru-dutt` 3, `religion-of-the-veda` 4, `east-india-exchange-currency-1920` 1, `imperial-gazetteer-of-india-vol-01-descriptive` 2), added unit tests, and verified 66-book replay (`0` unmatched).
   - **Scan-verified Bucket C polish (`d8573d8`):** Fixed `people-of-india` `tbl-044` (pp. 464–465 `30/30` column spans preserving `p. 465` proof hash), `NB-F` (`[…]ALUCHISTAN.` on `tbl-037` p. 439), and `NB-A` gutter lacunae/small caps across `tbl-037..043`; fixed `early-history-of-india-1924` p. 536 `Gangai-konda` / `Gaṅgai-konda` (450-DPI verified, plus `Kadāram` in Round 2); guarded `src/akshara/extraction/normalize.py:_sub_callout_pattern` (`0` net lines, stays at `1,169` exact ceiling; 1 hit shelf-wide) against linking space-surrounded metalinguistic symbols so `essays-speeches-addresses-writings-naoroji-1887` p. 74 `"mentioned at * in Appendix A."` renders as plain text, with superseding op + `scan_checks/2026-11-26-m6b.json`; fixed `journey-from-madras-vol-iii` `tbl-003` p. 13 header spans (superseded by full 38-col E3b-P3 overhaul below), reducing shelf-wide table header grid overflows across all `1,310+` tables to **`0`**.
2. **Part B.1 — `E3a` Stratified Prevalence Probe Across All `47` Flash-Read Books (`9c85003`, corrected in Round 2 `B2`, `$1.224224` <= `$2.50` cap):**
   - Sampled `5` fresh stratified pages/book across all `47` Flash books (`234` pages; `east-india-exchange-currency-1920` pamphlet had `4` eligible content pages) via `gemini-4-hydrogen` Batch API (`workspace/experiments/english-factories-india-1655-1660-vol-10/m6b-e3a-flash-probe-v1/`, `0` API errors, `$0.005232/page` batch).
   - Manually verified ALL `20` flagged pages (`23` findings) against fresh 300/600-DPI scans (`m6b_e3a_probe.md`; corrected in Round 2 after reverting `efi-03` p. 210 `m[ahmūdīs]`):
     - **Scan-confirmed real defect pages (lower bound, since model recall < 100%):** **`18 / 234` (`7.69%`, Wilson 95% CI `[4.92%, 11.83%]`)** — **`6 / 234` (`2.56%`, 95% CI `[1.18%, 5.48%]`)** substantive (`letters-from-malabar` pp. 49 `Chetwa` & 51 `Mondanbelli`, `english-factories-india-1622-1623-vol-02` pp. 272 `seeminge` & 376 `begunn a`, `judicial-revenue-systems-india-rammohun-1832` p. 145 restored 2-row header, `report-past-famines-bombay-etheridge-1868` p. 182 omitted `¾`) + **`12 / 234` (`5.13%`, 95% CI `[2.96%, 8.75%]`)** diplomatic (diacritic drops & silent archaic modernizations).
     - **False alarms:** **`2 / 234` (`0.85%`, 95% CI `[0.23%, 3.06%]`)** (`east-india-trade-17th-century-khan` p. 334 literal printed `Quantutumcunque`, and `english-factories-india-1624-1629-vol-03` p. 210 literal printed `m[ahmūdīs]` reverted in Round 2 `B2`). Model precision: **`90.0%` pages (`18/20`, 95% CI `[69.90%, 97.21%]`), `91.3%` findings (`21/23`, 95% CI `[73.20%, 97.58%]`)**.
     - **Distribution:** `33/47` Flash books hit `0/5`, `10/47` hit `1/5` (including `english-factories-india-1624-1629-vol-03` on p. 124 `Cannacanee` + `[Rāmjī]`), and `4/47` hot books hit `2/5` (`letters-from-malabar`, `palas-of-bengal`, `early-history-of-india-1924`, `english-factories-india-1622-1623-vol-02`): `4×2 + 10×1 = 18` confirmed defect pages across **`14` distinct books**. Landed all `18` scan-verified page fixes (`22` ops) across `14` books (`0` unmatched) + `scan_checks/2026-11-26-m6b.json` on ledger-tracked pages.
3. **Part B.2 — `E3b` Targeted High-ROI Paid Runs (`074cea1`, corrected in Round 2, `$3.918983` <= `$5.50` cap; `$5.143207` combined M6b <= `$8.00` cap):**
   - **Priority 1 — Hot Flash Books (`m6b-e3b-hot-books-v1`, `gemini-4-hydrogen` Batch, `420` pp., `$2.545972`):** Swept full remaining content of `letters-from-malabar` (`187` pp.) and `palas-of-bengal` (`93` pp.) plus top `80` IAST-dense pages of `early-history-of-india-1924` and `60` prose pages of `english-factories-india-1622-1623-vol-02` (`113` flagged pages / `234` findings, `0` errors). Visually verified 100% of all `234` findings on 350/600-DPI crops, rejected `19` false alarms (`6` pages fully false-alarm: `ehi` pp. 252/450/463, `efi-02` p. 263 `Elisabeth`, `palas` pp. 13/33; plus `13` partial false alarms including diplomatic retention of damaged type `āhvay.ḥ` on `palas` p. 48 and `Ramprasād` on `efi-02` p. 403 reverted in Round 2 `B3`), and landed **`167` block ops across `107` confirmed defect pages** (`letters-from-malabar` `9/187`, `early-history-of-india-1924` `28/80` including scrambled 2-column footnotes on pp. 47 & 503, `english-factories-india-1622-1623-vol-02` `18/60` including leaked `ROW_BREAK` + 17 modernizations on p. 51, `injoyes is just` on p. 179, and blurred-margin hallucination removal on p. 284, `palas-of-bengal` `52/93` including omitted `'to suit the characters'` on p. 38, `'Saraswati,'` on p. 86, and index fixes `111`/`86` on pp. 118–119).
   - **Priority 2 — 400-DPI Close-Up Crops of All Open `<unclear>` Blocks Outside `efi-02` (`m6b-e3b-unclear-crops-v1`, `gemini-4-neon` Batch, `153` blocks / `49` pp. / `16` books, `$0.783983`):** Model verdict classified **`150 / 153` (`98.0%`)** as `illegible` (physically clipped in binding gutters, torn, ink-blotted, or unprinted; `journey-from-madras-vol-i` p. 162 `Sultany Rup a` also re-verified upright at 350 DPI), while direct 400-DPI crop scan checks verified **`2` full + `1` partial** resolutions (`palas-of-bengal` p. 36 `vratārppaṇa`, `journey-from-madras-vol-iii` p. 566 `425.`, `report-past-famines-bombay-etheridge-1868` p. 263 `2½ seers`, with Round 2 `N8` replacing speculative left-tear `<unclear>` guesses by diplomatic `[…]` lacunae and dropping bogus tear margin fragment `p0263-b0004`).
   - **Priority 3 — *Journey from Madras* III Fold-Out p. 13 (`m6b-e3b-madras3-p13-v1`, `gemini-4-hydrogen` high thinking, `$0.589028`):** Re-extracted the `234 ppi` native (`3645×3743`) fold-out sea-customs table (`tbl-003`) and verified all `88` data rows + `3` header rows + Total row (`92` ops; Round 2 `B1` fixed row 69 `Withalla` cols 22–24 `— | 3 | 15 -> 3 | 15 | —`) directly on 250-DPI vertical column strips onto the exact physical **38-column** 1807 grid (`IMPORTED` = `17` cols with 2-subcolumn `Corge, or Score by Number.`, `EXPORTED` = `16`, `Total Customs` = `3`; `114/114` header cells occupied, `0` overflows; `87/88` rows cross-foot to the exact ana, Exported Price sums exactly to `68,903 | — | 3`, Row 51 `6|5|4` verified as genuine 1807 clerk error). **Explicitly skipped p. 11** (`150 ppi` native, `2239×3091`, 129 cramped rows — native scan resolution too low to justify paid fold-out re-read).
   - Recorded `scan_checks/2026-11-26-m6b-e3b.json` onto `proof_ledger.json` for all ledger-tracked pages touched by E3b.
4. **Explicit `m5_r2_review.md` `NB-C` Attestation Note (`src/akshara/compiler/spread_gutter.py`):** Per `D38`'s 3-book generality discipline, note explicitly that `compiler/spread_gutter.py` is currently **single-book attested on `people-of-india`** (the sole 66-book edition with horizontal gutter-split spread headers/captions) and will remain scoped without new heuristics until `>= 2` additional independent books trigger it.
5. **Recompile, Spend Accounting & Gates:** Recompiled all affected books offline (`$0.00`), refreshed `library/` shelves & `CATALOG_STATUS.md`, logged all paid runs in `docs/LAB_NOTEBOOK.md` (`total_spend_usd`: `$296.9638 -> $302.1070`, exact delta `+$5.1432`; `canonical_runs`: `70` unchanged; `experiment_runs`: `140`), and passed all 6 post-commit gates (`./verify`, `doctor` `ok: true` / `issues: []`, `size-budget --ratchet` `6` over budget, `validate-edition --all --strict-shelf` `66/66`, `benchmark --corpus --diff-snapshot` `0` regressions & `0` shelf table header grid overflows, `benchmark --assembly-key --check` **`47/47 PASS`**).

**Second reader (Round 1, Claude Opus 5.5, `m6b_r1_review.md`):** Independently verified spend (`$5.1432 <= $8.00`, `doctor` `$302.107`), canonical `workspace/runs/` isolation, `colonial_numbers.py`, `normalize.py` (`1,169` lines), `0/1,310` shelf table header grid overflows, `47/47` Assembly Key, `66/66` TEI/EPUBCheck, and `615/615` pytest, and caught **5 blocking items (`B1`–`B5`)** plus non-blocking items (`N1`, `N5`, `N8`), all resolved in Round 2 at **`$0.00` API spend** (`doctor` `total_spend_usd` unchanged at `$302.107`):
- **`B1` (*Madras III* fold-out p. 13 row 69 `Withalla`):** Fixed `m6b-e3b-p3-madras3-p0013-b0074` Exported Measuring cols 22–24 (`— | 3 | 15` -> `3 | 15 | —`), verified across AST, diplomatic/tidy CSV, Markdown, TEI, and Print PDF.
- **`B2` (`english-factories-india-1624-1629-vol-03` p. 210 & E3a stats):** Removed `m6b-e3a-efi03-p0210-b0003-mahmudis` restoring printed `31¼ m[ahmūdīs] per tola` (verified at 600 DPI), corrected `scan_checks/2026-11-26-m6b.json` + `proof_ledger.json`, and updated E3a statistics in `D81`, `docs/LAB_NOTEBOOK.md`, and `m6b_e3a_probe.md` (`18/234 = 7.69% [4.92%, 11.83%]`, diplomatic `12/234 = 5.13%`, false alarms `2/234 = 0.85%`, precision `18/20 = 90.0%` pages / `21/23 = 91.3%` findings, `14` distinct books: `4` at `2/5` + `10` at `1/5`, since `efi-03` retains p. 124).
- **`B3` (`english-factories-india-1622-1623-vol-02` p. 403):** Removed `m6b-e3b-p1-english-p0403-b0027`, restoring `ef2-p0403-b0027`'s scan-verified `Ramprasād` (verified at 450 DPI).
- **`B4` + `N1` (`proofing/corrections.py`, `validation/assembly_integrity.py`, `validation/corpus_replay.py`, test-first):** Made `apply_book_corrections` raise `ValueError` when `set_text` targets a `cells[]`-bearing `table_row` (while popping stale `cells[]` when `replacement_type` changes `type` away from `table_row`, e.g., `people-of-india` `illustration` retypes); converted both shelf `table_row` `set_text` ops (`letters-from-malabar` `p0158-b0012` -> `Carctadagam`, `early-history-of-india-1924` `p0020-b0007` -> Greek lunate sigma `ΧΟΡΑΝϹΥ`) to `set_cells`; added always-true `find_ineffective_applied_corrections()` (`ineffective_applied_corrections: 0` in `corpus_replay.py`); and tightened `_destructive_anchor_covers_block()` (`N1`) to strict whitespace-normalized containment (`blk_norm in anc_norm`, zero fuzz buffer; all 66 books replay with `0` unmatched).
- **`B5` (`compiler/typst_template.py`, `compiler/render_typst.py`, `validation/assembly_integrity.py`, `validation/compiled_edition.py`, `validation/corpus_replay.py`, test-first):** Added `#let hdr-fn(mark, body) = box(width: 0pt, height: 0pt, hide(footnote(numbering: _ => mark)[#body]))` and deferred `#footnote` calls inside repeated Typst `table.header(...)` rows out of `table.header(...)` into the first table body cell (keeping `#super[mark]` in every repeated header while emitting each bottom-of-page footnote entry **exactly once** on the table's opening page); added `count_typst_header_footnotes()` enforced by `validate-edition` and `corpus_replay` (`39 -> 0` across all `12` affected books / `66` shelf PDFs; `naoroji-1887` `"From Parliamentary returns"` verified at exact `2` occurrences total in Print PDF, down from `4`).
- **`N5` & `N8`:** Fixed `naoroji-1887` p. 478 `331,015.480 -> 331,015,480` via `set_cells` + `scan_checks/2026-11-26-m6b.json`; corrected `D81` P2 count (`49` pp., model `illegible` verdict) and E3a lower-bound qualification; and resolved all `N8` scan-verified leftovers on M6b-touched blocks (`ehi` pp. 54 `Kosala`/`Jātaka` roman, 251 plain `n` in `Kānvas`/`Kānvāyanas`/`Purānas`/`Bāna`/`Kānva`, 536 `Kadāram`; `efi-03` p. 124 `[Rāmjī]`; `palas` pp. 31 `yathāyaṁ`, 41 `Gangā-vijayī`/`Śastrī`, 48 `p0048-b0004` 10 scan-verified items, 60 `Ḍekkarīya`, 122 `Jimutavāhana`/roman `or`; `etheridge` p. 263 bogus tear margin note `p0263-b0004` dropped + honest diplomatic `[…]` lacunae on `p0263-b0006`) with refreshed `proof_ledger.json` records across all `19` recompiled books (`0` stale pages).

**Rejected:** Blindly applying model audit findings without 350/600-DPI scan verification (visual review caught and rejected `21` false alarms across E3a + E3b-P1); guessing gutter-clipped letters on physically damaged `<unclear>` blocks; spending budget re-reading `journey-from-madras-vol-iii` p. 11 at `150 ppi`; expanding `spread_gutter.py` before 2+ additional independent books attest it; or mutating canonical `workspace/runs/`.

---

## D82 — Correction Miner Audit (`$0.00` Offline): `0 new heuristics needed` Across 2,046 Ops / 62 Books (2026-11-26)

**Context:** Phase 1 of the `$0.00` Factory Workshop Tune-Up audited all `2,046` anchored correction ops (`761` `set_cells`, `707` `set_text`, `395` `set_type`, `115` `drop_residue`, `66` `split_block`, `2` `merge_with_next`) across all `62` `books/*/corrections/canonical.json` files (`100.0%` matched against active `workspace/runs/*/ir/blocks.json`), separating classes already caught by validators/normalizer/compiler/`D81` rules from any unguarded classes attested across `>= 3` independent books (`D38`).

**Decided:** **`0 new heuristics needed`** (`0` new code rules added). Of the `2,046` ops: `655` (`32.0%`) are caught directly at block level by `run_all_validators`, `426` (`20.8%`) are guarded at page/AST/schema level (`table_column_alignment_span`, `table_total_mismatch`, `find_glued_words`, `footnote_marker_mismatch`), `328` (`16.0%`) are already handled by existing normalizer/compiler/`D81` rules (`D73`, `D66`–`D67`, `D78`, `E1`/`E2`/`E3b-P3` paid re-reads), `225` (`11.0%`) are pure optical VLM glyph/word/diacritic fixes requiring scan images, `312` (`15.2%`) appear in `< 3` independent books (below `D38`), and none of the `100` (`4.9%`) borderline `>= 3`-book clusters survived 66-book sweeps and 300-DPI scan crop inspection without violating `D38`'s generalization/safety bar (e.g., single-caption `[y0, x0, y1, x1]` yields `5` false positives vs `1` remaining true positive shelf-wide; unflagged comma-labelled split footnotes occur in `2` books; `110` legitimate map titles/scales sit inside illustration bboxes; lowercase fused tokens total `4` across 231k+ blocks).

**Why:** Under `D38` and `AGENTS.md` §B2, a compiler/normalizer heuristic only enters code when `>= 3` independent books attest the same unguarded defect class and before/after corpus sweeps prove it fixes those cases without damaging others.

**Rejected:** Inventing speculative compiler or normalizer heuristics from borderline clusters that fail `D38`'s 3-book generality and precision bar.

---

## D83 — `akshara passport`: `$0.00` 1-Page Visual Book Passport HTML Generator (`src/akshara/proofing/passport.py`) (2026-11-26)

**Decided:** Added `uv run akshara passport <book_id> [--run-id ID] [--out PATH]` (`f6a0cb8`; `src/akshara/proofing/passport.py` at `248` lines `<= 250`-line target, modeled on `proofing/plate_sheet.py`; wired in `proofing/__init__.py`, `core/cli_parser.py`, `cli.py`, `README.md`, with offline tests in `tests/proofing/test_passport.py`). It renders a single self-contained HTML pre-publish sign-off sheet (default `workspace/builds/passports/<book_id>.html`, refusing any path inside `library/` with `ValueError`) containing:
- **Verdict badge (`compute_passport_verdict`):** `QUARANTINE_FOR_LOOP_2` (`fail_closed > 0`, `critical > 0`, `recommended_gate == "blocked_draft"`, `edition_tier == "blocked"`, or `rubric < 70`), `HOLD` (`review > 0`, `flagged_for_review > 0` tables, or `rubric < 90.0`), or `SHIP` (`0` review/critical, `0` flagged tables, `rubric >= 90.0`).
- **Telemetry & parity bands:** Run ID, models, spend and cache hit percentage, proofing counts, rubric score/pillars, table arithmetic parity, footnote split/unmatched/zigzag counts, TOC/`chapter_map` parity, and Top-5 ranked hotspots (`rank_passport_hotspots`) paired with embedded JPEG `data:` URI source-scan crops (`_crop_hotspot` respecting `resolve_page_prerotation`, with graceful fallback when the source PDF is absent).
- **Strict no-script CSP:** `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">`.

**Why:** Gives the owner a portable, `$0.00` single-page visual sign-off dashboard pairing rubric/parity metrics with real scan crops of the highest-priority hotspots without adding files to published editions.

**Rejected:** Adding Passport generation to `compile_all_formats()` (would slow 66-book compiles/tests and place review aids inside published `library/` edition directories, contrary to `D67`).

---

## D84 — Raise Gemini `max_output_tokens` Defaults (`32768 -> 65536`), Fix Step A1b Guard & Enforce `4,096`-Token Static-Prefix Cache Floor Offline (2026-11-26)

**Decided (`b62a066`):**
1. **Raise Gemini `max_output_tokens` defaults `32768 -> 65536`:** Updated live primary (`_build_page_request`, `_run_concurrent_live_primary`), batch primary (`_run_gemini_batch_primary`), table adjudicator (`_run_pro_table_adjudicator`), and `_rescue_failed_page` (`primary_max_output_tokens` default, `recitation_retry`, and secondary fallback default branch) in `src/akshara/extraction/pipeline.py`, plus `post_assembly_structural_audit` (`s_settings["max_output_tokens"]`) in `src/akshara/extraction/post_assembly_audit.py`; synced `AGENTS.md`, `docs/DIGITIZATION_RUBRIC.md`, and `docs/BUILD_PLAN.md`; kept `src/akshara/extraction/audit_crops.py` (Pass B column/table crops) and 2-band half-page splits (`pipeline.py`) at `32768`.
2. **Step A1b `primary_max_output_tokens < 65536` guard (`pipeline.py`):** Changed `should_try_64k = skip_32k` to `should_try_64k = skip_32k and primary_max_output_tokens < 65536` in `_rescue_failed_page` so a `MAX_TOKENS` failure on a `65536` primary run skips a redundant second full-page `65536` retry and escalates directly to Step A2 (2-band half-page split), covered by updated tests in `tests/extraction/test_spend_free_and_retry_isolation.py`, `tests/extraction/test_post_assembly_audit.py`, and `tests/source/test_jbig2_rotation_and_extraction_guards.py`.
3. **`4,096`-token static-prefix cache floor (`providers/gemini.py` & `tests/extraction/test_cost_and_gemini_provider.py`):** Updated the stale `(1,024-token minimum on Flash)` comment in `build_ordered_parts_spec` to `(4,096-token floor on Gemini 4)` and added `test_gemini_static_prefix_clears_4096_token_cache_floor` verifying offline that `prompts/page_extract.md` (`19,957` chars, `4,989` `chars // 4` tokens) and `page_extract_system.md` + `page_extract.md` (`26,224` chars, `6,556` `chars // 4` tokens) exceed `4,096` estimated tokens in `parts[0]` while keeping `dynamic_suffix` outside `parts[0]`.

**Why:** Dense tables, indices, and structural audits no longer truncate prematurely at `32,768` output tokens; without the `< 65536` guard in Step A1b, a `65536` primary `MAX_TOKENS` failure would pay for an identical `65536` retry before splitting into bands; and Gemini 4's implicit prefix cache requires a `>= 4,096`-token static prefix at `parts[0]`.

**Rejected:** Raising `audit_crops.py` or half-page 2-band splits from `32768` to `65536` (single strips and half-page bands fit within `32768`); enforcing a runtime `< 4,096`-token rejection inside `gemini.py` / `build_ordered_parts_spec` (would break legitimate short-prompt stages such as narrow crop helpers and small adjudication calls).

---

## D85 — Extract `extraction/live_runner.py` Under `D52` and Add 1-Page Implicit-Cache Warmup Pacing for Non-Batch Gemini 4 Runs (2026-11-26)

**Decided:**
1. **Pure refactor (`c152b74`):** Extracted `run_concurrent_live_primary` (`_run_concurrent_live_primary`) from `src/akshara/extraction/pipeline.py` into `src/akshara/extraction/live_runner.py` (`221` lines initially; `0` behavior or 66-book `BookAST` changes), shrinking `pipeline.py` from `3,208` lines (`+0` headroom) to `3,010` lines and tightening `config/size_ratchet.json` via `uv run akshara size-budget --tighten`.
2. **1-page implicit-cache warmup pacing (`f6202b5`, `src/akshara/extraction/live_runner.py` & `tests/extraction/test_pipeline_mock.py`):** Added `_needs_implicit_cache_warmup(...)` and a shared `_record_page_result(...)` helper so multi-page, multi-worker non-batch Gemini 4 runs (`cache_name is None`, `len(candidates) >= 2`, `workers > 1`, `isinstance(provider, GeminiProvider)`, `bool(model)`, `not gemini_supports_explicit_cache(model)`, `provider.name != "mock"`) run `candidates[0]` to completion before launching the `ThreadPoolExecutor` pool over `candidates[1:]`, preserving identical `CostCeilingExceeded` fail-closed handling and progress logging across warmup and pool execution.

**Why:** `pipeline.py` sat at its exact `3,208`-line `D52` ceiling (`+0` headroom), so `akshara-change` §5b required extracting a cohesive module first; and because Gemini 4 lacks Explicit Context Caching (`gemini_supports_explicit_cache("gemini-4-*") == False`), fanning out `workers` (`6–8`) concurrent cold requests before page 1 completes wastes cold input tokens before the implicit prefix cache warms.

**Rejected:** Bloating `pipeline.py` past its `3,208`-line ratchet (`D52`); warming runs that already use explicit caches (`gemini-3.8*` or `cache_name is not None`), `MockProvider`, single-worker (`workers <= 1`), or single-page (`len(candidates) < 2`) runs; or duplicating result/cost-ceiling bookkeeping between warmup and worker pool loops.

---

## D86 — Loop 2 General Pipeline Fixes & Loop 1 Scan-Verified Release of `the-indian-craftsman` (2026-11-27)

**Decided:**
1. **Loop 2 compiler, extraction, proofing, and validation improvements (67-book evidence-gated, 0 book-specific hacks):**
   - **TOC Roman numeral ranges, `FOREWORD` slicing, and 1-page consecutive sections (`src/akshara/compiler/section_slicing.py`):** Extended `m_tail` / `m_rspan` page-span parsing to accept trailing Roman-numeral page ranges (`v.—xv.`), added `FOREWORD` to `CHAPTER_HEAD_RE` / `BARE_SECTION_HEAD_RE` (`page_furniture.py`), pre-TOC / post-TOC frontmatter rescue, and `_infer_section_kind`, and changed `bp >= starts[-1][1] + 2` -> `+ 1` for consecutive 1-page post-TOC sections (while keeping same-prefix dedup).
   - **Book-evidenced leaked running-header suppression & section start preservation (`src/akshara/compiler/page_furniture.py`, `src/akshara/compiler/book_ast.py`):** Added `collect_running_header_context` and `filter_section_furniture` (keeping `book_ast.py` at its exact `1,528`-line `D52` ratchet ceiling). Top-of-page ALL-CAPS `heading` blocks (`bbox[1] <= 95`, `bbox[3] <= 105`, `len <= 70`) on `page_number > start_p` (from `spec["start_page"]`) on pages lacking a `running_header` (excluding `frontmatter` leaves `<= 12`) are suppressed when normalized text matches an actual `running_header` elsewhere in the book.
   - **Cover/cloth publisher seal & emblem filtering (`src/akshara/compiler/plate_figures.py`):** Generalized `_DECORATIVE_ORNAMENT_RE` to match `(?:[a-z-]+\s+){0,2}publisher'?s?\s+(?:monogram|logo|colophon|device|mark|emblem|seal)\b`.
   - **Visible unreferenced notes & sub-note callout preservation in Markdown (`src/akshara/compiler/render_print_and_data.py`):** Notes unreferenced in both `sec_body` and rendered footnote texts render as visible bullet items (`- **[Unlinked note, p. ...]**` / `- **(Note)**`) instead of silent orphan `[^id]:` definitions; sub-notes cited by parent footnotes remain `[^id]:` definitions so zero dangling callouts exist across all 67 books.
   - **Scan-confirmed `unlabelled_footnote` ledger upgrade (`src/akshara/validation/__init__.py`):** Added `"unlabelled_footnote": ("footnote_compositor_variant", ...)` to `_SCAN_CONFIRMED_UPGRADES` so scan-verified unlabelled bottom citations upgrade to `informational` only when explicitly confirmed in committed `scan_checks/*.json`.
   - **`replacement_keeps_lines` on `op="set_text"` (`src/akshara/proofing/corrections.py`):** Propagated `replacement_keeps_lines` onto `target["keeps_lines"] = True` for `set_text` corrections (matching `set_type`), preserving multi-paragraph (`\n\n`) breaks inside footnotes across `resolve_book_line_wraps`.
   - **Non-mock live Gemini timeout floor (`src/akshara/extraction/live_runner.py`):** Injected `DEFAULT_LIVE_TIMEOUT_MS = 180_000` into non-mock `GeminiProvider` live primary runs when `timeout_ms` is unset.

2. **Cross-book evidence & zero-regression verification:**
   - **67-book worktree `BookAST` & Markdown diff:** `BookAST` changed in `6/67` books — restoring `3` accidentally dropped centered `CHAPTER I` headings in `economic-history-india-victorian-age-dutt` (pp. 31, 267, 447), cleanly slicing `FOREWORD` in `economic-life-bengal-district-faridpur-1916` (p. 9) and `periplus-erythraean-sea` (p. 11), suppressing `3` leaked `POST-SCRIPTUM` headers in `englands-debt-to-india-lajpat-rai-1917` (pp. 24, 31, 34), filtering the cloth-cover seal in `lays-of-ancient-india` (p. 1), and fixing structure/furniture in `the-indian-craftsman`; Markdown changed in `33/67` books strictly to surface unreferenced notes (`0` dangling `[^note_id]` across all `67` files after sub-note reference fix).
   - **Gates:** `./verify` (`636 passed`, ruff clean, exam guard clean, uv audit 0 vulns), `size-budget` (`50,938` lines across `109` Python files, `book_ast.py` = `1,528`), `benchmark --corpus --diff-snapshot` (`ok: true`, `changed: {}`, `0` hardcoded book IDs / Zone-A imports / book-specific literals), `benchmark --assembly-key --check` (`47/47` spreads across `23` books), `validate-edition --all --strict-shelf` (`67/67` valid, TEI RelaxNG + EPUBCheck clean), and `doctor` (`ok: true`, `67` compiled editions, `0` blocked).

3. **Loop 1 scan-verified release of `the-indian-craftsman` (`g38-batch-v1`):**
   - Added `books/the-indian-craftsman/chapter_map.json` (`23` sections), `corrections/canonical.json` (`21` scan-verified corrections, `0` unmatched / `0` ineffective, restoring 10 line-wrap compound hyphens, fixing VLM errors, splitting p. 94→95 footnote `†`, preserving `\n\n` in p. 107 `*` footnote, and structuring Appendix XI bibliography), `scan_checks/2026-11-27.json` (`11` scan checks covering pp. 16, 21, 69, 76, 78, 85, 93, 94, 99, 101, 122), and updated `dossier.md`.
   - Compiled to **`100.0 / 100`** (`machine_checked`, verdict `SHIP`, `0` critical blockers, `0` open hotspots, `0` stale proof pages).

**Why:** Audit of `the-indian-craftsman` against 300/600-DPI source scans surfaced both corpus-wide structural/apparatus defects and book-local transcription errors; only cross-book-verified, zero-regression rules entered `src/akshara/`, while book-local fixes stayed scoped to `books/the-indian-craftsman/`.

**Rejected:**
- Generic standalone-word `line_wraps.py` dehyphenation (triggered `537` sites across `57` books including single-word wraps such as `man-date`, `out-rage`, `bar-gained`, `pro-claimed`).
- `is_prose_epigraph` attribution stripping (changed only `1` book across `67`).
- `library_staging.py` fallback from `books/<id>/cover.png` to `cover.webp` (`66/67` books already carry `cover.png`).
- Changing `rubric.py` `TABLE_CUE_RE` without full-corpus PDF ground-truth benchmarking.

**Second-reader review:** Independent read-only review (`a8870346-459e-4ff1-af8c-4799f7947bc9`, 2 rounds) caught two Round 1 blockers — dangling Markdown sub-note references in `india-what-can-it-teach-us` (`render_print_and_data.py`) and `\n\n` newline collapse on `set_text` corrections (`corrections.py`) — both fixed test-first, recompiled, and **APPROVED** in Round 2.

---

## D87 — Five-Book Archival Wave, Loop 2 Reading/Slicing/Index/Unclear Invariants, and Rejected Heuristics (2026-11-28)

**Decided:**
1. **Loop 2 compiler invariants (`8dc1363`, `05950ed`, `077d00a`, `3b5ab58`; `$0.00` API spend, `0` hardcoded `book_id`s or book-specific literals):**
   - **`L2-01` — Unicode mid-word Roman folio guard (`8dc1363`, `src/akshara/compiler/index_links.py`):** Replaced ASCII-only `[A-Za-z0-9.]` lookbehinds in `_INDEX_LOCATOR_NUM_RE` and `_MIDWORD_ROMAN_HYPHEN_RE` with Unicode word + combining-mark classes (`\w\u0300-\u036f\u0900-\u0dff\u1ab0-\u1aff\u1dc0-\u1dff\u20d0-\u20ff\ufe20-\ufe2f`) and added a cross-tag `unicodedata.category(before_txt[-1])[0] in {"L", "M", "N"}` guard shared across HTML (`linkify_index_folios`, Web/Hugo/EPUB/One-Page) and Typst (`linkify_index_folios_tagged`). Removes all `3` false mid-word Roman `#page-N` hyperlinks across the `72`-book shelf (`Anjidīv.` in `english-factories-india-1622-1623-vol-02`, `Kūārī Sarāi.` in `english-factories-india-1637-1641-vol-06`, `Hánḍi.` in `govinda-samanta-lal-behari-day-1874`) and guards `Pitṛi.` / `háṉḍi.` / `<i>Háṇḍ</i>i.`, while preserving all `2,116` valid Roman folio links.
   - **`L2-02` — Display-title delimiter boundary & full `1..3999` Roman range (`05950ed`, `src/akshara/compiler/reading_edition.py`):** Changed zero-delimiter `[.,:—–\s]*` in `_TITLE_LABEL_RES` to mandatory `[.,:—–\s]+` (and `[,:—–\s]+` after dotted bare Roman prefixes) so bare headings (`"CHAPTER II"`..`"CHAPTER IX"`, `"PART II"`) never backtrack and bisect `"II"` into `"CHAPTER I"` + `"I"` or `"IV"` into `"CHAPTER I"` + `"V"`, while `"CHAPTER II: Population"` and `"I.1 Foo"` still split cleanly; and extended `_ROMAN_PART_RE` from `I..XXXIX` to `I..MMMCMXCIX` (`L`, `C`, `D`, `M`) so `"APPENDIX XL"` / `"APPENDIX XLI"` render `"Appendix XL"` / `"Appendix XLI"` rather than `"Appendix Xl"` / `"Appendix Xli"`. Fixes `8` display titles in `history-of-the-sikhs-cunningham-1853` with `0` unintended changes across the other `71` books.
   - **`L2-04` — Cross-format `<unclear>` editorial styling parity (`077d00a`, `src/akshara/compiler/{typst_template,render_epub,render_onepage}.py`):** Replaced the silent no-op `#let unclear(body) = body` in `typst_template.py` with subtle burgundy `#highlight` + dashed `#underline` (`#6e242b`, `evade: true`) and added matching `.unclear` CSS rules in `render_epub.py` and `render_onepage.py` (`@media print` `background: none`) to match `web_assets.py`. Styles all `648` `<unclear>` spans across `20/72` books with `0` new PDF overlaps or off-page overflows.
   - **`L2-05` — Word-boundary section-title clipping & size-ratchet tightening (`3b5ab58`, `src/akshara/compiler/{section_slicing,book_ast}.py`, `config/size_ratchet.json`):** Replaced all `7` raw `[:130]` slices (`6` in `section_slicing.py`, `1` in `book_ast.py`) with `clip_section_title(text, limit=130)`, keeping `len(text) <= 130` byte-identical and clipping `> 130`-char fallback titles at whitespace/em-dash word boundaries (`chapter_map.json` titles remain untouched). Fixes `11` mid-word/trailing-space section titles across `7/72` books (`0` non-title `BookAST` diffs across `72/72` books) and tightens `book_ast.py` in `config/size_ratchet.json` from `1,528` to `1,523` lines.
2. **Loop 1 5-book archival wave & blind-first 300-DPI verification (`40af458`, `$10.7524` spend across `1,972` PDF leaves / `1,937` extracted):**
   - Shipped `4` scan-verified volumes (`commentary-of-father-monserrate-1922` `79.0 -> 85.0` `community`, `govinda-samanta-lal-behari-day-1874` `75.0 -> 85.0` `community`, `history-of-british-india-mill-vol-1` `73.8 -> 100.0` `machine_checked`, `history-of-the-sikhs-cunningham-1853` `57.4 -> 95.6` `community`) and quarantined `1` (`remarks-husbandry-commerce-bengal-1804` `48.0 -> 58.0`, `recommended_gate: blocked_draft`); adjudicated `225` 5-vector findings on 300/600-DPI scans (`183` confirmed defects [`146` Plane-2, `37` Loop-2], `38` authentic compositor ink, `4` false alarms = `1.78%`).

**Why:** Whole-shelf `72`-book `BookAST` and format diffs proved each of the 4 Loop 2 fixes resolves an active multi-book defect or broken always-true invariant with `0` regressions, `0` stale `proof_ledger.json` sign-offs, and `4/4` `PASS` (`0` blocking defects) in Blind `D74` Round 1 `@adversary` review (synthetic non-blocking notes recorded: rare all-Roman English words `MIX`/`DIV`/`LIV` [`0` on shelf], pre-existing ASCII-hyphen Roman ranges `xxiv-xxv`, subtle dark-mode `.unclear` tint, conservative `clip_section_title` backup when char `130` is punctuation and pre-existing unclosed `(` in `report-past-famines-bombay-etheridge-1868` sec 10).

**Rejected:**
- **`L2-06` (stripping leading `'1 '` from footnote body when `fn["label"] == "1"`):** Rejected because whole-shelf verification proved it would corrupt genuine biblical citations starting with `'1 Kings'` (`'1 Kings iii. 25.'` in `india-what-can-it-teach-us` and `'1 Kings ix. 26, 27, 28'` in `indian-shipping`).
- **`L2-03` (lowercasing all-caps `<sc>UPPER</sc>` spans inside Typst `#smallcaps[...]`):** Rejected because VLM all-caps `<sc>` conflates genuine all-small-caps abbreviations (`<sc>A.D.</sc>`, `<sc>B.C.</sc>`, routed via `#smallcaps(all: true)[...]`) with mixed initial-cap proper nouns and headings (`<sc>QUEEN VICTORIA</sc>`).
- **`L2-07` (deduplicating consecutive identical `locus` margin notes in Mill) & `L2-08`/`L2-09` (parenthetical `(N)` baseline callout linking and footnote-embedded multi-column accounting tables in `remarks-husbandry-commerce-bengal-1804`):** Held below the `>= 3`-book `D38` heuristic gate (`1–2` books; Colebrooke's 1804 treatise remains quarantined until dedicated apparatus-container support is designed against an expanded answer key).

---

## D88 — Cross-Page Table Deferral for Mid-Sentence Split Paragraphs (`B9` Multi-Leaf Extension) (2026-11-28)

**Context:** Whole-shelf auditing (`benchmark --corpus`) flagged `11` `suspected_paragraphs_split_by_table` breaks across `7` books / `6` independent works (`economic-history-india-victorian-age-dutt` pp. 376, 559, 562; `famines-and-land-assessments` p. 98; `imperial-gazetteer-of-india-vol-01-descriptive` pp. 94, 551; `imperial-gazetteer-of-india-vol-03-economic` p. 375; `journey-from-madras-vol-iii` p. 123; `remarks-husbandry-commerce-bengal-1804` pp. 158, 196; `truth-about-indian-opium` p. 32). Existing `B9` table deferral handled tables followed on the same PDF page by resuming prose, leaving two cross-page cases unjoined: (1) a table placed at the bottom of page `p` whose interrupting paragraph resumes at the top of `p+1`, and (2) an intervening full-page table leaf (or consecutive table-only leaves) separating mid-sentence prose on `p` from its grammatical continuation on `p+k`.

**Decided:**
1. **`src/akshara/compiler/prose_seams.py` (`is_table_only_leaf`, `next_prose_after_table`, `is_deferred_table_open_leaf`, `is_deferred_open_leaf`, `should_defer_mid_sentence_table`, `intervening_leaves_prose_free`, `intervening_clean_for_open`):** Extended `should_defer_mid_sentence_table` and `intervening_leaves_prose_free` to look ahead cleanly across up to `4` table-only or plate-only leaves (stopping before intervening headings or `fail_closed` pages) and defer `page_anchor` / `open_table` emission via `pending_deferred_nodes` when `open_paragraph` breaks genuinely mid-sentence (`ends_mid_sentence_for_table_deferral`) and resumes syntactically on the following prose leaf.
2. **`src/akshara/compiler/book_ast.py` & `config/size_ratchet.json`:** Wired the shared seam helpers into the section compiler loop and tightened `config/size_ratchet.json` on `book_ast.py` from `1,523` to `1,522` lines (`$0.00` API spend, `0` hardcoded `book_id`s or Zone A violations).
3. **Tests & shelf recompile:** Added `tests/compiler/test_cross_page_table_deferral.py` (`5` tests covering full-page table leaves, multi-page table + blank leaves, bottom-of-page cross-page splits, and negative leave-alone traps for `:—` intros, terminal `.` stops, and intervening headings) and recompiled the `7` affected editions. Across all `72` compiled books (`26,032` extracted pages), `suspected_paragraphs_split_by_table` dropped **`11 -> 0`** with **`0` regressions** (`blocks_published_twice: 0`, `ast_content_blocks_missing: 2`, `print_pdf_table_overlap_pages: 0`, `print_pdf_text_overlap_pages: 10`, `print_pdf_offpage_pages: 0`), `679 passed` in `pytest`, `benchmark --assembly-key --check` `ok: true` (`10/10` leave-alone, `37/37` positive-fix), `validate-edition --all --strict-shelf` `72/72` `valid: true`, and `akshara doctor` `ok: true`.

**Rejected:** Deferring tables after terminal punctuation (`.`, `!`, `?`) or `:—`/`:-` table-introducing clauses; deferring across intervening headings or `fail_closed` pages; adding speculative special-case code for synthetic multi-table edge cases with `0` occurrences on the `72`-book shelf (`AGENTS.md` §B8).

**Second-reader review (`D74`):** Independent blind research review (`4db089b5-7768-416a-9214-d8d4ed953580`, Round 1) inspected all `11` changed `BookAST` passages, `8` rendered 300-DPI scan pages (`truth-about-indian-opium` pp. 30–32, `imperial-gazetteer-of-india-vol-01-descriptive` pp. 550–551, `remarks-husbandry-commerce-bengal-1804` pp. 194–196), Zone A/ratchet invariants, and parity on dirty working-tree books, returning **`VERDICT: PASS`** with `0` blocking defects (recording `3` synthetic non-blocking edge cases with `0` shelf occurrences: consecutive table leaves starting a new captioned table reordering `page_anchor[p+1]` before `table[p]`, mid-page table tail `[table_row, body]` on the resuming page conservatively leaving the table un-deferred, and lookahead depth `4` vs `6` safely flushing cleanly without data or folio loss).

---

## D89 — Flash vs. Hydrogen 32-Page Stress Bake-Off & 3-Bucket Catalog Routing (2026-11-29)

**Context:** Prior sweeps on 17th-century *English Factories* (`efi02-hydrogen-sweep-v1`, `76/363` = `20.9%` net-new defective pages) and 1853 *History of the Sikhs* (`e3-hydrogen-audit-v1`, `52/495` = `10.5%` post-scout) contrasted sharply with clean 1909 prose (`the-indian-craftsman`, `0` modernizations, `0` diacritic errors across `78` IAST pages) and the 47-book probe (`18/234` = `7.69%`, `33/47` books at `0/5`). Before migrating all 361 `akshara_radar` catalog volumes (`162,195` leaves) onto `gemini-4-hydrogen` (`~$2,725–$4,336` at Batch rates), we ran an isolated 32-page stratified stress-test bake-off (`16` tuning / `16` held-out; `12,413` gold words, `74,857` chars, `1,635` diacritic Latin, `148` long-`ſ`, `821` non-Latin, `996` numbers, `271` table rows, `1,425` cells, `48` footnotes) in `workspace/experiments/_bakeoff_g38_vs_g4h_20261129/` (`$2.4358` across `184` Gemini Batch calls + `64` free NVIDIA calls, `100%` visually adjudicated against 300–500 DPI crops).

**Measured (`scorecard.json`, under `D84` settings `max_output_tokens=65536`, `MEDIA_RESOLUTION_ULTRA_HIGH`, `BLOCK_NONE`, no `temperature`):**
- **Arm A (`gemini-3.8-flash`, `low`, Batch+Cache):** `25` `S0+S1` (`3 S0, 22 S1`), `71` `S0+S1+S2`, `ZWEP 59.4%` (`19/32` zero word-error pages), `$0.00601/p` stress (`$0.0031/p` catalog). Clean on IAST prose (`4/4` `ZWEP`), fails on pre-1830 long-`ſ` ledgers (`21.0/1k` `S0+S1` on `remarks1804`), archaic 17th-c. prose, table row smashing, and `2`/`3`/`8` digit swaps.
- **Arm B (`gemini-3.8-flash`, `medium`, `max_output_tokens=65536`):** `19` `S0+S1` (`0 S0, 19 S1`), `57` `S0+S1+S2`, `ZWEP 68.8%` (`22/32`), `$0.01954/p` (`3.25×` Arm A; `7,375` avg thoughts/p), **`0%` held-out `S0+S1` improvement (`13` vs `13`; `S0+S1+S2 = 32` vs `31`)** while hallucinating extra diacritics (`12` vs `10`).
- **Arm C (`gemini-4-hydrogen`, `low`, Batch):** **`4` `S0+S1` (`1 S0, 3 S1`), `29` `S0+S1+S2`, `ZWEP 90.6%` (`29/32`)**, **`0.31%` WER / `0.19%` CER**, `$0.02674/p` stress (`$0.0168/p` catalog) — **84% fewer `S0+S1` errors overall than Flash low (`25 -> 4`; `92.3%` fewer on `held_out`: `1` vs `13`)**.
- **Arm D (`Flash low` + `Hydrogen Batch diff-audit`):** `$0.01647/p` stress (`$0.0086/p` production), **`96.3%` precision (`79/82` TP, `2.4%` FPR)**, `19` `S0+S1` / `52` `S0+S1+S2` remaining — excels on prose/archaic/light-diacritic slips (`dispeeded`, `Ofl[ey]`, `485`, `57` diacritic drops), but cannot reliably untangle smashed tables or interleaved 2-column blocks and suffers audit fatigue on pages with 20+ errors (`remarks1804_p0039`, `dict1804_l0165`).
- **Arm E (`Flash low` + 4-rule precision prompt addendum, `16` tuning pp., `$0.00580/p`):** Over-inserted long-`ſ` (`1.566×` gold on `rennell1792_l0210`), hallucinated `h̄`, broke `zumeendaree_l0072` table alignment, and still modernized `dispeeded -> speeded`.
- **NVIDIA Contrast (`$0.00`):** Arm N1 (`nvidia/nemotron-ocr-v1`) scored `51.2%` WER (`18.1%` order-free), `41.5%` CER, `0.0` long-`ſ`, `19.2%` non-Latin; Arm N2 (`nvidia/nemotron-3.5-super-vl-120b-a12b`) scored `16.8%` WER (`14.5%` order-free), `6.7%` CER, `0.0` long-`ſ`, `83.1%` non-Latin while dropping Persian headwords and stripping markup.

**Decided:**
1. **Codify 3-bucket `reader_profile` routing (`src/akshara/extraction/reader_profiles.py`, `src/akshara/compiler/reader_statement.py`, `AGENTS.md` §D7):**
   - Keep `english_prose` (`gemini-3.8-flash` `low` + spelling note, `$0.0031/p`) for clean post-1890 English prose.
   - Add **`english_prose_audited`** (`gemini-3.8-flash` `low` + spelling note + `post_audit_model="gemini-4-hydrogen"`, `~$0.0086/p`) for quirky/archaic prose (17th-c. letters/Factory Records, 1830–1889 prose).
   - Add **`historic_print`** (`gemini-4-hydrogen` `low`, no note, `$0.0168/p`) alongside `tables`, `transliteration`, and `indic_script` for pre-1830 long-`ſ` volumes and 2-column glossaries/dictionaries.
2. **Update 361-book catalog router (`../akshara_radar/src/akshara_radar/catalog_builder.py` & `CATALOG_MASTER.md`):** Route `P5 >= 8` (pre-1825 long-`ſ`) and `P4 >= 14` (2-col glossaries/dictionaries) to `historic_print` (`gemini-4-hydrogen`), and `P5 >= 3` (`<1890` prose) or `P4 >= 9` (Factory Records/chronicles) to `english_prose_audited` at `$0.0086/leaf`.

**Why:** Concentrates `gemini-4-hydrogen` primary spend on the typography/layout classes where Flash systematically drops long-`ſ`, shifts table/2-column blocks, or swaps digits, uses `$0.0086/p` Flash+Hydrogen Batch audit where Flash's rare silent prose/archaic slips are cleanly caught at `96.3%` precision, and preserves `$0.0031/p` Flash on clean modern prose — cutting catalog Batch spend on the current `359`-volume (`161,241`-leaf) `akshara_radar` queue to **`$1,971.19`** (`70` Flash + `100` Flash+H Audit + `189` Hydrogen) vs. **`$2,708.85`** for 100%-Hydrogen (`~$738` saved at production rates).

**Rejected:** `gemini-3.8-flash` `thinking_level="medium"` (3.25× cost, 0% held-out `S0+S1` gain, added diacritic hallucinations); prompt-piling negative/long-`ſ` rules (`Arm E` `1.566×` false long-`ſ` rate); NVIDIA `nemotron-ocr-v1` / `nemotron-3.5-super-vl-120b` as primary readers; migrating 100% of books to Hydrogen primary.

---

## D90 — Gemini 4 `RECITATION` Fast-Path to Flash & Default Flex on Batch Rescues (2026-11-29)

**Context:** On the 434-leaf 600-PPI `english-factories-india-1622-1623-vol-02` run (`g4-hydrogen-batch-v1`, `$10.480864`), `25` dense two-column Index pages (`pp. 390–430`) hit Gemini `RECITATION` under `gemini-4-hydrogen --batch`. Because `--batch` left `service_tier=None` and `_rescue_failed_page` ran the full `D46` live cascade on `RECITATION` (`recitation_retry` -> 2-band split on Hydrogen -> full-page `gemini-4-neon` -> 2-band split on Neon -> `gemini-3.8-flash`), Gemini 4 Hydrogen retries/bands burned `$0.7376` (`0/25` rescued) and Gemini 4 Neon full/bands burned `$1.6249` (`0/25` rescued) — **`$2.3625` (`22.5%` of total book spend) at `0%` yield**, including `$1.0648` wasted on `top` bands whose `bot` band then failed `18/18` (`100%`) of the time — while `gemini-3.8-flash` rescued all `25/25` pages (`$0.6681`). Across all `20` `g4-hydrogen-batch-v1` books in `workspace/runs/`, implicit cache hit rates on Gemini 4 were only `2.4%`–`18.0%` (`5.33%` cached tokens on `efi-02`).

**Decided:**
1. **`src/akshara/extraction/rescue_policy.py` (`is_gemini4_model`, `should_skip_recitation_stage`, `resolve_batch_rescue_service_tier`, `build_gemini_fallback_chain`):** Extracted a focused 57-line policy module wired into `src/akshara/extraction/pipeline.py` (reducing `pipeline.py` from `3,010` to `3,003` LOC, within `config/size_ratchet.json`). When `err.kind == ProviderErrorKind.RECITATION` on a `gemini-4-*` model, skip Gemini 4 `recitation_retry`, skip Gemini 4 2-band splits, and skip `gemini-4-neon` in the fallback chain, routing directly to `gemini-3.8-flash`. Non-`RECITATION` failures (`MAX_TOKENS`, `SCHEMA_INVALID`, transient errors) and non-Gemini-4 primaries keep the full `D46` upgrade-first chain intact.
2. **Default Flex for live Batch rescues (`_run_gemini_batch_primary`):** When `--batch` leaves `service_tier` unset, default live fallback/rescue calls inside `_run_gemini_batch_primary` to `"flex"` (50% token discount with existing automatic fallback to `"standard"` on 503/timeout in `providers/gemini.py`), while honoring explicit `"standard"` or `"priority"` overrides.

**Rejected:** Dropping `MEDIA_RESOLUTION_ULTRA_HIGH` (`2,240` tok/pg) to `HIGH` (saves only `~$0.34`/book on Hydrogen Batch while risking 6pt numerals/diacritics per `HARD_WON_LESSONS.md` §4 line 49); trimming `null`/`false` wire schema defaults (`< 15` output tok/p measured across 252 raw blocks of `efi-02`); removing `[L01]` scanline prefixes (load-bearing against prose `RECITATION`); keeping `gemini-4-neon` in the `RECITATION` rescue chain.

---

## D91 — Anthropic Message Batches API (`--batch`, 50% Discount + Ephemeral Prompt Caching) (2026-11-29)

**Context:** After `E12` showed `claude-opus-5-5` (`low`) and `claude-sonnet-5-5` (`low`) single-page WebP reads achieved `100.0%` ZWEP on clean 1891–1925 English prose, `akshara extract --batch` still gated Stage 2 batching exclusively to `GeminiProvider`, forcing Anthropic runs onto synchronous live pricing (`2×` Batch rate).

**Decided:**
1. **`AnthropicProvider` Message Batches support (`src/akshara/providers/anthropic.py`):** Implement `submit_batch_jobs`, `wait_and_collect_batches`, and `wait_and_collect_batch` against `POST /v1/messages/batches` (`MAX_BATCH_SHARD_BYTES = 180 MiB`, `MAX_BATCH_ITEMS = 10_000`), preserving `cache_control: {"type": "ephemeral"}` on the shared prompt prefix so the 50% Batch discount stacks with prompt caching. Supports shard-level resume via `existing_shards` / `on_shard_submitted`, retry/backoff on transient HTTP/network failures, secret redaction, raw `.jsonl` archival under `evidence/batch_outputs/`, and `is_batch=True` pricing in `_provenance()`.
2. **Pipeline & CLI wiring (`src/akshara/extraction/pipeline.py`, `src/akshara/core/cli_parser.py`):** Allow `(GeminiProvider, AnthropicProvider)` in `batch_primary_mode`, pass `raw_output_dir` and `primary_provider.name` to `CostLedger` batch entries, keep `pipeline.py` at `3,007` LOC (`<= 3,010` ratchet), and update `extract --batch` help text.
3. **Offline tests & D74 review (`tests/extraction/test_anthropic_provider.py`):** Added unit + pipeline tests for sharding, resume, 50%-off + cache-token accounting, error mapping, raw JSONL archival, and pre-batch ceiling enforcement; verified clean by `./verify` (`683 passed`) and an independent D74 second-reader review.

**Rejected:** Writing an Anthropic-specific duplicate of `_run_gemini_batch_primary` (would bloat `pipeline.py` past the `3,010`-line size ratchet); synchronous live-only Anthropic execution (`2×` cost).

---

## D92 — Compiler Architecture Hardening: 12-Rank Acyclic Package DAG, Zero Over-Budget Files, Functional Core Purity, Closed Schemas, Static Typing (`ty`), and `table_collapsed_rows` Routing (2026-12-01)

**Context:** Six modules sat above the 1,000-line size ceiling in `config/size_ratchet.json` (`extraction/pipeline.py` at `3,007` LOC, `compiler/collection_portal.py` at `1,667`, `validation/tables.py` at `1,562`, `compiler/book_ast.py` at `1,522`, `extraction/hotspot_verifier.py` at `1,311`, `extraction/normalize.py` at `1,169`); Zone A modules (`proofing/corrections.py`, `validation/tables.py`) imported pure helpers out of `extraction/`; format renderers coupled directly to one another; `schemas/block_ir.schema.json` (`cells`) and `schemas/book_ast.schema.json` (`nodes`) left `additionalProperties` open; `./verify` had no static type gate or cyclomatic complexity ceiling; and `table_collapsed_rows` (`8` active items across `6` books) was missing from `_TABLE_OPEN_FLAG_CATEGORIES` and `reports.py:table_cats`, misrouting jammed-row table hotspots into `mission_orthography`.

**Decided:**
1. **12-Rank Acyclic Package DAG (`ir/` + `qa/`):** Extracted pure Zone A IR transforms into `src/akshara/ir/` (`types`, `wire_text`, `folios`, `block_upgrades`, `colonial_numbers`, `line_wrap_lexicons`, `line_wraps`, `hyphen_policy`, `table_grid`, `apparatus_order`, `ledger_hashes`, `ast_shapes`), moved `reader_profiles.py` into `core/`, moved offline evaluation harnesses into `src/akshara/qa/`, and severed all `render_* -> render_*` imports via `compiler/inline_markers.py` (renaming `render_print_and_data.py -> render_markdown.py`). Enforced Tarjan SCC (`0` module cycles), strict 12-rank package ordering, and strict Zone A isolation in `test_complete_acyclic_import_dag()`.
2. **Zero Over-Budget Files (`size-budget --fail`):** Decomposed all 6 over-budget modules into cohesive compiler/pipeline passes (`section_assembler`, `chapter_map`, `toc_anchoring`, `ast_note_linking`, `portal_views`, `portal_assets`, `hotspot_detectors`, `hotspot_zoom_helpers`, `batch_runner`, `page_requests`, `page_rescue`, `book_map_and_witness`, `table_witness`, `continuation_arbiter`), emptied `config/size_ratchet.json` to `{}`, and switched `./verify` from `--ratchet` to `akshara size-budget --fail`.
3. **Functional Core Purity, Strict Lint (`C90 <= 25`), Closed Schemas, & Static Typing (`ty`):** Eliminated `datetime.now()` and `os.environ` leaks from Zone A (`test_functional_core_zero_io_and_clock()`, keeping publication-date/env resolution in the imperative shell `library_staging.py`), enforced Ruff `E/F/W/B/SIM/UP/RUF/I/C90` (`max-complexity = 25`), closed `schemas/block_ir.schema.json` and discriminated `schemas/book_ast.schema.json`, added `TypedDict` contracts + `slots=True` across all `@dataclass` definitions (`test_all_dataclasses_use_slots()`), and wired Astral `ty check src tests benchmarks` into `./verify` — proving `0`-node, `0`-character, `0`-SHA256 diff across all `76` shelf `BookAST` + `ReadingAST` editions across every pure refactor commit.
4. **`ReviewCategory` Exhaustiveness & Heuristic Telemetry:** Added `table_collapsed_rows` to `taxonomy._TABLE_OPEN_FLAG_CATEGORIES` and `reports.py:table_cats`, removed 6 zero-emitter phantom category literals across `taxonomy.py`, `reports.py`, `rubric.py`, and `passport.py` (`test_review_category_exhaustiveness_and_routing()`), and added `heuristic_telemetry` (`validator_category_counts`, `discarded_block_reason_counts`, `line_wrap_basis_counts`, `zero_firing_*`) to `akshara benchmark --corpus`.

**Rejected:** Splitting modules into shallow `<150`-line wrapper fragments; breaking public imports consumed by sibling repos (`akshara_proofing`, `akshara_site_v2`, guarded by `test_sibling_repo_public_api_contracts()`); introducing heavy runtime validation libraries (`pydantic`) into tight per-block inner loops.

---

## D93 — Post-D91/D92 Operational Hardening: Lossless `BookConfig.save()`, Subset Batch-Resume & Ledger Dedup, Depth-3 Index Clamping, Hugo Endnote Links, and `RepoPaths` Report Forwarding (2026-12-02)

**Context:** An independent read-only post-landing audit of `D91` + `D92` (`a8e4ddc..c745e96`) found `0` regressions on the `76`-book shelf (`27,035` extracted pages) and `6` latent defects that could trip future books or interrupted runs:
1. `BookConfig.save()` (`src/akshara/core/config.py`) omitted `[reading] original_volume` (`lays-of-ancient-india`, `palas-of-bengal`) and stripped section `#` rationale comments whenever `fetch-archive`, `extract --kind canonical`, `import-legacy`, or `compile --set-active` rewrote `book.toml`.
2. Resuming `--batch` after partial `raw_pages/` writes invalidated completed `evidence/batch_job.json` metadata (`list(saved_cands) == list(candidates)`, or fell back to `2x` live mode on a `1`-page remainder); `page_extract_batch` / `page_extract_batch_vetoed` lacked the per-page ledger deduplication guard on `page_extract_batch_failed`; `AnthropicProvider.wait_and_collect_batch` did not replay cached `evidence/batch_outputs/<job>.jsonl` before HTTP polling; and `post_assembly_audit.py` only passed `raw_output_dir` for `GeminiProvider`.
3. `index_tree.py` (`_shift_levels`, `_attach_to_stack`) clamped nested subentry `level` at `4` while `schemas/book_ast.schema.json` (`d32c8a5`) closed `IndexSubentry.level` at `maximum: 3` (matching `render_typst.py`).
4. `render_hugo.py` (`_HugoSectionCtx.inline`) gated cross-chapter endnote URLs behind `with_book_links=False` for `table`, `list_item`, `margins`, `figcaption`, and footnotes, and `endnote_links.py` omitted `caption_tagged` on `table` nodes.
5. `reports.py` (`generate_edition_reports` -> `_collect_verification_context`) called `book.resolved_extraction_settings()` without forwarding `paths`.
6. `maintenance.py` (`run_repo_doctor`) omitted `ANTHROPIC_API_KEY` from `env_keys_configured`, `pipeline.py` checked `("gemini", arbiter_model)` pricing even for non-Gemini primaries, and `cli_parser.py` `audit-book --batch` help text omitted Anthropic.

**Decided:**
1. **Lossless `BookConfig.save()` (`src/akshara/core/config.py`):** Serialize `[reading] original_volume` when `original_volume_sections` is non-empty and preserve existing standalone `#` section comments on rewrite (`0` diffs across all `124` `books/*/book.toml` files).
2. **Batch subset-resume, ledger dedup, & Anthropic JSONL cache (`src/akshara/extraction/{batch_runner,pipeline,post_assembly_audit}.py`, `src/akshara/providers/anthropic.py`):** Allow completed `batch_job.json` jobs to satisfy non-empty candidate subsets (including `1`-page remainders via `has_reusable_batch_job` while rejecting supersets and requiring exact equality when `complete=False`), deduplicate all three batch ledger stages via thread-safe `ledger.entries`, parse before persisting and replay cached `<job>.jsonl` in `AnthropicProvider.wait_and_collect_batch`, and pass `raw_output_dir` for `AnthropicProvider` in `post_assembly_audit.py`.
3. **Compiler/schema & CLI/doctor alignment (`src/akshara/compiler/{index_tree,endnote_links,render_hugo,reports,library_staging}.py`, `src/akshara/{maintenance,core/cli_parser}.py`):** Clamp `IndexSubentry.level` to `min(3, ...)`, resolve `[[ENDNOTE:...]]` across `table.caption_tagged` and all Hugo inline contexts, thread `paths` into `generate_edition_reports`, report `ANTHROPIC_API_KEY` in `doctor`, gate Gemini arbiter pricing checks to Gemini primaries, and update `audit-book --batch` help text (`$0.00` API spend, `0` changes across all `76` compiled shelf `BookAST`s).

**Why:** Eliminates silent `book.toml` data loss, post-poll crash double-billing, and schema/Hugo validation crashes on future books while keeping `76/76` existing compiled editions byte-identical (`checked=76 changed_count=0`).

**Rejected:** Widening `IndexSubentry.level` to `maximum: 4` in `schemas/book_ast.schema.json` (`index_tree.py` docstring and `render_typst.py` already standardize on maximum depth `3`); keeping `with_book_links=False` in Hugo chapters (every `[[ENDNOTE:...]]` targets a distinct section file); caching unparsed Anthropic batch HTTP bodies before `json.loads` validation.

**Second-reader review (`D74`):** Independent blind `research` review (`0cfed734-6543-40d7-a780-be809c577c6c`, Round 1) inspected all `17` modified files, re-ran `ruff`, `ty`, `size-budget --fail`, `87` domain/governance tests, a `124`-book `BookConfig` round-trip check, and an 8-format end-to-end compile check, returning **`VERDICT: PASS`** with `0` blocking defects (parse-before-cache order in `anthropic.py` and the 3-entry ledger assertion folded in; synthetic-only notes recorded: repeated `[[ENDNOTE:...]]` links if a `colspan > 1` header ever carries an endnote in GFM Markdown, and inline trailing `#` comments / empty `[reading]` blocks [`0` across `124` books]).

---

## D94 — Whole-Shelf `$0` Precision, `BookAST` Block Conservation, Scholarly Apparatus, Multi-Script Subsetting, and Fine-Press Typography (`8fd0bc8..HEAD`) (2026-12-02)

**Context:** Output-first visual and programmatic audit across all `76` compiled editions (`27,035` extracted pages, `255,420` raw IR blocks) surfaced four `$0.00` deterministic quality gaps:
1. **Validator & telemetry precision:** `tables.py` raised `39/90` (`43%`) false-alarm `table_total_mismatch` hotspots across `19` books (double-summed multi-tier subtotals, `Average`/`Mean`/`Per cent` rows, multi-panel vertical tables, ditto-expanded totals, `Rs. a. p.`/`£ s. d.` multi-column carry); `apparatus_and_integrity.py` raised `44/47` (`93.6%`) false-alarm `footnote_marker_mismatch` hotspots on chapter-endnote books (`9` books); `scripts_and_orthography.py` flagged `17th-c.` Record Type paleographic codepoints (`ꝭ`, `ꝓ`, `ꝑ`, `℔`) and `english_prose` IAST macrons as `script_anomaly`; `exam-v1` lacked explicit end-of-line hyphen telemetry; and `akshara benchmark --corpus` lacked `--tier` filtering.
2. **`BookAST` conservation & apparatus assembly:** `assembly_integrity.py` checked only `4` prose block types rather than all `15` content block types (`2` dropped prose blocks + `1` duplicated footnote label on the shelf); woodcut/historiated drop-cap initials (`16` blocks across `eic-first-letter-book-1600-1619` and `letters-from-malabar`) sat detached from headless words (`[E] + lizabeth`); plate engraver/folio chrome blocks (`journey-from-madras` vols I–III) were discarded when no explicit `caption` block existed; printed frontmatter `toc_entry` lines (`57` books) rendered raw dot-leaders with dead page numbers; hyphen/comma/multi-volume index locators missed live links; and `18th/19th-c.` marginal running quotes (`"`) tore mid-word wraps in reading prose (`593` paragraphs across `17` books).
3. **Fine-press typography & multi-script rendering:** Typst Print PDFs had `11` text-overlap pages across `9` books, set `margin_note`s inline as `[...]` brackets instead of outer-margin sidenotes, and omitted generated `cover.svg` covers; non-Latin (`Devanagari`, `Bengali`, `Gujarati`, `Tamil`, `Arabic`, `Hebrew`) and paleographic (`U+A750–U+A7FF`, `U+0360`) glyphs relied on reader OS fallback fonts in EPUB/HTML/Web; `<sc>WORD</sc>` lacked `all-small-caps` (`.sca`) and RTL runs lacked `<bdi dir="rtl">`; and Editorial Web Reader / Hugo missed embedded house fonts, opening small caps, `↑1 ↑2` multi-backlinks, `"Original Title Leaf"` vs `"Prefatory Matter"` frontmatter hierarchy, hoisted repeated-heading footnotes (`17` sections), and hanging-indent glossaries.

**Decided:**
1. **Validator & QA Precision (`src/akshara/validation/{tables,tables_subtotals,apparatus_and_integrity,scripts_and_orthography}.py`, `ir/colonial_numbers.py`, `maintenance.py`, `qa/exam.py`):** Extracted `tables_subtotals.py` under the `1,000`-LOC ceiling; eliminated multi-tier subtotal, `Average`/`Mean`/`Per cent`, multi-panel reset, ditto-total, and pre-decimal carry false alarms (`tables_marked_arithmetic_verified: 330 -> 368`, plus scan-verified compositor total check on `economic-history-india-early-british-dutt` p. 432); suppressed `footnote_marker_mismatch` when body callouts resolve cleanly to section/backmatter endnotes; admitted Latin Extended-D paleography + `℔` and routed `english_prose` macron/underdot usage to informational `rare_character`; added `--tier` benchmark filtering and informational `line_wrap_hyphen_count` / `line_wrap_hyphen_mismatch_rate` in `exam-v1`.
2. **`100%` `BookAST` Block Conservation & Apparatus Assembly (`schemas/book_ast.schema.json`, `src/akshara/compiler/{dropcaps,index_links,page_furniture,plate_figures,prose_seams,section_assembler,section_notes,toc_links,reading_quotes,reading_edition}.py`, `validation/{assembly_integrity,assembly_suspects}.py`):** Enforced exact `block_id` conservation across all `15` content block types (`0 / 197,122` missing across `76` books; `ast_content_blocks_missing: 2 -> 0`, `ast_notes_starting_with_own_label: 1 -> 0`, `suspected_prose_below_footnotes: 16 -> 12`); merged single-letter woodcut drop-caps into `<span class="dropcap">` (`16` blocks, audited via `ornamental_dropcap_initial`); rescued adjacent plate chrome captions on uncaptioned `illustration` leaves; added `toc_links.py` (`should_link_section_toc` gating to frontmatter/contents/preface/introduction/appendix, preserving `[[NOTE:...]]` callouts, qualifiers like `To face page 8`, stacked `235, 236` braces, and multi-entry splits: `5,696` live `.toc-pg` links across `76` books); extended `index_links.py` for ranges and volume-matched locators; and healed marginal running quotes + hoisted repeated-heading footnotes strictly in `reading_edition.py` (`0` diplomatic `BookAST` mutations). Applied scan-verified `canonical.json` fixes in `eic-first-letter-book-1600-1619` (including p. 343 `☞` manicule) and `early-history-of-india-1924`.
3. **Vendored SIL OFL Multi-Script Subsetting & Fine-Press Surfaces (`assets/fonts/noto/`, `core/tags.py`, `compiler/{house_type,typst_template,render_typst,reading_html,render_epub,render_onepage,render_web,web_assets,render_hugo}.py`, `validation/compiled_edition_surfaces.py`):** Vendored `7` SIL OFL 1.1 Noto faces (`NotoSerif`, `Devanagari`, `Bengali`, `Gujarati`, `Tamil`, `NaskhArabic`, `Hebrew`) with conditional WOFF2 subsetting in `house_type.py` (`0` extra bytes on pure English books); added `.sca` (`font-variant-caps: all-small-caps`) and `<bdi dir="rtl">` in `core/tags.py`; brought Web Reader and Hugo to fine-press parity with EPUB/One-Page HTML; and upgraded Typst Print PDFs with collision-free outer-margin sidenotes (`1.55in` outer margin), `cover.svg` PNG rasterization fallback (`76/76` covers), `find_pdf_offpage_spans` guard, and overlap-free headings/captions (`print_pdf_text_overlap_pages: 11 -> 0`, `print_pdf_table_overlap_pages: 0`, `print_pdf_offpage_pages: 0`).

**Why:** Eliminates `100%` of content-block drops and Print PDF overlaps across all `76` editions, lifts `machine_checked` editions from `39 -> 42` (`0` blocked, `76/76` W3C `epubcheck` + TEI RelaxNG `0` errors) at **`$0.00` API spend** (`total_spend_usd` unchanged at `$358.4669`), and delivers uniform fine-press reading quality across Print PDF, EPUB 3, One-Page HTML, Editorial Web Reader, and Hugo while keeping `BookAST`, TEI, Markdown, and CSV strictly diplomatic (`D4`, `D60`).

**Rejected:** Mutating `BookAST` to strip marginal running quotes (violates `D4`/`D60` diplomatic camera-ink preservation); linking `toc_entry` nodes inside `backmatter` publisher advertisements; shipping unvendored/non-OFL fonts or embedding unused script subsets in English-only EPUBs; running paid Zone B experiments before exhausting `$0` compiler, validator, and rendering leverage.

**Second-reader review (`D74`):** Independent blind `research` reviewer (`c9c2c2b0-2a0e-447b-9f92-0bb1e59f6b41`) audited all changed files, whole-shelf `BookAST` passage diffs, `76` compiled editions across all `7` surfaces, and `41` scan/rendered PNGs: Round 1 flagged `toc_links.py` (`[[NOTE]]` prefix clipping, `naoroji-1918` backmatter ad linking, qualifier/multiline tails across `8` books) and `assets/fonts/noto/OFL.txt` copyright attribution; Round 2 caught a `1`-line `None`-fallback in `reading_html.py:Chapter.__init__` on One-Page HTML/EPUB for `naoroji-1918`; final verification returned **`VERDICT: PASS`** (`0` Category A, `0` Category B, exact `5,696`-link `.toc-pg` parity across Web, Hugo, HTML, and EPUB).

---

## D95 — Post-D94 Adversarial Shelf Audit & `$0` Precision Fixes: Additive `"All causes"` & Per-Column `"Average."` Tables, Multi-Figure Plate Overlap Precedence, Dropcap Seam Break, Em-Dash/Cap Running Quotes, and Bottom-Up Typst Margin Compaction (2026-12-03)

**Context:** Deep output-first adversarial audit of `D94` (`8fd0bc8..1103308`) across all `76` compiled editions, `sources/*.originals.pdf` camera scans, and `>= 200` DPI Print PDF renders confirmed structural soundness (`0` cover losses, `0` TOC false links in `156,937` index links, authentic Veda/Avagraha/Record-type glyphs on source scans) while surfacing five concrete deterministic compiler/validator/layout bugs:
1. **`tables_subtotals.py` precision flaws:** `_MEAN_SUMMARY_LABEL_RE` matched `all\s+[a-z0-9]...`, silently exempting additive sum row `All causes` (`imperial-gazetteer-of-india-vol-01-descriptive` p. 560) alongside true means (`All ages` p. 553), while missing `"Rough average."` (`essays-speeches-addresses-writings-naoroji-1887` p. 196, `3` false mismatch errors); `_split_chunk_sections` applied `_first_label` on sparse `subheader` `['', '', 'Average.', '', 'Average.', '']` (`naoroji-1887` p. 439) to the entire `Total......` row, skipping exact sum verification on `Acres`, `Total quantity`, and `Total value`; and `_validate_compound_subcolumns` ignored `is_mean_summary` on `£ s. d.` `"Average."` rows (`poverty-and-un-british-rule` pp. 85, 88, `6` false mismatches).
2. **Multi-figure plate caption leakage (`plate_figures.py`):** Captions sitting *inside* an illustration's unified bbox (`IoA = 1.0`, e.g., `Fig 50.` / `Fig 49.` / `Chavita Maram...` on `journey-from-madras-vol-ii` p. 399 `Plate XX`, and `Fig 10.` / `The long legged goat...` on `journey-from-madras-vol-i` p. 153 `Plate V`) were mis-bound onto adjacent figures by inferred `"below"` polarity and `_SHORT_FIG_NUM_RE`.
3. **Ornamental drop-cap page-seam stitch (`dropcaps.py`, `prose_seams.py`):** In `eic-first-letter-book-1600-1619` p. 239 (`147`), woodcut `'T'` (`p0239-b0003`) was retired with `changed=False` because `p0239-b0007` already held `<sc>the condicon &c: That</sc>`, leaving `can_join_open_paragraph` free to stitch the new bond onto the colon-ended bond on p. 238 (`p0238-b0006`).
4. **Residual mid-sentence running quotes (`reading_quotes.py`):** Lower-deficit paragraphs (`2 <= oq - cq <= 4`, `oq >= 3`, e.g., `eic` court minutes), em-dash breaks (`— “upon` in `mill-vol-1` p. 340), and mid-sentence capitalized lines (`Lord “Aberdeen’s Government` in `naoroji-1887` p. 267) left residual mid-sentence `“` marks intact.
5. **Typst portrait footer-zone margin overflows (`typst_template.py`):** `bot-lim` on `6×9in` portrait pages (`page.height - 0.36in / 0.52in`) sat below the running footer folio (`~594.4pt`), and single-pass downward `_margin-step` pushed dense bottom `#pm` + `#side-note` stacks below the footer (`88` spans across `11` books, e.g., `comprehensive-history-india-v2` p. 426 `y1 = 621.2pt`) despite empty margin whitespace above.

**Decided:**
1. **`src/akshara/validation/tables_subtotals.py`:** Narrow `_MEAN_SUMMARY_LABEL_RE` to `average|rough\s+average|mean|all\s+ages`, add `force_mean_cols: frozenset[int]` to `_ArithmeticSection` (`slots=True`) so per-column `"Average."` subheaders exempt only their specific columns while whole-row `Averages.` (`wilson-1910` p. 53) exempts all columns, and apply the min–max mean-range check inside `_validate_compound_subcolumns(..., is_mean_summary=col_is_mean)`.
2. **`src/akshara/compiler/plate_figures.py`:** In `plan_plate_leaf_captions`, resolve interior/overlapping captions (`best_ioa >= 0.30` and dominating `>= 2×` runner-up) to their enclosing figure *before* polarity / `_SHORT_FIG_NUM_RE` filtering.
3. **`src/akshara/compiler/{dropcaps,prose_seams}.py`:** Mark every retired woodcut-dropcap target paragraph copy with transient `"_starts_ornamental_dropcap": True` (even when `changed=False`, never emitted into `BookAST`) and reject cross-page stitching onto it in `can_join_open_paragraph`.
4. **`src/akshara/compiler/reading_quotes.py`:** Extend `heal_running_quotes` down to `(orig_open_q - orig_close_q) >= 2 and orig_open_q >= 3 and (orig_open_q >= orig_close_q * 2 or deficit >= 5)`, include em-dash `—` before lowercase continuations, and strip capitalized continuation `“` strictly when preceded by `[a-z...][ \t]+$` AND followed by another unclosed `“` before the next `”` (heals `96` nodes across `10` books with `0` nested-quote false strips).
5. **`src/akshara/compiler/typst_template.py`:** Replace single-pass bottom clamping with `_margin-layout-page` + `_margin-slot` (pass 1 top-down clearance, pass 2 bottom-up compaction from `bot-lim`, pass 3 `>= 6.5pt` top-down floor) and tighten `6×9in` portrait `bot-lim` on both `#pm` and `#side-note` to `page.height - 0.85in` (`586.8pt`, clearing the `~594.4pt` folio footer; bottom-overflow spans across all `76` PDFs drop `88 -> 0`).

**Why:** Eliminates all `5` shelf-confirmed defects at **`$0.00` API spend** (`total_spend_usd` unchanged at `$358.4669`), lifts `tables_marked_arithmetic_verified` (`368 -> 371`), drops `ast_plate_caption_overlaps` (`9 -> 3`, remaining `3` are raw rotated caption boxes in `palas-of-bengal` whose pairings match scans), drops portrait footer margin overflows (`88 -> 0`), heals `96` running-quote paragraphs without disturbing diplomatic `BookAST`, and passes `./verify` (`736 passed`, `ruff`/`ty`/`C90<=25`/`size-budget`), `47/47` `assembly-key`, and `76/76` `validate-edition --all --strict-shelf`.

**Rejected:** Exempting `"All <noun>"` indiscriminately (silently suppresses real additive sum tables); unconditionally stripping capitalized `[a-z] “[A-Z]` quotes (corrupts closed nested titles like `“Island Voyage”` and `“Book of Martyrs”`); modifying `same_page_margin_join` or adding `Fig 85.` heuristics pre-emptively after `76`-book validation when `0` intra-shelf occurrences exist (pre-existing `madras-vol-iii` p. 409 non-overlapping `Fig 85.` `[685,604,735,621]` at `IoA=0` above `fig-017` recorded for a targeted follow-up).

**Second-reader review (`D74`):** Independent blind `research` reviewer (`b8530b7c-589b-4637-917a-12a15b1a10e6`) audited `git_diff.patch`, whole-shelf `BookAST` passage diffs (`ast_before_d95` -> `D95`), `validate_tables` across all `57` table books, `heal_running_quotes` across all `76` books, and all `5` rendered `200`-DPI Print PDF plates, returning **`VERDICT: APPROVE`** (`0` regressions, `0` schema leaks, `0` false quote strips, `9` false-alarm table mismatches eliminated; non-blocking pre-existing notes logged: `madras-vol-iii` p. 409 non-overlapping `Fig 85.`, `madras-vol-ii` p. 328 duplicate `377` folio anchor, `truth-about-indian-opium` p. 25 trailing capitalized running quote).

---

## D96 — Zone B Hard Unseen 6-Book Bake-Off (`E13`) & Opt-In `TRIGGER_NEON_V1` + `CROP_SPAN_CHECK_V1` Pipeline Levers (2026-12-03)

**Context:** Ran a 2-stage, blind-adjudicated Zone B bake-off (`workspace/experiments/_zone_b_hard_unseen_20261203/`, `$9.6429` total across `498` Batch calls, `0` errors) on `6` brand-new, unseen `CLEAR_PD` Archive.org `_jp2.zip` books (`epig1894`, `john1852`, `grier1885`, `trade1913`, `fran1782`, `halh1776`; `24` tuning / `24` locked held-out, `0` overlap with `books/` or `exam-v1`). All `794` tuning and `478` held-out disagreements were adjudicated blind-first against 1:1 scan crops, with Stage 1 rules frozen in `stage1_freeze.json` strictly before any `held_out` calls ran. Independent `D74` audit (`d80c2109-ff89-4980-87b6-a9a34739b400`) returned `PASS_WITH_CAVEATS` (`9/10` visual agreement, `0` leakage, `100%` ledger/scorecard match).

**Decided:**
1. **Keep `gemini-4-hydrogen` (`low`, Batch) as Akshara's default Zone B reader (`D90` confirmed).**
2. **Add opt-in `TRIGGER_NEON_V1` page-level escalation (`--route-neon` / `enable_neon_routing: true` in `src/akshara/extraction/zone_b_routing.py`):** Computed at `$0` purely from normalized primary blocks (excluding furniture and U+017F long-`ſ` from diacritic share), escalating a page to `complex_rescue_model` (`gemini-4-neon`, `low`, Batch/live) iff `non_latin_letters >= 20 OR non_long_s_diacritic_share >= 1.5%`.
3. **Add opt-in `CROP_SPAN_CHECK_V1` minimal anchored 1:1 crop verification (`--crop-span-check`, `--crop-span-model`, `prompts/crop_span_check.md`):** Deterministically selects up to `3` high-risk regions/page (footnotes, non-Latin `>= 4`, diacritic share `>= 3%`, `<unclear>`, table strips/ragged rows) at native 1:1 pixels (`<= 2576 px`), requests minimal anchored span edits `{"old", "new"}` (never whole-block overwrites), and applies ONLY globally unique matches passing balanced inline-tag validation.

**Why:**
- On **locked `held_out` (`24` unseen pp.)**, `TRIGGER_NEON_V1` routed `11/24` (`45.8%`) pages and delivered **`+102` net `S0–S2` fixes** (`+110/-8`, `S0 +4/-0`, `0` added-mark regressions, `$0.0080/net` post-Hydrogen / `$0.0046/net` direct replace), beating unrouted `g4-neon` everywhere (`+59` net, `+$1.0603`) on both quality and cost by avoiding Neon's 50-row `S0` `Province | Unit` column-pipe split on `trade1913_l0040` (`unrouted: -43` raw, `+6` excl. that split).
- On **locked `held_out` (`69` native 1:1 crops, `0` downscaled)**, `CROP_SPAN_CHECK_V1` achieved **`95.0%`** `TP/(TP+FP)` (`86.4%` strict incl. partials, `+18` net, `$0.0043/crop`) on `g4-hydrogen` (`arm_e0`) and **`96.9%`** `TP/(TP+FP)` (`86.1%` strict, `+30` net, `0` added-mark FPs, `$0.0097/crop`) on `g4-neon` (`arm_e1`), including `3 TP / 0 FP` table digit fixes with zero alignment damage.

**Rejected:**
- **`gemini-4-hydrogen` `thinking_level="medium"` (`arm_b`, `$1.0418`, `1.58×`):** Permanently rejected — only `+17` net substantive `S0–S2` fixes on tuning (`+80/-63`, raw `+76` incl. table leader-dots), worse `S0` (`+2/-5`), and **`23` added-mark hypercorrection regressions** (3.25× thinking tokens invented unprinted Arabic/IAST underdots). Closes `docs/EXPERIMENTS.md` §7.4.
- **Full-page Claude diff-audits (`arm_d1` Sonnet 5.5 `21.2%` prec, `arm_d2` Opus 5.5 `57.7%` prec):** Permanently rejected — Anthropic's `2576 px` full-page downscale degrades fine diacritics/6pt print.
- **Claude Opus 5.5 1:1 native-pixel crops (`arm_e2`, `77.3%` `TP/(TP+FP)` / `60.7%` strict, `+12` net, `$0.0218/net`):** Confirmed native-pixel cropping rescues Claude from `57.7% -> 77.3%`, but still beaten by both `g4-hydrogen` and `g4-neon` crops on precision, recall, and ROI.
- **Whole-block crop overwrites (`reread.py`):** Rejected due to crop-margin bleed (`E4`); superseded by anchored unique span edits (`apply_anchored_span_edits`).

**Sunset / Review:** Re-evaluate `TRIGGER_NEON_V1` thresholds and `CROP_SPAN_CHECK_V1` whenever a new primary VLM generation lands (e.g., Gemini 4.5/5) or if a future Neon release fixes unruled statistical-table column splitting.

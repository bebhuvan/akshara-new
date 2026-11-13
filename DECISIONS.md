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

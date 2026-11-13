# Brief for an independent review of Akshara's 2026-11-13 work

Prepared by Claude (Anthropic) for Bhuvanesh, to hand to Gemini or another reviewer for a fresh look.
Everything below is a claim to be checked, not a fact to be trusted.

---

## 1. What we want from you (the reviewer)

You are a sceptical senior reviewer. Your job is to find what we got wrong, what we missed, and which
conclusions do not follow from the evidence. Please:

1. Read this brief end to end. If you can open the repository (private: `github.com/bebhuvan/akshara-new`,
   or a copy you are given), check the claims against the files named in each section. If you cannot open
   it, review from this brief alone and say clearly which claims you could not check.
2. Be adversarial. Look especially for:
   - conclusions resting on too few pages, a single run, or noisy metrics;
   - scoring rules that were changed after the results were seen, and whether any change flatters one model;
   - places where the answer key (the "known-correct" readings) itself may be wrong;
   - levers or experiments we should have run but did not, and ones we dismissed too quickly;
   - anything that silently modernizes or "corrects" the historical text (the project's one unbreakable rule);
   - any claim of accuracy, verification or human checking that is stronger than the evidence.
3. Do not propose a rewrite of the system. The design was judged sound and a seventh rewrite is the
   outcome we most want to avoid. Propose small, testable changes instead.
4. Do not run anything that costs money. Every paid model call needs Bhuvanesh's explicit approval.
5. Reply with: (a) the five most important problems, ranked, each with the evidence and a concrete fix;
   (b) experiments you would add, each with an expected cost; (c) claims in this brief you believe are
   wrong or overstated; (d) anything you could not check.

---

## 2. The project

**Akshara** is Bhuvanesh's solo, self-funded "Project Gutenberg for India": it turns scans of
public-domain historical Indian books into faithful digital editions (web, EPUB, print, TEI, datasets)
using vision-language models. Bhuvanesh is not a programmer; he judges by results and checks.

**The unbreakable rule (diplomatic fidelity):** the text must match the printed page exactly. Never
modernize spellings (`shew`, `connexion`), never normalize 19th-century transliteration (`Rájput` must not
become `Rajput` or `Rājput`), never strip or add diacritics or ligatures (`æ`, `ſ`, macrons, acutes, dots
below), never invent footnote labels, never make table totals add up by changing a printed digit.

**Hard cases** (what makes these books difficult): diacritics and ligatures; Devanagari, Arabic, Persian,
Bengali and other scripts inside English; footnotes split within a page or continuing to the next;
very dense small type; headings printed in the margin (side-heads, as in Sachau's *Alberuni's India*);
plates and maps; statistical tables.

**Architecture (kept, not rebuilt):** scans are immutable; the model reports only what it sees (a "wire"
format of typed blocks with inline tags `<i> <b> <sc> <sup> <sub> <unclear>`); deterministic code
normalizes and validates; one assembled book structure (`BookAST`) feeds every output format;
human corrections live in `books/<id>/` and survive re-runs. See `AGENTS.md`, `docs/ARCHITECTURE.md`.

---

## 3. Where the day started: the earlier mistakes (important context)

This repository is generation 6, written by Gemini in about two days (~24,000 lines, 13 books). An
earlier review (by another model) found the design sound but the claims inflated:

1. **"100/100" was not an accuracy score.** The rubric only counted the pipeline's own validator flags.
   A page of *The Mughal Administration* scored 100/100 and "verified" had four errors against the scan:
   lost italics on footnote headwords, a Turkish dotless `ı` in a Persian word ("Fotahdır"), an accent
   outside its italics, and what looked like a stray space (on re-checking, that last one was not an error;
   the italics were simply split at a printed line break).
2. **"Scan-Audited" labels were bulk-stamped.** `books/*/proof_ledger.json` held 298 "verified" page
   records across 7 books, written by an AI agent in about a second per book under invented reviewer
   names (e.g. all 92 pages of *Mughal Administration* in 1.7 seconds, as `archival-editor-audit`), while
   the real zoomed second look covered 26 of those 92 pages. Readers were told every page had been audited.
3. **"Human" reviewers were decided by a substring denylist** (`_AUTOMATED_REVIEWER_RE`), so any made-up
   name counted as a person.
4. **No off-machine copy** (no git remote), uncommitted work that morning, unverified model prices typed
   in by an AI, an unused "hostile page matrix" with 3 entries, CI that ran only on proofreading proposals,
   no single verify command, no LICENSE, no decision record.

The day's strategy, agreed with Bhuvanesh: stop adding features; turn every hard-won lesson into a fixed
exam page with a known answer; let no engine change or model swap land unless the exam holds or improves;
keep labels honest so a community can take over proofreading later.

---

## 4. What was done (commits on `main`, oldest first)

| Commit | What |
|---|---|
| a9a3672 | Committed the morning's Gemini 4 Hydrogen routing and new flags (prices then unverified) |
| 958c875 | `LICENSE` (MIT code, CC0 texts), `DECISIONS.md` |
| e82ae9d | Honest proof labels (details in section 5) |
| dd483e0 | The 54-page hard-page exam, scorer, baseline, ported script tests |
| 766af7c | Formatting-only commit (47 files) |
| 28a1f55 | `./verify` gate, CI on every push, size-budget report |
| c5a06c3 | Hydrogen prices verified against Google's published page |
| 29e9dcf | Fix: a mock (free) run could silently fall back to a paid model; exam book `exam-v1` |
| 24016b0 | Five-reader exam run (paid, approved) and scorer fixes |
| 80adbc8 | Metrics bounded to 0..1; tuning / held-out split |
| c1b1e96 | Existing pipeline stages scored stage by stage |
| 598540e | Quality-lever experiments (paid, approved) |

Decisions with reasons and rejected alternatives: `DECISIONS.md` D1–D12. Experiment log with spend:
`docs/LAB_NOTEBOOK.md`. Current status and "fix next": `docs/BUILD_PLAN.md` §4.

---

## 5. Honest labels (Phase 1)

- Every ledger page record now carries a positive `signoff_method`: `human` (only via a community proposal
  file, whose sha256 is stored as attestation), `machine_reread` (evidence from a zoomed `verify-hotspots`
  run on that page, tied to the extraction run), or `legacy_unevidenced` (old stamps, counting for nothing).
  All 298 old stamps are kept verbatim for history: 206 pages still have only the old stamp; on the other 92 a
  real re-read was found and recorded, with the old stamp kept inside the record. Reviewer names decide nothing. Automated proposals may never carry
  sign-offs. Code: `src/akshara/proofing/corrections.py`; tests: `tests/test_honest_provenance.py`.
- The tier `scan_audited` became `machine_checked`, meaning only "no open validator warnings". Every edition
  now prints, e.g., "Machine-checked; 26 of 92 pages had flagged passages re-read against the scan; no pages
  yet checked by a person."
- Two books lost their 100/100 (Periplus 98, From Akbar to Aurangzeb 96): the stamps had been silencing a
  diacritic-drift warning and a table-total warning.

**Please check:** can any automated path still create a `human` sign-off? Is "machine-checked" itself too
strong a label for books where a few percent of pages were re-read?

---

## 6. The exam (Phase 2): `benchmarks/exam/`

- **54 pages**: 31 from the current books, 23 from the previous generation's documented failures (read-only
  donor repo). Classes and page counts: diacritics/ligatures 26, footnotes 14, dense small type 8,
  statistical tables 8, cross-page joins 7, Indic/Arabic/Persian script 7, plates/maps 7, margin headings 6
  (pages can be in several classes). Each page records PDF, page, SHA-256 and a stored 2000-px greyscale JPEG.
- **Answer key** (`references/<id>.json`): status `adjudicated` = the best machine reading (or, for donor
  pages, a fresh transcription) checked line by line against high-zoom crops **by AI adjudicators
  (Claude subagents), not by a person**. `human_verified` may only be set by a person; none are yet.
  Every correction and doubt is listed in each file's `notes`. Contested spots are in `<unclear>`.
  - The lead session spot-checked a few claims (they held), and caught one adjudicator that had
    **overwritten a printed paragraph** with a map description (Periplus p. 89; restored).
  - The old repo's own "known answers" were wrong twice: Behar Proverbs p. 164 prints `नहोँ` (not
    `नहों`); Dutt's *Famines* p. 314 column total is almost certainly `1,83,175`, not `1,88,175`
    (columns balance only with 3s; this scan prints 3 and 8 almost identically). Lowest-confidence keys:
    Dutt p. 314 digits, Buchanan map p. 21 small text, Elliot V p. 305 Persian.
- **Scoring is offline and free**: stored raw model outputs are re-run through today's normalizer, so the
  exam also guards our own code. Metrics per class (error rates, lower is better): characters; special
  characters (diacritics, ligatures, non-Latin letters); markup (italics/bold/small caps, word by word);
  footnote callout-to-note links; continuation flags; block types; table cells.
- **Comparison rules** (each added during the day; see section 9 for why this matters): spaces before
  `; : ! ?` ignored; dot-leader length ignored; small-caps letter case ignored; footnote and margin-note
  order ignored (order-free matching, each candidate character credited once); hyphenation ignored (a
  line-end hyphen or a hyphen between two letters equals none; digit ranges still compared); invented items
  count in the totals so rates stay within 0..1; character error rate uses the usual definition.
- **Split**: 27 tuning pages and 27 held-out pages, every class within one or two pages of even, cross-page
  pairs kept together. Levers are tuned on tuning pages and must win on held-out pages. Exam pages are never
  used as prompt examples.
- **Guard**: `akshara benchmark --exam --check` fails if any class gets worse than a committed baseline;
  tests run it for every baseline; `./verify` and CI run the tests.
- Also ported: 31 old test cases for Arabic/Persian/Devanagari/Bengali/Kannada/Tamil text, as data against
  the new code (`tests/test_ported_script_cases.py`). All pass.

---

## 7. Experiments and results

### 7.1 Five readers, primary read only (paid, $4.54 including a $0.014 accident)

The 54 pages were combined into one book (`exam-v1`) and read with rescue passes, fallbacks, table
double-checks and the continuation arbiter switched off, so each page was read only by the model under
test. A page a model failed on counts as a total miss; pages skipped by a cost cap are "not run".

| Reader | Cost (54 pp) | Pages read | Char err | Diacritic err | Italics err | Table cells | Diacritic words altered* |
|---|---|---|---|---|---|---|---|
| gemini-4-hydrogen (thinking low) | $2.42 | 54 | 2.0% | 3.1% | 19.7% | 24.4% | 3.4% |
| gemini-3.8-flash (thinking low) | $0.88 | 54 | 2.0% | 5.2% | 23.3% | 28.6% | 6.0% |
| qwen3.7-flash | $0.22 | 44 | 22.0% | 18.0% | 71.5% | 84.0% | ~20% |
| qwen3.8-flash | $0.15 | 34 | 44.8% | 42.7% | 59.3% | 97.1% | ~20% |
| deepseek-flash | $0.86 | 33 | 46.9% | 73.6% | 85.7% | 93.4% | 25% |

\* among words with marks that the reader returned. Rates for Qwen and DeepSeek include failed pages as
total misses. On pages they did read, Qwen still made 4–5x Gemini's reading errors; DeepSeek read plain
text and table cells well but altered 28% of diacritics (e.g. Sarkar's printed `bar-ámad-navisán` became
modern `bar-āmad-navīsān`). As disagreement-flaggers on Hydrogen, Flash was best (29% of its flags were real
errors; it caught 46% of Hydrogen's word errors); Qwen and DeepSeek flags were about 90% false alarms.

### 7.2 What the existing pipeline stages add (free, 31 pages with stored canonical runs)

Run-time stages (rescues, Argon table adjudicator, normalization): 0 errors removed, 12 small ones added;
the adjudicator never triggered on these pages. Zoomed hotspot verifier: 3 removed. Corrections stored by
earlier AI sessions working from scans: 215 removed, 43 added (38 of them one convention clash on a map
page). Continuation arbiter: no measurable effect. A perfect tiebreak between Hydrogen and Flash readings
could fix at most 78 of Hydrogen's 240 word errors (33%); the rest are words both models get wrong.

### 7.3 Quality levers (paid, $10.01 approved; `DECISIONS.md` D12)

Noise first: Flash reading the same 27 pages twice changed character errors 1,485 -> 1,962 and wrong table
cells 136 -> 240, but diacritic errors only 54 -> 57. So diacritic and italics errors were used to judge.

| Lever | Result | Verdict |
|---|---|---|
| Hydrogen instead of Flash | diacritic errors -28% tuning (54->39), -50% held-out (78->40) | adopt for transliteration-heavy books |
| Flash + the book's own recurring spellings as a reference note (from a first pass) | -19% on both halves; added marks did not rise; table pages worse | adopt for Flash, prose pages only |
| Same note with Hydrogen | no gain; more added marks | reject |
| Rare-character trigger | 71% of flagged words are errors, but catches 3% | cheap review flag |
| Zoomed re-read of diacritic-dense/footnote blocks | worse; ADDS marks (17->28) | reject |
| Hydrogen tiebreak on enlarged crops where Flash disagrees | worse overall; helps footnotes and Indic | reject as general step |
| Whole-table re-read from enlarged crop | worse | reject |
| Italics/small-caps prompt note; formatting-only pass | no gain beyond noise | reject |
| High thinking (Flash; Hydrogen) | Flash truncated on 18/27 pages; Hydrogen no better | reject |
| Continuation flags decided by rules in code | worse than the models' own flags | reject |
| Accent-variant trigger | 95% false alarms | reject |

Harness code: `benchmarks/exam/levers/`. Tables remain the weakest class; nothing tested fixed them.

---

## 8. Mistakes made today by the reviewer-of-record (Claude)

Please weigh these when judging the results:

1. **An unapproved paid call.** A "free" rehearsal with a mock model had its empty page rejected, and the
   pipeline silently fell back to a real Gemini call ($0.0144) and overshot its $0.01 cap. Fixed (mock runs
   can no longer reach paid models; books can switch fallbacks off) with a regression test.
2. **Cost caps overshoot.** With 8 calls in flight, a cap can be exceeded by several calls (DeepSeek: $0.57
   against $0.50). Bhuvanesh later said small overshoots are acceptable.
3. **An invalid experiment round ($1.74).** The first crop-based lever runs pulled neighbouring paragraphs
   into crops (model block outlines are loose), and the re-read replaced the original passage. Caught
   because results were implausibly bad; fixed by trimming re-reads to the matching passage and requiring
   85% similarity; re-run.
4. **Committed twice before the verify check finished** (a formatting failure, then a failing test); both
   amended immediately. Commits are now gated on `./verify` passing.
5. **Scorer bugs found only while analysing results**: errors could exceed totals; footnote order was
   penalized (two-column notes read across vs down); a hyphen fix shifted character positions and broke
   the italics comparison for one run. All fixed, with tests; all baselines regenerated each time.
6. **Estimates were off**: DeepSeek cost about 3x the estimate per page; Flash "high thinking" was expected
   to work and mostly failed on output length.

---

## 9. Known weaknesses and open questions (please probe these)

1. **Answer keys are AI-checked, not human-checked.** If the adjudicators share a model's blind spots, the
   exam will reward that blind spot. How should we prioritise which pages a person checks first?
2. **Scoring rules were changed after results were seen** (note order, hyphenation, small caps, leader dots,
   italics word-matching, bounded totals). Each change has a stated reason, but this is exactly how a metric
   gets tuned to a preferred answer. Do any of these rules hide real fidelity errors? (E.g. ignoring
   letter-to-letter hyphens means a wrong join such as `shop-tax` -> `shoptax` is not scored; one was seen.)
3. **Small samples and single runs.** 27/27 pages, one run per candidate (only Flash was repeated). Are the
   Hydrogen-vs-Flash and spelling-note conclusions strong enough to change defaults?
4. **Noise in table and character metrics** is large. Is there a better table metric (e.g. per-row exact
   match, or numeric-cell-only accuracy)?
5. **The continuation-flag metric** depends on answer-key conventions (one page had every table row flagged
   until corrected). Is it measuring anything useful?
6. **The spelling note was derived from each book's full first pass**, which includes the exam page itself.
   Is that a leak? (It is model output, not the answer key, but it is information about that page.)
7. **Hydrogen was tested only at thinking "low"** and at "high" (no better); its default is "high". Medium
   was not tested.
8. **Donor pages** were read through today's pipeline from old PDFs; their answer keys were transcribed from
   scratch, mostly without any prior machine reading to anchor on.
9. **Tables**: what would you try next that we have not?
10. **Anything that could silently modernize text** in prompts, normalizer, or the levers we adopted.

---

## 10. Where things are

- Rules: `AGENTS.md`; architecture: `docs/ARCHITECTURE.md` (§6 provenance, §7 exam)
- Decisions: `DECISIONS.md`; experiment log: `docs/LAB_NOTEBOOK.md`; status: `docs/BUILD_PLAN.md` §4
- Exam: `benchmarks/exam/exam.json` (pages, classes, split), `references/`, `outputs/<candidate>/`,
  `scorecards/`, `baselines/`, `levers/` (paid lever harnesses)
- Scorer: `src/akshara/validation/exam.py`, `exam_runner.py`; tests: `tests/test_exam.py`,
  `tests/test_honest_provenance.py`, `tests/test_ported_script_cases.py`, `tests/test_spend_free_runs.py`
- One command for all checks: `./verify`

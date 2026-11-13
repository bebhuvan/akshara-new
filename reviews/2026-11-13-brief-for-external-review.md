# Brief for an independent review of Akshara's 2026-11-13 work

Prepared by Claude (Anthropic) for Bhuvanesh, to hand to Gemini or another reviewer for a fresh look.
Everything below is a claim to be checked, not a fact to be trusted.

---

## 1. What we want from you (the reviewer)

You are a sceptical senior reviewer with strong vision. Your job is to judge the quality of the work with
your own eyes, find what we got wrong or missed, and say what would genuinely raise the quality of the
editions. Read this brief, then `docs/EXPERIMENTS.md` (the canonical experiment record) in full.

### 1.1 Judge the quality yourself, by looking at the scans
Do not take our scores on trust. Use your own vision on the page images:
- For each exam page, open `benchmarks/exam/scans/<id>.jpg` (2000 px; ask Bhuvanesh for the source PDF page
  when you need more zoom for fine diacritics or small type), and compare it with:
  - the answer key `benchmarks/exam/references/<id>.json`: is it really what is printed? List every
    disagreement with the exact characters, and say how sure you are;
  - the readings in `benchmarks/exam/outputs/g4-hydrogen-exam-v1/` and `g38-flash-exam-v1/`: what kinds of
    errors do the models actually make, and do our scorecards (`benchmarks/exam/scorecards/`) reflect them?
- Start with the fragile pages: Dutt p. 314 (is the contested digit a 3 or an 8? see `docs/EXPERIMENTS.md`
  §3), Buchanan p. 21, Elliot V p. 305, Mughal Administration p. 41, and the Palas of Bengal verse pages.
- Say plainly where you think the answer key is wrong, where a metric hides real errors, and where a model
  is better or worse than its score suggests.

### 1.2 Find real ways to improve quality, with no gimmicks
We want quality gains that come from reading the print better, not from making the numbers look better.
- **Not acceptable:** changing scoring rules until a model wins; prompts that contain exam text or its
  answers; tricks that only help on these 54 pages; "fixes" that guess, normalize or modernize text; voting
  or tiebreaks that choose a reading without looking at the image; adding stages whose benefit is unmeasured.
- **Acceptable:** better reading (model choice, image preparation, instructions grounded in what is printed),
  structure decided from evidence on the page, and flags that send a person to look at a specific spot.
- For each proposal give: the error class it targets, why you believe it works (ideally pages you looked
  at), how to test it on the tuning half and confirm on the held-out half, the expected cost per page, and
  the risk to fidelity.

### 1.3 Be adversarial about our conclusions
Look especially for: conclusions resting on too few pages or a single run; scoring rules changed after the
results were seen (listed with reasons in `docs/EXPERIMENTS.md` §3) and whether any flatters one model;
experiments we dismissed too quickly; anything that could silently modernize text; any claim of accuracy,
verification or human checking that is stronger than the evidence.

### 1.4 Keep the documentation canonical
If you are able to edit the repository (or you hand back edits for Bhuvanesh to apply):
- `docs/EXPERIMENTS.md` is the **single canonical record of all experiments**. Add your findings and any
  experiment you run or propose there (results table, open questions, change log at the bottom). Edit
  results in place when they change; do not start a second experiments file.
- Record durable lessons in `docs/HARD_WON_LESSONS.md` (section 5 holds the measurement laws), decisions
  as new numbered entries appended to `DECISIONS.md` (append-only; never edit old ones), short dated run
  entries in `docs/LAB_NOTEBOOK.md` (15 lines or fewer each), and the status list in `docs/BUILD_PLAN.md` §4.
- If you find a disputed answer key, fix it in `references/<id>.json` with a line in its `notes` saying who
  changed what and why; never set `human_verified` (only a person may).
- Keep `./verify` passing; follow `AGENTS.md` (no new top-level docs, no secrets, no paid calls without
  Bhuvanesh's OK).

### 1.5 Rules
- Do not propose a rewrite. The design was judged sound; a seventh rewrite is what we most want to avoid.
- Do not run anything that costs money. Every paid model call needs Bhuvanesh's explicit approval.
- If you cannot open the repository, review from this brief and `docs/EXPERIMENTS.md`, and say which claims
  you could not check.

### 1.6 What to send back
(a) Your own visual quality assessment: answer-key errors you found, the model error patterns you saw, and
whether the scores tell the truth; (b) the five most important problems, ranked, each with evidence and a
concrete fix; (c) your proposals to improve quality (no gimmicks), each with test plan and cost;
(d) claims in this brief or in `docs/EXPERIMENTS.md` you believe are wrong or overstated; (e) anything you
could not check; (f) the documentation edits you made or propose.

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
| d12704b | This review brief |
| (next) | Canonical `docs/EXPERIMENTS.md`, new lessons in `docs/HARD_WON_LESSONS.md` §5, brief updated |

Decisions with reasons and rejected alternatives: `DECISIONS.md` D1–D14. Experiment log with spend:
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

## 6. The exam, the experiments and their results

All of this is in **`docs/EXPERIMENTS.md`**, the canonical record: the experiment protocol (§2), how the
54-page exam and its answer key were built and scored, including every comparison rule and why it was added
(§3), the candidates on record (§4), the four experiments and their costs (§5), all results (§6: noise,
five readers, pipeline stages, levers) and the open questions (§7). Please read it in full.

In one paragraph: Gemini 4 Hydrogen reads best (about a third to a half fewer diacritic errors than Gemini
3.8 Flash, at 2.7x the cost); Qwen and DeepSeek alter a fifth to a quarter of marked words and are unfit as
text sources; the pipeline's automatic later stages add almost nothing; of eleven levers tried, only the
stronger reader, a book-spelling note for Flash on prose pages, and a rare-character review flag helped;
zoomed re-reads added accents the printer did not print; tables remain the weakest class and nothing fixed
them. Paid spend for the day: about $14.6, all approved.

---

## 7. Mistakes made today by the reviewer-of-record (Claude)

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

## 8. Known weaknesses (please probe these first)

1. **The answer keys were checked by AI, not by a person.** If the adjudicators share a model's blind spots,
   the exam rewards that blind spot. Your own visual check (§1.1) matters most here.
2. **Scoring rules were changed after results were seen** (`docs/EXPERIMENTS.md` §3). Each has a reason, but
   this is how a metric gets tuned to a preferred answer. One known cost: wrong hyphen joins are not scored.
3. **Small samples, single runs.** 27 tuning and 27 held-out pages; only Flash was repeated.
4. **A headline lesson may rest on a wrong answer.** `docs/HARD_WON_LESSONS.md` law 6 (models
   "self-reconciling" Dutt's totals) assumes the printed digit is 8; our check suggests it is 3.
5. **Tables**: no lever helped; is the table metric itself sound?
6. **The spelling note** was derived from each book's full first pass, which includes the exam page itself.

---

## 9. Where things are

- Rules: `AGENTS.md`; architecture: `docs/ARCHITECTURE.md` (§6 provenance, §7 exam)
- **Canonical experiment record: `docs/EXPERIMENTS.md`**; laws: `docs/HARD_WON_LESSONS.md` (§5 measurement laws)
- Decisions: `DECISIONS.md`; per-run log: `docs/LAB_NOTEBOOK.md`; status: `docs/BUILD_PLAN.md` §4
- Exam: `benchmarks/exam/exam.json` (pages, classes, split), `references/`, `outputs/<candidate>/`,
  `scorecards/`, `baselines/`, `levers/` (paid lever harnesses)
- Scorer: `src/akshara/validation/exam.py`, `exam_runner.py`; tests: `tests/test_exam.py`,
  `tests/test_honest_provenance.py`, `tests/test_ported_script_cases.py`, `tests/test_spend_free_runs.py`
- One command for all checks: `./verify`

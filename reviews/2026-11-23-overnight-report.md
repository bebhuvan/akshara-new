# Overnight report: assembly quality, agent rules, reviews (2026-11-23)

Branch: `assembly-quality-and-agent-rules` (not merged, not pushed). Spend: $0 (no paid model calls; the
Gemini review used the Antigravity CLI, not the project's API key). Decisions: D49–D53 in `DECISIONS.md`.

## In plain words

The published books are measurably better and the pipeline is smaller. Every fix was proven first on the
scans and on all 66 books (a before/after build of every book), then reviewed by other models trying to
break it; those reviews found real mistakes in my own fixes, which are fixed too. Nothing paid was run:
five paid experiments are proposed below with costs, for you to approve or not. The working rules (how to
audit, how to change the pipeline, how to keep claims honest, how to keep code from bloating, how to write
skills) are now in `AGENTS.md`, which every agent reads, and in three skills both Claude and Gemini load.

## What changed in the books (all 66 rebuilt from the new code)

| Problem readers saw | Before | After | How it was proven |
|---|---|---|---|
| Footnote text glued into the main text (incl. your *Early Travels* case) | 22 notes in 12 books | 21 fixed; 1 withdrawn (*Early History* p. 451, see open item 4) | each case checked on the scan; 40 scan-checked corrections kept |
| Paragraphs split at a page turn by a picture (mostly Beveridge, rated 100.0) | 173 suspects | 13 |  whole-shelf before/after build; every non-Beveridge change read; all Beveridge merges checked mechanically |
| Title page missing the book's title | 29 books | 0 | a log of every block the rule removed: 29 titles, 0 real running heads |
| Margin notes silently dropped | 37 in 8 books | 0 (9 bare "CHAPTER" shoulder heads are dropped on purpose) | before/after builds: 37 recovered, each on its own page's table or paragraph |
| A whole opening paragraph deleted (Dutt, *Famines*) | 1 | 0 | root cause traced to a 1-character correction anchor |
| Literal "\n" shown on screen | 157 in 6 books | 0 | decoder + counter share one rule |
| Wrong note links / running head as heading (*Palas* p. 65, *Akbar* p. 329) | — | fixed | found by an independent audit, re-checked on the scan |
| Table split in two by a stray block; a packed two-row table row | 3 | 0 | rows compared before/after |

Scores did not move, and that is expected: the rubric counts known problems, not accuracy. The new
counters in `akshara benchmark --corpus` (`ast_*`, `suspected_*`) now track these classes on every run.

## What changed in the pipeline

- **Rules for agents** (`AGENTS.md` §A–C, §F; D50): audit the published output against the scan; detector
  hits are suspects, not findings; prove before fixing, test first; one-book problems get corrections, not
  code; heuristics need three books of evidence; every number comes from a command run that session.
- **Anti-cruft rules + size ratchet** (`ARCHITECTURE.md` §9; D52): files over 1,000 lines may shrink but never
  grow, enforced by `./verify`. Four focused modules split out (`compiler/margin_notes.py`, `prose_seams.py`,
  `page_furniture.py`, `proofing/ledger.py`); `book_ast.py` 3,559 → 3,244 lines, `corrections.py` 998 → ~640.
  One rule with no correct hits on the shelf was deleted rather than tuned.
- **Safer corrections:** short or empty anchors can no longer silently land on the wrong block; all 1,669
  corrections for the 66 compiled books still apply.
- **Skills:** `akshara-audit`, `akshara-change` (in the repo) and `verify-before-claiming` (global), all linked
  for Gemini. The audit skill was tried on three books by a Sonnet agent and improved from its feedback.
- **Docs:** "Akshara has no documentation" is false (~3,600 lines plus 119 book dossiers). 12 wrong or stale
  statements fixed; README now has prerequisites and a stranger's quickstart.

## Who found what (reviews run tonight)

| Reviewer | Found and confirmed | Wrong or unverifiable |
|---|---|---|
| Adversarial Claude subagent | short-anchor gap through block ids; a sign-off re-hashed without evidence; TeX risk in the "\n" decoder; overstated numbers | — |
| Sonnet docs reviewer | 12 wrong/stale doc claims; no deploy docs | — |
| Sonnet scan verifier | all 20 spills real; 15 more continuation blocks; one wrongly flagged block | — |
| Sonnet 3-book audit | note labels misread (*Palas*); running head as heading (*Akbar*); new classes below | plate captions (unconfirmed) |
| Second adversarial Claude subagent (after all fixes) | 27 more margin notes dropped beside repeated table headers; the missing-block check fooled by repeated text; note text below footnotes on the same page (new counter, 118 suspects); `--ratchet --max-lines` bug; several of my numbers off | no high-severity defects; figure rule, title-rule deletion and module moves confirmed on scans and in builds |
| Gemini 4 Neon (sandbox) | empty-anchor gap; spill detector stopping early (real spill on *Early History* p. 483); skipped "Contents of…" chapters; ratchet `--tighten` bug; stale exam baselines (verified, below) | could not open the scans in its sandbox, so its scan claims were labelled unchecked; its counts were from a slightly older checkout |

## Still open (with evidence; not fixed tonight)

1. **Index structure:** sub-entries flattened and wrapped lines split into separate entries (3 of 3 audited
   books). Needs an index model in the compiler: a real feature, worth its own session.
2. **Heading levels** for identically printed headings vary within a book (3 of 3 audited books): levels
   are per-page guesses never reconciled book-wide.
3. **Back-of-book notes** (Loveday, 57 callouts): needs a declarative endnote mapping in `book.toml`.
4. **Two-column notes split by a figure are assembled column by column** (*Early History* p. 451, so its fix was withdrawn), and **paragraph breaks inside multi-paragraph footnotes** are lost; most same-page multi-block notes (420)
   are correct two-column joins, so this needs layout evidence and an answer key first.
5. **Note text printed below a footnote** and typed as body (new counter: 118 suspects in 22 books, mixed; e.g. *Musalmans* p. 105, *Religion of the Veda* p. 213); **13 remaining split-paragraph suspects**; 75 dead-callout suspects (57 Loveday); inscription lines typed
   as prose (*Palas*); one list item wrongly continued (*Palas* p. 79–80).
6. **Assembly answer key** (~40 hand-confirmed spreads) is still the most important missing piece: it would
   let every assembler change be scored for correctness, not just for change.

## Paid proposals (need your yes; estimates, not measured)

| # | What | Why | Estimate |
|---|---|---|---|
| 1 | Re-run Flash ×2 and Hydrogen ×1 on the 54-page exam | Verified tonight: their stored exam reads (13 Nov) predate the 14 Nov fix that re-read 23 pages from clean camera scans (D23), so the Flash-vs-Hydrogen reader choice partly rests on corrupted inputs. Only Neon's reads are clean. | ~$2 batch / ~$4 live (Gemini's estimate from `EXPERIMENTS.md` unit costs) |
| 2 | Neon close-up re-reads of `<unclear>` words outside *English Factories* II | 222 open items in 16 books; rehearse on 30 first | ~$0.50 rehearsal, then ~$5 (D49 measured ~$0.025 per crop) |
| 3 | Clean scan for *English Factories* II, then re-read | 722 of the shelf's 1,286 `<unclear>` marks come from ~28 damaged leaves of one bitonal scan | download: free (needs your OK); re-read ~$1–3 |
| 4 | Neon re-reads of three fold-out tables in *Journey from Madras* III (pp. 11, 13, 121) | 81 of 132 open table-total mismatches; look like single misread digits | ~$2–5 |
| 5 | Whole-page "fresh eyes" sweep (scan beside assembled page, findings only) | the only way to find classes no rule flags; measure its catch rate on pages with planted defects first | ~$0.10 rehearsal; ~$0.002/page after |

Also free but needs your OK to download: score Archive.org's own OCR text for the exam pages with the same
scorer, to settle "better than traditional OCR" with a number.

## Checks run at the end

All 66 editions rebuilt from the final code. `./verify` passes (426 tests, including the size ratchet);
`akshara validate-edition --all --strict-shelf` 66/66 valid; `akshara doctor` no issues; corpus replay
against the morning snapshot shows no regression (tables 1,322 → 1,320 because two split tables are whole;
unlinked footnotes 37 → 36). New counters at the end: escaped `\n` 0; content blocks missing 1 (a footnote
deduplicated on purpose under D48); split-paragraph suspects 13; footnote-spill suspects 2 (one false alarm,
one page whose fix was withdrawn); note text below a footnote 118 suspects (new, mixed). Stale machine
sign-offs: 0. Score changes: *Gazetteer* II 96.8 → 99.8, *Palas* 86.4 → 89.4; all others unchanged.

## Not checked

- Visual rendering of the rebuilt web/EPUB/print editions (only the data and text were compared).
- Beveridge merges were checked mechanically (all 152 merge points end mid-sentence and continue in
  lowercase) and by reading a random sample of 10, not one by one.
- The three new audit classes (index, heading levels, inscriptions) were confirmed in three books only.

---

## Addendum: fixes from the two independent audits (later on 2026-11-23)

Inputs: the read-only Opus audit and Gemini "chief architect" audit of all 66 books. Every claim acted on was
re-checked on the data and, for text, on the page scan. Decisions D55–D59. Spend: $0. Not pushed or merged.

| What | Audits said | Found on the data | Now |
|---|---|---|---|
| Missing-block check blind (read `quality_summary`; skipped table titles, rows, figures) | both | true; *Faridpur* p. 160 sentence deleted but "present" | exact by id over `sections[]` + explicit `discarded_blocks`; 1 on the shelf (the D48 footnote) |
| Table titles lost | Opus 18 in 8 books; Gemini 40 in 13 | **38 in 11 books** (+20 bare "PAGE" heads dropped on purpose) | 0; whole-shelf diff: 30 passages in 11 books, all read |
| Title halves split across a two-page spread | not reported | found reading the diff (*Famines* pp. 312–316) | joined, `<unclear>` marks kept |
| Figure listed before the continuing text splits a sentence | Gemini (*Comprehensive History* I p. 68) | true, on the scan | 11 paragraphs rejoined in 4 books; split-paragraph suspects 13 → 3 |
| Budget reservation leaks → workers wait forever | Gemini | true at all 16 call sites | `with ledger.slot()` everywhere; a test forbids bare reservations |
| Batch rescue hitting the ceiling discards paid pages | Gemini | true | page marked fail-closed, loop continues |

Checked on scans: *Gazetteer* II pp. 410, 420; IV p. 314; *People of India* p. 453; *Faridpur* p. 160; *Moxon* p. 12;
*Comprehensive History* I p. 68; *Essays* p. 200; *Famines* pp. 312–315; *Poverty* p. 191; *Etheridge* pp. 193, 201.
Nine signed-off pages (12 check items across six books in commit `4128345`) whose published text changed got scan-check records. 40 editions recompiled; each matches a
fresh build of the final code exactly. Gates: `./verify` (446 tests), corpus replay vs. the morning snapshot (no
regression), `validate-edition --all --strict-shelf` 66/66, `doctor` clean.

Audit claims that were wrong or imprecise: Opus's "18 titles in 8 books" (undercount); Gemini's "17 genealogical
titles dropped" (14; three were typed as figure captions and survived). Gemini's code diagnoses (scalar caption,
leading illustration, slot leaks, batch rescue) were all correct.

Adversarial review (Sonnet subagent, after the fixes): no high-severity findings; 3 medium and 4 low, all on synthetic
pages, none on the shelf; 4 fixed (D59), 3 accepted and recorded.

**Not checked / open:** the 11 rejoined paragraphs were read as text, only p. 68 on the scan; one-book placements to
fix by correction (*Essays* p. 200 summary line now above the next table; *Etheridge* pp. 193, 201 spread-heading
fragments); 22 untouched editions lack the new (empty) id fields until their next compile; headings, figure captions,
index entries and imprints are still checked by text, not id. Larger redesigns deliberately not started: footnote
containers, plate groups / shared legends, index tree, book-wide heading levels, rubric/status card, editorial note.

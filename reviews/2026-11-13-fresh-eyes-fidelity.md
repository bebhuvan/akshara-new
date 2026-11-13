# Fresh-eyes review: the 2026-11-13 fidelity and exam-scorer work

Reviewed up to: 93a3f3f (scope `git log 5e2c2db..93a3f3f`, 22 commits, D16–D22)
Reviewer model: Claude Opus 5.5 (separate session; did not write this code)
Gates: `./verify` run on a clean copy of 93a3f3f (so the real checkout was not touched): format ok, lint ok,
195 tests passed, exam guard ok, `uv audit` no known vulnerabilities, size budget reports 6 files over 1,000
lines (report only). **All green.**
Method: read the diff and the code it depends on; re-scored every stored exam reading with the library's own
scorer (free, no model calls, nothing written to the repo); probed the scorer, the layout guard and the
prompt-leak guard with small made-up inputs; checked `benchmarks/table_check/` and
`benchmarks/accent_check/` against the decisions that cite them. No model or API calls were made.

## In plain words

The day's code changes mostly make the editions more honest: the verifier no longer strips printed accents
or invents footnote numbers, the table adjudicator that picked digits by arithmetic is off, control characters
are flagged instead of silently removed, and the exam numbers in D16 and D20 reproduce exactly from the
stored readings. The biggest problem is in the evidence, not the code: the table check (E5) that keeps tables
on Flash decided most of Hydrogen's "misreads" by checking which digit makes the totals add up. That is the
same arithmetic reasoning D22 bans in the pipeline. Counting only what the ink clearly shows, the two
readers misread about the same number of figures, and Hydrogen puts far fewer figures on the wrong row. Three
checks are weaker than the docs say: the prompt-leak guard misses words that contain an `<unclear>` tag, the
alternative-layout guard ignores punctuation and digit order, and the new D20 prompt rules were written from
failures seen on held-out pages. The public line "verified by two people" no longer matches the rule since D18.

## Findings

### 1. [high] The table check that keeps tables on Flash (D17) decided most "misreads" by arithmetic
- Where: `benchmarks/table_check/adjudication.json` (method and verdicts); `DECISIONS.md:433` (D17 "Tables stay
  on Flash"); `docs/EXPERIMENTS.md:137` (E5 row) and §7.2
- Failure: of the 10 figures counted as Hydrogen misreads, 7 have the evidence "ambiguous glyph; row/column
  total needs X" (Dutt p. 316: `22,800`, `125,860`, `258`, `1,583`, `8,910` ×2, `7,180`, `1,786`). Only two are
  decided by the ink (`688,314` "scan shows 9", Opium p. 31 `19` "scan shows 10"). Flash's clearly wrong figures:
  `*982` (scan shows 3), `1 7/16` (scan shows 1 1/16) and `898,053`. Counting only verdicts settled by the ink,
  figure misreads are roughly Flash 2–3, Hydrogen 2, with the 7 ambiguous ones unsettled; figures on the wrong row
  stay Flash 10, Hydrogen 2. The headline "Flash 2, Hydrogen 10" and "Hydrogen's exam lead does not carry over"
  rest on choosing digits by which one makes the sums agree. That is the reasoning D16 rejects ("settling
  contested glyphs by arithmetic") and D22 removes from the pipeline. It also rewards a reader that reconciles
  totals, which `page_extract_system.md` §4 forbids. The exam marks the same 3-vs-8 problem on Dutt p. 314 as
  `<unclear>` (neither reading charged). The table check should have done the same.
- Rule: AGENTS.md rule 4 (no self-reconciling of totals); D16 Rejected; D22; EXPERIMENTS §2.8.
- Fix: re-tally E5 with arithmetic-only verdicts marked "unsettled", as the exam does. Settle the Dutt p. 316
  digits from a better scan (originals/JP2) or by a person, not by totals. Rewrite D17's table paragraph and
  E5 with the ink-only counts, and reopen the `tables` profile question with the corrected numbers.
- Resolution:

### 2. [medium] The prompt-leak guard misses any exam word with a tag inside it, including the most contested answers
- Where: `tests/test_prompts_carry_no_exam_answers.py:21` (`_TAG` replaced by a space), `:55` (`_is_distinctive`),
  `:18` (only `prompts/*.md` scanned)
- Failure: tags are replaced by a space before splitting into words, so `<unclear>8</unclear>2,608` becomes `8`
  and `2,608`, and neither counts as distinctive. Checked on the real keys: 15 distinctive words escape this
  way, including the Dutt contested figures `82,608`, `1,83,175`, `3,33,502`, `4,95,531`, `7,35,433`, Palas p. 79
  `anākāri` and `dhanī`, Ferishta `woſthy`, Elliot I Arabic `انهار` and `ٮالوي`, and Pirie `CHUNGIZ`. A prompt that
  quoted `82,608` or `anākāri` would pass. These contested readings are exactly where a leak would matter
  most. Also: 4-digit figures (most table figures) are never distinctive; an ASCII misprint is caught only if a
  key note records it as `'x' -> 'y'`; prompt text kept in Python (`benchmarks/exam/levers/fullpage.py`
  `FORMAT_NOTE`, `FORMAT_PASS_PROMPT`, inline request text in `src/`) is not scanned. No prompt leaks any of
  these today (checked by grep).
- Rule: D16; EXPERIMENTS §2.3.
- Fix: tokenise with tags removed (`""`) as well as split (`" "`) and take both sets; count a figure with 4 or
  more digits that is unique to one book; also scan string constants in `benchmarks/exam/levers/*.py` and the
  prompt-building code. Add `<unclear>8</unclear>2,608` and `anāk<unclear>ā</unclear>ri` to the self-test.
- Resolution:

### 3. [medium] `alternative_blocks` can forgive misread punctuation and digits in the wrong order, and nothing tests the guard
- Where: `src/akshara/validation/exam_layouts.py:24-48` (`_content`, `layout_problems`); docstring line 10 and
  `docs/EXPERIMENTS.md` §3 ("must hold exactly the same letters, digits and marks")
- Failure: `_content` compares an unordered count of letters, digits and combining marks over the whole page,
  and ignores punctuation and symbols. Tested: an alternative whose cells read `65.28 | 1,243` against a
  main key `65·82 | 1,234` passes (`layout_problems` returns `[]`). Such an alternative would forgive a reader
  that swaps digits, swaps figures between cells or rows, writes `.` for a printed raised decimal `·` (the D21
  Naoroji problem), `‡` for `†` (an E5 verdict), `*`, `£` or a dash. The three current alternatives are benign:
  Dutt has the same characters in the same order; Naoroji's alternative drops 12 leader dots; Opium's moves
  `Province.`. But the stated guarantee "can never forgive a misread character" is false. No test calls
  `layout_problems` or `best_layout_scores`.
- Rule: D16 ("refuses to load an alternative whose letters, digits or marks differ").
- Fix: compare per cell (or per block), in order, every non-space character, including punctuation and
  symbols (`category[0] in "LMNPS"`). Allow differences only in how text is split into cells and blocks, in
  colspan/rowspan and in block types. Add tests: a digit swap, `·`→`.`, and `†`→`‡` must all be refused.
- Resolution:

### 4. [medium] The D20 prompt rules were written from failures seen on held-out pages, so the held-out "confirmation" is not independent
- Where: `prompts/page_extract.md:47` and `:85` (the two rules); `DECISIONS.md:481-509` (D20)
- Failure: the table rule ("a section heading on its own line … often ending in a colon … is its own
  `subheader` row") describes the failure D16 diagnosed on Dutt p. 314 (`Civil Dept. :`, `Military Dept. :`). That
  page is **held-out**. The inscription rule was set from the Palas pages, two of which (p. 48, p. 79) are
  held-out, and the held-out key p. 79 was re-split to match the rule. So the held-out results quoted (cells
  131/138 → 119, Dutt 123/125 → 108; inscription block types 15 and 0 → 0) partly test what the rule was
  written for. The inscription held-out result is also within noise (one earlier Flash run already scored 0).
  Separately, the held-out accent result was rescued by repeating only the two pages that went badly ("about
  58" instead of the measured 92). Re-running only the bad pages biases the total downward. All pages, or
  none, should be repeated.
- Rule: EXPERIMENTS §2.3 and §2.6 (tune on tuning only; confirm on held-out).
- Fix: in D20 and EXPERIMENTS §6, mark the held-out half as used for diagnosis for these two rules. Confirm the
  table rule on the 20 E5 pages (outside the exam) with a repeat. Report 92 as the measured held-out accent
  figure, with the two-page repeat as a separate note, or repeat the whole half.
- Resolution:

### 5. [medium] Splitting a key block at a printed line-end hyphen changes character scores and favours readers that split the same way
- Where: `src/akshara/validation/exam.py:412` (`_block_stream_masked`) with the `" "` block join in `score_page`;
  key edit `benchmarks/exam/references/palas-of-bengal-p0079.json` (D20, "Text unchanged")
- Failure: inside one block a printed `-` followed by a line break is a wrap, and either form is free. When the
  key is split so a block ends in `-`, the hyphen and the joining space are scored. Tested: key in one block,
  reader in one block → 0; key split, reader in one block → 2; key split, reader split → 0. On Palas p. 79 the
  D20 split added 14 character errors to every earlier reading (Flash 39→53, Flash repeat 13→27, Hydrogen
  14→28) but not to readers that follow the new rule. So the "text unchanged" key edit still moved the score
  towards the new convention. As a result the D19 held-out character figures (`DECISIONS.md:469`: Flash 379,
  Hydrogen 304, repeat 488) no longer reproduce. At 93a3f3f they are 393, 318 and 502.
- Rule: EXPERIMENTS §3 (line-end hyphenation not scored).
- Fix: treat a hyphen at the end of a block followed by the next block in the same stream as a wrap (insert
  `_WRAP_JOIN` instead of `" "`). Add the three-case test above. Re-score and note the change in EXPERIMENTS §8.
- Resolution:

### 6. [medium] Editions would say "verified by two people" when one person can verify (since D18)
- Where: `src/akshara/validation/apparatus_and_integrity.py:466-468`; also `src/akshara/compiler/render_tei.py:141`,
  `src/akshara/compiler/reports.py:459`, `src/akshara/rubric.py:459`
- Failure: D18 restored "a single named sign-off may still record `verified`", but the provenance sentence,
  the TEI header and the reports still print "N of M pages verified by two people" and "awaiting a second
  person". The first time one person marks a page verified, a public edition will claim two people checked
  it. This is latent today: no committed ledger has a human sign-off. D17 had made the code match the words.
  D18 reverted the code but not the words.
- Rule: D18; global standard ("a doc that disagrees with the code is a bug"); the project's claim-less-never-more
  provenance rule (D16).
- Fix: until Bhuvanesh decides what "verified" means (D18 Open), say "verified by a person" everywhere, and
  test the sentence with one sign-off.
- Resolution:

### 7. [medium] Cost estimates are about 3x below measured cost, and several calls still reserve a fixed guess
- Where: `src/akshara/rubric.py:172,180,189,197` (`per_page_batch_usd`); `src/akshara/extraction/pipeline.py`
  `acquire_slot(0.05)` (book map), `(0.025)` (Stage 2.5), `(0.004)` (totals strip), `(0.005)` (arbiter)
- Failure: the profiler shows Hydrogen at $0.0054 a page and Flash at $0.0020. Measured today: Hydrogen batch on
  Mughal $1.48 / 88 pages = $0.017; Flash batch on Dutt $1.88 / 347 = $0.0054 and Naoroji $3.23 / 691 =
  $0.0047 (including the adjudicator). The "2.7x" ratio is right, but both bases are about 3x low, so the
  estimates the owner approves spending against are too low. D21 already ran past its estimate ($5.10 vs
  ~$3.50). D16 says "each paid call reserves a cost from `config/pricing.json`", but only the primary read and
  the hotspot crops do. The others keep fixed amounts. The opt-in Stage 2.5 still reserves $0.025 against the
  ~$0.15 it costs (D21), so its ceiling can still overshoot when a book opts in.
- Rule: AGENTS.md rule 5 (spend safety); global standard (cost ceilings).
- Fix: set the per-page estimates from today's measured batch costs. Reserve every call through
  `conservative_call_reservation_usd` for the model it actually uses. Narrow the D16 sentence until that is done.
- Resolution:

### 8. [low] "Hyphen and en dash between digits compared equal" applies to all text, not only table cells as documented
- Where: `src/akshara/validation/exam.py:269` (non-cell branch) vs `docs/EXPERIMENTS.md:93` ("In table cells only")
- Failure: in body text `1905–06`, `1905-06` and `1905 – 06` all score 0 errors (tested). A reader that turns a
  printed en dash into a hyphen in prose is not charged. That is a diplomatic difference the rules say to keep.
- Fix: drop line 269, or document the rule for all text with its reason and re-score.
- Resolution:

### 9. [low] The Dutt p. 314 key text holds glyphs chosen by arithmetic
- Where: `benchmarks/exam/references/donor-dutt-famines-p0314.json` notes (line 9) and the cells it describes;
  `docs/EXPERIMENTS.md` §3 ("the key now has the 3s inside `<unclear>`")
- Failure: scoring is not affected (any reading inside `<unclear>` is free), but the key text inside the tags is
  the arithmetic reading (3s) in some cells and the visual one (`<unclear>8</unclear>2,608`) in another. The key is
  the record of what is printed, so it should not mix the two methods.
- Fix: put the visual reading inside `<unclear>` throughout, and give the arithmetic only in the note.
- Resolution:

### 10. [low] The hotspot verifier can still drop accents by replacing a whole block to "resolve" `<unclear>`
- Where: `src/akshara/extraction/hotspot_verifier.py:635-638`
- Failure: when a block has `<unclear>` and the 450-DPI re-read has none, the whole block is replaced with the
  re-read (`new_tagged = z_tagged`), carrying any accents that one re-read dropped. D16 removed the
  `diacritic_flecks` stripping for exactly this reason. This path is only a proposal, but it is labelled
  "confirmed printed ink". The re-read text also skips `strip_control_chars`. No test pins either the removed
  fleck stripping or this path.
- Fix: replace only the `<unclear>` span when the re-read agrees on the surrounding text. Otherwise leave it for a
  person. Run the re-read through the same entry cleaning. Add a test that a rare printed accent survives.
- Resolution:

### 11. [low] Code shape and hygiene
- `src/akshara/extraction/pipeline.py` is 2,005 lines, over the 1,000-line budget, and grew (+15/−7) today.
  `src/akshara/validation/exam.py` nearly doubled (442 → 863), and `_extract_masked` alone runs to about 110
  lines (`exam.py:159`). Split the masked-text normalisation into its own module before the next scorer change.
- Production code branches on `provider.name == "mock"` to pick a reservation (`pipeline.py` ~213,
  `hotspot_verifier.py` ~425). Pass the reservation in, or price the mock in `pricing.json`.
- Stray non-English text in a docstring: `exam.py:568` "(>= 0.6双向 text match)". The code also checks one
  direction only, so the docstring is wrong as well as garbled.
- `benchmarks/table_check/pages.json` and `benchmarks/accent_check/pages.json` hard-code absolute paths under
  `/home/<user>/…`. They will not run on another machine, and they publish the local folder layout if the
  repo ever goes public. Use repo-relative or `sources/` paths.
- The blind totals strip, which D22 keeps as the remaining table safeguard, skips a crop on any exception with
  no log (`pipeline.py:1696`). Record the failure as a review item so a missed check is visible.
- Resolution:

## Checked and found sound
- D16 table of results reproduces exactly at 93a3f3f for accents, cells and numeric cells (Flash 54/67,
  Hydrogen 37/29, repeat 57/71; cells 53/131, 6/30, 126/138; numeric 36/11, 3/4, 97/18).
- D20 numbers reproduce: flash-rules held-out accents 92; Palas p. 79 38 → 12 on repeat; 92 − 38 − 18 + 12 + 10 = 58;
  tuning cells 31. (D20's "39 and 114" baselines leave out Watters p. 15, which no flash-rules row has. That
  is conservative, but it is not stated.)
- D20 accent tallies match `accent_disagreements.json` (Palas 13 Hydrogen / 12 Flash / 2 unverified,
  Periplus 6–0).
- The layout choice is symmetric in practice: the main layouts match Flash's reads (Opium p. 15: 1 error) and the
  alternatives match Hydrogen's (1 error). Each reader now gets its best layout.
- Reference `<unclear>` handling still charges certain characters next to an unclear one. In a probe, a reader
  that wrote an extra digit at an unclear position (`892,608` for `<unclear>8</unclear>2,608`) was charged 1, and
  one that dropped the unclear digit was charged 0, as documented.
- Stage 2.5 is off unless a book opts in. No book or collection sets it to true, and the test covers both states.
- `strip_control_chars` flags the page and the integrity validator turns it into a review item, with a test.
- The footnote-label change no longer invents `[21]`, and the test now expects an open review item.
- Not checked: D21's 99.8% agreement figures (the re-read previews are in `workspace/`, outside the
  repo); D17/D20 per-cell scan verdicts against the images themselves.

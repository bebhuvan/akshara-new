---
name: akshara-change
description: Land a fix or improvement in Akshara the evidence-first, test-first way. Use before changing anything under src/akshara/, prompts/, schemas/, config/, or a book's corrections/chapter_map, when acting on an audit finding, when a model or prompt change is proposed, or when another agent proposes a pipeline fix. Covers where the fix belongs, proving it, measuring it across all books, and recording it.
---

# Akshara change

The rules live in `AGENTS.md` sections B and C, and the evidence gates in `DECISIONS.md` D38 and
`docs/EXPERIMENTS.md` §2. This skill is the order of work. Read those files each time; do not rely
on memory of them.

## 1. Start from a confirmed finding

You need: the exact `book_id`, page and block; the text as published; what the scan shows; and a
count of how many books and pages show the same class (an `akshara-audit` brief, or do that sweep
now). If the finding came from another agent, re-check it on the data first. No confirmed finding,
no change.

## 2. Snapshot before you touch anything

```bash
uv run akshara benchmark --corpus --save-snapshot <scratchpad>/corpus_before.json
```

Also keep a copy of the affected books' `book_ast.json` so you can diff the actual text later.

## 3. Choose the home for the fix (`AGENTS.md` §B2)

Write down which of these it is and why, in one sentence each:

- **Book correction** (fewer than three books, or the cause is the extraction of specific pages):
  anchored entry in `books/<book_id>/corrections/canonical.json` using an existing op (`set_text`,
  `set_type`, `split_block`, `merge_with_next`, `set_cells`, `drop_residue`). Check the page scan
  first. Use a long, specific `anchor_text` and the current `block_id_hint`. Character-conserving ops
  only, unless the scan shows the text itself is wrong.
- **Always-true rule** (`AGENTS.md` §C2): add the check in `validation/` (and a counter in
  `qa/corpus_replay.py` so it is tracked), then fix the cause.
- **Heuristic** (a guess about layout or meaning): only with three or more independent books showing
  the class, and an explicit list of the cases it must fix and the cases it must leave alone.
- **No general fix holds up:** fix by hand, record the class as open, stop.

Zone rules (`AGENTS.md` §D5): no `book_id` in code, no provider imports in `compiler/` or
`validation/`. Prefer the narrowest file that owns the behaviour; do not grow files already over
the line budget (`uv run akshara size-budget`) when a smaller home exists.

## 4. Test first

Add a test under the matching `tests/<domain>/` file that reproduces the real case (a minimal copy
of the real blocks, not an invented example) and fails before the fix. For a heuristic, add tests
for the cases it must leave alone too.

## 5. Make the change, then measure

```bash
./verify
uv run akshara compile <book_id>          # each affected book
uv run akshara benchmark --corpus --diff-snapshot <scratchpad>/corpus_before.json
uv run akshara benchmark --assembly-key --check
uv run akshara validate-edition --all --strict-shelf
uv run akshara doctor
```

Prompt, reader or model changes also need `uv run akshara benchmark --exam --check` and the
tune/held-out protocol; paid runs need the owner's yes and a cost cap first.

Then **look**: diff the affected books' published text before and after, open every changed passage
(all of them if few, a stated sample if many) and confirm each change is right on the scan. Corpus
counters show what changed, not whether it is correct. Any unintended change means the fix is not
done.

For a compiler change, measure its reach on the whole shelf before recompiling anything: check out the
pre-change commit with `git worktree add --detach <scratch>/old HEAD`, symlink `sources/` and
`workspace/runs/` into it, build every book's `BookAST` in memory with both versions
(`build_book_ast(cfg, envelope, continuation_decisions=..., run_dir=..., paths=...)`), and diff the node
sequences. Every changed passage is then known by book and page before any output is touched.

## 5b. Things that bite

- **Hard 1,000-line & complexity ceiling (`D92`):** `./verify` enforces `akshara size-budget --fail` (`<= 1,000`
  lines per file; `config/size_ratchet.json` is `{}`), Ruff `C90` (`max-complexity = 25`), `slots=True` on every
  `@dataclass`, and `ty check src tests benchmarks`. If a file is approaching 1,000 lines, first move a cohesive
  group of functions into a focused module (a pure refactor, its own commit, tests unchanged), then make the fix.
- **Sign-offs are tied to page text.** If your change alters the text of a page that has a machine
  sign-off in `proof_ledger.json`, the sign-off goes stale. Check the changed content on the scan and record
  it (`books/<id>/scan_checks/<date>.json` + `akshara record-scan-checks`); never just re-hash.
- **A finding can hide another.** Fixing one defect (an escape, a mistyped block) can expose a second one
  that was masked; fix that on the scan too rather than suppressing the new warning.

## 5c. Second-reader review (`AGENTS.md` §B8)

For any change to `src/akshara/` logic, `prompts/`, `schemas/`, `config/`, or a multi-page/multi-book
correction batch, get an independent review (different model preferred, fresh context minimum) before
calling the change done. Hand the reviewer only the `git diff`, the whole-shelf before/after `BookAST`
passage diff, command outputs, and scan/rendered PNGs — omit persuasive author prose. Require it to
separate shelf-proven defects and broken always-true invariants from synthetic-only edge cases; cap
review-fix loops at two rounds before escalating to the owner. Pure doc edits, single-block
scan-checked corrections, and pure refactors with an empty whole-shelf `BookAST` diff skip this gate.

## 6. Record and report

- `DECISIONS.md`: a new numbered entry for any rule, heuristic or behaviour change (what, why, what
  was rejected). Never edit old entries.
- `docs/LAB_NOTEBOOK.md` for paid runs; `docs/HARD_WON_LESSONS.md` for a lesson that holds across
  books; `books/<book_id>/dossier.md` for a book quirk.
- Fix any doc that now disagrees with the code in the same change.
- Commit in small, single-purpose commits with conventional messages.
- Tell the owner in plain words: what was wrong, what changed, the before/after numbers, what you
  looked at on the scan, and what is still open or unchecked.

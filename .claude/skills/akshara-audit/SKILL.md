---
name: akshara-audit
description: Audit Akshara's published editions for defects, output-first and against the page scans. Use when asked to audit, check quality, find what is wrong with a book or the shelf, review assembly (footnotes, paragraphs, headings, margin notes, tables), or verify another agent's audit findings. Produces a findings brief; does not change code or corrections.
---

# Akshara audit

The rules live in `AGENTS.md` sections A and C. This skill is the procedure for applying them. It
does not restate project facts: read them from the repo each time, because they change.

## 0. Load context (every time)

Read `AGENTS.md`, the newest brief in `reviews/` and the newest entries in `docs/LAB_NOTEBOOK.md`,
plus `docs/HARD_WON_LESSONS.md` §4 (footnotes and page boundaries). Run `grep '^## D' DECISIONS.md`
for decision headings instead of reading the whole file so you do not re-propose something already
rejected. Check up front whether `library/` matches current
inputs and code: `uv run akshara doctor` warns when `books/<id>/` files are newer than
`book_ast.json`, while `src/akshara/` edits newer than compiled editions must be checked via `git log`
vs. edition timestamps. If the audit scope is one book, read its `books/<book_id>/dossier.md`,
`book.toml`, `corrections/`, `scan_checks/`, and `proof_ledger.json`.

## 1. Decide the scope and what "correct" means

Name the books, the defect classes and the formats in scope. For each class, write down in one line
what a correct output looks like (for example: "every note's full text is in a note, none in the
body"). If you cannot state that, you cannot check it.

## Where things live (check against `schemas/book_ast.schema.json` if in doubt)

- `book_ast.json`: `sections[].nodes[]` (kinds: `paragraph`, `heading`, `figure`, `table`, `verse`,
  `blockquote`, `list_item`, `index_entry`, `page_anchor`, ...; each with `block_ids`, `page_number`,
  `tagged_text`, `margin_notes[]`); `sections[].footnotes[]` (note text, `label`, `source_block_ids`,
  `linked_from_block_id`, `is_unlinked`); tables carry `start_page`/`end_page`, `header_rows`, `body_rows`.
- Inline markers in `tagged_text`: `[[NOTE:<note_id>:<occurrence>:<label>]]` is a linked callout,
  `[[FOLIO:<pdf page>:<printed folio>]]` a page turn; a bare `<sup>3</sup>` in body text is an unlinked callout.
- `ir/blocks.json` block `type` vocabulary: `schemas/page_extract_wire.schema.json` (`running_header`,
  `folio`, `noise`, `scanner_residue` are furniture and should never reach the text).
- Reading-only presentation fixes live in `compiler/reading_edition.py`; sideways-plate crop sheets
  can be rendered with `uv run akshara review-plates`.
- Python with the project's packages (PyMuPDF etc.) is `uv run python` or `.venv/bin/python`, not the
  system Python. Render a page: `uv run python .claude/skills/akshara-audit/render_page.py <book_id> <pdf page>
  [out.png] [--top|--bottom|--crop x0,y0,x1,y1] [--dpi N]` (omitting `[out.png]` writes safely to
  `/tmp`; use `--crop` / `300 DPI` for 6pt footnotes, diacritics, and table digits), then open the PNG.

## 2. Look at the output, not the code

Work from `library/<collection>/<book_id>/book_ast.json` and the rendered formats (start a
single-book visual triage with `uv run akshara passport <book_id>`, then inspect rendered Typst
print PDF pages as PNG via PyMuPDF, plus Web HTML, EPUB 3, One-Page HTML, and
`akshara review-plates` crops). Read `run_id` from `book_ast.json` to
find the active run's `workspace/runs/<book_id>/<run_id>/ir/blocks.json` (never assume the newest
directory is the compiled run). Write small throwaway scripts in the scratchpad, never in the repo.
For each class, sweep **all** compiled books, not a sample, unless the owner limits the scope.

Design every detector to answer two questions: what did it flag, and what would it miss? A check
that trusts block `type` cannot find text with the wrong type. A check that matches whole blocks
cannot find two kinds of text fused in one block. A text-presence check is fooled when the same words
are printed twice (a title on the half-title and the title page). Say what your detectors cannot see.

Start from the counters the project already tracks (`uv run akshara benchmark --corpus`: the
`suspected_*` and `ast_*` metrics, and `quality_summary.review_items` in each `book_ast.json`), then go
beyond them; the defects worth finding are the ones no counter sees yet. When a new class is confirmed,
recommend a counter for it in `validation/assembly_integrity.py`.

To find out exactly what one compiler rule does across the shelf, wrap it with a logging spy and build
every book's `BookAST` in memory; this shows every block the rule changes, not a guess.

## 3. Turn suspects into findings

For every class, open the flagged items. Inspect all of them when there are fewer than about 30;
otherwise inspect a stated random sample and report the false-alarm rate. When auditing a few whole
books rather than one class, look at no fewer than 8 scan pages per book, spread over front matter,
body, note-heavy pages, plates and the index, and say how many you looked at. Check figure captions
against the image crops on plate pages: no detector sees a caption attached to the wrong image. For
each real one:

1. Confirm it in the published output (quote the text as a reader sees it).
2. Confirm it on the scan: render the PDF page with PyMuPDF (`pymupdf`, already a dependency) to
   the scratchpad and look at it.
3. Record `book_id`, PDF page, printed page, block id, what is published, what the scan shows.

Drop anything you could not confirm, or list it separately as "suspected, not checked".

## 4. Find the cause

For each confirmed class, trace one example end to end (extraction, `corrections/`, compiler) until
you can name the step that went wrong and why. Run the project's own functions on the real data
rather than reasoning about what the code probably does.

## 5. Classify and recommend

Per class: one-book quirk, several-book class (how many books), or broken always-true rule. Say
where the fix belongs, using `AGENTS.md` §B2. Do not write fixes in an audit; hand them to
`akshara-change`.

## 6. Report

If you were asked for a read-only audit, return the report in your final message instead of writing a
file. Otherwise one brief in `reviews/` (archive a finished one if five are active). Note whether the
published `library/` you audited was built from the current inputs and code (`akshara doctor` warns
when `books/<id>/` inputs are newer than `book_ast.json`; check `git log` vs. edition timestamps if
`src/akshara/` changed since compile). Sections: in plain words;
confirmed findings table (class, scale, example, does the score or `audit-book` see it); false alarms
worth remembering; what was not checked; what earlier reviewers got right and wrong; recommended
order of work. Every number must come from a command you ran in this session.

Run `uv run akshara doctor` before finishing so the brief does not break the document caps.

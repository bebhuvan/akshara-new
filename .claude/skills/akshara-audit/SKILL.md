---
name: akshara-audit
description: Audit Akshara's published editions for defects, output-first and against the page scans. Use when asked to audit, check quality, find what is wrong with a book or the shelf, review assembly (footnotes, paragraphs, headings, margin notes, tables), or verify another agent's audit findings. Produces a findings brief; does not change code or corrections.
---

# Akshara audit

The rules live in `AGENTS.md` sections A and C. This skill is the procedure for applying them. It
does not restate project facts: read them from the repo each time, because they change.

## 0. Load context (every time)

Read `AGENTS.md`, the newest brief in `reviews/` and the newest entries in `docs/LAB_NOTEBOOK.md`,
plus `docs/HARD_WON_LESSONS.md` §4 (footnotes and page boundaries). Skim `DECISIONS.md` headings so
you do not re-propose something already rejected. If the audit scope is one book, read its
`books/<book_id>/dossier.md`, `book.toml` and `corrections/`.

## 1. Decide the scope and what "correct" means

Name the books, the defect classes and the formats in scope. For each class, write down in one line
what a correct output looks like (for example: "every note's full text is in a note, none in the
body"). If you cannot state that, you cannot check it.

## 2. Look at the output, not the code

Work from `library/<collection>/<book_id>/book_ast.json` and the rendered formats. Use the run's
`workspace/runs/<book_id>/<active_run_id>/ir/blocks.json` to see what was extracted and where on the
page (`bbox`). Write small throwaway scripts in the scratchpad, never in the repo. For each class,
sweep **all** compiled books, not a sample, unless the owner limits the scope.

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
otherwise inspect a stated random sample and report the false-alarm rate. For each real one:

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

One brief in `reviews/` (archive a finished one if five are active). Sections: in plain words;
confirmed findings table (class, scale, example, does the score or `audit-book` see it); false alarms
worth remembering; what was not checked; what earlier reviewers got right and wrong; recommended
order of work. Every number must come from a command you ran in this session.

Run `uv run akshara doctor` before finishing so the brief does not break the document caps.

---
name: akshara-audit
description: Audit Akshara's published editions for defects, output-first and against the page scans. Use when asked to audit, check quality, find what is wrong with a book or the shelf, review assembly (footnotes, paragraphs, headings, margin notes, tables), or verify another agent's audit findings. Produces a findings brief; does not change code or corrections.
---

# Akshara Audit

Rules live in `AGENTS.md` §§A and C; schemas live in `schemas/book_ast.schema.json` and `schemas/page_extract_wire.schema.json`. Read current repo facts from `AGENTS.md`, `docs/HARD_WON_LESSONS.md`, the newest brief in `reviews/`, and `grep '^## D' DECISIONS.md` so you do not re-propose rejected ideas.

## 1. Output-First, Scan-Backed Evidence (100% Diplomatic Fidelity)
- **Preserve the historical print (`D4`, `D60`):** Never flag authentic archaic spelling (`shew`, `connexion`), long-`ſ`/ligatures (`æ`, `œ`), diacritics, or genuine printer/compositor typos and arithmetic errata as defects to "fix." If the scan literally prints it, it is faithful—recommend recording it in `scan_checks/`, never modernizing or correcting the historical source.
- **Audit what readers actually see, not what code "should" do:** inspect `library/<collection>/<book_id>/book_ast.json` and rendered outputs (Typst PDF pages as PNGs, Web HTML, EPUB 3, One-Page HTML, `akshara passport`, `akshara review-plates`).
- **Trap:** always read `run_id` from `book_ast.json` to locate `workspace/runs/<book_id>/<run_id>/ir/blocks.json` — never assume the newest run directory is active. Check `akshara doctor` and `git log` vs. edition timestamps to know whether `library/` matches current code/inputs.
- **Never trust automated scores or block `type` alone:** a `100.0` rubric score with `0%` human proofing only means zero open flags; a detector that trusts block `type` misses mistyped text; no automated detector catches a figure caption attached to the wrong image.
- **Confirm on high-DPI scans:** render crops at `300 DPI` for fine print (`uv run python .claude/skills/akshara-audit/render_page.py <book_id> <pdf_page> --crop x0,y0,x1,y1 --dpi 300`, writing scratch scripts/PNGs to the scratchpad, never the repo). For every confirmed defect record `book_id`, PDF page, printed folio, `block_id`, published text, and what the scan shows. Drop unconfirmed suspects or label them explicitly as unchecked.

## 2. Anti-Gaming & Materiality Brakes
- **Report confirmed count and false-alarm rate**, never raw suspect counts as defects. State explicitly what your detectors cannot see.
- **Do not manufacture findings or chase diminishing returns:** if a check across the shelf finds only `1–2` isolated occurrences (or authentic compositor ink), classify them as book-level corrections or leave-alone—do **not** recommend a compiler rule or new counter. "Shelf is healthy; stop auditing" is a valid, valuable verdict.
- **Never recommend loosening a validator** just to lower warning counts (`table_total_mismatch`, `footnote_marker_mismatch`, etc.) without checking whether real extraction defects would be masked.
- **CPU/RAM safety:** run heavy multi-book Python sweeps strictly sequentially (`1` process, `OMP_NUM_THREADS=2 RAYON_NUM_THREADS=2 nice -n 10`).

## 3. Root Cause & Report
- Trace one confirmed example per class end-to-end (scan -> `ir/blocks.json` -> `corrections/` -> compiler) by running the project's actual functions on real data.
- Classify each class as one-book quirk, multi-book class (exact count), or broken always-true invariant (`AGENTS.md` §C2) and say where the fix belongs (`AGENTS.md` §B2). **Do not edit code or corrections in an audit**; hand confirmed findings to `akshara-change`.
- For read-only audits, return the report in your final message; otherwise write one brief in `reviews/` (respecting `akshara doctor` document caps). Include: confirmed findings table, false alarms worth remembering, what was *not* checked, and recommended priority order.

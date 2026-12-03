---
name: akshara-change
description: Land a fix, compiler/validator change, or Zone B prompt/model experiment in Akshara the evidence-first, test-first, anti-overfitting way. Use before changing anything under src/akshara/, prompts/, schemas/, config/, or a book's corrections/chapter_map, when acting on an audit finding, or when a model or prompt change is proposed.
---

# Akshara Change (Zone A Fixes & Zone B Experiments)

Rules live in `AGENTS.md` §§B–C, `DECISIONS.md` (`D38`, `D74`, `D92`), and `docs/EXPERIMENTS.md` §2. Read those files directly rather than relying on memory.

## 1. Inviolable Guardrails & Choosing the Right Home (`AGENTS.md` §B2)
- **100% diplomatic fidelity (`D4`, `D60`):** Never modernize spelling, smooth archaic typography (`ſ`, `æ`, `œ`, diacritics), "correct" historical printer errata/arithmetic, or drop text in `BookAST`, TEI, Markdown, or CSV. Reading-only conveniences (e.g., quote healing) belong strictly in `reading_edition.py`.
- **Never corrupt provenance or trust:** Never forge/overwrite human `page_signoffs` in `proof_ledger.json`, never let `--kind experiment` overwrite `library/`, and never `git push`, merge to `main`, or delete `sources/`/`raw_pages/`/`ir/blocks.json` unattended.
- Start only from a scan-confirmed finding (exact `book_id`, page, block, published vs. scan, and shelf count):
- **Book correction (`< 3` books or page-specific extraction slip):** anchored op in `books/<book_id>/corrections/canonical.json` (`anchor_text >= 12` chars, character-conserving unless scan proves wrong ink).
- **Always-true invariant (`AGENTS.md` §C2):** add/tighten validation + counter, then fix the cause.
- **Heuristic (`>= 3` independent books):** state positive targets, negative leave-alone cases, and a sunset condition. No `book_id` branches, no content-word regex hacks, no Zone A -> Zone B imports.
- **No clean general fix holds up:** fix at book level, document as open, stop.

## 2. Anti-Reward-Hacking & Generalization Discipline
- **Validator suppressions require recall tests:** whenever you exempt or suppress a validator warning (`table_total_mismatch`, `footnote_marker_mismatch`, `orthographic_diacritic_drift`, etc.), write a **corrupted-input recall test** proving genuine defects in adjacent/in-range cells still fire. Never loosen a validator merely to shrink corpus counters.
- **Zone B (`prompts/`, models, extraction levers) requires unseen held-out validation:**
  1. Never spend paid API dollars without explicit owner approval and a `--cost-ceiling-usd` cap (`AGENTS.md` §B6).
  2. Read `docs/EXPERIMENTS.md` first so you do not re-test rejected levers (e.g., negative prompt piling, Flash `medium`/`high`).
  3. Separate **tuning pages** from **locked held-out pages** (including genuinely unseen difficult books, not just `exam-v1`); never inspect held-out pages while designing prompts/knobs, and keep `exam-v1` held-out untouched (`uv run akshara benchmark --exam --check`).
  4. Run paired same-scan A/B arms under `--kind experiment`, adjudicate disagreements via **blind-first 300-DPI crops** (transcribe blind before seeing which arm produced what), and judge promotions by **held-out error reduction + cost per real error eliminated**—never relax scorers or ground truth.

## 3. Execute, Measure & Verify (Sequential CPU Discipline)
Run heavy local commands (`pytest`, `./verify`, corpus benchmarks, recompiles) **strictly one process at a time** prefixed with `OMP_NUM_THREADS=2 RAYON_NUM_THREADS=2 nice -n 10`:
1. **Snapshot before editing:** `uv run akshara benchmark --corpus --save-snapshot <scratch>/corpus_before.json` and copy affected `book_ast.json` files.
2. **Test first (`D38`):** reproduce real failing blocks (plus negative leave-alone & recall tests) and observe failure before editing `src/`.
3. **Hard code gates (`D92`):** keep every `.py` file `<= 1,000` lines (`akshara size-budget --fail`; split cohesively in a separate pure-refactor commit if needed), Ruff `C90 <= 25`, `slots=True` on all `@dataclass`es, and `ty check src tests benchmarks` clean.
4. **Verify after editing:**
   ```bash
   ./verify
   uv run akshara compile <book_id>          # each affected book sequentially
   uv run akshara benchmark --corpus --diff-snapshot <scratch>/corpus_before.json
   uv run akshara benchmark --assembly-key --check
   uv run akshara validate-edition --all --strict-shelf
   uv run akshara doctor
   ```
5. **Inspect actual outputs:** diff before/after `BookAST` passages (and render affected Print PDF pages at `>= 180` DPI when typography/layout changes). **Trap:** if text changes on a page with a `proof_ledger.json` sign-off, verify on the scan and record via `scan_checks/`—never blindly re-hash.

## 4. Blind Second-Reader Review (`D74`, `AGENTS.md` §B8) & Record
For logic, prompt, schema, config, experiment-scorecard, or multi-book correction changes, run an independent blind review handing over **only** `git diff`, whole-shelf `BookAST` passage diff, command outputs, and scan/render PNGs (no persuasive author prose; cap review-fix loops at `2` rounds). Record behaviour/rule changes in `DECISIONS.md` (with rejected alternatives), paid runs in `docs/LAB_NOTEBOOK.md`, and cross-book lessons in `docs/HARD_WON_LESSONS.md`. Commit cleanly in focused commits.

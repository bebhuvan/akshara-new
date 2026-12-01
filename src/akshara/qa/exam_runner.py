"""Doing side of the exam: read stored files, write the scorecard, compare with the baseline."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json
from akshara.core.paths import RepoPaths
from akshara.qa.exam import METRICS, find_regressions, score_candidate


def exam_paths(repo: RepoPaths, candidate: str) -> tuple[Path, Path, Path]:
    exam_dir = repo.root / "benchmarks" / "exam"
    return exam_dir, exam_dir / "scorecards" / f"{candidate}.json", exam_dir / "baselines" / f"{candidate}.json"


def _fmt(rate: float | None) -> str:
    return "-" if rate is None else f"{rate:.3f}"


def format_scorecard(card: dict) -> str:
    lines = [
        f"Exam scorecard for {card['candidate']}: {card['pages_scored']} of {card['pages_total']} pages scored "
        f"(references: {card['reference_status_counts']})",
        "Error rates, lower is better ('-' = nothing of that kind on these pages):",
    ]
    short = {m: m.replace("_error_rate", "").replace("character", "char") for m in METRICS}
    lines.append(f"{'class':24} {'pages':>7} " + " ".join(f"{short[m]:>12}" for m in METRICS))
    for cls, row in card["by_class"].items():
        cells = []
        for m in METRICS:
            r = row["metrics"][m]["rate"]
            cells.append(f"{'-' if r is None else f'{r:.4f}':>12}")
        lines.append(f"{cls:24} {row['pages_scored']:>3}/{row['pages_in_exam']:<3} " + " ".join(cells))
    for name, rows in card.get("by_set", {}).items():
        parts = []
        for cls, row in rows.items():
            c = row["metrics"]["character_error_rate"]["rate"]
            sp = row["metrics"]["special_character_error_rate"]["rate"]
            parts.append(f"{cls[:10]} {_fmt(c)}/{_fmt(sp)}")
        lines.append(f"{name:>9} set (char/special): " + ", ".join(parts))
    if card["pages_without_output"]:
        lines.append(
            f"No stored output yet for {len(card['pages_without_output'])} page(s): {', '.join(card['pages_without_output'])}"
        )
    return "\n".join(lines)


def import_exam_run(repo: RepoPaths, run_id: str, candidate: str, *, book_id: str = "exam-v1") -> dict:
    """Copy an extraction run of the exam book into `outputs/<candidate>/`, one file per exam page.

    Exam-book page N is the N-th entry of `exam.json`. A page the model failed on gets an empty
    reading, so it is scored as a total miss rather than quietly skipped. A page the run never attempted
    (outside its `--pages`, or stopped by its cost ceiling) is left out and listed as not run.
    """
    exam_dir = repo.root / "benchmarks" / "exam"
    manifest = json.loads((exam_dir / "exam.json").read_text(encoding="utf-8"))
    run_dir = repo.find_run_dir(book_id, run_id)
    envelope = json.loads((run_dir / "ir" / "blocks.json").read_text(encoding="utf-8"))
    status = {int(p["page_number"]): p for p in envelope.get("pages") or []}
    out_dir = exam_dir / "outputs" / candidate
    failed: list[str] = []
    not_run: list[str] = []
    for n, page in enumerate(manifest["pages"], start=1):
        raw = run_dir / "evidence" / "raw_pages" / f"page_{n:04d}.json"
        rec = status.get(n) or {}
        reason = str((rec.get("provenance") or {}).get("reason") or "")
        if raw.is_file() and rec.get("status") == "extracted":
            doc = json.loads(raw.read_text(encoding="utf-8"))
        elif not rec or reason.startswith("halted_by_cost_ceiling"):
            not_run.append(page["id"])
            continue
        else:
            failed.append(page["id"])
            fail_doc: dict[str, Any] = {
                "wire": {"blocks": []},
                "provenance": {"fail_closed": rec.get("provenance") or "no output"},
            }
            doc = fail_doc
        doc.setdefault("provenance", {})["exam_copied_from"] = f"{book_id}/{run_id}/page_{n:04d}"
        atomic_write_json(out_dir / f"{page['id']}.json", doc)
    return {"candidate": candidate, "pages": len(manifest["pages"]), "failed_pages": failed, "not_run_pages": not_run}


def run_exam_command(repo: RepoPaths, candidate: str, *, check: bool, write_baseline: bool) -> int:
    exam_dir, card_path, base_path = exam_paths(repo, candidate)
    card = score_candidate(exam_dir, candidate)
    atomic_write_json(card_path, card)
    print(format_scorecard(card))
    print(f"Scorecard written to {card_path.relative_to(repo.root)}")
    if write_baseline:
        atomic_write_json(base_path, card)
        print(f"Baseline written to {base_path.relative_to(repo.root)}")
        return 0
    if check:
        if not base_path.is_file():
            print(f"No baseline at {base_path.relative_to(repo.root)}; run with --write-baseline first.")
            return 1
        problems = find_regressions(card, json.loads(base_path.read_text(encoding="utf-8")))
        for p in problems:
            print(f"WORSE: {p}")
        if problems:
            return 1
        print("Exam guard: no class is worse than the baseline.")
    return 0

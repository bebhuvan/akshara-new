"""2D Table Ground-Truth Scorer (e.g. Naoroji p. 501) and Rerun Diff Comparator."""

from __future__ import annotations

import difflib
import json
from pathlib import Path
from typing import Any

from akshara.validation.scripts_and_orthography import count_latin_diacritics_nfd
from akshara.validation.tables import expand_row_cells


def score_table_ground_truth(
    envelope: dict[str, Any],
    ground_truth_path: str | Path,
) -> dict[str, Any]:
    """Score extracted `table_row` cells on a benchmark page against adjudicated 2D ground truth."""
    gt = json.loads(Path(ground_truth_path).read_text(encoding="utf-8"))
    target_page = int(gt["page_number"])
    expected_rows = gt["table"]["rows"]

    page_rows = [
        expand_row_cells(b)
        for b in envelope.get("blocks", [])
        if int(b.get("page_number") or 0) == target_page
        and b.get("type") == "table_row"
        and b.get("table_role") not in {"header", "subheader", "total"}
    ]

    total_cells = 0
    exact_cells = 0
    mismatches: list[dict[str, Any]] = []

    for r_idx, exp_row in enumerate(expected_rows):
        exp_cells = [str(c).strip() for c in exp_row["cells"]]
        total_cells += len(exp_cells)
        if r_idx >= len(page_rows):
            mismatches.append({"row": exp_row.get("label", r_idx), "error": "missing_row"})
            continue
        got_raw = page_rows[r_idx]
        # Strip leading row label cell if present
        got_cells = got_raw[1:] if len(got_raw) == len(exp_cells) + 1 else got_raw
        for c_idx, exp_val in enumerate(exp_cells):
            got_val = got_cells[c_idx].strip() if c_idx < len(got_cells) else "<missing>"
            # Treat blank/ellipsis nil equivalents uniformly if numeric zero vs nil is exact
            if got_val == exp_val:
                exact_cells += 1
            else:
                mismatches.append(
                    {
                        "row": exp_row.get("label", r_idx),
                        "column_index": c_idx,
                        "expected": exp_val,
                        "got": got_val,
                    }
                )

    accuracy = (exact_cells / total_cells) if total_cells else 0.0
    return {
        "ground_truth_id": gt.get("ground_truth_id"),
        "page_number": target_page,
        "total_cells": total_cells,
        "exact_cells": exact_cells,
        "cell_accuracy": round(accuracy, 4),
        "mismatch_count": len(mismatches),
        "mismatches": mismatches[:50],
    }


def diff_runs(old_envelope: dict[str, Any], new_envelope: dict[str, Any]) -> dict[str, Any]:
    """Compare two extraction runs page-by-page without touching canonical corrections."""
    old_by_page: dict[int, list[str]] = {}
    new_by_page: dict[int, list[str]] = {}
    for b in old_envelope.get("blocks", []):
        if b.get("type") not in {"scanner_residue", "noise"}:
            old_by_page.setdefault(int(b["page_number"]), []).append(str(b.get("plain_text") or ""))
    for b in new_envelope.get("blocks", []):
        if b.get("type") not in {"scanner_residue", "noise"}:
            new_by_page.setdefault(int(b["page_number"]), []).append(str(b.get("plain_text") or ""))

    all_pages = sorted(set(old_by_page) | set(new_by_page))
    changed_pages: list[dict[str, Any]] = []
    identical_count = 0

    for pnum in all_pages:
        old_txt = "\n".join(old_by_page.get(pnum, []))
        new_txt = "\n".join(new_by_page.get(pnum, []))
        if old_txt == new_txt:
            identical_count += 1
            continue
        ratio = difflib.SequenceMatcher(None, old_txt, new_txt).ratio()
        changed_pages.append(
            {
                "page_number": pnum,
                "similarity": round(ratio, 4),
                "old_chars": len(old_txt),
                "new_chars": len(new_txt),
                "old_diacritics": count_latin_diacritics_nfd(old_txt),
                "new_diacritics": count_latin_diacritics_nfd(new_txt),
            }
        )

    return {
        "old_run_id": old_envelope.get("run_id"),
        "new_run_id": new_envelope.get("run_id"),
        "compared_pages": len(all_pages),
        "identical_pages": identical_count,
        "changed_page_count": len(changed_pages),
        "changed_pages": changed_pages,
    }

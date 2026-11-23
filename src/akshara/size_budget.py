"""Size budget: keep the code from growing back into the 382-file generation-5 sprawl.

Reports every source file over the per-file line budget and the total. Files already over budget are held
by a ratchet (`config/size_ratchet.json`, DECISIONS.md D52): each may shrink but never grow, and no new file
may cross the budget. New logic goes into a focused module, or replaces lines, instead of piling onto a big
file. `--fail` additionally fails on any file over budget, for when the big files have been split (D7).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

FILE_LINE_BUDGET = 1000
RATCHET_PATH = Path("config") / "size_ratchet.json"


def measure_source(src_dir: Path, *, file_line_budget: int = FILE_LINE_BUDGET) -> dict[str, Any]:
    counts = {
        str(p.relative_to(src_dir.parent)): len(p.read_text(encoding="utf-8").splitlines())
        for p in sorted(src_dir.rglob("*.py"))
    }
    over = {name: n for name, n in sorted(counts.items(), key=lambda kv: -kv[1]) if n > file_line_budget}
    return {
        "file_line_budget": file_line_budget,
        "python_files": len(counts),
        "total_lines": sum(counts.values()),
        "files_over_budget": over,
    }


def format_report(report: dict[str, Any]) -> str:
    lines = [
        f"Source size: {report['total_lines']:,} lines in {report['python_files']} Python files "
        f"(per-file budget {report['file_line_budget']:,} lines)."
    ]
    if report["files_over_budget"]:
        lines.append(f"{len(report['files_over_budget'])} file(s) over budget:")
        lines.extend(f"  {n:>6,}  {name}" for name, n in report["files_over_budget"].items())
    else:
        lines.append("No file is over budget.")
    return "\n".join(lines)


def load_ratchet(root: Path) -> dict[str, int]:
    path = root / RATCHET_PATH
    return {str(k): int(v) for k, v in json.loads(path.read_text(encoding="utf-8")).items()} if path.is_file() else {}


def ratchet_violations(report: dict[str, Any], ratchet: dict[str, int]) -> list[str]:
    """Files over budget that grew past their recorded ceiling, or crossed the budget without one."""
    problems = []
    for name, lines in report["files_over_budget"].items():
        ceiling = ratchet.get(name)
        if ceiling is None:
            problems.append(
                f"{name} is a new file over the {report['file_line_budget']:,}-line budget ({lines:,} lines)"
            )
        elif lines > ceiling:
            problems.append(
                f"{name} grew to {lines:,} lines (ceiling {ceiling:,}); move logic into a focused module or delete lines first"
            )
    return problems


def tightened_ratchet(report: dict[str, Any], ratchet: dict[str, int]) -> dict[str, int]:
    """Lower each ceiling to the file's current size; never raise one. Files back under budget drop out."""
    over = report["files_over_budget"]
    return {name: min(ceiling, over[name]) for name, ceiling in sorted(ratchet.items()) if name in over}

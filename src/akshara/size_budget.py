"""Size budget: keep the code from growing back into the 382-file generation-5 sprawl.

Reports every source file over the per-file line budget and the total. It only reports today;
`--fail` turns it into a gate once the big files have been split (see DECISIONS.md D7).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

FILE_LINE_BUDGET = 1000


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

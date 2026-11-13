"""The size budget reports files over the per-file line budget and the total, and can gate later."""

from __future__ import annotations

from pathlib import Path

from akshara.cli import main as cli_main
from akshara.size_budget import measure_source


def test_reports_files_over_budget_and_total(tmp_path: Path):
    src = tmp_path / "src" / "pkg"
    src.mkdir(parents=True)
    (src / "small.py").write_text("x = 1\n" * 10, encoding="utf-8")
    (src / "big.py").write_text("y = 2\n" * 25, encoding="utf-8")
    report = measure_source(tmp_path / "src", file_line_budget=20)
    assert report["total_lines"] == 35
    assert report["python_files"] == 2
    assert report["files_over_budget"] == {"src/pkg/big.py": 25}


def test_cli_reports_now_and_fails_only_when_asked(tmp_path: Path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "big.py").write_text("y = 2\n" * 25, encoding="utf-8")
    assert cli_main(["--root", str(tmp_path), "size-budget", "--max-lines", "20"]) == 0
    assert cli_main(["--root", str(tmp_path), "size-budget", "--max-lines", "20", "--fail"]) == 1

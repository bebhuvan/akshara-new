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


def test_ratchet_blocks_growth_of_oversized_files_and_new_oversized_files(tmp_path: Path):
    from akshara.size_budget import ratchet_violations, tightened_ratchet

    src = tmp_path / "src"
    src.mkdir()
    (src / "big.py").write_text("y = 2\n" * 30, encoding="utf-8")
    (src / "new.py").write_text("z = 3\n" * 25, encoding="utf-8")
    report = measure_source(src, file_line_budget=20)
    ratchet = {"src/big.py": 28}
    assert ratchet_violations(report, ratchet) == [
        "src/big.py grew to 30 lines (ceiling 28); move logic into a focused module or delete lines first",
        "src/new.py is a new file over the 20-line budget (25 lines)",
    ]
    # Ceilings only ever go down: shrinking lowers them, growth never raises them.
    (src / "big.py").write_text("y = 2\n" * 26, encoding="utf-8")
    assert tightened_ratchet(measure_source(src, file_line_budget=20), ratchet) == {"src/big.py": 26}


def test_committed_ratchet_holds_for_the_repo():
    from akshara.core.paths import RepoPaths
    from akshara.size_budget import load_ratchet, ratchet_violations

    root = RepoPaths.from_root().root
    assert ratchet_violations(measure_source(root / "src"), load_ratchet(root)) == []


def test_tighten_ignores_a_custom_line_budget(tmp_path: Path):
    # Gemini review: `--max-lines 2000 --tighten` dropped every ceiling for files between 1,000 and 2,000 lines.
    import json

    src = tmp_path / "src"
    src.mkdir()
    (src / "big.py").write_text("y = 2\n" * 1500, encoding="utf-8")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "size_ratchet.json").write_text(json.dumps({"src/big.py": 1600}), encoding="utf-8")
    cli_main(["--root", str(tmp_path), "size-budget", "--max-lines", "2000", "--tighten"])
    assert json.loads((tmp_path / "config" / "size_ratchet.json").read_text()) == {"src/big.py": 1500}

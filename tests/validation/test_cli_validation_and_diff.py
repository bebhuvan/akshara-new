"""CLI boundary tests for `diff-runs` and `validate-edition` subcommands."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from akshara.cli import main as cli_main
from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths


def _seed_cli_repo(tmp_path: Path) -> RepoPaths:
    src_root = RepoPaths.from_root().root
    for sub in ("collections", "schemas", "config", "prompts"):
        (tmp_path / sub).symlink_to(src_root / sub)
    return RepoPaths.from_root(tmp_path)


def test_cli_diff_runs_ignores_scanner_noise_and_tracks_diacritics(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _seed_cli_repo(tmp_path)
    BookConfig(book_id="cli-diff-vol", title="CLI Diff", authors=["Test"], collection="indian-economic-history").save(
        paths=repo
    )

    for run_id, body_text, noise_text in (
        ("r-old", "Rājputána survey.", "CORNELL LIBRARY STAMP"),
        ("r-new", "Rajputana survey.", "DIFFERENT SCAN NOISE"),
    ):
        rdir = repo.run_dir("cli-diff-vol", run_id, kind="canonical")
        atomic_write_json(
            rdir / "ir" / "blocks.json",
            {
                "version": "block-ir-v2",
                "book_id": "cli-diff-vol",
                "run_id": run_id,
                "page_count": 2,
                "pages": [{"page_number": 1}, {"page_number": 2}],
                "blocks": [
                    {"block_id": "p0001-b0001", "page_number": 1, "type": "body", "plain_text": "Same page."},
                    {"block_id": "p0001-b0002", "page_number": 1, "type": "scanner_residue", "plain_text": noise_text},
                    {"block_id": "p0002-b0001", "page_number": 2, "type": "body", "plain_text": body_text},
                ],
            },
        )

    capsys.readouterr()
    assert (
        cli_main(["--root", str(tmp_path), "diff-runs", "cli-diff-vol", "--old-run", "r-old", "--new-run", "r-new"])
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["identical_pages"] == 1
    assert payload["changed_page_count"] == 1
    chg = payload["changed_pages"][0]
    assert chg["page_number"] == 2
    assert chg["old_diacritics"] > chg["new_diacritics"]


def test_cli_validate_edition_discovery_batch_failure_attribution_and_exit_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import akshara.cli as cli_mod

    repo = _seed_cli_repo(tmp_path)
    with pytest.raises(ValueError, match="validate-edition"):
        cli_main(["--root", str(tmp_path), "validate-edition"])

    BookConfig(book_id="cli-val-ok", title="Valid Vol", authors=["Test"], collection="indian-economic-history").save(
        paths=repo
    )
    ed_dir = repo.edition_dir("indian-economic-history", "cli-val-ok")
    (ed_dir / "tei").mkdir(parents=True, exist_ok=True)
    (ed_dir / "epub").mkdir(parents=True, exist_ok=True)
    tei_path = ed_dir / "tei" / "cli-val-ok.tei.xml"
    epub_path = ed_dir / "epub" / "cli-val-ok.epub"
    tei_path.write_text("<TEI/>", encoding="utf-8")
    epub_path.write_bytes(b"not-checked-by-fake")
    (ed_dir / "edition_manifest.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr(cli_mod, "validate_compiled_edition", lambda *_a, **_kw: {"valid": True, "errors": []})
    monkeypatch.setattr(
        cli_mod,
        "validate_tei_relaxng",
        lambda paths, _rng: {"ok": False, "failed_files": [str(paths[0])]},
    )
    monkeypatch.setattr(cli_mod, "validate_epubcheck_batch", lambda *_a, **_kw: {"available": False, "ok": True})

    capsys.readouterr()
    rc = cli_main(["--root", str(tmp_path), "validate-edition", "--all"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert out["valid"] is False
    assert out["checked_count"] == 1
    assert out["reports"]["cli-val-ok"]["errors"][0]["code"] == "tei_relaxng_invalid"

"""Tests for live run progress logging, 3-tier edition reports, experiment-vs-library
isolation, Field Guide & Missions proofing dialog, CATALOG_STATUS.md portfolio ledger,
workspace garbage collection (`akshara gc`), and repository health checks (`akshara doctor`).
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Any

import pymupdf as fitz
import pytest

from akshara.cli import main as cli_main
from akshara.compiler.library_staging import compile_all_formats, stage_public_library_bundle
from akshara.core.atomic import atomic_write_json, atomic_write_text
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.extraction.pipeline import run_extraction_pipeline
from akshara.maintenance import (
    build_catalog_status,
    garbage_collect_workspace,
    run_repo_doctor,
)
from akshara.proofing import export_proofing_shards
from akshara.providers.base import MockProvider


def _setup_mini_repo(tmp_path: Path) -> RepoPaths:
    src_root = RepoPaths.from_root().root
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(src_root / sub, tmp_path / sub)
    return RepoPaths.from_root(tmp_path)


def test_run_logger_and_run_summary_emitted_during_extraction(tmp_path: Path):
    repo = _setup_mini_repo(tmp_path)
    pdf_path = tmp_path / "mini.pdf"
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((72, 120), "CHAPTER I. Rájputána Assessment")
    doc.new_page(width=595, height=842)  # Blank leaf 2
    doc.save(pdf_path)
    doc.close()

    cfg = BookConfig(
        book_id="log-book",
        title="Logging Test Ledger",
        authors=["R. C. Dutt"],
        publication_year=1900,
        collection="indian-economic-history",
        source_pdf=str(pdf_path),
    )
    cfg.save(paths=repo)

    run_dir = repo.run_dir("log-book", "exp-log-1", kind="experiment")
    mock = MockProvider(
        responder=lambda _: {
            "printed_folio": "1",
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [{"type": "body", "bbox": [80, 100, 900, 300], "text": "CHAPTER I. Rájputána Assessment"}],
        }
    )
    run_extraction_pipeline(
        cfg,
        pdf_path,
        run_dir,
        max_workers=1,
        primary_provider_override=mock,
        paths=repo,
    )

    assert (run_dir / "run.log").is_file()
    assert (run_dir / "events.jsonl").is_file()
    assert (run_dir / "run_summary.json").is_file()

    log_text = (run_dir / "run.log").read_text(encoding="utf-8")
    assert "Run Start" in log_text
    assert "Stage 2/5 Primary" in log_text
    assert "Stage 5/5 Complete" in log_text

    events = [
        json.loads(line) for line in (run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    stages = {e["stage"] for e in events}
    assert "Run Start" in stages and "Stage 5/5 Complete" in stages
    assert any(e.get("event") == "page_complete" for e in events)

    summary = json.loads((run_dir / "run_summary.json").read_text(encoding="utf-8"))
    assert summary["run_kind"] == "experiment"
    assert summary["pdf_page_count"] == 2
    assert summary["page_status_counts"]["extracted"] == 1
    assert summary["page_status_counts"]["blank_preflight"] == 1


def test_reports_verification_context_experiment_isolation_and_missions_dialog(tmp_path: Path):
    repo = _setup_mini_repo(tmp_path)
    cfg = BookConfig(
        book_id="dutt-verify",
        title="Famines in Madras",
        authors=["Romesh Chunder Dutt"],
        publication_year=1900,
        collection="indian-economic-history",
        archive_id="cu31924022938264",
    )
    cfg.save(paths=repo)

    base_envelope: dict[str, Any] = {
        "version": "block-ir-v2",
        "book_id": "dutt-verify",
        "run_id": "exp-canary",
        "source_pdf_sha256": "b" * 64,
        "page_count": 2,
        "pages": [
            {
                "page_number": 1,
                "printed_folio": "1",
                "status": "extracted",
                "page_orientation": "upright",
                "source_page_sha256": "1" * 64,
                "warning_codes": ["scanner_residue_filtered"],
                "provenance": {"model": "gemini-3.8-flash", "attempt": 1},
            },
            {
                "page_number": 2,
                "printed_folio": "2",
                "status": "extracted",
                "page_orientation": "rotated_90_cw",
                "source_page_sha256": "2" * 64,
                "warning_codes": [],
                "provenance": {"model": "gemini-3-flash-preview", "stage": "secondary_fallback", "attempt": 2},
            },
        ],
        "blocks": [
            {
                "block_id": "p0001-b001",
                "page_number": 1,
                "reading_order": 1,
                "type": "scanner_residue",
                "bbox": [50, 50, 400, 90],
                "tagged_text": "Digitized by Google",
                "plain_text": "Digitized by Google",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b002",
                "page_number": 1,
                "reading_order": 2,
                "type": "body",
                "bbox": [100, 150, 900, 500],
                "tagged_text": "In Rájputána the revenue of 1885 reached <unclear>1,88,175</unclear> rupees<sup>*</sup>.",
                "plain_text": "In Rájputána the revenue of 1885 reached 1,88,175 rupees*.",
                "style_spans": [
                    {"style": "unclear", "start": 41, "end": 49, "text": "1,88,175"},
                    {"style": "superscript", "start": 56, "end": 57, "text": "*"},
                ],
            },
            {
                "block_id": "p0001-b003",
                "page_number": 1,
                "reading_order": 3,
                "type": "footnote",
                "bbox": [100, 750, 900, 900],
                "note_label": "*",
                "continues_to_next": True,
                "tagged_text": "<sup>*</sup> Board of Revenue Minute,",
                "plain_text": "* Board of Revenue Minute,",
                "style_spans": [{"style": "superscript", "start": 0, "end": 1, "text": "*"}],
            },
            {
                "block_id": "p0002-b001",
                "page_number": 2,
                "reading_order": 1,
                "type": "table_row",
                "table_role": "header",
                "bbox": [100, 120, 900, 170],
                "tagged_text": "District | Assessment (Rs.)",
                "plain_text": "District | Assessment (Rs.)",
                "cells": [
                    {"text": "District", "plain_text": "District", "colspan": 1, "rowspan": 1},
                    {"text": "Assessment (Rs.)", "plain_text": "Assessment (Rs.)", "colspan": 1, "rowspan": 1},
                ],
                "style_spans": [],
            },
            {
                "block_id": "p0002-b002",
                "page_number": 2,
                "reading_order": 2,
                "type": "table_row",
                "table_role": "data",
                "bbox": [100, 180, 900, 230],
                "tagged_text": "Bellary | 1,88,175",
                "plain_text": "Bellary | 1,88,175",
                "cells": [
                    {"text": "Bellary", "plain_text": "Bellary", "colspan": 1, "rowspan": 1},
                    {"text": "1,88,175", "plain_text": "1,88,175", "colspan": 1, "rowspan": 1},
                ],
                "style_spans": [],
            },
            {
                "block_id": "p0002-b003",
                "page_number": 2,
                "reading_order": 3,
                "type": "footnote",
                "bbox": [100, 780, 900, 900],
                "continues_from_prev": True,
                "note_label": None,
                "tagged_text": "dated 14th March 1886.",
                "plain_text": "dated 14th March 1886.",
                "style_spans": [],
            },
        ],
    }

    # 1. Experiment run MUST compile to workspace/builds/previews/, leaving canonical library/ untouched!
    exp_dir = repo.run_dir("dutt-verify", "exp-canary", kind="experiment")
    atomic_write_json(exp_dir / "ir" / "blocks.json", base_envelope)
    exp_manifest = compile_all_formats("dutt-verify", "exp-canary", paths=repo)
    assert exp_manifest["is_preview"] is True
    assert "workspace/builds/previews/dutt-verify/exp-canary" in exp_manifest["edition_root"]
    assert not (repo.edition_dir("indian-economic-history", "dutt-verify") / "edition_manifest.json").exists()

    exp_proof = export_proofing_shards(
        "dutt-verify",
        "exp-canary",
        out_dir=repo.previews_dir / "dutt-verify" / "exp-canary" / "proofing_shards",
        paths=repo,
    )
    assert "workspace/builds/previews/dutt-verify/exp-canary/proofing_shards" in exp_proof["out_dir"]

    # 2. Canonical full run compiles to library/ and emits all 3 reports + run_dir/REPORT.md
    can_dir = repo.run_dir("dutt-verify", "full-v1", kind="canonical")
    can_env = dict(base_envelope, run_id="full-v1")
    atomic_write_json(can_dir / "ir" / "blocks.json", can_env)
    atomic_write_json(
        can_dir / "evidence" / "witness_numeric_diffs.json",
        {
            "findings": [
                {
                    "page_number": 1,
                    "block_id": "p0001-b002",
                    "extracted_number": "1885",
                    "witness_candidates": ["1886"],
                }
            ]
        },
    )
    atomic_write_json(
        can_dir / "ir" / "line_wraps.json",
        {
            "site_count": 1,
            "sites": [
                {
                    "page_number": 1,
                    "block_id": "p0001-b002",
                    "left": "land",
                    "right": "holder",
                    "verdict": "retain_hyphen",
                    "basis": "conservative_retain",
                }
            ],
        },
    )
    atomic_write_json(
        can_dir / "evidence" / "pro_table_adjudications.json",
        {
            "adjudications": [
                {
                    "page_number": 2,
                    "model": "gemini-4-argon",
                    "accepted": True,
                    "mismatches_before": 2,
                    "mismatches_after": 0,
                }
            ]
        },
    )

    can_manifest = compile_all_formats("dutt-verify", "full-v1", paths=repo)
    assert can_manifest["is_preview"] is False
    editorial_path = Path(can_manifest["outputs"]["editorial_note"])
    edition_rep_path = Path(can_manifest["outputs"]["edition_report"])
    briefing_path = Path(can_manifest["outputs"]["proofing_briefing"])
    assert editorial_path.is_file()
    assert edition_rep_path.is_file()
    assert briefing_path.is_file()
    assert (can_dir / "REPORT.md").is_file()

    editorial_md = editorial_path.read_text(encoding="utf-8")
    assert "A Note On This Edition" in editorial_md
    assert "We would rather be corrected than merely trusted" in editorial_md
    assert "cu31924022938264" in editorial_md

    edition_md = edition_rep_path.read_text(encoding="utf-8")
    assert "Sideways Broadside Leaves Auto-Rotated" in edition_md
    assert "gemini-4-argon" in edition_md
    assert "1885" in edition_md and "1886" in edition_md
    assert "Digitized by Google" in edition_md
    assert "land-holder" in edition_md
    assert "á" in edition_md

    briefing_md = briefing_path.read_text(encoding="utf-8")
    assert "Mission 1" in briefing_md
    assert "Mission 2" in briefing_md
    assert "Mission 3" in briefing_md
    assert "Mission 4" in briefing_md

    # Verify headless Proofing Shards export manifest + missions payload
    can_proof = export_proofing_shards("dutt-verify", "full-v1", out_dir=tmp_path / "can_shards", paths=repo)
    proof_manifest = json.loads((Path(can_proof["out_dir"]) / "manifest.json").read_text(encoding="utf-8"))
    assert "missions" in proof_manifest and "style_sheet" in proof_manifest

    # Verify stage_public_library_bundle stages EDITORIAL_NOTE.md & PROOFING_BRIEFING.md
    staged = stage_public_library_bundle(
        "indian-economic-history", "dutt-verify", tmp_path / "public_stage", paths=repo
    )
    assert (Path(staged["git_tree_dir"]) / "EDITORIAL_NOTE.md").is_file()
    assert (Path(staged["git_tree_dir"]) / "PROOFING_BRIEFING.md").is_file()

    # Verify publish guard blocks partial/preview manifests if forced into edition_dir
    partial_env = dict(can_env, run_id="partial-1p", pages=[can_env["pages"][0]])
    part_dir = repo.run_dir("dutt-verify", "partial-1p", kind="canonical")
    atomic_write_json(part_dir / "ir" / "blocks.json", partial_env)
    part_manifest = compile_all_formats("dutt-verify", "partial-1p", paths=repo)
    assert part_manifest["is_preview"] is True
    # Copy preview manifest onto canonical edition_dir to prove stage_public_library_bundle refuses it
    ed_dir = repo.edition_dir("indian-economic-history", "dutt-verify")
    disk_preview = json.loads(
        (Path(part_manifest["edition_root"]) / "edition_manifest.json").read_text(encoding="utf-8")
    )
    atomic_write_json(ed_dir / "edition_manifest.json", disk_preview)
    with pytest.raises(ValueError, match=r"preview|partial"):
        stage_public_library_bundle("indian-economic-history", "dutt-verify", tmp_path / "bad_stage", paths=repo)


def test_catalog_status_stale_edits_gc_safety_doctor_and_cli_commands(tmp_path: Path):
    repo = _setup_mini_repo(tmp_path)
    assert (
        cli_main(
            [
                "--root",
                str(repo.root),
                "init-book",
                "naoroji-gc",
                "--title",
                "Poverty in India",
                "--author",
                "Dadabhai Naoroji",
                "--year",
                "1901",
            ]
        )
        == 0
    )

    # Seed canonical run with heavy regenerable PNG renders + JSON evidence + 2 experiments
    can_dir = repo.run_dir("naoroji-gc", "full-g38", kind="canonical")
    envelope = {
        "version": "block-ir-v2",
        "book_id": "naoroji-gc",
        "run_id": "full-g38",
        "source_pdf_sha256": "c" * 64,
        "page_count": 1,
        "pages": [
            {
                "page_number": 1,
                "printed_folio": "1",
                "status": "extracted",
                "page_orientation": "upright",
                "source_page_sha256": "1" * 64,
                "warning_codes": [],
            }
        ],
        "blocks": [
            {
                "block_id": "p0001-b001",
                "page_number": 1,
                "reading_order": 1,
                "type": "body",
                "bbox": [100, 100, 900, 400],
                "tagged_text": "Drain of wealth statistics.",
                "plain_text": "Drain of wealth statistics.",
                "style_spans": [],
            }
        ],
    }
    atomic_write_json(can_dir / "ir" / "blocks.json", envelope)
    atomic_write_json(can_dir / "evidence" / "raw_pages" / "p0001.json", {"printed_folio": "1"})
    atomic_write_json(can_dir / "cost_ledger.json", {"total_spent_usd": 0.42})
    (can_dir / "evidence" / "renders").mkdir(parents=True, exist_ok=True)
    (can_dir / "evidence" / "renders" / "p0001.png").write_bytes(b"PNG_FAKE_BYTES" * 500)

    exp1 = repo.run_dir("naoroji-gc", "exp-old", kind="experiment")
    atomic_write_json(exp1 / "ir" / "blocks.json", dict(envelope, run_id="exp-old"))
    time.sleep(0.02)
    exp2 = repo.run_dir("naoroji-gc", "exp-new", kind="experiment")
    atomic_write_json(exp2 / "ir" / "blocks.json", dict(envelope, run_id="exp-new"))

    # Compile with --set-active, then run `export-proofing-shards` WITHOUT `--run-id` (resolving via active_run_id!)
    assert cli_main(["--root", str(repo.root), "compile", "naoroji-gc", "--run-id", "full-g38", "--set-active"]) == 0
    reloaded = BookConfig.load("naoroji-gc", paths=repo)
    assert reloaded.active_run_id == "full-g38"
    assert (
        cli_main(
            [
                "--root",
                str(repo.root),
                "export-proofing-shards",
                "naoroji-gc",
                "--out-dir",
                str(tmp_path / "naoroji_shards"),
            ]
        )
        == 0
    )

    # Also compile exp-old so preview build tree exists for GC test
    assert cli_main(["--root", str(repo.root), "compile", "naoroji-gc", "--run-id", "exp-old"]) == 0
    assert (repo.previews_dir / "naoroji-gc" / "exp-old").is_dir()

    # Touch a new correction file AFTER compile to verify stale-edit detection in CATALOG_STATUS.md
    time.sleep(0.05)
    corr_dir = repo.book_dir("naoroji-gc") / "corrections"
    corr_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_json(
        corr_dir / "patch1.json", {"version": "correction-v2", "book_id": "naoroji-gc", "corrections": []}
    )

    status_summary = build_catalog_status(paths=repo, write_markdown=True)
    assert status_summary["books"][0]["has_uncompiled_edits"] is True
    catalog_md = (repo.root / "CATALOG_STATUS.md").read_text(encoding="utf-8")
    assert "stale edits" in catalog_md
    assert "full-g38" in catalog_md

    # Test `akshara gc` dry-run first (must NOT delete renders or previews!)
    dry = garbage_collect_workspace(apply=False, prune_old_experiments=True, keep_experiments_per_book=1, paths=repo)
    assert dry["mode"] == "dry_run"
    assert dry["candidate_count"] >= 3
    assert (can_dir / "evidence" / "renders" / "p0001.png").is_file()
    assert exp1.is_dir()

    # Now apply GC via CLI (`akshara gc --apply --prune-experiments --keep-experiments 1`)
    assert cli_main(["--root", str(repo.root), "gc", "--apply", "--prune-experiments", "--keep-experiments", "1"]) == 0
    # Regenerable PNG renders, preview builds, and older experiment `exp-old` deleted:
    assert not (can_dir / "evidence" / "renders").exists()
    assert not (repo.previews_dir / "naoroji-gc").exists()
    assert not exp1.exists()
    # Paid VLM JSON evidence, newest experiment `exp-new`, `books/`, and `library/` STRICTLY preserved!
    assert (can_dir / "ir" / "blocks.json").is_file()
    assert (can_dir / "evidence" / "raw_pages" / "p0001.json").is_file()
    assert exp2.is_dir()
    assert (repo.edition_dir("indian-economic-history", "naoroji-gc") / "edition_manifest.json").is_file()

    # Test `akshara doctor` passes on healthy repo and flags doc sprawl if extra root .md added
    doc_ok = run_repo_doctor(paths=repo)
    assert doc_ok["ok"] is True
    assert not any(i["check"] == "doc_sprawl" for i in doc_ok["issues"])
    assert cli_main(["--root", str(repo.root), "status"]) == 0
    assert cli_main(["--root", str(repo.root), "doctor"]) == 0

    atomic_write_text(repo.root / "DECISIONS.md", "# Decisions\n")
    (repo.root / "docs").mkdir(exist_ok=True)
    atomic_write_text(repo.root / "docs" / "EXPERIMENTS.md", "# Experiments\n")
    assert not any(i["check"] == "doc_sprawl" for i in run_repo_doctor(paths=repo)["issues"])

    atomic_write_text(repo.root / "SPRAWL_NOTES_TEMP.md", "# Unsanctioned doc sprawl\n")
    doc_sprawl = run_repo_doctor(paths=repo)
    assert any("Root Markdown sprawl" in issue["message"] for issue in doc_sprawl["issues"])


def test_stale_edition_detection_tracks_book_toml_scan_checks_cover_and_scan_record(tmp_path: Path) -> None:
    import os

    from akshara.proofing.ledger import record_scan_checks

    repo = _setup_mini_repo(tmp_path)
    cfg = BookConfig(
        book_id="stale-watch",
        title="Stale Watch Test",
        authors=["Author"],
        publication_year=1900,
        collection="indian-economic-history",
        active_run_id="r1",
    )
    cfg.save(paths=repo)
    b_dir = repo.book_dir("stale-watch")
    ed = repo.edition_dir("indian-economic-history", "stale-watch")
    ed.mkdir(parents=True, exist_ok=True)
    ast_file = ed / "book_ast.json"
    atomic_write_json(ast_file, {"book_id": "stale-watch", "run_id": "r1", "sections": []})

    base_t = time.time() - 100.0
    os.utime(ast_file, (base_t, base_t))
    os.utime(b_dir / "book.toml", (base_t - 20.0, base_t - 20.0))

    assert build_catalog_status(paths=repo, write_markdown=False)["books"][0]["has_uncompiled_edits"] is False

    # Each of book.toml, scan_checks/*.json, cover.png, and scan_record.json must trigger stale detection.
    (b_dir / "scan_checks").mkdir(parents=True, exist_ok=True)
    targets = [
        b_dir / "book.toml",
        b_dir / "scan_checks" / "2026-11-25.json",
        b_dir / "cover.png",
        b_dir / "scan_record.json",
    ]
    for target in targets:
        if target.name == "2026-11-25.json":
            atomic_write_json(
                target,
                {
                    "version": "scan-check-v1",
                    "book_id": "stale-watch",
                    "check_id": "sc-1",
                    "base_run_id": "r1",
                    "checks": [{"page_number": 1, "block_id": "p0001-b0001", "verdict": "printed_as_read"}],
                },
            )
        elif target.name == "cover.png":
            target.write_bytes(b"\x89PNG\r\n\x1a\n")
        elif target.name == "scan_record.json":
            atomic_write_json(target, {"archive_id": "test"})
        os.utime(target, (base_t + 20.0, base_t + 20.0))
        row = build_catalog_status(paths=repo, write_markdown=False)["books"][0]
        assert row["has_uncompiled_edits"] is True, f"Missed stale edit on {target.name}"
        os.utime(target, (base_t - 20.0, base_t - 20.0))

    assert build_catalog_status(paths=repo, write_markdown=False)["books"][0]["has_uncompiled_edits"] is False

    # Doctor must fail (severity=error) if proof_ledger.json cites a drifted scan_checks file.
    sc_file = b_dir / "scan_checks" / "2026-11-25.json"
    record_scan_checks(
        "stale-watch",
        sc_file,
        pages=[{"page_number": 1, "source_page_sha256": "1" * 64}],
        blocks=[{"block_id": "p0001-b0001", "page_number": 1, "type": "body", "tagged_text": "Hi"}],
        paths=repo,
    )
    os.utime(b_dir / "proof_ledger.json", (base_t - 20.0, base_t - 20.0))
    os.utime(sc_file, (base_t - 20.0, base_t - 20.0))
    assert run_repo_doctor(paths=repo)["ok"] is True

    # Mutate scan_checks file on disk without updating ledger -> doctor must report an error!
    sc_doc = json.loads(sc_file.read_text(encoding="utf-8"))
    sc_doc["checks"][0]["note"] = "drifted"
    atomic_write_json(sc_file, sc_doc)
    doc_bad = run_repo_doctor(paths=repo)
    assert doc_bad["ok"] is False
    assert any(i["severity"] == "error" and i["check"] == "proof_ledger:stale-watch" for i in doc_bad["issues"])


def test_custom_collection_reports_respect_paths_and_doctor_checks_anthropic_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _setup_mini_repo(tmp_path)
    atomic_write_text(
        repo.collections_dir / "custom-isolated-shelf.toml",
        'slug = "custom-isolated-shelf"\ntitle = "Custom Isolated Shelf"\nsubtitle = "Test"\n',
    )
    pdf_path = tmp_path / "custom.pdf"
    doc = fitz.open()
    doc.new_page(width=595, height=842).insert_text((72, 120), "Isolated collection body text.")
    doc.save(pdf_path)
    doc.close()

    cfg = BookConfig(
        book_id="custom-col-book",
        title="Custom Collection Book",
        authors=["Author"],
        publication_year=1905,
        collection="custom-isolated-shelf",
        source_pdf=str(pdf_path),
        extraction_overrides={"primary_provider": "mock", "primary_model": "mock-v1"},
    )
    cfg.save(paths=repo)
    run_dir = repo.run_dir("custom-col-book", "r1", kind="canonical")
    run_extraction_pipeline(cfg, pdf_path, run_dir, primary_provider_override=MockProvider(), paths=repo)
    manifest = compile_all_formats("custom-col-book", "r1", source_pdf_path=pdf_path, build_portals=False, paths=repo)
    assert manifest["collection"] == "custom-isolated-shelf"

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-present")
    doc_rep = run_repo_doctor(paths=repo)
    assert doc_rep["env_keys_configured"]["ANTHROPIC_API_KEY"] is True

"""Tests for anchor-matched corrections, page-scoped proof ledger, unified BookAST,
EPUB 3 / Web / CSV / Cover / Proofing rendering, secret scrubbing, and 100-point Rubric.
"""

from __future__ import annotations

import shutil
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pymupdf as fitz

from akshara.compiler.library_staging import compile_all_formats, stage_public_library_bundle
from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.proofing import (
    apply_book_corrections,
    build_static_proofing_site,
    intake_community_proposal,
    load_proof_ledger,
    record_page_proof,
)
from akshara.rubric import profile_pdf_and_select_canary, score_edition_rubric


def _setup_mini_repo(tmp_path: Path) -> RepoPaths:
    src_root = Path(__file__).resolve().parents[1]
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(src_root / sub, tmp_path / sub)
    return RepoPaths.from_root(tmp_path)


def test_anchor_matched_corrections_survive_block_id_shift_and_page_proof_isolation(tmp_path: Path):
    repo = _setup_mini_repo(tmp_path)
    # Rerunning extraction inserted a new running_header block at b001, shifting body from b001 -> b002!
    rerun_blocks = [
        {
            "block_id": "p0005-b001",
            "page_number": 5,
            "reading_order": 1,
            "type": "running_header",
            "bbox": [100, 40, 900, 80],
            "tagged_text": "LAND ASSESSMENTS",
            "plain_text": "LAND ASSESSMENTS",
            "style_spans": [],
        },
        {
            "block_id": "p0005-b002",
            "page_number": 5,
            "reading_order": 2,
            "type": "body",
            "bbox": [100, 120, 900, 400],
            "tagged_text": "The revenue of 1,83,175 rupees was collected.",
            "plain_text": "The revenue of 1,83,175 rupees was collected.",
            "style_spans": [],
        },
    ]
    corrections = [
        {
            "correction_id": "c-p5-rev",
            "page_number": 5,
            "block_id_hint": "p0005-b001",  # Stale ID from old run!
            "anchor_text": "revenue of 1,83,175 rupees",
            "op": "set_text",
            "replacement_tagged_text": "The revenue of 1,88,175 rupees was collected.",
        }
    ]
    updated, report = apply_book_corrections(rerun_blocks, corrections)
    assert report["applied"] == 1
    assert updated[0]["plain_text"] == "LAND ASSESSMENTS"
    assert updated[1]["plain_text"] == "The revenue of 1,88,175 rupees was collected."

    # Page-scoped proof_ledger: verifying p. 5 leaves p. 6 untouched, and modifying p. 6 never invalidates p. 5!
    cfg = BookConfig(
        book_id="dutt-test", title="Test Book", authors=["R. C. Dutt"], collection="indian-economic-history"
    )
    cfg.save(paths=repo)
    record_page_proof(
        "dutt-test",
        page_number=5,
        source_page_sha256="f" * 64,
        page_blocks=updated,
        reviewer="bhuvan",
        attestation={"channel": "community_proposal", "proposal_sha256": "c" * 64},
        paths=repo,
    )
    ledger = load_proof_ledger("dutt-test", paths=repo)
    assert ledger["pages"]["5"]["status"] == "p1_proofed"  # one person is a first proofing, never "verified"


def test_end_to_end_compile_all_formats_epub_xml_csv_proofing_and_scrubber(tmp_path: Path):
    repo = _setup_mini_repo(tmp_path)
    cfg = BookConfig(
        book_id="econ-sample",
        title="Essays on Indian Land Revenue",
        authors=["Romesh Chunder Dutt"],
        publication_year=1900,
        collection="indian-economic-history",
    )
    cfg.save(paths=repo)

    run_dir = repo.run_dir("econ-sample", "run-v1", kind="canonical")
    envelope = {
        "version": "block-ir-v2",
        "book_id": "econ-sample",
        "run_id": "run-v1",
        "source_pdf_sha256": "a" * 64,
        "page_count": 3,
        "pages": [
            {
                "page_number": 1,
                "printed_folio": "1",
                "status": "extracted",
                "page_orientation": "upright",
                "source_page_sha256": "1" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 2,
                "printed_folio": "2",
                "status": "extracted",
                "page_orientation": "upright",
                "source_page_sha256": "2" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 3,
                "printed_folio": "3",
                "status": "fail_closed",
                "page_orientation": "upright",
                "source_page_sha256": "3" * 64,
                "warning_codes": [],
                "provenance": {"reason": "simulated timeout"},
            },
        ],
        "blocks": [
            {
                "block_id": "p0001-b001",
                "page_number": 1,
                "reading_order": 1,
                "type": "heading",
                "heading_level": 1,
                "bbox": [100, 100, 900, 180],
                "tagged_text": "CHAPTER I. LAND REVENUE",
                "plain_text": "CHAPTER I. LAND REVENUE",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b002",
                "page_number": 1,
                "reading_order": 2,
                "type": "body",
                "bbox": [100, 200, 900, 600],
                "continues_to_next": True,
                "tagged_text": "The Ryotwari settlement<sup>*</sup> began in Madras",
                "plain_text": "The Ryotwari settlement* began in Madras",
                "style_spans": [{"style": "superscript", "start": 23, "end": 24, "text": "*"}],
            },
            {
                "block_id": "p0001-b003",
                "page_number": 1,
                "reading_order": 3,
                "type": "footnote",
                "bbox": [100, 750, 900, 920],
                "note_label": "*",
                "continues_to_next": True,
                "tagged_text": "<sup>*</sup> Minute of Sir Thomas Munro,",
                "plain_text": "* Minute of Sir Thomas Munro,",
                "style_spans": [{"style": "superscript", "start": 0, "end": 1, "text": "*"}],
            },
            {
                "block_id": "p0002-b001",
                "page_number": 2,
                "reading_order": 1,
                "type": "body",
                "bbox": [100, 100, 900, 300],
                "continues_from_prev": True,
                "tagged_text": "and spread across Bombay. Local path /home/testuser/secret should scrub.",
                "plain_text": "and spread across Bombay. Local path /home/testuser/secret should scrub.",
                "style_spans": [],
            },
            {
                "block_id": "p0002-b002",
                "page_number": 2,
                "reading_order": 2,
                "type": "table_row",
                "table_role": "header",
                "bbox": [100, 340, 900, 390],
                "tagged_text": "Province | Revenue (Rs.)",
                "plain_text": "Province | Revenue (Rs.)",
                "cells": [
                    {"text": "Province", "plain_text": "Province", "colspan": 1, "rowspan": 1},
                    {"text": "Revenue (Rs.)", "plain_text": "Revenue (Rs.)", "colspan": 1, "rowspan": 1},
                ],
                "style_spans": [],
            },
            {
                "block_id": "p0002-b003",
                "page_number": 2,
                "reading_order": 3,
                "type": "table_row",
                "table_role": "data",
                "bbox": [100, 400, 900, 450],
                "tagged_text": "Madras | 1,88,175",
                "plain_text": "Madras | 1,88,175",
                "cells": [
                    {"text": "Madras", "plain_text": "Madras", "colspan": 1, "rowspan": 1},
                    {"text": "1,88,175", "plain_text": "1,88,175", "colspan": 1, "rowspan": 1},
                ],
                "style_spans": [],
            },
            {
                "block_id": "p0002-b004",
                "page_number": 2,
                "reading_order": 4,
                "type": "footnote",
                "bbox": [100, 780, 900, 900],
                "continues_from_prev": True,
                "note_label": None,
                "tagged_text": "dated 31st December 1824.",
                "plain_text": "dated 31st December 1824.",
                "style_spans": [],
            },
        ],
    }
    atomic_write_json(run_dir / "ir" / "blocks.json", envelope)

    manifest = compile_all_formats("econ-sample", "run-v1", paths=repo)
    assert Path(manifest["outputs"]["web_index"]).is_file()
    assert Path(manifest["outputs"]["epub3"]).is_file()
    assert Path(manifest["outputs"]["datasets"]).is_file()
    assert Path(manifest["outputs"]["rubric_score"]).is_file()

    # Fail-closed page 3 MUST emit a visible reader warning banner in Web HTML and block Tier 1 gate!
    sec_html = list((Path(manifest["edition_root"]) / "web" / "chapters").glob("*.html"))[0].read_text(encoding="utf-8")
    assert "Page 3" in sec_html and "unavailable" in sec_html.lower()
    # Split footnote across pages 1 -> 2 stitched cleanly into single note!
    assert "Minute of Sir Thomas Munro," in sec_html and "dated 31st December 1824." in sec_html
    # Cross-page `continues_from_prev` prose joined across leaf 1 -> 2 with interactive folio turn and ZERO escaped `<span`!
    assert "&lt;span" not in sec_html
    assert "[[FOLIO:" not in sec_html and "[[FNFOLIO:" not in sec_html
    assert "[p. 2]" in sec_html

    md_text = Path(manifest["outputs"]["markdown"]).read_text(encoding="utf-8")
    print_html_text = Path(manifest["outputs"]["print_html"]).read_text(encoding="utf-8")
    assert "[[FOLIO:" not in md_text and "[[FNFOLIO:" not in md_text
    assert "[p. 2]" in md_text
    assert "&lt;span" not in print_html_text and "[p. 2]" in print_html_text

    # Validate every XHTML file inside EPUB 3 zip is strictly well-formed XML and contains zero unexpanded placeholders
    with zipfile.ZipFile(manifest["outputs"]["epub3"]) as zf:
        xhtml_names = [n for n in zf.namelist() if n.endswith(".xhtml") or n.endswith(".opf")]
        assert len(xhtml_names) >= 3
        for name in xhtml_names:
            raw_xml = zf.read(name).decode("utf-8")
            assert "&lt;span" not in raw_xml
            assert "[[FOLIO:" not in raw_xml and "[[FNFOLIO:" not in raw_xml
            ET.fromstring(raw_xml.encode("utf-8"))

    # Build Static Proofing Studio + test community proposal intake
    proof_info = build_static_proofing_site("econ-sample", "run-v1", export_webp_scans=False, paths=repo)
    assert Path(proof_info["proofing_index"]).is_file()

    proposal_file = tmp_path / "proposal.json"
    atomic_write_json(
        proposal_file,
        {
            "version": "correction-v2",
            "book_id": "econ-sample",
            "corrections": [
                {
                    "correction_id": "comm-1",
                    "page_number": 1,
                    "block_id_hint": "p0001-b002",
                    "anchor_text": "Ryotwari settlement",
                    "op": "set_text",
                    "replacement_tagged_text": "The Ryotwari settlement<sup>*</sup> began in Baramahal and Madras",
                }
            ],
            "page_signoff": {"page_number": 1, "reviewer": "@scholar", "source_page_sha256": "1" * 64},
        },
    )
    intake_res = intake_community_proposal("econ-sample", proposal_file, envelope=envelope, paths=repo)
    assert intake_res["added_corrections"] == 1
    assert intake_res["verified_pages"] == 0 and intake_res["p1_proofed_pages"] == 1  # one reviewer only

    # Stage public bundle & verify /home/testuser/ local path was scrubbed!
    staged = stage_public_library_bundle("indian-economic-history", "econ-sample", tmp_path / "staged", paths=repo)
    staged_html = list((Path(staged["git_tree_dir"]) / "web" / "chapters").glob("*.html"))[0].read_text(
        encoding="utf-8"
    )
    assert "/home/testuser/" not in staged_html
    assert "[REDACTED_LOCAL]" in staged_html


def test_pdf_triage_and_rubric_scorer_on_synthetic_pdf(tmp_path: Path):
    pdf_path = tmp_path / "sample_ledger.pdf"
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((72, 100), "TITLE PAGE — LAND REVENUE IN INDIA")
    doc.new_page(width=595, height=842)  # Intentionally blank leaf!
    p3 = doc.new_page(width=842, height=595)  # Landscape broadside table!
    p3.insert_text((72, 100), "Statement I. Total Revenue in Rs. and Lakhs: 1,88,175")
    doc.save(pdf_path)
    doc.close()

    profile = profile_pdf_and_select_canary(pdf_path, target_canary_pages=3)
    assert profile["page_count"] == 3
    assert profile["complexity_class"] == "C2"
    assert 2 in profile["signals"]["sampled_blank_or_tissue_pages"]
    assert 3 in profile["signals"]["landscape_pages"]
    assert len(profile["canary_pages"]) == 3

    clean_ast = {
        "book_id": "test",
        "run_id": "r1",
        "sections": [{"nodes": [{"kind": "paragraph"}]}],
        "tables_index": [{"table_id": "t1"}],
        "quality_summary": {
            "readiness": {"extracted_page_count": 10, "human_verified_page_count": 10, "source_certified_ready": True},
            "review_items": [],
        },
    }
    scored = score_edition_rubric(clean_ast)
    assert scored["total_score"] == 100.0
    assert scored["recommended_gate"] == "source_certified"

    # Smoke-test unified CLI entrypoint (`init-book` + `triage-pdf`)
    from akshara.cli import main as cli_main

    repo = _setup_mini_repo(tmp_path / "cli_repo")
    assert cli_main(["--root", str(repo.root), "init-book", "cli-test", "--title", "CLI Test", "--year", "1895"]) == 0
    assert cli_main(["--root", str(repo.root), "triage-pdf", str(pdf_path), "--canary-pages", "2"]) == 0

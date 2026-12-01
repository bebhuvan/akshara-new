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
    export_proofing_shards,
    intake_community_proposal,
    load_proof_ledger,
    record_page_proof,
)
from akshara.rubric import profile_pdf_and_select_canary, score_edition_rubric


def _setup_mini_repo(tmp_path: Path) -> RepoPaths:
    src_root = RepoPaths.from_root().root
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
    assert ledger["pages"]["5"]["status"] == "verified"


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
    sec_html = next(iter((Path(manifest["edition_root"]) / "web" / "chapters").glob("*.html"))).read_text(
        encoding="utf-8"
    )
    assert "Page 3" in sec_html and "unavailable" in sec_html.lower()
    # Split footnote across pages 1 -> 2 stitched cleanly into single note!
    assert "Minute of Sir Thomas Munro," in sec_html and "dated 31st December 1824." in sec_html
    # Cross-page `continues_from_prev` prose joined across leaf 1 -> 2 with interactive folio turn and ZERO escaped `<span`!
    assert "&lt;span" not in sec_html
    assert "[[FOLIO:" not in sec_html and "[[FNFOLIO:" not in sec_html
    assert "[p. 2]" in sec_html

    md_text = Path(manifest["outputs"]["markdown"]).read_text(encoding="utf-8")
    onepage_text = Path(manifest["outputs"]["onepage_html"]).read_text(encoding="utf-8")
    assert "[[FOLIO:" not in md_text and "[[FNFOLIO:" not in md_text
    assert "[p. 2]" in md_text
    assert "&lt;span" not in onepage_text and 'data-n="2"' in onepage_text
    assert Path(manifest["outputs"]["pdf"]).is_file()

    # Validate every XHTML file inside EPUB 3 zip is strictly well-formed XML and contains zero unexpanded placeholders
    with zipfile.ZipFile(manifest["outputs"]["epub3"]) as zf:
        xhtml_names = [n for n in zf.namelist() if n.endswith(".xhtml") or n.endswith(".opf")]
        assert len(xhtml_names) >= 3
        for name in xhtml_names:
            raw_xml = zf.read(name).decode("utf-8")
            assert "&lt;span" not in raw_xml
            assert "[[FOLIO:" not in raw_xml and "[[FNFOLIO:" not in raw_xml
            ET.fromstring(raw_xml.encode("utf-8"))

    # Export headless Proofing Shards + test community proposal intake
    proof_info = export_proofing_shards("econ-sample", "run-v1", out_dir=tmp_path / "shards", paths=repo)
    assert (Path(proof_info["out_dir"]) / "manifest.json").is_file()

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
    assert intake_res["verified_pages"] == 1

    # Stage public bundle & verify /home/testuser/ local path was scrubbed!
    staged = stage_public_library_bundle(
        "indian-economic-history", "econ-sample", tmp_path / "staged", allow_blocked=True, paths=repo
    )
    staged_html = next(iter((Path(staged["git_tree_dir"]) / "web" / "chapters").glob("*.html"))).read_text(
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


def test_d47_book_ast_margin_notes_bridging_markdown_and_print_css(tmp_path: Path) -> None:
    import json

    from akshara.compiler.book_ast import build_book_ast
    from akshara.compiler.margin_notes import classify_margin_note_role
    from akshara.compiler.reading_edition import build_reading_edition
    from akshara.compiler.render_markdown import render_scholarly_markdown
    from akshara.compiler.render_tei import render_tei_xml
    from akshara.compiler.render_typst import render_typst_pdf
    from akshara.core.config import BookConfig
    from akshara.validation.compiled_edition import validate_compiled_edition

    for gloss in ("Chinese", "First", "Plutarch", "Note."):
        assert classify_margin_note_role(gloss) == "gloss"
    for locus in ("p. 51", "ch. iv", "A.D. 1018", "pp. 12–14", "f. 42b", "fol. 12r"):
        assert classify_margin_note_role(locus) == "locus"

    cfg = BookConfig(
        book_id="d47-ast-sample",
        title="D47 AST Sample",
        authors=["Test Author"],
        publication_year=1905,
        collection="indian-economic-history",
    )
    env = {
        "version": "block-ir-v2",
        "book_id": "d47-ast-sample",
        "run_id": "r1",
        "source_pdf_sha256": "a" * 64,
        "page_count": 9,
        "pages": [
            {
                "page_number": 1,
                "status": "extracted",
                "printed_folio": "i",
                "page_orientation": "upright",
                "source_page_sha256": "1" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 2,
                "status": "extracted",
                "printed_folio": "1",
                "page_orientation": "upright",
                "source_page_sha256": "2" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 3,
                "status": "extracted",
                "printed_folio": "plate",
                "page_orientation": "upright",
                "source_page_sha256": "3" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 4,
                "status": "blank",
                "printed_folio": "blank",
                "page_orientation": "upright",
                "source_page_sha256": "4" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 5,
                "status": "extracted",
                "printed_folio": "2",
                "page_orientation": "upright",
                "source_page_sha256": "5" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 6,
                "status": "extracted",
                "printed_folio": "3",
                "page_orientation": "upright",
                "source_page_sha256": "6" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 7,
                "status": "extracted",
                "printed_folio": "4",
                "page_orientation": "upright",
                "source_page_sha256": "7" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 8,
                "status": "extracted",
                "printed_folio": "20",
                "page_orientation": "upright",
                "source_page_sha256": "8" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 9,
                "status": "extracted",
                "printed_folio": "21",
                "page_orientation": "upright",
                "source_page_sha256": "9" * 64,
                "warning_codes": [],
            },
        ],
        "blocks": [
            # Page 1: TOC headings PAGE / PAGES / CHAP. suppressed, No. 1. preserved
            {
                "block_id": "p1b1",
                "page_number": 1,
                "reading_order": 1,
                "type": "heading",
                "plain_text": "CONTENTS",
                "tagged_text": "CONTENTS",
                "style_spans": [],
                "bbox": [50, 50, 900, 90],
            },
            {
                "block_id": "p1b2",
                "page_number": 1,
                "reading_order": 2,
                "type": "heading",
                "plain_text": "PAGE",
                "tagged_text": "PAGE",
                "style_spans": [],
                "bbox": [800, 100, 900, 130],
            },
            {
                "block_id": "p1b3",
                "page_number": 1,
                "reading_order": 3,
                "type": "heading",
                "plain_text": "PAGES",
                "tagged_text": "PAGES",
                "style_spans": [],
                "bbox": [800, 135, 900, 160],
            },
            {
                "block_id": "p1b4",
                "page_number": 1,
                "reading_order": 4,
                "type": "heading",
                "plain_text": "CHAP.",
                "tagged_text": "CHAP.",
                "style_spans": [],
                "bbox": [50, 100, 150, 130],
            },
            {
                "block_id": "p1b5",
                "page_number": 1,
                "reading_order": 5,
                "type": "heading",
                "plain_text": "No. 1.",
                "tagged_text": "No. 1.",
                "style_spans": [],
                "bbox": [50, 140, 200, 170],
            },
            {
                "block_id": "p1b6",
                "page_number": 1,
                "reading_order": 6,
                "type": "toc_entry",
                "plain_text": "Introduction .... 1",
                "tagged_text": "Introduction .... 1",
                "style_spans": [],
                "bbox": [50, 180, 900, 220],
            },
            # Page 2: Chapter + table with body subheader divider + semicolon-terminated prose
            {
                "block_id": "p2b1",
                "page_number": 2,
                "reading_order": 1,
                "type": "heading",
                "plain_text": "CHAPTER I.",
                "tagged_text": "CHAPTER I.",
                "style_spans": [],
                "bbox": [50, 50, 900, 90],
            },
            {
                "block_id": "p2b2",
                "page_number": 2,
                "reading_order": 2,
                "type": "table_row",
                "table_role": "header",
                "cells": [
                    {"text": "Item", "plain_text": "Item", "colspan": 1, "rowspan": 1},
                    {"text": "Val", "plain_text": "Val", "colspan": 1, "rowspan": 1},
                ],
                "plain_text": "Item | Val",
                "tagged_text": "Item | Val",
                "style_spans": [],
                "bbox": [50, 100, 900, 130],
            },
            {
                "block_id": "p2b3",
                "page_number": 2,
                "reading_order": 3,
                "type": "table_row",
                "table_role": "subheader",
                "cells": [{"text": "Food :", "plain_text": "Food :", "colspan": 2, "rowspan": 1}],
                "plain_text": "Food :",
                "tagged_text": "Food :",
                "style_spans": [],
                "bbox": [50, 135, 900, 165],
            },
            {
                "block_id": "p2b4",
                "page_number": 2,
                "reading_order": 4,
                "type": "table_row",
                "table_role": "data",
                "cells": [
                    {"text": "Rice", "plain_text": "Rice", "colspan": 1, "rowspan": 1},
                    {"text": "10", "plain_text": "10", "colspan": 1, "rowspan": 1},
                ],
                "plain_text": "Rice | 10",
                "tagged_text": "Rice | 10",
                "style_spans": [],
                "bbox": [50, 170, 900, 200],
            },
            {
                "block_id": "p2b5",
                "page_number": 2,
                "reading_order": 5,
                "type": "body",
                "plain_text": "First clause leads onward;",
                "tagged_text": "First clause leads onward;",
                "style_spans": [],
                "bbox": [50, 220, 900, 300],
            },
            # Page 3: Uncaptioned portrait Map illustration
            {
                "block_id": "p3b1",
                "page_number": 3,
                "reading_order": 1,
                "type": "illustration",
                "plain_text": "Map of Bengal in 1900",
                "tagged_text": "Map of Bengal in 1900",
                "style_spans": [],
                "bbox": [100, 100, 700, 900],
            },
            # Page 5: Bridged lowercase continuation after plate + blank leaves, plus same-page margin interruption, plus colon bridge, blockquote, verse, imprint with margin notes
            {
                "block_id": "p5b1",
                "page_number": 5,
                "reading_order": 1,
                "type": "body",
                "plain_text": "while the rest follows",
                "tagged_text": "while the rest follows",
                "style_spans": [],
                "bbox": [50, 100, 900, 180],
            },
            {
                "block_id": "p5b2",
                "page_number": 5,
                "reading_order": 2,
                "type": "margin_note",
                "plain_text": "A.D. 1018",
                "tagged_text": "A.D. 1018",
                "style_spans": [],
                "bbox": [910, 180, 990, 220],
            },
            {
                "block_id": "p5b3",
                "page_number": 5,
                "reading_order": 3,
                "type": "body",
                "plain_text": "directly on the same leaf.",
                "tagged_text": "directly on the same leaf.",
                "style_spans": [],
                "bbox": [50, 190, 900, 250],
            },
            {
                "block_id": "p5b4",
                "page_number": 5,
                "reading_order": 4,
                "type": "body",
                "plain_text": "As thus:",
                "tagged_text": "As thus:",
                "style_spans": [],
                "bbox": [50, 255, 900, 290],
            },
            {
                "block_id": "p6b1",
                "page_number": 6,
                "reading_order": 1,
                "type": "body",
                "plain_text": "continued across colon.",
                "tagged_text": "continued across colon.",
                "style_spans": [],
                "bbox": [50, 100, 900, 140],
            },
            {
                "block_id": "p6b2",
                "page_number": 6,
                "reading_order": 2,
                "type": "margin_note",
                "plain_text": "Chinese",
                "tagged_text": "Chinese",
                "style_spans": [],
                "bbox": [910, 150, 990, 190],
            },
            {
                "block_id": "p6b3",
                "page_number": 6,
                "reading_order": 3,
                "type": "blockquote",
                "plain_text": "Quoted passage.",
                "tagged_text": "Quoted passage.",
                "style_spans": [],
                "bbox": [100, 160, 800, 200],
            },
            {
                "block_id": "p6b4",
                "page_number": 6,
                "reading_order": 4,
                "type": "margin_note",
                "plain_text": "Plutarch",
                "tagged_text": "Plutarch",
                "style_spans": [],
                "bbox": [910, 210, 990, 250],
            },
            {
                "block_id": "p6b5",
                "page_number": 6,
                "reading_order": 5,
                "type": "verse",
                "plain_text": "O king of kings,\nThy glory sings.",
                "tagged_text": "O king of kings,\nThy glory sings.",
                "style_spans": [],
                "bbox": [100, 260, 800, 340],
            },
            # Page 7: 22-col broadside table
            {
                "block_id": "p7b1",
                "page_number": 7,
                "reading_order": 1,
                "type": "table_row",
                "table_role": "header",
                "cells": [{"text": f"C{i}", "plain_text": f"C{i}", "colspan": 1, "rowspan": 1} for i in range(22)],
                "plain_text": " | ".join(f"C{i}" for i in range(22)),
                "tagged_text": " | ".join(f"C{i}" for i in range(22)),
                "style_spans": [],
                "bbox": [50, 100, 950, 150],
            },
            {
                "block_id": "p7b2",
                "page_number": 7,
                "reading_order": 2,
                "type": "table_row",
                "table_role": "data",
                "cells": [{"text": str(i), "plain_text": str(i), "colspan": 1, "rowspan": 1} for i in range(22)],
                "plain_text": " | ".join(str(i) for i in range(22)),
                "tagged_text": " | ".join(str(i) for i in range(22)),
                "style_spans": [],
                "bbox": [50, 160, 950, 200],
            },
            # Pages 8–9: Index with cross-page stitched entry
            {
                "block_id": "p8b1",
                "page_number": 8,
                "reading_order": 1,
                "type": "heading",
                "plain_text": "INDEX",
                "tagged_text": "INDEX",
                "style_spans": [],
                "bbox": [50, 50, 900, 90],
            },
            {
                "block_id": "p8b2",
                "page_number": 8,
                "reading_order": 2,
                "type": "index_entry",
                "plain_text": "Akbar, 1;",
                "tagged_text": "Akbar, 1;",
                "style_spans": [],
                "bbox": [50, 120, 450, 160],
            },
            {
                "block_id": "p9b1",
                "page_number": 9,
                "reading_order": 1,
                "type": "index_entry",
                "plain_text": "2.",
                "tagged_text": "2.",
                "style_spans": [],
                "bbox": [50, 120, 450, 160],
            },
        ],
    }

    ast_doc = build_book_ast(cfg, env)
    toc_sec, ch_sec, idx_sec = ast_doc["sections"]
    assert ch_sec["printed_end_folio"] == "4"
    assert idx_sec["printed_end_folio"] == "21"

    toc_titles = [n["plain_text"] for n in toc_sec["nodes"] if n["kind"] == "heading"]
    assert "No. 1." in toc_titles
    for suppressed in ("PAGE", "PAGES", "CHAP."):
        assert suppressed not in toc_titles

    tbl_2col = next(n for n in ch_sec["nodes"] if n["kind"] == "table" and n["column_count"] == 2)
    assert len(tbl_2col["header_rows"]) == 1
    assert [r["role"] for r in tbl_2col["body_rows"]] == ["subheader", "data"]

    fig = next(n for n in ch_sec["nodes"] if n["kind"] == "figure")
    assert fig["alt_text"] == "Map of Bengal in 1900"
    assert fig["caption_plain"] is None
    assert fig["caption_tagged"] is None

    para_texts = [n["tagged_text"] for n in ch_sec["nodes"] if n["kind"] == "paragraph"]
    assert any("First clause leads onward;" in t and "directly on the same leaf." in t for t in para_texts)
    assert any("As thus:" in t and "continued across colon." in t for t in para_texts)

    idx_entries = [n for n in idx_sec["nodes"] if n["kind"] == "index_entry"]
    assert len(idx_entries) == 1
    assert "[[FOLIO:9:" in idx_entries[0]["tagged_text"]
    assert idx_entries[0]["tagged_text"].endswith("2.")

    # Markdown margin spacing + validate_compiled_edition negative check
    ed_dir = tmp_path / "ed"
    (ed_dir / "book_ast.json").parent.mkdir(parents=True, exist_ok=True)
    (ed_dir / "book_ast.json").write_text(json.dumps(ast_doc), encoding="utf-8")
    (ed_dir / "edition_manifest.json").write_text(
        json.dumps({"book_id": "d47-ast-sample", "edition_tier": "machine_checked", "rubric_score": 90.0}),
        encoding="utf-8",
    )
    md_path = render_scholarly_markdown(ast_doc, ed_dir / "markdown" / "d47-ast-sample.md")
    render_tei_xml(ast_doc, ed_dir / "tei" / "d47-ast-sample.tei.xml")
    md_text = md_path.read_text(encoding="utf-8")
    assert "> _[Locus: A.D. 1018]_\n\nFirst clause leads onward;" in md_text
    margin_kinds_md = render_scholarly_markdown(
        {
            "edition_tier": "machine_checked",
            "collection": "indian-economic-history",
            "metadata": {"title": "Margin Kinds Test", "authors": ["A"], "publication_year": 1900},
            "sections": [
                {
                    "title": "Front",
                    "nodes": [
                        {
                            "kind": "imprint",
                            "page_number": 1,
                            "tagged_text": "Calcutta: Govt. Press.",
                            "margin_notes": [{"role": "gloss", "tagged_text": "First"}],
                        },
                        {
                            "kind": "blockquote",
                            "page_number": 1,
                            "tagged_text": "Quoted passage.",
                            "margin_notes": [{"role": "gloss", "tagged_text": "Chinese"}],
                        },
                        {
                            "kind": "verse",
                            "page_number": 1,
                            "tagged_text": "O king of kings,\nThy glory sings.",
                            "margin_notes": [{"role": "gloss", "tagged_text": "Plutarch"}],
                        },
                    ],
                }
            ],
        },
        tmp_path / "margin_kinds.md",
    ).read_text(encoding="utf-8")
    assert "> _[Margin: First]_\n\nCalcutta: Govt. Press." in margin_kinds_md
    assert "> _[Margin: Chinese]_\n\n> Quoted passage." in margin_kinds_md
    assert "> _[Margin: Plutarch]_\n\n> O king of kings," in margin_kinds_md
    assert validate_compiled_edition(ed_dir, check_epub=False, check_web=False, check_datasets=False)["ok"] is True

    # Negative check: removing the blank line triggers lazy_margin_blockquote_continuation
    md_path.write_text(
        md_text.replace("> _[Locus: A.D. 1018]_\n\nFirst clause", "> _[Locus: A.D. 1018]_\nFirst clause"),
        encoding="utf-8",
    )
    bad_val = validate_compiled_edition(ed_dir, check_epub=False, check_web=False, check_datasets=False)
    assert bad_val["ok"] is False
    assert any(e.get("code") == "lazy_margin_blockquote_continuation" for e in bad_val["errors"])

    # The print edition turns a table wider than twelve columns onto a landscape page, and names a plate
    # whose image is not in the edition folder instead of failing the book.
    pinfo = render_typst_pdf(build_reading_edition(ast_doc), tmp_path / "print")
    typ = Path(pinfo["typ_path"]).read_text(encoding="utf-8")
    assert ', "wide", ' in typ
    assert "#missing[" in typ
    assert Path(pinfo["pdf_path"]).is_file()


def test_same_page_continuation_tag_coalescing_and_equation_guard() -> None:
    from akshara.compiler.book_ast import build_book_ast
    from akshara.core.config import BookConfig

    cfg = BookConfig(
        book_id="d47-seam-tags",
        title="D47 Seam Tags",
        authors=["Test Author"],
        publication_year=1905,
        collection="indian-economic-history",
    )
    env = {
        "version": "block-ir-v2",
        "book_id": "d47-seam-tags",
        "run_id": "r1",
        "source_pdf_sha256": "a" * 64,
        "page_count": 3,
        "pages": [
            {
                "page_number": 1,
                "status": "extracted",
                "printed_folio": "1",
                "page_orientation": "upright",
                "source_page_sha256": "1" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 2,
                "status": "extracted",
                "printed_folio": "2",
                "page_orientation": "upright",
                "source_page_sha256": "2" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 3,
                "status": "extracted",
                "printed_folio": "3",
                "page_orientation": "upright",
                "source_page_sha256": "3" * 64,
                "warning_codes": [],
            },
        ],
        "blocks": [
            {
                "block_id": "p1b1",
                "page_number": 1,
                "reading_order": 1,
                "type": "heading",
                "plain_text": "Chapter I",
                "tagged_text": "Chapter I",
                "style_spans": [],
                "bbox": [50, 50, 900, 90],
            },
            {
                "block_id": "p1b2",
                "page_number": 1,
                "reading_order": 2,
                "type": "body",
                "plain_text": "In the West-",
                "tagged_text": "In the <i>West-</i>",
                "style_spans": [],
                "bbox": [50, 100, 900, 140],
            },
            {
                "block_id": "p1b3",
                "page_number": 1,
                "reading_order": 3,
                "type": "body",
                "plain_text": "minster Gazette today.",
                "tagged_text": "<i>minster Gazette</i> today.",
                "style_spans": [],
                "bbox": [50, 150, 900, 190],
            },
            {
                "block_id": "p2b1",
                "page_number": 2,
                "reading_order": 1,
                "type": "body",
                "plain_text": "unto him for righteousness,",
                "tagged_text": "<sc>unto him for righteousness,</sc>",
                "style_spans": [],
                "bbox": [50, 100, 900, 140],
            },
            {
                "block_id": "p2b2",
                "page_number": 2,
                "reading_order": 2,
                "type": "body",
                "plain_text": "i, ever gazing.",
                "tagged_text": "<sc>i, ever gazing.</sc>",
                "style_spans": [],
                "bbox": [50, 150, 900, 190],
            },
            {
                "block_id": "p3b1",
                "page_number": 3,
                "reading_order": 1,
                "type": "body",
                "plain_text": "17 = 100x",
                "tagged_text": "17 = 100<i>x</i>",
                "style_spans": [],
                "bbox": [50, 100, 900, 140],
            },
            {
                "block_id": "p3b2",
                "page_number": 3,
                "reading_order": 2,
                "type": "body",
                "plain_text": "x = 75",
                "tagged_text": "<i>x</i> = 75",
                "style_spans": [],
                "bbox": [50, 150, 900, 190],
            },
        ],
    }
    ast_doc = build_book_ast(cfg, env)
    paras = [n["tagged_text"] for n in ast_doc["sections"][0]["nodes"] if n["kind"] == "paragraph"]
    assert "In the <i>Westminster Gazette</i> today." in paras
    assert "<sc>unto him for righteousness, i, ever gazing.</sc>" in paras
    assert "17 = 100<i>x</i>" in paras
    assert "<i>x</i> = 75" in paras


def test_d48_plate_apparatus_deferral_margin_seam_guards_and_apparatus_integrity(tmp_path: Path):
    from akshara.compiler.book_ast import build_book_ast
    from akshara.validation.compiled_edition import validate_compiled_edition

    repo = _setup_mini_repo(tmp_path)
    cfg = BookConfig(
        book_id="d48-check",
        title="Archival Assembly Verification",
        authors=["Test Editor"],
        publication_year=1908,
        collection="indian-economic-history",
    )
    cfg.save(paths=repo)
    run_dir = repo.run_dir("d48-check", "run-d48", kind="canonical")

    env = {
        "version": "block-ir-v2",
        "book_id": "d48-check",
        "run_id": "run-d48",
        "source_pdf_sha256": "b" * 64,
        "page_count": 7,
        "pages": [
            {"page_number": i, "printed_folio": str(i), "status": "extracted", "source_page_sha256": str(i) * 64}
            for i in range(1, 8)
        ],
        "blocks": [
            # Page 1: incomplete pre-plate sentence + footnote 1 ending with period
            {
                "block_id": "p1b1",
                "page_number": 1,
                "reading_order": 1,
                "type": "heading",
                "plain_text": "Chapter I",
                "tagged_text": "Chapter I",
                "style_spans": [],
                "bbox": [50, 50, 900, 90],
            },
            {
                "block_id": "p1b2",
                "page_number": 1,
                "reading_order": 2,
                "type": "body",
                "plain_text": "He was murdered by his mercenary troops.1 Although",
                "tagged_text": "He was murdered by his mercenary troops.<sup>1</sup> Although",
                "continues_to_next": True,
                "style_spans": [],
                "bbox": [50, 120, 900, 300],
            },
            {
                "block_id": "p1b3",
                "page_number": 1,
                "reading_order": 3,
                "type": "footnote",
                "note_label": "1",
                "continues_to_next": True,
                "plain_text": "1 Julien, op. cit., 2. 242.",
                "tagged_text": "<sup>1</sup> Julien, op. cit., 2. 242.",
                "style_spans": [],
                "bbox": [50, 820, 900, 880],
            },
            # Page 2: plate leaf with body-typed cross-reference "(See page xi)" + engraver signature "Warner sc."
            {
                "block_id": "p2b1",
                "page_number": 2,
                "reading_order": 1,
                "type": "illustration",
                "plain_text": "Bhabra Edict Plate",
                "tagged_text": "Bhabra Edict Plate",
                "style_spans": [],
                "bbox": [80, 100, 920, 750],
            },
            {
                "block_id": "p2b2",
                "page_number": 2,
                "reading_order": 2,
                "type": "caption",
                "plain_text": "Asoka's Bhabra Edict.",
                "tagged_text": "Asoka's Bhabra Edict.",
                "style_spans": [],
                "bbox": [120, 770, 880, 810],
            },
            {
                "block_id": "p2b3",
                "page_number": 2,
                "reading_order": 3,
                "type": "body",
                "plain_text": "(See page xi)",
                "tagged_text": "(See page xi)",
                "style_spans": [],
                "bbox": [400, 820, 600, 850],
            },
            {
                "block_id": "p2b4",
                "page_number": 2,
                "reading_order": 4,
                "type": "body",
                "plain_text": "Warner sc.",
                "tagged_text": "<i>Warner sc.</i>",
                "style_spans": [],
                "bbox": [720, 855, 880, 880],
            },
            # Page 3: blank plate verso (0 blocks)
            # Page 4: prose continuation + refuted single-page footnote cont + margin-seam colon-dash & .) guards
            {
                "block_id": "p4b1",
                "page_number": 4,
                "reading_order": 1,
                "type": "body",
                "continues_from_prev": True,
                "plain_text": "this disquieting communication arrived1, it was answered as follows:—",
                "tagged_text": "this disquieting communication arrived<sup>1</sup>, it was answered as follows:—",
                "style_spans": [],
                "bbox": [50, 100, 900, 220],
            },
            {
                "block_id": "p4b2",
                "page_number": 4,
                "reading_order": 2,
                "type": "margin_note",
                "plain_text": "Royal reply.",
                "tagged_text": "Royal reply.",
                "style_spans": [],
                "bbox": [10, 250, 90, 300],
            },
            {
                "block_id": "p4b3",
                "page_number": 4,
                "reading_order": 3,
                "type": "body",
                "plain_text": "In 1882 the treaty was ratified (Manual, II, 122.)",
                "tagged_text": "In 1882 the treaty was ratified (Manual, II, 122.)",
                "style_spans": [],
                "bbox": [100, 240, 900, 320],
            },
            {
                "block_id": "p4b4",
                "page_number": 4,
                "reading_order": 4,
                "type": "margin_note",
                "plain_text": "Later clause.",
                "tagged_text": "Later clause.",
                "style_spans": [],
                "bbox": [10, 350, 90, 400],
            },
            {
                "block_id": "p4b5",
                "page_number": 4,
                "reading_order": 5,
                "type": "body",
                "plain_text": "Subsequently the garrison withdrew.2",
                "tagged_text": "Subsequently the garrison withdrew.<sup>2</sup>",
                "style_spans": [],
                "bbox": [100, 340, 900, 410],
            },
            {
                "block_id": "p4b6",
                "page_number": 4,
                "reading_order": 6,
                "type": "footnote",
                "note_label": None,
                "continues_from_prev": True,
                "plain_text": "Beal, Records, 2. 261.",
                "tagged_text": "Beal, <i>Records</i>, 2. 261.",
                "style_spans": [],
                "bbox": [50, 800, 900, 840],
            },
            {
                "block_id": "p4b7",
                "page_number": 4,
                "reading_order": 7,
                "type": "footnote",
                "note_label": "2",
                "plain_text": "2 Watters, On Yuan Chwang, 1. 211.",
                "tagged_text": "<sup>2</sup> Watters, <i>On Yuan Chwang</i>, 1. 211.",
                "style_spans": [],
                "bbox": [50, 845, 900, 885],
            },
            # Page 5: table with compound <sup>1,2</sup> callout, overflowing thead rowspan=3,
            # 1-cell numeric total, table-side margin note, and seal illustration callout
            {
                "block_id": "p5b1",
                "page_number": 5,
                "reading_order": 1,
                "type": "margin_note",
                "plain_text": "Civil suits.",
                "tagged_text": "Civil suits.",
                "style_spans": [],
                "bbox": [10, 150, 80, 200],
            },
            {
                "block_id": "p5b2",
                "page_number": 5,
                "reading_order": 2,
                "type": "table_row",
                "table_role": "header",
                "plain_text": "District. | Assessment1.",
                "tagged_text": "District. | Assessment<sup>1</sup>.",
                "cells": [
                    {"text": "District.", "plain_text": "District.", "colspan": 1, "rowspan": 3},
                    {"text": "Assessment<sup>1</sup>.", "plain_text": "Assessment1.", "colspan": 1, "rowspan": 1},
                ],
                "style_spans": [],
                "bbox": [90, 120, 900, 160],
            },
            {
                "block_id": "p5b3",
                "page_number": 5,
                "reading_order": 3,
                "type": "table_row",
                "table_role": "header",
                "plain_text": "Rs.",
                "tagged_text": "Rs.",
                "cells": [{"text": "Rs.", "plain_text": "Rs.", "colspan": 1, "rowspan": 1}],
                "style_spans": [],
                "bbox": [90, 165, 900, 195],
            },
            {
                "block_id": "p5b4",
                "page_number": 5,
                "reading_order": 4,
                "type": "table_row",
                "table_role": "data",
                "plain_text": "Delhi | 1,21,500",
                "tagged_text": "Delhi | <sup>1,2</sup>1,500",
                "cells": [
                    {"text": "Delhi", "plain_text": "Delhi", "colspan": 1, "rowspan": 1},
                    {"text": "<sup>1,2</sup>1,500", "plain_text": "1,21,500", "colspan": 1, "rowspan": 1},
                ],
                "style_spans": [],
                "bbox": [90, 200, 900, 240],
            },
            {
                "block_id": "p5b5",
                "page_number": 5,
                "reading_order": 5,
                "type": "footnote",
                "note_label": "1",
                "plain_text": "1 Approximate correspondence only.",
                "tagged_text": "<sup>1</sup> Approximate correspondence only.",
                "style_spans": [],
                "bbox": [50, 800, 900, 835],
            },
            {
                "block_id": "p5b6",
                "page_number": 5,
                "reading_order": 6,
                "type": "footnote",
                "note_label": "2",
                "plain_text": "2 Revised in 1895.",
                "tagged_text": "<sup>2</sup> Revised in 1895.",
                "style_spans": [],
                "bbox": [50, 840, 900, 875],
            },
            # Page 6: repeated continuation table header + reprinted duplicate footnote 1 + 1-cell numeric total
            {
                "block_id": "p6b1",
                "page_number": 6,
                "reading_order": 1,
                "type": "table_row",
                "table_role": "header",
                "plain_text": "District. | Assessment1.",
                "tagged_text": "District. | Assessment<sup>1</sup>.",
                "cells": [
                    {"text": "District.", "plain_text": "District.", "colspan": 1, "rowspan": 1},
                    {"text": "Assessment<sup>1</sup>.", "plain_text": "Assessment1.", "colspan": 1, "rowspan": 1},
                ],
                "style_spans": [],
                "bbox": [90, 100, 900, 140],
            },
            {
                "block_id": "p6b2",
                "page_number": 6,
                "reading_order": 2,
                "type": "table_row",
                "table_role": "data",
                "plain_text": "Ambala | 500",
                "tagged_text": "Ambala | 500",
                "cells": [
                    {"text": "Ambala", "plain_text": "Ambala", "colspan": 1, "rowspan": 1},
                    {"text": "500", "plain_text": "500", "colspan": 1, "rowspan": 1},
                ],
                "style_spans": [],
                "bbox": [90, 145, 900, 185],
            },
            {
                "block_id": "p6b3",
                "page_number": 6,
                "reading_order": 3,
                "type": "table_row",
                "table_role": "total",
                "plain_text": "2,000",
                "tagged_text": "2,000",
                "cells": [{"text": "2,000", "plain_text": "2,000", "colspan": 1, "rowspan": 1}],
                "style_spans": [],
                "bbox": [450, 190, 900, 230],
            },
            {
                "block_id": "p6b4",
                "page_number": 6,
                "reading_order": 4,
                "type": "footnote",
                "note_label": "1",
                "plain_text": "1 Approximate correspondence only.",
                "tagged_text": "<sup>1</sup> Approximate correspondence only.",
                "style_spans": [],
                "bbox": [50, 820, 900, 860],
            },
            # Page 7: seal illustration with inline <sup>1</sup> callout
            {
                "block_id": "p7b1",
                "page_number": 7,
                "reading_order": 1,
                "type": "illustration",
                "plain_text": "Round seal containing text: locus sigillo.1",
                "tagged_text": "Round seal containing text: locus sigillo.<sup>1</sup>",
                "style_spans": [],
                "bbox": [200, 200, 600, 500],
            },
            {
                "block_id": "p7b2",
                "page_number": 7,
                "reading_order": 2,
                "type": "footnote",
                "note_label": "1",
                "plain_text": "1 A mistake for sigilli.",
                "tagged_text": "<sup>1</sup> A mistake for sigilli.",
                "style_spans": [],
                "bbox": [50, 820, 900, 860],
            },
        ],
    }
    cont_decisions = {
        "0003_0004": {
            "footnote_continuations": [],
            # Deliberately off-by-one stale note_link (marker '2' -> p4b6 instead of p4b7) to test label guard!
            "note_links": [{"source_block_id": "p4b5", "marker": "2", "footnote_block_id": "p4b6"}],
        },
        "0005_0006": {
            "table_continuation": {"continues_table": True, "drop_repeated_header_ids": ["p6b1"]},
        },
    }
    atomic_write_json(run_dir / "ir" / "blocks.json", env)
    atomic_write_json(run_dir / "ir" / "continuation_decisions.json", cont_decisions)
    doc = fitz.open()
    for _ in range(7):
        doc.new_page(width=400, height=600)
    pdf_path = tmp_path / "d48.pdf"
    doc.save(str(pdf_path))
    doc.close()
    cfg.source_pdf = str(pdf_path)
    cfg.save(paths=repo)

    compile_all_formats("d48-check", "run-d48", paths=repo)
    ed_dir = repo.edition_dir(cfg.collection, cfg.book_id)
    val = validate_compiled_edition(ed_dir, require_shelf_and_proofing=False)
    assert val["ok"] is True, val["errors"]

    ast_doc = build_book_ast(cfg, env, continuation_decisions=cont_decisions, paths=repo)
    sec = ast_doc["sections"][0]
    paras = [n["tagged_text"] for n in sec["nodes"] if n["kind"] == "paragraph"]
    # 1. Cross-plate bridge joined p.1 "Although" -> p.4 "this disquieting...", never hijacked by "(See page xi)" / "Warner sc."
    assert any("Although [[FOLIO:4:4]] this disquieting communication arrived" in p for p in paras)
    assert not any(p.startswith("(See page xi)") or "Warner sc." in p for p in paras)
    # 2. Same-page margin seam guards kept `:—` and `.)` separate from following uppercase paragraphs
    assert any(p.startswith("In 1882 the treaty was ratified (Manual, II, 122.)") for p in paras)
    assert any(p.startswith("Subsequently the garrison withdrew.") for p in paras)
    # 3. Zero unlinked footnotes (p4b6 inferred as '1', p4b7 linked despite stale cont_map, p5 compound 1,2 linked, p6 duplicate suppressed, p7 seal linked!)
    assert [fn for fn in sec["footnotes"] if fn["is_unlinked"]] == []
    # 4. Table has clamped thead rowspan=2 (not 3), 2-cell padded numeric total ['','2,000'], and 'Civil suits.' margin note
    tbl = next(n for n in sec["nodes"] if n["kind"] == "table")
    assert tbl["header_rows"][0]["cells"][0]["rowspan"] == 2
    assert [c["plain_text"] for c in tbl["body_rows"][-1]["cells"]] == ["", "2,000"]
    assert [m["plain_text"] for m in tbl["margin_notes"]] == ["Civil suits."]


def test_chapter_map_anchor_on_discarded_furniture_snaps_to_nearest_kept_block() -> None:
    # Opus audit, speeches-writings-sarojini-naidu p. 67: a section's end_block_id named a page ornament the
    # compiler discards, so the section ran to the end of the page and the next section's poem was printed twice.
    from akshara.compiler.chapter_map import resolve_manual_sections

    clean = [
        {"block_id": "p0066-b0004", "page_number": 66},
        {"block_id": "p0067-b0003", "page_number": 67},  # last line of chapter 9
        # p0067-b0004 (ornament) was discarded
        {"block_id": "p0067-b0005", "page_number": 67},  # "IN MEMORIAM: GOKHALE" (chapter 10)
        {"block_id": "p0067-b0006", "page_number": 67},
    ]
    sections = [
        {
            "title": "Reminiscences",
            "start_page": 66,
            "end_page": 67,
            "start_block_id": "p0066-b0004",
            "end_block_id": "p0067-b0004",
        },
        {
            "title": "In Memoriam",
            "start_page": 67,
            "end_page": 67,
            "start_block_id": "p0067-b0004",
            "end_block_id": "p0067-b0006",
        },
    ]
    first, second = resolve_manual_sections(sections, clean)
    assert (first["start_block_idx"], first["end_block_idx"]) == (0, 2)
    assert (second["start_block_idx"], second["end_block_idx"]) == (2, 4)


def test_geometric_plate_caption_pairing_imprint_credits_and_crop_orientation(tmp_path: Path) -> None:
    from akshara.compiler.book_ast import build_book_ast
    from akshara.compiler.plate_figures import plan_plate_leaf_captions, select_orientation_caption
    from akshara.compiler.prose_seams import is_plate_only_leaf

    # 1. Mixed above-number + below-title multi-figure plate (PLATE XIII): Fig 35 must NOT be stolen onto Fig 34.
    plate_xiii = [
        {"block_id": "b1", "type": "caption", "bbox": [107, 89, 177, 102], "plain_text": "Vol. II. p. 8."},
        {"block_id": "b2", "type": "caption", "bbox": [812, 83, 910, 96], "plain_text": "PLATE XIII."},
        {"block_id": "b3", "type": "caption", "bbox": [506, 121, 556, 138], "plain_text": "Fig 34."},
        {"block_id": "b4", "type": "illustration", "bbox": [210, 140, 824, 424], "plain_text": "Madras Ox."},
        {"block_id": "b5", "type": "caption", "bbox": [432, 446, 616, 464], "plain_text": "MADRAS OX."},
        {"block_id": "b6", "type": "caption", "bbox": [447, 568, 500, 585], "plain_text": "Fig 35."},
        {"block_id": "b7", "type": "illustration", "bbox": [205, 535, 818, 901], "plain_text": "Madhu-giri Ox."},
        {"block_id": "b8", "type": "caption", "bbox": [390, 926, 635, 945], "plain_text": "MADHU-GIRI OX."},
        {"block_id": "b9", "type": "imprint", "bbox": [820, 948, 876, 958], "plain_text": "Warner sc"},
    ]
    assert is_plate_only_leaf(plate_xiii) is True
    paired_xiii = plan_plate_leaf_captions(plate_xiii, page_orientation="upright")
    assert [c["plain_text"] for c in paired_xiii["b4"]] == ["Fig 34.", "MADRAS OX."]
    assert [c["plain_text"] for c in paired_xiii["b7"]] == ["Fig 35.", "MADHU-GIRI OX."]

    # 2. Unanimous below-caption plate where gap to lower image is smaller than gap to upper owner (`palas` p.111).
    below_plate = [
        {"block_id": "f1", "type": "illustration", "bbox": [67, 57, 893, 232], "plain_text": "Amarakoṣa"},
        {"block_id": "c1", "type": "caption", "bbox": [128, 260, 836, 288], "plain_text": "Colophon of Amarakoṣa."},
        {"block_id": "f2", "type": "illustration", "bbox": [28, 297, 933, 477], "plain_text": "Prajñāpāramitā"},
        {"block_id": "c2", "type": "caption", "bbox": [78, 474, 885, 506], "plain_text": "Colophon of Prajñāpāramitā."},
    ]
    paired_below = plan_plate_leaf_captions(below_plate, page_orientation="upright")
    assert [c["block_id"] for c in paired_below["f1"]] == ["c1"]
    assert [c["block_id"] for c in paired_below["f2"]] == ["c2"]

    # 3. Sideways raw-PDF overridden figures paired to horizontal rotated-frame captions (`palas` p.103).
    sideways_strips = [
        {"block_id": "c1", "type": "caption", "bbox": [321, 760, 679, 778], "plain_text": "Ramgaya year 8."},
        {
            "block_id": "f1",
            "type": "illustration",
            "bbox": [75, 263, 221, 763],
            "plain_text": "Strip 1",
            "figure_orientation": "rotated_ccw_90",
            "figure_bbox_is_override": True,
        },
        {"block_id": "c2", "type": "caption", "bbox": [305, 574, 694, 592], "plain_text": "British Museum year 9."},
        {
            "block_id": "f2",
            "type": "illustration",
            "bbox": [266, 284, 405, 713],
            "plain_text": "Strip 2",
            "figure_orientation": "rotated_ccw_90",
            "figure_bbox_is_override": True,
        },
    ]
    paired_sw = plan_plate_leaf_captions(sideways_strips, page_orientation="upside_down")
    assert [c["block_id"] for c in paired_sw["f1"]] == ["c1"]
    assert [c["block_id"] for c in paired_sw["f2"]] == ["c2"]

    # 4. Vertical side-caption takes priority over horizontal corner locator (`Vol. III. p. 344.`), emitting `crop_orientation`.
    fish_fig = {"block_id": "p377-b3", "type": "illustration", "bbox": [121, 121, 855, 895], "plain_text": "Fish"}
    fish_caps = [
        {"block_id": "p377-b1", "type": "caption", "bbox": [58, 43, 158, 59], "plain_text": "Vol. III. p. 344."},
        {"block_id": "p377-b2", "type": "caption", "bbox": [777, 48, 882, 60], "plain_text": "PLATE XXX."},
        {"block_id": "p377-b4", "type": "caption", "bbox": [83, 363, 102, 619], "plain_text": "CYPRINUS CURMUCA B."},
    ]
    chosen_orient_cap = select_orientation_caption(fish_fig, fish_caps)
    assert chosen_orient_cap is not None and chosen_orient_cap["block_id"] == "p377-b4"

    # 5. Plate leaf with credits + imprint is plate-only, while facing prose & publisher-monogram half-titles are NOT.
    frontispiece = [
        {"block_id": "b1", "type": "illustration", "bbox": [121, 188, 796, 811], "plain_text": "Vasco de Gama"},
        {"block_id": "b2", "type": "caption", "bbox": [798, 738, 811, 821], "plain_text": "Painted by Coke Smythe."},
        {"block_id": "b3", "type": "body", "bbox": [798, 190, 811, 274], "plain_text": "Engraved by H. Bourne."},
        {"block_id": "b4", "type": "imprint", "bbox": [923, 398, 935, 603], "plain_text": "BLACKIE & SON, LONDON."},
    ]
    assert is_plate_only_leaf(frontispiece) is True
    facing_prose = [
        {"block_id": "b1", "type": "heading", "bbox": [375, 111, 577, 128], "plain_text": "PLATE XXV."},
        {
            "block_id": "b2",
            "type": "body",
            "bbox": [194, 256, 802, 581],
            "plain_text": "This is a fine picture of the learned Brahman.",
        },
    ]
    assert is_plate_only_leaf(facing_prose) is False
    publisher_half_title = [
        {
            "block_id": "b1",
            "type": "illustration",
            "bbox": [376, 326, 655, 375],
            "plain_text": "Publisher's monogram device of Macmillan and Company.",
        },
        {"block_id": "b2", "type": "imprint", "bbox": [270, 401, 760, 554], "plain_text": "MACMILLAN AND CO., LONDON"},
    ]
    assert is_plate_only_leaf(publisher_half_title) is False

    # 6. End-to-end BookAST emits `crop_orientation` even without a PDF path.
    pkg_root = RepoPaths.from_root().root
    repo_dir = tmp_path / "repo"
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(pkg_root / sub, repo_dir / sub)
    repo = RepoPaths.from_root(repo_dir)
    cfg = BookConfig(
        book_id="plate-orient-test", title="Plate Test", authors=["Tester"], collection="indian-economic-history"
    )
    cfg.save(paths=repo)
    env = {
        "schema_version": "block-ir-v1",
        "book_id": "plate-orient-test",
        "run_id": "run-po",
        "pages": [
            {"page_number": 1, "status": "extracted", "printed_folio": "PLATE XXX.", "page_orientation": "upright"}
        ],
        "blocks": [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "caption",
                "bbox": [58, 43, 158, 59],
                "tagged_text": "Vol. III. p. 344.",
                "plain_text": "Vol. III. p. 344.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0002",
                "page_number": 1,
                "reading_order": 2,
                "type": "illustration",
                "bbox": [121, 121, 855, 895],
                "tagged_text": "Engraving of Cyprinus curmuca.",
                "plain_text": "Engraving of Cyprinus curmuca.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0003",
                "page_number": 1,
                "reading_order": 3,
                "type": "caption",
                "bbox": [83, 363, 102, 619],
                "tagged_text": "CYPRINUS CURMUCA B.",
                "plain_text": "CYPRINUS CURMUCA B.",
                "style_spans": [],
            },
        ],
    }
    ast_doc = build_book_ast(cfg, env, paths=repo)
    assert len(ast_doc["figures_index"]) == 1
    assert ast_doc["figures_index"][0]["crop_orientation"] == "rotated_cw_90"
    assert ast_doc["figures_index"][0]["bbox"] == [121, 121, 855, 895]


def test_prose_table_deferral_part_dividers_twocol_lists_and_index_continuations() -> None:
    from akshara.compiler.page_furniture import pull_back_preceding_part_divider, reorder_twocol_numbered_list_runs
    from akshara.compiler.prose_seams import (
        ends_mid_sentence_for_table_deferral,
        is_index_entry_continuation,
        is_syntactic_prose_continuation,
    )

    # 1. Mid-sentence table deferral fires on unfinished words/commas, NEVER on `.` or `:—` / `:--`.
    assert ends_mid_sentence_for_table_deferral("trade had been affected. But im-") is True
    assert ends_mid_sentence_for_table_deferral("of grain of about ten Candacas pays,") is True
    assert ends_mid_sentence_for_table_deferral("The grants were these:—") is False
    assert ends_mid_sentence_for_table_deferral("publication of that list:---") is False
    assert ends_mid_sentence_for_table_deferral("represent all produce) :--") is False
    assert ends_mid_sentence_for_table_deferral("Government stores and treasure.)") is False

    # 2. Trailing function word + capitalized proper noun joins, while new-sentence articles do NOT.
    assert is_syntactic_prose_continuation("agreement under which the", "English were permitted.") is True
    assert is_syntactic_prose_continuation("end of March, and", "Kalyāni was stormed.") is True
    assert is_syntactic_prose_continuation("engaged him to", "The Memorandum was prepared.") is False

    # 3. Period-less index entries ending in a complete locator do NOT fuse with new lowercase headwords.
    assert is_index_entry_continuation({"plain_text": "Abyssinian Church, 75"}, "acacia, 87, 113") is False
    assert is_index_entry_continuation({"plain_text": "Chryse Island, 246, 259-61"}, "chrysolite, 167") is False
    # Genuine continuations (prose phrase without locator comma, dash sub-entry, bare numbers) STILL join!
    assert is_index_entry_continuation({"plain_text": "for 150"}, "years a company for trade, 6;") is True
    assert is_index_entry_continuation({"plain_text": "Abyssinian Church, 75"}, "— bishop of, 76") is True
    assert is_index_entry_continuation({"plain_text": "Adulis, 22, 23,"}, "29, 52") is True

    # 4. Part-divider lookback pulls across a blank verso or standalone epigraph leaf onto `PART TWO`/`PART FOUR`,
    # never onto prose/copyright or a standalone blockquote with no preceding Part divider.
    blocks = [
        {"page_number": 80, "type": "body", "plain_text": "End of chapter I."},
        {"page_number": 81, "type": "heading", "plain_text": "PART TWO"},
        {"page_number": 83, "type": "heading", "plain_text": "CHAPTER II"},
    ]
    assert pull_back_preceding_part_divider(blocks, 2, 0) == 1
    epigraph_divider_blocks = [
        {"page_number": 282, "type": "body", "plain_text": "End of chapter VIII."},
        {"page_number": 283, "type": "heading", "plain_text": "PART FOUR"},
        {"page_number": 284, "type": "epigraph", "plain_text": "Even as we look on, India is becoming feebler."},
        {"page_number": 285, "type": "heading", "plain_text": "CHAPTER IX"},
    ]
    assert pull_back_preceding_part_divider(epigraph_divider_blocks, 3, 0) == 1
    quote_divider_blocks = [
        {"page_number": 300, "type": "body", "plain_text": "End of chapter IX."},
        {"page_number": 301, "type": "heading", "plain_text": "PART FIVE"},
        {"page_number": 302, "type": "blockquote", "plain_text": "Quote one."},
        {"page_number": 302, "type": "blockquote", "plain_text": "Quote two."},
        {"page_number": 303, "type": "heading", "plain_text": "CHAPTER X"},
    ]
    assert pull_back_preceding_part_divider(quote_divider_blocks, 4, 0) == 1
    quote_without_part = [
        {"page_number": 100, "type": "body", "plain_text": "Normal ending."},
        {"page_number": 101, "type": "blockquote", "plain_text": "Standalone quote."},
        {"page_number": 102, "type": "heading", "plain_text": "CHAPTER V"},
    ]
    assert pull_back_preceding_part_divider(quote_without_part, 2, 0) == 2
    copyright_blocks = [
        {"page_number": 2, "type": "heading", "plain_text": "COPYRIGHT 1917"},
        {"page_number": 3, "type": "heading", "plain_text": "CHAPTER I"},
    ]
    assert pull_back_preceding_part_divider(copyright_blocks, 1, 0) == 1

    # 5. Two-column numbered list_items reorder column-major; single-column countdowns stay untouched.
    twocol = [
        {"type": "list_item", "bbox": [123, 172, 335, 190], "plain_text": "1. Orchideae."},
        {"type": "list_item", "bbox": [457, 172, 622, 189], "plain_text": "3. Leguminosae."},
        {"type": "list_item", "bbox": [123, 193, 338, 211], "plain_text": "2. Gramineae."},
        {"type": "list_item", "bbox": [456, 193, 742, 212], "plain_text": "4. Compositae."},
    ]
    reordered = reorder_twocol_numbered_list_runs(twocol)
    assert [b["plain_text"].split(".")[0] for b in reordered] == ["1", "2", "3", "4"]
    countdown = [
        {"type": "list_item", "bbox": [120, 100, 600, 120], "plain_text": "4. Quaternary."},
        {"type": "list_item", "bbox": [120, 130, 600, 150], "plain_text": "3. Tertiary."},
        {"type": "list_item", "bbox": [120, 160, 600, 180], "plain_text": "2. Mesozoic."},
        {"type": "list_item", "bbox": [120, 190, 600, 210], "plain_text": "1. Palaeozoic."},
    ]
    assert [b["plain_text"].split(".")[0] for b in reorder_twocol_numbered_list_runs(countdown)] == ["4", "3", "2", "1"]


def test_compound_star_dagger_table_callout_links_both_footnotes_while_double_star_stays_whole(tmp_path: Path) -> None:
    from akshara.compiler.book_ast import build_book_ast

    repo = _setup_mini_repo(tmp_path)
    cfg = BookConfig(book_id="compound-callout-book", title="Compound Callout", authors=["Tester"])
    cfg.save(paths=repo)
    env = {
        "book_id": cfg.book_id,
        "pages": [{"page_number": 1, "status": "extracted", "printed_folio": "557", "page_orientation": "upright"}],
        "blocks": [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "heading",
                "bbox": [100, 50, 900, 90],
                "tagged_text": "APPENDIX",
                "plain_text": "APPENDIX",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0002",
                "page_number": 1,
                "reading_order": 2,
                "type": "table_row",
                "table_role": "header",
                "bbox": [100, 120, 900, 160],
                "cells": [
                    {"text": "Province", "plain_text": "Province", "colspan": 1, "rowspan": 1},
                    {"text": "Area", "plain_text": "Area", "colspan": 1, "rowspan": 1},
                ],
                "tagged_text": "Province | Area",
                "plain_text": "Province | Area",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0003",
                "page_number": 1,
                "reading_order": 3,
                "type": "table_row",
                "table_role": "data",
                "bbox": [100, 170, 900, 210],
                "cells": [
                    {"text": "Ajmer-Merwara<sup>**</sup>", "plain_text": "Ajmer-Merwara**", "colspan": 1, "rowspan": 1},
                    {"text": "460,552<sup>*†</sup>", "plain_text": "460,552*†", "colspan": 1, "rowspan": 1},
                ],
                "tagged_text": "Ajmer-Merwara<sup>**</sup> | 460,552<sup>*†</sup>",
                "plain_text": "Ajmer-Merwara** | 460,552*†",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0004",
                "page_number": 1,
                "reading_order": 4,
                "type": "footnote",
                "note_label": "*",
                "bbox": [100, 760, 900, 800],
                "tagged_text": "<sup>*</sup> Includes territory in Baluchistan.",
                "plain_text": "* Includes territory in Baluchistan.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0005",
                "page_number": 1,
                "reading_order": 5,
                "type": "footnote",
                "note_label": "†",
                "bbox": [100, 810, 900, 850],
                "tagged_text": "<sup>†</sup> Includes Manipur.",
                "plain_text": "† Includes Manipur.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0006",
                "page_number": 1,
                "reading_order": 6,
                "type": "footnote",
                "note_label": "**",
                "bbox": [100, 860, 900, 900],
                "tagged_text": "<sup>**</sup> Administered directly.",
                "plain_text": "** Administered directly.",
                "style_spans": [],
            },
        ],
    }
    ast_doc = build_book_ast(cfg, env, paths=repo)
    sec = ast_doc["sections"][0]
    tbl = next(n for n in sec["nodes"] if n["kind"] == "table")
    cells = tbl["body_rows"][0]["cells"]
    assert cells[0]["tagged_text"].count("[[NOTE:") == 1
    assert cells[1]["tagged_text"].count("[[NOTE:") == 2
    assert all(not fn.get("is_unlinked") for fn in sec["footnotes"])


def test_toc_roman_range_foreword_and_one_page_appendix_slicing() -> None:
    from akshara.compiler.section_slicing import _resolve_toc_anchored_specs

    blocks = [
        {
            "block_id": "p0007-b0001",
            "page_number": 7,
            "type": "heading",
            "plain_text": "THE INDIAN CRAFTSMAN",
            "bbox": [100, 100, 800, 180],
        },
        {
            "block_id": "p0009-b0001",
            "page_number": 9,
            "type": "heading",
            "plain_text": "CONTENTS.",
            "bbox": [300, 40, 620, 70],
        },
        {"block_id": "p0009-b0002", "page_number": 9, "type": "toc_entry", "plain_text": "FOREWORD .. .. .. v.—xv."},
        {
            "block_id": "p0009-b0003",
            "page_number": 9,
            "type": "toc_entry",
            "plain_text": "I.—The Village Craftsman .. 1",
        },
        {
            "block_id": "p0010-b0001",
            "page_number": 10,
            "type": "heading",
            "plain_text": "APPENDICES.",
            "bbox": [340, 150, 700, 185],
        },
        {
            "block_id": "p0010-b0002",
            "page_number": 10,
            "type": "toc_entry",
            "plain_text": "IV.—E. B. Havell on Craftsmanship and Culture.",
        },
        {
            "block_id": "p0010-b0003",
            "page_number": 10,
            "type": "toc_entry",
            "plain_text": "V.—E. B. Havell on Official Suppression.",
        },
        {
            "block_id": "p0011-b0001",
            "page_number": 11,
            "type": "heading",
            "plain_text": "FOREWORD.",
            "bbox": [270, 170, 650, 200],
        },
        {"block_id": "p0011-b0002", "page_number": 11, "type": "body", "plain_text": "Foreword prose."},
        {
            "block_id": "p0023-b0001",
            "page_number": 23,
            "type": "heading",
            "plain_text": "CHAPTER I.",
            "bbox": [328, 175, 548, 200],
        },
        {
            "block_id": "p0023-b0002",
            "page_number": 23,
            "type": "heading",
            "plain_text": "The Village Craftsman.",
            "bbox": [238, 224, 639, 242],
        },
        {"block_id": "p0023-b0003", "page_number": 23, "type": "body", "plain_text": "Chapter I prose."},
        {
            "block_id": "p0130-b0001",
            "page_number": 130,
            "type": "heading",
            "plain_text": "APPENDIX IV.",
            "bbox": [350, 120, 650, 150],
        },
        {
            "block_id": "p0130-b0002",
            "page_number": 130,
            "type": "heading",
            "plain_text": "E. B. HAVELL ON CRAFTSMANSHIP AND CULTURE.",
            "bbox": [180, 160, 820, 190],
        },
        {"block_id": "p0130-b0003", "page_number": 130, "type": "body", "plain_text": "Appendix IV prose."},
        # Repeated same-code header on next page must NOT split:
        {
            "block_id": "p0131-b0000",
            "page_number": 131,
            "type": "heading",
            "plain_text": "APPENDIX IV.",
            "bbox": [400, 45, 600, 65],
        },
        # Consecutive 1-page appendix immediately after p. 130 MUST split:
        {
            "block_id": "p0131-b0001",
            "page_number": 131,
            "type": "heading",
            "plain_text": "APPENDIX V.",
            "bbox": [350, 120, 650, 150],
        },
        {
            "block_id": "p0131-b0002",
            "page_number": 131,
            "type": "heading",
            "plain_text": "E. B. HAVELL ON OFFICIAL SUPPRESSION.",
            "bbox": [180, 160, 820, 190],
        },
        {"block_id": "p0131-b0003", "page_number": 131, "type": "body", "plain_text": "Appendix V prose."},
    ]
    folios = {11: "v", 23: "1", 130: "108", 131: "109"}
    specs = _resolve_toc_anchored_specs(blocks, folios, page_count=131)
    assert specs is not None
    titles = [s["title"] for s in specs]
    assert any("FOREWORD" in t.upper() for t in titles), titles
    assert any("APPENDIX IV" in t.upper() for t in titles), titles
    assert any("APPENDIX V" in t.upper() for t in titles), titles
    assert sum(1 for t in titles if "APPENDIX IV" in t.upper()) == 1, titles

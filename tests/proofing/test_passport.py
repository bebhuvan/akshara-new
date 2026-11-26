"""`akshara passport`: 1-page visual Book Passport HTML generator tests."""

from __future__ import annotations

import json
from pathlib import Path

import pymupdf
import pytest

from akshara.cli import main as cli_main
from akshara.core.paths import RepoPaths
from akshara.proofing.passport import build_book_passport, compute_passport_verdict

BOOK = "demo-passport"


def _real_blocks() -> list[dict[str, object]]:
    return [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "heading",
            "bbox": [120, 80, 880, 140],
            "tagged_text": "CHAPTER I. <sc>Introduction</sc>",
            "plain_text": "CHAPTER I. Introduction",
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 2,
            "type": "body",
            "bbox": [100, 160, 900, 340],
            "tagged_text": "See the <i>Sastri</i> chronicle<sup>1</sup> for <unclear>1842</unclear>.",
            "plain_text": "See the Sastri chronicle1 for 1842.",
        },
        {
            "block_id": "p0001-b0003",
            "page_number": 1,
            "reading_order": 3,
            "type": "footnote",
            "bbox": [100, 820, 900, 910],
            "tagged_text": "<sup>1</sup> Calcutta Gazette, p. 4.",
            "plain_text": "1 Calcutta Gazette, p. 4.",
        },
        {
            "block_id": "p0002-b0001",
            "page_number": 2,
            "reading_order": 1,
            "type": "table_row",
            "bbox": [80, 220, 920, 290],
            "tagged_text": "Total | 1042 | 18",
            "plain_text": "Total | 1042 | 18",
            "cells": [
                {"tagged_text": "Total", "text": "Total"},
                {"tagged_text": "<b>1042</b>", "text": "1042"},
                {"tagged_text": "18", "text": "18"},
            ],
        },
        {
            "block_id": "p0002-b0002",
            "page_number": 2,
            "reading_order": 2,
            "type": "body",
            "bbox": [90, 320, 910, 440],
            "tagged_text": "Row verification note <script>alert(1)</script>.",
            "plain_text": "Row verification note <script>alert(1)</script>.",
        },
        {
            "block_id": "p0003-b0001",
            "page_number": 3,
            "reading_order": 1,
            "type": "body",
            "bbox": [100, 200, 880, 360],
            "tagged_text": "Rotated leaf body text.",
            "plain_text": "Rotated leaf body text.",
        },
        {
            "block_id": "p0003-b0002",
            "page_number": 3,
            "reading_order": 2,
            "type": "body",
            "bbox": [100, 400, 880, 520],
            "tagged_text": "Rare glyph α check.",
            "plain_text": "Rare glyph α check.",
        },
    ]


def _synthetic_repo(
    root: Path,
    *,
    title: str = "Demo Survey <script>alert(1)</script>",
    edition_tier: str = "community",
    recommended_gate: str = "community",
    rubric_total: float = 86.4,
    review_items: list[dict[str, object]] | None = None,
    page_3_prerot: str | None = None,
    fail_closed: int = 0,
) -> RepoPaths:
    bdir = root / "books" / BOOK
    bdir.mkdir(parents=True)
    (bdir / "book.toml").write_text(
        f'[book]\nbook_id = "{BOOK}"\ntitle = {json.dumps(title)}\nauthors = ["A. Scholar"]\n'
        f'publication_year = 1920\ncollection = "general-heritage"\nactive_run_id = "r1"\n',
        encoding="utf-8",
    )
    (bdir / "chapter_map.json").write_text(
        json.dumps(
            {
                "sections": [
                    {"kind": "frontmatter", "title": "Preface", "start_page": 1, "end_page": 1},
                    {"kind": "chapter", "title": "Chapter I", "start_page": 2, "end_page": 3},
                ]
            }
        ),
        encoding="utf-8",
    )

    (root / "sources").mkdir()
    doc = pymupdf.open()
    for pno in range(1, 4):
        page = doc.new_page(width=400, height=600)
        page.insert_text((50, 100), f"Scan page {pno}")
    doc.save(root / "sources" / f"{BOOK}.originals.pdf")
    doc.close()

    run_dir = root / "workspace" / "runs" / BOOK / "r1"
    (run_dir / "ir").mkdir(parents=True)
    p3_rec: dict[str, object] = {
        "page_number": 3,
        "status": "extracted",
        "printed_folio": "3",
        "page_orientation": "upright",
    }
    if page_3_prerot:
        p3_rec["pre_rotation_applied"] = page_3_prerot
    ir = {
        "book_id": BOOK,
        "run_id": "r1",
        "page_count": 3,
        "pages": [
            {"page_number": 1, "status": "extracted", "printed_folio": "1", "page_orientation": "upright"},
            {"page_number": 2, "status": "extracted", "printed_folio": "2", "page_orientation": "upright"},
            p3_rec,
        ],
        "blocks": _real_blocks(),
    }
    (run_dir / "ir" / "blocks.json").write_text(json.dumps(ir), encoding="utf-8")

    (run_dir / "run_summary.json").write_text(
        json.dumps(
            {
                "models_by_page_count": {"gemini-3.8-flash": 3},
                "total_spent_usd": 0.42,
                "page_status_counts": {"extracted": 3 - fail_closed, "blank_preflight": 0, "fail_closed": fail_closed},
                "rotated_sideways_pages": [3] if page_3_prerot else [],
            }
        ),
        encoding="utf-8",
    )
    (run_dir / "cost_ledger.json").write_text(
        json.dumps(
            {
                "version": "cost-ledger-v2",
                "total_spent_usd": 0.42,
                "entries": [
                    {
                        "stage": "primary",
                        "model": "gemini-3.8-flash",
                        "input_tokens": 10000,
                        "cached_input_tokens": 7500,
                        "output_tokens": 2000,
                        "thoughts_tokens": 500,
                        "cost_usd": 0.42,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    items = (
        review_items
        if review_items is not None
        else [
            {
                "page_number": 2,
                "severity": "critical",
                "category": "suspected_text_omission",
                "message": "Critical omission <script>alert(1)</script>",
                "block_id": "p0002-b0002",
            },
            {
                "page_number": 2,
                "severity": "review",
                "category": "table_total_mismatch",
                "message": "Sum mismatch in colonial unit column",
                "block_id": "p0002-b0001",
            },
            {
                "page_number": 1,
                "severity": "review",
                "category": "footnote_marker_mismatch",
                "message": "Footnote marker mismatch",
                "block_id": "p0001-b0003",
            },
            {
                "page_number": 1,
                "severity": "review",
                "category": "orthographic_diacritic_drift",
                "message": "Sastri vs Sāstrī",
                "block_id": "p0001-b0002",
            },
            {
                "page_number": 3,
                "severity": "review",
                "category": "unclear_ink_span",
                "message": "Unclear ink on rotated leaf",
                "block_id": "p0003-b0001",
            },
            {
                "page_number": 1,
                "severity": "informational",
                "category": "column_reading_order_zigzag",
                "message": "Column zigzag",
                "block_id": "p0001-b0001",
            },
            {
                "page_number": 3,
                "severity": "informational",
                "category": "rare_character",
                "message": "Rare char alpha",
                "block_id": "p0003-b0002",
            },
        ]
    )

    ed = root / "library" / "general-heritage" / BOOK
    (ed / "datasets").mkdir(parents=True)
    ast_doc = {
        "version": "book-ast-v1",
        "book_id": BOOK,
        "run_id": "r1",
        "collection": "general-heritage",
        "edition_tier": edition_tier,
        "metadata": {"title": title, "authors": ["A. Scholar"], "publication_year": 1920, "page_count": 3},
        "sections": [
            {
                "section_id": "sec-01",
                "kind": "frontmatter",
                "title": "Preface",
                "start_page": 1,
                "end_page": 1,
                "printed_start_folio": "1",
                "printed_end_folio": "1",
                "nodes": [{"type": "paragraph", "text": "ok"}],
                "footnotes": [
                    {
                        "note_id": "fn-1",
                        "label": "1",
                        "page_number": 1,
                        "end_page": 2,
                        "source_block_ids": ["p0001-b0003", "p0002-b0003"],
                        "continues_to_next": True,
                    }
                ],
            },
            {
                "section_id": "sec-02",
                "kind": "chapter",
                "title": "Chapter I <script>x</script>",
                "start_page": 2,
                "end_page": 3,
                "printed_start_folio": "2",
                "printed_end_folio": "3",
                "nodes": [{"type": "paragraph", "text": "ok"}],
                "footnotes": [],
            },
        ],
        "tables_index": [{"table_id": "tbl-1"}, {"table_id": "tbl-2"}],
        "figures_index": [],
        "quality_summary": {
            "readiness": {
                "eligible_tier": edition_tier,
                "critical_blockers": sum(1 for x in items if x["severity"] == "critical"),
                "open_hotspots": sum(1 for x in items if x["severity"] in {"critical", "review"}),
                "extracted_page_count": 3,
                "reread_page_count": 2,
                "human_verified_page_count": 1,
                "stale_proof_page_count": 0,
            },
            "validation_summary": {
                "critical": sum(1 for x in items if x["severity"] == "critical"),
                "review": sum(1 for x in items if x["severity"] == "review"),
                "informational": sum(1 for x in items if x["severity"] == "informational"),
                "total": len(items),
            },
            "review_items": items,
        },
    }
    (ed / "book_ast.json").write_text(json.dumps(ast_doc), encoding="utf-8")
    (ed / "rubric_score.json").write_text(
        json.dumps(
            {
                "total_score": rubric_total,
                "max_score": 100.0,
                "recommended_gate": recommended_gate,
                "pillars": {
                    "structural_completeness": {"score": 25.0, "max": 25.0, "deductions": []},
                    "apparatus_fidelity": {"score": 20.0, "max": 25.0, "deductions": []},
                    "tabular_accuracy": {"score": 21.4, "max": 25.0, "deductions": []},
                    "orthographic_fidelity": {"score": 20.0, "max": 25.0, "deductions": []},
                },
            }
        ),
        encoding="utf-8",
    )
    (ed / "datasets" / "tables_manifest.json").write_text(
        json.dumps(
            {
                "table_count": 3,
                "tables": [
                    {"table_id": "tbl-1", "arithmetic_status": "verified_total"},
                    {"table_id": "tbl-2", "arithmetic_status": "flagged_for_review"},
                    {"table_id": "tbl-3", "arithmetic_status": "compositor_variant"},
                ],
            }
        ),
        encoding="utf-8",
    )
    return RepoPaths.from_root(root)


def test_passport_cli_renders_top5_hotspots_telemetry_and_strict_csp(tmp_path: Path) -> None:
    _synthetic_repo(tmp_path)
    assert cli_main(["--root", str(tmp_path), "passport", BOOK]) == 0
    out_file = tmp_path / "workspace" / "builds" / "passports" / f"{BOOK}.html"
    assert out_file.is_file()
    html_text = out_file.read_text(encoding="utf-8")

    # Strict no-script CSP and zero active scripts/external URLs
    assert (
        '<meta http-equiv="Content-Security-Policy" '
        "content=\"default-src 'none'; img-src data:; style-src 'unsafe-inline'\">"
    ) in html_text
    assert "<script" not in html_text
    assert "http://" not in html_text and "https://" not in html_text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_text

    # Top-5 hotspots ranked and lower 2 omitted
    for present in ("p0002-b0002", "p0002-b0001", "p0001-b0003", "p0001-b0002", "p0003-b0001"):
        assert present in html_text
    assert "p0001-b0001" not in html_text
    assert "p0003-b0002" not in html_text
    assert html_text.index("p0002-b0002") < html_text.index("p0002-b0001") < html_text.index("p0001-b0003")

    # Embedded JPEG crops for all 5 hotspots
    assert html_text.count("data:image/jpeg;base64,") == 5

    # Telemetry, Table Parity, Footnotes, and TOC bands
    assert "gemini-3.8-flash" in html_text
    assert "$0.42" in html_text
    assert "75.0%" in html_text
    assert "verified" in html_text.lower()
    assert "flagged" in html_text.lower()
    assert "Preface" in html_text


def test_passport_verdict_badges_ship_hold_quarantine() -> None:
    ship_ast = {"edition_tier": "machine_checked", "quality_summary": {"review_items": [{"severity": "informational"}]}}
    ship_rub = {"total_score": 100.0, "recommended_gate": "machine_checked"}
    assert compute_passport_verdict(ship_ast, ship_rub)[0] == "SHIP"

    hold_ast = {"edition_tier": "community", "quality_summary": {"review_items": [{"severity": "review"}]}}
    hold_rub = {"total_score": 92.0, "recommended_gate": "community"}
    assert compute_passport_verdict(hold_ast, hold_rub)[0] == "HOLD"

    hold_tbl_ast = {"edition_tier": "machine_checked", "quality_summary": {"review_items": []}}
    hold_tbl_doc = {"tables": [{"arithmetic_status": "flagged_for_review"}]}
    assert compute_passport_verdict(hold_tbl_ast, {"total_score": 96.0}, tables_doc=hold_tbl_doc)[0] == "HOLD"

    quar_ast = {"edition_tier": "blocked_draft", "quality_summary": {"review_items": [{"severity": "critical"}]}}
    assert compute_passport_verdict(quar_ast, {"total_score": 65.0, "recommended_gate": "blocked_draft"})[0] == (
        "QUARANTINE_FOR_LOOP_2"
    )
    assert (
        compute_passport_verdict(ship_ast, ship_rub, run_summary={"page_status_counts": {"fail_closed": 1}})[0]
        == "QUARANTINE_FOR_LOOP_2"
    )


def test_passport_refuses_to_write_into_library(tmp_path: Path) -> None:
    paths = _synthetic_repo(tmp_path)
    with pytest.raises(ValueError, match="library"):
        build_book_passport(BOOK, out_path=tmp_path / "library" / "passport.html", paths=paths)


def test_passport_missing_pdf_and_optional_files_fallback(tmp_path: Path) -> None:
    paths = _synthetic_repo(
        tmp_path,
        edition_tier="machine_checked",
        recommended_gate="machine_checked",
        rubric_total=100.0,
        review_items=[],
    )
    (tmp_path / "sources" / f"{BOOK}.originals.pdf").unlink()
    (tmp_path / "books" / BOOK / "chapter_map.json").unlink()
    ed = tmp_path / "library" / "general-heritage" / BOOK
    (ed / "rubric_score.json").unlink()
    (ed / "datasets" / "tables_manifest.json").unlink()

    out = tmp_path / "custom_passport.html"
    info = build_book_passport(BOOK, out_path=out, paths=paths)
    assert info["verdict"] == "SHIP"
    assert info["source_pdf_present"] is False
    assert info["crops_embedded"] == 0

    # Also test missing PDF with hotspots -> shows "Scan not found"
    paths2 = _synthetic_repo(tmp_path / "b2")
    (tmp_path / "b2" / "sources" / f"{BOOK}.originals.pdf").unlink()
    out2 = tmp_path / "b2_passport.html"
    info2 = build_book_passport(BOOK, out_path=out2, paths=paths2)
    assert info2["source_pdf_present"] is False
    assert info2["crops_embedded"] == 0
    html2 = out2.read_text(encoding="utf-8")
    assert "Scan not found" in html2
    assert "data:image/jpeg;base64," not in html2


def test_passport_prerotated_page_crop(tmp_path: Path) -> None:
    paths = _synthetic_repo(
        tmp_path,
        page_3_prerot="rotated_ccw_90",
        review_items=[
            {
                "page_number": 3,
                "severity": "review",
                "category": "unclear_ink_span",
                "message": "Unclear ink on rotated leaf",
                "block_id": "p0003-b0001",
            }
        ],
    )
    out = tmp_path / "rot_passport.html"
    info = build_book_passport(BOOK, out_path=out, paths=paths)
    assert info["crops_embedded"] == 1
    assert "data:image/jpeg;base64," in out.read_text(encoding="utf-8")

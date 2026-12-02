"""Validation tests for synthetic PDF complexity triage and 100-point rubric scoring."""

from __future__ import annotations

from pathlib import Path

import pymupdf as fitz

from akshara.rubric import profile_pdf_and_select_canary, score_edition_rubric
from tests.conftest import setup_mini_repo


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

    repo = setup_mini_repo(tmp_path / "cli_repo")
    assert cli_main(["--root", str(repo.root), "init-book", "cli-test", "--title", "CLI Test", "--year", "1895"]) == 0
    assert cli_main(["--root", str(repo.root), "triage-pdf", str(pdf_path), "--canary-pages", "2"]) == 0

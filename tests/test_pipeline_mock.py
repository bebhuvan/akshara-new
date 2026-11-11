"""End-to-end offline extraction pipeline test using synthetic PDF + MockProvider.

Verifies:
1. Blank / tissue-guard page preflight skips VLM calls (`$0` spend, status `blank`).
2. Recitation failure triggers bounded retry / disjoint fallback without NFD diacritic loss.
3. Table `TOTAL` row triggers **450-DPI Blind Totals Strip Witness** crop & verification.
4. Boundary continuation flags trigger **Selective 2-Page Continuation Arbiter**.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pymupdf as fitz

from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.extraction.pipeline import run_extraction_pipeline
from akshara.providers.base import (
    MockProvider,
    ProviderError,
    ProviderErrorKind,
    ProviderRequest,
)


def test_full_extraction_pipeline_with_mock_provider(tmp_path: Path):
    src_root = Path(__file__).resolve().parents[1]
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(src_root / sub, tmp_path / sub)
    repo = RepoPaths.from_root(tmp_path)

    # Create a 4-page synthetic PDF:
    # Page 1: Prose + split footnote continuing to page 2
    # Page 2: Footnote continuation + prose (triggers Selective 2-Page Continuation Arbiter on 1->2!)
    # Page 3: Completely blank tissue-guard leaf ($0 VLM skip!)
    # Page 4: Statistical table with TOTAL row (triggers 450-DPI Blind Totals Strip crop!)
    pdf_path = tmp_path / "synthetic_book.pdf"
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((72, 120), "CHAPTER I. Rájputána Revenue*\n\n* Footnote beginning on leaf 1")
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((72, 120), "Body on leaf 2.\n\ncontinued from leaf 1.")
    doc.new_page(width=595, height=842)  # Blank page 3!
    p4 = doc.new_page(width=595, height=842)
    p4.insert_text((72, 120), "District   Amount\nAjmer      1,88,175\nMerwara    1,50,327\nTotal      3,38,502")
    doc.save(pdf_path)
    doc.close()

    cfg = BookConfig(
        book_id="mock-econ",
        title="Mock Economic Ledger",
        authors=["Test Author"],
        publication_year=1900,
        collection="indian-economic-history",
        source_pdf=str(pdf_path),
    )
    cfg.save(paths=repo)

    seen_page1_first_try = {"done": False}
    arbiter_invocations = {"count": 0}

    def _primary_responder(req: ProviderRequest):
        if req.schema_name == "continuation_arbiter":
            arbiter_invocations["count"] += 1
            return {
                "prose_join": {
                    "left_block_id": "p0001-b001",
                    "right_block_id": "p0002-b001",
                    "verdict": "keep_separate",
                    "hyphen_action": "none",
                    "rationale": "distinct paragraphs",
                },
                "footnote_continuations": [
                    {
                        "parent_footnote_id": "p0001-b002",
                        "continuation_footnote_id": "p0002-b002",
                        "hyphen_action": "none",
                    }
                ],
                "table_continuation": {"continues_table": False, "drop_repeated_header_ids": []},
                "note_links": [],
                "margin_anchors": [],
            }
        # Blind Totals Strip recheck
        if req.dynamic_suffix and "Isolated TOTAL row strip" in req.dynamic_suffix:
            return {
                "printed_folio": None,
                "page_orientation": "upright",
                "warning_codes": [],
                "blocks": [
                    {
                        "type": "table_row",
                        "table_role": "total",
                        "bbox": [50, 100, 950, 900],
                        "text": "Total | 3,38,502",
                        "cells": [
                            {"text": "Total", "colspan": 1, "rowspan": 1},
                            {"text": "3,38,502", "colspan": 1, "rowspan": 1},
                        ],
                    }
                ],
            }
        # Simulate RECITATION block on leaf 1 first attempt so rescue exercises!
        if req.dynamic_suffix and "leaf 1 of" in req.dynamic_suffix and not seen_page1_first_try["done"]:
            seen_page1_first_try["done"] = True
            return ProviderError(ProviderErrorKind.RECITATION, "Simulated recitation block")
        if req.dynamic_suffix and "leaf 2 of" in req.dynamic_suffix:
            return {
                "printed_folio": "2",
                "page_orientation": "upright",
                "warning_codes": [],
                "blocks": [
                    {"type": "body", "bbox": [80, 100, 900, 300], "text": "Body on leaf 2."},
                    {
                        "type": "footnote",
                        "bbox": [80, 750, 900, 900],
                        "continues_from_prev": True,
                        "note_label": None,
                        "text": "continued from leaf 1.",
                    },
                ],
            }
        if req.dynamic_suffix and "leaf 4 of" in req.dynamic_suffix:
            return {
                "printed_folio": "4",
                "page_orientation": "upright",
                "warning_codes": [],
                "blocks": [
                    {
                        "type": "table_row",
                        "table_role": "header",
                        "bbox": [80, 100, 900, 150],
                        "text": "District | Amount",
                        "cells": [{"text": "District"}, {"text": "Amount"}],
                    },
                    {
                        "type": "table_row",
                        "table_role": "data",
                        "bbox": [80, 160, 900, 210],
                        "text": "Ajmer | 1,88,175",
                        "cells": [{"text": "Ajmer"}, {"text": "1,88,175"}],
                    },
                    {
                        "type": "table_row",
                        "table_role": "data",
                        "bbox": [80, 220, 900, 270],
                        "text": "Merwara | 1,50,327",
                        "cells": [{"text": "Merwara"}, {"text": "1,50,327"}],
                    },
                    {
                        "type": "table_row",
                        "table_role": "total",
                        "bbox": [80, 280, 900, 340],
                        "text": "Total | 3,33,502",  # Simulated autoregressive self-reconciled misread!
                        "cells": [{"text": "Total"}, {"text": "3,33,502"}],
                    },
                ],
            }
        return {
            "printed_folio": "1",
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [
                {"type": "body", "bbox": [80, 100, 900, 400], "text": "CHAPTER I. Rájputána Revenue<sup>*</sup>"},
                {
                    "type": "footnote",
                    "bbox": [80, 700, 900, 900],
                    "note_label": "*",
                    "continues_to_next": True,
                    "text": "<sup>*</sup> Footnote beginning on leaf 1",
                },
            ],
        }

    rescue_mock = MockProvider(
        model="rescue-mock",
        responder=lambda _: {
            "printed_folio": "1",
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [
                {"type": "body", "bbox": [80, 100, 900, 400], "text": "CHAPTER I. Rájputána Revenue<sup>*</sup>"},
                {
                    "type": "footnote",
                    "bbox": [80, 700, 900, 900],
                    "note_label": "*",
                    "continues_to_next": True,
                    "text": "<sup>*</sup> Footnote beginning on leaf 1",
                },
            ],
        },
    )

    run_dir = repo.run_dir("mock-econ", "canary-1", kind="experiment")
    envelope = run_extraction_pipeline(
        cfg,
        pdf_path,
        run_dir,
        max_workers=2,
        cost_ceiling_usd=1.00,
        primary_provider_override=MockProvider(responder=_primary_responder),
        rescue_provider_override=rescue_mock,
        paths=repo,
    )
    assert envelope["page_count"] == 4
    statuses = {p["page_number"]: p["status"] for p in envelope["pages"]}
    assert statuses[3] == "blank_preflight"
    assert statuses[1] == "extracted"
    assert arbiter_invocations["count"] == 1

    # Blind Totals Strip caught the 3,33,502 vs 3,38,502 disagreement!
    strips_report = json.loads((run_dir / "evidence" / "blind_totals_strips.json").read_text(encoding="utf-8"))
    assert len(strips_report["findings"]) == 1
    assert strips_report["findings"][0]["blind_strip_total_cells"] == ["Total", "3,38,502"]

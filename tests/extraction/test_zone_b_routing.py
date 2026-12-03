from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PIL import Image

from akshara.core.cli_parser import build_parser
from akshara.core.cost import CostLedger
from akshara.extraction.zone_b_routing import (
    apply_anchored_span_edits,
    profile_page_for_neon_routing,
    run_crop_span_check,
    run_triggered_neon_escalation,
    select_crop_span_candidates,
)
from akshara.providers.base import ProviderError, ProviderErrorKind, ProviderRequest, ProviderSuccess


def _prose_block(bid: str, text: str, *, btype: str = "paragraph", bbox: list[int] | None = None) -> dict[str, Any]:
    return {
        "block_id": bid,
        "type": btype,
        "tagged_text": text,
        "plain_text": text,
        "style_spans": [],
        "bbox": bbox or [50, 100, 950, 200],
    }


def _table_row(bid: str, cells: list[str], *, role: str = "data", y0: int = 200) -> dict[str, Any]:
    joined = " | ".join(cells)
    return {
        "block_id": bid,
        "type": "table_row",
        "table_role": role,
        "tagged_text": joined,
        "plain_text": joined,
        "style_spans": [],
        "cells": [{"text": c, "plain_text": c, "colspan": 1, "rowspan": 1} for c in cells],
        "bbox": [50, y0, 950, y0 + 25],
    }


def test_trigger_neon_v1_positive_and_leave_alone() -> None:
    # 1. Non-Latin >= 20 letters -> escalates
    dev_blocks = [_prose_block("p0001-b0001", "शिलाकूटस्तील्हणस्तां प्रयच्छल्लक्ष्म्याश्चलत्ववदनीयम")]
    prof_nl = profile_page_for_neon_routing(1, dev_blocks)
    assert prof_nl.should_escalate is True
    assert prof_nl.non_latin_letters >= 20

    # 2. Heavy IAST / breves >= 1.5% -> escalates
    iast_blocks = [_prose_block("p0002-b0001", "Gĕnâêſhāyĕ nĕmēh! Prĕgyānum bhûpâla-chûḍâmaṇiḥ śrî-Śântirâja.")]
    prof_diac = profile_page_for_neon_routing(2, iast_blocks)
    assert prof_diac.should_escalate is True
    assert prof_diac.diacritic_share >= 0.015

    # 3. 18th-c English with heavy long-s (U+017F) ONLY -> leave alone!
    long_s_blocks = [
        _prose_block(
            "p0003-b0001",
            "The ſettlement of the revenues ſhall be ſubjected to the juſtice and conſideration of the Council.",
        )
    ]
    prof_ls = profile_page_for_neon_routing(3, long_s_blocks)
    assert prof_ls.should_escalate is False
    assert prof_ls.diacritic_latin_letters == 0

    # 4. Pure statistical table -> leave alone!
    tbl_blocks = [
        _table_row("p0004-b0001", ["United Kingdom", "1,529", "36,280", "528,789"]),
        _table_row("p0004-b0002", ["India—Bombay", "113", "......", "152"]),
    ]
    prof_tbl = profile_page_for_neon_routing(4, tbl_blocks)
    assert prof_tbl.should_escalate is False

    # 5. Diacritics ONLY in running_header/folio furniture -> ignored!
    furn_blocks = [
        _prose_block("p0005-b0001", "EPIGRAPHIA INDICA ŚÂNTIRÂJA", btype="running_header"),
        _prose_block("p0005-b0002", "Ordinary English narrative text without any diacritical marks at all."),
    ]
    prof_furn = profile_page_for_neon_routing(5, furn_blocks)
    assert prof_furn.should_escalate is False


def test_select_crop_span_candidates_caps_and_prioritizes() -> None:
    blocks = [
        _prose_block("p0001-b0001", "Plain English paragraph with nothing risky at all here.", bbox=[50, 50, 950, 120]),
        _prose_block(
            "p0001-b0002",
            "Footnote 1: see vimiśṛita and tṛidiva in line 4.",
            btype="footnote",
            bbox=[50, 800, 950, 900],
        ),
        _prose_block("p0001-b0003", "Devanagari line: डब·ही dabhi and थप·ड़ी thapri.", bbox=[50, 200, 950, 280]),
        _prose_block("p0001-b0004", "Corrupted <unclear>word</unclear> in dense passage.", bbox=[50, 300, 950, 380]),
        _table_row("p0001-b0005", ["Total", "36,280", "1,529"], role="total", y0=500),
        _table_row("p0001-b0006", ["Ragged", "100"], role="data", y0=530),
    ]
    cands = select_crop_span_candidates(1, blocks, max_crops_per_page=3)
    assert len(cands) == 3
    assert cands[0].triggers[0] in {"footnote", "non_latin", "diacritic_dense", "unclear_tag", "table_strip"}
    # Plain English block must not be selected
    selected_bids = {bid for c in cands for bid in c.block_ids}
    assert "p0001-b0001" not in selected_bids


def test_apply_anchored_span_edits_safety_invariants() -> None:
    blocks = [
        _prose_block("p0001-b0001", "The term <i>Hemabhâî’s</i> appears once; repeat repeat here."),
        _table_row("p0001-b0002", ["Mocha", "9,352", "1,200"]),
    ]
    edits = [
        {"old": "Hemabhâî’s", "new": "Hemabhâi’s", "category": "diacritic"},
        {"old": "repeat", "new": "REPLACED", "category": "word_sub"},  # ambiguous (count=2) -> must skip
        {"old": "nonexistent", "new": "X", "category": "word_sub"},  # missing -> must skip
        {"old": "appears once", "new": "<i>unclosed", "category": "word_sub"},  # invalid tag -> must reject
        {"old": "9,352", "new": "29,456", "category": "digit"},
    ]
    updated, log = apply_anchored_span_edits(blocks, ("p0001-b0001", "p0001-b0002"), edits)
    statuses = [e["status"] for e in log]
    assert statuses == [
        "applied",
        "skipped_not_unique",
        "skipped_not_found",
        "skipped_invalid_tags",
        "applied",
    ]
    assert "Hemabhâi’s" in updated[0]["tagged_text"]
    assert "Hemabhâi’s" in updated[0]["plain_text"]
    assert "repeat repeat" in updated[0]["plain_text"]
    assert updated[1]["cells"][1]["text"] == "29,456"
    assert updated[1]["cells"][1]["plain_text"] == "29,456"
    assert "29,456" in updated[1]["plain_text"]
    assert len(updated[1]["cells"]) == 3  # table column count conserved


def test_run_triggered_neon_escalation_and_crop_span_check_mock(tmp_path: Path) -> None:
    renders = tmp_path / "renders"
    renders.mkdir()
    for p in (1, 2):
        Image.new("RGB", (400, 600), color="white").save(renders / f"page_{p:04d}.png")

    class _MockNeonProvider:
        name = "gemini"
        model = "gemini-4-neon"

        def generate(self, req: ProviderRequest) -> ProviderSuccess:
            assert req.settings.get("thinking_level") == "low"
            return ProviderSuccess(
                data={
                    "page_type": "body",
                    "blocks": [
                        {
                            "type": "paragraph",
                            "text": "Fixed Devanagari डब·ही dabhi and थप·ड़ी thapri with twenty chars शिलाकूटस्तील्हणस्तां.",
                            "bbox": [50, 100, 950, 220],
                        }
                    ],
                },
                raw_response={},
                provenance={"provider": "gemini", "model": "gemini-4-neon", "cost_estimate_usd": 0.05},
            )

    class _MockCropProvider:
        name = "gemini"
        model = "gemini-4-hydrogen"

        def generate(self, req: ProviderRequest) -> ProviderError:
            # Test prose-wrapped JSON fence recovery too
            return ProviderError(
                ProviderErrorKind.SCHEMA_INVALID,
                "not valid JSON",
                raw_response={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": 'Checked crop:\n```json\n{"edits": [{"old": "9,352", "new": "29,456", "category": "digit", "reason": "ink reads 29,456"}]}\n```'
                                    }
                                ]
                            }
                        }
                    ]
                },
                provenance={"provider": "gemini", "model": "gemini-4-hydrogen", "cost_estimate_usd": 0.004},
            )

    page_records: dict[int, dict[str, Any]] = {
        1: {
            "page_number": 1,
            "status": "extracted",
            "source_page_sha256": "a" * 64,
            "provenance": {"model": "gemini-4-hydrogen"},
        },
        2: {
            "page_number": 2,
            "status": "extracted",
            "source_page_sha256": "b" * 64,
            "provenance": {"model": "gemini-4-hydrogen"},
        },
    }
    blocks_by_page: dict[int, list[dict[str, Any]]] = {
        1: [_prose_block("p0001-b0001", "शिलाकूटस्तील्हणस्तां प्रयच्छल्लक्ष्म्याश्चलत्ववदनीयम")],
        2: [_table_row("p0002-b0001", ["Mocha", "9,352", "1,200"], role="total")],
    }
    ledger = CostLedger(tmp_path / "ledger.json", ceiling_usd=5.0)

    neon_res = run_triggered_neon_escalation(
        escalation_provider=_MockNeonProvider(),
        primary_model="gemini-4-hydrogen",
        target_pages=[1, 2],
        total_pdf_pages=2,
        renders_dir=renders,
        rotated_pages=set(),
        raw_dir=tmp_path / "raw",
        preflights={},
        page_records=page_records,
        blocks_by_page=blocks_by_page,
        system_prompt="sys",
        extract_prompt="ext",
        ledger=ledger,
        use_batch=False,
        routing_dir=tmp_path / "neon_routing",
    )
    assert neon_res["routed_pages"] == [1]
    assert neon_res["escalated_ok"] == 1
    assert page_records[1]["provenance"]["zone_b_neon_routed"] is True
    assert page_records[2]["provenance"]["model"] == "gemini-4-hydrogen"  # table page NOT routed

    crop_res = run_crop_span_check(
        crop_provider=_MockCropProvider(),
        target_pages=[2],
        renders_dir=renders,
        rotated_pages=set(),
        page_records=page_records,
        blocks_by_page=blocks_by_page,
        ledger=ledger,
        use_batch=False,
        crops_dir=tmp_path / "crops",
    )
    assert crop_res["crop_count"] == 1
    assert crop_res["applied_edits"] == 1
    assert blocks_by_page[2][0]["cells"][1]["text"] == "29,456"
    assert (tmp_path / "crops" / "crop_span_checks.json").is_file()
    saved = json.loads((tmp_path / "crops" / "crop_span_checks.json").read_text(encoding="utf-8"))
    assert saved["applied_edits"] == 1


def test_cli_parser_zone_b_routing_flags() -> None:
    parser = build_parser()
    ns = parser.parse_args(
        [
            "extract",
            "demo-book",
            "--run-id",
            "r1",
            "--batch",
            "--route-neon",
            "--crop-span-check",
            "--crop-span-model",
            "gemini-4-neon",
        ]
    )
    assert ns.route_neon is True
    assert ns.crop_span_check is True
    assert ns.crop_span_model == "gemini-4-neon"


def test_zone_b_routing_enforces_cost_ceiling_and_records_billed_errors(tmp_path: Path) -> None:
    renders = tmp_path / "renders"
    renders.mkdir()
    for p in (1, 2):
        Image.new("RGB", (400, 600), color="white").save(renders / f"page_{p:04d}.png")

    calls = 0

    class _BilledErrorProvider:
        name = "gemini"
        model = "gemini-4-neon"

        def generate(self, req: ProviderRequest) -> ProviderError:
            nonlocal calls
            calls += 1
            return ProviderError(
                ProviderErrorKind.SCHEMA_INVALID,
                "bad json",
                provenance={
                    "provider": "gemini",
                    "model": "gemini-4-neon",
                    "cost_estimate_usd": 0.06,
                    "input_tokens": 100,
                },
            )

    page_records = {
        1: {
            "page_number": 1,
            "status": "extracted",
            "source_page_sha256": "a" * 64,
            "provenance": {"model": "gemini-4-hydrogen"},
        },
        2: {
            "page_number": 2,
            "status": "extracted",
            "source_page_sha256": "b" * 64,
            "provenance": {"model": "gemini-4-hydrogen"},
        },
    }
    blocks_by_page = {
        1: [_prose_block("p0001-b0001", "शिलाकूटस्तील्हणस्तां प्रयच्छल्लक्ष्म्याश्चलत्ववदनीयम")],
        2: [_prose_block("p0002-b0001", "शिलाकूटस्तील्हणस्तां प्रयच्छल्लक्ष्म्याश्चलत्ववदनीयम")],
    }
    # Ceiling allows 0 calls when conservative reservation exceeds $0.001
    tight_ledger = CostLedger(tmp_path / "tight.json", ceiling_usd=0.001)
    res_tight = run_triggered_neon_escalation(
        escalation_provider=_BilledErrorProvider(),
        primary_model="gemini-4-hydrogen",
        target_pages=[1, 2],
        total_pdf_pages=2,
        renders_dir=renders,
        rotated_pages=set(),
        raw_dir=tmp_path / "raw",
        preflights={},
        page_records=page_records,
        blocks_by_page=blocks_by_page,
        system_prompt="sys",
        extract_prompt="ext",
        ledger=tight_ledger,
        use_batch=False,
        routing_dir=tmp_path / "neon_tight",
    )
    assert calls == 0
    assert res_tight["skipped_cost_ceiling"] is True

    # With sufficient ceiling, billed ProviderError must be recorded in CostLedger
    roomy_ledger = CostLedger(tmp_path / "roomy.json", ceiling_usd=5.0)
    res_err = run_triggered_neon_escalation(
        escalation_provider=_BilledErrorProvider(),
        primary_model="gemini-4-hydrogen",
        target_pages=[1],
        total_pdf_pages=1,
        renders_dir=renders,
        rotated_pages=set(),
        raw_dir=tmp_path / "raw2",
        preflights={},
        page_records={1: page_records[1]},
        blocks_by_page={1: blocks_by_page[1]},
        system_prompt="sys",
        extract_prompt="ext",
        ledger=roomy_ledger,
        use_batch=False,
        routing_dir=tmp_path / "neon_err",
    )
    assert res_err["escalated_errors"] == 1
    assert roomy_ledger.total_spent_usd == 0.06


def test_crop_span_check_blocks_margin_deletions_toc_duplicates_and_high_rewrites() -> None:
    blocks = [
        _prose_block("p0016-b0036", "XLVIII. THE ADVENTURES OF ALPHÛ AND SHARPHÛ . 274"),
        _prose_block("p0016-b0037", "XLIX. OF THE SON WHO REPROVED HIS FATHER . 300"),
        _prose_block("p0118-b0012", "<sup>1</sup> That is, <i>The Cave of Gandghar</i>.", btype="footnote"),
        _prose_block("p0258-b0009", "He pierced his ears and put the <i>mundrâ</i> (stone earrings) in them."),
    ]
    edits = [
        # 1. Blank-margin bbox drift tries to delete whole footnote -> must reject
        {
            "old": "<sup>1</sup> That is, <i>The Cave of Gandghar</i>.",
            "new": "",
            "category": "hallucination",
            "reason": "crop image is completely blank",
        },
        # 2. 1-line TOC bbox shift tries to overwrite XLVIII with adjacent XLIX -> must reject
        {
            "old": "XLVIII. THE ADVENTURES OF ALPHÛ AND SHARPHÛ . 274",
            "new": "XLIX. OF THE SON WHO REPROVED HIS FATHER . 300",
            "category": "word_sub",
            "reason": "shifted crop shows next TOC line",
        },
        # 3. High-rewrite (>35% char change covering >=60% of block) -> must reject
        {
            "old": "XLVIII. THE ADVENTURES OF ALPHÛ AND SHARPHÛ . 274",
            "new": "L. ENTIRELY DIFFERENT CHAPTER TITLE HERE . 999",
            "category": "word_sub",
            "reason": "mismatched crop",
        },
        # 4. Legitimate surgical diacritic edit -> must apply
        {
            "old": "<i>mundrâ</i>",
            "new": "<i>muṇdrâ</i>",
            "category": "diacritic",
            "reason": "underdot under n",
        },
    ]
    updated, log = apply_anchored_span_edits(
        blocks,
        ("p0016-b0036", "p0118-b0012", "p0258-b0009"),
        edits,
    )
    assert [e["status"] for e in log] == [
        "skipped_empty_replacement",
        "skipped_adjacent_duplicate",
        "skipped_high_rewrite",
        "applied",
    ]
    assert updated[0]["plain_text"] == "XLVIII. THE ADVENTURES OF ALPHÛ AND SHARPHÛ . 274"
    assert "Cave of Gandghar" in updated[2]["plain_text"]
    assert "muṇdrâ" in updated[3]["plain_text"]


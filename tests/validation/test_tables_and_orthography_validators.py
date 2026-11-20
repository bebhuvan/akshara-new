"""Tests for colonial table arithmetic (Rs.a.p., £.s.d., lakhs, OCR digits, Blind Strip),
IAST + Hunterian orthography, Devanagari combining marks, Orthographic Drift, and Naoroji benchmark.
"""

from __future__ import annotations

import json

from akshara.core.paths import RepoPaths
from akshara.validation.apparatus_and_integrity import validate_apparatus_and_integrity
from akshara.validation.benchmarks import score_table_ground_truth
from akshara.validation.scripts_and_orthography import (
    should_veto_rescue_diacritic_loss,
    validate_scripts_and_orthography,
)
from akshara.validation.tables import validate_tables


def _table_block(bid: str, role: str, cells: list[str], pnum: int = 10, ro: int = 1) -> dict:
    return {
        "block_id": bid,
        "page_number": pnum,
        "reading_order": ro,
        "type": "table_row",
        "bbox": [50, 100, 950, 150],
        "table_role": role,
        "tagged_text": " | ".join(cells),
        "plain_text": " | ".join(cells),
        "cells": [{"text": c, "plain_text": c, "colspan": 1, "rowspan": 1} for c in cells],
    }


def test_indian_rs_annas_pies_and_lakhs_table_validation():
    # 1 Rupee = 16 Annas, 1 Anna = 12 Pies -> Rs 10-10-8 + Rs 5-5-4 = Rs 16-0-0!
    blocks = [
        _table_block("b1", "header", ["District", "Rs.", "a.", "p.", "Assessment"], ro=1),
        _table_block("b2", "data", ["Poona", "10", "10", "8", "1,88,175"], ro=2),
        _table_block("b3", "data", ["Satara", "5", "5", "4", "1,50,327"], ro=3),
        _table_block("b4", "total", ["Total", "16", "0", "0", "3,38,502"], ro=4),
    ]
    assert validate_tables(blocks) == []

    # Corrupt Rs total from 16-0-0 to 15-10-0 -> must catch mismatch!
    bad_blocks = [*blocks[:3], _table_block("b4", "total", ["Total", "15", "10", "0", "3,38,502"], ro=4)]
    issues = validate_tables(bad_blocks)
    assert any(i.category == "table_total_mismatch" for i in issues)


def test_ocr_digit_lookalike_cell_localization_and_blind_strip_conflict():
    blocks = [
        _table_block("b1", "header", ["Province", "Revenue"], ro=1),
        _table_block("b2", "data", ["Madras", "I,240"], ro=2),  # 'I' for '1'!
        _table_block("b3", "data", ["Bombay", "760"], ro=3),
        _table_block("b4", "total", ["Total", "2,000"], ro=4),
    ]
    issues = validate_tables(
        blocks,
        blind_totals_findings=[
            {
                "page_number": 10,
                "block_id": "b4",
                "full_page_total_cells": ["Total", "3,33,502"],
                "blind_strip_total_cells": ["Total", "3,38,502"],
            }
        ],
    )
    cats = {i.category for i in issues}
    assert "table_suspect_ocr_digit" in cats
    assert "table_blind_total_disagreement" in cats
    # Because I,240 repaired to 1,240 + 760 == 2,000, column sum itself does not falsely fail!
    assert "table_total_mismatch" not in cats


def test_iast_hunterian_devanagari_and_orthographic_drift():
    blocks = [
        {
            "block_id": f"p{idx}",
            "page_number": idx,
            "reading_order": 1,
            "type": "body",
            "bbox": [80, 100, 900, 300],
            "tagged_text": "The Rájput clans of Śaṅkarācārya and धर्मक्षेत्रे कुरुक्षेत्रे.",
            "plain_text": "The Rájput clans of Śaṅkarācārya and धर्मक्षेत्रे कुरुक्षेत्रे.",
        }
        for idx in range(1, 6)
    ]
    # Add 1 page where the model silently ASCII-folded `Rájput` -> `Rajput`
    blocks.append(
        {
            "block_id": "p6",
            "page_number": 6,
            "reading_order": 1,
            "type": "body",
            "bbox": [80, 100, 900, 300],
            "tagged_text": "Here Rajput appears with silently dropped acute accent.",
            "plain_text": "Here Rajput appears with silently dropped acute accent.",
        }
    )
    issues = validate_scripts_and_orthography(blocks, declared_scripts=["Latin"])
    cats = [i.category for i in issues]
    # Legitimate Hunterian (`Rájput`), IAST (`Śaṅkarācārya`), and Devanagari matras trigger ZERO false garble!
    assert "script_garble" not in cats
    assert "script_anomaly" not in cats
    # Intra-book drift catches the single bare `Rajput` on page 6!
    assert cats == ["orthographic_diacritic_drift"]
    assert issues[0].page_number == 6


def test_nfd_diacritic_loss_veto():
    baseline = "Rájputána, Musalmán, Śaṅkara, Bṛhadāraṇyaka Upaniṣad"
    stripped = "Rajputana, Musalman, Sankara, Brhadaranyaka Upanisad"
    assert should_veto_rescue_diacritic_loss(baseline, stripped) is True
    assert should_veto_rescue_diacritic_loss(baseline, baseline) is False


def test_split_footnote_continuation_not_flagged_as_orphan():
    pages = [{"page_number": 12, "status": "extracted", "source_page_sha256": "b" * 64}]
    blocks = [
        {
            "block_id": "p0012-b001",
            "page_number": 12,
            "reading_order": 1,
            "type": "body",
            "bbox": [100, 100, 900, 600],
            "tagged_text": "Body text without new callouts on this leaf.",
            "plain_text": "Body text without new callouts on this leaf.",
        },
        {
            "block_id": "p0012-b002",
            "page_number": 12,
            "reading_order": 2,
            "type": "footnote",
            "bbox": [100, 750, 900, 900],
            "continues_from_prev": True,
            "note_label": None,
            "tagged_text": "continued from the preceding page's apparatus.",
            "plain_text": "continued from the preceding page's apparatus.",
        },
    ]
    assert validate_apparatus_and_integrity(pages, blocks) == []


def test_naoroji_p501_benchmark_scorer():
    gt_path = RepoPaths.from_root().root / "benchmarks" / "naoroji_p501_table.ground_truth.json"
    gt = json.loads(gt_path.read_text(encoding="utf-8"))
    blocks = []
    for idx, r in enumerate(gt["table"]["rows"], start=1):
        cells = [r["label"], *r["cells"]]
        blocks.append(_table_block(f"r{idx}", "data", cells, pnum=501, ro=idx))
    res = score_table_ground_truth({"blocks": blocks}, gt_path)
    assert res["cell_accuracy"] == 1.0
    assert res["mismatch_count"] == 0


def test_multiline_footnoted_cells_never_concatenate_and_iso15919_combining_allowed():
    from akshara.validation.apparatus_and_integrity import evaluate_edition_readiness
    from akshara.validation.tables import parse_colonial_number

    # Dutt p. 316 regression: multi-line cell with `*`-footnoted stacked ledger entry sums cleanly (137196 + 551 = 137747)
    # and NEVER concatenates into a 9- or 11-digit monster integer (137196551 / 68870715600)!
    assert parse_colonial_number("137,196\n*551") == 137747.0
    assert parse_colonial_number("†688,707\n*15,600") == 704307.0
    assert parse_colonial_number("1,234 5,678") is None

    # ISO 15919 uncomposed Latin vocalic r̥ / macron n̄ must NOT trigger false script_garble
    iso_blocks = [
        {
            "block_id": "p1-b1",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "bbox": [80, 100, 900, 300],
            "tagged_text": "Sanskrit r\u0325 and n\u0304 in scholarly transliteration.",
            "plain_text": "Sanskrit r\u0325 and n\u0304 in scholarly transliteration.",
        }
    ]
    assert validate_scripts_and_orthography(iso_blocks, declared_scripts=["Latin"]) == []

    # Stale proof_ledger check: changing page text after sign-off must invalidate human_verified_page_count!
    pages = [{"page_number": 1, "status": "extracted", "source_page_sha256": "a" * 64}]
    orig_blocks = [
        {
            "block_id": "p1-b1",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "tagged_text": "Original text.",
            "plain_text": "Original text.",
        }
    ]
    from akshara.proofing.corrections import compute_page_text_sha256

    ledger = {
        "pages": {
            "1": {
                "page_number": 1,
                "status": "verified",
                "signoff_method": "human",
                "attestation": {"channel": "community_proposal", "proposal_sha256": "c" * 64},
                "source_page_sha256": "a" * 64,
                "page_text_sha256": compute_page_text_sha256(orig_blocks),
                "reviewer": "bhuvan",
                "p1_reviewer": "first_reader",
                "verified_at": "2026-11-11T00:00:00Z",
            }
        }
    }
    fresh = evaluate_edition_readiness(pages, [], proof_ledger=ledger, blocks=orig_blocks)
    assert fresh["human_verified_page_count"] == 1
    assert fresh["stale_proof_page_count"] == 0

    mutated_blocks = [{**orig_blocks[0], "tagged_text": "Edited text without re-verifying."}]
    stale = evaluate_edition_readiness(pages, [], proof_ledger=ledger, blocks=mutated_blocks)
    assert stale["human_verified_page_count"] == 0
    assert stale["stale_proof_page_count"] == 1
    assert stale["source_certified_ready"] is False


def test_footnote_label_drops_tag_and_quote_wrapping_but_keeps_the_marker():
    from akshara.extraction.normalize import canonicalize_footnote_label

    # Gemini 4 wrote these on Mughal Administration pp. 21, 36, 41 (run g4-hydrogen-batch-v1); the callout is `*`.
    assert canonicalize_footnote_label('"*"', "The rule was ...") == "*"
    assert canonicalize_footnote_label("<sup>*</sup>", "The rule was ...") == "*"
    assert canonicalize_footnote_label("“2”", "Ibid.") == "2"
    assert canonicalize_footnote_label("12", "Ibid.") == "12"
    assert canonicalize_footnote_label('"', "Ibid.") == '"'


def test_control_characters_from_a_reader_are_removed_and_flagged_never_silently():
    from akshara.extraction.normalize import normalize_wire_page
    from akshara.validation.apparatus_and_integrity import validate_apparatus_and_integrity

    # Seen on Naoroji p. 412 (run g38-batch-v1): BEL inside a quotation broke the EPUB build.
    wire = {
        "printed_folio": "391",
        "warning_codes": [],
        "blocks": [
            {"type": "body", "bbox": [100, 100, 900, 200], "text": "‘A scene of \x07most cruel oppression’"},
            {
                "type": "table_row",
                "bbox": [100, 300, 900, 320],
                "text": "",
                "cells": [{"text": "Bengal\x0b"}, {"text": "12"}],
            },
        ],
    }
    page, blocks = normalize_wire_page(wire, page_number=412, page_count=700, source_page_sha256="a" * 64)
    assert blocks[0]["plain_text"] == "‘A scene of most cruel oppression’"
    assert blocks[1]["cells"][0]["text"] == "Bengal"
    assert page["warning_codes"] == ["control_characters_removed"]
    page["status"] = "extracted"
    items = validate_apparatus_and_integrity([page], blocks)
    assert any(i.category == "control_characters_removed" and i.page_number == 412 for i in items)


def test_blind_totals_comparator_ignores_hyphen_leaders_tags_and_fraction_encoding():
    from akshara.validation.tables import totals_cells_materially_disagree

    assert not totals_cells_materially_disagree(["Fanams", "276"], ["<i>Fanams 276</i>"])
    assert not totals_cells_materially_disagree(["Large pieces", "5"], ["Large pieces", "-", "5"])
    assert not totals_cells_materially_disagree(
        ["Gópály Fanams", "114⅗"],
        ["<i>Gópály Fanams</i>", "114<sup>3</sup>/<sub>5</sub>"],
    )
    assert not totals_cells_materially_disagree(
        ["Clear profit", "25", "36 2/3"],
        ["Clear profit", "‐", "‐", "‐", "25 36⅔"],
    )
    assert not totals_cells_materially_disagree(["", "27,1⁄2", "0", "0"], ["27,½", "0", "0"])
    assert not totals_cells_materially_disagree(
        ["Total population by Mr. Barber's ditto", "120,101"],
        ["Total population by Mr. Barber’s ditto", "120,101"],
    )
    assert not totals_cells_materially_disagree(
        ["Total", "83", "39,6448", "3", "10", "8¾"],
        ["Total - -", "83", "39,6448", "3 10 8¾"],
    )
    assert not totals_cells_materially_disagree(["", "Fanams 247"], ["<i>Fanams</i>", "<i>247</i>"])
    assert not totals_cells_materially_disagree(["Total buffaloes", "1410", ""], ["Total buffaloes", "-", "1410"])
    assert not totals_cells_materially_disagree(
        ["Total of two crops", "Bushels 22½", "£. 2", "3", "5½"],
        ["Total of two crops - Bushels", "22½", "£. 2", "3", "5½"],
    )
    assert not totals_cells_materially_disagree(
        ["", "lb. 58", "11", "5", "2", "11"],
        ["lb.", "58", "11", "5", "2", "11"],
    )
    assert not totals_cells_materially_disagree(["", "14¾;"], ["14¾ ;"])
    assert not totals_cells_materially_disagree(
        ["leaves a balance of   Fanams,", "1225"],
        ["leaves a balance of", "&#45;", "<i>Fanams</i>,", "1225"],
    )
    # Genuine digit differences, boundary-changing digit splits, or <unclear> spans must always flag disagreement
    assert totals_cells_materially_disagree(
        ["Porays", "15 8/10"],
        ["<i>Porays</i>", "15 <sup><unclear>1</unclear></sup>/<sub>10</sub>"],
    )
    assert totals_cells_materially_disagree(["Total", "276"], ["Total", "278"])
    assert totals_cells_materially_disagree(["Total", "12", "34"], ["Total", "1", "234"])


def test_pagodas_fanams_anas_compound_currency_and_live_blind_totals():
    from akshara.validation.tables import validate_tables

    # Bahadury Pagodas | Fanams | Anas (1 Pagoda = 10 Fanams, 1 Fanam = 16 Anas) with fractional Anas:
    # 1025-1-2½ + 10347-7-14½ = 11372 Pagodas, 8 Fanams + 17 Anas (= 1 Fanam + 1 Ana) -> 11372-9-1 exact!
    blocks = [
        _table_block("h1", "header", ["Article", "Pagodas.", "Fanams.", "Anas."], pnum=13, ro=1),
        _table_block("r1", "data", ["Imports", "1025", "1", "2½"], pnum=13, ro=2),
        _table_block("r2", "data", ["Exports", "10347", "7", "14½"], pnum=13, ro=3),
        _table_block("t1", "total", ["Total ........", "11372", "9", "1"], pnum=13, ro=4),
    ]
    # Live block `t1` already repaired to ["Total ........", "11372", "9", "1"] vs stale raw ["Total ........", "1137", "29 1"]
    findings = [
        {
            "page_number": 13,
            "block_id": "t1",
            "full_page_total_cells": ["Total ........", "1137", "29 1"],
            "blind_strip_total_cells": ["Total .........", "11372", "9", "1"],
        }
    ]
    assert validate_tables(blocks, blind_totals_findings=findings) == []

    # A genuine 1-Fanam arithmetic error on Pagodas/Fanams/Anas must still raise table_total_mismatch
    bad_blocks = [*blocks[:-1], _table_block("t1", "total", ["Total", "11372", "8", "1"], pnum=13, ro=4)]
    bad_items = validate_tables(bad_blocks)
    assert len(bad_items) == 1
    assert bad_items[0].category == "table_total_mismatch"
    assert "Pag. 11372-8-1" in bad_items[0].message
    assert "Pag. 11372-9-1" in bad_items[0].message

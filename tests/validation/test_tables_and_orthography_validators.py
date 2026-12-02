"""Tests for colonial table arithmetic (Rs.a.p., £.s.d., lakhs, OCR digits, Blind Strip),
IAST + Hunterian orthography, Devanagari combining marks, Orthographic Drift, and Naoroji benchmark.
"""

from __future__ import annotations

import json

from akshara.core.paths import RepoPaths
from akshara.core.scripts import script_histogram
from akshara.qa.benchmarks import score_table_ground_truth
from akshara.validation.apparatus_and_integrity import validate_apparatus_and_integrity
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
    from akshara.proofing.ledger import compute_page_text_sha256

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


def _mk_trow(
    bid: str,
    role: str,
    specs: list[str | dict[str, str | int]],
    *,
    pnum: int = 10,
    ro: int = 1,
) -> dict[str, object]:
    cells: list[dict[str, str | int]] = []
    for sp in specs:
        if isinstance(sp, str):
            cells.append({"text": sp, "plain_text": sp, "colspan": 1, "rowspan": 1})
        else:
            txt = str(sp["text"])
            cells.append(
                {
                    "text": txt,
                    "plain_text": txt,
                    "colspan": int(sp.get("colspan", 1)),
                    "rowspan": int(sp.get("rowspan", 1)),
                }
            )
    return {
        "block_id": bid,
        "page_number": pnum,
        "reading_order": ro,
        "type": "table_row",
        "table_role": role,
        "cells": cells,
        "plain_text": " | ".join(str(c["plain_text"]) for c in cells),
        "tagged_text": " | ".join(str(c["text"]) for c in cells),
        "style_spans": [],
        "bbox": [50, 100, 900, 140],
    }


def test_parse_colonial_number_raised_decimals_and_high_denom_fractions() -> None:
    import pytest

    from akshara.validation.tables import parse_colonial_number

    assert parse_colonial_number("25·6") == pytest.approx(25.6)
    assert parse_colonial_number("25·") == pytest.approx(25.0)
    assert parse_colonial_number("– 1·0") == pytest.approx(-1.0)
    assert parse_colonial_number("+ 57.9") == pytest.approx(57.9)
    assert parse_colonial_number("18 14/77") == pytest.approx(18 + 14 / 77)
    assert parse_colonial_number("1,234 5,678") is None
    # Mixed grouping separators (period substituted for thousands comma) must return None, not wrong floats
    for bad in ("23.932,000", "15,000.000", "19,404.000", "27,346.128", "3,46.697", "331,015.480"):
        assert parse_colonial_number(bad) is None, bad
    # Valid Western and Indian grouped decimals stay parsed cleanly
    assert parse_colonial_number("1,234.56") == pytest.approx(1234.56)
    assert parse_colonial_number("45,98,117") == pytest.approx(4598117.0)
    assert parse_colonial_number("1,23,456.5") == pytest.approx(123456.5)


def test_space_surrounded_metalinguistic_asterisk_not_wrapped_as_callout() -> None:
    from akshara.extraction.normalize import _wrap_bare_symbols_in_tagged

    # Metalinguistic prose reference ("at * in Appendix A") must stay bare, not become <sup>*</sup>
    out_meta, hits_meta = _wrap_bare_symbols_in_tagged(
        "One-tenth, for purposes mentioned at * in Appendix A.", ["*"], max_per_symbol=4, allow_leading_digit=True
    )
    assert hits_meta == 0
    assert out_meta == "One-tenth, for purposes mentioned at * in Appendix A."
    # Attached callouts ("districts,*", "18,770,551*", "tervals, †") still wrap normally
    out_att, hits_att = _wrap_bare_symbols_in_tagged("18,770,551* and tervals, †", ["*", "†"], max_per_symbol=4)
    assert hits_att == 2
    assert "18,770,551<sup>*</sup>" in out_att and "tervals, <sup>†</sup>" in out_att


def test_normalize_table_header_colspans_implicit_stubs_uniform_and_guards() -> None:
    from akshara.validation.tables import normalize_table_header_colspans

    # 1-col implicit blank left stub (`hdr_w=3`, `target_w=4`, `pad=1`)
    stub1 = normalize_table_header_colspans(
        [
            _mk_trow("h0", "header", ["£", "s.", "d."], ro=1),
            _mk_trow("d1", "data", ["Food", "12", "4", "6"], ro=2),
            _mk_trow("d2", "data", ["Rent", "3", "2", "0"], ro=3),
        ]
    )
    assert [c["plain_text"] for c in stub1[0]["cells"]] == ["", "£", "s.", "d."]

    # 2-col implicit blank left stub (`hdr_w=3`, `target_w=5`, `pad=2`)
    stub2 = normalize_table_header_colspans(
        [
            _mk_trow("h0", "header", ["Acres.", "Rs.", "As."], ro=1),
            _mk_trow("d1", "data", ["Bengal", "Food", "10", "12", "4"], ro=2),
            _mk_trow("d2", "data", ["Bengal", "Rent", "5", "3", "2"], ro=3),
        ]
    )
    assert [c["plain_text"] for c in stub2[0]["cells"]] == ["", "", "Acres.", "Rs.", "As."]

    # Uniform 1 + 2*3 = 7 colspans (`len(cells) >= 3`)
    pat_1_3 = normalize_table_header_colspans(
        [
            _mk_trow("h0", "header", ["Area", "Population", "Revenue"], ro=1),
            _mk_trow("h1", "header", ["District", "1901", "1911", "1901", "1911", "1901", "1911"], ro=2),
            _mk_trow("d1", "data", ["Dacca", "10", "11", "20", "21", "30", "31"], ro=3),
        ]
    )
    assert [int(c["colspan"]) for c in pat_1_3[0]["cells"]] == [1, 3, 3]

    # Uniform 5*3 = 15 colspans
    pat_5_3 = normalize_table_header_colspans(
        [
            _mk_trow("h0", "header", ["District", "1901", "1902", "1903", "1904"], ro=1),
            _mk_trow("h1", "header", ["Area", "Pop", "Rev"] * 5, ro=2),
            _mk_trow("d1", "data", ["Agra"] + ["1"] * 14, ro=3),
        ]
    )
    assert [int(c["colspan"]) for c in pat_5_3[0]["cells"]] == [3, 3, 3, 3, 3]

    # Unannotated H0 rowspan=2 inference on stub column
    rs2 = normalize_table_header_colspans(
        [
            _mk_trow("h0", "header", ["District.", "Imports.", "Exports."], ro=1),
            _mk_trow("h1", "header", ["1901", "1902", "1901", "1902"], ro=2),
            _mk_trow("d1", "data", ["Gaya", "1", "2", "3", "4"], ro=3),
        ]
    )
    assert [(c["plain_text"], int(c["colspan"]), int(c["rowspan"])) for c in rs2[0]["cells"]] == [
        ("District.", 1, 2),
        ("Imports.", 2, 1),
        ("Exports.", 2, 1),
    ]

    # Pre-existing rowspan > 1 in H0 must not double-span
    pre_rs = normalize_table_header_colspans(
        [
            _mk_trow("h0", "header", [{"text": "Year.", "rowspan": 2}, "Gauge.", "Traffic."], ro=1),
            _mk_trow("h1", "header", ["Broad", "Metre", "Pass", "Goods"], ro=2),
            _mk_trow("d1", "data", ["1901", "10", "20", "30", "40"], ro=3),
        ]
    )
    assert [(c["plain_text"], int(c["colspan"]), int(c["rowspan"])) for c in pre_rs[0]["cells"]] == [
        ("Year.", 1, 2),
        ("Gauge.", 2, 1),
        ("Traffic.", 2, 1),
    ]

    # len(cells) == 2 must not falsely trigger 1 + k*(M - 1) stretching across 13 cols
    len2 = normalize_table_header_colspans(
        [
            _mk_trow("h0", "header", ["Length.", "Width."], ro=1),
            _mk_trow("h1", "header", ["Station", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12"], ro=2),
            _mk_trow("d1", "data", ["S1"] + ["5"] * 12, ro=3),
        ]
    )
    assert [int(c["colspan"]) for c in len2[0]["cells"]] == [1, 1]


def test_validate_tables_collapsed_rows_positives_and_negatives() -> None:
    from akshara.validation.tables import validate_tables

    # Positive 1: horizontal collapse (3 header cols vs 13 body cols)
    horiz = [
        _mk_trow("h0", "header", ["Place", "Pop", "Tax"], ro=1),
        _mk_trow("d1", "data", ["A"] + [str(i) for i in range(1, 13)], ro=2),
    ]
    assert any(it.category == "table_collapsed_rows" for it in validate_tables(horiz))

    # Positive 2: inline multi-number jammed inside cell
    jammed = [
        _mk_trow("h0", "header", ["District", "Imports", "Exports"], ro=1),
        _mk_trow("d1", "data", ["Poona", "1,363 940", "2,100"], ro=2),
        _mk_trow("d2", "data", ["Satara", "800 420", "1,500"], ro=3),
    ]
    assert any(it.category == "table_collapsed_rows" for it in validate_tables(jammed))

    # Positive 3: \n-stacked multi-row collapse
    stacked = [
        _mk_trow("h0", "header", ["District", "Rate", "Yield", "Area"], ro=1),
        _mk_trow("d1", "data", ["Patna\nGaya\nSaran", "0.32\n0.26\n0.20", "1.10\n1.05\n0.98", "100\n200\n300"], ro=2),
        _mk_trow("d2", "data", ["Shahabad\nDarbhanga", "0.40\n0.35", "1.20\n1.15", "400\n500"], ro=3),
    ]
    assert any(it.category == "table_collapsed_rows" for it in validate_tables(stacked))

    # Negative guards: ranges, European decimal-comma currency, and Parliamentary footnote markers
    neg = [
        _mk_trow("h0", "header", ["District", "Rate", "Euro1", "Euro2", "Parl"], ro=1),
        _mk_trow("d1", "data", ["Madras", "17·0 to 20·0", "0 8 0,71", "1 11,05", "137,196\n*551"], ro=2),
    ]
    assert not any(it.category == "table_collapsed_rows" for it in validate_tables(neg))


def test_validate_scripts_and_orthography_d47_lookalikes_and_preserves() -> None:
    from akshara.validation.scripts_and_orthography import validate_scripts_and_orthography

    for bad in ("Kashmħr", "Nġlgiris", "JAHĀNGĠRPUR", "SIVĀJĠ'S", "Őaka"):
        items = validate_scripts_and_orthography(
            [{"block_id": "b1", "page_number": 5, "reading_order": 1, "type": "body", "plain_text": bad}],
            declared_scripts=["Latin"],
        )
        assert any(it.category == "script_anomaly" for it in items), f"Expected script_anomaly for {bad!r}"

    for good in ("Csoma de Kőrös", "ꝑticular agreement", "Ġāzī-ud-dīn", "BAĠDĀD", "AFĠĀN"):
        items = validate_scripts_and_orthography(
            [{"block_id": "b2", "page_number": 6, "reading_order": 1, "type": "body", "plain_text": good}],
            declared_scripts=["Latin"],
        )
        assert items == []


def test_d48_stacked_equal_width_superheaders_midword_glitches_and_compiled_from_biblio() -> None:
    from akshara.validation.apparatus_and_integrity import is_unnumbered_bibliographic_note
    from akshara.validation.scripts_and_orthography import validate_scripts_and_orthography
    from akshara.validation.tables import normalize_table_header_colspans

    # 5 -> 5 -> 15 stacked equal-width super-headers (e.g. A.D. years above Sumvut years above Rs. a. p. triplets)
    stacked_5_5_15 = normalize_table_header_colspans(
        [
            _mk_trow("h0", "header", ["A.D. 1787", "A.D. 1788", "A.D. 1789", "A.D. 1790", "A.D. 1791"], ro=1),
            _mk_trow("h1", "header", ["Sumvut 1843", "Sumvut 1844", "Sumvut 1845", "Sumvut 1846", "Sumvut 1847"], ro=2),
            _mk_trow("h2", "header", ["Rs.", "a.", "p."] * 5, ro=3),
            _mk_trow("d1", "data", [str(i) for i in range(15)], ro=4),
        ]
    )
    assert [int(c["colspan"]) for c in stacked_5_5_15[0]["cells"]] == [3, 3, 3, 3, 3]
    assert [int(c["colspan"]) for c in stacked_5_5_15[1]["cells"]] == [3, 3, 3, 3, 3]

    # Mid-word digit/symbol OCR glitches flagged; chemical formulas & shelfmarks preserved
    for glitch in ("cooler str%1ta of air", "Boullaye le Go4t", "king R1ja"):
        res = validate_scripts_and_orthography(
            [{"block_id": "g1", "page_number": 3, "reading_order": 1, "type": "body", "plain_text": glitch}],
            declared_scripts=["Latin"],
        )
        assert any(it.category == "script_anomaly" for it in res), f"Expected glitch flag for {glitch!r}"

    for clean in ("dissolved H2O and Fe2O3", "folio DD1a and B2b", "dated c1600"):
        res_clean = validate_scripts_and_orthography(
            [{"block_id": "g2", "page_number": 4, "reading_order": 1, "type": "body", "plain_text": clean}],
            declared_scripts=["Latin"],
        )
        assert res_clean == [], f"Unexpected glitch flag for {clean!r}: {res_clean}"

    assert is_unnumbered_bibliographic_note("Compiled from Monier Williams' Memoir of Broach Zillah.", "table_row")


def test_density_column_and_grouping_brace_in_blind_total():
    from akshara.validation.tables import totals_cells_materially_disagree

    blocks = [
        _table_block(
            "h1", "header", ["State", "Area in sq. miles", "Population", "Number of Persons per square mile."], ro=1
        ),
        _table_block("d1", "data", ["Baroda", "8,099", "1,952,692", "241"], ro=2),
        _table_block("d2", "data", ["Mysore", "29,444", "5,539,399", "188"], ro=3),
        _table_block("t1", "total", ["Total", "37,543", "7,492,091", "200"], ro=4),
    ]
    assert validate_tables(blocks) == []
    assert not totals_cells_materially_disagree(
        ["Total for all India, including Burma . . . }", "1,768,061", "294,962,764", "166"],
        ["Total for all India, including Burma", "1,768,061", "294,962,764", "166"],
    )


def _fn_block(bid: str, label: str | None, text: str, ro: int, pnum: int = 153, **extra: object) -> dict:
    plain = text.replace("<sup>", "").replace("</sup>", "")
    return {
        "block_id": bid,
        "page_number": pnum,
        "reading_order": ro,
        "type": "footnote",
        "bbox": [80, 500 + ro * 60, 870, 540 + ro * 60],
        "note_label": label,
        "tagged_text": text,
        "plain_text": plain,
        **extra,
    }


def test_sub_note_callouts_printed_inside_a_note_satisfy_apparatus_parity():
    # india-what-can-it-teach-us PDF p. 153 (checked on the scan): note 1 cites four sub-notes `*` `†` `‡` `§`
    # printed below it; before D71 this page was flagged and only waved through as a printer's variant.
    pages = [{"page_number": 153, "status": "extracted", "source_page_sha256": "c" * 64}]
    body = {
        "block_id": "p0153-b0003",
        "page_number": 153,
        "reading_order": 1,
        "type": "body",
        "bbox": [48, 113, 866, 468],
        "tagged_text": "the Chinese literature<sup>1</sup>.",
        "plain_text": "the Chinese literature1.",
    }
    blocks = [
        body,
        _fn_block(
            "p0153-b0004",
            "1",
            "<sup>1</sup> an army of Kînas and Kirâtas<sup>*</sup>, gold or yellow coloured<sup>†</sup>, "
            "trees with yellow flowers<sup>‡</sup> ... as Lassen thinks<sup>§</sup>, have become known",
            2,
        ),
        _fn_block("p0153-b0005", "*", "<sup>*</sup> Lassen, i. p. 1029.", 3),
        _fn_block("p0153-b0006", "†", "<sup>†</sup> Mahâbh. V. 18, v. 584.", 4),
        _fn_block("p0153-b0007", "‡", "<sup>‡</sup> See Vâkaspatya s. v.", 5),
        _fn_block("p0153-b0008", "§", "<sup>§</sup> Lassen, vol. i. p. 1029, n. 2.", 6),
    ]
    assert validate_apparatus_and_integrity(pages, blocks) == []


def test_a_raised_mark_inside_a_note_with_no_matching_sub_note_is_not_a_callout():
    # A raised day of the month in a note (english-factories) is not a callout, and a note's own leading mark
    # is not a callout for itself; the page stays balanced.
    pages = [{"page_number": 352, "status": "extracted", "source_page_sha256": "d" * 64}]
    blocks = [
        {
            "block_id": "p0352-b0003",
            "page_number": 352,
            "reading_order": 1,
            "type": "body",
            "bbox": [60, 100, 900, 700],
            "tagged_text": "was taken<sup>*</sup> by the Dutch.",
            "plain_text": "was taken* by the Dutch.",
        },
        _fn_block("p0352-b0004", "*", "<sup>*</sup> Malacca was captured on Jan. <sup>4</sup>", 2, pnum=352),
    ]
    assert validate_apparatus_and_integrity(pages, blocks) == []


def test_parse_colonial_number_rejects_dual_years_and_comma_space_lists_while_keeping_indian_lakhs():
    from akshara.validation.tables import parse_colonial_number

    # B3: dual-dated historical years are not mixed fractions
    assert parse_colonial_number("15 19\u204420") is None
    assert parse_colonial_number("16 89/90") is None
    assert parse_colonial_number("135 0/1") is None
    assert parse_colonial_number("140 7\u20448") is None
    # Negative controls: genuine mixed fractions stay numeric
    assert abs((parse_colonial_number("10 10/11") or 0.0) - (10 + 10 / 11)) < 1e-6
    assert parse_colonial_number("196 1/2") == 196.5
    assert parse_colonial_number("72 1/2") == 72.5

    # B4: comma-space reference/page lists must NOT concatenate into integers
    for bad_list in ("85, 152", "102, 105", "151, 160, 199", "689, 691, 692, 694", "1002, 1008", "55, 63·8, 57, 37"):
        assert parse_colonial_number(bad_list) is None

    # Negative controls: valid spaced Indian lakh/crore grouping & tight numbers still parse
    assert parse_colonial_number("79, 74, 891") == 7974891.0
    assert parse_colonial_number("Rs. 1, 85, 40, 026") == 18540026.0
    assert parse_colonial_number("13, 03, 78, 935*") == 130378935.0
    assert parse_colonial_number("1,88,175") == 188175.0
    assert parse_colonial_number("1,234") == 1234.0
    assert parse_colonial_number(",, 150") == 150.0


def test_indo_persian_romanization_and_vedic_indic_combining_marks():
    blocks = [
        {
            "block_id": "p0010-b0001",
            "page_number": 10,
            "type": "body",
            "plain_text": (
                "The Mughal ṣūbahdār, qāżī, and bakhshī administered khāliṣah lands under "
                "Muḥammad Muʿazzam and Ġāzī-ud-dīn Ḫān (ẕāt and sawār ranks, ʿāmil, ʾiqtāʿ)."
            ),
        },
        {
            "block_id": "p0010-b0002",
            "page_number": 10,
            "type": "body",
            "plain_text": "सहस्र॑शीर्षा॒ पुरु॑षः सहस्रा॒क्षः सहस्र॑पात् । धर्मक्षेत्रे कुरुक्षेत्रे",
        },
        {
            "block_id": "p0010-b0003",
            "page_number": 10,
            "type": "body",
            "plain_text": "ಕರ್ನಾಟಕ ರಾಜ್ಯದ ಇತಿಹಾಸ ಮತ್ತು ಶಾಸನಗಳು ಕನ್ನಡ ಭಾಷೆ",
        },
    ]
    items = validate_scripts_and_orthography(blocks)
    assert items == []
    hist = script_histogram("ﷺ اردو शीर्षा॒")
    assert hist.get("arabic", 0) >= 5
    assert hist.get("devanagari", 0) == 3

"""Precision and recall regression tests for colonial table subtotals/ledgers/decimal-commas,
back-of-book endnote callout parity (D79), orthographic drift exemptions, benchmark pack status,
and informational exam line-wrap hyphen diagnostics.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.ir.colonial_numbers import parse_colonial_number
from akshara.maintenance import build_catalog_status
from akshara.qa.exam import METRICS, find_regressions, score_candidate, score_page
from akshara.validation.apparatus_and_integrity import validate_apparatus_and_integrity
from akshara.validation.scripts_and_orthography import validate_scripts_and_orthography
from akshara.validation.tables import validate_tables
from tests.conftest import setup_mini_repo


def _trow(
    bid: str,
    role: str,
    cells: list[str | tuple[str, int, int]],
    *,
    pnum: int = 1,
    ro: int = 1,
) -> dict[str, Any]:
    cell_objs: list[dict[str, Any]] = []
    plains: list[str] = []
    for item in cells:
        if isinstance(item, tuple):
            txt, cs, rs = item
        else:
            txt, cs, rs = item, 1, 1
        plains.append(txt)
        cell_objs.append({"text": txt, "plain_text": txt, "tagged_text": txt, "colspan": cs, "rowspan": rs})
    joined = " | ".join(plains)
    return {
        "block_id": bid,
        "page_number": pnum,
        "reading_order": ro,
        "type": "table_row",
        "table_role": role,
        "bbox": [60, 100 + ro * 18, 940, 116 + ro * 18],
        "tagged_text": joined,
        "plain_text": joined,
        "cells": cell_objs,
        "style_spans": [],
    }


def test_stacked_subtotals_with_ungrouped_tail_and_anchored_grand_total() -> None:
    # imperial-gazetteer-of-india-vol-03-economic p. 295: three (A)/(B)/(C) Total rows + ungrouped item 8 (Wax)
    # summing to Grand Total, followed by historical comparison rows ("Grand Total for 1876–7").
    blocks = [
        _trow("b05", "header", ["", "Imports for\n1903-4.", "Exports for\n1903-4."], pnum=295, ro=1),
        _trow("b06", "subheader", ["(A) Gums and Resins, &c.", "", ""], pnum=295, ro=2),
        _trow("b07", "data", ["1. Arabic, Benjamin", "18·59", "5·43"], pnum=295, ro=3),
        _trow("b08", "data", ["2. Pitch, tar, dammar", "9·53", "··"], pnum=295, ro=4),
        _trow("b09", "subtotal", ["Total", "28·12", "5·43"], pnum=295, ro=5),
        _trow("b10", "subheader", ["(B) Inspissated Saps, &c.", "", ""], pnum=295, ro=6),
        _trow("b11", "data", ["3. Caoutchouc", "…", "3·47"], pnum=295, ro=7),
        _trow("b12", "data", ["Manufactured", "7·03", "…"], pnum=295, ro=8),
        _trow("b13", "data", ["4. Cutch", "0·02", "19·72"], pnum=295, ro=9),
        _trow("b14", "data", ["5. Gambier", "6·25", "0·02"], pnum=295, ro=10),
        _trow("b15", "data", ["6. Aloes, camphor", "18·05", "0·20"], pnum=295, ro=11),
        _trow("b16", "subtotal", ["Total", "31·35", "23·41"], pnum=295, ro=12),
        _trow("b17", "subheader", ["(C) Animal Resins.", "", ""], pnum=295, ro=13),
        _trow("b18", "data", ["7. Lac: Stick", "2·25", "4·39"], pnum=295, ro=14),
        _trow("b19", "data", ["Shell", "0·01", "2,18·31"], pnum=295, ro=15),
        _trow("b20", "data", ["Button", "…", "49·36"], pnum=295, ro=16),
        _trow("b21", "data", ["Other sorts", "…", "0·33"], pnum=295, ro=17),
        _trow("b22", "subtotal", ["Total", "2·26", "2,72·39"], pnum=295, ro=18),
        _trow("b23", "data", ["8. Wax (excluding candles)", "0·37", "4·41"], pnum=295, ro=19),
        _trow("b24", "total", ["Grand Total", "62·10", "3,05·64"], pnum=295, ro=20),
        _trow("b25", "header", ["", "Imports.", "Exports."], pnum=295, ro=21),
        _trow("b26", "data", ["Grand Total for 1876–7", "20·82", "91·20"], pnum=295, ro=22),
        _trow("b27", "data", ["„ „ 1886–7", "28·31", "1,02·81"], pnum=295, ro=23),
    ]
    assert validate_tables(blocks) == []

    # Leave-alone negative check: real arithmetic error on Grand Total still fires!
    corrupted = [
        b if b["block_id"] != "b24" else _trow("b24", "total", ["Grand Total", "72·10", "3,05·64"], pnum=295, ro=20)
        for b in blocks
    ]
    assert any(it.category == "table_total_mismatch" and it.block_id == "b24" for it in validate_tables(corrupted))


def test_continued_page_subtotal_plus_second_section_and_multiline_reconciliation() -> None:
    # economic-transition-in-india-morison-1911 pp. 242–243:
    # Page 242 ends with scoped `Total, South Africa` (`role='subtotal'`) after ungrouped colony rows.
    p242 = [
        _trow("p242-h1", "header", ["", "Governments.", "Other."], pnum=242, ro=1),
        _trow("p242-sh1", "subheader", ["Australasia—", "", ""], pnum=242, ro=2),
        _trow("p242-d1", "data", ["New South Wales", "4,417,500", "266,908"], pnum=242, ro=3),
        _trow("p242-d2", "data", ["Victoria", "5,001,425", "1,336,333"], pnum=242, ro=4),
        _trow("p242-st1", "subtotal", ["Total Australasia", "9,418,925", "1,603,241"], pnum=242, ro=5),
        _trow("p242-d3", "data", ["Canada", "10,846,190", "7,661,486"], pnum=242, ro=6),
        _trow("p242-d4", "data", ["India", "8,265,000", "2,008,659"], pnum=242, ro=7),
        _trow("p242-sh2", "subheader", ["South Africa—", "", ""], pnum=242, ro=8),
        _trow("p242-d5", "data", ["Cape Colony", "1,977,500", "1,580,853"], pnum=242, ro=9),
        _trow("p242-d6", "data", ["Transvaal", "3,840,000", "5,468,359"], pnum=242, ro=10),
        _trow("p242-st2", "subtotal", ["Total, South Africa", "5,817,500", "7,049,212"], pnum=242, ro=11),
    ]
    assert validate_tables(p242) == []

    # Page 243 begins with `--contd.` carry-over rows into `Total India and the colonies`, then Foreign countries -> Grand total.
    p243 = [
        _trow("p243-h1", "header", ["", "Governments.", "Other."], pnum=243, ro=1),
        _trow("p243-sh1", "subheader", ["India, etc.—contd.", "", ""], pnum=243, ro=2),
        _trow("p243-d1", "data", ["Southern Nigeria", "...", "113,040"], pnum=243, ro=3),
        _trow("p243-d2", "data", ["Straits Settlements", "...", "1,376,907"], pnum=243, ro=4),
        _trow("p243-st1", "subtotal", ["Total India and the colonies", "34,347,615", "19,812,545"], pnum=243, ro=5),
        _trow("p243-sh2", "subheader", ["Foreign countries.", "", ""], pnum=243, ro=6),
        _trow("p243-d3", "data", ["Argentina", "12,827,938", "10,000,000"], pnum=243, ro=7),
        _trow("p243-d4", "data", ["Russia", "17,664,906", "14,427,830"], pnum=243, ro=8),
        _trow("p243-st2", "subtotal", ["Total, foreign countries", "30,492,844", "24,427,830"], pnum=243, ro=9),
        _trow("p243-tot", "total", ["Grand total.", "64,840,459", "44,240,375"], pnum=243, ro=10),
    ]
    assert validate_tables(p243) == []

    # poverty-and-un-british-rule p. 171: 2-line reconciliation subtotal (`2,37,64,323\n12,478`) before Total (`2,37,76,801`).
    p171 = [
        _trow(
            "p171-h1",
            "header",
            ["Districts.", "Acres.", "Per Acre.", "Total Quantity.", "Price per Re. 1.", "Total Value."],
            pnum=171,
            ro=1,
        ),
        _trow("p171-d1", "data", ["1 Delhi", "130,818", "1,500", "196,118,760", "72·", "37,64,323"], pnum=171, ro=2),
        _trow(
            "p171-d2", "data", ["2 Lahore", "953,521", "1,500", "1,430,281,500", "65·82", "2,00,00,000"], pnum=171, ro=3
        ),
        _trow(
            "p171-st",
            "subtotal",
            [
                "",
                "130,818\n953,521",
                "Average\n1,499·17\n1,500·",
                "196,118,760\n1,430,281,500",
                "Average\n68·4\nadd for\n853,500\nlbs.",
                "2,37,64,323\n12,478",
            ],
            pnum=171,
            ro=4,
        ),
        _trow("p171-tot", "total", ["Total", "1,084,339", "", "1,626,400,260", "", "2,37,76,801"], pnum=171, ro=5),
    ]
    assert [it.category for it in validate_tables(p171)] == ["table_collapsed_rows"]


def test_multi_section_ledgers_and_subheader_resets_keep_per_section_recall() -> None:
    # 1. morison-1911 p. 233 Dr./Cr. Profit & Loss account with multiple balanced `Total Rs.` sections
    p233 = [
        _trow("h1", "header", ["", ("Dr.", 6, 1)], pnum=233, ro=1),
        _trow("h2", "header", ["", "Rs.", "As.", "P.", "Rs.", "As.", "P."], pnum=233, ro=2),
        _trow("d1", "data", ["To Charges", "1,16,090", "5", "7", "", "", ""], pnum=233, ro=3),
        _trow("st1", "subtotal", ["", "", "", "", "1,16,090", "5", "7"], pnum=233, ro=4),
        _trow("d2", "data", ["„ Profit", "", "", "", "57,806", "8", "11"], pnum=233, ro=5),
        _trow("t1", "total", ["Total Rs.", "", "", "", "1,73,896", "14", "6"], pnum=233, ro=6),
        _trow("d3", "data", ["To Dividend", "", "", "", "60,144", "12", "3"], pnum=233, ro=7),
        _trow("d4", "data", ["„ Balance", "", "", "", "45,039", "6", "8"], pnum=233, ro=8),
        _trow("t2", "total", ["Total Rs.", "", "", "", "1,05,184", "2", "11"], pnum=233, ro=9),
        _trow("sh_cr", "subheader", [("Cr.", 7, 1)], pnum=233, ro=10),
        _trow("d5", "data", ["By Balance", "", "", "", "47,377", "10", "0"], pnum=233, ro=11),
        _trow("d6", "data", ["„ Profit", "", "", "", "57,806", "8", "11"], pnum=233, ro=12),
        _trow("t3", "total", ["Total Rs.", "", "", "", "1,05,184", "2", "11"], pnum=233, ro=13),
    ]
    assert validate_tables(p233) == []

    # Negative check: a real 10-Rupee error in Section 1 (`t1`) MUST still fire even when `t3` balances!
    p233_bad = [
        b
        if b["block_id"] != "t1"
        else _trow("t1", "total", ["Total Rs.", "", "", "", "1,73,886", "14", "6"], pnum=233, ro=6)
        for b in p233
    ]
    assert any(it.category == "table_total_mismatch" and it.block_id == "t1" for it in validate_tables(p233_bad))

    # 2. imperial-gazetteer-of-india-vol-04 p. 344: demographic preamble + Income Total + Incidence + Expenditure Total
    p344 = [
        _trow("g04-h", "header", ["", "1880–1.", "1890–1.", "1900–1."], pnum=344, ro=1),
        _trow("g04-m1", "data", ["Number of municipalities", "722", "739", "742"], pnum=344, ro=2),
        _trow("g04-m2", "data", ["Population", "11,830,704", "13,021,109", "13,871,218"], pnum=344, ro=3),
        _trow("g04-sh1", "subheader", ["Income.", "", "", ""], pnum=344, ro=4),
        _trow("g04-i1", "data", ["Taxation", "1,02,17", "1,16,99", "1,67,98"], pnum=344, ro=5),
        _trow("g04-i2", "data", ["Other sources", "26,35", "55,49", "68,57"], pnum=344, ro=6),
        _trow("g04-i3", "data", ["Extraordinary and debt", ". .", "33,32", "21,76"], pnum=344, ro=7),
        _trow("g04-t1", "total", ["Total", "1,28,52", "2,05,80", "2,58,31"], pnum=344, ro=8),
        _trow(
            "g04-inc", "data", ["Incidence of taxation per head", "R. a. p.\n0 13 9", "0 14 4", "1 3 4"], pnum=344, ro=9
        ),
        _trow("g04-sh2", "subheader", ["Expenditure.", "", "", ""], pnum=344, ro=10),
        _trow("g04-e1", "data", ["Ordinary", "1,22,99", "1,89,49", "2,22,47"], pnum=344, ro=11),
        _trow("g04-e2", "data", ["Extraordinary and debt", "3,11", "17,29", "33,55"], pnum=344, ro=12),
        _trow("g04-t2", "total", ["Total", "1,26,10", "2,06,78", "2,56,02"], pnum=344, ro=13),
    ]
    assert validate_tables(p344) == []


def test_averages_subheader_exempts_period_means_while_catching_out_of_range_errors() -> None:
    # recent-economic-developments-punjab-wilson-1910 p. 53
    blocks = [
        _trow("w-h", "header", ["Year ending 31st Dec.", "Wheat.", "Bajra."], pnum=53, ro=1),
        _trow("w-d1", "data", ["1873", "1·80", "1·42"], pnum=53, ro=2),
        _trow("w-d2", "data", ["1897", "3·85", "3·88"], pnum=53, ro=3),
        _trow("w-d3", "data", ["1909", "3·67", "2·52"], pnum=53, ro=4),
        _trow("w-sh", "subheader", ["Averages.", "", ""], pnum=53, ro=5),
        _trow("w-a1", "data", ["Ten years ending 1890", "2·09", "1·86"], pnum=53, ro=6),
        _trow("w-a2", "data", ["Nine years ending 1909", "2·89", "2·42"], pnum=53, ro=7),
        _trow("w-tot", "total", ["Thirty-seven years ending 1909", "2·46", "2·18"], pnum=53, ro=8),
    ]
    assert validate_tables(blocks) == []

    # Out-of-range misread (`24·6` > max `3·85`) still fires!
    bad = [*blocks[:-1], _trow("w-tot", "total", ["Thirty-seven years ending 1909", "24·6", "2·18"], pnum=53, ro=8)]
    assert any(it.category == "table_total_mismatch" for it in validate_tables(bad))


def test_european_decimal_commas_and_multi_subtotal_sections_preserve_indian_lakhs_and_real_errors() -> None:
    # Unambiguous European decimal commas (`0,\d+` and `\d+,\d{4,}`)
    assert parse_colonial_number("0,2144") == pytest.approx(0.2144)
    assert parse_colonial_number("32,311875") == pytest.approx(32.311875)
    assert parse_colonial_number("773,4", decimal_comma=True) == pytest.approx(773.4)
    assert parse_colonial_number("1,481", decimal_comma=True) == pytest.approx(1.481)

    # Indian lakhs & thousands stay untouched when decimal_comma=False
    assert parse_colonial_number("1,05,184") == pytest.approx(105184.0)
    assert parse_colonial_number("26,35") == pytest.approx(2635.0)
    assert parse_colonial_number("1,481") == pytest.approx(1481.0)

    # journey-from-madras-vol-ii p. 334: two independent crop-pair `Total` subtotals + `Dec. of Bush.` European commas
    p334 = [
        _trow("m-h1", "header", ["Kinds.", "Vullams.", "Dec. of Bush.", "Podis.", "Bushels."], pnum=334, ro=1),
        _trow("m-d1", "data", ["Sholum", "8", "0,2144", "4", "10¼"], pnum=334, ro=2),
        _trow("m-d2", "data", ["Avaray", "1½", "0,0402", "1", "2½"], pnum=334, ro=3),
        _trow("m-st1", "subtotal", ["Total", "9½", "0,2546", "5", "12¾"], pnum=334, ro=4),
        _trow("m-d3", "data", ["Cambu", "8", "0,2144", "4", "10¼"], pnum=334, ro=5),
        _trow("m-d4", "data", ["Avaray or Tovary", "1½", "0,0402", "1", "2½"], pnum=334, ro=6),
        _trow("m-st2", "subtotal", ["Total", "9½", "0,2546", "5", "12¾"], pnum=334, ro=7),
        _trow("m-d5", "data", ["Colu", "8", "0,2144", "1½", "3¾"], pnum=334, ro=8),
    ]
    assert validate_tables(p334) == []

    # journey-from-madras-vol-i p. 430: `0,7405 + 0,7405 = 1,481` (`1.4810`) via sibling decimal-comma context
    p430 = [
        _trow("p430-h", "header", ["", "Peck.", "", "Bushels."], pnum=430, ro=1),
        _trow("p430-d1", "data", ["An acre sows of Suja", "0,7405", "- and produces -", "22,213684"], pnum=430, ro=2),
        _trow("p430-d2", "data", ["of pulse", "0,7405", "- - - -", "4,4427"], pnum=430, ro=3),
        _trow("p430-t", "total", ["Total", "1,481", "", "26,655384"], pnum=430, ro=4),
    ]
    assert validate_tables(p430) == []

    # Leave-alone negative check: from-akbar-to-aurangzeb p. 151 real -10 error MUST still fire!
    akbar_p151 = [
        _trow("ak-h", "header", ["Source.", "Season 1638–39."], pnum=151, ro=1),
        _trow("ak-1", "data", ["East Coast", "18,225"], pnum=151, ro=2),
        _trow("ak-2", "data", ["Bengal", "6,700"], pnum=151, ro=3),
        _trow("ak-3", "data", ["Gujarat", "38,883"], pnum=151, ro=4),
        _trow("ak-4", "data", ["Agra", "2,823"], pnum=151, ro=5),
        _trow("ak-5", "data", ["Sind", "..."], pnum=151, ro=6),
        _trow("ak-t", "total", ["", "66,641"], pnum=151, ro=7),
    ]
    ak_items = validate_tables(akbar_p151)
    assert len(ak_items) == 1 and ak_items[0].category == "table_total_mismatch"


def test_endnote_aware_apparatus_parity_suppresses_chapter_endnotes_while_catching_real_mismatches() -> None:
    # history-and-economics-indian-famines-loveday-1914: Chapter I body uses 1, 2 for Appendix B endnotes
    # and (a), (b) for bottom-of-page footnotes; Appendix B `Notes to Chapter I` carries leading `<sup>1</sup>`..`<sup>2</sup>`.
    pages = [
        {"page_number": p, "status": "extracted", "source_page_sha256": f"{p:064x}"} for p in (25, 26, 28, 155, 160)
    ]
    blocks = [
        {
            "block_id": "p0025-b1",
            "page_number": 25,
            "type": "heading",
            "tagged_text": "<sc>CHAPTER I</sc>",
            "plain_text": "CHAPTER I",
        },
        {
            "block_id": "p0026-b1",
            "page_number": 26,
            "type": "body",
            "tagged_text": "Famines before 1770<sup>1</sup> are recorded<sup>a</sup> and compared<sup>b</sup>.",
            "plain_text": "Famines before 17701 are recordeda and comparedb.",
        },
        {
            "block_id": "p0026-fn1",
            "page_number": 26,
            "type": "footnote",
            "note_label": "a",
            "tagged_text": "(<i>a</i>) Report, p. 1.",
            "plain_text": "(a) Report, p. 1.",
        },
        {
            "block_id": "p0026-fn2",
            "page_number": 26,
            "type": "footnote",
            "note_label": "b",
            "tagged_text": "(<i>b</i>) Report, p. 2.",
            "plain_text": "(b) Report, p. 2.",
        },
        {
            "block_id": "p0028-b1",
            "page_number": 28,
            "type": "body",
            "tagged_text": "Aurangzib's relief in 1660<sup>2</sup> was limited (<i>a</i>).",
            "plain_text": "Aurangzib's relief in 16602 was limited (a).",
        },
        {
            "block_id": "p0028-fn1",
            "page_number": 28,
            "type": "footnote",
            "note_label": "a",
            "tagged_text": "(<i>a</i>) Bernier, p. 40.",
            "plain_text": "(a) Bernier, p. 40.",
        },
        {
            "block_id": "p0155-h0",
            "page_number": 155,
            "type": "heading",
            "tagged_text": "<sc>Appendix B</sc>",
            "plain_text": "Appendix B",
        },
        {
            "block_id": "p0155-h1",
            "page_number": 155,
            "type": "heading",
            "tagged_text": "<sc>Notes to Chapter I</sc>",
            "plain_text": "Notes to Chapter I",
        },
        {
            "block_id": "p0155-n1",
            "page_number": 155,
            "type": "body",
            "tagged_text": "<sup>1</sup> 1770 is chosen as a convenient date.",
            "plain_text": "1 1770 is chosen as a convenient date.",
        },
        {
            "block_id": "p0155-n2",
            "page_number": 155,
            "type": "body",
            "tagged_text": "<sup>2</sup> Aurangzib endeavoured to afford relief.",
            "plain_text": "2 Aurangzib endeavoured to afford relief.",
        },
    ]
    assert validate_apparatus_and_integrity(pages, blocks) == []

    # Negative check 1: real missing page footnote `(b)` on p. 26 still fires!
    missing_b = [b for b in blocks if b["block_id"] != "p0026-fn2"]
    assert any(
        it.category == "footnote_marker_mismatch" and it.page_number == 26
        for it in validate_apparatus_and_integrity(pages, missing_b)
    )

    # Negative check 2: orphan numbered footnote with no inline callout (remarks-1804 style) still fires!
    orphan_num = [
        *blocks,
        {
            "block_id": "p0160-fn8",
            "page_number": 160,
            "type": "footnote",
            "note_label": "8",
            "tagged_text": "<sup>8</sup> Orphan note.",
            "plain_text": "8 Orphan note.",
        },
    ]
    assert any(
        it.category == "footnote_marker_mismatch" and it.page_number == 160
        for it in validate_apparatus_and_integrity(pages, orphan_num)
    )


def test_orthographic_drift_exempts_index_toc_quotes_and_biblio_citations_while_catching_author_prose() -> None:
    established = [
        {
            "block_id": f"p000{i}-b1",
            "page_number": i,
            "type": "body",
            "plain_text": "Under the Ancien Régime, King Rāmapāla of Gauḍa studied the Rāmacarita and Sāhitya Patrikā.",
        }
        for i in range(1, 6)
    ]
    exempt_blocks = [
        # Morison p. 255 index_entry
        {
            "block_id": "p0255-b39",
            "page_number": 255,
            "type": "index_entry",
            "plain_text": "Babeau, Mons. A., author of “Le Village sous l’Ancien Regime,” 35, 36, 37",
        },
        # Palas p. 86 publisher series toc_entry
        {
            "block_id": "p0086-b16",
            "page_number": 86,
            "type": "toc_entry",
            "plain_text": "I. Ramacarita by Sandhyakara Nandi.—Edited by H. Shastri. (Price Rs. 2)",
        },
        # Early History p. 397 & Palas p. 62 direct quoted passages
        {
            "block_id": "p0397-b07",
            "page_number": 397,
            "type": "footnote",
            "plain_text": "2 ‘The five Gaudas or “five Indies”, viz. Gauda (Bengal) and Mithilā.’",
        },
        {
            "block_id": "p0062-b13",
            "page_number": 62,
            "type": "footnote",
            "plain_text": "2 Mem. A.S.B., Vol III, p. 50. Translated by Mr. Maitra. ‘‘ A King sought the protection of Ramapala in order to save himself.’’",
        },
        # Palas p. 31 bibliographic citation footnote
        {
            "block_id": "p0031-b07",
            "page_number": 31,
            "type": "footnote",
            "plain_text": "1 Vaṅgiya Sahitya-parishad-Patrika, Vol. XV, p. 13.",
        },
    ]
    assert validate_scripts_and_orthography([*established, *exempt_blocks], declared_scripts=["Latin"]) == []

    # Negative check: unquoted intra-author prose ASCII-folding STILL fires!
    author_drop = [
        *established,
        {"block_id": "p0090-b1", "page_number": 90, "type": "body", "plain_text": "Later King Ramapala marched east."},
    ]
    drift = validate_scripts_and_orthography(author_drop, declared_scripts=["Latin"])
    assert len(drift) == 1 and drift[0].category == "orthographic_diacritic_drift" and drift[0].page_number == 90


def test_benchmark_pack_tier_and_exam_line_wrap_hyphen_diagnostic(tmp_path: Path) -> None:
    # 1. maintenance.py: exam-v1 / benchmarks pack with experiment run is `benchmark`, not `canary_only`
    repo = setup_mini_repo(tmp_path)
    (repo.root / "benchmarks" / "exam").mkdir(parents=True, exist_ok=True)
    atomic_write_json(
        repo.root / "benchmarks" / "exam" / "exam.json",
        {"version": "exam-v1", "pages": []},
    )
    cfg = BookConfig(
        book_id="exam-v1",
        title="Akshara Hard-Page Exam v1",
        authors=["Various"],
        collection="general-heritage",
        source_pdf="sources/exam-v1.pdf",
    )
    cfg.save(paths=repo)
    exp_dir = repo.run_dir("exam-v1", "exam-probe", kind="experiment")
    atomic_write_json(exp_dir / "ir" / "blocks.json", {"version": "block-ir-v2", "pages": [], "blocks": []})

    status = build_catalog_status(paths=repo, write_markdown=False)
    exam_row = next(b for b in status["books"] if b["book_id"] == "exam-v1")
    assert exam_row["edition_tier"] == "benchmark"
    assert "--kind canonical --batch" not in exam_row["next_action"]
    assert status["portfolio"]["compiled_editions"] == 0

    # 2. qa/exam.py: informational `line_wrap_hyphen_count` & `line_wrap_hyphen_mismatch_rate` without altering METRICS
    assert len(METRICS) == 8
    ref_blocks = [{"type": "body", "text": "the <i>bar-ámad-</i>\n<i>navisán</i> and neces-\nsities"}]
    good_cand = [{"type": "body", "text": "the <i>bar-ámad-navisán</i> and necessities"}]
    bad_cand = [{"type": "body", "text": "the <i>bar-ámadnavisán</i> and neces-sities"}]
    assert score_page(ref_blocks, good_cand)["character_error_rate"][0] == 0
    assert score_page(ref_blocks, bad_cand)["character_error_rate"][0] == 0

    mini_exam = tmp_path / "mini_exam"
    (mini_exam / "references").mkdir(parents=True)
    (mini_exam / "outputs" / "good").mkdir(parents=True)
    (mini_exam / "outputs" / "bad").mkdir(parents=True)
    atomic_write_json(
        mini_exam / "exam.json",
        {
            "version": "exam-v1",
            "pages": [
                {
                    "id": "p1",
                    "set": "tuning",
                    "classes": ["diacritics_ligatures"],
                    "reference": "references/p1.json",
                    "scan": {"page": 1, "page_count": 1},
                }
            ],
        },
    )
    atomic_write_json(
        mini_exam / "references" / "p1.json", {"id": "p1", "status": "human_verified", "blocks": ref_blocks}
    )
    atomic_write_json(mini_exam / "outputs" / "good" / "p1.json", {"blocks": good_cand})
    atomic_write_json(mini_exam / "outputs" / "bad" / "p1.json", {"blocks": bad_cand})

    good_card = score_candidate(mini_exam, "good")
    bad_card = score_candidate(mini_exam, "bad")
    assert good_card["line_wrap_hyphen_count"] == 2
    assert good_card["line_wrap_hyphen_mismatch_rate"] == 0.0
    assert bad_card["line_wrap_hyphen_count"] == 2
    assert bad_card["line_wrap_hyphen_mismatch_rate"] == 1.0

    # Existing baseline without `line_wrap_hyphen_*` fields still passes `find_regressions` cleanly!
    legacy_baseline = json.loads(json.dumps(good_card))
    legacy_baseline.pop("line_wrap_hyphen_count", None)
    legacy_baseline.pop("line_wrap_hyphen_mismatch_rate", None)
    assert find_regressions(good_card, legacy_baseline) == []


def test_all_causes_additive_vs_mean_and_per_col_average_subheaders() -> None:
    # 1. Additive "All causes" sum row (imperial-gazetteer-of-india-vol-01-descriptive p. 560)
    # must NOT be exempted as a mean summary, whereas "All ages" (p. 553) and intensive
    # "All four districts" excess percentage (india-at-the-death-of-akbar p. 149) stay exempt.
    p560 = [
        _trow(
            "p0560-b0006", "header", ["Cause of death.", "Bengal.", "Assam.", "Bombay.", "All India."], pnum=560, ro=1
        ),
        _trow("p0560-b0007", "data", ["Cholera", "2·9", "3·7", "1·5", "2·0"], pnum=560, ro=2),
        _trow("p0560-b0008", "data", ["Small-pox", "0·2", "0·7", "0·2", "0·3"], pnum=560, ro=3),
        _trow("p0560-b0009", "data", ["Fevers", "23·3", "18·0", "21·5", "20·3"], pnum=560, ro=4),
        _trow("p0560-b0010", "data", ["Dysentery and diarrhoea", "5·0", "3·1", "1·8", "1·1"], pnum=560, ro=5),
        _trow("p0560-b0011", "data", ["All other causes", "0·7", "5·9", "5·4", "6·4"], pnum=560, ro=6),
        _trow("p0560-b0012", "total", ["All causes", "32·1", "31·4", "30·4", "30·1"], pnum=560, ro=7),
    ]
    assert validate_tables(p560) == []
    corrupt_p560 = [
        b
        if b["block_id"] != "p0560-b0012"
        else _trow("p0560-b0012", "total", ["All causes", "20·0", "31·4", "30·4", "30·1"], pnum=560, ro=7)
        for b in p560
    ]
    assert any(
        e.category == "table_total_mismatch" and e.block_id == "p0560-b0012" for e in validate_tables(corrupt_p560)
    )

    p553_mean = [
        _trow("p0553-h1", "header", ["Age.", "India M.", "India F.", "England M."], pnum=553, ro=1),
        _trow("p0553-d1", "data", ["Under 5", "128.8", "112.3", "61.5"], pnum=553, ro=2),
        _trow("p0553-d2", "data", ["5—", "18.5", "18.9", "5.3"], pnum=553, ro=3),
        _trow("p0553-d3", "data", ["10—", "11.1", "14.0", "2.9"], pnum=553, ro=4),
        _trow("p0553-tot", "total", ["All ages . .", "40.6", "38.6", "18.0"], pnum=553, ro=5),
    ]
    assert not any(e.category == "table_total_mismatch" for e in validate_tables(p553_mean))

    akbar_pct = [
        _trow("ak-h1", "header", ["District.", "Excess percentage of Akbar's Revenue."], pnum=149, ro=1),
        _trow("ak-d1", "data", ["Saharanpur", "112"], pnum=149, ro=2),
        _trow("ak-d2", "data", ["Muzaffarnagar", "99"], pnum=149, ro=3),
        _trow("ak-d3", "data", ["Meerut", "88"], pnum=149, ro=4),
        _trow("ak-d4", "data", ["Bulandshahr", "86"], pnum=149, ro=5),
        _trow("ak-tot", "total", ["All four districts", "96"], pnum=149, ro=6),
    ]
    assert validate_tables(akbar_pct) == []

    # 2. Per-column "Average." subheader (naoroji-1887 p. 439): only cols {2, 4} are averages;
    # sum cols {1, 3, 5} MUST remain strictly verified! Plus "Rough average." (p. 196) & negative wilson-1910 p. 53.
    p439 = [
        _trow(
            "p0439-b0003",
            "header",
            ["Districts.", "Acres.", "Per Acre.", "Total quantity.", "Price per Re. 1.", "Total value."],
            pnum=439,
            ro=1,
        ),
        _trow("p0439-b0005", "data", ["1", "57,500", "645", "37,087,500", "72", "515,104"], pnum=439, ro=2),
        _trow("p0439-b0006", "data", ["2", "101,184", "* 620", "62,734,080", "71·65", "875,562"], pnum=439, ro=3),
        _trow("p0439-b0007", "data", ["3", "119,935", "* 680", "81,555,800", "72·34", "11,27,395"], pnum=439, ro=4),
        _trow("p0439-b0037", "subheader", ["", "", "Average.", "", "Average.", ""], pnum=439, ro=5),
        _trow(
            "p0439-b0038",
            "total",
            ["Total......", "278,619", "645", "181,377,380", "72·00", "25,18,061"],
            pnum=439,
            ro=6,
        ),
    ]
    assert validate_tables(p439) == []
    bad_p439_variants: tuple[list[str | tuple[str, int, int]], ...] = (
        ["Total......", "100,000", "645", "181,377,380", "72·00", "25,18,061"],
        ["Total......", "278,619", "645", "80,000,000", "72·00", "25,18,061"],
        ["Total......", "278,619", "645", "181,377,380", "72·00", "9,00,000"],
    )
    for bad_col_cells in bad_p439_variants:
        corrupt = [
            b if b["block_id"] != "p0439-b0038" else _trow("p0439-b0038", "total", bad_col_cells, pnum=439, ro=6)
            for b in p439
        ]
        assert any(
            e.category == "table_total_mismatch" and e.block_id == "p0439-b0038" for e in validate_tables(corrupt)
        )

    p196 = [
        _trow("p0196-b0003", "header", ["No.", "Districts.", "Bajri.", "Sathi.", "Kupas."], pnum=196, ro=1),
        _trow("p0196-b0005", "data", ["X.", "Prant of Husore", "", "1,020", ""], pnum=196, ro=2),
        _trow("p0196-b0006", "data", ["", "Morassa", "680", "", ""], pnum=196, ro=3),
        _trow("p0196-b0007", "data", ["106", "Dushkroee", "1,700", "1,360", "410"], pnum=196, ro=4),
        _trow("p0196-b0008", "data", ["XI.", "Dholka", "270", "410", "200"], pnum=196, ro=5),
        _trow("p0196-b0009", "total", ["", "Rough average.", "924", "912", "305"], pnum=196, ro=6),
    ]
    assert validate_tables(p196) == []

    wilson_p53 = [
        _trow("w-h", "header", ["Year ending 31st Dec.", "Wheat.", "Bajra.", "Gram.", "Jawar."], pnum=53, ro=1),
        _trow("w-sh", "subheader", ["Averages.", "", "", "", ""], pnum=53, ro=2),
        _trow("w-d1", "data", ["Eight years ending 1880", "2·09", "1·82", "1·72", "1·73"], pnum=53, ro=3),
        _trow("w-d2", "data", ["Ten years ending 1890", "2·09", "1·86", "1·59", "1·61"], pnum=53, ro=4),
        _trow("w-d3", "data", ["Ten years ending 1900", "2·73", "2·56", "2·27", "2·25"], pnum=53, ro=5),
        _trow("w-tot", "total", ["Thirty-seven years ending 1909", "2·46", "2·18", "1·99", "1·93"], pnum=53, ro=6),
    ]
    assert validate_tables(wilson_p53) == []

    # 3. Compound GBP_s_d mean summary (poverty-and-un-british-rule p. 85)
    pov_p85 = [
        _trow(
            "p0085-b0013",
            "header",
            ["Years.", "£", "s.", "d.", "Years.", "£", "s.", "d.", "Years.", "£", "s.", "d."],
            pnum=85,
            ro=1,
        ),
        _trow(
            "p0085-b0014",
            "data",
            ["1855", "3", "3", "0", "1860", "3", "18", "2", "1865", "3", "16", "2"],
            pnum=85,
            ro=2,
        ),
        _trow(
            "p0085-b0015",
            "data",
            ["1856", "3", "11", "8", "1861", "3", "16", "2", "1866", "3", "16", "4"],
            pnum=85,
            ro=3,
        ),
        _trow(
            "p0085-b0016",
            "data",
            ["1857", "3", "15", "3", "1862", "3", "18", "8", "1867", "3", "19", "1"],
            pnum=85,
            ro=4,
        ),
        _trow(
            "p0085-b0017", "data", ["1858", "3", "11", "7", "1863", "4", "0", "6", "1868", "3", "6", "1"], pnum=85, ro=5
        ),
        _trow(
            "p0085-b0018",
            "data",
            ["1859", "3", "13", "6", "1864", "3", "9", "8", "1869", "3", "7", "11"],
            pnum=85,
            ro=6,
        ),
        _trow("p0085-b0019", "data", ["", "", "", "", "", "", "", "", "1870", "3", "6", "6"], pnum=85, ro=7),
        _trow(
            "p0085-b0020",
            "total",
            ["Average.", "3", "11", "0", "Average.", "3", "16", "7", "Average.", "3", "12", "0"],
            pnum=85,
            ro=8,
        ),
    ]
    assert validate_tables(pov_p85) == []
    pov_out_of_range = [
        b
        if b["block_id"] != "p0085-b0020"
        else _trow(
            "p0085-b0020",
            "total",
            ["Average.", "99", "0", "0", "Average.", "3", "16", "7", "Average.", "3", "12", "0"],
            pnum=85,
            ro=8,
        )
        for b in pov_p85
    ]
    assert any(
        e.category == "table_total_mismatch" and e.block_id == "p0085-b0020" for e in validate_tables(pov_out_of_range)
    )
    pov_as_total = [
        b
        if b["block_id"] != "p0085-b0020"
        else _trow(
            "p0085-b0020",
            "total",
            ["Total.", "3", "11", "0", "Total.", "3", "16", "7", "Total.", "3", "12", "0"],
            pnum=85,
            ro=8,
        )
        for b in pov_p85
    ]
    assert any(
        e.category == "table_total_mismatch" and e.block_id == "p0085-b0020" for e in validate_tables(pov_as_total)
    )

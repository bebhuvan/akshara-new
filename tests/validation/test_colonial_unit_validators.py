"""Validation tests for colonial accounting units, agrarian measures, Scripts, and table padding."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.core.scripts import normalize_declared_scripts, script_of_codepoint
from akshara.extraction.normalize import normalize_wire_page
from akshara.source.sideways_table import detect_sideways_orientation
from akshara.validation.scripts_and_orthography import validate_scripts_and_orthography
from akshara.validation.tables import (
    parse_colonial_number,
    validate_tables,
)


def test_tables_carried_over_brought_forward_and_compound_colonial_units() -> None:
    def _row(bid: str, pnum: int, role: str, cols: list[str]) -> dict:
        return {
            "block_id": bid,
            "page_number": pnum,
            "type": "table_row",
            "table_role": role,
            "bbox": [50, 100, 950, 130],
            "cells": [{"text": c, "plain_text": c, "tagged_text": c, "colspan": 1, "rowspan": 1} for c in cols],
            "plain_text": " | ".join(cols),
            "tagged_text": " | ".join(cols),
        }

    # 1. Carried over + Brought forward across page break must NOT double count 300
    multi_page = [
        _row("r1", 1, "header", ["District", "Revenue"]),
        _row("r2", 1, "data", ["Burdwan", "100"]),
        _row("r3", 1, "data", ["Nadia", "200"]),
        _row("r4", 1, "subtotal", ["Carried over", "300"]),
        _row("r5", 2, "subtotal", ["Brought forward", "300"]),
        _row("r6", 2, "data", ["Dacca", "400"]),
        _row("r7", 2, "total", ["Total", "700"]),
    ]
    assert validate_tables(multi_page) == []

    # 2. Compound weights (Mds/Srs/Ch 1:40:16) and Bengal land (Bighas/Kathas/Chhataks 1:20:16)
    mds_table = [
        _row("m1", 1, "header", ["Crop", "Mds.", "Srs.", "Ch.", "Bighas", "Kathas", "Ch."]),
        _row("m2", 1, "data", ["Rice", "1", "25", "10", "2", "15", "12"]),
        _row("m3", 1, "data", ["Wheat", "2", "30", "12", "1", "10", "8"]),
        _row("m4", 1, "total", ["Total", "4", "16", "6", "4", "6", "4"]),
    ]
    assert validate_tables(mds_table) == []

    # 3. Bengali numerals and currency fraction signs
    assert parse_colonial_number("১,২৩,৪৫৬") == 123456.0
    assert parse_colonial_number("৴") == 1 / 16.0
    assert parse_colonial_number("৷৷") == 0.5
    assert parse_colonial_number("৫৷৷") == 5.5
    assert parse_colonial_number("১২৷৴") == 12.0 + 5 / 16.0


def test_modi_script_and_wilson_declared_scripts() -> None:
    assert script_of_codepoint(0x1160E) == "modi"
    assert normalize_declared_scripts(["Latin", "Devanagari", "Modi"]) == frozenset()
    modi_word = "\U0001160e\U0001163f\U00011626\U00011632"
    blocks = [
        {"block_id": "b1", "page_number": 10, "type": "paragraph", "tagged_text": modi_word, "plain_text": modi_word}
    ]
    assert validate_scripts_and_orthography(blocks, declared_scripts=["Latin", "Devanagari", "Modi"]) == []

    wilson = BookConfig.load("glossary-judicial-revenue-terms-wilson-1855", paths=RepoPaths.from_root())
    for required in ("Oriya", "Telugu", "Tamil", "Kannada", "Malayalam", "Modi"):
        assert required in wilson.declared_scripts


def test_pre_decimal_buchanan_agrarian_and_weight_validators() -> None:
    def _row(bid: str, role: str, cols: list[str]) -> dict:
        return {
            "block_id": bid,
            "page_number": 1,
            "type": "table_row",
            "table_role": role,
            "bbox": [50, 100, 950, 130],
            "cells": [{"text": c, "plain_text": c, "tagged_text": c, "colspan": 1, "rowspan": 1} for c in cols],
            "plain_text": " | ".join(cols),
            "tagged_text": " | ".join(cols),
        }

    # 1 Candy = 20 Maunds = 40 Seers; 1 Mudy = 40 Hanies; 1 Acre = 40 Guntas = 16 Anas
    ok_rows = [
        _row("r1", "header", ["District", "Candies", "Maunds", "Seers", "Mudies", "Hanies", "Acres", "Guntas", "Anas"]),
        _row("r2", "data", ["Mangalore", "1", "15", "30", "2", "35", "4", "25", "10"]),
        _row("r3", "data", ["Bantwal", "2", "10", "20", "1", "20", "3", "20", "8"]),
        _row("r4", "total", ["Total", "4", "6", "10", "4", "15", "8", "6", "2"]),
    ]
    assert validate_tables(ok_rows) == []

    # Preserve Law D22: a real 1-Mudy discrepancy still surfaces a table_total_mismatch without rewriting digits
    bad_rows = [
        _row("r1", "header", ["District", "Mudies", "Hanies"]),
        _row("r2", "data", ["A", "2", "35"]),
        _row("r3", "data", ["B", "1", "20"]),
        _row("r4", "total", ["Total", "5", "15"]),
    ]
    bad_items = validate_tables(bad_rows)
    assert len(bad_items) == 1
    assert bad_items[0].category == "table_total_mismatch"


def test_table_run_width_padding_and_sideways_halfwidth_footer_guard(tmp_path: Path) -> None:
    wire = {
        "printed_folio": "290",
        "page_orientation": "upright",
        "warning_codes": [],
        "blocks": [
            {
                "type": "table_row",
                "table_role": "header",
                "bbox": [190, 90, 990, 130],
                "text": "R. 1,000 | R. 2,000",
                "cells": [{"text": "R. 1,000", "colspan": 2}, {"text": "R. 2,000", "colspan": 2}],
            },
            {
                "type": "table_row",
                "table_role": "subheader",
                "bbox": [90, 140, 300, 165],
                "text": "Dept. :",
                "cells": [{"text": "Dept. :"}],
            },
            {
                "type": "table_row",
                "table_role": "data",
                "bbox": [90, 170, 990, 200],
                "text": "Europeans }\nEurasians | 10 | 20 | 30 | 40",
                "cells": [
                    {"text": "Europeans }\nEurasians"},
                    {"text": "10"},
                    {"text": "20"},
                    {"text": "30"},
                    {"text": "40"},
                ],
            },
            {
                "type": "table_row",
                "table_role": "data",
                "bbox": [90, 205, 990, 235],
                "text": "Natives | 1 | 2 | 3 | 4",
                "cells": [{"text": "Natives"}, {"text": "1"}, {"text": "2"}, {"text": "3"}, {"text": "4"}],
            },
        ],
    }
    _, blocks = normalize_wire_page(wire, page_number=1, page_count=1, source_page_sha256="c")
    assert [c["plain_text"] for c in blocks[0]["cells"]] == ["", "R. 1,000", "R. 2,000"]
    assert len(blocks[1]["cells"]) == 5 and blocks[1]["cells"][0]["plain_text"] == "Dept. :"
    assert blocks[2]["cells"][0]["plain_text"] == "Europeans\nEurasians"

    # Portrait sideways leaf (rotated_ccw_90): full-width top rule (>45% height in rotated view) at left interior
    # vs half-width (38%) dense footer summary bars near right interior must still pick rotated_ccw_90.
    img = Image.new("L", (400, 600), 252)
    draw = ImageDraw.Draw(img)
    draw.rectangle((70, 60, 73, 540), fill=30)  # full-width header rule at top when rotated -90
    draw.rectangle((105, 60, 108, 540), fill=30)  # full-width subheader rule at top when rotated -90
    draw.rectangle((60, 420, 250, 520), fill=55)  # left stub ink
    for rx in range(290, 338, 8):  # heavy right-side summary lines spanning 40% of width (under 45%)
        draw.rectangle((rx, 180, rx + 2, 420), fill=35)
    p = tmp_path / "broadside_halfwidth_footer.png"
    img.save(p)
    assert detect_sideways_orientation(p) == "rotated_ccw_90"

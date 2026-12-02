"""Validator tests for singleton accent-fleck bleed-through detection and HMSO bluebook tables."""

from __future__ import annotations

from akshara.extraction.hotspot_verifier import (
    compute_singleton_accent_flecks,
)


def test_singleton_accent_fleck_detector_catches_bleed_through_not_french_loanwords() -> None:
    blocks_by_page = {
        1: [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "type": "body",
                "plain_text": "The caste system and caste rules shaped every caste council, playing a key role, role, role.",
            }
        ],
        2: [
            {
                "block_id": "p0002-b0001",
                "page_number": 2,
                "type": "body",
                "plain_text": "Hidden tendencies of cáste exclusiveness played a prominent rôle.",
            }
        ],
    }
    flecks = compute_singleton_accent_flecks(blocks_by_page)
    assert len(flecks) == 1
    assert flecks[0]["extracted_word"] == "cáste"
    assert flecks[0]["bare_candidate"] == "caste"
    assert flecks[0]["block_id"] == "p0002-b0001"


def test_hmso_bluebook_apparatus_fractions_and_table_self_consistency() -> None:
    from akshara.compiler.ast_tables import normalize_ast_table_columns as _normalize_ast_table_columns
    from akshara.compiler.book_ast import _clean_toc_display_title
    from akshara.core.tags import parse_tagged_text
    from akshara.extraction.hotspot_verifier import compute_table_row_internal_disagreements
    from akshara.extraction.normalize import upgrade_colonial_table_blocks
    from akshara.validation.apparatus_and_integrity import validate_apparatus_and_integrity
    from akshara.validation.tables import parse_colonial_number

    # 1. Mixed fractions preserve space so plain_text & numeric parsing never concatenate `72` + `1/2` -> `721/2`
    ct, cp, _ = parse_tagged_text("35 to 72<sup>1</sup>/<sub>2</sub> and 123<three-sevenths>3/7</three-sevenths> lbs.")
    assert cp == "35 to 72 1/2 and 123 3/7 lbs."
    assert "72 <sup>1</sup>/<sub>2</sub>" in ct
    assert "123 <sup>3</sup>/<sub>7</sub>" in ct
    assert parse_colonial_number("72 1/2") == 72.5

    # 2. HMSO TOC spaced-hyphen leaders strip cleanly
    assert _clean_toc_display_title("Chapter II.—The Production of Opium in India - - -") == (
        "Chapter II.—The Production of Opium in India"
    )

    # 3. HMSO parenthesized italic table-cell callouts `(<i>a</i>)` + shared prose callouts `['1', '1', '1']` -> `['1']`
    pages = [{"page_number": 1, "status": "extracted"}, {"page_number": 2, "status": "extracted"}]
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "tagged_text": "Notification No. 4071<sup>1</sup> and No. 6908A<sup>1</sup> and Defence Act<sup>1</sup>.",
            "plain_text": "Notification No. 40711 and No. 6908A1 and Defence Act1.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 2,
            "type": "footnote",
            "note_label": "1",
            "tagged_text": "<sup>1</sup> See Appendix.",
            "plain_text": "1 See Appendix.",
            "style_spans": [],
        },
        {
            "block_id": "p0002-b0001",
            "page_number": 2,
            "reading_order": 1,
            "type": "table_row",
            "table_role": "data",
            "tagged_text": "Madras - - - | 6 (<i>a</i>) and 1 (<i>b</i>) | 3 (<i>a</i>) and 1 (<i>b</i>)",
            "plain_text": "Madras - - - | 6 (a) and 1 (b) | 3 (a) and 1 (b)",
            "style_spans": [],
            "cells": [
                {"text": "Madras - - -", "plain_text": "Madras - - -", "colspan": 1, "rowspan": 1},
                {"text": "6 (<i>a</i>) and 1 (<i>b</i>)", "plain_text": "6 (a) and 1 (b)", "colspan": 1, "rowspan": 1},
                {"text": "3 (<i>a</i>) and 1 (<i>b</i>)", "plain_text": "3 (a) and 1 (b)", "colspan": 1, "rowspan": 1},
            ],
        },
        {
            "block_id": "p0002-b0002",
            "page_number": 2,
            "reading_order": 2,
            "type": "footnote",
            "note_label": "a",
            "tagged_text": "(<i>a</i>) Ganjam, Vizagapatam, Godavari.",
            "plain_text": "(a) Ganjam, Vizagapatam, Godavari.",
            "style_spans": [],
        },
        {
            "block_id": "p0002-b0003",
            "page_number": 2,
            "reading_order": 3,
            "type": "footnote",
            "note_label": "b",
            "tagged_text": "(<i>b</i>) Rest of the Province.",
            "plain_text": "(b) Rest of the Province.",
            "style_spans": [],
        },
    ]
    upgraded = upgrade_colonial_table_blocks(blocks)
    assert "<sup>(a)</sup>" in upgraded[2]["cells"][1]["text"]
    items = validate_apparatus_and_integrity(pages, upgraded)
    assert items == []

    # 4. Internal table_row disagreement (`191,714` in tagged_text vs `1917,714` in cells) is caught at $0
    diffs = compute_table_row_internal_disagreements(
        {
            12: [
                {
                    "block_id": "p0012-b0015",
                    "page_number": 12,
                    "type": "table_row",
                    "tagged_text": "1907–08 | - | 191,714 | 1915–16 | - | 10,568",
                    "cells": [
                        {"text": "1907–08"},
                        {"text": "—"},
                        {"text": "1917,714"},
                        {"text": "1915–16"},
                        {"text": "—"},
                        {"text": "10,568"},
                    ],
                }
            ]
        }
    )
    assert len(diffs) == 1
    assert diffs[0]["block_id"] == "p0012-b0015"

    # 5. Pure leader-hyphen spacer columns drop cleanly from 2-up HMSO tables
    tbl_node = {
        "column_count": 6,
        "header_rows": [
            {
                "cells": [
                    {"plain_text": "Year.", "colspan": 1},
                    {"plain_text": "", "colspan": 1},
                    {"plain_text": "Chests", "colspan": 1},
                    {"plain_text": "Year.", "colspan": 1},
                    {"plain_text": "—", "colspan": 1},
                    {"plain_text": "Chests", "colspan": 1},
                ]
            }
        ],
        "body_rows": [
            {
                "cells": [
                    {"plain_text": "1905–06", "colspan": 1},
                    {"plain_text": "—", "colspan": 1},
                    {"plain_text": "5,635", "colspan": 1},
                    {"plain_text": "1912–13", "colspan": 1},
                    {"plain_text": "-", "colspan": 1},
                    {"plain_text": "9,947", "colspan": 1},
                ]
            }
        ],
    }
    _normalize_ast_table_columns(tbl_node)
    assert tbl_node["column_count"] == 4
    assert [c["plain_text"] for c in tbl_node["body_rows"][0]["cells"]] == ["1905–06", "5,635", "1912–13", "9,947"]

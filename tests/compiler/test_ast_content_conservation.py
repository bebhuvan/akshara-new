"""Every extracted block reaches the BookAST (AGENTS.md §C2): table titles and figures held for a sentence.

Each case is a minimal copy of real blocks from a published book; ids and text as extracted.
"""

from __future__ import annotations

from typing import Any

from akshara.compiler.book_ast import build_book_ast
from akshara.core.config import BookConfig
from akshara.validation.assembly_integrity import find_content_blocks_missing_from_ast


def _blk(bid: str, page: int, order: int, btype: str, text: str, bbox: list[int], **extra: Any) -> dict[str, Any]:
    blk = {
        "block_id": bid,
        "page_number": page,
        "reading_order": order,
        "type": btype,
        "bbox": bbox,
        "tagged_text": text,
        "plain_text": text.replace("<i>", "").replace("</i>", ""),
        "style_spans": [],
        "heading_level": 2 if btype == "heading" else None,
        "note_label": None,
        "continues_from_prev": extra.pop("continues_from_prev", False),
        "continues_to_next": False,
        "table_role": extra.pop("role", "data" if btype == "table_row" else None),
        "cells": None,
    }
    if btype == "table_row":
        parts = [p.strip() for p in text.split("|")]
        blk["cells"] = [{"text": p, "plain_text": p, "colspan": 1, "rowspan": 1} for p in parts]
    blk.update(extra)
    return blk


def _build(blocks: list[dict[str, Any]], pages: list[int]) -> dict[str, Any]:
    cfg = BookConfig(
        book_id="conservation-test",
        title="Conservation Test",
        authors=["Test"],
        publication_year=1908,
        collection="indian-economic-history",
    )
    env = {
        "version": "block-ir-v2",
        "book_id": cfg.book_id,
        "run_id": "r1",
        "source_pdf_sha256": "a" * 64,
        "page_count": max(pages),
        "pages": [
            {
                "page_number": p,
                "status": "extracted",
                "printed_folio": str(p),
                "page_orientation": "upright",
                "source_page_sha256": f"{p % 10}" * 64,
                "warning_codes": [],
            }
            for p in range(1, max(pages) + 1)
        ],
        "blocks": blocks,
    }
    ast_doc = build_book_ast(cfg, env)
    assert find_content_blocks_missing_from_ast(ast_doc, blocks) == []
    return ast_doc


def _nodes(ast_doc: dict[str, Any]) -> list[dict[str, Any]]:
    return [n for sec in ast_doc["sections"] for n in sec["nodes"] if n["kind"] != "page_anchor"]


def test_two_titles_above_one_table_are_both_kept() -> None:
    # imperial-gazetteer-of-india-vol-04-administrative p. 314: "TABLE III. Excise" was overwritten by
    # "(In lakhs of rupees)", and likewise "TABLE IV. Customs".
    blocks = [
        _blk("p0001-b0001", 1, 1, "heading", "Chapter I", [50, 40, 900, 70]),
        _blk("p0001-b0004", 1, 2, "table_caption", "TABLE III. Excise", [300, 100, 700, 120]),
        _blk("p0001-b0005", 1, 3, "table_caption", "(In lakhs of rupees)", [350, 125, 650, 140]),
        _blk("p0001-b0006", 1, 4, "table_row", " | 1860-1. | 1870-1. | 1880-1.", [50, 150, 950, 170], role="header"),
        _blk("p0001-b0007", 1, 5, "table_row", "Intoxicating liquors . . | 91 | 1,56 | 2,12", [50, 175, 950, 190]),
        _blk("p0001-b0008", 1, 6, "table_row", "Opium and its preparations | 16 | 36 | 74", [50, 195, 950, 210]),
        _blk("p0001-b0014", 1, 7, "table_caption", "TABLE IV. Customs", [300, 300, 700, 320]),
        _blk("p0001-b0015", 1, 8, "table_caption", "(In lakhs of rupees)", [350, 325, 650, 340]),
        _blk("p0001-b0016", 1, 9, "table_row", " | 1892-3. | 1894-5. | 1897-8.", [50, 350, 950, 370], role="header"),
        _blk("p0001-b0019", 1, 10, "table_row", "Liquors . . . . | 60 | 61 | 66", [50, 375, 950, 390]),
        _blk("p0001-b0020", 1, 11, "table_row", "Petroleum . . . . | 20 | * | *", [50, 395, 950, 410]),
    ]
    tables = [n for n in _nodes(_build(blocks, [1])) if n["kind"] == "table"]
    assert [t["caption_tagged"] for t in tables] == [
        "TABLE III. Excise — (In lakhs of rupees)",
        "TABLE IV. Customs — (In lakhs of rupees)",
    ]


def test_title_above_a_genealogical_tree_becomes_the_figure_caption() -> None:
    # imperial-gazetteer-of-india-vol-02-historical p. 410: each family tree is an illustration with its
    # "Table I ..." title above it; the titles never reached the book.
    blocks = [
        _blk("p0001-b0005", 1, 1, "heading", "TABLES OF DELHI KINGS, 1206–1526", [200, 60, 800, 80]),
        _blk("p0001-b0006", 1, 2, "table_caption", "Table I\nMuʿizzī Slave Kings, 1206–90", [300, 90, 700, 120]),
        _blk(
            "p0001-b0007",
            1,
            3,
            "illustration",
            "Genealogical tree diagram of the Muʿizzī Slave Kings",
            [60, 130, 940, 450],
        ),
        _blk("p0001-b0008", 1, 4, "table_caption", "Table II\nKhaljī Kings of Delhi, 1290–1320", [300, 470, 700, 500]),
        _blk("p0001-b0009", 1, 5, "illustration", "Genealogical tree diagram of the Khaljī Kings", [60, 510, 940, 850]),
    ]
    figures = [n for n in _nodes(_build(blocks, [1])) if n["kind"] == "figure"]
    assert [f["caption_plain"] for f in figures] == [
        "Table I Muʿizzī Slave Kings, 1206–90",
        "Table II Khaljī Kings of Delhi, 1290–1320",
    ]


def test_title_with_no_table_after_it_is_published_in_place() -> None:
    # economic-life-bengal-district-faridpur-1916 p. 160: a scan-checked correction typed this closing sentence
    # as a table title; it follows the table, so no table consumed it and it vanished. A title left at the end
    # of a section, or followed by prose, is published where it stands.
    blocks = [
        _blk("p0001-b0001", 1, 1, "heading", "Indebtedness", [50, 40, 900, 70]),
        _blk(
            "p0001-b0003", 1, 2, "table_caption", "(b) Proportion per cent. of Families Indebted", [200, 80, 800, 100]
        ),
        _blk(
            "p0001-b0004",
            1,
            3,
            "table_row",
            "Amongst | free from debt. | indebted.",
            [50, 110, 950, 130],
            role="header",
        ),
        _blk("p0001-b0007", 1, 4, "table_row", "Hindu | 60 | 40", [50, 135, 950, 150]),
        _blk("p0001-b0008", 1, 5, "table_row", "Muhammadan | 53 | 47", [50, 155, 950, 170]),
        _blk(
            "p0001-b0012",
            1,
            6,
            "table_caption",
            "Of others (chiefly Christians) 70 per cent. of families were free from debt and only 30 per cent. "
            "indebted.",
            [50, 180, 950, 210],
        ),
    ]
    nodes = _nodes(_build(blocks, [1]))
    assert [n["kind"] for n in nodes] == ["heading", "table", "paragraph"]
    assert nodes[2]["tagged_text"].startswith("Of others (chiefly Christians) 70 per cent.")


def test_title_of_a_table_too_small_to_keep_stays_with_its_text() -> None:
    # Gemini audit: a one-row "table" collapses into a paragraph and its title and margin note were dropped.
    blocks = [
        _blk("p0001-b0001", 1, 1, "heading", "Votes", [50, 40, 900, 70]),
        _blk("p0001-b0002", 1, 2, "table_caption", "Division on the Second Reading", [200, 80, 800, 100]),
        _blk("p0001-b0003", 1, 3, "table_row", "Europeans: For | 49", [50, 110, 950, 130]),
        _blk("p0001-b0004", 1, 4, "body", "The motion was therefore carried by a large majority.", [50, 150, 950, 200]),
    ]
    nodes = _nodes(_build(blocks, [1]))
    assert nodes[1]["kind"] == "paragraph"
    assert nodes[1]["tagged_text"] == "Division on the Second Reading — Europeans: For — 49"


def _history_pages(p2_first: str) -> list[dict[str, Any]]:
    # comprehensive-history-india-v1 pp. 67-68 (printed 33-34): the sentence "...which first became independent"
    # runs onto p. 68, where the reader listed the coin cut and its caption before the continuing body block.
    figure = [
        _blk(
            "p0002-b0006",
            2,
            6,
            "illustration",
            "Obverse and reverse of a silver coin of Eucratides.",
            [206, 206, 639, 377],
        ),
        _blk(
            "p0002-b0007",
            2,
            7,
            "caption",
            "Silver Coin of Eucratides.—From a specimen in British Museum.",
            [215, 386, 642, 396],
        ),
    ]
    body = _blk(
        "p0002-b0009",
        2,
        9,
        "body",
        "of the Syrian empire, were Greeks. Their coins are found in great numbers.",
        [202, 108, 959, 655],
        continues_from_prev=True,
    )
    return [
        _blk("p0001-b0001", 1, 1, "heading", "Sandracottus and Seleucus", [30, 60, 811, 90]),
        _blk(
            "p0001-b0009",
            1,
            9,
            "body",
            "spicuous, and several Kings of Bactria, which first became independent",
            [30, 563, 811, 881],
        ),
        *(figure + [body] if p2_first == "figure" else [body] + figure),
    ]


def test_figure_listed_before_the_continuing_text_does_not_split_the_sentence() -> None:
    nodes = _nodes(_build(_history_pages("figure"), [1, 2]))
    assert [n["kind"] for n in nodes] == ["heading", "paragraph", "figure"]
    assert nodes[1]["block_ids"] == ["p0001-b0009", "p0002-b0009"]
    assert "which first became independent [[FOLIO:2:2]] of the Syrian empire" in nodes[1]["tagged_text"]


def test_text_listed_first_still_joins_and_the_figure_follows_the_paragraph() -> None:
    # Leave-alone case: the order the reader usually gives was already handled by D53.3.
    nodes = _nodes(_build(_history_pages("body"), [1, 2]))
    assert [n["kind"] for n in nodes] == ["heading", "paragraph", "figure"]


def test_title_waits_across_subheadings_for_its_table_and_page_heads_are_dropped() -> None:
    # essays-speeches-addresses-writings-naoroji-1887 p. 458: the title, then the subheadings "Food." and "Man.",
    # then the table. imperial-gazetteer-of-india-vol-01-descriptive p. 21: a bare "PAGE" column head on a
    # contents page typed as a table title is furniture (D47), recorded as a deliberate drop.
    blocks = [
        _blk("p0001-b0001", 1, 1, "toc_entry", "Physical Aspects . . . 1", [50, 40, 900, 60]),
        _blk("p0001-b0002", 1, 2, "table_caption", "<sc>PAGE</sc>", [850, 70, 900, 80]),
        _blk(
            "p0002-b0002",
            2,
            1,
            "table_caption",
            "Cost of absolute Necessaries of life.—(Punjab, 1876-7.)",
            [100, 60, 900, 80],
        ),
        _blk("p0002-b0003", 2, 2, "heading", "Food.", [450, 90, 550, 100]),
        _blk("p0002-b0004", 2, 3, "heading", "Man.", [450, 105, 550, 115]),
        _blk(
            "p0002-b0005",
            2,
            4,
            "table_row",
            "Items. | Quantity per day. | Cost for 1 year.",
            [50, 120, 950, 140],
            role="header",
        ),
        _blk("p0002-b0007", 2, 5, "table_row", "Flour ... ... | 1 | 14", [50, 145, 950, 160]),
        _blk("p0002-b0008", 2, 6, "table_row", "Rice ... ... | ¼ | 7", [50, 165, 950, 180]),
    ]
    ast_doc = _build(blocks, [1, 2])
    nodes = _nodes(ast_doc)
    assert not any(n.get("tagged_text") == "<sc>PAGE</sc>" for n in nodes)
    assert {"block_id": "p0001-b0002", "reason": "column_head"} in ast_doc["sections"][0]["discarded_blocks"]
    table = next(n for n in nodes if n["kind"] == "table")
    assert table["caption_tagged"] == "Cost of absolute Necessaries of life.—(Punjab, 1876-7.)"


def test_table_title_split_across_a_two_page_spread_is_joined() -> None:
    # famines-and-land-assessments pp. 314-315: one table printed across facing pages, its title split as
    # "Pensions" | "in India." (both typed as table titles). The recto half landed on the next table (p. 316).
    stubs = ["Europeans", "Natives .", "Europeans", "Natives .", "Europeans"]
    rights = ["4 | 22,957 | 338 | 10,16,976", "1 | 8,875 | 498 | 9,73,230", "2 | 4,364 | 926 | 16,57,159"]
    rights += ["3 | 1,183 | 49 | 88,392", "5 | 11,891 | 63 | 93,546"]
    blocks = [
        _blk("p0001-b0001", 1, 1, "heading", "Appendix V", [400, 30, 650, 55]),
        _blk("p0001-b0003", 1, 2, "table_caption", "Pen<unclear>sions</unclear>", [881, 55, 1000, 72]),
        _blk(
            "p0001-b0004",
            1,
            3,
            "table_row",
            " | R. 1,000 to R. 2,000. | R. 2,000 to R. 3,000.",
            [0, 89, 1000, 137],
            role="header",
        ),
        *(
            _blk(
                f"p0001-b00{10 + i}",
                1,
                4 + i,
                "table_row",
                f"{s} | {20 + i} | {2_000 + i}",
                [0, 200 + 30 * i, 1000, 225 + 30 * i],
            )
            for i, s in enumerate(stubs)
        ),
        _blk("p0002-b0003", 2, 1, "table_caption", "in <i>India</i>.", [0, 75, 114, 91]),
        _blk(
            "p0002-b0004",
            2,
            2,
            "table_row",
            "R. 7,000 to R. 8,000. | R. 8,000 to R. 9,000.",
            [0, 89, 1000, 137],
            role="header",
        ),
        *(
            _blk(f"p0002-b00{10 + i}", 2, 3 + i, "table_row", r, [0, 200 + 30 * i, 1000, 225 + 30 * i])
            for i, r in enumerate(rights)
        ),
        _blk("p0003-b0003", 3, 1, "table_caption", "II.—Amounts Paid in England.", [27, 83, 564, 111]),
        _blk("p0003-b0004", 3, 2, "table_row", "Grade | No. | Amount.", [0, 120, 1000, 140], role="header"),
        _blk("p0003-b0005", 3, 3, "table_row", "Civil | 12 | 3,400", [0, 150, 1000, 170]),
        _blk("p0003-b0006", 3, 4, "table_row", "Military | 7 | 2,100", [0, 175, 1000, 195]),
    ]
    tables = [n for n in _nodes(_build(blocks, [1, 2, 3])) if n["kind"] == "table"]
    # The join keeps the reader's marks (p. 312's title has "Priv<unclear>ilege</unclear>").
    assert [t["caption_tagged"] for t in tables] == [
        "Pen<unclear>sions</unclear> in <i>India</i>.",
        "II.—Amounts Paid in England.",
    ]


def test_title_above_a_map_with_its_table_below_stays_with_the_table() -> None:
    # Adversarial review: a title was taken by whatever illustration came next, even when the table it heads
    # follows the illustration on the same page.
    blocks = [
        _blk("p0001-b0001", 1, 1, "heading", "Revenue", [50, 40, 900, 70]),
        _blk("p0001-b0002", 1, 2, "table_caption", "TABLE I. Revenue by Province", [200, 80, 800, 100]),
        _blk("p0001-b0003", 1, 3, "illustration", "Map of the provinces of British India", [60, 110, 940, 500]),
        _blk("p0001-b0004", 1, 4, "table_row", "Province | 1901 | 1911", [50, 520, 950, 540], role="header"),
        _blk("p0001-b0005", 1, 5, "table_row", "Bengal | 12 | 14", [50, 545, 950, 560]),
        _blk("p0001-b0006", 1, 6, "table_row", "Madras | 10 | 11", [50, 565, 950, 580]),
    ]
    nodes = _nodes(_build(blocks, [1]))
    assert next(n for n in nodes if n["kind"] == "table")["caption_tagged"] == "TABLE I. Revenue by Province"
    assert next(n for n in nodes if n["kind"] == "figure")["caption_plain"] != "TABLE I. Revenue by Province"


def test_spread_with_the_full_title_on_both_pages_is_not_doubled_and_empty_titles_do_not_crash() -> None:
    from akshara.compiler.ast_tables import stitch_section_horizontal_spreads

    stubs = ["Europeans", "Natives .", "Europeans", "Natives .", "Europeans"]
    left = [_blk("p0001-b0003", 1, 1, "table_caption", "TABLE II. Pensions in India.", [0, 55, 1000, 72])]
    left += [
        _blk(f"p0001-b00{10 + i}", 1, 2 + i, "table_row", f"{s} | {20 + i} | {2_000 + i}", [0, 200 + 30 * i, 1000, 225])
        for i, s in enumerate(stubs)
    ]
    right = [_blk("p0002-b0003", 2, 1, "table_caption", "TABLE II. Pensions in India.", [0, 55, 1000, 72])]
    right += [
        _blk(
            f"p0002-b00{10 + i}", 2, 2 + i, "table_row", f"{i + 1} | 1,{i}00 | 3 | 4,500", [0, 200 + 30 * i, 1000, 225]
        )
        for i in range(5)
    ]
    out = stitch_section_horizontal_spreads(left + right)
    assert [b["tagged_text"] for b in out if b["type"] == "table_caption"] == ["TABLE II. Pensions in India."]
    left[0]["plain_text"] = left[0]["tagged_text"] = ""
    stitch_section_horizontal_spreads(left + right)  # must not raise


def test_spread_title_does_not_drop_repeated_word_or_glue_lowercase_tail() -> None:
    from akshara.compiler.ast_tables import stitch_section_horizontal_spreads

    def _make_pair(cap_l: str, cap_r: str) -> list[dict]:
        stubs = ["Europeans", "Natives", "Others", "Madras", "Bombay"]
        left = [_blk("p0001-b0003", 1, 1, "table_caption", cap_l, [0, 55, 1000, 72])]
        left += [
            _blk(
                f"p0001-b00{10 + i}",
                1,
                2 + i,
                "table_row",
                f"{s} | {20 + i} | {2000 + i}",
                [0, 200 + 30 * i, 1000, 225],
            )
            for i, s in enumerate(stubs)
        ]
        right = [_blk("p0002-b0003", 2, 1, "table_caption", cap_r, [0, 55, 1000, 72])]
        right += [
            _blk(
                f"p0002-b00{10 + i}",
                2,
                2 + i,
                "table_row",
                f"{i + 1} | {100 + i} | {300 + i}",
                [0, 200 + 30 * i, 1000, 225],
            )
            for i in range(5)
        ]
        return left + right

    out1 = stitch_section_horizontal_spreads(_make_pair("Exports of Indigo, Cotton, and", "Cotton"))
    assert [b["tagged_text"] for b in out1 if b["type"] == "table_caption"] == ["Exports of Indigo, Cotton, and Cotton"]

    out2 = stitch_section_horizontal_spreads(_make_pair("Statement of Cotton and Opium", "on the Coast."))
    assert [b["tagged_text"] for b in out2 if b["type"] == "table_caption"] == [
        "Statement of Cotton and Opium on the Coast."
    ]

    out3 = stitch_section_horizontal_spreads(_make_pair("Trade in Indo-", "European Goods"))
    assert [b["tagged_text"] for b in out3 if b["type"] == "table_caption"] == ["Trade in Indo-European Goods"]


def test_illustration_followed_by_body_keeps_its_title_over_later_unrelated_table() -> None:
    blocks = [
        _blk("p0001-b0001", 1, 1, "table_caption", "Plate IV. Ancient Coinage", [100, 80, 900, 100]),
        _blk("p0001-b0002", 1, 2, "illustration", "Coin obverse", [100, 110, 900, 400]),
        _blk("p0001-b0003", 1, 3, "body", "The inscription reads as follows.", [60, 420, 940, 480]),
        _blk("p0001-b0004", 1, 4, "table_row", "Year | Amount", [50, 520, 950, 540], role="header"),
        _blk("p0001-b0005", 1, 5, "table_row", "1901 | 42", [50, 545, 950, 560]),
    ]
    nodes = _nodes(_build(blocks, [1]))
    assert next(n for n in nodes if n["kind"] == "figure")["caption_plain"] == "Plate IV. Ancient Coinage"
    assert not next(n for n in nodes if n["kind"] == "table").get("caption")

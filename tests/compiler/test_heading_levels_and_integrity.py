"""Test-first checks for heading-level reconciliation (Step 4e) and tightened footnote proximity (Step 4f)."""

from __future__ import annotations

from akshara.compiler.heading_levels import reconcile_section_heading_levels
from akshara.validation.assembly_integrity import find_heading_level_skips, find_prose_below_footnotes


def _h(lvl: int, text: str = "Subheading") -> dict:
    return {"kind": "heading", "level": lvl, "plain_text": text, "tagged_text": text}


def _levels(nodes: list[dict]) -> list[int]:
    return [int(n["level"]) for n in nodes if n["kind"] == "heading"]


def test_modal_structural_prefix_normalization_across_sections() -> None:
    sections = [
        {
            "kind": "contents",
            "nodes": [_h(3, "CHAPTER I"), _h(3, "CHAPTER II")],
        },
        {"kind": "chapter", "nodes": [_h(1, "CHAPTER I. Intro"), _h(2, "Origin")]},
        {"kind": "chapter", "nodes": [_h(2, "CHAPTER II. Trade"), _h(3, "Ports")]},
        {"kind": "chapter", "nodes": [_h(1, "CHAPTER III. Land")]},
        {"kind": "chapter", "nodes": [_h(3, "CHAPTER IV. Tax"), _h(3, "Details")]},
        {"kind": "part", "nodes": [_h(1, "Title Banner"), _h(2, "PART I"), _h(1, "PART II"), _h(2, "PART III")]},
        {
            "kind": "appendix",
            "nodes": [_h(1, "Appendices"), _h(2, "APPENDIX A"), _h(1, "APPENDIX B"), _h(1, "APPENDIX C")],
        },
        {"kind": "chapter", "nodes": [_h(1, "Vol"), _h(2, "BOOK I"), _h(1, "BOOK II"), _h(2, "BOOK III")]},
        {"kind": "chapter", "nodes": [_h(1, "Main"), _h(2, "SECTION 1"), _h(1, "SECTION 2"), _h(1, "SECTION 3")]},
        {"kind": "chapter", "nodes": [_h(1, "Letters"), _h(2, "LETTER I"), _h(3, "LETTER II"), _h(2, "LETTER III")]},
    ]
    reconcile_section_heading_levels(sections)
    # Contents TOC untouched by Pass 1, normalized in Pass 2 from [3, 3] -> [1, 1]
    assert _levels(sections[0]["nodes"]) == [1, 1]
    # CHAPTER tie between {1: 2, 2: 1, 3: 1} -> modal is 1
    assert _levels(sections[1]["nodes"]) == [1, 2]
    assert _levels(sections[2]["nodes"]) == [1, 2]
    assert _levels(sections[3]["nodes"]) == [1]
    assert _levels(sections[4]["nodes"]) == [1, 2]
    # Modal structural family normalizes PART/BOOK/LETTER -> L2 and APPENDIX/SECTION -> L1 under L1 banners
    assert _levels(sections[5]["nodes"]) == [1, 2, 2, 2]
    assert _levels(sections[6]["nodes"]) == [1, 1, 1, 1]
    assert _levels(sections[7]["nodes"]) == [1, 2, 2, 2]
    assert _levels(sections[8]["nodes"]) == [1, 1, 1, 1]
    assert _levels(sections[9]["nodes"]) == [1, 2, 2, 2]


def test_stack_outline_contiguity_preserves_siblings_and_eliminates_skips() -> None:
    cases = [
        ([2, 2, 2], [1, 1, 1]),
        ([2, 3, 2, 3], [1, 2, 1, 2]),
        ([1, 3, 3, 2, 3], [1, 2, 2, 2, 3]),
        ([1, 2, 3, 2, 3, 1, 2], [1, 2, 3, 2, 3, 1, 2]),
        ([2, 1, 2, 3], [1, 1, 2, 3]),
    ]
    for raw_lvls, expected in cases:
        nodes = [_h(lvl, f"Title {i}") for i, lvl in enumerate(raw_lvls)]
        ast_doc = {"sections": [{"kind": "chapter", "slug": "01-ch", "nodes": nodes}]}
        assert find_heading_level_skips(ast_doc) == ([] if raw_lvls == expected else find_heading_level_skips(ast_doc))
        reconcile_section_heading_levels(ast_doc["sections"])
        assert _levels(nodes) == expected
        assert find_heading_level_skips(ast_doc) == []

    # Verify find_heading_level_skips explicitly catches [2], [3], [1, 3]
    for bad in ([2], [3], [1, 3]):
        skips = find_heading_level_skips(
            {
                "sections": [
                    {"kind": "chapter", "slug": "01-ch", "nodes": [_h(lvl, f"H{i}") for i, lvl in enumerate(bad)]}
                ]
            }
        )
        assert len(skips) == 1


def _pblk(bid: str, btype: str, bbox: list[int], text: str = "Sample text.") -> dict:
    return {
        "block_id": bid,
        "page_number": 10,
        "reading_order": int(bid.rsplit("b", 1)[-1]),
        "type": btype,
        "bbox": bbox,
        "plain_text": text,
    }


def test_find_prose_below_footnotes_eliminates_false_positives_and_keeps_true_hits() -> None:
    # 1. Table footnotes do not taint prose printed after the table (including consecutive table footnotes)
    table_page = [
        _pblk("p0010-b1", "table_row", [80, 120, 900, 210]),
        _pblk("p0010-b2", "footnote", [78, 215, 867, 232], "* Includes freight."),
        _pblk("p0010-b3", "footnote", [78, 233, 867, 248], "† Estimated figure."),
        _pblk("p0010-b4", "body", [78, 255, 865, 500], "Continuing narrative below the table."),
    ]
    assert find_prose_below_footnotes(table_page) == []

    # 2. New-section heading after a short footnote legitimately starts new prose below it
    heading_page = [
        _pblk("p0010-b1", "body", [80, 100, 900, 380], "Earlier section closes here."),
        _pblk("p0010-b2", "footnote", [80, 400, 900, 440], "1. See Appendix."),
        _pblk("p0010-b3", "heading", [200, 480, 750, 510], "SECTION II"),
        _pblk("p0010-b4", "body", [80, 520, 900, 700], "Opening of Section II."),
    ]
    assert find_prose_below_footnotes(heading_page) == []

    # 3. Transposed [y0, x0, y1, x1] coordinates: prose above footnote is NOT flagged, escaped verse below IS flagged
    transposed_clean = [
        _pblk("p0010-b1", "blockquote", [525, 126, 661, 989], "Quoted passage above note."),
        _pblk("p0010-b2", "footnote", [704, 116, 783, 597], "1. Footnote at bottom of rotated bbox frame."),
    ]
    assert find_prose_below_footnotes(transposed_clean) == []

    transposed_escaped_verse = [
        _pblk("p0010-b1", "footnote", [468, 153, 810, 926], "1. Long footnote quoting verse:"),
        _pblk("p0010-b2", "verse", [831, 296, 873, 759], "Thrice twenty mounted Moors he overthrew"),
    ]
    hits_t = find_prose_below_footnotes(transposed_escaped_verse)
    assert [h["block_id"] for h in hits_t] == ["p0010-b2"]

    # 4. Normal [x0, y0, x1, y1] escaped verse/prose below bottom footnote IS still flagged
    normal_escaped = [
        _pblk("p0010-b1", "body", [80, 100, 900, 600], "Main body text."),
        _pblk("p0010-b2", "footnote", [80, 700, 900, 780], "1. See lines:"),
        _pblk("p0010-b3", "verse", [150, 790, 750, 860], "The East bowed low before the blast"),
    ]
    hits_n = find_prose_below_footnotes(normal_escaped)
    assert [h["block_id"] for h in hits_n] == ["p0010-b3"]

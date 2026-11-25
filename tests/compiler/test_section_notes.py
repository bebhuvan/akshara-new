"""Section note bookkeeping: a note's own callouts link to the sub-notes printed below it (D71)."""

from __future__ import annotations

from typing import Any

import pytest

from akshara.compiler.section_notes import finalize_section_footnotes, rewrite_section_note_ids, starts_note_paragraph


def _note(
    nid: str, label: str, page: int, text: str, *, end: int | None = None, linked: str | None = None
) -> dict[str, Any]:
    return {
        "note_id": nid,
        "label": label,
        "match_labels": [label],
        "page_number": page,
        "end_page": end or page,
        "printed_folio": str(page - 22),
        "tagged_text": text,
        "continues_to_next": False,
        "source_block_ids": [f"blk-{nid}"],
        "linked_from_block_id": linked,
        "is_bibliographic": False,
    }


def _finalize(notes: list[dict[str, Any]], claimed: list[str]) -> list[dict[str, Any]]:
    out, id_remap = finalize_section_footnotes(
        sec_id="sec-06",
        global_footnotes=notes,
        section_claimed_temp_nids=claimed,
        sec_footnote_block_ids={b for n in notes for b in n["source_block_ids"]},
        claimed_global_notes=set(),
    )
    rewrite_section_note_ids([], out, id_remap)
    return out


def test_note_callouts_link_sub_notes_on_the_page_where_each_callout_is_printed() -> None:
    # india-what-can-it-teach-us PDF pp. 114-115 (printed 92-93): note 1 carries `*` and `†` on each page,
    # and each page prints its own `*` and `†` sub-notes below a short rule (checked on the scan).
    parent = _note(
        "tmpfn-0001",
        "1",
        114,
        "in treating of the law of debt and debtors<sup>*</sup>, the Dharma-sûtras ... in a passage which may be "
        "interpolated<sup>†</sup>, considering ... their qualifi- [[FNFOLIO:115:93]] cations ... Professor "
        "Jolly<sup>*</sup>, it is true ... is most likely the latest<sup>†</sup>.",
        end=115,
        linked="p0114-b0005",
    )
    notes = [
        parent,
        _note("tmpfn-0002", "*", 114, "Über das Indische Schuldrecht von J. Jolly, p. 291."),
        _note("tmpfn-0003", "†", 114, "Jolly, l. c. p. 322."),
        _note("tmpfn-0004", "1", 115, "Kern, Preface to B<i>ri</i>hatsa<i>m</i>hitâ, p. 20.", linked="p0115-b0003"),
        _note("tmpfn-0005", "*", 115, "L. c. p. 290."),
        _note("tmpfn-0006", "†", 115, "Jolly, l. c. p. 322. He places Kâtyâyana ..."),
    ]
    out = _finalize(notes, ["tmpfn-0001", "tmpfn-0004"])
    by_label_page = {(n["label"], n["page_number"]): n for n in out}
    first = by_label_page[("1", 114)]
    for key in [("*", 114), ("†", 114), ("*", 115), ("†", 115)]:
        assert by_label_page[key]["is_unlinked"] is False, key
    assert first["tagged_text"].count("[[NOTE:") == 4
    assert f"debtors<sup>[[NOTE:{by_label_page[('*', 114)]['note_id']}:1:*]]</sup>" in first["tagged_text"]
    assert f"Jolly<sup>[[NOTE:{by_label_page[('*', 115)]['note_id']}:1:*]]</sup>" in first["tagged_text"]
    assert f"latest<sup>[[NOTE:{by_label_page[('†', 115)]['note_id']}:1:†]]</sup>" in first["tagged_text"]
    # Notes keep their printed order, so a sub-note follows the note that cites it.
    assert [n["page_number"] for n in out] == [114, 114, 114, 115, 115, 115]


def test_raised_marks_in_notes_that_are_not_sub_note_callouts_stay_as_printed() -> None:
    notes = [
        # people-of-india: the note's own mark printed inside a bracket at its start.
        _note("tmpfn-0001", "*", 44, "[<sup>*</sup> The figures are from the census.]", linked="p0044-b0003"),
        # english-factories: a raised day of the month, with a numbered note 4 on the same page.
        _note("tmpfn-0002", "3", 352, "Malacca was captured on Jan. <sup>4</sup>", linked="p0352-b0004"),
        _note("tmpfn-0003", "4", 352, "Taken by the Dutch on March 3."),
        # A `†` whose note is already linked from the main text is not taken over by a note.
        _note("tmpfn-0004", "1", 60, "See below<sup>†</sup>.", linked="p0060-b0002"),
        _note("tmpfn-0005", "†", 60, "Main-text note.", linked="p0060-b0003"),
        # people-of-india again, with a second, unlinked `*` note below on the same page: the bracketed
        # mark is the note's own and must not become a link to that note (second-reader finding, D71).
        _note("tmpfn-0008", "*", 45, "[<sup>*</sup> The geographical isolation of India.]", linked="p0045-b0003"),
        _note("tmpfn-0009", "*", 45, "A second note set under the same mark."),
        # naoroji-1887 p. 437: "districts marked *" inside note `*` names the note's own mark.
        _note("tmpfn-0010", "*", 437, "is given for 2 districts only marked <sup>*</sup>", linked="p0437-b0004"),
        _note("tmpfn-0011", "*", 437, "Another `*` note on the page."),
        # A sub-note mark with no note of that mark on its page.
        _note("tmpfn-0006", "2", 61, "As marked<sup>‡</sup> in the table.", linked="p0061-b0002"),
        _note("tmpfn-0007", "‡", 62, "A note on the next page."),
    ]
    out = _finalize(
        notes, ["tmpfn-0001", "tmpfn-0002", "tmpfn-0004", "tmpfn-0005", "tmpfn-0006", "tmpfn-0008", "tmpfn-0010"]
    )
    assert all("[[NOTE:" not in n["tagged_text"] for n in out)
    assert sorted(n["label"] for n in out if n["is_unlinked"]) == ["*", "*", "4", "‡"]


@pytest.mark.parametrize(
    ("prev_bbox", "cur_bbox", "left", "right", "expected"),
    [
        # english-factories-india-1642-1645-vol-07 p. 290: "Garry was elected…" is an indented new paragraph.
        ([156, 696, 930, 804], [159, 805, 930, 834], "courtier’ (New Account, p. 157).", "Garry was elected", True),
        # religion-of-the-veda p. 213: a verse set off after "Or consider :" inside note 2.
        ([120, 610, 560, 640], [211, 646, 663, 727], "Or consider :", "“Gieb regen und gieb sonnenschein", True),
        # Same page, after D73 put the verse back into note 2: a short line above an indented verse (D73).
        ([122, 617, 266, 642], [211, 646, 663, 727], "Or consider :", "“Gieb regen und gieb sonnenschein", True),
        # early-history-of-india-1924 p. 383: the note runs on at the top of the next column.
        ([29, 820, 380, 874], [414, 780, 766, 877], "ii. 145.", "See also Tod’s", False),
        # Same column, but the second block opens in lowercase or follows a comma: the same paragraph.
        ([58, 811, 848, 861], [58, 862, 848, 878], "the Company’s", "factors at Surat.", False),
        ([58, 811, 848, 861], [58, 862, 848, 878], "Batavia to Holland,", "December 16.", False),
        # Transposed boxes never look like a stack in one column, so nothing changes there.
        ([300, 600, 340, 900], [345, 600, 380, 900], "end.", "Next", False),
        (None, [58, 862, 848, 878], "end.", "Next", False),
    ],
)
def test_a_note_block_set_below_its_note_in_the_same_column_starts_a_new_paragraph(
    prev_bbox: list[int] | None, cur_bbox: list[int], left: str, right: str, expected: bool
) -> None:
    assert starts_note_paragraph(prev_bbox, cur_bbox, left, right) is expected


def test_a_same_page_join_made_by_the_run_s_continuation_decisions_also_keeps_paragraphs() -> None:
    # essays-speeches-addresses-writings-naoroji-1887 p. 31 (checked on the scan by the second reader of D72):
    # note † gives three indented paragraphs, each joined by the run's continuation decisions, not by position.
    from akshara.compiler.section_notes import assemble_global_footnotes

    def fn(bid: str, label: str | None, bbox: list[int], text: str, cont: bool) -> dict[str, Any]:
        return {
            "block_id": bid,
            "page_number": 31,
            "reading_order": int(bid[-2:]),
            "type": "footnote",
            "bbox": bbox,
            "note_label": label,
            "continues_from_prev": cont,
            "tagged_text": text,
            "plain_text": text.replace("<sup>", "").replace("</sup>", ""),
        }

    blocks = [
        fn(
            "p0031-b0006",
            "†",
            [128, 591, 942, 635],
            "<sup>†</sup> Mr. Ed. B. Eastwick … Persian Literature, &c., says :—",
            False,
        ),
        fn(
            "p0031-b0007",
            None,
            [128, 635, 942, 785],
            '"I thoroughly agree in the opinions … that ocean of literature."',
            True,
        ),
        fn(
            "p0031-b0008",
            None,
            [128, 788, 939, 846],
            "I am sorry that my very slight knowledge … the history of man.",
            True,
        ),
        fn(
            "p0031-b0009",
            None,
            [127, 847, 938, 959],
            '"Oriental literature can only take its place … but it is slow',
            True,
        ),
    ]
    cont_map = {
        "0030_0031": {
            "footnote_continuations": [
                {
                    "parent_footnote_id": "p0031-b0006",
                    "continuation_footnote_id": "p0031-b0007",
                    "hyphen_action": "none",
                },
                {
                    "parent_footnote_id": "p0031-b0007",
                    "continuation_footnote_id": "p0031-b0008",
                    "hyphen_action": "none",
                },
                {
                    "parent_footnote_id": "p0031-b0008",
                    "continuation_footnote_id": "p0031-b0009",
                    "hyphen_action": "none",
                },
            ]
        }
    }
    notes, _ = assemble_global_footnotes(blocks, cont_map, {31: "15"}, set())
    assert len(notes) == 1
    assert notes[0]["tagged_text"].count("\n\n") == 3


def test_strip_leading_note_marker_handles_wrapped_labels_and_spares_mismatches() -> None:
    from akshara.compiler.section_notes import (
        assemble_global_footnotes,
        split_compound_callout_marker,
        strip_leading_note_marker,
    )
    from akshara.validation.assembly_integrity import find_notes_starting_with_own_label

    # Crooke's People of India bracketed editorial notes: keep `[` and `]`, strip only `<sup>*</sup>`.
    assert strip_leading_note_marker("[<sup>*</sup> The figures are from the census.]", "*") == (
        "[The figures are from the census.]"
    )
    # Loveday italic parenthesised labels and italic-inside-sup labels: keep `<i>...</i>`, strip `(b)` / `<sup>(<i>a</i>)</sup>`.
    assert strip_leading_note_marker("<i>(b) Ibid.</i>", "b") == "<i>Ibid.</i>"
    assert strip_leading_note_marker("<sup>(<i>a</i>)</sup> Report of 1880.", "a") == "Report of 1880."
    # Letters from Malabar `(<sup>1</sup>)` wrapper.
    assert strip_leading_note_marker("(<sup>1</sup>) Rome.", "1") == "Rome."
    # Negative controls: mismatched label inside `[...]` or `<i>(...)</i>` must not be stripped.
    assert strip_leading_note_marker("[<sup>†</sup> Editorial bracket]", "*") == "[<sup>†</sup> Editorial bracket]"
    assert strip_leading_note_marker("<i>(x) Unrelated italic</i>", "b") == "<i>(x) Unrelated italic</i>"
    assert strip_leading_note_marker("[Note without marker.]", "*") == "[Note without marker.]"

    # End-to-end assemble_global_footnotes emits zero doubled labels across all four wrapper patterns.
    blocks = [
        {
            "block_id": "p0044-b0005",
            "page_number": 44,
            "reading_order": 5,
            "type": "footnote",
            "note_label": "*",
            "continues_from_prev": False,
            "tagged_text": "[<sup>*</sup> The figures are from the census.]",
            "plain_text": "[* The figures are from the census.]",
        },
        {
            "block_id": "p0083-b0006",
            "page_number": 83,
            "reading_order": 6,
            "type": "footnote",
            "note_label": "b",
            "continues_from_prev": False,
            "tagged_text": "<i>(b) Ibid.</i>",
            "plain_text": "(b) Ibid.",
        },
        {
            "block_id": "p0083-b0007",
            "page_number": 83,
            "reading_order": 7,
            "type": "footnote",
            "note_label": "a",
            "continues_from_prev": False,
            "tagged_text": "<sup>(<i>a</i>)</sup> Report of 1880.",
            "plain_text": "(a) Report of 1880.",
        },
        {
            "block_id": "p0012-b0008",
            "page_number": 12,
            "reading_order": 8,
            "type": "footnote",
            "note_label": "1",
            "continues_from_prev": False,
            "tagged_text": "(<sup>1</sup>) Rome.",
            "plain_text": "(1) Rome.",
        },
    ]
    notes, _ = assemble_global_footnotes(blocks, {}, {12: "12", 44: "44", 83: "83"}, set())
    assert find_notes_starting_with_own_label({"sections": [{"nodes": [], "footnotes": notes}]}) == []

    # Compound callout splitter: distinct symbols and comma-separated markers split; repeated `**` stays whole.
    assert split_compound_callout_marker("*†") == (["*", "†"], "")
    assert split_compound_callout_marker("1, 2") == (["1", "2"], "<sup>, </sup>")
    assert split_compound_callout_marker("**") == (["**"], "")
    assert split_compound_callout_marker("12") == (["12"], "")


def test_row_major_note_grids_crosspage_parent_guards_margin_geometry_and_inline_diagrams() -> None:
    from akshara.compiler.margin_notes import map_margin_notes
    from akshara.compiler.plate_figures import is_decorative_printer_ornament
    from akshara.compiler.section_notes import assemble_global_footnotes
    from akshara.validation.apparatus_and_integrity import order_two_column_page_footnotes

    # 1. Row-major 2-col/3-col numbered footnote grids emitted column-major restore printed 1..6 order;
    #    true two-column pages with unlabelled continuations stay untouched.
    grid_page = [
        {"block_id": f"f{lbl}", "page_number": 38, "type": "footnote", "note_label": str(lbl), "bbox": bb}
        for lbl, bb in [
            (1, [194, 882, 439, 902]),
            (3, [194, 898, 365, 917]),
            (5, [194, 913, 613, 933]),
            (2, [616, 883, 898, 904]),
            (4, [617, 899, 737, 918]),
            (6, [757, 914, 889, 934]),
        ]
    ]
    assert [b["note_label"] for b in order_two_column_page_footnotes(grid_page)] == ["1", "2", "3", "4", "5", "6"]

    # Negative: page with unlabelled continuation after note 1 stays column-major (not sorted by label).
    twocol_cont = [
        {"block_id": "b1", "page_number": 132, "type": "footnote", "note_label": "1", "bbox": [212, 292, 564, 862]},
        {"block_id": "b2", "page_number": 132, "type": "footnote", "note_label": None, "bbox": [588, 296, 937, 864]},
    ]
    assert [b["block_id"] for b in order_two_column_page_footnotes(twocol_cont)] == ["b1", "b2"]

    # 2. Cross-page LLM continuation cannot attach to completed note 1 past open note 4, nor jump over p. 63 note 1.
    blocks = [
        {
            "block_id": "p0062-b0008",
            "page_number": 62,
            "reading_order": 8,
            "type": "footnote",
            "note_label": "1",
            "continues_from_prev": False,
            "tagged_text": "<sup>1</sup> Kusumapura and Pushpapura are synonymous.",
            "plain_text": "1 Kusumapura and Pushpapura are synonymous.",
        },
        {
            "block_id": "p0062-b0012",
            "page_number": 62,
            "reading_order": 12,
            "type": "footnote",
            "note_label": "4",
            "continues_from_prev": False,
            "tagged_text": "<sup>4</sup> The name Udaya (<i>Mahāvaṁśa</i>, ch. iv ;",
            "plain_text": "4 The name Udaya (Mahāvaṁśa, ch. iv ;",
        },
        {
            "block_id": "p0063-b0010",
            "page_number": 63,
            "reading_order": 10,
            "type": "footnote",
            "note_label": None,
            "continues_from_prev": True,
            "tagged_text": "<i>Dulva</i>, in Rockhill, p. 91).",
            "plain_text": "Dulva, in Rockhill, p. 91).",
        },
        {
            "block_id": "p0063-b0011",
            "page_number": 63,
            "reading_order": 11,
            "type": "footnote",
            "note_label": "1",
            "continues_from_prev": False,
            "tagged_text": "<sup>1</sup> The daughter of Mahāsena goes to support the Purāṇic",
            "plain_text": "1 The daughter of Mahāsena goes to support the Purāṇic",
        },
        {
            "block_id": "p0063-b0012",
            "page_number": 63,
            "reading_order": 12,
            "type": "footnote",
            "note_label": None,
            "continues_from_prev": False,
            "tagged_text": "lists as against the muddled account.",
            "plain_text": "lists as against the muddled account.",
        },
    ]
    bad_cont_map = {
        "0062_0063": {
            "footnote_continuations": [
                {
                    "parent_footnote_id": "p0062-b0008",
                    "continuation_footnote_id": "p0063-b0010",
                    "hyphen_action": "none",
                },
                {
                    "parent_footnote_id": "p0062-b0012",
                    "continuation_footnote_id": "p0063-b0012",
                    "hyphen_action": "none",
                },
            ]
        }
    }
    notes, _ = assemble_global_footnotes(blocks, bad_cont_map, {62: "38", 63: "39"}, set())
    by_lp = {(n["page_number"], n["label"]): n["tagged_text"] for n in notes}
    assert "Dulva" not in by_lp[(62, "1")]
    assert "Dulva" in by_lp[(62, "4")]
    assert "lists as against" not in by_lp[(62, "4")]
    assert "lists as against" in by_lp[(63, "1")]

    # 3. Conflicting/distant margin_anchors defer to strict vertical containment while sparing top-aligned side notes.
    sec_blocks = [
        {
            "block_id": "p244-b3",
            "page_number": 244,
            "type": "body",
            "bbox": [111, 98, 895, 134],
            "tagged_text": "Bill.",
            "plain_text": "Bill.",
        },
        {
            "block_id": "p244-b4",
            "page_number": 244,
            "type": "margin_note",
            "bbox": [152, 245, 281, 273],
            "tagged_text": "Its practical working.",
            "plain_text": "Its practical working.",
        },
        {
            "block_id": "p244-b5",
            "page_number": 244,
            "type": "body",
            "bbox": [111, 137, 895, 574],
            "tagged_text": "Results.",
            "plain_text": "Results.",
        },
    ]
    bad_margin_cont = {
        "0243_0244": {"margin_anchors": [{"margin_block_id": "p244-b4", "target_block_id": "p244-b5"}]},
        "0244_0245": {"margin_anchors": [{"margin_block_id": "p244-b4", "target_block_id": "p244-b3"}]},
    }
    mapped = map_margin_notes(sec_blocks, bad_margin_cont)
    assert "p244-b5" in mapped and "p244-b3" not in mapped
    # Even a lone wrong anchor far away (>=40, top not contained) falls back to the strictly containing body block.
    mapped_lone = map_margin_notes(sec_blocks, {"0244_0245": bad_margin_cont["0244_0245"]})
    assert "p244-b5" in mapped_lone

    # 4. Small inline technical diagram is preserved (never dropped as a decorative printer's ornament).
    punch = {"bbox": [718, 703, 738, 738], "plain_text": "Small elongated oval diagram of a steel punch"}
    assert is_decorative_printer_ornament(punch, page_number=167, page_count=400, has_adjacent_caption=False) is False
    flourish = {"bbox": [420, 480, 580, 505], "plain_text": "Decorative floral tailpiece"}
    assert is_decorative_printer_ornament(flourish, page_number=167, page_count=400, has_adjacent_caption=False) is True

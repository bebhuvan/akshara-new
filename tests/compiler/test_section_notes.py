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

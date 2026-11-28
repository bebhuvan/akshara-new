"""Regression and leave-alone invariant tests for index folio boundaries, reading display titles,
Typst `<unclear>` editorial rendering, and word-boundary section-title clipping.
"""

from __future__ import annotations

import pytest

from akshara.compiler.index_links import linkify_index_folios_html, linkify_index_folios_tagged
from akshara.compiler.reading_edition import split_display_title


def test_unicode_midword_roman_never_links_while_legitimate_locators_link() -> None:
    targets = {
        "i": ("01-frontmatter", 3),
        "ii": ("01-frontmatter", 4),
        "iv": ("02-preface", 6),
        "v": ("02-preface", 7),
        "xii": ("02-preface", 14),
        "xvi": ("02-preface", 18),
        "24": ("03-ch", 30),
        "118": ("04-ch", 124),
    }

    def href(s: str, p: int) -> str:
        return f"{s}.html#page-{p}"

    # Real shelf mid-word cases preceded by Unicode letters, combining marks, digits, or inline tag boundaries:
    midword_cases = (
        "<em>Hánḍi.</em>—Earthen pot, generally used in cooking food.",
        "<em>Háṇḍi.</em>—An earthen pot.",
        "<em>háṉḍi.</em>—Pot.",
        "hán\u0331d\u0323i.",
        "<em>Hánḍ</em>i.—Pot.",
        "Anjidīv.",
        "Kūārī Sarāi.",
        "Fathers (ancestors), see Pitṛi.",
        "ṣūba-i-Bihār.",
        "n\u0331-i.",
        "item 2i.",
    )
    for raw in midword_cases:
        out_html = linkify_index_folios_html(raw, folio_targets=targets, build_href=href)
        assert "index-folio-link" not in out_html, f"False mid-word HTML link in {raw!r} -> {out_html!r}"
        out_typ = linkify_index_folios_tagged(raw, folio_targets=targets)
        assert "[[IDXLINK:" not in out_typ, f"False mid-word Typst link in {raw!r} -> {out_typ!r}"

    # Negative leave-alone cases: legitimate Roman & multi-volume locators MUST still link cleanly.
    out_pref = linkify_index_folios_html("Preface, iv.; Index, xii–xvi.", folio_targets=targets, build_href=href)
    assert '<a class="index-folio-link" href="02-preface.html#page-6">iv</a>' in out_pref
    assert '<a class="index-folio-link" href="02-preface.html#page-14">xii</a>' in out_pref
    assert '<a class="index-folio-link" href="02-preface.html#page-18">xvi</a>' in out_pref

    out_vol = linkify_index_folios_html("Trade, i. 24; ii. 118.", folio_targets=targets, build_href=href, book_volume=2)
    assert "#page-30" not in out_vol and ">i<" not in out_vol and ">ii<" not in out_vol
    assert '<a class="index-folio-link" href="04-ch.html#page-124">118</a>' in out_vol


@pytest.mark.parametrize(
    ("raw_title", "expected_label", "expected_display"),
    [
        # Bare Roman and Arabic structural headings must never bisect their own numeral token:
        ("CHAPTER I", "", "Chapter I"),
        ("CHAPTER II", "", "Chapter II"),
        ("CHAPTER III", "", "Chapter III"),
        ("CHAPTER IV", "", "Chapter IV"),
        ("CHAPTER VI", "", "Chapter VI"),
        ("CHAPTER VII", "", "Chapter VII"),
        ("CHAPTER VIII", "", "Chapter VIII"),
        ("CHAPTER IX", "", "Chapter IX"),
        ("CHAPTER XL", "", "Chapter XL"),
        ("CHAPTER 12", "", "Chapter 12"),
        ("PART II", "", "Part II"),
        ("PART XL", "", "Part XL"),
        # Roman numerals >= 40 (XL, XLI, L, LX, XC, C, D, M, MDCCCLIII) stay uppercase in ALL-CAPS titles:
        ("APPENDIX XL: THE LAHORE FAMILY", "", "Appendix XL: the Lahore Family"),
        ("APPENDIX XLI: THE JAMMU FAMILY", "", "Appendix XLI: the Jammu Family"),
        ("APPENDIX L: SYNCHRONISTIC TABLE", "", "Appendix L: Synchronistic Table"),
        ("APPENDIX LX: RETURNS", "", "Appendix LX: Returns"),
        ("APPENDIX XC: CENSUS", "", "Appendix XC: Census"),
        ("APPENDIX C: LIST OF REFERENCES", "", "Appendix C: List of References"),
        ("INSCRIPTION DATED MDCCCLIII", "", "Inscription Dated MDCCCLIII"),
        # Negative leave-alone cases: real delimiters still split cleanly into (label, display_title):
        ("CHAPTER II: Population", "CHAPTER II", "Population"),
        ("CHAPTER XL: Politics at the Smithy", "CHAPTER XL", "Politics at the Smithy"),
        ("CHAPTER LXI: The End", "CHAPTER LXI", "The End"),
        ("CHAPTER II.—THE GUPTAS", "CHAPTER II", "The Guptas"),
        ("PART II, Section 3", "PART II", "Section 3"),
        ("I.1 Foo", "I.1", "Foo"),
        ("I.1. Indra, the Rain-Giver", "I.1", "Indra, the Rain-Giver"),
        ("IV.—The Indian Civil Service (1884)", "IV", "The Indian Civil Service (1884)"),
        ("1583–91. RALPH FITCH", "1583–91", "Ralph Fitch"),
        (
            "D. Statement to the Select Committee on East India Finance, 1871",
            "",
            "D. Statement to the Select Committee on East India Finance, 1871",
        ),
        ("CIVIL JUSTICE FOR AGRICULTURISTS.", "", "Civil Justice for Agriculturists"),
    ],
)
def test_split_display_title_never_bisects_numerals_and_preserves_full_roman_range(
    raw_title: str, expected_label: str, expected_display: str
) -> None:
    assert split_display_title(raw_title) == (expected_label, expected_display)

"""Regression and leave-alone invariant tests for index folio boundaries, reading display titles,
Typst `<unclear>` editorial rendering, and word-boundary section-title clipping.
"""

from __future__ import annotations

from akshara.compiler.index_links import linkify_index_folios_html, linkify_index_folios_tagged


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

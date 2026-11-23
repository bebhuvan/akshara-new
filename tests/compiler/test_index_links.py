"""Unit tests for shared index-locator linking rules (D63 / Step 4c)."""

from __future__ import annotations

from akshara.compiler.render_hugo import _collect_folio_targets, linkify_index_folios_html
from akshara.compiler.render_web import _collect_emitted_folio_targets


def _sec(slug: str, kind: str, pages: list[tuple[int, str | None]]) -> dict:
    return {
        "slug": slug,
        "kind": kind,
        "title": slug,
        "nodes": [{"kind": "page_anchor", "page_number": p, "printed_folio": fol} for p, fol in pages],
        "footnotes": [],
    }


def test_frontmatter_never_hijacks_arabic_folios_while_roman_preface_resolves() -> None:
    sections = [
        _sec("01-title", "frontmatter", [(1, None), (2, "leaf 2"), (3, "3")]),
        _sec("02-preface", "preface", [(4, "xii"), (5, "4")]),
        _sec("03-chapter-i", "chapter", [(10, "3"), (11, "4")]),
        _sec("04-appendix", "appendix", [(50, "102")]),
    ]
    hugo_targets = _collect_folio_targets(sections)
    web_targets = _collect_emitted_folio_targets(sections)
    for t in (hugo_targets, web_targets):
        # Chapter Arabic folio beats frontmatter/preface even if frontmatter had "3" or "4"
        assert t["3"] == ("03-chapter-i", 10)
        assert t["4"] == ("03-chapter-i", 11)
        # Unnumbered frontmatter leaves never become Arabic locator "1" or "2"
        assert "1" not in t and "2" not in t and "leaf 2" not in t
        # Roman preface folios stay resolvable
        assert t["xii"] == ("02-preface", 4)
        assert t["102"] == ("04-appendix", 50)


def test_abbreviated_ranges_expand_and_normal_or_descending_ranges_behave() -> None:
    targets = {
        "5": ("01-ch", 5),
        "12": ("01-ch", 12),
        "15": ("01-ch", 15),
        "49": ("01-ch", 49),
        "91": ("02-ch", 91),
        "190": ("04-ch", 190),
        "191": ("04-ch", 191),
        "200": ("04-ch", 200),
        "234": ("05-ch", 234),
        "235": ("05-ch", 235),
        "329": ("06-ch", 329),
        "349": ("06-ch", 349),
    }

    def href(s: str, p: int) -> str:
        return f"{s}.html#page-{p}"

    out = linkify_index_folios_html("Cotton, 234–5, 329–49, 190-91, 12–15.", folio_targets=targets, build_href=href)
    assert '<a class="index-folio-link" href="05-ch.html#page-235">5</a>' in out
    assert '<a class="index-folio-link" href="06-ch.html#page-349">49</a>' in out
    assert '<a class="index-folio-link" href="04-ch.html#page-191">91</a>' in out
    assert '<a class="index-folio-link" href="01-ch.html#page-15">15</a>' in out
    assert (
        '<a class="index-folio-link" href="05-ch.html#page-234">234</a>–'
        '<a class="index-folio-link" href="05-ch.html#page-235">5</a>' in out
    )
    assert 'href="01-ch.html#page-5"' not in out

    # Descending invalid abbreviated range ("234–1") must NOT link to page 1
    bad = linkify_index_folios_html("Bad, 234–1.", folio_targets={**targets, "1": ("01-ch", 1)}, build_href=href)
    assert "#page-1" not in bad


def test_structural_and_latin_prefixes_never_link() -> None:
    targets = {
        "1": ("00", 1),
        "3": ("01", 3),
        "5": ("01", 5),
        "14": ("01", 14),
        "41": ("02", 41),
        "v": ("00", 5),
        "i": ("00", 1),
        "iii": ("00", 3),
    }

    def href(s: str, p: int) -> str:
        return f"{s}.html#page-{p}"

    txt = "See Jones, q. v.; cf. ch. i, chap. iii, Appx. V, Vol. III, j. q. 41; but p. 14."
    out = linkify_index_folios_html(txt, folio_targets=targets, build_href=href)
    assert "q. v." in out and ">v<" not in out
    assert "ch. i," in out and "chap. iii," in out and "Appx. V," in out and "Vol. III," in out
    assert "j. q. 41;" in out
    assert '<a class="index-folio-link" href="01.html#page-14">14</a>' in out


def test_per_entry_volume_state_guard_links_matching_volume_only() -> None:
    targets = {
        "6": ("01-ch", 6),
        "10": ("01-ch", 10),
        "23": ("01-ch", 23),
        "45": ("01-ch", 45),
        "96": ("02-ch", 96),
        "vii": ("00-pref", 4),
        "i": ("00-pref", 1),
        "ii": ("00-pref", 2),
        "iii": ("00-pref", 3),
    }

    def href(s: str, p: int) -> str:
        return f"{s}.html#page-{p}"

    line = "Buchanan, vii, 6; i. 23, 45; ii. 10; iii. 96."
    out = linkify_index_folios_html(line, folio_targets=targets, build_href=href, book_volume=3)
    # Comma-separated vii, 6 remains linked
    assert '<a class="index-folio-link" href="00-pref.html#page-4">vii</a>' in out
    assert '<a class="index-folio-link" href="01-ch.html#page-6">6</a>' in out
    # Volume markers i., ii., iii. are never linked, and Vol. I/II page numbers are suppressed
    assert "#page-23" not in out and "#page-45" not in out and "#page-10" not in out
    assert ">i<" not in out and ">ii<" not in out and ">iii<" not in out
    # Matching Vol. III entry (96) IS linked
    assert '<a class="index-folio-link" href="02-ch.html#page-96">96</a>' in out

    # Multi-line entry where line 1 ends in '.' and line 2 starts with lowercase 'ii. 10; iii. 96.'
    state: list[int | None] = [None]
    line1 = "Buchanan, i. 23, 45."
    out1 = linkify_index_folios_html(
        line1, folio_targets=targets, build_href=href, book_volume=3, entry_volume_state=state
    )
    out2 = linkify_index_folios_html(
        "ii. 10; iii. 96.",
        folio_targets=targets,
        build_href=href,
        allow_leading_locator=False,
        book_volume=3,
        entry_volume_state=state,
    )
    assert "#page-23" not in out1 and "#page-45" not in out1
    assert "#page-10" not in out2 and ">ii<" not in out2 and ">iii<" not in out2
    assert '<a class="index-folio-link" href="02-ch.html#page-96">96</a>' in out2

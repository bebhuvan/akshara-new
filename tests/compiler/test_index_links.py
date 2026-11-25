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


def test_multivolume_markers_after_space_html_tags_and_breaks() -> None:
    from akshara.compiler.index_links import index_line_continues_locators

    targets = {
        "1": ("01-front", 1),
        "2": ("01-front", 2),
        "3": ("02-contents", 5),
        "10": ("03-ch", 24),
        "11": ("03-ch", 25),
        "15": ("03-ch", 29),
        "25": ("03-ch", 39),
        "143": ("04-ch", 159),
        "193": ("04-ch", 209),
        "240": ("05-ch", 256),
        "274": ("06-ch", 300),
        "342": ("07-ch", 368),
        "465": ("09-ch", 513),
        "466": ("09-ch", 514),
        "i": ("01-front", 1),
        "ii": ("01-front", 2),
        "iii": ("02-contents", 5),
    }

    def href(s: str, p: int) -> str:
        return f"{s}.html#page-{p}"

    # 1. Volume marker preceded by word + space ("and i. 2, 10, ...")
    acc = "Accommodation for travellers. See <em>Choultry</em>, Inn, and i. 2, 10, 11, 15, 274. ii. 175. iii. 465, 466."
    out_acc = linkify_index_folios_html(acc, folio_targets=targets, build_href=href, book_volume=3)
    for leaked in ("#page-1", "#page-2", "#page-24", "#page-25", "#page-29", "#page-300"):
        assert leaked not in out_acc, out_acc
    assert '<a class="index-folio-link" href="09-ch.html#page-513">465</a>' in out_acc
    assert '<a class="index-folio-link" href="09-ch.html#page-514">466</a>' in out_acc

    # 2. Volume marker after closing HTML tag
    mys = "<em>Mysore, &amp;c.</em> i. 193."
    out_mys = linkify_index_folios_html(mys, folio_targets=targets, build_href=href, book_volume=3)
    assert "<a " not in out_mys

    # 3. Volume marker after bare number
    bah = "Bahadury Pagoda, 310 iii. 25."
    out_bah = linkify_index_folios_html(bah, folio_targets=targets, build_href=href, book_volume=3)
    assert ">iii<" not in out_bah
    assert '<a class="index-folio-link" href="03-ch.html#page-39">25</a>' in out_bah

    # 4. Multi-line Roman volume continuation via the live D65 two-line API (`linkify_index_entry_lines`)
    from akshara.compiler.index_links import linkify_index_entry_lines

    kal_lines = ["<em>Kalikantama</em>, iii.", "342."]
    out_kal = "<br>".join(
        linkify_index_entry_lines(kal_lines, kal_lines, folio_targets=targets, build_href=href, book_volume=3)
    )
    assert "#page-5" not in out_kal and ">iii<" not in out_kal
    assert '<a class="index-folio-link" href="07-ch.html#page-368">342</a>' in out_kal

    jai_lines = ["<em>Jainas</em>, i.", "143, 240."]
    out_jai = "<br>".join(
        linkify_index_entry_lines(jai_lines, jai_lines, folio_targets=targets, build_href=href, book_volume=3)
    )
    assert "<a " not in out_jai

    # 5. Cross-line continuation + guards against false Roman volume markers ("q. v.", "Henry V.", single-vol Roman)
    assert index_line_continues_locators("Kalikantama, iii.") is True
    assert index_line_continues_locators("See Mysore, q. v.") is False
    assert index_line_continues_locators("See chap. ii.") is False

    state: list[int | None] = [None]
    l1 = linkify_index_folios_html(
        "<em>Kalikantama</em>, iii.", folio_targets=targets, build_href=href, book_volume=3, entry_volume_state=state
    )
    assert "<a " not in l1 and state == [3]
    l2 = linkify_index_folios_html(
        "342.",
        folio_targets=targets,
        build_href=href,
        allow_leading_locator=True,
        book_volume=3,
        entry_volume_state=state,
    )
    assert '<a class="index-folio-link" href="07-ch.html#page-368">342</a>' in l2

    # q.v. and structural Roman in multi-volume index stay unlinked and do NOT clobber entry_volume_state
    state2: list[int | None] = [None]
    out_qv = linkify_index_folios_html(
        "See Mysore, q. v.", folio_targets=targets, build_href=href, book_volume=3, entry_volume_state=state2
    )
    assert "<a " not in out_qv and state2 == [None]

    # Single-volume index still allows Roman preface folio at end of line
    out_single = linkify_index_folios_html("Preface, iii.", folio_targets=targets, build_href=href, book_volume=None)
    assert '<a class="index-folio-link" href="02-contents.html#page-5">iii</a>' in out_single


def test_volume_mark_followed_by_another_volume_mark_is_not_a_folio() -> None:
    """journey-from-madras-vol-iii general index, PDF p. 584: the 1807 index prints
    "Ravenshaw, Mr. a collector in Canara, iii. i. 33, 75, 102." (checked on the scan). The first
    "iii." is a volume mark followed by another volume mark; it must not be linked to contents page iii."""
    targets = {
        "iii": ("02-contents", 5),
        "33": ("03-ch", 50),
        "75": ("03-ch", 92),
        "102": ("04-ch", 120),
    }

    def href(s: str, p: int) -> str:
        return f"{s}.html#page-{p}"

    line = "Ravenshaw, Mr. a collector in <em>Canara</em>, iii. i. 33, 75, 102."
    out = linkify_index_folios_html(line, folio_targets=targets, build_href=href, book_volume=3)
    # "iii." is a volume mark; the printed "i." then governs 33, 75, 102, so they stay unlinked (the
    # pages are in fact Vol. III's, "i." being most likely a printer's slip for "1,"; no link beats a wrong one).
    assert "<a " not in out, out

    # The same shape in a single-volume book still leaves both marks unlinked.
    out_single = linkify_index_folios_html(line, folio_targets=targets, build_href=href)
    assert ">iii<" not in out_single, out_single


def test_chains_of_volume_marks_and_a_mark_chain_at_line_end_are_not_folios() -> None:
    targets = {"ii": ("02-contents", 4), "iii": ("02-contents", 5), "33": ("03-ch", 50)}

    def href(s: str, p: int) -> str:
        return f"{s}.html#page-{p}"

    three = linkify_index_folios_html("Foo, iii. ii. i. 33.", folio_targets=targets, build_href=href, book_volume=3)
    assert "<a " not in three, three
    line_end = linkify_index_folios_html("Foo, iii. ii.", folio_targets=targets, build_href=href, book_volume=3)
    assert "<a " not in line_end, line_end


def test_page_ranges_in_roman_stay_linked_in_a_single_volume_book() -> None:
    """judicial-revenue-systems-india-rammohun-1832 prints "p. ix. x." for a range of preface pages; with no
    volume number known, the mark-chain rule must not touch it."""
    targets = {"ix": ("00-pref", 9), "x": ("00-pref", 10)}

    def href(s: str, p: int) -> str:
        return f"{s}.html#page-{p}"

    out = linkify_index_folios_html("Courts, origin of, p. ix. x.", folio_targets=targets, build_href=href)
    assert '<a class="index-folio-link" href="00-pref.html#page-9">ix</a>' in out, out


def test_uppercase_roman_numerals_never_link_to_lowercase_folios() -> None:
    """Regnal numbers, table numbers and initials printed in capitals are not page references (D70):
    early-history-of-india-1924 "Govinda II, III, IV, Rāshtrakūṭa kings", imperial-gazetteer-of-india-vol-03
    "Tables: I. Areas, cultivable", modern-religious-movements-india "Ramanan, V. V." were all linked to
    front-matter pages i–v through the lowercase fallback. 135 such links in 13 books, none genuine."""
    targets = {
        "i": ("01-front", 1),
        "ii": ("01-front", 2),
        "iii": ("02-pref", 3),
        "iv": ("02-pref", 4),
        "v": ("02-pref", 5),
        "vii": ("02-pref", 7),
        "25": ("05-ch", 67),
    }

    def href(s: str, p: int) -> str:
        return f"{s}.html#page-{p}"

    for line in (
        "Govinda II, III, IV, Rāshtrakūṭa kings, 25.",
        "Tables: I. Areas, cultivable, 25.",
        "Ramanan, V. V., 25.",
    ):
        out = linkify_index_folios_html(line, folio_targets=targets, build_href=href)
        assert "01-front" not in out and "02-pref" not in out, out
        assert '<a class="index-folio-link" href="05-ch.html#page-67">25</a>' in out, out

    # Lowercase front-matter citations still link, and a folio printed in capitals still matches exactly.
    out_lower = linkify_index_folios_html("Buchanan, vii, 25.", folio_targets=targets, build_href=href)
    assert '<a class="index-folio-link" href="02-pref.html#page-7">vii</a>' in out_lower
    upper_targets = {**targets, "XII": ("03-intro", 12)}
    out_upper = linkify_index_folios_html("Dedication, XII, 25.", folio_targets=upper_targets, build_href=href)
    assert '<a class="index-folio-link" href="03-intro.html#page-12">XII</a>' in out_upper


def test_index_links_guard_midword_roman_thousands_pence_and_linewrapped_era() -> None:
    from akshara.compiler.index_links import linkify_index_entry_lines

    targets = {
        "i": ("00-pref", 1),
        "1": ("01-ch", 1),
        "4": ("01-ch", 4),
        "10": ("01-ch", 10),
        "130": ("02-ch", 130),
        "166": ("02-ch", 166),
        "184": ("03-ch", 184),
        "244": ("04-ch", 244),
        "286": ("04-ch", 286),
        "302": ("05-ch", 302),
        "303": ("05-ch", 303),
    }

    def href(s: str, p: int) -> str:
        return f"{s}.html#page-{p}"

    # 1. Mid-word Persian izafat `-i-` never links (`Kuh-i-Mubārak`, `Band-i-mudat`).
    for persian in ("Kuh-i-Mubārak, 10.", "Band-i-mudat, 10."):
        out = linkify_index_folios_html(persian, folio_targets=targets, build_href=href)
        assert ">i<" not in out, out
        assert "#page-10" in out

    # 2. Thousands & currency figures (`Rs. 10,000`) never link, while compact page lists (`166,244`, `302,303`) DO.
    out_cur = linkify_index_folios_html("Salary (Rs. 5 to Rs. 10,000), 286.", folio_targets=targets, build_href=href)
    assert "#page-10" not in out_cur, out_cur
    assert "#page-286" in out_cur
    out_list = linkify_index_folios_html("Trade, 166,244; silver, 302,303.", folio_targets=targets, build_href=href)
    assert "#page-166" in out_list and "#page-302" in out_list

    # 3. Shillings/pence (`1s. 4d.`, `1d.`) never link even across inline emphasis tags.
    out_pence = linkify_index_folios_html(
        "Exchange fell to 1s. 4<em>d.</em>, 286; duty <em>1</em>d., 10.", folio_targets=targets, build_href=href
    )
    assert "#page-4" not in out_pence and '#page-1"' not in out_pence, out_pence
    assert "#page-286" in out_pence and "#page-10" in out_pence

    # 4. Line-wrapped B.C. dates (`(250–130\n<sc>B. C.</sc>)` and `184\nB.C.`) never link as page numbers.
    raw_lines = ["Graeco-Bactrian kings (250–130", "<sc>B. C.</sc>), 286; founded 184", "B. C., 10."]
    html_lines = [
        "Graeco-Bactrian kings (250–130",
        '<span class="sc">B. C.</span>), 286; founded 184',
        "B. C., 10.",
    ]
    linked = linkify_index_entry_lines(raw_lines, html_lines, folio_targets=targets, build_href=href)
    joined = "<br>".join(linked)
    assert "#page-130" not in joined and "#page-184" not in joined, joined
    assert "#page-286" in joined and "#page-10" in joined

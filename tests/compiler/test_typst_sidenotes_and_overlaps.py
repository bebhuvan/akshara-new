"""Tests for Typst print SVG cover fallback, zero-overlap typography, and outer-margin sidenotes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf as fitz

from akshara.compiler.covers import generate_series_cover_assets
from akshara.compiler.reading_edition import build_reading_edition
from akshara.compiler.render_typst import render_typst_pdf
from akshara.validation.compiled_edition import inspect_print_pdf_overlaps
from akshara.validation.compiled_edition_surfaces import (
    check_print_surface,
    find_pdf_offpage_spans,
)


def _base_master(
    book_id: str, sections: list[dict[str, Any]], *, title: str = "Archival Test Edition"
) -> dict[str, Any]:
    return {
        "book_id": book_id,
        "edition_tier": "source_certified",
        "metadata": {
            "title": title,
            "subtitle": "Diplomatic Test Copy",
            "authors": ["Test Editor"],
            "publication_year": 1887,
            "imprint": "London: Printed for the Archive",
            "language": "en",
        },
        "sections": sections,
    }


def test_typst_cover_svg_fallback_renders_page_one_cover(tmp_path: Path) -> None:
    ed = tmp_path / "ed_svg_cover"
    ed.mkdir(parents=True)
    master = _base_master(
        "svg-cover-fallback",
        [
            {
                "slug": "01-ch",
                "kind": "chapter",
                "title": "Chapter I",
                "nodes": [
                    {"kind": "page_anchor", "page_number": 1, "printed_folio": "1"},
                    {"kind": "paragraph", "tagged_text": "Body text on the opening page."},
                ],
                "footnotes": [],
            }
        ],
        title="The Commentary of Father Monserrate",
    )
    generate_series_cover_assets(master, ed / "cover.svg")
    assert (ed / "cover.svg").is_file()
    assert not (ed / "cover.png").exists()

    rd = build_reading_edition(master)
    res1 = render_typst_pdf(rd, ed / "print", cover_png=None)
    pdf1 = Path(res1["pdf_path"]).read_bytes()
    typ_txt = Path(res1["typ_path"]).read_text(encoding="utf-8")

    assert not (ed / "cover.png").exists(), "Fallback must not leave untracked cover.png in edition_root"
    assert not list((ed / "print").glob(".typst-*")), "Temp staging dirs must be cleaned up"
    assert ".typst-" not in typ_txt

    with fitz.open(res1["pdf_path"]) as doc:
        assert len(doc[0].get_images()) >= 1, "Page 1 of Print PDF must embed rasterized cover from cover.svg"

    res2 = render_typst_pdf(rd, ed / "print2", cover_png=None)
    assert pdf1 == Path(res2["pdf_path"]).read_bytes(), "SVG cover fallback rebuilds must be byte-identical"


def test_typst_zero_overlaps_devanagari_footnotes_star_callouts_and_italic_boundaries(tmp_path: Path) -> None:
    from akshara.compiler.render_typst import _typst_font_paths

    fpaths = _typst_font_paths()
    assert any(Path(p).name == "ebgaramond" for p in fpaths)
    assert any(Path(p).name == "fonts" for p in fpaths)

    master = _base_master(
        "overlap-regressions",
        [
            {
                "slug": "01-ch",
                "kind": "chapter",
                "title": "Village Officials & Currency",
                "nodes": [
                    {"kind": "page_anchor", "page_number": 53, "printed_folio": "53"},
                    {
                        "kind": "heading",
                        "tagged_text": "<i>BRAHMAN,[[NOTE:fn1:1:*]] OR THE UNIVERSAL SOUL.</i>",
                    },
                    {
                        "kind": "paragraph",
                        "tagged_text": (
                            "and jackals (even <i>s</i>rama<i>n</i>a-brâhma<i>n</i>am, mendicants and Brâhmans), "
                            "have passed since he was engaged as a factor[[NOTE:fn2:1:2]] at a salary of 10 <i>l</i>. "
                            "per annum, raised by President Rastell and his Council to 80 <i>l</i>. per annum."
                        ),
                    },
                    {
                        "kind": "paragraph",
                        "tagged_text": (
                            "66<i>a</i> + 17 <i>a</i>/2 + 17 × 0 = 100<i>x x</i> = <sup>74½</sup><i>a</i>/100, "
                            "or say 75<i>a</i>/100 or ¾<i>a</i>; <i>i.e.</i>, the cost between the money-lender "
                            "(<i>sowcar</i>, <i>baniya</i> or <i>mahajan</i>) and the policy of <sup>‘</sup>rigid "
                            "economy in every branch of the public service’ across the Presidency."
                        ),
                    },
                    {
                        "kind": "table",
                        "column_count": 2,
                        "header_rows": [{"cells": [{"tagged_text": "Head"}, {"tagged_text": "Value"}]}],
                        "body_rows": [
                            {
                                "role": "total",
                                "cells": [
                                    {"tagged_text": "Total Merchandise[[NOTE:fn3:1:*]] (Private)"},
                                    {"tagged_text": "31·44 [[NOTE:fn4:1:*]] add", "align": "right"},
                                ],
                            }
                        ],
                    },
                ],
                "footnotes": [
                    {
                        "note_id": "fn1",
                        "label": "*",
                        "page_number": 53,
                        "printed_folio": "53",
                        "tagged_text": (
                            "First note ending on Devanagari ascenders and descenders पक्कड़ुड़ु ड़ुड़ु पक्कड़ुड़ु ड़ुड़ु "
                            "पक्कड़ुड़ु ड़ुड़ु पक्कड़ुड़ु ड़ुड़ु पक्कड़ुड़ु ड़ुड़ु पक्कड़ुड़ु ड़ुड़ु."
                        ),
                    },
                    {
                        "note_id": "fn2",
                        "label": "2",
                        "page_number": 53,
                        "printed_folio": "53",
                        "tagged_text": (
                            "Some other village officials mentioned in Sanskrit works are:— Grâma-goduh, the man who "
                            "milks the cows; Pâ<i>n</i>. <i>G</i>anapâ<i>th</i>a, 218."
                        ),
                    },
                    {
                        "note_id": "fn3",
                        "label": "*",
                        "page_number": 53,
                        "printed_folio": "53",
                        "tagged_text": "Includes coasting trade.",
                    },
                    {
                        "note_id": "fn4",
                        "label": "*",
                        "page_number": 53,
                        "printed_folio": "53",
                        "tagged_text": "Added from supplementary treasury accounts.",
                    },
                ],
            }
        ],
    )
    rd = build_reading_edition(master)
    res = render_typst_pdf(rd, tmp_path / "print")
    pdf_path = Path(res["pdf_path"])

    stats = inspect_print_pdf_overlaps(pdf_path)
    assert stats["overlap_pages"] == 0, stats
    assert stats["table_overlap_pages"] == 0, stats
    assert stats["total_overlaps"] == 0, stats
    assert stats["offpage_pages"] == 0, stats
    assert find_pdf_offpage_spans(pdf_path, trim_margin_pt=4.0) == []

    with fitz.open(pdf_path) as doc:
        star_fonts = [
            sp["font"]
            for pg in doc
            for blk in pg.get_text("dict")["blocks"]
            for ln in blk.get("lines", [])
            for sp in ln.get("spans", [])
            if sp["text"].strip() == "*"
        ]
        assert star_fonts and all("Italic" not in f for f in star_fonts), (
            f"Symbolic asterisk callout must be upright, got {star_fonts}"
        )


def test_typst_outer_margin_sidenotes_preserve_indent_dedup_locus_and_mirror_recto_verso(tmp_path: Path) -> None:
    prose = (
        "This diplomatic paragraph carries enough words to wrap cleanly across at least two full lines in the "
        "six-by-nine inch print edition so first-line indentation can be measured accurately."
    )
    nodes: list[dict[str, Any]] = [
        {"kind": "page_anchor", "page_number": 65, "printed_folio": "65"},
        {"kind": "paragraph", "tagged_text": f"Opening paragraph without indent. {prose}"},
        {"kind": "paragraph", "tagged_text": f"Baseline indented paragraph. {prose}"},
        {
            "kind": "paragraph",
            "tagged_text": f"Host paragraph with outer gloss. {prose}",
            "margin_notes": [{"role": "gloss", "tagged_text": "Shoulder gloss on recto"}],
        },
        {
            "kind": "paragraph",
            "tagged_text": f"First locus host paragraph. {prose}",
            "margin_notes": [{"role": "locus", "tagged_text": "<sc>BOOK</sc> I. <sc>CHAP.</sc> 1. ———— 1577."}],
        },
        {
            "kind": "paragraph",
            "tagged_text": f"Duplicate locus host on same page. {prose}",
            "margin_notes": [{"role": "locus", "tagged_text": "<sc>book i. chap. 1.</sc> ──────── 1577."}],
        },
    ]
    for idx in range(1, 10):
        nodes.append(
            {
                "kind": "paragraph",
                "tagged_text": f"[[FOLIO:{65 + idx}:{65 + idx}]]Continuation paragraph {idx} pushing onto verso. {prose}",
                "margin_notes": [{"role": "gloss", "tagged_text": f"Note {idx} beside folio"}],
            }
        )

    master = _base_master(
        "sidenotes-recto-verso",
        [{"slug": "01-ch", "kind": "chapter", "title": "Chapter I", "nodes": nodes, "footnotes": []}],
    )
    rd = build_reading_edition(master)
    res = render_typst_pdf(rd, tmp_path / "print")
    pdf_path = Path(res["pdf_path"])

    stats = inspect_print_pdf_overlaps(pdf_path)
    assert stats["overlap_pages"] == 0, stats
    assert stats["offpage_pages"] == 0, stats
    assert find_pdf_offpage_spans(pdf_path, trim_margin_pt=4.0) == []

    with fitz.open(pdf_path) as doc:
        full_text = " ".join(" ".join(pg.get_text() for pg in doc).split())
        assert "————" not in full_text, "Decorative shoulder-box dash rules must be stripped from locus notes"
        assert full_text.lower().count("chap. 1. 1577") == 1, "Duplicate locus on same PDF page must be deduplicated"

        baseline_x0: float | None = None
        host_x0: float | None = None
        recto_gloss_x: list[tuple[float, float]] = []
        verso_gloss_x: list[tuple[float, float]] = []

        for p_idx, pg in enumerate(doc):
            pno = p_idx + 1
            for blk in pg.get_text("dict")["blocks"]:
                for ln in blk.get("lines", []):
                    ltxt = "".join(s["text"] for s in ln["spans"]).strip()
                    x0 = ln["spans"][0]["bbox"][0]
                    x1 = ln["spans"][-1]["bbox"][2]
                    if ltxt.startswith("Baseline indented paragraph."):
                        baseline_x0 = x0
                    elif ltxt.startswith("Host paragraph with outer gloss."):
                        host_x0 = x0
                    elif "Shoulder gloss" in ltxt or ltxt.startswith("Note "):
                        if pno % 2 == 1:
                            recto_gloss_x.append((x0, x1))
                        else:
                            verso_gloss_x.append((x0, x1))

        assert baseline_x0 is not None and host_x0 is not None
        assert abs(host_x0 - baseline_x0) < 0.6, (
            f"Sidenote dropped host paragraph 1.1em first-line indent: host={host_x0} vs baseline={baseline_x0}"
        )
        assert recto_gloss_x and all(x0 >= 366.0 and x1 <= 426.0 for x0, x1 in recto_gloss_x), recto_gloss_x
        assert verso_gloss_x and all(x0 >= 6.0 and x1 <= 66.0 for x0, x1 in verso_gloss_x), verso_gloss_x


def test_typst_dense_sidenote_stack_and_long_note_gracefully_cut_in_without_clipping(tmp_path: Path) -> None:
    long_240 = (
        "Notice of Mr. Henshaw's having recommended a large proportion of the grain imports to be exported "
        "immediately to the Continent during the scarcity of 1804, with calculations on the duties collected "
        "at the Bombay Custom House thereon."
    )
    assert len(long_240) > 180

    nodes: list[dict[str, Any]] = [
        {"kind": "page_anchor", "page_number": 209, "printed_folio": "209"},
        {"kind": "paragraph", "tagged_text": "Opening line of the famine report appendix[[NOTE:fn1:1:1]]."},
        {"kind": "paragraph", "tagged_text": "Reference indented paragraph before cut-in check."},
        {
            "kind": "paragraph",
            "tagged_text": "Paragraph preceded by >180-char archival abstract that must keep its 1.1em indent.",
            "margin_notes": [{"role": "gloss", "tagged_text": long_240}],
        },
    ]
    for i in range(1, 17):
        nodes.append(
            {
                "kind": "paragraph",
                "tagged_text": f"Short dense clause {i} on the same printed leaf.",
                "margin_notes": [
                    {
                        "role": "gloss",
                        "tagged_text": f"Dense marginal abstract {i} detailing grain shipments and pass notes in 1804.",
                    }
                ],
            }
        )

    master = _base_master(
        "dense-overflow-test",
        [
            {
                "slug": "01-app",
                "kind": "appendix",
                "title": "Appendix D",
                "nodes": nodes,
                "footnotes": [
                    {
                        "note_id": "fn1",
                        "label": "1",
                        "page_number": 209,
                        "printed_folio": "209",
                        "tagged_text": ("Tall archival footnote at the bottom of the page. " * 14).strip(),
                    }
                ],
            }
        ],
    )
    rd = build_reading_edition(master)
    res = render_typst_pdf(rd, tmp_path / "print")
    pdf_path = Path(res["pdf_path"])

    stats = inspect_print_pdf_overlaps(pdf_path)
    assert stats["overlap_pages"] == 0, stats
    assert stats["offpage_pages"] == 0, stats
    assert find_pdf_offpage_spans(pdf_path, trim_margin_pt=4.0) == []

    with fitz.open(pdf_path) as doc:
        txt = " ".join(" ".join(pg.get_text() for pg in doc).split()).replace("\xad ", "").replace("\xad", "")
        assert "Bombay Custom House thereon." in txt
        for i in range(1, 17):
            assert f"Dense marginal abstract {i}" in txt

        ref_x0: float | None = None
        after_long_x0: float | None = None
        for pg in doc:
            for blk in pg.get_text("dict")["blocks"]:
                for ln in blk.get("lines", []):
                    ltxt = "".join(s["text"] for s in ln["spans"]).strip()
                    if ltxt.startswith("Reference indented paragraph"):
                        ref_x0 = ln["spans"][0]["bbox"][0]
                    elif ltxt.startswith("Paragraph preceded by >180-char"):
                        after_long_x0 = ln["spans"][0]["bbox"][0]
        assert ref_x0 is not None and after_long_x0 is not None
        assert abs(after_long_x0 - ref_x0) < 0.6, f"Cut-in fallback lost 1.1em indent: got {after_long_x0} vs {ref_x0}"


def test_typst_glossary_hanging_indent_and_title_leaf_frontmatter(tmp_path: Path) -> None:
    rd = build_reading_edition(
        _base_master(
            "glossary-and-title-leaf",
            [
                {
                    "slug": "00-frontmatter",
                    "kind": "frontmatter",
                    "title": "Frontmatter",
                    "display_title": "Frontmatter",
                    "is_title_leaf_frontmatter": True,
                    "start_page": 1,
                    "nodes": [
                        {"kind": "page_anchor", "page_number": 1, "printed_folio": "i"},
                        {"kind": "heading", "tagged_text": "POVERTY AND UN-BRITISH RULE IN INDIA"},
                        {"kind": "paragraph", "tagged_text": "BY DADABHAI NAOROJI"},
                        {"kind": "imprint", "tagged_text": "LONDON: SWAN SONNENSCHEIN & CO., LIM."},
                    ],
                    "footnotes": [],
                },
                {
                    "slug": "01-glossary",
                    "kind": "appendix",
                    "title": "Glossary",
                    "nodes": [
                        {"kind": "page_anchor", "page_number": 2, "printed_folio": "2"},
                        {
                            "kind": "paragraph",
                            "glossary_entry": True,
                            "tagged_text": (
                                "<b>Abkari</b> — Revenue derived from duties levied on the manufacture and sale of "
                                "intoxicating liquors and drugs across British India, see page [[IDXLINK:1:i]]."
                            ),
                        },
                    ],
                    "footnotes": [],
                },
            ],
        )
    )
    # Preserve W3 flags across reading_edition if reading_edition does not yet forward them on this branch
    rd["sections"][0]["is_title_leaf_frontmatter"] = True
    for n in rd["sections"][1]["nodes"]:
        if n.get("kind") == "paragraph":
            n["glossary_entry"] = True

    res = render_typst_pdf(rd, tmp_path / "print")
    pdf_path = Path(res["pdf_path"])

    with fitz.open(pdf_path) as doc:
        toc_titles = [t[1] for t in doc.get_toc()]
        assert "Frontmatter" not in toc_titles
        assert "Glossary" in toc_titles

        front_pages = [pg for pg in doc if "SWAN SONNENSCHEIN" in pg.get_text()]
        assert len(front_pages) == 1
        assert "Frontmatter" not in front_pages[0].get_text()

        gl_page = next(pg for pg in doc if "Abkari" in pg.get_text())
        gl_lines: list[float] = []
        for blk in gl_page.get_text("dict")["blocks"]:
            for ln in blk.get("lines", []):
                ltxt = "".join(s["text"] for s in ln["spans"]).strip()
                if "Abkari" in ltxt or "intoxicating" in ltxt:
                    gl_lines.append(ln["spans"][0]["bbox"][0])
        assert len(gl_lines) >= 2 and gl_lines[1] - gl_lines[0] >= 12.0, (
            f"Expected >=1.3em hanging indent on glossary entry lines, got x0={gl_lines}"
        )


def test_print_surface_validator_flags_offpage_spans(tmp_path: Path) -> None:
    ed = tmp_path / "ed_offpage"
    pdir = ed / "print"
    pdir.mkdir(parents=True)

    # First verify a valid Typst PDF passes check_print_surface cleanly
    rd = build_reading_edition(
        _base_master(
            "valid-print",
            [
                {
                    "slug": "01-ch",
                    "kind": "chapter",
                    "title": "Chapter I",
                    "nodes": [{"kind": "paragraph", "tagged_text": "Clean text inside margins."}],
                    "footnotes": [],
                }
            ],
        )
    )
    render_typst_pdf(rd, pdir)
    clean_errs: list[dict[str, Any]] = []
    check_print_surface(ed, clean_errs)
    assert clean_errs == []

    # Compile a broken off-page text span beyond the right edge and verify check_print_surface catches it
    import typst

    from akshara.compiler.house_type import house_font_dir

    bad_typ = pdir / "valid-print.typ"
    bad_typ.write_text(
        '#set text(font: "EB Garamond", size: 11pt)\n'
        "#set page(width: 6in, height: 9in)\n"
        "Body text.#place(dx: 5.5in)[CLIPPED_OFFPAGE_TEXT]\n",
        encoding="utf-8",
    )
    typst.compile(str(bad_typ), output=str(pdir / "valid-print.pdf"), font_paths=[str(house_font_dir())])

    bad_errs: list[dict[str, Any]] = []
    check_print_surface(ed, bad_errs)
    assert any(e["code"] == "print_pdf_offpage_span" for e in bad_errs), bad_errs


def test_typst_printed_toc_links_and_hoisted_title_notes(tmp_path: Path) -> None:
    ed = tmp_path / "ed_toc_hoist"
    pdir = ed / "print"
    pdir.mkdir(parents=True)
    master = _base_master(
        "toc-hoist-test",
        [
            {
                "slug": "01-contents",
                "kind": "contents",
                "title": "Contents",
                "start_page": 5,
                "nodes": [
                    {"kind": "page_anchor", "page_number": 5, "printed_folio": "v"},
                    {"kind": "toc_entry", "tagged_text": "II.1. Brahman, or the Universal Soul . . . . . 55"},
                ],
                "footnotes": [],
            },
            {
                "slug": "02-brahman",
                "kind": "chapter",
                "title": "II.1. Brahman, or the Universal Soul",
                "start_page": 63,
                "printed_start_folio": "55",
                "nodes": [
                    {"kind": "page_anchor", "page_number": 63, "printed_folio": "55"},
                    {
                        "kind": "heading",
                        "tagged_text": "<i>BRAHMAN,[[NOTE:fn-star:1:*]] OR THE UNIVERSAL SOUL.</i>",
                    },
                    {"kind": "paragraph", "tagged_text": "This Universe is Brahman's Self!"},
                ],
                "footnotes": [
                    {
                        "note_id": "fn-star",
                        "label": "*",
                        "tagged_text": "Brahman with a short <i>a</i> means the Universal Being.",
                    }
                ],
            },
        ],
    )
    rd = build_reading_edition(master)
    res = render_typst_pdf(rd, pdir)
    typ_src = Path(res["typ_path"]).read_text(encoding="utf-8")
    assert "#link(<page-63>)[55]" in typ_src
    assert "title-body:" in typ_src
    assert "BRAHMAN," not in typ_src
    with fitz.open(res["pdf_path"]) as doc:
        # Contents page must not duplicate the hoisted footnote, while chapter opening renders it once
        all_txt = "\n".join(p.get_text() for p in doc)
        assert all_txt.count("Universal Being.") == 1
        errs: list[dict[str, Any]] = []
        check_print_surface(ed, errs)
        assert errs == []


def test_typst_dense_bottom_sidenote_stack_does_not_overflow_footer(tmp_path: Path) -> None:
    ed = tmp_path / "ed_bottom_sidenotes"
    ed.mkdir(parents=True)
    # Mirror comprehensive-history-india-v2 p. 426: prose fills upper ~80% of page 2 and anchors a
    # #pm locus + multi-note #side-note stack near the lower margin (footer folio sits at ~594.4pt).
    nodes: list[dict[str, Any]] = [
        {"kind": "page_anchor", "page_number": 425, "printed_folio": "417"},
        {"kind": "paragraph", "tagged_text": "word " * 380},
        {"kind": "page_anchor", "page_number": 426, "printed_folio": "418"},
        {"kind": "paragraph", "tagged_text": "alpha " * 290},
        {
            "kind": "paragraph",
            "tagged_text": "He felt [[FOLIO:427:289]] galled beyond measure at the control exercised over his movements.",
            "margin_notes": [
                {"role": "locus", "tagged_text": "A.D. 1767."},
                {"role": "gloss", "tagged_text": "Ambitious schemes of Mahomed Ali."},
                {"role": "gloss", "tagged_text": "Intrigue with the ministry."},
                {"role": "locus", "tagged_text": "A.D. 1770."},
                {"role": "gloss", "tagged_text": "Mr. Macpherson’s intrigue on behalf of Mahomed Ali."},
            ],
        },
        {
            "kind": "paragraph",
            "tagged_text": "Final closing clause on this same page.",
            "margin_notes": [{"role": "gloss", "tagged_text": "Sir John Lindsay a crown plenipotentiary."}],
        },
    ]
    master = _base_master(
        "dense-bottom-sidenotes",
        [
            {
                "slug": "01-ch",
                "kind": "chapter",
                "title": "Chapter IV",
                "start_page": 417,
                "printed_start_folio": "417",
                "nodes": nodes,
                "footnotes": [],
            }
        ],
    )
    rd = build_reading_edition(master)
    res = render_typst_pdf(rd, ed / "print")
    pdf_path = Path(res["pdf_path"])
    errs: list[dict[str, Any]] = []
    check_print_surface(ed, errs)
    assert errs == [], errs

    with fitz.open(pdf_path) as doc:
        margin_ys: list[tuple[int, float, str]] = []
        for pno, pg in enumerate(doc, 1):
            w = float(pg.rect.width)
            for blk in pg.get_text("dict")["blocks"]:
                for ln in blk.get("lines", []):
                    for sp in ln.get("spans", []):
                        x0, y0, x1, y1 = sp["bbox"]
                        if (x0 >= w - 95.0 or x1 <= 95.0) and sp["text"].strip() and y0 > 80.0:
                            margin_ys.append((pno, y1, sp["text"].strip()))
        assert margin_ys
        offenders = [m for m in margin_ys if m[1] > 592.0]
        assert not offenders, f"Margin sidenotes overflowed footer zone: {offenders}"

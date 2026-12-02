"""Tests for Typst print rendering and deterministic cross-format reading edition parity (D61/D71/D76)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pymupdf as fitz

from akshara.compiler.reading_edition import (
    build_reading_edition,
)
from akshara.compiler.reading_html import chapter_html
from akshara.compiler.render_epub import render_epub3
from akshara.compiler.render_onepage import render_onepage_html
from akshara.compiler.render_typst import esc, render_typst_pdf
from akshara.validation.compiled_edition import validate_compiled_edition
from tests.compiler.reading_fixtures import (
    reading_doc as _reading_doc,
)
from tests.compiler.reading_fixtures import (
    sub_note_section as _sub_note_section,
)


def test_typst_text_escapes_everything_typst_could_read_as_markup() -> None:
    assert esc("#1 (a) [b] $c *d*") == "\\#1 \\(a\\) \\[b\\] \\$c \\*d\\*"


def test_print_edition_is_typeset_in_the_house_face_with_notes_and_tables(tmp_path: Path) -> None:
    doc = _reading_doc()
    res = render_typst_pdf(doc, tmp_path / "print")
    with fitz.open(res["pdf_path"]) as pdf:
        fonts = {f[3] for page in pdf for f in page.get_fonts(full=True)}
        text = " ".join(" ".join(page.get_text() for page in pdf).split())
        assert pdf.is_pdf and pdf.metadata["title"] == "Lays of Ancient India"
    assert any("EBGaramond" in f for f in fonts)
    assert "Muir’s Texts" in text and "4,18,43,575" in text and "University of California Libraries" in text
    assert "INDRA, THE RAIN-GIVER." not in text  # the repeated printed heading is shown once, as the title


def test_typst_handles_literal_angles_empty_verse_rowspan_overflow_wide_tables_tall_plates_and_fonts(
    tmp_path: Path,
) -> None:
    from PIL import Image

    ed = tmp_path / "ed"
    fig_dir = ed / "figures"
    fig_dir.mkdir(parents=True)
    Image.new("RGB", (300, 1100), "navy").save(fig_dir / "tall.png")
    Image.new("RGB", (1000, 300), "maroon").save(fig_dir / "wide.png")

    master = {
        "book_id": "edge-typ",
        "edition_tier": "machine_checked",
        "metadata": {"title": "A " * 45 + "Very Long Chapter Edge Test", "authors": [], "language": "sa"},
        "sections": [
            {
                "slug": "01-test",
                "kind": "chapter",
                "title": "PART I. " + "Very Long Section Title " * 4,
                "nodes": [
                    {"kind": "page_anchor", "page_number": 5, "printed_folio": "xxxviii"},
                    {
                        "kind": "paragraph",
                        "tagged_text": "Literal < ◖ and < 5 and </ 5 rest and <b>Outer <i>inner</i></b>",
                    },
                    {"kind": "verse", "tagged_text": "   "},
                    {
                        "kind": "figure",
                        "image_src": "figures/tall.png",
                        "caption_tagged": "Tall pillar",
                        "alt_text": "Tall",
                    },
                    {
                        "kind": "figure",
                        "image_src": "figures/wide.png",
                        "caption_tagged": "Wide relief",
                        "alt_text": "Wide",
                    },
                    {
                        "kind": "table",
                        "column_count": 3,
                        "caption_tagged": "Overflow & Total",
                        "header_rows": [
                            {
                                "cells": [
                                    {"tagged_text": "Place"},
                                    {"tagged_text": "Val", "colspan": 2},
                                    {"tagged_text": "Extra"},
                                ]
                            }
                        ],
                        "body_rows": [
                            {
                                "cells": [
                                    {"tagged_text": "Burma.", "rowspan": 5},
                                    {"tagged_text": "Anas."},
                                    {"tagged_text": "7", "align": "right"},
                                    {"tagged_text": "Extra2"},
                                ]
                            },
                            {
                                "role": "total",
                                "cells": [{"tagged_text": "Total <i>sum</i>"}, {"tagged_text": "10", "align": "right"}],
                            },
                        ],
                    },
                    {
                        "kind": "table",
                        "column_count": 13,
                        "caption_tagged": "Wide Landscape",
                        "header_rows": [{"cells": [{"tagged_text": f"C{i}"} for i in range(13)]}],
                        "body_rows": [{"cells": [{"tagged_text": "[[FOLIO:6:xlviii]]1"} for _ in range(13)]}],
                    },
                ],
                "footnotes": [],
            }
        ],
    }
    rd = build_reading_edition(master)
    res = render_typst_pdf(rd, ed / "print")
    typ = Path(res["typ_path"]).read_text(encoding="utf-8")
    assert "Noto Serif Gujarati" in typ and "Noto Sans Modi" in typ
    assert 'lang: "sa"' in typ
    assert "page(width: 9in, height: 6in" in typ and "flipped: true" not in typ
    assert "box(width: 0.55in," in typ
    assert "Burma\\." in typ and "Extra2" in typ
    from akshara.compiler.render_typst import _align_headers_to_body

    aligned = _align_headers_to_body(
        [{"cells": [{"tagged_text": "Label"}, {"tagged_text": "Num"}]}],
        [
            {"cells": [{"tagged_text": "RowSpan", "rowspan": 2}, {"tagged_text": "10", "align": "right"}]},
            {"cells": [{"tagged_text": "20", "align": "right"}]},
        ],
    )
    assert aligned[0]["cells"][1].get("align") == "right"
    assert "rowspan: 5" not in typ
    with fitz.open(res["pdf_path"]) as pdf:
        toc = pdf.get_toc()
        assert any("Part I" in entry[1] for entry in toc)
        all_txt = " ".join(p.get_text() for p in pdf)
        assert "< 5" in all_txt and "</ 5 rest" in all_txt
        assert "Burma." in all_txt and "Extra2" in all_txt
        assert "[BY]" not in typ and "B Y" not in pdf[2].get_text()
        # Verify tall plate stays inside single page with its caption
        for page in pdf:
            txt = page.get_text()
            if "Tall pillar" in txt:
                assert len(page.get_images()) >= 1
        # Verify bold+italic and total+italic stay italic (no EBGaramond-Regular inversion)
        for page in pdf:
            for blk in page.get_text("dict")["blocks"]:
                for ln in blk.get("lines", []):
                    for sp in ln.get("spans", []):
                        if sp["text"].strip() in {"inner", "sum"}:
                            assert "Italic" in sp["font"], sp


def test_typst_transcodes_webp_plates_to_dctdecode_without_leaking_temp_paths(tmp_path: Path) -> None:
    import random

    from PIL import Image

    ed = tmp_path / "ed_webp"
    fig_dir = ed / "figures"
    fig_dir.mkdir(parents=True)
    cov = ed / "cover.png"
    Image.new("RGB", (400, 600), "linen").save(cov)

    # Noisy grayscale plate saved as WebP (2000x1500 so it exercises LANCZOS resize + grayscale detection too)
    rng = random.Random(42)
    w, h = 2000, 1500
    gray_img = Image.frombytes("L", (w, h), bytes(rng.randrange(256) for _ in range(w * h))).convert("RGB")
    gray_img.save(fig_dir / "plate1.webp", format="WEBP", quality=80)

    # Also test a literal mention of "/figures/plate1.webp" in prose does not break when rewriting plate() calls
    master = {
        "book_id": "webp-typ",
        "edition_tier": "machine_checked",
        "metadata": {"title": "WebP Plate Test", "authors": ["Test Author"], "language": "en"},
        "sections": [
            {
                "slug": "01-ch",
                "kind": "chapter",
                "title": "Chapter I",
                "nodes": [
                    {"kind": "page_anchor", "page_number": 1, "printed_folio": "1"},
                    {"kind": "paragraph", "tagged_text": "See plate at /figures/plate1.webp below."},
                    {
                        "kind": "figure",
                        "image_src": "figures/plate1.webp",
                        "caption_tagged": "Archival engraving",
                        "alt_text": "Archival engraving",
                    },
                ],
                "footnotes": [],
            }
        ],
    }
    rd = build_reading_edition(master)
    out_dir = ed / "print"
    res = render_typst_pdf(rd, out_dir, cover_png=cov)

    typ_txt = Path(res["typ_path"]).read_text(encoding="utf-8")
    assert '"/figures/plate1.webp"' in typ_txt
    assert ".typst-plates-" not in typ_txt
    assert not list(out_dir.glob(".typst-plates-*"))

    with fitz.open(res["pdf_path"]) as pdf_doc:
        filters: list[str] = []
        for xref in range(1, pdf_doc.xref_length()):
            if pdf_doc.xref_is_stream(xref) and "/Subtype /Image" in pdf_doc.xref_object(xref, compressed=False):
                filters.append(pdf_doc.xref_get_key(xref, "Filter")[1])
        assert "/DCTDecode" in filters, f"Expected /DCTDecode for WebP plate, got {filters}"


def test_typst_pm_wrap_recto_parity_and_about_lining(tmp_path: Path) -> None:
    # Fill line 1 so '#pm("84")' lands right at the line break after 'and '
    filler = "Word word word word word word word word word word "
    master = {
        "book_id": "pm-wrap-typ",
        "archive_id": "comprehensivehis01beve",
        "source_pdf_sha256": "4f50c86878ea23c9de768acf38ae675abe032aa7a191e9108399b8ec731fd302",
        "edition_tier": "machine_checked",
        "metadata": {
            "title": "Parity Test",
            "authors": ["Test Author"],
            "imprint": "London: Blackie and Son, Edinburgh and Glasgow",
            "language": "en",
        },
        "sections": [
            {
                "slug": "01-ch",
                "kind": "chapter",
                "title": "Chapter I",
                "nodes": [
                    {"kind": "page_anchor", "page_number": 1, "printed_folio": "1"},
                    {
                        "kind": "paragraph",
                        "tagged_text": (
                            f"{filler}{filler[:15]}sold at rupee, and [[FOLIO:84:84]] "
                            f"great famine was the result across the provinces. {filler}"
                        ),
                    },
                ],
                "footnotes": [],
            }
        ],
    }
    rd = build_reading_edition(master)
    res = render_typst_pdf(rd, tmp_path / "print")
    typ_txt = Path(res["typ_path"]).read_text(encoding="utf-8")
    assert 'pagebreak(to: "odd")' in typ_txt
    assert 'number-type: "lining"' in typ_txt
    assert "hyphenate: false" in typ_txt

    with fitz.open(res["pdf_path"]) as pdf_doc:
        # 1. Body page '1' must land on an odd (1-indexed) physical page (page_idx even)
        page_1_indices = [
            idx + 1
            for idx, pg in enumerate(pdf_doc)
            if any(
                s["text"].strip() == "1" and s["bbox"][1] > 580
                for b in pg.get_text("dict")["blocks"]
                for ln in b.get("lines", [])
                for s in ln.get("spans", [])
            )
        ]
        assert page_1_indices and page_1_indices[0] % 2 == 1, f"Body page 1 landed on physical page {page_1_indices}"

        # 2. Every folio margin span must exist and sit in outer margin (never colliding inside prose 62..365pt)
        spans_84 = [
            (idx + 1, s["text"], round(s["bbox"][0], 1))
            for idx, pg in enumerate(pdf_doc)
            for b in pg.get_text("dict")["blocks"]
            for ln in b.get("lines", [])
            for s in ln.get("spans", [])
            if 7.0 <= s["size"] <= 7.4 and 55.0 < s["bbox"][1] < 580.0 and s["text"].strip() == "84"
        ]
        assert len(spans_84) == 1, f"Expected folio 84 margin span, got {spans_84}"
        assert not (62.0 < spans_84[0][2] < 365.0), f"Folio margin collided inside prose: {spans_84}"


def test_typst_sets_a_sub_note_as_a_footnote_of_its_note() -> None:
    from akshara.compiler.render_typst import _section

    src = _section(_sub_note_section(), set())
    assert "Kirâtas#footnote(numbering: _ => [\\*])[#h(0.3em)Lassen, i\\. p\\. 1029\\.]" in src
    assert src.count("Lassen") == 1 and "Unlinked note" not in src


def test_typst_deduplicates_same_page_footnotes_keeps_cross_page_and_scales_star(tmp_path: Path) -> None:
    from akshara.validation.compiled_edition import count_typst_same_page_duplicate_footnotes

    master = {
        "book_id": "fn-dedup-test",
        "edition_tier": "machine_checked",
        "metadata": {"title": "Gazetteer Table Notes", "authors": ["W. Hunter"], "language": "en"},
        "sections": [
            {
                "slug": "01-towns",
                "kind": "chapter",
                "title": "Towns",
                "nodes": [
                    {"kind": "page_anchor", "page_number": 564, "printed_folio": "564"},
                    {
                        "kind": "table",
                        "column_count": 2,
                        "header_rows": [{"cells": [{"tagged_text": "Town"}, {"tagged_text": "Pop."}]}],
                        "body_rows": [
                            {
                                "cells": [
                                    {"tagged_text": "Delhi<sup>[[NOTE:fn1:1:*]]</sup>"},
                                    {"tagged_text": "208,575"},
                                ]
                            },
                            {
                                "cells": [
                                    {"tagged_text": "Lahore<sup>[[NOTE:fn1:2:*]]</sup>"},
                                    {"tagged_text": "202,964"},
                                ]
                            },
                            {"cells": [{"tagged_text": "Agra<sup>[[NOTE:fn1:3:*]]</sup>"}, {"tagged_text": "188,022"}]},
                        ],
                    },
                    {"kind": "page_anchor", "page_number": 565, "printed_folio": "565"},
                    {"kind": "paragraph", "tagged_text": "Next page cites Poona<sup>[[NOTE:fn1:4:*]]</sup> again."},
                    {
                        "kind": "table",
                        "column_count": 2,
                        "caption_tagged": "Table repeating same-page note<sup>[[NOTE:fn1:5:*]]</sup>",
                        "header_rows": [{"cells": [{"tagged_text": "City"}, {"tagged_text": "Val"}]}],
                        "body_rows": [
                            {"cells": [{"tagged_text": "[[FOLIO:566:566]]Madras"}, {"tagged_text": "509,346"}]}
                        ],
                    },
                ],
                "footnotes": [
                    {
                        "note_id": "fn1",
                        "label": "*",
                        "page_number": 564,
                        "printed_folio": "564",
                        "is_unlinked": False,
                        "tagged_text": "Includes cantonment population.",
                    }
                ],
            }
        ],
    }
    rd = build_reading_edition(master)
    res = render_typst_pdf(rd, tmp_path / "print")
    typ = Path(res["typ_path"]).read_text(encoding="utf-8")
    # 1 footnote on p. 564 (2 repeats become #super[\*]) + 1 footnote on p. 565 (caption repeat stays #super[\*] despite mid-table FOLIO:566) = 2 #footnote calls total, 0 same-page dups.
    assert typ.count("#footnote(numbering:") == 2
    assert count_typst_same_page_duplicate_footnotes(typ) == 0
    assert typ.count("#super[\\*]") == 3
    with fitz.open(res["pdf_path"]) as pdf:
        star_sizes = [
            sp["size"]
            for pg in pdf
            for blk in pg.get_text("dict")["blocks"]
            for ln in blk.get("lines", [])
            for sp in ln.get("spans", [])
            if sp["text"].strip() == "*"
        ]
    assert star_sizes and min(star_sizes) >= 6.0, f"Asterisk rendered too small: {star_sizes}"


def test_editorial_notes_never_stamped_unlinked_or_doubled_in_typst_and_html(tmp_path: Path) -> None:
    from akshara.compiler.render_typst import _section

    sec = {
        "slug": "01-faridpur",
        "kind": "chapter",
        "title": "Faridpur",
        "nodes": [
            {"kind": "page_anchor", "page_number": 150, "printed_folio": "150"},
            {"kind": "paragraph", "tagged_text": "Body text with no callout."},
        ],
        "footnotes": [
            {
                "note_id": "fn-ed-1",
                "label": "Note",
                "page_number": 150,
                "printed_folio": "150",
                "is_unlinked": False,
                "tagged_text": "<sc>Note.</sc>—Some commentary on these figures.",
            },
            {
                "note_id": "fn-ed-2",
                "label": "Note",
                "page_number": 150,
                "printed_folio": "150",
                "is_unlinked": False,
                "tagged_text": "Z. means British Museum MS.",
            },
            {
                "note_id": "fn-unlinked",
                "label": "§",
                "page_number": 151,
                "printed_folio": "151",
                "is_unlinked": True,
                "tagged_text": "Orphaned margin comment.",
            },
        ],
    }
    typ = _section(sec, set())
    assert typ.count("[Unlinked note") == 1
    assert "Unlinked note, p\\. 151" in typ
    assert "Note\\. #smallcaps[Note" not in typ and "#strong[Note] #smallcaps[Note" not in typ
    assert "#strong[Note\\.] Z\\. means British Museum MS\\." in typ

    for xhtml in (False, True):
        _, _, h = chapter_html(sec, xhtml=xhtml, figure_src=lambda _: None)
        assert h.count("[Unlinked note") == 1
        assert "Unlinked note, p. 151" in h
        assert 'class="nm">Note.</span> <span class="sc">Note.' not in h
        assert '<span class="nm">Note.</span> Z. means British Museum MS.' in h


def test_commit_2d_bold_rtl_epub_subset_plate_cap_pm_collapse_ellipsis_web_link_and_determinism(
    tmp_path: Path,
) -> None:
    import io

    from fontTools.ttLib import TTFont
    from PIL import Image

    from akshara.compiler.render_web import render_web_edition
    from akshara.validation.compiled_edition import validate_epubcheck_batch

    ed = tmp_path / "ed_2d"
    fig_dir = ed / "figures"
    fig_dir.mkdir(parents=True)
    Image.new("RGB", (185, 200), "tan").save(fig_dir / "dropcap.webp", format="WEBP", quality=80)

    master = {
        "book_id": "determ-2d",
        "edition_tier": "machine_checked",
        "metadata": {
            "title": "Xanthic Chronicles",
            "subtitle": "",
            "authors": ["Test Author"],
            "publication_year": 1901,
            "imprint": "London",
            "language": "en",
            "collection_title": "General Heritage",
        },
        "quality_summary": {
            "readiness": {"extracted_page_count": 2, "reread_page_count": 2, "human_verified_page_count": 0}
        },
        "figures_index": [
            {
                "figure_id": "fig-1",
                "image_src": "figures/dropcap.webp",
                "alt_text": "Initial",
                "caption_plain": "Drop cap",
            }
        ],
        "tables_index": [],
        "sections": [
            {
                "section_id": "sec-01",
                "slug": "01-ch",
                "kind": "chapter",
                "title": "CHAPTER X. MANA",
                "start_page": 1,
                "end_page": 2,
                "printed_start_folio": "173",
                "printed_end_folio": "174",
                "nodes": [
                    {"kind": "page_anchor", "page_number": 1, "printed_folio": "173"},
                    {"kind": "page_anchor", "page_number": 2, "printed_folio": "174"},
                    {
                        "kind": "paragraph",
                        "tagged_text": "<b>BoldWord</b> and Hebrew מָנֶה ... ... ... end<sup>[[NOTE:fn1:1:1]]</sup>.",
                        "margin_notes": [{"tagged_text": "Sticky note"}],
                    },
                    {
                        "kind": "figure",
                        "figure_id": "fig-1",
                        "printed_folio": "174",
                        "image_src": "figures/dropcap.webp",
                        "caption_tagged": "Small drop cap",
                        "alt_text": "Initial",
                    },
                ],
                "footnotes": [{"note_id": "fn1", "label": "1", "tagged_text": "See Hebrew note."}],
            }
        ],
    }
    rd = build_reading_edition(master)

    # 1. Typst: real Bold (weight 700), sticky side-note, max-w plate cap, collapsed #pm, ... -> …, byte-identical PDF rebuilds
    res1 = render_typst_pdf(rd, ed / "print1")
    pdf1_bytes = Path(res1["pdf_path"]).read_bytes()
    typ = Path(res1["typ_path"]).read_text(encoding="utf-8")
    assert '#text(weight: "bold")[BoldWord]' in typ
    assert "sticky: true" in typ.split("#let side-note")[1].split("\n")[0]
    assert "max-w: 1.23in" in typ
    assert '#pm("173–174", hair: false)' in typ
    assert '#pm("173", hair: false)#pm("174"' not in typ
    assert "… … …" in typ and "\\.\\.\\." not in typ

    res2 = render_typst_pdf(rd, ed / "print2")
    pdf2_bytes = Path(res2["pdf_path"]).read_bytes()
    assert pdf1_bytes == pdf2_bytes, "Typst PDF rebuilds with WebP plates must be byte-identical (P9)"

    with fitz.open(res1["pdf_path"]) as pdf_doc:
        bold_fonts = [
            sp["font"]
            for pg in pdf_doc
            for blk in pg.get_text("dict")["blocks"]
            for ln in blk.get("lines", [])
            for sp in ln.get("spans", [])
            if "BoldWord" in sp["text"]
        ]
        # Typst instantiates variable EBGaramond.ttf wght=700 into a distinct upright subset font (not Italic).
        upright_subsets = {f[3] for pg in pdf_doc for f in pg.get_fonts(full=True) if "EBGaramond-Regular" in f[3]}
        assert bold_fonts and all("Italic" not in f for f in bold_fonts), f"BoldWord fell back to italic: {bold_fonts}"
        assert len(upright_subsets) >= 2, (
            f"Expected separate wght=400 and wght=700 EBGaramond subsets, got {upright_subsets}"
        )

    # 2. One-page HTML + EPUB: <b>, <bdi dir="rtl">, ↑ backlink in subset cmap, nav.xhtml glyph 'X' in subset cmap, byte-identical EPUB
    op_p = ed / "html" / "determ-2d.html"
    render_onepage_html(rd, op_p)
    op_html = op_p.read_text(encoding="utf-8")
    assert "<b>BoldWord</b>" in op_html
    assert '<bdi dir="rtl">מָנֶה</bdi>' in op_html
    assert "… … …" in op_html
    assert ">↑</a>" in op_html and "↩" not in op_html

    ep1 = ed / "epub" / "determ-2d-1.epub"
    ep2 = ed / "epub" / "determ-2d-2.epub"
    render_epub3(rd, ep1, figures_dir=fig_dir)
    render_epub3(rd, ep2, figures_dir=fig_dir)
    assert ep1.read_bytes() == ep2.read_bytes(), "EPUB rebuilds must be byte-identical (P9)"

    with zipfile.ZipFile(ep1) as zf:
        ch_x = zf.read("EPUB/text/01-ch.xhtml").decode("utf-8")
        assert "<b>BoldWord</b>" in ch_x
        assert '<bdi dir="rtl">מָנֶה</bdi>' in ch_x
        assert ">↑</a>" in ch_x and "↩" not in ch_x
        ttf = TTFont(io.BytesIO(zf.read("EPUB/fonts/garamond-normal.woff2")))
        cmap = ttf.getBestCmap() or {}
        assert ord("↑") in cmap, "Backlink arrow ↑ must be in embedded EPUB font subset"
        assert ord("X") in cmap, "Nav title glyph 'X' must be in embedded EPUB font subset"
        assert "fvar" in ttf, "Embedded WOFF2 must preserve variable wght axis for real Bold"

    ep_check = validate_epubcheck_batch([ep1])
    if ep_check["available"]:
        assert ep_check["ok"] is True, ep_check["messages"]

    # 3. Web index exposes One-Page HTML alongside Typst PDF when has_pdf=True
    render_web_edition(rd, ed / "web", has_pdf=True, has_datasets=False, has_tei=False)
    web_idx = (ed / "web" / "index.html").read_text(encoding="utf-8")
    assert "../print/determ-2d.pdf" in web_idx
    assert "../html/determ-2d.html" in web_idx
    assert "One-Page HTML" in web_idx


def test_commit_2e_internal_index_hyperlinks_in_epub_onepage_and_typst(tmp_path: Path) -> None:
    from akshara.validation.compiled_edition import validate_epubcheck_batch

    ed = tmp_path / "ed_2e"
    master = {
        "book_id": "idx-links-2e",
        "edition_tier": "machine_checked",
        "metadata": {
            "title": "History of Trade",
            "subtitle": "",
            "authors": ["Test Author"],
            "publication_year": 1912,
            "imprint": "Calcutta",
            "language": "en",
        },
        "figures_index": [],
        "tables_index": [],
        "sections": [
            {
                "section_id": "sec-01",
                "slug": "01-ch",
                "kind": "chapter",
                "title": "Chapter I",
                "start_page": 10,
                "end_page": 11,
                "nodes": [
                    {"kind": "page_anchor", "page_number": 10, "printed_folio": "10"},
                    {"kind": "paragraph", "tagged_text": "Akbar built Agra [[FOLIO:11:11]] and Surat thrived."},
                ],
                "footnotes": [],
            },
            {
                "section_id": "sec-02",
                "slug": "02-index",
                "kind": "index",
                "title": "INDEX",
                "start_page": 20,
                "end_page": 20,
                "nodes": [
                    {"kind": "page_anchor", "page_number": 20, "printed_folio": "20"},
                    {"kind": "index_entry", "tagged_text": "Akbar, 10; Surat, 11; Missing, 999"},
                ],
                "footnotes": [],
            },
        ],
    }
    rd = build_reading_edition(master)

    # 1. One-page HTML: internal #page-10 and #page-11 links, all anchors valid, zero duplicate IDs
    op_p = ed / "html" / "idx-links-2e.html"
    render_onepage_html(rd, op_p)
    op_html = op_p.read_text(encoding="utf-8")
    assert 'id="page-10"' in op_html and 'id="page-11"' in op_html
    assert '<a class="index-folio-link" href="#page-10">10</a>' in op_html
    assert '<a class="index-folio-link" href="#page-11">11</a>' in op_html
    assert "999</a>" not in op_html

    # 2. EPUB 3: cross-chapter 01-ch.xhtml#page-10 & #page-11 links, EPUBCheck 5.1.0 + validate_compiled_edition pass
    ep_p = ed / "epub" / "idx-links-2e.epub"
    render_epub3(rd, ep_p)
    with zipfile.ZipFile(ep_p) as zf:
        idx_x = zf.read("EPUB/text/02-index.xhtml").decode("utf-8")
        ch_x = zf.read("EPUB/text/01-ch.xhtml").decode("utf-8")
    assert 'id="page-10"' in ch_x and 'id="page-11"' in ch_x
    assert '<a class="index-folio-link" href="01-ch.xhtml#page-10">10</a>' in idx_x
    assert '<a class="index-folio-link" href="01-ch.xhtml#page-11">11</a>' in idx_x

    # 3. Typst Print PDF: #link(<page-10>)[10] & #link(<page-11>)[11] compile cleanly and produce clickable PDF GoTo links
    pdf_info = render_typst_pdf(rd, ed / "print")
    typ = Path(pdf_info["typ_path"]).read_text(encoding="utf-8")
    assert "#pg-anchor(10)" in typ and "#pg-anchor(11)" in typ
    assert "#link(<page-10>)[10]" in typ and "#link(<page-11>)[11]" in typ
    with fitz.open(pdf_info["pdf_path"]) as pdf_doc:
        idx_links = [lk for lk in pdf_doc[-1].get_links() if lk.get("kind") == fitz.LINK_GOTO]
        assert len(idx_links) >= 2, f"Expected >=2 internal GoTo links on Typst index page, got {idx_links}"

    # 4. Both validate_compiled_edition and EPUBCheck pass with 0 errors
    val = validate_compiled_edition(ed, check_web=False, check_datasets=False)
    assert val["ok"] is True, val["errors"]
    ep_check = validate_epubcheck_batch([ep_p])
    if ep_check["available"]:
        assert ep_check["ok"] is True, ep_check["messages"]


def test_commit_2f_typst_tables_zero_overlap_and_star_bbox(tmp_path: Path) -> None:
    from akshara.validation.compiled_edition import inspect_print_pdf_overlaps

    # 1. Compact 3-col portrait table (stays 6x9in), 2. Dense 9-col Indian-rupee table (turns 9x6in landscape),
    # 3. 37-col archival fold-out customs table (broadside > 9in), 4. Multi-line star + dagger footnotes.
    dense_9_headers = [
        {"tagged_text": "Country"},
        {"tagged_text": "Imports. Rs."},
        {"tagged_text": "Exports. Rs."},
        {"tagged_text": "TOTAL. Rs."},
        {"tagged_text": "Percentage of Value"},
        {"tagged_text": "Imports. Rs."},
        {"tagged_text": "Exports. Rs."},
        {"tagged_text": "TOTAL. Rs."},
        {"tagged_text": "Percentage of Value"},
    ]
    dense_9_row = [
        {"tagged_text": "United Kingdom"},
        {"tagged_text": "48,75,31,911", "align": "right"},
        {"tagged_text": "31,71,38,416", "align": "right"},
        {"tagged_text": "80,46,70,327", "align": "right"},
        {"tagged_text": "44·78", "align": "right"},
        {"tagged_text": "63,05,92,188", "align": "right"},
        {"tagged_text": "43,11,67,001", "align": "right"},
        {"tagged_text": "1,06,17,59,189", "align": "right"},
        {"tagged_text": "41·77", "align": "right"},
    ]
    foldout_37_headers = [
        {"tagged_text": "No."},
        {"tagged_text": "ARTICLES."},
        *[
            {"tagged_text": lbl}
            for lbl in (
                "Candies.",
                "Maunds.",
                "Seers.",
                "Corges.",
                "Morays.",
                "Hanies.",
                "Pagodas.",
                "Fanams.",
                "Anas.",
                "Customs.",
                "Total.",
            )
            * 3
        ][:35],
    ]
    foldout_37_row = [{"tagged_text": "1", "align": "right"}, {"tagged_text": "<i>Chawl</i>, or Rice"}] + [
        {"tagged_text": "56677" if i % 7 == 0 else "12", "align": "right"} for i in range(35)
    ]

    master = {
        "book_id": "tables-2f",
        "edition_tier": "machine_checked",
        "metadata": {"title": "Tables & Stars Test", "authors": ["Test Author"], "language": "en"},
        "sections": [
            {
                "slug": "01-tables",
                "kind": "chapter",
                "title": "Chapter I",
                "nodes": [
                    {"kind": "page_anchor", "page_number": 1, "printed_folio": "1"},
                    {
                        "kind": "paragraph",
                        "tagged_text": "Opening prose with star[[NOTE:fn1:1:*]] and dagger[[NOTE:fn2:1:†]].",
                    },
                    {
                        "kind": "table",
                        "column_count": 3,
                        "caption_tagged": "Narrow Portrait Table",
                        "header_rows": [
                            {"cells": [{"tagged_text": "Year"}, {"tagged_text": "Place"}, {"tagged_text": "Rs."}]}
                        ],
                        "body_rows": [
                            {
                                "cells": [
                                    {"tagged_text": "1899"},
                                    {"tagged_text": "Bombay"},
                                    {"tagged_text": "120", "align": "right"},
                                ]
                            }
                        ],
                    },
                    {
                        "kind": "table",
                        "column_count": 9,
                        "caption_tagged": "Dense 9-Column Trade Table",
                        "header_rows": [{"cells": dense_9_headers}],
                        "body_rows": [{"cells": dense_9_row}],
                    },
                    {
                        "kind": "table",
                        "column_count": 37,
                        "caption_tagged": "37-Column Sea Customs Fold-Out",
                        "header_rows": [{"cells": foldout_37_headers}],
                        "body_rows": [{"cells": foldout_37_row}],
                    },
                ],
                "footnotes": [
                    {
                        "note_id": "fn1",
                        "label": "*",
                        "page_number": 1,
                        "printed_folio": "1",
                        "tagged_text": "First footnote spanning two full lines underneath the asterisk mark so vertical bounding-box overlap would fire if oversized.",
                    },
                    {
                        "note_id": "fn2",
                        "label": "†",
                        "page_number": 1,
                        "printed_folio": "1",
                        "tagged_text": "Second footnote immediately below the asterisk footnote.",
                    },
                ],
            }
        ],
    }
    rd = build_reading_edition(master)
    res = render_typst_pdf(rd, tmp_path / "print")
    pdf_path = Path(res["pdf_path"])

    stats = inspect_print_pdf_overlaps(pdf_path)
    assert stats["table_overlap_pages"] == 0, stats
    assert stats["overlap_pages"] == 0, stats
    assert stats["offpage_pages"] == 0, stats

    with fitz.open(pdf_path) as doc:
        widths = [round(pg.rect.width) for pg in doc]
        assert 432 in widths, f"Portrait 6in page missing: {widths}"
        assert 648 in widths, f"Landscape 9in page missing for 9-col trade table: {widths}"
        assert any(w > 700 for w in widths), f"Fold-out broadside page (>9in) missing for 37-col table: {widths}"
        star_widths = [
            sp["bbox"][2] - sp["bbox"][0]
            for pg in doc
            for blk in pg.get_text("dict").get("blocks", [])
            for ln in blk.get("lines", [])
            for sp in ln.get("spans", [])
            if sp.get("text", "").strip() == "*"
        ]
        assert len(star_widths) >= 2 and min(star_widths) >= 2.2, (
            f"Asterisk glyph too narrow/microscopic: {star_widths}"
        )

    from akshara.compiler.render_typst import _measure_table_columns

    # Unicode UAX #14 LB13 forbids line breaks before `.` even after whitespace ("Wheat ......").
    lb13_mins, _ = _measure_table_columns([], [{"cells": [{"tagged_text": "9 „ Wheat ......"}]}], 1)
    assert lb13_mins[0] > 4.2, f"LB13 unbreakable leader width under-measured: {lb13_mins}"


def test_typst_pm_margin_folios_avoid_vertical_collision(tmp_path: Path) -> None:
    from akshara.validation.compiled_edition import inspect_print_pdf_overlaps

    master = {
        "book_id": "pm-collision-test",
        "edition_tier": "machine_checked",
        "metadata": {"title": "Margin Folio Collision Test", "authors": ["Test Author"], "language": "en"},
        "sections": [
            {
                "slug": "01-ch",
                "kind": "chapter",
                "title": "Chapter I",
                "nodes": [
                    {"kind": "page_anchor", "page_number": 80, "printed_folio": "80"},
                    {
                        "kind": "paragraph",
                        "tagged_text": (
                            "Damaged leaf fragment [[FOLIO:80:80]] followed on the very same line by "
                            "[[FOLIO:83:83]] another printed folio turn."
                        ),
                    },
                ],
                "footnotes": [],
            },
            {
                "slug": "02-index",
                "kind": "index",
                "title": "INDEX",
                "nodes": [
                    {"kind": "page_anchor", "page_number": 318, "printed_folio": "318"},
                    *[{"kind": "index_entry", "tagged_text": f"Entry A{i:02d}, 10."} for i in range(1, 22)],
                    {"kind": "page_anchor", "page_number": 319, "printed_folio": "319"},
                    *[{"kind": "index_entry", "tagged_text": f"Entry B{i:02d}, 20."} for i in range(1, 46)],
                    {"kind": "page_anchor", "page_number": 320, "printed_folio": "320"},
                    *[{"kind": "index_entry", "tagged_text": f"Entry C{i:02d}, 30."} for i in range(1, 22)],
                ],
                "footnotes": [],
            },
        ],
    }
    rd = build_reading_edition(master)
    res = render_typst_pdf(rd, tmp_path / "print")
    pdf_path = Path(res["pdf_path"])
    stats = inspect_print_pdf_overlaps(pdf_path)
    assert stats["table_overlap_pages"] == 0, stats
    assert stats["overlap_pages"] == 0, stats
    assert stats["offpage_pages"] == 0, stats

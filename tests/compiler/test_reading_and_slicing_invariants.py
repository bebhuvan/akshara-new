"""Regression and leave-alone invariant tests for index folio boundaries, reading display titles,
Typst `<unclear>` editorial rendering, and word-boundary section-title clipping.
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

import pymupdf as fitz
import pytest

from akshara.compiler.book_ast import build_book_ast
from akshara.compiler.index_links import linkify_index_folios_html, linkify_index_folios_tagged
from akshara.compiler.reading_edition import build_reading_edition, split_display_title
from akshara.compiler.render_epub import render_epub3
from akshara.compiler.render_onepage import render_onepage_html
from akshara.compiler.render_typst import render_typst_pdf
from akshara.compiler.section_slicing import _clean_toc_display_title, _resolve_toc_anchored_specs
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.validation.compiled_edition import inspect_print_pdf_overlaps


def _setup_mini_repo(tmp_path: Path) -> RepoPaths:
    src_root = RepoPaths.from_root().root
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(src_root / sub, tmp_path / sub)
    return RepoPaths.from_root(tmp_path)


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


def test_typst_unclear_spans_render_visible_editorial_styling_without_overflow(tmp_path: Path) -> None:
    lacuna = "<unclear>" + " ..." * 42 + "</unclear> had gone about their project two daies sooner."
    master = {
        "book_id": "unclear-typst-parity",
        "edition_tier": "community",
        "metadata": {"title": "Unclear Styling Test", "authors": ["Test Author"], "language": "en"},
        "sections": [
            {
                "slug": "01-plain",
                "kind": "chapter",
                "title": "Chapter I: Normal Prose",
                "nodes": [
                    {"kind": "page_anchor", "page_number": 1, "printed_folio": "1"},
                    {"kind": "paragraph", "tagged_text": "Clean diplomatic prose with zero damaged ink spans."},
                ],
                "footnotes": [],
            },
            {
                "slug": "02-glossary",
                "kind": "backmatter",
                "title": "Glossary of Indian Terms",
                "nodes": [
                    {"kind": "page_anchor", "page_number": 389, "printed_folio": "379"},
                    {
                        "kind": "paragraph",
                        "tagged_text": (
                            "<i>Chaturdola.</i>—A litter used <unclear>for</unclear> carrying a bridegroom or "
                            "brid<unclear>e.</unclear> <i>Chichinga.</i>—Snake gourd (Tric<unclear>ho</unclear>santhes "
                            "anguina). <b>Bold <unclear>faded</unclear> ink</b> and <unclear>ámdo</unclear>.—A ghost."
                        ),
                    },
                    {"kind": "paragraph", "tagged_text": lacuna},
                    {
                        "kind": "table",
                        "column_count": 2,
                        "header_rows": [{"cells": [{"tagged_text": "District"}, {"tagged_text": "Share"}]}],
                        "body_rows": [
                            {
                                "cells": [
                                    {"tagged_text": "<i>Porays</i>"},
                                    {
                                        "tagged_text": "15 <sup><unclear>1</unclear></sup>⁄<sub>10</sub>",
                                        "align": "right",
                                    },
                                ]
                            }
                        ],
                    },
                ],
                "footnotes": [],
            },
        ],
    }
    rd = build_reading_edition(master)
    res = render_typst_pdf(rd, tmp_path / "print")
    typ_src = Path(res["typ_path"]).read_text(encoding="utf-8")
    assert "#let unclear(body) = body" not in typ_src

    pdf_path = Path(res["pdf_path"])
    with fitz.open(pdf_path) as doc:
        plain_page = next(pg for pg in doc if "Clean diplomatic prose" in pg.get_text())
        unclear_page = next(pg for pg in doc if "Chaturdola" in pg.get_text())
        # Plain prose page has only the short chapter-ornament rule (1 drawing); unclear page has highlight/dashed strokes:
        assert len(unclear_page.get_drawings()) > len(plain_page.get_drawings()) + 3
        extracted = unclear_page.get_text()
        assert "Trichosanthes" in extracted and "ámdo.—A ghost." in extracted

    ov = inspect_print_pdf_overlaps(pdf_path)
    assert ov["overlap_pages"] == 0, ov
    assert ov["table_overlap_pages"] == 0, ov
    assert ov["offpage_pages"] == 0, ov

    # Parity check on One-Page HTML and EPUB stylesheets for `.unclear`:
    op_path = tmp_path / "html" / "unclear.html"
    render_onepage_html(rd, op_path)
    op_html = op_path.read_text(encoding="utf-8")
    assert ".unclear" in op_html and '<span class="unclear"' in op_html

    ep_path = tmp_path / "epub" / "unclear.epub"
    render_epub3(rd, ep_path)
    with zipfile.ZipFile(ep_path) as zf:
        ep_css = zf.read("EPUB/styles/epub.css").decode("utf-8")
        ep_ch = zf.read("EPUB/text/02-glossary.xhtml").decode("utf-8")
    assert ".unclear" in ep_css and '<span class="unclear"' in ep_ch


def test_clip_section_title_preserves_short_titles_and_trims_at_word_boundaries(tmp_path: Path) -> None:
    from akshara.compiler.section_slicing import clip_section_title

    # Negative leave-alone: titles <= 130 chars remain 100% byte-identical.
    exact_130 = "CHAPTER IV: The washerman—The potter—The barber and his wife, the village midwife—The Pujari, or the priest of the village goddess"
    assert len(exact_130) == 130
    assert clip_section_title(exact_130) == exact_130
    short = "CHAPTER I: Introduction."
    assert clip_section_title(short) == short

    # Positive real-shelf >130-char cases: never sever words, names, or hyphenated year spans mid-token.
    mill_ch2 = (
        "CHAPTER II: From the Change of the Company into a Joint-stock Company, in 1612, "
        "till the Formation of the third Joint-stock in 1631–2"
    )
    clipped_mill = clip_section_title(mill_ch2)
    assert len(clipped_mill) <= 130
    assert not clipped_mill.endswith("163") and "1631" not in clipped_mill
    assert clipped_mill.endswith("Joint-stock in")

    cunningham_app20 = (
        "APPENDIX XX: THE ADMONITORY LETTERS OF NANAK TO THE FABULOUS MONARCH KARUN; "
        "AND THE PRESCRIPTIVE LETTERS OF GOBIND FOR THE GUIDANCE OF THE SIKHS"
    )
    clipped_cun = clip_section_title(cunningham_app20)
    assert len(clipped_cun) <= 130
    assert not clipped_cun.endswith("GUIDANC")
    assert clipped_cun.endswith("FOR THE")

    buchanan_ch1 = (
        "CHAPTER I: From Madras to Conjeveram, Arcot, Vellore, Paligonda, Satgudam, "
        "Pedda Naikena Durga, Vencataghery, Baydamungulum, Waluru, Catcolli, Tayculum"
    )
    clipped_buch = _clean_toc_display_title(buchanan_ch1)
    assert len(clipped_buch) <= 130
    assert not clipped_buch.endswith("Walur") and not clipped_buch.endswith(",")
    assert clipped_buch.endswith("Baydamungulum")

    # End-to-end TOC-anchored and heading-sliced BookAST section titles never sever mid-word:
    toc_blocks = [
        {"block_id": "p0005-b0001", "page_number": 5, "type": "heading", "plain_text": "CONTENTS"},
        {
            "block_id": "p0005-b0002",
            "page_number": 5,
            "type": "toc_entry",
            "plain_text": f"{mill_ch2} . . . 30",
        },
        {
            "block_id": "p0005-b0003",
            "page_number": 5,
            "type": "toc_entry",
            "plain_text": "CHAPTER III: Later Trade . . . 60",
        },
        {"block_id": "p0030-b0001", "page_number": 30, "type": "heading", "plain_text": "CHAPTER II."},
        {"block_id": "p0030-b0002", "page_number": 30, "type": "body", "plain_text": "Opening prose."},
        {"block_id": "p0060-b0001", "page_number": 60, "type": "heading", "plain_text": "CHAPTER III."},
        {"block_id": "p0060-b0002", "page_number": 60, "type": "body", "plain_text": "Next chapter prose."},
    ]
    specs = _resolve_toc_anchored_specs(toc_blocks, {30: "30", 60: "60"}, page_count=60)
    assert specs is not None
    ch2_spec = next(s for s in specs if s["start_page"] == 30)
    assert not ch2_spec["title"].endswith("163") and len(ch2_spec["title"]) <= 130

    repo = _setup_mini_repo(tmp_path)
    cfg = BookConfig(book_id="heading-clip-demo", title="Clip Demo", authors=["Tester"])
    cfg.save(paths=repo)
    env = {
        "book_id": cfg.book_id,
        "pages": [{"page_number": 1, "status": "extracted", "printed_folio": "1", "page_orientation": "upright"}],
        "blocks": [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "heading",
                "heading_level": 1,
                "bbox": [100, 100, 900, 140],
                "tagged_text": "APPENDIX XX.",
                "plain_text": "APPENDIX XX.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0002",
                "page_number": 1,
                "reading_order": 2,
                "type": "heading",
                "heading_level": 2,
                "bbox": [100, 150, 900, 220],
                "tagged_text": cunningham_app20.split(": ", 1)[1],
                "plain_text": cunningham_app20.split(": ", 1)[1],
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0003",
                "page_number": 1,
                "reading_order": 3,
                "type": "body",
                "bbox": [100, 250, 900, 500],
                "tagged_text": "Body text.",
                "plain_text": "Body text.",
                "style_spans": [],
            },
        ],
    }
    ast_doc = build_book_ast(cfg, env, paths=repo)
    assert ast_doc["sections"][0]["title"] == clipped_cun

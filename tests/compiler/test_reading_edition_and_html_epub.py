"""Tests for ReadingAST transformations, front pages, HTML, and EPUB 3 rendering (D61/D71)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from akshara.compiler.reading_edition import (
    build_reading_edition,
    drop_repeated_headings,
    is_prose_epigraph,
    split_display_title,
    with_opening_small_caps,
)
from akshara.compiler.reading_html import chapter_html
from akshara.compiler.render_epub import render_epub3
from akshara.compiler.render_onepage import render_onepage_html
from akshara.source.scan_record import describe_scan
from akshara.validation.compiled_edition import validate_compiled_edition
from tests.compiler.reading_fixtures import (
    SCAN_RECORD,
)
from tests.compiler.reading_fixtures import (
    reading_doc as _reading_doc,
)
from tests.compiler.reading_fixtures import (
    sub_note_section as _sub_note_section,
)


@pytest.mark.parametrize(
    ("title", "label", "display"),
    [
        ("I.1. Indra, the Rain-Giver", "I.1", "Indra, the Rain-Giver"),
        ("1583–91. RALPH FITCH", "1583–91", "Ralph Fitch"),
        ("CHAPTER III: THE STRUGGLE WITH THE PRATĪHĀRAS.", "CHAPTER III", "The Struggle with the Pratīhāras"),
        ("Book I, Chapter I — Ancient India", "Book I", "Chapter I — Ancient India"),
        ("PART II, Section 3", "PART II", "Section 3"),
        ("Preface", "", "Preface"),
    ],
)
def test_section_titles_split_into_a_label_and_the_title(title: str, label: str, display: str) -> None:
    assert split_display_title(title) == (label, display)


def test_the_printers_heading_that_repeats_the_title_is_shown_once() -> None:
    nodes = [
        {"kind": "page_anchor", "page_number": 41, "printed_folio": "3"},
        {"kind": "heading", "tagged_text": "<i>INDRA, THE RAIN-GIVER.</i>"},
        {"kind": "paragraph", "tagged_text": "Text."},
        {"kind": "heading", "tagged_text": "INDRA, THE RAIN-GIVER."},
    ]
    out, dropped = drop_repeated_headings(nodes, "I.1. Indra, the Rain-Giver")
    assert dropped == 1
    assert [n["kind"] for n in out] == ["page_anchor", "paragraph", "heading"]


def test_opening_words_take_small_capitals_unless_already_set() -> None:
    assert with_opening_small_caps("“Vritra is supposed to confine") == "“<sc>Vritra is supposed</sc> to confine"
    assert with_opening_small_caps("<sc>The</sc> interesting narrative") == "<sc>The</sc> interesting narrative"


def test_a_long_lined_epigraph_is_prose_and_a_short_lined_one_verse() -> None:
    prose = {"tagged_text": "The Rig Veda consists of 1028 hymns, comprising over ten thousand verses.\nThe hymns are"}
    verse = {"tagged_text": "I sing the lay,\nour fathers knew"}
    assert is_prose_epigraph(prose) and not is_prose_epigraph(verse)


def test_scan_facts_are_only_what_the_record_holds() -> None:
    facts = describe_scan(SCAN_RECORD, "laysofancientind00dutt")
    assert facts["holding_library"] == "University of California Libraries"
    assert facts["scan_date"] == "4 February 2008" and facts["ppi"] == "400"
    bare = describe_scan(None, "laysofancientind00dutt")
    assert set(bare) == {"archive_id", "url"}


def test_front_pages_credit_the_holding_library_and_the_internet_archive() -> None:
    front = _reading_doc()["front"]
    source_text = " ".join(t for p in front["source"] for t, _ in p)
    links = [u for p in front["source"] + front["about"] for _, u in p if u]
    assert "University of California Libraries" in source_text and "400 pixels to the inch" in source_text
    assert "https://archive.org/details/laysofancientind00dutt" in links and "https://akshara.ink" in links


def test_front_pages_never_invent_scan_facts() -> None:
    source_text = " ".join(t for p in _reading_doc(scan=None)["front"]["source"] for t, _ in p)
    assert "held by" not in source_text and "scanned on" not in source_text


def test_one_page_edition_stands_alone(tmp_path: Path) -> None:
    out = tmp_path / "html" / "lays-sample.html"
    render_onepage_html(_reading_doc(), out)
    page = out.read_text(encoding="utf-8")
    assert 'name="viewport"' in page and "<script" not in page
    assert "data:font/woff2;base64," in page and "Content-Security-Policy" in page
    assert page.count('class="nref"') == 1 and page.count('role="doc-backlink"') == 1
    assert 'class="sn">1.</span>' in page and '<span class="l">' in page
    assert "Internet Archive" in page and "About Akshara" in page


def test_epub_carries_the_face_the_front_pages_and_pop_up_notes(tmp_path: Path) -> None:
    out = tmp_path / "lays-sample.epub"
    render_epub3(_reading_doc(), out)
    with zipfile.ZipFile(out) as z:
        names = z.namelist()
        assert names[0] == "mimetype"
        assert "EPUB/fonts/garamond-normal.woff2" in names and "EPUB/text/about.xhtml" in names
        for name in names:
            if name.endswith((".xhtml", ".opf")):
                ET.fromstring(z.read(name))
        chapter = z.read("EPUB/text/01-indra.xhtml").decode()
        about = z.read("EPUB/text/about.xhtml").decode()
    assert 'epub:type="footnote"' in chapter and 'epub:type="noteref"' in chapter
    assert 'epub:type="pagebreak"' in chapter
    assert "Internet Archive" in about and "University of California Libraries" in about


def test_source_certified_tier_and_no_archive_id_front_pages() -> None:
    master = {
        "book_id": "cert-no-ia",
        "edition_tier": "source_certified",
        "metadata": {"title": "Test Work", "authors": []},
        "sections": [],
    }
    rd = build_reading_edition(master, front={})
    src_text = " ".join(t for p in rd["front"]["source"] for t, _ in p)
    assert "checked by a person." in src_text
    assert "Internet Archive" not in src_text

    rd_blocked = build_reading_edition({**master, "edition_tier": "blocked"}, front={})
    blk_text = " ".join(t for p in rd_blocked["front"]["source"] for t, _ in p)
    assert "not yet checked by a person" not in blk_text and "wait for a reader" not in blk_text


def test_reading_html_literal_angles_multiline_verse_conservation_and_multiref_notes() -> None:
    sec = {
        "slug": "01-test",
        "kind": "chapter",
        "display_label": "Ch. I",
        "display_title": "Tests",
        "title": "Ch. I. Tests",
        "verse_indent_ch": 4.0,
        "nodes": [
            {
                "kind": "paragraph",
                "tagged_text": "Val < ◖ and < 5 then </ 5 rest[[NOTE:fn1:1:*]] and again[[NOTE:fn1:2:*]] [[FOLIO:7:]]",
            },
            {
                "kind": "verse",
                "stanza_label": "1.",
                "tagged_text": "<i>Line one\nLine two</i>",
            },
            {
                "kind": "figure",
                "image_src": None,
                "placeholder_label": "[Plate missing]",
                "caption_tagged": "Coin of <i>Akbar</i>",
            },
            {"kind": "page_anchor", "page_number": 8, "printed_folio": "8"},
            {"kind": "toc_entry", "tagged_text": "Intro", "margin_notes": [{"tagged_text": "Margin note"}]},
            {"kind": "index_entry", "tagged_text": "Agra, 8", "margin_notes": [{"tagged_text": "Idx note"}]},
            {
                "kind": "missing_page_banner",
                "message": "Missing scan",
                "margin_notes": [{"tagged_text": "Banner note"}],
            },
            {"kind": "page_anchor", "page_number": 9, "printed_folio": "9"},
        ],
        "footnotes": [{"note_id": "fn1", "label": "*", "tagged_text": "Repeated note [[FOLIO:7:vii]]."}],
    }
    _, _, body = chapter_html(sec, xhtml=True, figure_src=lambda _: None)
    ET.fromstring(
        f'<section xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">{body}</section>'
    )
    assert "&lt; ◖" in body and "&lt; 5" in body and "&lt;/ 5 rest" in body
    assert '<span class="l"><i>Line one</i></span>' in body and '<span class="l"><i>Line two</i></span>' in body
    assert "Coin of <i>Akbar</i>" in body
    assert "Margin note" in body and "Idx note" in body and "Banner note" in body
    assert 'data-n="7"' in body and 'data-n="9"' in body
    assert body.count('class="nref"') == 2 and body.count('role="doc-backlink"') == 2
    assert body.count('epub:type="footnote"') == 1


def test_onepage_and_epub_and_validator_edge_fixes(tmp_path: Path) -> None:
    master = {
        "book_id": "edge-forms",
        "edition_tier": "community",
        "metadata": {"title": "L’Édition < 5", "subtitle": "", "authors": [], "language": "fr"},
        "figures_index": [{"image_src": "figures/f1.png", "alt_text": "F1", "caption_plain": "Cap"}],
        "sections": [
            {
                "section_id": "sec-01",
                "slug": "01-intro",
                "kind": "chapter",
                "title": "CHAPTER I. LES INDES",
                "nodes": [
                    {"kind": "page_anchor", "page_number": 1, "printed_folio": "1"},
                    {"kind": "paragraph", "tagged_text": "Texte < 5 & <b>é</b>[[NOTE:fn1:1:*]][[NOTE:fn1:2:*]]"},
                ],
                "footnotes": [{"note_id": "fn1", "label": "*", "tagged_text": "Note unic."}],
            }
        ],
    }
    rd = build_reading_edition(master)
    op = tmp_path / "html" / "edge-forms.html"
    render_onepage_html(rd, op)
    op_txt = op.read_text(encoding="utf-8")
    assert "content-visibility:auto" not in op_txt
    assert "left:calc(100% + 0.9rem)" in op_txt
    assert "invert(.88)" not in op_txt
    assert '<html lang="fr">' in op_txt
    assert '<p class="by">BY</p>' not in op_txt

    epub_p = tmp_path / "edge-forms.epub"
    from PIL import Image

    figs = tmp_path / "figs"
    figs.mkdir()
    Image.new("RGB", (200, 200), "gray").save(figs / "f1.png")
    render_epub3(rd, epub_p, figures_dir=figs)
    with zipfile.ZipFile(epub_p) as zf:
        nav = zf.read("EPUB/nav.xhtml").decode()
        ttl = zf.read("EPUB/text/title.xhtml").decode()
        assert "CHAPTER I" in nav
        assert '<p class="tp-by">BY</p>' not in ttl
        # Tamper nav.xhtml to introduce a duplicate #{sid}-p{folio} page-list link and assert validator catches it
        bad_epub = tmp_path / "bad.epub"
        with zipfile.ZipFile(bad_epub, "w") as out_z:
            out_z.writestr("mimetype", zf.read("mimetype"), compress_type=zipfile.ZIP_STORED)
            for item in zf.infolist():
                if item.filename == "mimetype":
                    continue
                data = zf.read(item.filename)
                if item.filename == "EPUB/nav.xhtml":
                    dup = nav.replace(
                        'href="text/01-intro.xhtml#01-intro-p1">1</a></li>',
                        'href="text/01-intro.xhtml#01-intro-p1">1</a></li><li><a href="text/01-intro.xhtml#01-intro-p1">1</a></li>',
                    )
                    data = dup.encode("utf-8")
                out_z.writestr(item.filename, data, compress_type=zipfile.ZIP_DEFLATED)

    # Confirm duplicate nav page-list check triggers even for #{sid}-p{folio} anchors
    ed_dir = tmp_path / "ed_val"
    (ed_dir / "epub").mkdir(parents=True)
    (ed_dir / "epub" / "edge-forms.epub").write_bytes(bad_epub.read_bytes())
    v = validate_compiled_edition(ed_dir, check_web=False, check_datasets=False)
    assert any(e.get("code") == "duplicate_nav_page_list" for e in v["errors"])


def test_reading_html_links_a_sub_note_from_its_note_and_does_not_call_it_unlinked() -> None:
    _, _, body = chapter_html(_sub_note_section(), xhtml=True, figure_src=lambda _: None)
    ET.fromstring(
        f'<section xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">{body}</section>'
    )
    assert body.count('class="nref"') == 2 and body.count('epub:type="footnote"') == 2
    assert "Lassen, i. p. 1029." in body and body.count("Lassen") == 1
    assert "Unlinked note" not in body


def test_reading_html_lists_a_sub_note_right_after_the_note_that_cites_it() -> None:
    # Second-reader finding on D71: sub-notes were listed after all of the chapter's notes.
    sec = _sub_note_section()
    sec["nodes"].append({"kind": "paragraph", "tagged_text": "Later text[[NOTE:fn3:1:2]]."})
    sec["footnotes"].append({"note_id": "fn3", "label": "2", "tagged_text": "The second main-text note."})
    _, _, body = chapter_html(sec, xhtml=True, figure_src=lambda _: None)
    assert body.index("Kirâtas") < body.index("Lassen, i. p. 1029.") < body.index("The second main-text note.")


def test_index_runs_stay_unbroken_across_page_anchors_and_infer_index_kind() -> None:
    from akshara.compiler.book_ast import _infer_section_kind
    from akshara.compiler.chapter_map import resolve_manual_sections
    from akshara.compiler.render_typst import _section

    assert _infer_section_kind("INDEX", 500) == "index"
    assert _infer_section_kind("GENERAL INDEX.", 400) == "index"
    assert _infer_section_kind("Index I.—Subjects", 300) == "index"
    assert _infer_section_kind("INDEX TO CONTENTS.", 3) == "frontmatter"
    assert _infer_section_kind("GLOSSARY", 300) == "backmatter"

    manual = resolve_manual_sections(
        [
            {"kind": "backmatter", "title": "INDEX", "start_page": 10, "end_page": 12},
            {"kind": "frontmatter", "title": "INDEX TO CONTENTS.", "start_page": 1, "end_page": 2},
        ],
        [{"block_id": "p0001-b0001", "page_number": 1}, {"block_id": "p0010-b0001", "page_number": 10}],
    )
    assert manual[0]["kind"] == "index"
    assert manual[1]["kind"] == "frontmatter"

    idx_sec = {
        "slug": "36-index",
        "kind": "index",
        "display_label": "",
        "display_title": "Index",
        "title": "INDEX",
        "nodes": [
            {"kind": "page_anchor", "page_number": 550, "printed_folio": "500"},
            {"kind": "index_entry", "tagged_text": "Akbar, 12"},
            {"kind": "page_anchor", "page_number": 551, "printed_folio": "501"},
            {"kind": "index_entry", "tagged_text": "Babar, 18"},
            {"kind": "page_anchor", "page_number": 552, "printed_folio": "502"},
            {"kind": "index_entry", "tagged_text": "Chola, 44"},
            {"kind": "page_anchor", "page_number": 553, "printed_folio": "503"},
        ],
        "footnotes": [],
    }
    typ = _section(idx_sec, set())
    assert typ.count("#book-index[") == 1
    assert '#pm("501", hair: false)' in typ and '#pm("502", hair: false)' in typ

    for xhtml in (False, True):
        _, _, h = chapter_html(idx_sec, xhtml=xhtml, figure_src=lambda _: None)
        assert h.count('<ul class="index">') == 1
        assert h.count("</ul>") == 1
        assert 'data-n="501"' in h and 'data-n="502"' in h
        if xhtml:
            assert 'epub:type="index" role="doc-index"' in h
            ET.fromstring(
                f'<div xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">{h}</div>'
            )

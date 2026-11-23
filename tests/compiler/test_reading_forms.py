"""The reading forms of D61: the Typst print edition, the one-page HTML and the EPUB, from one reading copy."""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

import pymupdf as fitz
import pytest

from akshara.compiler.reading_edition import (
    build_reading_edition,
    drop_repeated_headings,
    is_prose_epigraph,
    split_display_title,
    with_opening_small_caps,
)
from akshara.compiler.render_epub import render_epub3
from akshara.compiler.render_onepage import render_onepage_html
from akshara.compiler.render_typst import esc, render_typst_pdf
from akshara.source.scan_record import describe_scan

SCAN_RECORD = {
    "retrieved_at": "2026-11-23T00:00:00Z",
    "retrieved_from": "https://archive.org/metadata/laysofancientind00dutt/metadata",
    "metadata": {
        "identifier": "laysofancientind00dutt",
        "contributor": "University of California Libraries",
        "scandate": "20080204190147",
        "ppi": "400",
        "camera": "Canon 5D",
        "sponsor": "MSN",
    },
}


@pytest.mark.parametrize(
    ("title", "label", "display"),
    [
        ("I.1. Indra, the Rain-Giver", "I.1", "Indra, the Rain-Giver"),
        ("1583–91. RALPH FITCH", "1583–91", "Ralph Fitch"),
        ("CHAPTER III: THE STRUGGLE WITH THE PRATĪHĀRAS.", "CHAPTER III", "The Struggle with the Pratīhāras"),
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


def _reading_doc(scan: dict[str, Any] | None = SCAN_RECORD) -> dict[str, Any]:
    master = {
        "book_id": "lays-sample",
        "edition_tier": "machine_checked",
        "metadata": {
            "title": "Lays of Ancient India",
            "subtitle": "Selections from Indian Poetry",
            "authors": ["Romesh Chunder Dutt"],
            "publication_year": 1894,
            "imprint": "London: Kegan Paul",
            "archive_id": "laysofancientind00dutt",
            "language": "en",
        },
        "figures_index": [],
        "sections": [
            {
                "section_id": "sec-01",
                "slug": "01-indra",
                "kind": "chapter",
                "title": "I.1. Indra, the Rain-Giver",
                "nodes": [
                    {"kind": "page_anchor", "page_number": 41, "printed_folio": "3"},
                    {"kind": "heading", "level": 1, "tagged_text": "INDRA, THE RAIN-GIVER.", "plain_text": "INDRA."},
                    {
                        "kind": "paragraph",
                        "tagged_text": "Vritra (the cloud) confines the waters #1 [sic] ;<sup>[[NOTE:sec-01-fn-001:1:*]]</sup>",
                    },
                    {"kind": "heading", "level": 3, "tagged_text": "1.", "plain_text": "1."},
                    {
                        "kind": "verse",
                        "block_id": "b1",
                        "page_number": 41,
                        "tagged_text": "I <sc>SING</sc> the lay,\nHow Indra slew!",
                    },
                    {
                        "kind": "table",
                        "column_count": 2,
                        "caption_tagged": "Summary.",
                        "header_rows": [{"cells": [{"tagged_text": "Crop"}, {"tagged_text": "Rs.", "colspan": 3}]}],
                        "body_rows": [
                            {"cells": [{"tagged_text": "Rice"}, {"tagged_text": "4,18,43,575", "align": "right"}]}
                        ],
                    },
                ],
                "footnotes": [{"note_id": "sec-01-fn-001", "label": "*", "tagged_text": "Muir’s Texts, p. 79."}],
            }
        ],
    }
    return build_reading_edition(
        master, front={"scan": describe_scan(scan, "laysofancientind00dutt"), "source_sha256": "ab" * 32}
    )


def test_front_pages_credit_the_holding_library_and_the_internet_archive() -> None:
    front = _reading_doc()["front"]
    source_text = " ".join(t for p in front["source"] for t, _ in p)
    links = [u for p in front["source"] + front["about"] for _, u in p if u]
    assert "University of California Libraries" in source_text and "400 pixels to the inch" in source_text
    assert "https://archive.org/details/laysofancientind00dutt" in links and "https://akshara.ink" in links


def test_front_pages_never_invent_scan_facts() -> None:
    source_text = " ".join(t for p in _reading_doc(scan=None)["front"]["source"] for t, _ in p)
    assert "held by" not in source_text and "scanned on" not in source_text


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

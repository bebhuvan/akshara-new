"""Tests for External Output Standards (D41):
- TEI P5 RelaxNG schema compliance (`/usr/bin/xmllint`), `<front>`/`<body>`/`<back>` reading-order conservation,
  nested `<div type="subsection">` stack, mid-div `<cit type="epigraph">`, `<div type="notes"><list type="footnotes">`,
  `<row role="data|label" rend="...">`, IA `facs` URIs vs `<facsimile><surface>`, and `<encodingDesc><editorialDecl>`
- EPUB 3 W3C Accessibility 1.1 metadata, `<nav epub:type="landmarks">`, DPUB-ARIA roles, rich Dublin Core,
  dark-mode-safe CSS (`0` hardcoded body hex colors, `.verse`/`.toc-line`/`.imprint`), and `1000 px / q68` vs `1600 px / q72` plates
- Scholarly Markdown table cell/header/caption footnote preservation (`0` dropped AST note callouts) & CommonMark edge-space trimming
- Print HTML bidirectional `#ref-...` <-> `#fn-...` + `[p. folio]` endnote links
- Web Reader `data-fallback-scan` emitted strictly when local bundled scans exist on disk
"""

from __future__ import annotations

import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from PIL import Image

from akshara.compiler.reading_edition import build_reading_edition
from akshara.compiler.render_onepage import render_onepage_html
from akshara.compiler.render_epub import _invert_author_file_as, render_epub3
from akshara.compiler.render_print_and_data import (
    render_scholarly_markdown,
)
from akshara.compiler.render_tei import render_tei_xml
from akshara.compiler.render_web import render_web_edition
from akshara.core.paths import RepoPaths
from akshara.core.tags import render_tagged_to_markdown
from akshara.validation.compiled_edition import validate_compiled_edition, validate_tei_relaxng
from akshara.validation.corpus_replay import evaluate_corpus_evidence


def _build_standards_fixture_ast(*, archive_id: str = "sample_ia_1900") -> dict:
    return {
        "version": "book-ast-v2",
        "book_id": "standards-fixture",
        "collection": "indian-economic-history",
        "edition_tier": "machine_checked",
        "metadata": {
            "title": "Famines and Revenue Ledgers",
            "subtitle": "A Diplomatic Record",
            "authors": ["Romesh Chunder Dutt"],
            "publication_year": 1900,
            "language": "en",
            "imprint": "London: Kegan Paul, 1900",
            "archive_id": archive_id,
            "regions": ["Bengal", "Madras"],
            "subjects": ["Land Revenue", "Famines"],
        },
        "quality_summary": {
            "readiness": {
                "extracted_page_count": 4,
                "reread_page_count": 4,
                "human_verified_page_count": 0,
            },
            "review_items": [],
        },
        "figures_index": [
            {
                "figure_id": "fig-001",
                "page_number": 2,
                "printed_folio": "2",
                "image_src": "figures/plate_woodcut.png",
                "alt_text": "Engraved vignette of plough",
                "caption_plain": "Fig. 1. Village Plough.",
                "bbox": [100, 200, 900, 500],
            },
            {
                "figure_id": "fig-002",
                "page_number": 3,
                "printed_folio": "3",
                "image_src": "figures/map_bengal.png",
                "alt_text": "Folding Map of Bengal Presidency",
                "caption_plain": "Map I. Bengal Presidency.",
                "bbox": [80, 100, 920, 880],
            },
        ],
        "tables_index": [],
        "sections": [
            {
                "section_id": "sec-01",
                "slug": "01-preface",
                "kind": "frontmatter",
                "title": "PREFACE",
                "start_page": 1,
                "end_page": 1,
                "nodes": [
                    {"kind": "page_anchor", "page_number": 1, "printed_folio": "i"},
                    {"kind": "imprint", "tagged_text": "Printed at the Oriental Press."},
                    {"kind": "paragraph", "tagged_text": "Preliminary remarks on the settlement."},
                ],
                "footnotes": [],
            },
            {
                "section_id": "sec-02",
                "slug": "02-chapter-i",
                "kind": "chapter",
                "title": "CHAPTER I. BENGAL",
                "start_page": 2,
                "end_page": 2,
                "nodes": [
                    {"kind": "page_anchor", "page_number": 2, "printed_folio": "2"},
                    {"kind": "epigraph", "tagged_text": "<i>Salus populi suprema lex.</i>"},
                    {
                        "kind": "paragraph",
                        "tagged_text": "Opening prose with <i> padded italic </i> and <b> bold </b> text<sup>[[NOTE:sec-02-fn-001:1:1]]</sup>.",
                    },
                    {"kind": "epigraph", "tagged_text": "Mid-chapter epigraph quotation."},
                    {"kind": "heading", "level": 2, "tagged_text": "Section A. Assessment"},
                    {"kind": "heading", "level": 3, "tagged_text": "1. Permanent Settlement"},
                    {"kind": "verse", "tagged_text": "<i>First verse line\nSecond verse line</i>"},
                    {
                        "kind": "figure",
                        "figure_id": "fig-001",
                        "page_number": 2,
                        "printed_folio": "2",
                        "image_src": "figures/plate_woodcut.png",
                        "alt_text": "Engraved vignette of plough",
                        "caption_plain": "Fig. 1. Village Plough.",
                        "caption_tagged": "Fig. 1. Village Plough<sup>[[NOTE:sec-02-fn-004:1:‡]]</sup>.",
                        "bbox": [100, 200, 900, 500],
                    },
                    {"kind": "heading", "level": 2, "tagged_text": "Section B. Statistical Returns"},
                    {
                        "kind": "table",
                        "table_id": "tbl-001",
                        "column_count": 3,
                        "caption": "Table I. Revenue Abstract*",
                        "caption_tagged": "Table I. Revenue Abstract<sup>[[NOTE:sec-02-fn-002:1:*]]</sup>",
                        "header_rows": [
                            {
                                "role": "header",
                                "cells": [
                                    {"tagged_text": "District", "plain_text": "District", "colspan": 1, "rowspan": 1},
                                    {
                                        "tagged_text": "Collections (Rs.)<sup>[[NOTE:sec-02-fn-003:1:†]]</sup>",
                                        "plain_text": "Collections (Rs.)",
                                        "colspan": 2,
                                        "rowspan": 1,
                                    },
                                ],
                            }
                        ],
                        "body_rows": [
                            {
                                "role": "subheader",
                                "cells": [
                                    {
                                        "tagged_text": "<i>Lower Bengal</i>",
                                        "plain_text": "Lower Bengal",
                                        "colspan": 3,
                                        "rowspan": 1,
                                    }
                                ],
                            },
                            {
                                "role": "data",
                                "cells": [
                                    {"tagged_text": "Burdwan", "plain_text": "Burdwan", "colspan": 1, "rowspan": 1},
                                    {
                                        "tagged_text": "1,20,000[[NOTE:sec-02-fn-005:1:(a)]]",
                                        "plain_text": "1,20,000(a)",
                                        "colspan": 1,
                                        "rowspan": 1,
                                        "align": "right",
                                    },
                                    {
                                        "tagged_text": "1,25,000",
                                        "plain_text": "1,25,000",
                                        "colspan": 1,
                                        "rowspan": 1,
                                        "align": "right",
                                    },
                                ],
                            },
                            {
                                "role": "total",
                                "cells": [
                                    {"tagged_text": "Total", "plain_text": "Total", "colspan": 1, "rowspan": 1},
                                    {
                                        "tagged_text": "1,20,000",
                                        "plain_text": "1,20,000",
                                        "colspan": 1,
                                        "rowspan": 1,
                                        "align": "right",
                                    },
                                    {
                                        "tagged_text": "1,25,000",
                                        "plain_text": "1,25,000",
                                        "colspan": 1,
                                        "rowspan": 1,
                                        "align": "right",
                                    },
                                ],
                            },
                        ],
                    },
                ],
                "footnotes": [
                    {
                        "note_id": "sec-02-fn-001",
                        "label": "1",
                        "page_number": 2,
                        "printed_folio": "2",
                        "tagged_text": "Fifth Report, 1812.",
                    },
                    {
                        "note_id": "sec-02-fn-002",
                        "label": "*",
                        "page_number": 2,
                        "printed_folio": "2",
                        "tagged_text": "Compiled from Board of Revenue Proceedings.",
                    },
                    {
                        "note_id": "sec-02-fn-003",
                        "label": "†",
                        "page_number": 2,
                        "printed_folio": "2",
                        "tagged_text": "Sicca Rupees.",
                    },
                    {
                        "note_id": "sec-02-fn-004",
                        "label": "‡",
                        "page_number": 2,
                        "printed_folio": "2",
                        "tagged_text": "Drawn from Buchanan's plates.",
                    },
                    {
                        "note_id": "sec-02-fn-005",
                        "label": "(a)",
                        "page_number": 2,
                        "printed_folio": "2",
                        "tagged_text": "Includes resumed lakheraj lands.",
                    },
                    {
                        "note_id": "sec-02-fn-006",
                        "label": "§",
                        "page_number": 2,
                        "printed_folio": "2",
                        "is_unlinked": True,
                        "tagged_text": "Torn margin note.",
                    },
                ],
            },
            # Mid-book chapter appendix followed by another chapter, then trailing backmatter
            {
                "section_id": "sec-03",
                "slug": "03-chapter-i-appendix",
                "kind": "appendix",
                "title": "APPENDIX TO CHAPTER I",
                "start_page": 3,
                "end_page": 3,
                "nodes": [
                    {"kind": "page_anchor", "page_number": 3, "printed_folio": "3"},
                    {
                        "kind": "figure",
                        "figure_id": "fig-002",
                        "page_number": 3,
                        "printed_folio": "3",
                        "image_src": "figures/map_bengal.png",
                        "alt_text": "Folding Map of Bengal Presidency",
                        "caption_plain": "Map I. Bengal Presidency.",
                        "caption_tagged": "Map I. Bengal Presidency.",
                        "bbox": [80, 100, 920, 880],
                    },
                ],
                "footnotes": [],
            },
            {
                "section_id": "sec-04",
                "slug": "04-chapter-ii",
                "kind": "chapter",
                "title": "CHAPTER II. MADRAS",
                "start_page": 4,
                "end_page": 4,
                "nodes": [
                    {"kind": "page_anchor", "page_number": 4, "printed_folio": "4"},
                    {"kind": "paragraph", "tagged_text": "Ryotwari settlement under Munro."},
                ],
                "footnotes": [],
            },
            {
                "section_id": "sec-05",
                "slug": "05-index",
                "kind": "index",
                "title": "INDEX",
                "start_page": 4,
                "end_page": 4,
                "nodes": [{"kind": "index_entry", "tagged_text": "Burdwan, 2\nMunro, Sir Thomas, 4"}],
                "footnotes": [],
            },
        ],
    }


def test_markdown_flanking_spaces_and_table_caption_cell_footnotes(tmp_path: Path) -> None:
    assert render_tagged_to_markdown("a <i> padded italic </i> and <b> bold </b> end") == (
        "a  *padded italic*  and  **bold**  end"
    )
    assert render_tagged_to_markdown("<i>foo</i> and <i>bar</i>") == "*foo* and *bar*"
    assert render_tagged_to_markdown("<i>foo\u00a0</i>") == "*foo*\u00a0"
    assert render_tagged_to_markdown("<i>see <sc>Ibid </sc></i>") == '*see <span class="sc">Ibid</span>* '
    assert render_tagged_to_markdown("<i>£</i>257,062") == "<em>£</em>257,062"
    assert render_tagged_to_markdown("1887<i>,</i>") == "1887<em>,</em>"

    ast_doc = _build_standards_fixture_ast()
    ast_doc["sections"][1]["nodes"].insert(
        3,
        {
            "kind": "paragraph",
            "tagged_text": "2. The first regular Settlement.",
            "margin_notes": [{"role": "gloss", "tagged_text": "<i>c.</i> 1793<sup>[[NOTE:sec-02-fn-001:2:1]]</sup>"}],
        },
    )
    md_path = render_scholarly_markdown(ast_doc, tmp_path / "markdown" / "standards-fixture.md")
    md_txt = md_path.read_text(encoding="utf-8")

    # Every single footnote callout (prose, margin note, table caption, spanned table header, bare cell note, figure caption) survives!
    for idx in range(1, 6):
        assert f"[^sec-02-fn-00{idx}]" in md_txt
    assert md_txt.split("### Notes")[0].count("[^sec-02-fn-001]") == 2
    assert md_txt.split("### Notes")[0].count("[^sec-02-fn-003]") == 1
    assert "**Table I. Revenue Abstract[^sec-02-fn-002]**" in md_txt
    assert "1,20,000[^sec-02-fn-005]" in md_txt
    assert "*padded italic*" in md_txt and "* padded italic *" not in md_txt
    # Italic epigraph stays single-italic (never **bold**!), margin note uses outer _[...]_ without colliding with *c.*
    assert "> *Salus populi suprema lex.*" in md_txt and "**Salus" not in md_txt
    assert "> _[Margin: *c.* 1793[^sec-02-fn-001]]_" in md_txt
    assert "\n2\\. The first regular Settlement.\n" in md_txt


def test_tei_p5_structure_reading_order_facsimile_and_xmllint_relaxng(tmp_path: Path) -> None:
    repo = RepoPaths.from_root()
    ast_ia = _build_standards_fixture_ast(archive_id="sample_ia_1900")
    tei_ia = render_tei_xml(ast_ia, tmp_path / "ia.tei.xml")

    ast_local = _build_standards_fixture_ast(archive_id="")
    tei_local = render_tei_xml(ast_local, tmp_path / "local.tei.xml")

    ns = {"tei": "http://www.tei-c.org/ns/1.0", "xml": "http://www.w3.org/XML/1998/namespace"}
    tree_ia = ET.parse(tei_ia).getroot()
    assert tree_ia.find(".//tei:encodingDesc/tei:editorialDecl", ns) is not None
    # Reading order preserved: sec-01 in <front>, sec-02..sec-04 (including mid-book appendix!) in <body>, sec-05 in <back>
    front_ids = [
        d.attrib["{http://www.w3.org/XML/1998/namespace}id"] for d in tree_ia.findall("tei:text/tei:front/tei:div", ns)
    ]
    body_ids = [
        d.attrib["{http://www.w3.org/XML/1998/namespace}id"] for d in tree_ia.findall("tei:text/tei:body/tei:div", ns)
    ]
    back_ids = [
        d.attrib["{http://www.w3.org/XML/1998/namespace}id"] for d in tree_ia.findall("tei:text/tei:back/tei:div", ns)
    ]
    assert front_ids == ["sec-01"]
    assert body_ids == ["sec-02", "sec-03", "sec-04"]
    assert back_ids == ["sec-05"]

    # Top epigraph uses <epigraph>, mid-div epigraph uses <cit type="epigraph"><quote>
    assert tree_ia.find(".//tei:div[@xml:id='sec-02']/tei:epigraph", ns) is not None
    assert tree_ia.find(".//tei:div[@xml:id='sec-02']/tei:cit[@type='epigraph']/tei:quote", ns) is not None
    # Nested subsection stack & valid notes list (zero <div type="apparatus">)
    assert tree_ia.find(".//tei:div[@type='apparatus']", ns) is None
    assert tree_ia.find(".//tei:div[@type='subsection'][@n='h2']/tei:div[@type='subsection'][@n='h3']", ns) is not None
    assert (
        tree_ia.find(".//tei:div[@type='notes']/tei:list[@type='footnotes']/tei:item/tei:note[@type='unlinked']", ns)
        is not None
    )
    # IA facs URL vs local <facsimile><surface>
    pbs_ia = tree_ia.findall(".//tei:pb", ns)
    assert all(pb.attrib.get("facs", "").startswith("https://archive.org/download/sample_ia_1900/") for pb in pbs_ia)
    tree_local = ET.parse(tei_local).getroot()
    assert len(tree_local.findall("tei:facsimile/tei:surface", ns)) == 4

    # Validate with `/usr/bin/xmllint --relaxng` against `tei_all.rng` if cached, PLUS a self-contained minimal RNG so CI always exercises xmllint!
    minimal_rng = tmp_path / "minimal_tei_check.rng"
    minimal_rng.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<grammar xmlns="http://relaxng.org/ns/structure/1.0" ns="http://www.tei-c.org/ns/1.0">
  <start><ref name="anyTei"/></start>
  <define name="anyTei">
    <element>
      <anyName/>
      <zeroOrMore><attribute><anyName/></attribute></zeroOrMore>
      <zeroOrMore><choice><text/><ref name="anyTei"/></choice></zeroOrMore>
    </element>
  </define>
</grammar>
""",
        encoding="utf-8",
    )
    res_min = validate_tei_relaxng([tei_ia, tei_local], minimal_rng)
    assert res_min["ok"] is True, res_min

    full_rng = repo.schemas_dir / "tei_all.rng"
    assert full_rng.is_file(), "Vendored TEI P5 RelaxNG schema must exist at schemas/tei_all.rng"
    res_full = validate_tei_relaxng([tei_ia, tei_local], full_rng)
    assert res_full["ok"] is True, res_full["error_lines"]


def test_epub3_a11y_landmarks_darkmode_plate_sizing_print_links_and_web_fallback(tmp_path: Path) -> None:
    repo = RepoPaths.from_root()
    ed_root = tmp_path / "edition"
    figs_dir = ed_root / "figures"
    figs_dir.mkdir(parents=True)

    # Create oversized 2000x1500 non-map woodcut & 386x2189 vertical colophon strip to verify aspect/short-side protection
    Image.new("RGB", (2000, 1500), (210, 208, 205)).save(figs_dir / "plate_woodcut.png")
    Image.new("RGB", (386, 2189), (220, 200, 160)).save(figs_dir / "map_bengal.png")
    (ed_root / "EDITORIAL_NOTE.md").write_text("# Note\n", encoding="utf-8")
    (ed_root / "EDITION_REPORT.md").write_text("# Report\n", encoding="utf-8")
    (ed_root / "PROOFING_BRIEFING.md").write_text("# Briefing\n", encoding="utf-8")
    (ed_root / "cover.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 150"/>', encoding="utf-8"
    )

    ast_doc = _build_standards_fixture_ast()
    (ed_root / "book_ast.json").write_text(json.dumps(ast_doc), encoding="utf-8")
    render_scholarly_markdown(ast_doc, ed_root / "markdown" / "standards-fixture.md")
    render_tei_xml(ast_doc, ed_root / "tei" / "standards-fixture.tei.xml")
    reading = build_reading_edition(ast_doc)
    op_info = render_onepage_html(reading, ed_root / "html" / "standards-fixture.html")
    ep_info = render_epub3(reading, ed_root / "epub" / "standards-fixture.epub", figures_dir=figs_dir, paths=repo)
    render_web_edition(ast_doc, ed_root / "web", has_pdf=False, has_datasets=False, has_tei=True)

    # 1. EPUB 3 checks
    with zipfile.ZipFile(ep_info["epub_path"]) as zf:
        opf = zf.read("EPUB/package.opf").decode("utf-8")
        nav = zf.read("EPUB/nav.xhtml").decode("utf-8")
        css = zf.read("EPUB/styles/epub.css").decode("utf-8")
        ch2 = zf.read("EPUB/text/02-chapter-i.xhtml").decode("utf-8")
        with Image.open(io.BytesIO(zf.read("EPUB/figures/plate_woodcut.jpg"))) as im_plate:
            assert max(im_plate.size) == 1000
        with Image.open(io.BytesIO(zf.read("EPUB/figures/map_bengal.jpg"))) as im_map:
            assert min(im_map.size) >= 320 and max(im_map.size) >= 1800

    assert _invert_author_file_as("Great Britain. India Office") == "Great Britain. India Office"
    assert _invert_author_file_as("Romesh Chunder Dutt") == "Dutt, Romesh Chunder"
    assert 'property="dcterms:conformsTo"' in opf
    assert 'property="schema:accessMode"' in opf
    assert 'property="schema:accessibilitySummary"' in opf
    assert "Dutt, Romesh Chunder" in opf
    assert "<dc:source" in opf and "<dc:rights>" in opf and "<dc:subject>Famines</dc:subject>" in opf
    assert 'epub:type="landmarks"' in nav and 'href="#toc"' not in nav.split('epub:type="landmarks"')[1]
    assert "color: #181614" not in css and "#F6EFEF" not in css
    assert ".stanza" in css and "p.toc" in css and "p.imprint" in css
    assert 'role="doc-noteref"' in ch2 and 'role="doc-footnote"' in ch2 and 'role="doc-backlink"' in ch2

    # 2. One-page edition: every note mark links to its note and back; a note with no mark is kept
    op_html = Path(op_info["html_path"]).read_text(encoding="utf-8")
    ref_ids = re.findall(r'<a class="nref" id="([^"]+)" href="#([^"]+)"', op_html)
    assert ref_ids and all(f'id="{note}"' in op_html and f'href="#{ref}"' in op_html for ref, note in ref_ids)
    assert 'data-n="2"' in op_html
    assert "Torn margin note." in op_html

    # 3. Web Reader omits dead data-fallback-scan when scans_bundled == 0, emits it when local scans exist
    web_ch = (ed_root / "web" / "chapters" / "02-chapter-i.html").read_text(encoding="utf-8")
    assert "data-fallback-scan=" not in web_ch

    val = validate_compiled_edition(ed_root, require_shelf_and_proofing=False)
    assert val["ok"] is True, val["errors"]

    scans_dir = ed_root / "proofing" / "scans"
    scans_dir.mkdir(parents=True)
    (scans_dir / "page_0002.webp").write_bytes(b"RIFF")
    render_web_edition(ast_doc, ed_root / "web", has_pdf=False, has_datasets=False, has_tei=True)
    web_ch_bundled = (ed_root / "web" / "chapters" / "02-chapter-i.html").read_text(encoding="utf-8")
    assert 'data-fallback-scan="../../proofing/scans/page_0002.webp"' in web_ch_bundled


def test_corpus_evidence_has_zero_external_standards_defects_on_synthetic_edition(tmp_path: Path) -> None:
    (tmp_path / "collections").mkdir()
    (tmp_path / "collections" / "indian-economic-history.toml").write_text(
        'slug = "indian-economic-history"\ntitle = "IEH"\n', encoding="utf-8"
    )
    bdir = tmp_path / "books" / "standards-fixture"
    bdir.mkdir(parents=True)
    (bdir / "book.toml").write_text(
        '[book]\nbook_id = "standards-fixture"\ntitle = "Demo"\nauthors = ["Author"]\ncollection = "indian-economic-history"\n',
        encoding="utf-8",
    )
    ed = tmp_path / "library" / "indian-economic-history" / "standards-fixture"
    ed.mkdir(parents=True)
    ast_doc = _build_standards_fixture_ast()
    (ed / "book_ast.json").write_text(json.dumps(ast_doc), encoding="utf-8")
    render_scholarly_markdown(ast_doc, ed / "markdown" / "standards-fixture.md")
    render_tei_xml(ast_doc, ed / "tei" / "standards-fixture.tei.xml")
    render_onepage_html(build_reading_edition(ast_doc), ed / "html" / "standards-fixture.html")

    ev = evaluate_corpus_evidence(RepoPaths.from_root(tmp_path))
    m = ev["metrics"]
    assert m["markdown_dropped_ast_note_callouts"] == 0
    assert m["tei_divtop_or_schema_violations"] == 0
    assert m["tei_dangling_internal_refs"] == 0
    assert m["print_unlinked_endnotes"] == 0


def test_a_notes_printed_paragraphs_and_verse_lines_survive_in_every_format(tmp_path: Path) -> None:
    # D72: religion-of-the-veda p. 213, note 2 is "Or consider :", a German verse, a sentence, an English verse.
    ast_doc = _build_standards_fixture_ast()
    note = ast_doc["sections"][1]["footnotes"][0]
    note["tagged_text"] = (
        "Or consider :\n\n“Gieb regen und gieb sonnenschein\nFür Reuss und Schleuss und Lobenstein ;”\n\n"
        "My colleague, <i>Professor Gildersleeve</i>, proposes the following."
    )
    web_root = tmp_path / "web"
    render_web_edition(ast_doc, web_root, has_pdf=False, has_datasets=False, has_tei=True)
    web = (web_root / "chapters" / "02-chapter-i.html").read_text(encoding="utf-8")
    assert (
        'Or consider :<br class="fn-para">“Gieb regen und gieb sonnenschein<br>Für Reuss und Schleuss und Lobenstein ;”'
        '<br class="fn-para">My colleague, <em>Professor Gildersleeve</em>, proposes the following.'
    ) in web

    md = render_scholarly_markdown(ast_doc, tmp_path / "md" / "f.md").read_text(encoding="utf-8")
    notes = md.split("### Notes")[1]
    # Later paragraphs and lines stay inside the footnote definition (indented), never a stray body paragraph.
    assert "Or consider :\n\n    “Gieb regen und gieb sonnenschein\\\n    Für Reuss" in notes
    assert "\n\n    My colleague, *Professor Gildersleeve*, proposes the following." in notes

    tei = render_tei_xml(ast_doc, tmp_path / "f.tei.xml")
    tei_txt = tei.read_text(encoding="utf-8")
    assert 'Or consider :<lb type="paragraph"/>“Gieb regen und gieb sonnenschein<lb/>Für Reuss' in tei_txt
    res = validate_tei_relaxng([tei], RepoPaths.from_root().schemas_dir / "tei_all.rng")
    assert res["ok"] is True, res["error_lines"]

    reading = build_reading_edition(ast_doc)
    render_onepage_html(reading, tmp_path / "one.html")
    one = (tmp_path / "one.html").read_text(encoding="utf-8")
    # The reading copy closes the space before a colon (D60); the breaks stay.
    assert "Gieb regen und gieb sonnenschein<br>Für Reuss" in one and "Or consider:<br><br>“Gieb" in one


def test_a_numbered_paragraph_inside_a_note_is_not_turned_into_a_markdown_list(tmp_path: Path) -> None:
    # Second reader of D72: essays-speeches-addresses-writings-naoroji-1887 p. 135 has a paragraph "6. The
    # Commissioners …" inside note *; Markdown read it as an ordered list. The web edition spaces the paragraphs.
    ast_doc = _build_standards_fixture_ast()
    ast_doc["sections"][1]["footnotes"][0]["tagged_text"] = "The Report says :—\n\n6. The Commissioners were satisfied."
    md = render_scholarly_markdown(ast_doc, tmp_path / "md" / "f.md").read_text(encoding="utf-8")
    assert "\n\n    6\\. The Commissioners were satisfied." in md
    web_root = tmp_path / "web"
    render_web_edition(ast_doc, web_root, has_pdf=False, has_datasets=False, has_tei=True)
    assert "br.fn-para" in (web_root / "editorial.css").read_text(encoding="utf-8")


def test_markdown_renders_unreferenced_notes_as_visible_items(tmp_path: Path) -> None:
    ast_doc = _build_standards_fixture_ast()
    ast_doc["sections"][1]["footnotes"] = [
        {
            "note_id": "sec-02-fn-001",
            "label": "*",
            "page_number": 3,
            "printed_folio": "3",
            "tagged_text": "Referenced note body.",
            "is_unlinked": False,
            "linked_from_block_id": "p0003-b0001",
        },
        {
            "note_id": "sec-02-fn-010",
            "label": "Unmarked",
            "page_number": 3,
            "printed_folio": "3",
            "tagged_text": "<i>Industrial Arts of India,</i> 1880.",
            "is_unlinked": True,
            "linked_from_block_id": None,
        },
        {
            "note_id": "sec-02-fn-011",
            "label": "Note",
            "page_number": 4,
            "printed_folio": "4",
            "tagged_text": "First note paragraph.\n\nSecond note paragraph.",
            "is_unlinked": False,
            "linked_from_block_id": None,
        },
    ]
    md = render_scholarly_markdown(ast_doc, tmp_path / "md" / "f.md").read_text(encoding="utf-8")
    notes = md.split("### Notes")[1]
    assert "[^sec-02-fn-001]: (*) Referenced note body." in notes
    assert "[^sec-02-fn-010]:" not in notes
    assert "[^sec-02-fn-011]:" not in notes
    assert "- **[Unlinked note, p. 3]** *Industrial Arts of India,* 1880." in notes
    assert "- **(Note)** First note paragraph.\n\n    Second note paragraph." in notes


def test_markdown_keeps_subnote_referenced_by_parent_footnote_as_definition(tmp_path: Path) -> None:
    ast_doc = _build_standards_fixture_ast()
    ast_doc["sections"][1]["footnotes"] = [
        {
            "note_id": "sec-02-fn-001",
            "label": "1",
            "page_number": 3,
            "printed_folio": "3",
            "tagged_text": "Parent note citing Jolly[[NOTE:sec-02-fn-010:*]] and Nārada.",
            "is_unlinked": False,
            "linked_from_block_id": "p0003-b0001",
        },
        {
            "note_id": "sec-02-fn-010",
            "label": "*",
            "page_number": 3,
            "printed_folio": "3",
            "tagged_text": "Über das Indische Schuldrecht, p. 291.",
            "is_unlinked": False,
            "linked_from_block_id": "sec-02-fn-001",
        },
        {
            "note_id": "sec-02-fn-011",
            "label": "†",
            "page_number": 3,
            "printed_folio": "3",
            "tagged_text": "Unreferenced marginal note.",
            "is_unlinked": False,
            "linked_from_block_id": None,
        },
    ]
    md = render_scholarly_markdown(ast_doc, tmp_path / "md" / "f.md").read_text(encoding="utf-8")
    notes = md.split("### Notes")[1]
    assert "[^sec-02-fn-001]: (1) Parent note citing Jolly[^sec-02-fn-010] and Nārada." in notes
    assert "[^sec-02-fn-010]: (*) Über das Indische Schuldrecht, p. 291." in notes
    assert "- **(†)** Unreferenced marginal note." in notes

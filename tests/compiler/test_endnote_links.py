"""Unit and 8-format render-parity tests for back-of-book endnote linking (D5)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

from akshara.compiler.book_ast import build_book_ast
from akshara.compiler.reading_edition import build_reading_edition
from akshara.compiler.render_epub import render_epub3
from akshara.compiler.render_hugo import render_hugo_edition
from akshara.compiler.render_markdown import render_scholarly_markdown
from akshara.compiler.render_onepage import render_onepage_html
from akshara.compiler.render_tei import render_tei_xml
from akshara.compiler.render_typst import render_typst_pdf
from akshara.compiler.render_web import render_web_edition
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.validation.assembly_integrity import (
    find_bare_body_callouts,
    find_blocks_published_twice,
    find_content_blocks_missing_from_ast,
)
from akshara.validation.compiled_edition import (
    validate_compiled_edition,
    validate_epubcheck_batch,
    validate_tei_relaxng,
)


def _blk(
    bid: str,
    btype: str,
    text: str,
    *,
    page: int,
    heading_level: int | None = None,
    note_label: str | None = None,
) -> dict[str, Any]:
    d: dict[str, Any] = {
        "block_id": bid,
        "page_number": page,
        "type": btype,
        "bbox": [60, 120, 920, 180],
        "tagged_text": text,
        "plain_text": text.replace("<sup>", "").replace("</sup>", "").replace("<sc>", "").replace("</sc>", ""),
    }
    if heading_level is not None:
        d["heading_level"] = heading_level
    if note_label is not None:
        d["note_label"] = note_label
    return d


def test_back_of_book_endnote_linking_and_all_renderers(tmp_path: Path) -> None:
    blocks = [
        # Chapter I with BOTH foot-of-page footnote (a) AND back-of-book endnotes 1, 2, 3
        _blk("p0001-b0001", "heading", "CHAPTER I: EARLY FAMINES", page=1, heading_level=1),
        _blk(
            "p0001-b0002",
            "body",
            "Before 1770.<sup>(a)</sup><sup>1</sup> Records of 1660<sup>2</sup> and Peter Martin<sup>3</sup> survive.",
            page=1,
        ),
        _blk("p0001-b0003", "footnote", "(a) Foot-of-page note.", page=1, note_label="(a)"),
        # Chapter II with endnotes 1, 2
        _blk("p0002-b0001", "heading", "CHAPTER II: COMPANY RULE", page=2, heading_level=1),
        _blk("p0002-b0002", "body", 'Two scourges."<sup>1</sup> The relief policy followed.<sup>2</sup>', page=2),
        # Chapter III without endnotes (standalone exponent must NOT false-link!)
        _blk("p0003-b0001", "heading", "CHAPTER III: SUMMARY", page=3, heading_level=1),
        _blk("p0003-b0002", "body", "Area was 10<sup>2</sup> square miles.", page=3),
        # Appendix B: Notes to Chapter I & NOTES TO CHAPTER II (including heading target for note 3!)
        _blk("p0004-b0001", "heading", "APPENDIX B: SUPPLEMENTARY NOTES", page=4, heading_level=1),
        _blk("p0004-b0002", "heading", "<sc>Notes to Chapter I</sc>", page=4, heading_level=2),
        _blk("p0004-b0003", "body", "<sup>1</sup> 1770 is chosen as a convenient date.", page=4),
        _blk("p0004-b0004", "body", "<sup>2</sup> Aurangzib's relief in 1660.", page=4),
        _blk(
            "p0004-b0005", "heading", "<sup>3</sup> <sc>Extract from Peter Martin</sc>, 1713.", page=4, heading_level=3
        ),
        _blk("p0004-b0006", "heading", "NOTES TO CHAPTER II", page=4, heading_level=2),
        _blk("p0004-b0007", "body", "<sup>1</sup> Quoted by T. Morrison.", page=4),
        _blk("p0005-b0001", "body", "<sup>2</sup> Vide Scott, vol. ii.", page=5),
    ]
    pages = [{"page_number": p, "status": "ok", "printed_folio": str(p + 9)} for p in range(1, 6)]
    repo = RepoPaths.from_root()
    book = BookConfig(
        book_id="synthetic-d5-endnotes",
        collection="indian-economic-history",
        title="Synthetic Endnotes Book",
        subtitle="",
        authors=["Test Author"],
        publication_year=1914,
        imprint="London, 1914",
        language="en",
        declared_scripts=["Latin"],
        archive_id="",
    )
    ast_doc = build_book_ast(
        book,
        {"book_id": book.book_id, "run_id": "test-run", "page_count": 5, "pages": pages, "blocks": blocks},
        paths=repo,
    )
    assert find_blocks_published_twice(ast_doc) == []
    assert find_content_blocks_missing_from_ast(ast_doc, blocks) == []

    ch1 = next(s for s in ast_doc["sections"] if "EARLY FAMINES" in s["title"])
    ch2 = next(s for s in ast_doc["sections"] if "COMPANY RULE" in s["title"])
    ch3 = next(s for s in ast_doc["sections"] if "SUMMARY" in s["title"])
    app_b = next(s for s in ast_doc["sections"] if "APPENDIX B" in s["title"])
    eid_1_1 = f"{app_b['section_id']}-en-{ch1['section_id']}-1"
    eid_1_3 = f"{app_b['section_id']}-en-{ch1['section_id']}-3"
    eid_2_1 = f"{app_b['section_id']}-en-{ch2['section_id']}-1"
    eid_2_2 = f"{app_b['section_id']}-en-{ch2['section_id']}-2"

    ch1_p = next(n for n in ch1["nodes"] if n["kind"] == "paragraph")
    assert f"[[NOTE:{ch1['section_id']}-fn-001:1:a]]" in ch1_p["tagged_text"]
    assert f"<sup>[[ENDNOTE:{app_b['slug']}:{eid_1_1}:1:1]]</sup>" in ch1_p["tagged_text"]
    assert f"<sup>[[ENDNOTE:{app_b['slug']}:{eid_1_3}:1:3]]</sup>" in ch1_p["tagged_text"]

    ch2_p = next(n for n in ch2["nodes"] if n["kind"] == "paragraph")
    assert f"<sup>[[ENDNOTE:{app_b['slug']}:{eid_2_1}:1:1]]</sup>" in ch2_p["tagged_text"]
    assert f"<sup>[[ENDNOTE:{app_b['slug']}:{eid_2_2}:1:2]]</sup>" in ch2_p["tagged_text"]

    # Chapter III exponent untouched
    ch3_p = next(n for n in ch3["nodes"] if n["kind"] == "paragraph")
    assert "[[ENDNOTE:" not in ch3_p["tagged_text"]

    # All 5 target nodes stamped in Appendix B (including the heading target for Ch I note 3!)
    en_targets = [n for n in app_b["nodes"] if n.get("endnote_id")]
    assert len(en_targets) == 5
    assert any(n["kind"] == "heading" and n["endnote_id"] == eid_1_3 for n in en_targets)

    # Bare body callouts drop to 0 in Ch I & Ch II!
    ch12_bare = [h for h in find_bare_body_callouts(ast_doc) if h[0] in {1, 2}]
    assert ch12_bare == []

    # Render ALL formats and validate end-to-end!
    ed_root = tmp_path / "edition"
    ed_root.mkdir(parents=True, exist_ok=True)
    (ed_root / "book_ast.json").write_text(json.dumps(ast_doc), encoding="utf-8")
    (ed_root / "EDITORIAL_NOTE.md").write_text("# Note\n", encoding="utf-8")
    reading_doc = build_reading_edition(ast_doc)
    render_web_edition(ast_doc, ed_root / "web", has_pdf=True, has_epub=True, has_tei=True)
    render_hugo_edition(ast_doc, ed_root / "web" / "hugo")
    op_p = ed_root / "html" / "synthetic-d5-endnotes.html"
    render_onepage_html(reading_doc, op_p)
    ep_p = ed_root / "epub" / "synthetic-d5-endnotes.epub"
    render_epub3(reading_doc, ep_p)
    typ = render_typst_pdf(reading_doc, ed_root / "print")
    tei_p = ed_root / "tei" / "synthetic-d5-endnotes.tei.xml"
    render_tei_xml(ast_doc, tei_p)
    md_p = ed_root / "markdown" / "synthetic-d5-endnotes.md"
    render_scholarly_markdown(ast_doc, md_p)

    assert validate_tei_relaxng([tei_p])["ok"]
    assert validate_epubcheck_batch([ep_p])["ok"]
    val = validate_compiled_edition(ed_root)
    assert val["ok"], val["errors"]

    # Check bidirectional links in Web, Hugo, One-Page, EPUB, Typst, TEI, Markdown
    web_ch1 = (ed_root / "web" / "chapters" / f"{ch1['slug']}.html").read_text(encoding="utf-8")
    web_app = (ed_root / "web" / "chapters" / f"{app_b['slug']}.html").read_text(encoding="utf-8")
    assert f'href="{app_b["slug"]}.html#{eid_1_3}"' in web_ch1
    assert f'id="{eid_1_3}"' in web_app
    assert f'href="{ch1["slug"]}.html#ref-{eid_1_3}-1"' in web_app

    hugo_ch1 = (ed_root / "web" / "hugo" / "chapters" / f"{ch1['slug']}.md").read_text(encoding="utf-8")
    assert f"/books/synthetic-d5-endnotes/chapters/{app_b['slug']}/#{eid_1_1}" in hugo_ch1

    with zipfile.ZipFile(ep_p, "r") as zf:
        ep_ch1 = zf.read(f"EPUB/text/{ch1['slug']}.xhtml").decode("utf-8")
        ep_app = zf.read(f"EPUB/text/{app_b['slug']}.xhtml").decode("utf-8")
    assert f'href="{app_b["slug"]}.xhtml#{eid_1_1}"' in ep_ch1
    assert f'id="{eid_1_1}"' in ep_app

    typ_src = Path(typ["typ_path"]).read_text(encoding="utf-8")
    assert f"#link(<{eid_1_1}>)[1]" in typ_src
    assert f'#en-anchor("{eid_1_1}")' in typ_src
    assert f'#en-anchor("{eid_1_3}")' in typ_src

    tei_txt = tei_p.read_text(encoding="utf-8")
    assert f'target="#{eid_1_3}"' in tei_txt
    assert f'xml:id="{eid_1_3}"' in tei_txt

    md_txt = md_p.read_text(encoding="utf-8")
    assert f"<sup>[1](#{eid_1_1})</sup>" in md_txt
    assert f'<a id="{eid_1_1}"></a>' in md_txt


def test_endnotes_in_table_and_list_items_pass_hugo_link_validation(tmp_path: Path) -> None:
    import shutil
    from collections import Counter

    from akshara.extraction.normalize import normalize_wire_page
    from akshara.validation.compiled_edition_surfaces import check_hugo_surface

    src_root = RepoPaths.from_root().root
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(src_root / sub, tmp_path / sub)
    repo = RepoPaths.from_root(tmp_path)
    cfg = BookConfig(
        book_id="table-list-endnotes",
        title="Table & List Endnotes",
        authors=["Author"],
        publication_year=1910,
        collection="indian-economic-history",
    )
    cfg.save(paths=repo)
    p1, b1 = normalize_wire_page(
        {
            "printed_folio": "1",
            "blocks": [
                {"type": "heading", "heading_level": 1, "bbox": [100, 100, 900, 140], "text": "CHAPTER I"},
                {"type": "table_caption", "bbox": [100, 160, 900, 190], "text": "Table I<sup>1</sup>"},
                {"type": "table_row", "role": "header", "bbox": [100, 200, 900, 230], "cells": [{"text": "Year"}]},
                {
                    "type": "table_row",
                    "role": "body",
                    "bbox": [100, 240, 900, 270],
                    "cells": [{"text": "1890<sup>2</sup>"}],
                },
                {"type": "table_row", "role": "body", "bbox": [100, 280, 900, 310], "cells": [{"text": "1891"}]},
                {"type": "list_item", "bbox": [100, 330, 900, 370], "text": "1. Summary item<sup>3</sup>"},
            ],
        },
        page_number=1,
        page_count=2,
        source_page_sha256="1" * 64,
        provenance={"model": "mock-v1", "provider": "mock"},
    )
    p2, b2 = normalize_wire_page(
        {
            "printed_folio": "2",
            "blocks": [
                {"type": "heading", "heading_level": 1, "bbox": [100, 100, 900, 140], "text": "APPENDIX NOTES"},
                {"type": "heading", "heading_level": 2, "bbox": [100, 150, 900, 180], "text": "Notes to Chapter I"},
                {"type": "body", "bbox": [100, 200, 900, 240], "text": "<sup>1</sup> Caption endnote."},
                {"type": "body", "bbox": [100, 250, 900, 290], "text": "<sup>2</sup> Cell endnote."},
                {"type": "body", "bbox": [100, 300, 900, 340], "text": "<sup>3</sup> List item endnote."},
            ],
        },
        page_number=2,
        page_count=2,
        source_page_sha256="2" * 64,
        provenance={"model": "mock-v1", "provider": "mock"},
    )
    env = {
        "version": "block-ir-v2",
        "book_id": "table-list-endnotes",
        "run_id": "r1",
        "page_count": 2,
        "source_pdf_sha256": "c" * 64,
        "pages": [p1, p2],
        "blocks": b1 + b2,
    }
    ast_doc = build_book_ast(cfg, env, paths=repo)
    ed_root = tmp_path / "edition"
    reading_doc = build_reading_edition(ast_doc)
    render_hugo_edition(reading_doc, ed_root / "web" / "hugo", edition_date="2026-12-01")

    errors: list[dict[str, Any]] = []
    check_hugo_surface(ed_root, Counter(), errors)
    assert errors == []
    ch1_slug = ast_doc["sections"][0]["slug"]
    notes_slug = ast_doc["sections"][1]["slug"]
    ch1_md = (ed_root / "web" / "hugo" / "chapters" / f"{ch1_slug}.md").read_text(encoding="utf-8")
    for n in (1, 2, 3):
        assert f"/books/table-list-endnotes/chapters/{notes_slug}/#sec-02-en-sec-01-{n}" in ch1_md

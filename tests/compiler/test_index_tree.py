"""Unit and 8-format render-parity tests for hierarchical index trees (D3)."""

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
    find_blocks_published_twice,
    find_content_blocks_missing_from_ast,
)
from akshara.validation.compiled_edition import (
    count_fragmented_index_blocks,
    validate_compiled_edition,
    validate_tei_relaxng,
)


def _blk(
    bid: str,
    btype: str,
    text: str,
    *,
    page: int,
    bbox: list[int] | None = None,
    heading_level: int | None = None,
) -> dict[str, Any]:
    d: dict[str, Any] = {
        "block_id": bid,
        "page_number": page,
        "type": btype,
        "bbox": bbox or [60, 120, 480, 180],
        "tagged_text": text,
        "plain_text": text.replace("<i>", "").replace("</i>", "").replace("<b>", "").replace("</b>", ""),
    }
    if heading_level is not None:
        d["heading_level"] = heading_level
    return d


def test_hierarchical_index_tree_dash_ditto_and_all_renderers(tmp_path: Path) -> None:
    blocks = [
        _blk("p0001-b0001", "heading", "CHAPTER I. INDIA", page=1, heading_level=1),
        _blk("p0001-b0002", "body", "Alexander reached the Vipâs and studied Vedic religion.", page=1),
        _blk("p0002-b0001", "body", "Sanchi reliefs and shipping evidences are ancient.", page=2),
        # Index spanning pages 3 and 4
        _blk("p0003-b0001", "heading", "INDEX", page=3, heading_level=1),
        _blk(
            "p0003-b0002",
            "index_entry",
            "Alexander, 10.\n— Indian river names, at the time\nof, 11.\n— army of, turned back on the\nVipâs, 10.",
            page=3,
        ),
        _blk(
            "p0003-b0003",
            "index_entry",
            "Sanskrit, 10.\n— grammar, importance of, 10.\n— — rules of euphony, 11.",
            page=3,
        ),
        _blk("p0003-b0005", "index_entry", "Shipping, Indian, 10.", page=3),
        _blk("p0003-b0006", "index_entry", "„ foreign evidences of, 11.", page=3),
        # Page turn inside ditto run: #page-4 must stay preserved, and double-ditto stays level-1 sibling!
        _blk("p0004-b0001", "index_entry", "„ „ early proofs, 11.", page=4),
        # Flat wrapped entry remains untouched without subentries
        _blk("p0004-b0002", "index_entry", "Vipâs river, 10,\n11.", page=4),
    ]
    pages = [
        {"page_number": 1, "status": "ok", "printed_folio": "10"},
        {"page_number": 2, "status": "ok", "printed_folio": "11"},
        {"page_number": 3, "status": "ok", "printed_folio": "12"},
        {"page_number": 4, "status": "ok", "printed_folio": "13"},
    ]
    repo = RepoPaths.from_root()
    book = BookConfig(
        book_id="synthetic-d3-index",
        collection="indian-economic-history",
        title="Synthetic Hierarchical Index",
        subtitle="",
        authors=["Test Author"],
        publication_year=1883,
        imprint="London, 1883",
        language="en",
        declared_scripts=["Latin"],
        archive_id="",
    )
    ast_doc = build_book_ast(
        book,
        {"book_id": book.book_id, "run_id": "test-run", "page_count": 4, "pages": pages, "blocks": blocks},
        paths=repo,
    )
    assert find_blocks_published_twice(ast_doc) == []
    assert find_content_blocks_missing_from_ast(ast_doc, blocks) == []

    idx_sec = ast_doc["sections"][-1]
    assert idx_sec["kind"] == "index"
    entries = [n for n in idx_sec["nodes"] if n["kind"] == "index_entry"]
    assert len(entries) == 4  # Alexander, Sanskrit, Shipping (with 2 ditto siblings), Vipâs

    # 1. Alexander: 1-level dash subentries with wrapped continuation lines rejoined
    alex = entries[0]
    assert alex["plain_text"] == "Alexander, 10."
    assert len(alex["subentries"]) == 2
    assert alex["subentries"][0]["level"] == 1
    assert alex["subentries"][0]["plain_text"] == "— Indian river names, at the time of, 11."
    assert alex["subentries"][1]["plain_text"] == "— army of, turned back on the Vipâs, 10."

    # 2. Sanskrit: 2-level nested dash tree (level 1 -> level 2)
    sansk = entries[1]
    assert len(sansk["subentries"]) == 1
    assert sansk["subentries"][0]["level"] == 1
    assert sansk["subentries"][0]["subentries"][0]["level"] == 2
    assert "rules of euphony" in sansk["subentries"][0]["subentries"][0]["plain_text"]

    # 3. Shipping: cross-page ditto marks are BOTH level-1 siblings under Shipping with inline FOLIO preserved
    ship = entries[2]
    assert len(ship["subentries"]) == 2
    assert ship["subentries"][0]["level"] == 1
    assert ship["subentries"][0]["block_id"] == "p0003-b0006"
    assert ship["subentries"][1]["level"] == 1
    assert ship["subentries"][1]["block_id"] == "p0004-b0001"
    assert "[[FOLIO:4:13]]" in ship["subentries"][1]["tagged_text"]

    # 4. Flat entry untouched
    vipas = entries[3]
    assert "subentries" not in vipas
    assert "\n" in vipas["tagged_text"]

    # Render ALL formats and validate parity, links, fragmentation, TEI RelaxNG, EPUB, Typst!
    ed_root = tmp_path / "edition"
    ed_root.mkdir(parents=True, exist_ok=True)
    (ed_root / "book_ast.json").write_text(json.dumps(ast_doc), encoding="utf-8")
    (ed_root / "EDITORIAL_NOTE.md").write_text("# Note\n", encoding="utf-8")
    reading_doc = build_reading_edition(ast_doc)
    render_web_edition(ast_doc, ed_root / "web", has_pdf=True, has_epub=True, has_tei=True)
    render_hugo_edition(ast_doc, ed_root / "web" / "hugo")
    op_p = ed_root / "html" / "synthetic-d3-index.html"
    render_onepage_html(reading_doc, op_p)
    ep_p = ed_root / "epub" / "synthetic-d3-index.epub"
    render_epub3(reading_doc, ep_p)
    typ = render_typst_pdf(reading_doc, ed_root / "print")
    tei_p = ed_root / "tei" / "synthetic-d3-index.tei.xml"
    render_tei_xml(ast_doc, tei_p)
    md_p = ed_root / "markdown" / "synthetic-d3-index.md"
    render_scholarly_markdown(ast_doc, md_p)

    # TEI RelaxNG + compiled edition validator + 0 fragmented index blocks
    assert validate_tei_relaxng([tei_p])["ok"]
    val = validate_compiled_edition(ed_root)
    assert val["ok"], val["errors"]
    assert count_fragmented_index_blocks(ed_root) == 0

    # Web + Hugo nested lists + preserved #page-N links
    web_idx = (ed_root / "web" / "chapters" / f"{idx_sec['slug']}.html").read_text(encoding="utf-8")
    assert '<ul class="index-sub">' in web_idx
    assert '#page-1">10</a>' in web_idx and '#page-2">11</a>' in web_idx
    assert 'id="page-4"' in web_idx
    hugo_idx = (ed_root / "web" / "hugo" / "chapters" / f"{idx_sec['slug']}.md").read_text(encoding="utf-8")
    assert '<ul class="index-sub">' in hugo_idx

    # One-Page + EPUB nested sub-lists + preserved #page-N links
    op_txt = op_p.read_text(encoding="utf-8")
    assert '<ul class="index-sub">' in op_txt
    assert 'href="#page-1">10</a>' in op_txt and 'href="#page-2">11</a>' in op_txt
    with zipfile.ZipFile(ep_p, "r") as zf:
        ep_idx = zf.read(f"EPUB/text/{idx_sec['slug']}.xhtml").decode("utf-8")
    assert '<ul class="index-sub">' in ep_idx
    assert '#page-1">10</a>' in ep_idx and '#page-2">11</a>' in ep_idx

    # Typst nested #index-sub + unbroken #book-index + #link(<page-N>)
    typ_src = Path(typ["typ_path"]).read_text(encoding="utf-8")
    assert "#index-sub(1)[" in typ_src and "#index-sub(2)[" in typ_src
    assert "#link(<page-1>)[10]" in typ_src and "#link(<page-2>)[11]" in typ_src

    # TEI nested <list type="index">
    tei_txt = tei_p.read_text(encoding="utf-8")
    assert tei_txt.count('<list type="index">') >= 4

    # Markdown nested indentation
    md_txt = md_p.read_text(encoding="utf-8")
    assert "\n  - — Indian river names, at the time of, 11." in md_txt
    assert "\n    - — — rules of euphony, 11." in md_txt


def test_wrapped_hanging_indent_index_entries_stay_flat_and_double_dittos_stay_siblings() -> None:
    """B1 + NB3 regression: wrapped single entries never split into subentries; `„ „` stays level-1 sibling."""
    from akshara.compiler.index_tree import structure_section_index_tree

    nodes = [
        # Page-number wrap (guide-to-india-office-records-1919 p. 145)
        {
            "kind": "index_entry",
            "block_id": "b1",
            "tagged_text": (
                "Financial consultations, Bengal,\n"
                "  54, 55, 57, 59; India, 64; N.W.\n"
                "  Provinces, 68, 69; Madras, 78;\n"
                "  Bombay, 87."
            ),
            "plain_text": (
                "Financial consultations, Bengal,\n"
                "  54, 55, 57, 59; India, 64; N.W.\n"
                "  Provinces, 68, 69; Madras, 78;\n"
                "  Bombay, 87."
            ),
        },
        # Function-word wrap (english-factories-india-1618-1621-vol-01 p. 421)
        {
            "kind": "index_entry",
            "block_id": "b2",
            "tagged_text": (
                "Jamieson, Archibald, account of voyage to\n"
                "  Surat, 203; narrative of the fights off\n"
                "  Jask, 226; and of the voyage to Arabia, 285."
            ),
            "plain_text": (
                "Jamieson, Archibald, account of voyage to\n"
                "  Surat, 203; narrative of the fights off\n"
                "  Jask, 226; and of the voyage to Arabia, 285."
            ),
        },
        # Colon + semicolon continuation wrap (imperial-gazetteer-of-india-vol-04 p. 568)
        {
            "kind": "index_entry",
            "block_id": "b3",
            "tagged_text": (
                "Carnatic, the: the War of Succession in,\n"
                "  71-74; rivalry between French and\n"
                "  English, 71, 72; brought under direct\n"
                "  British administration (1801), 73."
            ),
            "plain_text": (
                "Carnatic, the: the War of Succession in,\n"
                "  71-74; rivalry between French and\n"
                "  English, 71, 72; brought under direct\n"
                "  British administration (1801), 73."
            ),
        },
        # Colon headword with run-on semicolon lines
        {
            "kind": "index_entry",
            "block_id": "b4",
            "tagged_text": (
                "Revenue (separate) consultations:\n"
                "  Bengal, 52, 57, 58, 59; law, Bengal, 46; India, 64;\n"
                "  N.W. Provinces, 69; Saugor and\n"
                "  Nerbudda Territories, 65."
            ),
            "plain_text": (
                "Revenue (separate) consultations:\n"
                "  Bengal, 52, 57, 58, 59; law, Bengal, 46; India, 64;\n"
                "  N.W. Provinces, 69; Saugor and\n"
                "  Nerbudda Territories, 65."
            ),
        },
        # Preposition wrap (imperial-gazetteer-of-india-vol-04 p. 568)
        {
            "kind": "index_entry",
            "block_id": "b5",
            "tagged_text": (
                "Chandra Gupta Maurya, grandfather of\n  Asoka, 1; ruler of Northern India from\n  Bihār to Punjab, 1."
            ),
            "plain_text": (
                "Chandra Gupta Maurya, grandfather of\n  Asoka, 1; ruler of Northern India from\n  Bihār to Punjab, 1."
            ),
        },
        # Double ditto siblings (indian-shipping p. 332 / speeches-writings-sarojini-naidu p. 483)
        {
            "kind": "index_entry",
            "block_id": "b6",
            "tagged_text": "Fleet of the Cholas, 175",
            "plain_text": "Fleet of the Cholas, 175",
        },
        {"kind": "index_entry", "block_id": "b7", "tagged_text": "„ of Mahmud, 201", "plain_text": "„ of Mahmud, 201"},
        {
            "kind": "index_entry",
            "block_id": "b8",
            "tagged_text": "„ „ Portuguese, 201",
            "plain_text": "„ „ Portuguese, 201",
        },
    ]
    out = structure_section_index_tree(nodes)
    assert len(out) == 6
    for flat in out[:5]:
        assert "subentries" not in flat, f"Wrapped hanging-indent entry falsely nested: {flat}"
    fleet = out[5]
    assert len(fleet["subentries"]) == 2
    assert [s["level"] for s in fleet["subentries"]] == [1, 1]
    assert [s["plain_text"] for s in fleet["subentries"]] == ["„ of Mahmud, 201", "„ „ Portuguese, 201"]
    assert all("subentries" not in s for s in fleet["subentries"])


def test_ditto_entry_with_three_sublevels_stays_within_closed_book_ast_schema(tmp_path: Path) -> None:
    import shutil

    src_root = RepoPaths.from_root().root
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(src_root / sub, tmp_path / sub)
    repo = RepoPaths.from_root(tmp_path)
    cfg = BookConfig(
        book_id="ditto-sublevels",
        title="Ditto Sublevels",
        authors=["Author"],
        publication_year=1900,
        collection="general-heritage",
    )
    cfg.save(paths=repo)
    envelope = {
        "version": "block-ir-v2",
        "book_id": "ditto-sublevels",
        "run_id": "r1",
        "page_count": 1,
        "source_pdf_sha256": "a" * 64,
        "pages": [{"page_number": 1, "status": "extracted", "printed_folio": "1", "source_page_sha256": "1" * 64}],
        "blocks": [
            _blk("p0001-b0001", "heading", "INDEX", page=1, bbox=[100, 100, 900, 140], heading_level=1),
            _blk("p0001-b0002", "index_entry", "Revenue, 10", page=1, bbox=[100, 160, 900, 190]),
            _blk("p0001-b0003", "index_entry", "„ Bengal, 20", page=1, bbox=[120, 200, 900, 230]),
            _blk("p0001-b0004", "index_entry", "— L1 sub, 21", page=1, bbox=[140, 240, 900, 270]),
            _blk("p0001-b0005", "index_entry", "— — L2 sub, 22", page=1, bbox=[160, 280, 900, 310]),
            _blk("p0001-b0006", "index_entry", "— — — L3 sub, 23", page=1, bbox=[180, 320, 900, 350]),
        ],
    }
    ast_doc = build_book_ast(cfg, envelope, paths=repo)
    idx_node = next(n for n in ast_doc["sections"][0]["nodes"] if n["kind"] == "index_entry")
    bengal = idx_node["subentries"][0]
    assert bengal["level"] == 1
    l1 = bengal["subentries"][0]
    l2 = l1["subentries"][0]
    l3 = l2["subentries"][0]
    assert (l1["level"], l2["level"], l3["level"]) == (2, 3, 3)

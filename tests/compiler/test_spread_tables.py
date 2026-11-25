"""Unit and render-parity tests for unified 2-page and multi-panel horizontal spread tables (D2)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from akshara.compiler.book_ast import build_book_ast
from akshara.compiler.reading_edition import build_reading_edition
from akshara.compiler.render_datasets import export_table_datasets
from akshara.compiler.render_epub import render_epub3
from akshara.compiler.render_onepage import render_onepage_html
from akshara.compiler.render_print_and_data import render_scholarly_markdown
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
    inspect_print_pdf_overlaps,
    validate_compiled_edition,
    validate_tei_relaxng,
)


def _blk(
    bid: str,
    btype: str,
    text: str,
    *,
    page: int,
    bbox: list[int],
    note_label: str | None = None,
    table_role: str | None = None,
    cells: list[dict[str, Any]] | None = None,
    heading_level: int | None = None,
) -> dict[str, Any]:
    d: dict[str, Any] = {
        "block_id": bid,
        "page_number": page,
        "type": btype,
        "bbox": bbox,
        "tagged_text": text,
        "plain_text": text.replace("<sup>", "").replace("</sup>", "").replace("<i>", "").replace("</i>", ""),
    }
    if note_label is not None:
        d["note_label"] = note_label
    if table_role is not None:
        d["table_role"] = table_role
    if cells is not None:
        d["cells"] = cells
    if heading_level is not None:
        d["heading_level"] = heading_level
    return d


def _row(bid: str, page: int, y0: int, role: str, vals: list[str], *, bbox: list[int] | None = None) -> dict[str, Any]:
    cells = [
        {"text": v, "plain_text": v.replace("<sup>", "").replace("</sup>", ""), "colspan": 1, "rowspan": 1}
        for v in vals
    ]
    return _blk(
        bid,
        "table_row",
        " | ".join(vals),
        page=page,
        bbox=bbox or [50, y0, 980, y0 + 20],
        table_role=role,
        cells=cells,
    )


def _build(blocks: list[dict[str, Any]], pages: list[dict[str, Any]]) -> dict[str, Any]:
    repo = RepoPaths.from_root()
    book = BookConfig(
        book_id="synthetic-d2-test",
        collection="indian-economic-history",
        title="Synthetic Spread Tables",
        subtitle="",
        authors=["Test Author"],
        publication_year=1868,
        imprint="Bombay, 1868",
        language="en",
        declared_scripts=["Latin"],
        archive_id="",
    )
    return build_book_ast(
        book,
        {"book_id": book.book_id, "run_id": "test-run", "page_count": len(pages), "pages": pages, "blocks": blocks},
        paths=repo,
    )


def test_facing_spread_col1_stub_rejoins_gutter_headings_and_subheaders(tmp_path: Path) -> None:
    blocks = [
        _blk("p0001-b0001", "heading", "APPE", page=1, bbox=[928, 128, 1000, 146], heading_level=1),
        _blk("p0001-b0002", "heading", "<i>SUMMARY OF</i>", page=1, bbox=[750, 162, 1000, 180], heading_level=2),
        _blk("p0001-b0003", "heading", "TURKO-IRA", page=1, bbox=[858, 193, 1000, 207], heading_level=2),
        _blk(
            "p0001-b0004",
            "table_caption",
            "WESTERN PUNJAB, NORTH-WESTERN FRONTIER PR",
            page=1,
            bbox=[370, 222, 1000, 236],
        ),
        _row("p0001-b0005", 1, 250, "header", ["No.", "Tribe", "Avg", "PR TI"], bbox=[74, 250, 1000, 280]),
        _row("p0001-b0006", 1, 290, "subheader", ["", "", "", "WESTERN PUN"], bbox=[74, 290, 1000, 310]),
        _row("p0001-b0007", 1, 320, "data", ["7", "Nagar", "190.7", "75.4"]),
        _row("p0001-b0008", 1, 340, "data", ["80", "Pathan", "185.2", "76.5"]),
        _row("p0001-b0009", 1, 360, "data", ["6", "Kafir", "194.6", "76.9"]),
        _row("p0001-b0010", 1, 380, "data", ["9", "Hunza", "192.8", "78.8"]),
        # Recto facing page
        _blk("p0002-b0001", "running_header", "NDIX III", page=2, bbox=[0, 110, 128, 128]),
        _blk("p0002-b0002", "heading", "<i>MEASUREMENTS.</i>", page=2, bbox=[0, 145, 313, 163], heading_level=2),
        _blk("p0002-b0003", "heading", "NIAN TYPE.", page=2, bbox=[0, 178, 157, 192], heading_level=2),
        _blk(
            "p0002-b0004",
            "table_caption",
            "OVINCE AND BALUCHISTAN.",
            page=2,
            bbox=[0, 205, 500, 220],
        ),
        _row("p0002-b0005", 2, 250, "header", ["OPORTIONS", "Max", "Min"], bbox=[0, 250, 955, 280]),
        _row("p0002-b0006", 2, 290, "subheader", ["JAB & N.-W. F. PROVINCE."], bbox=[0, 290, 286, 310]),
        _row("p0002-b0007", 2, 320, "data", ["79", "72", "58.4"]),
        _row("p0002-b0008", 2, 340, "data", ["87", "69", "50.0"]),
        _row("p0002-b0009", 2, 355, "subheader", ["ALUCHISTAN."], bbox=[0, 355, 128, 370]),
        _row("p0002-b0010", 2, 360, "data", ["82", "73", "54.1"]),
        _row("p0002-b0011", 2, 380, "data", ["84", "76", "53.2"]),
    ]
    pages = [
        {"page_number": 1, "status": "ok", "printed_folio": "394"},
        {"page_number": 2, "status": "ok", "printed_folio": "395"},
    ]
    ast_doc = _build(blocks, pages)
    sec = ast_doc["sections"][0]
    headings = [n["plain_text"] for n in sec["nodes"] if n["kind"] == "heading"]
    assert "APPENDIX III" in headings
    assert "SUMMARY OF MEASUREMENTS." in headings
    assert "TURKO-IRANIAN TYPE." in headings
    assert not any(h in {"APPE", "TURKO-IRA", "NIAN TYPE.", "MEASUREMENTS."} for h in headings)

    tables = [n for n in sec["nodes"] if n["kind"] == "table"]
    assert len(tables) == 1
    tbl = tables[0]
    assert tbl["column_count"] == 7
    assert tbl["spread_layout"] == {"kind": "horizontal_spread", "panel_pages": [1, 2], "panel_column_widths": [4, 3]}
    assert "WESTERN PUNJAB, NORTH-WESTERN FRONTIER PROVINCE AND BALUCHISTAN." in (tbl.get("caption") or "")
    sub_texts = [r["cells"][0]["plain_text"] for r in tbl["body_rows"] if r["role"] == "subheader"]
    assert "WESTERN PUNJAB & N.-W. F. PROVINCE." in sub_texts
    assert "ALUCHISTAN." in sub_texts
    assert find_blocks_published_twice(ast_doc) == []
    assert find_content_blocks_missing_from_ast(ast_doc, [b for b in blocks if b["type"] != "running_header"]) == []


def test_four_panel_horizontal_foldout_caption_footnotes_and_all_renderers(tmp_path: Path) -> None:
    blocks = [
        _blk("p0001-b0001", "heading", "CHAPTER I. Bhooj", page=1, bbox=[100, 60, 900, 90], heading_level=1),
        _blk(
            "p0001-b0002",
            "table_caption",
            "Statement shewing prices in Bhooj for as many",
            page=1,
            bbox=[147, 148, 843, 179],
        ),
        _row("p0001-b0003", 1, 198, "header", ["", "Article", "Number of Tolas to"]),
        _row("p0001-b0004", 1, 235, "header", ["No.", "Sumvut", "1802", "<sup>*</sup> 1803"]),
        _row("p0001-b0005", 1, 280, "header", ["", "A.D.", "1745", "1746"]),
        _row("p0001-b0006", 1, 320, "data", ["1", "Wheat", "3003", "1741"]),
        _row("p0001-b0007", 1, 345, "data", ["2", "Bajro", "3337", "1298"]),
        _row("p0001-b0008", 1, 370, "data", ["3", "Korud", "3754", "......"]),
        _row("p0001-b0009", 1, 395, "data", ["4", "Mug", "3246", "1092"]),
        _blk(
            "p0001-b0010",
            "footnote",
            "<sup>*</sup> Years of famine.",
            page=1,
            bbox=[140, 735, 600, 750],
            note_label="*",
        ),
        _blk(
            "p0001-b0011",
            "footnote",
            "<sup>†</sup> Wholesale purchases.",
            page=1,
            bbox=[140, 755, 800, 775],
            note_label="†",
        ),
        # Panel 2
        _row("p0002-b0001", 2, 235, "header", ["1829", "1830<sup>*</sup>"]),
        _row("p0002-b0002", 2, 280, "header", ["1772", "1773"]),
        _row("p0002-b0003", 2, 320, "data", ["2669", "2555"]),
        _row("p0002-b0004", 2, 345, "data", ["6673", "3082"]),
        _row("p0002-b0005", 2, 370, "data", ["1001", "3754"]),
        _row("p0002-b0006", 2, 395, "data", ["6006", "2611"]),
        # Panel 3
        _row("p0003-b0001", 3, 235, "header", ["<sup>*</sup> 1869", "1870"]),
        _row("p0003-b0002", 3, 280, "header", ["1812", "1813"]),
        _row("p0003-b0003", 3, 320, "data", ["513", "513"]),
        _row("p0003-b0004", 3, 345, "data", ["702", "790"]),
        _row("p0003-b0005", 3, 370, "data", ["668", "750"]),
        _row("p0003-b0006", 3, 395, "data", ["556", "600"]),
        # Panel 4 with split caption fragment + header suffix + dagger callout
        _blk("p0004-b0001", "body", "-years from Sumvut 1802 as are forthcoming.", page=4, bbox=[152, 142, 853, 172]),
        _blk("p0004-b0002", "table_caption", "a Rupee in Sumvut", page=4, bbox=[158, 203, 297, 216]),
        _row("p0004-b0003", 4, 235, "header", ["<sup>*</sup> 1897", "<sup>†</sup> 1924"]),
        _row("p0004-b0004", 4, 280, "header", ["1840", "1867"]),
        _row("p0004-b0005", 4, 320, "data", ["1430", "775"]),
        _row("p0004-b0006", 4, 345, "data", ["1501", "859"]),
        _row("p0004-b0007", 4, 370, "data", ["1623", "1037"]),
        _row("p0004-b0008", 4, 395, "data", ["1112", "743"]),
    ]
    pages = [{"page_number": p, "status": "ok", "printed_folio": str(p)} for p in range(1, 5)]
    ast_doc = _build(blocks, pages)
    sec = ast_doc["sections"][0]

    assert not [
        n for n in sec["nodes"] if n["kind"] == "paragraph" and "-years from" in str(n.get("tagged_text") or "")
    ]
    tables = [n for n in sec["nodes"] if n["kind"] == "table"]
    assert len(tables) == 1
    tbl = tables[0]
    assert tbl["column_count"] == 10
    assert len(tbl["body_rows"]) == 4
    assert tbl["spread_layout"] == {
        "kind": "horizontal_spread",
        "panel_pages": [1, 2, 3, 4],
        "panel_column_widths": [4, 2, 2, 2],
    }
    assert "Bhooj" in (tbl.get("caption") or "") and "1802" in (tbl.get("caption") or "")
    # Footnote † on p. 1 linked across 4-panel spread to p. 4 header callout
    by_lbl = {fn["label"]: fn for fn in sec["footnotes"]}
    assert not by_lbl["†"]["is_unlinked"]
    assert not by_lbl["*"]["is_unlinked"]
    assert find_blocks_published_twice(ast_doc) == []
    assert find_content_blocks_missing_from_ast(ast_doc, blocks) == []

    # Render all formats and validate!
    ed_root = tmp_path / "edition"
    ed_root.mkdir(parents=True, exist_ok=True)
    (ed_root / "book_ast.json").write_text(json.dumps(ast_doc), encoding="utf-8")
    (ed_root / "EDITORIAL_NOTE.md").write_text("# Note\n", encoding="utf-8")
    reading_doc = build_reading_edition(ast_doc)
    export_table_datasets(ast_doc, ed_root / "datasets")
    render_web_edition(ast_doc, ed_root / "web", has_pdf=True, has_datasets=True, has_epub=True, has_tei=True)
    render_onepage_html(reading_doc, ed_root / "html" / "synthetic-d2-test.html")
    render_epub3(reading_doc, ed_root / "epub" / "synthetic-d2-test.epub")
    typ = render_typst_pdf(reading_doc, ed_root / "print")
    tei_p = ed_root / "tei" / "synthetic-d2-test.tei.xml"
    render_tei_xml(ast_doc, tei_p)
    render_scholarly_markdown(ast_doc, ed_root / "markdown" / "synthetic-d2-test.md")

    assert validate_tei_relaxng([tei_p])["ok"]
    val = validate_compiled_edition(ed_root)
    assert val["ok"], val["errors"]
    assert inspect_print_pdf_overlaps(typ["pdf_path"])["table_overlap_pages"] == 0
    assert 'rend="horizontal-spread"' in tei_p.read_text(encoding="utf-8")
    assert 'data-spread="horizontal"' in (ed_root / "html" / "synthetic-d2-test.html").read_text(encoding="utf-8")


def test_gutter_join_preserves_word_space_on_mixed_case_captions() -> None:
    from akshara.compiler.spread_tables import _join_gutter_text

    lb, rb = [700, 100, 1000, 120], [0, 100, 300, 120]
    assert _join_gutter_text("Pensions", "in India.", lb, rb)[1] == "Pensions in India."
    assert _join_gutter_text("Privilege", "Leave", lb, rb)[1] == "Privilege Leave"
    assert _join_gutter_text("APPE", "NDIX III", lb, rb)[1] == "APPENDIX III"
    assert _join_gutter_text("TURKO-IRA", "NIAN TYPE.", lb, rb)[1] == "TURKO-IRANIAN TYPE."
    assert (
        _join_gutter_text("NORTH-WESTERN FRONTIER PR", "OVINCE AND BALUCHISTAN.", lb, rb)[1]
        == "NORTH-WESTERN FRONTIER PROVINCE AND BALUCHISTAN."
    )
    assert _join_gutter_text("SUMMARY OF", "MEASUREMENTS.", lb, rb)[1] == "SUMMARY OF MEASUREMENTS."

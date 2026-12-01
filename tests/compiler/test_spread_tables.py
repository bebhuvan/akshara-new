"""Unit and render-parity tests for unified 2-page and multi-panel horizontal spread tables (D2)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from akshara.compiler.book_ast import build_book_ast
from akshara.compiler.reading_edition import build_reading_edition
from akshara.compiler.render_datasets import export_table_datasets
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
    render_hugo_edition(ast_doc, ed_root / "web" / "hugo")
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


def test_spread_b2_subheader_in_header_band_and_nb2_adjacent_rs_unit_cells() -> None:
    """B2 + NB2 regression: sandwiched `subheader` stays in header band; adjacent `Rs` | `Rs.` never merge."""
    from akshara.validation.assembly_integrity import find_table_header_grid_overflows

    def _c(txt: str, cs: int = 1, rs: int = 1) -> dict[str, Any]:
        return {"text": txt, "plain_text": txt, "colspan": cs, "rowspan": rs}

    blocks = [
        _blk("p0001-b0001", "heading", "APPENDIX", page=1, bbox=[696, 94, 870, 110], heading_level=1),
        _blk(
            "p0001-b0002",
            "table_row",
            " | A. D. 1763. | A. D. 1765.",
            page=1,
            bbox=[100, 210, 868, 238],
            table_role="header",
            cells=[_c(""), _c("A. D. 1763.", 3), _c("A. D. 1765.", 3)],
        ),
        _blk(
            "p0001-b0003",
            "table_row",
            " | Prices of Grain, &c., per rupee to",
            page=1,
            bbox=[100, 248, 867, 261],
            table_role="header",
            cells=[_c(""), _c("Prices of Grain, &c., per rupee to", 6)],
        ),
        _blk(
            "p0001-b0004",
            "table_row",
            "NAMES OF DISTRICTS. | Rice 18 | Rice 10",
            page=1,
            bbox=[100, 281, 857, 415],
            table_role="header",
            cells=[_c("NAMES OF DISTRICTS."), _c("Rice 18", 3), _c("Rice 10", 3)],
        ),
        _row("p0001-b0005", 1, 433, "header", ["", "Rev.", "Rem.", "Pct.", "Rev.", "Rem.", "Pct."]),
        _row("p0001-b0006", 1, 508, "header", ["", "Rs.", "Rs.", "Rs", "Rs.", "Rs.", "Rs"]),
        _row("p0001-b0007", 1, 540, "data", ["I. Prant Poona", "100", "20", "20", "120", "30", "25"]),
        _row("p0001-b0008", 1, 560, "data", ["II. Junnar", "200", "40", "20", "220", "50", "22"]),
        _row("p0001-b0009", 1, 580, "data", ["III. Indapur", "300", "60", "20", "320", "70", "21"]),
        _row("p0001-b0010", 1, 600, "data", ["IV. Supa", "400", "80", "20", "420", "90", "21"]),
        # Panel 2: row 2 tagged `subheader` with 1 cell (colspan=9) followed by 3 `header` rows
        _blk(
            "p0002-b0001",
            "table_row",
            "A. D. 1770. | A. D. 1772. | A. D. 1773.",
            page=2,
            bbox=[200, 184, 770, 224],
            table_role="header",
            cells=[_c("A. D. 1770.", 3), _c("A. D. 1772.", 3), _c("A. D. 1773.", 3)],
        ),
        _blk(
            "p0002-b0002",
            "table_row",
            "the extent that the records furnish evidence.",
            page=2,
            bbox=[200, 230, 545, 248],
            table_role="subheader",
            cells=[_c("the extent that the records furnish evidence.", 9)],
        ),
        _blk(
            "p0002-b0003",
            "table_row",
            "Rice 10 | Rice 17 | Rice 11",
            page=2,
            bbox=[200, 243, 769, 410],
            table_role="header",
            cells=[_c("Rice 10", 3), _c("Rice 17", 3), _c("Rice 11", 3)],
        ),
        _row("p0002-b0004", 2, 412, "header", ["Rev.", "Rem.", "Pct.", "Rev.", "Rem.", "Pct.", "Rev.", "Rem.", "Pct."]),
        _row("p0002-b0005", 2, 483, "header", ["Rs.", "Rs.", "Rs.", "Rs.", "Rs.", "Rs.", "Rs.", "Rs.", "Rs."]),
        _row("p0002-b0006", 2, 540, "data", ["50", "10", "20", "60", "12", "20", "70", "14", "20"]),
        _row("p0002-b0007", 2, 560, "data", ["55", "11", "20", "65", "13", "20", "75", "15", "20"]),
        _row("p0002-b0008", 2, 580, "data", ["60", "12", "20", "70", "14", "20", "80", "16", "20"]),
        _row("p0002-b0009", 2, 600, "data", ["65", "13", "20", "75", "15", "20", "85", "17", "20"]),
    ]
    pages = [
        {"page_number": 1, "status": "ok", "printed_folio": "xvi"},
        {"page_number": 2, "status": "ok", "printed_folio": "xvii"},
    ]
    ast_doc = _build(blocks, pages)
    assert find_table_header_grid_overflows(ast_doc) == []
    tbl = next(n for n in ast_doc["sections"][0]["nodes"] if n["kind"] == "table")
    assert tbl["column_count"] == 16
    assert len(tbl["header_rows"]) == 5
    h0 = [(c["plain_text"], c["colspan"]) for c in tbl["header_rows"][0]["cells"]]
    assert h0 == [
        ("", 1),
        ("A. D. 1763.", 3),
        ("A. D. 1765.", 3),
        ("A. D. 1770.", 3),
        ("A. D. 1772.", 3),
        ("A. D. 1773.", 3),
    ]
    h1 = [(c["plain_text"], c["colspan"]) for c in tbl["header_rows"][1]["cells"]]
    assert h1 == [
        ("", 1),
        ("Prices of Grain, &c., per rupee to", 6),
        ("the extent that the records furnish evidence.", 9),
    ]
    # All 15 Rs/Rs. cells preserved separately (col 6 `Rs` never merges with col 7 `Rs.`)
    h4_rs = [c["plain_text"] for c in tbl["header_rows"][4]["cells"][1:]]
    assert len(h4_rs) == 15 and all(c["colspan"] == 1 for c in tbl["header_rows"][4]["cells"][1:])
    assert tbl["body_rows"][0]["role"] == "data"
    assert tbl["body_rows"][0]["cells"][0]["plain_text"] == "I. Prant Poona"


def test_spread_b3_rowspan_header_occupancy_and_gutter_diplomatic_joins() -> None:
    """B3(a) + B3(b) regression: multi-row rowspan headers never overflow; gutter straddles & lacunae handled cleanly."""
    from akshara.compiler.spread_gutter import join_gutter_text, merge_gutter_header_cells
    from akshara.validation.assembly_integrity import find_table_header_grid_overflows

    def _c(txt: str, cs: int = 1, rs: int = 1) -> dict[str, Any]:
        return {"text": txt, "plain_text": txt, "colspan": cs, "rowspan": rs}

    # B3(a): 11-col panel 0 with 4 rowspan=3 stub cols + 19-col panel 1 with rowspan=2 STATURE -> exact 30 cols on all 3 rows
    blocks = [
        _blk("p0001-b0001", "heading", "APPENDIX III", page=1, bbox=[100, 100, 400, 120], heading_level=1),
        _blk(
            "p0001-b0002",
            "body",
            " ".join(
                [
                    "appendix",
                    "measurements",
                    "turko",
                    "iranian",
                    "aryan",
                    "scytho",
                    "dravidian",
                    "aryo",
                    "mongolo",
                    "mongoloid",
                    "province",
                    "ceylon",
                    "proportions",
                    "head",
                    "cephalic",
                    "index",
                    "summary",
                    "bengal",
                    "orissa",
                    "order",
                ]
                + [f"alpha{chr(97 + (i // 26))}{chr(97 + (i % 26))}" for i in range(45)]
            ),
            page=1,
            bbox=[100, 140, 800, 180],
        ),
        # Spread on pages 2-3: repeated running header APP | NDIX III should be dropped; p. 2 heading + p. 3 table_caption promoted
        _blk("p0002-b0001", "folio", "396", page=2, bbox=[64, 170, 105, 185]),
        _blk("p0002-b0002", "heading", "APP", page=2, bbox=[938, 170, 1000, 184], heading_level=2),
        _blk("p0002-b0003", "heading", "<i>SUMMARY OF M</i>", page=2, bbox=[724, 214, 1000, 229], heading_level=2),
        _blk("p0002-b0004", "heading", "INDO-ARY", page=2, bbox=[871, 249, 1000, 260], heading_level=2),
        _blk("p0002-b0005", "heading", "BENGAL AND ORISSA", page=2, bbox=[749, 277, 1000, 289], heading_level=2),
        _blk(
            "p0002-b0006",
            "table_row",
            "H0",
            page=2,
            bbox=[74, 300, 1000, 344],
            table_role="header",
            cells=[
                _c("No.", 1, 3),
                _c("Tribe", 1, 3),
                _c("Lang", 1, 3),
                _c("Loc", 1, 3),
                _c("DIMENSIONS OF HEAD.", 6, 1),
                _c("PRO\nTION\nHE", 1, 1),
            ],
        ),
        _blk(
            "p0002-b0007",
            "table_row",
            "H1",
            page=2,
            bbox=[623, 344, 1000, 385],
            table_role="header",
            cells=[_c("Length", 3, 1), _c("Breadth", 3, 1), _c("C\nI", 1, 1)],
        ),
        _row("p0002-b0008", 2, 385, "header", ["Avg", "Max", "Min", "Avg", "Max", "Min", "Avg"]),
        *[
            _row(
                f"p0002-b00{10 + i}",
                2,
                420 + i * 20,
                "data",
                [str(i + 1), f"Tribe{i}", "Hindi", "West", "180", "190", "170", "140", "150", "130", "77"],
            )
            for i in range(4)
        ],
        # Recto page 3
        _blk("p0003-b0001", "running_header", "NDIX III", page=3, bbox=[0, 155, 118, 173]),
        _blk("p0003-b0002", "heading", "<i>MEASUREMENTS.</i>", page=3, bbox=[0, 198, 294, 217], heading_level=2),
        _blk("p0003-b0003", "heading", "YAN TYPE.", page=3, bbox=[0, 232, 130, 248], heading_level=2),
        _blk("p0003-b0004", "table_caption", "(In order of Cephalic Index.)", page=3, bbox=[0, 261, 310, 276]),
        _blk(
            "p0003-b0005",
            "table_row",
            "RH0",
            page=3,
            bbox=[0, 292, 954, 330],
            table_role="header",
            cells=[
                _c("OPOR-\nNS OF\nEAD.", 2, 1),
                _c("DIMENSIONS OF NOSE.", 6, 1),
                _c("PROPORTIONS OF NOSE.", 3, 1),
                _c("STATURE.", 3, 2),
                _c("PROMINENCE.", 5, 1),
            ],
        ),
        _blk(
            "p0003-b0006",
            "table_row",
            "RH1",
            page=3,
            bbox=[0, 330, 954, 372],
            table_role="header",
            cells=[
                _c("PHALIC\nIDEX.", 2, 1),
                _c("HEIGHT.", 3, 1),
                _c("BREADTH.", 3, 1),
                _c("NASAL.", 3, 1),
                _c("AVG DIM.", 2, 1),
                _c("ORBITO.", 3, 1),
            ],
        ),
        _row(
            "p0003-b0007",
            3,
            372,
            "header",
            [
                "Max",
                "Min",
                "Avg",
                "Max",
                "Min",
                "Avg",
                "Max",
                "Min",
                "Avg",
                "Max",
                "Min",
                "Avg",
                "Max",
                "Min",
                "Ext",
                "Bi",
                "Avg",
                "Max",
                "Min",
            ],
        ),
        *[_row(f"p0003-b00{10 + i}", 3, 420 + i * 20, "data", [str(80 + j) for j in range(19)]) for i in range(4)],
    ]
    pages = [{"page_number": p, "status": "ok", "printed_folio": str(394 + p)} for p in (1, 2, 3)]
    ast_doc = _build(blocks, pages)
    assert find_table_header_grid_overflows(ast_doc) == []

    sec = ast_doc["sections"][0]
    headings = [n["plain_text"] for n in sec["nodes"] if n["kind"] == "heading"]
    assert "SUMMARY OF MEASUREMENTS." in headings
    assert "INDO-ARYAN TYPE." in headings
    assert not any("MMEASUREMENTS" in h or "ARYYAN" in h or "APPNDIX" in h for h in headings)
    # BENGAL AND ORISSA promoted to table_caption, never duplicated as both heading and caption
    assert not any("BENGAL AND ORISSA" in h for h in headings)

    tbl = next(n for n in sec["nodes"] if n["kind"] == "table")
    assert tbl["column_count"] == 30
    assert tbl["caption"] == "BENGAL AND ORISSA (In order of Cephalic Index.)"
    # Multi-line gutter header cell merged line-by-line (no scrambling, straddled letters deduped!)
    assert tbl["header_rows"][0]["cells"][5]["tagged_text"] == "PROPORTIONS OF HEAD."
    assert tbl["header_rows"][0]["cells"][5]["plain_text"] == "PROPORTIONS OF HEAD."
    assert tbl["header_rows"][0]["cells"][5]["colspan"] == 3
    assert tbl["header_rows"][1]["cells"][2]["colspan"] == 3
    # No bogus blank padding injected between panel 0 and panel 1 on H1 or H2
    assert len(tbl["header_rows"][2]["cells"]) == 26  # 30 - 4 rowspan=3 stub columns

    # B3(b) diplomatic lacuna marker tests with non-gutter book vocabulary
    vocab = {
        "appendix",
        "aryan",
        "measurements",
        "scytho",
        "dravidian",
        "aryo",
        "mongolo",
        "mongoloid",
        "ceylon",
        "behar",
        "summary",
        "of",
        "and",
        "type",
        "in",
        "order",
        "cephalic",
        "index",
        "esquire",
        "proportions",
        "head",
    } | {f"w{i}" for i in range(50)}
    lb, rb = [850, 100, 1000, 120], [0, 100, 250, 120]
    assert (
        join_gutter_text("<i>SUMMARY OF M</i>", "<i>MEASUREMENTS.</i>", lb, rb, book_vocab=vocab)[0]
        == "<i>SUMMARY OF MEASUREMENTS.</i>"
    )
    assert join_gutter_text("INDO-ARY", "YAN TYPE.", lb, rb, book_vocab=vocab)[1] == "INDO-ARYAN TYPE."
    assert join_gutter_text("SCYTHO-D", "AVIDIAN TYPE.", lb, rb, book_vocab=vocab)[1] == "SCYTHO-D[…]AVIDIAN TYPE."
    assert join_gutter_text("SCYTHO-DR", "IDIAN TYPE.", lb, rb, book_vocab=vocab)[1] == "SCYTHO-DR[…]IDIAN TYPE."
    assert join_gutter_text("ARYO-DRAV", "IAN TYPE.", lb, rb, book_vocab=vocab)[1] == "ARYO-DRAV[…]IAN TYPE."
    assert join_gutter_text("MONGOLO-", "RAVIDIAN TYPE.", lb, rb, book_vocab=vocab)[1] == "MONGOLO-[…]RAVIDIAN TYPE."
    assert join_gutter_text("MONGO", "OID TYPE.", lb, rb, book_vocab=vocab)[1] == "MONGO[…]OID TYPE."
    assert join_gutter_text("SUMMARY OF", "EASUREMENTS.", lb, rb, book_vocab=vocab)[1] == "SUMMARY OF […]EASUREMENTS."
    assert (
        join_gutter_text("UNITED PROVINCES, BEHAR AN", "CEYLON.", lb, rb, book_vocab=vocab)[1]
        == "UNITED PROVINCES, BEHAR AN[…] CEYLON."
    )
    assert join_gutter_text("[E. Thu", "N, Esquire.]", lb, rb, book_vocab=vocab)[1] == "[E. Thu[…]N, Esquire.]"
    # Even if "tins" and "ad" are in book_vocab, hyphen-continued "PROPOR-TI[…]NS" and "OF […]AD." emit lacunae
    vocab_with_noise = vocab | {"tins", "ad"}
    assert (
        join_gutter_text("<b>DIMENSIONS OF</b>", "AD.", lb, rb, book_vocab=vocab_with_noise)[1]
        == "DIMENSIONS OF […]AD."
    )
    merged_hdr = merge_gutter_header_cells(_c("PR TI H", 1), _c("OPOR-\nNS OF\nEAD.", 2), book_vocab=vocab_with_noise)
    assert merged_hdr["plain_text"] == "PROPOR-\nTI[…]NS OF\nHEAD."
    merged_pr = merge_gutter_header_cells(_c("PR", 1), _c("OR-\nOF\nD.", 2), book_vocab=vocab_with_noise)
    assert merged_pr["plain_text"] == "PR[…]OR-\nOF\nD."

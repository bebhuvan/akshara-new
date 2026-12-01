"""Unit & end-to-end render-parity tests for structured footnote containers (D1)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

from akshara.compiler.book_ast import build_book_ast
from akshara.compiler.footnote_containers import partition_footnote_containers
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
    count_ast_leaked_entities_and_pseudo_tags,
    count_ast_thead_rowspan_overflows,
    validate_compiled_edition,
    validate_tei_relaxng,
)


def _blk(
    bid: str,
    btype: str,
    text: str,
    *,
    page: int = 1,
    bbox: list[int] | None = None,
    note_label: str | None = None,
    table_role: str | None = None,
    cells: list[dict[str, Any]] | None = None,
    continues_from_prev: bool = False,
    continues_to_next: bool = False,
    heading_level: int | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "block_id": bid,
        "page_number": page,
        "type": btype,
        "bbox": bbox or [100, 100, 900, 150],
        "tagged_text": text,
        "plain_text": text.replace("<sup>", "").replace("</sup>", "").replace("<i>", "").replace("</i>", ""),
        "continues_from_prev": continues_from_prev,
        "continues_to_next": continues_to_next,
    }
    if note_label is not None:
        out["note_label"] = note_label
    if table_role is not None:
        out["table_role"] = table_role
    if cells is not None:
        out["cells"] = cells
    if heading_level is not None:
        out["heading_level"] = heading_level
    return out


def _row(bid: str, page: int, y0: int, role: str, vals: list[str]) -> dict[str, Any]:
    cells = [
        {"text": v, "plain_text": v.replace("<sup>", "").replace("</sup>", ""), "colspan": 1, "rowspan": 1}
        for v in vals
    ]
    return _blk(
        bid,
        "table_row",
        " | ".join(vals),
        page=page,
        bbox=[150, y0, 850, y0 + 18],
        table_role=role,
        cells=cells,
    )


def _make_book(tmp_path: Path, blocks: list[dict[str, Any]], pages: list[dict[str, Any]]) -> dict[str, Any]:
    repo = RepoPaths.from_root()
    book = BookConfig(
        book_id="synthetic-d1-test",
        collection="indian-economic-history",
        title="Synthetic Footnote Container Study",
        subtitle="",
        authors=["Test Author"],
        publication_year=1887,
        imprint="Calcutta, 1887",
        language="en",
        declared_scripts=["Latin"],
        archive_id="",
    )
    envelope = {
        "book_id": book.book_id,
        "run_id": "test-run",
        "page_count": len(pages),
        "pages": pages,
        "blocks": blocks,
    }
    return build_book_ast(book, envelope, paths=repo)


def test_footnote_embedded_table_cutin_margin_and_render_parity(tmp_path: Path) -> None:
    blocks = [
        _blk("p0001-b0001", "heading", "CHAPTER I. Revenue Grants", page=1, bbox=[100, 80, 900, 110], heading_level=1),
        _blk(
            "p0001-b0002",
            "body",
            "Lord Mayo introduced provincial grants<sup>1</sup> and a separate budget<sup>2</sup> for Bengal.",
            page=1,
            bbox=[100, 120, 900, 380],
        ),
        _blk(
            "p0001-b0003",
            "margin_note",
            "Comparative grant schedule.",
            page=1,
            bbox=[20, 440, 140, 470],
        ),
        _blk(
            "p0001-b0004",
            "footnote",
            "<sup>1</sup> The grants fixed in 1870 were as follows:—",
            page=1,
            bbox=[160, 435, 900, 475],
            note_label="1",
        ),
        _row("p0001-b0005", 1, 485, "header", ["Province", "Grant"]),
        _row("p0001-b0006", 1, 505, "data", ["Bengal", "£1,168,592"]),
        _row("p0001-b0007", 1, 525, "data", ["Bombay", "£880,075"]),
        _row("p0001-b0008", 1, 545, "total", ["Total", "£2,048,667"]),
        _blk(
            "p0001-b0009",
            "body",
            "But in a few years it was found necessary to modify this scheme.",
            page=1,
            bbox=[150, 575, 900, 615],
        ),
        _blk(
            "p0001-b0010",
            "footnote",
            "<sup>2</sup> See also the Bengal budget diagram:—",
            page=1,
            bbox=[150, 630, 900, 660],
            note_label="2",
        ),
        _blk(
            "p0001-b0011",
            "illustration",
            "Genealogical chart of Bengal grants.",
            page=1,
            bbox=[200, 670, 800, 790],
        ),
        _blk(
            "p0001-b0012",
            "caption",
            "(Journal of Statistics, 1872, p. 98).",
            page=1,
            bbox=[250, 795, 750, 815],
        ),
        _blk(
            "p0001-b0013",
            "footnote",
            "The emblem of the seal remained unchanged.",
            page=1,
            bbox=[150, 825, 900, 860],
        ),
    ]
    pages = [{"page_number": 1, "status": "ok", "printed_folio": "1"}]
    ast_doc = _make_book(tmp_path, blocks, pages)

    sec = ast_doc["sections"][0]
    # Zero tables or figures leaked into main body nodes
    assert not [n for n in sec["nodes"] if n["kind"] in {"table", "figure"}]
    assert not [n for n in sec["nodes"] if "modify this scheme" in str(n.get("tagged_text") or "")]
    # Cut-in margin note attached to footnote 1, NOT body
    assert not [m for n in sec["nodes"] for m in (n.get("margin_notes") or [])]

    fns = sec["footnotes"]
    assert len(fns) == 2
    fn1, fn2 = fns
    assert fn1["label"] == "1" and not fn1["is_unlinked"]
    assert len(fn1.get("margin_notes") or []) == 1
    assert fn1["margin_notes"][0]["plain_text"] == "Comparative grant schedule."
    assert [c["kind"] for c in fn1.get("nodes") or []] == ["table", "paragraph"]
    assert fn1["nodes"][0]["table_id"] == "tbl-001"
    assert "modify this scheme" in fn1["nodes"][1]["tagged_text"]

    assert fn2["label"] == "2" and not fn2["is_unlinked"]
    assert [c["kind"] for c in fn2.get("nodes") or []] == ["figure", "paragraph"]
    assert "1872, p. 98" in fn2["nodes"][0]["caption_plain"]
    assert "seal remained unchanged" in fn2["nodes"][1]["tagged_text"]

    # Zero double publication, zero missing blocks, zero entity/rowspan issues
    assert find_blocks_published_twice(ast_doc) == []
    assert find_content_blocks_missing_from_ast(ast_doc, blocks) == []
    assert count_ast_leaked_entities_and_pseudo_tags(ast_doc) == 0
    assert count_ast_thead_rowspan_overflows(ast_doc) == 0

    # Render ALL formats and validate!
    ed_root = tmp_path / "edition"
    ed_root.mkdir(parents=True, exist_ok=True)
    (ed_root / "book_ast.json").write_text(json.dumps(ast_doc), encoding="utf-8")
    (ed_root / "EDITORIAL_NOTE.md").write_text("# Editorial Note\n", encoding="utf-8")
    reading_doc = build_reading_edition(ast_doc)
    export_table_datasets(ast_doc, ed_root / "datasets")
    render_web_edition(ast_doc, ed_root / "web", has_pdf=True, has_datasets=True, has_epub=True, has_tei=True)
    render_hugo_edition(ast_doc, ed_root / "web" / "hugo")
    render_onepage_html(reading_doc, ed_root / "html" / "synthetic-d1-test.html")
    render_epub3(reading_doc, ed_root / "epub" / "synthetic-d1-test.epub")
    render_typst_pdf(reading_doc, ed_root / "print")
    render_tei_xml(ast_doc, ed_root / "tei" / "synthetic-d1-test.tei.xml")
    render_scholarly_markdown(ast_doc, ed_root / "markdown" / "synthetic-d1-test.md")

    # Verify TEI RelaxNG validity
    tei_res = validate_tei_relaxng([ed_root / "tei" / "synthetic-d1-test.tei.xml"])
    assert tei_res["ok"], tei_res["error_lines"]

    # Verify post-compile edition validator across Web, Hugo, EPUB, TEI, Markdown, Datasets
    val = validate_compiled_edition(ed_root)
    assert val["ok"], val["errors"]

    # Verify footnote container content actually appears in every output surface
    web_chap = next((ed_root / "web" / "chapters").glob("*.html")).read_text(encoding="utf-8")
    assert "£2,048,667" in web_chap and "Comparative grant schedule." in web_chap and "modify this scheme" in web_chap
    hugo_chap = next((ed_root / "web" / "hugo" / "chapters").glob("*.md")).read_text(encoding="utf-8")
    assert "£2,048,667" in hugo_chap and "fn-sidenote" in hugo_chap
    onepage = (ed_root / "html" / "synthetic-d1-test.html").read_text(encoding="utf-8")
    assert "£2,048,667" in onepage and "fn-side" in onepage
    typ_txt = (ed_root / "print" / "synthetic-d1-test.typ").read_text(encoding="utf-8")
    assert (
        "#fn-table(" in typ_txt
        and "#fn-side-note[" in typ_txt
        and (ed_root / "print" / "synthetic-d1-test.pdf").is_file()
    )
    md_txt = (ed_root / "markdown" / "synthetic-d1-test.md").read_text(encoding="utf-8")
    assert "| Bengal | £1,168,592 |" in md_txt and "Comparative grant schedule." in md_txt
    with zipfile.ZipFile(ed_root / "epub" / "synthetic-d1-test.epub") as zf:
        ch_xhtml = next(n for n in zf.namelist() if n.startswith("EPUB/text/01-"))
        xtxt = zf.read(ch_xhtml).decode("utf-8")
        assert "£2,048,667" in xtxt and "Comparative grant schedule." in xtxt


def test_leading_marker_and_synthetic_table_footnote_ownership(tmp_path: Path) -> None:
    blocks = [
        _blk("p0001-b0001", "heading", "CHAPTER I. Trade", page=1, bbox=[100, 80, 900, 110], heading_level=1),
        _blk(
            "p0001-b0002",
            "body",
            "See trade figures<sup>*</sup> and balance<sup>†</sup> as well as cultivation costs<sup>2</sup>.",
            page=1,
            bbox=[100, 120, 900, 400],
        ),
        _blk(
            "p0001-b0003",
            "footnote",
            "<sup>*</sup> Monthly Reports, p. 352.",
            page=1,
            bbox=[100, 450, 900, 480],
            note_label="*",
        ),
        _row("p0001-b0004", 1, 490, "data", ["<sup>†</sup> Total Imports", "$2,745,141,403"]),
        _row("p0001-b0005", 1, 510, "data", ["Deduct Exports", "2,466,589,293"]),
        _blk(
            "p0001-b0006",
            "footnote",
            "<sup>†</sup> Excess of Imports = $278,552,110.",
            page=1,
            bbox=[100, 540, 900, 570],
            note_label="†",
        ),
        _blk(
            "p0001-b0007",
            "footnote",
            "<sup>1</sup> Madras assessment note.",
            page=1,
            bbox=[100, 600, 900, 630],
            note_label="1",
        ),
        _row("p0001-b0008", 1, 640, "header", ["", "Rs.", "As."]),
        _row("p0001-b0009", 1, 660, "data", ["<sup>2</sup> Value of bullocks", "1", "5"]),
        _row("p0001-b0010", 1, 680, "total", ["Total", "1", "5"]),
    ]
    pages = [{"page_number": 1, "status": "ok", "printed_folio": "1"}]
    ast_doc = _make_book(tmp_path, blocks, pages)
    sec = ast_doc["sections"][0]

    assert not [n for n in sec["nodes"] if n["kind"] == "table"]
    by_lbl = {fn["label"]: fn for fn in sec["footnotes"]}
    assert "*" in by_lbl and not by_lbl["*"].get("nodes")
    # Dagger footnote owns the leading trade table BEFORE its concluding paragraph
    dag = by_lbl["†"]
    assert not dag["is_unlinked"]
    assert [c["kind"] for c in dag["nodes"]] == ["table", "paragraph"]
    assert dag["nodes"][0]["body_rows"][0]["cells"][0]["plain_text"] == "Total Imports"
    assert "Excess of Imports" in dag["nodes"][1]["tagged_text"]
    # Synthetic footnote 2 owns the bullocks table and links to body callout 2
    fn2 = by_lbl["2"]
    assert not fn2["is_unlinked"]
    assert [c["kind"] for c in fn2["nodes"]] == ["table"]
    assert fn2["nodes"][0]["body_rows"][0]["cells"][0]["plain_text"] == "Value of bullocks"
    assert find_blocks_published_twice(ast_doc) == []
    assert find_content_blocks_missing_from_ast(ast_doc, blocks) == []


def test_leave_alone_editorial_headnote_and_midpage_table_footnote() -> None:
    blocks = [
        # Pattern 1: etheridge p. 170 (table_caption -> unnumbered Note.— -> main-body table)
        _blk("p0001-b0001", "table_caption", "PRICES OF GRAIN", page=1, bbox=[100, 100, 900, 130]),
        _blk(
            "p0001-b0002",
            "footnote",
            "<i>Note</i>.—There is no information respecting 1755.",
            page=1,
            bbox=[550, 140, 900, 160],
        ),
        _row("p0001-b0003", 1, 180, "header", ["District", "Revenue"]),
        _row("p0001-b0004", 1, 200, "data", ["Ahmedabad", "4,06,136"]),
        # Pattern 2: gaz04 p. 344 (Table I -> footnote * -> TABLE II caption -> Table II)
        _row("p0002-b0001", 2, 100, "header", ["Item", "1889"]),
        _row("p0002-b0002", 2, 120, "data", ["Taxation", "1,02,17"]),
        _blk(
            "p0002-b0003",
            "footnote",
            "<sup>*</sup> Excluding Upper Burma.",
            page=2,
            bbox=[200, 440, 800, 456],
            note_label="*",
        ),
        _blk(
            "p0002-b0004",
            "table_caption",
            "TABLE II. Statistics of Local Boards<sup>*</sup>",
            page=2,
            bbox=[200, 470, 880, 510],
        ),
        _row("p0002-b0005", 2, 520, "header", ["Item", "1900"]),
        _row("p0002-b0006", 2, 540, "data", ["Boards", "1,073"]),
    ]
    plan = partition_footnote_containers(blocks)
    assert plan.absorbed_block_ids == set()


def test_numeric_column_total_not_fused_with_adjacent_footnote_prose(tmp_path: Path) -> None:
    """NB1 regression: orphan numeric total under a footnote table stays distinct from adjacent footnote prose."""
    blocks = [
        _blk("p0001-b0001", "heading", "CHAPTER I. Produce", page=1, bbox=[100, 80, 900, 110], heading_level=1),
        _blk("p0001-b0002", "body", "See estimate<sup>*</sup> below.", page=1, bbox=[100, 120, 900, 400]),
        _blk(
            "p0001-b0003",
            "footnote",
            "<sup>*</sup> Acreage return:",
            page=1,
            bbox=[100, 500, 900, 525],
            note_label="*",
        ),
        _row("p0001-b0004", 1, 540, "header", ["District", "Acres"]),
        _row("p0001-b0005", 1, 560, "data", ["Poona", "3,000,000"]),
        _row("p0001-b0006", 1, 580, "data", ["Satara", "3,534,963"]),
        _blk("p0001-b0007", "body", "6,534,963", page=1, bbox=[400, 920, 489, 936]),
        _blk(
            "p0001-b0008",
            "footnote",
            "The total of the products is £14,000,000.",
            page=1,
            bbox=[504, 772, 895, 897],
        ),
    ]
    pages = [{"page_number": 1, "status": "ok", "printed_folio": "440"}]
    ast_doc = _make_book(tmp_path, blocks, pages)
    fn = ast_doc["sections"][0]["footnotes"][0]
    para_nodes = [n for n in (fn.get("nodes") or []) if n["kind"] == "paragraph"]
    assert [p["tagged_text"] for p in para_nodes] == [
        "6,534,963",
        "The total of the products is £14,000,000.",
    ]
    assert para_nodes[0]["block_ids"] == ["p0001-b0007"]
    assert para_nodes[1]["block_ids"] == ["p0001-b0008"]


def test_typst_table_header_footnote_emits_once_across_multipage_table(tmp_path: Path) -> None:
    """B5: A footnote cited in a repeated Typst table.header must print exactly once, not on every continuation page."""
    import pymupdf as fitz

    from akshara.validation.assembly_integrity import count_typst_header_footnotes
    from akshara.validation.compiled_edition import inspect_print_pdf_overlaps

    blocks = [
        _blk(
            "p0001-b0001",
            "heading",
            "CHAPTER I. Parliamentary Returns",
            page=1,
            bbox=[100, 80, 900, 110],
            heading_level=1,
        ),
        _row("p0001-b0002", 1, 130, "header", ["Year", "Revenue<sup>*</sup>"]),
        *[
            _row(f"p0001-b{idx:04d}", 1, 150 + (idx - 3) * 12, "data", [str(1820 + idx), f"£{100000 + idx * 100:,}"])
            for idx in range(3, 68)
        ],
        _blk(
            "p0001-b0099",
            "footnote",
            "<sup>*</sup> From Parliamentary returns of Indian accounts.",
            page=1,
            bbox=[100, 930, 900, 960],
            note_label="*",
        ),
    ]
    pages = [{"page_number": 1, "status": "ok", "printed_folio": "82"}]
    ast_doc = _make_book(tmp_path, blocks, pages)
    reading_doc = build_reading_edition(ast_doc)
    print_dir = tmp_path / "print"
    render_typst_pdf(reading_doc, print_dir)

    typ_txt = (print_dir / "synthetic-d1-test.typ").read_text(encoding="utf-8")
    pdf_path = print_dir / "synthetic-d1-test.pdf"
    assert count_typst_header_footnotes(typ_txt) == 0
    assert "#hdr-fn(" in typ_txt

    with fitz.open(pdf_path) as doc:
        page_texts = [pg.get_text("text") for pg in doc]
    table_pages = [pt for pt in page_texts if "Revenue" in pt and "Year" in pt]
    assert len(table_pages) >= 2, "Expected multi-page table with repeated header"
    assert sum(pt.count("From Parliamentary returns of Indian accounts.") for pt in page_texts) == 1
    assert inspect_print_pdf_overlaps(pdf_path)["total_overlaps"] == 0

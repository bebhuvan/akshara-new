"""BookAST section assembly, margin-note bridging, continuation coalescing, and TOC slicing tests."""

from __future__ import annotations

import json
from pathlib import Path

from akshara.core.config import BookConfig


def test_d47_book_ast_margin_notes_bridging_markdown_and_print_css(tmp_path: Path) -> None:

    from akshara.compiler.book_ast import build_book_ast
    from akshara.compiler.margin_notes import classify_margin_note_role
    from akshara.compiler.reading_edition import build_reading_edition
    from akshara.compiler.render_markdown import render_scholarly_markdown
    from akshara.compiler.render_tei import render_tei_xml
    from akshara.compiler.render_typst import render_typst_pdf
    from akshara.core.config import BookConfig
    from akshara.validation.compiled_edition import validate_compiled_edition

    for gloss in ("Chinese", "First", "Plutarch", "Note."):
        assert classify_margin_note_role(gloss) == "gloss"
    for locus in ("p. 51", "ch. iv", "A.D. 1018", "pp. 12–14", "f. 42b", "fol. 12r"):
        assert classify_margin_note_role(locus) == "locus"

    cfg = BookConfig(
        book_id="d47-ast-sample",
        title="D47 AST Sample",
        authors=["Test Author"],
        publication_year=1905,
        collection="indian-economic-history",
    )
    env = {
        "version": "block-ir-v2",
        "book_id": "d47-ast-sample",
        "run_id": "r1",
        "source_pdf_sha256": "a" * 64,
        "page_count": 9,
        "pages": [
            {
                "page_number": 1,
                "status": "extracted",
                "printed_folio": "i",
                "page_orientation": "upright",
                "source_page_sha256": "1" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 2,
                "status": "extracted",
                "printed_folio": "1",
                "page_orientation": "upright",
                "source_page_sha256": "2" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 3,
                "status": "extracted",
                "printed_folio": "plate",
                "page_orientation": "upright",
                "source_page_sha256": "3" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 4,
                "status": "blank",
                "printed_folio": "blank",
                "page_orientation": "upright",
                "source_page_sha256": "4" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 5,
                "status": "extracted",
                "printed_folio": "2",
                "page_orientation": "upright",
                "source_page_sha256": "5" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 6,
                "status": "extracted",
                "printed_folio": "3",
                "page_orientation": "upright",
                "source_page_sha256": "6" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 7,
                "status": "extracted",
                "printed_folio": "4",
                "page_orientation": "upright",
                "source_page_sha256": "7" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 8,
                "status": "extracted",
                "printed_folio": "20",
                "page_orientation": "upright",
                "source_page_sha256": "8" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 9,
                "status": "extracted",
                "printed_folio": "21",
                "page_orientation": "upright",
                "source_page_sha256": "9" * 64,
                "warning_codes": [],
            },
        ],
        "blocks": [
            # Page 1: TOC headings PAGE / PAGES / CHAP. suppressed, No. 1. preserved
            {
                "block_id": "p1b1",
                "page_number": 1,
                "reading_order": 1,
                "type": "heading",
                "plain_text": "CONTENTS",
                "tagged_text": "CONTENTS",
                "style_spans": [],
                "bbox": [50, 50, 900, 90],
            },
            {
                "block_id": "p1b2",
                "page_number": 1,
                "reading_order": 2,
                "type": "heading",
                "plain_text": "PAGE",
                "tagged_text": "PAGE",
                "style_spans": [],
                "bbox": [800, 100, 900, 130],
            },
            {
                "block_id": "p1b3",
                "page_number": 1,
                "reading_order": 3,
                "type": "heading",
                "plain_text": "PAGES",
                "tagged_text": "PAGES",
                "style_spans": [],
                "bbox": [800, 135, 900, 160],
            },
            {
                "block_id": "p1b4",
                "page_number": 1,
                "reading_order": 4,
                "type": "heading",
                "plain_text": "CHAP.",
                "tagged_text": "CHAP.",
                "style_spans": [],
                "bbox": [50, 100, 150, 130],
            },
            {
                "block_id": "p1b5",
                "page_number": 1,
                "reading_order": 5,
                "type": "heading",
                "plain_text": "No. 1.",
                "tagged_text": "No. 1.",
                "style_spans": [],
                "bbox": [50, 140, 200, 170],
            },
            {
                "block_id": "p1b6",
                "page_number": 1,
                "reading_order": 6,
                "type": "toc_entry",
                "plain_text": "Introduction .... 1",
                "tagged_text": "Introduction .... 1",
                "style_spans": [],
                "bbox": [50, 180, 900, 220],
            },
            # Page 2: Chapter + table with body subheader divider + semicolon-terminated prose
            {
                "block_id": "p2b1",
                "page_number": 2,
                "reading_order": 1,
                "type": "heading",
                "plain_text": "CHAPTER I.",
                "tagged_text": "CHAPTER I.",
                "style_spans": [],
                "bbox": [50, 50, 900, 90],
            },
            {
                "block_id": "p2b2",
                "page_number": 2,
                "reading_order": 2,
                "type": "table_row",
                "table_role": "header",
                "cells": [
                    {"text": "Item", "plain_text": "Item", "colspan": 1, "rowspan": 1},
                    {"text": "Val", "plain_text": "Val", "colspan": 1, "rowspan": 1},
                ],
                "plain_text": "Item | Val",
                "tagged_text": "Item | Val",
                "style_spans": [],
                "bbox": [50, 100, 900, 130],
            },
            {
                "block_id": "p2b3",
                "page_number": 2,
                "reading_order": 3,
                "type": "table_row",
                "table_role": "subheader",
                "cells": [{"text": "Food :", "plain_text": "Food :", "colspan": 2, "rowspan": 1}],
                "plain_text": "Food :",
                "tagged_text": "Food :",
                "style_spans": [],
                "bbox": [50, 135, 900, 165],
            },
            {
                "block_id": "p2b4",
                "page_number": 2,
                "reading_order": 4,
                "type": "table_row",
                "table_role": "data",
                "cells": [
                    {"text": "Rice", "plain_text": "Rice", "colspan": 1, "rowspan": 1},
                    {"text": "10", "plain_text": "10", "colspan": 1, "rowspan": 1},
                ],
                "plain_text": "Rice | 10",
                "tagged_text": "Rice | 10",
                "style_spans": [],
                "bbox": [50, 170, 900, 200],
            },
            {
                "block_id": "p2b5",
                "page_number": 2,
                "reading_order": 5,
                "type": "body",
                "plain_text": "First clause leads onward;",
                "tagged_text": "First clause leads onward;",
                "style_spans": [],
                "bbox": [50, 220, 900, 300],
            },
            # Page 3: Uncaptioned portrait Map illustration
            {
                "block_id": "p3b1",
                "page_number": 3,
                "reading_order": 1,
                "type": "illustration",
                "plain_text": "Map of Bengal in 1900",
                "tagged_text": "Map of Bengal in 1900",
                "style_spans": [],
                "bbox": [100, 100, 700, 900],
            },
            # Page 5: Bridged lowercase continuation after plate + blank leaves, plus same-page margin interruption, plus colon bridge, blockquote, verse, imprint with margin notes
            {
                "block_id": "p5b1",
                "page_number": 5,
                "reading_order": 1,
                "type": "body",
                "plain_text": "while the rest follows",
                "tagged_text": "while the rest follows",
                "style_spans": [],
                "bbox": [50, 100, 900, 180],
            },
            {
                "block_id": "p5b2",
                "page_number": 5,
                "reading_order": 2,
                "type": "margin_note",
                "plain_text": "A.D. 1018",
                "tagged_text": "A.D. 1018",
                "style_spans": [],
                "bbox": [910, 180, 990, 220],
            },
            {
                "block_id": "p5b3",
                "page_number": 5,
                "reading_order": 3,
                "type": "body",
                "plain_text": "directly on the same leaf.",
                "tagged_text": "directly on the same leaf.",
                "style_spans": [],
                "bbox": [50, 190, 900, 250],
            },
            {
                "block_id": "p5b4",
                "page_number": 5,
                "reading_order": 4,
                "type": "body",
                "plain_text": "As thus:",
                "tagged_text": "As thus:",
                "style_spans": [],
                "bbox": [50, 255, 900, 290],
            },
            {
                "block_id": "p6b1",
                "page_number": 6,
                "reading_order": 1,
                "type": "body",
                "plain_text": "continued across colon.",
                "tagged_text": "continued across colon.",
                "style_spans": [],
                "bbox": [50, 100, 900, 140],
            },
            {
                "block_id": "p6b2",
                "page_number": 6,
                "reading_order": 2,
                "type": "margin_note",
                "plain_text": "Chinese",
                "tagged_text": "Chinese",
                "style_spans": [],
                "bbox": [910, 150, 990, 190],
            },
            {
                "block_id": "p6b3",
                "page_number": 6,
                "reading_order": 3,
                "type": "blockquote",
                "plain_text": "Quoted passage.",
                "tagged_text": "Quoted passage.",
                "style_spans": [],
                "bbox": [100, 160, 800, 200],
            },
            {
                "block_id": "p6b4",
                "page_number": 6,
                "reading_order": 4,
                "type": "margin_note",
                "plain_text": "Plutarch",
                "tagged_text": "Plutarch",
                "style_spans": [],
                "bbox": [910, 210, 990, 250],
            },
            {
                "block_id": "p6b5",
                "page_number": 6,
                "reading_order": 5,
                "type": "verse",
                "plain_text": "O king of kings,\nThy glory sings.",
                "tagged_text": "O king of kings,\nThy glory sings.",
                "style_spans": [],
                "bbox": [100, 260, 800, 340],
            },
            # Page 7: 22-col broadside table
            {
                "block_id": "p7b1",
                "page_number": 7,
                "reading_order": 1,
                "type": "table_row",
                "table_role": "header",
                "cells": [{"text": f"C{i}", "plain_text": f"C{i}", "colspan": 1, "rowspan": 1} for i in range(22)],
                "plain_text": " | ".join(f"C{i}" for i in range(22)),
                "tagged_text": " | ".join(f"C{i}" for i in range(22)),
                "style_spans": [],
                "bbox": [50, 100, 950, 150],
            },
            {
                "block_id": "p7b2",
                "page_number": 7,
                "reading_order": 2,
                "type": "table_row",
                "table_role": "data",
                "cells": [{"text": str(i), "plain_text": str(i), "colspan": 1, "rowspan": 1} for i in range(22)],
                "plain_text": " | ".join(str(i) for i in range(22)),
                "tagged_text": " | ".join(str(i) for i in range(22)),
                "style_spans": [],
                "bbox": [50, 160, 950, 200],
            },
            # Pages 8–9: Index with cross-page stitched entry
            {
                "block_id": "p8b1",
                "page_number": 8,
                "reading_order": 1,
                "type": "heading",
                "plain_text": "INDEX",
                "tagged_text": "INDEX",
                "style_spans": [],
                "bbox": [50, 50, 900, 90],
            },
            {
                "block_id": "p8b2",
                "page_number": 8,
                "reading_order": 2,
                "type": "index_entry",
                "plain_text": "Akbar, 1;",
                "tagged_text": "Akbar, 1;",
                "style_spans": [],
                "bbox": [50, 120, 450, 160],
            },
            {
                "block_id": "p9b1",
                "page_number": 9,
                "reading_order": 1,
                "type": "index_entry",
                "plain_text": "2.",
                "tagged_text": "2.",
                "style_spans": [],
                "bbox": [50, 120, 450, 160],
            },
        ],
    }

    ast_doc = build_book_ast(cfg, env)
    toc_sec, ch_sec, idx_sec = ast_doc["sections"]
    assert ch_sec["printed_end_folio"] == "4"
    assert idx_sec["printed_end_folio"] == "21"

    toc_titles = [n["plain_text"] for n in toc_sec["nodes"] if n["kind"] == "heading"]
    assert "No. 1." in toc_titles
    for suppressed in ("PAGE", "PAGES", "CHAP."):
        assert suppressed not in toc_titles

    tbl_2col = next(n for n in ch_sec["nodes"] if n["kind"] == "table" and n["column_count"] == 2)
    assert len(tbl_2col["header_rows"]) == 1
    assert [r["role"] for r in tbl_2col["body_rows"]] == ["subheader", "data"]

    fig = next(n for n in ch_sec["nodes"] if n["kind"] == "figure")
    assert fig["alt_text"] == "Map of Bengal in 1900"
    assert fig["caption_plain"] is None
    assert fig["caption_tagged"] is None

    para_texts = [n["tagged_text"] for n in ch_sec["nodes"] if n["kind"] == "paragraph"]
    assert any("First clause leads onward;" in t and "directly on the same leaf." in t for t in para_texts)
    assert any("As thus:" in t and "continued across colon." in t for t in para_texts)

    idx_entries = [n for n in idx_sec["nodes"] if n["kind"] == "index_entry"]
    assert len(idx_entries) == 1
    assert "[[FOLIO:9:" in idx_entries[0]["tagged_text"]
    assert idx_entries[0]["tagged_text"].endswith("2.")

    # Markdown margin spacing + validate_compiled_edition negative check
    ed_dir = tmp_path / "ed"
    (ed_dir / "book_ast.json").parent.mkdir(parents=True, exist_ok=True)
    (ed_dir / "book_ast.json").write_text(json.dumps(ast_doc), encoding="utf-8")
    (ed_dir / "edition_manifest.json").write_text(
        json.dumps({"book_id": "d47-ast-sample", "edition_tier": "machine_checked", "rubric_score": 90.0}),
        encoding="utf-8",
    )
    md_path = render_scholarly_markdown(ast_doc, ed_dir / "markdown" / "d47-ast-sample.md")
    render_tei_xml(ast_doc, ed_dir / "tei" / "d47-ast-sample.tei.xml")
    md_text = md_path.read_text(encoding="utf-8")
    assert "> _[Locus: A.D. 1018]_\n\nFirst clause leads onward;" in md_text
    margin_kinds_md = render_scholarly_markdown(
        {
            "edition_tier": "machine_checked",
            "collection": "indian-economic-history",
            "metadata": {"title": "Margin Kinds Test", "authors": ["A"], "publication_year": 1900},
            "sections": [
                {
                    "title": "Front",
                    "nodes": [
                        {
                            "kind": "imprint",
                            "page_number": 1,
                            "tagged_text": "Calcutta: Govt. Press.",
                            "margin_notes": [{"role": "gloss", "tagged_text": "First"}],
                        },
                        {
                            "kind": "blockquote",
                            "page_number": 1,
                            "tagged_text": "Quoted passage.",
                            "margin_notes": [{"role": "gloss", "tagged_text": "Chinese"}],
                        },
                        {
                            "kind": "verse",
                            "page_number": 1,
                            "tagged_text": "O king of kings,\nThy glory sings.",
                            "margin_notes": [{"role": "gloss", "tagged_text": "Plutarch"}],
                        },
                    ],
                }
            ],
        },
        tmp_path / "margin_kinds.md",
    ).read_text(encoding="utf-8")
    assert "> _[Margin: First]_\n\nCalcutta: Govt. Press." in margin_kinds_md
    assert "> _[Margin: Chinese]_\n\n> Quoted passage." in margin_kinds_md
    assert "> _[Margin: Plutarch]_\n\n> O king of kings," in margin_kinds_md
    assert validate_compiled_edition(ed_dir, check_epub=False, check_web=False, check_datasets=False)["ok"] is True

    # Negative check: removing the blank line triggers lazy_margin_blockquote_continuation
    md_path.write_text(
        md_text.replace("> _[Locus: A.D. 1018]_\n\nFirst clause", "> _[Locus: A.D. 1018]_\nFirst clause"),
        encoding="utf-8",
    )
    bad_val = validate_compiled_edition(ed_dir, check_epub=False, check_web=False, check_datasets=False)
    assert bad_val["ok"] is False
    assert any(e.get("code") == "lazy_margin_blockquote_continuation" for e in bad_val["errors"])

    # The print edition turns a table wider than twelve columns onto a landscape page, and names a plate
    # whose image is not in the edition folder instead of failing the book.
    pinfo = render_typst_pdf(build_reading_edition(ast_doc), tmp_path / "print")
    typ = Path(pinfo["typ_path"]).read_text(encoding="utf-8")
    assert ', "wide", ' in typ
    assert "#missing[" in typ
    assert Path(pinfo["pdf_path"]).is_file()


def test_same_page_continuation_tag_coalescing_and_equation_guard() -> None:
    from akshara.compiler.book_ast import build_book_ast

    cfg = BookConfig(
        book_id="d47-seam-tags",
        title="D47 Seam Tags",
        authors=["Test Author"],
        publication_year=1905,
        collection="indian-economic-history",
    )
    env = {
        "version": "block-ir-v2",
        "book_id": "d47-seam-tags",
        "run_id": "r1",
        "source_pdf_sha256": "a" * 64,
        "page_count": 3,
        "pages": [
            {
                "page_number": 1,
                "status": "extracted",
                "printed_folio": "1",
                "page_orientation": "upright",
                "source_page_sha256": "1" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 2,
                "status": "extracted",
                "printed_folio": "2",
                "page_orientation": "upright",
                "source_page_sha256": "2" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 3,
                "status": "extracted",
                "printed_folio": "3",
                "page_orientation": "upright",
                "source_page_sha256": "3" * 64,
                "warning_codes": [],
            },
        ],
        "blocks": [
            {
                "block_id": "p1b1",
                "page_number": 1,
                "reading_order": 1,
                "type": "heading",
                "plain_text": "Chapter I",
                "tagged_text": "Chapter I",
                "style_spans": [],
                "bbox": [50, 50, 900, 90],
            },
            {
                "block_id": "p1b2",
                "page_number": 1,
                "reading_order": 2,
                "type": "body",
                "plain_text": "In the West-",
                "tagged_text": "In the <i>West-</i>",
                "style_spans": [],
                "bbox": [50, 100, 900, 140],
            },
            {
                "block_id": "p1b3",
                "page_number": 1,
                "reading_order": 3,
                "type": "body",
                "plain_text": "minster Gazette today.",
                "tagged_text": "<i>minster Gazette</i> today.",
                "style_spans": [],
                "bbox": [50, 150, 900, 190],
            },
            {
                "block_id": "p2b1",
                "page_number": 2,
                "reading_order": 1,
                "type": "body",
                "plain_text": "unto him for righteousness,",
                "tagged_text": "<sc>unto him for righteousness,</sc>",
                "style_spans": [],
                "bbox": [50, 100, 900, 140],
            },
            {
                "block_id": "p2b2",
                "page_number": 2,
                "reading_order": 2,
                "type": "body",
                "plain_text": "i, ever gazing.",
                "tagged_text": "<sc>i, ever gazing.</sc>",
                "style_spans": [],
                "bbox": [50, 150, 900, 190],
            },
            {
                "block_id": "p3b1",
                "page_number": 3,
                "reading_order": 1,
                "type": "body",
                "plain_text": "17 = 100x",
                "tagged_text": "17 = 100<i>x</i>",
                "style_spans": [],
                "bbox": [50, 100, 900, 140],
            },
            {
                "block_id": "p3b2",
                "page_number": 3,
                "reading_order": 2,
                "type": "body",
                "plain_text": "x = 75",
                "tagged_text": "<i>x</i> = 75",
                "style_spans": [],
                "bbox": [50, 150, 900, 190],
            },
        ],
    }
    ast_doc = build_book_ast(cfg, env)
    paras = [n["tagged_text"] for n in ast_doc["sections"][0]["nodes"] if n["kind"] == "paragraph"]
    assert "In the <i>Westminster Gazette</i> today." in paras
    assert "<sc>unto him for righteousness, i, ever gazing.</sc>" in paras
    assert "17 = 100<i>x</i>" in paras
    assert "<i>x</i> = 75" in paras


def test_prose_table_deferral_part_dividers_twocol_lists_and_index_continuations() -> None:
    from akshara.compiler.page_furniture import pull_back_preceding_part_divider, reorder_twocol_numbered_list_runs
    from akshara.compiler.prose_seams import (
        ends_mid_sentence_for_table_deferral,
        is_index_entry_continuation,
        is_syntactic_prose_continuation,
    )

    # 1. Mid-sentence table deferral fires on unfinished words/commas, NEVER on `.` or `:—` / `:--`.
    assert ends_mid_sentence_for_table_deferral("trade had been affected. But im-") is True
    assert ends_mid_sentence_for_table_deferral("of grain of about ten Candacas pays,") is True
    assert ends_mid_sentence_for_table_deferral("The grants were these:—") is False
    assert ends_mid_sentence_for_table_deferral("publication of that list:---") is False
    assert ends_mid_sentence_for_table_deferral("represent all produce) :--") is False
    assert ends_mid_sentence_for_table_deferral("Government stores and treasure.)") is False

    # 2. Trailing function word + capitalized proper noun joins, while new-sentence articles do NOT.
    assert is_syntactic_prose_continuation("agreement under which the", "English were permitted.") is True
    assert is_syntactic_prose_continuation("end of March, and", "Kalyāni was stormed.") is True
    assert is_syntactic_prose_continuation("engaged him to", "The Memorandum was prepared.") is False

    # 3. Period-less index entries ending in a complete locator do NOT fuse with new lowercase headwords.
    assert is_index_entry_continuation({"plain_text": "Abyssinian Church, 75"}, "acacia, 87, 113") is False
    assert is_index_entry_continuation({"plain_text": "Chryse Island, 246, 259-61"}, "chrysolite, 167") is False
    # Genuine continuations (prose phrase without locator comma, dash sub-entry, bare numbers) STILL join!
    assert is_index_entry_continuation({"plain_text": "for 150"}, "years a company for trade, 6;") is True
    assert is_index_entry_continuation({"plain_text": "Abyssinian Church, 75"}, "— bishop of, 76") is True
    assert is_index_entry_continuation({"plain_text": "Adulis, 22, 23,"}, "29, 52") is True

    # 4. Part-divider lookback pulls across a blank verso or standalone epigraph leaf onto `PART TWO`/`PART FOUR`,
    # never onto prose/copyright or a standalone blockquote with no preceding Part divider.
    blocks = [
        {"page_number": 80, "type": "body", "plain_text": "End of chapter I."},
        {"page_number": 81, "type": "heading", "plain_text": "PART TWO"},
        {"page_number": 83, "type": "heading", "plain_text": "CHAPTER II"},
    ]
    assert pull_back_preceding_part_divider(blocks, 2, 0) == 1
    epigraph_divider_blocks = [
        {"page_number": 282, "type": "body", "plain_text": "End of chapter VIII."},
        {"page_number": 283, "type": "heading", "plain_text": "PART FOUR"},
        {"page_number": 284, "type": "epigraph", "plain_text": "Even as we look on, India is becoming feebler."},
        {"page_number": 285, "type": "heading", "plain_text": "CHAPTER IX"},
    ]
    assert pull_back_preceding_part_divider(epigraph_divider_blocks, 3, 0) == 1
    quote_divider_blocks = [
        {"page_number": 300, "type": "body", "plain_text": "End of chapter IX."},
        {"page_number": 301, "type": "heading", "plain_text": "PART FIVE"},
        {"page_number": 302, "type": "blockquote", "plain_text": "Quote one."},
        {"page_number": 302, "type": "blockquote", "plain_text": "Quote two."},
        {"page_number": 303, "type": "heading", "plain_text": "CHAPTER X"},
    ]
    assert pull_back_preceding_part_divider(quote_divider_blocks, 4, 0) == 1
    quote_without_part = [
        {"page_number": 100, "type": "body", "plain_text": "Normal ending."},
        {"page_number": 101, "type": "blockquote", "plain_text": "Standalone quote."},
        {"page_number": 102, "type": "heading", "plain_text": "CHAPTER V"},
    ]
    assert pull_back_preceding_part_divider(quote_without_part, 2, 0) == 2
    copyright_blocks = [
        {"page_number": 2, "type": "heading", "plain_text": "COPYRIGHT 1917"},
        {"page_number": 3, "type": "heading", "plain_text": "CHAPTER I"},
    ]
    assert pull_back_preceding_part_divider(copyright_blocks, 1, 0) == 1

    # 5. Two-column numbered list_items reorder column-major; single-column countdowns stay untouched.
    twocol = [
        {"type": "list_item", "bbox": [123, 172, 335, 190], "plain_text": "1. Orchideae."},
        {"type": "list_item", "bbox": [457, 172, 622, 189], "plain_text": "3. Leguminosae."},
        {"type": "list_item", "bbox": [123, 193, 338, 211], "plain_text": "2. Gramineae."},
        {"type": "list_item", "bbox": [456, 193, 742, 212], "plain_text": "4. Compositae."},
    ]
    reordered = reorder_twocol_numbered_list_runs(twocol)
    assert [b["plain_text"].split(".")[0] for b in reordered] == ["1", "2", "3", "4"]
    countdown = [
        {"type": "list_item", "bbox": [120, 100, 600, 120], "plain_text": "4. Quaternary."},
        {"type": "list_item", "bbox": [120, 130, 600, 150], "plain_text": "3. Tertiary."},
        {"type": "list_item", "bbox": [120, 160, 600, 180], "plain_text": "2. Mesozoic."},
        {"type": "list_item", "bbox": [120, 190, 600, 210], "plain_text": "1. Palaeozoic."},
    ]
    assert [b["plain_text"].split(".")[0] for b in reorder_twocol_numbered_list_runs(countdown)] == ["4", "3", "2", "1"]


def test_toc_roman_range_foreword_and_one_page_appendix_slicing() -> None:
    from akshara.compiler.section_slicing import _resolve_toc_anchored_specs

    blocks = [
        {
            "block_id": "p0007-b0001",
            "page_number": 7,
            "type": "heading",
            "plain_text": "THE INDIAN CRAFTSMAN",
            "bbox": [100, 100, 800, 180],
        },
        {
            "block_id": "p0009-b0001",
            "page_number": 9,
            "type": "heading",
            "plain_text": "CONTENTS.",
            "bbox": [300, 40, 620, 70],
        },
        {"block_id": "p0009-b0002", "page_number": 9, "type": "toc_entry", "plain_text": "FOREWORD .. .. .. v.—xv."},
        {
            "block_id": "p0009-b0003",
            "page_number": 9,
            "type": "toc_entry",
            "plain_text": "I.—The Village Craftsman .. 1",
        },
        {
            "block_id": "p0010-b0001",
            "page_number": 10,
            "type": "heading",
            "plain_text": "APPENDICES.",
            "bbox": [340, 150, 700, 185],
        },
        {
            "block_id": "p0010-b0002",
            "page_number": 10,
            "type": "toc_entry",
            "plain_text": "IV.—E. B. Havell on Craftsmanship and Culture.",
        },
        {
            "block_id": "p0010-b0003",
            "page_number": 10,
            "type": "toc_entry",
            "plain_text": "V.—E. B. Havell on Official Suppression.",
        },
        {
            "block_id": "p0011-b0001",
            "page_number": 11,
            "type": "heading",
            "plain_text": "FOREWORD.",
            "bbox": [270, 170, 650, 200],
        },
        {"block_id": "p0011-b0002", "page_number": 11, "type": "body", "plain_text": "Foreword prose."},
        {
            "block_id": "p0023-b0001",
            "page_number": 23,
            "type": "heading",
            "plain_text": "CHAPTER I.",
            "bbox": [328, 175, 548, 200],
        },
        {
            "block_id": "p0023-b0002",
            "page_number": 23,
            "type": "heading",
            "plain_text": "The Village Craftsman.",
            "bbox": [238, 224, 639, 242],
        },
        {"block_id": "p0023-b0003", "page_number": 23, "type": "body", "plain_text": "Chapter I prose."},
        {
            "block_id": "p0130-b0001",
            "page_number": 130,
            "type": "heading",
            "plain_text": "APPENDIX IV.",
            "bbox": [350, 120, 650, 150],
        },
        {
            "block_id": "p0130-b0002",
            "page_number": 130,
            "type": "heading",
            "plain_text": "E. B. HAVELL ON CRAFTSMANSHIP AND CULTURE.",
            "bbox": [180, 160, 820, 190],
        },
        {"block_id": "p0130-b0003", "page_number": 130, "type": "body", "plain_text": "Appendix IV prose."},
        # Repeated same-code header on next page must NOT split:
        {
            "block_id": "p0131-b0000",
            "page_number": 131,
            "type": "heading",
            "plain_text": "APPENDIX IV.",
            "bbox": [400, 45, 600, 65],
        },
        # Consecutive 1-page appendix immediately after p. 130 MUST split:
        {
            "block_id": "p0131-b0001",
            "page_number": 131,
            "type": "heading",
            "plain_text": "APPENDIX V.",
            "bbox": [350, 120, 650, 150],
        },
        {
            "block_id": "p0131-b0002",
            "page_number": 131,
            "type": "heading",
            "plain_text": "E. B. HAVELL ON OFFICIAL SUPPRESSION.",
            "bbox": [180, 160, 820, 190],
        },
        {"block_id": "p0131-b0003", "page_number": 131, "type": "body", "plain_text": "Appendix V prose."},
    ]
    folios = {11: "v", 23: "1", 130: "108", 131: "109"}
    specs = _resolve_toc_anchored_specs(blocks, folios, page_count=131)
    assert specs is not None
    titles = [s["title"] for s in specs]
    assert any("FOREWORD" in t.upper() for t in titles), titles
    assert any("APPENDIX IV" in t.upper() for t in titles), titles
    assert any("APPENDIX V" in t.upper() for t in titles), titles
    assert sum(1 for t in titles if "APPENDIX IV" in t.upper()) == 1, titles

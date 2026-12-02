"""Compiler tests for margin-note stitches, multi-line GFM table cells, and portal datasets atlas."""

from __future__ import annotations

import csv
from pathlib import Path

from akshara.compiler.library_staging import compile_all_formats
from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from tests.conftest import setup_mini_repo


def test_same_page_cut_in_margin_note_stitches_mid_sentence_paragraph(tmp_path: Path) -> None:
    from akshara.compiler.book_ast import build_book_ast

    repo = setup_mini_repo(tmp_path)
    cfg = BookConfig(
        book_id="ranade-mini",
        title="Introduction to the Peishwa's Diaries",
        authors=["Mahadev Govind Ranade"],
        publication_year=1900,
        collection="indian-economic-history",
        language="en",
        declared_scripts=["latin"],
    )
    cfg.save(paths=repo)
    envelope = {
        "version": "block-ir-v2",
        "book_id": "ranade-mini",
        "run_id": "canon-v1",
        "source_pdf_sha256": "b" * 64,
        "page_count": 1,
        "pages": [
            {
                "page_number": 1,
                "status": "extracted",
                "printed_folio": "19",
                "page_orientation": "upright",
                "source_page_sha256": "1" * 64,
                "warning_codes": [],
                "provenance": {"provider": "gemini", "model": "gemini-3.8-flash"},
            }
        ],
        "blocks": [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "body",
                "bbox": [80, 100, 900, 300],
                "tagged_text": "The people had ample resources. Besides granting remis-",
                "plain_text": "The people had ample resources. Besides granting remis-",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0002",
                "page_number": 1,
                "reading_order": 2,
                "type": "margin_note",
                "bbox": [60, 320, 220, 370],
                "tagged_text": "<i>Tagai advances.</i>",
                "plain_text": "Tagai advances.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0003",
                "page_number": 1,
                "reading_order": 3,
                "type": "body",
                "bbox": [240, 315, 900, 480],
                "tagged_text": "sions, for seeds or improvemets the Government made Tagai grants.",
                "plain_text": "sions, for seeds or improvemets the Government made Tagai grants.",
                "style_spans": [],
            },
        ],
    }
    ast = build_book_ast(cfg, envelope, paths=repo)
    paras = [n for n in ast["sections"][0]["nodes"] if n["kind"] == "paragraph"]
    assert len(paras) == 1
    assert "Besides granting remissions, for seeds or improvemets" in paras[0]["tagged_text"]
    assert paras[0]["block_ids"] == ["p0001-b0001", "p0001-b0003"]
    assert len(paras[0]["margin_notes"]) == 1


def test_multiline_table_cells_dehyphenate_and_never_split_gfm_markdown(tmp_path: Path) -> None:
    from akshara.compiler.book_ast import _build_ast_table_cells
    from akshara.compiler.render_markdown import _table_to_markdown
    from akshara.extraction.line_wraps import count_corpus_usage

    prose_blocks = [
        {"plain_text": "Exports from the Province to the Straits Settlements, United Kingdom, and French Indo-China."},
        {"plain_text": "Regulations governing Opium-smoking preparations in each province."},
    ]
    j_cnt, h_cnt = count_corpus_usage(prose_blocks)

    header_blk = {
        "block_id": "p0027-b0002",
        "page_number": 27,
        "type": "table_row",
        "table_role": "header",
        "cells": [
            {"text": "Province."},
            {"text": "Straits\nSettle-\nments."},
            {"text": "United\nKing-\ndom."},
            {"text": "Mau-\nritius."},
            {"text": "French\nIndo-\nChina."},
            {"text": "<sc>Limit of Opium-\nsmoking Preparations.</sc>"},
        ],
    }
    body_blk = {
        "block_id": "p0027-b0003",
        "page_number": 27,
        "type": "table_row",
        "table_role": "data",
        "cells": [
            {"text": "North-West Frontier Pro-\nvince"},
            {"text": "1,835"},
            {"text": "199"},
            {"text": "65"},
            {"text": "2,035"},
            {"text": "1/2"},
        ],
    }

    h_cells = _build_ast_table_cells(
        header_blk, [], {}, {}, set(), {}, [], cell_joined_counts=j_cnt, cell_hyphen_counts=h_cnt
    )
    b_cells = _build_ast_table_cells(
        body_blk, [], {}, {}, set(), {}, [], cell_joined_counts=j_cnt, cell_hyphen_counts=h_cnt
    )

    assert [c["plain_text"] for c in h_cells] == [
        "Province.",
        "Straits Settlements.",
        "United Kingdom.",
        "Mauritius.",
        "French Indo-China.",
        "Limit of Opium-smoking Preparations.",
    ]
    assert b_cells[0]["plain_text"] == "North-West Frontier Province"

    md_table = _table_to_markdown(
        {
            "caption": "Exports of\nOpium.",
            "column_count": 6,
            "header_rows": [{"role": "header", "cells": h_cells}],
            "body_rows": [{"role": "data", "cells": b_cells}],
        }
    )
    pipe_lines = [ln for ln in md_table.splitlines() if ln.startswith("|")]
    assert len(pipe_lines) == 3  # header + separator + 1 unbroken body row
    assert "| North-West Frontier Province | 1,835 | 199 | 65 | 2,035 | 1/2 |" in pipe_lines


def test_collection_portal_and_cross_book_tables_atlas(tmp_path: Path) -> None:
    import json

    repo = setup_mini_repo(tmp_path)
    book_id = "early-history-tea-industry"
    BookConfig(
        book_id=book_id,
        title="Early History of the Tea Industry",
        authors=["Harold H. Mann"],
        publication_year=1918,
        collection="indian-economic-history",
        language="en",
        declared_scripts=["latin"],
        archive_id="cu31924013772441",
        active_run_id="run-v1",
        subjects=["Tea Industry"],
        regions=["Assam"],
        period_covered="1815-1856",
    ).save(paths=repo)

    run_dir = repo.run_dir(book_id, "run-v1", kind="canonical")
    (run_dir / "ir").mkdir(parents=True, exist_ok=True)
    envelope = {
        "version": "block-ir-v2",
        "book_id": book_id,
        "run_id": "run-v1",
        "source_pdf_sha256": "a" * 64,
        "page_count": 1,
        "pages": [
            {
                "page_number": 1,
                "status": "extracted",
                "source_page_sha256": "p" * 64,
                "printed_folio": "1",
                "page_kind_hint": "chapter_opening",
            }
        ],
        "blocks": [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "heading",
                "heading_level": 1,
                "bbox": [100, 100, 900, 160],
                "tagged_text": "CHAPTER I.",
                "plain_text": "CHAPTER I.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0002",
                "page_number": 1,
                "reading_order": 2,
                "type": "table_caption",
                "bbox": [100, 200, 900, 240],
                "tagged_text": "Assam Tea Output.",
                "plain_text": "Assam Tea Output.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0003",
                "page_number": 1,
                "reading_order": 3,
                "type": "table_row",
                "table_role": "header",
                "bbox": [100, 250, 900, 290],
                "tagged_text": "Year. | Crop (lbs.)",
                "plain_text": "Year. | Crop (lbs.)",
                "style_spans": [],
                "cells": [{"text": "Year."}, {"text": "Crop (lbs.)"}],
            },
            {
                "block_id": "p0001-b0004",
                "page_number": 1,
                "reading_order": 4,
                "type": "table_row",
                "table_role": "data",
                "bbox": [100, 300, 900, 340],
                "tagged_text": "1853 | 366,687",
                "plain_text": "1853 | 366,687",
                "style_spans": [],
                "cells": [{"text": "1853"}, {"text": "366,687"}],
            },
        ],
    }
    atomic_write_json(run_dir / "ir" / "blocks.json", envelope)
    compile_all_formats(book_id, paths=repo)

    # compile_all_formats automatically builds collection shelf, tables atlas, unified tidy CSVs, & master library index
    assert (repo.library_dir / "index.html").is_file()
    coll_dir = repo.library_dir / "indian-economic-history"
    assert (coll_dir / "index.html").is_file()
    atlas = json.loads((coll_dir / "tables_atlas.json").read_text(encoding="utf-8"))
    assert len(atlas["tables"]) == 1
    assert atlas["tables"][0]["caption"] == "Assam Tea Output."
    assert atlas["tables"][0]["units"] == ["lbs"]

    all_tidy = list(
        csv.DictReader((coll_dir / "datasets" / "all_observations.tidy.csv").read_text(encoding="utf-8").splitlines())
    )
    assert len(all_tidy) == 1
    assert float(all_tidy[0]["value_numeric"]) == 366687.0
    assert all_tidy[0]["book_id"] == book_id

    book_web = (coll_dir / book_id / "web" / "index.html").read_text(encoding="utf-8")
    assert 'href="../../index.html"' in book_web

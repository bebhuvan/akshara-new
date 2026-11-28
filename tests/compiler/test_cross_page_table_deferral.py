"""Tests for deferring full-page and bottom-of-page floating tables that interrupt a sentence."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from akshara.compiler.book_ast import build_book_ast
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.validation.assembly_integrity import find_paragraphs_split_by_table


def _multi_page_book(
    tmp_path: Path, page_nums: list[int], blocks: list[dict[str, Any]]
) -> tuple[BookConfig, dict[str, Any], RepoPaths]:
    (tmp_path / "collections").mkdir(parents=True, exist_ok=True)
    (tmp_path / "books" / "demo-book").mkdir(parents=True, exist_ok=True)
    (tmp_path / "schemas").mkdir(parents=True, exist_ok=True)
    for schema_file in RepoPaths.from_root().schemas_dir.glob("*.json"):
        (tmp_path / "schemas" / schema_file.name).write_text(schema_file.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "collections" / "demo-col.toml").write_text(
        'slug = "demo-col"\ntitle = "Demo"\nsubtitle = "Test"\n[publishing]\ncover_palette = "burgundy_ledger"\n',
        encoding="utf-8",
    )
    (tmp_path / "books" / "demo-book" / "book.toml").write_text(
        'book_id = "demo-book"\ncollection = "demo-col"\ntitle = "Demo Book"\nauthors = ["A"]\n'
        'publication_year = 1907\nlanguage = "en"\ndeclared_scripts = ["Latin"]\n',
        encoding="utf-8",
    )
    repo = RepoPaths.from_root(tmp_path)
    pages = [
        {
            "page_number": n,
            "status": "extracted",
            "printed_folio": str(n),
            "page_orientation": "upright",
            "warning_codes": [],
            "source_page_sha256": f"{n:02d}" * 32,
            "provenance": {},
        }
        for n in page_nums
    ]
    for i, blk in enumerate(blocks, start=1):
        blk.setdefault("reading_order", i)
        blk.setdefault("plain_text", blk["tagged_text"])
        blk.setdefault("style_spans", [])
    envelope = {
        "version": "block-ir-v2",
        "book_id": "demo-book",
        "run_id": "t",
        "page_count": len(page_nums),
        "pages": pages,
        "blocks": blocks,
    }
    return BookConfig.load("demo-book", paths=repo), envelope, repo


def _table_rows(pnum: int) -> list[dict[str, Any]]:
    return [
        {
            "block_id": f"p{pnum:04d}-b0001",
            "page_number": pnum,
            "type": "table_row",
            "table_role": "header",
            "bbox": [100, 120, 900, 180],
            "tagged_text": "Year | Chests",
            "cells": [{"text": "Year"}, {"text": "Chests"}],
        },
        {
            "block_id": f"p{pnum:04d}-b0002",
            "page_number": pnum,
            "type": "table_row",
            "table_role": "data",
            "bbox": [100, 190, 900, 250],
            "tagged_text": "1918 | 120",
            "cells": [{"text": "1918"}, {"text": "120"}],
        },
    ]


def test_full_page_table_leaf_does_not_split_sentence(tmp_path: Path) -> None:
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [200, 80, 800, 110],
            "tagged_text": "CHAPTER I.",
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "type": "body",
            "bbox": [100, 140, 900, 850],
            "tagged_text": "The exports towards the end of the war represent medicinal needs",
        },
        *_table_rows(2),
        {
            "block_id": "p0003-b0001",
            "page_number": 3,
            "type": "body",
            "bbox": [100, 140, 900, 400],
            "tagged_text": "caused by the war. At a later stage shipments declined.",
        },
    ]
    book, env, repo = _multi_page_book(tmp_path, [1, 2, 3], blocks)
    ast_doc = build_book_ast(book, env, paths=repo)
    assert find_paragraphs_split_by_table(ast_doc) == []
    kinds = [n["kind"] for n in ast_doc["sections"][0]["nodes"] if n["kind"] != "page_anchor"]
    assert kinds == ["heading", "paragraph", "table"], kinds
    assert ast_doc["sections"][0]["nodes"][2]["block_ids"] == ["p0001-b0002", "p0003-b0001"]


def test_multi_page_table_and_blank_leaf_do_not_split_sentence(tmp_path: Path) -> None:
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [200, 80, 800, 110],
            "tagged_text": "CHAPTER II.",
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "type": "body",
            "bbox": [100, 140, 900, 850],
            "tagged_text": "He shewed that his cattle pay nothing,",
        },
        *_table_rows(2),
        {
            "block_id": "p0004-b0001",
            "page_number": 4,
            "type": "body",
            "bbox": [100, 140, 900, 400],
            "tagged_text": "that his other stock is of little value.",
        },
    ]
    book, env, repo = _multi_page_book(tmp_path, [1, 2, 3, 4], blocks)
    ast_doc = build_book_ast(book, env, paths=repo)
    assert find_paragraphs_split_by_table(ast_doc) == []
    kinds = [n["kind"] for n in ast_doc["sections"][0]["nodes"] if n["kind"] != "page_anchor"]
    assert kinds == ["heading", "paragraph", "table"], kinds


def test_bottom_of_page_table_defers_across_page_turn(tmp_path: Path) -> None:
    trows = _table_rows(1)
    trows[0]["block_id"] = "p0001-b0003"
    trows[1]["block_id"] = "p0001-b0004"
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [200, 80, 800, 110],
            "tagged_text": "CHAPTER III.",
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "type": "body",
            "bbox": [100, 140, 900, 450],
            "tagged_text": "The tables afford a review of the death-rates recorded",
        },
        *trows,
        {
            "block_id": "p0002-b0001",
            "page_number": 2,
            "type": "body",
            "bbox": [100, 140, 900, 400],
            "tagged_text": "in each Province during the twenty years.",
        },
    ]
    book, env, repo = _multi_page_book(tmp_path, [1, 2], blocks)
    ast_doc = build_book_ast(book, env, paths=repo)
    assert find_paragraphs_split_by_table(ast_doc) == []
    kinds = [n["kind"] for n in ast_doc["sections"][0]["nodes"] if n["kind"] != "page_anchor"]
    assert kinds == ["heading", "paragraph", "table"], kinds


def test_table_intro_colon_dash_and_complete_stop_leave_table_in_place(tmp_path: Path) -> None:
    blocks_colon = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [200, 80, 800, 110],
            "tagged_text": "CHAPTER IV.",
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "type": "body",
            "bbox": [100, 140, 900, 850],
            "tagged_text": "The returns are as follows:—",
        },
        *_table_rows(2),
        {
            "block_id": "p0003-b0001",
            "page_number": 3,
            "type": "body",
            "bbox": [100, 140, 900, 400],
            "tagged_text": "total shipments rose markedly.",
        },
    ]
    b1, e1, r1 = _multi_page_book(tmp_path / "c1", [1, 2, 3], blocks_colon)
    k1 = [n["kind"] for n in build_book_ast(b1, e1, paths=r1)["sections"][0]["nodes"] if n["kind"] != "page_anchor"]
    assert k1 == ["heading", "paragraph", "table", "paragraph"], k1

    blocks_stop = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [200, 80, 800, 110],
            "tagged_text": "CHAPTER V.",
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "type": "body",
            "bbox": [100, 140, 900, 850],
            "tagged_text": "Shipments closed in 1918.",
        },
        *_table_rows(2),
        {
            "block_id": "p0003-b0001",
            "page_number": 3,
            "type": "body",
            "bbox": [100, 140, 900, 400],
            "tagged_text": "Further exports began later.",
        },
    ]
    b2, e2, r2 = _multi_page_book(tmp_path / "c2", [1, 2, 3], blocks_stop)
    k2 = [n["kind"] for n in build_book_ast(b2, e2, paths=r2)["sections"][0]["nodes"] if n["kind"] != "page_anchor"]
    assert k2 == ["heading", "paragraph", "table", "paragraph"], k2


def test_heading_after_table_prevents_cross_page_join(tmp_path: Path) -> None:
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [200, 80, 800, 110],
            "tagged_text": "CHAPTER VI.",
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "type": "body",
            "bbox": [100, 140, 900, 850],
            "tagged_text": "The exports represent medicinal needs",
        },
        *_table_rows(2),
        {
            "block_id": "p0003-b0001",
            "page_number": 3,
            "type": "heading",
            "heading_level": 2,
            "bbox": [200, 80, 800, 110],
            "tagged_text": "Notes",
        },
        {
            "block_id": "p0003-b0002",
            "page_number": 3,
            "type": "body",
            "bbox": [100, 140, 900, 400],
            "tagged_text": "caused by the war.",
        },
    ]
    book, env, repo = _multi_page_book(tmp_path, [1, 2, 3], blocks)
    kinds = [
        n["kind"] for n in build_book_ast(book, env, paths=repo)["sections"][0]["nodes"] if n["kind"] != "page_anchor"
    ]
    assert kinds == ["heading", "paragraph", "table", "heading", "paragraph"], kinds

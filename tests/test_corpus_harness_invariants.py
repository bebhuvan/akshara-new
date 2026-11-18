from __future__ import annotations

import shutil
from collections import Counter
from pathlib import Path

from akshara.compiler.book_ast import _resolve_toc_anchored_specs, build_book_ast
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.core.tags import parse_tagged_text
from akshara.extraction.line_wraps import _judge_pair, resolve_book_line_wraps
from akshara.extraction.normalize import (
    _split_folded_stub_subheaders,
    _strip_stub_grouping_braces,
    is_binder_signature,
)
from akshara.proofing.corrections import _normalize_ir_block_orthography


def _setup_mini_repo(tmp_path: Path) -> RepoPaths:
    src_root = Path(__file__).resolve().parents[1]
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(src_root / sub, tmp_path / sub)
    return RepoPaths.from_root(tmp_path)


def test_h1_inline_tag_coalescing_and_ir_refresh() -> None:
    tagged_i, plain_i, spans_i = parse_tagged_text("<i>one-half of the net produce</i>\n<i>of the soil</i>")
    assert tagged_i == "<i>one-half of the net produce\nof the soil</i>"
    assert plain_i == "one-half of the net produce\nof the soil"
    assert len(spans_i) == 1 and spans_i[0].style == "italic"

    tagged_b, _, spans_b = parse_tagged_text("<b>First line</b> <b>second line</b>")
    assert tagged_b == "<b>First line second line</b>"
    assert len(spans_b) == 1 and spans_b[0].style == "bold"

    tagged_sc, _, spans_sc = parse_tagged_text("<sc>Dadabhai</sc> <sc>Naoroji</sc>")
    assert tagged_sc == "<sc>Dadabhai Naoroji</sc>"
    assert len(spans_sc) == 1 and spans_sc[0].style == "small_caps"

    tagged_sup, _, spans_sup = parse_tagged_text("<sup>1</sup><sup>2</sup>")
    assert tagged_sup == "<sup>1</sup><sup>2</sup>"
    assert len(spans_sup) == 2

    tagged_unc, _, spans_unc = parse_tagged_text("<unclear>foo</unclear><unclear>bar</unclear>")
    assert tagged_unc == "<unclear>foo</unclear><unclear>bar</unclear>"
    assert len(spans_unc) == 2

    tagged_nested, plain_nested, _ = parse_tagged_text("<i>foo <b>bar</b></i><i> baz</i>")
    assert plain_nested == "foo bar baz"
    assert tagged_nested == "<i>foo <b>bar</b> baz</i>"

    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "type": "body",
            "tagged_text": "<i>alpha</i> <i>beta</i>",
            "plain_text": "alpha beta",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "type": "table_row",
            "tagged_text": "<sc>A</sc> <sc>B</sc> | 10",
            "plain_text": "A B | 10",
            "cells": [
                {"text": "<sc>A</sc> <sc>B</sc>", "tagged_text": "<sc>A</sc> <sc>B</sc>", "plain_text": "A B"},
                {"text": "10", "tagged_text": "10", "plain_text": "10"},
            ],
        },
    ]
    refreshed = _normalize_ir_block_orthography(blocks)
    assert refreshed[0]["tagged_text"] == "<i>alpha beta</i>"
    assert refreshed[0]["plain_text"] == "alpha beta"
    assert refreshed[1]["cells"][0]["text"] == "<sc>A B</sc>"
    assert refreshed[1]["cells"][0]["tagged_text"] == "<sc>A B</sc>"
    assert refreshed[1]["cells"][0]["plain_text"] == "A B"


def test_h2_line_wrap_and_cross_page_hyphenation(tmp_path: Path) -> None:
    empty_j: Counter[str] = Counter()
    empty_h: Counter[str] = Counter()

    join_cases = [
        ("re", "printed"),
        ("un", "known"),
        ("pre", "pared"),
        ("pro", "vided"),
        ("ex", "pense"),
        ("sub", "ject"),
        ("inter", "nal"),
        ("trans", "ferred"),
        ("under", "taken"),
        ("over", "whelmed"),
        ("co", "lumn"),
        ("to", "wards"),
        ("in", "come"),
        ("Gelder", "land"),
        ("earthen", "ware"),
        ("sepa", "rate"),
    ]
    for left, right in join_cases:
        verdict, basis = _judge_pair(left, right, empty_j, empty_h)
        assert verdict == "join", f"Expected join for {left}-{right}, got {(verdict, basis)}"

    retain_cases = [
        ("to", "day"),
        ("to", "morrow"),
        ("to", "night"),
        ("co", "operate"),
        ("re", "elect"),
        ("pre", "eminent"),
        ("al", "Biruni"),
        ("Mirat", "i"),
        ("field", "force"),
    ]
    for left, right in retain_cases:
        verdict, basis = _judge_pair(left, right, empty_j, empty_h)
        assert verdict == "keep", f"Expected keep for {left}-{right}, got {(verdict, basis)}"

    book_j: Counter[str] = Counter({"water": 5, "salt": 3, "land": 3, **{f"tok{i}": 1 for i in range(45)}})
    book_h: Counter[str] = Counter({"salt-rate": 1, "land-rate": 1})
    assert _judge_pair("water", "rate", book_j, book_h) == ("keep", "corpus_compound_head_family")
    assert _judge_pair("sepa", "rate", book_j, book_h)[0] == "join"

    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "bbox": [80, 100, 900, 300],
            "tagged_text": "The fieldforce marched west before dawn.",
            "plain_text": "The fieldforce marched west before dawn.",
            "style_spans": [],
        }
    ]
    prior = [{"block_id": "p0001-b0001", "page_number": 1, "left": "field", "right": "force", "verdict": "join"}]
    resolved, _ = resolve_book_line_wraps(blocks, prior_wrap_sites=prior)
    assert "field-force" in resolved[0]["plain_text"]

    repo = _setup_mini_repo(tmp_path)
    cfg = BookConfig(
        book_id="cross-page-mini",
        title="Cross Page Test",
        authors=["Test Author"],
        publication_year=1880,
        collection="indian-economic-history",
        language="en",
        declared_scripts=["latin"],
    )
    cfg.save(paths=repo)

    def _make_env(prev_text: str, next_text: str) -> dict:
        return {
            "version": "block-ir-v2",
            "book_id": "cross-page-mini",
            "run_id": "canon-v1",
            "source_pdf_sha256": "a" * 64,
            "page_count": 2,
            "pages": [
                {
                    "page_number": 1,
                    "status": "extracted",
                    "printed_folio": "1",
                    "page_orientation": "upright",
                    "source_page_sha256": "1" * 64,
                    "warning_codes": [],
                    "provenance": {"provider": "gemini", "model": "gemini-3.8-flash"},
                },
                {
                    "page_number": 2,
                    "status": "extracted",
                    "printed_folio": "2",
                    "page_orientation": "upright",
                    "source_page_sha256": "2" * 64,
                    "warning_codes": [],
                    "provenance": {"provider": "gemini", "model": "gemini-3.8-flash"},
                },
            ],
            "blocks": [
                {
                    "block_id": "p0001-b0001",
                    "page_number": 1,
                    "reading_order": 1,
                    "type": "heading",
                    "heading_level": 1,
                    "bbox": [100, 80, 800, 140],
                    "tagged_text": "CHAPTER I",
                    "plain_text": "CHAPTER I",
                    "style_spans": [],
                },
                {
                    "block_id": "p0001-b0002",
                    "page_number": 1,
                    "reading_order": 2,
                    "type": "body",
                    "bbox": [100, 160, 900, 900],
                    "tagged_text": prev_text,
                    "plain_text": prev_text,
                    "style_spans": [],
                },
                {
                    "block_id": "p0002-b0001",
                    "page_number": 2,
                    "reading_order": 1,
                    "type": "body",
                    "bbox": [100, 100, 900, 400],
                    "tagged_text": next_text,
                    "plain_text": next_text,
                    "style_spans": [],
                },
            ],
        }

    ast_join = build_book_ast(cfg, _make_env("The work was con-", "tinued here without interruption."), paths=repo)
    para_join = next(n for n in ast_join["sections"][0]["nodes"] if n["kind"] == "paragraph")
    assert "was continued [[FOLIO:2:2]] here" in para_join["tagged_text"]

    ast_keep = build_book_ast(
        cfg,
        _make_env("At Calcutta the Governor-", "General spoke before Council."),
        continuation_decisions={"0001_0002": {"prose_join": {"verdict": "join_same_paragraph"}}},
        paths=repo,
    )
    para_keep = next(n for n in ast_keep["sections"][0]["nodes"] if n["kind"] == "paragraph")
    assert "Governor-General [[FOLIO:2:2]] spoke" in para_keep["tagged_text"]


def test_h3_normalization_guards() -> None:
    assert is_binder_signature("C", page_number=12) is True
    assert is_binder_signature("C", page_number=120) is False

    assert _strip_stub_grouping_braces("Europeans }\nEurasians") == "Europeans\nEurasians"
    assert _strip_stub_grouping_braces(r"$\frac{1}{2}$") == r"$\frac{1}{2}$"
    assert _strip_stub_grouping_braces("<formula>{x}</formula>") == "<formula>{x}</formula>"

    unsplit = _split_folded_stub_subheaders(
        [
            {
                "block_id": "p0010-b0001",
                "page_number": 10,
                "type": "table_row",
                "table_role": "data",
                "cells": [
                    {
                        "text": "[Including Military Officers: 5\nCivilians",
                        "plain_text": "[Including Military Officers: 5\nCivilians",
                    },
                    {"text": "10\n20", "plain_text": "10\n20"},
                    {"text": "30\n40", "plain_text": "30\n40"},
                ],
            }
        ]
    )
    assert len(unsplit) == 1
    assert unsplit[0]["table_role"] == "data"

    split = _split_folded_stub_subheaders(
        [
            {
                "block_id": "p0011-b0001",
                "page_number": 11,
                "type": "table_row",
                "table_role": "data",
                "cells": [
                    {"text": "(<i>a</i>) Pensd. :\nEuropeans", "plain_text": "(a) Pensd. :\nEuropeans"},
                    {"text": "\n20", "plain_text": "\n20"},
                    {"text": "\n30", "plain_text": "\n30"},
                ],
            }
        ]
    )
    assert len(split) == 2
    assert split[0]["table_role"] == "subheader"
    assert split[1]["table_role"] == "data"


def test_h4_toc_and_section_slicing_invariants() -> None:
    def _blk(bid: str, p: int, btype: str, text: str, level: int = 2) -> dict:
        out = {
            "block_id": bid,
            "page_number": p,
            "type": btype,
            "plain_text": text,
            "tagged_text": text,
        }
        if btype == "heading":
            out["heading_level"] = level
        return out

    # Case 1: Smith `I. 1. Introduction` normalization + Rammohun pre-CONTENTS `PRELIMINARY REMARKS.`
    smith_blocks = [
        _blk("p0002-b0001", 2, "heading", "PRELIMINARY REMARKS.", level=1),
        _blk("p0002-b0002", 2, "body", "Prefatory observations on revenues and tenures."),
        _blk("p0004-b0001", 4, "heading", "CONTENTS", level=1),
        _blk("p0004-b0002", 4, "toc_entry", "I. 1. Introduction ... 1"),
        _blk("p0004-b0003", 4, "toc_entry", "2. The Sources of Indian History ... 9"),
        _blk("p0004-b0004", 4, "toc_entry", "II. Alexander's Indian Campaign ... 20"),
        _blk("p0004-b0005", 4, "toc_entry", "III. Chandragupta and Bindusara ... 30"),
        _blk("p0004-b0006", 4, "toc_entry", "IV. Asoka Maurya ... 40"),
        _blk("p0006-b0001", 6, "heading", "CHAPTER I", level=1),
        _blk("p0006-b0002", 6, "heading", "I. INTRODUCTION", level=2),
        _blk("p0014-b0001", 14, "body", "Sources narrative."),
        _blk("p0025-b0001", 25, "heading", "CHAPTER II", level=1),
        _blk("p0025-b0002", 25, "heading", "II. ALEXANDER'S INDIAN CAMPAIGN", level=2),
        _blk("p0035-b0001", 35, "heading", "CHAPTER III", level=1),
        _blk("p0035-b0002", 35, "heading", "III. CHANDRAGUPTA AND BINDUSARA", level=2),
        _blk("p0045-b0001", 45, "heading", "CHAPTER IV", level=1),
        _blk("p0045-b0002", 45, "heading", "IV. ASOKA MAURYA", level=2),
    ]
    smith_folios = {2: "ii", 4: "iv", 6: "1", 14: "9", 25: "20", 35: "30", 45: "40"}
    specs_smith = _resolve_toc_anchored_specs(smith_blocks, smith_folios, page_count=50)
    assert specs_smith is not None
    titles_smith = [s["title"] for s in specs_smith]
    assert any("PRELIMINARY REMARKS" in t.upper() for t in titles_smith)
    assert not any("The Sources of Indian History" in t for t in titles_smith)
    assert any("Introduction" in t and "I. 1." not in t for t in titles_smith)

    # Case 2: Naoroji post-CONTENTS `BIOGRAPHICAL SKETCH`, `CHAPTER IV` + `I.—` guard, and `(2)` lookaround at target_p - 3
    naoroji_blocks = [
        _blk("p0003-b0001", 3, "heading", "CONTENTS.", level=1),
        _blk("p0003-b0002", 3, "heading", "CHAPTER IV.", level=1),
        _blk("p0003-b0003", 3, "toc_entry", "I.—India's Interest in the General Election ... 10"),
        _blk("p0003-b0004", 3, "toc_entry", "II.—Grant Duff's Views (1) ... 20"),
        _blk("p0003-b0005", 3, "toc_entry", "„ „ (2) ... 30"),
        _blk("p0005-b0001", 5, "heading", "BIOGRAPHICAL SKETCH", level=1),
        _blk("p0005-b0002", 5, "body", "Sketch text."),
        _blk("p0010-b0001", 10, "heading", "CHAPTER IV.", level=1),
        _blk("p0010-b0002", 10, "heading", "I.", level=2),
        _blk("p0010-b0003", 10, "heading", "INDIA'S INTEREST IN THE GENERAL ELECTION.", level=2),
        _blk("p0010-b0004", 10, "body", "Naoroji proposed candidates in Bombay."),
        _blk("p0020-b0001", 20, "heading", "II.", level=2),
        _blk("p0020-b0002", 20, "heading", "GRANT DUFF'S VIEWS.", level=2),
        _blk("p0020-b0003", 20, "body", "In his first article Sir Grant Duff asserted..."),
        _blk("p0027-b0001", 27, "body", "Dadabhai Naoroji."),
        _blk("p0027-b0002", 27, "heading", "2", level=2),
        _blk("p0027-b0003", 27, "body", "I shall now consider trade and bullion."),
        _blk("p0030-b0001", 30, "body", "land as part of interest paid."),
    ]
    naoroji_folios = {3: "iii", 5: "v", 10: "10", 20: "20", 27: "27", 30: "30"}
    specs_naoroji = _resolve_toc_anchored_specs(naoroji_blocks, naoroji_folios, page_count=35)
    assert specs_naoroji is not None
    titles_naoroji = [s["title"] for s in specs_naoroji]
    assert any("BIOGRAPHICAL SKETCH" in t.upper() for t in titles_naoroji)
    assert any(t.startswith("I.—India's Interest") for t in titles_naoroji)
    assert not any("CHAPTER IV: I.—" in t for t in titles_naoroji)
    sec_gd2 = next(s for s in specs_naoroji if "(2)" in s["title"])
    assert sec_gd2["start_page"] == 27

from __future__ import annotations

import shutil
from collections import Counter
from pathlib import Path

from akshara.compiler.book_ast import _resolve_toc_anchored_specs, build_book_ast
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.core.tags import extract_inline_markers, parse_tagged_text
from akshara.extraction.line_wraps import _judge_pair, resolve_book_line_wraps
from akshara.extraction.pipeline import _wire_has_cjk_token_leak
from akshara.extraction.normalize import (
    _split_folded_stub_subheaders,
    _strip_stub_grouping_braces,
    is_binder_signature,
)
from akshara.proofing.corrections import _normalize_ir_block_orthography
from akshara.validation.apparatus_and_integrity import validate_apparatus_and_integrity
from akshara.validation.scripts_and_orthography import validate_scripts_and_orthography
from akshara.validation.tables import totals_cells_materially_disagree, validate_tables


def _setup_mini_repo(tmp_path: Path) -> RepoPaths:
    src_root = RepoPaths.from_root().root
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


def test_h5_record_type_and_17c_ledger_invariants() -> None:
    # 1. Fused abbreviation+callout superscripts & inter-word precedence numerals
    tagged_f, _, _ = parse_tagged_text("y<sup>e2</sup> ffacto<sup>rs 3</sup>")
    assert tagged_f == "y<sup>e</sup><sup>2</sup> ffacto<sup>rs</sup><sup>3</sup>"
    assert extract_inline_markers(tagged_f) == ["e", "2", "rs", "3"]

    prec = (
        "Richarde<sup>1</sup> Cocks, Iohn <sup>2</sup> ffowler, William <sup>3</sup> Eaton, "
        "Edmund <sup>4</sup> Sayer, Robert <sup>5</sup> Wickham, Thomas <sup>6</sup> Barker, "
        "George <sup>7</sup> Peacock."
    )
    assert extract_inline_markers(prec) == ["1"]

    # 2. Marginal clause number suppression & two-column footnote set parity
    pages_app = [{"page_number": 10, "status": "extracted"}]
    blocks_app = [
        {
            "block_id": "p0010-b0001",
            "page_number": 10,
            "type": "margin_note",
            "tagged_text": "<sup>3</sup> A third reason.",
            "plain_text": "3 A third reason.",
        },
        {
            "block_id": "p0010-b0002",
            "page_number": 10,
            "type": "body",
            "tagged_text": "good<sup>2</sup> shipps<sup>2</sup> and<sup>1</sup> men<sup>3</sup>.",
            "plain_text": "good2 shipps2 and1 men3.",
        },
        {
            "block_id": "p0010-b0003",
            "page_number": 10,
            "type": "footnote",
            "note_label": "1",
            "tagged_text": "<sup>1</sup> Note one.",
            "plain_text": "1 Note one.",
        },
        {
            "block_id": "p0010-b0004",
            "page_number": 10,
            "type": "footnote",
            "note_label": "3",
            "tagged_text": "<sup>3</sup> Note three.",
            "plain_text": "3 Note three.",
        },
        {
            "block_id": "p0010-b0005",
            "page_number": 10,
            "type": "footnote",
            "note_label": "2",
            "tagged_text": "<sup>2</sup> Note two.",
            "plain_text": "2 Note two.",
        },
    ]
    assert not any(
        it.category == "footnote_marker_mismatch" for it in validate_apparatus_and_integrity(pages_app, blocks_app)
    )

    # 3. 17th-c. compound currencies, Deduct negation, cumulative subtotals, and blind-strip tags
    def _trow(bid: str, role: str, vals: list[str]) -> dict:
        return {
            "block_id": bid,
            "page_number": int(bid[1:5]),
            "type": "table_row",
            "table_role": role,
            "cells": [{"text": v, "plain_text": v, "colspan": 1, "rowspan": 1} for v in vals],
        }

    zer_rows = [
        _trow("p0005-b0001", "header", ["", "Zer.", "lāris.", "reis."]),
        _trow("p0005-b0002", "data", ["Item A", "1,953", "1", "40"]),
        _trow("p0005-b0003", "data", ["Item B", "11,741", "0", "11"]),
        _trow("p0005-b0004", "subtotal", ["", "13,694", "1", "51"]),
        _trow("p0005-b0005", "data", ["<i>Deduct</i> allowance", "1,773", "2", "0"]),
        _trow("p0005-b0006", "total", ["", "11,920", "2", "51<sup>5</sup>"]),
    ]
    assert validate_tables(zer_rows) == []

    pag_rows = [
        _trow("p0006-b0001", "header", ["", "Pag.", "fan.", "cash."]),
        _trow("p0006-b0002", "data", ["Custom", "346.", "0.", "6<fraction><sup>1</sup>/<sub>4</sub></fraction>"]),
        _trow("p0006-b0003", "data", ["Salaries", "1,359.", "11.", "3<fraction><sup>7</sup>/<sub>16</sub></fraction>"]),
        _trow("p0006-b0004", "total", ["", "1705.", "12.", "0<fraction><sup>11</sup>/<sub>16</sub></fraction>"]),
    ]
    assert validate_tables(pag_rows) == []

    xs_rows = [
        _trow("p0007-b0001", "header", ["", "xs.", "laris.", "rees."]),
        _trow("p0007-b0002", "data", ["A", "9,300", "0", "40"]),
        _trow("p0007-b0003", "data", ["B", "16,620", "0", "58"]),
        _trow("p0007-b0004", "subtotal", ["", "25,920", "1", "18"]),
        _trow("p0007-b0005", "data", ["C", "9,550", "", ""]),
        _trow("p0007-b0006", "data", ["D", "38,400", "", ""]),
        _trow("p0007-b0007", "subtotal", ["", "xs. 47,950", "0", "00"]),
        _trow("p0007-b0008", "data", ["The summe of which is", "73,870", "1", "18"]),
        _trow("p0007-b0009", "data", ["More", "1,129", "1", "62"]),
        _trow("p0007-b0010", "total", ["Summe total", "75,000", "0", "00"]),
    ]
    assert validate_tables(xs_rows) == []

    assert not totals_cells_materially_disagree(
        ["", "1705.", "12.", "0<fraction>11/16</fraction>"],
        ["", "1705.", "12.", "0<sup>11</sup>/<sub>16</sub>"],
    )
    assert not totals_cells_materially_disagree(
        ["", "11,920", "2", "51<sup>5</sup>"],
        ["11,920", "2", "51 <sup>5</sup>"],
    )

    # 4. Paleographic Record-Type `ł` allowlist & non-Latin alphabetic leak detection
    ok_rt = validate_scripts_and_orthography(
        [{"page_number": 1, "block_id": "b1", "type": "body", "plain_text": "Wiłłm sent łres pticuł."}],
        declared_scripts=["Latin"],
    )
    assert not any(it.category == "script_anomaly" for it in ok_rt)
    for leaked in ("Ajan\u1955ā", "Iland\u1581", "advauncem\u1301"):
        bad = validate_scripts_and_orthography(
            [{"page_number": 1, "block_id": "b2", "type": "body", "plain_text": leaked}],
            declared_scripts=["Latin"],
        )
        assert any(it.category == "script_anomaly" for it in bad), leaked
        assert _wire_has_cjk_token_leak({"blocks": [{"text": leaked}]})


def test_h6_edition_taxonomy_and_provenance_tags(tmp_path: Path) -> None:
    import json

    from akshara.compiler.collection_portal import build_library_portals
    from akshara.compiler.render_web import render_web_edition
    from akshara.compiler.taxonomy import build_edition_taxonomy
    from akshara.core.atomic import atomic_write_json

    repo = _setup_mini_repo(tmp_path)
    book = BookConfig(
        book_id="english-factories-india-1665-1667-vol-12",
        title="The English Factories in India, 1665\u20131667",
        authors=["Sir William Foster"],
        publication_year=1925,
        collection="indian-economic-history",
        source_pdf="sources/english-factories-india-1665-1667-vol-12.originals.pdf",
        declared_scripts=["Latin", "Arabic"],
        active_run_id="g4-hydrogen-batch-v1",
        period_covered="1665-1667",
        regions=["Bombay", "Surat"],
        subjects=["factory_records", "bombay_transfer"],
        extraction_overrides={"reader_profile": "english_prose"},
    )
    envelope = {
        "pages": [
            {"page_number": 1, "status": "extracted", "provenance": {"model": "gemini-4-hydrogen"}},
            {"page_number": 2, "status": "extracted", "provenance": {"model": "gemini-4-hydrogen"}},
        ]
    }
    ast_stub = {
        "book_id": book.book_id,
        "run_id": book.active_run_id,
        "edition_tier": "community",
        "metadata": {
            "page_count": 2,
            "period_covered": book.period_covered,
            "regions": book.regions,
            "subjects": book.subjects,
            "declared_scripts": book.declared_scripts,
        },
        "sections": [
            {
                "section_id": "sec-01",
                "slug": "01-text",
                "kind": "chapter",
                "title": "Bombay Letters",
                "start_page": 1,
                "end_page": 2,
                "printed_start_folio": "1",
                "nodes": [
                    {
                        "kind": "paragraph",
                        "tagged_text": "Pāṇḍya " * 30,
                        "plain_text": "Pāṇḍya " * 30,
                        "margin_notes": [{"tagged_text": "Note"}],
                    },
                    {"kind": "index_entry", "tagged_text": "Bombay, 1", "plain_text": "Bombay, 1"},
                ],
                "footnotes": [{"note_id": f"fn-{i}", "label": str(i), "tagged_text": "x"} for i in range(1, 17)],
            }
        ],
        "tables_index": [{"table_id": f"tbl-{i:03d}", "start_page": 1, "end_page": 1} for i in range(1, 11)],
        "figures_index": [{"figure_id": "fig-001"}],
        "quality_summary": {
            "readiness": {
                "extracted_page_count": 2,
                "reread_page_count": 1,
                "machine_reread_page_count": 1,
                "human_verified_page_count": 0,
                "p1_proofed_page_count": 0,
            },
            "corrections": {"applied": 3},
            "review_items": [{"page_number": 1, "category": "table_total_mismatch", "severity": "review"}],
        },
    }

    tax = build_edition_taxonomy(book=book, envelope=envelope, ast_doc=ast_stub)
    assert tax["version"] == "taxonomy-v1"
    assert tax["tier"]["code"] == "community"
    assert tax["tier"]["label"] == "Community Edition"
    prov_labels = [t["label"] for t in tax["provenance_tags"]]
    assert "Read: Gemini 4 Hydrogen" in prov_labels
    assert "Source: Camera JP2 Originals" in prov_labels
    assert "Scan-Triaged: 3 fixes · 1 pp. checked" in prov_labels
    assert "Human Proofed: 0% (Machine + Scan-Crop Only)" in prov_labels
    assert "Tables: 0/10 Arithmetic-Checked" in prov_labels

    dip_labels = [t["label"] for t in tax["diplomatic_and_script_tags"]]
    assert "Diplomatic Orthography" in dip_labels
    assert "Script: Latin" in dip_labels
    assert "Script: Perso-Arabic" in dip_labels
    assert "IAST / Diacritics" in dip_labels
    assert "17th-c. Record Type" in dip_labels
    assert "Statistical Ledger" in dip_labels
    assert "Critical Apparatus" in dip_labels

    arch = tax["archival_tags"]
    assert arch["period_covered"] == "1665-1667"
    assert arch["regions"] == ["Bombay", "Surat"]
    assert arch["subjects"] == ["Factory Records", "Bombay Transfer"]
    assert "Linked Index" in arch["artifacts"]

    # Verified human pages flip the human-proofing tag honestly
    ast_human = json.loads(json.dumps(ast_stub))
    ast_human["edition_tier"] = "source_certified"
    ast_human["quality_summary"]["readiness"]["human_verified_page_count"] = 2
    tax_human = build_edition_taxonomy(book=book, envelope=envelope, ast_doc=ast_human)
    assert any(t["label"] == "Human Proofed: 2/2 pp. (100%)" for t in tax_human["provenance_tags"])

    # Web landing & portal HTML render taxonomy pills cleanly
    book.save(paths=repo)
    ed_root = repo.edition_dir(book.collection, book.book_id)
    ed_root.mkdir(parents=True, exist_ok=True)
    (ed_root / "EDITORIAL_NOTE.md").write_text("# Note\n", encoding="utf-8")
    ast_full = json.loads(json.dumps(ast_stub))
    ast_full.update(
        {
            "version": "book-ast-v2",
            "collection": book.collection,
            "metadata": {
                **ast_stub["metadata"],
                "title": book.title,
                "subtitle": "",
                "authors": book.authors,
                "publication_year": book.publication_year,
                "imprint": "Oxford",
                "language": "en",
                "archive_id": "b29352678_0002",
                "collection_title": "Indian Economic History",
                "taxonomy": tax,
            },
            "tables_index": [],
            "figures_index": [],
            "sections": [
                {
                    "section_id": "sec-01",
                    "slug": "01-text",
                    "kind": "chapter",
                    "title": "Bombay Letters",
                    "start_page": 1,
                    "end_page": 1,
                    "printed_start_folio": "1",
                    "nodes": [{"kind": "paragraph", "tagged_text": "Factory letter.", "margin_notes": []}],
                    "footnotes": [],
                }
            ],
        }
    )
    atomic_write_json(ed_root / "book_ast.json", ast_full)
    render_web_edition(ast_full, ed_root / "web", has_pdf=False, has_datasets=False, has_tei=False)
    web_index_html = (ed_root / "web" / "index.html").read_text(encoding="utf-8")
    assert 'class="taxonomy-ledger"' in web_index_html
    assert "Read: Gemini 4 Hydrogen" in web_index_html
    assert "Human Proofed: 0% (Machine + Scan-Crop Only)" in web_index_html
    assert "17th-c. Record Type" in web_index_html

    atomic_write_json(
        ed_root / "edition_manifest.json",
        {
            "version": "edition-manifest-v2",
            "book_id": book.book_id,
            "edition_tier": "community",
            "rubric_score": 100.0,
            "taxonomy": tax,
            "quality_summary": ast_full["quality_summary"],
        },
    )
    build_library_portals(collection_slug=book.collection, paths=repo)
    coll_html = (repo.library_dir / book.collection / "index.html").read_text(encoding="utf-8")
    assert "chip-provenance" in coll_html
    assert "chip-diplomatic" in coll_html

    # Committed repo books config checks (vol-12 re-slug, vol-02 reset, Mughal Hydrogen promotion)
    src_root = RepoPaths.from_root().root
    real_repo = RepoPaths.from_root(src_root)
    vol12_cfg = BookConfig.load("english-factories-india-1665-1667-vol-12", paths=real_repo)
    assert vol12_cfg.active_run_id == "g38-batch-v1"
    assert vol12_cfg.publication_year == 1925
    assert vol12_cfg.archive_id == "b29352678_0002"

    vol02_cfg = BookConfig.load("english-factories-india-1622-1623-vol-02", paths=real_repo)
    assert vol02_cfg.active_run_id == "g38-batch-v1"
    assert vol02_cfg.archive_id == "tdl.46404-the-english-factories-in-india-1622-1623-a-calendar-of-documents-in-th"

    mughal_cfg = BookConfig.load("mughal-administration", paths=real_repo)
    assert mughal_cfg.active_run_id == "g4-hydrogen-batch-v1"

    vol12_manifest = (
        real_repo.edition_dir("indian-economic-history", "english-factories-india-1665-1667-vol-12")
        / "edition_manifest.json"
    )
    if vol12_manifest.is_file():
        m12 = json.loads(vol12_manifest.read_text(encoding="utf-8"))
        assert m12["edition_tier"] == "community"
        assert float(m12["rubric_score"]) == 100.0
        assert (m12.get("taxonomy") or {}).get("version") == "taxonomy-v1"

    mughal_manifest = real_repo.edition_dir("general-heritage", "mughal-administration") / "edition_manifest.json"
    if mughal_manifest.is_file():
        mm = json.loads(mughal_manifest.read_text(encoding="utf-8"))
        assert mm["edition_tier"] == "machine_checked"
        assert float(mm["rubric_score"]) == 100.0
        assert mm["run_id"] == "g4-hydrogen-batch-v1"
        assert (mm.get("taxonomy") or {}).get("version") == "taxonomy-v1"


def test_split_tagged_lines_c01_fail_closed_and_honest_table_badges(tmp_path: Path) -> None:
    import json
    import zipfile

    from akshara.compiler.render_epub import render_epub3
    from akshara.compiler.render_print_and_data import export_table_datasets, render_scholarly_markdown
    from akshara.compiler.render_tei import render_tei_xml
    from akshara.compiler.render_web import render_web_edition
    from akshara.compiler.reports import generate_edition_reports
    from akshara.compiler.taxonomy import build_edition_taxonomy
    from akshara.core.atomic import atomic_write_json
    from akshara.core.tags import split_tagged_lines
    from akshara.rubric import score_edition_rubric

    # 1. split_tagged_lines reopens nested/outer styles across newlines and preserves blank stanza breaks
    split_res = split_tagged_lines("<i>First <b>line\n\nSecond</b> line</i><sup>[[NOTE:fn1:1:1]]</sup>")
    assert split_res == [
        "<i>First <b>line</b></i>",
        "",
        "<i><b>Second</b> line</i><sup>[[NOTE:fn1:1:1]]</sup>",
    ]

    # 2. C-01 fail_closed conservation between block-indexed section boundaries + multiline node styles + 0-total tables
    repo = _setup_mini_repo(tmp_path)
    book = BookConfig(
        book_id="conservation-test",
        title="Conservation & Styles",
        authors=["Tester"],
        publication_year=1910,
        collection="indian-economic-history",
    )
    book.save(paths=repo)
    atomic_write_json(
        repo.book_dir("conservation-test") / "chapter_map.json",
        {
            "book_id": "conservation-test",
            "sections": [
                {
                    "kind": "chapter",
                    "title": "Chapter I",
                    "start_page": 1,
                    "end_page": 1,
                    "start_block_id": "p0001-b0001",
                    "end_block_id": "p0001-b0006",
                },
                {
                    "kind": "chapter",
                    "title": "Chapter II",
                    "start_page": 3,
                    "end_page": 3,
                    "start_block_id": "p0003-b0001",
                    "end_block_id": "p0003-b0001",
                },
            ],
        },
    )

    envelope = {
        "version": "block-ir-v2",
        "book_id": "conservation-test",
        "run_id": "run-test",
        "page_count": 3,
        "pages": [
            {"page_number": 1, "status": "extracted", "source_page_sha256": "1" * 64, "printed_folio": "1"},
            {"page_number": 2, "status": "fail_closed", "source_page_sha256": "2" * 64, "printed_folio": "2"},
            {"page_number": 3, "status": "extracted", "source_page_sha256": "3" * 64, "printed_folio": "3"},
        ],
        "blocks": [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "heading",
                "bbox": [100, 100, 900, 160],
                "heading_level": 1,
                "tagged_text": "Chapter I",
                "plain_text": "Chapter I",
            },
            {
                "block_id": "p0001-b0002",
                "page_number": 1,
                "reading_order": 2,
                "type": "verse",
                "bbox": [100, 200, 900, 320],
                "tagged_text": "<i>Verse Line One\nVerse Line Two</i>",
                "plain_text": "Verse Line One\nVerse Line Two",
            },
            {
                "block_id": "p0001-b0003",
                "page_number": 1,
                "reading_order": 3,
                "type": "epigraph",
                "bbox": [100, 340, 900, 420],
                "tagged_text": "<sc>Epigraph One\nEpigraph Two</sc>",
                "plain_text": "Epigraph One\nEpigraph Two",
            },
            {
                "block_id": "p0001-b0004",
                "page_number": 1,
                "reading_order": 4,
                "type": "index_entry",
                "bbox": [100, 440, 900, 500],
                "tagged_text": "<b>Bengal</b>, 1\n<i>Madras</i>, 2",
                "plain_text": "Bengal, 1\nMadras, 2",
            },
            {
                "block_id": "p0001-b0005",
                "page_number": 1,
                "reading_order": 5,
                "type": "table_row",
                "bbox": [100, 520, 900, 570],
                "table_role": "header",
                "tagged_text": "District | Yield",
                "plain_text": "District | Yield",
                "cells": [
                    {"text": "District", "plain_text": "District"},
                    {"text": "Yield", "plain_text": "Yield"},
                ],
            },
            {
                "block_id": "p0001-b0006",
                "page_number": 1,
                "reading_order": 6,
                "type": "table_row",
                "bbox": [100, 580, 900, 630],
                "table_role": "data",
                "tagged_text": "Total revenue from rice | 450",
                "plain_text": "Total revenue from rice | 450",
                "cells": [
                    {"text": "Total revenue from rice", "plain_text": "Total revenue from rice"},
                    {"text": "450", "plain_text": "450"},
                ],
            },
            {
                "block_id": "p0003-b0001",
                "page_number": 3,
                "reading_order": 1,
                "type": "body",
                "bbox": [100, 120, 900, 260],
                "tagged_text": "Chapter II prose.",
                "plain_text": "Chapter II prose.",
            },
        ],
    }

    ast_doc = build_book_ast(book, envelope, paths=repo)
    fail_nodes = [
        n["page_number"] for s in ast_doc["sections"] for n in s["nodes"] if n.get("kind") == "missing_page_banner"
    ]
    assert fail_nodes == [2], "C-01: fail_closed leaf 2 between section boundaries must emit banner"

    verse_node = next(n for n in ast_doc["sections"][0]["nodes"] if n.get("kind") == "verse")
    assert verse_node["tagged_text"] == "<i>Verse Line One</i>\n<i>Verse Line Two</i>"
    epigraph_node = next(n for n in ast_doc["sections"][0]["nodes"] if n.get("kind") == "epigraph")
    assert epigraph_node["tagged_text"] == "<sc>Epigraph One</sc>\n<sc>Epigraph Two</sc>"

    # Honest badge: `Total revenue from rice` is role='data', so zero total tables -> structured only!
    tax = build_edition_taxonomy(book=book, envelope=envelope, ast_doc=ast_doc)
    prov_ids = {t["id"] for t in tax["provenance_tags"]}
    assert "tables:structured" in prov_ids
    assert "tables:arithmetic" not in prov_ids

    ed_root = repo.edition_dir(book.collection, book.book_id)
    ds = export_table_datasets(ast_doc, ed_root / "datasets")
    tm = json.loads((ed_root / "datasets" / "tables_manifest.json").read_text(encoding="utf-8"))
    assert ds["table_count"] == 1 and tm["tables"][0]["arithmetic_verified"] is False
    assert tm["tables"][0]["arithmetic_status"] == "no_total_row"

    # Multi-line styles preserved across Web, Markdown, TEI, and EPUB
    web = render_web_edition(ast_doc, ed_root / "web", has_pdf=False, has_datasets=True, has_tei=True)
    md = render_scholarly_markdown(ast_doc, ed_root / "markdown" / f"{book.book_id}.md")
    tei = render_tei_xml(ast_doc, ed_root / "tei" / f"{book.book_id}.tei.xml")
    from akshara.compiler.reading_edition import build_reading_edition

    epub = render_epub3(build_reading_edition(ast_doc), ed_root / "epub" / f"{book.book_id}.epub", paths=repo)

    ch1_html = sorted((ed_root / "web" / "chapters").glob("*.html"))[0].read_text(encoding="utf-8")
    assert Path(web["web_index"]).is_file()
    assert "<em>Verse Line One</em>" in ch1_html and "<em>Verse Line Two</em>" in ch1_html
    assert '<span class="sc">Epigraph One</span>' in ch1_html and '<span class="sc">Epigraph Two</span>' in ch1_html
    md_text = md.read_text(encoding="utf-8")
    assert "> *Verse Line One*  \n> *Verse Line Two*" in md_text
    tei_text = tei.read_text(encoding="utf-8")
    assert '<hi rend="italic">Verse Line Two</hi>' in tei_text
    assert '<hi rend="smallcaps">Epigraph Two</hi>' in tei_text
    with zipfile.ZipFile(epub["epub_path"]) as zf:
        ch_xhtml_name = sorted(n for n in zf.namelist() if n.endswith(".xhtml") and "chapter-i" in n)[0]
        sec_xhtml = zf.read(ch_xhtml_name).decode("utf-8")
    assert "<i>Verse Line Two</i>" in sec_xhtml
    assert '<span class="sc">Epigraph Two</span>' in sec_xhtml

    # reports.py Proofing Briefing reads `human_verified_pages` cleanly
    ast_doc["quality_summary"]["readiness"]["human_verified_pages"] = [1, 3]
    rubric_rep = score_edition_rubric(ast_doc)
    rdir = repo.run_dir(book.book_id, "run-test", kind="canonical")
    rdir.mkdir(parents=True, exist_ok=True)
    reps = generate_edition_reports(
        book=book, envelope=envelope, ast_doc=ast_doc, rubric_report=rubric_rep, run_dir=rdir, out_dir=ed_root
    )
    brief = json.loads(Path(reps["proofing_briefing_json"]).read_text(encoding="utf-8"))
    brief_secs = brief["missions"]["chapter_signoff"]["sections"]
    assert brief_secs[0]["verified_leaves"] == 1
    assert brief_secs[1]["verified_leaves"] == 1


def test_multi_segment_chapter_map_reorders_swapped_signatures(tmp_path: Path) -> None:
    import json

    from akshara.compiler.reports import generate_edition_reports
    from akshara.core.atomic import atomic_write_json
    from akshara.rubric import score_edition_rubric

    repo = _setup_mini_repo(tmp_path)
    book = BookConfig(
        book_id="swapped-sig-test",
        title="Swapped Bindery Signatures",
        authors=["Tester"],
        publication_year=1907,
        collection="indian-economic-history",
    )
    book.save(paths=repo)
    # Physical leaves: p1=208, p2=225 (Ch XV end), p3=209 (Ch XIV end), p4=222 (Ch XV start)
    atomic_write_json(
        repo.book_dir("swapped-sig-test") / "chapter_map.json",
        {
            "book_id": "swapped-sig-test",
            "sections": [
                {
                    "kind": "chapter",
                    "title": "Chapter XIV",
                    "start_page": 1,
                    "end_page": 3,
                    "segments": [
                        {
                            "start_page": 1,
                            "end_page": 1,
                            "start_block_id": "p0001-b0001",
                            "end_block_id": "p0001-b0002",
                        },
                        {
                            "start_page": 3,
                            "end_page": 3,
                            "start_block_id": "p0003-b0001",
                            "end_block_id": "p0003-b0001",
                        },
                    ],
                },
                {
                    "kind": "chapter",
                    "title": "Chapter XV",
                    "start_page": 4,
                    "end_page": 2,
                    "segments": [
                        {
                            "start_page": 4,
                            "end_page": 4,
                            "start_block_id": "p0004-b0001",
                            "end_block_id": "p0004-b0002",
                        },
                        {
                            "start_page": 2,
                            "end_page": 2,
                            "start_block_id": "p0002-b0001",
                            "end_block_id": "p0002-b0001",
                        },
                    ],
                },
            ],
        },
    )
    envelope = {
        "version": "block-ir-v2",
        "book_id": "swapped-sig-test",
        "run_id": "run-test",
        "page_count": 4,
        "pages": [
            {"page_number": 1, "status": "extracted", "source_page_sha256": "1" * 64, "printed_folio": "208"},
            {"page_number": 2, "status": "extracted", "source_page_sha256": "2" * 64, "printed_folio": "225"},
            {"page_number": 3, "status": "extracted", "source_page_sha256": "3" * 64, "printed_folio": "209"},
            {"page_number": 4, "status": "extracted", "source_page_sha256": "4" * 64, "printed_folio": "[ 222 ]"},
        ],
        "blocks": [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "heading",
                "bbox": [100, 100, 900, 150],
                "heading_level": 1,
                "tagged_text": "Chapter XIV",
                "plain_text": "Chapter XIV",
            },
            {
                "block_id": "p0001-b0002",
                "page_number": 1,
                "reading_order": 2,
                "type": "body",
                "bbox": [100, 200, 900, 300],
                "tagged_text": "All looked peaceful, until Lord",
                "plain_text": "All looked peaceful, until Lord",
            },
            {
                "block_id": "p0002-b0001",
                "page_number": 2,
                "reading_order": 1,
                "type": "body",
                "bbox": [100, 200, 900, 300],
                "tagged_text": "usually without warning.",
                "plain_text": "usually without warning.",
            },
            {
                "block_id": "p0003-b0001",
                "page_number": 3,
                "reading_order": 1,
                "type": "body",
                "bbox": [100, 200, 900, 300],
                "tagged_text": "Auckland stepped in.",
                "plain_text": "Auckland stepped in.",
            },
            {
                "block_id": "p0004-b0001",
                "page_number": 4,
                "reading_order": 1,
                "type": "heading",
                "bbox": [100, 100, 900, 150],
                "heading_level": 1,
                "tagged_text": "Chapter XV",
                "plain_text": "Chapter XV",
            },
            {
                "block_id": "p0004-b0002",
                "page_number": 4,
                "reading_order": 2,
                "type": "body",
                "bbox": [100, 200, 900, 300],
                "tagged_text": "The sepoys rose,",
                "plain_text": "The sepoys rose,",
            },
        ],
    }
    ast_doc = build_book_ast(book, envelope, paths=repo)
    s14, s15 = ast_doc["sections"]
    assert s14["page_numbers"] == [1, 3] and s14["printed_end_folio"] == "209"
    assert s15["page_numbers"] == [4, 2] and s15["printed_start_folio"] == "222" and s15["printed_end_folio"] == "225"
    p14 = next(n for n in s14["nodes"] if n["kind"] == "paragraph")
    p15 = next(n for n in s15["nodes"] if n["kind"] == "paragraph")
    assert "until Lord [[FOLIO:3:209]] Auckland stepped in." in p14["tagged_text"]
    assert "rose, [[FOLIO:2:225]] usually without warning." in p15["tagged_text"]

    rubric_rep = score_edition_rubric(ast_doc)
    ed_root = repo.edition_dir(book.collection, book.book_id)
    rdir = repo.run_dir(book.book_id, "run-test", kind="canonical")
    rdir.mkdir(parents=True, exist_ok=True)
    reps = generate_edition_reports(
        book=book, envelope=envelope, ast_doc=ast_doc, rubric_report=rubric_rep, run_dir=rdir, out_dir=ed_root
    )
    brief = json.loads(Path(reps["proofing_briefing_json"]).read_text(encoding="utf-8"))
    bsecs = brief["missions"]["chapter_signoff"]["sections"]
    assert bsecs[0]["leaf_count"] == 2 and bsecs[1]["leaf_count"] == 2


def test_prose_stitches_across_multi_leaf_plate_insert(tmp_path: Path) -> None:
    repo = _setup_mini_repo(tmp_path)
    book = BookConfig(
        book_id="multi-plate-insert-test",
        title="Multi-Leaf Plate Insert",
        authors=["Tester"],
        publication_year=1921,
        collection="indian-economic-history",
    )
    book.save(paths=repo)
    envelope = {
        "version": "block-ir-v2",
        "book_id": "multi-plate-insert-test",
        "run_id": "run-test",
        "page_count": 6,
        "pages": [
            {"page_number": 1, "status": "extracted", "source_page_sha256": "1" * 64, "printed_folio": "292"},
            {"page_number": 2, "status": "blank_preflight", "source_page_sha256": "2" * 64},
            {"page_number": 3, "status": "extracted", "source_page_sha256": "3" * 64, "printed_folio": "294"},
            {"page_number": 4, "status": "extracted", "source_page_sha256": "4" * 64, "printed_folio": "295"},
            {"page_number": 5, "status": "blank_preflight", "source_page_sha256": "5" * 64},
            {"page_number": 6, "status": "extracted", "source_page_sha256": "6" * 64, "printed_folio": "297"},
        ],
        "blocks": [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "heading",
                "bbox": [100, 100, 900, 150],
                "heading_level": 1,
                "tagged_text": "Chapter VIII",
                "plain_text": "Chapter VIII",
            },
            {
                "block_id": "p0001-b0002",
                "page_number": 1,
                "reading_order": 2,
                "type": "body",
                "bbox": [100, 200, 900, 300],
                "tagged_text": "The Romantic School has as its chief",
                "plain_text": "The Romantic School has as its chief",
            },
            {
                "block_id": "p0003-b0001",
                "page_number": 3,
                "reading_order": 1,
                "type": "illustration",
                "bbox": [120, 100, 880, 850],
                "tagged_text": "Facsimile MS page 1",
                "plain_text": "Facsimile MS page 1",
            },
            {
                "block_id": "p0003-b0002",
                "page_number": 3,
                "reading_order": 2,
                "type": "caption",
                "bbox": [300, 870, 700, 900],
                "tagged_text": "From an original MS.",
                "plain_text": "From an original MS.",
            },
            {
                "block_id": "p0004-b0001",
                "page_number": 4,
                "reading_order": 1,
                "type": "illustration",
                "bbox": [120, 100, 880, 850],
                "tagged_text": "Facsimile MS page 2",
                "plain_text": "Facsimile MS page 2",
            },
            {
                "block_id": "p0004-b0002",
                "page_number": 4,
                "reading_order": 2,
                "type": "scanner_residue",
                "bbox": [120, 860, 400, 900],
                "tagged_text": "dropped signature",
                "plain_text": "dropped signature",
            },
            {
                "block_id": "p0006-b0001",
                "page_number": 6,
                "reading_order": 1,
                "type": "body",
                "bbox": [100, 200, 900, 300],
                "tagged_text": "poet Victor Hugo.",
                "plain_text": "poet Victor Hugo.",
            },
        ],
    }
    ast_doc = build_book_ast(book, envelope, paths=repo)
    assert len(ast_doc["sections"]) == 1
    nodes = ast_doc["sections"][0]["nodes"]
    paras = [n for n in nodes if n["kind"] == "paragraph"]
    figs = [n for n in nodes if n["kind"] == "figure"]
    assert len(paras) == 1
    assert paras[0]["block_ids"] == ["p0001-b0002", "p0006-b0001"]
    assert "as its chief [[FOLIO:6:297]] poet Victor Hugo." in paras[0]["tagged_text"]
    assert len(figs) == 2
    assert figs[0]["caption_plain"] == "From an original MS."
    # Paragraph finishes before deferred plate figures appear
    assert nodes.index(paras[0]) < nodes.index(figs[0]) < nodes.index(figs[1])

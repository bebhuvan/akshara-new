"""Compiler tests for continuation table headers, subheader braces, alpha footnotes, and ToC."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from akshara.compiler.book_ast import build_book_ast
from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.extraction.normalize import normalize_wire_page
from akshara.extraction.pipeline import (
    _fix_upside_down_prerotated_page,
)
from tests.conftest import setup_mini_repo


def test_book_ast_drops_repeated_continuation_header_rows() -> None:
    def _row(bid: str, pnum: int, role: str, cols: list[str]) -> dict:
        return {
            "block_id": bid,
            "page_number": pnum,
            "reading_order": 1,
            "type": "table_row",
            "table_role": role,
            "bbox": [50, 100, 950, 130],
            "cells": [{"text": c, "plain_text": c, "tagged_text": c, "colspan": 1, "rowspan": 1} for c in cols],
            "plain_text": " | ".join(cols),
            "tagged_text": " | ".join(cols),
            "continues_from_prev": pnum > 1 and bid == "b3",
            "continues_to_next": pnum == 1 and bid == "b2",
        }

    cfg = BookConfig(
        book_id="ast-tbl-test",
        title="Table AST",
        authors=["Author"],
        collection="indian-economic-history",
    )
    envelope = {
        "book_id": "ast-tbl-test",
        "run_id": "r1",
        "page_count": 2,
        "pages": [
            {"page_number": 1, "status": "extracted", "printed_folio": "1"},
            {"page_number": 2, "status": "extracted", "printed_folio": "2"},
        ],
        "blocks": [
            _row("b1", 1, "header", ["District", "Amount"]),
            _row("b2", 1, "data", ["Burdwan", "100"]),
            _row("b3", 2, "header", ["District", "Amount"]),
            _row("b4", 2, "data", ["Nadia", "200"]),
        ],
    }
    ast = build_book_ast(cfg, envelope, paths=RepoPaths.from_root())
    tables = [n for sec in ast["sections"] for n in sec["nodes"] if n["kind"] == "table"]
    assert len(tables) == 1
    assert len(tables[0]["header_rows"]) == 1
    assert len(tables[0]["body_rows"]) == 2
    assert any("[[FOLIO:2:2]]" in r["cells"][0]["tagged_text"] for r in tables[0]["body_rows"])


def test_split_folded_stub_subheaders_preserves_unsplit_braces() -> None:
    wire_p1 = {
        "printed_folio": "290",
        "page_orientation": "upright",
        "warning_codes": [],
        "blocks": [
            {
                "type": "table_row",
                "table_role": "header",
                "bbox": [50, 100, 950, 130],
                "text": " | | R.",
                "cells": [{"text": ""}, {"text": ""}, {"text": "R."}],
            },
            {
                "type": "table_row",
                "table_role": "data",
                "bbox": [50, 135, 950, 180],
                "text": "<sc>Civil Dept.</sc> :\nEuropeans\nEurasians } | 261 | 2,28,200",
                "cells": [
                    {"text": "<sc>Civil Dept.</sc> :\nEuropeans\nEurasians }"},
                    {"text": "261"},
                    {"text": "2,28,200"},
                ],
            },
            {
                "type": "table_row",
                "table_role": "data",
                "bbox": [50, 185, 950, 240],
                "text": "<sc>Military Dept.</sc> :\n(<i>a</i>) Pensd. :\nEuropeans } | 34 | 47,485",
                "cells": [
                    {"text": "<sc>Military Dept.</sc> :\n(<i>a</i>) Pensd. :\nEuropeans }"},
                    {"text": "34"},
                    {"text": "47,485"},
                ],
            },
            {
                "type": "table_row",
                "table_role": "subtotal",
                "bbox": [50, 245, 950, 280],
                "text": "<sc>Total</sc> {\nEuropeans } | 295 | 2,75,685",
                "cells": [
                    {"text": "<sc>Total</sc> {\nEuropeans }"},
                    {"text": "295"},
                    {"text": "2,75,685"},
                ],
            },
        ],
    }
    _, blocks_p1 = normalize_wire_page(wire_p1, page_number=1, page_count=2, source_page_sha256="a")
    assert [b["table_role"] for b in blocks_p1] == [
        "subheader",
        "data",
        "subheader",
        "subheader",
        "data",
        "subtotal",
    ]
    assert [c["plain_text"] for c in blocks_p1[0]["cells"]] == ["Civil Dept. :", "", "R."]
    assert blocks_p1[1]["cells"][0]["plain_text"] == "Europeans\nEurasians"
    assert blocks_p1[2]["cells"][0]["plain_text"] == "Military Dept. :"
    assert blocks_p1[3]["cells"][0]["plain_text"] == "(a) Pensd. :"
    assert blocks_p1[4]["cells"][0]["plain_text"] == "Europeans"
    assert blocks_p1[5]["cells"][0]["plain_text"] == "Total\nEuropeans"

    wire_p2 = {
        "printed_folio": "225",
        "page_orientation": "upright",
        "warning_codes": [],
        "blocks": [
            {
                "type": "table_row",
                "table_role": "data",
                "bbox": [50, 100, 950, 140],
                "text": "Alti-\ntudes { Degrees. | 10 | 3",
                "cells": [{"text": "Alti-\ntudes { Degrees."}, {"text": "10"}, {"text": "3"}],
            }
        ],
    }
    _, blocks_p2 = normalize_wire_page(wire_p2, page_number=2, page_count=2, source_page_sha256="b")
    assert len(blocks_p2) == 1
    assert blocks_p2[0]["cells"][0]["plain_text"] == "Alti-\ntudes { Degrees."


def test_audit_hardening_alpha_notes_toc_jbig2_prerotate_and_scan_hash(tmp_path: Path) -> None:
    from akshara.compiler.book_ast import _infer_section_kind, _resolve_section_specs
    from akshara.proofing.ledger import load_proof_ledger, record_scan_checks
    from akshara.source.pdf_ingest import _top_layer_uses_jbig2
    from akshara.validation.apparatus_and_integrity import validate_apparatus_and_integrity

    repo = setup_mini_repo(tmp_path)

    # 1. Alphabetic (<i>a</i>) footnote linking + numeric endnote separation
    cfg = BookConfig(
        book_id="alpha-notes-test",
        title="Indian Famines Test",
        authors=["Loveday"],
        collection="indian-economic-history",
    )
    cfg.save(paths=repo)
    env = {
        "version": "block-ir-v2",
        "book_id": "alpha-notes-test",
        "run_id": "run-1",
        "source_pdf_sha256": "a" * 64,
        "page_count": 2,
        "pages": [
            {"page_number": 1, "printed_folio": "1", "status": "extracted", "source_page_sha256": "1" * 64},
            {"page_number": 2, "printed_folio": "2", "status": "extracted", "source_page_sha256": "2" * 64},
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
                "type": "body",
                "bbox": [100, 200, 900, 450],
                "tagged_text": "Floods (<i>a</i>) and storms (<i>b</i>) caused scarcity.",
                "plain_text": "Floods (a) and storms (b) caused scarcity.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0003",
                "page_number": 1,
                "reading_order": 3,
                "type": "footnote",
                "note_label": "a",
                "bbox": [100, 750, 900, 820],
                "tagged_text": "(<i>a</i>) Report p. 12.",
                "plain_text": "(a) Report p. 12.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0004",
                "page_number": 1,
                "reading_order": 4,
                "type": "footnote",
                "note_label": "b",
                "bbox": [100, 830, 900, 900],
                "tagged_text": "(<i>b</i>) Gazette p. 44.",
                "plain_text": "(b) Gazette p. 44.",
                "style_spans": [],
            },
            {
                "block_id": "p0002-b0001",
                "page_number": 2,
                "reading_order": 1,
                "type": "body",
                "bbox": [100, 200, 900, 400],
                "tagged_text": "Further provincial remarks continued without new notes.",
                "plain_text": "Further provincial remarks continued without new notes.",
                "style_spans": [],
            },
        ],
    }
    ast_doc = build_book_ast(cfg, env, paths=repo)
    sec = ast_doc["sections"][0]
    assert sec["kind"] == "chapter"
    assert len(sec["footnotes"]) == 2
    assert all(not fn.get("is_unlinked") for fn in sec["footnotes"])
    app_items = validate_apparatus_and_integrity(env["pages"], env["blocks"])
    assert not any(it.category == "footnote_marker_mismatch" for it in app_items)

    # 2. _infer_section_kind does not mark <=8p main text or P.S. King catalogue as frontmatter/chapter
    assert _infer_section_kind("INDIAN FINANCE.", 3) == "chapter"
    assert _infer_section_kind("Title & Imprint", 3) == "frontmatter"
    assert _infer_section_kind("P. S. KING & SON, Westminster", 21) == "backmatter"

    # 3. _resolve_section_specs preserves Roman chapters and skips bracketed Roman headers `[V].` -> `V].`
    clean_blks = [
        {"block_id": "p0003-b1", "page_number": 3, "type": "heading", "heading_level": 1, "plain_text": "CONTENTS"},
        {"block_id": "p0003-b2", "page_number": 3, "type": "toc_entry", "plain_text": "I. First Essay . . . 1"},
        {"block_id": "p0003-b3", "page_number": 3, "type": "toc_entry", "plain_text": "II. Second Essay . . . 10"},
        {"block_id": "p0003-b4", "page_number": 3, "type": "toc_entry", "plain_text": "III. Third Essay . . . 20"},
        {"block_id": "p0005-b1", "page_number": 5, "type": "heading", "heading_level": 1, "plain_text": "First Essay"},
        {"block_id": "p0005-b2", "page_number": 5, "type": "body", "plain_text": "Text one."},
        {"block_id": "p0008-b1", "page_number": 8, "type": "heading", "heading_level": 1, "plain_text": "V]."},
        {
            "block_id": "p0014-b1",
            "page_number": 14,
            "type": "heading",
            "heading_level": 1,
            "plain_text": "Second Essay",
        },
        {"block_id": "p0014-b2", "page_number": 14, "type": "body", "plain_text": "Text two."},
        {"block_id": "p0024-b1", "page_number": 24, "type": "heading", "heading_level": 1, "plain_text": "Third Essay"},
        {"block_id": "p0024-b2", "page_number": 24, "type": "body", "plain_text": "Text three."},
    ]
    specs = _resolve_section_specs(tmp_path / "missing_map.json", clean_blks, {5: "1", 14: "10", 24: "20"}, 25)
    titles = [s["title"] for s in specs]
    assert any("First Essay" in t for t in titles) and any("Second Essay" in t for t in titles)
    assert not any("V]" in t for t in titles)

    # 4. _top_layer_uses_jbig2 checks array filters and `/Mask` references
    class _FakeDoc:
        def __init__(self) -> None:
            self.keys = {
                (10, "Filter"): ("array", "[/FlateDecode /JBIG2Decode]"),
                (20, "Filter"): ("name", "/JPXDecode"),
                (20, "SMask"): ("null", "null"),
                (20, "Mask"): ("xref", "21 0 R"),
                (21, "Filter"): ("name", "/JBIG2Decode"),
            }

        def xref_get_key(self, xref: int, key: str) -> tuple[str, str]:
            return self.keys.get((xref, key), ("null", "null"))

    fake_page = SimpleNamespace(parent=_FakeDoc())
    assert _top_layer_uses_jbig2(fake_page, 10) is True
    assert _top_layer_uses_jbig2(fake_page, 20) is True

    # 5. _fix_upside_down_prerotated_page is idempotent across resume (does not double-flip bboxes)
    renders_dir = tmp_path / "renders"
    raw_dir = tmp_path / "raw"
    renders_dir.mkdir()
    raw_dir.mkdir()
    im_pre = Image.new("RGB", (40, 20), (255, 255, 255))
    im_pre.save(renders_dir / "page_0001.oriented.png")
    wire_raw = {"printed_folio": "1", "page_orientation": "upside_down", "blocks": [{"bbox": [100, 200, 300, 400]}]}
    atomic_write_json(raw_dir / "page_0001.json", {"wire": wire_raw, "provenance": {}})
    p_rec = {"page_orientation": "upside_down"}
    p_blks = [{"bbox": [100, 200, 300, 400]}]
    _fix_upside_down_prerotated_page(1, p_rec, p_blks, {1}, renders_dir, raw_dir=raw_dir)
    assert p_blks[0]["bbox"] == [700, 600, 900, 800]
    saved_wire = json.loads((raw_dir / "page_0001.json").read_text())["wire"]
    assert saved_wire["prerotated_180_applied"] is True and saved_wire["page_orientation"] == "upright"
    # Second call simulates --resume with fresh oriented_png and saved raw JSON: bbox stays [700, 600, 900, 800]
    _fix_upside_down_prerotated_page(1, saved_wire, saved_wire["blocks"], {1}, renders_dir, raw_dir=raw_dir)
    assert saved_wire["blocks"][0]["bbox"] == [700, 600, 900, 800]

    # 6. record_scan_checks populates page_text_sha256 from post-correction blocks
    sc_path = tmp_path / "sc.json"
    atomic_write_json(
        sc_path,
        {
            "version": "scan-check-v1",
            "book_id": "alpha-notes-test",
            "check_id": "sc-1",
            "base_run_id": "run-1",
            "reviewer": "gemini-test",
            "checked_at": "2026-11-18T00:00:00Z",
            "checks": [
                {
                    "page_number": 1,
                    "block_id": "p0001-b0002",
                    "issue_code": "orthographic_diacritic_drift",
                    "verdict": "printed_as_read",
                }
            ],
        },
    )
    record_scan_checks(
        "alpha-notes-test",
        sc_path,
        pages=env["pages"],
        blocks=env["blocks"],
        paths=repo,
    )
    led = load_proof_ledger("alpha-notes-test", paths=repo)
    assert led["pages"]["1"]["page_text_sha256"] != ""
    assert led["pages"]["1"]["evidence"]["confirmed_block_ids"] == ["p0001-b0002"]

    # 7. Editing blocks invalidates machine_reread readiness when page_text_sha256 disagrees
    from akshara.validation.apparatus_and_integrity import evaluate_edition_readiness

    mutated_blks = [dict(b) for b in env["blocks"]]
    mutated_blks[1]["tagged_text"] = "Modified post-check prose."
    mutated_blks[1]["plain_text"] = "Modified post-check prose."
    stale_readiness = evaluate_edition_readiness(
        env["pages"], [], blocks=mutated_blks, proof_ledger=led, run_id="run-1"
    )
    assert stale_readiness["reread_page_count"] == 0 and stale_readiness["stale_proof_page_count"] == 1

    # 8. stage_public_library_bundle blocks recommended_gate='blocked_draft' (< 70 score) even when tier='community'
    import pytest

    from akshara.compiler.library_staging import stage_public_library_bundle

    ed_dir = repo.edition_dir("indian-economic-history", "alpha-notes-test")
    (ed_dir / "web").mkdir(parents=True, exist_ok=True)
    atomic_write_json(
        ed_dir / "edition_manifest.json",
        {"book_id": "alpha-notes-test", "edition_tier": "community", "rubric_score": 55.5, "run_id": "run-1"},
    )
    atomic_write_json(
        ed_dir / "rubric_score.json",
        {"book_id": "alpha-notes-test", "total_score": 55.5, "recommended_gate": "blocked_draft"},
    )
    with pytest.raises(ValueError, match="blocked/draft"):
        stage_public_library_bundle("indian-economic-history", "alpha-notes-test", tmp_path / "stage", paths=repo)

    # 9. Standalone `Note.—` after table_row never merges into an earlier prose footnote
    from akshara.compiler.section_notes import assemble_global_footnotes

    table_note_blks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "type": "footnote",
            "note_label": "1",
            "tagged_text": "1 Prose footnote text.",
            "plain_text": "1 Prose footnote text.",
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "type": "table_row",
            "tagged_text": "Total | 100",
            "plain_text": "Total | 100",
        },
        {
            "block_id": "p0001-b0003",
            "page_number": 1,
            "type": "footnote",
            "note_label": None,
            "tagged_text": "Note.—Separate table note.",
            "plain_text": "Note.—Separate table note.",
        },
    ]
    g_notes, _ = assemble_global_footnotes(table_note_blks, {}, {1: "1"}, set())
    assert len(g_notes) == 2 and "Note.—" not in g_notes[0]["tagged_text"]
    app_items = validate_apparatus_and_integrity(
        [{"page_number": 1, "status": "extracted"}],
        [
            {
                "block_id": "p0001-b0000",
                "page_number": 1,
                "type": "body",
                "tagged_text": "Ref<sup>1</sup>.",
                "plain_text": "Ref1.",
            },
            *table_note_blks,
        ],
    )
    assert not any(it.category == "footnote_marker_mismatch" for it in app_items)

    # 10. Etheridge spread APPENDIX+A, mixed-case Appendix ditto, double Roman dedup, and CJK leak veto
    from akshara.extraction.pipeline import _veto_corrupted_wire_page

    assert (
        _veto_corrupted_wire_page({"blocks": [{"type": "body", "text": "chyntes スインjoyned by Roe"}]})
        == "cjk_token_leak_veto"
    )
    spread_app_secs = _resolve_section_specs(
        tmp_path / "missing_spread.json",
        [
            {
                "block_id": "p0001-b1",
                "page_number": 1,
                "type": "heading",
                "heading_level": 1,
                "tagged_text": "REPORT",
                "plain_text": "REPORT",
            },
            {"block_id": "p0001-b2", "page_number": 1, "type": "body", "tagged_text": "Body.", "plain_text": "Body."},
            {
                "block_id": "p0002-b1",
                "page_number": 2,
                "type": "heading",
                "heading_level": 1,
                "tagged_text": "APPENDIX",
                "plain_text": "APPENDIX",
            },
            {
                "block_id": "p0002-b2",
                "page_number": 2,
                "type": "body",
                "tagged_text": "Left sheet.",
                "plain_text": "Left sheet.",
            },
            {
                "block_id": "p0003-b1",
                "page_number": 3,
                "type": "heading",
                "heading_level": 1,
                "tagged_text": "A.",
                "plain_text": "A.",
            },
            {
                "block_id": "p0003-b2",
                "page_number": 3,
                "type": "body",
                "tagged_text": "Right sheet.",
                "plain_text": "Right sheet.",
            },
            {
                "block_id": "p0004-b1",
                "page_number": 4,
                "type": "heading",
                "heading_level": 1,
                "tagged_text": "SEPARATE CORRESPONDENCE",
                "plain_text": "SEPARATE CORRESPONDENCE",
            },
            {"block_id": "p0004-b2", "page_number": 4, "type": "body", "tagged_text": "Corr.", "plain_text": "Corr."},
        ],
        {p: str(p) for p in range(1, 5)},
        4,
    )
    assert [(s["title"], s["kind"]) for s in spread_app_secs] == [
        ("REPORT", "chapter"),
        ("APPENDIX A", "appendix"),
        ("SEPARATE CORRESPONDENCE", "appendix"),
    ]

    ditto_toc_secs = _resolve_section_specs(
        tmp_path / "missing_ditto.json",
        [
            {
                "block_id": "p0001-b1",
                "page_number": 1,
                "type": "heading",
                "heading_level": 1,
                "tagged_text": "CONTENTS",
                "plain_text": "CONTENTS",
            },
            {
                "block_id": "p0001-b2",
                "page_number": 1,
                "type": "heading",
                "heading_level": 2,
                "tagged_text": "CHAPTER I.",
                "plain_text": "CHAPTER I.",
            },
            {
                "block_id": "p0001-b3",
                "page_number": 1,
                "type": "toc_entry",
                "tagged_text": "I.—Essays | 3",
                "plain_text": "I.—Essays | 3",
            },
            {
                "block_id": "p0001-b4",
                "page_number": 1,
                "type": "toc_entry",
                "tagged_text": "„ „ (2) | 4",
                "plain_text": "„ „ (2) | 4",
            },
            {
                "block_id": "p0001-b5",
                "page_number": 1,
                "type": "toc_entry",
                "tagged_text": "Appendix A. Rent | 5",
                "plain_text": "Appendix A. Rent | 5",
            },
            {
                "block_id": "p0001-b6",
                "page_number": 1,
                "type": "toc_entry",
                "tagged_text": "„ B. Land | 6",
                "plain_text": "„ B. Land | 6",
            },
            {"block_id": "p0003-b1", "page_number": 3, "type": "body", "tagged_text": "One.", "plain_text": "One."},
            {"block_id": "p0004-b1", "page_number": 4, "type": "body", "tagged_text": "Two.", "plain_text": "Two."},
            {
                "block_id": "p0005-b1",
                "page_number": 5,
                "type": "heading",
                "heading_level": 1,
                "tagged_text": "Appendix A.",
                "plain_text": "Appendix A.",
            },
            {"block_id": "p0005-b2", "page_number": 5, "type": "body", "tagged_text": "App A.", "plain_text": "App A."},
            {
                "block_id": "p0006-b1",
                "page_number": 6,
                "type": "heading",
                "heading_level": 1,
                "tagged_text": "Appendix B.",
                "plain_text": "Appendix B.",
            },
            {"block_id": "p0006-b2", "page_number": 6, "type": "body", "tagged_text": "App B.", "plain_text": "App B."},
        ],
        {1: "i", 3: "3", 4: "4", 5: "5", 6: "6"},
        6,
    )
    assert [s["title"] for s in ditto_toc_secs if s["start_page"] >= 3] == [
        "CHAPTER I: Essays",
        "CHAPTER I: Essays (2)",
        "Appendix A: Rent",
        "Appendix B: Land",
    ]

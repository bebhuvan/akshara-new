from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from akshara.cli import main as cli_main
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.qa.assembly_key import (
    ASSEMBLY_KEY_VERSION,
    VALID_ASSERTION_TYPES,
    evaluate_assembly_key,
    evaluate_spread,
    load_assembly_key,
    make_book_context,
    validate_assembly_key_files,
)


def test_frozen_assembly_key_manifest_and_spreads_valid() -> None:
    repo = RepoPaths.from_root()
    key_dir = repo.root / "benchmarks" / "assembly_key"
    assert validate_assembly_key_files(key_dir) == []

    manifest, spreads = load_assembly_key(key_dir)
    assert manifest["version"] == ASSEMBLY_KEY_VERSION
    assert manifest["status"] == "adjudicated"
    assert len(spreads) == manifest["spread_count"]
    assert len(spreads) >= 36

    books = {s["book_id"] for s in spreads}
    assert len(books) == manifest["books_covered"]
    assert len(books) >= 20
    for bid in books:
        assert (repo.books_dir / bid / "book.toml").is_file(), f"Unknown book_id in assembly key: {bid}"

    on_disk = sorted(p.name for p in (key_dir / "spreads").glob("*.json"))
    referenced = sorted(Path(rel).name for rel in manifest["spreads"])
    assert on_disk == referenced, "Unreferenced or missing spread JSON files in benchmarks/assembly_key/spreads/"

    pos = [s for s in spreads if s["polarity"] == "positive_fix"]
    la = [s for s in spreads if s["polarity"] == "leave_alone"]
    assert len(pos) == manifest["positive_fix_count"]
    assert len(la) == manifest["leave_alone_count"]
    assert len(la) >= 8
    assert all(s["status"] == "adjudicated" for s in spreads)
    assert all(s["expected_baseline_status"] == "PASS" for s in la)


def test_all_assertion_primitives_pass_and_fail_offline() -> None:
    ast_doc = {
        "sections": [
            {
                "slug": "01-ch",
                "kind": "chapter",
                "title": "Chapter I",
                "nodes": [
                    {
                        "kind": "figure",
                        "figure_id": "fig-001",
                        "block_id": "p0001-b0001",
                        "page_number": 1,
                        "caption_tagged": "Fig 1. Alpha.",
                        "caption_block_ids": ["p0001-b0002"],
                        "bbox": [100, 100, 800, 850],
                        "crop_orientation": "rotated_cw_90",
                    },
                    {
                        "kind": "paragraph",
                        "page_number": 2,
                        "end_page": 3,
                        "block_ids": ["p0002-b0001", "p0003-b0001"],
                        "tagged_text": (
                            "Joined sentence with callout<sup>[[NOTE:sec-01-fn-001:1:1]]</sup> "
                            "and precedence Iohn <sup>2</sup> Smith."
                        ),
                        "margin_notes": [{"plain_text": "Side summary."}],
                    },
                    {
                        "kind": "verse",
                        "page_number": 4,
                        "block_id": "p0004-b0001",
                        "tagged_text": "First stanza line",
                    },
                    {
                        "kind": "verse",
                        "page_number": 4,
                        "block_id": "p0004-b0002",
                        "tagged_text": "Second stanza line",
                    },
                    {
                        "kind": "table",
                        "table_id": "tbl-001",
                        "start_page": 5,
                        "end_page": 6,
                        "column_count": 22,
                        "caption_tagged": "Unified Spread Table",
                        "header_rows": [],
                        "body_rows": [
                            {
                                "role": "data",
                                "cells": [
                                    {"plain_text": "Row A", "tagged_text": "Row A<sup>[[NOTE:sec-01-fn-002:1:*]]</sup>"}
                                ],
                            }
                        ],
                    },
                    {"kind": "list_item", "page_number": 7, "tagged_text": "1. First"},
                    {"kind": "list_item", "page_number": 7, "tagged_text": "2. Second"},
                    {"kind": "heading", "page_number": 8, "tagged_text": "PART TWO"},
                ],
                "footnotes": [
                    {
                        "note_id": "sec-01-fn-001",
                        "page_number": 2,
                        "label": "1",
                        "is_unlinked": False,
                        "tagged_text": "First note body.",
                        "tables": [{"kind": "table", "body_rows": [{"cells": [{"plain_text": "Embedded 42"}]}]}],
                    },
                    {
                        "note_id": "sec-01-fn-002",
                        "page_number": 2,
                        "label": "2",
                        "is_unlinked": False,
                        "tagged_text": "<i>(2)</i> Second note.",
                    },
                ],
            }
        ]
    }
    pages = [
        {"page_number": 1, "page_orientation": "upright"},
        {"page_number": 9, "page_orientation": "upright"},
        {"page_number": 10, "page_orientation": "rotated_cw_90"},
    ]
    # Page 9 has transposed upright bboxes (tall narrow lines)
    corrected_blocks = [
        {
            "block_id": "p0009-b0001",
            "page_number": 9,
            "type": "body",
            "bbox": [100, 80, 120, 900],
            "plain_text": "a" * 80,
        },
        {
            "block_id": "p0009-b0002",
            "page_number": 9,
            "type": "body",
            "bbox": [130, 80, 150, 900],
            "plain_text": "b" * 80,
        },
        {
            "block_id": "p0009-b0003",
            "page_number": 9,
            "type": "body",
            "bbox": [160, 80, 180, 900],
            "plain_text": "c" * 80,
        },
        {
            "block_id": "p0009-b0004",
            "page_number": 9,
            "type": "body",
            "bbox": [190, 80, 210, 900],
            "plain_text": "d" * 80,
        },
        {
            "block_id": "p0009-b0005",
            "page_number": 9,
            "type": "body",
            "bbox": [220, 80, 240, 900],
            "plain_text": "e" * 80,
        },
        {
            "block_id": "p0010-b0001",
            "page_number": 10,
            "type": "body",
            "bbox": [100, 80, 120, 900],
            "plain_text": "r" * 80,
        },
    ]
    ctx = make_book_context(book_id="demo-book", ast_doc=ast_doc, pages=pages, corrected_blocks=corrected_blocks)

    covered: set[str] = set()
    cases: list[tuple[dict[str, Any], bool]] = [
        ({"type": "figure_caption_contains", "page": 1, "contains_all": ["Fig 1"], "excludes_any": ["Fig 2"]}, True),
        ({"type": "figure_caption_contains", "page": 1, "contains_all": ["Fig 1"], "excludes_any": ["Alpha"]}, False),
        ({"type": "page_figures_all_captioned", "page": 1, "min_figures": 1, "max_empty_captions": 0}, True),
        ({"type": "page_figures_all_captioned", "page": 1, "min_figures": 2, "max_empty_captions": 0}, False),
        ({"type": "figure_crop_orientation", "page": 1, "allowed_orientations": ["rotated_cw_90"]}, True),
        ({"type": "figure_crop_orientation", "page": 1, "allowed_orientations": ["upright"]}, False),
        ({"type": "node_present", "pages": [2, 3], "kind": "paragraph", "contains_all": ["Joined sentence"]}, True),
        ({"type": "node_present", "pages": [2, 3], "kind": "paragraph", "contains_all": ["Missing phrase"]}, False),
        ({"type": "node_absent", "page": 2, "kind": "table"}, True),
        ({"type": "node_absent", "page": 2, "kind": "paragraph", "substring": "Joined sentence"}, False),
        (
            {
                "type": "nodes_distinct",
                "page": 4,
                "kind": "verse",
                "first_contains": "First stanza",
                "second_contains": "Second stanza",
            },
            True,
        ),
        (
            {
                "type": "nodes_distinct",
                "page": 4,
                "kind": "verse",
                "first_contains": "First",
                "second_contains": "stanza line",
            },
            False,
        ),
        (
            {
                "type": "margin_note_anchored",
                "page": 2,
                "margin_text": "Side summary.",
                "target_contains": "Joined sentence",
            },
            True,
        ),
        (
            {
                "type": "margin_note_anchored",
                "page": 2,
                "margin_text": "Side summary.",
                "target_contains": "Wrong target",
            },
            False,
        ),
        (
            {
                "type": "footnote_check",
                "page": 2,
                "label": "1",
                "contains_all": ["First note", "Embedded 42"],
                "is_unlinked": False,
                "no_doubled_label": True,
            },
            True,
        ),
        ({"type": "footnote_check", "page": 2, "label": "2", "no_doubled_label": True}, False),
        ({"type": "footnote_check", "page": 5, "expect_count": 0}, True),
        ({"type": "footnote_order_on_page", "page": 2, "expected_labels": ["1", "2"]}, True),
        ({"type": "footnote_order_on_page", "page": 2, "expected_labels": ["2", "1"]}, False),
        (
            {
                "type": "callout_linking",
                "page": 2,
                "must_be_linked_patterns": [r"callout<sup>\[\[NOTE:"],
                "must_not_be_linked_patterns": [r"Iohn\s*<sup>\[\[NOTE:"],
            },
            True,
        ),
        ({"type": "callout_linking", "page": 2, "must_be_linked_patterns": [r"Iohn\s*<sup>\[\[NOTE:"]}, False),
        (
            {
                "type": "table_check",
                "pages": [5, 6],
                "exact_table_count": 1,
                "min_columns": 20,
                "cells_contain_all": ["Row A"],
            },
            True,
        ),
        ({"type": "table_check", "pages": [5, 6], "exact_table_count": 1, "min_body_rows": 5}, False),
        ({"type": "list_items_order", "page": 7, "expected_prefixes": ["1.", "2."]}, True),
        ({"type": "list_items_order", "page": 7, "expected_prefixes": ["2.", "1."]}, False),
        (
            {
                "type": "page_geometry_check",
                "page": 10,
                "expect_not_transposed_upright": True,
                "expect_page_orientation": "rotated_cw_90",
            },
            True,
        ),
        ({"type": "page_geometry_check", "page": 9, "expect_not_transposed_upright": True}, False),
        ({"type": "section_not_ending_with_heading", "substring": "PART ONE"}, True),
        ({"type": "section_not_ending_with_heading", "substring": "PART TWO"}, False),
    ]
    for assertion, expected in cases:
        covered.add(assertion["type"])
        spread = {
            "spread_id": "synthetic",
            "book_id": "demo-book",
            "pdf_pages": [1],
            "defect_class": "unit",
            "polarity": "positive_fix",
            "expected_baseline_status": "PASS",
            "assertions": [assertion],
        }
        res = evaluate_spread(spread, ctx)
        assert res["actual_pass"] is expected, f"{assertion} -> {res['assertions'][0]['detail']}"

    assert covered == set(VALID_ASSERTION_TYPES), f"Untested assertion types: {set(VALID_ASSERTION_TYPES) - covered}"


def test_evaluate_assembly_key_polarity_and_cli_check(tmp_path: Path, capsys) -> None:
    key_dir = tmp_path / "benchmarks" / "assembly_key"
    (key_dir / "spreads").mkdir(parents=True)
    spreads = [
        {
            "spread_id": "pos-open",
            "status": "adjudicated",
            "book_id": "demo-book",
            "pdf_pages": [1],
            "printed_folios": ["1"],
            "defect_class": "demo_pos",
            "polarity": "positive_fix",
            "expected_baseline_status": "EXPECTED_OPEN",
            "scan_evidence": "Synthetic open defect.",
            "assertions": [{"type": "node_present", "page": 1, "kind": "paragraph", "contains_all": ["Fixed text"]}],
        },
        {
            "spread_id": "la-guard",
            "status": "adjudicated",
            "book_id": "demo-book",
            "pdf_pages": [1],
            "printed_folios": ["1"],
            "defect_class": "demo_la",
            "polarity": "leave_alone",
            "expected_baseline_status": "PASS",
            "scan_evidence": "Synthetic leave-alone.",
            "assertions": [{"type": "node_present", "page": 1, "kind": "paragraph", "contains_all": ["Keep me"]}],
        },
    ]
    for sp in spreads:
        (key_dir / "spreads" / f"{sp['spread_id']}.json").write_text(json.dumps(sp), encoding="utf-8")
    (key_dir / "manifest.json").write_text(
        json.dumps(
            {
                "version": ASSEMBLY_KEY_VERSION,
                "status": "adjudicated",
                "spreads": [f"spreads/{sp['spread_id']}.json" for sp in spreads],
            }
        ),
        encoding="utf-8",
    )

    good_ctx = make_book_context(
        book_id="demo-book",
        ast_doc={"sections": [{"nodes": [{"kind": "paragraph", "page_number": 1, "tagged_text": "Keep me"}]}]},
    )
    report_ok = evaluate_assembly_key(RepoPaths.from_root(tmp_path), key_dir=key_dir, contexts={"demo-book": good_ctx})
    assert report_ok["ok"] is True
    assert report_ok["leave_alone"]["passed"] == 1
    assert report_ok["positive_fix"]["expected_open"] == 1

    # Regressing a leave_alone spread fails ok=False
    bad_ctx = make_book_context(
        book_id="demo-book",
        ast_doc={"sections": [{"nodes": [{"kind": "paragraph", "page_number": 1, "tagged_text": "Broken"}]}]},
    )
    report_bad = evaluate_assembly_key(RepoPaths.from_root(tmp_path), key_dir=key_dir, contexts={"demo-book": bad_ctx})
    assert report_bad["ok"] is False
    assert report_bad["leave_alone"]["failures"] == ["la-guard"]

    # CLI wiring on synthetic repo with minimal book/run on disk
    (tmp_path / "collections").mkdir(parents=True)
    (tmp_path / "collections" / "col.toml").write_text('slug = "col"\ntitle = "Col"\n', encoding="utf-8")
    bdir = tmp_path / "books" / "demo-book"
    bdir.mkdir(parents=True)
    (bdir / "book.toml").write_text(
        '[book]\nbook_id = "demo-book"\ntitle = "Demo"\nauthors = ["A"]\ncollection = "col"\nactive_run_id = "r1"\n',
        encoding="utf-8",
    )
    rdir = tmp_path / "workspace" / "runs" / "demo-book" / "r1" / "ir"
    rdir.mkdir(parents=True)
    blocks_file = rdir / "blocks.json"
    blocks_file.write_text(
        json.dumps(
            {
                "book_id": "demo-book",
                "run_id": "r1",
                "page_count": 1,
                "pages": [{"page_number": 1, "status": "extracted", "page_orientation": "upright"}],
                "blocks": [
                    {
                        "block_id": "p0001-b0001",
                        "page_number": 1,
                        "type": "body",
                        "bbox": [100, 100, 800, 200],
                        "tagged_text": "Keep me.",
                        "plain_text": "Keep me.",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    rc = cli_main(["--root", str(tmp_path), "benchmark", "--assembly-key", "--check"])
    assert rc == 0
    cli_out = json.loads(capsys.readouterr().out)
    assert cli_out["ok"] is True
    assert cli_out["leave_alone"]["passed"] == 1

    # Regressing the leave_alone text must make --check return exit code 1
    blocks_file.write_text(
        json.dumps(
            {
                "book_id": "demo-book",
                "run_id": "r1",
                "page_count": 1,
                "pages": [{"page_number": 1, "status": "extracted", "page_orientation": "upright"}],
                "blocks": [
                    {
                        "block_id": "p0001-b0001",
                        "page_number": 1,
                        "type": "body",
                        "bbox": [100, 100, 800, 200],
                        "tagged_text": "Altered.",
                        "plain_text": "Altered.",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    rc_fail = cli_main(["--root", str(tmp_path), "benchmark", "--assembly-key", "--check"])
    assert rc_fail == 1
    cli_fail_out = json.loads(capsys.readouterr().out)
    assert cli_fail_out["ok"] is False
    assert cli_fail_out["leave_alone"]["failures"] == ["la-guard"]


def test_validate_assembly_key_rejects_malformed_spreads(tmp_path: Path) -> None:
    key_dir = tmp_path / "key"
    (key_dir / "spreads").mkdir(parents=True)
    (key_dir / "spreads" / "bad.json").write_text(
        json.dumps(
            {
                "spread_id": "bad",
                "status": "draft",
                "book_id": "demo",
                "pdf_pages": [1],
                "defect_class": "demo",
                "polarity": "leave_alone",
                "expected_baseline_status": "EXPECTED_OPEN",
                "expected_baseline_passing_indices": [0, 0, 5],
                "scan_evidence": "",
                "assertions": [{"type": "unknown_primitive", "bbox_region": [500, 0, 200, 1000]}],
            }
        ),
        encoding="utf-8",
    )
    (key_dir / "manifest.json").write_text(
        json.dumps({"version": ASSEMBLY_KEY_VERSION, "spreads": ["spreads/bad.json"]}), encoding="utf-8"
    )
    errs = validate_assembly_key_files(key_dir)
    assert any("invalid status" in e for e in errs)
    assert any("expected_baseline_status='PASS'" in e for e in errs)
    assert any("missing scan_evidence" in e for e in errs)
    assert any("unsupported type" in e for e in errs)
    assert any("invalid bbox_region" in e for e in errs)
    assert any("invalid expected_baseline_passing_indices" in e for e in errs)


def test_b1_b2_plate_caption_pairing_rejects_permutations_and_misspellings() -> None:
    repo = RepoPaths.from_root()
    key_dir = repo.root / "benchmarks" / "assembly_key" / "spreads"

    # 1. palas-p0103: shifted/mispaired captions MUST fail (even with 4 distinct captions)
    palas103_spread = json.loads((key_dir / "palas-p0103-plate-xxxi-captions.json").read_text(encoding="utf-8"))
    mispaired_ctx = make_book_context(
        book_id="palas-of-bengal",
        ast_doc={
            "sections": [
                {
                    "nodes": [
                        {
                            "kind": "figure",
                            "figure_id": "fig-019",
                            "page_number": 103,
                            "bbox": [75, 263, 221, 763],
                            "caption_tagged": "The Ramgaya image inscription of Mahendrapāla.—The year 8.",
                        },
                        {
                            "kind": "figure",
                            "figure_id": "fig-020",
                            "page_number": 103,
                            "bbox": [266, 284, 405, 713],
                            "caption_tagged": "The Vāsudeva temple inscription.",
                        },
                        {
                            "kind": "figure",
                            "figure_id": "fig-021",
                            "page_number": 103,
                            "bbox": [439, 64, 767, 936],
                            "caption_tagged": "The Indian Museum image inscription of Nārāyaṇapāla.—The year 9.",
                        },
                        {
                            "kind": "figure",
                            "figure_id": "fig-022",
                            "page_number": 103,
                            "bbox": [794, 126, 942, 875],
                            "caption_tagged": "The British Museum image inscription of Mahendrapāla.—The year 9.",
                        },
                    ]
                }
            ]
        },
    )
    res_bad = evaluate_spread(palas103_spread, mispaired_ctx)
    assert res_bad["actual_pass"] is False
    assert [a["passed"] for a in res_bad["assertions"]] == [True, False, False, False, True]

    # B2: normalized 'Rām-gayā' fails; printed 'Ramgaya' with correct pairing passes
    normalized_ctx = make_book_context(
        book_id="palas-of-bengal",
        ast_doc={
            "sections": [
                {
                    "nodes": [
                        {
                            "kind": "figure",
                            "figure_id": "fig-019",
                            "page_number": 103,
                            "bbox": [75, 263, 221, 763],
                            "caption_tagged": "The Rām-gayā image inscription of Mahendrapāla.—The year 8.",
                        },
                        {
                            "kind": "figure",
                            "figure_id": "fig-020",
                            "page_number": 103,
                            "bbox": [266, 284, 405, 713],
                            "caption_tagged": "The British Museum image inscription of Mahendrapāla.—The year 9.",
                        },
                        {
                            "kind": "figure",
                            "figure_id": "fig-021",
                            "page_number": 103,
                            "bbox": [439, 64, 767, 936],
                            "caption_tagged": "The Vāsudeva temple inscription.",
                        },
                        {
                            "kind": "figure",
                            "figure_id": "fig-022",
                            "page_number": 103,
                            "bbox": [794, 126, 942, 875],
                            "caption_tagged": "The Indian Museum image inscription of Nārāyaṇapāla.—The year 9.",
                        },
                    ]
                }
            ]
        },
    )
    assert evaluate_spread(palas103_spread, normalized_ctx)["actual_pass"] is False
    normalized_ctx.ast_doc["sections"][0]["nodes"][0]["caption_tagged"] = (
        "The Ramgaya image inscription of Mahendrapāla.—The year 8."
    )
    assert evaluate_spread(palas103_spread, normalized_ctx)["actual_pass"] is True

    # 2. madras2-p0017: top/bottom swap MUST fail
    madras17_spread = json.loads((key_dir / "madras2-p0017-plate-xiii-captions.json").read_text(encoding="utf-8"))
    swapped_madras = make_book_context(
        book_id="journey-from-madras-vol-ii",
        ast_doc={
            "sections": [
                {
                    "nodes": [
                        {
                            "kind": "figure",
                            "figure_id": "fig-001",
                            "page_number": 17,
                            "bbox": [210, 140, 824, 424],
                            "caption_tagged": "Fig 35. MADHU-GIRI OX.",
                        },
                        {
                            "kind": "figure",
                            "figure_id": "fig-002",
                            "page_number": 17,
                            "bbox": [205, 535, 818, 901],
                            "caption_tagged": "Fig 34. MADRAS OX.",
                        },
                    ]
                }
            ]
        },
    )
    assert evaluate_spread(madras17_spread, swapped_madras)["actual_pass"] is False

    # 3. mrm-p0103 leave-alone: permuted portrait captions MUST fail
    mrm_spread = json.loads((key_dir / "mrm-p0103-leave-alone-below-captions.json").read_text(encoding="utf-8"))
    permuted_mrm = make_book_context(
        book_id="modern-religious-movements-india",
        ast_doc={
            "sections": [
                {
                    "nodes": [
                        {
                            "kind": "figure",
                            "figure_id": "fig-005",
                            "page_number": 103,
                            "bbox": [93, 125, 449, 517],
                            "caption_tagged": "Sir N. G. Chandavarkar",
                        },
                        {
                            "kind": "figure",
                            "figure_id": "fig-006",
                            "page_number": 103,
                            "bbox": [517, 127, 872, 519],
                            "caption_tagged": "Mr. Justice Ranade",
                        },
                        {
                            "kind": "figure",
                            "figure_id": "fig-007",
                            "page_number": 103,
                            "bbox": [91, 559, 449, 882],
                            "caption_tagged": "Sir R. G. Bhandarkar",
                        },
                        {
                            "kind": "figure",
                            "figure_id": "fig-008",
                            "page_number": 103,
                            "bbox": [517, 558, 869, 883],
                            "caption_tagged": "Kharshedji Rustamji Cama",
                        },
                    ]
                }
            ]
        },
    )
    res_mrm = evaluate_spread(mrm_spread, permuted_mrm)
    assert res_mrm["actual_pass"] is False
    assert res_mrm["status"] == "FAIL"

    # 4. N5 palas-p0101: both 4-figure merged and 5-region 1-caption-2-strips assemblies pass
    palas101_spread = json.loads((key_dir / "palas-p0101-plate-xxx-captions.json").read_text(encoding="utf-8"))
    five_region_ctx = make_book_context(
        book_id="palas-of-bengal",
        ast_doc={
            "sections": [
                {
                    "nodes": [
                        {
                            "kind": "figure",
                            "figure_id": "fig-014",
                            "page_number": 101,
                            "bbox": [98, 49, 199, 930],
                            "caption_tagged": "Chandimau (now Indian Museum) image inscription of the 42nd year of Rāmapāla.",
                        },
                        {
                            "kind": "figure",
                            "figure_id": "fig-015",
                            "page_number": 101,
                            "bbox": [232, 329, 335, 673],
                            "caption_tagged": "Indian Museum image inscription of the 13th year of Vigrahapāla III.",
                        },
                        {
                            "kind": "figure",
                            "figure_id": "fig-016",
                            "page_number": 101,
                            "bbox": [387, 280, 792, 726],
                            "caption_tagged": "The Manda Inscription of Gopāla III.",
                        },
                        {
                            "kind": "figure",
                            "figure_id": "fig-017",
                            "page_number": 101,
                            "bbox": [840, 340, 950, 908],
                            "caption_tagged": "Bodh-Gayā image inscription of the 11th year of Mahīpāla I.",
                        },
                        {
                            "kind": "figure",
                            "figure_id": "fig-018",
                            "page_number": 101,
                            "bbox": [845, 120, 952, 314],
                            "caption_tagged": None,
                        },
                    ]
                }
            ]
        },
    )
    assert evaluate_spread(palas101_spread, five_region_ctx)["actual_pass"] is True
    five_region_ctx.ast_doc["sections"][0]["nodes"].pop()  # 4-figure merged assembly
    assert evaluate_spread(palas101_spread, five_region_ctx)["actual_pass"] is True


def test_b3_n1_n3_n4_n7_round2_hardening(tmp_path: Path) -> None:
    repo = RepoPaths.from_root()
    poi_spread = json.loads(
        (
            repo.root / "benchmarks" / "assembly_key" / "spreads" / "poi-p0438-0439-turko-iranian-spread-table.json"
        ).read_text(encoding="utf-8")
    )

    # B3 & N3: severed fragments fail, validly rejoined heading passes, and searchable text is not doubled
    rejoined_ctx = make_book_context(
        book_id="people-of-india",
        ast_doc={
            "sections": [
                {
                    "nodes": [
                        {
                            "kind": "heading",
                            "page_number": 438,
                            "tagged_text": "TURKO-IRANIAN TYPE.",
                            "plain_text": "TURKO-IRANIAN TYPE.",
                        },
                        {
                            "kind": "table",
                            "table_id": "tbl-001",
                            "start_page": 438,
                            "end_page": 439,
                            "column_count": 26,
                            "caption_tagged": "WESTERN PUNJAB, NORTH-WESTERN FRONTIER PROVINCE AND BALUCHISTAN.",
                            "header_rows": [],
                            "body_rows": [{"cells": [{"plain_text": "Pathan"}]}],
                        },
                    ]
                }
            ]
        },
    )
    assert evaluate_spread(poi_spread, rejoined_ctx)["actual_pass"] is True

    # Anchored regex check proves _node_searchable_plain does not double text (N3)
    anchored_spread = {
        "spread_id": "n3-anchored",
        "book_id": "people-of-india",
        "pdf_pages": [438],
        "defect_class": "unit",
        "polarity": "positive_fix",
        "expected_baseline_status": "PASS",
        "assertions": [{"type": "node_absent", "page": 438, "kind": "heading", "regex": r"^TURKO-IRANIAN TYPE\.$"}],
    }
    assert evaluate_spread(anchored_spread, rejoined_ctx)["actual_pass"] is False

    severed_ctx = make_book_context(
        book_id="people-of-india",
        ast_doc={
            "sections": [
                {
                    "nodes": [
                        {"kind": "heading", "page_number": 438, "tagged_text": "TURKO-IRA", "plain_text": "TURKO-IRA"},
                        {
                            "kind": "heading",
                            "page_number": 439,
                            "tagged_text": "NIAN TYPE.",
                            "plain_text": "NIAN TYPE.",
                        },
                    ]
                }
            ]
        },
    )
    res_sev = evaluate_spread(poi_spread, severed_ctx)
    assert [a["passed"] for a in res_sev["assertions"]] == [False, False, False]

    # N4: exact_table_count: 0 passes when 0 tables exist and fails when 1 table exists
    zero_tbl_spread = {
        "spread_id": "n4-zero-tables",
        "book_id": "demo",
        "pdf_pages": [1],
        "defect_class": "unit",
        "polarity": "positive_fix",
        "expected_baseline_status": "PASS",
        "assertions": [{"type": "table_check", "page": 1, "exact_table_count": 0}],
    }
    no_tbl_ctx = make_book_context(book_id="demo", ast_doc={"sections": [{"nodes": []}]})
    one_tbl_ctx = make_book_context(
        book_id="demo",
        ast_doc={"sections": [{"nodes": [{"kind": "table", "start_page": 1, "end_page": 1, "body_rows": []}]}]},
    )
    assert evaluate_spread(zero_tbl_spread, no_tbl_ctx)["actual_pass"] is True
    assert evaluate_spread(zero_tbl_spread, one_tbl_ctx)["actual_pass"] is False

    # N7: standalone 1-node part-divider section passes; multi-node section ending with PART TWO fails
    part_spread = {
        "spread_id": "n7-part-divider",
        "book_id": "demo",
        "pdf_pages": [81],
        "defect_class": "unit",
        "polarity": "positive_fix",
        "expected_baseline_status": "PASS",
        "assertions": [{"type": "section_not_ending_with_heading", "substring": "PART TWO"}],
    }
    standalone_part_ctx = make_book_context(
        book_id="demo",
        ast_doc={
            "sections": [
                {
                    "slug": "05-part-two",
                    "nodes": [
                        {"kind": "page_anchor", "page_number": 81},
                        {"kind": "heading", "page_number": 81, "tagged_text": "PART TWO"},
                    ],
                }
            ]
        },
    )
    trapped_part_ctx = make_book_context(
        book_id="demo",
        ast_doc={
            "sections": [
                {
                    "slug": "04-chapter-i",
                    "nodes": [
                        {"kind": "paragraph", "page_number": 80, "tagged_text": "Closing paragraph."},
                        {"kind": "heading", "page_number": 81, "tagged_text": "PART TWO"},
                    ],
                }
            ]
        },
    )
    assert evaluate_spread(part_spread, standalone_part_ctx)["actual_pass"] is True
    assert evaluate_spread(part_spread, trapped_part_ctx)["actual_pass"] is False

    # N1: expected_baseline_passing_indices ratchets sub-assertions & flags stale_expected_open
    key_dir = tmp_path / "key_n1"
    (key_dir / "spreads").mkdir(parents=True)
    n1_spread = {
        "spread_id": "n1-open",
        "status": "adjudicated",
        "book_id": "demo",
        "pdf_pages": [1],
        "printed_folios": ["1"],
        "defect_class": "demo_pos",
        "polarity": "positive_fix",
        "expected_baseline_status": "EXPECTED_OPEN",
        "expected_baseline_passing_indices": [1],
        "scan_evidence": "Sub-assertion 1 passes at baseline.",
        "assertions": [
            {"type": "node_present", "page": 1, "kind": "paragraph", "contains_all": ["Fixed prose"]},
            {"type": "node_present", "page": 1, "kind": "heading", "contains_all": ["Keep heading"]},
        ],
    }
    (key_dir / "spreads" / "n1-open.json").write_text(json.dumps(n1_spread), encoding="utf-8")
    (key_dir / "manifest.json").write_text(
        json.dumps({"version": ASSEMBLY_KEY_VERSION, "status": "adjudicated", "spreads": ["spreads/n1-open.json"]}),
        encoding="utf-8",
    )
    regressed_sub_ctx = make_book_context(
        book_id="demo",
        ast_doc={"sections": [{"nodes": [{"kind": "heading", "page_number": 1, "tagged_text": "Lost"}]}]},
    )
    rep_reg = evaluate_assembly_key(
        RepoPaths.from_root(tmp_path), key_dir=key_dir, contexts={"demo": regressed_sub_ctx}
    )
    assert rep_reg["ok"] is False
    assert rep_reg["positive_fix"]["unexpected_failures"] == ["n1-open"]
    assert rep_reg["spreads"][0]["regressed_baseline_indices"] == [1]

    fixed_all_ctx = make_book_context(
        book_id="demo",
        ast_doc={
            "sections": [
                {
                    "nodes": [
                        {"kind": "heading", "page_number": 1, "tagged_text": "Keep heading"},
                        {"kind": "paragraph", "page_number": 1, "tagged_text": "Fixed prose"},
                    ]
                }
            ]
        },
    )
    rep_stale = evaluate_assembly_key(RepoPaths.from_root(tmp_path), key_dir=key_dir, contexts={"demo": fixed_all_ctx})
    assert rep_stale["ok"] is True
    assert rep_stale["positive_fix"]["stale_expected_open_count"] == 1
    assert rep_stale["positive_fix"]["stale_expected_open"] == ["n1-open"]


def test_live_corpus_assembly_key_leave_alone_and_baseline() -> None:
    repo = RepoPaths.from_root()
    key_dir = repo.root / "benchmarks" / "assembly_key"
    _, spreads = load_assembly_key(key_dir)

    # Canonical workspace/runs/ is gitignored in CI; run live corpus check whenever present locally.
    for bid in sorted({s["book_id"] for s in spreads}):
        cfg = BookConfig.load(bid, paths=repo)
        if not cfg.active_run_id:
            pytest.skip(f"No active_run_id configured for {bid}")
        ir_path = repo.run_dir(bid, cfg.active_run_id, kind="canonical") / "ir" / "blocks.json"
        if not ir_path.is_file():
            pytest.skip(f"Local canonical IR not present for {bid}: {ir_path}")

    report = evaluate_assembly_key(repo)
    assert report["ok"] is True, {
        "leave_alone_failures": report["leave_alone"]["failures"],
        "unexpected_positive_failures": report["positive_fix"]["unexpected_failures"],
    }
    assert report["leave_alone"]["failed"] == 0
    assert report["leave_alone"]["passed"] == report["leave_alone"]["total"]
    assert report["positive_fix"]["failed"] == 0

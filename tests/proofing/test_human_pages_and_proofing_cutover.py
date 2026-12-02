"""Lossless `human_pages` codec, headless proofing shard export, `D37` local sign-off,
`/api/export` proofing intake, and Decision #9 re-extraction survival tests.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from akshara.cli import main as cli_main
from akshara.compiler.book_ast import build_book_ast
from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.maintenance import run_repo_doctor
from akshara.proofing import (
    blocks_to_dp_text,
    compute_reextraction_diffs_against_human_pages,
    dp_text_to_blocks,
    export_proofing_shards,
    intake_proofing_export,
    is_human_verified_record,
    is_two_person_verified_record,
    load_human_pages,
    load_proof_ledger,
    prepare_post_correction_blocks,
    record_machine_rereads,
    save_book_corrections,
    signoff_page_local,
)
from akshara.proofing.human_pages import parse_dp_metadata_header
from akshara.proofing.ledger import compute_page_text_sha256

REPO_ROOT = RepoPaths.from_root().root


def _setup_synthetic_book(tmp_path: Path) -> tuple[RepoPaths, dict]:
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(REPO_ROOT / sub, tmp_path / sub)
    repo = RepoPaths.from_root(tmp_path)
    BookConfig(
        book_id="dutt-sample",
        title="Economic History Sample",
        authors=["Romesh Dutt"],
        publication_year=1902,
        collection="indian-economic-history",
        archive_id="economichistory00dutt",
        active_run_id="run-v1",
    ).save(paths=repo)

    pages = [
        {"page_number": 1, "status": "extracted", "printed_folio": "1", "source_page_sha256": "1" * 64},
        {"page_number": 2, "status": "extracted", "printed_folio": "2", "source_page_sha256": "2" * 64},
    ]
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "running_header",
            "bbox": [80, 40, 920, 70],
            "tagged_text": "ECONOMIC HISTORY",
            "plain_text": "ECONOMIC HISTORY",
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 2,
            "type": "folio",
            "bbox": [880, 40, 920, 70],
            "tagged_text": "1",
            "plain_text": "1",
        },
        {
            "block_id": "p0001-b0003",
            "page_number": 1,
            "reading_order": 3,
            "type": "heading",
            "heading_level": 1,
            "bbox": [120, 100, 880, 150],
            "tagged_text": "CHAPTER I.",
            "plain_text": "CHAPTER I.",
        },
        {
            "block_id": "p0001-b0004",
            "page_number": 1,
            "reading_order": 4,
            "type": "margin_note",
            "bbox": [20, 180, 110, 240],
            "tagged_text": "<i>Diwani</i> grant.",
            "plain_text": "Diwani grant.",
            "style_spans": [{"start": 0, "end": 6, "style": "italic"}],
        },
        {
            "block_id": "p0001-b0005",
            "page_number": 1,
            "reading_order": 5,
            "type": "body",
            "bbox": [120, 180, 880, 420],
            "tagged_text": "The <sc>Dewani</sc> of Bengal was granted in 1765, as observations shew.<sup>1</sup>",
            "plain_text": "The Dewani of Bengal was granted in 1765, as observations shew.1",
            "continues_to_next": True,
        },
        {
            "block_id": "p0001-b0006",
            "page_number": 1,
            "reading_order": 6,
            "type": "verse",
            "bbox": [160, 440, 820, 560],
            "tagged_text": "First line of stanza\n   Indented second line\n\nSecond stanza opening",
            "plain_text": "First line of stanza\n   Indented second line\n\nSecond stanza opening",
        },
        {
            "block_id": "p0001-b0007",
            "page_number": 1,
            "reading_order": 7,
            "type": "footnote",
            "note_label": "1",
            "bbox": [120, 820, 880, 900],
            "tagged_text": "<sup>1</sup> Compare <i>Fifth Report</i>, p. 14.",
            "plain_text": "1 Compare Fifth Report, p. 14.",
        },
        {
            "block_id": "p0002-b0001",
            "page_number": 2,
            "reading_order": 1,
            "type": "folio",
            "bbox": [80, 40, 120, 70],
            "tagged_text": "2",
            "plain_text": "2",
        },
        {
            "block_id": "p0002-b0002",
            "page_number": 2,
            "reading_order": 2,
            "type": "body",
            "bbox": [120, 100, 880, 220],
            "tagged_text": "revenues collected in the subsequent fiscal years:",
            "plain_text": "revenues collected in the subsequent fiscal years:",
            "continues_from_prev": True,
        },
        {
            "block_id": "p0002-b0003",
            "page_number": 2,
            "reading_order": 3,
            "type": "table_row",
            "table_role": "header",
            "bbox": [120, 250, 880, 310],
            "cells": [
                {"text": "Year", "plain_text": "Year", "colspan": 1, "rowspan": 2},
                {"text": "Gross | Net (£)", "plain_text": "Gross | Net (£)", "colspan": 2, "rowspan": 1},
            ],
            "tagged_text": "Year | Gross | Net (£)",
            "plain_text": "Year | Gross | Net (£)",
        },
        {
            "block_id": "p0002-b0004",
            "page_number": 2,
            "reading_order": 4,
            "type": "table_row",
            "table_role": "data",
            "bbox": [120, 320, 880, 380],
            "cells": [
                {"text": "1765\n1766", "plain_text": "1765\n1766", "colspan": 1, "rowspan": 1},
                {"text": "1,600,000", "plain_text": "1,600,000", "colspan": 1, "rowspan": 1},
                {"text": "<unclear>900,000</unclear>", "plain_text": "900,000", "colspan": 1, "rowspan": 1},
            ],
            "tagged_text": "1765\n1766 | 1,600,000 | <unclear>900,000</unclear>",
            "plain_text": "1765\n1766 | 1,600,000 | 900,000",
        },
        {
            "block_id": "p0002-b0005",
            "page_number": 2,
            "reading_order": 5,
            "type": "table_row",
            "table_role": "total",
            "bbox": [120, 390, 880, 440],
            "cells": [
                {"text": "Total", "plain_text": "Total", "colspan": 1, "rowspan": 1},
                {"text": "1,600,000", "plain_text": "1,600,000", "colspan": 1, "rowspan": 1},
                {"text": "900,000", "plain_text": "900,000", "colspan": 1, "rowspan": 1},
            ],
            "tagged_text": "Total | 1,600,000 | 900,000",
            "plain_text": "Total | 1,600,000 | 900,000",
        },
    ]
    envelope: dict[str, Any] = {
        "version": "block-ir-v2",
        "book_id": "dutt-sample",
        "run_id": "run-v1",
        "page_count": 2,
        "pages": pages,
        "blocks": blocks,
    }
    run_dir = repo.run_dir("dutt-sample", "run-v1", kind="canonical")
    atomic_write_json(run_dir / "ir" / "blocks.json", envelope)
    return repo, envelope


def test_lossless_dp_codec_preserves_spans_pipes_stanzas_and_edits(tmp_path: Path) -> None:
    _repo, envelope = _setup_synthetic_book(tmp_path)
    post, _ = prepare_post_correction_blocks(envelope["blocks"], [])
    p1_blocks = [b for b in post if b["page_number"] == 1]
    p2_blocks = [b for b in post if b["page_number"] == 2]

    # 1. Zero-edit round-trip is bit-for-bit identical on both prose/verse/apparatus and 2D tables
    dp1, _ = blocks_to_dp_text(p1_blocks)
    assert "ECONOMIC HISTORY" not in dp1  # running_header hidden from volunteer editor
    assert "[@p0001-b0004 sidenote]" in dp1
    assert '[@p0001-b0007 footnote label="1"]' in dp1
    recon1, notes1 = dp_text_to_blocks(dp1, p1_blocks, page_number=1)
    assert recon1 == p1_blocks and notes1 == []
    assert compute_page_text_sha256(recon1) == compute_page_text_sha256(p1_blocks)

    dp2, _ = blocks_to_dp_text(p2_blocks)
    assert "Year {rowspan=2} | Gross \\| Net (£) {colspan=2}" in dp2
    assert "1765<br>1766 | 1,600,000 | <unclear>900,000</unclear>" in dp2
    recon2, notes2 = dp_text_to_blocks(dp2, p2_blocks, page_number=2)
    assert recon2 == p2_blocks and notes2 == []
    assert compute_page_text_sha256(recon2) == compute_page_text_sha256(p2_blocks)

    # 2. Editing a table cell + adding a [** printer note] preserves colspan/rowspan/role & records note
    edited_dp2 = dp2.replace("<unclear>900,000</unclear>", "905,000[** clear 5 on camera JP2]").replace(
        "Total | 1,600,000 | 900,000", "Total | 1,600,000 | 905,000"
    )
    edited_blocks, ed_notes = dp_text_to_blocks(edited_dp2, p2_blocks, page_number=2)
    assert ed_notes == ["[** clear 5 on camera JP2]"]
    hdr_row = next(b for b in edited_blocks if b["block_id"] == "p0002-b0003")
    assert hdr_row["cells"][0]["rowspan"] == 2
    assert hdr_row["cells"][1]["colspan"] == 2
    assert hdr_row["cells"][1]["text"] == "Gross | Net (£)"
    data_row = next(b for b in edited_blocks if b["block_id"] == "p0002-b0004")
    assert data_row["cells"][0]["text"] == "1765\n1766"
    assert data_row["cells"][2]["text"] == "905,000"
    assert "[**" not in data_row["tagged_text"]

    # 3. Unguarded codec edges bypassing dict(orig) fast-path: trailing backslash before pipe, mid-word note collapse, trailing --- header
    raw_cells_dp = '[@p0002-b0004 table_row role="data"]\nA\\\\|B | C\n'
    recon_pipe, _ = dp_text_to_blocks(raw_cells_dp, [], page_number=2)
    assert [c["text"] for c in recon_pipe[0]["cells"]] == ["A\\", "B", "C"]

    hdr_only, empty_body = parse_dp_metadata_header("akshara-page: 2\nprinted_folio: 14\n---")
    assert hdr_only == {"akshara-page": "2", "printed_folio": "14"} and empty_body == ""

    note_blocks, note_list = dp_text_to_blocks(
        "[@p0002-b0001 body]\nFoo [** check ink] bar and <i>baz</i>\n", [], page_number=2
    )
    assert note_list == ["[** check ink]"]
    assert note_blocks[0]["tagged_text"] == "Foo bar and <i>baz</i>"


def test_export_proofing_shards_iiif_zero_based_and_honest_machine_state(tmp_path: Path) -> None:
    repo, envelope = _setup_synthetic_book(tmp_path)
    # Record a machine re-read on page 1: must STILL export as state == 'machine', never 'verified'
    verif_path = tmp_path / "verif.json"
    atomic_write_json(
        verif_path,
        {
            "book_id": "dutt-sample",
            "base_run_id": "run-v1",
            "verify_id": "vh-1",
            "verifications": [
                {"page_number": 1, "block_id": "p0001-b0005", "verdict": "confirmed_original_compositor_ink"}
            ],
        },
    )
    record_machine_rereads("dutt-sample", verif_path, pages=envelope["pages"], paths=repo)

    out_dir = tmp_path / "exported_shards"
    res = export_proofing_shards("dutt-sample", out_dir=out_dir, paths=repo)
    assert res["total_pages"] == 2
    assert res["human_progress"] == {"machine": 2, "proofread": 0, "verified": 0, "problem": 0}

    shard1 = json.loads((out_dir / "pages" / "p0001.json").read_text(encoding="utf-8"))
    shard2 = json.loads((out_dir / "pages" / "p0002.json").read_text(encoding="utf-8"))
    assert shard1["iiif_service_url"] == "https://iiif.archive.org/iiif/economichistory00dutt$0"
    assert shard2["iiif_service_url"] == "https://iiif.archive.org/iiif/economichistory00dutt$1"
    assert shard1["ia_thumb_url"] == "https://archive.org/download/economichistory00dutt/page/n0_w1000.jpg"
    assert shard1["state"] == "machine"
    assert shard1["source_page_sha256"] == "1" * 64
    assert "/home/" not in (out_dir / "manifest.json").read_text(encoding="utf-8")


def test_d37_local_signoff_unlocks_source_certified_and_rejects_generic_handles(tmp_path: Path) -> None:
    repo, _envelope = _setup_synthetic_book(tmp_path)

    with pytest.raises(ValueError, match="non-generic"):
        signoff_page_local("dutt-sample", page_numbers=[1], reviewer="community", paths=repo)

    # Fix the <unclear> cell on page 2 via --dp-file and sign off pages 1 & 2 as single human ('bhuvanesh')
    shards = export_proofing_shards("dutt-sample", out_dir=tmp_path / "shards", paths=repo)
    dp2_clean = shards["page_records"][1]["dp_text"].replace("<unclear>900,000</unclear>", "900,000")
    dp2_file = tmp_path / "p0002_edited.txt"
    dp2_file.write_text(dp2_clean, encoding="utf-8")

    assert (
        cli_main(["--root", str(tmp_path), "signoff-page", "dutt-sample", "--pages", "1", "--reviewer", "bhuvanesh"])
        == 0
    )
    assert (
        cli_main(
            [
                "--root",
                str(tmp_path),
                "signoff-page",
                "dutt-sample",
                "--pages",
                "2",
                "--reviewer",
                "bhuvanesh",
                "--dp-file",
                str(dp2_file),
            ]
        )
        == 0
    )

    ledger = load_proof_ledger("dutt-sample", paths=repo)
    assert is_human_verified_record(ledger["pages"]["1"]) is True
    assert is_two_person_verified_record(ledger["pages"]["1"]) is False

    book = BookConfig.load("dutt-sample", paths=repo)
    env = json.loads((repo.find_run_dir("dutt-sample", "run-v1") / "ir" / "blocks.json").read_text(encoding="utf-8"))
    ast_doc = build_book_ast(book, env, paths=repo)
    assert ast_doc["edition_tier"] == "source_certified"
    prov = ast_doc["quality_summary"]["readiness"]["provenance_statement"]
    assert "2 of 2 pages verified by a person" in prov
    assert "two people" not in prov


def test_intake_proofing_export_and_reextraction_survival_decision_9(tmp_path: Path) -> None:
    repo, envelope = _setup_synthetic_book(tmp_path)

    # Seed an old anchor correction on page 2 that would break if page 2 is re-extracted with new text
    save_book_corrections(
        "dutt-sample",
        [
            {
                "correction_id": "dutt-sample-p0002-old",
                "page_number": 2,
                "op": "set_text",
                "block_id_hint": "p0002-b0002",
                "anchor_text": "revenues collected in the subsequent fiscal years:",
                "replacement_tagged_text": "revenues collected in the following fiscal years:",
                "reviewer": "machine-pass",
            }
        ],
        paths=repo,
    )

    shards = export_proofing_shards("dutt-sample", out_dir=tmp_path / "shards", paths=repo)
    dp1 = shards["page_records"][0]["dp_text"]
    dp2_human = (
        shards["page_records"][1]["dp_text"]
        .replace("following fiscal years:", "subsequent fiscal years (verified on scan):")
        .replace("<unclear>900,000</unclear>", "900,000")
    )

    # Simulate /api/export payload from akshara_proofing Worker:
    # - Page 1: 1-person verified by c_9m2p4x (last_author_id == verified_by_id)
    # - Page 2: 2-person verified (P1 = c_7f3k9q, P2 = c_9m2p4x)
    export_json = tmp_path / "worker_export.json"
    atomic_write_json(
        export_json,
        {
            "exported_at": "2026-11-20T12:00:00Z",
            "pages": [
                {
                    "book_id": "dutt-sample",
                    "page_number": 1,
                    "printed_folio": "1",
                    "state": "verified",
                    "source_page_sha256": "1" * 64,
                    "current_text": dp1,
                    "last_author_id": "c_9m2p4x",
                    "verified_by_id": "c_9m2p4x",
                    "updated_at": "2026-11-20T11:55:00Z",
                },
                {
                    "book_id": "dutt-sample",
                    "page_number": 2,
                    "printed_folio": "2",
                    "state": "verified",
                    "source_page_sha256": "2" * 64,
                    "current_text": dp2_human,
                    "last_author_id": "c_7f3k9q",
                    "verified_by_id": "c_9m2p4x",
                    "updated_at": "2026-11-20T11:58:00Z",
                },
            ],
            "events": [],
            "contributors": [],
        },
    )

    summary = intake_proofing_export(export_json, paths=repo)
    assert summary["books"]["dutt-sample"]["verified_pages"] == 2

    ledger = load_proof_ledger("dutt-sample", paths=repo)
    assert is_two_person_verified_record(ledger["pages"]["1"]) is False
    assert is_two_person_verified_record(ledger["pages"]["2"]) is True
    assert ledger["pages"]["2"]["p1_reviewer"] == "c_7f3k9q"
    assert ledger["pages"]["2"]["reviewer"] == "c_9m2p4x"
    assert len(load_human_pages("dutt-sample", paths=repo)) == 2

    # Doctor validates human_pages schema cleanly
    doc_rep = run_repo_doctor(paths=repo)
    assert not [i for i in doc_rep["issues"] if i["severity"] == "error"]

    # Decision #9 Re-Extraction Survival Test:
    # Create a new model run `run-v2` on the SAME physical scans (matching source_page_sha256),
    # where page 2 has completely new block IDs and corrupted model text.
    reextracted_blocks = [b for b in envelope["blocks"] if b["page_number"] == 1] + [
        {
            "block_id": "p0002-newmodel-99",
            "page_number": 2,
            "reading_order": 1,
            "type": "body",
            "bbox": [120, 100, 880, 400],
            "tagged_text": "COMPLETELY DIFFERENT CORRUPTED MODEL READ ON RE-EXTRACTION.",
            "plain_text": "COMPLETELY DIFFERENT CORRUPTED MODEL READ ON RE-EXTRACTION.",
        }
    ]
    reextracted_env: dict[str, Any] = {**envelope, "run_id": "run-v2", "blocks": reextracted_blocks}
    atomic_write_json(repo.run_dir("dutt-sample", "run-v2", kind="canonical") / "ir" / "blocks.json", reextracted_env)

    diffs = compute_reextraction_diffs_against_human_pages(
        "dutt-sample", reextracted_blocks, reextracted_env["pages"], paths=repo
    )
    assert [d["page_number"] for d in diffs] == [2]

    book = BookConfig.load("dutt-sample", paths=repo)
    ast_v2 = build_book_ast(book, reextracted_env, paths=repo)
    assert ast_v2["edition_tier"] == "source_certified"
    assert ast_v2["quality_summary"]["corrections"]["unmatched"] == 0
    assert ast_v2["quality_summary"]["corrections"]["human_pages_applied"] == [1, 2]
    assert "(1 independently by two people)" in ast_v2["quality_summary"]["readiness"]["provenance_statement"]
    full_json = json.dumps(ast_v2)
    assert "verified on scan" in full_json
    assert "CORRUPTED MODEL READ" not in full_json

    # If the physical scan of page 2 changes (different source_page_sha256), human_page is marked stale, not misapplied
    different_scan_pages = [
        {"page_number": 1, "status": "extracted", "printed_folio": "1", "source_page_sha256": "1" * 64},
        {"page_number": 2, "status": "extracted", "printed_folio": "2", "source_page_sha256": "f" * 64},
    ]
    _post_diff, rep_diff = prepare_post_correction_blocks(
        reextracted_blocks,
        [],
        book_id="dutt-sample",
        pages=different_scan_pages,
        paths=repo,
    )
    assert rep_diff["stale_human_pages"] == [2]


def test_originals_report_iiif_and_edited_verify_single_person_guard(tmp_path: Path) -> None:
    repo, _envelope = _setup_synthetic_book(tmp_path)

    # 1. Exact IIIF v3 camera-leaf service URL from `.originals.report.json` (handling _0001.jp2 / mid-book skips)
    atomic_write_json(
        repo.sources_dir / "dutt-sample.originals.report.json",
        {
            "version": "originals-report-v1",
            "book_id": "dutt-sample",
            "archive_id": "economichistory00dutt",
            "archive_files": {"jp2_zip": "economichistory00dutt_jp2.zip"},
            "pages": [
                {"page_number": 1, "leaf": "economichistory00dutt_0001.jp2"},
                {"page_number": 2, "leaf": "economichistory00dutt_0004.jp2"},
            ],
        },
    )
    shard_dir = tmp_path / "shards_v3"
    export_proofing_shards("dutt-sample", out_dir=shard_dir, paths=repo)
    s2 = json.loads((shard_dir / "pages" / "p0002.json").read_text(encoding="utf-8"))
    assert s2["iiif_service_url"] == (
        "https://iiif.archive.org/image/iiif/3/"
        "economichistory00dutt%2Feconomichistory00dutt_jp2.zip%2Feconomichistory00dutt_jp2%2Feconomichistory00dutt_0004.jp2"
    )

    # 2. P0-2 Anti-False-2-Person Guard:
    # Alice drafts page 1 (`proofread`), then Bob edits the text and Save-&-Verifies (`last_author == verified_by == bob`).
    # Must NOT credit Alice as `p1_reviewer` because Alice never saw Bob's edited text!
    exp1 = tmp_path / "exp1.json"
    atomic_write_json(
        exp1,
        {
            "pages": [
                {
                    "book_id": "dutt-sample",
                    "page_number": 1,
                    "printed_folio": "1",
                    "state": "proofread",
                    "source_page_sha256": "1" * 64,
                    "current_text": s2["dp_text"],
                    "last_author_id": "alice_p1",
                    "verified_by_id": None,
                }
            ]
        },
    )
    intake_proofing_export(exp1, paths=repo)
    assert load_proof_ledger("dutt-sample", paths=repo)["pages"]["1"]["status"] == "p1_proofed"

    exp2 = tmp_path / "exp2.json"
    atomic_write_json(
        exp2,
        {
            "pages": [
                {
                    "book_id": "dutt-sample",
                    "page_number": 1,
                    "printed_folio": "1",
                    "state": "verified",
                    "source_page_sha256": "1" * 64,
                    "current_text": "[@p0001-b0001]\nBob rewrote this paragraph against scan.\n",
                    "last_author_id": "bob_trusted",
                    "verified_by_id": "bob_trusted",
                },
                {
                    "book_id": "dutt-sample",
                    "page_number": 2,
                    "printed_folio": "2",
                    "state": "verified",
                    "source_page_sha256": "",  # missing scan hash must fail closed
                    "current_text": s2["dp_text"],
                    "last_author_id": "bob_trusted",
                    "verified_by_id": "bob_trusted",
                },
            ]
        },
    )
    res2 = intake_proofing_export(exp2, paths=repo)
    assert res2["books"]["dutt-sample"]["skipped_scan_mismatch"] == [2]
    l_p1 = load_proof_ledger("dutt-sample", paths=repo)["pages"]["1"]
    hp_p1 = load_human_pages("dutt-sample", paths=repo)[1]
    assert is_two_person_verified_record(l_p1) is False
    assert "p1_reviewer" not in l_p1
    assert hp_p1["verification_level"] == 1
    assert hp_p1["p1_reviewer"] is None

    # 3. Changing block type from heading -> body drops stale `heading_level`
    retyped_blocks, _ = dp_text_to_blocks(
        "[@h1]\nPlain paragraph now.\n",
        [
            {
                "block_id": "h1",
                "page_number": 1,
                "reading_order": 1,
                "type": "heading",
                "heading_level": 2,
                "bbox": [0, 0, 10, 10],
                "tagged_text": "Old",
                "plain_text": "Old",
            }
        ],
        page_number=1,
    )
    assert retyped_blocks[0]["type"] == "body"
    assert "heading_level" not in retyped_blocks[0]

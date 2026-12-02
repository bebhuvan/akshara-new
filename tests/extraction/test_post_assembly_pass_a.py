"""Pass A structural conservation, lock precedence, and chapter-map curatorial tests for `audit-book`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from akshara.core.atomic import atomic_write_json
from akshara.extraction.audit_pass_a import (
    build_ast_structural_digest,
    chunk_structural_digest,
    discover_locks,
    validate_chapter_map_proposal,
    verify_pass_a_char_conservation,
)
from akshara.extraction.post_assembly_audit import (
    run_post_assembly_audit,
)
from akshara.proofing import intake_community_proposal
from akshara.proofing.human_pages import save_human_page
from akshara.proofing.ledger import compute_page_text_sha256
from akshara.providers.base import MockProvider, ProviderRequest
from tests.extraction.post_assembly_fixtures import (
    setup_demo_repo as _setup_demo_repo,
)
from tests.extraction.post_assembly_fixtures import (
    stub_gate3_external_validators,
)


def test_4_layer_precedence_human_and_canonical_locks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stub_gate3_external_validators(monkeypatch)
    pages = [
        {"page_number": i, "status": "extracted", "source_page_sha256": f"{i}" * 64, "printed_folio": str(i)}
        for i in range(1, 5)
    ]
    blocks = [
        {
            "block_id": f"p000{i}-b0001",
            "page_number": i,
            "reading_order": 1,
            "type": "body",
            "bbox": [80, 150, 900, 300],
            "tagged_text": f"The shew of force at <unclear>place{i}</unclear> remained.",
            "plain_text": f"The shew of force at place{i} remained.",
            "style_spans": [],
        }
        for i in range(1, 5)
    ]
    repo, _, _ = _setup_demo_repo(tmp_path, pages=pages, blocks=blocks)

    # Layer 3 (human_pages + proof_ledger signoff_method=="human") on p1 & p2
    save_human_page(
        "demo-audit-vol",
        page_number=1,
        source_page_sha256="1" * 64,
        page_blocks=[
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "body",
                "tagged_text": "Human leaf 1",
                "plain_text": "Human leaf 1",
            }
        ],
        reviewer="alice-proofreader",
        paths=repo,
    )
    atomic_write_json(
        repo.book_dir("demo-audit-vol") / "proof_ledger.json",
        {
            "version": "proof-ledger-v3",
            "book_id": "demo-audit-vol",
            "pages": {
                "2": {
                    "page_number": 2,
                    "status": "verified",
                    "signoff_method": "human",
                    "source_page_sha256": "2" * 64,
                    "page_text_sha256": compute_page_text_sha256([blocks[1]]),
                    "reviewer": "human-editor",
                    "verified_at": "2026-01-01T00:00:00+00:00",
                    "attestation": {"channel": "local_signoff", "proposal_sha256": "c" * 64},
                }
            },
        },
    )
    # Layer 2 (canonical.json) locking p0003-b0001
    atomic_write_json(
        repo.book_dir("demo-audit-vol") / "corrections" / "canonical.json",
        {
            "version": "correction-v2",
            "book_id": "demo-audit-vol",
            "run_id": "run-1",
            "reviewer": "editor",
            "corrections": [
                {
                    "correction_id": "canon-1",
                    "page_number": 3,
                    "block_id_hint": "p0003-b0001",
                    "anchor_text": "The shew of force at place3 remained.",
                    "op": "set_text",
                    "replacement_tagged_text": "The shew of force at Patan remained.",
                    "reviewer": "editor",
                }
            ],
        },
    )

    locks = discover_locks("demo-audit-vol", blocks, recheck_canonical=False, paths=repo)
    assert locks["human_locked_pages"] == {1, 2}
    assert "p0003-b0001" in locks["canonical_locked_blocks"]

    pass_a_settings: list[dict[str, Any]] = []

    def _responder(req: ProviderRequest) -> dict[str, Any]:
        if req.schema_name == "post_assembly_structural_audit":
            pass_a_settings.append(dict(req.settings))
            return {
                "structural_corrections": [
                    {
                        "page_number": 1,
                        "block_id": "p0001-b0001",
                        "op": "set_type",
                        "replacement_type": "heading",
                        "rationale": "should skip p1",
                    },
                    {
                        "page_number": 2,
                        "block_id": "p0002-b0001",
                        "op": "set_type",
                        "replacement_type": "heading",
                        "rationale": "should skip p2",
                    },
                    {
                        "page_number": 3,
                        "block_id": "p0003-b0001",
                        "op": "set_type",
                        "replacement_type": "heading",
                        "rationale": "should skip canonical",
                    },
                ],
                "chapter_map_proposal": [],
                "crop_escalations": [],
            }
        return {
            "printed_folio": "4",
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [{"type": "body", "bbox": [80, 150, 900, 300], "text": "The shew of force at Multan remained."}],
        }

    report = run_post_assembly_audit(
        "demo-audit-vol",
        audit_id="t-locks",
        no_compile=True,
        build_portals=False,
        provider_override=MockProvider(responder=_responder),
        paths=repo,
    )
    assert report["kept_corrections_count"] == 1
    assert len(pass_a_settings) == 1
    assert pass_a_settings[0].get("max_output_tokens") == 65536
    auto_qa = json.loads((repo.book_dir("demo-audit-vol") / "corrections" / "auto_qa.json").read_text(encoding="utf-8"))
    assert auto_qa["generated_by"].startswith("audit-book:")
    assert "page_signoffs" not in auto_qa
    assert [c["page_number"] for c in auto_qa["corrections"]] == [4]
    assert "Multan" in auto_qa["corrections"][0]["replacement_tagged_text"]
    assert (
        "canonical.json"
        in [p.name for p in sorted((repo.book_dir("demo-audit-vol") / "corrections").glob("*.json"))][-1]
    )

    # generated_by files may never carry page_signoffs through intake_community_proposal
    bad_prop = tmp_path / "bad_prop.json"
    atomic_write_json(
        bad_prop,
        {**auto_qa, "page_signoffs": [{"page_number": 4, "status": "verified", "reviewer": "bot"}]},
    )
    with pytest.raises(ValueError, match="never page sign-offs"):
        intake_community_proposal("demo-audit-vol", bad_prop, paths=repo)


def test_pass_a_hard_gate1_char_conservation_and_escalation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stub_gate3_external_validators(monkeypatch)
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "margin_note",
            "bbox": [80, 120, 880, 360],
            "tagged_text": "Wide body prose misclassified as margin note. It has two full sentences.",
            "plain_text": "Wide body prose misclassified as margin note. It has two full sentences.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 2,
            "type": "body",
            "bbox": [80, 380, 900, 480],
            "tagged_text": "Side Title. <i>Ancient</i> revenue in Bengal.",
            "plain_text": "Side Title. Ancient revenue in Bengal.",
            "style_spans": [],
        },
    ]
    by_p = {1: blocks}

    # Valid set_type preserves 100% characters
    acc_type, rej_type = verify_pass_a_char_conservation(
        {
            "page_number": 1,
            "block_id": "p0001-b0001",
            "op": "set_type",
            "replacement_type": "body",
            "rationale": "wide",
        },
        by_p,
        audit_id="t1",
        seq_idx=1,
        locked_pages=set(),
        locked_blocks=set(),
        model_name="mock",
    )
    assert acc_type is not None and acc_type["replacement_type"] == "body"
    assert rej_type is None

    # Exact split_block preserves inline <i> tags
    acc_split, _ = verify_pass_a_char_conservation(
        {
            "page_number": 1,
            "block_id": "p0001-b0002",
            "op": "split_block",
            "split_blocks": [
                {"type": "margin_note", "tagged_text": "Side Title."},
                {"type": "body", "tagged_text": "<i>Ancient</i> revenue in Bengal."},
            ],
            "rationale": "margin heading",
        },
        by_p,
        audit_id="t1",
        seq_idx=2,
        locked_pages=set(),
        locked_blocks=set(),
        model_name="mock",
    )
    assert acc_split is not None

    # 1-char mutation or dropped <i> tag fails Hard Gate 1 and escalates to Pass B layout_seam
    acc_mut, rej_mut = verify_pass_a_char_conservation(
        {
            "page_number": 1,
            "block_id": "p0001-b0002",
            "op": "split_block",
            "split_blocks": [
                {"type": "margin_note", "tagged_text": "Side Title."},
                {"type": "body", "tagged_text": "Ancient revenues in Bengal."},
            ],
            "rationale": "mutated",
        },
        by_p,
        audit_id="t1",
        seq_idx=3,
        locked_pages=set(),
        locked_blocks=set(),
        model_name="mock",
    )
    assert acc_mut is None
    assert rej_mut is not None and rej_mut["mode"] == "layout_seam"

    # Guard: set_type table_caption without following table_row, and top-band margin_note fragment, are ignored
    hdr_frag = {
        "block_id": "p0001-b0000",
        "page_number": 1,
        "reading_order": 0,
        "type": "heading",
        "bbox": [80, 45, 220, 72],
        "tagged_text": "[CHAP.",
        "plain_text": "[CHAP.",
        "style_spans": [],
    }
    assert verify_pass_a_char_conservation(
        {
            "page_number": 1,
            "block_id": "p0001-b0001",
            "op": "set_type",
            "replacement_type": "table_caption",
            "rationale": "page label",
        },
        by_p,
        audit_id="t1",
        seq_idx=4,
        locked_pages=set(),
        locked_blocks=set(),
        model_name="mock",
    ) == (None, None)

    # Guard: set_type table_caption when next non-furniture block is ALREADY table_caption must be rejected
    # (otherwise BookAST pending_table_caption overwrites and drops "TABLE I").
    by_p_caps = {
        1: [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "heading",
                "bbox": [80, 100, 900, 140],
                "tagged_text": "TABLE I",
                "plain_text": "TABLE I",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0002",
                "page_number": 1,
                "reading_order": 2,
                "type": "running_header",
                "bbox": [80, 40, 900, 70],
                "tagged_text": "HEADER",
                "plain_text": "HEADER",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0003",
                "page_number": 1,
                "reading_order": 3,
                "type": "table_caption",
                "bbox": [80, 150, 900, 190],
                "tagged_text": "General Statement",
                "plain_text": "General Statement",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0004",
                "page_number": 1,
                "reading_order": 4,
                "type": "table_row",
                "table_role": "data",
                "bbox": [80, 200, 900, 250],
                "tagged_text": "A | 1",
                "plain_text": "A | 1",
                "cells": [{"text": "A"}, {"text": "1"}],
                "style_spans": [],
            },
        ]
    }
    assert verify_pass_a_char_conservation(
        {
            "page_number": 1,
            "block_id": "p0001-b0001",
            "op": "set_type",
            "replacement_type": "table_caption",
            "rationale": "consecutive table caption would overwrite General Statement",
        },
        by_p_caps,
        audit_id="t1",
        seq_idx=5,
        locked_pages=set(),
        locked_blocks=set(),
        model_name="mock",
    ) == (None, None)
    assert verify_pass_a_char_conservation(
        {
            "page_number": 1,
            "block_id": "p0001-b0000",
            "op": "set_type",
            "replacement_type": "margin_note",
            "rationale": "header frag",
        },
        {1: [hdr_frag, *blocks]},
        audit_id="t1",
        seq_idx=5,
        locked_pages=set(),
        locked_blocks=set(),
        model_name="mock",
    ) == (None, None)

    page_lbl = {
        "block_id": "p0001-b0009",
        "page_number": 1,
        "reading_order": 0,
        "type": "table_caption",
        "bbox": [820, 140, 910, 175],
        "tagged_text": "PAGE",
        "plain_text": "PAGE",
        "style_spans": [],
    }
    assert verify_pass_a_char_conservation(
        {
            "page_number": 1,
            "block_id": "p0001-b0009",
            "op": "set_type",
            "replacement_type": "heading",
            "rationale": "spurious TOC column header",
        },
        {1: [page_lbl]},
        audit_id="t1",
        seq_idx=6,
        locked_pages=set(),
        locked_blocks=set(),
        model_name="mock",
    ) == (None, None)

    # End-to-end: Pass A mutation escalates into Pass B layout_seam request
    repo, _, _ = _setup_demo_repo(tmp_path, blocks=blocks)
    seen_pass_b: list[str] = []

    pass_a_settings: list[dict[str, Any]] = []

    def _responder(req: ProviderRequest) -> dict[str, Any]:
        if req.schema_name == "post_assembly_structural_audit":
            pass_a_settings.append(dict(req.settings))
            return {
                "structural_corrections": [
                    {
                        "page_number": 1,
                        "block_id": "p0001-b0001",
                        "op": "set_type",
                        "replacement_type": "body",
                        "rationale": "reclassify body",
                    },
                    {
                        "page_number": 1,
                        "block_id": "p0001-b0002",
                        "op": "split_block",
                        "split_blocks": [
                            {"type": "margin_note", "tagged_text": "Side Title."},
                            {"type": "body", "tagged_text": "Ancient revenue in Bengall."},
                        ],
                        "rationale": "bad typo in Pass A",
                    },
                ],
                "chapter_map_proposal": [],
                "crop_escalations": [],
            }
        seen_pass_b.append(req.dynamic_suffix or "")
        return {
            "printed_folio": "1",
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [
                {"type": "margin_note", "bbox": [80, 380, 260, 420], "text": "Side Title."},
                {"type": "body", "bbox": [270, 380, 900, 480], "text": "<i>Ancient</i> revenue in Bengal."},
            ],
        }

    report = run_post_assembly_audit(
        "demo-audit-vol",
        audit_id="t-passa-esc",
        no_compile=True,
        build_portals=False,
        provider_override=MockProvider(responder=_responder),
        paths=repo,
    )
    assert report["pass_a_corrections"] == 1
    assert report["pass_a_escalations"] == 1
    assert any("layout_seam" in s for s in seen_pass_b)
    assert report["kept_corrections_count"] == 2


def test_three_part_chapter_map_curatorial_rule(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stub_gate3_external_validators(monkeypatch)
    pages = [
        {"page_number": i, "status": "extracted", "source_page_sha256": f"{i:02x}" * 32, "printed_folio": str(i)}
        for i in range(1, 27)
    ]
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "toc_entry",
            "bbox": [80, 100, 900, 140],
            "tagged_text": "Part I. Geography",
            "plain_text": "Part I. Geography",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 2,
            "type": "toc_entry",
            "bbox": [80, 150, 900, 190],
            "tagged_text": "Appendix A. Statistics",
            "plain_text": "Appendix A. Statistics",
            "style_spans": [],
        },
    ] + [
        {
            "block_id": f"p{i:04d}-b0001",
            "page_number": i,
            "reading_order": 1,
            "type": "body",
            "bbox": [80, 100, 900, 700],
            "tagged_text": f"Continuous discourse paragraph for leaf {i}.",
            "plain_text": f"Continuous discourse paragraph for leaf {i}.",
            "style_spans": [],
        }
        for i in range(2, 27)
    ]

    valid_proposal = [
        {
            "kind": "frontmatter",
            "title": "Contents",
            "start_page": 1,
            "end_page": 1,
            "start_block_id": "p0001-b0001",
            "end_block_id": "p0001-b0002",
        },
        {
            "kind": "chapter",
            "title": "Part I. Geography",
            "start_page": 2,
            "end_page": 13,
            "start_block_id": "p0002-b0001",
            "end_block_id": "p0013-b0001",
        },
        {
            "kind": "appendix",
            "title": "Appendix A. Statistics",
            "start_page": 14,
            "end_page": 26,
            "start_block_id": "p0014-b0001",
            "end_block_id": "p0026-b0001",
        },
    ]
    # Rule 2: human-locked map cannot be replaced
    assert (
        validate_chapter_map_proposal(valid_proposal, blocks, pages, chapter_map_human_locked=True, model_name="mock")
        is None
    )
    # Non-contiguous proposal (gap between leaf 12 and 14) is rejected
    gapped = [
        dict(valid_proposal[0]),
        {**valid_proposal[1], "end_page": 12, "end_block_id": "p0012-b0001"},
        dict(valid_proposal[2]),
    ]
    assert (
        validate_chapter_map_proposal(gapped, blocks, pages, chapter_map_human_locked=False, model_name="mock") is None
    )

    # Valid monolithic unheaded book gets stamped generated_by chapter_map.json
    repo, book, _ = _setup_demo_repo(tmp_path, pages=pages, blocks=blocks)

    def _responder(req: ProviderRequest) -> dict[str, Any]:
        return {"structural_corrections": [], "chapter_map_proposal": valid_proposal, "crop_escalations": []}

    rep = run_post_assembly_audit(
        "demo-audit-vol",
        audit_id="t-cmap",
        audit_pass="structural",
        build_portals=False,
        provider_override=MockProvider(responder=_responder),
        paths=repo,
    )
    assert rep["chapter_map_written"] is True
    cmap = json.loads((repo.book_dir("demo-audit-vol") / "chapter_map.json").read_text(encoding="utf-8"))
    assert cmap["generated_by"].startswith("audit-book:")
    ast_doc = json.loads(
        (repo.edition_dir(book.collection, "demo-audit-vol") / "book_ast.json").read_text(encoding="utf-8")
    )
    assert len(ast_doc["sections"]) == 3

    # Test chunking overlap when digest exceeds max_est_tokens
    digest = build_ast_structural_digest(
        book, blocks, ast_doc, [], locked_pages=set(), locked_blocks=set(), chapter_map_human_locked=False
    )
    chunks = chunk_structural_digest(digest, max_est_tokens=50)
    assert len(chunks) >= 2 and all("window_pages" in ch for ch in chunks)

"""Offline MockProvider unit & regression tests for D49 (`akshara audit-book`)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pymupdf
import pytest

from akshara.cli import main as cli_main
from akshara.compiler.library_staging import compile_all_formats
from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.extraction.audit_adjudicate import _splice_token_glyph_candidate, verify_token_scoped_edit
from akshara.extraction.audit_crops import build_pass_b_queue
from akshara.extraction.audit_pass_a import (
    build_ast_structural_digest,
    chunk_structural_digest,
    discover_locks,
    validate_chapter_map_proposal,
    verify_pass_a_char_conservation,
)
from akshara.extraction.post_assembly_audit import (
    _bisect_non_regressing,
    _gate3_sandbox_and_commit,
    run_post_assembly_audit,
)
from akshara.proofing import intake_community_proposal
from akshara.proofing.human_pages import save_human_page
from akshara.proofing.ledger import compute_page_text_sha256, load_proof_ledger
from akshara.providers.base import MockProvider, ProviderRequest
from akshara.rubric import score_edition_rubric


def _setup_demo_repo(
    tmp_path: Path,
    *,
    book_id: str = "demo-audit-vol",
    pages: list[dict[str, Any]] | None = None,
    blocks: list[dict[str, Any]] | None = None,
) -> tuple[RepoPaths, BookConfig, dict[str, Any]]:
    src_root = RepoPaths.from_root().root
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(src_root / sub, tmp_path / sub)
    repo = RepoPaths.from_root(tmp_path)

    if pages is None:
        pages = [
            {
                "page_number": 1,
                "status": "extracted",
                "source_page_sha256": "a" * 64,
                "printed_folio": "1",
                "page_orientation": "upright",
            }
        ]
    if blocks is None:
        blocks = [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "heading",
                "heading_level": 1,
                "bbox": [80, 80, 900, 140],
                "tagged_text": "CHAPTER I.",
                "plain_text": "CHAPTER I.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0002",
                "page_number": 1,
                "reading_order": 2,
                "type": "body",
                "bbox": [80, 180, 900, 340],
                "tagged_text": "The shew of authority at <unclear>Delhi</unclear> in Rájput annals.",
                "plain_text": "The shew of authority at Delhi in Rájput annals.",
                "style_spans": [],
            },
        ]

    pdf_path = repo.sources_dir / f"{book_id}.originals.pdf"
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    for p in pages:
        pg = doc.new_page(width=600, height=800)
        pg.insert_text((60, 80), f"Synthetic archival leaf {p['page_number']}", fontsize=12)
        for b in [blk for blk in blocks if int(blk["page_number"]) == int(p["page_number"])]:
            y = min(760, max(100, int((b.get("bbox") or [80, 180, 900, 300])[1] * 0.8)))
            pg.insert_text((60, y), str(b.get("plain_text") or "")[:90], fontsize=10)
    doc.save(pdf_path)
    doc.close()

    book = BookConfig(
        book_id=book_id,
        title="Demo Gazetteer & Statistical Abstract",
        authors=["A. Compiler"],
        publication_year=1885,
        collection="indian-economic-history",
        language="en",
        declared_scripts=["latin"],
        archive_id="demo-archive-01",
        active_run_id="run-1",
    )
    book.save(paths=repo)

    run_dir = repo.run_dir(book_id, "run-1", kind="canonical")
    (run_dir / "ir").mkdir(parents=True, exist_ok=True)
    envelope = {
        "version": "block-ir-v2",
        "book_id": book_id,
        "run_id": "run-1",
        "source_pdf_sha256": "f" * 64,
        "page_count": len(pages),
        "pages": pages,
        "blocks": blocks,
    }
    atomic_write_json(run_dir / "ir" / "blocks.json", envelope)
    compile_all_formats(book_id, "run-1", source_pdf_path=pdf_path, build_portals=False, paths=repo)
    return repo, book, envelope


def test_4_layer_precedence_human_and_canonical_locks(tmp_path: Path) -> None:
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


def test_pass_a_hard_gate1_char_conservation_and_escalation(tmp_path: Path) -> None:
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
        build_portals=False,
        provider_override=MockProvider(responder=_responder),
        paths=repo,
    )
    assert report["pass_a_corrections"] == 1
    assert report["pass_a_escalations"] == 1
    assert any("layout_seam" in s for s in seen_pass_b)
    assert report["kept_corrections_count"] == 2


def test_three_part_chapter_map_curatorial_rule(tmp_path: Path) -> None:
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


def test_pass_b_hard_gate2_token_scoped_veto_and_diplomatic_fidelity(tmp_path: Path) -> None:
    # Direct Hard Gate 2 checks on modernization / diacritic drift
    assert verify_token_scoped_edit(
        "The shew of connexion in Rájput annals.",
        "The show of connexion in Rájput annals.",
        {"Delhi"},
    ) == (False, "out_of_scope_token:'shew'")
    assert verify_token_scoped_edit(
        "The shew of connexion in Rájput annals.",
        "The shew of connection in Rájput annals.",
        {"Delhi"},
    ) == (False, "out_of_scope_token:'connexion'")
    assert verify_token_scoped_edit(
        "The shew of connexion in Rájput annals.",
        "The shew of connexion in Rājput annals.",
        {"Delhi"},
    ) == (False, "out_of_scope_token:'Rájput'")
    assert verify_token_scoped_edit(
        "The forces of PŁros marched.",
        "The forces of Pōros marched.",
        {"PŁros"},
    )[0]

    # Guard: pure unclear_ink_span must reduce <unclear> count and never mutate identical outside words (to -> t)
    orig_unc = "Some famines is <unclear>to</unclear> be found to transcribe."
    z_still_unc = "Some famines is <unclear>t</unclear> be found to transcribe."
    cand_bad, notes_bad, _ = _splice_token_glyph_candidate(orig_unc, z_still_unc, ["unclear_ink_span"], {"to"})
    assert cand_bad == orig_unc and not notes_bad
    assert verify_token_scoped_edit(orig_unc, z_still_unc, set(), allow_unclear_match=True) == (
        False,
        "unclear_not_reduced",
    )
    # Partial 2->1 resolution: resolves legible span while preserving still-unclear span
    orig_two = "Route via <unclear>Taxila</unclear> toward <unclear>name</unclear> here."
    z_one = "Route via Lahore toward <unclear>n</unclear> here."
    cand_one, notes_one, _ = _splice_token_glyph_candidate(orig_two, z_one, ["unclear_ink_span"], {"Taxila", "name"})
    assert cand_one == "Route via Lahore toward <unclear>name</unclear> here."
    assert notes_one and verify_token_scoped_edit(orig_two, cand_one, set(), allow_unclear_match=True)[0]

    pages = [
        {"page_number": p, "status": "extracted", "source_page_sha256": f"{p}" * 64, "printed_folio": str(p)}
        for p in (1, 2)
    ]
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "bbox": [80, 120, 900, 220],
            "tagged_text": "The shew of forces under PŁros near <unclear>Taxila</unclear>.",
            "plain_text": "The shew of forces under PŁros near Taxila.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 2,
            "type": "body",
            "bbox": [80, 240, 900, 340],
            "tagged_text": "Damaged <unclear>name</unclear> could not be read.",
            "plain_text": "Damaged name could not be read.",
            "style_spans": [],
        },
        {
            "block_id": "p0002-b0001",
            "page_number": 2,
            "reading_order": 1,
            "type": "body",
            "bbox": [80, 120, 900, 220],
            "tagged_text": "Work of Kālidāsa and drama of Kalidasa in Ujjain.",
            "plain_text": "Work of Kālidāsa and drama of Kalidasa in Ujjain.",
            "style_spans": [],
        },
        {
            "block_id": "p0002-b0002",
            "page_number": 2,
            "reading_order": 2,
            "type": "body",
            "bbox": [80, 240, 900, 340],
            "tagged_text": "Also Kālidāsa verses cited after Kālidāsa.",
            "plain_text": "Also Kālidāsa verses cited after Kālidāsa.",
            "style_spans": [],
        },
    ]
    repo, _, _ = _setup_demo_repo(tmp_path, pages=pages, blocks=blocks)

    def _responder(req: ProviderRequest) -> dict[str, Any]:
        suf = req.dynamic_suffix or ""
        if "p0001-b0001" in suf:
            # Even if zoom crop tried to modernize shew -> show, Hard Gate 2 + splicer preserve shew
            return {
                "printed_folio": "1",
                "page_orientation": "upright",
                "warning_codes": [],
                "blocks": [
                    {"type": "body", "bbox": [80, 120, 900, 220], "text": "The show of forces under Pōros near Lahore."}
                ],
            }
        if "p0001-b0002" in suf:
            return {
                "printed_folio": "1",
                "page_orientation": "upright",
                "warning_codes": [],
                "blocks": [
                    {
                        "type": "body",
                        "bbox": [80, 240, 900, 340],
                        "text": "Damaged <unclear>name</unclear> could not be read.",
                    }
                ],
            }
        return {
            "printed_folio": "2",
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [
                {
                    "type": "body",
                    "bbox": [80, 120, 900, 220],
                    "text": "Work of Kālidāsa and drama of Kalidasa in Ujjain.",
                }
            ],
        }

    rep = run_post_assembly_audit(
        "demo-audit-vol",
        audit_id="t-tok",
        audit_pass="crops",
        build_portals=False,
        provider_override=MockProvider(responder=_responder),
        paths=repo,
    )
    auto_qa = json.loads((repo.book_dir("demo-audit-vol") / "corrections" / "auto_qa.json").read_text(encoding="utf-8"))
    assert len(auto_qa["corrections"]) == 1
    fixed_text = auto_qa["corrections"][0]["replacement_tagged_text"]
    assert "shew" in fixed_text and "Pōros" in fixed_text and "Lahore" in fixed_text
    assert "<unclear>" not in fixed_text
    # p0002-b0001 emitted printed_as_read, downgrading orthographic_diacritic_drift to informational
    chk = json.loads((repo.book_dir("demo-audit-vol") / "scan_checks" / "audit_t-tok.json").read_text(encoding="utf-8"))
    assert any(c["block_id"] == "p0002-b0001" and c["verdict"] == "printed_as_read" for c in chk["checks"])
    assert rep["new_open_hotspots"] <= rep["baseline_open_hotspots"]


def test_pass_b_law_d22_table_arithmetic_and_table_reconstruct(tmp_path: Path) -> None:
    def _tbl_blocks() -> list[dict[str, Any]]:
        return [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "table_row",
                "table_role": "header",
                "bbox": [60, 100, 920, 150],
                "tagged_text": "Province | Area | Population",
                "plain_text": "Province | Area | Population",
                "cells": [{"text": "Province"}, {"text": "Area"}, {"text": "Population"}],
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0002",
                "page_number": 1,
                "reading_order": 2,
                "type": "table_row",
                "table_role": "data",
                "bbox": [60, 160, 920, 210],
                "tagged_text": "Assam | 10 | 100",
                "plain_text": "Assam | 10 | 100",
                "cells": [{"text": "Assam"}, {"text": "10"}, {"text": "100"}],
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0003",
                "page_number": 1,
                "reading_order": 3,
                "type": "table_row",
                "table_role": "data",
                "bbox": [60, 220, 920, 270],
                "tagged_text": "Bengal | 20 | 200",
                "plain_text": "Bengal | 20 | 200",
                "cells": [{"text": "Bengal"}, {"text": "20"}, {"text": "200"}],
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0004",
                "page_number": 1,
                "reading_order": 4,
                "type": "table_row",
                "table_role": "total",
                "bbox": [60, 280, 920, 330],
                "tagged_text": "Total | 30 | 350",
                "plain_text": "Total | 30 | 350",
                "cells": [{"text": "Total"}, {"text": "30"}, {"text": "350"}],
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0005",
                "page_number": 1,
                "reading_order": 5,
                "type": "body",
                "bbox": [60, 360, 920, 410],
                "tagged_text": "Second table below.",
                "plain_text": "Second table below.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0006",
                "page_number": 1,
                "reading_order": 6,
                "type": "table_row",
                "table_role": "header",
                "bbox": [60, 420, 920, 470],
                "tagged_text": "District | Wheat | Rice",
                "plain_text": "District | Wheat | Rice",
                "cells": [{"text": "District"}, {"text": "Wheat"}, {"text": "Rice"}],
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0007",
                "page_number": 1,
                "reading_order": 7,
                "type": "table_row",
                "table_role": "data",
                "bbox": [60, 480, 920, 560],
                "tagged_text": "North | 5 | 6",
                "plain_text": "North | 5 | 6",
                "cells": [{"text": "North 5 6 South 7 8"}],
                "style_spans": [],
            },
        ]

    # Case A: Masked strip confirms 100 & 200 AND Total crop confirms 350 -> printed_as_read + table_reconstruct ragged->split
    repo_a, _, _ = _setup_demo_repo(tmp_path / "case_a", blocks=_tbl_blocks())
    strip_prompts: list[str] = []

    def _resp_a(req: ProviderRequest) -> dict[str, Any]:
        suf = req.dynamic_suffix or ""
        if "table_arithmetic_strip" in suf:
            strip_prompts.append(suf)
            return {
                "printed_folio": "1",
                "page_orientation": "upright",
                "warning_codes": [],
                "blocks": [
                    {
                        "type": "table_row",
                        "table_role": "header",
                        "bbox": [0, 0, 1000, 150],
                        "text": "Province | Area | Population",
                        "cells": [{"text": "Province"}, {"text": "Area"}, {"text": "Population"}],
                    },
                    {
                        "type": "table_row",
                        "table_role": "data",
                        "bbox": [0, 160, 1000, 300],
                        "text": "Assam | 10 | 100",
                        "cells": [{"text": "Assam"}, {"text": "10"}, {"text": "100"}],
                    },
                    {
                        "type": "table_row",
                        "table_role": "data",
                        "bbox": [0, 310, 1000, 450],
                        "text": "Bengal | 20 | 200",
                        "cells": [{"text": "Bengal"}, {"text": "20"}, {"text": "200"}],
                    },
                ],
            }
        if "table_arithmetic_total" in suf:
            return {
                "printed_folio": "1",
                "page_orientation": "upright",
                "warning_codes": [],
                "blocks": [
                    {
                        "type": "table_row",
                        "table_role": "total",
                        "bbox": [0, 0, 1000, 300],
                        "text": "Total | 30 | 350",
                        "cells": [{"text": "Total"}, {"text": "30"}, {"text": "350"}],
                    }
                ],
            }
        # table_reconstruct on p0001-b0007 fixes ragged row into 3 cells (with same width=3)
        return {
            "printed_folio": "1",
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [
                {
                    "type": "table_row",
                    "table_role": "header",
                    "bbox": [0, 0, 1000, 150],
                    "text": "District | Wheat | Rice",
                    "cells": [{"text": "District"}, {"text": "Wheat"}, {"text": "Rice"}],
                },
                {
                    "type": "table_row",
                    "table_role": "data",
                    "bbox": [0, 160, 1000, 300],
                    "text": "North | 5 | 6",
                    "cells": [{"text": "North"}, {"text": "5"}, {"text": "6"}],
                },
            ],
        }

    rep_a = run_post_assembly_audit(
        "demo-audit-vol",
        audit_id="t-tbl-a",
        audit_pass="crops",
        build_portals=False,
        provider_override=MockProvider(responder=_resp_a),
        paths=repo_a,
    )
    assert any("Total row masked" in s for s in strip_prompts)
    assert rep_a["scan_checks_emitted"] == 1
    assert rep_a["new_open_hotspots"] < rep_a["baseline_open_hotspots"]
    # Already-confirmed table in proof_ledger.json must not re-queue table_arithmetic_strip
    assert (
        run_post_assembly_audit("demo-audit-vol", dry_run=True, paths=repo_a)["pass_b_modes"].get(
            "table_arithmetic_strip", 0
        )
        == 0
    )

    # Case B: Masked strip spots OCR misread (Bengal 200 -> 250), emits set_cells fixing 100+250 == 350
    repo_b, _, _ = _setup_demo_repo(tmp_path / "case_b", blocks=_tbl_blocks())

    def _resp_b(req: ProviderRequest) -> dict[str, Any]:
        if "table_arithmetic_strip" in (req.dynamic_suffix or ""):
            return {
                "printed_folio": "1",
                "page_orientation": "upright",
                "warning_codes": [],
                "blocks": [
                    {
                        "type": "table_row",
                        "table_role": "header",
                        "bbox": [0, 0, 1000, 150],
                        "text": "Province | Area | Population",
                        "cells": [{"text": "Province"}, {"text": "Area"}, {"text": "Population"}],
                    },
                    {
                        "type": "table_row",
                        "table_role": "data",
                        "bbox": [0, 160, 1000, 300],
                        "text": "Assam | 10 | 100",
                        "cells": [{"text": "Assam"}, {"text": "10"}, {"text": "100"}],
                    },
                    {
                        "type": "table_row",
                        "table_role": "data",
                        "bbox": [0, 310, 1000, 450],
                        "text": "Bengal | 20 | 250",
                        "cells": [{"text": "Bengal"}, {"text": "20"}, {"text": "250"}],
                    },
                ],
            }
        return _resp_a(req)

    rep_b = run_post_assembly_audit(
        "demo-audit-vol",
        audit_id="t-tbl-b",
        audit_pass="crops",
        build_portals=False,
        provider_override=MockProvider(responder=_resp_b),
        paths=repo_b,
    )
    assert rep_b["scan_checks_emitted"] == 0  # strip had diff, so NO false printed_as_read
    assert rep_b["new_open_hotspots"] == 0

    # Case C: Malformed 2-cell strip response on a 3-col strip must NOT emit false printed_as_read
    repo_c, _, _ = _setup_demo_repo(tmp_path / "case_c", blocks=_tbl_blocks())

    def _resp_c(req: ProviderRequest) -> dict[str, Any]:
        if "table_arithmetic_strip" in (req.dynamic_suffix or ""):
            return {
                "printed_folio": "1",
                "page_orientation": "upright",
                "warning_codes": [],
                "blocks": [
                    {
                        "type": "table_row",
                        "table_role": "data",
                        "bbox": [0, 160, 1000, 300],
                        "text": "Assam | 100",
                        "cells": [{"text": "Assam"}, {"text": "100"}],
                    },
                    {
                        "type": "table_row",
                        "table_role": "data",
                        "bbox": [0, 310, 1000, 450],
                        "text": "Bengal | 200",
                        "cells": [{"text": "Bengal"}, {"text": "200"}],
                    },
                ],
            }
        return _resp_a(req)

    rep_c = run_post_assembly_audit(
        "demo-audit-vol",
        audit_id="t-tbl-c",
        audit_pass="crops",
        build_portals=False,
        provider_override=MockProvider(responder=_resp_c),
        paths=repo_c,
    )
    assert rep_c["scan_checks_emitted"] == 0

    # Guard: over-wide 4-cell strip row on a 3-col window, edge-clipped blanking, leader dashes, and jammed numbers must not emit set_cells
    from akshara.extraction.audit_adjudicate import _is_safe_strip_cell_edit

    assert not _is_safe_strip_cell_edit("883", "")
    assert not _is_safe_strip_cell_edit("0", "- - -")
    assert not _is_safe_strip_cell_edit("4½", "0 9 4½")
    assert _is_safe_strip_cell_edit("1748 1/3", "1748⅓")

    repo_c2, _, _ = _setup_demo_repo(tmp_path / "case_c2", blocks=_tbl_blocks())

    def _resp_c2(req: ProviderRequest) -> dict[str, Any]:
        if "table_arithmetic_strip" in (req.dynamic_suffix or ""):
            return {
                "printed_folio": "1",
                "page_orientation": "upright",
                "warning_codes": [],
                "blocks": [
                    {
                        "type": "table_row",
                        "table_role": "data",
                        "bbox": [0, 160, 1000, 300],
                        "text": "Assam | 10 | 99 | 100",
                        "cells": [{"text": "Assam"}, {"text": "10"}, {"text": "99"}, {"text": "100"}],
                    },
                    {
                        "type": "table_row",
                        "table_role": "data",
                        "bbox": [0, 310, 1000, 450],
                        "text": "Bengal | - - - | ",
                        "cells": [{"text": "Bengal"}, {"text": "- - -"}, {"text": ""}],
                    },
                ],
            }
        return _resp_a(req)

    rep_c2 = run_post_assembly_audit(
        "demo-audit-vol",
        audit_id="t-tbl-c2",
        audit_pass="crops",
        build_portals=False,
        provider_override=MockProvider(responder=_resp_c2),
        paths=repo_c2,
    )
    qa_p_c2 = repo_c2.book_dir("demo-audit-vol") / "corrections" / "auto_qa.json"
    if qa_p_c2.is_file():
        qa_c2 = json.loads(qa_p_c2.read_text(encoding="utf-8"))
        assert all(not str(c["correction_id"]).endswith("-strip") for c in qa_c2["corrections"])
    assert not any(lg.get("mode") == "table_arithmetic_strip" for lg in rep_c2["pass_b_log"])
    assert rep_c2["scan_checks_emitted"] == 0

    # Case D: Source tables with Clarendon raised middle-dot decimals (`27·64`) must preserve `·` even if VLM emits `.`
    blocks_d = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "table_row",
            "table_role": "header",
            "bbox": [60, 120, 920, 170],
            "tagged_text": "District | Wheat | Rice",
            "plain_text": "District | Wheat | Rice",
            "cells": [{"text": "District"}, {"text": "Wheat"}, {"text": "Rice"}],
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 2,
            "type": "table_row",
            "table_role": "data",
            "bbox": [60, 180, 920, 260],
            "tagged_text": "North | 27·64 10·24",
            "plain_text": "North | 27·64 10·24",
            "cells": [{"text": "North"}, {"text": "27·64 10·24"}],
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0003",
            "page_number": 1,
            "reading_order": 3,
            "type": "table_row",
            "table_role": "data",
            "bbox": [60, 270, 920, 330],
            "tagged_text": "South | 30·89 | 51·59",
            "plain_text": "South | 30·89 | 51·59",
            "cells": [{"text": "South"}, {"text": "30·89"}, {"text": "51·59"}],
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0004",
            "page_number": 1,
            "reading_order": 4,
            "type": "table_row",
            "table_role": "data",
            "bbox": [60, 340, 920, 400],
            "tagged_text": "East | 12·34 | 45·67",
            "plain_text": "East | 12·34 | 45·67",
            "cells": [{"text": "East"}, {"text": "12·34"}, {"text": "45·67"}],
            "style_spans": [],
        },
    ]
    repo_d, _, _ = _setup_demo_repo(tmp_path / "case_d", blocks=blocks_d)

    def _resp_d(req: ProviderRequest) -> dict[str, Any]:
        return {
            "printed_folio": "1",
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [
                {
                    "type": "table_row",
                    "table_role": "header",
                    "bbox": [0, 0, 1000, 150],
                    "text": "District | Wheat | Rice",
                    "cells": [{"text": "District"}, {"text": "Wheat"}, {"text": "Rice"}],
                },
                {
                    "type": "table_row",
                    "table_role": "data",
                    "bbox": [0, 160, 1000, 300],
                    "text": "North | 27.64 | 10.24",
                    "cells": [{"text": "North"}, {"text": "27.64"}, {"text": "10.24"}],
                },
                {
                    "type": "table_row",
                    "table_role": "data",
                    "bbox": [0, 310, 1000, 450],
                    "text": "South | 30.89 | 51.59",
                    "cells": [{"text": "South"}, {"text": "30.89"}, {"text": "51.59"}],
                },
                {
                    "type": "table_row",
                    "table_role": "data",
                    "bbox": [0, 460, 1000, 600],
                    "text": "East | 12.34 | 45.67",
                    "cells": [{"text": "East"}, {"text": "12.34"}, {"text": "45.67"}],
                },
            ],
        }

    rep_d = run_post_assembly_audit(
        "demo-audit-vol",
        audit_id="t-tbl-d",
        audit_pass="crops",
        build_portals=False,
        provider_override=MockProvider(responder=_resp_d),
        paths=repo_d,
    )
    assert rep_d["new_open_hotspots"] == 0
    auto_qa_d = json.loads(
        (repo_d.book_dir("demo-audit-vol") / "corrections" / "auto_qa.json").read_text(encoding="utf-8")
    )
    cell_texts_d = [c["text"] for corr in auto_qa_d["corrections"] for c in corr.get("replacement_cells") or []]
    assert cell_texts_d == ["North", "27·64", "10·24"]


def test_pass_b_apparatus_pair_callout_and_unlabelled_footnote(tmp_path: Path) -> None:
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "bbox": [80, 120, 900, 320],
            "tagged_text": "The inscription at Sanchi was edited in 1890. Later grants add two clauses.",
            "plain_text": "The inscription at Sanchi was edited in 1890. Later grants add two clauses.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 2,
            "type": "footnote",
            "note_label": "1",
            "bbox": [80, 620, 900, 690],
            "tagged_text": "<i>Epigraphia Indica</i>, vol. ii, p. 87.",
            "plain_text": "Epigraphia Indica, vol. ii, p. 87.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0003",
            "page_number": 1,
            "reading_order": 3,
            "type": "footnote",
            "note_label": None,
            "bbox": [80, 700, 900, 760],
            "tagged_text": "Compare the later copperplate charter from Besnagar.",
            "plain_text": "Compare the later copperplate charter from Besnagar.",
            "style_spans": [],
        },
    ]
    repo, book, _ = _setup_demo_repo(tmp_path, blocks=blocks)

    def _responder(req: ProviderRequest) -> dict[str, Any]:
        return {
            "printed_folio": "1",
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [
                {
                    "type": "body",
                    "bbox": [80, 120, 900, 320],
                    "text": "The inscription at Sanchi was edited in 1890.<sup>1</sup> Later grants add two clauses.",
                },
                {
                    "type": "footnote",
                    "note_label": "1",
                    "bbox": [80, 620, 900, 690],
                    "text": "<i>Epigraphia Indica</i>, vol. ii, p. 87.",
                },
                {
                    "type": "footnote",
                    "note_label": None,
                    "bbox": [80, 700, 900, 760],
                    "text": "Compare the later copperplate charter from Besnagar.",
                },
            ],
        }

    rep = run_post_assembly_audit(
        "demo-audit-vol",
        audit_id="t-app",
        audit_pass="crops",
        build_portals=False,
        provider_override=MockProvider(responder=_responder),
        paths=repo,
    )
    auto_qa = json.loads((repo.book_dir("demo-audit-vol") / "corrections" / "auto_qa.json").read_text(encoding="utf-8"))
    assert len(auto_qa["corrections"]) == 1
    assert "<sup>1</sup>" in auto_qa["corrections"][0]["replacement_tagged_text"]
    assert all(c["block_id_hint"] != "p0001-b0003" for c in auto_qa["corrections"])  # note_label kept null
    assert rep["new_open_hotspots"] <= rep["baseline_open_hotspots"]

    # apparatus_pair escalation on an already-queued page never falls through to layout_seam
    q_jobs, _ = build_pass_b_queue(
        [{"page_number": 1, "status": "extracted", "source_page_sha256": "a" * 64, "printed_folio": "1"}],
        blocks,
        {"run_id": "run-1", "sections": []},
        book,
        [],
        {"pages": {}},
        [{"page_number": 1, "block_id": "p0001-b0002", "mode": "apparatus_pair", "rationale": "dup"}],
        locked_pages=set(),
        locked_blocks=set(),
    )
    assert [j["mode"] for j in q_jobs] == ["apparatus_pair"]


def test_gate3_bisect_rollback_proof_hash_parity_dry_run_and_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "bbox": [80, 100, 900, 180],
            "tagged_text": "First <unclear>item</unclear> here.",
            "plain_text": "First item here.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 2,
            "type": "body",
            "bbox": [80, 200, 900, 280],
            "tagged_text": "Second <unclear>item</unclear> here.",
            "plain_text": "Second item here.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0003",
            "page_number": 1,
            "reading_order": 3,
            "type": "body",
            "bbox": [80, 300, 900, 380],
            "tagged_text": "Third <unclear>item</unclear> here.",
            "plain_text": "Third item here.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0004",
            "page_number": 1,
            "reading_order": 4,
            "type": "body",
            "bbox": [80, 400, 900, 480],
            "tagged_text": "Fourth normal sentence.",
            "plain_text": "Fourth normal sentence.",
            "style_spans": [],
        },
    ]
    repo, book, env = _setup_demo_repo(tmp_path, blocks=blocks)
    # Simulate an existing non-stale machine_reread ledger stamp on page 1
    atomic_write_json(
        repo.book_dir("demo-audit-vol") / "proof_ledger.json",
        {
            "version": "proof-ledger-v3",
            "book_id": "demo-audit-vol",
            "pages": {
                "1": {
                    "page_number": 1,
                    "status": "machine_reread",
                    "signoff_method": "machine_reread",
                    "source_page_sha256": "a" * 64,
                    "page_text_sha256": compute_page_text_sha256(blocks),
                    "reviewer": "verify-hotspots",
                    "verified_at": "2026-01-01T00:00:00+00:00",
                    "evidence": {
                        "kind": "verify_hotspots",
                        "base_run_id": "run-1",
                        "verify_id": "v1",
                        "verifications_sha256": "b" * 64,
                        "reread_block_ids": ["p0001-b0001"],
                    },
                }
            },
        },
    )

    # Dry-run CLI makes zero provider calls and zero disk mutations
    monkeypatch.setattr(
        RepoPaths,
        "from_root",
        staticmethod(lambda root=None: RepoPaths(root=tmp_path) if root is None else RepoPaths(root=Path(root))),
    )
    rc = cli_main(["audit-book", "demo-audit-vol", "--dry-run"])
    assert rc == 0
    assert not (repo.book_dir("demo-audit-vol") / "corrections" / "auto_qa.json").exists()
    assert not (repo.experiments_dir / "demo-audit-vol").exists()

    # Pure unit test for _bisect_non_regressing
    bisect_items: list[dict[str, Any]] = [{"id": "g1"}, {"id": "bad"}, {"id": "g2"}, {"id": "g3"}]
    assert _bisect_non_regressing(bisect_items, lambda xs: all(x["id"] != "bad" for x in xs)) == [
        {"id": "g1"},
        {"id": "g2"},
        {"id": "g3"},
    ]

    # Gate 3 transactional bisect: 3 valid corrections + 1 unmatched/regressing correction -> drops ONLY bad one
    base_ast = json.loads(
        (repo.edition_dir(book.collection, "demo-audit-vol") / "book_ast.json").read_text(encoding="utf-8")
    )
    base_rub = score_edition_rubric(base_ast)
    proposed = [
        {
            "correction_id": f"good-{i}",
            "page_number": 1,
            "block_id_hint": f"p0001-b000{i}",
            "anchor_text": blocks[i - 1]["plain_text"],
            "op": "set_text",
            "replacement_tagged_text": f"Resolved item {i} here.",
            "reviewer": "audit-book:mock",
        }
        for i in (1, 2, 3)
    ] + [
        {
            "correction_id": "bad-unmatched",
            "page_number": 1,
            "block_id_hint": "p0001-b9999",
            "anchor_text": "NONEXISTENT ANCHOR",
            "op": "set_text",
            "replacement_tagged_text": "Anything",
            "reviewer": "audit-book:mock",
        }
    ]
    g3 = _gate3_sandbox_and_commit(
        book,
        env,
        repo.find_run_dir("demo-audit-vol", "run-1"),
        {},
        [],
        repo.sources_dir / "demo-audit-vol.originals.pdf",
        proposed,
        [],
        None,
        audit_id="t-g3",
        model_name="mock",
        baseline_ast=base_ast,
        baseline_rubric=base_rub,
        repo=repo,
    )
    assert [c["correction_id"] for c in g3["kept_corrections"]] == ["good-1", "good-2", "good-3"]
    assert g3["dropped_correction_ids"] == ["bad-unmatched"]

    compile_all_formats("demo-audit-vol", "run-1", build_portals=False, paths=repo)
    after_ast = json.loads(
        (repo.edition_dir(book.collection, "demo-audit-vol") / "book_ast.json").read_text(encoding="utf-8")
    )
    assert int(after_ast["quality_summary"]["readiness"]["stale_proof_page_count"]) == 0
    assert load_proof_ledger("demo-audit-vol", paths=repo)["pages"]["1"][
        "page_text_sha256"
    ] != compute_page_text_sha256(blocks)

    capsys.readouterr()
    assert cli_main(["audit-book", "demo-audit-vol", "--skip-existing", "--dry-run"]) == 0
    skip_out = json.loads(capsys.readouterr().out)
    assert skip_out["audited_books"] == 0
    assert skip_out["skipped_books"] == 1


def test_audit_records_billed_failures_and_resumes_complete_batch_under_ceiling(tmp_path: Path) -> None:
    from akshara.core.cost import CostLedger
    from akshara.extraction.post_assembly_audit import _execute_provider_requests
    from akshara.providers.base import ProviderError, ProviderErrorKind, ProviderSuccess

    # P2c: live billed failure must be recorded via release_error_or_record (D58.3), not release_without_spend.
    class _BilledFailureProvider:
        name = "gemini"
        model = "gemini-4-neon"
        pricing_family = "gemini"

        def generate(self, _req: ProviderRequest):
            return ProviderError(
                ProviderErrorKind.SCHEMA_INVALID,
                "invalid json",
                provenance={
                    "provider": "gemini",
                    "model": "gemini-4-neon",
                    "input_tokens": 1200,
                    "output_tokens": 300,
                    "cost_estimate_usd": 0.0081,
                },
            )

    live_ledger = CostLedger(tmp_path / "live_ledger.json", ceiling_usd=1.0, default_reservation_usd=0.01)
    _execute_provider_requests(
        [("k1", ProviderRequest(prompt="audit"))],
        provider=_BilledFailureProvider(),
        ledger=live_ledger,
        raw_dir=tmp_path / "raw_live",
        stage="audit_pass_a",
        use_batch=False,
        audit_root=tmp_path / "audit_live",
        est_in_per_req=1000,
        est_out_per_req=300,
    )
    assert live_ledger.total_spent_usd == pytest.approx(0.0081)
    assert live_ledger.entries[0]["status"] == "schema_invalid"

    # P2a + P2b: already-complete batch resumes even when ceiling_usd is below projected batch cost,
    # and billed batch row failures are recorded in the CostLedger.
    audit_root = tmp_path / "audit_batch"
    meta_path = audit_root / "evidence" / "batch_job_audit_pass_a.json"
    atomic_write_json(
        meta_path,
        {"shards": [{"shard_index": 0, "job_name": "batches/already-paid-1", "item_count": 2}], "complete": True},
    )

    class _BatchResumeProvider:
        name = "gemini"
        model = "gemini-4-neon"
        pricing_family = "gemini"
        submit_calls = 0

        def submit_batch_jobs(self, *args: Any, **kwargs: Any):
            self.submit_calls += 1
            raise AssertionError("Must not re-submit an already-complete batch job")

        def wait_and_collect_batches(self, job_names, req_by_key, **kwargs: Any):
            assert job_names == ["batches/already-paid-1"]
            return {
                "ok_key": ProviderSuccess(
                    data={"structural_corrections": []},
                    raw_response={},
                    provenance={"provider": "gemini", "model": "gemini-4-neon", "cost_estimate_usd": 0.003},
                ),
                "err_key": ProviderError(
                    ProviderErrorKind.RECITATION,
                    "RECITATION",
                    provenance={
                        "provider": "gemini",
                        "model": "gemini-4-neon",
                        "input_tokens": 900,
                        "output_tokens": 50,
                        "cost_estimate_usd": 0.0019,
                    },
                ),
            }

    batch_ledger = CostLedger(tmp_path / "batch_ledger.json", ceiling_usd=0.0001, default_reservation_usd=0.01)
    prov = _BatchResumeProvider()
    res = _execute_provider_requests(
        [("ok_key", ProviderRequest(prompt="a")), ("err_key", ProviderRequest(prompt="b"))],
        provider=prov,
        ledger=batch_ledger,
        raw_dir=tmp_path / "raw_batch",
        stage="audit_pass_a",
        use_batch=True,
        audit_root=audit_root,
        est_in_per_req=20000,
        est_out_per_req=4000,
    )
    assert prov.submit_calls == 0
    assert set(res.keys()) == {"ok_key"}
    assert batch_ledger.total_spent_usd == pytest.approx(0.0049)
    assert sorted(e["status"] for e in batch_ledger.entries) == ["ok", "recitation"]

    # Guard D58.3: no module outside core/cost.py calls ledger.release_without_spend directly.
    src_root = RepoPaths.from_root().root / "src" / "akshara"
    direct_calls = [
        f"{p.relative_to(src_root)}:{n}"
        for p in sorted(src_root.rglob("*.py"))
        if p.name != "cost.py"
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if ".release_without_spend(" in line
    ]
    assert direct_calls == []


def test_audit_batch_resume_replay_does_not_double_bill_failed_rows(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from akshara.core.cost import CostLedger
    from akshara.extraction.post_assembly_audit import _execute_provider_requests
    from akshara.providers.gemini import GeminiProvider

    # Real GeminiProvider with fake client exercising P1 local batch_outputs cache + P2 billed failure recording (N1).
    jsonl_line = json.dumps(
        {
            "key": "k_bad",
            "response": {
                "candidates": [{"content": {"parts": [{"text": "NOT VALID JSON"}]}, "finishReason": "STOP"}],
                "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 200},
            },
        }
    )
    job_counter = {"n": 0}
    download_calls = {"n": 0}

    class _FakeFiles:
        def upload(self, *, file: str, config: dict[str, Any]):
            return SimpleNamespace(name=f"files/in-{job_counter['n']}")

        def download(self, *, file: str) -> bytes:
            download_calls["n"] += 1
            return (jsonl_line + "\n").encode("utf-8")

        def delete(self, *, name: str) -> None:
            return None

    class _FakeBatches:
        def create(self, *, model: str, src: str, config: dict[str, Any]):
            job_counter["n"] += 1
            return SimpleNamespace(name=f"batches/audit-job-{job_counter['n']}")

        def get(self, *, name: str):
            return SimpleNamespace(
                name=name,
                state=SimpleNamespace(name="JOB_STATE_SUCCEEDED"),
                dest=SimpleNamespace(file_name=f"files/out-{name.rsplit('/', 1)[-1]}"),
            )

    provider = GeminiProvider(model="gemini-3.8-flash", api_key="fake-key")
    fake_client = SimpleNamespace(files=_FakeFiles(), batches=_FakeBatches())
    provider._get_client = lambda genai: fake_client
    audit_root = tmp_path / "audit_n1"
    raw_dir = audit_root / "raw_responses"
    ledger_path = audit_root / "cost_ledger.json"
    reqs = [("k_bad", ProviderRequest(prompt="audit", schema_name="post_assembly_structural_audit"))]

    # Run 1: submits batches/audit-job-1, downloads & caches response, records 1 billed failure.
    ledger1 = CostLedger(ledger_path, ceiling_usd=5.0, default_reservation_usd=0.01)
    _execute_provider_requests(
        reqs,
        provider=provider,
        ledger=ledger1,
        raw_dir=raw_dir,
        stage="audit_pass_a",
        use_batch=True,
        audit_root=audit_root,
        est_in_per_req=1000,
        est_out_per_req=200,
    )
    assert len(ledger1.entries) == 1
    spent_after_run1 = ledger1.total_spent_usd
    assert spent_after_run1 > 0.0
    assert download_calls["n"] == 1

    # Run 2 & 3: resume replays from P1 batch_outputs cache for the SAME batch job -> must NOT re-bill!
    for _ in range(2):
        ledger_r = CostLedger(ledger_path, ceiling_usd=5.0, default_reservation_usd=0.01)
        _execute_provider_requests(
            reqs,
            provider=provider,
            ledger=ledger_r,
            raw_dir=raw_dir,
            stage="audit_pass_a",
            use_batch=True,
            audit_root=audit_root,
            est_in_per_req=1000,
            est_out_per_req=200,
        )
        assert len(ledger_r.entries) == 1
        assert ledger_r.total_spent_usd == pytest.approx(spent_after_run1)
        assert download_calls["n"] == 1

    # Run 4: if batch meta is cleared and a genuinely NEW batch job is submitted & fails billed, it IS recorded.
    (audit_root / "evidence" / "batch_job_audit_pass_a.json").unlink()
    ledger4 = CostLedger(ledger_path, ceiling_usd=5.0, default_reservation_usd=0.01)
    _execute_provider_requests(
        reqs,
        provider=provider,
        ledger=ledger4,
        raw_dir=raw_dir,
        stage="audit_pass_a",
        use_batch=True,
        audit_root=audit_root,
        est_in_per_req=1000,
        est_out_per_req=200,
    )
    assert len(ledger4.entries) == 2
    assert ledger4.total_spent_usd == pytest.approx(spent_after_run1 * 2)
    assert download_calls["n"] == 2

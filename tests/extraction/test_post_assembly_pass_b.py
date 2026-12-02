"""Pass B token-scoped gate, D22 table arithmetic strip, and apparatus pairing tests for `audit-book`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from akshara.extraction.audit_adjudicate import _splice_token_glyph_candidate, verify_token_scoped_edit
from akshara.extraction.audit_crops import build_pass_b_queue
from akshara.extraction.post_assembly_audit import (
    run_post_assembly_audit,
)
from akshara.providers.base import MockProvider, ProviderRequest
from tests.extraction.post_assembly_fixtures import (
    setup_demo_repo as _setup_demo_repo,
)
from tests.extraction.post_assembly_fixtures import (
    stub_gate3_external_validators,
)


def test_pass_b_hard_gate2_token_scoped_veto_and_diplomatic_fidelity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub_gate3_external_validators(monkeypatch)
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
        no_compile=True,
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


def test_pass_b_law_d22_table_arithmetic_and_table_reconstruct(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stub_gate3_external_validators(monkeypatch)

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
        no_compile=True,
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
        no_compile=True,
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
        no_compile=True,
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
        no_compile=True,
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
        no_compile=True,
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


def test_pass_b_apparatus_pair_callout_and_unlabelled_footnote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stub_gate3_external_validators(monkeypatch)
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
        no_compile=True,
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

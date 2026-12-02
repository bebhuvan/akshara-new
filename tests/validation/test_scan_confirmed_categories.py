"""Validation tests for witness-omission localization and scan-confirmed review category escalation."""

from __future__ import annotations

from akshara.validation.apparatus_and_integrity import (
    validate_apparatus_and_integrity,
)


def test_witness_omission_validator_and_mismatch_block_id_localization():
    pages = [
        {
            "page_number": 7,
            "status": "extracted",
            "warning_codes": [],
            "source_page_sha256": "7" * 64,
            "provenance": {"witness_alpha_chars": 1500},
        }
    ]
    blocks = [
        {
            "block_id": "p0007-b001",
            "page_number": 7,
            "reading_order": 1,
            "type": "body",
            "bbox": [80, 120, 900, 260],
            "tagged_text": "Short truncated paragraph<sup>1</sup> only.",
            "plain_text": "Short truncated paragraph1 only.",
        },
        {
            "block_id": "p0007-b002",
            "page_number": 7,
            "reading_order": 2,
            "type": "footnote",
            "bbox": [80, 800, 900, 900],
            "note_label": "1",
            "tagged_text": "<sup>1</sup> Matching note.",
            "plain_text": "1 Matching note.",
        },
        {
            "block_id": "p0007-b003",
            "page_number": 7,
            "reading_order": 3,
            "type": "footnote",
            "bbox": [80, 905, 900, 960],
            "note_label": "2",
            "tagged_text": "<sup>2</sup> Extra footnote missing inline callout.",
            "plain_text": "2 Extra footnote missing inline callout.",
        },
    ]
    issues = validate_apparatus_and_integrity(pages, blocks)
    by_cat = {it.category: it for it in issues}
    assert "suspected_text_omission" in by_cat
    # Points to the last extracted block on the truncated leaf right above the omitted region
    assert by_cat["suspected_text_omission"].block_id == "p0007-b003"
    assert "footnote_marker_mismatch" in by_cat
    # Localized directly to the unmatched extra footnote block p0007-b003!
    assert by_cat["footnote_marker_mismatch"].block_id == "p0007-b003"


def test_scan_confirmed_script_anomaly_upgrades_non_critical_only():
    from akshara.proofing.ledger import compute_page_text_sha256
    from akshara.validation import run_all_validators

    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "tagged_text": "Russ. koška and Old Norse Iörð.",
            "plain_text": "Russ. koška and Old Norse Iörð.",
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 2,
            "type": "body",
            "tagged_text": "Corrupt glyph \ufffd in text.",
            "plain_text": "Corrupt glyph \ufffd in text.",
        },
    ]
    envelope = {
        "book_id": "script-check-test",
        "run_id": "r1",
        "pages": [{"page_number": 1, "status": "extracted", "source_page_sha256": "sha1"}],
        "blocks": blocks,
    }
    ledger = {
        "pages": {
            "1": {
                "page_number": 1,
                "status": "machine_reread",
                "signoff_method": "machine_reread",
                "source_page_sha256": "sha1",
                "page_text_sha256": compute_page_text_sha256(blocks),
                "reviewer": "scan-check:test",
                "verified_at": "2026-11-22T00:00:00+00:00",
                "evidence": {
                    "kind": "scan_check",
                    "verify_id": "sc1",
                    "base_run_id": "r1",
                    "verifications_sha256": "deadbeef",
                    "reread_block_ids": ["p0001-b0001", "p0001-b0002"],
                    "confirmed_block_ids": ["p0001-b0001", "p0001-b0002"],
                },
            }
        }
    }
    res = run_all_validators(envelope, declared_scripts=["Latin"], proof_ledger=ledger)
    b1 = [
        it for it in res["items"] if it["block_id"] == "p0001-b0001" and it["category"] == "script_character_confirmed"
    ]
    b2 = [it for it in res["items"] if it["block_id"] == "p0001-b0002" and it["category"] == "script_anomaly"]
    assert b1 and all(it["severity"] == "informational" for it in b1)
    assert len(b2) == 1 and b2[0]["severity"] == "critical"


def test_scan_confirmed_suspected_text_omission_upgrades():
    from akshara.proofing.ledger import compute_page_text_sha256
    from akshara.validation import run_all_validators

    p1_blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "scanner_residue",
            "tagged_text": "iv Preface duplicate leaf.",
            "plain_text": "iv Preface duplicate leaf.",
        }
    ]
    p2_blocks = [
        {
            "block_id": "p0002-b0001",
            "page_number": 2,
            "reading_order": 1,
            "type": "body",
            "tagged_text": "Short body.",
            "plain_text": "Short body.",
        }
    ]
    envelope = {
        "book_id": "omission-check-test",
        "run_id": "r1",
        "pages": [
            {
                "page_number": 1,
                "status": "extracted",
                "source_page_sha256": "sha1",
                "provenance": {"witness_alpha_chars": 600},
            },
            {
                "page_number": 2,
                "status": "extracted",
                "source_page_sha256": "sha2",
                "provenance": {"witness_alpha_chars": 600},
            },
        ],
        "blocks": p1_blocks + p2_blocks,
    }
    ledger = {
        "pages": {
            "1": {
                "page_number": 1,
                "status": "machine_reread",
                "signoff_method": "machine_reread",
                "source_page_sha256": "sha1",
                "page_text_sha256": compute_page_text_sha256(p1_blocks),
                "reviewer": "scan-check:test",
                "verified_at": "2026-11-22T00:00:00+00:00",
                "evidence": {
                    "kind": "scan_check",
                    "verify_id": "sc1",
                    "base_run_id": "r1",
                    "verifications_sha256": "deadbeef",
                    "reread_block_ids": ["p0001-b0001"],
                    "confirmed_block_ids": ["p0001-b0001"],
                },
            }
        }
    }
    res = run_all_validators(envelope, declared_scripts=["Latin"], proof_ledger=ledger)
    p1_items = [it for it in res["items"] if it["page_number"] == 1 and it["category"] == "text_omission_confirmed"]
    p2_items = [it for it in res["items"] if it["page_number"] == 2 and it["category"] == "suspected_text_omission"]
    assert len(p1_items) == 1 and p1_items[0]["severity"] == "informational"
    assert len(p2_items) == 1 and p2_items[0]["severity"] == "review"

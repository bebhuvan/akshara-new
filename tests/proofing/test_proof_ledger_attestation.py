"""Proof-ledger honesty: a page counts as re-read only with recorded evidence, and no automated
process can write a person's sign-off. These tests would have caught the 2026-11-12 bulk stamping
(all 92 pages of `mughal-administration` marked verified in 1.7 s under invented reviewer names).
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any, cast

import pytest

from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.core.schema import SchemaValidationError, validate_data
from akshara.proofing import (
    intake_community_proposal,
    is_human_verified_record,
    ledger_record_problems,
    load_proof_ledger,
    record_machine_rereads,
    record_page_proof,
)
from akshara.validation import run_all_validators
from akshara.validation.apparatus_and_integrity import evaluate_edition_readiness

REPO_ROOT = RepoPaths.from_root().root


def _mini_repo(tmp_path: Path) -> RepoPaths:
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(REPO_ROOT / sub, tmp_path / sub)
    repo = RepoPaths.from_root(tmp_path)
    BookConfig(book_id="bk", title="T", authors=["A"], collection="general-heritage").save(paths=repo)
    return repo


def _pages(n: int) -> list[dict]:
    return [{"page_number": i, "status": "extracted", "source_page_sha256": f"{i:064x}"} for i in range(1, n + 1)]


def _bulk_stamp(n: int, method: str | None) -> dict:
    """What the agent wrote: every page 'verified' within a second, by made-up reviewers."""
    pages = {}
    for i in range(1, n + 1):
        rec = {
            "page_number": i,
            "status": "verified",
            "source_page_sha256": f"{i:064x}",
            "page_text_sha256": "e" * 64,
            "reviewer": "archival-editor-audit" if i % 2 else "Ananya Sharma",
            "p1_reviewer": "stage2.5-surgical-vlm-450dpi" if i % 2 else "Rahul Verma",
            "verified_at": f"2026-11-12T06:24:08.{i:06d}+00:00",
        }
        if method:
            rec["signoff_method"] = method
        pages[str(i)] = rec
    return {"version": "proof-ledger-v3", "book_id": "bk", "pages": pages}


def test_bulk_stamp_without_a_signoff_marker_is_rejected_by_the_schema():
    with pytest.raises(SchemaValidationError):
        validate_data("correction_and_proof", _bulk_stamp(92, None))


def test_bulk_stamp_claiming_human_without_attestation_counts_for_nothing():
    ledger = _bulk_stamp(92, "human")
    assert all(ledger_record_problems(r) for r in ledger["pages"].values())
    readiness = evaluate_edition_readiness(_pages(92), [], proof_ledger=ledger)
    assert readiness["human_verified_page_count"] == 0
    assert readiness["reread_page_count"] == 0
    assert readiness["eligible_tier"] != "source_certified"
    assert "0 of 92 pages" in readiness["provenance_statement"]


def test_human_looking_names_never_make_a_record_human():
    rec = {
        "status": "verified",
        "signoff_method": "machine_reread",
        "reviewer": "Ananya Sharma",
        "p1_reviewer": "Rahul",
    }
    assert is_human_verified_record(rec) is False


def test_load_refuses_a_ledger_with_an_unattested_human_signoff(tmp_path: Path):
    repo = _mini_repo(tmp_path)
    atomic_write_json(repo.book_dir("bk") / "proof_ledger.json", _bulk_stamp(3, "human"))
    with pytest.raises(ValueError, match="attestation"):
        load_proof_ledger("bk", paths=repo)


def test_record_page_proof_requires_attestation(tmp_path: Path):
    repo = _mini_repo(tmp_path)
    with pytest.raises(TypeError):
        cast(Any, record_page_proof)(
            "bk", page_number=1, source_page_sha256="a" * 64, page_blocks=[], reviewer="x", paths=repo
        )
    with pytest.raises(ValueError):
        record_page_proof(
            "bk",
            page_number=1,
            source_page_sha256="a" * 64,
            page_blocks=[],
            reviewer="x",
            attestation={"channel": "agent_script", "proposal_sha256": "c" * 64},
            paths=repo,
        )


def test_automated_proposal_can_never_carry_page_signoffs(tmp_path: Path):
    repo = _mini_repo(tmp_path)
    prop = tmp_path / "auto.json"
    atomic_write_json(
        prop,
        {
            "version": "correction-v2",
            "book_id": "bk",
            "generated_by": "verify-hotspots",
            "corrections": [],
            "page_signoffs": [{"page_number": 1, "status": "verified", "reviewer": "Ananya Sharma"}],
        },
    )
    with pytest.raises(ValueError, match="never page sign-offs"):
        intake_community_proposal("bk", prop, envelope={"pages": _pages(1), "blocks": []}, paths=repo)


def test_community_signoff_is_traced_to_the_proposal_file(tmp_path: Path):
    repo = _mini_repo(tmp_path)
    prop = tmp_path / "p1.json"
    atomic_write_json(
        prop,
        {
            "version": "correction-v2",
            "book_id": "bk",
            "corrections": [],
            "page_signoffs": [{"page_number": 1, "status": "p1_proofed", "reviewer": "reader_a"}],
        },
    )
    intake_community_proposal("bk", prop, envelope={"pages": _pages(1), "blocks": []}, paths=repo)
    rec = load_proof_ledger("bk", paths=repo)["pages"]["1"]
    assert rec["signoff_method"] == "human"
    assert rec["attestation"]["proposal_sha256"] == hashlib.sha256(prop.read_bytes()).hexdigest()


def _write_verifications(path: Path, base_run_id: str = "run-1") -> Path:
    atomic_write_json(
        path,
        {
            "book_id": "bk",
            "base_run_id": base_run_id,
            "verify_id": "verify-1",
            "verifications": [
                {"page_number": 2, "block_id": "p0002-b0001", "verdict": "confirmed_original_compositor_ink"},
                {"page_number": 3, "block_id": "p0003-b0004", "verdict": "propose_correction"},
                {"page_number": 4, "block_id": "p0004-b0001", "verdict": "provider_error"},
                {"page_number": 5, "block_id": "p0005-b0001", "verdict": "crop_failed"},
            ],
        },
    )
    return path


def test_machine_rereads_record_only_pages_actually_read_back(tmp_path: Path):
    repo = _mini_repo(tmp_path)
    verif = _write_verifications(tmp_path / "v.json")
    res = record_machine_rereads("bk", verif, pages=_pages(5), paths=repo)
    assert res["recorded_pages"] == [2, 3]  # provider errors and failed crops are not re-reads

    ledger = load_proof_ledger("bk", paths=repo)
    ev = ledger["pages"]["2"]["evidence"]
    assert ev["verifications_sha256"] == hashlib.sha256(verif.read_bytes()).hexdigest()
    assert ev["confirmed_block_ids"] == ["p0002-b0001"]

    readiness = evaluate_edition_readiness(_pages(5), [], proof_ledger=ledger, run_id="run-1")
    assert readiness["reread_page_count"] == 2
    assert readiness["human_verified_page_count"] == 0
    assert readiness["eligible_tier"] == "machine_checked"
    assert readiness["provenance_statement"].startswith("Machine-checked; 2 of 5 pages")
    assert "no pages yet checked by a person" in readiness["provenance_statement"]

    # Evidence from a different extraction run does not cover the current text.
    other = evaluate_edition_readiness(_pages(5), [], proof_ledger=ledger, run_id="run-2")
    assert other["reread_page_count"] == 0
    assert other["stale_proof_page_count"] == 2


def test_machine_rereads_never_overwrite_a_person(tmp_path: Path):
    repo = _mini_repo(tmp_path)
    record_page_proof(
        "bk",
        page_number=2,
        source_page_sha256=f"{2:064x}",
        page_blocks=[],
        reviewer="reader_a",
        status="p1_proofed",
        attestation={"channel": "community_proposal", "proposal_sha256": "c" * 64},
        paths=repo,
    )
    res = record_machine_rereads("bk", _write_verifications(tmp_path / "v.json"), pages=_pages(5), paths=repo)
    assert res["skipped_human_pages"] == [2]
    assert load_proof_ledger("bk", paths=repo)["pages"]["2"]["signoff_method"] == "human"


def _drift_env() -> dict:
    blocks = [
        {
            "block_id": f"p{i:04d}-b0001",
            "page_number": i,
            "reading_order": 1,
            "type": "body",
            "bbox": [80, 100, 900, 300],
            "tagged_text": "The Rájput chiefs of Rájputána.",
            "plain_text": "The Rájput chiefs of Rájputána.",
        }
        for i in range(1, 6)
    ]
    blocks.append(
        {
            "block_id": "p0006-b0001",
            "page_number": 6,
            "reading_order": 1,
            "type": "body",
            "bbox": [80, 100, 900, 300],
            "tagged_text": "Here Rajput appears with silently dropped acute accent.",
            "plain_text": "Here Rajput appears with silently dropped acute accent.",
        }
    )
    return {"run_id": "run-1", "pages": _pages(6), "blocks": blocks}


def _reread_ledger(confirmed: list[str], *, page_text_sha256: str = "") -> dict:
    return {
        "version": "proof-ledger-v3",
        "book_id": "bk",
        "pages": {
            "6": {
                "page_number": 6,
                "status": "machine_reread",
                "signoff_method": "machine_reread",
                "source_page_sha256": f"{6:064x}",
                "page_text_sha256": page_text_sha256,
                "reviewer": "verify",
                "verified_at": "x",
                "evidence": {
                    "kind": "verify_hotspots",
                    "verify_id": "v",
                    "base_run_id": "run-1",
                    "verifications_sha256": "d" * 64,
                    "reread_block_ids": ["p0006-b0001", "p0006-b0009"],
                    "confirmed_block_ids": confirmed,
                },
            }
        },
    }


def _cats(res: dict) -> list[str]:
    return [it["category"] for it in res["items"] if it["page_number"] == 6]


def test_machine_reread_clears_only_the_confirmed_block():
    from akshara.proofing.ledger import compute_page_text_sha256

    env = _drift_env()
    p6_sha = compute_page_text_sha256([b for b in env["blocks"] if b["page_number"] == 6])
    assert "orthographic_diacritic_drift" in _cats(run_all_validators(env))
    # A re-read that confirmed some other block leaves the flag open.
    other = run_all_validators(env, proof_ledger=_reread_ledger(["p0006-b0009"], page_text_sha256=p6_sha))
    assert "orthographic_diacritic_drift" in _cats(other)
    # A re-read that confirmed this exact block as printed downgrades it to a preserved variant.
    same = run_all_validators(env, proof_ledger=_reread_ledger(["p0006-b0001"], page_text_sha256=p6_sha))
    assert "orthographic_compositor_variant" in _cats(same)
    # An unevidenced bulk stamp clears nothing.
    stamp = _bulk_stamp(6, None)
    for rec in stamp["pages"].values():
        rec.update(status="unreviewed", signoff_method="legacy_unevidenced")
    assert "orthographic_diacritic_drift" in _cats(run_all_validators(env, proof_ledger=stamp))


@pytest.mark.parametrize(
    "ledger_path", sorted(REPO_ROOT.glob("books/*/proof_ledger.json")), ids=lambda p: p.parent.name
)
def test_committed_ledgers_are_honest(ledger_path: Path):
    """Every committed ledger loads, and every claim is backed by its own kind of evidence."""
    from akshara.proofing.ledger import verify_ledger_scan_check_files

    data = json.loads(ledger_path.read_text(encoding="utf-8"))
    validate_data("correction_and_proof", data)
    proposals_dir = ledger_path.parent / "proposals"
    human_pages_dir = ledger_path.parent / "human_pages"
    attested_shas = set()
    if proposals_dir.is_dir():
        attested_shas |= {hashlib.sha256(p.read_bytes()).hexdigest() for p in proposals_dir.glob("*.json")}
    if human_pages_dir.is_dir():
        attested_shas |= {hashlib.sha256(p.read_bytes()).hexdigest() for p in human_pages_dir.glob("p[0-9]*.json")}
    for pn, rec in data["pages"].items():
        assert not ledger_record_problems(rec), (pn, ledger_record_problems(rec))
        if rec["signoff_method"] == "human":
            assert rec["attestation"]["proposal_sha256"] in attested_shas, f"page {pn}: no attested file on record"
        if rec["signoff_method"] == "legacy_unevidenced":
            assert rec["status"] == "unreviewed"
    ev_problems = verify_ledger_scan_check_files(ledger_path.parent.name, data, paths=RepoPaths.from_root())
    assert ev_problems == {}, ev_problems


def test_describe_provenance_does_not_call_community_or_blocked_editions_machine_checked():
    env = _drift_env()  # has an open review warning (`orthographic_diacritic_drift`)
    val = run_all_validators(env)
    rd = val["readiness"]
    assert rd["eligible_tier"] == "community"
    assert rd["provenance_statement"].startswith("Automated reading (")
    assert not rd["provenance_statement"].startswith("Machine-checked")


def test_provenance_counts_one_person_as_one_person():
    # D18 withdrew the two-person rule, so a single human sign-off must not be described as two people.
    from akshara.validation.apparatus_and_integrity import describe_provenance

    text = describe_provenance(
        {
            "eligible_tier": "community",
            "extracted_page_count": 10,
            "reread_page_count": 2,
            "human_verified_page_count": 3,
        }
    )
    assert "3 of 10 pages verified by a person" in text
    assert "two people" not in text


def test_a_note_printed_without_its_number_stays_separate_and_unlabelled():
    # Tea p. 36 prints "season21" in the text but no "21" before the note; the edition once invented "[21]".
    from akshara.compiler.section_notes import assemble_global_footnotes

    def fn(bid: str, text: str, label: str | None, **extra) -> dict:
        return {
            "block_id": bid,
            "page_number": 36,
            "type": "footnote",
            "note_label": label,
            "tagged_text": text,
            "plain_text": text,
            **extra,
        }

    body = {
        "block_id": "b1",
        "page_number": 36,
        "type": "body",
        "tagged_text": "season<sup>21</sup> and",
        "plain_text": "season21 and",
    }
    blocks = [body, fn("n20", "Report dated May 7th, 1852.", "20"), fn("n21", "Report dated May 6th, 1853.", None)]
    joined, _ = assemble_global_footnotes(blocks, {}, {36: "34"}, set())
    assert [n["tagged_text"] for n in joined] == ["Report dated May 7th, 1852. Report dated May 6th, 1853."]

    blocks[2] = fn("n21", "Report dated May 6th, 1853.", None, unlinked_note=True)
    separate, _ = assemble_global_footnotes(blocks, {}, {36: "34"}, set())
    assert [(n["label"], n["tagged_text"]) for n in separate] == [
        ("20", "Report dated May 7th, 1852."),
        ("Unmarked", "Report dated May 6th, 1853."),
    ]


def test_an_unnumbered_note_heading_a_page_continues_the_previous_note_even_across_a_plate():
    # Smith (1924): p. 432's note ends "d'Ou-"; a blank leaf and a plate follow; p. 435's notes open "kong,' in J. A.".
    # Other pages open with "(Īlichpur, …" or "January, 1191, …": capitals, but still the rest of the previous note.
    from akshara.proofing.corrections import _propagate_footnote_continuations

    def blk(bid: str, page: int, btype: str, text: str, label: str | None = None) -> dict:
        return {
            "block_id": bid,
            "page_number": page,
            "type": btype,
            "note_label": label,
            "tagged_text": text,
            "plain_text": text,
        }

    blocks = [
        blk("a1", 432, "body", "text"),
        blk("a2", 432, "footnote", "736 and 747 (Lévi and Chavannes, 'Itinéraire d'Ou-", "1"),
        blk("b1", 434, "illustration", ""),
        blk("c1", 435, "body", "text"),
        blk("c2", 435, "footnote", "kong,' in J. A., 1895, p. 353)."),
        blk("d1", 452, "body", "text"),
        blk("d2", 452, "footnote", "lent to the years A. D. 1191–3, extending from 29th", "1"),
        blk("e1", 453, "body", "text"),
        blk("e2", 453, "footnote", "January, 1191, to 26th December, 1193."),
        blk("e3", 453, "footnote", "A second note on the same page.", "2"),
    ]
    out = {b["block_id"]: b for b in _propagate_footnote_continuations(blocks, None)}
    assert out["a2"].get("continues_to_next") and out["c2"].get("continues_from_prev")
    assert out["d2"].get("continues_to_next") and out["e2"].get("continues_from_prev")
    assert not out["e3"].get("continues_from_prev")


def test_scan_checks_are_recorded_beside_verifier_evidence_and_never_over_a_person(tmp_path: Path):
    # D30: the AI lead's scan checks are machine evidence of their own kind, with the sha256 of the committed file.
    from akshara.core.paths import RepoPaths
    from akshara.proofing.ledger import ledger_record_problems, load_proof_ledger, record_scan_checks

    repo = RepoPaths.from_root(tmp_path)
    book_dir = repo.book_dir("b")
    book_dir.mkdir(parents=True)
    verifier = {
        "kind": "verify_hotspots",
        "verify_id": "hv",
        "base_run_id": "r1",
        "verifications_sha256": "a" * 64,
        "reread_block_ids": ["p0001-b0001"],
        "confirmed_block_ids": [],
        "verdicts": ["zoom_differs_unresolved"],
    }
    ledger = {
        "version": "proof-ledger-v3",
        "book_id": "b",
        "pages": {
            "1": {
                "page_number": 1,
                "status": "machine_reread",
                "signoff_method": "machine_reread",
                "source_page_sha256": "s1",
                "page_text_sha256": "",
                "reviewer": "v",
                "verified_at": "t",
                "evidence": verifier,
            },
            "3": {
                "page_number": 3,
                "status": "verified",
                "signoff_method": "human",
                "source_page_sha256": "s3",
                "page_text_sha256": "x",
                "reviewer": "ann",
                "verified_at": "t",
                "p1_reviewer": "bo",
                "attestation": {"channel": "community_proposal", "proposal_sha256": "c" * 64},
            },
        },
    }
    (book_dir / "proof_ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
    check = tmp_path / "check.json"
    check.write_text(
        json.dumps(
            {
                "book_id": "b",
                "check_id": "scan-1",
                "base_run_id": "r1",
                "reviewer": "scan-check:lead",
                "checks": [
                    {"page_number": 1, "block_id": "p0001-b0001", "verdict": "printed_as_read"},
                    {"page_number": 2, "block_id": "p0002-b0004", "verdict": "printed_as_read"},
                    {"page_number": 3, "block_id": "p0003-b0001", "verdict": "printed_as_read"},
                ],
            }
        ),
        encoding="utf-8",
    )
    pages = [{"page_number": n, "source_page_sha256": f"s{n}"} for n in (1, 2, 3)]
    res = record_scan_checks("b", check, pages=pages, paths=repo)
    assert res["recorded_pages"] == [1, 2] and res["skipped_human_pages"] == [3]
    out = load_proof_ledger("b", paths=repo)["pages"]
    assert out["1"]["evidence"] == verifier
    assert out["1"]["additional_evidence"][0]["kind"] == "scan_check"
    assert out["1"]["additional_evidence"][0]["confirmed_block_ids"] == ["p0001-b0001"]
    assert out["2"]["evidence"]["kind"] == "scan_check" and out["2"]["reviewer"] == "scan-check:lead"
    assert out["3"]["signoff_method"] == "human"
    assert not ledger_record_problems(out["1"]) and not ledger_record_problems(out["2"])


def test_a_numbered_note_is_never_merged_into_the_note_before_it():
    # Smith p. 54: a stale continuation decision made note 2 a continuation of note 1, which swallowed it.
    from akshara.compiler.section_notes import assemble_global_footnotes

    def fn(bid: str, text: str, label: str | None, **extra) -> dict:
        return {
            "block_id": bid,
            "page_number": 54,
            "type": "footnote",
            "note_label": label,
            "tagged_text": text,
            "plain_text": text,
            **extra,
        }

    blocks = [
        fn("n1", "The complete list ... some other scholars can admit.", "1"),
        fn("n2", "The Sākya territory, to the north of the modern Bastī.", "2", continues_from_prev=True),
    ]
    cont_map = {"53-54": {"footnote_continuations": [{"parent_footnote_id": "n1", "continuation_footnote_id": "n2"}]}}
    notes, _ = assemble_global_footnotes(blocks, cont_map, {54: "32"}, set())
    assert [n["label"] for n in notes] == ["1", "2"]


def test_footnote_parity_counts_margin_and_caption_callouts_and_ignores_raised_abbreviations():
    # Smith p. 536: callout 3 sits in a margin note; p. 267: `Vāᵒ` is an abbreviation, not callout `o`.
    from akshara.validation.apparatus_and_integrity import validate_apparatus_and_integrity

    def b(bid: str, btype: str, text: str, label: str | None = None, page: int = 7) -> dict:
        return {
            "block_id": bid,
            "page_number": page,
            "type": btype,
            "note_label": label,
            "tagged_text": text,
            "plain_text": text,
            "bbox": [100, 100, 900, 200],
            "reading_order": int(bid[-1]),
        }

    pages = [{"page_number": 7, "status": "extracted"}, {"page_number": 8, "status": "extracted"}]
    blocks = [
        b("p7b1", "body", "His temple at Tanjore.<sup>1</sup>"),
        b("p7b2", "margin_note", "Rājendra I, acc. A. D. 1018.<sup>2</sup>"),
        b("p7b3", "footnote", "<sup>1</sup> A coin.", "1"),
        b("p7b4", "footnote", "<sup>2</sup> Swamikannu Pillai's dates.", "2"),
        b("p8b1", "body", "or Śrī Pulumāyi Vā<sup>o</sup>, or Rāja Vā<sup>o</sup> Svāmī", page=8),
    ]
    found = [i for i in validate_apparatus_and_integrity(pages, blocks) if i.category == "footnote_marker_mismatch"]
    assert found == []


def test_footnote_parity_counts_epigraph_callouts() -> None:
    # Lays of Ancient India p. 91: '*' callout sits inside an epigraph block.
    from akshara.validation.apparatus_and_integrity import validate_apparatus_and_integrity

    pages = [{"page_number": 91, "status": "extracted"}]
    blocks = [
        {
            "block_id": "p0091-b0004",
            "page_number": 91,
            "type": "epigraph",
            "note_label": None,
            "tagged_text": "Quote mentioning the Oupnekhat.<sup>*</sup>",
            "plain_text": "Quote mentioning the Oupnekhat.*",
            "bbox": [100, 100, 900, 300],
            "reading_order": 4,
        },
        {
            "block_id": "p0091-b0005",
            "page_number": 91,
            "type": "footnote",
            "note_label": "*",
            "tagged_text": "<sup>*</sup> Latin translation of the Upanishads.",
            "plain_text": "* Latin translation of the Upanishads.",
            "bbox": [100, 600, 900, 660],
            "reading_order": 5,
        },
    ]
    found = [i for i in validate_apparatus_and_integrity(pages, blocks) if i.category == "footnote_marker_mismatch"]
    assert found == []


def test_machine_reread_empty_page_text_sha256_fails_closed() -> None:
    env = _drift_env()
    empty_ledger = _reread_ledger(["p0006-b0001"])  # page_text_sha256 == ""
    res = run_all_validators(env, proof_ledger=empty_ledger)
    # Empty page_text_sha256 must never silently pass or downgrade a review flag.
    assert "orthographic_diacritic_drift" in _cats(res)
    assert "orthographic_compositor_variant" not in _cats(res)
    assert res["readiness"]["reread_page_count"] == 0
    assert res["readiness"]["stale_proof_page_count"] == 1

    # Also test evaluate_edition_readiness directly with blocks supplied and missing/whitespace hash.
    whitespace_ledger = json.loads(json.dumps(empty_ledger))
    whitespace_ledger["pages"]["6"]["page_text_sha256"] = "   "
    rd = evaluate_edition_readiness(
        env["pages"], [], blocks=env["blocks"], proof_ledger=whitespace_ledger, run_id="run-1"
    )
    assert rd["reread_page_count"] == 0
    assert rd["stale_proof_page_count"] == 1


def test_scan_confirmed_upgrades_are_scoped_by_category(tmp_path: Path) -> None:
    from akshara.proofing.ledger import record_scan_checks

    repo = _mini_repo(tmp_path)
    # Modelled on Loveday (1914) p. 115 p0115-b0004: block carries BOTH an unlinked endnote callout
    # (`footnote_marker_mismatch`) AND diacritic drift (`Rajput` vs book-wide `Rájput`) AND a script anomaly (`vấgân`).
    blocks = [
        {
            "block_id": f"p{i:04d}-b0001",
            "page_number": i,
            "reading_order": 1,
            "type": "body",
            "bbox": [80, 100, 900, 300],
            "tagged_text": "The Rájput chiefs of Rájputána.",
            "plain_text": "The Rájput chiefs of Rájputána.",
        }
        for i in range(1, 6)
    ] + [
        {
            "block_id": "p0006-b0001",
            "page_number": 6,
            "reading_order": 1,
            "type": "body",
            "bbox": [80, 100, 900, 600],
            "tagged_text": 'As Chailley-Bert says, "guère—sauf" (<i>a</i>) Rajput local.<sup>1</sup> See vấgân.',
            "plain_text": 'As Chailley-Bert says, "guère—sauf" (a) Rajput local.1 See vấgân.',
        },
        {
            "block_id": "p0006-b0002",
            "page_number": 6,
            "reading_order": 2,
            "type": "footnote",
            "note_label": "a",
            "bbox": [80, 820, 900, 900],
            "tagged_text": "(<i>a</i>) Chailley-Bert, <i>L'Inde</i>, p. 7.",
            "plain_text": "(a) Chailley-Bert, L'Inde, p. 7.",
        },
    ]
    pages = _pages(6)
    env = {"book_id": "bk", "run_id": "run-1", "pages": pages, "blocks": blocks}

    sc_dir = repo.book_dir("bk") / "scan_checks"
    sc_dir.mkdir(parents=True, exist_ok=True)
    sc_diacritic = sc_dir / "2026-11-25-diacritic.json"
    atomic_write_json(
        sc_diacritic,
        {
            "version": "scan-check-v1",
            "book_id": "bk",
            "check_id": "scan-check-diacritic",
            "base_run_id": "run-1",
            "reviewer": "visual-audit",
            "checked_at": "2026-11-25T00:00:00Z",
            "checks": [
                {
                    "page_number": 6,
                    "block_id": "p0006-b0001",
                    "token": "guère—sauf / Rajput",
                    "verdict": "printed_as_read",
                    "categories": ["rare_character", "orthographic_diacritic_drift"],
                    "note": "Printed diacritics confirmed at 300 DPI.",
                }
            ],
        },
    )
    record_scan_checks("bk", sc_diacritic, pages=pages, blocks=blocks, paths=repo)
    ledger = load_proof_ledger("bk", paths=repo)
    assert ledger["pages"]["6"]["evidence"]["confirmed_categories_by_block"] == {
        "p0006-b0001": ["orthographic_diacritic_drift", "rare_character"]
    }

    res1 = run_all_validators(env, declared_scripts=["Latin"], proof_ledger=ledger)
    cats1 = {it["category"]: it["severity"] for it in res1["items"] if it["page_number"] == 6}
    assert cats1["orthographic_compositor_variant"] == "informational"
    # Footnote marker mismatch and script anomaly on the SAME block MUST NOT be silenced by a diacritic check!
    assert cats1["footnote_marker_mismatch"] == "review"
    assert cats1["script_anomaly"] == "review"

    # Adding a separate scan check explicitly covering footnote_marker_mismatch upgrades ONLY that category.
    sc_fn = sc_dir / "2026-11-25-fn.json"
    atomic_write_json(
        sc_fn,
        {
            "version": "scan-check-v1",
            "book_id": "bk",
            "check_id": "scan-check-fn",
            "base_run_id": "run-1",
            "reviewer": "visual-audit",
            "checked_at": "2026-11-25T00:05:00Z",
            "checks": [
                {
                    "page_number": 6,
                    "block_id": "p0006-b0001",
                    "token": "local.1",
                    "verdict": "printed_as_read",
                    "category": "footnote_marker_mismatch",
                    "note": "Superscript 1 refers to Appendix B endnote.",
                }
            ],
        },
    )
    record_scan_checks("bk", sc_fn, pages=pages, blocks=blocks, paths=repo)
    res2 = run_all_validators(env, declared_scripts=["Latin"], proof_ledger=load_proof_ledger("bk", paths=repo))
    cats2 = {it["category"]: it["severity"] for it in res2["items"] if it["page_number"] == 6}
    assert cats2["footnote_compositor_variant"] == "informational"
    assert cats2["script_anomaly"] == "review"


def test_verify_ledger_scan_check_files_flags_missing_drifted_and_unbacked_blocks(tmp_path: Path) -> None:
    from akshara.proofing.ledger import record_scan_checks, verify_ledger_scan_check_files

    repo = _mini_repo(tmp_path)
    pages = _pages(2)
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "tagged_text": "Printed text.",
            "plain_text": "Printed text.",
        }
    ]
    sc_dir = repo.book_dir("bk") / "scan_checks"
    sc_dir.mkdir(parents=True, exist_ok=True)
    sc_path = sc_dir / "2026-11-25.json"
    doc = {
        "version": "scan-check-v1",
        "book_id": "bk",
        "check_id": "scan-check-2026-11-25",
        "base_run_id": "run-1",
        "reviewer": "visual-audit",
        "checked_at": "2026-11-25T00:00:00Z",
        "checks": [
            {
                "page_number": 1,
                "block_id": "p0001-b0001",
                "token": "Printed",
                "verdict": "printed_as_read",
                "note": "Matches 300-DPI crop.",
            }
        ],
    }
    atomic_write_json(sc_path, doc)
    record_scan_checks("bk", sc_path, pages=pages, blocks=blocks, paths=repo)

    # 1. Clean: matches on-disk sha256 and recorded block
    ledger = load_proof_ledger("bk", paths=repo, verify_evidence_files=True)
    assert verify_ledger_scan_check_files("bk", ledger, paths=repo) == {}

    # 2. Drifted file (benign note edit without re-recording): sha256 mismatch flagged
    doc["checks"][0]["note"] = "Edited note after recording."
    atomic_write_json(sc_path, doc)
    drift_probs = verify_ledger_scan_check_files("bk", ledger, paths=repo)
    assert "1" in drift_probs and any("sha256 mismatch" in m for m in drift_probs["1"])
    with pytest.raises(ValueError, match="sha256 mismatch"):
        load_proof_ledger("bk", paths=repo, verify_evidence_files=True)

    # 3. Unbacked block (file exists and even matches sha if rewritten, but omits page 1 / block p0001-b0001)
    doc["checks"] = [
        {"page_number": 2, "block_id": "p0002-b0001", "token": "Other", "verdict": "printed_as_read", "note": "p2"}
    ]
    atomic_write_json(sc_path, doc)
    ledger["pages"]["1"]["evidence"]["verifications_sha256"] = hashlib.sha256(sc_path.read_bytes()).hexdigest()
    block_probs = verify_ledger_scan_check_files("bk", ledger, paths=repo)
    assert "1" in block_probs and any("p0001-b0001" in m for m in block_probs["1"])

    # 4. Missing scan_checks file on disk
    sc_path.unlink()
    miss_probs = verify_ledger_scan_check_files("bk", ledger, paths=repo)
    assert "1" in miss_probs and any("no matching file" in m for m in miss_probs["1"])


def test_unlabelled_footnote_upgraded_only_by_matching_scan_check(tmp_path: Path) -> None:
    """Confirmed `unlabelled_footnote` in committed scan_checks upgrades to informational `footnote_compositor_variant`."""
    from akshara.proofing.ledger import load_proof_ledger, record_scan_checks
    from akshara.validation import run_all_validators

    repo = _mini_repo(tmp_path)
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "bbox": [80, 100, 900, 500],
            "tagged_text": "Hereditary craftsmen worked steadily.",
            "plain_text": "Hereditary craftsmen worked steadily.",
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 2,
            "type": "footnote",
            "note_label": None,
            "bbox": [80, 820, 900, 900],
            "tagged_text": "‘<i>Industrial Arts of India</i>,’ 1880.",
            "plain_text": "‘Industrial Arts of India,’ 1880.",
        },
    ]
    pages = _pages(1)
    env = {"book_id": "bk", "run_id": "run-1", "pages": pages, "blocks": blocks}

    res_before = run_all_validators(env, declared_scripts=["Latin"])
    cats_before = {it["category"]: it["severity"] for it in res_before["items"] if it["page_number"] == 1}
    assert cats_before["unlabelled_footnote"] == "review"

    sc_dir = repo.book_dir("bk") / "scan_checks"
    sc_dir.mkdir(parents=True, exist_ok=True)
    sc_path = sc_dir / "2026-11-27.json"
    atomic_write_json(
        sc_path,
        {
            "version": "scan-check-v1",
            "book_id": "bk",
            "check_id": "scan-check-unlabelled",
            "base_run_id": "run-1",
            "reviewer": "visual-audit",
            "checked_at": "2026-11-27T00:00:00Z",
            "checks": [
                {
                    "page_number": 1,
                    "block_id": "p0001-b0002",
                    "token": "Industrial Arts of India, 1880.",
                    "verdict": "printed_as_read",
                    "category": "unlabelled_footnote",
                    "note": "Scan prints bottom citation with no footnote symbol or body callout.",
                }
            ],
        },
    )
    record_scan_checks("bk", sc_path, pages=pages, blocks=blocks, paths=repo)
    res_after = run_all_validators(env, declared_scripts=["Latin"], proof_ledger=load_proof_ledger("bk", paths=repo))
    cats_after = {it["category"]: it["severity"] for it in res_after["items"] if it["page_number"] == 1}
    assert cats_after["footnote_compositor_variant"] == "informational"
    assert "unlabelled_footnote" not in cats_after

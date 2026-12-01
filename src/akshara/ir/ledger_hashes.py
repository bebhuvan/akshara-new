"""Pure page-level proofing ledger invariants and content SHA-256 hashing."""

from __future__ import annotations

from typing import Any

from akshara.core.hashes import sha256_text

LEDGER_VERSION = "proof-ledger-v3"
SIGNOFF_HUMAN = "human"
SIGNOFF_MACHINE_REREAD = "machine_reread"
SIGNOFF_LEGACY = "legacy_unevidenced"
HUMAN_STATUSES = frozenset({"p1_proofed", "verified", "needs_review"})
HUMAN_ATTESTATION_CHANNELS = frozenset({"community_proposal", "proofing_export", "local_signoff"})
GENERIC_HUMAN_HANDLES = frozenset({"", "community", "anonymous", "unknown", "bot", "ai", "auto", "machine", "system"})
MACHINE_EVIDENCE_KINDS = frozenset({"verify_hotspots", "scan_check"})
REREAD_VERDICTS = frozenset(
    {"confirmed_original_compositor_ink", "propose_correction", "propose_split_block", "inspected_apparatus"}
)


def ledger_record_problems(rec: dict[str, Any]) -> list[str]:
    """Return why a ledger record does not hold up; an empty list means it is internally consistent."""
    method = rec.get("signoff_method")
    status = rec.get("status")
    problems: list[str] = []
    if method == SIGNOFF_HUMAN:
        if status not in HUMAN_STATUSES:
            problems.append(f"human sign-off has non-human status {status!r}")
        rev_clean = str(rec.get("reviewer") or "").strip().casefold()
        if rev_clean in GENERIC_HUMAN_HANDLES:
            problems.append("human sign-off requires a named non-generic reviewer handle")
        att = rec.get("attestation") or {}
        if att.get("channel") not in HUMAN_ATTESTATION_CHANNELS:
            problems.append("human sign-off lacks an attestation channel")
        if not att.get("proposal_sha256"):
            problems.append("human sign-off lacks the sha256 of the proposal it came from")
        if status in {"p1_proofed", "verified"}:
            if not rec.get("source_page_sha256"):
                problems.append("human sign-off lacks source_page_sha256")
            if not rec.get("page_text_sha256"):
                problems.append("human sign-off lacks page_text_sha256")
    elif method == SIGNOFF_MACHINE_REREAD:
        if status != "machine_reread":
            problems.append(f"machine re-read has status {status!r}")
        for ev in [rec.get("evidence") or {}, *(rec.get("additional_evidence") or [])]:
            if ev.get("kind") not in MACHINE_EVIDENCE_KINDS or not ev.get("reread_block_ids"):
                problems.append("machine re-read lacks verify-hotspots or scan-check evidence")
            elif not ev.get("verifications_sha256"):
                problems.append(f"{ev.get('kind')} evidence lacks the sha256 of its record")
    elif method == SIGNOFF_LEGACY:
        if status != "unreviewed":
            problems.append(f"legacy stamp must have status 'unreviewed', not {status!r}")
    else:
        problems.append(f"unknown signoff_method {method!r}")
    return problems


def is_human_verified_record(rec: dict[str, Any]) -> bool:
    """True for any `verified` page signed off against the scan by a named human reviewer (D37)."""
    if rec.get("signoff_method") != SIGNOFF_HUMAN or rec.get("status") != "verified":
        return False
    return not ledger_record_problems(rec)


def is_two_person_verified_record(rec: dict[str, Any]) -> bool:
    """True when two distinct named human reviewers independently verified the page (P1 != P2)."""
    if not is_human_verified_record(rec):
        return False
    rev = str(rec.get("reviewer") or "").strip().casefold()
    p1_rev = str(rec.get("p1_reviewer") or "").strip().casefold()
    return bool(rev and p1_rev and p1_rev not in GENERIC_HUMAN_HANDLES and p1_rev != rev)


def is_reread_record(rec: dict[str, Any], *, run_id: str | None = None) -> bool:
    """True when there is recorded evidence that this page was actually looked at again."""
    if ledger_record_problems(rec):
        return False
    if rec.get("signoff_method") == SIGNOFF_HUMAN:
        return rec.get("status") in {"p1_proofed", "verified"}
    if rec.get("signoff_method") == SIGNOFF_MACHINE_REREAD:
        base = (rec.get("evidence") or {}).get("base_run_id")
        return run_id is None or base == run_id
    return False


def compute_page_text_sha256(page_blocks: list[dict[str, Any]]) -> str:
    joined = "\n".join(
        f"{b['type']}:{b.get('tagged_text', '')}"
        for b in page_blocks
        if b.get("type") not in {"scanner_residue", "noise"}
    )
    return sha256_text(joined)

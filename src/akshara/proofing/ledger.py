"""Page-scoped `proof_ledger.json`: who or what checked each page, against which scan and text hashes.

Each page is hashed independently (`source_page_sha256` + `page_text_sha256`), so fixing one typo on page 12
never invalidates proofreading of the other pages. Split out of `corrections.py` (DECISIONS.md D52 ratchet).
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json
from akshara.core.hashes import sha256_text
from akshara.core.paths import RepoPaths
from akshara.core.schema import validate_data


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


def _extract_check_categories(check: dict[str, Any]) -> list[str]:
    """Return explicit validator categories declared on a scan_check item (empty if unscoped)."""
    raw_list = check.get("categories")
    if isinstance(raw_list, list):
        return sorted({str(c).strip() for c in raw_list if str(c).strip()})
    for key in ("category", "issue_code"):
        val = check.get(key)
        if isinstance(val, str) and val.strip():
            return [val.strip()]
    return []


def verify_ledger_scan_check_files(
    book_id: str,
    ledger: dict[str, Any],
    *,
    paths: RepoPaths | None = None,
) -> dict[str, list[str]]:
    """Verify every `scan_check` evidence entry against its committed `books/<book_id>/scan_checks/*.json` file.

    Checks three invariants per page/evidence record:
    1. A matching committed scan-check JSON exists under `books/<book_id>/scan_checks/`.
    2. Its on-disk raw-bytes SHA-256 equals `verifications_sha256`.
    3. Every block in `reread_block_ids` / `confirmed_block_ids` is actually backed by a matching check entry
       on that `page_number` in the cited file.
    """
    repo = paths or RepoPaths.from_root()
    sc_dir = repo.book_dir(book_id) / "scan_checks"
    by_id: dict[str, tuple[str, str, dict[str, Any]]] = {}
    by_sha: dict[str, tuple[str, str, dict[str, Any]]] = {}
    if sc_dir.is_dir():
        for sf in sorted(sc_dir.glob("*.json")):
            raw = sf.read_bytes()
            disk_sha = hashlib.sha256(raw).hexdigest()
            try:
                doc = json.loads(raw.decode("utf-8"))
            except Exception:
                continue
            cid = str(doc.get("check_id") or sf.stem)
            entry = (sf.name, disk_sha, doc)
            by_id[cid] = entry
            by_id[sf.stem] = entry
            by_sha[disk_sha] = entry

    problems: dict[str, list[str]] = {}
    for pn_str, rec in (ledger.get("pages") or {}).items():
        pnum = int(rec.get("page_number") or pn_str)
        page_probs: list[str] = []
        evs: list[dict[str, Any]] = []
        if isinstance(rec.get("evidence"), dict):
            evs.append(rec["evidence"])
        evs.extend(e for e in (rec.get("additional_evidence") or []) if isinstance(e, dict))
        for ev in evs:
            if ev.get("kind") != "scan_check":
                continue
            vid = str(ev.get("verify_id") or "")
            rec_sha = str(ev.get("verifications_sha256") or "")
            hit = by_id.get(vid) or by_sha.get(rec_sha)
            if hit is None:
                page_probs.append(
                    f"scan_check evidence {vid!r} has no matching file under books/{book_id}/scan_checks/"
                )
                continue
            fname, disk_sha, doc = hit
            if disk_sha != rec_sha:
                page_probs.append(
                    f"scan_check evidence {vid!r} ({fname}) sha256 mismatch: ledger={rec_sha[:12]} != disk={disk_sha[:12]}"
                )
            checks_p = [c for c in (doc.get("checks") or []) if int(c.get("page_number", -1)) == pnum]
            check_bids = {str(c.get("block_id")) for c in checks_p if c.get("block_id") is not None}
            conf_bids = {
                str(c.get("block_id"))
                for c in checks_p
                if c.get("block_id") is not None and c.get("verdict") == "printed_as_read"
            }
            missing_reread = sorted(set(str(b) for b in (ev.get("reread_block_ids") or [])) - check_bids)
            missing_conf = sorted(set(str(b) for b in (ev.get("confirmed_block_ids") or [])) - conf_bids)
            if missing_reread:
                page_probs.append(
                    f"scan_check evidence {vid!r} ({fname}) does not record page {pnum} reread block(s) {missing_reread}"
                )
            if missing_conf:
                page_probs.append(
                    f"scan_check evidence {vid!r} ({fname}) does not confirm page {pnum} block(s) {missing_conf}"
                )
        if page_probs:
            problems[str(pn_str)] = page_probs
    return problems


def load_proof_ledger(
    book_id: str,
    *,
    paths: RepoPaths | None = None,
    verify_evidence_files: bool = False,
) -> dict[str, Any]:
    repo = paths or RepoPaths.from_root()
    ledger_path = repo.book_dir(book_id) / "proof_ledger.json"
    if not ledger_path.is_file():
        return {"version": LEDGER_VERSION, "book_id": book_id, "pages": {}}
    data = json.loads(ledger_path.read_text(encoding="utf-8"))
    validate_data("correction_and_proof", data)
    bad = {pn: ledger_record_problems(rec) for pn, rec in (data.get("pages") or {}).items()}
    bad = {pn: p for pn, p in bad.items() if p}
    if bad:
        raise ValueError(f"{ledger_path}: inconsistent proof ledger records {bad}")
    if verify_evidence_files:
        ev_bad = verify_ledger_scan_check_files(book_id, data, paths=repo)
        if ev_bad:
            raise ValueError(f"{ledger_path}: scan_check evidence file mismatch {ev_bad}")
    return data


def _save_proof_ledger(book_id: str, ledger: dict[str, Any], repo: RepoPaths) -> Path:
    ledger["version"] = LEDGER_VERSION
    validate_data("correction_and_proof", ledger)
    for pn, rec in (ledger.get("pages") or {}).items():
        problems = ledger_record_problems(rec)
        if problems:
            raise ValueError(f"Refusing to write proof ledger page {pn} for {book_id}: {problems}")
    return atomic_write_json(repo.book_dir(book_id) / "proof_ledger.json", ledger)


def record_page_proof(
    book_id: str,
    *,
    page_number: int,
    source_page_sha256: str,
    page_blocks: list[dict[str, Any]],
    reviewer: str,
    attestation: dict[str, Any],
    status: str = "verified",
    p1_reviewer: str | None = None,
    paths: RepoPaths | None = None,
) -> Path:
    """Record a person's page sign-off (`intake_community_proposal`, `intake_proofing_export`, or `signoff_page_local`).

    `attestation` must name the channel and the sha256 of the file the sign-off came from,
    so every human claim can be traced to a reviewable file in git.
    """
    if status not in HUMAN_STATUSES:
        raise ValueError(f"Human sign-off status must be one of {sorted(HUMAN_STATUSES)}, not {status!r}")
    if not reviewer.strip() or reviewer.strip().casefold() in GENERIC_HUMAN_HANDLES:
        raise ValueError("Human sign-off needs a named non-generic reviewer handle")
    repo = paths or RepoPaths.from_root()
    ledger = load_proof_ledger(book_id, paths=repo)
    page_only_blocks = [b for b in page_blocks if int(b.get("page_number", page_number)) == int(page_number)]
    new_text_sha = compute_page_text_sha256(page_only_blocks)
    now_iso = datetime.now(timezone.utc).isoformat()
    pages_map = ledger.setdefault("pages", {})
    prev_rec = pages_map.get(str(page_number)) or {}
    prev_is_human = prev_rec.get("signoff_method") == SIGNOFF_HUMAN
    same_scan = prev_rec.get("source_page_sha256") == source_page_sha256
    eff_status = status

    rec_obj: dict[str, Any] = {
        "page_number": int(page_number),
        "status": eff_status,
        "signoff_method": SIGNOFF_HUMAN,
        "source_page_sha256": source_page_sha256,
        "page_text_sha256": new_text_sha,
        "reviewer": reviewer.strip(),
        "verified_at": now_iso,
        "attestation": dict(attestation),
    }
    p1_explicit = (p1_reviewer or "").strip()
    if (
        eff_status == "verified"
        and p1_explicit
        and p1_explicit.casefold() != reviewer.strip().casefold()
        and p1_explicit.casefold() not in GENERIC_HUMAN_HANDLES
    ):
        rec_obj["p1_reviewer"] = p1_explicit
        rec_obj["p1_verified_at"] = prev_rec.get("verified_at") if (prev_is_human and same_scan) else now_iso
    elif eff_status == "verified" and prev_is_human and same_scan and prev_rec.get("page_text_sha256") == new_text_sha:
        prev_rev = str(prev_rec.get("reviewer") or "").strip()
        if (
            prev_rec.get("status") in {"p1_proofed", "verified"}
            and prev_rev
            and prev_rev.casefold() != reviewer.strip().casefold()
            and prev_rev.casefold() not in GENERIC_HUMAN_HANDLES
        ):
            rec_obj["p1_reviewer"] = prev_rev
            rec_obj["p1_verified_at"] = prev_rec.get("verified_at")
        elif (
            prev_rec.get("p1_reviewer")
            and str(prev_rec.get("p1_reviewer") or "").strip().casefold() != reviewer.strip().casefold()
        ):
            rec_obj["p1_reviewer"] = prev_rec.get("p1_reviewer")
            rec_obj["p1_verified_at"] = prev_rec.get("p1_verified_at")
    if prev_rec.get("legacy_stamp"):
        rec_obj["legacy_stamp"] = prev_rec["legacy_stamp"]

    pages_map[str(page_number)] = rec_obj
    return _save_proof_ledger(book_id, ledger, repo)


def record_machine_rereads(
    book_id: str,
    verifications_path: str | Path,
    *,
    pages: list[dict[str, Any]],
    blocks: list[dict[str, Any]] | None = None,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    """Record, per page, the evidence that `verify-hotspots` re-read flagged passages there.

    Never overwrites a person's sign-off. `pages` are the base run's page records (for scan hashes).
    When `blocks` is given (post-correction blocks from the base run), records `page_text_sha256`.
    """
    repo = paths or RepoPaths.from_root()
    vpath = Path(verifications_path)
    raw = vpath.read_bytes()
    doc = json.loads(raw.decode("utf-8"))
    if str(doc.get("book_id") or "") != book_id:
        raise ValueError(f"{vpath} belongs to {doc.get('book_id')!r}, not {book_id!r}")
    verif_sha = hashlib.sha256(raw).hexdigest()
    by_page: dict[int, list[dict[str, Any]]] = {}
    for v in doc.get("verifications") or []:
        if v.get("verdict") in REREAD_VERDICTS:
            by_page.setdefault(int(v["page_number"]), []).append(v)
    scan_sha = {int(p["page_number"]): str(p.get("source_page_sha256") or "") for p in pages}
    text_sha_by_page: dict[int, str] = {}
    if blocks is not None:
        blocks_by_p: dict[int, list[dict[str, Any]]] = {}
        for blk in blocks:
            blocks_by_p.setdefault(int(blk["page_number"]), []).append(blk)
        for pnum_k in by_page:
            text_sha_by_page[pnum_k] = compute_page_text_sha256(blocks_by_p.get(pnum_k, []))

    ledger = load_proof_ledger(book_id, paths=repo)
    pages_map = ledger.setdefault("pages", {})
    recorded: list[int] = []
    skipped_human: list[int] = []
    for pnum, items in sorted(by_page.items()):
        prev = pages_map.get(str(pnum)) or {}
        if prev.get("signoff_method") == SIGNOFF_HUMAN:
            skipped_human.append(pnum)
            continue
        if not scan_sha.get(pnum):
            raise ValueError(f"Page {pnum} of {book_id} has no source_page_sha256 in the base run")
        preserved_text_sha = (
            str(prev.get("page_text_sha256") or "") if prev.get("source_page_sha256") == scan_sha[pnum] else ""
        )
        rec: dict[str, Any] = {
            "page_number": pnum,
            "status": "machine_reread",
            "signoff_method": SIGNOFF_MACHINE_REREAD,
            "source_page_sha256": scan_sha[pnum],
            "page_text_sha256": text_sha_by_page.get(pnum, preserved_text_sha),
            "reviewer": str(doc.get("reviewer") or f"verify-hotspots:{doc.get('verify_id')}"),
            "verified_at": datetime.fromtimestamp(vpath.stat().st_mtime, tz=timezone.utc).isoformat(),
            "evidence": {
                "kind": "verify_hotspots",
                "verify_id": str(doc.get("verify_id") or ""),
                "base_run_id": str(doc.get("base_run_id") or ""),
                "verifications_sha256": verif_sha,
                "reread_block_ids": sorted({str(v.get("block_id")) for v in items}),
                "confirmed_block_ids": sorted(
                    {str(v.get("block_id")) for v in items if v.get("verdict") == "confirmed_original_compositor_ink"}
                ),
                "verdicts": sorted({str(v.get("verdict")) for v in items}),
            },
        }
        if prev.get("legacy_stamp"):
            rec["legacy_stamp"] = prev["legacy_stamp"]
        kept = _scan_check_evidence(prev)
        if kept:
            rec["additional_evidence"] = kept
        pages_map[str(pnum)] = rec
        recorded.append(pnum)
    _save_proof_ledger(book_id, ledger, repo)
    return {"book_id": book_id, "recorded_pages": recorded, "skipped_human_pages": skipped_human}


def _scan_check_evidence(rec: dict[str, Any]) -> list[dict[str, Any]]:
    """Scan-check evidence already on a page record, so a later verifier run never erases it."""
    found = [e for e in rec.get("additional_evidence") or [] if e.get("kind") == "scan_check"]
    if (rec.get("evidence") or {}).get("kind") == "scan_check":
        found.insert(0, rec["evidence"])
    return found


def record_scan_checks(
    book_id: str,
    check_path: str | Path,
    *,
    pages: list[dict[str, Any]],
    blocks: list[dict[str, Any]] | None = None,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    """Record a committed scan-check file (D30) as machine re-read evidence, page by page.

    The file lists every block checked against crops of the scan with its verdict: `printed_as_read` blocks become
    confirmed (their accent-drift items turn into attested compositor variants). Never touches a person's sign-off,
    and is added beside verify-hotspots evidence rather than replacing it.
    """
    repo = paths or RepoPaths.from_root()
    cpath = Path(check_path)
    raw = cpath.read_bytes()
    doc = json.loads(raw.decode("utf-8"))
    if str(doc.get("book_id") or "") != book_id:
        raise ValueError(f"{cpath} belongs to {doc.get('book_id')!r}, not {book_id!r}")
    check_sha = hashlib.sha256(raw).hexdigest()
    by_page: dict[int, list[dict[str, Any]]] = {}
    for c in doc.get("checks") or []:
        by_page.setdefault(int(c["page_number"]), []).append(c)
    scan_sha = {int(p["page_number"]): str(p.get("source_page_sha256") or "") for p in pages}
    text_sha_by_page: dict[int, str] = {}
    if blocks is not None:
        blocks_by_p: dict[int, list[dict[str, Any]]] = {}
        for blk in blocks:
            blocks_by_p.setdefault(int(blk["page_number"]), []).append(blk)
        for pnum_k in by_page:
            text_sha_by_page[pnum_k] = compute_page_text_sha256(blocks_by_p.get(pnum_k, []))

    ledger = load_proof_ledger(book_id, paths=repo)
    pages_map = ledger.setdefault("pages", {})
    recorded: list[int] = []
    skipped_human: list[int] = []
    for pnum, checks in sorted(by_page.items()):
        prev = pages_map.get(str(pnum)) or {}
        if prev.get("signoff_method") == SIGNOFF_HUMAN:
            skipped_human.append(pnum)
            continue
        if not scan_sha.get(pnum):
            raise ValueError(f"Page {pnum} of {book_id} has no source_page_sha256 in the base run")
        confirmed_by_bid: dict[str, set[str]] = {}
        unscoped_bids: set[str] = set()
        for c in checks:
            if c.get("verdict") != "printed_as_read":
                continue
            bid_s = str(c["block_id"])
            cats = _extract_check_categories(c)
            if cats:
                confirmed_by_bid.setdefault(bid_s, set()).update(cats)
            else:
                unscoped_bids.add(bid_s)
        confirmed_categories_by_block = {
            bid_s: sorted(cats) for bid_s, cats in sorted(confirmed_by_bid.items()) if bid_s not in unscoped_bids
        }
        evidence: dict[str, Any] = {
            "kind": "scan_check",
            "verify_id": str(doc.get("check_id") or cpath.stem),
            "base_run_id": str(doc.get("base_run_id") or ""),
            "verifications_sha256": check_sha,
            "reread_block_ids": sorted({str(c["block_id"]) for c in checks}),
            "confirmed_block_ids": sorted(
                {str(c["block_id"]) for c in checks if c.get("verdict") == "printed_as_read"}
            ),
            "verdicts": sorted({str(c.get("verdict")) for c in checks}),
        }
        if confirmed_categories_by_block:
            evidence["confirmed_categories_by_block"] = confirmed_categories_by_block
        if prev.get("signoff_method") == SIGNOFF_MACHINE_REREAD:
            prev_ev = prev.get("evidence") or {}
            kept_sha = (
                str(prev.get("page_text_sha256") or "") if prev.get("source_page_sha256") == scan_sha[pnum] else ""
            )
            if prev_ev.get("kind") == "scan_check" and prev_ev.get("verify_id") == evidence["verify_id"]:
                rec = dict(prev)
                rec["evidence"] = evidence
                rec["source_page_sha256"] = scan_sha[pnum]
                rec["page_text_sha256"] = text_sha_by_page.get(pnum, kept_sha)
                rec["reviewer"] = str(doc.get("reviewer") or rec.get("reviewer") or "scan-check")
                rec["verified_at"] = str(doc.get("checked_at") or datetime.now(timezone.utc).isoformat())
                pages_map[str(pnum)] = rec
            else:
                others = [
                    e
                    for e in prev.get("additional_evidence") or []
                    if not (e.get("kind") == "scan_check" and e.get("verify_id") == evidence["verify_id"])
                ]
                prev["additional_evidence"] = [*others, evidence]
                prev["page_text_sha256"] = text_sha_by_page.get(pnum, kept_sha)
                pages_map[str(pnum)] = prev
        else:
            rec: dict[str, Any] = {
                "page_number": pnum,
                "status": "machine_reread",
                "signoff_method": SIGNOFF_MACHINE_REREAD,
                "source_page_sha256": scan_sha[pnum],
                "page_text_sha256": text_sha_by_page.get(pnum, ""),
                "reviewer": str(doc.get("reviewer") or "scan-check"),
                "verified_at": str(doc.get("checked_at") or datetime.now(timezone.utc).isoformat()),
                "evidence": evidence,
            }
            if prev.get("legacy_stamp"):
                rec["legacy_stamp"] = prev["legacy_stamp"]
            pages_map[str(pnum)] = rec
        recorded.append(pnum)
    _save_proof_ledger(book_id, ledger, repo)
    return {"book_id": book_id, "recorded_pages": recorded, "skipped_human_pages": skipped_human}

"""Book-scoped, anchor-matched corrections and page-scoped proof_ledger.json.

Fixes two major `akshara_rebuild` traps:
1. Corrections live in Git-tracked `books/<book_id>/corrections/` (not ephemeral `workspace/runs/`),
   matching blocks by `(page_number, anchor_text)` fallback when `block_id` shifts across reruns,
   and cleanly supporting `set_text`, `set_type`, `set_cells`, `split_block`, `merge_with_next`,
   and `drop_residue`.
2. `proof_ledger.json` hashes each page independently (`source_page_sha256` + `page_text_sha256`),
   so fixing one typo on page 12 never invalidates human proofreading on the other 400 pages.
"""

from __future__ import annotations

import difflib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json
from akshara.core.hashes import sha256_text
from akshara.core.paths import RepoPaths
from akshara.core.schema import validate_data
from akshara.core.tags import parse_tagged_text


def load_book_corrections(book_id: str, *, paths: RepoPaths | None = None) -> list[dict[str, Any]]:
    repo = paths or RepoPaths.from_root()
    corr_dir = repo.book_dir(book_id) / "corrections"
    if not corr_dir.is_dir():
        return []
    all_corrs: list[dict[str, Any]] = []
    for path in sorted(corr_dir.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        validate_data("correction_and_proof", payload)
        all_corrs.extend(payload.get("corrections") or [])
    return all_corrs


def save_book_corrections(
    book_id: str,
    corrections: list[dict[str, Any]],
    *,
    filename: str = "canonical.json",
    paths: RepoPaths | None = None,
) -> Path:
    repo = paths or RepoPaths.from_root()
    target = repo.book_dir(book_id) / "corrections" / filename
    payload = {
        "version": "correction-v2",
        "book_id": book_id,
        "corrections": corrections,
    }
    validate_data("correction_and_proof", payload)
    return atomic_write_json(target, payload)


def apply_book_corrections(
    blocks: list[dict[str, Any]],
    corrections: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Replay anchor-matched corrections onto `blocks` without mutating raw extraction evidence."""
    if not corrections:
        return list(blocks), {"applied": 0, "unmatched": 0, "details": []}

    by_page: dict[int, list[dict[str, Any]]] = {}
    for blk in blocks:
        by_page.setdefault(int(blk["page_number"]), []).append(dict(blk))

    applied = 0
    unmatched = 0
    details: list[dict[str, Any]] = []

    for corr in corrections:
        pnum = int(corr["page_number"])
        page_blocks = by_page.get(pnum)
        if not page_blocks:
            unmatched += 1
            details.append({"correction_id": corr["correction_id"], "status": "unmatched_page"})
            continue

        idx = _locate_target_block_index(page_blocks, corr)
        if idx is None:
            unmatched += 1
            details.append({"correction_id": corr["correction_id"], "status": "unmatched_anchor"})
            continue

        op = corr["op"]
        target = dict(page_blocks[idx])

        if op == "set_text":
            new_tagged, new_plain, new_spans = parse_tagged_text(str(corr.get("replacement_tagged_text") or ""))
            target["tagged_text"] = new_tagged
            target["plain_text"] = new_plain
            target["style_spans"] = [s.to_dict() for s in new_spans]
            if corr.get("replacement_type"):
                target["type"] = str(corr["replacement_type"])
            page_blocks[idx] = target
        elif op == "set_type":
            target["type"] = str(corr.get("replacement_type") or target["type"])
            page_blocks[idx] = target
        elif op == "set_cells":
            raw_cells = corr.get("replacement_cells") or []
            norm_cells = []
            for cell in raw_cells:
                txt_str = cell.get("text", "") if isinstance(cell, dict) else str(cell)
                ct, cp, _ = parse_tagged_text(str(txt_str))
                norm_cells.append(
                    {
                        "text": ct,
                        "plain_text": cp,
                        "colspan": int(cell.get("colspan", 1)) if isinstance(cell, dict) else 1,
                        "rowspan": int(cell.get("rowspan", 1)) if isinstance(cell, dict) else 1,
                    }
                )
            target["cells"] = norm_cells
            joined = " | ".join(c["text"] for c in norm_cells)
            ct, cp, sp = parse_tagged_text(joined)
            target["tagged_text"] = ct
            target["plain_text"] = cp
            target["style_spans"] = [s.to_dict() for s in sp]
            page_blocks[idx] = target
        elif op == "drop_residue":
            target["type"] = "scanner_residue"
            page_blocks[idx] = target
        elif op == "split_block":
            parts = corr.get("split_blocks") or []
            replacement_list: list[dict[str, Any]] = []
            for s_idx, spec in enumerate(parts, start=1):
                st, sp_plain, sp_spans = parse_tagged_text(str(spec.get("tagged_text") or spec.get("text") or ""))
                sub = dict(target)
                sub["block_id"] = f"{target['block_id']}-s{s_idx}"
                sub["type"] = str(spec.get("type") or target["type"])
                sub["tagged_text"] = st
                sub["plain_text"] = sp_plain
                sub["style_spans"] = [s.to_dict() for s in sp_spans]
                if "note_label" in spec:
                    sub["note_label"] = spec["note_label"]
                replacement_list.append(sub)
            if replacement_list:
                page_blocks[idx : idx + 1] = replacement_list
        elif op == "merge_with_next" and idx + 1 < len(page_blocks):
            nxt = page_blocks[idx + 1]
            merged_raw = f"{target['tagged_text']} {nxt['tagged_text']}".strip()
            mt, mp, ms = parse_tagged_text(merged_raw)
            target["tagged_text"] = mt
            target["plain_text"] = mp
            target["style_spans"] = [s.to_dict() for s in ms]
            page_blocks[idx : idx + 2] = [target]

        # Renumber reading_order cleanly on this page
        for order_i, b in enumerate(page_blocks, start=1):
            b["reading_order"] = order_i

        applied += 1
        details.append(
            {
                "correction_id": corr["correction_id"],
                "page_number": pnum,
                "matched_block_id": target["block_id"],
                "op": op,
                "status": "applied",
            }
        )

    flat = [b for p in sorted(by_page) for b in by_page[p]]
    return flat, {"applied": applied, "unmatched": unmatched, "details": details}


def _locate_target_block_index(page_blocks: list[dict[str, Any]], corr: dict[str, Any]) -> int | None:
    hint_id = corr.get("block_id_hint")
    anchor = (corr.get("anchor_text") or "").strip()

    # 1. If block_id_hint matches AND anchor_text is either absent or reasonably similar, use exact block_id
    if hint_id:
        for idx, blk in enumerate(page_blocks):
            if blk["block_id"] == hint_id:
                if not anchor:
                    return idx
                sim = difflib.SequenceMatcher(None, anchor, blk.get("plain_text", "")).ratio()
                if anchor in blk.get("plain_text", "") or sim >= 0.55:
                    return idx

    # 2. Fallback: fuzzy/substring anchor match across all blocks on the same physical page!
    if anchor:
        for idx, blk in enumerate(page_blocks):
            if anchor in blk.get("plain_text", ""):
                return idx
        best_idx: int | None = None
        best_ratio = 0.0
        for idx, blk in enumerate(page_blocks):
            ratio = difflib.SequenceMatcher(None, anchor, blk.get("plain_text", "")).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                best_idx = idx
        if best_idx is not None and best_ratio >= 0.65:
            return best_idx
    return None


# --- Page-Scoped Proof Ledger ---

def compute_page_text_sha256(page_blocks: list[dict[str, Any]]) -> str:
    joined = "\n".join(
        f"{b['type']}:{b.get('tagged_text', '')}"
        for b in page_blocks
        if b.get("type") not in {"scanner_residue", "noise"}
    )
    return sha256_text(joined)


def load_proof_ledger(book_id: str, *, paths: RepoPaths | None = None) -> dict[str, Any]:
    repo = paths or RepoPaths.from_root()
    ledger_path = repo.book_dir(book_id) / "proof_ledger.json"
    if not ledger_path.is_file():
        return {"version": "proof-ledger-v2", "book_id": book_id, "pages": {}}
    data = json.loads(ledger_path.read_text(encoding="utf-8"))
    validate_data("correction_and_proof", data)
    return data


def record_page_proof(
    book_id: str,
    *,
    page_number: int,
    source_page_sha256: str,
    page_blocks: list[dict[str, Any]],
    reviewer: str,
    status: str = "verified",
    paths: RepoPaths | None = None,
) -> Path:
    repo = paths or RepoPaths.from_root()
    ledger = load_proof_ledger(book_id, paths=repo)
    page_only_blocks = [
        b for b in page_blocks if int(b.get("page_number", page_number)) == int(page_number)
    ]
    ledger.setdefault("pages", {})[str(page_number)] = {
        "page_number": int(page_number),
        "status": status,
        "source_page_sha256": source_page_sha256,
        "page_text_sha256": compute_page_text_sha256(page_only_blocks),
        "reviewer": reviewer,
        "verified_at": datetime.now(timezone.utc).isoformat(),
    }
    validate_data("correction_and_proof", ledger)
    return atomic_write_json(repo.book_dir(book_id) / "proof_ledger.json", ledger)


def intake_community_proposal(
    book_id: str,
    proposal_json_path: str | Path,
    *,
    envelope: dict[str, Any] | None = None,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    """Ingest a community proofreading proposal JSON (from Worker PR or GitHub Issue) into `books/<book_id>/`."""
    repo = paths or RepoPaths.from_root()
    proposal = json.loads(Path(proposal_json_path).read_text(encoding="utf-8"))
    existing = load_book_corrections(book_id, paths=repo)
    existing_ids = {c["correction_id"] for c in existing}
    added_corrs = 0
    for corr in proposal.get("corrections") or []:
        if corr["correction_id"] not in existing_ids:
            existing.append(corr)
            existing_ids.add(corr["correction_id"])
            added_corrs += 1
    if added_corrs:
        save_book_corrections(book_id, existing, paths=repo)

    verified_pages = 0
    if proposal.get("page_signoff") and envelope is not None:
        signoff = proposal["page_signoff"]
        pnum = int(signoff["page_number"])
        p_rec = next((p for p in envelope.get("pages", []) if int(p["page_number"]) == pnum), None)
        if p_rec:
            # Recompute post-correction page blocks for accurate page_text_sha256
            updated_blocks, _ = apply_book_corrections(envelope.get("blocks", []), existing)
            p_blocks = [b for b in updated_blocks if int(b["page_number"]) == pnum]
            record_page_proof(
                book_id,
                page_number=pnum,
                source_page_sha256=p_rec["source_page_sha256"],
                page_blocks=p_blocks,
                reviewer=str(signoff.get("reviewer") or "community"),
                paths=repo,
            )
            verified_pages += 1

    return {"book_id": book_id, "added_corrections": added_corrs, "verified_pages": verified_pages}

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
            if "replacement_note_label" in corr:
                target["note_label"] = corr["replacement_note_label"]
            if corr.get("replacement_bbox"):
                target["bbox"] = [int(v) for v in corr["replacement_bbox"]]
            if corr.get("replacement_orientation"):
                target["figure_orientation"] = str(corr["replacement_orientation"])
            page_blocks[idx] = target
        elif op == "set_type":
            target["type"] = str(corr.get("replacement_type") or target["type"])
            if "replacement_note_label" in corr:
                target["note_label"] = corr["replacement_note_label"]
            if corr.get("replacement_bbox"):
                target["bbox"] = [int(v) for v in corr["replacement_bbox"]]
            if corr.get("replacement_orientation"):
                target["figure_orientation"] = str(corr["replacement_orientation"])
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


def _normalize_ir_block_orthography(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ensure blocks loaded from older `ir/blocks.json` runs receive current `nfc_text`
    normalization (presentation-ligature decomposition and VLM UTF-8 percent-escape repair).
    """
    from akshara.core.hashes import nfc_text

    out: list[dict[str, Any]] = []
    for blk in blocks:
        tt = str(blk.get("tagged_text") or "")
        pt = str(blk.get("plain_text") or "")
        cells = blk.get("cells")
        needs_block_refresh = nfc_text(tt) != tt or nfc_text(pt) != pt
        needs_cell_refresh = bool(
            cells
            and any(
                nfc_text(str(c.get("tagged_text") or "")) != str(c.get("tagged_text") or "")
                or nfc_text(str(c.get("plain_text") or "")) != str(c.get("plain_text") or "")
                for c in cells
            )
        )
        if not needs_block_refresh and not needs_cell_refresh:
            out.append(blk)
            continue
        updated = dict(blk)
        if needs_block_refresh:
            nt, np, nspans = parse_tagged_text(tt)
            updated["tagged_text"] = nt
            updated["plain_text"] = np
            updated["style_spans"] = [s.to_dict() for s in nspans]
        if needs_cell_refresh and cells:
            new_cells = []
            for c in cells:
                ct = str(c.get("tagged_text") or "")
                cp = str(c.get("plain_text") or "")
                if nfc_text(ct) != ct or nfc_text(cp) != cp:
                    cnt, cnp, _ = parse_tagged_text(ct)
                    nc = dict(c)
                    nc["tagged_text"] = cnt
                    nc["plain_text"] = cnp
                    new_cells.append(nc)
                else:
                    new_cells.append(c)
            updated["cells"] = new_cells
        out.append(updated)
    return out


def _propagate_footnote_continuations(
    blocks: list[dict[str, Any]],
    continuation_decisions: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Propagate cross-page `continues_to_next` / `continues_from_prev` flags onto footnote blocks
    from Stage 4 `continuation_decisions` and deterministic mid-sentence continuation syntax,
    ensuring validator parity matches `BookAST` global footnote stitching.
    """
    from akshara.validation.apparatus_and_integrity import is_unnumbered_bibliographic_note

    parent_ids: set[str] = set()
    cont_ids: set[str] = set()
    for pair_data in (continuation_decisions or {}).values():
        if not isinstance(pair_data, dict):
            continue
        for fc in pair_data.get("footnote_continuations") or []:
            if fc.get("parent_footnote_id"):
                parent_ids.add(str(fc["parent_footnote_id"]))
            if fc.get("continuation_footnote_id"):
                cont_ids.add(str(fc["continuation_footnote_id"]))

    by_page: dict[int, list[dict[str, Any]]] = {}
    for blk in blocks:
        by_page.setdefault(int(blk["page_number"]), []).append(blk)

    for pnum in sorted(by_page):
        prev_blocks = by_page.get(pnum - 1)
        if not prev_blocks:
            continue
        prev_fns = [b for b in prev_blocks if b.get("type") == "footnote"]
        if not prev_fns:
            continue

        curr_blocks = by_page[pnum]
        first_curr_fn: dict[str, Any] | None = None
        prev_non_trivial_type: str | None = None
        for b in curr_blocks:
            bt = b.get("type")
            if bt == "footnote":
                first_curr_fn = b
                break
            if bt not in {"running_header", "folio", "scanner_residue", "noise"}:
                prev_non_trivial_type = str(bt)

        if first_curr_fn is None or first_curr_fn.get("note_label") is not None:
            continue

        curr_plain = str(first_curr_fn.get("plain_text") or "").strip()
        if not curr_plain or is_unnumbered_bibliographic_note(curr_plain, prev_non_trivial_type):
            continue

        last_prev_fn = prev_fns[-1]
        prev_plain = str(last_prev_fn.get("plain_text") or "").rstrip()
        first_alpha = next((ch for ch in curr_plain if ch.isalpha()), "")
        starts_mid_sentence = bool(first_alpha and first_alpha.islower())
        prev_left_open = bool(prev_plain and prev_plain[-1] not in ".!?\"'”’")

        if last_prev_fn.get("continues_to_next") or (prev_left_open and starts_mid_sentence):
            parent_ids.add(str(last_prev_fn["block_id"]))
            cont_ids.add(str(first_curr_fn["block_id"]))

    if not parent_ids and not cont_ids:
        return blocks

    out: list[dict[str, Any]] = []
    for blk in blocks:
        bid = str(blk.get("block_id") or "")
        in_parent = bid in parent_ids and not blk.get("continues_to_next")
        in_cont = bid in cont_ids and not blk.get("continues_from_prev")
        if in_parent or in_cont:
            updated = dict(blk)
            if in_parent:
                updated["continues_to_next"] = True
            if in_cont:
                updated["continues_from_prev"] = True
            out.append(updated)
        else:
            out.append(blk)
    return out


def prepare_post_correction_blocks(
    raw_blocks: list[dict[str, Any]],
    corrections: list[dict[str, Any]],
    *,
    run_dir: str | Path | None = None,
    continuation_decisions: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Canonical post-correction block pipeline shared by `build_book_ast`, `build_static_proofing_site`,
    and `intake_community_proposal` so `page_text_sha256` and dehyphenation never drift across tools.
    """
    from akshara.extraction.line_wraps import resolve_book_line_wraps
    from akshara.extraction.normalize import upgrade_colonial_table_blocks

    corrected, corr_report = apply_book_corrections(raw_blocks, corrections)
    normalized = _normalize_ir_block_orthography(corrected)
    upgraded = upgrade_colonial_table_blocks(normalized)

    witness_dir: Path | None = None
    prior_wrap_sites: list[dict[str, Any]] | None = None
    eff_cont = continuation_decisions
    if run_dir is not None:
        rdir = Path(run_dir)
        cand_witness = rdir / "evidence" / "witnesses"
        if cand_witness.is_dir():
            witness_dir = cand_witness
        cand_wraps = rdir / "ir" / "line_wraps.json"
        if cand_wraps.is_file():
            try:
                wrap_payload = json.loads(cand_wraps.read_text(encoding="utf-8"))
                prior_wrap_sites = list(wrap_payload.get("sites") or [])
            except Exception:
                prior_wrap_sites = None
        if eff_cont is None:
            cand_cont = rdir / "ir" / "continuation_decisions.json"
            if cand_cont.is_file():
                try:
                    eff_cont = json.loads(cand_cont.read_text(encoding="utf-8"))
                except Exception:
                    eff_cont = None

    resolved, _ = resolve_book_line_wraps(
        upgraded,
        witness_dir=witness_dir,
        prior_wrap_sites=prior_wrap_sites,
    )
    resolved = _propagate_footnote_continuations(resolved, eff_cont)
    return resolved, corr_report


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

_AUTOMATED_REVIEWER_RE = (
    "gemini",
    "qwen",
    "vlm",
    "witness",
    "surgical",
    "diplomatic-scan",
    "forensic-",
    "stage2",
    "archival-editor-audit",
    "bot:",
    "auto:",
    "script:",
    "p1:",
    "p2:",
)


def is_automated_reviewer(reviewer: str | None) -> bool:
    """Return True when a proof_ledger reviewer string belongs to an automated script/VLM pass."""
    handle = (reviewer or "").strip().lower()
    if not handle:
        return True
    return any(tok in handle for tok in _AUTOMATED_REVIEWER_RE)


def is_human_verified_record(rec: dict[str, Any]) -> bool:
    """Return True when a verified page sign-off was performed by a human (and not self-promoted P1==P2)."""
    if rec.get("status") != "verified":
        return False
    rev = str(rec.get("reviewer") or "").strip()
    p1_rev = str(rec.get("p1_reviewer") or "").strip()
    if is_automated_reviewer(rev):
        return False
    if p1_rev:
        if is_automated_reviewer(p1_rev):
            return False
        if p1_rev.casefold() == rev.casefold():
            return False
    return True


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
    allow_self_promote: bool = False,
    paths: RepoPaths | None = None,
) -> Path:
    repo = paths or RepoPaths.from_root()
    ledger = load_proof_ledger(book_id, paths=repo)
    page_only_blocks = [
        b for b in page_blocks if int(b.get("page_number", page_number)) == int(page_number)
    ]
    new_text_sha = compute_page_text_sha256(page_only_blocks)
    now_iso = datetime.now(timezone.utc).isoformat()
    pages_map = ledger.setdefault("pages", {})
    prev_rec = pages_map.get(str(page_number)) or {}
    eff_status = status
    if (
        eff_status == "verified"
        and prev_rec.get("status") == "p1_proofed"
        and prev_rec.get("source_page_sha256") == source_page_sha256
        and not allow_self_promote
        and str(prev_rec.get("reviewer") or "").strip().casefold() == reviewer.strip().casefold()
    ):
        # Two-person rule: P1 reviewer cannot self-promote their own P1 signoff to P2 verified
        eff_status = "p1_proofed"

    rec_obj: dict[str, Any] = {
        "page_number": int(page_number),
        "status": eff_status,
        "source_page_sha256": source_page_sha256,
        "page_text_sha256": new_text_sha,
        "reviewer": reviewer,
        "verified_at": now_iso,
    }
    if (
        eff_status == "verified"
        and prev_rec.get("status") == "p1_proofed"
        and prev_rec.get("source_page_sha256") == source_page_sha256
    ):
        rec_obj["p1_reviewer"] = prev_rec.get("reviewer")
        rec_obj["p1_verified_at"] = prev_rec.get("verified_at")
    elif prev_rec.get("p1_reviewer") and prev_rec.get("source_page_sha256") == source_page_sha256:
        rec_obj["p1_reviewer"] = prev_rec.get("p1_reviewer")
        rec_obj["p1_verified_at"] = prev_rec.get("p1_verified_at")

    pages_map[str(page_number)] = rec_obj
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
    from akshara.core.config import BookConfig

    repo = paths or RepoPaths.from_root()
    proposal = json.loads(Path(proposal_json_path).read_text(encoding="utf-8"))
    validate_data("correction_and_proof", proposal)
    if str(proposal.get("book_id") or "") != book_id:
        raise ValueError(f"Proposal book_id {proposal.get('book_id')!r} does not match target book_id {book_id!r}.")

    resolved_run_dir: Path | None = None
    if envelope is None:
        try:
            book = BookConfig.load(book_id, paths=repo)
            cand_run = str(proposal.get("run_id") or book.active_run_id or "").strip()
            if not cand_run:
                canon_parent = repo.runs_dir / book_id
                if canon_parent.is_dir():
                    canon_dirs = sorted(d.name for d in canon_parent.iterdir() if (d / "ir" / "blocks.json").is_file())
                    if canon_dirs:
                        cand_run = canon_dirs[-1]
            if cand_run:
                resolved_run_dir = repo.find_run_dir(book_id, cand_run)
                ir_path = resolved_run_dir / "ir" / "blocks.json"
                if ir_path.is_file():
                    envelope = json.loads(ir_path.read_text(encoding="utf-8"))
        except Exception:
            envelope = None
    elif envelope.get("run_id"):
        try:
            resolved_run_dir = repo.find_run_dir(book_id, str(envelope["run_id"]))
        except Exception:
            resolved_run_dir = None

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

    signoff_items: list[dict[str, Any]] = []
    seen_signoff_pages: set[int] = set()
    for raw_s in [*(proposal.get("page_signoffs") or []), *([proposal["page_signoff"]] if proposal.get("page_signoff") else [])]:
        if isinstance(raw_s, dict) and "page_number" in raw_s:
            pn = int(raw_s["page_number"])
            if pn not in seen_signoff_pages:
                seen_signoff_pages.add(pn)
                signoff_items.append(raw_s)

    verified_pages = 0
    p1_proofed_pages = 0
    if signoff_items and envelope is not None:
        updated_blocks, _ = prepare_post_correction_blocks(
            envelope.get("blocks", []),
            existing,
            run_dir=resolved_run_dir,
        )
        blocks_by_p: dict[int, list[dict[str, Any]]] = {}
        for b in updated_blocks:
            blocks_by_p.setdefault(int(b["page_number"]), []).append(b)
        pages_by_p = {int(p["page_number"]): p for p in envelope.get("pages", [])}

        for signoff in signoff_items:
            pnum = int(signoff["page_number"])
            p_rec = pages_by_p.get(pnum)
            if not p_rec:
                continue
            status = str(signoff.get("status") or "verified")
            if status not in {"p1_proofed", "verified", "needs_review"}:
                status = "verified"
            record_page_proof(
                book_id,
                page_number=pnum,
                source_page_sha256=p_rec["source_page_sha256"],
                page_blocks=blocks_by_p.get(pnum, []),
                reviewer=str(signoff.get("reviewer") or proposal.get("reviewer") or "community"),
                status=status,
                paths=repo,
            )
            if status == "p1_proofed":
                p1_proofed_pages += 1
            elif status == "verified":
                verified_pages += 1

    return {
        "book_id": book_id,
        "added_corrections": added_corrs,
        "p1_proofed_pages": p1_proofed_pages,
        "verified_pages": verified_pages,
    }

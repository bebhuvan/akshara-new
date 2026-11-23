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
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json
from akshara.core.hashes import sha256_text
from akshara.core.paths import RepoPaths
from akshara.core.schema import validate_data
from akshara.core.tags import _FUSED_ABBREV_CALLOUT_SUP_RE, parse_tagged_text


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
            if "replacement_continues_from_prev" in corr:
                target["continues_from_prev"] = bool(corr["replacement_continues_from_prev"])
            page_blocks[idx] = target
        elif op == "set_type":
            target["type"] = str(corr.get("replacement_type") or target["type"])
            if "replacement_note_label" in corr:
                target["note_label"] = corr["replacement_note_label"]
            if corr.get("replacement_bbox"):
                target["bbox"] = [int(v) for v in corr["replacement_bbox"]]
            if corr.get("replacement_orientation"):
                target["figure_orientation"] = str(corr["replacement_orientation"])
            if "replacement_continues_from_prev" in corr:
                target["continues_from_prev"] = bool(corr["replacement_continues_from_prev"])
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
                sub = dict(target)
                sub["block_id"] = f"{target['block_id']}-s{s_idx}"
                sub["type"] = str(spec.get("type") or target["type"])
                if "table_role" in spec:
                    sub["table_role"] = spec["table_role"]
                if isinstance(spec.get("cells"), list):
                    norm_cells = []
                    for cell in spec["cells"]:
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
                    sub["cells"] = norm_cells
                    joined = " | ".join(c["text"] for c in norm_cells)
                    st, sp_plain, sp_spans = parse_tagged_text(joined)
                else:
                    st, sp_plain, sp_spans = parse_tagged_text(str(spec.get("tagged_text") or spec.get("text") or ""))
                sub["tagged_text"] = st
                sub["plain_text"] = sp_plain
                sub["style_spans"] = [s.to_dict() for s in sp_spans]
                if "note_label" in spec:
                    sub["note_label"] = spec["note_label"]
                if spec.get("unlinked_note"):
                    sub["unlinked_note"] = True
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


_ADJ_SAME_TAG_RE = re.compile(r"</(i|b|sc)>\s*<\1>", re.IGNORECASE)
_NEEDS_TAG_PARSE_RE = re.compile(
    r"(?:<(?!/?(?:i|b|sc|sup|sub|unclear)>)[a-zA-Z/]|&(?:lt|gt|#0*60|#0*62|#x0*3c|#x0*3e);|"
    r"<sup\b[^>]*>\s*\d+\s*</sup\s*>\s*<sub\b|\d<sup\b[^>]*>\s*\d+\s*</sup\s*>\s*[/\u2044\u2215])",
    re.IGNORECASE,
)


def _needs_orthography_or_tag_refresh(tagged: str, plain: str) -> bool:
    from akshara.core.hashes import nfc_text

    return (
        nfc_text(tagged) != tagged
        or nfc_text(plain) != plain
        or bool("</" in tagged and _ADJ_SAME_TAG_RE.search(tagged))
        or bool("<sup" in tagged and _FUSED_ABBREV_CALLOUT_SUP_RE.search(tagged))
        or bool(("<" in tagged or "&" in tagged) and _NEEDS_TAG_PARSE_RE.search(tagged))
    )


def _normalize_ir_block_orthography(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ensure blocks loaded from older `ir/blocks.json` runs receive current `nfc_text`
    and `parse_tagged_text` normalization (presentation-ligature decomposition, VLM UTF-8
    percent-escape & HTML entity decoding, fraction/style pseudo-tag canonicalization,
    and adjacent same-style inline tag coalescing).
    """
    out: list[dict[str, Any]] = []
    for blk in blocks:
        tt = str(blk.get("tagged_text") or "")
        pt = str(blk.get("plain_text") or "")
        cells = blk.get("cells")
        needs_block_refresh = _needs_orthography_or_tag_refresh(tt, pt) or ("<" in tt and not blk.get("style_spans"))
        needs_cell_refresh = False
        if cells:
            for c in cells:
                raw_ct = str(c.get("tagged_text") if "tagged_text" in c else c.get("text") or "")
                raw_cp = str(c.get("plain_text") or "")
                if _needs_orthography_or_tag_refresh(raw_ct, raw_cp):
                    needs_cell_refresh = True
                    break
        if not needs_block_refresh and not needs_cell_refresh:
            out.append(blk)
            continue
        updated = dict(blk)
        if needs_cell_refresh and cells:
            new_cells = []
            for c in cells:
                raw_ct = str(c.get("tagged_text") if "tagged_text" in c else c.get("text") or "")
                raw_cp = str(c.get("plain_text") or "")
                if _needs_orthography_or_tag_refresh(raw_ct, raw_cp):
                    cnt, cnp, _ = parse_tagged_text(raw_ct)
                    nc = dict(c)
                    if "text" in nc or "tagged_text" not in nc:
                        nc["text"] = cnt
                    if "tagged_text" in nc:
                        nc["tagged_text"] = cnt
                    nc["plain_text"] = cnp
                    new_cells.append(nc)
                else:
                    new_cells.append(c)
            updated["cells"] = new_cells
            if not needs_block_refresh and blk.get("type") == "table_row":
                tt = " | ".join(
                    str(c.get("tagged_text") if "tagged_text" in c else c.get("text") or "") for c in new_cells
                )
                needs_block_refresh = True
        if needs_block_refresh:
            nt, np, nspans = parse_tagged_text(tt)
            updated["tagged_text"] = nt
            updated["plain_text"] = np
            updated["style_spans"] = [s.to_dict() for s in nspans]
        out.append(updated)
    return out


_NON_TEXT_TYPES = frozenset({"illustration", "caption", "running_header", "folio", "scanner_residue", "noise"})


def _footnotes_of_previous_text_page(by_page: dict[int, list[dict[str, Any]]], pnum: int) -> list[dict[str, Any]]:
    """Footnotes of the nearest earlier page that holds text, skipping blank leaves and plates (at most 4 back)."""
    from akshara.validation.apparatus_and_integrity import order_two_column_page_footnotes

    for back in range(1, 5):
        blocks = by_page.get(pnum - back) or []
        if any(b.get("type") not in _NON_TEXT_TYPES for b in blocks):
            return order_two_column_page_footnotes([b for b in blocks if b.get("type") == "footnote"])
    return []


def _propagate_footnote_continuations(
    blocks: list[dict[str, Any]],
    continuation_decisions: dict[str, Any] | None = None,
    *,
    locked_pages: set[int] | None = None,
) -> list[dict[str, Any]]:
    """Propagate cross-page `continues_to_next` / `continues_from_prev` flags onto footnote blocks
    from Stage 4 `continuation_decisions` and deterministic mid-sentence continuation syntax,
    ensuring validator parity matches `BookAST` global footnote stitching.
    """
    from akshara.validation.apparatus_and_integrity import (
        is_unnumbered_bibliographic_note,
        order_two_column_page_footnotes,
    )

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
        prev_fns = _footnotes_of_previous_text_page(by_page, pnum)
        if not prev_fns:
            continue

        curr_blocks = by_page[pnum]
        ordered_curr_fns = order_two_column_page_footnotes([b for b in curr_blocks if b.get("type") == "footnote"])
        first_curr_fn: dict[str, Any] | None = ordered_curr_fns[0] if ordered_curr_fns else None
        prev_non_trivial_type: str | None = None
        for b in curr_blocks:
            bt = b.get("type")
            if first_curr_fn is not None and b is first_curr_fn:
                break
            if bt == "footnote":
                break
            if bt not in {"running_header", "folio", "scanner_residue", "noise"}:
                prev_non_trivial_type = str(bt)

        if first_curr_fn is None or first_curr_fn.get("note_label") is not None:
            continue

        curr_plain = str(first_curr_fn.get("plain_text") or "").strip()
        if not curr_plain or is_unnumbered_bibliographic_note(curr_plain, prev_non_trivial_type):
            continue

        # Every new note is printed with its number, so an unnumbered note heading a page's notes is the rest of
        # the previous text page's last note ("(Īlichpur, …", "January, 1191, …"), even when it starts with a capital
        # or the previous part ended at a full stop. Unnumbered bibliographic notes are excluded above.
        last_prev_fn = prev_fns[-1]
        parent_ids.add(str(last_prev_fn["block_id"]))
        cont_ids.add(str(first_curr_fn["block_id"]))

    if not parent_ids and not cont_ids:
        return blocks

    out: list[dict[str, Any]] = []
    for blk in blocks:
        if locked_pages and int(blk.get("page_number") or 0) in locked_pages:
            out.append(blk)
            continue
        bid = str(blk.get("block_id") or "")
        in_parent = bid in parent_ids and not blk.get("continues_to_next")
        # A note with its own printed number starts a new note; it never continues another (Smith p. 54).
        in_cont = bid in cont_ids and not blk.get("continues_from_prev") and blk.get("note_label") is None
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
    book_id: str | None = None,
    pages: list[dict[str, Any]] | None = None,
    paths: RepoPaths | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Canonical post-correction block pipeline shared by `build_book_ast`, `export_proofing_shards`,
    `build_static_proofing_site`, and `intake_community_proposal` so `page_text_sha256` and dehyphenation
    never drift across tools, and `human_pages/pNNNN.json` overrides model text when scan hashes match (#9).
    """
    from akshara.extraction.line_wraps import resolve_book_line_wraps
    from akshara.extraction.normalize import upgrade_colonial_table_blocks
    from akshara.proofing.human_pages import load_human_pages

    active_human: dict[int, dict[str, Any]] = {}
    stale_human: list[int] = []
    if book_id:
        human_map = load_human_pages(book_id, paths=paths)
        if human_map:
            scan_by_p = (
                {int(p["page_number"]): str(p.get("source_page_sha256") or "") for p in pages}
                if pages is not None
                else None
            )
            for pnum, hrec in human_map.items():
                if scan_by_p is None or scan_by_p.get(pnum) == hrec["source_page_sha256"]:
                    active_human[pnum] = hrec
                else:
                    stale_human.append(pnum)

    eff_raw = [b for b in raw_blocks if int(b["page_number"]) not in active_human] if active_human else raw_blocks
    eff_corrs = [c for c in corrections if int(c["page_number"]) not in active_human] if active_human else corrections

    corrected, corr_report = apply_book_corrections(eff_raw, eff_corrs)
    if active_human or stale_human:
        corr_report = {
            **corr_report,
            "human_pages_applied": sorted(active_human),
            "stale_human_pages": sorted(stale_human),
        }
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
    if active_human:
        merged_by_p: dict[int, list[dict[str, Any]]] = {}
        for b in resolved:
            merged_by_p.setdefault(int(b["page_number"]), []).append(b)
        for pnum, hrec in active_human.items():
            merged_by_p[pnum] = [dict(b) for b in hrec["blocks"]]
        resolved = [b for p in sorted(merged_by_p) for b in merged_by_p[p]]
    resolved = _propagate_footnote_continuations(resolved, eff_cont, locked_pages=set(active_human) or None)
    return resolved, corr_report


def _locate_target_block_index(page_blocks: list[dict[str, Any]], corr: dict[str, Any]) -> int | None:
    from akshara.core.hashes import nfc_text

    hint_id = corr.get("block_id_hint")
    anchor = nfc_text((corr.get("anchor_text") or "").strip())

    # 1. If block_id_hint matches AND anchor_text is either absent or reasonably similar, use exact block_id
    if hint_id:
        for idx, blk in enumerate(page_blocks):
            if blk["block_id"] == hint_id:
                if not anchor:
                    return idx
                blk_plain = nfc_text(str(blk.get("plain_text") or ""))
                sim = difflib.SequenceMatcher(None, anchor, blk_plain).ratio()
                if anchor in blk_plain or sim >= 0.55:
                    return idx

    # 2. Fallback: unambiguous (>= 12 char) substring or fuzzy anchor match across blocks on the same page.
    # A short anchor identifies nothing once the hinted block is gone: "3" re-anchored a drop_residue onto
    # a paragraph containing "130" and deleted it (famines-and-land-assessments p. 25).
    if len(anchor) >= 12:
        substr_hits = [
            idx for idx, blk in enumerate(page_blocks) if anchor in nfc_text(str(blk.get("plain_text") or ""))
        ]
        if len(substr_hits) == 1:
            return substr_hits[0]
        if len(substr_hits) > 1:
            return None
        scored = sorted(
            (
                (difflib.SequenceMatcher(None, anchor, nfc_text(str(blk.get("plain_text") or ""))).ratio(), idx)
                for idx, blk in enumerate(page_blocks)
            ),
            reverse=True,
        )
        if scored and scored[0][0] >= 0.65:
            if len(scored) == 1 or (scored[0][0] - scored[1][0]) >= 0.05:
                return scored[0][1]
    return None


# --- Page-Scoped Proof Ledger (`human` | `machine_reread` | `legacy_unevidenced`) ---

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


def load_proof_ledger(book_id: str, *, paths: RepoPaths | None = None) -> dict[str, Any]:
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
        evidence = {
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
    proposal_bytes = Path(proposal_json_path).read_bytes()
    proposal = json.loads(proposal_bytes.decode("utf-8"))
    validate_data("correction_and_proof", proposal)
    if proposal.get("generated_by") and (proposal.get("page_signoffs") or proposal.get("page_signoff")):
        raise ValueError(
            f"Proposal {proposal_json_path} was generated by {proposal['generated_by']!r}; "
            "automated proposals may carry corrections but never page sign-offs."
        )
    attestation = {
        "channel": "community_proposal",
        "proposal_sha256": hashlib.sha256(proposal_bytes).hexdigest(),
        "proposal_file": Path(proposal_json_path).name,
    }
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
    for raw_s in [
        *(proposal.get("page_signoffs") or []),
        *([proposal["page_signoff"]] if proposal.get("page_signoff") else []),
    ]:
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
            book_id=book_id,
            pages=envelope.get("pages", []),
            paths=repo,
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
                reviewer=str(signoff.get("reviewer") or proposal.get("reviewer") or ""),
                status=status,
                attestation=attestation,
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

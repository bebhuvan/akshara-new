"""Book-scoped, anchor-matched corrections (the proof ledger lives in `proofing/ledger.py`).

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
import statistics
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json
from akshara.core.paths import RepoPaths
from akshara.core.schema import validate_data
from akshara.core.tags import _FUSED_ABBREV_CALLOUT_SUP_RE, parse_tagged_text
from akshara.ir.apparatus_order import is_unnumbered_bibliographic_note, order_two_column_page_footnotes
from akshara.ir.block_upgrades import upgrade_colonial_table_blocks
from akshara.ir.ledger_hashes import compute_page_text_sha256 as compute_page_text_sha256
from akshara.ir.line_wraps import resolve_book_line_wraps
from akshara.proofing.ledger import record_page_proof
from akshara.source.witness_io import load_witness_counts_from_dir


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
            if target.get("cells"):
                if target.get("type") == "table_row":
                    raise ValueError(
                        f"Correction {corr['correction_id']} uses op='set_text' on cells[]-bearing "
                        f"table_row {target['block_id']}; use op='set_cells' so published cells stay in sync."
                    )
                target.pop("cells", None)
            if "replacement_note_label" in corr:
                target["note_label"] = corr["replacement_note_label"]
            if corr.get("replacement_bbox"):
                target["bbox"] = [int(v) for v in corr["replacement_bbox"]]
                target["figure_bbox_is_override"] = True
            if corr.get("replacement_orientation"):
                target["figure_orientation"] = str(corr["replacement_orientation"])
                target["figure_orientation_is_override"] = True
            if "replacement_continues_from_prev" in corr:
                target["continues_from_prev"] = bool(corr["replacement_continues_from_prev"])
            if corr.get("replacement_keeps_lines"):
                target["keeps_lines"] = True
            page_blocks[idx] = target
        elif op == "set_type":
            target["type"] = str(corr.get("replacement_type") or target["type"])
            if "replacement_note_label" in corr:
                target["note_label"] = corr["replacement_note_label"]
            if corr.get("replacement_bbox"):
                target["bbox"] = [int(v) for v in corr["replacement_bbox"]]
                target["figure_bbox_is_override"] = True
            if corr.get("replacement_orientation"):
                target["figure_orientation"] = str(corr["replacement_orientation"])
                target["figure_orientation_is_override"] = True
            if "replacement_continues_from_prev" in corr:
                target["continues_from_prev"] = bool(corr["replacement_continues_from_prev"])
            if corr.get("replacement_join_hyphen"):
                target["join_hyphen_override"] = f"confirmed_{corr['replacement_join_hyphen']}"
            if corr.get("replacement_keeps_lines"):
                target["keeps_lines"] = True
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
# Retyping a block as one of these removes its text from the book.
_PAGE_FURNITURE_TYPES = frozenset({"running_header", "folio", "scanner_residue", "noise"})


def _footnotes_of_previous_text_page(by_page: dict[int, list[dict[str, Any]]], pnum: int) -> list[dict[str, Any]]:
    """Footnotes of the nearest earlier page that holds text, skipping blank leaves and plates (at most 4 back)."""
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


_TRANSPOSED_UPRIGHT_TEXT_TYPES = frozenset(
    {
        "body",
        "footnote",
        "heading",
        "table_row",
        "index_entry",
        "toc_entry",
        "list_item",
        "blockquote",
        "imprint",
        "caption",
        "margin_note",
    }
)


def repair_transposed_upright_page_bboxes(
    blocks: list[dict[str, Any]],
    pages: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Compile-time repair for upright pages whose reader emitted Gemini-native `[y0, x0, y1, x1]` bboxes (`B8`).

    Never mutates canonical run files on disk, skips sideways pages (`rotated_cw_90` / `rotated_ccw_90`),
    skips explicit `figure_bbox_is_override` boxes, and leaves already-horizontal prefix blocks intact.
    """
    if not pages or not blocks:
        return blocks
    orient_by_page = {int(p.get("page_number") or 0): str(p.get("page_orientation") or "upright") for p in pages}
    ratios_by_page: dict[int, list[float]] = {}
    for blk in blocks:
        if blk.get("type") not in _TRANSPOSED_UPRIGHT_TEXT_TYPES:
            continue
        bb = blk.get("bbox")
        if not isinstance(bb, list) or len(bb) != 4 or bb == [0, 0, 1000, 1000]:
            continue
        if len(str(blk.get("plain_text") or "")) < 8:
            continue
        x0, y0, x1, y1 = (float(v) for v in bb)
        ratios_by_page.setdefault(int(blk.get("page_number") or 0), []).append((y1 - y0) / max(1e-6, x1 - x0))

    transposed_pages = {
        pnum
        for pnum, ratios in ratios_by_page.items()
        if orient_by_page.get(pnum) == "upright" and len(ratios) >= 4 and statistics.median(ratios) > 2.5
    }
    if not transposed_pages:
        return blocks

    repaired: list[dict[str, Any]] = []
    for blk in blocks:
        pnum = int(blk.get("page_number") or 0)
        bb = blk.get("bbox")
        if (
            pnum not in transposed_pages
            or blk.get("figure_bbox_is_override")
            or not isinstance(bb, list)
            or len(bb) != 4
            or bb == [0, 0, 1000, 1000]
        ):
            repaired.append(blk)
            continue
        b0, b1, b2, b3 = (int(v) for v in bb)
        dx, dy = abs(b2 - b0), abs(b3 - b1)
        is_already_horiz = (blk.get("type") in {"folio", "running_header"} and dx > dy and max(b1, b3) <= 120) or (
            dx > dy * 1.6
        )
        if is_already_horiz:
            repaired.append(blk)
            continue
        repaired.append({**blk, "bbox": [min(b1, b3), min(b0, b2), max(b1, b3), max(b0, b2)]})
    return repaired


_HYPHEN_SHIELD = "\ue000"
_HYPHEN_TOKEN_RE = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)+", re.UNICODE)
_WORD_TOKEN_RE = re.compile(r"[^\W\d_]+", re.UNICODE)
_INLINE_TAG_GAP = r"(?:</?(?:i|b|sc|sup|sub|unclear)>)*"


def _shield_set_text_wrap_overrides(
    raw_blocks: list[dict[str, Any]],
    upgraded_blocks: list[dict[str, Any]],
    corr_report: dict[str, Any],
    prior_wrap_sites: list[dict[str, Any]] | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]] | None, bool]:
    """Protect hyphenation/join edits introduced by `set_text` corrections from being undone by
    `resolve_book_line_wraps` (witness inline-hyphen re-gluing or `prior_wrap_sites` re-splitting),
    while still allowing line-wrap resolution on untouched words in the same block.
    """
    from collections import Counter

    set_text_bids = {
        str(d["matched_block_id"])
        for d in (corr_report.get("details") or [])
        if d.get("op") == "set_text" and d.get("status") == "applied" and d.get("matched_block_id")
    }
    if not set_text_bids:
        return upgraded_blocks, prior_wrap_sites, False

    raw_plain_by_id = {
        str(b.get("block_id") or ""): str(b.get("plain_text") or "") for b in raw_blocks if b.get("block_id")
    }
    added_hyps_cf_by_bid: dict[str, set[str]] = {}
    added_words_cf_by_bid: dict[str, set[str]] = {}
    shielded_any = False
    out_blocks: list[dict[str, Any]] = []

    for blk in upgraded_blocks:
        bid = str(blk.get("block_id") or "")
        if bid not in set_text_bids or bid not in raw_plain_by_id:
            out_blocks.append(blk)
            continue
        raw_plain = raw_plain_by_id[bid]
        corr_plain = str(blk.get("plain_text") or "")
        raw_hyps = Counter(_HYPHEN_TOKEN_RE.findall(raw_plain))
        corr_hyps = Counter(_HYPHEN_TOKEN_RE.findall(corr_plain))
        added_hyps = [tok for tok, cnt in corr_hyps.items() if cnt > raw_hyps[tok]]

        raw_words = Counter(w.casefold() for w in _WORD_TOKEN_RE.findall(raw_plain))
        corr_words = Counter(w.casefold() for w in _WORD_TOKEN_RE.findall(corr_plain))
        added_words_cf = {w for w, cnt in corr_words.items() if cnt > raw_words[w]}
        if added_words_cf:
            added_words_cf_by_bid[bid] = added_words_cf

        if not added_hyps:
            out_blocks.append(blk)
            continue

        added_hyps_cf_by_bid[bid] = {tok.casefold() for tok in added_hyps}
        new_tagged = str(blk.get("tagged_text") or "")
        new_plain = corr_plain
        for tok in sorted(added_hyps, key=len, reverse=True):
            parts = tok.split("-")
            tagged_pat = re.compile(
                rf"(?<![^\W\d_]){(f'{_INLINE_TAG_GAP}-{_INLINE_TAG_GAP}').join(re.escape(p) for p in parts)}(?![^\W\d_])"
            )
            new_tagged = tagged_pat.sub(lambda m: m.group(0).replace("-", _HYPHEN_SHIELD), new_tagged)
            plain_pat = re.compile(rf"(?<![^\W\d_]){re.escape(tok)}(?![^\W\d_])")
            new_plain = plain_pat.sub(tok.replace("-", _HYPHEN_SHIELD), new_plain)
        if _HYPHEN_SHIELD in new_tagged:
            shielded_any = True
            copied = dict(blk)
            copied["tagged_text"] = new_tagged
            copied["plain_text"] = new_plain
            out_blocks.append(copied)
        else:
            out_blocks.append(blk)

    filtered_sites = prior_wrap_sites
    if prior_wrap_sites and (added_hyps_cf_by_bid or added_words_cf_by_bid):
        filtered_sites = []
        for site in prior_wrap_sites:
            s_bid = str(site.get("block_id") or "")
            if s_bid in set_text_bids:
                l_cf = str(site.get("left") or "").strip().casefold()
                r_cf = str(site.get("right") or "").strip().casefold()
                if f"{l_cf}-{r_cf}" in added_hyps_cf_by_bid.get(
                    s_bid, set()
                ) or f"{l_cf}{r_cf}" in added_words_cf_by_bid.get(s_bid, set()):
                    continue
            filtered_sites.append(site)

    return out_blocks, filtered_sites, shielded_any


def _unshield_set_text_wrap_overrides(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for blk in blocks:
        tt = str(blk.get("tagged_text") or "")
        pt = str(blk.get("plain_text") or "")
        if _HYPHEN_SHIELD not in tt and _HYPHEN_SHIELD not in pt:
            out.append(blk)
            continue
        restored_tagged = tt.replace(_HYPHEN_SHIELD, "-")
        ct, cp, spans = parse_tagged_text(restored_tagged)
        copied = dict(blk)
        copied["tagged_text"] = ct
        copied["plain_text"] = cp
        copied["style_spans"] = [s.to_dict() for s in spans]
        out.append(copied)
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
    corrected = repair_transposed_upright_page_bboxes(corrected, pages)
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

    shielded_upgraded, filtered_prior_sites, shielded_any = _shield_set_text_wrap_overrides(
        eff_raw, upgraded, corr_report, prior_wrap_sites
    )
    set_text_bids = {
        str(d["matched_block_id"])
        for d in (corr_report.get("details") or [])
        if d.get("op") == "set_text" and d.get("status") == "applied" and d.get("matched_block_id")
    }
    ocr_witness = load_witness_counts_from_dir(witness_dir) if witness_dir is not None else None
    resolved, _ = resolve_book_line_wraps(
        shielded_upgraded,
        ocr_witness_counts=ocr_witness,
        prior_wrap_sites=filtered_prior_sites,
        locked_text_block_ids=set_text_bids or None,
    )
    if shielded_any:
        resolved = _unshield_set_text_wrap_overrides(resolved)
    if active_human:
        merged_by_p: dict[int, list[dict[str, Any]]] = {}
        for b in resolved:
            merged_by_p.setdefault(int(b["page_number"]), []).append(b)
        for pnum, hrec in active_human.items():
            merged_by_p[pnum] = [dict(b) for b in hrec["blocks"]]
        resolved = [b for p in sorted(merged_by_p) for b in merged_by_p[p]]
    resolved = _propagate_footnote_continuations(resolved, eff_cont, locked_pages=set(active_human) or None)
    return resolved, corr_report


def _destructive_anchor_covers_block(anchor: str, blk_plain: str) -> bool:
    """Enforce AGENTS.md §B5: destructive ops may only remove text their anchor quotes.

    Requires whitespace-normalized containment of the entire block inside `anchor_text`
    (allowing an empty anchor only when the block contains zero word characters).
    """
    anc_norm = " ".join(anchor.split())
    blk_norm = " ".join(blk_plain.split())
    if not blk_norm:
        return True
    if not anc_norm:
        return not bool(re.search(r"\w", blk_norm))
    return blk_norm in anc_norm


def _locate_target_block_index(page_blocks: list[dict[str, Any]], corr: dict[str, Any]) -> int | None:
    from akshara.core.hashes import nfc_text

    hint_id = corr.get("block_id_hint")
    anchor = nfc_text((corr.get("anchor_text") or "").strip())

    # 1. If block_id_hint matches AND anchor_text is either absent or reasonably similar, use exact block_id.
    # Block ids are positional, so after re-extraction the same id can name a different block. A short anchor
    # must therefore be the block's opening words, and any destructive op (`drop_residue` or retyping to page
    # furniture) must quote the block's full text (`AGENTS.md` §B5) rather than matching a larger block.
    destructive = corr.get("op") == "drop_residue" or (
        corr.get("op") == "set_type" and corr.get("replacement_type") in _PAGE_FURNITURE_TYPES
    )
    if hint_id:
        for idx, blk in enumerate(page_blocks):
            if blk["block_id"] == hint_id:
                blk_plain = nfc_text(str(blk.get("plain_text") or ""))
                if destructive:
                    if _destructive_anchor_covers_block(anchor, blk_plain):
                        return idx
                    continue
                if not anchor:
                    return idx
                sim = difflib.SequenceMatcher(None, anchor, blk_plain).ratio()
                if len(anchor) >= 12:
                    matches = anchor in blk_plain or sim >= 0.55
                else:
                    matches = sim >= 0.55 or blk_plain.lstrip().startswith(anchor)
                if matches:
                    return idx

    # 2. Fallback: unambiguous (>= 12 char) substring or fuzzy anchor match across blocks on the same page.
    # A short anchor identifies nothing once the hinted block is gone: "3" re-anchored a drop_residue onto
    # a paragraph containing "130" and deleted it (famines-and-land-assessments p. 25).
    if len(anchor) >= 12:
        substr_hits = [
            idx
            for idx, blk in enumerate(page_blocks)
            if anchor in nfc_text(str(blk.get("plain_text") or ""))
            and (
                not destructive or _destructive_anchor_covers_block(anchor, nfc_text(str(blk.get("plain_text") or "")))
            )
        ]
        if len(substr_hits) == 1:
            return substr_hits[0]
        if len(substr_hits) > 1:
            return None
        scored = sorted(
            (
                (difflib.SequenceMatcher(None, anchor, nfc_text(str(blk.get("plain_text") or ""))).ratio(), idx)
                for idx, blk in enumerate(page_blocks)
                if not destructive
                or _destructive_anchor_covers_block(anchor, nfc_text(str(blk.get("plain_text") or "")))
            ),
            reverse=True,
        )
        if scored and scored[0][0] >= 0.65:
            if len(scored) == 1 or (scored[0][0] - scored[1][0]) >= 0.05:
                return scored[0][1]
    return None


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

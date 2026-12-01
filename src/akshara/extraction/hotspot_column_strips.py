"""Table column-strip hotspot collection and 450-DPI strip diff matching.

Extracted from `hotspot_verifier.py` under the `D52` size ratchet.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from akshara.core.tags import parse_tagged_text
from akshara.extraction.normalize import (
    upgrade_colonial_table_blocks,
    upright_table_bboxes_for_page,
)
from akshara.validation.tables import group_table_blocks, validate_tables

_COL_MISMATCH_MSG_RE = re.compile(r"^Column (\d+) states total\b")
_COMPOUND_MISMATCH_MSG_RE = re.compile(r"^Compound \S+ columns (\d+)\.\.(\d+) state a total\b")
_ROW_TOTAL_OR_SUBTOTAL_RE = re.compile(r"^\s*(?:grand\s+|general\s+|sub-?)?totals?\b", re.IGNORECASE)


def _compute_row_logical_cell_map(rows: list[dict[str, Any]]) -> dict[str, dict[int, int]]:
    """Map `block_id -> {logical_col_idx: physical_cell_idx}` for non-spanning (`colspan==1`) cells."""
    out: dict[str, dict[int, int]] = {}
    active_rowspans: dict[int, int] = {}
    for row in rows:
        bid = str(row.get("block_id") or "")
        mapping: dict[int, int] = {}
        new_rowspans: dict[int, int] = {}
        col_i = 0
        for cell_idx, cell in enumerate(row.get("cells") or []):
            while active_rowspans.get(col_i, 0) > 0:
                col_i += 1
            cs = max(1, int(cell.get("colspan") or 1))
            rs = max(1, int(cell.get("rowspan") or 1))
            if cs == 1 and rs == 1:
                mapping[col_i] = cell_idx
            if rs > 1:
                for span_c in range(col_i, col_i + cs):
                    new_rowspans[span_c] = max(new_rowspans.get(span_c, 0), rs - 1)
            col_i += cs
        decayed: dict[int, int] = {}
        for c_k, rem in active_rowspans.items():
            if rem > 1:
                decayed[c_k] = rem - 1
        decayed.update(new_rowspans)
        active_rowspans = decayed
        if bid:
            out[bid] = mapping
    return out


def _detect_two_col_stub(data_rows: list[dict[str, Any]], col_count: int) -> int:
    if col_count < 4 or not data_rows:
        return 1
    c0_vals = [
        str(r["cells"][0].get("plain_text") or r["cells"][0].get("text") or "").strip()
        for r in data_rows
        if len(r.get("cells") or []) >= 2
    ]
    c1_vals = [
        str(r["cells"][1].get("plain_text") or r["cells"][1].get("text") or "").strip()
        for r in data_rows
        if len(r.get("cells") or []) >= 2
    ]
    if not c0_vals:
        return 1
    empty_c0 = sum(1 for v in c0_vals if not v)
    num_c0 = sum(1 for v in c0_vals if v.rstrip(".").isdigit())
    alpha_c1 = sum(1 for v in c1_vals if any(ch.isalpha() for ch in v))
    if alpha_c1 >= max(1, int(len(c1_vals) * 0.5)) and (
        empty_c0 >= int(len(c0_vals) * 0.4) or num_c0 >= int(len(c0_vals) * 0.7)
    ):
        return 2
    return 1


def _is_total_or_subtotal_row(blk: dict[str, Any]) -> bool:
    role = str(blk.get("table_role") or "")
    if role in {"header", "subheader"}:
        return False
    if role in {"total", "subtotal"}:
        return True
    first = ""
    for c in blk.get("cells") or []:
        t = str(c.get("plain_text") or c.get("text") or "").strip()
        if t:
            first = t
            break
    return bool(_ROW_TOTAL_OR_SUBTOTAL_RE.match(first))


def collect_table_column_strip_targets(
    blocks: list[dict[str, Any]],
    *,
    page_orientations: dict[int, str] | None = None,
) -> list[dict[str, Any]]:
    """Identify flagged `table_arithmetic` columns with 450-DPI stub+column crop bounds (excluding Total rows)."""
    table_items = validate_tables(blocks)
    if not table_items:
        return []
    groups = group_table_blocks(upgrade_colonial_table_blocks(blocks))
    group_by_bid: dict[str, list[dict[str, Any]]] = {
        str(b["block_id"]): g for g in groups for b in g if b.get("block_id")
    }
    targets: list[dict[str, Any]] = []
    seen: set[tuple[int, str, int]] = set()
    for it in table_items:
        if it.category != "table_total_mismatch" or it.validator != "table_arithmetic" or not it.block_id:
            continue
        msg = str(it.message or "")
        col_indices: list[int] = []
        m_single = _COL_MISMATCH_MSG_RE.match(msg)
        if m_single:
            col_indices = [int(m_single.group(1)) - 1]
        else:
            m_comp = _COMPOUND_MISMATCH_MSG_RE.match(msg)
            if not m_comp:
                continue
            c_start = int(m_comp.group(1)) - 1
            c_end = int(m_comp.group(2)) - 1
            if c_end - c_start + 1 >= 4:
                col_indices = [c_start + 1, max(c_start + 1, c_end - 1)]
            else:
                col_indices = [(c_start + c_end) // 2]

        totals_bid = str(it.block_id)
        pnum = int(it.page_number)
        grp = group_by_bid.get(totals_bid)
        if not grp:
            continue
        page_rows = [
            b
            for b in grp
            if int(b.get("page_number") or 0) == pnum and (b.get("bbox") or [0, 0, 1000, 1000]) != [0, 0, 1000, 1000]
        ]
        tot_pos = next((idx for idx, b in enumerate(page_rows) if str(b.get("block_id")) == totals_bid), None)
        if tot_pos is None or tot_pos == 0:
            continue
        # Scope subtable to rows strictly between the immediately preceding `total` block on this page and `totals_blk`
        prev_tot_pos = max(
            (i for i in range(tot_pos) if str(page_rows[i].get("table_role") or "") == "total"),
            default=-1,
        )
        sub_rows = page_rows[prev_tot_pos + 1 : tot_pos + 1]
        if prev_tot_pos >= 0 and not any(r.get("table_role") in {"header", "subheader"} for r in sub_rows):
            shared_headers = [r for r in page_rows[:prev_tot_pos] if r.get("table_role") in {"header", "subheader"}]
        else:
            shared_headers = []

        p_orient = (page_orientations or {}).get(pnum, "upright")
        upright_bbs = upright_table_bboxes_for_page(sub_rows, p_orient, totals_block_id=totals_bid)
        bbox_by_bid = {str(r.get("block_id")): bb for r, bb in zip(sub_rows, upright_bbs, strict=False)}
        totals_bb = bbox_by_bid[totals_bid]
        non_totals = [r for r in sub_rows[:-1] if r.get("table_role") != "total"]
        if not non_totals:
            continue

        all_sub_bbs = list(bbox_by_bid.values())
        if shared_headers:
            hdr_bbs = upright_table_bboxes_for_page(shared_headers, p_orient)
            for r, bb in zip(shared_headers, hdr_bbs, strict=False):
                bbox_by_bid[str(r.get("block_id"))] = bb
            all_sub_bbs.extend(hdr_bbs)

        tbbox = [
            min(int(bb[0]) for bb in all_sub_bbs),
            min(int(bb[1]) for bb in all_sub_bbs),
            max(int(bb[2]) for bb in all_sub_bbs),
            max(int(bb[3]) for bb in all_sub_bbs),
        ]
        tot_y0 = int(totals_bb[1])
        non_tot_bbs = [bbox_by_bid[str(r.get("block_id"))] for r in non_totals]
        non_tot_y0 = min(int(bb[1]) for bb in non_tot_bbs)
        non_tot_y1 = max(int(bb[3]) for bb in non_tot_bbs)
        y_top = max(0, non_tot_y0 - 6)
        y_end_no_tot = min(non_tot_y1, max(non_tot_y0 + 4, tot_y0 - 2))

        mask_y_spans = sorted(
            (
                max(y_top, int(bbox_by_bid[str(r["block_id"])][1])),
                min(y_end_no_tot, int(bbox_by_bid[str(r["block_id"])][3])),
            )
            for r in non_totals
            if _is_total_or_subtotal_row(r)
        )
        mask_y_spans = [(y0, y1) for y0, y1 in mask_y_spans if y1 > y0]

        data_rows = [
            r
            for r in non_totals
            if r.get("table_role") not in {"header", "subheader", "subtotal", "total"}
            and not _is_total_or_subtotal_row(r)
        ]
        width_samples = [
            sum(max(1, int(c.get("colspan") or 1)) for c in (r.get("cells") or []))
            for r in [*data_rows, sub_rows[-1]]
            if r.get("cells")
        ]
        col_count = Counter(width_samples).most_common(1)[0][0] if width_samples else 2
        stub_cols = _detect_two_col_stub(data_rows, col_count)
        cell_map_by_bid = _compute_row_logical_cell_map(sub_rows)

        for col_idx in col_indices:
            if col_idx < 0 or col_idx >= col_count or (pnum, totals_bid, col_idx) in seen:
                continue
            seen.add((pnum, totals_bid, col_idx))
            targets.append(
                {
                    "page_number": pnum,
                    "totals_block_id": totals_bid,
                    "col_idx": col_idx,
                    "col_count": col_count,
                    "stub_cols": stub_cols,
                    "table_bbox": tbbox,
                    "y_range_no_total": [y_top, y_end_no_tot],
                    "mask_y_spans_norm": mask_y_spans,
                    "data_rows": data_rows,
                    "cell_map_by_bid": cell_map_by_bid,
                    "message": it.message,
                }
            )
    return targets


def _norm_stub_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").casefold()).strip()


def _cell_norm_key(cell: dict[str, Any]) -> str:
    return _norm_stub_key(str(cell.get("plain_text") or cell.get("text") or ""))


def _match_column_strip_corrections(
    target: dict[str, Any],
    z_blocks: list[dict[str, Any]],
    window_cols: list[int],
) -> list[tuple[dict[str, Any], list[dict[str, Any]], list[str]]]:
    """Detect 1-col horizontal shifts or cell digit/fraction misreads (1..3 rows) from 450-DPI strip blocks."""
    win_indices = [c - 1 for c in window_cols]
    orig_data_rows = [r for r in (target.get("data_rows") or []) if r.get("cells")]
    stub_cols = int(target.get("stub_cols") or 1)
    cell_map_by_bid = target.get("cell_map_by_bid") or {}

    z_data_rows = [
        zb
        for zb in z_blocks
        if zb.get("type") == "table_row"
        and zb.get("table_role") not in {"header", "subheader", "total", "subtotal"}
        and len(zb.get("cells") or []) >= 1 + len(win_indices)
    ]

    def _row_matches_stub(orig_row: dict[str, Any], z_stubs: list[dict[str, Any]]) -> bool:
        oc = orig_row.get("cells") or []
        o0 = _cell_norm_key(oc[0]) if oc else ""
        o1 = _cell_norm_key(oc[1]) if len(oc) > 1 else ""
        z0 = _cell_norm_key(z_stubs[0]) if z_stubs else ""
        z1 = _cell_norm_key(z_stubs[1]) if len(z_stubs) > 1 else ""
        if len(z_stubs) >= 2:
            if z1 and o1:
                return z1 == o1 and (not z0 or not o0 or z0 == o0)
            return bool(z0 and o0 and z0 == o0)
        if not z0:
            return False
        if z0 == o0:
            return True
        if (not o0 or stub_cols >= 2) and z0 == o1:
            return True
        return bool(stub_cols >= 2 and o0 and o1 and z0 == f"{o0} {o1}".strip())

    diffs: list[tuple[dict[str, Any], list[dict[str, Any]], list[str]]] = []
    cursor = 0
    positional_fallback_ok = len(z_data_rows) == len(orig_data_rows)
    for z_idx, zb in enumerate(z_data_rows):
        z_cells = zb.get("cells") or []
        z_stub_len = min(max(1, stub_cols), len(z_cells) - len(win_indices))
        z_stubs = z_cells[:z_stub_len]
        z_win = [str(c.get("text") or "").strip() for c in z_cells[z_stub_len : z_stub_len + len(win_indices)]]
        if len(z_win) != len(win_indices):
            continue

        matched_idx: int | None = None
        for j in range(cursor, len(orig_data_rows)):
            if _row_matches_stub(orig_data_rows[j], z_stubs):
                matched_idx = j
                break
        if matched_idx is None and positional_fallback_ok:
            oc = orig_data_rows[z_idx].get("cells") or []
            if z_idx >= cursor and not any(_cell_norm_key(c) for c in z_stubs) and not _cell_norm_key(oc[0]):
                matched_idx = z_idx
        if matched_idx is None:
            continue

        orig_row = orig_data_rows[matched_idx]
        cursor = matched_idx + 1
        bid = str(orig_row.get("block_id") or "")
        rmap = cell_map_by_bid.get(bid)
        if rmap is None:
            rmap = _compute_row_logical_cell_map([orig_row]).get(bid, {i: i for i in range(len(orig_row["cells"]))})

        updated = [dict(c) for c in orig_row["cells"]]
        notes: list[str] = []
        for idx, z_val in zip(win_indices, z_win, strict=False):
            phys_idx = rmap.get(idx)
            if phys_idx is None or phys_idx >= len(updated):
                continue
            cell_obj = updated[phys_idx]
            if int(cell_obj.get("colspan") or 1) > 1 or int(cell_obj.get("rowspan") or 1) > 1:
                continue
            o_val = str(cell_obj.get("plain_text") or cell_obj.get("text") or "").strip()
            z_plain = parse_tagged_text(z_val)[1].strip()
            if z_plain != o_val and (z_plain or o_val):
                updated[phys_idx]["text"] = z_val
                updated[phys_idx]["plain_text"] = z_plain
                notes.append(f"C{idx + 1:02d}: {o_val!r} -> {z_plain!r}")
        if notes:
            diffs.append((orig_row, updated, notes))
    return diffs[:3] if 1 <= len(diffs) <= 3 else []


def _match_column_strip_correction(
    target: dict[str, Any],
    z_blocks: list[dict[str, Any]],
    window_cols: list[int],
) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]] | None:
    """Backward-compatible single-row wrapper around `_match_column_strip_corrections`."""
    diffs = _match_column_strip_corrections(target, z_blocks, window_cols)
    return diffs[0] if len(diffs) == 1 else None

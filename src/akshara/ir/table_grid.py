"""Pure 2D colonial table grid expansion, multi-page grouping, and horizontal spread stitching."""

from __future__ import annotations

import re
from typing import Any

from akshara.core.tags import strip_footnote_callouts_plain
from akshara.ir.block_upgrades import upgrade_colonial_table_blocks
from akshara.ir.colonial_numbers import _EMPTY_CELL_RE, parse_colonial_number

MIN_DATA_ROWS = 2


def _is_rectangular_data_group(group: list[dict[str, Any]]) -> bool:
    non_hdr = [expand_row_cells(b) for b in group if b.get("table_role") not in {"header", "subheader"}]
    if len(non_hdr) < MIN_DATA_ROWS + 1:
        return False
    w = len(non_hdr[-1])
    return w >= 2 and all(len(r) == w for r in non_hdr)


_YEAR_STUB_RE = re.compile(r"^\d{4}(?:\s*[–—\-/]\s*\d{1,4})?\.?$")
_STUB_HEADER_NAME_RE = re.compile(
    r"\b(?:years?|dates?|periods?|districts?|provinces?|items?|names?|class(?:es)?|"
    r"kingdoms?|religions?|languages?|tribes?|castes?|countries?|ports?|circles?|gauges?)\b",
    re.IGNORECASE,
)


def _cell_plain_val(cell: dict[str, Any]) -> str:
    return str(cell.get("plain_text") or cell.get("text") or "").strip()


def align_header_cells_sequence(
    header_cell_lists: list[list[dict[str, Any]]],
    body_cell_lists: list[list[dict[str, Any]]],
    target_w: int,
    *,
    blank_cell_factory: Any,
    next_row_follows_each_header: list[bool] | None = None,
) -> tuple[list[list[dict[str, Any]]], bool]:
    """Shared Zone A header normalizer for both IR table blocks and BookAST table nodes:
    1. Aligns omitted leading empty stub header cell(s) (`pad in {1, 2}`, e.g. ` | Acres. | Rs.`).
    2. Infers uniform multi-column header `colspan` (`k >= 2`, e.g. `No. | Amt.` or `£ | s. | d.`)
       only when immediately followed by a wider header row.
    3. Infers `rowspan=2` on `colspan=1` stub columns when `H0` omitted all explicit `rowspan` attributes.
    """
    if target_w < 3 or not header_cell_lists:
        return header_cell_lists, False

    working = [list(r) for r in header_cell_lists]
    changed = False

    # 1. Implicit blank left-stub alignment (`1 <= pad <= 2`)
    hdr_spans = [sum(max(1, int(c.get("colspan") or 1)) for c in r) for r in working]
    if len(set(hdr_spans)) == 1:
        hdr_w = hdr_spans[0]
        pad = target_w - hdr_w
        if (
            hdr_w >= 2
            and 1 <= pad <= 2
            and hdr_w * 2 >= target_w
            and all(
                r
                and _cell_plain_val(r[0])
                and not _STUB_HEADER_NAME_RE.search(_cell_plain_val(r[0]))
                and not any(int(c.get("rowspan") or 1) > 1 for c in r)
                for r in working
            )
        ):
            full_body = [
                b
                for b in body_cell_lists
                if len(b) == target_w
                and all(int(c.get("colspan") or 1) == 1 and int(c.get("rowspan") or 1) == 1 for c in b)
            ]
            if len(full_body) >= 2:
                stubs_ok = True
                for sc in range(pad):
                    vals = [_cell_plain_val(b[sc]) for b in full_body if _cell_plain_val(b[sc])]
                    if not vals:
                        continue
                    stub_like = sum(
                        1
                        for v in vals
                        if parse_colonial_number(v) is None
                        or _YEAR_STUB_RE.match(v)
                        or v in {'"', "„", "”", "do.", "do"}
                    )
                    if stub_like * 10 < len(vals) * 6:
                        stubs_ok = False
                        break
                right_vals = [
                    _cell_plain_val(b[rc]) for b in full_body for rc in range(pad, target_w) if _cell_plain_val(b[rc])
                ]
                right_digits = sum(1 for v in right_vals if any(ch.isdigit() for ch in v))
                if stubs_ok and right_vals and right_digits * 2 >= len(right_vals):
                    working = [[blank_cell_factory() for _ in range(pad)] + list(r) for r in working]
                    changed = True

    if target_w < 4:
        return working, changed

    # 2. Uniform k >= 2 colspans + unannotated H0 rowspan=2 inference
    active_rowspans: dict[int, int] = {}
    for h_idx, cells in enumerate(working):
        if not cells:
            active_rowspans = {col: rem - 1 for col, rem in active_rowspans.items() if rem > 1}
            continue
        occupied_cols = {col for col, rem in active_rowspans.items() if rem > 0}
        eff_target_w = target_w - len(occupied_cols)
        col0_occupied = 0 in occupied_cols
        curr_span = sum(max(1, int(c.get("colspan") or 1)) for c in cells)
        final_cells = cells

        has_next_hdr = (
            next_row_follows_each_header[h_idx]
            if next_row_follows_each_header is not None
            else (h_idx + 1 < len(working))
        )
        next_cells = working[h_idx + 1] if (has_next_hdr and h_idx + 1 < len(working)) else []
        later_consecutive: list[list[dict[str, Any]]] = []
        if has_next_hdr:
            for j in range(h_idx + 1, len(working)):
                later_consecutive.append(working[j])
                if next_row_follows_each_header is not None and not next_row_follows_each_header[j]:
                    break
        has_wider_descendant = any(len(later) > len(cells) for later in later_consecutive)

        if (
            has_wider_descendant
            and curr_span != eff_target_w
            and len(cells) >= 2
            and eff_target_w >= 4
            and all(int(c.get("colspan") or 1) == 1 for c in cells)
        ):
            if not col0_occupied and len(cells) >= 3 and (eff_target_w - 1) % (len(cells) - 1) == 0:
                k_span = (eff_target_w - 1) // (len(cells) - 1)
                if k_span >= 2:
                    final_cells = [{**cells[0], "colspan": 1}] + [{**c, "colspan": k_span} for c in cells[1:]]
                    changed = True
            if final_cells is cells and eff_target_w % len(cells) == 0:
                k_span = eff_target_w // len(cells)
                if k_span >= 2:
                    final_cells = [{**c, "colspan": k_span} for c in cells]
                    changed = True

        # Infer rowspan=2 on colspan=1 stubs ONLY when no explicit rowspan > 1 already exists in final_cells
        if has_next_hdr and next_cells and not occupied_cols:
            new_span = sum(max(1, int(c.get("colspan") or 1)) for c in final_cells)
            already_has_rowspan = any(int(c.get("rowspan") or 1) > 1 for c in final_cells)
            single_col_idxs = [ci for ci, c in enumerate(final_cells) if int(c.get("colspan") or 1) == 1]
            if (
                not already_has_rowspan
                and new_span == eff_target_w
                and single_col_idxs
                and any(int(c.get("colspan") or 1) > 1 for c in final_cells)
                and all(int(c.get("colspan") or 1) == 1 and int(c.get("rowspan") or 1) == 1 for c in next_cells)
                and len(next_cells) == eff_target_w - len(single_col_idxs)
            ):
                final_cells = [{**c, "rowspan": 2} if ci in single_col_idxs else c for ci, c in enumerate(final_cells)]
                changed = True

        working[h_idx] = final_cells
        next_rowspans: dict[int, int] = {col: rem - 1 for col, rem in active_rowspans.items() if rem > 1}
        col_cursor = 0
        for c in final_cells:
            while col_cursor in occupied_cols:
                col_cursor += 1
            cs = max(1, int(c.get("colspan") or 1))
            rs = max(1, int(c.get("rowspan") or 1))
            if rs > 1:
                for k in range(cs):
                    next_rowspans[col_cursor + k] = rs - 1
            col_cursor += cs
        active_rowspans = next_rowspans

    return working, changed


def normalize_table_header_colspans(group: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Infer blank left stubs, uniform multi-column header `colspan` (`k >= 2`), and unannotated `rowspan=2`."""
    if len(group) < 2:
        return group
    col_widths = [len(expand_row_cells(b)) for b in group if b.get("table_role") not in {"header", "subheader"}]
    if not col_widths:
        return group
    target_w = max(set(col_widths), key=col_widths.count)
    if target_w < 3:
        return group

    hdr_indices = [i for i, b in enumerate(group) if b.get("table_role") in {"header", "subheader"} and b.get("cells")]
    if not hdr_indices:
        return group
    body_cell_lists = [
        list(b["cells"])
        for b in group
        if b.get("table_role") not in {"header", "subheader"} and isinstance(b.get("cells"), list)
    ]
    next_flags = [
        (i + 1 < len(group) and group[i + 1].get("table_role") in {"header", "subheader"}) for i in hdr_indices
    ]
    hdr_cell_lists = [list(group[i]["cells"]) for i in hdr_indices]
    aligned, changed = align_header_cells_sequence(
        hdr_cell_lists,
        body_cell_lists,
        target_w,
        blank_cell_factory=lambda: {"text": "", "plain_text": "", "colspan": 1, "rowspan": 1},
        next_row_follows_each_header=next_flags,
    )
    if not changed:
        return group
    out = list(group)
    for g_idx, new_cells in zip(hdr_indices, aligned, strict=False):
        if new_cells is not group[g_idx]["cells"]:
            out[g_idx] = {**group[g_idx], "cells": new_cells}
    return out


def is_horizontal_spread_pair(left_group: list[dict[str, Any]], right_group: list[dict[str, Any]]) -> bool:
    """Detect a 2-page Verso–Recto horizontal spread table (`p_left` + `p_left + 1`) where the verso page
    carries prose stub labels in column 0 and the facing recto page continues columns horizontally
    (starting directly with numeric/leader cells in column 0).
    """
    if len(left_group) < 5 or len(right_group) < 5:
        return False
    left_pages = {int(b["page_number"]) for b in left_group}
    right_pages = {int(b["page_number"]) for b in right_group}
    if len(left_pages) != 1 or len(right_pages) != 1:
        return False
    p_left = next(iter(left_pages))
    p_right = next(iter(right_pages))
    if p_right != p_left + 1:
        return False

    left_data = [expand_row_cells(b) for b in left_group if b.get("table_role") not in {"header", "subheader"}]
    right_data = [expand_row_cells(b) for b in right_group if b.get("table_role") not in {"header", "subheader"}]
    if len(left_data) < 4 or len(right_data) < 4:
        return False

    # Left stub column must be predominantly prose labels (not numbers/empty)
    left_prose_stubs = sum(1 for r in left_data if r and r[0].strip() and parse_colonial_number(r[0]) is None)
    if left_prose_stubs < max(3, int(len(left_data) * 0.6)):
        return False

    # Right column 0 must be predominantly numeric or empty/leader (`...`), NEVER prose row stubs
    right_num_col0 = sum(1 for r in right_data if r and parse_colonial_number(r[0]) is not None)
    if right_num_col0 < max(3, int(len(right_data) * 0.75)):
        return False

    if len(left_data) == len(right_data):
        return True
    left_with_values = [r for r in left_data if any(c.strip() and not _EMPTY_CELL_RE.match(c) for c in r[1:])]
    return len(left_with_values) == len(right_data)


def detect_horizontal_spread_page_pairs(blocks: list[dict[str, Any]]) -> set[tuple[int, int]]:
    """Return `(verso_page, recto_page)` pairs that form a single 2-page horizontal spread table."""
    upgraded = upgrade_colonial_table_blocks(blocks)
    groups = [normalize_table_header_colspans(g) for g in group_table_blocks(upgraded)]
    pairs: set[tuple[int, int]] = set()
    for idx in range(len(groups) - 1):
        if is_horizontal_spread_pair(groups[idx], groups[idx + 1]):
            p_l = int(groups[idx][0]["page_number"])
            p_r = int(groups[idx + 1][0]["page_number"])
            pairs.add((p_l, p_r))
    return pairs


def merge_horizontal_spread_groups(
    left_group: list[dict[str, Any]],
    right_group: list[dict[str, Any]],
) -> list[dict[str, Any]] | None:
    """Horizontally stitch a `(verso, recto)` spread pair into unified wide `table_row` blocks."""
    left_g = normalize_table_header_colspans(left_group)
    right_g = normalize_table_header_colspans(right_group)

    left_hdrs = [b for b in left_g if b.get("table_role") in {"header", "subheader"}]
    right_hdrs = [b for b in right_g if b.get("table_role") in {"header", "subheader"}]
    left_data = [b for b in left_g if b.get("table_role") not in {"header", "subheader"}]
    right_data = [b for b in right_g if b.get("table_role") not in {"header", "subheader"}]

    # Check if left_data[0] is actually a unit subheader row (`CIVIL DEPT: | | R. | | R.`) paired with right_hdrs[-1]
    if len(right_hdrs) == len(left_hdrs) + 1 and left_data:
        first_l_cells = expand_row_cells(left_data[0])
        if any(c.strip().rstrip(".") in {"R", "Rs", "£"} for c in first_l_cells[1:]):
            promoted = {**left_data[0], "table_role": "subheader"}
            left_hdrs = [*left_hdrs, promoted]
            left_data = left_data[1:]

    left_w = max((len(expand_row_cells(b)) for b in left_data), default=1)
    right_w = max((len(expand_row_cells(b)) for b in right_data), default=1)

    def _cell_list(blk: dict[str, Any], target_w: int, *, is_recto: bool = False) -> list[dict[str, Any]]:
        blank_c = {"text": "", "plain_text": "", "colspan": 1, "rowspan": 1}
        raw_c = blk.get("cells")
        if isinstance(raw_c, list) and raw_c:
            cur_w = sum(max(1, int(c.get("colspan") or 1)) for c in raw_c)
            if cur_w < target_w:
                # In alternating `No. | Amount.` recto pages, a 1-cell shortfall where `raw_c[0]` has a comma-grouped
                # amount (`45,98,117`) means the narrow gutter-crease `No.` cell was clipped on the left.
                if is_recto and target_w - cur_w == 1 and "," in str(raw_c[0].get("plain_text") or ""):
                    return [blank_c, *raw_c]
                return [*raw_c, *[dict(blank_c) for _ in range(target_w - cur_w)]]
            return list(raw_c)
        exp = expand_row_cells(blk)
        if len(exp) < target_w:
            if is_recto and target_w - len(exp) == 1 and exp and "," in exp[0]:
                exp = ["", *exp]
            else:
                exp = [*exp, *["" for _ in range(target_w - len(exp))]]
        return [{"text": s, "plain_text": s, "colspan": 1, "rowspan": 1} for s in exp]

    stitched: list[dict[str, Any]] = []
    max_hdr = max(len(left_hdrs), len(right_hdrs))
    for h_i in range(max_hdr):
        lb = left_hdrs[h_i] if h_i < len(left_hdrs) else None
        rb = right_hdrs[h_i] if h_i < len(right_hdrs) else None
        l_cells = _cell_list(lb, left_w) if lb else [{"text": "", "plain_text": "", "colspan": left_w, "rowspan": 1}]
        r_cells = (
            _cell_list(rb, right_w, is_recto=True)
            if rb
            else [{"text": "", "plain_text": "", "colspan": right_w, "rowspan": 1}]
        )
        base = lb or rb
        assert base is not None
        comb = [*l_cells, *r_cells]
        stitched.append(
            {
                **base,
                "table_role": base.get("table_role") or "header",
                "cells": comb,
                "right_block_id": rb["block_id"] if rb else None,
            }
        )

    if len(left_data) == len(right_data):
        for lb, rb in zip(left_data, right_data, strict=False):
            comb = [*_cell_list(lb, left_w), *_cell_list(rb, right_w, is_recto=True)]
            stitched.append({**lb, "cells": comb, "right_block_id": rb["block_id"], "left_width": left_w})
        return stitched

    # Align pure group-label divider rows on left (`MILITARY DEPARTMENT: | | |`) with numeric rows on right
    left_has_nums = [
        any(c.strip() and not _EMPTY_CELL_RE.match(c) for c in expand_row_cells(lb)[1:]) for lb in left_data
    ]
    if sum(1 for flag in left_has_nums if flag) != len(right_data):
        return None

    r_iter = iter(right_data)
    empty_right = [{"text": "", "plain_text": "", "colspan": 1, "rowspan": 1} for _ in range(right_w)]
    for lb, has_num in zip(left_data, left_has_nums, strict=False):
        if has_num:
            rb = next(r_iter)
            comb = [*_cell_list(lb, left_w), *_cell_list(rb, right_w, is_recto=True)]
            stitched.append({**lb, "cells": comb, "right_block_id": rb["block_id"], "left_width": left_w})
        else:
            comb = [*_cell_list(lb, left_w), *empty_right]
            stitched.append({**lb, "cells": comb, "right_block_id": None, "left_width": left_w})
    return stitched


def group_table_blocks(blocks: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Group contiguous `table_row` blocks, stitching cross-page continuations cleanly."""
    ordered = sorted(blocks, key=lambda b: (int(b.get("page_number") or 0), int(b.get("reading_order") or 0)))
    groups: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []

    for blk in ordered:
        btype = blk.get("type")
        if btype in {"running_header", "folio", "footnote", "margin_note", "scanner_residue", "noise"}:
            continue
        if btype == "table_row":
            if not current:
                current = [blk]
                continue
            prev = current[-1]
            same_page = int(blk["page_number"]) == int(prev["page_number"])
            continued_across_page = int(blk["page_number"]) == int(prev["page_number"]) + 1 and (
                prev.get("continues_to_next")
                or blk.get("continues_from_prev")
                or len(expand_row_cells(blk)) == len(expand_row_cells(prev))
            )
            if same_page or continued_across_page:
                current.append(blk)
            else:
                groups.append(current)
                current = [blk]
        else:
            if current:
                groups.append(current)
                current = []
    if current:
        groups.append(current)
    return groups


_CELL_FOLIO_PLACEHOLDER_RE = re.compile(r"\[\[(?:FN)?FOLIO:[^\]]+\]\]\s*")


def _clean_cell_plain_text(cell: dict[str, Any]) -> str:
    raw_tagged = _CELL_FOLIO_PLACEHOLDER_RE.sub("", str(cell.get("tagged_text") or cell.get("text") or ""))
    if "<sup" in raw_tagged.lower() or "<sub" in raw_tagged.lower():
        return strip_footnote_callouts_plain(raw_tagged).strip()
    raw_plain = _CELL_FOLIO_PLACEHOLDER_RE.sub(
        "", str(cell.get("plain_text") if "plain_text" in cell else cell.get("text") or "")
    )
    return strip_footnote_callouts_plain(raw_plain).strip()


def expand_row_cells(block: dict[str, Any]) -> list[str]:
    """Expand structured 2D `cells` respecting `colspan`, or fall back to pipe-split text."""
    cells = block.get("cells")
    if isinstance(cells, list) and cells:
        expanded: list[str] = []
        for c in cells:
            txt = _clean_cell_plain_text(c)
            span = max(1, int(c.get("colspan") or 1))
            expanded.append(txt)
            for _ in range(span - 1):
                expanded.append("")
        return expanded
    raw_tagged = str(block.get("tagged_text") or "")
    if "<sup" in raw_tagged.lower():
        raw = strip_footnote_callouts_plain(raw_tagged)
    else:
        raw = str(block.get("plain_text") or block.get("text") or "")
    return [seg.strip() for seg in raw.split("|")] if "|" in raw else [raw.strip()]


def prune_redundant_rowspan_shadow_cells(
    rows: list[dict[str, Any]],
    *,
    ref_width: int | None = None,
) -> list[dict[str, Any]]:
    """Drop redundant empty `(colspan=1, rowspan=1)` placeholder cells emitted beneath active `rowspan > 1`
    header cells when `raw_span + len(occupied_cols)` exceeds the table's established column width.
    """
    if len(rows) < 2:
        return rows
    active_rowspans: dict[int, int] = {}
    established_w: int | None = ref_width if (ref_width and ref_width >= 2) else None
    out: list[dict[str, Any]] = []

    for row in rows:
        cells = row.get("cells")
        occupied_cols = {col for col, rem in active_rowspans.items() if rem > 0}
        eff_row = row
        if isinstance(cells, list) and cells and occupied_cols and established_w is not None:
            raw_span = sum(max(1, int(c.get("colspan") or 1)) for c in cells)
            excess = (raw_span + len(occupied_cols)) - established_w
            if 0 < excess <= len(occupied_cols):
                drop_indices: list[int] = []
                raw_col = 0
                for idx_c, c in enumerate(cells):
                    cs = max(1, int(c.get("colspan") or 1))
                    rs = max(1, int(c.get("rowspan") or 1))
                    if cs == 1 and rs == 1 and raw_col in occupied_cols and not _clean_cell_plain_text(c):
                        drop_indices.append(idx_c)
                    raw_col += cs
                if drop_indices:
                    drop_set = set(drop_indices[:excess])
                    eff_row = {**row, "cells": [c for idx_c, c in enumerate(cells) if idx_c not in drop_set]}

        next_rowspans: dict[int, int] = {col: rem - 1 for col, rem in active_rowspans.items() if rem > 1}
        col_cursor = 0
        eff_cells = eff_row.get("cells")
        if isinstance(eff_cells, list) and eff_cells:
            for c in eff_cells:
                while col_cursor in occupied_cols:
                    col_cursor += 1
                cs = max(1, int(c.get("colspan") or 1))
                rs = max(1, int(c.get("rowspan") or 1))
                if rs > 1:
                    for k in range(cs):
                        next_rowspans[col_cursor + k] = rs - 1
                col_cursor += cs
            while col_cursor in occupied_cols:
                col_cursor += 1
            if established_w is None and col_cursor >= 2:
                established_w = col_cursor
        active_rowspans = next_rowspans
        out.append(eff_row)

    return out


def expand_table_grid_2d(
    rows: list[dict[str, Any]],
    *,
    target_width: int | None = None,
    repeat_colspan_text: bool = False,
    repeat_rowspan_text: bool = False,
    preserve_tagged: bool = False,
) -> tuple[list[list[str]], list[int], int]:
    """Expand a sequence of table row dicts into a rectangular 2D string grid,
    honoring both `colspan` and `rowspan` reservations across rows.

    Returns `(rectangular_grid, logical_row_widths, final_width)`.
    """
    rows = prune_redundant_rowspan_shadow_cells(rows, ref_width=target_width)
    active_spans: dict[int, tuple[int, str]] = {}
    raw_grid: list[list[str]] = []
    logical_widths: list[int] = []

    def _consume_active(row_out: list[str], col: int) -> int:
        while col in active_spans:
            rem, carried = active_spans[col]
            row_out.append(carried if repeat_rowspan_text else "")
            if rem <= 1:
                del active_spans[col]
            else:
                active_spans[col] = (rem - 1, carried)
            col += 1
        return col

    for row in rows:
        row_out: list[str] = []
        col = _consume_active(row_out, 0)
        cells = row.get("cells")
        if isinstance(cells, list) and cells:
            for c in cells:
                col = _consume_active(row_out, col)
                txt = (
                    str(c.get("tagged_text") or c.get("text") or _clean_cell_plain_text(c))
                    if preserve_tagged
                    else _clean_cell_plain_text(c)
                )
                rep_txt = re.sub(r"(?:<sup>)?\[\[NOTE:[^\]]+\]\](?:</sup>)?", "", txt) if preserve_tagged else txt
                cspan = max(1, int(c.get("colspan") or 1))
                rspan = max(1, int(c.get("rowspan") or 1))
                for offset in range(cspan):
                    col = _consume_active(row_out, col)
                    cell_val = txt if offset == 0 else (rep_txt if repeat_colspan_text else "")
                    row_out.append(cell_val)
                    if rspan > 1:
                        active_spans[col] = (rspan - 1, cell_val)
                    col += 1
        else:
            segs = (
                [s.strip() for s in str(row.get("tagged_text") or "").split("|")]
                if (preserve_tagged and row.get("tagged_text"))
                else expand_row_cells(row)
            )
            for seg in segs:
                col = _consume_active(row_out, col)
                row_out.append(seg)
                col += 1

        max_span_col = max(active_spans.keys(), default=-1)
        while col <= max_span_col:
            if col in active_spans:
                col = _consume_active(row_out, col)
            else:
                row_out.append("")
                col += 1

        raw_grid.append(row_out)
        logical_widths.append(len(row_out))

    final_w = max([target_width or 0, *(len(r) for r in raw_grid)])
    rect_grid = [(r + [""] * (final_w - len(r))) if len(r) < final_w else r[:final_w] for r in raw_grid]
    return rect_grid, logical_widths, final_w


_SPACER_DOTS_ONLY_RE = re.compile(r"^[\s.…·]*$")
_DITTO_CELL_ONLY_RE = re.compile(r'^(?:[„"”\'\u201c\u201d\u201e]{1,2}|do\.?)$', re.IGNORECASE)


def _normalize_group_spacer_and_ditto_cells(group: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Mirror `BookAST`'s leader-dot spacer stripping (`1853 | ... | 366,687 lbs.`) and split-ditto
    coalescing (`5 | ”` -> `5 ”`) so validator geometry matches compiled table columns.
    """
    hrows = [b for b in group if b.get("table_role") in {"header", "subheader"}]
    brows = [b for b in group if b.get("table_role") not in {"header", "subheader"}]
    if not hrows or not brows:
        return group
    h_width = max(len(expand_row_cells(r)) for r in hrows)
    b_width = max(len(expand_row_cells(r)) for r in brows)
    if h_width < 2 or b_width <= h_width:
        return group

    drop_col1 = all(
        isinstance(r.get("cells"), list)
        and len(r["cells"]) > h_width
        and int(r["cells"][1].get("colspan") or 1) == 1
        and bool(_SPACER_DOTS_ONLY_RE.match(_clean_cell_plain_text(r["cells"][1])))
        and any(not _SPACER_DOTS_ONLY_RE.match(_clean_cell_plain_text(c)) for c in r["cells"][2:])
        for r in brows
    )

    out: list[dict[str, Any]] = []
    for r in group:
        if r.get("table_role") in {"header", "subheader"} or not isinstance(r.get("cells"), list):
            out.append(r)
            continue
        cells = list(r["cells"])
        if drop_col1 and len(cells) > h_width:
            cells = [cells[0], *cells[2:]]
        while len(cells) > h_width and len(cells) >= 2:
            merged_any = False
            for idx in range(len(cells) - 1, 0, -1):
                c_prev, c_cur = cells[idx - 1], cells[idx]
                cur_plain = _clean_cell_plain_text(c_cur)
                prev_plain = _clean_cell_plain_text(c_prev)
                if (
                    int(c_prev.get("colspan") or 1) == 1
                    and int(c_cur.get("colspan") or 1) == 1
                    and _DITTO_CELL_ONLY_RE.match(cur_plain)
                    and prev_plain
                    and not _SPACER_DOTS_ONLY_RE.match(prev_plain)
                ):
                    new_text = f"{str(c_prev.get('text') or prev_plain).strip()} {str(c_cur.get('text') or cur_plain).strip()}".strip()
                    new_plain = f"{prev_plain} {cur_plain}".strip()
                    cells[idx - 1 : idx + 1] = [{**c_prev, "text": new_text, "plain_text": new_plain}]
                    merged_any = True
                    break
            if not merged_any:
                break
        out.append({**r, "cells": cells})
    return out

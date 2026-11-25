"""Colonial & Indian statistical table validator:
- Multi-page continued table grouping
- Tiered subtotal collapse & closing breakdown blocks
- Indian lakh/crore grouping (1,88,175), vulgar fractions (½, ¼, ¾), Rs.a.p. (1:16:12) & £.s.d. (1:20:12)
- Pinpoint OCR digit-lookalike cell localization (I,240 -> 1,240; 8o -> 80) instead of column disqualification
- Blind Totals Strip Witness disagreement surfacing
"""

from __future__ import annotations

import html
import re
from typing import Any

from akshara.core.tags import strip_footnote_callouts_plain
from akshara.extraction.normalize import upgrade_colonial_table_blocks
from akshara.validation import ReviewItem
from akshara.validation.colonial_numbers import (
    _ASCII_FRACTION_RE,
    _COMPOUND_TRIPLET_RE,
    _EMPTY_CELL_RE,
    _try_ocr_digit_repair,
)
from akshara.validation.colonial_numbers import (
    parse_colonial_number as parse_colonial_number,
)
from akshara.validation.table_visuals import (
    _render_upright_page_image as _render_upright_page_image,
)
from akshara.validation.table_visuals import (
    detect_table_column_bounds_norm as detect_table_column_bounds_norm,
)
from akshara.validation.table_visuals import (
    draw_column_anchor_badges as draw_column_anchor_badges,
)
from akshara.validation.table_visuals import (
    render_stitched_column_strip_crop as render_stitched_column_strip_crop,
)

MIN_DATA_ROWS = 2
_GRAND_TOTAL_LABEL_RE = re.compile(r"^\s*(?:grand\s+totals?\b|totals?\s*[.…–—\-]*\s*$)", re.IGNORECASE)
_TOTAL_LABEL_RE = re.compile(r"^\s*(?:grand\s+|sub-?)?totals?\b", re.IGNORECASE)
_TOTAL_HEADER_RE = re.compile(r"\b(?:grand\s+)?totals?\b", re.IGNORECASE)
_INTENSIVE_COL_HEADER_RE = re.compile(
    r"\b(?:percentage|per\s*cent\.?|average|mean|index|ratio|rate\s+per|price\s+per|yield\s+per|proportion|"
    r"per\s+sq(?:uare|\.)\s+(?:mile|kilomet\w*|km)|density|"
    r"equated\s+to\s+100|shown\s+as\s+100|base\s*=?\s*100)\b|%",
    re.IGNORECASE,
)
_MEAN_SUMMARY_LABEL_RE = re.compile(
    r"^\s*(?:average|mean|all\s+[a-z0-9][a-z0-9\s\-]*)\b",
    re.IGNORECASE,
)
_LEADER_TAIL_OR_HEAD_RE = re.compile(r"(?:^(?:[\s.…·]+)|(?:[\s.…·]+)$)")
_CARRIED_OVER_LABEL_RE = re.compile(r"\b(?:carried\s+(?:over|forward)|carry\s+forward)\b", re.IGNORECASE)
_BROUGHT_FORWARD_LABEL_RE = re.compile(r"\b(?:brought\s+(?:forward|over)|amt\.?\s+brought\s+over)\b", re.IGNORECASE)
_DEDUCT_ROW_LABEL_RE = re.compile(r"^\s*(?:deduct|less)\b", re.IGNORECASE)


_BLIND_DITTO_ONLY_RE = re.compile(
    r'^(?:[„"”\'\u201c\u201d\u201e]{1,2}|,{2}|-?do\.?-?)$',
    re.IGNORECASE,
)
_BLIND_LEADER_ONLY_RE = re.compile(r"^[\s.…·\-‐–—]+$")
_BLIND_SUP_SUB_FRAC_RE = re.compile(
    r"<sup>\s*(\d+)\s*</sup>\s*[/\u2044\u2215]?\s*<sub>\s*(\d+)\s*</sub>",
    re.IGNORECASE,
)
_BLIND_INLINE_TAG_RE = re.compile(r"</?(?:i|b|sc)>", re.IGNORECASE)


def _normalize_blind_total_cell(raw: str) -> str:
    txt = str(raw or "").replace("\n", " ").strip()
    if "<unclear>" in txt.lower():
        return txt
    txt = _BLIND_SUP_SUB_FRAC_RE.sub(r" \1/\2", txt)
    txt = re.sub(r"(?<=\d)<fraction\b[^>]*>", " ", txt, flags=re.IGNORECASE)
    txt = re.sub(r"</?fraction\b[^>]*>", "", txt, flags=re.IGNORECASE)
    txt = _BLIND_INLINE_TAG_RE.sub("", txt)
    txt = html.unescape(txt)
    if "<unclear>" in txt.lower():
        return txt
    txt = strip_footnote_callouts_plain(txt).strip()
    txt = re.sub(r"</?(?:sup|sub)>", "", txt, flags=re.IGNORECASE).strip()
    txt = txt.replace("\u2019", "'").replace("\u2018", "'").replace("\u2044", "/").replace("\u2215", "/")
    if _BLIND_LEADER_ONLY_RE.match(txt):
        return ""
    txt = re.sub(r"(?:^(?:[\s.…·]+|(?:\s*[-‐–—]\s+)+)|(?:[\s.…·}]+|(?:\s+[-‐–—]\s*)+)$)", "", txt).strip()
    txt = re.sub(r"\s+", " ", txt)
    if _BLIND_DITTO_ONLY_RE.match(txt):
        return '"'
    return txt


_VULGAR_TO_ASCII: dict[str, str] = {
    "¼": " 1/4",
    "½": " 1/2",
    "¾": " 3/4",
    "⅓": " 1/3",
    "⅔": " 2/3",
    "⅕": " 1/5",
    "⅖": " 2/5",
    "⅗": " 3/5",
    "⅘": " 4/5",
    "⅙": " 1/6",
    "⅚": " 5/6",
    "⅛": " 1/8",
    "⅜": " 3/8",
    "⅝": " 5/8",
    "⅞": " 7/8",
}


def _row_blind_signature(cells: list[str]) -> str:
    joined = " ".join(c for c in cells if c)
    for ch, repl in _VULGAR_TO_ASCII.items():
        joined = joined.replace(ch, repl)
    joined = re.sub(r",(\s+)(\d+/\d+)", r",\2", joined)
    joined = re.sub(r"\s+([;:,])", r"\1", joined)
    joined = re.sub(r"\.(?=\s|$)", "", joined)
    joined = re.sub(r"\s+(?:[-‐–—]\s+)+", " ", joined)
    joined = re.sub(r"\s+", " ", joined).strip().casefold()
    return joined


def totals_cells_materially_disagree(full_cells: list[str], blind_cells: list[str]) -> bool:
    """Return True only when 450-DPI blind strip and full-page total cells materially differ
    (ignoring pure `. . .` / `- -` leader spacers, inline formatting tags, curly quotes, or single-line
    cell-boundary grouping when the underlying words and numbers match).
    """
    if any("<unclear>" in str(c).lower() for c in [*full_cells, *blind_cells]):
        return True
    norm_full = [_normalize_blind_total_cell(c) for c in full_cells]
    norm_blind = [_normalize_blind_total_cell(c) for c in blind_cells]
    if len(norm_full) != len(norm_blind):
        non_empty_full = [c for c in norm_full if c]
        non_empty_blind = [c for c in norm_blind if c]
        if len(non_empty_full) != len(non_empty_blind):
            return _row_blind_signature(non_empty_full) != _row_blind_signature(non_empty_blind)
        pairs = list(zip(non_empty_full, non_empty_blind))
    else:
        pairs = list(zip(norm_full, norm_blind))

    for fc, bc in pairs:
        if fc.casefold() == bc.casefold() or _row_blind_signature([fc]) == _row_blind_signature([bc]):
            continue
        has_digit_f = any(ch.isdigit() for ch in fc)
        has_digit_b = any(ch.isdigit() for ch in bc)
        if has_digit_f or has_digit_b:
            fv = parse_colonial_number(fc) if has_digit_f else None
            bv = parse_colonial_number(bc) if has_digit_b else None
            if fv is None or bv is None or abs(fv - bv) > 1e-6:
                return _row_blind_signature(norm_full) != _row_blind_signature(norm_blind)
            continue
        fc_alpha = re.sub(r"[\s.,:;—–\-]+", " ", fc).strip().casefold()
        bc_alpha = re.sub(r"[\s.,:;—–\-]+", " ", bc).strip().casefold()
        if fc_alpha != bc_alpha:
            return _row_blind_signature(norm_full) != _row_blind_signature(norm_blind)
    return False


def validate_tables(
    blocks: list[dict[str, Any]],
    *,
    blind_totals_findings: list[dict[str, Any]] | None = None,
) -> list[ReviewItem]:
    items: list[ReviewItem] = []

    block_by_id = {str(b.get("block_id") or ""): b for b in blocks}
    for finding in blind_totals_findings or []:
        bid = str(finding.get("block_id") or "")
        live_blk = block_by_id.get(bid)
        if live_blk is not None and live_blk.get("cells"):
            full_c = [
                str(c.get("tagged_text") or c.get("text") or c.get("plain_text") or "") for c in live_blk["cells"]
            ]
        else:
            full_c = [str(c) for c in (finding.get("full_page_total_cells") or [])]
        blind_c = [str(c) for c in (finding.get("blind_strip_total_cells") or [])]
        if full_c and blind_c and not totals_cells_materially_disagree(full_c, blind_c):
            continue
        items.append(
            ReviewItem(
                page_number=int(finding["page_number"]),
                severity="review",
                category="table_blind_total_disagreement",
                message=(
                    f"Isolated 450-DPI TOTAL strip read {finding['blind_strip_total_cells']} "
                    f"vs. full-page pass {full_c}. "
                    "Full-page decoding often self-reconciles totals to misread addends above."
                ),
                expected_action="Inspect the TOTAL row and column addends against the high-DPI scan.",
                validator="blind_totals_strip",
                block_id=bid,
            )
        )

    upgraded_blocks = upgrade_colonial_table_blocks(blocks)
    raw_groups = [normalize_table_header_colspans(g) for g in group_table_blocks(upgraded_blocks)]

    merged_groups: list[list[dict[str, Any]]] = []
    idx = 0
    while idx < len(raw_groups):
        if idx + 1 < len(raw_groups) and is_horizontal_spread_pair(raw_groups[idx], raw_groups[idx + 1]):
            stitched = merge_horizontal_spread_groups(raw_groups[idx], raw_groups[idx + 1])
            if stitched is not None and _is_rectangular_data_group(stitched):
                merged_groups.append(stitched)
            else:
                merged_groups.append(raw_groups[idx])
                merged_groups.append(raw_groups[idx + 1])
            idx += 2
            continue
        merged_groups.append(raw_groups[idx])
        idx += 1

    for group in merged_groups:
        items.extend(_validate_table_group(group))
    return items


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
    for g_idx, new_cells in zip(hdr_indices, aligned):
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
        for lb, rb in zip(left_data, right_data):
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
    for lb, has_num in zip(left_data, left_has_nums):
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


_JAM_NUM_TOKEN_RE = re.compile(r"^[+\-\u2212\u2013]?(?:\d{1,3}(?:,\d{2,3})+|\d+(?:[·.,]\d+)?)(?:%|·)?$")


def _is_fractional_currency_pair_or_triplet(toks: list[str]) -> bool:
    """Return True for valid integer or European-comma decimal `£ s. d. dec.` (`0 8 0,71`) and `s. d. dec.` (`1 11,05`) cells."""
    if len(toks) == 2:
        return (
            re.fullmatch(r"\d{1,2}", toks[0]) is not None
            and int(toks[0]) < 20
            and re.fullmatch(r"\d{1,2}[.,]\d+", toks[1]) is not None
            and float(toks[1].replace(",", ".")) < 12.0
        )
    if len(toks) != 3 or not (toks[0].isdigit() and toks[1].isdigit()):
        return False
    if int(toks[1]) >= 20 or not re.fullmatch(r"\d{1,2}(?:[.,]\d+)?", toks[2]):
        return False
    return float(toks[2].replace(",", ".")) < 12.0


def _row_jammed_numeric_cell_count(blk: dict[str, Any]) -> int:
    """Count non-stub cells containing multiple whitespace-separated adjacent numeric values from collapsed rows."""
    cells = blk.get("cells") or []
    jammed = 0
    for c_idx, cell in enumerate(cells):
        if c_idx == 0:
            continue
        plain = _clean_cell_plain_text(cell) if isinstance(cell, dict) else str(cell or "").strip()
        if not plain:
            continue
        for raw_ln in plain.splitlines():
            ln = re.sub(r"[*†‡§‖¶]+", "", raw_ln).strip()
            if not ln or _COMPOUND_TRIPLET_RE.match(ln) or _ASCII_FRACTION_RE.match(ln):
                continue
            toks = ln.split()
            if (
                len(toks) < 2
                or not all(_JAM_NUM_TOKEN_RE.match(t) for t in toks)
                or _is_fractional_currency_pair_or_triplet(toks)
            ):
                continue
            if len(toks) >= 3:
                jammed += 1
                break
            if any("." in t or "\u00b7" in t or "," in t for t in toks):
                jammed += 1
                break
    return jammed


def _row_stacked_multirow_collapse(blk: dict[str, Any]) -> bool:
    """Detect Flash vertical collapses stacking multiple distinct stub+data rows inside one `table_row` via `\\n`."""
    cells = blk.get("cells") or []
    stub_idx = next((i for i, c in enumerate(cells) if _clean_cell_plain_text(c)), None)
    if stub_idx is None:
        return False
    stub_lines = [ln.strip() for ln in _clean_cell_plain_text(cells[stub_idx]).splitlines() if ln.strip()]
    if len(stub_lines) < 2:
        return False
    matched_cols = 0
    for c in cells[stub_idx + 1 :]:
        c_lines = [ln.strip() for ln in _clean_cell_plain_text(c).splitlines() if ln.strip()]
        if len(c_lines) != len(stub_lines):
            continue
        if any(ln[:1] in "*†‡§‖¶" for ln in c_lines):
            continue
        digit_lines = sum(1 for ln in c_lines if any(ch.isdigit() for ch in ln))
        if digit_lines < 2:
            continue
        if all(parse_colonial_number(ln) is not None or bool(_EMPTY_CELL_RE.match(ln)) for ln in c_lines):
            matched_cols += 1
    return matched_cols >= 2 or (matched_cols >= 1 and len(stub_lines) >= 3)


def _validate_table_group(group: list[dict[str, Any]]) -> list[ReviewItem]:
    items: list[ReviewItem] = []
    group = _normalize_group_spacer_and_ditto_cells(group)
    hdr_blocks = [b for b in group if b.get("table_role") in {"header", "subheader"}]
    body_blocks = [b for b in group if b.get("table_role") not in {"header", "subheader"}]

    # Check logical 2D geometry (`rowspan` + `colspan`) and collapsed Flash multi-row/wide jams without Total rows!
    collapsed_flagged = False
    if len(group) >= 2:
        body_grid, body_widths, body_w = expand_table_grid_2d(body_blocks) if body_blocks else ([], [], 0)
        multi_col_body_widths = [w for w in body_widths if w >= 2]
        modal_body_w = max(set(multi_col_body_widths), key=multi_col_body_widths.count) if multi_col_body_widths else 0
        if hdr_blocks and modal_body_w >= 2:
            hdr_blocks = prune_redundant_rowspan_shadow_cells(hdr_blocks, ref_width=modal_body_w)
        hdr_grid, hdr_widths, hdr_w = (
            expand_table_grid_2d(hdr_blocks, repeat_colspan_text=False) if hdr_blocks else ([], [], 0)
        )
        if modal_body_w >= 2:
            if hdr_w >= 2 and modal_body_w >= hdr_w * 2 and (modal_body_w - hdr_w) >= 6 and len(body_blocks) <= 2:
                collapsed_flagged = True
                culprit_blk = body_blocks[0]
                items.append(
                    ReviewItem(
                        page_number=int(culprit_blk["page_number"]),
                        severity="review",
                        category="table_collapsed_rows",
                        message=(
                            f"Table body collapsed into {len(body_blocks)} row(s) of {modal_body_w} columns "
                            f"under a {hdr_w}-column header."
                        ),
                        expected_action="Re-align table rows and columns against the source scan.",
                        validator="table_geometry",
                        block_id=str(culprit_blk["block_id"]),
                    )
                )
            bad_body = [(body_blocks[i], w) for i, w in enumerate(body_widths) if w >= 2 and w != modal_body_w]
            bad_hdr = [
                (hdr_blocks[i], w)
                for i, w in enumerate(hdr_widths)
                if w >= 2 and (w > modal_body_w or (len(hdr_blocks) == 1 and w < modal_body_w))
            ]
            if bad_hdr or bad_body:
                culprit_blk, culprit_w = bad_hdr[0] if bad_hdr else bad_body[0]
                items.append(
                    ReviewItem(
                        page_number=int(culprit_blk["page_number"]),
                        severity="review",
                        category="table_ragged_columns",
                        message=(
                            f"Table row {culprit_blk['block_id']} expands to {culprit_w} columns vs. "
                            f"table body width {modal_body_w} (even after accounting for colspan/rowspan)."
                        ),
                        expected_action="Align header/body cell spans on scan so columns do not shift.",
                        validator="table_geometry",
                        block_id=str(culprit_blk["block_id"]),
                    )
                )

        if not collapsed_flagged and body_blocks:
            for b_blk in body_blocks:
                j_cnt = _row_jammed_numeric_cell_count(b_blk)
                if (
                    j_cnt >= 2
                    or (j_cnt >= 1 and len(body_blocks) <= 2 and hdr_w >= 2)
                    or _row_stacked_multirow_collapse(b_blk)
                ):
                    items.append(
                        ReviewItem(
                            page_number=int(b_blk["page_number"]),
                            severity="review",
                            category="table_collapsed_rows",
                            message=(
                                f"Table row {b_blk['block_id']} collapses/jams multiple rows or numeric values "
                                f"inside cells (suspected collapsed table)."
                            ),
                            expected_action="Split collapsed multi-row/multi-column cells against the source scan.",
                            validator="table_geometry",
                            block_id=str(b_blk["block_id"]),
                        )
                    )
                    break

    target_w = max(
        [len(expand_row_cells(b)) for b in body_blocks] + [len(expand_row_cells(b)) for b in hdr_blocks] + [0]
    )
    header_rows = expand_table_grid_2d(hdr_blocks, target_width=target_w)[0] if hdr_blocks else []
    expanded_body = expand_table_grid_2d(body_blocks, target_width=target_w)[0] if body_blocks else []
    non_headers = list(zip(body_blocks, expanded_body))
    totals_idx = _find_totals_index(non_headers)
    if totals_idx is None:
        return items

    totals_block, totals_cells = non_headers[totals_idx]
    data_pairs = non_headers[:totals_idx]
    if len(data_pairs) < MIN_DATA_ROWS:
        return items

    width = len(totals_cells)
    if any(len(cells) != width for _, cells in data_pairs):
        return items

    # 1. Detect compound pre-decimal currency, weight, and land-area multi-column groups
    triplet_cols = _detect_currency_subcolumns(header_rows, width)
    covered_subcols: set[int] = set()
    for start_c, scheme in triplet_cols:
        comp_items, comp_ok = _validate_compound_subcolumns(data_pairs, totals_block, totals_cells, start_c, scheme)
        items.extend(comp_items)
        if comp_ok:
            covered_subcols.update(range(start_c, start_c + _COMPOUND_UNIT_SCHEMES[scheme][0]))

    # 2. Localize OCR digit lookalikes (`I,240`, `8o`) in numeric columns BEFORE judging column sums
    data_rows = [list(cells) for _, cells in data_pairs]
    for col in range(width):
        if col in covered_subcols:
            continue
        parsed_col = [parse_colonial_number(r[col]) for r in data_rows]
        totals_is_num = parse_colonial_number(totals_cells[col]) is not None
        valid_count = sum(1 for v in parsed_col if v is not None) + (1 if totals_is_num else 0)
        if valid_count < max(2, int((len(data_rows) + 1) * 0.65)):
            continue
        for r_idx, val in enumerate(parsed_col):
            if val is not None:
                continue
            repair = _try_ocr_digit_repair(data_rows[r_idx][col])
            if repair is not None:
                repaired_str, _ = repair
                row_blk = data_pairs[r_idx][0]
                items.append(
                    ReviewItem(
                        page_number=int(row_blk["page_number"]),
                        severity="review",
                        category="table_suspect_ocr_digit",
                        message=(
                            f"Cell {data_rows[r_idx][col]!r} in numeric column {col + 1} "
                            f"appears to contain an OCR letter-for-digit confusion (likely {repaired_str!r})."
                        ),
                        expected_action="Verify glyph on source scan and correct digit.",
                        validator="table_arithmetic",
                        block_id=str(row_blk["block_id"]),
                    )
                )
                data_rows[r_idx][col] = repaired_str

    # 3. Judge standard/lakh/decimal columns with subtotal-tier collapsing & breakdown reconciliation
    intensive_cols = {
        col
        for col in range(width)
        if any(len(hrow) > col and bool(_INTENSIVE_COL_HEADER_RE.search(hrow[col])) for hrow in header_rows)
    }
    page_num = int(totals_block["page_number"])
    readings = [
        _judge_columns(
            data_rows,
            totals_cells,
            totals_block,
            page_num,
            covered_subcols,
            "contributing cells",
            intensive_cols=intensive_cols,
        )
    ]
    for b_start in _breakdown_starts(data_rows):
        detail = _judge_columns(
            data_rows[:b_start],
            totals_cells,
            totals_block,
            page_num,
            covered_subcols,
            "contributing cells",
            intensive_cols=intensive_cols,
        )
        bd = _judge_columns(
            data_rows[b_start:],
            totals_cells,
            totals_block,
            page_num,
            covered_subcols,
            "breakdown rows",
            collapse=False,
            intensive_cols=intensive_cols,
        )
        # If the closing block is a complete breakdown summary (all rows labelled TOTAL <group>),
        # deduplicate per-column warnings when detail and breakdown flag the exact same column.
        merged_items = _dedupe_column_items(bd[0] + detail[0])
        merged_score = (
            min(detail[1], bd[1])
            if (detail[1] < float("inf") and bd[1] < float("inf"))
            else (bd[1] if bd[1] < float("inf") else detail[1])
        )
        readings.append((merged_items, merged_score))

    best_items, _ = min(readings, key=lambda item: (item[1], len(item[0])))
    best_items = _apply_2d_tomographic_pinpoints(best_items, header_rows, data_pairs, data_rows, width)
    items.extend(best_items)
    return items


def _apply_2d_tomographic_pinpoints(
    col_items: list[ReviewItem],
    header_rows: list[list[str]],
    data_pairs: list[tuple[dict[str, Any], list[str]]],
    data_rows: list[list[str]],
    width: int,
) -> list[ReviewItem]:
    """Cross-reference vertical column residuals against horizontal `TOTAL` column residuals
    to pinpoint the exact `(row, col)` cell and its mathematically implied value.
    """
    if not col_items or width < 4:
        return col_items

    domains: list[tuple[list[int], int]] = []
    for hrow in header_rows:
        if len(hrow) != width:
            continue
        norm = [c.strip().lower().rstrip(".") for c in hrow]
        no_cols = [c for c, h in enumerate(norm) if h in {"no", "number"}]
        amt_cols = [c for c, h in enumerate(norm) if h in {"amount", "amonnt", "amt"}]
        if len(no_cols) >= 3 and len(amt_cols) >= 3 and no_cols[-1] == width - 2 and amt_cols[-1] == width - 1:
            domains.append((no_cols[:-1], no_cols[-1]))
            domains.append((amt_cols[:-1], amt_cols[-1]))
            break

    if not domains:
        has_right_total = any(
            len(hrow) == width
            and (_TOTAL_HEADER_RE.search(hrow[-1]) or (width >= 2 and _TOTAL_HEADER_RE.search(hrow[-2])))
            for hrow in header_rows
        )
        if has_right_total:
            part_cols = [
                c for c in range(1, width - 1) if all(parse_colonial_number(r[c]) is not None for r in data_rows)
            ]
            if len(part_cols) >= 2:
                domains.append((part_cols, width - 1))

    if not domains:
        return col_items

    col_re = re.compile(r"^Column (\d+) states total [^\(]+\(difference (-?\d+(?:\.\d+)?)\)\.")
    upgraded_items: list[ReviewItem] = []

    for it in col_items:
        m = col_re.match(it.message)
        if not m:
            upgraded_items.append(it)
            continue
        col_idx = int(m.group(1)) - 1
        col_diff = float(m.group(2))
        domain = next(((pcols, tcol) for pcols, tcol in domains if col_idx in pcols), None)
        if domain is None:
            upgraded_items.append(it)
            continue

        part_cols, tot_col = domain
        matching_rows: list[tuple[int, float]] = []
        for r_idx, row in enumerate(data_rows):
            row_lbl = next((c for c in row if c.strip()), "")
            if _TOTAL_LABEL_RE.match(row_lbl):
                continue
            tot_val = parse_colonial_number(row[tot_col])
            if tot_val is None or not row[tot_col].strip() or _EMPTY_CELL_RE.match(row[tot_col]):
                continue
            p_vals = [parse_colonial_number(row[c]) for c in part_cols]
            if any(v is None for v in p_vals):
                continue
            row_actual = sum(v for v in p_vals if v is not None)
            row_diff = row_actual - tot_val
            if abs(row_diff) >= 0.5 and abs(row_diff - col_diff) <= 1.0:
                matching_rows.append((r_idx, row_diff))

        if len(matching_rows) == 1:
            r_idx, row_diff = matching_rows[0]
            curr_val = parse_colonial_number(data_rows[r_idx][col_idx])
            if curr_val is not None:
                implied = curr_val - col_diff
                row_blk = data_pairs[r_idx][0]
                row_lbl = (row[0] if (row := data_rows[r_idx]) else "").strip() or f"Row {r_idx + 1}"
                target_bid = str(row_blk["block_id"])
                target_pnum = int(row_blk["page_number"])
                left_w_val = row_blk.get("left_width")
                if row_blk.get("right_block_id") and isinstance(left_w_val, int) and col_idx >= left_w_val:
                    rbid = str(row_blk["right_block_id"])
                    target_bid = rbid
                    m_p = re.match(r"^p(\d{4})-", rbid)
                    if m_p:
                        target_pnum = int(m_p.group(1))
                upgraded_items.append(
                    ReviewItem(
                        page_number=target_pnum,
                        severity="review",
                        category="table_total_mismatch",
                        message=(
                            f"2D tomographic pinpoint: Row {r_idx + 1} ({row_lbl!r}), Column {col_idx + 1} "
                            f"reads {data_rows[r_idx][col_idx]!r}, but both vertical column sum "
                            f"(diff {_fmt_num(col_diff)}) and horizontal row sum (diff {_fmt_num(row_diff)}) "
                            f"imply {_fmt_num(implied)}."
                        ),
                        expected_action=f"Verify cell ({row_lbl!r}, Column {col_idx + 1}) on scan; expected {_fmt_num(implied)}.",
                        validator="table_2d_tomography",
                        block_id=target_bid,
                    )
                )
                continue
        upgraded_items.append(it)
    return upgraded_items


_COMPOUND_UNIT_SCHEMES: dict[str, tuple[int, tuple[int, ...], str]] = {
    "Rs_a_g_c": (4, (16, 20, 4), "Rs."),
    "Tons_cwt_qrs_lbs": (4, (20, 4, 28), "Tons"),
    "Rs_a_p": (3, (16, 12), "Rs."),
    "GBP_s_d": (3, (20, 12), "£"),
    "Pag_Fan_An": (3, (10, 16), "Pag."),
    "Pag_Fan_Cash": (3, (15, 9), "Pag."),
    "Zer_Laris_Reis": (3, (3, 80), "Zer."),
    "Rs_a_g": (3, (16, 20), "Rs."),
    "Candies_Maunds_Seers": (3, (20, 40), "Candies"),
    "Mds_Srs_Ch": (3, (40, 16), "Mds."),
    "Bighas_Kathas_Ch": (3, (20, 16), "B."),
    "Bighas_Kathas_Dhurs": (3, (20, 20), "B."),
    "Acres_Gunthas_Annas": (3, (40, 16), "A."),
    "Cwt_qrs_lbs": (3, (4, 28), "cwt."),
    "Candies_Maunds": (2, (20,), "Candies"),
    "Mudies_Hanies": (2, (40,), "Mudies"),
    "Mds_Srs": (2, (40,), "Mds."),
    "Mahm_Pice": (2, (32,), "Mahm."),
    "Acres_Gunthas": (2, (40,), "A."),
    "Bighas_Kathas": (2, (20,), "B."),
}

_CANDY_HEAD = {"candies", "candy", "can", "bahars", "bahar", "bars"}
_MUDY_HEAD = {"mudies", "mudy", "mudis", "mudi", "morays", "moray"}
_HANY_HEAD = {"hanies", "hany", "hanis", "hani"}
_MAUND_HEAD = {"mds", "md", "maunds", "maund"}
_SEER_HEAD = {"srs", "sr", "seers", "seer"}
_CHHATAK_HEAD = {"ch", "chs", "chh", "chhataks", "chhatak", "chataks", "chatak", "chittacks", "chittack"}
_BIGHA_HEAD = {"bighas", "bigha", "big"}
_KATHA_HEAD = {"kathas", "katha", "kat", "cottahs", "cottah"}
_GUNTHA_HEAD = {"gunthas", "guntha", "guntas", "gunta", "ghuntas", "ghunta"}
_RS_HEAD = {"rs", "r", "rupees", "rupee"}
_ANNA_HEAD = {"a", "as", "annas", "anna", "anas", "ana"}


def _match_compound_scheme(norm: list[str], col: int, width: int) -> str | None:
    if col + 3 < width:
        q0, q1, q2, q3 = norm[col], norm[col + 1], norm[col + 2], norm[col + 3]
        if q0 in _RS_HEAD and q1 in _ANNA_HEAD and q2 in {"g", "gandas", "gundas"} and q3 in {"c", "cowries", "kauris"}:
            return "Rs_a_g_c"
        if q0 in {"tons", "ton"} and q1 in {"cwt", "cwts"} and q2 in {"qrs", "qr"} and q3 in {"lbs", "lb"}:
            return "Tons_cwt_qrs_lbs"
    if col + 2 < width:
        t0, t1, t2 = norm[col], norm[col + 1], norm[col + 2]
        if t0 in _RS_HEAD and t1 in _ANNA_HEAD and t2 in {"p", "ps", "pies", "pie"}:
            return "Rs_a_p"
        if (t0, t1, t2) in {("£", "s", "d"), ("l", "s", "d"), ("pounds", "shillings", "pence")}:
            return "GBP_s_d"
        if t0 in {"pagodas", "pag"} and t1 in {"fanams", "fan"} and t2 in {"anas", "annas"}:
            return "Pag_Fan_An"
        if t0 in {"pagodas", "pag"} and t1 in {"fanams", "fan"} and t2 in {"cash", "ca"}:
            return "Pag_Fan_Cash"
        if (
            t0 in {"zer", "xerafins", "xer", "xs"}
            and t1 in {"laris", "lāris", "lari", "lāri"}
            and t2 in {"reis", "rees", "re"}
        ):
            return "Zer_Laris_Reis"
        if t0 in _RS_HEAD and t1 in _ANNA_HEAD and t2 in {"g", "gandas", "gundas"}:
            return "Rs_a_g"
        if t0 in _CANDY_HEAD and t1 in _MAUND_HEAD and t2 in _SEER_HEAD:
            return "Candies_Maunds_Seers"
        if t0 in _MAUND_HEAD and t1 in _SEER_HEAD and t2 in _CHHATAK_HEAD:
            return "Mds_Srs_Ch"
        if (t0 in _BIGHA_HEAD or t0 == "b") and (t1 in _KATHA_HEAD or t1 == "k") and t2 in _CHHATAK_HEAD:
            return "Bighas_Kathas_Ch"
        if (t0 in _BIGHA_HEAD or t0 == "b") and (t1 in _KATHA_HEAD or t1 == "k") and t2 in {"dhurs", "dhur", "d"}:
            return "Bighas_Kathas_Dhurs"
        if (
            t0 in {"acres", "ac"} and t1 in (_GUNTHA_HEAD | {"g"}) or t0 == "a" and t1 in _GUNTHA_HEAD
        ) and t2 in _ANNA_HEAD:
            return "Acres_Gunthas_Annas"
        if t0 in {"cwt", "cwts"} and t1 in {"qrs", "qr", "quarters"} and t2 in {"lbs", "lb"}:
            return "Cwt_qrs_lbs"
    if col + 1 < width:
        p0, p1 = norm[col], norm[col + 1]
        if p0 in _CANDY_HEAD and p1 in _MAUND_HEAD:
            return "Candies_Maunds"
        if p0 in _MUDY_HEAD and p1 in _HANY_HEAD:
            return "Mudies_Hanies"
        if p0 in _MAUND_HEAD and p1 in _SEER_HEAD:
            return "Mds_Srs"
        if p0 in {"mahm", "mahmudis", "mahmūdīs"} and p1 in {"pice", "pices"}:
            return "Mahm_Pice"
        if (p0 in {"acres", "ac"} and p1 in (_GUNTHA_HEAD | {"g"})) or (p0 == "a" and p1 in _GUNTHA_HEAD):
            return "Acres_Gunthas"
        if p0 in _BIGHA_HEAD and p1 in _KATHA_HEAD:
            return "Bighas_Kathas"
    return None


def _detect_currency_subcolumns(header_rows: list[list[str]], width: int) -> list[tuple[int, str]]:
    """Identify pre-decimal colonial currency, weight (`Mds/Srs/Ch`), and land (`Bighas/Kathas/Ch`, `A/G`) groups."""
    found: list[tuple[int, str]] = []
    for hrow in header_rows:
        if len(hrow) != width:
            continue
        norm = [c.strip().lower().rstrip(".") for c in hrow]
        col = 0
        while col + 1 < width:
            scheme = _match_compound_scheme(norm, col, width)
            if scheme is not None:
                found.append((col, scheme))
                col += _COMPOUND_UNIT_SCHEMES[scheme][0]
            else:
                col += 1
    return list(dict.fromkeys(found))


def _validate_compound_subcolumns(
    data_pairs: list[tuple[dict[str, Any], list[str]]],
    totals_block: dict[str, Any],
    totals_cells: list[str],
    start_col: int,
    scheme: str,
) -> tuple[list[ReviewItem], bool]:
    span, bases, label = _COMPOUND_UNIT_SCHEMES[scheme]

    if all(
        not totals_cells[start_col + i].strip() or bool(_EMPTY_CELL_RE.match(totals_cells[start_col + i]))
        for i in range(span)
    ):
        return [], True

    def _to_minor_units(cells: list[str]) -> float | None:
        vals = [parse_colonial_number(cells[start_col + i]) for i in range(span)]
        if any(v is None for v in vals):
            return None
        total = float(vals[0] or 0.0)
        for v_i, base_i in zip(vals[1:], bases):
            total = total * base_i + float(v_i or 0.0)
        return total

    stated_minor = _to_minor_units(totals_cells)
    if stated_minor is None:
        return [], False
    row_minors: list[float] = []
    row_labels: list[str] = []
    for _, cells in data_pairs:
        val = _to_minor_units(cells)
        if val is None:
            return [], False
        row_lbl = next((c.strip() for c in cells if c.strip()), "")
        if _DEDUCT_ROW_LABEL_RE.match(row_lbl):
            val = -abs(val)
        row_minors.append(val)
        row_labels.append(row_lbl)

    judged = {start_col: list(row_minors)}
    contributing = _collapse_subtotals(judged, len(row_minors), row_labels=row_labels)
    actual_minor = sum(row_minors[i] for i in contributing)
    if abs(actual_minor - stated_minor) <= 1.0 + 1e-6:
        return [], True

    def _fmt_minor(total_m: float) -> str:
        sign = "-" if total_m < 0 else ""
        rem = abs(total_m)
        parts: list[str] = []
        for base_i in reversed(bases):
            unit_rem = rem % base_i
            parts.append(_fmt_num(unit_rem))
            rem = int((rem - unit_rem + 1e-9) // base_i)
        parts.append(str(int(rem)))
        parts.reverse()
        return f"{sign}{label} {'-'.join(parts)}"

    return (
        [
            ReviewItem(
                page_number=int(totals_block["page_number"]),
                severity="review",
                category="table_total_mismatch",
                message=(
                    f"Compound {scheme} columns {start_col + 1}..{start_col + span} state a total of "
                    f"{_fmt_minor(stated_minor)}, but the {len(contributing)} contributing rows sum to "
                    f"{_fmt_minor(actual_minor)}."
                ),
                expected_action="Compare compound colonial unit digits against the source scan.",
                validator="table_arithmetic",
                block_id=str(totals_block["block_id"]),
            )
        ],
        True,
    )


def _judge_columns(
    data_rows: list[list[str]],
    totals_cells: list[str],
    totals_block: dict[str, Any],
    page_number: int,
    skip_cols: set[int],
    noun: str,
    collapse: bool = True,
    intensive_cols: set[int] | None = None,
) -> tuple[list[ReviewItem], float]:
    if len(data_rows) < MIN_DATA_ROWS:
        return [], float("inf")
    judged: dict[int, list[float]] = {}
    for col in range(len(totals_cells)):
        if col in skip_cols:
            continue
        if not totals_cells[col].strip() or _EMPTY_CELL_RE.match(totals_cells[col]):
            continue
        if parse_colonial_number(totals_cells[col]) is None:
            continue
        col_vals: list[float] = []
        ok = True
        for row in data_rows:
            v = parse_colonial_number(row[col])
            if v is None:
                ok = False
                break
            row_lbl = next((c.strip() for c in row if c.strip()), "")
            if _DEDUCT_ROW_LABEL_RE.match(row_lbl):
                v = -abs(v)
            col_vals.append(v)
        if ok and len(col_vals) >= MIN_DATA_ROWS:
            judged[col] = col_vals

    if not judged:
        return [], float("inf")

    row_labels = [next((c.strip() for c in r if c.strip()), "") for r in data_rows]
    contributing = (
        _collapse_subtotals(judged, len(data_rows), row_labels=row_labels) if collapse else list(range(len(data_rows)))
    )
    summary_label = next((c.strip() for c in totals_cells if c.strip()), "")
    is_mean_summary_row = bool(_MEAN_SUMMARY_LABEL_RE.match(summary_label))
    # Detect classic Base-100 economic index-number tables (e.g. Base Period = 100 across >=3 regions,
    # with bottom aggregate index row also stated relative to 100 rather than summed to 100*N).
    is_base_100_index_table = len(contributing) >= 3 and any(
        (sb := parse_colonial_number(totals_cells[b_col])) is not None
        and abs(sb - 100.0) < 1e-6
        and all(abs(b_vals[i] - 100.0) < 1e-6 for i in contributing)
        for b_col, b_vals in judged.items()
    )
    eff_intensive = intensive_cols or set()
    items: list[ReviewItem] = []
    misfit = 0.0
    for col, vals in judged.items():
        stated = parse_colonial_number(totals_cells[col])
        if stated is None:
            continue
        actual = sum(vals[i] for i in contributing)
        if abs(actual - stated) < 0.5:
            continue
        if (col in eff_intensive or is_mean_summary_row or is_base_100_index_table) and len(
            contributing
        ) >= MIN_DATA_ROWS:
            c_vals = [vals[i] for i in contributing]
            c_min, c_max = min(c_vals), max(c_vals)
            if c_max > 0 and actual > c_max + 1.0 and (c_min - 0.5) <= stated <= (c_max + 0.5):
                continue
        misfit += abs(actual - stated) / max(abs(stated), 1.0)
        items.append(
            ReviewItem(
                page_number=page_number,
                severity="review",
                category="table_total_mismatch",
                message=(
                    f"Column {col + 1} states total {_fmt_num(stated)} "
                    f"but its {len(contributing)} {noun} sum to {_fmt_num(actual)} "
                    f"(difference {_fmt_num(actual - stated)})."
                ),
                expected_action="Compare column cells and total row against the source scan.",
                validator="table_arithmetic",
                block_id=str(totals_block["block_id"]),
            )
        )
    return items, misfit


def _find_totals_index(rows: list[tuple[dict[str, Any], list[str]]]) -> int | None:
    for idx in range(len(rows) - 1, -1, -1):
        blk, cells = rows[idx]
        if blk.get("table_role") == "total":
            return idx
        first_label = next((c for c in cells if c.strip()), "")
        if _GRAND_TOTAL_LABEL_RE.match(first_label):
            return idx
    for idx in range(len(rows) - 1, -1, -1):
        _, cells = rows[idx]
        first_label = next((c for c in cells if c.strip()), "")
        if _TOTAL_LABEL_RE.match(first_label):
            return idx
    return None


def _breakdown_starts(data_rows: list[list[str]]) -> list[int]:
    starts: list[int] = []
    for idx in range(MIN_DATA_ROWS, len(data_rows) - 1):
        curr_lbl = next((c for c in data_rows[idx] if c.strip()), "")
        prev_lbl = next((c for c in data_rows[idx - 1] if c.strip()), "")
        if _TOTAL_LABEL_RE.match(curr_lbl) and not _TOTAL_LABEL_RE.match(prev_lbl):
            starts.append(idx)
    return starts


def _dedupe_column_items(items: list[ReviewItem]) -> list[ReviewItem]:
    seen_cols: set[str] = set()
    out: list[ReviewItem] = []
    for it in items:
        m = re.match(r"^(Column \d+)\b", it.message)
        key = m.group(1) if m else it.message
        if key in seen_cols:
            continue
        seen_cols.add(key)
        out.append(it)
    return out


def _collapse_subtotals(
    judged: dict[int, list[float]],
    row_count: int,
    *,
    row_labels: list[str] | None = None,
) -> list[int]:
    top: list[int] = []
    open_run: list[int] = []
    for idx in range(row_count):
        lbl = row_labels[idx] if (row_labels and idx < len(row_labels)) else ""
        if _BROUGHT_FORWARD_LABEL_RE.search(lbl) and (top or open_run):
            if not open_run and top and all(abs(vals[top[-1]] - vals[idx]) < 0.5 for vals in judged.values()):
                continue
            prior = [*top, *open_run]
            if all(abs(sum(vals[m] for m in prior) - vals[idx]) < 0.5 for vals in judged.values()):
                top = [idx]
                open_run = []
                continue
        if (
            len(top) >= 2
            and not open_run
            and all(abs(sum(vals[m] for m in top) - vals[idx]) < 0.5 for vals in judged.values())
        ):
            top = [idx]
            continue
        min_run = 1 if _CARRIED_OVER_LABEL_RE.search(lbl) else MIN_DATA_ROWS
        closes = len(open_run) >= min_run and all(
            abs(sum(vals[m] for m in open_run) - vals[idx]) < 0.5 for vals in judged.values()
        )
        if closes:
            top.append(idx)
            open_run = []
        else:
            open_run.append(idx)
    return top + open_run


def _fmt_num(val: float) -> str:
    return str(int(round(val))) if abs(val - round(val)) < 1e-6 else f"{val:.2f}"

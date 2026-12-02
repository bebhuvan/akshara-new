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
from akshara.ir.block_upgrades import upgrade_colonial_table_blocks
from akshara.ir.colonial_numbers import (
    _ASCII_FRACTION_RE,
    _COMPOUND_TRIPLET_RE,
    _EMPTY_CELL_RE,
    _try_ocr_digit_repair,
)
from akshara.ir.colonial_numbers import (
    parse_colonial_number as parse_colonial_number,
)
from akshara.ir.table_grid import (
    MIN_DATA_ROWS,
    _clean_cell_plain_text,
    _is_rectangular_data_group,
    _normalize_group_spacer_and_ditto_cells,
    is_horizontal_spread_pair,
)
from akshara.ir.table_grid import (
    align_header_cells_sequence as align_header_cells_sequence,
)
from akshara.ir.table_grid import (
    detect_horizontal_spread_page_pairs as detect_horizontal_spread_page_pairs,
)
from akshara.ir.table_grid import (
    expand_row_cells as expand_row_cells,
)
from akshara.ir.table_grid import (
    expand_table_grid_2d as expand_table_grid_2d,
)
from akshara.ir.table_grid import (
    group_table_blocks as group_table_blocks,
)
from akshara.ir.table_grid import (
    merge_horizontal_spread_groups as merge_horizontal_spread_groups,
)
from akshara.ir.table_grid import (
    normalize_table_header_colspans as normalize_table_header_colspans,
)
from akshara.ir.table_grid import (
    prune_redundant_rowspan_shadow_cells as prune_redundant_rowspan_shadow_cells,
)
from akshara.ir.types import ReviewItem
from akshara.validation.table_visuals import (
    _render_upright_page_image as _render_upright_page_image,
)
from akshara.validation.table_visuals import (
    detect_table_column_bounds_norm as detect_table_column_bounds_norm,
)
from akshara.validation.table_visuals import (
    render_stitched_column_strip_crop as render_stitched_column_strip_crop,
)
from akshara.validation.tables_subtotals import (
    _COMPOUND_UNIT_SCHEMES,
    _INTENSIVE_COL_HEADER_RE,
    _apply_2d_tomographic_pinpoints,
    _breakdown_starts,
    _dedupe_column_items,
    _detect_currency_subcolumns,
    _find_totals_index,
    _judge_columns,
    _validate_compound_subcolumns,
)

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
        pairs = list(zip(non_empty_full, non_empty_blind, strict=False))
    else:
        pairs = list(zip(norm_full, norm_blind, strict=False))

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
        _body_grid, body_widths, _body_w = expand_table_grid_2d(body_blocks) if body_blocks else ([], [], 0)
        multi_col_body_widths = [w for w in body_widths if w >= 2]
        modal_body_w = max(set(multi_col_body_widths), key=multi_col_body_widths.count) if multi_col_body_widths else 0
        if hdr_blocks and modal_body_w >= 2:
            hdr_blocks = prune_redundant_rowspan_shadow_cells(hdr_blocks, ref_width=modal_body_w)
        _hdr_grid, hdr_widths, hdr_w = (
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
    non_headers = list(zip(body_blocks, expanded_body, strict=False))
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

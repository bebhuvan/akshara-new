"""Subtotal-tier collapsing, multi-section ledger partitioning, breakdown reconciliation,
compound colonial unit columns, and 2D tomographic cell pinpointing for statistical tables.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from akshara.ir.colonial_numbers import (
    _EMPTY_CELL_RE,
    _try_ocr_digit_repair,
    is_unambiguous_euro_decimal_cell,
    parse_colonial_number,
)
from akshara.ir.table_grid import MIN_DATA_ROWS, expand_row_cells, expand_table_grid_2d
from akshara.ir.types import ReviewItem

_GRAND_TOTAL_LABEL_RE = re.compile(r"^\s*(?:(?:grand|general)\s+totals?|totals?)[\s.…–—\-]*$", re.IGNORECASE)
_EXPLICIT_SUPER_TOTAL_RE = re.compile(r"^\s*(?:grand|general)\s+totals?[\s.…–—\-]*$", re.IGNORECASE)
_HISTORICAL_COMPARISON_TOTAL_RE = re.compile(r"^\s*(?:grand\s+)?totals?\s+for\s+\d{4}\b", re.IGNORECASE)
_OPENING_COUNT_TOTAL_RE = re.compile(r"^\s*total\s+number\s+of\b", re.IGNORECASE)
_RESIDUAL_TOTAL_LABEL_RE = re.compile(
    r"^\s*(?:the\s+|net\s+|clear\s+)?(?:profit|loss|loſs|balance|remainder)\b",
    re.IGNORECASE,
)
_OUTLAY_TOTAL_LABEL_RE = re.compile(r"\b(?:outlay|expenditure)\b", re.IGNORECASE)
_REVENUE_ROW_LABEL_RE = re.compile(r"\brevenue\b", re.IGNORECASE)
_TOTAL_LABEL_RE = re.compile(r"^\s*(?:(?:grand|general)\s+|sub-?)?totals?\b", re.IGNORECASE)
_TOTAL_HEADER_RE = re.compile(r"\b(?:grand\s+)?totals?\b", re.IGNORECASE)
_AVERAGES_SUBHEADER_RE = re.compile(r"^\s*(?:averages?|means?)\s*[.:—–\-]*\s*$", re.IGNORECASE)
_CONT_SUBHEADER_RE = re.compile(r"(?:—|--|-|\b)\s*(?:contd?\.?|continued)\s*$", re.IGNORECASE)
_DEC_COL_HEADER_RE = re.compile(r"\bdec\.?(?:\b|$)", re.IGNORECASE)
_INTENSIVE_COL_HEADER_RE = re.compile(
    r"\b(?:percentage|per\s*cent\.?|average|mean|index|ratio|rate\s+per|price\s+per|yield\s+per|proportion|"
    r"per\s+sq(?:uare|\.)\s+(?:mile|kilomet\w*|km)|density|"
    r"per\s+acre|(?:for|of)\s+(?:one|an)\s+(?:acre|mudy)|one\s+(?:acre|mudy)\s+(?:requires|sows)|"
    r"equated\s+to\s+100|shown\s+as\s+100|base\s*=?\s*100)\b|%",
    re.IGNORECASE,
)
_MEAN_SUMMARY_LABEL_RE = re.compile(
    r"^\s*(?:average|rough\s+average|mean|all\s+ages)\b",
    re.IGNORECASE,
)
_CARRIED_OVER_LABEL_RE = re.compile(r"\b(?:carried\s+(?:over|forward)|carry\s+forward)\b", re.IGNORECASE)
_BROUGHT_FORWARD_LABEL_RE = re.compile(r"\b(?:brought\s+(?:forward|over)|amt\.?\s+brought\s+over)\b", re.IGNORECASE)
_DEDUCT_ROW_LABEL_RE = re.compile(r"^\s*(?:deduct|less)\b", re.IGNORECASE)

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


@dataclass(slots=True)
class _ArithmeticSection:
    header_rows: list[list[str]]
    data_pairs: list[tuple[dict[str, Any], list[str]]]
    totals_block: dict[str, Any]
    totals_cells: list[str]
    force_mean_summary: bool = False
    force_mean_cols: frozenset[int] = frozenset()
    has_continued_lead: bool = False
    single_subheader_start: int | None = None


def _first_label(cells: list[str]) -> str:
    return next((c.strip() for c in cells if c.strip()), "")


def _is_total_like_label(lbl: str, *, role: str = "") -> bool:
    if not lbl or _HISTORICAL_COMPARISON_TOTAL_RE.match(lbl):
        return False
    if role == "data" and _OPENING_COUNT_TOTAL_RE.match(lbl):
        return False
    if _CARRIED_OVER_LABEL_RE.search(lbl) or _BROUGHT_FORWARD_LABEL_RE.search(lbl):
        return False
    return bool(_TOTAL_LABEL_RE.match(lbl))


def _detect_decimal_comma_cols(
    header_rows: list[list[str]],
    data_rows: list[list[str]],
    totals_cells: list[str],
    width: int,
) -> set[int]:
    dec_cols: set[int] = set()
    for col in range(width):
        col_cells = [r[col] for r in data_rows if col < len(r)]
        if col < len(totals_cells):
            col_cells.append(totals_cells[col])
        if any(re.search(r"\d[·.]\d", c) for c in col_cells):
            continue
        if any(is_unambiguous_euro_decimal_cell(c) for c in col_cells):
            dec_cols.add(col)
            continue
        has_dec_hdr = any(len(hrow) > col and bool(_DEC_COL_HEADER_RE.search(hrow[col])) for hrow in header_rows)
        if (
            has_dec_hdr
            and any(re.search(r"\d,\d", c) for c in col_cells)
            and not any(c.count(",") >= 2 for c in col_cells)
        ):
            dec_cols.add(col)
    return dec_cols


def _split_chunk_sections(
    header_rows: list[list[str]],
    chunk: list[tuple[dict[str, Any], list[str]]],
) -> list[_ArithmeticSection]:
    if not chunk:
        return []

    def _build_section(slice_rows: list[tuple[dict[str, Any], list[str]]], tot_pos: int) -> _ArithmeticSection | None:
        tot_blk, tot_cells = slice_rows[tot_pos]
        prior = slice_rows[:tot_pos]
        data_pairs: list[tuple[dict[str, Any], list[str]]] = []
        in_avg = False
        avg_cols: set[int] = set()
        has_cont = False
        subhdr_positions: list[int] = []
        for idx, (blk, cells) in enumerate(prior):
            if blk.get("table_role") == "subheader":
                sh_lbl = _first_label(cells)
                if idx == 0 and _CONT_SUBHEADER_RE.search(sh_lbl):
                    has_cont = True
                col_avgs = {c for c, val in enumerate(cells) if _AVERAGES_SUBHEADER_RE.match(val.strip())}
                if cells and _AVERAGES_SUBHEADER_RE.match(cells[0].strip()) and not any(v.strip() for v in cells[1:]):
                    in_avg = True
                    avg_cols.clear()
                elif col_avgs:
                    in_avg = False
                    avg_cols.update(col_avgs)
                elif sh_lbl:
                    in_avg = False
                    avg_cols.clear()
                subhdr_positions.append(len(data_pairs))
                continue
            data_pairs.append((blk, cells))
        if len(data_pairs) < MIN_DATA_ROWS:
            return None
        single_sh = (
            subhdr_positions[0]
            if len(subhdr_positions) == 1
            and subhdr_positions[0] >= 1
            and (len(data_pairs) - subhdr_positions[0]) >= MIN_DATA_ROWS
            and not _EXPLICIT_SUPER_TOTAL_RE.match(_first_label(tot_cells))
            else None
        )
        return _ArithmeticSection(
            header_rows=header_rows,
            data_pairs=data_pairs,
            totals_block=tot_blk,
            totals_cells=tot_cells,
            force_mean_summary=in_avg,
            force_mean_cols=frozenset(avg_cols),
            has_continued_lead=has_cont,
            single_subheader_start=single_sh,
        )

    explicit_totals = [
        i
        for i, (blk, cells) in enumerate(chunk)
        if blk.get("table_role") != "subheader"
        and (
            blk.get("table_role") == "total"
            or (
                _EXPLICIT_SUPER_TOTAL_RE.match(_first_label(cells))
                and not _HISTORICAL_COMPARISON_TOTAL_RE.match(_first_label(cells))
            )
        )
    ]

    if explicit_totals:
        last_t = explicit_totals[-1]
        last_lbl = _first_label(chunk[last_t][1])
        has_consecutive_totals = any(
            explicit_totals[k] == explicit_totals[k - 1] + 1 for k in range(1, len(explicit_totals))
        )
        if _EXPLICIT_SUPER_TOTAL_RE.match(last_lbl) or has_consecutive_totals:
            sec = _build_section(chunk, last_t)
            return [sec] if sec is not None else []
        has_subheaders = any(b.get("table_role") == "subheader" for b, _ in chunk)
        bare_subtotals = (
            [
                i
                for i, (blk, cells) in enumerate(chunk[:last_t])
                if blk.get("table_role") == "subtotal" and _GRAND_TOTAL_LABEL_RE.match(_first_label(cells))
            ]
            if has_subheaders
            else []
        )
        has_sh_after_last_bare = bool(bare_subtotals) and any(
            chunk[k][0].get("table_role") == "subheader" for k in range(bare_subtotals[-1] + 1, last_t)
        )
        split_points = sorted(set(explicit_totals) | (set(bare_subtotals) if has_sh_after_last_bare else set()))
        if len(split_points) == 1:
            sec = _build_section(chunk, last_t)
            return [sec] if sec is not None else []
        out: list[_ArithmeticSection] = []
        start = 0
        for t_idx in split_points:
            sec = _build_section(chunk[start : t_idx + 1], t_idx - start)
            if sec is not None:
                out.append(sec)
            start = t_idx + 1
        return out

    subtotal_idxs = [
        i
        for i, (blk, cells) in enumerate(chunk)
        if blk.get("table_role") != "subheader"
        and _is_total_like_label(_first_label(cells), role=str(blk.get("table_role") or ""))
    ]
    if not subtotal_idxs:
        return []

    # Named group subtotal (`Total, South Africa`) at the end of a page without a Grand Total:
    # scope to its immediately enclosing subheader when one appears after the previous subtotal.
    last_st = subtotal_idxs[-1]
    prev_st = subtotal_idxs[-2] if len(subtotal_idxs) >= 2 else -1
    if chunk[last_st][0].get("table_role") == "subtotal" and not _GRAND_TOTAL_LABEL_RE.match(
        _first_label(chunk[last_st][1])
    ):
        sh_before = [k for k in range(prev_st + 1, last_st) if chunk[k][0].get("table_role") == "subheader"]
        if sh_before:
            seg_start = sh_before[-1]
            sec = _build_section(chunk[seg_start : last_st + 1], last_st - seg_start)
            return [sec] if sec is not None else []

    # Repeated standalone bare `Total` subtotal blocks (e.g. Buchanan crop-rotation tables on pp. 333, 334)
    all_bare_subtotals = all(_GRAND_TOTAL_LABEL_RE.match(_first_label(chunk[i][1])) for i in subtotal_idxs)
    if all_bare_subtotals and len(subtotal_idxs) >= 2 and subtotal_idxs[-1] < len(chunk) - 1:
        out_rep: list[_ArithmeticSection] = []
        start = 0
        for st_i in subtotal_idxs:
            sec = _build_section(chunk[start : st_i + 1], st_i - start)
            if sec is not None:
                out_rep.append(sec)
            start = st_i + 1
        return out_rep

    sec_single = _build_section(chunk, subtotal_idxs[-1])
    return [sec_single] if sec_single is not None else []


def partition_table_arithmetic_sections(group: list[dict[str, Any]], target_w: int) -> list[_ArithmeticSection]:
    """Partition a normalized table group into independent arithmetic sections at mid-table headers and balanced totals."""
    if not group or target_w < 2:
        return []
    top_hdr_blocks: list[dict[str, Any]] = []
    idx = 0
    while idx < len(group) and group[idx].get("table_role") == "header":
        top_hdr_blocks.append(group[idx])
        idx += 1

    sections: list[_ArithmeticSection] = []
    cur_hdr_blocks = list(top_hdr_blocks)
    cur_non_hdr_blocks: list[dict[str, Any]] = []

    def _flush_subtable() -> None:
        if not cur_non_hdr_blocks:
            return
        hdr_src = cur_hdr_blocks or top_hdr_blocks
        hdr_rows = expand_table_grid_2d(hdr_src, target_width=target_w)[0] if hdr_src else []
        exp_rows = expand_table_grid_2d(cur_non_hdr_blocks, target_width=target_w)[0]
        paired = list(zip(cur_non_hdr_blocks, exp_rows, strict=False))
        sections.extend(_split_chunk_sections(hdr_rows, paired))

    while idx < len(group):
        blk = group[idx]
        if blk.get("table_role") == "header":
            # Only flush and split sub-tables when the preceding section explicitly closed with a `total` row;
            # headers following only `subheader` banner rows belong to the active column-header stack.
            if cur_non_hdr_blocks and cur_non_hdr_blocks[-1].get("table_role") == "total":
                _flush_subtable()
                cur_non_hdr_blocks = []
                mid_hdrs: list[dict[str, Any]] = []
                while idx < len(group) and group[idx].get("table_role") == "header":
                    mid_hdrs.append(group[idx])
                    idx += 1
                max_non_empty = max(
                    (sum(1 for c in expand_row_cells(hb) if c.strip()) for hb in mid_hdrs),
                    default=0,
                )
                cur_hdr_blocks = [*top_hdr_blocks, *mid_hdrs] if max_non_empty <= 1 else mid_hdrs
                continue
            if all(b.get("table_role") == "subheader" for b in cur_non_hdr_blocks):
                top_hdr_blocks.append(blk)
            cur_hdr_blocks.append(blk)
            idx += 1
            continue
        cur_non_hdr_blocks.append(blk)
        idx += 1

    _flush_subtable()
    return sections


def validate_arithmetic_section(
    sec: _ArithmeticSection,
    *,
    pinpoint_fn: Callable[..., list[ReviewItem]] | None = None,
) -> list[ReviewItem]:
    items: list[ReviewItem] = []
    header_rows = sec.header_rows
    data_pairs = sec.data_pairs
    totals_block = sec.totals_block
    totals_cells = sec.totals_cells

    width = len(totals_cells)
    if any(len(cells) != width for _, cells in data_pairs):
        return items

    # 1. Detect compound pre-decimal currency, weight, and land-area multi-column groups
    triplet_cols = _detect_currency_subcolumns(header_rows, width, data_pairs=data_pairs, totals_cells=totals_cells)
    covered_subcols: set[int] = set()
    row_is_mean = sec.force_mean_summary or bool(_MEAN_SUMMARY_LABEL_RE.match(_first_label(totals_cells)))
    for start_c, scheme in triplet_cols:
        col_is_mean = (
            row_is_mean
            or (start_c in sec.force_mean_cols)
            or (start_c > 0 and bool(_MEAN_SUMMARY_LABEL_RE.match(totals_cells[start_c - 1].strip())))
        )
        comp_items, comp_ok = _validate_compound_subcolumns(
            data_pairs,
            totals_block,
            totals_cells,
            start_c,
            scheme,
            is_mean_summary=col_is_mean,
        )
        items.extend(comp_items)
        if comp_ok:
            covered_subcols.update(range(start_c, start_c + _COMPOUND_UNIT_SCHEMES[scheme][0]))

    # 2. Localize OCR digit lookalikes (`I,240`, `8o`) in numeric columns BEFORE judging column sums
    data_rows = [list(cells) for _, cells in data_pairs]
    dec_comma_cols = _detect_decimal_comma_cols(header_rows, data_rows, totals_cells, width)
    for col in range(width):
        if col in covered_subcols:
            continue
        is_dec_col = col in dec_comma_cols
        parsed_col = [parse_colonial_number(r[col], decimal_comma=is_dec_col) for r in data_rows]
        totals_is_num = parse_colonial_number(totals_cells[col], decimal_comma=is_dec_col) is not None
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
        if any(
            len(hrow) > col and bool(_INTENSIVE_COL_HEADER_RE.search(re.sub(r"-\s*\n\s*", "", hrow[col])))
            for hrow in header_rows
        )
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
            dec_comma_cols=dec_comma_cols,
            force_mean_summary=sec.force_mean_summary,
            force_mean_cols=sec.force_mean_cols,
        )
    ]

    if sec.single_subheader_start is not None:
        sub_only = _judge_columns(
            data_rows[sec.single_subheader_start :],
            totals_cells,
            totals_block,
            page_num,
            covered_subcols,
            "contributing cells",
            intensive_cols=intensive_cols,
            dec_comma_cols=dec_comma_cols,
            force_mean_summary=sec.force_mean_summary,
            force_mean_cols=sec.force_mean_cols,
        )
        if sub_only[1] == 0.0:
            readings.append(sub_only)
    elif (
        len(data_rows) >= MIN_DATA_ROWS + 1
        and _OUTLAY_TOTAL_LABEL_RE.search(_first_label(totals_cells))
        and _REVENUE_ROW_LABEL_RE.search(_first_label(data_rows[0]))
    ):
        outlay_only = _judge_columns(
            data_rows[1:],
            totals_cells,
            totals_block,
            page_num,
            covered_subcols,
            "contributing cells",
            intensive_cols=intensive_cols,
            dec_comma_cols=dec_comma_cols,
            force_mean_summary=sec.force_mean_summary,
            force_mean_cols=sec.force_mean_cols,
        )
        if outlay_only[1] == 0.0:
            readings.append(outlay_only)

    for b_start in _breakdown_starts(data_rows):
        detail = _judge_columns(
            data_rows[:b_start],
            totals_cells,
            totals_block,
            page_num,
            covered_subcols,
            "contributing cells",
            intensive_cols=intensive_cols,
            dec_comma_cols=dec_comma_cols,
            force_mean_summary=sec.force_mean_summary,
            force_mean_cols=sec.force_mean_cols,
        )
        bd = _judge_columns(
            data_rows[b_start:],
            totals_cells,
            totals_block,
            page_num,
            covered_subcols,
            "breakdown rows",
            collapse=True,
            intensive_cols=intensive_cols,
            dec_comma_cols=dec_comma_cols,
            force_mean_summary=sec.force_mean_summary,
            force_mean_cols=sec.force_mean_cols,
        )
        # When `b_start` closes a `--contd.` carry-over block followed by another detail+subtotal section,
        # `data_rows[:b_start]` is only a cross-page tail rather than an independent full-table sum.
        has_later_detail = any(not _is_total_like_label(_first_label(r)) for r in data_rows[b_start + 1 :])
        if (sec.has_continued_lead or has_later_detail) and bd[1] == 0.0:
            readings.append(bd)
            continue
        merged_items = _dedupe_column_items(bd[0] + detail[0])
        merged_score = (
            min(detail[1], bd[1])
            if (detail[1] < float("inf") and bd[1] < float("inf"))
            else (bd[1] if bd[1] < float("inf") else detail[1])
        )
        readings.append((merged_items, merged_score))

    best_items, _ = min(readings, key=lambda item: (item[1], len(item[0])))
    if pinpoint_fn is not None:
        best_items = pinpoint_fn(best_items, header_rows, data_pairs, data_rows, width, dec_comma_cols=dec_comma_cols)
    items.extend(best_items)
    return items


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
            (t0 in {"acres", "ac"} and t1 in (_GUNTHA_HEAD | {"g"})) or (t0 == "a" and t1 in _GUNTHA_HEAD)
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


def _detect_inline_gbp_subcolumns(
    width: int,
    already_covered: set[int],
    data_pairs: list[tuple[dict[str, Any], list[str]]],
    totals_cells: list[str],
) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    all_rows = [cells for _, cells in data_pairs] + [totals_cells]
    for col in range(1, width - 2):
        if any(c in already_covered for c in (col, col + 1, col + 2)):
            continue
        has_inline_gbp = any("£" in r[col] for r in all_rows) or (
            col == 1 and width == 4 and totals_cells[0].strip().startswith("£")
        )
        if not has_inline_gbp:
            continue
        s_vals = [parse_colonial_number(r[col + 1]) for r in all_rows]
        d_vals = [parse_colonial_number(r[col + 2]) for r in all_rows]
        if any(v is None or v < 0 or v >= 20 for v in s_vals) or any(v is None or v < 0 or v >= 12 for v in d_vals):
            continue
        if any((v or 0.0) > 0 for v in s_vals + d_vals):
            found.append((col, "GBP_s_d"))
    return found


def _detect_currency_subcolumns(
    header_rows: list[list[str]],
    width: int,
    *,
    data_pairs: list[tuple[dict[str, Any], list[str]]] | None = None,
    totals_cells: list[str] | None = None,
) -> list[tuple[int, str]]:
    """Identify pre-decimal colonial currency, weight (`Mds/Srs/Ch`), and land (`Bighas/Kathas/Ch`, `A/G`) groups."""
    found: list[tuple[int, str]] = []
    covered: set[int] = set()
    for hrow in header_rows:
        if len(hrow) != width:
            continue
        norm = [c.strip().lower().rstrip(".") for c in hrow]
        col = 0
        while col + 1 < width:
            scheme = _match_compound_scheme(norm, col, width)
            if scheme is not None:
                span = _COMPOUND_UNIT_SCHEMES[scheme][0]
                found.append((col, scheme))
                covered.update(range(col, col + span))
                col += span
            else:
                col += 1
    if data_pairs and totals_cells is not None:
        found.extend(_detect_inline_gbp_subcolumns(width, covered, data_pairs, totals_cells))
    return list(dict.fromkeys(found))


def _validate_compound_subcolumns(
    data_pairs: list[tuple[dict[str, Any], list[str]]],
    totals_block: dict[str, Any],
    totals_cells: list[str],
    start_col: int,
    scheme: str,
    *,
    is_mean_summary: bool = False,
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
        for v_i, base_i in zip(vals[1:], bases, strict=False):
            total = total * base_i + float(v_i or 0.0)
        return total

    stated_minor = _to_minor_units(totals_cells)
    if stated_minor is None:
        return [], False
    row_minors: list[float] = []
    row_labels: list[str] = []
    row_roles: list[str] = []
    for blk, cells in data_pairs:
        val = _to_minor_units(cells)
        if val is None:
            return [], False
        row_lbl = _first_label(cells)
        if _DEDUCT_ROW_LABEL_RE.match(row_lbl):
            val = -abs(val)
        row_minors.append(val)
        row_labels.append(row_lbl)
        row_roles.append(str(blk.get("table_role") or "data"))

    judged = {start_col: list(row_minors)}
    contributing = _collapse_subtotals(judged, len(row_minors), row_labels=row_labels, row_roles=row_roles)
    actual_minor = sum(row_minors[i] for i in contributing)
    if abs(actual_minor - stated_minor) <= 1.0 + 1e-6:
        return [], True
    if scheme == "GBP_s_d":
        conv_idx = next((i for i, lbl in enumerate(row_labels) if "or £" in lbl.lower()), None)
        if conv_idx is not None and (len(row_minors) - conv_idx) >= MIN_DATA_ROWS:
            sub_m = row_minors[conv_idx:]
            sub_c = _collapse_subtotals(
                {start_col: sub_m},
                len(sub_m),
                row_labels=row_labels[conv_idx:],
                row_roles=row_roles[conv_idx:],
            )
            if abs(sum(sub_m[i] for i in sub_c) - stated_minor) <= 1.0 + 1e-6:
                return [], True
    if _RESIDUAL_TOTAL_LABEL_RE.match(_first_label(totals_cells)):
        nz = [row_minors[i] for i in contributing if abs(row_minors[i]) > 1e-6]
        if len(nz) == 2 and abs(abs(abs(nz[0]) - abs(nz[1])) - abs(stated_minor)) <= 1.0 + 1e-6:
            return [], True
    if is_mean_summary and len(contributing) >= MIN_DATA_ROWS:
        c_vals = [row_minors[i] for i in contributing]
        c_min, c_max = min(c_vals), max(c_vals)
        if c_max > 0 and actual_minor > c_max + 1.0 and (c_min - 1.0) <= stated_minor <= (c_max + 1.0):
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
    dec_comma_cols: set[int] | None = None,
    force_mean_summary: bool = False,
    force_mean_cols: frozenset[int] = frozenset(),
) -> tuple[list[ReviewItem], float]:
    if len(data_rows) < MIN_DATA_ROWS:
        return [], float("inf")
    dec_cols = dec_comma_cols or set()
    judged: dict[int, list[float]] = {}
    first_line_vals: dict[int, list[float | None]] = {}
    for col in range(len(totals_cells)):
        if col in skip_cols:
            continue
        is_dec = col in dec_cols
        if not totals_cells[col].strip() or _EMPTY_CELL_RE.match(totals_cells[col]):
            continue
        if parse_colonial_number(totals_cells[col], decimal_comma=is_dec) is None:
            continue
        if not any(any(ch.isdigit() for ch in r[col]) for r in data_rows):
            continue
        col_vals: list[float] = []
        col_first_lines: list[float | None] = []
        ok = True
        for row in data_rows:
            cell_s = row[col]
            v = parse_colonial_number(cell_s, decimal_comma=is_dec)
            if v is None:
                ok = False
                break
            fl_v: float | None = None
            if "\n" in cell_s:
                lns = [ln.strip() for ln in cell_s.splitlines() if ln.strip()]
                if len(lns) >= 2:
                    fl_v = parse_colonial_number(lns[0], decimal_comma=is_dec)
            row_lbl = _first_label(row)
            if _DEDUCT_ROW_LABEL_RE.match(row_lbl):
                v = -abs(v)
                if fl_v is not None:
                    fl_v = -abs(fl_v)
            col_vals.append(v)
            col_first_lines.append(fl_v)
        if ok and len(col_vals) >= MIN_DATA_ROWS:
            judged[col] = col_vals
            first_line_vals[col] = col_first_lines

    if not judged:
        return [], float("inf")

    eff_intensive = intensive_cols or set()
    row_labels = [_first_label(r) for r in data_rows]
    additive_judged = {c: v for c, v in judged.items() if c not in eff_intensive} or judged
    contributing = (
        _collapse_subtotals(additive_judged, len(data_rows), row_labels=row_labels, first_line_vals=first_line_vals)
        if collapse
        else list(range(len(data_rows)))
    )
    summary_label = _first_label(totals_cells)
    is_mean_summary_row = force_mean_summary or bool(_MEAN_SUMMARY_LABEL_RE.match(summary_label))
    is_residual_row = bool(_RESIDUAL_TOTAL_LABEL_RE.match(summary_label))
    is_base_100_index_table = len(contributing) >= 3 and any(
        (sb := parse_colonial_number(totals_cells[b_col], decimal_comma=(b_col in dec_cols))) is not None
        and abs(sb - 100.0) < 1e-6
        and all(abs(b_vals[i] - 100.0) < 1e-6 for i in contributing)
        for b_col, b_vals in judged.items()
    )
    items: list[ReviewItem] = []
    misfit = 0.0
    for col, vals in judged.items():
        stated = parse_colonial_number(totals_cells[col], decimal_comma=(col in dec_cols))
        if stated is None:
            continue
        actual = sum(vals[i] for i in contributing)
        if abs(actual - stated) < 0.5:
            continue
        if is_residual_row:
            nz_vals = [vals[i] for i in contributing if abs(vals[i]) > 1e-6]
            if len(nz_vals) == 2 and abs(abs(abs(nz_vals[0]) - abs(nz_vals[1])) - abs(stated)) < 0.5:
                continue
        is_mean_col = is_mean_summary_row or col in force_mean_cols
        if (col in eff_intensive or is_mean_col or is_base_100_index_table) and len(contributing) >= MIN_DATA_ROWS:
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


def _breakdown_starts(data_rows: list[list[str]]) -> list[int]:
    starts: list[int] = []
    for idx in range(MIN_DATA_ROWS, len(data_rows) - 1):
        curr_lbl = _first_label(data_rows[idx])
        prev_lbl = _first_label(data_rows[idx - 1])
        if _is_total_like_label(curr_lbl) and not _is_total_like_label(prev_lbl):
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


def _run_matches_target(
    judged: dict[int, list[float]],
    run_indices: list[int],
    target_idx: int,
    first_line_vals: dict[int, list[float | None]] | None = None,
) -> bool:
    for col, vals in judged.items():
        run_sum = sum(vals[m] for m in run_indices)
        if abs(run_sum - vals[target_idx]) < 0.5:
            continue
        fl = (first_line_vals or {}).get(col, [None] * (target_idx + 1))[target_idx]
        if fl is not None and abs(run_sum - fl) < 0.5:
            continue
        return False
    return True


def _collapse_subtotals(
    judged: dict[int, list[float]],
    row_count: int,
    *,
    row_labels: list[str] | None = None,
    row_roles: list[str] | None = None,
    first_line_vals: dict[int, list[float | None]] | None = None,
) -> list[int]:
    top: list[int] = []
    open_run: list[int] = []
    for idx in range(row_count):
        lbl = row_labels[idx] if (row_labels and idx < len(row_labels)) else ""
        role = row_roles[idx] if (row_roles and idx < len(row_roles)) else ""
        if _BROUGHT_FORWARD_LABEL_RE.search(lbl) and (top or open_run):
            if not open_run and top and all(abs(vals[top[-1]] - vals[idx]) < 0.5 for vals in judged.values()):
                continue
            prior = [*top, *open_run]
            if _run_matches_target(judged, prior, idx, first_line_vals):
                top = [idx]
                open_run = []
                continue
        if top:
            prior = [*top, *open_run]
            if len(prior) >= 2 and _run_matches_target(judged, prior, idx, first_line_vals):
                top = [idx]
                open_run = []
                continue
        min_run = 1 if (_CARRIED_OVER_LABEL_RE.search(lbl) or role == "subtotal") else MIN_DATA_ROWS
        if len(open_run) >= min_run and _run_matches_target(judged, open_run, idx, first_line_vals):
            top.append(idx)
            open_run = []
            continue
        # Suffix closure after an unclosed prior subtotal boundary inside `open_run` (e.g. page-top `--contd.`
        # subtotal followed by a self-contained second section with its own subtotal).
        suffix_closed = False
        if len(open_run) > MIN_DATA_ROWS and (_is_total_like_label(lbl) or role == "subtotal"):
            for pos in range(len(open_run) - 1, -1, -1):
                prev_idx = open_run[pos]
                prev_lbl = row_labels[prev_idx] if (row_labels and prev_idx < len(row_labels)) else ""
                prev_role = row_roles[prev_idx] if (row_roles and prev_idx < len(row_roles)) else ""
                if _is_total_like_label(prev_lbl) or prev_role == "subtotal":
                    tail = open_run[pos + 1 :]
                    if len(tail) >= MIN_DATA_ROWS and _run_matches_target(judged, tail, idx, first_line_vals):
                        open_run = [*open_run[: pos + 1], idx]
                        suffix_closed = True
                    break
        if not suffix_closed:
            open_run.append(idx)
    return top + open_run


def _fmt_num(val: float) -> str:
    return str(round(val)) if abs(val - round(val)) < 1e-6 else f"{val:.2f}"


__all__ = [
    "expand_row_cells",
    "partition_table_arithmetic_sections",
    "validate_arithmetic_section",
]

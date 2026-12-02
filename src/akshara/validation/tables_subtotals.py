"""Subtotal-tier collapsing, breakdown reconciliation, compound colonial unit columns,
and 2D tomographic cell pinpointing for statistical table arithmetic validation.
"""

from __future__ import annotations

import re
from typing import Any

from akshara.ir.colonial_numbers import _EMPTY_CELL_RE, parse_colonial_number
from akshara.ir.table_grid import MIN_DATA_ROWS
from akshara.ir.types import ReviewItem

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
        for v_i, base_i in zip(vals[1:], bases, strict=False):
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
    return str(round(val)) if abs(val - round(val)) < 1e-6 else f"{val:.2f}"

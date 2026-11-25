"""Unified 2-page facing spread and multi-panel horizontal foldout table stitching (D2).

Handles both classic 2-page Verso–Recto spreads (including spreads whose col 0 is a serial/count
column and col 1 holds the prose row stub, such as Risley's *People of India* Appendix III) and
3–4-panel horizontal foldouts (such as Etheridge's Bhooj grain-price statement across pp. 40–43),
rejoining gutter-severed headings, captions, subheaders, and split column headers cleanly.

Zone A only: deterministic, geometric/structural, zero book-slug rules.
"""

from __future__ import annotations

import re
from typing import Any

from akshara.compiler.page_furniture import CHAPTER_HEAD_RE
from akshara.core.tags import parse_tagged_text
from akshara.validation.tables import (
    expand_row_cells,
    normalize_table_header_colspans,
    parse_colonial_number,
)

_EMPTY_OR_LEADER_RE = re.compile(r"^[\s.…·\-–—:;,\"”'„]*$")
_LEAD_DASH_NUM_RE = re.compile(r"^[\-–—]\s*\d")
_STOPWORDS_BEFORE_SPACE = frozenset(
    {
        "of",
        "and",
        "in",
        "for",
        "to",
        "by",
        "the",
        "on",
        "at",
        "from",
        "with",
        "or",
        "as",
        "per",
        "into",
        "over",
        "under",
        "many",
        "all",
        "their",
        "its",
        "a",
        "an",
        "is",
        "are",
        "was",
        "were",
    }
)


def _is_prose_stub(text: str) -> bool:
    s = str(text or "").strip()
    if not s or _EMPTY_OR_LEADER_RE.match(s):
        return False
    if parse_colonial_number(s) is not None or _LEAD_DASH_NUM_RE.match(s):
        return False
    return sum(ch.isalpha() for ch in s) >= 2


def _is_numeric_or_leader(text: str) -> bool:
    s = str(text or "").strip()
    if not s or _EMPTY_OR_LEADER_RE.match(s):
        return True
    if parse_colonial_number(s) is not None or _LEAD_DASH_NUM_RE.match(s):
        return True
    return False


def _group_table_blocks_per_page(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group contiguous `table_row` blocks strictly within each individual page."""
    groups: list[dict[str, Any]] = []
    cur_rows: list[dict[str, Any]] = []
    cur_page: int | None = None
    start_idx = 0
    last_idx = 0

    for idx, blk in enumerate(blocks):
        bt = blk.get("type")
        if bt in {"running_header", "folio", "footnote", "margin_note", "scanner_residue", "noise"}:
            continue
        pnum = int(blk["page_number"])
        if bt == "table_row":
            if cur_rows and pnum == cur_page:
                cur_rows.append(blk)
                last_idx = idx
            else:
                if cur_rows and cur_page is not None:
                    groups.append({"page": cur_page, "rows": cur_rows, "start_idx": start_idx, "end_idx": last_idx})
                cur_rows = [blk]
                cur_page = pnum
                start_idx = idx
                last_idx = idx
        else:
            if cur_rows and cur_page is not None:
                groups.append({"page": cur_page, "rows": cur_rows, "start_idx": start_idx, "end_idx": last_idx})
                cur_rows = []
                cur_page = None
    if cur_rows and cur_page is not None:
        groups.append({"page": cur_page, "rows": cur_rows, "start_idx": start_idx, "end_idx": last_idx})
    return groups


def _data_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in rows if r.get("table_role") not in {"header", "subheader"}]


def _is_left_spread_panel(group: dict[str, Any]) -> bool:
    drows = _data_rows(group["rows"])
    if len(drows) < 4:
        return False
    exp = [expand_row_cells(r) for r in drows]
    col0_prose = sum(1 for r in exp if r and _is_prose_stub(r[0]))
    col1_prose = sum(1 for r in exp if len(r) > 1 and _is_prose_stub(r[1]))
    min_req = max(3, int(len(drows) * 0.6))
    return col0_prose >= min_req or col1_prose >= min_req


def _is_continuation_panel(
    left_group: dict[str, Any],
    prev_group: dict[str, Any],
    cand_group: dict[str, Any],
    blocks: list[dict[str, Any]] | None = None,
) -> bool:
    if cand_group["page"] != prev_group["page"] + 1:
        return False
    l_data = [expand_row_cells(r) for r in _data_rows(left_group["rows"])]
    r_data = [expand_row_cells(r) for r in _data_rows(cand_group["rows"])]
    if len(l_data) < 4 or len(r_data) < 4:
        return False

    # Reject if real body narrative intervenes between prev_group and cand_group (allow split caption fragments!)
    if blocks is not None:
        between = blocks[prev_group["end_idx"] + 1 : cand_group["start_idx"]]
        for b in between:
            bt = b.get("type")
            if bt in {"heading", "table_caption", "footnote", "margin_note", "running_header", "folio", "noise"}:
                continue
            if bt == "body":
                bp = str(b.get("plain_text") or "").lstrip()
                if int(b["page_number"]) == cand_group["page"] and (bp.startswith(("-", "‐")) or bp[:1].islower()):
                    continue
            return False

    # Right/continuation panel must have numeric/leader col 0 and NO prose row stubs in col 0 or col 1
    r_col0_num = sum(
        1 for r in r_data if r and (parse_colonial_number(r[0]) is not None or _LEAD_DASH_NUM_RE.match(r[0].strip()))
    )
    r_col0_ok = sum(1 for r in r_data if r and _is_numeric_or_leader(r[0]))
    r_col0_prose = sum(1 for r in r_data if r and _is_prose_stub(r[0]))
    r_col1_prose = sum(1 for r in r_data if len(r) > 1 and _is_prose_stub(r[1]))
    if r_col0_prose > int(len(r_data) * 0.2) or r_col1_prose > int(len(r_data) * 0.2):
        return False
    if r_col0_num < max(3, int(len(r_data) * 0.35)) or r_col0_ok < int(len(r_data) * 0.85):
        return False

    if len(l_data) == len(r_data):
        return True
    l_with_vals = [r for r in l_data if any(c.strip() and not _EMPTY_OR_LEADER_RE.match(c) for c in r[1:])]
    return len(l_with_vals) == len(r_data)


def detect_horizontal_spread_runs(blocks: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Detect all 2-page facing spreads and 3–N-panel horizontal foldout runs inside `blocks`."""
    groups = _group_table_blocks_per_page(blocks)
    if len(groups) < 2:
        return []
    runs: list[list[dict[str, Any]]] = []
    i = 0
    while i < len(groups) - 1:
        left_g = groups[i]
        if _is_left_spread_panel(left_g) and _is_continuation_panel(left_g, left_g, groups[i + 1], blocks):
            run = [left_g, groups[i + 1]]
            j = i + 2
            while j < len(groups) and _is_continuation_panel(left_g, run[-1], groups[j], blocks):
                run.append(groups[j])
                j += 1
            runs.append(run)
            i = j
            continue
        i += 1
    return runs


def detect_horizontal_spread_page_pairs(blocks: list[dict[str, Any]]) -> set[tuple[int, int]]:
    """Return all `(anchor_page, continuation_page)` and adjacent `(p_k, p_{k+1})` pairs across spread runs."""
    pairs: set[tuple[int, int]] = set()
    for run in detect_horizontal_spread_runs(blocks):
        pages = [int(g["page"]) for g in run]
        p0 = pages[0]
        for idx, pk in enumerate(pages[1:], start=1):
            pairs.add((p0, pk))
            pairs.add((pages[idx - 1], pk))
    return pairs


def _join_gutter_text(
    l_tagged: str,
    r_tagged: str,
    l_bbox: Any = None,
    r_bbox: Any = None,
) -> tuple[str, str]:
    """Rejoin a heading, caption, or subheader split across a facing gutter (mid-word vs word-boundary)."""
    _, l_plain, _ = parse_tagged_text(l_tagged)
    _, r_plain, _ = parse_tagged_text(r_tagged)
    l_p = l_plain.strip()
    r_p = r_plain.strip()
    if not l_p:
        ct, cp, _ = parse_tagged_text(r_tagged.strip())
        return ct, cp
    if not r_p:
        ct, cp, _ = parse_tagged_text(l_tagged.strip())
        return ct, cp

    # Deduplicate identical repeated titles (optionally with "(continued)")
    def _norm(s: str) -> str:
        s2 = re.sub(r"\(\s*cont(?:inued|\.?)\s*\)|\bcont(?:inued|\.?)$", "", s, flags=re.I)
        return re.sub(r"\s+", " ", s2).strip(" .,:;—–-").casefold()

    if _norm(r_p) and _norm(r_p) == _norm(l_p):
        ct, cp, _ = parse_tagged_text(l_tagged.strip())
        return ct, cp

    # Decide separator: `""` for mid-word gutter splits (`APPE|NDIX III`, `TURKO-IRA|NIAN TYPE.`), else `" "`.
    l_hit_gutter = isinstance(l_bbox, list) and len(l_bbox) == 4 and int(l_bbox[2]) >= 980
    r_hit_gutter = isinstance(r_bbox, list) and len(r_bbox) == 4 and int(r_bbox[0]) <= 20
    last_words = re.findall(r"[A-Za-z]+$", l_p)
    first_words = re.findall(r"^[A-Za-z]+", r_p)
    l_tok = last_words[-1] if last_words else ""
    r_tok = first_words[0] if first_words else ""
    lw = l_tok.lower()
    rw = r_tok.lower()
    mid_word_case = bool(
        l_tok and r_tok and ((l_tok.isupper() and r_tok.isupper()) or (l_tok[-1].islower() and r_tok.islower()))
    )

    if l_p.endswith(("-", "‐")):
        sep = ""
    elif r_p[:1] in ",.;:)]":
        sep = ""
    elif l_p[-1:] in ".,;:)]" or r_p[:1] in "([":
        sep = " "
    elif lw in _STOPWORDS_BEFORE_SPACE or rw in _STOPWORDS_BEFORE_SPACE:
        sep = " "
    elif l_hit_gutter and r_hit_gutter and mid_word_case:
        sep = ""
    else:
        sep = " "

    # Merge adjacent identical inline tags across the seam (`<i>SUMMARY OF</i>` + `<i>MEASUREMENTS.</i>`)
    lt = l_tagged.strip()
    rt = r_tagged.strip()
    for tag in ("i", "b", "sc"):
        if lt.endswith(f"</{tag}>") and rt.startswith(f"<{tag}>"):
            lt = lt[: -len(f"</{tag}>")]
            rt = rt[len(f"<{tag}>") :]
            break
    ct, cp, _ = parse_tagged_text(f"{lt}{sep}{rt}")
    return ct, cp


def _normalize_panel_cells(blk: dict[str, Any], target_w: int, *, is_recto: bool = False) -> list[dict[str, Any]]:
    blank_c = {"text": "", "plain_text": "", "colspan": 1, "rowspan": 1}
    raw_c = blk.get("cells")
    if isinstance(raw_c, list) and raw_c:
        cur_w = sum(max(1, int(c.get("colspan") or 1)) for c in raw_c)
        if cur_w < target_w:
            if is_recto and target_w - cur_w == 1 and "," in str(raw_c[0].get("plain_text") or ""):
                return [dict(blank_c), *raw_c]
            return [*raw_c, *[dict(blank_c) for _ in range(target_w - cur_w)]]
        return [dict(c) for c in raw_c]
    exp = expand_row_cells(blk)
    if len(exp) < target_w:
        if is_recto and target_w - len(exp) == 1 and exp and "," in exp[0]:
            exp = ["", *exp]
        else:
            exp = [*exp, *["" for _ in range(target_w - len(exp))]]
    return [{"text": s, "plain_text": s, "colspan": 1, "rowspan": 1} for s in exp]


def _should_merge_gutter_header_cells(l_cell: dict[str, Any], r_cell: dict[str, Any]) -> bool:
    """Detect a table super-header cell physically split across a facing gutter (`PR TI` | `OPOR-NS OF EAD.`)."""
    lt = re.sub(r"\s+", " ", str(l_cell.get("plain_text") or "")).strip()
    rt = re.sub(r"\s+", " ", str(r_cell.get("plain_text") or "")).strip()
    if not lt or not rt:
        return False
    if any(ch.isdigit() for ch in lt) or any(ch.isdigit() for ch in rt):
        return False
    if lt.endswith("."):
        return False
    # Short truncated fragment on left (<= 8 letters) paired with a continuation fragment on right
    l_letters = re.sub(r"[^A-Za-z]", "", lt)
    return 1 <= len(l_letters) <= 7 and rt[:1].isalpha()


def _split_headers_and_body(
    rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[tuple[int, dict[str, Any]]], list[dict[str, Any]]]:
    """Split a panel's rows into `(top_headers, positioned_subheaders, data_rows)`."""
    norm_rows = normalize_table_header_colspans(rows)
    top_hdrs: list[dict[str, Any]] = []
    subheaders: list[tuple[int, dict[str, Any]]] = []
    data_rows: list[dict[str, Any]] = []

    seen_data = False
    for r in norm_rows:
        role = str(r.get("table_role") or "data")
        if not seen_data and role == "header":
            top_hdrs.append(r)
        elif role == "subheader":
            # Leading multi-column unit subheader (e.g. `CIVIL DEPT: | | R.`) stays in top_hdrs;
            # 1-text-cell regional group banner (`WESTERN PUN`, `ALUCHISTAN.`) is a positioned body divider.
            non_empty = [c for c in expand_row_cells(r) if c.strip()]
            if not seen_data and len(non_empty) >= 2:
                top_hdrs.append(r)
            else:
                subheaders.append((len(data_rows), r))
        else:
            seen_data = True
            data_rows.append(r)
    return top_hdrs, subheaders, data_rows


def merge_horizontal_spread_run(
    run: list[dict[str, Any]],
    *,
    header_suffix_by_panel_row: dict[tuple[int, int], tuple[str, str]] | None = None,
) -> list[dict[str, Any]] | None:
    """Horizontally merge 2 or more consecutive panels into unified wide `table_row` blocks with `spread_layout`."""
    parsed = [_split_headers_and_body(g["rows"]) for g in run]
    hdr_lists = [p[0] for p in parsed]
    sub_lists = [p[1] for p in parsed]
    data_lists = [p[2] for p in parsed]

    # Legacy 2-panel Rs./£ first-data-row unit-header promotion (famines pp. 312-313)
    if len(run) == 2 and len(hdr_lists[1]) == len(hdr_lists[0]) + 1 and data_lists[0]:
        first_l = expand_row_cells(data_lists[0][0])
        if any(c.strip().rstrip(".") in {"R", "Rs", "£"} for c in first_l[1:]):
            hdr_lists[0] = [*hdr_lists[0], {**data_lists[0][0], "table_role": "subheader"}]
            data_lists[0] = data_lists[0][1:]

    panel_widths = [max((len(expand_row_cells(r)) for r in dl), default=1) for dl in data_lists]
    total_w = sum(panel_widths)
    panel_pages = [int(g["page"]) for g in run]
    spread_layout = {
        "kind": "horizontal_spread",
        "panel_pages": panel_pages,
        "panel_column_widths": panel_widths,
    }
    end_page = panel_pages[-1]

    # Align data rows across panels (exact equal-length OR left-panel group-divider skip on 2-panel spreads)
    n_left = len(data_lists[0])
    all_equal = all(len(dl) == n_left for dl in data_lists[1:])
    left_has_nums: list[bool] | None = None
    if not all_equal:
        if len(run) != 2:
            return None
        left_has_nums = [
            any(c.strip() and not _EMPTY_OR_LEADER_RE.match(c) for c in expand_row_cells(lb)[1:])
            for lb in data_lists[0]
        ]
        if sum(1 for flag in left_has_nums if flag) != len(data_lists[1]):
            return None

    # 1. Bottom-align headers so super-header spanners on panel 0 align above sub-headers on panels 1..k
    max_hdr = max((len(hl) for hl in hdr_lists), default=0)
    stitched: list[dict[str, Any]] = []
    for h_i in range(max_hdr):
        row_cells: list[dict[str, Any]] = []
        extra_bids: list[str] = []
        base_blk: dict[str, Any] | None = None
        for p_idx, hl in enumerate(hdr_lists):
            offset = max_hdr - len(hl)
            if h_i < offset:
                # Top super-header row absent on continuation panel: extend previous panel's rightmost cell if non-empty
                if row_cells and str(row_cells[-1].get("plain_text") or "").strip():
                    row_cells[-1] = {
                        **row_cells[-1],
                        "colspan": int(row_cells[-1].get("colspan") or 1) + panel_widths[p_idx],
                    }
                else:
                    row_cells.append({"text": "", "plain_text": "", "colspan": panel_widths[p_idx], "rowspan": 1})
                if header_suffix_by_panel_row and (p_idx, h_i) in header_suffix_by_panel_row:
                    suf_tt, suf_bid = header_suffix_by_panel_row[(p_idx, h_i)]
                    if row_cells:
                        ct, cp = _join_gutter_text(str(row_cells[-1].get("text") or ""), suf_tt)
                        row_cells[-1] = {**row_cells[-1], "text": ct, "plain_text": cp}
                    extra_bids.append(suf_bid)
                continue

            hb = hl[h_i - offset]
            if base_blk is None:
                base_blk = hb
            else:
                extra_bids.append(str(hb["block_id"]))
            p_cells = _normalize_panel_cells(hb, panel_widths[p_idx], is_recto=(p_idx > 0))
            if p_idx > 0 and row_cells and p_cells and _should_merge_gutter_header_cells(row_cells[-1], p_cells[0]):
                l_last = row_cells[-1]
                r_first = p_cells[0]
                ct, cp = _join_gutter_text(str(l_last.get("text") or ""), str(r_first.get("text") or ""))
                row_cells[-1] = {
                    **l_last,
                    "text": ct,
                    "plain_text": cp,
                    "colspan": int(l_last.get("colspan") or 1) + int(r_first.get("colspan") or 1),
                }
                row_cells.extend(p_cells[1:])
            else:
                row_cells.extend(p_cells)

        if base_blk is None:
            continue
        row_out: dict[str, Any] = {
            **base_blk,
            "table_role": base_blk.get("table_role") or "header",
            "cells": row_cells,
            "end_page": end_page,
            "spread_layout": spread_layout,
        }
        if len(extra_bids) == 1:
            row_out["right_block_id"] = extra_bids[0]
        elif len(extra_bids) > 1:
            row_out["right_block_ids"] = extra_bids
        stitched.append(row_out)

    # Index positioned body subheaders by data-row position
    subs_by_pos: dict[int, list[tuple[int, dict[str, Any]]]] = {}
    for p_idx, sl in enumerate(sub_lists):
        for pos, sb in sl:
            subs_by_pos.setdefault(pos, []).append((p_idx, sb))

    def _emit_subheaders_at(pos: int) -> None:
        entries = subs_by_pos.get(pos)
        if not entries:
            return
        entries.sort(key=lambda t: t[0])
        base_sb = entries[0][1]
        parts_tagged = [
            " ".join(
                str(c.get("text") or "").strip()
                for c in (sb.get("cells") or [])
                if str(c.get("plain_text") or "").strip()
            )
            or str(sb.get("tagged_text") or "").strip()
            for _, sb in entries
        ]
        cur_t = parts_tagged[0]
        cur_bb = entries[0][1].get("bbox")
        for idx_s in range(1, len(entries)):
            cur_t, _ = _join_gutter_text(cur_t, parts_tagged[idx_s], cur_bb, entries[idx_s][1].get("bbox"))
            cur_bb = entries[idx_s][1].get("bbox")
        ct, cp, _ = parse_tagged_text(cur_t)
        extra_s = [str(sb["block_id"]) for _, sb in entries[1:]]
        sub_out: dict[str, Any] = {
            **base_sb,
            "page_number": panel_pages[0],
            "end_page": end_page,
            "table_role": "subheader",
            "cells": [{"text": ct, "plain_text": cp, "colspan": total_w, "rowspan": 1}],
            "spread_layout": spread_layout,
        }
        if len(extra_s) == 1:
            sub_out["right_block_id"] = extra_s[0]
        elif len(extra_s) > 1:
            sub_out["right_block_ids"] = extra_s
        stitched.append(sub_out)

    # 2. Stitch data rows across all panels
    if all_equal:
        for r_i in range(n_left):
            _emit_subheaders_at(r_i)
            lb = data_lists[0][r_i]
            comb = list(_normalize_panel_cells(lb, panel_widths[0], is_recto=False))
            extra_r: list[str] = []
            for p_idx in range(1, len(run)):
                rb = data_lists[p_idx][r_i]
                comb.extend(_normalize_panel_cells(rb, panel_widths[p_idx], is_recto=True))
                extra_r.append(str(rb["block_id"]))
            row_out = {
                **lb,
                "cells": comb,
                "end_page": end_page,
                "left_width": panel_widths[0],
                "spread_layout": spread_layout,
            }
            if len(extra_r) == 1:
                row_out["right_block_id"] = extra_r[0]
            elif len(extra_r) > 1:
                row_out["right_block_ids"] = extra_r
            stitched.append(row_out)
        _emit_subheaders_at(n_left)
        return stitched

    # 2-panel divider-aligned merge (left panel has extra group-label rows with no right values)
    assert left_has_nums is not None
    r_iter = iter(data_lists[1])
    empty_right = [{"text": "", "plain_text": "", "colspan": 1, "rowspan": 1} for _ in range(panel_widths[1])]
    for r_i, (lb, has_num) in enumerate(zip(data_lists[0], left_has_nums)):
        _emit_subheaders_at(r_i)
        if has_num:
            rb = next(r_iter)
            comb = [
                *_normalize_panel_cells(lb, panel_widths[0], is_recto=False),
                *_normalize_panel_cells(rb, panel_widths[1], is_recto=True),
            ]
            stitched.append(
                {
                    **lb,
                    "cells": comb,
                    "end_page": end_page,
                    "right_block_id": rb["block_id"],
                    "left_width": panel_widths[0],
                    "spread_layout": spread_layout,
                }
            )
        else:
            comb = [*_normalize_panel_cells(lb, panel_widths[0], is_recto=False), *empty_right]
            stitched.append(
                {
                    **lb,
                    "cells": comb,
                    "end_page": end_page,
                    "right_block_id": None,
                    "left_width": panel_widths[0],
                    "spread_layout": spread_layout,
                }
            )
    return stitched


def stitch_section_horizontal_spreads(
    sec_blocks: list[dict[str, Any]],
    *,
    all_corrected_blocks: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Replace 2-page facing spreads and multi-panel horizontal foldouts with unified wide rows,
    rejoining facing gutter-split headings, captions, and foldout header continuations.
    """
    runs = detect_horizontal_spread_runs(sec_blocks)
    if not runs:
        return sec_blocks

    # Index gutter-touching `running_header` blocks by page so an orphaned facing heading half (`APPE` | `NDIX III`)
    # can rejoin cleanly into `APPENDIX III`.
    gutter_rh_by_page: dict[int, list[dict[str, Any]]] = {}
    for blk in all_corrected_blocks or []:
        if blk.get("type") != "running_header":
            continue
        bb = blk.get("bbox") or []
        if len(bb) == 4 and (int(bb[0]) <= 30 or int(bb[2]) >= 970):
            gutter_rh_by_page.setdefault(int(blk["page_number"]), []).append(blk)

    consumed_ids: set[str] = set()
    replacements_by_first_id: dict[str, list[dict[str, Any]]] = {}
    block_updates: dict[str, dict[str, Any]] = {}

    for run in runs:
        p0 = int(run[0]["page"])
        left_start_idx = int(run[0]["start_idx"])
        left_hdr0_y0 = int(((run[0]["rows"][0].get("bbox") or [0, 0, 0, 0])[1]))

        # Collect pre-table titles on p0 immediately preceding run[0]
        left_titles: list[dict[str, Any]] = []
        idx_k = left_start_idx - 1
        while idx_k >= 0 and int(sec_blocks[idx_k]["page_number"]) == p0:
            b = sec_blocks[idx_k]
            if b.get("type") in {"heading", "table_caption"}:
                left_titles.append(b)
                idx_k -= 1
            elif b.get("type") in {"footnote", "margin_note"}:
                idx_k -= 1
            else:
                break
        left_titles.reverse()

        header_suffix_by_panel_row: dict[tuple[int, int], tuple[str, str]] = {}

        # Match & consume facing titles / split captions on every continuation panel p_j
        for p_idx in range(1, len(run)):
            pj = int(run[p_idx]["page"])
            r_start_idx = int(run[p_idx]["start_idx"])
            right_titles: list[dict[str, Any]] = []
            idx_r = r_start_idx - 1
            while idx_r >= 0 and int(sec_blocks[idx_r]["page_number"]) == pj:
                b = sec_blocks[idx_r]
                bt = b.get("type")
                if bt in {"heading", "table_caption"}:
                    right_titles.append(b)
                    idx_r -= 1
                elif bt == "body":
                    bp = str(b.get("plain_text") or "").lstrip()
                    if bp.startswith(("-", "‐")) or bp[:1].islower():
                        right_titles.append(b)
                        idx_r -= 1
                        continue
                    break
                elif bt in {"footnote", "margin_note"}:
                    idx_r -= 1
                else:
                    break
            right_titles.reverse()
            right_hdr0_y0 = int(((run[p_idx]["rows"][0].get("bbox") or [0, 0, 0, 0])[1]))
            # Include facing gutter running_header blocks in optimal relative-y pairing so an orphaned
            # top banner (`APPE` | `NDIX III`) never steals the second heading (`MEASUREMENTS.`).
            right_pool: list[tuple[dict[str, Any], bool]] = [(rb, False) for rb in right_titles]
            for rh in gutter_rh_by_page.get(pj, []):
                rbb = rh.get("bbox") or []
                if len(rbb) == 4 and int(rbb[0]) <= 30 and int(rbb[1]) < right_hdr0_y0:
                    right_pool.append((rh, True))

            # First handle foldout table-header continuation captions sitting at panel 0's header band
            remaining_right: list[tuple[dict[str, Any], bool]] = []
            for rb, is_rh in right_pool:
                rbb = rb.get("bbox") or [0, 0, 0, 0]
                ry0 = int(rbb[1]) if len(rbb) == 4 else 0
                if (
                    not is_rh
                    and rb.get("type") == "table_caption"
                    and abs(ry0 - left_hdr0_y0) <= 25
                    and len(run[p_idx]["rows"]) > 0
                    and len(_split_headers_and_body(run[p_idx]["rows"])[0])
                    < len(_split_headers_and_body(run[0]["rows"])[0])
                ):
                    header_suffix_by_panel_row[(p_idx, 0)] = (str(rb.get("tagged_text") or ""), str(rb["block_id"]))
                    consumed_ids.add(str(rb["block_id"]))
                else:
                    remaining_right.append((rb, is_rh))

            # Sort remaining_right top-to-bottom and compute optimal order-preserving 1-to-1 alignment
            # (maximizing matched title pairs, tie-breaking by minimum total relative-y distance).
            remaining_right.sort(key=lambda item: int((item[0].get("bbox") or [0, 0, 0, 0])[1]))
            max_dy = 65 if len(run) > 2 else 45

            def _pair_cost(li: int, ri_idx: int) -> int | None:
                lb = left_titles[li]
                rb, is_rh = remaining_right[ri_idx]
                if (
                    CHAPTER_HEAD_RE.match(str(lb.get("plain_text") or ""))
                    and len(str(lb.get("plain_text") or "").strip()) > 6
                ):
                    return None
                lbb = lb.get("bbox") or [0, 0, 0, 0]
                rbb = rb.get("bbox") or [0, 0, 0, 0]
                rel_ly = (int(lbb[1]) if len(lbb) == 4 else 0) - left_hdr0_y0
                rel_ry = (int(rbb[1]) if len(rbb) == 4 else 0) - right_hdr0_y0
                dy = abs(rel_ly - rel_ry)
                if dy > max_dy:
                    return None
                if is_rh:
                    l_at_gutter = len(lbb) == 4 and int(lbb[2]) >= 970
                    return dy if (l_at_gutter and lb.get("type") == "heading") else None
                same_kind = (
                    lb.get("type") == rb.get("type")
                    or (lb.get("type") == "table_caption" and rb.get("type") == "body")
                    or (
                        lb.get("type") in {"heading", "table_caption"}
                        and rb.get("type") in {"heading", "table_caption"}
                    )
                )
                return dy if same_kind else None

            n_l, n_r = len(left_titles), len(remaining_right)
            # dp[i][j] = (matched_count, -total_cost, list_of_(li, ri)) for prefixes [:i], [:j]
            dp: list[list[tuple[int, int, list[tuple[int, int]]]]] = [
                [(0, 0, []) for _ in range(n_r + 1)] for _ in range(n_l + 1)
            ]
            for i_l in range(1, n_l + 1):
                for j_r in range(1, n_r + 1):
                    best = dp[i_l - 1][j_r]
                    if dp[i_l][j_r - 1][:2] > best[:2]:
                        best = dp[i_l][j_r - 1]
                    c_pair = _pair_cost(i_l - 1, j_r - 1)
                    if c_pair is not None:
                        prev_m, prev_neg, prev_list = dp[i_l - 1][j_r - 1]
                        cand = (prev_m + 1, prev_neg - c_pair, [*prev_list, (i_l - 1, j_r - 1)])
                        if cand[:2] > best[:2]:
                            best = cand
                    dp[i_l][j_r] = best

            matched_pairs = dp[n_l][n_r][2]
            used_left: set[int] = set()
            used_right: set[int] = set()
            for li, ri_idx in matched_pairs:
                used_left.add(li)
                used_right.add(ri_idx)
                lb = left_titles[li]
                rb, is_rh = remaining_right[ri_idx]
                lbid = str(lb["block_id"])
                prev_upd = block_updates.get(lbid, lb)
                ct, cp = _join_gutter_text(
                    str(prev_upd.get("tagged_text") or prev_upd.get("plain_text") or ""),
                    str(rb.get("tagged_text") or rb.get("plain_text") or ""),
                    prev_upd.get("bbox"),
                    rb.get("bbox"),
                )
                upd = {**prev_upd, "tagged_text": ct, "plain_text": cp}
                if not is_rh:
                    extra_ids = list(prev_upd.get("right_block_ids") or [])
                    if prev_upd.get("right_block_id") and prev_upd["right_block_id"] not in extra_ids:
                        extra_ids.append(str(prev_upd["right_block_id"]))
                    extra_ids.append(str(rb["block_id"]))
                    if len(extra_ids) == 1:
                        upd["right_block_id"] = extra_ids[0]
                    else:
                        upd.pop("right_block_id", None)
                        upd["right_block_ids"] = extra_ids
                    consumed_ids.add(str(rb["block_id"]))
                block_updates[lbid] = upd

            # Complete orphaned right gutter headings (`DIX III`) with facing verso gutter `running_header` (`APPEN`)
            for ri_idx, (rb, is_rh) in enumerate(remaining_right):
                if is_rh or ri_idx in used_right:
                    continue
                rbb = rb.get("bbox") or []
                if len(rbb) == 4 and int(rbb[0]) <= 30:
                    rel_ry = int(rbb[1]) - right_hdr0_y0
                    lh_cands = [
                        lh
                        for lh in gutter_rh_by_page.get(p0, [])
                        if int((lh.get("bbox") or [0, 0, 0, 0])[2]) >= 970
                        and abs((int(lh["bbox"][1]) - left_hdr0_y0) - rel_ry) <= 35
                    ]
                    if lh_cands:
                        lh = min(lh_cands, key=lambda r: abs((int(r["bbox"][1]) - left_hdr0_y0) - rel_ry))
                        rbid = str(rb["block_id"])
                        ct, cp = _join_gutter_text(
                            str(lh.get("tagged_text") or ""),
                            str(rb.get("tagged_text") or ""),
                            lh.get("bbox"),
                            rb.get("bbox"),
                        )
                        block_updates[rbid] = {**rb, "tagged_text": ct, "plain_text": cp}

        stitched = merge_horizontal_spread_run(run, header_suffix_by_panel_row=header_suffix_by_panel_row)
        if stitched is None:
            continue
        first_id = str(run[0]["rows"][0]["block_id"])
        replacements_by_first_id[first_id] = stitched
        for b in run[0]["rows"][1:]:
            consumed_ids.add(str(b["block_id"]))
        for g in run[1:]:
            for b in g["rows"]:
                consumed_ids.add(str(b["block_id"]))

    if not replacements_by_first_id and not consumed_ids and not block_updates:
        return sec_blocks

    out: list[dict[str, Any]] = []
    for blk in sec_blocks:
        bid = str(blk["block_id"])
        if bid in consumed_ids:
            continue
        if bid in block_updates:
            out.append(block_updates[bid])
            continue
        if bid in replacements_by_first_id:
            out.extend(replacements_by_first_id[bid])
            continue
        out.append(blk)
    return out

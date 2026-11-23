"""BookAST table assembly helpers: two-page spread stitching, spacer-column cleanup, header colspans.

Split out of `book_ast.py` under the DECISIONS.md D52 size ratchet.
"""

from __future__ import annotations

import re
from typing import Any

from akshara.compiler.page_furniture import CHAPTER_HEAD_RE
from akshara.core.tags import parse_tagged_text
from akshara.validation.tables import (
    align_header_cells_sequence,
    group_table_blocks,
    is_horizontal_spread_pair,
    merge_horizontal_spread_groups,
    prune_redundant_rowspan_shadow_cells,
)


def stitch_section_horizontal_spreads(sec_blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Replace 2-page Verso–Recto horizontal spread table halves in `sec_blocks` with unified wide rows,
    and join facing split headings immediately above the spread (`Pensions` + `in India.` -> `Pensions in India.`).
    """
    groups = group_table_blocks(sec_blocks)
    if len(groups) < 2:
        return sec_blocks

    consumed_ids: set[str] = set()
    replacements_by_first_id: dict[str, list[dict[str, Any]]] = {}
    heading_merges: dict[str, tuple[str, str, str]] = {}

    idx_by_id = {b["block_id"]: i for i, b in enumerate(sec_blocks)}

    g_i = 0
    while g_i < len(groups) - 1:
        g_left = groups[g_i]
        g_right = groups[g_i + 1]
        if is_horizontal_spread_pair(g_left, g_right):
            stitched = merge_horizontal_spread_groups(g_left, g_right)
            if stitched is not None:
                p_right = int(g_right[0]["page_number"])
                stitched_marked = [{**r, "end_page": p_right} for r in stitched]
                first_id = g_left[0]["block_id"]
                replacements_by_first_id[first_id] = stitched_marked
                for b in g_left[1:]:
                    consumed_ids.add(b["block_id"])
                for b in g_right:
                    consumed_ids.add(b["block_id"])

                # Check if the blocks immediately preceding `g_left` and `g_right` are split spread headings
                li = idx_by_id.get(g_left[0]["block_id"], 0)
                ri = idx_by_id.get(g_right[0]["block_id"], 0)
                if li > 0 and ri > 0:
                    lh = sec_blocks[li - 1]
                    rh = sec_blocks[ri - 1]
                    # A title split across the spread ("Pensions" | "in India."), typed as headings or table titles.
                    if (
                        lh.get("type") in {"heading", "table_caption"}
                        and rh.get("type") == lh.get("type")
                        and int(lh["page_number"]) == int(g_left[0]["page_number"])
                        and int(rh["page_number"]) == p_right
                        and not CHAPTER_HEAD_RE.match(lh["plain_text"])
                    ):
                        l_plain = lh["plain_text"].strip()
                        r_plain = rh["plain_text"].strip()
                        if not l_plain or not r_plain:
                            g_i += 2
                            continue
                        sep = "" if l_plain.endswith(("-", "‐")) else " "
                        # Join the tagged text: italics and <unclear> marks are part of the reading (D4).
                        l_tagged = str(lh.get("tagged_text") or l_plain).strip()
                        r_tagged = str(rh.get("tagged_text") or r_plain).strip()
                        # Both pages may print the whole title (optionally with "continued"): keep it once.
                        norm_l = (
                            re.sub(
                                r"\s+",
                                " ",
                                re.sub(r"\(\s*cont(?:inued|\.?)\s*\)|\bcont(?:inued|\.?)$", "", l_plain, flags=re.I),
                            )
                            .strip(" .,:;—–-")
                            .casefold()
                        )
                        norm_r = (
                            re.sub(
                                r"\s+",
                                " ",
                                re.sub(r"\(\s*cont(?:inued|\.?)\s*\)|\bcont(?:inued|\.?)$", "", r_plain, flags=re.I),
                            )
                            .strip(" .,:;—–-")
                            .casefold()
                        )
                        same = bool(norm_r) and norm_r == norm_l
                        ct, cp, _ = parse_tagged_text(l_tagged if same else f"{l_tagged}{sep}{r_tagged}")
                        heading_merges[lh["block_id"]] = (ct, cp, rh["block_id"])
                        consumed_ids.add(rh["block_id"])

                g_i += 2
                continue
        g_i += 1

    if not replacements_by_first_id and not consumed_ids:
        return sec_blocks

    out: list[dict[str, Any]] = []
    for blk in sec_blocks:
        bid = blk["block_id"]
        if bid in consumed_ids:
            continue
        if bid in heading_merges:
            ct, cp, right_id = heading_merges[bid]
            out.append({**blk, "tagged_text": ct, "plain_text": cp, "right_block_id": right_id})
            continue
        if bid in replacements_by_first_id:
            out.extend(replacements_by_first_id[bid])
            continue
        out.append(blk)
    return out


_SPACER_DOTS_ONLY_RE = re.compile(r"^[\s.…·]*$")
_SPACER_LEADER_OR_DASH_ONLY_RE = re.compile(r"^[\s.…·\-–—]*$")
_DITTO_CELL_ONLY_RE = re.compile(r'^(?:[„"”\'\u201c\u201d\u201e]{1,2}|do\.?)$', re.IGNORECASE)


def normalize_ast_table_columns(table_node: dict[str, Any]) -> None:
    """Collapse pure leader-dot/hyphen spacer columns (`...`, `-`), prune redundant empty `rowspan` shadow
    placeholders, and merge split trailing ditto marks (`5` | `”` -> `5 ”`) on colonial statistical statements.
    """
    hrows = table_node.get("header_rows") or []
    brows = table_node.get("body_rows") or []
    if not hrows or not brows:
        return

    b_width = max(sum(max(1, int(c.get("colspan") or 1)) for c in r.get("cells") or []) for r in brows)
    hrows = prune_redundant_rowspan_shadow_cells(hrows, ref_width=b_width)
    table_node["header_rows"] = hrows

    # 0. Drop uniform-width pure leader-hyphen/dot separator columns (e.g. HMSO `Year. | — | Chests | Year. | — | Chests`)
    h_width = max(sum(max(1, int(c.get("colspan") or 1)) for c in r.get("cells") or []) for r in hrows)
    if (
        h_width == b_width
        and h_width >= 3
        and all(
            len(r.get("cells") or []) == h_width and all(int(c.get("colspan") or 1) == 1 for c in r["cells"])
            for r in hrows + brows
        )
    ):
        drop_cols = {
            col_i
            for col_i in range(1, h_width - 1)
            if all(
                _SPACER_LEADER_OR_DASH_ONLY_RE.match(str(r["cells"][col_i].get("plain_text") or ""))
                for r in hrows + brows
            )
        }
        if drop_cols and h_width - len(drop_cols) >= 2:
            for r in hrows + brows:
                r["cells"] = [c for idx_c, c in enumerate(r["cells"]) if idx_c not in drop_cols]
            table_node["column_count"] = h_width - len(drop_cols)
            return

    if h_width < 2 or b_width <= h_width:
        return

    # 1. If every body row has a pure leader-dot spacer at col index 1 (`1854 | ... | 478,258 „`), drop that spacer
    if all(
        len(r.get("cells") or []) > h_width
        and int((r["cells"][1]).get("colspan") or 1) == 1
        and bool(_SPACER_DOTS_ONLY_RE.match(str(r["cells"][1].get("plain_text") or "")))
        and any(not _SPACER_DOTS_ONLY_RE.match(str(c.get("plain_text") or "")) for c in r["cells"][2:])
        for r in brows
    ):
        for r in brows:
            r["cells"] = [r["cells"][0], *r["cells"][2:]]

    # 2. Merge adjacent `(value, standalone_ditto)` pairs (`['5', '”']` -> `['5 ”']`) when row still exceeds `h_width`
    for r in brows:
        cells = list(r.get("cells") or [])
        while len(cells) > h_width and len(cells) >= 2:
            merged_any = False
            for idx in range(len(cells) - 1, 0, -1):
                c_prev = cells[idx - 1]
                c_cur = cells[idx]
                cur_plain = str(c_cur.get("plain_text") or "").strip()
                prev_plain = str(c_prev.get("plain_text") or "").strip()
                if (
                    int(c_prev.get("colspan") or 1) == 1
                    and int(c_cur.get("colspan") or 1) == 1
                    and _DITTO_CELL_ONLY_RE.match(cur_plain)
                    and prev_plain
                    and not _SPACER_DOTS_ONLY_RE.match(prev_plain)
                ):
                    new_tagged = f"{str(c_prev.get('tagged_text') or '').strip()} {str(c_cur.get('tagged_text') or '').strip()}".strip()
                    new_plain = f"{prev_plain} {cur_plain}".strip()
                    cells[idx - 1 : idx + 1] = [
                        {
                            **c_prev,
                            "tagged_text": new_tagged,
                            "plain_text": new_plain,
                        }
                    ]
                    merged_any = True
                    break
            if not merged_any:
                break
        r["cells"] = cells

    all_rows = hrows + brows
    table_node["column_count"] = max(
        sum(max(1, int(c.get("colspan") or 1)) for c in r.get("cells") or []) for r in all_rows
    )


def apply_ast_header_colspans(table_node: dict[str, Any]) -> None:
    """Ensure `BookAST` table `header_rows` carry blank-stub alignment, inferred `colspan` (`k >= 2`),
    and `rowspan=2` over shared subcolumns, clamp `<thead>` `rowspan` overflows, and align 1-cell
    body subheaders and unlabelled numeric totals cleanly.
    """
    target_w = int(table_node.get("column_count") or 1)
    hrows = table_node.get("header_rows") or []
    brows = table_node.get("body_rows") or []
    blank_stub = {"tagged_text": "", "plain_text": "", "colspan": 1, "rowspan": 1, "align": "left"}

    if target_w >= 2 and brows:
        data_rows = [r.get("cells") or [] for r in brows if r.get("role") not in {"subheader", "total", "subtotal"}]
        stub_col0_non_num = bool(
            data_rows and sum(1 for r in data_rows if r and r[0].get("align") != "right") * 2 >= len(data_rows)
        )
        for r in brows:
            rcells = r.get("cells") or []
            role = r.get("role")
            if role == "subheader" and len(rcells) == 1 and int(rcells[0].get("colspan") or 1) == 1:
                r["cells"] = [{**rcells[0], "colspan": target_w}]
            elif (
                role in {"total", "subtotal"}
                and len(rcells) == 1
                and int(rcells[0].get("colspan") or 1) == 1
                and rcells[0].get("align") == "right"
                and stub_col0_non_num
            ):
                r["cells"] = [dict(blank_stub) for _ in range(target_w - 1)] + list(rcells)

    if not hrows:
        return
    # Clamp any `<thead>` cell rowspan so it never spills across `</thead>` into `<tbody>`
    for h_i, hr in enumerate(hrows):
        max_rs = max(1, len(hrows) - h_i)
        for c in hr.get("cells") or []:
            if int(c.get("rowspan") or 1) > max_rs:
                c["rowspan"] = max_rs

    if target_w < 3:
        return

    aligned_lists, changed = align_header_cells_sequence(
        [list(r.get("cells") or []) for r in hrows],
        [list(r.get("cells") or []) for r in brows],
        target_w,
        blank_cell_factory=lambda: dict(blank_stub),
    )
    if changed:
        for hrow, new_cells in zip(hrows, aligned_lists):
            hrow["cells"] = new_cells

    if len(hrows) >= 2:
        has_left_stub = any(
            (r.get("cells") or [])
            and str(r["cells"][0].get("plain_text") or "").strip()
            and int(r["cells"][0].get("colspan") or 1) == 1
            for r in hrows
        )
        active_rowspans: dict[int, int] = {}
        for h_idx, hrow in enumerate(hrows):
            cells = hrow.get("cells") or []
            occupied_cols = {col for col, rem in active_rowspans.items() if rem > 0}
            eff_target_w = target_w - len(occupied_cols)
            col0_occupied = 0 in occupied_cols
            curr_w = sum(max(1, int(c.get("colspan") or 1)) for c in cells)
            if (
                curr_w != eff_target_w
                and len(cells) >= 2
                and eff_target_w >= 2
                and all(int(c.get("colspan") or 1) == 1 for c in cells)
            ):
                if not col0_occupied and len(cells) == 2 and not str(cells[0].get("plain_text") or "").strip():
                    hrow["cells"] = [cells[0], {**cells[1], "colspan": eff_target_w - 1}]
                elif (
                    h_idx > 0
                    and not col0_occupied
                    and has_left_stub
                    and len(cells) == eff_target_w - 1
                    and str(cells[0].get("plain_text") or "").strip()
                ):
                    hrow["cells"] = [dict(blank_stub), *cells]

            next_rowspans: dict[int, int] = {col: rem - 1 for col, rem in active_rowspans.items() if rem > 1}
            col_cursor = 0
            for c in hrow.get("cells") or []:
                while col_cursor in occupied_cols:
                    col_cursor += 1
                cs = max(1, int(c.get("colspan") or 1))
                rs = max(1, int(c.get("rowspan") or 1))
                if rs > 1:
                    for k in range(cs):
                        next_rowspans[col_cursor + k] = rs - 1
                col_cursor += cs
            active_rowspans = next_rowspans


def collect_dropped_table_headers(cont_map: dict[str, Any]) -> set[str]:
    dropped: set[str] = set()
    for pdata in cont_map.values():
        tcont = pdata.get("table_continuation") or {}
        if tcont.get("continues_table"):
            dropped.update(str(bid) for bid in (tcont.get("drop_repeated_header_ids") or []))
    return dropped

"""BookAST table assembly helpers: two-page spread stitching, spacer-column cleanup, header colspans.

Split out of `book_ast.py` under the DECISIONS.md D52 size ratchet.
"""

from __future__ import annotations

import re
from typing import Any

from akshara.compiler.inline_markers import OPT_SUP_NOTE_PLACEHOLDER_RE
from akshara.compiler.spread_tables import (
    stitch_section_horizontal_spreads as stitch_section_horizontal_spreads,
)
from akshara.ir.table_grid import (
    align_header_cells_sequence,
    expand_table_grid_2d,
    prune_redundant_rowspan_shadow_cells,
)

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
        for hrow, new_cells in zip(hrows, aligned_lists, strict=False):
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


def resolve_composite_headers(
    header_rows: list[dict[str, Any]], width: int, *, preserve_tagged: bool = False
) -> list[str]:
    """Expand multi-row headers in 2D (`colspan` + `rowspan`) and join distinct hierarchy levels with ` :: `."""
    if not header_rows:
        return ["Item"] + [f"Column {i + 1}" for i in range(1, width)]

    grid, _, _ = expand_table_grid_2d(
        header_rows,
        target_width=width,
        repeat_colspan_text=True,
        repeat_rowspan_text=False,
        preserve_tagged=preserve_tagged,
    )
    out: list[str] = []
    for col in range(width):
        parts: list[str] = []
        seen_norm: list[str] = []
        for r in range(len(grid)):
            seg = re.sub(r"\s+", " ", grid[r][col]).strip()
            norm = OPT_SUP_NOTE_PLACEHOLDER_RE.sub("", seg).strip().lower()
            if seg and (not seen_norm or seen_norm[-1] != norm):
                parts.append(seg)
                seen_norm.append(norm)
        out.append(" :: ".join(parts) if parts else ("Item" if col == 0 else f"Column {col + 1}"))
    return out

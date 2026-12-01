"""Structured footnote container partitioning and child-node assembly (D1).

Keeps rich content that the printer set inside a footnote — embedded tables,
genealogical figures, quoted verse, subheadings, concluding paragraphs, and
cut-in shoulder notes — inside the owning footnote's `nodes` / `margin_notes`
instead of letting it leak into the main body stream.

Zone A only: deterministic, geometric/structural, zero book-slug rules.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from akshara.compiler.ast_tables import apply_ast_header_colspans, normalize_ast_table_columns
from akshara.compiler.margin_notes import classify_margin_note_role
from akshara.compiler.plate_figures import build_figure_node, select_adjacent_figure_captions
from akshara.compiler.section_notes import starts_note_paragraph
from akshara.core.tags import (
    extract_inline_markers,
    parse_tagged_text,
    split_tagged_lines,
    strip_footnote_callouts_plain,
)
from akshara.ir.apparatus_order import FOOTNOTE_CALLOUT_CARRIERS
from akshara.ir.hyphen_policy import join_boundary_tagged_pair

_MAJOR_HEAD_RE = re.compile(
    r"^\s*(?:CHAPTER|PART|BOOK|SECTION|APPENDIX|LECTURE|TABLE|STATEMENT|SCHEDULE|MAP|PLATE)\b",
    re.IGNORECASE,
)
_NOTE_INTRO_RE = re.compile(r"[:—–]\s*$|\bfollowing\b|\bthus\b|\bas follows\b", re.IGNORECASE)
_EDITORIAL_NOTE_RE = re.compile(r"^\s*notes?\b\s*[.:—–\-]", re.IGNORECASE)
_LEAD_SUP_RE = re.compile(r"^\s*<sup>\s*([*†‡§‖¶]+|\d+|[a-zA-Z])\s*</sup>\s*")
_SENTENCE_END_RE = re.compile(r"[.?!][\"'”’)\]]*$")
_RICH_CHILD_TYPES = frozenset({"table_row", "illustration", "verse"})
_BODY_CARRIER_TYPES = frozenset({"body", "blockquote", "verse", "epigraph", "list_item", "table_row"})


@dataclass(slots=True)
class FootnoteContainerPlan:
    """Blocks claimed by footnote containers so main-body assembly excludes them."""

    absorbed_block_ids: set[str] = field(default_factory=set)
    leading_by_fn_bid: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    trailing_by_fn_bid: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    synthetic_fn_after_bid: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    margin_notes_by_fn_bid: dict[str, list[dict[str, Any]]] = field(default_factory=dict)


def _strip_leading_sup_from_block(blk: dict[str, Any], marker: str) -> dict[str, Any]:
    """Strip a footnote's own leading `<sup>marker</sup>` from the opening text or first cell of an embedded block."""
    pat = re.compile(rf"^\s*<sup>\s*{re.escape(marker)}\s*</sup>\s*")
    if blk.get("type") == "table_row":
        cells = list(blk.get("cells") or [])
        if cells:
            c0 = dict(cells[0])
            raw_t = str(c0.get("text") or "")
            new_t = pat.sub("", raw_t, count=1)
            if new_t != raw_t:
                c0["text"] = new_t
                _, c0["plain_text"], _ = parse_tagged_text(new_t)
                cells[0] = c0
                new_tt = pat.sub("", str(blk.get("tagged_text") or ""), count=1)
                _, new_pt, _ = parse_tagged_text(new_tt)
                return {**blk, "cells": cells, "tagged_text": new_tt, "plain_text": new_pt}
        return blk
    raw_tt = str(blk.get("tagged_text") or "")
    new_tt = pat.sub("", raw_tt, count=1)
    if new_tt == raw_tt:
        return blk
    _, new_pt, _ = parse_tagged_text(new_tt)
    return {**blk, "tagged_text": new_tt, "plain_text": new_pt}


def _find_leading_marker_in_zone(zone: list[dict[str, Any]]) -> tuple[int, str] | None:
    """Return `(block_index, marker)` if the first substantive block/row in `zone` opens with `<sup>marker</sup>`."""
    for idx, blk in enumerate(zone):
        btype = blk.get("type")
        if btype == "table_row":
            cells = blk.get("cells") or []
            first_text = str(cells[0].get("text") or "").strip() if cells else str(blk.get("tagged_text") or "").strip()
            if not first_text:
                continue
            m = _LEAD_SUP_RE.match(first_text)
            return (idx, m.group(1)) if m else None
        if btype in {"heading", "table_caption"}:
            m = _LEAD_SUP_RE.match(str(blk.get("tagged_text") or ""))
            if m:
                return (idx, m.group(1))
            continue
        m = _LEAD_SUP_RE.match(str(blk.get("tagged_text") or ""))
        return (idx, m.group(1)) if m else None
    return None


def _record_absorbed_zone(
    zone_blocks: list[dict[str, Any]],
    owner_bid: str,
    plan: FootnoteContainerPlan,
    absorbed_here: set[str],
    owner_fn_bid_by_child_bid: dict[str, str],
) -> None:
    for zb in zone_blocks:
        zbid = str(zb["block_id"])
        plan.absorbed_block_ids.add(zbid)
        absorbed_here.add(zbid)
        owner_fn_bid_by_child_bid[zbid] = owner_bid


def _absorb_cross_page_trailing_fn(
    non_m: list[dict[str, Any]],
    first_fn_i: int,
    prev_info: dict[str, Any] | None,
    plan: FootnoteContainerPlan,
    absorbed_here: set[str],
    owner_fn_bid_by_child_bid: dict[str, str],
) -> None:
    """Subcase B2: cross-page continuation of page p-1's trailing open/rich footnote."""
    if not prev_info or first_fn_i <= 0:
        return
    pre_slice = non_m[:first_fn_i]
    cand_start: int | None = None
    for idx_b, blk in enumerate(pre_slice):
        bb = blk.get("bbox") or [0, 0, 1000, 1000]
        if len(bb) == 4 and int(bb[1]) < 480:
            continue
        bt = blk.get("type")
        pt = str(blk.get("plain_text") or "").lstrip()
        if (prev_info["ended_with_verse"] and bt == "verse") or (
            prev_info["open_sentence"] and bt == "body" and pt[:1].islower()
        ):
            cand_start = idx_b
            break
    if cand_start is None:
        return
    tail = pre_slice[cand_start:]
    if any(b.get("type") in _RICH_CHILD_TYPES for b in tail):
        owner_bid = str(prev_info["fn_bid"])
        plan.trailing_by_fn_bid.setdefault(owner_bid, []).extend(tail)
        _record_absorbed_zone(tail, owner_bid, plan, absorbed_here, owner_fn_bid_by_child_bid)


def _partition_same_page_fn_gap(
    fn: dict[str, Any],
    gap: list[dict[str, Any]],
    *,
    pnum: int,
    prev_before_fn: dict[str, Any] | None,
    nxt_fn: dict[str, Any] | None,
    callouts_by_page: dict[int, set[str]],
    plan: FootnoteContainerPlan,
    absorbed_here: set[str],
    owner_fn_bid_by_child_bid: dict[str, str],
) -> None:
    """Subcase B1: same-page embedded blocks inside the footnote zone below `fn`."""
    fn_bid = str(fn["block_id"])
    fn_plain = str(fn.get("plain_text") or "").strip()
    # Never absorb a main-body table following a pre-table editorial headnote ("Note.—")
    if (
        fn.get("note_label") is None
        and _EDITORIAL_NOTE_RE.match(fn_plain)
        and (prev_before_fn is None or prev_before_fn.get("type") in {"table_caption", "heading"})
    ):
        return

    prev_was_main_table = bool(
        prev_before_fn is not None
        and prev_before_fn.get("type") == "table_row"
        and str(prev_before_fn["block_id"]) not in absorbed_here
    )
    nxt_fn_lbl = str(nxt_fn.get("note_label") or "").strip() if nxt_fn else ""

    zone: list[dict[str, Any]] = []
    for gb in gap:
        gb_plain = str(gb.get("plain_text") or "").strip()
        if gb.get("type") == "table_caption" and (prev_was_main_table or _MAJOR_HEAD_RE.match(gb_plain)):
            break
        if gb.get("type") == "heading" and _MAJOR_HEAD_RE.match(gb_plain):
            break
        zone.append(gb)
    if not zone:
        return

    lead_hit = _find_leading_marker_in_zone(zone)
    matches_nxt_lbl = bool(nxt_fn_lbl and lead_hit is not None and lead_hit[1] == nxt_fn_lbl)
    has_rich = any(b.get("type") in _RICH_CHILD_TYPES for b in zone)
    if not has_rich and not matches_nxt_lbl:
        return

    if prev_was_main_table and not matches_nxt_lbl and not _NOTE_INTRO_RE.search(fn_plain):
        return
    if (
        fn.get("note_label") is None
        and _EDITORIAL_NOTE_RE.match(fn_plain)
        and zone[0].get("type") == "table_row"
        and not _NOTE_INTRO_RE.search(fn_plain)
    ):
        return

    # 1) Leading marker matches the immediately following footnote -> attach as leading children of nxt_fn.
    if matches_nxt_lbl and nxt_fn is not None and lead_hit is not None:
        m_idx, m_lbl = lead_hit
        cleaned_zone = [_strip_leading_sup_from_block(b, m_lbl) if i == m_idx else b for i, b in enumerate(zone)]
        nxt_bid = str(nxt_fn["block_id"])
        plan.leading_by_fn_bid.setdefault(nxt_bid, []).extend(cleaned_zone)
        _record_absorbed_zone(cleaned_zone, nxt_bid, plan, absorbed_here, owner_fn_bid_by_child_bid)
        return

    # 2) Leading marker on an embedded table differs from fn's own label and answers a body callout on p / p-1
    fn_lbl = str(fn.get("note_label") or "").strip()
    page_window_callouts = callouts_by_page.get(pnum, set()) | callouts_by_page.get(pnum - 1, set())
    if (
        lead_hit is not None
        and lead_hit[1] != fn_lbl
        and lead_hit[1] in page_window_callouts
        and zone[lead_hit[0]].get("type") == "table_row"
    ):
        m_idx, m_lbl = lead_hit
        cleaned_zone = [_strip_leading_sup_from_block(b, m_lbl) if i == m_idx else b for i, b in enumerate(zone)]
        syn_spec = {
            "label": m_lbl,
            "page_number": pnum,
            "end_page": max(int(b["page_number"]) for b in cleaned_zone),
            "children": cleaned_zone,
            "owner_block_ids": [str(b["block_id"]) for b in cleaned_zone],
        }
        plan.synthetic_fn_after_bid.setdefault(fn_bid, []).append(syn_spec)
        _record_absorbed_zone(cleaned_zone, fn_bid, plan, absorbed_here, owner_fn_bid_by_child_bid)
        return

    # 3) Standard case: attach `zone` as trailing children of `fn`.
    plan.trailing_by_fn_bid.setdefault(fn_bid, []).extend(zone)
    _record_absorbed_zone(zone, fn_bid, plan, absorbed_here, owner_fn_bid_by_child_bid)


def _absorb_footnote_zone_margin_notes(
    pblks: list[dict[str, Any]],
    non_m: list[dict[str, Any]],
    absorbed_here: set[str],
    owner_fn_bid_by_child_bid: dict[str, str],
    plan: FootnoteContainerPlan,
) -> None:
    """Rule A: cut-in margin notes vertically inside the footnote zone."""
    body_carriers = [
        b for b in non_m if b.get("type") in _BODY_CARRIER_TYPES and str(b["block_id"]) not in absorbed_here
    ]
    fn_carriers = [b for b in non_m if b.get("type") == "footnote" or str(b["block_id"]) in absorbed_here]
    for mb in pblks:
        if mb.get("type") != "margin_note":
            continue
        mbb = mb.get("bbox") or [0, 0, 1000, 1000]
        if len(mbb) != 4:
            continue
        my0, my1 = int(mbb[1]), int(mbb[3])
        mymid = 0.5 * (my0 + my1)
        body_contains = any(
            len(cb.get("bbox") or []) == 4 and (int(cb["bbox"][1]) - 12) <= mymid <= (int(cb["bbox"][3]) + 12)
            for cb in body_carriers
        )
        if body_contains:
            continue
        overlapping_fns = [
            fb
            for fb in fn_carriers
            if len(fb.get("bbox") or []) == 4 and (int(fb["bbox"][1]) - 15) <= mymid <= (int(fb["bbox"][3]) + 15)
        ]
        if not overlapping_fns:
            continue
        best_fb = min(overlapping_fns, key=lambda fb: abs(my0 - int(fb["bbox"][1])))
        fb_bid = str(best_fb["block_id"])
        owner_bid = fb_bid if best_fb.get("type") == "footnote" else owner_fn_bid_by_child_bid.get(fb_bid, fb_bid)
        plan.margin_notes_by_fn_bid.setdefault(owner_bid, []).append(mb)
        plan.absorbed_block_ids.add(str(mb["block_id"]))


def partition_footnote_containers(clean_blocks: list[dict[str, Any]]) -> FootnoteContainerPlan:
    """Partition embedded footnote tables, figures, verse, concluding prose, and cut-in margin notes."""
    plan = FootnoteContainerPlan()
    by_page: dict[int, list[dict[str, Any]]] = {}
    for blk in clean_blocks:
        by_page.setdefault(int(blk["page_number"]), []).append(blk)

    callouts_by_page: dict[int, set[str]] = {}
    for pnum, pblks in by_page.items():
        cset: set[str] = set()
        for b in pblks:
            if b.get("type") in FOOTNOTE_CALLOUT_CARRIERS:
                cset.update(extract_inline_markers(str(b.get("tagged_text") or "")))
        callouts_by_page[pnum] = cset

    page_trailing_fn_info: dict[int, dict[str, Any]] = {}

    for pnum in sorted(by_page):
        pblks = by_page[pnum]
        non_m = [b for b in pblks if b.get("type") != "margin_note"]
        fns = [b for b in non_m if b.get("type") == "footnote"]
        if not fns:
            continue

        absorbed_here: set[str] = set()
        owner_fn_bid_by_child_bid: dict[str, str] = {}

        first_fn_i = next(i for i, b in enumerate(non_m) if b.get("type") == "footnote")
        _absorb_cross_page_trailing_fn(
            non_m,
            first_fn_i,
            page_trailing_fn_info.get(pnum - 1),
            plan,
            absorbed_here,
            owner_fn_bid_by_child_bid,
        )

        fn_indices = [i for i, b in enumerate(non_m) if b.get("type") == "footnote"]
        for k, fi in enumerate(fn_indices):
            nxt_fi = fn_indices[k + 1] if k + 1 < len(fn_indices) else len(non_m)
            gap = non_m[fi + 1 : nxt_fi]
            if not gap:
                continue
            _partition_same_page_fn_gap(
                non_m[fi],
                gap,
                pnum=pnum,
                prev_before_fn=non_m[fi - 1] if fi > 0 else None,
                nxt_fn=non_m[nxt_fi] if nxt_fi < len(non_m) else None,
                callouts_by_page=callouts_by_page,
                plan=plan,
                absorbed_here=absorbed_here,
                owner_fn_bid_by_child_bid=owner_fn_bid_by_child_bid,
            )

        last_fn = fns[-1]
        last_fn_plain = str(last_fn.get("plain_text") or "").rstrip()
        ended_with_verse = any(b.get("type") == "verse" and str(b["block_id"]) in absorbed_here for b in non_m)
        open_sent = bool(last_fn_plain and not _SENTENCE_END_RE.search(last_fn_plain))
        if ended_with_verse or open_sent or last_fn.get("continues_to_next"):
            page_trailing_fn_info[pnum] = {
                "ended_with_verse": ended_with_verse,
                "open_sentence": open_sent,
                "fn_bid": str(last_fn["block_id"]),
            }

        _absorb_footnote_zone_margin_notes(pblks, non_m, absorbed_here, owner_fn_bid_by_child_bid, plan)

    return plan


def _finalize_footnote_child_table(
    open_table: dict[str, Any],
    *,
    fn: dict[str, Any],
    sec_id: str,
    slug: str,
    folio_by_page: dict[int, str],
    child_nodes: list[dict[str, Any]],
    tables_index: list[dict[str, Any]],
    table_counter: int,
) -> int:
    normalize_ast_table_columns(open_table)
    apply_ast_header_colspans(open_table)
    total_rows = len(open_table["header_rows"]) + len(open_table["body_rows"])
    if (
        not open_table["body_rows"]
        or total_rows < 2
        or (open_table["column_count"] < 2 and len(open_table["body_rows"]) < 2)
    ):
        orphan_rows = [*(open_table.get("header_rows") or []), *(open_table.get("body_rows") or [])]
        parts = [
            str(c.get("tagged_text") or "").strip()
            for r in orphan_rows
            for c in (r.get("cells") or [])
            if str(c.get("plain_text") or "").strip()
        ]
        if open_table.get("caption_tagged"):
            parts.insert(0, str(open_table["caption_tagged"]))
        if parts:
            child_nodes.append(
                {
                    "kind": "paragraph",
                    "block_ids": [
                        *open_table.get("caption_block_ids", []),
                        *(str(r["block_id"]) for r in orphan_rows if r.get("block_id")),
                    ],
                    "page_number": open_table["start_page"],
                    "end_page": open_table["end_page"],
                    "printed_folio": folio_by_page.get(open_table["start_page"], str(open_table["start_page"])),
                    "tagged_text": " — ".join(parts),
                    "margin_notes": [],
                }
            )
        return table_counter

    table_counter += 1
    t_id = f"tbl-{table_counter:03d}"
    open_table["table_id"] = t_id
    inferred_cap = open_table.get("caption")
    if not inferred_cap and child_nodes and child_nodes[-1].get("kind") == "heading":
        cand_h = str(child_nodes[-1].get("plain_text") or "").replace("\n", " ").strip()
        if 2 <= len(cand_h) <= 140:
            inferred_cap = cand_h
    child_nodes.append(open_table)
    tables_index.append(
        {
            "table_id": t_id,
            "section_id": sec_id,
            "section_slug": slug,
            "footnote_id": str(fn["note_id"]),
            "caption": inferred_cap or f"Table {table_counter}",
            "start_page": open_table["start_page"],
            "end_page": open_table["end_page"],
            "printed_folio": folio_by_page.get(open_table["start_page"], str(open_table["start_page"])),
            "column_count": open_table["column_count"],
            "row_count": len(open_table["body_rows"]),
            "header_rows": open_table["header_rows"],
            "body_rows": open_table["body_rows"],
        }
    )
    return table_counter


def _can_merge_fn_child_para(
    open_para: dict[str, Any],
    blk: dict[str, Any],
    *,
    pnum: int,
    plain_p: str,
    cur_bb: Any,
    cur_is_fn: bool,
    last_para_bbox: Any,
    last_para_is_fn: bool,
) -> bool:
    same_p = pnum == int(open_para["end_page"])
    prev_tail = re.sub(r"<[^>]+>|\[\[[^\]]*\]\]", "", open_para["tagged_text"]).rstrip()
    # Never fuse a standalone numeric total (e.g. "6,534,963") or a body-typed block into a separate footnote prose column
    is_numeric_only_prev = bool(prev_tail) and not any(ch.isalpha() for ch in prev_tail)
    role_boundary = same_p and cur_is_fn and not last_para_is_fn
    should_split = same_p and (
        role_boundary
        or is_numeric_only_prev
        or starts_note_paragraph(last_para_bbox, cur_bb, open_para["tagged_text"], plain_p)
    )
    cross_page_new_para = (
        not same_p
        and not blk.get("continues_from_prev")
        and bool(prev_tail and _SENTENCE_END_RE.search(prev_tail))
        and plain_p[:1].isupper()
    )
    return not should_split and not cross_page_new_para


def _materialize_footnote_rem_children(
    fn: dict[str, Any],
    rem_children: list[dict[str, Any]],
    *,
    sec_id: str,
    slug: str,
    folio_by_page: dict[int, str],
    pages_by_num: dict[int, dict[str, Any]],
    attach_note_refs_fn: Any,
    build_table_cells_fn: Any,
    cell_joined_counts: Counter[str],
    cell_hyphen_counts: Counter[str],
    source_pdf_path: str | Path | None,
    figures_out_dir: str | Path | None,
    resolved_run_dir: Path | None,
    tables_index: list[dict[str, Any]],
    figures_index: list[dict[str, Any]],
    table_counter: int,
    figure_counter: int,
) -> tuple[int, int]:
    child_nodes: list[dict[str, Any]] = []
    consumed_caption_ids: set[str] = set()
    open_table: dict[str, Any] | None = None
    pending_table_caps: list[dict[str, Any]] = []
    open_para: dict[str, Any] | None = None
    last_para_bbox: Any = None
    last_para_is_fn: bool = False

    def _flush_para() -> None:
        nonlocal open_para, last_para_bbox, last_para_is_fn
        if open_para is not None:
            open_para["tagged_text"], _, _ = parse_tagged_text(open_para["tagged_text"])
            child_nodes.append(open_para)
            open_para = None
            last_para_bbox = None
            last_para_is_fn = False

    def _flush_table() -> None:
        nonlocal open_table, table_counter
        if open_table is not None:
            table_counter = _finalize_footnote_child_table(
                open_table,
                fn=fn,
                sec_id=sec_id,
                slug=slug,
                folio_by_page=folio_by_page,
                child_nodes=child_nodes,
                tables_index=tables_index,
                table_counter=table_counter,
            )
            open_table = None

    def _flush_caps() -> None:
        if pending_table_caps:
            child_nodes.append(
                {
                    "kind": "paragraph",
                    "block_ids": [i for t in pending_table_caps for i in t["block_ids"]],
                    "page_number": pending_table_caps[0]["page_number"],
                    "end_page": pending_table_caps[-1]["page_number"],
                    "printed_folio": folio_by_page.get(pending_table_caps[0]["page_number"], ""),
                    "tagged_text": " — ".join(t["tagged"] for t in pending_table_caps),
                    "margin_notes": [],
                }
            )
            pending_table_caps.clear()

    for c_idx, blk in enumerate(rem_children):
        bid = str(blk["block_id"])
        if bid in consumed_caption_ids:
            continue
        btype = str(blk.get("type") or "")
        pnum = int(blk["page_number"])
        folio = folio_by_page.get(pnum, str(pnum))
        fn["end_page"] = max(int(fn["end_page"]), pnum)

        if btype == "table_caption":
            _flush_para()
            _flush_table()
            tt_cap = attach_note_refs_fn(blk)
            pending_table_caps.append(
                {
                    "block_ids": [bid],
                    "page_number": pnum,
                    "plain": re.sub(
                        r"\s*\n+\s*",
                        " ",
                        strip_footnote_callouts_plain(str(blk.get("tagged_text") or ""))
                        or str(blk.get("plain_text") or ""),
                    ).strip(),
                    "tagged": re.sub(r"\s*\n+\s*", " ", tt_cap).strip(),
                }
            )
            continue

        if btype == "table_row":
            _flush_para()
            row_cells = build_table_cells_fn(blk)
            role = str(blk.get("table_role") or "data")
            if open_table is None:
                tbl: dict[str, Any] = {
                    "kind": "table",
                    "caption": " — ".join(t["plain"] for t in pending_table_caps) or None,
                    "caption_tagged": " — ".join(t["tagged"] for t in pending_table_caps) or None,
                    "caption_block_ids": [i for t in pending_table_caps for i in t["block_ids"]],
                    "start_page": pnum,
                    "end_page": pnum,
                    "column_count": sum(int(c.get("colspan") or 1) for c in row_cells),
                    "header_rows": [],
                    "body_rows": [],
                    "margin_notes": [],
                }
                open_table = tbl
                pending_table_caps.clear()
            else:
                tbl = open_table
                tbl["end_page"] = max(int(tbl["end_page"]), pnum)
                tbl["column_count"] = max(
                    tbl["column_count"],
                    sum(int(c.get("colspan") or 1) for c in row_cells),
                )
            row_obj = {"block_id": bid, "page_number": pnum, "role": role, "cells": row_cells}
            if role in {"header", "subheader"} and not tbl["body_rows"]:
                tbl["header_rows"].append(row_obj)
            else:
                tbl["body_rows"].append(row_obj)
            continue

        _flush_table()
        _flush_caps()

        if (
            btype == "caption"
            and c_idx + 1 < len(rem_children)
            and rem_children[c_idx + 1].get("type") == "illustration"
        ):
            continue

        if btype == "illustration":
            _flush_para()
            adj_cap_blks, adj_cap_blk = select_adjacent_figure_captions(
                p_blocks=rem_children,
                b_idx=c_idx,
                bid=bid,
                consumed_caption_ids=consumed_caption_ids,
                dropped_repeated_headers=set(),
                plate_caption_map=None,
            )
            figure_counter += 1
            fig_id = f"fig-{figure_counter:03d}"
            fig_node = build_figure_node(
                blk=blk,
                fig_id=fig_id,
                pnum=pnum,
                folio_label=folio,
                p_blocks=rem_children,
                b_idx=c_idx,
                adj_cap_blks=adj_cap_blks,
                adj_cap_blk=adj_cap_blk,
                pending_titles=[],
                consumed_caption_ids=consumed_caption_ids,
                attach_note_refs_fn=attach_note_refs_fn,
                cell_joined_counts=cell_joined_counts,
                cell_hyphen_counts=cell_hyphen_counts,
                pages_by_num=pages_by_num,
                source_pdf_path=source_pdf_path,
                figures_out_dir=figures_out_dir,
                resolved_run_dir=resolved_run_dir,
            )
            child_nodes.append(fig_node)
            figures_index.append({**fig_node, "footnote_id": str(fn["note_id"])})
            continue

        if btype == "heading":
            _flush_para()
            lvl = max(1, min(3, int(blk.get("heading_level") or 3)))
            child_nodes.append(
                {
                    "kind": "heading",
                    "block_id": bid,
                    "page_number": pnum,
                    "level": lvl,
                    "tagged_text": attach_note_refs_fn(blk),
                    "plain_text": str(blk.get("plain_text") or ""),
                }
            )
            continue

        if btype == "verse":
            _flush_para()
            child_nodes.append(
                {
                    "kind": "verse",
                    "block_id": bid,
                    "page_number": pnum,
                    "tagged_text": "\n".join(split_tagged_lines(attach_note_refs_fn(blk))),
                    "margin_notes": [],
                }
            )
            continue

        if btype in {"blockquote", "list_item"}:
            _flush_para()
            child_nodes.append(
                {
                    "kind": btype,
                    "block_ids": [bid],
                    "page_number": pnum,
                    "end_page": pnum,
                    "printed_folio": folio,
                    "tagged_text": attach_note_refs_fn(blk),
                    "margin_notes": [],
                }
            )
            continue

        # `body`, `footnote` continuation (`_as_fn_para`), or fallback `caption` -> paragraph child
        cur_is_fn = bool(blk.get("_as_fn_para"))
        tt_p = attach_note_refs_fn(blk) if not cur_is_fn else str(blk.get("tagged_text") or "")
        plain_p = str(blk.get("plain_text") or "").lstrip()
        cur_bb = blk.get("bbox")
        if open_para is not None:
            if _can_merge_fn_child_para(
                open_para,
                blk,
                pnum=pnum,
                plain_p=plain_p,
                cur_bb=cur_bb,
                cur_is_fn=cur_is_fn,
                last_para_bbox=last_para_bbox,
                last_para_is_fn=last_para_is_fn,
            ):
                same_p = pnum == int(open_para["end_page"])
                sep = " " if same_p else f" [[FNFOLIO:{pnum}:{folio}]] "
                h_act = str(blk.get("_hyphen_action") or "none")
                open_para["tagged_text"] = join_boundary_tagged_pair(
                    open_para["tagged_text"].rstrip(),
                    tt_p.lstrip(),
                    separator=sep,
                    explicit_action=h_act if not same_p and h_act != "none" else None,
                    joined_counts=cell_joined_counts,
                    hyphen_counts=cell_hyphen_counts,
                )
                open_para["end_page"] = max(int(open_para["end_page"]), pnum)
                open_para["block_ids"].append(bid)
                last_para_bbox = cur_bb
                last_para_is_fn = last_para_is_fn or cur_is_fn
                continue
            _flush_para()

        open_para = {
            "kind": "paragraph",
            "block_ids": [bid],
            "page_number": pnum,
            "end_page": pnum,
            "printed_folio": folio,
            "tagged_text": tt_p,
            "margin_notes": [],
        }
        last_para_bbox = cur_bb
        last_para_is_fn = cur_is_fn

    _flush_para()
    _flush_table()
    _flush_caps()
    if child_nodes:
        fn["nodes"] = child_nodes
    return table_counter, figure_counter


def materialize_footnote_containers(
    sec_footnotes: list[dict[str, Any]],
    *,
    sec_id: str,
    slug: str,
    folio_by_page: dict[int, str],
    pages_by_num: dict[int, dict[str, Any]],
    attach_note_refs_fn: Callable[[dict[str, Any]], str],
    build_table_cells_fn: Callable[[dict[str, Any]], list[dict[str, Any]]],
    cell_joined_counts: Counter[str],
    cell_hyphen_counts: Counter[str],
    source_pdf_path: str | Path | None,
    figures_out_dir: str | Path | None,
    resolved_run_dir: Path | None,
    tables_index: list[dict[str, Any]],
    figures_index: list[dict[str, Any]],
    table_counter: int,
    figure_counter: int,
) -> tuple[int, int]:
    """Convert raw embedded child blocks and cut-in margin notes on `sec_footnotes` into canonical BookAST nodes."""
    for fn in sec_footnotes:
        raw_children = list(fn.pop("_raw_children", None) or [])
        raw_margins = list(fn.pop("_raw_margin_notes", None) or [])
        fn.pop("_owner_block_ids", None)

        if raw_margins:
            m_objs: list[dict[str, Any]] = []
            seen_mids: set[str] = set()
            for mb in sorted(
                raw_margins,
                key=lambda b: (int((b.get("bbox") or [0, 0, 0, 0])[1]), int((b.get("bbox") or [0, 0, 0, 0])[0])),
            ):
                mid = str(mb["block_id"])
                if mid in seen_mids:
                    continue
                seen_mids.add(mid)
                m_tagged = attach_note_refs_fn(mb)
                m_objs.append(
                    {
                        "block_id": mid,
                        "page_number": int(mb["page_number"]),
                        "role": classify_margin_note_role(str(mb.get("plain_text") or "")),
                        "y_rel": 0.0,
                        "tagged_text": m_tagged,
                        "plain_text": strip_footnote_callouts_plain(
                            str(mb.get("tagged_text") or mb.get("plain_text") or "")
                        ),
                    }
                )
            if m_objs:
                fn["margin_notes"] = m_objs

        if not raw_children:
            continue

        # Stitch leading cross-page/same-page prose blocks that directly continue `fn["tagged_text"]` mid-sentence
        # (e.g. ehi p. 450 -> p. 451 prose leading into an embedded genealogy figure).
        start_idx = 0
        if str(fn.get("tagged_text") or "").strip():
            last_lead_page = int(fn.get("page_number") or 0)
            last_lead_bbox: Any = None
            while start_idx < len(raw_children):
                cand = raw_children[start_idx]
                if cand.get("type") != "body":
                    break
                cur_tt = str(fn["tagged_text"]).rstrip()
                cur_plain_tail = re.sub(r"<[^>]+>|\[\[[^\]]*\]\]", "", cur_tt).rstrip()
                cand_plain = str(cand.get("plain_text") or "").lstrip()
                cand_pnum = int(cand["page_number"])
                if not cur_plain_tail or _SENTENCE_END_RE.search(cur_plain_tail):
                    break
                if not (
                    cand_plain[:1].islower()
                    or cur_plain_tail.endswith(("-", "‐", ",", ";", ":", "—", "–"))
                    or (
                        last_lead_bbox is not None
                        and not starts_note_paragraph(last_lead_bbox, cand.get("bbox"), cur_tt, cand_plain)
                    )
                ):
                    break
                cand_tt = attach_note_refs_fn(cand).lstrip()
                fol = folio_by_page.get(cand_pnum, str(cand_pnum))
                sep = " " if cand_pnum == last_lead_page else f" [[FNFOLIO:{cand_pnum}:{fol}]] "
                fn["tagged_text"] = join_boundary_tagged_pair(
                    cur_tt,
                    cand_tt,
                    separator=sep,
                    joined_counts=cell_joined_counts,
                    hyphen_counts=cell_hyphen_counts,
                )
                fn["tagged_text"], _, _ = parse_tagged_text(fn["tagged_text"])
                fn["source_block_ids"].append(str(cand["block_id"]))
                fn["end_page"] = max(int(fn["end_page"]), cand_pnum)
                last_lead_page = cand_pnum
                last_lead_bbox = cand.get("bbox")
                start_idx += 1

        rem_children = raw_children[start_idx:]
        if not rem_children:
            continue

        table_counter, figure_counter = _materialize_footnote_rem_children(
            fn,
            rem_children,
            sec_id=sec_id,
            slug=slug,
            folio_by_page=folio_by_page,
            pages_by_num=pages_by_num,
            attach_note_refs_fn=attach_note_refs_fn,
            build_table_cells_fn=build_table_cells_fn,
            cell_joined_counts=cell_joined_counts,
            cell_hyphen_counts=cell_hyphen_counts,
            source_pdf_path=source_pdf_path,
            figures_out_dir=figures_out_dir,
            resolved_run_dir=resolved_run_dir,
            tables_index=tables_index,
            figures_index=figures_index,
            table_counter=table_counter,
            figure_counter=figure_counter,
        )

    return table_counter, figure_counter

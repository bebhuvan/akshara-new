"""Inline footnote/alphabetic callout linking and BookAST table-cell construction."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from akshara.compiler.section_notes import split_compound_callout_marker
from akshara.core.tags import (
    extract_inline_markers,
    parse_tagged_text,
    strip_footnote_callouts_plain,
)
from akshara.ir.colonial_numbers import parse_colonial_number
from akshara.ir.line_wraps import normalize_multiline_cell_tagged

INLINE_CALLOUT_SUP_RE = re.compile(
    r"<sup>\s*[\(\[]?\s*((?:[*†‡§‖¶]+|\d+|[a-zA-Z])(?:\s*,\s*(?:[*†‡§‖¶]+|\d+|[a-zA-Z]))*)\s*[\)\]]?\s*</sup>(?!\s*[/\u2044\u2215])"
)
INLINE_ALPHA_CALLOUT_RE = re.compile(
    r"(?:\(\s*<i>\s*([a-z])\s*</i>\s*\)|<i>\s*\(\s*([a-z])\s*\)\s*</i>|\(\s*([a-z])\s*\))"
)
_CELL_TRAILING_UNIT_OR_DITTO_RE = re.compile(
    r"(?:\s*(?:lbs?\.?|per\s+cent\.?|percent|%|acres?|tons?|cwts?\.?|mds?\.?|maunds?|oz\.?|do\.?|[„”\"']+))+\s*$",
    re.IGNORECASE,
)


def _collect_explicit_note_links(
    bid: str,
    cont_map: dict[str, Any],
    note_id_by_block_id: dict[str, str],
) -> dict[str, str]:
    explicit: dict[str, str] = {}
    for pdata in cont_map.values():
        for nl in pdata.get("note_links") or []:
            if nl.get("source_block_id") == bid and nl.get("footnote_block_id") in note_id_by_block_id:
                explicit[str(nl["marker"])] = note_id_by_block_id[nl["footnote_block_id"]]
    return explicit


def _norm_match_labels(fn: dict[str, Any]) -> list[str]:
    return [str(x).strip("().\"'") for x in (fn.get("match_labels") or [fn["label"]])]


def _resolve_inline_note_target(
    marker: str,
    *,
    explicit: dict[str, str],
    footnotes_list: list[dict[str, Any]],
    same_unit_notes: list[dict[str, Any]],
    next_page_notes: list[dict[str, Any]],
    allow_claimed: bool = True,
) -> dict[str, Any] | None:
    norm_m = marker.strip("().\"'")
    target_note_id = explicit.get(marker) or explicit.get(norm_m)
    if target_note_id:
        cand_fn = next((f for f in footnotes_list if f["note_id"] == target_note_id), None)
        if cand_fn is not None and (cand_fn["label"] in {"Unmarked", "Note"} or norm_m in _norm_match_labels(cand_fn)):
            return cand_fn
    for fn in same_unit_notes:
        if fn["linked_from_block_id"] is None and norm_m in _norm_match_labels(fn):
            return fn
    if allow_claimed:
        for fn in same_unit_notes:
            if norm_m in _norm_match_labels(fn):
                return fn
    # Pushed footnote fallback: callout near bottom of page N whose note landed at top of page N + 1
    for fn in next_page_notes:
        if fn["linked_from_block_id"] is None and norm_m in _norm_match_labels(fn):
            return fn
    return None


def _emit_inline_note_tag(
    target_entry: dict[str, Any],
    marker: str,
    *,
    bid: str,
    occ_by_nid: dict[str, int],
    claimed_order: list[str],
) -> str:
    if target_entry["linked_from_block_id"] is None:
        target_entry["linked_from_block_id"] = bid
    nid = target_entry["note_id"]
    if nid not in claimed_order:
        claimed_order.append(nid)
    occ = occ_by_nid.get(nid, 0) + 1
    occ_by_nid[nid] = occ
    return f"<sup>[[NOTE:{nid}:{occ}:{marker}]]</sup>"


def attach_inline_note_refs(
    blk: dict[str, Any],
    *,
    footnotes_list: list[dict[str, Any]],
    note_id_by_block_id: dict[str, str],
    cont_map: dict[str, Any],
    spread_pairs: set[tuple[int, int]],
    occ_by_nid: dict[str, int],
    claimed_order: list[str],
) -> str:
    """Bind inline `<sup>marker</sup>` (including `<sup>(1)</sup>`) and alphabetic `(<i>a</i>)` callouts
    to their exact footnote `note_id` with unique occurrence counters (`[[NOTE:nid:occ:marker]]`).
    """
    tagged = str(blk.get("tagged_text") or "")
    pnum = int(blk["page_number"])
    end_p = int(blk.get("end_page") or pnum)
    bid = blk["block_id"]

    candidate_pages = {pnum, end_p}
    for pl, pr in spread_pairs:
        if pnum in {pl, pr} or end_p in {pl, pr}:
            candidate_pages.update({pl, pr})

    same_unit_notes = [fn for fn in footnotes_list if fn["page_number"] in candidate_pages]
    next_page_notes = [fn for fn in footnotes_list if fn["page_number"] == max(candidate_pages) + 1]
    alpha_labels = {
        str(lbl).strip("().").lower()
        for fn in same_unit_notes
        for lbl in (fn.get("match_labels") or [fn["label"]])
        if len(str(lbl).strip("().")) == 1 and str(lbl).strip("().").isalpha()
    }
    has_alpha_paren = bool(alpha_labels and "(" in tagged)
    if "<sup>" not in tagged and not has_alpha_paren:
        return tagged

    explicit = _collect_explicit_note_links(bid, cont_map, note_id_by_block_id)

    def _resolve(marker: str, *, allow_claimed: bool = True) -> dict[str, Any] | None:
        return _resolve_inline_note_target(
            marker,
            explicit=explicit,
            footnotes_list=footnotes_list,
            same_unit_notes=same_unit_notes,
            next_page_notes=next_page_notes,
            allow_claimed=allow_claimed,
        )

    def _emit(target_entry: dict[str, Any], marker: str) -> str:
        return _emit_inline_note_tag(
            target_entry,
            marker,
            bid=bid,
            occ_by_nid=occ_by_nid,
            claimed_order=claimed_order,
        )

    def _sub_sup(match: re.Match[str]) -> str:
        raw_marker = match.group(1).strip()
        if (
            raw_marker.lower() in {"d", "st", "nd", "rd", "th"}
            and match.start() > 0
            and tagged[match.start() - 1].isdigit()
        ):
            return match.group(0)
        parts_m, joiner = split_compound_callout_marker(raw_marker)
        if len(parts_m) >= 2 and ("," in raw_marker or _resolve(raw_marker, allow_claimed=True) is None):
            resolved_parts = [(pm, _resolve(pm, allow_claimed=True)) for pm in parts_m]
            if resolved_parts and all(te is not None for _, te in resolved_parts):
                return joiner.join(_emit(te, pm) for pm, te in resolved_parts if te is not None)
            if "," in raw_marker:
                return match.group(0)
        target_entry = _resolve(raw_marker, allow_claimed=True)
        return _emit(target_entry, raw_marker) if target_entry is not None else match.group(0)

    out = INLINE_CALLOUT_SUP_RE.sub(_sub_sup, tagged) if "<sup>" in tagged else tagged
    if has_alpha_paren:

        def _sub_alpha(match: re.Match[str]) -> str:
            letter = (match.group(1) or match.group(2) or match.group(3) or "").strip()
            if letter.lower() not in alpha_labels:
                return match.group(0)
            is_italic = bool(match.group(1) or match.group(2))
            if not is_italic and blk.get("type") not in {"table_row", "table_caption", "caption"}:
                return match.group(0)
            target_entry = _resolve(letter, allow_claimed=is_italic)
            return _emit(target_entry, f"({letter})") if target_entry is not None else match.group(0)

        out = INLINE_ALPHA_CALLOUT_RE.sub(_sub_alpha, out)
    return out


def reconcile_dropped_repeated_table_header(
    blk: dict[str, Any],
    *,
    open_table: dict[str, Any],
    footnotes_list: list[dict[str, Any]],
    note_id_by_block_id: dict[str, str],
    cont_map: dict[str, Any],
    spread_pairs: set[tuple[int, int]],
    occ_by_nid: dict[str, int],
    claimed_order: list[str],
) -> None:
    """Reconcile footnote callouts printed on a dropped repeated table continuation header:
    suppress exact duplicate reprints of an already-linked header footnote, or attach distinct notes
    onto the corresponding header cell in `open_table['header_rows']`.
    """
    del note_id_by_block_id, cont_map, spread_pairs
    raw_cells = blk.get("cells") or []
    if not raw_cells or not any(
        "<sup>" in str(c.get("text") or "") or "(" in str(c.get("text") or "") for c in raw_cells
    ):
        return
    fn_by_id = {fn["note_id"]: fn for fn in footnotes_list}
    existing_hdr_note_texts: set[str] = set()
    for hr in open_table.get("header_rows") or []:
        for hc in hr.get("cells") or []:
            for nid in re.findall(r"\[\[NOTE:(tmpfn-\d{4}):", str(hc.get("tagged_text") or "")):
                if nid in fn_by_id:
                    existing_hdr_note_texts.add(
                        re.sub(r"\s+", " ", parse_tagged_text(fn_by_id[nid]["tagged_text"])[1]).strip().casefold()
                    )

    pnum = int(blk["page_number"])
    same_p_notes = [fn for fn in footnotes_list if fn["page_number"] == pnum and fn["linked_from_block_id"] is None]
    if not same_p_notes:
        return

    for c_idx, cell in enumerate(raw_cells):
        c_raw = str(cell.get("text") or "")
        if "<sup>" not in c_raw and "(" not in c_raw:
            continue
        for marker in extract_inline_markers(c_raw):
            norm_m = marker.strip("().\"'")
            target = next(
                (
                    fn
                    for fn in same_p_notes
                    if fn["linked_from_block_id"] is None
                    and norm_m in [str(x).strip("().\"'") for x in (fn.get("match_labels") or [fn["label"]])]
                ),
                None,
            )
            if target is None:
                continue
            cand_norm = re.sub(r"\s+", " ", parse_tagged_text(target["tagged_text"])[1]).strip().casefold()
            if cand_norm and cand_norm in existing_hdr_note_texts:
                target["suppressed_duplicate"] = True
                continue
            # Distinct note on continuation header: attach callout to matching header cell of `open_table`
            target["linked_from_block_id"] = blk["block_id"]
            nid = target["note_id"]
            if nid not in claimed_order:
                claimed_order.append(nid)
            occ = occ_by_nid.get(nid, 0) + 1
            occ_by_nid[nid] = occ
            hrows = open_table.get("header_rows") or []
            if hrows and hrows[-1].get("cells"):
                hcells = hrows[-1]["cells"]
                dest_i = min(c_idx, len(hcells) - 1)
                hcells[dest_i]["tagged_text"] = (
                    f"{str(hcells[dest_i].get('tagged_text') or '').rstrip()}<sup>[[NOTE:{nid}:{occ}:{marker}]]</sup>"
                )


def build_ast_table_cells(
    blk: dict[str, Any],
    footnotes_list: list[dict[str, Any]],
    note_id_by_block_id: dict[str, str],
    cont_map: dict[str, Any],
    spread_pairs: set[tuple[int, int]],
    occ_by_nid: dict[str, int],
    claimed_order: list[str],
    *,
    cell_joined_counts: Counter[str] | None = None,
    cell_hyphen_counts: Counter[str] | None = None,
) -> list[dict[str, Any]]:
    raw_cells = blk.get("cells") or []
    joined_counts = cell_joined_counts if cell_joined_counts is not None else Counter()
    hyphen_counts = cell_hyphen_counts if cell_hyphen_counts is not None else Counter()
    out: list[dict[str, Any]] = []
    for c_idx, cell in enumerate(raw_cells):
        c_tagged_raw = str(cell.get("text") or "")
        c_tagged, c_plain, _ = parse_tagged_text(c_tagged_raw)
        if "\n" in c_tagged:
            c_tagged = normalize_multiline_cell_tagged(c_tagged, joined_counts, hyphen_counts)
            c_tagged, c_plain, _ = parse_tagged_text(c_tagged)
        c_plain = strip_footnote_callouts_plain(c_tagged)
        if not c_plain and cell.get("plain_text"):
            c_plain = strip_footnote_callouts_plain(re.sub(r"\s*\n+\s*", " ", str(cell["plain_text"])).strip())
        linked_tagged = attach_inline_note_refs(
            {
                "block_id": blk["block_id"],
                "page_number": blk["page_number"],
                "end_page": blk.get("end_page"),
                "tagged_text": c_tagged,
            },
            footnotes_list=footnotes_list,
            note_id_by_block_id=note_id_by_block_id,
            cont_map=cont_map,
            spread_pairs=spread_pairs,
            occ_by_nid=occ_by_nid,
            claimed_order=claimed_order,
        )
        stripped_for_num = _CELL_TRAILING_UNIT_OR_DITTO_RE.sub("", c_plain).strip() if c_idx > 0 else c_plain
        is_num = (
            parse_colonial_number(c_plain) is not None or parse_colonial_number(stripped_for_num) is not None
        ) and any(ch.isdigit() for ch in c_plain)
        out.append(
            {
                "tagged_text": linked_tagged,
                "plain_text": c_plain,
                "colspan": max(1, int(cell.get("colspan") or 1)),
                "rowspan": max(1, int(cell.get("rowspan") or 1)),
                "align": "right" if is_num else "left",
            }
        )
    return out

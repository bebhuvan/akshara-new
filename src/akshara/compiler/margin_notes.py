"""Shoulder and margin notes: which body block each one belongs to, and whether it is a locus or a gloss.

Split out of `book_ast.py` (DECISIONS.md D52 size ratchet) so the attachment rule has one small home.
"""

from __future__ import annotations

import re
from typing import Any


MARGIN_LOCUS_RE = re.compile(
    r"^\s*(?:"
    r"\[?\s*(?:(?:fols?|ff?|pp?|ll?|mss?|vol|bk|ch)(?:\.\s*|\s+)|[§¶]\s*)(?:[0-9]+[abrv]?|[ivxlcdm]+)\b[\w.,:;–—\-/\s\]]*$"
    r"|\[\s*[0-9ivxlcdm]+[ab]?\s*\]$"
    r"|(?:a\.?\s*d\.?|b\.?\s*c\.?|a\.?\s*h\.?|samvat|śaka|saka)\s*[0-9–—\-/\s.]+$"
    r"|[0-9]{3,4}(?:\s*[–—\-/]\s*[0-9]{1,4})?\s*(?:a\.?\s*d\.?|b\.?\s*c\.?|a\.?\s*h\.?)?\.?$"
    r")",
    re.IGNORECASE,
)


def classify_margin_note_role(plain_text: str) -> str:
    """Distinguish concise manuscript/folio/chronological locus indicators (`locus`) from topical glosses (`gloss`)."""
    cleaned = (plain_text or "").replace("\n", " ").strip()
    if not cleaned:
        return "gloss"
    if len(cleaned) <= 36 and MARGIN_LOCUS_RE.match(cleaned):
        return "locus"
    return "gloss"


def margin_vertical_distance(m_bbox: list[int], c_bbox: list[int]) -> tuple[float, float]:
    """Compute `(containment_distance, top_tiebreaker)` between a margin note bbox and a candidate carrier block bbox.

    When `m_ymid` lies vertically inside `[c_y0 - 12, c_y1 + 12]` (e.g. mid-paragraph locus notes in
    Sachau's *Alberuni's India* or colonial shoulder glosses), containment distance is `0.0`, preventing
    mid-paragraph notes from mis-anchoring to the *next* paragraph simply because `next_y0` is closer than `cur_y0`.
    """
    m_y0, m_y1 = int(m_bbox[1]), int(m_bbox[3])
    c_y0, c_y1 = int(c_bbox[1]), int(c_bbox[3])
    m_ymid = 0.5 * (m_y0 + m_y1)
    if (c_y0 - 12) <= m_ymid <= (c_y1 + 12):
        return (0.0, abs(m_y0 - c_y0))
    clamped_dist = min(abs(m_ymid - c_y0), abs(m_ymid - c_y1))
    return (float(clamped_dist), abs(m_y0 - c_y0))


def map_margin_notes(
    sec_blocks: list[dict[str, Any]],
    cont_map: dict[str, Any],
    *,
    unrendered_ids: set[str] | frozenset[str] = frozenset(),
) -> dict[str, list[dict[str, Any]]]:
    """Attach each margin note to the body block it belongs to; `unrendered_ids` (e.g. repeated table headers the
    compiler drops) can never carry one, or the note would vanish with them."""
    explicit_targets: dict[str, list[str]] = {}
    for pdata in cont_map.values():
        for ma in pdata.get("margin_anchors") or []:
            mid_k = ma.get("margin_block_id")
            tid_k = ma.get("target_block_id")
            if mid_k and tid_k and tid_k not in explicit_targets.get(mid_k, []):
                explicit_targets.setdefault(mid_k, []).append(tid_k)

    carrier_types = {"body", "blockquote", "verse", "epigraph", "list_item", "table_row"}
    by_page_body: dict[int, list[dict[str, Any]]] = {}
    by_id: dict[str, dict[str, Any]] = {}
    for b in sec_blocks:
        if b["block_id"] in unrendered_ids:
            continue
        by_id[b["block_id"]] = b
        if b["type"] in carrier_types:
            by_page_body.setdefault(int(b["page_number"]), []).append(b)

    raw_mapped: dict[str, list[tuple[int, int, dict[str, Any]]]] = {}
    for mblk in sec_blocks:
        if mblk["type"] != "margin_note":
            continue
        mid = mblk["block_id"]
        m_bbox = mblk.get("bbox") or [0, 0, 1000, 1000]
        m_y0 = int(m_bbox[1])
        candidates = by_page_body.get(int(mblk["page_number"]), [])
        best_geom = (
            min(
                candidates,
                key=lambda cb: margin_vertical_distance(m_bbox, cb.get("bbox") or [0, 0, 1000, 1000]),
            )
            if candidates
            else None
        )
        # The page-pair model's anchor is a suggestion: a note attached to a footnote, a table caption or a block
        # in another section is never rendered, so it would vanish. When two adjacent page pairs disagree on the
        # same margin block, pick the geometrically closer valid carrier; if the suggested carrier sits far away
        # vertically (`>= 40` and does not contain `m_y0`) while another carrier strictly contains it, prefer geometry.
        valid_explicit = [
            tid for tid in explicit_targets.get(mid, []) if (by_id.get(tid) or {}).get("type") in carrier_types
        ]
        target_id: str | None = None
        if valid_explicit:
            target_id = min(
                valid_explicit,
                key=lambda tid: margin_vertical_distance(
                    m_bbox, (by_id[tid].get("bbox") if tid in by_id else None) or [0, 0, 1000, 1000]
                ),
            )
            t_cand = by_id.get(target_id)
            if t_cand is not None and best_geom is not None and best_geom["block_id"] != target_id:
                t_bb = t_cand.get("bbox") or [0, 0, 1000, 1000]
                b_bb = best_geom.get("bbox") or [0, 0, 1000, 1000]
                d_exp = margin_vertical_distance(m_bbox, t_bb)
                d_best = margin_vertical_distance(m_bbox, b_bb)
                exp_has_top = (int(t_bb[1]) - 12) <= m_y0 <= (int(t_bb[3]) + 12)
                best_has_top = (int(b_bb[1]) - 12) <= m_y0 <= (int(b_bb[3]) + 12)
                if d_exp[0] >= 40.0 and not exp_has_top and d_best[0] == 0.0 and best_has_top:
                    target_id = best_geom["block_id"]
        if not target_id and best_geom is not None:
            target_id = best_geom["block_id"]
        if target_id:
            t_blk = by_id.get(target_id)
            t_bbox = (t_blk.get("bbox") if t_blk else None) or [0, 0, 1000, 1000]
            t_span = max(1, int(t_bbox[3]) - int(t_bbox[1]))
            y_rel = round(min(1.0, max(0.0, (int(m_bbox[1]) - int(t_bbox[1])) / t_span)), 3)
            note_obj = {
                "block_id": mid,
                "page_number": int(mblk["page_number"]),
                "role": classify_margin_note_role(str(mblk.get("plain_text") or "")),
                "y_rel": y_rel,
                "tagged_text": mblk["tagged_text"],
                "plain_text": mblk["plain_text"],
            }
            raw_mapped.setdefault(target_id, []).append((int(m_bbox[1]), int(m_bbox[0]), note_obj))

    return {tid: [item[2] for item in sorted(items, key=lambda t: (t[0], t[1]))] for tid, items in raw_mapped.items()}

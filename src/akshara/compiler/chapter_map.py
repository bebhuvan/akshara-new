"""Turn `books/<id>/chapter_map.json` section anchors into positions in the book's kept blocks.

A chapter map names blocks by id. Some named blocks are page furniture the compiler discards (an ornament, a
folio). Such an anchor snaps to the nearest kept block: the last kept block at or before it for an end, the first
at or after it for a start. Falling back to "the whole page" instead made a section swallow the next section's
opening, printing it twice (Opus audit 2026-11-23; DECISIONS.md D54).
"""

from __future__ import annotations

import bisect
import re
from typing import Any

_BLOCK_ID_RE = re.compile(r"^p(\d{4})-b(\d{4})")


def _order_key(block_id: str) -> tuple[int, int] | None:
    m = _BLOCK_ID_RE.match(block_id)
    return (int(m.group(1)), int(m.group(2))) if m else None


def _anchor_index(
    block_id: Any, clean_blocks: list[dict[str, Any]], idx_by_bid: dict[str, int], *, end: bool
) -> int | None:
    """Index of the anchored block, or of the nearest kept block when the anchor was discarded."""
    if not block_id:
        return None
    if str(block_id) in idx_by_bid:
        return idx_by_bid[str(block_id)]
    key = _order_key(str(block_id))
    keys = [_order_key(str(b["block_id"])) for b in clean_blocks]
    if key is None or any(k is None for k in keys) or keys != sorted(keys):
        return None
    pos = bisect.bisect_right(keys, key) - 1 if end else bisect.bisect_left(keys, key)
    return pos if 0 <= pos < len(clean_blocks) else None


def _last_index_on_or_before(clean_blocks: list[dict[str, Any]], page: int) -> int:
    return max(
        (i for i, b in enumerate(clean_blocks) if int(b["page_number"]) <= page),
        default=len(clean_blocks) - 1,
    )


def resolve_manual_sections(sections: list[dict[str, Any]], clean_blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return copies of the chapter-map sections with `start_block_idx` / `end_block_idx` (and `block_segments`)."""
    idx_by_bid = {str(b["block_id"]): i for i, b in enumerate(clean_blocks)}
    resolved: list[dict[str, Any]] = []
    for s in sections:
        spec = dict(s)
        title_up = str(spec.get("title") or "").upper()
        if spec.get("kind") == "backmatter" and "INDEX" in title_up and "CONTENTS" not in title_up:
            spec["kind"] = "index"
        raw_segs = spec.get("segments") or []
        if raw_segs:
            blk_segs: list[tuple[int, int]] = []
            for seg in raw_segs:
                si = _anchor_index(seg.get("start_block_id"), clean_blocks, idx_by_bid, end=False)
                if si is None:
                    seg_sp = int(seg["start_page"])
                    si = next(
                        (i for i, b in enumerate(clean_blocks) if int(b["page_number"]) >= seg_sp), len(clean_blocks)
                    )
                ei = _anchor_index(seg.get("end_block_id"), clean_blocks, idx_by_bid, end=True)
                ei = (ei + 1) if ei is not None else _last_index_on_or_before(clean_blocks, int(seg["end_page"])) + 1
                if ei > si:
                    blk_segs.append((si, ei))
            if blk_segs:
                spec["block_segments"] = blk_segs
                spec["start_block_idx"] = blk_segs[0][0]
                spec["end_block_idx"] = blk_segs[-1][1]
        else:
            si = _anchor_index(spec.get("start_block_id"), clean_blocks, idx_by_bid, end=False)
            if si is not None:
                spec["start_block_idx"] = si
            ei = _anchor_index(spec.get("end_block_id"), clean_blocks, idx_by_bid, end=True)
            if ei is not None:
                spec["end_block_idx"] = ei + 1
            elif "start_block_idx" in spec:
                spec["end_block_idx"] = _last_index_on_or_before(clean_blocks, int(spec["end_page"])) + 1
        resolved.append(spec)
    return resolved

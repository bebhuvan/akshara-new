"""Turn `books/<id>/chapter_map.json` section anchors (or TOC / heading hierarchies) into kept-block slices.

A chapter map names blocks by id. Some named blocks are page furniture the compiler discards (an ornament, a
folio). Such an anchor snaps to the nearest kept block: the last kept block at or before it for an end, the first
at or after it for a start. Falling back to "the whole page" instead made a section swallow the next section's
opening, printing it twice (Opus audit 2026-11-23; DECISIONS.md D54).
"""

from __future__ import annotations

import bisect
import json
import re
from pathlib import Path
from typing import Any

from akshara.compiler.section_slicing import (
    _resolve_heading_sliced_specs,
    _resolve_toc_anchored_specs,
)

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
    raw_keys = [_order_key(str(b["block_id"])) for b in clean_blocks]
    if key is None or any(k is None for k in raw_keys):
        return None
    keys = [k for k in raw_keys if k is not None]
    if keys != sorted(keys):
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


def resolve_section_specs_from_data(
    manual_sections: list[dict[str, Any]] | None,
    clean_blocks: list[dict[str, Any]],
    folio_by_page: dict[int, str],
    page_count: int,
) -> list[dict[str, Any]]:
    """Pure section-spec resolver from optional manual chapter-map sections, TOC anchors, or headings."""
    if manual_sections:
        resolved_manual = resolve_manual_sections(manual_sections, clean_blocks)
        if clean_blocks and resolved_manual:
            first_spec = resolved_manual[0]
            first_p = int(first_spec["start_page"])
            if "start_block_idx" not in first_spec and int(clean_blocks[0]["page_number"]) < first_p:
                lead_end_idx = next(
                    (i for i, b in enumerate(clean_blocks) if int(b["page_number"]) >= first_p),
                    0,
                )
                if lead_end_idx > 0:
                    resolved_manual.insert(
                        0,
                        {
                            "kind": "frontmatter",
                            "title": "Frontmatter",
                            "start_page": int(clean_blocks[0]["page_number"]),
                            "end_page": first_p - 1,
                            "start_block_idx": 0,
                            "end_block_idx": lead_end_idx,
                        },
                    )
            last_spec = resolved_manual[-1]
            last_p = int(last_spec["end_page"])
            has_explicit_end_bid = bool(manual_sections[-1].get("end_block_id") or manual_sections[-1].get("segments"))
            if (
                not has_explicit_end_bid
                and ("end_block_idx" not in last_spec or int(last_spec["end_block_idx"]) < len(clean_blocks))
                and int(clean_blocks[-1]["page_number"]) > last_p
            ):
                tail_start_idx = max(
                    int(last_spec.get("end_block_idx") or 0),
                    next((i for i, b in enumerate(clean_blocks) if int(b["page_number"]) > last_p), len(clean_blocks)),
                )
                if tail_start_idx < len(clean_blocks):
                    resolved_manual.append(
                        {
                            "kind": "backmatter",
                            "title": "Backmatter",
                            "start_page": int(clean_blocks[tail_start_idx]["page_number"]),
                            "end_page": max(page_count, int(clean_blocks[-1]["page_number"])),
                            "start_block_idx": tail_start_idx,
                            "end_block_idx": len(clean_blocks),
                        },
                    )
            if resolved_manual and resolved_manual[-1].get("end_block_idx") == len(clean_blocks):
                resolved_manual[-1]["end_page"] = max(int(resolved_manual[-1]["end_page"]), page_count)
        return resolved_manual

    if not clean_blocks:
        return [{"kind": "chapter", "title": "Complete Text", "start_page": 1, "end_page": page_count}]

    toc_specs = _resolve_toc_anchored_specs(clean_blocks, folio_by_page, page_count)
    if toc_specs is not None:
        return toc_specs

    return _resolve_heading_sliced_specs(clean_blocks, page_count)


def resolve_section_specs(
    chapter_map_path: Path,
    clean_blocks: list[dict[str, Any]],
    folio_by_page: dict[int, str],
    page_count: int,
) -> list[dict[str, Any]]:
    manual_sections: list[dict[str, Any]] | None = None
    if chapter_map_path.is_file():
        data = json.loads(chapter_map_path.read_text(encoding="utf-8"))
        sections = data.get("sections") or []
        if sections:
            manual_sections = list(sections)
    return resolve_section_specs_from_data(manual_sections, clean_blocks, folio_by_page, page_count)

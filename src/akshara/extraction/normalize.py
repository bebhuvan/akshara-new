"""Normalize Lean Observation Wire output into canonical BlockIR."""

from __future__ import annotations

import itertools
import re
from typing import Any

from akshara.core.hashes import nfc_text
from akshara.core.tags import parse_tagged_text
from akshara.ir.block_upgrades import (
    LEADING_NOTE_MARKER_RE as LEADING_NOTE_MARKER_RE,
)
from akshara.ir.block_upgrades import (
    _split_folded_stub_subheaders as _split_folded_stub_subheaders,
)
from akshara.ir.block_upgrades import (
    _strip_stub_grouping_braces as _strip_stub_grouping_braces,
)
from akshara.ir.block_upgrades import (
    _wrap_bare_symbols_in_tagged as _wrap_bare_symbols_in_tagged,
)
from akshara.ir.block_upgrades import (
    canonicalize_footnote_label as canonicalize_footnote_label,
)
from akshara.ir.block_upgrades import (
    split_note_label_markers as split_note_label_markers,
)
from akshara.ir.block_upgrades import (
    strip_scanline_markers,
)
from akshara.ir.block_upgrades import (
    upgrade_colonial_table_blocks as upgrade_colonial_table_blocks,
)
from akshara.ir.folios import (
    LIBRARY_RESIDUE_RE as LIBRARY_RESIDUE_RE,
)
from akshara.ir.folios import (
    int_to_roman as int_to_roman,
)
from akshara.ir.folios import (
    is_binder_signature as is_binder_signature,
)
from akshara.ir.folios import (
    is_bottom_volume_signature as is_bottom_volume_signature,
)
from akshara.ir.folios import (
    is_library_or_scanner_residue as is_library_or_scanner_residue,
)
from akshara.ir.folios import (
    roman_to_int as roman_to_int,
)
from akshara.ir.folios import (
    solve_monotonic_folios as solve_monotonic_folios,
)
from akshara.ir.wire_text import CONTROL_CHARS_WARNING, strip_control_chars


def normalize_wire_page(
    wire_data: dict[str, Any],
    *,
    page_number: int,
    page_count: int,
    source_page_sha256: str,
    provenance: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Convert one `PageExtractWireOutput` dict into `(page_record, normalized_blocks)`."""
    wire_data, control_chars = strip_control_chars(wire_data)
    printed_folio = wire_data.get("printed_folio")
    printed_folio_str = nfc_text(str(printed_folio)).strip() if printed_folio is not None else None
    if not printed_folio_str or is_binder_signature(printed_folio_str, page_number):
        printed_folio_str = None

    raw_blocks = wire_data.get("blocks") or []
    page_orientation = str(wire_data.get("page_orientation") or "upright")
    yx_swapped = _detect_yx_swapped_wire_bboxes(raw_blocks, page_orientation=page_orientation)
    y0_x0_x1_y1_table = False if yx_swapped else _detect_y0_x0_x1_y1_table_bboxes(raw_blocks)
    normalized_blocks: list[dict[str, Any]] = []

    for idx, raw in enumerate(raw_blocks, start=1):
        btype = str(raw.get("type") or "body").strip()
        raw_text = strip_scanline_markers(nfc_text(str(raw.get("text") or "")))
        canonical_tagged, plain_text, spans = parse_tagged_text(raw_text)

        if btype in {
            "illustration",
            "illustration_marker",
            "caption",
            "body",
            "imprint",
        } and is_library_or_scanner_residue(plain_text, page_number, page_count):
            btype = "scanner_residue"
        elif btype == "illustration_marker":
            btype = "illustration"

        if btype == "folio" and not printed_folio_str and plain_text.strip():
            cand_folio = plain_text.strip()
            if not is_binder_signature(cand_folio, page_number):
                printed_folio_str = cand_folio

        raw_box_2d = raw.get("box_2d")
        raw_bbox = raw.get("bbox")
        if yx_swapped and raw_box_2d is None and isinstance(raw_bbox, list) and len(raw_bbox) == 4:
            raw_box_2d = raw_bbox
            raw_bbox = None
        bbox = _normalize_bbox(raw_bbox, raw_box_2d)
        if y0_x0_x1_y1_table and btype == "table_row" and bbox != [0, 0, 1000, 1000]:
            bbox = _fix_single_y0_x0_x1_y1_bbox(bbox)
        if btype in {"body", "imprint", "caption", "margin_note"} and is_bottom_volume_signature(plain_text, bbox):
            btype = "folio"
        cells = _normalize_cells(raw.get("cells"), canonical_tagged, btype)
        if btype == "table_row" and cells and not plain_text.strip():
            canonical_tagged = " | ".join(c["text"] for c in cells)
            canonical_tagged, plain_text, spans = parse_tagged_text(canonical_tagged)

        note_label = raw.get("note_label")
        if btype == "footnote":
            if note_label is not None:
                note_label = canonicalize_footnote_label(str(note_label), plain_text)
            elif not raw.get("continues_from_prev", False):
                m = LEADING_NOTE_MARKER_RE.match(canonical_tagged)
                if m:
                    inferred = (m.group(1) or m.group(2) or "").rstrip(".)").strip()
                    note_label = inferred or None

        table_role = raw.get("table_role")
        if btype == "table_row" and not table_role and cells:
            first_non_empty = next((c["plain_text"] for c in cells if c.get("plain_text", "").strip()), "")
            if re.match(r"^\s*(?:grand\s+totals?\b|totals?\s*[.…–—\-]*\s*$)", first_non_empty, re.IGNORECASE):
                table_role = "total"
            elif re.match(r"^\s*(?:sub-?totals?\b|totals?\s+\w+)", first_non_empty, re.IGNORECASE):
                table_role = "subtotal"
            else:
                table_role = "data"

        heading_level = raw.get("heading_level")
        heading_level = (int(heading_level) if heading_level in {1, 2, 3, 4} else 2) if btype == "heading" else None

        normalized_blocks.append(
            {
                "block_id": f"p{page_number:04d}-b{idx:04d}",
                "page_number": page_number,
                "reading_order": idx,
                "type": btype,
                "bbox": bbox,
                "tagged_text": canonical_tagged,
                "plain_text": plain_text,
                "style_spans": [s.to_dict() for s in spans],
                "heading_level": heading_level,
                "note_label": note_label,
                "continues_from_prev": bool(raw.get("continues_from_prev", False)),
                "continues_to_next": bool(raw.get("continues_to_next", False)),
                "table_role": table_role if btype == "table_row" else None,
                "cells": cells if btype == "table_row" else None,
            }
        )

    normalized_blocks = upgrade_colonial_table_blocks(normalized_blocks)

    page_record = {
        "page_number": page_number,
        "status": "extracted",
        "printed_folio": printed_folio_str,
        "page_orientation": str(wire_data.get("page_orientation") or "upright"),
        "warning_codes": [*(wire_data.get("warning_codes") or []), *([CONTROL_CHARS_WARNING] if control_chars else [])],
        "source_page_sha256": source_page_sha256,
        "provenance": provenance or {},
    }
    return page_record, normalized_blocks


def make_blank_page_record(page_number: int, source_page_sha256: str) -> dict[str, Any]:
    return {
        "page_number": page_number,
        "status": "blank_preflight",
        "printed_folio": None,
        "page_orientation": "upright",
        "warning_codes": ["blank_page"],
        "source_page_sha256": source_page_sha256,
        "provenance": {"stage": "preflight_blank", "cost_estimate_usd": 0.0},
    }


def make_fail_closed_page_record(page_number: int, source_page_sha256: str, reason: str) -> dict[str, Any]:
    return {
        "page_number": page_number,
        "status": "fail_closed",
        "printed_folio": None,
        "page_orientation": "upright",
        "warning_codes": ["illegible_region"],
        "source_page_sha256": source_page_sha256,
        "provenance": {"stage": "fail_closed", "reason": reason},
    }


def _detect_yx_swapped_wire_bboxes(
    raw_blocks: list[dict[str, Any]],
    *,
    page_orientation: str = "upright",
) -> bool:
    """Detect when a model emitted native `[ymin, xmin, ymax, xmax]` coordinates inside `bbox`.

    Horizontal text blocks (`table_row`, `heading`, `toc_entry`, `running_header`) are wider than tall:
    in `[x0, y0, x1, y1]`, `(b[2]-b[0]) > (b[3]-b[1])*2.5`, whereas in `[ymin, xmin, ymax, xmax]`,
    `(b[3]-b[1]) > (b[2]-b[0])*2.5` and `b[0]` increases down the page.
    On un-rotated scans of sideways broadside pages (`rotated_cw_90` / `rotated_ccw_90`), vertical
    rows legitimately have `span_13 > span_02`, so skip the swap heuristic.
    """
    if page_orientation in {"rotated_cw_90", "rotated_ccw_90"}:
        return False
    yx_votes = 0
    xy_votes = 0
    horiz_types = {"table_row", "heading", "toc_entry", "running_header", "footnote"}
    for blk in raw_blocks:
        if blk.get("box_2d") is not None:
            continue
        bb = blk.get("bbox")
        if not (isinstance(bb, list) and len(bb) == 4):
            continue
        if bb == [0, 0, 1000, 1000]:
            continue
        btype = str(blk.get("type") or "body")
        span_02 = abs(int(bb[2]) - int(bb[0]))
        span_13 = abs(int(bb[3]) - int(bb[1]))
        if btype in horiz_types or (span_02 < 90 and span_13 > 250) or (span_13 < 90 and span_02 > 250):
            if span_13 > max(120, int(span_02 * 2.5)):
                yx_votes += 1
            elif span_02 > max(120, int(span_13 * 2.5)):
                xy_votes += 1
    return yx_votes >= 2 and yx_votes > xy_votes * 2


def _detect_y0_x0_x1_y1_table_bboxes(raw_blocks: list[dict[str, Any]]) -> bool:
    """Detect when consecutive `table_row` blocks encode `[y0, x0, x1, y1]` (chaining `next.b[0] ~ prev.b[3]`)."""
    t_bbs: list[list[int]] = []
    for blk in raw_blocks:
        if blk.get("type") != "table_row" or blk.get("box_2d") is not None:
            continue
        bb = blk.get("bbox")
        if isinstance(bb, list) and len(bb) == 4 and bb != [0, 0, 1000, 1000]:
            t_bbs.append([max(0, min(1000, int(v))) for v in bb])
    if len(t_bbs) < 3:
        return False
    y0_chain_votes = 0
    xy_chain_votes = 0
    for prev_b, curr_b in itertools.pairwise(t_bbs):
        if (
            0 < prev_b[3] - prev_b[0] <= 120
            and prev_b[2] - prev_b[1] >= 120
            and 0 < curr_b[3] - curr_b[0] <= 120
            and curr_b[2] - curr_b[1] >= 120
            and curr_b[0] >= prev_b[0] + 4
            and abs(curr_b[0] - prev_b[3]) <= 20
        ):
            y0_chain_votes += 1
        if (
            0 < prev_b[3] - prev_b[1] <= 120
            and prev_b[2] - prev_b[0] >= 120
            and 0 < curr_b[3] - curr_b[1] <= 120
            and curr_b[2] - curr_b[0] >= 120
            and curr_b[1] >= prev_b[1] + 4
            and abs(curr_b[1] - prev_b[3]) <= 20
        ):
            xy_chain_votes += 1
    return y0_chain_votes >= 3 and y0_chain_votes > xy_chain_votes * 2


def _fix_single_y0_x0_x1_y1_bbox(bb: list[int]) -> list[int]:
    if len(bb) == 4 and 0 < bb[3] - bb[0] <= 140 and bb[2] - bb[1] >= 120:
        x0, y0, x1, y1 = bb[1], bb[0], bb[2], bb[3]
        return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
    return bb


def upright_table_bboxes_for_page(
    page_rows: list[dict[str, Any]],
    page_orientation: str = "upright",
    *,
    totals_block_id: str | None = None,
) -> list[list[int]]:
    """Return `[x0, y0, x1, y1]` bboxes in upright display coordinates for `page_rows`."""
    raw_bbs = [list(r.get("bbox") or [0, 0, 1000, 1000]) for r in page_rows]
    if _detect_y0_x0_x1_y1_table_bboxes(page_rows):
        raw_bbs = [_fix_single_y0_x0_x1_y1_bbox(b) for b in raw_bbs]

    valid = [b for b in raw_bbs if len(b) == 4 and b != [0, 0, 1000, 1000]]
    if not valid:
        return raw_bbs

    horiz_count = sum(1 for b in valid if (b[2] - b[0]) > (b[3] - b[1]) * 1.4)
    vert_count = sum(1 for b in valid if (b[3] - b[1]) > (b[2] - b[0]) * 1.4)

    if vert_count > horiz_count:
        # Unrotated portrait coordinates of a sideways broadside table
        orient = page_orientation if page_orientation in {"rotated_ccw_90", "rotated_cw_90"} else ""
        if not orient and totals_block_id:
            tot_bb = next(
                (b for r, b in zip(page_rows, raw_bbs, strict=False) if str(r.get("block_id")) == totals_block_id), None
            )
            other_xs = [
                b[0] for r, b in zip(page_rows, raw_bbs, strict=False) if str(r.get("block_id")) != totals_block_id
            ]
            if tot_bb and other_xs:
                orient = "rotated_ccw_90" if tot_bb[0] >= (sum(other_xs) / len(other_xs)) else "rotated_cw_90"
        if orient == "rotated_cw_90":
            return [[b[1], max(0, 1000 - b[2]), b[3], min(1000, 1000 - b[0])] for b in raw_bbs]
        return [[max(0, 1000 - b[3]), b[0], min(1000, 1000 - b[1]), b[2]] for b in raw_bbs]

    return raw_bbs


def _normalize_bbox(raw_bbox: Any, raw_box_2d: Any = None) -> list[int]:
    """Normalize `[x0, y0, x1, y1]` `bbox` or Gemini native `[ymin, xmin, ymax, xmax]` `box_2d` into `[x0, y0, x1, y1]`."""
    if isinstance(raw_box_2d, list) and len(raw_box_2d) == 4 and (raw_bbox is None or raw_bbox == [0, 0, 1000, 1000]):
        y0, x0, y1, x1 = [max(0, min(1000, int(v))) for v in raw_box_2d]
        return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
    if isinstance(raw_bbox, list) and len(raw_bbox) == 4:
        x0, y0, x1, y1 = [max(0, min(1000, int(v))) for v in raw_bbox]
        return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
    if isinstance(raw_bbox, dict):
        x0 = max(0, min(1000, int(raw_bbox.get("x0", 0))))
        y0 = max(0, min(1000, int(raw_bbox.get("y0", 0))))
        x1 = max(0, min(1000, int(raw_bbox.get("x1", 1000))))
        y1 = max(0, min(1000, int(raw_bbox.get("y1", 1000))))
        return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
    return [0, 0, 1000, 1000]


def _normalize_cells(raw_cells: Any, fallback_tagged_text: str, btype: str) -> list[dict[str, Any]] | None:
    if btype != "table_row":
        return None
    if isinstance(raw_cells, list) and raw_cells:
        out: list[dict[str, Any]] = []
        for cell in raw_cells:
            if isinstance(cell, dict):
                ctagged, cplain, _ = parse_tagged_text(strip_scanline_markers(str(cell.get("text") or "")))
                out.append(
                    {
                        "text": ctagged.strip(),
                        "plain_text": cplain.strip(),
                        "colspan": max(1, int(cell.get("colspan") or 1)),
                        "rowspan": max(1, int(cell.get("rowspan") or 1)),
                    }
                )
            else:
                ctagged, cplain, _ = parse_tagged_text(str(cell))
                out.append({"text": ctagged.strip(), "plain_text": cplain.strip(), "colspan": 1, "rowspan": 1})
        return out

    # Fallback for pipe-separated rows (e.g. legacy run imports)
    parts = (
        [seg.strip() for seg in fallback_tagged_text.split("|")]
        if "|" in fallback_tagged_text
        else [fallback_tagged_text.strip()]
    )
    result: list[dict[str, Any]] = []
    for seg in parts:
        ctagged, cplain, _ = parse_tagged_text(seg)
        result.append({"text": ctagged, "plain_text": cplain, "colspan": 1, "rowspan": 1})
    return result

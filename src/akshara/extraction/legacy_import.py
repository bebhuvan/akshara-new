"""One-way importer bringing completed `akshara_rebuild/workspace/runs/` books into `akshara_new`."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json
from akshara.core.hashes import nfc_text, sha256_json
from akshara.core.paths import RepoPaths
from akshara.core.schema import validate_data
from akshara.core.tags import parse_tagged_text, serialize_tagged_text
from akshara.extraction.normalize import (
    LEADING_NOTE_MARKER_RE,
    _normalize_bbox,
    _normalize_cells,
    is_library_or_scanner_residue,
)

LEGACY_STYLE_MAP: dict[str, str] = {
    "italic": "italic",
    "italics": "italic",
    "bold": "bold",
    "small_caps": "small_caps",
    "small-caps": "small_caps",
    "superscript": "superscript",
    "subscript": "subscript",
    "unclear": "unclear",
}

LEGACY_TYPE_MAP: dict[str, str] = {
    "page_number": "folio",
    "subheading": "heading",
    "letter_heading": "heading",
    "letter_number": "heading",
    "toc_row": "toc_entry",
    "poetry_line": "verse",
    "illustration_marker": "illustration",
    "signature": "body",
    "address_block": "body",
    "salutation": "body",
    "dateline": "body",
    "date_block": "body",
    "unknown": "body",
}

_UNICODE_SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
_UNICODE_SUP_RUN_RE = re.compile(r"([⁰¹²³⁴⁵⁶⁷⁸⁹]+)")


def _upgrade_unicode_superscripts(tagged: str) -> str:
    """Convert raw Unicode superscript digits (e.g. `¹`, `²`) into canonical `<sup>1</sup>` tags."""
    if not _UNICODE_SUP_RUN_RE.search(tagged):
        return tagged
    return _UNICODE_SUP_RUN_RE.sub(lambda m: f"<sup>{m.group(1).translate(_UNICODE_SUPERSCRIPTS)}</sup>", tagged)


def _normalize_legacy_block(
    raw: dict[str, Any],
    *,
    pnum: int,
    order_idx: int,
    page_count: int,
    first_footnote_on_page: bool,
    prev_page_had_open_footnote: bool,
    printed_folios: dict[int, str],
) -> tuple[dict[str, Any], bool, bool]:
    raw_btype = str(raw.get("type") or "body").strip()
    btype = LEGACY_TYPE_MAP.get(raw_btype, raw_btype)
    plain_raw = nfc_text(str(raw.get("text") or ""))
    legacy_spans = _convert_legacy_spans(raw.get("style_spans") or [], plain_raw)
    reconstructed_tagged = _upgrade_unicode_superscripts(serialize_tagged_text(plain_raw, legacy_spans))
    canonical_tagged, plain_text, parsed_spans = parse_tagged_text(reconstructed_tagged)

    if btype in {"illustration", "caption", "body", "imprint"} and is_library_or_scanner_residue(
        plain_text, pnum, page_count
    ):
        btype = "scanner_residue"

    if btype == "folio" and plain_text.strip() and pnum not in printed_folios:
        printed_folios[pnum] = plain_text.strip()

    cells = _normalize_cells(raw.get("cells"), canonical_tagged, btype)
    table_role = raw.get("table_role") if btype == "table_row" else None
    if btype == "table_row" and not table_role and cells:
        first_non_empty = next((c["plain_text"] for c in cells if c.get("plain_text", "").strip()), "")
        if re.match(r"^\s*(?:grand\s+totals?\b|totals?\s*[.…–—\-]*\s*$)", first_non_empty, re.IGNORECASE):
            table_role = "total"
        elif re.match(r"^\s*(?:sub-?totals?\b|totals?\s+\w+)", first_non_empty, re.IGNORECASE):
            table_role = "subtotal"
        else:
            table_role = "data"

    if btype == "heading":
        if raw.get("heading_level") in {1, 2, 3, 4}:
            heading_level = int(raw["heading_level"])
        elif raw_btype in {"letter_heading", "letter_number"} or (
            raw_btype == "heading"
            and re.match(
                r"^\s*(?:CHAPTER|BOOK|PART|LETTER|APPENDIX|PREFACE|INTRODUCTION|CONTENTS|INDEX)\b",
                plain_text,
                re.IGNORECASE,
            )
        ):
            heading_level = 1
        else:
            heading_level = 2
    else:
        heading_level = None

    continues_from_prev = bool(raw.get("continues_from_prev", False))
    continues_to_next = bool(raw.get("continues_to_next", False))
    note_label = str(raw["note_label"]).strip() if raw.get("note_label") is not None else None
    last_footnote_open: bool | None = None

    if btype == "footnote":
        if note_label is None and not continues_from_prev:
            m = LEADING_NOTE_MARKER_RE.match(canonical_tagged)
            if m:
                inferred = (m.group(1) or m.group(2) or "").rstrip(".)").strip()
                note_label = inferred or None
            else:
                m_num = re.match(r"^\s*(\d{1,2})\s+(?=[\"'“‘A-Z])", plain_text)
                if m_num:
                    note_label = m_num.group(1)
                elif first_footnote_on_page and (
                    prev_page_had_open_footnote
                    or (plain_text.strip() and (plain_text.strip()[0].islower() or plain_text.strip()[0] in "—–,;)]"))
                ):
                    continues_from_prev = True
        first_footnote_on_page = False
        stripped_fn = plain_text.rstrip()
        last_footnote_open = bool(stripped_fn) and stripped_fn[-1] not in ".;!?\"'”’)"

    block_rec = {
        "block_id": str(raw.get("block_id") or f"p{pnum:04d}-b{order_idx:04d}"),
        "page_number": pnum,
        "reading_order": order_idx,
        "type": btype,
        "bbox": _normalize_bbox(raw.get("bbox")),
        "tagged_text": canonical_tagged,
        "plain_text": plain_text,
        "style_spans": [s.to_dict() for s in parsed_spans],
        "heading_level": heading_level,
        "note_label": note_label,
        "continues_from_prev": continues_from_prev,
        "continues_to_next": continues_to_next,
        "table_role": table_role,
        "cells": cells,
    }
    return block_rec, first_footnote_on_page, bool(last_footnote_open) if last_footnote_open is not None else False


def _read_legacy_spent_usd(src_run: Path) -> float:
    src_ledger = src_run / "cost_ledger.json"
    if not src_ledger.is_file():
        return 0.0
    try:
        raw_led = json.loads(src_ledger.read_text(encoding="utf-8"))
        if isinstance(raw_led, dict):
            return float(
                raw_led.get("total_spent_usd")
                or raw_led.get("total_usd")
                or sum(
                    float(e.get("estimated_cost_usd") or e.get("cost_usd") or 0.0)
                    for e in (raw_led.get("entries") or [])
                )
            )
    except Exception:
        return 0.0
    return 0.0


def import_legacy_run(
    book_id: str,
    legacy_run_dir: str | Path,
    *,
    run_id: str | None = None,
    copy_renders: bool = False,
    paths: RepoPaths | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Convert a read-only `akshara_rebuild` run into a canonical `akshara_new` run directory."""
    repo = paths or RepoPaths.from_root()
    src_run = Path(legacy_run_dir).resolve()
    blocks_file = src_run / "ir" / "blocks.json"
    if not blocks_file.is_file():
        raise FileNotFoundError(f"Legacy blocks.json not found at {blocks_file}")

    target_run_id = run_id or f"legacy-{src_run.name}"
    dst_run = repo.run_dir(book_id, target_run_id, kind="canonical")
    (dst_run / "ir").mkdir(parents=True, exist_ok=True)
    (dst_run / "evidence").mkdir(parents=True, exist_ok=True)

    raw_legacy = json.loads(blocks_file.read_text(encoding="utf-8"))
    legacy_blocks: list[dict[str, Any]] = (
        raw_legacy if isinstance(raw_legacy, list) else list(raw_legacy.get("blocks") or [])
    )

    max_page_from_blocks = max((int(b.get("page_number") or 1) for b in legacy_blocks), default=1)
    evidence_pages_dir = src_run / "evidence" / "pages"
    evidence_files = sorted(evidence_pages_dir.glob("page_*.json")) if evidence_pages_dir.is_dir() else []
    page_count = max(max_page_from_blocks, len(evidence_files))

    by_page: dict[int, list[dict[str, Any]]] = {}
    printed_folios: dict[int, str] = {}

    for raw in legacy_blocks:
        pnum = int(raw.get("page_number") or 1)
        by_page.setdefault(pnum, []).append(raw)

    normalized_blocks: list[dict[str, Any]] = []
    prev_page_had_open_footnote = False

    for pnum in range(1, page_count + 1):
        p_raw_blocks = sorted(by_page.get(pnum, []), key=lambda b: int(b.get("reading_order") or 0))
        first_footnote_on_page = True
        last_footnote_open_on_page = False

        for order_idx, raw in enumerate(p_raw_blocks, start=1):
            block_rec, first_footnote_on_page, fn_open = _normalize_legacy_block(
                raw,
                pnum=pnum,
                order_idx=order_idx,
                page_count=page_count,
                first_footnote_on_page=first_footnote_on_page,
                prev_page_had_open_footnote=prev_page_had_open_footnote,
                printed_folios=printed_folios,
            )
            if block_rec["type"] == "footnote":
                last_footnote_open_on_page = fn_open
            normalized_blocks.append(block_rec)

        prev_page_had_open_footnote = last_footnote_open_on_page

    pages: list[dict[str, Any]] = []
    for pnum in range(1, page_count + 1):
        p_blocks = [b for b in normalized_blocks if b["page_number"] == pnum]
        only_noise = all(b["type"] in {"noise", "scanner_residue"} for b in p_blocks)
        status = "blank_preflight" if (not p_blocks or only_noise) else "extracted"
        pages.append(
            {
                "page_number": pnum,
                "status": status,
                "printed_folio": printed_folios.get(pnum),
                "page_orientation": "upright",
                "warning_codes": ["blank_page"] if status == "blank_preflight" else [],
                "source_page_sha256": sha256_json({"legacy_run": src_run.name, "page": pnum}),
                "provenance": {"imported_from": str(src_run.name)},
            }
        )

    # Import legacy page-boundary prose join decisions if present
    legacy_bounds = src_run / "review" / "page_boundaries" / "decisions.json"
    if legacy_bounds.is_file():
        raw_bounds = json.loads(legacy_bounds.read_text(encoding="utf-8"))
        converted_bounds = _convert_legacy_boundaries(raw_bounds)
        atomic_write_json(dst_run / "ir" / "continuation_decisions.json", converted_bounds)

    if copy_renders:
        src_renders = src_run / "renders" / "pages"
        if src_renders.is_dir():
            dst_renders = dst_run / "evidence" / "renders"
            dst_renders.mkdir(parents=True, exist_ok=True)
            for img in sorted(src_renders.glob("page_*.png")):
                shutil.copy2(img, dst_renders / img.name)

    envelope = {
        "version": "block-ir-v2",
        "book_id": book_id,
        "run_id": target_run_id,
        "source_pdf_sha256": None,
        "page_count": page_count,
        "pages": pages,
        "blocks": normalized_blocks,
    }
    validate_data("block_ir", envelope)
    atomic_write_json(dst_run / "ir" / "blocks.json", envelope)

    # Preserve legacy cost telemetry if present and write canonical `run_summary.json`
    legacy_spent = _read_legacy_spent_usd(src_run)

    atomic_write_json(
        dst_run / "run_summary.json",
        {
            "version": "run-summary-v1",
            "book_id": book_id,
            "run_id": target_run_id,
            "run_kind": "canonical",
            "is_partial_pages": False,
            "target_pages_count": page_count,
            "pdf_page_count": page_count,
            "status": "complete",
            "imported_from": str(src_run.name),
            "page_status_counts": {
                "extracted": sum(1 for p in pages if p["status"] == "extracted"),
                "blank_preflight": sum(1 for p in pages if p["status"] == "blank_preflight"),
            },
            "rotated_sideways_pages": [],
            "models_by_page_count": {"imported_legacy": sum(1 for p in pages if p["status"] == "extracted")},
            "block_count": len(normalized_blocks),
            "total_spent_usd": round(legacy_spent, 6),
            "run_dir": str(dst_run),
        },
    )
    return dst_run, envelope


def _convert_legacy_spans(raw_spans: list[dict[str, Any]], plain_text: str) -> list[dict[str, Any]]:
    converted: list[dict[str, Any]] = []
    for sp in raw_spans:
        raw_style = str(sp.get("style") or sp.get("kind") or "").lower()
        mapped = LEGACY_STYLE_MAP.get(raw_style)
        if not mapped:
            continue
        start = int(sp.get("start") or 0)
        end = int(sp.get("end") or 0)
        if 0 <= start < end <= len(plain_text):
            converted.append({"style": mapped, "start": start, "end": end})
    return converted


def _convert_legacy_boundaries(raw_bounds: Any) -> dict[str, Any]:
    items = raw_bounds.get("decisions") if isinstance(raw_bounds, dict) else raw_bounds
    if not isinstance(items, list):
        return {}
    out: dict[str, Any] = {}
    for item in items:
        lp = int(item.get("left_page") or item.get("page_number") or 0)
        rp = int(item.get("right_page") or (lp + 1))
        if lp <= 0:
            continue
        raw_dec = str(item.get("decision") or item.get("verdict") or "").lower()
        verdict = "join_same_paragraph" if "join" in raw_dec else "keep_separate"
        hyp = "drop_soft_hyphen" if item.get("dehyphenate") else "none"
        out[f"{lp:04d}_{rp:04d}"] = {
            "prose_join": {
                "left_block_id": item.get("left_block_id"),
                "right_block_id": item.get("right_block_id"),
                "verdict": verdict,
                "hyphen_action": hyp,
                "rationale": "imported_legacy_boundary",
            },
            "footnote_continuations": [],
            "table_continuation": {"continues_table": False, "drop_repeated_header_ids": []},
            "note_links": [],
            "margin_anchors": [],
        }
    return out

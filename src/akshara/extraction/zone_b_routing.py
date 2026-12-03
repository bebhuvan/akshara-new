"""Zone B deterministic page-level Neon routing (TRIGGER_NEON_V1) and 1:1 native-pixel
minimal span-level crop verification (CROP_SPAN_CHECK_V1).

Backed by the 6-book unseen 48-page bake-off (E13 / D96):
- TRIGGER_NEON_V1 escalates pages with `non_latin_letters >= 20` or
  `non_long_s_diacritic_share >= 1.5%` from `gemini-4-hydrogen` to `gemini-4-neon` (low),
  capturing >94% of Neon's net gains while protecting statistical tables and plain prose.
- CROP_SPAN_CHECK_V1 verifies up to `max_crops_per_page` high-risk regions on native 1:1
  crops using anchored minimal span edits (`{"old", "new"}`), never whole-block overwrites.
"""

from __future__ import annotations

import difflib
import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from akshara.core.atomic import atomic_write_json
from akshara.core.cost import CostCeilingExceeded, CostLedger, CostSlot, release_error_or_record
from akshara.core.hashes import nfc_text
from akshara.core.pricing import conservative_call_reservation_usd
from akshara.core.schema import load_prompt
from akshara.core.tags import parse_tagged_text
from akshara.extraction.normalize import normalize_wire_page
from akshara.providers.base import BatchItemRequest, ProviderError, ProviderRequest, ProviderSuccess

FURNITURE_TYPES = frozenset({"running_header", "folio", "noise", "scanner_residue"})
DEFAULT_MIN_NON_LATIN = 20
DEFAULT_MIN_DIACRITIC_SHARE = 0.015
MAX_NATIVE_CROP_EDGE = 2576


@dataclass(slots=True)
class PageScriptProfile:
    page_number: int
    non_latin_letters: int
    latin_letters: int
    diacritic_latin_letters: int
    diacritic_share: float
    should_escalate: bool
    reasons: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "page_number": self.page_number,
            "non_latin_letters": self.non_latin_letters,
            "latin_letters": self.latin_letters,
            "diacritic_latin_letters": self.diacritic_latin_letters,
            "diacritic_share": round(self.diacritic_share, 5),
            "should_escalate": self.should_escalate,
            "reasons": list(self.reasons),
        }


@dataclass(slots=True)
class CropSpanCandidate:
    crop_id: str
    page_number: int
    kind: str
    block_ids: tuple[str, ...]
    bbox_norm: tuple[int, int, int, int]
    triggers: tuple[str, ...]
    score: float
    base_text: str


def _non_latin_letter_count(text: str) -> int:
    return sum(1 for ch in text if unicodedata.category(ch)[0] == "L" and "LATIN" not in unicodedata.name(ch, "LATIN"))


def _latin_diacritic_counts(text: str) -> tuple[int, int]:
    """Return `(latin_letters, diacritic_latin_letters)` excluding U+017F long-s."""
    latin = 0
    diacritic = 0
    for ch in text:
        if unicodedata.category(ch)[0] != "L":
            continue
        if "LATIN" not in unicodedata.name(ch, "LATIN"):
            continue
        latin += 1
        if ord(ch) > 127 and ch != "\u017f":
            diacritic += 1
    return latin, diacritic


def profile_page_for_neon_routing(
    page_number: int,
    blocks: list[dict[str, Any]],
    *,
    min_non_latin: int = DEFAULT_MIN_NON_LATIN,
    min_diacritic_share: float = DEFAULT_MIN_DIACRITIC_SHARE,
) -> PageScriptProfile:
    """Compute TRIGGER_NEON_V1 routing decision purely from normalized page blocks ($0)."""
    nl_total = 0
    lat_total = 0
    diac_total = 0
    for blk in blocks:
        btype = str(blk.get("type") or "")
        if btype in FURNITURE_TYPES:
            continue
        if btype == "table_row":
            txt = " ".join(str(c.get("text") or "") for c in (blk.get("cells") or []))
        else:
            txt = str(blk.get("plain_text") or "")
        nl_total += _non_latin_letter_count(txt)
        lat_n, diac_n = _latin_diacritic_counts(txt)
        lat_total += lat_n
        diac_total += diac_n

    share = diac_total / max(1, lat_total)
    reasons: list[str] = []
    if nl_total >= min_non_latin:
        reasons.append(f"non_latin>={min_non_latin} ({nl_total})")
    if share >= min_diacritic_share:
        reasons.append(f"diacritic_share>={min_diacritic_share:.3f} ({share:.4f})")
    return PageScriptProfile(
        page_number=page_number,
        non_latin_letters=nl_total,
        latin_letters=lat_total,
        diacritic_latin_letters=diac_total,
        diacritic_share=share,
        should_escalate=bool(reasons),
        reasons=tuple(reasons),
    )


def _format_block_for_crop(blk: dict[str, Any]) -> str:
    bid = str(blk.get("block_id") or "")
    btype = str(blk.get("type") or "")
    if btype == "table_row":
        cells = blk.get("cells") or []
        parts: list[str] = []
        for c in cells:
            txt = str(c.get("text") or "").replace("\n", " / ")
            cs, rs = int(c.get("colspan") or 1), int(c.get("rowspan") or 1)
            if cs > 1 or rs > 1:
                txt += f" [cs={cs},rs={rs}]"
            parts.append(txt)
        return f"[table_row:{blk.get('table_role', 'data')} {bid}] " + " | ".join(parts)
    return f"[{btype} {bid}] {blk.get('tagged_text') or blk.get('plain_text') or ''}"


def select_crop_span_candidates(
    page_number: int,
    blocks: list[dict[str, Any]],
    *,
    max_crops_per_page: int = 3,
) -> list[CropSpanCandidate]:
    """Deterministically pick up to `max_crops_per_page` high-risk regions for 1:1 span-check."""
    content = [b for b in blocks if str(b.get("type") or "") not in FURNITURE_TYPES and b.get("bbox")]
    table_rows = [b for b in content if b.get("type") == "table_row"]
    col_counts = Counter(sum(int(c.get("colspan") or 1) for c in (r.get("cells") or [])) for r in table_rows)
    modal_cols = col_counts.most_common(1)[0][0] if col_counts else 0

    scored: list[tuple[float, int, str, tuple[str, ...], tuple[int, int, int, int], tuple[str, ...], str]] = []
    for blk in content:
        if blk.get("type") == "table_row":
            continue
        plain = str(blk.get("plain_text") or "")
        if len(plain.strip()) < 15:
            continue
        triggers: list[str] = []
        score = 0.0
        if blk.get("type") == "footnote":
            triggers.append("footnote")
            score += 3.0
        nlc = _non_latin_letter_count(plain)
        if nlc >= 4:
            triggers.append("non_latin")
            score += 2.5 + min(2.0, nlc / 40.0)
        lat_n, diac_n = _latin_diacritic_counts(plain)
        share = diac_n / max(1, lat_n)
        if share >= 0.03:
            triggers.append("diacritic_dense")
            score += 2.0 + min(2.0, share * 20.0)
        if "<unclear>" in str(blk.get("tagged_text") or ""):
            triggers.append("unclear_tag")
            score += 4.0
        if triggers:
            bb = blk["bbox"]
            box = (int(bb[0]), int(bb[1]), int(bb[2]), int(bb[3]))
            scored.append(
                (
                    score,
                    box[1],
                    "block",
                    (str(blk.get("block_id") or ""),),
                    box,
                    tuple(triggers),
                    _format_block_for_crop(blk),
                )
            )

    for start in range(0, len(table_rows), 8):
        chunk = table_rows[start : start + 8]
        triggers = ["table_strip"]
        score = 2.0
        if any(sum(int(c.get("colspan") or 1) for c in (r.get("cells") or [])) != modal_cols for r in chunk):
            triggers.append("table_ragged")
            score += 2.5
        if any(r.get("table_role") in {"header", "total"} for r in chunk):
            triggers.append("table_header_or_total")
            score += 1.5
        box = (
            min(int(r["bbox"][0]) for r in chunk),
            min(int(r["bbox"][1]) for r in chunk),
            max(int(r["bbox"][2]) for r in chunk),
            max(int(r["bbox"][3]) for r in chunk),
        )
        bids = tuple(str(r.get("block_id") or "") for r in chunk)
        text = "\n".join(_format_block_for_crop(r) for r in chunk)
        scored.append((score, box[1], "table_strip", bids, box, tuple(triggers), text))

    scored.sort(key=lambda item: (-item[0], item[1]))
    chosen = scored[:max_crops_per_page]
    return [
        CropSpanCandidate(
            crop_id=f"p{page_number:04d}__c{idx:02d}",
            page_number=page_number,
            kind=item[2],
            block_ids=item[3],
            bbox_norm=item[4],
            triggers=item[5],
            score=round(item[0], 3),
            base_text=item[6],
        )
        for idx, item in enumerate(chosen, start=1)
    ]


def _extract_json_edits(raw_text: str) -> list[dict[str, Any]] | None:
    s = raw_text.strip()
    m = re.match(r"^```(?:json)?\s*(.*?)\s*```$", s, re.S | re.I)
    if m:
        s = m.group(1).strip()
    dec = json.JSONDecoder()
    objs: list[dict[str, Any]] = []
    idx = 0
    while idx < len(s):
        if s[idx] == "{":
            try:
                obj, end = dec.raw_decode(s, idx)
                if isinstance(obj, dict) and isinstance(obj.get("edits"), list):
                    objs.append(obj)
                idx = end
                continue
            except Exception:
                pass
        idx += 1
    return list(objs[-1]["edits"]) if objs else None


def _save_native_crop(
    img_path: Path, bbox: tuple[int, int, int, int], out_path: Path, pad_norm: int = 8
) -> dict[str, Any]:
    with Image.open(img_path) as im:
        w, h = im.size
        x0 = max(0, int((bbox[0] - pad_norm) / 1000.0 * w))
        y0 = max(0, int((bbox[1] - pad_norm) / 1000.0 * h))
        x1 = min(w, int((bbox[2] + pad_norm) / 1000.0 * w))
        y1 = min(h, int((bbox[3] + pad_norm) / 1000.0 * h))
        if x1 <= x0 + 10 or y1 <= y0 + 10:
            x0, y0, x1, y1 = 0, 0, w, h
        crop = im.crop((x0, y0, x1, y1))
        cw, ch = crop.size
        downscaled = False
        if max(cw, ch) > MAX_NATIVE_CROP_EDGE:
            scale = MAX_NATIVE_CROP_EDGE / float(max(cw, ch))
            crop = crop.resize((max(1, int(cw * scale)), max(1, int(ch * scale))), Image.Resampling.LANCZOS)
            cw, ch = crop.size
            downscaled = True
        out_path.parent.mkdir(parents=True, exist_ok=True)
        crop.save(out_path, format="PNG")
    return {"pixel_box": [x0, y0, x1, y1], "crop_w": cw, "crop_h": ch, "downscaled": downscaled}


_INLINE_TAG_RE = re.compile(r"<(/?)(i|em|b|strong|sc|sup|sub|unclear)>", re.IGNORECASE)


def _has_balanced_inline_tags(text: str) -> bool:
    stack: list[str] = []
    for m in _INLINE_TAG_RE.finditer(text):
        is_close, tag = bool(m.group(1)), m.group(2).lower()
        if not is_close:
            stack.append(tag)
        elif not stack or stack[-1] != tag:
            return False
        else:
            stack.pop()
    return not stack


def _apply_edit_to_prose_block(
    blk: dict[str, Any],
    old_s: str,
    new_s: str,
    *,
    peer_plains: set[str] | None = None,
) -> tuple[dict[str, Any] | None, str]:
    tagged = str(blk.get("tagged_text") or blk.get("plain_text") or "")
    hits = tagged.count(old_s)
    if hits == 0:
        return None, "skipped_not_found"
    if hits > 1:
        return None, "skipped_not_unique"
    updated_raw = nfc_text(tagged.replace(old_s, new_s, 1))
    if not _has_balanced_inline_tags(updated_raw):
        return None, "skipped_invalid_tags"
    canonical, plain, spans = parse_tagged_text(updated_raw)
    if not plain.strip():
        return None, "skipped_block_emptied"
    _, old_plain, _ = parse_tagged_text(old_s)
    _, new_plain, _ = parse_tagged_text(new_s)
    orig_plain = str(blk.get("plain_text") or "").strip()
    if peer_plains and len(plain.strip()) >= 12 and plain.strip() in peer_plains:
        return None, "skipped_adjacent_duplicate"
    if (
        len(old_plain.strip()) >= 12
        and orig_plain
        and (len(old_plain.strip()) / max(1, len(orig_plain))) >= 0.60
        and difflib.SequenceMatcher(None, old_plain.strip(), new_plain.strip()).ratio() < 0.65
    ):
        return None, "skipped_high_rewrite"
    return {
        **blk,
        "tagged_text": canonical,
        "plain_text": plain,
        "style_spans": [sp.to_dict() for sp in spans],
    }, "applied"


def _apply_edit_to_table_row(blk: dict[str, Any], old_s: str, new_s: str) -> tuple[dict[str, Any] | None, str]:
    cells = [dict(c) for c in (blk.get("cells") or [])]
    matches: list[tuple[int, int]] = []
    for idx, cell in enumerate(cells):
        c_txt = str(cell.get("text") or "")
        cnt = c_txt.count(old_s)
        if cnt > 0:
            matches.append((idx, cnt))
    total_hits = sum(cnt for _, cnt in matches)
    if total_hits == 0:
        return None, "skipped_not_found"
    if total_hits > 1:
        return None, "skipped_not_unique"
    target_idx = matches[0][0]
    updated_cell = nfc_text(str(cells[target_idx].get("text") or "").replace(old_s, new_s, 1))
    if not _has_balanced_inline_tags(updated_cell):
        return None, "skipped_invalid_tags"
    canonical, plain, _ = parse_tagged_text(updated_cell)
    if not plain.strip():
        return None, "skipped_block_emptied"
    cells[target_idx]["text"] = canonical.strip()
    cells[target_idx]["plain_text"] = plain.strip()
    row_tagged = " | ".join(str(c.get("text") or "") for c in cells)
    row_canon, row_plain, row_spans = parse_tagged_text(row_tagged)
    return {
        **blk,
        "cells": cells,
        "tagged_text": row_canon,
        "plain_text": row_plain,
        "style_spans": [sp.to_dict() for sp in row_spans],
    }, "applied"


def apply_anchored_span_edits(
    blocks: list[dict[str, Any]],
    target_block_ids: tuple[str, ...],
    edits: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Apply unique anchored span edits safely to target blocks, logging every decision."""
    updated = [dict(b) for b in blocks]
    target_set = set(target_block_ids)
    audit_log: list[dict[str, Any]] = []

    for ed in edits:
        old_s = nfc_text(str(ed.get("old") or "")).strip()
        new_s = nfc_text(str(ed.get("new") or "")).strip()
        cat = str(ed.get("category") or "unknown")
        reason = str(ed.get("reason") or "")
        if not old_s or old_s == new_s:
            audit_log.append({"old": old_s, "new": new_s, "category": cat, "status": "skipped_noop"})
            continue
        if not new_s:
            audit_log.append(
                {
                    "old": old_s,
                    "new": new_s,
                    "category": cat,
                    "reason": reason,
                    "status": "skipped_empty_replacement",
                }
            )
            continue

        # Count occurrences across all target blocks to guarantee global uniqueness in crop
        candidate_indices: list[int] = []
        for i, blk in enumerate(updated):
            if str(blk.get("block_id") or "") not in target_set:
                continue
            if blk.get("type") == "table_row":
                if any(old_s in str(c.get("text") or "") for c in (blk.get("cells") or [])):
                    candidate_indices.append(i)
            elif old_s in str(blk.get("tagged_text") or blk.get("plain_text") or ""):
                candidate_indices.append(i)

        if not candidate_indices:
            audit_log.append({"old": old_s, "new": new_s, "category": cat, "status": "skipped_not_found"})
            continue
        if len(candidate_indices) > 1:
            audit_log.append({"old": old_s, "new": new_s, "category": cat, "status": "skipped_not_unique"})
            continue

        b_idx = candidate_indices[0]
        blk = updated[b_idx]
        if blk.get("type") == "table_row":
            new_blk, status = _apply_edit_to_table_row(blk, old_s, new_s)
        else:
            peer_plains = {
                str(other.get("plain_text") or "").strip()
                for j, other in enumerate(updated)
                if j != b_idx and str(other.get("plain_text") or "").strip()
            }
            new_blk, status = _apply_edit_to_prose_block(blk, old_s, new_s, peer_plains=peer_plains)
        if new_blk is not None and status == "applied":
            updated[b_idx] = new_blk
        audit_log.append(
            {
                "block_id": str(blk.get("block_id") or ""),
                "old": old_s,
                "new": new_s,
                "category": cat,
                "reason": reason,
                "status": status,
            }
        )
    return updated, audit_log


def _effective_png(renders_dir: Path, page_number: int, rotated_pages: set[int]) -> Path:
    oriented = renders_dir / f"page_{page_number:04d}.oriented.png"
    if page_number in rotated_pages and oriented.is_file():
        return oriented
    return renders_dir / f"page_{page_number:04d}.png"


def _record_usage(
    ledger: CostLedger,
    reserved: float | CostSlot,
    *,
    stage: str,
    prov: dict[str, Any],
    model: str,
    page_number: int,
    is_batch: bool,
) -> float:
    cost = float(prov.get("cost_estimate_usd") or 0.0)
    ledger.release_and_record(
        reserved,
        stage=stage,
        provider=str(prov.get("provider") or "gemini"),
        model=str(prov.get("model") or model),
        cost_usd=cost,
        page_number=page_number,
        input_tokens=int(prov.get("input_tokens") or 0),
        cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
        output_tokens=int(prov.get("output_tokens") or 0),
        thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
        is_batch=is_batch,
    )
    return cost


def _parse_crop_edits(res: Any) -> tuple[list[dict[str, Any]] | None, dict[str, Any]]:
    if isinstance(res, ProviderSuccess) and isinstance(res.data, dict) and isinstance(res.data.get("edits"), list):
        return list(res.data["edits"]), dict(res.provenance)
    if isinstance(res, ProviderError) and res.raw_response:
        raw_text = ""
        try:
            parts = res.raw_response["candidates"][0]["content"]["parts"]
            raw_text = "".join(str(p.get("text") or "") for p in parts if not p.get("thought"))
        except Exception:
            raw_text = "".join(
                str(b.get("text") or "")
                for b in (res.raw_response.get("content") or [])
                if isinstance(b, dict) and b.get("type") == "text"
            )
        edits = _extract_json_edits(raw_text) if raw_text else None
        return edits, dict(res.provenance or {})
    return None, {}


def _batch_fits_ceiling(
    ledger: CostLedger, *, provider_name: str, model: str, count: int, is_crop: bool = False
) -> bool:
    if ledger.ceiling_usd is None:
        return True
    est = count * 0.5 * conservative_call_reservation_usd(provider_name, model, is_crop=is_crop)
    return (ledger.total_spent_usd + est) <= ledger.ceiling_usd


def run_triggered_neon_escalation(
    *,
    escalation_provider: Any,
    primary_model: str,
    target_pages: list[int],
    total_pdf_pages: int,
    renders_dir: Path,
    rotated_pages: set[int],
    raw_dir: Path,
    preflights: dict[int, Any],
    page_records: dict[int, dict[str, Any]],
    blocks_by_page: dict[int, list[dict[str, Any]]],
    system_prompt: str,
    extract_prompt: str,
    ledger: CostLedger,
    use_batch: bool,
    routing_dir: Path,
    min_non_latin: int = DEFAULT_MIN_NON_LATIN,
    min_diacritic_share: float = DEFAULT_MIN_DIACRITIC_SHARE,
) -> dict[str, Any]:
    """Escalate TRIGGER_NEON_V1-matching pages to `escalation_provider` (low, Batch or live)."""
    esc_prov = str(getattr(escalation_provider, "name", "") or "gemini")
    esc_model = str(getattr(escalation_provider, "model", "") or "gemini-4-neon")
    profiles = [
        profile_page_for_neon_routing(
            pnum,
            blocks_by_page.get(pnum, []),
            min_non_latin=min_non_latin,
            min_diacritic_share=min_diacritic_share,
        )
        for pnum in sorted(target_pages)
        if page_records.get(pnum, {}).get("status") == "extracted"
    ]
    to_escalate = [
        prof
        for prof in profiles
        if prof.should_escalate
        and str((page_records[prof.page_number].get("provenance") or {}).get("model") or primary_model) != esc_model
    ]
    summary: dict[str, Any] = {
        "rule": "TRIGGER_NEON_V1",
        "escalation_model": esc_model,
        "evaluated_pages": len(profiles),
        "routed_pages": [p.page_number for p in to_escalate],
        "escalated_ok": 0,
        "escalated_errors": 0,
        "skipped_cost_ceiling": False,
        "cost_usd": 0.0,
        "profiles": [p.to_dict() for p in profiles if p.should_escalate],
    }
    if not to_escalate or ledger.cancelled_event.is_set():
        return summary

    routing_dir.mkdir(parents=True, exist_ok=True)
    req_by_page: dict[int, ProviderRequest] = {}
    for prof in to_escalate:
        img_path = _effective_png(renders_dir, prof.page_number, rotated_pages)
        req_by_page[prof.page_number] = ProviderRequest(
            prompt=extract_prompt,
            schema_name="page_extract_wire",
            image_paths=[str(img_path)],
            dynamic_suffix=f"Physical archival leaf {prof.page_number} of {total_pdf_pages}.",
            settings={
                "system_instruction": system_prompt,
                "media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH",
                "thinking_level": "low",
                "max_output_tokens": 65536,
            },
        )

    def _apply_neon_result(prof: PageScriptProfile, res: Any, reserved: float | CostSlot, *, is_batch: bool) -> float:
        pnum = prof.page_number
        if not isinstance(res, ProviderSuccess):
            release_error_or_record(
                ledger, reserved, "neon_routing", escalation_provider, res, page_number=pnum, is_batch=is_batch
            )
            summary["escalated_errors"] += 1
            return 0.0
        prov = dict(res.provenance)
        prov["zone_b_neon_routed"] = True
        prov["zone_b_neon_reasons"] = list(prof.reasons)
        cost = _record_usage(
            ledger, reserved, stage="neon_routing", prov=prov, model=esc_model, page_number=pnum, is_batch=is_batch
        )
        sha = str(getattr(preflights.get(pnum), "sha256", "") or page_records[pnum].get("source_page_sha256") or "")
        p_rec, p_blocks = normalize_wire_page(
            res.data, page_number=pnum, page_count=total_pdf_pages, source_page_sha256=sha, provenance=prov
        )
        page_records[pnum] = p_rec
        blocks_by_page[pnum] = p_blocks
        atomic_write_json(raw_dir / f"page_{pnum:04d}.neon_routed.json", {"wire": res.data, "provenance": prov})
        summary["escalated_ok"] += 1
        return cost

    total_cost = 0.0
    batch_capable = use_batch and len(to_escalate) >= 2 and hasattr(escalation_provider, "submit_batch_jobs")
    if batch_capable:
        if not _batch_fits_ceiling(ledger, provider_name=esc_prov, model=esc_model, count=len(to_escalate)):
            summary["skipped_cost_ceiling"] = True
            atomic_write_json(routing_dir / "neon_routing.json", summary)
            return summary
        items = [BatchItemRequest(key=f"p{p:04d}", request=req) for p, req in req_by_page.items()]
        req_by_key = {f"p{p:04d}": req for p, req in req_by_page.items()}
        shards = escalation_provider.submit_batch_jobs(
            items, routing_dir / "neon_routing_batch.jsonl", display_name="akshara-neon-route"
        )
        job_names = [str(s["job_name"]) for s in shards]
        uploaded = {str(s["job_name"]): str(s["uploaded_file_name"]) for s in shards if s.get("uploaded_file_name")}
        raw_res = escalation_provider.wait_and_collect_batches(
            job_names, req_by_key, poll_interval_s=15.0, uploaded_files_by_job=uploaded or None
        )
        for prof in to_escalate:
            total_cost += _apply_neon_result(prof, raw_res.get(f"p{prof.page_number:04d}"), 0.0, is_batch=True)
    else:
        est_call = conservative_call_reservation_usd(esc_prov, esc_model, is_crop=False)
        for prof in to_escalate:
            try:
                with ledger.slot(est_call) as slot:
                    res = escalation_provider.generate(req_by_page[prof.page_number])
                    total_cost += _apply_neon_result(prof, res, slot, is_batch=False)
            except CostCeilingExceeded:
                summary["skipped_cost_ceiling"] = True
                break

    summary["cost_usd"] = round(total_cost, 6)
    atomic_write_json(routing_dir / "neon_routing.json", summary)
    return summary


def run_crop_span_check(
    *,
    crop_provider: Any,
    target_pages: list[int],
    renders_dir: Path,
    rotated_pages: set[int],
    page_records: dict[int, dict[str, Any]],
    blocks_by_page: dict[int, list[dict[str, Any]]],
    ledger: CostLedger,
    use_batch: bool,
    crops_dir: Path,
    max_crops_per_page: int = 3,
) -> dict[str, Any]:
    """Run CROP_SPAN_CHECK_V1 on native 1:1 crops and apply unique anchored span edits."""
    crop_prov = str(getattr(crop_provider, "name", "") or "gemini")
    crop_model = str(getattr(crop_provider, "model", "") or "gemini-4-hydrogen")
    crop_prompt = load_prompt("crop_span_check")
    plan: list[CropSpanCandidate] = []
    for pnum in sorted(target_pages):
        if page_records.get(pnum, {}).get("status") != "extracted":
            continue
        plan.extend(
            select_crop_span_candidates(pnum, blocks_by_page.get(pnum, []), max_crops_per_page=max_crops_per_page)
        )

    summary: dict[str, Any] = {
        "rule": "CROP_SPAN_CHECK_V1",
        "crop_model": crop_model,
        "crop_count": len(plan),
        "applied_edits": 0,
        "skipped_edits": 0,
        "errors": 0,
        "skipped_cost_ceiling": False,
        "cost_usd": 0.0,
        "edits_log": [],
    }
    if not plan or ledger.cancelled_event.is_set():
        return summary

    crops_dir.mkdir(parents=True, exist_ok=True)
    req_by_id: dict[str, ProviderRequest] = {}
    for cand in plan:
        src_png = _effective_png(renders_dir, cand.page_number, rotated_pages)
        crop_png = crops_dir / f"{cand.crop_id}.png"
        _save_native_crop(src_png, cand.bbox_norm, crop_png, pad_norm=8)
        req_by_id[cand.crop_id] = ProviderRequest(
            prompt=crop_prompt,
            schema_name=None,
            image_paths=[str(crop_png)],
            dynamic_suffix=(
                f"Crop `{cand.crop_id}` (page {cand.page_number}).\n"
                f"BASE TRANSCRIPTION:\n{cand.base_text}\n\n"
                'Return ONLY raw valid JSON: {"edits": [...]}'
            ),
            settings={
                "media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH",
                "thinking_level": "low",
                "max_output_tokens": 4096,
            },
        )

    def _apply_crop_result(cand: CropSpanCandidate, res: Any, reserved: float | CostSlot, *, is_batch: bool) -> float:
        edits, prov = _parse_crop_edits(res)
        if edits is None:
            release_error_or_record(
                ledger, reserved, "crop_span_check", crop_provider, res, page_number=cand.page_number, is_batch=is_batch
            )
            summary["errors"] += 1
            return 0.0
        cost = _record_usage(
            ledger,
            reserved,
            stage="crop_span_check",
            prov=prov,
            model=crop_model,
            page_number=cand.page_number,
            is_batch=is_batch,
        )
        if not edits:
            return cost
        new_blocks, log_entries = apply_anchored_span_edits(blocks_by_page[cand.page_number], cand.block_ids, edits)
        blocks_by_page[cand.page_number] = new_blocks
        for entry in log_entries:
            entry["crop_id"] = cand.crop_id
            entry["page_number"] = cand.page_number
            summary["edits_log"].append(entry)
            if entry["status"] == "applied":
                summary["applied_edits"] += 1
            else:
                summary["skipped_edits"] += 1
        return cost

    total_cost = 0.0
    batch_capable = use_batch and len(plan) >= 2 and hasattr(crop_provider, "submit_batch_jobs")
    if batch_capable:
        if not _batch_fits_ceiling(ledger, provider_name=crop_prov, model=crop_model, count=len(plan), is_crop=True):
            summary["skipped_cost_ceiling"] = True
            atomic_write_json(crops_dir / "crop_span_checks.json", summary)
            return summary
        items = [BatchItemRequest(key=cid, request=req) for cid, req in req_by_id.items()]
        shards = crop_provider.submit_batch_jobs(
            items, crops_dir / "crop_span_batch.jsonl", display_name="akshara-crop-span"
        )
        job_names = [str(s["job_name"]) for s in shards]
        uploaded = {str(s["job_name"]): str(s["uploaded_file_name"]) for s in shards if s.get("uploaded_file_name")}
        results_by_id = crop_provider.wait_and_collect_batches(
            job_names, req_by_id, poll_interval_s=15.0, uploaded_files_by_job=uploaded or None
        )
        for cand in plan:
            total_cost += _apply_crop_result(cand, results_by_id.get(cand.crop_id), 0.0, is_batch=True)
    else:
        est_call = conservative_call_reservation_usd(crop_prov, crop_model, is_crop=True)
        for cand in plan:
            try:
                with ledger.slot(est_call) as slot:
                    res = crop_provider.generate(req_by_id[cand.crop_id])
                    total_cost += _apply_crop_result(cand, res, slot, is_batch=False)
            except CostCeilingExceeded:
                summary["skipped_cost_ceiling"] = True
                break

    summary["cost_usd"] = round(total_cost, 6)
    atomic_write_json(crops_dir / "crop_span_checks.json", summary)
    return summary


def run_zone_b_post_primary_levers(
    *,
    settings: dict[str, Any],
    ev_dir: Path,
    target_pages: list[int],
    total_pdf_pages: int,
    primary_provider: Any,
    primary_provider_override: Any,
    complex_rescue_override: Any,
    complex_route: tuple[str, str],
    rotated_pages: set[int],
    preflights: dict[int, Any],
    page_records: dict[int, dict[str, Any]],
    blocks_by_page: dict[int, list[dict[str, Any]]],
    system_prompt: str,
    extract_prompt: str,
    ledger: CostLedger,
    use_batch: bool,
    logger: Any,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Run opt-in TRIGGER_NEON_V1 and/or CROP_SPAN_CHECK_V1 after primary extraction."""
    from akshara.providers import build_provider

    neon_summary: dict[str, Any] | None = None
    crop_summary: dict[str, Any] | None = None
    renders_dir, raw_dir = ev_dir / "renders", ev_dir / "raw_pages"
    primary_model = str(getattr(primary_provider, "model", "") or settings.get("primary_model") or "")

    if settings.get("enable_neon_routing", False) and not ledger.cancelled_event.is_set():
        c_prov, c_model = complex_route
        esc_provider = (
            complex_rescue_override
            if complex_rescue_override is not None
            else (primary_provider if primary_provider_override is not None else build_provider(c_prov, c_model))
        )
        neon_summary = run_triggered_neon_escalation(
            escalation_provider=esc_provider,
            primary_model=primary_model,
            target_pages=target_pages,
            total_pdf_pages=total_pdf_pages,
            renders_dir=renders_dir,
            rotated_pages=rotated_pages,
            raw_dir=raw_dir,
            preflights=preflights,
            page_records=page_records,
            blocks_by_page=blocks_by_page,
            system_prompt=system_prompt,
            extract_prompt=extract_prompt,
            ledger=ledger,
            use_batch=use_batch,
            routing_dir=ev_dir / "neon_routing",
            min_non_latin=int(settings.get("neon_routing_min_non_latin") or DEFAULT_MIN_NON_LATIN),
            min_diacritic_share=float(settings.get("neon_routing_min_diacritic_share") or DEFAULT_MIN_DIACRITIC_SHARE),
        )
        if neon_summary["routed_pages"]:
            logger.info(
                "Stage 2.2 NeonRoute",
                f"TRIGGER_NEON_V1 escalated {neon_summary['escalated_ok']}/{len(neon_summary['routed_pages'])} page(s) "
                f"via {neon_summary['escalation_model']} (${neon_summary['cost_usd']:.4f})",
                routed_pages=neon_summary["routed_pages"],
            )

    if settings.get("enable_crop_span_check", False) and not ledger.cancelled_event.is_set():
        c_prov, c_model = complex_route
        crop_prov_name = str(settings.get("crop_span_provider") or c_prov or "gemini")
        crop_model_name = str(settings.get("crop_span_model") or c_model or "gemini-4-neon")
        crop_provider = (
            complex_rescue_override
            if complex_rescue_override is not None and not settings.get("crop_span_model")
            else (
                primary_provider
                if primary_provider_override is not None or crop_model_name == primary_model
                else build_provider(crop_prov_name, crop_model_name)
            )
        )
        crop_summary = run_crop_span_check(
            crop_provider=crop_provider,
            target_pages=target_pages,
            renders_dir=renders_dir,
            rotated_pages=rotated_pages,
            page_records=page_records,
            blocks_by_page=blocks_by_page,
            ledger=ledger,
            use_batch=use_batch,
            crops_dir=ev_dir / "crop_span_checks",
            max_crops_per_page=int(settings.get("crop_span_max_per_page") or 3),
        )
        if crop_summary["crop_count"]:
            logger.info(
                "Stage 2.3 CropSpan",
                f"CROP_SPAN_CHECK_V1 checked {crop_summary['crop_count']} crop(s) via {crop_summary['crop_model']} "
                f"-> applied={crop_summary['applied_edits']} skipped={crop_summary['skipped_edits']} (${crop_summary['cost_usd']:.4f})",
                applied_edits=crop_summary["applied_edits"],
            )

    return neon_summary, crop_summary

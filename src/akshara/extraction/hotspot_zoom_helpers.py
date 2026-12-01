"""Zoomed crop execution and adjudication helpers for Stage 2.5 hotspot verification."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json
from akshara.core.cost import CostCeilingExceeded, CostLedger, release_error_or_record
from akshara.core.tags import parse_tagged_text
from akshara.extraction.hotspot_column_strips import _match_column_strip_corrections
from akshara.extraction.hotspot_detectors import (
    _LEADING_SUP_NOTE_RE,
    _MULTI_DIGIT_RE,
    _resolve_unclear_spans_from_zoom,
    impossible_character_fixes,
)
from akshara.providers import ProviderRequest, ProviderSuccess
from akshara.source.pdf_ingest import compose_orientations, crop_normalized_bbox
from akshara.validation.tables import render_stitched_column_strip_crop


@dataclass(frozen=True, slots=True)
class HotspotRunContext:
    provider: Any
    prov_name: str
    model_name: str
    base_run_dir: Path
    resolved_pdf: Path
    crops_dir: Path
    raw_dir: Path
    ledger: CostLedger
    page_orient_by_num: dict[int, str]
    pre_rot_by_num: dict[int, str | None]
    system_prompt: str
    crop_prompt: str
    thinking_level: str
    service_tier: str | None
    verify_id: str
    reviewer_tag: str
    now_iso: str


def _load_cached_crop(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    cached = json.loads(path.read_text(encoding="utf-8"))
    if cached.get("ok") and isinstance(cached.get("data"), dict):
        return cached
    return None


def _format_comma_matched_number(orig_raw: str, repl_digits: str) -> str:
    if "," in orig_raw and len(orig_raw) == len(repl_digits) + orig_raw.count(","):
        digits_iter = iter(repl_digits)
        return "".join("," if ch == "," else next(digits_iter) for ch in orig_raw)
    return repl_digits


def _adjudicate_table_row_zoom(
    blk: dict[str, Any],
    btarget: dict[str, Any],
    z_blocks: list[dict[str, Any]],
    *,
    ctx: HotspotRunContext,
    pnum: int,
    bid: str,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    orig_cells = list(blk.get("cells") or [])
    z_text_all = " | ".join(
        " | ".join(str(c.get("text") or "") for c in (zb.get("cells") or [])) or str(zb.get("text") or "")
        for zb in z_blocks
    )
    z_nums = [m.replace(",", "") for m in _MULTI_DIGIT_RE.findall(z_text_all)]
    z_nums_set = set(z_nums)
    updated_cells = [dict(c) for c in orig_cells]
    changed_notes: list[str] = []
    for c_obj in updated_cells:
        orig_cell_txt = str(c_obj.get("text") or "")
        for raw_n in _MULTI_DIGIT_RE.findall(orig_cell_txt):
            norm_n = raw_n.replace(",", "")
            if len(norm_n) < 3 or norm_n in z_nums_set:
                continue
            near_zoom = [
                zn
                for zn in z_nums
                if len(zn) == len(norm_n) and sum(1 for a, b in zip(zn, norm_n, strict=False) if a != b) == 1
            ]
            if len(set(near_zoom)) == 1:
                repl_formatted = _format_comma_matched_number(raw_n, near_zoom[0])
                cur_txt = str(c_obj.get("text") or "")
                updated_txt, n_sub = re.subn(
                    rf"(?<!\d){re.escape(raw_n)}(?!\d)",
                    repl_formatted,
                    cur_txt,
                    count=1,
                )
                if n_sub:
                    c_obj["text"] = updated_txt
                    c_obj["plain_text"] = parse_tagged_text(updated_txt)[1]
                    changed_notes.append(f"{raw_n} -> {repl_formatted}")

    if changed_notes:
        corr = {
            "correction_id": f"surg-{ctx.verify_id}-{bid}",
            "page_number": pnum,
            "block_id_hint": bid,
            "anchor_text": str(blk.get("plain_text") or "")[:160],
            "op": "set_cells",
            "replacement_cells": [
                {
                    "text": str(c.get("text") or ""),
                    "colspan": int(c.get("colspan") or 1),
                    "rowspan": int(c.get("rowspan") or 1),
                }
                for c in updated_cells
            ],
            "reviewer": ctx.reviewer_tag,
            "note": f"450-DPI isolated row crop confirmed printed ink ({', '.join(changed_notes)}).",
            "created_at": ctx.now_iso,
        }
        verif = {
            "page_number": pnum,
            "block_id": bid,
            "reasons": btarget["reasons"],
            "zoom_read": z_text_all,
            "verdict": "propose_correction",
            "changes": changed_notes,
        }
        return corr, verif

    orig_nums = [n.replace(",", "") for c in orig_cells for n in _MULTI_DIGIT_RE.findall(str(c.get("text") or ""))]
    same = all(n in z_nums_set for n in orig_nums)
    return None, {
        "page_number": pnum,
        "block_id": bid,
        "reasons": btarget["reasons"],
        "zoom_read": z_text_all,
        "verdict": "confirmed_original_compositor_ink" if same else "zoom_differs_unresolved",
    }


def _adjudicate_prose_block_zoom(
    blk: dict[str, Any],
    btarget: dict[str, Any],
    z_blocks: list[dict[str, Any]],
    *,
    ctx: HotspotRunContext,
    pnum: int,
    bid: str,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    z_tagged = " ".join(str(zb.get("text") or "").strip() for zb in z_blocks if str(zb.get("text") or "").strip())
    _, z_plain, _ = parse_tagged_text(z_tagged)
    orig_tagged = str(blk.get("tagged_text") or "")
    orig_plain = str(blk.get("plain_text") or "")

    new_tagged = orig_tagged
    changed_notes: list[str] = []
    for pd in btarget["proper_noun_diffs"]:
        ext_w = pd["extracted_word"]
        if re.search(rf"(?<!\w){re.escape(ext_w)}(?!\w)", z_plain):
            continue
        for cand_w in pd["witness_candidates"]:
            if re.search(rf"(?<!\w){re.escape(cand_w)}(?!\w)", z_plain):
                updated_txt, n_sub = re.subn(rf"(?<!\w){re.escape(ext_w)}(?!\w)", cand_w, new_tagged, count=1)
                if n_sub:
                    new_tagged = updated_txt
                    changed_notes.append(f"{ext_w} -> {cand_w}")
                    break

    z_nums = [m.replace(",", "") for m in _MULTI_DIGIT_RE.findall(z_plain)]
    z_nums_set = set(z_nums)
    for nd in btarget["numeric_diffs"]:
        ext_n = nd["extracted_number"]
        norm_ext = ext_n.replace(",", "")
        if norm_ext in z_nums_set:
            continue
        near_z = [
            zn
            for zn in z_nums
            if len(zn) == len(norm_ext) and sum(1 for a, b in zip(zn, norm_ext, strict=False) if a != b) == 1
        ]
        if len(set(near_z)) == 1:
            repl_formatted = _format_comma_matched_number(ext_n, near_z[0])
            updated_txt, n_sub = re.subn(rf"(?<!\d){re.escape(ext_n)}(?!\d)", repl_formatted, new_tagged, count=1)
            if n_sub:
                new_tagged = updated_txt
                changed_notes.append(f"{ext_n} -> {repl_formatted}")

    new_tagged, impossible_notes = impossible_character_fixes(new_tagged, z_plain)
    changed_notes.extend(impossible_notes)

    if "unclear_ink_span" in btarget["reasons"] and "<unclear>" in new_tagged and "<unclear>" not in z_tagged:
        resolved_txt, n_unc = _resolve_unclear_spans_from_zoom(new_tagged, z_plain)
        if n_unc > 0 and resolved_txt != new_tagged:
            new_tagged = resolved_txt
            changed_notes.append("resolved_<unclear>_span")

    norm_z_ws = re.sub(r"\s+", " ", z_plain).strip()
    norm_o_ws = re.sub(r"\s+", " ", orig_plain).strip()
    if norm_z_ws.endswith(".") and not norm_o_ws.endswith(".") and norm_z_ws[:-1].strip() == norm_o_ws:
        new_tagged = new_tagged.rstrip() + "."
        changed_notes.append("restored_terminal_period")

    if new_tagged != orig_tagged and changed_notes:
        corr = {
            "correction_id": f"surg-{ctx.verify_id}-{bid}",
            "page_number": pnum,
            "block_id_hint": bid,
            "anchor_text": orig_plain[:160],
            "op": "set_text",
            "replacement_tagged_text": new_tagged,
            "reviewer": ctx.reviewer_tag,
            "note": f"450-DPI surgical crop confirmed printed ink ({', '.join(changed_notes)}).",
            "created_at": ctx.now_iso,
        }
        verif = {
            "page_number": pnum,
            "block_id": bid,
            "reasons": btarget["reasons"],
            "zoom_read": z_tagged,
            "verdict": "propose_correction",
            "changes": changed_notes,
        }
        return corr, verif

    same = norm_z_ws == norm_o_ws
    return None, {
        "page_number": pnum,
        "block_id": bid,
        "reasons": btarget["reasons"],
        "zoom_read": z_tagged,
        "verdict": "confirmed_original_compositor_ink" if same else "zoom_differs_unresolved",
    }


def _build_block_hint_notes(btarget: dict[str, Any], btype: str, bid: str, pnum: int) -> list[str]:
    hint_notes = [
        f"Isolated 450-DPI crop of `{btype}` block `{bid}` on physical PDF leaf {pnum}.",
        "Transcribe strictly from visible ink glyphs; NEVER smooth numbers or spellings to sequence expectations.",
    ]
    for nd in btarget["numeric_diffs"]:
        hint_notes.append(
            f"Check exact printed digits: full-page pass read `{nd['extracted_number']}` vs OCR witness {nd['witness_candidates']}."
        )
    for pd in btarget["proper_noun_diffs"]:
        hint_notes.append(
            f"Check exact printed letters: full-page pass read `{pd['extracted_word']}` vs OCR witness {pd['witness_candidates']}."
        )
    for df in btarget.get("diacritic_flecks", []):
        hint_notes.append(
            f"Check whether the accent on `{df['extracted_word']}` is genuine printed type or a paper/bleed-through ink fleck over plain `{df['bare_candidate']}`."
        )
    return hint_notes


def _record_crop_success(ctx: HotspotRunContext, reserved: Any, stage: str, pnum: int, prov: dict[str, Any]) -> None:
    ctx.ledger.release_and_record(
        reserved,
        stage=stage,
        provider=prov.get("provider", getattr(ctx.provider, "name", ctx.prov_name)),
        model=prov.get("model", getattr(ctx.provider, "model", ctx.model_name)),
        cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
        page_number=pnum,
        input_tokens=int(prov.get("input_tokens") or 0),
        cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
        output_tokens=int(prov.get("output_tokens") or 0),
        thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
    )


def _crop_settings(ctx: HotspotRunContext, max_output_tokens: int) -> dict[str, Any]:
    settings: dict[str, Any] = {
        "system_instruction": ctx.system_prompt,
        "media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH",
        "thinking_level": ctx.thinking_level or "low",
        "max_output_tokens": max_output_tokens,
    }
    if ctx.service_tier:
        settings["service_tier"] = ctx.service_tier
    return settings


def _resolve_block_crop_source(ctx: HotspotRunContext, pnum: int) -> tuple[Path, str, str | None]:
    p_orient = ctx.page_orient_by_num.get(pnum, "upright")
    oriented_png = ctx.base_run_dir / "evidence" / "renders" / f"page_{pnum:04d}.oriented.png"
    if oriented_png.is_file() and p_orient == "upright":
        return oriented_png, "upright", None
    prerot = ctx.pre_rot_by_num.get(pnum)
    crop_orient = p_orient if p_orient in {"rotated_cw_90", "rotated_ccw_90", "upside_down"} else "upright"
    return ctx.resolved_pdf, crop_orient, prerot


def verify_block_hotspots(
    block_targets: list[dict[str, Any]],
    ctx: HotspotRunContext,
    verifications: list[dict[str, Any]],
    proposed_corrections: list[dict[str, Any]],
    touched_pages: set[int],
) -> None:
    for btarget in block_targets:
        pnum = int(btarget["page_number"])
        bid = str(btarget["block_id"])
        blk = btarget["block"]
        btype = str(blk.get("type") or "body")
        raw_file = ctx.raw_dir / f"block_{bid}.json"
        cached_crop = _load_cached_crop(raw_file)
        if cached_crop is not None:
            res: Any = ProviderSuccess(
                data=cached_crop["data"],
                raw_response={},
                provenance=cached_crop.get("provenance") or {},
            )
        else:
            pad = 3 if btype == "table_row" else 10
            crop_png = ctx.crops_dir / f"crop_{bid}.png"
            block_crop_src, crop_orient, prerot = _resolve_block_crop_source(ctx, pnum)
            try:
                crop_normalized_bbox(
                    block_crop_src,
                    blk["bbox"],
                    crop_png,
                    page_number=pnum,
                    dpi=450,
                    pad_norm=pad,
                    transpose_orientation=crop_orient,
                    prerotated_orientation=prerot,
                )
                reserved = ctx.ledger.slot()
            except CostCeilingExceeded:
                break
            except Exception as exc:
                verifications.append(
                    {"page_number": pnum, "block_id": bid, "verdict": "crop_failed", "error": str(exc)}
                )
                continue
            with reserved:
                req = ProviderRequest(
                    prompt=ctx.crop_prompt,
                    schema_name="page_extract_wire",
                    image_paths=[str(crop_png)],
                    dynamic_suffix="\n".join(_build_block_hint_notes(btarget, btype, bid, pnum)),
                    settings=_crop_settings(ctx, 8192),
                )
                res = ctx.provider.generate(req)
                if not isinstance(res, ProviderSuccess):
                    release_error_or_record(
                        ctx.ledger, reserved, "surgical_hotspot_block", ctx.provider, res, page_number=pnum
                    )
                    verifications.append({"page_number": pnum, "block_id": bid, "verdict": "provider_error"})
                    continue
                prov = res.provenance
                _record_crop_success(ctx, reserved, "surgical_hotspot_block", pnum, prov)
                atomic_write_json(raw_file, {"ok": True, "data": res.data, "provenance": prov})

        touched_pages.add(pnum)
        z_blocks = res.data.get("blocks") or []
        if not z_blocks:
            verifications.append({"page_number": pnum, "block_id": bid, "verdict": "empty_zoom_response"})
            continue

        if btype == "table_row":
            corr, verif = _adjudicate_table_row_zoom(blk, btarget, z_blocks, ctx=ctx, pnum=pnum, bid=bid)
        else:
            corr, verif = _adjudicate_prose_block_zoom(blk, btarget, z_blocks, ctx=ctx, pnum=pnum, bid=bid)
        if corr is not None:
            proposed_corrections.append(corr)
        verifications.append(verif)


def _resolve_strip_crop_source(ctx: HotspotRunContext, pnum: int) -> tuple[Path, str]:
    p_orient = ctx.page_orient_by_num.get(pnum, "upright")
    oriented_png = ctx.base_run_dir / "evidence" / "renders" / f"page_{pnum:04d}.oriented.png"
    if oriented_png.is_file() and p_orient == "upright":
        return oriented_png, "upright"
    prerot = ctx.pre_rot_by_num.get(pnum)
    if prerot and p_orient != prerot:
        crop_orient = compose_orientations(prerot, p_orient)
    elif prerot:
        crop_orient = prerot
    else:
        crop_orient = p_orient if p_orient in {"rotated_cw_90", "rotated_ccw_90", "upside_down"} else "upright"
    return ctx.resolved_pdf, crop_orient


def verify_column_strip_hotspots(
    strip_targets: list[dict[str, Any]],
    ctx: HotspotRunContext,
    verifications: list[dict[str, Any]],
    proposed_corrections: list[dict[str, Any]],
    touched_pages: set[int],
) -> None:
    for ctarget in strip_targets:
        pnum = int(ctarget["page_number"])
        totals_bid = str(ctarget["totals_block_id"])
        col_idx = int(ctarget["col_idx"])
        raw_file = ctx.raw_dir / f"colstrip_p{pnum:04d}_{totals_bid}_col{col_idx + 1:02d}.json"
        cached_strip = _load_cached_crop(raw_file)
        if cached_strip is not None and isinstance(cached_strip.get("strip_meta"), dict):
            strip_meta = cached_strip["strip_meta"]
            res: Any = ProviderSuccess(
                data=cached_strip["data"],
                raw_response={},
                provenance=cached_strip.get("provenance") or {},
            )
        else:
            strip_png = ctx.crops_dir / f"crop_p{pnum:04d}_{totals_bid}_col{col_idx + 1:02d}_strip.png"
            strip_src, crop_orient = _resolve_strip_crop_source(ctx, pnum)
            try:
                strip_meta = render_stitched_column_strip_crop(
                    strip_src,
                    page_number=pnum,
                    table_bbox=ctarget["table_bbox"],
                    col_count=int(ctarget["col_count"]),
                    target_col=col_idx,
                    header_and_data_y_norm=tuple(ctarget["y_range_no_total"]),
                    out_png=strip_png,
                    dpi=450,
                    transpose_orientation=crop_orient,
                    stub_cols=int(ctarget.get("stub_cols") or 1),
                    mask_y_spans_norm=ctarget.get("mask_y_spans_norm"),
                )
                reserved = ctx.ledger.slot()
            except CostCeilingExceeded:
                break
            except Exception as exc:
                verifications.append(
                    {"page_number": pnum, "block_id": totals_bid, "verdict": "crop_failed", "error": str(exc)}
                )
                continue
            with reserved:
                win_badges = ", ".join(f"C{c:02d}" for c in strip_meta["window_cols"])
                req = ProviderRequest(
                    prompt=ctx.crop_prompt,
                    schema_name="page_extract_wire",
                    image_paths=[str(strip_png)],
                    dynamic_suffix=(
                        f"450-DPI Set-of-Mark table column strip for leaf {pnum} (`C01` stub + `{win_badges}`). "
                        "The Total row is intentionally excluded; transcribe each visible data row `[C01, "
                        f"{win_badges}]` strictly from visible ink without column shift."
                    ),
                    settings=_crop_settings(ctx, 4096),
                )
                res = ctx.provider.generate(req)
                if not isinstance(res, ProviderSuccess):
                    release_error_or_record(
                        ctx.ledger, reserved, "surgical_hotspot_column_strip", ctx.provider, res, page_number=pnum
                    )
                    continue
                prov = res.provenance
                _record_crop_success(ctx, reserved, "surgical_hotspot_column_strip", pnum, prov)
                atomic_write_json(
                    raw_file,
                    {"ok": True, "data": res.data, "provenance": prov, "strip_meta": strip_meta},
                )

        touched_pages.add(pnum)
        ctarget_with_stub = {**ctarget, "stub_cols": len(strip_meta.get("stub_cols") or [1])}
        matches = _match_column_strip_corrections(
            ctarget_with_stub, res.data.get("blocks") or [], strip_meta["window_cols"]
        )
        if matches:
            for orig_row, updated_cells, notes in matches:
                target_bid = str(orig_row["block_id"])
                proposed_corrections.append(
                    {
                        "correction_id": f"surg-{ctx.verify_id}-{target_bid}-colstrip",
                        "page_number": pnum,
                        "block_id_hint": target_bid,
                        "anchor_text": str(orig_row.get("plain_text") or "")[:160],
                        "op": "set_cells",
                        "replacement_cells": [
                            {
                                "text": str(c.get("text") or ""),
                                "colspan": int(c.get("colspan") or 1),
                                "rowspan": int(c.get("rowspan") or 1),
                            }
                            for c in updated_cells
                        ],
                        "reviewer": ctx.reviewer_tag,
                        "note": f"450-DPI Set-of-Mark column strip ({'; '.join(notes)}).",
                        "created_at": ctx.now_iso,
                    }
                )
                verifications.append(
                    {
                        "page_number": pnum,
                        "block_id": target_bid,
                        "col_idx": col_idx + 1,
                        "window_cols": strip_meta["window_cols"],
                        "verdict": "propose_column_strip_correction",
                        "changes": notes,
                    }
                )
        else:
            verifications.append(
                {
                    "page_number": pnum,
                    "block_id": totals_bid,
                    "col_idx": col_idx + 1,
                    "window_cols": strip_meta["window_cols"],
                    "verdict": "inspected_column_strip",
                }
            )


def _adjudicate_apparatus_zoom(
    atarget: dict[str, Any],
    z_blocks: list[dict[str, Any]],
    *,
    ctx: HotspotRunContext,
    pnum: int,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    z_fns = [zb for zb in z_blocks if zb.get("type") in {"footnote", "body"}]
    orig_fns = atarget["footnote_blocks"]
    missing_markers = list(atarget["missing_markers"])

    if len(z_fns) > len(orig_fns):
        for orig_fn in orig_fns:
            orig_plain_norm = re.sub(r"\s+", " ", str(orig_fn.get("plain_text") or "")).strip()
            matched_z: list[dict[str, Any]] = []
            for zb in z_fns:
                _, zp, _ = parse_tagged_text(str(zb.get("text") or ""))
                zp_body = _LEADING_SUP_NOTE_RE.sub("", zp).strip()
                if zp_body and zp_body[:24] in orig_plain_norm:
                    matched_z.append(zb)
            if len(matched_z) >= 2:
                split_specs: list[dict[str, Any]] = []
                unlabelled_indices: list[int] = []
                for s_i, zb in enumerate(matched_z):
                    zt = str(zb.get("text") or "").strip()
                    zlbl = zb.get("note_label")
                    if zlbl is None:
                        m_sup = re.match(r"^\s*<sup>([^<]+)</sup>", zt)
                        if m_sup:
                            zlbl = m_sup.group(1).strip()
                    if zlbl is None:
                        unlabelled_indices.append(s_i)
                    split_specs.append(
                        {
                            "type": "footnote",
                            "tagged_text": zt,
                            "note_label": str(zlbl) if zlbl is not None else None,
                        }
                    )
                bid = str(orig_fn["block_id"])
                corr = {
                    "correction_id": f"surg-{ctx.verify_id}-{bid}-split",
                    "page_number": pnum,
                    "block_id_hint": bid,
                    "anchor_text": str(orig_fn.get("plain_text") or "")[:160],
                    "op": "split_block",
                    "split_blocks": split_specs,
                    "reviewer": ctx.reviewer_tag,
                    "note": (
                        f"450-DPI apparatus crop split merged footnote lines "
                        f"(unnumbered line kept note_label=null; unmatched body callout: {missing_markers[0]})."
                        if (len(unlabelled_indices) == 1 and len(missing_markers) == 1)
                        else "450-DPI apparatus crop split merged physical footnote lines."
                    ),
                    "created_at": ctx.now_iso,
                }
                return corr, {
                    "page_number": pnum,
                    "block_id": "apparatus",
                    "missing_markers": missing_markers,
                    "zoom_blocks": z_fns,
                    "verdict": "propose_split_block",
                }

    return None, {
        "page_number": pnum,
        "block_id": "apparatus",
        "missing_markers": missing_markers,
        "zoom_blocks": z_fns,
        "verdict": "inspected_apparatus",
    }


def verify_apparatus_hotspots(
    apparatus_targets: list[dict[str, Any]],
    ctx: HotspotRunContext,
    verifications: list[dict[str, Any]],
    proposed_corrections: list[dict[str, Any]],
    touched_pages: set[int],
) -> None:
    for atarget in apparatus_targets:
        pnum = int(atarget["page_number"])
        raw_file = ctx.raw_dir / f"apparatus_p{pnum:04d}.json"
        cached_app = _load_cached_crop(raw_file)
        if cached_app is not None:
            res: Any = ProviderSuccess(
                data=cached_app["data"],
                raw_response={},
                provenance=cached_app.get("provenance") or {},
            )
        else:
            crop_png = ctx.crops_dir / f"crop_p{pnum:04d}_apparatus.png"
            app_src, app_orient, app_prerot = _resolve_block_crop_source(ctx, pnum)
            try:
                crop_normalized_bbox(
                    app_src,
                    atarget["bbox"],
                    crop_png,
                    page_number=pnum,
                    dpi=450,
                    pad_norm=0,
                    transpose_orientation=app_orient,
                    prerotated_orientation=app_prerot,
                )
                reserved = ctx.ledger.slot()
            except CostCeilingExceeded:
                break
            except Exception as exc:
                verifications.append(
                    {"page_number": pnum, "block_id": "apparatus", "verdict": "crop_failed", "error": str(exc)}
                )
                continue
            with reserved:
                req = ProviderRequest(
                    prompt=ctx.crop_prompt,
                    schema_name="page_extract_wire",
                    image_paths=[str(crop_png)],
                    dynamic_suffix=(
                        f"Foot-of-page apparatus band on physical PDF leaf {pnum}.\n"
                        "CRITICAL: Segment EVERY distinct physical footnote line into its own separate `footnote` block. "
                        "Never merge an unnumbered footnote line into the preceding numbered footnote, and never invent "
                        "a footnote numeral if the compositor omitted the lead slug (leave `note_label` null on unnumbered lines)."
                    ),
                    settings=_crop_settings(ctx, 8192),
                )
                res = ctx.provider.generate(req)
                if not isinstance(res, ProviderSuccess):
                    release_error_or_record(
                        ctx.ledger, reserved, "surgical_hotspot_apparatus", ctx.provider, res, page_number=pnum
                    )
                    continue
                prov = res.provenance
                _record_crop_success(ctx, reserved, "surgical_hotspot_apparatus", pnum, prov)
                atomic_write_json(raw_file, {"ok": True, "data": res.data, "provenance": prov})

        touched_pages.add(pnum)
        corr, verif = _adjudicate_apparatus_zoom(atarget, res.data.get("blocks") or [], ctx=ctx, pnum=pnum)
        if corr is not None:
            proposed_corrections.append(corr)
        verifications.append(verif)

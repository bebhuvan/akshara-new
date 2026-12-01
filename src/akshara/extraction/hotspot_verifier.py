"""Stage 2.5 Surgical 450-DPI VLM Hotspot & Witness Verifier ("VLMs Replace the Army").

Combines $0 deterministic cross-checks (`hotspot_detectors`) with targeted 450-DPI zoomed
VLM crops (`gemini-3.8-flash`, `MEDIA_RESOLUTION_ULTRA_HIGH`) to separate:
1. Authentic historical compositor foul-case slugs (preserved verbatim per AGENTS.md §D4), vs.
2. Full-page VLM autoregressive smoothing, proper-noun typos, or merged unnumbered footnotes
   (emitted as anchor-matched `correction-v2` proposals ready for `akshara intake`).
"""

from __future__ import annotations

import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.core.cost import CostCeilingExceeded, CostLedger, release_error_or_record
from akshara.core.paths import RepoPaths
from akshara.core.pricing import conservative_call_reservation_usd, ensure_priced_routes
from akshara.core.schema import load_prompt, validate_data
from akshara.core.tags import parse_tagged_text
from akshara.extraction.hotspot_column_strips import (
    _cell_norm_key as _cell_norm_key,
)
from akshara.extraction.hotspot_column_strips import (
    _compute_row_logical_cell_map as _compute_row_logical_cell_map,
)
from akshara.extraction.hotspot_column_strips import (
    _detect_two_col_stub as _detect_two_col_stub,
)
from akshara.extraction.hotspot_column_strips import (
    _is_total_or_subtotal_row as _is_total_or_subtotal_row,
)
from akshara.extraction.hotspot_column_strips import (
    _match_column_strip_correction as _match_column_strip_correction,
)
from akshara.extraction.hotspot_column_strips import (
    _match_column_strip_corrections as _match_column_strip_corrections,
)
from akshara.extraction.hotspot_column_strips import (
    _norm_stub_key as _norm_stub_key,
)
from akshara.extraction.hotspot_column_strips import (
    collect_table_column_strip_targets as collect_table_column_strip_targets,
)
from akshara.extraction.hotspot_detectors import (
    _LEADING_SUP_NOTE_RE,
    _MULTI_DIGIT_RE,
    _load_witness_preflights_for_run,
    collect_run_hotspots,
)
from akshara.extraction.hotspot_detectors import (
    _impossible_char as _impossible_char,
)
from akshara.extraction.hotspot_detectors import (
    _resolve_unclear_spans_from_zoom as _resolve_unclear_spans_from_zoom,
)
from akshara.extraction.hotspot_detectors import (
    compute_singleton_accent_flecks as compute_singleton_accent_flecks,
)
from akshara.extraction.hotspot_detectors import (
    compute_table_row_internal_disagreements as compute_table_row_internal_disagreements,
)
from akshara.extraction.hotspot_detectors import (
    compute_witness_proper_noun_diffs as compute_witness_proper_noun_diffs,
)
from akshara.extraction.hotspot_detectors import (
    impossible_character_fixes as impossible_character_fixes,
)
from akshara.proofing.ledger import record_machine_rereads
from akshara.providers import ProviderRequest, ProviderSuccess, build_provider
from akshara.source.pdf_ingest import compose_orientations, crop_normalized_bbox, resolve_page_prerotation
from akshara.validation.tables import render_stitched_column_strip_crop


def verify_existing_run_hotspots(
    book_id: str,
    *,
    verify_id: str,
    run_id: str | None = None,
    source_pdf_path: str | Path | None = None,
    cost_ceiling_usd: float = 0.05,
    model_override: str | None = None,
    thinking_level: str = "low",
    service_tier: str | None = None,
    provider_override: Any = None,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    """Run non-mutating 450-DPI surgical VLM verification on a run's hotspots and emit a `correction-v2` proposal."""
    t0 = time.monotonic()
    started_iso = datetime.now(UTC).isoformat()
    repo = paths or RepoPaths.from_root()
    book = BookConfig.load(book_id, paths=repo)
    base_run_id = book.resolve_run_id(run_id)
    base_run_dir = repo.find_run_dir(book_id, base_run_id)

    blocks_path = base_run_dir / "ir" / "blocks.json"
    if not blocks_path.is_file():
        raise FileNotFoundError(f"BlockIR not found at {blocks_path}")
    envelope = json.loads(blocks_path.read_text(encoding="utf-8"))

    resolved_pdf = book.resolve_source_pdf_path(source_pdf_path, paths=repo)
    if resolved_pdf is None or not resolved_pdf.is_file():
        raise FileNotFoundError(f"Source PDF not found for `{book_id}`; needed for 450-DPI surgical crops.")

    settings = book.resolved_extraction_settings(paths=repo)
    if model_override:
        if "/" in model_override:
            prov_name, model_name = (part.strip() for part in model_override.split("/", 1))
        else:
            prov_name, model_name = "gemini", model_override.strip()
    else:
        prov_name = str(settings.get("primary_provider") or "gemini")
        model_name = str(settings.get("primary_model") or "gemini-3.8-flash")
    if provider_override is None:
        ensure_priced_routes([(prov_name, model_name)], root=str(repo.root))
    provider = provider_override or build_provider(prov_name, model_name)

    verify_root = repo.run_dir(book_id, verify_id, kind="experiment")
    crops_dir = verify_root / "evidence" / "renders"
    crops_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = verify_root / "evidence" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    def _load_cached_crop(path: Path) -> dict[str, Any] | None:
        if not path.is_file():
            return None
        cached = json.loads(path.read_text(encoding="utf-8"))
        if cached.get("ok") and isinstance(cached.get("data"), dict):
            return cached
        return None

    crop_reserve = (
        0.004
        if getattr(provider, "name", "") == "mock"
        else conservative_call_reservation_usd(prov_name, model_name, is_crop=True, root=str(repo.root))
    )
    ledger = CostLedger(
        verify_root / "cost_ledger.json",
        ceiling_usd=cost_ceiling_usd,
        default_reservation_usd=crop_reserve,
    )

    pages = envelope.get("pages") or []
    blocks = envelope.get("blocks") or []
    page_orient_by_num = {int(p["page_number"]): str(p.get("page_orientation") or "upright") for p in pages}
    pre_rot_by_num = {
        int(p["page_number"]): resolve_page_prerotation(
            p,
            run_dir=base_run_dir,
            source_pdf_path=resolved_pdf,
        )
        for p in pages
    }
    extracted_pnums = [int(p["page_number"]) for p in pages if p.get("status") == "extracted"]
    preflights = _load_witness_preflights_for_run(base_run_dir, resolved_pdf, extracted_pnums)

    hotspots = collect_run_hotspots(pages, blocks, preflights)
    system_prompt = load_prompt("page_extract_system")
    crop_prompt = load_prompt("crop_recheck")
    now_iso = datetime.now(UTC).isoformat()
    reviewer_tag = f"surgical-vlm-450dpi:{getattr(provider, 'model', model_name)}"

    verifications: list[dict[str, Any]] = []
    proposed_corrections: list[dict[str, Any]] = []
    touched_pages: set[int] = set()

    try:
        # 1. Verify Block Hotspots (tight single-row crops for table_row to defeat sequence smoothing!)
        for btarget in hotspots["block_targets"]:
            pnum = int(btarget["page_number"])
            bid = str(btarget["block_id"])
            blk = btarget["block"]
            btype = str(blk.get("type") or "body")
            raw_file = raw_dir / f"block_{bid}.json"
            cached_crop = _load_cached_crop(raw_file)
            if cached_crop is not None:
                res: Any = ProviderSuccess(
                    data=cached_crop["data"],
                    raw_response={},
                    provenance=cached_crop.get("provenance") or {},
                )
            else:
                pad = 3 if btype == "table_row" else 10
                crop_png = crops_dir / f"crop_{bid}.png"
                p_orient = page_orient_by_num.get(pnum, "upright")
                oriented_png = base_run_dir / "evidence" / "renders" / f"page_{pnum:04d}.oriented.png"
                if oriented_png.is_file() and p_orient == "upright":
                    block_crop_src: Path = oriented_png
                    crop_orient = "upright"
                    prerot = None
                else:
                    block_crop_src = resolved_pdf
                    prerot = pre_rot_by_num.get(pnum)
                    crop_orient = (
                        p_orient if p_orient in {"rotated_cw_90", "rotated_ccw_90", "upside_down"} else "upright"
                    )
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
                    reserved = ledger.slot()
                except CostCeilingExceeded:
                    break
                except Exception as exc:
                    verifications.append(
                        {"page_number": pnum, "block_id": bid, "verdict": "crop_failed", "error": str(exc)}
                    )
                    continue
                with reserved:
                    hint_notes: list[str] = [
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

                    crop_settings: dict[str, Any] = {
                        "system_instruction": system_prompt,
                        "media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH",
                        "thinking_level": thinking_level or "low",
                        "max_output_tokens": 8192,
                    }
                    if service_tier:
                        crop_settings["service_tier"] = service_tier

                    req = ProviderRequest(
                        prompt=crop_prompt,
                        schema_name="page_extract_wire",
                        image_paths=[str(crop_png)],
                        dynamic_suffix="\n".join(hint_notes),
                        settings=crop_settings,
                    )
                    res = provider.generate(req)
                    if not isinstance(res, ProviderSuccess):
                        release_error_or_record(
                            ledger, reserved, "surgical_hotspot_block", provider, res, page_number=pnum
                        )
                        verifications.append({"page_number": pnum, "block_id": bid, "verdict": "provider_error"})
                        continue

                    prov = res.provenance
                    ledger.release_and_record(
                        reserved,
                        stage="surgical_hotspot_block",
                        provider=prov.get("provider", getattr(provider, "name", prov_name)),
                        model=prov.get("model", getattr(provider, "model", model_name)),
                        cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                        page_number=pnum,
                        input_tokens=int(prov.get("input_tokens") or 0),
                        cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                        output_tokens=int(prov.get("output_tokens") or 0),
                        thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
                    )
                    atomic_write_json(raw_file, {"ok": True, "data": res.data, "provenance": prov})
            touched_pages.add(pnum)

            z_blocks = res.data.get("blocks") or []
            if not z_blocks:
                verifications.append({"page_number": pnum, "block_id": bid, "verdict": "empty_zoom_response"})
                continue

            if btype == "table_row":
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
                            if len(zn) == len(norm_n)
                            and sum(1 for a, b in zip(zn, norm_n, strict=False) if a != b) == 1
                        ]
                        if len(set(near_zoom)) == 1:
                            repl_n = near_zoom[0]
                            if "," in raw_n and len(raw_n) == len(repl_n) + raw_n.count(","):
                                digits_iter = iter(repl_n)
                                repl_formatted = "".join("," if ch == "," else next(digits_iter) for ch in raw_n)
                            else:
                                repl_formatted = repl_n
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
                    corr_id = f"surg-{verify_id}-{bid}"
                    proposed_corrections.append(
                        {
                            "correction_id": corr_id,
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
                            "reviewer": reviewer_tag,
                            "note": f"450-DPI isolated row crop confirmed printed ink ({', '.join(changed_notes)}).",
                            "created_at": now_iso,
                        }
                    )
                    verifications.append(
                        {
                            "page_number": pnum,
                            "block_id": bid,
                            "reasons": btarget["reasons"],
                            "zoom_read": z_text_all,
                            "verdict": "propose_correction",
                            "changes": changed_notes,
                        }
                    )
                else:
                    orig_nums = [
                        n.replace(",", "")
                        for c in orig_cells
                        for n in _MULTI_DIGIT_RE.findall(str(c.get("text") or ""))
                    ]
                    same = all(n in z_nums_set for n in orig_nums)
                    verifications.append(
                        {
                            "page_number": pnum,
                            "block_id": bid,
                            "reasons": btarget["reasons"],
                            "zoom_read": z_text_all,
                            "verdict": "confirmed_original_compositor_ink" if same else "zoom_differs_unresolved",
                        }
                    )
            else:
                z_tagged = " ".join(
                    str(zb.get("text") or "").strip() for zb in z_blocks if str(zb.get("text") or "").strip()
                )
                _, z_plain, _ = parse_tagged_text(z_tagged)
                orig_tagged = str(blk.get("tagged_text") or "")
                orig_plain = str(blk.get("plain_text") or "")

                new_tagged = orig_tagged
                changed_notes = []
                for pd in btarget["proper_noun_diffs"]:
                    ext_w = pd["extracted_word"]
                    if re.search(rf"(?<!\w){re.escape(ext_w)}(?!\w)", z_plain):
                        continue
                    for cand_w in pd["witness_candidates"]:
                        if re.search(rf"(?<!\w){re.escape(cand_w)}(?!\w)", z_plain):
                            updated_txt, n_sub = re.subn(
                                rf"(?<!\w){re.escape(ext_w)}(?!\w)",
                                cand_w,
                                new_tagged,
                                count=1,
                            )
                            if n_sub:
                                new_tagged = updated_txt
                                changed_notes.append(f"{ext_w} -> {cand_w}")
                                break

                for nd in btarget["numeric_diffs"]:
                    ext_n = nd["extracted_number"]
                    norm_ext = ext_n.replace(",", "")
                    z_nums = [m.replace(",", "") for m in _MULTI_DIGIT_RE.findall(z_plain)]
                    if norm_ext not in set(z_nums):
                        near_z = [
                            zn
                            for zn in z_nums
                            if len(zn) == len(norm_ext)
                            and sum(1 for a, b in zip(zn, norm_ext, strict=False) if a != b) == 1
                        ]
                        if len(set(near_z)) == 1:
                            repl_n = near_z[0]
                            if "," in ext_n and len(ext_n) == len(repl_n) + ext_n.count(","):
                                digits_iter = iter(repl_n)
                                repl_formatted = "".join("," if ch == "," else next(digits_iter) for ch in ext_n)
                            else:
                                repl_formatted = repl_n
                            updated_txt, n_sub = re.subn(
                                rf"(?<!\d){re.escape(ext_n)}(?!\d)",
                                repl_formatted,
                                new_tagged,
                                count=1,
                            )
                            if n_sub:
                                new_tagged = updated_txt
                                changed_notes.append(f"{ext_n} -> {repl_formatted}")

                new_tagged, impossible_notes = impossible_character_fixes(new_tagged, z_plain)
                changed_notes.extend(impossible_notes)

                if (
                    "unclear_ink_span" in btarget["reasons"]
                    and "<unclear>" in new_tagged
                    and "<unclear>" not in z_tagged
                ):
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
                    corr_id = f"surg-{verify_id}-{bid}"
                    proposed_corrections.append(
                        {
                            "correction_id": corr_id,
                            "page_number": pnum,
                            "block_id_hint": bid,
                            "anchor_text": orig_plain[:160],
                            "op": "set_text",
                            "replacement_tagged_text": new_tagged,
                            "reviewer": reviewer_tag,
                            "note": f"450-DPI surgical crop confirmed printed ink ({', '.join(changed_notes)}).",
                            "created_at": now_iso,
                        }
                    )
                    verifications.append(
                        {
                            "page_number": pnum,
                            "block_id": bid,
                            "reasons": btarget["reasons"],
                            "zoom_read": z_tagged,
                            "verdict": "propose_correction",
                            "changes": changed_notes,
                        }
                    )
                else:
                    # "Confirmed" only when the close-up reads the same text; a difference no rule can settle is left
                    # for a person with the close-up reading attached, never reported as confirmation.
                    same = re.sub(r"\s+", " ", z_plain).strip() == re.sub(r"\s+", " ", orig_plain).strip()
                    verifications.append(
                        {
                            "page_number": pnum,
                            "block_id": bid,
                            "reasons": btarget["reasons"],
                            "zoom_read": z_tagged,
                            "verdict": "confirmed_original_compositor_ink" if same else "zoom_differs_unresolved",
                        }
                    )

        # 1b. Verify Table Column-Strip Hotspots (450-DPI [Stub | Col k-1..k+1] without Total row, Law D22)
        for ctarget in hotspots.get("column_strip_targets") or []:
            pnum = int(ctarget["page_number"])
            totals_bid = str(ctarget["totals_block_id"])
            col_idx = int(ctarget["col_idx"])
            raw_file = raw_dir / f"colstrip_p{pnum:04d}_{totals_bid}_col{col_idx + 1:02d}.json"
            cached_strip = _load_cached_crop(raw_file)
            if cached_strip is not None and isinstance(cached_strip.get("strip_meta"), dict):
                strip_meta = cached_strip["strip_meta"]
                res = ProviderSuccess(
                    data=cached_strip["data"],
                    raw_response={},
                    provenance=cached_strip.get("provenance") or {},
                )
            else:
                strip_png = crops_dir / f"crop_p{pnum:04d}_{totals_bid}_col{col_idx + 1:02d}_strip.png"
                p_orient = page_orient_by_num.get(pnum, "upright")
                oriented_png = base_run_dir / "evidence" / "renders" / f"page_{pnum:04d}.oriented.png"
                if oriented_png.is_file() and p_orient == "upright":
                    strip_src: Path = oriented_png
                    crop_orient = "upright"
                else:
                    strip_src = resolved_pdf
                    prerot = pre_rot_by_num.get(pnum)
                    if prerot and p_orient != prerot:
                        crop_orient = compose_orientations(prerot, p_orient)
                    elif prerot:
                        crop_orient = prerot
                    else:
                        crop_orient = (
                            p_orient if p_orient in {"rotated_cw_90", "rotated_ccw_90", "upside_down"} else "upright"
                        )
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
                    reserved = ledger.slot()
                except CostCeilingExceeded:
                    break
                except Exception as exc:
                    verifications.append(
                        {"page_number": pnum, "block_id": totals_bid, "verdict": "crop_failed", "error": str(exc)}
                    )
                    continue
                with reserved:
                    win_badges = ", ".join(f"C{c:02d}" for c in strip_meta["window_cols"])
                    c_settings: dict[str, Any] = {
                        "system_instruction": system_prompt,
                        "media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH",
                        "thinking_level": thinking_level or "low",
                        "max_output_tokens": 4096,
                    }
                    if service_tier:
                        c_settings["service_tier"] = service_tier
                    req = ProviderRequest(
                        prompt=crop_prompt,
                        schema_name="page_extract_wire",
                        image_paths=[str(strip_png)],
                        dynamic_suffix=(
                            f"450-DPI Set-of-Mark table column strip for leaf {pnum} (`C01` stub + `{win_badges}`). "
                            "The Total row is intentionally excluded; transcribe each visible data row `[C01, "
                            f"{win_badges}]` strictly from visible ink without column shift."
                        ),
                        settings=c_settings,
                    )
                    res = provider.generate(req)
                    if not isinstance(res, ProviderSuccess):
                        release_error_or_record(
                            ledger, reserved, "surgical_hotspot_column_strip", provider, res, page_number=pnum
                        )
                        continue
                    prov = res.provenance
                    ledger.release_and_record(
                        reserved,
                        stage="surgical_hotspot_column_strip",
                        provider=prov.get("provider", getattr(provider, "name", prov_name)),
                        model=prov.get("model", getattr(provider, "model", model_name)),
                        cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                        page_number=pnum,
                        input_tokens=int(prov.get("input_tokens") or 0),
                        cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                        output_tokens=int(prov.get("output_tokens") or 0),
                        thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
                    )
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
                            "correction_id": f"surg-{verify_id}-{target_bid}-colstrip",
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
                            "reviewer": reviewer_tag,
                            "note": f"450-DPI Set-of-Mark column strip ({'; '.join(notes)}).",
                            "created_at": now_iso,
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

        # 2. Verify Apparatus-Band Hotspots (e.g. merged unnumbered footnote lines)
        for atarget in hotspots["apparatus_targets"]:
            pnum = int(atarget["page_number"])
            raw_file = raw_dir / f"apparatus_p{pnum:04d}.json"
            cached_app = _load_cached_crop(raw_file)
            if cached_app is not None:
                res = ProviderSuccess(
                    data=cached_app["data"],
                    raw_response={},
                    provenance=cached_app.get("provenance") or {},
                )
            else:
                crop_png = crops_dir / f"crop_p{pnum:04d}_apparatus.png"
                p_orient = page_orient_by_num.get(pnum, "upright")
                oriented_png = base_run_dir / "evidence" / "renders" / f"page_{pnum:04d}.oriented.png"
                if oriented_png.is_file() and p_orient == "upright":
                    app_src: Path = oriented_png
                    app_orient = "upright"
                    app_prerot = None
                else:
                    app_src = resolved_pdf
                    app_prerot = pre_rot_by_num.get(pnum)
                    app_orient = (
                        p_orient if p_orient in {"rotated_cw_90", "rotated_ccw_90", "upside_down"} else "upright"
                    )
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
                    reserved = ledger.slot()
                except CostCeilingExceeded:
                    break
                except Exception as exc:
                    verifications.append(
                        {"page_number": pnum, "block_id": "apparatus", "verdict": "crop_failed", "error": str(exc)}
                    )
                    continue
                with reserved:
                    app_settings: dict[str, Any] = {
                        "system_instruction": system_prompt,
                        "media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH",
                        "thinking_level": thinking_level or "low",
                        "max_output_tokens": 8192,
                    }
                    if service_tier:
                        app_settings["service_tier"] = service_tier

                    req = ProviderRequest(
                        prompt=crop_prompt,
                        schema_name="page_extract_wire",
                        image_paths=[str(crop_png)],
                        dynamic_suffix=(
                            f"Foot-of-page apparatus band on physical PDF leaf {pnum}.\n"
                            "CRITICAL: Segment EVERY distinct physical footnote line into its own separate `footnote` block. "
                            "Never merge an unnumbered footnote line into the preceding numbered footnote, and never invent "
                            "a footnote numeral if the compositor omitted the lead slug (leave `note_label` null on unnumbered lines)."
                        ),
                        settings=app_settings,
                    )
                    res = provider.generate(req)
                    if not isinstance(res, ProviderSuccess):
                        release_error_or_record(
                            ledger, reserved, "surgical_hotspot_apparatus", provider, res, page_number=pnum
                        )
                        continue

                    prov = res.provenance
                    ledger.release_and_record(
                        reserved,
                        stage="surgical_hotspot_apparatus",
                        provider=prov.get("provider", getattr(provider, "name", prov_name)),
                        model=prov.get("model", getattr(provider, "model", model_name)),
                        cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                        page_number=pnum,
                        input_tokens=int(prov.get("input_tokens") or 0),
                        cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                        output_tokens=int(prov.get("output_tokens") or 0),
                        thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
                    )
                    atomic_write_json(raw_file, {"ok": True, "data": res.data, "provenance": prov})
            touched_pages.add(pnum)

            z_fns = [zb for zb in (res.data.get("blocks") or []) if zb.get("type") in {"footnote", "body"}]
            orig_fns = atarget["footnote_blocks"]
            missing_markers = list(atarget["missing_markers"])

            split_emitted = False
            if len(z_fns) > len(orig_fns):
                # Locate an original footnote block whose text spans two or more zoomed footnote lines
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
                        # Diplomatic fidelity (AGENTS.md §D4): never invent or bracket-insert a footnote
                        # label (`[21]`) when the compositor omitted the lead slug; keep `note_label: None`
                        # and record any candidate callout parity hint strictly in the editorial note.

                        bid = str(orig_fn["block_id"])
                        proposed_corrections.append(
                            {
                                "correction_id": f"surg-{verify_id}-{bid}-split",
                                "page_number": pnum,
                                "block_id_hint": bid,
                                "anchor_text": str(orig_fn.get("plain_text") or "")[:160],
                                "op": "split_block",
                                "split_blocks": split_specs,
                                "reviewer": reviewer_tag,
                                "note": (
                                    f"450-DPI apparatus crop split merged footnote lines "
                                    f"(unnumbered line kept note_label=null; unmatched body callout: {missing_markers[0]})."
                                    if (len(unlabelled_indices) == 1 and len(missing_markers) == 1)
                                    else "450-DPI apparatus crop split merged physical footnote lines."
                                ),
                                "created_at": now_iso,
                            }
                        )
                        split_emitted = True
                        break

            verifications.append(
                {
                    "page_number": pnum,
                    "block_id": "apparatus",
                    "missing_markers": missing_markers,
                    "zoom_blocks": z_fns,
                    "verdict": "propose_split_block" if split_emitted else "inspected_apparatus",
                }
            )
    finally:
        ledger.flush()

    proposal_doc = {
        "version": "correction-v2",
        "book_id": book_id,
        "run_id": base_run_id,
        "reviewer": reviewer_tag,
        "generated_by": "verify-hotspots",
        "corrections": proposed_corrections,
    }
    validate_data("correction_and_proof", proposal_doc)

    verif_path = atomic_write_json(
        verify_root / "evidence" / "surgical_hotspot_verifications.json",
        {
            "book_id": book_id,
            "base_run_id": base_run_id,
            "verify_id": verify_id,
            "reviewer": reviewer_tag,
            "hotspot_counts": {
                "block_targets": len(hotspots["block_targets"]),
                "column_strip_targets": len(hotspots.get("column_strip_targets") or []),
                "apparatus_targets": len(hotspots["apparatus_targets"]),
                "numeric_diffs": hotspots["numeric_diff_count"],
                "proper_noun_diffs": hotspots["proper_noun_diff_count"],
            },
            "verifications": verifications,
        },
    )
    from akshara.proofing.corrections import load_book_corrections, prepare_post_correction_blocks

    proposal_path = atomic_write_json(verify_root / "evidence" / "proposal.correction-v2.json", proposal_doc)
    post_blocks, _ = prepare_post_correction_blocks(
        list(blocks),
        load_book_corrections(book_id, paths=repo),
        run_dir=base_run_dir,
        book_id=book_id,
        pages=pages,
        paths=repo,
    )
    reread_result = record_machine_rereads(book_id, verif_path, pages=pages, blocks=post_blocks, paths=repo)

    stage_spend: dict[str, float] = {}
    for entry in ledger.entries:
        st = str(entry.get("stage") or "surgical_hotspot")
        stage_spend[st] = round(stage_spend.get(st, 0.0) + float(entry.get("cost_usd") or 0.0), 6)

    m_label = str(getattr(provider, "model", model_name))
    summary = {
        "version": "run-summary-v1",
        "book_id": book_id,
        "run_id": verify_id,
        "base_run_id": base_run_id,
        "run_kind": "experiment",
        "is_partial_pages": True,
        "target_pages_count": len(touched_pages),
        "pdf_page_count": int(envelope.get("page_count") or len(pages)),
        "status": "halted_cost_ceiling" if ledger.cancelled_event.is_set() else "complete",
        "started_at": started_iso,
        "completed_at": datetime.now(UTC).isoformat(),
        "duration_seconds": round(time.monotonic() - t0, 2),
        "page_status_counts": {"extracted": len(touched_pages)},
        "models_by_page_count": {m_label: len(verifications)} if verifications else {},
        "hotspot_verifications_count": len(verifications),
        "proposed_corrections_count": len(proposed_corrections),
        "total_spent_usd": round(ledger.total_spent_usd, 6),
        "spend_by_stage_usd": stage_spend,
        "verifications_path": str(verif_path),
        "proposal_path": str(proposal_path),
        "reread_pages_recorded": reread_result["recorded_pages"],
        "run_dir": str(verify_root),
    }
    atomic_write_json(verify_root / "run_summary.json", summary)
    return summary


__all__ = [
    "_impossible_char",
    "_match_column_strip_correction",
    "_match_column_strip_corrections",
    "_resolve_unclear_spans_from_zoom",
    "collect_run_hotspots",
    "collect_table_column_strip_targets",
    "compute_singleton_accent_flecks",
    "compute_table_row_internal_disagreements",
    "compute_witness_proper_noun_diffs",
    "impossible_character_fixes",
    "verify_existing_run_hotspots",
]

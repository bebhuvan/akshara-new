"""Selective Pro table adjudicator and 450-DPI blind totals strip witness checks."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json
from akshara.core.cost import CostCeilingExceeded, CostLedger, release_error_or_record
from akshara.core.pricing import estimate_cost_usd
from akshara.core.schema import load_prompt
from akshara.extraction.normalize import normalize_wire_page
from akshara.extraction.page_requests import (
    effective_page_png as _effective_page_png,
)
from akshara.extraction.page_requests import (
    wire_plain_text as _wire_plain_text,
)
from akshara.extraction.wire_vetoes import _veto_corrupted_wire_page
from akshara.providers import BatchItemRequest, GeminiProvider, ProviderError, ProviderRequest, ProviderSuccess
from akshara.source.pdf_ingest import crop_normalized_bbox, resolve_page_prerotation
from akshara.source.sideways_table import detect_sideways_orientation, orient_sideways_page
from akshara.validation.scripts_and_orthography import should_veto_rescue_diacritic_loss
from akshara.validation.tables import totals_cells_materially_disagree, validate_tables

_MULTI_DIGIT_RE = re.compile(r"\b\d[\d,]{2,}\b")


def _run_pro_table_adjudicator(
    *,
    complex_provider: Any,
    renders_dir: Path,
    rotated_pages: set[int] | None = None,
    adjud_dir: Path,
    preflights: dict[int, Any],
    total_pdf_pages: int,
    system_prompt: str,
    ledger: CostLedger,
    page_records: dict[int, dict[str, Any]],
    blocks_by_page: dict[int, list[dict[str, Any]]],
    declared_scripts: frozenset[str] = frozenset(),
) -> list[dict[str, Any]]:
    """Re-read table pages where validators found `table_total_mismatch` with the book's complex model (opt-in, D22)."""
    flat_blocks = [blk for p in sorted(blocks_by_page) for blk in blocks_by_page[p]]
    initial_items = validate_tables(flat_blocks)
    mismatches_by_page: dict[int, list[str]] = {}
    for fnd in initial_items:
        if fnd.category == "table_total_mismatch" and fnd.page_number > 0:
            mismatches_by_page.setdefault(int(fnd.page_number), []).append(str(fnd.message))

    if not mismatches_by_page:
        return []

    adjudicate_prompt = load_prompt("table_adjudicate")
    records: list[dict[str, Any]] = []
    for pnum in sorted(mismatches_by_page):
        adjud_file = adjud_dir / f"page_{pnum:04d}.json"
        if adjud_file.is_file():
            continue
        png_path = _effective_page_png(renders_dir, pnum, rotated_pages)
        pf = preflights.get(pnum)
        if not png_path.is_file() or pf is None:
            continue

        try:
            reserved = ledger.slot(0.025)
        except CostCeilingExceeded:
            break
        with reserved:
            diag_lines = "\n".join(f"- {m}" for m in mismatches_by_page[pnum][:8])
            req = ProviderRequest(
                prompt=adjudicate_prompt,
                schema_name="page_extract_wire",
                image_paths=[str(png_path)],
                dynamic_suffix=(
                    f"Physical PDF leaf {pnum} of {total_pdf_pages}.\n"
                    f"Initial pass arithmetic discrepancy notes (re-read visible ink only; never fabricate totals):\n{diag_lines}"
                ),
                settings={
                    "system_instruction": system_prompt,
                    "media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH",
                    "thinking_level": "low",
                    "max_output_tokens": 65536,
                },
            )
            res = complex_provider.generate(req)
            if not isinstance(res, ProviderSuccess):
                release_error_or_record(
                    ledger, reserved, "pro_table_adjudicate", complex_provider, res, page_number=pnum
                )
                records.append({"page_number": pnum, "accepted": False, "reason": "provider_error"})
                continue

            prov = res.provenance
            ledger.release_and_record(
                reserved,
                stage="pro_table_adjudicate",
                provider=prov.get("provider", complex_provider.name),
                model=prov.get("model", complex_provider.model),
                cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                page_number=pnum,
                input_tokens=int(prov.get("input_tokens") or 0),
                cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                output_tokens=int(prov.get("output_tokens") or 0),
                thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
            )

        veto_reason = _veto_corrupted_wire_page(res.data, pf, declared_scripts=declared_scripts)
        if veto_reason is not None:
            records.append({"page_number": pnum, "accepted": False, "reason": veto_reason})
            continue

        primary_page_text = (
            " ".join(str(b.get("plain_text") or "") for b in blocks_by_page.get(pnum, []) if b.get("plain_text"))
            or pf.witness_text
        )
        if should_veto_rescue_diacritic_loss(primary_page_text, _wire_plain_text(res.data)):
            records.append({"page_number": pnum, "accepted": False, "reason": "diacritic_loss_veto"})
            continue

        cand_rec, cand_blocks = normalize_wire_page(
            res.data,
            page_number=pnum,
            page_count=total_pdf_pages,
            source_page_sha256=pf.source_page_sha256,
            provenance=prov,
        )
        old_blocks = blocks_by_page.get(pnum, [])
        if len(cand_blocks) < max(1, int(len(old_blocks) * 0.6)):
            records.append({"page_number": pnum, "accepted": False, "reason": "block_drop_guard"})
            continue

        before_cnt = len(mismatches_by_page[pnum])
        after_items = validate_tables(cand_blocks)
        after_cnt = sum(1 for f in after_items if f.category == "table_total_mismatch")
        if after_cnt <= before_cnt:
            atomic_write_json(adjud_file, {"wire": res.data, "provenance": prov})
            page_records[pnum] = cand_rec
            blocks_by_page[pnum] = cand_blocks
            records.append(
                {
                    "page_number": pnum,
                    "accepted": True,
                    "mismatches_before": before_cnt,
                    "mismatches_after": after_cnt,
                    "model": prov.get("model", complex_provider.model),
                }
            )
        else:
            records.append(
                {
                    "page_number": pnum,
                    "accepted": False,
                    "reason": "mismatches_increased",
                    "mismatches_before": before_cnt,
                    "mismatches_after": after_cnt,
                }
            )
    return records


def _compute_witness_numeric_diffs(
    blocks_by_page: dict[int, list[dict[str, Any]]],
    preflights: dict[int, Any],
) -> list[dict[str, Any]]:
    """$0 cross-check comparing multi-digit numbers in VLM blocks against the embedded PDF OCR witness."""
    findings: list[dict[str, Any]] = []
    for pnum, blocks in sorted(blocks_by_page.items()):
        pf = preflights.get(pnum)
        if pf is None or pf.witness_char_count < 60:
            continue
        wit_nums = {m.replace(",", "") for m in _MULTI_DIGIT_RE.findall(pf.witness_text)}
        if not wit_nums:
            continue
        for blk in blocks:
            if blk.get("type") in {"running_header", "folio", "scanner_residue", "noise"}:
                continue
            for raw_num in _MULTI_DIGIT_RE.findall(blk.get("plain_text", "")):
                norm_num = raw_num.replace(",", "")
                if norm_num in wit_nums or len(norm_num) < 3:
                    continue
                close = [
                    w
                    for w in wit_nums
                    if len(w) == len(norm_num) and sum(1 for a, b in zip(w, norm_num, strict=False) if a != b) == 1
                ]
                if close:
                    findings.append(
                        {
                            "page_number": pnum,
                            "block_id": blk["block_id"],
                            "extracted_number": raw_num,
                            "witness_candidates": sorted(close)[:3],
                        }
                    )
    return findings


def _resolve_totals_strip_crop_source(
    pnum: int,
    bbox: list[int],
    *,
    pdf_path: Path,
    renders_dir: Path,
    totals_strip_dir: Path,
    rotated_pages: set[int],
    preflights: dict[int, Any] | None,
    page_records: dict[int, dict[str, Any]] | None,
    page_orient: str,
) -> tuple[Path, str, str | None]:
    pf = (preflights or {}).get(pnum)
    transpose_orient = "upright"
    prerot_orient: str | None = None
    if pnum in rotated_pages:
        oriented_png = renders_dir / f"page_{pnum:04d}.oriented.png"
        if oriented_png.is_file():
            crop_src = oriented_png
        elif pdf_path.is_file():
            crop_src = pdf_path
            prerot_orient = resolve_page_prerotation(
                (page_records or {}).get(pnum),
                run_dir=totals_strip_dir.parent.parent,
                source_pdf_path=pdf_path,
            )
            if page_orient in {"rotated_cw_90", "rotated_ccw_90", "upside_down"}:
                transpose_orient = page_orient
        else:
            crop_src = _effective_page_png(renders_dir, pnum, rotated_pages)
    elif (
        pf is not None and getattr(pf, "likely_sideways", False) and (bbox[2] - bbox[0]) > 2 * max(1, bbox[3] - bbox[1])
    ):
        raw_png = renders_dir / f"page_{pnum:04d}.png"
        oriented_png = renders_dir / f"page_{pnum:04d}.oriented.png"
        if raw_png.is_file() and not oriented_png.is_file():
            orientation = detect_sideways_orientation(raw_png, getattr(pf, "witness_text", ""))
            orient_sideways_page(raw_png, orientation, oriented_png)
        crop_src = oriented_png if oriented_png.is_file() else pdf_path
    else:
        crop_src = pdf_path
        if page_orient in {"rotated_cw_90", "rotated_ccw_90", "upside_down"}:
            transpose_orient = page_orient
    return crop_src, transpose_orient, prerot_orient


def _execute_batch_totals_strips(
    provider: GeminiProvider,
    pending_strips: list[tuple[str, int, Path, Path, ProviderRequest]],
    totals_strip_dir: Path,
    ledger: CostLedger,
) -> dict[str, dict[str, Any]]:
    strip_wire_by_key: dict[str, dict[str, Any]] = {}
    batch_meta_path = totals_strip_dir / "totals_strip_batch_job.json"
    items = [BatchItemRequest(key=key, request=req) for key, _, _, _, req in pending_strips]
    req_by_key = {key: req for key, _, _, _, req in pending_strips}
    strip_keys = [key for key, *_ in pending_strips]
    saved_meta: dict[str, Any] = {}
    if batch_meta_path.is_file():
        saved_meta = json.loads(batch_meta_path.read_text(encoding="utf-8"))
        meta_ok = (
            (not saved_meta.get("model") or saved_meta.get("model") == provider.model)
            and (saved_meta.get("strip_keys") is None or list(saved_meta.get("strip_keys")) == strip_keys)
            and (saved_meta.get("strip_count") is None or int(saved_meta.get("strip_count")) == len(pending_strips))
        )
        if not meta_ok:
            saved_meta = {}

    shards: list[dict[str, Any]] | None = None
    if saved_meta and (saved_meta.get("complete") or ("job_name" in saved_meta and "shards" not in saved_meta)):
        shards = list(saved_meta.get("shards") or [{"job_name": str(saved_meta["job_name"])}])
    else:
        run_submission = True
        if ledger.ceiling_usd is not None:
            est_batch = estimate_cost_usd(
                provider.pricing_family,
                provider.model,
                input_tokens=len(pending_strips) * 1400,
                output_tokens=len(pending_strips) * 250,
                is_batch=True,
            )
            if (ledger.total_spent_usd + est_batch) > ledger.ceiling_usd:
                run_submission = False
        if run_submission:
            shards = provider.submit_batch_jobs(
                items,
                totals_strip_dir / "totals_strip_batch_requests.jsonl",
                display_name=f"akshara-totals-{totals_strip_dir.parent.parent.name}",
                existing_shards=saved_meta.get("shards"),
                on_shard_submitted=lambda partial: atomic_write_json(
                    batch_meta_path,
                    {
                        "shards": partial,
                        "complete": False,
                        "model": provider.model,
                        "strip_keys": strip_keys,
                        "strip_count": len(pending_strips),
                    },
                ),
            )
            atomic_write_json(
                batch_meta_path,
                {
                    "shards": shards,
                    "complete": True,
                    "model": provider.model,
                    "strip_keys": strip_keys,
                    "strip_count": len(pending_strips),
                },
            )

    if shards:
        job_names = [str(s["job_name"]) for s in shards]
        uploaded_by_job = {
            str(s["job_name"]): str(s["uploaded_file_name"]) for s in shards if s.get("uploaded_file_name")
        }
        strip_collect_kw: dict[str, Any] = {"uploaded_files_by_job": uploaded_by_job or None}
        if type(provider).wait_and_collect_batches is GeminiProvider.wait_and_collect_batches:
            strip_collect_kw["raw_output_dir"] = totals_strip_dir / "batch_outputs"
        batch_results = provider.wait_and_collect_batches(job_names, req_by_key, **strip_collect_kw)
        for key, pnum, _, saved, _ in pending_strips:
            res = batch_results.get(key)
            if isinstance(res, ProviderSuccess):
                prov = res.provenance
                ledger.release_and_record(
                    0.0,
                    stage="blind_totals_strip_batch",
                    provider=prov.get("provider", provider.name),
                    model=prov.get("model", provider.model),
                    cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                    page_number=pnum,
                    input_tokens=int(prov.get("input_tokens") or 0),
                    cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                    output_tokens=int(prov.get("output_tokens") or 0),
                    thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
                    is_batch=True,
                )
                atomic_write_json(saved, {"wire": res.data, "provenance": prov})
                strip_wire_by_key[key] = res.data
            elif isinstance(res, ProviderError):
                release_error_or_record(
                    ledger, 0.0, "blind_totals_strip_batch", provider, res, page_number=pnum, is_batch=True
                )
    return strip_wire_by_key


def _run_blind_totals_strip_checks(
    *,
    provider: Any,
    pdf_path: Path,
    renders_dir: Path,
    rotated_pages: set[int],
    preflights: dict[int, Any] | None = None,
    page_records: dict[int, dict[str, Any]] | None = None,
    blocks_by_page: dict[int, list[dict[str, Any]]],
    totals_strip_dir: Path,
    system_prompt: str,
    ledger: CostLedger,
    use_batch: bool = False,
) -> list[dict[str, Any]]:
    """Crop isolated `total` rows at 450 DPI without addends above to defeat autoregressive self-reconciliation."""
    findings: list[dict[str, Any]] = []
    crop_prompt = load_prompt("crop_recheck")
    all_rows: list[tuple[int, dict[str, Any], Path, Path, str]] = []
    pending_strips: list[tuple[str, int, Path, Path, ProviderRequest]] = []
    strip_wire_by_key: dict[str, dict[str, Any]] = {}

    for pnum, blocks in sorted(blocks_by_page.items()):
        page_orient = str(((page_records or {}).get(pnum) or {}).get("page_orientation") or "upright")
        for blk in blocks:
            if blk.get("type") != "table_row" or blk.get("table_role") != "total":
                continue
            bbox = blk.get("bbox") or [0, 0, 1000, 1000]
            if bbox == [0, 0, 1000, 1000]:
                continue
            strip_png = totals_strip_dir / f"p{pnum:04d}_{blk['block_id']}_totals_strip.png"
            saved = strip_png.with_suffix(".json")
            key = f"strip_{pnum:04d}_{blk['block_id']}"
            all_rows.append((pnum, blk, strip_png, saved, key))
            if saved.is_file():
                strip_wire_by_key[key] = json.loads(saved.read_text(encoding="utf-8"))["wire"]
                continue

            crop_src, transpose_orient, prerot_orient = _resolve_totals_strip_crop_source(
                pnum,
                bbox,
                pdf_path=pdf_path,
                renders_dir=renders_dir,
                totals_strip_dir=totals_strip_dir,
                rotated_pages=rotated_pages,
                preflights=preflights,
                page_records=page_records,
                page_orient=page_orient,
            )
            crop_normalized_bbox(
                crop_src,
                bbox,
                strip_png,
                page_number=pnum,
                dpi=450,
                pad_norm=6,
                transpose_orientation=transpose_orient,
                prerotated_orientation=prerot_orient,
            )
            req = ProviderRequest(
                prompt=crop_prompt,
                schema_name="page_extract_wire",
                image_paths=[str(strip_png)],
                dynamic_suffix="Isolated TOTAL row strip; read every cell strictly from visible ink.",
                settings={
                    "system_instruction": system_prompt,
                    "media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH",
                    "thinking_level": "low",
                    "max_output_tokens": 8192,
                },
            )
            pending_strips.append((key, pnum, strip_png, saved, req))

    if use_batch and isinstance(provider, GeminiProvider) and len(pending_strips) >= 15:
        strip_wire_by_key.update(_execute_batch_totals_strips(provider, pending_strips, totals_strip_dir, ledger))
    else:
        for key, pnum, _, saved, req in pending_strips:
            try:
                reserved = ledger.slot(0.004)
            except CostCeilingExceeded:
                break
            with reserved:
                res = provider.generate(req)
                if not isinstance(res, ProviderSuccess):
                    release_error_or_record(ledger, reserved, "blind_totals_strip", provider, res, page_number=pnum)
                    continue
                prov = res.provenance
                ledger.release_and_record(
                    reserved,
                    stage="blind_totals_strip",
                    provider=prov.get("provider", provider.name),
                    model=prov.get("model", provider.model),
                    cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                    page_number=pnum,
                    input_tokens=int(prov.get("input_tokens") or 0),
                    cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                    output_tokens=int(prov.get("output_tokens") or 0),
                    thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
                )
            atomic_write_json(saved, {"wire": res.data, "provenance": prov})
            strip_wire_by_key[key] = res.data

    for pnum, blk, strip_png, _, key in all_rows:
        strip_wire = strip_wire_by_key.get(key)
        if not strip_wire:
            continue
        strip_blocks = strip_wire.get("blocks") or []
        if strip_blocks and strip_blocks[0].get("cells"):
            blind_cells = [str(c.get("text") or "").strip() for c in strip_blocks[0]["cells"]]
            full_cells = [str(c.get("plain_text") or c.get("text") or "").strip() for c in (blk.get("cells") or [])]
            if blind_cells and full_cells and totals_cells_materially_disagree(full_cells, blind_cells):
                findings.append(
                    {
                        "page_number": pnum,
                        "block_id": blk["block_id"],
                        "full_page_total_cells": full_cells,
                        "blind_strip_total_cells": blind_cells,
                        "strip_image": str(strip_png),
                    }
                )
    return findings

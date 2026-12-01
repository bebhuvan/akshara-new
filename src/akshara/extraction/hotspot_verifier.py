"""Stage 2.5 Surgical 450-DPI VLM Hotspot & Witness Verifier ("VLMs Replace the Army").

Combines $0 deterministic cross-checks (`hotspot_detectors`) with targeted 450-DPI zoomed
VLM crops (`gemini-3.8-flash`, `MEDIA_RESOLUTION_ULTRA_HIGH`) to separate:
1. Authentic historical compositor foul-case slugs (preserved verbatim per AGENTS.md §D4), vs.
2. Full-page VLM autoregressive smoothing, proper-noun typos, or merged unnumbered footnotes
   (emitted as anchor-matched `correction-v2` proposals ready for `akshara intake`).
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.core.cost import CostLedger
from akshara.core.paths import RepoPaths
from akshara.core.pricing import conservative_call_reservation_usd, ensure_priced_routes
from akshara.core.schema import load_prompt, validate_data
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
    _impossible_char as _impossible_char,
)
from akshara.extraction.hotspot_detectors import (
    _load_witness_preflights_for_run,
    collect_run_hotspots,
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
from akshara.extraction.hotspot_zoom_helpers import (
    HotspotRunContext,
    verify_apparatus_hotspots,
    verify_block_hotspots,
    verify_column_strip_hotspots,
)
from akshara.proofing.corrections import load_book_corrections, prepare_post_correction_blocks
from akshara.proofing.ledger import record_machine_rereads
from akshara.providers import build_provider
from akshara.source.pdf_ingest import resolve_page_prerotation


def _resolve_verifier_route(
    settings: dict[str, Any],
    model_override: str | None,
) -> tuple[str, str]:
    if model_override:
        if "/" in model_override:
            prov_name, model_name = (part.strip() for part in model_override.split("/", 1))
            return prov_name, model_name
        return "gemini", model_override.strip()
    prov_name = str(settings.get("primary_provider") or "gemini")
    model_name = str(settings.get("primary_model") or "gemini-3.8-flash")
    return prov_name, model_name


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
    prov_name, model_name = _resolve_verifier_route(settings, model_override)
    if provider_override is None:
        ensure_priced_routes([(prov_name, model_name)], root=str(repo.root))
    provider = provider_override or build_provider(prov_name, model_name)

    verify_root = repo.run_dir(book_id, verify_id, kind="experiment")
    crops_dir = verify_root / "evidence" / "renders"
    crops_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = verify_root / "evidence" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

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
    reviewer_tag = f"surgical-vlm-450dpi:{getattr(provider, 'model', model_name)}"
    ctx = HotspotRunContext(
        provider=provider,
        prov_name=prov_name,
        model_name=model_name,
        base_run_dir=base_run_dir,
        resolved_pdf=resolved_pdf,
        crops_dir=crops_dir,
        raw_dir=raw_dir,
        ledger=ledger,
        page_orient_by_num=page_orient_by_num,
        pre_rot_by_num=pre_rot_by_num,
        system_prompt=load_prompt("page_extract_system"),
        crop_prompt=load_prompt("crop_recheck"),
        thinking_level=thinking_level,
        service_tier=service_tier,
        verify_id=verify_id,
        reviewer_tag=reviewer_tag,
        now_iso=datetime.now(UTC).isoformat(),
    )

    verifications: list[dict[str, Any]] = []
    proposed_corrections: list[dict[str, Any]] = []
    touched_pages: set[int] = set()

    try:
        verify_block_hotspots(hotspots["block_targets"], ctx, verifications, proposed_corrections, touched_pages)
        verify_column_strip_hotspots(
            hotspots.get("column_strip_targets") or [],
            ctx,
            verifications,
            proposed_corrections,
            touched_pages,
        )
        verify_apparatus_hotspots(
            hotspots["apparatus_targets"],
            ctx,
            verifications,
            proposed_corrections,
            touched_pages,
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

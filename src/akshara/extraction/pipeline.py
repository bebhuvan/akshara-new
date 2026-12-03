"""Gemini-optimized extraction pipeline: Preflight (+ optional Files API BookMap) -> Concurrent/Batch Primary
(with Explicit Context Caching & crash-resume) -> Closed-Loop Pro Table Adjudicator -> $0 Witness Numeric Diff
-> 450-DPI Blind Totals Strip Witness -> Selective 2-Page Continuation Arbiter.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.core.cost import CostLedger
from akshara.core.hashes import sha256_bytes
from akshara.core.paths import RepoPaths
from akshara.core.pricing import conservative_call_reservation_usd, ensure_priced_routes
from akshara.core.run_log import RunLogger
from akshara.core.schema import load_prompt, validate_data
from akshara.core.scripts import normalize_declared_scripts
from akshara.extraction.batch_runner import has_reusable_batch_job, run_gemini_batch_primary
from akshara.extraction.book_map_and_witness import (
    _backup_page_matches_primary as _backup_page_matches_primary,
)
from akshara.extraction.book_map_and_witness import (
    _count_page_unclear_spans as _count_page_unclear_spans,
)
from akshara.extraction.book_map_and_witness import (
    _format_book_map_hint,
    _run_backup_witness_unclear_swaps,
    _run_or_load_book_map,
)
from akshara.extraction.continuation_arbiter import (
    _build_arbiter_request as _build_arbiter_request,
)
from akshara.extraction.continuation_arbiter import (
    _deterministic_boundary_decision as _deterministic_boundary_decision,
)
from akshara.extraction.continuation_arbiter import (
    _run_selective_continuation_arbiter as _run_selective_continuation_arbiter,
)
from akshara.extraction.hotspot_verifier import compute_witness_proper_noun_diffs
from akshara.extraction.line_wraps import resolve_book_line_wraps
from akshara.extraction.live_runner import _run_concurrent_live_primary
from akshara.extraction.normalize import (
    make_blank_page_record,
    normalize_wire_page,
)
from akshara.extraction.page_requests import (
    effective_page_png as _effective_page_png,
)
from akshara.extraction.page_requests import (
    fix_upside_down_prerotated_page as _fix_upside_down_prerotated_page,
)
from akshara.extraction.page_rescue import (
    _detect_two_column_vertical_gutter_norm as _detect_two_column_vertical_gutter_norm,
)
from akshara.extraction.page_rescue import (
    _find_horizontal_whitespace_cut_norm as _find_horizontal_whitespace_cut_norm,
)
from akshara.extraction.page_rescue import (
    _rescue_failed_page as _rescue_failed_page,
)
from akshara.extraction.page_rescue import (
    _rescue_recitation_split_bands as _rescue_recitation_split_bands,
)
from akshara.extraction.spelling_note import pages_read_as_tables, plan_spelling_note
from akshara.extraction.table_witness import (
    _compute_witness_numeric_diffs,
    _run_blind_totals_strip_checks,
    _run_pro_table_adjudicator,
)
from akshara.extraction.wire_vetoes import (
    _CSX_MOJIBAKE_CHARS as _CSX_MOJIBAKE_CHARS,
)
from akshara.extraction.wire_vetoes import (
    _clean_witness_alpha_chars as _clean_witness_alpha_chars,
)
from akshara.extraction.wire_vetoes import (
    _has_csx_s_caron_vowel_slip as _has_csx_s_caron_vowel_slip,
)
from akshara.extraction.wire_vetoes import (
    _is_scanner_frontispiece_wire as _is_scanner_frontispiece_wire,
)
from akshara.extraction.wire_vetoes import (
    _iter_wire_texts as _iter_wire_texts,
)
from akshara.extraction.wire_vetoes import (
    _strip_csx_mojibake as _strip_csx_mojibake,
)
from akshara.extraction.wire_vetoes import (
    _veto_corrupted_wire_page as _veto_corrupted_wire_page,
)
from akshara.extraction.wire_vetoes import (
    _wire_has_cjk_token_leak as _wire_has_cjk_token_leak,
)
from akshara.extraction.wire_vetoes import (
    _wire_has_csx_mojibake as _wire_has_csx_mojibake,
)
from akshara.extraction.wire_vetoes import (
    _wire_has_cyrillic_leak as _wire_has_cyrillic_leak,
)
from akshara.extraction.wire_vetoes import (
    _wire_has_raw_control_chars as _wire_has_raw_control_chars,
)
from akshara.extraction.zone_b_routing import run_zone_b_post_primary_levers
from akshara.providers import (
    AnthropicProvider,
    GeminiProvider,
    build_provider,
)
from akshara.providers.gemini import gemini_supports_explicit_cache
from akshara.source.pdf_ingest import (
    compute_pdf_sha256,
    inspect_and_render_page,
    page_uses_jbig2,
    pdf_page_count,
)
from akshara.source.sideways_table import detect_sideways_orientation, orient_sideways_page

_MULTI_DIGIT_RE = re.compile(r"\b\d[\d,]{2,}\b")


def run_extraction_pipeline(
    book: BookConfig,
    pdf_path: str | Path,
    run_dir: str | Path,
    *,
    pages: list[int] | None = None,
    use_batch: bool = False,
    run_book_map: bool = False,
    max_workers: int | None = None,
    cost_ceiling_usd: float | None = None,
    primary_provider_override: Any = None,
    rescue_provider_override: Any = None,
    complex_rescue_override: Any = None,
    backup_fetch_override: Callable[[str, int, Path], dict[str, Any]] | None = None,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    """Execute end-to-end extraction for `pages` (or full PDF) into `run_dir`."""
    repo = paths or RepoPaths.from_root()
    pdf_path = Path(pdf_path)
    run_root = Path(run_dir)
    run_root.mkdir(parents=True, exist_ok=True)

    lock_path = run_root / "run.lock"
    lock_fh = lock_path.open("a+", encoding="utf-8")
    try:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        lock_fh.close()
        raise RuntimeError(f"Another extraction process holds active lock on {run_root}") from exc

    ledger_holder: list[CostLedger] = []
    try:
        lock_fh.seek(0)
        lock_fh.truncate()
        lock_fh.write(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "book_id": book.book_id,
                    "run_id": run_root.name,
                    "started_at": datetime.now(UTC).isoformat(),
                }
            )
            + "\n"
        )
        lock_fh.flush()
        return _run_extraction_pipeline_locked(
            book=book,
            pdf_path=pdf_path,
            run_root=run_root,
            repo=repo,
            pages=pages,
            use_batch=use_batch,
            run_book_map=run_book_map,
            max_workers=max_workers,
            cost_ceiling_usd=cost_ceiling_usd,
            primary_provider_override=primary_provider_override,
            rescue_provider_override=rescue_provider_override,
            complex_rescue_override=complex_rescue_override,
            backup_fetch_override=backup_fetch_override,
            ledger_out=ledger_holder,
        )
    finally:
        if ledger_holder:
            with contextlib.suppress(Exception):
                ledger_holder[0].flush()
        # Never unlink `run.lock`: keeping one permanent inode prevents a 3-process flock race
        # where one waiter locks the unlinked inode while a third process creates and locks a new inode.
        with contextlib.suppress(OSError):
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
        lock_fh.close()


def _refuse_jbig2_masked_pages(doc: Any, target_pages: list[int], pdf_path: Path) -> None:
    """Stop before any render or model call when the visible glyphs come from a JBIG2 mask (DECISIONS D23).

    Lossy JBIG2 stores one digit's shape for another (Dutt p. 314: print 15,043, mask 15,048), so no reader
    can recover the print from such a page. `akshara fetch-archive` builds a `.originals.pdf` from the camera JP2s.
    """
    masked = [p for p in target_pages if page_uses_jbig2(doc[p - 1])]
    if masked:
        raise ValueError(
            f"{pdf_path.name}: {len(masked)} of {len(target_pages)} page(s) draw their text from a JBIG2 mask "
            f"(first: {masked[:8]}), which can swap digits. Build clean originals with `akshara fetch-archive` "
            "and point book.toml at them."
        )


def _resolve_pipeline_providers(
    settings: dict[str, Any],
    repo: RepoPaths,
    *,
    primary_provider_override: Any,
    rescue_provider_override: Any,
) -> tuple[Any, Any, Any, Any, str, str, str, str]:
    primary_prov_name = str(settings.get("primary_provider") or "gemini")
    primary_model = str(settings.get("primary_model") or "gemini-3.8-flash")
    sec_prov_name = str(settings.get("secondary_fallback_provider") or "gemini")
    sec_model = str(settings.get("secondary_fallback_model") or "gemini-4-neon")
    tert_prov_name = str(settings.get("tertiary_fallback_provider") or "gemini")
    raw_tert_model = settings.get("tertiary_fallback_model", "gemini-3.8-flash")
    tert_model = str(raw_tert_model).strip() if raw_tert_model is not None else "gemini-3.8-flash"
    complex_prov_name = str(settings.get("complex_rescue_provider") or "gemini")
    complex_model = str(settings.get("complex_rescue_model") or "gemini-4-neon")
    arbiter_model = str(settings.get("continuation_arbiter_model") or "gemini-3.8-flash")

    if primary_provider_override is None:
        priced_routes = [
            (primary_prov_name, primary_model),
            (sec_prov_name, sec_model),
            (complex_prov_name, complex_model),
        ]
        if primary_prov_name == "gemini":
            priced_routes.append(("gemini", arbiter_model))
        if tert_model:
            priced_routes.append((tert_prov_name, tert_model))
        if settings.get("enable_crop_span_check", False):
            cs_prov = str(settings.get("crop_span_provider") or primary_prov_name)
            cs_model = str(settings.get("crop_span_model") or primary_model or "gemini-4-hydrogen")
            priced_routes.append((cs_prov, cs_model))
        ensure_priced_routes(priced_routes, root=str(repo.root))

    primary_provider = primary_provider_override or build_provider(primary_prov_name, primary_model)
    if isinstance(primary_provider, GeminiProvider) and getattr(primary_provider, "model", "") != arbiter_model:
        arbiter_provider: Any = build_provider("gemini", arbiter_model)
    else:
        arbiter_provider = primary_provider
    fallbacks_allowed = (
        bool(settings.get("allow_fallback_models", True)) and getattr(primary_provider, "name", "") != "mock"
    )
    eff_primary_model = str(getattr(primary_provider, "model", "") or primary_model)
    if rescue_provider_override is not None:
        secondary_fallback = rescue_provider_override
        tertiary_fallback = None
    elif fallbacks_allowed:
        secondary_fallback = (
            build_provider(sec_prov_name, sec_model)
            if sec_model and (sec_prov_name, sec_model) != (primary_prov_name, eff_primary_model)
            else None
        )
        is_tert_distinct = bool(tert_model) and (tert_prov_name, tert_model) not in {
            (primary_prov_name, eff_primary_model),
            (sec_prov_name, sec_model),
        }
        tertiary_fallback = build_provider(tert_prov_name, tert_model) if is_tert_distinct else None
    else:
        secondary_fallback = None
        tertiary_fallback = None
    return (
        primary_provider,
        arbiter_provider,
        secondary_fallback,
        tertiary_fallback,
        primary_prov_name,
        primary_model,
        complex_prov_name,
        complex_model,
    )


def _run_preflight_stage(
    pdf_path: Path,
    target_pages: list[int],
    total_pdf_pages: int,
    render_dpi: int,
    settings: dict[str, Any],
    book_map_sideways: set[int],
    run_root: Path,
) -> tuple[
    dict[int, Any], list[int], set[int], dict[int, str], dict[int, dict[str, Any]], dict[int, list[dict[str, Any]]]
]:
    import pymupdf as fitz

    ev_dir = run_root / "evidence"
    renders_dir, witness_dir = ev_dir / "renders", ev_dir / "witnesses"
    raw_dir, adjud_dir = ev_dir / "raw_pages", ev_dir / "pro_adjudications"
    preflights: dict[int, Any] = {}
    extract_candidates: list[int] = []
    rotated_pages: set[int] = set()
    pre_rot_by_page: dict[int, str] = {}
    page_records: dict[int, dict[str, Any]] = {}
    blocks_by_page: dict[int, list[dict[str, Any]]] = {}

    with fitz.open(pdf_path) as open_doc:
        _refuse_jbig2_masked_pages(open_doc, target_pages, pdf_path)
        for pnum in target_pages:
            png_path = renders_dir / f"page_{pnum:04d}.png"
            wit_path = witness_dir / f"page_{pnum:04d}.txt"
            pf = inspect_and_render_page(
                pdf_path, pnum, png_path, dpi=render_dpi, out_witness_txt=wit_path, doc=open_doc, reuse_existing=True
            )
            preflights[pnum] = pf
            if (pf.likely_sideways or pnum in book_map_sideways) and settings.get("detect_sideways_tables", False):
                oriented_png = renders_dir / f"page_{pnum:04d}.oriented.png"
                orientation = detect_sideways_orientation(png_path, pf.witness_text)
                orient_sideways_page(png_path, orientation, oriented_png, preview_dir=ev_dir / "sideways_previews")
                rotated_pages.add(pnum)
                pre_rot_by_page[pnum] = orientation

            cached_adjud = adjud_dir / f"page_{pnum:04d}.json"
            cached_raw = raw_dir / f"page_{pnum:04d}.json"
            if cached_adjud.is_file() and settings.get("dual_witness_on_tables", False):
                saved = json.loads(cached_adjud.read_text(encoding="utf-8"))
                p_rec, p_blocks = normalize_wire_page(
                    saved["wire"],
                    page_number=pnum,
                    page_count=total_pdf_pages,
                    source_page_sha256=pf.source_page_sha256,
                    provenance=saved.get("provenance"),
                )
                _fix_upside_down_prerotated_page(
                    pnum,
                    p_rec,
                    p_blocks,
                    rotated_pages,
                    renders_dir,
                    raw_dir=raw_dir,
                    wire_json_path=cached_adjud,
                    pre_rot_by_page=pre_rot_by_page,
                )
                page_records[pnum], blocks_by_page[pnum] = p_rec, p_blocks
            elif cached_raw.is_file():
                saved = json.loads(cached_raw.read_text(encoding="utf-8"))
                p_rec, p_blocks = normalize_wire_page(
                    saved["wire"],
                    page_number=pnum,
                    page_count=total_pdf_pages,
                    source_page_sha256=pf.source_page_sha256,
                    provenance=saved.get("provenance"),
                )
                _fix_upside_down_prerotated_page(
                    pnum, p_rec, p_blocks, rotated_pages, renders_dir, raw_dir=raw_dir, pre_rot_by_page=pre_rot_by_page
                )
                page_records[pnum], blocks_by_page[pnum] = p_rec, p_blocks
            elif pf.is_blank_or_tissue:
                page_records[pnum], blocks_by_page[pnum] = make_blank_page_record(pnum, pf.source_page_sha256), []
            else:
                extract_candidates.append(pnum)
    return preflights, extract_candidates, rotated_pages, pre_rot_by_page, page_records, blocks_by_page


def _valid_saved_cache_name(meta_obj: Any, model: str, prompt_sha256: str, now_utc: datetime) -> str | None:
    if not isinstance(meta_obj, dict):
        return None
    cname = meta_obj.get("cache_name")
    if not cname or meta_obj.get("deleted"):
        return None
    if meta_obj.get("model") and str(meta_obj["model"]) != model:
        return None
    if meta_obj.get("prompt_sha256") and str(meta_obj["prompt_sha256"]) != prompt_sha256:
        return None
    exp_raw = meta_obj.get("expires_at")
    if exp_raw:
        try:
            exp_dt = datetime.fromisoformat(str(exp_raw))
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=UTC)
            if exp_dt <= now_utc + timedelta(seconds=120):
                return None
        except Exception:
            return None
    return str(cname)


def _setup_context_cache(
    primary_provider: Any,
    extract_candidates: list[int],
    settings: dict[str, Any],
    use_batch: bool,
    book_id: str,
    system_prompt: str,
    extract_prompt: str,
    prompt_sha256: str,
    run_root: Path,
    logger: RunLogger,
) -> tuple[str | None, Path]:
    cache_name: str | None = None
    cache_meta_path = run_root / "evidence" / "context_cache.json"
    prior_batch_meta_path = run_root / "evidence" / "batch_job.json"
    if not (
        extract_candidates
        and isinstance(primary_provider, GeminiProvider)
        and settings.get("enable_context_cache", True)
        and len(extract_candidates) >= 3
    ):
        return None, cache_meta_path

    now_utc = datetime.now(UTC)
    if use_batch and prior_batch_meta_path.is_file():
        with contextlib.suppress(Exception):
            prior_bm = json.loads(prior_batch_meta_path.read_text(encoding="utf-8"))
            cache_name = _valid_saved_cache_name(prior_bm, primary_provider.model, prompt_sha256, now_utc)
    if cache_name is None and cache_meta_path.is_file():
        with contextlib.suppress(Exception):
            prior_cm = json.loads(cache_meta_path.read_text(encoding="utf-8"))
            cache_name = _valid_saved_cache_name(prior_cm, primary_provider.model, prompt_sha256, now_utc)

    if cache_name is not None:
        logger.info("Context Cache", f"reusing active cache -> {cache_name}", cache_name=cache_name)
    elif not gemini_supports_explicit_cache(primary_provider.model):
        logger.info(
            "Context Cache",
            f"implicit prefix caching active ({primary_provider.model}; explicit cache unsupported on Gemini 4)",
            model=primary_provider.model,
        )
        atomic_write_json(
            cache_meta_path,
            {
                "cache_name": None,
                "mode": "implicit_prefix_only",
                "model": primary_provider.model,
                "prompt_sha256": prompt_sha256,
                "candidate_pages": list(extract_candidates),
                "candidate_count": len(extract_candidates),
                "deleted": False,
                "error": None,
            },
        )
    else:
        cache_ttl = 172800 if use_batch else 14400
        cache_created_at = datetime.now(UTC)
        cache_name = primary_provider.create_context_cache(
            system_instruction=system_prompt,
            static_handbook_text=extract_prompt,
            ttl_seconds=cache_ttl,
            display_name=f"akshara-{book_id}",
        )
        if cache_name:
            logger.info("Context Cache", f"active -> {cache_name} ({primary_provider.model})", cache_name=cache_name)
        elif primary_provider.last_cache_error:
            logger.warn("Context Cache", f"skipped -> {primary_provider.last_cache_error}")
        atomic_write_json(
            cache_meta_path,
            {
                "cache_name": cache_name,
                "ttl_seconds": cache_ttl,
                "model": primary_provider.model,
                "prompt_sha256": prompt_sha256,
                "created_at": cache_created_at.isoformat(),
                "expires_at": (cache_created_at + timedelta(seconds=cache_ttl)).isoformat(),
                "candidate_pages": list(extract_candidates),
                "candidate_count": len(extract_candidates),
                "deleted": False,
                "error": primary_provider.last_cache_error,
            },
        )
    return cache_name, cache_meta_path


def _delete_active_context_cache(
    primary_provider: Any, cache_name: str | None, cache_meta_path: Path, batch_primary_completed: bool
) -> None:
    if not (isinstance(primary_provider, GeminiProvider) and cache_name and batch_primary_completed):
        return
    primary_provider.delete_context_cache(cache_name)
    if cache_meta_path.is_file():
        with contextlib.suppress(Exception):
            cm_obj = json.loads(cache_meta_path.read_text(encoding="utf-8"))
            if cm_obj.get("cache_name") == cache_name:
                cm_obj["deleted"] = True
                cm_obj["deleted_at"] = datetime.now(UTC).isoformat()
                atomic_write_json(cache_meta_path, cm_obj)


def _run_post_primary_stages(
    *,
    book: BookConfig,
    pdf_path: Path,
    run_root: Path,
    target_pages: list[int],
    total_pdf_pages: int,
    settings: dict[str, Any],
    use_batch: bool,
    primary_provider: Any,
    arbiter_provider: Any,
    primary_provider_override: Any,
    complex_rescue_override: Any,
    complex_route: tuple[str, str],
    backup_fetch_override: Callable[[str, int, Path], dict[str, Any]] | None,
    rotated_pages: set[int],
    preflights: dict[int, Any],
    page_records: dict[int, dict[str, Any]],
    blocks_by_page: dict[int, list[dict[str, Any]]],
    system_prompt: str,
    extract_prompt: str,
    declared_scripts: frozenset[str],
    ledger: CostLedger,
    logger: RunLogger,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    ev_dir = run_root / "evidence"
    renders_dir, raw_dir = ev_dir / "renders", ev_dir / "raw_pages"
    backup_swaps: list[dict[str, Any]] = []
    if book.backup_archive_ids and not ledger.cancelled_event.is_set():
        backup_swaps = _run_backup_witness_unclear_swaps(
            book=book,
            primary_provider=primary_provider,
            backup_dir=ev_dir / "backup_renders",
            preflights=preflights,
            total_pdf_pages=total_pdf_pages,
            settings=settings,
            system_prompt=system_prompt,
            extract_prompt=extract_prompt,
            raw_dir=raw_dir,
            ledger=ledger,
            page_records=page_records,
            blocks_by_page=blocks_by_page,
            threshold=int(settings.get("backup_witness_unclear_threshold") or 3),
            declared_scripts=declared_scripts,
            backup_fetch_override=backup_fetch_override,
            logger=logger,
        )
        if backup_swaps:
            atomic_write_json(ev_dir / "backup_witness_swaps.json", {"swaps": backup_swaps})

    run_zone_b_post_primary_levers(
        settings=settings,
        ev_dir=ev_dir,
        target_pages=target_pages,
        total_pdf_pages=total_pdf_pages,
        primary_provider=primary_provider,
        primary_provider_override=primary_provider_override,
        complex_rescue_override=complex_rescue_override,
        complex_route=complex_route,
        rotated_pages=rotated_pages,
        preflights=preflights,
        page_records=page_records,
        blocks_by_page=blocks_by_page,
        system_prompt=system_prompt,
        extract_prompt=extract_prompt,
        ledger=ledger,
        use_batch=use_batch,
        logger=logger,
    )

    adjudications: list[dict[str, Any]] = []
    complex_prov_name, complex_model = complex_route
    if (
        settings.get("dual_witness_on_tables", False)
        and (complex_rescue_override is not None or primary_provider_override is None)
        and (complex_rescue_override is not None or getattr(primary_provider, "name", "") != "mock")
        and not ledger.cancelled_event.is_set()
    ):
        complex_provider = complex_rescue_override or build_provider(complex_prov_name, complex_model)
        adjudications = _run_pro_table_adjudicator(
            complex_provider=complex_provider,
            renders_dir=renders_dir,
            rotated_pages=rotated_pages,
            adjud_dir=ev_dir / "pro_adjudications",
            preflights=preflights,
            total_pdf_pages=total_pdf_pages,
            system_prompt=system_prompt,
            ledger=ledger,
            page_records=page_records,
            blocks_by_page=blocks_by_page,
            declared_scripts=declared_scripts,
        )
        if adjudications:
            logger.info(
                "Stage 2.5 Adjudicator",
                f"evaluated {len(adjudications)} flagged table page(s) via {complex_model}: {adjudications}",
                adjudications=adjudications,
            )
        adjud_summary_path = ev_dir / "pro_table_adjudications.json"
        if not adjud_summary_path.is_file():
            atomic_write_json(adjud_summary_path, {"adjudications": adjudications})

    witness_diffs: list[dict[str, Any]] = []
    if settings.get("witness_numeric_diff", True):
        witness_diffs = _compute_witness_numeric_diffs(blocks_by_page, preflights)
        witness_diff_path = ev_dir / "witness_numeric_diffs.json"
        if not witness_diff_path.is_file():
            atomic_write_json(witness_diff_path, {"findings": witness_diffs})
        proper_noun_diffs = compute_witness_proper_noun_diffs(blocks_by_page, preflights)
        pn_diff_path = ev_dir / "witness_proper_noun_diffs.json"
        if not pn_diff_path.is_file():
            atomic_write_json(pn_diff_path, {"findings": proper_noun_diffs})

    blind_totals_findings: list[dict[str, Any]] = []
    if settings.get("blind_totals_strip_on_tables", True) and not ledger.cancelled_event.is_set():
        blind_totals_findings = _run_blind_totals_strip_checks(
            provider=primary_provider,
            pdf_path=pdf_path,
            renders_dir=renders_dir,
            rotated_pages=rotated_pages,
            preflights=preflights,
            page_records=page_records,
            blocks_by_page=blocks_by_page,
            totals_strip_dir=ev_dir / "totals_strips",
            system_prompt=system_prompt,
            ledger=ledger,
            use_batch=use_batch,
        )
        atomic_write_json(ev_dir / "blind_totals_strips.json", {"findings": blind_totals_findings})
        logger.info(
            "Stage 3/5 TotalsStrip",
            f"450-DPI blind total checks complete -> {len(blind_totals_findings)} disagreement(s)",
            disagreement_count=len(blind_totals_findings),
        )

    if settings.get("enable_continuation_arbiter", True) and not ledger.cancelled_event.is_set():
        arbiter_decisions = _run_selective_continuation_arbiter(
            provider=arbiter_provider,
            target_pages=target_pages,
            blocks_by_page=blocks_by_page,
            renders_dir=renders_dir,
            rotated_pages=rotated_pages,
            arbiter_dir=ev_dir / "continuation_arbiter",
            ledger=ledger,
            use_batch=use_batch,
        )
        atomic_write_json(run_root / "ir" / "continuation_decisions.json", arbiter_decisions)
        logger.info(
            "Stage 4/5 Arbiter",
            f"evaluated {len(arbiter_decisions)} page boundary pair(s)",
            boundary_pairs=len(arbiter_decisions),
        )
    return backup_swaps, adjudications, witness_diffs, blind_totals_findings


def _stamp_witness_provenance(
    page_records: dict[int, dict[str, Any]], pre_rot_by_page: dict[int, str], preflights: dict[int, Any]
) -> None:
    for pnum, p_rec in page_records.items():
        if pnum in pre_rot_by_page and p_rec.get("status") == "extracted" and not p_rec.get("pre_rotation_applied"):
            p_rec["pre_rotation_applied"] = pre_rot_by_page[pnum]
        pf = preflights.get(pnum)
        if pf is not None and p_rec.get("status") == "extracted":
            w_alpha = _clean_witness_alpha_chars(pf.witness_text)
            if w_alpha > 0:
                prov_dict = dict(p_rec.get("provenance") or {})
                prov_dict["witness_alpha_chars"] = w_alpha
                p_rec["provenance"] = prov_dict


def _run_extraction_pipeline_locked(
    *,
    book: BookConfig,
    pdf_path: Path,
    run_root: Path,
    repo: RepoPaths,
    pages: list[int] | None,
    use_batch: bool,
    run_book_map: bool,
    max_workers: int | None,
    cost_ceiling_usd: float | None,
    primary_provider_override: Any,
    rescue_provider_override: Any,
    complex_rescue_override: Any,
    backup_fetch_override: Callable[[str, int, Path], dict[str, Any]] | None = None,
    ledger_out: list[CostLedger],
) -> dict[str, Any]:
    settings = book.resolved_extraction_settings(paths=repo)
    render_dpi = int(settings.get("render_dpi") or 300)
    workers = int(max_workers or settings.get("max_workers") or 6)
    declared_scripts = normalize_declared_scripts(book.declared_scripts)
    (
        primary_provider,
        arbiter_provider,
        secondary_fallback,
        tertiary_fallback,
        primary_prov_name,
        primary_model,
        complex_prov_name,
        complex_model,
    ) = _resolve_pipeline_providers(
        settings,
        repo,
        primary_provider_override=primary_provider_override,
        rescue_provider_override=rescue_provider_override,
    )

    actual_pdf_sha = compute_pdf_sha256(pdf_path)
    if book.source_pdf_sha256 and actual_pdf_sha != book.source_pdf_sha256:
        raise ValueError(
            f"Source PDF SHA-256 mismatch for `{book.book_id}` ({pdf_path.name}): "
            f"expected {book.source_pdf_sha256[:12]}..., got {actual_pdf_sha[:12]}..."
        )
    default_res = (
        0.008
        if getattr(primary_provider, "name", "") == "mock"
        else conservative_call_reservation_usd(primary_prov_name, primary_model, root=str(repo.root))
    )
    ledger = CostLedger(
        run_root / "cost_ledger.json", ceiling_usd=cost_ceiling_usd, default_reservation_usd=default_res
    )
    ledger_out.append(ledger)
    logger = RunLogger(run_root)

    total_pdf_pages = pdf_page_count(pdf_path)
    target_pages = sorted(set(pages or range(1, total_pdf_pages + 1)))
    is_partial = len(target_pages) < total_pdf_pages
    run_kind = "experiment" if "experiments" in run_root.parts else "canonical"
    logger.info(
        "Run Start",
        f"book={book.book_id} run={run_root.name} kind={run_kind} pages={len(target_pages)}/{total_pdf_pages} "
        f"primary={primary_prov_name}/{primary_model} mode={'batch' if use_batch else f'live({workers}w)'}",
        book_id=book.book_id,
        run_id=run_root.name,
        run_kind=run_kind,
        target_page_count=len(target_pages),
        total_pdf_pages=total_pdf_pages,
        primary_model=primary_model,
    )

    ev_dir = run_root / "evidence"
    renders_dir, witness_dir, raw_dir = ev_dir / "renders", ev_dir / "witnesses", ev_dir / "raw_pages"
    for sub in ("renders", "witnesses", "raw_pages", "pro_adjudications", "continuation_arbiter", "totals_strips"):
        (ev_dir / sub).mkdir(parents=True, exist_ok=True)

    book_map_data: dict[str, Any] | None = None
    if (run_book_map or settings.get("enable_book_map", False)) and isinstance(primary_provider, GeminiProvider):
        book_map_data = _run_or_load_book_map(
            provider=primary_provider, pdf_path=pdf_path, run_root=run_root, ledger=ledger
        )

    book_map_sideways = {int(p) for p in (book_map_data or {}).get("sideways_table_pages", [])}
    book_glossary_hint = _format_book_map_hint(book_map_data)
    note_plan = plan_spelling_note(repo, book.book_id, book.active_run_id, settings, run_root)
    if note_plan is not None:
        atomic_write_json(ev_dir / "spelling_note.json", note_plan.to_json())
        logger.info(
            "Spelling Note", f"book spelling note from run {note_plan.source_run}", source_run=note_plan.source_run
        )

    preflights, extract_candidates, rotated_pages, pre_rot_by_page, page_records, blocks_by_page = _run_preflight_stage(
        pdf_path, target_pages, total_pdf_pages, render_dpi, settings, book_map_sideways, run_root
    )

    system_prompt = load_prompt("page_extract_system")
    extract_prompt = load_prompt("page_extract")
    prompt_sha256 = sha256_bytes((system_prompt + "\n---\n" + extract_prompt).encode("utf-8"))
    blank_count = sum(1 for r in page_records.values() if r.get("status") == "blank_preflight")
    cached_reused = len(target_pages) - len(extract_candidates) - blank_count
    logger.info(
        "Stage 1/5 Preflight",
        f"{len(target_pages)} leaf(s) -> {len(extract_candidates)} to extract, {cached_reused} resumed from disk, "
        f"{blank_count} blank/tissue, {len(rotated_pages)} sideways rotated {sorted(rotated_pages)[:8]}",
        extract_candidates=len(extract_candidates),
        resumed_pages=cached_reused,
        blank_pages=blank_count,
        rotated_pages=sorted(rotated_pages),
    )

    cache_name, cache_meta_path = _setup_context_cache(
        primary_provider,
        extract_candidates,
        settings,
        use_batch,
        book.book_id,
        system_prompt,
        extract_prompt,
        prompt_sha256,
        run_root,
        logger,
    )

    batch_primary_mode = bool(
        use_batch
        and isinstance(primary_provider, (GeminiProvider, AnthropicProvider))
        and (
            len(extract_candidates) >= 2
            or has_reusable_batch_job(
                run_root, model=primary_provider.model, prompt_sha256=prompt_sha256, candidates=extract_candidates
            )
        )
    )
    batch_primary_completed = not batch_primary_mode
    live_kw: dict[str, Any] = {
        "primary_provider": primary_provider,
        "secondary_fallback": secondary_fallback,
        "tertiary_fallback": tertiary_fallback,
        "renders_dir": renders_dir,
        "rotated_pages": rotated_pages,
        "pre_rot_by_page": pre_rot_by_page,
        "raw_dir": raw_dir,
        "preflights": preflights,
        "total_pdf_pages": total_pdf_pages,
        "settings": settings,
        "system_prompt": system_prompt,
        "extract_prompt": extract_prompt,
        "cache_name": cache_name,
        "book_glossary_hint": book_glossary_hint,
        "workers": workers,
        "ledger": ledger,
        "page_records": page_records,
        "blocks_by_page": blocks_by_page,
        "declared_scripts": declared_scripts,
        "logger": logger,
    }
    try:
        if batch_primary_mode:
            _run_gemini_batch_primary(
                primary_provider=primary_provider,
                candidates=extract_candidates,
                renders_dir=renders_dir,
                rotated_pages=rotated_pages,
                pre_rot_by_page=pre_rot_by_page,
                raw_dir=raw_dir,
                preflights=preflights,
                total_pdf_pages=total_pdf_pages,
                settings=settings,
                system_prompt=system_prompt,
                extract_prompt=extract_prompt,
                prompt_sha256=prompt_sha256,
                cache_name=cache_name,
                book_glossary_hint=book_glossary_hint,
                page_hint=note_plan.hint_for if note_plan else None,
                ledger=ledger,
                page_records=page_records,
                blocks_by_page=blocks_by_page,
                secondary_fallback=secondary_fallback,
                tertiary_fallback=tertiary_fallback,
                declared_scripts=declared_scripts,
                run_root=run_root,
                logger=logger,
            )
            batch_primary_completed = True
        else:
            _run_concurrent_live_primary(
                candidates=extract_candidates,
                page_hint=note_plan.hint_for if note_plan else None,
                rescue_fn=_rescue_failed_page,
                **live_kw,
            )

        table_retry = (
            pages_read_as_tables(note_plan, blocks_by_page, set(extract_candidates)) if note_plan is not None else []
        )
        if note_plan is not None and table_retry and not ledger.cancelled_event.is_set():
            note_plan.skip_pages.update(table_retry)
            atomic_write_json(ev_dir / "spelling_note.json", note_plan.to_json())
            logger.info(
                "Spelling Note", f"re-reading {len(table_retry)} table page(s) without the note", pages=table_retry
            )
            _run_concurrent_live_primary(
                candidates=table_retry,
                page_hint=note_plan.hint_for,
                rescue_fn=_rescue_failed_page,
                **live_kw,
            )

        backup_swaps, adjudications, witness_diffs, blind_totals_findings = _run_post_primary_stages(
            book=book,
            pdf_path=pdf_path,
            run_root=run_root,
            target_pages=target_pages,
            total_pdf_pages=total_pdf_pages,
            settings=settings,
            use_batch=use_batch,
            primary_provider=primary_provider,
            arbiter_provider=arbiter_provider,
            primary_provider_override=primary_provider_override,
            complex_rescue_override=complex_rescue_override,
            complex_route=(complex_prov_name, complex_model),
            backup_fetch_override=backup_fetch_override,
            rotated_pages=rotated_pages,
            preflights=preflights,
            page_records=page_records,
            blocks_by_page=blocks_by_page,
            system_prompt=system_prompt,
            extract_prompt=extract_prompt,
            declared_scripts=declared_scripts,
            ledger=ledger,
            logger=logger,
        )
    finally:
        _delete_active_context_cache(primary_provider, cache_name, cache_meta_path, batch_primary_completed)

    _stamp_witness_provenance(page_records, pre_rot_by_page, preflights)

    ordered_pages = [page_records[p] for p in sorted(page_records)]
    flat_blocks = [blk for p in sorted(blocks_by_page) for blk in blocks_by_page[p]]
    resolved_blocks, wrap_report = resolve_book_line_wraps(flat_blocks, witness_dir=witness_dir)

    envelope = {
        "version": "block-ir-v2",
        "book_id": book.book_id,
        "run_id": run_root.name,
        "source_pdf_sha256": actual_pdf_sha,
        "page_count": total_pdf_pages,
        "pages": ordered_pages,
        "blocks": resolved_blocks,
    }
    validate_data("block_ir", envelope)
    atomic_write_json(run_root / "ir" / "blocks.json", envelope)
    atomic_write_json(run_root / "ir" / "line_wraps.json", wrap_report)

    status_counts = Counter(str(p.get("status") or "unknown") for p in ordered_pages)
    model_counts = Counter(
        str((p.get("provenance") or {}).get("model") or "preflight")
        for p in ordered_pages
        if p.get("status") == "extracted"
    )
    ledger.flush()
    stage_spend: dict[str, float] = {}
    for entry in ledger.entries:
        st = str(entry.get("stage") or "unknown")
        stage_spend[st] = round(stage_spend.get(st, 0.0) + float(entry.get("cost_usd") or 0.0), 6)

    run_status = (
        "halted_cost_ceiling"
        if ledger.cancelled_event.is_set()
        else ("partial_failed" if status_counts.get("fail_closed", 0) > 0 else "complete")
    )
    run_summary = {
        "version": "run-summary-v1",
        "book_id": book.book_id,
        "run_id": run_root.name,
        "run_kind": run_kind,
        "is_partial_pages": is_partial,
        "target_pages_count": len(target_pages),
        "pdf_page_count": total_pdf_pages,
        "status": run_status,
        "started_at": logger.started_at_iso,
        "completed_at": datetime.now(UTC).isoformat(),
        "duration_seconds": logger.elapsed_seconds(),
        "page_status_counts": dict(status_counts),
        "rotated_sideways_pages": sorted(rotated_pages),
        "models_by_page_count": dict(model_counts),
        "block_count": len(resolved_blocks),
        "line_wrap_sites": wrap_report.get("site_count", 0),
        "witness_numeric_diffs": len(witness_diffs),
        "blind_totals_disagreements": len(blind_totals_findings),
        "backup_witness_swaps": sum(1 for s in backup_swaps if s.get("swapped")),
        "pro_table_adjudications": adjudications,
        "total_spent_usd": round(ledger.total_spent_usd, 6),
        "spend_by_stage_usd": stage_spend,
        "run_dir": str(run_root),
    }
    atomic_write_json(run_root / "run_summary.json", run_summary)
    logger.info(
        "Stage 5/5 Complete",
        f"status={run_summary['status']} extracted={status_counts.get('extracted', 0)} "
        f"blank={status_counts.get('blank_preflight', 0)} failed={status_counts.get('fail_closed', 0)} "
        f"blocks={len(resolved_blocks)} spent=${ledger.total_spent_usd:.4f} in {run_summary['duration_seconds']:.1f}s",
        status=run_summary["status"],
        total_spent_usd=run_summary["total_spent_usd"],
    )
    return envelope


def _run_gemini_batch_primary(**kwargs: Any) -> None:
    run_gemini_batch_primary(**kwargs, rescue_fn=_rescue_failed_page)


__all__ = [
    "_backup_page_matches_primary",
    "_build_arbiter_request",
    "_count_page_unclear_spans",
    "_deterministic_boundary_decision",
    "_effective_page_png",
    "_fix_upside_down_prerotated_page",
    "_refuse_jbig2_masked_pages",
    "_rescue_failed_page",
    "_rescue_recitation_split_bands",
    "_run_gemini_batch_primary",
    "_run_selective_continuation_arbiter",
    "_veto_corrupted_wire_page",
    "_wire_has_cjk_token_leak",
    "_wire_has_csx_mojibake",
    "run_extraction_pipeline",
]

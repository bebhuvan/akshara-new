"""Gemini-optimized extraction pipeline: Preflight (+ optional Files API BookMap) -> Concurrent/Batch Primary
(with Explicit Context Caching & crash-resume) -> Closed-Loop Pro Table Adjudicator -> $0 Witness Numeric Diff
-> 450-DPI Blind Totals Strip Witness -> Selective 2-Page Continuation Arbiter.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from collections.abc import Callable
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.core.cost import CostCeilingExceeded, CostLedger, release_error_or_record
from akshara.core.hashes import sha256_bytes
from akshara.core.paths import RepoPaths
from akshara.core.pricing import conservative_call_reservation_usd, ensure_priced_routes, estimate_cost_usd
from akshara.core.run_log import RunLogger
from akshara.core.schema import load_prompt, validate_data
from akshara.core.scripts import declarable_scripts_of, normalize_declared_scripts
from akshara.extraction.hotspot_verifier import compute_witness_proper_noun_diffs
from akshara.extraction.hyphen_policy import decide_boundary_hyphen_action
from akshara.extraction.line_wraps import resolve_book_line_wraps
from akshara.extraction.spelling_note import pages_read_as_tables, plan_spelling_note
from akshara.extraction.wire_text import _CONTROL_CHARS_RE
from akshara.extraction.normalize import (
    make_blank_page_record,
    make_fail_closed_page_record,
    normalize_wire_page,
)
from akshara.providers import (
    BatchItemRequest,
    GeminiProvider,
    ProviderError,
    ProviderErrorKind,
    ProviderRequest,
    ProviderResult,
    ProviderSuccess,
    build_provider,
)
from akshara.providers.gemini import gemini_supports_explicit_cache
from akshara.source.archive_originals import fetch_backup_witness_leaf_png
from akshara.source.pdf_ingest import (
    compose_orientations,
    compute_pdf_sha256,
    crop_normalized_bbox,
    inspect_and_render_page,
    measure_ink_density,
    page_uses_jbig2,
    pdf_page_count,
    resolve_page_prerotation,
)
from akshara.source.sideways_table import detect_sideways_orientation, orient_sideways_page
from akshara.validation.scripts_and_orthography import should_veto_rescue_diacritic_loss
from akshara.validation.tables import totals_cells_materially_disagree, validate_tables

_MULTI_DIGIT_RE = re.compile(r"\b\d[\d,]{2,}\b")


def _effective_page_png(renders_dir: Path, pnum: int, rotated_pages: set[int] | None = None) -> Path:
    """Return upright `.oriented.png` when leaf `pnum` was sideways-rotated, leaving raw `page_NNNN.png` immutable."""
    if rotated_pages and pnum in rotated_pages:
        oriented = renders_dir / f"page_{pnum:04d}.oriented.png"
        if oriented.is_file():
            return oriented
    return renders_dir / f"page_{pnum:04d}.png"


def _wire_plain_text(wire_data: dict[str, Any] | None) -> str:
    """Extract plain text from raw wire blocks for diacritic-retention comparisons."""
    if not isinstance(wire_data, dict):
        return ""
    parts: list[str] = []
    for b in wire_data.get("blocks") or []:
        if b.get("type") in {"scanner_residue", "noise"}:
            continue
        if b.get("text"):
            parts.append(str(b["text"]))
        for c in b.get("cells") or []:
            if c.get("text"):
                parts.append(str(c["text"]))
    return " ".join(parts)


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
                    "started_at": datetime.now(timezone.utc).isoformat(),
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
            try:
                ledger_holder[0].flush()
            except Exception:
                pass
        try:
            lock_path.unlink(missing_ok=True)
        except OSError:
            pass
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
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
    render_dpi = int(settings.get("render_dpi") or 300)
    workers = int(max_workers or settings.get("max_workers") or 6)
    declared_scripts = normalize_declared_scripts(book.declared_scripts)

    if primary_provider_override is None:
        priced_routes = [
            (primary_prov_name, primary_model),
            (sec_prov_name, sec_model),
            (complex_prov_name, complex_model),
            ("gemini", arbiter_model),
        ]
        if tert_model:
            priced_routes.append((tert_prov_name, tert_model))
        ensure_priced_routes(priced_routes, root=str(repo.root))

    primary_provider = primary_provider_override or build_provider(primary_prov_name, primary_model)
    if isinstance(primary_provider, GeminiProvider) and getattr(primary_provider, "model", "") != arbiter_model:
        arbiter_provider: Any = build_provider("gemini", arbiter_model)
    else:
        arbiter_provider = primary_provider
    # A mock (spend-free) run must never escalate to a paid model, and a book may switch fallbacks off
    # (the exam does, so every page is read by the model under test). Tests inject their own rescuer.
    fallbacks_allowed = (
        bool(settings.get("allow_fallback_models", True)) and getattr(primary_provider, "name", "") != "mock"
    )
    # Only Gemini readers may supply text (D9, D24, D27, D46); a page no Gemini reader can read fails closed.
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
        run_root / "cost_ledger.json",
        ceiling_usd=cost_ceiling_usd,
        default_reservation_usd=default_res,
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

    renders_dir = run_root / "evidence" / "renders"
    witness_dir = run_root / "evidence" / "witnesses"
    raw_dir = run_root / "evidence" / "raw_pages"
    adjud_dir = run_root / "evidence" / "pro_adjudications"
    arbiter_dir = run_root / "evidence" / "continuation_arbiter"
    totals_strip_dir = run_root / "evidence" / "totals_strips"
    for d in (renders_dir, witness_dir, raw_dir, adjud_dir, arbiter_dir, totals_strip_dir):
        d.mkdir(parents=True, exist_ok=True)

    # Stage 0: Optional Whole-PDF BookMap via Gemini Files API (MEDIA_RESOLUTION_MEDIUM = 560 tok/page)
    book_map_data: dict[str, Any] | None = None
    if (run_book_map or settings.get("enable_book_map", False)) and isinstance(primary_provider, GeminiProvider):
        book_map_data = _run_or_load_book_map(
            provider=primary_provider,
            pdf_path=pdf_path,
            run_root=run_root,
            ledger=ledger,
        )

    book_map_sideways = set(int(p) for p in (book_map_data or {}).get("sideways_table_pages", []))
    book_glossary_hint = _format_book_map_hint(book_map_data)
    note_plan = plan_spelling_note(repo, book.book_id, book.active_run_id, settings, run_root)
    if note_plan is not None:
        atomic_write_json(run_root / "evidence" / "spelling_note.json", note_plan.to_json())
        logger.info(
            "Spelling Note", f"book spelling note from run {note_plan.source_run}", source_run=note_plan.source_run
        )

    # Stage 1: Deterministic Preflight (Renders + OCR Witnesses + Blank/Tissue-Guard + Sideways Detection)
    preflights = {}
    extract_candidates: list[int] = []
    rotated_pages: set[int] = set()
    pre_rot_by_page: dict[int, str] = {}
    page_records: dict[int, dict[str, Any]] = {}
    blocks_by_page: dict[int, list[dict[str, Any]]] = {}

    import pymupdf as fitz

    with fitz.open(pdf_path) as open_doc:
        _refuse_jbig2_masked_pages(open_doc, target_pages, pdf_path)
        for pnum in target_pages:
            png_path = renders_dir / f"page_{pnum:04d}.png"
            wit_path = witness_dir / f"page_{pnum:04d}.txt"
            pf = inspect_and_render_page(
                pdf_path,
                pnum,
                png_path,
                dpi=render_dpi,
                out_witness_txt=wit_path,
                doc=open_doc,
                reuse_existing=True,
            )
            preflights[pnum] = pf
            if (pf.likely_sideways or pnum in book_map_sideways) and settings.get("detect_sideways_tables", False):
                oriented_png = renders_dir / f"page_{pnum:04d}.oriented.png"
                orientation = detect_sideways_orientation(png_path, pf.witness_text)
                orient_sideways_page(
                    png_path,
                    orientation,
                    oriented_png,
                    preview_dir=run_root / "evidence" / "sideways_previews",
                )
                rotated_pages.add(pnum)
                pre_rot_by_page[pnum] = orientation

            cached_adjud = adjud_dir / f"page_{pnum:04d}.json"
            cached_raw = raw_dir / f"page_{pnum:04d}.json"
            # A saved table-adjudicator re-read is used only while the book still opts in (D22): otherwise a
            # rebuild from evidence would bring back readings chosen by arithmetic.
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
                page_records[pnum] = p_rec
                blocks_by_page[pnum] = p_blocks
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
                    pnum,
                    p_rec,
                    p_blocks,
                    rotated_pages,
                    renders_dir,
                    raw_dir=raw_dir,
                    pre_rot_by_page=pre_rot_by_page,
                )
                page_records[pnum] = p_rec
                blocks_by_page[pnum] = p_blocks
            elif pf.is_blank_or_tissue:
                page_records[pnum] = make_blank_page_record(pnum, pf.source_page_sha256)
                blocks_by_page[pnum] = []
            else:
                extract_candidates.append(pnum)

    system_prompt = load_prompt("page_extract_system")
    extract_prompt = load_prompt("page_extract")
    prompt_sha256 = sha256_bytes((system_prompt + "\n---\n" + extract_prompt).encode("utf-8"))
    cached_reused = (
        len(target_pages)
        - len(extract_candidates)
        - sum(1 for r in page_records.values() if r.get("status") == "blank_preflight")
    )
    blank_count = sum(1 for r in page_records.values() if r.get("status") == "blank_preflight")
    logger.info(
        "Stage 1/5 Preflight",
        f"{len(target_pages)} leaf(s) -> {len(extract_candidates)} to extract, {cached_reused} resumed from disk, "
        f"{blank_count} blank/tissue, {len(rotated_pages)} sideways rotated {sorted(rotated_pages)[:8]}",
        extract_candidates=len(extract_candidates),
        resumed_pages=cached_reused,
        blank_pages=blank_count,
        rotated_pages=sorted(rotated_pages),
    )

    cache_name: str | None = None
    cache_meta_path = run_root / "evidence" / "context_cache.json"
    prior_batch_meta_path = run_root / "evidence" / "batch_job.json"
    now_utc = datetime.now(timezone.utc)

    def _valid_saved_cache(meta_obj: Any) -> str | None:
        if not isinstance(meta_obj, dict):
            return None
        cname = meta_obj.get("cache_name")
        if not cname or meta_obj.get("deleted"):
            return None
        m_model = str(meta_obj.get("model") or "")
        if m_model and m_model != primary_provider.model:
            return None
        m_psha = str(meta_obj.get("prompt_sha256") or "")
        if m_psha and m_psha != prompt_sha256:
            return None
        exp_raw = meta_obj.get("expires_at")
        if exp_raw:
            try:
                exp_dt = datetime.fromisoformat(str(exp_raw))
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                if exp_dt <= now_utc + timedelta(seconds=120):
                    return None
            except Exception:
                return None
        return str(cname)

    if (
        extract_candidates
        and isinstance(primary_provider, GeminiProvider)
        and settings.get("enable_context_cache", True)
        and len(extract_candidates) >= 3
    ):
        if use_batch and prior_batch_meta_path.is_file():
            try:
                prior_bm = json.loads(prior_batch_meta_path.read_text(encoding="utf-8"))
                cache_name = _valid_saved_cache(prior_bm)
            except Exception:
                pass
        if cache_name is None and cache_meta_path.is_file():
            try:
                prior_cm = json.loads(cache_meta_path.read_text(encoding="utf-8"))
                cache_name = _valid_saved_cache(prior_cm)
            except Exception:
                pass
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
            cache_created_at = datetime.now(timezone.utc)
            cache_name = primary_provider.create_context_cache(
                system_instruction=system_prompt,
                static_handbook_text=extract_prompt,
                ttl_seconds=cache_ttl,
                display_name=f"akshara-{book.book_id}",
            )
            if cache_name:
                logger.info(
                    "Context Cache", f"active -> {cache_name} ({primary_provider.model})", cache_name=cache_name
                )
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

    adjudications: list[dict[str, Any]] = []
    witness_diffs: list[dict[str, Any]] = []
    batch_primary_mode = bool(
        use_batch and isinstance(primary_provider, GeminiProvider) and len(extract_candidates) >= 2
    )
    batch_primary_completed = not batch_primary_mode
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
                primary_provider=primary_provider,
                secondary_fallback=secondary_fallback,
                tertiary_fallback=tertiary_fallback,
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
                cache_name=cache_name,
                book_glossary_hint=book_glossary_hint,
                page_hint=note_plan.hint_for if note_plan else None,
                workers=workers,
                ledger=ledger,
                page_records=page_records,
                blocks_by_page=blocks_by_page,
                declared_scripts=declared_scripts,
                logger=logger,
            )

        # The spelling note harmed table cells on the exam: re-read, without it, any page that got the note
        # and turned out to hold a table.
        table_retry = (
            pages_read_as_tables(note_plan, blocks_by_page, set(extract_candidates)) if note_plan is not None else []
        )
        if table_retry and not ledger.cancelled_event.is_set():
            note_plan.skip_pages.update(table_retry)
            atomic_write_json(run_root / "evidence" / "spelling_note.json", note_plan.to_json())
            logger.info(
                "Spelling Note", f"re-reading {len(table_retry)} table page(s) without the note", pages=table_retry
            )
            _run_concurrent_live_primary(
                primary_provider=primary_provider,
                secondary_fallback=secondary_fallback,
                tertiary_fallback=tertiary_fallback,
                candidates=table_retry,
                renders_dir=renders_dir,
                rotated_pages=rotated_pages,
                pre_rot_by_page=pre_rot_by_page,
                raw_dir=raw_dir,
                preflights=preflights,
                total_pdf_pages=total_pdf_pages,
                settings=settings,
                system_prompt=system_prompt,
                extract_prompt=extract_prompt,
                cache_name=cache_name,
                book_glossary_hint=book_glossary_hint,
                page_hint=note_plan.hint_for,
                workers=workers,
                ledger=ledger,
                page_records=page_records,
                blocks_by_page=blocks_by_page,
                declared_scripts=declared_scripts,
                logger=logger,
            )

        # Stage 2.3: Automatic backup-witness leaf swap on damaged `<unclear>` clusters (>=3 spans/page)
        backup_swaps: list[dict[str, Any]] = []
        if book.backup_archive_ids and not ledger.cancelled_event.is_set():
            backup_swaps = _run_backup_witness_unclear_swaps(
                book=book,
                primary_provider=primary_provider,
                backup_dir=run_root / "evidence" / "backup_renders",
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
                atomic_write_json(run_root / "evidence" / "backup_witness_swaps.json", {"swaps": backup_swaps})

        # Stage 2.5: table adjudicator, opt-in per book only (D22): it re-read whole pages and kept the re-read when
        # fewer totals mismatched, which chose digits by arithmetic and normalised printed glyphs.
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
                adjud_dir=adjud_dir,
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
            adjud_summary_path = run_root / "evidence" / "pro_table_adjudications.json"
            if not adjud_summary_path.is_file():
                atomic_write_json(adjud_summary_path, {"adjudications": adjudications})

        # Stage 2.8: $0 Secondary OCR Witness Numeric & Singleton Proper-Noun Diffs
        if settings.get("witness_numeric_diff", True):
            witness_diffs = _compute_witness_numeric_diffs(blocks_by_page, preflights)
            witness_diff_path = run_root / "evidence" / "witness_numeric_diffs.json"
            if not witness_diff_path.is_file():
                atomic_write_json(witness_diff_path, {"findings": witness_diffs})
            proper_noun_diffs = compute_witness_proper_noun_diffs(blocks_by_page, preflights)
            pn_diff_path = run_root / "evidence" / "witness_proper_noun_diffs.json"
            if not pn_diff_path.is_file():
                atomic_write_json(pn_diff_path, {"findings": proper_noun_diffs})

        # Stage 3: Blind Totals Strip Witness on Statistical Table Pages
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
                totals_strip_dir=totals_strip_dir,
                system_prompt=system_prompt,
                ledger=ledger,
                use_batch=use_batch,
            )
            atomic_write_json(run_root / "evidence" / "blind_totals_strips.json", {"findings": blind_totals_findings})
            logger.info(
                "Stage 3/5 TotalsStrip",
                f"450-DPI blind total checks complete -> {len(blind_totals_findings)} disagreement(s)",
                disagreement_count=len(blind_totals_findings),
            )

        # Stage 4: Selective 2-Page Continuation & Apparatus Arbiter (always routed to Flash)
        arbiter_decisions: dict[str, Any] = {}
        if settings.get("enable_continuation_arbiter", True) and not ledger.cancelled_event.is_set():
            arbiter_decisions = _run_selective_continuation_arbiter(
                provider=arbiter_provider,
                target_pages=target_pages,
                blocks_by_page=blocks_by_page,
                renders_dir=renders_dir,
                rotated_pages=rotated_pages,
                arbiter_dir=arbiter_dir,
                ledger=ledger,
                use_batch=use_batch,
            )
            atomic_write_json(run_root / "ir" / "continuation_decisions.json", arbiter_decisions)
            logger.info(
                "Stage 4/5 Arbiter",
                f"evaluated {len(arbiter_decisions)} page boundary pair(s)",
                boundary_pairs=len(arbiter_decisions),
            )
    finally:
        if isinstance(primary_provider, GeminiProvider) and cache_name and batch_primary_completed:
            primary_provider.delete_context_cache(cache_name)
            if cache_meta_path.is_file():
                try:
                    cm_obj = json.loads(cache_meta_path.read_text(encoding="utf-8"))
                    if cm_obj.get("cache_name") == cache_name:
                        cm_obj["deleted"] = True
                        cm_obj["deleted_at"] = datetime.now(timezone.utc).isoformat()
                        atomic_write_json(cache_meta_path, cm_obj)
                except Exception:
                    pass

    # Stamp deterministic clean OCR witness alpha counts & persisted pre-rotation onto extracted page provenance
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

    # Assemble canonical BlockIR + Corpus Line-Wrap Dehyphenation
    ordered_pages = [page_records[p] for p in sorted(page_records)]
    flat_blocks = [blk for p in sorted(blocks_by_page) for blk in blocks_by_page[p]]
    resolved_blocks, wrap_report = resolve_book_line_wraps(flat_blocks, witness_dir=witness_dir)

    pdf_sha = actual_pdf_sha
    envelope = {
        "version": "block-ir-v2",
        "book_id": book.book_id,
        "run_id": run_root.name,
        "source_pdf_sha256": pdf_sha,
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

    run_summary = {
        "version": "run-summary-v1",
        "book_id": book.book_id,
        "run_id": run_root.name,
        "run_kind": run_kind,
        "is_partial_pages": is_partial,
        "target_pages_count": len(target_pages),
        "pdf_page_count": total_pdf_pages,
        "status": "halted_cost_ceiling"
        if ledger.cancelled_event.is_set()
        else ("partial_failed" if status_counts.get("fail_closed", 0) > 0 else "complete"),
        "started_at": logger.started_at_iso,
        "completed_at": datetime.now(timezone.utc).isoformat(),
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


_UNCLEAR_SPAN_RE = re.compile(r"<unclear>", re.IGNORECASE)


def _count_page_unclear_spans(blocks: list[dict[str, Any]]) -> int:
    total = 0
    for blk in blocks:
        cells = blk.get("cells")
        if cells:
            for cell in cells:
                total += len(_UNCLEAR_SPAN_RE.findall(str(cell.get("text") or cell.get("tagged_text") or "")))
        else:
            total += len(_UNCLEAR_SPAN_RE.findall(str(blk.get("tagged_text") or blk.get("text") or "")))
    return total


def _backup_page_matches_primary(
    p_rec: dict[str, Any],
    cur_blocks: list[dict[str, Any]],
    new_rec: dict[str, Any],
    new_blocks: list[dict[str, Any]],
) -> bool:
    """Verify backup witness page matches primary `printed_folio` (if known) and legible vocabulary."""
    f1 = re.sub(r"\s+", "", str(p_rec.get("printed_folio") or "").casefold())
    f2 = re.sub(r"\s+", "", str(new_rec.get("printed_folio") or "").casefold())
    if f1 and f2 and f1 != f2:
        return False

    def _vocab(blks: list[dict[str, Any]]) -> set[str]:
        parts: list[str] = []
        for b in blks:
            if b.get("type") in {"running_header", "folio", "scanner_residue", "noise"}:
                continue
            txt = str(b.get("plain_text") or b.get("tagged_text") or b.get("text") or "")
            txt = re.sub(r"<unclear>.*?</unclear>", " ", txt, flags=re.IGNORECASE | re.DOTALL)
            parts.append(txt)
        return {w.casefold() for w in re.findall(r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF]{4,}", " ".join(parts))}

    cur_v = _vocab(cur_blocks)
    if len(cur_v) >= 8:
        new_v = _vocab(new_blocks)
        if not new_v or (len(cur_v & new_v) / float(len(cur_v))) < 0.20:
            return False
    elif not (f1 and f2):
        # Numeric/tabular pages with sparse prose and missing printed folios: verify numeric token overlap
        def _nums(blks: list[dict[str, Any]]) -> set[str]:
            vals: set[str] = set()
            for b in blks:
                if b.get("type") in {"running_header", "folio", "scanner_residue", "noise"}:
                    continue
                txt = str(b.get("plain_text") or b.get("tagged_text") or "")
                vals.update(re.findall(r"\b\d[\d,]{2,}\b", txt))
            return vals

        cur_n = _nums(cur_blocks)
        if len(cur_n) >= 4:
            new_n = _nums(new_blocks)
            if not new_n or (len(cur_n & new_n) / float(len(cur_n))) < 0.20:
                return False
    return True


def _run_backup_witness_unclear_swaps(
    *,
    book: BookConfig,
    primary_provider: Any,
    backup_dir: Path,
    preflights: dict[int, Any],
    total_pdf_pages: int,
    settings: dict[str, Any],
    system_prompt: str,
    extract_prompt: str,
    raw_dir: Path,
    ledger: CostLedger,
    page_records: dict[int, dict[str, Any]],
    blocks_by_page: dict[int, list[dict[str, Any]]],
    threshold: int = 3,
    declared_scripts: frozenset[str] = frozenset(),
    backup_fetch_override: Callable[[str, int, Path], dict[str, Any]] | None = None,
    logger: RunLogger | None = None,
) -> list[dict[str, Any]]:
    """Swap in a backup Archive.org witness leaf via HTTP Range whenever a page hits `>= threshold` `<unclear>` spans."""
    results: list[dict[str, Any]] = []
    backup_dir.mkdir(parents=True, exist_ok=True)
    for pnum in sorted(page_records):
        p_rec = page_records[pnum]
        if p_rec.get("status") != "extracted":
            continue
        if (p_rec.get("provenance") or {}).get("backup_witness_archive_id"):
            continue
        cur_blocks = blocks_by_page.get(pnum, [])
        cur_unclear = _count_page_unclear_spans(cur_blocks)
        if cur_unclear < threshold:
            continue
        pf = preflights.get(pnum)
        for backup_id in book.backup_archive_ids:
            out_png = backup_dir / f"page_{pnum:04d}_{backup_id}.png"
            try:
                if backup_fetch_override is not None:
                    fetch_info = backup_fetch_override(backup_id, pnum, out_png)
                else:
                    fetch_info = fetch_backup_witness_leaf_png(
                        backup_id,
                        pnum,
                        out_png,
                        expected_page_count=total_pdf_pages,
                        printed_folio=p_rec.get("printed_folio"),
                    )
            except Exception as exc:
                results.append(
                    {"page_number": pnum, "backup_archive_id": backup_id, "swapped": False, "error": str(exc)}
                )
                continue
            if not out_png.is_file():
                continue
            try:
                reserved = ledger.slot()
            except CostCeilingExceeded:
                return results
            with reserved:
                req = _build_page_request(
                    png_path=out_png,
                    page_number=pnum,
                    total_pages=total_pdf_pages,
                    settings=settings,
                    system_prompt=system_prompt,
                    extract_prompt=extract_prompt,
                    cache_name=None,
                    book_glossary_hint=f"Alternate archival witness ({backup_id}) for damaged primary leaf {pnum}.",
                )
                res = primary_provider.generate(req)
                if not isinstance(res, ProviderSuccess):
                    release_error_or_record(
                        ledger, reserved, "backup_witness_swap", primary_provider, res, page_number=pnum
                    )
                    results.append(
                        {"page_number": pnum, "backup_archive_id": backup_id, "swapped": False, "error": res.message}
                    )
                    continue
                prov = dict(res.provenance or {})
                ledger.release_and_record(
                    reserved,
                    stage="backup_witness_swap",
                    provider=prov.get("provider", getattr(primary_provider, "name", "gemini")),
                    model=prov.get("model", getattr(primary_provider, "model", "unknown")),
                    cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                    page_number=pnum,
                    input_tokens=int(prov.get("input_tokens") or 0),
                    cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                    output_tokens=int(prov.get("output_tokens") or 0),
                    thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
                )
            if (
                pf is not None
                and _veto_corrupted_wire_page(res.data, pf, declared_scripts=declared_scripts) is not None
            ):
                results.append(
                    {"page_number": pnum, "backup_archive_id": backup_id, "swapped": False, "error": "vetoed"}
                )
                continue
            new_rec, new_blocks = normalize_wire_page(
                res.data,
                page_number=pnum,
                page_count=total_pdf_pages,
                source_page_sha256=getattr(pf, "source_page_sha256", p_rec.get("source_page_sha256", "")),
                provenance={
                    **prov,
                    "backup_witness_archive_id": backup_id,
                    "backup_witness_leaf": fetch_info.get("leaf"),
                    "unclear_spans_before_swap": cur_unclear,
                },
            )
            if not _backup_page_matches_primary(p_rec, cur_blocks, new_rec, new_blocks):
                results.append(
                    {
                        "page_number": pnum,
                        "backup_archive_id": backup_id,
                        "swapped": False,
                        "error": "page_alignment_mismatch",
                    }
                )
                continue
            new_unclear = _count_page_unclear_spans(new_blocks)
            if new_unclear < cur_unclear:
                atomic_write_json(
                    raw_dir / f"page_{pnum:04d}.json", {"wire": res.data, "provenance": new_rec["provenance"]}
                )
                page_records[pnum] = new_rec
                blocks_by_page[pnum] = new_blocks
                if logger is not None:
                    logger.info(
                        "Stage 2.3 BackupSwap",
                        f"leaf {pnum} swapped to {backup_id} (<unclear> {cur_unclear} -> {new_unclear})",
                        page_number=pnum,
                        backup_archive_id=backup_id,
                    )
                results.append(
                    {
                        "page_number": pnum,
                        "backup_archive_id": backup_id,
                        "swapped": True,
                        "unclear_before": cur_unclear,
                        "unclear_after": new_unclear,
                        "leaf": fetch_info.get("leaf"),
                    }
                )
                break
            results.append(
                {
                    "page_number": pnum,
                    "backup_archive_id": backup_id,
                    "swapped": False,
                    "unclear_before": cur_unclear,
                    "unclear_after": new_unclear,
                }
            )
    return results


def _run_or_load_book_map(
    *,
    provider: GeminiProvider,
    pdf_path: Path,
    run_root: Path,
    ledger: CostLedger,
) -> dict[str, Any] | None:
    map_path = run_root / "evidence" / "book_map.json"
    if map_path.is_file():
        saved = json.loads(map_path.read_text(encoding="utf-8"))
        return saved.get("book_map") if isinstance(saved, dict) and "book_map" in saved else saved

    try:
        reserved = ledger.slot(0.05)
    except CostCeilingExceeded:
        return None
    with reserved:
        req = ProviderRequest(
            prompt=load_prompt("book_map"),
            schema_name="book_map",
            settings={
                "thinking_level": "low",
                "pdf_media_resolution": "MEDIA_RESOLUTION_MEDIUM",
                "max_output_tokens": 8192,
            },
        )
        res = provider.generate_from_pdf_file(pdf_path, req)
        if isinstance(res, ProviderSuccess):
            prov = res.provenance
            ledger.release_and_record(
                reserved,
                stage="book_map",
                provider=prov.get("provider", provider.name),
                model=prov.get("model", provider.model),
                cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                input_tokens=int(prov.get("input_tokens") or 0),
                output_tokens=int(prov.get("output_tokens") or 0),
                thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
            )
            atomic_write_json(map_path, {"book_map": res.data, "provenance": prov})
            suggested_path = run_root / "ir" / "chapter_map.suggested.json"
            atomic_write_json(suggested_path, {"sections": res.data.get("sections", [])})
            return res.data

        release_error_or_record(ledger, reserved, "book_map", provider, res)
    return None


def _format_book_map_hint(book_map_data: dict[str, Any] | None) -> str:
    if not book_map_data:
        return ""
    parts: list[str] = []
    rom = book_map_data.get("romanization_convention")
    if rom:
        parts.append(f"Book romanization convention: {rom}.")
    nouns = [str(n) for n in (book_map_data.get("recurring_proper_nouns") or [])[:25] if n]
    if nouns:
        parts.append("Canonical proper nouns in volume: " + ", ".join(nouns) + ".")
    return " ".join(parts)


def _join_hints(*hints: str) -> str:
    return " ".join(h for h in hints if h)


def _build_page_request(
    *,
    png_path: Path,
    page_number: int,
    total_pages: int,
    settings: dict[str, Any],
    system_prompt: str,
    extract_prompt: str,
    cache_name: str | None,
    book_glossary_hint: str = "",
) -> ProviderRequest:
    req_settings: dict[str, Any] = {
        "media_resolution": settings.get("media_resolution", "MEDIA_RESOLUTION_ULTRA_HIGH"),
        "thinking_level": settings.get("thinking_level", "low"),
        "max_output_tokens": int(settings.get("max_output_tokens") or 32768),
    }
    if settings.get("service_tier"):
        req_settings["service_tier"] = settings["service_tier"]
    if cache_name:
        req_settings["cached_content"] = cache_name
        prompt_text = ""
    else:
        req_settings["system_instruction"] = system_prompt
        prompt_text = extract_prompt
    suffix = f"Physical PDF leaf {page_number} of {total_pages}."
    if book_glossary_hint:
        suffix = f"{suffix} {book_glossary_hint}"
    return ProviderRequest(
        prompt=prompt_text,
        schema_name="page_extract_wire",
        image_paths=[str(png_path)],
        dynamic_suffix=suffix,
        settings=req_settings,
    )


_CLEAN_ALPHA_WORD_RE = re.compile(
    r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF\u0370-\u03FF\u0600-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF\u0900-\u0DFF\U00011600-\U0001165F]{3,}"
)
_REPETITION_LOOP_RE = re.compile(r"([^\s.…_─—\-][^.…_─—\n]{23,}?)\1{5,}")


def _clean_witness_alpha_chars(text: str) -> int:
    """Count alphabetic characters inside >=3-letter tokens, ignoring halftone speckle and punctuation."""
    if not text:
        return 0
    return sum(len(m) for m in _CLEAN_ALPHA_WORD_RE.findall(text))


_CSX_MOJIBAKE_CHARS: frozenset[str] = frozenset(
    "\u0123\u0122\u0163\u0162\u0165\u0164\u0159\u0158\u1e03\u1e02"  # CP1250 variant
    "\u0161\u0141\u0125\u0151\u0155\u0143\u1e07"  # š Ł ĥ ő ŕ Ń ḇ
)


def _strip_csx_mojibake(text: str) -> str:
    return "".join(ch for ch in text if ch not in _CSX_MOJIBAKE_CHARS)


# Sunset candidate per D38: kept solely so legacy/new runs catch Flash CSX/Maltese substitution regressions
_UNAMBIGUOUS_CSX_CHARS: frozenset[str] = frozenset("ģĢţŢťŤřŘḃḂŁĥĤġħŐ")
_CSX_LATIN_VOWELS: frozenset[str] = frozenset(
    "aeiouyAEIOUYāĀăĂâÂáÁàÀäÄãÃåÅēĒĕĔêÊéÉèÈëËīĪĭĬîÎíÍìÌïÏōŌŏŎôÔóÓòÒöÖõÕőøØūŪŭŬûÛúÚùÙüÜűŰýÝæÆœŒ"
)
_CYRILLIC_LEAK_RE = re.compile(r"[\u0400-\u04FF]")
_ETHIOPIC_SYLLABICS_ADJ_LEAK_RE = re.compile(
    r"[A-Za-z][\u1200-\u139F\u1400-\u167F\u1950-\u197F]|[\u1200-\u139F\u1400-\u167F\u1950-\u197F][A-Za-z]"
)
_HAN_KANA_HANGUL_RE = re.compile(r"[\u3040-\u30FF\u3400-\u9FFF\uF900-\uFAFF\uAC00-\uD7AF]")


def _iter_wire_texts(wire_data: dict[str, Any]):
    for b in wire_data.get("blocks") or []:
        yield str(b.get("text") or "")
        for cell in b.get("cells") or []:
            yield str(cell.get("text") or "")


def _wire_has_raw_control_chars(wire_data: dict[str, Any]) -> bool:
    """Detect raw ASCII C0/DEL/C1 control characters before `normalize_wire_page` silently strips them."""
    return any(_CONTROL_CHARS_RE.search(txt) for txt in _iter_wire_texts(wire_data))


def _wire_has_cyrillic_leak(wire_data: dict[str, Any]) -> bool:
    """Detect VLM Cyrillic homoglyph tokenizer slips (`негоes`, `объaccordation`, `совмеabouts`)."""
    return any(_CYRILLIC_LEAK_RE.search(txt) for txt in _iter_wire_texts(wire_data))


def _has_csx_s_caron_vowel_slip(text: str) -> bool:
    """Detect CSX `ū -> š` slips (`Mahmšd`, `Rājpšt`) while sparing Slavic/Avestan consonant `š` (`koška`)."""
    for idx, ch in enumerate(text):
        if ch not in {"š", "Š"}:
            continue
        prev = text[idx - 1] if idx > 0 else ""
        nxt = text[idx + 1] if idx + 1 < len(text) else ""
        if prev in _CSX_LATIN_VOWELS or nxt in _CSX_LATIN_VOWELS:
            continue
        if prev.isalpha() or nxt.isalpha():
            return True
    return False


def _wire_has_csx_mojibake(wire_data: dict[str, Any]) -> bool:
    """Detect 1990s CSX/CSX+ Indological web-scrape mojibake leaked from VLM pretraining memory on dense
    Sanskrit/Indological pages. Unambiguous CP1250/CSX glyphs (`ģ`, `ţ`, `ť`, `ř`, `ḃ`, `Ł`, `ĥ`, `ġ`, `ħ`, `Ő`)
    trigger on first occurrence (lowercase `ł` excluded per D34; consonant `š`/`Š` like `koška` spared unless in
    vowel-slip position like `Mahmšd`/`Rājpšt`); other `_CSX_MOJIBAKE_CHARS` require >= 2 hits.
    """
    hits = 0
    for txt in _iter_wire_texts(wire_data):
        if any(ch in _UNAMBIGUOUS_CSX_CHARS for ch in txt) or _has_csx_s_caron_vowel_slip(txt):
            return True
        hits += sum(1 for ch in txt if ch in _CSX_MOJIBAKE_CHARS and ch not in {"š", "Š"})
        if hits >= 2:
            return True
    return False


def _wire_has_cjk_token_leak(
    wire_data: dict[str, Any],
    declared_scripts: frozenset[str] = frozenset(),
) -> bool:
    """Detect VLM CJK/Kana/Hangul or Ethiopic/Syllabics tokenizer slips (respecting declared CJK scripts)."""
    for txt in _iter_wire_texts(wire_data):
        if _ETHIOPIC_SYLLABICS_ADJ_LEAK_RE.search(txt):
            return True
        for m in _HAN_KANA_HANGUL_RE.finditer(txt):
            ds = declarable_scripts_of(m.group(0))
            if not (ds and not ds.isdisjoint(declared_scripts)):
                return True
    return False


_SCANNER_FRONTISPIECE_MARKERS = (
    "digital copy of a book",
    "google book search",
    "books.google.com",
    "usage guidelines",
    "digitized by google",
    "digitized by the internet archive",
    "generated at university of",
    "public domain, google-digitized",
)


def _is_scanner_frontispiece_wire(blocks: list[dict[str, Any]], pf: Any, witness_alpha: int) -> bool:
    """Return True when all wire blocks are non-authorial scanner boilerplate matching archive disclaimers."""
    if not blocks or not all(b.get("type") in {"scanner_residue", "noise"} for b in blocks):
        return False
    if not any(b.get("type") == "scanner_residue" for b in blocks):
        return False
    residue_text = " ".join(str(b.get("text") or "") for b in blocks if b.get("type") == "scanner_residue")
    combined_lower = f"{residue_text} {getattr(pf, 'witness_text', '') or ''}".lower()
    marker_hits = sum(1 for m in _SCANNER_FRONTISPIECE_MARKERS if m in combined_lower)
    return marker_hits >= 2 or (
        marker_hits >= 1 and _clean_witness_alpha_chars(residue_text) >= max(40, int(witness_alpha * 0.25))
    )


def _veto_corrupted_wire_page(
    wire_data: dict[str, Any],
    pf: Any | None = None,
    *,
    declared_scripts: frozenset[str] = frozenset(),
) -> str | None:
    """Return a veto reason code if `wire_data` exhibits raw control bytes, pretraining mojibake, Cyrillic or
    undeclared CJK/Kana/Hangul tokenizer slips, autoregressive repetition loops, or catastrophic silent prose omission.
    """
    if _wire_has_raw_control_chars(wire_data):
        return "raw_control_char_veto"
    if _wire_has_csx_mojibake(wire_data):
        return "csx_mojibake_veto"
    if _wire_has_cyrillic_leak(wire_data):
        return "cyrillic_slip_veto"
    if _wire_has_cjk_token_leak(wire_data, declared_scripts=declared_scripts):
        return "cjk_token_leak_veto"

    blocks = wire_data.get("blocks") or []
    for b in blocks:
        txt = str(b.get("text") or "")
        if len(txt) >= 150 and _REPETITION_LOOP_RE.search(txt):
            return "degenerate_repetition_loop"
        for cell in b.get("cells") or []:
            ctxt = str(cell.get("text") or "")
            if len(ctxt) >= 150 and _REPETITION_LOOP_RE.search(ctxt):
                return "degenerate_repetition_loop"

    if pf is not None:
        witness_alpha = _clean_witness_alpha_chars(str(getattr(pf, "witness_text", "") or ""))
        warnings = set(wire_data.get("warning_codes") or [])
        exempt_warnings = {"blank_page", "tissue_guard", "illegible_region"}
        has_illus = any(b.get("type") == "illustration" for b in blocks)
        if witness_alpha >= 800 and not (warnings & exempt_warnings) and not has_illus:
            ext_parts: list[str] = []
            for b in blocks:
                if b.get("type") in {"scanner_residue", "noise"}:
                    continue
                ext_parts.append(str(b.get("text") or ""))
                for cell in b.get("cells") or []:
                    ext_parts.append(str(cell.get("text") or ""))
            ext_alpha = _clean_witness_alpha_chars(" ".join(ext_parts))
            if ext_alpha < max(80, int(witness_alpha * 0.12)):
                if _is_scanner_frontispiece_wire(blocks, pf, witness_alpha):
                    return None
                return "catastrophic_prose_omission"

    return None


def _fix_upside_down_prerotated_page(
    pnum: int,
    p_rec: dict[str, Any],
    p_blocks: list[dict[str, Any]],
    rotated_pages: set[int] | None,
    renders_dir: Path,
    *,
    raw_dir: Path | None = None,
    wire_json_path: Path | None = None,
    pre_rot_by_page: dict[int, str] | None = None,
) -> None:
    """When a pre-rotated broadside `.oriented.png` is still upside down, flip the image, preview, raw JSON, and block bboxes 180°."""
    if not rotated_pages or pnum not in rotated_pages:
        return
    base_rot = (pre_rot_by_page or {}).get(pnum) or p_rec.get("pre_rotation_applied")
    raw_path = wire_json_path or (raw_dir / f"page_{pnum:04d}.json" if raw_dir is not None else None)
    raw_obj: dict[str, Any] | None = None
    wire_obj: dict[str, Any] | None = None
    already_flipped = False
    if raw_path is not None and raw_path.is_file():
        raw_obj = json.loads(raw_path.read_text(encoding="utf-8"))
        if isinstance(raw_obj.get("wire"), dict):
            wire_obj = raw_obj["wire"]
            already_flipped = bool(wire_obj.get("prerotated_180_applied"))
    needs_flip = p_rec.get("page_orientation") == "upside_down"
    if not needs_flip and not already_flipped:
        if base_rot in {"rotated_cw_90", "rotated_ccw_90", "upside_down"} and not p_rec.get("pre_rotation_applied"):
            p_rec["pre_rotation_applied"] = str(base_rot)
        return
    oriented_png = renders_dir / f"page_{pnum:04d}.oriented.png"
    if oriented_png.is_file():
        from PIL import Image

        with Image.open(oriented_png) as im:
            im.transpose(Image.Transpose.ROTATE_180).save(oriented_png, format="PNG")
    preview_webp = renders_dir.parent / "sideways_previews" / f"page_{pnum:04d}.oriented_oriented_preview.webp"
    if preview_webp.is_file():
        from PIL import Image

        with Image.open(preview_webp) as pim:
            pim.transpose(Image.Transpose.ROTATE_180).save(preview_webp, format="WEBP", quality=80)

    flipped_rot: str | None = None
    if base_rot in {"rotated_cw_90", "rotated_ccw_90", "upside_down"}:
        flipped_rot = compose_orientations(str(base_rot), "upside_down")
        if flipped_rot in {"rotated_cw_90", "rotated_ccw_90", "upside_down"}:
            if pre_rot_by_page is not None:
                pre_rot_by_page[pnum] = flipped_rot
            p_rec["pre_rotation_applied"] = flipped_rot
        else:
            if pre_rot_by_page is not None:
                pre_rot_by_page.pop(pnum, None)
            p_rec.pop("pre_rotation_applied", None)

    if already_flipped and not needs_flip:
        return
    for blk in p_blocks:
        bb = blk.get("bbox")
        if isinstance(bb, list) and len(bb) == 4 and bb != [0, 0, 1000, 1000]:
            x0, y0, x1, y1 = [int(v) for v in bb]
            blk["bbox"] = [max(0, 1000 - x1), max(0, 1000 - y1), min(1000, 1000 - x0), min(1000, 1000 - y0)]
    p_rec["page_orientation"] = "upright"
    if raw_path is not None and raw_obj is not None and wire_obj is not None:
        if wire_obj.get("page_orientation") == "upside_down":
            wire_obj["page_orientation"] = "upright"
            wire_obj["prerotated_180_applied"] = True
            for wblk in wire_obj.get("blocks") or []:
                wbb = wblk.get("bbox")
                if isinstance(wbb, list) and len(wbb) == 4 and wbb != [0, 0, 1000, 1000]:
                    x0, y0, x1, y1 = [int(v) for v in wbb]
                    wblk["bbox"] = [
                        max(0, 1000 - x1),
                        max(0, 1000 - y1),
                        min(1000, 1000 - x0),
                        min(1000, 1000 - y0),
                    ]
            atomic_write_json(raw_path, raw_obj)


def _is_expired_or_invalid_cache_error(res: Any) -> bool:
    if not isinstance(res, ProviderError):
        return False
    msg = (res.message or "").lower()
    return any(
        tok in msg
        for tok in (
            "cachedcontent",
            "cached_content",
            "cache",
            "not found",
            "expired",
            "permission_denied",
            "invalid_argument",
            "404",
            "403",
        )
    )


def _generate_page_extract_with_cache(
    *,
    provider: Any,
    png_path: Path,
    dynamic_suffix: str,
    system_prompt: str,
    extract_prompt: str,
    cache_name: str | None,
    service_tier: str | None,
    max_output_tokens: int,
    thinking_level: str = "low",
    media_resolution: str = "MEDIA_RESOLUTION_ULTRA_HIGH",
) -> tuple[ProviderResult, str | None]:
    prompt_fallback = extract_prompt or load_prompt("page_extract")
    base_settings: dict[str, Any] = {
        "media_resolution": media_resolution,
        "thinking_level": thinking_level,
        "max_output_tokens": max_output_tokens,
    }
    if service_tier:
        base_settings["service_tier"] = service_tier

    if cache_name:
        cached_req = ProviderRequest(
            prompt="",
            schema_name="page_extract_wire",
            image_paths=[str(png_path)],
            dynamic_suffix=dynamic_suffix,
            settings={**base_settings, "cached_content": cache_name},
        )
        res = provider.generate(cached_req)
        if not _is_expired_or_invalid_cache_error(res):
            return res, cache_name
        uncached_req = ProviderRequest(
            prompt=prompt_fallback,
            schema_name="page_extract_wire",
            image_paths=[str(png_path)],
            dynamic_suffix=dynamic_suffix,
            settings={**base_settings, "system_instruction": system_prompt},
        )
        return provider.generate(uncached_req), None

    uncached_req = ProviderRequest(
        prompt=prompt_fallback,
        schema_name="page_extract_wire",
        image_paths=[str(png_path)],
        dynamic_suffix=dynamic_suffix,
        settings={**base_settings, "system_instruction": system_prompt},
    )
    return provider.generate(uncached_req), None


def _run_concurrent_live_primary(
    *,
    primary_provider: Any,
    secondary_fallback: Any,
    candidates: list[int],
    renders_dir: Path,
    rotated_pages: set[int] | None = None,
    pre_rot_by_page: dict[int, str] | None = None,
    raw_dir: Path,
    preflights: dict[int, Any],
    total_pdf_pages: int,
    settings: dict[str, Any],
    system_prompt: str,
    extract_prompt: str,
    cache_name: str | None,
    book_glossary_hint: str,
    workers: int,
    page_hint: Callable[[int], str] | None = None,
    ledger: CostLedger,
    page_records: dict[int, dict[str, Any]],
    blocks_by_page: dict[int, list[dict[str, Any]]],
    tertiary_fallback: Any = None,
    declared_scripts: frozenset[str] = frozenset(),
    logger: RunLogger | None = None,
) -> None:
    service_tier = settings.get("service_tier")
    primary_max_tokens = int(settings.get("max_output_tokens") or 32768)

    def _extract_one(pnum: int) -> tuple[int, dict[str, Any], list[dict[str, Any]], float]:
        t0 = time.monotonic()
        pf = preflights[pnum]
        png_path = _effective_page_png(renders_dir, pnum, rotated_pages)
        eff_cache = cache_name
        hint_text = _join_hints(book_glossary_hint, page_hint(pnum) if page_hint else "")
        req = _build_page_request(
            png_path=png_path,
            page_number=pnum,
            total_pages=total_pdf_pages,
            settings=settings,
            system_prompt=system_prompt,
            extract_prompt=extract_prompt,
            cache_name=eff_cache,
            book_glossary_hint=hint_text,
        )
        with ledger.slot() as reserved:
            result = primary_provider.generate(req)
            if eff_cache and _is_expired_or_invalid_cache_error(result):
                release_error_or_record(
                    ledger, reserved, "page_extract_failed", primary_provider, result, page_number=pnum
                )
                eff_cache = None
                reserved.renew()
                req_uncached = _build_page_request(
                    png_path=png_path,
                    page_number=pnum,
                    total_pages=total_pdf_pages,
                    settings=settings,
                    system_prompt=system_prompt,
                    extract_prompt=extract_prompt,
                    cache_name=None,
                    book_glossary_hint=hint_text,
                )
                result = primary_provider.generate(req_uncached)
            veto_reason = (
                _veto_corrupted_wire_page(result.data, pf, declared_scripts=declared_scripts)
                if isinstance(result, ProviderSuccess)
                else None
            )
            if isinstance(result, ProviderSuccess) and veto_reason is None:
                prov = result.provenance
                ledger.release_and_record(
                    reserved,
                    stage="page_extract",
                    provider=prov.get("provider", primary_provider.name),
                    model=prov.get("model", primary_provider.model),
                    cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                    page_number=pnum,
                    input_tokens=int(prov.get("input_tokens") or 0),
                    cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                    output_tokens=int(prov.get("output_tokens") or 0),
                    thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
                )
                atomic_write_json(raw_dir / f"page_{pnum:04d}.json", {"wire": result.data, "provenance": prov})
                p_rec, p_blocks = normalize_wire_page(
                    result.data,
                    page_number=pnum,
                    page_count=total_pdf_pages,
                    source_page_sha256=pf.source_page_sha256,
                    provenance=prov,
                )
                _fix_upside_down_prerotated_page(
                    pnum,
                    p_rec,
                    p_blocks,
                    rotated_pages,
                    renders_dir,
                    raw_dir=raw_dir,
                    pre_rot_by_page=pre_rot_by_page,
                )
                return pnum, p_rec, p_blocks, time.monotonic() - t0

            # Record failed or vetoed primary attempt spend if any, then attempt bounded rescue
            primary_baseline = ""
            if isinstance(result, ProviderSuccess):
                failed_prov = result.provenance or {}
                err_for_rescue = ProviderError(
                    kind=ProviderErrorKind.SCHEMA_INVALID,
                    message=f"Primary extraction vetoed ({veto_reason})",
                    provenance=failed_prov,
                )
                fail_status = str(veto_reason or "quality_veto")
                raw_plain = _wire_plain_text(result.data)
                primary_baseline = _strip_csx_mojibake(raw_plain) if veto_reason == "csx_mojibake_veto" else raw_plain
            else:
                failed_prov = result.provenance or {}
                err_for_rescue = result
                fail_status = result.kind.value
            ledger.release_and_record(
                reserved,
                stage="page_extract_failed",
                provider=failed_prov.get("provider", primary_provider.name),
                model=failed_prov.get("model", primary_provider.model),
                cost_usd=float(failed_prov.get("cost_estimate_usd") or 0.0),
                page_number=pnum,
                input_tokens=int(failed_prov.get("input_tokens") or 0),
                cached_input_tokens=int(failed_prov.get("cached_input_tokens") or 0),
                output_tokens=int(failed_prov.get("output_tokens") or 0),
                thoughts_tokens=int(failed_prov.get("thoughts_tokens") or 0),
                status=fail_status,
            )
        rp, p_rec, p_blocks = _rescue_failed_page(
            pnum=pnum,
            err=err_for_rescue,
            png_path=png_path,
            pf=pf,
            total_pdf_pages=total_pdf_pages,
            primary_provider=primary_provider,
            secondary_fallback=secondary_fallback,
            tertiary_fallback=tertiary_fallback,
            system_prompt=system_prompt,
            raw_dir=raw_dir,
            ledger=ledger,
            primary_baseline_text=primary_baseline,
            cache_name=eff_cache,
            service_tier=service_tier,
            extract_prompt=extract_prompt,
            primary_max_output_tokens=primary_max_tokens,
            declared_scripts=declared_scripts,
        )
        _fix_upside_down_prerotated_page(
            rp,
            p_rec,
            p_blocks,
            rotated_pages,
            renders_dir,
            raw_dir=raw_dir,
            pre_rot_by_page=pre_rot_by_page,
        )
        return rp, p_rec, p_blocks, time.monotonic() - t0

    done_count = 0
    total_cands = len(candidates)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        future_map = {pool.submit(_extract_one, pnum): pnum for pnum in candidates}
        for fut in as_completed(future_map):
            pnum = future_map[fut]
            done_count += 1
            try:
                _, p_rec, p_blocks, dur_s = fut.result()
                page_records[pnum] = p_rec
                blocks_by_page[pnum] = p_blocks
                if logger is not None:
                    prov = p_rec.get("provenance") or {}
                    in_tok = int(prov.get("input_tokens") or 0)
                    c_tok = int(prov.get("cached_input_tokens") or 0)
                    c_ratio = (c_tok / in_tok) if in_tok > 0 else None
                    logger.page_progress(
                        done_count,
                        total_cands,
                        page_number=pnum,
                        model=str(prov.get("model") or primary_provider.model),
                        status=str(p_rec.get("status") or "ok"),
                        cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                        total_spent_usd=ledger.total_spent_usd,
                        ceiling_usd=ledger.ceiling_usd,
                        cached_ratio=c_ratio,
                        duration_s=dur_s,
                    )
            except CostCeilingExceeded as exc:
                page_records[pnum] = make_fail_closed_page_record(
                    pnum, preflights[pnum].source_page_sha256, f"halted_by_cost_ceiling: {exc}"
                )
                blocks_by_page[pnum] = []
                if logger is not None:
                    logger.warn("Cost Ceiling", f"p.{pnum:04d} halted -> {exc}", page_number=pnum)


def _run_gemini_batch_primary(
    *,
    primary_provider: GeminiProvider,
    candidates: list[int],
    renders_dir: Path,
    rotated_pages: set[int] | None = None,
    pre_rot_by_page: dict[int, str] | None = None,
    raw_dir: Path,
    preflights: dict[int, Any],
    total_pdf_pages: int,
    settings: dict[str, Any],
    system_prompt: str,
    extract_prompt: str,
    prompt_sha256: str = "",
    cache_name: str | None,
    book_glossary_hint: str,
    ledger: CostLedger,
    page_records: dict[int, dict[str, Any]],
    blocks_by_page: dict[int, list[dict[str, Any]]],
    secondary_fallback: Any,
    tertiary_fallback: Any = None,
    declared_scripts: frozenset[str] = frozenset(),
    page_hint: Callable[[int], str] | None = None,
    run_root: Path,
    logger: RunLogger | None = None,
) -> None:
    service_tier = settings.get("service_tier")
    primary_max_tokens = int(settings.get("max_output_tokens") or 32768)
    items: list[BatchItemRequest] = []
    req_by_key: dict[str, ProviderRequest] = {}
    for pnum in candidates:
        key = f"page_{pnum:04d}"
        req = _build_page_request(
            png_path=_effective_page_png(renders_dir, pnum, rotated_pages),
            page_number=pnum,
            total_pages=total_pdf_pages,
            settings=settings,
            system_prompt=system_prompt,
            extract_prompt=extract_prompt,
            cache_name=cache_name,
            book_glossary_hint=_join_hints(book_glossary_hint, page_hint(pnum) if page_hint else ""),
        )
        items.append(BatchItemRequest(key=key, request=req))
        req_by_key[key] = req

    batch_meta_path = run_root / "evidence" / "batch_job.json"
    saved_meta: dict[str, Any] = {}
    if batch_meta_path.is_file():
        saved_meta = json.loads(batch_meta_path.read_text(encoding="utf-8"))
        saved_cands = saved_meta.get("candidate_pages")
        saved_cnt = saved_meta.get("candidate_count")
        meta_valid = (
            (not saved_meta.get("model") or saved_meta.get("model") == primary_provider.model)
            and (
                not saved_meta.get("prompt_sha256")
                or not prompt_sha256
                or saved_meta.get("prompt_sha256") == prompt_sha256
            )
            and (saved_cands is None or list(saved_cands) == list(candidates))
            and (saved_cnt is None or int(saved_cnt) == len(candidates))
        )
        if not meta_valid:
            saved_meta = {}

    if saved_meta and (saved_meta.get("complete") or ("job_name" in saved_meta and "shards" not in saved_meta)):
        job_names = [str(j) for j in (saved_meta.get("job_names") or [saved_meta["job_name"]])]
        shards_meta = list(saved_meta.get("shards") or [])
    else:
        # Pre-batch cost ceiling guard before uploading & submitting asynchronous batch job
        if ledger.ceiling_usd is not None:
            est_batch = estimate_cost_usd(
                primary_provider.pricing_family,
                primary_provider.model,
                input_tokens=len(candidates) * 10500,
                output_tokens=len(candidates) * 1500,
                thoughts_tokens=len(candidates) * (1250 if str(primary_provider.model).startswith("gemini-4") else 0),
                cached_input_tokens=len(candidates) * (7800 if cache_name else 0),
                is_batch=True,
            )
            if (ledger.total_spent_usd + est_batch) > ledger.ceiling_usd:
                ledger.cancelled_event.set()
                for pnum in candidates:
                    page_records[pnum] = make_fail_closed_page_record(
                        pnum,
                        preflights[pnum].source_page_sha256,
                        f"halted_by_pre_batch_ceiling: estimated ${est_batch:.4f} exceeds ceiling ${ledger.ceiling_usd:.4f}",
                    )
                    blocks_by_page[pnum] = []
                return

        def _persist_partial_shards(cur_shards: list[dict[str, Any]]) -> None:
            atomic_write_json(
                batch_meta_path,
                {
                    "job_name": cur_shards[0]["job_name"],
                    "job_names": [s["job_name"] for s in cur_shards],
                    "shards": cur_shards,
                    "cache_name": cache_name,
                    "complete": False,
                    "model": primary_provider.model,
                    "prompt_sha256": prompt_sha256,
                    "candidate_pages": list(candidates),
                    "candidate_count": len(candidates),
                },
            )

        shards = primary_provider.submit_batch_jobs(
            items,
            run_root / "evidence" / "batch_requests.jsonl",
            display_name=f"akshara-{run_root.name}",
            existing_shards=saved_meta.get("shards"),
            on_shard_submitted=_persist_partial_shards,
        )
        shards_meta = list(shards)
        job_names = [str(s["job_name"]) for s in shards]
        atomic_write_json(
            batch_meta_path,
            {
                "job_name": job_names[0],
                "job_names": job_names,
                "shards": shards,
                "cache_name": cache_name,
                "complete": True,
                "model": primary_provider.model,
                "prompt_sha256": prompt_sha256,
                "candidate_pages": list(candidates),
                "candidate_count": len(candidates),
            },
        )

    if logger is not None:
        job_label = job_names[0] if len(job_names) == 1 else f"{len(job_names)} shards ({job_names[0]}..)"
        logger.info(
            "Stage 2/5 Batch",
            f"polling Gemini Batch {job_label} ({len(candidates)} pages @ 50% discount)...",
            job_names=job_names,
            candidate_count=len(candidates),
        )
    uploaded_files_by_job = {
        str(s["job_name"]): str(s["uploaded_file_name"])
        for s in shards_meta
        if s.get("job_name") and s.get("uploaded_file_name")
    }
    batch_results = primary_provider.wait_and_collect_batches(
        job_names,
        req_by_key,
        uploaded_files_by_job=uploaded_files_by_job or None,
    )
    for pnum in candidates:
        key = f"page_{pnum:04d}"
        res = batch_results.get(key)
        pf = preflights[pnum]
        veto_reason = (
            _veto_corrupted_wire_page(res.data, pf, declared_scripts=declared_scripts)
            if isinstance(res, ProviderSuccess)
            else None
        )
        if isinstance(res, ProviderSuccess) and veto_reason is None:
            prov = res.provenance
            ledger.release_and_record(
                0.0,
                stage="page_extract_batch",
                provider=prov.get("provider", "gemini"),
                model=prov.get("model", primary_provider.model),
                cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                page_number=pnum,
                input_tokens=int(prov.get("input_tokens") or 0),
                cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                output_tokens=int(prov.get("output_tokens") or 0),
                thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
                is_batch=True,
            )
            atomic_write_json(raw_dir / f"page_{pnum:04d}.json", {"wire": res.data, "provenance": prov})
            p_rec, p_blocks = normalize_wire_page(
                res.data,
                page_number=pnum,
                page_count=total_pdf_pages,
                source_page_sha256=pf.source_page_sha256,
                provenance=prov,
            )
            _fix_upside_down_prerotated_page(
                pnum,
                p_rec,
                p_blocks,
                rotated_pages,
                renders_dir,
                raw_dir=raw_dir,
                pre_rot_by_page=pre_rot_by_page,
            )
            page_records[pnum] = p_rec
            blocks_by_page[pnum] = p_blocks
        else:
            batch_baseline = ""
            if isinstance(res, ProviderSuccess):
                prov = res.provenance or {}
                ledger.release_and_record(
                    0.0,
                    stage="page_extract_batch_vetoed",
                    provider=prov.get("provider", "gemini"),
                    model=prov.get("model", primary_provider.model),
                    cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                    page_number=pnum,
                    input_tokens=int(prov.get("input_tokens") or 0),
                    cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                    output_tokens=int(prov.get("output_tokens") or 0),
                    thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
                    status=str(veto_reason or "quality_veto"),
                    is_batch=True,
                )
                err = ProviderError(
                    kind=ProviderErrorKind.SCHEMA_INVALID,
                    message=f"Batch extraction vetoed ({veto_reason})",
                    provenance=prov,
                )
                raw_plain = _wire_plain_text(res.data)
                batch_baseline = _strip_csx_mojibake(raw_plain) if veto_reason == "csx_mojibake_veto" else raw_plain
            elif isinstance(res, ProviderError):
                if not any(
                    e.get("page_number") == pnum and e.get("stage") == "page_extract_batch_failed"
                    for e in getattr(ledger, "_entries", [])
                ):
                    release_error_or_record(
                        ledger, 0.0, "page_extract_batch_failed", primary_provider, res, page_number=pnum, is_batch=True
                    )
                err = res
            else:
                err = ProviderError(ProviderErrorKind.UNKNOWN, "Missing from batch output")
            try:  # a ceiling hit here must not abort the loop: later batch pages are already paid for
                _, p_rec, p_blocks = _rescue_failed_page(
                    pnum=pnum,
                    err=err,
                    png_path=_effective_page_png(renders_dir, pnum, rotated_pages),
                    pf=pf,
                    total_pdf_pages=total_pdf_pages,
                    primary_provider=primary_provider,
                    secondary_fallback=secondary_fallback,
                    tertiary_fallback=tertiary_fallback,
                    system_prompt=system_prompt,
                    raw_dir=raw_dir,
                    ledger=ledger,
                    primary_baseline_text=batch_baseline,
                    cache_name=cache_name,
                    service_tier=service_tier,
                    extract_prompt=extract_prompt,
                    primary_max_output_tokens=primary_max_tokens,
                    declared_scripts=declared_scripts,
                )
            except CostCeilingExceeded as exc:
                page_records[pnum] = make_fail_closed_page_record(
                    pnum, pf.source_page_sha256, f"halted_by_cost_ceiling: {exc}"
                )
                blocks_by_page[pnum] = []
                continue
            _fix_upside_down_prerotated_page(
                pnum,
                p_rec,
                p_blocks,
                rotated_pages,
                renders_dir,
                raw_dir=raw_dir,
                pre_rot_by_page=pre_rot_by_page,
            )
            page_records[pnum] = p_rec
            blocks_by_page[pnum] = p_blocks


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
                    "max_output_tokens": 32768,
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
                    if len(w) == len(norm_num) and sum(1 for a, b in zip(w, norm_num) if a != b) == 1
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


def _rescue_failed_page(
    *,
    pnum: int,
    err: ProviderError,
    png_path: Path,
    pf: Any,
    total_pdf_pages: int,
    primary_provider: Any,
    secondary_fallback: Any = None,
    tertiary_fallback: Any = None,
    system_prompt: str,
    raw_dir: Path,
    ledger: CostLedger,
    primary_baseline_text: str = "",
    cache_name: str | None = None,
    service_tier: str | None = None,
    extract_prompt: str = "",
    primary_max_output_tokens: int = 32768,
    declared_scripts: frozenset[str] = frozenset(),
) -> tuple[int, dict[str, Any], list[dict[str, Any]]]:
    baseline_text = primary_baseline_text or pf.witness_text
    active_cache = cache_name
    # Step A1: If RECITATION, try scanline-indexed `[L01]` retry on primary first (never pass cached `page_extract`)
    if err.kind == ProviderErrorKind.RECITATION:
        with ledger.slot() as reserved:
            rec_settings: dict[str, Any] = {
                "system_instruction": system_prompt,
                "media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH",
                "thinking_level": "low",
                "max_output_tokens": 32768,
            }
            if service_tier:
                rec_settings["service_tier"] = service_tier
            retry_req = ProviderRequest(
                prompt=load_prompt("recitation_retry"),
                schema_name="page_extract_wire",
                image_paths=[str(png_path)],
                dynamic_suffix=f"Archival scan leaf {pnum}.",
                settings=rec_settings,
            )
            retry_res = primary_provider.generate(retry_req)
            if isinstance(retry_res, ProviderSuccess):
                prov = retry_res.provenance
                ledger.release_and_record(
                    reserved,
                    stage="recitation_retry",
                    provider=prov.get("provider", primary_provider.name),
                    model=prov.get("model", primary_provider.model),
                    cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                    page_number=pnum,
                    input_tokens=int(prov.get("input_tokens") or 0),
                    cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                    output_tokens=int(prov.get("output_tokens") or 0),
                    thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
                )
                if _veto_corrupted_wire_page(retry_res.data, pf, declared_scripts=declared_scripts) is None:
                    atomic_write_json(raw_dir / f"page_{pnum:04d}.json", {"wire": retry_res.data, "provenance": prov})
                    p_rec, p_blocks = normalize_wire_page(
                        retry_res.data,
                        page_number=pnum,
                        page_count=total_pdf_pages,
                        source_page_sha256=pf.source_page_sha256,
                        provenance=prov,
                    )
                    return pnum, p_rec, p_blocks
                err = ProviderError(ProviderErrorKind.SCHEMA_INVALID, "recitation retry vetoed")
            else:
                release_error_or_record(
                    ledger, reserved, "recitation_retry", primary_provider, retry_res, page_number=pnum
                )
                if retry_res.kind == ProviderErrorKind.MAX_TOKENS:
                    err = retry_res

    # Step A1b: A page that ran out of output tokens is re-read by the same reader at 32k -> 65k
    # before any lower model sees it; jump straight to 65k if primary already ran >= 32k or used >= 30k tokens.
    if err.kind == ProviderErrorKind.MAX_TOKENS:
        did_64k_primary_retry = False
        already_failed_32k = any(
            e.get("page_number") == pnum and e.get("stage") == "max_tokens_retry" and e.get("status") == "max_tokens"
            for e in getattr(ledger, "_entries", [])
        )
        err_prov = getattr(err, "provenance", None) or {}
        used_toks = int(err_prov.get("output_tokens") or 0) + int(err_prov.get("thoughts_tokens") or 0)
        skip_32k = already_failed_32k or primary_max_output_tokens >= 32768 or used_toks >= 30000
        should_try_64k = skip_32k
        if not skip_32k:
            with ledger.slot() as reserved:
                long_res, active_cache = _generate_page_extract_with_cache(
                    provider=primary_provider,
                    png_path=png_path,
                    dynamic_suffix=f"Physical PDF leaf {pnum} of {total_pdf_pages}.",
                    system_prompt=system_prompt,
                    extract_prompt=extract_prompt,
                    cache_name=active_cache,
                    service_tier=service_tier,
                    max_output_tokens=32768,
                )
                if isinstance(long_res, ProviderSuccess):
                    prov = long_res.provenance
                    ledger.release_and_record(
                        reserved,
                        stage="max_tokens_retry",
                        provider=prov.get("provider", primary_provider.name),
                        model=prov.get("model", primary_provider.model),
                        cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                        page_number=pnum,
                        input_tokens=int(prov.get("input_tokens") or 0),
                        cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                        output_tokens=int(prov.get("output_tokens") or 0),
                        thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
                    )
                    if _veto_corrupted_wire_page(long_res.data, pf, declared_scripts=declared_scripts) is None:
                        atomic_write_json(
                            raw_dir / f"page_{pnum:04d}.json", {"wire": long_res.data, "provenance": prov}
                        )
                        p_rec, p_blocks = normalize_wire_page(
                            long_res.data,
                            page_number=pnum,
                            page_count=total_pdf_pages,
                            source_page_sha256=pf.source_page_sha256,
                            provenance=prov,
                        )
                        return pnum, p_rec, p_blocks
                    should_try_64k = True
                else:
                    release_error_or_record(
                        ledger, reserved, "max_tokens_retry", primary_provider, long_res, page_number=pnum
                    )
                    if long_res.kind == ProviderErrorKind.MAX_TOKENS:
                        should_try_64k = True

        if should_try_64k:
            did_64k_primary_retry = True
            with ledger.slot() as reserved_64k:
                xl_res, active_cache = _generate_page_extract_with_cache(
                    provider=primary_provider,
                    png_path=png_path,
                    dynamic_suffix=f"Physical PDF leaf {pnum} of {total_pdf_pages}.",
                    system_prompt=system_prompt,
                    extract_prompt=extract_prompt,
                    cache_name=active_cache,
                    service_tier=service_tier,
                    max_output_tokens=65536,
                )
                if isinstance(xl_res, ProviderSuccess):
                    prov = xl_res.provenance
                    ledger.release_and_record(
                        reserved_64k,
                        stage="max_tokens_64k_retry",
                        provider=prov.get("provider", primary_provider.name),
                        model=prov.get("model", primary_provider.model),
                        cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                        page_number=pnum,
                        input_tokens=int(prov.get("input_tokens") or 0),
                        cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                        output_tokens=int(prov.get("output_tokens") or 0),
                        thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
                    )
                    if _veto_corrupted_wire_page(xl_res.data, pf, declared_scripts=declared_scripts) is None:
                        atomic_write_json(raw_dir / f"page_{pnum:04d}.json", {"wire": xl_res.data, "provenance": prov})
                        p_rec, p_blocks = normalize_wire_page(
                            xl_res.data,
                            page_number=pnum,
                            page_count=total_pdf_pages,
                            source_page_sha256=pf.source_page_sha256,
                            provenance=prov,
                        )
                        return pnum, p_rec, p_blocks
                    err = ProviderError(ProviderErrorKind.SCHEMA_INVALID, "64k retry vetoed")
                else:
                    release_error_or_record(
                        ledger, reserved_64k, "max_tokens_64k_retry", primary_provider, xl_res, page_number=pnum
                    )
    else:
        did_64k_primary_retry = False

    # Step A1c: Retry primary reader once live at 65k tokens on any non-RECITATION / non-MAX_TOKENS error
    # (e.g. batch glitch, SCHEMA_INVALID, timeout, rate limit) BEFORE falling back to any lower model.
    if not did_64k_primary_retry and err.kind not in {ProviderErrorKind.RECITATION, ProviderErrorKind.MAX_TOKENS}:
        try:
            reserved = ledger.slot()
        except CostCeilingExceeded:
            reserved = None
        if reserved is not None:
            with reserved:
                prim_retry_res, active_cache = _generate_page_extract_with_cache(
                    provider=primary_provider,
                    png_path=png_path,
                    dynamic_suffix=f"Physical PDF leaf {pnum} of {total_pdf_pages}.",
                    system_prompt=system_prompt,
                    extract_prompt=extract_prompt,
                    cache_name=active_cache,
                    service_tier=service_tier,
                    max_output_tokens=65536,
                )
                if isinstance(prim_retry_res, ProviderSuccess):
                    prov = prim_retry_res.provenance
                    ledger.release_and_record(
                        reserved,
                        stage="primary_quality_retry",
                        provider=prov.get("provider", primary_provider.name),
                        model=prov.get("model", primary_provider.model),
                        cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                        page_number=pnum,
                        input_tokens=int(prov.get("input_tokens") or 0),
                        cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                        output_tokens=int(prov.get("output_tokens") or 0),
                        thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
                    )
                    if _veto_corrupted_wire_page(prim_retry_res.data, pf, declared_scripts=declared_scripts) is None:
                        atomic_write_json(
                            raw_dir / f"page_{pnum:04d}.json", {"wire": prim_retry_res.data, "provenance": prov}
                        )
                        p_rec, p_blocks = normalize_wire_page(
                            prim_retry_res.data,
                            page_number=pnum,
                            page_count=total_pdf_pages,
                            source_page_sha256=pf.source_page_sha256,
                            provenance=prov,
                        )
                        return pnum, p_rec, p_blocks
                    err = ProviderError(ProviderErrorKind.SCHEMA_INVALID, "primary quality retry vetoed")
                else:
                    release_error_or_record(
                        ledger, reserved, "primary_quality_retry", primary_provider, prim_retry_res, page_number=pnum
                    )
                    if prim_retry_res.kind in {
                        ProviderErrorKind.MAX_TOKENS,
                        ProviderErrorKind.RECITATION,
                        ProviderErrorKind.SCHEMA_INVALID,
                    }:
                        err = prim_retry_res

    # Step A2: Same-tier 2-band split on primary reader BEFORE downgrading model (Buchanan III / 2-col guard)
    can_primary_split = isinstance(primary_provider, GeminiProvider) or (
        "gemini" in str(getattr(primary_provider, "name", "")).lower() and hasattr(primary_provider, "generate")
    )
    if can_primary_split and err.kind in {
        ProviderErrorKind.RECITATION,
        ProviderErrorKind.MAX_TOKENS,
        ProviderErrorKind.SCHEMA_INVALID,
    }:
        is_recitation = err.kind == ProviderErrorKind.RECITATION
        band_hit = _rescue_recitation_split_bands(
            pnum=pnum,
            png_path=png_path,
            pf=pf,
            total_pdf_pages=total_pdf_pages,
            primary_provider=primary_provider,
            system_prompt=system_prompt,
            raw_dir=raw_dir,
            ledger=ledger,
            prompt_name="recitation_retry" if is_recitation else "page_extract",
            band_max_tokens=8192 if is_recitation else 32768,
            cache_name=active_cache if not is_recitation else None,
            service_tier=service_tier,
            extract_prompt=extract_prompt,
            declared_scripts=declared_scripts,
        )
        if band_hit is not None:
            return band_hit

    # Steps A3–A4: Deduplicated Gemini fallback chain (upgrade-first `gemini-4-neon`, then `gemini-3.8-flash`),
    # exhausting full-page + 2-band split per fallback tier before advancing (D46).
    _transient_or_auth = {
        ProviderErrorKind.AUTH,
        ProviderErrorKind.PROVIDER_UNAVAILABLE,
        ProviderErrorKind.RATE_LIMITED,
        ProviderErrorKind.TIMEOUT,
    }
    seen_models: set[str] = {str(getattr(primary_provider, "model", "") or "")}
    fallback_chain: list[tuple[str, Any]] = []
    for stage_name, fb in (
        ("secondary_gemini_rescue", secondary_fallback),
        ("tertiary_gemini_rescue", tertiary_fallback),
    ):
        if fb is None:
            continue
        fb_model = str(getattr(fb, "model", "") or "")
        if fb_model and fb_model in seen_models:
            continue
        if fb_model:
            seen_models.add(fb_model)
        fallback_chain.append((stage_name, fb))

    for stage_name, fb in fallback_chain:
        with ledger.slot() as reserved:
            sec_prompt = (
                load_prompt("recitation_retry")
                if err.kind == ProviderErrorKind.RECITATION
                else load_prompt("page_extract")
            )
            sec_settings: dict[str, Any] = {
                "system_instruction": system_prompt,
                "media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH",
                "thinking_level": "low",
                "max_output_tokens": 65536 if err.kind == ProviderErrorKind.MAX_TOKENS else 32768,
            }
            if service_tier:
                sec_settings["service_tier"] = service_tier
            sec_req = ProviderRequest(
                prompt=sec_prompt,
                schema_name="page_extract_wire",
                image_paths=[str(png_path)],
                dynamic_suffix=f"Archival scan leaf {pnum} of {total_pdf_pages}.",
                settings=sec_settings,
            )
            sec_res = fb.generate(sec_req)
            fb_transient_or_auth = isinstance(sec_res, ProviderError) and sec_res.kind in _transient_or_auth
            if isinstance(sec_res, ProviderSuccess):
                prov = sec_res.provenance
                ledger.release_and_record(
                    reserved,
                    stage=stage_name,
                    provider=prov.get("provider", fb.name),
                    model=prov.get("model", fb.model),
                    cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                    page_number=pnum,
                    input_tokens=int(prov.get("input_tokens") or 0),
                    cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                    output_tokens=int(prov.get("output_tokens") or 0),
                    thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
                )
                if _veto_corrupted_wire_page(
                    sec_res.data, pf, declared_scripts=declared_scripts
                ) is None and not should_veto_rescue_diacritic_loss(baseline_text, _wire_plain_text(sec_res.data)):
                    atomic_write_json(raw_dir / f"page_{pnum:04d}.json", {"wire": sec_res.data, "provenance": prov})
                    p_rec, p_blocks = normalize_wire_page(
                        sec_res.data,
                        page_number=pnum,
                        page_count=total_pdf_pages,
                        source_page_sha256=pf.source_page_sha256,
                        provenance=prov,
                    )
                    return pnum, p_rec, p_blocks
            else:
                release_error_or_record(ledger, reserved, stage_name, fb, sec_res, page_number=pnum)

        split_kind: ProviderErrorKind | None = None
        if isinstance(sec_res, ProviderError) and sec_res.kind in {
            ProviderErrorKind.RECITATION,
            ProviderErrorKind.MAX_TOKENS,
        }:
            split_kind = sec_res.kind
        elif err.kind in {ProviderErrorKind.RECITATION, ProviderErrorKind.MAX_TOKENS}:
            split_kind = err.kind
        can_fb_split = isinstance(fb, GeminiProvider) or (
            "gemini" in str(getattr(fb, "name", "")).lower() and hasattr(fb, "generate")
        )
        if not fb_transient_or_auth and split_kind is not None and can_fb_split:
            is_recitation = split_kind == ProviderErrorKind.RECITATION
            band_hit = _rescue_recitation_split_bands(
                pnum=pnum,
                png_path=png_path,
                pf=pf,
                total_pdf_pages=total_pdf_pages,
                primary_provider=fb,
                system_prompt=system_prompt,
                raw_dir=raw_dir,
                ledger=ledger,
                prompt_name="recitation_retry" if is_recitation else "page_extract",
                band_max_tokens=8192 if is_recitation else 32768,
                cache_name=None,
                service_tier=service_tier,
                extract_prompt=extract_prompt,
                declared_scripts=declared_scripts,
            )
            if band_hit is not None:
                return band_hit

    return pnum, make_fail_closed_page_record(pnum, pf.source_page_sha256, f"{err.kind.value}: {err.message}"), []


def _find_horizontal_whitespace_cut_norm(png_path: Path) -> int:
    """Find the cleanest inter-line horizontal whitespace row near the middle (440..560 norm) of `png_path`."""
    from PIL import Image, ImageOps

    with Image.open(png_path) as img:
        gray = ImageOps.autocontrast(img.convert("L"), cutoff=1)
        w, h = gray.size
        px = gray.load()
        y_lo = int(h * 0.44)
        y_hi = int(h * 0.56)
        best_y = int(h * 0.50)
        best_ink = w + 1
        for y in range(y_lo, max(y_lo + 1, y_hi)):
            ink = sum(1 for x in range(int(w * 0.08), int(w * 0.92), 2) if px[x, y] < 175)
            if ink < best_ink:
                best_ink = ink
                best_y = y
                if ink == 0:
                    break
        return max(420, min(580, int(round(best_y * 1000.0 / max(1, h)))))


def _detect_two_column_vertical_gutter_norm(png_path: Path) -> int | None:
    """Detect a clear central vertical gutter (`x in 440..560`) between two dark body columns, else None."""
    from PIL import Image, ImageOps

    with Image.open(png_path) as img:
        gray = ImageOps.autocontrast(img.convert("L"), cutoff=1)
        w, h = gray.size
        if w < 80 or h < 80:
            return None
        px = gray.load()
        ys = list(range(int(h * 0.16), max(int(h * 0.16) + 1, int(h * 0.84)), max(1, h // 250)))
        if not ys:
            return None
        step_x = max(1, w // 400)
        left_xs = list(range(int(w * 0.12), max(int(w * 0.12) + 1, int(w * 0.42)), step_x))
        right_xs = list(range(int(w * 0.58), max(int(w * 0.58) + 1, int(w * 0.88)), step_x))
        left_density = sum(1 for y in ys for x in left_xs if px[x, y] < 175) / float(max(1, len(ys) * len(left_xs)))
        right_density = sum(1 for y in ys for x in right_xs if px[x, y] < 175) / float(max(1, len(ys) * len(right_xs)))
        if left_density < 0.025 or right_density < 0.025:
            return None

        x_lo = int(w * 0.44)
        x_hi = max(x_lo + 1, int(w * 0.56))
        best_x = w // 2
        best_ratio = 1.0
        for x in range(x_lo, x_hi):
            wx0 = max(0, x - 1)
            wx1 = min(w, x + 2)
            dark = sum(1 for y in ys for wx in range(wx0, wx1) if px[wx, y] < 175)
            ratio = dark / float(max(1, len(ys) * (wx1 - wx0)))
            if ratio < best_ratio or (ratio == best_ratio and abs(x - w // 2) < abs(best_x - w // 2)):
                best_ratio = ratio
                best_x = x

        if best_ratio > 0.015 or best_ratio > 0.12 * min(left_density, right_density):
            return None

        span_half = max(2, int(w * 0.015))
        sx0 = max(0, best_x - span_half)
        sx1 = min(w, best_x + span_half + 1)
        spanning_rows = sum(1 for y in ys if any(px[wx, y] < 175 for wx in range(sx0, sx1)))
        spanning_row_ratio = spanning_rows / float(len(ys))
        if spanning_row_ratio > 0.10:
            return None
        return max(440, min(560, int(round(best_x * 1000.0 / w))))


def _rescue_recitation_split_bands(
    *,
    pnum: int,
    png_path: Path,
    pf: Any,
    total_pdf_pages: int,
    primary_provider: Any,
    system_prompt: str,
    raw_dir: Path,
    ledger: CostLedger,
    prompt_name: str = "recitation_retry",
    band_max_tokens: int = 8192,
    cache_name: str | None = None,
    service_tier: str | None = None,
    extract_prompt: str = "",
    declared_scripts: frozenset[str] = frozenset(),
) -> tuple[int, dict[str, Any], list[dict[str, Any]]] | None:
    v_cut = _detect_two_column_vertical_gutter_norm(png_path)
    band_dir = raw_dir.parent / "recitation_bands"
    band_dir.mkdir(parents=True, exist_ok=True)
    if v_cut is not None:
        split_axis = "vertical"
        cut_norm = v_cut
        band_specs = [
            ("left", band_dir / f"page_{pnum:04d}_left.png", [0, 0, cut_norm, 1000], 0.0, cut_norm / 1000.0),
            (
                "right",
                band_dir / f"page_{pnum:04d}_right.png",
                [cut_norm, 0, 1000, 1000],
                float(cut_norm),
                (1000.0 - cut_norm) / 1000.0,
            ),
        ]
    else:
        split_axis = "horizontal"
        cut_norm = _find_horizontal_whitespace_cut_norm(png_path)
        band_specs = [
            ("top", band_dir / f"page_{pnum:04d}_top.png", [0, 0, 1000, cut_norm], 0.0, cut_norm / 1000.0),
            (
                "bot",
                band_dir / f"page_{pnum:04d}_bot.png",
                [0, cut_norm, 1000, 1000],
                float(cut_norm),
                (1000.0 - cut_norm) / 1000.0,
            ),
        ]

    for _, band_png, crop_box, _, _ in band_specs:
        crop_normalized_bbox(png_path, crop_box, band_png, pad_norm=0)

    prompt_txt = load_prompt(prompt_name)
    active_cache = cache_name if prompt_name == "page_extract" else None
    band_blocks: list[list[dict[str, Any]]] = [[], []]
    printed_folio: str | None = None
    band_orientations: list[str] = []
    band_warnings: list[str] = []
    total_cost = 0.0
    total_in = 0
    total_cached_in = 0
    total_out = 0
    total_thoughts = 0

    for idx, (label, band_png, _, offset, scale) in enumerate(band_specs):
        with ledger.slot() as reserved:
            dyn_suffix = f"Archival scan leaf {pnum} ({label} {'column' if split_axis == 'vertical' else 'half'})."
            if prompt_name == "page_extract" and active_cache:
                res, active_cache = _generate_page_extract_with_cache(
                    provider=primary_provider,
                    png_path=band_png,
                    dynamic_suffix=dyn_suffix,
                    system_prompt=system_prompt,
                    extract_prompt=extract_prompt or prompt_txt,
                    cache_name=active_cache,
                    service_tier=service_tier,
                    max_output_tokens=band_max_tokens,
                )
            else:
                band_settings: dict[str, Any] = {
                    "system_instruction": system_prompt,
                    "media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH",
                    "thinking_level": "low",
                    "max_output_tokens": band_max_tokens,
                }
                if service_tier:
                    band_settings["service_tier"] = service_tier
                req = ProviderRequest(
                    prompt=prompt_txt,
                    schema_name="page_extract_wire",
                    image_paths=[str(band_png)],
                    dynamic_suffix=dyn_suffix,
                    settings=band_settings,
                )
                res = primary_provider.generate(req)
            if not isinstance(res, ProviderSuccess):
                release_error_or_record(
                    ledger, reserved, f"recitation_band_{label}", primary_provider, res, page_number=pnum
                )
                return None
            prov = res.provenance
            cost = float(prov.get("cost_estimate_usd") or 0.0)
            total_cost += cost
            total_in += int(prov.get("input_tokens") or 0)
            total_cached_in += int(prov.get("cached_input_tokens") or 0)
            total_out += int(prov.get("output_tokens") or 0)
            total_thoughts += int(prov.get("thoughts_tokens") or 0)
            ledger.release_and_record(
                reserved,
                stage=f"recitation_band_{label}",
                provider=prov.get("provider", primary_provider.name),
                model=prov.get("model", primary_provider.model),
                cost_usd=cost,
                page_number=pnum,
                input_tokens=int(prov.get("input_tokens") or 0),
                cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                output_tokens=int(prov.get("output_tokens") or 0),
                thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
            )
        if _veto_corrupted_wire_page(res.data, None, declared_scripts=declared_scripts) is not None:
            return None
        if not printed_folio and res.data.get("printed_folio"):
            printed_folio = str(res.data["printed_folio"])
        b_orient = str(res.data.get("page_orientation") or "upright")
        if b_orient != "upright":
            band_orientations.append(b_orient)
        for wc in res.data.get("warning_codes") or []:
            if wc and wc not in band_warnings:
                band_warnings.append(str(wc))
        _, norm_band_blocks = normalize_wire_page(
            res.data,
            page_number=pnum,
            page_count=total_pdf_pages,
            source_page_sha256=pf.source_page_sha256,
            provenance=prov,
        )
        if not norm_band_blocks:
            from PIL import Image

            with Image.open(band_png) as b_im:
                band_ink, _ = measure_ink_density(b_im)
            if band_ink >= 0.015:
                return None
        for nb in norm_band_blocks:
            x0, y0, x1, y1 = nb["bbox"]
            if split_axis == "vertical":
                remapped_bbox = [
                    max(0, min(1000, int(round(offset + x0 * scale)))),
                    y0,
                    max(0, min(1000, int(round(offset + x1 * scale)))),
                    y1,
                ]
            else:
                remapped_bbox = [
                    x0,
                    max(0, min(1000, int(round(offset + y0 * scale)))),
                    x1,
                    max(0, min(1000, int(round(offset + y1 * scale)))),
                ]
            raw_entry: dict[str, Any] = {
                "type": nb["type"],
                "bbox": remapped_bbox,
                "text": nb["tagged_text"],
            }
            if nb.get("heading_level") is not None:
                raw_entry["heading_level"] = nb["heading_level"]
            if nb.get("note_label") is not None:
                raw_entry["note_label"] = nb["note_label"]
            if nb.get("table_role") is not None:
                raw_entry["table_role"] = nb["table_role"]
            if nb.get("continues_from_prev"):
                raw_entry["continues_from_prev"] = True
            if nb.get("continues_to_next"):
                raw_entry["continues_to_next"] = True
            if nb.get("cells") is not None:
                raw_entry["cells"] = [
                    {"text": c["text"], "colspan": c["colspan"], "rowspan": c["rowspan"]} for c in nb["cells"]
                ]
            band_blocks[idx].append(raw_entry)

    first_blocks, second_blocks = band_blocks
    # Merge any paragraph split across the inter-band boundary
    if first_blocks and second_blocks:
        last_first = first_blocks[-1]
        first_second = second_blocks[0]
        if (
            last_first["type"] == "body"
            and first_second["type"] == "body"
            and not re.search(r"[.!?\"'”’]\s*$", last_first["text"].strip())
            and re.match(r"^\s*(?:<[ib]>)?[a-z]", first_second["text"])
        ):
            last_first["text"] = f"{last_first['text'].rstrip()}\n{first_second['text'].lstrip()}"
            last_first["bbox"] = [
                min(last_first["bbox"][0], first_second["bbox"][0]),
                min(last_first["bbox"][1], first_second["bbox"][1]),
                max(last_first["bbox"][2], first_second["bbox"][2]),
                max(last_first["bbox"][3], first_second["bbox"][3]),
            ]
            if first_second.get("continues_to_next"):
                last_first["continues_to_next"] = True
            second_blocks = second_blocks[1:]

    merged_orientation = band_orientations[0] if len(set(band_orientations)) == 1 else "upright"
    merged_wire = {
        "printed_folio": printed_folio,
        "page_orientation": merged_orientation,
        "warning_codes": band_warnings,
        "blocks": first_blocks + second_blocks,
    }
    if _veto_corrupted_wire_page(merged_wire, pf, declared_scripts=declared_scripts) is not None:
        return None
    merged_prov = {
        "provider": primary_provider.name,
        "model": primary_provider.model,
        "stage": "recitation_2band_split",
        "split_axis": split_axis,
        "input_tokens": total_in,
        "cached_input_tokens": total_cached_in,
        "output_tokens": total_out,
        "thoughts_tokens": total_thoughts,
        "cost_estimate_usd": total_cost,
    }
    atomic_write_json(raw_dir / f"page_{pnum:04d}.json", {"wire": merged_wire, "provenance": merged_prov})
    p_rec, p_blocks = normalize_wire_page(
        merged_wire,
        page_number=pnum,
        page_count=total_pdf_pages,
        source_page_sha256=pf.source_page_sha256,
        provenance=merged_prov,
    )
    return pnum, p_rec, p_blocks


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
                pf is not None
                and getattr(pf, "likely_sideways", False)
                and (bbox[2] - bbox[0]) > 2 * max(1, bbox[3] - bbox[1])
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
            batch_results = provider.wait_and_collect_batches(
                job_names,
                req_by_key,
                uploaded_files_by_job=uploaded_by_job or None,
            )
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


def _arbiter_page_image(src_png: Path, arbiter_dir: Path | None, max_long_px: int = 1200) -> str:
    """Return a `<= 1200 px` WebP thumbnail under `arbiter_dir/thumbs/` so 2-page arbiter JSONL shards stay lean."""
    if arbiter_dir is None or not src_png.is_file():
        return str(src_png)
    thumb_path = arbiter_dir / "thumbs" / f"{src_png.stem}_{max_long_px}.webp"
    if thumb_path.is_file() and thumb_path.stat().st_size > 0:
        return str(thumb_path)
    try:
        from PIL import Image

        with Image.open(src_png) as img:
            work = img.convert("RGB")
            if max(work.size) > max_long_px:
                scale = max_long_px / float(max(work.size))
                work = work.resize(
                    (max(1, int(round(work.width * scale))), max(1, int(round(work.height * scale)))),
                    Image.Resampling.LANCZOS,
                )
            thumb_path.parent.mkdir(parents=True, exist_ok=True)
            work.save(thumb_path, format="WEBP", quality=80)
        return str(thumb_path)
    except Exception:
        return str(src_png)


def _build_arbiter_request(
    *,
    arbiter_prompt: str,
    left_p: int,
    right_p: int,
    left_blocks: list[dict[str, Any]],
    right_blocks: list[dict[str, Any]],
    renders_dir: Path,
    rotated_pages: set[int] | None = None,
    arbiter_dir: Path | None = None,
) -> ProviderRequest:
    summary_payload = {
        "left_page": left_p,
        "left_blocks": [
            {
                "block_id": b["block_id"],
                "type": b["type"],
                "note_label": b.get("note_label"),
                "continues_to_next": b.get("continues_to_next"),
                "text": b["tagged_text"][-400:],
            }
            for b in left_blocks
            if b["type"] not in {"running_header", "folio", "scanner_residue", "noise"}
        ],
        "right_page": right_p,
        "right_blocks": [
            {
                "block_id": b["block_id"],
                "type": b["type"],
                "note_label": b.get("note_label"),
                "continues_from_prev": b.get("continues_from_prev"),
                "text": b["tagged_text"][:400],
            }
            for b in right_blocks
            if b["type"] not in {"running_header", "folio", "scanner_residue", "noise"}
        ],
    }
    imgs = [
        _arbiter_page_image(p, arbiter_dir)
        for p in (
            _effective_page_png(renders_dir, left_p, rotated_pages),
            _effective_page_png(renders_dir, right_p, rotated_pages),
        )
        if p.is_file()
    ]
    return ProviderRequest(
        prompt=arbiter_prompt,
        schema_name="continuation_arbiter",
        image_paths=imgs,
        dynamic_suffix=json.dumps(summary_payload, ensure_ascii=False),
        settings={
            "media_resolution": "MEDIA_RESOLUTION_MEDIUM",
            "thinking_level": "low",
            "max_output_tokens": 4096,
        },
    )


def _run_selective_continuation_arbiter(
    *,
    provider: Any,
    target_pages: list[int],
    blocks_by_page: dict[int, list[dict[str, Any]]],
    renders_dir: Path,
    rotated_pages: set[int] | None = None,
    arbiter_dir: Path,
    ledger: CostLedger,
    use_batch: bool = False,
) -> dict[str, Any]:
    """Run deterministic continuation fast-path first; invoke 2-page VLM arbiter only on genuinely ambiguous boundaries."""
    decisions: dict[str, Any] = {}
    arbiter_prompt = load_prompt("continuation_and_apparatus")
    sorted_pages = sorted(target_pages)
    vlm_pairs: list[tuple[int, int, str, Path]] = []

    def _has_prose_or_notes_or_tables(blks: list[dict[str, Any]]) -> bool:
        return any(b["type"] in {"body", "blockquote", "footnote", "table_row"} for b in blks)

    prose_capable_pages = [p for p in sorted_pages if _has_prose_or_notes_or_tables(blocks_by_page.get(p) or [])]
    for left_p, right_p in zip(prose_capable_pages, prose_capable_pages[1:]):
        # Allow pairing across up to 4 intervening blank/plate/illustration-only leaves (e.g. copperplates + blank versos)
        if right_p - left_p > 5:
            continue
        left_blocks = blocks_by_page.get(left_p) or []
        right_blocks = blocks_by_page.get(right_p) or []
        if not left_blocks or not right_blocks:
            continue

        needs_vlm = _boundary_needs_vlm_arbiter(left_blocks, right_blocks)
        pair_key = f"{left_p:04d}_{right_p:04d}"
        cached_file = arbiter_dir / f"pair_{pair_key}.json"
        if cached_file.is_file():
            decisions[pair_key] = json.loads(cached_file.read_text(encoding="utf-8"))
            continue

        if not needs_vlm:
            decisions[pair_key] = _deterministic_boundary_decision(left_blocks, right_blocks)
            continue

        vlm_pairs.append((left_p, right_p, pair_key, cached_file))

    if not vlm_pairs:
        return decisions

    if use_batch and isinstance(provider, GeminiProvider) and len(vlm_pairs) >= 4:
        items: list[BatchItemRequest] = []
        req_by_key: dict[str, ProviderRequest] = {}
        for left_p, right_p, pair_key, _ in vlm_pairs:
            req = _build_arbiter_request(
                arbiter_prompt=arbiter_prompt,
                left_p=left_p,
                right_p=right_p,
                left_blocks=blocks_by_page.get(left_p) or [],
                right_blocks=blocks_by_page.get(right_p) or [],
                renders_dir=renders_dir,
                rotated_pages=rotated_pages,
                arbiter_dir=arbiter_dir,
            )
            key = f"pair_{pair_key}"
            items.append(BatchItemRequest(key=key, request=req))
            req_by_key[key] = req

        batch_meta_path = arbiter_dir / "arbiter_batch_job.json"
        if batch_meta_path.is_file():
            saved_meta = json.loads(batch_meta_path.read_text(encoding="utf-8"))
            if "shards" in saved_meta:
                shards = list(saved_meta["shards"])
            else:
                shards = [{"job_name": str(saved_meta["job_name"])}]
        else:
            if ledger.ceiling_usd is not None:
                est_batch = estimate_cost_usd(
                    provider.pricing_family,
                    provider.model,
                    input_tokens=len(vlm_pairs) * 3200,
                    output_tokens=len(vlm_pairs) * 350,
                    is_batch=True,
                )
                if (ledger.total_spent_usd + est_batch) > ledger.ceiling_usd:
                    for left_p, right_p, pair_key, _ in vlm_pairs:
                        decisions[pair_key] = _deterministic_boundary_decision(
                            blocks_by_page.get(left_p) or [],
                            blocks_by_page.get(right_p) or [],
                        )
                    return decisions
            shards = provider.submit_batch_jobs(
                items,
                arbiter_dir / "arbiter_batch_requests.jsonl",
                display_name=f"akshara-arbiter-{arbiter_dir.parent.parent.name}",
                on_shard_submitted=lambda partial: atomic_write_json(
                    batch_meta_path, {"shards": partial, "pair_count": len(vlm_pairs)}
                ),
            )
            atomic_write_json(batch_meta_path, {"shards": shards, "pair_count": len(vlm_pairs)})

        job_names = [str(s["job_name"]) for s in shards]
        uploaded_by_job = {
            str(s["job_name"]): str(s["uploaded_file_name"]) for s in shards if s.get("uploaded_file_name")
        }
        batch_results = provider.wait_and_collect_batches(
            job_names,
            req_by_key,
            uploaded_files_by_job=uploaded_by_job,
        )
        for left_p, right_p, pair_key, cached_file in vlm_pairs:
            res = batch_results.get(f"pair_{pair_key}")
            if isinstance(res, ProviderSuccess):
                prov = res.provenance
                ledger.release_and_record(
                    0.0,
                    stage="continuation_arbiter_batch",
                    provider=prov.get("provider", provider.name),
                    model=prov.get("model", provider.model),
                    cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                    page_number=left_p,
                    input_tokens=int(prov.get("input_tokens") or 0),
                    output_tokens=int(prov.get("output_tokens") or 0),
                    thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
                    is_batch=True,
                )
                atomic_write_json(cached_file, res.data)
                decisions[pair_key] = res.data
            else:
                if isinstance(res, ProviderError):
                    release_error_or_record(
                        ledger, 0.0, "continuation_arbiter_batch", provider, res, page_number=left_p, is_batch=True
                    )
                decisions[pair_key] = _deterministic_boundary_decision(
                    blocks_by_page.get(left_p) or [],
                    blocks_by_page.get(right_p) or [],
                )
        return decisions

    for left_p, right_p, pair_key, cached_file in vlm_pairs:
        left_blocks = blocks_by_page.get(left_p) or []
        right_blocks = blocks_by_page.get(right_p) or []
        try:
            reserved = ledger.slot(0.005)
        except CostCeilingExceeded:
            decisions[pair_key] = _deterministic_boundary_decision(left_blocks, right_blocks)
            continue
        with reserved:
            req = _build_arbiter_request(
                arbiter_prompt=arbiter_prompt,
                left_p=left_p,
                right_p=right_p,
                left_blocks=left_blocks,
                right_blocks=right_blocks,
                renders_dir=renders_dir,
                rotated_pages=rotated_pages,
                arbiter_dir=arbiter_dir,
            )
            res = provider.generate(req)
            if isinstance(res, ProviderSuccess):
                prov = res.provenance
                ledger.release_and_record(
                    reserved,
                    stage="continuation_arbiter",
                    provider=prov.get("provider", provider.name),
                    model=prov.get("model", provider.model),
                    cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                    page_number=left_p,
                    input_tokens=int(prov.get("input_tokens") or 0),
                    cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                    output_tokens=int(prov.get("output_tokens") or 0),
                    thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
                )
                atomic_write_json(cached_file, res.data)
                decisions[pair_key] = res.data
            else:
                release_error_or_record(ledger, reserved, "continuation_arbiter", provider, res, page_number=left_p)
                decisions[pair_key] = _deterministic_boundary_decision(left_blocks, right_blocks)

    return decisions


def _boundary_needs_vlm_arbiter(left_blocks: list[dict[str, Any]], right_blocks: list[dict[str, Any]]) -> bool:
    """Invoke VLM arbiter only when split footnotes, cross-page tables, or ambiguous prose joins exist."""
    if any(b["type"] == "footnote" and b.get("continues_to_next") for b in left_blocks):
        return True
    if any(
        b["type"] == "footnote" and (b.get("continues_from_prev") or b.get("note_label") is None) for b in right_blocks
    ):
        return True
    left_tables = [b for b in left_blocks if b["type"] == "table_row"]
    right_tables = [b for b in right_blocks if b["type"] == "table_row"]
    if left_tables and right_tables:
        return True
    left_prose = [b for b in left_blocks if b["type"] in {"body", "blockquote"}]
    right_prose = [b for b in right_blocks if b["type"] in {"body", "blockquote"}]
    if left_prose and right_prose:
        last_txt = left_prose[-1]["plain_text"].rstrip()
        if last_txt.endswith(("-", "‐")):
            return True
    return False


def _deterministic_boundary_decision(
    left_blocks: list[dict[str, Any]], right_blocks: list[dict[str, Any]]
) -> dict[str, Any]:
    left_prose = [b for b in left_blocks if b["type"] in {"body", "blockquote"}]
    right_prose = [b for b in right_blocks if b["type"] in {"body", "blockquote"}]
    verdict = "not_applicable"
    left_id = left_prose[-1]["block_id"] if left_prose else None
    right_id = right_prose[0]["block_id"] if right_prose else None
    hyphen_action = "none"
    if left_prose and right_prose:
        last_txt = left_prose[-1]["plain_text"].rstrip()
        first_txt = right_prose[0]["plain_text"].lstrip()
        if (
            left_prose[-1].get("continues_to_next")
            or right_prose[0].get("continues_from_prev")
            or (last_txt and last_txt[-1] not in ".!?\"'”’" and first_txt[:1].islower())
        ):
            verdict = "join_same_paragraph"
            if last_txt.endswith(("-", "‐")):
                act = decide_boundary_hyphen_action(last_txt, first_txt)
                hyphen_action = (
                    "drop_soft_hyphen" if act == "drop" else ("keep_hard_hyphen" if act != "none" else "none")
                )
        else:
            verdict = "keep_separate"
    return {
        "prose_join": {
            "left_block_id": left_id,
            "right_block_id": right_id,
            "verdict": verdict,
            "hyphen_action": hyphen_action,
            "rationale": "deterministic_syntax_check",
        },
        "footnote_continuations": [],
        "table_continuation": {"continues_table": False, "drop_repeated_header_ids": []},
        "note_links": [],
        "margin_anchors": [],
    }

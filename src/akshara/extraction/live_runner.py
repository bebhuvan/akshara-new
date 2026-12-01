"""Concurrent live primary page-extraction runner.

Extracted from `pipeline.py` under the `D52` size ratchet.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json
from akshara.core.cost import CostCeilingExceeded, CostLedger, release_error_or_record
from akshara.core.run_log import RunLogger
from akshara.extraction.normalize import make_fail_closed_page_record, normalize_wire_page
from akshara.extraction.page_requests import (
    build_page_request,
    effective_page_png,
    fix_upside_down_prerotated_page,
    is_expired_or_invalid_cache_error,
    join_hints,
    wire_plain_text,
)
from akshara.extraction.page_rescue import rescue_failed_page
from akshara.extraction.wire_vetoes import _strip_csx_mojibake, _veto_corrupted_wire_page
from akshara.providers import GeminiProvider, ProviderError, ProviderErrorKind, ProviderSuccess
from akshara.providers.gemini import gemini_supports_explicit_cache

DEFAULT_LIVE_TIMEOUT_MS = 180_000


def _needs_implicit_cache_warmup(
    *,
    provider: Any,
    cache_name: str | None,
    candidates: list[int],
    workers: int,
) -> bool:
    """Gemini 4 lacks explicit caching; warm the shared prompt prefix on 1 page before fanning out."""
    model = getattr(provider, "model", None)
    return (
        cache_name is None
        and len(candidates) >= 2
        and workers > 1
        and isinstance(provider, GeminiProvider)
        and bool(model)
        and not gemini_supports_explicit_cache(model)
        and getattr(provider, "name", "") != "mock"
    )


def run_concurrent_live_primary(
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
    rescue_fn: Callable[..., tuple[int, dict[str, Any], list[dict[str, Any]]]] | None = None,
) -> None:
    eff_rescue = rescue_fn if rescue_fn is not None else rescue_failed_page

    service_tier = settings.get("service_tier")
    primary_max_tokens = int(settings.get("max_output_tokens") or 65536)
    eff_settings = dict(settings)
    if eff_settings.get("timeout_ms") is None and getattr(primary_provider, "name", "") != "mock":
        eff_settings["timeout_ms"] = DEFAULT_LIVE_TIMEOUT_MS

    def _extract_one(pnum: int) -> tuple[int, dict[str, Any], list[dict[str, Any]], float]:
        t0 = time.monotonic()
        pf = preflights[pnum]
        png_path = effective_page_png(renders_dir, pnum, rotated_pages)
        eff_cache = cache_name
        hint_text = join_hints(book_glossary_hint, page_hint(pnum) if page_hint else "")
        req = build_page_request(
            png_path=png_path,
            page_number=pnum,
            total_pages=total_pdf_pages,
            settings=eff_settings,
            system_prompt=system_prompt,
            extract_prompt=extract_prompt,
            cache_name=eff_cache,
            book_glossary_hint=hint_text,
        )
        if eff_settings.get("timeout_ms") is not None:
            req.settings["timeout_ms"] = int(eff_settings["timeout_ms"])
        with ledger.slot() as reserved:
            result = primary_provider.generate(req)
            if eff_cache and is_expired_or_invalid_cache_error(result):
                release_error_or_record(
                    ledger, reserved, "page_extract_failed", primary_provider, result, page_number=pnum
                )
                eff_cache = None
                reserved.renew()
                req_uncached = build_page_request(
                    png_path=png_path,
                    page_number=pnum,
                    total_pages=total_pdf_pages,
                    settings=eff_settings,
                    system_prompt=system_prompt,
                    extract_prompt=extract_prompt,
                    cache_name=None,
                    book_glossary_hint=hint_text,
                )
                if eff_settings.get("timeout_ms") is not None:
                    req_uncached.settings["timeout_ms"] = int(eff_settings["timeout_ms"])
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
                fix_upside_down_prerotated_page(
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
                raw_plain = wire_plain_text(result.data)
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
        rp, p_rec, p_blocks = eff_rescue(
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
        fix_upside_down_prerotated_page(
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

    def _record_page_result(
        pnum: int,
        fetch_result: Callable[[], tuple[int, dict[str, Any], list[dict[str, Any]], float]],
    ) -> None:
        nonlocal done_count
        done_count += 1
        try:
            _, p_rec, p_blocks, dur_s = fetch_result()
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

    pool_candidates = candidates
    if _needs_implicit_cache_warmup(
        provider=primary_provider,
        cache_name=cache_name,
        candidates=candidates,
        workers=workers,
    ):
        if logger is not None:
            logger.info(
                "Implicit Cache",
                f"warming prefix on p.{candidates[0]:04d} before {workers}-worker pool ({primary_provider.model})",
                page_number=candidates[0],
                workers=workers,
            )
        _record_page_result(candidates[0], lambda: _extract_one(candidates[0]))
        pool_candidates = candidates[1:]

    if pool_candidates:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            future_map = {pool.submit(_extract_one, pnum): pnum for pnum in pool_candidates}
            for fut in as_completed(future_map):
                _record_page_result(future_map[fut], fut.result)


_run_concurrent_live_primary = run_concurrent_live_primary

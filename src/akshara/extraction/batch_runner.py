"""Gemini & Anthropic Batch API primary page-extraction runner."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json
from akshara.core.cost import CostCeilingExceeded, CostLedger, release_error_or_record
from akshara.core.pricing import estimate_cost_usd
from akshara.core.run_log import RunLogger
from akshara.extraction.normalize import make_fail_closed_page_record, normalize_wire_page
from akshara.extraction.page_requests import (
    build_page_request as _build_page_request,
)
from akshara.extraction.page_requests import (
    effective_page_png as _effective_page_png,
)
from akshara.extraction.page_requests import (
    fix_upside_down_prerotated_page as _fix_upside_down_prerotated_page,
)
from akshara.extraction.page_requests import (
    join_hints as _join_hints,
)
from akshara.extraction.page_requests import (
    wire_plain_text as _wire_plain_text,
)
from akshara.extraction.page_rescue import rescue_failed_page
from akshara.extraction.rescue_policy import resolve_batch_rescue_service_tier
from akshara.extraction.wire_vetoes import _strip_csx_mojibake, _veto_corrupted_wire_page
from akshara.providers import (
    AnthropicProvider,
    BatchItemRequest,
    GeminiProvider,
    ProviderError,
    ProviderErrorKind,
    ProviderRequest,
    ProviderSuccess,
)


def _is_completed_batch_meta(saved_meta: dict[str, Any]) -> bool:
    return bool(saved_meta.get("complete") or ("job_name" in saved_meta and "shards" not in saved_meta))


def _batch_meta_matches(saved_meta: dict[str, Any], *, model: str, prompt_sha256: str, candidates: list[int]) -> bool:
    if saved_meta.get("model") and saved_meta.get("model") != model:
        return False
    if saved_meta.get("prompt_sha256") and prompt_sha256 and saved_meta.get("prompt_sha256") != prompt_sha256:
        return False
    saved_cands = saved_meta.get("candidate_pages")
    saved_cnt = saved_meta.get("candidate_count")
    if _is_completed_batch_meta(saved_meta):
        return saved_cands is None or (bool(candidates) and set(candidates).issubset({int(p) for p in saved_cands}))
    return (saved_cands is None or list(saved_cands) == list(candidates)) and (
        saved_cnt is None or int(saved_cnt) == len(candidates)
    )


def has_reusable_batch_job(run_root: Path, *, model: str, prompt_sha256: str, candidates: list[int]) -> bool:
    batch_meta_path = run_root / "evidence" / "batch_job.json"
    if not candidates or not batch_meta_path.is_file():
        return False
    saved_meta = json.loads(batch_meta_path.read_text(encoding="utf-8"))
    return _is_completed_batch_meta(saved_meta) and _batch_meta_matches(
        saved_meta, model=model, prompt_sha256=prompt_sha256, candidates=candidates
    )


def _has_ledger_stage(ledger: CostLedger, page_number: int, stage: str) -> bool:
    return any(e.get("page_number") == page_number and e.get("stage") == stage for e in ledger.entries)


def run_gemini_batch_primary(
    *,
    primary_provider: GeminiProvider | AnthropicProvider,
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
    rescue_fn: Callable[..., tuple[int, dict[str, Any], list[dict[str, Any]]]] | None = None,
) -> None:
    eff_rescue = rescue_fn if rescue_fn is not None else rescue_failed_page
    service_tier = resolve_batch_rescue_service_tier(settings)
    primary_max_tokens = int(settings.get("max_output_tokens") or 65536)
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
        loaded_meta = json.loads(batch_meta_path.read_text(encoding="utf-8"))
        if _batch_meta_matches(
            loaded_meta, model=primary_provider.model, prompt_sha256=prompt_sha256, candidates=candidates
        ):
            saved_meta = loaded_meta

    if saved_meta and _is_completed_batch_meta(saved_meta):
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
            f"polling {primary_provider.name.title()} Batch {job_label} ({len(candidates)} pages @ 50% discount)...",
            job_names=job_names,
            candidate_count=len(candidates),
        )
    uploaded_files_by_job = {
        str(s["job_name"]): str(s["uploaded_file_name"])
        for s in shards_meta
        if s.get("job_name") and s.get("uploaded_file_name")
    }
    collect_kw: dict[str, Any] = {"uploaded_files_by_job": uploaded_files_by_job or None}
    if type(primary_provider).wait_and_collect_batches in (
        GeminiProvider.wait_and_collect_batches,
        AnthropicProvider.wait_and_collect_batches,
    ):
        collect_kw["raw_output_dir"] = run_root / "evidence" / "batch_outputs"
    batch_results = primary_provider.wait_and_collect_batches(job_names, req_by_key, **collect_kw)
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
            if not _has_ledger_stage(ledger, pnum, "page_extract_batch"):
                ledger.release_and_record(
                    0.0,
                    stage="page_extract_batch",
                    provider=prov.get("provider", primary_provider.name),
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
                if not _has_ledger_stage(ledger, pnum, "page_extract_batch_vetoed"):
                    ledger.release_and_record(
                        0.0,
                        stage="page_extract_batch_vetoed",
                        provider=prov.get("provider", primary_provider.name),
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
                if not _has_ledger_stage(ledger, pnum, "page_extract_batch_failed"):
                    release_error_or_record(
                        ledger, 0.0, "page_extract_batch_failed", primary_provider, res, page_number=pnum, is_batch=True
                    )
                err = res
            else:
                err = ProviderError(ProviderErrorKind.UNKNOWN, "Missing from batch output")
            try:  # a ceiling hit here must not abort the loop: later batch pages are already paid for
                _, p_rec, p_blocks = eff_rescue(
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

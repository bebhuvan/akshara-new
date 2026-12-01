"""Bounded multi-stage page-extraction rescue ladder (`D46`).

Stages:
- Same-tier recitation / anti-scanline prompt retry
- Same-tier 2-band / 2x2 quad geometric split before model downgrade
- Upgrade-first fallback chain (`gemini-4-neon` -> `gemini-3.8-flash`)
- Emergency Claude Opus prose rescue with diacritic-retention veto
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json
from akshara.core.cost import CostCeilingExceeded, CostLedger, release_error_or_record
from akshara.core.schema import load_prompt
from akshara.extraction.normalize import make_fail_closed_page_record, normalize_wire_page
from akshara.extraction.page_requests import (
    generate_page_extract_with_cache as _generate_page_extract_with_cache,
)
from akshara.extraction.page_requests import (
    wire_plain_text as _wire_plain_text,
)
from akshara.extraction.rescue_policy import (
    build_gemini_fallback_chain,
    should_skip_recitation_stage,
)
from akshara.extraction.wire_vetoes import _veto_corrupted_wire_page
from akshara.providers import (
    GeminiProvider,
    ProviderError,
    ProviderErrorKind,
    ProviderRequest,
    ProviderSuccess,
)
from akshara.source.pdf_ingest import crop_normalized_bbox, measure_ink_density
from akshara.validation.scripts_and_orthography import should_veto_rescue_diacritic_loss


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
    primary_max_output_tokens: int = 65536,
    declared_scripts: frozenset[str] = frozenset(),
) -> tuple[int, dict[str, Any], list[dict[str, Any]]]:
    baseline_text = primary_baseline_text or pf.witness_text
    active_cache = cache_name
    primary_model = getattr(primary_provider, "model", None)
    # Step A1: If RECITATION, try scanline-indexed `[L01]` retry on primary first unless Gemini 4 (D90)
    if err.kind == ProviderErrorKind.RECITATION and not should_skip_recitation_stage(primary_model, err.kind):
        with ledger.slot() as reserved:
            rec_settings: dict[str, Any] = {
                "system_instruction": system_prompt,
                "media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH",
                "thinking_level": "low",
                "max_output_tokens": 65536,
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

    # Step A1b: A page that ran out of output tokens is re-read by the same reader up to 65k
    # before any lower model sees it; primary >= 65k skips redundant 64k retries and splits into bands.
    if err.kind == ProviderErrorKind.MAX_TOKENS:
        did_64k_primary_retry = False
        already_failed_32k = any(
            e.get("page_number") == pnum and e.get("stage") == "max_tokens_retry" and e.get("status") == "max_tokens"
            for e in getattr(ledger, "_entries", [])
        )
        err_prov = getattr(err, "provenance", None) or {}
        used_toks = int(err_prov.get("output_tokens") or 0) + int(err_prov.get("thoughts_tokens") or 0)
        skip_32k = already_failed_32k or primary_max_output_tokens >= 32768 or used_toks >= 30000
        should_try_64k = skip_32k and primary_max_output_tokens < 65536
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
    if (
        can_primary_split
        and not should_skip_recitation_stage(primary_model, err.kind)
        and err.kind in {ProviderErrorKind.RECITATION, ProviderErrorKind.MAX_TOKENS, ProviderErrorKind.SCHEMA_INVALID}
    ):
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
    fallback_chain = build_gemini_fallback_chain(primary_provider, secondary_fallback, tertiary_fallback, err.kind)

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
                "max_output_tokens": 65536,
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
        return max(420, min(580, round(best_y * 1000.0 / max(1, h))))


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
        return max(440, min(560, round(best_x * 1000.0 / w)))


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
                    max(0, min(1000, round(offset + x0 * scale))),
                    y0,
                    max(0, min(1000, round(offset + x1 * scale))),
                    y1,
                ]
            else:
                remapped_bbox = [
                    x0,
                    max(0, min(1000, round(offset + y0 * scale))),
                    x1,
                    max(0, min(1000, round(offset + y1 * scale))),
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


rescue_failed_page = _rescue_failed_page

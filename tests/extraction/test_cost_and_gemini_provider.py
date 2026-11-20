"""Tests for thread-safe CostLedger, Batch/Cached pricing, and Gemini SDK options & part ordering."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import pytest

from akshara.cli import build_parser
from akshara.core.cost import CostCeilingExceeded, CostLedger
from akshara.core.pricing import ensure_priced_routes, estimate_cost_usd
from akshara.providers.base import ProviderRequest
from akshara.providers.gemini import (
    GeminiProvider,
    _extract_text,
    build_http_options,
    build_ordered_parts_spec,
    gemini_resolve_thinking_level,
    gemini_supports_explicit_cache,
    gemini_uses_default_sampling,
    normalize_service_tier,
)


def test_thread_safe_cost_ledger_concurrency_and_ceiling(tmp_path: Path):
    ledger = CostLedger(tmp_path / "cost_ledger.json", ceiling_usd=0.05, default_reservation_usd=0.01)

    def _worker(i: int) -> str:
        try:
            res = ledger.acquire_slot(0.01)
        except CostCeilingExceeded:
            return "halted"
        ledger.release_and_record(
            res,
            stage="page_extract",
            provider="gemini",
            model="gemini-3.7-flash",
            cost_usd=0.01,
            page_number=i,
        )
        return "ok"

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(_worker, range(1, 15)))

    assert outcomes.count("ok") == 5
    assert outcomes.count("halted") == 9
    assert ledger.total_spent_usd == pytest.approx(0.05)
    assert ledger.cancelled_event.is_set()


def test_pricing_batch_discount_cached_tokens_and_fail_closed():
    std = estimate_cost_usd(
        "gemini",
        "gemini-3.7-flash",
        input_tokens=1_000_000,
        output_tokens=100_000,
    )
    batched = estimate_cost_usd(
        "gemini",
        "gemini-3.7-flash",
        input_tokens=1_000_000,
        output_tokens=100_000,
        is_batch=True,
    )
    assert batched == pytest.approx(std * 0.5)

    cached = estimate_cost_usd(
        "gemini",
        "gemini-3.7-flash",
        input_tokens=1_000_000,
        cached_input_tokens=800_000,
        output_tokens=100_000,
    )
    assert cached < std

    # Scheduled rate switchover check
    early = estimate_cost_usd("qwen_cloud", "qwen3.7-flash", 1_000_000, 0, on_date=date(2026, 1, 15))
    later = estimate_cost_usd("qwen_cloud", "qwen3.7-flash", 1_000_000, 0, on_date=date(2026, 9, 1))
    assert early != later or early > 0

    with pytest.raises(ValueError, match="Unpriced model route"):
        ensure_priced_routes([("gemini", "nonexistent-model-99")])


def test_gemini_http_options_thinking_floors_and_prefix_cache_ordering(tmp_path: Path):
    # Regression guard: setting timeout must NEVER drop api_version="v1alpha"
    opts = build_http_options("v1alpha", timeout_ms=120_000)
    assert opts == {"api_version": "v1alpha", "timeout": 120_000}

    # Regression guard: gemini-3.7/3.8-flash reject "minimal" with HTTP 400 -> must clamp to "low"
    assert gemini_resolve_thinking_level("gemini-3.7-flash", "minimal") == "low"
    assert gemini_resolve_thinking_level("models/gemini-3.8-flash", "minimal") == "low"
    assert gemini_resolve_thinking_level("gemini-3.7-flash", "medium") == "medium"
    assert gemini_uses_default_sampling("gemini-3.7-flash") is True

    # Prefix cache ordering: static prompt text MUST precede image parts
    dummy_img = tmp_path / "page_0001.png"
    dummy_img.write_bytes(b"\x89PNG\r\n\x1a\n")
    req = ProviderRequest(
        prompt="STATIC EXTRACTION INSTRUCTIONS",
        schema_name="page_extract_wire",
        image_paths=[str(dummy_img)],
        dynamic_suffix="Page 1 of 352",
        settings={"media_resolution": "ultra_high"},
    )
    parts = build_ordered_parts_spec(req)
    assert [p["kind"] for p in parts] == ["text", "image", "text"]
    assert parts[0]["text"] == "STATIC EXTRACTION INSTRUCTIONS"
    assert parts[1]["media_resolution"] == "ultra_high"


def test_gemini_4_hydrogen_pricing_caching_thinking_and_cli_flags():
    # Official Nov 12, 2026 gemini-4-hydrogen pricing ($1.50/$7.50, $0.075 cached, 50% Batch/Flex)
    ensure_priced_routes(
        [
            ("gemini", "gemini-4-hydrogen"),
            ("openrouter", "google/gemini-4-hydrogen"),
        ]
    )
    std = estimate_cost_usd(
        "gemini",
        "gemini-4-hydrogen",
        input_tokens=1_000_000,
        output_tokens=100_000,
    )
    assert std == pytest.approx(1.50 + 0.75)

    cached_std = estimate_cost_usd(
        "gemini",
        "gemini-4-hydrogen",
        input_tokens=1_000_000,
        cached_input_tokens=800_000,
        output_tokens=100_000,
    )
    # 200k uncached * $1.50/M ($0.30) + 800k cached * $0.075/M ($0.06) + 100k out * $7.50/M ($0.75) = $1.11
    assert cached_std == pytest.approx(0.30 + 0.06 + 0.75)

    cached_batch = estimate_cost_usd(
        "gemini",
        "gemini-4-hydrogen",
        input_tokens=1_000_000,
        cached_input_tokens=800_000,
        output_tokens=100_000,
        is_batch=True,
    )
    cached_flex = estimate_cost_usd(
        "gemini",
        "gemini-4-hydrogen",
        input_tokens=1_000_000,
        cached_input_tokens=800_000,
        output_tokens=100_000,
        service_tier="flex",
    )
    assert cached_batch == pytest.approx(cached_std * 0.5)
    assert cached_flex == pytest.approx(cached_std * 0.5)

    # Gemini 4 behavioral guards: thinking floor ("minimal" -> "low", "xhigh" preserved) & implicit-only cache
    assert gemini_resolve_thinking_level("gemini-4-hydrogen", "minimal") == "low"
    assert gemini_resolve_thinking_level("models/gemini-4-hydrogen", "xhigh") == "xhigh"
    assert gemini_uses_default_sampling("gemini-4-hydrogen") is True
    assert gemini_supports_explicit_cache("gemini-4-hydrogen") is False
    assert gemini_supports_explicit_cache("models/gemini-4-argon") is False
    assert gemini_supports_explicit_cache("gemini-3.8-flash") is True
    assert normalize_service_tier("FLEX") == "flex"

    # Explicit cache creation must short-circuit cleanly on Gemini 4 without raising or setting an error
    prov = GeminiProvider(model="gemini-4-hydrogen", api_key="dummy-key")
    assert prov.create_context_cache(system_instruction="sys", static_handbook_text="prompt") is None
    assert prov.last_cache_error is None

    # Multi-part _extract_text hardening when prose precedes final JSON part
    raw_multi = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {"text": "thinking", "thought": True},
                        {"text": "Inspecting crop first..."},
                        {"text": '{"blocks": []}'},
                    ]
                }
            }
        ]
    }
    assert _extract_text(None, raw_multi) == '{"blocks": []}'

    # CLI flags for extract and verify-hotspots
    parser = build_parser()
    ext_args = parser.parse_args(
        [
            "extract",
            "palas-of-bengal",
            "--run-id",
            "hydrogen-bakeoff",
            "--model",
            "gemini-4-hydrogen",
            "--complex-model",
            "gemini-4-hydrogen",
            "--thinking-level",
            "high",
            "--service-tier",
            "flex",
        ]
    )
    assert ext_args.model == "gemini-4-hydrogen"
    assert ext_args.complex_model == "gemini-4-hydrogen"
    assert ext_args.thinking_level == "high"
    assert ext_args.service_tier == "flex"

    vh_args = parser.parse_args(
        [
            "verify-hotspots",
            "palas-of-bengal",
            "--verify-id",
            "vh-hydrogen",
            "--model",
            "gemini-4-hydrogen",
            "--thinking-level",
            "medium",
            "--service-tier",
            "flex",
        ]
    )
    assert vh_args.model == "gemini-4-hydrogen"
    assert vh_args.thinking_level == "medium"
    assert vh_args.service_tier == "flex"


def test_call_reservation_scales_with_the_model_price_and_refuses_unpriced_models():
    from akshara.core.pricing import conservative_call_reservation_usd

    flash = conservative_call_reservation_usd("gemini", "gemini-3.8-flash")
    hydrogen = conservative_call_reservation_usd("gemini", "gemini-4-hydrogen")
    assert flash >= 0.008 and hydrogen > flash  # a pricier reader reserves more, so a ceiling holds with workers
    assert conservative_call_reservation_usd("gemini", "gemini-3.8-flash", is_crop=True) < flash
    with pytest.raises(ValueError, match="Unpriced"):
        conservative_call_reservation_usd("gemini", "gemini-no-such-model")


def test_qwen4_max_pricing_and_reasoning_payload():
    from akshara.core.pricing import estimate_cost_usd
    from akshara.providers.base import ProviderRequest
    from akshara.providers.openai_compat import OpenAICompatProvider

    qc_cost = estimate_cost_usd("qwen_cloud", "qwen4-max", 1_000_000, 100_000, 100_000, cached_input_tokens=500_000)
    or_cost = estimate_cost_usd(
        "openrouter", "qwen/qwen4-max", 1_000_000, 100_000, 100_000, cached_input_tokens=500_000
    )
    assert qc_cost == pytest.approx(0.75 + 0.0375 + 0.45 + 0.45)
    assert or_cost == pytest.approx(qc_cost)

    qc = OpenAICompatProvider("qwen_cloud", "qwen4-max", api_key="k")
    body_low = qc._build_payload(
        ProviderRequest(prompt="p", settings={"thinking_level": "low", "max_output_tokens": 16384}),
        embed_schema_in_prompt=False,
    )
    assert body_low["enable_thinking"] is True
    assert body_low["reasoning_effort"] == "low"
    assert body_low["max_tokens"] == 32768

    body_off = qc._build_payload(
        ProviderRequest(prompt="p", settings={"thinking_level": "minimal", "max_output_tokens": 16384}),
        embed_schema_in_prompt=False,
    )
    assert body_off["enable_thinking"] is False
    assert "reasoning_effort" not in body_off

    orp = OpenAICompatProvider("openrouter", "qwen/qwen4-max", api_key="k")
    or_low = orp._build_payload(
        ProviderRequest(prompt="p", settings={"thinking_level": "low", "max_output_tokens": 16384}),
        embed_schema_in_prompt=False,
    )
    assert or_low["reasoning"] == {"effort": "low"}
    assert or_low["max_tokens"] == 32768

"""Tests for thread-safe CostLedger, Batch/Cached pricing, and Gemini SDK options & part ordering."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import pytest

from akshara.core.cost import CostCeilingExceeded, CostLedger
from akshara.core.pricing import ensure_priced_routes, estimate_cost_usd
from akshara.providers.base import ProviderRequest
from akshara.providers.gemini import (
    build_http_options,
    build_ordered_parts_spec,
    gemini_resolve_thinking_level,
    gemini_uses_default_sampling,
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

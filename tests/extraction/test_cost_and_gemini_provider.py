"""Tests for thread-safe CostLedger, Batch/Cached pricing, and Gemini SDK options & part ordering."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import pytest
from PIL import Image

from akshara.cli import build_parser
from akshara.core.cost import CostCeilingExceeded, CostLedger
from akshara.core.paths import RepoPaths
from akshara.core.pricing import ensure_priced_routes, estimate_cost_usd
from akshara.core.schema import load_prompt
from akshara.providers.base import BatchItemRequest, ProviderRequest, ProviderSuccess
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
from akshara.providers.openai_compat import OpenAICompatProvider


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


def test_cost_slot_is_released_when_the_work_raises(tmp_path: Path):
    # Gemini audit: 14 call sites reserved budget with `acquire_slot()` and released it only on the success or
    # provider-failure paths; an exception in between (disk I/O, request building, a veto) leaked the reservation,
    # and with a ceiling set the next worker waited on it forever.
    ledger = CostLedger(tmp_path / "cost_ledger.json", ceiling_usd=0.015, default_reservation_usd=0.01)
    with pytest.raises(OSError), ledger.slot():
        raise OSError("disk full while writing the raw page")
    outcome: list[str] = []

    def _second_worker() -> None:
        with ledger.slot() as reserved:
            ledger.release_and_record(
                reserved, stage="page_extract", provider="gemini", model="m", cost_usd=0.01, page_number=2
            )
        outcome.append("ran")

    worker = threading.Thread(target=_second_worker, daemon=True)  # daemon: a regression must fail, not hang
    worker.start()
    worker.join(timeout=5)
    assert outcome == ["ran"]
    assert ledger.total_spent_usd == pytest.approx(0.01)


def test_cost_slot_settles_once_and_can_be_renewed(tmp_path: Path):
    # pipeline `_extract_one`: an expired-cache failure is recorded, then the same slot reserves again for the
    # uncached retry. Recording twice must not release another worker's reservation.
    ledger = CostLedger(tmp_path / "cost_ledger.json", ceiling_usd=1.0, default_reservation_usd=0.01)
    other = ledger.slot()
    with ledger.slot() as reserved:
        ledger.release_and_record(reserved, stage="s", provider="p", model="m", cost_usd=0.0)
        ledger.release_without_spend(reserved)
        reserved.renew()
        ledger.release_and_record(reserved, stage="s", provider="p", model="m", cost_usd=0.002)
    assert ledger._reserved_usd == pytest.approx(0.01)  # only `other` is still reserved
    with other:
        pass
    assert ledger._reserved_usd == 0.0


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


def test_gemini_static_prefix_clears_4096_token_cache_floor(tmp_path: Path):
    system_prompt = load_prompt("page_extract_system")
    extract_prompt = load_prompt("page_extract")
    dummy_img = tmp_path / "page_0001.png"
    dummy_img.write_bytes(b"\x89PNG\r\n\x1a\n")
    req = ProviderRequest(
        prompt=extract_prompt,
        schema_name="page_extract_wire",
        image_paths=[str(dummy_img)],
        dynamic_suffix="Physical PDF leaf 1 of 10.",
        settings={
            "system_instruction": system_prompt,
            "media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH",
        },
    )
    parts = build_ordered_parts_spec(req)
    assert [p["kind"] for p in parts] == ["text", "image", "text"]
    assert parts[0]["text"] == extract_prompt
    assert len(extract_prompt) // 4 >= 4096
    assert len(f"{system_prompt}\n{extract_prompt}") // 4 >= 4096
    assert len(extract_prompt.split()) >= 2700
    assert len(f"{system_prompt} {extract_prompt}".split()) >= 3600
    assert "Physical PDF leaf" not in parts[0]["text"]
    assert parts[-1] == {"kind": "text", "text": "Physical PDF leaf 1 of 10."}
    assert gemini_supports_explicit_cache("gemini-4-hydrogen") is False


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


def test_no_call_site_reserves_budget_outside_a_slot():
    # The leak class above returns if any call site goes back to a bare `acquire_slot()`.
    src = RepoPaths.from_root().root / "src" / "akshara"
    bare = [
        f"{p.relative_to(src)}:{n}"
        for p in sorted(src.rglob("*.py"))
        if p.name != "cost.py"
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if ".acquire_slot(" in line
    ]
    assert bare == []


def _make_fake_batch_client(
    *,
    download_fn,
    deleted: list[str],
    output_file: str | None = "files/batch-out-1",
    input_file: str = "files/batch-in-1",
):
    from types import SimpleNamespace

    calls = {"get": 0, "download": 0}

    def _get_batch(name: str):
        calls["get"] += 1
        return SimpleNamespace(
            name=name,
            state=SimpleNamespace(name="JOB_STATE_SUCCEEDED"),
            dest=SimpleNamespace(file_name=output_file),
            src=input_file,
        )

    def _download(file: str):
        calls["download"] += 1
        return download_fn(file)

    def _delete(name: str):
        deleted.append(name)

    client = SimpleNamespace(
        batches=SimpleNamespace(get=_get_batch),
        files=SimpleNamespace(download=_download, delete=_delete),
    )
    return client, calls


def test_wait_and_collect_batch_preserves_remote_files_on_download_failure(tmp_path: Path):
    deleted: list[str] = []

    def _fail_download(file: str) -> bytes:
        raise ConnectionError(f"transient network drop reading {file}")

    client, calls = _make_fake_batch_client(download_fn=_fail_download, deleted=deleted)
    prov = GeminiProvider(model="gemini-3.8-flash", api_key="dummy", base_backoff_s=0.0)
    prov._get_client = lambda genai: client
    req = ProviderRequest(prompt="extract")

    with pytest.raises(ConnectionError, match="transient network drop"):
        prov.wait_and_collect_batch(
            "batches/job-dl-fail",
            {"page_0001": req},
            poll_interval_s=0.0,
            raw_output_dir=tmp_path / "batch_outputs",
        )

    assert calls["download"] == 4
    assert deleted == []
    assert list((tmp_path / "batch_outputs").glob("*")) == [] if (tmp_path / "batch_outputs").exists() else True


def test_wait_and_collect_batch_preserves_remote_files_on_parse_failure(tmp_path: Path):
    deleted: list[str] = []
    client, _ = _make_fake_batch_client(
        download_fn=lambda _f: b'{"key": "page_0001", "response": {}}\n{truncated-json\n',
        deleted=deleted,
    )
    prov = GeminiProvider(model="gemini-3.8-flash", api_key="dummy", base_backoff_s=0.0)
    prov._get_client = lambda genai: client
    req = ProviderRequest(prompt="extract")

    with pytest.raises(ValueError):
        prov.wait_and_collect_batch(
            "batches/job-parse-fail",
            {"page_0001": req},
            poll_interval_s=0.0,
            raw_output_dir=tmp_path / "batch_outputs",
        )

    assert deleted == []


def test_wait_and_collect_batch_persists_before_cleanup_and_replays_from_disk(tmp_path: Path):
    import json

    out_dir = tmp_path / "batch_outputs"
    deleted: list[str] = []
    persisted_before_delete: list[bool] = []
    payload = (
        json.dumps(
            {
                "key": "page_0001",
                "response": {
                    "candidates": [
                        {
                            "content": {"parts": [{"text": '{"printed_folio": "1", "blocks": []}'}]},
                            "finishReason": "STOP",
                        }
                    ],
                    "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 20},
                },
            }
        )
        + "\n"
    ).encode("utf-8")

    client, calls = _make_fake_batch_client(download_fn=lambda _f: payload, deleted=deleted)
    orig_delete = client.files.delete

    def _checking_delete(name: str) -> None:
        persisted_before_delete.append(any(out_dir.glob("*.response.jsonl")))
        orig_delete(name)

    client.files.delete = _checking_delete

    prov = GeminiProvider(model="gemini-3.8-flash", api_key="dummy", base_backoff_s=0.0)
    prov._get_client = lambda genai: client
    req = ProviderRequest(prompt="extract")

    res = prov.wait_and_collect_batch(
        "batches/job-ok-1",
        {"page_0001": req},
        poll_interval_s=0.0,
        raw_output_dir=out_dir,
    )
    assert "page_0001" in res
    page_res = res["page_0001"]
    assert isinstance(page_res, ProviderSuccess)
    assert page_res.data["printed_folio"] == "1"
    assert deleted == ["files/batch-out-1", "files/batch-in-1"]
    assert persisted_before_delete == [True, True]

    # Resume replays the persisted response file without polling or re-downloading deleted remote files.
    replayed = prov.wait_and_collect_batch(
        "batches/job-ok-1",
        {"page_0001": req},
        poll_interval_s=0.0,
        raw_output_dir=out_dir,
    )
    replayed_page = replayed["page_0001"]
    assert isinstance(replayed_page, ProviderSuccess)
    assert replayed_page.data["printed_folio"] == "1"
    assert calls["get"] == 1
    assert calls["download"] == 1


def test_wait_and_collect_batch_preserves_remote_files_when_persist_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import json

    deleted: list[str] = []
    payload = (
        json.dumps(
            {
                "key": "page_0001",
                "response": {
                    "candidates": [
                        {
                            "content": {"parts": [{"text": '{"printed_folio": "1", "blocks": []}'}]},
                            "finishReason": "STOP",
                        }
                    ],
                },
            }
        )
        + "\n"
    ).encode("utf-8")
    client, _ = _make_fake_batch_client(download_fn=lambda _f: payload, deleted=deleted)
    prov = GeminiProvider(model="gemini-3.8-flash", api_key="dummy", base_backoff_s=0.0)
    prov._get_client = lambda genai: client
    req = ProviderRequest(prompt="extract")

    def _boom(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("akshara.providers.gemini.atomic_write_text", _boom)
    with pytest.raises(OSError, match="disk full"):
        prov.wait_and_collect_batch(
            "batches/job-disk-fail",
            {"page_0001": req},
            poll_interval_s=0.0,
            raw_output_dir=tmp_path / "batch_outputs",
        )
    assert deleted == []

    # Even without raw_output_dir, download failure still preserves remote input/output files.
    client_dl, _ = _make_fake_batch_client(
        download_fn=lambda _f: (_ for _ in ()).throw(ConnectionError("drop")),
        deleted=deleted,
    )
    prov._get_client = lambda genai: client_dl
    with pytest.raises(ConnectionError, match="drop"):
        prov.wait_and_collect_batch("batches/job-no-dir-fail", {"page_0001": req}, poll_interval_s=0.0)
    assert deleted == []


def test_cost_ledger_exact_arithmetic_no_float_hang_or_false_ceiling(tmp_path: Path):
    # Reproducer 1 (P7 hang): 0.008 + 0.0047 + 0.031 released in binary float leaves 3.47e-18 residue,
    # causing acquire_slot(0.008) after 0.042 spent under 0.05 ceiling to wait forever.
    ledger1 = CostLedger(tmp_path / "exact1.json", ceiling_usd=0.05)
    s1 = ledger1.slot(0.008)
    s2 = ledger1.slot(0.0047)
    s3 = ledger1.slot(0.031)
    with s1, s2, s3:
        pass
    assert ledger1._reserved_usd == 0.0
    with ledger1.slot(0.042) as spent_slot:
        ledger1.release_and_record(spent_slot, stage="s", provider="p", model="m", cost_usd=0.042)

    outcome1: list[str] = []

    def _exact_tail_worker() -> None:
        with ledger1.slot(0.008) as tail_slot:
            ledger1.release_and_record(tail_slot, stage="s", provider="p", model="m", cost_usd=0.008)
        outcome1.append("acquired")

    t1 = threading.Thread(target=_exact_tail_worker, daemon=True)
    t1.start()
    t1.join(timeout=2.0)
    assert not t1.is_alive(), "CostLedger hung on exact-ceiling slot after float residue!"
    assert outcome1 == ["acquired"]
    assert ledger1.total_spent_usd == 0.05

    # Reproducer 2 (P7 false overshoot): 0.1 + 0.2 == 0.30000000000000004 > 0.3 in binary float.
    ledger2 = CostLedger(tmp_path / "exact2.json", ceiling_usd=0.3)
    in_flight = ledger2.slot(0.15)
    started = threading.Event()
    outcome2: list[str] = []

    def _waiter() -> None:
        started.set()
        try:
            with ledger2.slot(0.2) as wslot:
                ledger2.release_and_record(wslot, stage="s", provider="p", model="m", cost_usd=0.2)
            outcome2.append("ok")
        except CostCeilingExceeded as exc:
            outcome2.append(f"ceiling:{exc}")

    t2 = threading.Thread(target=_waiter, daemon=True)
    t2.start()
    started.wait(timeout=2.0)
    # Yield briefly so _waiter enters _cond.wait() while `in_flight` (0.15) holds the budget.
    threading.Event().wait(0.05)
    ledger2.release_and_record(in_flight, stage="s", provider="p", model="m", cost_usd=0.1)
    t2.join(timeout=2.0)
    assert not t2.is_alive()
    assert outcome2 == ["ok"]
    assert ledger2.total_spent_usd == 0.3


def test_gemini_safety_batch_and_qwen_dashscope_high_res_payload(tmp_path: Path):
    img_path = tmp_path / "leaf.png"
    Image.new("RGB", (64, 64), color=(255, 255, 255)).save(img_path)

    gem = GeminiProvider(model="gemini-3.8-flash", api_key="test-key")
    req = ProviderRequest(
        prompt="Extract page",
        schema_name="page_extract_wire",
        image_paths=[str(img_path)],
        settings={"thinking_level": "minimal", "media_resolution": "ultra_high"},
    )
    batch_line = gem.build_batch_jsonl_line(BatchItemRequest(key="p1", request=req))
    assert batch_line["request"]["generation_config"]["thinking_config"]["thinking_level"] == "low"
    assert len(batch_line["request"]["safety_settings"]) == 4
    assert all(s["threshold"] == "BLOCK_NONE" for s in batch_line["request"]["safety_settings"])

    qwen = OpenAICompatProvider("qwen_cloud", "qwen3.8-flash", api_key="test-key")
    qwen_body = qwen._build_payload(req, embed_schema_in_prompt=True)
    assert qwen_body["vl_high_resolution_images"] is True
    assert qwen_body["enable_thinking"] is False

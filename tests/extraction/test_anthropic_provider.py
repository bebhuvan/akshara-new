"""Claude page reader (D26): request shape, image tiling, schema handling, stop reasons and cost. No network."""

from __future__ import annotations

import base64
import io
import itertools
import json
from typing import Any

import pytest
from PIL import Image

from akshara.core.pricing import ensure_priced_routes, estimate_cost_usd
from akshara.core.schema import load_schema
from akshara.providers import (
    AnthropicProvider,
    ProviderError,
    ProviderErrorKind,
    ProviderRequest,
    ProviderSuccess,
    build_provider,
)
from akshara.providers.anthropic import (
    API_VERSION,
    MAX_VISUAL_TOKENS,
    TILE_OVERLAP_PX,
    claude_fit_size,
    claude_output_schema,
    fits_claude,
    plan_tiles,
    visual_tokens,
)

GOOD_PAGE: dict[str, Any] = {
    "printed_folio": "12",
    "page_orientation": "upright",
    "warning_codes": [],
    "blocks": [{"type": "body", "bbox": [80, 100, 920, 400], "text": "The Rájput <i>zamíndárs</i> shew it."}],
}


class FakeResponse:
    def __init__(self, status: int, body: dict[str, Any] | str, headers: dict[str, str] | None = None) -> None:
        self.status_code = status
        self._body = body
        self.headers = headers or {}
        self.text = body if isinstance(body, str) else json.dumps(body)

    def json(self) -> dict[str, Any]:
        if isinstance(self._body, str):
            return json.loads(self._body)
        return self._body


class FakeSession:
    def __init__(self, *responses: FakeResponse) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def post(self, url: str, *, headers: dict[str, str], json: dict[str, Any], timeout: float) -> FakeResponse:
        self.calls.append({"method": "POST", "url": url, "headers": headers, "json": json, "timeout": timeout})
        return self.responses.pop(0)

    def get(self, url: str, *, headers: dict[str, str], timeout: float) -> FakeResponse:
        self.calls.append({"method": "GET", "url": url, "headers": headers, "timeout": timeout})
        return self.responses.pop(0)


def _message(stop: str = "end_turn", text: str | None = None, usage: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": text or json.dumps(GOOD_PAGE)}],
        "stop_reason": stop,
        "stop_details": {"type": "refusal", "category": "cyber"} if stop == "refusal" else None,
        "usage": usage
        or {
            "input_tokens": 14000,
            "cache_read_input_tokens": 6000,
            "cache_creation_input_tokens": 0,
            "output_tokens": 3000,
            "output_tokens_details": {"thinking_tokens": 1000},
        },
    }


def _page_png(tmp_path, size: tuple[int, int]) -> str:
    path = tmp_path / f"page_{size[0]}x{size[1]}.png"
    img = Image.new("L", size, 255)
    for y in range(0, size[1], 37):
        img.paste(0, (40, y, size[0] - 40, y + 3))
    img.save(path)
    return str(path)


def _request(image: str, **settings: Any) -> ProviderRequest:
    base = {
        "system_instruction": "You are a diplomatic transcriber.",
        "thinking_level": "low",
        "max_output_tokens": 16384,
    }
    base.update(settings)
    return ProviderRequest(
        prompt="Transcribe this page exactly as printed.",
        schema_name="page_extract_wire",
        image_paths=[image],
        dynamic_suffix="Physical PDF leaf 3 of 54.",
        settings=base,
    )


def _provider(session: FakeSession, model: str = "claude-opus-5-5") -> AnthropicProvider:
    return AnthropicProvider(model=model, api_key="sk-test-not-real", session=session, base_backoff_s=0.0)


# --- image geometry -------------------------------------------------------------------------------------


def test_fit_size_matches_the_documented_high_resolution_table():
    assert claude_fit_size(1920, 1080) == (1920, 1080)
    assert claude_fit_size(2000, 1500) == (2000, 1500)
    assert claude_fit_size(3840, 2160) == (2576, 1449)
    w, h = claude_fit_size(2384, 4120)
    assert fits_claude(w, h) and h > w


@pytest.mark.parametrize("size", [(2384, 4120), (2084, 3600), (3903, 3149), (4000, 2500), (2560, 2560)])
def test_tiles_fit_cover_the_page_and_overlap(size):
    width, height = size
    tiles = plan_tiles(width, height)
    assert len(tiles) > 1
    for t in tiles:
        assert fits_claude(t.x1 - t.x0, t.y1 - t.y0)
        assert 0 <= t.x0 < t.x1 <= width and 0 <= t.y0 < t.y1 <= height
    xs = sorted({(t.x0, t.x1) for t in tiles})
    ys = sorted({(t.y0, t.y1) for t in tiles})
    for spans, total in ((xs, width), (ys, height)):
        assert spans[0][0] == 0 and spans[-1][1] == total
        for (_, prev_end), (next_start, _) in itertools.pairwise(spans):
            assert prev_end - next_start >= TILE_OVERLAP_PX


def test_a_page_that_fits_is_sent_once_at_native_size():
    assert len(plan_tiles(1500, 2400)) == 1
    assert visual_tokens(1500, 2400) <= MAX_VISUAL_TOKENS < visual_tokens(1800, 2400)
    assert len(plan_tiles(1800, 2400)) == 2


# --- schema -----------------------------------------------------------------------------------------------


def test_output_schema_drops_only_what_structured_outputs_cannot_enforce():
    unsupported = {"minimum", "maximum", "maxItems", "minLength", "maxLength", "$schema"}

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            assert not unsupported & set(node), node
            assert node.get("minItems", 0) in (0, 1)
            if node.get("type") == "object":
                assert node.get("additionalProperties") is False
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    schema = claude_output_schema(load_schema("page_extract_wire"))
    walk(schema)
    bbox = schema["properties"]["blocks"]["items"]["properties"]["bbox"]
    assert "minItems: 4" in bbox["description"] and "maximum: 1000" in bbox["items"]["description"]


def test_nullable_enum_becomes_any_of_because_the_api_rejects_type_lists_with_enum():
    # Live 400 on 2026-11-14: "Enum value 'header' does not match declared type ['string', 'null']".
    schema = claude_output_schema(load_schema("page_extract_wire"))

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            assert not isinstance(node.get("type"), list), node
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(schema)
    role = schema["properties"]["blocks"]["items"]["properties"]["table_role"]
    assert role["anyOf"] == [
        {"type": "string", "enum": ["header", "subheader", "data", "subtotal", "total"]},
        {"type": "null"},
    ]
    assert role["description"] == "Role of a table_row block."


# --- request shape ----------------------------------------------------------------------------------------


def test_payload_puts_cached_prompt_before_full_resolution_strips(tmp_path):
    session = FakeSession(FakeResponse(200, _message()))
    result = _provider(session, "claude-opus-5-5:tiles").generate(_request(_page_png(tmp_path, (2384, 4120))))
    assert isinstance(result, ProviderSuccess)
    call = session.calls[0]
    assert call["headers"]["anthropic-version"] == API_VERSION
    assert call["headers"]["x-api-key"] == "sk-test-not-real"
    body = call["json"]
    assert body["model"] == "claude-opus-5-5"
    assert body["system"] == [{"type": "text", "text": "You are a diplomatic transcriber."}]
    assert body["output_config"]["effort"] == "low"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["max_tokens"] == 16384 + 8192
    for forbidden in ("temperature", "top_p", "top_k", "thinking", "fallbacks"):
        assert forbidden not in body
    content = body["messages"][0]["content"]
    assert content[0] == {
        "type": "text",
        "text": "Transcribe this page exactly as printed.",
        "cache_control": {"type": "ephemeral"},
    }
    assert content[-1] == {"type": "text", "text": "Physical PDF leaf 3 of 54."}
    images = [b for b in content if b["type"] == "image"]
    assert len(images) == 1 + 3  # overview + three native strips
    sizes = []
    for block in images:
        assert block["source"]["media_type"] == "image/webp"
        with Image.open(io.BytesIO(base64.b64decode(block["source"]["data"]))) as img:
            sizes.append(img.size)
    assert all(fits_claude(*s) for s in sizes)
    assert all(s[0] == 2384 for s in sizes[1:])  # strips keep every source pixel of the width
    assert result.provenance["images"][0]["downscaled"] is False


def test_strips_are_pixel_identical_to_the_source(tmp_path):
    path = _page_png(tmp_path, (2384, 4120))
    session = FakeSession(FakeResponse(200, _message()))
    _provider(session, "claude-opus-5-5:tiles").generate(_request(path))
    content = session.calls[0]["json"]["messages"][0]["content"]
    first_strip = [b for b in content if b["type"] == "image"][1]
    with Image.open(path) as src, Image.open(io.BytesIO(base64.b64decode(first_strip["source"]["data"]))) as got:
        assert got.convert("L").tobytes() == src.convert("L").crop((0, 0, *got.size)).tobytes()


def test_default_sends_one_downscaled_image_and_says_so(tmp_path):
    # D27: strips made Opus omit more text on the exam, so one reduced image is the default.
    session = FakeSession(FakeResponse(200, _message()))
    result = _provider(session).generate(_request(_page_png(tmp_path, (2384, 4120))))
    assert isinstance(result, ProviderSuccess)
    body = session.calls[0]["json"]
    assert body["model"] == "claude-opus-5-5"
    assert len([b for b in body["messages"][0]["content"] if b["type"] == "image"]) == 1
    assert result.provenance["image_mode"] == "page"
    assert result.provenance["images"][0]["downscaled"] is True


def test_small_page_is_one_native_image(tmp_path):
    session = FakeSession(FakeResponse(200, _message()))
    result = _provider(session).generate(_request(_page_png(tmp_path, (1500, 2400))))
    assert isinstance(result, ProviderSuccess)
    content = session.calls[0]["json"]["messages"][0]["content"]
    assert [b["type"] for b in content] == ["text", "image", "text"]
    assert result.provenance["images"][0]["sent"] == [[1500, 2400]]


@pytest.mark.parametrize(("level", "effort", "headroom"), [("minimal", "low", 8192), ("high", "high", 24576)])
def test_thinking_level_maps_to_effort_with_room_for_thinking(tmp_path, level, effort, headroom):
    session = FakeSession(FakeResponse(200, _message()))
    _provider(session).generate(
        _request(_page_png(tmp_path, (800, 1200)), thinking_level=level, max_output_tokens=32768)
    )
    body = session.calls[0]["json"]
    assert body["output_config"]["effort"] == effort
    assert body["max_tokens"] == 32768 + headroom


def test_unknown_settings_fail_loudly(tmp_path):
    with pytest.raises(ValueError):
        AnthropicProvider(model="claude-opus-5-5:zoom", api_key="x")
    result = _provider(FakeSession()).generate(_request(_page_png(tmp_path, (800, 1200)), thinking_level="extreme"))
    assert isinstance(result, ProviderError)
    assert result.kind == ProviderErrorKind.UNKNOWN


# --- responses --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("stop", "kind"),
    [
        ("max_tokens", ProviderErrorKind.MAX_TOKENS),
        ("model_context_window_exceeded", ProviderErrorKind.MAX_TOKENS),
        ("refusal", ProviderErrorKind.SAFETY),
        ("pause_turn", ProviderErrorKind.UNKNOWN),
    ],
)
def test_stop_reasons_map_to_error_kinds(tmp_path, stop, kind):
    session = FakeSession(FakeResponse(200, _message(stop=stop, text='{"blocks": [')))
    result = _provider(session).generate(_request(_page_png(tmp_path, (800, 1200))))
    assert isinstance(result, ProviderError)
    assert result.provenance is not None
    assert result.kind == kind
    assert result.provenance["finish_reason"] == stop
    if stop == "refusal":
        assert "cyber" in result.message


def test_box_edges_past_the_page_are_pulled_onto_it_and_counted(tmp_path):
    page = json.loads(json.dumps(GOOD_PAGE))
    page["blocks"][0]["bbox"] = [-4, 100, 1020, 400]
    session = FakeSession(FakeResponse(200, _message(text=json.dumps(page))))
    result = _provider(session).generate(_request(_page_png(tmp_path, (800, 1200))))
    assert isinstance(result, ProviderSuccess)
    assert result.data["blocks"][0]["bbox"] == [0, 100, 1000, 400]
    assert result.data["blocks"][0]["text"] == GOOD_PAGE["blocks"][0]["text"]
    assert result.provenance["bbox_values_clamped"] == 2


def test_other_bounds_the_api_cannot_enforce_are_checked_locally(tmp_path):
    bad = json.loads(json.dumps(GOOD_PAGE))
    bad["blocks"][0]["heading_level"] = 9
    session = FakeSession(FakeResponse(200, _message(text=json.dumps(bad))))
    result = _provider(session).generate(_request(_page_png(tmp_path, (800, 1200))))
    assert isinstance(result, ProviderError)
    assert result.kind == ProviderErrorKind.SCHEMA_INVALID


def test_non_json_text_is_schema_invalid(tmp_path):
    session = FakeSession(FakeResponse(200, _message(text="Here is the page:")))
    result = _provider(session).generate(_request(_page_png(tmp_path, (800, 1200))))
    assert isinstance(result, ProviderError)
    assert result.kind == ProviderErrorKind.SCHEMA_INVALID


def test_success_keeps_text_exactly_as_returned(tmp_path):
    session = FakeSession(FakeResponse(200, _message()))
    result = _provider(session).generate(_request(_page_png(tmp_path, (800, 1200))))
    assert isinstance(result, ProviderSuccess)
    assert result.data == GOOD_PAGE


# --- cost -------------------------------------------------------------------------------------------------


def test_cost_counts_cache_reads_writes_thinking_and_answer(tmp_path):
    usage = {
        "input_tokens": 14000,
        "cache_read_input_tokens": 6000,
        "cache_creation_input_tokens": 500,
        "output_tokens": 3000,
        "output_tokens_details": {"thinking_tokens": 1000},
    }
    session = FakeSession(FakeResponse(200, _message(usage=usage)))
    result = _provider(session).generate(_request(_page_png(tmp_path, (800, 1200))))
    assert isinstance(result, ProviderSuccess)
    prov = result.provenance
    assert prov["input_tokens"] == 20500
    assert prov["cached_input_tokens"] == 6000
    assert prov["output_tokens"] == 2000 and prov["thoughts_tokens"] == 1000
    # Opus 5.5: $4 input, $0.20 cache read, $5 cache write, $20 output (thinking billed as output).
    expected = (14000 * 4.0 + 6000 * 0.20 + 500 * 5.0 + 3000 * 20.0) / 1_000_000
    assert prov["cost_estimate_usd"] == pytest.approx(expected)


def test_variant_suffix_prices_as_the_base_model():
    ensure_priced_routes(
        [
            ("anthropic", "claude-opus-5-5"),
            ("anthropic", "claude-opus-5-5:tiles"),
            ("anthropic", "claude-sonnet-5-5"),
            ("anthropic", "claude-haiku-5-5"),
        ]
    )
    assert estimate_cost_usd("anthropic", "claude-haiku-5-5:tiles", 1_000_000, 1_000_000) == pytest.approx(0.60)


def test_cache_write_rate_falls_back_to_input_rate_for_models_without_one():
    with_write = estimate_cost_usd("gemini", "gemini-3.8-flash", 1000, 0, cache_write_input_tokens=1000)
    assert with_write == estimate_cost_usd("gemini", "gemini-3.8-flash", 1000, 0)


# --- transport --------------------------------------------------------------------------------------------


def test_missing_key_never_calls_the_api(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    session = FakeSession()
    provider = AnthropicProvider(model="claude-opus-5-5", api_key="", session=session)
    result = provider.generate(_request(_page_png(tmp_path, (800, 1200))))
    assert isinstance(result, ProviderError) and result.kind == ProviderErrorKind.AUTH
    assert session.calls == []


def test_auth_error_is_not_retried_and_key_is_redacted(tmp_path):
    session = FakeSession(FakeResponse(401, {"error": {"message": "invalid x-api-key sk-test-not-real"}}))
    result = _provider(session).generate(_request(_page_png(tmp_path, (800, 1200))))
    assert isinstance(result, ProviderError)
    assert result.kind == ProviderErrorKind.AUTH
    assert "sk-test-not-real" not in result.message
    assert len(session.calls) == 1


def test_overloaded_is_retried_then_succeeds(tmp_path):
    session = FakeSession(
        FakeResponse(529, {"error": {"message": "Overloaded"}}, {"retry-after": "0"}),
        FakeResponse(200, _message()),
    )
    assert isinstance(_provider(session).generate(_request(_page_png(tmp_path, (800, 1200)))), ProviderSuccess)
    assert len(session.calls) == 2


def test_bad_request_is_returned_without_retry(tmp_path):
    session = FakeSession(FakeResponse(400, {"error": {"message": "output_config.format: bad schema"}}))
    result = _provider(session).generate(_request(_page_png(tmp_path, (800, 1200))))
    assert isinstance(result, ProviderError)
    assert result.kind == ProviderErrorKind.UNKNOWN and "bad schema" in result.message
    assert len(session.calls) == 1


def test_registry_builds_the_claude_reader():
    provider = build_provider("anthropic", "claude-sonnet-5-5")
    assert isinstance(provider, AnthropicProvider)
    assert provider.pricing_family == "anthropic" and provider.image_mode == "page"


def test_pipeline_reads_a_page_with_the_claude_reader(tmp_path):
    import shutil

    import pymupdf as fitz

    from akshara.core.config import BookConfig
    from akshara.core.paths import RepoPaths
    from akshara.extraction.pipeline import run_extraction_pipeline

    src_root = RepoPaths.from_root().root
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(src_root / sub, tmp_path / sub)
    repo = RepoPaths.from_root(tmp_path)
    line = "The Rajput zamindars shew it plainly in the revenue returns of the district."
    pdf_path = tmp_path / "one_page.pdf"
    doc = fitz.open()
    doc.new_page(width=595, height=842).insert_text((72, 120), line)
    doc.save(pdf_path)
    doc.close()
    cfg = BookConfig(
        book_id="claude-probe",
        title="Claude Probe",
        authors=["Test"],
        publication_year=1900,
        collection="general-heritage",
        source_pdf=str(pdf_path),
        extraction_overrides={
            "primary_provider": "anthropic",
            "primary_model": "claude-sonnet-5-5",
            "allow_fallback_models": False,
            "dual_witness_on_tables": False,
            "blind_totals_strip_on_tables": False,
            "enable_continuation_arbiter": False,
            "enable_context_cache": False,
        },
    )
    cfg.save(paths=repo)
    page = {
        "printed_folio": None,
        "page_orientation": "upright",
        "warning_codes": [],
        "blocks": [{"type": "body", "bbox": [120, 130, 880, 160], "text": line}],
    }
    session = FakeSession(FakeResponse(200, _message(text=json.dumps(page))))
    reader = AnthropicProvider(model="claude-sonnet-5-5", api_key="sk-test-not-real", session=session)
    run_dir = repo.run_dir("claude-probe", "probe-1", kind="experiment")
    envelope = run_extraction_pipeline(
        cfg, pdf_path, run_dir, max_workers=1, cost_ceiling_usd=0.50, primary_provider_override=reader, paths=repo
    )
    assert [p["status"] for p in envelope["pages"]] == ["extracted"]
    assert len(session.calls) == 1
    stored = json.loads((run_dir / "evidence" / "raw_pages" / "page_0001.json").read_text(encoding="utf-8"))
    assert stored["provenance"]["provider"] == "anthropic"
    assert stored["provenance"]["cost_estimate_usd"] > 0


def test_anthropic_batch_submit_shards_and_resumes(tmp_path):
    from akshara.providers import BatchItemRequest
    from akshara.providers.anthropic import BATCH_API_URL

    img = _page_png(tmp_path, (800, 1200))
    items = [BatchItemRequest(key=f"page_{i:04d}", request=_request(img)) for i in range(1, 3)]

    no_key_provider = AnthropicProvider(model="claude-sonnet-5-5", api_key="", session=FakeSession())
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        no_key_provider.submit_batch_jobs(items, tmp_path / "batch_requests.jsonl")

    sess = FakeSession(
        FakeResponse(200, {"id": "msgbatch_shard_0", "processing_status": "in_progress"}),
        FakeResponse(200, {"id": "msgbatch_shard_1", "processing_status": "in_progress"}),
    )
    callbacks: list[list[dict[str, Any]]] = []
    provider = AnthropicProvider(model="claude-sonnet-5-5", api_key="sk-test-batch", session=sess)
    shards = provider.submit_batch_jobs(
        items,
        tmp_path / "batch_requests.jsonl",
        max_shard_bytes=100,
        on_shard_submitted=lambda cur: callbacks.append(cur),
    )

    assert len(shards) == 2
    assert [s["job_name"] for s in shards] == ["msgbatch_shard_0", "msgbatch_shard_1"]
    assert len(callbacks) == 2 and len(callbacks[0]) == 1 and len(callbacks[1]) == 2
    assert len(sess.calls) == 2
    for idx, call in enumerate(sess.calls):
        assert call["method"] == "POST"
        assert call["url"] == BATCH_API_URL
        assert call["headers"]["x-api-key"] == "sk-test-batch"
        assert call["headers"]["anthropic-version"] == API_VERSION
        reqs = call["json"]["requests"]
        assert len(reqs) == 1
        assert reqs[0]["custom_id"] == f"page_{idx + 1:04d}"
        assert reqs[0]["params"]["messages"][0]["content"][0]["cache_control"] == {"type": "ephemeral"}

    # Resuming with shard 0 already recorded must skip posting shard 0 and only post shard 1.
    resume_sess = FakeSession(FakeResponse(200, {"id": "msgbatch_shard_1_resumed", "processing_status": "in_progress"}))
    resumed_provider = AnthropicProvider(model="claude-sonnet-5-5", api_key="sk-test-batch", session=resume_sess)
    resumed = resumed_provider.submit_batch_jobs(
        items,
        tmp_path / "batch_requests.jsonl",
        max_shard_bytes=100,
        existing_shards=[shards[0]],
    )
    assert len(resume_sess.calls) == 1
    assert [s["job_name"] for s in resumed] == ["msgbatch_shard_0", "msgbatch_shard_1_resumed"]


def test_anthropic_batch_wait_and_collect_results_and_discount(tmp_path):
    from akshara.providers import ProviderError
    from akshara.providers.anthropic import BATCH_API_URL

    img = _page_png(tmp_path, (800, 1200))
    items_by_key = {f"page_{i:04d}": _request(img) for i in range(1, 5)}
    usage = {
        "input_tokens": 2000,
        "cache_read_input_tokens": 12000,
        "cache_creation_input_tokens": 1000,
        "output_tokens": 2500,
        "output_tokens_details": {"thinking_tokens": 500},
    }
    results_url = f"{BATCH_API_URL}/msgbatch_1/results"
    jsonl_body = "\n".join(
        [
            json.dumps(
                {
                    "custom_id": "page_0001",
                    "result": {"type": "succeeded", "message": _message(usage=usage)},
                }
            ),
            json.dumps(
                {
                    "custom_id": "page_0002",
                    "result": {
                        "type": "errored",
                        "error": {"type": "error", "error": {"type": "rate_limit_error", "message": "slow down"}},
                    },
                }
            ),
            json.dumps({"custom_id": "page_0003", "result": {"type": "expired"}}),
            json.dumps({"custom_id": "page_0004", "result": {"type": "canceled"}}),
        ]
    )
    sess = FakeSession(
        FakeResponse(200, {"id": "msgbatch_1", "processing_status": "in_progress"}),
        FakeResponse(200, {"id": "msgbatch_1", "processing_status": "ended", "results_url": results_url}),
        FakeResponse(200, jsonl_body),
    )
    provider = AnthropicProvider(model="claude-sonnet-5-5", api_key="sk-test-batch", session=sess)
    raw_out = tmp_path / "batch_outputs"
    results = provider.wait_and_collect_batches(
        ["msgbatch_1"], items_by_key, poll_interval_s=0.0, raw_output_dir=raw_out
    )

    assert len(sess.calls) == 3
    assert sess.calls[0]["url"] == f"{BATCH_API_URL}/msgbatch_1"
    assert sess.calls[2]["url"] == results_url
    assert (raw_out / "msgbatch_1.jsonl").read_text(encoding="utf-8") == jsonl_body

    ok = results["page_0001"]
    assert isinstance(ok, ProviderSuccess)
    assert ok.provenance["is_batch"] is True
    expected_cost = estimate_cost_usd(
        "anthropic",
        "claude-sonnet-5-5",
        15000,
        2000,
        500,
        cached_input_tokens=12000,
        cache_write_input_tokens=1000,
        is_batch=True,
    )
    live_cost = estimate_cost_usd(
        "anthropic",
        "claude-sonnet-5-5",
        15000,
        2000,
        500,
        cached_input_tokens=12000,
        cache_write_input_tokens=1000,
        is_batch=False,
    )
    assert ok.provenance["cost_estimate_usd"] == expected_cost
    assert ok.provenance["cost_estimate_usd"] == pytest.approx(live_cost * 0.5)

    assert isinstance(results["page_0002"], ProviderError)
    assert results["page_0002"].kind == ProviderErrorKind.RATE_LIMITED
    assert "slow down" in results["page_0002"].message
    assert isinstance(results["page_0003"], ProviderError)
    assert results["page_0003"].kind == ProviderErrorKind.TIMEOUT
    assert isinstance(results["page_0004"], ProviderError)
    assert results["page_0004"].kind == ProviderErrorKind.UNKNOWN


def test_pipeline_runs_anthropic_batch_primary_and_respects_ceiling(tmp_path):
    import shutil

    import pymupdf as fitz

    from akshara.core.config import BookConfig
    from akshara.core.paths import RepoPaths
    from akshara.extraction.pipeline import run_extraction_pipeline
    from akshara.providers.anthropic import BATCH_API_URL

    src_root = RepoPaths.from_root().root
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(src_root / sub, tmp_path / sub)
    repo = RepoPaths.from_root(tmp_path)

    pdf_path = tmp_path / "two_pages.pdf"
    doc = fitz.open()
    lines = [
        "First page of modern Indian economic commentary on tariffs and industry.",
        "Second page continuing the discussion of Bombay textile mills and railways.",
    ]
    for txt in lines:
        doc.new_page(width=595, height=842).insert_text((72, 120), txt)
    doc.save(pdf_path)
    doc.close()

    cfg = BookConfig(
        book_id="claude-batch-probe",
        title="Claude Batch Probe",
        authors=["Test"],
        publication_year=1916,
        collection="indian-economic-history",
        source_pdf=str(pdf_path),
        extraction_overrides={
            "primary_provider": "anthropic",
            "primary_model": "claude-sonnet-5-5",
            "allow_fallback_models": False,
            "dual_witness_on_tables": False,
            "blind_totals_strip_on_tables": False,
            "enable_continuation_arbiter": False,
            "enable_context_cache": False,
        },
    )
    cfg.save(paths=repo)

    # 1. Pre-batch ceiling guard halts cleanly before posting any batch request.
    blocked_sess = FakeSession()
    blocked_reader = AnthropicProvider(model="claude-sonnet-5-5", api_key="sk-test-batch", session=blocked_sess)
    blocked_dir = repo.run_dir("claude-batch-probe", "batch-blocked", kind="experiment")
    blocked_env = run_extraction_pipeline(
        cfg,
        pdf_path,
        blocked_dir,
        use_batch=True,
        cost_ceiling_usd=0.001,
        primary_provider_override=blocked_reader,
        paths=repo,
    )
    assert blocked_sess.calls == []
    assert all(p["status"] == "fail_closed" for p in blocked_env["pages"])
    assert all("halted_by_pre_batch_ceiling" in p["provenance"]["reason"] for p in blocked_env["pages"])

    # 2. Normal --batch run posts once, polls, archives raw JSONL, and writes 50%-off ledger entries.
    results_url = f"{BATCH_API_URL}/msgbatch_pipe_1/results"
    jsonl_body = "\n".join(
        [
            json.dumps(
                {
                    "custom_id": f"page_{idx:04d}",
                    "result": {
                        "type": "succeeded",
                        "message": _message(
                            text=json.dumps(
                                {
                                    "printed_folio": str(idx),
                                    "page_orientation": "upright",
                                    "warning_codes": [],
                                    "blocks": [{"type": "body", "bbox": [120, 130, 880, 160], "text": lines[idx - 1]}],
                                }
                            )
                        ),
                    },
                }
            )
            for idx in (1, 2)
        ]
    )
    ok_sess = FakeSession(
        FakeResponse(200, {"id": "msgbatch_pipe_1", "processing_status": "in_progress"}),
        FakeResponse(200, {"id": "msgbatch_pipe_1", "processing_status": "ended", "results_url": results_url}),
        FakeResponse(200, jsonl_body),
    )
    ok_reader = AnthropicProvider(model="claude-sonnet-5-5", api_key="sk-test-batch", session=ok_sess)
    ok_dir = repo.run_dir("claude-batch-probe", "batch-ok", kind="experiment")
    orig_wait = AnthropicProvider.wait_and_collect_batches
    try:
        AnthropicProvider.wait_and_collect_batches = lambda self, job_names, items_by_key, **kw: orig_wait(
            self, job_names, items_by_key, poll_interval_s=0.0, **kw
        )
        ok_env = run_extraction_pipeline(
            cfg,
            pdf_path,
            ok_dir,
            use_batch=True,
            cost_ceiling_usd=1.0,
            primary_provider_override=ok_reader,
            paths=repo,
        )
    finally:
        AnthropicProvider.wait_and_collect_batches = orig_wait

    assert [p["status"] for p in ok_env["pages"]] == ["extracted", "extracted"]
    batch_meta = json.loads((ok_dir / "evidence" / "batch_job.json").read_text(encoding="utf-8"))
    assert batch_meta["model"] == "claude-sonnet-5-5"
    assert batch_meta["job_names"] == ["msgbatch_pipe_1"]
    assert (ok_dir / "evidence" / "batch_outputs" / "msgbatch_pipe_1.jsonl").is_file()
    ledger = json.loads((ok_dir / "cost_ledger.json").read_text(encoding="utf-8"))
    entries = ledger.get("entries") or []
    assert len(entries) == 2
    assert all(e["stage"] == "page_extract_batch" and e["provider"] == "anthropic" and e["is_batch"] for e in entries)
    ir_blocks = json.loads((ok_dir / "ir" / "blocks.json").read_text(encoding="utf-8"))
    assert len(ir_blocks["pages"]) == 2


def test_batch_partial_resume_veto_dedup_and_anthropic_jsonl_cache(tmp_path) -> None:
    import shutil
    from types import SimpleNamespace

    import pymupdf as fitz

    from akshara.compiler.library_staging import compile_all_formats
    from akshara.core.config import BookConfig
    from akshara.core.cost import CostLedger
    from akshara.core.paths import RepoPaths
    from akshara.extraction.batch_runner import run_gemini_batch_primary
    from akshara.extraction.pipeline import run_extraction_pipeline
    from akshara.extraction.post_assembly_audit import run_post_assembly_audit
    from akshara.providers.anthropic import BATCH_API_URL

    src_root = RepoPaths.from_root().root
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(src_root / sub, tmp_path / sub)
    repo = RepoPaths.from_root(tmp_path)

    # 1. Anthropic wait_and_collect_batch reads cached <job>.jsonl from raw_output_dir without HTTP calls.
    cache_dir = tmp_path / "cached_batches"
    cache_dir.mkdir()
    cached_row = {
        "custom_id": "page_0001",
        "result": {"type": "succeeded", "message": _message(text=json.dumps(GOOD_PAGE))},
    }
    (cache_dir / "msgbatch_cached_1.jsonl").write_text(json.dumps(cached_row) + "\n", encoding="utf-8")
    zero_http_sess = FakeSession()
    cached_prov = AnthropicProvider(model="claude-sonnet-5-5", api_key="sk-test-cache", session=zero_http_sess)
    cached_res = cached_prov.wait_and_collect_batch(
        "msgbatch_cached_1",
        {"page_0001": ProviderRequest(prompt="p", schema_name="page_extract_wire")},
        raw_output_dir=cache_dir,
    )
    assert zero_http_sess.calls == []
    assert isinstance(cached_res["page_0001"], ProviderSuccess)

    # 2. Partial --batch progress (pages 1-2 already in raw_pages, page 3 remaining) reuses batch_job.json
    # and cached JSONL with ZERO new batch submissions, even on a 1-page remainder.
    pdf_path = tmp_path / "three_pages.pdf"
    doc = fitz.open()
    for pnum in (1, 2, 3):
        doc.new_page(width=595, height=842).insert_text((72, 120), f"Page {pnum} historical trade commentary.")
    doc.save(pdf_path)
    doc.close()

    cfg = BookConfig(
        book_id="claude-resume-probe",
        title="Claude Resume Probe",
        authors=["Test"],
        publication_year=1918,
        collection="indian-economic-history",
        source_pdf=str(pdf_path),
        extraction_overrides={
            "primary_provider": "anthropic",
            "primary_model": "claude-sonnet-5-5",
            "allow_fallback_models": False,
            "dual_witness_on_tables": False,
            "blind_totals_strip_on_tables": False,
            "enable_continuation_arbiter": False,
            "enable_context_cache": False,
        },
    )
    cfg.save(paths=repo)

    run_dir = repo.run_dir("claude-resume-probe", "batch-res", kind="canonical")
    results_url = f"{BATCH_API_URL}/msgbatch_res_1/results"
    jsonl_three = "\n".join(
        json.dumps(
            {
                "custom_id": f"page_{idx:04d}",
                "result": {
                    "type": "succeeded",
                    "message": _message(
                        text=json.dumps(
                            {
                                "printed_folio": str(idx),
                                "page_orientation": "upright",
                                "warning_codes": [],
                                "blocks": [{"type": "body", "bbox": [100, 120, 880, 200], "text": f"Page {idx} text."}],
                            }
                        )
                    ),
                },
            }
        )
        for idx in (1, 2, 3)
    )
    first_sess = FakeSession(
        FakeResponse(200, {"id": "msgbatch_res_1", "processing_status": "ended", "results_url": results_url}),
        FakeResponse(200, {"id": "msgbatch_res_1", "processing_status": "ended", "results_url": results_url}),
        FakeResponse(200, jsonl_three),
    )
    first_prov = AnthropicProvider(model="claude-sonnet-5-5", api_key="sk-test-batch", session=first_sess)
    run_extraction_pipeline(cfg, pdf_path, run_dir, use_batch=True, primary_provider_override=first_prov, paths=repo)

    # Delete page 3 (1-page remainder) and also test 2-page remainder (pages 2 & 3) with zero HTTP allowed!
    for to_remove in ([3], [2, 3]):
        for p in to_remove:
            (run_dir / "evidence" / "raw_pages" / f"page_{p:04d}.json").unlink()
        resume_sess = FakeSession()
        resume_prov = AnthropicProvider(model="claude-sonnet-5-5", api_key="sk-test-batch", session=resume_sess)
        res_env = run_extraction_pipeline(
            cfg, pdf_path, run_dir, use_batch=True, primary_provider_override=resume_prov, paths=repo
        )
        assert resume_sess.calls == []
        assert [p["status"] for p in res_env["pages"]] == ["extracted", "extracted", "extracted"]
        assert len(CostLedger(run_dir / "cost_ledger.json").entries) == 3

    # 3. Same-job re-collection on a vetoed page that crashed mid-rescue must not double-record veto spend.
    veto_root = tmp_path / "veto_dedup"
    (veto_root / "evidence" / "renders").mkdir(parents=True)
    (veto_root / "evidence" / "raw_pages").mkdir(parents=True)
    (veto_root / "evidence" / "batch_outputs").mkdir(parents=True)
    for p in (1, 2):
        Image.new("RGB", (100, 100), "white").save(veto_root / "evidence" / "renders" / f"page_{p:04d}.png")
    veto_jsonl = "\n".join(
        json.dumps(
            {
                "custom_id": f"page_{idx:04d}",
                "result": {
                    "type": "succeeded",
                    "message": _message(
                        text=json.dumps(
                            {
                                "printed_folio": str(idx),
                                "page_orientation": "upright",
                                "warning_codes": [],
                                "blocks": [{"type": "body", "bbox": [0, 0, 100, 100], "text": "日本語テスト文字" * 20}],
                            }
                        )
                    ),
                },
            }
        )
        for idx in (1, 2)
    )
    (veto_root / "evidence" / "batch_outputs" / "msgbatch_veto.jsonl").write_text(veto_jsonl + "\n", encoding="utf-8")
    (veto_root / "evidence" / "batch_job.json").write_text(
        json.dumps(
            {
                "job_name": "msgbatch_veto",
                "job_names": ["msgbatch_veto"],
                "shards": [{"shard_index": 0, "job_name": "msgbatch_veto", "item_count": 2}],
                "complete": True,
                "model": "claude-sonnet-5-5",
                "candidate_pages": [1, 2],
                "candidate_count": 2,
            }
        ),
        encoding="utf-8",
    )
    pfs = {
        p: SimpleNamespace(
            page_number=p, source_page_sha256=f"{p:064x}", witness_text="English text " * 10, witness_char_count=130
        )
        for p in (1, 2)
    }

    def _boom_rescue(**_kw: Any) -> Any:
        raise RuntimeError("mid-rescue crash")

    for _ in (1, 2):
        v_ledger = CostLedger(veto_root / "cost_ledger.json")
        v_prov = AnthropicProvider(model="claude-sonnet-5-5", api_key="sk-test", session=FakeSession())
        with pytest.raises(RuntimeError, match="mid-rescue crash"):
            run_gemini_batch_primary(
                primary_provider=v_prov,
                candidates=[1, 2],
                renders_dir=veto_root / "evidence" / "renders",
                raw_dir=veto_root / "evidence" / "raw_pages",
                preflights=pfs,
                total_pdf_pages=2,
                settings={},
                system_prompt="s",
                extract_prompt="e",
                cache_name=None,
                book_glossary_hint="",
                ledger=v_ledger,
                page_records={},
                blocks_by_page={},
                secondary_fallback=None,
                declared_scripts=frozenset({"Latin"}),
                run_root=veto_root,
                rescue_fn=_boom_rescue,
            )
    veto_entries = [
        e
        for e in CostLedger(veto_root / "cost_ledger.json").entries
        if e.get("page_number") == 1 and e.get("stage") == "page_extract_batch_vetoed"
    ]
    assert len(veto_entries) == 1

    # 4. post_assembly_audit --batch with AnthropicProvider archives raw JSONL into evidence/batch_outputs/.
    compile_all_formats("claude-resume-probe", "batch-res", source_pdf_path=pdf_path, build_portals=False, paths=repo)
    audit_url = f"{BATCH_API_URL}/msgbatch_audit_1/results"
    audit_jsonl = json.dumps(
        {
            "custom_id": "pass_a_00",
            "result": {
                "type": "succeeded",
                "message": _message(
                    text=json.dumps({"structural_corrections": [], "crop_escalations": [], "chapter_map_proposal": []})
                ),
            },
        }
    )
    aud_sess = FakeSession(
        FakeResponse(200, {"id": "msgbatch_audit_1", "processing_status": "ended", "results_url": audit_url}),
        FakeResponse(200, {"id": "msgbatch_audit_1", "processing_status": "ended", "results_url": audit_url}),
        FakeResponse(200, audit_jsonl),
    )
    aud_prov = AnthropicProvider(model="claude-sonnet-5-5", api_key="sk-test-aud", session=aud_sess)
    run_post_assembly_audit(
        "claude-resume-probe",
        audit_id="aud-anth-1",
        run_id="batch-res",
        source_pdf_path=pdf_path,
        model_spec="anthropic/claude-sonnet-5-5",
        use_batch=True,
        no_compile=True,
        provider_override=aud_prov,
        paths=repo,
    )
    aud_dir = repo.run_dir("claude-resume-probe", "aud-anth-1", kind="experiment")
    assert (aud_dir / "evidence" / "batch_outputs" / "msgbatch_audit_1.jsonl").is_file()

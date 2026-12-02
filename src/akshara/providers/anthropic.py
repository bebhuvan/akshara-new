"""Claude (Anthropic Messages API) page reader, built for faithful reading of archival scans.

Bake-off candidate only (DECISIONS.md D9, D26): it may supply book text only after it beats run-to-run
noise on the exam's held-out half without corrupting diacritics.

How a page is shown to Claude (D26, D27):
- Claude reads at most 2,576 px on the long edge and 4,784 visual tokens (28x28-px patches) per image. By
  default a page is sent as one image, reduced to that limit with Lanczos when larger (most of our native
  renders are): a fidelity cost, but measured better than the alternative (E9). ``:tiles`` after the model id
  (``anthropic/claude-opus-5-5:tiles``) instead sends a reduced overview plus overlapping strips at native
  resolution; on the exam it made Opus omit more text, so it is kept only for later tests.
- Images go up as lossless WebP (pixel-identical, D25); an image over the API's size limit stops the read.
- Output is grammar-constrained to ``page_extract_wire`` (structured outputs) and then validated against
  the full schema, since the API cannot enforce numeric bounds or exact array lengths.
- The static system prompt and extraction prompt are cached (a 0.05x read price on later pages).
- Message Batches API (``--batch``) submits byte-bounded request shards to ``/v1/messages/batches`` for
  a 50% flat discount stacked with ephemeral prompt caching.
- No server-side refusal fallback: a different model must never read a page in a bake-off (D9).
"""

from __future__ import annotations

import base64
import copy
import io
import json
import math
import os
import random
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import requests
from PIL import Image

from akshara.core.atomic import atomic_write_text
from akshara.core.env import load_env
from akshara.core.hashes import sha256_json
from akshara.core.pricing import estimate_cost_usd
from akshara.core.schema import SchemaValidationError, load_schema, validate_data
from akshara.providers.base import (
    BatchItemRequest,
    ProviderError,
    ProviderErrorKind,
    ProviderRequest,
    ProviderResult,
    ProviderSuccess,
)

API_URL = "https://api.anthropic.com/v1/messages"
BATCH_API_URL = "https://api.anthropic.com/v1/messages/batches"
API_VERSION = "2026-10-21"
MAX_BATCH_SHARD_BYTES = 180 * 1024 * 1024
MAX_BATCH_ITEMS = 10_000

# High-resolution tier (Claude 4.7 and later, which includes every 5.5 model): docs "Vision", checked 2026-11-14.
MAX_EDGE_PX = 2576
MAX_VISUAL_TOKENS = 4784
PATCH_PX = 28
MAX_IMAGE_BASE64_BYTES = 10 * 1024 * 1024
# A strip seam may cut a line in two; this overlap (2-3 lines of small type at 300-400 DPI) keeps every
# line whole in at least one strip.
TILE_OVERLAP_PX = 128

IMAGE_MODES = ("page", "tiles")

# The pipeline speaks Gemini thinking levels; Claude 5.5 models always think adaptively and take an effort level.
_EFFORT_BY_LEVEL = {
    "minimal": "low",
    "low": "low",
    "medium": "medium",
    "high": "high",
    "xhigh": "xhigh",
    "max": "max",
}
# max_tokens counts thinking as well as the answer, so thinking gets room on top of the requested output cap.
_THINKING_HEADROOM = {"low": 8192, "medium": 16384, "high": 24576, "xhigh": 32768, "max": 32768}

_STOP_ERRORS = {
    "max_tokens": ProviderErrorKind.MAX_TOKENS,
    "model_context_window_exceeded": ProviderErrorKind.MAX_TOKENS,
    "refusal": ProviderErrorKind.SAFETY,
    "pause_turn": ProviderErrorKind.UNKNOWN,
    "tool_use": ProviderErrorKind.UNKNOWN,
    "stop_sequence": ProviderErrorKind.UNKNOWN,
}
_RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504, 529}
_BATCH_ERROR_KINDS = {
    "authentication_error": ProviderErrorKind.AUTH,
    "permission_error": ProviderErrorKind.AUTH,
    "rate_limit_error": ProviderErrorKind.RATE_LIMITED,
    "overloaded_error": ProviderErrorKind.PROVIDER_UNAVAILABLE,
    "api_error": ProviderErrorKind.PROVIDER_UNAVAILABLE,
    "timeout_error": ProviderErrorKind.TIMEOUT,
    "request_timeout": ProviderErrorKind.TIMEOUT,
}


@dataclass(frozen=True, slots=True)
class Tile:
    """A region of the page in source pixels: left, top, right, bottom (right/bottom exclusive)."""

    x0: int
    y0: int
    x1: int
    y1: int


def visual_tokens(width: int, height: int) -> int:
    return math.ceil(width / PATCH_PX) * math.ceil(height / PATCH_PX)


def fits_claude(width: int, height: int) -> bool:
    return (
        math.ceil(width / PATCH_PX) * PATCH_PX <= MAX_EDGE_PX
        and math.ceil(height / PATCH_PX) * PATCH_PX <= MAX_EDGE_PX
        and visual_tokens(width, height) <= MAX_VISUAL_TOKENS
    )


def claude_fit_size(width: int, height: int) -> tuple[int, int]:
    """Largest aspect-preserving size Claude accepts without resizing (port of the docs' reference rule)."""
    if fits_claude(width, height):
        return width, height
    if height > width:
        h, w = claude_fit_size(height, width)
        return w, h
    aspect = width / height
    lo, hi = 1, width
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if fits_claude(mid, max(round(mid / aspect), 1)):
            lo = mid
        else:
            hi = mid
    return lo, max(round(lo / aspect), 1)


def _even_starts(total: int, span: int, count: int) -> list[int]:
    if count == 1:
        return [0]
    return [round(i * (total - span) / (count - 1)) for i in range(count)]


def plan_tiles(width: int, height: int, overlap: int = TILE_OVERLAP_PX) -> list[Tile]:
    """Fewest equal, overlapping tiles that each fit Claude's limits at native resolution."""
    if fits_claude(width, height):
        return [Tile(0, 0, width, height)]
    cols = 1
    while True:
        tile_w = min(width, math.ceil((width + (cols - 1) * overlap) / cols))
        if math.ceil(tile_w / PATCH_PX) * PATCH_PX <= MAX_EDGE_PX:
            break
        cols += 1
    rows = 1
    while True:
        tile_h = min(height, math.ceil((height + (rows - 1) * overlap) / rows))
        if fits_claude(tile_w, tile_h):
            break
        rows += 1
    return [
        Tile(x0, y0, x0 + tile_w, y0 + tile_h)
        for y0 in _even_starts(height, tile_h, rows)
        for x0 in _even_starts(width, tile_w, cols)
    ]


def claude_output_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """The wire schema in the subset structured outputs accepts.

    Numeric bounds and array lengths other than minItems 0/1 are not supported, so they move into the
    description (the model still sees them) and the full schema is checked on the response.
    """
    unsupported = ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf")

    def clean(node: Any) -> Any:
        if isinstance(node, list):
            return [clean(item) for item in node]
        if not isinstance(node, dict):
            return node
        out: dict[str, Any] = {}
        moved: list[str] = []
        for key, value in node.items():
            if key == "$schema":
                continue
            if key in unsupported or key in ("maxItems", "minLength", "maxLength"):
                moved.append(f"{key}: {value}")
                continue
            if key == "minItems" and value not in (0, 1):
                moved.append(f"{key}: {value}")
                continue
            out[key] = clean(value)
        if moved:
            note = "{" + ", ".join(moved) + "}"
            out["description"] = f"{out['description']} {note}" if out.get("description") else note
        return _split_nullable(out)

    def _split_nullable(node: dict[str, Any]) -> dict[str, Any]:
        # The API rejects `type: [X, "null"]` alongside `enum` (found on the first live request, 2026-11-14),
        # so a nullable field becomes "X (with its own constraints) or null".
        types = node.get("type")
        if not isinstance(types, list) or "null" not in types:
            return node
        rest = [t for t in types if t != "null"]
        branch = {k: v for k, v in node.items() if k not in ("type", "description", "default")}
        branch["type"] = rest[0] if len(rest) == 1 else rest
        if "enum" in branch:
            branch["enum"] = [v for v in branch["enum"] if v is not None]
        out = {"anyOf": [branch, {"type": "null"}]}
        if "description" in node:
            out["description"] = node["description"]
        return out

    return clean(copy.deepcopy(schema))


def clamp_wire_boxes(data: Any) -> int:
    """Pull box coordinates into 0..1000 in place; returns how many values moved.

    Structured outputs cannot enforce numeric bounds, and Claude sometimes puts an edge a little past the
    page (1020 on the first live read). Boxes are layout, never text or digits, so moving an edge onto the
    page border changes no reading; the count goes into provenance so it is never silent.
    """
    moved = 0
    if not isinstance(data, dict):
        return moved
    for block in data.get("blocks") or []:
        if not isinstance(block, dict):
            continue
        for key in ("bbox", "box_2d"):
            box = block.get(key)
            if not isinstance(box, list):
                continue
            for i, value in enumerate(box):
                if isinstance(value, int) and not isinstance(value, bool) and not 0 <= value <= 1000:
                    box[i] = min(1000, max(0, value))
                    moved += 1
    return moved


def parse_model_spec(model: str) -> tuple[str, str]:
    """``claude-opus-5-5`` -> (``claude-opus-5-5``, ``page``); ``claude-opus-5-5:tiles`` -> (..., ``tiles``)."""
    base, _, mode = model.partition(":")
    mode = mode or "page"
    if mode not in IMAGE_MODES:
        raise ValueError(f"Unknown Claude image mode {mode!r} in {model!r}; use one of {', '.join(IMAGE_MODES)}")
    return base, mode


def resolve_effort(thinking_level: str | None) -> str:
    level = (thinking_level or "low").strip().lower()
    if level not in _EFFORT_BY_LEVEL:
        raise ValueError(f"Unknown thinking level {thinking_level!r} for Claude; use low|medium|high|xhigh|max")
    return _EFFORT_BY_LEVEL[level]


def _webp_lossless(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="WEBP", lossless=True, quality=100, method=4)
    return buf.getvalue()


def _image_block(img: Image.Image) -> dict[str, Any]:
    data = base64.b64encode(_webp_lossless(img)).decode("ascii")
    if len(data) > MAX_IMAGE_BASE64_BYTES:
        raise ValueError(
            f"Image {img.width}x{img.height} is {len(data)} bytes as base64 lossless WebP, over the API's 10 MB limit"
        )
    return {"type": "image", "source": {"type": "base64", "media_type": "image/webp", "data": data}}


def _norm(value: int, total: int) -> int:
    return round(1000 * value / total)


def build_page_content(image_path: str, mode: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Content blocks showing one page, and a record of exactly what pixels were sent."""
    with Image.open(image_path) as opened:
        page = opened.convert("L") if opened.mode in ("L", "LA", "1", "I;16") else opened.convert("RGB")
    width, height = page.size
    tiles = plan_tiles(width, height)
    if len(tiles) == 1:
        record = {"image_mode": mode, "source_px": [width, height], "sent": [[width, height]], "downscaled": False}
        return [_image_block(page)], record

    ov_w, ov_h = claude_fit_size(width, height)
    overview = page.resize((ov_w, ov_h), Image.Resampling.LANCZOS)
    if mode == "page":
        record = {"image_mode": mode, "source_px": [width, height], "sent": [[ov_w, ov_h]], "downscaled": True}
        return [_image_block(overview)], record

    blocks: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": (
                f"The page is shown as {1 + len(tiles)} images. Image 1 is the whole page, reduced in size: use it "
                "for layout, reading order and every bbox (0..1000 of the whole page). Images 2 onward are "
                "overlapping strips of the same page at full scan resolution: read every letter, accent, digit "
                "and mark from them. Text in an overlap appears in two strips; transcribe it once. Return one "
                "transcription of the whole page."
            ),
        },
        {"type": "text", "text": "Image 1: whole page."},
        _image_block(overview),
    ]
    for idx, tile in enumerate(tiles, start=2):
        blocks.append(
            {
                "type": "text",
                "text": (
                    f"Image {idx}: full-resolution strip covering x {_norm(tile.x0, width)}-{_norm(tile.x1, width)}, "
                    f"y {_norm(tile.y0, height)}-{_norm(tile.y1, height)} of the page."
                ),
            }
        )
        blocks.append(_image_block(page.crop((tile.x0, tile.y0, tile.x1, tile.y1))))
    record = {
        "image_mode": mode,
        "source_px": [width, height],
        "sent": [[ov_w, ov_h]] + [[t.x1 - t.x0, t.y1 - t.y0] for t in tiles],
        "tiles": [[t.x0, t.y0, t.x1, t.y1] for t in tiles],
        "downscaled": False,
    }
    return blocks, record


class AnthropicProvider:
    name = "anthropic"
    pricing_family = "anthropic"
    MAX_BATCH_SHARD_BYTES = MAX_BATCH_SHARD_BYTES
    MAX_BATCH_ITEMS = MAX_BATCH_ITEMS

    def __init__(
        self,
        model: str = "claude-opus-5-5",
        *,
        api_key: str | None = None,
        max_retries: int = 4,
        base_backoff_s: float = 2.0,
        session: Any = None,
    ) -> None:
        load_env()
        self.model = model
        self.api_model, self.image_mode = parse_model_spec(model)
        self.api_key = os.getenv("ANTHROPIC_API_KEY") if api_key is None else api_key
        self.max_retries = max_retries
        self.base_backoff_s = base_backoff_s
        self._session = session or requests
        self._batch_meta_by_key: dict[str, dict[str, Any]] = {}

    def _headers(self, *, json_content: bool = True) -> dict[str, str]:
        headers = {
            "x-api-key": self.api_key or "",
            "anthropic-version": API_VERSION,
        }
        if json_content:
            headers["content-type"] = "application/json"
        return headers

    def _fallback_meta(self, request: ProviderRequest) -> dict[str, Any]:
        effort = resolve_effort(request.settings.get("thinking_level"))
        output_cap = int(request.settings.get("max_output_tokens") or 16384)
        return {"effort": effort, "max_tokens": output_cap + _THINKING_HEADROOM[effort], "images": []}

    def _request_with_retry(
        self,
        method: str,
        url: str,
        *,
        json_body: dict[str, Any] | None = None,
        timeout_s: float = 120.0,
    ) -> Any:
        headers = self._headers(json_content=json_body is not None)
        last_msg = "Exhausted Claude batch retries"
        for attempt in range(self.max_retries + 1):
            resp_headers = None
            try:
                if method == "POST":
                    resp = self._session.post(url, headers=headers, json=json_body, timeout=timeout_s)
                else:
                    resp = self._session.get(url, headers=headers, timeout=timeout_s)
            except requests.Timeout:
                last_msg = "Claude request timed out"
            except requests.RequestException as exc:
                last_msg = self._redact(str(exc))
            else:
                if resp.status_code == 200:
                    return resp
                err = self._http_error(resp)
                last_msg = err.message
                if resp.status_code not in _RETRYABLE_STATUS:
                    raise RuntimeError(last_msg)
                resp_headers = resp.headers
            if attempt < self.max_retries:
                time.sleep(self._backoff(attempt, resp_headers))
        raise RuntimeError(last_msg)

    def build_payload(self, request: ProviderRequest) -> tuple[dict[str, Any], dict[str, Any]]:
        effort = resolve_effort(request.settings.get("thinking_level"))
        output_cap = int(request.settings.get("max_output_tokens") or 16384)
        content: list[dict[str, Any]] = []
        if request.prompt:
            # Everything up to this block (system + extraction prompt) is identical on every page: cache it.
            content.append({"type": "text", "text": request.prompt, "cache_control": {"type": "ephemeral"}})
        image_records: list[dict[str, Any]] = []
        for image_path in request.image_paths:
            blocks, record = build_page_content(image_path, self.image_mode)
            content.extend(blocks)
            image_records.append(record)
        if request.dynamic_suffix:
            content.append({"type": "text", "text": request.dynamic_suffix})
        output_config: dict[str, Any] = {"effort": effort}
        body: dict[str, Any] = {
            "model": self.api_model,
            "max_tokens": output_cap + _THINKING_HEADROOM[effort],
            "messages": [{"role": "user", "content": content}],
            "output_config": output_config,
        }
        system = request.settings.get("system_instruction")
        if system:
            body["system"] = [{"type": "text", "text": str(system)}]
        if request.schema_name:
            output_config["format"] = {
                "type": "json_schema",
                "schema": claude_output_schema(load_schema(request.schema_name)),
            }
        meta = {"effort": effort, "max_tokens": body["max_tokens"], "images": image_records}
        return body, meta

    def generate(self, request: ProviderRequest) -> ProviderResult:
        if not self.api_key:
            return ProviderError(ProviderErrorKind.AUTH, "ANTHROPIC_API_KEY is not set")
        try:
            body, meta = self.build_payload(request)
        except (OSError, ValueError) as exc:
            return ProviderError(ProviderErrorKind.UNKNOWN, f"Could not build Claude request: {exc}")
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": API_VERSION,
            "content-type": "application/json",
        }
        timeout_s = max(60.0, float(request.settings.get("timeout_ms", 900_000)) / 1000.0)
        started = time.time()
        last: ProviderError | None = None
        for attempt in range(self.max_retries + 1):
            resp_headers = None
            try:
                resp = self._session.post(API_URL, headers=headers, json=body, timeout=timeout_s)
            except requests.Timeout:
                last = ProviderError(ProviderErrorKind.TIMEOUT, "Claude request timed out")
            except requests.RequestException as exc:
                last = ProviderError(ProviderErrorKind.PROVIDER_UNAVAILABLE, self._redact(str(exc)))
            else:
                if resp.status_code == 200:
                    return self._parse_response(request, resp.json(), started, meta)
                last = self._http_error(resp)
                if resp.status_code not in _RETRYABLE_STATUS:
                    return last
                resp_headers = resp.headers
            if attempt < self.max_retries:
                time.sleep(self._backoff(attempt, resp_headers))
        return last or ProviderError(ProviderErrorKind.UNKNOWN, "Exhausted Claude retries")

    def _backoff(self, attempt: int, resp_headers: Any) -> float:
        retry_after = None
        if resp_headers is not None:
            try:
                retry_after = float(resp_headers.get("retry-after"))
            except (TypeError, ValueError):
                retry_after = None
        return retry_after if retry_after is not None else self.base_backoff_s * (2**attempt) + random.uniform(0.1, 0.6)

    def _http_error(self, resp: Any) -> ProviderError:
        status = int(resp.status_code)
        try:
            detail = (resp.json().get("error") or {}).get("message", "")
        except ValueError:
            detail = resp.text[:300]
        if status in (401, 403):
            kind = ProviderErrorKind.AUTH
        elif status == 429:
            kind = ProviderErrorKind.RATE_LIMITED
        elif status in (408, 504):
            kind = ProviderErrorKind.TIMEOUT
        elif status >= 500:
            kind = ProviderErrorKind.PROVIDER_UNAVAILABLE
        else:
            kind = ProviderErrorKind.UNKNOWN
        return ProviderError(kind, self._redact(f"Claude HTTP {status}: {detail}"))

    def _redact(self, text: str) -> str:
        return text.replace(self.api_key, "[REDACTED]") if self.api_key else text

    def _parse_response(
        self,
        request: ProviderRequest,
        raw: dict[str, Any],
        started: float,
        meta: dict[str, Any],
        *,
        is_batch: bool = False,
    ) -> ProviderResult:
        prov = self._provenance(raw, started, meta, is_batch=is_batch)
        stop = raw.get("stop_reason")
        if stop != "end_turn":
            details = raw.get("stop_details") or {}
            extra = f" ({details.get('category')})" if details.get("category") else ""
            return ProviderError(
                _STOP_ERRORS.get(str(stop), ProviderErrorKind.UNKNOWN),
                f"Claude stopped with stop_reason={stop}{extra}",
                raw_response=raw,
                provenance=prov,
            )
        text = "".join(b.get("text", "") for b in raw.get("content") or [] if b.get("type") == "text")
        try:
            data = json.loads(text)
        except ValueError:
            return ProviderError(
                ProviderErrorKind.SCHEMA_INVALID,
                "Claude response was not valid JSON",
                raw_response=raw,
                provenance=prov,
            )
        if request.schema_name == "page_extract_wire":
            prov["bbox_values_clamped"] = clamp_wire_boxes(data)
        if request.schema_name:
            try:
                validate_data(request.schema_name, data)
            except SchemaValidationError as exc:
                return ProviderError(
                    ProviderErrorKind.SCHEMA_INVALID, f"Schema invalid: {exc}", raw_response=raw, provenance=prov
                )
        return ProviderSuccess(data=data, raw_response=raw, provenance=prov)

    def _provenance(
        self, raw: dict[str, Any], started: float, meta: dict[str, Any], *, is_batch: bool = False
    ) -> dict[str, Any]:
        usage = raw.get("usage") or {}
        uncached_in = int(usage.get("input_tokens") or 0)
        cache_read = int(usage.get("cache_read_input_tokens") or 0)
        cache_write = int(usage.get("cache_creation_input_tokens") or 0)
        total_out = int(usage.get("output_tokens") or 0)
        thinking = int((usage.get("output_tokens_details") or {}).get("thinking_tokens") or 0)
        visible_out = max(0, total_out - thinking)
        total_in = uncached_in + cache_read + cache_write
        cost = estimate_cost_usd(
            self.pricing_family,
            self.model,
            total_in,
            visible_out,
            thinking,
            cached_input_tokens=cache_read,
            cache_write_input_tokens=cache_write,
            is_batch=is_batch,
        )
        prov: dict[str, Any] = {
            "provider": self.name,
            "model": self.api_model,
            "image_mode": self.image_mode,
            "effort": meta["effort"],
            "max_tokens": meta["max_tokens"],
            "images": meta["images"],
            "finish_reason": raw.get("stop_reason"),
            "input_tokens": total_in,
            "cached_input_tokens": cache_read,
            "cache_write_input_tokens": cache_write,
            "output_tokens": visible_out,
            "thoughts_tokens": thinking,
            "cost_estimate_usd": cost,
            "latency_ms": int((time.time() - started) * 1000),
            "timestamp": datetime.now(UTC).isoformat(),
            "response_hash": sha256_json(raw),
        }
        if is_batch:
            prov["is_batch"] = True
        return prov

    def submit_batch_jobs(
        self,
        items: list[BatchItemRequest],
        jsonl_staging_path: str | Path,
        *,
        display_name: str = "akshara-batch",
        max_shard_bytes: int | None = None,
        existing_shards: list[dict[str, Any]] | None = None,
        on_shard_submitted: Callable[[list[dict[str, Any]]], None] | None = None,
    ) -> list[dict[str, Any]]:
        """Pack requests into byte-bounded shards and submit 50%-off Anthropic Message Batch jobs."""
        del jsonl_staging_path, display_name
        if not self.api_key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set")

        shard_cap = int(max_shard_bytes or self.MAX_BATCH_SHARD_BYTES)
        shards_reqs: list[list[dict[str, Any]]] = []
        cur_reqs: list[dict[str, Any]] = []
        cur_bytes = 0

        for item in items:
            body, meta = self.build_payload(item.request)
            self._batch_meta_by_key[item.key] = meta
            req_entry = {"custom_id": item.key, "params": body}
            entry_bytes = len(json.dumps(req_entry, ensure_ascii=False).encode("utf-8"))
            if cur_reqs and ((cur_bytes + entry_bytes) > shard_cap or len(cur_reqs) >= self.MAX_BATCH_ITEMS):
                shards_reqs.append(cur_reqs)
                cur_reqs = []
                cur_bytes = 0
            cur_reqs.append(req_entry)
            cur_bytes += entry_bytes
        if cur_reqs:
            shards_reqs.append(cur_reqs)

        prior_by_idx: dict[int, dict[str, Any]] = {
            int(s["shard_index"]): dict(s) for s in (existing_shards or []) if s.get("job_name") and "shard_index" in s
        }
        submitted: list[dict[str, Any]] = []
        for idx, s_reqs in enumerate(shards_reqs):
            if idx in prior_by_idx:
                submitted.append(prior_by_idx[idx])
                continue
            resp = self._request_with_retry("POST", BATCH_API_URL, json_body={"requests": s_reqs})
            batch_id = str((resp.json() or {}).get("id") or "")
            if not batch_id:
                raise RuntimeError("Anthropic Message Batches response missing batch id")
            entry = {"shard_index": idx, "job_name": batch_id, "item_count": len(s_reqs)}
            submitted.append(entry)
            if on_shard_submitted is not None:
                on_shard_submitted(list(submitted))
        return submitted

    def wait_and_collect_batches(
        self,
        job_names: list[str],
        items_by_key: dict[str, ProviderRequest],
        *,
        poll_interval_s: float = 10.0,
        timeout_s: float = 86400.0,
        uploaded_files_by_job: dict[str, str] | None = None,
        raw_output_dir: str | Path | None = None,
    ) -> dict[str, ProviderResult]:
        """Poll one or more Anthropic Message Batch shards concurrently and merge keyed results."""
        del uploaded_files_by_job
        if len(job_names) == 1:
            return self.wait_and_collect_batch(
                job_names[0],
                items_by_key,
                poll_interval_s=poll_interval_s,
                timeout_s=timeout_s,
                raw_output_dir=raw_output_dir,
            )
        merged: dict[str, ProviderResult] = {}
        with ThreadPoolExecutor(max_workers=min(8, max(1, len(job_names)))) as pool:
            futs = [
                pool.submit(
                    self.wait_and_collect_batch,
                    jname,
                    items_by_key,
                    poll_interval_s=poll_interval_s,
                    timeout_s=timeout_s,
                    raw_output_dir=raw_output_dir,
                )
                for jname in job_names
            ]
            for fut in futs:
                part = fut.result()
                for k, v in part.items():
                    if k not in merged or isinstance(v, ProviderSuccess):
                        merged[k] = v
        return merged

    def _parse_batch_jsonl(
        self, raw_jsonl: str, items_by_key: dict[str, ProviderRequest], started: float
    ) -> dict[str, ProviderResult]:
        parsed: dict[str, ProviderResult] = {}
        for line in raw_jsonl.splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            key = str(row.get("custom_id") or "")
            result = row.get("result") or {}
            rtype = str(result.get("type") or "")
            if rtype == "succeeded":
                req = items_by_key.get(key) or ProviderRequest(prompt="")
                meta = self._batch_meta_by_key.get(key) or self._fallback_meta(req)
                parsed[key] = self._parse_response(req, result.get("message") or {}, started, meta, is_batch=True)
            elif rtype == "errored":
                err_obj: dict[str, Any] = result.get("error") or {}
                raw_inner = err_obj.get("error")
                inner: dict[str, Any] = raw_inner if isinstance(raw_inner, dict) else err_obj
                err_type = str(inner.get("type") or err_obj.get("type") or "")
                err_msg = str(inner.get("message") or err_obj.get("message") or "Batch item errored")
                kind = _BATCH_ERROR_KINDS.get(err_type, ProviderErrorKind.UNKNOWN)
                detail = f"Claude batch {err_type}: {err_msg}" if err_type else err_msg
                parsed[key] = ProviderError(kind, self._redact(detail), raw_response=row)
            elif rtype == "expired":
                parsed[key] = ProviderError(ProviderErrorKind.TIMEOUT, "Claude batch request expired", raw_response=row)
            elif rtype == "canceled":
                parsed[key] = ProviderError(
                    ProviderErrorKind.UNKNOWN, "Claude batch request canceled", raw_response=row
                )
            else:
                parsed[key] = ProviderError(
                    ProviderErrorKind.UNKNOWN, f"Unknown Claude batch result type: {rtype}", raw_response=row
                )
        return parsed

    def wait_and_collect_batch(
        self,
        job_name: str,
        items_by_key: dict[str, ProviderRequest],
        *,
        poll_interval_s: float = 10.0,
        timeout_s: float = 86400.0,
        raw_output_dir: str | Path | None = None,
    ) -> dict[str, ProviderResult]:
        """Poll an Anthropic Message Batch job until ended, download results JSONL, and parse responses."""
        started = time.time()
        cache_path: Path | None = None
        if raw_output_dir is not None:
            safe_name = "".join(c if c.isalnum() or c in "-_." else "_" for c in str(job_name))
            cache_path = Path(raw_output_dir) / f"{safe_name}.jsonl"
            if cache_path.is_file():
                return self._parse_batch_jsonl(cache_path.read_text(encoding="utf-8"), items_by_key, started)

        status_url = f"{BATCH_API_URL}/{job_name}"
        while True:
            status = self._request_with_retry("GET", status_url).json() or {}
            if status.get("processing_status") == "ended":
                break
            if (time.time() - started) > timeout_s:
                raise TimeoutError(f"Anthropic batch {job_name} timed out after {timeout_s}s")
            time.sleep(poll_interval_s)

        results_url = str(status.get("results_url") or f"{status_url}/results")
        raw_jsonl = str(self._request_with_retry("GET", results_url, timeout_s=300.0).text or "")
        parsed = self._parse_batch_jsonl(raw_jsonl, items_by_key, started)
        if cache_path is not None and raw_jsonl.strip():
            atomic_write_text(cache_path, raw_jsonl)
        return parsed

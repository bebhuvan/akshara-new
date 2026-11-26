"""Flagship Google GenAI SDK adapter with Batch API (50% off), Explicit Context Caching,
prefix-ordered parts, Files API (up to 2 GB), thinking floors, and 429/503 backoff.
"""

from __future__ import annotations

import base64
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
import io
import json
import mimetypes
import os
import random
import re
import threading
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_text
from akshara.core.env import load_env
from akshara.core.hashes import sha256_json
from akshara.core.pricing import estimate_cost_usd
from akshara.core.schema import (
    SchemaValidationError,
    gemini_clean_schema,
    load_schema,
    validate_data,
)
from akshara.providers.base import (
    BatchItemRequest,
    ProviderError,
    ProviderErrorKind,
    ProviderRequest,
    ProviderResult,
    ProviderSuccess,
)

# Hard-won empirical floor: gemini-3.7/3.8-flash and all gemini-4 models reject thinking_level="minimal" with HTTP 400
_THINKING_LEVEL_FLOORS: dict[str, str] = {
    "gemini-3.7": "low",
    "gemini-3.8": "low",
    "gemini-4": "low",
}

_VALID_SERVICE_TIERS: frozenset[str] = frozenset({"standard", "flex", "priority"})

_ARCHIVAL_SAFETY_CATEGORIES: tuple[str, ...] = (
    "HARM_CATEGORY_HARASSMENT",
    "HARM_CATEGORY_HATE_SPEECH",
    "HARM_CATEGORY_SEXUALLY_EXPLICIT",
    "HARM_CATEGORY_DANGEROUS_CONTENT",
)

MAX_FILES_API_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB Gemini Files API limit
INLINE_BATCH_MAX_BYTES = 16 * 1024 * 1024  # Switch to JSONL Files API above 16 MB

_MEDIA_RES_ALIASES: dict[str, str] = {
    "ultra_high": "MEDIA_RESOLUTION_ULTRA_HIGH",
    "high": "MEDIA_RESOLUTION_HIGH",
    "medium": "MEDIA_RESOLUTION_MEDIUM",
    "low": "MEDIA_RESOLUTION_LOW",
    "unspecified": "MEDIA_RESOLUTION_UNSPECIFIED",
}


def normalize_media_resolution(val: str | None) -> str | None:
    """Normalize shorthand ('ultra_high', 'high', 'medium', 'low') to canonical Gemini PartMediaResolutionLevel."""
    if not val:
        return None
    clean = str(val).strip()
    if not clean:
        return None
    lower = clean.lower()
    if lower in _MEDIA_RES_ALIASES:
        return _MEDIA_RES_ALIASES[lower]
    upper = clean.upper()
    if upper.startswith("MEDIA_RESOLUTION_"):
        return upper
    return clean


def gemini_uses_default_sampling(model: str | None) -> bool:
    clean = (model or "").removeprefix("models/")
    return clean.startswith(("gemini-3", "gemini-4"))


def gemini_supports_explicit_cache(model: str | None) -> bool:
    """Gemini 4 models (hydrogen, argon, carbon) only support automatic Implicit Caching, not client.caches.create."""
    clean = (model or "").removeprefix("models/").strip().lower()
    return bool(clean) and not clean.startswith("gemini-4")


def normalize_service_tier(val: str | None) -> str | None:
    if not val:
        return None
    clean = str(val).strip().lower()
    if not clean:
        return None
    if clean not in _VALID_SERVICE_TIERS:
        raise ValueError(f"Unsupported Gemini service_tier {val!r}; expected one of {sorted(_VALID_SERVICE_TIERS)}")
    return clean


def gemini_resolve_thinking_level(model: str | None, level: str | None) -> str | None:
    if not level or not model:
        return level
    clean = model.removeprefix("models/")
    norm_level = level.strip().lower()
    for prefix, floor in _THINKING_LEVEL_FLOORS.items():
        if clean.startswith(prefix) and norm_level == "minimal":
            return floor
    return norm_level


def build_http_options(api_version: str, timeout_ms: int | None = None) -> dict[str, Any]:
    """Always preserve api_version alongside timeout (fixes akshara_rebuild bug where timeout dropped v1alpha)."""
    opts: dict[str, Any] = {"api_version": api_version}
    if timeout_ms is not None:
        opts["timeout"] = int(timeout_ms)
    return opts


def build_ordered_parts_spec(request: ProviderRequest) -> list[dict[str, Any]]:
    """Construct cache-friendly part specs: static prompt text FIRST, then variable images, then dynamic suffix.

    Putting static prompt text at index 0 allows Gemini's implicit prefix cache (4,096-token
    floor on Gemini 4) to hit across pages even when Explicit Context Caching is not active.
    """
    specs: list[dict[str, Any]] = []
    if request.prompt:
        specs.append({"kind": "text", "text": request.prompt})
    media_res = request.settings.get("media_resolution")
    for image_path in request.image_paths:
        mime_type = mimetypes.guess_type(image_path)[0] or "image/png"
        specs.append(
            {
                "kind": "image",
                "path": str(image_path),
                "mime_type": mime_type,
                "media_resolution": media_res,
            }
        )
    if request.dynamic_suffix:
        specs.append({"kind": "text", "text": request.dynamic_suffix})
    return specs


class GeminiProvider:
    name = "gemini"
    pricing_family = "gemini"

    def __init__(
        self,
        model: str = "gemini-3.8-flash",
        *,
        api_key: str | None = None,
        api_version: str = "v1alpha",
        max_retries: int = 4,
        base_backoff_s: float = 1.5,
    ) -> None:
        load_env()
        self.model = model
        self.api_key = os.getenv("GEMINI_API_KEY") if api_key is None else api_key
        self.api_version = api_version
        self.max_retries = max_retries
        self.base_backoff_s = base_backoff_s
        self.last_cache_error: str | None = None
        self._thread_clients = threading.local()

    def generate(self, request: ProviderRequest) -> ProviderResult:
        if not self.api_key:
            return ProviderError(ProviderErrorKind.AUTH, "GEMINI_API_KEY is not set")
        try:
            from google import genai
            from google.genai import errors as genai_errors
            from google.genai import types
        except Exception as exc:
            return ProviderError(ProviderErrorKind.PROVIDER_UNAVAILABLE, f"google-genai unavailable: {exc}")

        client = self._get_client(genai)
        contents = _materialize_contents(types, request)
        requested_tier = normalize_service_tier(request.settings.get("service_tier"))
        config_dict = self._config_args(types, request)
        config = types.GenerateContentConfig(**config_dict)

        started = time.time()
        last_err: ProviderError | None = None
        for attempt in range(self.max_retries + 1):
            try:
                response = client.models.generate_content(
                    model=self.model,
                    contents=contents,
                    config=config,
                )
                return self._parse_sdk_response(
                    request,
                    response,
                    started,
                    is_batch=False,
                    service_tier=requested_tier,
                )
            except genai_errors.APIError as exc:
                err = _error_from_api_exception(exc)
                last_err = err
                if (
                    err.kind
                    in {
                        ProviderErrorKind.RATE_LIMITED,
                        ProviderErrorKind.PROVIDER_UNAVAILABLE,
                        ProviderErrorKind.TIMEOUT,
                    }
                    and attempt < self.max_retries
                ):
                    sleep_s = self.base_backoff_s * (2**attempt) + random.uniform(0.05, 0.6)
                    time.sleep(sleep_s)
                    continue
                break
            except Exception as exc:
                err = ProviderError(_exception_kind(exc), _safe_message(exc))
                last_err = err
                if err.kind == ProviderErrorKind.TIMEOUT and attempt < self.max_retries:
                    time.sleep(self.base_backoff_s * (2**attempt))
                    continue
                break

        # Flex capacity is sheddable under Google traffic spikes; fall back once to standard tier rather than failing closed
        if (
            requested_tier == "flex"
            and last_err is not None
            and last_err.kind
            in {ProviderErrorKind.RATE_LIMITED, ProviderErrorKind.PROVIDER_UNAVAILABLE, ProviderErrorKind.TIMEOUT}
        ):
            std_cfg_dict = dict(config_dict)
            std_cfg_dict.pop("service_tier", None)
            try:
                response = client.models.generate_content(
                    model=self.model,
                    contents=contents,
                    config=types.GenerateContentConfig(**std_cfg_dict),
                )
                return self._parse_sdk_response(
                    request,
                    response,
                    started,
                    is_batch=False,
                    service_tier="standard",
                )
            except genai_errors.APIError as exc:
                return _error_from_api_exception(exc)
            except Exception as exc:
                return ProviderError(_exception_kind(exc), _safe_message(exc))

        return last_err or ProviderError(ProviderErrorKind.UNKNOWN, "Exhausted Gemini retries")

    # --- Explicit Context Caching (client.caches) ---

    def create_context_cache(
        self,
        *,
        system_instruction: str,
        static_handbook_text: str,
        ttl_seconds: int = 3600,
        display_name: str = "akshara-extract-cache",
    ) -> str | None:
        """Create an Explicit Context Cache for shared instructions when token count >= model threshold."""
        if not self.api_key or not gemini_supports_explicit_cache(self.model):
            self.last_cache_error = None
            return None
        from google import genai
        from google.genai import types

        client = self._get_client(genai)
        model_ref = self.model if self.model.startswith("models/") else f"models/{self.model}"
        self.last_cache_error = None
        try:
            cache = client.caches.create(
                model=model_ref,
                config=types.CreateCachedContentConfig(
                    display_name=display_name,
                    system_instruction=system_instruction,
                    contents=[types.Content(role="user", parts=[types.Part.from_text(text=static_handbook_text)])],
                    ttl=f"{int(ttl_seconds)}s",
                ),
            )
            return str(cache.name)
        except Exception as exc:
            # Record diagnostic and gracefully fall back to implicit prefix caching if under model min-token floor (2048/4096)
            self.last_cache_error = _safe_message(exc)
            return None

    def delete_context_cache(self, cache_name: str | None) -> None:
        if not cache_name or not self.api_key:
            return
        try:
            from google import genai

            self._get_client(genai).caches.delete(name=cache_name)
        except Exception:
            pass

    # --- Gemini Batch API (50% Flat Token Discount via client.batches) ---

    # Safe per-file cap well under Gemini Files API's 2 GiB (2,147,483,648-byte) hard upload limit
    MAX_BATCH_SHARD_BYTES: int = 450 * 1024 * 1024

    @staticmethod
    def _encode_batch_inline_image(
        img_path: Path,
        declared_mime: str,
        *,
        max_png_bytes: int = 1_800_000,
    ) -> tuple[str, bytes]:
        """Shrink oversized (>1.8 MB) PNG renders for batch upload without losing a pixel.

        Lossless WebP roughly halves a paper-grain scan and decodes to the identical image. It replaced a
        JPEG q92 transcode (D25): live runs and the exam sent lossless PNGs while batch book runs did not.
        Image tokens depend on media resolution, not bytes, so the cost is unchanged.
        """
        raw_bytes = img_path.read_bytes()
        if declared_mime != "image/png" or len(raw_bytes) <= max_png_bytes:
            return declared_mime, raw_bytes
        from PIL import Image

        buf = io.BytesIO()
        with Image.open(io.BytesIO(raw_bytes)) as img:
            mode = img.mode if img.mode in ("L", "RGB", "RGBA") else "RGB"
            img.convert(mode).save(buf, format="WEBP", lossless=True, method=4)
        webp_bytes = buf.getvalue()
        if len(webp_bytes) < len(raw_bytes):
            return "image/webp", webp_bytes
        return declared_mime, raw_bytes

    def build_batch_jsonl_line(self, item: BatchItemRequest) -> dict[str, Any]:
        """Serialize a single BatchItemRequest into Gemini Batch GenerateContentRequest JSONL format."""
        parts_json: list[dict[str, Any]] = []
        for spec in build_ordered_parts_spec(item.request):
            if spec["kind"] == "text":
                parts_json.append({"text": spec["text"]})
            elif spec["kind"] == "image":
                eff_mime, img_bytes = self._encode_batch_inline_image(Path(spec["path"]), spec["mime_type"])
                inline: dict[str, Any] = {
                    "mime_type": eff_mime,
                    "data": base64.b64encode(img_bytes).decode("ascii"),
                }
                part_entry: dict[str, Any] = {"inline_data": inline}
                norm_res = normalize_media_resolution(spec.get("media_resolution"))
                if norm_res:
                    part_entry["media_resolution"] = {"level": norm_res}
                parts_json.append(part_entry)

        gen_cfg: dict[str, Any] = {}
        if item.request.schema_name:
            gen_cfg["response_mime_type"] = "application/json"
            gen_cfg["response_json_schema"] = gemini_clean_schema(load_schema(item.request.schema_name))
        thinking_level = gemini_resolve_thinking_level(self.model, item.request.settings.get("thinking_level"))
        if thinking_level:
            gen_cfg["thinking_config"] = {"thinking_level": thinking_level}
        if item.request.settings.get("max_output_tokens"):
            gen_cfg["max_output_tokens"] = int(item.request.settings["max_output_tokens"])

        req_body: dict[str, Any] = {
            "contents": [{"role": "user", "parts": parts_json}],
            "generation_config": gen_cfg,
        }
        if not item.request.settings.get("disable_archival_safety"):
            req_body["safety_settings"] = [
                {"category": cat, "threshold": "BLOCK_NONE"} for cat in _ARCHIVAL_SAFETY_CATEGORIES
            ]
        if item.request.settings.get("cached_content") and gemini_supports_explicit_cache(self.model):
            req_body["cached_content"] = item.request.settings["cached_content"]
        elif item.request.settings.get("system_instruction"):
            req_body["system_instruction"] = {"parts": [{"text": str(item.request.settings["system_instruction"])}]}
        return {"key": item.key, "request": req_body}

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
        """Serialize JSONL requests into <=450 MiB shards, upload each via Files API, and submit
        50%-off Gemini Batch job(s) without ever hitting the 2 GiB Files API upload ceiling.
        """
        custom_single_override = type(self).submit_batch_job is not GeminiProvider.submit_batch_job
        if not custom_single_override and not self.api_key:
            raise RuntimeError("GEMINI_API_KEY is not set")

        shard_cap = int(max_shard_bytes or self.MAX_BATCH_SHARD_BYTES)
        staging_base = Path(jsonl_staging_path)
        staging_base.parent.mkdir(parents=True, exist_ok=True)

        # Stream serialized lines into byte-bounded temporary shard files on disk (1 page in RAM at a time)
        temp_shards: list[tuple[Path, list[BatchItemRequest]]] = []
        cur_items: list[BatchItemRequest] = []
        cur_bytes = 0
        cur_handle: Any = None
        cur_temp_path: Path | None = None

        try:
            for item in items:
                line = json.dumps(self.build_batch_jsonl_line(item), ensure_ascii=False) + "\n"
                line_bytes = len(line.encode("utf-8"))
                if cur_items and (cur_bytes + line_bytes) > shard_cap:
                    if cur_handle is not None:
                        cur_handle.close()
                        cur_handle = None
                    assert cur_temp_path is not None
                    temp_shards.append((cur_temp_path, cur_items))
                    cur_items = []
                    cur_bytes = 0
                    cur_temp_path = None
                if cur_handle is None:
                    next_idx = len(temp_shards) + 1
                    cur_temp_path = staging_base.with_name(
                        f".{staging_base.stem}_tmp_part{next_idx:02d}{staging_base.suffix}"
                    )
                    cur_handle = cur_temp_path.open("w", encoding="utf-8")
                cur_handle.write(line)
                cur_items.append(item)
                cur_bytes += line_bytes
            if cur_items and cur_temp_path is not None:
                if cur_handle is not None:
                    cur_handle.close()
                    cur_handle = None
                temp_shards.append((cur_temp_path, cur_items))
        finally:
            if cur_handle is not None:
                cur_handle.close()

        prior_by_idx: dict[int, dict[str, Any]] = {
            int(s["shard_index"]): dict(s) for s in (existing_shards or []) if s.get("job_name") and "shard_index" in s
        }

        submitted: list[dict[str, Any]] = []
        total_shards = len(temp_shards)
        for idx, (tmp_path, s_items) in enumerate(temp_shards):
            shard_path = (
                staging_base
                if total_shards == 1
                else staging_base.with_name(f"{staging_base.stem}_part{idx + 1:02d}{staging_base.suffix}")
            )
            if idx in prior_by_idx:
                tmp_path.unlink(missing_ok=True)
                submitted.append(prior_by_idx[idx])
                continue
            shard_label = display_name if total_shards == 1 else f"{display_name}-p{idx + 1:02d}"
            uploaded_name: str | None = None
            if custom_single_override:
                tmp_path.unlink(missing_ok=True)
                job_name_str = str(self.submit_batch_job(s_items, shard_path, display_name=shard_label))
            else:
                from google import genai
                from google.genai import types

                tmp_path.replace(shard_path)
                client = self._get_client(genai)
                uploaded = client.files.upload(
                    file=str(shard_path),
                    config=types.UploadFileConfig(display_name=shard_label, mime_type="jsonl"),
                )
                uploaded_name = str(uploaded.name)
                job = client.batches.create(
                    model=self.model,
                    src=uploaded.name,
                    config={"display_name": shard_label},
                )
                job_name_str = str(job.name)
            entry: dict[str, Any] = {
                "shard_index": idx,
                "job_name": job_name_str,
                "jsonl_file": shard_path.name,
                "item_count": len(s_items),
            }
            if uploaded_name:
                entry["uploaded_file_name"] = uploaded_name
            submitted.append(entry)
            if on_shard_submitted is not None:
                on_shard_submitted(list(submitted))
        return submitted

    def submit_batch_job(
        self,
        items: list[BatchItemRequest],
        jsonl_staging_path: str | Path,
        *,
        display_name: str = "akshara-batch",
    ) -> str:
        """Write JSONL requests, upload via Files API, and create a single asynchronous 50%-off Gemini Batch job."""
        shards = self.submit_batch_jobs(
            items,
            jsonl_staging_path,
            display_name=display_name,
            max_shard_bytes=2 * 1024 * 1024 * 1024,
        )
        if len(shards) > 1:
            raise RuntimeError(
                f"submit_batch_job produced {len(shards)} shards; use submit_batch_jobs + wait_and_collect_batches."
            )
        return str(shards[0]["job_name"])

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
        """Poll one or more Gemini Batch shard jobs concurrently and merge keyed responses."""
        custom_wait_override = type(self).wait_and_collect_batch is not GeminiProvider.wait_and_collect_batch
        up_map = uploaded_files_by_job or {}
        if len(job_names) == 1:
            if custom_wait_override:
                return self.wait_and_collect_batch(job_names[0], items_by_key)
            return self.wait_and_collect_batch(
                job_names[0],
                items_by_key,
                poll_interval_s=poll_interval_s,
                timeout_s=timeout_s,
                uploaded_file_name=up_map.get(job_names[0]),
                raw_output_dir=raw_output_dir,
            )
        merged: dict[str, ProviderResult] = {}
        with ThreadPoolExecutor(max_workers=min(8, max(1, len(job_names)))) as pool:
            futs = [
                pool.submit(self.wait_and_collect_batch, jname, items_by_key)
                if custom_wait_override
                else pool.submit(
                    self.wait_and_collect_batch,
                    jname,
                    items_by_key,
                    poll_interval_s=poll_interval_s,
                    timeout_s=timeout_s,
                    uploaded_file_name=up_map.get(jname),
                    raw_output_dir=raw_output_dir,
                )
                for jname in job_names
            ]
            for fut in futs:
                part = fut.result()
                for k, v in part.items():
                    # Do not let a generic shard-wide error overwrite a concrete ProviderSuccess from another shard
                    if k not in merged or isinstance(v, ProviderSuccess):
                        merged[k] = v
        return merged

    def wait_and_collect_batch(
        self,
        job_name: str,
        items_by_key: dict[str, ProviderRequest],
        *,
        poll_interval_s: float = 10.0,
        timeout_s: float = 86400.0,
        uploaded_file_name: str | None = None,
        raw_output_dir: str | Path | None = None,
    ) -> dict[str, ProviderResult]:
        """Poll a Gemini Batch job with transient network/5xx backoff and clean up remote Files API quota."""
        started = time.time()

        def _parse_jsonl(lines_text: str) -> dict[str, ProviderResult]:
            parsed: dict[str, ProviderResult] = {}
            for line in lines_text.splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                key = str(row.get("key") or "")
                req = items_by_key.get(key)
                if req is None:
                    continue
                if "error" in row and row["error"]:
                    parsed[key] = ProviderError(ProviderErrorKind.UNKNOWN, json.dumps(row["error"]))
                else:
                    raw_resp = row.get("response") or {}
                    parsed[key] = self._parse_raw_dict_response(req, raw_resp, started, is_batch=True)
            return parsed

        cache_path: Path | None = None
        if raw_output_dir is not None:
            safe_job = re.sub(r"[^A-Za-z0-9_.-]+", "_", job_name)
            cache_path = Path(raw_output_dir) / f"{safe_job}.response.jsonl"
            if cache_path.is_file():
                return _parse_jsonl(cache_path.read_text(encoding="utf-8"))

        from google import genai

        client = self._get_client(genai)

        def _cleanup_remote_files(*names: str | None) -> None:
            for nm in names:
                if nm:
                    try:
                        client.files.delete(name=nm)
                    except Exception:
                        pass

        while True:
            job = None
            last_poll_exc: Exception | None = None
            for poll_try in range(5):
                try:
                    job = client.batches.get(name=job_name)
                    break
                except Exception as exc:
                    last_poll_exc = exc
                    code = int(getattr(exc, "code", 0) or 0)
                    if code in {401, 403, 404}:
                        break
                    if poll_try < 4:
                        time.sleep(min(30.0, self.base_backoff_s * (2**poll_try) + random.uniform(0.1, 0.8)))
            if job is None:
                return {
                    key: ProviderError(
                        ProviderErrorKind.PROVIDER_UNAVAILABLE,
                        f"Batch poll failed for {job_name}: {_safe_message(last_poll_exc) if last_poll_exc else 'unknown'}",
                    )
                    for key in items_by_key
                }

            state_name = str(getattr(job.state, "name", job.state) or "")
            if state_name in {"JOB_STATE_SUCCEEDED", "SUCCEEDED"}:
                break
            if state_name in {"JOB_STATE_FAILED", "JOB_STATE_CANCELLED", "JOB_STATE_EXPIRED", "FAILED", "CANCELLED"}:
                src_ref = getattr(job, "src", None)
                src_file = src_ref if isinstance(src_ref, str) and src_ref.startswith("files/") else uploaded_file_name
                _cleanup_remote_files(src_file)
                return {
                    key: ProviderError(
                        ProviderErrorKind.PROVIDER_UNAVAILABLE, f"Batch job {job_name} ended in {state_name}"
                    )
                    for key in items_by_key
                }
            if (time.time() - started) > timeout_s:
                return {
                    key: ProviderError(ProviderErrorKind.TIMEOUT, f"Batch job {job_name} timed out after {timeout_s}s")
                    for key in items_by_key
                }
            time.sleep(poll_interval_s)

        results: dict[str, ProviderResult] = {}
        dest = getattr(job, "dest", None)
        file_name = getattr(dest, "file_name", None)
        src_ref = getattr(job, "src", None)
        src_file = src_ref if isinstance(src_ref, str) and src_ref.startswith("files/") else uploaded_file_name
        if file_name:
            raw_bytes = None
            for dl_try in range(4):
                try:
                    raw_bytes = client.files.download(file=file_name)
                    break
                except Exception:
                    if dl_try == 3:
                        raise
                    time.sleep(self.base_backoff_s * (2**dl_try))
            lines_text = raw_bytes.decode("utf-8") if isinstance(raw_bytes, bytes) else str(raw_bytes)
            results = _parse_jsonl(lines_text)
            if cache_path is not None:
                atomic_write_text(cache_path, lines_text)
            _cleanup_remote_files(file_name, src_file)
        return results

    # --- Whole-PDF BookMap via Files API (up to 2 GB) ---

    def generate_from_pdf_file(self, pdf_path: str | Path, request: ProviderRequest) -> ProviderResult:
        """Upload a PDF up to 2 GB via Gemini Files API and run a global pass (e.g. book_map)."""
        if not self.api_key:
            return ProviderError(ProviderErrorKind.AUTH, "GEMINI_API_KEY is not set")
        path = Path(pdf_path)
        size = path.stat().st_size
        if size > MAX_FILES_API_BYTES:
            return ProviderError(
                ProviderErrorKind.SCHEMA_INVALID,
                f"PDF size {size} bytes exceeds Gemini Files API 2 GB limit",
            )
        from google import genai
        from google.genai import types

        client = self._get_client(genai)
        started = time.time()
        uploaded = None
        try:
            uploaded = client.files.upload(file=str(path), config={"mime_type": "application/pdf"})
            while getattr(uploaded.state, "name", "") == "PROCESSING":
                time.sleep(2.0)
                uploaded = client.files.get(name=uploaded.name)
            pdf_media_res = normalize_media_resolution(
                request.settings.get("pdf_media_resolution") or "MEDIA_RESOLUTION_MEDIUM"
            )
            file_uri = getattr(uploaded, "uri", None)
            if file_uri and pdf_media_res:
                pdf_part: Any = types.Part.from_uri(
                    file_uri=str(file_uri),
                    mime_type="application/pdf",
                    media_resolution=pdf_media_res,
                )
            else:
                pdf_part = uploaded
            response = client.models.generate_content(
                model=self.model,
                contents=[types.Part.from_text(text=request.prompt), pdf_part],
                config=types.GenerateContentConfig(**self._config_args(types, request)),
            )
            return self._parse_sdk_response(request, response, started, is_batch=False)
        except Exception as exc:
            return ProviderError(_exception_kind(exc), _safe_message(exc))
        finally:
            if uploaded is not None:
                try:
                    client.files.delete(name=uploaded.name)
                except Exception:
                    pass

    # --- Internal Helpers ---

    def _get_client(self, genai: Any) -> Any:
        client = getattr(self._thread_clients, "client", None)
        if client is None:
            client = genai.Client(api_key=self.api_key, http_options={"api_version": self.api_version})
            self._thread_clients.client = client
        return client

    def _config_args(self, types: Any, request: ProviderRequest) -> dict[str, Any]:
        cfg: dict[str, Any] = {}
        if (
            "temperature" in request.settings
            and request.settings["temperature"] is not None
            and not gemini_uses_default_sampling(self.model)
        ):
            cfg["temperature"] = float(request.settings["temperature"])
        if request.schema_name:
            cfg["response_mime_type"] = "application/json"
            cfg["response_json_schema"] = gemini_clean_schema(load_schema(request.schema_name))
        if request.settings.get("cached_content") and gemini_supports_explicit_cache(self.model):
            cfg["cached_content"] = str(request.settings["cached_content"])
        elif request.settings.get("system_instruction"):
            cfg["system_instruction"] = str(request.settings["system_instruction"])
        thinking_level = gemini_resolve_thinking_level(self.model, request.settings.get("thinking_level"))
        if thinking_level:
            with warnings.catch_warnings():
                warnings.filterwarnings("ignore", message=r".*is not a valid ThinkingLevel.*", category=UserWarning)
                cfg["thinking_config"] = types.ThinkingConfig(thinking_level=thinking_level)
        service_tier = normalize_service_tier(request.settings.get("service_tier"))
        if service_tier:
            cfg["service_tier"] = service_tier
        if request.settings.get("enable_code_execution"):
            cfg["tools"] = [types.Tool(code_execution=types.ToolCodeExecution())]
        if request.settings.get("max_output_tokens"):
            cfg["max_output_tokens"] = int(request.settings["max_output_tokens"])
        if not request.settings.get("disable_archival_safety"):
            cfg["safety_settings"] = [
                types.SafetySetting(category=cat, threshold="BLOCK_NONE") for cat in _ARCHIVAL_SAFETY_CATEGORIES
            ]
        if request.settings.get("timeout_ms"):
            cfg["http_options"] = types.HttpOptions(
                **build_http_options(self.api_version, request.settings["timeout_ms"])
            )
        return cfg

    def _parse_sdk_response(
        self,
        request: ProviderRequest,
        response: Any,
        started: float,
        *,
        is_batch: bool,
        service_tier: str | None = None,
    ) -> ProviderResult:
        raw = (
            response.model_dump(mode="json")
            if hasattr(response, "model_dump")
            else {"text": getattr(response, "text", "")}
        )
        return self._parse_raw_dict_response(
            request,
            raw,
            started,
            is_batch=is_batch,
            service_tier=service_tier,
            sdk_response=response,
        )

    def _parse_raw_dict_response(
        self,
        request: ProviderRequest,
        raw: dict[str, Any],
        started: float,
        *,
        is_batch: bool,
        service_tier: str | None = None,
        sdk_response: Any = None,
    ) -> ProviderResult:
        finish_reason = _extract_finish_reason(raw)
        prov = self._provenance(
            request,
            raw,
            started,
            finish_reason=finish_reason,
            is_batch=is_batch,
            service_tier=service_tier,
        )
        finish_err = _classify_finish_error(finish_reason)
        if finish_err is not None:
            return ProviderError(
                finish_err,
                f"Gemini halted with finish_reason={finish_reason}",
                raw_response=raw,
                provenance=prov,
            )
        text = _extract_text(sdk_response, raw)
        try:
            data = json.loads(text)
        except Exception:
            return ProviderError(
                ProviderErrorKind.SCHEMA_INVALID,
                "Gemini response was not valid JSON",
                raw_response=raw,
                provenance=prov,
            )
        if request.schema_name:
            try:
                validate_data(request.schema_name, data)
            except SchemaValidationError as exc:
                return ProviderError(
                    ProviderErrorKind.SCHEMA_INVALID,
                    f"Schema validation failed: {exc}",
                    raw_response=raw,
                    provenance=prov,
                )
        return ProviderSuccess(data=data, raw_response=raw, provenance=prov)

    def _provenance(
        self,
        request: ProviderRequest,
        raw: dict[str, Any],
        started: float,
        *,
        finish_reason: str | None,
        is_batch: bool,
        service_tier: str | None = None,
    ) -> dict[str, Any]:
        usage = raw.get("usage_metadata") or raw.get("usageMetadata") or {}
        in_tok = int(usage.get("prompt_token_count") or usage.get("promptTokenCount") or 0)
        cached_tok = int(usage.get("cached_content_token_count") or usage.get("cachedContentTokenCount") or 0)
        out_tok = int(usage.get("candidates_token_count") or usage.get("candidatesTokenCount") or 0)
        thought_tok = int(usage.get("thoughts_token_count") or usage.get("thoughtsTokenCount") or 0)
        eff_tier = service_tier or normalize_service_tier(request.settings.get("service_tier"))
        cost = estimate_cost_usd(
            self.pricing_family,
            self.model,
            in_tok,
            out_tok,
            thought_tok,
            cached_input_tokens=cached_tok,
            is_batch=is_batch,
            service_tier=eff_tier,
        )
        return {
            "provider": self.name,
            "model": self.model,
            "api_version": self.api_version,
            "is_batch": is_batch,
            "service_tier": "batch" if is_batch else (eff_tier or "standard"),
            "cached_content": request.settings.get("cached_content"),
            "thinking_level": gemini_resolve_thinking_level(self.model, request.settings.get("thinking_level")),
            "media_resolution": normalize_media_resolution(request.settings.get("media_resolution")),
            "finish_reason": finish_reason,
            "input_tokens": in_tok,
            "cached_input_tokens": cached_tok,
            "output_tokens": out_tok,
            "thoughts_tokens": thought_tok,
            "cost_estimate_usd": cost,
            "latency_ms": int((time.time() - started) * 1000),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "response_hash": sha256_json(raw),
        }


def _materialize_contents(types: Any, request: ProviderRequest) -> Any:
    specs = build_ordered_parts_spec(request)
    if len(specs) == 1 and specs[0]["kind"] == "text":
        return specs[0]["text"]
    parts = []
    for spec in specs:
        if spec["kind"] == "text":
            parts.append(types.Part.from_text(text=spec["text"]))
        elif spec["kind"] == "image":
            data = Path(spec["path"]).read_bytes()
            kwargs: dict[str, Any] = {"data": data, "mime_type": spec["mime_type"]}
            norm_res = normalize_media_resolution(spec.get("media_resolution"))
            if norm_res:
                kwargs["media_resolution"] = norm_res
            parts.append(types.Part.from_bytes(**kwargs))
    return types.Content(role="user", parts=parts)


def _extract_finish_reason(raw: dict[str, Any]) -> str | None:
    candidates = raw.get("candidates") or []
    if not candidates or not isinstance(candidates[0], dict):
        return None
    reason = candidates[0].get("finish_reason") or candidates[0].get("finishReason")
    return str(reason) if reason else None


def _classify_finish_error(reason: str | None) -> ProviderErrorKind | None:
    if not reason:
        return None
    upper = reason.upper()
    if upper in {"STOP", "FINISH_REASON_UNSPECIFIED"}:
        return None
    if "RECITATION" in upper:
        return ProviderErrorKind.RECITATION
    if "MAX_TOKENS" in upper:
        return ProviderErrorKind.MAX_TOKENS
    if any(tok in upper for tok in ("SAFETY", "BLOCKLIST", "PROHIBITED", "SPII")):
        return ProviderErrorKind.SAFETY
    return ProviderErrorKind.UNKNOWN


def _extract_text(sdk_response: Any, raw: dict[str, Any]) -> str:
    candidates = raw.get("candidates") or []
    if candidates and isinstance(candidates[0], dict):
        content = candidates[0].get("content") or {}
        parts = content.get("parts") or [] if isinstance(content, dict) else []
        text_parts = [
            str(part.get("text", ""))
            for part in parts
            if isinstance(part, dict) and not part.get("thought") and part.get("text")
        ]
        if len(text_parts) > 1:
            joined = "".join(text_parts)
            try:
                json.loads(joined)
                return joined
            except Exception:
                last_stripped = text_parts[-1].strip()
                if last_stripped.startswith(("{", "[")):
                    return last_stripped
                return joined
        if len(text_parts) == 1:
            return text_parts[0]
    if sdk_response is not None:
        try:
            txt = getattr(sdk_response, "text", "") or ""
            if txt:
                return txt
        except Exception:
            pass
    return ""


def _error_from_api_exception(exc: Any) -> ProviderError:
    code = int(getattr(exc, "code", 0) or 0)
    msg = _safe_message(exc)
    if code in {401, 403}:
        kind = ProviderErrorKind.AUTH
    elif code == 429:
        kind = ProviderErrorKind.RATE_LIMITED
    elif code in {408, 504}:
        kind = ProviderErrorKind.TIMEOUT
    elif code >= 500:
        kind = ProviderErrorKind.PROVIDER_UNAVAILABLE
    else:
        kind = ProviderErrorKind.UNKNOWN
    return ProviderError(kind, msg)


def _exception_kind(exc: Exception) -> ProviderErrorKind:
    text = f"{exc.__class__.__name__} {exc}".lower()
    return ProviderErrorKind.TIMEOUT if "timeout" in text or "timed out" in text else ProviderErrorKind.UNKNOWN


def _safe_message(exc: Exception) -> str:
    msg = str(exc)
    key = os.getenv("GEMINI_API_KEY")
    if key:
        msg = msg.replace(key, "[REDACTED]")
    return msg or exc.__class__.__name__

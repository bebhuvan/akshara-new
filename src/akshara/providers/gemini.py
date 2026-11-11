"""Flagship Google GenAI SDK adapter with Batch API (50% off), Explicit Context Caching,
prefix-ordered parts, Files API (up to 2 GB), thinking floors, and 429/503 backoff.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import random
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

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

# Hard-won empirical floor: gemini-3.7-flash and gemini-3.8-flash reject thinking_level="minimal" with HTTP 400
_THINKING_LEVEL_FLOORS: dict[str, str] = {
    "gemini-3.7": "low",
    "gemini-3.8": "low",
}

_ARCHIVAL_SAFETY_CATEGORIES: tuple[str, ...] = (
    "HARM_CATEGORY_HARASSMENT",
    "HARM_CATEGORY_HATE_SPEECH",
    "HARM_CATEGORY_SEXUALLY_EXPLICIT",
    "HARM_CATEGORY_DANGEROUS_CONTENT",
)

MAX_FILES_API_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB Gemini Files API limit
INLINE_BATCH_MAX_BYTES = 16 * 1024 * 1024     # Switch to JSONL Files API above 16 MB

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

    Putting static prompt text at index 0 allows Gemini's implicit prefix cache (1,024-token
    minimum on Flash) to hit across pages even when Explicit Context Caching is not active.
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
        config = types.GenerateContentConfig(**self._config_args(types, request))

        started = time.time()
        last_err: ProviderError | None = None
        for attempt in range(self.max_retries + 1):
            try:
                response = client.models.generate_content(
                    model=self.model,
                    contents=contents,
                    config=config,
                )
                return self._parse_sdk_response(request, response, started, is_batch=False)
            except genai_errors.APIError as exc:
                err = _error_from_api_exception(exc)
                last_err = err
                if err.kind in {ProviderErrorKind.RATE_LIMITED, ProviderErrorKind.PROVIDER_UNAVAILABLE, ProviderErrorKind.TIMEOUT} and attempt < self.max_retries:
                    sleep_s = self.base_backoff_s * (2 ** attempt) + random.uniform(0.05, 0.6)
                    time.sleep(sleep_s)
                    continue
                return err
            except Exception as exc:
                err = ProviderError(_exception_kind(exc), _safe_message(exc))
                last_err = err
                if err.kind == ProviderErrorKind.TIMEOUT and attempt < self.max_retries:
                    time.sleep(self.base_backoff_s * (2 ** attempt))
                    continue
                return err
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
        if not self.api_key:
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

    def build_batch_jsonl_line(self, item: BatchItemRequest) -> dict[str, Any]:
        """Serialize a single BatchItemRequest into Gemini Batch GenerateContentRequest JSONL format."""
        parts_json: list[dict[str, Any]] = []
        for spec in build_ordered_parts_spec(item.request):
            if spec["kind"] == "text":
                parts_json.append({"text": spec["text"]})
            elif spec["kind"] == "image":
                img_bytes = Path(spec["path"]).read_bytes()
                inline: dict[str, Any] = {
                    "mime_type": spec["mime_type"],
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
        if item.request.settings.get("cached_content"):
            req_body["cached_content"] = item.request.settings["cached_content"]
        elif item.request.settings.get("system_instruction"):
            req_body["system_instruction"] = {
                "parts": [{"text": str(item.request.settings["system_instruction"])}]
            }
        return {"key": item.key, "request": req_body}

    def submit_batch_job(
        self,
        items: list[BatchItemRequest],
        jsonl_staging_path: str | Path,
        *,
        display_name: str = "akshara-batch",
    ) -> str:
        """Write JSONL requests, upload via Files API, and create an asynchronous 50%-off Gemini Batch job."""
        if not self.api_key:
            raise RuntimeError("GEMINI_API_KEY is not set")
        from google import genai
        from google.genai import types

        staging = Path(jsonl_staging_path)
        staging.parent.mkdir(parents=True, exist_ok=True)
        with staging.open("w", encoding="utf-8") as handle:
            for item in items:
                handle.write(json.dumps(self.build_batch_jsonl_line(item), ensure_ascii=False) + "\n")

        client = self._get_client(genai)
        uploaded = client.files.upload(
            file=str(staging),
            config=types.UploadFileConfig(display_name=display_name, mime_type="jsonl"),
        )
        job = client.batches.create(
            model=self.model,
            src=uploaded.name,
            config={"display_name": display_name},
        )
        return str(job.name)

    def wait_and_collect_batch(
        self,
        job_name: str,
        items_by_key: dict[str, ProviderRequest],
        *,
        poll_interval_s: float = 10.0,
        timeout_s: float = 86400.0,
    ) -> dict[str, ProviderResult]:
        """Poll a Gemini Batch job until terminal state and parse each keyed response."""
        from google import genai

        client = self._get_client(genai)
        started = time.time()
        while True:
            job = client.batches.get(name=job_name)
            state_name = str(getattr(job.state, "name", job.state) or "")
            if state_name in {"JOB_STATE_SUCCEEDED", "SUCCEEDED"}:
                break
            if state_name in {"JOB_STATE_FAILED", "JOB_STATE_CANCELLED", "JOB_STATE_EXPIRED", "FAILED", "CANCELLED"}:
                return {
                    key: ProviderError(ProviderErrorKind.PROVIDER_UNAVAILABLE, f"Batch job {job_name} ended in {state_name}")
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
        if file_name:
            raw_bytes = client.files.download(file=file_name)
            lines_text = raw_bytes.decode("utf-8") if isinstance(raw_bytes, bytes) else str(raw_bytes)
            for line in lines_text.splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                key = str(row.get("key") or "")
                req = items_by_key.get(key)
                if req is None:
                    continue
                if "error" in row and row["error"]:
                    results[key] = ProviderError(ProviderErrorKind.UNKNOWN, json.dumps(row["error"]))
                else:
                    raw_resp = row.get("response") or {}
                    results[key] = self._parse_raw_dict_response(req, raw_resp, started, is_batch=True)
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
        if request.settings.get("cached_content"):
            cfg["cached_content"] = str(request.settings["cached_content"])
        elif request.settings.get("system_instruction"):
            cfg["system_instruction"] = str(request.settings["system_instruction"])
        thinking_level = gemini_resolve_thinking_level(self.model, request.settings.get("thinking_level"))
        if thinking_level:
            cfg["thinking_config"] = types.ThinkingConfig(thinking_level=thinking_level)
        if request.settings.get("enable_code_execution"):
            cfg["tools"] = [types.Tool(code_execution=types.ToolCodeExecution())]
        if request.settings.get("max_output_tokens"):
            cfg["max_output_tokens"] = int(request.settings["max_output_tokens"])
        if not request.settings.get("disable_archival_safety"):
            cfg["safety_settings"] = [
                types.SafetySetting(category=cat, threshold="BLOCK_NONE") for cat in _ARCHIVAL_SAFETY_CATEGORIES
            ]
        if request.settings.get("timeout_ms"):
            cfg["http_options"] = types.HttpOptions(**build_http_options(self.api_version, request.settings["timeout_ms"]))
        return cfg

    def _parse_sdk_response(self, request: ProviderRequest, response: Any, started: float, *, is_batch: bool) -> ProviderResult:
        raw = response.model_dump(mode="json") if hasattr(response, "model_dump") else {"text": getattr(response, "text", "")}
        return self._parse_raw_dict_response(request, raw, started, is_batch=is_batch, sdk_response=response)

    def _parse_raw_dict_response(
        self,
        request: ProviderRequest,
        raw: dict[str, Any],
        started: float,
        *,
        is_batch: bool,
        sdk_response: Any = None,
    ) -> ProviderResult:
        finish_reason = _extract_finish_reason(raw)
        prov = self._provenance(request, raw, started, finish_reason=finish_reason, is_batch=is_batch)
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
    ) -> dict[str, Any]:
        usage = raw.get("usage_metadata") or raw.get("usageMetadata") or {}
        in_tok = int(usage.get("prompt_token_count") or usage.get("promptTokenCount") or 0)
        cached_tok = int(usage.get("cached_content_token_count") or usage.get("cachedContentTokenCount") or 0)
        out_tok = int(usage.get("candidates_token_count") or usage.get("candidatesTokenCount") or 0)
        thought_tok = int(usage.get("thoughts_token_count") or usage.get("thoughtsTokenCount") or 0)
        cost = estimate_cost_usd(
            self.pricing_family,
            self.model,
            in_tok,
            out_tok,
            thought_tok,
            cached_input_tokens=cached_tok,
            is_batch=is_batch,
        )
        return {
            "provider": self.name,
            "model": self.model,
            "api_version": self.api_version,
            "is_batch": is_batch,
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
    if sdk_response is not None:
        try:
            txt = getattr(sdk_response, "text", "") or ""
            if txt:
                return txt
        except Exception:
            pass
    candidates = raw.get("candidates") or []
    if not candidates or not isinstance(candidates[0], dict):
        return ""
    content = candidates[0].get("content") or {}
    parts = content.get("parts") or [] if isinstance(content, dict) else []
    return "".join(
        str(part.get("text", ""))
        for part in parts
        if isinstance(part, dict) and not part.get("thought") and part.get("text")
    )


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

"""Single unified OpenAI-compatible VLM adapter for Qwen Cloud, OpenRouter, and DeepSeek.

Includes automatic schema-in-prompt fallback (fixing the `akshara_rebuild` transport rejection
on models like `qwen3.8-flash` when strict `json_schema` mode is unsupported) and exponential
backoff on transient 429/5xx errors.
"""

from __future__ import annotations

import base64
import io
import json
import mimetypes
import os
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image
import requests

from akshara.core.env import load_env
from akshara.core.hashes import sha256_json
from akshara.core.pricing import estimate_cost_usd
from akshara.core.schema import SchemaValidationError, gemini_clean_schema, load_schema, validate_data
from akshara.providers.base import (
    ProviderError,
    ProviderErrorKind,
    ProviderRequest,
    ProviderResult,
    ProviderSuccess,
)

_ENDPOINTS: dict[str, tuple[str, str]] = {
    "qwen_cloud": ("QWEN_CLOUD_API_KEY", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1/chat/completions"),
    "openrouter": ("OPENROUTER_API_KEY", "https://openrouter.ai/api/v1/chat/completions"),
    "deepseek": ("DEEPSEEK_API_KEY", "https://api.deepseek.com/v1/chat/completions"),
}

_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


class OpenAICompatProvider:
    def __init__(
        self,
        provider_name: str = "qwen_cloud",
        model: str = "qwen3.7-flash",
        *,
        api_key: str | None = None,
        endpoint_url: str | None = None,
        max_retries: int = 3,
    ) -> None:
        load_env()
        if provider_name not in _ENDPOINTS and endpoint_url is None:
            raise ValueError(f"Unknown OpenAI-compatible provider: {provider_name}")
        env_var, default_url = _ENDPOINTS.get(provider_name, ("OPENAI_API_KEY", ""))
        self.name = provider_name
        self.pricing_family = provider_name
        self.model = model
        if api_key is not None:
            self.api_key = api_key
        elif provider_name == "qwen_cloud":
            self.api_key = os.getenv("QWEN_CLOUD_API_KEY") or os.getenv("DASHSCOPE_API_KEY")
        else:
            self.api_key = os.getenv(env_var)
        custom_base = (
            os.getenv("QWEN_CLOUD_BASE_URL") or os.getenv("DASHSCOPE_BASE_URL")
            if provider_name == "qwen_cloud"
            else None
        )
        self.endpoint_url = endpoint_url or (
            f"{custom_base.rstrip('/')}/chat/completions" if custom_base else default_url
        )
        self.max_retries = max_retries

    def generate(self, request: ProviderRequest) -> ProviderResult:
        if not self.api_key:
            return ProviderError(ProviderErrorKind.AUTH, f"API key missing for {self.name}")

        started = time.time()
        # Try native json_object / schema-in-prompt cleanly
        payload = self._build_payload(request, embed_schema_in_prompt=True)
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        timeout_s = max(15.0, float(request.settings.get("timeout_ms", 120_000)) / 1000.0)

        for attempt in range(self.max_retries + 1):
            try:
                resp = requests.post(self.endpoint_url, headers=headers, json=payload, timeout=timeout_s)
            except requests.Timeout:
                if attempt < self.max_retries:
                    time.sleep(1.5 * (2**attempt))
                    continue
                return ProviderError(ProviderErrorKind.TIMEOUT, f"{self.name} timed out")
            except Exception as exc:
                return ProviderError(ProviderErrorKind.PROVIDER_UNAVAILABLE, str(exc))

            if resp.status_code in {401, 403}:
                return ProviderError(ProviderErrorKind.AUTH, f"{self.name} auth error ({resp.status_code})")
            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt < self.max_retries:
                    time.sleep(1.5 * (2**attempt) + random.uniform(0.1, 0.5))
                    continue
                kind = (
                    ProviderErrorKind.RATE_LIMITED
                    if resp.status_code == 429
                    else ProviderErrorKind.PROVIDER_UNAVAILABLE
                )
                return ProviderError(kind, f"{self.name} HTTP {resp.status_code}")
            if resp.status_code >= 400:
                return ProviderError(
                    ProviderErrorKind.UNKNOWN, f"{self.name} HTTP {resp.status_code}: {resp.text[:300]}"
                )

            raw = resp.json()
            return self._parse_response(request, raw, started)

        return ProviderError(ProviderErrorKind.UNKNOWN, f"Exhausted retries for {self.name}")

    def _build_payload(self, request: ProviderRequest, *, embed_schema_in_prompt: bool) -> dict[str, Any]:
        messages: list[dict[str, Any]] = []
        sys_inst = request.settings.get("system_instruction")
        if sys_inst:
            messages.append({"role": "system", "content": str(sys_inst)})

        user_parts: list[dict[str, Any]] = []
        prompt_text = request.prompt
        if embed_schema_in_prompt and request.schema_name:
            schema_json = json.dumps(gemini_clean_schema(load_schema(request.schema_name)), ensure_ascii=False)
            prompt_text = f"{prompt_text}\n\nReturn ONLY valid JSON matching this exact JSON Schema:\n{schema_json}"
        user_parts.append({"type": "text", "text": prompt_text})

        for image_path in request.image_paths:
            raw_bytes = Path(image_path).read_bytes()
            mime = mimetypes.guess_type(image_path)[0] or "image/png"
            if len(raw_bytes) > 1_800_000 and mime == "image/png":
                with Image.open(io.BytesIO(raw_bytes)) as img:
                    buf = io.BytesIO()
                    img.save(buf, format="WEBP", lossless=True, exact=True, quality=100)
                    raw_bytes = buf.getvalue()
                    mime = "image/webp"
            b64 = base64.b64encode(raw_bytes).decode("ascii")
            user_parts.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})

        if request.dynamic_suffix:
            user_parts.append({"type": "text", "text": request.dynamic_suffix})

        messages.append({"role": "user", "content": user_parts})
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "response_format": {"type": "json_object"},
        }
        is_qwen4 = "qwen4" in self.model.lower()
        if "temperature" in request.settings and request.settings["temperature"] is not None:
            body["temperature"] = float(request.settings["temperature"])
        if request.settings.get("max_output_tokens"):
            body["max_tokens"] = int(request.settings["max_output_tokens"])
        if self.name == "qwen_cloud":
            body["vl_high_resolution_images"] = bool(request.settings.get("vl_high_resolution_images", True))
            if is_qwen4:
                req_level = str(request.settings.get("thinking_level") or "low").strip().lower()
                explicit_off = request.settings.get("enable_thinking") is False or req_level in {
                    "none",
                    "off",
                    "minimal",
                }
                if explicit_off:
                    body["enable_thinking"] = False
                else:
                    effort = {"low": "low", "medium": "high", "high": "high", "xhigh": "xhigh"}.get(req_level, "low")
                    body["enable_thinking"] = True
                    body["reasoning_effort"] = effort
                    body["max_tokens"] = max(32768, int(body.get("max_tokens") or 16384))
            else:
                # DashScope Qwen 3.x: suppress runaway CoT truncation unless explicitly requested
                body["enable_thinking"] = bool(request.settings.get("enable_thinking", False))
        elif self.name == "openrouter" and is_qwen4:
            req_level = str(request.settings.get("thinking_level") or "low").strip().lower()
            if request.settings.get("enable_thinking") is False or req_level in {"none", "off", "minimal"}:
                body["reasoning"] = {"effort": "none"}
            else:
                effort = {"low": "low", "medium": "high", "high": "high", "xhigh": "xhigh"}.get(req_level, "low")
                body["reasoning"] = {"effort": effort}
                body["max_tokens"] = max(32768, int(body.get("max_tokens") or 16384))
        return body

    def _parse_response(self, request: ProviderRequest, raw: dict[str, Any], started: float) -> ProviderResult:
        choices = raw.get("choices") or []
        finish = choices[0].get("finish_reason") if choices else None
        usage = raw.get("usage") or {}
        in_tok = int(usage.get("prompt_tokens") or 0)
        total_out_tok = int(usage.get("completion_tokens") or 0)
        thought_tok = int((usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0)
        visible_out_tok = max(0, total_out_tok - thought_tok)
        cached_tok = int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
        cost = estimate_cost_usd(
            self.pricing_family,
            self.model,
            in_tok,
            visible_out_tok,
            thought_tok,
            cached_input_tokens=cached_tok,
        )
        prov = {
            "provider": self.name,
            "model": self.model,
            "finish_reason": finish,
            "input_tokens": in_tok,
            "cached_input_tokens": cached_tok,
            "output_tokens": visible_out_tok,
            "thoughts_tokens": thought_tok,
            "cost_estimate_usd": cost,
            "latency_ms": int((time.time() - started) * 1000),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "response_hash": sha256_json(raw),
        }
        if finish == "length":
            return ProviderError(
                ProviderErrorKind.MAX_TOKENS, f"{self.name} truncated output", raw_response=raw, provenance=prov
            )

        content = (choices[0].get("message") or {}).get("content", "") if choices else ""
        cleaned = _FENCE_RE.sub("", str(content)).strip()
        try:
            data = json.loads(cleaned)
        except Exception:
            return ProviderError(
                ProviderErrorKind.SCHEMA_INVALID, f"{self.name} returned non-JSON", raw_response=raw, provenance=prov
            )

        if request.schema_name:
            try:
                validate_data(request.schema_name, data)
            except SchemaValidationError as exc:
                return ProviderError(
                    ProviderErrorKind.SCHEMA_INVALID, f"Schema invalid: {exc}", raw_response=raw, provenance=prov
                )

        return ProviderSuccess(data=data, raw_response=raw, provenance=prov)

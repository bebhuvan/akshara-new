"""Provider request/response contracts and deterministic MockProvider for offline testing."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class ProviderErrorKind(StrEnum):
    AUTH = "auth"
    RATE_LIMITED = "rate_limited"
    TIMEOUT = "timeout"
    RECITATION = "recitation"
    SAFETY = "safety"
    MAX_TOKENS = "max_tokens"
    SCHEMA_INVALID = "schema_invalid"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    UNKNOWN = "unknown"


@dataclass(slots=True)
class ProviderRequest:
    prompt: str
    schema_name: str | None = None
    image_paths: list[str] = field(default_factory=list)
    dynamic_suffix: str | None = None
    settings: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class BatchItemRequest:
    key: str
    request: ProviderRequest


@dataclass(slots=True)
class ProviderSuccess:
    data: dict[str, Any]
    raw_response: dict[str, Any]
    provenance: dict[str, Any]


@dataclass(slots=True)
class ProviderError:
    kind: ProviderErrorKind
    message: str
    raw_response: dict[str, Any] | None = None
    provenance: dict[str, Any] | None = None


ProviderResult = ProviderSuccess | ProviderError


class MockProvider:
    """Deterministic offline provider used in tests and dry-run pipeline verification."""

    name = "mock"
    pricing_family = "mock"

    def __init__(
        self,
        model: str = "mock-v1",
        responder: Callable[[ProviderRequest], ProviderResult | dict[str, Any]] | None = None,
    ) -> None:
        self.model = model
        self._responder = responder

    def generate(self, request: ProviderRequest) -> ProviderResult:
        if self._responder is not None:
            out = self._responder(request)
            if isinstance(out, (ProviderSuccess, ProviderError)):
                return out
            if request.schema_name:
                from akshara.core.schema import SchemaValidationError, validate_data

                try:
                    validate_data(request.schema_name, out)
                except SchemaValidationError as exc:
                    return ProviderError(ProviderErrorKind.SCHEMA_INVALID, f"Mock schema invalid: {exc}")
            return ProviderSuccess(
                data=out,
                raw_response={"mock": True, "parsed": out},
                provenance={
                    "provider": "mock",
                    "model": self.model,
                    "input_tokens": 100,
                    "cached_input_tokens": 0,
                    "output_tokens": 50,
                    "thoughts_tokens": 0,
                    "cost_estimate_usd": 0.0,
                },
            )
        default_payload: dict[str, Any] = {
            "printed_folio": "1",
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [
                {
                    "type": "body",
                    "bbox": [100, 120, 900, 300],
                    "text": "Mock diplomatic transcription of historical text.",
                }
            ],
        }
        return ProviderSuccess(
            data=default_payload,
            raw_response={"mock": True},
            provenance={
                "provider": "mock",
                "model": self.model,
                "input_tokens": 100,
                "cached_input_tokens": 0,
                "output_tokens": 50,
                "thoughts_tokens": 0,
                "cost_estimate_usd": 0.0,
            },
        )

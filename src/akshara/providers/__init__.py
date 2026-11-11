"""Model provider adapters (Gemini native SDK + OpenAI-compatible disjoint witnesses)."""

from akshara.providers.base import (
    BatchItemRequest,
    MockProvider,
    ProviderError,
    ProviderErrorKind,
    ProviderRequest,
    ProviderResult,
    ProviderSuccess,
)
from akshara.providers.gemini import GeminiProvider
from akshara.providers.openai_compat import OpenAICompatProvider

__all__ = [
    "BatchItemRequest",
    "GeminiProvider",
    "MockProvider",
    "OpenAICompatProvider",
    "ProviderError",
    "ProviderErrorKind",
    "ProviderRequest",
    "ProviderResult",
    "ProviderSuccess",
    "build_provider",
]


def build_provider(provider_name: str, model: str) -> GeminiProvider | OpenAICompatProvider | MockProvider:
    name = provider_name.strip().lower()
    if name == "gemini":
        return GeminiProvider(model=model)
    if name in {"qwen_cloud", "openrouter", "deepseek"}:
        return OpenAICompatProvider(provider_name=name, model=model)
    if name == "mock":
        return MockProvider(model=model)
    raise ValueError(f"Unsupported provider {provider_name!r}")

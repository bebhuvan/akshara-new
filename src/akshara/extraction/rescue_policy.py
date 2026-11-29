"""Provider/tier routing helpers for extraction retries and batch fallback rescues (DECISIONS.md D90)."""

from __future__ import annotations

from typing import Any

from akshara.providers.base import ProviderErrorKind

_GEMINI4_PREFIX = "gemini-4-"


def is_gemini4_model(model: str | None) -> bool:
    """True when `model` names a Gemini 4 model (ignoring optional `models/` resource prefix)."""
    clean = str(model or "").strip().removeprefix("models/").lower()
    return clean.startswith(_GEMINI4_PREFIX)


def should_skip_recitation_stage(model: str | None, err_kind: ProviderErrorKind | None) -> bool:
    """Skip 0%-yield Gemini 4 full/band/Neon `RECITATION` stages and jump straight to Flash (D90).

    Empirical `efi-02` `g4-hydrogen-batch-v1` (25 Index pages): Gemini 4 Hydrogen retries/bands ($0.7376)
    and Gemini 4 Neon full/bands ($1.6249) rescued 0/25 `RECITATION` pages while `gemini-3.8-flash`
    rescued 25/25. Non-`RECITATION` errors keep the upgrade-first `D46` chain intact.
    """
    return err_kind == ProviderErrorKind.RECITATION and is_gemini4_model(model)


def resolve_batch_rescue_service_tier(settings: dict[str, Any] | None) -> str:
    """Default live fallback/rescue calls inside `--batch` to 50%-discounted `flex` when unset (D90)."""
    explicit = (settings or {}).get("service_tier")
    if explicit is not None and str(explicit).strip():
        return str(explicit).strip().lower()
    return "flex"


def build_gemini_fallback_chain(
    primary_provider: Any,
    secondary_fallback: Any,
    tertiary_fallback: Any,
    err_kind: ProviderErrorKind | None,
) -> list[tuple[str, Any]]:
    """Return deduplicated fallback providers, bypassing Gemini 4 tiers on `RECITATION` (D46/D90)."""
    seen_models: set[str] = {str(getattr(primary_provider, "model", "") or "")}
    chain: list[tuple[str, Any]] = []
    for stage_name, fb in (
        ("secondary_gemini_rescue", secondary_fallback),
        ("tertiary_gemini_rescue", tertiary_fallback),
    ):
        if fb is None:
            continue
        fb_model = str(getattr(fb, "model", "") or "")
        if fb_model and (fb_model in seen_models or should_skip_recitation_stage(fb_model, err_kind)):
            continue
        if fb_model:
            seen_models.add(fb_model)
        chain.append((stage_name, fb))
    return chain

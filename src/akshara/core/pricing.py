"""Fail-closed model pricing table supporting standard, cached-input, cache-write, and Batch (50% off) rates."""

from __future__ import annotations

import functools
import json
from collections.abc import Sequence
from datetime import date
from typing import Any

from akshara.core.paths import RepoPaths


@functools.lru_cache(maxsize=4)
def load_pricing(root: str | None = None) -> dict[str, Any]:
    path = RepoPaths.from_root(root).config_dir / "pricing.json"
    return json.loads(path.read_text(encoding="utf-8"))


def lookup_rates(table: dict[str, Any], provider: str, model: str) -> dict[str, Any] | None:
    clean_model = model.removeprefix("models/")
    return table.get(f"{provider}/{clean_model}") or table.get(f"{provider}/{clean_model.split(':')[0]}")


def ensure_priced_routes(routes: Sequence[tuple[str, str | None]], *, root: str | None = None) -> None:
    """Fail closed before spending a single token if any configured route is missing from pricing.json."""
    table = load_pricing(root)
    missing: list[str] = []
    for provider, model in routes:
        if not provider or not model:
            continue
        if lookup_rates(table, provider, model) is None:
            missing.append(f"{provider}/{model}")
    if missing:
        unique = ", ".join(sorted(set(missing)))
        raise ValueError(f"Unpriced model route(s): {unique}. Register rates in config/pricing.json first.")


def rates_effective_on(rates: dict[str, Any], on_date: date) -> dict[str, Any]:
    scheduled = rates.get("scheduled_rates")
    if not scheduled:
        return rates
    resolved = dict(rates)
    for entry in sorted(scheduled, key=lambda item: str(item.get("effective_from", ""))):
        effective_from = entry.get("effective_from")
        if not effective_from or date.fromisoformat(str(effective_from)) > on_date:
            continue
        resolved.update({k: v for k, v in entry.items() if k != "effective_from"})
    return resolved


def estimate_cost_usd(
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    thoughts_tokens: int = 0,
    *,
    cached_input_tokens: int = 0,
    cache_write_input_tokens: int = 0,
    is_batch: bool = False,
    service_tier: str | None = None,
    explicit_cost: float | None = None,
    on_date: date | None = None,
    root: str | None = None,
) -> float:
    if explicit_cost is not None and explicit_cost > 0:
        return float(explicit_cost)
    rates = lookup_rates(load_pricing(root), provider, model)
    if rates is None:
        raise ValueError(f"Cannot estimate cost for unpriced model {provider}/{model}")
    rates = rates_effective_on(rates, on_date or date.today())
    cached = min(max(int(cached_input_tokens), 0), max(int(input_tokens), 0))
    # Claude bills the tokens it writes to the prompt cache at a premium (1.25x input for a 5-minute cache).
    written = min(max(int(cache_write_input_tokens), 0), max(int(input_tokens) - cached, 0))
    uncached = max(int(input_tokens) - cached - written, 0)
    is_discounted = is_batch or (str(service_tier or "").strip().lower() == "flex")
    batch_mult = float(rates.get("batch_discount_multiplier", 1.0)) if is_discounted else 1.0
    uncached_cost = uncached * float(rates.get("input_per_million", 0.0)) * batch_mult
    cached_cost = (
        cached * float(rates.get("cached_input_per_million", rates.get("input_per_million", 0.0))) * batch_mult
    )
    written_cost = (
        written * float(rates.get("cache_write_per_million", rates.get("input_per_million", 0.0))) * batch_mult
    )
    output_cost = int(output_tokens) * float(rates.get("output_per_million", 0.0)) * batch_mult
    thoughts_cost = (
        int(thoughts_tokens)
        * float(rates.get("thoughts_per_million", rates.get("output_per_million", 0.0)))
        * batch_mult
    )
    return round((uncached_cost + cached_cost + written_cost + output_cost + thoughts_cost) / 1_000_000, 8)


def conservative_call_reservation_usd(
    provider: str,
    model: str | None,
    *,
    is_crop: bool = False,
    on_date: date | None = None,
    root: str | None = None,
) -> float:
    """Upper-bound pre-call slot reservation derived from `pricing.json` so concurrent workers
    never overshoot `--cost-ceiling-usd` on higher-priced models such as `gemini-4-hydrogen`.
    """
    fallback = 0.004 if is_crop else 0.008
    if not provider or not model:
        return fallback
    if lookup_rates(load_pricing(root), provider, model) is None:
        raise ValueError(f"Unpriced model route: {provider}/{model}. Register rates in config/pricing.json first.")
    in_tok, out_tok, th_tok = (2000, 900, 900) if is_crop else (4000, 3500, 2500)
    return max(
        fallback,
        round(
            estimate_cost_usd(
                provider,
                model,
                in_tok,
                out_tok,
                th_tok,
                on_date=on_date,
                root=root,
            ),
            6,
        ),
    )

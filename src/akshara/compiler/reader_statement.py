"""One plain sentence for each edition report: which model read the pages, and what the book declares."""

from __future__ import annotations

from collections import Counter
from typing import Any


def describe_reader(pages: list[dict[str, Any]], settings: dict[str, Any]) -> str:
    extracted = [p for p in pages if p.get("status") == "extracted"]
    models = Counter(str((p.get("provenance") or {}).get("model") or "unknown") for p in extracted)
    read = ", ".join(f"{m} on {n} of {len(extracted)} pages" for m, n in models.most_common()) or "no pages read"
    profile = settings.get("reader_profile")
    configured = settings.get("primary_model")
    if not profile:
        return f"Read by {read}. No reader profile is declared; new readings use {configured}."
    sentence = f"Read by {read}. Declared reader profile: {profile} (new readings use {configured}"
    if settings.get("spelling_note"):
        sentence += ", with the book spelling note on prose pages"
    post_audit = settings.get("post_audit_model")
    if post_audit:
        sentence += f", followed by {post_audit} diff-audit"
    sentence += ")."
    if configured and models and configured not in models:
        sentence += f" This edition predates that choice and has not been re-read with {configured}."
    return sentence

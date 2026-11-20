"""A mock (spend-free) extraction must never escalate to a paid model.

Regression test for 2026-11-13: a `--model mock/mock-v1` rehearsal had its empty mock page vetoed,
and the pipeline silently fell back to a real gemini-3.6-flash call ($0.0144).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pymupdf
import pytest

from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.extraction import pipeline
from akshara.providers.base import MockProvider


def _repo_with_text_page(tmp_path: Path, extraction: dict) -> tuple[RepoPaths, BookConfig, Path]:
    src_root = Path(__file__).resolve().parents[1]
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(src_root / sub, tmp_path / sub)
    repo = RepoPaths.from_root(tmp_path)
    pdf = tmp_path / "one.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for i in range(30):
        page.insert_text((72, 80 + i * 22), "The Rájput chiefs of Rájputána paid tribute every year to the court.")
    doc.save(pdf)
    cfg = BookConfig(book_id="spend", title="T", authors=["A"], collection="general-heritage", source_pdf=str(pdf))
    cfg.extraction_overrides.update(extraction)
    cfg.save(paths=repo)
    return repo, cfg, pdf


@pytest.mark.parametrize(
    "extraction",
    [
        {"primary_provider": "mock", "primary_model": "mock-v1"},
        {"allow_fallback_models": False, "primary_provider": "mock", "primary_model": "mock-v1"},
    ],
)
def test_mock_run_never_builds_a_paid_provider(tmp_path: Path, monkeypatch, extraction: dict):
    repo, cfg, pdf = _repo_with_text_page(tmp_path, extraction)
    built: list[tuple[str, str]] = []

    def only_mock(name: str, model: str):
        built.append((name, model))
        if name != "mock":
            raise AssertionError(f"spend-free run tried to build paid provider {name}/{model}")
        return MockProvider(model=model)

    monkeypatch.setattr(pipeline, "build_provider", only_mock)
    run_dir = repo.run_dir("spend", "rehearsal", kind="experiment")
    envelope = pipeline.run_extraction_pipeline(cfg, pdf, run_dir, max_workers=1, cost_ceiling_usd=1.0, paths=repo)
    assert built == [("mock", "mock-v1")]
    # The vetoed mock page fails closed instead of being silently filled in by another model.
    assert envelope["pages"][0]["status"] == "fail_closed"
    assert "cost_ceiling" not in json.dumps(envelope["pages"][0]["provenance"])


def test_fallbacks_off_means_no_fallback_provider_is_built(tmp_path: Path, monkeypatch):
    repo, cfg, pdf = _repo_with_text_page(tmp_path, {"allow_fallback_models": False})
    built: list[str] = []

    def record(name: str, model: str):
        built.append(model)
        return MockProvider(model=model, responder=lambda _: {"blocks": []})

    monkeypatch.setattr(pipeline, "build_provider", record)
    run_dir = repo.run_dir("spend", "nofallback", kind="experiment")
    pipeline.run_extraction_pipeline(cfg, pdf, run_dir, max_workers=1, cost_ceiling_usd=1.0, paths=repo)
    assert "gemini-3.6-flash" not in built and "qwen3.7-flash" not in built


def test_only_gemini_readers_are_built_as_fallbacks(tmp_path: Path, monkeypatch):
    # D9: Qwen and DeepSeek may not supply text, so no non-Gemini rescue reader is ever built.
    repo, cfg, pdf = _repo_with_text_page(tmp_path, {})
    built: list[str] = []

    def record(name: str, model: str):
        built.append(f"{name}/{model}")
        prov = MockProvider(model=model, responder=lambda _: {"blocks": []})
        prov.name = "fake-gemini"  # not "mock", so the run is allowed to build fallbacks
        return prov

    monkeypatch.setattr(pipeline, "build_provider", record)
    run_dir = repo.run_dir("spend", "geminionly", kind="experiment")
    pipeline.run_extraction_pipeline(cfg, pdf, run_dir, max_workers=1, cost_ceiling_usd=1.0, paths=repo)
    assert "gemini/gemini-3.6-flash" in built
    assert all(entry.startswith("gemini/") for entry in built), built


def test_max_tokens_page_is_reread_by_the_same_reader_before_any_fallback(tmp_path: Path):
    from akshara.providers.base import ProviderError, ProviderErrorKind

    repo, cfg, pdf = _repo_with_text_page(tmp_path, {"max_output_tokens": 16384})
    line = "The Rájput chiefs of Rájputána paid tribute every year to the court."
    page = {
        "printed_folio": "1",
        "warning_codes": [],
        "blocks": [{"type": "body", "bbox": [80, 80, 900, 900], "text": "\n".join([line] * 30)}],
    }
    caps: list[int] = []

    def primary(req):
        caps.append(int(req.settings.get("max_output_tokens") or 0))
        if caps[-1] <= 16384:
            return ProviderError(ProviderErrorKind.MAX_TOKENS, "output cut at the token cap")
        return page

    rescued: list[str] = []
    reader = MockProvider(model="gemini-3.8-flash", responder=primary)
    reader.name = "fake-gemini"
    fallback = MockProvider(model="gemini-3.6-flash", responder=lambda req: rescued.append("used") or page)
    run_dir = repo.run_dir("spend", "maxtokens", kind="experiment")
    envelope = pipeline.run_extraction_pipeline(
        cfg,
        pdf,
        run_dir,
        max_workers=1,
        cost_ceiling_usd=1.0,
        paths=repo,
        primary_provider_override=reader,
        rescue_provider_override=fallback,
    )
    assert caps == [16384, 32768]
    assert rescued == []
    assert envelope["pages"][0]["status"] == "extracted"

    # Default (32,768 primary cap) must skip a redundant 32k retry and jump straight to 65,536
    repo2, cfg2, pdf2 = _repo_with_text_page(tmp_path / "default32k", {})
    caps_default: list[int] = []

    def primary_default(req):
        caps_default.append(int(req.settings.get("max_output_tokens") or 0))
        if caps_default[-1] <= 32768:
            return ProviderError(ProviderErrorKind.MAX_TOKENS, "output cut at 32k cap")
        return page

    rescued_default: list[str] = []
    reader2 = MockProvider(model="gemini-3.8-flash", responder=primary_default)
    reader2.name = "fake-gemini"
    fallback2 = MockProvider(model="gemini-3.6-flash", responder=lambda req: rescued_default.append("used") or page)
    run_dir2 = repo2.run_dir("spend", "maxtokens64k", kind="experiment")
    envelope2 = pipeline.run_extraction_pipeline(
        cfg2,
        pdf2,
        run_dir2,
        max_workers=1,
        cost_ceiling_usd=1.0,
        paths=repo2,
        primary_provider_override=reader2,
        rescue_provider_override=fallback2,
    )
    assert caps_default == [32768, 65536]
    assert rescued_default == []
    assert envelope2["pages"][0]["status"] == "extracted"


def test_blind_totals_strip_reading_is_saved_and_never_paid_for_twice(tmp_path: Path):
    from akshara.core.cost import CostLedger

    pdf = tmp_path / "t.pdf"
    doc = pymupdf.open()
    doc.new_page(width=595, height=842).insert_text((72, 400), "Total . . . 1,234 5,678")
    doc.save(pdf)
    total_row = {
        "block_id": "p0001-b0005",
        "type": "table_row",
        "table_role": "total",
        "bbox": [80, 450, 900, 500],
        "cells": [{"plain_text": "1,234"}, {"plain_text": "5,678"}],
    }
    calls: list[int] = []

    def reader(req):
        calls.append(1)
        return {
            "printed_folio": "1",
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [
                {
                    "type": "table_row",
                    "bbox": [0, 0, 1000, 1000],
                    "text": "1,234 | 5,678",
                    "cells": [{"text": "1,234"}, {"text": "5,678"}],
                }
            ],
        }

    kwargs = dict(
        provider=MockProvider(responder=reader),
        pdf_path=pdf,
        renders_dir=tmp_path,
        rotated_pages=set(),
        blocks_by_page={1: [total_row]},
        totals_strip_dir=tmp_path / "strips",
        system_prompt="sys",
        ledger=CostLedger(tmp_path / "ledger.jsonl", ceiling_usd=1.0),
    )
    (tmp_path / "strips").mkdir()
    assert pipeline._run_blind_totals_strip_checks(**kwargs) == []
    assert pipeline._run_blind_totals_strip_checks(**kwargs) == []
    assert calls == [1]

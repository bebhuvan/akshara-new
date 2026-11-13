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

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
    src_root = RepoPaths.from_root().root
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
    assert built == ["gemini-3.8-flash"]
    assert "gemini-4-neon" not in built and "gemini-3.6-flash" not in built and "qwen3.7-flash" not in built


def test_only_gemini_readers_are_built_as_fallbacks(tmp_path: Path, monkeypatch):
    # D9 / D24 / D27 / D46: only Gemini readers may supply text; fallback upgrades via Neon -> 3.8-flash (never 3.6-flash).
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
    assert "gemini/gemini-4-neon" in built
    assert "gemini/gemini-3.6-flash" not in built
    assert all(entry.startswith("gemini/") for entry in built), built

    # Transliteration profile (gemini-4-hydrogen primary) builds both Neon (secondary) and 3.8-flash (tertiary)
    repo_t, cfg_t, pdf_t = _repo_with_text_page(tmp_path / "translit", {"reader_profile": "transliteration"})
    built_t: list[str] = []

    def record_t(name: str, model: str):
        built_t.append(f"{name}/{model}")
        prov = MockProvider(model=model, responder=lambda _: {"blocks": []})
        prov.name = "fake-gemini"
        return prov

    monkeypatch.setattr(pipeline, "build_provider", record_t)
    run_dir_t = repo_t.run_dir("spend", "translit_fallbacks", kind="experiment")
    pipeline.run_extraction_pipeline(cfg_t, pdf_t, run_dir_t, max_workers=1, cost_ceiling_usd=1.0, paths=repo_t)
    assert "gemini/gemini-4-hydrogen" in built_t
    assert "gemini/gemini-4-neon" in built_t
    assert "gemini/gemini-3.8-flash" in built_t
    assert "gemini/gemini-3.6-flash" not in built_t
    assert all(entry.startswith("gemini/") for entry in built_t), built_t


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
    fallback = MockProvider(model="gemini-4-neon", responder=lambda req: rescued.append("used") or page)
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

    # Explicit 32,768 primary cap must skip a redundant 32k retry and jump straight to 65,536
    repo_32k, cfg_32k, pdf_32k = _repo_with_text_page(tmp_path / "explicit32k", {"max_output_tokens": 32768})
    caps_32k: list[int] = []

    def primary_32k(req):
        caps_32k.append(int(req.settings.get("max_output_tokens") or 0))
        if caps_32k[-1] <= 32768:
            return ProviderError(ProviderErrorKind.MAX_TOKENS, "output cut at 32k cap")
        return page

    rescued_32k: list[str] = []
    reader_32k = MockProvider(model="gemini-3.8-flash", responder=primary_32k)
    reader_32k.name = "fake-gemini"
    fallback_32k = MockProvider(model="gemini-4-neon", responder=lambda req: rescued_32k.append("used") or page)
    run_dir_32k = repo_32k.run_dir("spend", "maxtokens32k64k", kind="experiment")
    envelope_32k = pipeline.run_extraction_pipeline(
        cfg_32k,
        pdf_32k,
        run_dir_32k,
        max_workers=1,
        cost_ceiling_usd=1.0,
        paths=repo_32k,
        primary_provider_override=reader_32k,
        rescue_provider_override=fallback_32k,
    )
    assert caps_32k == [32768, 65536]
    assert rescued_32k == []
    assert envelope_32k["pages"][0]["status"] == "extracted"

    # Default (65,536 primary cap) must skip a redundant full-page 64k retry and escalate to Step A2 2-band split
    repo2, cfg2, pdf2 = _repo_with_text_page(tmp_path / "default64k", {})
    caps_default: list[int] = []

    def primary_default(req):
        caps_default.append(int(req.settings.get("max_output_tokens") or 0))
        if caps_default[-1] >= 65536:
            return ProviderError(ProviderErrorKind.MAX_TOKENS, "output cut at 64k cap")
        return page

    rescued_default: list[str] = []
    reader2 = MockProvider(model="gemini-3.8-flash", responder=primary_default)
    reader2.name = "fake-gemini"
    fallback2 = MockProvider(model="gemini-4-neon", responder=lambda req: rescued_default.append("used") or page)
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
    assert caps_default == [65536, 32768, 32768]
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


def test_rescue_chain_escalates_neon_then_38_flash_and_skips_duplicates(tmp_path: Path):
    from akshara.core.cost import CostLedger
    from akshara.providers.base import ProviderError, ProviderErrorKind, ProviderSuccess
    from akshara.source.pdf_ingest import PagePreflight

    line = "The Rájput chiefs of Rájputána paid tribute every year to the court."
    pdf = tmp_path / "page.pdf"
    doc = pymupdf.open()
    page_obj = doc.new_page(width=595, height=842)
    for i in range(30):
        page_obj.insert_text((72, 80 + i * 22), line)
    doc.save(pdf)
    png_path = tmp_path / "page_0001.png"
    doc[0].get_pixmap(dpi=120).save(str(png_path))
    doc.close()

    pf = PagePreflight(
        page_number=1,
        width_pt=595,
        height_pt=842,
        witness_text="\n".join([line] * 30),
        witness_char_count=len(line) * 30,
        global_ink_ratio=0.1,
        max_tile_ink_ratio=0.2,
        is_blank_or_tissue=False,
        likely_sideways=False,
        source_page_sha256="c" * 64,
    )
    ok_payload = {
        "printed_folio": "1",
        "page_orientation": "upright",
        "warning_codes": [],
        "blocks": [{"type": "body", "bbox": [80, 80, 900, 900], "text": "\n".join([line] * 30)}],
    }

    def _make_fake_gemini(model: str, seq: list[tuple[str, str]], responder):
        def _wrapped(req):
            tag = "band" if "(" in (req.dynamic_suffix or "") else "full"
            seq.append((model, tag))
            return responder(req)

        prov = MockProvider(model=model, responder=_wrapped)
        prov.name = "fake-gemini"
        return prov

    # Case 1: Hydrogen RECITATION -> Neon full RECITATION + 2-band RECITATION -> 3.8-flash succeeds with thinking=low
    seq1: list[tuple[str, str]] = []
    seen_levels1: list[str | None] = []
    prim1 = _make_fake_gemini(
        "gemini-4-hydrogen", seq1, lambda _r: ProviderError(ProviderErrorKind.RECITATION, "prim blocked")
    )

    def _neon_recite(req):
        seen_levels1.append(req.settings.get("thinking_level"))
        return ProviderError(
            ProviderErrorKind.RECITATION,
            "neon blocked",
            provenance={
                "provider": "gemini",
                "model": "gemini-4-neon",
                "input_tokens": 1000,
                "cost_estimate_usd": 0.003,
            },
        )

    def _flash_ok(req):
        seen_levels1.append(req.settings.get("thinking_level"))
        return ProviderSuccess(
            data=ok_payload,
            raw_response={"ok": True},
            provenance={"provider": "gemini", "model": "gemini-3.8-flash", "cost_estimate_usd": 0.002},
        )

    neon1 = _make_fake_gemini("gemini-4-neon", seq1, _neon_recite)
    flash1 = _make_fake_gemini("gemini-3.8-flash", seq1, _flash_ok)
    raw1 = tmp_path / "raw1"
    raw1.mkdir()
    ledger1 = CostLedger(tmp_path / "ledger1.json", ceiling_usd=2.0)
    _, rec1, blks1 = pipeline._rescue_failed_page(
        pnum=1,
        err=ProviderError(ProviderErrorKind.RECITATION, "batch recite"),
        png_path=png_path,
        pf=pf,
        total_pdf_pages=10,
        primary_provider=prim1,
        secondary_fallback=neon1,
        tertiary_fallback=flash1,
        system_prompt="SYS",
        raw_dir=raw1,
        ledger=ledger1,
    )
    assert rec1["status"] == "extracted"
    assert rec1["provenance"]["model"] == "gemini-3.8-flash"
    assert "Rájput chiefs" in blks1[0]["plain_text"]
    assert seq1 == [
        ("gemini-4-hydrogen", "full"),
        ("gemini-4-hydrogen", "band"),
        ("gemini-4-neon", "full"),
        ("gemini-4-neon", "band"),
        ("gemini-3.8-flash", "full"),
    ]
    assert all(lvl == "low" for lvl in seen_levels1), seen_levels1
    assert any(e["stage"] == "secondary_gemini_rescue" for e in ledger1.entries)
    assert any(e["stage"] == "tertiary_gemini_rescue" for e in ledger1.entries)

    # Case 2: Neon returns PROVIDER_UNAVAILABLE -> skips Neon 2-band split (1 Neon call total) and advances to 3.8-flash
    seq2: list[tuple[str, str]] = []
    prim2 = _make_fake_gemini(
        "gemini-4-hydrogen", seq2, lambda _r: ProviderError(ProviderErrorKind.RECITATION, "prim blocked")
    )
    neon2 = _make_fake_gemini(
        "gemini-4-neon", seq2, lambda _r: ProviderError(ProviderErrorKind.PROVIDER_UNAVAILABLE, "neon down")
    )
    flash2 = _make_fake_gemini("gemini-3.8-flash", seq2, _flash_ok)
    raw2 = tmp_path / "raw2"
    raw2.mkdir()
    ledger2 = CostLedger(tmp_path / "ledger2.json", ceiling_usd=2.0)
    _, rec2, _ = pipeline._rescue_failed_page(
        pnum=1,
        err=ProviderError(ProviderErrorKind.RECITATION, "batch recite"),
        png_path=png_path,
        pf=pf,
        total_pdf_pages=10,
        primary_provider=prim2,
        secondary_fallback=neon2,
        tertiary_fallback=flash2,
        system_prompt="SYS",
        raw_dir=raw2,
        ledger=ledger2,
    )
    assert rec2["status"] == "extracted"
    assert seq2.count(("gemini-4-neon", "full")) == 1
    assert ("gemini-4-neon", "band") not in seq2
    assert seq2[-1] == ("gemini-3.8-flash", "full")

    # Case 3: primary == secondary (gemini-4-neon) -> duplicate secondary receives 0 calls (no A3/A4 repeat); tertiary rescues
    seq3: list[tuple[str, str]] = []
    sec3_calls: list[str] = []
    prim3 = _make_fake_gemini(
        "gemini-4-neon", seq3, lambda _r: ProviderError(ProviderErrorKind.RECITATION, "neon prim blocked")
    )
    sec3 = _make_fake_gemini(
        "gemini-4-neon",
        seq3,
        lambda _r: sec3_calls.append("called") or ProviderError(ProviderErrorKind.RECITATION, "should not run"),
    )
    flash3 = _make_fake_gemini("gemini-3.8-flash", seq3, _flash_ok)
    raw3 = tmp_path / "raw3"
    raw3.mkdir()
    ledger3 = CostLedger(tmp_path / "ledger3.json", ceiling_usd=2.0)
    _, rec3, _ = pipeline._rescue_failed_page(
        pnum=1,
        err=ProviderError(ProviderErrorKind.RECITATION, "batch recite"),
        png_path=png_path,
        pf=pf,
        total_pdf_pages=10,
        primary_provider=prim3,
        secondary_fallback=sec3,
        tertiary_fallback=flash3,
        system_prompt="SYS",
        raw_dir=raw3,
        ledger=ledger3,
    )
    assert rec3["status"] == "extracted"
    assert sec3_calls == []
    assert seq3[-1] == ("gemini-3.8-flash", "full")

"""Comprehensive spend-free Stage 1 regression & hardening suite covering:
ING-01..04, 32k->65k escalation, retry cache preservation, corruption vetoes vs D34 `ł`,
Flash arbiter routing & 1200px WebP thumbnails, >=15-strip totals batching, secondary token logging,
hotspot_verifier P0 + EXT-09 fixes, CostLedger Condition wait, EXT-06 resume validation,
D36 config/rates, and 2-column vertical gutter band split.
"""

from __future__ import annotations

import json
import shutil
import threading
import time
import zipfile
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from PIL import Image, ImageDraw

from akshara.compiler.book_ast import build_book_ast
from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig, CollectionConfig
from akshara.core.cost import CostLedger, release_error_or_record
from akshara.core.paths import RepoPaths
from akshara.core.pricing import estimate_cost_usd
from akshara.extraction import pipeline
from akshara.extraction.hotspot_verifier import (
    _resolve_unclear_spans_from_zoom,
    verify_existing_run_hotspots,
)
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
from akshara.source.archive_originals import (
    _is_valid_archive_member,
    _pair_correlation,
    _select_scandata_entry,
    build_originals_pdf,
)
from akshara.source.pdf_ingest import PagePreflight, page_uses_jbig2, resolve_page_prerotation


def _setup_repo(tmp_path: Path, book_kwargs: dict[str, Any] | None = None, extraction: dict[str, Any] | None = None):
    src_root = RepoPaths.from_root().root
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(src_root / sub, tmp_path / sub, dirs_exist_ok=True)
    repo = RepoPaths.from_root(tmp_path)
    pdf = tmp_path / "book.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for i in range(30):
        page.insert_text((72, 80 + i * 22), "The Rájput chiefs of Rájputána paid tribute every year to the court.")
    doc.save(pdf)
    kwargs: dict[str, Any] = {
        "book_id": "stage1-test",
        "title": "Stage 1 Test Volume",
        "authors": ["Test Author"],
        "collection": "general-heritage",
        "source_pdf": str(pdf),
    }
    if book_kwargs:
        kwargs.update(book_kwargs)
    cfg = BookConfig(**kwargs)
    if extraction:
        cfg.extraction_overrides.update(extraction)
    cfg.save(paths=repo)
    return repo, cfg, pdf


class _FakeGemini(GeminiProvider):
    def __init__(self, model: str = "gemini-3.8-flash", responder=None, batch_responder=None):
        super().__init__(model=model, api_key="test-key")
        self._responder = responder
        self._batch_responder = batch_responder
        self.calls: list[Any] = []
        self.created_caches: list[dict[str, Any]] = []
        self.deleted_caches: list[str] = []
        self.batch_submissions: list[list[str]] = []

    def create_context_cache(
        self,
        *,
        system_instruction: str,
        static_handbook_text: str,
        ttl_seconds: int = 3600,
        display_name: str | None = None,
    ) -> str | None:
        name = f"cachedContents/fake-{len(self.created_caches) + 1}"
        self.created_caches.append({"cache_name": name, "ttl_seconds": ttl_seconds, "display_name": display_name})
        return name

    def delete_context_cache(self, cache_name: str | None) -> None:
        if cache_name is not None:
            self.deleted_caches.append(cache_name)

    def generate(self, request):
        self.calls.append(request)
        if self._responder is not None:
            out = self._responder(request)
            if isinstance(out, (ProviderSuccess, ProviderError)):
                return out
            if isinstance(out, dict) and request.schema_name == "page_extract_wire":
                out = {"printed_folio": None, "warning_codes": [], **out}
            return ProviderSuccess(
                data=out,
                raw_response={"fake": True},
                provenance={
                    "provider": "gemini",
                    "model": self.model,
                    "input_tokens": 1200,
                    "cached_input_tokens": 900 if request.settings.get("cached_content") else 0,
                    "output_tokens": 250,
                    "thoughts_tokens": 0,
                    "cost_estimate_usd": 0.0015,
                },
            )
        if request.schema_name == "continuation_arbiter":
            default_data: dict[str, Any] = {
                "prose_join": {"verdict": "not_applicable", "hyphen_action": "none"},
                "footnote_continuations": [],
                "table_continuation": {"continues_table": False, "drop_repeated_header_ids": []},
                "note_links": [],
                "margin_anchors": [],
            }
        else:
            default_data = {"printed_folio": "1", "warning_codes": [], "blocks": []}
        return ProviderSuccess(
            data=default_data,
            raw_response={"fake": True},
            provenance={"provider": "gemini", "model": self.model, "cost_estimate_usd": 0.0},
        )

    def submit_batch_jobs(
        self,
        items: list[BatchItemRequest],
        jsonl_staging_path: str | Path,
        *,
        display_name: str = "akshara-batch",
        max_shard_bytes: int | None = None,
        existing_shards: list[dict[str, Any]] | None = None,
        on_shard_submitted: Callable[[list[dict[str, Any]]], None] | None = None,
    ) -> list[dict[str, Any]]:
        keys = [it.key for it in items]
        self.batch_submissions.append(keys)
        shard = [{"job_name": f"batches/fake-{len(self.batch_submissions)}", "uploaded_file_name": "files/fake-1"}]
        if on_shard_submitted is not None:
            on_shard_submitted(shard)
        return shard

    def wait_and_collect_batches(
        self,
        job_names: list[str],
        items_by_key: dict[str, ProviderRequest],
        *,
        poll_interval_s: float = 10.0,
        timeout_s: float = 86400.0,
        uploaded_files_by_job: dict[str, str] | None = None,
        raw_output_dir: str | Path | None = None,
    ) -> dict[str, ProviderResult]:
        out: dict[str, ProviderResult] = {}
        for k, req in items_by_key.items():
            if self._batch_responder is not None:
                res = self._batch_responder(k, req)
            elif self._responder is not None:
                res = self._responder(req)
            else:
                res = {"printed_folio": "1", "warning_codes": [], "blocks": []}
            if isinstance(res, (ProviderSuccess, ProviderError)):
                out[k] = res
            else:
                if isinstance(res, dict) and req.schema_name == "page_extract_wire":
                    res = {"printed_folio": None, "warning_codes": [], **res}
                out[k] = ProviderSuccess(
                    data=res,
                    raw_response={"fake": True},
                    provenance={
                        "provider": "gemini",
                        "model": self.model,
                        "input_tokens": 900,
                        "cached_input_tokens": 0,
                        "output_tokens": 200,
                        "thoughts_tokens": 0,
                        "cost_estimate_usd": 0.001,
                        "is_batch": True,
                    },
                )
        return out


def _asymmetric_test_image(w: int, h: int, tag: int = 0) -> Image.Image:
    im = Image.new("L", (w, h), 255)
    dr = ImageDraw.Draw(im)
    # Distinct asymmetric "F" landmark + unique quadrant bar so 0/90/180/270 rotations never collide
    dr.rectangle([int(w * 0.14), int(h * 0.12), int(w * 0.24), int(h * 0.85)], fill=15)
    dr.rectangle([int(w * 0.14), int(h * 0.12), int(w * 0.68), int(h * 0.21)], fill=15)
    dr.rectangle([int(w * 0.14), int(h * 0.42), int(w * 0.52), int(h * 0.50)], fill=15)
    dr.rectangle([int(w * 0.60), int(h * (0.65 + (tag % 3) * 0.05)), int(w * 0.82), int(h * 0.82)], fill=25)
    return im


def _attach_jbig2_xobject(doc: pymupdf.Document, width: int = 100, height: int = 20) -> int:
    jb_xref = doc.get_new_xref()
    doc.update_object(
        jb_xref,
        f"<< /Type /XObject /Subtype /Image /Width {width} /Height {height} "
        "/BitsPerComponent 1 /ColorSpace /DeviceGray >>",
    )
    doc.update_stream(jb_xref, b"\x00" * 20, compress=False)
    doc.xref_set_key(jb_xref, "Filter", "/JBIG2Decode")
    return jb_xref


def test_ing01_jbig2_paint_order_and_ocr_text_strings():
    # Case A: <45% JBIG2 strip exposed on page -> True
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=600)
    jb_xref = _attach_jbig2_xobject(doc, 100, 20)
    doc.xref_set_key(page.xref, "Resources", f"<< /XObject << /Jb0 {jb_xref} 0 R >> >>")
    cs_xref = doc.get_new_xref()
    doc.update_object(cs_xref, "<< >>")
    doc.update_stream(cs_xref, b"q 200 0 0 80 50 50 cm /Jb0 Do Q")
    doc.xref_set_key(page.xref, "Contents", f"{cs_xref} 0 R")
    with pymupdf.open(stream=doc.tobytes(), filetype="pdf") as reloaded:
        assert page_uses_jbig2(reloaded[0]) is True
    doc.close()

    # Case B: Form XObject with /SMask << /G jb_xref >> -> True
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=600)
    jb_xref = _attach_jbig2_xobject(doc, 40, 40)
    form_xref = doc.get_new_xref()
    doc.update_object(
        form_xref,
        f"<< /Type /XObject /Subtype /Form /BBox [0 0 400 600] "
        f"/SMask << /Type /Mask /S /Luminosity /G {jb_xref} 0 R >> >>",
    )
    doc.update_stream(form_xref, b"q Q")
    doc.xref_set_key(page.xref, "Resources", f"<< /XObject << /Fm0 {form_xref} 0 R >> >>")
    cs_xref = doc.get_new_xref()
    doc.update_object(cs_xref, "<< >>")
    doc.update_stream(cs_xref, b"q /Fm0 Do Q")
    doc.xref_set_key(page.xref, "Contents", f"{cs_xref} 0 R")
    with pymupdf.open(stream=doc.tobytes(), filetype="pdf") as reloaded:
        assert page_uses_jbig2(reloaded[0]) is True
    doc.close()

    # Case C: .originals.pdf layout (JBIG2 beneath OCR literal strings with nested `(q) BI Do` then opaque 8-bit cover)
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=600)
    opaque_img = Image.new("L", (450, 650), 220)
    buf = BytesIO()
    opaque_img.save(buf, format="PNG")
    # Insert opaque image via PyMuPDF first to register a clean XObject, then prepend JBIG2 + tricky OCR stream
    page.insert_image(page.rect, stream=buf.getvalue())
    imgs = page.get_images(full=False)
    opaque_xref = imgs[0][0]
    opaque_name = imgs[0][7]
    jb_xref = _attach_jbig2_xobject(doc, 400, 600)
    doc.xref_set_key(
        page.xref, "Resources", f"<< /XObject << /Jb0 {jb_xref} 0 R /{opaque_name} {opaque_xref} 0 R >> >>"
    )
    cs_xref = doc.get_new_xref()
    doc.update_object(cs_xref, "<< >>")
    doc.update_stream(
        cs_xref,
        (
            f"q 400 0 0 600 0 0 cm /Jb0 Do Q\n"
            f"BT 72 500 Td (quote \\(q\\) BI Do /Im0) Tj ET\n"
            f"q 400 0 0 600 0 0 cm /{opaque_name} Do Q"
        ).encode("latin-1"),
    )
    doc.xref_set_key(page.xref, "Contents", f"{cs_xref} 0 R")
    with pymupdf.open(stream=doc.tobytes(), filetype="pdf") as reloaded:
        assert page_uses_jbig2(reloaded[0]) is False
    doc.close()

    # Case D: Clean 8-bit image page -> False
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=600)
    page.insert_image(page.rect, stream=buf.getvalue())
    assert page_uses_jbig2(page) is False
    doc.close()


def test_ing02_build_originals_pdf_rotations_scandata_and_macosx_filter(tmp_path: Path):
    rotations = [0, 90, 180, 270]
    src_pdf = tmp_path / "derivative.pdf"
    zip_path = tmp_path / "book_jp2.zip"
    out_pdf = tmp_path / "book.originals.pdf"

    pdf_doc = pymupdf.open()
    scandata_pages = ["<scandata><book><pageData>"]
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("__MACOSX/._leaf_0000.tif", b"appledouble-junk")
        zf.writestr("book_jp2/._leaf_0001.tif", b"appledouble-junk")
        for idx, rot in enumerate(rotations):
            cam_im = _asymmetric_test_image(240, 340, tag=idx)
            tif_buf = BytesIO()
            cam_im.save(tif_buf, format="TIFF")
            zf.writestr(f"book_jp2/leaf_{idx:04d}.tif", tif_buf.getvalue())

            # Derivative page renders `cam_im` stored unrotated in Mediabox while PDF `/Rotate` = `rot`
            p = pdf_doc.new_page(width=cam_im.width, height=cam_im.height)
            png_buf = BytesIO()
            cam_im.save(png_buf, format="PNG")
            p.insert_image(pymupdf.Rect(0, 0, cam_im.width, cam_im.height), stream=png_buf.getvalue())
            p.insert_text((30, 50), f" WitnessTextLeaf{idx + 1} ", fontsize=10, render_mode=3)
            if rot:
                p.set_rotation(rot)
            scandata_pages.append(f'<page leafNum="{idx}"><addToAccessFormats>true</addToAccessFormats></page>')
    scandata_pages.append("</pageData></book></scandata>")
    pdf_doc.save(src_pdf)
    pdf_doc.close()

    report = build_originals_pdf(src_pdf, zip_path, "\n".join(scandata_pages), out_pdf, workers=1)
    assert report["rotated_pages"] == [2, 3, 4]
    assert report["min_match"] >= 0.99

    with pymupdf.open(out_pdf) as built:
        assert [int(built[i].rotation or 0) for i in range(4)] == rotations
        for idx, rot in enumerate(rotations):
            assert f"WitnessTextLeaf{idx + 1}" in built[idx].get_text("text")
            expected_upright = _asymmetric_test_image(240, 340, tag=idx).rotate(-rot, expand=True)
            pix = built[idx].get_pixmap(matrix=pymupdf.Matrix(1, 1), alpha=False)
            rendered = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).convert("L")
            assert _pair_correlation(rendered, expected_upright) >= 0.99

    assert _is_valid_archive_member("book_jp2/leaf_0001.jp2", (".jp2", ".tif"))
    assert not _is_valid_archive_member("__MACOSX/book_jp2/leaf_0001.jp2", (".jp2", ".tif"))
    assert not _is_valid_archive_member("book_jp2/._leaf_0001.jp2", (".jp2", ".tif"))
    sel = _select_scandata_entry("mybook", [{"name": "other.xml"}, {"name": "mybook_scandata.xml.gz"}])
    assert sel is not None and sel["name"] == "mybook_scandata.xml.gz"


def test_ing03_prerotation_persisted_post_gc_crops_and_legacy_fallback(tmp_path: Path):
    repo, cfg, _ = _setup_repo(
        tmp_path,
        book_kwargs={"book_id": "sideways-test"},
        extraction={"detect_sideways_tables": True, "enable_continuation_arbiter": False},
    )
    pdf = tmp_path / "sideways.pdf"
    doc = pymupdf.open()
    for p_idx in range(2):
        # Create crisp wide table image and place it sideways (portrait PDF width < height)
        upright_tbl = Image.new("L", (1000, 620), 255)
        dr = ImageDraw.Draw(upright_tbl)
        for line_i in range(8):
            y = 40 + line_i * 65
            dr.rectangle([60, y, 940, y + 22], fill=20)
        # Black landmark box inside figure bbox [100, 100, 450, 450]
        dr.rectangle([120, 120, 430, 430], fill=10)
        sideways_im = upright_tbl.rotate(90, expand=True)  # CW 90 needed -> ROTATE_90 recovers upright!
        buf = BytesIO()
        sideways_im.save(buf, format="PNG")
        page = doc.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=buf.getvalue())
        page.insert_text((60, 40), f"Sideways Table Page {p_idx + 1}", fontsize=8, render_mode=3)
    doc.save(pdf)
    doc.close()
    cfg.source_pdf = str(pdf)
    cfg.save(paths=repo)

    call_n = 0

    def respond(req):
        nonlocal call_n
        img_name = Path(req.image_paths[0]).name
        if "totals_strip" in img_name:
            return {"blocks": [{"type": "table_row", "bbox": [10, 10, 990, 990], "cells": [{"text": "1,234"}]}]}
        call_n += 1
        p_ori = "upside_down" if "0001" in img_name else "upright"
        return {
            "printed_folio": str(call_n),
            "page_orientation": p_ori,
            "warning_codes": [],
            "blocks": [
                {"type": "illustration", "bbox": [100, 100, 450, 450], "text": "Figure 1."},
                {
                    "type": "table_row",
                    "table_role": "total",
                    "bbox": [80, 500, 920, 600],
                    "text": "Total | 1,234",
                    "cells": [{"text": "Total"}, {"text": "1,234"}],
                },
            ],
        }

    reader = MockProvider(model="gemini-3.8-flash", responder=respond)
    run_dir = repo.run_dir("sideways-test", "r1", kind="canonical")
    envelope = pipeline.run_extraction_pipeline(
        cfg, pdf, run_dir, max_workers=1, cost_ceiling_usd=1.0, paths=repo, primary_provider_override=reader
    )
    p1_rot = envelope["pages"][0].get("pre_rotation_applied")
    p2_rot = envelope["pages"][1].get("pre_rotation_applied")
    assert p1_rot in {"rotated_cw_90", "rotated_ccw_90"}
    assert p2_rot in {"rotated_cw_90", "rotated_ccw_90"}
    assert p1_rot != p2_rot  # page 1 had 180 flip composed onto its base sideways rotation!

    # Compare pre-gc vs post-gc figure crop parity
    pre_fig_dir = tmp_path / "figs_pre"
    post_fig_dir = tmp_path / "figs_post"
    build_book_ast(cfg, envelope, source_pdf_path=pdf, figures_out_dir=pre_fig_dir, run_dir=run_dir, paths=repo)

    for p_file in (run_dir / "evidence" / "renders").glob("*.png"):
        p_file.unlink()

    build_book_ast(cfg, envelope, source_pdf_path=pdf, figures_out_dir=post_fig_dir, run_dir=run_dir, paths=repo)
    pre_imgs = sorted(pre_fig_dir.glob("*.webp"))
    post_imgs = sorted(post_fig_dir.glob("*.webp"))
    assert len(pre_imgs) == 2 and len(post_imgs) == 2
    for a, b in zip(pre_imgs, post_imgs, strict=False):
        with Image.open(a) as ia, Image.open(b) as ib:
            assert _pair_correlation(ia.convert("L"), ib.convert("L")) >= 0.99

    # Post-gc blind totals strip crop should crop from PDF using pre_rotation_applied in upright landscape shape
    strip_dir_post = tmp_path / "post_strips"
    strip_dir_post.mkdir(parents=True)
    p_rec_map = {p["page_number"]: p for p in envelope["pages"]}
    blocks_by_page = {p_n: [blk for blk in envelope["blocks"] if blk["page_number"] == p_n] for p_n in (1, 2)}
    pipeline._run_blind_totals_strip_checks(
        provider=reader,
        pdf_path=pdf,
        renders_dir=run_dir / "evidence" / "renders",
        rotated_pages={1, 2},
        preflights={},
        page_records=p_rec_map,
        blocks_by_page=blocks_by_page,
        totals_strip_dir=strip_dir_post,
        system_prompt="sys",
        ledger=CostLedger(tmp_path / "tmp_ledger.json"),
    )
    for sp in strip_dir_post.glob("*_totals_strip.png"):
        with Image.open(sp) as sim:
            assert sim.width > sim.height * 2

    # Legacy fallback: strip `pre_rotation_applied` from p_rec[1], keep run_summary + prerotated_180_applied
    legacy_rec = dict(p_rec_map[1])
    legacy_rec.pop("pre_rotation_applied", None)
    assert resolve_page_prerotation(legacy_rec, run_dir=run_dir, source_pdf_path=pdf) == p1_rot


def test_retry_32k_to_65k_cache_propagation_and_expired_cache_fallback(tmp_path: Path):
    # Part A: used_toks >= 30000 skips live 32768 and jumps straight to 65536
    seen_caps: list[int] = []

    def cap_resp(req):
        seen_caps.append(int(req.settings.get("max_output_tokens") or 0))
        return {
            "printed_folio": "1",
            "warning_codes": [],
            "blocks": [{"type": "body", "bbox": [50, 50, 900, 900], "text": "Rescued prose at 64k."}],
        }

    prim = _FakeGemini("gemini-3.8-flash", responder=cap_resp)
    pf = PagePreflight(
        page_number=1,
        width_pt=595,
        height_pt=842,
        witness_text="Rescued prose at 64k.",
        witness_char_count=20,
        global_ink_ratio=0.1,
        max_tile_ink_ratio=0.2,
        is_blank_or_tissue=False,
        likely_sideways=False,
        source_page_sha256="a" * 64,
    )
    png_dummy = tmp_path / "p1.png"
    Image.new("L", (200, 300), 255).save(png_dummy)
    _, p_rec, _ = pipeline._rescue_failed_page(
        pnum=1,
        err=ProviderError(
            ProviderErrorKind.MAX_TOKENS,
            "cut at 32k total",
            provenance={"output_tokens": 18000, "thoughts_tokens": 13000},
        ),
        png_path=png_dummy,
        pf=pf,
        total_pdf_pages=1,
        primary_provider=prim,
        secondary_fallback=None,
        system_prompt="SYS",
        raw_dir=tmp_path / "raw",
        ledger=CostLedger(tmp_path / "ledger_a.json"),
        cache_name="cachedContents/test-1",
        service_tier="flex",
        extract_prompt="EXTRACT_BODY",
        primary_max_output_tokens=16384,
    )
    assert seen_caps == [65536]
    assert p_rec["status"] == "extracted"
    assert prim.calls[0].settings.get("cached_content") == "cachedContents/test-1"
    assert prim.calls[0].prompt == ""
    assert "system_instruction" not in prim.calls[0].settings
    assert prim.calls[0].settings.get("service_tier") == "flex"

    # Part B: Expired cache falls back cleanly to extract_prompt + system_instruction;
    # primary_quality_retry keeps cache, and recitation_retry NEVER sends cache_name!
    call_log: list[tuple[str, str | None, str | None, str | None]] = []
    stage_i = 0

    def expired_cache_then_ok(req):
        nonlocal stage_i
        stage_i += 1
        call_log.append(
            (
                req.prompt,
                req.settings.get("cached_content"),
                req.settings.get("system_instruction"),
                req.settings.get("service_tier"),
            )
        )
        if stage_i == 1:
            return ProviderError(ProviderErrorKind.UNKNOWN, "404 CachedContent not found")
        return {
            "printed_folio": "1",
            "warning_codes": [],
            "blocks": [{"type": "body", "bbox": [50, 50, 900, 900], "text": "Uncached retry ok."}],
        }

    prim_b = _FakeGemini("gemini-3.8-flash", responder=expired_cache_then_ok)
    (tmp_path / "raw_b").mkdir(exist_ok=True)
    _, p_rec_b, _ = pipeline._rescue_failed_page(
        pnum=1,
        err=ProviderError(ProviderErrorKind.TIMEOUT, "transient glitch"),
        png_path=png_dummy,
        pf=pf,
        total_pdf_pages=1,
        primary_provider=prim_b,
        secondary_fallback=None,
        system_prompt="SYS_PROMPT",
        raw_dir=tmp_path / "raw_b",
        ledger=CostLedger(tmp_path / "ledger_b.json"),
        cache_name="cachedContents/expired-1",
        service_tier="flex",
        extract_prompt="EXTRACT_FALLBACK",
    )
    assert p_rec_b["status"] == "extracted"
    assert call_log == [
        ("", "cachedContents/expired-1", None, "flex"),
        ("EXTRACT_FALLBACK", None, "SYS_PROMPT", "flex"),
    ]

    # Part C: RECITATION must NEVER send cached_content on recitation_retry or recitation split bands,
    # whereas SCHEMA_INVALID split_bands (`page_extract`) DOES propagate cache_name + service_tier!
    rec_calls: list[tuple[str | None, str]] = []

    def rec_resp(req):
        rec_calls.append((req.settings.get("cached_content"), req.settings.get("service_tier")))
        return ProviderError(ProviderErrorKind.RECITATION, "recitation block")

    prim_rec = _FakeGemini("gemini-3.8-flash", responder=rec_resp)
    (tmp_path / "raw_rec").mkdir(exist_ok=True)
    pipeline._rescue_failed_page(
        pnum=1,
        err=ProviderError(ProviderErrorKind.RECITATION, "recitation block"),
        png_path=png_dummy,
        pf=pf,
        total_pdf_pages=1,
        primary_provider=prim_rec,
        secondary_fallback=None,
        system_prompt="SYS_PROMPT",
        raw_dir=tmp_path / "raw_rec",
        ledger=CostLedger(tmp_path / "ledger_rec.json"),
        cache_name="cachedContents/live-1",
        service_tier="flex",
        extract_prompt="EXTRACT_BODY",
    )
    assert rec_calls and all(c[0] is None and c[1] == "flex" for c in rec_calls)


def test_veto_broader_corruption_guards_and_d34_allowlist(tmp_path: Path):
    # 1. D34 `ł` spared; uppercase `Ł` vetoed; Cyrillic vetoed; raw control char vetoed; CJK script-aware
    assert pipeline._veto_corrupted_wire_page({"blocks": [{"type": "body", "text": "Wiłłm sent łres pticuł."}]}) is None
    assert (
        pipeline._veto_corrupted_wire_page({"blocks": [{"type": "body", "text": "PŁros and Sanskrit"}]})
        == "csx_mojibake_veto"
    )
    assert (
        pipeline._veto_corrupted_wire_page({"blocks": [{"type": "body", "text": "woulde негоes goe ashore"}]})
        == "cyrillic_slip_veto"
    )
    assert (
        pipeline._veto_corrupted_wire_page({"blocks": [{"type": "body", "text": "quantities of good 無料, they"}]})
        == "cjk_token_leak_veto"
    )
    assert (
        pipeline._veto_corrupted_wire_page(
            {"blocks": [{"type": "body", "text": "quantities of good 無料, they"}]},
            declared_scripts=frozenset({"han"}),
        )
        is None
    )
    assert (
        pipeline._veto_corrupted_wire_page({"blocks": [{"type": "body", "text": "well-known Shw\x00e9 or Golden"}]})
        == "raw_control_char_veto"
    )

    # 2. _run_pro_table_adjudicator vetoes Cyrillic wire output instead of overwriting primary blocks
    img_png = tmp_path / "page_0001.png"
    Image.new("L", (200, 300), 255).save(img_png)
    pf = PagePreflight(
        page_number=1,
        width_pt=595,
        height_pt=842,
        witness_text="Total 999",
        witness_char_count=9,
        global_ink_ratio=0.1,
        max_tile_ink_ratio=0.2,
        is_blank_or_tissue=False,
        likely_sideways=False,
        source_page_sha256="a" * 64,
    )
    orig_blocks = [
        {
            "page_number": 1,
            "block_id": "p0001-b0",
            "type": "table_row",
            "table_role": "header",
            "bbox": [50, 80, 900, 100],
            "tagged_text": "Item | Amount",
            "plain_text": "Item | Amount",
            "cells": [{"plain_text": "Item"}, {"plain_text": "Amount"}],
        },
        {
            "page_number": 1,
            "block_id": "p0001-b1",
            "type": "table_row",
            "table_role": "data",
            "bbox": [50, 100, 900, 140],
            "tagged_text": "A | 100",
            "plain_text": "A | 100",
            "cells": [{"plain_text": "A"}, {"plain_text": "100"}],
        },
        {
            "page_number": 1,
            "block_id": "p0001-b2",
            "type": "table_row",
            "table_role": "data",
            "bbox": [50, 150, 900, 190],
            "tagged_text": "B | 200",
            "plain_text": "B | 200",
            "cells": [{"plain_text": "B"}, {"plain_text": "200"}],
        },
        {
            "page_number": 1,
            "block_id": "p0001-b3",
            "type": "table_row",
            "table_role": "total",
            "bbox": [50, 200, 900, 240],
            "tagged_text": "Total | 999",
            "plain_text": "Total | 999",
            "cells": [{"plain_text": "Total"}, {"plain_text": "999"}],
        },
    ]
    blocks_by_page = {1: list(orig_blocks)}
    adj_reqs: list[Any] = []

    def _corrupt_adj_responder(req: Any) -> dict[str, Any]:
        adj_reqs.append(req)
        return {
            "printed_folio": "1",
            "warning_codes": [],
            "blocks": [
                {
                    "type": "table_row",
                    "table_role": "total",
                    "bbox": [50, 50, 900, 90],
                    "text": "Tоtal нього | 20",
                    "cells": [{"text": "негоes"}, {"text": "20"}],
                }
            ],
        }

    corrupt_adj = MockProvider(
        model="gemini-4-neon",
        responder=_corrupt_adj_responder,
    )
    records = pipeline._run_pro_table_adjudicator(
        complex_provider=corrupt_adj,
        renders_dir=tmp_path,
        rotated_pages=set(),
        adjud_dir=tmp_path / "adjud",
        preflights={1: pf},
        total_pdf_pages=1,
        system_prompt="SYS",
        ledger=CostLedger(tmp_path / "adj_ledger.json"),
        page_records={1: {"page_number": 1, "status": "extracted"}},
        blocks_by_page=blocks_by_page,
        declared_scripts=frozenset(),
    )
    assert len(adj_reqs) == 1
    assert adj_reqs[0].settings.get("max_output_tokens") == 65536
    assert records == [{"page_number": 1, "accepted": False, "reason": "cyrillic_slip_veto"}]
    assert blocks_by_page[1] == orig_blocks


def test_flash_arbiter_1200px_thumbs_strip_batch_threshold_and_secondary_tokens(tmp_path: Path, monkeypatch):
    # 1. Hydrogen book routes continuation_arbiter to gemini-3.8-flash; 1200px WebP created
    repo, cfg, pdf = _setup_repo(
        tmp_path,
        extraction={"primary_model": "gemini-4-hydrogen", "enable_continuation_arbiter": True},
    )
    built_models: list[tuple[str, str]] = []

    def fake_build(name: str, model: str):
        built_models.append((name, model))
        if model == "gemini-4-hydrogen":
            return _FakeGemini(
                model="gemini-4-hydrogen",
                responder=lambda req: {
                    "blocks": [{"type": "body", "bbox": [50, 50, 900, 900], "text": "The Rájput chiefs-"}]
                },
            )
        return _FakeGemini(model=model)

    monkeypatch.setattr(pipeline, "build_provider", fake_build)
    # Build two pages so arbiter inspects boundary
    doc = pymupdf.open()
    for p_i in range(2):
        pg = doc.new_page(width=595, height=842)
        for ln in range(20):
            pg.insert_text((72, 80 + ln * 22), f"Page {p_i + 1} Rájput chiefs tribute line-")
    doc.save(pdf)
    doc.close()

    run_dir = repo.run_dir("stage1-test", "arbiter-route", kind="experiment")
    pipeline.run_extraction_pipeline(cfg, pdf, run_dir, max_workers=1, cost_ceiling_usd=2.0, paths=repo)
    assert ("gemini", "gemini-3.8-flash") in built_models

    # 1200px WebP thumbnail test on a 2400x3200 source PNG
    renders = tmp_path / "renders"
    renders.mkdir()
    arb_dir = tmp_path / "arbiter"
    for pnum in (1, 2):
        Image.new("RGB", (2400, 3200), (240, 235, 220)).save(renders / f"page_{pnum:04d}.png")
    req = pipeline._build_arbiter_request(
        arbiter_prompt="ARB",
        left_p=1,
        right_p=2,
        left_blocks=[{"block_id": "b1", "type": "body", "tagged_text": "foo-"}],
        right_blocks=[{"block_id": "b2", "type": "body", "tagged_text": "bar."}],
        renders_dir=renders,
        arbiter_dir=arb_dir,
    )
    assert len(req.image_paths) == 2
    for tp in req.image_paths:
        assert Path(tp).parent == arb_dir / "thumbs"
        assert tp.endswith("_1200.webp")
        with Image.open(tp) as im:
            assert max(im.size) == 1200

    # 2. blind_totals_strip batch threshold: 5 live vs 15 batch
    strip_pdf = tmp_path / "strips.pdf"
    sdoc = pymupdf.open()
    sdoc.new_page(width=595, height=842).insert_text((72, 200), "Total 100")
    sdoc.save(strip_pdf)
    sdoc.close()

    def _make_total_blocks(n: int) -> dict[int, list[dict[str, Any]]]:
        return {
            1: [
                {
                    "block_id": f"p0001-b{i:04d}",
                    "type": "table_row",
                    "table_role": "total",
                    "bbox": [50, 100 + i * 20, 500, 118 + i * 20],
                    "cells": [{"plain_text": "100"}],
                }
                for i in range(n)
            ]
        }

    live_prov = _FakeGemini("gemini-3.8-flash", responder=lambda _: {"blocks": []})
    live_ledger = CostLedger(tmp_path / "strip_live_ledger.json")
    pipeline._run_blind_totals_strip_checks(
        provider=live_prov,
        pdf_path=strip_pdf,
        renders_dir=renders,
        rotated_pages=set(),
        blocks_by_page=_make_total_blocks(5),
        totals_strip_dir=tmp_path / "strips_5",
        system_prompt="SYS",
        ledger=live_ledger,
        use_batch=True,
    )
    assert len(live_prov.calls) == 5
    assert live_prov.batch_submissions == []
    assert all(e["stage"] == "blind_totals_strip" for e in live_ledger.entries)

    batch_prov = _FakeGemini("gemini-3.8-flash", responder=lambda _: {"blocks": []})
    batch_ledger = CostLedger(tmp_path / "strip_batch_ledger.json")
    pipeline._run_blind_totals_strip_checks(
        provider=batch_prov,
        pdf_path=strip_pdf,
        renders_dir=renders,
        rotated_pages=set(),
        blocks_by_page=_make_total_blocks(15),
        totals_strip_dir=tmp_path / "strips_15",
        system_prompt="SYS",
        ledger=batch_ledger,
        use_batch=True,
    )
    assert batch_prov.calls == []
    assert len(batch_prov.batch_submissions) == 1
    assert len(batch_prov.batch_submissions[0]) == 15
    assert all(e["stage"] == "blind_totals_strip_batch" and e["is_batch"] is True for e in batch_ledger.entries)

    # 3. secondary_gemini_rescue logs non-zero input/cached/output/thoughts tokens
    prim_fail = MockProvider(
        model="gemini-3.8-flash", responder=lambda _: ProviderError(ProviderErrorKind.PROVIDER_UNAVAILABLE, "down")
    )
    sec_ok = MockProvider(
        model="gemini-3.6-flash",
        responder=lambda _: ProviderSuccess(
            data={
                "printed_folio": "1",
                "warning_codes": [],
                "blocks": [{"type": "body", "bbox": [50, 50, 900, 900], "text": "Secondary rescue ok."}],
            },
            raw_response={"fake": True},
            provenance={
                "provider": "gemini",
                "model": "gemini-3.6-flash",
                "input_tokens": 2222,
                "cached_input_tokens": 1111,
                "output_tokens": 333,
                "thoughts_tokens": 444,
                "cost_estimate_usd": 0.0025,
            },
        ),
    )
    sec_ledger = CostLedger(tmp_path / "sec_ledger.json")
    pf = PagePreflight(
        page_number=1,
        width_pt=595,
        height_pt=842,
        witness_text="Secondary rescue ok.",
        witness_char_count=20,
        global_ink_ratio=0.1,
        max_tile_ink_ratio=0.2,
        is_blank_or_tissue=False,
        likely_sideways=False,
        source_page_sha256="b" * 64,
    )
    (tmp_path / "sec_raw").mkdir()
    pipeline._rescue_failed_page(
        pnum=1,
        err=ProviderError(ProviderErrorKind.PROVIDER_UNAVAILABLE, "down"),
        png_path=renders / "page_0001.png",
        pf=pf,
        total_pdf_pages=1,
        primary_provider=prim_fail,
        secondary_fallback=sec_ok,
        system_prompt="SYS",
        raw_dir=tmp_path / "sec_raw",
        ledger=sec_ledger,
    )
    sec_entries = [e for e in sec_ledger.entries if e["stage"] == "secondary_gemini_rescue"]
    assert len(sec_entries) == 1
    assert sec_entries[0]["input_tokens"] == 2222
    assert sec_entries[0]["cached_input_tokens"] == 1111
    assert sec_entries[0]["output_tokens"] == 333
    assert sec_entries[0]["thoughts_tokens"] == 444


def test_crash_concurrency_resume_d36_and_two_column_split(tmp_path: Path):
    # 1. hotspot_verifier P0 billed ProviderError + ledger.flush() + witness path + all 4 EXT-09 bugs
    hv_ledger = CostLedger(tmp_path / "hv_err_ledger.json")
    res_slot = hv_ledger.acquire_slot(0.01)
    release_error_or_record(
        hv_ledger,
        res_slot,
        "surgical_hotspot_block",
        MockProvider(model="gemini-3.8-flash"),
        ProviderError(
            ProviderErrorKind.TIMEOUT,
            "timed out",
            provenance={
                "provider": "gemini",
                "model": "gemini-3.8-flash",
                "cost_estimate_usd": 0.002,
                "input_tokens": 500,
            },
        ),
        page_number=1,
    )
    assert hv_ledger.entries[0]["cost_usd"] == 0.002

    # Unclear span resolver preserves surrounding text and italic markup
    resolved_u, cnt_u = _resolve_unclear_spans_from_zoom(
        "The governor <i>Henry</i> sent <unclear>m???y</unclear> goods from Surat yesterday.",
        "The governor Henry sent money goods from Surat yesterday.",
    )
    assert cnt_u == 1
    assert resolved_u == "The governor <i>Henry</i> sent money goods from Surat yesterday."

    # Full verify_existing_run_hotspots on multi-finding table row + proper noun word-boundary/break
    repo, cfg, pdf = _setup_repo(tmp_path / "hv_repo")
    base_run = repo.run_dir("stage1-test", "base1", kind="canonical")
    wit_dir = base_run / "evidence" / "witnesses"
    wit_dir.mkdir(parents=True)
    # Two numbers differ by 1 digit ("1,234" vs "1,235" and "567" vs "568") in one cell, plus "Modras" vs "Madras"
    (wit_dir / "page_0001.txt").write_text(
        "Revenue Account 1,235 568 collected at Madras from Madrasah district.\n" * 3,
        encoding="utf-8",
    )
    ir_blocks = {
        "version": "block-ir-v2",
        "book_id": "stage1-test",
        "run_id": "base1",
        "source_pdf_sha256": "a" * 64,
        "page_count": 1,
        "pages": [
            {
                "page_number": 1,
                "status": "extracted",
                "page_orientation": "upright",
                "printed_folio": "1",
                "source_page_sha256": "a" * 64,
                "provenance": {"model": "gemini-3.8-flash"},
            }
        ],
        "blocks": [
            {
                "block_id": "p0001-b1",
                "page_number": 1,
                "reading_order": 0,
                "type": "table_row",
                "table_role": "data",
                "bbox": [50, 100, 900, 150],
                "tagged_text": "Account | 1,234 (567)",
                "plain_text": "Account | 1,234 (567)",
                "cells": [
                    {"text": "Account", "plain_text": "Account", "colspan": 1, "rowspan": 1},
                    {"text": "1,234 (567)", "plain_text": "1,234 (567)", "colspan": 1, "rowspan": 1},
                ],
            },
            {
                "block_id": "p0001-b2",
                "page_number": 1,
                "reading_order": 1,
                "type": "body",
                "bbox": [50, 200, 900, 280],
                "tagged_text": "Collected at Modras near Madrasah 1,234 today.",
                "plain_text": "Collected at Modras near Madrasah 1,234 today.",
            },
        ],
    }
    atomic_write_json(base_run / "ir" / "blocks.json", ir_blocks)

    def hv_resp(req):
        if "p0001-b1" in (req.dynamic_suffix or ""):
            return {
                "printed_folio": "1",
                "warning_codes": [],
                "blocks": [
                    {
                        "type": "table_row",
                        "bbox": [10, 10, 990, 990],
                        "text": "Account | 1,235 (568)",
                        "cells": [{"text": "Account"}, {"text": "1,235 (568)"}],
                    }
                ],
            }
        return {
            "printed_folio": "1",
            "warning_codes": [],
            "blocks": [
                {
                    "type": "body",
                    "bbox": [10, 10, 990, 990],
                    "text": "Collected at Madras near Madrasah 1,235 today.",
                }
            ],
        }

    cfg.active_run_id = "base1"
    cfg.save(paths=repo)
    hv_out = verify_existing_run_hotspots(
        "stage1-test",
        verify_id="v1",
        run_id="base1",
        source_pdf_path=pdf,
        provider_override=MockProvider(model="gemini-3.8-flash", responder=hv_resp),
        paths=repo,
    )
    prop = json.loads(Path(hv_out["proposal_path"]).read_text(encoding="utf-8"))
    by_bid = {c["block_id_hint"]: c for c in prop["corrections"]}
    # Both cells/findings fixed without losing first edit, comma preserved
    assert [c["text"] for c in by_bid["p0001-b1"]["replacement_cells"]] == ["Account", "1,235 (568)"]
    # Body word-boundary + comma-preserving numeric diff fixed both cleanly without touching Madrasah
    assert by_bid["p0001-b2"]["replacement_tagged_text"] == "Collected at Madras near Madrasah 1,235 today."

    # 2. CostLedger Condition wait prevents false CostCeilingExceeded under concurrent transient reservations
    conc_ledger = CostLedger(tmp_path / "conc_ledger.json", ceiling_usd=0.02)
    b_acquired = threading.Event()
    errors: list[Exception] = []

    slot_a = conc_ledger.acquire_slot(0.015)

    def worker_b():
        try:
            sb = conc_ledger.acquire_slot(0.015)
            conc_ledger.release_and_record(sb, stage="b", provider="gemini", model="gemini-3.8-flash", cost_usd=0.002)
            b_acquired.set()
        except Exception as exc:
            errors.append(exc)

    t_b = threading.Thread(target=worker_b, daemon=True)
    t_b.start()
    time.sleep(0.03)
    assert not b_acquired.is_set()
    conc_ledger.release_and_record(slot_a, stage="a", provider="gemini", model="gemini-3.8-flash", cost_usd=0.002)
    t_b.join(timeout=2.0)
    assert b_acquired.is_set() and not errors and not conc_ledger.cancelled_event.is_set()

    # 3. ING-04 PDF SHA-256 verification fails closed
    bad_repo, bad_cfg, bad_pdf = _setup_repo(tmp_path / "ing04", book_kwargs={"source_pdf_sha256": "0" * 64})
    with pytest.raises(ValueError, match="Source PDF SHA-256 mismatch"):
        pipeline.run_extraction_pipeline(
            bad_cfg,
            bad_pdf,
            bad_repo.run_dir("stage1-test", "sha-check", kind="experiment"),
            paths=bad_repo,
            primary_provider_override=MockProvider(),
        )

    # 4. EXT-06 stale batch_job.json & stale context_cache.json rejected
    ext_repo, ext_cfg, ext_pdf = _setup_repo(tmp_path / "ext06")
    ext_doc = pymupdf.open()
    for _ in range(3):
        pg = ext_doc.new_page(width=595, height=842)
        for ln in range(15):
            pg.insert_text((72, 80 + ln * 22), "Dense archival prose page line.")
    ext_doc.save(ext_pdf)
    ext_doc.close()
    ext_run = ext_repo.run_dir("stage1-test", "resume-guard", kind="experiment")
    ev_dir = ext_run / "evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_json(
        ev_dir / "batch_job.json",
        {
            "job_name": "batches/stale-old",
            "complete": True,
            "model": "gemini-3.6-flash",  # mismatched model!
            "prompt_sha256": "deadbeef",
            "candidate_pages": [1, 2, 3],
            "candidate_count": 3,
        },
    )
    atomic_write_json(
        ev_dir / "context_cache.json",
        {
            "cache_name": "cachedContents/stale-old",
            "model": "gemini-3.8-flash",
            "prompt_sha256": "wrong-sha",
            "expires_at": (datetime.now(UTC) + timedelta(hours=2)).isoformat(),
            "deleted": False,
        },
    )
    fg = _FakeGemini(
        "gemini-3.8-flash",
        responder=lambda _: {"blocks": [{"type": "body", "bbox": [50, 50, 900, 900], "text": "Fresh batch prose."}]},
    )
    pipeline.run_extraction_pipeline(
        ext_cfg,
        ext_pdf,
        ext_run,
        use_batch=True,
        cost_ceiling_usd=2.0,
        paths=ext_repo,
        primary_provider_override=fg,
    )
    assert len(fg.created_caches) == 1
    assert fg.created_caches[0]["ttl_seconds"] == 172800
    assert fg.deleted_caches == [fg.created_caches[0]["cache_name"]]
    assert len(fg.batch_submissions) == 1
    saved_bm = json.loads((ev_dir / "batch_job.json").read_text(encoding="utf-8"))
    assert saved_bm["job_name"] == "batches/fake-1"
    saved_cm = json.loads((ev_dir / "context_cache.json").read_text(encoding="utf-8"))
    assert saved_cm["deleted"] is True

    # 5. D36 collection configs & 2026-12-01 OpenRouter rate cliff
    assert CollectionConfig.load("indian-economic-history").extraction["complex_rescue_model"] == "gemini-4-neon"
    assert CollectionConfig.load("general-heritage").extraction["complex_rescue_model"] == "gemini-4-neon"
    assert (
        estimate_cost_usd("openrouter", "google/gemini-4-argon", 1_000_000, 1_000_000, on_date=date(2026, 11, 30))
        == 12.0
    )
    assert (
        estimate_cost_usd("openrouter", "google/gemini-4-argon", 1_000_000, 1_000_000, on_date=date(2026, 12, 1))
        == 24.0
    )
    assert (
        estimate_cost_usd("openrouter", "google/gemini-4-carbon", 1_000_000, 1_000_000, on_date=date(2026, 12, 1))
        == 24.0
    )

    # 6. 2-column vertical gutter split vs 1-column horizontal fallback
    two_col_png = tmp_path / "twocol.png"
    twocol = Image.new("L", (1000, 1400), 255)
    dr2 = ImageDraw.Draw(twocol)
    for y in range(180, 1150, 28):
        dr2.rectangle([130, y, 420, y + 12], fill=15)
        dr2.rectangle([580, y, 870, y + 12], fill=15)
    twocol.save(two_col_png)
    v_cut = pipeline._detect_two_column_vertical_gutter_norm(two_col_png)
    assert v_cut is not None and 440 <= v_cut <= 560

    one_col_png = tmp_path / "onecol.png"
    onecol = Image.new("L", (1000, 1400), 255)
    dr1 = ImageDraw.Draw(onecol)
    for y in range(180, 1150, 28):
        dr1.rectangle([130, y, 870, y + 12], fill=15)
    onecol.save(one_col_png)
    assert pipeline._detect_two_column_vertical_gutter_norm(one_col_png) is None

    band_reqs: list[str] = []

    def band_resp(req):
        band_reqs.append(req.dynamic_suffix)
        if "left column" in req.dynamic_suffix:
            return {
                "blocks": [{"type": "body", "bbox": [100, 100, 900, 900], "text": "The trade of Bengal continued to"}]
            }
        return {
            "blocks": [
                {"type": "body", "bbox": [100, 100, 900, 900], "text": "expand throughout the eighteenth century."}
            ]
        }

    band_prov = _FakeGemini("gemini-3.8-flash", responder=band_resp)
    (tmp_path / "band_raw").mkdir()
    pf_2col = PagePreflight(
        page_number=1,
        width_pt=595,
        height_pt=842,
        witness_text="The trade of Bengal continued to expand throughout the eighteenth century.",
        witness_char_count=70,
        global_ink_ratio=0.1,
        max_tile_ink_ratio=0.2,
        is_blank_or_tissue=False,
        likely_sideways=False,
        source_page_sha256="c" * 64,
    )
    rescued_bands = pipeline._rescue_recitation_split_bands(
        pnum=1,
        png_path=two_col_png,
        pf=pf_2col,
        total_pdf_pages=1,
        primary_provider=band_prov,
        system_prompt="SYS",
        raw_dir=tmp_path / "band_raw",
        ledger=CostLedger(tmp_path / "band_ledger.json"),
        prompt_name="page_extract",
        cache_name="cachedContents/band-1",
        extract_prompt="EXT",
    )
    assert rescued_bands is not None
    _, _, merged_blocks = rescued_bands
    assert any("left column" in s for s in band_reqs) and any("right column" in s for s in band_reqs)
    assert len(merged_blocks) == 1
    assert "continued to\nexpand" in merged_blocks[0]["plain_text"]
    assert merged_blocks[0]["bbox"][2] > 700
    assert (tmp_path / "recitation_bands" / "page_0001_left.png").is_file()
    assert (tmp_path / "recitation_bands" / "page_0001_right.png").is_file()

"""Source tests for JBIG2 paint-order gating, PDF rotations, and persisted pre-rotation."""

from __future__ import annotations

import zipfile
from io import BytesIO
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw

from akshara.compiler.book_ast import build_book_ast
from akshara.core.config import BookConfig
from akshara.core.cost import CostLedger
from akshara.extraction import pipeline
from akshara.providers.base import (
    MockProvider,
)
from akshara.source.archive_originals import (
    _is_valid_archive_member,
    _pair_correlation,
    _select_scandata_entry,
    build_originals_pdf,
)
from akshara.source.pdf_ingest import page_uses_jbig2, resolve_page_prerotation
from tests.conftest import setup_mini_repo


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
    repo = setup_mini_repo(tmp_path)
    cfg = BookConfig(
        book_id="sideways-test",
        title="Stage 1 Test Volume",
        authors=["Test Author"],
        collection="general-heritage",
        extraction_overrides={"detect_sideways_tables": True, "enable_continuation_arbiter": False},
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

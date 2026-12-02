"""Source ingest, scandata XML alignment, sideways detection, and crop frame tests."""

from __future__ import annotations

import gzip
import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pymupdf as fitz
from PIL import Image, ImageDraw

from akshara.compiler.book_ast import build_book_ast
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.extraction.normalize import normalize_wire_page
from akshara.extraction.pipeline import (
    _fix_upside_down_prerotated_page,
    run_extraction_pipeline,
)
from akshara.providers import MockProvider
from akshara.source.archive_originals import (
    _decode_scandata_bytes,
    _fetch_single_zip_member_via_http_range,
    _select_jp2_zip,
    access_leaves,
)
from akshara.source.pdf_ingest import _detect_sideways_hint
from akshara.source.sideways_table import detect_sideways_orientation
from tests.conftest import setup_mini_repo


def test_access_leaves_aligns_zero_indexed_xml_before_direct_length_shortcircuit() -> None:
    jp2s = ["b_0001.jp2", "b_0002.jp2", "b_0003.jp2", "b_0004.jp2"]
    scandata_xml = """
    <bookData><pageData>
      <page leafNum="0"><addToAccessFormats>true</addToAccessFormats></page>
      <page leafNum="1"><addToAccessFormats>false</addToAccessFormats></page>
      <page leafNum="2"><addToAccessFormats>true</addToAccessFormats></page>
      <page leafNum="3"><addToAccessFormats>true</addToAccessFormats></page>
    </pageData></bookData>
    """
    expected = ["b_0001.jp2", "b_0003.jp2", "b_0004.jp2"]
    assert access_leaves(jp2s, scandata_xml, expected_page_count=3) == expected
    assert access_leaves(jp2s, scandata_xml, expected_page_count=None) == expected


def test_decode_scandata_bytes_and_tif_zip_selector() -> None:
    xml_text = "<bookData><pageData></pageData></bookData>"
    gz_bytes = gzip.compress(xml_text.encode("utf-8"))
    assert _decode_scandata_bytes(gz_bytes) == xml_text
    assert _decode_scandata_bytes(xml_text.encode("utf-8")) == xml_text

    picked = _select_jp2_zip(
        "lettersreceived02danvgoog",
        [
            {"name": "lettersreceived02danvgoog.pdf", "size": "1000"},
            {"name": "lettersreceived02danvgoog_tif.zip", "size": "20000"},
        ],
    )
    assert picked["name"] == "lettersreceived02danvgoog_tif.zip"


def test_resolve_source_pdf_path_fallback_and_wave1_clean_configs(tmp_path: Path) -> None:
    repo = RepoPaths.from_root(tmp_path)
    repo.sources_dir.mkdir(parents=True)
    fallback_pdf = repo.sources_dir / "my-book.originals.pdf"
    fallback_pdf.write_bytes(b"%PDF-1.4\n")
    cfg = BookConfig(
        book_id="my-book",
        title="Test",
        authors=["Author"],
        collection="indian-economic-history",
        source_pdf="",
    )
    assert cfg.resolve_source_pdf_path(paths=repo) == fallback_pdf

    real_repo = RepoPaths.from_root()
    for slug in ("poverty-and-un-british-rule", "musalmans-and-money-lenders"):
        b = BookConfig.load(slug, paths=real_repo)
        assert b.source_pdf in ("", f"sources/{slug}.originals.pdf")


def test_normalize_skips_yx_swap_on_rotated_sideways_page() -> None:
    wire = {
        "printed_folio": "198",
        "page_orientation": "rotated_ccw_90",
        "warning_codes": [],
        "blocks": [
            {
                "type": "table_row",
                "table_role": "header",
                "bbox": [240, 62, 336, 943],
                "cells": [{"text": "Article."}, {"text": "Value."}],
                "text": "Article. | Value.",
            },
            {
                "type": "table_row",
                "table_role": "total",
                "bbox": [776, 62, 850, 943],
                "cells": [{"text": "Total"}, {"text": "1,200"}],
                "text": "Total | 1,200",
            },
        ],
    }
    p_rec, blocks = normalize_wire_page(wire, page_number=224, page_count=400, source_page_sha256="sha")
    assert p_rec["page_orientation"] == "rotated_ccw_90"
    assert blocks[1]["bbox"] == [776, 62, 850, 943]


def test_sideways_orientation_ignores_dark_outer_gutter_and_vertical_ocr_soup(tmp_path: Path) -> None:
    # Portrait image with a rotated_ccw_90 table (reads bottom-to-top, so top header is at left interior
    # x=60..140 and left stub labels sit in the lower interior y=380..505), plus a dark outer right gutter.
    img = Image.new("L", (400, 600), 252)
    draw = ImageDraw.Draw(img)
    # Dark outer right binding gutter (outer 7%)
    draw.rectangle((372, 0, 399, 599), fill=20)
    # Dense broadside header column near left interior (x=60..140) -> top band when rotated -90 CW
    draw.rectangle((60, 100, 140, 500), fill=40)
    # Stub labels near bottom interior (y=380..505, x=60..320) -> left stub when rotated -90 CW
    draw.rectangle((60, 380, 320, 505), fill=55)
    png_path = tmp_path / "verso_sideways.png"
    img.save(png_path)
    assert detect_sideways_orientation(png_path) == "rotated_ccw_90"

    # Sparse note (<15 lines, short chars) vs vertical OCR soup (>180 chars across 20 tiny lines)
    soup = "\n".join("o 1 |" for _ in range(45))
    portrait = Image.new("RGB", (400, 600), (255, 255, 255))
    d2 = ImageDraw.Draw(portrait)
    for x in (110, 160, 220, 280):
        d2.line((x, 40, x, 560), fill=(0, 0, 0), width=3)
    assert _detect_sideways_hint(portrait, soup, global_ink=0.05) is True


def test_fix_upside_down_prerotated_page_flips_image_and_bboxes(tmp_path: Path) -> None:
    renders = tmp_path / "renders"
    renders.mkdir()
    oriented = renders / "page_0220.oriented.png"
    img = Image.new("RGB", (100, 80), (255, 255, 255))
    img.putpixel((5, 5), (10, 10, 10))
    img.save(oriented)

    p_rec = {"page_number": 220, "page_orientation": "upside_down"}
    blocks = [{"block_id": "p0220-b01", "bbox": [100, 200, 300, 350]}]
    _fix_upside_down_prerotated_page(220, p_rec, blocks, {220}, renders)

    assert p_rec["page_orientation"] == "upright"
    assert blocks[0]["bbox"] == [700, 650, 900, 800]
    with Image.open(oriented) as flipped:
        assert flipped.getpixel((94, 74)) == (10, 10, 10)


def test_backup_witness_http_range_fetch_and_unclear_swap(tmp_path: Path, monkeypatch) -> None:
    # 1. Test HTTP Range ZIP single-member reader against an in-memory ZIP
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("book_jp2/book_0001.jp2", b"FAKEJP2-ONE")
        zf.writestr("book_jp2/book_0002.jp2", b"FAKEJP2-TWO")
    raw_zip = zip_buf.getvalue()

    def _fake_range_get(url: str, headers: dict | None = None, **_kwargs):
        rng = (headers or {}).get("Range", "bytes=0-")
        s_str, e_str = rng.removeprefix("bytes=").split("-", 1)
        s = int(s_str)
        e = int(e_str) if e_str else len(raw_zip) - 1
        return SimpleNamespace(status_code=206, content=raw_zip[s : e + 1])

    monkeypatch.setattr("akshara.source.archive_originals.requests.get", _fake_range_get)
    leaf_name, payload = _fetch_single_zip_member_via_http_range(
        "https://archive.org/download/b/b_jp2.zip",
        len(raw_zip),
        lambda names: sorted(names)[1],
    )
    assert leaf_name == "book_jp2/book_0002.jp2"
    assert payload == b"FAKEJP2-TWO"

    # 2. Verify journey-from-madras-vol-{i,ii,iii} declare live Archive.org backup_archive_ids
    real_repo = RepoPaths.from_root()
    vol1 = BookConfig.load("journey-from-madras-vol-i", paths=real_repo)
    vol2 = BookConfig.load("journey-from-madras-vol-ii", paths=real_repo)
    vol3 = BookConfig.load("journey-from-madras-vol-iii", paths=real_repo)
    assert "b30455091_0001" in vol1.backup_archive_ids
    assert "b30455091_0002" in vol2.backup_archive_ids
    assert "journeyfrommadra03hami" in vol3.backup_archive_ids
    assert "b30455091_0003" not in vol3.backup_archive_ids

    # 3. End-to-end backup swap in run_extraction_pipeline when >=3 <unclear> spans trigger
    repo = setup_mini_repo(tmp_path)
    (repo.books_dir / "damaged-book").mkdir(parents=True)
    cfg = BookConfig(
        book_id="damaged-book",
        title="Damaged Witness Test",
        authors=["Author"],
        collection="indian-economic-history",
        archive_id="primary_item",
        backup_archive_ids=["backup_item_wellcome"],
    )
    cfg.save(paths=repo)
    assert BookConfig.load("damaged-book", paths=repo).backup_archive_ids == ["backup_item_wellcome"]

    pdf_path = repo.sources_dir / "damaged-book.pdf"
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    doc.new_page(width=400, height=600).insert_text((40, 100), "Primary scan text line", fontsize=11)
    doc.save(pdf_path)
    doc.close()

    def _mock_reader(req):
        if "backup_renders" in str(req.image_paths[0]):
            return {
                "printed_folio": "537",
                "page_orientation": "upright",
                "warning_codes": [],
                "blocks": [
                    {"type": "body", "bbox": [50, 50, 900, 800], "text": "Clean legible Wellcome witness text."}
                ],
            }
        return {
            "printed_folio": "537",
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [
                {
                    "type": "body",
                    "bbox": [50, 50, 900, 800],
                    "text": "Damaged <unclear>one</unclear> <unclear>two</unclear> <unclear>three</unclear> print.",
                }
            ],
        }

    def _fake_backup_fetch(backup_id: str, pnum: int, out_png: Path):
        out_png.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (400, 600), (255, 255, 255)).save(out_png)
        return {"backup_archive_id": backup_id, "page_number": pnum, "leaf": f"{backup_id}_{pnum:04d}.jp2"}

    run_dir = repo.run_dir("damaged-book", "r-swap", kind="experiment")
    envelope = run_extraction_pipeline(
        cfg,
        pdf_path,
        run_dir,
        max_workers=1,
        primary_provider_override=MockProvider(model="mock-v1", responder=_mock_reader),
        backup_fetch_override=_fake_backup_fetch,
        paths=repo,
    )
    assert envelope["blocks"][0]["plain_text"] == "Clean legible Wellcome witness text."
    assert envelope["pages"][0]["provenance"]["backup_witness_archive_id"] == "backup_item_wellcome"
    swaps = json.loads((run_dir / "evidence" / "backup_witness_swaps.json").read_text(encoding="utf-8"))
    assert swaps["swaps"][0]["swapped"] is True


def test_sideways_portrait_figure_crop_disables_landscape_bbox_heuristic(tmp_path: Path):
    from akshara.source.pdf_ingest import crop_normalized_bbox

    # Build a portrait page (336 x 557 pt) with distinct top (blue) and bottom (green) panels,
    # matching un-prerotated sideways plates (e.g. stacked portraits whose portrait-space bbox has (x1-x0) > 2*(y1-y0)).
    src_img = tmp_path / "sideways_portraits.png"
    im = Image.new("RGB", (672, 1114), "white")
    draw = ImageDraw.Draw(im)
    draw.rectangle((60, 100, 590, 495), fill=(30, 80, 200))
    draw.rectangle((60, 620, 590, 1015), fill=(30, 160, 70))
    im.save(src_img)

    out_webp = tmp_path / "lower_portrait.webp"
    crop_normalized_bbox(
        src_img,
        [89, 558, 879, 913],
        out_webp,
        transpose_orientation="rotated_ccw_90",
        allow_landscape_bbox_heuristic=False,
    )
    with Image.open(out_webp) as cropped:
        # Must crop portrait lower band first, then rotate 90° CW -> tall portrait crop, predominantly green (not sliced across blue+green).
        assert cropped.height > cropped.width
        center_rgb = _rgb_at(cropped, cropped.width // 2, cropped.height // 2)
        assert center_rgb[1] > center_rgb[2] + 40


def test_non_upright_page_orientation_preserved_with_left_vertical_caption(tmp_path: Path):
    # Create minimal single-page portrait PDF and ensure left vertical caption ('PLATE X') does not flip rotated_ccw_90 upside down.
    pdf = tmp_path / "plate.pdf"
    doc = fitz.open()
    page = doc.new_page(width=336, height=557)
    page.draw_rect(fitz.Rect(34, 65, 168, 509), color=(0.1, 0.2, 0.8), fill=(0.1, 0.2, 0.8))  # Left half = blue sky
    page.draw_rect(
        fitz.Rect(168, 65, 307, 509), color=(0.1, 0.5, 0.1), fill=(0.1, 0.5, 0.1)
    )  # Right half = green ground
    doc.save(pdf)
    doc.close()

    fig_dir = tmp_path / "figs"
    cfg = BookConfig(
        book_id="sideways-fig-test",
        title="Sideways Figure Test",
        authors=["Author"],
        publication_year=1915,
        collection="general-heritage",
        declared_scripts=["Latin"],
    )
    envelope = {
        "book_id": "sideways-fig-test",
        "run_id": "r1",
        "pages": [
            {"page_number": 1, "status": "extracted", "page_orientation": "rotated_ccw_90", "source_page_sha256": "s1"}
        ],
        "blocks": [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "caption",
                "bbox": [73, 464, 93, 535],
                "tagged_text": "PLATE X",
                "plain_text": "PLATE X",
            },
            {
                "block_id": "p0001-b0002",
                "page_number": 1,
                "reading_order": 2,
                "type": "illustration",
                "bbox": [100, 118, 902, 914],
                "tagged_text": "Landscape scene",
                "plain_text": "Landscape scene",
            },
        ],
    }
    build_book_ast(cfg, envelope, source_pdf_path=pdf, figures_out_dir=fig_dir)
    figs = sorted(fig_dir.glob("*.webp"))
    assert len(figs) == 1
    with Image.open(figs[0]) as cropped:
        rgb = cropped.convert("RGB")
        # Rotated 90° CW -> blue sky is on TOP (y=25%), green ground on BOTTOM (y=75%).
        top_rgb = _rgb_at(rgb, rgb.width // 2, rgb.height // 4)
        bot_rgb = _rgb_at(rgb, rgb.width // 2, (rgb.height * 3) // 4)
        assert top_rgb[2] > top_rgb[1] + 40
        assert bot_rgb[1] > bot_rgb[2] + 40


def _rgb_at(im: Image.Image, x: int, y: int) -> tuple[int, int, int]:
    px = im.convert("RGB").getpixel((x, y))
    assert isinstance(px, tuple) and len(px) == 3
    return px


def test_crop_normalized_bbox_preserves_inverse_orientation_on_falsely_prerotated_page(tmp_path: Path) -> None:
    """Falsely pre-rotated portrait pages report inverse page_orientation; cropping must not drop it."""
    import pymupdf as fitz
    from PIL import Image

    from akshara.source.pdf_ingest import crop_normalized_bbox

    # Portrait leaf drawn upright: blue sky in top half, green ground in bottom half.
    pdf = tmp_path / "upright_portrait.pdf"
    doc = fitz.open()
    page = doc.new_page(width=400, height=600)
    page.draw_rect(fitz.Rect(60, 80, 340, 300), color=(0.1, 0.2, 0.8), fill=(0.1, 0.2, 0.8))
    page.draw_rect(fitz.Rect(60, 300, 340, 520), color=(0.1, 0.5, 0.1), fill=(0.1, 0.5, 0.1))
    doc.save(pdf)
    doc.close()

    # Case 1: Stage 1 pre-rotated cw_90 (90 CCW) and Gemini returned rotated_ccw_90 (rotate 90 CW to restore).
    out_cw = tmp_path / "out_cw.webp"
    crop_normalized_bbox(
        pdf,
        [150, 120, 850, 880],
        out_cw,
        page_number=1,
        dpi=150,
        transpose_orientation="rotated_ccw_90",
        prerotated_orientation="rotated_cw_90",
        allow_landscape_bbox_heuristic=False,
    )
    with Image.open(out_cw) as im:
        rgb = im.convert("RGB")
        assert rgb.height > rgb.width
        top_px = _rgb_at(rgb, rgb.width // 2, rgb.height // 4)
        bot_px = _rgb_at(rgb, rgb.width // 2, (rgb.height * 3) // 4)
        assert top_px[2] > top_px[1] + 40
        assert bot_px[1] > bot_px[2] + 40

    # Case 2: Stage 1 pre-rotated ccw_90 (90 CW) and Gemini returned rotated_cw_90 (rotate 90 CCW to restore).
    out_ccw = tmp_path / "out_ccw.webp"
    crop_normalized_bbox(
        pdf,
        [120, 150, 880, 850],
        out_ccw,
        page_number=1,
        dpi=150,
        transpose_orientation="rotated_cw_90",
        prerotated_orientation="rotated_ccw_90",
        allow_landscape_bbox_heuristic=False,
    )
    with Image.open(out_ccw) as im:
        rgb = im.convert("RGB")
        assert rgb.height > rgb.width
        top_px = _rgb_at(rgb, rgb.width // 2, rgb.height // 4)
        bot_px = _rgb_at(rgb, rgb.width // 2, (rgb.height * 3) // 4)
        assert top_px[2] > top_px[1] + 40
        assert bot_px[1] > bot_px[2] + 40

    # Case 3: Truly sideways leaf (sky drawn on left side of portrait leaf -> ccw_90 pre-rot [ROTATE_270 = 90 CW] puts left on top) + upright stays upright.
    side_pdf = tmp_path / "sideways_leaf.pdf"
    sdoc = fitz.open()
    spage = sdoc.new_page(width=400, height=600)
    spage.draw_rect(
        fitz.Rect(40, 60, 200, 540), color=(0.1, 0.2, 0.8), fill=(0.1, 0.2, 0.8)
    )  # Left = blue sky -> ccw_90 (ROTATE_270) puts on top
    spage.draw_rect(
        fitz.Rect(200, 60, 360, 540), color=(0.1, 0.5, 0.1), fill=(0.1, 0.5, 0.1)
    )  # Right = green ground -> puts on bottom
    sdoc.save(side_pdf)
    sdoc.close()

    out_up = tmp_path / "out_up.webp"
    crop_normalized_bbox(
        side_pdf,
        [100, 100, 900, 900],
        out_up,
        page_number=1,
        dpi=150,
        transpose_orientation="upright",
        prerotated_orientation="rotated_ccw_90",
        allow_landscape_bbox_heuristic=False,
    )
    with Image.open(out_up) as im:
        rgb = im.convert("RGB")
        assert rgb.width > rgb.height
        top_px = _rgb_at(rgb, rgb.width // 2, rgb.height // 4)
        bot_px = _rgb_at(rgb, rgb.width // 2, (rgb.height * 3) // 4)
        assert top_px[2] > top_px[1] + 40
        assert bot_px[1] > bot_px[2] + 40


def test_crop_coord_frame_and_absolute_override_handles_raw_and_pre_rotated_figures(tmp_path: Path) -> None:
    import pymupdf as fitz
    from PIL import Image

    from akshara.compiler.figure_orientation import resolve_figure_crop_plan
    from akshara.source.pdf_ingest import crop_normalized_bbox

    # Sideways leaf on PDF: blue strip on LEFT half (sky), green strip on RIGHT half (ground),
    # inside normalized [100, 100, 400, 900] -> needs ROTATE_270 (rotated_ccw_90, 90 CW) to stand upright.
    pdf = tmp_path / "raw_strip.pdf"
    doc = fitz.open()
    page = doc.new_page(width=400, height=600)
    page.draw_rect(fitz.Rect(40, 60, 100, 540), color=(0.1, 0.2, 0.8), fill=(0.1, 0.2, 0.8))  # x:100..250 -> left/top
    page.draw_rect(fitz.Rect(100, 60, 160, 540), color=(0.1, 0.5, 0.1), fill=(0.1, 0.5, 0.1))  # x:250..400 -> right/bot
    doc.save(pdf)
    doc.close()

    # Case A (palas p.101/103 pattern): page was falsely pre-rotated cw_90, override bbox was measured on raw PDF
    # (`crop_coord_frame=None`, `is_absolute_override=True`, `transpose_orientation="rotated_ccw_90"`).
    out_raw = tmp_path / "palas_raw.webp"
    crop_normalized_bbox(
        pdf,
        [100, 100, 400, 900],
        out_raw,
        page_number=1,
        dpi=150,
        transpose_orientation="rotated_ccw_90",
        prerotated_orientation="rotated_cw_90",
        crop_coord_frame=None,
        is_absolute_override=True,
        allow_landscape_bbox_heuristic=False,
    )
    with Image.open(out_raw) as im:
        rgb = im.convert("RGB")
        assert rgb.width > rgb.height
        top_px = _rgb_at(rgb, rgb.width // 2, rgb.height // 4)
        bot_px = _rgb_at(rgb, rgb.width // 2, (rgb.height * 3) // 4)
        assert top_px[2] > top_px[1] + 40
        assert bot_px[1] > bot_px[2] + 40

    # Case B: `crop_coord_frame="rotated_cw_90"` + `is_absolute_override=True` + `transpose_orientation="rotated_ccw_90"`
    # must pre-rotate cw_90 (putting green at y:600..750 and blue at y:750..900), crop [100, 600, 900, 900], then rotate delta 180 -> blue on top!
    out_delta = tmp_path / "palas_delta.webp"
    crop_normalized_bbox(
        pdf,
        [100, 600, 900, 900],
        out_delta,
        page_number=1,
        dpi=150,
        transpose_orientation="rotated_ccw_90",
        prerotated_orientation="rotated_cw_90",
        crop_coord_frame="rotated_cw_90",
        is_absolute_override=True,
        allow_landscape_bbox_heuristic=False,
    )
    with Image.open(out_delta) as im:
        rgb = im.convert("RGB")
        assert rgb.width > rgb.height
        top_px = _rgb_at(rgb, rgb.width // 2, rgb.height // 4)
        bot_px = _rgb_at(rgb, rgb.width // 2, (rgb.height * 3) // 4)
        assert top_px[2] > top_px[1] + 40
        assert bot_px[1] > bot_px[2] + 40

    # Case C: `resolve_figure_crop_plan` distinguishes horizontal-caption sideways plates (palas pp.109/113)
    # from vertical-caption sideways plates (modern-religious pp.138/417) and raw bbox overrides (palas pp.101/103).
    palas_109 = resolve_figure_crop_plan(
        fig_blk={
            "bbox": [192, 430, 807, 508],
            "figure_orientation": "rotated_ccw_90",
            "figure_orientation_is_override": True,
        },
        adj_cap_blk={"bbox": [246, 529, 752, 570]},
        page_orientation="rotated_cw_90",
        prerot_orient=None,
    )
    assert palas_109 == ("rotated_ccw_90", "rotated_ccw_90", True)

    modern_138 = resolve_figure_crop_plan(
        fig_blk={"bbox": [89, 558, 879, 913]},
        adj_cap_blk={"bbox": [896, 656, 944, 811]},
        page_orientation="rotated_ccw_90",
        prerot_orient=None,
    )
    assert modern_138 == ("rotated_ccw_90", None, False)

    palas_101 = resolve_figure_crop_plan(
        fig_blk={
            "bbox": [98, 49, 199, 930],
            "figure_orientation": "rotated_ccw_90",
            "figure_bbox_is_override": True,
            "figure_orientation_is_override": True,
        },
        adj_cap_blk={"bbox": [251, 768, 769, 788]},
        page_orientation="upside_down",
        prerot_orient="rotated_cw_90",
    )
    assert palas_101 == ("rotated_ccw_90", None, True)

    # Full-page plates (`fw <= fh * 2.0`) whose caption bbox was transposed (`cw > ch * 2.5`) keep `crop_coord_frame=None`
    early_hist_494 = resolve_figure_crop_plan(
        fig_blk={
            "bbox": [92, 42, 876, 908],
            "figure_orientation": "rotated_ccw_90",
            "figure_orientation_is_override": True,
        },
        adj_cap_blk={"bbox": [342, 942, 929, 977]},
        page_orientation="rotated_cw_90",
        prerot_orient=None,
    )
    assert early_hist_494 == ("rotated_ccw_90", None, True)

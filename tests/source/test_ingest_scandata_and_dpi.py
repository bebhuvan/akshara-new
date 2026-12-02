"""Tests for native-pixel optical DPI ingest, Archive.org scandata parsing, MRC triage, and D1 mirrors."""

from __future__ import annotations

import io
from pathlib import Path

import pymupdf as fitz
import pytest
from PIL import Image

from akshara.extraction.pipeline import _refuse_jbig2_masked_pages
from akshara.rubric import profile_pdf_and_select_canary
from akshara.source.archive_originals import (
    _download_archive_file,
    _pair_correlation,
    _select_derivative_pdf,
    _select_jp2_zip,
    _select_scandata_entry,
    access_leaves,
)
from akshara.source.pdf_ingest import (
    compute_optimal_render_zoom,
    inspect_and_render_page,
    inspect_page_optical_dpi,
)


def test_archive_scandata_variants_and_metadata_selectors():
    jp2s = ["book_0001.jp2", "book_0002.jp2", "book_0003.jp2", "book_0004.jp2"]
    # Element-style Scribe XML with 0-based leafNum vs 1-based JP2 filenames
    scribe_xml = """
    <bookData><pageData>
      <page><leafNum>0</leafNum><addToAccessFormats>false</addToAccessFormats></page>
      <page><leafNum>1</leafNum><addToAccessFormats>true</addToAccessFormats></page>
      <page><leafNum>2</leafNum><addToAccessFormats>true</addToAccessFormats></page>
      <page><leafNum>3</leafNum><addToAccessFormats>true</addToAccessFormats></page>
    </pageData></bookData>
    """
    leaves = access_leaves(jp2s, scribe_xml, expected_page_count=3)
    assert leaves == ["book_0002.jp2", "book_0003.jp2", "book_0004.jp2"]

    files = [
        {"name": "item_bw.pdf", "size": "900000"},
        {"name": "item.pdf", "size": "400000"},
        {"name": "item_raw_jp2.zip", "size": "90000000"},
        {"name": "item_jp2.zip", "size": "30000000"},
        {"name": "scandata.zip", "size": "12000"},
    ]
    deriv_entry = _select_derivative_pdf("item", files)
    jp2_entry = _select_jp2_zip("item", files)
    scandata_entry = _select_scandata_entry("item", files)
    assert deriv_entry is not None and deriv_entry["name"] == "item.pdf"
    assert jp2_entry is not None and jp2_entry["name"] == "item_jp2.zip"
    assert scandata_entry is not None and scandata_entry["name"] == "scandata.zip"


def test_native_pixel_adaptive_zoom_and_mrc_optical_triage(tmp_path: Path):
    # 1. Small octavo trim (360 x 576 pt = 5x8 in) embedding a 2000 x 3200 px (400 PPI) camera scan:
    # Fixed 300 DPI would downsample to 1500 x 2400; adaptive zoom renders 1:1 at 2000 x 3200!
    octavo_pdf = tmp_path / "octavo.originals.pdf"
    img = Image.new("RGB", (2000, 3200), color=(250, 248, 242))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    doc = fitz.open()
    page = doc.new_page(width=360, height=576)
    page.insert_image(page.rect, stream=buf.getvalue())
    doc.save(octavo_pdf)
    doc.close()

    pf = inspect_and_render_page(octavo_pdf, 1, tmp_path / "p1.png", dpi=300)
    assert pf.render_px == (2000, 3200)
    assert pf.native_optical_dpi is not None and 395.0 <= pf.native_optical_dpi <= 405.0

    # 2. 1-pt-per-px scan PDF (2600 x 4200 pt wrapping 2600 x 4200 px): clamped cleanly to max_long_px=3600
    huge_pt_pdf = tmp_path / "one_pt_per_px.pdf"
    img_big = Image.new("RGB", (2600, 4200), color=(255, 255, 255))
    buf_big = io.BytesIO()
    img_big.save(buf_big, format="JPEG", quality=80)
    doc2 = fitz.open()
    p2 = doc2.new_page(width=2600, height=4200)
    p2.insert_image(p2.rect, stream=buf_big.getvalue())
    doc2.save(huge_pt_pdf)
    doc2.close()
    with fitz.open(huge_pt_pdf) as d2:
        zoom, _ = compute_optimal_render_zoom(d2[0], dpi=300)
        assert round(4200 * zoom) == 3600

    # 3. Low-DPI derivative PDF triggers source_quality_warning in triage-pdf
    low_pdf = tmp_path / "derivative.pdf"
    img_low = Image.new("RGB", (600, 900), color=(240, 240, 240))
    buf_low = io.BytesIO()
    img_low.save(buf_low, format="JPEG", quality=70)
    doc3 = fitz.open()
    p3 = doc3.new_page(width=432, height=648)
    p3.insert_image(p3.rect, stream=buf_low.getvalue())
    doc3.save(low_pdf)
    doc3.close()
    triage = profile_pdf_and_select_canary(low_pdf)
    assert triage["source_quality_warning"] is not None
    assert "fetch-archive" in triage["source_quality_warning"]

    # 4. A 1-bit black-and-white scan is flagged for lost strokes, but JBIG2 digit substitution is claimed only
    # when the PDF actually uses JBIG2 (this one is Flate-compressed).
    bw_pdf = tmp_path / "bitonal.pdf"
    buf_bw = io.BytesIO()
    Image.new("1", (1800, 2700), color=1).save(buf_bw, format="PNG")
    doc4 = fitz.open()
    p4 = doc4.new_page(width=432, height=648)
    p4.insert_image(p4.rect, stream=buf_bw.getvalue())
    doc4.save(bw_pdf)
    doc4.close()
    warning = profile_pdf_and_select_canary(bw_pdf)["source_quality_warning"]
    assert warning is not None and "1-bit black-and-white" in warning and "JBIG2" not in warning

    # 5. Internet Archive MRC pages keep glyph shapes in a JBIG2 soft mask on a JPEG 2000 foreground; the mask
    # swaps look-alike digits (Dutt p. 314: print 15,043, mask 15,048). It must be detected through the SMask,
    # and not reported once a clean camera image is drawn on top (our .originals.pdf files).
    mrc_pdf = tmp_path / "mrc.pdf"
    fg = io.BytesIO()
    Image.new("L", (900, 1350), color=40).save(fg, format="PNG")
    mask = io.BytesIO()
    Image.new("L", (900, 1350), color=255).save(mask, format="PNG")
    doc5 = fitz.open()
    p5 = doc5.new_page(width=432, height=648)
    fg_xref = p5.insert_image(p5.rect, stream=fg.getvalue(), mask=mask.getvalue())
    smask_xref = int(doc5.xref_get_key(fg_xref, "SMask")[1].split()[0])
    doc5.xref_set_key(smask_xref, "Filter", "/JBIG2Decode")
    assert inspect_page_optical_dpi(p5)["uses_jbig2"] is True
    with pytest.raises(ValueError, match="JBIG2 mask"):
        _refuse_jbig2_masked_pages(doc5, [1], mrc_pdf)
    clean = io.BytesIO()
    Image.new("L", (900, 1350), color=250).save(clean, format="PNG")
    p5.insert_image(p5.rect, stream=clean.getvalue(), overlay=True)
    doc5.save(mrc_pdf)
    doc5.close()
    with fitz.open(mrc_pdf) as d5:
        assert inspect_page_optical_dpi(d5[0])["uses_jbig2"] is False
        _refuse_jbig2_masked_pages(d5, [1], mrc_pdf)

    blank_pdf = Image.new("L", (200, 300), color=255)
    blank_jp2 = Image.new("L", (200, 300), color=248)
    assert _pair_correlation(blank_pdf, blank_jp2) == 1.0

    # Sparse flyleaf with <1% ink (e.g., corner call-number mark) + subtle JP2 shading gradient
    sparse_pdf = Image.new("L", (192, 288), color=255)
    sparse_jp2 = Image.new("L", (192, 288), color=155)
    for y in range(288):
        shade = 155 - int(6 * (y / 288))
        for x in range(192):
            sparse_jp2.putpixel((x, y), shade)
    for y in range(252, 258):
        for x in range(155, 170):
            sparse_pdf.putpixel((x, y), 0)
            sparse_jp2.putpixel((x, y), 20)
    assert _pair_correlation(sparse_pdf, sparse_jp2) >= 0.90


def test_download_archive_file_d1_mirror_fallback_on_500(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    payload = b"%PDF-1.7\nhello world\n"
    seen_urls: list[str] = []

    class _FakeResp:
        def __init__(self, status_code: int, body: bytes = b"") -> None:
            self.status_code = status_code
            self._body = body

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *args: object) -> bool:
            return False

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def iter_content(self, chunk_size: int = 1024) -> list[bytes]:
            return [self._body]

    def _fake_get(url: str, **kwargs: object) -> _FakeResp:
        seen_urls.append(url)
        if url.startswith("https://archive.org/download/"):
            return _FakeResp(500)
        return _FakeResp(200, payload)

    monkeypatch.setattr("akshara.source.archive_originals.requests.get", _fake_get)
    monkeypatch.setattr("akshara.source.archive_originals.time.sleep", lambda *_a, **_kw: None)

    out = _download_archive_file(
        "testitem",
        {"name": "testitem.pdf", "size": len(payload)},
        tmp_path,
        meta={"d1": "ia601809.us.archive.org", "dir": "/23/items/testitem"},
    )
    assert out == tmp_path / "testitem.pdf"
    assert out.read_bytes() == payload
    assert seen_urls == [
        "https://archive.org/download/testitem/testitem.pdf",
        "https://ia601809.us.archive.org/23/items/testitem/testitem.pdf",
    ]

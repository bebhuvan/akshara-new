"""Tests for native-pixel optical DPI ingest, Archive.org scandata parsing, Orientalist & Indic
script validation, cap-height & grouped footnotes, orphan provenance, contributor-ready plate markers,
TOC landmark consolidation, and Gemini/Qwen provider configuration.
"""

from __future__ import annotations

import io
import json
import shutil
import zipfile
from pathlib import Path

import pymupdf as fitz
import pytest
from PIL import Image

from akshara.compiler.book_ast import build_book_ast
from akshara.compiler.library_staging import compile_all_formats
from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.core.scripts import script_histogram
from akshara.extraction.pipeline import _refuse_jbig2_masked_pages
from akshara.providers.base import BatchItemRequest, ProviderRequest
from akshara.providers.gemini import GeminiProvider
from akshara.providers.openai_compat import OpenAICompatProvider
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
from akshara.validation.scripts_and_orthography import validate_scripts_and_orthography


def _setup_mini_repo(tmp_path: Path) -> RepoPaths:
    src_root = RepoPaths.from_root().root
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(src_root / sub, tmp_path / sub)
    return RepoPaths.from_root(tmp_path)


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


def test_indo_persian_romanization_and_vedic_indic_combining_marks():
    blocks = [
        {
            "block_id": "p0010-b0001",
            "page_number": 10,
            "type": "body",
            "plain_text": (
                "The Mughal ṣūbahdār, qāżī, and bakhshī administered khāliṣah lands under "
                "Muḥammad Muʿazzam and Ġāzī-ud-dīn Ḫān (ẕāt and sawār ranks, ʿāmil, ʾiqtāʿ)."
            ),
        },
        {
            "block_id": "p0010-b0002",
            "page_number": 10,
            "type": "body",
            "plain_text": "सहस्र॑शीर्षा॒ पुरु॑षः सहस्रा॒क्षः सहस्र॑पात् । धर्मक्षेत्रे कुरुक्षेत्रे",
        },
        {
            "block_id": "p0010-b0003",
            "page_number": 10,
            "type": "body",
            "plain_text": "ಕರ್ನಾಟಕ ರಾಜ್ಯದ ಇತಿಹಾಸ ಮತ್ತು ಶಾಸನಗಳು ಕನ್ನಡ ಭಾಷೆ",
        },
    ]
    items = validate_scripts_and_orthography(blocks)
    assert items == []
    hist = script_histogram("ﷺ اردو शीर्षा॒")
    assert hist.get("arabic", 0) >= 5
    assert hist.get("devanagari", 0) == 3


def test_gemini_safety_batch_and_qwen_dashscope_high_res_payload(tmp_path: Path):
    img_path = tmp_path / "leaf.png"
    Image.new("RGB", (64, 64), color=(255, 255, 255)).save(img_path)

    gem = GeminiProvider(model="gemini-3.8-flash", api_key="test-key")
    req = ProviderRequest(
        prompt="Extract page",
        schema_name="page_extract_wire",
        image_paths=[str(img_path)],
        settings={"thinking_level": "minimal", "media_resolution": "ultra_high"},
    )
    batch_line = gem.build_batch_jsonl_line(BatchItemRequest(key="p1", request=req))
    assert batch_line["request"]["generation_config"]["thinking_config"]["thinking_level"] == "low"
    assert len(batch_line["request"]["safety_settings"]) == 4
    assert all(s["threshold"] == "BLOCK_NONE" for s in batch_line["request"]["safety_settings"])

    qwen = OpenAICompatProvider("qwen_cloud", "qwen3.8-flash", api_key="test-key")
    qwen_body = qwen._build_payload(req, embed_schema_in_prompt=True)
    assert qwen_body["vl_high_resolution_images"] is True
    assert qwen_body["enable_thinking"] is False


def test_cap_height_footnotes_grouped_symbols_orphan_provenance_and_plate_markers(tmp_path: Path):
    repo = _setup_mini_repo(tmp_path)
    cfg = BookConfig(
        book_id="apparatus-plate-test",
        title="Thorburn & Buchanan Apparatus Test",
        authors=["Test Editor"],
        publication_year=1886,
        collection="indian-economic-history",
    )
    cfg.save(paths=repo)

    run_dir = repo.run_dir("apparatus-plate-test", "run-v1", kind="canonical")
    envelope = {
        "version": "block-ir-v2",
        "book_id": "apparatus-plate-test",
        "run_id": "run-v1",
        "source_pdf_sha256": "b" * 64,
        "page_count": 3,
        "pages": [
            {
                "page_number": 1,
                "printed_folio": None,
                "status": "extracted",
                "page_orientation": "upright",
                "source_page_sha256": "1" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 2,
                "printed_folio": "14",
                "status": "extracted",
                "page_orientation": "upright",
                "source_page_sha256": "2" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 3,
                "printed_folio": "15",
                "status": "extracted",
                "page_orientation": "upright",
                "source_page_sha256": "3" * 64,
                "warning_codes": [],
            },
        ],
        "blocks": [
            # Outer cover full-leaf blank artifact -> must be filtered
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "illustration",
                "bbox": [0, 0, 1000, 1000],
                "tagged_text": "[Illustration]",
                "plain_text": "[Illustration]",
                "style_spans": [],
            },
            # Page 2 (folio 14): Chapter 1 + ellipsis `* * *` + bare `districts,*` + `tervals, †` + grouped note + orphan note
            {
                "block_id": "p0002-b0001",
                "page_number": 2,
                "reading_order": 1,
                "type": "heading",
                "heading_level": 1,
                "bbox": [100, 80, 900, 130],
                "tagged_text": "CHAPTER I.",
                "plain_text": "CHAPTER I.",
                "style_spans": [],
            },
            # Tiny decorative printer rule -> must be filtered
            {
                "block_id": "p0002-b0002",
                "page_number": 2,
                "reading_order": 2,
                "type": "illustration",
                "bbox": [450, 140, 550, 148],
                "tagged_text": "[Illustration]",
                "plain_text": "[Illustration]",
                "style_spans": [],
            },
            {
                "block_id": "p0002-b0003",
                "page_number": 2,
                "reading_order": 3,
                "type": "body",
                "bbox": [100, 170, 900, 420],
                "tagged_text": "Wives and cattle * * * *\nDivided into eight districts,* paid at intervals, † under § 12.",
                "plain_text": "Wives and cattle * * * *\nDivided into eight districts,* paid at intervals, † under § 12.",
                "style_spans": [],
            },
            {
                "block_id": "p0002-b0004",
                "page_number": 2,
                "reading_order": 4,
                "type": "footnote",
                "note_label": "*, †",
                "bbox": [100, 760, 900, 820],
                "tagged_text": "* Consolidated note for districts and intervals.",
                "plain_text": "* Consolidated note for districts and intervals.",
                "style_spans": [],
            },
            {
                "block_id": "p0002-b0005",
                "page_number": 2,
                "reading_order": 5,
                "type": "footnote",
                "note_label": None,
                "continues_from_prev": False,
                "bbox": [100, 830, 900, 890],
                "tagged_text": "‡ Genuine orphan note whose callout was torn off.",
                "plain_text": "‡ Genuine orphan note whose callout was torn off.",
                "style_spans": [],
            },
            # Page 3 (folio 15): Above-plate caption + engraved map
            {
                "block_id": "p0003-b0001",
                "page_number": 3,
                "reading_order": 1,
                "type": "caption",
                "bbox": [200, 80, 800, 120],
                "tagged_text": "PLATE II. — Map of the Brahmaputra Tea Tracts.",
                "plain_text": "PLATE II. — Map of the Brahmaputra Tea Tracts.",
                "style_spans": [],
            },
            {
                "block_id": "p0003-b0002",
                "page_number": 3,
                "reading_order": 2,
                "type": "illustration",
                "bbox": [80, 140, 920, 890],
                "tagged_text": "[Illustration]\nEngraved folding map of Upper Assam.",
                "plain_text": "[Illustration]\nEngraved folding map of Upper Assam.",
                "style_spans": [],
            },
        ],
    }
    atomic_write_json(run_dir / "ir" / "blocks.json", envelope)

    manifest = compile_all_formats("apparatus-plate-test", "run-v1", paths=repo)
    ed_dir = Path(manifest["edition_root"])
    ast_doc = json.loads(Path(manifest["outputs"]["book_ast"]).read_text(encoding="utf-8"))
    md_text = Path(manifest["outputs"]["markdown"]).read_text(encoding="utf-8")
    onepage_html = Path(manifest["outputs"]["onepage_html"]).read_text(encoding="utf-8")
    web_files = list((ed_dir / "web").rglob("*.html"))
    web_html = "\n".join(p.read_text(encoding="utf-8") for p in web_files)

    # 1. Decorative rule & cover artifact filtered; only 1 genuine figure emitted with clean Map placeholder!
    assert len(ast_doc["figures_index"]) == 1
    expected_marker = "[Map: PLATE II. — Map of the Brahmaputra Tea Tracts. (p. 15, scan leaf 3)]"
    assert expected_marker in md_text
    assert expected_marker in web_html
    assert expected_marker in onepage_html

    # 2. Ellipsis `* * * *` and `§ 12` untouched, while `districts,*` and `intervals, †` both linked to fn-001!
    assert "cattle * * * *" in web_html
    assert "§ 12" in web_html
    assert 'href="#sec-01-fn-001"' in web_html or 'href="#sec-02-fn-001"' in web_html

    # 3. Genuine orphan footnote carries explicit `[Unlinked note, p. 14]` provenance across all formats!
    assert "[Unlinked note, p. 14]" in web_html
    assert "[Unlinked note, p. 14]" in md_text
    assert "[Unlinked note, p. 14]" in onepage_html
    with zipfile.ZipFile(manifest["outputs"]["epub3"]) as zf:
        epub_xhtml = "\n".join(zf.read(n).decode("utf-8") for n in zf.namelist() if n.endswith(".xhtml"))
    assert expected_marker in epub_xhtml
    assert "[Unlinked note, p. 14]" in epub_xhtml


def test_toc_anchoring_rejects_alphabetical_index_and_consolidates_analytic_parts(tmp_path: Path):
    repo = _setup_mini_repo(tmp_path)
    cfg = BookConfig(
        book_id="toc-slice-test",
        title="TOC Slicing Guard Test",
        authors=["Test Editor"],
        publication_year=1890,
        collection="indian-economic-history",
    )
    cfg.save(paths=repo)

    # Case A: Alphabetical "INDEX TO CONTENTS." jumping non-monotonically (97 -> 93 -> 18 -> 76)
    # Must NOT override explicit CHAPTER I / CHAPTER II headings!
    pages_alpha = [
        {
            "page_number": 1,
            "printed_folio": "ix",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "1" * 64,
            "warning_codes": [],
        },
        {
            "page_number": 2,
            "printed_folio": "1",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "2" * 64,
            "warning_codes": [],
        },
        {
            "page_number": 3,
            "printed_folio": "18",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "3" * 64,
            "warning_codes": [],
        },
        {
            "page_number": 4,
            "printed_folio": "76",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "4" * 64,
            "warning_codes": [],
        },
        {
            "page_number": 5,
            "printed_folio": "93",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "5" * 64,
            "warning_codes": [],
        },
        {
            "page_number": 6,
            "printed_folio": "97",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "6" * 64,
            "warning_codes": [],
        },
    ]
    blocks_alpha = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [100, 80, 900, 120],
            "tagged_text": "INDEX TO CONTENTS.",
            "plain_text": "INDEX TO CONTENTS.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 2,
            "type": "toc_entry",
            "bbox": [100, 140, 900, 170],
            "tagged_text": "Agrarian courts ... 97",
            "plain_text": "Agrarian courts ... 97",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0003",
            "page_number": 1,
            "reading_order": 3,
            "type": "toc_entry",
            "bbox": [100, 180, 900, 210],
            "tagged_text": "Bankruptcy law ... 93",
            "plain_text": "Bankruptcy law ... 93",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0004",
            "page_number": 1,
            "reading_order": 4,
            "type": "toc_entry",
            "bbox": [100, 220, 900, 250],
            "tagged_text": "Cattle mortgages ... 18",
            "plain_text": "Cattle mortgages ... 18",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0005",
            "page_number": 1,
            "reading_order": 5,
            "type": "toc_entry",
            "bbox": [100, 260, 900, 290],
            "tagged_text": "Debt statistics ... 76",
            "plain_text": "Debt statistics ... 76",
            "style_spans": [],
        },
        {
            "block_id": "p0002-b0001",
            "page_number": 2,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [100, 80, 900, 130],
            "tagged_text": "CHAPTER I. — THE TRACTS.",
            "plain_text": "CHAPTER I. — THE TRACTS.",
            "style_spans": [],
        },
        {
            "block_id": "p0002-b0002",
            "page_number": 2,
            "reading_order": 2,
            "type": "body",
            "bbox": [100, 150, 900, 400],
            "tagged_text": "Opening prose.",
            "plain_text": "Opening prose.",
            "style_spans": [],
        },
        {
            "block_id": "p0004-b0001",
            "page_number": 4,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [100, 80, 900, 130],
            "tagged_text": "CHAPTER II. — REMEDIES.",
            "plain_text": "CHAPTER II. — REMEDIES.",
            "style_spans": [],
        },
        {
            "block_id": "p0004-b0002",
            "page_number": 4,
            "reading_order": 2,
            "type": "body",
            "bbox": [100, 150, 900, 400],
            "tagged_text": "Second chapter prose.",
            "plain_text": "Second chapter prose.",
            "style_spans": [],
        },
    ]
    env_alpha = {
        "version": "block-ir-v2",
        "book_id": "toc-slice-test",
        "run_id": "alpha-run",
        "source_pdf_sha256": "c" * 64,
        "page_count": 6,
        "pages": pages_alpha,
        "blocks": blocks_alpha,
    }
    ast_alpha = build_book_ast(cfg, env_alpha, paths=repo)
    sec_titles = [s["title"] for s in ast_alpha["sections"]]
    assert any("CHAPTER I" in t for t in sec_titles)
    assert any("CHAPTER II" in t for t in sec_titles)
    assert not any("Agrarian courts" in t for t in sec_titles)

    # Case B: Grouped Analytic TOC (Part headings above >28 sub-topics) consolidates into Part sections
    pages_analytic = [
        {
            "page_number": 1,
            "printed_folio": "vii",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "a" * 64,
            "warning_codes": [],
        },
    ] + [
        {
            "page_number": i + 2,
            "printed_folio": str(i + 1),
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": f"{i:064x}",
            "warning_codes": [],
        }
        for i in range(36)
    ]
    blocks_analytic: list[dict] = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [100, 60, 900, 90],
            "tagged_text": "CONTENTS.",
            "plain_text": "CONTENTS.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 2,
            "type": "heading",
            "heading_level": 2,
            "bbox": [100, 100, 900, 120],
            "tagged_text": "THE POVERTY OF INDIA",
            "plain_text": "THE POVERTY OF INDIA",
            "style_spans": [],
        },
    ]
    ro = 3
    for sub_i in range(1, 16):
        blocks_analytic.append(
            {
                "block_id": f"p0001-b{ro:04d}",
                "page_number": 1,
                "reading_order": ro,
                "type": "toc_entry",
                "bbox": [120, 120 + sub_i * 10, 900, 128 + sub_i * 10],
                "tagged_text": f"Subtopic {sub_i} ... {sub_i}",
                "plain_text": f"Subtopic {sub_i} ... {sub_i}",
                "style_spans": [],
            }
        )
        ro += 1
    blocks_analytic.append(
        {
            "block_id": f"p0001-b{ro:04d}",
            "page_number": 1,
            "reading_order": ro,
            "type": "heading",
            "heading_level": 2,
            "bbox": [100, 320, 900, 340],
            "tagged_text": "SPEECHES IN COMMONS",
            "plain_text": "SPEECHES IN COMMONS",
            "style_spans": [],
        }
    )
    ro += 1
    for sub_i in range(16, 33):
        blocks_analytic.append(
            {
                "block_id": f"p0001-b{ro:04d}",
                "page_number": 1,
                "reading_order": ro,
                "type": "toc_entry",
                "bbox": [120, 340 + (sub_i - 15) * 10, 900, 348 + (sub_i - 15) * 10],
                "tagged_text": f"Subtopic {sub_i} ... {sub_i}",
                "plain_text": f"Subtopic {sub_i} ... {sub_i}",
                "style_spans": [],
            }
        )
        ro += 1
    for pg in range(2, 38):
        blocks_analytic.append(
            {
                "block_id": f"p{pg:04d}-b0001",
                "page_number": pg,
                "reading_order": 1,
                "type": "body",
                "bbox": [100, 150, 900, 500],
                "tagged_text": f"Body text on folio {pg - 1}.",
                "plain_text": f"Body text on folio {pg - 1}.",
                "style_spans": [],
            }
        )
    env_analytic = {
        "version": "block-ir-v2",
        "book_id": "toc-slice-test",
        "run_id": "analytic-run",
        "source_pdf_sha256": "d" * 64,
        "page_count": len(pages_analytic),
        "pages": pages_analytic,
        "blocks": blocks_analytic,
    }
    ast_analytic = build_book_ast(cfg, env_analytic, paths=repo)
    analytic_titles = [s["title"] for s in ast_analytic["sections"]]
    assert "THE POVERTY OF INDIA" in analytic_titles
    assert "SPEECHES IN COMMONS" in analytic_titles
    assert len(analytic_titles) <= 4


def test_vulgar_fraction_numerators_georgian_ordinals_and_leading_paragraph_callouts():
    from akshara.core.tags import extract_inline_markers
    from akshara.validation.apparatus_and_integrity import validate_apparatus_and_integrity

    assert (
        extract_inline_markers("For 5 Seers (3<sup>223</sup>⁄₁₀₀₀ lb.) and 43<sup>4</sup>/10 and 2<sup>d</sup> sort.")
        == []
    )
    assert extract_inline_markers("See statement<sup>1</sup> and table<sup>*</sup>.") == ["1", "*"]

    pages = [{"page_number": 1, "printed_folio": "94", "status": "extracted"}]
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "tagged_text": "2<sup>d</sup> sort: 43<sup>4</sup>⁄₁₀ seers in debt.” *",
            "plain_text": "2d sort: 434⁄₁₀ seers in debt.” *",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 2,
            "type": "body",
            "tagged_text": "† From 40 to 50 per cent. of owners are in debt.",
            "plain_text": "† From 40 to 50 per cent. of owners are in debt.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0003",
            "page_number": 1,
            "reading_order": 3,
            "type": "footnote",
            "note_label": "*",
            "tagged_text": "* Settlement Report, p. 12.",
            "plain_text": "* Settlement Report, p. 12.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0004",
            "page_number": 1,
            "reading_order": 4,
            "type": "footnote",
            "note_label": "†",
            "tagged_text": "† Jhang Gazetteer, p. 92.",
            "plain_text": "† Jhang Gazetteer, p. 92.",
            "style_spans": [],
        },
    ]
    issues = validate_apparatus_and_integrity(pages, blocks)
    assert issues == []


def test_cross_page_hyphen_join_list_item_callouts_and_toc_page_spans(tmp_path: Path):
    from akshara.validation.apparatus_and_integrity import validate_apparatus_and_integrity

    repo = _setup_mini_repo(tmp_path)
    cfg = BookConfig(
        book_id="cross-page-and-spans",
        title="Mughal & Peishwa Compiler Refinements",
        authors=["Test Editor"],
        publication_year=1920,
        collection="general-heritage",
    )
    cfg.save(paths=repo)

    pages = [
        {
            "page_number": 1,
            "printed_folio": None,
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "1" * 64,
            "warning_codes": [],
        },
        {
            "page_number": 2,
            "printed_folio": "ii",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "2" * 64,
            "warning_codes": [],
        },
        {
            "page_number": 3,
            "printed_folio": "1",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "3" * 64,
            "warning_codes": [],
        },
        {
            "page_number": 4,
            "printed_folio": "2",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "4" * 64,
            "warning_codes": [],
        },
        {
            "page_number": 5,
            "printed_folio": "13",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "5" * 64,
            "warning_codes": [],
        },
    ]
    blocks = [
        # Flyleaf scanner_residue with <unclear> stamp -> must NOT trigger unclear_ink_span review hotspot!
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "scanner_residue",
            "bbox": [400, 400, 600, 450],
            "tagged_text": "<unclear>LIBRARY</unclear>",
            "plain_text": "LIBRARY",
            "style_spans": [{"start": 0, "end": 7, "style": "unclear", "text": "LIBRARY"}],
        },
        # Page 2: TOC with em-dash ranges (`1—12`, `13--24`), running syllabus summary, and MS key note
        {
            "block_id": "p0002-b0001",
            "page_number": 2,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [100, 60, 900, 90],
            "tagged_text": "CONTENTS.",
            "plain_text": "CONTENTS.",
            "style_spans": [],
        },
        {
            "block_id": "p0002-b0002",
            "page_number": 2,
            "reading_order": 2,
            "type": "heading",
            "heading_level": 2,
            "bbox": [100, 100, 900, 120],
            "tagged_text": "LECTURE I.",
            "plain_text": "LECTURE I.",
            "style_spans": [],
        },
        {
            "block_id": "p0002-b0003",
            "page_number": 2,
            "reading_order": 3,
            "type": "toc_entry",
            "bbox": [100, 130, 900, 155],
            "tagged_text": "The Government and Aims ... 1—12",
            "plain_text": "The Government and Aims ... 1—12",
            "style_spans": [],
        },
        {
            "block_id": "p0002-b0004",
            "page_number": 2,
            "reading_order": 4,
            "type": "heading",
            "heading_level": 2,
            "bbox": [100, 170, 900, 190],
            "tagged_text": "LECTURE II.",
            "plain_text": "LECTURE II.",
            "style_spans": [],
        },
        {
            "block_id": "p0002-b0005",
            "page_number": 2,
            "reading_order": 5,
            "type": "toc_entry",
            "bbox": [100, 200, 900, 225],
            "tagged_text": "The Treasury Departments ... 13--24",
            "plain_text": "The Treasury Departments ... 13--24",
            "style_spans": [],
        },
        {
            "block_id": "p0002-b0006",
            "page_number": 2,
            "reading_order": 6,
            "type": "footnote",
            "note_label": None,
            "bbox": [100, 800, 900, 850],
            "tagged_text": "<i>Z.</i> means British Museum Persian MS. Or. 1641.",
            "plain_text": "Z. means British Museum Persian MS. Or. 1641.",
            "style_spans": [],
        },
        # Page 3 (folio 1) -> Page 4 (folio 2): blockquote continuing across page turn with soft hyphen
        {
            "block_id": "p0003-b0001",
            "page_number": 3,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 2,
            "bbox": [100, 80, 900, 110],
            "tagged_text": "LECTURE I.",
            "plain_text": "LECTURE I.",
            "style_spans": [],
        },
        {
            "block_id": "p0003-b0002",
            "page_number": 3,
            "reading_order": 2,
            "type": "heading",
            "heading_level": 3,
            "bbox": [100, 120, 900, 150],
            "tagged_text": "The Government and Aims.",
            "plain_text": "The Government and Aims.",
            "style_spans": [],
        },
        {
            "block_id": "p0003-b0003",
            "page_number": 3,
            "reading_order": 3,
            "type": "blockquote",
            "continues_to_next": True,
            "bbox": [120, 200, 880, 850],
            "tagged_text": "The imperial chronicler describes the adminis-",
            "plain_text": "The imperial chronicler describes the adminis-",
            "style_spans": [],
        },
        {
            "block_id": "p0004-b0001",
            "page_number": 4,
            "reading_order": 1,
            "type": "body",
            "continues_from_prev": True,
            "bbox": [120, 100, 880, 300],
            "tagged_text": "tration of the provinces in detail.",
            "plain_text": "tration of the provinces in detail.",
            "style_spans": [],
        },
        # Page 5 (folio 13): Lecture II with list_item carrying footnote callout †
        {
            "block_id": "p0005-b0001",
            "page_number": 5,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 2,
            "bbox": [100, 80, 900, 110],
            "tagged_text": "LECTURE II.",
            "plain_text": "LECTURE II.",
            "style_spans": [],
        },
        {
            "block_id": "p0005-b0002",
            "page_number": 5,
            "reading_order": 2,
            "type": "heading",
            "heading_level": 3,
            "bbox": [100, 120, 900, 150],
            "tagged_text": "The Treasury Departments.",
            "plain_text": "The Treasury Departments.",
            "style_spans": [],
        },
        {
            "block_id": "p0005-b0003",
            "page_number": 5,
            "reading_order": 3,
            "type": "list_item",
            "bbox": [100, 180, 900, 220],
            "tagged_text": "13. <i>Charandhari khánah</i> (?) <sup>†</sup>",
            "plain_text": "13. Charandhari khánah (?) †",
            "style_spans": [],
        },
        {
            "block_id": "p0005-b0004",
            "page_number": 5,
            "reading_order": 4,
            "type": "footnote",
            "note_label": "†",
            "bbox": [100, 800, 900, 850],
            "tagged_text": "<sup>†</sup> A supercargo (<i>Wilson</i>, 103).",
            "plain_text": "† A supercargo (Wilson, 103).",
            "style_spans": [],
        },
    ]

    assert validate_apparatus_and_integrity(pages, blocks) == []

    envelope = {
        "version": "block-ir-v2",
        "book_id": "cross-page-and-spans",
        "run_id": "run-v1",
        "source_pdf_sha256": "e" * 64,
        "page_count": 5,
        "pages": pages,
        "blocks": blocks,
    }
    ast_doc = build_book_ast(cfg, envelope, paths=repo)
    sec_titles = [s["title"] for s in ast_doc["sections"]]
    assert "LECTURE I: The Government and Aims" in sec_titles
    assert "LECTURE II: The Treasury Departments" in sec_titles

    lec1 = next(s for s in ast_doc["sections"] if "LECTURE I:" in s["title"])
    bq_nodes = [n for n in lec1["nodes"] if n["kind"] == "blockquote"]
    assert len(bq_nodes) == 1
    assert "administration" in bq_nodes[0]["tagged_text"]

    lec2 = next(s for s in ast_doc["sections"] if "LECTURE II:" in s["title"])
    assert len(lec2["footnotes"]) == 1
    assert lec2["footnotes"][0]["linked_from_block_id"] == "p0005-b0003"


def test_csx_mojibake_veto_candrabindu_side_by_side_footnotes_and_index_dedup(tmp_path: Path):
    from akshara.extraction.pipeline import _wire_has_csx_mojibake
    from akshara.validation.apparatus_and_integrity import validate_apparatus_and_integrity

    assert _wire_has_csx_mojibake({"blocks": [{"text": "Mahģpāla and Raṇaœţra in Rāḃhā"}]}) is True
    assert _wire_has_csx_mojibake({"blocks": [{"text": "Mahīpāla and Raṇaśūra in Rāḍhā"}]}) is False
    # Second variant, seen on Smith's Early History of India (1924): "Mahmšd", "PŁros", "Mahāvaṃőa".
    assert _wire_has_csx_mojibake({"blocks": [{"text": "the forces of PŁros and the raids of Mahmšd"}]}) is True
    assert _wire_has_csx_mojibake({"blocks": [{"text": "the forces of Pōros and the raids of Mahmūd"}]}) is False
    assert _wire_has_csx_mojibake({"blocks": [{"text": "Rājpšt warriors and Mahmšd raids"}]}) is True
    assert _wire_has_csx_mojibake({"blocks": [{"text": 'Russ. kot", koška ; Boh. kot, kotè'}]}) is False

    epigraphy_blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "type": "body",
            "plain_text": "om̐ namo buddhāya; ppaḿ in Fleet's notation; Csoma de Kőrös at the Asiatic Society.",
        }
    ]
    assert validate_scripts_and_orthography(epigraphy_blocks) == []

    repo = _setup_mini_repo(tmp_path)
    cfg = BookConfig(
        book_id="epigraphy-monograph",
        title="The Pālas Monograph Test",
        authors=["R. D. Banerji"],
        publication_year=1915,
        collection="general-heritage",
        declared_scripts=["Latin", "Devanagari", "Bengali"],
    )
    cfg.save(paths=repo)

    pages = [
        {
            "page_number": i,
            "printed_folio": str(i),
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": f"{i:064x}",
            "warning_codes": [],
        }
        for i in range(1, 6)
    ]
    blocks = [
        # Page 1: Volume drop-head + CHAPTER I. + Introduction. + body with 2 callouts + two-up horizontal footnote
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [100, 60, 900, 90],
            "tagged_text": "The Pālas of Bengal.",
            "plain_text": "The Pālas of Bengal.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 2,
            "type": "heading",
            "heading_level": 1,
            "bbox": [100, 100, 900, 130],
            "tagged_text": "CHAPTER I.",
            "plain_text": "CHAPTER I.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0003",
            "page_number": 1,
            "reading_order": 3,
            "type": "heading",
            "heading_level": 2,
            "bbox": [100, 140, 900, 170],
            "tagged_text": "Introduction.",
            "plain_text": "Introduction.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0004",
            "page_number": 1,
            "reading_order": 4,
            "type": "body",
            "bbox": [100, 190, 900, 500],
            "tagged_text": "First grant<sup>6</sup> and palm-leaf colophon.<sup>7</sup>",
            "plain_text": "First grant6 and palm-leaf colophon.7",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0005",
            "page_number": 1,
            "reading_order": 5,
            "type": "footnote",
            "note_label": "6",
            "bbox": [100, 800, 900, 840],
            "tagged_text": "<sup>6</sup> J.A.S.B., 1900, p. 100.    <sup>7</sup> Cat. Bodleian Lib., Vol. II, p. 250.",
            "plain_text": "6 J.A.S.B., 1900, p. 100.    7 Cat. Bodleian Lib., Vol. II, p. 250.",
            "style_spans": [],
        },
        # Page 2-3: Plates section with individual PLATE XXIX heading that must NOT split chapter
        {
            "block_id": "p0002-b0001",
            "page_number": 2,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 2,
            "bbox": [100, 80, 900, 120],
            "tagged_text": "PLATES TO ILLUSTRATE",
            "plain_text": "PLATES TO ILLUSTRATE",
            "style_spans": [],
        },
        {
            "block_id": "p0002-b0002",
            "page_number": 2,
            "reading_order": 2,
            "type": "heading",
            "heading_level": 1,
            "bbox": [100, 140, 900, 170],
            "tagged_text": "PLATE XXIX.",
            "plain_text": "PLATE XXIX.",
            "style_spans": [],
        },
        {
            "block_id": "p0002-b0003",
            "page_number": 2,
            "reading_order": 3,
            "type": "illustration",
            "bbox": [100, 200, 900, 850],
            "tagged_text": "[Illustration]\nCopper-plate grant of Dharmapāla.",
            "plain_text": "[Illustration]\nCopper-plate grant of Dharmapāla.",
            "style_spans": [],
        },
        # Pages 4-5: Multi-page INDEX with repeated running INDEX. headings
        {
            "block_id": "p0004-b0001",
            "page_number": 4,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [100, 80, 900, 120],
            "tagged_text": "INDEX.",
            "plain_text": "INDEX.",
            "style_spans": [],
        },
        {
            "block_id": "p0004-b0002",
            "page_number": 4,
            "reading_order": 2,
            "type": "body",
            "bbox": [100, 140, 900, 800],
            "tagged_text": "Dharmapāla, 12, 18.",
            "plain_text": "Dharmapāla, 12, 18.",
            "style_spans": [],
        },
        {
            "block_id": "p0005-b0001",
            "page_number": 5,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [100, 80, 900, 120],
            "tagged_text": "INDEX.",
            "plain_text": "INDEX.",
            "style_spans": [],
        },
        {
            "block_id": "p0005-b0002",
            "page_number": 5,
            "reading_order": 2,
            "type": "body",
            "bbox": [100, 140, 900, 800],
            "tagged_text": "Nārāyaṇapāla, 24, 30.",
            "plain_text": "Nārāyaṇapāla, 24, 30.",
            "style_spans": [],
        },
    ]

    assert validate_apparatus_and_integrity(pages, blocks) == []

    env = {
        "version": "block-ir-v2",
        "book_id": "epigraphy-monograph",
        "run_id": "run-v1",
        "source_pdf_sha256": "f" * 64,
        "page_count": 5,
        "pages": pages,
        "blocks": blocks,
    }
    ast_doc = build_book_ast(cfg, env, paths=repo)
    sec_titles = [s["title"] for s in ast_doc["sections"]]
    assert sec_titles == ["CHAPTER I: Introduction.", "PLATES TO ILLUSTRATE", "INDEX."]
    assert len(ast_doc["sections"][0]["footnotes"]) == 2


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

"""Regression tests for zero-trust pre-flight audit fixes in akshara_new."""

from __future__ import annotations

import gzip
import io
import json
import shutil
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pymupdf as fitz
from PIL import Image, ImageDraw

from akshara.compiler.book_ast import build_book_ast
from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.core.cost import CostLedger
from akshara.core.paths import RepoPaths
from akshara.core.scripts import normalize_declared_scripts, script_of_codepoint
from akshara.extraction.hotspot_verifier import (
    _match_column_strip_correction,
    collect_table_column_strip_targets,
    verify_existing_run_hotspots,
)
from akshara.extraction.normalize import normalize_wire_page
from akshara.extraction.pipeline import (
    _backup_page_matches_primary,
    _count_page_unclear_spans,
    _fix_upside_down_prerotated_page,
    _rescue_failed_page,
    _rescue_recitation_split_bands,
    run_extraction_pipeline,
)
from akshara.providers import MockProvider, ProviderError, ProviderErrorKind, ProviderSuccess
from akshara.source.archive_originals import (
    _decode_scandata_bytes,
    _fetch_single_zip_member_via_http_range,
    _parse_central_directory_entries,
    _parse_eocd,
    _scandata_leaf_for_printed_folio,
    _select_jp2_zip,
    access_leaves,
)
from akshara.source.pdf_ingest import _detect_sideways_hint
from akshara.source.sideways_table import detect_sideways_orientation
from akshara.validation.scripts_and_orthography import validate_scripts_and_orthography
from akshara.validation.tables import (
    detect_table_column_bounds_norm,
    group_table_blocks,
    parse_colonial_number,
    render_stitched_column_strip_crop,
    validate_tables,
)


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


def test_tables_carried_over_brought_forward_and_compound_colonial_units() -> None:
    def _row(bid: str, pnum: int, role: str, cols: list[str]) -> dict:
        return {
            "block_id": bid,
            "page_number": pnum,
            "type": "table_row",
            "table_role": role,
            "bbox": [50, 100, 950, 130],
            "cells": [{"text": c, "plain_text": c, "tagged_text": c, "colspan": 1, "rowspan": 1} for c in cols],
            "plain_text": " | ".join(cols),
            "tagged_text": " | ".join(cols),
        }

    # 1. Carried over + Brought forward across page break must NOT double count 300
    multi_page = [
        _row("r1", 1, "header", ["District", "Revenue"]),
        _row("r2", 1, "data", ["Burdwan", "100"]),
        _row("r3", 1, "data", ["Nadia", "200"]),
        _row("r4", 1, "subtotal", ["Carried over", "300"]),
        _row("r5", 2, "subtotal", ["Brought forward", "300"]),
        _row("r6", 2, "data", ["Dacca", "400"]),
        _row("r7", 2, "total", ["Total", "700"]),
    ]
    assert validate_tables(multi_page) == []

    # 2. Compound weights (Mds/Srs/Ch 1:40:16) and Bengal land (Bighas/Kathas/Chhataks 1:20:16)
    mds_table = [
        _row("m1", 1, "header", ["Crop", "Mds.", "Srs.", "Ch.", "Bighas", "Kathas", "Ch."]),
        _row("m2", 1, "data", ["Rice", "1", "25", "10", "2", "15", "12"]),
        _row("m3", 1, "data", ["Wheat", "2", "30", "12", "1", "10", "8"]),
        _row("m4", 1, "total", ["Total", "4", "16", "6", "4", "6", "4"]),
    ]
    assert validate_tables(mds_table) == []

    # 3. Bengali numerals and currency fraction signs
    assert parse_colonial_number("১,২৩,৪৫৬") == 123456.0
    assert parse_colonial_number("৴") == 1 / 16.0
    assert parse_colonial_number("৷৷") == 0.5
    assert parse_colonial_number("৫৷৷") == 5.5
    assert parse_colonial_number("১২৷৴") == 12.0 + 5 / 16.0


def test_book_ast_drops_repeated_continuation_header_rows() -> None:
    def _row(bid: str, pnum: int, role: str, cols: list[str]) -> dict:
        return {
            "block_id": bid,
            "page_number": pnum,
            "reading_order": 1,
            "type": "table_row",
            "table_role": role,
            "bbox": [50, 100, 950, 130],
            "cells": [{"text": c, "plain_text": c, "tagged_text": c, "colspan": 1, "rowspan": 1} for c in cols],
            "plain_text": " | ".join(cols),
            "tagged_text": " | ".join(cols),
            "continues_from_prev": pnum > 1 and bid == "b3",
            "continues_to_next": pnum == 1 and bid == "b2",
        }

    cfg = BookConfig(
        book_id="ast-tbl-test",
        title="Table AST",
        authors=["Author"],
        collection="indian-economic-history",
    )
    envelope = {
        "book_id": "ast-tbl-test",
        "run_id": "r1",
        "page_count": 2,
        "pages": [
            {"page_number": 1, "status": "extracted", "printed_folio": "1"},
            {"page_number": 2, "status": "extracted", "printed_folio": "2"},
        ],
        "blocks": [
            _row("b1", 1, "header", ["District", "Amount"]),
            _row("b2", 1, "data", ["Burdwan", "100"]),
            _row("b3", 2, "header", ["District", "Amount"]),
            _row("b4", 2, "data", ["Nadia", "200"]),
        ],
    }
    ast = build_book_ast(cfg, envelope, paths=RepoPaths.from_root())
    tables = [n for sec in ast["sections"] for n in sec["nodes"] if n["kind"] == "table"]
    assert len(tables) == 1
    assert len(tables[0]["header_rows"]) == 1
    assert len(tables[0]["body_rows"]) == 2
    assert any("[[FOLIO:2:2]]" in r["cells"][0]["tagged_text"] for r in tables[0]["body_rows"])


def test_modi_script_and_wilson_declared_scripts() -> None:
    assert script_of_codepoint(0x1160E) == "modi"
    assert normalize_declared_scripts(["Latin", "Devanagari", "Modi"]) == frozenset()
    modi_word = "\U0001160e\U0001163f\U00011626\U00011632"
    blocks = [
        {"block_id": "b1", "page_number": 10, "type": "paragraph", "tagged_text": modi_word, "plain_text": modi_word}
    ]
    assert validate_scripts_and_orthography(blocks, declared_scripts=["Latin", "Devanagari", "Modi"]) == []

    wilson = BookConfig.load("glossary-judicial-revenue-terms-wilson-1855", paths=RepoPaths.from_root())
    for required in ("Oriya", "Telugu", "Tamil", "Kannada", "Malayalam", "Modi"):
        assert required in wilson.declared_scripts


def test_same_tier_live_retry_and_band_split_before_model_downgrade(tmp_path: Path) -> None:
    png_path = tmp_path / "p0013.png"
    Image.new("RGB", (400, 600), (252, 250, 245)).save(png_path)
    raw_dir = tmp_path / "raw_pages"
    raw_dir.mkdir(parents=True)
    pf = SimpleNamespace(source_page_sha256="sha-p13", witness_text="")
    ledger = CostLedger(tmp_path / "cost_ledger.jsonl", ceiling_usd=2.0)

    calls: list[tuple[str, int]] = []
    sec_called: list[str] = []

    class _FakeGeminiPrimary:
        name = "gemini"
        model = "gemini-4-hydrogen"

        def generate(self, req):
            max_tok = int(req.settings.get("max_output_tokens") or 0)
            calls.append((self.model, max_tok))
            if len(calls) == 1:
                # First live 65k retry hits MAX_TOKENS
                assert max_tok == 65536
                return ProviderError(ProviderErrorKind.MAX_TOKENS, "hit 65k")
            # Same-tier 2-band split calls follow on primary BEFORE secondary fallback
            return ProviderSuccess(
                data={
                    "printed_folio": "13",
                    "page_orientation": "upright",
                    "warning_codes": [],
                    "blocks": [{"type": "body", "bbox": [50, 100, 900, 800], "text": f"Band {len(calls)} prose."}],
                },
                raw_response={},
                provenance={"provider": "gemini", "model": self.model, "cost_estimate_usd": 0.001},
            )

    sec = MockProvider(model="gemini-3.6-flash", responder=lambda _r: sec_called.append("downgraded") or {})
    pnum, p_rec, _ = _rescue_failed_page(
        pnum=13,
        err=ProviderError(ProviderErrorKind.UNKNOWN, "batch shard transient failure"),
        png_path=png_path,
        pf=pf,
        total_pdf_pages=100,
        primary_provider=_FakeGeminiPrimary(),
        secondary_fallback=sec,
        system_prompt="sys",
        raw_dir=raw_dir,
        ledger=ledger,
    )
    assert pnum == 13
    assert p_rec["status"] == "extracted"
    assert p_rec["provenance"]["model"] == "gemini-4-hydrogen"
    assert sec_called == []
    assert calls[0] == ("gemini-4-hydrogen", 65536)
    assert len(calls) == 3  # 1x live 65k retry + 2x primary 2-band split


def test_grid_anchored_column_strip_target_and_hotspot_correction(tmp_path: Path) -> None:
    repo_src = RepoPaths.from_root().root
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(repo_src / sub, tmp_path / sub)
    repo = RepoPaths.from_root(tmp_path)
    (repo.books_dir / "tbl-grid").mkdir(parents=True)
    cfg = BookConfig(
        book_id="tbl-grid",
        title="Grid Test",
        authors=["Author"],
        collection="indian-economic-history",
        active_run_id="r1",
    )
    cfg.save(paths=repo)

    # Render synthetic 5-column ruled PDF table whose Total row sits near y=680..740
    pdf_path = repo.sources_dir / "tbl-grid.originals.pdf"
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    pg = doc.new_page(width=600, height=800)
    pg.draw_rect(fitz.Rect(60, 80, 540, 560), width=1.2)
    for x in (200, 285, 370, 455):
        pg.draw_line(fitz.Point(x, 80), fitz.Point(x, 560), width=1.2)
    pg.insert_text((70, 540), "Total 100", fontsize=11)
    doc.save(pdf_path)
    doc.close()

    with fitz.open(pdf_path) as d2:
        pix = d2[0].get_pixmap(dpi=150, alpha=False)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    bounds = detect_table_column_bounds_norm(img, [100, 100, 900, 700], 5)
    assert len(bounds) == 6
    assert bounds[0] == 100 and bounds[-1] == 900
    assert abs(bounds[1] - 333) <= 8

    def _row(bid: str, role: str, y0: int, y1: int, vals: list[str]) -> dict:
        return {
            "block_id": bid,
            "page_number": 1,
            "reading_order": int(bid[-1]),
            "type": "table_row",
            "table_role": role,
            "bbox": [100, y0, 900, y1],
            "cells": [{"text": v, "plain_text": v, "tagged_text": v, "colspan": 1, "rowspan": 1} for v in vals],
            "plain_text": " | ".join(vals),
            "tagged_text": " | ".join(vals),
        }

    blocks = [
        _row("p0001-b0001", "header", 100, 150, ["Taluk", "A", "B", "C", "D"]),
        _row("p0001-b0002", "data", 160, 220, ["Mangalore", "10", "—", "50", "5"]),
        _row("p0001-b0003", "data", 230, 290, ["Bantwal", "20", "30", "15", "7"]),
        _row("p0001-b0004", "total", 650, 700, ["Total", "30", "40", "65", "12"]),
    ]
    targets = collect_table_column_strip_targets(blocks)
    assert len(targets) == 1
    assert targets[0]["col_idx"] == 2
    assert targets[0]["y_range_no_total"][1] < 650  # Total row excluded per Law D22

    strip_meta = render_stitched_column_strip_crop(
        pdf_path,
        page_number=1,
        table_bbox=targets[0]["table_bbox"],
        col_count=5,
        target_col=2,
        header_and_data_y_norm=tuple(targets[0]["y_range_no_total"]),
        out_png=tmp_path / "strip.png",
        dpi=150,
    )
    assert strip_meta["total_row_excluded"] is True
    assert strip_meta["window_cols"] == [2, 3, 4]
    assert Path(strip_meta["strip_png"]).is_file()

    run_dir = repo.run_dir("tbl-grid", "r1", kind="canonical")
    (run_dir / "ir").mkdir(parents=True)
    atomic_write_json(
        run_dir / "ir" / "blocks.json",
        {
            "version": "block-ir-v2",
            "book_id": "tbl-grid",
            "run_id": "r1",
            "page_count": 1,
            "pages": [{"page_number": 1, "status": "extracted", "page_orientation": "upright"}],
            "blocks": blocks,
        },
    )

    def _strip_responder(_req):
        return {
            "printed_folio": "1",
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [
                {
                    "type": "table_row",
                    "table_role": "data",
                    "bbox": [10, 50, 990, 200],
                    "cells": [{"text": "Mangalore"}, {"text": "—"}, {"text": "10"}, {"text": "50"}],
                    "text": "Mangalore | — | 10 | 50",
                },
                {
                    "type": "table_row",
                    "table_role": "data",
                    "bbox": [10, 210, 990, 350],
                    "cells": [{"text": "Bantwal"}, {"text": "20"}, {"text": "30"}, {"text": "15"}],
                    "text": "Bantwal | 20 | 30 | 15",
                },
            ],
        }

    summary = verify_existing_run_hotspots(
        "tbl-grid",
        verify_id="v1",
        provider_override=MockProvider(model="mock-v1", responder=_strip_responder),
        paths=repo,
    )
    assert summary["proposed_corrections_count"] == 1
    proposal = json.loads(Path(summary["proposal_path"]).read_text(encoding="utf-8"))
    corr = proposal["corrections"][0]
    assert corr["block_id_hint"] == "p0001-b0002"
    assert [c["text"] for c in corr["replacement_cells"]] == ["Mangalore", "—", "10", "50", "5"]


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
    repo_src = RepoPaths.from_root().root
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(repo_src / sub, tmp_path / sub)
    repo = RepoPaths.from_root(tmp_path)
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


def test_pre_decimal_buchanan_agrarian_and_weight_validators() -> None:
    def _row(bid: str, role: str, cols: list[str]) -> dict:
        return {
            "block_id": bid,
            "page_number": 1,
            "type": "table_row",
            "table_role": role,
            "bbox": [50, 100, 950, 130],
            "cells": [{"text": c, "plain_text": c, "tagged_text": c, "colspan": 1, "rowspan": 1} for c in cols],
            "plain_text": " | ".join(cols),
            "tagged_text": " | ".join(cols),
        }

    # 1 Candy = 20 Maunds = 40 Seers; 1 Mudy = 40 Hanies; 1 Acre = 40 Guntas = 16 Anas
    ok_rows = [
        _row("r1", "header", ["District", "Candies", "Maunds", "Seers", "Mudies", "Hanies", "Acres", "Guntas", "Anas"]),
        _row("r2", "data", ["Mangalore", "1", "15", "30", "2", "35", "4", "25", "10"]),
        _row("r3", "data", ["Bantwal", "2", "10", "20", "1", "20", "3", "20", "8"]),
        _row("r4", "total", ["Total", "4", "6", "10", "4", "15", "8", "6", "2"]),
    ]
    assert validate_tables(ok_rows) == []

    # Preserve Law D22: a real 1-Mudy discrepancy still surfaces a table_total_mismatch without rewriting digits
    bad_rows = [
        _row("r1", "header", ["District", "Mudies", "Hanies"]),
        _row("r2", "data", ["A", "2", "35"]),
        _row("r3", "data", ["B", "1", "20"]),
        _row("r4", "total", ["Total", "5", "15"]),
    ]
    bad_items = validate_tables(bad_rows)
    assert len(bad_items) == 1
    assert bad_items[0].category == "table_total_mismatch"


def test_verifier_seam_fixes_across_tables_strips_rescue_swap_and_ast(tmp_path: Path) -> None:
    import struct

    def _row(bid: str, pnum: int, role: str, cols: list[str], bbox: list[int] | None = None, ro: int = 1) -> dict:
        return {
            "block_id": bid,
            "page_number": pnum,
            "reading_order": ro,
            "type": "table_row",
            "table_role": role,
            "bbox": bbox or [50, 100, 950, 130],
            "cells": [{"text": c, "plain_text": c, "tagged_text": c, "colspan": 1, "rowspan": 1} for c in cols],
            "plain_text": " | ".join(cols),
            "tagged_text": " | ".join(cols),
        }

    # 1. Bug 1.1 + 5.5: blank compound total cells do not fabricate 0-0-0; non-numeric compound falls back to single col;
    # Bengali `\u09f8\u09f9` == 0.75 and `৳ ১২৫` == 125.0; margin_note skipped in group_table_blocks.
    assert abs((parse_colonial_number("\u09f8\u09f9") or 0.0) - 0.75) < 1e-6
    assert abs((parse_colonial_number("৳ ১২৫") or 0.0) - 125.0) < 1e-6
    mixed_rows = [
        _row("r1", 1, "header", ["District", "Candies", "Maunds", "Seers", "Value"]),
        _row("r2", 1, "data", ["10", "5", "2", "10", "100"]),
        _row("r3", 1, "data", ["20", "Cumba.", "1", "10", "50"]),
        _row("r4", 1, "total", ["99", "", "—", "", "150"]),
    ]
    m_items = validate_tables(mixed_rows)
    assert not any("0-0-0" in it.message for it in m_items)
    assert any(it.message.startswith("Column 1 states total 99") for it in m_items)

    cont_blocks = [
        _row("p1r1", 1, "header", ["Taluc", "Families"], ro=1),
        _row("p1r2", 1, "data", ["A", "10"], ro=2),
        {"block_id": "p2m1", "page_number": 2, "reading_order": 1, "type": "margin_note", "plain_text": "CHAP. XIX."},
        _row("p2r1", 2, "header", ["Taluc", "Families"], ro=2),
        _row("p2r2", 2, "data", ["B", "20"], ro=3),
        _row("p2r3", 2, "total", ["Total", "30"], ro=4),
    ]
    assert len(group_table_blocks(cont_blocks)) == 1

    # 2. Bug 3.1 + 3.3: Compound strip target, Law D22 subtotal masking, [y0,x0,x1,y1] quirk, duplicate stubs & colspan
    wire_y0x0 = {
        "printed_folio": "307",
        "page_orientation": "upright",
        "warning_codes": [],
        "blocks": [
            {
                "type": "table_row",
                "table_role": "header",
                "bbox": [122, 28, 770, 155],
                "cells": [{"text": "Crop"}, {"text": "Pagodas"}, {"text": "Fanams"}, {"text": "Anas"}],
            },
            {
                "type": "table_row",
                "table_role": "data",
                "bbox": [155, 28, 770, 195],
                "cells": [{"text": "1st Ragy"}, {"text": "1"}, {"text": "2"}, {"text": "3"}],
            },
            {
                "type": "table_row",
                "table_role": "subtotal",
                "bbox": [195, 28, 770, 230],
                "cells": [{"text": "Total"}, {"text": "1"}, {"text": "2"}, {"text": "3"}],
            },
            {
                "type": "table_row",
                "table_role": "data",
                "bbox": [230, 28, 770, 270],
                "cells": [{"text": "1st Ragy"}, {"text": "4"}, {"text": "5"}, {"text": "6"}],
            },
            {
                "type": "table_row",
                "table_role": "total",
                "bbox": [270, 28, 770, 310],
                "cells": [{"text": "General Total"}, {"text": "9"}, {"text": "0"}, {"text": "0"}],
            },
        ],
    }
    _, n_y0x0 = normalize_wire_page(wire_y0x0, page_number=333, page_count=400, source_page_sha256="s")
    assert n_y0x0[0]["bbox"] == [28, 122, 770, 155]
    strip_targets = collect_table_column_strip_targets(n_y0x0)
    assert len(strip_targets) == 1
    assert strip_targets[0]["y_range_no_total"][1] < 270
    assert strip_targets[0]["mask_y_spans_norm"] == [(195, 230)]
    # Duplicate stub `"1st Ragy"` at index 1 (second occurrence) should match only that row when diff is on 2nd row
    z_blks = [
        {
            "type": "table_row",
            "table_role": "data",
            "cells": [{"text": "1st Ragy"}, {"text": "1"}, {"text": "2"}, {"text": "3"}],
        },
        {
            "type": "table_row",
            "table_role": "data",
            "cells": [{"text": "1st Ragy"}, {"text": "4"}, {"text": "8"}, {"text": "6"}],
        },
    ]
    matched = _match_column_strip_correction(strip_targets[0], z_blks, [2, 3, 4])
    assert matched is not None and matched[0]["block_id"] == "p0333-b0004"

    # 3. Bug 2.1 + 2.2: Quality-vetoed 65k live retry escalates to primary 2-band split + preserves continues_*
    png_path = tmp_path / "dense.png"
    im = Image.new("RGB", (300, 500), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.rectangle((20, 40, 280, 200), fill=(0, 0, 0))
    d.rectangle((20, 280, 280, 460), fill=(0, 0, 0))
    im.save(png_path)
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    pf = SimpleNamespace(source_page_sha256="sha-v", witness_text="Clean long historical text " * 60)
    ledger = CostLedger(tmp_path / "ledger.jsonl", ceiling_usd=2.0)

    class _VetoThenSplit:
        name = "gemini"
        model = "gemini-4-hydrogen"

        def __init__(self) -> None:
            self.n = 0

        def generate(self, req):
            self.n += 1
            if self.n == 1:
                # 65k retry returns empty blocks -> quality-vetoed
                return ProviderSuccess(
                    data={"printed_folio": "1", "page_orientation": "upright", "warning_codes": [], "blocks": []},
                    raw_response={},
                    provenance={"provider": "gemini", "model": self.model, "cost_estimate_usd": 0.001},
                )
            return ProviderSuccess(
                data={
                    "printed_folio": "1",
                    "page_orientation": "upright",
                    "warning_codes": [],
                    "blocks": [
                        {
                            "type": "body",
                            "bbox": [50, 50, 900, 900],
                            "text": " ".join(f"segment{self.n}word{chr(97 + (k % 26))}{k}" for k in range(120)),
                            "continues_from_prev": self.n == 2,
                            "continues_to_next": self.n == 3,
                        }
                    ],
                },
                raw_response={},
                provenance={"provider": "gemini", "model": self.model, "cost_estimate_usd": 0.001},
            )

    sec_calls: list[str] = []
    sec = MockProvider(model="gemini-3.6-flash", responder=lambda _r: sec_calls.append("bad") or {})
    _, rec_split, blk_split = _rescue_failed_page(
        pnum=1,
        err=ProviderError(ProviderErrorKind.TIMEOUT, "batch timeout"),
        png_path=png_path,
        pf=pf,
        total_pdf_pages=10,
        primary_provider=_VetoThenSplit(),
        secondary_fallback=sec,
        system_prompt="sys",
        raw_dir=raw_dir,
        ledger=ledger,
    )
    assert rec_split["status"] == "extracted"
    assert sec_calls == []
    assert blk_split[0]["continues_from_prev"] is True and blk_split[-1]["continues_to_next"] is True

    # Empty half-band on inked half is rejected instead of silently dropping 50% of the page
    class _EmptyBotBand:
        name = "gemini"
        model = "gemini-4-hydrogen"

        def __init__(self) -> None:
            self.n = 0

        def generate(self, req):
            self.n += 1
            blks = (
                [
                    {
                        "type": "body",
                        "bbox": [50, 50, 900, 900],
                        "text": " ".join(f"topprose{chr(97 + (k % 26))}{k}" for k in range(160)),
                    }
                ]
                if self.n == 1
                else []
            )
            return ProviderSuccess(
                data={"printed_folio": "1", "page_orientation": "upright", "warning_codes": [], "blocks": blks},
                raw_response={},
                provenance={"provider": "gemini", "model": self.model, "cost_estimate_usd": 0.001},
            )

    assert (
        _rescue_recitation_split_bands(
            pnum=2,
            png_path=png_path,
            pf=pf,
            total_pdf_pages=10,
            primary_provider=_EmptyBotBand(),
            system_prompt="sys",
            raw_dir=raw_dir,
            ledger=ledger,
        )
        is None
    )

    # 4. Bug 4.2 + 4.3 + 5.2 + 5.7: no unclear double-count on table_row cells, folio anchor on cont table,
    # access_leaves missing leafNum=0, ZIP64 EOCD & CD extra field
    assert _count_page_unclear_spans([_row("t1", 1, "data", ["<unclear>foo</unclear>"])]) == 1
    cfg_ast = BookConfig(
        book_id="ast-t",
        title="T",
        authors=["A"],
        collection="indian-economic-history",
    )
    env_ast = {
        "book_id": "ast-t",
        "run_id": "r",
        "page_count": 2,
        "pages": [
            {"page_number": 1, "status": "extracted", "printed_folio": "1"},
            {"page_number": 2, "status": "extracted", "printed_folio": "2"},
        ],
        "blocks": [
            _row("p0001-b0001", 1, "header", ["H1", "H2"], ro=1),
            _row("p0001-b0002", 1, "data", ["R1", "1"], ro=2),
            _row("p0002-b0001", 2, "header", ["H1", "H2"], ro=1),
            _row("p0002-b0002", 2, "data", ["R2", "2"], ro=2),
        ],
    }
    ast_check = build_book_ast(cfg_ast, env_ast, paths=RepoPaths.from_root())
    tbl_check = next(n for s in ast_check["sections"] for n in s["nodes"] if n["kind"] == "table")
    assert any("[[FOLIO:2:2]]" in r["cells"][0]["tagged_text"] for r in tbl_check["body_rows"])
    xml_no_0 = '<book><pageData><page leafNum="0"><addToAccessFormats>false</addToAccessFormats></page><page leafNum="1"><addToAccessFormats>true</addToAccessFormats></page><page leafNum="2"><addToAccessFormats>true</addToAccessFormats></page></pageData></book>'
    assert access_leaves(["b_0001.jp2", "b_0002.jp2"], xml_no_0) == ["b_0001.jp2", "b_0002.jp2"]

    eocd64 = struct.pack("<IQHHIIQQQQ", 0x06064B50, 44, 45, 45, 0, 0, 1, 1, 1234, 5_000_000_000)
    loc64 = struct.pack("<IIQI", 0x07064B50, 0, 1000, 1)
    eocd32 = struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, 1, 1, 0xFFFFFFFF, 0xFFFFFFFF, 0)
    assert _parse_eocd(eocd64 + loc64 + eocd32, 2000, 1000) == (5_000_000_000, 1234)
    z64_extra = struct.pack("<HHQQQ", 0x0001, 24, 999, 888, 6_000_000_123)
    cd_rec = (
        struct.pack(
            "<IHHHHHHIIIHHHHHII",
            0x02014B50,
            45,
            45,
            0,
            0,
            0,
            0,
            0,
            0xFFFFFFFF,
            0xFFFFFFFF,
            5,
            len(z64_extra),
            0,
            0,
            0,
            0,
            0xFFFFFFFF,
        )
        + b"a.jp2"
        + z64_extra
    )
    assert _parse_central_directory_entries(cd_rec) == [("a.jp2", 0, 888, 999, 6_000_000_123)]
    assert (
        _scandata_leaf_for_printed_folio(
            '<book><pageData><page leafNum="18"><pageNumber>ix</pageNumber></page></pageData></book>',
            "ix",
        )
        == 18
    )
    assert (
        _backup_page_matches_primary(
            {"printed_folio": "ix"},
            [{"type": "body", "plain_text": "alpha beta gamma delta epsilon zeta eta theta iota"}],
            {"printed_folio": "12"},
            [{"type": "body", "plain_text": "totally unrelated chapter prose"}],
        )
        is False
    )
    raw_flip_dir = tmp_path / "raw_flip"
    renders_flip = tmp_path / "renders_flip"
    raw_flip_dir.mkdir()
    renders_flip.mkdir()
    Image.new("RGB", (40, 40), (255, 255, 255)).save(renders_flip / "page_0220.oriented.png")
    atomic_write_json(
        raw_flip_dir / "page_0220.json",
        {"wire": {"page_orientation": "upside_down", "blocks": [{"type": "body", "bbox": [100, 200, 300, 350]}]}},
    )
    f_rec = {"page_number": 220, "page_orientation": "upside_down"}
    _fix_upside_down_prerotated_page(
        220, f_rec, [{"bbox": [100, 200, 300, 350]}], {220}, renders_flip, raw_dir=raw_flip_dir
    )
    assert json.loads((raw_flip_dir / "page_0220.json").read_text())["wire"]["page_orientation"] == "upright"


def test_split_folded_stub_subheaders_preserves_unsplit_braces() -> None:
    wire_p1 = {
        "printed_folio": "290",
        "page_orientation": "upright",
        "warning_codes": [],
        "blocks": [
            {
                "type": "table_row",
                "table_role": "header",
                "bbox": [50, 100, 950, 130],
                "text": " | | R.",
                "cells": [{"text": ""}, {"text": ""}, {"text": "R."}],
            },
            {
                "type": "table_row",
                "table_role": "data",
                "bbox": [50, 135, 950, 180],
                "text": "<sc>Civil Dept.</sc> :\nEuropeans\nEurasians } | 261 | 2,28,200",
                "cells": [
                    {"text": "<sc>Civil Dept.</sc> :\nEuropeans\nEurasians }"},
                    {"text": "261"},
                    {"text": "2,28,200"},
                ],
            },
            {
                "type": "table_row",
                "table_role": "data",
                "bbox": [50, 185, 950, 240],
                "text": "<sc>Military Dept.</sc> :\n(<i>a</i>) Pensd. :\nEuropeans } | 34 | 47,485",
                "cells": [
                    {"text": "<sc>Military Dept.</sc> :\n(<i>a</i>) Pensd. :\nEuropeans }"},
                    {"text": "34"},
                    {"text": "47,485"},
                ],
            },
            {
                "type": "table_row",
                "table_role": "subtotal",
                "bbox": [50, 245, 950, 280],
                "text": "<sc>Total</sc> {\nEuropeans } | 295 | 2,75,685",
                "cells": [
                    {"text": "<sc>Total</sc> {\nEuropeans }"},
                    {"text": "295"},
                    {"text": "2,75,685"},
                ],
            },
        ],
    }
    _, blocks_p1 = normalize_wire_page(wire_p1, page_number=1, page_count=2, source_page_sha256="a")
    assert [b["table_role"] for b in blocks_p1] == [
        "subheader",
        "data",
        "subheader",
        "subheader",
        "data",
        "subtotal",
    ]
    assert [c["plain_text"] for c in blocks_p1[0]["cells"]] == ["Civil Dept. :", "", "R."]
    assert blocks_p1[1]["cells"][0]["plain_text"] == "Europeans\nEurasians"
    assert blocks_p1[2]["cells"][0]["plain_text"] == "Military Dept. :"
    assert blocks_p1[3]["cells"][0]["plain_text"] == "(a) Pensd. :"
    assert blocks_p1[4]["cells"][0]["plain_text"] == "Europeans"
    assert blocks_p1[5]["cells"][0]["plain_text"] == "Total\nEuropeans"

    wire_p2 = {
        "printed_folio": "225",
        "page_orientation": "upright",
        "warning_codes": [],
        "blocks": [
            {
                "type": "table_row",
                "table_role": "data",
                "bbox": [50, 100, 950, 140],
                "text": "Alti-\ntudes { Degrees. | 10 | 3",
                "cells": [{"text": "Alti-\ntudes { Degrees."}, {"text": "10"}, {"text": "3"}],
            }
        ],
    }
    _, blocks_p2 = normalize_wire_page(wire_p2, page_number=2, page_count=2, source_page_sha256="b")
    assert len(blocks_p2) == 1
    assert blocks_p2[0]["cells"][0]["plain_text"] == "Alti-\ntudes { Degrees."


def test_table_run_width_padding_and_sideways_halfwidth_footer_guard(tmp_path: Path) -> None:
    wire = {
        "printed_folio": "290",
        "page_orientation": "upright",
        "warning_codes": [],
        "blocks": [
            {
                "type": "table_row",
                "table_role": "header",
                "bbox": [190, 90, 990, 130],
                "text": "R. 1,000 | R. 2,000",
                "cells": [{"text": "R. 1,000", "colspan": 2}, {"text": "R. 2,000", "colspan": 2}],
            },
            {
                "type": "table_row",
                "table_role": "subheader",
                "bbox": [90, 140, 300, 165],
                "text": "Dept. :",
                "cells": [{"text": "Dept. :"}],
            },
            {
                "type": "table_row",
                "table_role": "data",
                "bbox": [90, 170, 990, 200],
                "text": "Europeans }\nEurasians | 10 | 20 | 30 | 40",
                "cells": [
                    {"text": "Europeans }\nEurasians"},
                    {"text": "10"},
                    {"text": "20"},
                    {"text": "30"},
                    {"text": "40"},
                ],
            },
            {
                "type": "table_row",
                "table_role": "data",
                "bbox": [90, 205, 990, 235],
                "text": "Natives | 1 | 2 | 3 | 4",
                "cells": [{"text": "Natives"}, {"text": "1"}, {"text": "2"}, {"text": "3"}, {"text": "4"}],
            },
        ],
    }
    _, blocks = normalize_wire_page(wire, page_number=1, page_count=1, source_page_sha256="c")
    assert [c["plain_text"] for c in blocks[0]["cells"]] == ["", "R. 1,000", "R. 2,000"]
    assert len(blocks[1]["cells"]) == 5 and blocks[1]["cells"][0]["plain_text"] == "Dept. :"
    assert blocks[2]["cells"][0]["plain_text"] == "Europeans\nEurasians"

    # Portrait sideways leaf (rotated_ccw_90): full-width top rule (>45% height in rotated view) at left interior
    # vs half-width (38%) dense footer summary bars near right interior must still pick rotated_ccw_90.
    img = Image.new("L", (400, 600), 252)
    draw = ImageDraw.Draw(img)
    draw.rectangle((70, 60, 73, 540), fill=30)  # full-width header rule at top when rotated -90
    draw.rectangle((105, 60, 108, 540), fill=30)  # full-width subheader rule at top when rotated -90
    draw.rectangle((60, 420, 250, 520), fill=55)  # left stub ink
    for rx in range(290, 338, 8):  # heavy right-side summary lines spanning 40% of width (under 45%)
        draw.rectangle((rx, 180, rx + 2, 420), fill=35)
    p = tmp_path / "broadside_halfwidth_footer.png"
    img.save(p)
    assert detect_sideways_orientation(p) == "rotated_ccw_90"


def test_audit_hardening_alpha_notes_toc_jbig2_prerotate_and_scan_hash(tmp_path: Path) -> None:
    from akshara.compiler.book_ast import _infer_section_kind, _resolve_section_specs
    from akshara.proofing.ledger import load_proof_ledger, record_scan_checks
    from akshara.source.pdf_ingest import _top_layer_uses_jbig2
    from akshara.validation.apparatus_and_integrity import validate_apparatus_and_integrity

    src_root = RepoPaths.from_root().root
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(src_root / sub, tmp_path / sub)
    repo = RepoPaths.from_root(tmp_path)

    # 1. Alphabetic (<i>a</i>) footnote linking + numeric endnote separation
    cfg = BookConfig(
        book_id="alpha-notes-test",
        title="Indian Famines Test",
        authors=["Loveday"],
        collection="indian-economic-history",
    )
    cfg.save(paths=repo)
    env = {
        "version": "block-ir-v2",
        "book_id": "alpha-notes-test",
        "run_id": "run-1",
        "source_pdf_sha256": "a" * 64,
        "page_count": 2,
        "pages": [
            {"page_number": 1, "printed_folio": "1", "status": "extracted", "source_page_sha256": "1" * 64},
            {"page_number": 2, "printed_folio": "2", "status": "extracted", "source_page_sha256": "2" * 64},
        ],
        "blocks": [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "heading",
                "heading_level": 1,
                "bbox": [100, 100, 900, 160],
                "tagged_text": "CHAPTER I.",
                "plain_text": "CHAPTER I.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0002",
                "page_number": 1,
                "reading_order": 2,
                "type": "body",
                "bbox": [100, 200, 900, 450],
                "tagged_text": "Floods (<i>a</i>) and storms (<i>b</i>) caused scarcity.",
                "plain_text": "Floods (a) and storms (b) caused scarcity.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0003",
                "page_number": 1,
                "reading_order": 3,
                "type": "footnote",
                "note_label": "a",
                "bbox": [100, 750, 900, 820],
                "tagged_text": "(<i>a</i>) Report p. 12.",
                "plain_text": "(a) Report p. 12.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0004",
                "page_number": 1,
                "reading_order": 4,
                "type": "footnote",
                "note_label": "b",
                "bbox": [100, 830, 900, 900],
                "tagged_text": "(<i>b</i>) Gazette p. 44.",
                "plain_text": "(b) Gazette p. 44.",
                "style_spans": [],
            },
            {
                "block_id": "p0002-b0001",
                "page_number": 2,
                "reading_order": 1,
                "type": "body",
                "bbox": [100, 200, 900, 400],
                "tagged_text": "Further provincial remarks continued without new notes.",
                "plain_text": "Further provincial remarks continued without new notes.",
                "style_spans": [],
            },
        ],
    }
    ast_doc = build_book_ast(cfg, env, paths=repo)
    sec = ast_doc["sections"][0]
    assert sec["kind"] == "chapter"
    assert len(sec["footnotes"]) == 2
    assert all(not fn.get("is_unlinked") for fn in sec["footnotes"])
    app_items = validate_apparatus_and_integrity(env["pages"], env["blocks"])
    assert not any(it.category == "footnote_marker_mismatch" for it in app_items)

    # 2. _infer_section_kind does not mark <=8p main text or P.S. King catalogue as frontmatter/chapter
    assert _infer_section_kind("INDIAN FINANCE.", 3) == "chapter"
    assert _infer_section_kind("Title & Imprint", 3) == "frontmatter"
    assert _infer_section_kind("P. S. KING & SON, Westminster", 21) == "backmatter"

    # 3. _resolve_section_specs preserves Roman chapters and skips bracketed Roman headers `[V].` -> `V].`
    clean_blks = [
        {"block_id": "p0003-b1", "page_number": 3, "type": "heading", "heading_level": 1, "plain_text": "CONTENTS"},
        {"block_id": "p0003-b2", "page_number": 3, "type": "toc_entry", "plain_text": "I. First Essay . . . 1"},
        {"block_id": "p0003-b3", "page_number": 3, "type": "toc_entry", "plain_text": "II. Second Essay . . . 10"},
        {"block_id": "p0003-b4", "page_number": 3, "type": "toc_entry", "plain_text": "III. Third Essay . . . 20"},
        {"block_id": "p0005-b1", "page_number": 5, "type": "heading", "heading_level": 1, "plain_text": "First Essay"},
        {"block_id": "p0005-b2", "page_number": 5, "type": "body", "plain_text": "Text one."},
        {"block_id": "p0008-b1", "page_number": 8, "type": "heading", "heading_level": 1, "plain_text": "V]."},
        {
            "block_id": "p0014-b1",
            "page_number": 14,
            "type": "heading",
            "heading_level": 1,
            "plain_text": "Second Essay",
        },
        {"block_id": "p0014-b2", "page_number": 14, "type": "body", "plain_text": "Text two."},
        {"block_id": "p0024-b1", "page_number": 24, "type": "heading", "heading_level": 1, "plain_text": "Third Essay"},
        {"block_id": "p0024-b2", "page_number": 24, "type": "body", "plain_text": "Text three."},
    ]
    specs = _resolve_section_specs(tmp_path / "missing_map.json", clean_blks, {5: "1", 14: "10", 24: "20"}, 25)
    titles = [s["title"] for s in specs]
    assert any("First Essay" in t for t in titles) and any("Second Essay" in t for t in titles)
    assert not any("V]" in t for t in titles)

    # 4. _top_layer_uses_jbig2 checks array filters and `/Mask` references
    class _FakeDoc:
        def __init__(self) -> None:
            self.keys = {
                (10, "Filter"): ("array", "[/FlateDecode /JBIG2Decode]"),
                (20, "Filter"): ("name", "/JPXDecode"),
                (20, "SMask"): ("null", "null"),
                (20, "Mask"): ("xref", "21 0 R"),
                (21, "Filter"): ("name", "/JBIG2Decode"),
            }

        def xref_get_key(self, xref: int, key: str) -> tuple[str, str]:
            return self.keys.get((xref, key), ("null", "null"))

    fake_page = SimpleNamespace(parent=_FakeDoc())
    assert _top_layer_uses_jbig2(fake_page, 10) is True
    assert _top_layer_uses_jbig2(fake_page, 20) is True

    # 5. _fix_upside_down_prerotated_page is idempotent across resume (does not double-flip bboxes)
    renders_dir = tmp_path / "renders"
    raw_dir = tmp_path / "raw"
    renders_dir.mkdir()
    raw_dir.mkdir()
    im_pre = Image.new("RGB", (40, 20), (255, 255, 255))
    im_pre.save(renders_dir / "page_0001.oriented.png")
    wire_raw = {"printed_folio": "1", "page_orientation": "upside_down", "blocks": [{"bbox": [100, 200, 300, 400]}]}
    atomic_write_json(raw_dir / "page_0001.json", {"wire": wire_raw, "provenance": {}})
    p_rec = {"page_orientation": "upside_down"}
    p_blks = [{"bbox": [100, 200, 300, 400]}]
    _fix_upside_down_prerotated_page(1, p_rec, p_blks, {1}, renders_dir, raw_dir=raw_dir)
    assert p_blks[0]["bbox"] == [700, 600, 900, 800]
    saved_wire = json.loads((raw_dir / "page_0001.json").read_text())["wire"]
    assert saved_wire["prerotated_180_applied"] is True and saved_wire["page_orientation"] == "upright"
    # Second call simulates --resume with fresh oriented_png and saved raw JSON: bbox stays [700, 600, 900, 800]
    _fix_upside_down_prerotated_page(1, saved_wire, saved_wire["blocks"], {1}, renders_dir, raw_dir=raw_dir)
    assert saved_wire["blocks"][0]["bbox"] == [700, 600, 900, 800]

    # 6. record_scan_checks populates page_text_sha256 from post-correction blocks
    sc_path = tmp_path / "sc.json"
    atomic_write_json(
        sc_path,
        {
            "version": "scan-check-v1",
            "book_id": "alpha-notes-test",
            "check_id": "sc-1",
            "base_run_id": "run-1",
            "reviewer": "gemini-test",
            "checked_at": "2026-11-18T00:00:00Z",
            "checks": [
                {
                    "page_number": 1,
                    "block_id": "p0001-b0002",
                    "issue_code": "orthographic_diacritic_drift",
                    "verdict": "printed_as_read",
                }
            ],
        },
    )
    record_scan_checks(
        "alpha-notes-test",
        sc_path,
        pages=env["pages"],
        blocks=env["blocks"],
        paths=repo,
    )
    led = load_proof_ledger("alpha-notes-test", paths=repo)
    assert led["pages"]["1"]["page_text_sha256"] != ""
    assert led["pages"]["1"]["evidence"]["confirmed_block_ids"] == ["p0001-b0002"]

    # 7. Editing blocks invalidates machine_reread readiness when page_text_sha256 disagrees
    from akshara.validation.apparatus_and_integrity import evaluate_edition_readiness

    mutated_blks = [dict(b) for b in env["blocks"]]
    mutated_blks[1]["tagged_text"] = "Modified post-check prose."
    mutated_blks[1]["plain_text"] = "Modified post-check prose."
    stale_readiness = evaluate_edition_readiness(
        env["pages"], [], blocks=mutated_blks, proof_ledger=led, run_id="run-1"
    )
    assert stale_readiness["reread_page_count"] == 0 and stale_readiness["stale_proof_page_count"] == 1

    # 8. stage_public_library_bundle blocks recommended_gate='blocked_draft' (< 70 score) even when tier='community'
    import pytest

    from akshara.compiler.library_staging import stage_public_library_bundle

    ed_dir = repo.edition_dir("indian-economic-history", "alpha-notes-test")
    (ed_dir / "web").mkdir(parents=True, exist_ok=True)
    atomic_write_json(
        ed_dir / "edition_manifest.json",
        {"book_id": "alpha-notes-test", "edition_tier": "community", "rubric_score": 55.5, "run_id": "run-1"},
    )
    atomic_write_json(
        ed_dir / "rubric_score.json",
        {"book_id": "alpha-notes-test", "total_score": 55.5, "recommended_gate": "blocked_draft"},
    )
    with pytest.raises(ValueError, match="blocked/draft"):
        stage_public_library_bundle("indian-economic-history", "alpha-notes-test", tmp_path / "stage", paths=repo)

    # 9. Standalone `Note.—` after table_row never merges into an earlier prose footnote
    from akshara.compiler.section_notes import assemble_global_footnotes

    table_note_blks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "type": "footnote",
            "note_label": "1",
            "tagged_text": "1 Prose footnote text.",
            "plain_text": "1 Prose footnote text.",
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "type": "table_row",
            "tagged_text": "Total | 100",
            "plain_text": "Total | 100",
        },
        {
            "block_id": "p0001-b0003",
            "page_number": 1,
            "type": "footnote",
            "note_label": None,
            "tagged_text": "Note.—Separate table note.",
            "plain_text": "Note.—Separate table note.",
        },
    ]
    g_notes, _ = assemble_global_footnotes(table_note_blks, {}, {1: "1"}, set())
    assert len(g_notes) == 2 and "Note.—" not in g_notes[0]["tagged_text"]
    app_items = validate_apparatus_and_integrity(
        [{"page_number": 1, "status": "extracted"}],
        [
            {
                "block_id": "p0001-b0000",
                "page_number": 1,
                "type": "body",
                "tagged_text": "Ref<sup>1</sup>.",
                "plain_text": "Ref1.",
            },
            *table_note_blks,
        ],
    )
    assert not any(it.category == "footnote_marker_mismatch" for it in app_items)

    # 10. Etheridge spread APPENDIX+A, mixed-case Appendix ditto, double Roman dedup, and CJK leak veto
    from akshara.extraction.pipeline import _veto_corrupted_wire_page

    assert (
        _veto_corrupted_wire_page({"blocks": [{"type": "body", "text": "chyntes スインjoyned by Roe"}]})
        == "cjk_token_leak_veto"
    )
    spread_app_secs = _resolve_section_specs(
        tmp_path / "missing_spread.json",
        [
            {
                "block_id": "p0001-b1",
                "page_number": 1,
                "type": "heading",
                "heading_level": 1,
                "tagged_text": "REPORT",
                "plain_text": "REPORT",
            },
            {"block_id": "p0001-b2", "page_number": 1, "type": "body", "tagged_text": "Body.", "plain_text": "Body."},
            {
                "block_id": "p0002-b1",
                "page_number": 2,
                "type": "heading",
                "heading_level": 1,
                "tagged_text": "APPENDIX",
                "plain_text": "APPENDIX",
            },
            {
                "block_id": "p0002-b2",
                "page_number": 2,
                "type": "body",
                "tagged_text": "Left sheet.",
                "plain_text": "Left sheet.",
            },
            {
                "block_id": "p0003-b1",
                "page_number": 3,
                "type": "heading",
                "heading_level": 1,
                "tagged_text": "A.",
                "plain_text": "A.",
            },
            {
                "block_id": "p0003-b2",
                "page_number": 3,
                "type": "body",
                "tagged_text": "Right sheet.",
                "plain_text": "Right sheet.",
            },
            {
                "block_id": "p0004-b1",
                "page_number": 4,
                "type": "heading",
                "heading_level": 1,
                "tagged_text": "SEPARATE CORRESPONDENCE",
                "plain_text": "SEPARATE CORRESPONDENCE",
            },
            {"block_id": "p0004-b2", "page_number": 4, "type": "body", "tagged_text": "Corr.", "plain_text": "Corr."},
        ],
        {p: str(p) for p in range(1, 5)},
        4,
    )
    assert [(s["title"], s["kind"]) for s in spread_app_secs] == [
        ("REPORT", "chapter"),
        ("APPENDIX A", "appendix"),
        ("SEPARATE CORRESPONDENCE", "appendix"),
    ]

    ditto_toc_secs = _resolve_section_specs(
        tmp_path / "missing_ditto.json",
        [
            {
                "block_id": "p0001-b1",
                "page_number": 1,
                "type": "heading",
                "heading_level": 1,
                "tagged_text": "CONTENTS",
                "plain_text": "CONTENTS",
            },
            {
                "block_id": "p0001-b2",
                "page_number": 1,
                "type": "heading",
                "heading_level": 2,
                "tagged_text": "CHAPTER I.",
                "plain_text": "CHAPTER I.",
            },
            {
                "block_id": "p0001-b3",
                "page_number": 1,
                "type": "toc_entry",
                "tagged_text": "I.—Essays | 3",
                "plain_text": "I.—Essays | 3",
            },
            {
                "block_id": "p0001-b4",
                "page_number": 1,
                "type": "toc_entry",
                "tagged_text": "„ „ (2) | 4",
                "plain_text": "„ „ (2) | 4",
            },
            {
                "block_id": "p0001-b5",
                "page_number": 1,
                "type": "toc_entry",
                "tagged_text": "Appendix A. Rent | 5",
                "plain_text": "Appendix A. Rent | 5",
            },
            {
                "block_id": "p0001-b6",
                "page_number": 1,
                "type": "toc_entry",
                "tagged_text": "„ B. Land | 6",
                "plain_text": "„ B. Land | 6",
            },
            {"block_id": "p0003-b1", "page_number": 3, "type": "body", "tagged_text": "One.", "plain_text": "One."},
            {"block_id": "p0004-b1", "page_number": 4, "type": "body", "tagged_text": "Two.", "plain_text": "Two."},
            {
                "block_id": "p0005-b1",
                "page_number": 5,
                "type": "heading",
                "heading_level": 1,
                "tagged_text": "Appendix A.",
                "plain_text": "Appendix A.",
            },
            {"block_id": "p0005-b2", "page_number": 5, "type": "body", "tagged_text": "App A.", "plain_text": "App A."},
            {
                "block_id": "p0006-b1",
                "page_number": 6,
                "type": "heading",
                "heading_level": 1,
                "tagged_text": "Appendix B.",
                "plain_text": "Appendix B.",
            },
            {"block_id": "p0006-b2", "page_number": 6, "type": "body", "tagged_text": "App B.", "plain_text": "App B."},
        ],
        {1: "i", 3: "3", 4: "4", 5: "5", 6: "6"},
        6,
    )
    assert [s["title"] for s in ditto_toc_secs if s["start_page"] >= 3] == [
        "CHAPTER I: Essays",
        "CHAPTER I: Essays (2)",
        "Appendix A: Rent",
        "Appendix B: Land",
    ]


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
        center_rgb = cropped.convert("RGB").getpixel((cropped.width // 2, cropped.height // 2))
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
        top_rgb = rgb.getpixel((rgb.width // 2, rgb.height // 4))
        bot_rgb = rgb.getpixel((rgb.width // 2, (rgb.height * 3) // 4))
        assert top_rgb[2] > top_rgb[1] + 40
        assert bot_rgb[1] > bot_rgb[2] + 40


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
        assert (
            rgb.getpixel((rgb.width // 2, rgb.height // 4))[2] > rgb.getpixel((rgb.width // 2, rgb.height // 4))[1] + 40
        )
        assert (
            rgb.getpixel((rgb.width // 2, (rgb.height * 3) // 4))[1]
            > rgb.getpixel((rgb.width // 2, (rgb.height * 3) // 4))[2] + 40
        )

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
        assert (
            rgb.getpixel((rgb.width // 2, rgb.height // 4))[2] > rgb.getpixel((rgb.width // 2, rgb.height // 4))[1] + 40
        )
        assert (
            rgb.getpixel((rgb.width // 2, (rgb.height * 3) // 4))[1]
            > rgb.getpixel((rgb.width // 2, (rgb.height * 3) // 4))[2] + 40
        )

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
        assert (
            rgb.getpixel((rgb.width // 2, rgb.height // 4))[2] > rgb.getpixel((rgb.width // 2, rgb.height // 4))[1] + 40
        )
        assert (
            rgb.getpixel((rgb.width // 2, (rgb.height * 3) // 4))[1]
            > rgb.getpixel((rgb.width // 2, (rgb.height * 3) // 4))[2] + 40
        )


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
        assert (
            rgb.getpixel((rgb.width // 2, rgb.height // 4))[2] > rgb.getpixel((rgb.width // 2, rgb.height // 4))[1] + 40
        )
        assert (
            rgb.getpixel((rgb.width // 2, (rgb.height * 3) // 4))[1]
            > rgb.getpixel((rgb.width // 2, (rgb.height * 3) // 4))[2] + 40
        )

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
        assert (
            rgb.getpixel((rgb.width // 2, rgb.height // 4))[2] > rgb.getpixel((rgb.width // 2, rgb.height // 4))[1] + 40
        )
        assert (
            rgb.getpixel((rgb.width // 2, (rgb.height * 3) // 4))[1]
            > rgb.getpixel((rgb.width // 2, (rgb.height * 3) // 4))[2] + 40
        )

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

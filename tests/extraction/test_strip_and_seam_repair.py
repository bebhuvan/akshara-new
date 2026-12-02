"""Extraction tests for recitation band splits, column-strip verification, and seam repair."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pymupdf as fitz
from PIL import Image, ImageDraw

from akshara.compiler.book_ast import build_book_ast
from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.core.cost import CostLedger
from akshara.core.paths import RepoPaths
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
)
from akshara.providers import MockProvider, ProviderError, ProviderErrorKind, ProviderSuccess
from akshara.source.archive_originals import (
    _parse_central_directory_entries,
    _parse_eocd,
    _scandata_leaf_for_printed_folio,
    access_leaves,
)
from akshara.validation.tables import (
    detect_table_column_bounds_norm,
    group_table_blocks,
    parse_colonial_number,
    render_stitched_column_strip_crop,
    validate_tables,
)
from tests.conftest import setup_mini_repo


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
    repo = setup_mini_repo(tmp_path)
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

"""Comprehensive regression suite covering Wave 1, Wave 2, and Wave 3 architectural & Gemini upgrades."""

from __future__ import annotations

import json
import shutil
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pymupdf as fitz

from akshara.compiler.library_staging import compile_all_formats
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.core.pricing import ensure_priced_routes, estimate_cost_usd
from akshara.extraction.line_wraps import resolve_book_line_wraps
from akshara.extraction.normalize import (
    is_binder_signature,
    normalize_wire_page,
    solve_monotonic_folios,
    upgrade_colonial_table_blocks,
)
from akshara.extraction.pipeline import run_extraction_pipeline
from akshara.proofing import export_proofing_shards
from akshara.providers.base import BatchItemRequest, MockProvider, ProviderRequest
from akshara.providers.gemini import GeminiProvider, normalize_media_resolution
from akshara.validation.tables import merge_horizontal_spread_groups, validate_tables


def test_monotonic_folio_solver_filters_binder_signatures_and_interpolates_runs():
    assert is_binder_signature("b") is True
    assert is_binder_signature("G") is True
    assert is_binder_signature("2A") is True
    assert is_binder_signature("2 A") is True
    assert is_binder_signature("3 B") is True
    assert is_binder_signature("xii") is False
    assert is_binder_signature("314") is False

    pages = [
        {"page_number": 5, "printed_folio": "v"},
        {"page_number": 6, "printed_folio": "b"},  # Binder signature noise!
        {"page_number": 7, "printed_folio": "vii"},
        {"page_number": 20, "printed_folio": "1"},
        {"page_number": 21, "printed_folio": "G"},  # Octavo gathering mark!
        {"page_number": 22, "printed_folio": "3"},
    ]
    folios = solve_monotonic_folios(pages)
    assert folios[5] == "v"
    assert folios[6] == "vi"
    assert folios[7] == "vii"
    assert folios[20] == "1"
    assert folios[21] == "2"
    assert folios[22] == "3"


def test_heading_dehyphenation_and_inline_tag_preservation():
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 0,
            "type": "heading",
            "bbox": [100, 100, 900, 150],
            "tagged_text": "CHAPTER IV.—LAND REVENUE IN MAD-\nRAS.",
            "plain_text": "CHAPTER IV.—LAND REVENUE IN MAD-\nRAS.",
            "spans": [],
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "bbox": [100, 180, 900, 400],
            "tagged_text": "In Madras the <i>Govern-\nment</i> collected revenue directly.",
            "plain_text": "In Madras the Govern-\nment collected revenue directly.",
            "spans": [],
        },
        {
            "block_id": "p0002-b0001",
            "page_number": 2,
            "reading_order": 0,
            "type": "body",
            "bbox": [100, 100, 900, 300],
            "tagged_text": "The Government of Madras revised assessments.",
            "plain_text": "The Government of Madras revised assessments.",
            "spans": [],
        },
    ]
    resolved, report = resolve_book_line_wraps(blocks)
    assert resolved[0]["plain_text"] == "CHAPTER IV.—LAND REVENUE IN MADRAS."
    assert "<i>Government</i>" in resolved[1]["tagged_text"]
    assert report["verdicts"]["join"] >= 2


def test_leader_dot_rs_as_p_upgrade_and_2d_tomographic_pinpoint():
    # 1. Attested vs unattested leading-symbol callouts in table cells and colon-split folded stub guards (4f)
    from akshara.extraction.normalize import _split_folded_stub_subheaders

    attested_page = [
        {
            "block_id": "p0010-b0001",
            "page_number": 10,
            "reading_order": 0,
            "type": "table_row",
            "table_role": "data",
            "bbox": [100, 100, 900, 150],
            "tagged_text": "District | *8,875 | †3,449",
            "plain_text": "District | *8,875 | †3,449",
            "cells": [
                {"text": "District", "plain_text": "District", "colspan": 1, "rowspan": 1},
                {"text": "*8,875", "plain_text": "*8,875", "colspan": 1, "rowspan": 1},
                {"text": "†3,449", "plain_text": "†3,449", "colspan": 1, "rowspan": 1},
            ],
        },
        {
            "block_id": "p0010-b0002",
            "page_number": 10,
            "reading_order": 1,
            "type": "footnote",
            "note_label": "*",
            "bbox": [100, 800, 900, 850],
            "tagged_text": "<sup>*</sup> Revised return.",
            "plain_text": "* Revised return.",
        },
    ]
    upgraded = upgrade_colonial_table_blocks(attested_page)
    # `*` has a matching footnote on page 10 -> promoted; `†` has NO footnote -> stays bare!
    assert upgraded[0]["cells"][1]["text"] == "<sup>*</sup>8,875"
    assert upgraded[0]["cells"][2]["text"] == "†3,449"

    # Lowercase remainder (`gaz-03` p. 171) and braced remainder (`naoroji-1918` p. 316) must NOT split into subheaders.
    unsplit_lower = _split_folded_stub_subheaders(
        [
            {
                "block_id": "p0171-b0016",
                "page_number": 171,
                "type": "table_row",
                "table_role": "data",
                "cells": [
                    {
                        "text": "Building materials:\nstone, marble, cement, &c.",
                        "plain_text": "Building materials:\nstone, marble, cement, &c.",
                    },
                    {"text": "148,951", "plain_text": "148,951"},
                    {"text": "177,149", "plain_text": "177,149"},
                ],
            },
            {
                "block_id": "p0316-b0008",
                "page_number": 316,
                "type": "table_row",
                "table_role": "data",
                "cells": [
                    {
                        "text": "Number of Workmen in Large Works:\n{ Female...",
                        "plain_text": "Number of Workmen in Large Works:\n{ Female...",
                    },
                    {"text": "10", "plain_text": "10"},
                    {"text": "20", "plain_text": "20"},
                ],
            },
        ]
    )
    assert len(unsplit_lower) == 2
    assert all(b["table_role"] == "data" for b in unsplit_lower)

    # 2. 2D Tomographic Pinpoint: row + col residual intersection isolates exact misread digit (800 misread as 300 -> delta -500)
    grid_blocks = [
        {
            "block_id": "p0020-b0001",
            "page_number": 20,
            "reading_order": 0,
            "type": "table_row",
            "table_role": "header",
            "bbox": [100, 100, 900, 140],
            "plain_text": "Province | Civil | Military | Total",
            "tagged_text": "Province | Civil | Military | Total",
            "cells": [
                {"text": "Province", "plain_text": "Province", "colspan": 1, "rowspan": 1},
                {"text": "Civil", "plain_text": "Civil", "colspan": 1, "rowspan": 1},
                {"text": "Military", "plain_text": "Military", "colspan": 1, "rowspan": 1},
                {"text": "Total", "plain_text": "Total", "colspan": 1, "rowspan": 1},
            ],
        },
        {
            "block_id": "p0020-b0002",
            "page_number": 20,
            "reading_order": 1,
            "type": "table_row",
            "table_role": "data",
            "bbox": [100, 150, 900, 190],
            "plain_text": "Bengal | 300 | 200 | 1,000",
            "tagged_text": "Bengal | 300 | 200 | 1,000",
            "cells": [
                {"text": "Bengal", "plain_text": "Bengal", "colspan": 1, "rowspan": 1},
                {"text": "300", "plain_text": "300", "colspan": 1, "rowspan": 1},  # True printed ink: 800
                {"text": "200", "plain_text": "200", "colspan": 1, "rowspan": 1},
                {"text": "1,000", "plain_text": "1,000", "colspan": 1, "rowspan": 1},
            ],
        },
        {
            "block_id": "p0020-b0003",
            "page_number": 20,
            "reading_order": 2,
            "type": "table_row",
            "table_role": "data",
            "bbox": [100, 200, 900, 240],
            "plain_text": "Madras | 400 | 100 | 500",
            "tagged_text": "Madras | 400 | 100 | 500",
            "cells": [
                {"text": "Madras", "plain_text": "Madras", "colspan": 1, "rowspan": 1},
                {"text": "400", "plain_text": "400", "colspan": 1, "rowspan": 1},
                {"text": "100", "plain_text": "100", "colspan": 1, "rowspan": 1},
                {"text": "500", "plain_text": "500", "colspan": 1, "rowspan": 1},
            ],
        },
        {
            "block_id": "p0020-b0004",
            "page_number": 20,
            "reading_order": 3,
            "type": "table_row",
            "table_role": "data",
            "bbox": [100, 242, 900, 272],
            "plain_text": "Bombay | 500 | 100 | 600",
            "tagged_text": "Bombay | 500 | 100 | 600",
            "cells": [
                {"text": "Bombay", "plain_text": "Bombay", "colspan": 1, "rowspan": 1},
                {"text": "500", "plain_text": "500", "colspan": 1, "rowspan": 1},
                {"text": "100", "plain_text": "100", "colspan": 1, "rowspan": 1},
                {"text": "600", "plain_text": "600", "colspan": 1, "rowspan": 1},
            ],
        },
        {
            "block_id": "p0020-b0005",
            "page_number": 20,
            "reading_order": 4,
            "type": "table_row",
            "table_role": "total",
            "bbox": [100, 275, 900, 310],
            "plain_text": "Total | 1,700 | 400 | 2,100",
            "tagged_text": "Total | 1,700 | 400 | 2,100",
            "cells": [
                {"text": "Total", "plain_text": "Total", "colspan": 1, "rowspan": 1},
                {"text": "1,700", "plain_text": "1,700", "colspan": 1, "rowspan": 1},
                {"text": "400", "plain_text": "400", "colspan": 1, "rowspan": 1},
                {"text": "2,100", "plain_text": "2,100", "colspan": 1, "rowspan": 1},
            ],
        },
    ]
    grid_val = validate_tables(grid_blocks)
    pinpoints = [f for f in grid_val if "2d tomographic pinpoint" in f.message.lower()]
    assert len(pinpoints) == 1
    assert "300" in pinpoints[0].message and "800" in pinpoints[0].message


def test_horizontal_verso_recto_spread_merge_with_gutter_clipped_padding():
    verso = [
        {
            "block_id": "p0314-b0001",
            "page_number": 314,
            "reading_order": 0,
            "type": "table_row",
            "table_role": "header",
            "cells": [
                {"text": "1.", "plain_text": "1.", "colspan": 1, "rowspan": 1},
                {"text": "Department", "plain_text": "Department", "colspan": 1, "rowspan": 1},
                {"text": "No.", "plain_text": "No.", "colspan": 1, "rowspan": 1},
            ],
        },
        {
            "block_id": "p0314-b0002",
            "page_number": 314,
            "reading_order": 1,
            "type": "table_row",
            "table_role": "data",
            "cells": [
                {"text": "1", "plain_text": "1", "colspan": 1, "rowspan": 1},
                {"text": "Land Revenue", "plain_text": "Land Revenue", "colspan": 1, "rowspan": 1},
                {"text": "412", "plain_text": "412", "colspan": 1, "rowspan": 1},
            ],
        },
        {
            "block_id": "p0314-b0003",
            "page_number": 314,
            "reading_order": 2,
            "type": "table_row",
            "table_role": "total",
            "cells": [
                {"text": "", "plain_text": "", "colspan": 1, "rowspan": 1},
                {"text": "TOTAL", "plain_text": "TOTAL", "colspan": 1, "rowspan": 1},
                {"text": "412", "plain_text": "412", "colspan": 1, "rowspan": 1},
            ],
        },
    ]
    recto = [
        {
            "block_id": "p0315-b0001",
            "page_number": 315,
            "reading_order": 0,
            "type": "table_row",
            "table_role": "header",
            "cells": [
                {"text": "4.", "plain_text": "4.", "colspan": 1, "rowspan": 1},
                {"text": "Total Salaries", "plain_text": "Total Salaries", "colspan": 1, "rowspan": 1},
            ],
        },
        {
            "block_id": "p0315-b0002",
            "page_number": 315,
            "reading_order": 1,
            "type": "table_row",
            "table_role": "data",
            # Gutter-clipped recto row missing leading column -> padded left automatically!
            "cells": [{"text": "1,88,175", "plain_text": "1,88,175", "colspan": 1, "rowspan": 1}],
        },
        {
            "block_id": "p0315-b0003",
            "page_number": 315,
            "reading_order": 2,
            "type": "table_row",
            "table_role": "total",
            "cells": [
                {"text": "10,000", "plain_text": "10,000", "colspan": 1, "rowspan": 1},
                {"text": "1,88,175", "plain_text": "1,88,175", "colspan": 1, "rowspan": 1},
            ],
        },
    ]
    merged = merge_horizontal_spread_groups(verso, recto)
    assert merged is not None
    assert len(merged[1]["cells"]) == 5


def test_gemini_batch_jsonl_media_resolution_box2d_and_35_flash_lite_pricing(tmp_path: Path):
    ensure_priced_routes(
        [
            ("gemini", "gemini-3.8-flash"),
            ("gemini", "gemini-3.5-flash-lite"),
            ("gemini", "gemini-3.1-pro-preview"),
        ]
    )
    lite_cost = estimate_cost_usd("gemini", "gemini-3.5-flash-lite", 1_000_000, 100_000, is_batch=True)
    flash_cost = estimate_cost_usd("gemini", "gemini-3.8-flash", 1_000_000, 100_000, is_batch=True)
    assert 0 < lite_cost < flash_cost

    assert normalize_media_resolution("ultra_high") == "MEDIA_RESOLUTION_ULTRA_HIGH"
    assert normalize_media_resolution("MEDIA_RESOLUTION_MEDIUM") == "MEDIA_RESOLUTION_MEDIUM"

    img_file = tmp_path / "leaf.png"
    img_file.write_bytes(b"\x89PNG\r\n\x1a\n")
    prov = GeminiProvider(model="gemini-3.8-flash", api_key="dummy-key")
    item = BatchItemRequest(
        key="page_0001",
        request=ProviderRequest(
            prompt="EXTRACT",
            schema_name="page_extract_wire",
            image_paths=[str(img_file)],
            settings={"media_resolution": "ultra_high", "thinking_level": "minimal"},
        ),
    )
    line = prov.build_batch_jsonl_line(item)
    parts = line["request"]["contents"][0]["parts"]
    img_part = next(p for p in parts if "inline_data" in p)
    assert img_part["media_resolution"] == {"level": "MEDIA_RESOLUTION_ULTRA_HIGH"}
    assert line["request"]["generation_config"]["thinking_config"] == {"thinking_level": "low"}

    # Native Gemini `box_2d` [ymin, xmin, ymax, xmax] -> BlockIR `bbox` [x0, y0, x1, y1]
    _, norm_blocks = normalize_wire_page(
        {
            "printed_folio": "12",
            "warning_codes": [],
            "blocks": [
                {
                    "type": "body",
                    "bbox": [0, 0, 1000, 1000],
                    "box_2d": [120, 80, 450, 910],
                    "text": "Sample paragraph.",
                }
            ],
        },
        page_number=12,
        page_count=20,
        source_page_sha256="a" * 64,
    )
    assert norm_blocks[0]["bbox"] == [80, 120, 910, 450]


def test_toc_multisection_leaf_tidy_datapackage_zero_storage_proofing_and_pro_adjudicator(tmp_path: Path):
    src_root = RepoPaths.from_root().root
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(src_root / sub, tmp_path / sub)
    repo = RepoPaths.from_root(tmp_path)

    pdf_path = tmp_path / "colonial.pdf"
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((72, 100), "CONTENTS.\nAPPENDIX A. Revenue ... 1\nAPPENDIX B. Pensions ... 1")
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((72, 100), "APPENDIX A.\nBengal 800\nMadras 200\nTotal 1,000\nAPPENDIX B.\nPensions body.")
    doc.save(pdf_path)
    doc.close()

    cfg = BookConfig(
        book_id="multi-sec",
        title="Colonial Appendices",
        authors=["R. C. Dutt"],
        publication_year=1900,
        collection="indian-economic-history",
        archive_id="cu31924022938264",
        source_pdf=str(pdf_path),
    )
    cfg.save(paths=repo)

    # Also need >=3 data rows on leaf 2 so table validator triggers Pro adjudicator!
    def _primary(req: ProviderRequest):
        if req.dynamic_suffix and "Isolated TOTAL row strip" in req.dynamic_suffix:
            return {
                "printed_folio": None,
                "warning_codes": [],
                "blocks": [
                    {
                        "type": "table_row",
                        "table_role": "total",
                        "bbox": [80, 260, 900, 300],
                        "text": "Total | 1,500",
                        "cells": [{"text": "Total"}, {"text": "1,500"}],
                    }
                ],
            }
        if req.dynamic_suffix and "leaf 1 of" in req.dynamic_suffix:
            return {
                "printed_folio": "v",
                "warning_codes": [],
                "blocks": [
                    {"type": "heading", "heading_level": 1, "bbox": [100, 80, 900, 120], "text": "CONTENTS."},
                    {"type": "toc_entry", "bbox": [100, 140, 900, 170], "text": "APPENDIX A. Revenue ... 1"},
                    {"type": "toc_entry", "bbox": [100, 180, 900, 210], "text": "„ B. Pensions ... 1"},
                ],
            }
        return {
            "printed_folio": "1",
            "warning_codes": [],
            "blocks": [
                {"type": "heading", "heading_level": 1, "bbox": [100, 80, 900, 115], "text": "APPENDIX A."},
                {
                    "type": "table_row",
                    "table_role": "header",
                    "bbox": [100, 120, 900, 150],
                    "text": "Province | Revenue (Rs.)",
                    "cells": [{"text": "Province"}, {"text": "Revenue (Rs.)"}],
                },
                {
                    "type": "table_row",
                    "table_role": "data",
                    "bbox": [100, 155, 900, 185],
                    "text": "Bengal<sup>*</sup> | 300",
                    "cells": [{"text": "Bengal<sup>*</sup>"}, {"text": "300"}],
                },
                {
                    "type": "table_row",
                    "table_role": "data",
                    "bbox": [100, 190, 900, 215],
                    "text": "Madras<sup>*</sup> | 200",
                    "cells": [{"text": "Madras<sup>*</sup>"}, {"text": "200"}],
                },
                {
                    "type": "table_row",
                    "table_role": "data",
                    "bbox": [100, 218, 900, 240],
                    "text": "Bombay | 500",
                    "cells": [{"text": "Bombay"}, {"text": "500"}],
                },
                {
                    "type": "table_row",
                    "table_role": "total",
                    "bbox": [100, 245, 900, 275],
                    "text": "Total | 1,500",
                    "cells": [{"text": "Total"}, {"text": "1,500"}],
                },
                {"type": "heading", "heading_level": 1, "bbox": [100, 320, 900, 355], "text": "APPENDIX B."},
                {"type": "body", "bbox": [100, 365, 900, 440], "text": "Pensions paid in London<sup>(1)</sup>."},
                {
                    "type": "footnote",
                    "note_label": "*",
                    "bbox": [100, 740, 900, 780],
                    "text": "<sup>*</sup> Net collections.",
                },
                {
                    "type": "footnote",
                    "note_label": "(1)",
                    "bbox": [100, 790, 900, 830],
                    "text": "<sup>(1)</sup> Parliamentary Return.",
                },
            ],
        }

    pro_calls = {"count": 0}

    def _pro_adjudicator(req: ProviderRequest):
        pro_calls["count"] += 1
        assert "discrepancy" in (req.dynamic_suffix or "").lower()
        return {
            "printed_folio": "1",
            "warning_codes": [],
            "blocks": [
                {"type": "heading", "heading_level": 1, "bbox": [100, 80, 900, 115], "text": "APPENDIX A."},
                {
                    "type": "table_row",
                    "table_role": "header",
                    "bbox": [100, 120, 900, 150],
                    "text": "Province | Revenue (Rs.)",
                    "cells": [{"text": "Province"}, {"text": "Revenue (Rs.)"}],
                },
                {
                    "type": "table_row",
                    "table_role": "data",
                    "bbox": [100, 155, 900, 185],
                    "text": "Bengal<sup>*</sup> | 800",
                    "cells": [{"text": "Bengal<sup>*</sup>"}, {"text": "800"}],
                },
                {
                    "type": "table_row",
                    "table_role": "data",
                    "bbox": [100, 190, 900, 215],
                    "text": "Madras<sup>*</sup> | 200",
                    "cells": [{"text": "Madras<sup>*</sup>"}, {"text": "200"}],
                },
                {
                    "type": "table_row",
                    "table_role": "data",
                    "bbox": [100, 218, 900, 240],
                    "text": "Bombay | 500",
                    "cells": [{"text": "Bombay"}, {"text": "500"}],
                },
                {
                    "type": "table_row",
                    "table_role": "total",
                    "bbox": [100, 245, 900, 275],
                    "text": "Total | 1,500",
                    "cells": [{"text": "Total"}, {"text": "1,500"}],
                },
                {"type": "heading", "heading_level": 1, "bbox": [100, 320, 900, 355], "text": "APPENDIX B."},
                {"type": "body", "bbox": [100, 365, 900, 440], "text": "Pensions paid in London<sup>(1)</sup>."},
                {
                    "type": "footnote",
                    "note_label": "*",
                    "bbox": [100, 740, 900, 780],
                    "text": "<sup>*</sup> Net collections.",
                },
                {
                    "type": "footnote",
                    "note_label": "(1)",
                    "bbox": [100, 790, 900, 830],
                    "text": "<sup>(1)</sup> Parliamentary Return.",
                },
            ],
        }

    # The table adjudicator is off by default (D22): it picked readings by arithmetic. A book may opt in.
    run_extraction_pipeline(
        cfg,
        pdf_path,
        repo.run_dir("multi-sec", "exp-default", kind="experiment"),
        primary_provider_override=MockProvider(responder=_primary),
        rescue_provider_override=MockProvider(responder=_primary),
        complex_rescue_override=MockProvider(model="gemini-3.1-pro-preview", responder=_pro_adjudicator),
        paths=repo,
    )
    assert pro_calls["count"] == 0

    cfg.extraction_overrides = {**cfg.extraction_overrides, "dual_witness_on_tables": True}
    cfg.save(paths=repo)
    run_dir = repo.run_dir("multi-sec", "exp-1", kind="experiment")
    run_extraction_pipeline(
        cfg,
        pdf_path,
        run_dir,
        primary_provider_override=MockProvider(responder=_primary),
        rescue_provider_override=MockProvider(responder=_primary),
        complex_rescue_override=MockProvider(model="gemini-3.1-pro-preview", responder=_pro_adjudicator),
        paths=repo,
    )
    assert pro_calls["count"] == 1
    adjudicated = sorted((run_dir / "evidence" / "pro_adjudications").glob("page_*.json"))
    assert adjudicated

    # Opting out again must drop the saved re-read on a rebuild from evidence (it once came back after D22).
    def _ir_texts() -> list[str]:
        blocks = json.loads((run_dir / "ir" / "blocks.json").read_text(encoding="utf-8"))["blocks"]
        return [b.get("tagged_text") or "" for b in blocks if b.get("page_number") == adjud_page]

    adjud_page = int(adjudicated[0].stem.split("_")[1])
    with_adjudication = _ir_texts()
    cfg.extraction_overrides = {**cfg.extraction_overrides, "dual_witness_on_tables": False}
    cfg.save(paths=repo)
    run_extraction_pipeline(
        cfg,
        pdf_path,
        run_dir,
        primary_provider_override=MockProvider(responder=_primary),
        rescue_provider_override=MockProvider(responder=_primary),
        complex_rescue_override=MockProvider(model="gemini-3.1-pro-preview", responder=_pro_adjudicator),
        paths=repo,
    )
    assert pro_calls["count"] == 1
    assert _ir_texts() != with_adjudication
    cfg.extraction_overrides = {**cfg.extraction_overrides, "dual_witness_on_tables": True}
    cfg.save(paths=repo)
    run_extraction_pipeline(
        cfg,
        pdf_path,
        run_dir,
        primary_provider_override=MockProvider(responder=_primary),
        rescue_provider_override=MockProvider(responder=_primary),
        complex_rescue_override=MockProvider(model="gemini-3.1-pro-preview", responder=_pro_adjudicator),
        paths=repo,
    )
    assert _ir_texts() == with_adjudication

    manifest = compile_all_formats("multi-sec", "exp-1", paths=repo)
    ast_doc = json.loads(Path(manifest["outputs"]["book_ast"]).read_text(encoding="utf-8"))
    sec_titles = [s["title"] for s in ast_doc["sections"]]
    # Both Appendix A and Appendix B share PDF leaf 2 yet slice cleanly into separate sections with ditto expanded!
    assert any("APPENDIX A" in t.upper() for t in sec_titles)
    assert any("APPENDIX B" in t.upper() for t in sec_titles)

    # Verify EPUB 3 XML validity even with repeated `*` footnote callouts on the same table
    with zipfile.ZipFile(manifest["outputs"]["epub3"]) as zf:
        for name in zf.namelist():
            if name.endswith(".xhtml"):
                ET.fromstring(zf.read(name))

    # Verify Tidy dataset + Frictionless datapackage.json
    dp = json.loads(Path(manifest["outputs"]["datapackage"]).read_text(encoding="utf-8"))
    assert dp["profile"] == "tabular-data-package"
    assert len(dp["resources"]) >= 2

    # Verify Zero-Storage Internet Archive Proofing Shards
    proof = export_proofing_shards("multi-sec", "exp-1", out_dir=tmp_path / "shards", paths=repo)
    p2_shard = json.loads((Path(proof["out_dir"]) / "pages" / "p0002.json").read_text(encoding="utf-8"))
    assert "table_row" in p2_shard["dp_text"]
    assert any(b["type"] == "table_row" for b in p2_shard["blocks"])


def test_live_canary_discoveries_yx_bbox_and_dashscope_env(monkeypatch):
    from akshara.providers.openai_compat import OpenAICompatProvider

    # 1. Gemini native [ymin, xmin, ymax, xmax] emitted inside `bbox` auto-transposes to [x0, y0, x1, y1]
    _, blocks = normalize_wire_page(
        {
            "printed_folio": "290",
            "warning_codes": [],
            "blocks": [
                {"type": "heading", "heading_level": 1, "bbox": [31, 425, 53, 642], "text": "<i>Appendix V</i>"},
                {
                    "type": "table_row",
                    "table_role": "header",
                    "bbox": [97, 140, 138, 995],
                    "text": "Province | Rs.",
                    "cells": [{"text": "Province"}, {"text": "Rs."}],
                },
                {
                    "type": "table_row",
                    "table_role": "total",
                    "bbox": [850, 140, 880, 995],
                    "text": "Total | 1,000",
                    "cells": [{"text": "Total"}, {"text": "1,000"}],
                },
            ],
        },
        page_number=314,
        page_count=352,
        source_page_sha256="deadbeef" * 8,
    )
    assert blocks[0]["bbox"] == [425, 31, 642, 53]
    assert blocks[2]["bbox"] == [140, 850, 995, 880]

    # 2. DASHSCOPE_API_KEY fallback for qwen_cloud
    monkeypatch.delenv("QWEN_CLOUD_API_KEY", raising=False)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-dashscope-token")
    prov = OpenAICompatProvider("qwen_cloud", "qwen3.7-flash")
    assert prov.api_key == "test-dashscope-token"


def test_gemini4_argon_carbon_pricing_and_scanline_anti_recitation():
    from datetime import date

    from akshara.core.pricing import estimate_cost_usd
    from akshara.extraction.line_wraps import resolve_book_line_wraps
    from akshara.providers.gemini import gemini_uses_default_sampling

    assert gemini_uses_default_sampling("gemini-4-argon") is True
    assert gemini_uses_default_sampling("models/gemini-4-carbon") is True

    # Intro rate ($2/$10, $0.10 cached) vs post-Dec-1-2026 rate ($4/$20)
    intro = estimate_cost_usd(
        "gemini", "gemini-4-argon", 10_000, 10_000, cached_input_tokens=5_000, on_date=date(2026, 11, 15)
    )
    pro31 = estimate_cost_usd(
        "gemini", "gemini-3.1-pro-preview", 10_000, 10_000, cached_input_tokens=5_000, on_date=date(2026, 11, 15)
    )
    post_dec = estimate_cost_usd(
        "gemini", "gemini-4-argon", 10_000, 10_000, cached_input_tokens=5_000, on_date=date(2026, 12, 5)
    )
    qwen38_or = estimate_cost_usd("openrouter", "qwen/qwen3.8-flash", 10_000, 5_000)
    assert intro < pro31
    assert post_dec > intro
    assert qwen38_or < 0.005

    # [L01] scanline anti-recitation markers strip cleanly while preserving physical `\n` for dehyphenation
    _, blocks = normalize_wire_page(
        {
            "printed_folio": "35",
            "warning_codes": [],
            "blocks": [
                {
                    "type": "body",
                    "bbox": [100, 100, 900, 400],
                    "text": "[L01] The calcula-\n[L02] tions are made by Settle-\n[L03] ment officers in calculations and Settlement.",
                },
                {
                    "type": "footnote",
                    "note_label": "2",
                    "bbox": [100, 700, 900, 850],
                    "text": "[L01] <sup>2</sup> Value of bullocks . . . . 1 5 6\n[L02] Seeds . . . . 2 3 0",
                },
            ],
        },
        page_number=59,
        page_count=352,
        source_page_sha256="ab" * 32,
    )
    resolved, _ = resolve_book_line_wraps(blocks)
    assert "[L0" not in resolved[0]["plain_text"]
    assert "[L0" not in resolved[1]["plain_text"]
    assert "calculations are made by Settlement officers" in resolved[0]["plain_text"]


def test_tidy_datasets_split_blank_stub_two_up_tables_and_guard_date_column_fractions(tmp_path: Path):
    import csv

    from akshara.compiler.render_datasets import export_table_datasets

    def _row(role: str, cells: list[str], pnum: int = 10) -> dict:
        return {
            "role": role,
            "page_number": pnum,
            "cells": [{"text": c, "plain_text": c, "colspan": 1, "rowspan": 1} for c in cells],
        }

    ast_doc = {
        "book_id": "test-datasets",
        "collection": "economic-history",
        "metadata": {"title": "Test", "publication_year": 1807, "authors": [], "regions": []},
        "quality_summary": {"review_items": []},
        "tables_index": [
            {
                "table_id": "tbl-001",
                "caption": "Two-up blank stub table",
                "section_id": "sec-01",
                "start_page": 10,
                "end_page": 10,
                "printed_folio": "10",
                "column_count": 6,
                "header_rows": [_row("header", ["", "Value.", "Duty.", "", "Value.", "Duty."])],
                "body_rows": [
                    _row("data", ["1851", "100", "5", "1852", "200", "10"]),
                    _row("data", ["1853", "150", "7", "1854", "250", "12"]),
                ],
            },
            {
                "table_id": "tbl-002",
                "caption": "Chronological dates and grain prices",
                "section_id": "sec-01",
                "start_page": 11,
                "end_page": 11,
                "printed_folio": "11",
                "column_count": 3,
                "header_rows": [
                    _row("header", ["King", "Until the year of Christ.", "Gram. Seers per Rupee. :: Sumvut year 1860"])
                ],
                "body_rows": [
                    _row("data", ["A", "137 2\u20443", "19 1/2"], pnum=11),
                    _row("data", ["B", "140 3\u20444", "13 3/4"], pnum=11),
                    _row("data", ["C", "1450", "16 1/2"], pnum=11),
                ],
            },
        ],
    }

    export_table_datasets(ast_doc, tmp_path)

    with (tmp_path / "tidy" / "tbl-001_p0010.tidy.csv").open(encoding="utf-8") as fh:
        two_up_rows = list(csv.DictReader(fh))
    # Two-up split produces 4 row labels (1851..1854) x 2 data columns = 8 tidy observations, never "Column 4"!
    assert {r["row_label"] for r in two_up_rows} == {"1851", "1852", "1853", "1854"}
    assert {r["column_header"] for r in two_up_rows} == {"Value.", "Duty."}
    assert len(two_up_rows) == 8

    with (tmp_path / "tidy" / "tbl-002_p0011.tidy.csv").open(encoding="utf-8") as fh:
        date_rows = list(csv.DictReader(fh))
    by_pair = {(r["row_label"], r["column_header"]): r["value_numeric"] for r in date_rows}
    # Pure year column skips fractional dual-years while keeping plain integer years numeric
    assert by_pair[("A", "Until the year of Christ.")] == ""
    assert by_pair[("B", "Until the year of Christ.")] == ""
    assert by_pair[("C", "Until the year of Christ.")] == "1450.0"
    # Measurement column mentioning a year still parses fractions cleanly!
    assert by_pair[("A", "Gram. Seers per Rupee. :: Sumvut year 1860")] == "19.5"
    assert by_pair[("B", "Gram. Seers per Rupee. :: Sumvut year 1860")] == "13.75"

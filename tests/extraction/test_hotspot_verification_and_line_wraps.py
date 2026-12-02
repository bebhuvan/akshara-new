"""Tests for hotspot crop verification, resume idempotency, sharded preflight, and line-wrap repair."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import pymupdf

from akshara.compiler.library_staging import compile_all_formats
from akshara.core.atomic import atomic_write_json, atomic_write_text
from akshara.core.config import BookConfig
from akshara.extraction.hotspot_verifier import (
    verify_existing_run_hotspots,
)
from akshara.extraction.line_wraps import resolve_book_line_wraps
from akshara.extraction.normalize import solve_monotonic_folios
from akshara.proofing import intake_community_proposal
from akshara.providers.base import ProviderRequest, ProviderResult, ProviderSuccess
from tests.conftest import setup_mini_repo


def test_cardinal_compound_hyphen_retained_across_line_wrap() -> None:
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "bbox": [80, 100, 920, 300],
            "tagged_text": "The largest tea tree I ever met with was twenty-\nnine cubits high, and four spans round.",
            "plain_text": "The largest tea tree I ever met with was twenty-\nnine cubits high, and four spans round.",
            "style_spans": [],
        }
    ]
    resolved, report = resolve_book_line_wraps(blocks)
    assert "twenty-nine cubits high" in resolved[0]["plain_text"]
    assert report["site_count"] == 1
    assert report["sites"][0]["verdict"] == "keep"
    assert report["sites"][0]["basis"] == "cardinal_compound_retain"


def test_fiscal_compound_hyphen_and_accession_stamp_folio_outlier() -> None:
    blocks = [
        {
            "block_id": "p0024-b0006",
            "page_number": 24,
            "reading_order": 1,
            "type": "body",
            "bbox": [80, 100, 920, 400],
            "tagged_text": (
                "Chief among them being the house-tax, and shop-\ntax, "
                "while maintenance-\nallowances and sepa-\nrate grants were made."
            ),
            "plain_text": (
                "Chief among them being the house-tax, and shop-\ntax, "
                "while maintenance-\nallowances and sepa-\nrate grants were made."
            ),
            "style_spans": [],
        }
    ]
    resolved, report = resolve_book_line_wraps(blocks)
    plain = resolved[0]["plain_text"]
    assert "shop-tax" in plain
    assert "maintenance-allowances" in plain
    assert "separate grants" in plain
    bases = {f"{s['left']}-{s['right']}": (s["verdict"], s["basis"]) for s in report["sites"]}
    assert bases["shop-tax"] == ("keep", "fiscal_compound_retain")
    assert bases["maintenance-allowances"] == ("keep", "fiscal_compound_retain")
    assert bases["sepa-rate"] == ("join", "morphological_soft_wrap")

    # Rubber accession stamp `431` on unnumbered folio 1 (leaf 5) must interpolate cleanly to `"1"`
    pages = [
        {"page_number": 5, "status": "extracted", "printed_folio": "431"},
        {"page_number": 6, "status": "extracted", "printed_folio": "2"},
        {"page_number": 7, "status": "extracted", "printed_folio": "3"},
        {"page_number": 8, "status": "extracted", "printed_folio": "4"},
        {"page_number": 9, "status": "extracted", "printed_folio": "5"},
    ]
    solved = solve_monotonic_folios(pages)
    assert solved[5] == "1"
    assert solved[6] == "2"


class _MockSurgicalProvider:
    name = "gemini"
    model = "gemini-3.8-flash"

    def generate(self, request: ProviderRequest) -> ProviderResult:
        suffix = request.dynamic_suffix or ""
        prov = {
            "provider": "gemini",
            "model": "gemini-3.8-flash",
            "input_tokens": 900,
            "output_tokens": 120,
            "thoughts_tokens": 40,
            "cost_estimate_usd": 0.0012,
        }
        if "p0001-b0001" in suffix:
            # Singleton proper-noun fix: Rokanhahbi -> Rokanhabbi
            data: dict[str, Any] = {
                "printed_folio": "1",
                "page_orientation": "upright",
                "warning_codes": [],
                "blocks": [
                    {
                        "type": "body",
                        "bbox": [80, 100, 900, 260],
                        "text": "Rokanhabbi had 350 <i>poorahs</i> nearly all planted.",
                        "heading_level": None,
                        "note_label": None,
                        "continues_from_prev": False,
                        "continues_to_next": False,
                        "table_role": None,
                        "cells": None,
                    }
                ],
            }
        elif "p0001-b0002" in suffix:
            # Negative control: OCR witness had 'Maekie', zoomed VLM confirms 'Mackie'
            data = {
                "printed_folio": "1",
                "page_orientation": "upright",
                "warning_codes": [],
                "blocks": [
                    {
                        "type": "footnote",
                        "bbox": [80, 820, 900, 880],
                        "text": "<sup>1</sup> Mr. J. M. Mackie reached Assam in October 1843.",
                        "heading_level": None,
                        "note_label": "1",
                        "continues_from_prev": False,
                        "continues_to_next": False,
                        "table_role": None,
                        "cells": None,
                    }
                ],
            }
        elif "p0002-b0003" in suffix:
            # Isolated single-row table crop recovers foul-case '1858' slug from smoothed '1853'
            data = {
                "printed_folio": "2",
                "page_orientation": "upright",
                "warning_codes": [],
                "blocks": [
                    {
                        "type": "table_row",
                        "bbox": [80, 320, 900, 370],
                        "text": "1858 | ... | 366,687 lbs. | £13,262 | 5 | ”",
                        "heading_level": None,
                        "note_label": None,
                        "continues_from_prev": False,
                        "continues_to_next": False,
                        "table_role": "data",
                        "cells": [
                            {"text": "1858", "colspan": 1, "rowspan": 1},
                            {"text": "...", "colspan": 1, "rowspan": 1},
                            {"text": "366,687 lbs.", "colspan": 1, "rowspan": 1},
                            {"text": "£13,262", "colspan": 1, "rowspan": 1},
                            {"text": "5", "colspan": 1, "rowspan": 1},
                            {"text": "”", "colspan": 1, "rowspan": 1},
                        ],
                    }
                ],
            }
        else:
            # Apparatus band splits merged footnote 20 + unnumbered [21]
            data = {
                "printed_folio": "2",
                "page_orientation": "upright",
                "warning_codes": [],
                "blocks": [
                    {
                        "type": "footnote",
                        "bbox": [80, 760, 900, 820],
                        "text": "<sup>20</sup> Report dated May 7th, 1852.",
                        "heading_level": None,
                        "note_label": "20",
                        "continues_from_prev": False,
                        "continues_to_next": False,
                        "table_role": None,
                        "cells": None,
                    },
                    {
                        "type": "footnote",
                        "bbox": [80, 830, 900, 890],
                        "text": "Report dated May 6th, 1853.",
                        "heading_level": None,
                        "note_label": None,
                        "continues_from_prev": False,
                        "continues_to_next": False,
                        "table_role": None,
                        "cells": None,
                    },
                ],
            }
        return ProviderSuccess(data=data, provenance=prov, raw_response=data)


def test_surgical_hotspot_verifier_tidy_units_bracket_notes_and_download_shelf(tmp_path: Path) -> None:
    repo = setup_mini_repo(tmp_path)
    book_id = "tea-canary"

    # Build a synthetic 2-page source PDF
    pdf_path = repo.sources_dir / f"{book_id}.originals.pdf"
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    for i in range(2):
        pg = doc.new_page(width=432, height=648)
        pg.insert_text((50, 80), f"Synthetic archival page {i + 1}")
    doc.save(pdf_path)
    doc.close()

    cfg = BookConfig(
        book_id=book_id,
        title="Synthetic Tea History",
        authors=["Harold H. Mann"],
        publication_year=1918,
        collection="indian-economic-history",
        language="en",
        declared_scripts=["latin"],
        source_pdf=f"sources/{book_id}.originals.pdf",
        active_run_id="canon-v1",
    )
    cfg.save(paths=repo)

    run_dir = repo.run_dir(book_id, "canon-v1", kind="canonical")
    witness_dir = run_dir / "evidence" / "witness"
    witness_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_text(
        witness_dir / "page_0001.txt",
        "Rokanhabbi had 350 poorahs nearly all planted. Mr. J. M. Maekie reached Assam in October 1843. " * 2,
    )
    atomic_write_text(
        witness_dir / "page_0002.txt",
        "Success was impossible until 1852 when crops reached high yields across the province in 1854 and 1855.",
    )

    envelope = {
        "version": "block-ir-v2",
        "book_id": book_id,
        "run_id": "canon-v1",
        "source_pdf_sha256": "a" * 64,
        "page_count": 2,
        "pages": [
            {
                "page_number": 1,
                "status": "extracted",
                "printed_folio": "1",
                "page_orientation": "upright",
                "source_page_sha256": "1" * 64,
                "warning_codes": [],
                "provenance": {"provider": "gemini", "model": "gemini-3.8-flash"},
            },
            {
                "page_number": 2,
                "status": "extracted",
                "printed_folio": "2",
                "page_orientation": "upright",
                "source_page_sha256": "2" * 64,
                "warning_codes": [],
                "provenance": {"provider": "gemini", "model": "gemini-3.8-flash"},
            },
        ],
        "blocks": [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "body",
                "bbox": [80, 100, 900, 260],
                "tagged_text": "Rokanhahbi had 350 <i>poorahs</i> nearly all planted.<sup>1</sup>",
                "plain_text": "Rokanhahbi had 350 poorahs nearly all planted.1",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0002",
                "page_number": 1,
                "reading_order": 2,
                "type": "footnote",
                "note_label": "1",
                "bbox": [80, 820, 900, 880],
                "tagged_text": "<sup>1</sup> Mr. J. M. Mackie reached Assam in October 1843.",
                "plain_text": "1 Mr. J. M. Mackie reached Assam in October 1843.",
                "style_spans": [],
            },
            {
                "block_id": "p0002-b0001",
                "page_number": 2,
                "reading_order": 1,
                "type": "body",
                "bbox": [80, 100, 900, 220],
                "tagged_text": "Results for 1852<sup>20</sup> and the following season<sup>21</sup> are shown below:",
                "plain_text": "Results for 185220 and the following season21 are shown below:",
                "style_spans": [],
            },
            {
                "block_id": "p0002-b0002",
                "page_number": 2,
                "reading_order": 2,
                "type": "table_row",
                "table_role": "header",
                "bbox": [80, 250, 900, 300],
                "tagged_text": "Year. | Crop | Profit | Dividend.",
                "plain_text": "Year. | Crop | Profit | Dividend.",
                "style_spans": [],
                "cells": [
                    {"text": "Year.", "plain_text": "Year.", "colspan": 1, "rowspan": 1},
                    {"text": "Crop", "plain_text": "Crop", "colspan": 1, "rowspan": 1},
                    {"text": "Profit", "plain_text": "Profit", "colspan": 1, "rowspan": 1},
                    {"text": "Dividend.", "plain_text": "Dividend.", "colspan": 1, "rowspan": 1},
                ],
            },
            {
                "block_id": "p0002-b0003",
                "page_number": 2,
                "reading_order": 3,
                "type": "table_row",
                "table_role": "data",
                "bbox": [80, 320, 900, 370],
                "tagged_text": "1853 | ... | 366,687 lbs. | £13,262 | 5 | ”",
                "plain_text": "1853 | ... | 366,687 lbs. | £13,262 | 5 | ”",
                "style_spans": [],
                "cells": [
                    {"text": "1853", "plain_text": "1853", "colspan": 1, "rowspan": 1},
                    {"text": "...", "plain_text": "...", "colspan": 1, "rowspan": 1},
                    {"text": "366,687 lbs.", "plain_text": "366,687 lbs.", "colspan": 1, "rowspan": 1},
                    {"text": "£13,262", "plain_text": "£13,262", "colspan": 1, "rowspan": 1},
                    {"text": "5", "plain_text": "5", "colspan": 1, "rowspan": 1},
                    {"text": "”", "plain_text": "”", "colspan": 1, "rowspan": 1},
                ],
            },
            {
                "block_id": "p0002-b0004",
                "page_number": 2,
                "reading_order": 4,
                "type": "table_row",
                "table_role": "data",
                "bbox": [80, 380, 900, 430],
                "tagged_text": "1854 | ... | 478,258 „ | £20,641 | 6 per cent.",
                "plain_text": "1854 | ... | 478,258 „ | £20,641 | 6 per cent.",
                "style_spans": [],
                "cells": [
                    {"text": "1854", "plain_text": "1854", "colspan": 1, "rowspan": 1},
                    {"text": "...", "plain_text": "...", "colspan": 1, "rowspan": 1},
                    {"text": "478,258 „", "plain_text": "478,258 „", "colspan": 1, "rowspan": 1},
                    {"text": "£20,641", "plain_text": "£20,641", "colspan": 1, "rowspan": 1},
                    {"text": "6 per cent.", "plain_text": "6 per cent.", "colspan": 1, "rowspan": 1},
                ],
            },
            {
                "block_id": "p0002-b0005",
                "page_number": 2,
                "reading_order": 5,
                "type": "footnote",
                "note_label": "20",
                "bbox": [80, 770, 900, 880],
                "tagged_text": "<sup>20</sup> Report dated May 7th, 1852. Report dated May 6th, 1853.",
                "plain_text": "20 Report dated May 7th, 1852. Report dated May 6th, 1853.",
                "style_spans": [],
            },
        ],
    }
    atomic_write_json(run_dir / "ir" / "blocks.json", envelope)

    summary = verify_existing_run_hotspots(
        book_id,
        verify_id="verify-v1",
        provider_override=_MockSurgicalProvider(),
        paths=repo,
    )
    assert summary["status"] == "complete"
    assert summary["proposed_corrections_count"] == 3  # Rokanhabbi, 1858, and the footnote split (Mackie rejected!)

    intake_res = intake_community_proposal(book_id, summary["proposal_path"], envelope=envelope, paths=repo)
    assert intake_res["added_corrections"] == 3

    manifest = compile_all_formats(book_id, paths=repo)
    # The split second footnote has no printed label, so none is invented: body callout 21 stays an open review item.
    assert manifest["rubric_score"] < 100.0
    assert manifest["quality_summary"]["validation_summary"]["total"] == 1

    ed_root = Path(manifest["edition_root"])
    web_index = (ed_root / "web" / "index.html").read_text(encoding="utf-8")
    assert "Download &amp; Reuse This Edition" in web_index
    assert f"../epub/{book_id}.epub" in web_index
    assert "../datasets/datapackage.json" in web_index
    assert "../book_ast.json" in web_index

    md_text = (ed_root / "markdown" / f"{book_id}.md").read_text(encoding="utf-8")
    assert "Rokanhabbi" in md_text
    assert "Mackie" in md_text
    assert "Report dated May 6th, 1853." in md_text and "[21] Report dated" not in md_text

    # Verify normalized 4-column diplomatic CSV & Tidy numeric/unit/ditto extraction
    dipl_csv = list(
        csv.reader((ed_root / "datasets" / "tables" / "tbl-001_p0002.csv").read_text(encoding="utf-8").splitlines())
    )
    assert dipl_csv[0] == ["Year.", "Crop", "Profit", "Dividend."]
    assert dipl_csv[1] == ["1858", "366,687 lbs.", "£13,262", "5 ”"]
    assert dipl_csv[2] == ["1854", "478,258 „", "£20,641", "6 per cent."]

    tidy_rows = list(
        csv.DictReader(
            (ed_root / "datasets" / "tidy" / "tbl-001_p0002.tidy.csv").read_text(encoding="utf-8").splitlines()
        )
    )
    by_key = {(r["row_label"], r["column_header"]): r for r in tidy_rows}
    assert float(by_key[("1858", "Crop")]["value_numeric"]) == 366687.0
    assert by_key[("1858", "Crop")]["unit"] == "lbs"
    assert float(by_key[("1854", "Crop")]["value_numeric"]) == 478258.0
    assert by_key[("1854", "Crop")]["unit"] == "lbs"
    assert float(by_key[("1858", "Profit")]["value_numeric"]) == 13262.0
    assert by_key[("1858", "Profit")]["unit"] == "GBP"
    assert float(by_key[("1854", "Dividend.")]["value_numeric"]) == 6.0
    assert by_key[("1854", "Dividend.")]["unit"] == "%"


def test_sharded_batch_upload_cream_preflight_and_sideways_figure_upright(tmp_path: Path) -> None:
    from PIL import Image, ImageDraw

    from akshara.providers.base import BatchItemRequest, ProviderRequest, ProviderSuccess
    from akshara.providers.gemini import GeminiProvider
    from akshara.source.pdf_ingest import _detect_sideways_hint, measure_ink_density

    # 1. Cream blank flyleaf with slight lighting gradient (`218..236`) must NOT inflate ink density
    cream = Image.new("L", (400, 600), 232)
    draw = ImageDraw.Draw(cream)
    draw.rectangle([0, 0, 30, 600], fill=218)
    g_ink, t_ink = measure_ink_density(cream.convert("RGB"))
    assert g_ink == 0.0
    assert t_ink == 0.0
    assert _detect_sideways_hint(cream.convert("RGB"), "") is False

    # 2. Already-landscape foldout map must never be flagged as needing 90-degree sideways rotation
    landscape_map = Image.new("L", (900, 700), 240)
    mdraw = ImageDraw.Draw(landscape_map)
    for x in (200, 350, 500, 650):
        mdraw.line([(x, 40), (x, 660)], fill=20, width=3)
    assert _detect_sideways_hint(landscape_map.convert("RGB"), "") is False

    # 3. Oversized (>1.8 MB) PNG renders go up as lossless WebP (pixel-identical); small PNGs stay as they are
    small_png = tmp_path / "small.png"
    Image.new("RGB", (120, 120), "white").save(small_png)
    mime_s, bytes_s = GeminiProvider._encode_batch_inline_image(small_png, "image/png")
    assert mime_s == "image/png"
    assert bytes_s == small_png.read_bytes()

    import io as _io
    import os
    import random

    rng = random.Random(7)
    paper = Image.new("L", (1800, 2600), 236)
    pdraw = ImageDraw.Draw(paper)
    for y in range(80, 2500, 34):
        for x in range(90, 1700, 14):
            if rng.random() < 0.8:
                pdraw.rectangle([x, y, x + 8, y + 18], fill=rng.randint(10, 60))
    grain = Image.frombytes("L", paper.size, os.urandom(paper.width * paper.height))
    paper = Image.blend(paper, grain, 0.12).convert("RGB")
    big_png = tmp_path / "big.png"
    paper.save(big_png, compress_level=1)
    assert big_png.stat().st_size > 1_800_000
    mime_b, bytes_b = GeminiProvider._encode_batch_inline_image(big_png, "image/png")
    assert mime_b == "image/webp"
    assert len(bytes_b) < big_png.stat().st_size
    with Image.open(_io.BytesIO(bytes_b)) as back:
        assert back.convert("RGB").tobytes() == paper.tobytes()

    # 4. Multi-shard Gemini Batch submission splits automatically when shard_cap is exceeded
    class _ShardedMockGemini(GeminiProvider):
        def __init__(self) -> None:
            self.model = "gemini-3.8-flash"
            self.api_key = "dummy"
            self.submitted_files: list[Path] = []

        def submit_batch_job(
            self,
            items: list[BatchItemRequest],
            jsonl_staging_path: str | Path,
            *,
            display_name: str = "akshara-batch",
        ) -> str:
            p = Path(jsonl_staging_path)
            p.write_text("\n".join(it.key for it in items) + "\n", encoding="utf-8")
            self.submitted_files.append(p)
            return f"batches/{display_name}"

        def wait_and_collect_batch(
            self,
            job_name: str,
            items_by_key: dict[str, ProviderRequest],
            *,
            poll_interval_s: float = 10.0,
            timeout_s: float = 86400.0,
            uploaded_file_name: str | None = None,
            raw_output_dir: str | Path | None = None,
        ) -> dict[str, ProviderResult]:
            shard_idx = 0 if job_name.endswith("-p01") else 1
            target_key = f"page_000{shard_idx + 1}"
            return {
                target_key: ProviderSuccess(
                    data={
                        "printed_folio": str(shard_idx + 1),
                        "page_orientation": "upright",
                        "warning_codes": [],
                        "blocks": [],
                    },
                    raw_response={},
                    provenance={"provider": "gemini", "model": self.model},
                )
            }

    prov = _ShardedMockGemini()
    reqs = {
        f"page_000{i}": ProviderRequest(prompt="extract " + ("X" * 400), image_paths=[str(small_png)]) for i in (1, 2)
    }
    batch_items = [BatchItemRequest(key=k, request=r) for k, r in reqs.items()]
    shards = prov.submit_batch_jobs(
        batch_items,
        tmp_path / "batch_requests.jsonl",
        display_name="test-run",
        max_shard_bytes=900,
    )
    assert len(shards) == 2
    assert [s["jsonl_file"] for s in shards] == ["batch_requests_part01.jsonl", "batch_requests_part02.jsonl"]
    merged = prov.wait_and_collect_batches([s["job_name"] for s in shards], reqs)
    assert set(merged.keys()) == {"page_0001", "page_0002"}


def test_impossible_letters_are_fixed_only_from_an_unambiguous_close_up_reading():
    # Smith (1924) came back with `PŁros`, `Mahmšd`: recalled mojibake. The close-up read the ink correctly, but the
    # verifier called the block "confirmed" and kept the garble.
    from akshara.extraction.hotspot_verifier import impossible_character_fixes
    from akshara.proofing.ledger import REREAD_VERDICTS

    fixed, notes = impossible_character_fixes("the forces of <i>PŁros</i> and Mahmšd", "the forces of Pōros and Mahmūd")
    assert fixed == "the forces of <i>Pōros</i> and Mahmūd"
    assert notes == ["PŁros -> Pōros", "Mahmšd -> Mahmūd"]
    # A different length or two candidate words: left for a person.
    assert impossible_character_fixes("Deĥmachos", "Dēimachos") == ("Deĥmachos", [])
    assert impossible_character_fixes("Rājpšt", "Rājpūt or Rājpāt") == ("Rājpšt", [])
    # Legitimate transliteration is never touched.
    assert impossible_character_fixes("Śātakarṇi", "Satakarni") == ("Śātakarṇi", [])
    # An unresolved close-up does not earn a page "re-read against the scan" credit.
    assert "zoom_differs_unresolved" not in REREAD_VERDICTS


def test_resolve_book_line_wraps_spaced_hyphen_attested_joins_and_guards() -> None:
    from akshara.extraction.line_wraps import resolve_book_line_wraps

    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "tagged_text": "The older Chronicle and sawanih-nigar records agree carefully.",
            "plain_text": "The older Chronicle and sawanih-nigar records agree carefully.",
            "style_spans": [],
        },
        {
            "block_id": "p0002-b0001",
            "page_number": 2,
            "reading_order": 1,
            "type": "body",
            "tagged_text": (
                "This Chron- icle mentions the sawanih- nigar office alongside a two- and three-storied house "
                "near sug- datta lane."
            ),
            "plain_text": (
                "This Chron- icle mentions the sawanih- nigar office alongside a two- and three-storied house "
                "near sug- datta lane."
            ),
            "style_spans": [],
        },
    ]

    resolved, report = resolve_book_line_wraps(blocks)
    p2_text = resolved[1]["plain_text"]
    assert "Chronicle" in p2_text
    assert "Chron- icle" not in p2_text
    assert "sawanih-nigar" in p2_text
    assert "sawanih- nigar" not in p2_text
    # Negative guards: suspended hyphen & unattested gutter collision stay untouched
    assert "two- and three-storied" in p2_text
    assert "sug- datta" in p2_text

    bases = {(d["left"], d["right"]): d["basis"] for d in report["sites"]}
    assert bases[("Chron", "icle")] == "spaced_hyphen_corpus_join"
    assert bases[("sawanih", "nigar")] == "spaced_hyphen_compound_close"
    assert ("two", "and") not in bases
    assert ("sug", "datta") not in bases


def test_d48_multi_hyphen_suffix_wraps_verse_wraps_and_packed_pipe_tables() -> None:
    from akshara.extraction.line_wraps import resolve_book_line_wraps
    from akshara.extraction.normalize import upgrade_colonial_table_blocks

    blocks = [
        {
            "block_id": "p1b1",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "tagged_text": "The western frontier and sawanih-nigar and sawanih-nigar records show understanding.",
            "plain_text": "The western frontier and sawanih-nigar and sawanih-nigar records show understanding.",
            "style_spans": [],
        },
        {
            "block_id": "p1b2",
            "page_number": 1,
            "reading_order": 2,
            "type": "body",
            "tagged_text": "One sawanihnigar copy survived.",
            "plain_text": "One sawanihnigar copy survived.",
            "style_spans": [],
        },
        {
            "block_id": "p2b1",
            "page_number": 2,
            "reading_order": 1,
            "type": "margin_note",
            "tagged_text": "North-wes- tern frontier and sawanih- nigar.",
            "plain_text": "North-wes- tern frontier and sawanih- nigar.",
            "style_spans": [],
        },
        {
            "block_id": "p2b2",
            "page_number": 2,
            "reading_order": 2,
            "type": "verse",
            "tagged_text": "Clear under-\nstanding shines,\nAcross the plain.",
            "plain_text": "Clear under-\nstanding shines,\nAcross the plain.",
            "style_spans": [],
        },
    ]
    resolved, _ = resolve_book_line_wraps(blocks)
    assert resolved[2]["plain_text"] == "North-western frontier and sawanih-nigar."
    assert resolved[3]["plain_text"] == "Clear understanding shines,\nAcross the plain."

    packed = [
        {
            "block_id": "p22-b7",
            "page_number": 22,
            "reading_order": 1,
            "type": "table_row",
            "table_role": "data",
            "tagged_text": "1. | 22 Sept. 1599.\n1<sc>a</sc>. | 1600–19. Court Book.<sup>*</sup>",
            "plain_text": "1. | 22 Sept. 1599.\n1a. | 1600–19. Court Book.*",
            "cells": [
                {"text": "1.", "plain_text": "1.", "colspan": 1, "rowspan": 1},
                {"text": "22 Sept. 1599.", "plain_text": "22 Sept. 1599.", "colspan": 1, "rowspan": 1},
            ],
            "style_spans": [],
            "bbox": [80, 200, 900, 500],
        }
    ]
    expanded = upgrade_colonial_table_blocks(packed)
    assert len(expanded) == 2
    assert expanded[1]["block_id"] == "p22-b7-r2"
    assert expanded[1]["cells"][1]["text"] == "1600–19. Court Book.<sup>*</sup>"


def test_hotspot_verifier_persists_per_crop_and_resumes_without_repaying(tmp_path: Path) -> None:
    import pytest

    repo = setup_mini_repo(tmp_path)
    book_id = "tea-resume"
    pdf_path = repo.sources_dir / f"{book_id}.originals.pdf"
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    for i in range(2):
        pg = doc.new_page(width=432, height=648)
        pg.insert_text((50, 80), f"Synthetic page {i + 1}")
    doc.save(pdf_path)
    doc.close()

    BookConfig(
        book_id=book_id,
        title="Resume Test",
        authors=["Author"],
        publication_year=1918,
        collection="indian-economic-history",
        language="en",
        declared_scripts=["latin"],
        source_pdf=f"sources/{book_id}.originals.pdf",
        active_run_id="canon-v1",
    ).save(paths=repo)

    run_dir = repo.run_dir(book_id, "canon-v1", kind="canonical")
    witness_dir = run_dir / "evidence" / "witness"
    witness_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_text(
        witness_dir / "page_0001.txt",
        "Rokanhabbi had 350 poorahs nearly all planted. Mr. J. M. Maekie reached Assam in October 1843. " * 2,
    )
    atomic_write_text(
        witness_dir / "page_0002.txt",
        "Success was impossible until 1852 when crops reached high yields across the province in 1854 and 1855.",
    )
    envelope = {
        "version": "block-ir-v2",
        "book_id": book_id,
        "run_id": "canon-v1",
        "source_pdf_sha256": "a" * 64,
        "page_count": 2,
        "pages": [
            {
                "page_number": 1,
                "status": "extracted",
                "printed_folio": "1",
                "page_orientation": "upright",
                "source_page_sha256": "1" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 2,
                "status": "extracted",
                "printed_folio": "2",
                "page_orientation": "upright",
                "source_page_sha256": "2" * 64,
                "warning_codes": [],
            },
        ],
        "blocks": [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "body",
                "bbox": [80, 100, 900, 260],
                "tagged_text": "Rokanhahbi had 350 <i>poorahs</i> nearly all planted.<sup>1</sup>",
                "plain_text": "Rokanhahbi had 350 poorahs nearly all planted.1",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0002",
                "page_number": 1,
                "reading_order": 2,
                "type": "footnote",
                "note_label": "1",
                "bbox": [80, 820, 900, 880],
                "tagged_text": "<sup>1</sup> Mr. J. M. Mackie reached Assam in October 1843.",
                "plain_text": "1 Mr. J. M. Mackie reached Assam in October 1843.",
                "style_spans": [],
            },
            {
                "block_id": "p0002-b0001",
                "page_number": 2,
                "reading_order": 1,
                "type": "body",
                "bbox": [80, 100, 900, 220],
                "tagged_text": "Results for 1852<sup>20</sup> and the following season<sup>21</sup> are shown below:",
                "plain_text": "Results for 185220 and the following season21 are shown below:",
                "style_spans": [],
            },
            {
                "block_id": "p0002-b0003",
                "page_number": 2,
                "reading_order": 3,
                "type": "table_row",
                "table_role": "data",
                "bbox": [80, 320, 900, 370],
                "tagged_text": "1853 | ... | 366,687 lbs.",
                "plain_text": "1853 | ... | 366,687 lbs.",
                "style_spans": [],
                "cells": [
                    {"text": "1853", "plain_text": "1853", "colspan": 1, "rowspan": 1},
                    {"text": "...", "plain_text": "...", "colspan": 1, "rowspan": 1},
                    {"text": "366,687 lbs.", "plain_text": "366,687 lbs.", "colspan": 1, "rowspan": 1},
                ],
            },
            {
                "block_id": "p0002-b0005",
                "page_number": 2,
                "reading_order": 5,
                "type": "footnote",
                "note_label": "20",
                "bbox": [80, 770, 900, 880],
                "tagged_text": "<sup>20</sup> Report dated May 7th, 1852. Report dated May 6th, 1853.",
                "plain_text": "20 Report dated May 7th, 1852. Report dated May 6th, 1853.",
                "style_spans": [],
            },
        ],
    }
    atomic_write_json(run_dir / "ir" / "blocks.json", envelope)

    base = _MockSurgicalProvider()
    calls_run1: list[str] = []

    class _CrashingProvider:
        name = "gemini"
        model = "gemini-3.8-flash"

        def generate(self, req: ProviderRequest) -> ProviderResult:
            calls_run1.append(req.dynamic_suffix or "")
            if len(calls_run1) == 2:
                raise RuntimeError("simulated mid-run crash after first crop")
            return base.generate(req)

    with pytest.raises(RuntimeError, match="simulated mid-run crash"):
        verify_existing_run_hotspots(
            book_id,
            verify_id="verify-resume-1",
            provider_override=_CrashingProvider(),
            paths=repo,
        )
    assert len(calls_run1) == 2

    # Run 2 resumes: must NOT re-call the already-persisted first crop (p0001-b0001).
    calls_run2: list[str] = []

    class _ResumeProvider:
        name = "gemini"
        model = "gemini-3.8-flash"

        def generate(self, req: ProviderRequest) -> ProviderResult:
            suffix = req.dynamic_suffix or ""
            assert "p0001-b0001" not in suffix, "Re-paid already-persisted crop p0001-b0001!"
            calls_run2.append(suffix)
            return base.generate(req)

    summary = verify_existing_run_hotspots(
        book_id,
        verify_id="verify-resume-1",
        provider_override=_ResumeProvider(),
        paths=repo,
    )
    assert summary["status"] == "complete"
    assert summary["proposed_corrections_count"] == 3
    assert len(calls_run2) == 4  # p0001-b0002, p0002-b0003, p0002-b0005, apparatus p2 (p0001-b0001 reused from disk)
    assert summary["total_spent_usd"] == pytest.approx(5 * 0.0012)

    # Run 3: a provider that refuses EVERY call must still succeed at $0 (HARD_WON §6.8).
    class _RefuseAllProvider:
        name = "gemini"
        model = "gemini-3.8-flash"

        def generate(self, req: ProviderRequest) -> ProviderResult:
            raise AssertionError(f"Must not call provider on full cache hit: {req.dynamic_suffix}")

    rebuilt = verify_existing_run_hotspots(
        book_id,
        verify_id="verify-resume-1",
        provider_override=_RefuseAllProvider(),
        paths=repo,
    )
    assert rebuilt["status"] == "complete"
    assert rebuilt["proposed_corrections_count"] == 3
    assert rebuilt["total_spent_usd"] == pytest.approx(5 * 0.0012)

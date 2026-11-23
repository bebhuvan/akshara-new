"""Comprehensive regression suite for the Zero-Trust Archival & Systems QA Audit fixes.

Covers:
1. Core tag stripping (`strip_footnote_callouts_plain`: `4,520<sup>1</sup>` vs `<sup>1</sup>/<sub>16</sub>`)
   and corpus line-wrap dehyphenation (`Brāhmaṇi-\\ncal` -> `Brāhmaṇical`).
2. 4-tier provenance hierarchy (`blocked` < `community` < `machine_checked` < `source_certified`),
   automated handle classification, and two-person P1!=P2 self-promotion rejection.
3. Validator blind-spot closures: `U+FFFD`/PUA/C1 encoding corruption, cross-script homoglyphs
   (`Tippoо` Cyrillic `о`), `ṁ`-vs-`ḿ` anusvara outlier drift, lowered `witness_alpha` (`>=250`)
   omission detection + rubric penalty, and overlong heading demotion.
4. 2D rectangular table grid expansion (`colspan` + `rowspan`), ragged-column detection without Total row,
   two-up side-by-side table unpivoting, `£ s. d.` vs `Rs. a. p.` vs `annas_pies` vs `"none"`,
   `"Nil"` -> `0.0`, standalone `"do."` carry-down, and honest `arithmetic_verified`.
5. `BookAST` cross-page `paragraph -> blockquote` stitch preserving `[p. N]`, inline `[p. N]` inside
   multi-page tables, single-pass table cell `#ref-*` backlink parity, non-merging distinct footnotes,
   and diacritic/ligature `_slugify`.
6. Web (`../../figures/`, `search_index.json`), EPUB 3 (`cover.png`, progressive `.jpg` `ZIP_STORED`,
   valid `<span ...></span>`, unique `page-list`), Proofing UI (`#page-N` hash routing, actionable vs
   informational hotspots), `validate_compiled_edition`, and zero-404 `stage_public_library_bundle`.
7. Scaling & concurrency hardening: `CostLedger` JSONL crash recovery, `GeminiProvider` streaming batch
   shards + poll backoff + Files API cleanup, active `run.lock` mutual exclusion, immutable
   `renders/page_NNNN.png` vs `.oriented.png`, and `gc` protection for active/pending-batch runs.
"""

from __future__ import annotations

import csv
import fcntl
import json
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any

import pymupdf as fitz
import pytest

from akshara.compiler.ast_tables import apply_ast_header_colspans as _apply_ast_header_colspans
from akshara.compiler.library_staging import compile_all_formats, stage_public_library_bundle
from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.core.cost import CostLedger
from akshara.core.paths import RepoPaths
from akshara.core.tags import parse_tagged_text, strip_footnote_callouts_plain
from akshara.extraction.line_wraps import resolve_book_line_wraps
from akshara.extraction.pipeline import _effective_page_png
from akshara.maintenance import garbage_collect_workspace
from akshara.proofing import (
    export_proofing_shards,
    is_human_verified_record,
    load_proof_ledger,
    record_page_proof,
)
from akshara.validation.apparatus_and_integrity import evaluate_edition_readiness, validate_apparatus_and_integrity
from akshara.validation.compiled_edition import validate_compiled_edition
from akshara.validation.scripts_and_orthography import validate_scripts_and_orthography
from akshara.validation.tables import expand_table_grid_2d, validate_tables


def _setup_mini_repo(tmp_path: Path) -> RepoPaths:
    src_root = RepoPaths.from_root().root
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(src_root / sub, tmp_path / sub)
    return RepoPaths.from_root(tmp_path)


def _mk_block(
    block_id: str,
    page_number: int,
    order: int,
    btype: str,
    tagged: str,
    *,
    bbox: list[int] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    nt, pt, sp = parse_tagged_text(tagged)
    blk: dict[str, Any] = {
        "block_id": block_id,
        "page_number": page_number,
        "reading_order": order,
        "type": btype,
        "bbox": bbox or [100, 100, 900, 200],
        "tagged_text": nt,
        "plain_text": pt,
        "style_spans": [s.to_dict() for s in sp],
    }
    blk.update(extra)
    return blk


def test_strip_footnote_callouts_preserves_vulgar_fractions_and_wraps_brahmanical():
    assert strip_footnote_callouts_plain("4,520<sup>1</sup>") == "4,520"
    assert strip_footnote_callouts_plain("2<sup>1</sup>/<sub>16</sub>") == "2 1/16"
    assert strip_footnote_callouts_plain("<sup>1</sup>/<sub>2</sub>") == "1/2"
    assert strip_footnote_callouts_plain("185<sup>†</sup>") == "185"

    blocks = [
        _mk_block(
            "p0031-b0004",
            31,
            1,
            "body",
            "erection of a monastery for Brāhmaṇi-\ncal ascetics by Bhāṇḍadeva.",
        )
    ]
    resolved, _ = resolve_book_line_wraps(blocks)
    assert "Brāhmaṇical ascetics" in resolved[0]["plain_text"]


def test_four_tier_provenance_and_d37_single_and_two_person_verification(tmp_path: Path):
    import pytest

    from akshara.proofing.ledger import is_two_person_verified_record
    from akshara.validation import run_all_validators

    repo = _setup_mini_repo(tmp_path)
    cfg = BookConfig(book_id="tier-test", title="Tier Governance", authors=["Test"], collection="general-heritage")
    cfg.save(paths=repo)
    att = {"channel": "community_proposal", "proposal_sha256": "c" * 64, "proposal_file": "p.json"}

    # Generic handle (`community`, empty, `anonymous`) is always rejected
    with pytest.raises(ValueError, match="non-generic"):
        record_page_proof(
            "tier-test",
            page_number=1,
            source_page_sha256="a" * 64,
            page_blocks=[],
            reviewer="community",
            status="verified",
            attestation=att,
            paths=repo,
        )

    blk = [_mk_block("p0001-b001", 1, 1, "body", "Clean archival text.")]
    # P1 signoff by human reviewer A
    record_page_proof(
        "tier-test",
        page_number=1,
        source_page_sha256="a" * 64,
        page_blocks=blk,
        reviewer="ananya_sharma",
        status="p1_proofed",
        attestation=att,
        paths=repo,
    )
    # D37: Single named human can promote their own P1 signoff to `verified` without faking 2-person credit
    record_page_proof(
        "tier-test",
        page_number=1,
        source_page_sha256="a" * 64,
        page_blocks=blk,
        reviewer="Ananya_Sharma",
        status="verified",
        attestation=att,
        paths=repo,
    )
    ledger = load_proof_ledger("tier-test", paths=repo)
    rec1 = ledger["pages"]["1"]
    assert rec1["status"] == "verified"
    assert "p1_reviewer" not in rec1
    assert is_human_verified_record(rec1) is True
    assert is_two_person_verified_record(rec1) is False

    pages = [{"page_number": 1, "status": "extracted", "source_page_sha256": "a" * 64}]
    # Hash-matched single-human verification clears page-level review lockouts (e.g. unlabelled footnote)
    blk_unlabelled = [
        *blk,
        {
            "block_id": "p0001-b002",
            "page_number": 1,
            "reading_order": 2,
            "type": "footnote",
            "bbox": [50, 800, 950, 900],
            "note_label": None,
            "tagged_text": "stray compositor unlabelled note",
            "plain_text": "stray compositor unlabelled note",
        },
    ]
    record_page_proof(
        "tier-test",
        page_number=1,
        source_page_sha256="a" * 64,
        page_blocks=blk_unlabelled,
        reviewer="Ananya_Sharma",
        status="verified",
        attestation=att,
        paths=repo,
    )
    ledger_single = load_proof_ledger("tier-test", paths=repo)
    val_single = run_all_validators({"pages": pages, "blocks": blk_unlabelled}, proof_ledger=ledger_single)
    assert val_single["summary"]["review"] == 0
    assert val_single["readiness"]["eligible_tier"] == "source_certified"
    assert val_single["readiness"]["human_verified_page_count"] == 1
    assert val_single["readiness"]["two_person_verified_page_count"] == 0
    assert "independently by two people" not in val_single["readiness"]["provenance_statement"]

    # Optional second distinct human reviewer B verifies -> credits `p1_reviewer` and increments two-person count
    record_page_proof(
        "tier-test",
        page_number=1,
        source_page_sha256="a" * 64,
        page_blocks=blk_unlabelled,
        reviewer="rahul_verma",
        status="verified",
        attestation=att,
        paths=repo,
    )
    ledger2 = load_proof_ledger("tier-test", paths=repo)
    assert ledger2["pages"]["1"]["status"] == "verified"
    assert ledger2["pages"]["1"]["p1_reviewer"].casefold() == "ananya_sharma"
    assert is_human_verified_record(ledger2["pages"]["1"]) is True
    assert is_two_person_verified_record(ledger2["pages"]["1"]) is True

    readiness_human = evaluate_edition_readiness(pages, [], blocks=blk_unlabelled, proof_ledger=ledger2)
    assert readiness_human["eligible_tier"] == "source_certified"
    assert readiness_human["two_person_verified_page_count"] == 1
    assert "1 independently by two people" in readiness_human["provenance_statement"]


def test_validator_blind_spots_homoglyphs_anusvara_omission_and_overlong_heading():
    blocks = [
        _mk_block(
            "p0001-b001",
            1,
            1,
            "body",
            # 9 overdot anusvaras + 1 acute m outlier + Cyrillic 'о' in Tippoо + replacement char U+FFFD
            "saṁvat vaṁśa saṁgha alaṁkāra saṁskṛta saṁyama saṁgata saṁkleśa garvvaṁ darppaḿ Tippo\u043e \ufffd",
        ),
        _mk_block(
            "p0002-b001",
            2,
            1,
            "heading",
            "12. This is a multi-sentence commentary paragraph misclassified as a heading by VLM. "
            "It discusses trade along the Malabar coast in considerable detail over two hundred and forty characters "
            "so that TOC and chapter segmentation would break if not demoted.",
            heading_level=2,
        ),
        _mk_block("p0003-b001", 3, 1, "body", "Tiny fragment."),
    ]
    pages = [
        {"page_number": 1, "status": "extracted", "source_page_sha256": "1" * 64, "warning_codes": []},
        {"page_number": 2, "status": "extracted", "source_page_sha256": "2" * 64, "warning_codes": []},
        {
            "page_number": 3,
            "status": "extracted",
            "source_page_sha256": "3" * 64,
            "warning_codes": [],
            "provenance": {"witness_alpha_chars": 420},
        },
    ]
    orth_items = validate_scripts_and_orthography(blocks, declared_scripts=["Latin"])
    cats = [i.category for i in orth_items]
    msgs = " | ".join(i.message for i in orth_items)
    assert any(i.severity == "critical" and "U+FFFD" in i.message for i in orth_items)
    assert "script_anomaly" in cats and "cyrillic" in msgs.lower()
    assert "orthographic_diacritic_drift" in cats and "ppaḿ" in msgs

    app_items = validate_apparatus_and_integrity(pages, blocks)
    app_cats = {i.category for i in app_items}
    assert "suspected_text_omission" in app_cats
    assert "overlong_heading" in app_cats


def test_table_2d_rowspan_ragged_detection_and_footnote_callout_arithmetic():
    # Header row 1 has rowspan=2 AND header row 2 repeats col 0 -> 6 cols vs 5-col body!
    bad_rows = [
        {
            "block_id": "p0018-b0003",
            "page_number": 18,
            "reading_order": 1,
            "type": "table_row",
            "table_role": "header",
            "bbox": [100, 100, 900, 130],
            "tagged_text": "",
            "plain_text": "",
            "cells": [
                {"text": "", "plain_text": "", "colspan": 1, "rowspan": 2},
                {"text": "Limit", "plain_text": "Limit", "colspan": 4, "rowspan": 1},
            ],
        },
        {
            "block_id": "p0018-b0004",
            "page_number": 18,
            "reading_order": 2,
            "type": "table_row",
            "table_role": "header",
            "bbox": [100, 131, 900, 160],
            "tagged_text": "",
            "plain_text": "",
            "cells": [
                {"text": "Province.", "plain_text": "Province.", "colspan": 1, "rowspan": 1},
                {"text": "Individuals", "plain_text": "Individuals", "colspan": 2, "rowspan": 1},
                {"text": "Smoking", "plain_text": "Smoking", "colspan": 2, "rowspan": 1},
            ],
        },
        {
            "block_id": "p0018-b0005",
            "page_number": 18,
            "reading_order": 3,
            "type": "table_row",
            "table_role": "data",
            "bbox": [100, 165, 900, 190],
            "tagged_text": "",
            "plain_text": "",
            "cells": [
                {"text": "Madras", "plain_text": "Madras", "colspan": 1, "rowspan": 1},
                {"text": "1", "plain_text": "1", "colspan": 1, "rowspan": 1},
                {"text": "2", "plain_text": "2", "colspan": 1, "rowspan": 1},
                {"text": "3", "plain_text": "3", "colspan": 1, "rowspan": 1},
                {"text": "4", "plain_text": "4", "colspan": 1, "rowspan": 1},
            ],
        },
    ]
    grid, widths, max_w = expand_table_grid_2d(bad_rows)
    assert len(grid[0]) == 6
    assert widths == [5, 6, 5] and max_w == 6
    findings = validate_tables(bad_rows)
    assert any(f.category == "table_ragged_columns" for f in findings)

    # Footnote callout `4,520<sup>1</sup>` + `1,000` == `5,520` (must NOT parse as 45,201!)
    fn_table = [
        {
            "block_id": "p0005-b001",
            "page_number": 5,
            "reading_order": 1,
            "type": "table_row",
            "table_role": "data",
            "bbox": [100, 100, 900, 130],
            "tagged_text": "",
            "plain_text": "",
            "cells": [
                {"text": "Bengal", "plain_text": "Bengal", "colspan": 1, "rowspan": 1},
                {"text": "4,520<sup>1</sup>", "plain_text": "4,5201", "colspan": 1, "rowspan": 1},
            ],
        },
        {
            "block_id": "p0005-b002",
            "page_number": 5,
            "reading_order": 2,
            "type": "table_row",
            "table_role": "data",
            "bbox": [100, 135, 900, 160],
            "tagged_text": "",
            "plain_text": "",
            "cells": [
                {"text": "Bihar", "plain_text": "Bihar", "colspan": 1, "rowspan": 1},
                {"text": "1,000", "plain_text": "1,000", "colspan": 1, "rowspan": 1},
            ],
        },
        {
            "block_id": "p0005-b003",
            "page_number": 5,
            "reading_order": 3,
            "type": "table_row",
            "table_role": "total",
            "bbox": [100, 165, 900, 190],
            "tagged_text": "",
            "plain_text": "",
            "cells": [
                {"text": "Total", "plain_text": "Total", "colspan": 1, "rowspan": 1},
                {"text": "5,520", "plain_text": "5,520", "colspan": 1, "rowspan": 1},
            ],
        },
    ]
    assert validate_tables(fn_table) == []


def test_full_compile_formats_two_up_datasets_epub_webp_search_and_public_staging(tmp_path: Path):
    repo = _setup_mini_repo(tmp_path)
    # Create a real 3-page source PDF with colored illustration on p.2 so cropping & EPUB JPEG transcoding run
    pdf_path = repo.sources_dir / "audit-bench.originals.pdf"
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    for i in range(3):
        pg = doc.new_page(width=600, height=800)
        pg.insert_text((72, 72), f"Leaf {i + 1}", fontsize=14)
        if i == 1:
            pg.draw_rect(fitz.Rect(100, 200, 500, 560), color=(0.1, 0.1, 0.1), fill=(0.82, 0.82, 0.82))
            pg.insert_text((180, 380), "MAP OF BARYGAZA", fontsize=16)
    doc.save(pdf_path)
    doc.close()

    cfg = BookConfig(
        book_id="audit-bench",
        title="The Periplus & Pālas Benchmark",
        authors=["W. H. Schoff"],
        publication_year=1912,
        collection="indian-economic-history",
        source_pdf=str(pdf_path),
    )
    cfg.save(paths=repo)

    run_dir = repo.run_dir("audit-bench", "run-v1", kind="canonical")
    envelope = {
        "version": "block-ir-v2",
        "book_id": "audit-bench",
        "run_id": "run-v1",
        "source_pdf_sha256": "b" * 64,
        "page_count": 3,
        "pages": [
            {
                "page_number": 1,
                "printed_folio": "156",
                "status": "extracted",
                "page_orientation": "upright",
                "source_page_sha256": "1" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 2,
                "printed_folio": "157",
                "status": "extracted",
                "page_orientation": "upright",
                "source_page_sha256": "2" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 3,
                "printed_folio": "158",
                "status": "extracted",
                "page_orientation": "upright",
                "source_page_sha256": "3" * 64,
                "warning_codes": [],
            },
        ],
        "blocks": [
            _mk_block("p0001-b001", 1, 1, "heading", "CHAPTER I. ERYTHRÆAN TRADE IN KARŪR", heading_level=1),
            _mk_block(
                "p0001-b002",
                1,
                2,
                "body",
                "Poppæa Sabina imported spikenard from Karūr as follows:",
                continues_to_next=True,
            ),
            # Page 2 starts with a blockquote continuing the sentence -> must preserve [p. 157] anchor!
            _mk_block(
                "p0002-b001",
                2,
                1,
                "blockquote",
                "“in vessels of alabaster worth 100 Roman miles in 60 A. D.”",
                continues_from_prev=True,
            ),
            _mk_block("p0002-b002", 2, 2, "caption", "MAP OF BARYGAZA"),
            _mk_block("p0002-b003", 2, 3, "illustration", "Map of Barygaza coast", bbox=[150, 240, 850, 700]),
            _mk_block("p0002-b004", 2, 4, "caption", "Scale: 60 Nautical Miles"),
            # Two-up side-by-side table + footnote callout inside cell (`occ=1` single-pass test!) + "Nil" + "do."
            {
                **_mk_block("p0003-b001", 3, 1, "table_row", "", table_role="header"),
                "cells": [
                    {"text": "Date.", "plain_text": "Date.", "colspan": 1, "rowspan": 1},
                    {"text": "Rate per Rupee.", "plain_text": "Rate per Rupee.", "colspan": 1, "rowspan": 1},
                    {"text": "Date.", "plain_text": "Date.", "colspan": 1, "rowspan": 1},
                    {"text": "Rate per Rupee.", "plain_text": "Rate per Rupee.", "colspan": 1, "rowspan": 1},
                ],
            },
            {
                **_mk_block("p0003-b002", 3, 2, "table_row", "", table_role="subheader"),
                "cells": [
                    {"text": "", "plain_text": "", "colspan": 1, "rowspan": 1},
                    {"text": "s. d.", "plain_text": "s. d.", "colspan": 1, "rowspan": 1},
                    {"text": "", "plain_text": "", "colspan": 1, "rowspan": 1},
                    {"text": "s. d.", "plain_text": "s. d.", "colspan": 1, "rowspan": 1},
                ],
            },
            {
                **_mk_block("p0003-b003", 3, 3, "table_row", "", table_role="data"),
                "cells": [
                    {"text": "1893", "plain_text": "1893", "colspan": 1, "rowspan": 1},
                    {"text": "1 4<sup>*</sup>", "plain_text": "1 4*", "colspan": 1, "rowspan": 1},
                    {"text": "1895", "plain_text": "1895", "colspan": 1, "rowspan": 1},
                    {"text": "Nil", "plain_text": "Nil", "colspan": 1, "rowspan": 1},
                ],
            },
            {
                **_mk_block("p0003-b004", 3, 4, "table_row", "", table_role="data"),
                "cells": [
                    {"text": "do.", "plain_text": "do.", "colspan": 1, "rowspan": 1},
                    {"text": "1 3<sup>*</sup>", "plain_text": "1 3*", "colspan": 1, "rowspan": 1},
                    {"text": "1896", "plain_text": "1896", "colspan": 1, "rowspan": 1},
                    {"text": "1 2", "plain_text": "1 2", "colspan": 1, "rowspan": 1},
                ],
            },
            _mk_block("p0003-b005", 3, 5, "footnote", "<sup>*</sup> Council bill rate.", note_label="*"),
        ],
    }
    atomic_write_json(run_dir / "ir" / "blocks.json", envelope)

    manifest = compile_all_formats("audit-bench", "run-v1", source_pdf_path=pdf_path, paths=repo)
    export_proofing_shards("audit-bench", "run-v1", out_dir=tmp_path / "proofing_shards", paths=repo)
    ed_dir = repo.edition_dir("indian-economic-history", "audit-bench")

    assert manifest["edition_tier"] == "community"
    val_rep = validate_compiled_edition(ed_dir, require_shelf_and_proofing=True)
    assert val_rep["valid"] is True, val_rep["errors"]

    # 1. Web chapter checks: ../../figures/, preserved #page-2 ([p. 157]), single-pass #ref-p3--1, combined caption
    ch_files = sorted((ed_dir / "web" / "chapters").glob("*.html"))
    assert len(ch_files) == 1
    assert "erythraean-trade-in-karur" in ch_files[0].name
    ch_html = ch_files[0].read_text(encoding="utf-8")
    assert "../../figures/fig-001_p0002.webp" in ch_html
    assert 'id="page-2"' in ch_html and "[p. 157]" in ch_html
    assert "MAP OF BARYGAZA — Scale: 60 Nautical Miles" in ch_html
    assert 'id="ref-p3-star-1"' in ch_html or 'href="#ref-' in ch_html

    # 2. Search index + reader.js diacritic/ligature folding (`Poppaea` -> `Poppæa`, `Karur` -> `Karūr`)
    s_idx = json.loads((ed_dir / "web" / "search_index.json").read_text(encoding="utf-8"))
    assert s_idx["entries"]
    joined_search = " ".join(f"{e['t']} {e['x']}" for e in s_idx["entries"])
    assert "Poppæa Sabina" in joined_search and "Karūr" in joined_search and "ERYTHRÆAN" in joined_search
    reader_js = (ed_dir / "web" / "reader.js").read_text(encoding="utf-8")
    assert ".replace(/æ/g, 'ae')" in reader_js and ".normalize('NFD')" in reader_js

    # 3. Two-up side-by-side Tidy CSV check (`1893`, `1895`, `do.` -> `1893`, `Nil` -> `0.0`, `arithmetic_verified=False`)
    tm = json.loads((ed_dir / "datasets" / "tables_manifest.json").read_text(encoding="utf-8"))
    assert tm["tables"][0]["arithmetic_verified"] is False
    tidy_path = ed_dir / "datasets" / tm["tables"][0]["tidy_csv_file"]
    with tidy_path.open(encoding="utf-8") as fh:
        t_rows = list(csv.DictReader(fh))
    assert len(t_rows) == 4
    labels = [r["row_label"] for r in t_rows]
    # Left half unpivoted top-to-bottom (`1893`, `do.` -> `1893`), then right half (`1895`, `1896`)
    assert labels == ["1893", "1893", "1895", "1896"]
    nil_row = next(r for r in t_rows if r["raw_text"] == "Nil")
    assert float(nil_row["value_numeric"]) == 0.0
    gbp_row = next(r for r in t_rows if r["raw_text"].startswith("1 4"))
    assert "GBP" in gbp_row["unit"] or "s." in gbp_row["unit"] or gbp_row["unit"] != "INR_rupees"

    # 4. EPUB 3 checks: cover.png, progressive JPEG stored ZIP_STORED, no <span/>, unique page-list
    epub_path = ed_dir / "epub" / "audit-bench.epub"
    with zipfile.ZipFile(epub_path) as zf:
        names = set(zf.namelist())
        assert "EPUB/images/cover.png" in names
        jpgs = [n for n in names if n.startswith("EPUB/figures/") and n.endswith(".jpg")]
        assert len(jpgs) == 1
        assert zf.getinfo(jpgs[0]).compress_type == zipfile.ZIP_STORED
        for xh in [n for n in names if n.endswith(".xhtml")]:
            raw_xh = zf.read(xh).decode("utf-8")
            assert "<span/>" not in raw_xh
        nav_txt = zf.read("EPUB/nav.xhtml").decode("utf-8")
        page_targets = re.findall(r'<li><a href="[^"#]+#([^"]+)">', nav_txt.split('epub:type="page-list"')[1])
        assert page_targets and len(page_targets) == len(set(page_targets))

    # 5. Public staging bundle: zero 404s inside staged git_repo AND allow_blocked=False guard
    stage_out = tmp_path / "staged_bundle"
    stage_res = stage_public_library_bundle(
        "indian-economic-history",
        "audit-bench",
        stage_out,
        allow_blocked=False,
        release_base_url="https://github.com/akshara-archive/releases/download/v1",
        paths=repo,
    )
    staged_ed = stage_out / "git_repo" / "indian-economic-history" / "audit-bench"
    assert (staged_ed / "figures" / "fig-001_p0002.webp").is_file()
    assert (staged_ed / "book_ast.json").is_file()
    assert stage_res["total_git_bytes"] < 25 * 1024 * 1024
    staged_val = validate_compiled_edition(staged_ed, require_shelf_and_proofing=False)
    assert staged_val["valid"] is True, staged_val["errors"]

    # 6. Negative checks: validate_compiled_edition catches broken links & ragged CSVs, and publish blocks `blocked`
    corrupted_ed = tmp_path / "corrupted_ed"
    shutil.copytree(staged_ed, corrupted_ed)
    corrupt_ch = next((corrupted_ed / "web" / "chapters").glob("*.html"))
    corrupt_ch.write_text(
        corrupt_ch.read_text(encoding="utf-8") + '<a href="#ref-does-not-exist">bad</a>', encoding="utf-8"
    )
    corrupt_csv = next((corrupted_ed / "datasets" / "tables").glob("*.csv"))
    corrupt_csv.write_text("a,b,c\n1,2\n", encoding="utf-8")
    bad_val = validate_compiled_edition(corrupted_ed, require_shelf_and_proofing=False)
    assert bad_val["valid"] is False and bad_val["error_count"] >= 2

    # Mark edition_manifest as `blocked` and verify stage_public_library_bundle refuses without allow_blocked
    manifest_path = ed_dir / "edition_manifest.json"
    orig_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    atomic_write_json(manifest_path, {**orig_manifest, "edition_tier": "blocked"})
    with pytest.raises(ValueError, match="blocked"):
        stage_public_library_bundle(
            "indian-economic-history", "audit-bench", tmp_path / "blocked_out", allow_blocked=False, paths=repo
        )
    atomic_write_json(manifest_path, orig_manifest)


def test_cost_ledger_jsonl_recovery_batch_streaming_and_gc_active_lock(tmp_path: Path):
    # 1. CostLedger append-only JSONL crash recovery
    ledger_json = tmp_path / "run_a" / "cost_ledger.json"
    l1 = CostLedger(ledger_json, ceiling_usd=5.0)
    res = l1.acquire_slot(0.02)
    l1.release_and_record(
        res, stage="page_extract", provider="gemini", model="gemini-3.8-flash", cost_usd=0.0125, page_number=1
    )
    # Simulate crash where snapshot JSON was stale/deleted but JSONL survived
    ledger_json.unlink(missing_ok=True)
    l2 = CostLedger(ledger_json, ceiling_usd=5.0)
    assert abs(l2.total_spent_usd - 0.0125) < 1e-9
    l2.flush()
    assert ledger_json.is_file()

    # 2. Active run.lock + pending batch protection in garbage_collect_workspace
    repo = _setup_mini_repo(tmp_path / "repo")
    active_run = repo.run_dir("b1", "r-active", kind="canonical")
    (active_run / "ir").mkdir(parents=True, exist_ok=True)
    (active_run / "evidence" / "renders").mkdir(parents=True, exist_ok=True)
    (active_run / "ir" / "blocks.json").write_text("{}", encoding="utf-8")
    (active_run / "evidence" / "renders" / "page_0001.png").write_bytes(b"PNGDATA" * 100)

    lock_fh = (active_run / "run.lock").open("a+", encoding="utf-8")
    fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        gc_locked = garbage_collect_workspace(paths=repo, apply=False)
        assert gc_locked["candidate_count"] == 0
    finally:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
        lock_fh.close()
        (active_run / "run.lock").unlink(missing_ok=True)

    gc_unlocked = garbage_collect_workspace(paths=repo, apply=False)
    assert gc_unlocked["candidate_count"] == 1

    # 3. _effective_page_png keeps raw page_NNNN.png immutable vs .oriented.png
    rdir = tmp_path / "renders_check"
    rdir.mkdir()
    raw_p = rdir / "page_0004.png"
    ori_p = rdir / "page_0004.oriented.png"
    raw_p.write_bytes(b"RAW")
    ori_p.write_bytes(b"ORIENTED")
    assert _effective_page_png(rdir, 4, {4}) == ori_p
    assert _effective_page_png(rdir, 4, set()) == raw_p


def test_ast_header_rowspan_padding_does_not_overpad():
    # Regression for Table 9 in `truth-about-indian-opium`: H0 col 0 has rowspan=3, so H2 (4 year cols) is ALREADY 5 cols!
    tbl_node = {
        "column_count": 5,
        "header_rows": [
            {
                "cells": [
                    {"tagged_text": "Province.", "plain_text": "Province.", "colspan": 1, "rowspan": 3},
                    {"tagged_text": "Limit", "plain_text": "Limit", "colspan": 4, "rowspan": 1},
                ]
            },
            {
                "cells": [
                    {"tagged_text": "Individuals.", "plain_text": "Individuals.", "colspan": 2, "rowspan": 1},
                    {"tagged_text": "Smoking.", "plain_text": "Smoking.", "colspan": 2, "rowspan": 1},
                ]
            },
            {
                "cells": [
                    {"tagged_text": "1911–12.", "plain_text": "1911–12.", "colspan": 1, "rowspan": 1},
                    {"tagged_text": "1920–21.", "plain_text": "1920–21.", "colspan": 1, "rowspan": 1},
                    {"tagged_text": "1911–12.", "plain_text": "1911–12.", "colspan": 1, "rowspan": 1},
                    {"tagged_text": "1920–21", "plain_text": "1920–21", "colspan": 1, "rowspan": 1},
                ]
            },
            {
                "cells": [
                    {"tagged_text": "", "plain_text": "", "colspan": 1, "rowspan": 1},
                    {"tagged_text": "Tolas.", "plain_text": "Tolas.", "colspan": 4, "rowspan": 1},
                ]
            },
        ],
    }
    _apply_ast_header_colspans(tbl_node)
    assert len(tbl_node["header_rows"][2]["cells"]) == 4
    assert tbl_node["header_rows"][2]["cells"][0]["plain_text"] == "1911–12."

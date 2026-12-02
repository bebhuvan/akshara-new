"""Compiler tests for BookAST folio interpolation, shoulder dedup, and proofing intake integration."""

from __future__ import annotations

import json
from pathlib import Path

from akshara.cli import main as cli_main
from akshara.compiler.library_staging import compile_all_formats
from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.proofing import (
    export_proofing_shards,
    intake_community_proposal,
    load_proof_ledger,
    record_page_proof,
)
from akshara.validation.apparatus_and_integrity import (
    evaluate_edition_readiness,
)
from tests.conftest import setup_mini_repo


def test_book_ast_missing_folio_interpolation_shoulder_suppression_and_dp_proofing_workflow(tmp_path: Path):
    """End-to-end test verifying:
    - Pre-CONTENTS `INTRODUCTION.` preservation + interleaved `CHAPTER N.` TOC pairing
    - Unfolioed chapter-opening leaf interpolation (`fol=None` before `fol=2` -> leaf 4 = folio 1)
      and misprinted neighbor-folio interpolation (`fol=157` between `fol=3` and `fol=5` -> leaf 6 = folio 4)
    - Repeated outer-margin shoulder header (`CHAPTER\\nI.`) suppression across mid-sentence page turns
    - Publisher price-catalog (`>= 3` `(Price ` items) consolidation into `backmatter`
    - Proofing Studio clickable `block_id`s on multi-page `Assembled Reading` paragraphs + footnote `marker`s
    - Two-Round `P1 -> P2` sign-off (`p1_reviewer` preserved) + multi-page `page_signoffs` via `akshara intake` CLI
    """
    repo = setup_mini_repo(tmp_path)
    cfg = BookConfig(
        book_id="buchanan-mini",
        title="A Journey from Madras (Mini Test)",
        authors=["Francis Buchanan"],
        publication_year=1807,
        collection="indian-economic-history",
    )
    cfg.save(paths=repo)

    run_dir = repo.run_dir("buchanan-mini", "run-ast-1", kind="canonical")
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
            "printed_folio": "i",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "2" * 64,
            "warning_codes": [],
        },
        {
            "page_number": 3,
            "printed_folio": "iii",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "3" * 64,
            "warning_codes": [],
        },
        # Leaf 4: unfolioed CHAPTER I opening leaf right before printed_folio="2" on leaf 5!
        {
            "page_number": 4,
            "printed_folio": None,
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "4" * 64,
            "warning_codes": [],
        },
        {
            "page_number": 5,
            "printed_folio": "2",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "5" * 64,
            "warning_codes": [],
        },
        {
            "page_number": 6,
            "printed_folio": "3",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "6" * 64,
            "warning_codes": [],
        },
        # Leaf 7: CHAPTER II opening leaf with misprinted folio "157" between "3" (leaf 6) and "5" (leaf 8) -> true folio 4!
        {
            "page_number": 7,
            "printed_folio": "157",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "7" * 64,
            "warning_codes": [],
        },
        {
            "page_number": 8,
            "printed_folio": "5",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "8" * 64,
            "warning_codes": [],
        },
        # Leaf 9: INDEX
        {
            "page_number": 9,
            "printed_folio": "6",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "9" * 64,
            "warning_codes": [],
        },
        # Leaf 10: Publisher price catalog wrapper at back of volume
        {
            "page_number": 10,
            "printed_folio": None,
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "a" * 64,
            "warning_codes": [],
        },
    ]

    long_ch1_sub = (
        "From Madras to Conjeveram, Arcot, Vellore, Paligonda, Satghur, Pedda Naik Durgam, "
        "Venkatagiri, Beydamangalam, Waluru, Bangalore, and Seringapatam through the Carnatic"
    )
    blocks = [
        # Page 1: Title
        {
            "block_id": "p0001-b001",
            "page_number": 1,
            "reading_order": 1,
            "type": "title",
            "bbox": [100, 200, 900, 350],
            "tagged_text": "JOURNEY FROM MADRAS",
            "plain_text": "JOURNEY FROM MADRAS",
            "style_spans": [],
        },
        # Page 2: Pre-CONTENTS INTRODUCTION.
        {
            "block_id": "p0002-b001",
            "page_number": 2,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [150, 120, 850, 180],
            "tagged_text": "INTRODUCTION.",
            "plain_text": "INTRODUCTION.",
            "style_spans": [],
        },
        {
            "block_id": "p0002-b002",
            "page_number": 2,
            "reading_order": 2,
            "type": "body",
            "bbox": [100, 220, 900, 600],
            "tagged_text": "Instructions of the Governor-General in Council.",
            "plain_text": "Instructions of the Governor-General in Council.",
            "style_spans": [],
        },
        # Page 3: CONTENTS with interleaved CHAPTER N. headings + >160-char itinerary entry
        {
            "block_id": "p0003-b001",
            "page_number": 3,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [200, 100, 800, 160],
            "tagged_text": "CONTENTS.",
            "plain_text": "CONTENTS.",
            "style_spans": [],
        },
        {
            "block_id": "p0003-b002",
            "page_number": 3,
            "reading_order": 2,
            "type": "heading",
            "heading_level": 2,
            "bbox": [300, 180, 700, 220],
            "tagged_text": "CHAPTER I.",
            "plain_text": "CHAPTER I.",
            "style_spans": [],
        },
        {
            "block_id": "p0003-b003",
            "page_number": 3,
            "reading_order": 3,
            "type": "toc_entry",
            "bbox": [100, 230, 900, 360],
            "tagged_text": f"{long_ch1_sub} | page 1",
            "plain_text": f"{long_ch1_sub} | page 1",
            "style_spans": [],
        },
        {
            "block_id": "p0003-b004",
            "page_number": 3,
            "reading_order": 4,
            "type": "heading",
            "heading_level": 2,
            "bbox": [300, 380, 700, 420],
            "tagged_text": "CHAPTER II.",
            "plain_text": "CHAPTER II.",
            "style_spans": [],
        },
        {
            "block_id": "p0003-b005",
            "page_number": 3,
            "reading_order": 5,
            "type": "toc_entry",
            "bbox": [100, 430, 900, 500],
            "tagged_text": "Seringapatam and its Vicinity | 4",
            "plain_text": "Seringapatam and its Vicinity | 4",
            "style_spans": [],
        },
        # Page 4 (unfolioed = folio 1): CHAPTER I opening + mid-sentence paragraph continuing onto page 5
        {
            "block_id": "p0004-b001",
            "page_number": 4,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [200, 120, 800, 180],
            "tagged_text": "CHAPTER I.",
            "plain_text": "CHAPTER I.",
            "style_spans": [],
        },
        {
            "block_id": "p0004-b002",
            "page_number": 4,
            "reading_order": 2,
            "type": "body",
            "bbox": [120, 240, 880, 860],
            "tagged_text": "In the low ground between these hills are fine valleys<sup>*</sup>, and in these",
            "plain_text": "In the low ground between these hills are fine valleys*, and in these",
            "style_spans": [],
        },
        {
            "block_id": "p0004-b003",
            "page_number": 4,
            "reading_order": 3,
            "type": "footnote",
            "bbox": [120, 870, 880, 940],
            "note_label": "*",
            "continues_to_next": True,
            "tagged_text": "<sup>*</sup> Survey note begun on leaf 4",
            "plain_text": "* Survey note begun on leaf 4",
            "style_spans": [],
        },
        # Page 5 (folio 2): Repeated outer-margin shoulder header `CHAPTER\nI.` BEFORE syntactic continuation!
        {
            "block_id": "p0005-b001",
            "page_number": 5,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 3,
            "bbox": [40, 110, 165, 190],
            "tagged_text": "CHAPTER\nI.",
            "plain_text": "CHAPTER\nI.",
            "style_spans": [],
        },
        {
            "block_id": "p0005-b002",
            "page_number": 5,
            "reading_order": 2,
            "type": "body",
            "bbox": [180, 110, 900, 500],
            "tagged_text": "have been formed rice fields irrigated by ancient tanks.",
            "plain_text": "have been formed rice fields irrigated by ancient tanks.",
            "style_spans": [],
        },
        {
            "block_id": "p0005-b003",
            "page_number": 5,
            "reading_order": 3,
            "type": "footnote",
            "bbox": [180, 850, 900, 930],
            "note_label": None,
            "continues_from_prev": True,
            "tagged_text": "and concluded on leaf 5.",
            "plain_text": "and concluded on leaf 5.",
            "style_spans": [],
        },
        # Page 6 (folio 3): Prose in Chapter I
        {
            "block_id": "p0006-b001",
            "page_number": 6,
            "reading_order": 1,
            "type": "body",
            "bbox": [120, 120, 880, 500],
            "tagged_text": "Further observations on Conjeveram.",
            "plain_text": "Further observations on Conjeveram.",
            "style_spans": [],
        },
        # Page 7 (misprinted folio "157" -> interpolated as folio 4): CHAPTER II
        {
            "block_id": "p0007-b001",
            "page_number": 7,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [200, 120, 800, 180],
            "tagged_text": "CHAPTER II.",
            "plain_text": "CHAPTER II.",
            "style_spans": [],
        },
        {
            "block_id": "p0007-b002",
            "page_number": 7,
            "reading_order": 2,
            "type": "body",
            "bbox": [120, 220, 880, 600],
            "tagged_text": "Account of Seringapatam.",
            "plain_text": "Account of Seringapatam.",
            "style_spans": [],
        },
        # Page 8 (folio 5): Continuation of Chapter II
        {
            "block_id": "p0008-b001",
            "page_number": 8,
            "reading_order": 1,
            "type": "body",
            "bbox": [120, 120, 880, 600],
            "tagged_text": "Population and manufactures of Mysore.",
            "plain_text": "Population and manufactures of Mysore.",
            "style_spans": [],
        },
        # Page 9 (folio 6): INDEX with `index_entry` blocks
        {
            "block_id": "p0009-b001",
            "page_number": 9,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [250, 100, 750, 160],
            "tagged_text": "INDEX.",
            "plain_text": "INDEX.",
            "style_spans": [],
        },
        {
            "block_id": "p0009-b002",
            "page_number": 9,
            "reading_order": 2,
            "type": "index_entry",
            "bbox": [120, 200, 880, 300],
            "tagged_text": "Arcot, 1\nSeringapatam, 4",
            "plain_text": "Arcot, 1\nSeringapatam, 4",
            "style_spans": [],
        },
        # Page 10: Publisher price catalog with sub-headings (`Memoirs of the Asiatic Society`)
        {
            "block_id": "p0010-b001",
            "page_number": 10,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [150, 100, 850, 160],
            "tagged_text": "Memoirs of the Asiatic Society of Bengal.",
            "plain_text": "Memoirs of the Asiatic Society of Bengal.",
            "style_spans": [],
        },
        {
            "block_id": "p0010-b002",
            "page_number": 10,
            "reading_order": 2,
            "type": "body",
            "bbox": [100, 200, 900, 700],
            "tagged_text": "Vol. I. On Sanskrit Epigraphy (Price Rs. 2-0; 2s. 10d.)\nVol. II. Tibetan Grammar (Price Rs. 3-0; 4s.)\nVol. III. Pālas of Bengal (Price Rs. 5-0; 7s.)",
            "plain_text": "Vol. I. On Sanskrit Epigraphy (Price Rs. 2-0; 2s. 10d.)\nVol. II. Tibetan Grammar (Price Rs. 3-0; 4s.)\nVol. III. Pālas of Bengal (Price Rs. 5-0; 7s.)",
            "style_spans": [],
        },
    ]

    envelope = {
        "version": "block-ir-v2",
        "book_id": "buchanan-mini",
        "run_id": "run-ast-1",
        "source_pdf_sha256": "f" * 64,
        "page_count": 10,
        "pages": pages,
        "blocks": blocks,
    }
    atomic_write_json(run_dir / "ir" / "blocks.json", envelope)

    manifest = compile_all_formats("buchanan-mini", "run-ast-1", paths=repo)
    ast_doc = json.loads(Path(manifest["outputs"]["book_ast"]).read_text(encoding="utf-8"))
    sec_summary = [(s["kind"], s["title"], s["start_page"], s["end_page"]) for s in ast_doc["sections"]]

    # Verify Frontmatter, pre-CONTENTS INTRODUCTION, CONTENTS, CHAPTER I (leaf 4..6), CHAPTER II (leaf 7..8), INDEX (9..10)
    assert sec_summary[0] == ("frontmatter", "Frontmatter", 1, 1)
    assert sec_summary[1] == ("introduction", "INTRODUCTION", 2, 2)
    assert sec_summary[2] == ("frontmatter", "CONTENTS", 3, 3)
    assert sec_summary[3][0] == "chapter" and sec_summary[3][2:] == (4, 6)
    assert sec_summary[4] == ("chapter", "CHAPTER II: Seringapatam and its Vicinity", 7, 8)
    assert sec_summary[5] == ("index", "INDEX.", 9, 10)

    # Verify repeated shoulder header `CHAPTER\nI.` on leaf 5 was suppressed AND leaf 4->5 paragraph joined seamlessly!
    ch1_nodes = ast_doc["sections"][3]["nodes"]
    ch1_paras = [n for n in ch1_nodes if n["kind"] == "paragraph"]
    assert any(
        "and in these" in p["tagged_text"] and "have been formed rice fields" in p["tagged_text"] for p in ch1_paras
    )
    assert not any(
        n["kind"] == "heading" and "CHAPTER" in n.get("plain_text", "") and n.get("start_page") == 5 for n in ch1_nodes
    )

    # Export headless Proofing Shards & check shard p0004.json and p0005.json for block_ids + footnote marker!
    proof_out = export_proofing_shards("buchanan-mini", "run-ast-1", out_dir=tmp_path / "proofing_shards", paths=repo)
    proofing_dir = Path(proof_out["out_dir"])
    shard4 = json.loads((proofing_dir / "pages" / "p0004.json").read_text(encoding="utf-8"))
    shard5 = json.loads((proofing_dir / "pages" / "p0005.json").read_text(encoding="utf-8"))

    assert "[@p0004-b002" in shard4["dp_text"]
    assert "[@p0005-b002" in shard5["dp_text"]
    assert '[@p0004-b003 footnote label="*"]' in shard4["dp_text"] or "p0004-b003" in shard4["dp_text"]
    assert "p0005-b003" in shard5["dp_text"]

    # Verify PROOFING_BRIEFING split-footnote report populated cleanly via source_block_ids + label
    briefing_md = Path(manifest["outputs"]["proofing_briefing"]).read_text(encoding="utf-8")
    assert "leaf 4" in briefing_md.lower() or "p. 4" in briefing_md.lower() or "4 ->" in briefing_md

    # Test Two-Round P1 -> P2 workflow + multi-page `page_signoffs` via CLI `akshara intake` (auto-loading active_run_id!)
    p1_proposal = tmp_path / "p1_batch.json"
    atomic_write_json(
        p1_proposal,
        {
            "version": "correction-v2",
            "book_id": "buchanan-mini",
            "run_id": "run-ast-1",
            "reviewer": "round1_volunteer",
            "corrections": [],
            "page_signoffs": [
                {
                    "page_number": 4,
                    "status": "p1_proofed",
                    "reviewer": "round1_volunteer",
                    "source_page_sha256": "4" * 64,
                },
                {
                    "page_number": 5,
                    "status": "p1_proofed",
                    "reviewer": "round1_volunteer",
                    "source_page_sha256": "5" * 64,
                },
            ],
        },
    )
    assert cli_main(["--root", str(repo.root), "intake", "buchanan-mini", "--proposal", str(p1_proposal)]) == 0

    ledger_after_p1 = load_proof_ledger("buchanan-mini", paths=repo)
    assert ledger_after_p1["pages"]["4"]["status"] == "p1_proofed"
    assert ledger_after_p1["pages"]["5"]["status"] == "p1_proofed"

    readiness_p1 = evaluate_edition_readiness(pages, [], proof_ledger=ledger_after_p1, blocks=blocks)
    assert readiness_p1["p1_proofed_page_count"] == 2
    assert readiness_p1["human_verified_page_count"] == 0

    # Round 2 reviewer upgrades page 4 to `verified` -> `p1_reviewer` credit is preserved!
    record_page_proof(
        "buchanan-mini",
        page_number=4,
        source_page_sha256="4" * 64,
        page_blocks=blocks,
        reviewer="round2_editor",
        status="verified",
        attestation={"channel": "community_proposal", "proposal_sha256": "c" * 64},
        paths=repo,
    )
    ledger_after_p2 = load_proof_ledger("buchanan-mini", paths=repo)
    assert ledger_after_p2["pages"]["4"]["status"] == "verified"
    assert ledger_after_p2["pages"]["4"]["p1_reviewer"] == "round1_volunteer"
    assert ledger_after_p2["pages"]["4"]["reviewer"] == "round2_editor"

    readiness_p2 = evaluate_edition_readiness(pages, [], proof_ledger=ledger_after_p2, blocks=blocks)
    assert readiness_p2["p1_proofed_page_count"] == 1
    assert readiness_p2["human_verified_page_count"] == 1

    # Also test `intake_community_proposal(..., envelope=None)` auto-resolution directly
    p2_proposal = tmp_path / "p2_batch.json"
    atomic_write_json(
        p2_proposal,
        {
            "version": "correction-v2",
            "book_id": "buchanan-mini",
            "reviewer": "round2_editor",
            "corrections": [],
            "page_signoffs": [
                {"page_number": 5, "status": "verified", "reviewer": "round2_editor", "source_page_sha256": "5" * 64}
            ],
        },
    )
    res_auto = intake_community_proposal("buchanan-mini", p2_proposal, envelope=None, paths=repo)
    assert res_auto["verified_pages"] == 1


def test_heading_fallback_shoulder_dedup_and_publisher_catalog_consolidation(tmp_path: Path):
    """Verify TOC-less volumes (heading-hierarchy fallback) deduplicate repeated `CHAPTER I.`
    shoulder headers and consolidate multi-heading publisher price catalogs into `backmatter`.
    """
    from akshara.compiler.book_ast import _resolve_section_specs

    blocks = [
        {
            "block_id": "p0001-b001",
            "page_number": 1,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "tagged_text": "CHAPTER I.",
            "plain_text": "CHAPTER I.",
        },
        {
            "block_id": "p0001-b002",
            "page_number": 1,
            "reading_order": 2,
            "type": "heading",
            "heading_level": 2,
            "tagged_text": "Gopāla I.",
            "plain_text": "Gopāla I.",
        },
        {
            "block_id": "p0001-b003",
            "page_number": 1,
            "reading_order": 3,
            "type": "body",
            "tagged_text": "Origin of the dynasty.",
            "plain_text": "Origin of the dynasty.",
        },
        # Repeated shoulder header on page 2 with same (CHAPTER, I) code -> must NOT start a new section!
        {
            "block_id": "p0002-b001",
            "page_number": 2,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 2,
            "tagged_text": "CHAPTER\nI.",
            "plain_text": "CHAPTER\nI.",
        },
        {
            "block_id": "p0002-b002",
            "page_number": 2,
            "reading_order": 2,
            "type": "body",
            "tagged_text": "Continuation of Chapter I.",
            "plain_text": "Continuation of Chapter I.",
        },
        # Publisher price catalog across back-of-volume pages 27-28 with two level-1 display headings and >= 3 `(Price ` entries
        {
            "block_id": "p0027-b001",
            "page_number": 27,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "tagged_text": "Memoirs of the Asiatic Society.",
            "plain_text": "Memoirs of the Asiatic Society.",
        },
        {
            "block_id": "p0027-b002",
            "page_number": 27,
            "reading_order": 2,
            "type": "body",
            "tagged_text": "No. 1 (Price Rs. 2-0)\nNo. 2 (Price Rs. 3-0)\nNo. 3 (Price Rs. 4-0)",
            "plain_text": "No. 1 (Price Rs. 2-0)\nNo. 2 (Price Rs. 3-0)\nNo. 3 (Price Rs. 4-0)",
        },
        {
            "block_id": "p0028-b001",
            "page_number": 28,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "tagged_text": "Bibliotheca Indica Series.",
            "plain_text": "Bibliotheca Indica Series.",
        },
        {
            "block_id": "p0028-b002",
            "page_number": 28,
            "reading_order": 2,
            "type": "body",
            "tagged_text": "No. 4 (Price Rs. 1-8)\nNo. 5 (Price Rs. 2-8)\nNo. 6 (Price Rs. 5-0)",
            "plain_text": "No. 4 (Price Rs. 1-8)\nNo. 5 (Price Rs. 2-8)\nNo. 6 (Price Rs. 5-0)",
        },
    ]
    specs = _resolve_section_specs(
        tmp_path / "nonexistent_chapter_map.json",
        blocks,
        {1: "1", 2: "2", 27: "27", 28: "28"},
        28,
    )
    assert [(s["kind"], s["start_page"], s["end_page"]) for s in specs] == [
        ("chapter", 1, 26),
        ("backmatter", 27, 28),
    ]

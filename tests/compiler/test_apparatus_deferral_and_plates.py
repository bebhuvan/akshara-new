"""BookAST apparatus deferral, D48 invariants, geometric plate pairing, and compound callout tests."""

from __future__ import annotations

import json
from pathlib import Path

import pymupdf as fitz

from akshara.compiler.library_staging import compile_all_formats
from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from tests.conftest import setup_mini_repo


def test_d48_plate_apparatus_deferral_margin_seam_guards_and_apparatus_integrity(tmp_path: Path):
    repo = setup_mini_repo(tmp_path)
    cfg = BookConfig(
        book_id="d48-check",
        title="Archival Assembly Verification",
        authors=["Test Editor"],
        publication_year=1908,
        collection="indian-economic-history",
    )
    cfg.save(paths=repo)
    run_dir = repo.run_dir("d48-check", "run-d48", kind="canonical")

    env = {
        "version": "block-ir-v2",
        "book_id": "d48-check",
        "run_id": "run-d48",
        "source_pdf_sha256": "b" * 64,
        "page_count": 7,
        "pages": [
            {"page_number": i, "printed_folio": str(i), "status": "extracted", "source_page_sha256": str(i) * 64}
            for i in range(1, 8)
        ],
        "blocks": [
            # Page 1: incomplete pre-plate sentence + footnote 1 ending with period
            {
                "block_id": "p1b1",
                "page_number": 1,
                "reading_order": 1,
                "type": "heading",
                "plain_text": "Chapter I",
                "tagged_text": "Chapter I",
                "style_spans": [],
                "bbox": [50, 50, 900, 90],
            },
            {
                "block_id": "p1b2",
                "page_number": 1,
                "reading_order": 2,
                "type": "body",
                "plain_text": "He was murdered by his mercenary troops.1 Although",
                "tagged_text": "He was murdered by his mercenary troops.<sup>1</sup> Although",
                "continues_to_next": True,
                "style_spans": [],
                "bbox": [50, 120, 900, 300],
            },
            {
                "block_id": "p1b3",
                "page_number": 1,
                "reading_order": 3,
                "type": "footnote",
                "note_label": "1",
                "continues_to_next": True,
                "plain_text": "1 Julien, op. cit., 2. 242.",
                "tagged_text": "<sup>1</sup> Julien, op. cit., 2. 242.",
                "style_spans": [],
                "bbox": [50, 820, 900, 880],
            },
            # Page 2: plate leaf with body-typed cross-reference "(See page xi)" + engraver signature "Warner sc."
            {
                "block_id": "p2b1",
                "page_number": 2,
                "reading_order": 1,
                "type": "illustration",
                "plain_text": "Bhabra Edict Plate",
                "tagged_text": "Bhabra Edict Plate",
                "style_spans": [],
                "bbox": [80, 100, 920, 750],
            },
            {
                "block_id": "p2b2",
                "page_number": 2,
                "reading_order": 2,
                "type": "caption",
                "plain_text": "Asoka's Bhabra Edict.",
                "tagged_text": "Asoka's Bhabra Edict.",
                "style_spans": [],
                "bbox": [120, 770, 880, 810],
            },
            {
                "block_id": "p2b3",
                "page_number": 2,
                "reading_order": 3,
                "type": "body",
                "plain_text": "(See page xi)",
                "tagged_text": "(See page xi)",
                "style_spans": [],
                "bbox": [400, 820, 600, 850],
            },
            {
                "block_id": "p2b4",
                "page_number": 2,
                "reading_order": 4,
                "type": "body",
                "plain_text": "Warner sc.",
                "tagged_text": "<i>Warner sc.</i>",
                "style_spans": [],
                "bbox": [720, 855, 880, 880],
            },
            # Page 3: blank plate verso (0 blocks)
            # Page 4: prose continuation + refuted single-page footnote cont + margin-seam colon-dash & .) guards
            {
                "block_id": "p4b1",
                "page_number": 4,
                "reading_order": 1,
                "type": "body",
                "continues_from_prev": True,
                "plain_text": "this disquieting communication arrived1, it was answered as follows:—",
                "tagged_text": "this disquieting communication arrived<sup>1</sup>, it was answered as follows:—",
                "style_spans": [],
                "bbox": [50, 100, 900, 220],
            },
            {
                "block_id": "p4b2",
                "page_number": 4,
                "reading_order": 2,
                "type": "margin_note",
                "plain_text": "Royal reply.",
                "tagged_text": "Royal reply.",
                "style_spans": [],
                "bbox": [10, 250, 90, 300],
            },
            {
                "block_id": "p4b3",
                "page_number": 4,
                "reading_order": 3,
                "type": "body",
                "plain_text": "In 1882 the treaty was ratified (Manual, II, 122.)",
                "tagged_text": "In 1882 the treaty was ratified (Manual, II, 122.)",
                "style_spans": [],
                "bbox": [100, 240, 900, 320],
            },
            {
                "block_id": "p4b4",
                "page_number": 4,
                "reading_order": 4,
                "type": "margin_note",
                "plain_text": "Later clause.",
                "tagged_text": "Later clause.",
                "style_spans": [],
                "bbox": [10, 350, 90, 400],
            },
            {
                "block_id": "p4b5",
                "page_number": 4,
                "reading_order": 5,
                "type": "body",
                "plain_text": "Subsequently the garrison withdrew.2",
                "tagged_text": "Subsequently the garrison withdrew.<sup>2</sup>",
                "style_spans": [],
                "bbox": [100, 340, 900, 410],
            },
            {
                "block_id": "p4b6",
                "page_number": 4,
                "reading_order": 6,
                "type": "footnote",
                "note_label": None,
                "continues_from_prev": True,
                "plain_text": "Beal, Records, 2. 261.",
                "tagged_text": "Beal, <i>Records</i>, 2. 261.",
                "style_spans": [],
                "bbox": [50, 800, 900, 840],
            },
            {
                "block_id": "p4b7",
                "page_number": 4,
                "reading_order": 7,
                "type": "footnote",
                "note_label": "2",
                "plain_text": "2 Watters, On Yuan Chwang, 1. 211.",
                "tagged_text": "<sup>2</sup> Watters, <i>On Yuan Chwang</i>, 1. 211.",
                "style_spans": [],
                "bbox": [50, 845, 900, 885],
            },
            # Page 5: table with compound <sup>1,2</sup> callout, overflowing thead rowspan=3,
            # 1-cell numeric total, table-side margin note, and seal illustration callout
            {
                "block_id": "p5b1",
                "page_number": 5,
                "reading_order": 1,
                "type": "margin_note",
                "plain_text": "Civil suits.",
                "tagged_text": "Civil suits.",
                "style_spans": [],
                "bbox": [10, 150, 80, 200],
            },
            {
                "block_id": "p5b2",
                "page_number": 5,
                "reading_order": 2,
                "type": "table_row",
                "table_role": "header",
                "plain_text": "District. | Assessment1.",
                "tagged_text": "District. | Assessment<sup>1</sup>.",
                "cells": [
                    {"text": "District.", "plain_text": "District.", "colspan": 1, "rowspan": 3},
                    {"text": "Assessment<sup>1</sup>.", "plain_text": "Assessment1.", "colspan": 1, "rowspan": 1},
                ],
                "style_spans": [],
                "bbox": [90, 120, 900, 160],
            },
            {
                "block_id": "p5b3",
                "page_number": 5,
                "reading_order": 3,
                "type": "table_row",
                "table_role": "header",
                "plain_text": "Rs.",
                "tagged_text": "Rs.",
                "cells": [{"text": "Rs.", "plain_text": "Rs.", "colspan": 1, "rowspan": 1}],
                "style_spans": [],
                "bbox": [90, 165, 900, 195],
            },
            {
                "block_id": "p5b4",
                "page_number": 5,
                "reading_order": 4,
                "type": "table_row",
                "table_role": "data",
                "plain_text": "Delhi | 1,21,500",
                "tagged_text": "Delhi | <sup>1,2</sup>1,500",
                "cells": [
                    {"text": "Delhi", "plain_text": "Delhi", "colspan": 1, "rowspan": 1},
                    {"text": "<sup>1,2</sup>1,500", "plain_text": "1,21,500", "colspan": 1, "rowspan": 1},
                ],
                "style_spans": [],
                "bbox": [90, 200, 900, 240],
            },
            {
                "block_id": "p5b5",
                "page_number": 5,
                "reading_order": 5,
                "type": "footnote",
                "note_label": "1",
                "plain_text": "1 Approximate correspondence only.",
                "tagged_text": "<sup>1</sup> Approximate correspondence only.",
                "style_spans": [],
                "bbox": [50, 800, 900, 835],
            },
            {
                "block_id": "p5b6",
                "page_number": 5,
                "reading_order": 6,
                "type": "footnote",
                "note_label": "2",
                "plain_text": "2 Revised in 1895.",
                "tagged_text": "<sup>2</sup> Revised in 1895.",
                "style_spans": [],
                "bbox": [50, 840, 900, 875],
            },
            # Page 6: repeated continuation table header + reprinted duplicate footnote 1 + 1-cell numeric total
            {
                "block_id": "p6b1",
                "page_number": 6,
                "reading_order": 1,
                "type": "table_row",
                "table_role": "header",
                "plain_text": "District. | Assessment1.",
                "tagged_text": "District. | Assessment<sup>1</sup>.",
                "cells": [
                    {"text": "District.", "plain_text": "District.", "colspan": 1, "rowspan": 1},
                    {"text": "Assessment<sup>1</sup>.", "plain_text": "Assessment1.", "colspan": 1, "rowspan": 1},
                ],
                "style_spans": [],
                "bbox": [90, 100, 900, 140],
            },
            {
                "block_id": "p6b2",
                "page_number": 6,
                "reading_order": 2,
                "type": "table_row",
                "table_role": "data",
                "plain_text": "Ambala | 500",
                "tagged_text": "Ambala | 500",
                "cells": [
                    {"text": "Ambala", "plain_text": "Ambala", "colspan": 1, "rowspan": 1},
                    {"text": "500", "plain_text": "500", "colspan": 1, "rowspan": 1},
                ],
                "style_spans": [],
                "bbox": [90, 145, 900, 185],
            },
            {
                "block_id": "p6b3",
                "page_number": 6,
                "reading_order": 3,
                "type": "table_row",
                "table_role": "total",
                "plain_text": "2,000",
                "tagged_text": "2,000",
                "cells": [{"text": "2,000", "plain_text": "2,000", "colspan": 1, "rowspan": 1}],
                "style_spans": [],
                "bbox": [450, 190, 900, 230],
            },
            {
                "block_id": "p6b4",
                "page_number": 6,
                "reading_order": 4,
                "type": "footnote",
                "note_label": "1",
                "plain_text": "1 Approximate correspondence only.",
                "tagged_text": "<sup>1</sup> Approximate correspondence only.",
                "style_spans": [],
                "bbox": [50, 820, 900, 860],
            },
            # Page 7: seal illustration with inline <sup>1</sup> callout
            {
                "block_id": "p7b1",
                "page_number": 7,
                "reading_order": 1,
                "type": "illustration",
                "plain_text": "Round seal containing text: locus sigillo.1",
                "tagged_text": "Round seal containing text: locus sigillo.<sup>1</sup>",
                "style_spans": [],
                "bbox": [200, 200, 600, 500],
            },
            {
                "block_id": "p7b2",
                "page_number": 7,
                "reading_order": 2,
                "type": "footnote",
                "note_label": "1",
                "plain_text": "1 A mistake for sigilli.",
                "tagged_text": "<sup>1</sup> A mistake for sigilli.",
                "style_spans": [],
                "bbox": [50, 820, 900, 860],
            },
        ],
    }
    cont_decisions = {
        "0003_0004": {
            "footnote_continuations": [],
            # Deliberately off-by-one stale note_link (marker '2' -> p4b6 instead of p4b7) to test label guard!
            "note_links": [{"source_block_id": "p4b5", "marker": "2", "footnote_block_id": "p4b6"}],
        },
        "0005_0006": {
            "table_continuation": {"continues_table": True, "drop_repeated_header_ids": ["p6b1"]},
        },
    }
    atomic_write_json(run_dir / "ir" / "blocks.json", env)
    atomic_write_json(run_dir / "ir" / "continuation_decisions.json", cont_decisions)
    doc = fitz.open()
    for _ in range(7):
        doc.new_page(width=400, height=600)
    pdf_path = tmp_path / "d48.pdf"
    doc.save(str(pdf_path))
    doc.close()
    cfg.source_pdf = str(pdf_path)
    cfg.save(paths=repo)

    manifest = compile_all_formats("d48-check", "run-d48", paths=repo)
    assert manifest["post_compile_validation"]["ok"] is True, manifest["post_compile_validation"]["errors"]
    ed_dir = repo.edition_dir(cfg.collection, cfg.book_id)
    ast_doc = json.loads((ed_dir / "book_ast.json").read_text(encoding="utf-8"))
    sec = ast_doc["sections"][0]
    paras = [n["tagged_text"] for n in sec["nodes"] if n["kind"] == "paragraph"]
    # 1. Cross-plate bridge joined p.1 "Although" -> p.4 "this disquieting...", never hijacked by "(See page xi)" / "Warner sc."
    assert any("Although [[FOLIO:4:4]] this disquieting communication arrived" in p for p in paras)
    assert not any(p.startswith("(See page xi)") or "Warner sc." in p for p in paras)
    # 2. Same-page margin seam guards kept `:—` and `.)` separate from following uppercase paragraphs
    assert any(p.startswith("In 1882 the treaty was ratified (Manual, II, 122.)") for p in paras)
    assert any(p.startswith("Subsequently the garrison withdrew.") for p in paras)
    # 3. Zero unlinked footnotes (p4b6 inferred as '1', p4b7 linked despite stale cont_map, p5 compound 1,2 linked, p6 duplicate suppressed, p7 seal linked!)
    assert [fn for fn in sec["footnotes"] if fn["is_unlinked"]] == []
    # 4. Table has clamped thead rowspan=2 (not 3), 2-cell padded numeric total ['','2,000'], and 'Civil suits.' margin note
    tbl = next(n for n in sec["nodes"] if n["kind"] == "table")
    assert tbl["header_rows"][0]["cells"][0]["rowspan"] == 2
    assert [c["plain_text"] for c in tbl["body_rows"][-1]["cells"]] == ["", "2,000"]
    assert [m["plain_text"] for m in tbl["margin_notes"]] == ["Civil suits."]


def test_chapter_map_anchor_on_discarded_furniture_snaps_to_nearest_kept_block() -> None:
    # Opus audit, speeches-writings-sarojini-naidu p. 67: a section's end_block_id named a page ornament the
    # compiler discards, so the section ran to the end of the page and the next section's poem was printed twice.
    from akshara.compiler.chapter_map import resolve_manual_sections

    clean = [
        {"block_id": "p0066-b0004", "page_number": 66},
        {"block_id": "p0067-b0003", "page_number": 67},  # last line of chapter 9
        # p0067-b0004 (ornament) was discarded
        {"block_id": "p0067-b0005", "page_number": 67},  # "IN MEMORIAM: GOKHALE" (chapter 10)
        {"block_id": "p0067-b0006", "page_number": 67},
    ]
    sections = [
        {
            "title": "Reminiscences",
            "start_page": 66,
            "end_page": 67,
            "start_block_id": "p0066-b0004",
            "end_block_id": "p0067-b0004",
        },
        {
            "title": "In Memoriam",
            "start_page": 67,
            "end_page": 67,
            "start_block_id": "p0067-b0004",
            "end_block_id": "p0067-b0006",
        },
    ]
    first, second = resolve_manual_sections(sections, clean)
    assert (first["start_block_idx"], first["end_block_idx"]) == (0, 2)
    assert (second["start_block_idx"], second["end_block_idx"]) == (2, 4)


def test_geometric_plate_caption_pairing_imprint_credits_and_crop_orientation(tmp_path: Path) -> None:
    from akshara.compiler.book_ast import build_book_ast
    from akshara.compiler.plate_figures import plan_plate_leaf_captions, select_orientation_caption
    from akshara.compiler.prose_seams import is_plate_only_leaf

    # 1. Mixed above-number + below-title multi-figure plate (PLATE XIII): Fig 35 must NOT be stolen onto Fig 34.
    plate_xiii = [
        {"block_id": "b1", "type": "caption", "bbox": [107, 89, 177, 102], "plain_text": "Vol. II. p. 8."},
        {"block_id": "b2", "type": "caption", "bbox": [812, 83, 910, 96], "plain_text": "PLATE XIII."},
        {"block_id": "b3", "type": "caption", "bbox": [506, 121, 556, 138], "plain_text": "Fig 34."},
        {"block_id": "b4", "type": "illustration", "bbox": [210, 140, 824, 424], "plain_text": "Madras Ox."},
        {"block_id": "b5", "type": "caption", "bbox": [432, 446, 616, 464], "plain_text": "MADRAS OX."},
        {"block_id": "b6", "type": "caption", "bbox": [447, 568, 500, 585], "plain_text": "Fig 35."},
        {"block_id": "b7", "type": "illustration", "bbox": [205, 535, 818, 901], "plain_text": "Madhu-giri Ox."},
        {"block_id": "b8", "type": "caption", "bbox": [390, 926, 635, 945], "plain_text": "MADHU-GIRI OX."},
        {"block_id": "b9", "type": "imprint", "bbox": [820, 948, 876, 958], "plain_text": "Warner sc"},
    ]
    assert is_plate_only_leaf(plate_xiii) is True
    paired_xiii = plan_plate_leaf_captions(plate_xiii, page_orientation="upright")
    assert [c["plain_text"] for c in paired_xiii["b4"]] == ["Fig 34.", "MADRAS OX."]
    assert [c["plain_text"] for c in paired_xiii["b7"]] == ["Fig 35.", "MADHU-GIRI OX."]

    # 2. Unanimous below-caption plate where gap to lower image is smaller than gap to upper owner (`palas` p.111).
    below_plate = [
        {"block_id": "f1", "type": "illustration", "bbox": [67, 57, 893, 232], "plain_text": "Amarakoṣa"},
        {"block_id": "c1", "type": "caption", "bbox": [128, 260, 836, 288], "plain_text": "Colophon of Amarakoṣa."},
        {"block_id": "f2", "type": "illustration", "bbox": [28, 297, 933, 477], "plain_text": "Prajñāpāramitā"},
        {"block_id": "c2", "type": "caption", "bbox": [78, 474, 885, 506], "plain_text": "Colophon of Prajñāpāramitā."},
    ]
    paired_below = plan_plate_leaf_captions(below_plate, page_orientation="upright")
    assert [c["block_id"] for c in paired_below["f1"]] == ["c1"]
    assert [c["block_id"] for c in paired_below["f2"]] == ["c2"]

    # 3. Sideways raw-PDF overridden figures paired to horizontal rotated-frame captions (`palas` p.103).
    sideways_strips = [
        {"block_id": "c1", "type": "caption", "bbox": [321, 760, 679, 778], "plain_text": "Ramgaya year 8."},
        {
            "block_id": "f1",
            "type": "illustration",
            "bbox": [75, 263, 221, 763],
            "plain_text": "Strip 1",
            "figure_orientation": "rotated_ccw_90",
            "figure_bbox_is_override": True,
        },
        {"block_id": "c2", "type": "caption", "bbox": [305, 574, 694, 592], "plain_text": "British Museum year 9."},
        {
            "block_id": "f2",
            "type": "illustration",
            "bbox": [266, 284, 405, 713],
            "plain_text": "Strip 2",
            "figure_orientation": "rotated_ccw_90",
            "figure_bbox_is_override": True,
        },
    ]
    paired_sw = plan_plate_leaf_captions(sideways_strips, page_orientation="upside_down")
    assert [c["block_id"] for c in paired_sw["f1"]] == ["c1"]
    assert [c["block_id"] for c in paired_sw["f2"]] == ["c2"]

    # 4. Vertical side-caption takes priority over horizontal corner locator (`Vol. III. p. 344.`), emitting `crop_orientation`.
    fish_fig = {"block_id": "p377-b3", "type": "illustration", "bbox": [121, 121, 855, 895], "plain_text": "Fish"}
    fish_caps = [
        {"block_id": "p377-b1", "type": "caption", "bbox": [58, 43, 158, 59], "plain_text": "Vol. III. p. 344."},
        {"block_id": "p377-b2", "type": "caption", "bbox": [777, 48, 882, 60], "plain_text": "PLATE XXX."},
        {"block_id": "p377-b4", "type": "caption", "bbox": [83, 363, 102, 619], "plain_text": "CYPRINUS CURMUCA B."},
    ]
    chosen_orient_cap = select_orientation_caption(fish_fig, fish_caps)
    assert chosen_orient_cap is not None and chosen_orient_cap["block_id"] == "p377-b4"

    # 5. Plate leaf with credits + imprint is plate-only, while facing prose & publisher-monogram half-titles are NOT.
    frontispiece = [
        {"block_id": "b1", "type": "illustration", "bbox": [121, 188, 796, 811], "plain_text": "Vasco de Gama"},
        {"block_id": "b2", "type": "caption", "bbox": [798, 738, 811, 821], "plain_text": "Painted by Coke Smythe."},
        {"block_id": "b3", "type": "body", "bbox": [798, 190, 811, 274], "plain_text": "Engraved by H. Bourne."},
        {"block_id": "b4", "type": "imprint", "bbox": [923, 398, 935, 603], "plain_text": "BLACKIE & SON, LONDON."},
    ]
    assert is_plate_only_leaf(frontispiece) is True
    facing_prose = [
        {"block_id": "b1", "type": "heading", "bbox": [375, 111, 577, 128], "plain_text": "PLATE XXV."},
        {
            "block_id": "b2",
            "type": "body",
            "bbox": [194, 256, 802, 581],
            "plain_text": "This is a fine picture of the learned Brahman.",
        },
    ]
    assert is_plate_only_leaf(facing_prose) is False
    publisher_half_title = [
        {
            "block_id": "b1",
            "type": "illustration",
            "bbox": [376, 326, 655, 375],
            "plain_text": "Publisher's monogram device of Macmillan and Company.",
        },
        {"block_id": "b2", "type": "imprint", "bbox": [270, 401, 760, 554], "plain_text": "MACMILLAN AND CO., LONDON"},
    ]
    assert is_plate_only_leaf(publisher_half_title) is False

    # 6. End-to-end BookAST emits `crop_orientation` even without a PDF path.
    repo = setup_mini_repo(tmp_path / "repo")
    cfg = BookConfig(
        book_id="plate-orient-test", title="Plate Test", authors=["Tester"], collection="indian-economic-history"
    )
    cfg.save(paths=repo)
    env = {
        "schema_version": "block-ir-v1",
        "book_id": "plate-orient-test",
        "run_id": "run-po",
        "pages": [
            {"page_number": 1, "status": "extracted", "printed_folio": "PLATE XXX.", "page_orientation": "upright"}
        ],
        "blocks": [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "caption",
                "bbox": [58, 43, 158, 59],
                "tagged_text": "Vol. III. p. 344.",
                "plain_text": "Vol. III. p. 344.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0002",
                "page_number": 1,
                "reading_order": 2,
                "type": "illustration",
                "bbox": [121, 121, 855, 895],
                "tagged_text": "Engraving of Cyprinus curmuca.",
                "plain_text": "Engraving of Cyprinus curmuca.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0003",
                "page_number": 1,
                "reading_order": 3,
                "type": "caption",
                "bbox": [83, 363, 102, 619],
                "tagged_text": "CYPRINUS CURMUCA B.",
                "plain_text": "CYPRINUS CURMUCA B.",
                "style_spans": [],
            },
        ],
    }
    ast_doc = build_book_ast(cfg, env, paths=repo)
    assert len(ast_doc["figures_index"]) == 1
    assert ast_doc["figures_index"][0]["crop_orientation"] == "rotated_cw_90"
    assert ast_doc["figures_index"][0]["bbox"] == [121, 121, 855, 895]


def test_compound_star_dagger_table_callout_links_both_footnotes_while_double_star_stays_whole(tmp_path: Path) -> None:
    from akshara.compiler.book_ast import build_book_ast

    repo = setup_mini_repo(tmp_path)
    cfg = BookConfig(book_id="compound-callout-book", title="Compound Callout", authors=["Tester"])
    cfg.save(paths=repo)
    env = {
        "book_id": cfg.book_id,
        "pages": [{"page_number": 1, "status": "extracted", "printed_folio": "557", "page_orientation": "upright"}],
        "blocks": [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "heading",
                "bbox": [100, 50, 900, 90],
                "tagged_text": "APPENDIX",
                "plain_text": "APPENDIX",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0002",
                "page_number": 1,
                "reading_order": 2,
                "type": "table_row",
                "table_role": "header",
                "bbox": [100, 120, 900, 160],
                "cells": [
                    {"text": "Province", "plain_text": "Province", "colspan": 1, "rowspan": 1},
                    {"text": "Area", "plain_text": "Area", "colspan": 1, "rowspan": 1},
                ],
                "tagged_text": "Province | Area",
                "plain_text": "Province | Area",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0003",
                "page_number": 1,
                "reading_order": 3,
                "type": "table_row",
                "table_role": "data",
                "bbox": [100, 170, 900, 210],
                "cells": [
                    {"text": "Ajmer-Merwara<sup>**</sup>", "plain_text": "Ajmer-Merwara**", "colspan": 1, "rowspan": 1},
                    {"text": "460,552<sup>*†</sup>", "plain_text": "460,552*†", "colspan": 1, "rowspan": 1},
                ],
                "tagged_text": "Ajmer-Merwara<sup>**</sup> | 460,552<sup>*†</sup>",
                "plain_text": "Ajmer-Merwara** | 460,552*†",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0004",
                "page_number": 1,
                "reading_order": 4,
                "type": "footnote",
                "note_label": "*",
                "bbox": [100, 760, 900, 800],
                "tagged_text": "<sup>*</sup> Includes territory in Baluchistan.",
                "plain_text": "* Includes territory in Baluchistan.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0005",
                "page_number": 1,
                "reading_order": 5,
                "type": "footnote",
                "note_label": "†",
                "bbox": [100, 810, 900, 850],
                "tagged_text": "<sup>†</sup> Includes Manipur.",
                "plain_text": "† Includes Manipur.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0006",
                "page_number": 1,
                "reading_order": 6,
                "type": "footnote",
                "note_label": "**",
                "bbox": [100, 860, 900, 900],
                "tagged_text": "<sup>**</sup> Administered directly.",
                "plain_text": "** Administered directly.",
                "style_spans": [],
            },
        ],
    }
    ast_doc = build_book_ast(cfg, env, paths=repo)
    sec = ast_doc["sections"][0]
    tbl = next(n for n in sec["nodes"] if n["kind"] == "table")
    cells = tbl["body_rows"][0]["cells"]
    assert cells[0]["tagged_text"].count("[[NOTE:") == 1
    assert cells[1]["tagged_text"].count("[[NOTE:") == 2
    assert all(not fn.get("is_unlinked") for fn in sec["footnotes"])

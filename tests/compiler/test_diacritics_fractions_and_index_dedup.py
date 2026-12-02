"""Compiler tests for vulgar fraction spacing, CSX mojibake veto, and index dedup."""

from __future__ import annotations

from pathlib import Path

from akshara.compiler.book_ast import build_book_ast
from akshara.core.config import BookConfig
from akshara.validation.scripts_and_orthography import validate_scripts_and_orthography
from tests.conftest import setup_mini_repo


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

    repo = setup_mini_repo(tmp_path)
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

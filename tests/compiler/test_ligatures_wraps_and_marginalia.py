"""Regression tests for Akshara archival compiler, typography, marginalia, and TEI P5 XML upgrades."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from akshara.compiler.book_ast import build_book_ast
from akshara.compiler.margin_notes import map_margin_notes
from akshara.compiler.render_epub import render_epub3
from akshara.compiler.reading_edition import build_reading_edition
from akshara.compiler.render_onepage import render_onepage_html
from akshara.compiler.render_print_and_data import render_scholarly_markdown
from akshara.compiler.render_tei import render_tei_xml
from akshara.compiler.render_web import render_web_edition
from akshara.core.config import BookConfig
from akshara.core.hashes import nfc_text
from akshara.core.paths import RepoPaths
from akshara.extraction.line_wraps import resolve_book_line_wraps
from akshara.extraction.normalize import is_bottom_volume_signature
from akshara.validation.compiled_edition import validate_compiled_edition


def test_typographic_vs_lexical_ligatures() -> None:
    # Presentation ligatures U+FB00..U+FB06 decompose cleanly; lexical æ, œ, ſ remain 100% diplomatic
    raw = "o\ufb00icial \ufb01nance \ufb02ora \ufb03ce ba\ufb04e \ufb05ate \ufb06ate · Poppæa œconomy long-ſ"
    norm = nfc_text(raw)
    assert norm == "official finance flora ffice baffle ſtate state · Poppæa œconomy long-ſ"
    assert "æ" in norm and "œ" in norm and "ſ" in norm
    # VLM JSON-tokenizer UTF-8 percent escapes decode cleanly while URLs and ASCII % stay untouched
    escaped = "Alal%C3%A6i Islands.%E2%80%9450%20 duty at 15% (https://archive.org/details/foo%C3%A6bar)"
    assert nfc_text(escaped) == "Alalæi Islands.—50%20 duty at 15% (https://archive.org/details/foo%C3%A6bar)"


def test_capitalized_line_wraps_vs_compounds_and_clitics() -> None:
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "bbox": [100, 100, 900, 300],
            "tagged_text": (
                "Governor Hast-\nings met on Wed-\nnesday during the Four-\nteenth session at Eudae-\nmon "
                "near Indrā-\nyudhā, inspecting Sail-\ncloth, Self-\ngoverned states, twenty-\nnine ships, "
                "Mirat-\ni Ahmadi, Dastur-\nul Amal, and Nandi-\ndurga."
            ),
            "plain_text": (
                "Governor Hast-\nings met on Wed-\nnesday during the Four-\nteenth session at Eudae-\nmon "
                "near Indrā-\nyudhā, inspecting Sail-\ncloth, Self-\ngoverned states, twenty-\nnine ships, "
                "Mirat-\ni Ahmadi, Dastur-\nul Amal, and Nandi-\ndurga."
            ),
            "style_spans": [],
        }
    ]
    resolved, _ = resolve_book_line_wraps(blocks)
    txt = resolved[0]["plain_text"]
    # Soft line-wraps on capitalized proper nouns & ordinals join cleanly
    assert "Hastings" in txt
    assert "Wednesday" in txt
    assert "Fourteenth" in txt
    assert "Eudaemon" in txt
    assert "Indrāyudhā" in txt
    # True English, cardinal, Arabic/Persian clitic, and Indic samāsa compounds retain their hyphens
    assert "Sail-cloth" in txt
    assert "Self-governed" in txt
    assert "twenty-nine" in txt
    assert "Mirat-i" in txt
    assert "Dastur-ul" in txt
    assert "Nandi-durga" in txt


def test_line_end_hyphen_inside_a_closing_style_tag_is_judged_like_any_wrap() -> None:
    # Readers close the italic after the hyphen; the wrap used to go unjudged and ship as `*tem-* *ple*`.
    text = "the <i>bhet banjara-</i>\n<i>ha</i> custom and <i>Nandi-</i>\n<i>durga</i> fort, a <i>tem-</i>\n<i>ple</i>."
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "bbox": [100, 100, 900, 300],
            "tagged_text": text,
            "plain_text": text,
            "style_spans": [],
        }
    ]
    resolved, report = resolve_book_line_wraps(blocks)
    tagged = resolved[0]["tagged_text"]
    assert "<i>temple</i>" in tagged
    assert "<i>Nandi</i>-<i>durga</i>" in tagged
    assert "-</i> <i>" not in tagged and "\n" not in tagged
    assert {s["left"] for s in report["sites"]} >= {"tem", "Nandi", "banjara"}


def test_prior_wrap_sites_repaired_without_self_attestation() -> None:
    # Simulate compile-time re-evaluation where an older run saved `Na-poleon` inline in `blocks.json`
    # alongside its physical wrap record in `ir/line_wraps.json`
    blocks = [
        {
            "block_id": "p0027-b0002",
            "page_number": 27,
            "reading_order": 2,
            "type": "body",
            "bbox": [100, 200, 900, 400],
            "tagged_text": "During the expedition of Na-poleon and Hud-sonus to Egypt.",
            "plain_text": "During the expedition of Na-poleon and Hud-sonus to Egypt.",
            "style_spans": [],
        }
    ]
    prior_sites = [
        {"page_number": 27, "left": "Na", "right": "poleon"},
        {"page_number": 27, "left": "Hud", "right": "sonus"},
    ]
    resolved, _ = resolve_book_line_wraps(blocks, prior_wrap_sites=prior_sites)
    assert resolved[0]["plain_text"] == "During the expedition of Napoleon and Hudsonus to Egypt."


def test_margin_note_vertical_containment_and_locus_role() -> None:
    # Long paragraph spanning y=120..620, followed by short paragraph y=640..760.
    # A mid-paragraph locus note at y=500..535 (`f. 42b`) is closer to 640 than 120 by top-edge distance,
    # but physically sits inside paragraph 1 (`120 <= 517.5 <= 620`)!
    sec_blocks = [
        {
            "block_id": "p0010-b0001",
            "page_number": 10,
            "type": "body",
            "bbox": [140, 120, 820, 620],
            "tagged_text": "Long primary paragraph in Alberuni.",
            "plain_text": "Long primary paragraph in Alberuni.",
        },
        {
            "block_id": "p0010-b0002",
            "page_number": 10,
            "type": "margin_note",
            "bbox": [835, 500, 940, 535],
            "tagged_text": "f. 42b",
            "plain_text": "f. 42b",
        },
        {
            "block_id": "p0010-b0003",
            "page_number": 10,
            "type": "margin_note",
            "bbox": [835, 150, 940, 220],
            "tagged_text": "Account of the solar year.",
            "plain_text": "Account of the solar year.",
        },
        {
            "block_id": "p0010-b0004",
            "page_number": 10,
            "type": "body",
            "bbox": [140, 640, 820, 760],
            "tagged_text": "Subsequent paragraph below.",
            "plain_text": "Subsequent paragraph below.",
        },
    ]
    mapped = map_margin_notes(sec_blocks, {})
    assert "p0010-b0001" in mapped
    assert "p0010-b0004" not in mapped
    notes = mapped["p0010-b0001"]
    # Sorted top-to-bottom (`y=150` gloss first, then `y=500` locus)
    assert [n["block_id"] for n in notes] == ["p0010-b0003", "p0010-b0002"]
    assert notes[0]["role"] == "gloss"
    assert notes[1]["role"] == "locus"
    assert 0.7 <= notes[1]["y_rel"] <= 0.85


def test_bottom_volume_signature_detection() -> None:
    assert is_bottom_volume_signature("VOL. I.", [150, 910, 310, 938]) is True
    assert is_bottom_volume_signature("VOL. II. 2 B", [150, 895, 620, 930]) is True
    # Top or mid-page heading `VOL. I.` is NOT a bottom gathering mark
    assert is_bottom_volume_signature("VOL. I.", [300, 180, 700, 220]) is False


def test_semantic_nodes_markdown_verse_and_tei_validation(tmp_path: Path) -> None:
    # Build minimal temp repo & compile semantic nodes across Web, EPUB, Print, Markdown, and TEI P5 XML
    (tmp_path / "collections").mkdir()
    (tmp_path / "books" / "demo-book").mkdir(parents=True)
    (tmp_path / "schemas").mkdir()
    real_repo = RepoPaths.from_root()
    for schema_file in real_repo.schemas_dir.glob("*.json"):
        (tmp_path / "schemas" / schema_file.name).write_text(schema_file.read_text(encoding="utf-8"), encoding="utf-8")

    (tmp_path / "collections" / "demo-col.toml").write_text(
        'slug = "demo-col"\ntitle = "Demo Collection"\nsubtitle = "Test"\n[publishing]\ncover_palette = "burgundy_ledger"\n',
        encoding="utf-8",
    )
    (tmp_path / "books" / "demo-book" / "book.toml").write_text(
        'book_id = "demo-book"\ncollection = "demo-col"\ntitle = "Demo Book"\nauthors = ["Test Author"]\n'
        'publication_year = 1888\nlanguage = "en"\ndeclared_scripts = ["Latin"]\n',
        encoding="utf-8",
    )
    repo = RepoPaths.from_root(tmp_path)
    book = BookConfig.load("demo-book", paths=repo)

    envelope = {
        "version": "block-ir-v2",
        "book_id": "demo-book",
        "run_id": "test-run",
        "page_count": 2,
        "pages": [
            {
                "page_number": 1,
                "status": "extracted",
                "printed_folio": "1",
                "page_orientation": "upright",
                "warning_codes": [],
                "source_page_sha256": "a" * 64,
                "provenance": {},
            },
            {
                "page_number": 2,
                "status": "extracted",
                "printed_folio": "2",
                "page_orientation": "upright",
                "warning_codes": [],
                "source_page_sha256": "b" * 64,
                "provenance": {},
            },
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
                "type": "epigraph",
                "bbox": [150, 180, 850, 240],
                "tagged_text": "<i> Satyameva Jayate </i>\n— Mundaka Upanishad",
                "plain_text": "Satyameva Jayate\n— Mundaka Upanishad",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0003",
                "page_number": 1,
                "reading_order": 3,
                "type": "list_item",
                "bbox": [120, 260, 880, 310],
                "tagged_text": "First archival provision<sup>1</sup>.",
                "plain_text": "First archival provision1.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0004",
                "page_number": 1,
                "reading_order": 4,
                "type": "list_item",
                "bbox": [120, 320, 880, 370],
                "tagged_text": "Second archival provision.",
                "plain_text": "Second archival provision.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0005",
                "page_number": 1,
                "reading_order": 5,
                "type": "verse",
                "bbox": [180, 390, 800, 470],
                "tagged_text": "Awake, arise, or be for ever fall'n!\nThey heard, and were abasht.",
                "plain_text": "Awake, arise, or be for ever fall'n!\nThey heard, and were abasht.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0006",
                "page_number": 1,
                "reading_order": 6,
                "type": "footnote",
                "note_label": "1",
                "bbox": [100, 820, 900, 880],
                "tagged_text": "<sup>1</sup> See <i>Ain-i-Akbari</i>, vol. i.",
                "plain_text": "1 See Ain-i-Akbari, vol. i.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0007",
                "page_number": 1,
                "reading_order": 7,
                "type": "body",
                "bbox": [140, 910, 280, 945],
                "tagged_text": "VOL. I.",
                "plain_text": "VOL. I.",
                "style_spans": [],
            },
            {
                "block_id": "p0002-b0001",
                "page_number": 2,
                "reading_order": 1,
                "type": "heading",
                "heading_level": 1,
                "bbox": [100, 100, 900, 160],
                "tagged_text": "INDEX.",
                "plain_text": "INDEX.",
                "style_spans": [],
            },
            {
                "block_id": "p0002-b0002",
                "page_number": 2,
                "reading_order": 2,
                "type": "index_entry",
                "bbox": [100, 190, 800, 230],
                "tagged_text": "Akbar, revenue settlement of, 1.",
                "plain_text": "Akbar, revenue settlement of, 1.",
                "style_spans": [],
            },
        ],
    }

    ast_doc = build_book_ast(book, envelope, paths=repo)
    kinds_ch1 = [n["kind"] for n in ast_doc["sections"][0]["nodes"]]
    assert "epigraph" in kinds_ch1
    assert kinds_ch1.count("list_item") == 2
    assert "verse" in kinds_ch1
    # Bottom `VOL. I.` gathering signature suppressed cleanly
    assert not any("VOL. I." in str(n.get("tagged_text") or "") for n in ast_doc["sections"][0]["nodes"])
    kinds_idx = [n["kind"] for n in ast_doc["sections"][1]["nodes"]]
    assert "index_entry" in kinds_idx

    ed_root = tmp_path / "out_edition"
    ed_root.mkdir(parents=True, exist_ok=True)
    (ed_root / "EDITORIAL_NOTE.md").write_text("# Editorial Note\n", encoding="utf-8")
    from akshara.core.atomic import atomic_write_json

    atomic_write_json(ed_root / "book_ast.json", ast_doc)
    md_path = render_scholarly_markdown(ast_doc, ed_root / "markdown" / "demo-book.md")
    tei_path = render_tei_xml(ast_doc, ed_root / "tei" / "demo-book.tei.xml")
    reading = build_reading_edition(ast_doc)
    render_onepage_html(reading, ed_root / "html" / "demo-book.html")
    render_epub3(reading, ed_root / "epub" / "demo-book.epub", paths=repo)
    render_web_edition(ast_doc, ed_root / "web", has_pdf=False, has_datasets=False, has_tei=True)

    # Verify Markdown never indents verse by 4 spaces (CommonMark code block bug)
    md_txt = md_path.read_text(encoding="utf-8")
    assert "\n    Awake" not in md_txt
    assert "> Awake, arise, or be for ever fall'n!  \n> They heard, and were abasht." in md_txt
    assert "- First archival provision[^sec-01-fn-001]." in md_txt

    # Verify TEI P5 XML structure
    tei_tree = ET.fromstring(tei_path.read_text(encoding="utf-8"))
    ns = {"tei": "http://www.tei-c.org/ns/1.0"}
    assert tei_tree.find(".//tei:epigraph", ns) is not None
    assert len(tei_tree.findall(".//tei:list/tei:item", ns)) >= 3
    assert tei_tree.find(".//tei:lg/tei:l", ns) is not None
    assert tei_tree.find(".//tei:note[@place='foot']", ns) is not None

    # Verify Web index_entry folio hyperlink & validate_compiled_edition passes 100%
    idx_html = (
        (ed_root / "web" / "chapters" / ast_doc["sections"][1]["slug"]).with_suffix(".html").read_text(encoding="utf-8")
    )
    assert 'class="index-folio-link"' in idx_html
    assert '#page-1"' in idx_html

    val = validate_compiled_edition(ed_root, require_shelf_and_proofing=False)
    assert val["ok"] is True, val["errors"]


def test_rowspan_shadow_pruning_and_intensive_summary_rows() -> None:
    """Verify redundant empty shadow cells under rowspan=2 headers are pruned and intensive rate/percentage
    summary rows (`All four districts | 96`) pass convex-hull validation while misread share-of-100% sums fail.
    """
    from akshara.validation.tables import totals_cells_materially_disagree, validate_tables

    # 1. Leader-dot-only difference in blind_totals_strip does not trigger disagreement
    assert not totals_cells_materially_disagree(["All four districts", "96"], ["All four districts . . .", "96"])
    assert totals_cells_materially_disagree(["All four districts", "96"], ["All four districts . . .", "98"])

    # 2. Rowspan=2 header with redundant empty trailing placeholder cell in child header row -> 0 ragged warnings
    rowspan_blocks = [
        {
            "block_id": "p0082-b0006",
            "page_number": 82,
            "reading_order": 1,
            "type": "table_row",
            "table_role": "header",
            "tagged_text": "",
            "plain_text": "",
            "cells": [
                {"text": "", "plain_text": "", "colspan": 1, "rowspan": 1},
                {"text": "Monthly Salary.", "plain_text": "Monthly Salary.", "colspan": 3, "rowspan": 1},
                {"text": "Cost of Force.", "plain_text": "Cost of Force.", "colspan": 1, "rowspan": 2},
            ],
        },
        {
            "block_id": "p0082-b0007",
            "page_number": 82,
            "reading_order": 2,
            "type": "table_row",
            "table_role": "header",
            "tagged_text": "",
            "plain_text": "",
            "cells": [
                {"text": "Rank.", "plain_text": "Rank.", "colspan": 1, "rowspan": 1},
                {"text": "First Class.", "plain_text": "First Class.", "colspan": 1, "rowspan": 1},
                {"text": "Second Class.", "plain_text": "Second Class.", "colspan": 1, "rowspan": 1},
                {"text": "Third Class.", "plain_text": "Third Class.", "colspan": 1, "rowspan": 1},
                {"text": "", "plain_text": "", "colspan": 1, "rowspan": 1},
            ],
        },
        {
            "block_id": "p0082-b0008",
            "page_number": 82,
            "reading_order": 3,
            "type": "table_row",
            "table_role": "data",
            "tagged_text": "",
            "plain_text": "",
            "cells": [
                {"text": "5000", "plain_text": "5000", "colspan": 1, "rowspan": 1},
                {"text": "30,000", "plain_text": "30,000", "colspan": 1, "rowspan": 1},
                {"text": "29,000", "plain_text": "29,000", "colspan": 1, "rowspan": 1},
                {"text": "28,000", "plain_text": "28,000", "colspan": 1, "rowspan": 1},
                {"text": "10,600", "plain_text": "10,600", "colspan": 1, "rowspan": 1},
            ],
        },
        {
            "block_id": "p0082-b0009",
            "page_number": 82,
            "reading_order": 4,
            "type": "table_row",
            "table_role": "data",
            "tagged_text": "",
            "plain_text": "",
            "cells": [
                {"text": "3000", "plain_text": "3000", "colspan": 1, "rowspan": 1},
                {"text": "17,000", "plain_text": "17,000", "colspan": 1, "rowspan": 1},
                {"text": "16,800", "plain_text": "16,800", "colspan": 1, "rowspan": 1},
                {"text": "16,700", "plain_text": "16,700", "colspan": 1, "rowspan": 1},
                {"text": "6,700", "plain_text": "6,700", "colspan": 1, "rowspan": 1},
            ],
        },
    ]
    assert validate_tables(rowspan_blocks) == []

    # 3. Intensive percentage column with weighted mean summary (`All four districts | 96`) -> 0 mismatches
    pct_blocks = [
        {
            "block_id": "p0149-b0004",
            "page_number": 149,
            "reading_order": 1,
            "type": "table_row",
            "table_role": "header",
            "tagged_text": "",
            "plain_text": "",
            "cells": [
                {"text": "District.", "plain_text": "District.", "colspan": 1, "rowspan": 1},
                {
                    "text": "Excess percentage of Akbar's Revenue.",
                    "plain_text": "Excess percentage of Akbar's Revenue.",
                    "colspan": 1,
                    "rowspan": 1,
                },
            ],
        },
        *[
            {
                "block_id": f"p0149-b000{5 + i}",
                "page_number": 149,
                "reading_order": 2 + i,
                "type": "table_row",
                "table_role": "data",
                "tagged_text": "",
                "plain_text": "",
                "cells": [
                    {"text": d, "plain_text": d, "colspan": 1, "rowspan": 1},
                    {"text": str(v), "plain_text": str(v), "colspan": 1, "rowspan": 1},
                ],
            }
            for i, (d, v) in enumerate(
                [("Saharanpur", 112), ("Muzaffarnagar", 99), ("Meerut", 88), ("Bulandshahr", 86)]
            )
        ],
        {
            "block_id": "p0149-b0009",
            "page_number": 149,
            "reading_order": 6,
            "type": "table_row",
            "table_role": "total",
            "tagged_text": "",
            "plain_text": "",
            "cells": [
                {"text": "All four districts", "plain_text": "All four districts", "colspan": 1, "rowspan": 1},
                {"text": "96", "plain_text": "96", "colspan": 1, "rowspan": 1},
            ],
        },
    ]
    blind_findings = [
        {
            "page_number": 149,
            "block_id": "p0149-b0009",
            "full_page_total_cells": ["All four districts", "96"],
            "blind_strip_total_cells": ["All four districts . . .", "96"],
        }
    ]
    assert validate_tables(pct_blocks, blind_totals_findings=blind_findings) == []

    # 4. Misread share-of-100% column (`72 + 22 + 8 = 102 != 100`, stated=100 > max=72) MUST still flag!
    bad_share_blocks = [
        {
            "block_id": "p0010-b0001",
            "page_number": 10,
            "reading_order": 1,
            "type": "table_row",
            "table_role": "header",
            "tagged_text": "",
            "plain_text": "",
            "cells": [
                {"text": "Group", "plain_text": "Group", "colspan": 1, "rowspan": 1},
                {"text": "Percentage", "plain_text": "Percentage", "colspan": 1, "rowspan": 1},
            ],
        },
        *[
            {
                "block_id": f"p0010-b000{2 + i}",
                "page_number": 10,
                "reading_order": 2 + i,
                "type": "table_row",
                "table_role": "data",
                "tagged_text": "",
                "plain_text": "",
                "cells": [
                    {"text": g, "plain_text": g, "colspan": 1, "rowspan": 1},
                    {"text": str(v), "plain_text": str(v), "colspan": 1, "rowspan": 1},
                ],
            }
            for i, (g, v) in enumerate([("A", 72), ("B", 22), ("C", 8)])
        ],
        {
            "block_id": "p0010-b0005",
            "page_number": 10,
            "reading_order": 5,
            "type": "table_row",
            "table_role": "total",
            "tagged_text": "",
            "plain_text": "",
            "cells": [
                {"text": "Total", "plain_text": "Total", "colspan": 1, "rowspan": 1},
                {"text": "100", "plain_text": "100", "colspan": 1, "rowspan": 1},
            ],
        },
    ]
    share_items = validate_tables(bad_share_blocks)
    assert any(it.category == "table_total_mismatch" for it in share_items)


def test_cross_page_footnote_continuation_and_analytic_toc_slicing() -> None:
    """Verify mid-sentence cross-page footnotes propagate `continues_from_prev` and analytic numbered TOC
    sub-entries + `APPENDICES` / `MAPS` TOC groups slice into clean top-level chapters & appendices.
    """
    from akshara.compiler.book_ast import _resolve_toc_anchored_specs
    from akshara.extraction.pipeline import _wire_has_csx_mojibake
    from akshara.proofing.corrections import prepare_post_correction_blocks
    from akshara.validation.apparatus_and_integrity import validate_apparatus_and_integrity

    assert _wire_has_csx_mojibake({"blocks": [{"text": "Sťbas, 33 and Sťwar rank, 66"}]})

    raw_fn_blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "bbox": [100, 100, 900, 700],
            "tagged_text": "Main text with a callout.<sup>1</sup>",
            "plain_text": "Main text with a callout.1",
            "style_spans": [{"start": 25, "end": 26, "style": "sup", "text": "1"}],
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 2,
            "type": "footnote",
            "note_label": "1",
            "continues_from_prev": False,
            "continues_to_next": False,
            "bbox": [100, 750, 900, 900],
            "tagged_text": "<sup>1</sup> An erroneous idea of the",
            "plain_text": "1 An erroneous idea of the",
            "style_spans": [{"start": 0, "end": 1, "style": "sup", "text": "1"}],
        },
        {
            "block_id": "p0002-b0001",
            "page_number": 2,
            "reading_order": 1,
            "type": "body",
            "bbox": [100, 100, 900, 700],
            "tagged_text": "Next page body text.",
            "plain_text": "Next page body text.",
            "style_spans": [],
        },
        {
            "block_id": "p0002-b0002",
            "page_number": 2,
            "reading_order": 2,
            "type": "footnote",
            "note_label": None,
            "continues_from_prev": False,
            "continues_to_next": False,
            "bbox": [100, 750, 900, 900],
            "tagged_text": "<i>kafila</i> is given by Hunter.",
            "plain_text": "kafila is given by Hunter.",
            "style_spans": [{"start": 0, "end": 6, "style": "italic", "text": "kafila"}],
        },
    ]
    post_blocks, _ = prepare_post_correction_blocks(raw_fn_blocks, [])
    pages = [{"page_number": 1, "status": "extracted"}, {"page_number": 2, "status": "extracted"}]
    assert validate_apparatus_and_integrity(pages, post_blocks) == []

    # Analytic TOC with interleaved `PAGE`, `1. ...` sub-entries, `APPENDICES` (`A. ...`), and `MAPS`
    toc_clean_blocks = [
        {
            "block_id": "b1",
            "page_number": 5,
            "type": "heading",
            "heading_level": 1,
            "plain_text": "CONTENTS",
            "tagged_text": "CONTENTS",
        },
        {
            "block_id": "b2",
            "page_number": 5,
            "type": "heading",
            "heading_level": 2,
            "plain_text": "CHAPTER I",
            "tagged_text": "CHAPTER I",
        },
        {"block_id": "b3", "page_number": 5, "type": "toc_entry", "plain_text": "PAGE", "tagged_text": "PAGE"},
        {
            "block_id": "b4",
            "page_number": 5,
            "type": "toc_entry",
            "plain_text": "The Country and People . . . 1",
            "tagged_text": "The Country and People . . . 1",
        },
        {
            "block_id": "b5",
            "page_number": 5,
            "type": "toc_entry",
            "plain_text": "1. The Country . . . 1",
            "tagged_text": "1. The Country . . . 1",
        },
        {
            "block_id": "b6",
            "page_number": 5,
            "type": "toc_entry",
            "plain_text": "2. Numbers . . . 4",
            "tagged_text": "2. Numbers . . . 4",
        },
        {
            "block_id": "b7",
            "page_number": 5,
            "type": "heading",
            "heading_level": 2,
            "plain_text": "CHAPTER II",
            "tagged_text": "CHAPTER II",
        },
        {
            "block_id": "b8",
            "page_number": 5,
            "type": "toc_entry",
            "plain_text": "The Administration . . . 10",
            "tagged_text": "The Administration . . . 10",
        },
        {
            "block_id": "b9",
            "page_number": 5,
            "type": "toc_entry",
            "plain_text": "1. Form . . . 10",
            "tagged_text": "1. Form . . . 10",
        },
        {
            "block_id": "b10",
            "page_number": 6,
            "type": "heading",
            "heading_level": 2,
            "plain_text": "APPENDICES",
            "tagged_text": "APPENDICES",
        },
        {
            "block_id": "b11",
            "page_number": 6,
            "type": "toc_entry",
            "plain_text": "A. The Crops . . . 20",
            "tagged_text": "A. The Crops . . . 20",
        },
        {
            "block_id": "b12",
            "page_number": 6,
            "type": "toc_entry",
            "plain_text": "INDEX . . . 25",
            "tagged_text": "INDEX . . . 25",
        },
        {
            "block_id": "b13",
            "page_number": 6,
            "type": "heading",
            "heading_level": 2,
            "plain_text": "MAPS",
            "tagged_text": "MAPS",
        },
        {
            "block_id": "b14",
            "page_number": 6,
            "type": "toc_entry",
            "plain_text": "Map of India . . . 1",
            "tagged_text": "Map of India . . . 1",
        },
        {
            "block_id": "b15",
            "page_number": 8,
            "type": "heading",
            "heading_level": 1,
            "plain_text": "CHAPTER I",
            "tagged_text": "CHAPTER I",
        },
        {"block_id": "b16", "page_number": 8, "type": "body", "plain_text": "Ch 1 body.", "tagged_text": "Ch 1 body."},
        {
            "block_id": "b17",
            "page_number": 11,
            "type": "body",
            "plain_text": "Sub 2 body.",
            "tagged_text": "Sub 2 body.",
        },
        {
            "block_id": "b18",
            "page_number": 17,
            "type": "heading",
            "heading_level": 1,
            "plain_text": "CHAPTER II",
            "tagged_text": "CHAPTER II",
        },
        {"block_id": "b19", "page_number": 17, "type": "body", "plain_text": "Ch 2 body.", "tagged_text": "Ch 2 body."},
        {
            "block_id": "b20",
            "page_number": 27,
            "type": "heading",
            "heading_level": 1,
            "plain_text": "APPENDIX A",
            "tagged_text": "APPENDIX A",
        },
        {
            "block_id": "b21",
            "page_number": 27,
            "type": "body",
            "plain_text": "App A body.",
            "tagged_text": "App A body.",
        },
        {
            "block_id": "b22",
            "page_number": 32,
            "type": "heading",
            "heading_level": 1,
            "plain_text": "INDEX",
            "tagged_text": "INDEX",
        },
        {
            "block_id": "b23",
            "page_number": 32,
            "type": "index_entry",
            "plain_text": "Agra, 1",
            "tagged_text": "Agra, 1",
        },
    ]
    folio_map = {5: "ix", 6: "x", 8: "1", 11: "4", 17: "10", 27: "20", 32: "25"}
    specs = _resolve_toc_anchored_specs(toc_clean_blocks, folio_map, 32)
    assert specs is not None
    titles = [s["title"] for s in specs]
    assert titles == [
        "CONTENTS",
        "CHAPTER I: The Country and People",
        "CHAPTER II: The Administration",
        "APPENDIX A: The Crops",
        "INDEX",
    ]


def test_rowspan_headers_index_tables_shelfmarks_shoulders_and_multi_hyphen_wraps(tmp_path: Path) -> None:
    from akshara.compiler.page_furniture import is_repeated_section_furniture
    from akshara.core.tags import extract_inline_markers, strip_footnote_callouts_plain
    from akshara.extraction.line_wraps import resolve_book_line_wraps
    from akshara.extraction.normalize import upgrade_colonial_table_blocks
    from akshara.proofing.ledger import compute_page_text_sha256
    from akshara.validation import run_all_validators
    from akshara.validation.tables import (
        expand_table_grid_2d,
        normalize_table_header_colspans,
        totals_cells_materially_disagree,
        validate_tables,
    )

    # 1. Rowspan-aware header colspan normalization + Base-100 index-number table validation
    index_table_blocks = [
        {
            "block_id": "p0285-b0005",
            "page_number": 285,
            "type": "table_row",
            "table_role": "header",
            "cells": [
                {"text": "Province.", "plain_text": "Province.", "colspan": 1, "rowspan": 2},
                {"text": "Akbar.", "plain_text": "Akbar.", "colspan": 1, "rowspan": 2},
                {"text": "Jahangir.", "plain_text": "Jahangir.", "colspan": 1, "rowspan": 2},
                {"text": "Shahjahan.", "plain_text": "Shahjahan.", "colspan": 4, "rowspan": 1},
                {"text": "Aurangzeb.", "plain_text": "Aurangzeb.", "colspan": 1, "rowspan": 2},
            ],
        },
        {
            "block_id": "p0285-b0006",
            "page_number": 285,
            "type": "table_row",
            "table_role": "subheader",
            "cells": [
                {"text": "Accession.", "plain_text": "Accession.", "colspan": 1, "rowspan": 1},
                {"text": "1647.", "plain_text": "1647.", "colspan": 1, "rowspan": 1},
                {"text": "Late A.", "plain_text": "Late A.", "colspan": 1, "rowspan": 1},
                {"text": "Late B.", "plain_text": "Late B.", "colspan": 1, "rowspan": 1},
            ],
        },
        *[
            {
                "block_id": f"p0285-r{idx}",
                "page_number": 285,
                "type": "table_row",
                "table_role": "data",
                "cells": [
                    {"text": prov, "plain_text": prov, "colspan": 1, "rowspan": 1},
                    {"text": "100", "plain_text": "100", "colspan": 1, "rowspan": 1},
                    {"text": str(v1), "plain_text": str(v1), "colspan": 1, "rowspan": 1},
                    {"text": str(v2), "plain_text": str(v2), "colspan": 1, "rowspan": 1},
                    {"text": str(v3), "plain_text": str(v3), "colspan": 1, "rowspan": 1},
                    {"text": str(v4), "plain_text": str(v4), "colspan": 1, "rowspan": 1},
                    {"text": str(v5), "plain_text": str(v5), "colspan": 1, "rowspan": 1},
                    {"text": str(v6), "plain_text": str(v6), "colspan": 1, "rowspan": 1},
                ],
            }
            for idx, (prov, v1, v2, v3, v4, v5, v6) in enumerate(
                [
                    ("Bihar", 117, 149, 179, 245, 195, 198),
                    ("Allahabad", 114, 152, 185, 210, 215, 220),
                    ("Oudh", 112, 140, 160, 172, 170, 180),
                    ("Delhi", 135, 180, 168, 150, 160, 175),
                ],
                start=1,
            )
        ],
        {
            "block_id": "p0285-tot",
            "page_number": 285,
            "type": "table_row",
            "table_role": "total",
            "cells": [
                {"text": "Total", "plain_text": "Total", "colspan": 1, "rowspan": 1},
                {"text": "100", "plain_text": "100", "colspan": 1, "rowspan": 1},
                {"text": "122", "plain_text": "122", "colspan": 1, "rowspan": 1},
                {"text": "158", "plain_text": "158", "colspan": 1, "rowspan": 1},
                {"text": "173", "plain_text": "173", "colspan": 1, "rowspan": 1},
                {"text": "188", "plain_text": "188", "colspan": 1, "rowspan": 1},
                {"text": "182", "plain_text": "182", "colspan": 1, "rowspan": 1},
                {"text": "191", "plain_text": "191", "colspan": 1, "rowspan": 1},
            ],
        },
    ]
    norm_hdr = normalize_table_header_colspans(index_table_blocks)
    _, widths, max_w = expand_table_grid_2d(norm_hdr[:2])
    assert widths == [8, 8] and max_w == 8
    assert validate_tables(index_table_blocks) == []

    # 2. Colonial ditto equivalence + unlabelled indented numeric total row left-stub padding
    assert not totals_cells_materially_disagree(["84,000", "„"], ["84,000", ",,"])
    indented_run = [
        {
            "block_id": "p0153-r1",
            "page_number": 153,
            "type": "table_row",
            "table_role": "data",
            "bbox": [140, 695, 743, 712],
            "tagged_text": "Mercoolis | 10,000 | pieces.",
            "plain_text": "Mercoolis | 10,000 | pieces.",
            "style_spans": [],
            "cells": [
                {"text": "Mercoolis", "plain_text": "Mercoolis", "colspan": 1, "rowspan": 1},
                {"text": "10,000", "plain_text": "10,000", "colspan": 1, "rowspan": 1},
                {"text": "pieces.", "plain_text": "pieces.", "colspan": 1, "rowspan": 1},
            ],
        },
        {
            "block_id": "p0153-r2",
            "page_number": 153,
            "type": "table_row",
            "table_role": "data",
            "bbox": [140, 715, 722, 732],
            "tagged_text": "Baftas | 5,000 | „",
            "plain_text": "Baftas | 5,000 | „",
            "style_spans": [],
            "cells": [
                {"text": "Baftas", "plain_text": "Baftas", "colspan": 1, "rowspan": 1},
                {"text": "5,000", "plain_text": "5,000", "colspan": 1, "rowspan": 1},
                {"text": "„", "plain_text": "„", "colspan": 1, "rowspan": 1},
            ],
        },
        {
            "block_id": "p0153-tot",
            "page_number": 153,
            "type": "table_row",
            "table_role": "total",
            "bbox": [609, 814, 724, 831],
            "tagged_text": "15,000 | „",
            "plain_text": "15,000 | „",
            "style_spans": [],
            "cells": [
                {"text": "15,000", "plain_text": "15,000", "colspan": 1, "rowspan": 1},
                {"text": "„", "plain_text": "„", "colspan": 1, "rowspan": 1},
            ],
        },
    ]
    upgraded_indented = upgrade_colonial_table_blocks(indented_run)
    assert len(upgraded_indented[-1]["cells"]) == 3
    assert upgraded_indented[-1]["cells"][0]["plain_text"] == ""
    assert validate_tables(upgraded_indented) == []

    # 3. Rule-4 compositor arithmetic variant downgrade when scan-verified in proof_ledger
    slip_blocks = [
        *upgraded_indented[:-1],
        {
            **upgraded_indented[-1],
            "cells": [
                {"text": "", "plain_text": "", "colspan": 1, "rowspan": 1},
                {"text": "15,010", "plain_text": "15,010", "colspan": 1, "rowspan": 1},
                {"text": "„", "plain_text": "„", "colspan": 1, "rowspan": 1},
            ],
            "tagged_text": " | 15,010 | „",
            "plain_text": "| 15,010 | „",
        },
    ]
    p_sha = compute_page_text_sha256(slip_blocks)
    res_q = run_all_validators(
        {"pages": [{"page_number": 153, "status": "extracted", "source_page_sha256": "abc"}], "blocks": slip_blocks},
        proof_ledger={
            "pages": {
                "153": {
                    "page_number": 153,
                    "status": "verified",
                    "signoff_method": "human",
                    "attestation": {"channel": "community_proposal", "proposal_sha256": "c" * 64},
                    "source_page_sha256": "abc",
                    "page_text_sha256": p_sha,
                    "reviewer": "round2_editor",
                    "p1_reviewer": "round1_volunteer",
                }
            }
        },
    )
    assert res_q["summary"]["review"] == 0
    assert any(it["category"] == "table_compositor_arithmetic_variant" for it in res_q["items"])

    # 4. Archival shelfmarks & manuscript abbreviations vs genuine footnote callouts
    shelf_txt = "(<i>Kol. Arch.</i>, <i>portef.</i> DD<sup>i</sup>, f<sup>o</sup> 12, N<sup>o</sup> 4.)<sup>1</sup>"
    assert extract_inline_markers(shelf_txt) == ["1"]
    assert "DDi" in strip_footnote_callouts_plain(shelf_txt)

    # 5. Split outer/inner running-header shoulders suppressed on continuation leaves only
    assert is_repeated_section_furniture(
        {"page_number": 141, "type": "heading", "bbox": [88, 52, 114, 70], "plain_text": "iv"},
        sec_title="CHAPTER IV: The Markets",
        start_p=130,
    )
    assert is_repeated_section_furniture(
        {"page_number": 154, "type": "margin_note", "bbox": [846, 74, 908, 86], "plain_text": "CHAP."},
        sec_title="CHAPTER IV: The Markets",
        start_p=130,
    )
    assert not is_repeated_section_furniture(
        {"page_number": 141, "type": "heading", "bbox": [450, 320, 550, 350], "plain_text": "IV"},
        sec_title="CHAPTER IV: The Markets",
        start_p=130,
    )

    # 6. Multi-hyphen compounds, witness multiplicity accounting, and morphological family attestation
    wdir = tmp_path / "witnesses"
    wdir.mkdir()
    (wdir / "page_0031.txt").write_text("challenge of the pirate-\nking of Malabar.\n", encoding="utf-8")
    wrap_blocks = [
        {
            "block_id": "p0031-b1",
            "page_number": 31,
            "type": "body",
            "tagged_text": "challenge of the pirate-\nking of Malabar, paid by farmers-\nin-chief to a master-\nworkman for extra-\nterritorial pepper-\nyielding right-\nhand digits.",
            "plain_text": "challenge of the pirate-\nking of Malabar, paid by farmers-\nin-chief to a master-\nworkman for extra-\nterritorial pepper-\nyielding right-\nhand digits.",
            "style_spans": [],
        },
        {
            "block_id": "p0031-fn1",
            "page_number": 31,
            "type": "footnote",
            "tagged_text": "<sup>1</sup> The pirate-king employed master-workmen under extra-territoriality.",
            "plain_text": "1 The pirate-king employed master-workmen under extra-territoriality.",
            "style_spans": [],
        },
    ]
    resolved_w, _ = resolve_book_line_wraps(wrap_blocks, witness_dir=wdir)
    body_out = resolved_w[0]["plain_text"]
    fn_out = resolved_w[1]["plain_text"]
    for expected in (
        "pirate-king",
        "farmers-in-chief",
        "master-workman",
        "extra-territorial",
        "pepper-yielding",
        "right-hand",
    ):
        assert expected in body_out
    assert "pirate-king" in fn_out


def test_multi_hyphen_wrap_joins_when_the_book_prints_the_joined_word() -> None:
    # India at the Death of Akbar p. 97: "land-measure-\nment" kept its wrap hyphen although the book prints
    # "land-measurement" elsewhere; genuine compounds (`bar-ámad-\nnavisán`) still keep theirs.
    def blk(i: int, text: str) -> dict:
        return {
            "block_id": f"p0001-b{i:04d}",
            "page_number": 1,
            "reading_order": i,
            "type": "body",
            "bbox": [100, 100, 900, 300],
            "tagged_text": text,
            "plain_text": text,
            "style_spans": [],
        }

    blocks = [
        blk(1, "the country that land-measure-\nment means the bar-ámad-\nnavisán office"),
        blk(2, "Records of land-measurement were kept."),
    ]
    resolved, _ = resolve_book_line_wraps(blocks)
    assert "land-measurement means" in resolved[0]["plain_text"]
    assert "bar-ámad-navisán" in resolved[0]["plain_text"]


def test_margin_note_never_attaches_to_a_block_that_cannot_show_it() -> None:
    # Real cases (2026-11-23): the page-pair model anchored shoulder notes to a table caption
    # (journey-from-madras-vol-iii p. 522), to a footnote (musalmans-and-money-lenders p. 105) and to a body
    # block in the previous section (eic-first-letter-book-1600-1619 p. 117); all three were dropped.
    note = {
        "block_id": "p0105-b0008",
        "page_number": 105,
        "type": "margin_note",
        "bbox": [122, 762, 338, 796],
        "tagged_text": "Famine Commission's conclusions.",
        "plain_text": "Famine Commission's conclusions.",
    }
    body = {
        "block_id": "p0105-b0006",
        "page_number": 105,
        "type": "body",
        "bbox": [115, 252, 903, 689],
        "tagged_text": "Fifteen years ago",
        "plain_text": "Fifteen years ago",
    }
    quote = {
        "block_id": "p0105-b0010",
        "page_number": 105,
        "type": "blockquote",
        "bbox": [124, 799, 904, 888],
        "tagged_text": "In the Punjab",
        "plain_text": "In the Punjab",
    }
    footnote = {
        "block_id": "p0105-b0009",
        "page_number": 105,
        "type": "footnote",
        "bbox": [360, 755, 902, 798],
        "tagged_text": "† The available information",
        "plain_text": "† The available information",
    }
    cont = {"0104_0105": {"margin_anchors": [{"margin_block_id": "p0105-b0008", "target_block_id": "p0105-b0009"}]}}
    mapped = map_margin_notes([body, note, footnote, quote], cont)
    assert "p0105-b0009" not in mapped
    assert [n["block_id"] for n in mapped["p0105-b0010"]] == ["p0105-b0008"]

    # A valid explicit anchor is still honoured over geometry.
    cont_ok = {"0104_0105": {"margin_anchors": [{"margin_block_id": "p0105-b0008", "target_block_id": "p0105-b0006"}]}}
    assert [n["block_id"] for n in map_margin_notes([body, note, footnote, quote], cont_ok)["p0105-b0006"]] == [
        "p0105-b0008"
    ]

    # Anchored to a block outside this section's blocks: fall back to the nearest carrier in the section.
    cont_out = {"0116_0117": {"margin_anchors": [{"margin_block_id": "p0105-b0008", "target_block_id": "p0105-b0005"}]}}
    assert "p0105-b0008" in [n["block_id"] for n in map_margin_notes([body, note, quote], cont_out)["p0105-b0010"]]


def _two_page_book(tmp_path: Path, blocks: list[dict]) -> tuple[BookConfig, dict, RepoPaths]:
    (tmp_path / "collections").mkdir()
    (tmp_path / "books" / "demo-book").mkdir(parents=True)
    (tmp_path / "schemas").mkdir()
    for schema_file in RepoPaths.from_root().schemas_dir.glob("*.json"):
        (tmp_path / "schemas" / schema_file.name).write_text(schema_file.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "collections" / "demo-col.toml").write_text(
        'slug = "demo-col"\ntitle = "Demo"\nsubtitle = "Test"\n[publishing]\ncover_palette = "burgundy_ledger"\n',
        encoding="utf-8",
    )
    (tmp_path / "books" / "demo-book" / "book.toml").write_text(
        'book_id = "demo-book"\ncollection = "demo-col"\ntitle = "Demo Book"\nauthors = ["A"]\n'
        'publication_year = 1862\nlanguage = "en"\ndeclared_scripts = ["Latin"]\n',
        encoding="utf-8",
    )
    repo = RepoPaths.from_root(tmp_path)
    pages = [
        {
            "page_number": n,
            "status": "extracted",
            "printed_folio": str(n),
            "page_orientation": "upright",
            "warning_codes": [],
            "source_page_sha256": str(n) * 64,
            "provenance": {},
        }
        for n in (1, 2)
    ]
    for i, blk in enumerate(blocks, start=1):
        blk.setdefault("reading_order", i)
        blk.setdefault("plain_text", blk["tagged_text"])
        blk.setdefault("style_spans", [])
    envelope = {
        "version": "block-ir-v2",
        "book_id": "demo-book",
        "run_id": "t",
        "page_count": 2,
        "pages": pages,
        "blocks": blocks,
    }
    return BookConfig.load("demo-book", paths=repo), envelope, repo


def test_inline_figure_never_splits_a_sentence(tmp_path: Path) -> None:
    # comprehensive-history-india-v1 pp. 155-156: a woodcut printed inside the paragraph closed it early, so
    # "…he was only in his" and "fourteenth year." became two paragraphs (156 such splits in Beveridge I-II).
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [300, 80, 700, 100],
            "tagged_text": "CHAPTER VI.",
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "type": "body",
            "bbox": [60, 410, 820, 900],
            "continues_to_next": True,
            "tagged_text": "AKBER might be called a child of the desert; when his father died he was only in his",
        },
        {
            "block_id": "p0001-b0003",
            "page_number": 1,
            "type": "illustration",
            "bbox": [310, 570, 820, 780],
            "tagged_text": "Engraving of Cabool.",
        },
        {
            "block_id": "p0001-b0004",
            "page_number": 1,
            "type": "caption",
            "bbox": [430, 787, 710, 796],
            "tagged_text": "Cabool.—Atkinson's Sketches in Afghanistan.",
        },
        {
            "block_id": "p0002-b0001",
            "page_number": 2,
            "type": "body",
            "bbox": [150, 120, 920, 310],
            "continues_from_prev": True,
            "tagged_text": "fourteenth year. When the melancholy tidings reached him he was absent.",
        },
    ]
    book, envelope, repo = _two_page_book(tmp_path, blocks)
    nodes = [
        n for n in build_book_ast(book, envelope, paths=repo)["sections"][0]["nodes"] if n["kind"] != "page_anchor"
    ]
    kinds = [n["kind"] for n in nodes]
    assert kinds == ["heading", "paragraph", "figure"], kinds
    assert nodes[1]["block_ids"] == ["p0001-b0002", "p0002-b0001"]
    assert nodes[2]["caption_plain"].startswith("Cabool")


def test_figure_between_finished_paragraphs_keeps_its_place(tmp_path: Path) -> None:
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [300, 80, 700, 100],
            "tagged_text": "CHAPTER VI.",
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "type": "body",
            "bbox": [60, 110, 820, 400],
            "tagged_text": "The city stood on the river and was famous for its gardens.",
        },
        {
            "block_id": "p0001-b0003",
            "page_number": 1,
            "type": "illustration",
            "bbox": [310, 420, 820, 780],
            "tagged_text": "Engraving of Cabool.",
        },
        {
            "block_id": "p0002-b0001",
            "page_number": 2,
            "type": "body",
            "bbox": [150, 120, 920, 310],
            "tagged_text": "The next spring the army marched north.",
        },
    ]
    book, envelope, repo = _two_page_book(tmp_path, blocks)
    nodes = [
        n for n in build_book_ast(book, envelope, paths=repo)["sections"][0]["nodes"] if n["kind"] != "page_anchor"
    ]
    assert [n["kind"] for n in nodes] == ["heading", "paragraph", "figure", "paragraph"]


def test_title_page_title_is_not_running_furniture() -> None:
    from akshara.compiler.page_furniture import is_repeated_section_furniture

    # famines-and-land-assessments p. 7: the book's title on its own title page (large type, top of page) was
    # removed as a "running head" because it matched the book title; 29 title pages lost their title.
    title = {
        "page_number": 7,
        "type": "heading",
        "bbox": [210, 80, 790, 153],
        "plain_text": "FAMINES AND LAND ASSESSMENTS IN INDIA",
    }
    assert not is_repeated_section_furniture(title, sec_title="Frontmatter", start_p=5)
    # A repeated section head at the top of a later page is still furniture.
    index_head = {"page_number": 429, "type": "heading", "bbox": [440, 60, 560, 76], "plain_text": "INDEX"}
    assert is_repeated_section_furniture(index_head, sec_title="INDEX", start_p=411)


def test_printers_ornament_always_ends_the_paragraph(tmp_path: Path) -> None:
    # eic-first-letter-book-1600-1619 p. 136: a signatories list (no closing stop), a headpiece ornament, then
    # a new letter. Holding the ornament back like a figure merged the two letters into one paragraph.
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [300, 60, 700, 80],
            "tagged_text": "LETTERS.",
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "type": "body",
            "bbox": [336, 175, 915, 250],
            "tagged_text": "Suffolke Buckhurst E Worcester I ffortescue I Popham",
        },
        {
            "block_id": "p0001-b0003",
            "page_number": 1,
            "type": "illustration",
            "bbox": [490, 269, 637, 296],
            "tagged_text": "Typographic headpiece ornament with stylized foliage and winged figures.",
        },
        {
            "block_id": "p0001-b0005",
            "page_number": 1,
            "type": "margin_note",
            "bbox": [179, 431, 326, 459],
            "tagged_text": "The Companies aunsweare to th: lls lre.",
        },
        {
            "block_id": "p0001-b0004",
            "page_number": 1,
            "type": "body",
            "bbox": [176, 311, 951, 870],
            "tagged_text": "RIGHT hon: our duties most humblie remembred: we haue accordinge to your letters.",
        },
    ]
    book, envelope, repo = _two_page_book(tmp_path, blocks)
    nodes = [
        n for n in build_book_ast(book, envelope, paths=repo)["sections"][0]["nodes"] if n["kind"] != "page_anchor"
    ]
    assert [n["kind"] for n in nodes] == ["heading", "paragraph", "paragraph"], [n["kind"] for n in nodes]


def test_margin_note_never_attaches_to_a_dropped_repeated_table_header() -> None:
    # Adversarial review (journey-from-madras-vol-i/iii): shoulder notes such as "CHAPTER II. May 20, &c." were
    # attached to a repeated table header that the compiler then drops, so 19 notes vanished.
    note = {
        "block_id": "p0144-b0003",
        "page_number": 144,
        "type": "margin_note",
        "bbox": [60, 60, 150, 90],
        "tagged_text": "CHAPTER II. May 20, &c.",
        "plain_text": "CHAPTER II. May 20, &c.",
    }
    header = {
        "block_id": "p0144-b0004",
        "page_number": 144,
        "type": "table_row",
        "table_role": "header",
        "bbox": [200, 60, 900, 90],
        "tagged_text": "Names | Measures",
        "plain_text": "Names | Measures",
    }
    row = {
        "block_id": "p0144-b0005",
        "page_number": 144,
        "type": "table_row",
        "table_role": "data",
        "bbox": [200, 95, 900, 120],
        "tagged_text": "Rice | 12",
        "plain_text": "Rice | 12",
    }
    mapped = map_margin_notes([note, header, row], {}, unrendered_ids={"p0144-b0004"})
    assert [n["block_id"] for n in mapped["p0144-b0005"]] == ["p0144-b0003"]


def test_a_verse_retyped_into_a_note_keeps_its_lines() -> None:
    # D73: religion-of-the-veda p. 213, a German verse printed inside note 2 was typed verse and published in the
    # main text. A correction makes it part of the note; its printed lines must survive the prose wrap-joining.
    from akshara.core.schema import validate_data
    from akshara.proofing.corrections import apply_book_corrections

    verse = {
        "block_id": "p0213-b0006",
        "page_number": 213,
        "reading_order": 6,
        "type": "verse",
        "bbox": [211, 646, 663, 727],
        "tagged_text": '"Gieb regen und gieb sonnenschein\nFür Reuss und Schleuss und Lobenstein ;',
        "plain_text": '"Gieb regen und gieb sonnenschein\nFür Reuss und Schleuss und Lobenstein ;',
    }
    prose = {
        "block_id": "p0213-b0007",
        "page_number": 213,
        "reading_order": 7,
        "type": "footnote",
        "bbox": [92, 725, 804, 769],
        "tagged_text": "My colleague, Professor Gildersleeve, proposes the\nfollowing English transfusion :",
        "plain_text": "My colleague, Professor Gildersleeve, proposes the\nfollowing English transfusion :",
    }
    corr = {
        "correction_id": "t-verse-note",
        "page_number": 213,
        "block_id_hint": "p0213-b0006",
        "anchor_text": '"Gieb regen und gieb sonnenschein',
        "op": "set_type",
        "replacement_type": "footnote",
        "replacement_note_label": None,
        "replacement_keeps_lines": True,
    }
    validate_data("correction_and_proof", {"version": "correction-v2", "book_id": "x", "corrections": [corr]})
    blocks, report = apply_book_corrections([verse, prose], [corr])
    assert report["applied"] == 1 and blocks[0]["type"] == "footnote"
    resolved, _ = resolve_book_line_wraps(blocks)
    assert resolved[0]["tagged_text"] == verse["tagged_text"]
    # An ordinary note block still has its line ends joined as soft wraps.
    assert (
        resolved[1]["tagged_text"]
        == "My colleague, Professor Gildersleeve, proposes the following English transfusion :"
    )


def test_leaked_allcaps_running_header_suppressed_only_with_book_evidence() -> None:
    from akshara.compiler.page_furniture import is_repeated_section_furniture

    rh_set = {"guilds in ahmadabad", "post scriptum", "the indian national congress"}
    pages_with_rh = {33, 35}

    # Positive: top-of-page ALL-CAPS heading matching another page's running_header on a page without running_header
    ahm = {
        "page_number": 34,
        "type": "heading",
        "bbox": [308, 45, 792, 70],
        "plain_text": "GUILDS IN AHMADABAD.",
    }
    assert is_repeated_section_furniture(
        ahm,
        sec_title="II.—The Craft Guilds of the Great Cities",
        start_p=29,
        sec_kind="chapter",
        book_running_headers=rh_set,
        pages_with_running_header=pages_with_rh,
    )
    post = {
        "page_number": 24,
        "type": "heading",
        "bbox": [399, 48, 690, 64],
        "plain_text": "POST-SCRIPTUM",
    }
    assert is_repeated_section_furniture(
        post,
        sec_title="PREFACE",
        start_p=23,
        sec_kind="frontmatter",
        book_running_headers=rh_set,
        pages_with_running_header=pages_with_rh,
    )

    # Negative 1: mixed-case publisher ad heading with y1 > 105 must be left alone
    ad_head = {
        "page_number": 905,
        "type": "heading",
        "bbox": [128, 87, 814, 131],
        "plain_text": "The Indian National Congress",
    }
    assert not is_repeated_section_furniture(
        ad_head,
        sec_title="Publisher's Advertisements",
        start_p=900,
        sec_kind="backmatter",
        book_running_headers=rh_set,
        pages_with_running_header=pages_with_rh,
    )
    # Negative 2: frontmatter title page <= 12 must be left alone
    fm_title = {
        "page_number": 9,
        "type": "heading",
        "bbox": [200, 60, 800, 95],
        "plain_text": "POST-SCRIPTUM",
    }
    assert not is_repeated_section_furniture(
        fm_title,
        sec_title="Frontmatter",
        start_p=1,
        sec_kind="frontmatter",
        book_running_headers=rh_set,
        pages_with_running_header=pages_with_rh,
    )
    # Negative 3: page already has its own running_header -> do not drop a real top heading
    assert not is_repeated_section_furniture(
        {**ahm, "page_number": 33},
        sec_title="II.—The Craft Guilds of the Great Cities",
        start_p=29,
        sec_kind="chapter",
        book_running_headers=rh_set,
        pages_with_running_header=pages_with_rh,
    )


def test_decorative_printer_ornament_filters_cover_emblem_and_seal() -> None:
    from akshara.compiler.plate_figures import is_decorative_printer_ornament

    emblem = {
        "block_id": "p0001-b0002",
        "bbox": [355, 388, 639, 577],
        "plain_text": "Gilt-embossed publisher emblem featuring a rising sun with rays and the curved text 'PROBSTHAIN'S ORIENTAL SERIES'.",
    }
    seal = {
        "block_id": "p0001-b0001",
        "bbox": [275, 329, 718, 623],
        "plain_text": "Circular gold-embossed publisher's seal on cloth cover reading 'TRÜBNER'S * ORIENTAL * SERIES'.",
    }
    eic_arms = {
        "block_id": "p0001-b0002",
        "bbox": [300, 300, 700, 650],
        "plain_text": "Gilt-embossed coat of arms of the East India Company featuring two sea-lion supporters.",
    }
    portrait = {
        "block_id": "p0004-b0001",
        "bbox": [150, 150, 850, 850],
        "plain_text": "Frontispiece portrait of the author.",
    }
    assert is_decorative_printer_ornament(emblem, page_number=1, page_count=160, has_adjacent_caption=False)
    assert is_decorative_printer_ornament(seal, page_number=1, page_count=266, has_adjacent_caption=False)
    assert not is_decorative_printer_ornament(eic_arms, page_number=1, page_count=400, has_adjacent_caption=False)
    assert not is_decorative_printer_ornament(portrait, page_number=4, page_count=200, has_adjacent_caption=False)


def test_set_text_replacement_keeps_lines_preserves_footnote_paragraph_break() -> None:
    from akshara.extraction.line_wraps import resolve_book_line_wraps
    from akshara.proofing.corrections import apply_book_corrections
    from akshara.core.schema import validate_data

    fn = {
        "block_id": "p0107-b0003",
        "page_number": 107,
        "reading_order": 3,
        "type": "footnote",
        "note_label": "*",
        "bbox": [90, 740, 880, 910],
        "tagged_text": "<sup>*</sup> <i>Saw-mill! Address by Prof. F. L. Nicholls.</i>",
        "plain_text": "* Saw-mill! Address by Prof. F. L. Nicholls.",
    }
    corr = {
        "correction_id": "t-fn-para",
        "page_number": 107,
        "block_id_hint": "p0107-b0003",
        "anchor_text": "Saw-mill! Address",
        "op": "set_text",
        "replacement_tagged_text": "<sup>*</sup> <i>Saw-mill!</i>\n\n<i>Address by Prof. F. L. Nicholls.</i>",
        "replacement_keeps_lines": True,
    }
    validate_data("correction_and_proof", {"version": "correction-v2", "book_id": "x", "corrections": [corr]})
    blocks, report = apply_book_corrections([fn], [corr])
    assert report["applied"] == 1
    resolved, _ = resolve_book_line_wraps(blocks)
    assert "\n\n" in resolved[0]["tagged_text"]

"""Regression tests for Akshara archival compiler, typography, marginalia, and TEI P5 XML upgrades."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from akshara.compiler.book_ast import _map_margin_notes, build_book_ast
from akshara.compiler.render_epub import render_epub3
from akshara.compiler.render_print_and_data import (
    render_print_html_and_optional_pdf,
    render_scholarly_markdown,
)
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
    mapped = _map_margin_notes(sec_blocks, {})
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
            {"page_number": 1, "status": "extracted", "printed_folio": "1", "page_orientation": "upright", "warning_codes": [], "source_page_sha256": "a" * 64, "provenance": {}},
            {"page_number": 2, "status": "extracted", "printed_folio": "2", "page_orientation": "upright", "warning_codes": [], "source_page_sha256": "b" * 64, "provenance": {}},
        ],
        "blocks": [
            {"block_id": "p0001-b0001", "page_number": 1, "reading_order": 1, "type": "heading", "heading_level": 1, "bbox": [100, 100, 900, 160], "tagged_text": "CHAPTER I.", "plain_text": "CHAPTER I.", "style_spans": []},
            {"block_id": "p0001-b0002", "page_number": 1, "reading_order": 2, "type": "epigraph", "bbox": [150, 180, 850, 240], "tagged_text": "<i> Satyameva Jayate </i>\n— Mundaka Upanishad", "plain_text": "Satyameva Jayate\n— Mundaka Upanishad", "style_spans": []},
            {"block_id": "p0001-b0003", "page_number": 1, "reading_order": 3, "type": "list_item", "bbox": [120, 260, 880, 310], "tagged_text": "First archival provision<sup>1</sup>.", "plain_text": "First archival provision1.", "style_spans": []},
            {"block_id": "p0001-b0004", "page_number": 1, "reading_order": 4, "type": "list_item", "bbox": [120, 320, 880, 370], "tagged_text": "Second archival provision.", "plain_text": "Second archival provision.", "style_spans": []},
            {"block_id": "p0001-b0005", "page_number": 1, "reading_order": 5, "type": "verse", "bbox": [180, 390, 800, 470], "tagged_text": "Awake, arise, or be for ever fall'n!\nThey heard, and were abasht.", "plain_text": "Awake, arise, or be for ever fall'n!\nThey heard, and were abasht.", "style_spans": []},
            {"block_id": "p0001-b0006", "page_number": 1, "reading_order": 6, "type": "footnote", "note_label": "1", "bbox": [100, 820, 900, 880], "tagged_text": "<sup>1</sup> See <i>Ain-i-Akbari</i>, vol. i.", "plain_text": "1 See Ain-i-Akbari, vol. i.", "style_spans": []},
            {"block_id": "p0001-b0007", "page_number": 1, "reading_order": 7, "type": "body", "bbox": [140, 910, 280, 945], "tagged_text": "VOL. I.", "plain_text": "VOL. I.", "style_spans": []},
            {"block_id": "p0002-b0001", "page_number": 2, "reading_order": 1, "type": "heading", "heading_level": 1, "bbox": [100, 100, 900, 160], "tagged_text": "INDEX.", "plain_text": "INDEX.", "style_spans": []},
            {"block_id": "p0002-b0002", "page_number": 2, "reading_order": 2, "type": "index_entry", "bbox": [100, 190, 800, 230], "tagged_text": "Akbar, revenue settlement of, 1.", "plain_text": "Akbar, revenue settlement of, 1.", "style_spans": []},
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
    render_print_html_and_optional_pdf(ast_doc, ed_root / "print")
    render_epub3(ast_doc, ed_root / "epub" / "demo-book.epub", paths=repo)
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
    idx_html = (ed_root / "web" / "chapters" / ast_doc["sections"][1]["slug"]).with_suffix(".html").read_text(encoding="utf-8")
    assert 'class="index-folio-link"' in idx_html
    assert '#page-1"' in idx_html

    val = validate_compiled_edition(ed_root, require_shelf_and_proofing=False)
    assert val["ok"] is True, val["errors"]

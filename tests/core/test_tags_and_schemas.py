"""Tests for constrained inline semantic tags, JSON schemas, library residue suppression, and line wraps."""

from __future__ import annotations

import json

import jsonschema

from akshara.core.paths import RepoPaths
from akshara.core.schema import gemini_clean_schema, load_schema, validate_data
from akshara.core.tags import (
    extract_inline_markers,
    parse_tagged_text,
    render_tagged_to_html,
    render_tagged_to_markdown,
)
from akshara.extraction.line_wraps import resolve_book_line_wraps
from akshara.extraction.normalize import is_library_or_scanner_residue, normalize_wire_page


def test_parse_and_serialize_inline_tags_with_diacritics():
    raw = "See <sc>Romesh Dutt</sc>, <i>Famines in Rájputána</i><sup>*</sup> and <unclear>1,88,175</unclear>."
    canonical, plain, spans = parse_tagged_text(raw)
    assert plain == "See Romesh Dutt, Famines in Rájputána* and 1,88,175."
    assert canonical == raw
    assert [s.style for s in spans] == ["small_caps", "italic", "superscript", "unclear"]
    assert extract_inline_markers(canonical) == ["*"]
    html_out = render_tagged_to_html(canonical)
    assert '<span class="sc">Romesh Dutt</span>' in html_out
    assert "<em>Famines in Rájputána</em>" in html_out
    md_out = render_tagged_to_markdown(canonical)
    assert "*Famines in Rájputána*" in md_out


def test_unbalanced_tag_recovery_never_crashes():
    raw = "An unclosed <i>italic phrase and stray </b> closing tag"
    canonical, plain, spans = parse_tagged_text(raw)
    assert plain == "An unclosed italic phrase and stray  closing tag"
    assert len(spans) == 1
    assert spans[0].style == "italic"
    assert canonical.endswith("</i>")


def test_all_committed_json_schemas_valid_and_clean_for_gemini():
    schemas_dir = RepoPaths.from_root().schemas_dir
    schema_files = sorted(schemas_dir.glob("*.schema.json"))
    assert {p.name.removesuffix(".schema.json") for p in schema_files} >= {
        "page_extract_wire",
        "continuation_arbiter",
        "book_map",
        "block_ir",
        "book_ast",
        "correction_and_proof",
        "human_page",
        "post_assembly_structural_audit",
    }
    for path in schema_files:
        schema = load_schema(path.name)
        jsonschema.Draft202012Validator.check_schema(schema)
        cleaned = gemini_clean_schema(schema)
        assert '"$schema"' not in json.dumps(cleaned)

    nested_probe = gemini_clean_schema(
        {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object",
            "properties": {"sub": {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "string"}},
        }
    )
    assert '"$schema"' not in json.dumps(nested_probe)
    assert nested_probe["properties"]["sub"]["type"] == "string"


def test_outer_flyleaf_cornell_stamp_reclassified_to_scanner_residue():
    assert is_library_or_scanner_residue(
        "Cornell University Library BOUGHT WITH THE INCOME FROM THE SAGE ENDOWMENT FUND 1891",
        page_number=2,
        page_count=352,
    )
    # Interior historical prose mentioning a library should NOT be suppressed
    assert not is_library_or_scanner_residue(
        "The Imperial Library at Calcutta preserved the revenue minutes of 1793.",
        page_number=140,
        page_count=352,
    )

    wire = {
        "printed_folio": None,
        "page_orientation": "upright",
        "warning_codes": [],
        "blocks": [
            {
                "type": "illustration",
                "bbox": [200, 300, 800, 700],
                "text": "Digitized by Google — Cornell University Library",
            }
        ],
    }
    validate_data("page_extract_wire", wire)
    _, blocks = normalize_wire_page(wire, page_number=3, page_count=352, source_page_sha256="a" * 64)
    assert blocks[0]["type"] == "scanner_residue"


def test_line_wrap_dehyphenation_preserves_compound_proper_nouns():
    blocks = [
        {
            "block_id": "p0001-b001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "bbox": [100, 100, 900, 300],
            "tagged_text": "The assess-\nment of North-\nWestern Provinces was fixed.",
            "plain_text": "The assess-\nment of North-\nWestern Provinces was fixed.",
            "style_spans": [],
        }
    ]
    resolved, report = resolve_book_line_wraps(blocks)
    healed = resolved[0]["plain_text"]
    assert "assessment" in healed
    assert "North-Western" in healed
    assert report["site_count"] == 2


def test_equal_bound_nested_tags_emit_strict_lifo_well_formed_xml(tmp_path):
    import xml.etree.ElementTree as ET

    from akshara.core.paths import RepoPaths
    from akshara.extraction.legacy_import import import_legacy_run

    raw = "<b><i>Bold Italic Title</i></b> and <i><sc>Small Caps Italic</sc></i>"
    canonical, plain, spans = parse_tagged_text(raw)
    assert plain == "Bold Italic Title and Small Caps Italic"
    assert len(spans) == 4
    xhtml_str = f"<p>{render_tagged_to_html(canonical, xhtml=True)}</p>"
    # Must NEVER produce crossed tags (`<strong><em>...</strong></em>`) that break EPUB 3 XML!
    ET.fromstring(xhtml_str.encode("utf-8"))
    assert "<strong><em>Bold Italic Title</em></strong>" in xhtml_str
    assert '<em><span class="sc">Small Caps Italic</span></em>' in xhtml_str

    # Stray VLM `<span>` wrappers must never leak as `&lt;span&gt;` in rendered HTML/EPUB
    span_canon, span_plain, _ = parse_tagged_text(
        '56 <span><sc>b.c.</sc></span> and <span class="small-caps">a.d.</span>'
    )
    assert span_canon == "56 <sc>b.c.</sc> and <sc>a.d.</sc>"
    assert span_plain == "56 b.c. and a.d."

    # Verify legacy run importer maps legacy block types + Unicode superscripts cleanly against block_ir schema
    import json
    import shutil

    pkg_root = RepoPaths.from_root().root
    repo_dir = tmp_path / "repo"
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(pkg_root / sub, repo_dir / sub)
    repo = RepoPaths.from_root(repo_dir)

    legacy_dir = tmp_path / "legacy_run"
    (legacy_dir / "ir").mkdir(parents=True)
    (legacy_dir / "ir" / "blocks.json").write_text(
        json.dumps(
            [
                {"page_number": 1, "type": "subheading", "text": "1. Revenue Administration¹"},
                {"page_number": 1, "type": "toc_row", "text": "Chapter I ... 1"},
                {"page_number": 1, "type": "signature", "text": "R. C. DUTT."},
                {"page_number": 1, "type": "footnote", "text": "¹ Parliamentary Return of 1898."},
                {"page_number": 2, "type": "footnote", "text": "continued on next page without marker."},
            ]
        ),
        encoding="utf-8",
    )
    _, envelope = import_legacy_run("test-legacy", legacy_dir, paths=repo)
    by_order = envelope["blocks"]
    assert [b["type"] for b in by_order] == ["heading", "toc_entry", "body", "footnote", "footnote"]
    assert "<sup>1</sup>" in by_order[0]["tagged_text"]
    assert by_order[3]["note_label"] == "1"
    assert by_order[4]["continues_from_prev"] is True


def test_stacked_sup_sub_vulgar_fractions_insert_fraction_slash_and_skip_callouts():
    raw = "The Edangally contains 91<sup>1</sup><sub>4</sub> cubical inches, or 1,<sup>864</sup><sub>1000</sub> bushel."
    canonical, plain, _ = parse_tagged_text(raw)
    assert (
        canonical
        == "The Edangally contains 91 <sup>1</sup>\u2044<sub>4</sub> cubical inches, or 1,<sup>864</sup>\u2044<sub>1000</sub> bushel."
    )
    assert plain == "The Edangally contains 91 1\u20444 cubical inches, or 1,864\u20441000 bushel."
    assert extract_inline_markers(canonical) == []


def test_escaped_newlines_from_model_json_become_real_line_breaks() -> None:
    from akshara.core.hashes import nfc_text

    # Real wire text: journey-from-madras-vol-ii p. 473 shoulder note, shown to readers as "me-\nthods".
    assert nfc_text("Different me-\\nthods of cul-\\ntivation.") == "Different me-\nthods of cul-\ntivation."
    # rig-veda-vedic-religion p. 180 verse: escaped break followed by a real one is one break, not a stanza gap.
    assert nfc_text("earth is\\n\nsteadfast") == "earth is\nsteadfast"
    # Formula commands that begin with n are left alone.
    assert nfc_text(r"a \neq b, \nabla f, \neg p") == r"a \neq b, \nabla f, \neg p"
    # A real break before a list item is still a break.
    assert nfc_text("first\\ni. second") == "first\ni. second"
    assert nfc_text("no escapes here") == "no escapes here"
    # Adversarial review: a word boundary does not end a command before "_", and formula spans are never touched.
    assert nfc_text(r"gradient \nabla_x of f") == r"gradient \nabla_x of f"
    assert (
        nfc_text(r"<formula>\nu + \ne + \noindent</formula> and\nthen")
        == "<formula>\\nu + \\ne + \\noindent</formula> and\nthen"
    )
    assert nfc_text(r"cost $\nu_1$ here") == r"cost $\nu_1$ here"
    # Gemini review: money written with dollar signs is prose, not a formula span.
    assert nfc_text(r"paid $5 and\nthen $10") == "paid $5 and\nthen $10"
    # English words that happen to follow the escape are prose, not commands.
    assert nfc_text(r"it\nexists at the\nmid-day and runs\nparallel") == "it\nexists at the\nmid-day and runs\nparallel"


def test_mixed_fraction_spacing_guards_dual_dated_years_but_keeps_real_fractions() -> None:
    # Structurally unambiguous dual-dated historical years stay unsplit (no space inserted before superscript).
    for dual in (
        "16<sup>89</sup>/<sub>90</sub>",
        "15<sup>19</sup>\u2044<sub>20</sub>",
        "16<sup>99</sup>/<sub>00</sub>",
        "135<sup>0</sup>\u2044<sub>1</sub>",
        "140<sup>7</sup>\u2044<sub>8</sub>",
    ):
        canon, _, _ = parse_tagged_text(dual)
        assert canon == dual

    # Genuine mixed fractions still gain a separating space between integer and fraction,
    # including when preceded by common prepositions (`from 103 to 180<fraction>1/2</fraction> lakhs`).
    for raw, expected_canon, expected_plain in (
        ("72<sup>1</sup>/<sub>2</sub>", "72 <sup>1</sup>/<sub>2</sub>", "72 1/2"),
        ("172<sup>1</sup>/<sub>2</sub> miles", "172 <sup>1</sup>/<sub>2</sub> miles", "172 1/2 miles"),
        (
            "159<sup>3</sup>/<sub>4</sub> cubical inches",
            "159 <sup>3</sup>/<sub>4</sub> cubical inches",
            "159 3/4 cubical inches",
        ),
        ("10<sup>10</sup>/<sub>11</sub>", "10 <sup>10</sup>/<sub>11</sub>", "10 10/11"),
        ("148<sup>1</sup>/<sub>2</sub>", "148 <sup>1</sup>/<sub>2</sub>", "148 1/2"),
        (
            "from 103 to 180<fraction>1/2</fraction> lakhs",
            "from 103 to 180 <sup>1</sup>/<sub>2</sub> lakhs",
            "from 103 to 180 1/2 lakhs",
        ),
    ):
        canon, plain, _ = parse_tagged_text(raw)
        assert canon == expected_canon
        assert plain == expected_plain


def test_closed_block_ir_and_book_ast_reject_unknown_fields() -> None:
    import pytest

    from akshara.core.schema import SchemaValidationError

    bad_ir = {
        "version": "block-ir-v2",
        "book_id": "demo",
        "run_id": "r1",
        "page_count": 1,
        "pages": [
            {
                "page_number": 1,
                "status": "extracted",
                "printed_folio": "1",
                "warning_codes": [],
                "source_page_sha256": "a" * 64,
            }
        ],
        "blocks": [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "table_row",
                "bbox": [0, 0, 1000, 100],
                "tagged_text": "A | 1",
                "plain_text": "A | 1",
                "style_spans": [],
                "cells": [{"text": "A", "plain_text": "A", "colspan": 1, "rowspan": 1, "stray_field": 1}],
            }
        ],
    }
    with pytest.raises(SchemaValidationError):
        validate_data("block_ir", bad_ir)

    bad_ast = {
        "version": "book-ast-v2",
        "book_id": "demo",
        "collection": "general-heritage",
        "edition_tier": "community",
        "metadata": {},
        "sections": [
            {
                "section_id": "sec-01",
                "slug": "01-ch",
                "kind": "chapter",
                "title": "Ch",
                "start_page": 1,
                "end_page": 1,
                "nodes": [
                    {
                        "kind": "paragraph",
                        "block_ids": ["p0001-b0001"],
                        "page_number": 1,
                        "end_page": 1,
                        "printed_folio": "1",
                        "tagged_text": "Hello",
                        "margin_notes": [],
                        "unknown_key": True,
                    }
                ],
                "footnotes": [],
            }
        ],
        "tables_index": [],
        "figures_index": [],
        "quality_summary": {},
    }
    with pytest.raises(SchemaValidationError):
        validate_data("book_ast", bad_ast)

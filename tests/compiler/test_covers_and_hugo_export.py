from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml
from PIL import Image

from akshara.compiler.collection_portal import build_library_portals
from akshara.compiler.covers import (
    COVER_ARCHETYPES,
    generate_cover_assets,
    generate_series_cover_assets,
    resolve_cover_archetype,
)
from akshara.compiler.render_hugo import dump_hugo_frontmatter_md, render_hugo_edition
from akshara.compiler.reading_edition import build_reading_edition
from akshara.compiler.render_onepage import render_onepage_html
from akshara.compiler.render_print_and_data import render_scholarly_markdown
from akshara.compiler.render_web import render_web_edition
from akshara.core.config import BookConfig, RepoPaths
from akshara.validation.compiled_edition import validate_compiled_edition


def _parse_hugo_frontmatter(md_text: str) -> tuple[dict[str, Any], str]:
    assert md_text.startswith("---\n")
    parts = md_text.split("\n---\n", 1)
    assert len(parts) == 2
    fm = yaml.safe_load(parts[0][4:])
    assert isinstance(fm, dict)
    return fm, parts[1]


def _make_sample_ast(book_id: str = "sample-ledger-work") -> dict[str, Any]:
    return {
        "version": "book-ast-v2",
        "book_id": book_id,
        "run_id": "run-test-001",
        "collection": "economic-history",
        "edition_tier": "machine",
        "metadata": {
            "title": "Trade and Revenue of the Coromandel",
            "subtitle": "From Port Ledgers & Factory Records",
            "authors": ["Alice Historian"],
            "publication_year": 1912,
            "imprint": "Madras: Archival Press",
            "language": "en",
            "declared_scripts": ["Latn", "Deva"],
            "archive_id": "coromandelledger00hist",
            "collection_title": "Economic History of India",
            "cover_archetype": "",
            "cover_palette": "",
            "period_covered": "1650–1750",
            "regions": ["South India"],
            "subjects": ["Economic history", "Maritime trade"],
            "page_count": 4,
            "source_pdf": "/home/alice/private/scans/coromandel.pdf",
        },
        "sections": [
            {
                "section_id": "sec-01",
                "slug": "chapter-01-ports",
                "kind": "chapter",
                "title": "Chapter I: Ports and Custom Houses",
                "start_page": 1,
                "end_page": 3,
                "printed_start_folio": "1",
                "footnotes": [
                    {
                        "note_id": "sec-01-fn-001",
                        "label": "1",
                        "page_number": 1,
                        "end_page": 1,
                        "printed_folio": "1",
                        "tagged_text": "See the Fort St. George consultation of 1684 at /home/alice/notes/ref.txt.",
                    },
                    {
                        "note_id": "sec-01-fn-002",
                        "label": "2",
                        "page_number": 3,
                        "end_page": 3,
                        "printed_folio": "3",
                        "tagged_text": "Converted from Pagodas at 8s. per piece.",
                    },
                ],
                "nodes": [
                    {"kind": "page_anchor", "page_number": 1, "printed_folio": "1"},
                    {
                        "kind": "heading",
                        "block_id": "p1-b1",
                        "page_number": 1,
                        "level": 2,
                        "tagged_text": "Masulipatam Factory",
                        "margin_notes": [
                            {"page_number": 1, "role": "gloss", "tagged_text": "Heading gloss on Masulipatam."}
                        ],
                    },
                    {
                        "kind": "epigraph",
                        "block_id": "p1-b2",
                        "page_number": 1,
                        "tagged_text": "Ships from Surat,\nAnchored before monsoon.",
                        "margin_notes": [{"page_number": 1, "role": "date", "tagged_text": "1684 CE"}],
                    },
                    {
                        "kind": "paragraph",
                        "block_ids": ["p1-b3"],
                        "page_number": 1,
                        "end_page": 1,
                        "printed_folio": "1",
                        "tagged_text": (
                            "Customs rose sharply in the autumn season<sup>[[NOTE:sec-01-fn-001:1:1]]</sup> "
                            "according to bare note reference[[NOTE:sec-01-fn-002:1:2]]."
                        ),
                        "margin_notes": [{"page_number": 1, "role": "gloss", "tagged_text": "Customs ledger entry."}],
                    },
                    {
                        "kind": "verse",
                        "block_id": "p1-b4",
                        "page_number": 1,
                        "tagged_text": "Line one of chronicle,\nLine two of chronicle.",
                        "margin_notes": [{"page_number": 1, "role": "gloss", "tagged_text": "Verse gloss."}],
                    },
                    {
                        "kind": "list_item",
                        "block_ids": ["p1-b5"],
                        "page_number": 1,
                        "end_page": 1,
                        "printed_folio": "1",
                        "tagged_text": "Calicoes exported north",
                        "margin_notes": [{"page_number": 1, "role": "gloss", "tagged_text": "List gloss."}],
                    },
                    {
                        "kind": "margin_note",
                        "block_id": "p1-b6",
                        "page_number": 1,
                        "role": "gloss",
                        "tagged_text": "Standalone marginalia.",
                    },
                    {
                        "kind": "missing_page_banner",
                        "page_number": 2,
                        "printed_folio": "2",
                        "message": "Missing leaf in scan",
                    },
                    {"kind": "page_anchor", "page_number": 3, "printed_folio": "3"},
                    {
                        "kind": "figure",
                        "figure_id": "fig-001",
                        "block_id": "p3-b1",
                        "page_number": 3,
                        "printed_folio": "3",
                        "alt_text": "Harbour sketch",
                        "caption_tagged": "Plate I: Coromandel Anchorage.",
                        "image_src": "figures/fig-001.png",
                        "margin_notes": [{"page_number": 3, "role": "gloss", "tagged_text": "Figure margin gloss."}],
                    },
                    {
                        "kind": "table",
                        "table_id": "tbl-001",
                        "caption_tagged": "Table 1: Port Receipts",
                        "start_page": 3,
                        "end_page": 3,
                        "column_count": 2,
                        "margin_notes": [{"page_number": 3, "role": "gloss", "tagged_text": "Table margin gloss."}],
                        "header_rows": [
                            {
                                "role": "header",
                                "cells": [
                                    {"tagged_text": "Port", "colspan": 1, "rowspan": 1, "align": "left"},
                                    {"tagged_text": "Receipts", "colspan": 1, "rowspan": 1, "align": "right"},
                                ],
                            }
                        ],
                        "body_rows": [
                            {
                                "role": "data",
                                "cells": [
                                    {"tagged_text": "Madras", "colspan": 1, "rowspan": 1, "align": "left"},
                                    {"tagged_text": "1,200", "colspan": 1, "rowspan": 1, "align": "right"},
                                ],
                            }
                        ],
                    },
                ],
            },
            {
                "section_id": "sec-02",
                "slug": "index",
                "kind": "index",
                "title": "Index",
                "start_page": 4,
                "end_page": 4,
                "printed_start_folio": "4",
                "footnotes": [],
                "nodes": [
                    {"kind": "page_anchor", "page_number": 4, "printed_folio": "4"},
                    {
                        "kind": "index_entry",
                        "block_id": "p4-b1",
                        "page_number": 4,
                        "printed_folio": "4",
                        "tagged_text": "Masulipatam, 1, 3.\nCalicoes, 3.",
                    },
                ],
            },
        ],
        "tables_index": [{"table_id": "tbl-001", "caption": "Table 1: Port Receipts"}],
        "figures_index": [{"figure_id": "fig-001", "caption": "Plate I: Coromandel Anchorage."}],
        "quality_summary": {
            "readiness": {
                "eligible_tier": "community",
                "community_edition_ready": True,
                "machine_checked_ready": False,
                "source_certified_ready": False,
                "critical_blockers": 0,
                "open_hotspots": 0,
                "extracted_page_count": 3,
                "p1_proofed_page_count": 0,
                "reread_page_count": 1,
                "machine_reread_page_count": 1,
                "human_verified_page_count": 0,
                "two_person_verified_page_count": 0,
                "unevidenced_stamp_count": 0,
                "stale_proof_page_count": 0,
                "provenance_statement": "Automated reading; 1 page re-read against scan.",
            },
            "validation_summary": {"critical": 0, "review": 0, "informational": 0, "total": 0},
        },
    }


def test_book_config_cover_archetype_roundtrip(tmp_path: Path) -> None:
    repo = RepoPaths.from_root(tmp_path)
    cfg = BookConfig(
        book_id="sample-coinage",
        title="Indian Currency",
        authors=["John Economist"],
        cover_archetype="currency_and_finance",
    )
    toml_path = cfg.save(repo)
    assert 'cover_archetype = "currency_and_finance"' in toml_path.read_text(encoding="utf-8")

    loaded = BookConfig.load("sample-coinage", paths=repo)
    assert loaded.cover_archetype == "currency_and_finance"

    plain_cfg = BookConfig(book_id="sample-plain", title="Plain Title", authors=["Author"])
    plain_path = plain_cfg.save(repo)
    assert "cover_archetype" not in plain_path.read_text(encoding="utf-8")


def test_resolve_cover_archetype_covers_all_8_and_override() -> None:
    for arch in COVER_ARCHETYPES:
        assert resolve_cover_archetype("unrelated-book-id", {"cover_archetype": arch}) == arch

    cases = [
        (
            "east-india-voyages",
            "The English Factories in India and Maritime Shipping",
            ["factory_records"],
            "maritime_company_records",
        ),
        (
            "akbar-chronicle",
            "History of the Mughal Court and Royal Dynasties",
            ["imperial history"],
            "court_and_chronicle",
        ),
        (
            "bengal-gazetteer",
            "Statistical Survey and District Gazetteer of Bengal",
            ["gazetteer", "census"],
            "survey_and_gazetteer",
        ),
        (
            "letters-and-speeches",
            "Collected Correspondence, Letters and Speeches",
            ["correspondence"],
            "epistolary_and_speeches",
        ),
        (
            "rupee-exchange",
            "Essays on Indian Currency, Silver Coinage and Exchange Finance",
            ["currency", "banking"],
            "currency_and_finance",
        ),
        (
            "sanskrit-kavya",
            "Studies in Classical Sanskrit Grammar & Philology",
            ["sanskrit", "vedas"],
            "classical_and_philological",
        ),
        (
            "madras-villages",
            "Peasant Caste and Village Communities of Bengal",
            ["village life", "agriculture"],
            "village_and_society",
        ),
        (
            "economic-history-survey",
            "Economic History: Land Revenue & Trade Economy",
            ["economic history", "revenue"],
            "political_economy_ledger",
        ),
    ]
    seen: set[str] = set()
    for bid, title, subjects, expected in cases:
        resolved = resolve_cover_archetype(bid, {"title": title, "subjects": subjects})
        assert resolved == expected
        seen.add(resolved)
    assert seen == set(COVER_ARCHETYPES.keys())


def test_generate_cover_assets_and_series_cover_assets(tmp_path: Path) -> None:
    svg_path = tmp_path / "sample.svg"
    webp_path = tmp_path / "sample.webp"
    png_path = tmp_path / "sample.png"

    info = generate_cover_assets(
        book_id="sample-ledger-work",
        title="Trade and Revenue",
        author="Alice Historian",
        year=1912,
        edition_tier="machine",
        collection_title="Economic History of India",
        subtitle="Port Ledgers",
        metadata={"subjects": ["Economic history"], "cover_archetype": "political_economy_ledger"},
        out_svg=svg_path,
        out_webp=webp_path,
        out_png=png_path,
    )
    assert info["archetype"] == "political_economy_ledger"
    assert svg_path.read_text(encoding="utf-8").lstrip().startswith("<svg")
    with Image.open(webp_path) as im_webp:
        assert im_webp.size == (800, 1200)
    with Image.open(png_path) as im_png:
        assert im_png.size == (1000, 1500)

    ast_doc = _make_sample_ast()
    series_svg = tmp_path / "series.svg"
    series_webp = tmp_path / "series.webp"
    s_info = generate_series_cover_assets(ast_doc, series_svg, out_webp=series_webp)
    assert s_info["archetype"] in COVER_ARCHETYPES
    assert "<svg" in series_svg.read_text(encoding="utf-8")
    assert series_webp.exists()


def test_dump_yaml_lines_roundtrip_nested_structures() -> None:
    payload = {
        "title": 'Work: "First" & Second',
        "tags": ["history", "trade:port"],
        "empty_dict": {},
        "empty_list": [],
        "tables_list": [
            {
                "id": "tbl-001",
                "headers": ["Port", "Amount"],
                "meta": {"page": 3, "empty": {}, "notes": ["a", "b"]},
                "blank": [],
            },
            {},
        ],
        "cascade": {"type": "chapters"},
        "editorial_note_markdown": "Line one: detail\n\nLine two.",
    }
    dumped = dump_hugo_frontmatter_md(payload, "Body text.")
    parsed, body = _parse_hugo_frontmatter(dumped)
    assert parsed == payload
    assert body.strip() == "Body text."


def test_render_hugo_edition_full_feature_surface(tmp_path: Path) -> None:
    ast_doc = _make_sample_ast()
    tables_manifest = {
        "version": "tables-dataset-v2",
        "tables": [
            {
                "table_id": "tbl-001",
                "title": "Table 1: Port Receipts",
                "page_range": "3",
                "columns": ["Port", "Receipts"],
                "row_count": 1,
                "csv_file": "tables/tbl-001.csv",
                "tidy_csv_file": "tables/tbl-001.tidy.csv",
            }
        ],
    }
    figs_src = tmp_path / "src_figures"
    figs_src.mkdir()
    Image.new("RGB", (32, 32), (180, 120, 60)).save(figs_src / "fig-001.png")

    hugo_dir = tmp_path / "web" / "hugo"
    res = render_hugo_edition(
        ast_doc,
        hugo_dir,
        rubric_report={"total_score": 92.5, "gates": {"passed": True}},
        editorial_note_md="Compiled cleanly from /home/alice/raw/scan.pdf.\n",
        tables_manifest=tables_manifest,
        figures_dir=figs_src,
        edition_date="2026-11-20",
    )

    assert (hugo_dir / "_index.md").is_file()
    assert (hugo_dir / "hugo_manifest.json").is_file()
    assert res["chapter_count"] == 2

    index_fm, index_body = _parse_hugo_frontmatter((hugo_dir / "_index.md").read_text(encoding="utf-8"))
    assert index_fm["proofing_url"] == "https://proof.akshara.ink/#book/sample-ledger-work"
    assert index_fm["cascade"] == {"type": "chapters"}
    assert index_fm["figures_count"] == 1
    assert "/home/" not in (hugo_dir / "_index.md").read_text(encoding="utf-8")
    assert "tables/tbl-001.csv" in json.dumps(index_fm["tables_list"])
    assert index_body.strip()

    ch1_path = next((hugo_dir / "chapters").glob("01-*.md"))
    ch1_raw = ch1_path.read_text(encoding="utf-8")
    ch1_fm, ch1_body = _parse_hugo_frontmatter(ch1_raw)
    assert ch1_fm["book_id"] == "sample-ledger-work"
    assert ch1_fm["section_kind"] == "chapter"
    assert "/home/" not in ch1_raw
    assert 'id="page-1"' in ch1_body
    assert 'class="folio-trigger"' in ch1_body
    assert "Heading gloss on Masulipatam." in ch1_body
    assert "1684 CE" in ch1_body
    assert "Customs ledger entry." in ch1_body
    assert "Verse gloss." in ch1_body
    assert "List gloss." in ch1_body
    assert "Standalone marginalia." in ch1_body
    assert "Figure margin gloss." in ch1_body
    assert "Table margin gloss." in ch1_body
    assert "Ships from Surat,<br>" in ch1_body
    assert '<span class="line">Line one of chronicle,</span><br>' in ch1_body
    assert 'data-fn-target="sec-01-fn-001"' in ch1_body
    assert 'data-fn-target="sec-01-fn-002"' in ch1_body
    assert "https://proof.akshara.ink/#desk/sample-ledger-work/2" in ch1_body
    assert "../https://" not in ch1_body
    assert 'class="table-toolbar"' in ch1_body
    assert "/downloads/sample-ledger-work/datasets/tables/tbl-001.csv" in ch1_body

    idx_path = next((hugo_dir / "chapters").glob("02-*.md"))
    idx_raw = idx_path.read_text(encoding="utf-8")
    assert "/books/sample-ledger-work/chapters/01-chapter-01-ports/#page-1" in idx_raw
    assert "/books/sample-ledger-work/chapters/01-chapter-01-ports/#page-3" in idx_raw
    assert "Masulipatam" in idx_raw and "Calicoes" in idx_raw

    manifest = json.loads((hugo_dir / "hugo_manifest.json").read_text(encoding="utf-8"))
    assert manifest["book_id"] == "sample-ledger-work"
    assert manifest["figures_count"] == 1
    assert manifest["rubric_score"] == 92.5


def test_render_web_edition_missing_page_banner_and_render_hugo_flag(tmp_path: Path) -> None:
    ast_doc = _make_sample_ast()
    web_dir = tmp_path / "web"
    render_web_edition(ast_doc, web_dir, render_hugo=False)
    assert not (web_dir / "hugo").exists()
    ch1_html = (web_dir / "chapters" / "chapter-01-ports.html").read_text(encoding="utf-8")
    assert "https://proof.akshara.ink/#desk/sample-ledger-work/2" in ch1_html
    assert "../https://" not in ch1_html


def test_validate_compiled_edition_hugo_pass_and_failure_cases(tmp_path: Path) -> None:
    ast_doc = _make_sample_ast()
    ed_root = tmp_path / "edition"
    (ed_root / "figures").mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (16, 16), (0, 0, 0)).save(ed_root / "figures" / "fig-001.png")
    (ed_root / "EDITORIAL_NOTE.md").write_text("# Editorial Note\n", encoding="utf-8")
    (ed_root / "book_ast.json").write_text(json.dumps(ast_doc), encoding="utf-8")
    render_scholarly_markdown(ast_doc, ed_root / "markdown" / "sample-ledger-work.md")
    render_onepage_html(build_reading_edition(ast_doc), ed_root / "html" / "sample-ledger-work.html")
    render_web_edition(
        ast_doc,
        ed_root / "web",
        has_pdf=False,
        has_datasets=False,
        has_epub=False,
        has_ast_json=False,
        render_hugo=False,
    )
    render_hugo_edition(ast_doc, ed_root / "web" / "hugo")

    ok_res = validate_compiled_edition(ed_root, check_epub=False, check_datasets=False)
    assert ok_res["ok"], ok_res["errors"]

    ch1_path = next((ed_root / "web" / "hugo" / "chapters").glob("01-*.md"))
    orig_ch1 = ch1_path.read_text(encoding="utf-8")

    # 1. Dropped footnote callout
    ch1_path.write_text(orig_ch1.replace('data-fn-target="sec-01-fn-002"', ""), encoding="utf-8")
    dropped = validate_compiled_edition(ed_root, check_epub=False, check_datasets=False)
    assert not dropped["ok"]
    assert any(e["surface"] == "hugo" and "Dropped BookAST footnote callout" in e["message"] for e in dropped["errors"])

    # 2. Duplicate HTML id
    ch1_path.write_text(orig_ch1 + '\n<span id="page-1">dup</span>\n', encoding="utf-8")
    dup = validate_compiled_edition(ed_root, check_epub=False, check_datasets=False)
    assert not dup["ok"]
    assert any(e["surface"] == "hugo" and e["code"] == "duplicate_html_id" for e in dup["errors"])

    # 3. Leaked /home/ path
    ch1_path.write_text(orig_ch1 + "\n/home/bob/leak.txt\n", encoding="utf-8")
    leak = validate_compiled_edition(ed_root, check_epub=False, check_datasets=False)
    assert not leak["ok"]
    assert any(e["surface"] == "hugo" and e["code"] == "leaked_local_path" for e in leak["errors"])


def test_hugo_three_digit_slug_not_double_prefixed_and_prunes_orphans(tmp_path: Path) -> None:
    ast_doc = _make_sample_ast()
    ast_doc["sections"][0]["slug"] = "114-agreement-sample"
    ast_doc["sections"][1]["slug"] = "115-index-sample"
    hugo_dir = tmp_path / "hugo"
    (hugo_dir / "chapters").mkdir(parents=True)
    orphan = hugo_dir / "chapters" / "114-114-agreement-sample.md"
    orphan.write_text("stale", encoding="utf-8")

    render_hugo_edition(ast_doc, hugo_dir)
    assert (hugo_dir / "chapters" / "114-agreement-sample.md").is_file()
    assert (hugo_dir / "chapters" / "115-index-sample.md").is_file()
    assert not orphan.exists()


def test_midpage_section_emits_start_page_anchor_in_hugo_and_web(tmp_path: Path) -> None:
    ast_doc = _make_sample_ast()
    ast_doc["sections"].append(
        {
            "section_id": "sec-03",
            "slug": "appendix-midpage",
            "kind": "appendix",
            "title": "Appendix A",
            "start_page": 7,
            "end_page": 7,
            "printed_start_folio": "7",
            "footnotes": [],
            "nodes": [
                {
                    "kind": "table",
                    "table_id": "tbl-009",
                    "caption_tagged": "Table 9",
                    "start_page": 7,
                    "end_page": 7,
                    "column_count": 1,
                    "margin_notes": [],
                    "header_rows": [],
                    "body_rows": [
                        {
                            "role": "data",
                            "cells": [{"tagged_text": "Row 1", "colspan": 1, "rowspan": 1, "align": "left"}],
                        }
                    ],
                }
            ],
        }
    )

    hugo_dir = tmp_path / "hugo"
    render_hugo_edition(ast_doc, hugo_dir)
    hugo_app = (hugo_dir / "chapters" / "03-appendix-midpage.md").read_text(encoding="utf-8")
    assert hugo_app.count('id="page-7"') == 1

    web_dir = tmp_path / "web"
    render_web_edition(ast_doc, web_dir, render_hugo=False)
    web_app = (web_dir / "chapters" / "appendix-midpage.html").read_text(encoding="utf-8")
    assert web_app.count('id="page-7"') == 1


def test_collection_portal_atlas_omits_null_tidy_csv_url(tmp_path: Path) -> None:
    repo = RepoPaths.from_root(tmp_path)
    ast_doc = _make_sample_ast("sample-null-tidy")
    ed_dir = repo.library_dir / "economic-history" / "sample-null-tidy"
    (ed_dir / "datasets" / "tables").mkdir(parents=True, exist_ok=True)
    (ed_dir / "datasets" / "tables" / "tbl-001.csv").write_text("Port,Receipts\nMadras,1200\n", encoding="utf-8")
    (ed_dir / "book_ast.json").write_text(json.dumps(ast_doc), encoding="utf-8")
    (ed_dir / "rubric_score.json").write_text(json.dumps({"total_score": 90.0}), encoding="utf-8")
    (ed_dir / "edition_manifest.json").write_text(
        json.dumps(
            {
                "book_id": "sample-null-tidy",
                "collection": "economic-history",
                "edition_tier": "community",
                "rubric_score": 90.0,
            }
        ),
        encoding="utf-8",
    )
    (ed_dir / "datasets" / "tables_manifest.json").write_text(
        json.dumps(
            {
                "version": "tables-dataset-v2",
                "tables": [
                    {
                        "table_id": "tbl-001",
                        "caption": "Table 1",
                        "section_id": "sec-01",
                        "start_page": 3,
                        "end_page": 3,
                        "printed_folio": "3",
                        "column_count": 2,
                        "row_count": 1,
                        "tidy_observation_count": 0,
                        "csv_file": "tables/tbl-001.csv",
                        "tidy_csv_file": None,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    build_library_portals(collection_slug="economic-history", paths=repo)
    atlas = json.loads((repo.library_dir / "economic-history" / "tables_atlas.json").read_text(encoding="utf-8"))
    assert len(atlas["tables"]) == 1
    entry = atlas["tables"][0]
    assert entry["diplomatic_csv_url"] == "sample-null-tidy/datasets/tables/tbl-001.csv"
    assert entry["tidy_csv_url"] == ""
    assert "datasets/None" not in json.dumps(atlas)


def test_index_folio_linkifier_colons_spans_continuations_and_printed_end_folio(tmp_path: Path) -> None:
    from akshara.compiler.book_ast import build_book_ast
    from akshara.compiler.render_hugo import (
        index_line_continues_locators,
        linkify_index_folios_html,
    )
    from akshara.core.config import BookConfig

    assert index_line_continues_locators("Mutiny of 1857:") is True
    assert index_line_continues_locators("Akbar, 12.") is False
    assert index_line_continues_locators("See vol.") is True

    targets = {"12": ("chap-1", 12), "14": ("chap-1", 14), "21": ("index", 3), "1857": ("chap-2", 99)}

    def build_href(slug: str, p: int) -> str:
        return f"../chapters/{slug}.html#page-{p}"

    assert linkify_index_folios_html("Mutiny of 1857: 12, 14.", folio_targets=targets, build_href=build_href) == (
        'Mutiny of 1857: <a class="index-folio-link" href="../chapters/chap-1.html#page-12">12</a>, '
        '<a class="index-folio-link" href="../chapters/chap-1.html#page-14">14</a>.'
    )
    assert linkify_index_folios_html(
        "12, 14.", folio_targets=targets, build_href=build_href, allow_leading_locator=True
    ) == (
        '<a class="index-folio-link" href="../chapters/chap-1.html#page-12">12</a>, '
        '<a class="index-folio-link" href="../chapters/chap-1.html#page-14">14</a>.'
    )

    span_turn = linkify_index_folios_html(
        'Akbar, <span class="folio-turn" id="page-3">[p. 21]</span> 12, 14.',
        folio_targets=targets,
        build_href=build_href,
    )
    assert (
        '<span class="folio-turn" id="page-3">[p. 21]</span> <a class="index-folio-link" href="../chapters/chap-1.html#page-12">12</a>'
        in span_turn
    )
    assert "[p. <a" not in span_turn

    span_trig = linkify_index_folios_html(
        'Akbar, <span class="folio-trigger">[p. 21]</span> 12.',
        folio_targets=targets,
        build_href=build_href,
    )
    assert (
        '<span class="folio-trigger">[p. 21]</span> <a class="index-folio-link" href="../chapters/chap-1.html#page-12">12</a>.'
        in span_trig
    )

    btn_trig = linkify_index_folios_html(
        'Akbar, <button class="folio-trigger">[p. 21]</button> 12.',
        folio_targets=targets,
        build_href=build_href,
    )
    assert (
        '<button class="folio-trigger">[p. 21]</button> <a class="index-folio-link" href="../chapters/chap-1.html#page-12">12</a>.'
        in btn_trig
    )

    # Never falsely link capital Roman headwords or standalone year headwords
    headwords = "Akbar I., IV. Emperor, 1857 campaign."
    assert linkify_index_folios_html(headwords, folio_targets=targets, build_href=build_href) == headwords

    # End-to-end Web & Hugo rendering with multi-page chapter, cross-page stitched index entry, and PP. kicker
    cfg = BookConfig(
        book_id="test-idx",
        title="Test Index",
        authors=["A. Author"],
        publication_year=1900,
        collection="indian-economic-history",
    )
    env = {
        "version": "block-ir-v2",
        "book_id": "test-idx",
        "run_id": "r1",
        "source_pdf_sha256": "a" * 64,
        "page_count": 3,
        "pages": [
            {
                "page_number": 1,
                "status": "extracted",
                "printed_folio": "12",
                "page_orientation": "upright",
                "source_page_sha256": "1" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 2,
                "status": "extracted",
                "printed_folio": "20",
                "page_orientation": "upright",
                "source_page_sha256": "2" * 64,
                "warning_codes": [],
            },
            {
                "page_number": 3,
                "status": "extracted",
                "printed_folio": "21",
                "page_orientation": "upright",
                "source_page_sha256": "3" * 64,
                "warning_codes": [],
            },
        ],
        "blocks": [
            {
                "block_id": "p1b1",
                "page_number": 1,
                "reading_order": 1,
                "type": "heading",
                "plain_text": "Chapter I",
                "tagged_text": "Chapter I",
                "style_spans": [],
                "bbox": [50, 50, 900, 100],
            },
            {
                "block_id": "p1b2",
                "page_number": 1,
                "reading_order": 2,
                "type": "body",
                "plain_text": "Body prose.",
                "tagged_text": "Body prose.",
                "style_spans": [],
                "bbox": [50, 120, 900, 200],
            },
            {
                "block_id": "p2b1",
                "page_number": 2,
                "reading_order": 1,
                "type": "heading",
                "plain_text": "Index",
                "tagged_text": "Index",
                "style_spans": [],
                "bbox": [50, 50, 900, 100],
            },
            {
                "block_id": "p2b2",
                "page_number": 2,
                "reading_order": 2,
                "type": "index_entry",
                "plain_text": "Akbar, 12;",
                "tagged_text": "Akbar, 12;",
                "style_spans": [],
                "bbox": [50, 120, 450, 160],
            },
            {
                "block_id": "p3b1",
                "page_number": 3,
                "reading_order": 1,
                "type": "index_entry",
                "plain_text": "12.",
                "tagged_text": "12.",
                "style_spans": [],
                "bbox": [50, 120, 450, 160],
            },
            {
                "block_id": "p3b2",
                "page_number": 3,
                "reading_order": 2,
                "type": "index_entry",
                "plain_text": "Mutiny of 1857: 12,\n12.",
                "tagged_text": "Mutiny of 1857: 12,\n12.",
                "style_spans": [],
                "bbox": [50, 210, 450, 250],
            },
        ],
    }
    ast_doc = build_book_ast(cfg, env)
    web_dir = tmp_path / "web"
    render_web_edition(ast_doc, web_dir, render_hugo=True)

    web_chap = (web_dir / "chapters" / "01-chapter-i.html").read_text(encoding="utf-8")
    web_idx = (web_dir / "chapters" / "02-index.html").read_text(encoding="utf-8")
    assert '<p class="imprint-kicker">CHAPTER · P. 12</p>' in web_chap
    assert '<p class="imprint-kicker">BACKMATTER · PP. 20–21</p>' in web_idx
    assert "FOLIOS" not in web_chap and "FOLIOS" not in web_idx
    assert (
        'Akbar, <a class="index-folio-link" href="01-chapter-i.html#page-1">12</a>; '
        '<span class="folio-turn" id="page-3">[p. 21]</span> '
        '<a class="index-folio-link" href="01-chapter-i.html#page-1">12</a>.'
    ) in web_idx
    assert (
        'Mutiny of 1857: <a class="index-folio-link" href="01-chapter-i.html#page-1">12</a>,<br>'
        '<a class="index-folio-link" href="01-chapter-i.html#page-1">12</a>.'
    ) in web_idx

    hugo_chap = (web_dir / "hugo" / "chapters" / "01-chapter-i.md").read_text(encoding="utf-8")
    hugo_idx = (web_dir / "hugo" / "chapters" / "02-index.md").read_text(encoding="utf-8")
    assert 'printed_end_folio: "12"' in hugo_chap
    assert 'printed_end_folio: "21"' in hugo_idx
    assert (
        'Akbar, <a class="index-folio-link" href="/books/test-idx/chapters/01-chapter-i/#page-1">12</a>; '
        '<span class="folio-turn" id="page-3">[p. 21]</span> '
        '<a class="index-folio-link" href="/books/test-idx/chapters/01-chapter-i/#page-1">12</a>.'
    ) in hugo_idx
    assert (
        'Mutiny of 1857: <a class="index-folio-link" href="/books/test-idx/chapters/01-chapter-i/#page-1">12</a>,<br>'
        '<a class="index-folio-link" href="/books/test-idx/chapters/01-chapter-i/#page-1">12</a>.'
    ) in hugo_idx


def test_d48_linkify_index_folios_skips_historical_era_dates() -> None:
    from akshara.compiler.render_hugo import linkify_index_folios_html

    targets = {"12": ("01-ch", 1), "21": ("02-ch", 2), "232": ("03-ch", 3), "326": ("04-ch", 4)}
    sample_1 = 'Asoka (269–232 <span class="sc">b. c.</span>), 12; Alexander (B.C. 326-325), 21.'
    out_1 = linkify_index_folios_html(sample_1, folio_targets=targets, build_href=lambda s, p: f"{s}.html#page-{p}")
    assert ">232<" not in out_1
    assert ">326<" not in out_1
    assert '<a class="index-folio-link" href="01-ch.html#page-1">12</a>' in out_1
    assert '<a class="index-folio-link" href="02-ch.html#page-2">21</a>' in out_1

    sample_2 = "232 B.C., 12; reign (A.D. 12–21), 21."
    out_2 = linkify_index_folios_html(
        sample_2,
        folio_targets=targets,
        build_href=lambda s, p: f"{s}.html#page-{p}",
        allow_leading_locator=True,
    )
    assert out_2.startswith("232 B.C., ")
    assert "(A.D. 12–21)" in out_2
    assert out_2.count('class="index-folio-link"') == 2

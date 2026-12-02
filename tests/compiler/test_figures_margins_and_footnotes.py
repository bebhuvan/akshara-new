"""Compiler tests for figures, printers ornaments, running-header suppression, and cross-page footnotes."""

from __future__ import annotations

from pathlib import Path

from akshara.compiler.book_ast import build_book_ast
from akshara.compiler.margin_notes import map_margin_notes
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.extraction.line_wraps import resolve_book_line_wraps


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
    from akshara.core.schema import validate_data
    from akshara.extraction.line_wraps import resolve_book_line_wraps
    from akshara.proofing.corrections import apply_book_corrections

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

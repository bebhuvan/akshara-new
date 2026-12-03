"""Tests for BookAST block_id conservation (F2.1), index locator linking (F2.3), drop-caps, seams, and suspect detectors (F2.4/F2.5)."""

from __future__ import annotations

from typing import Any

from akshara.compiler.book_ast import BookAssemblyInputs, compile_book_ast
from akshara.compiler.dropcaps import apply_page_ornamental_dropcaps
from akshara.compiler.index_links import linkify_index_entry_lines, linkify_index_folios_html
from akshara.compiler.page_furniture import (
    is_bare_column_head,
    pull_back_preceding_part_divider,
    rebalance_orphan_boundary_margins,
)
from akshara.compiler.plate_figures import plan_plate_leaf_captions
from akshara.compiler.prose_seams import (
    can_join_open_paragraph,
    is_syntactic_prose_continuation,
    select_page_lead_block,
)
from akshara.compiler.section_notes import strip_leading_note_marker
from akshara.core.config import BookConfig, CollectionConfig
from akshara.core.schema import validate_data
from akshara.validation.assembly_integrity import (
    CONTENT_BLOCK_TYPES,
    find_blocks_published_twice,
    find_content_blocks_missing_from_ast,
    find_headless_dropcaps,
    find_page_turn_catchwords,
    find_prose_below_footnotes,
    find_running_quote_tears,
    find_severed_paragraphs,
)


def _demo_book_and_collection() -> tuple[BookConfig, CollectionConfig]:
    book = BookConfig(
        book_id="demo-assembly-book",
        collection="demo-collection",
        title="Demo Assembly Book",
        authors=["Demo Author"],
        publication_year=1900,
        language="en",
        declared_scripts=["Latin"],
        active_run_id="demo-run-v1",
    )
    collection = CollectionConfig(
        slug="demo-collection",
        title="Demo Collection",
    )
    return book, collection


def _compile_blocks(
    blocks: list[dict[str, Any]],
    *,
    page_count: int,
    manual_sections: list[dict[str, Any]] | None = None,
    continuation_decisions: dict[str, Any] | None = None,
) -> dict[str, Any]:
    book, collection = _demo_book_and_collection()
    pages = [
        {
            "page_number": p,
            "printed_folio": str(p),
            "status": "ok",
            "width_px": 1000,
            "height_px": 1400,
            "source_page_sha256": f"{p:064x}",
        }
        for p in range(1, page_count + 1)
    ]
    envelope = {
        "schema_version": "ir-v1",
        "book_id": book.book_id,
        "run_id": "demo-run-v1",
        "page_count": page_count,
        "pages": pages,
        "blocks": blocks,
    }
    return compile_book_ast(
        BookAssemblyInputs(
            book=book,
            collection=collection,
            envelope=envelope,
            corrected_blocks=blocks,
            corrections_report={"applied_count": 0, "unmatched_count": 0},
            manual_sections=manual_sections,
            continuation_decisions=continuation_decisions,
        )
    )


def _blk(
    block_id: str,
    page_number: int,
    reading_order: int,
    btype: str,
    text: str,
    *,
    bbox: list[int] | None = None,
    tagged_text: str | None = None,
    cells: list[dict[str, Any]] | None = None,
    note_label: str | None = None,
    continues_from_prev: bool = False,
    continues_to_next: bool = False,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "block_id": block_id,
        "page_number": page_number,
        "reading_order": reading_order,
        "type": btype,
        "bbox": bbox or [100, 100 + reading_order * 40, 900, 130 + reading_order * 40],
        "plain_text": text,
        "tagged_text": tagged_text if tagged_text is not None else text,
        "style_spans": [],
        "continues_from_prev": continues_from_prev,
        "continues_to_next": continues_to_next,
    }
    if cells is not None:
        out["cells"] = cells
    if note_label is not None:
        out["note_label"] = note_label
    return out


def test_index_entry_continuation_records_source_block_ids_without_double_publish() -> None:
    blocks = [
        _blk("p0001-b0001", 1, 1, "heading", "CHAPTER I."),
        _blk("p0001-b0002", 1, 2, "body", "Akbar ruled Northern India with administrative vigour."),
        _blk("p0002-b0001", 2, 1, "heading", "INDEX."),
        _blk("p0002-b0002", 2, 2, "index_entry", "Akbar, administrative reforms of,"),
        _blk("p0002-b0003", 2, 3, "index_entry", "1; revenue policy, 1."),
    ]
    sections = [
        {"title": "Chapter I", "kind": "chapter", "start_page": 1, "end_page": 1},
        {"title": "Index", "kind": "index", "start_page": 2, "end_page": 2},
    ]
    ast_doc = _compile_blocks(blocks, page_count=2, manual_sections=sections)
    validate_data("book_ast", ast_doc)

    idx_nodes = [n for n in ast_doc["sections"][1]["nodes"] if n["kind"] == "index_entry"]
    assert len(idx_nodes) == 1
    assert idx_nodes[0]["block_id"] == "p0002-b0002"
    assert idx_nodes[0]["source_block_ids"] == ["p0002-b0003"]
    assert find_content_blocks_missing_from_ast(ast_doc, blocks) == []
    assert find_blocks_published_twice(ast_doc) == []


def test_discarded_blocks_log_furniture_column_heads_and_duplicate_footnotes() -> None:
    assert is_bare_column_head("A. D. Page")
    assert is_bare_column_head("A.D. - Page")
    assert is_bare_column_head("A. D.")

    blocks = [
        _blk("p0001-b0001", 1, 1, "heading", "CONTENTS."),
        _blk("p0001-b0002", 1, 2, "toc_entry", "Chap. Page"),
        _blk("p0001-b0003", 1, 3, "toc_entry", "A. D. Page"),
        _blk("p0001-b0004", 1, 4, "margin_note", "A. D.", bbox=[80, 120, 140, 145]),
        _blk("p0001-b0005", 1, 5, "toc_entry", "I. Introduction . . . 2"),
        _blk("p0001-b0006", 1, 6, "heading", "PAGE"),
        _blk("p0002-b0001", 2, 1, "heading", "CHAPTER I. INTRODUCTION."),
        {
            **_blk(
                "p0002-b0002",
                2,
                2,
                "table_row",
                "Province1 | Revenue",
                tagged_text="Province<sup>1</sup> | Revenue",
                cells=[
                    {"text": "Province<sup>1</sup>", "colspan": 1, "rowspan": 1},
                    {"text": "Revenue", "colspan": 1, "rowspan": 1},
                ],
            ),
            "table_role": "header",
        },
        _blk(
            "p0002-b0003",
            2,
            3,
            "table_row",
            "Bengal | 100",
            cells=[
                {"text": "Bengal", "colspan": 1, "rowspan": 1},
                {"text": "100", "colspan": 1, "rowspan": 1},
            ],
        ),
        _blk(
            "p0002-b0004",
            2,
            4,
            "footnote",
            "1 See imperial archive.",
            tagged_text="<sup>1</sup> See imperial archive.",
            note_label="1",
            bbox=[100, 800, 900, 830],
        ),
        _blk("p0003-b0001", 3, 1, "heading", "INTRODUCTION.", bbox=[300, 60, 700, 88]),
        {
            **_blk(
                "p0003-b0002",
                3,
                2,
                "table_row",
                "Province1 | Revenue",
                tagged_text="Province<sup>1</sup> | Revenue",
                cells=[
                    {"text": "Province<sup>1</sup>", "colspan": 1, "rowspan": 1},
                    {"text": "Revenue", "colspan": 1, "rowspan": 1},
                ],
            ),
            "table_role": "header",
        },
        _blk(
            "p0003-b0003",
            3,
            3,
            "table_row",
            "Madras | 200",
            cells=[
                {"text": "Madras", "colspan": 1, "rowspan": 1},
                {"text": "200", "colspan": 1, "rowspan": 1},
            ],
        ),
        _blk(
            "p0003-b0004",
            3,
            4,
            "footnote",
            "1 See imperial archive.",
            tagged_text="<sup>1</sup> See imperial archive.",
            note_label="1",
            bbox=[100, 835, 900, 865],
        ),
    ]
    sections = [
        {"title": "Contents", "kind": "toc", "start_page": 1, "end_page": 1},
        {"title": "Introduction", "kind": "chapter", "start_page": 2, "end_page": 3},
    ]
    ast_doc = _compile_blocks(
        blocks,
        page_count=3,
        manual_sections=sections,
        continuation_decisions={
            "0002_0003": {
                "table_continuation": {
                    "continues_table": True,
                    "drop_repeated_header_ids": ["p0003-b0002"],
                }
            }
        },
    )
    validate_data("book_ast", ast_doc)

    assert find_content_blocks_missing_from_ast(ast_doc, blocks) == []
    assert find_blocks_published_twice(ast_doc) == []

    toc_disc = {d["block_id"]: d["reason"] for d in ast_doc["sections"][0]["discarded_blocks"]}
    assert toc_disc["p0001-b0002"] == "column_head"
    assert toc_disc["p0001-b0003"] == "column_head"
    assert toc_disc["p0001-b0004"] == "column_head"
    assert toc_disc["p0001-b0006"] == "column_head"

    ch_disc = {d["block_id"]: d["reason"] for d in ast_doc["sections"][1]["discarded_blocks"]}
    assert ch_disc["p0003-b0001"] == "repeated_section_furniture"
    assert ch_disc["p0003-b0002"] == "repeated_table_header"
    assert ch_disc["p0003-b0004"] == "suppressed_duplicate_footnote"


def test_find_content_blocks_missing_from_ast_catches_short_blocks_and_all_15_types() -> None:
    assert len(CONTENT_BLOCK_TYPES) == 15
    blocks = [
        _blk("p0001-b0001", 1, 1, "body", "Present body text."),
        _blk("p0001-b0002", 1, 2, "caption", "Vol. I."),
        _blk("p0001-b0003", 1, 3, "imprint", "sc."),
        _blk("p0001-b0004", 1, 4, "heading", "PLATE II."),
        _blk("p0001-b0005", 1, 5, "index_entry", "12, 14."),
    ]
    ast_doc = _compile_blocks([blocks[0]], page_count=1)
    missing = find_content_blocks_missing_from_ast(ast_doc, blocks)
    missing_ids = [m["block_id"] for m in missing]
    assert missing_ids == ["p0001-b0002", "p0001-b0003", "p0001-b0004", "p0001-b0005"]


def test_multi_figure_plate_chrome_and_figure_page_margin_note_preserved() -> None:
    blocks = [
        _blk("p0001-b0001", 1, 1, "heading", "CHAPTER I."),
        _blk("p0001-b0002", 1, 2, "body", "Text before multi-figure plate."),
        # Page 2: two-figure plate with top header, locator, per-figure captions, and bottom engraver credit
        _blk("p0002-b0001", 2, 1, "caption", "PLATE II.", bbox=[420, 60, 580, 85]),
        _blk("p0002-b0002", 2, 2, "caption", "Vol. I. p. 39.", bbox=[740, 60, 880, 85]),
        _blk("p0002-b0003", 2, 3, "illustration", "Engraving of plough", bbox=[150, 120, 850, 440]),
        _blk("p0002-b0004", 2, 4, "caption", "Fig. 1. Wooden plough.", bbox=[320, 455, 680, 480]),
        _blk("p0002-b0005", 2, 5, "illustration", "Engraving of harrow", bbox=[150, 520, 850, 820]),
        _blk("p0002-b0006", 2, 6, "caption", "Fig. 2. Iron harrow.", bbox=[320, 835, 680, 860]),
        _blk("p0002-b0007", 2, 7, "imprint", "Warner sc.", bbox=[740, 890, 860, 915]),
        _blk("p0002-b0008", 2, 8, "caption", "[To face p. 1.", bbox=[140, 890, 310, 915]),
        # Page 3: map leaf with headings + illustration + unmapped margin_note locator
        _blk("p0003-b0001", 3, 1, "heading", "MAP OF THE PUNJAB.", bbox=[250, 80, 750, 110]),
        _blk("p0003-b0002", 3, 2, "margin_note", "To face page 402.", bbox=[720, 50, 900, 75]),
        _blk("p0003-b0003", 3, 3, "illustration", "Fold-out map of the Punjab", bbox=[100, 140, 900, 900]),
    ]
    ast_doc = _compile_blocks(blocks, page_count=3)
    validate_data("book_ast", ast_doc)

    assert find_content_blocks_missing_from_ast(ast_doc, blocks) == []
    assert find_blocks_published_twice(ast_doc) == []

    figs = [n for n in ast_doc["sections"][0]["nodes"] if n["kind"] == "figure"]
    assert len(figs) == 3
    p2_caps = " || ".join(str(f.get("caption_tagged") or "") for f in figs[:2])
    assert "PLATE II." in p2_caps
    assert "Vol. I. p. 39." in p2_caps
    assert "Fig. 1. Wooden plough." in p2_caps
    assert "Fig. 2. Iron harrow." in p2_caps
    assert "Warner sc." in p2_caps
    assert "[To face p. 1." in p2_caps
    assert "To face page 402." in str(figs[2].get("caption_tagged") or "")


def test_pull_back_preceding_part_divider_includes_chapter_opening_margin_notes() -> None:
    clean_blocks = [
        _blk("p0001-b0001", 1, 1, "body", "Closing paragraph of Chapter II."),
        _blk("p0002-b0001", 2, 1, "margin_note", "Book I. Chap. 3.", bbox=[80, 110, 210, 140]),
        _blk("p0002-b0002", 2, 2, "margin_note", "1632.", bbox=[80, 145, 210, 170]),
        _blk("p0002-b0003", 2, 3, "heading", "CHAPTER III.", bbox=[320, 120, 680, 155]),
        _blk("p0002-b0004", 2, 4, "body", "Opening paragraph of Chapter III.", bbox=[220, 180, 900, 400]),
    ]
    pulled = pull_back_preceding_part_divider(clean_blocks, 3, 0)
    assert pulled == 1
    specs = [
        {
            "title": "Chapter II",
            "kind": "chapter",
            "start_page": 1,
            "end_page": 2,
            "start_block_idx": 0,
            "end_block_idx": 3,
        },
        {
            "title": "Chapter III",
            "kind": "chapter",
            "start_page": 2,
            "end_page": 2,
            "start_block_idx": 3,
            "end_block_idx": 5,
        },
    ]
    assert rebalance_orphan_boundary_margins(clean_blocks, 0, 3, 1, specs) == (0, 1)
    assert rebalance_orphan_boundary_margins(clean_blocks, 3, 5, 2, specs) == (1, 5)


def test_find_prose_below_footnotes_skips_blocks_owned_by_footnote_nodes() -> None:
    blocks = [
        _blk(
            "p0001-b0001",
            1,
            1,
            "body",
            "Main text with note.1",
            tagged_text="Main text with note.<sup>1</sup>",
            bbox=[100, 100, 900, 300],
        ),
        _blk(
            "p0001-b0002",
            1,
            2,
            "footnote",
            "1 Footnote lead:",
            tagged_text="<sup>1</sup> Footnote lead:",
            note_label="1",
            bbox=[100, 650, 900, 700],
        ),
        _blk("p0001-b0003", 1, 3, "verse", "Quoted couplet inside footnote.", bbox=[140, 720, 860, 780]),
    ]
    ast_doc = _compile_blocks(blocks, page_count=1)
    assert len(find_prose_below_footnotes(blocks)) == 1
    assert find_prose_below_footnotes(blocks, ast_doc=ast_doc) == []


def test_index_locator_linking_qualifiers_and_roman_ranges() -> None:
    targets = {
        "8": ("01-ch1", 8),
        "12": ("01-ch1", 12),
        "17": ("01-ch1", 17),
        "24": ("01-ch1", 24),
        "45": ("01-ch1", 45),
        "74": ("01-ch1", 74),
        "90": ("01-ch1", 90),
        "137": ("02-ch2", 137),
        "xxx": ("00-pref", 30),
        "xxxi": ("00-pref", 31),
        "xxxv": ("00-pref", 35),
        "xxxviii": ("00-pref", 38),
        "xxxix": ("00-pref", 39),
        "xli": ("00-pref", 41),
        "viii": ("00-pref", 8),
    }

    def _href(slug: str, pnum: int) -> str:
        return f"#page-{pnum}" if slug == "01-ch1" else f"{slug}.html#page-{pnum}"

    html = linkify_index_folios_html(
        "Agra, 24 (2), 137 ff., 17 f., 8 n., 12 nn., 45 et seq., 74 sq., 90 sqq.; preface, xxxix-xli, xxxv-viii, xxx-i.",
        folio_targets=targets,
        build_href=_href,
    )
    assert '<a class="index-folio-link" href="#page-24">24</a> (2)' in html
    assert '<a class="index-folio-link" href="02-ch2.html#page-137">137</a> ff.' in html
    assert '<a class="index-folio-link" href="#page-17">17</a> f.' in html
    assert '<a class="index-folio-link" href="#page-8">8</a> n.' in html
    assert '<a class="index-folio-link" href="#page-12">12</a> nn.' in html
    assert '<a class="index-folio-link" href="#page-45">45</a> et seq.' in html
    assert '<a class="index-folio-link" href="#page-74">74</a> sq.' in html
    assert '<a class="index-folio-link" href="#page-90">90</a> sqq.' in html
    assert (
        '<a class="index-folio-link" href="00-pref.html#page-39">xxxix</a>-'
        '<a class="index-folio-link" href="00-pref.html#page-41">xli</a>'
    ) in html
    assert (
        '<a class="index-folio-link" href="00-pref.html#page-35">xxxv</a>-'
        '<a class="index-folio-link" href="00-pref.html#page-38">viii</a>'
    ) in html
    assert (
        '<a class="index-folio-link" href="00-pref.html#page-30">xxx</a>-'
        '<a class="index-folio-link" href="00-pref.html#page-31">i</a>'
    ) in html

    line_html = linkify_index_entry_lines(
        ["Bhitari, seal from, 24 (2), 8 <i>n.</i>"],
        ["Bhitari, seal from, 24 (2), 8 <i>n.</i>"],
        folio_targets=targets,
        build_href=lambda slug, pnum: f"{slug}.html#page-{pnum}",
    )[0]
    assert '<a class="index-folio-link" href="01-ch1.html#page-24">24</a> (2)' in line_html
    assert '<a class="index-folio-link" href="01-ch1.html#page-8">8</a> <i>n.</i>' in line_html


def test_index_locator_linking_negative_guards() -> None:
    targets = {str(n): ("01-ch1", n) for n in (1, 2, 7, 8, 10, 24, 42, 1876, 1877)} | {
        "i": ("00-pref", 1),
        "x": ("00-pref", 10),
    }
    raw = (
        "Rainfall, 24 in.; cloth in., 42n.; fine of Rs. 24 (2); famine of 1876-7; "
        "cargo of 24 tons; Khān-i-Azam; Ka-p‘i-li; Tables I-X; missing page 999 ff."
    )
    linked = linkify_index_folios_html(raw, folio_targets=targets, build_href=lambda _s, p: f"#page-{p}")
    assert linked == raw


def test_ornate_woodcut_dropcaps_suppression_and_selective_initial_restoration() -> None:
    blocks = [
        # 1. Missing E -> ELIZABETH
        _blk("p0001-b0001", 1, 1, "illustration", "Decorative drop capital E", bbox=[60, 120, 210, 270]),
        _blk("p0001-b0002", 1, 2, "body", "LIZABETH by the grace of God Queene of England.", bbox=[215, 120, 900, 280]),
        # 2. Missing T inside <sc>Hat</sc> -> <sc>That</sc>
        _blk("p0002-b0001", 2, 1, "illustration", "Ornate woodcut initial letter T", bbox=[60, 120, 205, 265]),
        _blk(
            "p0002-b0002",
            2,
            2,
            "body",
            "Hat the adventure may proceed with speed.",
            tagged_text="<sc>Hat</sc> the adventure may proceed with speed.",
            bbox=[210, 120, 900, 265],
        ),
        # 3. Missing I inside <sc>Ames</sc> -> <sc>Iames</sc> and <sc>Nprimis</sc> -> <sc>Inprimis</sc>
        _blk("p0003-b0001", 3, 1, "illustration", "Decorative woodcut initial letter I", bbox=[60, 120, 200, 260]),
        _blk(
            "p0003-b0002",
            3,
            2,
            "body",
            "Ames by the grace of God Kinge.",
            tagged_text="<sc>Ames</sc> by the grace of God Kinge.",
            bbox=[205, 120, 900, 260],
        ),
        _blk("p0004-b0001", 4, 1, "illustration", "Historiated initial I", bbox=[60, 120, 200, 260]),
        _blk(
            "p0004-b0002",
            4,
            2,
            "body",
            "Nprimis wee doe ordaine.",
            tagged_text="<sc>Nprimis</sc> wee doe ordaine.",
            bbox=[205, 120, 900, 260],
        ),
        # 4. Missing I before plain capital N -> IN the conclusion
        _blk("p0005-b0001", 5, 1, "illustration", "Decorative initial letter I", bbox=[60, 120, 200, 260]),
        _blk("p0005-b0002", 5, 2, "body", "N the conclusion of their letter.", bbox=[205, 120, 900, 260]),
        # 5. Already-complete words (RIGHT, <sc>After</sc>, JAMES) MUST stay untouched, while initial woodcut is still discarded
        _blk("p0006-b0001", 6, 1, "illustration", "Ornate historiated initial letter R", bbox=[60, 120, 200, 260]),
        _blk("p0006-b0002", 6, 2, "body", "RIGHT trusty and wellbeloved.", bbox=[205, 120, 900, 260]),
        _blk("p0006-b0003", 6, 3, "illustration", "Decorative woodcut initial A", bbox=[60, 320, 200, 460]),
        _blk(
            "p0006-b0004",
            6,
            4,
            "body",
            "After our very hartie commendations.",
            tagged_text="<sc>After</sc> our very hartie commendations.",
            bbox=[205, 320, 900, 460],
        ),
        # 6. Non-initial small left illustration (coin/portrait) MUST remain a <figure>
        _blk("p0007-b0001", 7, 1, "illustration", "Gold coin of Samudragupta", bbox=[80, 120, 260, 300]),
        _blk("p0007-b0002", 7, 2, "body", "Samudragupta issued fine gold dinaras.", bbox=[270, 120, 900, 300]),
    ]
    ast_doc = _compile_blocks(blocks, page_count=7)
    validate_data("book_ast", ast_doc)
    assert find_content_blocks_missing_from_ast(ast_doc, blocks) == []
    assert find_blocks_published_twice(ast_doc) == []

    sec = ast_doc["sections"][0]
    paras = [n["tagged_text"] for n in sec["nodes"] if n["kind"] == "paragraph"]
    assert paras[0].startswith("ELIZABETH by the grace")
    assert paras[1].startswith("<sc>That</sc> the adventure")
    assert paras[2].startswith("<sc>Iames</sc> by the grace")
    assert paras[3].startswith("<sc>Inprimis</sc> wee doe")
    assert paras[4].startswith("IN the conclusion")
    assert paras[5].startswith("RIGHT trusty")
    assert paras[6].startswith("<sc>After</sc> our very")

    figs = [n for n in sec["nodes"] if n["kind"] == "figure"]
    assert len(figs) == 1
    assert figs[0]["block_id"] == "p0007-b0001"

    disc = {d["block_id"]: d["reason"] for d in sec["discarded_blocks"]}
    for p in range(1, 6):
        assert disc[f"p000{p}-b0001"] == "ornamental_dropcap_initial"
    assert disc["p0006-b0001"] == "ornamental_dropcap_initial"
    assert disc["p0006-b0003"] == "ornamental_dropcap_initial"


def test_strip_leading_note_marker_consolidated_comma_label() -> None:
    assert strip_leading_note_marker("<sup>1, 2</sup> Pathans and Mughals.", "1, 2") == "Pathans and Mughals."
    assert strip_leading_note_marker("1, 2 Pathans and Mughals.", "1, 2") == "Pathans and Mughals."


def test_proper_noun_prose_seams_and_mid_sentence_table_deferral() -> None:
    # 1. "called" -> "Sarron,"
    assert is_syntactic_prose_continuation("a cloth which they called", "Sarron, worn at the waist.")
    # 2. "that" -> "Devarakṣita" overriding keep_separate when previous block continues_to_next and next is unindented
    open_para = {
        "tagged_text": "From the Ramacharita we are sure that",
        "end_page": 56,
        "_last_x0": 120,
        "_last_continues": True,
    }
    next_blk = _blk("p0057-b0001", 57, 1, "body", "Devarakṣita was vanquished.", bbox=[120, 100, 880, 220])
    assert can_join_open_paragraph(open_para, next_blk, {"verdict": "keep_separate"}, 57)

    # 3. B9 mid-sentence table deferral ("The population of British" -> [Table] -> "India being under 232 millions")
    assert is_syntactic_prose_continuation("The population of British", "India being under 232 millions.")
    p2_blocks = [
        _blk(
            "p0631-b0001",
            631,
            1,
            "table_row",
            "Province | Population",
            cells=[
                {"text": "Province", "colspan": 1, "rowspan": 1},
                {"text": "Population", "colspan": 1, "rowspan": 1},
            ],
            bbox=[100, 100, 900, 220],
        ),
        _blk("p0631-b0002", 631, 2, "body", "India being under 232 millions.", bbox=[100, 260, 900, 340]),
    ]
    lead = select_page_lead_block(
        p2_blocks,
        {"tagged_text": "The population of British", "end_page": 630},
        pjoin={"verdict": "join_same_paragraph"},
    )
    assert lead["block_id"] == "p0631-b0002"


def test_cross_page_table_led_footnote_continuation_absorbed() -> None:
    blocks = [
        _blk(
            "p0001-b0003",
            1,
            1,
            "body",
            "Notwithstanding the necessity of maintaining establishments for saltpetre (7)",
            continues_to_next=True,
            bbox=[195, 160, 895, 560],
        ),
        _blk(
            "p0001-b0005",
            1,
            2,
            "footnote",
            "(7) Prime cost to the Company of one ton of saltpetre:",
            tagged_text="<sup>(7)</sup> Prime cost to the Company of one ton of saltpetre:",
            note_label="(7)",
            bbox=[195, 604, 706, 670],
        ),
        _blk(
            "p0001-b0006",
            1,
            3,
            "table_row",
            " | £. 6 | 14 | 0",
            cells=[
                {"text": "", "colspan": 1, "rowspan": 1},
                {"text": "£. 6", "colspan": 1, "rowspan": 1},
                {"text": "14", "colspan": 1, "rowspan": 1},
                {"text": "0", "colspan": 1, "rowspan": 1},
            ],
            bbox=[196, 670, 891, 814],
        ),
        _blk(
            "p0002-b0002",
            2,
            1,
            "body",
            "in Bengal. Whether it be im-",
            continues_from_prev=True,
            bbox=[108, 86, 804, 194],
        ),
        _blk(
            "p0002-b0003",
            2,
            2,
            "table_row",
            "Price of one ton | £. | 30 | 14",
            cells=[
                {"text": "Price of one ton", "colspan": 1, "rowspan": 1},
                {"text": "£.", "colspan": 1, "rowspan": 1},
                {"text": "30", "colspan": 1, "rowspan": 1},
                {"text": "14", "colspan": 1, "rowspan": 1},
            ],
            bbox=[108, 237, 805, 590],
        ),
        _blk(
            "p0002-b0017",
            2,
            3,
            "body",
            "This exhibits a profit of seventeen per centum on the prime cost.",
            bbox=[116, 637, 807, 847],
        ),
        _blk(
            "p0003-b0002",
            3,
            1,
            "body",
            "ported by private traders, or by the Company, the market ought to be free.",
            continues_from_prev=True,
            bbox=[202, 83, 897, 237],
        ),
    ]
    ast_doc = _compile_blocks(blocks, page_count=3)
    validate_data("book_ast", ast_doc)
    assert find_content_blocks_missing_from_ast(ast_doc, blocks) == []
    assert find_blocks_published_twice(ast_doc) == []

    sec = ast_doc["sections"][0]
    paras = [n["tagged_text"] for n in sec["nodes"] if n["kind"] == "paragraph"]
    assert any("imported" in p and "by private traders" in p for p in paras)
    assert len(sec["footnotes"]) == 1
    fn_children = sec["footnotes"][0].get("nodes") or []
    assert any(c["kind"] == "paragraph" and "This exhibits a profit" in c["tagged_text"] for c in fn_children)


def test_assembly_suspect_detectors() -> None:
    # 1. Catchwords
    cw_blocks = [
        _blk(
            "p0001-b0001",
            1,
            1,
            "body",
            "The governor dispatched his troops to the frontier.\nUnder",
            bbox=[100, 100, 900, 860],
        ),
        _blk("p0002-b0001", 2, 1, "body", "Under command of the general they marched.", bbox=[100, 100, 900, 300]),
    ]
    assert len(find_page_turn_catchwords(cw_blocks)) == 1

    # 2. Headless drop-caps
    hd_blocks = [
        _blk("p0001-b0001", 1, 1, "heading", "TO THE GOVERNOR."),
        _blk("p0001-b0002", 1, 2, "body", "HEREAS our ships are ready to depart."),
    ]
    hd_ast = _compile_blocks(hd_blocks, page_count=1)
    assert len(find_headless_dropcaps(hd_ast)) == 1

    # 3. Running quote tears
    rq_blocks = [
        _blk(
            "p0001-b0001",
            1,
            1,
            "body",
            "“First line of quoted speech,\n“second line with running margin quote,\n“third line closing.”",
        ),
    ]
    rq_ast = _compile_blocks(rq_blocks, page_count=1)
    assert len(find_running_quote_tears(rq_ast)) == 1

    # 4. Extended find_severed_paragraphs (dangling function word -> Capitalized proper noun)
    sev_ast = {
        "sections": [
            {
                "section_id": "sec-01",
                "nodes": [
                    {
                        "kind": "paragraph",
                        "page_number": 10,
                        "end_page": 10,
                        "block_ids": ["p0010-b0001"],
                        "tagged_text": "They sailed towards",
                    },
                    {"kind": "page_anchor", "page_number": 11, "printed_folio": "11"},
                    {
                        "kind": "paragraph",
                        "page_number": 11,
                        "end_page": 11,
                        "block_ids": ["p0011-b0001"],
                        "tagged_text": "Surat in October.",
                    },
                ],
            }
        ]
    }
    assert len(find_severed_paragraphs(sev_ast)) == 1


def test_plate_leaf_captions_overlap_precedence_and_dropcap_seam_break() -> None:
    # 1. journey-from-madras-vol-ii p. 399 (Plate XX): captions inside fig-003 bbox (IoA=1.0)
    # must bind to fig-003 rather than leaking to the lower diagram under inferred "below" polarity.
    plate_xx = [
        _blk(
            "p0399-b0001",
            399,
            1,
            "caption",
            "Vol. II. p. 376.",
            bbox=[55, 72, 152, 87],
            tagged_text="<i>Vol. II. p. 376.</i>",
        ),
        _blk("p0399-b0002", 399, 2, "caption", "PLATE XX.", bbox=[848, 107, 954, 120], tagged_text="<i>PLATE XX.</i>"),
        _blk("p0399-b0003", 399, 3, "illustration", "Engraving of crossed implements.", bbox=[85, 92, 891, 428]),
        _blk("p0399-b0004", 399, 4, "caption", "Fig 50.", bbox=[175, 217, 224, 232], tagged_text="<i>Fig 50.</i>"),
        _blk(
            "p0399-b0005",
            399,
            5,
            "caption",
            "Chavita Maram of Malabar.",
            bbox=[221, 267, 409, 281],
            tagged_text="<i>Chavita Maram of Malabar.</i>",
        ),
        _blk("p0399-b0006", 399, 6, "caption", "Fig 49.", bbox=[644, 259, 691, 274], tagged_text="<i>Fig 49.</i>"),
        _blk(
            "p0399-b0007",
            399,
            7,
            "caption",
            "Varundy Maram of Malabar.",
            bbox=[474, 304, 670, 319],
            tagged_text="<i>Varundy Maram of Malabar.</i>",
        ),
        _blk(
            "p0399-b0008",
            399,
            8,
            "caption",
            "Chakram of Chowgaut.",
            bbox=[171, 434, 355, 452],
            tagged_text="<i>Chakram of Chowgaut.</i>",
        ),
        _blk("p0399-b0009", 399, 9, "illustration", "Engraving of water-wheel.", bbox=[55, 417, 841, 944]),
        _blk("p0399-b0010", 399, 10, "caption", "Fig 51.", bbox=[624, 637, 670, 651], tagged_text="<i>Fig 51.</i>"),
    ]
    paired_xx = plan_plate_leaf_captions(plate_xx, page_number=399, page_count=450)
    top_ids = {b["block_id"] for b in paired_xx["p0399-b0003"]}
    bot_ids = {b["block_id"] for b in paired_xx["p0399-b0009"]}
    assert {"p0399-b0004", "p0399-b0005", "p0399-b0006", "p0399-b0007"} <= top_ids
    assert {"p0399-b0008", "p0399-b0010"} <= bot_ids

    # journey-from-madras-vol-i p. 153 (Plate V): interior caption overlapping goat bbox stays on goat.
    plate_v = [
        _blk("p0153-b0003", 153, 3, "caption", "Cart of Mysore.", bbox=[284, 145, 395, 159]),
        _blk("p0153-b0004", 153, 4, "caption", "Fig 11.", bbox=[345, 180, 382, 192]),
        _blk("p0153-b0005", 153, 5, "illustration", "Engraving of cart.", bbox=[87, 127, 801, 442]),
        _blk(
            "p0153-b0006",
            153,
            6,
            "caption",
            "The long legged goat called Maykay\nin Karnata.",
            bbox=[315, 480, 587, 515],
        ),
        _blk("p0153-b0007", 153, 7, "caption", "Fig 10.", bbox=[393, 535, 432, 548]),
        _blk("p0153-b0008", 153, 8, "illustration", "Engraving of goat.", bbox=[182, 500, 744, 858]),
        _blk("p0153-b0009", 153, 9, "caption", "Height at the shoulder 3 feet 5 inches.", bbox=[237, 865, 617, 898]),
    ]
    paired_v = plan_plate_leaf_captions(plate_v, page_number=153, page_count=450)
    assert {b["block_id"] for b in paired_v["p0153-b0005"]} == {"p0153-b0003", "p0153-b0004"}
    assert {b["block_id"] for b in paired_v["p0153-b0008"]} == {"p0153-b0006", "p0153-b0007", "p0153-b0009"}

    # Negative leave-alone check: modern-religious-movements-india Plate IV 2x2 portraits
    plate_iv = [
        _blk("p0103-b0001", 103, 1, "caption", "PLATE IV", bbox=[416, 95, 545, 111]),
        _blk("p0103-b0002", 103, 2, "illustration", "Ranade", bbox=[93, 125, 449, 517]),
        _blk("p0103-b0003", 103, 3, "caption", "Mr. Justice Ranade", bbox=[149, 526, 383, 541]),
        _blk("p0103-b0004", 103, 4, "illustration", "Chandavarkar", bbox=[517, 127, 872, 519]),
        _blk("p0103-b0005", 103, 5, "caption", "Sir N. G. Chandavarkar", bbox=[550, 526, 838, 539]),
        _blk("p0103-b0006", 103, 6, "illustration", "Bhandarkar", bbox=[91, 559, 449, 882]),
        _blk("p0103-b0007", 103, 7, "caption", "Sir R. G. Bhandarkar", bbox=[134, 892, 396, 905]),
        _blk("p0103-b0008", 103, 8, "illustration", "Cama", bbox=[517, 558, 869, 883]),
        _blk("p0103-b0009", 103, 9, "caption", "Kharshedji Rustamji Cama", bbox=[539, 892, 850, 905]),
    ]
    paired_iv = plan_plate_leaf_captions(plate_iv, page_number=103, page_count=450)
    assert [b["block_id"] for b in paired_iv["p0103-b0002"]] == ["p0103-b0003"]
    assert [b["block_id"] for b in paired_iv["p0103-b0004"]] == ["p0103-b0005"]
    assert [b["block_id"] for b in paired_iv["p0103-b0006"]] == ["p0103-b0007"]
    assert [b["block_id"] for b in paired_iv["p0103-b0008"]] == ["p0103-b0009"]

    # 2. eic-first-letter-book-1600-1619 p. 238 -> p. 239: ornamental dropcap "T" starts a fresh bond
    # even when the body block already starts with "<sc>the condicon..." (changed=False).
    discarded: list[dict[str, str]] = []
    dc_page = apply_page_ornamental_dropcaps(
        [
            _blk(
                "p0239-b0003",
                239,
                3,
                "illustration",
                "Decorated initial letter T with floral patterns.",
                bbox=[50, 126, 150, 190],
            ),
            _blk(
                "p0239-b0007",
                239,
                7,
                "body",
                "<sc>the condicon &c: That</sc> wheareas the aboue bounde A B.",
                bbox=[45, 128, 807, 634],
            ),
        ],
        discarded,
    )
    assert dc_page[0].get("_starts_ornamental_dropcap") is True
    assert discarded == [{"block_id": "p0239-b0003", "reason": "ornamental_dropcap_initial"}]

    eic_blocks = [
        _blk("p0238-b0003", 1, 1, "heading", "146. BOND WITHOUT SURETIES.", bbox=[182, 90, 953, 115]),
        _blk(
            "p0238-b0006",
            1,
            2,
            "body",
            "THE CONDICON &c: That wheareas the aboue bound Hippon is hired to be of force then &c:",
            bbox=[183, 411, 956, 712],
        ),
        _blk(
            "p0239-b0003",
            2,
            3,
            "illustration",
            "Decorated initial letter T with floral and leaf patterns.",
            bbox=[50, 126, 150, 190],
        ),
        _blk(
            "p0239-b0007",
            2,
            7,
            "body",
            "<sc>the condicon &c: That</sc> wheareas the aboue bounde <sc>A B.</sc> is hired.",
            bbox=[45, 128, 807, 634],
        ),
    ]
    eic_ast = _compile_blocks(eic_blocks, page_count=2)
    paras = [n["tagged_text"] for n in eic_ast["sections"][0]["nodes"] if n["kind"] == "paragraph"]
    assert len(paras) == 2, f"Dropcap bond should start fresh paragraph, got {paras}"
    assert "condicon &c: That" in paras[1]

"""The reading layer (D60): presentation fixes for the reading forms that never touch the master."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from akshara.compiler.house_type import font_face_css, house_font_files, subset_woff2
from akshara.compiler.reading_edition import (
    build_reading_edition,
    close_printer_spacing,
    curl_straight_quotes,
    drop_repeated_headings,
    fold_stanza_labels,
    join_split_stanzas,
    split_display_title,
    verse_inner_html,
    with_opening_small_caps,
)


@pytest.mark.parametrize(
    ("printed", "reading"),
    [
        ("bright !", "bright!"),
        ("the Soma ;—in his hand", "the Soma;—in his hand"),
        ("Proudly challenge Indra great ?", "Proudly challenge Indra great?"),
        ("Bombay Association : 363-4", "Bombay Association: 363-4"),
        ("“ A knowledge of the commonplace", "“A knowledge of the commonplace"),
        ("let us lay a wager ”.", "let us lay a wager”."),
        ("a duet ‘ Hame never cam He ’, a very", "a duet ‘Hame never cam He’, a very"),
        ("p ‘ Whoop ! whoop ! ’) playing", "p ‘Whoop! whoop!’) playing"),
        ("<i>L’Art de la guerre</i> ; I saw", "<i>L’Art de la guerre</i>; I saw"),
        (
            "night’s dark sky,<sup>[[NOTE:sec-08-fn-001:1:*]]</sup> !",
            "night’s dark sky,<sup>[[NOTE:sec-08-fn-001:1:*]]</sup>!",
        ),
    ],
)
def test_compositor_space_before_marks_is_closed(printed: str, reading: str) -> None:
    assert close_printer_spacing(printed)[0] == reading


@pytest.mark.parametrize(
    "unchanged",
    [
        "in the ratio 3 : 2 of the whole",  # a ratio between numbers
        "an editorial query ( ? ) in the text",  # nothing before the mark to close onto
        "’tis well, he said",  # an elision, not a closing quote
        "in the ’90s, and the boys’ books",  # elisions and a possessive
        "[[FOLIO:42:4]]Thrice drank the Soma",  # tokens are never edited
        "plain text with no marks",
    ],
)
def test_spacing_that_is_not_the_compositors_is_left_alone(unchanged: str) -> None:
    assert close_printer_spacing(unchanged) == (unchanged, 0)


def _heading(text: str) -> dict:
    return {"kind": "heading", "level": 3, "tagged_text": text, "plain_text": text}


def _verse(text: str, page: int, bid: str) -> dict:
    return {"kind": "verse", "block_id": bid, "page_number": page, "tagged_text": text, "margin_notes": []}


def _anchor(page: int, folio: str) -> dict:
    return {"kind": "page_anchor", "page_number": page, "printed_folio": folio}


def test_stanza_number_heading_becomes_a_label_on_its_stanza() -> None:
    nodes = [
        _heading("1."),
        _verse("I sing the lay,\nHow Indra slew!", 41, "b1"),
        _heading("IV."),
        _verse("x", 41, "b2"),
    ]
    out, folded = fold_stanza_labels(nodes)
    assert folded == 2
    assert [n["kind"] for n in out] == ["verse", "verse"]
    assert out[0]["stanza_label"] == "1." and out[1]["stanza_label"] == "IV."


def test_a_real_heading_is_never_folded() -> None:
    nodes = [_heading("INDRA, THE RAIN-GIVER."), _verse("x", 41, "b1"), _heading("2."), {"kind": "paragraph"}]
    out, folded = fold_stanza_labels(nodes)
    assert folded == 0 and out == nodes


def test_numbered_stanza_cut_by_a_page_turn_is_joined_with_the_page_mark_inside() -> None:
    nodes, _ = fold_stanza_labels(
        [
            _heading("3."),
            _verse("Impetuous like a bull in might,\nIndra, eager for the fight,", 41, "b1"),
            _anchor(42, "4"),
            _verse("Thrice drank the Soma;\nGrasped the lightning brand!", 42, "b2"),
            _heading("4."),
            _verse("Mighty god!", 42, "b3"),
        ]
    )
    out, joins = join_split_stanzas(nodes)
    assert joins == 1
    assert [n.get("stanza_label") for n in out] == ["3.", "4."]
    assert out[0]["tagged_text"].split("\n")[2] == "[[FOLIO:42:4]]Thrice drank the Soma;"
    assert out[0]["block_ids"] == ["b1", "b2"]


def test_unnumbered_verse_joins_only_when_the_page_ends_mid_sentence() -> None:
    open_end = [_verse("The joyous streams rolled by,", 10, "a"), _anchor(11, "3"), _verse("And sang.", 11, "b")]
    closed_end = [_verse("The streams rolled by.", 10, "a"), _anchor(11, "3"), _verse("A new song.", 11, "b")]
    assert join_split_stanzas(open_end)[1] == 1
    assert join_split_stanzas(closed_end)[1] == 0


def _doc() -> dict:
    return {
        "book_id": "demo",
        "sections": [
            {"slug": "01-catalogue", "kind": "frontmatter", "nodes": [], "footnotes": []},
            {
                "slug": "02-hymn",
                "kind": "chapter",
                "nodes": [_heading("1."), _verse("bright !", 3, "b1")],
                "footnotes": [{"tagged_text": "See p. 3 ;"}],
            },
        ],
    }


def test_reading_edition_leaves_the_master_untouched_and_moves_the_original_volume() -> None:
    master = _doc()
    before = copy.deepcopy(master)
    reading = build_reading_edition(master, original_volume_slugs=["01-catalogue"])
    assert master == before
    assert [s["slug"] for s in reading["sections"]] == ["02-hymn", "01-catalogue"]
    moved = reading["sections"][1]
    assert moved["kind"] == "backmatter" and moved["reading_group"] == "original_volume"
    hymn = reading["sections"][0]
    assert hymn["nodes"][0]["tagged_text"] == "bright!"
    assert hymn["footnotes"][0]["tagged_text"] == "See p. 3;"
    assert reading["reading_layer"]["stanza_labels"] == 1


def test_an_original_volume_slug_that_does_not_exist_stops_the_build() -> None:
    with pytest.raises(ValueError, match="do not exist"):
        build_reading_edition(_doc(), original_volume_slugs=["99-missing"])


def test_stanza_markup_keeps_lines_apart_without_a_stylesheet() -> None:
    out = verse_inner_html(["I sing", "How Indra"], stanza_label="1.")
    assert out == (
        '<span class="stanza-no">1.</span><br>\n<span class="line">I sing</span><br>\n<span class="line">How Indra</span>'
    )
    assert "<br/>" in verse_inner_html(["a", "b"], stanza_label=None, xhtml=True)


def test_house_face_is_present_cut_and_declared() -> None:
    files = house_font_files()
    assert set(files) == {"normal", "italic"}
    cuts = subset_woff2("Rāṣṭrakūṭa ṛ ṣ ṭ ḍ ṇ ḥ ṃ ṁ")
    assert all(data[:4] == b"wOF2" for data in cuts.values())
    css = font_face_css({style: f"fonts/{style}.woff2" for style in cuts})
    assert css.count("@font-face") == 2 and 'font-family:"EB Garamond"' in css


@pytest.mark.parametrize(
    ("emitted", "printed"),
    [
        ("the Jesuits' convent", "the Jesuits’ convent"),
        ("the Emperor's departure", "the Emperor’s departure"),
        ("'tis well, and 'twas so", "’tis well, and ’twas so"),
        ("in the '90s", "in the ’90s"),
        ("said 'unknown when or where.'", "said ‘unknown when or where.’"),
        ('"Is it?" he asked', "“Is it?” he asked"),
        ("<i>Akbar</i>'s court", "<i>Akbar</i>’s court"),
    ],
)
def test_straight_marks_become_the_printers_curly_ones(emitted: str, printed: str) -> None:
    assert curl_straight_quotes(emitted)[0] == printed


def test_tokens_keep_their_straight_characters() -> None:
    assert curl_straight_quotes("[[NOTE:a'b:1:*]] it's") == ("[[NOTE:a'b:1:*]] it’s", 1)


def test_reading_edition_quotes_and_spacing_order_edge_cases() -> None:
    master = {
        "book_id": "quotes-edge",
        "sections": [
            {
                "slug": "01-ch",
                "kind": "chapter",
                "title": "Quotes",
                "nodes": [
                    {"kind": "paragraph", "tagged_text": '" Whereas he said [" piper longum "] and body ? "'},
                    {"kind": "paragraph", "tagged_text": "Then ' forcibly rooted up ', as in 's' or '1'."},
                    {"kind": "paragraph", "tagged_text": "Lat 11° 50' N., 79° 50' 12\" E.; in '90s or '07; 'St. John."},
                    {"kind": "paragraph", "tagged_text": "“ <i>Akbar</i> and de ’<i>sHertogenbosch</i>"},
                ],
                "footnotes": [],
            }
        ],
    }
    reading = build_reading_edition(master)
    ps = [n["tagged_text"] for n in reading["sections"][0]["nodes"]]
    assert ps[0] == "“Whereas he said [“piper longum”] and body?”"
    assert ps[1] == "Then ‘forcibly rooted up’, as in ‘s’ or ‘1’."
    assert ps[2] == "Lat 11° 50' N., 79° 50' 12\" E.; in ’90s or ’07; ’St. John."
    assert ps[3] == "“<i>Akbar</i> and de ’<i>sHertogenbosch</i>"


def test_drop_repeated_headings_never_drops_false_substrings() -> None:
    nodes_keep = [
        _heading("SANTAL."),
        {"kind": "paragraph", "tagged_text": "Body."},
    ]
    _, dropped_santal = drop_repeated_headings(nodes_keep, "APPENDIX A. NOTES ON SANTAL TRIBES")
    assert dropped_santal == 0

    for tok in ("A", "I", "VI.", "X."):
        _, d_tok = drop_repeated_headings(
            [_heading(tok), {"kind": "paragraph", "tagged_text": "Body."}], "Introduction"
        )
        assert d_tok == 0

    _, d_long = drop_repeated_headings(
        [
            _heading("EXTRACT FROM THE DUTCH EDITOR'S DEDICATION TO THE READER"),
            {"kind": "paragraph", "tagged_text": "T."},
        ],
        "DEDICATION",
    )
    assert d_long == 0

    nodes_drop = [
        _heading("CHAPTER I."),
        _heading("THE MAURYAS."),
        {"kind": "paragraph", "tagged_text": "Body."},
    ]
    out, d_real = drop_repeated_headings(nodes_drop, "Chapter I. The Mauryas")
    assert d_real == 2 and [n["kind"] for n in out] == ["paragraph"]


def test_opening_small_caps_diacritics_modifier_dropcap_and_imprint() -> None:
    assert (
        with_opening_small_caps("I\u0304s\u0301vara kr\u0323s\u0323n\u0323a spoke")
        == "<sc>I\u0304s\u0301vara kr\u0323s\u0323n\u0323a spoke</sc>"
    )
    assert with_opening_small_caps("ʻAbd al-Raḥmān wrote") == "<sc>ʻAbd al-Raḥmān wrote</sc>"
    assert with_opening_small_caps("T <sc>his</sc> morning") == "T <sc>his</sc> morning"
    assert with_opening_small_caps("É <sc>tat</sc> des Indes") == "É <sc>tat</sc> des Indes"

    doc = {
        "book_id": "imprint-open",
        "sections": [
            {
                "slug": "01-title",
                "kind": "frontmatter",
                "title": "Title",
                "nodes": [{"kind": "imprint", "tagged_text": "Calcutta: 1901"}],
                "footnotes": [],
            }
        ],
    }
    rd = build_reading_edition(doc)
    assert not rd["sections"][0]["nodes"][0].get("opening")


def test_join_split_stanzas_skips_inline_stanza_numbers() -> None:
    nodes = [
        _verse("The mountain streams flowed on", 10, "v1"),
        _anchor(11, "11"),
        _verse("12. And Indra heard the prayer", 11, "v2"),
        _verse("(iv) Another chorus rose", 12, "v3"),
    ]
    out, joins = join_split_stanzas(nodes)
    assert joins == 0 and len(out) == 4


def test_split_display_title_em_dash_roman_numerals_and_quotes() -> None:
    assert split_display_title("CHAPTER II.—THE GUPTAS") == ("CHAPTER II", "The Guptas")
    assert split_display_title("PART II. AKBAR II AND THE DECCAN") == ("PART II", "Akbar II and the Deccan")
    assert split_display_title("“LEGISLATION” IN N.-W. P.") == ("", "“Legislation” in N.-W. P.")
    assert split_display_title("BOOK VIII: REIGN OF III AND IV") == ("BOOK VIII", "Reign of III and IV")
    assert split_display_title("APPENDIX A: LIST OF FAMINES") == ("", "Appendix A: List of Famines")
    assert split_display_title("PART A: GENERAL RETURNS") == ("", "Part A: General Returns")
    assert split_display_title("SECTION A. REVENUE") == ("", "Section A. Revenue")
    assert split_display_title("A HISTORY OF A VILLAGE") == ("", "A History of a Village")


def test_commit_2d_stanza_number_alone_on_line_heading_rebase_and_spacing_fixes() -> None:
    # 1. Stanza number alone on its first line ("3.\n...") never fuses with previous stanza across page turn
    stanzas = [
        _verse("2.\nThe storm roared loud,", 75, "v2"),
        _anchor(76, "76"),
        _verse("3.\nAnd Indra smote the foe.", 76, "v3"),
    ]
    out, joins = join_split_stanzas(stanzas)
    assert joins == 0 and len(out) == 3

    # 2. Spacing closed before !! / ?-- / ?— / across [[FOLIO:...]] / inside table cells
    assert (
        close_printer_spacing("living men !! and why ?--Yes, or why ?—No.")[0]
        == "living men!! and why?--Yes, or why?—No."
    )
    assert close_printer_spacing("exclaimed [[FOLIO:428:392]] ; “I have")[0] == "exclaimed[[FOLIO:428:392]]; “I have"
    assert close_printer_spacing("ratio 3 [[FOLIO:5:5]] : 2")[0] == "ratio 3 [[FOLIO:5:5]] : 2"

    # 3. Re-basing heading levels after drop_repeated_headings + table cell spacing inside build_reading_edition
    master = {
        "book_id": "rebase-and-table-space",
        "sections": [
            {
                "slug": "01-the-people",
                "kind": "chapter",
                "title": "THE PEOPLE",
                "nodes": [
                    {"kind": "heading", "level": 1, "tagged_text": "THE PEOPLE.", "plain_text": "THE PEOPLE."},
                    {"kind": "heading", "level": 3, "tagged_text": "Early Tribes", "plain_text": "Early Tribes"},
                    {"kind": "heading", "level": 2, "tagged_text": "Later Kingdoms", "plain_text": "Later Kingdoms"},
                    {
                        "kind": "table",
                        "column_count": 2,
                        "header_rows": [{"cells": [{"tagged_text": "Event ; Place"}, {"tagged_text": "Year"}]}],
                        "body_rows": [{"cells": [{"tagged_text": "Hydaspes ; defeat !"}, {"tagged_text": "326"}]}],
                    },
                ],
                "footnotes": [],
            }
        ],
    }
    rd = build_reading_edition(master)
    nodes = rd["sections"][0]["nodes"]
    h_levels = [n["level"] for n in nodes if n["kind"] == "heading"]
    assert h_levels == [1, 1]
    tbl = next(n for n in nodes if n["kind"] == "table")
    assert tbl["header_rows"][0]["cells"][0]["tagged_text"] == "Event; Place"
    assert tbl["body_rows"][0]["cells"][0]["tagged_text"] == "Hydaspes; defeat!"


def test_m2_r2_table_cells_preserve_dittos_feet_inches_doubt_marks_and_leaders_and_ellipses_shared_across_forms(
    tmp_path: Path,
) -> None:
    """Regression test from M2 R1 adversary findings B1 & B2 (real shelf cells & AGENTS.md §D3)."""
    import zipfile

    from akshara.compiler.render_epub import render_epub3
    from akshara.compiler.render_onepage import render_onepage_html
    from akshara.compiler.render_typst import render_typst_pdf
    from akshara.validation.compiled_edition import inspect_print_pdf_overlaps

    # Real failing cells from tea-industry, ray-1909, etheridge, englands-debt, people-of-india, early-history-of-india-1924.
    real_cells = [
        "5 ”",
        "6 ,,",
        "” ” 1897-98 .. 5,32 ”",
        'Rice...... 8 Seers. Toor .... 9 " Wheat .... 8 " Bajree',
        'Value 6d. under 8d.   "      " ;',
        "Under 155 5' 1\"",
        "either 360 or ? 163",
        "<sc>B. C.</sc> ? 642",
        "Śātakarṇi ? 3",
        "(68 ?)",
        "[599 ?]",
        "Mallows ?",
        "<sc>B. C.</sc> ?",
        "...",
        "....",
        "......",
    ]
    efi2_lacuna = "<unclear>" + " ..." * 42 + "</unclear> had gone about their project two daies sooner."
    master = {
        "book_id": "m2-r2-b1-b2",
        "edition_tier": "machine_checked",
        "metadata": {"title": "B1 B2 Regression", "authors": ["Test Author"], "language": "en"},
        "sections": [
            {
                "slug": "01-ch",
                "kind": "chapter",
                "title": "Chapter I",
                "nodes": [
                    {"kind": "page_anchor", "page_number": 1, "printed_folio": "1"},
                    {"kind": "paragraph", "tagged_text": "Prose ellipsis ... and four dots .... preserved ?"},
                    {"kind": "paragraph", "tagged_text": efi2_lacuna},
                    {"kind": "toc_entry", "tagged_text": "Account of the Topasses ... 95"},
                    {"kind": "index_entry", "tagged_text": "„ Children of Durban ... 404"},
                    {"kind": "list_item", "tagged_text": "(<i>a</i>) Baroda ... ... ... Inspectors."},
                    {
                        "kind": "table",
                        "column_count": 2,
                        "header_rows": [{"cells": [{"tagged_text": "Item"}, {"tagged_text": "Note ; Detail"}]}],
                        "body_rows": [
                            {"cells": [{"tagged_text": c}, {"tagged_text": "Hydaspes ; defeat !"}]} for c in real_cells
                        ],
                    },
                ],
                "footnotes": [{"note_id": "fn1", "label": "1", "tagged_text": "Note ellipsis ... here."}],
            }
        ],
    }

    rd = build_reading_edition(master)
    nodes = rd["sections"][0]["nodes"]
    paras = [n["tagged_text"] for n in nodes if n["kind"] == "paragraph"]
    assert "Prose ellipsis … and four dots .... preserved?" in paras[0]
    assert "…" in paras[1] and "..." not in paras[1]
    assert rd["sections"][0]["footnotes"][0]["tagged_text"] == "Note ellipsis … here."

    # TOC / index / list dot leaders untouched
    assert next(n for n in nodes if n["kind"] == "toc_entry")["tagged_text"] == "Account of the Topasses ... 95"
    assert next(n for n in nodes if n["kind"] == "index_entry")["tagged_text"] == "„ Children of Durban ... 404"
    assert (
        next(n for n in nodes if n["kind"] == "list_item")["tagged_text"] == "(<i>a</i>) Baroda ... ... ... Inspectors."
    )

    # Every real ditto, feet-inches, doubt-mark, and leader cell stays completely intact!
    tbl = next(n for n in nodes if n["kind"] == "table")
    assert tbl["header_rows"][0]["cells"][1]["tagged_text"] == "Note; Detail"
    for row, expected in zip(tbl["body_rows"], real_cells, strict=False):
        assert row["cells"][0]["tagged_text"] == expected, (
            f"Corrupted table cell: {expected!r} -> {row['cells'][0]['tagged_text']!r}"
        )
        assert row["cells"][1]["tagged_text"] == "Hydaspes; defeat!"

    # All reading forms (One-Page HTML, EPUB 3, Typst PDF) agree exactly on `…` vs `...`/`....`/`......` (§D3)
    op_p = tmp_path / "html" / "m2-r2-b1-b2.html"
    render_onepage_html(rd, op_p)
    op_html = op_p.read_text(encoding="utf-8")

    ep_p = tmp_path / "epub" / "m2-r2-b1-b2.epub"
    render_epub3(rd, ep_p)
    with zipfile.ZipFile(ep_p) as zf:
        ep_ch = zf.read("EPUB/text/01-ch.xhtml").decode("utf-8")

    pdf_info = render_typst_pdf(rd, tmp_path / "print")
    typ = Path(pdf_info["typ_path"]).read_text(encoding="utf-8")

    # Exact parity in unicode ellipsis count across One-Page HTML, EPUB, and Typst (excluding front-matter/CSS)
    assert op_html.count("…") == ep_ch.count("…") == typ.count("…")
    assert typ.count("…") == 44  # 1 prose + 42 efi2 lacuna + 1 footnote; ZERO table/TOC/index/list leaders converted!
    assert "Rice\\.\\.\\.\\.\\.\\." in typ
    assert "5 ”" in op_html and "5 ”" in ep_ch and "5 ”" in typ
    assert "either 360 or ? 163" in op_html and "either 360 or ? 163" in ep_ch

    # efi2-style repeated ellipsis lacuna has 0 offpage overflow in Typst PDF
    ov = inspect_print_pdf_overlaps(pdf_info["pdf_path"])
    assert ov["offpage_pages"] == 0, ov


def test_book_config_save_preserves_reading_original_volume_and_comments(tmp_path: Path) -> None:
    import shutil

    from akshara.core.config import BookConfig
    from akshara.core.paths import RepoPaths

    src_root = RepoPaths.from_root().root
    repo = RepoPaths.from_root(tmp_path)
    (repo.books_dir / "palas-of-bengal").mkdir(parents=True)
    shutil.copy2(src_root / "books" / "palas-of-bengal" / "book.toml", repo.book_dir("palas-of-bengal") / "book.toml")

    cfg = BookConfig.load("palas-of-bengal", paths=repo)
    assert cfg.original_volume_sections == [
        "09-memoirs-of-the-asiatic-society-of-bengal",
        "12-memoirs-of-the-asiatic-society-of-bengal",
    ]
    cfg.active_run_id = "g4-hydrogen-batch-v2"
    cfg.save(paths=repo)

    saved_raw = (repo.book_dir("palas-of-bengal") / "book.toml").read_text(encoding="utf-8")
    reloaded = BookConfig.load("palas-of-bengal", paths=repo)
    assert reloaded.active_run_id == "g4-hydrogen-batch-v2"
    assert reloaded.original_volume_sections == [
        "09-memoirs-of-the-asiatic-society-of-bengal",
        "12-memoirs-of-the-asiatic-society-of-bengal",
    ]
    assert "[reading]" in saved_raw
    assert "# Reader profile (DECISIONS.md D15):" in saved_raw
    assert "# The Society's list of its Memoirs" in saved_raw

from __future__ import annotations

from akshara.validation import assembly_integrity as ai


def _ast(nodes: list[dict], footnotes: list[dict] | None = None, title: str = "Chapter") -> dict:
    return {"sections": [{"title": title, "nodes": nodes, "footnotes": footnotes or []}]}


def test_escaped_control_sequences_are_counted_but_formula_commands_are_not() -> None:
    # journey-from-madras-vol-ii p. 473, as published before the fix.
    published = _ast(
        [{"kind": "paragraph", "margin_notes": [{"tagged_text": "Different me-\\nthods of cul-\\ntivation."}]}]
    )
    assert ai.count_escaped_control_sequences(published) == 2
    formula = _ast([{"kind": "paragraph", "tagged_text": r"where \nabla f \neq 0 and \times"}])
    assert ai.count_escaped_control_sequences(formula) == 0


def test_dropped_margin_note_is_reported_and_correction_residue_is_not() -> None:
    # musalmans-and-money-lenders p. 105: printed shoulder note that no BookAST node carries.
    note = {
        "block_id": "p0105-b0008",
        "page_number": 105,
        "type": "margin_note",
        "tagged_text": "Famine Commission's conclusions on alienations made to money-lenders.",
    }
    body = {"block_id": "p0105-b0006", "page_number": 105, "type": "body", "tagged_text": "Fifteen years ago, when"}
    residue = {**note, "block_id": "p0105-b0009", "type": "scanner_residue"}
    ast_doc = _ast([{"kind": "paragraph", "block_ids": ["p0105-b0006"], "tagged_text": "Fifteen years ago, when"}])
    missing = ai.find_content_blocks_missing_from_ast(ast_doc, [body, note, residue])
    assert [b["block_id"] for b in missing] == ["p0105-b0008"]

    # A heading carries no block id in BookAST, so its text is enough to count as present.
    heading = {
        "block_id": "p0009-b0001",
        "page_number": 9,
        "type": "heading",
        "tagged_text": "OPEN LETTERS TO LORD CURZON",
    }
    with_heading = _ast([{"kind": "heading", "tagged_text": "OPEN LETTERS TO LORD CURZON"}])
    assert ai.find_content_blocks_missing_from_ast(with_heading, [heading]) == []


def test_bare_body_callouts_skip_fractions_and_note_labels() -> None:
    # history-and-economics-indian-famines-loveday-1914 p. 28: callout to an unlinked back-of-book note.
    ast_doc = _ast(
        [
            {"kind": "paragraph", "page_number": 28, "tagged_text": "than in those of dynastic decay.<sup>3</sup>"},
            {
                "kind": "paragraph",
                "page_number": 30,
                "tagged_text": "weighs, when dry, about 42 <sup>1</sup><sub>2</sub> lb",
            },
            {"kind": "paragraph", "page_number": 31, "tagged_text": "<sup>4</sup> Not until the seventeenth century"},
        ]
    )
    hits = ai.find_bare_body_callouts(ast_doc)
    assert [p for p, _ in hits] == [28]


def test_footnote_spill_detector_finds_early_travels_page_26() -> None:
    footnote = {
        "note_id": "sec-05-fn-004",
        "page_number": 25,
        "end_page": 25,
        "tagged_text": "and once they had seen the Emperor, Newbery would doubtless be anxious to",
    }
    page_26 = [
        {
            "block_id": "p0026-b0003",
            "page_number": 26,
            "type": "body",
            "bbox": [75, 78, 898, 355],
            "plain_text": "excursion, they slipped",
        },
        {
            "block_id": "p0026-b0005",
            "page_number": 26,
            "type": "body",
            "bbox": [75, 549, 898, 688],
            "plain_text": "start for home. Moreover,",
        },
    ]
    hits = ai.find_footnote_spills_into_body(_ast([], [footnote]), page_26)
    assert [h["block_id"] for h in hits] == ["p0026-b0005"]

    # Once the continuation is typed as an unnumbered footnote, nothing is reported.
    fixed = [page_26[0], {**page_26[1], "type": "footnote", "note_label": None}]
    assert ai.find_footnote_spills_into_body(_ast([], [footnote]), fixed) == []


def test_severed_paragraph_across_a_plate_is_reported_but_sentence_ends_are_not() -> None:
    # comprehensive-history-india-v1 pp. 155-156: a woodcut sits between the two halves.
    split = _ast(
        [
            {"kind": "paragraph", "page_number": 155, "tagged_text": "when his father died he was only in his"},
            {"kind": "figure", "page_number": 155},
            {"kind": "page_anchor", "page_number": 156},
            {"kind": "paragraph", "page_number": 156, "tagged_text": "fourteenth year. When the melancholy tidings"},
        ]
    )
    assert [p for p, _ in ai.find_severed_paragraphs(split)] == [156]
    whole = _ast(
        [
            {"kind": "paragraph", "tagged_text": "The siege ended."},
            {"kind": "paragraph", "tagged_text": "and the garrison marched out."},
        ]
    )
    assert ai.find_severed_paragraphs(whole) == []


def test_spill_detector_checks_every_note_type_block_not_just_the_first() -> None:
    # Gemini review, early-history-of-india-1924 pp. 482-483: the page also carried an unnumbered continuation
    # of its own note 1, and the detector stopped there, missing note 2's two-column spill typed as body.
    footnote = {
        "note_id": "n2",
        "page_number": 482,
        "end_page": 482,
        "tagged_text": "Nanya was contemporary with Vijayasena in the",
    }
    page = [
        {
            "block_id": "p0483-b0010",
            "page_number": 483,
            "type": "body",
            "bbox": [42, 549, 385, 590],
            "plain_text": "eleventh and beginning of the twelfth century",
        },
        {
            "block_id": "p0483-b0015",
            "page_number": 483,
            "type": "footnote",
            "note_label": None,
            "bbox": [36, 835, 754, 878],
            "plain_text": "The lakshana, or emblem",
        },
    ]
    assert [h["block_id"] for h in ai.find_footnote_spills_into_body(_ast([], [footnote]), page)] == ["p0483-b0010"]


def test_callout_detector_only_skips_real_contents_and_index_sections() -> None:
    body = {"kind": "paragraph", "page_number": 300, "tagged_text": "a hymn to the dawn goddess.<sup>3</sup>"}
    assert ai.find_bare_body_callouts(_ast([body], title="Appendix IV. The Contents of the Rig-Veda"))
    assert not ai.find_bare_body_callouts(_ast([body], title="INDEX"))
    assert not ai.find_bare_body_callouts(_ast([body], title="Table of Contents & Orthography Note"))


def test_missing_check_uses_ids_for_margin_notes_and_ignores_bare_section_heads() -> None:
    # Adversarial review: "CHAPTER II. May 20, &c." is printed on many pages, so a text match hid each lost copy.
    ast_doc = _ast(
        [
            {
                "kind": "paragraph",
                "block_ids": ["p0143-b0004"],
                "tagged_text": "x",
                "margin_notes": [{"block_id": "p0143-b0003", "tagged_text": "CHAPTER II. May 20, &c."}],
            }
        ]
    )
    lost = {
        "block_id": "p0144-b0003",
        "page_number": 144,
        "type": "margin_note",
        "tagged_text": "CHAPTER II. May 20, &c.",
    }
    bare = {"block_id": "p0314-b0003", "page_number": 314, "type": "margin_note", "tagged_text": "CHAPTER XVIII."}
    assert [b["block_id"] for b in ai.find_content_blocks_missing_from_ast(ast_doc, [lost, bare])] == ["p0144-b0003"]


def test_prose_below_a_footnote_on_the_same_page_is_a_suspect() -> None:
    # Second adversarial review (musalmans-and-money-lenders p. 105): the quotation inside footnote † was typed
    # as a blockquote below the note and published as main text.
    page = [
        {
            "block_id": "p0105-b0006",
            "page_number": 105,
            "type": "body",
            "bbox": [115, 252, 903, 689],
            "plain_text": "Fifteen years ago",
        },
        {
            "block_id": "p0105-b0009",
            "page_number": 105,
            "type": "footnote",
            "bbox": [360, 755, 902, 798],
            "plain_text": "† The available information",
        },
        {
            "block_id": "p0105-b0010",
            "page_number": 105,
            "type": "blockquote",
            "bbox": [124, 799, 904, 888],
            "plain_text": "In the Punjab the sale",
        },
    ]
    assert [b["block_id"] for b in ai.find_prose_below_footnotes(page)] == ["p0105-b0010"]


def test_a_block_published_twice_is_counted() -> None:
    # Opus audit: speeches-writings-sarojini-naidu printed the Gokhale poem at the end of one chapter and again in
    # the next. Every block must appear in exactly one place.
    ast_doc = {
        "sections": [
            {
                "title": "A",
                "nodes": [{"kind": "verse", "block_id": "p0067-b0007", "tagged_text": "x"}],
                "footnotes": [],
            },
            {
                "title": "B",
                "nodes": [
                    {"kind": "verse", "block_id": "p0067-b0007", "tagged_text": "x"},
                    {
                        "kind": "paragraph",
                        "block_ids": ["p0067-b0008"],
                        "tagged_text": "y",
                        "margin_notes": [{"block_id": "p0067-b0009", "tagged_text": "m"}],
                    },
                ],
                "footnotes": [
                    {
                        "note_id": "n",
                        "source_block_ids": ["p0067-b0010"],
                        "linked_from_block_id": "p0067-b0008",
                        "tagged_text": "f",
                    }
                ],
            },
        ]
    }
    assert ai.find_blocks_published_twice(ast_doc) == ["p0067-b0007"]


def test_prompt_text_and_glued_injected_words_are_counted(tmp_path) -> None:
    # Opus audit: english-factories-india-1661-1664-vol-11 p. 193 published "plundSubject: [Akshara Archival
    # Transcription System Constitution]eringe": the reader copied a line of its own instructions into the text.
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / "page_extract_system.md").write_text(
        "# [Akshara Archival Transcription System Constitution]\n", encoding="utf-8"
    )
    phrases = ai.load_prompt_phrases(prompts)
    leaked = _ast(
        [
            {
                "kind": "paragraph",
                "tagged_text": "from plundSubject: [Akshara Archival Transcription System Constitution]eringe",
            }
        ]
    )
    assert ai.count_prompt_text_leaks(leaked, phrases) == 1
    assert ai.count_prompt_text_leaks(_ast([{"kind": "paragraph", "tagged_text": "from plunderinge"}]), phrases) == 0
    glued = _ast(
        [
            {"kind": "paragraph", "page_number": 167, "tagged_text": "see the Bombay rollGazetteer : Surat"},
            {"kind": "paragraph", "page_number": 3, "tagged_text": "Mr. McDonald and MacGregor of the iPhone"},
        ]
    )
    assert [w for _, w in ai.find_glued_words(glued)] == ["rollGazetteer"]


def test_missing_check_reads_only_sections_never_quality_summary() -> None:
    # economic-life-bengal-district-faridpur-1916 p. 160: a scan-checked correction retyped this sentence as a
    # table title, the compiler dropped it, and its id survived only in the correction log under quality_summary.
    lost = {
        "block_id": "p0160-b0012",
        "page_number": 160,
        "type": "table_caption",
        "tagged_text": "Of others (chiefly Christians) 70 per cent. of families were free from debt and only 30 per "
        "cent. indebted.",
    }
    ast_doc = {
        **_ast([{"kind": "paragraph", "block_ids": ["p0160-b0011"], "tagged_text": "x"}]),
        "quality_summary": {"corrections": {"applied": [{"block_id": "p0160-b0012"}]}},
    }
    assert [b["block_id"] for b in ai.find_content_blocks_missing_from_ast(ast_doc, [lost])] == ["p0160-b0012"]


def test_missing_check_covers_table_rows_titles_and_figures() -> None:
    # Gemini audit: table titles, table rows and illustrations were never checked. famines-and-land-assessments
    # p. 313 is the right half of a two-page table: each row is stitched to its p. 312 row and kept as its
    # `right_block_id`. A printer's ornament dropped on purpose is listed in the section's `discarded_blocks`.
    title = {
        "block_id": "p0314-b0003",
        "page_number": 314,
        "type": "table_caption",
        "tagged_text": "TABLE III. Excise",
    }
    right_row = {
        "block_id": "p0313-b0007",
        "page_number": 313,
        "type": "table_row",
        "tagged_text": "309 | 4,92,859 | 113 | 3,32,029 | 49 | 1,98,637",
    }
    lost_row = {**right_row, "block_id": "p0313-b0008", "tagged_text": "2 | 4,287 | 2 | 3,979 | ... | 443 | 1,77,834"}
    ornament = {
        "block_id": "p0101-b0004",
        "page_number": 101,
        "type": "illustration",
        "tagged_text": "Decorative typographic tailpiece ornament depicting a mythical sea serpent",
    }
    lost_figure = {**ornament, "block_id": "p0102-b0004", "tagged_text": "Map of the Coromandel coast and Golconda"}
    table = {
        "kind": "table",
        "caption": "TABLE III. Excise",
        "header_rows": [],
        "body_rows": [{"block_id": "p0312-b0008", "right_block_id": "p0313-b0007", "cells": []}],
    }
    ast_doc = _ast([table])
    ast_doc["sections"][0]["discarded_blocks"] = [{"block_id": "p0101-b0004", "reason": "printer_ornament"}]
    missing = ai.find_content_blocks_missing_from_ast(ast_doc, [title, right_row, lost_row, ornament, lost_figure])
    assert [b["block_id"] for b in missing] == ["p0314-b0003", "p0313-b0008", "p0102-b0004"]


def test_published_twice_reads_title_and_spread_ids() -> None:
    # Adversarial review: a title carried in a table's caption_block_ids and again as a paragraph was not seen.
    ast_doc = _ast(
        [
            {"kind": "table", "caption_block_ids": ["p0314-b0004"], "body_rows": [{"right_block_id": "p0313-b0007"}]},
            {"kind": "paragraph", "block_ids": ["p0314-b0004", "p0313-b0007"], "tagged_text": "TABLE III. Excise"},
        ]
    )
    assert ai.find_blocks_published_twice(ast_doc) == ["p0313-b0007", "p0314-b0004"]


def test_figure_orientation_parity_and_caption_contradiction_validators() -> None:
    pages = [
        {"page_number": 68, "page_orientation": "rotated_cw_90"},
        {"page_number": 138, "page_orientation": "rotated_ccw_90"},
    ]
    blocks = [
        # while-sewing-sandals p.68 parity conflict: sideways page + upside_down figure_orientation
        {
            "block_id": "p0068-b0001",
            "page_number": 68,
            "type": "illustration",
            "bbox": [113, 115, 879, 846],
            "figure_orientation": "upside_down",
        },
        {
            "block_id": "p0068-b0002",
            "page_number": 68,
            "type": "caption",
            "bbox": [389, 885, 631, 908],
        },
        # clean modern-religious p.138: rotated_ccw_90 with right-side vertical caption -> NOT flagged
        {
            "block_id": "p0138-b0002",
            "page_number": 138,
            "type": "illustration",
            "bbox": [89, 558, 879, 913],
        },
        {
            "block_id": "p0138-b0003",
            "page_number": 138,
            "type": "caption",
            "bbox": [896, 656, 944, 811],
        },
    ]
    assert [c["block_id"] for c in ai.find_figure_orientation_parity_conflicts(pages, blocks)] == ["p0068-b0001"]

    # early-history p.494 & while-sewing-sandals p.244: rotated_cw_90 + right-margin vertical caption OR bottom horizontal caption
    side_pages = [
        {"page_number": 494, "page_orientation": "rotated_cw_90"},
        {"page_number": 244, "page_orientation": "rotated_cw_90"},
    ]
    side_blocks = [
        {"block_id": "p0494-b0001", "page_number": 494, "type": "illustration", "bbox": [92, 42, 876, 908]},
        {"block_id": "p0494-b0002", "page_number": 494, "type": "caption", "bbox": [342, 942, 929, 977]},
        {"block_id": "p0244-b0001", "page_number": 244, "type": "illustration", "bbox": [106, 108, 895, 876]},
        {"block_id": "p0244-b0002", "page_number": 244, "type": "caption", "bbox": [931, 395, 953, 652]},
    ]
    assert [c["block_id"] for c in ai.find_figure_orientation_caption_contradictions(side_pages, side_blocks)] == [
        "p0244-b0001",
        "p0494-b0001",
    ]

    # When `pre_rotation_applied` + `page_orientation` cancel to `upright` (people-of-india p.635), never flag
    cancelled_pages = [
        {"page_number": 635, "page_orientation": "rotated_cw_90", "pre_rotation_applied": "rotated_ccw_90"}
    ]
    cancelled_blocks = [
        {"block_id": "p0635-b0001", "page_number": 635, "type": "caption", "bbox": [892, 425, 908, 583]},
        {"block_id": "p0635-b0002", "page_number": 635, "type": "illustration", "bbox": [145, 181, 868, 822]},
    ]
    assert ai.find_figure_orientation_caption_contradictions(cancelled_pages, cancelled_blocks) == []


def test_bucket_a_ast_and_ir_detectors_notes_tables_transposed_and_plate_captions() -> None:
    # 1. Notes starting with their own label (people-of-india, loveday, letters-from-malabar) vs clean & enumerated list
    notes_ast = _ast(
        [],
        footnotes=[
            {
                "note_id": "fn1",
                "page_number": 44,
                "label": "*",
                "tagged_text": "[<sup>*</sup> The geographical isolation",
            },
            {"note_id": "fn2", "page_number": 34, "label": "b", "tagged_text": "<i>(b) Investigador Portuguez</i>"},
            {"note_id": "fn3", "page_number": 18, "label": "(a)", "tagged_text": "<sup>(<i>a</i>)</sup> Census Report"},
            {"note_id": "fn4", "page_number": 42, "label": "(1)", "tagged_text": "(<sup>1</sup>) Rome."},
            # Clean leave-alone cases: Bible citation & inline enumerated list & editorial Note
            {"note_id": "fn5", "page_number": 33, "label": "1", "tagged_text": "1 Kings iii. 25."},
            {"note_id": "fn6", "page_number": 408, "label": "1", "tagged_text": "(1) East Indian; (2) G.I.P."},
            {"note_id": "fn7", "page_number": 150, "label": "Note", "tagged_text": "NOTE.—Includes cantonment."},
        ],
    )
    assert [h["note_id"] for h in ai.find_notes_starting_with_own_label(notes_ast)] == ["fn1", "fn2", "fn3", "fn4"]

    # 2. Paragraphs split across floating tables (dutt-victorian pp. 146->147) vs closed sentence before table
    split_tbl_ast = _ast(
        [
            {"kind": "paragraph", "page_number": 146, "tagged_text": "But im-"},
            {"kind": "table", "page_number": 147},
            {"kind": "page_anchor", "page_number": 147},
            {"kind": "paragraph", "page_number": 147, "tagged_text": "mediately after the settlement"},
            {"kind": "paragraph", "page_number": 148, "tagged_text": "The returns were complete."},
            {"kind": "table", "page_number": 148},
            {"kind": "paragraph", "page_number": 148, "tagged_text": "and yet nothing changed."},
        ]
    )
    assert [p for p, _ in ai.find_paragraphs_split_by_table(split_tbl_ast)] == [147]

    # 3. Page-wide transposed upright bbox pages (v05b) vs sideways rotated page
    pages = [
        {"page_number": 28, "page_orientation": "upright"},
        {"page_number": 134, "page_orientation": "rotated_cw_90"},
        {"page_number": 29, "page_orientation": "upright"},
    ]
    blocks = [
        *[
            {
                "page_number": 28,
                "type": "body",
                "bbox": [100 + i * 90, 50, 150 + i * 90, 900],
                "plain_text": f"Transposed paragraph {i} on upright leaf.",
            }
            for i in range(4)
        ],
        *[
            {
                "page_number": 134,
                "type": "body",
                "bbox": [100 + i * 90, 50, 150 + i * 90, 900],
                "plain_text": f"Sideways paragraph {i} on rotated leaf.",
            }
            for i in range(4)
        ],
        *[
            {
                "page_number": 29,
                "type": "body",
                "bbox": [80, 100 + i * 150, 900, 200 + i * 150],
                "plain_text": f"Normal horizontal paragraph {i}.",
            }
            for i in range(4)
        ],
    ]
    assert [h["page_number"] for h in ai.find_transposed_upright_pages(pages, blocks)] == [28]

    # 4. Plate captions overlapping another figure's bbox (madras-ii p. 17)
    plate_ast = _ast(
        [
            {
                "kind": "figure",
                "figure_id": "fig-001",
                "page_number": 17,
                "bbox": [100, 100, 900, 480],
                "caption_plain": "Fig 34. Fig 35.",
            },
            {
                "kind": "figure",
                "figure_id": "fig-002",
                "page_number": 17,
                "bbox": [100, 535, 900, 901],
                "caption_plain": "",
            },
        ]
    )
    ir_caps = [
        {"page_number": 17, "type": "caption", "bbox": [400, 490, 550, 520], "plain_text": "Fig 34."},
        {"page_number": 17, "type": "caption", "bbox": [400, 560, 550, 590], "plain_text": "Fig 35."},
    ]
    ov = ai.find_plate_caption_overlaps(plate_ast, ir_caps)
    assert len(ov) == 1 and ov[0]["figure_id"] == "fig-001" and ov[0]["other_figure_id"] == "fig-002"


def test_bucket_a_rendered_output_counters_and_pdf_overlap_inspector(tmp_path) -> None:
    import zipfile

    import pymupdf as fitz

    from akshara.validation.compiled_edition import (
        count_ast_escaped_pseudo_tags,
        count_false_unlinked_note_stamps,
        count_fragmented_index_blocks,
        count_html_heading_level_skips,
        count_typst_same_page_duplicate_footnotes,
        inspect_print_pdf_overlaps,
    )

    # 1. Escaped pseudo-tags (speeches-writings-sarojini-naidu p. 450)
    esc_ast = _ast([{"kind": "paragraph", "tagged_text": "<sc>D&lt;small>R.&lt;/small> Francois</sc>"}])
    assert count_ast_escaped_pseudo_tags(esc_ast) == 2
    assert count_ast_escaped_pseudo_tags(_ast([{"kind": "paragraph", "tagged_text": "x &lt; 5 &amp; y"}])) == 0

    # 2. Duplicate same-page #footnote in .typ vs legitimate cross-page repeat
    typ_same = (
        '#chapter("", [Ch], [Ch])\n'
        '#pm("10", hair: false)Alpha#footnote(numbering: _ => [\\*])[#h(0.3em)Includes cantonment\\.] '
        "Beta#footnote(numbering: _ => [\\*])[#h(0.3em)Includes cantonment\\.]\n"
        '#pm("11", hair: false)Gamma#footnote(numbering: _ => [\\*])[#h(0.3em)Includes cantonment\\.]\n'
    )
    assert count_typst_same_page_duplicate_footnotes(typ_same) == 1

    # 3. False [Unlinked note stamps, fragmented index blocks, post-reading heading skips
    ed = tmp_path / "ed"
    (ed / "print").mkdir(parents=True)
    (ed / "html").mkdir(parents=True)
    (ed / "epub").mkdir(parents=True)
    (ed / "web" / "chapters").mkdir(parents=True)
    (ed / "web" / "hugo" / "chapters").mkdir(parents=True)
    fn_ast = _ast([], footnotes=[{"note_id": "n1", "label": "Note", "is_unlinked": False, "tagged_text": "Note.—x"}])
    (ed / "print" / "b.typ").write_text(
        '#chapter("", [Index], [Index])\n#book-index[a]\n#book-index[b]\n#end-notes[Note [Unlinked note, p. 1] x]\n',
        encoding="utf-8",
    )
    (ed / "html" / "b.html").write_text(
        '<section class="chapter"><ul class="index"><li>a</li></ul><ul class="index"><li>b</li></ul>'
        '<aside class="notes"><li>Note [Unlinked note, p. 1]</li></aside></section>',
        encoding="utf-8",
    )
    with zipfile.ZipFile(ed / "epub" / "b.epub", "w") as zf:
        zf.writestr(
            "EPUB/text/01-idx.xhtml",
            '<ul class="index"><li>a</li></ul><ul class="index"><li>b</li></ul><aside>[Unlinked note, p. 1]</aside>',
        )
    (ed / "web" / "chapters" / "01.html").write_text("<h1>Ch</h1><h4>Deep</h4><h2>Back</h2>", encoding="utf-8")
    (ed / "web" / "hugo" / "chapters" / "01.md").write_text("---\ntitle: Ch\n---\n<h4>Deep</h4>\n", encoding="utf-8")

    assert count_false_unlinked_note_stamps(fn_ast, ed) == 3
    assert count_fragmented_index_blocks(ed) == 3
    assert count_html_heading_level_skips(ed) == 2

    # 4. Print PDF text/table overlap inspector (v03 logic)
    pdf_path = ed / "print" / "b.pdf"
    doc = fitz.open()
    pg = doc.new_page(width=432, height=648)
    pg.insert_text((72, 100), "ARTICLE", fontsize=6.5)
    pg.insert_text((82, 100), "PORTED", fontsize=6.5)
    pg2 = doc.new_page(width=432, height=648)
    pg2.insert_text((72, 100), "Clean left", fontsize=11.0)
    pg2.insert_text((250, 100), "Clean right", fontsize=11.0)
    doc.save(pdf_path)
    doc.close()

    ov = inspect_print_pdf_overlaps(pdf_path)
    assert ov["table_overlap_pages"] == 1
    assert ov["overlap_pages"] == 1
    assert ov["offpage_pages"] == 0


def test_repair_transposed_upright_page_bboxes_fixes_upright_only_and_keeps_sideways_and_prefixes() -> None:
    from akshara.proofing.corrections import prepare_post_correction_blocks, repair_transposed_upright_page_bboxes

    pages = [
        {"page_number": 484, "page_orientation": "upright"},
        {"page_number": 134, "page_orientation": "rotated_cw_90"},
        {"page_number": 132, "page_orientation": "upright"},
    ]
    blocks = [
        # Page 484: mixed horizontal prefix + transposed body & margin_notes (early-history p. 484 pattern)
        {"block_id": "p0484-b1", "page_number": 484, "type": "folio", "bbox": [257, 56, 307, 70], "plain_text": "436"},
        {
            "block_id": "p0484-b2",
            "page_number": 484,
            "type": "body",
            "bbox": [88, 88, 990, 120],
            "plain_text": "Already horizontal opening line on the page.",
        },
        {
            "block_id": "p0484-b3",
            "page_number": 484,
            "type": "margin_note",
            "bbox": [230, 8, 294, 219],
            "plain_text": "The Sena royal family originally Brahman.",
        },
        {
            "block_id": "p0484-b4",
            "page_number": 484,
            "type": "body",
            "bbox": [226, 91, 421, 989],
            "plain_text": "Mr. Bhandarkar is perfectly right in this view.",
        },
        {
            "block_id": "p0484-b5",
            "page_number": 484,
            "type": "margin_note",
            "bbox": [428, 8, 482, 217],
            "plain_text": "Earliest seat of the Sena family.",
        },
        {
            "block_id": "p0484-b6",
            "page_number": 484,
            "type": "body",
            "bbox": [430, 91, 610, 989],
            "plain_text": "Another paragraph emitted in [y0, x0, y1, x1] coordinates.",
        },
        # Page 134: genuine rotated_cw_90 sideways table page -> MUST remain untouched
        {
            "block_id": "p0134-b1",
            "page_number": 134,
            "type": "table_row",
            "bbox": [100, 50, 140, 900],
            "plain_text": "Baluchistan | 100 | 200",
        },
        {
            "block_id": "p0134-b2",
            "page_number": 134,
            "type": "table_row",
            "bbox": [145, 50, 185, 900],
            "plain_text": "Madras States | 300 | 400",
        },
        {
            "block_id": "p0134-b3",
            "page_number": 134,
            "type": "table_row",
            "bbox": [190, 50, 230, 900],
            "plain_text": "Total | 400 | 600",
        },
        {
            "block_id": "p0134-b4",
            "page_number": 134,
            "type": "footnote",
            "bbox": [240, 50, 280, 900],
            "plain_text": "* Census figure as modified.",
        },
        # Page 132: normal upright page with two tall 2-column footnotes (median h/w <= 2.5) -> MUST remain untouched
        {
            "block_id": "p0132-b1",
            "page_number": 132,
            "type": "body",
            "bbox": [218, 77, 936, 218],
            "plain_text": "Alexander marched down the Indus valley.",
        },
        {
            "block_id": "p0132-b2",
            "page_number": 132,
            "type": "body",
            "bbox": [218, 222, 936, 282],
            "plain_text": "Philippos was then appointed satrap.",
        },
        {
            "block_id": "p0132-b3",
            "page_number": 132,
            "type": "footnote",
            "bbox": [212, 292, 564, 862],
            "plain_text": "1 These details are taken from Curtius ix.",
        },
        {
            "block_id": "p0132-b4",
            "page_number": 132,
            "type": "footnote",
            "bbox": [588, 296, 937, 864],
            "plain_text": "were forgotten and much confusion arose.",
        },
    ]

    repaired = repair_transposed_upright_page_bboxes(blocks, pages)
    by_id = {b["block_id"]: b["bbox"] for b in repaired}
    # Upright page 484: already-horizontal prefix preserved, transposed blocks swapped to [x0, y0, x1, y1]
    assert by_id["p0484-b1"] == [257, 56, 307, 70]
    assert by_id["p0484-b2"] == [88, 88, 990, 120]
    assert by_id["p0484-b3"] == [8, 230, 219, 294]
    assert by_id["p0484-b4"] == [91, 226, 989, 421]
    assert by_id["p0484-b5"] == [8, 428, 217, 482]
    assert by_id["p0484-b6"] == [91, 430, 989, 610]
    # Sideways page 134 and tall-2col page 132 are completely untouched
    assert by_id["p0134-b1"] == [100, 50, 140, 900]
    assert by_id["p0132-b3"] == [212, 292, 564, 862]
    assert by_id["p0132-b4"] == [588, 296, 937, 864]
    # Detector confirms 0 remaining transposed upright pages
    assert ai.find_transposed_upright_pages(pages, repaired) == []
    # Original input blocks were never mutated in place (`D1`)
    assert blocks[3]["bbox"] == [226, 91, 421, 989]
    # Wired through `prepare_post_correction_blocks`
    prep_input = [{**b, "tagged_text": b["plain_text"]} for b in blocks]
    prep_blocks, _ = prepare_post_correction_blocks(prep_input, [], pages=pages)
    assert ai.find_transposed_upright_pages(pages, prep_blocks) == []


def test_validate_compiled_edition_flags_escaped_html_pseudo_tags(tmp_path) -> None:
    import json

    from akshara.validation.compiled_edition import validate_compiled_edition

    ed_dir = tmp_path / "ed"
    ed_dir.mkdir()
    bad_ast = {
        "schema_version": "akshara.book_ast.v1",
        "book_id": "test-book",
        "metadata": {"title": "Test", "authors": ["Author"]},
        "sections": [
            {
                "slug": "01-ch",
                "title": "Chapter I",
                "nodes": [
                    {
                        "kind": "paragraph",
                        "page_number": 450,
                        "tagged_text": "&lt;small&gt;DR.&lt;/small&gt; Francois was present.",
                    }
                ],
                "footnotes": [],
            }
        ],
    }
    (ed_dir / "book_ast.json").write_text(json.dumps(bad_ast), encoding="utf-8")
    report = validate_compiled_edition(ed_dir)
    assert any(e["code"] == "escaped_html_pseudo_tag" for e in report["errors"])

    bad_ast["sections"][0]["nodes"][0]["tagged_text"] = "DR. Francois was present."
    (ed_dir / "book_ast.json").write_text(json.dumps(bad_ast), encoding="utf-8")
    clean_report = validate_compiled_edition(ed_dir)
    assert not any(e["code"] == "escaped_html_pseudo_tag" for e in clean_report["errors"])


def test_prose_below_footnotes_handles_side_by_side_sideways_footer_notes() -> None:
    # Sideways page with two thin side-by-side footer notes along x=973..994; body prose sits above at x=926..970.
    sideways_page = [
        {
            "block_id": "p0194-b0042",
            "page_number": 194,
            "type": "body",
            "bbox": [926, 260, 945, 372],
            "plain_text": "Note above footer.",
        },
        {
            "block_id": "p0194-b0043",
            "page_number": 194,
            "type": "body",
            "bbox": [944, 260, 970, 684],
            "plain_text": "Second line above footer.",
        },
        {
            "block_id": "p0194-b0044",
            "page_number": 194,
            "type": "footnote",
            "bbox": [973, 179, 994, 606],
            "plain_text": "1 First side-by-side footer note.",
        },
        {
            "block_id": "p0194-b0045",
            "page_number": 194,
            "type": "footnote",
            "bbox": [975, 768, 992, 988],
            "plain_text": "2 Second side-by-side footer note.",
        },
    ]
    assert ai.find_prose_below_footnotes(sideways_page) == []

    # A prose block actually below the sideways footer (x0 > 975) is still flagged.
    with_spill = [
        *sideways_page,
        {
            "block_id": "p0194-b0046",
            "page_number": 194,
            "type": "body",
            "bbox": [996, 260, 1000, 684],
            "plain_text": "Spilled prose below sideways footer.",
        },
    ]
    assert [b["block_id"] for b in ai.find_prose_below_footnotes(with_spill)] == ["p0194-b0046"]


def test_duplicate_adjacent_callouts_detected_and_gated(tmp_path) -> None:
    import json

    from akshara.validation.compiled_edition import validate_compiled_edition

    bad_ast = {
        "schema_version": "akshara.book_ast.v1",
        "book_id": "test-book",
        "metadata": {"title": "Test", "authors": ["Author"]},
        "sections": [
            {
                "slug": "01-ch",
                "title": "Chapter I",
                "nodes": [
                    {
                        "kind": "heading",
                        "page_number": 214,
                        "tagged_text": "(<i>O.C.</i> 1690).<sup>[[NOTE:sec-06-fn-098:1:2]]</sup><sup>[[NOTE:sec-06-fn-098:2:2]]</sup>",
                    },
                    {
                        "kind": "paragraph",
                        "page_number": 215,
                        "tagged_text": "Two distinct adjacent notes are legal.<sup>[[NOTE:sec-06-fn-099:1:*]]</sup><sup>[[NOTE:sec-06-fn-100:1:†]]</sup>",
                    },
                ],
                "footnotes": [],
            }
        ],
    }
    hits = ai.find_duplicate_adjacent_callouts(bad_ast)
    assert len(hits) == 1
    assert hits[0]["note_id"] == "sec-06-fn-098"

    ed_dir = tmp_path / "ed"
    ed_dir.mkdir()
    (ed_dir / "book_ast.json").write_text(json.dumps(bad_ast), encoding="utf-8")
    report = validate_compiled_edition(ed_dir)
    assert any(e["code"] == "duplicate_adjacent_callout" for e in report["errors"])

    bad_ast["sections"][0]["nodes"][0]["tagged_text"] = "(<i>O.C.</i> 1690).<sup>[[NOTE:sec-06-fn-098:1:2]]</sup>"
    assert ai.find_duplicate_adjacent_callouts(bad_ast) == []
    (ed_dir / "book_ast.json").write_text(json.dumps(bad_ast), encoding="utf-8")
    clean_report = validate_compiled_edition(ed_dir)
    assert not any(e["code"] == "duplicate_adjacent_callout" for e in clean_report["errors"])

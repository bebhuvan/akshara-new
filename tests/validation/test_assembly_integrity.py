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

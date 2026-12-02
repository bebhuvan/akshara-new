"""Proofing tests for block-correction anchor safety, hyphen-override preservation, and table-cell guards."""

from __future__ import annotations

from pathlib import Path

from akshara.core.atomic import atomic_write_json


def test_prepare_post_correction_blocks_preserves_set_text_hyphen_overrides(tmp_path: Path):
    """M4 R1 B2: explicit `set_text` hyphen restoration/joining must survive `resolve_book_line_wraps`
    even when `evidence/witnesses/` or `ir/line_wraps.json` recorded an opposite wrap verdict,
    while untouched soft-wraps in other `set_text` blocks still resolve normally.
    """
    from akshara.proofing.corrections import prepare_post_correction_blocks

    run_dir = tmp_path / "run"
    witness_dir = run_dir / "evidence" / "witnesses"
    ir_dir = run_dir / "ir"
    witness_dir.mkdir(parents=True)
    ir_dir.mkdir(parents=True)

    # Witness file has physical line-end hyphens for both Can-Channa and experi-ence.
    (witness_dir / "page_0001.txt").write_text(
        "the Governour for Can-\nChanna and universal experi-\nence in North-\nWest.\n",
        encoding="utf-8",
    )
    # Saved line_wraps.json recorded join verdicts for Can-Channa and a prior join for alpha-beta.
    atomic_write_json(
        ir_dir / "line_wraps.json",
        {
            "version": "line-wraps-v2",
            "site_count": 2,
            "verdicts": {"join": 2},
            "sites": [
                {"block_id": "p0001-b0001", "page_number": 1, "left": "Can", "right": "Channa", "verdict": "join"},
                {"block_id": "p0001-b0003", "page_number": 1, "left": "alpha", "right": "beta", "verdict": "join"},
            ],
        },
    )

    # Add enough corpus joined occurrences so `_judge_pair` wants to join `Can-Channa`, `experi-ence`,
    # and wants to keep `alpha-beta` hyphenated.
    raw_blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "tagged_text": "the Governour for CanChanna waited.",
            "plain_text": "the Governour for CanChanna waited.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 2,
            "type": "body",
            "tagged_text": "Tirhšt and universal experi-<unclear>e</unclear>nce.",
            "plain_text": "Tirhšt and universal experi-ence.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0003",
            "page_number": 1,
            "reading_order": 3,
            "type": "body",
            "tagged_text": "The alpha-beta constant.",
            "plain_text": "The alpha-beta constant.",
            "style_spans": [],
        },
        {
            "block_id": "p0002-b0001",
            "page_number": 2,
            "reading_order": 1,
            "type": "body",
            "tagged_text": "CanChanna CanChanna experience experience alpha-beta alpha-beta.",
            "plain_text": "CanChanna CanChanna experience experience alpha-beta alpha-beta.",
            "style_spans": [],
        },
    ]
    corrections = [
        {
            "correction_id": "c-can-channa",
            "page_number": 1,
            "block_id_hint": "p0001-b0001",
            "anchor_text": "the Governour for CanChanna waited.",
            "op": "set_text",
            "replacement_tagged_text": "the Governour for Can-Channa waited.",
        },
        {
            "correction_id": "c-unrelated-diacritic",
            "page_number": 1,
            "block_id_hint": "p0001-b0002",
            "anchor_text": "Tirhšt and universal experi-ence.",
            "op": "set_text",
            "replacement_tagged_text": "Tirhūt and universal experi-ence.",
        },
        {
            "correction_id": "c-explicit-join",
            "page_number": 1,
            "block_id_hint": "p0001-b0003",
            "anchor_text": "The alpha-beta constant.",
            "op": "set_text",
            "replacement_tagged_text": "The alphabeta constant.",
        },
    ]

    resolved, _ = prepare_post_correction_blocks(raw_blocks, corrections, run_dir=run_dir)
    by_id = {b["block_id"]: b["plain_text"] for b in resolved}
    assert "Can-Channa" in by_id["p0001-b0001"]
    assert "Tirhūt" in by_id["p0001-b0002"]
    assert "experience" in by_id["p0001-b0002"]
    assert "alphabeta" in by_id["p0001-b0003"]


def test_line_wrap_witness_never_leaks_across_blocks_or_reevals_set_text(tmp_path: Path):
    """M4 R2-B1: a line-end wrap owned by one block (e.g. margin note `Chandra-gupta` or
    `Brahma-kshatra`) must never leak into another block on the same page to strip a printed
    mid-line hyphen, and `prior_reeval` must never re-hyphenate a `set_text`-corrected block
    (e.g. EHI `p0338-b0005` `Chandra-gupta` and `p0483-b0007` `Brahma-kshatra` / `Ballālacharita`).
    """
    from akshara.proofing.corrections import prepare_post_correction_blocks

    run_dir = tmp_path / "run"
    witness_dir = run_dir / "evidence" / "witnesses"
    ir_dir = run_dir / "ir"
    witness_dir.mkdir(parents=True)
    ir_dir.mkdir(parents=True)

    (witness_dir / "page_0338.txt").write_text("Chandra-\ngupta I. acc.\n", encoding="utf-8")
    (witness_dir / "page_0483.txt").write_text("term Brahma-\nkshatra.\nBallāla-\ncharita\n", encoding="utf-8")
    atomic_write_json(
        ir_dir / "line_wraps.json",
        {
            "version": "line-wraps-v2",
            "site_count": 3,
            "verdicts": {"join": 3},
            "sites": [
                {"block_id": "p0338-b0004", "page_number": 338, "left": "Chandra", "right": "gupta", "verdict": "join"},
                {
                    "block_id": "p0483-b0006",
                    "page_number": 483,
                    "left": "Brahma",
                    "right": "kshatra",
                    "verdict": "join",
                },
                {
                    "block_id": "p0483-b0007",
                    "page_number": 483,
                    "left": "Ballāla",
                    "right": "charita",
                    "verdict": "join",
                },
            ],
        },
    )

    raw_blocks = [
        {
            "block_id": "p0338-b0004",
            "page_number": 338,
            "reading_order": 1,
            "type": "margin_note",
            "tagged_text": "Chandragupta I. acc.",
            "plain_text": "Chandragupta I. acc.",
            "style_spans": [],
        },
        {
            "block_id": "p0338-b0005",
            "page_number": 338,
            "reading_order": 2,
            "type": "body",
            "tagged_text": "Certain it is that Chandra-gupta was raised by Tirhšt.",
            "plain_text": "Certain it is that Chandra-gupta was raised by Tirhšt.",
            "style_spans": [],
        },
        {
            "block_id": "p0483-b0006",
            "page_number": 483,
            "reading_order": 1,
            "type": "margin_note",
            "tagged_text": "Meaning of the term <i>Brahmakshatra.</i>",
            "plain_text": "Meaning of the term Brahmakshatra.",
            "style_spans": [],
        },
        {
            "block_id": "p0483-b0007",
            "page_number": 483,
            "reading_order": 2,
            "type": "blockquote",
            "tagged_text": "shown by the term <i>Brahma-kshatra</i> in the <i>Ballālacharita</i> of kshatriyāṇāḿ.",
            "plain_text": "shown by the term Brahma-kshatra in the Ballālacharita of kshatriyāṇāḿ.",
            "style_spans": [],
        },
        # Corpus majority for Chandragupta / Brahmakshatra so a leaking witness WOULD join them.
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "tagged_text": "Chandragupta Chandragupta Chandragupta Brahmakshatra Brahmakshatra Brahmakshatra.",
            "plain_text": "Chandragupta Chandragupta Chandragupta Brahmakshatra Brahmakshatra Brahmakshatra.",
            "style_spans": [],
        },
    ]
    corrections = [
        {
            "correction_id": "c-p0338-b0005",
            "page_number": 338,
            "block_id_hint": "p0338-b0005",
            "anchor_text": "Certain it is that Chandra-gupta was raised by Tirhšt.",
            "op": "set_text",
            "replacement_tagged_text": "Certain it is that Chandra-gupta was raised by Tirhūt.",
        },
        {
            "correction_id": "c-p0483-b0007",
            "page_number": 483,
            "block_id_hint": "p0483-b0007",
            "anchor_text": "shown by the term Brahma-kshatra in the Ballālacharita of kshatriyāṇāḿ.",
            "op": "set_text",
            "replacement_tagged_text": "shown by the term <i>Brahma-kshatra</i> in the <i>Ballālacharita</i> of kshatriyānāṁ.",
        },
    ]

    resolved, _ = prepare_post_correction_blocks(raw_blocks, corrections, run_dir=run_dir)
    by_id = {b["block_id"]: b["plain_text"] for b in resolved}
    assert "Chandra-gupta" in by_id["p0338-b0005"]
    assert "Tirhūt" in by_id["p0338-b0005"]
    assert "Brahma-kshatra" in by_id["p0483-b0007"]
    assert "Ballālacharita" in by_id["p0483-b0007"]
    assert "Ballāla-charita" not in by_id["p0483-b0007"]


def test_destructive_corrections_refuse_partial_or_fuzzy_larger_block_match() -> None:
    """AGENTS.md §B5: drop_residue and residue set_type may only remove text their anchor quotes."""
    from akshara.proofing.corrections import apply_book_corrections

    base_sentence = "Repeated running header fragment followed by a long body paragraph that must never be deleted."
    blocks = [
        {
            "block_id": "p0010-b0001",
            "page_number": 10,
            "reading_order": 1,
            "type": "body",
            "tagged_text": (
                "Repeated running header fragment followed by a long body paragraph that must "
                "never be deleted when a re-extraction merges the two blocks together."
            ),
            "plain_text": (
                "Repeated running header fragment followed by a long body paragraph that must "
                "never be deleted when a re-extraction merges the two blocks together."
            ),
            "style_spans": [],
        },
        {
            "block_id": "p0010-b0002",
            "page_number": 10,
            "reading_order": 2,
            "type": "body",
            "tagged_text": "Exact residue line to drop.",
            "plain_text": "Exact residue line to drop.",
            "style_spans": [],
        },
        {
            "block_id": "p0010-b0003",
            "page_number": 10,
            "reading_order": 3,
            "type": "table_row",
            "tagged_text": "| | | |",
            "plain_text": "| | | |",
            "style_spans": [],
        },
        # Short unquoted trailing clause (+18 chars, SequenceMatcher ratio > 0.91) -> MUST still be refused (N1)
        {
            "block_id": "p0010-b0004",
            "page_number": 10,
            "reading_order": 4,
            "type": "body",
            "tagged_text": f"{base_sentence} The Raja then sent.",
            "plain_text": f"{base_sentence} The Raja then sent.",
            "style_spans": [],
        },
    ]
    corrs = [
        # Partial anchor on hinted merged block -> MUST NOT match (drop_residue)
        {
            "correction_id": "c-drop-partial-hint",
            "page_number": 10,
            "block_id_hint": "p0010-b0001",
            "anchor_text": "Repeated running header fragment followed by a long body paragraph",
            "op": "drop_residue",
        },
        # Partial anchor on fallback (no hint) -> MUST NOT match (set_type -> running_header)
        {
            "correction_id": "c-settype-partial-fallback",
            "page_number": 10,
            "anchor_text": "Repeated running header fragment followed by a long body paragraph",
            "op": "set_type",
            "replacement_type": "running_header",
        },
        # Full-block anchor -> MUST match cleanly
        {
            "correction_id": "c-drop-full",
            "page_number": 10,
            "block_id_hint": "p0010-b0002",
            "anchor_text": "Exact residue line to drop.",
            "op": "drop_residue",
        },
        # Empty anchor on punctuation-only block -> allowed (zero word chars)
        {
            "correction_id": "c-drop-punct-only",
            "page_number": 10,
            "block_id_hint": "p0010-b0003",
            "anchor_text": "",
            "op": "drop_residue",
        },
        # High-similarity (>0.90) anchor missing a short trailing clause -> MUST NOT match (strict containment)
        {
            "correction_id": "c-drop-short-tail-unquoted",
            "page_number": 10,
            "block_id_hint": "p0010-b0004",
            "anchor_text": base_sentence,
            "op": "drop_residue",
        },
    ]
    out, report = apply_book_corrections(blocks, corrs)
    by_id = {b["block_id"]: b for b in out}
    assert by_id["p0010-b0001"]["type"] == "body"
    assert by_id["p0010-b0002"]["type"] == "scanner_residue"
    assert by_id["p0010-b0003"]["type"] == "scanner_residue"
    assert by_id["p0010-b0004"]["type"] == "body"
    assert report["applied"] == 2
    assert report["unmatched"] == 3


def test_set_text_on_table_row_with_cells_fails_loudly_and_validation_catches_silent_noop() -> None:
    """B4: set_text cannot silently leave cells[] untouched on a table_row; retyping clears cells; validator catches loss."""
    import pytest

    from akshara.proofing.corrections import apply_book_corrections
    from akshara.validation.assembly_integrity import find_ineffective_applied_corrections

    row_block = {
        "block_id": "p0158-b0012",
        "page_number": 158,
        "reading_order": 1,
        "type": "table_row",
        "table_role": "data",
        "tagged_text": "Magaram | Caretadagam",
        "plain_text": "Magaram | Caretadagam",
        "cells": [
            {"text": "Magaram", "plain_text": "Magaram", "colspan": 1, "rowspan": 1},
            {"text": "Caretadagam", "plain_text": "Caretadagam", "colspan": 1, "rowspan": 1},
        ],
        "style_spans": [],
    }
    bad_set_text = [
        {
            "correction_id": "c-bad-set-text-on-cells",
            "page_number": 158,
            "block_id_hint": "p0158-b0012",
            "anchor_text": "Magaram | Caretadagam",
            "op": "set_text",
            "replacement_tagged_text": "Magaram | Carctadagam",
        }
    ]
    with pytest.raises(ValueError, match="set_cells"):
        apply_book_corrections([row_block], bad_set_text)

    # Retyping a misclassified table_row into an illustration via set_text is allowed and must clear stale cells[].
    retype_op = [
        {
            "correction_id": "c-retype-table-to-illus",
            "page_number": 158,
            "block_id_hint": "p0158-b0012",
            "anchor_text": "Magaram | Caretadagam",
            "op": "set_text",
            "replacement_type": "illustration",
            "replacement_tagged_text": "Map of Malabar.",
        }
    ]
    retyped, rep_retype = apply_book_corrections([row_block], retype_op)
    assert rep_retype["applied"] == 1
    assert retyped[0]["type"] == "illustration"
    assert "cells" not in retyped[0]

    # Proper set_cells updates cells[] and tagged_text/plain_text together; validator catches stale published AST.
    good_set_cells = [
        {
            "correction_id": "c-good-set-cells",
            "page_number": 158,
            "block_id_hint": "p0158-b0012",
            "anchor_text": "Magaram | Caretadagam",
            "op": "set_cells",
            "replacement_cells": [
                {"text": "Magaram", "colspan": 1, "rowspan": 1},
                {"text": "Carctadagam", "colspan": 1, "rowspan": 1},
            ],
        }
    ]
    fixed, rep_fixed = apply_book_corrections([row_block], good_set_cells)
    assert rep_fixed["applied"] == 1
    assert fixed[0]["cells"][1]["plain_text"] == "Carctadagam"
    assert fixed[0]["plain_text"] == "Magaram | Carctadagam"

    stale_ast = {
        "sections": [
            {
                "nodes": [
                    {
                        "kind": "table",
                        "header_rows": [],
                        "body_rows": [
                            {
                                "block_id": "p0158-b0012",
                                "cells": [
                                    {"plain_text": "Magaram", "tagged_text": "Magaram"},
                                    {"plain_text": "Caretadagam", "tagged_text": "Caretadagam"},
                                ],
                            }
                        ],
                    }
                ],
                "footnotes": [],
            }
        ]
    }
    fresh_ast = {
        "sections": [
            {
                "nodes": [
                    {
                        "kind": "table",
                        "header_rows": [],
                        "body_rows": [
                            {
                                "block_id": "p0158-b0012",
                                "cells": [
                                    {"plain_text": "Magaram", "tagged_text": "Magaram"},
                                    {"plain_text": "Carctadagam", "tagged_text": "Carctadagam"},
                                ],
                            }
                        ],
                    }
                ],
                "footnotes": [],
            }
        ]
    }
    assert len(find_ineffective_applied_corrections(stale_ast, [row_block], fixed, good_set_cells)) == 1
    assert find_ineffective_applied_corrections(fresh_ast, [row_block], fixed, good_set_cells) == []

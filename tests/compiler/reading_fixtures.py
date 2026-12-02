"""Shared synthetic ReadingAST fixtures for D61/D71 multi-format reading tests."""

from __future__ import annotations

from typing import Any

from akshara.compiler.reading_edition import build_reading_edition
from akshara.source.scan_record import describe_scan

SCAN_RECORD = {
    "retrieved_at": "2026-11-23T00:00:00Z",
    "retrieved_from": "https://archive.org/metadata/laysofancientind00dutt/metadata",
    "metadata": {
        "identifier": "laysofancientind00dutt",
        "contributor": "University of California Libraries",
        "scandate": "20080204190147",
        "ppi": "400",
        "camera": "Canon 5D",
        "sponsor": "MSN",
    },
}


def reading_doc(scan: dict[str, Any] | None = SCAN_RECORD) -> dict[str, Any]:
    master = {
        "book_id": "lays-sample",
        "edition_tier": "machine_checked",
        "metadata": {
            "title": "Lays of Ancient India",
            "subtitle": "Selections from Indian Poetry",
            "authors": ["Romesh Chunder Dutt"],
            "publication_year": 1894,
            "imprint": "London: Kegan Paul",
            "archive_id": "laysofancientind00dutt",
            "language": "en",
        },
        "figures_index": [],
        "sections": [
            {
                "section_id": "sec-01",
                "slug": "01-indra",
                "kind": "chapter",
                "title": "I.1. Indra, the Rain-Giver",
                "nodes": [
                    {"kind": "page_anchor", "page_number": 41, "printed_folio": "3"},
                    {"kind": "heading", "level": 1, "tagged_text": "INDRA, THE RAIN-GIVER.", "plain_text": "INDRA."},
                    {
                        "kind": "paragraph",
                        "tagged_text": "Vritra (the cloud) confines the waters #1 [sic] ;<sup>[[NOTE:sec-01-fn-001:1:*]]</sup>",
                    },
                    {"kind": "heading", "level": 3, "tagged_text": "1.", "plain_text": "1."},
                    {
                        "kind": "verse",
                        "block_id": "b1",
                        "page_number": 41,
                        "tagged_text": "I <sc>SING</sc> the lay,\nHow Indra slew!",
                    },
                    {
                        "kind": "table",
                        "column_count": 2,
                        "caption_tagged": "Summary.",
                        "header_rows": [{"cells": [{"tagged_text": "Crop"}, {"tagged_text": "Rs.", "colspan": 3}]}],
                        "body_rows": [
                            {"cells": [{"tagged_text": "Rice"}, {"tagged_text": "4,18,43,575", "align": "right"}]}
                        ],
                    },
                ],
                "footnotes": [{"note_id": "sec-01-fn-001", "label": "*", "tagged_text": "Muir’s Texts, p. 79."}],
            }
        ],
    }
    return build_reading_edition(
        master, front={"scan": describe_scan(scan, "laysofancientind00dutt"), "source_sha256": "ab" * 32}
    )


def sub_note_section() -> dict[str, Any]:
    # india-what-can-it-teach-us PDF p. 153: note 1 cites `*`, printed as its own sub-note below it (D71).
    return {
        "slug": "07-test",
        "kind": "chapter",
        "title": "Lecture IV",
        "nodes": [{"kind": "paragraph", "tagged_text": "literature[[NOTE:fn1:1:1]]."}],
        "footnotes": [
            {"note_id": "fn1", "label": "1", "tagged_text": "an army of Kînas and Kirâtas<sup>[[NOTE:fn2:1:*]]</sup>."},
            {"note_id": "fn2", "label": "*", "tagged_text": "Lassen, i. p. 1029."},
        ],
    }

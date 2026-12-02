"""The hard-page exam: metric behaviour, integrity of the committed exam, and the no-regression guard.

All offline: stored model outputs are re-normalized with today's code and scored against the answer key.
"""

from __future__ import annotations

import copy
import functools
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from akshara.core.paths import RepoPaths
from akshara.qa.exam import (
    HARD_CLASSES,
    find_regressions,
    load_exam,
    load_reference,
    score_candidate,
    score_page,
)

REPO_ROOT = RepoPaths.from_root().root
EXAM_DIR = REPO_ROOT / "benchmarks" / "exam"
CANDIDATE = "gemini-3.8-flash"


def _rate(res: dict, metric: str) -> float:
    e, d = res[metric]
    return e / d if d else 0.0


def test_perfect_reading_scores_zero_everywhere():
    ref = [
        {"type": "margin_note", "text": "Side-head."},
        {"type": "body", "text": "The <i>Fotahdār</i> wrote<sup>1</sup> of the Rájput", "continues_to_next": True},
        {"type": "footnote", "note_label": "1", "text": "<sup>1</sup> <i>Ain</i>, i. 3."},
        {"type": "table_row", "text": "1905–06 | 1,88,175", "cells": [{"text": "1905–06"}, {"text": "1,88,175"}]},
    ]
    res = score_page(ref, copy.deepcopy(ref))
    assert all(e == 0 for e, _ in res.values())


def test_each_hard_failure_shows_up_in_its_own_metric():
    ref = [
        {"type": "margin_note", "text": "Side-head."},
        {"type": "body", "text": "The <i>Fotahdār</i> wrote<sup>1</sup> of the Rájput", "continues_to_next": True},
        {"type": "footnote", "note_label": "1", "text": "<sup>1</sup> <i>Ain</i>, i. 3."},
        {"type": "table_row", "text": "1905–06 | 1,88,175", "cells": [{"text": "1905–06"}, {"text": "1,88,175"}]},
    ]
    bad = [
        {"type": "body", "text": "Side-head."},  # margin heading read as body
        {
            "type": "body",
            "text": "The Fotahdır wrote1 of the Rajput",
        },  # lost italics, dotless ı, flattened callout, folded acute, no join
        {"type": "footnote", "note_label": "1", "text": "<sup>1</sup> <i>Ain</i>, i. 3."},
        {"type": "table_row", "text": "1905–06 | 1,83,175", "cells": [{"text": "1905–06"}, {"text": "1,83,175"}]},
    ]
    res = score_page(ref, bad)
    assert _rate(res, "character_error_rate") > 0
    assert res["special_character_error_rate"][0] >= 2  # ā -> ı and á -> a
    assert res["markup_error_rate"][0] >= 1
    assert res["footnote_link_error_rate"] == [1, 1]
    assert res["join_error_rate"][0] == 1
    assert res["block_type_error_rate"][0] >= 1
    assert res["table_cell_error_rate"] == [1, 2]


def test_regression_guard_flags_a_worse_candidate():
    base: dict[str, Any] = {
        "candidate": "x",
        "by_page": {"a": {}},
        "by_class": {"footnotes": {"metrics": {"character_error_rate": {"rate": 0.01}}}},
    }
    same = copy.deepcopy(base)
    assert find_regressions(same, base) == []
    worse = copy.deepcopy(base)
    worse["by_class"]["footnotes"]["metrics"]["character_error_rate"]["rate"] = 0.02
    assert find_regressions(worse, base)
    lost = copy.deepcopy(base)
    lost["by_page"] = {}
    assert find_regressions(lost, base)


def test_committed_exam_is_complete_and_intact():
    manifest = load_exam(EXAM_DIR)
    pages = manifest["pages"]
    assert 40 <= len(pages) <= 60
    for cls in HARD_CLASSES:
        assert sum(1 for p in pages if cls in p["classes"]) >= 3, f"too few exam pages for {cls}"
    for page in pages:
        img = EXAM_DIR / page["scan"]["image"]
        assert hashlib.sha256(img.read_bytes()).hexdigest() == page["scan"]["image_sha256"], page["id"]
        assert len(page["scan"]["pdf_sha256"]) == 64
        ref = load_reference(EXAM_DIR, page)
        assert ref["blocks"], page["id"]
        if ref["status"] == "adjudicated":
            assert ref.get("adjudicated_by") and ref.get("notes"), page["id"]


@functools.lru_cache(maxsize=16)
def _score_candidate_lru(slug: str) -> dict[str, Any]:
    return score_candidate(EXAM_DIR, slug)


def _score_candidate_cached(slug: str) -> dict[str, Any]:
    return copy.deepcopy(_score_candidate_lru(slug))


@pytest.mark.parametrize("baseline_path", sorted((EXAM_DIR / "baselines").glob("*.json")), ids=lambda p: p.stem)
def test_no_class_is_worse_than_the_committed_baseline(baseline_path: Path):
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    card = _score_candidate_cached(baseline_path.stem)
    problems = find_regressions(card, baseline)
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("cls", HARD_CLASSES)
def test_baseline_reports_every_class(cls: str):
    baseline = json.loads((EXAM_DIR / "baselines" / f"{CANDIDATE}.json").read_text(encoding="utf-8"))
    assert cls in baseline["by_class"]


def test_footnote_order_does_not_count_as_a_reading_error():
    notes = [
        {"type": "footnote", "note_label": "3", "text": "3 Comm. on V 33, L.C., p. 29."},
        {"type": "footnote", "note_label": "4", "text": "4 Comm. on V 28, L.C., p. 28."},
        {"type": "footnote", "note_label": "6", "text": "6 Comm. on V 36, L.C., p. 36."},
    ]
    read_across = [notes[0], notes[2], notes[1]]  # two-column notes read across instead of down
    merged = [notes[0], {"type": "footnote", "note_label": "4", "text": notes[1]["text"] + " " + notes[2]["text"]}]
    assert score_page(notes, read_across)["character_error_rate"][0] == 0
    assert score_page(notes, merged)["character_error_rate"][0] == 0
    dropped = score_page(notes, notes[:2])["character_error_rate"]
    assert dropped[0] >= len("6 Comm. on V 36, L.C., p. 36.") - 2  # a stray space or stop may still match


def test_invented_items_count_in_the_total_so_rates_never_exceed_one():
    ref = [
        {"type": "body", "text": "Plain line one."},
        {"type": "table_row", "text": "a | b", "cells": [{"text": "a"}, {"text": "b"}]},
    ]
    inventive = [
        {"type": "body", "text": "<i>Pláin</i> līne ōne.", "continues_to_next": True, "continues_from_prev": True},
        {"type": "table_row", "text": "a | b | c | d", "cells": [{"text": x} for x in "abcd"]},
        {"type": "table_row", "text": "e | f", "cells": [{"text": "e"}, {"text": "f"}]},
        {"type": "footnote", "note_label": "1", "text": "<sup>1</sup> Invented note."},
    ]
    res = score_page(ref, inventive)
    for metric, (errors, total) in res.items():
        if metric != "character_error_rate":
            assert errors <= total, (metric, errors, total)
    assert res["join_error_rate"] == [2, 2]
    assert res["special_character_error_rate"][0] == res["special_character_error_rate"][1] == 3


@pytest.mark.parametrize("card_path", sorted((EXAM_DIR / "scorecards").glob("*.json")), ids=lambda p: p.stem)
def test_committed_scorecards_never_count_more_errors_than_items(card_path: Path):
    card = json.loads(card_path.read_text(encoding="utf-8"))
    for cls, row in card["by_class"].items():
        for metric, v in row["metrics"].items():
            if metric != "character_error_rate" and v["out_of"]:
                assert v["errors"] <= v["out_of"], (cls, metric, v)


def test_line_end_hyphen_joins_and_split_italics_compare_equal():
    printed = [{"type": "body", "text": "the <i>bar-ámad-</i>\n<i>navisán</i> and neces-\nsities"}]
    joined = [{"type": "body", "text": "the <i>bar-ámad-navisán</i> and necessities"}]
    res = score_page(printed, joined)
    assert res["character_error_rate"][0] == 0
    assert res["markup_error_rate"][0] == 0


def test_mid_line_compound_hyphens_are_preserved_and_scored():
    ref = [{"type": "body", "text": "collected the shop-tax from bar-ámad officers"}]
    dropped = [{"type": "body", "text": "collected the shoptax from barámad officers"}]
    res = score_page(ref, dropped)
    assert res["character_error_rate"][0] == 2


def test_unclear_reference_spans_forgive_ambiguous_glyphs_without_hiding_real_errors():
    ref = [
        {
            "type": "table_row",
            "text": "Natives . | <unclear>8</unclear>2,608",
            "cells": [{"text": "Natives ."}, {"text": "<unclear>8</unclear>2,608"}],
        }
    ]
    arith_read = [{"type": "table_row", "text": "Natives | 32,608", "cells": [{"text": "Natives"}, {"text": "32,608"}]}]
    visual_read = [
        {"type": "table_row", "text": "Natives | 82,608", "cells": [{"text": "Natives"}, {"text": "82,608"}]}
    ]
    wrong_read = [{"type": "table_row", "text": "Natives | 99,999", "cells": [{"text": "Natives"}, {"text": "99,999"}]}]
    assert score_page(ref, arith_read)["table_cell_error_rate"] == [0, 2]
    assert score_page(ref, visual_read)["table_cell_error_rate"] == [0, 2]
    assert score_page(ref, wrong_read)["table_numeric_cell_error_rate"] == [1, 1]
    assert score_page(ref, wrong_read)["character_error_rate"][0] >= 4


def test_colspan_rowspan_and_merged_subheaders_align_2d_without_cascading_shifts():
    ref = [
        {
            "type": "table_row",
            "cells": [{"text": "Dept.", "rowspan": 2}, {"text": "R.1,000–2,000.", "colspan": 2}],
            "text": "Dept. | R.1,000–2,000.",
        },
        {"type": "table_row", "cells": [{"text": "No."}, {"text": "Amount."}], "text": "No. | Amount."},
        {"type": "table_row", "cells": [{"text": "MILITARY:"}, {"text": ""}, {"text": ""}], "text": "MILITARY: | | "},
        {"type": "table_row", "cells": [{"text": "(a) Civil:"}, {"text": ""}, {"text": ""}], "text": "(a) Civil: | | "},
        {
            "type": "table_row",
            "cells": [{"text": "Burma . ."}, {"text": "14"}, {"text": "72 <sup>1</sup>/<sub>2</sub>"}],
            "text": "Burma . . | 14 | 72 <sup>1</sup>/<sub>2</sub>",
        },
    ]
    cand = [
        {
            "type": "table_row",
            "cells": [{"text": "Dept."}, {"text": "R.1,000-2,000."}, {"text": ""}],
            "text": "Dept. | R.1,000-2,000. | ",
        },
        {
            "type": "table_row",
            "cells": [{"text": ""}, {"text": "No."}, {"text": "Amount."}],
            "text": " | No. | Amount.",
        },
        {
            "type": "table_row",
            "cells": [{"text": "MILITARY: (a) Civil:"}, {"text": ""}, {"text": ""}],
            "text": "MILITARY: (a) Civil: | | ",
        },
        {
            "type": "table_row",
            "cells": [{"text": "Burma"}, {"text": "14"}, {"text": "72½"}],
            "text": "Burma | 14 | 72½",
        },
    ]
    res = score_page(ref, cand)
    assert res["table_numeric_cell_error_rate"] == [0, 3]  # R.1,000-2,000. + 14 + 72½ all match with 0 errors
    assert (
        res["table_cell_error_rate"][0] == 4
    )  # 1 merged stub cell + 3 deleted empty-subheader cells; data row 0 errors


def test_cross_stream_block_type_error_is_not_double_counted_in_characters_and_diacritics_separate_from_markup():
    ref = [
        {"type": "body", "text": "Note.—The <i>Fotahdār</i> of Rájputána paid the tax."},
    ]
    cand = [
        {"type": "footnote", "text": "Note.—The <i>Fotahdar</i> of Rájputána paid the tax."},
    ]
    res = score_page(ref, cand)
    assert res["block_type_error_rate"] == [1, 1]
    assert res["character_error_rate"][0] == 1  # only ā -> a, NOT deletion + insertion of the whole note
    assert res["special_character_error_rate"][0] == 1
    assert res["markup_error_rate"] == [0, 1]  # <i>Fotahdar</i> still carries italic markup


def _held_out_special(card: dict, ids: set[str]) -> tuple[int, int]:
    pages = [p for p in load_exam(EXAM_DIR)["pages"] if p["set"] == "held_out" and p["id"] in ids]
    errs = sum(card["by_page"][p["id"]]["special_character_error_rate"][0] for p in pages)
    return errs, len(pages)


def test_adopted_reader_choices_still_win_on_held_out_pages():
    """DECISIONS.md D15 adopted Hydrogen for accent-heavy books and the spelling note for Flash prose pages
    because they won on held-out pages. If a scorer or normalizer change ever reverses that, fail loudly."""
    flash = _score_candidate_cached("g38-flash-exam-v1")
    hydrogen = _score_candidate_cached("g4-hydrogen-exam-v1")
    common = set(flash["by_page"]) & set(hydrogen["by_page"])
    assert _held_out_special(hydrogen, common)[0] < _held_out_special(flash, common)[0]

    note = _score_candidate_cached("flash-conventions")
    repeat = _score_candidate_cached("flash-repeat")
    common = set(note["by_page"]) & set(repeat["by_page"])
    n_note, pages = _held_out_special(note, common)
    n_repeat, _ = _held_out_special(repeat, common)
    assert pages >= 10 and n_note < n_repeat


def test_cell_layout_is_not_charged_again_as_character_errors():
    ref = [
        {
            "type": "table_row",
            "text": "Madras | | 12,345",
            "cells": [{"text": "Madras"}, {"text": ""}, {"text": "12,345"}],
        }
    ]
    same_reading_other_layout = [
        {"type": "table_row", "text": "Madras | 12,345", "cells": [{"text": "Madras"}, {"text": "12,345"}]}
    ]
    misread = [{"type": "table_row", "text": "Madras | 12,845", "cells": [{"text": "Madras"}, {"text": "12,845"}]}]
    assert score_page(ref, same_reading_other_layout)["character_error_rate"][0] == 0
    assert score_page(ref, misread)["character_error_rate"][0] == 1


def test_scorer_measures_headwords_symbols_and_ignores_typist_quote_style():
    from akshara.qa.exam import _extract_masked, _is_special, _styled_words

    # Italic headwords glued to a dash or a superscript callout used to drop out of the markup metric.
    assert _styled_words("<sup>*</sup><i>Krori</i>—the <i>Mushrif</i>—an examiner") == [
        ("italic", "krori"),
        ("italic", "mushrif"),
    ]
    # Printed signs a reader can misread (65·82 -> 65*82) count as special characters.
    assert all(_is_special(c) for c in "·′।॥†‡£")
    assert not _is_special("*")
    # Keys type apostrophes and double quotes either way; the Wade-Giles opening quote stays distinct.
    assert _extract_masked("It’s “so”", track_unclear=False).text == 'It\'s "so"'
    assert _extract_masked("ch‘ên", track_unclear=False).text == "ch‘ên"


def test_alternative_layout_cannot_hide_a_transposed_figure():
    from akshara.qa.exam_layouts import layout_problems

    def row(a: str, b: str) -> dict:
        return {"type": "table_row", "text": f"{a} | {b}", "cells": [{"text": a}, {"text": b}]}

    key = {"blocks": [row("65·82", "1,234")], "alternative_blocks": [[row("65.28", "1,243")]]}
    assert layout_problems(key)
    regrouped = {"blocks": [row("Delhi", "65·82")], "alternative_blocks": [[{"type": "body", "text": "Delhi 65·82"}]]}
    assert layout_problems(regrouped) == []

"""The hard-page exam: metric behaviour, integrity of the committed exam, and the no-regression guard.

All offline: stored model outputs are re-normalized with today's code and scored against the answer key.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from akshara.validation.exam import (
    HARD_CLASSES,
    find_regressions,
    load_exam,
    load_reference,
    score_candidate,
    score_page,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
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
    base = {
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


def test_no_class_is_worse_than_the_committed_baseline():
    baseline_path = EXAM_DIR / "baselines" / f"{CANDIDATE}.json"
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    card = score_candidate(EXAM_DIR, CANDIDATE)
    problems = find_regressions(card, baseline)
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("cls", HARD_CLASSES)
def test_baseline_reports_every_class(cls: str):
    baseline = json.loads((EXAM_DIR / "baselines" / f"{CANDIDATE}.json").read_text(encoding="utf-8"))
    assert cls in baseline["by_class"]

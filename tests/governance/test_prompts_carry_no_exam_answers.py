"""The exam measures how well a reader reads unseen ink. A prompt that quotes an answer key (a misprint, a rare
glyph, a table figure or a run of words from an exam page) teaches to the test and makes every later score a lie.

This guard is generic: it derives the distinctive tokens from the answer keys themselves, so a new leak fails
it without anyone having to list words by hand.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

from akshara.core.paths import RepoPaths

ROOT = RepoPaths.from_root().root
REFERENCES = ROOT / "benchmarks" / "exam" / "references"
PROMPTS = ROOT / "prompts"

RUN_LENGTH = 8
_TAG = re.compile(r"<[^>]+>")
# Superscripts and subscripts are separate tokens (callouts, units); every other tag sits inside a word
# (`Fotahd<unclear>ā</unclear>r`) and is removed without splitting it.
_SEPARATE_TAG = re.compile(r"</?(?:sup|sub)>")
_NOTE_CHANGE = re.compile(r"'([^']+)'\s*->\s*'([^']+)'|(\S+)\s*->\s*(\S+)")
_NUMBER = re.compile(r"\d(?:[\d,.]*\d)?")


def _is_word_char(ch: str) -> bool:
    return unicodedata.category(ch)[0] in "LMN"


def tokens(text: str) -> list[str]:
    """Words and numbers, with Indic vowel signs kept inside their word and a possessive 's dropped."""
    plain = _TAG.sub("", _SEPARATE_TAG.sub(" ", text))
    out: list[str] = []
    word: list[str] = []
    for i, ch in enumerate(plain + " "):
        inside_number = ch in ",." and word and word[-1].isdigit() and plain[i + 1 : i + 2].isdigit()
        if _is_word_char(ch) or inside_number:
            word.append(ch)
        elif word:
            out.append("".join(word))
            word = []
    return [re.sub(r"(?<=\w)['’]s$", "", t) for t in out]


def _edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _is_distinctive(tok: str) -> bool:
    if _NUMBER.fullmatch(tok):
        return sum(c.isdigit() for c in tok) >= 5
    non_ascii = [c for c in tok if ord(c) > 127 and unicodedata.category(c)[0] == "L"]
    if not non_ascii:
        return False
    non_latin = any(not unicodedata.name(c, "").startswith("LATIN") for c in non_ascii)
    return non_latin or len(tok) >= 4


def exam_answers(references: Path = REFERENCES) -> tuple[set[str], set[tuple[str, ...]]]:
    """Distinctive tokens unique to one exam book, readings the adjudication notes settled, and long word runs."""
    books_by_token: dict[str, set[str]] = defaultdict(set)
    runs: set[tuple[str, ...]] = set()
    adjudicated: set[str] = set()
    for path in sorted(references.glob("*.json")):
        ref = json.loads(path.read_text(encoding="utf-8"))
        book = path.stem.rsplit("-p", 1)[0]
        for block in ref.get("blocks") or []:
            texts = [str(block.get("text") or "")] + [str(c.get("text") or "") for c in block.get("cells") or []]
            for text in texts:
                toks = tokens(text)
                for tok in toks:
                    books_by_token[tok].add(book)
                runs.update(tuple(toks[i : i + RUN_LENGTH]) for i in range(len(toks) - RUN_LENGTH + 1))
        for note in ref.get("notes") or []:
            for quoted_from, quoted_to, bare_from, bare_to in _NOTE_CHANGE.findall(note):
                before = set(tokens(quoted_from or bare_from))
                # A near-miss of the draft word is an adjudicated reading (a misprint or an accent); a wholly
                # different word ("footnote -> body") is a structural note, not an answer.
                adjudicated.update(
                    t
                    for t in tokens(quoted_to or bare_to)
                    if t not in before and len(t) >= 4 and any(_edit_distance(t, b) <= 2 for b in before)
                )
    unique = {tok for tok, books in books_by_token.items() if len(books) == 1}
    answers = {tok for tok in unique if _is_distinctive(tok)} | (adjudicated & unique)
    return answers, runs


def leaks_in(text: str, answers: set[str], runs: set[tuple[str, ...]]) -> list[str]:
    toks = tokens(text)
    found = sorted(set(toks) & answers)
    found += [
        " ".join(toks[i : i + RUN_LENGTH])
        for i in range(len(toks) - RUN_LENGTH + 1)
        if tuple(toks[i : i + RUN_LENGTH]) in runs
    ]
    return found


def test_no_prompt_quotes_the_exam_answer_keys():
    answers, runs = exam_answers()
    leaks = {
        p.name: hits for p in sorted(PROMPTS.glob("*.md")) if (hits := leaks_in(p.read_text("utf-8"), answers, runs))
    }
    assert not leaks, f"prompts quote exam answer keys: {leaks}"


def test_the_guard_catches_the_kinds_of_leak_it_exists_for(tmp_path: Path):
    ref = {
        "blocks": [
            {"type": "body", "text": "In Cuuningham's list the rasm ٮاٮٮد and the god <i>vaivaśvata</i> appear."},
            {"type": "table_row", "text": "Natives | 82,608", "cells": [{"text": "Natives"}, {"text": "82,608"}]},
            {"type": "body", "text": "one two three four five six seven eight nine"},
        ],
        "notes": ["b1: 'Cunningham's' -> 'Cuuningham's' (compositor misprint)"],
    }
    (tmp_path / "book-a-p0001.json").write_text(json.dumps(ref), encoding="utf-8")
    (tmp_path / "book-b-p0001.json").write_text(json.dumps({"blocks": [{"type": "body", "text": "list god"}]}))
    answers, runs = exam_answers(tmp_path)
    leaked = leaks_in("Keep misprints such as Cuuningham, vaivaśvata, ٮاٮٮد and 82,608.", answers, runs)
    assert leaked == ["82,608", "Cuuningham", "vaivaśvata", "ٮاٮٮد"]
    assert leaks_in("zero one two three four five six seven eight", answers, runs) == [
        "one two three four five six seven eight"
    ]
    assert leaks_in("Keep misprints such as shew, Rájput and 1,234.", answers, runs) == []
    # A tag inside an answer word must not hide it, while a superscript stays its own token.
    assert tokens("<i>Fotahd<unclear>ā</unclear>r</i>") == ["Fotahdār"]
    assert tokens("1<sup>2</sup>,345") == ["1", "2", "345"]
    ref["blocks"].append({"type": "body", "text": "the <i>Fotahd<unclear>ā</unclear>r</i> wrote"})
    (tmp_path / "book-a-p0001.json").write_text(json.dumps(ref), encoding="utf-8")
    answers, runs = exam_answers(tmp_path)
    assert leaks_in("as the Fotahdār did", answers, runs) == ["Fotahdār"]

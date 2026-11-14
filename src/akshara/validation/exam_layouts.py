"""Equally faithful table layouts in an exam answer key.

Some printed tables can be encoded as `table_row` blocks in more than one honest way: a centred heading over two
columns is either a `table_caption` or a header cell with `colspan=2`; a summary line is three cells or six. The
cell scorer compares positions, so an answer key written in one reader's layout rewards that reader for layout,
not for reading (DECISIONS.md D16). An answer key may therefore list `alternative_blocks`: other complete block
lists for the same page. A reader is scored against whichever layout it matches best.

An alternative may change structure only. It must hold exactly the same words and figures (with their
punctuation) as the main `blocks`, so it can never forgive a misread character or a transposed digit.
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from collections.abc import Callable
from typing import Any

from akshara.core.tags import parse_tagged_text

Scores = dict[str, list[int]]


def _content(blocks: list[dict[str, Any]]) -> Counter[str]:
    """Every transcribed word or figure, kept whole with its punctuation, ignoring spacing and layout.

    Whole tokens, not loose letters: a bag of characters let `65.28 | 1,243` pass for `65·82 | 1,234`.
    """
    counts: Counter[str] = Counter()
    for block in blocks:
        cells = block.get("cells") or []
        texts = [_text(c) for c in cells] if block.get("type") == "table_row" and cells else []
        texts = texts or [_text(block)]
        for text in texts:
            plain = unicodedata.normalize("NFC", parse_tagged_text(text)[1])
            # A lone "." is a spaced leader dot, which the cell scorer strips too.
            counts.update(tok for tok in plain.replace("|", " ").split() if tok != ".")
    return counts


def _text(item: dict[str, Any]) -> str:
    """The scorer reads `tagged_text` when present, so the guard does too."""
    tagged = item.get("tagged_text")
    return str(tagged if tagged is not None else item.get("text") or "")


def layout_problems(reference: dict[str, Any]) -> list[str]:
    """Why an answer key's alternative layouts are not allowed; empty when every alternative is structure only."""
    problems: list[str] = []
    main = _content(reference.get("blocks") or [])
    for i, alt in enumerate(reference.get("alternative_blocks") or []):
        other = _content(alt)
        if other != main:
            missing = " ".join(sorted((main - other).elements()))
            extra = " ".join(sorted((other - main).elements()))
            problems.append(f"alternative layout {i} changes content: missing {missing!r}, extra {extra!r}")
    return problems


def best_layout_scores(
    reference: dict[str, Any],
    candidate: list[dict[str, Any]],
    score: Callable[[list[dict[str, Any]], list[dict[str, Any]]], Scores],
) -> Scores:
    """Score against every layout and keep the one with the fewest errors in total (the main layout on a tie)."""
    layouts = [reference["blocks"], *(reference.get("alternative_blocks") or [])]
    scored = [score(blocks, candidate) for blocks in layouts]
    return min(scored, key=lambda s: sum(errors for errors, _ in s.values()))

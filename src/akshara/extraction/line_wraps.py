"""Shell line-wrap resolver bridging on-disk `witness_dir` files to pure `akshara.ir.line_wraps`."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from akshara.ir.line_wraps import (
    _BOUND_SOFT_WRAP_TAILS,
    _SUSPENDED_HYPHEN_RIGHT_STOPS,
    _TAGGED_HYPHEN_WRAP_RE,
    _has_adjacent_compound_hyphen,
    _hyphen_outside_close_tag,
    _is_retained_compound_pair,
    _joined_form_attested,
    _judge_pair,
    count_corpus_usage,
    merge_hyphenated_tagged_pair,
    normalize_multiline_cell_tagged,
)
from akshara.ir.line_wraps import resolve_book_line_wraps as _resolve_ir_line_wraps
from akshara.source.witness_io import load_witness_counts_from_dir


def resolve_book_line_wraps(
    blocks: list[dict[str, Any]],
    *,
    witness_dir: str | Path | None = None,
    ocr_witness_counts: dict[int, Counter[tuple[str, str]]] | None = None,
    prior_wrap_sites: list[dict[str, Any]] | None = None,
    locked_text_block_ids: set[str] | frozenset[str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    eff_witness = (
        ocr_witness_counts
        if ocr_witness_counts is not None
        else (load_witness_counts_from_dir(Path(witness_dir)) if witness_dir else None)
    )
    return _resolve_ir_line_wraps(
        blocks,
        ocr_witness_counts=eff_witness,
        prior_wrap_sites=prior_wrap_sites,
        locked_text_block_ids=locked_text_block_ids,
    )


__all__ = [
    "_BOUND_SOFT_WRAP_TAILS",
    "_SUSPENDED_HYPHEN_RIGHT_STOPS",
    "_TAGGED_HYPHEN_WRAP_RE",
    "_has_adjacent_compound_hyphen",
    "_hyphen_outside_close_tag",
    "_is_retained_compound_pair",
    "_joined_form_attested",
    "_judge_pair",
    "count_corpus_usage",
    "merge_hyphenated_tagged_pair",
    "normalize_multiline_cell_tagged",
    "resolve_book_line_wraps",
]

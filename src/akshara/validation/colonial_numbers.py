"""Downward compatibility re-exports for `akshara.ir.colonial_numbers`."""

from __future__ import annotations

from akshara.ir.colonial_numbers import (
    _ASCII_FRACTION_RE,
    _COMPOUND_TRIPLET_RE,
    _EMPTY_CELL_RE,
    _try_ocr_digit_repair,
    parse_colonial_number,
)

__all__ = [
    "_ASCII_FRACTION_RE",
    "_COMPOUND_TRIPLET_RE",
    "_EMPTY_CELL_RE",
    "_try_ocr_digit_repair",
    "parse_colonial_number",
]

"""Disk loader for page-level OCR witness line-wrap files (`evidence/witnesses/page_NNNN.txt`)."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from akshara.ir.line_wraps import parse_witness_page_pairs


def load_witness_counts_from_dir(witness_dir: Path) -> dict[int, Counter[tuple[str, str]]]:
    counts: dict[int, Counter[tuple[str, str]]] = {}
    if not witness_dir.is_dir():
        return counts
    for path in sorted(witness_dir.glob("page_*.txt")):
        m = re.search(r"(\d+)", path.stem)
        if not m:
            continue
        page_num = int(m.group(1))
        pairs = parse_witness_page_pairs(path.read_text(encoding="utf-8", errors="replace"))
        if pairs:
            counts.setdefault(page_num, Counter()).update(pairs)
    return counts

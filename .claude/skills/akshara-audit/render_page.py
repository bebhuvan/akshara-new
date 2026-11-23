"""Render one page of a book's source scan to a PNG for checking by eye.

Usage: uv run python .claude/skills/akshara-audit/render_page.py <book_id> <pdf_page> [out.png] [--top|--bottom]
`pdf_page` is the 1-based PDF page (the `page_number` used in ir/blocks.json and book_ast.json).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pymupdf


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    if len(args) < 2:
        print(__doc__)
        return 2
    book_id, page = args[0], int(args[1])
    out = Path(args[2]) if len(args) > 2 else Path(f"{book_id}_p{page:04d}.png")
    doc = pymupdf.open(Path("sources") / f"{book_id}.originals.pdf")
    rect = doc[page - 1].rect
    clip = rect
    if "--top" in argv:
        clip = pymupdf.Rect(0, 0, rect.width, rect.height * 0.55)
    elif "--bottom" in argv:
        clip = pymupdf.Rect(0, rect.height * 0.45, rect.width, rect.height)
    doc[page - 1].get_pixmap(dpi=120, clip=clip).save(out)
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

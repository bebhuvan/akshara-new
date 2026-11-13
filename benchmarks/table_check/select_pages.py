"""Choose the table pages for the Hydrogen-vs-Flash table check (DECISIONS.md D17).

Free. From each table-heavy book's stored reading, take the pages that held table rows, drop exam pages and
their neighbours (so nothing here overlaps the exam), and spread the choice evenly through each book. Writes
benchmarks/table_check/pages.json; a person or agent then confirms each choice on the scan.
"""

from __future__ import annotations

import hashlib
import json
import tomllib
from collections import Counter
from pathlib import Path

PER_BOOK = {
    "poverty-and-un-british-rule": 8,
    "from-akbar-to-aurangzeb": 6,
    "famines-and-land-assessments": 4,
    "truth-about-indian-opium": 2,
}
# Two books' sources are not in sources/; the read-only donor repo holds byte-identical copies (sha-checked).
DONOR_INPUT = Path(
    "/home/bebhuvan/Documents/Bhuvan/Akshara/akshara_flash/Akshara Flash 5 (5.5 GPT)/akshara_rebuild/input"
)
MIN_CELLS = 12


def exam_pages() -> dict[str, set[int]]:
    """Exam page numbers per book, widened by one page each side."""
    out: dict[str, set[int]] = {}
    for page in json.loads(Path("benchmarks/exam/exam.json").read_text(encoding="utf-8"))["pages"]:
        book, num = page["id"].removeprefix("donor-").rsplit("-p", 1)
        book = {"naoroji-poverty": "poverty-and-un-british-rule", "dutt-famines": "famines-and-land-assessments"}.get(
            book, book
        )
        out.setdefault(book, set()).update({int(num) - 1, int(num), int(num) + 1})
    return out


def source_pdf(cfg: dict) -> str:
    """The book's source PDF, or a donor copy whose SHA-256 matches the one the book records."""
    local = Path(cfg["source"]["source_pdf"])
    if local.is_file():
        return str(local)
    donor = DONOR_INPUT / local.name.replace(".originals.pdf", ".pdf")
    want = cfg["source"].get("source_pdf_sha256")
    if not (donor.is_file() and want and hashlib.sha256(donor.read_bytes()).hexdigest() == want):
        raise SystemExit(f"{local}: missing, and no donor copy with the recorded SHA-256")
    return str(donor)


def main() -> None:
    banned = exam_pages()
    chosen = []
    for book, count in PER_BOOK.items():
        cfg = tomllib.loads(Path(f"books/{book}/book.toml").read_text(encoding="utf-8"))
        run = cfg["book"]["active_run_id"]
        blocks = json.loads(Path(f"workspace/runs/{book}/{run}/ir/blocks.json").read_text(encoding="utf-8"))["blocks"]
        cells = Counter()
        for b in blocks:
            if b.get("type") == "table_row":
                cells[int(b["page_number"])] += len(b.get("cells") or [])
        pages = sorted(p for p, n in cells.items() if n >= MIN_CELLS and p not in banned.get(book, set()))
        if len(pages) < count:
            raise SystemExit(f"{book}: only {len(pages)} table pages, need {count}")
        step = len(pages) / count
        picks = [pages[int(step * i + step / 2)] for i in range(count)]
        chosen += [
            {"id": f"{book}-p{p:04d}", "book": book, "pdf": source_pdf(cfg), "page": p, "cells": cells[p]}
            for p in picks
        ]
    Path("benchmarks/table_check/pages.json").write_text(
        json.dumps({"pages": chosen}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(f"{len(chosen)} pages:", ", ".join(c["id"] for c in chosen))


if __name__ == "__main__":
    main()

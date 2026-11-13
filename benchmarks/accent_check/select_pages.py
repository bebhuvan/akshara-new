"""Choose accent-dense pages for the Flash-vs-Hydrogen accent check (DECISIONS.md D20).

Free. From each accent-heavy book's stored reading, take pages with at least 15 words carrying a mark, drop
exam pages and their neighbours, and spread the choice evenly through the book. Writes
benchmarks/accent_check/pages.json.
"""

from __future__ import annotations

import json
import tomllib
import unicodedata
from collections import Counter
from pathlib import Path

PER_BOOK = {"palas-of-bengal": 12, "periplus-erythraean-sea": 8}
MIN_MARKED_WORDS = 15
TEXT_TYPES = {"body", "footnote", "blockquote", "verse", "list_item"}


def _marked(word: str) -> bool:
    return any(ord(c) > 127 and unicodedata.category(c)[0] == "L" for c in word)


def exam_pages() -> dict[str, set[int]]:
    out: dict[str, set[int]] = {}
    for page in json.loads(Path("benchmarks/exam/exam.json").read_text(encoding="utf-8"))["pages"]:
        book, num = page["id"].rsplit("-p", 1)
        out.setdefault(book, set()).update({int(num) - 1, int(num), int(num) + 1})
    return out


def main() -> None:
    banned = exam_pages()
    chosen = []
    for book, count in PER_BOOK.items():
        cfg = tomllib.loads(Path(f"books/{book}/book.toml").read_text(encoding="utf-8"))
        run = cfg["book"]["active_run_id"]
        blocks = json.loads(Path(f"workspace/runs/{book}/{run}/ir/blocks.json").read_text(encoding="utf-8"))["blocks"]
        marked = Counter()
        for b in blocks:
            if b.get("type") in TEXT_TYPES:
                marked[int(b["page_number"])] += sum(_marked(w) for w in (b.get("plain_text") or "").split())
        pages = sorted(p for p, n in marked.items() if n >= MIN_MARKED_WORDS and p not in banned.get(book, set()))
        if len(pages) < count:
            raise SystemExit(f"{book}: only {len(pages)} accent-dense pages, need {count}")
        step = len(pages) / count
        picks = [pages[int(step * i + step / 2)] for i in range(count)]
        chosen += [
            {"id": f"{book}-p{p:04d}", "book": book, "pdf": cfg["source"]["source_pdf"], "page": p, "marked": marked[p]}
            for p in picks
        ]
    Path("benchmarks/accent_check/pages.json").write_text(
        json.dumps({"pages": chosen}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(f"{len(chosen)} pages:", ", ".join(c["id"] for c in chosen))


if __name__ == "__main__":
    main()

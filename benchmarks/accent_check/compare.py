"""List words where Flash and Hydrogen read the same letters but different marks (free; DECISIONS.md D20).

Text is compared word by word in reading order; a pair counts when the two words are equal once accents and
dots are removed, so each entry is purely a disagreement about marks. Writes accent_disagreements.json.
"""

from __future__ import annotations

import difflib
import json
import unicodedata
from pathlib import Path

from akshara.validation.exam import candidate_blocks

HERE = Path("benchmarks/accent_check")
A, B = "gemini-3.8-flash", "gemini-4-hydrogen"
EDGE = ".,;:!?()[]{}'\"‘’“”—–-|"


def _fold(word: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", word) if unicodedata.category(c) != "Mn")


def words(model: str, page: dict) -> list[str]:
    doc = json.loads((HERE / "outputs" / model / f"{page['id']}.json").read_text(encoding="utf-8"))
    blocks = candidate_blocks(doc, page_number=page["page"], page_count=page["page"])
    text = " ".join(str(b.get("plain_text") or "") for b in blocks if b.get("type") not in {"folio", "running_header"})
    return [w.strip(EDGE) for w in text.replace("-\n", "").split() if w.strip(EDGE)]


def main() -> None:
    pages = json.loads((HERE / "pages.json").read_text(encoding="utf-8"))["pages"]
    out, total_marked = [], 0
    for page in pages:
        wa, wb = words(A, page), words(B, page)
        total_marked += sum(1 for w in wa if _fold(w) != w)
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, wa, wb, autojunk=False).get_opcodes():
            if tag == "replace" and i2 - i1 == j2 - j1:
                out += [
                    {"page": page["id"], "flash": x, "hydrogen": y}
                    for x, y in zip(wa[i1:i2], wb[j1:j2], strict=False)
                    if x != y and _fold(x) == _fold(y)
                ]
    (HERE / "accent_disagreements.json").write_text(
        json.dumps({"flash_marked_words": total_marked, "disagreements": out}, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )
    print(f"{len(out)} accent disagreements among ~{total_marked} marked words")


if __name__ == "__main__":
    main()

"""Page furniture that must not reach the text: repeated section heads and running-head fragments.

Split out of `book_ast.py` under the DECISIONS.md D52 size ratchet.
"""

from __future__ import annotations

import re
from typing import Any

from akshara.extraction.normalize import roman_to_int

CHAPTER_HEAD_RE = re.compile(
    r"^\s*(?:(?:FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH|SEVENTH|EIGHTH|NINTH|TENTH)\s+)?"
    r"(?:CHAPTER|CHAP\.?|BOOK|PART|LETTERS?|APPENDIX|LECTURE|ESSAY|SECTION)\b|"
    r"^\s*(?:PREFACE|INTRODUCTION|CONTENTS|DEDICATION|INDEX|GLOSSARY|ADDENDUM)\b",
    re.IGNORECASE,
)

BARE_SECTION_HEAD_RE = re.compile(
    r"^\s*(?:(?:APPENDIX|CHAPTER|PART|BOOK|LECTURE)\s+[A-Z0-9IVXLCDM]+|INTRODUCTION|PREFACE|INDEX|GLOSSARY)\.?$",
    re.IGNORECASE,
)


def is_repeated_section_furniture(
    blk: dict[str, Any],
    *,
    sec_title: str,
    start_p: int,
) -> bool:
    """Suppress repeated outer-margin shoulder section codes (e.g. `CHAPTER I.` or `CHAPTER I. ~~~` on quarto leaves)
    and leaked top-of-page running headers (`bbox[1] <= 95`) on continuation leaves (`page_number > start_p`).
    """
    pnum = int(blk["page_number"])
    if pnum == start_p:
        return False
    btype = blk.get("type")
    raw_txt = str(blk.get("plain_text") or "").replace("\n", " ").strip()
    raw_txt = re.sub(r"[\s~—–\-_*·•]+$", "", raw_txt).strip()
    if not raw_txt:
        return False

    if btype in {"heading", "margin_note"} and BARE_SECTION_HEAD_RE.match(raw_txt):
        norm_blk = re.sub(r"[^A-Z0-9]+", " ", raw_txt.upper()).strip()
        norm_sec = re.sub(r"[^A-Z0-9]+", " ", sec_title.upper()).strip()
        if norm_blk and (norm_sec == norm_blk or norm_sec.startswith(norm_blk + " ")):
            return True

    bbox = blk.get("bbox") or [0, 0, 1000, 1000]
    # Split outer/inner running-header shoulder fragments (`CHAP.` on verso top-right, Roman `IV` on recto top-left)
    if (
        btype in {"heading", "margin_note"}
        and bbox != [0, 0, 1000, 1000]
        and int(bbox[1]) <= 85
        and int(bbox[3]) <= 105
        and (int(bbox[2]) <= 190 or int(bbox[0]) >= 800)
    ):
        clean_tok = raw_txt.strip(" .,:;—–-()[]")
        if clean_tok.upper() in {
            "CHAP",
            "CHAPTER",
            "CH",
            "SECT",
            "SECTION",
            "SEC",
            "BK",
            "BOOK",
            "PT",
            "PART",
            "VOL",
            "APP",
            "APPENDIX",
        }:
            return True
        r_val = roman_to_int(clean_tok)
        if r_val is not None and 1 <= r_val <= 35:
            return True

    # A leaked running head repeats the section title at the top of a later page. (Matching the book's title
    # too removed 29 title-page titles and no running head across 66 books, so it was deleted; D53.)
    if btype in {"body", "heading"} and bbox != [0, 0, 1000, 1000] and int(bbox[1]) <= 95 and len(raw_txt) <= 70:
        if raw_txt.isupper() or raw_txt.rstrip(".").isupper():
            norm_blk = re.sub(r"[^A-Z0-9]+", " ", raw_txt.upper()).strip()
            norm_sec = re.sub(r"[^A-Z0-9]+", " ", sec_title.upper()).strip()
            if len(norm_blk) >= 5 and norm_blk in norm_sec:
                return True
    return False


_COLUMN_HEAD_WORDS = frozenset({"PAGE", "PAGES", "FOLIO", "FOLIOS", "CHAP", "CHAPTER"})


def is_bare_column_head(text: str) -> bool:
    """A digitless "PAGE" / "CHAPTER PAGE" column head over a contents or index list: furniture, not a title (D47)."""
    words = re.sub(r"<[^>]+>", "", text).replace(".", " ").upper().split()
    return bool(words) and len(" ".join(words)) <= 14 and all(w in _COLUMN_HEAD_WORDS for w in words)

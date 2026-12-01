"""Printed folio solving, Roman pagination, octavo gathering signatures, and outer-leaf residue guards."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

LIBRARY_RESIDUE_RE = re.compile(
    r"(?:cornell\s+university\s+library|digitized\s+by\s+(?:google|microsoft| the\s+internet\s+archive)|"
    r"bought\s+with\s+the\s+income\s+from\s+the\s+sage\s+endowment|"
    r"university\s+of\s+(?:toronto|california)\s+library|"
    r"stanford\s+university\s+libraries|harvard\s+college\s+library|"
    r"generated\s+at\s+university|original\s+from\s+the\s+university)",
    re.IGNORECASE,
)

_ROMAN_RE = re.compile(r"^[ivxlcdm]+$", re.IGNORECASE)
_ROMAN_VALS = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}
# Octavo/quarto binder gathering signatures at the foot of pages (e.g. "b", "G", "H", "2A", "2 A", "B 2")
_BINDER_SIG_RE = re.compile(r"^(?:[A-HJ-UWYZ]|[a-hj-uwyz]|\d+\s*[A-Za-z]|[A-Za-z]\s*\d+|\*+\d*)$")
# Bottom-margin multi-volume direction/gathering marks (e.g. "VOL. I.", "VOL. II. 2 B")
_BOTTOM_VOL_SIG_RE = re.compile(
    r"^\s*VOL\.?\s+[IVXLCDM\d]+\.?(?:\s+(?:\d+\s*)?[A-HJ-UWYZ*]\d*)?\s*$",
    re.IGNORECASE,
)


def roman_to_int(text: str) -> int | None:
    s = text.strip().lower()
    if not s or not _ROMAN_RE.match(s):
        return None
    total = 0
    prev = 0
    for ch in reversed(s):
        val = _ROMAN_VALS.get(ch, 0)
        if val < prev:
            total -= val
        else:
            total += val
            prev = val
    return total if 1 <= total <= 400 else None


def int_to_roman(num: int, *, upper: bool = False) -> str:
    pairs = [
        (100, "c"),
        (90, "xc"),
        (50, "l"),
        (40, "xl"),
        (10, "x"),
        (9, "ix"),
        (5, "v"),
        (4, "iv"),
        (1, "i"),
    ]
    out: list[str] = []
    rem = max(1, num)
    for val, sym in pairs:
        while rem >= val:
            out.append(sym)
            rem -= val
    res = "".join(out)
    return res.upper() if upper else res


def is_binder_signature(folio_text: str | None, page_number: int = 1) -> bool:
    """Return True if `folio_text` is a bottom-margin octavo/quarto printer's signature rather than pagination."""
    if not folio_text:
        return False
    cleaned = folio_text.strip().strip("[]().")
    if not cleaned:
        return True
    if _BINDER_SIG_RE.match(cleaned) and cleaned.upper() not in {"C", "D", "L", "M"}:
        return True
    # Single uppercase Roman letters like "C", "D", "L", "M" in body leaves are gathering signatures when >=50 leaves don't match
    if (
        len(cleaned) == 1
        and (cleaned in {"D", "M"} or (cleaned in {"C", "L"} and page_number < 45))
        and page_number < 85
    ):
        return True
    if len(cleaned) == 1 and cleaned in {"c", "d", "l", "m"} and page_number < 45:
        return True
    return False


def is_bottom_volume_signature(plain_text: str | None, bbox: Any) -> bool:
    """Return True if a block at the bottom margin (`y0 >= 880`) is a printer's multi-volume direction line (`VOL. I.`)."""
    if not plain_text:
        return False
    if not isinstance(bbox, list) or len(bbox) != 4 or bbox == [0, 0, 1000, 1000]:
        return False
    if int(bbox[1]) < 880:
        return False
    cleaned = plain_text.replace("\n", " ").strip()
    return bool(len(cleaned) <= 24 and _BOTTOM_VOL_SIG_RE.match(cleaned))


def solve_monotonic_folios(pages: list[dict[str, Any]]) -> dict[int, str]:
    """Infer clean printed folios across a book, filtering octavo signatures (`b`, `G`, `H`) and
    interpolating unnumbered chapter/appendix openings via piecewise-constant leaf-to-folio offsets.
    """
    arabic_obs: dict[int, int] = {}
    roman_obs: dict[int, tuple[int, bool]] = {}

    for p in pages:
        pnum = int(p["page_number"])
        if p.get("status") == "blank_preflight":
            continue
        raw = str(p.get("printed_folio") or "").strip()
        if not raw or is_binder_signature(raw, pnum):
            continue
        clean = re.sub(r"^(?:p\.?|page)\s*", "", raw, flags=re.IGNORECASE).strip(" []().—–-")
        if clean.isdigit():
            val = int(clean)
            if 1 <= val <= max(2000, len(pages) + 50):
                arabic_obs[pnum] = val
        else:
            rval = roman_to_int(clean)
            if rval is not None and pnum <= 60 and rval <= 60:
                roman_obs[pnum] = (rval, clean.isupper())

    # Filter out isolated PDF-leaf-echo hallucinations and 1-page rubber accession stamps (e.g. `431` on unnumbered folio 1)
    offset_votes = Counter(pnum - fval for pnum, fval in arabic_obs.items())
    dominant_offsets = {off for off, cnt in offset_votes.items() if cnt >= 3}
    if dominant_offsets:
        arabic_obs = {
            pnum: fval
            for pnum, fval in arabic_obs.items()
            if (pnum - fval) in dominant_offsets
            or any(
                abs(other_p - pnum) <= 3 and (other_p - arabic_obs[other_p]) == (pnum - fval)
                for other_p in arabic_obs
                if other_p != pnum
            )
        }

    first_arabic_page = min(arabic_obs) if arabic_obs else None
    # Adjust first_arabic_page back to where folio 1 actually starts (often an unnumbered chapter-1 recto!)
    if first_arabic_page is not None:
        first_offset = first_arabic_page - arabic_obs[first_arabic_page]
        implied_folio_one_page = 1 + first_offset
        if 1 <= implied_folio_one_page < first_arabic_page:
            first_arabic_page = implied_folio_one_page

    solved: dict[int, str] = {}
    sorted_arabic = sorted(arabic_obs.items())
    sorted_roman = sorted(roman_obs.items())

    for p in pages:
        pnum = int(p["page_number"])
        if p.get("status") == "blank_preflight":
            solved[pnum] = str(pnum)
            continue

        # 1. Exact clean Arabic observation aligned with neighbors
        if pnum in arabic_obs:
            off = pnum - arabic_obs[pnum]
            neighbors = [arabic_obs[np] for np in (pnum - 2, pnum - 1, pnum + 1, pnum + 2) if np in arabic_obs]
            if not neighbors or any(
                (np - arabic_obs[np]) == off for np in (pnum - 2, pnum - 1, pnum + 1, pnum + 2) if np in arabic_obs
            ):
                solved[pnum] = str(arabic_obs[pnum])
                continue

        # 2. Interpolate Arabic body region
        if first_arabic_page is not None and pnum >= first_arabic_page and sorted_arabic:
            nearest_p, nearest_f = min(
                sorted_arabic, key=lambda item: (abs(item[0] - pnum), 0 if item[0] <= pnum else 1)
            )
            inferred = pnum - (nearest_p - nearest_f)
            if inferred >= 1:
                solved[pnum] = str(inferred)
                continue

        # 3. Roman frontmatter region
        if pnum in roman_obs:
            rval, is_up = roman_obs[pnum]
            solved[pnum] = int_to_roman(rval, upper=is_up)
            continue
        if sorted_roman and (first_arabic_page is None or pnum < first_arabic_page):
            nearest_rp, (nearest_rf, is_up) = min(sorted_roman, key=lambda item: abs(item[0] - pnum))
            inferred_r = pnum - (nearest_rp - nearest_rf)
            if 1 <= inferred_r <= 60 and abs(nearest_rp - pnum) <= 6:
                solved[pnum] = int_to_roman(inferred_r, upper=is_up)
                continue

        raw = str(p.get("printed_folio") or "").strip()
        if raw and not is_binder_signature(raw, pnum):
            solved[pnum] = raw
        else:
            solved[pnum] = str(pnum)

    return solved


def is_library_or_scanner_residue(text: str, page_number: int, page_count: int) -> bool:
    """Identify university bookplates, accession stamps, and digitization notices on outer flyleaves."""
    if not text:
        return False
    in_outer_leaves = page_number <= 8 or page_number >= max(1, page_count - 6)
    if in_outer_leaves and LIBRARY_RESIDUE_RE.search(text):
        return True
    return False

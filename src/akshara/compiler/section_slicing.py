"""TOC-anchored, heading-hierarchy, and block-sliced section partitioning for `BookAST`.

Split out of `book_ast.py` under the DECISIONS.md D52 size ratchet.
"""

from __future__ import annotations

import re
from typing import Any

from akshara.compiler.toc_anchoring import (
    _APPENDIX_CODE_RE as _APPENDIX_CODE_RE,
)
from akshara.compiler.toc_anchoring import (
    _BARE_APPENDIX_LETTER_RE as _BARE_APPENDIX_LETTER_RE,
)
from akshara.compiler.toc_anchoring import (
    _BRACKETED_ROMAN_HEADER_RE as _BRACKETED_ROMAN_HEADER_RE,
)
from akshara.compiler.toc_anchoring import (
    _EPISTOLARY_DISPATCH_HEAD_RE as _EPISTOLARY_DISPATCH_HEAD_RE,
)
from akshara.compiler.toc_anchoring import (
    _NUMBERED_CHAPTER_TOC_RE as _NUMBERED_CHAPTER_TOC_RE,
)
from akshara.compiler.toc_anchoring import (
    _SECTION_CODE_RE as _SECTION_CODE_RE,
)
from akshara.compiler.toc_anchoring import (
    _TOC_DITTO_RE as _TOC_DITTO_RE,
)
from akshara.compiler.toc_anchoring import (
    NON_SECTION_SALUTATION_RE as NON_SECTION_SALUTATION_RE,
)
from akshara.compiler.toc_anchoring import (
    POST_BOOK_ADVERTISEMENTS_RE as POST_BOOK_ADVERTISEMENTS_RE,
)
from akshara.compiler.toc_anchoring import (
    POST_TOC_LANDMARK_RE as POST_TOC_LANDMARK_RE,
)
from akshara.compiler.toc_anchoring import (
    _build_block_sliced_specs as _build_block_sliced_specs,
)
from akshara.compiler.toc_anchoring import (
    _clean_toc_display_title as _clean_toc_display_title,
)
from akshara.compiler.toc_anchoring import (
    _infer_section_kind as _infer_section_kind,
)
from akshara.compiler.toc_anchoring import (
    _interpolate_missing_arabic_folio_page as _interpolate_missing_arabic_folio_page,
)
from akshara.compiler.toc_anchoring import (
    _resolve_toc_anchored_specs as _resolve_toc_anchored_specs,
)
from akshara.compiler.toc_anchoring import (
    _split_oversized_intro_slice as _split_oversized_intro_slice,
)
from akshara.compiler.toc_anchoring import (
    clip_section_title as clip_section_title,
)
from akshara.core.tags import parse_tagged_text
from akshara.ir.ast_shapes import BARE_SECTION_HEAD_RE, CHAPTER_HEAD_RE

_PLATE_LABEL_RE = re.compile(r"^\s*(?:PLATE|FIG\.?|FIGURE)\s+(?:[IVXLCDM]+|\d+)\b", re.IGNORECASE)
_NUMBERED_LANDMARK_RE = re.compile(
    r"^\s*(?:APPENDIX|CHAPTER|PART|BOOK|LECTURE)\s+[A-Z0-9IVXLCDM]+\.?$",
    re.IGNORECASE,
)

__all__ = [
    "NON_SECTION_SALUTATION_RE",
    "POST_BOOK_ADVERTISEMENTS_RE",
    "POST_TOC_LANDMARK_RE",
    "_APPENDIX_CODE_RE",
    "_BARE_APPENDIX_LETTER_RE",
    "_BRACKETED_ROMAN_HEADER_RE",
    "_EPISTOLARY_DISPATCH_HEAD_RE",
    "_NUMBERED_CHAPTER_TOC_RE",
    "_SECTION_CODE_RE",
    "_TOC_DITTO_RE",
    "_build_block_sliced_specs",
    "_clean_toc_display_title",
    "_infer_section_kind",
    "_interpolate_missing_arabic_folio_page",
    "_resolve_heading_sliced_specs",
    "_resolve_toc_anchored_specs",
    "_split_oversized_intro_slice",
    "clip_section_title",
]


def _merge_adjacent_heading_subtitle(
    title: str,
    *,
    idx: int,
    pnum: int,
    lvl: int,
    is_plates_div: bool,
    clean_blocks: list[dict[str, Any]],
) -> tuple[str, bool]:
    if idx + 1 >= len(clean_blocks):
        return title, False
    nxt = clean_blocks[idx + 1]
    if nxt.get("type") != "heading" or int(nxt["page_number"]) != pnum:
        return title, False
    _, sub, _ = parse_tagged_text(re.sub(r"<sup>.*?</sup>", "", str(nxt.get("tagged_text") or "")))
    sub = sub.replace("\n", " ").strip()
    if not sub or NON_SECTION_SALUTATION_RE.match(sub) or _PLATE_LABEL_RE.match(sub):
        return title, False
    if title.upper().rstrip(".,") in {"APPENDIX", "APPENDICES"} and _BARE_APPENDIX_LETTER_RE.match(sub):
        return f"APPENDIX {sub.rstrip('.')}", True
    if _NUMBERED_LANDMARK_RE.match(title) and not _NUMBERED_LANDMARK_RE.match(sub):
        return f"{title.rstrip('.')}: {sub}", True
    if is_plates_div or (lvl == 1 and int(nxt.get("heading_level") or 2) == 1 and not CHAPTER_HEAD_RE.match(sub)):
        return f"{title} {sub}", True
    return title, False


def _is_duplicate_landmark_start(
    title: str,
    norm_upper: str,
    pnum: int,
    starts: list[tuple[int, int, str, str]],
    *,
    seen_backmatter_index: bool,
) -> bool:
    if not starts:
        return False
    prev_norm = starts[-1][3].rstrip(".").strip().upper()
    if (
        norm_upper in {"APPENDIX", "APPENDICES"}
        and prev_norm in {"APPENDIX", "APPENDICES"}
        and pnum - starts[-1][1] <= 1
    ):
        return True
    if norm_upper in {"INDEX", "GLOSSARY", "CONTENTS", "PREFACE", "ERRATA"} and prev_norm == norm_upper:
        return True
    if BARE_SECTION_HEAD_RE.match(title):
        m_cur_code = _SECTION_CODE_RE.match(norm_upper)
        m_prev_code = _SECTION_CODE_RE.match(prev_norm)
        if (
            m_cur_code
            and m_prev_code
            and (m_cur_code.group(1).upper(), m_cur_code.group(2).upper())
            == (m_prev_code.group(1).upper(), m_prev_code.group(2).upper())
        ):
            return True
    return bool(seen_backmatter_index and prev_norm == norm_upper)


def _resolve_heading_sliced_specs(
    clean_blocks: list[dict[str, Any]],
    page_count: int,
) -> list[dict[str, Any]]:
    max_front_toc_page = max(35, int(page_count * 0.25))
    toc_pages = {
        int(b["page_number"])
        for b in clean_blocks
        if b.get("type") == "toc_entry" and int(b["page_number"]) <= max_front_toc_page
    }
    starts: list[tuple[int, int, str, str]] = []
    seen_backmatter_index = False
    idx = 0
    while idx < len(clean_blocks):
        blk = clean_blocks[idx]
        if blk.get("type") != "heading":
            idx += 1
            continue
        pnum = int(blk["page_number"])
        _, title, _ = parse_tagged_text(re.sub(r"<sup>.*?</sup>", "", str(blk.get("tagged_text") or "")))
        title = title.replace("\n", " ").replace("&amp;", "&").strip()
        if (
            not title
            or NON_SECTION_SALUTATION_RE.match(title)
            or _PLATE_LABEL_RE.match(title)
            or _BRACKETED_ROMAN_HEADER_RE.match(title)
            or (pnum in toc_pages and "CONTENT" not in title.upper())
        ):
            idx += 1
            continue

        lvl = int(blk.get("heading_level") or 2)
        first_alpha = next((ch for ch in title if ch.isalpha()), "")
        starts_lowercase = bool(first_alpha and first_alpha.islower())
        is_plates_div = bool(re.match(r"^\s*PLATES\s+TO\s+ILLUSTRATE\b", title, re.IGNORECASE))
        m_bare_app = _BARE_APPENDIX_LETTER_RE.match(title)
        is_bare_app_continuation = bool(m_bare_app and starts and starts[-1][2] == "appendix")
        if is_bare_app_continuation and m_bare_app is not None:
            if starts[-1][3].upper().rstrip(".,") in {"APPENDIX", "APPENDICES"}:
                starts[-1] = (starts[-1][0], starts[-1][1], "appendix", f"APPENDIX {m_bare_app.group(1)}")
                idx += 1
                continue
            title = f"APPENDIX {m_bare_app.group(1)}"

        is_landmark = (
            (lvl == 1 and len(title) <= 120 and not starts_lowercase and not _EPISTOLARY_DISPATCH_HEAD_RE.search(title))
            or bool(CHAPTER_HEAD_RE.match(title))
            or is_plates_div
            or is_bare_app_continuation
        )
        if not is_landmark:
            idx += 1
            continue

        title, consumed_next = _merge_adjacent_heading_subtitle(
            title, idx=idx, pnum=pnum, lvl=lvl, is_plates_div=is_plates_div, clean_blocks=clean_blocks
        )
        norm_upper = title.rstrip(".").strip().upper()
        if _is_duplicate_landmark_start(title, norm_upper, pnum, starts, seen_backmatter_index=seen_backmatter_index):
            idx += 1
            continue

        kind = "backmatter" if is_plates_div else _infer_section_kind(title, pnum)
        if kind in {"backmatter", "index"} and norm_upper.startswith("INDEX"):
            seen_backmatter_index = True
        elif seen_backmatter_index and kind == "chapter":
            kind = "backmatter"
        elif (
            starts
            and starts[-1][2] == "appendix"
            and kind == "chapter"
            and re.match(r"^\s*(?:SEPARATE\s+CORRESPONDENCE|ADDENDUM|SUPPLEMENT)\b", title, re.IGNORECASE)
        ):
            kind = "appendix"
        starts.append((idx, pnum, kind, clip_section_title(title)))
        idx += 2 if consumed_next else 1

    first_fm_idx = next((si for si, s in enumerate(starts) if s[2] == "frontmatter" and s[1] <= 15), None)
    if first_fm_idx is not None and first_fm_idx > 0:
        for si in range(first_fm_idx):
            if starts[si][2] == "chapter":
                starts[si] = (starts[si][0], starts[si][1], "frontmatter", starts[si][3])

    if not starts:
        return [{"kind": "chapter", "title": "Complete Text", "start_page": 1, "end_page": page_count}]
    return _build_block_sliced_specs(starts, clean_blocks, page_count)

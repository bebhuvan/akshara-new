"""Where prose may be stitched across a page turn, a plate leaf or a margin seam, and where it may not.

Pure predicates used by `book_ast.py`; split out under the DECISIONS.md D52 size ratchet so the stitching
rules have one small, testable home.
"""

from __future__ import annotations

import re
from typing import Any

from akshara.core.tags import parse_tagged_text


_TRAILING_CLOSERS_RE = re.compile(r"[\)\]\"'”’\}]+$")
_PLATE_CREDIT_OR_LOCATOR_RE = re.compile(
    r"^\s*(?:[\(\[].*[\)\]]\.?$|(?:plate|fig\.?|figure|map|plan|vol\.|p\.|page)\b)|"
    r"\b(?:(?:sculp|del|pinx|lith|imp)\.?|engraved\b|photograph\b|"
    r"(?:painted|engraved|drawn|etched|lithographed|photographed|printed|published)\s+by\b)|"
    r"\bsc\.?\s*$",
    re.IGNORECASE,
)
_ORNAMENT_ILLUS_RE = re.compile(
    r"^\s*(?:\[\s*illustration(?:\s*:\s*)?)?"
    r"(?:decorative\s+(?:line|rule|divider|curly\s+brace|bracket|ornament|border|flourish)|"
    r"printer'?s?\s+ornament|"
    r"(?:[a-z]+\s+){0,2}publisher'?s?\s+(?:monogram|logo|colophon|device|mark))\b",
    re.IGNORECASE,
)


def ends_sentence_stop(plain_text: str) -> bool:
    s = (plain_text or "").rstrip()
    if not s:
        return True
    if s[-1] in ".!?\"'”’":
        return True
    core = _TRAILING_CLOSERS_RE.sub("", s).rstrip()
    return not core or core[-1] in ".!?"


def allows_uppercase_margin_seam_join(prev_plain: str, next_plain: str) -> bool:
    s = (prev_plain or "").rstrip()
    if not s or ends_sentence_stop(s):
        return False
    last_line = (prev_plain or "").rsplit("\n", 1)[-1]
    if "\t" in last_line or re.search(r"&c\.?[:;—–\-]?\s*$", s, re.IGNORECASE):
        return False
    core = _TRAILING_CLOSERS_RE.sub("", s).rstrip()
    if not core or core[-1] in ":;—–":
        return False
    nxt = (next_plain or "").lstrip()
    if not nxt or re.match(r"^(?:\(\d+\)|\([a-zA-Z]\)|\d+\.\s)", nxt):
        return False
    return True


def is_plate_apparatus_block(blk: dict[str, Any]) -> bool:
    btype = blk.get("type")
    if btype == "caption":
        return True
    if btype not in {"body", "heading", "imprint"}:
        return False
    if blk.get("continues_from_prev") or blk.get("continues_to_next"):
        return False
    plain = re.sub(r"\s+", " ", str(blk.get("plain_text") or "")).strip()
    if btype == "imprint":
        return bool(plain and len(plain) <= 180)
    if not plain or len(plain) > 120:
        return False
    return bool(_PLATE_CREDIT_OR_LOCATOR_RE.search(plain))


def is_plate_only_leaf(p_blocks: list[dict[str, Any]]) -> bool:
    if not p_blocks:
        return False
    has_real_illus = any(
        b.get("type") == "illustration" and not _ORNAMENT_ILLUS_RE.match(str(b.get("plain_text") or ""))
        for b in p_blocks
    )
    if not has_real_illus:
        return False
    return all(b.get("type") == "illustration" or is_plate_apparatus_block(b) for b in p_blocks)


def ends_incomplete_prose(prev_tagged: str) -> bool:
    _, prev_plain, _ = parse_tagged_text(re.sub(r"\[\[(?:NOTE|FOLIO|FNFOLIO):[^\]]+\]\]", "", prev_tagged or ""))
    prev_clean = prev_plain.rstrip()
    return bool(prev_clean) and not ends_sentence_stop(prev_clean)


def intervening_leaves_prose_free(
    open_end: int,
    pnum: int,
    blocks_by_page: dict[int, list[dict[str, Any]]],
    pages_by_num: dict[int, dict[str, Any]],
) -> bool:
    if open_end + 1 == pnum:
        return True
    if not (1 <= pnum - open_end - 1 <= 6):
        return False
    for q in range(open_end + 1, pnum):
        if pages_by_num.get(q, {}).get("status") == "fail_closed":
            return False
        q_blocks = [
            b
            for b in blocks_by_page.get(q, [])
            if b.get("type")
            not in {"header", "footer", "page_number", "running_header", "folio", "scanner_residue", "noise"}
        ]
        if not q_blocks:
            continue
        if is_plate_only_leaf(q_blocks):
            continue
        if any(b.get("type") not in {"illustration", "caption"} for b in q_blocks):
            return False
    return True


def is_index_entry_continuation(prev_node: dict[str, Any], next_plain: str) -> bool:
    next_s = (next_plain or "").lstrip()
    prev_lines = [ln.strip() for ln in str(prev_node.get("plain_text") or "").splitlines() if ln.strip()]
    if not next_s or not prev_lines:
        return False
    if next_s[0] in {"—", "–"}:
        return True
    prev_last = prev_lines[-1]
    prev_ends_complete = prev_last.endswith(".") and not re.search(
        r"\b(?:pp?|vol|vols|ff|seq|cf|q\.v|n|no|nos|st|dr|mr|mrs|sir|capt|col|gen|rev|hon|etc|ib|ibid|id|op|cit)\.$",
        prev_last,
        re.I,
    )
    if prev_ends_complete:
        return False
    return bool(
        next_s[0].islower()
        or next_s[0] in "(,;–—"
        or re.match(r"^(?:\d{1,4}|[ivxlcdm]{1,6})(?:\s*[,;.:–—-]|\s*$)", next_s)
    )


def can_join_open_paragraph(
    open_paragraph: dict[str, Any] | None,
    next_blk: dict[str, Any],
    pjoin: dict[str, Any],
    pnum: int,
    *,
    intervening_clean: bool = True,
    logical_adjacent: bool = False,
) -> bool:
    """Single source of truth for cross-page paragraph/blockquote stitching (shared by `page_anchor` suppression
    and `should_join` so a `[p. N]` folio turn is NEVER dropped at a paragraph/blockquote boundary).
    """
    if open_paragraph is None:
        return False
    open_end = int(open_paragraph.get("end_page") or -1)
    if not (
        logical_adjacent or open_end == pnum - 1 or (open_end < pnum and open_end >= pnum - 7 and intervening_clean)
    ):
        return False
    if open_paragraph.get("kind") not in {"paragraph", "blockquote", "list_item"}:
        return False
    btype = next_blk.get("type")
    if btype not in {"body", "blockquote"}:
        return False
    bid = next_blk.get("block_id")
    explicit_join = (
        pjoin.get("verdict") == "join_same_paragraph" and pjoin.get("right_block_id") in {None, bid}
    ) or bool(next_blk.get("continues_from_prev"))
    kind_compatible = (
        open_paragraph["kind"] == ("blockquote" if btype == "blockquote" else "paragraph")
        or open_paragraph["kind"] == "blockquote"
        or (open_paragraph["kind"] == "list_item" and btype == "body")
        or explicit_join
    )
    if not kind_compatible:
        return False
    if open_end < pnum - 1 and not logical_adjacent and not ends_incomplete_prose(open_paragraph["tagged_text"]):
        return False
    if explicit_join:
        return True
    if logical_adjacent and open_end != pnum - 1:
        return bool(pjoin.get("verdict") != "keep_separate" and ends_incomplete_prose(open_paragraph["tagged_text"]))
    return bool(
        pjoin.get("verdict") != "keep_separate"
        and is_syntactic_prose_continuation(open_paragraph["tagged_text"], str(next_blk.get("plain_text") or ""))
    )


def is_syntactic_prose_continuation(prev_tagged: str, next_plain: str) -> bool:
    """Return True when `prev_tagged` ends mid-sentence without terminal punctuation and `next_plain` begins lowercase."""
    _, prev_plain, _ = parse_tagged_text(re.sub(r"\[\[NOTE:[^\]]+\]\]", "", prev_tagged or ""))
    prev_clean = prev_plain.rstrip()
    next_clean = (next_plain or "").lstrip()
    if not prev_clean or not next_clean:
        return False
    return (
        not ends_sentence_stop(prev_clean)
        and next_clean[0].islower()
        and not re.match(r"^[a-z]\s*[=+\-×÷]", next_clean)
    )

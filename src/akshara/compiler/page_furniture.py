"""Page furniture that must not reach the text: repeated section heads and running-head fragments.

Split out of `book_ast.py` under the DECISIONS.md D52 size ratchet.
"""

from __future__ import annotations

import re
from typing import Any

from akshara.ir.ast_shapes import BARE_SECTION_HEAD_RE as BARE_SECTION_HEAD_RE
from akshara.ir.ast_shapes import CHAPTER_HEAD_RE as CHAPTER_HEAD_RE
from akshara.ir.folios import roman_to_int


def collect_running_header_context(blocks: list[dict[str, Any]]) -> tuple[frozenset[str], frozenset[int]]:
    """Collect normalized `running_header` texts and page numbers that already carry a `running_header`."""
    rh_texts: set[str] = set()
    rh_pages: set[int] = set()
    for blk in blocks:
        if blk.get("type") == "running_header":
            rh_pages.add(int(blk["page_number"]))
            norm = re.sub(r"[^a-z0-9]+", " ", str(blk.get("plain_text") or "").lower()).strip()
            if len(norm) >= 4:
                rh_texts.add(norm)
    return frozenset(rh_texts), frozenset(rh_pages)


def filter_section_furniture(
    sec_blocks: list[dict[str, Any]],
    *,
    sec_title: str = "",
    start_p: int = 1,
    sec_kind: str = "",
    spec: dict[str, Any] | None = None,
    rh_context: tuple[frozenset[str], frozenset[int]] | None = None,
) -> list[dict[str, Any]]:
    if spec is not None:
        sec_title = str(spec["title"])
        start_p = int(spec["start_page"])
        sec_kind = str(spec["kind"])
    rh_texts, rh_pages = rh_context if rh_context is not None else (None, None)
    return [
        b
        for b in sec_blocks
        if not is_repeated_section_furniture(
            b,
            sec_title=sec_title,
            start_p=start_p,
            sec_kind=sec_kind,
            book_running_headers=rh_texts,
            pages_with_running_header=rh_pages,
        )
    ]


def record_filtered_section_furniture(
    pre_spread_blocks: list[dict[str, Any]],
    post_spread_blocks: list[dict[str, Any]],
    post_furn_blocks: list[dict[str, Any]],
    discarded: list[dict[str, str]],
) -> None:
    """Log blocks intentionally suppressed by horizontal spread stitching or `filter_section_furniture`."""
    kept_spread = {
        str(v)
        for b in post_spread_blocks
        for k in ("block_id", "right_block_id")
        for v in ([b.get(k)] if b.get(k) else [])
    } | {str(v) for b in post_spread_blocks for v in (b.get("right_block_ids") or []) if v}
    for b in pre_spread_blocks:
        bid = str(b["block_id"])
        if bid not in kept_spread:
            discarded.append({"block_id": bid, "reason": "repeated_section_furniture"})

    kept_furn = {str(b["block_id"]) for b in post_furn_blocks}
    for b in post_spread_blocks:
        bid = str(b["block_id"])
        if bid not in kept_furn:
            discarded.append({"block_id": bid, "reason": "repeated_section_furniture"})


def build_orphan_table_paragraph(tbl: dict[str, Any], folio_by_page: dict[int, str]) -> dict[str, Any] | None:
    """Convert a degenerate 1-row / 0-body-row table candidate into a paragraph node conserving all block IDs."""
    orphan_rows = [*(tbl.get("header_rows") or []), *(tbl.get("body_rows") or [])]
    orphan_parts = [
        str(c.get("tagged_text") or "").strip()
        for r in orphan_rows
        for c in (r.get("cells") or [])
        if str(c.get("plain_text") or "").strip()
    ]
    if tbl.get("caption_tagged"):
        orphan_parts.insert(0, str(tbl["caption_tagged"]))
    if not orphan_parts:
        return None
    sp = int(tbl["start_page"])
    return {
        "kind": "paragraph",
        "block_ids": [
            *tbl.get("caption_block_ids", []),
            *(str(r["block_id"]) for r in orphan_rows if r.get("block_id")),
        ],
        "page_number": sp,
        "end_page": int(tbl["end_page"]),
        "printed_folio": folio_by_page.get(sp, str(sp)),
        "tagged_text": " — ".join(orphan_parts),
        "margin_notes": list(tbl.get("margin_notes") or []),
    }


def partition_unmapped_section_margins(
    sec_blocks: list[dict[str, Any]],
    margin_by_target: dict[str, list[dict[str, Any]]],
    discarded: list[dict[str, str]],
) -> dict[int, list[dict[str, Any]]]:
    """Route unmapped `margin_note` blocks: bare column heads go to `discarded`; figure-page locators attach to figures."""
    mapped_ids = {str(m["block_id"]) for ms in margin_by_target.values() for m in ms}
    illus_pages = {int(b["page_number"]) for b in sec_blocks if b.get("type") == "illustration"}
    fig_margins_by_page: dict[int, list[dict[str, Any]]] = {}
    for b in sec_blocks:
        if b.get("type") != "margin_note" or str(b["block_id"]) in mapped_ids:
            continue
        bid = str(b["block_id"])
        if is_bare_column_head(str(b.get("plain_text") or "")):
            discarded.append({"block_id": bid, "reason": "column_head"})
        elif int(b["page_number"]) in illus_pages:
            fig_margins_by_page.setdefault(int(b["page_number"]), []).append(b)
    return fig_margins_by_page


def is_repeated_section_furniture(
    blk: dict[str, Any],
    *,
    sec_title: str,
    start_p: int,
    sec_kind: str = "",
    book_running_headers: set[str] | frozenset[str] | None = None,
    pages_with_running_header: set[int] | frozenset[int] | None = None,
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
    if (
        btype in {"body", "heading"}
        and bbox != [0, 0, 1000, 1000]
        and int(bbox[1]) <= 95
        and len(raw_txt) <= 70
        and (raw_txt.isupper() or raw_txt.rstrip(".").isupper())
    ):
        norm_blk = re.sub(r"[^A-Z0-9]+", " ", raw_txt.upper()).strip()
        norm_sec = re.sub(r"[^A-Z0-9]+", " ", sec_title.upper()).strip()
        if len(norm_blk) >= 5 and norm_blk in norm_sec:
            return True
        if (
            btype == "heading"
            and int(bbox[3]) <= 105
            and book_running_headers
            and pages_with_running_header is not None
            and pnum not in pages_with_running_header
            and not (sec_kind == "frontmatter" and pnum <= 12)
        ):
            norm_rh = re.sub(r"[^a-z0-9]+", " ", raw_txt.lower()).strip()
            if len(norm_rh) >= 4 and norm_rh in book_running_headers:
                return True
    return False


_COLUMN_HEAD_WORDS = frozenset({"PAGE", "PAGES", "FOLIO", "FOLIOS", "CHAP", "CHAPTER"})
_PART_DIVIDER_HEAD_RE = re.compile(
    r"^\s*(?:PART|BOOK|SECTION|DIVISION|SERIES)\s+"
    r"(?:[IVXLCDM\d]+|ONE|TWO|THREE|FOUR|FIVE|SIX|SEVEN|EIGHT|NINE|TEN|FIRST|SECOND|THIRD|FOURTH|FIFTH)\b",
    re.IGNORECASE,
)
_NUMBERED_LIST_ITEM_RE = re.compile(r"^\s*(\d{1,2})\.\s+")


def is_bare_column_head(text: str) -> bool:
    """A digitless "PAGE" / "CHAPTER PAGE" / "A. D. Page" column head over a contents or index list: furniture, not a title (D47)."""
    cleaned = re.sub(r"<[^>]+>", "", text)
    cleaned = re.sub(r"[.\-–—,:;]+", " ", cleaned).upper()
    words = cleaned.split()
    if not words or len(" ".join(words)) > 14:
        return False
    idx = 0
    while idx < len(words):
        if words[idx] == "A" and idx + 1 < len(words) and words[idx + 1] == "D":
            idx += 2
            continue
        if words[idx] not in _COLUMN_HEAD_WORDS:
            return False
        idx += 1
    return True


_EPIGRAPH_LEAF_TYPES = frozenset({"epigraph", "blockquote", "verse"})


def _is_standalone_part_divider_leaf(page_blocks: list[dict[str, Any]]) -> bool:
    return (
        1 <= len(page_blocks) <= 4
        and all(b.get("type") == "heading" for b in page_blocks)
        and bool(_PART_DIVIDER_HEAD_RE.match(str(page_blocks[0].get("plain_text") or "").replace("\n", " ").strip()))
    )


def pull_back_preceding_part_divider(
    clean_blocks: list[dict[str, Any]],
    chosen_idx: int,
    cursor_idx: int,
) -> int:
    """Pull a section start back to include a same-page level-1 heading, same-page chapter-opening margin notes,
    or an immediately preceding standalone Part/Book half-title divider leaf (up to 2 pages back across a blank verso,
    or across a standalone epigraph/quotation leaf sitting between the Part divider and the chapter opening).
    """
    if chosen_idx <= cursor_idx:
        return chosen_idx
    actual_p = int(clean_blocks[chosen_idx]["page_number"])
    above_b = clean_blocks[chosen_idx - 1]
    if (
        above_b.get("type") == "heading"
        and int(above_b["page_number"]) == actual_p
        and int(above_b.get("heading_level") or 2) == 1
    ):
        chosen_idx -= 1
    first_same_p = chosen_idx
    while first_same_p > cursor_idx and int(clean_blocks[first_same_p - 1]["page_number"]) == actual_p:
        first_same_p -= 1
    if first_same_p < chosen_idx and all(b.get("type") == "margin_note" for b in clean_blocks[first_same_p:chosen_idx]):
        chosen_idx = first_same_p
    if chosen_idx <= cursor_idx:
        return chosen_idx
    prev_blk = clean_blocks[chosen_idx - 1]
    prev_p = int(prev_blk["page_number"])
    if not (actual_p - 2 <= prev_p < actual_p):
        return chosen_idx
    first_prev = chosen_idx - 1
    while first_prev > cursor_idx and int(clean_blocks[first_prev - 1]["page_number"]) == prev_p:
        first_prev -= 1
    prev_page_blocks = clean_blocks[first_prev:chosen_idx]
    if _is_standalone_part_divider_leaf(prev_page_blocks):
        return first_prev
    if (
        1 <= len(prev_page_blocks) <= 4
        and all(b.get("type") in _EPIGRAPH_LEAF_TYPES for b in prev_page_blocks)
        and first_prev > cursor_idx
    ):
        prev2_p = int(clean_blocks[first_prev - 1]["page_number"])
        if prev_p - 2 <= prev2_p < prev_p:
            first_prev2 = first_prev - 1
            while first_prev2 > cursor_idx and int(clean_blocks[first_prev2 - 1]["page_number"]) == prev2_p:
                first_prev2 -= 1
            if _is_standalone_part_divider_leaf(clean_blocks[first_prev2:first_prev]):
                return first_prev2
    return chosen_idx


def rebalance_orphan_boundary_margins(
    clean_blocks: list[dict[str, Any]],
    si: int,
    ei: int,
    sec_idx: int,
    section_specs: list[dict[str, Any]],
) -> tuple[int, int]:
    """Transfer chapter-opening `margin_note` blocks stranded at the prose-less tail of a preceding section
    onto the opening section on that same page, preserving an exact non-overlapping `[si, ei)` partition.
    """
    if sec_idx > 1 and 0 < si < len(clean_blocks):
        prev_spec = section_specs[sec_idx - 2]
        if "block_segments" not in prev_spec and int(prev_spec.get("end_block_idx", -1)) == si:
            prev_si = int(prev_spec.get("start_block_idx", 0))
            open_p = int(clean_blocks[si]["page_number"])
            k = si
            while k > prev_si and int(clean_blocks[k - 1]["page_number"]) == open_p:
                k -= 1
            if k < si and all(b.get("type") == "margin_note" for b in clean_blocks[k:si]):
                si = k
    if sec_idx < len(section_specs) and 0 < ei < len(clean_blocks):
        nxt_spec = section_specs[sec_idx]
        if "block_segments" not in nxt_spec and int(nxt_spec.get("start_block_idx", -1)) == ei:
            next_open_p = int(clean_blocks[ei]["page_number"])
            k = ei
            while k > si and int(clean_blocks[k - 1]["page_number"]) == next_open_p:
                k -= 1
            if k < ei and all(b.get("type") == "margin_note" for b in clean_blocks[k:ei]):
                ei = k
    return si, ei


def reorder_twocol_numbered_list_runs(p_blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Reorder a contiguous run of numbered `list_item` blocks emitted row-by-row across two disjoint
    columns (`1, 6, 2, 7, ..., 5, 10`) into column-major sequential order (`1..10`).
    """
    if len(p_blocks) < 4:
        return p_blocks
    out = list(p_blocks)
    idx = 0
    while idx < len(out):
        if out[idx].get("type") != "list_item":
            idx += 1
            continue
        end = idx + 1
        while end < len(out) and out[end].get("type") == "list_item":
            end += 1
        run = out[idx:end]
        if len(run) >= 4:
            parsed: list[tuple[int, int, int, int, dict[str, Any]]] = []
            ok = True
            for b in run:
                m = _NUMBERED_LIST_ITEM_RE.match(str(b.get("plain_text") or ""))
                bb = b.get("bbox")
                if not m or not (isinstance(bb, list) and len(bb) == 4) or bb == [0, 0, 1000, 1000]:
                    ok = False
                    break
                parsed.append((int(m.group(1)), int(bb[0]), int(bb[1]), int(bb[2]), b))
            if ok:
                raw_nums = [x[0] for x in parsed]
                expected = list(range(1, len(parsed) + 1))
                if raw_nums != expected and sorted(raw_nums) == expected:
                    # Find a clean horizontal column split `max(left.x1) <= min(right.x0) + 20`.
                    xs_sorted = sorted(parsed, key=lambda x: x[1])
                    best_split = None
                    for cut in range(2, len(xs_sorted) - 1):
                        left_grp = xs_sorted[:cut]
                        right_grp = xs_sorted[cut:]
                        if max(x[3] for x in left_grp) <= min(x[1] for x in right_grp) + 20:
                            col_major = sorted(left_grp, key=lambda x: x[2]) + sorted(right_grp, key=lambda x: x[2])
                            if [x[0] for x in col_major] == expected:
                                best_split = [x[4] for x in col_major]
                                break
                    if best_split is not None:
                        out[idx:end] = best_split
        idx = end
    return out

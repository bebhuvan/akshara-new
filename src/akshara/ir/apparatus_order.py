"""Pure page-footnote ordering and bibliographic/table-note classification invariants."""

from __future__ import annotations

import re
from typing import Any

# Every block type whose callouts the compiler links to a footnote (margin notes since 2026-11-15; epigraphs included per book_ast).
FOOTNOTE_CALLOUT_CARRIERS = frozenset(
    {
        "body",
        "heading",
        "blockquote",
        "epigraph",
        "verse",
        "table_row",
        "caption",
        "illustration",
        "list_item",
        "toc_entry",
        "table_caption",
        "margin_note",
    }
)
VALID_SYMBOL_MARKERS = frozenset({"*", "**", "†", "††", "‡", "§", "‖", "¶"})

_BIBLIO_OR_TABLE_NOTE_RE = re.compile(
    r"^\s*(?:notes?\b\s*[.:—–\-]|n\.?\s*b\.?\b|vide\b|"
    r"(?:compiled|extracted|taken|adapted|abridged|derived)\s+from\b|"
    r"see\s+(?!(?:also|ante|post|above|below|infra|supra)\b)(?-i:[A-Z])|cf\.\b|"
    r"(?:report|return|resolution|minutes?|proceedings|despatch)\b[^.]{0,90}\bp{1,2}\.\s*\d+)",
    re.IGNORECASE,
)
_MS_ABBREV_KEY_RE = re.compile(
    r"^\s*[A-Z]{1,4}\.?\s+means\b.*\b(?:MS\.|MSS\.|ed\.|litho\.)",
)
_FN_SYMBOL_ORDER = ("*", "†", "‡", "§", "‖", "¶")


def is_unnumbered_bibliographic_note(plain_text: str, prev_block_type: str | None = None) -> bool:
    """Return True when an unlabelled footnote block is a standalone table `Note.—`, manuscript key, or citation."""
    txt = plain_text.strip()
    if not txt:
        return False
    if _BIBLIO_OR_TABLE_NOTE_RE.match(txt):
        return True
    if prev_block_type == "toc_entry":
        return True
    if _MS_ABBREV_KEY_RE.search(txt):
        return True
    if prev_block_type == "table_row" and re.search(
        r"\b(?:vol\.|pp?\.\s*\d+|appendix\s+[ivxlcdm]+)\b", txt, re.IGNORECASE
    ):
        return True
    return False


def _fn_label_rank(raw_label: Any) -> tuple[int, int] | None:
    if raw_label is None:
        return None
    s = str(raw_label).strip().strip("()[]").rstrip(".")
    if not s:
        return None
    if s.isdigit():
        return (1, int(s))
    if len(s) == 1 and s.isalpha():
        return (2, ord(s.lower()))
    if s in _FN_SYMBOL_ORDER:
        return (3, _FN_SYMBOL_ORDER.index(s))
    return None


def _fn_ranks_monotonic(fns: list[dict[str, Any]]) -> bool:
    ranks = [r for r in (_fn_label_rank(f.get("note_label")) for f in fns) if r is not None]
    for a, b in zip(ranks, ranks[1:]):
        if a[0] == b[0] and a[1] > b[1]:
            return False
    return True


def order_two_column_page_footnotes(page_blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Reorder footnote blocks on a page from horizontal Y-zigzag into column-major `(Left, Right)` order
    when all footnotes partition cleanly across a physical vertical gutter (`>= 16` norm units) and
    column-major ordering preserves monotonic footnote numbering; also restore ascending printed numerical
    order for row-major multi-column numbered footnote grids (e.g. `1|2, 3|4, 5|6` emitted column-major).
    """
    fn_indices = [idx for idx, b in enumerate(page_blocks) if b.get("type") == "footnote"]
    if len(fn_indices) < 2:
        return page_blocks
    fns = [page_blocks[idx] for idx in fn_indices]

    # Row-major numbered footnote grids (2-col / 3-col) occasionally get emitted column-major (`1,3,5,2,4,6`).
    # When all non-continuation footnotes on the page form a contiguous unique integer range `k..k+n-1`
    # (no unlabelled same-page continuations interleaved), restore ascending printed numerical order.
    lead_cont_n = 0
    while (
        lead_cont_n < len(fns)
        and fns[lead_cont_n].get("note_label") is None
        and (lead_cont_n == 0 or fns[lead_cont_n].get("continues_from_prev"))
    ):
        lead_cont_n += 1
    numbered_tail = fns[lead_cont_n:]
    tail_lbls = [str(f.get("note_label") or "").strip().strip("()[]").rstrip(".") for f in numbered_tail]
    if len(tail_lbls) >= 4 and all(lbl.isdigit() for lbl in tail_lbls):
        tail_nums = [int(lbl) for lbl in tail_lbls]
        expected_seq = list(range(min(tail_nums), min(tail_nums) + len(tail_nums)))
        if sorted(tail_nums) == expected_seq and tail_nums != expected_seq:
            reordered = fns[:lead_cont_n] + [
                f
                for _, f in sorted(
                    zip(tail_nums, numbered_tail, strict=True),
                    key=lambda pair: pair[0],
                )
            ]
            out = list(page_blocks)
            for slot_idx, fn_blk in zip(fn_indices, reordered):
                out[slot_idx] = fn_blk
            return out

    if any(not isinstance(f.get("bbox"), list) or len(f["bbox"]) != 4 or f["bbox"] == [0, 0, 1000, 1000] for f in fns):
        return page_blocks

    best_gutter: int | None = None
    for g in range(370, 615, 5):
        left = [f for f in fns if int(f["bbox"][2]) <= g + 8]
        right = [f for f in fns if int(f["bbox"][0]) >= g - 8]
        if left and right and len(left) + len(right) == len(fns):
            gap = min(int(f["bbox"][0]) for f in right) - max(int(f["bbox"][2]) for f in left)
            if gap >= 16:
                best_gutter = g
                break
    if best_gutter is None:
        return page_blocks

    cols = ["L" if int(f["bbox"][2]) <= best_gutter + 8 else "R" for f in fns]
    if "RL" not in "".join(cols):
        return page_blocks

    col_major = sorted(
        fns,
        key=lambda f: (0 if int(f["bbox"][2]) <= best_gutter + 8 else 1, int(f["bbox"][1]), int(f["bbox"][0])),
    )
    if not _fn_ranks_monotonic(col_major):
        return page_blocks

    last_left_idx = max(i for i, c in enumerate(cols) if c == "L")
    has_unlbl_r_before_l = any(cols[i] == "R" and fns[i].get("note_label") is None for i in range(last_left_idx))
    labels_repaired = not _fn_ranks_monotonic(fns) and _fn_ranks_monotonic(col_major)
    if not (has_unlbl_r_before_l or labels_repaired):
        return page_blocks

    out = list(page_blocks)
    for slot_idx, fn_blk in zip(fn_indices, col_major):
        out[slot_idx] = fn_blk
    return out

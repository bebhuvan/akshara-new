"""Where prose may be stitched across a page turn, a plate leaf or a margin seam, and where it may not.

Pure predicates used by `book_ast.py`; split out under the DECISIONS.md D52 size ratchet so the stitching
rules have one small, testable home.
"""

from __future__ import annotations

import re
from typing import Any

from akshara.core.tags import parse_tagged_text
from akshara.ir.ast_shapes import iter_index_subentries
from akshara.ir.line_wraps import merge_hyphenated_tagged_pair

_TRAILING_CLOSERS_RE = re.compile(r"[\)\]\"'”’\}]+$")
_COLON_DASH_INTRO_RE = re.compile(r"[:;]\s*[-–—]{1,4}\s*$")
_DANGLING_FUNCTION_WORD_RE = re.compile(
    r"\b(?:the|a|an|of|and|or|that|which|whose|by|from|into|upon|under|with|for|in|at|on|"
    r"between|among|against|towards?|called|named|styled|termed|entitled)\s*$",
    re.IGNORECASE,
)
_DANGLING_COMPOUND_PROPER_MOD_RE = re.compile(
    r"\b(?:of|in|from|into|for|under|throughout|across|all)\s+British\s*$",
)
_COMPOUND_PROPER_HEAD_RE = re.compile(
    r"^(?:India|Burma|Baluchistan|Guiana|Malaya|North|East|West|South|Territory|Territories|Dominions|Rule|Crown|Empire|Isles)\b",
)
_NEW_SENTENCE_CAP_START_RE = re.compile(
    r"^(?:The|This|These|Those|It|There|Here|However|Moreover|Furthermore|Nevertheless|"
    r"In|On|At|For|By|CHAPTER|CHAP\.|SECTION|APPENDIX|PART|BOOK|LECTURE)\b|\s*(?:\d+\.|\(\d+\))",
)
_INDEX_ENDS_COMPLETE_LOCATOR_RE = re.compile(
    r"[,;–—-]\s*\d{1,4}(?:\s*[–—-]\s*\d{1,4})?(?:\s*(?:ff?\.?|sqq?\.?|n\.?))?\s*$",
    re.IGNORECASE,
)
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
    return not (not nxt or re.match(r"^(?:\(\d+\)|\([a-zA-Z]\)|\d+\.\s)", nxt))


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


def ends_mid_sentence_for_table_deferral(prev_tagged: str) -> bool:
    """Return True when `prev_tagged` breaks genuinely mid-sentence (not at `.!?` or `:—`/`:-` introducing a table)."""
    _, prev_plain, _ = parse_tagged_text(re.sub(r"\[\[(?:NOTE|FOLIO|FNFOLIO):[^\]]+\]\]", "", prev_tagged or ""))
    prev_clean = prev_plain.rstrip()
    if not prev_clean or ends_sentence_stop(prev_clean):
        return False
    core = _TRAILING_CLOSERS_RE.sub("", prev_clean).rstrip()
    return not (not core or core[-1] in ":;—–" or _COLON_DASH_INTRO_RE.search(core))


def _allows_table_deferral_resume(
    prev_tagged: str,
    cand: dict[str, Any],
    pjoin: dict[str, Any] | None = None,
) -> bool:
    cand_plain = str(cand.get("plain_text") or "")
    if is_syntactic_prose_continuation(prev_tagged, cand_plain):
        return True
    if (
        pjoin
        and pjoin.get("verdict") == "join_same_paragraph"
        and pjoin.get("right_block_id") in {None, cand.get("block_id")}
    ):
        _, prev_plain, _ = parse_tagged_text(re.sub(r"\[\[(?:NOTE|FOLIO|FNFOLIO):[^\]]+\]\]", "", prev_tagged or ""))
        prev_clean = prev_plain.rstrip()
        if prev_clean and not prev_clean.endswith(",") and not prev_clean[-1].isdigit():
            return True
    return False


def select_page_lead_block(
    active_p_blocks: list[dict[str, Any]],
    open_paragraph: dict[str, Any] | None,
    *,
    pjoin: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Choose the lead block for cross-page paragraph join checks, skipping leading figures (D53.3) or
    floating box tables that interrupt an unfinished sentence (`B9`).
    """
    first_blk = active_p_blocks[0]
    if open_paragraph is None or open_paragraph.get("kind", "paragraph") not in {"paragraph", "blockquote"}:
        return first_blk
    prev_tagged = str(open_paragraph.get("tagged_text") or "")
    if not ends_incomplete_prose(prev_tagged):
        return first_blk
    lead = next((b for b in active_p_blocks if b.get("type") not in {"illustration", "caption"}), first_blk)
    if lead.get("type") in {"table_caption", "table_row"} and ends_mid_sentence_for_table_deferral(prev_tagged):
        cand = next(
            (
                b
                for b in active_p_blocks
                if b.get("type") not in {"illustration", "caption", "table_caption", "table_row"}
            ),
            None,
        )
        if (
            cand is not None
            and cand.get("type") in {"body", "blockquote"}
            and _allows_table_deferral_resume(prev_tagged, cand, pjoin)
        ):
            return cand
    return lead


_FURNITURE_TYPES = frozenset({"header", "footer", "page_number", "running_header", "folio", "scanner_residue", "noise"})
_TABLE_LEAF_TYPES = frozenset({"table_row", "table_caption", "illustration", "caption"})


def is_table_only_leaf(p_blocks: list[dict[str, Any]]) -> bool:
    """Return True when a page holds table rows (and optional captions/figures) with no prose or headings."""
    return (
        bool(p_blocks)
        and any(b.get("type") == "table_row" for b in p_blocks)
        and all(b.get("type") in _TABLE_LEAF_TYPES for b in p_blocks)
    )


def next_prose_after_table(
    sec_pages: list[int],
    cur_page_idx: int,
    blocks_by_page: dict[int, list[dict[str, Any]]],
    pages_by_num: dict[int, dict[str, Any]],
    *,
    max_lookahead: int = 4,
) -> dict[str, Any] | None:
    """Return the first prose block on the next non-blank, non-plate, non-table leaf (if no heading intervenes)."""
    for q in sec_pages[cur_page_idx + 1 : cur_page_idx + 1 + max_lookahead]:
        if pages_by_num.get(q, {}).get("status") == "fail_closed":
            return None
        q_blocks = [b for b in blocks_by_page.get(q, []) if b.get("type") not in _FURNITURE_TYPES]
        if not q_blocks or is_plate_only_leaf(q_blocks) or is_table_only_leaf(q_blocks):
            continue
        lead = next((b for b in q_blocks if b.get("type") not in {"illustration", "caption"}), None)
        return lead if (lead is not None and lead.get("type") in {"body", "blockquote"}) else None
    return None


def is_deferred_table_open_leaf(
    open_paragraph: dict[str, Any] | None,
    active_p_blocks: list[dict[str, Any]],
    next_page_prose: dict[str, Any] | None,
) -> bool:
    """Return True when an entire table-only leaf interrupts an open mid-sentence paragraph that resumes after it."""
    if open_paragraph is None or open_paragraph.get("kind") not in {"paragraph", "blockquote"}:
        return False
    if not is_table_only_leaf(active_p_blocks) or next_page_prose is None:
        return False
    prev_tagged = str(open_paragraph.get("tagged_text") or "")
    if not ends_mid_sentence_for_table_deferral(prev_tagged):
        return False
    return is_syntactic_prose_continuation(prev_tagged, str(next_page_prose.get("plain_text") or ""))


def is_deferred_open_leaf(
    open_paragraph: dict[str, Any] | None,
    active_p_blocks: list[dict[str, Any]],
    *,
    is_plate_leaf: bool,
    next_page_prose: dict[str, Any] | None,
) -> bool:
    """Return True when a whole plate-only or table-only leaf interrupts an unfinished open paragraph."""
    if open_paragraph is None:
        return False
    if (
        is_plate_leaf
        and open_paragraph.get("kind") in {"paragraph", "blockquote", "list_item"}
        and ends_incomplete_prose(open_paragraph["tagged_text"])
    ):
        return True
    return is_deferred_table_open_leaf(open_paragraph, active_p_blocks, next_page_prose)


def should_defer_mid_sentence_table(
    open_paragraph: dict[str, Any] | None,
    p_blocks: list[dict[str, Any]],
    b_idx: int,
    next_page_prose: dict[str, Any] | None = None,
    *,
    pjoin: dict[str, Any] | None = None,
) -> bool:
    """Return True when a floating table starting at `p_blocks[b_idx]` splits `open_paragraph` mid-sentence
    and resuming prose follows the table on the same page or after intervening table leaves (`B9`).
    """
    if open_paragraph is None or open_paragraph.get("kind") not in {"paragraph", "blockquote"}:
        return False
    prev_tagged = str(open_paragraph.get("tagged_text") or "")
    if not ends_mid_sentence_for_table_deferral(prev_tagged):
        return False
    after_tbl = next(
        (nb for nb in p_blocks[b_idx + 1 :] if nb.get("type") not in {"table_row", "table_caption"}),
        None,
    )
    cand = after_tbl if after_tbl is not None else next_page_prose
    if cand is None or cand.get("type") not in {"body", "blockquote"}:
        return False
    return _allows_table_deferral_resume(prev_tagged, cand, pjoin if after_tbl is not None else None)


def intervening_leaves_prose_free(
    open_end: int,
    pnum: int,
    blocks_by_page: dict[int, list[dict[str, Any]]],
    pages_by_num: dict[int, dict[str, Any]],
    *,
    allow_table_leaves: bool = False,
) -> bool:
    if open_end + 1 == pnum:
        return True
    if not (1 <= pnum - open_end - 1 <= 6):
        return False
    for q in range(open_end + 1, pnum):
        if pages_by_num.get(q, {}).get("status") == "fail_closed":
            return False
        q_blocks = [b for b in blocks_by_page.get(q, []) if b.get("type") not in _FURNITURE_TYPES]
        if not q_blocks:
            continue
        if is_plate_only_leaf(q_blocks):
            continue
        if allow_table_leaves and is_table_only_leaf(q_blocks):
            continue
        if any(b.get("type") not in {"illustration", "caption"} for b in q_blocks):
            return False
    return True


def intervening_clean_for_open(
    open_paragraph: dict[str, Any] | None,
    pnum: int,
    blocks_by_page: dict[int, list[dict[str, Any]]],
    pages_by_num: dict[int, dict[str, Any]],
) -> bool:
    """Return True when all leaves between `open_paragraph` and `pnum` lack interrupting prose."""
    if open_paragraph is None:
        return False
    allow_tbl = ends_mid_sentence_for_table_deferral(open_paragraph["tagged_text"])
    return intervening_leaves_prose_free(
        int(open_paragraph["end_page"]),
        pnum,
        blocks_by_page,
        pages_by_num,
        allow_table_leaves=allow_tbl,
    )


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
    # In period-less indexes (e.g. `Abyssinian Church, 75` followed by `acacia, 87, 113`), an entry ending in a
    # complete comma/dash-prefixed page locator does not fuse with a new lowercase headword entry.
    if next_s[0].islower() and _INDEX_ENDS_COMPLETE_LOCATOR_RE.search(prev_last):
        return False
    return bool(
        next_s[0].islower()
        or next_s[0] in "(,;–—"
        or re.match(r"^(?:\d{1,4}|[ivxlcdm]{1,6})(?:\s*[,;.:–—-]|\s*$)", next_s)
    )


def merge_index_entry_continuation(
    prev_idx: dict[str, Any],
    *,
    bid: str,
    idx_plain: str,
    idx_lines_tagged: str,
    folio_seam: str,
) -> None:
    """Merge a wrapped/continued `index_entry` block into `prev_idx`, conserving `bid` in `source_block_ids`."""
    prev_idx.setdefault("source_block_ids", []).append(str(bid))
    prev_idx_tt = str(prev_idx.get("tagged_text") or "").rstrip()
    prev_idx_pt = str(prev_idx.get("plain_text") or "").rstrip()
    nxt_clean = idx_plain.lstrip()
    if nxt_clean.startswith(("—", "–")):
        prev_idx["tagged_text"] = f"{prev_idx_tt}\n{folio_seam}{idx_lines_tagged.lstrip()}"
        prev_idx["plain_text"] = f"{prev_idx_pt}\n{nxt_clean}"
    elif re.search(r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF][-‐]$", prev_idx_tt) and nxt_clean[:1].islower():
        merged_i, did_mi = merge_hyphenated_tagged_pair(prev_idx_tt, idx_lines_tagged.lstrip())
        prev_idx["tagged_text"] = merged_i if did_mi else f"{prev_idx_tt}{idx_lines_tagged.lstrip()}"
        if folio_seam:
            prev_idx["tagged_text"] = prev_idx["tagged_text"] + " " + folio_seam.strip()
        prev_idx["plain_text"] = f"{prev_idx_pt.rstrip('-‐')}{nxt_clean}" if did_mi else f"{prev_idx_pt}{nxt_clean}"
    else:
        sep_i = f" {folio_seam}" if folio_seam else " "
        prev_idx["tagged_text"] = f"{prev_idx_tt}{sep_i}{idx_lines_tagged.lstrip()}"
        prev_idx["plain_text"] = f"{prev_idx_pt} {nxt_clean}"


def preserve_ditto_subentry_source_ids(raw_nodes: list[dict[str, Any]], structured_nodes: list[dict[str, Any]]) -> None:
    """Preserve `source_block_ids` when ditto `index_entry` nodes fold into `IndexSubentry` children."""
    idx_src_by_bid = {
        str(n["block_id"]): list(n["source_block_ids"])
        for n in raw_nodes
        if n.get("kind") == "index_entry" and n.get("source_block_ids")
    }
    if not idx_src_by_bid:
        return
    for n in structured_nodes:
        for sub in iter_index_subentries(n):
            sbid = str(sub.get("block_id") or "")
            if sbid in idx_src_by_bid and not sub.get("source_block_ids"):
                sub["source_block_ids"] = idx_src_by_bid[sbid]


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
    if open_paragraph.get("kind", "paragraph") not in {"paragraph", "blockquote", "list_item"}:
        return False
    btype = next_blk.get("type")
    if btype not in {"body", "blockquote"}:
        return False
    if next_blk.get("_starts_ornamental_dropcap"):
        return False
    bid = next_blk.get("block_id")
    explicit_join = (
        pjoin.get("verdict") == "join_same_paragraph" and pjoin.get("right_block_id") in {None, bid}
    ) or bool(next_blk.get("continues_from_prev"))
    open_kind = open_paragraph.get("kind", "paragraph")
    kind_compatible = (
        open_kind == ("blockquote" if btype == "blockquote" else "paragraph")
        or open_kind == "blockquote"
        or (open_kind == "list_item" and btype == "body")
        or explicit_join
    )
    if not kind_compatible:
        return False
    if open_end < pnum - 1 and not logical_adjacent and not ends_incomplete_prose(open_paragraph["tagged_text"]):
        return False
    if explicit_join:
        return True
    next_plain = str(next_blk.get("plain_text") or "")
    arbiter_blocked = pjoin.get("verdict") == "keep_separate" and pjoin.get("rationale") != "deterministic_syntax_check"
    if arbiter_blocked and open_end == pnum - 1 and open_kind == "paragraph" and btype == "body":
        _, prev_p, _ = parse_tagged_text(
            re.sub(r"\[\[NOTE:[^\]]+\]\]", "", str(open_paragraph.get("tagged_text") or ""))
        )
        prev_c = prev_p.rstrip()
        nb_bb = next_blk.get("bbox")
        last_x0 = open_paragraph.get("_last_x0")
        unindented = not (
            last_x0 is not None and isinstance(nb_bb, list) and len(nb_bb) == 4 and int(nb_bb[0]) > int(last_x0) + 25
        )
        if (
            bool(open_paragraph.get("_last_continues"))
            and unindented
            and bool(_DANGLING_FUNCTION_WORD_RE.search(prev_c))
            and is_syntactic_prose_continuation(open_paragraph["tagged_text"], next_plain)
        ):
            arbiter_blocked = False
    if logical_adjacent and open_end != pnum - 1:
        return bool(not arbiter_blocked and ends_incomplete_prose(open_paragraph["tagged_text"]))
    return bool(not arbiter_blocked and is_syntactic_prose_continuation(open_paragraph["tagged_text"], next_plain))


def is_syntactic_prose_continuation(prev_tagged: str, next_plain: str) -> bool:
    """Return True when `prev_tagged` ends mid-sentence without terminal punctuation and `next_plain`
    begins lowercase, or begins a capitalized proper noun directly after a dangling determiner/conjunction/preposition.
    """
    _, prev_plain, _ = parse_tagged_text(re.sub(r"\[\[NOTE:[^\]]+\]\]", "", prev_tagged or ""))
    prev_clean = prev_plain.rstrip()
    next_clean = (next_plain or "").lstrip()
    if not prev_clean or not next_clean or ends_sentence_stop(prev_clean):
        return False
    if next_clean[0].islower():
        return not re.match(r"^[a-z]\s*[=+\-×÷]", next_clean)
    if next_clean[0].isupper():
        if _DANGLING_FUNCTION_WORD_RE.search(prev_clean):
            return not bool(_NEW_SENTENCE_CAP_START_RE.match(next_clean))
        if _DANGLING_COMPOUND_PROPER_MOD_RE.search(prev_clean) and _COMPOUND_PROPER_HEAD_RE.match(next_clean):
            return True
    return False

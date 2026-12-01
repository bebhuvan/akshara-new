"""Corpus-attested and OCR-witness end-of-line hyphenation resolver for BlockIR.

Transplanted and simplified from `akshara_rebuild/src/akshara/extraction/line_wraps.py`:
operates directly on `tagged_text`, regenerating `plain_text` and `style_spans` via
`parse_tagged_text` with zero fragile character-offset shifting heuristics.
"""

from __future__ import annotations

import itertools
import re
from collections import Counter
from typing import Any

from akshara.core.tags import parse_tagged_text
from akshara.ir.line_wrap_lexicons import (
    _ARABIC_PERSIAN_CLITICS,
    _BOUND_SOFT_WRAP_TAILS,
    _CARDINAL_ONES,
    _CARDINAL_TENS,
    _CLOSED_SINGLE_WORD_COMPOUNDS,
    _COMPOUND_NOUN_HEADS,
    _FISCAL_COMPOUND_HEADS,
    _LEGACY_INLINE_BOUND_TAILS,
    _NON_COMPOUND_HEAD_PREFIXES,
    _PRODUCTIVE_COMPOUND_PREFIXES,
    _SUSPENDED_HYPHEN_RIGHT_STOPS,
)

PROSE_TYPES = frozenset({"body", "blockquote", "footnote", "margin_note", "list_item"})
LINE_PRESERVING_WRAP_TYPES = frozenset({"caption", "epigraph", "verse", "index_entry", "toc_entry"})
HEADING_TYPES = frozenset({"heading"})
_LETTERS = r"[^\W\d_]+"
_INLINE_TAG_NAME = r"(?:i|em|b|strong|sc|unclear)"
_TOKEN_RE = re.compile(rf"{_LETTERS}(?:[-‐]{_LETTERS})*")
_TAGGED_HYPHEN_WRAP_RE = re.compile(
    rf"({_LETTERS})(</{_INLINE_TAG_NAME}>)?([-‐­])[ \t]*\n[ \t]*(<{_INLINE_TAG_NAME}>)?({_LETTERS})",
    re.IGNORECASE,
)
_HYPHEN_WRAP_RE = re.compile(rf"({_LETTERS})([-‐­])[ \t]*\n[ \t]*({_LETTERS})")
# Readers often close a style after the line-end hyphen (`<i>Nandi-</i>\n<i>durga</i>`); moving the
# hyphen outside the tag lets the wrap rules above judge it instead of leaving `Nandi-</i> <i>durga`.
_HYPHEN_INSIDE_CLOSE_TAG_RE = re.compile(
    rf"({_LETTERS})([-‐­])(</{_INLINE_TAG_NAME}>)(?=[ \t]*[\n \t])",
    re.IGNORECASE,
)


def _hyphen_outside_close_tag(tagged: str) -> str:
    return _HYPHEN_INSIDE_CLOSE_TAG_RE.sub(r"\1\3\2", tagged)


_INLINE_HYPHEN_RE = re.compile(
    rf"({_LETTERS})(</{_INLINE_TAG_NAME}>)?([-‐­])(<{_INLINE_TAG_NAME}>)?({_LETTERS})",
    re.IGNORECASE,
)
_SPACED_HYPHEN_WRAP_RE = re.compile(
    r"\b([A-Za-z\u00C0-\u024F\u1E00-\u1EFF]{2,})(</(?:i|em|b|strong|sc|unclear)>)?([-‐])[ \t]+(<(?:i|em|b|strong|sc|unclear)>)?([a-z\u00E0-\u024F\u1E01-\u1EFF][A-Za-z\u00C0-\u024F\u1E00-\u1EFF]+)\b"
)
_LINE_END_RE = re.compile(rf"({_LETTERS})[-‐­][\W_]*$")
_LINE_START_RE = re.compile(rf"^[\W_]*({_LETTERS})")
_ADJACENT_LEFT_HYPHEN_RE = re.compile(
    rf"{_LETTERS}[-‐](?:</?{_INLINE_TAG_NAME}>)*$",
    re.IGNORECASE,
)
_ADJACENT_RIGHT_HYPHEN_RE = re.compile(
    rf"^(?:</?{_INLINE_TAG_NAME}>)*[-‐]{_LETTERS}",
    re.IGNORECASE,
)


def _has_adjacent_compound_hyphen(text: str, match_start: int, match_end: int) -> bool:
    """Return True when a wrap sits inside a multi-hyphenated compound (`farmers-\\nin-chief`, `commander-in-\\nchief`)."""
    return bool(
        _ADJACENT_LEFT_HYPHEN_RE.search(text[:match_start]) or _ADJACENT_RIGHT_HYPHEN_RE.match(text[match_end:])
    )


def _joined_form_attested(left: str, right: str, joined: Counter[str], hyphenated: Counter[str]) -> bool:
    """The book prints the joined word (`measurement` in `land-measurement`) and never the hyphenated pair.

    The multi-hyphen rule keeps `bar-ámad-\nnavisán` whole, but it also kept `land-measure-\nment` until the
    book's own spelling was consulted first.
    """
    l_cf, r_cf = left.casefold(), right.casefold()
    joined_seen = joined[f"{l_cf}{r_cf}"] + sum(n for key, n in hyphenated.items() if key.endswith(f"-{l_cf}{r_cf}"))
    return joined_seen > 0 and hyphenated[f"{l_cf}-{r_cf}"] == 0


def _same_style_boundary(close_tag: str | None, open_tag: str | None) -> bool:
    if not close_tag or not open_tag:
        return False
    c_name = close_tag[2:-1].strip().lower()
    o_name = open_tag[1:-1].strip().lower()
    norm = {"em": "i", "strong": "b"}
    return norm.get(c_name, c_name) == norm.get(o_name, o_name)


def merge_hyphenated_tagged_pair(left_tagged: str, right_tagged: str) -> tuple[str, bool]:
    """Drop trailing soft hyphen from `left_tagged` even when wrapped in closing/opening inline tags."""
    lt = left_tagged.rstrip()
    rt = right_tagged.lstrip()
    m_left = re.search(rf"({_LETTERS})([-‐­])((?:</{_INLINE_TAG_NAME}>)*)$", lt, re.IGNORECASE)
    if not m_left:
        return lt, False
    trailing_closes = m_left.group(3) or ""
    prefix_left = lt[: m_left.start(2)]
    m_right = re.match(rf"^((?:<{_INLINE_TAG_NAME}>)*)({_LETTERS})(.*)$", rt, re.IGNORECASE | re.DOTALL)
    if not m_right:
        return prefix_left + trailing_closes + rt, True
    leading_opens = m_right.group(1) or ""
    word_tail = m_right.group(2)
    rest_right = m_right.group(3)
    if _same_style_boundary(trailing_closes, leading_opens):
        return f"{prefix_left}{word_tail}{rest_right}", True
    return f"{prefix_left}{trailing_closes}{leading_opens}{word_tail}{rest_right}", True


def _format_wrap_verdict(left: str, close_t: str, open_t: str, right: str, verdict: str) -> str:
    if verdict == "join":
        if _same_style_boundary(close_t, open_t):
            return f"{left}{right}"
        return f"{left}{close_t}{open_t}{right}"
    return f"{left}{close_t}-{open_t}{right}"


def _resolve_explicit_newline_wraps(
    tagged: str,
    *,
    block_id: Any,
    page_num: int,
    joined_counts: Counter[str],
    hyphen_counts: Counter[str],
    decisions: list[dict[str, Any]],
) -> str:
    def _replace(match: re.Match[str]) -> str:
        left, close_t, open_t, right = (
            match.group(1),
            match.group(2) or "",
            match.group(4) or "",
            match.group(5),
        )
        if _has_adjacent_compound_hyphen(tagged, match.start(), match.end()) and not _joined_form_attested(
            left, right, joined_counts, hyphen_counts
        ):
            verdict, basis = "keep", "multi_hyphen_compound_retain"
        else:
            verdict, basis = _judge_pair(left, right, joined_counts, hyphen_counts)
        decisions.append(
            {
                "block_id": block_id,
                "page_number": page_num,
                "left": left,
                "right": right,
                "verdict": verdict,
                "basis": basis,
            }
        )
        return _format_wrap_verdict(left, close_t, open_t, right, verdict)

    return _TAGGED_HYPHEN_WRAP_RE.sub(_replace, tagged)


def _resolve_witnessed_inline_wraps(
    tagged: str,
    *,
    btype: Any,
    block_id: Any,
    page_num: int,
    blk_inline_budget: Counter[tuple[str, str]] | None,
    page_inline_budget: Counter[tuple[str, str]] | None,
    has_global_witness_context: bool,
    joined_counts: Counter[str],
    hyphen_counts: Counter[str],
    decisions: list[dict[str, Any]],
) -> str:
    """Resolve inline hyphens attested at physical line ends, strongly attested heading splits,
    or overwhelming bound-suffix splits in legacy-imported runs lacking witness files.
    """

    def _replace(match: re.Match[str]) -> str:
        left, close_t, open_t, right = (
            match.group(1),
            match.group(2) or "",
            match.group(4) or "",
            match.group(5),
        )
        l_cf, r_cf = left.casefold(), right.casefold()
        in_blk_witness = bool(blk_inline_budget and blk_inline_budget[(l_cf, r_cf)] > 0)
        in_page_witness = not in_blk_witness and bool(page_inline_budget and page_inline_budget[(l_cf, r_cf)] > 0)
        in_witness = in_blk_witness or in_page_witness
        joined_key = f"{l_cf}{r_cf}"
        hyphen_key = f"{l_cf}-{r_cf}"
        strong_heading_repair = btype in HEADING_TYPES and joined_counts[joined_key] >= max(
            3, hyphen_counts[hyphen_key] * 5
        )
        legacy_bound_repair = (
            not has_global_witness_context
            and not in_witness
            and left.isalpha()
            and right.isalpha()
            and right.islower()
            and l_cf not in _PRODUCTIVE_COMPOUND_PREFIXES
            and r_cf not in _COMPOUND_NOUN_HEADS
            and r_cf not in _ARABIC_PERSIAN_CLITICS
            and r_cf in _LEGACY_INLINE_BOUND_TAILS
            and joined_counts[joined_key] >= max(6, hyphen_counts[hyphen_key] * 8)
        )
        if not in_witness and not strong_heading_repair and not legacy_bound_repair:
            return match.group(0)
        if in_blk_witness and blk_inline_budget is not None:
            blk_inline_budget[(l_cf, r_cf)] -= 1
        elif in_page_witness and page_inline_budget is not None:
            page_inline_budget[(l_cf, r_cf)] -= 1

        if _has_adjacent_compound_hyphen(tagged, match.start(), match.end()):
            verdict, basis = "keep", "multi_hyphen_compound_retain"
        elif strong_heading_repair and not in_witness:
            verdict, basis = "join", "heading_corpus_repair"
        elif legacy_bound_repair and not in_witness:
            verdict, basis = "join", "legacy_bound_corpus_repair"
        else:
            verdict, basis = _judge_pair(left, right, joined_counts, hyphen_counts)
        decisions.append(
            {
                "block_id": block_id,
                "page_number": page_num,
                "left": left,
                "right": right,
                "verdict": verdict,
                "basis": f"witness_line_end+{basis}" if in_witness else basis,
            }
        )
        return _format_wrap_verdict(left, close_t, open_t, right, verdict)

    return _INLINE_HYPHEN_RE.sub(_replace, tagged)


def _resolve_spaced_hyphen_wraps(
    tagged: str,
    *,
    block_id: Any,
    page_num: int,
    joined_counts: Counter[str],
    hyphen_counts: Counter[str],
    decisions: list[dict[str, Any]],
) -> str:
    def _replace(match: re.Match[str]) -> str:
        left, close_t, open_t, right = (
            match.group(1),
            match.group(2) or "",
            match.group(4) or "",
            match.group(5),
        )
        l_cf, r_cf = left.casefold(), right.casefold()
        if (
            not left.isalpha()
            or not right.isalpha()
            or not right[0].islower()
            or r_cf in _SUSPENDED_HYPHEN_RIGHT_STOPS
            or l_cf in _PRODUCTIVE_COMPOUND_PREFIXES
            or _ADJACENT_RIGHT_HYPHEN_RE.match(tagged[match.end() :])
        ):
            return match.group(0)
        has_left_hyp = bool(_ADJACENT_LEFT_HYPHEN_RE.search(tagged[: match.start()]))
        j_cnt = joined_counts[f"{l_cf}{r_cf}"] + sum(
            n for key, n in hyphen_counts.items() if key.endswith(f"-{l_cf}{r_cf}")
        )
        h_cnt = hyphen_counts[f"{l_cf}-{r_cf}"]
        retained_compound = _is_retained_compound_pair(left, right)[0]
        if retained_compound and not (j_cnt >= max(5, h_cnt * 10) and h_cnt == 0):
            return match.group(0)
        if j_cnt >= 1 and j_cnt > h_cnt and (len(left) >= 3 or j_cnt >= 2):
            decisions.append(
                {
                    "block_id": block_id,
                    "page_number": page_num,
                    "left": left,
                    "right": right,
                    "verdict": "join",
                    "basis": "spaced_hyphen_corpus_join",
                }
            )
            return _format_wrap_verdict(left, close_t, open_t, right, "join")
        if not has_left_hyp and not retained_compound and h_cnt >= 1 and h_cnt > j_cnt:
            decisions.append(
                {
                    "block_id": block_id,
                    "page_number": page_num,
                    "left": left,
                    "right": right,
                    "verdict": "keep",
                    "basis": "spaced_hyphen_compound_close",
                }
            )
            return f"{left}{close_t}-{open_t}{right}"
        return match.group(0)

    return _SPACED_HYPHEN_WRAP_RE.sub(_replace, tagged)


def _reevaluate_prior_joined_sites(
    tagged: str,
    *,
    block_id: Any,
    page_num: int,
    blk_prior: list[dict[str, Any]],
    joined_counts: Counter[str],
    hyphen_counts: Counter[str],
    decisions: list[dict[str, Any]],
) -> str:
    cur = tagged
    for site in blk_prior:
        if site.get("verdict") != "join":
            continue
        s_left = str(site.get("left") or "").strip()
        s_right = str(site.get("right") or "").strip()
        if not (s_left and s_right and s_left.isalpha() and s_right.isalpha()):
            continue
        v_site, b_site = _judge_pair(s_left, s_right, joined_counts, hyphen_counts)
        if v_site == "keep":
            pat_joined = re.compile(rf"(?<!\w){re.escape(s_left)}{re.escape(s_right)}(?!\w)")
            if pat_joined.search(cur):
                cur = pat_joined.sub(f"{s_left}-{s_right}", cur, count=1)
                decisions.append(
                    {
                        "block_id": block_id,
                        "page_number": page_num,
                        "left": s_left,
                        "right": s_right,
                        "verdict": "keep",
                        "basis": f"prior_reeval+{b_site}",
                    }
                )
    return cur


def _resolve_single_block_wraps(
    block: dict[str, Any],
    *,
    joined_counts: Counter[str],
    hyphen_counts: Counter[str],
    block_inline_by_key: dict[tuple[int, str], Counter[tuple[str, str]]],
    remaining_inline_by_page: dict[int, Counter[tuple[str, str]]],
    has_global_witness_context: bool,
    prior_sites_by_block: dict[tuple[int, str], list[dict[str, Any]]],
    locked_bids: frozenset[str],
    decisions: list[dict[str, Any]],
) -> dict[str, Any]:
    btype = block.get("type")
    if btype not in PROSE_TYPES and btype not in LINE_PRESERVING_WRAP_TYPES and btype not in HEADING_TYPES:
        return block

    page_num = int(block.get("page_number") or 0)
    blk_id = block["block_id"]
    blk_id_str = str(blk_id or "")
    blk_inline_budget = block_inline_by_key.get((page_num, blk_id_str))
    page_inline_budget = remaining_inline_by_page.get(page_num)
    tagged = _hyphen_outside_close_tag(str(block.get("tagged_text") or ""))

    new_tagged = _resolve_explicit_newline_wraps(
        tagged,
        block_id=blk_id,
        page_num=page_num,
        joined_counts=joined_counts,
        hyphen_counts=hyphen_counts,
        decisions=decisions,
    )

    if blk_inline_budget or page_inline_budget or btype in HEADING_TYPES or not has_global_witness_context:
        new_tagged = _resolve_witnessed_inline_wraps(
            new_tagged,
            btype=btype,
            block_id=blk_id,
            page_num=page_num,
            blk_inline_budget=blk_inline_budget,
            page_inline_budget=page_inline_budget,
            has_global_witness_context=has_global_witness_context,
            joined_counts=joined_counts,
            hyphen_counts=hyphen_counts,
            decisions=decisions,
        )

    if _SPACED_HYPHEN_WRAP_RE.search(new_tagged):
        new_tagged = _resolve_spaced_hyphen_wraps(
            new_tagged,
            block_id=blk_id,
            page_num=page_num,
            joined_counts=joined_counts,
            hyphen_counts=hyphen_counts,
            decisions=decisions,
        )

    if prior_sites_by_block and blk_id_str not in locked_bids:
        blk_prior = [
            *prior_sites_by_block.get((page_num, blk_id_str), []),
            *(prior_sites_by_block.get((page_num, ""), []) if blk_id_str else []),
        ]
        if blk_prior:
            new_tagged = _reevaluate_prior_joined_sites(
                new_tagged,
                block_id=blk_id,
                page_num=page_num,
                blk_prior=blk_prior,
                joined_counts=joined_counts,
                hyphen_counts=hyphen_counts,
                decisions=decisions,
            )

    # Collapse mid-prose newlines to spaces, except where a correction keeps printed lines (verse in a note, D73)
    if (btype in PROSE_TYPES or btype in HEADING_TYPES) and not block.get("keeps_lines"):
        new_tagged = re.sub(r"[ \t]*\n[ \t]*", " ", new_tagged)

    if new_tagged == tagged:
        return block
    canonical_tagged, plain_text, spans = parse_tagged_text(new_tagged)
    return {
        **block,
        "tagged_text": canonical_tagged,
        "plain_text": plain_text,
        "style_spans": [s.to_dict() for s in spans],
    }


def resolve_book_line_wraps(
    blocks: list[dict[str, Any]],
    *,
    ocr_witness_counts: dict[int, Counter[tuple[str, str]]] | None = None,
    prior_wrap_sites: list[dict[str, Any]] | None = None,
    locked_text_block_ids: set[str] | frozenset[str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Resolve line-end hyphens across `blocks` using intra-book corpus usage and OCR/IR wrap witnesses."""
    eff_ocr = ocr_witness_counts or {}
    ocr_witness_counts = eff_ocr
    witness_counts: dict[int, Counter[tuple[str, str]]] = {p: Counter(c) for p, c in eff_ocr.items()}
    prior_sites_by_block: dict[tuple[int, str], list[dict[str, Any]]] = {}
    prior_joined_suppress: dict[tuple[int, str], Counter[str]] = {}
    block_inline_by_key: dict[tuple[int, str], Counter[tuple[str, str]]] = {}
    consumed_prior_by_page: dict[int, Counter[tuple[str, str]]] = {}
    unowned_prior_by_page: dict[int, Counter[tuple[str, str]]] = {}
    locked_bids = frozenset(locked_text_block_ids or ())
    if prior_wrap_sites:
        prior_by_page: dict[int, Counter[tuple[str, str]]] = {}
        for site in prior_wrap_sites:
            p_num = int(site.get("page_number") or 0)
            b_id = str(site.get("block_id") or "")
            s_left_raw = str(site.get("left") or "").strip()
            s_right_raw = str(site.get("right") or "").strip()
            s_left = s_left_raw.casefold()
            s_right = s_right_raw.casefold()
            if p_num > 0 and s_left and s_right:
                pair_k = (s_left, s_right)
                prior_by_page.setdefault(p_num, Counter())[pair_k] += 1
                prior_sites_by_block.setdefault((p_num, b_id), []).append(site)
                if b_id:
                    consumed_prior_by_page.setdefault(p_num, Counter())[pair_k] += 1
                    if site.get("verdict") != "join":
                        block_inline_by_key.setdefault((p_num, b_id), Counter())[pair_k] += 1
                else:
                    unowned_prior_by_page.setdefault(p_num, Counter())[pair_k] += 1
                if site.get("verdict") == "join":
                    prior_joined_suppress.setdefault((p_num, b_id), Counter())[f"{s_left}{s_right}"] += 1
        for p_num, p_cnt in prior_by_page.items():
            dest = witness_counts.setdefault(p_num, Counter())
            for pair_k, cnt_v in p_cnt.items():
                if cnt_v > dest[pair_k]:
                    dest[pair_k] = cnt_v

    has_global_witness_context = bool(witness_counts)
    joined_counts, hyphen_counts = _count_corpus_usage(
        blocks,
        witness_counts=witness_counts,
        prior_joined_suppress=prior_joined_suppress or None,
    )

    # Pre-count explicit `-\n` wraps per page so VLM-collapsed inline wrap matching never strips
    # a genuine mid-line hyphenated compound (`pirate-king` in fn 1) on the same page.
    explicit_wraps_by_page: dict[int, Counter[tuple[str, str]]] = {}
    for blk in blocks:
        btype = blk.get("type")
        if btype not in PROSE_TYPES and btype not in LINE_PRESERVING_WRAP_TYPES and btype not in HEADING_TYPES:
            continue
        p_num = int(blk.get("page_number") or 0)
        t_str = _hyphen_outside_close_tag(str(blk.get("tagged_text") or ""))
        for m_w in _TAGGED_HYPHEN_WRAP_RE.finditer(t_str):
            explicit_wraps_by_page.setdefault(p_num, Counter())[(m_w.group(1).casefold(), m_w.group(5).casefold())] += 1

    remaining_inline_by_page: dict[int, Counter[tuple[str, str]]] = {}
    for p_num in set(ocr_witness_counts) | set(unowned_prior_by_page):
        ocr_cnt = ocr_witness_counts.get(p_num, Counter())
        unowned_cnt = unowned_prior_by_page.get(p_num, Counter())
        exp_cnt = explicit_wraps_by_page.get(p_num, Counter())
        prior_owned_cnt = consumed_prior_by_page.get(p_num, Counter())
        rem: Counter[tuple[str, str]] = Counter()
        for pair_k in set(ocr_cnt) | set(unowned_cnt):
            # Subtract both explicit `-\n` wraps and block-owned prior wrap sites so a line-end
            # wrap owned by one block (e.g. a margin note) never leaks onto another block on the
            # same page and strips a printed mid-line hyphen.
            avail_ocr = max(0, ocr_cnt[pair_k] - prior_owned_cnt[pair_k])
            budget = max(avail_ocr, unowned_cnt[pair_k]) - exp_cnt[pair_k]
            if budget > 0:
                rem[pair_k] = budget
        if rem:
            remaining_inline_by_page[p_num] = rem

    updated_blocks: list[dict[str, Any]] = []
    decisions: list[dict[str, Any]] = []

    for block in blocks:
        updated_blocks.append(
            _resolve_single_block_wraps(
                block,
                joined_counts=joined_counts,
                hyphen_counts=hyphen_counts,
                block_inline_by_key=block_inline_by_key,
                remaining_inline_by_page=remaining_inline_by_page,
                has_global_witness_context=has_global_witness_context,
                prior_sites_by_block=prior_sites_by_block,
                locked_bids=locked_bids,
                decisions=decisions,
            )
        )

    verdict_summary = Counter(d["verdict"] for d in decisions)
    report = {
        "version": "line-wraps-v2",
        "site_count": len(decisions),
        "verdicts": dict(sorted(verdict_summary.items())),
        "sites": decisions,
    }
    return updated_blocks, report


def _morphological_family_rights(r_cf: str) -> list[str]:
    """Generate regular inflectional/derivational siblings of `r_cf` (`workman <-> workmen`, `territorial <-> territoriality`)."""
    if len(r_cf) < 3 or not r_cf.isalpha():
        return []
    cands: list[str] = []
    if r_cf.endswith("man") and len(r_cf) >= 4:
        cands.append(r_cf[:-3] + "men")
    elif r_cf.endswith("men") and len(r_cf) >= 4:
        cands.append(r_cf[:-3] + "man")
    if r_cf.endswith("ies") and len(r_cf) >= 5:
        cands.append(r_cf[:-3] + "y")
    elif r_cf.endswith("y") and len(r_cf) >= 4 and r_cf[-2] not in "aeiou":
        cands.append(r_cf[:-1] + "ies")
    if r_cf.endswith("es") and len(r_cf) >= 5:
        cands.append(r_cf[:-2])
        cands.append(r_cf[:-1])
    elif r_cf.endswith("s") and not r_cf.endswith("ss") and len(r_cf) >= 4:
        cands.append(r_cf[:-1])
    else:
        cands.append(r_cf + "s")
        if r_cf.endswith(("sh", "ch", "x", "z")):
            cands.append(r_cf + "es")
    if len(r_cf) >= 4:
        for suf in ("ity", "ly", "ness"):
            cands.append(r_cf + suf)
            if r_cf.endswith(suf) and len(r_cf) - len(suf) >= 4:
                cands.append(r_cf[: -len(suf)])
    return list(dict.fromkeys(c for c in cands if c and c != r_cf))


def _is_retained_compound_pair(left: str, right: str) -> tuple[bool, str]:
    l_cf = left.casefold()
    r_cf = right.casefold()
    # Standard English tens-place cardinal compounds (`twenty-nine`, `fifty-two`)
    if l_cf in _CARDINAL_TENS and r_cf in _CARDINAL_ONES:
        return True, "cardinal_compound_retain"
    # Attributive directional compounds (`right-hand`, `left-handed`, `left-wing`)
    if l_cf in {"right", "left"} and r_cf in {"hand", "handed", "wing"}:
        return True, "directional_compound_retain"
    # Archaic `to-` temporal compounds (`to-day`, `to-morrow`, `to-night`)
    if l_cf == "to" and r_cf in {"day", "days", "morrow", "morrows", "night", "nights"}:
        return True, "archaic_to_compound_retain"
    # Double-vowel / diaeresis-avoiding prefixations (`co-operate`, `re-elect`, `pre-eminent`)
    if (
        l_cf
        in {
            "re",
            "pre",
            "co",
            "de",
            "semi",
            "anti",
            "pro",
            "ultra",
            "intra",
            "micro",
            "macro",
            "multi",
            "over",
            "under",
            "sub",
            "inter",
            "counter",
        }
        and r_cf
        and r_cf[0] == l_cf[-1]
    ):
        return True, "double_vowel_prefix_retain"
    # Productive compound prefixes (`Self-governed`, `Non-interference`, `Indo-Chinese`, `One-half`),
    # except teens/ordinals (`Four-teenth -> Fourteenth`, `Twen-tieth -> Twentieth`)
    if l_cf in _PRODUCTIVE_COMPOUND_PREFIXES and r_cf not in {"teenth", "tieth"}:
        return True, "prefix_compound_retain"
    # Arabic/Persian/transliterated short clitics (`Mirat-i`, `Dastur-ul`, `Al-Idrīsī`, `Yueh-chi`)
    if (
        (
            left[:1].isupper()
            and len(left) >= 4
            and r_cf in {"i", "ul", "al", "el", "ud", "ad", "us", "as", "ur", "ar", "un", "uz", "az"}
        )
        or (l_cf in {"al", "el", "ul", "ud", "abdul", "abd", "mir", "shah", "shāh"} and right[:1].isupper())
        or (l_cf in {"yueh", "hsuan", "fa", "ta"} and r_cf in {"chi", "tsang", "hsien", "hsia"})
    ):
        return True, "clitic_compound_retain"
    # Fiscal/institutional noun compounds (`shop-tax`, `maintenance-allowances`, `salt-duty`) retain their hyphen
    if len(left) >= 4 and left.isalpha() and l_cf != "over" and r_cf in _FISCAL_COMPOUND_HEADS:
        return True, "fiscal_compound_retain"
    # Productive English and Indic/Persian compound heads (`Sail-cloth`, `pepper-yielding`, `Nandi-durga`)
    if (
        (len(left) >= 3 or l_cf == "up")
        and left.isalpha()
        and l_cf not in _NON_COMPOUND_HEAD_PREFIXES
        and r_cf in _COMPOUND_NOUN_HEADS
        and f"{l_cf}{r_cf}" not in _CLOSED_SINGLE_WORD_COMPOUNDS
    ):
        return True, "compound_head_retain"
    return False, ""


def _judge_pair(
    left: str,
    right: str,
    joined_counts: Counter[str],
    hyphen_counts: Counter[str],
) -> tuple[str, str]:
    l_cf = left.casefold()
    r_cf = right.casefold()
    joined_key = f"{l_cf}{r_cf}"
    hyphen_key = f"{l_cf}-{r_cf}"
    j_uses = joined_counts[joined_key]
    h_uses = hyphen_counts[hyphen_key]
    if j_uses > 0 and h_uses == 0:
        return "join", "corpus_joined"
    if h_uses > 0 and j_uses == 0:
        return "keep", "corpus_hyphenated"
    if j_uses > h_uses * 2:
        return "join", "corpus_majority"
    if h_uses > 0:
        return "keep", "corpus_hyphen_retained"

    fam_rights = _morphological_family_rights(r_cf)
    if fam_rights:
        fam_j = sum(joined_counts[f"{l_cf}{fr}"] for fr in fam_rights)
        fam_h = sum(hyphen_counts[f"{l_cf}-{fr}"] for fr in fam_rights)
        if fam_h > 0 and fam_j == 0:
            return "keep", "corpus_family_hyphenated"
        if fam_j > 0 and fam_h == 0:
            return "join", "corpus_family_joined"

    if (
        len(left) >= 3
        and len(right) >= 3
        and left.isalpha()
        and right.isalpha()
        and r_cf not in _BOUND_SOFT_WRAP_TAILS
        and l_cf not in _NON_COMPOUND_HEAD_PREFIXES
        and f"{l_cf}{r_cf}" not in _CLOSED_SINGLE_WORD_COMPOUNDS
        and joined_counts[joined_key] == 0
    ):
        left_attested = (
            len(joined_counts) < 40
            or joined_counts[l_cf] > 0
            or any(k.startswith(f"{l_cf}-") for k, v in hyphen_counts.items() if v > 0)
        )
        if left_attested and sum(1 for k, v in hyphen_counts.items() if v > 0 and k.endswith(f"-{r_cf}")) >= 2:
            return "keep", "corpus_compound_head_family"

    keep_compound, reason = _is_retained_compound_pair(left, right)
    if keep_compound:
        return "keep", reason

    # Unattested lowercase continuation syllables (`Hast-ings`, `Eudae-mon`, `Indrā-yudhā`, `Accommo-dations`)
    # and ALL-CAPS bound-tail wraps (`ADMINIS-TRATION`)
    if left.isalpha() and right.isalpha() and len(left) >= 2 and len(right) >= 2:
        if right.islower():
            return "join", "morphological_soft_wrap"
        if left.isupper() and right.isupper() and right.casefold() in _BOUND_SOFT_WRAP_TAILS:
            return "join", "allcaps_bound_soft_wrap"
    return "keep", "conservative_retain"


def count_corpus_usage(blocks: list[dict[str, Any]]) -> tuple[Counter[str], Counter[str]]:
    return _count_corpus_usage(blocks)


def normalize_multiline_cell_tagged(
    tagged: str,
    joined_counts: Counter[str],
    hyphen_counts: Counter[str],
) -> str:
    """Resolve soft end-of-line hyphens inside multi-line table cells and collapse cell newlines."""
    if "\n" not in tagged:
        return tagged
    tagged = _hyphen_outside_close_tag(tagged)

    def _replace_wrap(match: re.Match[str]) -> str:
        left, close_t, _, open_t, right = (
            match.group(1),
            match.group(2) or "",
            match.group(3),
            match.group(4) or "",
            match.group(5),
        )
        if _has_adjacent_compound_hyphen(tagged, match.start(), match.end()) and not _joined_form_attested(
            left, right, joined_counts, hyphen_counts
        ):
            verdict = "keep"
        else:
            verdict, _ = _judge_pair(left, right, joined_counts, hyphen_counts)
        if verdict == "join":
            if _same_style_boundary(close_t, open_t):
                return f"{left}{right}"
            return f"{left}{close_t}{open_t}{right}"
        return f"{left}{close_t}-{open_t}{right}"

    resolved = _TAGGED_HYPHEN_WRAP_RE.sub(_replace_wrap, tagged)
    return re.sub(r"[ \t]*\n+[ \t]*", " ", resolved).strip()


def _count_corpus_usage(
    blocks: list[dict[str, Any]],
    *,
    witness_counts: dict[int, Counter[tuple[str, str]]] | None = None,
    prior_joined_suppress: dict[tuple[int, str], Counter[str]] | None = None,
) -> tuple[Counter[str], Counter[str]]:
    joined: Counter[str] = Counter()
    hyphenated: Counter[str] = Counter()

    # Count explicit `-\n` wraps per page first so a witness line break already accounted for by
    # `_HYPHEN_WRAP_RE` does not also suppress a genuine mid-line compound on the same page.
    explicit_by_page: dict[int, Counter[tuple[str, str]]] = {}
    if witness_counts:
        for blk in blocks:
            p_num = int(blk.get("page_number") or 0)
            plain_b = str(blk.get("plain_text") or "")
            for m_w in _HYPHEN_WRAP_RE.finditer(plain_b):
                explicit_by_page.setdefault(p_num, Counter())[(m_w.group(1).casefold(), m_w.group(3).casefold())] += 1

    remaining_suppress_by_page: dict[int, Counter[tuple[str, str]]] = {}
    for p_num, w_cnt in (witness_counts or {}).items():
        exp_cnt = explicit_by_page.get(p_num, Counter())
        rem = Counter()
        for pair_k, cnt_v in w_cnt.items():
            diff = cnt_v - exp_cnt[pair_k]
            if diff > 0:
                rem[pair_k] = diff
        if rem:
            remaining_suppress_by_page[p_num] = rem

    for block in blocks:
        plain = str(block.get("plain_text") or "")
        b_pnum = int(block.get("page_number") or 0)
        b_id = str(block.get("block_id") or "")
        p_suppress = remaining_suppress_by_page.get(b_pnum)
        j_sup_blk = prior_joined_suppress.get((b_pnum, b_id)) if prior_joined_suppress else None
        j_sup_page = prior_joined_suppress.get((b_pnum, "")) if (prior_joined_suppress and b_id) else None
        # Exclude explicit line-wrap sites when building baseline attestation counts
        cleaned = _HYPHEN_WRAP_RE.sub(" ", plain)
        for token in _TOKEN_RE.findall(cleaned):
            key = token.casefold().replace("‐", "-")
            if "-" in key:
                parts = key.split("-", 1)
                pair_t = (parts[0], parts[1])
                # Exclude an inline VLM-collapsed physical wrap site from self-attesting as mid-line
                if p_suppress and p_suppress[pair_t] > 0:
                    p_suppress[pair_t] -= 1
                    continue
                hyphenated[key] += 1
            else:
                if j_sup_blk and j_sup_blk[key] > 0:
                    j_sup_blk[key] -= 1
                    continue
                if j_sup_page and j_sup_page[key] > 0:
                    j_sup_page[key] -= 1
                    continue
                joined[key] += 1
    return joined, hyphenated


def parse_witness_page_pairs(page_text: str) -> Counter[tuple[str, str]]:
    """Extract physical line-end hyphen wrap candidate pairs `(left_cf, right_cf)` from one witness page."""
    pairs: Counter[tuple[str, str]] = Counter()
    lines = [ln.strip() for ln in page_text.splitlines() if re.search(_LETTERS, ln)]
    for ln_a, ln_b in itertools.pairwise(lines):
        end_m = _LINE_END_RE.search(ln_a)
        start_m = _LINE_START_RE.match(ln_b)
        if end_m and start_m:
            pairs[(end_m.group(1).casefold(), start_m.group(1).casefold())] += 1
    return pairs

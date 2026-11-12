"""Corpus-attested and OCR-witness end-of-line hyphenation resolver for BlockIR.

Transplanted and simplified from `akshara_rebuild/src/akshara/extraction/line_wraps.py`:
operates directly on `tagged_text`, regenerating `plain_text` and `style_spans` via
`parse_tagged_text` with zero fragile character-offset shifting heuristics.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

from akshara.core.tags import parse_tagged_text

PROSE_TYPES = frozenset({"body", "blockquote", "footnote", "margin_note"})
HEADING_TYPES = frozenset({"heading"})
_CARDINAL_TENS = frozenset(
    {"twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"}
)
_CARDINAL_ONES = frozenset(
    {"one", "two", "three", "four", "five", "six", "seven", "eight", "nine"}
)
_FISCAL_COMPOUND_HEADS = frozenset(
    {"tax", "taxes", "allowance", "allowances", "duty", "duties"}
)
_BOUND_SOFT_WRAP_TAILS = frozenset(
    {
        "ment",
        "ments",
        "dom",
        "doms",
        "tion",
        "tions",
        "sion",
        "sions",
        "vince",
        "vinces",
        "trict",
        "tricts",
        "tries",
        "galese",
        "ritius",
        "tralia",
        "pines",
        "ministration",
        "sus",
        "cal",
        "ical",
        "ically",
        "al",
        "an",
        "ans",
        "ian",
        "ians",
        "ean",
        "eans",
        "ist",
        "ists",
        "ism",
        "isms",
        "ic",
        "ics",
        "ish",
        "ern",
        "ary",
        "ory",
        "ive",
        "ous",
        "ly",
        "ness",
        "ing",
        "ings",
        "ed",
        "ers",
        "est",
        "able",
        "ible",
    }
)
_LETTERS = r"[^\W\d_]+"
_INLINE_TAG_NAME = r"(?:i|em|b|strong|sc|unclear)"
_TOKEN_RE = re.compile(rf"{_LETTERS}(?:[-‐]{_LETTERS})*")
_TAGGED_HYPHEN_WRAP_RE = re.compile(
    rf"({_LETTERS})(</{_INLINE_TAG_NAME}>)?([-‐­])[ \t]*\n[ \t]*(<{_INLINE_TAG_NAME}>)?({_LETTERS})",
    re.IGNORECASE,
)
_HYPHEN_WRAP_RE = re.compile(rf"({_LETTERS})([-‐­])[ \t]*\n[ \t]*({_LETTERS})")
_INLINE_HYPHEN_RE = re.compile(
    rf"({_LETTERS})(</{_INLINE_TAG_NAME}>)?([-‐­])(<{_INLINE_TAG_NAME}>)?({_LETTERS})",
    re.IGNORECASE,
)
_LINE_END_RE = re.compile(rf"({_LETTERS})[-‐­][\W_]*$")
_LINE_START_RE = re.compile(rf"^[\W_]*({_LETTERS})")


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


def resolve_book_line_wraps(
    blocks: list[dict[str, Any]],
    *,
    witness_dir: str | Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Resolve line-end hyphens across `blocks` using intra-book corpus usage and OCR witnesses."""
    witness_pairs = _load_witness_pairs(Path(witness_dir)) if witness_dir else {}
    joined_counts, hyphen_counts = _count_corpus_usage(blocks)

    updated_blocks: list[dict[str, Any]] = []
    decisions: list[dict[str, Any]] = []

    for block in blocks:
        btype = block.get("type")
        if btype not in PROSE_TYPES and btype not in HEADING_TYPES:
            updated_blocks.append(block)
            continue

        page_num = int(block.get("page_number") or 0)
        page_witness = witness_pairs.get(page_num, set())
        tagged = str(block.get("tagged_text") or "")

        def _replace_newline_wrap(match: re.Match[str]) -> str:
            left, close_t, _, open_t, right = (
                match.group(1),
                match.group(2) or "",
                match.group(3),
                match.group(4) or "",
                match.group(5),
            )
            verdict, basis = _judge_pair(left, right, joined_counts, hyphen_counts)
            decisions.append(
                {
                    "block_id": block["block_id"],
                    "page_number": page_num,
                    "left": left,
                    "right": right,
                    "verdict": verdict,
                    "basis": basis,
                }
            )
            if verdict == "join":
                if _same_style_boundary(close_t, open_t):
                    return f"{left}{right}"
                return f"{left}{close_t}{open_t}{right}"
            return f"{left}{close_t}-{open_t}{right}"

        new_tagged = _TAGGED_HYPHEN_WRAP_RE.sub(_replace_newline_wrap, tagged)

        # Check inline hyphens attested at physical line ends OR strongly attested single words in headings (e.g. MAD-RAS)
        if page_witness or btype in HEADING_TYPES:
            def _replace_witnessed_inline(match: re.Match[str]) -> str:
                left, close_t, _hyp, open_t, right = (
                    match.group(1),
                    match.group(2) or "",
                    match.group(3),
                    match.group(4) or "",
                    match.group(5),
                )
                in_witness = (left.casefold(), right.casefold()) in page_witness
                joined_key = (left + right).casefold()
                hyphen_key = f"{left}-{right}".casefold()
                strong_heading_repair = (
                    btype in HEADING_TYPES
                    and joined_counts[joined_key] >= max(3, hyphen_counts[hyphen_key] * 5)
                )
                if not in_witness and not strong_heading_repair:
                    return match.group(0)
                verdict, basis = (
                    ("join", "heading_corpus_repair")
                    if strong_heading_repair and not in_witness
                    else _judge_pair(left, right, joined_counts, hyphen_counts)
                )
                decisions.append(
                    {
                        "block_id": block["block_id"],
                        "page_number": page_num,
                        "left": left,
                        "right": right,
                        "verdict": verdict,
                        "basis": f"witness_line_end+{basis}" if in_witness else basis,
                    }
                )
                if verdict == "join":
                    if _same_style_boundary(close_t, open_t):
                        return f"{left}{right}"
                    return f"{left}{close_t}{open_t}{right}"
                return f"{left}{close_t}-{open_t}{right}"

            new_tagged = _INLINE_HYPHEN_RE.sub(_replace_witnessed_inline, new_tagged)

        # Collapse remaining mid-prose newlines to spaces; normalize heading newlines cleanly
        if btype in PROSE_TYPES or btype in HEADING_TYPES:
            new_tagged = re.sub(r"[ \t]*\n[ \t]*", " ", new_tagged)

        if new_tagged != tagged:
            canonical_tagged, plain_text, spans = parse_tagged_text(new_tagged)
            copied = dict(block)
            copied["tagged_text"] = canonical_tagged
            copied["plain_text"] = plain_text
            copied["style_spans"] = [s.to_dict() for s in spans]
            updated_blocks.append(copied)
        else:
            updated_blocks.append(block)

    verdict_summary = Counter(d["verdict"] for d in decisions)
    report = {
        "version": "line-wraps-v2",
        "site_count": len(decisions),
        "verdicts": dict(sorted(verdict_summary.items())),
        "sites": decisions,
    }
    return updated_blocks, report


def _judge_pair(
    left: str,
    right: str,
    joined_counts: Counter[str],
    hyphen_counts: Counter[str],
) -> tuple[str, str]:
    joined_key = (left + right).casefold()
    hyphen_key = f"{left}-{right}".casefold()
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
    # Standard English tens-place cardinal compounds (`twenty-nine`, `fifty-two`) retain their hyphen at line wraps
    if left.casefold() in _CARDINAL_TENS and right.casefold() in _CARDINAL_ONES:
        return "keep", "cardinal_compound_retain"
    # Fiscal/institutional noun compounds (`shop-tax`, `maintenance-allowances`, `salt-duty`) retain their hyphen
    if len(left) >= 4 and left.isalpha() and left.casefold() != "over" and right.casefold() in _FISCAL_COMPOUND_HEADS:
        return "keep", "fiscal_compound_retain"
    # Unattested lowercase continuation suffixes OR ALL-CAPS heading wraps
    if left.isalpha() and right.isalpha():
        if right.islower() and (not left[0].isupper() or right.casefold() in _BOUND_SOFT_WRAP_TAILS):
            return "join", "morphological_soft_wrap"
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

    def _replace_wrap(match: re.Match[str]) -> str:
        left, close_t, _, open_t, right = (
            match.group(1),
            match.group(2) or "",
            match.group(3),
            match.group(4) or "",
            match.group(5),
        )
        verdict, _ = _judge_pair(left, right, joined_counts, hyphen_counts)
        if verdict == "join":
            if _same_style_boundary(close_t, open_t):
                return f"{left}{right}"
            return f"{left}{close_t}{open_t}{right}"
        return f"{left}{close_t}-{open_t}{right}"

    resolved = _TAGGED_HYPHEN_WRAP_RE.sub(_replace_wrap, tagged)
    return re.sub(r"[ \t]*\n+[ \t]*", " ", resolved).strip()


def _count_corpus_usage(blocks: list[dict[str, Any]]) -> tuple[Counter[str], Counter[str]]:
    joined: Counter[str] = Counter()
    hyphenated: Counter[str] = Counter()
    for block in blocks:
        plain = str(block.get("plain_text") or "")
        # Exclude explicit line-wrap sites when building baseline attestation counts
        cleaned = _HYPHEN_WRAP_RE.sub(" ", plain)
        for token in _TOKEN_RE.findall(cleaned):
            key = token.casefold()
            if "-" in key or "‐" in key:
                hyphenated[key] += 1
            else:
                joined[key] += 1
    return joined, hyphenated


def _load_witness_pairs(witness_dir: Path) -> dict[int, set[tuple[str, str]]]:
    pairs: dict[int, set[tuple[str, str]]] = {}
    if not witness_dir.is_dir():
        return pairs
    for path in sorted(witness_dir.glob("page_*.txt")):
        m = re.search(r"(\d+)", path.stem)
        if not m:
            continue
        page_num = int(m.group(1))
        lines = [
            ln.strip()
            for ln in path.read_text(encoding="utf-8", errors="replace").splitlines()
            if re.search(_LETTERS, ln)
        ]
        for ln_a, ln_b in zip(lines, lines[1:]):
            end_m = _LINE_END_RE.search(ln_a)
            start_m = _LINE_START_RE.match(ln_b)
            if end_m and start_m:
                pairs.setdefault(page_num, set()).add((end_m.group(1).casefold(), start_m.group(1).casefold()))
    return pairs

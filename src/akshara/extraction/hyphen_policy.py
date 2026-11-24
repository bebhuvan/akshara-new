"""Shared boundary-hyphen policy for cross-page prose, margin seams, and footnotes (`D63`).

Separates:
- ``drop``: true soft-wrap hyphen across a column/page seam (`how-` + `ever` -> `however`)
- ``keep_joined``: retained hyphenated compound without a space (`non-` + `Dravidian` -> `non-Dravidian`,
  `Governor-in-` + `Council` -> `Governor-in-Council`, `to-` + `morrow` -> `to-morrow`)
- ``keep_spaced``: suspended hyphen before a coordinating conjunction (`Münz-` + `und` -> `Münz- und`)
- ``none``: ordinary word boundary (preserve separator between tokens)
"""

from __future__ import annotations

import re
from collections import Counter

from akshara.extraction.line_wraps import (
    _BOUND_SOFT_WRAP_TAILS,
    _SUSPENDED_HYPHEN_RIGHT_STOPS,
    _TAGGED_HYPHEN_WRAP_RE,
    _has_adjacent_compound_hyphen,
    _hyphen_outside_close_tag,
    _is_retained_compound_pair,
    _joined_form_attested,
    _judge_pair,
    merge_hyphenated_tagged_pair,
)

_EXTRA_SUSPENDED_STOPS = frozenset({"und", "oder", "et", "ou"})
_COMPASS_PREFIXES = frozenset({"north", "south", "east", "west"})
_COMPASS_COMPOUND_HEADS = frozenset(
    {
        "bank",
        "bound",
        "central",
        "coast",
        "east",
        "easterly",
        "eastern",
        "north",
        "northerly",
        "northern",
        "shore",
        "side",
        "south",
        "southerly",
        "southern",
        "west",
        "westerly",
        "western",
    }
)
_SUB_COMPOUND_NOUNS = frozenset(
    {
        "agent",
        "agents",
        "assistant",
        "assistants",
        "branch",
        "branches",
        "caste",
        "castes",
        "chief",
        "chiefs",
        "class",
        "classes",
        "collector",
        "collectors",
        "commissioner",
        "commissioners",
        "committee",
        "committees",
        "department",
        "departments",
        "deputy",
        "deputies",
        "district",
        "districts",
        "division",
        "divisions",
        "editor",
        "editors",
        "engineer",
        "engineers",
        "family",
        "families",
        "group",
        "groups",
        "head",
        "heads",
        "heading",
        "headings",
        "inspector",
        "inspectors",
        "judge",
        "judges",
        "lieutenant",
        "lieutenants",
        "magistrate",
        "magistrates",
        "office",
        "offices",
        "officer",
        "officers",
        "overseer",
        "overseers",
        "postmaster",
        "postmasters",
        "region",
        "regions",
        "registrar",
        "registrars",
        "section",
        "sections",
        "title",
        "titles",
        "treasurer",
        "treasurers",
        "treasury",
        "treasuries",
        "tribe",
        "tribes",
    }
)


def decide_boundary_hyphen_action(
    prev_tagged: str,
    right_tagged: str,
    *,
    explicit_action: str | None = None,
    joined_counts: Counter[str] | None = None,
    hyphen_counts: Counter[str] | None = None,
) -> str:
    """Return `'drop'`, `'keep_joined'`, `'keep_spaced'`, or `'none'` for a boundary seam."""
    prev_tail = (prev_tagged or "").rstrip().rsplit("\n", 1)[-1][-96:]
    right_head = (right_tagged or "").lstrip().split("\n", 1)[0][:96]
    if not prev_tail or not right_head:
        return "none"
    norm_left = _hyphen_outside_close_tag(prev_tail + "\n")
    boundary_sample = norm_left + right_head
    m_wrap = _TAGGED_HYPHEN_WRAP_RE.search(boundary_sample)
    if not m_wrap or m_wrap.start() >= len(norm_left) + 4:
        return "none"

    left_w, _ct, _hy, _ot, right_w = m_wrap.groups()
    # A scan-checked correction (`replacement_join_hyphen`) outranks every guess below.
    if explicit_action == "confirmed_drop":
        return "drop"
    if explicit_action == "confirmed_keep":
        return "keep_joined"
    jc = joined_counts if joined_counts is not None else Counter()
    hc = hyphen_counts if hyphen_counts is not None else Counter()

    if right_w.casefold() in (_SUSPENDED_HYPHEN_RIGHT_STOPS | _EXTRA_SUSPENDED_STOPS):
        return "keep_spaced"
    if explicit_action == "keep_hard_hyphen":
        return "keep_joined"
    if _has_adjacent_compound_hyphen(boundary_sample, m_wrap.start(), m_wrap.end()) and not _joined_form_attested(
        left_w, right_w, jc, hc
    ):
        return "keep_joined"

    is_allcaps_soft_wrap = left_w.isupper() and right_w.isupper() and right_w.casefold() in _BOUND_SOFT_WRAP_TAILS
    if right_w[:1].isupper() and not is_allcaps_soft_wrap and not _joined_form_attested(left_w, right_w, jc, hc):
        return "keep_joined"

    if (
        left_w.casefold() == "sub"
        and right_w.casefold() in _SUB_COMPOUND_NOUNS
        and not _joined_form_attested(left_w, right_w, jc, hc)
    ):
        return "keep_joined"

    compass_non_head = left_w.casefold() in _COMPASS_PREFIXES and right_w.casefold() not in _COMPASS_COMPOUND_HEADS
    retain, retain_reason = _is_retained_compound_pair(left_w, right_w)
    if (
        retain
        and not (compass_non_head and retain_reason == "prefix_compound_retain")
        and not _joined_form_attested(left_w, right_w, jc, hc)
    ):
        j_uses = jc[f"{left_w.casefold()}{right_w.casefold()}"]
        h_uses = hc[f"{left_w.casefold()}-{right_w.casefold()}"]
        if not (j_uses > h_uses * 2):
            return "keep_joined"

    verdict, basis = _judge_pair(left_w, right_w, jc, hc)
    if verdict == "keep" and compass_non_head and basis == "prefix_compound_retain" and right_w.islower():
        return "drop"
    return "drop" if verdict == "join" else "keep_joined"


def _coalesce_same_style(left: str, right: str, *, sep: str = "") -> str:
    m_close = re.search(r"</(i|b|sc)>$", left, re.IGNORECASE)
    if m_close and re.match(rf"^<{re.escape(m_close.group(1))}>", right, re.IGNORECASE):
        return left[: -len(m_close.group(0))] + sep + right[len(m_close.group(1)) + 2 :]
    return left + sep + right


def join_boundary_tagged_pair(
    prev_tagged: str,
    right_tagged: str,
    *,
    separator: str,
    explicit_action: str | None = None,
    joined_counts: Counter[str] | None = None,
    hyphen_counts: Counter[str] | None = None,
) -> str:
    """Join two boundary blocks with optional inline folio/turn marker, honoring retained hyphens."""
    prev_txt = (prev_tagged or "").rstrip()
    right_txt = (right_tagged or "").lstrip()
    if not prev_txt:
        return right_txt
    if not right_txt:
        return prev_txt

    action = decide_boundary_hyphen_action(
        prev_txt,
        right_txt,
        explicit_action=explicit_action,
        joined_counts=joined_counts,
        hyphen_counts=hyphen_counts,
    )
    parts_right = right_txt.split(None, 1)

    if action == "drop":
        tok_r = parts_right[0] if len(parts_right) == 2 else right_txt
        merged_w, did_m = merge_hyphenated_tagged_pair(prev_txt, tok_r)
        if not did_m:
            merged_w = _coalesce_same_style(prev_txt, tok_r)
        if len(parts_right) == 2:
            return merged_w + separator + parts_right[1]
        return merged_w + (separator.rstrip() if separator.strip() else "")

    if action == "keep_joined":
        tok_r = parts_right[0] if len(parts_right) == 2 else right_txt
        merged_ret = _coalesce_same_style(prev_txt, tok_r)
        if len(parts_right) == 2:
            return merged_ret + separator + parts_right[1]
        return merged_ret + (separator.rstrip() if separator.strip() else "")

    if separator == " ":
        return _coalesce_same_style(prev_txt, right_txt, sep=" ")
    return prev_txt + separator + right_txt

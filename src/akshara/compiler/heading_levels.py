"""Structural heading-level reconciliation across sections and per-section outline contiguity (`D63`)."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

_STRUCTURAL_PREFIX_RE = re.compile(
    r"^\s*(CHAPTER|BOOK|PART|SECTION|APPENDIX|LETTER)\s+(?:[IVXLCDM]+|[A-Z]|\d+)\b",
    re.IGNORECASE,
)
_SKIP_PASS1_KINDS = frozenset({"contents", "index"})


def _heading_level_of(node: dict[str, Any]) -> int:
    return max(1, min(3, int(node.get("level") or 2)))


def _structural_family(node: dict[str, Any]) -> str | None:
    text = re.sub(r"\s+", " ", str(node.get("plain_text") or "")).strip()
    m = _STRUCTURAL_PREFIX_RE.match(text)
    return m.group(1).upper() if m else None


def rebase_section_heading_levels(nodes: list[dict[str, Any]]) -> None:
    """Enforce per-section outline contiguity after headings are dropped (e.g., `drop_repeated_headings`)."""
    stack: list[tuple[int, int]] = []
    for node in nodes:
        if node.get("kind") != "heading":
            continue
        raw = _heading_level_of(node)
        while stack and stack[-1][0] >= raw:
            stack.pop()
        parent_assigned = stack[-1][1] if stack else 0
        assigned = min(raw, parent_assigned + 1)
        node["level"] = assigned
        stack.append((raw, assigned))


def reconcile_section_heading_levels(sections: list[dict[str, Any]]) -> None:
    """Normalize modal structural heading families across a book and enforce per-section outline contiguity."""
    family_counts: dict[str, Counter[int]] = {}
    for sec in sections:
        if str(sec.get("kind") or "").lower() in _SKIP_PASS1_KINDS:
            continue
        for node in sec.get("nodes") or []:
            if node.get("kind") != "heading":
                continue
            fam = _structural_family(node)
            if fam:
                family_counts.setdefault(fam, Counter())[_heading_level_of(node)] += 1

    modal_by_family: dict[str, int] = {}
    for fam, counts in family_counts.items():
        if sum(counts.values()) < 3:
            continue
        max_cnt = max(counts.values())
        modal_by_family[fam] = min(lvl for lvl, cnt in counts.items() if cnt == max_cnt)

    for sec in sections:
        sec_kind = str(sec.get("kind") or "").lower()
        stack: list[tuple[int, int]] = []
        for node in sec.get("nodes") or []:
            if node.get("kind") != "heading":
                continue
            raw = _heading_level_of(node)
            if sec_kind not in _SKIP_PASS1_KINDS:
                fam = _structural_family(node)
                if fam in modal_by_family:
                    raw = modal_by_family[fam]
            while stack and stack[-1][0] >= raw:
                stack.pop()
            parent_assigned = stack[-1][1] if stack else 0
            assigned = min(raw, parent_assigned + 1)
            node["level"] = assigned
            stack.append((raw, assigned))

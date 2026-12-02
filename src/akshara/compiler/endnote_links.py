"""Generalizable back-of-book endnote section resolver (DECISIONS.md D79 / Bucket D5).

Connects chapter body numeric superscript callouts (`<sup>1</sup>`..`<sup>N</sup>`) to
back-of-book appendix/notes sections organized under headings such as `Notes to Chapter I`,
`NOTES TO CHAPTER II`, etc., with ZERO book-slug hardcoding:
- Emits `<sup>[[ENDNOTE:<target_section_slug>:<endnote_id>:<occ>:<mark>]]</sup>` in source chapters.
- Stamps `endnote_id`, `endnote_label`, `endnote_source_slug`, and `endnote_backlinks` on target
  nodes in the back-of-book section so Web HTML, Hugo, EPUB 3, One-Page HTML, Typst Print PDF,
  TEI P5 XML, and Archival Markdown all render verified bidirectional cross-section links.
"""

from __future__ import annotations

import re
from typing import Any

from akshara.core.tags import parse_tagged_text

_ENDNOTE_TARGET_HEAD_RE = re.compile(
    r"^\s*(?:supplementary\s+)?notes?\s+(?:to|on)\s+(chapter|chap\.?|lecture|part|book|section)\s+([ivxlcdm]+|\d+)\b",
    re.I,
)
_SECTION_UNIT_HEAD_RE = re.compile(
    r"^\s*(chapter|chap\.?|lecture|part|book|section)\s+([ivxlcdm]+|\d+)\b",
    re.I,
)
_ENDNOTE_LEAD_SUP_RE = re.compile(r"^\s*<sup>\s*(\d{1,3})\s*</sup>(?:\s|$|[.,:;—–\-)])")
_UNLINKED_NUM_SUP_RE = re.compile(r"<sup>\s*(\d{1,3})\s*</sup>")
_ENDNOTE_SECTION_KINDS = frozenset({"appendix", "backmatter", "notes"})
_ENDNOTE_TARGET_NODE_KINDS = frozenset({"paragraph", "heading", "list_item", "blockquote", "imprint"})
_CALLOUT_CARRIER_NODE_KINDS = frozenset(
    {"paragraph", "blockquote", "verse", "list_item", "heading", "imprint", "table"}
)

_ROMAN_VALS = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}


def _norm_unit(unit: str) -> str:
    u = unit.lower().rstrip(".")
    return "chapter" if u in {"chap", "chapter"} else u


def _parse_ordinal(token: str) -> int | None:
    t = token.strip().lower()
    if not t:
        return None
    if t.isdigit():
        n = int(t)
        return n if 1 <= n <= 500 else None
    total = 0
    prev = 0
    for ch in reversed(t):
        v = _ROMAN_VALS.get(ch)
        if v is None:
            return None
        total = total - v if v < prev else total + v
        prev = v
    return total if 1 <= total <= 500 else None


def _section_unit_key(sec: dict[str, Any]) -> tuple[str, int] | None:
    title = str(sec.get("title") or "").strip()
    m = _SECTION_UNIT_HEAD_RE.match(title)
    if m:
        ord_n = _parse_ordinal(m.group(2))
        if ord_n is not None:
            return (_norm_unit(m.group(1)), ord_n)
    slug = str(sec.get("slug") or "")
    m_s = re.search(r"(?:^|-)(chapter|lecture|part|book|section)-([ivxlcdm]+|\d+)(?:-|$)", slug, re.I)
    if m_s:
        ord_n = _parse_ordinal(m_s.group(2))
        if ord_n is not None:
            return (_norm_unit(m_s.group(1)), ord_n)
    return None


def _is_endnote_host_section(sec: dict[str, Any], sec_idx: int) -> bool:
    if sec_idx < 1:
        return False
    kind = str(sec.get("kind") or "").lower()
    title = str(sec.get("title") or "").lower()
    if kind in _ENDNOTE_SECTION_KINDS:
        return True
    return bool(re.search(r"\b(?:appendix|endnotes?|supplementary\s+notes|notes)\b", title))


def _collect_endnote_groups(end_sec: dict[str, Any]) -> list[tuple[tuple[str, int], dict[str, dict[str, Any]]]]:
    """Extract `((unit, ordinal), {label_str: target_node})` groups inside an endnote host section."""
    groups: list[tuple[tuple[str, int], dict[str, dict[str, Any]]]] = []
    cur_key: tuple[str, int] | None = None
    cur_targets: dict[str, dict[str, Any]] = {}
    m_sec = _ENDNOTE_TARGET_HEAD_RE.match(str(end_sec.get("title") or "").strip())
    if m_sec:
        ord_n = _parse_ordinal(m_sec.group(2))
        if ord_n is not None:
            cur_key = (_norm_unit(m_sec.group(1)), ord_n)

    def _flush() -> None:
        if cur_key is not None and len(cur_targets) >= 2 and "1" in cur_targets:
            groups.append((cur_key, dict(cur_targets)))

    for node in end_sec.get("nodes") or []:
        kind = str(node.get("kind") or "")
        if kind == "heading":
            _, plain, _ = parse_tagged_text(str(node.get("tagged_text") or node.get("plain_text") or ""))
            m_h = _ENDNOTE_TARGET_HEAD_RE.match(plain.strip())
            if m_h:
                ord_n = _parse_ordinal(m_h.group(2))
                if ord_n is not None:
                    _flush()
                    cur_key = (_norm_unit(m_h.group(1)), ord_n)
                    cur_targets = {}
                    continue
        if cur_key is None or kind not in _ENDNOTE_TARGET_NODE_KINDS:
            continue
        tagged = str(node.get("tagged_text") or "")
        m_sup = _ENDNOTE_LEAD_SUP_RE.match(tagged)
        if m_sup:
            lbl = str(int(m_sup.group(1)))
            if lbl not in cur_targets:
                cur_targets[lbl] = node
    _flush()
    return groups


def _collect_unlinked_num_sup_labels(src_sec: dict[str, Any]) -> set[str]:
    """Collect all bare numeric `<sup>N</sup>` labels present in content nodes of `src_sec`."""
    found: set[str] = set()

    def _scan_text(txt: str) -> None:
        for m in _UNLINKED_NUM_SUP_RE.finditer(txt):
            found.add(str(int(m.group(1))))

    for node in src_sec.get("nodes") or []:
        kind = str(node.get("kind") or "")
        if kind not in _CALLOUT_CARRIER_NODE_KINDS:
            continue
        if kind == "table":
            _scan_text(str(node.get("caption_tagged") or ""))
            for r in list(node.get("header_rows") or []) + list(node.get("body_rows") or []):
                for c in r.get("cells") or []:
                    _scan_text(str(c.get("tagged_text") or ""))
        else:
            _scan_text(str(node.get("tagged_text") or ""))
    return found


def _link_group_in_section(
    src_sec: dict[str, Any],
    end_sec: dict[str, Any],
    targets: dict[str, dict[str, Any]],
) -> int:
    """Link unlinked numeric `<sup>N</sup>` callouts in `src_sec` to `targets` in `end_sec`."""
    end_slug = str(end_sec.get("slug") or "")
    end_sec_id = str(end_sec.get("section_id") or "endnotes")
    src_slug = str(src_sec.get("slug") or "")
    src_sec_id = str(src_sec.get("section_id") or "sec")

    # Skip if the source section does not actually match >=2 distinct targets (prevents math-exponent FPs).
    present_labels = _collect_unlinked_num_sup_labels(src_sec)
    overlap = present_labels & set(targets.keys())
    if len(overlap) < 2 or len(overlap) < len(targets) * 0.5:
        return 0

    occ_counts: dict[str, int] = {}
    backlinks_by_lbl: dict[str, list[str]] = {}
    linked_total = 0

    def _replace_text(txt: str) -> str:
        nonlocal linked_total
        if "<sup>" not in txt:
            return txt

        def _sub(m: re.Match[str]) -> str:
            nonlocal linked_total
            lbl = str(int(m.group(1)))
            if lbl not in targets:
                return m.group(0)
            eid = f"{end_sec_id}-en-{src_sec_id}-{lbl}"
            occ = occ_counts.get(lbl, 0) + 1
            occ_counts[lbl] = occ
            ref_id = f"ref-{eid}-{occ}"
            backlinks_by_lbl.setdefault(lbl, []).append(ref_id)
            linked_total += 1
            return f"<sup>[[ENDNOTE:{end_slug}:{eid}:{occ}:{lbl}]]</sup>"

        return _UNLINKED_NUM_SUP_RE.sub(_sub, txt)

    for node in src_sec.get("nodes") or []:
        kind = str(node.get("kind") or "")
        if kind not in _CALLOUT_CARRIER_NODE_KINDS:
            continue
        if kind == "table":
            if isinstance(node.get("caption_tagged"), str):
                node["caption_tagged"] = _replace_text(node["caption_tagged"])
            for r in list(node.get("header_rows") or []) + list(node.get("body_rows") or []):
                for c in r.get("cells") or []:
                    if isinstance(c.get("tagged_text"), str):
                        c["tagged_text"] = _replace_text(c["tagged_text"])
        elif isinstance(node.get("tagged_text"), str):
            node["tagged_text"] = _replace_text(node["tagged_text"])

    for lbl, refs in backlinks_by_lbl.items():
        tnode = targets[lbl]
        eid = f"{end_sec_id}-en-{src_sec_id}-{lbl}"
        tnode["endnote_id"] = eid
        tnode["endnote_label"] = lbl
        tnode["endnote_source_slug"] = src_slug
        tnode["endnote_backlinks"] = refs

    return linked_total


def link_book_endnotes(sections: list[dict[str, Any]]) -> int:
    """Resolve back-of-book endnote sections across `sections` in place and return linked callout count."""
    if len(sections) < 2:
        return 0

    # Index earlier candidate source sections by `(unit, ordinal)` (must be unambiguous).
    by_unit: dict[tuple[str, int], list[tuple[int, dict[str, Any]]]] = {}
    for idx, sec in enumerate(sections):
        key = _section_unit_key(sec)
        if key is not None:
            by_unit.setdefault(key, []).append((idx, sec))

    total_linked = 0
    for end_idx, end_sec in enumerate(sections):
        if not _is_endnote_host_section(end_sec, end_idx):
            continue
        groups = _collect_endnote_groups(end_sec)
        if not groups:
            continue
        for key, targets in groups:
            cands = [(i, s) for i, s in by_unit.get(key, []) if i < end_idx]
            if len(cands) != 1:
                continue
            _, src_sec = cands[0]
            total_linked += _link_group_in_section(src_sec, end_sec, targets)

    return total_linked

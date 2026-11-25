"""Hierarchical index tree assembly and cross-format rendering (DECISIONS.md D79 / Bucket D3).

Parses multi-level printed index entries into structured `subentries` trees on `BookAST`
`index_entry` nodes while leaving flat single-level index entries untouched:
- Em-dash / en-dash sub-entries (`—`, `——`, `———`, `— —`, `— — —`) up to depth 3.
- Headword-only colon / dash / preposition headers introducing locator-bearing sub-items
  (e.g. `Acts—`, `Agriculture, state of at`, `Acila / (in S. W. Arabia), 114`).
- Consecutive typographical ditto-mark (`„`, `„ „`) entries folded under their parent headword.

Provides shared tree traversal and renderer helpers for Web HTML, Hugo, EPUB 3, One-Page HTML,
Typst Print PDF, TEI P5 XML, and Archival Markdown so every format preserves `#page-N` index
hyperlinks and keeps `count_fragmented_index_blocks == 0`.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from typing import Any

from akshara.compiler.index_links import (
    linkify_index_entry_lines,
    linkify_index_folios_html,
    linkify_index_folios_tagged,
)
from akshara.core.tags import parse_tagged_text, split_tagged_lines

_FOLIO_LEAD_RE = re.compile(r"^\s*((?:\[\[(?:FN)?FOLIO:[^\]]*\]\]\s*)+)")
_OPEN_TAGS_LEAD_RE = re.compile(r"^(?:<(?:i|b|sc|sup|sub|unclear)>\s*)*")
_DASH_SUB_RE = re.compile(r"^([—–]+(?:\s+[—–]+)*)(?=\s|$|[,.;:])")
_DITTO_SUB_RE = re.compile(r"^(„(?:\s*„)*)(?=\s|$|[,.;:—–-])")
_HAS_LOCATOR_DIGIT_RE = re.compile(r"\d")
_HEAD_CROSSREF_RE = re.compile(r"\b(?:see|vide|q\.v\.)\b", re.I)
_SUB_ITEM_OPEN_RE = re.compile(r"^(?:<i>|\(|[A-Z\u00C0-\u024F\u1E00-\u1EFF])")
_TRAILING_HYPHEN_RANGE_RE = re.compile(r"\d[–—-]\s*$")
_LEADING_DIGIT_RE = re.compile(r"^\d")
_INLINE_PLACEHOLDER_RE = re.compile(r"\[\[(?:NOTE|ENDNOTE|FOLIO|FNFOLIO):[^\]]*\]\]")


def iter_index_subentries(node: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Yield every nested subentry dict under `node['subentries']` in preorder."""
    for sub in node.get("subentries") or []:
        yield sub
        yield from iter_index_subentries(sub)


def iter_index_node_and_subentries(node: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Yield `node` followed by all nested subentries in preorder."""
    yield node
    yield from iter_index_subentries(node)


def index_entry_plain_text(node: dict[str, Any]) -> str:
    """Join plain text of an `index_entry` and all nested `subentries` for search and integrity checks."""
    parts: list[str] = []
    for item in iter_index_node_and_subentries(node):
        raw = str(item.get("plain_text") or "")
        if not raw:
            _, raw, _ = parse_tagged_text(_INLINE_PLACEHOLDER_RE.sub(" ", str(item.get("tagged_text") or "")))
        cleaned = re.sub(r"\s+", " ", raw).strip()
        if cleaned:
            parts.append(cleaned)
    return " ".join(parts)


def _strip_lead_meta(line_tagged: str) -> tuple[str, str]:
    """Strip leading `[[FOLIO:...]]` and inline tags to inspect the visible opening characters."""
    s = line_tagged.lstrip()
    m_f = _FOLIO_LEAD_RE.match(s)
    if m_f:
        s = s[m_f.end() :]
    _, plain, _ = parse_tagged_text(s)
    return s, plain.lstrip()


def _dash_sub_depth(line_tagged: str) -> int:
    """Return 1..3 if `line_tagged` begins with em/en-dash sub-entry markers (`—`, `— —`, `— — —`), else 0."""
    _, vis_plain = _strip_lead_meta(line_tagged)
    m = _DASH_SUB_RE.match(vis_plain)
    if not m:
        return 0
    groups = [g for g in re.split(r"\s+", m.group(1).strip()) if g]
    return min(3, max(1, len(groups)))


def _ditto_sub_depth(line_tagged: str) -> int:
    """Return 1..3 if `line_tagged` begins with typographical ditto mark(s) (`„`, `„ „`), else 0."""
    _, vis_plain = _strip_lead_meta(line_tagged)
    m = _DITTO_SUB_RE.match(vis_plain)
    if not m:
        return 0
    cnt = m.group(1).count("„")
    return min(3, max(1, cnt))


def _join_wrapped_tagged(prev_tagged: str, next_tagged: str) -> tuple[str, str]:
    """Join a wrapped continuation line onto an index headword or sub-entry cleanly."""
    prev_t = prev_tagged.rstrip()
    next_t = next_tagged.lstrip()
    if not prev_t:
        ct, cp, _ = parse_tagged_text(next_t)
        return ct, cp
    if not next_t:
        ct, cp, _ = parse_tagged_text(prev_t)
        return ct, cp
    _, prev_p, _ = parse_tagged_text(_INLINE_PLACEHOLDER_RE.sub("", prev_t))
    _, next_p, _ = parse_tagged_text(_INLINE_PLACEHOLDER_RE.sub("", next_t))
    prev_ps = prev_p.rstrip()
    next_ps = next_p.lstrip()
    if _TRAILING_HYPHEN_RANGE_RE.search(prev_ps) and _LEADING_DIGIT_RE.match(next_ps):
        sep = ""
    elif prev_ps.endswith(("-", "‐")) and next_ps[:1].islower():
        # Preserve hyphen when de-hyphenating isn't clearly mid-word; strip soft wrap hyphen when alphabetic
        if len(prev_ps) >= 2 and prev_ps[-2].isalpha():
            prev_t = prev_t.rstrip()[:-1]
            sep = ""
        else:
            sep = ""
    else:
        sep = " "
    joined = f"{prev_t}{sep}{next_t}"
    ct, _, _ = parse_tagged_text(joined)
    _, plain, _ = parse_tagged_text(_INLINE_PLACEHOLDER_RE.sub(" ", ct))
    return ct, re.sub(r"\s+", " ", plain).strip()


def _is_colon_or_list_headword(lines_tagged: list[str]) -> bool:
    """True when line 0 is a locator-less headword introducing distinct line-per-subentry items."""
    if len(lines_tagged) < 2:
        return False
    _, p0 = _strip_lead_meta(lines_tagged[0])
    p0_s = p0.strip()
    if not p0_s or _HAS_LOCATOR_DIGIT_RE.search(p0_s) or _HEAD_CROSSREF_RE.search(p0_s):
        return False
    if p0_s.endswith(("—", "–", ":")):
        # Line 1 must carry substantive text (not just bare numbers)
        _, p1 = _strip_lead_meta(lines_tagged[1])
        return bool(re.search(r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF]", p1))
    # Preposition / bare headword followed by >=2 locator-bearing sub-items (`Agriculture, state of at\n<i>...</i>`)
    if len(lines_tagged) >= 3:
        sub_lines = lines_tagged[1:]
        item_hits = 0
        for ln in sub_lines:
            s_t, p_s = _strip_lead_meta(ln)
            if _SUB_ITEM_OPEN_RE.match(s_t) and _HAS_LOCATOR_DIGIT_RE.search(p_s):
                item_hits += 1
        return item_hits >= 2 and item_hits >= len(sub_lines) * 0.65
    return False


def _shift_levels(subentries: list[dict[str, Any]], delta: int) -> None:
    for sub in subentries:
        sub["level"] = min(4, int(sub.get("level") or 1) + delta)
        if sub.get("subentries"):
            _shift_levels(sub["subentries"], delta)


def _attach_to_stack(stack: list[tuple[int, dict[str, Any]]], raw_depth: int, child: dict[str, Any]) -> None:
    while len(stack) > 1 and stack[-1][0] >= raw_depth:
        stack.pop()
    parent = stack[-1][1]
    level = len(stack)
    child["level"] = level
    if child.get("subentries"):
        _shift_levels(child["subentries"], level)
    parent.setdefault("subentries", []).append(child)
    stack.append((raw_depth, child))


def parse_index_entry_tree(node: dict[str, Any]) -> dict[str, Any]:
    """Parse intra-node hierarchical sub-entries on an `index_entry` node.

    Flat single-level entries are returned unchanged (preserving exact existing markup).
    """
    raw_tagged = str(node.get("tagged_text") or "")
    lines = [ln for ln in split_tagged_lines(raw_tagged) if ln.strip()]
    if len(lines) < 2:
        return node

    dash_depths = [_dash_sub_depth(ln) for ln in lines]
    has_dash_subs = any(d > 0 for d in dash_depths[1:])
    is_list_head = (not has_dash_subs) and _is_colon_or_list_headword(lines)
    if not has_dash_subs and not is_list_head:
        return node

    out = dict(node)
    out.pop("subentries", None)
    head_t, head_p = _join_wrapped_tagged("", lines[0])
    out["tagged_text"] = head_t
    out["plain_text"] = head_p

    stack: list[tuple[int, dict[str, Any]]] = [(0, out)]
    cur_item: dict[str, Any] = out

    for idx in range(1, len(lines)):
        ln = lines[idx]
        if has_dash_subs:
            d = dash_depths[idx]
            if d > 0:
                ct, cp = _join_wrapped_tagged("", ln)
                child: dict[str, Any] = {"tagged_text": ct, "plain_text": cp, "level": 1}
                _attach_to_stack(stack, d, child)
                cur_item = child
            else:
                ct, cp = _join_wrapped_tagged(str(cur_item.get("tagged_text") or ""), ln)
                cur_item["tagged_text"] = ct
                cur_item["plain_text"] = cp
        else:
            # Headword-only list: a line starts a new sub-entry unless it is a pure continuation
            # (e.g. wrapped digits `333, 335, 490` or lowercase continuation of the previous sub-entry)
            s_t, p_s = _strip_lead_meta(ln)
            starts_new = cur_item is out or bool(
                _SUB_ITEM_OPEN_RE.match(s_t)
                and (
                    _HAS_LOCATOR_DIGIT_RE.search(str(cur_item.get("plain_text") or ""))
                    or str(cur_item.get("plain_text") or "").rstrip().endswith((".", ";", "&c."))
                )
            )
            if starts_new:
                ct, cp = _join_wrapped_tagged("", ln)
                child = {"tagged_text": ct, "plain_text": cp, "level": 1}
                _attach_to_stack(stack, 1, child)
                cur_item = child
            else:
                ct, cp = _join_wrapped_tagged(str(cur_item.get("tagged_text") or ""), ln)
                cur_item["tagged_text"] = ct
                cur_item["plain_text"] = cp

    return out if out.get("subentries") else node


def structure_section_index_tree(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build structured hierarchical `subentries` trees across `index_entry` nodes in a section."""
    if not any(n.get("kind") == "index_entry" for n in nodes):
        return nodes

    out: list[dict[str, Any]] = []
    cur_root: dict[str, Any] | None = None
    cur_stack: list[tuple[int, dict[str, Any]]] = []
    pending_anchors: list[dict[str, Any]] = []

    for node in nodes:
        kind = node.get("kind")
        if kind == "page_anchor":
            if cur_root is not None:
                pending_anchors.append(node)
            else:
                out.append(node)
            continue

        if kind != "index_entry":
            if pending_anchors:
                out.extend(pending_anchors)
                pending_anchors.clear()
            cur_root = None
            cur_stack = []
            out.append(node)
            continue

        parsed = parse_index_entry_tree(node)
        ditto_d = _ditto_sub_depth(str(parsed.get("tagged_text") or ""))
        if ditto_d > 0 and cur_root is not None:
            folio_prefix = ""
            if pending_anchors:
                folio_prefix = (
                    " ".join(
                        f"[[FOLIO:{a['page_number']}:{a.get('printed_folio') or a['page_number']}]]"
                        for a in pending_anchors
                    )
                    + " "
                )
                pending_anchors.clear()
            child_tt = folio_prefix + str(parsed.get("tagged_text") or "").lstrip()
            child: dict[str, Any] = {
                "tagged_text": child_tt,
                "plain_text": str(parsed.get("plain_text") or "").strip(),
                "level": 1,
            }
            if parsed.get("block_id"):
                child["block_id"] = parsed["block_id"]
            if parsed.get("page_number") is not None:
                child["page_number"] = parsed["page_number"]
            if parsed.get("printed_folio") is not None:
                child["printed_folio"] = parsed["printed_folio"]
            if parsed.get("subentries"):
                child["subentries"] = parsed["subentries"]
            _attach_to_stack(cur_stack, ditto_d, child)
            continue

        if pending_anchors:
            out.extend(pending_anchors)
            pending_anchors.clear()
        out.append(parsed)
        cur_root = parsed
        cur_stack = [(0, parsed)]

    if pending_anchors:
        out.extend(pending_anchors)
    return out


def _render_subentries_html(
    subentries: list[dict[str, Any]],
    *,
    inline_fn: Callable[[str], str],
    folio_targets: dict[str, tuple[str, int]] | None,
    build_href: Callable[[str, int], str] | None,
    book_volume: int | None,
    vol_state: list[int | None],
) -> str:
    items: list[str] = []
    for sub in subentries:
        raw_t = str(sub.get("tagged_text") or "")
        rendered = inline_fn(raw_t)
        if folio_targets and build_href:
            rendered = linkify_index_folios_html(
                rendered,
                folio_targets=folio_targets,
                build_href=build_href,
                book_volume=book_volume,
                entry_volume_state=vol_state,
            )
        nested = ""
        if sub.get("subentries"):
            nested = _render_subentries_html(
                sub["subentries"],
                inline_fn=inline_fn,
                folio_targets=folio_targets,
                build_href=build_href,
                book_volume=book_volume,
                vol_state=vol_state,
            )
        items.append(f"<li>{rendered}{nested}</li>")
    return '<ul class="index-sub">' + "".join(items) + "</ul>"


def render_index_entry_html(
    node: dict[str, Any],
    *,
    inline_fn: Callable[[str], str],
    folio_targets: dict[str, tuple[str, int]] | None,
    build_href: Callable[[str, int], str] | None,
    book_volume: int | None = None,
    web_block: bool = False,
    prefix_html: str = "",
) -> str:
    """Render an `index_entry` (flat or hierarchical tree) to semantic HTML/XHTML.

    - `web_block=True` (Web Reader & Hugo): emits `<p class="index-entry">` for flat entries and
      `<div class="index-entry"><p class="index-head">...</p><ul class="index-sub">...</ul></div>`
      for hierarchical entries.
    - `web_block=False` (EPUB 3 & One-Page HTML): emits `<li>...</li>` (with nested `<ul class="index-sub">`
      inside `<li>`, never opening a second `<ul class="index">`).
    """
    raw_tagged = str(node.get("tagged_text") or "")
    subentries = node.get("subentries") or []
    if not subentries:
        if web_block:
            raw_lines = [ln for ln in split_tagged_lines(raw_tagged) if ln.strip()]
            rendered_lines = [inline_fn(ln) for ln in raw_lines]
            if folio_targets and build_href:
                rendered_lines = linkify_index_entry_lines(
                    raw_lines,
                    rendered_lines,
                    folio_targets=folio_targets,
                    build_href=build_href,
                    book_volume=book_volume,
                )
            return f'<p class="index-entry">{prefix_html}{"<br>".join(rendered_lines)}</p>'
        flat_tagged = " ".join(ln.strip() for ln in raw_tagged.split("\n") if ln.strip())
        idx_html = inline_fn(flat_tagged)
        if folio_targets and build_href:
            idx_html = linkify_index_folios_html(
                idx_html,
                folio_targets=folio_targets,
                build_href=build_href,
                book_volume=book_volume,
            )
        return f"<li>{prefix_html}{idx_html}</li>"

    vol_state: list[int | None] = [None]
    head_html = inline_fn(" ".join(ln.strip() for ln in raw_tagged.split("\n") if ln.strip()))
    if folio_targets and build_href:
        head_html = linkify_index_folios_html(
            head_html,
            folio_targets=folio_targets,
            build_href=build_href,
            book_volume=book_volume,
            entry_volume_state=vol_state,
        )
    sub_html = _render_subentries_html(
        subentries,
        inline_fn=inline_fn,
        folio_targets=folio_targets,
        build_href=build_href,
        book_volume=book_volume,
        vol_state=vol_state,
    )
    if web_block:
        return f'<div class="index-entry"><p class="index-head">{prefix_html}{head_html}</p>{sub_html}</div>'
    return f"<li>{prefix_html}{head_html}{sub_html}</li>"


def render_index_entry_typst(
    node: dict[str, Any],
    *,
    inline_fn: Callable[[str], str],
    folio_targets: dict[str, tuple[str, int]] | None,
    book_volume: int | None = None,
    side: str = "",
    marks: str = "",
) -> list[str]:
    """Render an `index_entry` (flat or hierarchical tree) to Typst `#index-line` / `#index-sub` items."""
    vol_state: list[int | None] = [None]
    head_raw = " ".join(ln.strip() for ln in str(node.get("tagged_text") or "").split("\n") if ln.strip())
    if folio_targets:
        head_raw = linkify_index_folios_tagged(
            head_raw, folio_targets=folio_targets, book_volume=book_volume, entry_volume_state=vol_state
        )
    lines = [f"{side}#index-line[{marks}{inline_fn(head_raw)}]"]

    def _emit_subs(subs: list[dict[str, Any]], depth: int) -> None:
        for sub in subs:
            sub_raw = " ".join(ln.strip() for ln in str(sub.get("tagged_text") or "").split("\n") if ln.strip())
            if folio_targets:
                sub_raw = linkify_index_folios_tagged(
                    sub_raw, folio_targets=folio_targets, book_volume=book_volume, entry_volume_state=vol_state
                )
            lvl = max(1, min(3, int(sub.get("level") or depth)))
            lines.append(f"#index-sub({lvl})[{inline_fn(sub_raw)}]")
            if sub.get("subentries"):
                _emit_subs(sub["subentries"], depth + 1)

    if node.get("subentries"):
        _emit_subs(node["subentries"], 1)
    return lines


def render_index_entry_tei(node: dict[str, Any], *, inline_fn: Callable[[str], str], pad: str = "  ") -> str:
    """Render an `index_entry` (flat or hierarchical tree) as RelaxNG-valid TEI P5 `<item>`."""
    subentries = node.get("subentries") or []
    raw_tagged = str(node.get("tagged_text") or "")
    if not subentries:
        lines_tei = [inline_fn(ln) for ln in split_tagged_lines(raw_tagged) if ln.strip()]
        return f"{pad}<item>{'<lb/>'.join(lines_tei)}</item>"

    def _item_xml(item: dict[str, Any], indent: str) -> str:
        t = " ".join(ln.strip() for ln in str(item.get("tagged_text") or "").split("\n") if ln.strip())
        inner = inline_fn(t)
        kids = item.get("subentries") or []
        if not kids:
            return f"{indent}<item>{inner}</item>"
        kid_xml = "\n".join(_item_xml(k, indent + "    ") for k in kids)
        return f'{indent}<item>{inner}\n{indent}  <list type="index">\n{kid_xml}\n{indent}  </list>\n{indent}</item>'

    return _item_xml(node, pad)


def render_index_entry_markdown(node: dict[str, Any], *, md_fn: Callable[[str], str]) -> list[str]:
    """Render an `index_entry` (flat or hierarchical tree) as nested Archival Markdown bullets."""
    subentries = node.get("subentries") or []
    raw_tagged = str(node.get("tagged_text") or "")
    if not subentries:
        return [f"- {md_fn(ln)}" for ln in split_tagged_lines(raw_tagged) if ln.strip()]

    out: list[str] = []

    def _walk(item: dict[str, Any], depth: int) -> None:
        t = " ".join(ln.strip() for ln in str(item.get("tagged_text") or "").split("\n") if ln.strip())
        if t:
            out.append(f"{'  ' * depth}- {md_fn(t)}")
        for kid in item.get("subentries") or []:
            _walk(kid, depth + 1)

    _walk(node, 0)
    return out

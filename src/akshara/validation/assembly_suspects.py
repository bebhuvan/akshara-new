"""Read-only suspect detectors for catchwords, headless drop-caps, and running-quote tears (`F2.4`)."""

from __future__ import annotations

import re
from typing import Any

_TAG_OR_PLACEHOLDER_RE = re.compile(r"<[^>]+>|\[\[[^\]]*\]\]")
_CATCHWORD_LINE_RE = re.compile(
    r"(?:\n\s*([A-Za-z\u00C0-\u024F][A-Za-z\u00C0-\u024F'’\-]{1,18})\s*$|"
    r"[-—–]{2,}\s*([A-Za-z\u00C0-\u024F][A-Za-z\u00C0-\u024F'’\-]{1,18})\s*$)"
)
_OPEN_WORD_RE = re.compile(r"^\s*[\"'“‘(\[]*([A-Za-z\u00C0-\u024F][A-Za-z\u00C0-\u024F'’\-]{1,22})")
_HEADLESS_DROPCAP_OPEN_RE = re.compile(
    r"^\s*(?:"
    r"HEREAS|ORASMUCH|LIZABETH|NPRIMIS|IGHT|FTER|HAUE|HEIR|HESE|HOSE|PON|NDER|"
    r"HICH|AVING|HEREFORE|HEREBY|HERETOFORE|OURT|AJESTY|INGE"
    r")\b"
)
_RUNNING_QUOTE_LINE_RE = re.compile(r"(?:^|\n)\s*[“\"](?=[A-Za-z\u00C0-\u024F])")
_PROSE_AND_NOTE_TYPES = frozenset({"body", "blockquote", "footnote"})


def _plain(text: Any) -> str:
    return _TAG_OR_PLACEHOLDER_RE.sub("", str(text or "")).strip()


def find_page_turn_catchwords(corrected_blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Suspects: a bottom-of-page block whose trailing isolated word duplicates the next page's opening word."""
    by_page: dict[int, list[dict[str, Any]]] = {}
    for blk in corrected_blocks:
        if blk.get("type") in _PROSE_AND_NOTE_TYPES:
            by_page.setdefault(int(blk.get("page_number") or 0), []).append(blk)

    hits: list[dict[str, Any]] = []
    for pnum, p_blks in sorted(by_page.items()):
        nxt_blks = by_page.get(pnum + 1)
        if not p_blks or not nxt_blks:
            continue
        last_blk = p_blks[-1]
        bbox = last_blk.get("bbox")
        if not (isinstance(bbox, list) and len(bbox) == 4) or int(bbox[3]) < 720:
            continue
        raw_plain = _plain(last_blk.get("plain_text") or last_blk.get("tagged_text"))
        m_cw = _CATCHWORD_LINE_RE.search(raw_plain)
        if not m_cw:
            continue
        cw = (m_cw.group(1) or m_cw.group(2) or "").rstrip("-‐").casefold()
        if len(cw) < 2:
            continue
        same_type_next = [b for b in nxt_blks if (b.get("type") == "footnote") == (last_blk.get("type") == "footnote")]
        if not same_type_next:
            continue
        m_open = _OPEN_WORD_RE.match(
            _plain(same_type_next[0].get("plain_text") or same_type_next[0].get("tagged_text"))
        )
        if not m_open:
            continue
        open_w = m_open.group(1).casefold()
        if open_w == cw or (len(cw) >= 3 and open_w.startswith(cw)):
            hits.append(
                {
                    "page_number": pnum,
                    "block_id": last_blk.get("block_id"),
                    "catchword": m_cw.group(1) or m_cw.group(2),
                    "next_block_id": same_type_next[0].get("block_id"),
                }
            )
    return hits


def find_headless_dropcaps(ast_doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Suspects: section-opening or post-heading paragraphs missing a woodcut/drop-cap initial (`HEREAS`, `FTER`)."""
    hits: list[dict[str, Any]] = []
    for sec in ast_doc.get("sections") or []:
        at_opening = True
        for node in sec.get("nodes") or []:
            kind = node.get("kind")
            if kind in {"page_anchor", "figure"}:
                continue
            if kind == "heading":
                at_opening = True
                continue
            if kind == "paragraph":
                if at_opening:
                    plain = _plain(node.get("tagged_text"))
                    m_hd = _HEADLESS_DROPCAP_OPEN_RE.match(plain)
                    if m_hd:
                        hits.append(
                            {
                                "page_number": int(node.get("page_number") or 0),
                                "block_ids": list(node.get("block_ids") or []),
                                "opening_token": m_hd.group(0).strip(),
                                "snippet": plain[:60],
                            }
                        )
                at_opening = False
            else:
                at_opening = False
    return hits


def find_running_quote_tears(ast_doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Suspects: paragraphs or footnotes retaining `>= 3` consecutive lines opening with running margin quotes."""
    hits: list[dict[str, Any]] = []
    for sec in ast_doc.get("sections") or []:
        for node in sec.get("nodes") or []:
            if node.get("kind") not in {"paragraph", "blockquote"}:
                continue
            plain = _plain(node.get("tagged_text"))
            if "\n" not in plain:
                continue
            lines = [ln.strip() for ln in plain.splitlines() if ln.strip()]
            run = 0
            max_run = 0
            for ln in lines:
                if _RUNNING_QUOTE_LINE_RE.match(ln) and "”" not in ln[:-1]:
                    run += 1
                    max_run = max(max_run, run)
                else:
                    run = 0
            if max_run >= 3:
                hits.append(
                    {
                        "page_number": int(node.get("page_number") or 0),
                        "block_ids": list(node.get("block_ids") or []),
                        "quote_line_run": max_run,
                    }
                )
    return hits

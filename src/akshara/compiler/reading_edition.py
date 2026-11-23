"""The reading layer: a reading copy of a diplomatic BookAST for the forms people read.

The master BookAST records the printed page exactly. The reading forms (site chapters, the
one-page HTML, EPUB, the print PDF) render from the copy this module makes, which changes
presentation only, never the author's or printer's words:

- stanza numbers printed above verse become labels on the stanza, not headings;
- a stanza the printed page turn cut in two is joined again, with the page mark kept inside it;
- straight quotation marks and apostrophes a reader emitted are set as the printer's curly ones;
- the space compositors set before ! ? ; : and inside quotation marks is closed up;
- sections the book declares as part of the original volume only (publishers' catalogues,
  series advertisements) move to the end of the book.

TEI, scholarly Markdown and the table datasets keep rendering from the master. See DECISIONS.md D50.
"""

from __future__ import annotations

import copy
import html
import re
from typing import Any

READING_LAYER_VERSION = "reading-layer-v1"

# A printed stanza number: "1.", "12", "IV.", "(3)", "iv)".
_STANZA_LABEL_RE = re.compile(r"^\(?(?:\d{1,3}|[IVXLC]{1,7}|[ivxlc]{1,7})[.)]?$")

# Tokens and tags inside tagged text that must never be edited.
_PROTECTED_RE = re.compile(r"(\[\[[A-Z]+:[^\]]*\]\]|<[^>]+>)")

# A space before ! ? ; : that ends a word or a closing mark, followed by a break, a closing
# mark, a dash, a tag or a token. The colon between two numbers ("3 : 2") is left alone.
_SPACE_BEFORE_PUNCT_RE = re.compile(r"(?<=[\w’”\"')\]\.])[    ]+(?=([!?;:])(?:$|[\s”’\"')\]—–<]|\[\[))")
_SPACE_AFTER_OPEN_QUOTE_RE = re.compile(r"(^|[\s(\[—–])([“‘])[ \u00a0\u2009\u202f]+(?=\S)")
# A right single mark followed by a letter or digit is an elision (’tis, ’90), never a closing quote.
_SPACE_BEFORE_CLOSE_QUOTE_RE = re.compile(r"(?<=[^\s“‘])[ \u00a0\u2009\u202f]+(”|’(?!\w))")

_TERMINAL_LINE_END_RE = re.compile(r"[.!?][\s”’\"')\]]*$")
_FOLIO_TOKEN_RE = re.compile(r"\[\[(?:FN)?FOLIO:[^\]]*\]\]")


# Words that begin with an apostrophe because letters were left out, not because a quotation opens.
_ELISIONS = frozenset(
    {
        "tis",
        "twas",
        "twere",
        "twill",
        "twould",
        "em",
        "neath",
        "gainst",
        "mid",
        "midst",
        "tween",
        "twixt",
        "ere",
        "cause",
        "bout",
        "round",
        "n",
        "s",
    }
)
_OPENING_CONTEXT = set(" \t\n([{—–‘“/") | {""}


def curl_straight_quotes(tagged_text: str) -> tuple[str, int]:
    """Turn the straight ' and " a reader sometimes emits into the printer's curly marks."""
    if not tagged_text or ("'" not in tagged_text and '"' not in tagged_text):
        return tagged_text, 0
    parts = _PROTECTED_RE.split(tagged_text)
    out: list[str] = []
    prev = ""
    changes = 0
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            out.append(part)
            continue
        chars = list(part)
        for i, ch in enumerate(chars):
            before = chars[i - 1] if i else prev
            if ch == "'":
                if before in _OPENING_CONTEXT:
                    word = re.match(r"[A-Za-z]+|\d", part[i + 1 :])
                    elided = bool(word) and (word.group(0).isdigit() or word.group(0).lower() in _ELISIONS)
                    chars[i] = "’" if elided else "‘"
                else:
                    chars[i] = "’"
                changes += 1
            elif ch == '"':
                chars[i] = "“" if before in _OPENING_CONTEXT else "”"
                changes += 1
        new = "".join(chars)
        out.append(new)
        if new:
            prev = new[-1]
    return "".join(out), changes


def close_printer_spacing(tagged_text: str) -> tuple[str, int]:
    """Close the compositor's space before ! ? ; : and inside quotation marks. Returns (text, changes)."""
    if not tagged_text:
        return tagged_text, 0
    parts = _PROTECTED_RE.split(tagged_text)
    changes = 0
    # Tags and tokens are kept whole; the lookbehind accepts ">" and "]" so a space after
    # "</i>" or "[[NOTE…]]" and before the mark is still closed.
    out: list[str] = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            out.append(part)
            continue
        after_mark = idx > 0 and (parts[idx - 1].startswith("</") or parts[idx - 1].startswith("[["))
        if after_mark:
            new, n1 = _close_in_segment("x" + part)
            new = new[1:]
        else:
            new, n1 = _close_in_segment(part)
        out.append(new)
        changes += n1
    return "".join(out), changes


def _close_in_segment(seg: str) -> tuple[str, int]:
    count = 0

    def _drop_before_punct(m: re.Match[str]) -> str:
        nonlocal count
        start = m.start()
        punct = m.group(1)
        if punct == ":" and start > 0 and seg[start - 1].isdigit():
            after = seg[m.end() + 1 : m.end() + 3].lstrip()
            if after[:1].isdigit():
                return m.group(0)
        count += 1
        return ""

    seg = _SPACE_BEFORE_PUNCT_RE.sub(_drop_before_punct, seg)

    def _drop_after_open(m: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return f"{m.group(1)}{m.group(2)}"

    seg = _SPACE_AFTER_OPEN_QUOTE_RE.sub(_drop_after_open, seg)

    def _drop_before_close(m: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return m.group(1)

    seg = _SPACE_BEFORE_CLOSE_QUOTE_RE.sub(_drop_before_close, seg)
    return seg, count


def _is_stanza_label_heading(node: dict[str, Any]) -> bool:
    if node.get("kind") != "heading":
        return False
    tagged = str(node.get("tagged_text") or "")
    if "[[" in tagged:
        return False
    plain = re.sub(r"<[^>]+>", "", tagged).strip()
    return bool(_STANZA_LABEL_RE.match(plain))


def _next_content_index(nodes: list[dict[str, Any]], start: int) -> int | None:
    for j in range(start, len(nodes)):
        if nodes[j].get("kind") != "page_anchor":
            return j
    return None


def fold_stanza_labels(nodes: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Turn a stanza-number heading followed by verse into a label on that verse."""
    out: list[dict[str, Any]] = []
    folded = 0
    pending: dict[str, Any] | None = None
    for idx, node in enumerate(nodes):
        if _is_stanza_label_heading(node):
            nxt = _next_content_index(nodes, idx + 1)
            if nxt is not None and nodes[nxt].get("kind") == "verse":
                pending = node
                folded += 1
                continue
        if pending is not None and node.get("kind") == "verse":
            labelled = dict(node)
            labelled["stanza_label"] = re.sub(r"<[^>]+>", "", str(pending.get("tagged_text") or "")).strip()
            moved = list(pending.get("margin_notes") or [])
            if moved:
                labelled["margin_notes"] = moved + list(node.get("margin_notes") or [])
            out.append(labelled)
            pending = None
            continue
        out.append(node)
    return out, folded


def _visible_last_line(tagged: str) -> str:
    lines = [ln for ln in tagged.split("\n") if ln.strip()]
    if not lines:
        return ""
    last = _FOLIO_TOKEN_RE.sub("", lines[-1])
    last = re.sub(r"\[\[[A-Z]+:[^\]]*\]\]", "", last)
    return re.sub(r"<[^>]+>", "", last).strip()


def join_split_stanzas(nodes: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Join verse the printed page turn cut in two, keeping the page mark inside the stanza.

    In a section whose stanzas are numbered, verse that opens a new page without its own number
    continues the stanza before it. Elsewhere a stanza continues when its last line on the page
    does not end a sentence.
    """
    numbered = any(n.get("kind") == "verse" and n.get("stanza_label") for n in nodes)
    out: list[dict[str, Any]] = []
    joins = 0
    idx = 0
    while idx < len(nodes):
        node = nodes[idx]
        if node.get("kind") != "verse":
            out.append(node)
            idx += 1
            continue
        current = dict(node)
        idx += 1
        while True:
            anchors: list[dict[str, Any]] = []
            j = idx
            while j < len(nodes) and nodes[j].get("kind") == "page_anchor":
                anchors.append(nodes[j])
                j += 1
            if not anchors or j >= len(nodes):
                break
            nxt = nodes[j]
            if nxt.get("kind") != "verse" or nxt.get("stanza_label"):
                break
            continues = numbered or not _TERMINAL_LINE_END_RE.search(_visible_last_line(str(current["tagged_text"])))
            if not continues:
                break
            marks = "".join(
                f"[[FOLIO:{int(a['page_number'])}:{a.get('printed_folio') or a['page_number']}]]" for a in anchors
            )
            nxt_text = str(nxt.get("tagged_text") or "")
            current["tagged_text"] = f"{str(current['tagged_text']).rstrip()}\n{marks}{nxt_text.lstrip()}"
            current["block_ids"] = list(current.get("block_ids") or [current.get("block_id")]) + [nxt.get("block_id")]
            current["end_page"] = nxt.get("page_number")
            if nxt.get("margin_notes"):
                current["margin_notes"] = list(current.get("margin_notes") or []) + list(nxt["margin_notes"])
            joins += 1
            idx = j + 1
        out.append(current)
    return out, joins


_TEXT_FIELDS = ("tagged_text", "caption_tagged")


def _close_node_spacing(node: dict[str, Any], quotes: list[int]) -> int:
    changes = 0
    for field in _TEXT_FIELDS:
        val = node.get(field)
        if isinstance(val, str) and val:
            node[field], n = close_printer_spacing(val)
            node[field], q = curl_straight_quotes(node[field])
            changes += n
            quotes[0] += q
    for m in node.get("margin_notes") or []:
        val = m.get("tagged_text")
        if isinstance(val, str) and val:
            m["tagged_text"], n = close_printer_spacing(val)
            m["tagged_text"], q = curl_straight_quotes(m["tagged_text"])
            changes += n
            quotes[0] += q
    return changes


def build_reading_edition(ast_doc: dict[str, Any], *, original_volume_slugs: list[str] | None = None) -> dict[str, Any]:
    """Return the reading copy of a BookAST. The master passed in is never modified."""
    doc = copy.deepcopy(ast_doc)
    sections = list(doc.get("sections") or [])
    wanted = list(original_volume_slugs or [])
    known = {str(s.get("slug")) for s in sections}
    unknown = [s for s in wanted if s not in known]
    if unknown:
        raise ValueError(
            f"{doc.get('book_id')}: [reading] original_volume names sections that do not exist: {unknown}. "
            f"Known sections: {sorted(known)}"
        )

    stats = {
        "stanza_labels": 0,
        "stanza_joins": 0,
        "spacing_closed": 0,
        "quotes_curled": 0,
        "original_volume_sections": len(wanted),
    }
    quotes = [0]
    for sec in sections:
        nodes, folded = fold_stanza_labels(list(sec.get("nodes") or []))
        nodes, joined = join_split_stanzas(nodes)
        stats["stanza_labels"] += folded
        stats["stanza_joins"] += joined
        for node in nodes:
            stats["spacing_closed"] += _close_node_spacing(node, quotes)
        sec["nodes"] = nodes
        for fn in sec.get("footnotes") or []:
            stats["spacing_closed"] += _close_node_spacing(fn, quotes)

    if wanted:
        moved = [s for s in sections if s.get("slug") in wanted]
        kept = [s for s in sections if s.get("slug") not in wanted]
        for s in moved:
            s["kind"] = "backmatter"
            s["reading_group"] = "original_volume"
        sections = kept + moved
    stats["quotes_curled"] = quotes[0]
    doc["sections"] = sections
    doc["reading_layer"] = {"version": READING_LAYER_VERSION, **stats}
    return doc


def verse_inner_html(line_htmls: list[str], *, stanza_label: str | None, xhtml: bool = False) -> str:
    """The inside of a stanza, the same in every reading form.

    Each line is its own span so a stylesheet can give wrapped lines a hanging indent; the <br>
    between lines keeps the lines apart where no stylesheet applies (a stylesheet hides it).
    """
    br = "<br/>" if xhtml else "<br>"
    parts: list[str] = []
    if stanza_label:
        parts.append(f'<span class="stanza-no">{html.escape(stanza_label)}</span>')
    parts.extend(f'<span class="line">{ln}</span>' for ln in line_htmls if ln.strip())
    return f"{br}\n".join(parts)

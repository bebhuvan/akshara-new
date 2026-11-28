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

TEI, scholarly Markdown and the table datasets keep rendering from the master. See DECISIONS.md D60.
"""

from __future__ import annotations

import copy
import html
import re
from typing import Any

from akshara.compiler.heading_levels import rebase_section_heading_levels
from akshara.core import licence

READING_LAYER_VERSION = "reading-layer-v1"

# A printed stanza number: "1.", "12", "IV.", "(3)", "iv)".
_STANZA_LABEL_RE = re.compile(r"^\(?(?:\d{1,3}|[IVXLC]{1,7}|[ivxlc]{1,7})[.)]?$")

# Tokens and tags inside tagged text that must never be edited.
_PROTECTED_RE = re.compile(r"(\[\[[A-Z]+:[^\]]*\]\]|<[^>]+>)")

# A space before ! ? ; : that ends a word or a closing mark, followed by a break, a closing
# mark, a dash, a repeated !/?, a tag or a token. The colon between two numbers ("3 : 2") is left alone.
_SPACE_BEFORE_PUNCT_RE = re.compile(r"(?<=[\w’”\"')\]\.])[    ]+(?=([!?;:])(?:$|[\s”’\"')\]—–\-!?<]|\[\[))")
_SPACE_AFTER_OPEN_QUOTE_RE = re.compile(r"(^|[\s(\[—–])([“‘])[ \u00a0\u2009\u202f]+(?=\S)")
# A right single mark followed by a letter or digit is an elision (’tis, ’90), never a closing quote.
_SPACE_BEFORE_CLOSE_QUOTE_RE = re.compile(r"(?<=[^\s“‘])[ \u00a0\u2009\u202f]+(”|’(?!\w))")

_TERMINAL_LINE_END_RE = re.compile(r"[.!?][\s”’\"')\]]*$")
_FOLIO_TOKEN_RE = re.compile(r"\[\[(?:FN)?FOLIO:[^\]]*\]\]")
_INLINE_STANZA_START_RE = re.compile(r"^\s*\(?(?:\d{1,3}|[IVXLC]{1,7}|[ivxlc]{1,7})[.)](?:\s|$)")
_LAT_MIN_PRIME_RE = re.compile(r"\d°\s*\d+(?:\.\d+)?$")
_LAT_SEC_PRIME_RE = re.compile(r"\d°\s*\d+(?:\.\d+)?['’]\s*\d+(?:\.\d+)?$")
_CLOSING_QUOTE_AFTER = set(".,;:!?)]}—–")
_THREE_DOT_ELLIPSIS_RE = re.compile(r"(?<!\.)\.{3}(?!\.)")
_LEADER_NODE_KINDS = frozenset({"table", "toc_entry", "index_entry", "list_item"})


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
        "st",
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
    plain_before = ""
    double_stack: list[bool] = [False]
    single_stack: list[bool] = [False]
    changes = 0
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            out.append(part)
            continue
        rest_after_part = "".join(p for k, p in enumerate(parts[idx + 1 :], start=idx + 1) if k % 2 == 0)
        chars = list(part)
        for i, ch in enumerate(chars):
            before = chars[i - 1] if i else prev
            if ch == "[":
                double_stack.append(False)
                single_stack.append(False)
            elif ch == "]" and len(double_stack) > 1:
                double_stack.pop()
                single_stack.pop()
            if ch in ("'", '"'):
                tail = "".join(chars[i + 1 :]) + rest_after_part
                tail_stripped = tail.lstrip(" \t\n")
                next_ns = tail_stripped[:1]
                after = tail[:1]
                if ch == "'":
                    if _LAT_MIN_PRIME_RE.search(plain_before):
                        plain_before += ch
                        continue
                    if before in _OPENING_CONTEXT:
                        word = re.match(r"[A-Za-z]+|\d+", tail)
                        tok = word.group(0) if word else ""
                        after_tok = tail[len(tok) :] if tok else ""
                        elided = (
                            bool(tok)
                            and not after_tok.startswith("'")
                            and ((tok.isdigit() and len(tok) >= 2) or tok.lower() in _ELISIONS)
                        )
                        is_spaced_close = (
                            not elided
                            and before in " \t\n"
                            and (
                                after == ""
                                or next_ns in _CLOSING_QUOTE_AFTER
                                or (after in " \t\n" and single_stack[-1])
                            )
                        )
                        if elided:
                            chars[i] = "’"
                        elif is_spaced_close:
                            chars[i] = "’"
                            single_stack[-1] = False
                        else:
                            chars[i] = "‘"
                            single_stack[-1] = True
                    else:
                        chars[i] = "’"
                        single_stack[-1] = False
                    changes += 1
                else:
                    if _LAT_SEC_PRIME_RE.search(plain_before):
                        plain_before += ch
                        continue
                    if before not in _OPENING_CONTEXT:
                        chars[i] = "”"
                        double_stack[-1] = False
                    else:
                        is_spaced_close = before in " \t\n" and (
                            after == "" or next_ns in _CLOSING_QUOTE_AFTER or (after in " \t\n" and double_stack[-1])
                        )
                        if is_spaced_close:
                            chars[i] = "”"
                            double_stack[-1] = False
                        else:
                            chars[i] = "“"
                            double_stack[-1] = True
                    changes += 1
            plain_before += chars[i]
        new = "".join(chars)
        out.append(new)
        if new:
            prev = new[-1]
    return "".join(out), changes


def normalize_ellipses(tagged_text: str) -> tuple[str, int]:
    """Turn true three-dot prose ellipses `...` into `…` (`U+2026`), leaving `..` and `....`+ leaders untouched."""
    if not tagged_text or "..." not in tagged_text:
        return tagged_text, 0
    parts = _PROTECTED_RE.split(tagged_text)
    changes = 0
    out: list[str] = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            out.append(part)
            continue
        new, n = _THREE_DOT_ELLIPSIS_RE.subn("…", part)
        out.append(new)
        changes += n
    return "".join(out), changes


def close_printer_spacing(tagged_text: str, *, table_cell: bool = False) -> tuple[str, int]:
    """Close the compositor's space before ! ? ; : and inside quotation marks. Returns (text, changes).

    When `table_cell=True`, quote-space closing is skipped (preserving ditto marks and feet/inches)
    and doubt marks `?` preceding a token/figure (e.g. `? 163`) are left untouched.
    """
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
        next_open_tag = idx + 1 < len(parts) and parts[idx + 1].startswith("<") and not parts[idx + 1].startswith("</")
        nxt_vis = next((parts[k][:1] for k in range(idx + 1, len(parts)) if k % 2 == 0 and parts[k]), "")
        prev_vis = next(
            (parts[k].rstrip()[-1:] for k in range(idx - 1, -1, -1) if k % 2 == 0 and parts[k].rstrip()), ""
        )
        sentinel = "9" if prev_vis.isdigit() else "x"
        work = (sentinel + part) if after_mark else part
        new, n1 = _close_in_segment(work, next_char=nxt_vis, next_is_open_tag=next_open_tag, table_cell=table_cell)
        if after_mark:
            new = new[1:]
        # Close a space sitting immediately before a [[FOLIO:...]] turn when the next text starts with ; ! ? :.
        if (
            idx + 2 < len(parts)
            and _FOLIO_TOKEN_RE.fullmatch(parts[idx + 1])
            and re.search(r"[\w’”\"')\]\.][ \u00a0\u2009\u202f]+$", new)
            and re.match(r"^[ \u00a0\u2009\u202f]*([!?;:])(?:$|[\s”’\"')\]—–\-!?<]|\[\[)", parts[idx + 2])
        ):
            nxt_p = parts[idx + 2].lstrip(" \u00a0\u2009\u202f")
            stripped_prev = new.rstrip(" \u00a0\u2009\u202f")
            is_ratio = nxt_p.startswith(":") and stripped_prev[-1:].isdigit() and nxt_p[1:].lstrip()[:1].isdigit()
            is_table_skip = table_cell and (
                stripped_prev[-1:] in {'"', "”", "'", "’"}
                or (nxt_p.startswith(":") and stripped_prev.endswith(".."))
                or nxt_p.startswith("?")
            )
            if not is_ratio and not is_table_skip:
                new = stripped_prev
                n1 += 1
        out.append(new)
        changes += n1
    return "".join(out), changes


def _close_in_segment(
    seg: str, *, next_char: str = "", next_is_open_tag: bool = False, table_cell: bool = False
) -> tuple[str, int]:
    count = 0

    def _drop_before_punct(m: re.Match[str]) -> str:
        nonlocal count
        start = m.start()
        punct = m.group(1)
        after_punct = seg[m.end() + 1 :]
        if punct == ":" and start > 0 and seg[start - 1].isdigit():
            if after_punct.lstrip()[:1].isdigit():
                return m.group(0)
        if table_cell:
            # Never attach punctuation onto a ditto/inch mark or dot-leader nil marker.
            if start > 0 and seg[start - 1] in {'"', "”", "'", "’"}:
                return m.group(0)
            if punct == ":" and start >= 2 and seg[start - 2 : start] == "..":
                return m.group(0)
            # Keep spaced `?` doubt marks inside table cells (`? 163`, `B. C. ? 642`, `(68 ?)`, `[599 ?]`, `Mallows ?`).
            if punct == "?":
                return m.group(0)
        count += 1
        return ""

    seg = _SPACE_BEFORE_PUNCT_RE.sub(_drop_before_punct, seg)
    if table_cell:
        return seg, count

    def _drop_after_open(m: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return f"{m.group(1)}{m.group(2)}"

    seg = _SPACE_AFTER_OPEN_QUOTE_RE.sub(_drop_after_open, seg)
    if next_is_open_tag and next_char and not next_char.isspace():
        m_trail_open = re.search(r"(^|[\s(\[—–])([“‘])[ \u00a0\u2009\u202f]+$", seg)
        if m_trail_open:
            seg = seg[: m_trail_open.start()] + m_trail_open.group(1) + m_trail_open.group(2)
            count += 1

    def _drop_before_close(m: re.Match[str]) -> str:
        nonlocal count
        if m.end() == len(seg) and seg.endswith("’") and next_char.isalnum():
            return m.group(0)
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
            nxt_text = str(nxt.get("tagged_text") or "")
            nxt_first_raw = next((ln for ln in nxt_text.split("\n") if ln.strip()), "")
            nxt_first = re.sub(r"^\s*(?:<[^>]+>|\[\[[^\]]*\]\])+", "", nxt_first_raw).lstrip()
            if _INLINE_STANZA_START_RE.match(nxt_first):
                break
            continues = numbered or not _TERMINAL_LINE_END_RE.search(_visible_last_line(str(current["tagged_text"])))
            if not continues:
                break
            marks = "".join(
                f"[[FOLIO:{int(a['page_number'])}:{a.get('printed_folio') or a['page_number']}]]" for a in anchors
            )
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


def _close_node_spacing(node: dict[str, Any], quotes: list[int], *, parent_kind: str = "") -> int:
    changes = 0
    kind = str(node.get("kind") or parent_kind)
    for field in _TEXT_FIELDS:
        val = node.get(field)
        if isinstance(val, str) and val:
            node[field], q = curl_straight_quotes(val)
            node[field], n = close_printer_spacing(node[field])
            if field == "caption_tagged" or kind not in _LEADER_NODE_KINDS:
                node[field], _ = normalize_ellipses(node[field])
            changes += n
            quotes[0] += q
    for m in node.get("margin_notes") or []:
        val = m.get("tagged_text")
        if isinstance(val, str) and val:
            m["tagged_text"], q = curl_straight_quotes(val)
            m["tagged_text"], n = close_printer_spacing(m["tagged_text"])
            m["tagged_text"], _ = normalize_ellipses(m["tagged_text"])
            changes += n
            quotes[0] += q
    if kind == "table":
        for row in list(node.get("header_rows") or []) + list(node.get("body_rows") or []):
            for cell in row.get("cells") or []:
                val = cell.get("tagged_text")
                if isinstance(val, str) and val:
                    cell["tagged_text"], n = close_printer_spacing(val, table_cell=True)
                    changes += n
    for child in list(node.get("nodes") or []) + list(node.get("subentries") or []):
        if isinstance(child, dict):
            changes += _close_node_spacing(child, quotes, parent_kind=kind)
    return changes


_TITLE_LABEL_RES = (
    re.compile(r"^((?:PART|Part)\s+[IVXLC]+)[.,:—–\s]+(.+)$"),
    re.compile(r"^([IVXLC]+\.(?:\d+(?:\.\d+)*\.?)?)[,:—–\s]+(.+)$"),
    re.compile(r"^((?:CHAPTER|Chapter|LECTURE|Lecture|BOOK|Book)\s+[IVXLC\d]+)[.,:—–\s]+(.+)$"),
    re.compile(r"^(\d{4}[–-]\d{2,4})[.:—–\s]+(.+)$"),
)
_SMALL_WORDS = frozenset({"of", "the", "and", "or", "in", "to", "a", "an", "on", "at", "by", "for", "from", "with"})
_ROMAN_PART_RE = re.compile(r"^(?!$)M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})$")
_ABBREV_DOT_RE = re.compile(r"^(?:[A-Za-z]{1,3}\.?-)*[A-Za-z]{1,3}\.$")
_EXPLICIT_STRUCTURAL_HEADING_RE = re.compile(
    r"^(?:CHAPTER|CHAP|BOOK|PART|LECTURE|LETTER|APPENDIX|SECTION)\s+[IVXLC\dA-Z]+$",
    re.I,
)


_DESIGNATOR_PREFIX_WORDS = frozenset(
    {
        "APPENDIX",
        "PART",
        "SECTION",
        "BOOK",
        "CHAPTER",
        "TABLE",
        "PLATE",
        "CLASS",
        "GROUP",
        "DIVISION",
        "SCHEDULE",
        "SERIES",
    }
)


def _format_title_token(tok: str, *, is_first: bool, prev_word: str = "") -> str:
    m = re.match(r'^([“‘"\(\[]*)(.*?)([”’"\)\]\.,;:!?]*)$', tok)
    if not m:
        return tok
    lead, core, trail = m.groups()
    if not core:
        return tok
    prev_core = re.sub(r"[^A-Za-z]", "", prev_word).upper()
    if len(core) == 1 and core.isalpha() and prev_core in _DESIGNATOR_PREFIX_WORDS:
        return f"{lead}{core.upper()}{trail}"
    if _ROMAN_PART_RE.fullmatch(core.upper()):
        return f"{lead}{core.upper()}{trail}"
    if trail.startswith(".") and _ABBREV_DOT_RE.fullmatch(f"{core}."):
        parts = [p.upper() if len(p) <= 2 else p[:1].upper() + p[1:].lower() for p in core.split("-")]
        return f"{lead}{'-'.join(parts)}{trail}"
    low = core.lower()
    if not is_first and not lead and low in _SMALL_WORDS:
        return f"{low}{trail}"
    return f"{lead}{low[:1].upper()}{low[1:]}{trail}"


def _title_case_capitals(text: str) -> str:
    """A title the printer set in capitals, as words; any other title is left exactly as it is."""
    if text.upper() != text or not any(c.isalpha() for c in text):
        return text
    words = text.split()
    return " ".join(
        _format_title_token(w, is_first=(i == 0), prev_word=(words[i - 1] if i else "")) for i, w in enumerate(words)
    )


def _strip_title_end_punct(text: str) -> str:
    cleaned = text.rstrip(":")
    if cleaned.endswith(".") and not re.search(r"(?:^|[\s.-])[A-Za-z]\.$", cleaned):
        cleaned = cleaned.rstrip(".")
    return cleaned


def split_display_title(title: str) -> tuple[str, str]:
    """A section title as a small label ("I.1", "Chapter III", "1583–91") and the title proper."""
    raw = re.sub(r"\s+", " ", title).strip()
    for pattern in _TITLE_LABEL_RES:
        m = pattern.match(raw)
        if m and m.group(2).lstrip(".,:—– \t").strip():
            label = m.group(1).rstrip(".:")
            rest = _strip_title_end_punct(m.group(2).lstrip(".,:—– \t").strip())
            return label, _title_case_capitals(rest)
    return "", _title_case_capitals(_strip_title_end_punct(raw))


def _letters(text: str) -> str:
    return re.sub(r"[^a-z]", "", re.sub(r"\[\[[^\]]*\]\]|<[^>]+>", "", text).lower())


def drop_repeated_headings(nodes: list[dict[str, Any]], title: str) -> tuple[list[dict[str, Any]], int]:
    """Drop the printer's own heading at the top of a section when it only repeats the section title."""
    want = _letters(title)
    label_part, body_part = split_display_title(title)
    want_body = _letters(body_part)
    label_cf = label_part.strip().rstrip(".:—–").casefold()
    out: list[dict[str, Any]] = []
    dropped = 0
    seen_text = False
    for node in nodes:
        kind = node.get("kind")
        if kind == "heading" and not seen_text and dropped < 2:
            raw_tagged = str(node.get("tagged_text") or "")
            plain_clean = re.sub(r"\[\[[^\]]*\]\]|<[^>]+>", "", raw_tagged).strip().rstrip(".:—–").strip()
            got = _letters(plain_clean)
            matched = bool(
                got
                and want
                and (
                    got == want
                    or (len(want_body) >= 4 and got == want_body)
                    or (
                        len(plain_clean) >= 3
                        and label_cf
                        and plain_clean.casefold() == label_cf
                        and (
                            bool(_EXPLICIT_STRUCTURAL_HEADING_RE.match(plain_clean))
                            or any(ch in label_cf for ch in ".0123456789–-")
                        )
                    )
                )
            )
            if (
                matched
                and not node.get("margin_notes")
                and not node.get("endnote_id")
                and "[[NOTE" not in raw_tagged
                and "[[FOLIO" not in raw_tagged
            ):
                dropped += 1
                continue
        if kind not in ("page_anchor", "heading"):
            seen_text = True
        out.append(node)
    return out, dropped


def is_prose_epigraph(node: dict[str, Any]) -> bool:
    """An epigraph whose printed lines run past 48 characters is a prose quotation, not verse."""
    lines = [re.sub(r"\[\[[^\]]*\]\]|<[^>]+>", "", ln) for ln in str(node.get("tagged_text") or "").split("\n")]
    return any(len(ln) > 48 for ln in lines)


def verse_indent_ch(nodes: list[dict[str, Any]], measure_ch: int = 64) -> float:
    """One left indent (in characters) for every stanza in a section, so the longest line sits near the middle."""
    longest = 0
    for n in nodes:
        if n.get("kind") == "verse" or (n.get("kind") == "epigraph" and not n.get("prose")):
            for ln in str(n.get("tagged_text") or "").split("\n"):
                longest = max(longest, len(re.sub(r"\[\[[^\]]*\]\]|<[^>]+>", "", ln)))
    return round(max(3.0, (measure_ch - longest) / 2), 1) if longest else 0.0


_OPENING_WORDS_RE = re.compile(
    r"^((?:\[\[(?:FN)?FOLIO:[^\]]*\]\])*)([“‘\"]?)((?:[A-Za-zÀ-ɏḀ-ỿ\u02b0-\u02ff\u0300-\u036f\ua720-\ua7ff’'-]+[ ,]?){1,3})"
)


def with_opening_small_caps(tagged: str) -> str:
    """The first words of a chapter in small capitals, unless the printer already set them so."""
    stripped = re.sub(r"^(?:\[\[(?:FN)?FOLIO:[^\]]*\]\])+", "", tagged).lstrip('“‘"')
    if stripped.startswith("<") or re.match(r"^[^\W\d_][\u0300-\u036f]*\s*<sc>", stripped):
        return tagged

    def _wrap(m: re.Match[str]) -> str:
        words = m.group(3)
        core = words.rstrip(" ,")
        return f"{m.group(1)}{m.group(2)}<sc>{core}</sc>{words[len(core) :]}"

    return _OPENING_WORDS_RE.sub(_wrap, tagged, count=1)


def _mark_opening(nodes: list[dict[str, Any]]) -> None:
    for node in nodes:
        if node.get("kind") == "paragraph":
            node["opening"] = True
            return
        if node.get("kind") in ("verse", "table", "figure", "list_item", "toc_entry", "index_entry"):
            return


def build_reading_edition(
    ast_doc: dict[str, Any],
    *,
    original_volume_slugs: list[str] | None = None,
    front: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return the reading copy of a BookAST. The master passed in is never modified.

    `front` carries the book's facts for the opening pages every reading form shares (see `front_pages`).
    """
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
        nodes, _ = drop_repeated_headings(nodes, str(sec.get("title") or ""))
        rebase_section_heading_levels(nodes)
        for node in nodes:
            if node.get("kind") == "epigraph":
                node["prose"] = is_prose_epigraph(node)
        _mark_opening(nodes)
        sec["display_label"], sec["display_title"] = split_display_title(str(sec.get("title") or ""))
        sec["verse_indent_ch"] = verse_indent_ch(nodes)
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
    doc["front"] = front_pages(doc, front or {})
    return doc


AKSHARA_URL = "https://akshara.ink"
_TIER_SENTENCES = {
    "source_certified": "Read by machine, checked against the photographs by program, and checked by a person.",
    "machine_checked": (
        "Read by machine and checked against the photographs by program; not yet checked by a person, "
        "so it may still hold small errors."
    ),
    "community": (
        "Read by machine and checked against the photographs by program; some passages still wait for a "
        "reader to check them against the scan."
    ),
    "blocked": "Still under verification; check passages against the scan before relying on them.",
}


def front_pages(doc: dict[str, Any], front: dict[str, Any]) -> dict[str, Any]:
    """The pages every reading form opens with: what Akshara is, and where this text came from.

    Paragraphs are lists of (text, link-or-None) runs, so each form can set its own links.
    """
    meta = doc.get("metadata") or {}
    book_id = str(doc.get("book_id") or "")
    book_url = f"{AKSHARA_URL}/books/{book_id}/"
    year = str(meta.get("publication_year") or "")
    scan = dict(front.get("scan") or {})
    archive_id = scan.get("archive_id") or meta.get("archive_id") or ""
    archive_url = scan.get("url") or (f"https://archive.org/details/{archive_id}" if archive_id else "")

    about = [
        [
            (
                "Akshara is a library of India’s public-domain books, set again with care so that anyone may "
                "read, study and reuse them freely. Each book is read from photographs of a printed copy, checked "
                "against those photographs, and published as web pages, EPUB, PDF, plain text and data, with every "
                "page linked to its photograph.",
                None,
            ),
        ],
        [
            (
                "The book itself is in the public domain. This edition is free to copy, share, adapt and reuse "
                "for any purpose, commercial included, as long as you credit Akshara: the transcription and its "
                "setting are licensed under ",
                None,
            ),
            (licence.NAME, licence.URL),
            (". More books, and a way to report an error or help check a page, are at ", None),
            ("akshara.ink", AKSHARA_URL),
            (".", None),
        ],
    ]

    held = scan.get("holding_library")
    copy_of = f"the copy of the {year} edition" if year else "a copy of the book"
    first = [("This text was read from photographs of ", None), (copy_of, None)]
    if held:
        first.append((f" held by {held}", None))
    if archive_id:
        first.append((", made available by the ", None))
        first.append(("Internet Archive", "https://archive.org/"))
        first.append((", without whose care for old books this edition could not exist.", None))
    else:
        first.append((".", None))
    how = []
    if scan.get("scan_date"):
        how.append(f"scanned on {scan['scan_date']}")
    if scan.get("ppi"):
        how.append(f"at {scan['ppi']} pixels to the inch")
    if scan.get("sponsor"):
        how.append(f"with support from {scan['sponsor']}")
    second: list[tuple[str, str | None]] = []
    if how:
        second.append((f"The book was {', '.join(how)}. ", None))
    if archive_url:
        second += [("Turn its pages: ", None), (archive_url.replace("https://", ""), archive_url), (".", None)]
    source = [first]
    if second:
        source.append(second)
    source.append(
        [
            (_TIER_SENTENCES.get(str(doc.get("edition_tier") or ""), _TIER_SENTENCES["community"]) + " ", None),
            ("The numbers in the margin are the pages of the printed book, for citing. This book online: ", None),
            (book_url.replace("https://", "").rstrip("/"), book_url),
            (".", None),
        ]
    )
    if front.get("source_sha256"):
        source.append([(f"Our copy of the scan: SHA-256 {front['source_sha256']}.", None)])

    return {
        "title": str(meta.get("title") or ""),
        "subtitle": str(meta.get("subtitle") or ""),
        "authors": list(meta.get("authors") or []),
        "year": year,
        "imprint": str(meta.get("imprint") or ""),
        "book_url": book_url,
        "archive_url": archive_url,
        "about": about,
        "source": source,
    }


def verse_inner_html(
    line_htmls: list[str],
    *,
    stanza_label: str | None,
    xhtml: bool = False,
    label_class: str = "stanza-no",
    line_class: str = "line",
) -> str:
    """The inside of a stanza, the same in every reading form.

    Each line is its own span so a stylesheet can give wrapped lines a hanging indent; the <br>
    between lines keeps the lines apart where no stylesheet applies (a stylesheet hides it).
    """
    br = "<br/>" if xhtml else "<br>"
    parts: list[str] = []
    if stanza_label:
        parts.append(f'<span class="{label_class}">{html.escape(stanza_label)}</span>')
    parts.extend(f'<span class="{line_class}">{ln}</span>' for ln in line_htmls if ln.strip())
    return f"{br}\n".join(parts)

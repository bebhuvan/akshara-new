"""Deterministic parser and renderer for Akshara's constrained inline tag grammar.

Models emit inline typography using only 6 tags:
  <i>, <b>, <sc>, <sup>, <sub>, <unclear>

This module parses tagged text into NFC plain_text + exact StyleSpan records with zero
LLM offset arithmetic, and renders tagged text safely to HTML/XHTML and Scholarly Markdown.
"""

from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from akshara.core.hashes import nfc_text

TAG_TO_STYLE: dict[str, str] = {
    "i": "italic",
    "em": "italic",
    "b": "bold",
    "strong": "bold",
    "sc": "small_caps",
    "sup": "superscript",
    "sub": "subscript",
    "unclear": "unclear",
}

STYLE_TO_TAG: dict[str, str] = {
    "italic": "i",
    "bold": "b",
    "small_caps": "sc",
    "superscript": "sup",
    "subscript": "sub",
    "unclear": "unclear",
}

_STYLE_RANK: dict[str, int] = {
    "bold": 1,
    "italic": 2,
    "small_caps": 3,
    "superscript": 4,
    "subscript": 5,
    "unclear": 6,
}

_TAG_RANK: dict[str, int] = {STYLE_TO_TAG[k]: v for k, v in _STYLE_RANK.items()}

_TAG_TOKEN_RE = re.compile(r"<(/?)(i|em|b|strong|sc|sup|sub|unclear)\s*>", re.IGNORECASE)
_OPEN_ATTR_SUP_SUB_RE = re.compile(r"<(sup|sub)(?:\s[^>]*)>", re.IGNORECASE)
_TAG_WITH_ATTRS_RE = re.compile(r"<(/?)(i|em|b|strong|sc|sup|sub|unclear)(?:\s[^>]*)?>", re.IGNORECASE)
_HIDDEN_SUP_SUB_RE = re.compile(r"<(?:sup|sub)\b[^>]*display\s*:\s*none[^>]*>", re.IGNORECASE)
_S_SUP_SUB_RE = re.compile(r"<(/?)s-(sup|sub)\s*>", re.IGNORECASE)
_FONT_TAG_RE = re.compile(r"</?font(?:\s[^>]*)?>", re.IGNORECASE)
_DEL_COMBINING_RE = re.compile(r"<del\b[^>]*>\s*[\u0300-\u036f]+\s*</del>", re.IGNORECASE)
_DEL_TAG_RE = re.compile(r"</?del(?:\s[^>]*)?>", re.IGNORECASE)
_OVERLINE_SPAN_RE = re.compile(r"<overline\b[^>]*>([^<]+?)</overline>", re.IGNORECASE)
_UNDERLINE_LETTER_RE = re.compile(r"<u\b[^>]*>\s*([A-Za-z])\s*</u>", re.IGNORECASE)
_UNDERLINE_MULTI_RE = re.compile(r"<u\b[^>]*>([\s\S]*?)</u>", re.IGNORECASE)
_HTML_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_SMALL_CAPS_SPAN_RE = re.compile(r"<span\b[^>]*(?:small[-_ ]?caps|\bsc\b)[^>]*>([\s\S]*?)</span>", re.IGNORECASE)
_BARE_SPAN_TAG_RE = re.compile(r"</?span(?:\s[^>]*)?>", re.IGNORECASE)
_MATH_MFRAC_MN_RE = re.compile(
    r"(?:<math\b[^>]*>\s*)?<mfrac\b[^>]*>\s*<(?:mn|num)>\s*([^<]+?)\s*</(?:mn|num)>\s*"
    r"<(?:mn|den)>\s*([^<]+?)\s*</(?:mn|den)>\s*</mfrac>(?:\s*</math>)?",
    re.IGNORECASE,
)
_FORMULA_FRAC_RE = re.compile(
    r"<(?:formula|math)\b[^>]*>\s*\\frac\s*(?:\{\s*(\d+)\s*\}\s*\{\s*(\d+)\s*\}|(\d+)\s+(\d+))\s*</(?:formula|math)\s*>",
    re.IGNORECASE,
)
_SPELLED_FRAC_TAG_RE = re.compile(
    r"<(?:(?:one|two|three|four|five|six|seven|eight|nine|ten)[a-z-]*|frac|fraction|tfrac|mfrac|math|formula|fr)\b[^>]*>"
    r"\s*(\d+)\s*([/\u2044\u2215])\s*(\d+)\s*</(?:[a-z-]+)\s*>",
    re.IGNORECASE,
)
_ADJ_TFRAC_PAIR_RE = re.compile(
    r"(?<!frac>)(?<!mfrac>)(?<!tfrac>)<(?:tfrac|mfrac)\b[^>]*>\s*(\d+)\s*</(?:tfrac|mfrac)>\s*"
    r"(?:<(?:tfrac|mfrac|sub)\b[^>]*>\s*(\d+)\s*</(?:tfrac|mfrac|sub)>|(\d+)(?!\s*<))(?!\s*<(?:tfrac|mfrac|sub)\b)",
    re.IGNORECASE,
)
_AMBIGUOUS_FRAC_CHAIN_RE = re.compile(
    r"(?:<(?:tfrac|mfrac)\b[^>]*>\s*\d+\s*</(?:tfrac|mfrac)>\s*){2,}",
    re.IGNORECASE,
)
_FRAC_WRAPPER_TIGHT_RE = re.compile(
    r"(?<=\d)<(?:frac|fraction|tfrac|mfrac|math|formula|fr)\b[^>]*>(?=\s*(?:\d|<sup\b|<unclear>))",
    re.IGNORECASE,
)
_FRAC_WRAPPER_TAG_RE = re.compile(
    r"</?(?:frac|fraction|tfrac|mfrac|math|formula|fr)(?:\s[^>]*)?>",
    re.IGNORECASE,
)
_STACKED_SUP_SUB_FRAC_RE = re.compile(
    r"<sup\b[^>]*>\s*(\d+)\s*</sup\s*>\s*<sub\b[^>]*>\s*(\d+)\s*</sub\s*>",
    re.IGNORECASE,
)
_MIXED_FRAC_TIGHT_RE = re.compile(
    r"(\d+)<sup\b[^>]*>\s*(\d+)\s*</sup\s*>(?=\s*[/\u2044\u2215]\s*(?:<sub\b[^>]*>\s*)?(\d+))",
    re.IGNORECASE,
)
_MEASUREMENT_UNIT_AFTER_RE = re.compile(
    r"^\s*[/\u2044\u2215]\s*(?:<sub\b[^>]*>\s*\d+\s*</sub\s*>|\d+)"
    r"\s*(?:%|per\s*cent|lakhs?|crores?|miles?|yards?|feet|foot|ft\.?|inches?|in\.?|cubical|sq\.?|square|acres?|bighas?|"
    r"lbs?\.?|oz\.?|tons?|cwts?\.?|maunds?|mds?\.?|seers?|tolas?|grains?|gallons?|bushels?|fanams?|rupees?|rs\.?|"
    r"annas?|pies?|shillings?|pence|pagodas?|candies?|cawnies?|gunthas?|hours?|days?|months?|years?)\b",
    re.IGNORECASE,
)
_FUSED_ABBREV_CALLOUT_SUP_RE = re.compile(
    r"(?<=[A-Za-z])<sup\b[^>]*>\s*([A-Za-z]{1,4})\s*(\d{1,2})\s*</sup\s*>",
    re.IGNORECASE,
)
_MARKUP_ANGLE_ENT_RE = re.compile(r"&(?:lt|gt|#0*60|#0*62|#x0*3c|#x0*3e);", re.IGNORECASE)
_LITERAL_TAG_LOOKALIKE_RE = re.compile(r"<(?=[a-zA-Z/!?])")
_INLINE_PLACEHOLDER_TOKEN_RE = re.compile(r"(\[\[[A-Z]+:[^\]]*\]\])")
_RTL_RUN_RE = re.compile(
    r"[\u0590-\u05FF\u0600-\u06FF\u0750-\u077F\uFB1D-\uFDFF\uFE70-\uFEFF]"
    r"(?:[\u0590-\u05FF\u0600-\u06FF\u0750-\u077F\uFB1D-\uFDFF\uFE70-\uFEFF\u0300-\u036F\s\-]*[\u0590-\u05FF\u0600-\u06FF\u0750-\u077F\uFB1D-\uFDFF\uFE70-\uFEFF])?"
)


@dataclass(frozen=True, slots=True)
class StyleSpan:
    style: str
    start: int
    end: int
    text: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "style": self.style,
            "start": self.start,
            "end": self.end,
            "text": self.text,
        }


def _coalesce_adjacent_style_spans(plain_text: str, ordered_spans: list[StyleSpan]) -> list[StyleSpan]:
    """Coalesce adjacent or whitespace-separated spans of the same inline style (`i`, `b`, `sc`)
    when merging does not cross any span of another style.
    """
    if len(ordered_spans) < 2:
        return ordered_spans
    coalesce_styles = ("bold", "italic", "small_caps")
    by_style: dict[str, list[StyleSpan]] = {}
    fixed: list[StyleSpan] = []
    for sp in ordered_spans:
        if sp.style in coalesce_styles:
            by_style.setdefault(sp.style, []).append(sp)
        else:
            fixed.append(sp)

    merged_by_style: dict[str, list[StyleSpan]] = {}
    for style in coalesce_styles:
        sps = sorted(by_style.get(style, []), key=lambda s: (s.start, s.end))
        if len(sps) < 2:
            if sps:
                merged_by_style[style] = sps
            continue
        other_spans = [
            *fixed,
            *[s for st in coalesce_styles if st != style for s in merged_by_style.get(st, by_style.get(st, []))],
        ]
        out_style: list[StyleSpan] = []
        cur = sps[0]
        for nxt in sps[1:]:
            can_merge = nxt.start <= cur.end or (
                nxt.start > cur.end and plain_text[cur.end : nxt.start].strip(" \t\n") == ""
            )
            new_end = max(cur.end, nxt.end)
            crosses = any(
                (cur.start < o.start < new_end < o.end) or (o.start < cur.start < o.end < new_end) for o in other_spans
            )
            if can_merge and not crosses:
                cur = StyleSpan(
                    style=style,
                    start=cur.start,
                    end=new_end,
                    text=plain_text[cur.start : new_end],
                )
            else:
                out_style.append(cur)
                cur = nxt
        out_style.append(cur)
        merged_by_style[style] = out_style

    combined = [*fixed, *[s for st in coalesce_styles for s in merged_by_style.get(st, [])]]
    return sorted(
        combined,
        key=lambda s: (s.start, -(s.end - s.start), _STYLE_RANK.get(s.style, 99)),
    )


def _sub_formula_frac(match: re.Match[str]) -> str:
    num = match.group(1) or match.group(3) or ""
    den = match.group(2) or match.group(4) or ""
    return f"<sup>{num}</sup>\u2044<sub>{den}</sub>"


def _unescape_markup_angles(seg: str) -> str:
    if "&" not in seg:
        return seg
    return _MARKUP_ANGLE_ENT_RE.sub(lambda m: html.unescape(m.group(0)), seg)


def _escape_literal_tag_lookalikes(seg: str) -> str:
    if "<" not in seg:
        return seg
    return _LITERAL_TAG_LOOKALIKE_RE.sub("&lt;", seg)


def _sub_adj_tfrac_pair(match: re.Match[str]) -> str:
    num_s = match.group(1)
    den_s = match.group(2) or match.group(3) or "0"
    if int(num_s) <= 0 or int(num_s) >= int(den_s):
        return match.group(0)
    return f"<sup>{num_s}</sup>\u2044<sub>{den_s}</sub>"


def _separate_mixed_fractions_tight(text: str) -> str:
    """Insert a space between an integer and a tight fraction (`72<sup>1</sup>/<sub>2</sub>` -> `72 <sup>1</sup>/<sub>2</sub>`),
    while leaving structurally unambiguous dual-dated years (`16<sup>89</sup>/<sub>90</sub>`, `135<sup>0</sup>/<sub>1</sub>`) unsplit.
    """

    def _repl(m: re.Match[str]) -> str:
        whole_s, num_s, den_s = m.group(1), m.group(2), m.group(3)
        after = text[m.end() : m.end() + 48]
        if not _MEASUREMENT_UNIT_AFTER_RE.match(after):
            num_i, den_i = int(num_s), int(den_s)
            if (
                len(whole_s) == 2
                and 14 <= int(whole_s) <= 19
                and len(num_s) == 2
                and len(den_s) == 2
                and (den_i == num_i + 1 or (num_s == "99" and den_s == "00"))
            ):
                return m.group(0)
            if (
                len(whole_s) == 3
                and whole_s[0] == "1"
                and len(num_s) == 1
                and len(den_s) == 1
                and (den_i == num_i + 1 or (num_s == "9" and den_s == "0"))
            ) and (
                (num_s, den_s) in {("0", "1"), ("9", "0")}
                or (num_i, den_i)
                in {
                    (4, 5),
                    (5, 6),
                    (6, 7),
                    (7, 8),
                    (8, 9),
                }
            ):
                return m.group(0)
        return f"{whole_s} <sup>{num_s}</sup>"

    return _MIXED_FRAC_TIGHT_RE.sub(_repl, text)


def _sanitize_attributed_sup_sub(text: str) -> str:
    """Keep `<sup ...>` / `<sub ...>` only when closed nearby; drop unclosed CSS-attributed tags so they never run to block end."""

    def _repl(match: re.Match[str]) -> str:
        tag = match.group(1).lower()
        ahead = text[match.end() : match.end() + 40]
        close_m = re.search(rf"</{tag}(?:\s[^>]*)?>", ahead, re.IGNORECASE)
        if close_m and not re.search(r"<(?:sup|sub)\b", ahead[: close_m.start()], re.IGNORECASE):
            return f"<{tag}>"
        return " "

    return _OPEN_ATTR_SUP_SUB_RE.sub(_repl, text)


def parse_tagged_text(raw_text: str) -> tuple[str, str, list[StyleSpan]]:
    """Return (canonical_tagged_text, plain_text, style_spans) in Unicode NFC."""
    source = nfc_text(raw_text or "")
    if "<" in source:
        source = _HTML_BR_RE.sub("\n", source)
        source = _SMALL_CAPS_SPAN_RE.sub(r"<sc>\1</sc>", source)
        source = _BARE_SPAN_TAG_RE.sub("", source)
        source = _FONT_TAG_RE.sub("", source)
        source = _HIDDEN_SUP_SUB_RE.sub("", source)
        source = _S_SUP_SUB_RE.sub(r"<\1\2>", source)
        source = _DEL_COMBINING_RE.sub("", source)
        source = _DEL_TAG_RE.sub("", source)
        source = _OVERLINE_SPAN_RE.sub(
            lambda m: unicodedata.normalize(
                "NFC", "".join(f"{ch}\u0304" if ch.isalpha() else ch for ch in m.group(1).strip())
            ),
            source,
        )
        source = _UNDERLINE_LETTER_RE.sub(lambda m: unicodedata.normalize("NFC", f"{m.group(1)}\u0331"), source)
        source = _UNDERLINE_MULTI_RE.sub(r"<i>\1</i>", source)
        source = _MATH_MFRAC_MN_RE.sub("<sup>\\1</sup>\u2044<sub>\\2</sub>", source)
        source = _FORMULA_FRAC_RE.sub(_sub_formula_frac, source)
        source = _SPELLED_FRAC_TAG_RE.sub(r"<sup>\1</sup>\2<sub>\3</sub>", source)
        source = _ADJ_TFRAC_PAIR_RE.sub(_sub_adj_tfrac_pair, source)
        source = _AMBIGUOUS_FRAC_CHAIN_RE.sub(
            lambda m: " <unclear>" + " ".join(re.findall(r"\d+", m.group(0))) + "</unclear> ",
            source,
        )
        source = _FRAC_WRAPPER_TIGHT_RE.sub(" ", source)
        source = _FRAC_WRAPPER_TAG_RE.sub("", source)
        source = _sanitize_attributed_sup_sub(source)
        source = _TAG_WITH_ATTRS_RE.sub(r"<\1\2>", source)
        source = _STACKED_SUP_SUB_FRAC_RE.sub("<sup>\\1</sup>\u2044<sub>\\2</sub>", source)
        source = _separate_mixed_fractions_tight(source)
        source = _FUSED_ABBREV_CALLOUT_SUP_RE.sub(r"<sup>\1</sup><sup>\2</sup>", source)
    plain_parts: list[str] = []
    open_stack: list[tuple[str, int]] = []
    raw_spans: list[tuple[str, int, int]] = []

    cursor = 0
    plain_len = 0
    for match in _TAG_TOKEN_RE.finditer(source):
        literal = _unescape_markup_angles(source[cursor : match.start()])
        if literal:
            plain_parts.append(literal)
            plain_len += len(literal)
        is_closing = bool(match.group(1))
        raw_tag = match.group(2).lower()
        style = TAG_TO_STYLE[raw_tag]
        if not is_closing:
            open_stack.append((style, plain_len))
        else:
            # Match most recent opening of the same style; ignore stray unmatched closing tags safely
            for idx in range(len(open_stack) - 1, -1, -1):
                if open_stack[idx][0] == style:
                    _, start_pos = open_stack.pop(idx)
                    if plain_len > start_pos:
                        raw_spans.append((style, start_pos, plain_len))
                    break
        cursor = match.end()

    tail = _unescape_markup_angles(source[cursor:])
    if tail:
        plain_parts.append(tail)
        plain_len += len(tail)

    while open_stack:
        style, start_pos = open_stack.pop()
        if plain_len > start_pos:
            raw_spans.append((style, start_pos, plain_len))

    raw_plain = "".join(plain_parts)
    plain_text = unicodedata.normalize("NFC", raw_plain)
    if plain_text == raw_plain:
        spans = [StyleSpan(style=st, start=s, end=e, text=plain_text[s:e]) for st, s, e in raw_spans]
    else:
        pos_map = [len(unicodedata.normalize("NFC", raw_plain[:k])) for k in range(len(raw_plain) + 1)]
        spans = [
            StyleSpan(style=st, start=pos_map[s], end=pos_map[e], text=plain_text[pos_map[s] : pos_map[e]])
            for st, s, e in raw_spans
            if pos_map[e] > pos_map[s]
        ]

    # Deduplicate identical (style, start, end) intervals, sort outer-first, and coalesce adjacent same-style spans
    unique_spans = {(s.style, s.start, s.end): s for s in spans}
    ordered_spans = sorted(
        unique_spans.values(),
        key=lambda s: (s.start, -(s.end - s.start), _STYLE_RANK.get(s.style, 99)),
    )
    ordered_spans = _coalesce_adjacent_style_spans(plain_text, ordered_spans)
    canonical_tagged = serialize_tagged_text(plain_text, [s.to_dict() for s in ordered_spans])
    return canonical_tagged, plain_text, ordered_spans


def serialize_tagged_text(plain_text: str, spans: list[dict[str, Any]]) -> str:
    """Reconstruct canonical balanced tagged text from plain_text and non-crossing style_spans."""
    text = nfc_text(plain_text)
    if not spans:
        return _escape_literal_tag_lookalikes(text)
    opens: dict[int, list[tuple[int, int, str]]] = {}
    closes: dict[int, list[tuple[int, int, str]]] = {}
    valid: list[tuple[int, int, str]] = []
    seen_exact: set[tuple[int, int, str]] = set()
    for item in spans:
        style = str(item.get("style") or "")
        tag = STYLE_TO_TAG.get(style)
        if not tag:
            continue
        start = max(0, min(len(text), int(item.get("start") or 0)))
        end = max(0, min(len(text), int(item.get("end") or 0)))
        if end <= start or (start, end, tag) in seen_exact:
            continue
        # Avoid crossing existing intervals
        if any((start < v_start < end < v_end) or (v_start < start < v_end < end) for v_start, v_end, _ in valid):
            continue
        seen_exact.add((start, end, tag))
        valid.append((start, end, tag))
        rank = _TAG_RANK.get(tag, 99)
        opens.setdefault(start, []).append((-(end - start), rank, tag))
        closes.setdefault(end, []).append(((end - start), -rank, tag))

    boundaries = sorted({0, len(text), *opens.keys(), *closes.keys()})
    out: list[str] = []
    for b_idx, pos in enumerate(boundaries):
        if pos in closes:
            for _, _, tag in sorted(closes[pos]):
                out.append(f"</{tag}>")
        if pos in opens:
            for _, _, tag in sorted(opens[pos]):
                out.append(f"<{tag}>")
        if b_idx + 1 < len(boundaries):
            nxt_pos = boundaries[b_idx + 1]
            if nxt_pos > pos:
                out.append(_escape_literal_tag_lookalikes(text[pos:nxt_pos]))
    return "".join(out)


def _escape_html_with_bidi(segment: str) -> str:
    """Escape HTML text while isolating Perso-Arabic and Hebrew runs in `<bdi dir="rtl">` (D76),
    never touching internal `[[TOKEN:...]]` placeholders needed by downstream Web/Hugo resolvers.
    """
    if not segment:
        return ""
    if not _RTL_RUN_RE.search(segment):
        return html.escape(segment, quote=False)
    out: list[str] = []
    for idx, part in enumerate(_INLINE_PLACEHOLDER_TOKEN_RE.split(segment)):
        if not part:
            continue
        if idx % 2 == 1:
            out.append(html.escape(part, quote=False))
            continue
        pos = 0
        for m in _RTL_RUN_RE.finditer(part):
            if m.start() > pos:
                out.append(html.escape(part[pos : m.start()], quote=False))
            out.append(f'<bdi dir="rtl">{html.escape(m.group(0), quote=False)}</bdi>')
            pos = m.end()
        if pos < len(part):
            out.append(html.escape(part[pos:], quote=False))
    return "".join(out)


def _is_all_caps_small_caps_segment(seg: str) -> bool:
    clean = _INLINE_PLACEHOLDER_TOKEN_RE.sub("", seg)
    alphas = [ch for ch in clean if ch.isalpha()]
    return bool(alphas) and all(ch.isupper() for ch in alphas)


def render_tagged_to_html(tagged_text: str, *, xhtml: bool = False) -> str:
    """Render canonical tagged text to safe, escaped HTML/XHTML with all-small-caps & RTL bidi parity."""
    _ = xhtml
    _, plain, spans = parse_tagged_text(tagged_text)
    if not spans:
        return _escape_html_with_bidi(plain)

    opens: dict[int, list[tuple[int, int, str]]] = {}
    closes: dict[int, list[tuple[int, int, str]]] = {}
    for span in spans:
        rank = _STYLE_RANK.get(span.style, 99)
        eff_style = span.style
        if span.style == "small_caps" and _is_all_caps_small_caps_segment(plain[span.start : span.end]):
            eff_style = "small_caps_all"
        opens.setdefault(span.start, []).append((-(span.end - span.start), rank, eff_style))
        closes.setdefault(span.end, []).append(((span.end - span.start), -rank, eff_style))

    def _open_html(style: str) -> str:
        if style == "italic":
            return "<em>"
        if style == "bold":
            return "<strong>"
        if style == "small_caps":
            return '<span class="sc">'
        if style == "small_caps_all":
            return '<span class="sca">'
        if style == "superscript":
            return "<sup>"
        if style == "subscript":
            return "<sub>"
        if style == "unclear":
            return '<span class="unclear" title="Uncertain reading in source scan">'
        return ""

    def _close_html(style: str) -> str:
        if style == "italic":
            return "</em>"
        if style == "bold":
            return "</strong>"
        if style in {"small_caps", "small_caps_all", "unclear"}:
            return "</span>"
        if style == "superscript":
            return "</sup>"
        if style == "subscript":
            return "</sub>"
        return ""

    boundaries = sorted({0, len(plain), *opens.keys(), *closes.keys()})
    out: list[str] = []
    for b_idx, pos in enumerate(boundaries):
        if pos in closes:
            for _, _, style in sorted(closes[pos]):
                out.append(_close_html(style))
        if pos in opens:
            for _, _, style in sorted(opens[pos]):
                out.append(_open_html(style))
        if b_idx + 1 < len(boundaries):
            nxt_pos = boundaries[b_idx + 1]
            if nxt_pos > pos:
                out.append(_escape_html_with_bidi(plain[pos:nxt_pos]))
    return "".join(out)


def render_tagged_to_tei(tagged_text: str) -> str:
    """Render canonical tagged text to strictly well-nested TEI P5 XML inline elements."""
    _, plain, spans = parse_tagged_text(tagged_text)
    if not spans:
        return html.escape(plain, quote=False)

    opens: dict[int, list[tuple[int, int, str]]] = {}
    closes: dict[int, list[tuple[int, int, str]]] = {}
    for span in spans:
        rank = _STYLE_RANK.get(span.style, 99)
        opens.setdefault(span.start, []).append((-(span.end - span.start), rank, span.style))
        closes.setdefault(span.end, []).append(((span.end - span.start), -rank, span.style))

    def _open_tei(style: str) -> str:
        if style == "italic":
            return '<hi rend="italic">'
        if style == "bold":
            return '<hi rend="bold">'
        if style == "small_caps":
            return '<hi rend="smallcaps">'
        if style == "superscript":
            return '<hi rend="sup">'
        if style == "subscript":
            return '<hi rend="sub">'
        if style == "unclear":
            return "<unclear>"
        return ""

    def _close_tei(style: str) -> str:
        if style in {"italic", "bold", "small_caps", "superscript", "subscript"}:
            return "</hi>"
        if style == "unclear":
            return "</unclear>"
        return ""

    out: list[str] = []
    for pos in range(len(plain) + 1):
        if pos in closes:
            for _, _, style in sorted(closes[pos]):
                out.append(_close_tei(style))
        if pos in opens:
            for _, _, style in sorted(opens[pos]):
                out.append(_open_tei(style))
        if pos < len(plain):
            out.append(html.escape(plain[pos], quote=False))
    return "".join(out)


def _is_cm_punct(ch: str) -> bool:
    return unicodedata.category(ch).startswith(("P", "S"))


def _can_use_cm_asterisks(plain: str, start: int, end: int) -> bool:
    """Verify CommonMark §6.2 left-flanking & right-flanking delimiter rules for `*` / `**`."""
    seg = plain[start:end]
    if not seg or "*" in seg or "\n\n" in seg:
        return False
    first_c, last_c = seg[0], seg[-1]
    if first_c.isspace() or last_c.isspace():
        return False
    prev_c = plain[start - 1] if start > 0 else " "
    next_c = plain[end] if end < len(plain) else " "
    left_ok = (not _is_cm_punct(first_c)) or prev_c.isspace() or _is_cm_punct(prev_c)
    right_ok = (not _is_cm_punct(last_c)) or next_c.isspace() or _is_cm_punct(next_c)
    return left_ok and right_ok


def note_breaks_html(rendered: str) -> str:
    """A note's rendered HTML with its printed breaks shown (D72): a blank line in a note's tagged text is a
    new paragraph of that note, a single newline a verse or list line."""
    return rendered.replace("\n\n", '<br class="fn-para">').replace("\n", "<br>")


_MD_OPEN_DELIMS: dict[str, str] = {
    "italic": "*",
    "italic_html": "<em>",
    "bold": "**",
    "bold_html": "<strong>",
    "small_caps": '<span class="sc">',
    "superscript": "<sup>",
    "subscript": "<sub>",
    "unclear": "[?",
}

_MD_CLOSE_DELIMS: dict[str, str] = {
    "italic": "*",
    "italic_html": "</em>",
    "bold": "**",
    "bold_html": "</strong>",
    "small_caps": "</span>",
    "superscript": "</sup>",
    "subscript": "</sub>",
    "unclear": "?]",
}

_MD_TRIM_STYLES = frozenset({"italic", "bold", "small_caps", "superscript", "subscript"})


def _trim_markdown_spans(plain: str, spans: list[StyleSpan]) -> list[tuple[int, int, str]]:
    trimmed: list[tuple[int, int, str]] = []
    for span in spans:
        s_start, s_end = span.start, span.end
        if span.style in _MD_TRIM_STYLES:
            while s_start < s_end and plain[s_start].isspace():
                s_start += 1
            while s_end > s_start and plain[s_end - 1].isspace():
                s_end -= 1
            if s_end <= s_start:
                continue
        trimmed.append((s_start, s_end, span.style))
    return trimmed


def render_tagged_to_markdown(tagged_text: str) -> str:
    """Render canonical tagged text to scholarly Markdown (falling back to `<em>`/`<strong>` on CommonMark flanking edge cases)."""
    _, plain, spans = parse_tagged_text(tagged_text)
    if not spans:
        return _escape_literal_tag_lookalikes(plain)

    trimmed = _trim_markdown_spans(plain, spans)
    emph_opens = {s for s, _, st in trimmed if st in {"italic", "bold"}}
    emph_closes = {e for _, e, st in trimmed if st in {"italic", "bold"}}

    opens: dict[int, list[tuple[int, int, str]]] = {}
    closes: dict[int, list[tuple[int, int, str]]] = {}
    for s_start, s_end, style in trimmed:
        rank = _STYLE_RANK.get(style, 99)
        eff_style = style
        if style in {"italic", "bold"}:
            adjacent_emph = (s_start in emph_closes) or (s_end in emph_opens)
            if adjacent_emph or not _can_use_cm_asterisks(plain, s_start, s_end):
                eff_style = f"{style}_html"
        opens.setdefault(s_start, []).append((-(s_end - s_start), rank, eff_style))
        closes.setdefault(s_end, []).append(((s_end - s_start), -rank, eff_style))

    out: list[str] = []
    for pos in range(len(plain) + 1):
        if pos in closes:
            for _, _, style in sorted(closes[pos]):
                delim = _MD_CLOSE_DELIMS.get(style)
                if delim:
                    out.append(delim)
        if pos in opens:
            for _, _, style in sorted(opens[pos]):
                delim = _MD_OPEN_DELIMS.get(style)
                if delim:
                    out.append(delim)
        if pos < len(plain):
            ch = plain[pos]
            if ch == "<" and pos + 1 < len(plain) and (plain[pos + 1].isalpha() or plain[pos + 1] in "/!?"):
                out.append("&lt;")
            else:
                out.append(ch)
    return "".join(out)


_ORDINAL_SUP_SUFFIXES = frozenset(
    {
        "st",
        "nd",
        "rd",
        "th",
        "d",
        "o",
        "er",
        "ers",
        "re",
        "res",
        "ère",
        "ères",
        "ere",
        "eres",
        "e",
        "es",
        "me",
        "mes",
        "eme",
        "emes",
        "ème",
        "èmes",
        "to",
        "vo",
        "mo",
    }
)
_ABBREV_SUP_PAIRS: dict[str, frozenset[str]] = {
    "f": frozenset({"o", "os"}),
    "ff": frozenset({"o", "os"}),
    "r": frozenset({"o"}),
    "v": frozenset({"o"}),
    "n": frozenset({"o", "os"}),
    "m": frozenset({"me", "lle", "gr", "r"}),
    "mme": frozenset({"s"}),
    "mlle": frozenset({"s"}),
    "s": frozenset({"r", "te"}),
    "st": frozenset({"e"}),
    "dr": frozenset({"r", "s"}),
    "cie": frozenset({"ie"}),
}


def _is_non_callout_superscript(plain_text: str, span_start: int, span_end: int, cleaned: str) -> bool:
    """Return True when a `<sup>...</sup>` span is a mathematical fraction numerator, ordinal/format suffix,
    archival shelfmark series (`DD<sup>i</sup>`), or bibliographic/honorific abbreviation (`f<sup>o</sup>`, `N<sup>o</sup>`).
    """
    after = plain_text[span_end:].lstrip(" ")
    if after.startswith(("/", "\u2044", "\u2215")):
        return True
    before = plain_text[:span_start]
    low = cleaned.lower().rstrip(".")
    if low in _ORDINAL_SUP_SUFFIXES and before and before[-1].isdigit():
        return True
    # Archival portfolio / shelfmark series superscripts directly attached to 2+ uppercase register letters (`DD<sup>i</sup>`)
    if re.search(r"[A-Z]{2,}$", before) and re.fullmatch(r"[ivx]{1,4}", cleaned):
        return True
    # French/Latin manuscript & honorific abbreviations (`f<sup>o</sup>`, `r<sup>o</sup>`, `v<sup>o</sup>`, `N<sup>o</sup>`, `M<sup>me</sup>`)
    m_stem = re.search(r"(?:^|[\s(\[«\"'“‘])([A-Za-z]{1,4})$", before)
    if m_stem and low in _ABBREV_SUP_PAIRS.get(m_stem.group(1).lower(), frozenset()):
        return True
    # Inter-word precedence numerals (`Iohn <sup>2</sup> ffowler ... Iohn <sup>10</sup> Stoughton`)
    return bool(
        cleaned.isdigit()
        and span_start > 0
        and span_end < len(plain_text)
        and plain_text[span_start - 1] in " \t"
        and plain_text[span_end : span_end + 1] in " \t"
        and len(re.findall(r" \d{1,2} [A-Z]", plain_text)) >= 5
    )


_COMPOUND_CALLOUT_SUP_RE = re.compile(r"^(?:\d{1,3}|[*†‡§‖¶]+|[a-zA-Z])(?:\s*,\s*(?:\d{1,3}|[*†‡§‖¶]+|[a-zA-Z]))+$")


def extract_inline_markers(tagged_text: str) -> list[str]:
    """Extract footnote callout markers wrapped in <sup>...</sup> inside a block,
    excluding mathematical vulgar fraction numerators (`43<sup>4</sup>⁄₁₀`), numeric ordinals (`2<sup>d</sup>`),
    archival register series (`DD<sup>i</sup>`), and manuscript abbreviations (`f<sup>o</sup>`).
    """
    _, plain_text, spans = parse_tagged_text(tagged_text)
    markers: list[str] = []
    for span in spans:
        if span.style == "superscript":
            cleaned = span.text.strip().strip("()[]")
            if not cleaned or _is_non_callout_superscript(plain_text, span.start, span.end, cleaned):
                continue
            if _COMPOUND_CALLOUT_SUP_RE.match(cleaned):
                markers.extend(part.strip() for part in cleaned.split(",") if part.strip())
            else:
                markers.append(cleaned)
    return markers


def strip_footnote_callouts_plain(tagged_text: str, *, keep_marked_letters: bool = False) -> str:
    """Return plain_text with inline `<sup>` footnote callouts stripped cleanly so numbers
    like `4,520<sup>1</sup>` become `4,520` instead of fusing into `4,5201`, while preserving
    vulgar fraction numerators (`<sup>1</sup>/<sub>16</sub>`), ordinals (`2<sup>nd</sup>`), and shelfmarks (`DD<sup>i</sup>`).
    """
    _, plain_text, spans = parse_tagged_text(tagged_text)
    if not spans:
        return plain_text

    drop_ranges: list[tuple[int, int]] = []
    for span in spans:
        if span.style != "superscript":
            continue
        cleaned = span.text.strip().strip("()[]")
        if not cleaned or _is_non_callout_superscript(plain_text, span.start, span.end, cleaned):
            continue
        if (
            keep_marked_letters
            and len(cleaned) >= 2
            and any(ord(ch) > 127 and unicodedata.category(ch)[0] in {"L", "M"} for ch in cleaned)
        ):
            continue
        drop_ranges.append((span.start, span.end))

    if not drop_ranges:
        return plain_text

    out: list[str] = []
    cursor = 0
    for start, end in sorted(drop_ranges):
        if start > cursor:
            out.append(plain_text[cursor:start])
        # Preserve word separation if callout sat directly between two word/digit characters
        if start > 0 and end < len(plain_text) and plain_text[start - 1].isalnum() and plain_text[end].isalnum():
            out.append(" ")
        cursor = max(cursor, end)
    if cursor < len(plain_text):
        out.append(plain_text[cursor:])
    return re.sub(r"[ \t]{2,}", " ", "".join(out)).strip()


def split_tagged_lines(tagged_text: str) -> list[str]:
    """Split canonical tagged text on newlines while reopening overlapping inline styles on each line."""
    canonical, plain, spans = parse_tagged_text(tagged_text)
    if "\n" not in plain:
        return [canonical]
    lines_out: list[str] = []
    cursor = 0
    for raw_line in plain.split("\n"):
        line_start = cursor
        line_end = line_start + len(raw_line)
        cursor = line_end + 1
        if not raw_line:
            lines_out.append("")
            continue
        clipped = [
            {
                "style": sp.style,
                "start": max(0, sp.start - line_start),
                "end": min(len(raw_line), sp.end - line_start),
            }
            for sp in spans
            if sp.end > line_start and sp.start < line_end
        ]
        lines_out.append(serialize_tagged_text(raw_line, clipped))
    return lines_out

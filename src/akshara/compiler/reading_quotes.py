"""Curly quotation conversion and 18th/19th-century running marginal quote healing (`F2.4`).

Extracted into a focused companion module so `reading_edition.py` stays well below 900 lines (`D92`).
"""

from __future__ import annotations

import re

_PROTECTED_RE = re.compile(r"(\[\[[A-Z]+:[^\]]*\]\]|<[^>]+>)")
_LAT_MIN_PRIME_RE = re.compile(r"\d°\s*\d+(?:\.\d+)?$")
_LAT_SEC_PRIME_RE = re.compile(r"\d°\s*\d+(?:\.\d+)?['’]\s*\d+(?:\.\d+)?$")
_CLOSING_QUOTE_AFTER = set(".,;:!?)]}—–")
_ELISIONS = frozenset(
    [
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
    ]
)
_OPENING_CONTEXT = set(" \t\n([{—–‘“/") | {""}

_HYPHEN_KEEP_PREFIXES = frozenset(
    {"twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety", "self", "well", "half", "ill", "non"}
)
_HYPHEN_KEEP_SUFFIXES = frozenset({"minded", "hearted", "looking", "born", "speaking", "book", "books"})
_HYPHEN_SOLID_EXCEPTIONS = frozenset({"reform", "reformed", "reforming", "cooperate", "cooperation"})

_MARGIN_QUOTE_TEAR_RE = re.compile(
    r"([A-Za-zÀ-ɏḀ-ỿſ]{2,})-(\s*“)(?=[a-zà-ɏḁ-ỿſ]{2,})(?![A-Za-zÀ-ɏḀ-ỿſ]*[,.;:!?]?[”\"])"
)
_TRAILING_TAGS_OR_TOKENS_RE = re.compile(r"(?:</?(?:i|b|sc|sup|sub|unclear)>|\[\[[A-Z]+:[^\]]*\]\])+$")
_LEADING_INLINE_OPEN_TAG_RE = re.compile(r"^(?:<(?:i|b|sc)>)+")


def curl_straight_quotes(tagged_text: str) -> tuple[str, int]:
    """Turn the straight ' and " a reader sometimes emits into the printer's curly marks."""
    if not tagged_text or ("'" not in tagged_text and '"' not in tagged_text):
        return tagged_text, 0
    parts = _PROTECTED_RE.split(tagged_text)
    out: list[str] = []
    prev, plain_before, changes = "", "", 0
    double_stack: list[bool] = [False]
    single_stack: list[bool] = [False]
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
                next_ns, after = tail.lstrip(" \t\n")[:1], tail[:1]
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
                            chars[i], single_stack[-1] = "’", False
                        else:
                            chars[i], single_stack[-1] = "‘", True
                    else:
                        chars[i], single_stack[-1] = "’", False
                    changes += 1
                else:
                    if _LAT_SEC_PRIME_RE.search(plain_before):
                        plain_before += ch
                        continue
                    is_spaced_close = before in " \t\n" and (
                        after == "" or next_ns in _CLOSING_QUOTE_AFTER or (after in " \t\n" and double_stack[-1])
                    )
                    if before not in _OPENING_CONTEXT or is_spaced_close:
                        chars[i], double_stack[-1] = "”", False
                    else:
                        chars[i], double_stack[-1] = "“", True
                    changes += 1
            plain_before += chars[i]
        new = "".join(chars)
        out.append(new)
        if new:
            prev = new[-1]
    return "".join(out), changes


def heal_running_quotes(tagged_text: str) -> tuple[str, int]:
    """Heal mid-word hyphen-quote tears and mid-sentence running marginal `“` without touching Oxford quotes."""
    if not tagged_text or "“" not in tagged_text:
        return tagged_text, 0

    orig_open_q, orig_close_q = tagged_text.count("“"), tagged_text.count("”")
    changes = 0

    def _heal_tear(m: re.Match[str]) -> str:
        nonlocal changes
        w1 = m.group(1)
        m_w2 = re.match(r"[a-zà-ɏḁ-ỿſ]+", tagged_text[m.end() :])
        w2 = m_w2.group(0) if m_w2 else ""
        changes += 1
        low1, low2 = w1.lower().replace("ſ", "s"), w2.lower().replace("ſ", "s")
        if f"{low1}{low2}" not in _HYPHEN_SOLID_EXCEPTIONS and (
            low1 in _HYPHEN_KEEP_PREFIXES or low2 in _HYPHEN_KEEP_SUFFIXES
        ):
            return f"{w1}-"
        return w1

    out = _MARGIN_QUOTE_TEAR_RE.sub(_heal_tear, tagged_text)

    if (
        (orig_open_q - orig_close_q) >= 2
        and orig_open_q >= 3
        and (orig_open_q >= orig_close_q * 2 or (orig_open_q - orig_close_q) >= 5)
    ):
        chars_out: list[str] = []
        in_quote = False
        for i, ch in enumerate(out):
            if ch == "”":
                in_quote = False
                chars_out.append(ch)
                continue
            if ch == "“":
                if not in_quote:
                    in_quote = True
                    chars_out.append(ch)
                    continue
                before_vis = _TRAILING_TAGS_OR_TOKENS_RE.sub("", "".join(chars_out[-96:]))
                after_vis = _LEADING_INLINE_OPEN_TAG_RE.sub("", out[i + 1 : i + 24])
                if after_vis:
                    is_lower_cont = bool(
                        re.search(r"[a-zà-ɏḁ-ỿſ,;—][ \t]+$", before_vis) and re.match(r"^[a-zà-ɏḁ-ỿſ]", after_vis)
                    )
                    rest_tail = out[i + 1 :]
                    next_open = rest_tail.find("“")
                    next_close = rest_tail.find("”")
                    has_unclosed_next_open = next_open != -1 and (next_close == -1 or next_open < next_close)
                    is_cap_cont = bool(
                        has_unclosed_next_open
                        and re.search(r"[a-zà-ɏḁ-ỿſ][ \t]+$", before_vis)
                        and re.match(r"^[A-ZÀ-Ÿ]", after_vis)
                    )
                    if is_lower_cont or is_cap_cont:
                        changes += 1
                        continue
            chars_out.append(ch)
        out = "".join(chars_out)

    return out, changes

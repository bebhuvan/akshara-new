"""Deterministic SHA-256 and Unicode NFC helpers."""

from __future__ import annotations

import hashlib
import html
import json
import re
import unicodedata
from pathlib import Path
from typing import Any


_TYPOGRAPHIC_LIGATURE_MAP = str.maketrans(
    {
        "\ufb00": "ff",
        "\ufb01": "fi",
        "\ufb02": "fl",
        "\ufb03": "ffi",
        "\ufb04": "ffl",
        "\ufb05": "\u017ft",  # ﬅ -> ſt (preserves archival long-s while decomposing presentation glyph)
        "\ufb06": "st",
    }
)

_URL_SPAN_RE = re.compile(r"(?:https?|file)://\S+", re.IGNORECASE)
_VLM_UTF8_PERCENT_RE = re.compile(
    r"(?:%(?:C[2-9A-Fa-f]|D[0-9A-Fa-f])%[89ABab][0-9A-Fa-f]"
    r"|%E[0-9A-Fa-f](?:%[89ABab][0-9A-Fa-f]){2}"
    r"|%F[0-4](?:%[89ABab][0-9A-Fa-f]){3})+"
)
# A model double-escaping its JSON writes the two characters "\" "n" instead of a line break, which then
# reached readers as "me-\nthods" (171 times in 6 books' extracted text, 2026-11-23; DECISIONS.md D51, D53).
# Formula spans are left alone, and outside them so are multi-letter commands such as \neq or \nabla_x.
_VLM_ESCAPED_NEWLINE_RE = re.compile(
    r"\\n(?!(?:eq|eqq|abla|eg|ot|otin|olimits|ewline|ewcommand|leq|geq|equiv|atural|oindent)"
    r"(?![A-Za-z]))\n?"
)
# `$...$` counts as a formula only if it holds a TeX command; money written with dollar signs is prose.
_TEX_COMMAND = r"\\(?:(?!n)[A-Za-z]{2,}|n(?:u|e|i|eq|eg|ot|abla)(?![A-Za-z]))"
_FORMULA_SPAN_RE = re.compile(
    r"<formula\b.*?</formula>|<math\b.*?</math>|\$[^$\n]*" + _TEX_COMMAND + r"[^$\n]*\$", re.DOTALL
)
_HTML_CHAR_ENT_RE = re.compile(r"&(?:#\d{1,7}|#x[0-9a-fA-F]{1,6}|[a-zA-Z][a-zA-Z0-9]{1,15});")


def _is_safe_decoded_entity(decoded: str) -> bool:
    if not decoded or decoded in {"<", ">"}:
        return False
    for ch in decoded:
        code = ord(ch)
        if (
            (code < 32 and ch not in "\n\r\t")
            or code == 127
            or 0x0080 <= code <= 0x009F
            or code == 0xFFFD
            or 0xE000 <= code <= 0xF8FF
            or 0xF0000 <= code <= 0x10FFFF
        ):
            return False
    return True


def _decode_vlm_html_entities(text: str) -> str:
    """Decode literal HTML character references emitted by VLMs (`&amp;`, `&uuml;`, `&#x0101;`, `&frac12;`)
    while keeping `<` / `>` markup delimiters (`&lt;` / `&gt;`) and URLs intact.
    """
    if "&" not in text or ";" not in text:
        return text
    cur = text
    for _ in range(6):
        if "&" not in cur or ";" not in cur:
            break
        url_spans = [m.span() for m in _URL_SPAN_RE.finditer(cur)] if "://" in cur else []

        def _replace(match: re.Match[str], spans: list[tuple[int, int]] = url_spans) -> str:
            if spans:
                ms, me = match.span()
                if any(us <= ms and me <= ue for us, ue in spans):
                    return match.group(0)
            raw_ent = match.group(0)
            decoded = html.unescape(raw_ent)
            if decoded != raw_ent and _is_safe_decoded_entity(decoded):
                return decoded
            return raw_ent

        nxt = _HTML_CHAR_ENT_RE.sub(_replace, cur)
        if nxt == cur:
            break
        cur = nxt
    return cur


def _decode_vlm_utf8_percent_escapes(text: str) -> str:
    """Decode multi-byte UTF-8 percent-encoding glitches emitted by VLM JSON tokenizers
    (e.g. `%C3%A6` -> `æ`, `%E2%80%94` -> `—`) while leaving URLs and ASCII `%` untouched.
    """
    if "%" not in text:
        return text
    url_spans = [m.span() for m in _URL_SPAN_RE.finditer(text)]

    def _replace(match: re.Match[str]) -> str:
        ms, me = match.span()
        if any(us <= ms and me <= ue for us, ue in url_spans):
            return match.group(0)
        raw_seq = match.group(0)
        try:
            decoded = bytes.fromhex(raw_seq.replace("%", "")).decode("utf-8")
        except ValueError:
            return raw_seq
        if decoded and all(ch.isprintable() for ch in decoded):
            return decoded
        return raw_seq

    return _VLM_UTF8_PERCENT_RE.sub(_replace, text)


def count_escaped_newlines(text: str) -> int:
    """How many double-escaped "\\n" `decode_escaped_newlines` would turn into line breaks."""
    plain = _FORMULA_SPAN_RE.sub("", text)
    return len(_VLM_ESCAPED_NEWLINE_RE.findall(plain))


def decode_escaped_newlines(text: str) -> str:
    """Turn double-escaped "\\n" from model JSON into line breaks, outside formula spans only."""
    out: list[str] = []
    cursor = 0
    for span in _FORMULA_SPAN_RE.finditer(text):
        out.append(_VLM_ESCAPED_NEWLINE_RE.sub("\n", text[cursor : span.start()]))
        out.append(span.group(0))
        cursor = span.end()
    out.append(_VLM_ESCAPED_NEWLINE_RE.sub("\n", text[cursor:]))
    return "".join(out)


def nfc_text(text: str) -> str:
    """Return canonical Unicode NFC text with presentation ligatures (`U+FB00..U+FB06`) decomposed,
    VLM multi-byte UTF-8 percent-escapes decoded, and non-markup HTML character entities unescaped.

    Lexical/orthographic ligatures and archaic characters (`æ`, `œ`, `Æ`, `Œ`, `ſ`, `ß`) are
    deliberately preserved intact for 100% diplomatic fidelity.
    """
    if not text:
        return ""
    if "\\n" in text:
        text = decode_escaped_newlines(text)
    cleaned = _decode_vlm_html_entities(_decode_vlm_utf8_percent_escapes(text)).translate(_TYPOGRAPHIC_LIGATURE_MAP)
    return unicodedata.normalize("NFC", cleaned)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(nfc_text(text).encode("utf-8"))


def sha256_json(data: Any) -> str:
    canonical = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256_bytes(canonical.encode("utf-8"))


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()

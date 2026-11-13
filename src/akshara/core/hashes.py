"""Deterministic SHA-256 and Unicode NFC helpers."""

from __future__ import annotations

import hashlib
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


def nfc_text(text: str) -> str:
    """Return canonical Unicode NFC text with presentation ligatures (`U+FB00..U+FB06`) decomposed
    and VLM multi-byte UTF-8 percent-escapes decoded.

    Lexical/orthographic ligatures and archaic characters (`æ`, `œ`, `Æ`, `Œ`, `ſ`, `ß`) are
    deliberately preserved intact for 100% diplomatic fidelity.
    """
    if not text:
        return ""
    cleaned = _decode_vlm_utf8_percent_escapes(text).translate(_TYPOGRAPHIC_LIGATURE_MAP)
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

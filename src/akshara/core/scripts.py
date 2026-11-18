"""Unicode script-range tables shared across validators and renderers."""

from __future__ import annotations

import unicodedata

INDIC_SCRIPT_RANGES: tuple[tuple[str, int, int], ...] = (
    ("arabic", 0x0600, 0x077F),
    ("arabic", 0x08A0, 0x08FF),
    ("arabic", 0xFB50, 0xFDFF),
    ("arabic", 0xFE70, 0xFEFF),
    ("devanagari", 0x0900, 0x097F),
    ("devanagari", 0x1CD0, 0x1CFF),
    ("devanagari", 0xA8E0, 0xA8FF),
    ("bengali", 0x0980, 0x09FF),
    ("gurmukhi", 0x0A00, 0x0A7F),
    ("gujarati", 0x0A80, 0x0AFF),
    ("oriya", 0x0B00, 0x0B7F),
    ("tamil", 0x0B80, 0x0BFF),
    ("telugu", 0x0C00, 0x0C7F),
    ("kannada", 0x0C80, 0x0CFF),
    ("malayalam", 0x0D00, 0x0D7F),
    ("sinhala", 0x0D80, 0x0DFF),
    ("modi", 0x11600, 0x1165F),
)

SCRIPT_RANGES: tuple[tuple[str, int, int], ...] = (
    ("latin", 0x0041, 0x024F),
    ("latin", 0x0250, 0x02AF),
    ("latin", 0x02B0, 0x02FF),
    ("latin", 0x1D00, 0x1DBF),
    ("latin", 0x1E00, 0x1EFF),
    ("latin", 0x2070, 0x209F),
    ("latin", 0x2100, 0x214F),
    ("latin", 0x2C60, 0x2C7F),
    ("latin", 0xA720, 0xA7FF),
    ("latin", 0xAB30, 0xAB6F),
    ("latin", 0x1D400, 0x1D7FF),
    ("greek", 0x0370, 0x03FF),
    ("greek", 0x1F00, 0x1FFF),
    ("cyrillic", 0x0400, 0x04FF),
) + INDIC_SCRIPT_RANGES

DECLARABLE_SCRIPT_NAME_PARTS: tuple[tuple[str, str], ...] = (
    ("CJK", "han"),
    ("KANGXI", "han"),
    ("HANGUL", "hangul"),
    ("HIRAGANA", "hiragana"),
    ("KATAKANA", "katakana"),
    ("HEBREW", "hebrew"),
)

DECLARABLE_SCRIPTS: frozenset[str] = frozenset(script for _, script in DECLARABLE_SCRIPT_NAME_PARTS)

SHARED_KANA_CODEPOINTS: frozenset[int] = frozenset(
    tuple(range(0x3031, 0x3036))
    + tuple(range(0x3099, 0x309D))
    + (0x30A0, 0x30FC, 0xFF70)
    + tuple(range(0xFF9E, 0xFFA0))
)


def script_of_codepoint(codepoint: int, ranges: tuple[tuple[str, int, int], ...] = SCRIPT_RANGES) -> str | None:
    for name, low, high in ranges:
        if low <= codepoint <= high:
            return name
    return None


def declarable_scripts_of(char: str) -> frozenset[str]:
    if char.isascii():
        return frozenset()
    name = unicodedata.name(char, "")
    scripts = {script for part, script in DECLARABLE_SCRIPT_NAME_PARTS if part in name}
    if ord(char) in SHARED_KANA_CODEPOINTS:
        scripts.update(("hiragana", "katakana"))
    return frozenset(scripts)


NATIVE_ALLOWED_SCRIPTS: frozenset[str] = frozenset({"latin", "greek"} | {name for name, _, _ in INDIC_SCRIPT_RANGES})


def script_histogram(text: str) -> dict[str, int]:
    """Count alphabetic characters by Unicode script family (lowercase names, e.g. 'latin', 'devanagari')."""
    counts: dict[str, int] = {}
    for ch in text:
        if not ch.isalpha():
            continue
        sc = script_of_codepoint(ord(ch))
        if sc is None:
            decl = declarable_scripts_of(ch)
            sc = next(iter(decl), "other")
        counts[sc] = counts.get(sc, 0) + 1
    return counts


def normalize_declared_scripts(scripts: list[str] | set[str] | tuple[str, ...] | None) -> frozenset[str]:
    raw_items = {str(script).strip().lower() for script in (scripts or ()) if str(script).strip()}
    # Native scripts (Latin + Indic ranges) are permitted without extra declaration; accept them without error
    extra_declared = raw_items - NATIVE_ALLOWED_SCRIPTS
    unknown = sorted(extra_declared - DECLARABLE_SCRIPTS)
    if unknown:
        raise ValueError(
            f"Unknown declared script(s): {', '.join(unknown)}. "
            f"Known extra scripts: {', '.join(sorted(DECLARABLE_SCRIPTS))}."
        )
    return frozenset(extra_declared)

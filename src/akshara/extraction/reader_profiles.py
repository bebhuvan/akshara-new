"""Which model reads a book, declared per book (or collection) as a visible `reader_profile`.

Measured on the hard-page exam (DECISIONS.md D12, D15, D28): gemini-4-hydrogen makes fewer accent errors and
far fewer table-cell errors than Flash, so it reads accent-heavy, non-Latin-script and table-heavy books;
gemini-3.8-flash reads ordinary English prose, with the book spelling note.

Set in `books/<id>/book.toml`:

    [extraction]
    reader_profile = "transliteration"

A person can still override any single setting (e.g. `primary_model`) in the same table; explicit book
settings always win over the profile.
"""

from __future__ import annotations

from typing import Any

HYDROGEN = "gemini-4-hydrogen"
FLASH = "gemini-3.8-flash"

READER_PROFILES: dict[str, dict[str, Any]] = {
    # Accent-heavy transliteration (IAST, Hunterian acutes, Persian/Arabic terms): Hydrogen, no note.
    "transliteration": {
        "primary_provider": "gemini",
        "primary_model": HYDROGEN,
        "thinking_level": "low",
        "spelling_note": False,
    },
    # Devanagari, Arabic, Persian, Bengali or other non-Latin script inside English: Hydrogen, no note.
    "indic_script": {
        "primary_provider": "gemini",
        "primary_model": HYDROGEN,
        "thinking_level": "low",
        "spelling_note": False,
    },
    # Ordinary English prose: Flash, with the book spelling note on prose pages.
    "english_prose": {
        "primary_provider": "gemini",
        "primary_model": FLASH,
        "thinking_level": "low",
        "spelling_note": True,
    },
    # Statistical and table-heavy reports: Hydrogen, no note (D28: about a fifth of Flash's table-cell errors).
    "tables": {
        "primary_provider": "gemini",
        "primary_model": HYDROGEN,
        "thinking_level": "low",
        "spelling_note": False,
    },
}


def profile_settings(name: str) -> dict[str, Any]:
    """Extraction settings for a declared profile. Unknown names fail loudly rather than fall back."""
    try:
        return dict(READER_PROFILES[name])
    except KeyError:
        raise ValueError(f"Unknown reader_profile {name!r}; expected one of {sorted(READER_PROFILES)}") from None


def spelling_note_allowed(settings: dict[str, Any]) -> bool:
    """The note is for Flash-class readers only; it did not help Hydrogen and is never used with Gemini 4."""
    model = str(settings.get("primary_model") or "").lower()
    return bool(settings.get("spelling_note")) and not model.startswith("gemini-4")

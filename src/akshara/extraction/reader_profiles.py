"""Which model reads a book, declared per book (or collection) as a visible `reader_profile`.

Measured on the 54-page hard exam and 32-page stress bake-off (DECISIONS.md D12, D15, D28, D89):
- Clean post-1890 English prose (`english_prose`) uses `gemini-3.8-flash` (`low`) with the book spelling note.
- Quirky/archaic English prose (`english_prose_audited`: 17th-c. letters, 1830-1889 prose, Factory Records)
  uses `gemini-3.8-flash` (`low`) with the spelling note plus a mandatory `gemini-4-hydrogen` Batch diff-audit.
- Accent-heavy (`transliteration`), non-Latin (`indic_script`), table-heavy (`tables`), and pre-1830 long-s /
  2-column glossary books (`historic_print`) use `gemini-4-hydrogen` (`low`) primary without the note.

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
    # Ordinary clean English prose (1890+): Flash, with the book spelling note on prose pages.
    "english_prose": {
        "primary_provider": "gemini",
        "primary_model": FLASH,
        "thinking_level": "low",
        "spelling_note": True,
    },
    # Quirky/archaic English prose (17th-c. letters, 1830-1889 prose, Factory Records):
    # Flash primary with spelling note + mandatory Gemini 4 Hydrogen Batch diff-audit (D89).
    "english_prose_audited": {
        "primary_provider": "gemini",
        "primary_model": FLASH,
        "thinking_level": "low",
        "spelling_note": True,
        "post_audit_model": HYDROGEN,
    },
    # Pre-1830 long-s typography, 2-column glossaries/dictionaries, and dense reference layouts:
    # Hydrogen primary, no spelling note (D89).
    "historic_print": {
        "primary_provider": "gemini",
        "primary_model": HYDROGEN,
        "thinking_level": "low",
        "spelling_note": False,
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

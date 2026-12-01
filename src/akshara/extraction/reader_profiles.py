"""Downward compatibility re-exports for `akshara.core.reader_profiles`."""

from __future__ import annotations

from akshara.core.reader_profiles import (
    FLASH,
    HYDROGEN,
    READER_PROFILES,
    profile_settings,
    spelling_note_allowed,
)

__all__ = [
    "FLASH",
    "HYDROGEN",
    "READER_PROFILES",
    "profile_settings",
    "spelling_note_allowed",
]

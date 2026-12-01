"""Downward compatibility re-exports for `akshara.ir.wire_text`."""

from __future__ import annotations

from akshara.ir.wire_text import CONTROL_CHARS_WARNING, _CONTROL_CHARS_RE, strip_control_chars

__all__ = ["CONTROL_CHARS_WARNING", "_CONTROL_CHARS_RE", "strip_control_chars"]

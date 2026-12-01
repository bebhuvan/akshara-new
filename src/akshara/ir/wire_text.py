"""Clean model output where it enters the pipeline: characters that can never be ink.

A reader once emitted a BEL control character inside a word (Naoroji p. 412), which broke the EPUB build.
Control characters are removed and counted, and the page gets the warning `control_characters_removed`, which
the page-integrity validator turns into a review item. Nothing is removed silently.
"""

from __future__ import annotations

import re
from typing import Any

CONTROL_CHARS_WARNING = "control_characters_removed"
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


def strip_control_chars(wire_data: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Return a copy of a wire page with control characters removed from block and cell text, and their count."""
    removed = 0

    def clean(text: Any) -> str:
        nonlocal removed
        out, n = _CONTROL_CHARS_RE.subn("", str(text or ""))
        removed += n
        return out

    blocks = []
    for block in wire_data.get("blocks") or []:
        new = {**block, "text": clean(block.get("text"))}
        if block.get("cells"):
            new["cells"] = [{**(c or {}), "text": clean((c or {}).get("text"))} for c in block["cells"]]
        blocks.append(new)
    return {**wire_data, "blocks": blocks}, removed

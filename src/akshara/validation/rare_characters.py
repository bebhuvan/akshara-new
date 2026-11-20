"""Flag letters seen only once or twice in a whole book, for a look at the scan.

On the hard-page exam (DECISIONS.md D12), 71% of Flash words containing such a character were misreadings
(a stray Turkish `ı`, a Cyrillic look-alike, a wrong accent), though the flag catches only a few percent of
all errors. It is informational: it points a person at a spot and never changes text.
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from typing import Any

from akshara.core.tags import strip_footnote_callouts_plain
from akshara.validation import ReviewItem

MAX_OCCURRENCES = 2
_SKIP_TYPES = frozenset({"running_header", "folio", "noise", "scanner_residue", "illustration"})


def _is_marked_letter(ch: str) -> bool:
    return ord(ch) > 127 and unicodedata.category(ch)[0] in {"L", "M"}


def validate_rare_characters(blocks: list[dict[str, Any]]) -> list[ReviewItem]:
    texts = [
        (
            b,
            unicodedata.normalize(
                "NFC",
                strip_footnote_callouts_plain(str(b.get("tagged_text") or ""), keep_marked_letters=True)
                if b.get("tagged_text")
                else str(b.get("plain_text") or ""),
            ),
        )
        for b in blocks
        if b.get("type") not in _SKIP_TYPES
    ]
    counts = Counter(ch for _, text in texts for ch in text if _is_marked_letter(ch))
    rare = {ch for ch, n in counts.items() if n <= MAX_OCCURRENCES}
    items: list[ReviewItem] = []
    for b, text in texts:
        for ch in sorted({c for c in text if c in rare}):
            word = next((w for w in text.split() if ch in w), ch)
            items.append(
                ReviewItem(
                    page_number=int(b["page_number"]),
                    severity="informational",
                    category="rare_character",
                    message=(
                        f"'{ch}' (U+{ord(ch):04X} {unicodedata.name(ch, 'UNKNOWN')}) appears only {counts[ch]} "
                        f"time(s) in this book, here in '{word}'."
                    ),
                    expected_action="Look at the scan to confirm this character is printed; never change it automatically.",
                    validator="rare_characters",
                    block_id=b.get("block_id"),
                )
            )
    return items

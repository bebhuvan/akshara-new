"""Ornamental woodcut / historiated drop-cap initial detection and selective initial-letter restoration."""

from __future__ import annotations

import re
from typing import Any

from akshara.core.tags import parse_tagged_text

_ILLUS_WRAP_RE = re.compile(r"^\s*\[\s*illustration(?:\s*:\s*([^\]]*))?\s*\]\s*$", re.IGNORECASE)
_ORNAMENTAL_CUE_RE = re.compile(
    r"\b(?:decorative|ornate|ornamental|historiated|woodcut|illuminated|floriated|floral|engraved|drop)\b",
    re.IGNORECASE,
)
_EXPLICIT_DROPCAP_LETTER_RE = re.compile(
    r"(?:"
    r"\bdrop[\s-]*cap(?:ital)?(?:\s+letter)?\s+['\"“‘(\[]?([A-Z])(?![A-Za-z])|"
    r"\binitial(?:\s+letter)?\s+['\"“‘(\[]?([A-Z])(?![A-Za-z])|"
    r"\bcapital\s+letter\s+['\"“‘(\[]?([A-Z])(?![A-Za-z])|"
    r"\bletter\s+['\"“‘]([A-Z])['\"”’]"
    r")",
    re.IGNORECASE,
)
_NON_INITIAL_SUBJECT_RE = re.compile(
    r"\b(?:coin|coins|seal|medal|portrait|bust|statue|map|plan|diagram|chart|photograph)\b",
    re.IGNORECASE,
)
_TWO_LETTER_WORDS = frozenset(
    {
        "AM",
        "AN",
        "AS",
        "AT",
        "BE",
        "BY",
        "DO",
        "GO",
        "HE",
        "IF",
        "IN",
        "IS",
        "IT",
        "ME",
        "MY",
        "NO",
        "OF",
        "ON",
        "OR",
        "SO",
        "TO",
        "UP",
        "US",
        "WE",
        "YE",
    }
)
_LEADING_SC_WORD_RE = re.compile(r"^(\s*(?:<(?:i|b)>)*)<sc>([A-Za-z]+)</sc>")
_LEADING_PLAIN_CAPS_RE = re.compile(r"^(\s*(?:<(?:i|b)>)*)([A-Z]+)(\b|\s)")


def extract_ornamental_dropcap_letter(blk: dict[str, Any]) -> str | None:
    """Return the uppercase Latin initial `A`..`Z` if `blk` is a left-margin ornamental drop-cap woodcut."""
    if blk.get("type") != "illustration":
        return None
    bbox = blk.get("bbox")
    if not (isinstance(bbox, list) and len(bbox) == 4) or bbox == [0, 0, 1000, 1000]:
        return None
    x0, y0, x1, y1 = (int(v) for v in bbox)
    width = x1 - x0
    height = y1 - y0
    if not (x0 < 350 and 0 < width <= 320 and 0 < height <= 350):
        return None

    raw = str(blk.get("plain_text") or blk.get("tagged_text") or "").strip()
    m_wrap = _ILLUS_WRAP_RE.match(raw)
    desc = (m_wrap.group(1) if m_wrap else raw).strip()
    if not desc or _NON_INITIAL_SUBJECT_RE.search(desc):
        return None

    m_let = _EXPLICIT_DROPCAP_LETTER_RE.search(desc)
    if not m_let:
        return None
    has_drop_or_initial = bool(re.search(r"\b(?:drop[\s-]*cap|initial)\b", desc, re.IGNORECASE))
    if not (has_drop_or_initial or _ORNAMENTAL_CUE_RE.search(desc)):
        return None
    letter = next((g for g in m_let.groups() if g), None)
    return letter.upper() if letter else None


def _opening_already_has_initial(first_alpha: str, letter: str) -> bool:
    if not first_alpha:
        return True
    ch = first_alpha[0].upper()
    if ch == letter:
        return True
    if letter in {"I", "J"} and ch in {"I", "J"}:
        return True
    return bool(letter in {"U", "V"} and ch in {"U", "V"})


def restore_missing_dropcap_initial(tagged_text: str, letter: str) -> tuple[str, str, bool]:
    """Prepend `letter` onto `tagged_text` ONLY when its opening drop-cap follower word is missing `letter`."""
    m_sc = _LEADING_SC_WORD_RE.match(tagged_text)
    if m_sc:
        prefix, sc_word = m_sc.group(1), m_sc.group(2)
        if _opening_already_has_initial(sc_word, letter):
            _, plain, _ = parse_tagged_text(tagged_text)
            return tagged_text, plain, False
        if sc_word[0].isupper() and (len(sc_word) == 1 or sc_word[1:].islower()):
            repaired_word = f"{letter}{sc_word.lower()}"
        elif sc_word.isupper():
            repaired_word = f"{letter}{sc_word}"
        else:
            repaired_word = f"{letter}{sc_word}"
        new_tagged = f"{prefix}<sc>{repaired_word}</sc>{tagged_text[m_sc.end() :]}"
        clean_tt, new_plain, _ = parse_tagged_text(new_tagged)
        return clean_tt, new_plain, True

    m_caps = _LEADING_PLAIN_CAPS_RE.match(tagged_text)
    if m_caps:
        prefix, caps_word = m_caps.group(1), m_caps.group(2)
        if _opening_already_has_initial(caps_word, letter):
            _, plain, _ = parse_tagged_text(tagged_text)
            return tagged_text, plain, False
        rest = tagged_text[m_caps.end(2) :]
        valid_headless = len(caps_word) >= 2 or (
            len(caps_word) == 1 and f"{letter}{caps_word}" in _TWO_LETTER_WORDS and bool(re.match(r"^\s+[a-z]", rest))
        )
        if valid_headless:
            new_tagged = f"{prefix}{letter}{caps_word}{rest}"
            clean_tt, new_plain, _ = parse_tagged_text(new_tagged)
            return clean_tt, new_plain, True

    _, plain, _ = parse_tagged_text(tagged_text)
    return tagged_text, plain, False


def apply_page_ornamental_dropcaps(
    p_blocks: list[dict[str, Any]],
    discarded: list[dict[str, str]],
) -> list[dict[str, Any]]:
    """Suppress standalone `<figure>` emission for ornamental woodcut drop-caps adjacent to a fresh `body` block,
    logging `reason="ornamental_dropcap_initial"` and restoring the missing initial letter when omitted.
    """
    if len(p_blocks) < 2:
        return p_blocks

    dropcap_indices: dict[int, tuple[str, int]] = {}
    used_body_indices: set[int] = set()

    for idx, blk in enumerate(p_blocks):
        letter = extract_ornamental_dropcap_letter(blk)
        if letter is None:
            continue
        _, iy0, ix1, iy1 = (int(v) for v in blk["bbox"])
        best_b_idx: int | None = None
        best_score = 10**9
        for b_idx, cand in enumerate(p_blocks):
            if cand.get("type") != "body" or cand.get("continues_from_prev") or b_idx in used_body_indices:
                continue
            cbb = cand.get("bbox")
            if not (isinstance(cbb, list) and len(cbb) == 4):
                continue
            _, by0, bx1, by1 = (int(v) for v in cbb)
            v_overlap = min(iy1, by1) - max(iy0, by0)
            top_delta = abs(by0 - iy0)
            if bx1 <= ix1 or (v_overlap < -35 and top_delta > 110) or top_delta > 140:
                continue
            score = top_delta * 2 + abs(b_idx - idx) * 15
            if score < best_score:
                best_score = score
                best_b_idx = b_idx
        if best_b_idx is not None:
            dropcap_indices[idx] = (letter, best_b_idx)
            used_body_indices.add(best_b_idx)

    if not dropcap_indices:
        return p_blocks

    updated = list(p_blocks)
    for ill_idx, (letter, body_idx) in sorted(dropcap_indices.items()):
        ill_blk = updated[ill_idx]
        discarded.append({"block_id": str(ill_blk["block_id"]), "reason": "ornamental_dropcap_initial"})
        body_blk = updated[body_idx]
        new_tt, new_pt, changed = restore_missing_dropcap_initial(str(body_blk.get("tagged_text") or ""), letter)
        merged_blk = {**body_blk, "tagged_text": new_tt, "plain_text": new_pt} if changed else dict(body_blk)
        merged_blk["_starts_ornamental_dropcap"] = True
        updated[body_idx] = merged_blk

    return [b for i, b in enumerate(updated) if i not in dropcap_indices]

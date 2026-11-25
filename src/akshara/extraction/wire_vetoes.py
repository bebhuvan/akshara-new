"""Wire-page corruption vetoes shared across live primary, batch primary, and rescue passes.

Extracted from `pipeline.py` under the `D52` size ratchet. Every check here is a Zone B VLM
workaround with a sunset condition in `docs/ARCHITECTURE.md` §9.
"""

from __future__ import annotations

import re
from typing import Any

from akshara.core.scripts import declarable_scripts_of
from akshara.extraction.wire_text import _CONTROL_CHARS_RE

_CLEAN_ALPHA_WORD_RE = re.compile(
    r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF\u0370-\u03FF\u0600-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF\u0900-\u0DFF\U00011600-\U0001165F]{3,}"
)
_REPETITION_LOOP_RE = re.compile(r"([^\s.…_─—\-][^.…_─—\n]{23,}?)\1{5,}")


def _clean_witness_alpha_chars(text: str) -> int:
    """Count alphabetic characters inside >=3-letter tokens, ignoring halftone speckle and punctuation."""
    if not text:
        return 0
    return sum(len(m) for m in _CLEAN_ALPHA_WORD_RE.findall(text))


_CSX_MOJIBAKE_CHARS: frozenset[str] = frozenset(
    "\u0123\u0122\u0163\u0162\u0165\u0164\u0159\u0158\u1e03\u1e02"  # CP1250 variant
    "\u0161\u0141\u0125\u0151\u0155\u0143\u1e07"  # š Ł ĥ ő ŕ Ń ḇ
)


def _strip_csx_mojibake(text: str) -> str:
    return "".join(ch for ch in text if ch not in _CSX_MOJIBAKE_CHARS)


# Sunset candidate per D38: kept solely so legacy/new runs catch Flash CSX/Maltese substitution regressions
_UNAMBIGUOUS_CSX_CHARS: frozenset[str] = frozenset("ģĢţŢťŤřŘḃḂŁĥĤġħŐ")
_CSX_LATIN_VOWELS: frozenset[str] = frozenset(
    "aeiouyAEIOUYāĀăĂâÂáÁàÀäÄãÃåÅēĒĕĔêÊéÉèÈëËīĪĭĬîÎíÍìÌïÏōŌŏŎôÔóÓòÒöÖõÕőøØūŪŭŬûÛúÚùÙüÜűŰýÝæÆœŒ"
)
_CYRILLIC_LEAK_RE = re.compile(r"[\u0400-\u04FF]")
_ETHIOPIC_SYLLABICS_ADJ_LEAK_RE = re.compile(
    r"[A-Za-z][\u1200-\u139F\u1400-\u167F\u1950-\u197F]|[\u1200-\u139F\u1400-\u167F\u1950-\u197F][A-Za-z]"
)
_HAN_KANA_HANGUL_RE = re.compile(r"[\u3040-\u30FF\u3400-\u9FFF\uF900-\uFAFF\uAC00-\uD7AF]")


def _iter_wire_texts(wire_data: dict[str, Any]):
    for b in wire_data.get("blocks") or []:
        yield str(b.get("text") or "")
        for cell in b.get("cells") or []:
            yield str(cell.get("text") or "")


def _wire_has_raw_control_chars(wire_data: dict[str, Any]) -> bool:
    """Detect raw ASCII C0/DEL/C1 control characters before `normalize_wire_page` silently strips them."""
    return any(_CONTROL_CHARS_RE.search(txt) for txt in _iter_wire_texts(wire_data))


def _wire_has_cyrillic_leak(wire_data: dict[str, Any]) -> bool:
    """Detect VLM Cyrillic homoglyph tokenizer slips (`негоes`, `объaccordation`, `совмеabouts`)."""
    return any(_CYRILLIC_LEAK_RE.search(txt) for txt in _iter_wire_texts(wire_data))


def _has_csx_s_caron_vowel_slip(text: str) -> bool:
    """Detect CSX `ū -> š` slips (`Mahmšd`, `Rājpšt`) while sparing Slavic/Avestan consonant `š` (`koška`)."""
    for idx, ch in enumerate(text):
        if ch not in {"š", "Š"}:
            continue
        prev = text[idx - 1] if idx > 0 else ""
        nxt = text[idx + 1] if idx + 1 < len(text) else ""
        if prev in _CSX_LATIN_VOWELS or nxt in _CSX_LATIN_VOWELS:
            continue
        if prev.isalpha() or nxt.isalpha():
            return True
    return False


def _wire_has_csx_mojibake(wire_data: dict[str, Any]) -> bool:
    """Detect 1990s CSX/CSX+ Indological web-scrape mojibake leaked from VLM pretraining memory on dense
    Sanskrit/Indological pages. Unambiguous CP1250/CSX glyphs (`ģ`, `ţ`, `ť`, `ř`, `ḃ`, `Ł`, `ĥ`, `ġ`, `ħ`, `Ő`)
    trigger on first occurrence (lowercase `ł` excluded per D34; consonant `š`/`Š` like `koška` spared unless in
    vowel-slip position like `Mahmšd`/`Rājpšt`); other `_CSX_MOJIBAKE_CHARS` require >= 2 hits.
    """
    hits = 0
    for txt in _iter_wire_texts(wire_data):
        if any(ch in _UNAMBIGUOUS_CSX_CHARS for ch in txt) or _has_csx_s_caron_vowel_slip(txt):
            return True
        hits += sum(1 for ch in txt if ch in _CSX_MOJIBAKE_CHARS and ch not in {"š", "Š"})
        if hits >= 2:
            return True
    return False


def _wire_has_cjk_token_leak(
    wire_data: dict[str, Any],
    declared_scripts: frozenset[str] = frozenset(),
) -> bool:
    """Detect VLM CJK/Kana/Hangul or Ethiopic/Syllabics tokenizer slips (respecting declared CJK scripts)."""
    for txt in _iter_wire_texts(wire_data):
        if _ETHIOPIC_SYLLABICS_ADJ_LEAK_RE.search(txt):
            return True
        for m in _HAN_KANA_HANGUL_RE.finditer(txt):
            ds = declarable_scripts_of(m.group(0))
            if not (ds and not ds.isdisjoint(declared_scripts)):
                return True
    return False


_SCANNER_FRONTISPIECE_MARKERS = (
    "digital copy of a book",
    "google book search",
    "books.google.com",
    "usage guidelines",
    "digitized by google",
    "digitized by the internet archive",
    "generated at university of",
    "public domain, google-digitized",
)


def _is_scanner_frontispiece_wire(blocks: list[dict[str, Any]], pf: Any, witness_alpha: int) -> bool:
    """Return True when all wire blocks are non-authorial scanner boilerplate matching archive disclaimers."""
    if not blocks or not all(b.get("type") in {"scanner_residue", "noise"} for b in blocks):
        return False
    if not any(b.get("type") == "scanner_residue" for b in blocks):
        return False
    residue_text = " ".join(str(b.get("text") or "") for b in blocks if b.get("type") == "scanner_residue")
    combined_lower = f"{residue_text} {getattr(pf, 'witness_text', '') or ''}".lower()
    marker_hits = sum(1 for m in _SCANNER_FRONTISPIECE_MARKERS if m in combined_lower)
    return marker_hits >= 2 or (
        marker_hits >= 1 and _clean_witness_alpha_chars(residue_text) >= max(40, int(witness_alpha * 0.25))
    )


def _veto_corrupted_wire_page(
    wire_data: dict[str, Any],
    pf: Any | None = None,
    *,
    declared_scripts: frozenset[str] = frozenset(),
) -> str | None:
    """Return a veto reason code if `wire_data` exhibits raw control bytes, pretraining mojibake, Cyrillic or
    undeclared CJK/Kana/Hangul tokenizer slips, autoregressive repetition loops, or catastrophic silent prose omission.
    """
    if _wire_has_raw_control_chars(wire_data):
        return "raw_control_char_veto"
    if _wire_has_csx_mojibake(wire_data):
        return "csx_mojibake_veto"
    if _wire_has_cyrillic_leak(wire_data):
        return "cyrillic_slip_veto"
    if _wire_has_cjk_token_leak(wire_data, declared_scripts=declared_scripts):
        return "cjk_token_leak_veto"

    blocks = wire_data.get("blocks") or []
    for b in blocks:
        txt = str(b.get("text") or "")
        if len(txt) >= 150 and _REPETITION_LOOP_RE.search(txt):
            return "degenerate_repetition_loop"
        for cell in b.get("cells") or []:
            ctxt = str(cell.get("text") or "")
            if len(ctxt) >= 150 and _REPETITION_LOOP_RE.search(ctxt):
                return "degenerate_repetition_loop"

    if pf is not None:
        witness_alpha = _clean_witness_alpha_chars(str(getattr(pf, "witness_text", "") or ""))
        warnings = set(wire_data.get("warning_codes") or [])
        exempt_warnings = {"blank_page", "tissue_guard", "illegible_region"}
        has_illus = any(b.get("type") == "illustration" for b in blocks)
        if witness_alpha >= 800 and not (warnings & exempt_warnings) and not has_illus:
            ext_parts: list[str] = []
            for b in blocks:
                if b.get("type") in {"scanner_residue", "noise"}:
                    continue
                ext_parts.append(str(b.get("text") or ""))
                for cell in b.get("cells") or []:
                    ext_parts.append(str(cell.get("text") or ""))
            ext_alpha = _clean_witness_alpha_chars(" ".join(ext_parts))
            if ext_alpha < max(80, int(witness_alpha * 0.12)):
                if _is_scanner_frontispiece_wire(blocks, pf, witness_alpha):
                    return None
                return "catastrophic_prose_omission"

    return None

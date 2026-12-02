"""IAST + 19th-century Hunterian/Jonesian script validator, lookalike suggester,
script-aware garble guard, Intra-Book Orthographic Drift Detector, and NFD rescue veto.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from typing import Any

from akshara.core.hashes import nfc_text
from akshara.core.scripts import (
    INDIC_SCRIPT_RANGES,
    NATIVE_ALLOWED_SCRIPTS,
    declarable_scripts_of,
    normalize_declared_scripts,
    script_of_codepoint,
)
from akshara.ir.types import ReviewItem

SUSPICIOUS_LATIN_CODEPOINTS = frozenset("ŖŗṖṗŁșɂɔ")

# Covers Geneva IAST, ISO 15919, 19th-century Jonesian/Hunterian, AND Indo-Persian/Arabic Orientalist Romanization
TRANSLITERATION_LATIN = frozenset(
    "āĀăĂâÂáÁàÀäÄãÃåÅ"
    "ēĒĕĔêÊéÉèÈëË"
    "īĪĭĬîÎíÍìÌïÏ"
    "ōŌŏŎôÔóÓòÒöÖõÕőøØ"
    "ūŪŭŬûÛúÚùÙüÜűŰ"
    "ýÝæÆœŒçÇčČñÑſ"
    "ḍḌḏḎ"
    "ğĞǧǦĠ"
    "ḥḤḫḪẖ"
    "ḳḲḵḴ"
    "ḷḶḹḸḻḺ"
    "ṁṀṃṂḿḾṅṄṇṆ"
    "ṛṚṝṜṟṞ"
    "ṣṢśŚṡṠ"
    "ṭṬṯṮ"
    "ẓẒżŻẕẔžŽ"
    "ʿʾʻʼ"
)

# Medieval & early-modern Record Type Latin abbreviations (U+A750..U+A77F + barred/tailed abbreviation letters)
PALEOGRAPHIC_RECORD_TYPE_LATIN = frozenset("".join(chr(cp) for cp in range(0xA750, 0xA780)) + "ƀđłęĩũẽĨłꬴꬵ")

ALLOWED_COMBINING = frozenset(
    "\u0300\u0301\u0302\u0303"
    "\u0304\u0306\u0307\u0308\u030c\u0310"
    "\u0313\u0314\u0342\u0345"
    "\u0323\u0324\u0325\u0327\u0328\u032e\u0331\u0332"
    "\u035e\u035f\u0360\u0361\u0368"
)

LOOKALIKE_TARGETS: dict[str, str] = {
    "ț": "ṭ",
    "ţ": "ṭ",
    "ť": "ṭ",
    "ş": "ṣ",
    "ș": "ṣ",
    "š": "ś",
    "ĺ": "ḷ",
    "ļ": "ḷ",
    "ř": "ṛ",
    "ň": "ṇ",
    "ě": "ĕ",
    "ı": "i",
    "ǝ": "ə",
    "ḿ": "ṁ",
    "Ḿ": "Ṁ",
    "ġ": "ī",
    "Ġ": "Ī",
    "ħ": "ī",
    "Ő": "Ś",
}

_LATIN_VOWELS = frozenset("aeiouyAEIOUYāĀăĂâÂáÁàÀäÄãÃåÅēĒĕĔêÊéÉèÈëËīĪĭĬîÎíÍìÌïÏōŌŏŎôÔóÓòÒöÖõÕőøØūŪŭŬûÛúÚùÙüÜűŰýÝæÆœŒ")

_WORD_RE = re.compile(r"[^\W\d_]{4,}")
_MIDWORD_OCR_GLITCH_RE = re.compile(
    r"(?<![A-Za-z0-9_/@.#\u00C0-\u024F\u1E00-\u1EFF-])"
    r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF]{1,20}[%0-9]+[A-Za-z\u00C0-\u024F\u1E00-\u1EFF]{1,20}"
    r"(?![A-Za-z0-9_\u00C0-\u024F\u1E00-\u1EFF])"
)


def _is_midword_ocr_glitch_token(tok: str) -> bool:
    if re.fullmatch(r"(?:[A-Z][a-z]?\d*){2,}", tok):
        return False
    if re.fullmatch(r"(?:[A-Z]{2,4}\d+[a-zA-Z]?|[A-Z]\d+[abrvABRV])", tok):
        return False
    return not re.fullmatch(r"[caCAvVpPfFsSlL]\d{2,4}[a-z]?", tok)


def validate_scripts_and_orthography(
    blocks: list[dict[str, Any]],
    *,
    declared_scripts: list[str] | None = None,
) -> list[ReviewItem]:
    declared = normalize_declared_scripts(declared_scripts)
    items: list[ReviewItem] = []

    for blk in blocks:
        if blk.get("type") in {"scanner_residue", "noise"}:
            continue
        pnum = int(blk["page_number"])
        bid = str(blk["block_id"])
        text = str(blk.get("plain_text") or "")

        seen_msgs: set[str] = set()
        for msg in _scan_codepoints(text, declared):
            if msg in seen_msgs:
                continue
            seen_msgs.add(msg)
            is_hard_corruption = "U+FFFD" in msg or "Private Use Area" in msg or "Control character" in msg
            items.append(
                ReviewItem(
                    page_number=pnum,
                    severity="critical" if is_hard_corruption else "review",
                    category="script_anomaly",
                    message=msg,
                    expected_action="Compare glyph against source scan.",
                    validator="script_validator",
                    block_id=bid,
                )
            )

        garble_seg = _detect_combining_garble(text)
        if garble_seg is not None:
            items.append(
                ReviewItem(
                    page_number=pnum,
                    severity="review",
                    category="script_garble",
                    message=f"Hallucinated combining-mark spray suspected in segment {garble_seg!r}.",
                    expected_action="Re-extract or adjudicate damaged segment from scan.",
                    validator="script_validator",
                    block_id=bid,
                )
            )

        norm_plain = nfc_text(text)
        for m_gl in _MIDWORD_OCR_GLITCH_RE.finditer(norm_plain):
            tok_gl = m_gl.group(0)
            if not _is_midword_ocr_glitch_token(tok_gl):
                continue
            gl_msg = f"Mid-word digit/symbol OCR glitch suspected in token {tok_gl!r}."
            if gl_msg not in seen_msgs:
                seen_msgs.add(gl_msg)
                items.append(
                    ReviewItem(
                        page_number=pnum,
                        severity="review",
                        category="script_anomaly",
                        message=gl_msg,
                        expected_action="Compare corrupted token against source scan.",
                        validator="script_validator",
                        block_id=bid,
                    )
                )

    items.extend(_validate_indic_script_consistency(blocks))
    items.extend(_validate_latin_homoglyphs(blocks))
    items.extend(detect_intra_book_orthographic_drift(blocks))
    return items


_NON_CONTENT_DRIFT_TYPES = frozenset({"scanner_residue", "noise", "running_header", "folio", "illustration"})
_EXEMPT_EMIT_DRIFT_TYPES = frozenset({"index_entry", "toc_entry"})
_PAIRED_QUOTE_SPAN_RE = re.compile(
    r"‘‘(?:(?!’’).)*’’|“[^”]*”|\"[^\"]*\"|(?:(?<=^)|(?<=[\s(\[—–\-]))‘[^’\n]+’(?=[\s.,;:!?)—–\-]|$)"
)
_LEADING_MULTI_PARA_QUOTE_RE = re.compile(r"^\s*(?:[\d*†‡§‖¶a-z]+\s*[.)]?\s*)?(?:‘‘|“|‘|\")\s*[A-Z]")
_SHORT_BIBLIO_CITATION_FN_RE = re.compile(
    r"\b(?:vol\.?|pp?\.|ibid\.?|op\.\s*cit\.?|ed\.|no\.|mem\.|ind\.\s*ant\.|ep\.\s*ind\.|j\.?\s*r\.?\s*a\.?\s*s\.?)\b",
    re.IGNORECASE,
)


def _unquoted_author_tokens(blk: dict[str, Any]) -> Counter[str]:
    btype = str(blk.get("type") or "")
    if btype in _EXEMPT_EMIT_DRIFT_TYPES:
        return Counter()
    text = str(blk.get("plain_text") or "")
    if not text:
        return Counter()
    if btype == "footnote":
        stripped = text.strip()
        if _LEADING_MULTI_PARA_QUOTE_RE.match(stripped):
            return Counter()
        if len(stripped) <= 140 and stripped.count(". ") <= 2 and _SHORT_BIBLIO_CITATION_FN_RE.search(stripped):
            return Counter()
    cleaned = _PAIRED_QUOTE_SPAN_RE.sub(" ", text)
    return Counter(_WORD_RE.findall(cleaned))


def detect_intra_book_orthographic_drift(blocks: list[dict[str, Any]]) -> list[ReviewItem]:
    """Catch silent LLM ASCII-folding (e.g. `Rájput` x15 across the book, `Rajput` x1 on p. 84)."""
    # Group occurrences by ASCII-folded casefolded stem across all content blocks; emit only on authorial prose
    by_ascii_stem: dict[str, Counter[str]] = defaultdict(Counter)
    locations: dict[tuple[str, str], list[tuple[int, str]]] = defaultdict(list)

    for blk in blocks:
        if blk.get("type") in _NON_CONTENT_DRIFT_TYPES:
            continue
        pnum = int(blk["page_number"])
        bid = str(blk["block_id"])
        author_toks = _unquoted_author_tokens(blk)
        for token in _WORD_RE.findall(str(blk.get("plain_text") or "")):
            # Focus on capitalized proper nouns / Indological terms
            if not token[0].isupper():
                continue
            ascii_stem = _strip_latin_diacritics(token).casefold()
            if len(ascii_stem) < 5:
                continue
            by_ascii_stem[ascii_stem][token] += 1
            if author_toks[token] > 0:
                author_toks[token] -= 1
                locations[(ascii_stem, token)].append((pnum, bid))

    items: list[ReviewItem] = []
    for stem, form_counts in by_ascii_stem.items():
        diacritic_forms = {f: c for f, c in form_counts.items() if not f.isascii()}
        bare_forms = {f: c for f, c in form_counts.items() if f.isascii()}
        if not diacritic_forms or not bare_forms:
            continue
        total_diacritic = sum(diacritic_forms.values())
        total_bare = sum(bare_forms.values())
        # Trigger when the accented spelling is established (>=3 uses and >=3x bare uses) and bare uses are rare (<=3)
        if total_diacritic >= 3 and total_bare <= 3 and total_diacritic >= total_bare * 3:
            dominant_form = max(diacritic_forms.items(), key=lambda kv: kv[1])[0]
            for bare_form in bare_forms:
                for pnum, bid in locations[(stem, bare_form)]:
                    items.append(
                        ReviewItem(
                            page_number=pnum,
                            severity="review",
                            category="orthographic_diacritic_drift",
                            message=(
                                f"Token {bare_form!r} appears without diacritics here, whereas this volume "
                                f"consistently prints {dominant_form!r} ({total_diacritic} occurrences)."
                            ),
                            expected_action="Check scan to see whether diacritics were printed or dropped by the model.",
                            validator="orthographic_drift",
                            block_id=bid,
                        )
                    )
    return items


def count_latin_diacritics_nfd(text: str) -> int:
    """Count non-Indic NFD combining diacritics (macrons, underdots, acutes, circumflexes) in `text`."""
    decomposed = unicodedata.normalize("NFD", text or "")
    count = 0
    prev_latin = False
    for ch in decomposed:
        if unicodedata.combining(ch):
            if prev_latin and ch in ALLOWED_COMBINING:
                count += 1
        elif ch.isalpha():
            prev_latin = script_of_codepoint(ord(ch)) == "latin"
        else:
            prev_latin = False
    return count


def should_veto_rescue_diacritic_loss(baseline_text: str, rescue_text: str) -> bool:
    """Veto an alternate-route rescue when it strips >=40% of Latin transliteration diacritics."""
    base_marks = count_latin_diacritics_nfd(baseline_text)
    if base_marks < 5:
        return False
    rescue_marks = count_latin_diacritics_nfd(rescue_text)
    return rescue_marks < int(base_marks * 0.6)


def _strip_latin_diacritics(token: str) -> str:
    decomposed = unicodedata.normalize("NFD", token)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _scan_codepoints(text: str, declared: frozenset[str]):
    norm = nfc_text(text)
    prev = " "
    for idx, ch in enumerate(norm):
        if ch in {"\n", "\r", "\t"}:
            prev = " "
            continue
        code = ord(ch)
        if code < 32 or code == 127 or 0x0080 <= code <= 0x009F:
            yield f"Control character U+{code:04X} in block text."
            prev = ch
            continue
        if code == 0xFFFD:
            yield "Unicode replacement character U+FFFD (mojibake/decoding loss) in block text."
            prev = ch
            continue
        if (0xE000 <= code <= 0xF8FF) or (0xF0000 <= code <= 0x10FFFF):
            yield f"Private Use Area codepoint U+{code:04X} (unmapped legacy font glyph)."
            prev = ch
            continue
        if ch.isascii() or ch.isspace():
            prev = ch
            continue
        name = unicodedata.name(ch, "")
        decl = declarable_scripts_of(ch)
        if decl and not decl.isdisjoint(declared):
            prev = ch
            continue
        if (
            ch in SUSPICIOUS_LATIN_CODEPOINTS
            or decl
            or script_of_codepoint(code) == "cyrillic"
            or (ch.isalpha() and script_of_codepoint(code) not in NATIVE_ALLOWED_SCRIPTS)
            or (0x1380 <= code <= 0x139F)
        ):
            hint = f" (likely meant {LOOKALIKE_TARGETS[ch]!r})" if ch in LOOKALIKE_TARGETS else ""
            yield f"Suspicious codepoint U+{code:04X} {name}{hint}."
            prev = ch
            continue
        if unicodedata.combining(ch):
            if prev.isspace():
                yield f"Orphaned combining mark U+{code:04X} {name}."
            elif ch not in ALLOWED_COMBINING and unicodedata.name(prev, "").startswith("LATIN"):
                yield f"Unexpected combining mark U+{code:04X} {name} on Latin base."
            prev = ch
            continue
        if ch == "Ġ":
            nxt = norm[idx + 1] if idx + 1 < len(norm) else ""
            if (
                prev.isalpha()
                and script_of_codepoint(ord(prev)) == "latin"
                and prev not in _LATIN_VOWELS
                and not (nxt.isalpha() and nxt in _LATIN_VOWELS)
            ):
                yield f"Out-of-alphabet Latin character U+{code:04X} {name} (likely meant 'Ī')."
                prev = ch
                continue
        if name.startswith("LATIN") and ch not in TRANSLITERATION_LATIN and ch not in PALEOGRAPHIC_RECORD_TYPE_LATIN:
            hint = f" (likely meant {LOOKALIKE_TARGETS[ch]!r})" if ch in LOOKALIKE_TARGETS else ""
            yield f"Out-of-alphabet Latin character U+{code:04X} {name}{hint}."
        prev = ch


def _detect_combining_garble(text: str) -> str | None:
    """Script-aware garble guard: Indic matras/viramas are legitimate, cross-script/Latin residual sprays are garble."""
    for line in text.splitlines():
        tokens = [tok for tok in line.split() if any(c.isalpha() for c in tok)]
        if len(tokens) < 4:
            continue
        marked = [tok for tok in tokens if _token_has_foreign_combining(tok)]
        if len(marked) >= 4 and (len(marked) / len(tokens)) >= 0.6:
            seg = line.strip()
            return seg if len(seg) <= 80 else seg[:77] + "..."
    return None


def _token_has_foreign_combining(token: str) -> bool:
    base_script: str | None = None
    combining_run = 0
    for ch in nfc_text(token):
        if ch in {"\u200c", "\u200d"}:
            # ZWNJ / ZWJ are standard in Indic half-forms, Malayalam chillu, and Perso-Arabic orthography
            continue
        cat = unicodedata.category(ch)
        if cat.startswith("M"):
            is_nonspacing = cat == "Mn"
            if is_nonspacing:
                combining_run += 1
            if base_script is None:
                return True
            if base_script == "latin":
                # Single allowed scholarly transliteration mark on Latin (e.g. ISO 15919 r̥, n̄, k̲, s̱) is valid;
                # foreign marks or stacked uncomposed mark sprays (>=2) indicate garble.
                if ch not in ALLOWED_COMBINING or combining_run >= 2:
                    return True
            else:
                mark_script = script_of_codepoint(ord(ch))
                # U+0951..U+0954 & U+1CD0..U+1CFF Vedic accents legitimately attach to Indic scripts
                if mark_script is None:
                    return True
                if mark_script != base_script and not (0x0951 <= ord(ch) <= 0x0954 or 0x1CD0 <= ord(ch) <= 0x1CFF):
                    return True
        elif ch.isalpha():
            base_script = script_of_codepoint(ord(ch))
            combining_run = 0
        else:
            base_script = None
            combining_run = 0
    return False


_SHARED_INDIC_PUNCTUATION = frozenset({0x0964, 0x0965})


def _validate_indic_script_consistency(blocks: list[dict[str, Any]]) -> list[ReviewItem]:
    """Flag single tokens fusing two different Indic scripts (classic OCR script-slip)."""
    items: list[ReviewItem] = []
    for blk in blocks:
        pnum = int(blk["page_number"])
        bid = str(blk["block_id"])
        for token in str(blk.get("plain_text") or "").split():
            indic_scripts = {
                name
                for ch in token
                if ord(ch) not in _SHARED_INDIC_PUNCTUATION
                for name, low, high in INDIC_SCRIPT_RANGES
                if low <= ord(ch) <= high
            }
            if len(indic_scripts) > 1:
                items.append(
                    ReviewItem(
                        page_number=pnum,
                        severity="review",
                        category="fused_indic_scripts",
                        message=f"Token {token!r} mixes multiple Indic scripts ({', '.join(sorted(indic_scripts))}).",
                        expected_action="Inspect scan for Devanagari/Bengali/Gurmukhi script slip.",
                        validator="script_validator",
                        block_id=bid,
                    )
                )
                break
    return items


def _validate_latin_homoglyphs(blocks: list[dict[str, Any]]) -> list[ReviewItem]:
    """Flag single tokens mixing Latin characters with Greek/Cyrillic homoglyphs,
    plus isolated `ḿ` vs `ṁ` anusvara OCR slips in volumes that consistently use `ṁ`.
    """
    items: list[ReviewItem] = []
    overdot_m_count = 0
    acute_m_occurrences: list[tuple[int, str, str]] = []
    for blk in blocks:
        if blk.get("type") in {"scanner_residue", "noise"}:
            continue
        pnum = int(blk["page_number"])
        bid = str(blk["block_id"])
        txt = nfc_text(str(blk.get("plain_text") or ""))
        overdot_m_count += txt.count("ṁ") + txt.count("Ṁ")
        for token in _WORD_RE.findall(txt):
            if "ḿ" in token or "Ḿ" in token:
                acute_m_occurrences.append((pnum, bid, token))
            scripts = {s for ch in token if ch.isalpha() if (s := script_of_codepoint(ord(ch))) is not None}
            if "latin" in scripts and len(scripts) > 1:
                items.append(
                    ReviewItem(
                        page_number=pnum,
                        severity="review",
                        category="script_anomaly",
                        message=f"Token {token!r} mixes Latin with {', '.join(sorted(scripts - {'latin'}))} script(s).",
                        expected_action="Inspect scan for cross-script OCR homoglyph substitution.",
                        validator="script_validator",
                        block_id=bid,
                    )
                )
                break
    # Fleet's 19th-c. notation uses `ḿ` consistently, whereas modern IAST uses `ṁ`; if a volume has >= 8 `ṁ`
    # and only 1–2 isolated `ḿ` tokens (classic OCR misread of overdot `ṁ` as acute `ḿ`), flag for scan check!
    if overdot_m_count >= 8 and 1 <= len(acute_m_occurrences) <= 2:
        for pnum, bid, tok in acute_m_occurrences:
            items.append(
                ReviewItem(
                    page_number=pnum,
                    severity="review",
                    category="orthographic_diacritic_drift",
                    message=(
                        f"Token {tok!r} uses acute 'ḿ' in a volume with {overdot_m_count} overdot 'ṁ' occurrences "
                        "(likely OCR confusion for anusvara 'ṁ')."
                    ),
                    expected_action="Verify on scan whether glyph is overdot 'ṁ' or Fleet's acute 'ḿ'.",
                    validator="orthographic_drift",
                    block_id=bid,
                )
            )
    return items

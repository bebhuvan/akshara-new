"""Colonial & Indian statistical numeral parser (Indian lakh/crore commas, vulgar fractions, Rs.a.p., £.s.d.)."""

from __future__ import annotations

import re

_EMPTY_CELL_RE = re.compile(r"^[\s.–—\-…*†‡§‖¶]*$")
_STRIP_DECOR_RE = re.compile(r"[\s,£$₹\u09f2\u09f3*†‡§‖¶]|(?:^|\s)(?:Rs|rs|Re|xs|Zer|Pag)\.?")
_STRIP_NON_COMMA_DECOR_RE = re.compile(r"[\s£$₹\u09f2\u09f3*†‡§‖¶]|(?:^|\s)(?:Rs|rs|Re|xs|Zer|Pag)\.?")
_UNAMBIGUOUS_EURO_DECIMAL_RE = re.compile(r"^-?(?:0,\d+|\d+,\d{4,})$")
_CONTEXTUAL_EURO_DECIMAL_RE = re.compile(r"^-?\d+,\d*$")
_SEPARATE_NUMBERS_RE = re.compile(r"\d\s+\d")
_COMMA_SPACE_NUM_RE = re.compile(r"\d,\s+\d")
_COMMA_SPACE_EDGE_DECOR_RE = re.compile(
    r"^(?:[\s£$₹\u09f2\u09f3*†‡§‖¶+]|(?:Rs|rs|Re|xs|Zer|Pag)\.?)+|"
    r"(?:[\s£$₹\u09f2\u09f3*†‡§‖¶.])+$"
)
_INDIAN_GROUPED_NUM_RE = re.compile(r"^-?\d{1,2}(?:,\s*\d{2})+,\s*\d{3}(?:\.\d+)?$")
# Reject inconsistent mixed grouping separators where a period substitutes for a thousands comma
# (e.g. "23.932,000" -> never 23.932; "15,000.000" / "27,346.128" / "3,46.697" -> never 15000.0 / 27346.128).
_MIXED_GROUPING_SEP_RE = re.compile(r"\d\.\d+,|,\d{2,3}\.\d{3}(?!\d)")
_NUMBER_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
# Single-cell compound currency e.g. "Rs. 12-8-6", "12/8/6", or "£ 4 12 6" (matching separator style)
_COMPOUND_TRIPLET_RE = re.compile(
    r"^\s*(?:(Rs\.?|£)\s*)?(\d+)\s*(-|/|\s+)\s*(\d{1,2})\s*\3\s*(\d{1,2})\s*$",
    re.IGNORECASE,
)
_ANNAS_PIES_PAIR_RE = re.compile(r"^\s*(\d{1,2})\s*(?:-|/|\s+)\s*(\d{1,2})\s*$")
_ASCII_FRACTION_RE = re.compile(
    r"^\s*(?:(?:Rs\.?|£)\s*)?(?:(-?\d[\d,]*)\s+)?(\d{1,3})\s*[/\u2044\u2215]\s*(\d{1,4})\s*$",
    re.IGNORECASE,
)

_VULGAR_FRACTIONS: dict[str, float] = {
    "¼": 0.25,
    "½": 0.5,
    "¾": 0.75,
    "⅓": 1 / 3,
    "⅔": 2 / 3,
    "⅕": 0.2,
    "⅖": 0.4,
    "⅗": 0.6,
    "⅘": 0.8,
    "⅙": 1 / 6,
    "⅚": 5 / 6,
    "⅛": 0.125,
    "⅜": 0.375,
    "⅝": 0.625,
    "⅞": 0.875,
}
_BENGALI_CURRENCY_FRACTIONS: dict[str, float] = {
    "\u09f4": 1 / 16.0,  # ৴ (1 anna)
    "\u09f5": 2 / 16.0,  # ৵ (2 annas)
    "\u09f6": 3 / 16.0,  # ৶ (3 annas)
    "\u09f7": 4 / 16.0,  # ৷ (4 annas / 1/4)
    "\u09f8": 12 / 16.0,  # ৸ (12 annas / 3/4)
}
_OCR_DIGIT_LOOKALIKES = str.maketrans({"I": "1", "l": "1", "|": "1", "O": "0", "o": "0"})


def _is_dual_dated_year(whole_s: str, num_s: str, den_s: str, num_i: int, den_i: int) -> bool:
    """Reject dual-dated historical years (`15 19/20`, `16 89/90`, `140 7/8`, `135 0/1`)."""
    if (
        len(whole_s) == 2
        and 14 <= int(whole_s) <= 19
        and len(num_s) == 2
        and len(den_s) == 2
        and (den_i == num_i + 1 or (num_s == "99" and den_s == "00"))
    ):
        return True
    return (
        len(whole_s) == 3
        and whole_s[0] == "1"
        and len(num_s) == 1
        and len(den_s) == 1
        and (den_i == num_i + 1 or (num_s == "9" and den_s == "0"))
        and (num_i, den_i) not in {(1, 2), (2, 3), (3, 4)}
    )


def _try_parse_ascii_fraction(text: str) -> tuple[bool, float | None]:
    m_frac = _ASCII_FRACTION_RE.match(text)
    if not m_frac:
        return False, None
    whole_s, num_s, den_s = m_frac.groups()
    num_i, den_i = int(num_s), int(den_s)
    if whole_s and whole_s.isdigit() and _is_dual_dated_year(whole_s, num_s, den_s, num_i, den_i):
        return True, None
    if 0 < num_i < den_i <= 1000:
        whole_v = float(whole_s.replace(",", "")) if whole_s else 0.0
        f_val = num_i / float(den_i)
        return True, (whole_v - f_val if whole_v < 0 else whole_v + f_val)
    return False, None


def _try_parse_compound_currency(text: str, currency_hint: str) -> float | None:
    if currency_hint == "annas_pies":
        m_ap = _ANNAS_PIES_PAIR_RE.match(text)
        if m_ap:
            annas_i, pies_i = int(m_ap.group(1)), int(m_ap.group(2))
            if annas_i < 16 and pies_i < 12:
                return (annas_i / 16.0) + (pies_i / 192.0)

    # Compound triplets e.g. "Rs. 12-8-6" or "4 12 6" apply only with an explicit currency symbol or currency column
    m_trip = _COMPOUND_TRIPLET_RE.match(text)
    if m_trip:
        symbol, major_s, _sep, mid_s, minor_s = m_trip.groups()
        if symbol or currency_hint in {"Rs", "GBP"}:
            major, mid, minor = int(major_s), int(mid_s), int(minor_s)
            is_sterling = bool(symbol and "£" in symbol) or currency_hint == "GBP"
            if is_sterling and mid < 20 and minor < 12:
                return major + (mid / 20.0) + (minor / 240.0)
            if not is_sterling and mid < 16 and minor < 12:
                return major + (mid / 16.0) + (minor / 192.0)
    return None


def _extract_vulgar_and_bengali_fractions(text: str) -> tuple[str, float]:
    frac_bonus = 0.0
    for ch, val in _VULGAR_FRACTIONS.items():
        if ch in text:
            frac_bonus += val
            text = text.replace(ch, "")
    if any("\u09f4" <= c <= "\u09f9" for c in text):
        for ch, val in _BENGALI_CURRENCY_FRACTIONS.items():
            if ch in text:
                frac_bonus += val * text.count(ch)
                text = text.replace(ch, "")
        text = text.replace("\u09f9", "")
        text = re.sub(r"/[-=]*$", "", text)
    return text, frac_bonus


def is_unambiguous_euro_decimal_cell(cell: str) -> bool:
    """Return True when `cell` uses an unambiguous European decimal comma (`0,2144` or `32,311875`)."""
    text = str(cell or "").strip()
    if not text or "\n" in text or "." in text or "\u00b7" in text:
        return False
    text = re.sub(r"^[\u2212\u2013\u2014]\s*(?=\d)", "-", text)
    text = re.sub(r"^-\s+(?=\d)", "-", text)
    text = re.sub(r"^\+\s*(?=\d)", "", text)
    text, _ = _extract_vulgar_and_bengali_fractions(text)
    if _SEPARATE_NUMBERS_RE.search(text) or _COMMA_SPACE_NUM_RE.search(text):
        return False
    no_comma_decor = _STRIP_NON_COMMA_DECOR_RE.sub("", text).strip().lstrip(",").rstrip(".")
    return bool(_UNAMBIGUOUS_EURO_DECIMAL_RE.match(no_comma_decor))


def parse_colonial_number(
    cell: str,
    *,
    currency_hint: str = "Rs",
    decimal_comma: bool = False,
) -> float | None:
    """Parse standard numerals, Indian lakh/crore commas, European decimal commas, vulgar fractions, or Rs.a.p. / £.s.d. triplets."""
    text = cell.strip()
    if "<fraction" in text.lower():
        text = re.sub(r"(?<=\d)<fraction\b[^>]*>", " ", text, flags=re.IGNORECASE)
        text = re.sub(r"</?fraction\b[^>]*>", "", text, flags=re.IGNORECASE).strip()
    if not text or _EMPTY_CELL_RE.match(text):
        return 0.0

    # Normalize British raised decimal middot (`25·6` -> `25.6`, trailing `25·` -> `25`) and Unicode signs
    text = re.sub(r"(?<=\d)\u00b7(?=\d)", ".", text)
    text = re.sub(r"(?<=\d)\u00b7(?=\s*[*†‡§‖¶]*$)", "", text)
    text = re.sub(r"^[\u2212\u2013\u2014]\s*(?=\d)", "-", text)
    text = re.sub(r"^-\s+(?=\d)", "-", text)
    text = re.sub(r"^\+\s*(?=\d)", "", text)

    # Multi-line cells in colonial Parliamentary ledgers (e.g. "137,196\n*551" or "†688,707\n*15,600"):
    # never concatenate newline-separated digits into a 10-digit monster; instead, if every line is a valid
    # ledger figure (such as regular pay + `*` exchange/acting allowance), sum the stacked line entries.
    if "\n" in text:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if len(lines) > 1:
            line_vals = [
                parse_colonial_number(ln, currency_hint=currency_hint, decimal_comma=decimal_comma) for ln in lines
            ]
            if all(v is not None for v in line_vals):
                return float(sum(v for v in line_vals if v is not None))
            return None

    handled_frac, frac_val = _try_parse_ascii_fraction(text)
    if handled_frac:
        return frac_val

    compound_val = _try_parse_compound_currency(text, currency_hint)
    if compound_val is not None:
        return compound_val

    text, frac_bonus = _extract_vulgar_and_bengali_fractions(text)

    # Never concatenate whitespace-separated distinct numbers (e.g. "1,234 5,678" or "1895 96")
    # or comma-space lists ("85, 152", "151, 160, 199"); keep only valid spaced Indian lakh/crore grouping.
    if _SEPARATE_NUMBERS_RE.search(text):
        return None
    if _COMMA_SPACE_NUM_RE.search(text):
        edge_clean = _COMMA_SPACE_EDGE_DECOR_RE.sub("", text).strip()
        if not _INDIAN_GROUPED_NUM_RE.match(edge_clean):
            return None
    if _MIXED_GROUPING_SEP_RE.search(text):
        return None

    # European decimal commas (`0,2144`, `32,311875`, or contextual `773,4` / `1,481` inside a `dec.` column):
    # only single-comma tokens without periods qualify, preserving Indian lakhs (`1,05,184`, `26,35`).
    if "." not in text:
        no_comma_decor = _STRIP_NON_COMMA_DECOR_RE.sub("", text).strip().lstrip(",")
        if _UNAMBIGUOUS_EURO_DECIMAL_RE.match(no_comma_decor) or (
            decimal_comma and _CONTEXTUAL_EURO_DECIMAL_RE.match(no_comma_decor)
        ):
            euro_clean = no_comma_decor.rstrip(",").replace(",", ".")
            if _NUMBER_RE.match(euro_clean):
                val = float(euro_clean)
                return val - frac_bonus if val < 0 else val + frac_bonus

    cleaned = _STRIP_DECOR_RE.sub("", text).strip().rstrip(".")
    if not cleaned:
        return frac_bonus if frac_bonus > 0 else None
    if not _NUMBER_RE.match(cleaned):
        return None
    val = float(cleaned)
    return val - frac_bonus if val < 0 else val + frac_bonus


def _try_ocr_digit_repair(cell: str) -> tuple[str, float] | None:
    """Detect OCR letter-for-digit confusions like `I,240` or `8o` inside an otherwise numeric column."""
    stripped = cell.strip()
    if not stripped or not any(ch in stripped for ch in "Il|Oo"):
        return None
    # Must already contain at least one real digit or comma+digits so prose words like "In" or "On" never match
    if not any(ch.isdigit() for ch in stripped):
        return None
    repaired = stripped.translate(_OCR_DIGIT_LOOKALIKES)
    if repaired == stripped:
        return None
    parsed = parse_colonial_number(repaired)
    if parsed is None:
        return None
    return repaired, parsed

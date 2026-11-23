"""The house typeface, carried inside every EPUB and PDF so no reader or build machine substitutes another.

Newsreader (SIL Open Font License 1.1, `assets/fonts/newsreader/OFL.txt`) is the face akshara.ink
sets its books in. The files are the site's own cuts: Latin, the accented letters the books use,
and the rest of Latin Extended, each with the unicode-range the site declares, so a renderer only
reaches for a file a page needs. Scripts Newsreader lacks fall through to Noto Serif. See D50.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


_LATIN = (
    "U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+2000-206F, U+2074, "
    "U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD"
)
_EXT_COMMON = (
    "U+0100-0101, U+0103-0104, U+010D, U+0111-0113, U+0115, U+0119, U+0120-0121, U+0127, U+0129-012B, "
    "U+0131, U+0142, U+0144, U+0146, U+014C-014D, U+014F-0151, U+0153, U+0155, U+0158-015B, U+0169-016B, "
    "U+016D, U+017F-0180, U+021B, U+0304, U+0308, U+1E0C-1E0D, U+1E24-1E25, U+1E33, U+1E37, U+1E3B, "
    "U+1E41, U+1E43, U+1E45-1E47, U+1E5A-1E5B, U+1E5D, U+1E5F, U+1E62-1E63, U+1E6C-1E6D, U+1E6F, U+1E93, "
    "U+1E95, U+1EF5, U+2020, U+20A8, U+20B9, U+2113, U+A751, U+A753, U+A75B, U+A76B, U+A76D"
)
_LATIN_EXT = (
    "U+0102, U+0105-010C, U+010E-0110, U+0114, U+0116-0118, U+011A-011F, U+0122-0126, U+0128, "
    "U+012C-0130, U+0132-0141, U+0143, U+0145, U+0147-014B, U+014E, U+0152, U+0154, U+0156-0157, "
    "U+015C-0168, U+016C, U+016E-017E, U+0181-021A, U+021C-02AF, U+0329, U+1E00-1E0B, U+1E0E-1E23, "
    "U+1E26-1E32, U+1E34-1E36, U+1E38-1E3A, U+1E3C-1E40, U+1E42, U+1E44, U+1E48-1E59, U+1E5C, U+1E5E, "
    "U+1E60-1E61, U+1E64-1E6B, U+1E6E, U+1E70-1E92, U+1E94, U+1E96-1E9F, U+1EF2-1EF4, U+1EF6-1EFF, "
    "U+20A0-20A7, U+20A9-20AB, U+20AD-20B8, U+20BA-20C0, U+2C60-2C7F, U+A720-A750, U+A752, U+A754-A75A, "
    "U+A75C-A76A, U+A76C, U+A76E-A7FF"
)

HOUSE_FAMILY = "Newsreader"
# What follows the house face in every stack: Indic, Perso-Arabic and other scripts, then the
# reader's own serif.
SCRIPT_FALLBACKS = (
    '"Noto Serif", "Noto Serif Devanagari", "Noto Serif Bengali", "Noto Serif Tamil", '
    '"Noto Serif Kannada", "Noto Serif Telugu", "Noto Serif Gujarati", "Noto Naskh Arabic", '
    '"Noto Serif Hebrew", Georgia, serif'
)
FONT_STACK = f'"{HOUSE_FAMILY}", {SCRIPT_FALLBACKS}'


@dataclass(frozen=True)
class HouseFont:
    file_name: str
    style: str
    unicode_range: str


HOUSE_FONTS: tuple[HouseFont, ...] = (
    HouseFont("newsreader-normal-400-700-latin.woff2", "normal", _LATIN),
    HouseFont("newsreader-normal-ext-common.woff2", "normal", _EXT_COMMON),
    HouseFont("newsreader-normal-400-700-latin-ext.woff2", "normal", _LATIN_EXT),
    HouseFont("newsreader-italic-400-700-latin.woff2", "italic", _LATIN),
    HouseFont("newsreader-italic-ext-common.woff2", "italic", _EXT_COMMON),
    HouseFont("newsreader-italic-400-700-latin-ext.woff2", "italic", _LATIN_EXT),
)


def house_font_dir() -> Path:
    # The fonts ship with the code, like the schemas, so they come from this checkout whatever
    # repository root a compile is pointed at.
    return Path(__file__).resolve().parents[3] / "assets" / "fonts" / "newsreader"


def house_font_files() -> list[Path]:
    """The font files, failing loudly if one is missing: a silent fallback is the bug this fixes."""
    base = house_font_dir()
    files = [base / f.file_name for f in HOUSE_FONTS]
    missing = [p for p in files if not p.is_file()]
    if missing:
        raise FileNotFoundError(f"House font files missing: {[str(p) for p in missing]}")
    return files


def font_face_css(url_for: dict[str, str]) -> str:
    """@font-face rules, with each file's URL given by `url_for[file_name]`."""
    rules = []
    for f in HOUSE_FONTS:
        rules.append(
            f'@font-face {{ font-family: "{HOUSE_FAMILY}"; font-style: {f.style}; font-weight: 200 800; '
            f'src: url("{url_for[f.file_name]}") format("woff2"); unicode-range: {f.unicode_range}; }}'
        )
    return "\n".join(rules)

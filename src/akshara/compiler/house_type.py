"""The house typeface, carried inside every reading form so no reader or machine substitutes another.

EB Garamond (SIL Open Font License 1.1, `assets/fonts/ebgaramond/OFL.txt`) is the only free book face
found that sets every accented letter the library uses (the transliteration letters ṛ ṣ ṭ ḍ ṇ ḥ ṃ ṁ among
them) and has true small capitals and old-style figures (D61). The Typst PDF reads the master files;
the EPUB and the one-page HTML carry WOFF2 cuts holding only the letters that book uses.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any, cast

HOUSE_FAMILY = "EB Garamond"
# Scripts EB Garamond lacks (Devanagari, Bengali, Perso-Arabic and the rest) fall through to Noto Serif.
FONT_STACK = (
    '"EB Garamond", "Noto Serif", "Noto Serif Devanagari", "Noto Serif Bengali", "Noto Serif Tamil", '
    '"Noto Serif Kannada", "Noto Serif Telugu", "Noto Serif Gujarati", "Noto Serif Hebrew", "Noto Naskh Arabic", Georgia, serif'
)
MASTER_FILES = {"normal": "EBGaramond.ttf", "italic": "EBGaramond-Italic.ttf"}
# OpenType features the books need: kerning, ligatures, small capitals (also from capitals), old-style
# and lining figures, superscripts, and mark positioning for stacked accents.
LAYOUT_FEATURES = ["kern", "liga", "smcp", "c2sc", "onum", "lnum", "pnum", "tnum", "sups", "ccmp", "mark", "mkmk"]
# Characters a reading form adds around the book's own text (rules, arrows, dashes, quotation marks).
FURNITURE_CHARS = "0123456789–—‘’“”…·↩ ↑§¶*†‡"


def house_font_dir() -> Path:
    # The fonts ship with the code, like the schemas, so they come from this checkout whatever
    # repository root a compile is pointed at.
    return Path(__file__).resolve().parents[3] / "assets" / "fonts" / "ebgaramond"


def house_font_files() -> dict[str, Path]:
    """The master font files by style, failing loudly if one is missing: a silent fallback is the bug this fixes."""
    base = house_font_dir()
    files = {style: base / name for style, name in MASTER_FILES.items()}
    missing = [str(p) for p in files.values() if not p.is_file()]
    if missing:
        raise FileNotFoundError(f"House font files missing: {missing}")
    return files


def subset_woff2(text: str) -> dict[str, bytes]:
    """WOFF2 cuts of the house face holding only the characters in `text`, by style."""
    from fontTools import subset

    chars = sorted(set(text) | set(FURNITURE_CHARS))
    out: dict[str, bytes] = {}
    for style, path in house_font_files().items():
        opts = subset.Options()
        opts.flavor = "woff2"
        opts.layout_features = LAYOUT_FEATURES
        opts.name_IDs = cast(Any, ["*"])
        opts.notdef_outline = True
        font = subset.load_font(str(path), opts)
        subsetter = subset.Subsetter(opts)
        subsetter.populate(unicodes=[ord(c) for c in chars])
        subsetter.subset(font)
        buf = io.BytesIO()
        subset.save_font(font, buf, opts)
        out[style] = buf.getvalue()
    return out


def font_face_css(url_for_style: dict[str, str]) -> str:
    """@font-face rules for the house face, with each style's URL given by `url_for_style`."""
    return "\n".join(
        f'@font-face{{font-family:"{HOUSE_FAMILY}";font-style:{style};font-weight:400 800;font-display:swap;'
        f'src:url("{url}") format("woff2")}}'
        for style, url in url_for_style.items()
    )

"""The house typeface and conditional multi-script / paleographic fallback faces.

EB Garamond (SIL Open Font License 1.1, `assets/fonts/ebgaramond/OFL.txt`) is the primary book face,
setting Latin, Greek, and IAST transliteration (`ṛ ṣ ṭ ḍ ṇ ḥ ṃ ṁ`) with true small capitals and
old-style figures (D61). Scripts and paleographic glyphs EB Garamond lacks (Record Type `ꝭ`/`ꝓ`,
Devanagari, Bengali, Gujarati, Tamil, Perso-Arabic, Hebrew) fall through to vendored SIL OFL 1.1
Noto faces (`assets/fonts/noto/`), subsetted to WOFF2 ONLY when a book actually uses their codepoints.
"""

from __future__ import annotations

import functools
import io
import unicodedata
from pathlib import Path
from typing import Any, cast

HOUSE_FAMILY = "EB Garamond"
FONT_STACK = (
    '"EB Garamond", "Noto Serif", "Noto Serif Devanagari", "Noto Serif Bengali", "Noto Serif Gujarati", '
    '"Noto Serif Tamil", "Noto Serif Kannada", "Noto Serif Telugu", "Noto Serif Hebrew", "Noto Naskh Arabic", Georgia, serif'
)
MASTER_FILES = {"normal": "EBGaramond.ttf", "italic": "EBGaramond-Italic.ttf"}

# Ordered `(slug, css_family, filename)` specs for conditional auxiliary WOFF2 subsetting.
AUX_FONT_SPECS: tuple[tuple[str, str, str], ...] = (
    ("noto-serif", "Noto Serif", "NotoSerif-Regular.ttf"),
    ("noto-devanagari", "Noto Serif Devanagari", "NotoSerifDevanagari-Regular.ttf"),
    ("noto-bengali", "Noto Serif Bengali", "NotoSerifBengali-Regular.ttf"),
    ("noto-gujarati", "Noto Serif Gujarati", "NotoSerifGujarati-Regular.ttf"),
    ("noto-tamil", "Noto Serif Tamil", "NotoSerifTamil-Regular.ttf"),
    ("noto-arabic", "Noto Naskh Arabic", "NotoNaskhArabic-Regular.ttf"),
    ("noto-hebrew", "Noto Serif Hebrew", "NotoSerifHebrew-Regular.ttf"),
)
AUX_FAMILY_BY_SLUG: dict[str, str] = {slug: fam for slug, fam, _ in AUX_FONT_SPECS}

# OpenType features the house face needs: kerning, ligatures, small capitals (also from capitals), old-style
# and lining figures, superscripts, and mark positioning for stacked accents.
LAYOUT_FEATURES = ["kern", "liga", "smcp", "c2sc", "onum", "lnum", "pnum", "tnum", "sups", "ccmp", "mark", "mkmk"]
# Characters a reading form adds around the book's own text (rules, arrows, dashes, quotation marks).
FURNITURE_CHARS = "0123456789–—‘’“”…·↩ ↑§¶*†‡"


def house_font_dir() -> Path:
    return Path(__file__).resolve().parents[3] / "assets" / "fonts" / "ebgaramond"


def noto_font_dir() -> Path:
    return Path(__file__).resolve().parents[3] / "assets" / "fonts" / "noto"


def house_font_files() -> dict[str, Path]:
    """The master font files by style, failing loudly if one is missing."""
    base = house_font_dir()
    files = {style: base / name for style, name in MASTER_FILES.items()}
    missing = [str(p) for p in files.values() if not p.is_file()]
    if missing:
        raise FileNotFoundError(f"House font files missing: {missing}")
    return files


def noto_font_files() -> dict[str, Path]:
    """The vendored SIL OFL 1.1 Noto fallback font files by slug, failing loudly if one is missing."""
    base = noto_font_dir()
    files = {slug: base / fname for slug, _, fname in AUX_FONT_SPECS}
    missing = [str(p) for p in files.values() if not p.is_file()]
    if missing:
        raise FileNotFoundError(f"Noto auxiliary font files missing: {missing}")
    return files


@functools.lru_cache(maxsize=1)
def _cached_cmaps() -> tuple[frozenset[int], dict[str, frozenset[int]]]:
    from fontTools.ttLib import TTFont

    eb_tt = TTFont(str(house_font_files()["normal"]), lazy=True)
    eb_cmap = frozenset((eb_tt.getBestCmap() or {}).keys())
    eb_tt.close()

    aux_cmaps: dict[str, frozenset[int]] = {}
    for slug, path in noto_font_files().items():
        tt = TTFont(str(path), lazy=True)
        aux_cmaps[slug] = frozenset((tt.getBestCmap() or {}).keys())
        tt.close()
    return eb_cmap, aux_cmaps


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


def subset_aux_woff2(text: str) -> dict[str, bytes]:
    """Conditionally subset ONLY those auxiliary Noto faces needed for non-EB-Garamond codepoints in `text`.

    Pure English, IAST transliteration, and Greek books return `{}` (`0` extra WOFF2 files).
    """
    if not text:
        return {}
    eb_cmap, aux_cmaps = _cached_cmaps()
    missing_cps = {
        ord(ch)
        for ch in set(text)
        if ord(ch) > 0x7F and not ch.isspace() and unicodedata.category(ch) != "Cf" and ord(ch) not in eb_cmap
    }
    if not missing_cps:
        return {}

    # When a non-EB-Garamond combining mark (e.g. U+0360 `o͠r`) attaches to a base letter, include that base letter
    # in the auxiliary subset so OpenType mark attachment (`mark`/`mkmk`) shapes the cluster cleanly.
    combining_bases: dict[int, set[int]] = {}
    if any(unicodedata.category(chr(cp)).startswith("M") for cp in missing_cps):
        prev_cp: int | None = None
        for ch in text:
            cp = ord(ch)
            if cp in missing_cps and unicodedata.category(ch).startswith("M") and prev_cp is not None:
                combining_bases.setdefault(cp, set()).add(prev_cp)
            elif not unicodedata.category(ch).startswith("M"):
                prev_cp = cp

    from fontTools import subset

    noto_paths = noto_font_files()
    joiners = {ord("\u200c"), ord("\u200d"), ord("\u25cc")}
    remaining = set(missing_cps)
    out: dict[str, bytes] = {}
    for slug, _, _ in AUX_FONT_SPECS:
        cmap = aux_cmaps[slug]
        covered = remaining & cmap
        if not covered:
            continue
        remaining -= covered
        target_cps = set(covered) | (joiners & cmap)
        for cp in covered:
            if cp in combining_bases:
                target_cps |= combining_bases[cp] & cmap
        opts = subset.Options()
        opts.flavor = "woff2"
        opts.hinting = False
        opts.drop_tables += ["meta"]
        # Preserve all script shaping features (Indic conjuncts, Arabic joining, Hebrew cantillation/vowel points).
        opts.layout_features = ["*"]
        opts.name_IDs = cast(Any, ["*"])
        opts.notdef_outline = True
        font = subset.load_font(str(noto_paths[slug]), opts)
        subsetter = subset.Subsetter(opts)
        subsetter.populate(unicodes=sorted(target_cps))
        subsetter.subset(font)
        buf = io.BytesIO()
        subset.save_font(font, buf, opts)
        out[slug] = buf.getvalue()
        if not remaining:
            break
    return out


def font_face_css(url_for_style: dict[str, str]) -> str:
    """@font-face rules for the house face, with each style's URL given by `url_for_style`."""
    return "\n".join(
        f'@font-face{{font-family:"{HOUSE_FAMILY}";font-style:{style};font-weight:400 800;font-display:swap;'
        f'src:url("{url}") format("woff2")}}'
        for style, url in url_for_style.items()
    )


def aux_font_face_css(url_for_slug: dict[str, str]) -> str:
    """@font-face rules for any subsetted auxiliary Noto fallback faces."""
    return "\n".join(
        f'@font-face{{font-family:"{AUX_FAMILY_BY_SLUG[slug]}";font-style:normal;font-weight:400 700;'
        f'font-display:swap;src:url("{url}") format("woff2")}}'
        for slug, url in url_for_slug.items()
        if slug in AUX_FAMILY_BY_SLUG
    )

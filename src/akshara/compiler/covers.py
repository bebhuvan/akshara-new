"""8-Archetype Editorial & Archival SVG Cover Generator for Akshara Editions."""

from __future__ import annotations

import hashlib
import html
import io
import math
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image

from akshara.core.atomic import atomic_write_bytes, atomic_write_text

COVER_ARCHETYPES: dict[str, dict[str, Any]] = {
    "political_economy_ledger": {
        "label": "POLITICAL ECONOMY & AGRARIAN ARCHIVE",
        "palettes": [
            {
                "name": "Oxblood Ledger",
                "bg": "#230B10",
                "panel": "#2E1016",
                "ink": "#F7F3EA",
                "muted": "#D8C8BE",
                "accent": "#E05236",
                "rule": "#6B383F",
                "is_light": False,
            },
            {
                "name": "Prussian Treasury",
                "bg": "#101E2B",
                "panel": "#172A3B",
                "ink": "#F5F2EB",
                "muted": "#BAC8D6",
                "accent": "#D69B4E",
                "rule": "#3B5269",
                "is_light": False,
            },
            {
                "name": "Charcoal Balance",
                "bg": "#151618",
                "panel": "#1E2023",
                "ink": "#F5F3EE",
                "muted": "#B5B2AC",
                "accent": "#D9381E",
                "rule": "#3E4045",
                "is_light": False,
            },
        ],
    },
    "maritime_company_records": {
        "label": "MARITIME & FACTORY RECORDS",
        "palettes": [
            {
                "name": "Pelagic Indigo",
                "bg": "#0B1B34",
                "panel": "#112647",
                "ink": "#F7F3EA",
                "muted": "#B4C2D8",
                "accent": "#D4A359",
                "rule": "#354B6E",
                "is_light": False,
            },
            {
                "name": "Verdigris Trade",
                "bg": "#0E2725",
                "panel": "#143633",
                "ink": "#F5F2EA",
                "muted": "#B4CEC9",
                "accent": "#D69E56",
                "rule": "#335C57",
                "is_light": False,
            },
            {
                "name": "Admiralty Slate",
                "bg": "#151D2B",
                "panel": "#1D283B",
                "ink": "#F7F4EC",
                "muted": "#BAC4D4",
                "accent": "#E2593B",
                "rule": "#3B4A63",
                "is_light": False,
            },
        ],
    },
    "court_and_chronicle": {
        "label": "CHRONICLES & STATECRAFT",
        "palettes": [
            {
                "name": "Imperial Cinnabar",
                "bg": "#631712",
                "panel": "#751D17",
                "ink": "#FAF6EE",
                "muted": "#E5C7BF",
                "accent": "#E3AD5A",
                "rule": "#96463D",
                "is_light": False,
            },
            {
                "name": "Lapis Chronicle",
                "bg": "#142440",
                "panel": "#1B3054",
                "ink": "#F8F4EC",
                "muted": "#BCC7DA",
                "accent": "#DCA552",
                "rule": "#3C537A",
                "is_light": False,
            },
            {
                "name": "Basalt & Vermilion",
                "bg": "#1A1816",
                "panel": "#24211E",
                "ink": "#F7F3EB",
                "muted": "#C4BEB4",
                "accent": "#DC4826",
                "rule": "#4A443D",
                "is_light": False,
            },
        ],
    },
    "survey_and_gazetteer": {
        "label": "SURVEYS & TOPOGRAPHIC ARCHIVE",
        "palettes": [
            {
                "name": "Survey Olive",
                "bg": "#17261D",
                "panel": "#203328",
                "ink": "#F6F3EA",
                "muted": "#BAC9BF",
                "accent": "#D4A352",
                "rule": "#3C5446",
                "is_light": False,
            },
            {
                "name": "Deccan Slate",
                "bg": "#1C2126",
                "panel": "#252C33",
                "ink": "#F6F3EC",
                "muted": "#BDC4CB",
                "accent": "#D68940",
                "rule": "#424C56",
                "is_light": False,
            },
            {
                "name": "Topographic Umber",
                "bg": "#261C15",
                "panel": "#33261D",
                "ink": "#F7F3EA",
                "muted": "#CCBEB4",
                "accent": "#CE9852",
                "rule": "#574538",
                "is_light": False,
            },
        ],
    },
    "epistolary_and_speeches": {
        "label": "LETTERS, SPEECHES & DISCOURSE",
        "palettes": [
            {
                "name": "Fitzcarraldo Ultramarine",
                "bg": "#103282",
                "panel": "#163F9E",
                "ink": "#FFFFFF",
                "muted": "#C8D8FA",
                "accent": "#FFFFFF",
                "rule": "#4D72C8",
                "is_light": False,
            },
            {
                "name": "Porcelain & Cinnabar",
                "bg": "#F5F1E7",
                "panel": "#ECE6D8",
                "ink": "#111110",
                "muted": "#57534C",
                "accent": "#D9381E",
                "rule": "#CFC7B8",
                "is_light": True,
            },
            {
                "name": "Carbon & Vermilion",
                "bg": "#131312",
                "panel": "#1D1D1B",
                "ink": "#F7F4EC",
                "muted": "#B8B4AC",
                "accent": "#E04026",
                "rule": "#3A3A36",
                "is_light": False,
            },
        ],
    },
    "currency_and_finance": {
        "label": "CURRENCY, TRADE & FINANCE",
        "palettes": [
            {
                "name": "Mint Guilloche",
                "bg": "#10241C",
                "panel": "#163127",
                "ink": "#F4F6F1",
                "muted": "#B6C9BE",
                "accent": "#CDA557",
                "rule": "#34594A",
                "is_light": False,
            },
            {
                "name": "Reserve Plum",
                "bg": "#221221",
                "panel": "#2E192D",
                "ink": "#F7F2F5",
                "muted": "#CDBCC8",
                "accent": "#D29F58",
                "rule": "#573954",
                "is_light": False,
            },
        ],
    },
    "classical_and_philological": {
        "label": "CLASSICAL, VEDIC & PHILOLOGY",
        "palettes": [
            {
                "name": "Ivory & Rubric",
                "bg": "#F3EDE1",
                "panel": "#EAE2D2",
                "ink": "#121210",
                "muted": "#5C574E",
                "accent": "#B9311A",
                "rule": "#CDC3B2",
                "is_light": True,
            },
            {
                "name": "Birch & Carbon",
                "bg": "#171A18",
                "panel": "#212522",
                "ink": "#F7F3EA",
                "muted": "#C0BEB6",
                "accent": "#DF5428",
                "rule": "#414842",
                "is_light": False,
            },
        ],
    },
    "village_and_society": {
        "label": "SOCIETY, LIFE & HERITAGE",
        "palettes": [
            {
                "name": "Terracotta Loom",
                "bg": "#3A1C14",
                "panel": "#4A241A",
                "ink": "#F8F3EB",
                "muted": "#D8C0B4",
                "accent": "#DF8B50",
                "rule": "#6E4133",
                "is_light": False,
            },
            {
                "name": "Loom Indigo",
                "bg": "#1A222D",
                "panel": "#222D3C",
                "ink": "#F7F3EB",
                "muted": "#BAC4D2",
                "accent": "#D86A44",
                "rule": "#404E61",
                "is_light": False,
            },
        ],
    },
}
ARCHETYPES = COVER_ARCHETYPES

_VOL_BADGE_RE = re.compile(r"\bvol\.?[-_ ]*0*([0-9]+|[ivx]+)\b", re.I)


def resolve_cover_archetype(book_id: str, metadata: dict[str, Any] | None = None) -> str:
    """Resolve visual cover archetype from explicit metadata override or generic title/subject cues."""
    _ = book_id
    meta = metadata or {}
    explicit = str(meta.get("cover_archetype") or meta.get("archetype") or "").strip()
    if explicit in COVER_ARCHETYPES:
        return explicit

    title = str(meta.get("title") or "").lower()
    subtitle = str(meta.get("subtitle") or "").lower()
    subjects = " ".join(str(s) for s in (meta.get("subjects") or [])).lower()
    title_blob = f"{title} {subtitle}"
    blob = f"{title_blob} {subjects}"

    if any(k in blob for k in ("archival_guide", "guide to the india office", "inaugural lecture")) or any(
        k in title for k in ("speeches", "letters from", "life and letters")
    ):
        return "epistolary_and_speeches"
    if (
        any(
            k in blob
            for k in (
                "factory_records",
                "english factories",
                "letter-book",
                "letter book",
                "voyage_commissions",
                "early travels",
                "periplus",
                "east india trade",
            )
        )
        or "shipping" in title
    ):
        return "maritime_company_records"
    if any(k in title for k in ("economic history", "famine", "un-british", "debt to india", "judicial and revenue")):
        return "political_economy_ledger"
    if any(
        k in title_blob
        for k in ("mughal", "akbar", "aurangzeb", "early history of india", "comprehensive history of india")
    ) or any(k in blob for k in ("maratha confederacy", "copper-plate", "pala dynasty")):
        return "court_and_chronicle"
    if any(
        k in blob
        for k in (
            "gazetteer",
            "agrarian_survey",
            "journey from madras",
            "household_budgets",
            "bengal district",
            "tea industry",
            "canal_colonies",
            "people of india",
        )
    ):
        return "survey_and_gazetteer"
    if any(
        k in blob
        for k in (
            "currency",
            "silver_exchange",
            "public_finance",
            "opium",
            "money-lender",
            "land_alienation",
            "commerce and industry",
            "price_indices",
        )
    ):
        return "currency_and_finance"
    if any(
        k in blob
        for k in (
            "veda",
            "vedic",
            "religious movements",
            "religion of",
            "lays of ancient",
            "what can it teach",
            "sanskrit",
        )
    ):
        return "classical_and_philological"
    if any(k in blob for k in ("famine", "land_revenue", "drain_of_wealth", "permanent_settlement")):
        return "political_economy_ledger"
    return "village_and_society"


resolve_archetype = resolve_cover_archetype


def _seed_int(book_id: str) -> int:
    return int(hashlib.sha256(book_id.encode("utf-8")).hexdigest()[:8], 16)


def _wrap_text(text: str, max_chars: int, max_lines: int) -> list[str]:
    words = text.strip().split()
    if not words:
        return [""]
    lines: list[str] = []
    cur: list[str] = []
    for w in words:
        cand = " ".join([*cur, w])
        if cur and len(cand) > max_chars:
            lines.append(" ".join(cur))
            cur = [w]
            if len(lines) >= max_lines:
                break
        else:
            cur.append(w)
    if cur and len(lines) < max_lines:
        lines.append(" ".join(cur))
    elif cur and len(lines) == max_lines:
        last = lines[-1]
        if len(words) > sum(len(ln.split()) for ln in lines):
            if len(last) > max_chars - 1:
                last = last[: max_chars - 1].rstrip()
            lines[-1] = last + "…"
    return lines


def _extract_volume_badge(book_id: str, title: str) -> str:
    m = _VOL_BADGE_RE.search(f"{book_id} {title}")
    if m:
        return f"VOL. {m.group(1).upper()}"
    return ""


def _render_motif(archetype: str, pal: dict[str, Any], seed: int, year_str: str, vol_badge: str) -> str:
    acc = pal["accent"]
    rule = pal["rule"]
    panel = pal["panel"]
    ink = pal["ink"]

    if archetype == "political_economy_ledger":
        cols = "".join(
            f'<line x1="{x}" y1="220" x2="{x}" y2="1540" stroke="{rule}" stroke-width="1" stroke-opacity="0.45"/>'
            for x in (110, 760, 930, 1090)
        )
        bars = []
        for i in range(26):
            h_val = 28 + ((seed >> (i % 16)) * (i + 3) * 37) % 145
            is_hi = i % 5 == (seed % 5)
            x = 110 + i * 36
            y = 1495 - h_val
            bars.append(
                f'<rect x="{x}" y="{y}" width="24" height="{h_val}" '
                f'fill="{acc if is_hi else rule}" fill-opacity="{"0.85" if is_hi else "0.52"}"/>'
            )
        return (
            f'<rect x="72" y="72" width="1056" height="1656" fill="none" stroke="{rule}" stroke-width="2"/>'
            f'<rect x="86" y="86" width="1028" height="1628" fill="none" stroke="{rule}" stroke-width="0.9"/>'
            f'<line x1="86" y1="220" x2="1114" y2="220" stroke="{acc}" stroke-width="2.2"/>'
            f'<line x1="86" y1="228" x2="1114" y2="228" stroke="{rule}" stroke-width="1"/>'
            f"{cols}"
            f'<rect x="110" y="1310" width="980" height="205" fill="{panel}" stroke="{rule}" stroke-width="1.2"/>'
            f"{''.join(bars)}"
            f'<line x1="86" y1="1540" x2="1114" y2="1540" stroke="{rule}" stroke-width="1.5"/>'
        )

    if archetype == "maritime_company_records":
        ticks = []
        for x in range(110, 1100, 36):
            ticks.append(
                f'<line x1="{x}" y1="74" x2="{x}" y2="90" stroke="{acc}" stroke-width="1.4" stroke-opacity="0.7"/>'
            )
            ticks.append(
                f'<line x1="{x}" y1="1710" x2="{x}" y2="1726" stroke="{acc}" stroke-width="1.4" stroke-opacity="0.7"/>'
            )
        for y in range(110, 1700, 40):
            ticks.append(
                f'<line x1="74" y1="{y}" x2="90" y2="{y}" stroke="{acc}" stroke-width="1.4" stroke-opacity="0.7"/>'
            )
            ticks.append(
                f'<line x1="1110" y1="{y}" x2="1126" y2="{y}" stroke="{acc}" stroke-width="1.4" stroke-opacity="0.7"/>'
            )
        cx, cy = 890, 1295
        rays = []
        for a in range(0, 360, 15):
            rad = math.radians(a)
            r_out = 215 if a % 45 == 0 else 160
            x2 = cx + r_out * math.cos(rad)
            y2 = cy + r_out * math.sin(rad)
            rays.append(
                f'<line x1="{cx}" y1="{cy}" x2="{x2:.1f}" y2="{y2:.1f}" '
                f'stroke="{acc}" stroke-width="1.2" stroke-opacity="{"0.55" if a % 45 == 0 else "0.24"}"/>'
            )
        cartouche = ""
        if vol_badge:
            cartouche = (
                f'<rect x="112" y="1250" width="240" height="72" fill="{panel}" stroke="{acc}" stroke-width="1.6"/>'
                f'<text x="232" y="1296" text-anchor="middle" fill="{acc}" font-family="JetBrainsMono Nerd Font, Liberation Mono, monospace" '
                f'font-size="26" letter-spacing="4">{html.escape(vol_badge)}</text>'
            )
        return (
            f'<rect x="74" y="74" width="1052" height="1652" fill="none" stroke="{rule}" stroke-width="1.5"/>'
            f'<rect x="90" y="90" width="1020" height="1620" fill="none" stroke="{acc}" stroke-width="1.2" stroke-opacity="0.75"/>'
            f"{''.join(ticks)}"
            f'<line x1="90" y1="215" x2="1110" y2="215" stroke="{rule}" stroke-width="1.4"/>'
            f'<line x1="90" y1="1545" x2="1110" y2="1545" stroke="{rule}" stroke-width="1.4"/>'
            f'<circle cx="{cx}" cy="{cy}" r="185" fill="none" stroke="{rule}" stroke-width="1.2"/>'
            f'<circle cx="{cx}" cy="{cy}" r="118" fill="none" stroke="{acc}" stroke-width="1.2" stroke-opacity="0.55"/>'
            f"{''.join(rays)}{cartouche}"
        )

    if archetype == "court_and_chronicle":
        pillars = [
            f'<rect x="{120 + idx * 145}" y="{1490 - (155 - abs(3 - idx) * 24)}" width="88" height="{155 - abs(3 - idx) * 24}" '
            f'fill="{panel}" stroke="{rule}" stroke-width="1.3"/>'
            f'<line x1="{120 + idx * 145}" y1="{1490 - (155 - abs(3 - idx) * 24)}" '
            f'x2="{208 + idx * 145}" y2="{1490 - (155 - abs(3 - idx) * 24)}" stroke="{acc}" stroke-width="2.5"/>'
            for idx in range(7)
        ]
        return (
            f'<rect x="76" y="76" width="1048" height="1648" fill="none" stroke="{acc}" stroke-width="1.6" stroke-opacity="0.7"/>'
            f'<rect x="98" y="98" width="1004" height="1604" fill="none" stroke="{rule}" stroke-width="1"/>'
            f'<line x1="98" y1="225" x2="1102" y2="225" stroke="{rule}" stroke-width="1.4"/>'
            f"{''.join(pillars)}"
            f'<line x1="98" y1="1530" x2="1102" y2="1530" stroke="{acc}" stroke-width="1.6" stroke-opacity="0.75"/>'
        )

    if archetype == "survey_and_gazetteer":
        contours = []
        for idx in range(7):
            y0 = 1230 + idx * 42
            amp = 22 + (idx % 3) * 18
            contours.append(
                f'<path d="M 96 {y0} C 340 {y0 - amp}, 580 {y0 + amp}, 840 {y0 - amp // 2} S 1020 {y0 + amp // 2}, 1104 {y0 - 8}" '
                f'fill="none" stroke="{acc if idx % 2 == 0 else rule}" stroke-width="1.4" stroke-opacity="{0.55 if idx % 2 == 0 else 0.7}"/>'
            )
        crosshairs = [
            f'<line x1="{cx - 16}" y1="{cy}" x2="{cx + 16}" y2="{cy}" stroke="{acc}" stroke-width="1.4"/>'
            f'<line x1="{cx}" y1="{cy - 16}" x2="{cx}" y2="{cy + 16}" stroke="{acc}" stroke-width="1.4"/>'
            for cx, cy in ((220, 1180), (600, 1180), (980, 1180))
        ]
        return (
            f'<rect x="80" y="80" width="1040" height="1640" fill="none" stroke="{rule}" stroke-width="1.6"/>'
            f'<line x1="80" y1="220" x2="1120" y2="220" stroke="{rule}" stroke-width="1.2"/>'
            f'<line x1="80" y1="1540" x2="1120" y2="1540" stroke="{rule}" stroke-width="1.2"/>'
            f'<rect x="96" y="1140" width="1008" height="380" fill="{panel}" stroke="{rule}" stroke-width="1"/>'
            f"{''.join(crosshairs)}{''.join(contours)}"
        )

    if archetype == "epistolary_and_speeches":
        ghost_op = "0.08" if not pal["is_light"] else "0.07"
        return (
            f'<line x1="112" y1="110" x2="1088" y2="110" stroke="{rule}" stroke-width="1.5"/>'
            f'<line x1="112" y1="215" x2="1088" y2="215" stroke="{acc}" stroke-width="3"/>'
            f'<text x="1088" y="1470" text-anchor="end" fill="{ink}" fill-opacity="{ghost_op}" '
            f'font-family="Noto Serif Display, Noto Serif, Georgia, serif" font-weight="700" font-size="340" letter-spacing="-10">'
            f"{html.escape(year_str)}</text>"
            f'<line x1="112" y1="1520" x2="1088" y2="1520" stroke="{rule}" stroke-width="1.5"/>'
            f'<line x1="112" y1="1685" x2="1088" y2="1685" stroke="{rule}" stroke-width="1.5"/>'
        )

    if archetype == "currency_and_finance":
        waves = []
        for idx in range(9):
            phase = idx * 0.42
            pts = [f"{x},{1350 + 62 * math.sin((x - 110) * 0.015 + phase):.1f}" for x in range(110, 1095, 22)]
            waves.append(
                f'<polyline points="{" ".join(pts)}" fill="none" stroke="{acc if idx % 3 == 0 else rule}" '
                f'stroke-width="1.3" stroke-opacity="0.68"/>'
            )
        return (
            f'<rect x="78" y="78" width="1044" height="1644" fill="none" stroke="{rule}" stroke-width="1.6"/>'
            f'<rect x="96" y="96" width="1008" height="1608" fill="none" stroke="{acc}" stroke-width="1" stroke-opacity="0.55"/>'
            f'<line x1="96" y1="220" x2="1104" y2="220" stroke="{rule}" stroke-width="1.3"/>'
            f'<rect x="110" y="1245" width="980" height="215" fill="{panel}" stroke="{rule}" stroke-width="1"/>'
            f"{''.join(waves)}"
            f'<line x1="96" y1="1535" x2="1104" y2="1535" stroke="{rule}" stroke-width="1.3"/>'
        )

    if archetype == "classical_and_philological":
        bars = [
            f'<rect x="112" y="{1280 + i * 38}" width="{w}" height="10" '
            f'fill="{acc if i == 0 else rule}" fill-opacity="{0.9 if i == 0 else 0.72}"/>'
            for i, w in enumerate((976, 603, 373, 230, 142))
        ]
        return (
            f'<rect x="84" y="84" width="1032" height="1632" fill="none" stroke="{rule}" stroke-width="1.5"/>'
            f'<line x1="112" y1="215" x2="1088" y2="215" stroke="{acc}" stroke-width="2.4"/>'
            f"{''.join(bars)}"
            f'<line x1="112" y1="1535" x2="1088" y2="1535" stroke="{rule}" stroke-width="1.5"/>'
        )

    grid = [
        f'<line x1="{x}" y1="1250" x2="{x}" y2="1490" stroke="{rule}" stroke-width="1.2" stroke-opacity="0.7"/>'
        for x in range(112, 1090, 44)
    ]
    for y in range(1250, 1495, 34):
        is_acc = ((y - 1250) // 34) % 2 == 0
        grid.append(
            f'<line x1="112" y1="{y}" x2="1088" y2="{y}" stroke="{acc if is_acc else rule}" '
            f'stroke-width="1.5" stroke-opacity="{0.62 if is_acc else 0.7}"/>'
        )
    return (
        f'<rect x="80" y="80" width="1040" height="1640" fill="none" stroke="{rule}" stroke-width="1.5"/>'
        f'<line x1="80" y1="220" x2="1120" y2="220" stroke="{rule}" stroke-width="1.4"/>'
        f'<rect x="112" y="1250" width="976" height="240" fill="{panel}" stroke="{rule}" stroke-width="1"/>'
        f"{''.join(grid)}"
        f'<line x1="80" y1="1535" x2="1120" y2="1535" stroke="{rule}" stroke-width="1.4"/>'
    )


def rasterize_cover_svg_to_png(
    svg_path: str | Path,
    *,
    width: int = 1000,
    height: int = 1500,
) -> bytes | None:
    """Rasterize an SVG cover to PNG via `rsvg-convert` (crisp Pango typography), falling back to PyMuPDF."""
    src = Path(svg_path)
    rsvg_bin = shutil.which("rsvg-convert")
    if rsvg_bin:
        try:
            proc = subprocess.run(
                [rsvg_bin, "-w", str(width), "-h", str(height), "-f", "png", str(src)],
                capture_output=True,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.startswith(b"\x89PNG"):
                return proc.stdout
        except Exception:
            pass

    try:
        import pymupdf as fitz

        with fitz.open(src) as doc:
            page = doc[0]
            scale_x = width / max(1.0, page.rect.width)
            scale_y = height / max(1.0, page.rect.height)
            scale = min(scale_x, scale_y) if height else scale_x
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            return pix.tobytes("png")
    except Exception:
        return None


def generate_cover_assets(
    *,
    book_id: str,
    title: str,
    author: str,
    year: Any,
    edition_tier: str = "community",
    collection_title: str = "Akshara Digital Library",
    subtitle: str = "",
    metadata: dict[str, Any] | None = None,
    out_svg: Path,
    out_webp: Path | None = None,
    out_png: Path | None = None,
) -> dict[str, str]:
    """Generate 8-archetype editorial cover SVG (1200x1800) and optional raster PNG/WebP derivatives."""
    _ = collection_title
    archetype = resolve_cover_archetype(book_id, metadata)
    arch_cfg = COVER_ARCHETYPES[archetype]
    seed = _seed_int(book_id)
    pal = arch_cfg["palettes"][seed % len(arch_cfg["palettes"])]

    year_str = str(year) if year else "PUBLIC DOMAIN"
    vol_badge = _extract_volume_badge(book_id, title)
    series_kicker = arch_cfg["label"]

    tier_map = {
        "source_certified": "SOURCE-CERTIFIED EDITION",
        "machine_checked": "MACHINE-CHECKED EDITION",
        "community": "COMMUNITY EDITION",
        "blocked": "BLOCKED DRAFT",
        "v1_archive": "ARCHIVAL EDITION",
    }
    tier_label = tier_map.get(edition_tier, "PUBLIC DOMAIN EDITION")

    title_clean = title.strip()
    if len(title_clean) <= 34:
        font_sz, line_h, max_ch, max_ln = 80, 92, 19, 3
    elif len(title_clean) <= 64:
        font_sz, line_h, max_ch, max_ln = 66, 76, 23, 4
    elif len(title_clean) <= 95:
        font_sz, line_h, max_ch, max_ln = 52, 62, 29, 5
    else:
        font_sz, line_h, max_ch, max_ln = 44, 54, 34, 6

    title_lines = _wrap_text(title_clean, max_chars=max_ch, max_lines=max_ln)
    title_start_y = 355
    title_tspans = "".join(
        f'<tspan x="112" dy="{0 if idx == 0 else line_h}">{html.escape(ln)}</tspan>'
        for idx, ln in enumerate(title_lines)
    )

    after_title_y = title_start_y + (len(title_lines) - 1) * line_h + 62
    subtitle_svg = ""
    if subtitle:
        sub_lines = _wrap_text(subtitle, max_chars=44, max_lines=2)
        sub_tspans = "".join(
            f'<tspan x="112" dy="{0 if idx == 0 else 40}">{html.escape(ln)}</tspan>' for idx, ln in enumerate(sub_lines)
        )
        subtitle_svg = (
            f'<text x="112" y="{after_title_y}" fill="{pal["muted"]}" '
            f'font-family="Noto Serif, Georgia, serif" font-style="italic" font-size="30">{sub_tspans}</text>'
        )
        after_title_y += len(sub_lines) * 40 + 44
    else:
        after_title_y += 18

    rule_y = min(1050, after_title_y)
    author_y = rule_y + 64
    author_lines = _wrap_text(author or "Public Domain", max_chars=34, max_lines=2)
    author_tspans = "".join(
        f'<tspan x="112" dy="{0 if idx == 0 else 46}">{html.escape(ln)}</tspan>' for idx, ln in enumerate(author_lines)
    )
    year_y = author_y + (len(author_lines) - 1) * 46 + 54
    motif_svg = _render_motif(archetype, pal, seed, year_str, vol_badge)

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 1800" width="1200" height="1800">
  <defs>
    <linearGradient id="bgShade" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="{pal["panel"]}" stop-opacity="0.45"/>
      <stop offset="100%" stop-color="{pal["bg"]}" stop-opacity="0"/>
    </linearGradient>
  </defs>
  <rect width="1200" height="1800" fill="{pal["bg"]}"/>
  <rect width="1200" height="1800" fill="url(#bgShade)"/>

  {motif_svg}

  <text x="112" y="168" fill="{pal["accent"]}" font-family="JetBrainsMono Nerd Font, Liberation Mono, monospace" font-size="20" font-weight="500" letter-spacing="4">
    {html.escape(series_kicker)}
  </text>
  <text x="1088" y="168" text-anchor="end" fill="{pal["muted"]}" font-family="JetBrainsMono Nerd Font, Liberation Mono, monospace" font-size="20" letter-spacing="3">
    {html.escape(year_str)}
  </text>

  <text x="112" y="{title_start_y}" fill="{pal["ink"]}" font-family="Noto Serif Display, Noto Serif, Georgia, serif" font-size="{font_sz}" font-weight="600" letter-spacing="-1">
    {title_tspans}
  </text>

  {subtitle_svg}

  <line x1="112" y1="{rule_y}" x2="290" y2="{rule_y}" stroke="{pal["accent"]}" stroke-width="4"/>

  <text x="112" y="{author_y}" fill="{pal["ink"]}" font-family="Noto Serif, Georgia, serif" font-size="38" font-weight="400">
    {author_tspans}
  </text>
  <text x="112" y="{year_y}" fill="{pal["muted"]}" font-family="Noto Sans, sans-serif" font-size="22" letter-spacing="3">
    FIRST PUBLISHED {html.escape(year_str)}
  </text>

  <text x="112" y="1605" fill="{pal["ink"]}" font-family="Noto Serif Display, Noto Serif, Georgia, serif" font-size="36" font-weight="600" letter-spacing="5">
    AKSHARA
  </text>
  <text x="112" y="1652" fill="{pal["muted"]}" font-family="JetBrainsMono Nerd Font, Liberation Mono, monospace" font-size="18" letter-spacing="2.5">
    {html.escape(tier_label)}  ·  AKSHARA.INK
  </text>
  <text x="1088" y="1628" text-anchor="end" fill="{pal["accent"]}" font-family="Noto Serif, Georgia, serif" font-size="28" fill-opacity="0.72">
    ಅಕ್ಷರ
  </text>
</svg>
"""
    svg_path = atomic_write_text(out_svg, svg)

    if out_webp is not None or out_png is not None:
        png_bytes = rasterize_cover_svg_to_png(svg_path, width=1000, height=1500)
        if not png_bytes:
            raise RuntimeError(f"Failed to rasterize cover SVG: {svg_path}")
        if out_png is not None:
            atomic_write_bytes(out_png, png_bytes)
        if out_webp is not None:
            with Image.open(io.BytesIO(png_bytes)) as img:
                web_img = img.convert("RGB").resize((800, 1200), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                web_img.save(buf, format="WEBP", quality=88, method=6)
                atomic_write_bytes(out_webp, buf.getvalue())

    return {
        "archetype": archetype,
        "palette": str(pal["name"]),
        "svg": str(svg_path),
        "webp": str(out_webp) if out_webp is not None else "",
        "png": str(out_png) if out_png is not None else "",
    }


def generate_series_cover_assets(
    ast_doc: dict[str, Any],
    out_svg: str | Path,
    *,
    out_webp: str | Path | None = None,
    out_png: str | Path | None = None,
) -> dict[str, str]:
    """Generate 8-archetype cover assets directly from a `BookAST` payload."""
    meta = dict(ast_doc.get("metadata") or {})
    return generate_cover_assets(
        book_id=str(ast_doc["book_id"]),
        title=str(meta.get("title") or ast_doc["book_id"]),
        author=", ".join(meta.get("authors") or ["Public Domain"]),
        year=meta.get("publication_year"),
        edition_tier=str(ast_doc.get("edition_tier") or "community"),
        collection_title=str(meta.get("collection_title") or "Akshara Digital Library"),
        subtitle=str(meta.get("subtitle") or ""),
        metadata=meta,
        out_svg=Path(out_svg),
        out_webp=Path(out_webp) if out_webp is not None else None,
        out_png=Path(out_png) if out_png is not None else None,
    )


def generate_series_cover_svg(ast_doc: dict[str, Any], out_svg: str | Path) -> Path:
    """Generate the canonical SVG cover for an edition and return its Path."""
    info = generate_series_cover_assets(ast_doc, out_svg)
    return Path(info["svg"])

"""Architectural & Organic SVG Series Cover Generator for Akshara Editions."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_text

PALETTES: dict[str, dict[str, str]] = {
    "burgundy_ledger": {
        "bg": "#2B1115",
        "paper": "#F6F1E7",
        "accent": "#C89D66",
        "rule": "#7A444B",
        "ink": "#F6F1E7",
        "muted": "#D3BBAE",
    },
    "indigo_manuscript": {
        "bg": "#141D2B",
        "paper": "#F5F2EA",
        "accent": "#C49A5B",
        "rule": "#435570",
        "ink": "#F5F2EA",
        "muted": "#B8C2D1",
    },
}


def generate_series_cover_svg(ast_doc: dict[str, Any], out_svg: str | Path) -> Path:
    meta = ast_doc["metadata"]
    palette_name = str(meta.get("cover_palette") or "burgundy_ledger")
    pal = PALETTES.get(palette_name, PALETTES["burgundy_ledger"])

    title = str(meta.get("title") or ast_doc["book_id"])
    authors = ", ".join(meta.get("authors") or ["Anonymous"])
    year = str(meta.get("publication_year") or "Public Domain")
    collection_title = str(meta.get("collection_title") or "Akshara Digital Library").upper()
    tier_map = {
        "source_certified": "SOURCE-CERTIFIED EDITION",
        "machine_checked": "MACHINE-CHECKED EDITION",
        "blocked": "BLOCKED DRAFT",
    }
    tier_label = tier_map.get(str(ast_doc.get("edition_tier") or ""), "COMMUNITY EDITION")

    title_lines = _wrap_title(title, max_chars=24)[:4]
    title_tspans = "".join(
        f'<tspan x="120" dy="{0 if idx == 0 else 66}">{html.escape(line)}</tspan>'
        for idx, line in enumerate(title_lines)
    )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 1800" width="1200" height="1800">
  <defs>
    <radialGradient id="glow" cx="80%" cy="18%" r="72%">
      <stop offset="0%" stop-color="{pal["accent"]}" stop-opacity="0.14"/>
      <stop offset="100%" stop-color="{pal["bg"]}" stop-opacity="0"/>
    </radialGradient>
  </defs>
  <rect width="1200" height="1800" fill="{pal["bg"]}"/>
  <rect width="1200" height="1800" fill="url(#glow)"/>

  <!-- Architectural Frame Grid -->
  <line x1="88" y1="88" x2="1112" y2="88" stroke="{pal["rule"]}" stroke-width="1.5"/>
  <line x1="88" y1="1712" x2="1112" y2="1712" stroke="{pal["rule"]}" stroke-width="1.5"/>
  <line x1="88" y1="88" x2="88" y2="1712" stroke="{pal["rule"]}" stroke-width="1.5"/>
  <line x1="1112" y1="88" x2="1112" y2="1712" stroke="{pal["rule"]}" stroke-width="1.5"/>
  <line x1="88" y1="210" x2="1112" y2="210" stroke="{pal["rule"]}" stroke-width="1"/>
  <line x1="88" y1="1500" x2="1112" y2="1500" stroke="{pal["rule"]}" stroke-width="1"/>

  <!-- Organic Botanical Mandala / Archival Lotus Curve -->
  <g transform="translate(920, 1260)" fill="none" stroke="{pal["accent"]}" stroke-opacity="0.28" stroke-width="1.4">
    <circle cx="0" cy="0" r="190"/>
    <circle cx="0" cy="0" r="128"/>
    <path d="M 0 -190 C 65 -95, 65 95, 0 190 C -65 95, -65 -95, 0 -190 Z"/>
    <path d="M -190 0 C -95 -65, 95 -65, 190 0 C 95 65, -95 65, -190 0 Z"/>
    <path d="M -134 -134 C -20 -95, 95 20, 134 134 C 20 95, -95 -20, -134 -134 Z"/>
    <path d="M 134 -134 C 95 -20, -20 95, -134 134 C -95 20, 20 -95, 134 -134 Z"/>
  </g>

  <!-- Series & Collection Header -->
  <text x="120" y="160" fill="{pal["accent"]}" font-family="IBM Plex Sans, sans-serif" font-size="22" letter-spacing="5">
    {html.escape(collection_title)}
  </text>

  <!-- Title & Author -->
  <text x="120" y="420" fill="{pal["ink"]}" font-family="EB Garamond, Georgia, serif" font-size="60" font-weight="500">
    {title_tspans}
  </text>

  <line x1="120" y1="735" x2="360" y2="735" stroke="{pal["accent"]}" stroke-width="2"/>

  <text x="120" y="805" fill="{pal["muted"]}" font-family="EB Garamond, Georgia, serif" font-style="italic" font-size="36">
    {html.escape(authors)}
  </text>
  <text x="120" y="865" fill="{pal["accent"]}" font-family="IBM Plex Sans, sans-serif" font-size="24" letter-spacing="3">
    FIRST PUBLISHED {html.escape(year)}
  </text>

  <!-- Colophon Band -->
  <text x="120" y="1585" fill="{pal["ink"]}" font-family="EB Garamond, Georgia, serif" font-size="34" letter-spacing="4">
    AKSHARA
  </text>
  <text x="120" y="1635" fill="{pal["muted"]}" font-family="IBM Plex Sans, sans-serif" font-size="19" letter-spacing="3">
    {html.escape(tier_label)}  ·  AKSHARA.INK
  </text>
</svg>
"""
    return atomic_write_text(out_svg, svg)


def _wrap_title(text: str, max_chars: int = 24) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur: list[str] = []
    for w in words:
        if cur and len(" ".join(cur + [w])) > max_chars:
            lines.append(" ".join(cur))
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(" ".join(cur))
    return lines or [text]

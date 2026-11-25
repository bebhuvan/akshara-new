"""Render one page (or normalized bbox crop) of a book's source scan to PNG for checking by eye.

Usage:
  uv run python .claude/skills/akshara-audit/render_page.py <book_id> <pdf_page> [out.png] [--top|--bottom|--crop x0,y0,x1,y1] [--dpi N]

`pdf_page` is the 1-based PDF page (the `page_number` used in ir/blocks.json and book_ast.json).
`--crop` uses 0..1000 normalized [x0, y0, x1, y1] coordinates matching `ir/blocks.json`.
If `out.png` is omitted, writes safely under the system temp directory (never the repo root).
"""

from __future__ import annotations

import argparse
import sys
import tempfile
import tomllib
from pathlib import Path

import pymupdf


def _resolve_source_pdf(book_id: str) -> Path:
    originals = Path("sources") / f"{book_id}.originals.pdf"
    if originals.is_file():
        return originals
    toml_path = Path("books") / book_id / "book.toml"
    if toml_path.is_file():
        data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
        src = str((data.get("source") or {}).get("source_pdf") or "").strip()
        if src:
            candidate = Path(src)
            if candidate.is_file():
                return candidate
    raise FileNotFoundError(f"Source PDF not found for '{book_id}' (checked {originals} and {toml_path}).")


def _parse_crop(spec: str, rect: pymupdf.Rect) -> pymupdf.Rect:
    parts = [p.strip() for p in spec.split(",")]
    if len(parts) != 4:
        raise ValueError(f"--crop must be x0,y0,x1,y1 in 0..1000 scale, got {spec!r}")
    coords = [max(0.0, min(1000.0, float(p))) for p in parts]
    x0, y0, x1, y1 = coords
    if x1 <= x0 or y1 <= y0:
        raise ValueError(f"--crop requires x1 > x0 and y1 > y0, got {spec!r}")
    return pymupdf.Rect(
        rect.x0 + (x0 / 1000.0) * rect.width,
        rect.y0 + (y0 / 1000.0) * rect.height,
        rect.x0 + (x1 / 1000.0) * rect.width,
        rect.y0 + (y1 / 1000.0) * rect.height,
    )


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Render a scan page or crop to PNG.")
    parser.add_argument("book_id")
    parser.add_argument("pdf_page", type=int)
    parser.add_argument("out", nargs="?", default=None)
    region = parser.add_mutually_exclusive_group()
    region.add_argument("--top", action="store_true", help="Top 55%% of the page")
    region.add_argument("--bottom", action="store_true", help="Bottom 55%% of the page")
    region.add_argument("--crop", default=None, help="Normalized 0..1000 bbox: x0,y0,x1,y1")
    parser.add_argument("--dpi", type=int, default=None, help="Render DPI (default 200, or 300 with --crop)")
    args = parser.parse_args(argv)

    try:
        pdf_path = _resolve_source_pdf(args.book_id)
        doc = pymupdf.open(pdf_path)
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.pdf_page < 1 or args.pdf_page > len(doc):
        print(f"error: pdf_page {args.pdf_page} out of range 1..{len(doc)} for {pdf_path}", file=sys.stderr)
        return 2

    page_obj = doc[args.pdf_page - 1]
    rect = page_obj.rect
    clip = rect
    if args.top:
        clip = pymupdf.Rect(rect.x0, rect.y0, rect.x1, rect.y0 + rect.height * 0.55)
    elif args.bottom:
        clip = pymupdf.Rect(rect.x0, rect.y0 + rect.height * 0.45, rect.x1, rect.y1)
    elif args.crop:
        try:
            clip = _parse_crop(args.crop, rect)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

    dpi = args.dpi if args.dpi is not None else (300 if args.crop else 200)
    out = (
        Path(args.out) if args.out else Path(tempfile.gettempdir()) / f"akshara_{args.book_id}_p{args.pdf_page:04d}.png"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    pix = page_obj.get_pixmap(dpi=dpi, clip=clip)
    pix.save(out)
    print(f"{out} ({pix.width}x{pix.height})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

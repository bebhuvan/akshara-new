"""One static HTML contact sheet of every plate cut from a sideways page (D67).

A plate printed sideways is the place where an orientation mistake hides: the crop can come out
upright, upside down or still on its side. The owner sweeps them by eye, so the sheet puts the
published crop next to a small render of the scan page, with the book, PDF page, block id, the
orientation the extractor saw, any rotation applied to the scan before the reader saw it, and the
orientation the build applied (a correction may override it).

Finding the plates (`find_rotated_plates`) is pure; reading files and rendering images is kept
in `collect_rotated_plates` and `build_plate_sheet`. The page is self-contained: images are
embedded as `data:` URIs, there are no scripts and no outside requests.
"""

from __future__ import annotations

import base64
import html
import io
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image

from akshara.core.atomic import atomic_write_text
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.proofing.corrections import apply_book_corrections, load_book_corrections
from akshara.source.pdf_ingest import resolve_page_prerotation

SIDEWAYS = frozenset({"rotated_cw_90", "rotated_ccw_90"})
_THUMB_PX = 520
_SCAN_PX = 420


@dataclass(frozen=True, slots=True)
class RotatedPlate:
    book_id: str
    page_number: int
    printed_folio: str
    block_id: str
    extracted_orientation: str
    pre_rotation: str
    applied_orientation: str
    overridden_by_correction: bool
    box_overridden_by_correction: bool
    caption: str
    image_src: str | None


def find_rotated_plates(
    book_id: str,
    ir_doc: dict[str, Any],
    corrected_blocks: list[dict[str, Any]],
    ast_doc: dict[str, Any],
    prerotations: dict[int, str] | None = None,
) -> list[RotatedPlate]:
    """Every illustration cut from a sideways page, before or after corrections.

    Sideways means: the block's own orientation, or else its page's, is turned 90°; or the scan page
    was turned 90° before extraction (`pre_rotation_applied`, then `page_orientation` describes the
    turned render and reads `upright`). `prerotations` overrides the recorded value per page.
    """
    pages = ir_doc.get("pages") or []
    page_orient = {int(p["page_number"]): str(p.get("page_orientation") or "upright") for p in pages}
    prerot = {int(p["page_number"]): str(p.get("pre_rotation_applied") or "") for p in pages}
    prerot.update(prerotations or {})
    raw_by_id = {b["block_id"]: b for b in ir_doc.get("blocks") or []}
    figures = {str(f.get("block_id")): f for f in ast_doc.get("figures_index") or []}
    plates: list[RotatedPlate] = []
    for blk in corrected_blocks:
        if blk.get("type") != "illustration":
            continue
        pnum = int(blk["page_number"])
        raw = raw_by_id.get(blk["block_id"])
        page_o = page_orient.get(pnum, "upright")
        if raw is None:
            extracted = "not in the extraction (made by a correction)"
        elif raw.get("type") != "illustration":
            extracted = f"not an illustration ({raw.get('type')})"
        else:
            extracted = str(raw.get("figure_orientation") or page_o)
        applied = str(blk.get("figure_orientation") or page_o)
        pre = prerot.get(pnum) or ""
        if not ({extracted, applied, pre, page_o} & SIDEWAYS):
            continue
        fig = figures.get(str(blk["block_id"])) or {}
        plates.append(
            RotatedPlate(
                book_id=book_id,
                page_number=pnum,
                printed_folio=str(fig.get("printed_folio") or ""),
                block_id=str(blk["block_id"]),
                extracted_orientation=extracted,
                pre_rotation=pre or "none",
                applied_orientation=applied,
                overridden_by_correction=bool(blk.get("figure_orientation_is_override")),
                box_overridden_by_correction=bool(blk.get("figure_bbox_is_override")),
                caption=str(fig.get("caption_plain") or fig.get("alt_text") or ""),
                image_src=fig.get("image_src") or None,
            )
        )
    return sorted(plates, key=lambda p: (p.page_number, p.block_id))


def collect_rotated_plates(paths: RepoPaths, book_ids: list[str] | None = None) -> dict[str, Any]:
    """Read each compiled book's active run (books with no `active_run_id` are counted, not read), corrections and `book_ast.json`; return plates and skipped books."""
    plates: list[RotatedPlate] = []
    edition_dirs: dict[str, Path] = {}
    skipped: list[dict[str, str]] = []
    not_compiled = 0
    wanted = (
        list(dict.fromkeys(book_ids))
        if book_ids
        else sorted(d.name for d in paths.books_dir.iterdir() if (d / "book.toml").is_file())
    )
    for book_id in wanted:
        cfg = BookConfig.load(book_id, paths=paths)
        if not cfg.active_run_id:
            not_compiled += 1
            continue
        ir_path = paths.runs_dir / book_id / cfg.active_run_id / "ir" / "blocks.json"
        ed_dir = paths.edition_dir(cfg.collection, book_id)
        ast_path = ed_dir / "book_ast.json"
        missing = [str(p.relative_to(paths.root)) for p in (ir_path, ast_path) if not p.is_file()]
        if missing:
            skipped.append({"book_id": book_id, "reason": "missing " + ", ".join(missing)})
            continue
        ir_doc = json.loads(ir_path.read_text(encoding="utf-8"))
        corrected, _ = apply_book_corrections(ir_doc.get("blocks") or [], load_book_corrections(book_id, paths=paths))
        ast_doc = json.loads(ast_path.read_text(encoding="utf-8"))
        pdf = cfg.resolve_source_pdf_path(paths=paths) or paths.sources_dir / f"{book_id}.originals.pdf"
        plate_pages = {int(b["page_number"]) for b in corrected if b.get("type") == "illustration"}
        prerotations = {
            int(p["page_number"]): r
            for p in ir_doc.get("pages") or []
            if int(p["page_number"]) in plate_pages
            and (r := resolve_page_prerotation(p, run_dir=ir_path.parent.parent, source_pdf_path=pdf))
        }
        plates.extend(find_rotated_plates(book_id, ir_doc, corrected, ast_doc, prerotations))
        edition_dirs[book_id] = ed_dir
    return {"plates": plates, "edition_dirs": edition_dirs, "skipped": skipped, "not_compiled": not_compiled}


def _jpeg_data_uri(img: Image.Image, max_px: int) -> str:
    img = img.convert("RGB")
    img.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=72)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _scan_data_uri(doc: pymupdf.Document, page_number: int) -> str:
    page = doc[page_number - 1]
    zoom = _SCAN_PX / max(page.rect.width, page.rect.height)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
    return _jpeg_data_uri(Image.frombytes("RGB", (pix.width, pix.height), pix.samples), _SCAN_PX)


_CSS = """
:root { color-scheme: light; --ink:#1d1a16; --muted:#6b6258; --rule:#d8d0c4; --paper:#fbf8f2; --flag:#8a2a1c; }
* { box-sizing: border-box; }
body { margin:0; background:var(--paper); color:var(--ink);
  font-family:"EB Garamond","Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif;
  font-size:17px; line-height:1.45; font-variant-numeric: lining-nums tabular-nums; }
main { max-width:1180px; margin:0 auto; padding:2.5rem 1rem 4rem; }
h1 { font-weight:500; font-size:2rem; letter-spacing:.01em; margin:0 0 .25rem; }
h2 { font-weight:500; font-size:1.35rem; margin:3rem 0 .75rem; padding-bottom:.35rem; border-bottom:1px solid var(--ink); }
p.lede { color:var(--muted); margin:0 0 1.5rem; max-width:52rem; }
dl.totals { display:flex; flex-wrap:wrap; gap:.25rem 2rem; margin:0 0 2rem; }
dl.totals div { display:flex; gap:.5rem; align-items:baseline; }
dt { color:var(--muted); font-size:.85rem; text-transform:uppercase; letter-spacing:.06em; }
dd { margin:0; }
article { display:grid; grid-template-columns:minmax(0,1.2fr) minmax(0,1fr) minmax(0,.9fr); gap:1.25rem;
  padding:1.25rem 0; border-top:1px solid var(--rule); align-items:start; }
figure { margin:0; }
figure img { display:block; max-width:100%; height:auto; border:1px solid var(--rule); background:#fff; }
figcaption { font-size:.8rem; color:var(--muted); margin-top:.3rem; text-transform:uppercase; letter-spacing:.06em; }
article dl { display:grid; grid-template-columns:auto 1fr; gap:.15rem .75rem; font-size:.95rem; }
article dd code { font-family:ui-monospace,"DejaVu Sans Mono",monospace; font-size:.85rem; }
.flag { color:var(--flag); font-style:italic; }
.caption { grid-column:1 / -1; font-size:.9rem; color:var(--muted); margin:.25rem 0 0; }
.none { padding:2rem 1rem; border:1px dashed var(--flag); color:var(--flag); font-style:italic; }
@media (max-width: 760px) { article { grid-template-columns:1fr; } }
"""


def render_plate_sheet(
    plates: list[RotatedPlate],
    *,
    crop_uri: Callable[[RotatedPlate], str | None],
    scan_uri: Callable[[RotatedPlate], str | None],
    skipped: list[dict[str, str]] | None = None,
) -> str:
    """The contact sheet as one HTML string; every value from the data is escaped."""
    esc = html.escape
    books = sorted({p.book_id for p in plates})
    overridden = sum(p.overridden_by_correction for p in plates)
    crops = [crop_uri(p) for p in plates]
    no_crop = sum(c is None for c in crops)
    out = [
        "<!doctype html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; '
        "style-src 'unsafe-inline'\">",
        "<title>Sideways Plates</title>",
        f"<style>{_CSS}</style></head><body><main>",
        "<h1>Plates from sideways pages</h1>",
        '<p class="lede">Each row: the crop as published, the scan page it was cut from, and what the build did. '
        "A crop should read upright. “Extracted” is the orientation the reader model reported; “pre-rotation” "
        "is how the scan page was turned before the reader saw it. “Applied” is the orientation the build "
        "used after corrections: when a correction set the box or the orientation, it is the turn from the "
        "raw scan; otherwise it is the turn from the page as the reader saw it, after any pre-rotation.</p>",
        '<dl class="totals">',
        f"<div><dt>Plates</dt><dd>{len(plates)}</dd></div>",
        f"<div><dt>Books</dt><dd>{len(books)}</dd></div>",
        f"<div><dt>Orientation set by a correction</dt><dd>{overridden}</dd></div>",
        f"<div><dt>Box set by a correction</dt><dd>{sum(p.box_overridden_by_correction for p in plates)}</dd></div>",
        f"<div><dt>No published crop</dt><dd>{no_crop}</dd></div>",
        "</dl>",
    ]
    if skipped:
        items = "".join(f"<li>{esc(s['book_id'])}: {esc(s['reason'])}</li>" for s in skipped)
        out.append(f"<details><summary>Books not read ({len(skipped)})</summary><ul>{items}</ul></details>")
    for book_id in books:
        rows = [(p, crops[i]) for i, p in enumerate(plates) if p.book_id == book_id]
        out.append(f'<h2 id="{esc(book_id)}">{esc(book_id)} <small>({len(rows)})</small></h2>')
        for p, crop in rows:
            scan = scan_uri(p)
            crop_html = (
                f'<img src="{esc(crop)}" alt="Published crop, {esc(p.block_id)}">'
                if crop
                else '<div class="none">No published crop</div>'
            )
            scan_html = (
                f'<img src="{esc(scan)}" alt="Scan, PDF page {p.page_number}">'
                if scan
                else '<div class="none">Scan not found</div>'
            )
            set_by = [
                w
                for w, on in (("box", p.box_overridden_by_correction), ("orientation", p.overridden_by_correction))
                if on
            ]
            override = f'<span class="flag">{" and ".join(set_by)}</span>' if set_by else "no"
            out.append(
                f'<article id="{esc(p.book_id)}-{esc(p.block_id)}">'
                f"<figure>{crop_html}<figcaption>Published crop</figcaption></figure>"
                f"<figure>{scan_html}<figcaption>Scan, PDF page {p.page_number}</figcaption></figure>"
                "<dl>"
                f"<dt>PDF page</dt><dd>{p.page_number}</dd>"
                f"<dt>Printed</dt><dd>{esc(p.printed_folio) or '—'}</dd>"
                f"<dt>Block</dt><dd><code>{esc(p.block_id)}</code></dd>"
                f"<dt>Extracted</dt><dd>{esc(p.extracted_orientation)}</dd>"
                f"<dt>Pre-rotation</dt><dd>{esc(p.pre_rotation)}</dd>"
                f"<dt>Applied</dt><dd>{esc(p.applied_orientation)}</dd>"
                f"<dt>Correction</dt><dd>{override}</dd>"
                f"<dt>File</dt><dd><code>{esc(p.image_src or '—')}</code></dd>"
                "</dl>" + (f'<p class="caption">{esc(p.caption)}</p>' if p.caption else "") + "</article>"
            )
    out.append("</main></body></html>")
    return "\n".join(out)


def build_plate_sheet(
    *,
    paths: RepoPaths,
    out_path: Path | None = None,
    book_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Write the contact sheet (default `workspace/builds/plates/plate_sheet.html`); never writes into `library/`."""
    target = Path(out_path) if out_path else paths.builds_dir / "plates" / "plate_sheet.html"
    if target.resolve().is_relative_to(paths.library_dir.resolve()):
        raise ValueError("The plate sheet is a review aid and must not be written into library/.")
    found = collect_rotated_plates(paths, book_ids)
    plates: list[RotatedPlate] = found["plates"]
    edition_dirs: dict[str, Path] = found["edition_dirs"]

    def crop_uri(p: RotatedPlate) -> str | None:
        if not p.image_src:
            return None
        img_path = edition_dirs[p.book_id] / p.image_src
        if not img_path.is_file():
            return None
        with Image.open(img_path) as img:
            return _jpeg_data_uri(img, _THUMB_PX)

    docs: dict[str, pymupdf.Document | None] = {}

    def scan_uri(p: RotatedPlate) -> str | None:
        if p.book_id not in docs:
            pdf = BookConfig.load(p.book_id, paths=paths).resolve_source_pdf_path(paths=paths)
            docs[p.book_id] = pymupdf.open(pdf) if pdf and pdf.is_file() else None
        doc = docs[p.book_id]
        return _scan_data_uri(doc, p.page_number) if doc is not None else None

    try:
        page = render_plate_sheet(plates, crop_uri=crop_uri, scan_uri=scan_uri, skipped=found["skipped"])
    finally:
        for doc in docs.values():
            if doc is not None:
                doc.close()
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(target, page)
    return {
        "out_path": str(target),
        "plates": len(plates),
        "books": len({p.book_id for p in plates}),
        "overridden_by_correction": sum(p.overridden_by_correction for p in plates),
        "box_set_by_correction": sum(p.box_overridden_by_correction for p in plates),
        "without_published_crop": [
            f"{p.book_id} p{p.page_number} {p.block_id}"
            for p in plates
            if not p.image_src or not (edition_dirs[p.book_id] / p.image_src).is_file()
        ],
        "on_pre_rotated_pages": sum(p.pre_rotation in SIDEWAYS for p in plates),
        "skipped_books": found["skipped"],
        "books_without_active_run": found["not_compiled"],
    }

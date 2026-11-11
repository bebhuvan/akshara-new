"""Rebuild an Archive.org source PDF from clean _jp2.zip camera scans while keeping OCR witnesses.

Upgraded from `akshara_rebuild`:
- Preserves page-for-page embedded OCR text layer and geometry while overlaying unblotted JP2 pixels.
- Supports rotated PDF pages (90/180/270 degrees) instead of aborting on broadside leaves.
- Verifies leaf-to-page alignment via scandata.xml and >=0.90 thumbnail correlation (fail-closed).
"""

from __future__ import annotations

import io
import re
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageFilter, ImageOps

from akshara.core.hashes import sha256_file

ARCHIVE_DOWNLOAD_BASE = "https://archive.org/download"
MATCH_MIN = 0.90
SOLID_DARK, GAPPY_LIGHT = 150, 170
BLOTTED_MIN, PICTURE_MIN = 30, 20_000
Image.MAX_IMAGE_PIXELS = 250_000_000


class SourcePreparationError(RuntimeError):
    pass


def access_leaves(jp2_names: list[str], scandata_xml: str) -> list[str]:
    """Return JP2 leaf filenames included in the access PDF in page order."""
    excluded = {
        int(number)
        for number, body in re.findall(r'<page leafNum="(\d+)"[^>]*>(.*?)</page>', scandata_xml, re.S)
        if re.search(r"<addToAccessFormats>\s*false\s*</addToAccessFormats>", body)
    }
    return [name for name in sorted(jp2_names) if _leaf_number(name) not in excluded]


def build_originals_pdf(
    pdf_path: str | Path,
    jp2_zip: str | Path,
    scandata_xml: str,
    out_path: str | Path,
    *,
    workers: int = 3,
) -> dict[str, Any]:
    import pymupdf as fitz

    pdf_path = Path(pdf_path)
    jp2_zip = Path(jp2_zip)
    out_path = Path(out_path)

    with zipfile.ZipFile(jp2_zip) as archive:
        leaves = access_leaves([n for n in archive.namelist() if n.lower().endswith(".jp2")], scandata_xml)
    with fitz.open(pdf_path) as source:
        page_count = source.page_count
        rotations = [int(source[i].rotation or 0) for i in range(page_count)]

    if len(leaves) != page_count:
        raise SourcePreparationError(
            f"{len(leaves)} access leaves vs {page_count} PDF pages; scandata and PDF disagree"
        )

    jobs = [(str(pdf_path), str(jp2_zip), idx, leaf, rotations[idx]) for idx, leaf in enumerate(leaves)]
    if workers > 1 and len(jobs) > 4:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            pages = list(pool.map(_analyse_page, jobs, chunksize=8))
    else:
        pages = [_analyse_page(job) for job in jobs]

    mismatched = [(p["page_number"], p["leaf"], p["match"]) for p in pages if p["match"] < MATCH_MIN]
    if mismatched:
        raise SourcePreparationError(f"Page/leaf pairs below correlation {MATCH_MIN}: {mismatched[:10]}")

    with zipfile.ZipFile(jp2_zip) as archive, fitz.open(pdf_path) as source:
        out = fitz.open()
        for idx, leaf in enumerate(leaves):
            out.insert_pdf(source, from_page=idx, to_page=idx)
            target = out[-1]
            rot = rotations[idx]
            stream_bytes = archive.read(leaf)
            target.insert_image(
                target.rect,
                stream=stream_bytes,
                keep_proportion=False,
                overlay=True,
                rotate=rot,
            )
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = out_path.with_suffix(".part.pdf")
        out.save(tmp, garbage=3, deflate=True)
        out.close()
        tmp.replace(out_path)

    return {
        "version": "archive-originals-v2",
        "source_pdf": {"path": str(pdf_path), "sha256": sha256_file(pdf_path)},
        "jp2_zip": {"path": str(jp2_zip), "sha256": sha256_file(jp2_zip)},
        "output_pdf": {"path": str(out_path), "sha256": sha256_file(out_path)},
        "page_count": len(pages),
        "rotated_pages": [i + 1 for i, r in enumerate(rotations) if r],
        "min_match": min(item["match"] for item in pages) if pages else 1.0,
        "pages_with_pdf_blots": [
            item["page_number"] for item in pages if BLOTTED_MIN <= item["blot_pixels"] < PICTURE_MIN
        ],
        "pages": pages,
    }


def blot_pixels(rendered: Image.Image, original: Image.Image) -> int:
    """Count compression-blot pixels present in the PDF render where the JP2 leaf shows clean letterforms."""
    size = original.size
    render = ImageOps.autocontrast(rendered.resize(size) if rendered.size != size else rendered, cutoff=1)
    solid = _max9(render).point(lambda v: 255 if v < SOLID_DARK else 0)
    gappy = _max9(ImageOps.autocontrast(original, cutoff=1)).point(lambda v: 255 if v > GAPPY_LIGHT else 0)
    return int(ImageChops.multiply(solid, gappy).histogram()[255])


def _analyse_page(job: tuple[str, str, int, str, int]) -> dict[str, Any]:
    import pymupdf as fitz

    pdf_path, jp2_zip, index, leaf, rotation = job
    with zipfile.ZipFile(jp2_zip) as archive:
        with Image.open(io.BytesIO(archive.read(leaf))) as raw_img:
            original = raw_img.convert("L")
            if rotation:
                # PIL rotate is counter-clockwise; PDF rotation is clockwise
                original = original.rotate(-rotation, expand=True)
    with fitz.open(pdf_path) as source:
        rendered = _render_gray(source[index], original.height)
    return {
        "page_number": index + 1,
        "leaf": Path(leaf).name,
        "rotation": rotation,
        "match": round(_score(_thumb(rendered), _thumb(original)), 4),
        "original_px": list(original.size),
        "blot_pixels": blot_pixels(rendered, original),
    }


def _max9(image: Image.Image) -> Image.Image:
    for _ in range(4):
        image = image.filter(ImageFilter.MaxFilter(3))
    return image


def _leaf_number(name: str) -> int:
    match = re.search(r"_(\d{4,5})\.jp2$", name, re.IGNORECASE)
    return int(match.group(1)) if match else -1


def _render_gray(page: Any, target_height: int) -> Image.Image:
    import pymupdf as fitz

    zoom = max(0.25, target_height / max(page.rect.height, 1.0))
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), colorspace=fitz.csGRAY, alpha=False)
    return Image.frombytes("L", (pix.width, pix.height), pix.samples).copy()


def _thumb(image: Image.Image) -> list[float]:
    small = ImageOps.autocontrast(image.resize((96, 144), Image.Resampling.BOX), cutoff=1)
    values = list(small.tobytes())
    mean = sum(values) / len(values)
    centred = [value - mean for value in values]
    norm = sum(value * value for value in centred) ** 0.5 or 1.0
    return [value / norm for value in centred]


def _score(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))

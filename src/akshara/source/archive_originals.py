"""Rebuild an Archive.org source PDF from clean _jp2.zip camera scans while keeping OCR witnesses.

Upgraded from `akshara_rebuild`:
- Preserves page-for-page embedded OCR text layer and geometry while overlaying unblotted JP2 pixels.
- Supports rotated PDF pages (90/180/270 degrees) instead of aborting on broadside leaves.
- Verifies leaf-to-page alignment via scandata.xml and >=0.90 thumbnail correlation (fail-closed).
"""

from __future__ import annotations

import fcntl
import io
import os
import re
import shutil
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import requests
from PIL import Image, ImageChops, ImageFilter, ImageOps

from akshara.core.atomic import atomic_write_json
from akshara.core.hashes import sha256_file

ARCHIVE_DOWNLOAD_BASE = "https://archive.org/download"
ARCHIVE_METADATA_BASE = "https://archive.org/metadata"
MATCH_MIN = 0.90
SOLID_DARK, GAPPY_LIGHT = 150, 170
BLOTTED_MIN, PICTURE_MIN = 30, 20_000
Image.MAX_IMAGE_PIXELS = 250_000_000


class SourcePreparationError(RuntimeError):
    pass


def _parse_scandata_pages(scandata_xml: str) -> list[tuple[int, bool]]:
    """Parse `(leaf_num, included_in_access)` from either attribute or element Scribe `scandata.xml`."""
    if not scandata_xml.strip():
        return []
    entries: list[tuple[int, bool]] = []
    # Format A: <page leafNum="0">...</page>
    for number, body in re.findall(r'<page\s+[^>]*leafNum="(\d+)"[^>]*>(.*?)</page>', scandata_xml, re.S):
        excluded = bool(re.search(r"<addToAccessFormats>\s*false\s*</addToAccessFormats>", body, re.I))
        entries.append((int(number), not excluded))
    if entries:
        return entries
    # Format B: <page><leafNum>0</leafNum>...</page>
    for body in re.findall(r"<page>(.*?)</page>", scandata_xml, re.S):
        m_num = re.search(r"<leafNum>\s*(\d+)\s*</leafNum>", body)
        if not m_num:
            continue
        excluded = bool(re.search(r"<addToAccessFormats>\s*false\s*</addToAccessFormats>", body, re.I))
        entries.append((int(m_num.group(1)), not excluded))
    return entries


def access_leaves(
    jp2_names: list[str],
    scandata_xml: str,
    *,
    expected_page_count: int | None = None,
) -> list[str]:
    """Return JP2 leaf filenames included in the access PDF in page order."""
    sorted_names = sorted(jp2_names)
    parsed = _parse_scandata_pages(scandata_xml)
    if not parsed:
        return sorted_names

    excluded_zero = {num for num, inc in parsed if not inc}
    direct = [name for name in sorted_names if _leaf_number(name) not in excluded_zero]
    if expected_page_count is None or len(direct) == expected_page_count:
        return direct

    # Some Scribe archives index `leafNum` from 0 while JP2 files begin at `_0001.jp2`
    leaf_nums = [_leaf_number(n) for n in sorted_names if _leaf_number(n) >= 0]
    xml_nums = [num for num, _ in parsed]
    if leaf_nums and xml_nums:
        offset = min(leaf_nums) - min(xml_nums)
        if offset != 0:
            shifted_excluded = {num + offset for num in excluded_zero}
            shifted = [name for name in sorted_names if _leaf_number(name) not in shifted_excluded]
            if len(shifted) == expected_page_count:
                return shifted
    return direct


def fetch_archive_source(
    archive_id: str,
    book_id: str,
    *,
    sources_dir: str | Path,
    workers: int = 3,
    purge_cache: bool = False,
) -> dict[str, Any]:
    """Download derivative PDF + clean `_jp2.zip` + `scandata` from Archive.org and build `<book_id>.originals.pdf`."""
    clean_id = archive_id.strip()
    if not clean_id:
        raise SourcePreparationError("archive_id is required")

    src_root = Path(sources_dir)
    cache_dir = src_root / "archive_cache" / clean_id
    cache_dir.mkdir(parents=True, exist_ok=True)

    meta = _fetch_archive_metadata(clean_id)
    files_list = [f for f in (meta.get("files") or []) if isinstance(f, dict) and f.get("name")]
    if not files_list:
        raise SourcePreparationError(f"No downloadable files listed in Archive.org metadata for '{clean_id}'")

    pdf_entry = _select_derivative_pdf(clean_id, files_list)
    jp2_entry = _select_jp2_zip(clean_id, files_list)
    scandata_entry = _select_scandata_entry(clean_id, files_list)

    local_pdf = _download_archive_file(clean_id, pdf_entry, cache_dir)
    local_jp2 = _download_archive_file(clean_id, jp2_entry, cache_dir)

    scandata_xml = ""
    scandata_source_name: str | None = None
    if scandata_entry is not None:
        local_sd = _download_archive_file(clean_id, scandata_entry, cache_dir)
        scandata_source_name = str(scandata_entry["name"])
        if local_sd.suffix.lower() == ".zip":
            with zipfile.ZipFile(local_sd) as zf:
                xml_members = [n for n in zf.namelist() if n.lower().endswith(".xml")]
                if not xml_members:
                    raise SourcePreparationError(f"No XML found inside {local_sd}")
                chosen_xml = next((n for n in xml_members if "scandata" in n.lower()), xml_members[0])
                scandata_xml = zf.read(chosen_xml).decode("utf-8", errors="replace")
        else:
            scandata_xml = local_sd.read_text(encoding="utf-8", errors="replace")

    out_pdf = src_root / f"{book_id}.originals.pdf"
    report = build_originals_pdf(local_pdf, local_jp2, scandata_xml, out_pdf, workers=workers)
    report["archive_id"] = clean_id
    report["book_id"] = book_id
    report["archive_files"] = {
        "derivative_pdf": pdf_entry["name"],
        "jp2_zip": jp2_entry["name"],
        "scandata": scandata_source_name,
    }
    report_path = src_root / f"{book_id}.originals.report.json"
    atomic_write_json(report_path, report)

    if purge_cache and cache_dir.is_dir():
        shutil.rmtree(cache_dir, ignore_errors=True)

    return report


def _fetch_archive_metadata(archive_id: str) -> dict[str, Any]:
    url = f"{ARCHIVE_METADATA_BASE}/{archive_id}"
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            resp = requests.get(url, timeout=30)
            if resp.status_code == 200:
                data = resp.json()
                if data:
                    return data
                raise SourcePreparationError(f"Archive.org item '{archive_id}' returned empty metadata")
            if resp.status_code in {429, 500, 502, 503, 504} and attempt < 2:
                time.sleep(2.0 * (attempt + 1))
                continue
            raise SourcePreparationError(f"Archive.org metadata HTTP {resp.status_code} for '{archive_id}'")
        except SourcePreparationError:
            raise
        except Exception as exc:
            last_err = exc
            if attempt < 2:
                time.sleep(2.0 * (attempt + 1))
    raise SourcePreparationError(f"Failed fetching Archive.org metadata for '{archive_id}': {last_err}")


def _select_derivative_pdf(archive_id: str, files: list[dict[str, Any]]) -> dict[str, Any]:
    exact = f"{archive_id}.pdf".lower()
    for f in files:
        if str(f["name"]).lower() == exact:
            return f
    candidates = [
        f
        for f in files
        if str(f["name"]).lower().endswith(".pdf")
        and "/" not in str(f["name"])
        and not str(f["name"]).lower().endswith(("_bw.pdf", "_text.pdf", ".originals.pdf"))
    ]
    if not candidates:
        raise SourcePreparationError(f"No derivative access PDF found in Archive.org item '{archive_id}'")
    return max(candidates, key=lambda item: int(item.get("size") or 0))


def _select_jp2_zip(archive_id: str, files: list[dict[str, Any]]) -> dict[str, Any]:
    exact = f"{archive_id}_jp2.zip".lower()
    for f in files:
        if str(f["name"]).lower() == exact:
            return f
    processed = [
        f
        for f in files
        if str(f["name"]).lower().endswith("_jp2.zip") and not str(f["name"]).lower().endswith("_raw_jp2.zip")
    ]
    if processed:
        return processed[0]
    any_jp2 = [f for f in files if str(f["name"]).lower().endswith(".zip") and "jp2" in str(f["name"]).lower()]
    if not any_jp2:
        raise SourcePreparationError(f"No `_jp2.zip` camera scan archive found in Archive.org item '{archive_id}'")
    return any_jp2[0]


def _select_scandata_entry(archive_id: str, files: list[dict[str, Any]]) -> dict[str, Any] | None:
    by_lower = {str(f["name"]).lower(): f for f in files}
    for preferred in (f"{archive_id}_scandata.xml".lower(), "scandata.xml", "scandata.zip"):
        if preferred in by_lower:
            return by_lower[preferred]
    for f in files:
        low = str(f["name"]).lower()
        if low.endswith("_scandata.xml") or low.endswith("scandata.zip"):
            return f
    return None


def _download_archive_file(archive_id: str, file_meta: dict[str, Any], cache_dir: Path) -> Path:
    rel_name = str(file_meta["name"]).lstrip("/")
    expected_size = int(file_meta.get("size") or 0)
    dst = cache_dir / Path(rel_name).name
    if dst.is_file() and (expected_size <= 0 or dst.stat().st_size == expected_size):
        return dst

    lock_path = dst.with_suffix(dst.suffix + ".lock")
    with lock_path.open("a+", encoding="utf-8") as lock_fh:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
        try:
            if dst.is_file() and (expected_size <= 0 or dst.stat().st_size == expected_size):
                return dst

            url = f"{ARCHIVE_DOWNLOAD_BASE}/{archive_id}/{rel_name}"
            part = dst.with_suffix(f"{dst.suffix}.part.{os.getpid()}")
            last_err: Exception | None = None
            try:
                for attempt in range(3):
                    try:
                        with requests.get(url, stream=True, timeout=(20, 180)) as resp:
                            if resp.status_code in {429, 500, 502, 503, 504} and attempt < 2:
                                time.sleep(2.5 * (attempt + 1))
                                continue
                            resp.raise_for_status()
                            with part.open("wb") as handle:
                                for chunk in resp.iter_content(chunk_size=1024 * 256):
                                    if chunk:
                                        handle.write(chunk)
                        if expected_size > 0 and part.stat().st_size != expected_size:
                            raise SourcePreparationError(
                                f"Incomplete download for {rel_name}: got {part.stat().st_size} bytes, expected {expected_size}"
                            )
                        part.replace(dst)
                        return dst
                    except Exception as exc:
                        last_err = exc
                        if attempt < 2:
                            time.sleep(2.5 * (attempt + 1))
                raise SourcePreparationError(f"Failed downloading {url}: {last_err}")
            finally:
                part.unlink(missing_ok=True)
        finally:
            try:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass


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

    with fitz.open(pdf_path) as source:
        page_count = source.page_count
        rotations = [int(source[i].rotation or 0) for i in range(page_count)]
    with zipfile.ZipFile(jp2_zip) as archive:
        leaves = access_leaves(
            [n for n in archive.namelist() if n.lower().endswith(".jp2")],
            scandata_xml,
            expected_page_count=page_count,
        )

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
        tmp = out_path.with_suffix(f".part.{os.getpid()}.pdf")
        try:
            out.save(tmp, garbage=3, deflate=True)
            out.close()
            tmp.replace(out_path)
        finally:
            tmp.unlink(missing_ok=True)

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
        "match": round(_pair_correlation(rendered, original), 4),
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


def _raw_std(image: Image.Image) -> float:
    small = image.resize((96, 144), Image.Resampling.BOX)
    values = list(small.tobytes())
    mean = sum(values) / len(values)
    return (sum((v - mean) ** 2 for v in values) / len(values)) ** 0.5


def _pair_correlation(rendered: Image.Image, original: Image.Image) -> float:
    """Compare derivative PDF page vs JP2 leaf, treating matching blank/uniform flyleaves (`std -> 0`) as 1.0."""
    std_r = _raw_std(rendered)
    std_o = _raw_std(original)
    if std_r < 6.0 and std_o < 12.0:
        return 1.0
    return _score(_thumb(rendered), _thumb(original))


def _thumb(image: Image.Image) -> list[float]:
    small = ImageOps.autocontrast(image.resize((96, 144), Image.Resampling.BOX), cutoff=1)
    values = list(small.tobytes())
    mean = sum(values) / len(values)
    centred = [value - mean for value in values]
    norm = sum(value * value for value in centred) ** 0.5 or 1.0
    return [value / norm for value in centred]


def _score(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))

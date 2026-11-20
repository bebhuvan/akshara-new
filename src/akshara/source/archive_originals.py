"""Rebuild an Archive.org source PDF from clean _jp2.zip camera scans while keeping OCR witnesses.

Upgraded from `akshara_rebuild`:
- Preserves page-for-page embedded OCR text layer and geometry while overlaying unblotted JP2 pixels.
- Supports rotated PDF pages (90/180/270 degrees) instead of aborting on broadside leaves.
- Verifies leaf-to-page alignment via scandata.xml and >=0.90 thumbnail correlation (fail-closed).
"""

from __future__ import annotations

import fcntl
import gzip
import io
import os
import re
import shutil
import struct
import time
import zipfile
import zlib
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any
from urllib.parse import quote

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
_IMAGE_LEAF_EXTS: tuple[str, ...] = (".jp2", ".j2k", ".jpx", ".tif", ".tiff")


def _is_valid_archive_member(name: str, exts: tuple[str, ...]) -> bool:
    low = name.lower()
    base = low.rsplit("/", 1)[-1]
    return low.endswith(exts) and "__macosx/" not in low and not base.startswith("._")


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


def _leaves_excluding(numbered: list[tuple[int, str]], excluded: set[int]) -> list[str]:
    return [name for num, name in numbered if num not in excluded]


def access_leaves(
    jp2_names: list[str],
    scandata_xml: str,
    *,
    expected_page_count: int | None = None,
) -> list[str]:
    """Return JP2/TIFF leaf filenames included in the access PDF in page order."""
    sorted_names = sorted(jp2_names)
    parsed = _parse_scandata_pages(scandata_xml)
    if not parsed:
        return sorted_names

    numbered = [(_leaf_number(n), n) for n in sorted_names]
    leaf_nums = [num for num, _ in numbered if num >= 0]
    xml_nums = [num for num, _ in parsed]
    excluded_zero = {num for num, inc in parsed if not inc}

    # Some Scribe archives index `leafNum` from 0 while JP2/TIFF files begin at `_0001`
    offset = (min(leaf_nums) - min(xml_nums)) if (leaf_nums and xml_nums) else 0
    aligned_preferred = bool(
        offset != 0 and len(xml_nums) == len(leaf_nums) and max(leaf_nums) == max(xml_nums) + offset
    )
    direct = _leaves_excluding(numbered, excluded_zero)
    aligned = _leaves_excluding(numbered, {n + offset for n in excluded_zero}) if offset != 0 else direct

    if expected_page_count is None:
        return aligned if aligned_preferred else direct

    candidates = [aligned, direct] if aligned_preferred else [direct, aligned]
    for cand in candidates:
        if len(cand) == expected_page_count:
            return cand
    for shift in (1, -1):
        shifted = _leaves_excluding(numbered, {n + shift for n in excluded_zero})
        if len(shifted) == expected_page_count:
            return shifted
    return candidates[0]


def _decode_scandata_bytes(raw: bytes) -> str:
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return raw.decode("utf-8", errors="replace")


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

    local_pdf = _download_archive_file(clean_id, pdf_entry, cache_dir, meta=meta)
    local_jp2 = _download_archive_file(clean_id, jp2_entry, cache_dir, meta=meta)

    scandata_xml = ""
    scandata_source_name: str | None = None
    if scandata_entry is not None:
        local_sd = _download_archive_file(clean_id, scandata_entry, cache_dir, meta=meta)
        scandata_source_name = str(scandata_entry["name"])
        if local_sd.suffix.lower() == ".zip":
            with zipfile.ZipFile(local_sd) as zf:
                xml_members = [n for n in zf.namelist() if _is_valid_archive_member(n, (".xml",))]
                if not xml_members:
                    raise SourcePreparationError(f"No XML found inside {local_sd}")
                chosen_xml = next((n for n in xml_members if "scandata" in n.lower()), xml_members[0])
                scandata_xml = _decode_scandata_bytes(zf.read(chosen_xml))
        else:
            scandata_xml = _decode_scandata_bytes(local_sd.read_bytes())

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
    if any_jp2:
        return any_jp2[0]
    tif_exact = f"{archive_id}_tif.zip".lower()
    for f in files:
        if str(f["name"]).lower() == tif_exact:
            return f
    any_tif = [
        f
        for f in files
        if str(f["name"]).lower().endswith("_tif.zip")
        or (str(f["name"]).lower().endswith(".zip") and "tif" in str(f["name"]).lower())
    ]
    if not any_tif:
        raise SourcePreparationError(
            f"No `_jp2.zip` or `_tif.zip` camera scan archive found in Archive.org item '{archive_id}'"
        )
    return any_tif[0]


def _select_scandata_entry(archive_id: str, files: list[dict[str, Any]]) -> dict[str, Any] | None:
    by_lower = {str(f["name"]).lower(): f for f in files}
    for preferred in (
        f"{archive_id}_scandata.xml".lower(),
        f"{archive_id}_scandata.xml.gz".lower(),
        "scandata.xml",
        "scandata.xml.gz",
        "scandata.zip",
    ):
        if preferred in by_lower:
            return by_lower[preferred]
    for f in files:
        low = str(f["name"]).lower()
        if low.endswith(("_scandata.xml", "_scandata.xml.gz", "scandata.xml.gz", "scandata.zip")):
            return f
    return None


def _candidate_download_urls(
    archive_id: str,
    rel_name: str,
    meta: dict[str, Any] | None = None,
) -> list[str]:
    """Build primary Archive.org download URL plus direct `d1`/`d2`/`server` mirrors."""
    urls = [f"{ARCHIVE_DOWNLOAD_BASE}/{archive_id}/{rel_name}"]
    if isinstance(meta, dict):
        raw_dir = str(meta.get("dir") or f"/0/items/{archive_id}").rstrip("/")
        if not raw_dir.startswith("/"):
            raw_dir = f"/{raw_dir}"
        for key in ("d1", "d2", "server"):
            host = str(meta.get(key) or "").strip()
            if host:
                cand = f"https://{host}{raw_dir}/{rel_name}"
                if cand not in urls:
                    urls.append(cand)
    return urls


def _download_archive_file(
    archive_id: str,
    file_meta: dict[str, Any],
    cache_dir: Path,
    *,
    meta: dict[str, Any] | None = None,
) -> Path:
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

            urls = _candidate_download_urls(archive_id, rel_name, meta)
            total_attempts = max(3, len(urls))
            part = dst.with_suffix(f"{dst.suffix}.part.{os.getpid()}")
            last_err: Exception | None = None
            try:
                for attempt in range(total_attempts):
                    cur_url = urls[min(attempt, len(urls) - 1)]
                    try:
                        with requests.get(cur_url, stream=True, timeout=(20, 180)) as resp:
                            if resp.status_code in {429, 500, 502, 503, 504} and attempt < total_attempts - 1:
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
                        part.unlink(missing_ok=True)
                        if attempt < total_attempts - 1:
                            time.sleep(2.5 * (attempt + 1))
                raise SourcePreparationError(f"Failed downloading {urls[0]}: {last_err}")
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
            [n for n in archive.namelist() if _is_valid_archive_member(n, _IMAGE_LEAF_EXTS)],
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
            if leaf.lower().endswith((".tif", ".tiff")):
                with Image.open(io.BytesIO(stream_bytes)) as t_img:
                    buf = io.BytesIO()
                    out_t = t_img if t_img.mode in {"1", "L", "RGB"} else t_img.convert("RGB")
                    out_t.save(buf, format="PNG")
                    stream_bytes = buf.getvalue()
            if rot:
                target.set_rotation(0)
            target.insert_image(
                target.rect,
                stream=stream_bytes,
                keep_proportion=False,
                overlay=True,
                rotate=0,
            )
            if rot:
                target.set_rotation(rot)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = out_path.with_suffix(f".part.{os.getpid()}.pdf")
        try:
            out.save(tmp, garbage=3, deflate=True)
            out.close()
            if any(rotations):
                with fitz.open(tmp) as built, zipfile.ZipFile(jp2_zip) as check_arch:
                    for idx, rot in enumerate(rotations):
                        if not rot:
                            continue
                        leaf = leaves[idx]
                        with Image.open(io.BytesIO(check_arch.read(leaf))) as raw_img:
                            expected = raw_img.convert("L").rotate(-rot, expand=True)
                        rendered = _render_gray(built[idx], expected.height)
                        corr = _pair_correlation(rendered, expected)
                        if corr < MATCH_MIN:
                            raise SourcePreparationError(
                                f"Post-build rotated leaf {idx + 1} ({leaf}, rot={rot}°) "
                                f"failed correlation ({corr:.4f} < {MATCH_MIN})"
                            )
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
    match = re.search(r"_(\d{4,5})\.(?:jp2|j2k|jpx|tif|tiff|jpg|jpeg)$", name, re.IGNORECASE)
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
    score = _score(_thumb(rendered, cutoff=1), _thumb(original, cutoff=1))
    if score < MATCH_MIN and std_r < 15.0 and std_o < 15.0:
        score = max(score, _score(_thumb(rendered, cutoff=0), _thumb(original, cutoff=0)))
    return score


def _thumb(image: Image.Image, cutoff: int = 1) -> list[float]:
    small = ImageOps.autocontrast(image.resize((96, 144), Image.Resampling.BOX), cutoff=cutoff)
    values = list(small.tobytes())
    mean = sum(values) / len(values)
    centred = [value - mean for value in values]
    norm = sum(value * value for value in centred) ** 0.5 or 1.0
    return [value / norm for value in centred]


def _score(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def _parse_eocd(tail: bytes, total_size: int, tail_start: int) -> tuple[int, int]:
    """Locate standard or ZIP64 End-of-Central-Directory record and return `(cd_offset, cd_size)`."""
    sig = b"PK\x05\x06"
    pos = tail.rfind(sig)
    if pos < 0 or pos + 22 > len(tail):
        raise SourcePreparationError("ZIP End-of-Central-Directory record not found in HTTP Range tail")
    _, _, _, _, _, cd_size, cd_offset, _ = struct.unpack_from("<IHHHHIIH", tail, pos)
    if cd_offset == 0xFFFFFFFF or cd_size == 0xFFFFFFFF:
        loc_sig = b"PK\x06\x07"
        loc_pos = tail.rfind(loc_sig, 0, pos)
        if loc_pos >= 0 and loc_pos + 20 <= len(tail):
            _, _, eocd64_off, _ = struct.unpack_from("<IIQI", tail, loc_pos)
            rel_off = int(eocd64_off) - tail_start
            if 0 <= rel_off and rel_off + 56 <= len(tail) and tail[rel_off : rel_off + 4] == b"PK\x06\x06":
                _, _, _, _, _, _, _, _, z64_cd_size, z64_cd_offset = struct.unpack_from("<IQHHIIQQQQ", tail, rel_off)
                return int(z64_cd_offset), int(z64_cd_size)
        eocd64_pos = tail.rfind(b"PK\x06\x06", 0, pos)
        if eocd64_pos >= 0 and eocd64_pos + 56 <= len(tail):
            _, _, _, _, _, _, _, _, z64_cd_size, z64_cd_offset = struct.unpack_from("<IQHHIIQQQQ", tail, eocd64_pos)
            return int(z64_cd_offset), int(z64_cd_size)
        raise SourcePreparationError("ZIP64 End-of-Central-Directory record not found in HTTP Range tail")
    return int(cd_offset), int(cd_size)


def _parse_central_directory_entries(cd_bytes: bytes) -> list[tuple[str, int, int, int, int]]:
    """Return list of `(name, compress_type, comp_size, uncomp_size, local_header_offset)` from raw CD bytes."""
    entries: list[tuple[str, int, int, int, int]] = []
    pos = 0
    end = len(cd_bytes)
    while pos + 46 <= end:
        if cd_bytes[pos : pos + 4] != b"PK\x01\x02":
            break
        (
            _,
            _,
            _,
            _,
            compress_type,
            _,
            _,
            _,
            comp_size,
            uncomp_size,
            name_len,
            extra_len,
            comment_len,
            _,
            _,
            _,
            local_off,
        ) = struct.unpack_from("<IHHHHHHIIIHHHHHII", cd_bytes, pos)
        name_start = pos + 46
        name_end = name_start + name_len
        if name_end > end:
            break
        fname = cd_bytes[name_start:name_end].decode("utf-8", errors="replace")
        if comp_size == 0xFFFFFFFF or uncomp_size == 0xFFFFFFFF or local_off == 0xFFFFFFFF:
            extra_bytes = cd_bytes[name_end : min(end, name_end + extra_len)]
            epos = 0
            while epos + 4 <= len(extra_bytes):
                eid, elen = struct.unpack_from("<HH", extra_bytes, epos)
                epos += 4
                if eid == 0x0001 and epos + elen <= len(extra_bytes):
                    zoff = epos
                    if uncomp_size == 0xFFFFFFFF and zoff + 8 <= epos + elen:
                        uncomp_size = struct.unpack_from("<Q", extra_bytes, zoff)[0]
                        zoff += 8
                    if comp_size == 0xFFFFFFFF and zoff + 8 <= epos + elen:
                        comp_size = struct.unpack_from("<Q", extra_bytes, zoff)[0]
                        zoff += 8
                    if local_off == 0xFFFFFFFF and zoff + 8 <= epos + elen:
                        local_off = struct.unpack_from("<Q", extra_bytes, zoff)[0]
                    break
                epos += elen
        entries.append((fname, int(compress_type), int(comp_size), int(uncomp_size), int(local_off)))
        pos = name_end + extra_len + comment_len
    return entries


def _http_range_get(url: str, start: int, end: int, *, timeout: float = 30.0) -> bytes:
    headers = {"Range": f"bytes={start}-{end}"}
    resp = requests.get(url, headers=headers, timeout=timeout)
    if resp.status_code not in {200, 206}:
        raise SourcePreparationError(f"HTTP Range {start}-{end} failed with status {resp.status_code} for {url}")
    data = resp.content
    if resp.status_code == 200 and start > 0 and len(data) > end - start + 1:
        return data[start : end + 1]
    return data


def _fetch_single_zip_member_via_http_range(
    url: str,
    zip_size: int,
    leaf_selector: Callable[[list[str]], str],
    *,
    timeout: float = 30.0,
) -> tuple[str, bytes]:
    """Fetch a single leaf payload from a remote ZIP archive using HTTP `Range` requests only."""
    if zip_size <= 22:
        head_resp = requests.head(url, allow_redirects=True, timeout=timeout)
        zip_size = int(head_resp.headers.get("Content-Length") or 0)
    if zip_size <= 22:
        raise SourcePreparationError(f"Cannot determine remote ZIP byte length for {url}")

    tail_len = min(zip_size, 262_144)
    tail_start = max(0, zip_size - tail_len)
    tail_bytes = _http_range_get(url, tail_start, zip_size - 1, timeout=timeout)
    cd_offset, cd_size = _parse_eocd(tail_bytes, zip_size, tail_start)
    if cd_offset >= tail_start and (cd_offset - tail_start + cd_size) <= len(tail_bytes):
        cd_bytes = tail_bytes[cd_offset - tail_start : cd_offset - tail_start + cd_size]
    else:
        cd_bytes = _http_range_get(url, cd_offset, cd_offset + cd_size - 1, timeout=timeout)

    entries = _parse_central_directory_entries(cd_bytes)
    entry_map = {name: item for item in entries for name in [item[0]]}
    chosen_name = leaf_selector([e[0] for e in entries])
    _, compress_type, comp_size, _, local_off = entry_map[chosen_name]

    span = 30 + len(chosen_name.encode("utf-8", errors="replace")) + 512 + comp_size
    chunk = _http_range_get(url, local_off, min(zip_size - 1, local_off + span - 1), timeout=timeout)
    if len(chunk) < 30 or chunk[:4] != b"PK\x03\x04":
        raise SourcePreparationError(f"Invalid local ZIP header for {chosen_name} at offset {local_off}")
    name_len, extra_len = struct.unpack_from("<HH", chunk, 26)
    data_start = 30 + name_len + extra_len
    if data_start + comp_size > len(chunk):
        abs_start = local_off + data_start
        abs_end = min(zip_size - 1, abs_start + comp_size - 1)
        payload = _http_range_get(url, abs_start, abs_end, timeout=timeout)
    else:
        payload = chunk[data_start : data_start + comp_size]
    if len(payload) != comp_size:
        raise SourcePreparationError(
            f"Truncated ZIP member payload for {chosen_name}: got {len(payload)} bytes, expected {comp_size}"
        )
    if compress_type == 0:
        return chosen_name, payload
    if compress_type == 8:
        return chosen_name, zlib.decompress(payload, -zlib.MAX_WBITS)
    raise SourcePreparationError(f"Unsupported ZIP compression method {compress_type} for {chosen_name}")


def _scandata_leaf_for_printed_folio(scandata_xml: str, printed_folio: str | None) -> int | None:
    """Resolve `printed_folio` via `<pageNumber>` in `scandata.xml` to a `leafNum` when uniquely present."""
    target = re.sub(r"\s+", "", str(printed_folio or "").casefold())
    if not target or not scandata_xml.strip():
        return None
    matches: list[int] = []
    for attr_num, body in re.findall(r'<page(?:\s+[^>]*leafNum="(\d+)"[^>]*)?>(.*?)</page>', scandata_xml, re.S):
        m_pn = re.search(r"<pageNumber>\s*([^<\s][^<]*?)\s*</pageNumber>", body, re.I)
        if not m_pn:
            continue
        pn_norm = re.sub(r"\s+", "", m_pn.group(1).casefold())
        if pn_norm != target:
            continue
        leaf_num_str = attr_num
        if not leaf_num_str:
            m_ln = re.search(r"<leafNum>\s*(\d+)\s*</leafNum>", body)
            leaf_num_str = m_ln.group(1) if m_ln else ""
        if leaf_num_str:
            matches.append(int(leaf_num_str))
    if len(matches) == 1:
        return matches[0]
    return None


def fetch_backup_witness_leaf_png(
    backup_archive_id: str,
    page_number: int,
    out_png: str | Path,
    *,
    expected_page_count: int | None = None,
    printed_folio: str | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Fetch a single leaf scan from a backup Archive.org witness via HTTP Range and save it as PNG."""
    clean_id = backup_archive_id.strip()
    meta = _fetch_archive_metadata(clean_id)
    files_list = [f for f in (meta.get("files") or []) if isinstance(f, dict) and f.get("name")]
    jp2_entry = _select_jp2_zip(clean_id, files_list)
    scandata_entry = _select_scandata_entry(clean_id, files_list)
    scandata_xml = ""
    if scandata_entry is not None:
        sd_url = f"{ARCHIVE_DOWNLOAD_BASE}/{quote(clean_id, safe='')}/{quote(str(scandata_entry['name']).lstrip('/'), safe='/')}"
        sd_resp = requests.get(sd_url, timeout=timeout)
        if sd_resp.status_code == 200:
            raw_sd = sd_resp.content
            if str(scandata_entry["name"]).lower().endswith(".zip"):
                with zipfile.ZipFile(io.BytesIO(raw_sd)) as zf:
                    xmls = [n for n in zf.namelist() if _is_valid_archive_member(n, (".xml",))]
                    if xmls:
                        chosen = next((n for n in xmls if "scandata" in n.lower()), xmls[0])
                        scandata_xml = _decode_scandata_bytes(zf.read(chosen))
            else:
                scandata_xml = _decode_scandata_bytes(raw_sd)

    zip_url = (
        f"{ARCHIVE_DOWNLOAD_BASE}/{quote(clean_id, safe='')}/{quote(str(jp2_entry['name']).lstrip('/'), safe='/')}"
    )
    zip_size = int(jp2_entry.get("size") or 0)

    def _pick_leaf(all_names: list[str]) -> str:
        img_names = [n for n in all_names if _is_valid_archive_member(n, _IMAGE_LEAF_EXTS)]
        ordered = access_leaves(img_names, scandata_xml, expected_page_count=expected_page_count)
        folio_leaf = _scandata_leaf_for_printed_folio(scandata_xml, printed_folio)
        if folio_leaf is not None:
            by_num = {_leaf_number(n): n for n in ordered}
            img_nums = [_leaf_number(n) for n in img_names if _leaf_number(n) >= 0]
            xml_nums = [num for num, _ in _parse_scandata_pages(scandata_xml)]
            offset = (
                (min(img_nums) - min(xml_nums))
                if (
                    img_nums
                    and xml_nums
                    and len(xml_nums) == len(img_nums)
                    and max(img_nums) == max(xml_nums) + (min(img_nums) - min(xml_nums))
                )
                else 0
            )
            if (folio_leaf + offset) in by_num:
                return by_num[folio_leaf + offset]
            if folio_leaf in by_num:
                return by_num[folio_leaf]
        idx = page_number - 1
        if idx < 0 or idx >= len(ordered):
            raise SourcePreparationError(
                f"Backup witness {clean_id!r} has {len(ordered)} access leaves; page {page_number} out of range"
            )
        return ordered[idx]

    leaf_name, leaf_bytes = _fetch_single_zip_member_via_http_range(zip_url, zip_size, _pick_leaf, timeout=timeout)
    out_path = Path(out_png)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(leaf_bytes)) as raw_img:
        raw_img.convert("RGB").save(out_path, format="PNG")
    return {
        "backup_archive_id": clean_id,
        "page_number": page_number,
        "leaf": leaf_name,
        "png_path": str(out_path),
    }

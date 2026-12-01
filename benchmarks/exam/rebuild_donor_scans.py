"""Replace the exam's donor pages with the camera images archive.org holds for them (DECISIONS D23).

The 23 `donor-*` exam pages were copied from Internet Archive PDFs whose letters are drawn through a lossy
JBIG2 mask, which can swap digits (Dutt p. 314: print 15,043, mask 15,048). For each donor page this script:

1. reads the archive.org identifier from the donor PDF's metadata,
2. downloads only that page's camera JP2 out of the item's `_jp2.zip` (archive.org serves single members),
3. accepts it only if it correlates with the old page image (same check as `archive_originals.py`),
4. draws it over the page in `sources/exam-v1.pdf`, as the originals builder does, and rewrites the stored
   scan image.

Answer keys are not changed here. They were re-checked by hand (D23): every key token that differs from
archive.org's own OCR (made from the camera images) by a digit or letter pair JBIG2 confuses was compared on
the old and new images; only Dutt p. 314 had key values copied from the mask.

It changes `sources/exam-v1.pdf`, `books/exam-v1/book.toml` (hash), `exam.json` (hashes and the leaf used)
and `scans/donor-*.jpg`. Network: archive.org only, a few MB in all. No model calls.

Run from the repo root: uv run --frozen python benchmarks/exam/rebuild_donor_scans.py
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote, unquote

import pymupdf as fitz
import requests
from PIL import Image

from akshara.source.archive_originals import (
    MATCH_MIN,
    _fetch_archive_metadata,
    _pair_correlation,
    _render_gray,
    _select_jp2_zip,
    _select_scandata_entry,
    access_leaves,
)

ROOT = Path(__file__).resolve().parents[2]
EXAM = ROOT / "benchmarks" / "exam"
DONOR = Path("/home/bebhuvan/Documents/Bhuvan/Akshara/akshara_flash/Akshara Flash 5 (5.5 GPT)/akshara_rebuild")
EXAM_PDF = ROOT / "sources" / "exam-v1.pdf"
CACHE = ROOT / "sources" / "archive_cache"
SCAN_HEIGHT = 2000


def archive_id_of(pdf: Path) -> str:
    with fitz.open(pdf) as doc:
        keywords = doc.metadata.get("keywords") or ""
    match = re.search(r"archive\.org/details/([^\s/]+)", keywords)
    if not match:
        raise SystemExit(f"{pdf.name}: no archive.org identifier in PDF metadata")
    return match.group(1)


def get(url: str) -> bytes:
    resp = requests.get(url, timeout=(20, 120))
    resp.raise_for_status()
    return resp.content


def item_leaves(archive_id: str, page_count: int) -> tuple[str, list[str]]:
    """Return the `_jp2.zip` name and its JP2 members in access-PDF page order."""
    files = _fetch_archive_metadata(archive_id).get("files") or []
    zip_name = str(_select_jp2_zip(archive_id, files)["name"])
    scandata = _select_scandata_entry(archive_id, files)
    scandata_xml = ""
    if scandata is not None and str(scandata["name"]).lower().endswith(".xml"):
        scandata_xml = get(f"https://archive.org/download/{archive_id}/{scandata['name']}").decode(
            "utf-8", errors="replace"
        )
    listing = get(f"https://archive.org/download/{archive_id}/{zip_name}/").decode("utf-8", errors="replace")
    zip_tail = re.escape(zip_name.split("/")[-1])
    members = sorted({unquote(m) for m in re.findall(zip_tail + r'/([^"&/]+\.jp2)"', listing)})
    if not members:
        raise SystemExit(f"{archive_id}: could not list {zip_name}")
    return zip_name, access_leaves(members, scandata_xml, expected_page_count=page_count)


def fetch_leaf(archive_id: str, zip_name: str, member: str) -> bytes:
    dst = CACHE / archive_id / "leaves" / Path(member).name
    if not dst.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(get(f"https://archive.org/download/{archive_id}/{zip_name}/{quote(member, safe='')}"))
    return dst.read_bytes()


def matching_leaf(archive_id: str, page_count: int, page_no: int, old: fitz.Page) -> tuple[str, bytes, float]:
    """Find the camera leaf for `page_no`, trying neighbours if scandata is off by one or two."""
    zip_name, leaves = item_leaves(archive_id, page_count)
    best: tuple[str, bytes, float] | None = None
    for idx in sorted(range(page_no - 3, page_no + 2), key=lambda i: abs(i - (page_no - 1))):
        if not 0 <= idx < len(leaves):
            continue
        raw = fetch_leaf(archive_id, zip_name, leaves[idx])
        with Image.open(io.BytesIO(raw)) as im:
            leaf = im.convert("L")
        score = _pair_correlation(_render_gray(old, leaf.height), leaf)
        if best is None or score > best[2]:
            best = (leaves[idx], raw, score)
        if score >= 0.97:
            break
    if best is None or best[2] < MATCH_MIN:
        raise SystemExit(f"{archive_id} p{page_no}: no camera leaf matches (best {best and best[2]:.3f})")
    return best


def main() -> int:
    manifest_path = EXAM / "exam.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    pages = manifest["pages"]
    doc = fitz.open(EXAM_PDF)
    summary = []
    for index, page in enumerate(pages):
        if not page["id"].startswith("donor-"):
            continue
        scan = page["scan"]
        target = doc[index]
        donor_pdf = DONOR / scan["pdf"]
        archive_id = archive_id_of(donor_pdf)
        if target.get_image_info() and len(target.get_image_info()) > 2:
            raise SystemExit(f"{page['id']}: exam page already has a camera overlay; start from the old PDF")
        member, raw, score = matching_leaf(archive_id, scan["page_count"], scan["page"], target)
        with Image.open(io.BytesIO(raw)) as im:
            camera = im.convert("L")
        target.insert_image(target.rect, stream=raw, keep_proportion=False, overlay=True)

        scan_img = camera.resize(
            (round(camera.width * SCAN_HEIGHT / camera.height), SCAN_HEIGHT), Image.Resampling.LANCZOS
        )
        scan_path = EXAM / scan["image"]
        scan_img.save(scan_path, format="JPEG", quality=92)
        scan["image_sha256"] = hashlib.sha256(scan_path.read_bytes()).hexdigest()
        scan["camera_leaf"] = {
            "archive_id": archive_id,
            "leaf": member,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "match": round(score, 4),
        }
        summary.append((page["id"], archive_id, Path(member).name, round(score, 3)))
        print(*summary[-1], flush=True)

    tmp = EXAM_PDF.with_suffix(".part.pdf")
    doc.save(tmp, garbage=3, deflate=True)
    doc.close()
    tmp.replace(EXAM_PDF)
    new_sha = hashlib.sha256(EXAM_PDF.read_bytes()).hexdigest()
    toml = ROOT / "books" / "exam-v1" / "book.toml"
    toml.write_text(
        re.sub(r'source_pdf_sha256 = "[0-9a-f]+"', f'source_pdf_sha256 = "{new_sha}"', toml.read_text()),
        encoding="utf-8",
    )
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(summary)} donor pages replaced; exam-v1.pdf sha256 {new_sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

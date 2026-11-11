"""PyMuPDF page rendering, OCR witness extraction, blank/tissue-guard preflight, and bbox cropping."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageFilter, ImageOps

from akshara.core.hashes import sha256_bytes, sha256_file

INK_DARK_THRESHOLD = 175
BLANK_GLOBAL_INK_MAX = 0.0025
BLANK_LOCAL_TILE_MAX = 0.035


@dataclass(frozen=True)
class PagePreflight:
    page_number: int
    width_pt: float
    height_pt: float
    witness_text: str
    witness_char_count: int
    global_ink_ratio: float
    max_tile_ink_ratio: float
    is_blank_or_tissue: bool
    likely_sideways: bool
    source_page_sha256: str
    render_px: tuple[int, int] = (0, 0)
    native_optical_dpi: float | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "page_number": self.page_number,
            "width_pt": round(self.width_pt, 2),
            "height_pt": round(self.height_pt, 2),
            "witness_char_count": self.witness_char_count,
            "global_ink_ratio": round(self.global_ink_ratio, 6),
            "max_tile_ink_ratio": round(self.max_tile_ink_ratio, 6),
            "is_blank_or_tissue": self.is_blank_or_tissue,
            "likely_sideways": self.likely_sideways,
            "source_page_sha256": self.source_page_sha256,
        }
        if self.render_px != (0, 0):
            out["render_px"] = list(self.render_px)
        if self.native_optical_dpi is not None:
            out["native_optical_dpi"] = round(self.native_optical_dpi, 1)
        return out


def inspect_page_optical_dpi(page: Any) -> dict[str, Any]:
    """Inspect embedded raster images on `page` to measure true optical DPI and detect MRC split-layer PDFs."""
    rect = page.rect
    page_w_pt = max(1.0, float(rect.width))
    page_h_pt = max(1.0, float(rect.height))
    page_area_pt = page_w_pt * page_h_pt
    try:
        infos = page.get_image_info() or []
    except Exception:
        infos = []

    spanning: list[dict[str, Any]] = []
    large_illustrations = 0
    for info in infos:
        iw = int(info.get("width") or 0)
        ih = int(info.get("height") or 0)
        bbox = info.get("bbox") or (0, 0, 0, 0)
        bw = max(0.0, float(bbox[2]) - float(bbox[0]))
        bh = max(0.0, float(bbox[3]) - float(bbox[1]))
        cov = (bw * bh) / page_area_pt
        if iw <= 0 or ih <= 0:
            continue
        if cov >= 0.45:
            # Effective optical DPI relative to the physical bounding box in PDF points (72 pt = 1 inch)
            eff_long_in = max(bw, bh, 1.0) / 72.0
            opt_dpi = max(iw, ih) / eff_long_in
            spanning.append(
                {
                    "width_px": iw,
                    "height_px": ih,
                    "coverage": cov,
                    "optical_dpi": opt_dpi,
                    "bpc": int(info.get("bpc") or 8),
                }
            )
        elif 0.08 <= cov < 0.45 and min(iw, ih) >= 180:
            large_illustrations += 1

    if not spanning:
        return {
            "has_full_page_scan": False,
            "native_long_px": None,
            "optical_dpi": None,
            "is_mrc_derivative": False,
            "large_illustration_count": large_illustrations,
        }

    # MRC derivative PDFs embed multiple overlapping full-page layers (e.g. 100-DPI color background + 1-bpc mask);
    # rebuilt `.originals.pdf` overlays a single high-resolution 8-bpc JP2 scan at the end.
    high_bpc = [s for s in spanning if s["bpc"] > 1]
    best = max(high_bpc or spanning, key=lambda s: s["width_px"] * s["height_px"])
    has_1bit_mask = any(s["bpc"] == 1 for s in spanning)
    low_res_bg = any(s["bpc"] > 1 and s["optical_dpi"] < 190 for s in spanning)
    top_layer_sharp = spanning[-1]["bpc"] > 1 and spanning[-1]["optical_dpi"] >= 240
    is_mrc = len(spanning) >= 2 and (has_1bit_mask or low_res_bg) and not top_layer_sharp

    return {
        "has_full_page_scan": True,
        "native_long_px": max(best["width_px"], best["height_px"]),
        "optical_dpi": float(best["optical_dpi"]),
        "is_mrc_derivative": is_mrc,
        "large_illustration_count": large_illustrations,
    }


def compute_optimal_render_zoom(
    page: Any,
    *,
    dpi: int = 300,
    min_long_px: int = 2200,
    max_long_px: int = 3600,
) -> tuple[float, float | None]:
    """Compute `(zoom, native_optical_dpi)` so embedded camera scans render 1:1 at native pixels without
    resampling blur on small octavo trims or runaway resolution explosions on `1 pt = 1 px` PDFs.
    """
    if dpi < 200:
        return dpi / 72.0, None

    rect = page.rect
    pt_long = max(1.0, float(rect.width), float(rect.height))
    is_landscape = float(rect.width) > float(rect.height) * 1.12
    eff_max_px = max(max_long_px, 4000) if is_landscape else max_long_px

    opt = inspect_page_optical_dpi(page)
    native_long_px = opt.get("native_long_px")
    native_dpi = opt.get("optical_dpi")

    if native_long_px:
        if native_long_px >= min_long_px:
            target_long_px = min(float(eff_max_px), float(native_long_px))
        else:
            # Low-res scan: honour requested `dpi` up to `eff_max_px`, never below `native_long_px`
            requested_px = pt_long * (dpi / 72.0)
            target_long_px = min(float(eff_max_px), max(float(native_long_px), requested_px))
        return max(0.25, target_long_px / pt_long), native_dpi

    # Born-digital / vector PDF page: honour `dpi` clamped to `eff_max_px`
    requested_px = pt_long * (dpi / 72.0)
    target_long_px = min(float(eff_max_px), requested_px)
    return max(0.25, target_long_px / pt_long), None


def inspect_and_render_page(
    pdf_path: str | Path,
    page_number: int,
    out_png: str | Path,
    *,
    dpi: int = 220,
    out_witness_txt: str | Path | None = None,
) -> PagePreflight:
    """Render 1-based `page_number` to PNG, extract OCR witness, and compute deterministic ink preflight."""
    import pymupdf as fitz

    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    with fitz.open(pdf_path) as doc:
        if page_number < 1 or page_number > doc.page_count:
            raise IndexError(f"Page {page_number} out of range 1..{doc.page_count}")
        page = doc[page_number - 1]
        witness_text = page.get_text("text") or ""
        zoom, native_dpi = compute_optimal_render_zoom(page, dpi=dpi)
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        render_dims = (int(pix.width), int(pix.height))
        png_bytes = pix.tobytes("png")
        out_png.write_bytes(png_bytes)
        width_pt, height_pt = float(page.rect.width), float(page.rect.height)

    if out_witness_txt is not None:
        wpath = Path(out_witness_txt)
        wpath.parent.mkdir(parents=True, exist_ok=True)
        wpath.write_text(witness_text, encoding="utf-8")

    with Image.open(out_png) as img:
        global_ink, max_tile_ink = measure_ink_density(img)
        likely_sideways = _detect_sideways_hint(img, witness_text)

    clean_witness_chars = len("".join(ch for ch in witness_text if not ch.isspace()))
    # Tissue guards & flyleaf blanks have minuscule global ink and no dense local text block
    is_blank = (
        global_ink <= BLANK_GLOBAL_INK_MAX
        and max_tile_ink <= BLANK_LOCAL_TILE_MAX
        and clean_witness_chars < 12
    )
    return PagePreflight(
        page_number=page_number,
        width_pt=width_pt,
        height_pt=height_pt,
        witness_text=witness_text,
        witness_char_count=clean_witness_chars,
        global_ink_ratio=global_ink,
        max_tile_ink_ratio=max_tile_ink,
        is_blank_or_tissue=is_blank,
        likely_sideways=likely_sideways,
        source_page_sha256=sha256_bytes(png_bytes),
        render_px=render_dims,
        native_optical_dpi=native_dpi,
    )


def measure_ink_density(image: Image.Image, grid: int = 8) -> tuple[float, float]:
    """Return (global_ink_ratio, max_grid_tile_ink_ratio) after 5% border trim to ignore scan frame bars."""
    gray = ImageOps.autocontrast(image.convert("L"), cutoff=1)
    w, h = gray.size
    trim_x, trim_y = int(w * 0.05), int(h * 0.05)
    inner = gray.crop((trim_x, trim_y, max(trim_x + 1, w - trim_x), max(trim_y + 1, h - trim_y)))
    iw, ih = inner.size
    total_px = max(1, iw * ih)
    binary = inner.point(lambda v: 1 if v < INK_DARK_THRESHOLD else 0)
    hist = binary.histogram()
    global_ink = hist[1] / total_px if len(hist) > 1 else 0.0

    max_tile = 0.0
    tw, th = max(1, iw // grid), max(1, ih // grid)
    for gx in range(grid):
        for gy in range(grid):
            tile = binary.crop((gx * tw, gy * th, min(iw, (gx + 1) * tw), min(ih, (gy + 1) * th)))
            t_px = max(1, tile.width * tile.height)
            t_hist = tile.histogram()
            ratio = (t_hist[1] / t_px) if len(t_hist) > 1 else 0.0
            if ratio > max_tile:
                max_tile = ratio
    return global_ink, max_tile


def crop_normalized_bbox(
    source_image_or_pdf: str | Path,
    bbox: list[int] | tuple[int, int, int, int],
    out_path: str | Path,
    *,
    page_number: int | None = None,
    dpi: int = 400,
    pad_norm: int = 8,
    webp_quality: int | None = None,
) -> Path:
    """Crop a [x0, y0, x1, y1] (0..1000) region from a rendered image or directly at high DPI from PDF."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    x0, y0, x1, y1 = [int(v) for v in bbox]
    x0 = max(0, x0 - pad_norm)
    y0 = max(0, y0 - pad_norm)
    x1 = min(1000, x1 + pad_norm)
    y1 = min(1000, y1 + pad_norm)
    if x1 <= x0 or y1 <= y0:
        raise ValueError(f"Invalid bbox for crop: {bbox}")

    src_path = Path(source_image_or_pdf)
    if src_path.suffix.lower() == ".pdf":
        if page_number is None:
            raise ValueError("page_number is required when cropping directly from PDF")
        import pymupdf as fitz

        with fitz.open(src_path) as doc:
            page = doc[page_number - 1]
            rect = page.rect
            clip = fitz.Rect(
                rect.x0 + rect.width * (x0 / 1000.0),
                rect.y0 + rect.height * (y0 / 1000.0),
                rect.x0 + rect.width * (x1 / 1000.0),
                rect.y0 + rect.height * (y1 / 1000.0),
            )
            zoom = dpi / 72.0
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, alpha=False)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    else:
        with Image.open(src_path) as raw:
            w, h = raw.size
            img = raw.convert("RGB").crop(
                (int(w * x0 / 1000.0), int(h * y0 / 1000.0), int(w * x1 / 1000.0), int(h * y1 / 1000.0))
            )

    if webp_quality is not None or out_path.suffix.lower() == ".webp":
        img.save(out_path, format="WEBP", quality=webp_quality or 82, method=4)
    else:
        img.save(out_path, format="PNG")
    return out_path


def preflight_page(doc: Any, page_number: int, *, dpi: int = 110) -> PagePreflight:
    """Fast in-memory preflight on an open `fitz.Document` (for `triage-pdf` without writing temp PNGs)."""
    import pymupdf as fitz

    page = doc[page_number - 1]
    witness_text = page.get_text("text") or ""
    zoom = dpi / 72.0
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
    png_bytes = pix.tobytes("png")
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    global_ink, max_tile_ink = measure_ink_density(img)
    likely_sideways = _detect_sideways_hint(img, witness_text)
    clean_witness_chars = len("".join(ch for ch in witness_text if not ch.isspace()))
    is_blank = (
        global_ink <= BLANK_GLOBAL_INK_MAX
        and max_tile_ink <= BLANK_LOCAL_TILE_MAX
        and clean_witness_chars < 12
    )
    return PagePreflight(
        page_number=page_number,
        width_pt=float(page.rect.width),
        height_pt=float(page.rect.height),
        witness_text=witness_text,
        witness_char_count=clean_witness_chars,
        global_ink_ratio=global_ink,
        max_tile_ink_ratio=max_tile_ink,
        is_blank_or_tissue=is_blank,
        likely_sideways=likely_sideways,
        source_page_sha256=sha256_bytes(png_bytes),
    )


def export_scans_webp(
    pdf_path: str | Path,
    out_dir: str | Path,
    *,
    dpi: int = 140,
    quality: int = 76,
    max_width: int = 1500,
) -> dict[int, Path]:
    """Render all pages of `pdf_path` directly to WebP scans for the static proofing UI."""
    import pymupdf as fitz

    out_root = Path(out_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    exported: dict[int, Path] = {}
    zoom = dpi / 72.0
    with fitz.open(pdf_path) as doc:
        for idx in range(doc.page_count):
            pnum = idx + 1
            out_webp = out_root / f"page_{pnum:04d}.webp"
            if not out_webp.is_file():
                pix = doc[idx].get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                if img.width > max_width:
                    ratio = max_width / float(img.width)
                    img = img.resize((max_width, int(img.height * ratio)), Image.Resampling.LANCZOS)
                img.save(out_webp, format="WEBP", quality=quality, method=4)
            exported[pnum] = out_webp
    return exported


def render_page_webp(source_png: str | Path, out_webp: str | Path, *, max_width: int = 1600, quality: int = 80) -> Path:
    """Create a fast-loading WebP page scan for the web reader drawer and static proofing UI."""
    out_webp = Path(out_webp)
    out_webp.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(source_png) as img:
        rgb = img.convert("RGB")
        if rgb.width > max_width:
            ratio = max_width / float(rgb.width)
            rgb = rgb.resize((max_width, int(rgb.height * ratio)), Image.Resampling.LANCZOS)
        rgb.save(out_webp, format="WEBP", quality=quality, method=4)
    return out_webp


def pdf_page_count(pdf_path: str | Path) -> int:
    import pymupdf as fitz

    with fitz.open(pdf_path) as doc:
        return int(doc.page_count)


def _detect_sideways_hint(image: Image.Image, witness_text: str) -> bool:
    """Heuristic hint when full-height vertical broadside rules appear without full-width upright table rules."""
    clean_chars = len("".join(ch for ch in witness_text if not ch.isspace()))
    if clean_chars > 180:
        return False
    gray = ImageOps.autocontrast(image.convert("L"), cutoff=1)
    # MinFilter preserves thin 1-2px printed rules through downsampling
    eroded = gray.filter(ImageFilter.MinFilter(3)).resize((240, 360), Image.Resampling.BILINEAR)
    px = eroded.load()
    w, h = eroded.size
    tall_vert_runs = 0
    wide_horiz_runs = 0
    for x in range(12, w - 12):
        dark = sum(1 for y in range(15, h - 15) if min(px[x - 1, y], px[x, y], px[x + 1, y]) < 155)
        if dark > int(h * 0.72):
            tall_vert_runs += 1
    for y in range(15, h - 15):
        dark = sum(1 for x in range(12, w - 12) if min(px[x, y - 1], px[x, y], px[x, y + 1]) < 155)
        if dark > int(w * 0.78):
            wide_horiz_runs += 1
    return tall_vert_runs >= 3 and wide_horiz_runs <= 2


def compute_pdf_sha256(pdf_path: str | Path) -> str:
    return sha256_file(pdf_path)

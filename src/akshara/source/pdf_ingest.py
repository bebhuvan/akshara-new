"""PyMuPDF page rendering, OCR witness extraction, blank/tissue-guard preflight, and bbox cropping."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageFilter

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
        infos = page.get_image_info(xrefs=True) or []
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
                    "xref": int(info.get("xref") or 0),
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
            "is_bitonal_1bit": False,
            "uses_jbig2": page_uses_jbig2(page),
            "large_illustration_count": large_illustrations,
        }

    # MRC derivative PDFs embed multiple overlapping full-page layers (e.g. 100-DPI color background + 1-bpc mask);
    # all-1-bpc (bitonal) pages lose faint strokes and accents; only JBIG2-compressed ones also risk symbol-dictionary
    # glyph substitution ('8' stored as '3'), so the compression filter is read from the PDF rather than assumed.
    high_bpc = [s for s in spanning if s["bpc"] > 1]
    best = max(high_bpc or spanning, key=lambda s: s["width_px"] * s["height_px"])
    has_1bit_mask = any(s["bpc"] == 1 for s in spanning)
    is_bitonal_1bit = all(s["bpc"] == 1 for s in spanning)
    uses_jbig2 = page_uses_jbig2(page)
    low_res_bg = any(s["bpc"] > 1 and s["optical_dpi"] < 190 for s in spanning)
    top_layer_sharp = spanning[-1]["bpc"] > 1 and spanning[-1]["optical_dpi"] >= 240
    is_mrc = len(spanning) >= 2 and (has_1bit_mask or low_res_bg) and not top_layer_sharp

    return {
        "has_full_page_scan": True,
        "native_long_px": max(best["width_px"], best["height_px"]),
        "optical_dpi": float(best["optical_dpi"]),
        "is_mrc_derivative": is_mrc,
        "is_bitonal_1bit": is_bitonal_1bit,
        "uses_jbig2": uses_jbig2,
        "large_illustration_count": large_illustrations,
    }


_XREF_REF_RE = re.compile(r"(\d+)\s+0\s+R")
_SMASK_GROUP_RE = re.compile(r"/G\s+(\d+)\s+0\s+R")
_PDF_TOKEN_RE = re.compile(
    rb"/(?:[^\s/<>()\[\]{}%]+)|(?<![^\s/<>()\[\]{}%])(?:-?(?:\d+\.\d*|\.\d+|\d+)|q|Q|cm|Do|BI)(?![^\s/<>()\[\]{}%])"
)


def _xobject_resources_have_jbig2(doc: Any, form_xref: int, seen: set[int]) -> bool:
    if form_xref <= 0:
        return False
    res_kind, res_val = doc.xref_get_key(form_xref, "Resources/XObject")
    raw_dict = ""
    if res_kind == "xref":
        try:
            ref_xref = int(str(res_val).split()[0])
            if hasattr(doc, "xref_object"):
                raw_dict = str(doc.xref_object(ref_xref) or "")
        except Exception:
            raw_dict = ""
    elif res_kind == "dict":
        raw_dict = str(res_val or "")
    for ref_s in _XREF_REF_RE.findall(raw_dict):
        if _xref_uses_jbig2(doc, int(ref_s), 0, seen):
            return True
    return False


def _xref_uses_jbig2(
    doc: Any,
    xref: int,
    smask_xref: int = 0,
    seen: set[int] | None = None,
) -> bool:
    if seen is None:
        seen = set()
    if smask_xref > 0 and smask_xref not in seen:
        seen.add(smask_xref)
        if "/JBIG2Decode" in str(doc.xref_get_key(smask_xref, "Filter")[1] or ""):
            return True
        if _xobject_resources_have_jbig2(doc, smask_xref, seen):
            return True
    if xref <= 0 or xref in seen:
        return False
    seen.add(xref)
    if "/JBIG2Decode" in str(doc.xref_get_key(xref, "Filter")[1] or ""):
        return True
    for key in ("SMask", "Mask"):
        kind, ref_val = doc.xref_get_key(xref, key)
        if kind == "xref":
            mask_xref = int(str(ref_val).split()[0])
            if _xref_uses_jbig2(doc, mask_xref, 0, seen):
                return True
        elif kind == "dict" and ref_val:
            m_g = _SMASK_GROUP_RE.search(str(ref_val))
            if m_g and _xref_uses_jbig2(doc, int(m_g.group(1)), 0, seen):
                return True
    subtype_kind, subtype_val = doc.xref_get_key(xref, "Subtype")
    if subtype_kind == "name" and "/Form" in str(subtype_val or ""):
        if _xobject_resources_have_jbig2(doc, xref, seen):
            return True
    return False


def _top_layer_uses_jbig2(page: Any, xref: int) -> bool:
    """True when `xref`, its `/SMask`/`/Mask`, or its Form XObject group uses JBIG2."""
    if xref <= 0:
        return False
    return _xref_uses_jbig2(page.parent, xref)


def _mul_ctm(
    m1: tuple[float, float, float, float, float, float],
    m2: tuple[float, float, float, float, float, float],
) -> tuple[float, float, float, float, float, float]:
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a2 * a1 + b2 * c1,
        a2 * b1 + b2 * d1,
        c2 * a1 + d2 * c1,
        c2 * b1 + d2 * d1,
        e2 * a1 + f2 * c1 + e1,
        e2 * b1 + f2 * d1 + f1,
    )


def _strip_pdf_strings_and_comments(data: bytes) -> bytes:
    """Replace PDF literal strings `(...)`, hex strings `<...>`, and `%...` comments with ASCII spaces."""
    out = bytearray()
    i = 0
    n = len(data)
    paren_depth = 0
    in_hex = False
    while i < n:
        b = data[i]
        if paren_depth > 0:
            if b == 0x5C:  # backslash escape
                i += 2
                continue
            if b == 0x28:
                paren_depth += 1
            elif b == 0x29:
                paren_depth -= 1
                if paren_depth == 0:
                    out.append(0x20)
            i += 1
            continue
        if in_hex:
            if b == 0x3E:
                in_hex = False
                out.append(0x20)
            i += 1
            continue
        if b == 0x25:  # % comment
            while i < n and data[i] not in (0x0A, 0x0D):
                i += 1
            out.append(0x20)
            continue
        if b == 0x28:  # ( literal string
            paren_depth = 1
            out.append(0x20)
            i += 1
            continue
        if b == 0x3C:  # < or <<
            if i + 1 < n and data[i + 1] == 0x3C:
                out.extend(b"  ")
                i += 2
            else:
                in_hex = True
                out.append(0x20)
                i += 1
            continue
        if b == 0x3E and i + 1 < n and data[i + 1] == 0x3E:
            out.extend(b"  ")
            i += 2
            continue
        out.append(b)
        i += 1
    return bytes(out)


def _stream_paint_order_has_exposed_jbig2(
    page: Any,
    imgs: list[tuple[Any, ...]],
    doc: Any,
    page_area_pt: float,
) -> bool | None:
    """Walk top-level content stream `/Do` operators in paint order; return None if Form XObjects require fallback."""
    try:
        contents = page.read_contents()
    except Exception:
        return None
    if not contents:
        return None
    clean = _strip_pdf_strings_and_comments(contents)

    img_meta_by_name: dict[str, tuple[bool, bool]] = {}
    for img in imgs:
        ixref = int(img[0] or 0)
        ismask = int(img[1] or 0)
        iw, ih = int(img[2] or 0), int(img[3] or 0)
        bpc = int(img[4] or 0)
        name = str(img[7] or "")
        if not name:
            continue
        is_jb = "JBIG2" in str(img[8] or "") or _xref_uses_jbig2(doc, ixref, ismask)
        has_mask = (
            ismask > 0
            or (ixref > 0 and doc.xref_get_key(ixref, "SMask")[0] != "null")
            or (ixref > 0 and doc.xref_get_key(ixref, "Mask")[0] != "null")
        )
        can_opaque_cover = (not is_jb) and (not has_mask) and bpc > 1 and max(iw, ih) >= 400
        if name in img_meta_by_name:
            return None
        img_meta_by_name[name] = (is_jb, can_opaque_cover)

    ctm: tuple[float, float, float, float, float, float] = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    stack: list[tuple[float, float, float, float, float, float]] = []
    operands: list[bytes] = []
    events: list[str] = []

    for tok in _PDF_TOKEN_RE.findall(clean):
        if tok == b"BI":
            return None
        if tok == b"q":
            stack.append(ctm)
            operands.clear()
        elif tok == b"Q":
            if stack:
                ctm = stack.pop()
            operands.clear()
        elif tok == b"cm":
            if len(operands) >= 6:
                try:
                    vals = [float(v) for v in operands[-6:]]
                    ctm = _mul_ctm(ctm, (vals[0], vals[1], vals[2], vals[3], vals[4], vals[5]))
                except ValueError:
                    return None
            operands.clear()
        elif tok == b"Do":
            if operands and operands[-1].startswith(b"/"):
                xname = operands[-1][1:].decode("latin-1", errors="replace")
                meta = img_meta_by_name.get(xname)
                if meta is None:
                    return None
                is_jb, can_opaque = meta
                area_pt = abs(ctm[0] * ctm[3] - ctm[1] * ctm[2])
                if is_jb:
                    events.append("jbig2")
                elif can_opaque and area_pt >= 0.85 * page_area_pt:
                    events.append("opaque_cover")
            operands.clear()
        else:
            operands.append(tok)
            if len(operands) > 16:
                operands = operands[-8:]

    jb_indices = [i for i, ev in enumerate(events) if ev == "jbig2"]
    if not jb_indices:
        return None
    last_jb = jb_indices[-1]
    return not any(ev == "opaque_cover" for ev in events[last_jb + 1 :])


def page_uses_jbig2(page: Any) -> bool:
    """Fast paint-order JBIG2 detection (~0.02 ms quick-exit on clean pages; supports `<45%` strips & Form `/G` masks)."""
    doc = getattr(page, "parent", None)
    if doc is None or not hasattr(page, "get_images"):
        return False
    try:
        xobjs = page.get_xobjects() or []
    except Exception:
        xobjs = []
    try:
        imgs = (page.get_images(full=True) if xobjs else page.get_images(full=False)) or []
    except Exception:
        imgs = []

    has_any_jbig2 = any(
        "JBIG2" in str(img[8] or "") or _xref_uses_jbig2(doc, int(img[0] or 0), int(img[1] or 0)) for img in imgs
    )
    if not has_any_jbig2 and xobjs:
        has_any_jbig2 = any(_xref_uses_jbig2(doc, int(xo[0] or 0)) for xo in xobjs)
    if not has_any_jbig2:
        return False

    rect = page.rect
    page_area_pt = max(1.0, float(rect.width) * float(rect.height))
    if not xobjs and all(len(img) < 10 or int(img[9] or 0) == 0 for img in imgs):
        fast = _stream_paint_order_has_exposed_jbig2(page, imgs, doc, page_area_pt)
        if fast is not None:
            return fast

    try:
        infos = page.get_image_info(xrefs=True) or []
    except Exception:
        return True
    last_jb_idx = -1
    last_opaque_cover_idx = -1
    for idx, info in enumerate(infos):
        ixref = int(info.get("xref") or 0)
        bbox = info.get("bbox") or (0, 0, 0, 0)
        bw = max(0.0, float(bbox[2]) - float(bbox[0]))
        bh = max(0.0, float(bbox[3]) - float(bbox[1]))
        cov = (bw * bh) / page_area_pt
        if ixref > 0 and _xref_uses_jbig2(doc, ixref):
            last_jb_idx = idx
        else:
            bpc = int(info.get("bpc") or 8)
            iw, ih = int(info.get("width") or 0), int(info.get("height") or 0)
            has_mask = ixref > 0 and (
                doc.xref_get_key(ixref, "SMask")[0] != "null" or doc.xref_get_key(ixref, "Mask")[0] != "null"
            )
            if not has_mask and bpc > 1 and max(iw, ih) >= 400 and cov >= 0.85:
                last_opaque_cover_idx = idx
    if last_jb_idx >= 0:
        return last_opaque_cover_idx <= last_jb_idx
    if last_opaque_cover_idx < 0:
        return True
    return last_opaque_cover_idx < (len(infos) - 1)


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
    doc: Any | None = None,
    reuse_existing: bool = False,
) -> PagePreflight:
    """Render 1-based `page_number` to PNG, extract OCR witness, and compute deterministic ink preflight."""
    import pymupdf as fitz

    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    owns_doc = doc is None
    active_doc = fitz.open(pdf_path) if owns_doc else doc
    try:
        if page_number < 1 or page_number > active_doc.page_count:
            raise IndexError(f"Page {page_number} out of range 1..{active_doc.page_count}")
        page = active_doc[page_number - 1]
        witness_text = page.get_text("text") or ""
        width_pt, height_pt = float(page.rect.width), float(page.rect.height)
        if reuse_existing and out_png.is_file() and out_png.stat().st_size > 0:
            png_bytes = out_png.read_bytes()
            render_dims = (0, 0)
            native_dpi = None
        else:
            zoom, native_dpi = compute_optimal_render_zoom(page, dpi=dpi)
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            render_dims = (int(pix.width), int(pix.height))
            png_bytes = pix.tobytes("png")
            out_png.write_bytes(png_bytes)
    finally:
        if owns_doc:
            active_doc.close()

    if out_witness_txt is not None:
        wpath = Path(out_witness_txt)
        wpath.parent.mkdir(parents=True, exist_ok=True)
        wpath.write_text(witness_text, encoding="utf-8")

    with Image.open(out_png) as img:
        if render_dims == (0, 0):
            render_dims = (int(img.width), int(img.height))
        global_ink, max_tile_ink = measure_ink_density(img)
        likely_sideways = _detect_sideways_hint(img, witness_text, global_ink=global_ink)

    clean_witness_chars = len("".join(ch for ch in witness_text if not ch.isspace()))
    # Tissue guards & flyleaf blanks have minuscule global ink and no dense local text block
    is_blank = global_ink <= BLANK_GLOBAL_INK_MAX and max_tile_ink <= BLANK_LOCAL_TILE_MAX and clean_witness_chars < 12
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


def _paper_dark_cutoff(gray_inner: Image.Image) -> int:
    """Compute dark-ink threshold anchored to the 90th-percentile paper background so blank cream
    camera scans never suffer false ink inflation from `autocontrast` stretching lighting gradients.
    """
    hist = gray_inner.histogram()
    total = sum(hist) or 1
    target = int(total * 0.90)
    acc = 0
    p90 = 255
    for val, count in enumerate(hist):
        acc += count
        if acc >= target:
            p90 = val
            break
    return max(40, min(INK_DARK_THRESHOLD, p90 - 42))


def measure_ink_density(image: Image.Image, grid: int = 8) -> tuple[float, float]:
    """Return (global_ink_ratio, max_grid_tile_ink_ratio) after 5% border trim to ignore scan frame bars."""
    gray = image.convert("L")
    w, h = gray.size
    trim_x, trim_y = int(w * 0.05), int(h * 0.05)
    inner = gray.crop((trim_x, trim_y, max(trim_x + 1, w - trim_x), max(trim_y + 1, h - trim_y)))
    iw, ih = inner.size
    total_px = max(1, iw * ih)
    dark_cutoff = _paper_dark_cutoff(inner)
    binary = inner.point(lambda v: 1 if v < dark_cutoff else 0)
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


def _is_nearly_grayscale(img: Image.Image) -> bool:
    """Return True if a crop is monochrome/sepia-free grayscale (so 8-bit 'L' WebP saves ~70% size cleanly)."""
    if img.mode == "L":
        return True
    thumb = img.convert("RGB").resize((min(120, img.width), min(120, img.height)), Image.Resampling.BILINEAR)
    raw = thumb.tobytes()
    total = len(raw) // 3
    if total == 0:
        return False
    colorful = 0
    for idx in range(0, len(raw), 3):
        r, g, b = raw[idx], raw[idx + 1], raw[idx + 2]
        if max(r, g, b) - min(r, g, b) > 10:
            colorful += 1
            if colorful > max(2, int(total * 0.01)):
                return False
    return True


_ORIENT_CCW_DEG: dict[str, int] = {
    "upright": 0,
    "rotated_ccw_90": 90,
    "upside_down": 180,
    "rotated_cw_90": 270,
}
_DEG_TO_ORIENT: dict[int, str] = {
    0: "upright",
    90: "rotated_ccw_90",
    180: "upside_down",
    270: "rotated_cw_90",
}


def compose_orientations(first: str | None, second: str | None) -> str:
    """Compose two rotation labels applied sequentially (`upright`, `rotated_cw_90`, `rotated_ccw_90`, `upside_down`)."""
    d1 = _ORIENT_CCW_DEG.get(str(first or "upright"), 0)
    d2 = _ORIENT_CCW_DEG.get(str(second or "upright"), 0)
    return _DEG_TO_ORIENT[(d1 + d2) % 360]


_IR_BLOCKS_BY_PAGE_CACHE: dict[tuple[str, int], dict[int, list[dict[str, Any]]]] = {}


def _cached_ir_blocks_for_page(run_dir: Path, pnum: int) -> list[dict[str, Any]]:
    ir_p = run_dir / "ir" / "blocks.json"
    if not ir_p.is_file():
        return []
    try:
        key = (str(ir_p.resolve()), ir_p.stat().st_mtime_ns)
        by_p = _IR_BLOCKS_BY_PAGE_CACHE.get(key)
        if by_p is None:
            if len(_IR_BLOCKS_BY_PAGE_CACHE) >= 8:
                _IR_BLOCKS_BY_PAGE_CACHE.clear()
            env = json.loads(ir_p.read_text(encoding="utf-8"))
            by_p = {}
            for b in env.get("blocks") or []:
                by_p.setdefault(int(b.get("page_number") or 0), []).append(b)
            _IR_BLOCKS_BY_PAGE_CACHE[key] = by_p
        return by_p.get(pnum, [])
    except Exception:
        return []


_TRANSPOSE_BY_ORIENT: dict[str, Image.Transpose] = {
    "rotated_cw_90": Image.Transpose.ROTATE_90,
    "rotated_ccw_90": Image.Transpose.ROTATE_270,
    "upside_down": Image.Transpose.ROTATE_180,
}


def resolve_page_prerotation(
    p_rec: dict[str, Any] | None,
    *,
    run_dir: Path | None = None,
    source_pdf_path: Path | None = None,
    page_blocks: list[dict[str, Any]] | None = None,
) -> str | None:
    """Return the pre-extraction rotation applied to a sideways `.oriented.png` render, even post-`gc`."""
    from akshara.source.sideways_table import infer_page_crop_plan

    if not isinstance(p_rec, dict):
        return None
    recorded = p_rec.get("pre_rotation_applied")
    if recorded in {"rotated_cw_90", "rotated_ccw_90", "upside_down"}:
        return str(recorded)
    if run_dir is None or source_pdf_path is None:
        return None
    src_pdf = Path(source_pdf_path)
    if not src_pdf.is_file():
        return None
    pnum = int(p_rec.get("page_number") or 0)
    if pnum <= 0:
        return None
    summary_p = Path(run_dir) / "run_summary.json"
    if not summary_p.is_file():
        return None
    try:
        summary = json.loads(summary_p.read_text(encoding="utf-8"))
        rot_pages = {int(p) for p in (summary.get("rotated_sideways_pages") or [])}
    except Exception:
        return None
    if pnum not in rot_pages:
        return None

    blks = page_blocks if page_blocks is not None else _cached_ir_blocks_for_page(Path(run_dir), pnum)

    pre_180 = False
    raw_p = Path(run_dir) / "evidence" / "raw_pages" / f"page_{pnum:04d}.json"
    if raw_p.is_file():
        try:
            raw_obj = json.loads(raw_p.read_text(encoding="utf-8"))
            pre_180 = bool(isinstance(raw_obj.get("wire"), dict) and raw_obj["wire"].get("prerotated_180_applied"))
        except Exception:
            pre_180 = False

    import pymupdf as fitz

    with fitz.open(src_pdf) as doc:
        if pnum > doc.page_count:
            return None
        coord_frame, _, mirror_x = infer_page_crop_plan(
            doc[pnum - 1], p_rec, blks, in_rotated_pages=True, prerotated_180=pre_180
        )
    if mirror_x and coord_frame == "upright":
        return "upright_fx"
    return coord_frame if coord_frame in {"rotated_cw_90", "rotated_ccw_90", "upside_down"} else None


_UNSET = object()


def crop_normalized_bbox(
    source_image_or_pdf: str | Path,
    bbox: list[int] | tuple[int, int, int, int],
    out_path: str | Path,
    *,
    page_number: int | None = None,
    dpi: int = 400,
    pad_norm: int = 8,
    webp_quality: int | None = None,
    max_dim: int | None = None,
    auto_grayscale: bool = False,
    transpose_orientation: str | None = None,
    prerotated_orientation: str | None = None,
    crop_coord_frame: str | None | object = _UNSET,
    is_absolute_override: bool = False,
    allow_landscape_bbox_heuristic: bool = True,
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

    explicit_frame = crop_coord_frame is not _UNSET or is_absolute_override
    eff_frame = None if crop_coord_frame is _UNSET else crop_coord_frame
    src_path = Path(source_image_or_pdf)
    if src_path.suffix.lower() == ".pdf":
        if page_number is None:
            raise ValueError("page_number is required when cropping directly from PDF")
        import pymupdf as fitz

        with fitz.open(src_path) as doc:
            page = doc[page_number - 1]
            rect = page.rect
            frame_orient = eff_frame if explicit_frame else prerotated_orientation
            if frame_orient == "upright_fx":
                x0, x1 = max(0, 1000 - x1), min(1000, 1000 - x0)
                frame_orient = None
                if not is_absolute_override:
                    transpose_orientation = None
            has_prerot = frame_orient in {"rotated_cw_90", "rotated_ccw_90", "upside_down"}
            landscape_bbox_on_portrait = (
                allow_landscape_bbox_heuristic
                and not has_prerot
                and not explicit_frame
                and transpose_orientation in {"rotated_cw_90", "rotated_ccw_90"}
                and rect.width < rect.height
                and (x1 - x0) > (y1 - y0) * 2.0
            )
            if has_prerot or landscape_bbox_on_portrait:
                eff_pre = frame_orient if has_prerot else transpose_orientation
                zoom = dpi / 72.0
                max_pts = max(1.0, rect.width, rect.height)
                if max_dim is not None and max_dim > 0 and max_pts * zoom > max_dim:
                    zoom = max_dim / max_pts
                elif max_pts * zoom > 6500:
                    zoom = 6500.0 / max_pts
                pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                full_img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                upright_img = full_img.transpose(_TRANSPOSE_BY_ORIENT[str(eff_pre)])
                uw, uh = upright_img.size
                img = upright_img.crop(
                    (int(uw * x0 / 1000.0), int(uh * y0 / 1000.0), int(uw * x1 / 1000.0), int(uh * y1 / 1000.0))
                )
                if is_absolute_override:
                    d_pre = _ORIENT_CCW_DEG.get(str(frame_orient or "upright"), 0)
                    d_tgt = _ORIENT_CCW_DEG.get(str(transpose_orientation or "upright"), 0)
                    rem = _DEG_TO_ORIENT[(d_tgt - d_pre) % 360]
                    transpose_orientation = None if rem == "upright" else rem
                elif (
                    has_prerot
                    and transpose_orientation in {"rotated_cw_90", "rotated_ccw_90", "upside_down"}
                    and transpose_orientation != frame_orient
                ):
                    pass
                elif has_prerot and (y1 - y0) > (x1 - x0) * 1.4:
                    transpose_orientation = compose_orientations(str(frame_orient), "upside_down")
                else:
                    transpose_orientation = None
            else:
                clip = fitz.Rect(
                    rect.x0 + rect.width * (x0 / 1000.0),
                    rect.y0 + rect.height * (y0 / 1000.0),
                    rect.x0 + rect.width * (x1 / 1000.0),
                    rect.y0 + rect.height * (y1 / 1000.0),
                )
                zoom = dpi / 72.0
                if max_dim is not None and max_dim > 0:
                    max_pts = max(1.0, clip.width, clip.height)
                    if max_pts * zoom > max_dim:
                        zoom = max_dim / max_pts
                pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, alpha=False)
                img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    else:
        with Image.open(src_path) as raw:
            if (
                allow_landscape_bbox_heuristic
                and transpose_orientation in {"rotated_cw_90", "rotated_ccw_90"}
                and raw.width < raw.height
                and (x1 - x0) > (y1 - y0) * 2.0
            ):
                transpose_op = (
                    Image.Transpose.ROTATE_90
                    if transpose_orientation == "rotated_cw_90"
                    else Image.Transpose.ROTATE_270
                )
                raw = raw.transpose(transpose_op)
                transpose_orientation = None
            w, h = raw.size
            img = raw.convert("RGB").crop(
                (int(w * x0 / 1000.0), int(h * y0 / 1000.0), int(w * x1 / 1000.0), int(h * y1 / 1000.0))
            )
            if max_dim is not None and max_dim > 0 and max(img.size) > max_dim:
                scale = max_dim / float(max(img.size))
                img = img.resize(
                    (max(1, int(round(img.width * scale))), max(1, int(round(img.height * scale)))),
                    Image.Resampling.LANCZOS,
                )

    if transpose_orientation in {"rotated_cw_90", "rotated_ccw_90", "upside_down"}:
        transpose_op = {
            "rotated_cw_90": Image.Transpose.ROTATE_90,
            "rotated_ccw_90": Image.Transpose.ROTATE_270,
            "upside_down": Image.Transpose.ROTATE_180,
        }[transpose_orientation]
        img = img.transpose(transpose_op)

    if auto_grayscale and _is_nearly_grayscale(img):
        img = img.convert("L")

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
    likely_sideways = _detect_sideways_hint(img, witness_text, global_ink=global_ink)
    clean_witness_chars = len("".join(ch for ch in witness_text if not ch.isspace()))
    is_blank = global_ink <= BLANK_GLOBAL_INK_MAX and max_tile_ink <= BLANK_LOCAL_TILE_MAX and clean_witness_chars < 12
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


def _detect_sideways_hint(image: Image.Image, witness_text: str, *, global_ink: float | None = None) -> bool:
    """Heuristic hint when multiple interior vertical broadside rules appear on a portrait leaf
    without upright full-width horizontal table rules.
    """
    if image.width >= image.height:
        return False
    clean_chars = len("".join(ch for ch in witness_text if not ch.isspace()))
    wit_lines = [ln.strip() for ln in witness_text.splitlines() if ln.strip()]
    alpha4_words = sum(1 for w in witness_text.split() if sum(1 for ch in w if ch.isalpha()) >= 4)
    vertical_soup = len(wit_lines) >= 15 and (clean_chars / max(1, len(wit_lines))) < 12.0 and alpha4_words <= 45
    if clean_chars > 180 and not vertical_soup:
        return False
    if global_ink is None:
        global_ink, _ = measure_ink_density(image)
    if global_ink < 0.015:
        return False
    gray = image.convert("L")
    trim_x, trim_y = int(gray.width * 0.05), int(gray.height * 0.05)
    inner = gray.crop((trim_x, trim_y, max(trim_x + 1, gray.width - trim_x), max(trim_y + 1, gray.height - trim_y)))
    dark_cutoff = _paper_dark_cutoff(inner)
    # MinFilter preserves thin 1-2px printed rules through downsampling
    eroded = gray.filter(ImageFilter.MinFilter(3)).resize((240, 360), Image.Resampling.BILINEAR)
    px = eroded.load()
    w, h = eroded.size
    interior_vert_clusters = 0
    prev_vert = False
    for x in range(int(w * 0.18), int(w * 0.82)):
        dark = sum(1 for y in range(20, h - 20) if min(px[x - 1, y], px[x, y], px[x + 1, y]) < dark_cutoff)
        is_rule = dark > int(h * 0.68)
        if is_rule and not prev_vert:
            interior_vert_clusters += 1
        prev_vert = is_rule

    wide_horiz_runs = 0
    for y in range(20, h - 20):
        dark = sum(1 for x in range(15, w - 15) if min(px[x, y - 1], px[x, y], px[x, y + 1]) < dark_cutoff)
        if dark > int(w * 0.75):
            wide_horiz_runs += 1
    return interior_vert_clusters >= 3 and wide_horiz_runs <= 2


def compute_pdf_sha256(pdf_path: str | Path) -> str:
    return sha256_file(pdf_path)

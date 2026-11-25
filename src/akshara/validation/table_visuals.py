"""Visual column-boundary projection and 450-DPI Set-of-Mark strip rendering for statistical tables."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def detect_table_column_bounds_norm(image: Any, table_bbox: list[int], col_count: int) -> list[int]:
    """Detect column X-boundaries (`0..1000` norm coords) inside `table_bbox` via vertical-rule ink projection.

    Returns `col_count + 1` monotonic boundaries `[x0, x1, ..., x_col_count]`. Uses local-contrast
    vertical ruling lines (plus interior whitespace valleys to split compound sub-columns) when >= 3
    rules are found; otherwise falls back to proportional grid bounds.
    """
    from PIL import ImageFilter, ImageOps

    tx0, ty0, tx1, ty1 = [max(0, min(1000, int(v))) for v in table_bbox]
    k = max(2, int(col_count))
    span_x = max(1, tx1 - tx0)

    def _proportional_bounds() -> list[int]:
        stub_frac = 0.18 if k >= 10 else 0.25
        stub_w = max(40, min(span_x // 2, int(round(span_x * stub_frac))))
        rem = max(k - 1, span_x - stub_w)
        step = rem / float(k - 1)
        out = [tx0, min(tx1 - (k - 1), tx0 + stub_w)]
        for idx in range(1, k - 1):
            out.append(min(tx1 - (k - 1 - idx), max(out[-1] + 1, int(round(out[1] + idx * step)))))
        out.append(tx1)
        return out

    w_full, h_full = image.size
    px0 = max(0, min(w_full - 1, int(w_full * tx0 / 1000.0)))
    py0 = max(0, min(h_full - 1, int(h_full * ty0 / 1000.0)))
    px1 = max(px0 + 4, min(w_full, int(w_full * tx1 / 1000.0)))
    py1 = max(py0 + 8, min(h_full, int(h_full * ty1 / 1000.0)))
    raw_crop = image.crop((px0, py0, px1, py1)).convert("L")
    cw = min(raw_crop.width, max(600, k * 28))
    ch = min(raw_crop.height, 260)
    crop = ImageOps.autocontrast(raw_crop.resize((cw, ch)), cutoff=1)
    bg = crop.filter(ImageFilter.MaxFilter(9))
    cpx, bpx = crop.load(), bg.load()
    min_rule_ink = max(6, int(ch * 0.42))

    rule_scores: list[tuple[int, int]] = []
    col_dark_counts: list[int] = [0] * cw
    for x in range(cw):
        xl, xr = max(0, x - 1), min(cw - 1, x + 1)
        dark = sum(
            1 for y in range(ch) if max(bpx[xl, y] - cpx[xl, y], bpx[x, y] - cpx[x, y], bpx[xr, y] - cpx[xr, y]) > 26
        )
        col_dark_counts[x] = dark
        if dark >= min_rule_ink:
            rule_scores.append((x, dark))

    clusters: list[list[tuple[int, int]]] = []
    max_gap = max(2, cw // 180)
    for x, sc in rule_scores:
        if clusters and x - clusters[-1][-1][0] <= max_gap:
            clusters[-1].append((x, sc))
        else:
            clusters.append([(x, sc)])

    min_margin = max(6, int(span_x / (k * 3.0)))
    cand: list[tuple[int, int]] = []
    for cl in clusters:
        cx = tx0 + int(round((sum(x for x, _ in cl) / len(cl)) * span_x / max(1, cw)))
        st = max(sc for _, sc in cl)
        if (tx0 + min_margin) <= cx <= (tx1 - min_margin):
            cand.append((cx, st))

    merged: list[tuple[int, int]] = []
    min_col_sep = max(6, int(span_x / (k * 2.5)))
    for cx, st in cand:
        if merged and cx - merged[-1][0] < min_col_sep:
            if st > merged[-1][1]:
                merged[-1] = (cx, st)
        else:
            merged.append((cx, st))

    if len(merged) == k - 1:
        return [tx0, *[c for c, _ in merged], tx1]

    if len(merged) > k - 1 and len(merged) <= k + 10:
        top = sorted(sorted(merged, key=lambda t: t[1], reverse=True)[: k - 1], key=lambda t: t[0])
        return [tx0, *[c for c, _ in top], tx1]

    # When major columns are ruled (e.g. compound Pag/Fan/An or Candies/Mds/Srs groups on pp. 11/13/17)
    # and minor sub-columns lack vertical rules, subdivide widest data intervals at interior whitespace valleys.
    if len(merged) >= 3 and len(merged) < k - 1 and (tx1 - tx0) >= k * 2:
        bounds = [tx0, *[c for c, _ in merged], tx1]
        while len(bounds) < k + 1:
            # Prefer non-stub intervals (idx >= 1) while any can be split cleanly into width >= 2
            cands = [
                (bounds[i + 1] - bounds[i], i) for i in range(1, len(bounds) - 1) if bounds[i + 1] - bounds[i] >= 2
            ]
            if not cands:
                cands = [
                    (bounds[i + 1] - bounds[i], i) for i in range(len(bounds) - 1) if bounds[i + 1] - bounds[i] >= 2
                ]
            if not cands:
                break
            _, idx_w = max(cands)
            a, b = bounds[idx_w], bounds[idx_w + 1]
            # Look for weakest vertical ink valley in middle 25%..75% of this interval
            px_lo = max(0, min(cw - 1, int((a - tx0 + (b - a) * 0.25) * cw / span_x)))
            px_hi = max(px_lo + 1, min(cw, int((a - tx0 + (b - a) * 0.75) * cw / span_x)))
            best_px = min(range(px_lo, px_hi), key=lambda xx: col_dark_counts[xx])
            split_x = max(a + 1, min(b - 1, tx0 + int(round(best_px * span_x / max(1, cw)))))
            bounds.insert(idx_w + 1, split_x)
        if len(bounds) == k + 1:
            return bounds

    return _proportional_bounds()


def _render_upright_page_image(src_path: Path, page_number: int, dpi: int, transpose_orientation: str) -> Any:
    import pymupdf as fitz
    from PIL import Image

    if src_path.suffix.lower() == ".pdf":
        with fitz.open(src_path) as doc:
            page = doc[page_number - 1]
            zoom = dpi / 72.0
            max_pts = max(float(page.rect.width), float(page.rect.height), 1.0)
            if max_pts * zoom > 6500:
                zoom = 6500.0 / max_pts
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    else:
        with Image.open(src_path) as raw:
            img = raw.convert("RGB")
    if transpose_orientation in {"rotated_cw_90", "rotated_ccw_90", "upside_down"}:
        op = {
            "rotated_cw_90": Image.Transpose.ROTATE_90,
            "rotated_ccw_90": Image.Transpose.ROTATE_270,
            "upside_down": Image.Transpose.ROTATE_180,
        }[transpose_orientation]
        img = img.transpose(op)
    return img


def draw_column_anchor_badges(
    page_png: str | Path,
    table_bbox: list[int],
    col_bounds_norm: list[int],
    out_png: str | Path,
) -> Path:
    """Overlay `C01..Cnn` Set-of-Mark column badges across `table_bbox` onto `out_png` for wide ruled tables."""
    from PIL import Image, ImageDraw

    out_path = Path(out_png)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(page_png) as raw:
        canvas = raw.convert("RGB")
    w, h = canvas.size
    draw = ImageDraw.Draw(canvas)
    y_norm = max(0, min(980, int(table_bbox[1]) - 18))
    by0 = int(h * y_norm / 1000.0)
    by1 = min(h, by0 + 24)
    for idx in range(len(col_bounds_norm) - 1):
        cx = int(w * ((col_bounds_norm[idx] + col_bounds_norm[idx + 1]) / 2.0) / 1000.0)
        bx0 = max(0, cx - 18)
        bx1 = min(w, cx + 18)
        draw.rectangle((bx0, by0, bx1, by1), fill=(26, 24, 22))
        draw.text((bx0 + 5, by0 + 6), f"C{idx + 1:02d}", fill=(255, 255, 255))
    canvas.save(out_path, format="PNG")
    return out_path


def render_stitched_column_strip_crop(
    pdf_or_png_path: str | Path,
    *,
    page_number: int,
    table_bbox: list[int],
    col_bounds_norm: list[int] | None = None,
    col_count: int = 2,
    target_col: int,
    header_and_data_y_norm: tuple[int, int],
    out_png: str | Path,
    dpi: int = 450,
    transpose_orientation: str = "upright",
    stub_cols: int = 1,
    mask_y_spans_norm: list[tuple[int, int]] | None = None,
) -> dict[str, Any]:
    """Render a 450-DPI `[Row Stub | Col k-1..k+1]` vertical strip with `C01..Cnn` Set-of-Mark badges,
    excluding the `Total` row (`y <= header_and_data_y_norm[1]`) and masking any intermediate totals per Law `D22`.
    """
    from PIL import Image, ImageDraw

    src = Path(pdf_or_png_path)
    out_path = Path(out_png)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img = _render_upright_page_image(src, page_number, dpi, transpose_orientation)
    w, h = img.size

    k = (len(col_bounds_norm) - 1) if col_bounds_norm and len(col_bounds_norm) >= 3 else max(2, col_count)
    bounds = (
        col_bounds_norm
        if (col_bounds_norm and len(col_bounds_norm) == k + 1)
        else detect_table_column_bounds_norm(img, table_bbox, k)
    )

    stub_c = max(1, min(2, int(stub_cols))) if k >= 3 else 1
    if stub_c == 1 and k >= 4 and (bounds[1] - bounds[0]) < 65:
        stub_c = 2

    y_top_n = max(0, int(header_and_data_y_norm[0]))
    y_bot_n = max(y_top_n + 4, min(1000, int(header_and_data_y_norm[1])))
    py0 = max(0, min(h - 4, int(h * y_top_n / 1000.0)))
    py1 = max(py0 + 4, min(h, int(h * y_bot_n / 1000.0)))

    if mask_y_spans_norm:
        img = img.copy()
        m_draw = ImageDraw.Draw(img)
        mx0 = max(0, int(w * (table_bbox[0] - 8) / 1000.0))
        mx1 = min(w, int(w * (table_bbox[2] + 8) / 1000.0))
        for my0_n, my1_n in mask_y_spans_norm:
            mpy0 = max(py0, int(h * int(my0_n) / 1000.0))
            mpy1 = min(py1, int(h * int(my1_n) / 1000.0))
            if mpy1 > mpy0 and mx1 > mx0:
                m_draw.rectangle((mx0, mpy0, mx1, mpy1), fill=(242, 236, 226))

    c_lo = stub_c if target_col <= stub_c else max(stub_c, target_col - 1)
    if c_lo >= k:
        c_lo = max(1, k - 1)
    c_hi = min(k - 1, max(c_lo, target_col + 1))

    sx0 = max(0, int(w * max(0, bounds[0] - 4) / 1000.0))
    sx1 = min(w, max(sx0 + 8, int(w * min(1000, bounds[stub_c] + 4) / 1000.0)))
    wx0 = max(0, int(w * max(0, bounds[c_lo] - 4) / 1000.0))
    wx1 = min(w, max(wx0 + 8, int(w * min(1000, bounds[c_hi + 1] + 4) / 1000.0)))

    stub_crop = img.crop((sx0, py0, sx1, py1))
    win_crop = img.crop((wx0, py0, wx1, py1))

    banner_h = 34
    sep_w = 6
    total_w = stub_crop.width + sep_w + win_crop.width
    total_h = banner_h + max(stub_crop.height, win_crop.height)
    canvas = Image.new("RGB", (total_w, total_h), (255, 255, 255))
    canvas.paste(stub_crop, (0, banner_h))
    canvas.paste(win_crop, (stub_crop.width + sep_w, banner_h))

    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, total_w, banner_h), fill=(242, 236, 226))
    draw.rectangle((stub_crop.width, 0, stub_crop.width + sep_w, total_h), fill=(110, 36, 43))

    def _draw_badge(cx: int, label: str, active: bool = False) -> None:
        fill = (110, 36, 43) if active else (26, 24, 22)
        bx0 = max(2, min(total_w - 38, cx - 18))
        draw.rectangle((bx0, 5, bx0 + 36, banner_h - 5), fill=fill)
        draw.text((bx0 + 6, 11), label, fill=(255, 255, 255))

    for sc_i in range(stub_c):
        cx_orig = int(w * ((bounds[sc_i] + bounds[sc_i + 1]) / 2.0) / 1000.0)
        cx_stub = max(18, min(stub_crop.width - 18, cx_orig - sx0))
        _draw_badge(cx_stub, f"C{sc_i + 1:02d}", active=(target_col == sc_i))
    for col_i in range(c_lo, c_hi + 1):
        cx_orig = int(w * ((bounds[col_i] + bounds[col_i + 1]) / 2.0) / 1000.0)
        cx_stitched = stub_crop.width + sep_w + max(0, min(win_crop.width - 1, cx_orig - wx0))
        _draw_badge(cx_stitched, f"C{col_i + 1:02d}", active=(col_i == target_col))

    canvas.save(out_path, format="PNG")
    return {
        "strip_png": str(out_path),
        "stub_col": stub_c,
        "stub_cols": [c + 1 for c in range(stub_c)],
        "window_cols": [c + 1 for c in range(c_lo, c_hi + 1)],
        "col_bounds_norm": bounds,
        "total_row_excluded": True,
        "masked_y_spans_norm": list(mask_y_spans_norm or []),
    }

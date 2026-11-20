"""Broadside / sideways rotated table orientation helper with twin-table guard and visual preview."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageFilter, ImageOps


def detect_sideways_orientation(page_png: str | Path | Image.Image, witness_text: str = "") -> str:
    """Determine whether a sideways broadside leaf needs `rotated_cw_90` or `rotated_ccw_90`.

    Compares upright candidate orientations by scoring top-band caption/header ink concentration
    plus wider foot margin (typical of printed broadside tables once rotated upright).
    """
    _ = witness_text
    if isinstance(page_png, Image.Image):
        cand_cw = page_png.rotate(90, expand=True)
        cand_ccw = page_png.rotate(-90, expand=True)
        score_cw = _upright_broadside_score(cand_cw)
        score_ccw = _upright_broadside_score(cand_ccw)
    else:
        src = Path(page_png)
        with Image.open(src) as img:
            cand_cw = img.rotate(90, expand=True)
            cand_ccw = img.rotate(-90, expand=True)
            score_cw = _upright_broadside_score(cand_cw)
            score_ccw = _upright_broadside_score(cand_ccw)
    return "rotated_ccw_90" if score_ccw >= score_cw * 0.96 else "rotated_cw_90"


def _upright_broadside_score(candidate: Image.Image) -> float:
    """Higher when header rules/caption ink sit in top half and row-label stub ink sits on the left."""
    w0, h0 = candidate.size
    mx, my = int(w0 * 0.12), int(h0 * 0.12)
    cropped = candidate.crop((mx, my, max(mx + 1, w0 - mx), max(my + 1, h0 - my)))
    gray = cropped.convert("L").resize((300, 220), Image.Resampling.BOX)
    bg = gray.filter(ImageFilter.MaxFilter(9))
    px, bpx = gray.load(), bg.load()
    w, h = gray.size

    def _is_ink(x: int, y: int) -> bool:
        return px[x, y] < 110 or (bpx[x, y] - px[x, y]) > 35

    top_band = sum(1 for x in range(w) for y in range(int(h * 0.45)) if _is_ink(x, y))
    bot_band = sum(1 for x in range(w) for y in range(int(h * 0.55), h) if _is_ink(x, y))
    left_stub = sum(1 for x in range(int(w * 0.28)) for y in range(h) if _is_ink(x, y))
    right_edge = sum(1 for x in range(int(w * 0.72), w) for y in range(h) if _is_ink(x, y))
    h_top = sum(1 for y in range(int(h * 0.50)) if sum(1 for x in range(w) if _is_ink(x, y)) > int(w * 0.45))
    h_bot = sum(1 for y in range(int(h * 0.50), h) if sum(1 for x in range(w) if _is_ink(x, y)) > int(w * 0.45))
    header_ratio = float(top_band + 60 + h_top * 1200) / float(bot_band + 60 + h_bot * 1200)
    stub_ratio = float(left_stub + 80) / float(right_edge + 80)
    return header_ratio * (stub_ratio**0.35)


def orient_sideways_page(
    page_png: str | Path,
    orientation: str,
    out_png: str | Path,
    *,
    preview_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Rotate a sideways broadside leaf (`rotated_cw_90` or `rotated_ccw_90`) into upright reading order.

    Emits a mandatory visual preview artifact and checks whether a horizontal whitespace corridor
    indicates two side-by-side tables sharing one broadside page (preventing unsafe rule slicing).
    """
    src = Path(page_png)
    dst = Path(out_png)
    dst.parent.mkdir(parents=True, exist_ok=True)

    angle_map = {
        "rotated_cw_90": 90,  # Counter-clockwise 90 brings CW-rotated text upright
        "rotated_ccw_90": -90,  # Clockwise 90 brings CCW-rotated text upright
        "upside_down": 180,
    }
    angle = angle_map.get(orientation, 0)
    with Image.open(src) as img:
        rotated = img.rotate(angle, expand=True) if angle else img.copy()
        rotated.save(dst, format="PNG")
        twin_table_corridor = _has_vertical_split_corridor(rotated)

    preview_path: str | None = None
    if preview_dir is not None:
        pdir = Path(preview_dir)
        pdir.mkdir(parents=True, exist_ok=True)
        target_preview = pdir / f"{dst.stem}_oriented_preview.webp"
        with Image.open(dst) as oriented_img:
            thumb = oriented_img.convert("RGB")
            thumb.thumbnail((1400, 1400), Image.Resampling.LANCZOS)
            thumb.save(target_preview, format="WEBP", quality=80)
        preview_path = str(target_preview)

    return {
        "source_png": str(src),
        "oriented_png": str(dst),
        "applied_ccw_degrees": angle,
        "twin_table_corridor_detected": twin_table_corridor,
        "preview_webp": preview_path,
    }


def _has_vertical_split_corridor(upright_broadside: Image.Image) -> bool:
    """Detect if two independent tables sit left-and-right on a rotated broadside leaf."""
    gray = ImageOps.autocontrast(upright_broadside.convert("L").resize((300, 200), Image.Resampling.BOX), cutoff=1)
    px = gray.load()
    w, h = gray.size
    # Inspect central 35%..65% band for a clean vertical whitespace gutter with ink on both sides
    left_ink = sum(1 for x in range(25, int(w * 0.35)) for y in range(25, h - 25) if px[x, y] < 170)
    right_ink = sum(1 for x in range(int(w * 0.65), w - 25) for y in range(25, h - 25) if px[x, y] < 170)
    if left_ink < 150 or right_ink < 150:
        return False
    gutter_cols = 0
    for x in range(int(w * 0.40), int(w * 0.60)):
        col_ink = sum(1 for y in range(20, h - 20) if px[x, y] < 170)
        if col_ink <= 2:
            gutter_cols += 1
    return gutter_cols >= 6

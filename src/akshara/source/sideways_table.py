"""Broadside / sideways rotated table orientation helper with twin-table guard and visual preview."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageOps


def detect_sideways_orientation(page_png: str | Path, witness_text: str = "") -> str:
    """Determine whether a sideways broadside leaf needs `rotated_cw_90` or `rotated_ccw_90`.

    Compares upright candidate orientations by scoring top-band caption/header ink concentration
    plus wider foot margin (typical of printed broadside tables once rotated upright).
    """
    _ = witness_text
    src = Path(page_png)
    with Image.open(src) as img:
        cand_cw = img.rotate(90, expand=True)
        cand_ccw = img.rotate(-90, expand=True)
        score_cw = _upright_broadside_score(cand_cw)
        score_ccw = _upright_broadside_score(cand_ccw)
    return "rotated_ccw_90" if score_ccw >= score_cw * 0.96 else "rotated_cw_90"


def _upright_broadside_score(candidate: Image.Image) -> float:
    """Higher when caption/column-header ink sits in top half and row-label stub ink sits on the left."""
    gray = ImageOps.autocontrast(candidate.convert("L").resize((240, 200), Image.Resampling.BOX), cutoff=1)
    px = gray.load()
    w, h = gray.size
    top_band = sum(1 for x in range(15, w - 15) for y in range(10, int(h * 0.45)) if px[x, y] < 170)
    bot_band = sum(1 for x in range(15, w - 15) for y in range(int(h * 0.55), h - 10) if px[x, y] < 170)
    left_stub = sum(1 for x in range(10, int(w * 0.25)) for y in range(15, h - 15) if px[x, y] < 170)
    right_edge = sum(1 for x in range(int(w * 0.75), w - 10) for y in range(15, h - 15) if px[x, y] < 170)
    stub_ratio = float(left_stub + 40) / float(right_edge + 40)
    return (float(top_band + 40) / float(bot_band + 40)) * stub_ratio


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
        "rotated_cw_90": 90,    # Counter-clockwise 90 brings CW-rotated text upright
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

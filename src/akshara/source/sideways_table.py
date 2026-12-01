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
    px: Any = gray.load()
    bpx: Any = bg.load()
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
    px: Any = gray.load()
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


_TRANSPOSE_BY_ORIENT: dict[str, Image.Transpose] = {
    "rotated_cw_90": Image.Transpose.ROTATE_90,
    "rotated_ccw_90": Image.Transpose.ROTATE_270,
    "upside_down": Image.Transpose.ROTATE_180,
}


def infer_page_crop_plan(
    pdf_page: Any,
    p_rec: dict[str, Any] | None,
    page_blocks: list[dict[str, Any]] | None,
    *,
    in_rotated_pages: bool,
    prerotated_180: bool = False,
) -> tuple[str, str, bool]:
    """Return `(coord_frame, post_crop_rot, mirror_x)` for cropping `page_blocks` from `pdf_page`."""
    p_orient = str((p_rec or {}).get("page_orientation") or "upright")
    recorded_pre = (p_rec or {}).get("pre_rotation_applied")
    blks = list(page_blocks or [])
    valid_boxes = [
        [int(v) for v in b["bbox"]]
        for b in blks
        if b.get("type") not in {"scanner_residue", "noise"}
        and isinstance(b.get("bbox"), list)
        and len(b["bbox"]) == 4
        and b["bbox"] != [0, 0, 1000, 1000]
    ]
    non_illus = [
        [int(v) for v in b["bbox"]]
        for b in blks
        if b.get("type") not in {"scanner_residue", "noise", "illustration"}
        and isinstance(b.get("bbox"), list)
        and len(b["bbox"]) == 4
        and b["bbox"] != [0, 0, 1000, 1000]
    ]
    line_blks = [
        b
        for b in blks
        if b.get("type") in {"table_row", "table_caption", "heading", "body", "footnote", "caption", "running_header"}
        and isinstance(b.get("bbox"), list)
        and len(b["bbox"]) == 4
        and b["bbox"] != [0, 0, 1000, 1000]
    ]
    wide = sum(1 for b in line_blks if (b["bbox"][2] - b["bbox"][0]) > (b["bbox"][3] - b["bbox"][1]) * 1.4)
    tall = sum(1 for b in line_blks if (b["bbox"][3] - b["bbox"][1]) > (b["bbox"][2] - b["bbox"][0]) * 1.4)

    mirror_x = False
    if recorded_pre in _TRANSPOSE_BY_ORIENT:
        coord_frame = str(recorded_pre)
    elif not in_rotated_pages:
        coord_frame = "upright"
    else:
        import pymupdf as fitz

        rect = pdf_page.rect
        zoom = min(96.0 / 72.0, 900.0 / max(1.0, float(rect.width), float(rect.height)))
        pix = pdf_page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        raw_rgb = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        det_side = detect_sideways_orientation(raw_rgb)
        if prerotated_180:
            det_side = "rotated_ccw_90" if det_side == "rotated_cw_90" else "rotated_cw_90"
        if not valid_boxes:
            coord_frame = det_side
        else:
            raw_gray = raw_rgb.convert("L")
            if max(raw_gray.size) > 320:
                sc = 320.0 / float(max(raw_gray.size))
                raw_gray = raw_gray.resize(
                    (max(32, int(raw_gray.width * sc)), max(32, int(raw_gray.height * sc))),
                    Image.Resampling.BOX,
                )
            probe_boxes = non_illus if len(non_illus) >= 3 else valid_boxes

            def _score_frame(frame_name: str, *, flip_x: bool = False) -> float:
                im = (
                    raw_gray.transpose(_TRANSPOSE_BY_ORIENT[frame_name])
                    if frame_name in _TRANSPOSE_BY_ORIENT
                    else raw_gray
                )
                bg = im.filter(ImageFilter.MaxFilter(5))
                w, h = im.size
                px: Any = im.load()
                bpx: Any = bg.load()
                xb_all = [[1000 - b[2], b[1], 1000 - b[0], b[3]] if flip_x else b for b in valid_boxes]
                xb_probe = [[1000 - b[2], b[1], 1000 - b[0], b[3]] if flip_x else b for b in probe_boxes]
                sc_all = [
                    (
                        max(0, int(w * b[0] / 1000.0) - 2),
                        max(0, int(h * b[1] / 1000.0) - 2),
                        min(w, int(w * b[2] / 1000.0) + 2),
                        min(h, int(h * b[3] / 1000.0) + 2),
                    )
                    for b in xb_all
                ]
                sc_probe = [
                    (
                        max(0, int(w * b[0] / 1000.0) - 2),
                        max(0, int(h * b[1] / 1000.0) - 2),
                        min(w, int(w * b[2] / 1000.0) + 2),
                        min(h, int(h * b[3] / 1000.0) + 2),
                    )
                    for b in xb_probe
                ]
                tight_hits, tight_cnt = 0.0, 0
                for (x0, y0, x1, y1), orig in zip(sc_probe, xb_probe, strict=False):
                    if 0 < (orig[2] - orig[0]) * (orig[3] - orig[1]) < 80000 and x1 > x0 and y1 > y0:
                        tight_cnt += 1
                        b_ink = sum(
                            1
                            for yy in range(y0, y1)
                            for xx in range(x0, x1)
                            if px[xx, yy] < 150 or (bpx[xx, yy] - px[xx, yy]) > 28
                        )
                        tight_hits += min(1.0, b_ink / max(1.0, (x1 - x0) * (y1 - y0) * 0.04))
                total_ink, inside_ink = 1, 0
                for yy in range(0, h, 2):
                    for xx in range(0, w, 2):
                        if px[xx, yy] < 150 or (bpx[xx, yy] - px[xx, yy]) > 28:
                            total_ink += 1
                            if any(x0 <= xx < x1 and y0 <= yy < y1 for x0, y0, x1, y1 in sc_all):
                                inside_ink += 1
                recall = inside_ink / float(total_ink)
                tight_rate = (tight_hits / tight_cnt) if tight_cnt else 0.5
                side_tie = 0.02 if (not flip_x and frame_name == det_side) else 0.0
                return recall * 0.65 + tight_rate * 0.35 + side_tie

            cands: list[tuple[str, bool]] = [("rotated_cw_90", False), ("rotated_ccw_90", False), ("upright", False)]
            if wide > tall * 2 and wide >= 2:
                cands.append(("upright", True))
            coord_frame, mirror_x = max(cands, key=lambda c: _score_frame(c[0], flip_x=c[1]))

    if tall > wide and tall >= 2:
        ordered = [b for b in line_blks if (b["bbox"][3] - b["bbox"][1]) > (b["bbox"][2] - b["bbox"][0]) * 1.4]
        dx = ((ordered[-1]["bbox"][0] + ordered[-1]["bbox"][2]) - (ordered[0]["bbox"][0] + ordered[0]["bbox"][2])) * 0.5
        if abs(dx) >= 40:
            post_crop_rot = "rotated_ccw_90" if dx > 0 else "rotated_cw_90"
        elif p_orient in {"rotated_cw_90", "rotated_ccw_90"}:
            post_crop_rot = p_orient
        else:
            post_crop_rot = "rotated_cw_90"
    elif wide > tall and wide >= 2:
        post_crop_rot = "upside_down" if (not in_rotated_pages and p_orient == "upside_down") else "upright"
    else:
        post_crop_rot = (
            p_orient if (coord_frame == "upright" and not mirror_x and p_orient in _TRANSPOSE_BY_ORIENT) else "upright"
        )
    return coord_frame, post_crop_rot, mirror_x

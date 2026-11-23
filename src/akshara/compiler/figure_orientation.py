"""Figure crop coordinate-frame resolution for rotated and overridden plates (`D63`).

Keeps the coordinate frame in which a block bbox was measured strictly separate from the
target total orientation (`is_absolute_override`), so raw PDF overrides and horizontal-caption
rotated plates neither cancel nor double-rotate.
"""

from __future__ import annotations

from typing import Any

_VALID_ORIENTATIONS = frozenset({"rotated_cw_90", "rotated_ccw_90", "upside_down", "upright_fx"})


def resolve_figure_crop_plan(
    *,
    fig_blk: dict[str, Any],
    adj_cap_blk: dict[str, Any] | None,
    page_orientation: str | None,
    prerot_orient: str | None,
) -> tuple[str, str | None, bool]:
    """Return `(target_orientation, crop_coord_frame, is_absolute_override)` for cropping `fig_blk`."""
    explicit_orient = fig_blk.get("figure_orientation")
    is_orient_override = bool(fig_blk.get("figure_orientation_is_override"))
    is_bbox_override = bool(fig_blk.get("figure_bbox_is_override"))

    if explicit_orient:
        eff_orient = str(explicit_orient)
    else:
        eff_orient = str(page_orientation or "upright")
        if eff_orient == "upright" and adj_cap_blk is not None:
            fb = fig_blk.get("bbox") or [0, 0, 1000, 1000]
            cb = adj_cap_blk.get("bbox") or [0, 0, 1000, 1000]
            cw = abs(int(cb[2]) - int(cb[0]))
            ch = abs(int(cb[3]) - int(cb[1]))
            v_overlap = min(int(cb[3]), int(fb[3])) - max(int(cb[1]), int(fb[1]))
            if ch > cw * 1.8 and cw <= 140 and ch >= 70 and v_overlap >= ch * 0.5:
                fig_cx = (int(fb[0]) + int(fb[2])) * 0.5
                cap_cx = (int(cb[0]) + int(cb[2])) * 0.5
                if cap_cx < fig_cx - 40:
                    eff_orient = "rotated_cw_90"
                elif cap_cx > fig_cx + 40:
                    eff_orient = "rotated_ccw_90"

    if is_bbox_override:
        return eff_orient, None, is_orient_override or bool(explicit_orient)

    if prerot_orient in _VALID_ORIENTATIONS:
        return eff_orient, prerot_orient, is_orient_override

    if eff_orient in {"rotated_cw_90", "rotated_ccw_90"} and adj_cap_blk is not None:
        fb = fig_blk.get("bbox") or [0, 0, 1000, 1000]
        fw = abs(int(fb[2]) - int(fb[0]))
        fh = abs(int(fb[3]) - int(fb[1]))
        cb = adj_cap_blk.get("bbox") or [0, 0, 1000, 1000]
        cw = abs(int(cb[2]) - int(cb[0]))
        ch = abs(int(cb[3]) - int(cb[1]))
        if fw > fh * 2.0 and cw > ch * 2.5 and cw >= 100:
            return eff_orient, eff_orient, True

    return eff_orient, None, is_orient_override

"""Plate-leaf figure caption pairing, decorative ornament filtering, and figure AST node construction."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from akshara.compiler.figure_orientation import resolve_figure_crop_plan
from akshara.compiler.prose_seams import is_plate_apparatus_block, is_plate_only_leaf
from akshara.core.tags import strip_footnote_callouts_plain
from akshara.ir.line_wraps import normalize_multiline_cell_tagged
from akshara.source.pdf_ingest import crop_normalized_bbox, resolve_page_prerotation

_ILLUS_WRAPPER_RE = re.compile(r"^\s*\[\s*illustration(?:\s*:\s*([^\]]*))?\s*\]\s*", re.IGNORECASE)
_DECORATIVE_ORNAMENT_RE = re.compile(
    r"^\s*(?:decorative\s+(?:line|rule|divider|curly\s+brace|bracket|ornament|border|flourish)|"
    r"printer'?s?\s+ornament|"
    r"(?:[a-z-]+\s+){0,2}publisher'?s?\s+(?:monogram|logo|colophon|device|mark|emblem|seal))\b",
    re.IGNORECASE,
)
_PLATE_WIDE_CHROME_RE = re.compile(
    r"^\s*(?:plate\s+[ivxlcdm\d]+\.?|"
    r"vol\.?\s+[ivxlcdm\d]+\.?(?:\s*,?\s*p\.?\s*\d+\.?)?|"
    r"[\(\[]?\s*(?:to\s+)?face\s+p(?:age|\.)?\s*[\divxlcdm]+\.?[\)\]]?|"
    r"[\(\[]?\s*see\s+p(?:age|\.)?\s*[\divxlcdm]+\.?[\)\]]?)\s*$",
    re.IGNORECASE,
)
_ENGRAVER_CREDIT_ONLY_RE = re.compile(
    r"^\s*(?:[A-Z][A-Za-z.\-&\s]{0,30}\s+(?:sc\.?|sculp\.?|del\.?|pinx\.?|lith\.?)|"
    r"(?:painted|engraved|drawn|etched|lithographed|photographed)\s+by\b[^.\n]{1,40}\.?)\s*$",
    re.IGNORECASE,
)
_SHORT_FIG_NUM_RE = re.compile(r"^\s*(?:fig(?:ure)?\.?|no\.?)\s*\d+[a-z]?\.?\s*$", re.IGNORECASE)


def clean_illustration_title(
    raw_text: str,
    *,
    joined_counts: Counter[str] | None = None,
    hyphen_counts: Counter[str] | None = None,
) -> str:
    txt = (raw_text or "").strip()
    m = _ILLUS_WRAPPER_RE.match(txt)
    if m:
        inner = (m.group(1) or "").strip()
        rest = txt[m.end() :].strip()
        txt = f"{inner} — {rest}".strip(" —") if (inner and rest) else (inner or rest)
    lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
    if not lines:
        return ""
    jc = joined_counts if joined_counts is not None else Counter()
    hc = hyphen_counts if hyphen_counts is not None else Counter()
    if len(lines) >= 2 and re.match(r"^(?:plate|fig\.?|figure|map|plan)\s+[ivxlcdm\d]+\.?$", lines[0], re.I):
        rest_dehyp = normalize_multiline_cell_tagged("\n".join(lines[1:]), jc, hc)
        rest_single = re.sub(r"\s+", " ", rest_dehyp).strip()
        return f"{lines[0]} — {rest_single}" if rest_single else lines[0]
    dehyp = normalize_multiline_cell_tagged("\n".join(lines), jc, hc)
    return re.sub(r"\s+", " ", dehyp).strip()


def is_decorative_printer_ornament(
    blk: dict[str, Any],
    *,
    page_number: int,
    page_count: int,
    has_adjacent_caption: bool,
) -> bool:
    bbox = blk.get("bbox") or [0, 0, 1000, 1000]
    cleaned = clean_illustration_title(str(blk.get("plain_text") or ""))
    if _DECORATIVE_ORNAMENT_RE.match(cleaned):
        return True
    # Outer leather cover / flyleaf full-page `[0, 0, 1000, 1000]` scan artifact with no title/caption
    if (
        bbox == [0, 0, 1000, 1000]
        and not cleaned
        and not has_adjacent_caption
        and (page_number <= 2 or page_number >= max(1, page_count - 1))
    ):
        return True
    bw = abs(int(bbox[2]) - int(bbox[0]))
    bh = abs(int(bbox[3]) - int(bbox[1]))
    area = bw * bh
    return bool(
        not has_adjacent_caption
        and area < 9000
        and (bh <= 55 or bw <= 55)
        and not re.search(r"\b(?:plate|map|fig\.?|figure|diagram|plan|seal|coin|inscription|portrait)\b", cleaned, re.I)
    )


def format_figure_placeholder(title: str, folio_label: str, page_number: int) -> str:
    low = title.lower()
    if re.search(r"\b(?:map|plan\s+of|route)\b", low):
        kind_word = "Map"
    elif re.search(r"\b(?:plate|portrait)\b", low):
        kind_word = "Plate"
    else:
        kind_word = "Illustration"

    loc = (
        f"p. {folio_label}, scan leaf {page_number}"
        if str(folio_label) != str(page_number)
        else f"scan p. {page_number}"
    )
    if title:
        return f"[{kind_word}: {title} ({loc})]"
    return f"[{kind_word} ({loc})]"


def _is_plate_wide_chrome(blk: dict[str, Any]) -> bool:
    if blk.get("type") == "imprint":
        return True
    plain = re.sub(r"\s+", " ", str(blk.get("plain_text") or "")).strip()
    if not plain:
        return True
    return bool(_PLATE_WIDE_CHROME_RE.match(plain) or _ENGRAVER_CREDIT_ONLY_RE.match(plain))


def _transform_bbox(bbox: list[int] | tuple[int, int, int, int], orient: str | None) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = (int(v) for v in bbox[:4])
    x0, x1 = min(x0, x1), max(x0, x1)
    y0, y1 = min(y0, y1), max(y0, y1)
    if orient == "rotated_ccw_90":
        return (y0, 1000 - x1, y1, 1000 - x0)
    if orient == "rotated_cw_90":
        return (1000 - y1, x0, 1000 - y0, x1)
    if orient == "upside_down":
        return (1000 - x1, 1000 - y1, 1000 - x0, 1000 - y0)
    return (x0, y0, x1, y1)


def _pair_distance(cap_bb: tuple[int, int, int, int], fig_bb: tuple[int, int, int, int]) -> float:
    cx0, cy0, cx1, cy1 = cap_bb
    fx0, fy0, fx1, fy1 = fig_bb
    hx_gap = max(0, max(cx0, fx0) - min(cx1, fx1))
    vy_gap = max(0, fy0 - cy1, cy0 - fy1)
    center_dx = abs(((cx0 + cx1) * 0.5) - ((fx0 + fx1) * 0.5))
    return float(vy_gap) + 4.0 * float(hx_gap) + 0.05 * center_dx


def _unify_plate_geometry(
    fig_blks: list[dict[str, Any]],
    cap_blks: list[dict[str, Any]],
    page_orientation: str | None,
) -> tuple[dict[str, tuple[int, int, int, int]], dict[str, tuple[int, int, int, int]]]:
    """Project figures and captions into a common upright coordinate frame for geometric pairing only
    (never mutating any block's raw-scan `bbox`).
    """
    raw_figs = {f["block_id"]: _transform_bbox(f.get("bbox") or [0, 0, 1000, 1000], None) for f in fig_blks}
    raw_caps = {c["block_id"]: _transform_bbox(c.get("bbox") or [0, 0, 1000, 1000], None) for c in cap_blks}
    if not cap_blks:
        return raw_figs, raw_caps

    vert_caps = sum(1 for bb in raw_caps.values() if (bb[3] - bb[1]) > (bb[2] - bb[0]) * 1.4)
    horiz_caps = sum(1 for bb in raw_caps.values() if (bb[2] - bb[0]) > (bb[3] - bb[1]) * 1.4)

    if vert_caps > horiz_caps and page_orientation in {"rotated_cw_90", "rotated_ccw_90"}:
        rot_caps = {c["block_id"]: _transform_bbox(raw_caps[c["block_id"]], page_orientation) for c in cap_blks}
        rot_figs = {f["block_id"]: _transform_bbox(raw_figs[f["block_id"]], page_orientation) for f in fig_blks}
        return rot_figs, rot_caps

    # When figure bboxes were overridden in raw-PDF coordinates while captions are in the rotated reading frame
    # (e.g. rotated sideways strips with raw PDF `replacement_bbox`), rotate those overridden figures to match.
    overridden = [
        f
        for f in fig_blks
        if f.get("figure_bbox_is_override")
        and f.get("figure_orientation") in {"rotated_cw_90", "rotated_ccw_90", "upside_down"}
    ]
    if horiz_caps >= vert_caps and overridden:
        alt_figs = dict(raw_figs)
        for f in overridden:
            alt_figs[f["block_id"]] = _transform_bbox(raw_figs[f["block_id"]], str(f["figure_orientation"]))
        raw_cost = sum(min(_pair_distance(cb, fb) for fb in raw_figs.values()) for cb in raw_caps.values())
        alt_cost = sum(min(_pair_distance(cb, fb) for fb in alt_figs.values()) for cb in raw_caps.values())
        if alt_cost < raw_cost:
            return alt_figs, raw_caps

    return raw_figs, raw_caps


def _raw_bbox_ioa(inner: Any, outer: Any) -> float:
    if not (isinstance(inner, list) and isinstance(outer, list) and len(inner) == len(outer) == 4):
        return 0.0
    x0 = max(float(inner[0]), float(outer[0]))
    y0 = max(float(inner[1]), float(outer[1]))
    x1 = min(float(inner[2]), float(outer[2]))
    y1 = min(float(inner[3]), float(outer[3]))
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    area = max(1.0, abs(float(inner[2]) - float(inner[0])) * abs(float(inner[3]) - float(inner[1])))
    return inter / area


def plan_plate_leaf_captions(
    active_p_blocks: list[dict[str, Any]],
    *,
    page_orientation: str | None = None,
    page_number: int = 1,
    page_count: int = 1,
    include_plate_chrome: bool = False,
) -> dict[str, list[dict[str, Any]]]:
    """Geometrically pair plate-leaf captions and apparatus blocks to their owning `illustration` blocks.

    On a single-figure plate leaf, all apparatus blocks belong to that figure in reading order.
    On a multi-figure plate leaf, plate-wide chrome (`PLATE XIII.`, `Vol. II. p. 8.`, `Warner sc.`, imprints)
    is withheld from stealing per-figure captions during polarity/proximity pairing, then attached onto the
    plate group's lead or trailing figure (or overlapping figure) so zero plate text is lost.
    """
    fig_blks = [
        b
        for b in active_p_blocks
        if b.get("type") == "illustration"
        and not is_decorative_printer_ornament(
            b, page_number=page_number, page_count=page_count, has_adjacent_caption=False
        )
    ]
    if not fig_blks:
        fig_blks = [b for b in active_p_blocks if b.get("type") == "illustration"]
    app_blks = [b for b in active_p_blocks if b.get("type") != "illustration" and is_plate_apparatus_block(b)]
    result: dict[str, list[dict[str, Any]]] = {f["block_id"]: [] for f in fig_blks}
    if not fig_blks or not app_blks:
        return result

    if len(fig_blks) == 1:
        result[fig_blks[0]["block_id"]] = list(app_blks)
        return result

    cap_blks = [cb for cb in app_blks if not _is_plate_wide_chrome(cb)]
    chrome_blks = [cb for cb in app_blks if _is_plate_wide_chrome(cb)]

    if cap_blks:
        fig_geom, cap_geom = _unify_plate_geometry(fig_blks, cap_blks, page_orientation)

        # Detect unanimous above-only vs below-only plate polarity from captions sitting outside the figure band.
        has_top_cap = False
        has_bot_cap = False
        for cb in cap_blks:
            cx0, cy0, cx1, cy1 = cap_geom[cb["block_id"]]
            x_aligned = [fb for fb in fig_geom.values() if min(cx1, fb[2]) - max(cx0, fb[0]) > -60] or list(
                fig_geom.values()
            )
            top_y0 = min(fb[1] for fb in x_aligned)
            bot_y1 = max(fb[3] for fb in x_aligned)
            if cy1 <= top_y0 + 25:
                has_top_cap = True
            if cy0 >= bot_y1 - 25:
                has_bot_cap = True

        polarity = (
            "above"
            if (has_top_cap and not has_bot_cap)
            else ("below" if (has_bot_cap and not has_top_cap) else "mixed")
        )

        for cb in cap_blks:
            cbb = cap_geom[cb["block_id"]]
            cy0, cy1 = cbb[1], cbb[3]
            plain = re.sub(r"\s+", " ", str(cb.get("plain_text") or "")).strip()
            ioas = sorted(
                ((f, _raw_bbox_ioa(list(cbb), list(fig_geom[f["block_id"]]))) for f in fig_blks),
                key=lambda item: item[1],
                reverse=True,
            )
            if ioas and ioas[0][1] >= 0.30 and (len(ioas) == 1 or ioas[0][1] >= ioas[1][1] * 2.0):
                result[ioas[0][0]["block_id"]].append(cb)
                continue
            if polarity == "above":
                eligible = [
                    f for f in fig_blks if fig_geom[f["block_id"]][3] > cy0 and fig_geom[f["block_id"]][1] >= cy0 - 40
                ]
            elif polarity == "below":
                eligible = [
                    f for f in fig_blks if fig_geom[f["block_id"]][1] < cy1 and fig_geom[f["block_id"]][3] <= cy1 + 40
                ]
            elif _SHORT_FIG_NUM_RE.match(plain):
                eligible = [
                    f for f in fig_blks if fig_geom[f["block_id"]][3] > cy0 and fig_geom[f["block_id"]][1] >= cy0 - 80
                ]
            else:
                eligible = list(fig_blks)
            candidates = eligible or fig_blks
            best_fig = min(candidates, key=lambda f: _pair_distance(cbb, fig_geom[f["block_id"]]))
            result[best_fig["block_id"]].append(cb)

    if include_plate_chrome and chrome_blks:
        c_fig_geom, chrome_geom = _unify_plate_geometry(fig_blks, chrome_blks, page_orientation)
        band_mid_y = (min(fb[1] for fb in c_fig_geom.values()) + max(fb[3] for fb in c_fig_geom.values())) * 0.5
        lead_prefix: list[dict[str, Any]] = []
        for cb in chrome_blks:
            best_ov_fig = max(fig_blks, key=lambda f: _raw_bbox_ioa(cb.get("bbox"), f.get("bbox")))
            if _raw_bbox_ioa(cb.get("bbox"), best_ov_fig.get("bbox")) >= 0.3:
                result[best_ov_fig["block_id"]].append(cb)
                continue
            plain = re.sub(r"\s+", " ", str(cb.get("plain_text") or "")).strip()
            cbb = chrome_geom[cb["block_id"]]
            cy_mid = (cbb[1] + cbb[3]) * 0.5
            is_credit = cb.get("type") == "imprint" or bool(_ENGRAVER_CREDIT_ONLY_RE.match(plain))
            if not is_credit and cy_mid <= band_mid_y:
                lead_prefix.append(cb)
            else:
                result[fig_blks[-1]["block_id"]].append(cb)
        if lead_prefix:
            result[fig_blks[0]["block_id"]] = [*lead_prefix, *result[fig_blks[0]["block_id"]]]

    return result


def prepare_plate_leaf(
    active_p_blocks: list[dict[str, Any]],
    *,
    pages_by_num: dict[int, dict[str, Any]],
    pnum: int,
    page_count: int,
) -> tuple[bool, dict[str, list[dict[str, Any]]] | None]:
    """Return `(is_plate_leaf, plate_caption_map)` for `active_p_blocks` on page `pnum`."""
    if not is_plate_only_leaf(active_p_blocks):
        return False, None
    p_orient = (pages_by_num.get(pnum) or {}).get("page_orientation")
    return True, plan_plate_leaf_captions(
        active_p_blocks,
        page_orientation=p_orient,
        page_number=pnum,
        page_count=page_count,
        include_plate_chrome=True,
    )


def select_orientation_caption(
    fig_blk: dict[str, Any],
    adj_cap_blks: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Pick the best caption block for `resolve_figure_crop_plan`, preferring vertical side captions
    over horizontal plate-wide corner locators (`Vol. III. p. 344.`, `PLATE XXX.`).
    """
    if not adj_cap_blks:
        return None
    fb = fig_blk.get("bbox") or [0, 0, 1000, 1000]
    fig_cx = (int(fb[0]) + int(fb[2])) * 0.5
    vert_side: list[dict[str, Any]] = []
    for cb in adj_cap_blks:
        cb_box = cb.get("bbox") or [0, 0, 1000, 1000]
        cw = abs(int(cb_box[2]) - int(cb_box[0]))
        ch = abs(int(cb_box[3]) - int(cb_box[1]))
        v_overlap = min(int(cb_box[3]), int(fb[3])) - max(int(cb_box[1]), int(fb[1]))
        cap_cx = (int(cb_box[0]) + int(cb_box[2])) * 0.5
        if ch > cw * 1.8 and cw <= 140 and ch >= 70 and v_overlap >= ch * 0.5 and abs(cap_cx - fig_cx) > 40:
            vert_side.append(cb)
    if vert_side:
        substantive_vert = [cb for cb in vert_side if not _is_plate_wide_chrome(cb)]
        pool = substantive_vert or vert_side
        return max(pool, key=lambda cb: len(str(cb.get("plain_text") or "")))
    substantive = [cb for cb in adj_cap_blks if cb.get("type") == "caption" and not _is_plate_wide_chrome(cb)]
    if substantive:
        return substantive[0]
    return next((cb for cb in adj_cap_blks if cb.get("type") == "caption"), adj_cap_blks[-1])


def select_adjacent_figure_captions(
    *,
    p_blocks: list[dict[str, Any]],
    b_idx: int,
    bid: str,
    consumed_caption_ids: set[str],
    dropped_repeated_headers: set[str],
    plate_caption_map: dict[str, list[dict[str, Any]]] | None = None,
    is_plate_leaf: bool | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Select caption/apparatus blocks belonging to `p_blocks[b_idx]` and the caption used for orientation."""
    fig_blk = p_blocks[b_idx]
    on_plate = (plate_caption_map is not None) if is_plate_leaf is None else is_plate_leaf
    if on_plate:
        if plate_caption_map is not None:
            adj_cap_blks = [
                cb
                for cb in plate_caption_map.get(bid, [])
                if cb["block_id"] not in consumed_caption_ids and cb["block_id"] not in dropped_repeated_headers
            ]
        else:
            active = [
                b
                for b in p_blocks
                if b["block_id"] not in consumed_caption_ids and b["block_id"] not in dropped_repeated_headers
            ]
            adj_cap_blks = plan_plate_leaf_captions(active, include_plate_chrome=True).get(bid, [])
        return adj_cap_blks, select_orientation_caption(fig_blk, adj_cap_blks)

    top_cap_blk = (
        p_blocks[b_idx - 1]
        if (
            b_idx > 0
            and p_blocks[b_idx - 1]["type"] == "caption"
            and p_blocks[b_idx - 1]["block_id"] not in consumed_caption_ids
        )
        else None
    )
    bot_cap_blk = (
        p_blocks[b_idx + 1] if (b_idx + 1 < len(p_blocks) and p_blocks[b_idx + 1]["type"] == "caption") else None
    )
    adj_cap_blks = [cb for cb in (top_cap_blk, bot_cap_blk) if cb is not None]
    adj_cap_blk = select_orientation_caption(fig_blk, adj_cap_blks) or bot_cap_blk or top_cap_blk
    return adj_cap_blks, adj_cap_blk


def build_figure_node(
    *,
    blk: dict[str, Any],
    fig_id: str,
    pnum: int,
    folio_label: str,
    p_blocks: list[dict[str, Any]],
    b_idx: int,
    adj_cap_blks: list[dict[str, Any]],
    adj_cap_blk: dict[str, Any] | None,
    pending_titles: list[dict[str, Any]],
    consumed_caption_ids: set[str],
    attach_note_refs_fn: Callable[[dict[str, Any]], str],
    cell_joined_counts: Counter[str],
    cell_hyphen_counts: Counter[str],
    pages_by_num: dict[int, dict[str, Any]],
    source_pdf_path: str | Path | None,
    figures_out_dir: str | Path | None,
    resolved_run_dir: Path | None,
) -> dict[str, Any]:
    """Assemble one `BookAST` figure node, linking captions/notes, recording `crop_orientation`, and cropping WebP."""
    bid = blk["block_id"]
    caption_tagged: str | None = None
    caption_plain: str | None = None
    # A title above a family tree ("Table I / Slave Kings") is that figure's caption, unless its
    # table follows the figure on the page (a map between a title and its table).
    next_kind = next(
        (nb["type"] for nb in p_blocks[b_idx + 1 :] if nb.get("type") not in {"illustration", "caption", "heading"}),
        None,
    )
    takes_titles = next_kind != "table_row"
    cap_tagged_parts: list[str] = [t["tagged"] for t in pending_titles] if takes_titles else []
    cap_plain_parts: list[str] = [t["plain"] for t in pending_titles] if takes_titles else []
    title_ids = [i for t in pending_titles for i in t["block_ids"]] if takes_titles else []
    if takes_titles:
        pending_titles.clear()
    if "<sup>" in str(blk.get("tagged_text") or "") or "(" in str(blk.get("tagged_text") or ""):
        illus_linked = attach_note_refs_fn(blk)
        if "[[NOTE:" in illus_linked:
            cap_tagged_parts.append(re.sub(r"\s*\n+\s*", " ", illus_linked).strip())
            cap_plain_parts.append(
                clean_illustration_title(
                    strip_footnote_callouts_plain(blk["tagged_text"]) or blk["plain_text"],
                    joined_counts=cell_joined_counts,
                    hyphen_counts=cell_hyphen_counts,
                )
            )
    if adj_cap_blks:
        for cb in adj_cap_blks:
            consumed_caption_ids.add(cb["block_id"])
            raw_cap_tagged = attach_note_refs_fn(cb)
            dehyp_cap_tagged = normalize_multiline_cell_tagged(
                raw_cap_tagged,
                cell_joined_counts,
                cell_hyphen_counts,
            )
            ct_seg = re.sub(r"\s*\n+\s*", " ", dehyp_cap_tagged).strip()
            cp_seg = clean_illustration_title(
                cb["plain_text"],
                joined_counts=cell_joined_counts,
                hyphen_counts=cell_hyphen_counts,
            )
            if ct_seg:
                cap_tagged_parts.append(ct_seg)
            if cp_seg and cp_seg.lower() not in " ".join(cap_plain_parts).lower():
                cap_plain_parts.append(cp_seg)
    if cap_tagged_parts:
        caption_tagged = " — ".join(cap_tagged_parts)
    if cap_plain_parts:
        caption_plain = " — ".join(cap_plain_parts)

    cleaned_illus_title = clean_illustration_title(
        strip_footnote_callouts_plain(str(blk.get("tagged_text") or "")) or blk["plain_text"],
        joined_counts=cell_joined_counts,
        hyphen_counts=cell_hyphen_counts,
    )
    combined_title = caption_plain or cleaned_illus_title
    if (
        caption_plain
        and cleaned_illus_title
        and cleaned_illus_title.lower() not in caption_plain.lower()
        and re.search(r"\b(?:plate|fig\.?|map)\b", cleaned_illus_title, re.I)
        and not re.search(r"\b(?:plate|fig\.?|map)\b", caption_plain, re.I)
    ):
        combined_title = f"{cleaned_illus_title} — {caption_plain}"

    p_rec = pages_by_num.get(pnum) or {}
    prerot_orient = (
        resolve_page_prerotation(p_rec, run_dir=resolved_run_dir, source_pdf_path=Path(source_pdf_path))
        if source_pdf_path
        else (
            str(p_rec["pre_rotation_applied"])
            if p_rec.get("pre_rotation_applied") in {"rotated_cw_90", "rotated_ccw_90", "upside_down"}
            else None
        )
    )
    eff_orient, crop_frame, is_abs_override = resolve_figure_crop_plan(
        fig_blk=blk,
        adj_cap_blk=adj_cap_blk,
        page_orientation=p_rec.get("page_orientation"),
        prerot_orient=prerot_orient,
    )

    image_rel_path: str | None = None
    if source_pdf_path and figures_out_dir and (blk.get("bbox") != [0, 0, 1000, 1000] or blk.get("full_bleed")):
        out_img = Path(figures_out_dir) / f"{fig_id}_p{pnum:04d}.webp"
        try:
            fb_box = blk.get("bbox") or [0, 0, 1000, 1000]
            is_map_or_wide = bool(
                re.search(r"\bmap\b", combined_title or "", re.I)
                or (abs(int(fb_box[2]) - int(fb_box[0])) > abs(int(fb_box[3]) - int(fb_box[1])) * 1.25)
            )
            oriented_png = (
                resolved_run_dir / "evidence" / "renders" / f"page_{pnum:04d}.oriented.png"
                if resolved_run_dir is not None
                else None
            )
            use_oriented_png = (
                oriented_png is not None
                and oriented_png.is_file()
                and str(p_rec.get("page_orientation") or "upright") == "upright"
                and not is_abs_override
                and not blk.get("figure_bbox_is_override")
            )
            fig_crop_src: str | Path = oriented_png if use_oriented_png else source_pdf_path
            crop_normalized_bbox(
                fig_crop_src,
                blk["bbox"],
                out_img,
                page_number=pnum,
                dpi=300,
                webp_quality=82,
                max_dim=2600 if is_map_or_wide else 1800,
                auto_grayscale=True,
                transpose_orientation=eff_orient,
                prerotated_orientation=None if use_oriented_png else prerot_orient,
                crop_coord_frame=None if use_oriented_png else crop_frame,
                is_absolute_override=is_abs_override,
                allow_landscape_bbox_heuristic=False,
            )
            image_rel_path = f"figures/{out_img.name}"
        except Exception:
            image_rel_path = None

    placeholder_label = format_figure_placeholder(combined_title, folio_label, pnum)
    alt_text = combined_title or f"Illustration on p. {folio_label} (scan leaf {pnum})"

    return {
        "kind": "figure",
        "figure_id": fig_id,
        "block_id": bid,
        "page_number": pnum,
        "printed_folio": folio_label,
        "alt_text": alt_text,
        "placeholder_label": placeholder_label,
        "caption_tagged": caption_tagged,
        "caption_plain": caption_plain,
        "caption_block_ids": [*title_ids, *(cb["block_id"] for cb in adj_cap_blks)],
        "crop_orientation": eff_orient,
        "image_src": image_rel_path,
        "bbox": blk["bbox"],
    }

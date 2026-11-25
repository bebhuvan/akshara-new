"""Plate-leaf figure caption pairing, decorative ornament filtering, and figure AST node construction."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from akshara.compiler.figure_orientation import resolve_figure_crop_plan
from akshara.compiler.prose_seams import is_plate_apparatus_block
from akshara.core.tags import strip_footnote_callouts_plain
from akshara.extraction.line_wraps import normalize_multiline_cell_tagged
from akshara.source.pdf_ingest import crop_normalized_bbox, resolve_page_prerotation

_ILLUS_WRAPPER_RE = re.compile(r"^\s*\[\s*illustration(?:\s*:\s*([^\]]*))?\s*\]\s*", re.IGNORECASE)
_DECORATIVE_ORNAMENT_RE = re.compile(
    r"^\s*(?:decorative\s+(?:line|rule|divider|curly\s+brace|bracket|ornament|border|flourish)|"
    r"printer'?s?\s+ornament|"
    r"(?:[a-z]+\s+){0,2}publisher'?s?\s+(?:monogram|logo|colophon|device|mark))\b",
    re.IGNORECASE,
)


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
    if bbox == [0, 0, 1000, 1000] and not cleaned and not has_adjacent_caption:
        if page_number <= 2 or page_number >= max(1, page_count - 1):
            return True
    bw = abs(int(bbox[2]) - int(bbox[0]))
    bh = abs(int(bbox[3]) - int(bbox[1]))
    area = bw * bh
    if not has_adjacent_caption and area < 9000 and (bh <= 55 or bw <= 55):
        if not re.search(r"\b(?:plate|map|fig\.?|figure|plan|seal|coin|inscription|portrait)\b", cleaned, re.I):
            return True
    return False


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


def select_adjacent_figure_captions(
    *,
    p_blocks: list[dict[str, Any]],
    b_idx: int,
    bid: str,
    is_plate_leaf: bool,
    consumed_caption_ids: set[str],
    dropped_repeated_headers: set[str],
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Select caption/apparatus blocks belonging to `p_blocks[b_idx]` and the caption used for orientation."""
    if is_plate_leaf:
        next_illus_idx = next(
            (j for j in range(b_idx + 1, len(p_blocks)) if p_blocks[j].get("type") == "illustration"),
            len(p_blocks),
        )
        adj_cap_blks = [
            cb
            for cb in p_blocks[:next_illus_idx]
            if cb["block_id"] != bid
            and cb["block_id"] not in consumed_caption_ids
            and cb["block_id"] not in dropped_repeated_headers
            and cb.get("type") != "illustration"
            and is_plate_apparatus_block(cb)
        ]
        adj_cap_blk = next(
            (cb for cb in adj_cap_blks if cb.get("type") == "caption"),
            adj_cap_blks[-1] if adj_cap_blks else None,
        )
        return adj_cap_blks, adj_cap_blk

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
    adj_cap_blk = bot_cap_blk or top_cap_blk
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
    """Assemble one `BookAST` figure node, linking captions/notes and cropping its WebP when PDF is present."""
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
    if caption_plain and cleaned_illus_title and cleaned_illus_title.lower() not in caption_plain.lower():
        if re.search(r"\b(?:plate|fig\.?|map)\b", cleaned_illus_title, re.I) and not re.search(
            r"\b(?:plate|fig\.?|map)\b", caption_plain, re.I
        ):
            combined_title = f"{cleaned_illus_title} — {caption_plain}"

    image_rel_path: str | None = None
    if source_pdf_path and figures_out_dir and (blk.get("bbox") != [0, 0, 1000, 1000] or blk.get("full_bleed")):
        out_img = Path(figures_out_dir) / f"{fig_id}_p{pnum:04d}.webp"
        try:
            p_rec = pages_by_num.get(pnum) or {}
            prerot_orient = resolve_page_prerotation(
                p_rec, run_dir=resolved_run_dir, source_pdf_path=Path(source_pdf_path)
            )
            eff_orient, crop_frame, is_abs_override = resolve_figure_crop_plan(
                fig_blk=blk,
                adj_cap_blk=adj_cap_blk,
                page_orientation=p_rec.get("page_orientation"),
                prerot_orient=prerot_orient,
            )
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
        "image_src": image_rel_path,
        "bbox": blk["bbox"],
    }

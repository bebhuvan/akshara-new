"""Pass B 450-DPI Scan-Crop Queueing & Rotation-Aware Rendering (`D49`)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from PIL import Image

from akshara.core.hashes import nfc_text
from akshara.extraction.hotspot_verifier import _impossible_char, collect_table_column_strip_targets
from akshara.extraction.normalize import upgrade_colonial_table_blocks, upright_table_bboxes_for_page
from akshara.providers import ProviderRequest
from akshara.source.pdf_ingest import compose_orientations, crop_normalized_bbox, resolve_page_prerotation
from akshara.source.sideways_table import infer_page_crop_plan
from akshara.validation import run_all_validators
from akshara.validation.apparatus_and_integrity import FOOTNOTE_CALLOUT_CARRIERS
from akshara.validation.scripts_and_orthography import _MIDWORD_OCR_GLITCH_RE
from akshara.validation.tables import group_table_blocks, render_stitched_column_strip_crop

_WORD_TOKEN_RE = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*|\d+", re.UNICODE)
_QUOTED_TOKEN_RE = re.compile(r"'([^']{1,64})'")
_ANY_TAG_RE = re.compile(r"<[^>]+>")
_UNCLEAR_SPAN_RE = re.compile(r"<unclear\b[^>]*>.*?</unclear>", re.IGNORECASE | re.DOTALL)


def words_in_text(text: str) -> list[str]:
    return _WORD_TOKEN_RE.findall(_ANY_TAG_RE.sub(" ", nfc_text(text or "")))


def flagged_tokens_for_block(blk: dict[str, Any], reasons: list[str], messages: list[str]) -> set[str]:
    flagged: set[str] = set()
    tagged = str(blk.get("tagged_text") or "")
    plain = str(blk.get("plain_text") or "")
    if "unclear_ink_span" in reasons and "<unclear" in tagged.lower():
        for m in _UNCLEAR_SPAN_RE.finditer(tagged):
            flagged.update(words_in_text(m.group(0)))
        for raw_w in re.findall(r"[^\s.,;:!?()\[\]\"'“”‘’]+", tagged):
            if "unclear" in raw_w.lower():
                flagged.update(words_in_text(raw_w))
    for msg in messages:
        for q in _QUOTED_TOKEN_RE.findall(msg):
            flagged.update(words_in_text(q))
    if "script_anomaly" in reasons:
        for tok in words_in_text(plain):
            if any(_impossible_char(c) for c in tok) or _MIDWORD_OCR_GLITCH_RE.search(tok):
                flagged.add(tok)
    return flagged


def _queue_apparatus_jobs(
    open_reviews: list[dict[str, Any]],
    ast_doc: dict[str, Any],
    by_page: dict[int, list[dict[str, Any]]],
    locked_pages: set[int],
    locked_blocks: set[str],
    seen: set[tuple[Any, ...]],
    jobs: list[dict[str, Any]],
) -> None:
    app_pages: dict[int, list[dict[str, Any]]] = {}
    for it in open_reviews:
        pnum = int(it["page_number"])
        if it.get("category") in {"footnote_marker_mismatch", "unlabelled_footnote"} and pnum not in locked_pages:
            app_pages.setdefault(pnum, []).append(it)
    for sec in ast_doc.get("sections") or []:
        for fn in sec.get("footnotes") or []:
            fp = int(fn.get("page_number") or 0)
            if fn.get("is_unlinked") and fp and fp not in locked_pages:
                app_pages.setdefault(fp, []).append(
                    {
                        "category": "unlinked_ast_footnote",
                        "page_number": fp,
                        "block_id": (fn.get("source_block_ids") or [None])[0],
                        "label": fn.get("label"),
                    }
                )
    for pnum, app_items in sorted(app_pages.items()):
        fn_blks = [b for b in by_page.get(pnum, []) if b.get("type") == "footnote"]
        if (
            fn_blks
            and not all(str(b["block_id"]) in locked_blocks for b in fn_blks)
            and ("apparatus_pair", pnum) not in seen
        ):
            seen.add(("apparatus_pair", pnum))
            jobs.append({"mode": "apparatus_pair", "page_number": pnum, "items": app_items})


def _queue_escalation_jobs(
    escalations: list[dict[str, Any]],
    by_bid: dict[str, dict[str, Any]],
    by_page: dict[int, list[dict[str, Any]]],
    grp_by_bid: dict[str, list[dict[str, Any]]],
    locked_pages: set[int],
    locked_blocks: set[str],
    seen: set[tuple[Any, ...]],
    jobs: list[dict[str, Any]],
) -> None:
    for esc in escalations:
        pnum, bid, mode = (
            int(esc.get("page_number") or 0),
            str(esc.get("block_id") or ""),
            str(esc.get("mode") or "layout_seam"),
        )
        if not pnum or pnum in locked_pages or (bid and bid in locked_blocks):
            continue
        if mode == "token_glyph" and bid in by_bid and ("token_glyph", pnum, bid) not in seen:
            seen.add(("token_glyph", pnum, bid))
            jobs.append(
                {
                    "mode": "token_glyph",
                    "page_number": pnum,
                    "block_id": bid,
                    "reasons": ["unclear_ink_span"],
                    "messages": [str(esc.get("rationale") or "")],
                }
            )
        elif mode == "apparatus_pair":
            if ("apparatus_pair", pnum) not in seen and any(b.get("type") == "footnote" for b in by_page.get(pnum, [])):
                seen.add(("apparatus_pair", pnum))
                jobs.append({"mode": "apparatus_pair", "page_number": pnum, "items": [esc]})
            continue
        elif mode == "table_reconstruct" and bid in grp_by_bid and ("table_reconstruct", pnum, bid) not in seen:
            seen.add(("table_reconstruct", pnum, bid))
            jobs.append(
                {
                    "mode": "table_reconstruct",
                    "page_number": pnum,
                    "block_id": bid,
                    "category": "table_ragged_columns",
                    "group": grp_by_bid[bid],
                }
            )
        elif bid in by_bid and ("layout_seam", pnum, bid) not in seen:
            seen.add(("layout_seam", pnum, bid))
            jobs.append(
                {
                    "mode": "layout_seam",
                    "page_number": pnum,
                    "block_id": bid,
                    "category": "pass_a_escalation",
                    "rationale": str(esc.get("rationale") or ""),
                }
            )


def build_pass_b_queue(
    pages: list[dict[str, Any]],
    blocks: list[dict[str, Any]],
    ast_doc: dict[str, Any],
    book: Any,
    blind_findings: list[dict[str, Any]],
    proof_ledger: dict[str, Any],
    escalations: list[dict[str, Any]],
    *,
    locked_pages: set[int],
    locked_blocks: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build deduplicated 5-mode Pass B crop queue from open review items, unlinked footnotes, and escalations."""
    val_report = run_all_validators(
        {"book_id": book.book_id, "run_id": ast_doc.get("run_id"), "pages": pages, "blocks": blocks},
        declared_scripts=book.declared_scripts,
        blind_totals_findings=blind_findings,
        proof_ledger=proof_ledger,
    )
    open_reviews = [it for it in (val_report.get("items") or []) if it.get("severity") == "review"]
    by_bid = {str(b["block_id"]): b for b in blocks if b.get("block_id")}
    by_page: dict[int, list[dict[str, Any]]] = {}
    for b in blocks:
        by_page.setdefault(int(b["page_number"]), []).append(b)
    page_orient = {int(p["page_number"]): str(p.get("page_orientation") or "upright") for p in pages}

    jobs: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()

    open_arith_tids = {
        str(it.get("block_id") or "")
        for it in open_reviews
        if it.get("category") in {"table_total_mismatch", "table_blind_total_disagreement"}
    }
    strip_targets = collect_table_column_strip_targets(blocks, page_orientations=page_orient)
    strip_tids: set[str] = set()
    for st in strip_targets:
        pnum, tbid = int(st["page_number"]), str(st["totals_block_id"])
        if pnum in locked_pages or tbid in locked_blocks or tbid not in open_arith_tids:
            continue
        strip_tids.add(tbid)
        k = ("table_arithmetic_strip", pnum, tbid, int(st["col_idx"]))
        if k not in seen:
            seen.add(k)
            jobs.append({"mode": "table_arithmetic_strip", "page_number": pnum, "block_id": tbid, "target": st})

    for it in open_reviews:
        cat, pnum, bid = str(it.get("category") or ""), int(it["page_number"]), str(it.get("block_id") or "")
        if cat in {"table_total_mismatch", "table_blind_total_disagreement"} and bid in by_bid:
            k = ("table_arithmetic_total", pnum, bid)
            if pnum not in locked_pages and bid not in locked_blocks and k not in seen:
                seen.add(k)
                jobs.append(
                    {
                        "mode": "table_arithmetic_total",
                        "page_number": pnum,
                        "block_id": bid,
                        "category": cat,
                        "has_strips": bid in strip_tids,
                    }
                )

    groups = group_table_blocks(upgrade_colonial_table_blocks(blocks))
    grp_by_bid = {str(b["block_id"]): g for g in groups for b in g if b.get("block_id")}
    for it in open_reviews:
        cat, pnum, bid = str(it.get("category") or ""), int(it["page_number"]), str(it.get("block_id") or "")
        if cat in {"table_collapsed_rows", "table_ragged_columns"} and bid in grp_by_bid:
            k = ("table_reconstruct", pnum, bid)
            if pnum not in locked_pages and bid not in locked_blocks and k not in seen:
                seen.add(k)
                jobs.append(
                    {
                        "mode": "table_reconstruct",
                        "page_number": pnum,
                        "block_id": bid,
                        "category": cat,
                        "group": grp_by_bid[bid],
                    }
                )

    tg_cats = {"unclear_ink_span", "script_anomaly", "orthographic_diacritic_drift", "control_characters_removed"}
    tg_grouped: dict[tuple[int, str], dict[str, Any]] = {}
    for it in open_reviews:
        cat, pnum, bid = str(it.get("category") or ""), int(it["page_number"]), str(it.get("block_id") or "")
        if cat in tg_cats and bid in by_bid and pnum not in locked_pages and bid not in locked_blocks:
            ent = tg_grouped.setdefault(
                (pnum, bid),
                {"mode": "token_glyph", "page_number": pnum, "block_id": bid, "reasons": [], "messages": []},
            )
            if cat not in ent["reasons"]:
                ent["reasons"].append(cat)
            ent["messages"].append(str(it.get("message") or ""))
    for tg_k in sorted(tg_grouped):
        seen.add(("token_glyph", *tg_k))
        jobs.append(tg_grouped[tg_k])

    _queue_apparatus_jobs(open_reviews, ast_doc, by_page, locked_pages, locked_blocks, seen, jobs)

    for it in open_reviews:
        cat, pnum, bid = str(it.get("category") or ""), int(it["page_number"]), str(it.get("block_id") or "")
        if (
            cat in {"column_reading_order_zigzag", "suspected_text_omission"}
            and pnum not in locked_pages
            and not (bid and bid in locked_blocks)
        ):
            k = ("layout_seam", pnum, bid or cat)
            if k not in seen:
                seen.add(k)
                jobs.append({"mode": "layout_seam", "page_number": pnum, "block_id": bid or None, "category": cat})

    _queue_escalation_jobs(escalations, by_bid, by_page, grp_by_bid, locked_pages, locked_blocks, seen, jobs)

    return jobs, open_reviews


def _crop_bbox_on_pdf(
    pdf_path: Path,
    run_dir: Path,
    p_rec: dict[str, Any],
    p_blocks: list[dict[str, Any]],
    bbox: list[int],
    out_png: Path,
    *,
    pad_norm: int = 10,
    dpi: int = 450,
    is_table_row: bool = False,
) -> Path:
    import pymupdf as fitz

    pnum = int(p_rec["page_number"])
    p_orient = str(p_rec.get("page_orientation") or "upright")
    oriented_png = run_dir / "evidence" / "renders" / f"page_{pnum:04d}.oriented.png"
    if oriented_png.is_file() and p_orient == "upright":
        return crop_normalized_bbox(oriented_png, bbox, out_png, dpi=dpi, pad_norm=pad_norm)

    rot_pages: set[int] = set()
    sum_p = run_dir / "run_summary.json"
    if sum_p.is_file():
        try:
            rot_pages = {
                int(x) for x in (json.loads(sum_p.read_text(encoding="utf-8")).get("rotated_sideways_pages") or [])
            }
        except Exception:
            rot_pages = set()
    with fitz.open(pdf_path) as doc:
        coord_frame, post_rot, mirror_x = infer_page_crop_plan(
            doc[pnum - 1], p_rec, p_blocks, in_rotated_pages=(pnum in rot_pages)
        )
    eff_bb = list(bbox)
    if mirror_x:
        eff_bb = [max(0, 1000 - eff_bb[2]), eff_bb[1], min(1000, 1000 - eff_bb[0]), eff_bb[3]]
        if is_table_row:
            eff_bb[0], eff_bb[2] = min(eff_bb[0], 160), max(eff_bb[2], 950)
    prerot = resolve_page_prerotation(p_rec, run_dir=run_dir, source_pdf_path=pdf_path) or (
        coord_frame if coord_frame != "upright" else None
    )
    return crop_normalized_bbox(
        pdf_path,
        eff_bb,
        out_png,
        page_number=pnum,
        dpi=dpi,
        pad_norm=pad_norm,
        transpose_orientation=post_rot if post_rot != "upright" else p_orient,
        prerotated_orientation=prerot,
    )


def _stitch_vertical_pngs(top_png: Path, bot_png: Path, out_png: Path) -> None:
    with Image.open(top_png) as top_im, Image.open(bot_png) as bot_im:
        w = max(top_im.width, bot_im.width)
        canvas = Image.new("RGB", (w, top_im.height + 6 + bot_im.height), (255, 255, 255))
        canvas.paste(top_im.convert("RGB"), (0, 0))
        canvas.paste(bot_im.convert("RGB"), (0, top_im.height + 6))
        canvas.save(out_png, format="PNG")


def render_pass_b_requests(
    jobs: list[dict[str, Any]],
    pages_by_num: dict[int, dict[str, Any]],
    blocks_by_page: dict[int, list[dict[str, Any]]],
    blocks_by_id: dict[str, dict[str, Any]],
    *,
    pdf_path: Path,
    base_run_dir: Path,
    crops_dir: Path,
    crop_prompt: str,
    system_prompt: str,
    thinking_level: str,
    service_tier: str | None,
) -> list[dict[str, Any]]:
    """Render 450-DPI crops and construct ordered `ProviderRequest` entries for Pass B."""
    prepared: list[dict[str, Any]] = []
    for idx, job in enumerate(jobs):
        mode, pnum = job["mode"], int(job["page_number"])
        p_rec = pages_by_num.get(pnum) or {"page_number": pnum}
        p_blks = blocks_by_page.get(pnum) or []
        p_orient = str(p_rec.get("page_orientation") or "upright")
        img_paths: list[str] = []
        suffix_lines = [f"Leaf {pnum}, Pass B mode `{mode}`."]
        max_out = 8192
        meta: dict[str, Any] = {}

        if mode == "table_arithmetic_strip":
            ct = job["target"]
            out_png = crops_dir / f"b_{idx:04d}_p{pnum:04d}_{ct['totals_block_id']}_c{ct['col_idx'] + 1:02d}.png"
            prerot = resolve_page_prerotation(p_rec, run_dir=base_run_dir, source_pdf_path=pdf_path)
            orient_src = base_run_dir / "evidence" / "renders" / f"page_{pnum:04d}.oriented.png"
            src_arg = orient_src if (orient_src.is_file() and p_orient == "upright") else pdf_path
            crop_orient = (
                "upright"
                if src_arg == orient_src
                else (
                    compose_orientations(prerot, p_orient) if (prerot and p_orient != prerot) else (prerot or p_orient)
                )
            )
            strip_meta = render_stitched_column_strip_crop(
                src_arg,
                page_number=pnum,
                table_bbox=ct["table_bbox"],
                col_count=int(ct["col_count"]),
                target_col=int(ct["col_idx"]),
                header_and_data_y_norm=tuple(ct["y_range_no_total"]),
                out_png=out_png,
                dpi=450,
                transpose_orientation=crop_orient,
                stub_cols=int(ct.get("stub_cols") or 1),
                mask_y_spans_norm=ct.get("mask_y_spans_norm"),
            )
            img_paths = [str(out_png)]
            win_badges = ", ".join(f"C{c:02d}" for c in strip_meta["window_cols"])
            suffix_lines.append(
                f"Set-of-Mark strip (`C01` stub + `{win_badges}`); Total row masked (Law D22). Transcribe visible rows."
            )
            max_out, meta["strip_meta"] = 32768, strip_meta
        elif mode == "table_arithmetic_total":
            blk = blocks_by_id[job["block_id"]]
            t_bb = upright_table_bboxes_for_page([blk], p_orient, totals_block_id=job["block_id"])[0]
            out_png = crops_dir / f"b_{idx:04d}_p{pnum:04d}_{job['block_id']}_total.png"
            _crop_bbox_on_pdf(pdf_path, base_run_dir, p_rec, p_blks, t_bb, out_png, pad_norm=3, is_table_row=True)
            img_paths = [str(out_png)]
            suffix_lines.append("Isolated 450-DPI `Total` row ONLY. Transcribe visible cells without guessing.")
        elif mode == "table_reconstruct":
            grp = list(job["group"])
            grp_p = [
                b
                for b in grp
                if int(b["page_number"]) == pnum and (b.get("bbox") or [0, 0, 1000, 1000]) != [0, 0, 1000, 1000]
            ]
            if not grp_p:
                continue
            bbs = upright_table_bboxes_for_page(grp_p, p_orient)
            c_idx = next((i for i, b in enumerate(grp_p) if str(b["block_id"]) == job["block_id"]), 0)
            hdr_idxs = [i for i, b in enumerate(grp_p) if b.get("table_role") in {"header", "subheader"}]
            win_idxs = (
                [c_idx]
                if job["category"] == "table_collapsed_rows"
                else list(range(max(0, c_idx - 2), min(len(grp_p), c_idx + 3)))
            )
            out_png = crops_dir / f"b_{idx:04d}_p{pnum:04d}_{job['block_id']}_tbl.png"
            win_bbs = [bbs[i] for i in win_idxs]
            row_bb = [
                min(b[0] for b in win_bbs),
                min(b[1] for b in win_bbs),
                max(b[2] for b in win_bbs),
                max(b[3] for b in win_bbs),
            ]
            if hdr_idxs and max(hdr_idxs) + 2 < min(win_idxs):
                hdr_bbs = [bbs[i] for i in hdr_idxs]
                hdr_bb = [
                    min(b[0] for b in hdr_bbs),
                    min(b[1] for b in hdr_bbs),
                    max(b[2] for b in hdr_bbs),
                    max(b[3] for b in hdr_bbs),
                ]
                top_tmp, bot_tmp = crops_dir / f"_tmp_h_{idx}.png", crops_dir / f"_tmp_r_{idx}.png"
                _crop_bbox_on_pdf(pdf_path, base_run_dir, p_rec, p_blks, hdr_bb, top_tmp, pad_norm=6, is_table_row=True)
                _crop_bbox_on_pdf(pdf_path, base_run_dir, p_rec, p_blks, row_bb, bot_tmp, pad_norm=8, is_table_row=True)
                _stitch_vertical_pngs(top_tmp, bot_tmp, out_png)
                top_tmp.unlink(missing_ok=True)
                bot_tmp.unlink(missing_ok=True)
            else:
                sel_bbs = [bbs[i] for i in sorted(set(hdr_idxs) | set(win_idxs))]
                union_bb = [
                    min(b[0] for b in sel_bbs),
                    min(b[1] for b in sel_bbs),
                    max(b[2] for b in sel_bbs),
                    max(b[3] for b in sel_bbs),
                ]
                _crop_bbox_on_pdf(
                    pdf_path, base_run_dir, p_rec, p_blks, union_bb, out_png, pad_norm=10, is_table_row=True
                )
            img_paths = [str(out_png)]
            suffix_lines.append(
                f"Upright 450-DPI table band for `{job['block_id']}` ({job['category']}). Emit visible `table_row` blocks with `cells`."
            )
            max_out = 32768
        elif mode == "token_glyph":
            blk = blocks_by_id[job["block_id"]]
            bb = blk.get("bbox") or [0, 0, 1000, 1000]
            if bb == [0, 0, 1000, 1000]:
                continue
            out_png = crops_dir / f"b_{idx:04d}_p{pnum:04d}_{job['block_id']}_tok.png"
            _crop_bbox_on_pdf(
                pdf_path,
                base_run_dir,
                p_rec,
                p_blks,
                bb,
                out_png,
                pad_norm=10,
                is_table_row=(blk.get("type") == "table_row"),
            )
            img_paths = [str(out_png)]
            ftoks = flagged_tokens_for_block(blk, job["reasons"], job["messages"])
            suffix_lines.append(
                f"Inspect block `{job['block_id']}` ({blk.get('type')}). Flagged tokens: {sorted(ftoks)}."
            )
            max_out, meta["flagged_tokens"] = (32768 if blk.get("type") == "table_row" else 8192), ftoks
        elif mode == "apparatus_pair":
            fn_blks = [
                b
                for b in p_blks
                if b.get("type") == "footnote" and (b.get("bbox") or [0, 0, 1000, 1000]) != [0, 0, 1000, 1000]
            ]
            if not fn_blks:
                continue
            fn_bb = [
                0,
                max(0, min(b["bbox"][1] for b in fn_blks) - 20),
                1000,
                min(1000, max(b["bbox"][3] for b in fn_blks) + 20),
            ]
            fn_png = crops_dir / f"b_{idx:04d}_p{pnum:04d}_app_fn.png"
            _crop_bbox_on_pdf(pdf_path, base_run_dir, p_rec, p_blks, fn_bb, fn_png, pad_norm=6)
            img_paths = [str(fn_png)]
            cand_cites = [
                b
                for b in p_blks
                if b.get("type") in FOOTNOTE_CALLOUT_CARRIERS
                and (b.get("bbox") or [0, 0, 1000, 1000]) != [0, 0, 1000, 1000]
            ]
            item_bids = {str(it.get("block_id")) for it in job["items"] if it.get("block_id")}
            cite_targets = [b for b in cand_cites if str(b["block_id"]) in item_bids] or cand_cites
            if cite_targets:
                c_bb = [
                    min(b["bbox"][0] for b in cite_targets),
                    min(b["bbox"][1] for b in cite_targets),
                    max(b["bbox"][2] for b in cite_targets),
                    max(b["bbox"][3] for b in cite_targets),
                ]
                c_png = crops_dir / f"b_{idx:04d}_p{pnum:04d}_app_cite.png"
                c_dpi = 350 if (c_bb[3] - c_bb[1]) > 500 else 450
                _crop_bbox_on_pdf(pdf_path, base_run_dir, p_rec, p_blks, c_bb, c_png, pad_norm=10, dpi=c_dpi)
                img_paths.append(str(c_png))
                meta["citing_blocks"] = cite_targets
                meta["all_cites_covered"] = len(cite_targets) == len(cand_cites)
            suffix_lines.append(
                "Image 1: foot-of-page apparatus band (keep note_label null if unprinted). Image 2 (if present): citing block(s)."
            )
        elif mode == "layout_seam":
            bid = job.get("block_id")
            bb = (
                blocks_by_id[bid].get("bbox") or [0, 0, 1000, 1000]
                if (bid and bid in blocks_by_id)
                else [0, 0, 1000, 1000]
            )
            out_png = crops_dir / f"b_{idx:04d}_p{pnum:04d}_{bid or 'page'}_seam.png"
            _crop_bbox_on_pdf(pdf_path, base_run_dir, p_rec, p_blks, bb, out_png, pad_norm=(35 if bid else 0))
            img_paths = [str(out_png)]
            suffix_lines.append(
                f"Inspect layout seam ({job.get('category')}) around `{bid or 'page'}` with margin context."
            )
            max_out = 16384

        settings: dict[str, Any] = {
            "system_instruction": system_prompt,
            "media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH",
            "thinking_level": thinking_level or "low",
            "max_output_tokens": max_out,
        }
        if service_tier:
            settings["service_tier"] = service_tier
        prepared.append(
            {
                "key": f"crop_{idx:04d}_{mode}_p{pnum:04d}",
                "job": job,
                "meta": meta,
                "request": ProviderRequest(
                    prompt=crop_prompt,
                    schema_name="page_extract_wire",
                    image_paths=img_paths,
                    dynamic_suffix="\n".join(suffix_lines),
                    settings=settings,
                ),
            }
        )
    return prepared

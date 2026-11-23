"""Zero-cost ($0.00) Visual Contact Sheets (`akshara review-sheets`) for Solo-Operator Scan Triage.

Builds numbered, rotation-aware 400-DPI scan crop sheets (`index.html`, `review_sheet.json`, `crops/*.webp`,
and optional `review_sheet.pdf`) across three high-signal review streams:
1. `open_hotspot`               : Unresolved `critical` / `review` items after replaying corrections & `proof_ledger.json`.
2. `rare_character`             : 1-2x book-wide non-ASCII marked letters (`D12`: 71% slip rate on `exam-v1`).
3. `flagged_table_witness_diff` : Embedded OCR witness numeric diffs restricted strictly to flagged tables.
"""

from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image

from akshara.core.atomic import atomic_write_json, atomic_write_text
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.core.tags import render_tagged_to_html
from akshara.extraction.normalize import solve_monotonic_folios
from akshara.proofing.corrections import load_book_corrections, prepare_post_correction_blocks
from akshara.proofing.ledger import (
    compute_page_text_sha256,
    is_human_verified_record,
    is_reread_record,
    load_proof_ledger,
)
from akshara.source.sideways_table import infer_page_crop_plan
from akshara.validation import run_all_validators
from akshara.validation.tables import group_table_blocks

_MULTI_DIGIT_RE = re.compile(r"\b\d[\d,]{2,}\b")
_QUOTED_TOKEN_RE = re.compile(r"'([^']{1,48})'")


def _compute_pdf_witness_numeric_diffs(
    blocks_by_page: dict[int, list[dict[str, Any]]],
    pdf_path: Path | None,
    candidate_pages: set[int],
) -> list[dict[str, Any]]:
    if pdf_path is None or not pdf_path.is_file() or not candidate_pages:
        return []
    import pymupdf as fitz

    findings: list[dict[str, Any]] = []
    with fitz.open(pdf_path) as doc:
        for pnum in sorted(candidate_pages):
            if pnum < 1 or pnum > doc.page_count:
                continue
            wit_text = doc[pnum - 1].get_text("text") or ""
            if len("".join(ch for ch in wit_text if not ch.isspace())) < 60:
                continue
            wit_nums = {m.replace(",", "") for m in _MULTI_DIGIT_RE.findall(wit_text)}
            if not wit_nums:
                continue
            for blk in blocks_by_page.get(pnum, []):
                if blk.get("type") != "table_row":
                    continue
                for raw_num in _MULTI_DIGIT_RE.findall(str(blk.get("plain_text") or "")):
                    norm_num = raw_num.replace(",", "")
                    if norm_num in wit_nums or len(norm_num) < 3:
                        continue
                    close = [
                        w
                        for w in wit_nums
                        if len(w) == len(norm_num) and sum(1 for a, b in zip(w, norm_num) if a != b) == 1
                    ]
                    if close:
                        findings.append(
                            {
                                "page_number": pnum,
                                "block_id": blk["block_id"],
                                "extracted_number": raw_num,
                                "witness_candidates": sorted(close)[:3],
                            }
                        )
    return findings


def _verified_and_confirmed_sets(
    pages: list[dict[str, Any]],
    blocks_by_page: dict[int, list[dict[str, Any]]],
    proof_ledger: dict[str, Any],
    run_id: str | None,
) -> tuple[set[int], set[str]]:
    verified_pages: set[int] = set()
    confirmed_blocks: set[str] = set()
    ledger_pages = proof_ledger.get("pages") or {}
    for p in pages:
        pnum = int(p["page_number"])
        rec = ledger_pages.get(str(pnum))
        if not rec or rec.get("source_page_sha256") != p.get("source_page_sha256"):
            continue
        cur_sha = compute_page_text_sha256(blocks_by_page.get(pnum, []))
        if is_human_verified_record(rec) and rec.get("page_text_sha256") == cur_sha:
            verified_pages.add(pnum)
        elif rec.get("signoff_method") == "machine_reread" and is_reread_record(rec, run_id=run_id):
            rec_sha = str(rec.get("page_text_sha256") or "")
            if rec_sha and rec_sha != cur_sha:
                continue
            for ev in [rec.get("evidence") or {}, *(rec.get("additional_evidence") or [])]:
                confirmed_blocks.update(str(b) for b in (ev.get("confirmed_block_ids") or []))
    return verified_pages, confirmed_blocks


def _resolve_crop_bbox(
    item_cat: str,
    blk: dict[str, Any] | None,
    page_blocks: list[dict[str, Any]],
) -> tuple[list[int], int, int]:
    """Return `(bbox, pad_norm, max_dim)` tailored to block, footnote-band, or full-page inspection."""
    if item_cat in {"footnote_marker_mismatch", "unlabelled_footnote"}:
        fn_boxes = [
            b["bbox"]
            for b in page_blocks
            if b.get("type") == "footnote"
            and isinstance(b.get("bbox"), list)
            and len(b["bbox"]) == 4
            and b["bbox"] != [0, 0, 1000, 1000]
        ]
        if fn_boxes:
            y0 = max(0, min(int(bx[1]) for bx in fn_boxes) - 20)
            y1 = min(1000, max(int(bx[3]) for bx in fn_boxes) + 20)
            return [0, y0, 1000, y1], 6, 2200
    if (
        blk is not None
        and isinstance(blk.get("bbox"), list)
        and len(blk["bbox"]) == 4
        and blk["bbox"] != [0, 0, 1000, 1000]
    ):
        return [int(v) for v in blk["bbox"]], 14, 2200
    return [0, 0, 1000, 1000], 0, 1800


def _batch_crop_pdf_regions(
    pdf_path: Path,
    jobs: list[dict[str, Any]],
    page_records_by_num: dict[int, dict[str, Any]],
    blocks_by_page: dict[int, list[dict[str, Any]]],
    *,
    run_dir: Path,
    dpi: int,
) -> dict[str, str]:
    """Open `pdf_path` once and render all requested 400-DPI WebP crops grouped by page."""
    import pymupdf as fitz

    by_page: dict[int, list[dict[str, Any]]] = {}
    for j in jobs:
        by_page.setdefault(int(j["page_number"]), []).append(j)

    rot_pages: set[int] = set()
    summary_p = run_dir / "run_summary.json"
    if summary_p.is_file():
        try:
            summary = json.loads(summary_p.read_text(encoding="utf-8"))
            rot_pages = {int(p) for p in (summary.get("rotated_sideways_pages") or [])}
        except Exception:
            rot_pages = set()

    rendered: dict[str, str] = {}
    transpose_map = {
        "rotated_cw_90": Image.Transpose.ROTATE_90,
        "rotated_ccw_90": Image.Transpose.ROTATE_270,
        "upside_down": Image.Transpose.ROTATE_180,
    }

    with fitz.open(pdf_path) as doc:
        for pnum, p_jobs in sorted(by_page.items()):
            if pnum < 1 or pnum > doc.page_count:
                continue
            page = doc[pnum - 1]
            rect = page.rect
            p_rec = page_records_by_num.get(pnum) or {"page_number": pnum}
            p_blocks = blocks_by_page.get(pnum) or []
            raw_p = run_dir / "evidence" / "raw_pages" / f"page_{pnum:04d}.json"
            pre_180 = False
            if raw_p.is_file():
                try:
                    raw_obj = json.loads(raw_p.read_text(encoding="utf-8"))
                    pre_180 = bool(
                        isinstance(raw_obj.get("wire"), dict) and raw_obj["wire"].get("prerotated_180_applied")
                    )
                except Exception:
                    pre_180 = False

            coord_frame, post_crop_rot, mirror_x = infer_page_crop_plan(
                page, p_rec, p_blocks, in_rotated_pages=(pnum in rot_pages), prerotated_180=pre_180
            )

            upright_cache: Image.Image | None = None
            for job in p_jobs:
                bx0, by0, bx1, by1 = [int(v) for v in job["bbox"]]
                if mirror_x:
                    bx0, bx1 = 1000 - bx1, 1000 - bx0
                    if job.get("block_type") == "table_row":
                        bx0, bx1 = min(bx0, 160), max(bx1, 950)
                pad = int(job["pad_norm"])
                max_dim = int(job["max_dim"])
                x0 = max(0, bx0 - pad)
                y0 = max(0, by0 - pad)
                x1 = min(1000, bx1 + pad)
                y1 = min(1000, by1 + pad)
                if x1 <= x0 or y1 <= y0:
                    x0, y0, x1, y1 = 0, 0, 1000, 1000

                landscape_on_portrait = (
                    coord_frame == "upright"
                    and not mirror_x
                    and post_crop_rot in {"rotated_cw_90", "rotated_ccw_90"}
                    and rect.width < rect.height
                    and (x1 - x0) > (y1 - y0) * 2.0
                )
                need_full_upright = coord_frame in transpose_map or landscape_on_portrait

                if need_full_upright:
                    if upright_cache is None:
                        rot_key = coord_frame if coord_frame in transpose_map else post_crop_rot
                        zoom = min(dpi / 72.0, 6500.0 / max(1.0, float(rect.width), float(rect.height)))
                        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                        raw_im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                        upright_cache = raw_im.transpose(transpose_map[str(rot_key)])
                    uw, uh = upright_cache.size
                    crop_im = upright_cache.crop(
                        (int(uw * x0 / 1000.0), int(uh * y0 / 1000.0), int(uw * x1 / 1000.0), int(uh * y1 / 1000.0))
                    )
                    if not landscape_on_portrait and post_crop_rot in transpose_map:
                        crop_im = crop_im.transpose(transpose_map[post_crop_rot])
                else:
                    clip = fitz.Rect(
                        rect.x0 + rect.width * (x0 / 1000.0),
                        rect.y0 + rect.height * (y0 / 1000.0),
                        rect.x0 + rect.width * (x1 / 1000.0),
                        rect.y0 + rect.height * (y1 / 1000.0),
                    )
                    zoom = dpi / 72.0
                    max_pts = max(1.0, float(clip.width), float(clip.height))
                    if max_dim > 0 and max_pts * zoom > max_dim:
                        zoom = max_dim / max_pts
                    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, alpha=False)
                    crop_im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                    if post_crop_rot in transpose_map:
                        crop_im = crop_im.transpose(transpose_map[post_crop_rot])

                if max_dim > 0 and max(crop_im.size) > max_dim:
                    scale = max_dim / float(max(crop_im.size))
                    crop_im = crop_im.resize(
                        (max(1, int(round(crop_im.width * scale))), max(1, int(round(crop_im.height * scale)))),
                        Image.Resampling.LANCZOS,
                    )

                out_file: Path = job["out_path"]
                out_file.parent.mkdir(parents=True, exist_ok=True)
                crop_im.save(out_file, format="WEBP", quality=82, method=4)
                rendered[job["item_id"]] = job["rel_crop"]
    return rendered


_UNCLEAR_SPAN_HTML_RE = re.compile(r'<span\s+class=["\']unclear["\'][^>]*>([\s\S]*?)</span>')
_HTML_TAG_SPLIT_RE = re.compile(r"(<[^>]+>)")


def _highlight_snippet_html(tagged_text: str, focus_tokens: list[str]) -> str:
    rendered = render_tagged_to_html(tagged_text)
    rendered = _UNCLEAR_SPAN_HTML_RE.sub(r'<mark class="hl-unclear">\1</mark>', rendered)
    valid_tokens = [t.strip() for t in focus_tokens if t and 0 < len(t.strip()) <= 48]
    if not valid_tokens:
        return rendered
    parts = _HTML_TAG_SPLIT_RE.split(rendered)
    for idx in range(0, len(parts), 2):
        if not parts[idx]:
            continue
        txt = html.unescape(parts[idx])
        changed = False
        for clean in valid_tokens:
            left_b = r"(?<!\w)" if clean[0].isalnum() else ""
            right_b = r"(?!\w)" if clean[-1].isalnum() else ""
            nxt = re.sub(
                rf"{left_b}({re.escape(clean)}){right_b}",
                "\x00HL_S\x00\\1\x00HL_E\x00",
                txt,
                count=3,
            )
            if nxt != txt:
                txt = nxt
                changed = True
        if changed:
            esc_txt = html.escape(txt, quote=False)
            parts[idx] = esc_txt.replace("\x00HL_S\x00", '<mark class="hl-focus">').replace("\x00HL_E\x00", "</mark>")
    return "".join(parts)


def _render_review_pdf_chromium(html_path: Path, cand_pdf: Path) -> bool:
    import os
    import shutil
    import subprocess

    browser_bin = shutil.which("chromium") or shutil.which("google-chrome") or shutil.which("chromium-browser")
    if not browser_bin:
        return False
    # Chromium creates <TMPDIR>/org.chromium.Chromium.XXXXXX/SingletonSocket (<108B sun_path limit).
    env = os.environ.copy()
    if os.name == "posix" and Path("/tmp").is_dir() and len(env.get("TMPDIR", "")) > 50:
        env["TMPDIR"] = "/tmp"
    try:
        subprocess.run(
            [
                browser_bin,
                "--headless",
                "--no-sandbox",
                "--disable-gpu",
                "--disable-background-networking",
                "--no-pdf-header-footer",
                f"--print-to-pdf={cand_pdf}",
                html_path.resolve().as_uri(),
            ],
            env=env,
            timeout=300,
            check=False,
            capture_output=True,
        )
    except Exception:
        return False
    return cand_pdf.is_file() and cand_pdf.stat().st_size > 1000


def build_review_sheets(
    book_id: str,
    run_id: str | None = None,
    *,
    source_pdf_path: str | Path | None = None,
    out_dir: str | Path | None = None,
    dpi: int = 400,
    render_crops: bool = True,
    render_pdf: bool = False,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    """Generate a numbered `$0.00` visual contact sheet for open hotspots, rare characters,
    and flagged-table witness numeric diffs.
    """
    repo = paths or RepoPaths.from_root()
    book = BookConfig.load(book_id, paths=repo)
    eff_run_id = book.resolve_run_id(run_id)
    run_dir = repo.find_run_dir(book_id, eff_run_id)

    ir_path = run_dir / "ir" / "blocks.json"
    if not ir_path.is_file():
        raise FileNotFoundError(f"BlockIR not found at {ir_path}")
    envelope = json.loads(ir_path.read_text(encoding="utf-8"))
    pages = list(envelope.get("pages") or [])
    raw_blocks = list(envelope.get("blocks") or [])

    corrections = load_book_corrections(book_id, paths=repo)
    post_blocks, _ = prepare_post_correction_blocks(
        raw_blocks,
        corrections,
        run_dir=run_dir,
        book_id=book_id,
        pages=pages,
        paths=repo,
    )
    upgraded_blocks = post_blocks

    proof_ledger = load_proof_ledger(book_id, paths=repo)
    strips_path = run_dir / "evidence" / "blind_totals_strips.json"
    blind_findings = (
        list((json.loads(strips_path.read_text(encoding="utf-8")).get("findings") or []))
        if strips_path.is_file()
        else None
    )

    val_env = dict(envelope)
    val_env["blocks"] = post_blocks
    val_report = run_all_validators(
        val_env,
        declared_scripts=book.declared_scripts,
        blind_totals_findings=blind_findings,
        proof_ledger=proof_ledger,
    )

    folios = solve_monotonic_folios(pages)
    pages_by_num = {int(p["page_number"]): p for p in pages}
    blocks_by_page: dict[int, list[dict[str, Any]]] = {}
    blocks_by_id: dict[str, dict[str, Any]] = {}
    for blk in upgraded_blocks:
        pnum = int(blk["page_number"])
        blocks_by_page.setdefault(pnum, []).append(blk)
        blocks_by_id[str(blk["block_id"])] = blk

    verified_pages, confirmed_blocks = _verified_and_confirmed_sets(
        pages, blocks_by_page, proof_ledger, envelope.get("run_id")
    )

    all_val_items = list(val_report.get("items") or [])
    open_hotspots = [it for it in all_val_items if it.get("severity") in {"critical", "review"}]
    rare_items = [
        it
        for it in all_val_items
        if it.get("category") == "rare_character"
        and int(it.get("page_number") or 0) not in verified_pages
        and str(it.get("block_id") or "") not in confirmed_blocks
    ]

    # Identify table_row block_ids belonging to tables with an open `table_*` warning
    flagged_table_pages = {
        int(it["page_number"]) for it in open_hotspots if str(it.get("category") or "").startswith("table_")
    }
    flagged_table_block_ids: set[str] = set()
    flagged_table_group_pages: set[int] = set()
    for t_group in group_table_blocks(upgraded_blocks):
        grp_pages = {int(r["page_number"]) for r in t_group}
        if grp_pages & flagged_table_pages:
            flagged_table_group_pages.update(grp_pages)
            for r in t_group:
                flagged_table_block_ids.add(str(r["block_id"]))

    resolved_pdf = book.resolve_source_pdf_path(source_pdf_path, paths=repo)
    wit_path = run_dir / "evidence" / "witness_numeric_diffs.json"
    if wit_path.is_file():
        raw_wit_diffs = list((json.loads(wit_path.read_text(encoding="utf-8")).get("findings") or []))
    else:
        raw_wit_diffs = _compute_pdf_witness_numeric_diffs(blocks_by_page, resolved_pdf, flagged_table_group_pages)

    table_witness_diffs: list[dict[str, Any]] = []
    seen_wit_keys: set[tuple[int, str, str]] = set()
    for wf in raw_wit_diffs:
        pnum = int(wf.get("page_number") or 0)
        bid = str(wf.get("block_id") or "")
        ext_num = str(wf.get("extracted_number") or "")
        if pnum in verified_pages or bid in confirmed_blocks or bid not in flagged_table_block_ids:
            continue
        blk = blocks_by_id.get(bid)
        if blk is None or ext_num not in str(blk.get("plain_text") or ""):
            continue
        key = (pnum, bid, ext_num)
        if key in seen_wit_keys:
            continue
        seen_wit_keys.add(key)
        table_witness_diffs.append(wf)

    # Assemble unified candidate records ordered by (page_number, reading_order, stream_rank)
    raw_entries: list[dict[str, Any]] = []
    for it in open_hotspots:
        pnum = int(it["page_number"])
        bid = str(it.get("block_id") or "")
        blk = blocks_by_id.get(bid) if bid else None
        msg = str(it.get("message") or "")
        focus = _QUOTED_TOKEN_RE.findall(msg)
        raw_entries.append(
            {
                "stream": "open_hotspot",
                "stream_rank": 0 if it.get("severity") == "critical" else 1,
                "severity": str(it.get("severity") or "review"),
                "category": str(it.get("category") or "review"),
                "page_number": pnum,
                "block_id": bid or None,
                "reading_order": int(blk.get("reading_order") or 0) if blk else 0,
                "message": msg,
                "expected_action": str(it.get("expected_action") or ""),
                "focus_tokens": focus,
            }
        )

    for it in rare_items:
        pnum = int(it["page_number"])
        bid = str(it.get("block_id") or "")
        blk = blocks_by_id.get(bid) if bid else None
        msg = str(it.get("message") or "")
        focus = _QUOTED_TOKEN_RE.findall(msg)
        raw_entries.append(
            {
                "stream": "rare_character",
                "stream_rank": 2,
                "severity": "informational",
                "category": "rare_character",
                "page_number": pnum,
                "block_id": bid or None,
                "reading_order": int(blk.get("reading_order") or 0) if blk else 0,
                "message": msg,
                "expected_action": str(it.get("expected_action") or ""),
                "focus_tokens": focus[-1:] if focus else [],
            }
        )

    for wf in table_witness_diffs:
        pnum = int(wf["page_number"])
        bid = str(wf.get("block_id") or "")
        blk = blocks_by_id.get(bid)
        ext_num = str(wf.get("extracted_number") or "")
        cands = [str(c) for c in (wf.get("witness_candidates") or [])]
        raw_entries.append(
            {
                "stream": "flagged_table_witness_diff",
                "stream_rank": 3,
                "severity": "informational",
                "category": "witness_numeric_diff",
                "page_number": pnum,
                "block_id": bid or None,
                "reading_order": int(blk.get("reading_order") or 0) if blk else 0,
                "message": (
                    f"Extracted '{ext_num}' inside a flagged table differs by 1 digit from OCR witness {cands}."
                ),
                "expected_action": "Compare table numeral against 400-DPI scan crop.",
                "focus_tokens": [ext_num],
            }
        )

    raw_entries.sort(
        key=lambda e: (int(e["page_number"]), int(e["reading_order"]), int(e["stream_rank"]), str(e["category"]))
    )

    target_dir = (
        Path(out_dir)
        if out_dir is not None
        else (repo.workspace_dir / "builds" / "review_sheets" / book.book_id / eff_run_id)
    )
    target_dir.mkdir(parents=True, exist_ok=True)
    crops_dir = target_dir / "crops"

    items_out: list[dict[str, Any]] = []
    crop_jobs: list[dict[str, Any]] = []
    crop_by_region_key: dict[tuple[int, int, int, int, int], str] = {}

    for idx, entry in enumerate(raw_entries, start=1):
        item_id = f"item-{idx:04d}"
        pnum = int(entry["page_number"])
        bid = entry["block_id"]
        blk = blocks_by_id.get(bid) if bid else None
        p_blocks = blocks_by_page.get(pnum, [])
        bbox, pad_norm, max_dim = _resolve_crop_bbox(entry["category"], blk, p_blocks)

        cells_meta: list[dict[str, Any]] | None = None
        if blk is not None:
            tagged_snippet = str(blk.get("tagged_text") or "")
            plain_snippet = str(blk.get("plain_text") or "")
            block_type = str(blk.get("type") or "body")
            if block_type == "table_row" and isinstance(blk.get("cells"), list):
                cells_meta = [
                    {
                        "text": str(c.get("tagged_text") if "tagged_text" in c else c.get("text") or ""),
                        "colspan": int(c.get("colspan", 1)),
                        "rowspan": int(c.get("rowspan", 1)),
                    }
                    for c in blk["cells"]
                ]
                sep = " || " if any("|" in c["text"] for c in cells_meta) else " | "
                tagged_snippet = sep.join(c["text"] for c in cells_meta)
        elif entry["category"] in {"footnote_marker_mismatch", "unlabelled_footnote"}:
            fn_txts = [str(b.get("tagged_text") or "") for b in p_blocks if b.get("type") == "footnote"]
            tagged_snippet = "\n".join(fn_txts)
            plain_snippet = "\n".join(str(b.get("plain_text") or "") for b in p_blocks if b.get("type") == "footnote")
            block_type = "footnote"
        else:
            tagged_snippet = "\n".join(
                str(b.get("tagged_text") or "") for b in p_blocks if b.get("type") not in {"scanner_residue", "noise"}
            )[:900]
            plain_snippet = "\n".join(
                str(b.get("plain_text") or "") for b in p_blocks if b.get("type") not in {"scanner_residue", "noise"}
            )[:900]
            block_type = "page"

        reg_key = (pnum, bbox[0], bbox[1], bbox[2], bbox[3])
        rel_crop = crop_by_region_key.get(reg_key)
        if rel_crop is None and render_crops and resolved_pdf is not None and resolved_pdf.is_file():
            rel_crop = f"crops/{item_id}.webp"
            crop_by_region_key[reg_key] = rel_crop
            crop_jobs.append(
                {
                    "item_id": item_id,
                    "page_number": pnum,
                    "bbox": bbox,
                    "block_type": block_type,
                    "pad_norm": pad_norm,
                    "max_dim": max_dim,
                    "out_path": crops_dir / f"{item_id}.webp",
                    "rel_crop": rel_crop,
                }
            )

        ia_leaf_url = (
            f"https://archive.org/details/{book.archive_id}/page/n{max(0, pnum - 1)}/mode/1up"
            if book.archive_id
            else ""
        )
        items_out.append(
            {
                "number": idx,
                "item_id": item_id,
                "stream": entry["stream"],
                "severity": entry["severity"],
                "category": entry["category"],
                "page_number": pnum,
                "printed_folio": folios.get(pnum, str(pnum)),
                "block_id": bid,
                "block_type": block_type,
                "cells": cells_meta,
                "bbox": bbox,
                "crop_path": rel_crop,
                "archive_leaf_url": ia_leaf_url,
                "message": entry["message"],
                "expected_action": entry["expected_action"],
                "focus_tokens": entry["focus_tokens"],
                "tagged_text": tagged_snippet,
                "plain_text": plain_snippet,
            }
        )

    rendered_crops = 0
    if crop_jobs and resolved_pdf is not None and resolved_pdf.is_file():
        done_map = _batch_crop_pdf_regions(
            resolved_pdf, crop_jobs, pages_by_num, blocks_by_page, run_dir=run_dir, dpi=dpi
        )
        rendered_crops = len(done_map)
        valid_crops = set(done_map.values())
        for rec_item in items_out:
            if rec_item["crop_path"] and rec_item["crop_path"] not in valid_crops:
                rec_item["crop_path"] = None

    manifest = {
        "version": "review-sheet-v1",
        "book_id": book.book_id,
        "title": book.title,
        "run_id": eff_run_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dpi": dpi,
        "source_pdf_present": bool(resolved_pdf and resolved_pdf.is_file()),
        "counts": {
            "total_items": len(items_out),
            "open_hotspots": sum(1 for x in items_out if x["stream"] == "open_hotspot"),
            "rare_characters": sum(1 for x in items_out if x["stream"] == "rare_character"),
            "flagged_table_witness_diffs": sum(1 for x in items_out if x["stream"] == "flagged_table_witness_diff"),
            "total_raw_witness_diffs_on_disk": len(raw_wit_diffs),
            "crops_rendered": rendered_crops,
        },
        "items": items_out,
    }

    html_doc = _render_review_sheet_html(book, manifest)
    html_path = atomic_write_text(target_dir / "index.html", html_doc)
    json_path = atomic_write_json(target_dir / "review_sheet.json", manifest)

    pdf_out_path: str | None = None
    if render_pdf:
        cand_pdf = target_dir / "review_sheet.pdf"
        if _render_review_pdf_chromium(html_path, cand_pdf):
            pdf_out_path = str(cand_pdf)

    return {
        "book_id": book.book_id,
        "run_id": eff_run_id,
        "out_dir": str(target_dir),
        "html_path": str(html_path),
        "json_path": str(json_path),
        "pdf_path": pdf_out_path,
        "counts": manifest["counts"],
    }


def _render_review_sheet_html(book: BookConfig, manifest: dict[str, Any]) -> str:
    counts = manifest["counts"]
    cards_html: list[str] = []
    for it in manifest["items"]:
        num_str = f"#{it['number']:03d}"
        stream = it["stream"]
        stream_label = {
            "open_hotspot": "Open Hotspot",
            "rare_character": "Rare Character",
            "flagged_table_witness_diff": "Table Witness Diff",
        }.get(stream, stream)
        crop_html = (
            f'<button type="button" class="crop-btn" data-src="{html.escape(it["crop_path"])}" '
            f'data-caption="{num_str} · Leaf {it["page_number"]} (p. {html.escape(str(it["printed_folio"]))})">'
            f'<img src="{html.escape(it["crop_path"])}" loading="lazy" alt="Scan crop {num_str}"></button>'
            if it.get("crop_path")
            else '<div class="crop-missing">Local source PDF unavailable — open Internet Archive scan leaf.</div>'
        )
        ia_link = (
            f'<a class="meta-link" href="{html.escape(it["archive_leaf_url"])}" target="_blank" rel="noopener">'
            f"Archive Scan ↗</a>"
            if it.get("archive_leaf_url")
            else ""
        )
        hl_html = _highlight_snippet_html(it["tagged_text"], it["focus_tokens"])
        bid_attr = html.escape(str(it["block_id"] or ""))
        btype_attr = html.escape(str(it["block_type"] or "body"))
        cells_hidden = (
            f'<input type="hidden" class="orig-cells" value="{html.escape(json.dumps(it["cells"]))}">'
            if it.get("cells") is not None
            else ""
        )
        cards_html.append(
            f'<article class="sheet-card" id="{it["item_id"]}" data-stream="{stream}" '
            f'data-page="{it["page_number"]}" data-block="{bid_attr}" data-btype="{btype_attr}">'
            f'<header class="card-head">'
            f'<span class="item-num">{num_str}</span>'
            f'<span class="pill pill-{stream}">{html.escape(stream_label)}</span>'
            f'<span class="pill pill-cat">{html.escape(it["category"])}</span>'
            f'<span class="leaf-meta">Leaf <strong>{it["page_number"]}</strong> · p. {html.escape(str(it["printed_folio"]))}'
            f"{(' · <code>' + bid_attr + '</code>') if bid_attr else ''}</span>"
            f'<span class="spacer"></span>{ia_link}'
            f"</header>"
            f'<p class="item-msg">{html.escape(it["message"])}</p>'
            f'<div class="card-grid">'
            f'<div class="scan-pane">{crop_html}</div>'
            f'<div class="text-pane">'
            f'<div class="rendered-text">{hl_html}</div>'
            f'<details class="triage-drawer"><summary>Triage / Propose Edit</summary>'
            f'<textarea class="edit-box" rows="4">{html.escape(it["tagged_text"])}</textarea>'
            f'<input type="hidden" class="orig-plain" value="{html.escape(it["plain_text"][:240])}">'
            f'<input type="hidden" class="orig-tagged" value="{html.escape(it["tagged_text"])}">'
            f"{cells_hidden}"
            f'<div class="triage-actions">'
            f'<button type="button" class="act-btn act-confirm" '
            f"{'disabled' if not bid_attr else ''}>Confirm Printer Ink (D30)</button>"
            f'<button type="button" class="act-btn act-correct" '
            f"{'disabled' if not bid_attr else ''}>Queue Correction</button>"
            f'<span class="decision-badge"></span>'
            f"</div></details>"
            f"</div></div></article>"
        )

    empty_banner = (
        '<div class="clean-slate">Zero open hotspots, rare-character outliers, or flagged-table witness diffs remain.</div>'
        if not cards_html
        else ""
    )

    meta_json = json.dumps({"book_id": manifest["book_id"], "run_id": manifest["run_id"]}).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Review Sheet — {html.escape(book.title)} ({html.escape(manifest["book_id"])})</title>
<style>
:root {{
  --bg: #FAF7F1; --paper: #FFFFFF; --ink: #1A1816; --muted: #665E54;
  --rule: rgba(26, 24, 22, 0.14); --accent: #7C2D12; --amber: rgba(217, 119, 6, 0.24);
  --Unclear: rgba(185, 28, 28, 0.18);
}}
@media (prefers-color-scheme: dark) {{
  :root {{
    --bg: #141311; --paper: #1D1B18; --ink: #EDE8DF; --muted: #A69D90;
    --rule: rgba(237, 232, 223, 0.15); --accent: #EA8C55; --amber: rgba(245, 158, 11, 0.30);
    --Unclear: rgba(239, 68, 68, 0.28);
  }}
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0; background: var(--bg); color: var(--ink);
  font-family: "Newsreader", "Source Serif 4", Georgia, serif; line-height: 1.55;
  font-variant-numeric: tabular-nums;
}}
.masthead {{
  position: sticky; top: 0; z-index: 10; background: var(--bg);
  border-bottom: 1px solid var(--rule); padding: 0.9rem 1.5rem;
  display: flex; flex-wrap: wrap; gap: 0.85rem; align-items: center;
}}
.masthead h1 {{ font-size: 1.15rem; margin: 0; font-weight: 600; }}
.sub-meta {{ font-size: 0.88rem; color: var(--muted); font-family: system-ui, sans-serif; }}
.filters, .exports {{ display: flex; gap: 0.4rem; flex-wrap: wrap; font-family: system-ui, sans-serif; }}
.exports {{ margin-left: auto; align-items: center; }}
button, .filter-btn {{
  font: inherit; font-size: 0.8rem; padding: 0.32rem 0.68rem; border-radius: 4px;
  border: 1px solid var(--rule); background: var(--paper); color: var(--ink); cursor: pointer;
}}
.filter-btn.active {{ background: var(--ink); color: var(--bg); border-color: var(--ink); }}
.container {{ max-width: 1260px; margin: 1.25rem auto 3rem; padding: 0 1.25rem; display: grid; gap: 1rem; }}
.sheet-card {{
  background: var(--paper); border: 1px solid var(--rule); border-radius: 6px; padding: 0.9rem 1.1rem;
}}
.sheet-card.is-focused {{ outline: 2px solid var(--accent); }}
.card-head {{
  display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: center;
  font-family: system-ui, sans-serif; font-size: 0.8rem; border-bottom: 1px solid var(--rule); padding-bottom: 0.5rem;
}}
.item-num {{ font-weight: 700; color: var(--accent); }}
.pill {{ padding: 0.12rem 0.48rem; border-radius: 3px; border: 1px solid var(--rule); }}
.pill-open_hotspot {{ border-color: var(--accent); color: var(--accent); font-weight: 600; }}
.leaf-meta, .meta-link {{ color: var(--muted); text-decoration: none; }}
.spacer {{ flex: 1; }}
.item-msg {{ margin: 0.55rem 0; font-family: system-ui, sans-serif; font-size: 0.86rem; color: var(--muted); }}
.card-grid {{ display: grid; grid-template-columns: 1.2fr 1fr; gap: 1rem; align-items: start; }}
@media (max-width: 860px) {{ .card-grid {{ grid-template-columns: 1fr; }} }}
.crop-btn {{ display: block; width: 100%; padding: 0; border: 1px solid var(--rule); background: #fff; overflow: hidden; }}
.crop-btn img {{ display: block; width: 100%; height: auto; }}
.crop-missing {{ padding: 1rem; font-size: 0.85rem; color: var(--muted); border: 1px dashed var(--rule); }}
.rendered-text {{ white-space: pre-wrap; font-size: 1.02rem; padding: 0.55rem 0.7rem; border-left: 2px solid var(--rule); }}
.sc {{ font-variant: small-caps; letter-spacing: 0.03em; }}
mark.hl-focus {{ background: var(--amber); color: inherit; padding: 0 0.15em; border-radius: 2px; }}
mark.hl-unclear {{ background: var(--Unclear); color: inherit; border-bottom: 1px dashed var(--accent); }}
.triage-drawer {{ margin-top: 0.6rem; font-family: system-ui, sans-serif; font-size: 0.8rem; }}
.edit-box {{ width: 100%; margin-top: 0.45rem; font-family: ui-monospace, monospace; font-size: 0.82rem; padding: 0.45rem; background: var(--bg); color: var(--ink); border: 1px solid var(--rule); }}
.triage-actions {{ display: flex; gap: 0.45rem; align-items: center; margin-top: 0.4rem; }}
.decision-badge {{ color: var(--accent); font-weight: 600; }}
.clean-slate {{ padding: 2rem; text-align: center; border: 1px solid var(--rule); background: var(--paper); }}
dialog#zoom-modal {{ max-width: 95vw; max-height: 92vh; border: 1px solid var(--rule); border-radius: 6px; padding: 0.75rem; background: var(--paper); color: var(--ink); }}
dialog#zoom-modal::backdrop {{ background: rgba(15, 14, 12, 0.72); backdrop-filter: blur(3px); }}
dialog#zoom-modal img {{ max-width: 90vw; max-height: 82vh; display: block; background: #fff; }}
@media print {{ .masthead .filters, .masthead .exports, .triage-drawer {{ display: none; }} .sheet-card {{ break-inside: avoid; }} }}
</style>
</head>
<body>
<header class="masthead">
  <div>
    <h1>{html.escape(book.title)}</h1>
    <div class="sub-meta"><code>{html.escape(manifest["book_id"])}</code> · run <code>{html.escape(manifest["run_id"])}</code> · {counts["total_items"]} items ({counts["flagged_table_witness_diffs"]}/{counts["total_raw_witness_diffs_on_disk"]} witness diffs on flagged tables)</div>
  </div>
  <div class="filters">
    <button type="button" class="filter-btn active" data-filter="all">All ({counts["total_items"]})</button>
    <button type="button" class="filter-btn" data-filter="open_hotspot">Hotspots ({counts["open_hotspots"]})</button>
    <button type="button" class="filter-btn" data-filter="rare_character">Rare Chars ({counts["rare_characters"]})</button>
    <button type="button" class="filter-btn" data-filter="flagged_table_witness_diff">Table Diffs ({counts["flagged_table_witness_diffs"]})</button>
  </div>
  <div class="exports">
    <input type="text" id="reviewer-handle" placeholder="reviewer handle" value="visual-audit" style="font-size:0.8rem;padding:0.28rem 0.5rem;border:1px solid var(--rule);background:var(--paper);color:var(--ink);width:8.5rem;">
    <button type="button" id="btn-export-checks">Export scan_checks (0)</button>
    <button type="button" id="btn-export-corrs">Export corrections (0)</button>
  </div>
</header>
<main class="container">
{empty_banner}
{"".join(cards_html)}
</main>
<dialog id="zoom-modal">
  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.4rem;font-family:system-ui,sans-serif;font-size:0.85rem;">
    <span id="zoom-caption"></span>
    <button type="button" id="zoom-close">Close (Esc)</button>
  </div>
  <img id="zoom-img" src="" alt="Zoomed scan crop">
</dialog>
<script>
(() => {{
  const META = {meta_json};
  const scanChecks = new Map();
  const corrections = new Map();
  const cards = Array.from(document.querySelectorAll('.sheet-card'));
  let focusIdx = -1;

  const updateCounts = () => {{
    document.getElementById('btn-export-checks').textContent = `Export scan_checks (${{scanChecks.size}})`;
    document.getElementById('btn-export-corrs').textContent = `Export corrections (${{corrections.size}})`;
  }};

  document.querySelectorAll('.filter-btn').forEach(btn => {{
    btn.addEventListener('click', () => {{
      document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      const f = btn.dataset.filter;
      cards.forEach(c => {{ c.hidden = (f !== 'all' && c.dataset.stream !== f); }});
    }});
  }});

  const modal = document.getElementById('zoom-modal');
  document.querySelectorAll('.crop-btn').forEach(btn => {{
    btn.addEventListener('click', () => {{
      document.getElementById('zoom-img').src = btn.dataset.src;
      document.getElementById('zoom-caption').textContent = btn.dataset.caption;
      modal.showModal();
    }});
  }});
  document.getElementById('zoom-close').addEventListener('click', () => modal.close());
  modal.addEventListener('click', e => {{ if (e.target === modal) modal.close(); }});

  const syncBlockState = (bid, msg, editedVal) => {{
    cards.forEach(c => {{
      if (c.dataset.block === bid) {{
        c.querySelector('.decision-badge').textContent = msg;
        if (editedVal !== undefined) c.querySelector('.edit-box').value = editedVal;
      }}
    }});
  }};

  cards.forEach(card => {{
    const bid = card.dataset.block;
    const btype = card.dataset.btype;
    const pnum = Number(card.dataset.page);
    const box = card.querySelector('.edit-box');
    const anchor = card.querySelector('.orig-plain').value;
    const cellsInput = card.querySelector('.orig-cells');
    const origCells = cellsInput ? JSON.parse(cellsInput.value) : null;
    card.querySelector('.act-confirm')?.addEventListener('click', () => {{
      if (!bid) return;
      corrections.delete(bid);
      scanChecks.set(bid, {{ page_number: pnum, block_id: bid, verdict: 'printed_as_read', note: 'Verified on 400-DPI review sheet crop.' }});
      syncBlockState(bid, '✓ Marked printed_as_read');
      updateCounts();
    }});
    card.querySelector('.act-correct')?.addEventListener('click', () => {{
      if (!bid) return;
      scanChecks.delete(bid);
      const stamp = new Date().toISOString().replace(/[-:]/g, '').replace(/\\.\\d+Z$/, 'Z');
      if (btype === 'table_row') {{
        const delim = box.value.includes('||') ? '||' : '|';
        const parts = box.value.split(delim).map(s => s.trim());
        const replCells = (origCells && origCells.length === parts.length)
          ? origCells.map((oc, idx) => ({{ text: parts[idx], colspan: oc.colspan || 1, rowspan: oc.rowspan || 1 }}))
          : parts.map(t => ({{ text: t, colspan: 1, rowspan: 1 }}));
        corrections.set(bid, {{
          correction_id: `${{META.book_id}}-${{bid}}-rev-${{stamp}}`,
          page_number: pnum,
          block_id_hint: bid,
          anchor_text: anchor,
          op: 'set_cells',
          replacement_cells: replCells,
          note: 'Corrected table cells from 400-DPI review sheet crop.'
        }});
        syncBlockState(bid, '✎ Queued set_cells', box.value);
      }} else {{
        corrections.set(bid, {{
          correction_id: `${{META.book_id}}-${{bid}}-rev-${{stamp}}`,
          page_number: pnum,
          block_id_hint: bid,
          anchor_text: anchor,
          op: 'set_text',
          replacement_tagged_text: box.value,
          note: 'Corrected from 400-DPI review sheet crop.'
        }});
        syncBlockState(bid, '✎ Queued set_text', box.value);
      }}
      updateCounts();
    }});
  }});

  const downloadJson = (filename, obj) => {{
    const blob = new Blob([JSON.stringify(obj, null, 2) + '\\n'], {{ type: 'application/json' }});
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    a.click();
  }};

  document.getElementById('btn-export-checks').addEventListener('click', () => {{
    if (!scanChecks.size) return;
    const stamp = new Date().toISOString().replace(/[-:]/g, '').replace(/\\.\\d+Z$/, 'Z');
    const rev = document.getElementById('reviewer-handle').value.trim() || 'visual-audit';
    downloadJson(`review-sheet-${{stamp}}.json`, {{
      book_id: META.book_id,
      base_run_id: META.run_id,
      check_id: `review-sheet-${{stamp}}`,
      reviewer: rev,
      checked_at: new Date().toISOString(),
      checks: Array.from(scanChecks.values())
    }});
  }});

  document.getElementById('btn-export-corrs').addEventListener('click', () => {{
    if (!corrections.size) return;
    const rev = document.getElementById('reviewer-handle').value.trim() || 'visual-audit';
    const now = new Date().toISOString();
    downloadJson('review_corrections.json', {{
      version: 'correction-v2',
      book_id: META.book_id,
      corrections: Array.from(corrections.values()).map(c => ({{ ...c, reviewer: rev, created_at: now }}))
    }});
  }});

  document.addEventListener('keydown', e => {{
    if (['TEXTAREA', 'INPUT'].includes(document.activeElement?.tagName)) return;
    const visible = cards.filter(c => !c.hidden);
    if (!visible.length) return;
    if (e.key === 'j' || e.key === 'k') {{
      focusIdx = Math.max(0, Math.min(visible.length - 1, focusIdx + (e.key === 'j' ? 1 : -1)));
      cards.forEach(c => c.classList.remove('is-focused'));
      visible[focusIdx].classList.add('is-focused');
      visible[focusIdx].scrollIntoView({{ behavior: 'smooth', block: 'center' }});
    }}
  }});
}})();
</script>
</body>
</html>
"""

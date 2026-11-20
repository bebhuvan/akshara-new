"""High-End Editorial + Modern Digital Art Static Distributed Proofreading Studio.

Generates a zero-database, zero-server-ops static proofing bundle (`library/<collection>/<book_id>/proofing/`)
for both the solo operator's 10-minute hotspot triage AND community distributed proofreaders on `akshara.ink`:
- Architectural split-pane folio desk (rag-paper, sumi-ink, brass hairlines, glassmorphic command bar &
  native `<dialog>` submission sheet with `overscroll-behavior: contain`, organic SVG seal — zero generic SaaS cards)
- Canonical **`BookAST`-driven Assembled Reading View** (`AGENTS.md` Rule 3) + toggleable **Block Diagnostics View**
- **Lazy Per-Page Shards** (`pages/pNNNN.json` + `file://`-compatible `pages/pNNNN.js` fallback) keeping initial shell `<60 KB`
- **Zero-Storage Internet Archive Scan Streaming** (`archive.org/download/{archive_id}/page/n{p-1}_w1400.jpg`) with optional local WebP fallback
- **`colspan`/`rowspan`-Preserving Structured Table Cell Editor** + **IAST & Hunterian Diacritic Bar**
- **1-Click "Page Matches Scan"** verification + **Cloudflare Worker PR Relay** + GitHub Issue & JSON fallbacks
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from PIL import Image

from akshara.core.atomic import atomic_write_json, atomic_write_text
from akshara.core.config import BookConfig, CollectionConfig
from akshara.core.paths import RepoPaths
from akshara.proofing.corrections import (
    compute_page_text_sha256,
    load_proof_ledger,
)
from akshara.source.pdf_ingest import export_scans_webp

DIACRITIC_PALETTE = [
    "ā",
    "ī",
    "ū",
    "ṛ",
    "ṝ",
    "ḷ",
    "ḹ",
    "ṭ",
    "ḍ",
    "ṇ",
    "ś",
    "ṣ",
    "ṃ",
    "ṁ",
    "ḿ",
    "m̐",
    "ḥ",
    "ṅ",
    "ñ",
    "Ā",
    "Ī",
    "Ū",
    "Ṛ",
    "Ṭ",
    "Ḍ",
    "Ṇ",
    "Ś",
    "Ṣ",
    "Ṅ",
    "Ñ",
    "ẓ",
    "ż",
    "ẕ",
    "ġ",
    "ḫ",
    "ḳ",
    "ḏ",
    "ṯ",
    "ṡ",
    "ʿ",
    "ʾ",
    "á",
    "í",
    "ú",
    "â",
    "î",
    "û",
    "Á",
    "Í",
    "Ú",
    "ſ",
    "£",
    "₹",
    "½",
    "¼",
    "¾",
    "†",
    "‡",
    "§",
    "‖",
    "¶",
    "—",
    "–",
]


def build_static_proofing_site(
    book_id: str,
    run_id: str | None = None,
    *,
    source_pdf_path: str | Path | None = None,
    pr_relay_url: str = "",
    github_repo: str = "akshara-archive/akshara-library",
    export_webp_scans: bool | None = None,
    promote_experiment: bool = False,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    """Build static distributed proofreading bundle under `library/<collection>/<book_id>/proofing/`
    (or `workspace/builds/previews/<book_id>/<run_id>/proofing/` for experiment/partial runs).
    """
    repo = paths or RepoPaths.from_root()
    book = BookConfig.load(book_id, paths=repo)
    resolved_run_id = book.resolve_run_id(run_id)
    collection = CollectionConfig.load(book.collection, paths=repo)
    run_dir, run_kind = repo.resolve_run_dir_with_kind(book_id, resolved_run_id)

    blocks_path = run_dir / "ir" / "blocks.json"
    if not blocks_path.is_file():
        raise FileNotFoundError(f"BlockIR not found at {blocks_path}")
    envelope = json.loads(blocks_path.read_text(encoding="utf-8"))
    is_partial_pages = len(envelope.get("pages") or []) < int(envelope.get("page_count") or 1)
    is_preview = (run_kind == "experiment" or is_partial_pages) and not promote_experiment

    cont_path = run_dir / "ir" / "continuation_decisions.json"
    continuation_decisions = json.loads(cont_path.read_text(encoding="utf-8")) if cont_path.is_file() else {}

    strips_path = run_dir / "evidence" / "blind_totals_strips.json"
    blind_findings = (
        json.loads(strips_path.read_text(encoding="utf-8")).get("findings", []) if strips_path.is_file() else []
    )

    # Compile canonical BookAST once so Assembled Reading View, folios, and hotspots match all published formats (AGENTS.md Rule 3)
    from akshara.compiler.book_ast import build_book_ast
    from akshara.compiler.reports import generate_edition_reports
    from akshara.rubric import score_edition_rubric

    ast_doc = build_book_ast(
        book,
        envelope,
        continuation_decisions=continuation_decisions,
        blind_totals_findings=blind_findings,
        run_dir=run_dir,
        paths=repo,
    )
    rubric_report = score_edition_rubric(ast_doc)

    edition_base = (
        repo.preview_edition_dir(book.book_id, resolved_run_id)
        if is_preview
        else repo.edition_dir(collection.slug, book.book_id)
    )
    out_dir = edition_base / "proofing"
    reports_info = generate_edition_reports(
        book=book,
        envelope=envelope,
        ast_doc=ast_doc,
        rubric_report=rubric_report,
        run_dir=run_dir,
        out_dir=out_dir,
    )
    pages_dir = out_dir / "pages"
    scans_dir = out_dir / "scans"
    pages_dir.mkdir(parents=True, exist_ok=True)

    # Default to zero-storage Internet Archive streaming when `book.archive_id` is configured
    should_bundle_webp = (not bool(book.archive_id)) if export_webp_scans is None else bool(export_webp_scans)

    available_scans: dict[int, str] = {}
    resolved_pdf = book.resolve_source_pdf_path(source_pdf_path, paths=repo)
    if should_bundle_webp:
        if resolved_pdf and resolved_pdf.is_file():
            exported = export_scans_webp(resolved_pdf, scans_dir, dpi=140, quality=76)
            available_scans = {pnum: f"scans/{p.name}" for pnum, p in exported.items()}
        else:
            render_src = run_dir / "evidence" / "renders"
            if not render_src.is_dir():
                render_src = run_dir / "renders"
            if render_src.is_dir():
                scans_dir.mkdir(parents=True, exist_ok=True)
                for png in sorted(render_src.glob("page_*.png")):
                    try:
                        pnum = int(png.stem.split("_")[1])
                        webp_out = scans_dir / f"page_{pnum:04d}.webp"
                        if not webp_out.is_file():
                            with Image.open(png) as im:
                                im.convert("RGB").save(webp_out, format="WEBP", quality=76, method=4)
                        available_scans[pnum] = f"scans/{webp_out.name}"
                    except Exception:
                        continue
    elif scans_dir.is_dir():
        for webp_existing in sorted(scans_dir.glob("page_*.webp")):
            try:
                pnum = int(webp_existing.stem.split("_")[1])
                available_scans[pnum] = f"scans/{webp_existing.name}"
            except Exception:
                continue

    # Replay book corrections identically to BookAST for Block Diagnostics View & page_text_sha256 parity
    from akshara.proofing.corrections import load_book_corrections, prepare_post_correction_blocks

    corrections = load_book_corrections(book_id, paths=repo)
    corrected_blocks, _ = prepare_post_correction_blocks(
        envelope.get("blocks", []),
        corrections,
        run_dir=run_dir,
        book_id=book_id,
        pages=envelope.get("pages", []),
        paths=repo,
    )
    blocks_by_page: dict[int, list[dict[str, Any]]] = {}
    for blk in corrected_blocks:
        blocks_by_page.setdefault(int(blk["page_number"]), []).append(blk)

    # Index BookAST nodes & footnotes per page for Assembled Reading View
    assembled_by_page, footnotes_by_page, folio_by_page = _index_book_ast_by_page(ast_doc)

    # Index validator hotspots from BookAST quality_summary
    issues_by_page: dict[int, list[dict[str, Any]]] = {}
    hotspots: list[dict[str, Any]] = []
    review_items = (ast_doc.get("quality_summary") or {}).get("review_items") or []
    for item in review_items:
        pnum = int(item.get("page_number") or 1)
        code = str(item.get("category") or item.get("code") or "review")
        normalized_item = {**item, "code": code}
        issues_by_page.setdefault(pnum, []).append(normalized_item)
        hotspots.append(
            {
                "page_number": pnum,
                "block_id": item.get("block_id"),
                "severity": item.get("severity", "review"),
                "code": code,
                "message": item.get("message", ""),
            }
        )

    severity_rank = {"critical": 0, "review": 1, "informational": 2}
    hotspots.sort(key=lambda h: (severity_rank.get(h["severity"], 3), h["page_number"]))
    actionable_hotspots = [h for h in hotspots if h.get("severity") in {"critical", "review"}]
    informational_hotspots = [h for h in hotspots if h.get("severity") not in {"critical", "review"}]

    proof_ledger = load_proof_ledger(book_id, paths=repo)
    ledger_pages = proof_ledger.get("pages") or {}
    pages_index: list[dict[str, Any]] = []

    for p_rec in envelope.get("pages", []):
        pnum = int(p_rec["page_number"])
        p_blocks = blocks_by_page.get(pnum, [])
        compact_blocks = [
            {
                "id": b["block_id"],
                "t": b["type"],
                "ro": b["reading_order"],
                "bbox": b.get("bbox", [0, 0, 1000, 1000]),
                "txt": b.get("tagged_text", ""),
                "plain": b.get("plain_text", ""),
                "lbl": b.get("note_label"),
                "role": b.get("table_role"),
                "cells": b.get("cells"),
            }
            for b in p_blocks
        ]
        proof_entry = ledger_pages.get(str(pnum))
        is_fresh_entry = bool(
            proof_entry
            and proof_entry.get("status") in {"verified", "p1_proofed"}
            and proof_entry.get("source_page_sha256") == p_rec.get("source_page_sha256", "")
            and (
                not proof_entry.get("page_text_sha256")
                or proof_entry.get("page_text_sha256") == compute_page_text_sha256(p_blocks)
            )
        )
        proof_status = str(proof_entry.get("status")) if is_fresh_entry and proof_entry else "unproofed"
        is_fresh_proof = proof_status == "verified"

        ia_url = (
            f"https://archive.org/download/{book.archive_id}/page/n{max(0, pnum - 1)}_w1400.jpg"
            if book.archive_id
            else None
        )
        local_url = available_scans.get(pnum)
        primary_scan = local_url or ia_url
        fallback_scan = ia_url if (local_url and ia_url) else None

        raw_printed_folio = folio_by_page.get(pnum) or p_rec.get("printed_folio")
        has_printed_folio = bool(raw_printed_folio) and str(p_rec.get("status") or "ok") != "blank_preflight"
        folio_str = str(raw_printed_folio) if has_printed_folio else str(pnum)
        p_issues = issues_by_page.get(pnum, [])
        actionable_p_issues = [i for i in p_issues if i.get("severity", "review") in {"critical", "review"}]

        shard_payload = {
            "p": pnum,
            "folio": folio_str,
            "has_printed_folio": has_printed_folio,
            "status": p_rec.get("status", "ok"),
            "issues": p_issues,
            "assembled": assembled_by_page.get(pnum, []),
            "footnotes": footnotes_by_page.get(pnum, []),
            "blocks": compact_blocks,
        }
        atomic_write_json(pages_dir / f"p{pnum:04d}.json", shard_payload)
        shard_js = (
            "window.__AKSHARA_PAGES = window.__AKSHARA_PAGES || {};\n"
            f"window.__AKSHARA_PAGES[{pnum}] = " + json.dumps(shard_payload, ensure_ascii=False) + ";\n"
        )
        atomic_write_text(pages_dir / f"p{pnum:04d}.js", shard_js)

        pages_index.append(
            {
                "p": pnum,
                "folio": folio_str,
                "has_printed_folio": has_printed_folio,
                "status": p_rec.get("status", "ok"),
                "sha": p_rec.get("source_page_sha256", ""),
                "scan": primary_scan,
                "fallback_scan": fallback_scan,
                "verified": is_fresh_proof,
                "proof_status": proof_status,
                "reviewer": proof_entry.get("reviewer") if is_fresh_entry and proof_entry else None,
                "p1_reviewer": proof_entry.get("p1_reviewer") if is_fresh_entry and proof_entry else None,
                "issue_count": len(p_issues),
                "actionable_issue_count": len(actionable_p_issues),
            }
        )

    studio_data = {
        "book_id": book.book_id,
        "run_id": resolved_run_id,
        "title": book.title,
        "subtitle": book.subtitle,
        "authors": book.authors,
        "publication_year": book.publication_year,
        "collection": collection.title,
        "archive_id": book.archive_id,
        "pr_relay_url": pr_relay_url,
        "github_repo": github_repo,
        "diacritics": DIACRITIC_PALETTE,
        "hotspots": hotspots,
        "actionable_hotspots": actionable_hotspots,
        "informational_hotspots": informational_hotspots,
        "briefing": reports_info["briefing_payload"],
        "pages": pages_index,
    }

    data_js = "window.AKSHARA_PROOF_DATA = " + json.dumps(studio_data, ensure_ascii=False) + ";\n"
    atomic_write_text(out_dir / "proofing_data.js", data_js)
    atomic_write_text(out_dir / "styles.css", _PROOFING_CSS)
    atomic_write_text(out_dir / "app.js", _PROOFING_JS)
    atomic_write_text(
        out_dir / "index.html",
        _build_proofing_html(book, collection, len(pages_index), len(actionable_hotspots)),
    )

    manifest = {
        "book_id": book.book_id,
        "run_id": resolved_run_id,
        "run_kind": run_kind,
        "is_preview": is_preview,
        "proofing_index": str(out_dir / "index.html"),
        "proofing_briefing": reports_info["proofing_briefing"],
        "page_count": len(pages_index),
        "hotspot_count": len(hotspots),
        "scans_bundled": len(available_scans),
        "scan_streaming_mode": "internet_archive" if (book.archive_id and not available_scans) else "local_webp",
    }
    atomic_write_json(out_dir / "proofing_manifest.json", manifest)
    return manifest


def _split_tagged_by_folio_turns(tagged_text: str, start_p: int) -> dict[int, str]:
    """Split a multi-page stitched `tagged_text` on `[[FOLIO:p:fol]]` / `[[FNFOLIO:p:fol]]` markers so
    each spanned leaf displays its own portion (or the full node if unsplit).
    """
    import re

    parts = re.split(r"(\[\[(?:FN)?FOLIO:(\d+):([^\]]+)\]\])", tagged_text or "")
    if len(parts) <= 1:
        return {start_p: tagged_text or ""}
    by_p: dict[int, str] = {start_p: parts[0].rstrip()}
    idx = 1
    while idx + 3 < len(parts):
        full_marker = parts[idx]
        target_p = int(parts[idx + 1])
        seg_txt = parts[idx + 3].lstrip()
        by_p[target_p] = f"{full_marker} {seg_txt}".strip()
        idx += 4
    return by_p


def _index_book_ast_by_page(
    ast_doc: dict[str, Any],
) -> tuple[dict[int, list[dict[str, Any]]], dict[int, list[dict[str, Any]]], dict[int, str]]:
    """Project canonical `BookAST` sections, nodes, and footnotes onto 1-based physical pages for Assembled Reading View."""
    assembled: dict[int, list[dict[str, Any]]] = {}
    footnotes: dict[int, list[dict[str, Any]]] = {}
    folio_by_page: dict[int, str] = {}

    for sec in ast_doc.get("sections", []):
        sec_title = sec.get("title", "")
        for fn in sec.get("footnotes", []):
            pnum = int(fn.get("page_number") or sec.get("start_page") or 1)
            end_p = int(fn.get("end_page") or pnum)
            src_ids = [str(x) for x in (fn.get("source_block_ids") or fn.get("block_ids") or []) if x]
            marker_str = str(fn.get("label") or fn.get("marker") or "")
            raw_fn_txt = str(fn.get("tagged_text") or "")
            seg_by_p = _split_tagged_by_folio_turns(raw_fn_txt, pnum) if end_p > pnum else {pnum: raw_fn_txt}
            for target_p in range(pnum, end_p + 1):
                p_bid = next(
                    (bid for bid in src_ids if bid.startswith(f"p{target_p:04d}-")),
                    src_ids[0] if src_ids else None,
                )
                footnotes.setdefault(target_p, []).append(
                    {
                        "note_id": fn.get("note_id"),
                        "marker": marker_str if target_p == pnum else f"{marker_str} (cont.)",
                        "txt": seg_by_p.get(target_p, raw_fn_txt),
                        "block_id": p_bid,
                    }
                )

        for node in sec.get("nodes", []):
            kind = node.get("kind")
            if kind == "page_anchor":
                p = int(node.get("page_number") or 0)
                if p > 0 and node.get("printed_folio"):
                    folio_by_page[p] = str(node["printed_folio"])
                continue

            if kind == "missing_page_banner":
                p = int(node.get("page_number") or 1)
                if node.get("printed_folio"):
                    folio_by_page[p] = str(node["printed_folio"])
                assembled.setdefault(p, []).append(
                    {
                        "kind": "missing_page_banner",
                        "txt": node.get("message", ""),
                        "block_id": None,
                    }
                )
                continue

            if kind == "table":
                start_p = int(node.get("start_page") or 1)
                end_p = int(node.get("end_page") or start_p)
                for target_p in range(start_p, end_p + 1):
                    # Include header rows on every spanned page plus body rows belonging to target_p (or all rows if stitched spread)
                    p_body = [
                        r for r in (node.get("body_rows") or []) if int(r.get("page_number") or start_p) == target_p
                    ]
                    if not p_body and target_p == start_p:
                        p_body = list(node.get("body_rows") or [])
                    if not p_body and target_p != start_p:
                        continue
                    assembled.setdefault(target_p, []).append(
                        {
                            "kind": "table",
                            "section": sec_title,
                            "caption": node.get("caption"),
                            "header_rows": node.get("header_rows") or [],
                            "body_rows": p_body,
                        }
                    )
                continue

            if kind in {"paragraph", "blockquote", "imprint", "list_item"}:
                start_p = int(node.get("start_page") or node.get("page_number") or 1)
                end_p = int(node.get("end_page") or start_p)
                src_ids = [
                    str(x)
                    for x in (
                        node.get("block_ids")
                        or node.get("source_block_ids")
                        or ([node["block_id"]] if node.get("block_id") else [])
                    )
                    if x
                ]
                raw_txt = str(node.get("tagged_text") or "")
                seg_by_p = _split_tagged_by_folio_turns(raw_txt, start_p) if end_p > start_p else {start_p: raw_txt}
                for target_p in range(start_p, end_p + 1):
                    p_bid = next(
                        (bid for bid in src_ids if bid.startswith(f"p{target_p:04d}-")),
                        src_ids[0] if src_ids else None,
                    )
                    p_margins = [
                        {
                            "block_id": m.get("block_id"),
                            "role": m.get("role", "gloss"),
                            "txt": m.get("tagged_text", ""),
                        }
                        for m in (node.get("margin_notes") or [])
                        if (
                            str(m.get("block_id") or "").startswith(f"p{target_p:04d}-")
                            or (target_p == start_p and not str(m.get("block_id") or "").startswith("p"))
                        )
                    ]
                    assembled.setdefault(target_p, []).append(
                        {
                            "kind": kind if kind in {"blockquote", "list_item"} else "paragraph",
                            "section": sec_title,
                            "txt": seg_by_p.get(target_p, raw_txt),
                            "block_id": p_bid,
                            "margins": p_margins,
                        }
                    )
                continue

            p = int(node.get("page_number") or sec.get("start_page") or 1)
            assembled.setdefault(p, []).append(
                {
                    "kind": kind or "paragraph",
                    "section": sec_title,
                    "level": node.get("level"),
                    "txt": node.get("tagged_text")
                    or node.get("caption_tagged")
                    or node.get("placeholder_label")
                    or node.get("alt_text")
                    or "",
                    "block_id": node.get("block_id"),
                    "margins": [
                        {
                            "block_id": m.get("block_id"),
                            "role": m.get("role", "gloss"),
                            "txt": m.get("tagged_text", ""),
                        }
                        for m in (node.get("margin_notes") or [])
                    ],
                }
            )

    return assembled, footnotes, folio_by_page


def _build_proofing_html(
    book: BookConfig,
    collection: CollectionConfig,
    page_count: int,
    hotspot_count: int,
) -> str:
    title_esc = html.escape(book.title)
    authors_esc = html.escape(", ".join(book.authors) if book.authors else "Historical Edition")
    coll_esc = html.escape(collection.title)
    year_str = str(book.publication_year) if book.publication_year else "Public Domain"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Proofing Desk — {title_esc} | Akshara</title>
  <link rel="stylesheet" href="styles.css" />
</head>
<body>
  <header class="command-bar">
    <div class="brand-lockup">
      <svg class="colophon-mark" viewBox="0 0 36 36" aria-hidden="true">
        <circle cx="18" cy="18" r="16.5" fill="none" stroke="currentColor" stroke-width="1"/>
        <path d="M18 5 C23 12, 27 17, 18 31 C9 17, 13 12, 18 5 Z" fill="none" stroke="currentColor" stroke-width="1.1"/>
        <circle cx="18" cy="18" r="3" fill="currentColor"/>
      </svg>
      <div>
        <div class="kicker">
          <a href="../../index.html" style="color:inherit;text-decoration:none;">← {coll_esc}</a>
          · <a href="../web/index.html" style="color:inherit;text-decoration:underline;">Read Web Edition</a>
          · Distributed Proofreading Desk
        </div>
        <h1 class="book-title">{title_esc} <span class="book-meta">({authors_esc}, {year_str})</span></h1>
      </div>
    </div>

    <div class="desk-controls">
      <div class="nav-cluster" role="group" aria-label="Page navigation">
        <button id="btn-prev" class="ghost-btn" type="button" title="Previous page (Alt+Left)">← Prev</button>
        <label class="page-jump-label" for="page-select">Leaf</label>
        <select id="page-select" aria-label="Select leaf"></select>
        <span class="leaf-total">/ {page_count}</span>
        <button id="btn-next" class="ghost-btn" type="button" title="Next page (Alt+Right)">Next →</button>
      </div>

      <div class="mode-switch" role="group" aria-label="View mode">
        <button id="mode-reading" class="mode-btn is-active" type="button">Assembled Reading</button>
        <button id="mode-blocks" class="mode-btn" type="button">Block Diagnostics</button>
      </div>

      <button id="btn-briefing" class="ghost-btn" type="button" style="border:1px solid var(--brass-rule);">Field Guide &amp; Missions</button>

      <button id="btn-hotspots" class="hotspot-pill" type="button" title="Jump through hotspots (Alt+H)">
        Needs A Pair of Eyes <span id="hotspot-badge" class="count-chip">{hotspot_count}</span>
      </button>

      <button id="btn-verify-page" class="verify-btn" type="button" title="Cycle Round 1 (P1) / Round 2 (P2) scan sign-off (Alt+V)">✓ Page Matches Scan</button>
      <button id="btn-open-submit" class="submit-btn" type="button">Submit Proposal (<span id="staged-count">0</span>)</button>
    </div>
  </header>

  <aside id="hotspot-drawer" class="hotspot-drawer" hidden>
    <div class="drawer-head">
      <div>
        <span class="kicker">Deterministic Triage Queue</span>
        <h2>Needs A Pair of Eyes</h2>
      </div>
      <button id="btn-close-hotspots" class="ghost-btn" type="button">Close ✕</button>
    </div>
    <p class="drawer-note">
      Pages flagged by Akshara's 2D table arithmetic, 450-DPI Blind Totals Strip witness, footnote parity,
      or orthographic drift validators. Resolving these elevates the whole edition fastest.
    </p>
    <div id="hotspot-list" class="hotspot-list"></div>
  </aside>

  <main class="architectural-desk">
    <section class="facsimile-pane" aria-label="Archival source scan">
      <div class="pane-toolbar">
        <span id="scan-caption" class="pane-label">Source Facsimile</span>
        <div class="zoom-controls">
          <button id="zoom-out" class="ghost-btn" type="button" aria-label="Zoom out">−</button>
          <span id="zoom-readout" class="zoom-label">100%</span>
          <button id="zoom-in" class="ghost-btn" type="button" aria-label="Zoom in">+</button>
          <button id="zoom-reset" class="ghost-btn" type="button">Reset</button>
        </div>
      </div>
      <div id="scan-stage" class="scan-stage"></div>
    </section>

    <section class="transcription-pane" aria-label="Editable transcription">
      <div class="pane-toolbar">
        <span id="folio-status" class="pane-label">Transcription</span>
        <span class="pane-hint">Click any passage or table row to proofread against the scan</span>
      </div>
      <div id="page-issues-banner" class="issues-strip" hidden></div>
      <article id="reading-surface" class="reading-surface"></article>
    </section>
  </main>

  <dialog id="editor-dialog" class="glass-dialog" closedby="any" aria-labelledby="edit-dialog-title">
    <form id="editor-form" method="dialog">
      <div class="dialog-head">
        <div>
          <span id="edit-block-meta" class="kicker">Block Proofing</span>
          <h2 id="edit-dialog-title" class="dialog-title">Amend Transcription Against Scan</h2>
        </div>
        <button id="btn-cancel-edit" class="ghost-btn" type="button">Cancel ✕</button>
      </div>

      <div class="editor-grid">
        <label class="field-label" for="edit-block-type">Structural Role</label>
        <select id="edit-block-type" class="arch-select">
          <option value="body">body (Prose paragraph)</option>
          <option value="heading">heading (Chapter / Section title)</option>
          <option value="footnote">footnote (Apparatus note)</option>
          <option value="margin_note">margin_note (Shoulder / Locus note)</option>
          <option value="table_row">table_row (Structured 2D cells)</option>
          <option value="list_item">list_item (Enumerated / Bullet item)</option>
          <option value="verse">verse (Poetic stanza)</option>
          <option value="epigraph">epigraph (Motto / Quotation)</option>
          <option value="blockquote">blockquote</option>
          <option value="toc_entry">toc_entry (Printed TOC line)</option>
          <option value="index_entry">index_entry (Back-of-book index line)</option>
          <option value="caption">caption</option>
          <option value="scanner_residue">scanner_residue (Suppress library stamp/noise)</option>
        </select>

        <div class="toolbar-row">
          <span class="field-label">Inline Semantic Tags:</span>
          <div class="tag-bar">
            <button type="button" class="chip-btn" data-wrap="i">&lt;i&gt;Italic&lt;/i&gt;</button>
            <button type="button" class="chip-btn" data-wrap="sc">&lt;sc&gt;Small Caps&lt;/sc&gt;</button>
            <button type="button" class="chip-btn" data-wrap="sup">&lt;sup&gt;Callout&lt;/sup&gt;</button>
            <button type="button" class="chip-btn" data-wrap="unclear">&lt;unclear&gt;Illegible&lt;/unclear&gt;</button>
          </div>
        </div>

        <div class="toolbar-row">
          <span class="field-label">IAST &amp; Hunterian Diacritics:</span>
          <div id="diacritic-bar" class="diacritic-bar"></div>
        </div>

        <div id="cells-editor-wrap" class="cells-editor-wrap" hidden>
          <span class="field-label">Structured Table Row Cells (`colspan` &amp; `rowspan` preserved)</span>
          <div id="cells-editor-grid" class="cells-editor-grid"></div>
        </div>

        <div id="text-editor-wrap">
          <label class="field-label" for="edit-textarea">Exact Tagged Text (preserve historical spelling &amp; punctuation)</label>
          <textarea id="edit-textarea" rows="7" spellcheck="false"></textarea>
        </div>
      </div>

      <div class="dialog-actions">
        <button id="btn-drop-residue" class="danger-link" type="button">Mark as Library / Scanner Stamp</button>
        <div class="action-right">
          <button id="btn-save-block" class="submit-btn" type="submit">Stage Amendment</button>
        </div>
      </div>
    </form>
  </dialog>

  <dialog id="submit-dialog" class="glass-dialog" closedby="any" aria-labelledby="submit-dialog-title">
    <div class="dialog-head">
      <div>
        <span class="kicker">Anchor-Matched Correction Ledger</span>
        <h2 id="submit-dialog-title" class="dialog-title">Contribute Proofreading Proposal</h2>
      </div>
      <button id="btn-close-submit" class="ghost-btn" type="button">Close ✕</button>
    </div>
    <p class="drawer-note">
      Every amendment stores a resilient text anchor + leaf SHA-256 so your work survives future model re-extractions.
    </p>
    <div class="editor-grid">
      <label class="field-label" for="reviewer-handle">Your Name or GitHub Handle (for archival credit)</label>
      <input id="reviewer-handle" class="arch-input" type="text" placeholder="e.g. @reader or anonymous" />
      <label class="field-label" for="proposal-preview">Proposal Payload (`correction-v2`)</label>
      <textarea id="proposal-preview" rows="8" readonly></textarea>
      <div id="relay-status" class="relay-status" hidden></div>
    </div>
    <div class="dialog-actions">
      <button id="btn-download-json" class="ghost-btn" type="button">Download Proposal JSON (`akshara intake`)</button>
      <div class="action-right">
        <a id="link-github-issue" class="ghost-btn" target="_blank" rel="noopener">Open GitHub Issue Fallback ↗</a>
        <button id="btn-send-pr" class="submit-btn" type="button">1-Click Submit Pull Request</button>
      </div>
    </div>
  </dialog>

  <dialog id="briefing-dialog" class="glass-dialog" closedby="any" aria-labelledby="briefing-dialog-title">
    <div class="dialog-head">
      <div>
        <span class="kicker">Community Verification Dossier</span>
        <h2 id="briefing-dialog-title" class="dialog-title">Proofreader’s Field Guide &amp; 4 Missions</h2>
      </div>
      <button id="btn-close-briefing" class="ghost-btn" type="button">Close ✕</button>
    </div>
    <p class="drawer-note">
      Pick a mission matched to your interest — click any item to jump straight to that leaf’s source scan.
    </p>
    <div id="briefing-body" class="hotspot-list" style="max-height:62vh;overflow-y:auto;"></div>
  </dialog>

  <script src="proofing_data.js"></script>
  <script src="app.js"></script>
</body>
</html>
"""


_PROOFING_CSS = """/* High-End Editorial + Modern Digital Art Studio (Zero SaaS Clichés) */
:root {
  --paper: #f5f1e8;
  --paper-deep: #ece5d5;
  --ink: #161412;
  --ink-muted: #575046;
  --oxblood: #7d2224;
  --oxblood-soft: rgba(125, 34, 36, 0.09);
  --brass-rule: rgba(22, 20, 18, 0.15);
  --verdigris: #245243;
  --glass-bg: rgba(245, 241, 232, 0.82);
  --serif: "Source Serif 4", "Iowan Old Style", "Palatino Linotype", Georgia, serif;
  --mono: "JetBrains Mono", "SFMono-Regular", Consolas, monospace;
}

* { box-sizing: border-box; }

html, body {
  margin: 0;
  padding: 0;
  height: 100%;
  background: var(--paper);
  color: var(--ink);
  font-family: var(--serif);
  -webkit-font-smoothing: antialiased;
}

/* Glassmorphic Top Command Bar */
.command-bar {
  position: sticky;
  top: 0;
  z-index: 30;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
  padding: 0.75rem 1.5rem;
  background: var(--glass-bg);
  backdrop-filter: blur(18px) saturate(140%);
  border-bottom: 1px solid var(--brass-rule);
}

.brand-lockup {
  display: flex;
  align-items: center;
  gap: 0.85rem;
}

.colophon-mark {
  width: 32px;
  height: 32px;
  color: var(--oxblood);
  flex-shrink: 0;
}

.kicker {
  display: block;
  font-size: 0.68rem;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--oxblood);
  font-weight: 600;
}

.book-title {
  margin: 0.1rem 0 0;
  font-size: 1.02rem;
  font-weight: 600;
  letter-spacing: -0.01em;
}

.book-meta {
  font-weight: 400;
  color: var(--ink-muted);
  font-size: 0.9rem;
}

.desk-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.6rem;
}

.nav-cluster, .mode-switch {
  display: inline-flex;
  align-items: center;
  border: 1px solid var(--brass-rule);
  background: rgba(255, 255, 255, 0.35);
}

.page-jump-label, .leaf-total {
  font-size: 0.78rem;
  color: var(--ink-muted);
  padding: 0 0.35rem;
  font-variant-numeric: tabular-nums;
}

#page-select, .arch-select, .arch-input {
  appearance: none;
  border: none;
  background: transparent;
  font-family: var(--serif);
  font-size: 0.86rem;
  color: var(--ink);
  padding: 0.36rem 0.5rem;
  font-variant-numeric: tabular-nums;
}

.arch-select, .arch-input {
  border: 1px solid var(--brass-rule);
  background: rgba(255, 255, 255, 0.5);
  width: 100%;
  padding: 0.5rem 0.65rem;
}

button, a.ghost-btn {
  font-family: var(--serif);
  font-size: 0.82rem;
  cursor: pointer;
  text-decoration: none;
  transition: background 140ms ease, color 140ms ease;
}

.ghost-btn, .mode-btn {
  border: none;
  background: transparent;
  color: var(--ink);
  padding: 0.42rem 0.72rem;
}

.ghost-btn:hover, .mode-btn:hover {
  background: rgba(22, 20, 18, 0.06);
}

.mode-btn.is-active {
  background: var(--ink);
  color: var(--paper);
}

.hotspot-pill {
  border: 1px solid var(--oxblood);
  background: var(--oxblood-soft);
  color: var(--oxblood);
  padding: 0.4rem 0.78rem;
  font-weight: 600;
}

.count-chip {
  display: inline-block;
  margin-left: 0.3rem;
  padding: 0.05rem 0.38rem;
  background: var(--oxblood);
  color: var(--paper);
  font-size: 0.72rem;
  font-variant-numeric: tabular-nums;
}

.verify-btn {
  border: 1px solid var(--verdigris);
  background: transparent;
  color: var(--verdigris);
  padding: 0.42rem 0.78rem;
  font-weight: 600;
}

.verify-btn.is-p1 {
  background: rgba(36, 82, 67, 0.14);
  color: var(--verdigris);
}

.verify-btn.is-verified {
  background: var(--verdigris);
  color: var(--paper);
}

.submit-btn {
  border: 1px solid var(--ink);
  background: var(--ink);
  color: var(--paper);
  padding: 0.44rem 0.9rem;
  font-weight: 600;
}

/* Architectural Split-Pane Desk */
.architectural-desk {
  display: grid;
  grid-template-columns: minmax(360px, 46vw) 1fr;
  height: calc(100vh - 63px);
}

@media (max-width: 960px) {
  .architectural-desk {
    grid-template-columns: 1fr;
    height: auto;
  }
}

.facsimile-pane {
  display: flex;
  flex-direction: column;
  border-right: 1px solid var(--brass-rule);
  background: #e6dfd0;
  overflow: hidden;
}

.transcription-pane {
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: var(--paper);
}

.pane-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0.48rem 1.25rem;
  border-bottom: 1px solid var(--brass-rule);
  font-size: 0.76rem;
  letter-spacing: 0.05em;
  text-transform: uppercase;
  color: var(--ink-muted);
}

.pane-hint {
  text-transform: none;
  letter-spacing: 0;
  font-style: italic;
}

.scan-stage {
  flex: 1;
  overflow: auto;
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding: 1.5rem;
}

.scan-canvas-wrap {
  position: relative;
  display: inline-block;
  max-width: 100%;
  transform-origin: top center;
  transition: transform 120ms ease;
}

.scan-img {
  display: block;
  max-width: 100%;
  height: auto;
  box-shadow: 0 18px 44px rgba(22, 20, 18, 0.18);
}

.scan-bbox-highlight {
  position: absolute;
  pointer-events: none;
  border: 2px solid var(--oxblood);
  background: rgba(125, 34, 36, 0.13);
  box-shadow: 0 0 0 1px rgba(245, 241, 232, 0.85);
  transition: left 110ms ease, top 110ms ease, width 110ms ease, height 110ms ease;
}

.scan-placeholder {
  max-width: 440px;
  padding: 2.5rem 2rem;
  border: 1px solid var(--brass-rule);
  background: var(--paper);
  text-align: center;
  color: var(--ink-muted);
}

/* Editorial Transcription Surface */
.issues-strip {
  padding: 0.65rem 1.75rem;
  background: var(--oxblood-soft);
  border-bottom: 1px solid rgba(125, 34, 36, 0.25);
  font-size: 0.86rem;
}

.issue-line {
  margin: 0.2rem 0;
  color: var(--oxblood);
}

.reading-surface {
  flex: 1;
  overflow-y: auto;
  padding: 2.25rem clamp(1.5rem, 4vw, 4.25rem) 5rem;
  max-width: 84ch;
  line-height: 1.74;
  font-size: 1.07rem;
}

.proof-block {
  position: relative;
  padding: 0.28rem 0.5rem;
  margin: 0 -0.5rem 0.65rem;
  border-left: 2px solid transparent;
  cursor: pointer;
  transition: background 120ms ease, border-color 120ms ease;
}

.proof-block:hover {
  background: rgba(22, 20, 18, 0.045);
  border-left-color: var(--ink-muted);
}

.proof-block.is-edited {
  background: rgba(36, 82, 67, 0.08);
  border-left-color: var(--verdigris);
}

.proof-block.has-hotspot {
  background: var(--oxblood-soft);
  border-left-color: var(--oxblood);
}

.proof-heading {
  font-size: 1.35rem;
  font-weight: 600;
  letter-spacing: 0.01em;
  margin-top: 1.15rem;
}

.proof-blockquote {
  padding-left: 1.25rem;
  border-left: 2px solid var(--brass-rule);
  font-size: 0.98rem;
}

.proof-epigraph {
  padding-left: 1.4rem;
  border-left: 2px solid var(--brass-rule);
  font-style: italic;
  font-size: 0.96rem;
}

.proof-list-item {
  padding-left: 1.5rem;
}
.proof-list-item::before {
  content: "• ";
  color: var(--oxblood);
  font-weight: 700;
}

.proof-index-entry {
  padding-left: 1.6rem;
  text-indent: -1.1rem;
  font-size: 0.96rem;
}

.proof-margin-chip {
  display: inline-block;
  font-size: 0.8rem;
  line-height: 1.35;
  padding: 0.14rem 0.45rem;
  margin: 0 0.35rem 0.3rem 0;
  border-left: 2px solid var(--oxblood);
  background: rgba(125, 34, 36, 0.06);
  color: var(--ink-muted);
  cursor: pointer;
}

.proof-footnote-zone {
  margin-top: 2rem;
  padding-top: 0.85rem;
  border-top: 1px solid var(--brass-rule);
}

.proof-footnote {
  font-size: 0.91rem;
  color: var(--ink-muted);
}

.missing-banner {
  padding: 0.85rem 1rem;
  border: 1px solid var(--oxblood);
  background: var(--oxblood-soft);
  color: var(--oxblood);
  font-weight: 600;
  margin-bottom: 1rem;
}

/* Responsive Semantic Ledger Table (modern-web-guidance) */
.table-wrapper {
  overflow: auto;
  max-inline-size: 100%;
  max-block-size: min(560px, 76vh);
  container-type: inline-size;
  margin: 1rem 0 1.4rem;
  border-top: 1.5px solid var(--ink);
  border-bottom: 1.5px solid var(--ink);
}

.editorial-table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  font-size: 0.88rem;
  font-variant-numeric: tabular-nums;
}

.editorial-table caption {
  text-align: left;
  font-style: italic;
  padding: 0.45rem 0.5rem;
  color: var(--ink-muted);
}

.editorial-table thead {
  position: sticky;
  inset-block-start: 0;
  z-index: 2;
  background: var(--paper-deep);
}

.editorial-table th,
.editorial-table td {
  padding: 0.36rem 0.55rem;
  border-bottom: 1px solid var(--brass-rule);
  vertical-align: bottom;
  text-align: left;
}

.editorial-table tr.is-clickable-row {
  cursor: pointer;
}

.editorial-table tr.is-clickable-row:hover td,
.editorial-table tr.is-clickable-row:hover th {
  background: rgba(22, 20, 18, 0.055);
}

.editorial-table tr.is-edited td,
.editorial-table tr.is-edited th {
  background: rgba(36, 82, 67, 0.10);
}

.editorial-table tr.has-hotspot td,
.editorial-table tr.has-hotspot th {
  background: var(--oxblood-soft);
}

.editorial-table tr.role-total td {
  border-top: 1px solid var(--ink);
  font-weight: 600;
}

.folio-turn {
  font-family: var(--mono);
  font-size: 0.72rem;
  color: var(--oxblood);
  margin: 0 0.22rem;
}

.note-ref {
  color: var(--oxblood);
  font-weight: 600;
}

.proof-paratext {
  font-size: 0.78rem;
  color: var(--ink-muted);
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

.diag-meta {
  display: block;
  font-family: var(--mono);
  font-size: 0.7rem;
  color: var(--oxblood);
  margin-bottom: 0.2rem;
}

.sc { font-variant: small-caps; letter-spacing: 0.04em; }
.unclear-span {
  border-bottom: 1.5px dashed var(--oxblood);
  background: rgba(125, 34, 36, 0.1);
  padding: 0 0.15rem;
}

/* Hotspot Slide-Over Drawer */
.hotspot-drawer {
  position: fixed;
  top: 63px;
  right: 0;
  bottom: 0;
  width: min(460px, 94vw);
  z-index: 40;
  background: var(--glass-bg);
  backdrop-filter: blur(22px);
  border-left: 1px solid var(--brass-rule);
  padding: 1.5rem;
  overflow-y: auto;
  box-shadow: -18px 0 45px rgba(22, 20, 18, 0.14);
}

.drawer-head, .dialog-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 1rem;
  border-bottom: 1px solid var(--brass-rule);
  padding-bottom: 0.75rem;
}

.drawer-head h2, .dialog-title {
  margin: 0.15rem 0 0;
  font-size: 1.2rem;
}

.drawer-note {
  font-size: 0.88rem;
  color: var(--ink-muted);
  line-height: 1.55;
}

.hotspot-item {
  display: block;
  width: 100%;
  text-align: left;
  padding: 0.75rem 0.6rem;
  border: none;
  border-bottom: 1px solid var(--brass-rule);
  background: transparent;
}

.hotspot-item:hover {
  background: var(--oxblood-soft);
}

/* Native <dialog> Glassmorphic Modal with Mandatory Scroll Containment */
.glass-dialog {
  width: min(760px, 94vw);
  max-height: 90vh;
  overflow-y: auto;
  border: 1px solid var(--brass-rule);
  background: var(--paper);
  color: var(--ink);
  padding: 1.6rem;
  box-shadow: 0 28px 80px rgba(22, 20, 18, 0.32);
}

dialog:modal {
  overscroll-behavior: contain;
}

dialog::backdrop {
  background: rgba(22, 20, 18, 0.45);
  backdrop-filter: blur(6px);
  overflow: hidden;
  overscroll-behavior: contain;
}

.editor-grid {
  display: flex;
  flex-direction: column;
  gap: 0.7rem;
  margin-top: 1rem;
}

.field-label {
  font-size: 0.75rem;
  text-transform: uppercase;
  letter-spacing: 0.09em;
  color: var(--ink-muted);
}

.tag-bar, .diacritic-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 0.28rem;
}

.chip-btn {
  border: 1px solid var(--brass-rule);
  background: rgba(255, 255, 255, 0.55);
  padding: 0.22rem 0.48rem;
  font-size: 0.82rem;
}

.chip-btn:hover {
  background: var(--ink);
  color: var(--paper);
}

.cells-editor-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
  gap: 0.5rem;
  margin-top: 0.35rem;
}

.cell-field {
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
}

.cell-span-badge {
  font-family: var(--mono);
  font-size: 0.68rem;
  color: var(--ink-muted);
}

.cell-input, textarea {
  width: 100%;
  font-family: var(--mono);
  font-size: 0.86rem;
  line-height: 1.5;
  padding: 0.55rem 0.65rem;
  border: 1px solid var(--brass-rule);
  background: #fbf9f4;
  color: var(--ink);
}

.dialog-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 1.2rem;
  padding-top: 0.85rem;
  border-top: 1px solid var(--brass-rule);
}

.action-right {
  display: flex;
  gap: 0.6rem;
}

.danger-link {
  border: none;
  background: transparent;
  color: var(--oxblood);
  text-decoration: underline;
  padding: 0.3rem 0;
}

.relay-status {
  padding: 0.6rem 0.8rem;
  border: 1px solid var(--brass-rule);
  background: var(--paper-deep);
  font-size: 0.85rem;
}
"""


_PROOFING_JS = """(function () {
  const DATA = window.AKSHARA_PROOF_DATA || { pages: [], hotspots: [], diacritics: [] };
  const STORAGE_KEY = "akshara_proof_v2_" + (DATA.book_id || "book");
  window.__AKSHARA_PAGES = window.__AKSHARA_PAGES || {};

  let state = {
    pageIdx: 0,
    viewMode: "reading",
    zoom: 1.0,
    activeBlockId: null,
    activeShard: null,
    focusedInput: null,
    hotspotCursor: -1,
    pendingHotspotBlockId: null,
    corrections: {},
    verifiedPages: {}
  };

  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
    if (saved && typeof saved === "object") {
      state.corrections = saved.corrections || {};
      state.verifiedPages = saved.verifiedPages || {};
    }
  } catch (_) {}

  function persist() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({
        corrections: state.corrections,
        verifiedPages: state.verifiedPages
      }));
    } catch (_) {}
    updateStagedCount();
  }

  const pageSelect = document.getElementById("page-select");
  const scanStage = document.getElementById("scan-stage");
  const readingSurface = document.getElementById("reading-surface");
  const issuesBanner = document.getElementById("page-issues-banner");
  const editorDialog = document.getElementById("editor-dialog");
  const submitDialog = document.getElementById("submit-dialog");
  const editTextarea = document.getElementById("edit-textarea");
  const editBlockType = document.getElementById("edit-block-type");
  const cellsWrap = document.getElementById("cells-editor-wrap");
  const cellsGrid = document.getElementById("cells-editor-grid");
  const textWrap = document.getElementById("text-editor-wrap");

  function pad4(n) {
    return String(n).padStart(4, "0");
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderTaggedInline(tagged) {
    let safe = escapeHtml(tagged);
    // Expand BookAST [[FOLIO:p:f]], [[FNFOLIO:p:f]], and [[NOTE:id:occ:marker]] placeholders cleanly
    safe = safe
      .replace(/\\[\\[(?:FN)?FOLIO:(\\d+):([^\\]]+)\\]\\]/g, '<span class="folio-turn">[p. $2]</span>')
      .replace(/\\[\\[NOTE:([^:\\]]+)(?::\\d+)?:([^\\]]+)\\]\\]/g, '<sup class="note-ref">$2</sup>')
      .replace(/&lt;i&gt;([\\s\\S]*?)&lt;\\/i&gt;/g, "<em>$1</em>")
      .replace(/&lt;b&gt;([\\s\\S]*?)&lt;\\/b&gt;/g, "<strong>$1</strong>")
      .replace(/&lt;sc&gt;([\\s\\S]*?)&lt;\\/sc&gt;/g, '<span class="sc">$1</span>')
      .replace(/&lt;sup&gt;([\\s\\S]*?)&lt;\\/sup&gt;/g, "<sup>$1</sup>")
      .replace(/&lt;sub&gt;([\\s\\S]*?)&lt;\\/sub&gt;/g, "<sub>$1</sub>")
      .replace(/&lt;unclear&gt;([\\s\\S]*?)&lt;\\/unclear&gt;/g, '<span class="unclear-span" title="Unclear ink — verify against scan">$1</span>')
      .replace(/\\n/g, "<br/>");
    return safe;
  }

  async function loadPageShard(pnum) {
    if (window.__AKSHARA_PAGES[pnum]) return window.__AKSHARA_PAGES[pnum];
    const jsonUrl = "pages/p" + pad4(pnum) + ".json";
    try {
      const resp = await fetch(jsonUrl);
      if (resp.ok) {
        const data = await resp.json();
        window.__AKSHARA_PAGES[pnum] = data;
        return data;
      }
    } catch (_) {}
    // Offline `file://` fallback via dynamic script shard
    return new Promise((resolve) => {
      const s = document.createElement("script");
      s.src = "pages/p" + pad4(pnum) + ".js";
      s.onload = () => resolve(window.__AKSHARA_PAGES[pnum] || { p: pnum, blocks: [], assembled: [], footnotes: [], issues: [] });
      s.onerror = () => resolve({ p: pnum, blocks: [], assembled: [], footnotes: [], issues: [] });
      document.head.appendChild(s);
    });
  }

  function effectivePageProofStatus(pg) {
    if (!pg) return "unproofed";
    const staged = state.verifiedPages[pg.p];
    if (staged && staged.status) return staged.status;
    if (staged) return "verified";
    return pg.proof_status || (pg.verified ? "verified" : "unproofed");
  }

  function formatPageOptionText(pg) {
    const pStatus = effectivePageProofStatus(pg);
    let badge = "";
    if (pg.actionable_issue_count) badge += " ⚑";
    else if (pg.issue_count) badge += " ·";
    if (pStatus === "verified") badge += " ✓✓";
    else if (pStatus === "p1_proofed") badge += " ✓P1";
    const folioBit = pg.has_printed_folio
      ? (pg.folio !== String(pg.p) ? " [p. " + pg.folio + "]" : "")
      : " [unnumbered]";
    return "Leaf " + pg.p + folioBit + badge;
  }

  function parseLeafFromHash() {
    const h = String(window.location.hash || "").trim();
    const m = h.match(/^#(?:page-|leaf-|p)(\\d+)$/i);
    return m ? parseInt(m[1], 10) : null;
  }

  function selectInitialPageIdx() {
    const hashLeaf = parseLeafFromHash();
    if (hashLeaf !== null) {
      const idx = DATA.pages.findIndex((p) => p.p === hashLeaf);
      if (idx >= 0) return idx;
    }
    const actIdx = DATA.pages.findIndex((p) => (p.actionable_issue_count || 0) > 0);
    if (actIdx >= 0) return actIdx;
    const extIdx = DATA.pages.findIndex((p) => p.status === "extracted");
    return extIdx >= 0 ? extIdx : 0;
  }

  function refreshPageSelectLabel(idx) {
    const pg = DATA.pages[idx];
    const opt = pageSelect.options[idx];
    if (pg && opt) opt.textContent = formatPageOptionText(pg);
  }

  function jumpToHotspot(h, drawer) {
    if (!h) return;
    const idx = DATA.pages.findIndex((p) => p.p === h.page_number);
    if (idx >= 0) {
      state.pageIdx = idx;
      state.pendingHotspotBlockId = h.block_id || null;
      if (drawer) drawer.hidden = true;
      renderCurrentPage();
    }
  }

  function initControls() {
    DATA.pages.forEach((pg, idx) => {
      const opt = document.createElement("option");
      opt.value = String(idx);
      opt.textContent = formatPageOptionText(pg);
      pageSelect.appendChild(opt);
    });

    pageSelect.addEventListener("change", () => {
      state.pageIdx = parseInt(pageSelect.value, 10) || 0;
      renderCurrentPage();
    });

    document.getElementById("btn-prev").addEventListener("click", () => {
      if (state.pageIdx > 0) { state.pageIdx--; renderCurrentPage(); }
    });
    document.getElementById("btn-next").addEventListener("click", () => {
      if (state.pageIdx < DATA.pages.length - 1) { state.pageIdx++; renderCurrentPage(); }
    });

    document.getElementById("mode-reading").addEventListener("click", () => setMode("reading"));
    document.getElementById("mode-blocks").addEventListener("click", () => setMode("blocks"));

    document.getElementById("zoom-in").addEventListener("click", () => setZoom(state.zoom + 0.2));
    document.getElementById("zoom-out").addEventListener("click", () => setZoom(Math.max(0.6, state.zoom - 0.2)));
    document.getElementById("zoom-reset").addEventListener("click", () => setZoom(1.0));

    const drawer = document.getElementById("hotspot-drawer");
    document.getElementById("btn-hotspots").addEventListener("click", () => {
      drawer.hidden = !drawer.hidden;
    });
    document.getElementById("btn-close-hotspots").addEventListener("click", () => {
      drawer.hidden = true;
    });

    const briefingDialog = document.getElementById("briefing-dialog");
    const btnBriefing = document.getElementById("btn-briefing");
    if (btnBriefing && briefingDialog) {
      btnBriefing.addEventListener("click", () => {
        renderBriefingModal(briefingDialog);
        briefingDialog.showModal();
      });
      document.getElementById("btn-close-briefing").addEventListener("click", () => briefingDialog.close());
    }

    const hList = document.getElementById("hotspot-list");
    const actHotspots = DATA.actionable_hotspots || (DATA.hotspots || []).filter((h) => h.severity !== "informational");
    const infoHotspots = DATA.informational_hotspots || (DATA.hotspots || []).filter((h) => h.severity === "informational");
    if (!actHotspots.length && !infoHotspots.length) {
      hList.innerHTML = '<p class="drawer-note">Zero open validator warnings on this edition.</p>';
    } else {
      if (!actHotspots.length) {
        const cleanNote = document.createElement("p");
        cleanNote.className = "drawer-note";
        cleanNote.textContent = "Zero actionable errors! Only informational editorial/orthographic notes appear below.";
        hList.appendChild(cleanNote);
      } else {
        actHotspots.forEach((h, hIdx) => {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "hotspot-item";
          btn.innerHTML =
            '<span class="kicker">Leaf ' + h.page_number + " · " + escapeHtml(h.code) + "</span>" +
            "<div>" + escapeHtml(h.message) + "</div>";
          btn.addEventListener("click", () => {
            state.hotspotCursor = hIdx;
            jumpToHotspot(h, drawer);
          });
          hList.appendChild(btn);
        });
      }
      if (infoHotspots.length) {
        const infoHead = document.createElement("div");
        infoHead.style.padding = "0.75rem 0 0.25rem";
        infoHead.innerHTML = '<span class="kicker" style="color:var(--ink-muted);">Informational Notes (' + infoHotspots.length + ' — Preserved Diplomatically)</span>';
        hList.appendChild(infoHead);
        infoHotspots.forEach((h) => {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "hotspot-item";
          btn.innerHTML =
            '<span class="kicker" style="color:var(--ink-muted);">Leaf ' + h.page_number + " · " + escapeHtml(h.code) + "</span>" +
            "<div>" + escapeHtml(h.message) + "</div>";
          btn.addEventListener("click", () => jumpToHotspot(h, drawer));
          hList.appendChild(btn);
        });
      }
    }

    editTextarea.addEventListener("focus", () => { state.focusedInput = editTextarea; });

    const dBar = document.getElementById("diacritic-bar");
    (DATA.diacritics || []).forEach((ch) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "chip-btn";
      b.textContent = ch;
      b.addEventListener("click", () => insertAtCursor(state.focusedInput || editTextarea, ch, ""));
      dBar.appendChild(b);
    });

    document.querySelectorAll("[data-wrap]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tag = btn.getAttribute("data-wrap");
        insertAtCursor(state.focusedInput || editTextarea, "<" + tag + ">", "</" + tag + ">");
      });
    });

    editBlockType.addEventListener("change", () => {
      const isTable = editBlockType.value === "table_row" && cellsGrid.children.length > 0;
      cellsWrap.hidden = !isTable;
      textWrap.hidden = isTable;
    });

    document.getElementById("btn-cancel-edit").addEventListener("click", () => editorDialog.close());
    document.getElementById("editor-form").addEventListener("submit", (ev) => {
      ev.preventDefault();
      saveActiveBlockEdit(false);
    });
    document.getElementById("btn-drop-residue").addEventListener("click", () => saveActiveBlockEdit(true));

    document.getElementById("btn-verify-page").addEventListener("click", toggleVerifyCurrentPage);
    document.getElementById("btn-open-submit").addEventListener("click", openSubmitModal);
    document.getElementById("btn-close-submit").addEventListener("click", () => submitDialog.close());
    document.getElementById("reviewer-handle").addEventListener("input", refreshProposalPreview);
    document.getElementById("btn-download-json").addEventListener("click", downloadProposalJson);
    document.getElementById("btn-send-pr").addEventListener("click", sendViaPrRelay);

    // Progressive-enhancement `closedby="any"` light-dismiss fallback (pointerdown + pointerup outside)
    if (!("closedBy" in HTMLDialogElement.prototype)) {
      const outside = (e, dlg) => {
        const r = dlg.getBoundingClientRect();
        return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
      };
      [editorDialog, submitDialog].forEach((dlg) => {
        let pressedOutside = false;
        dlg.addEventListener("pointerdown", (e) => { pressedOutside = outside(e, dlg); });
        dlg.addEventListener("pointerup", (e) => { if (pressedOutside && outside(e, dlg)) dlg.close(); });
      });
    }

    window.addEventListener("keydown", (e) => {
      const tag = e.target && e.target.tagName ? e.target.tagName.toUpperCase() : "";
      if (!e.altKey && (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT")) return;
      if (!e.altKey || editorDialog.open || submitDialog.open) return;

      if (e.key === "ArrowLeft" && state.pageIdx > 0) {
        e.preventDefault();
        state.pageIdx--;
        renderCurrentPage();
      } else if (e.key === "ArrowRight" && state.pageIdx < DATA.pages.length - 1) {
        e.preventDefault();
        state.pageIdx++;
        renderCurrentPage();
      } else if (e.key === "v" || e.key === "V") {
        e.preventDefault();
        toggleVerifyCurrentPage();
      } else if ((e.key === "h" || e.key === "H") && DATA.hotspots.length > 0) {
        e.preventDefault();
        state.hotspotCursor = (state.hotspotCursor + 1) % DATA.hotspots.length;
        jumpToHotspot(DATA.hotspots[state.hotspotCursor], drawer);
      }
    });
  }

  function insertAtCursor(area, prefix, suffix) {
    if (!area) return;
    const start = area.selectionStart || 0;
    const end = area.selectionEnd || 0;
    const selected = area.value.slice(start, end);
    area.value = area.value.slice(0, start) + prefix + selected + suffix + area.value.slice(end);
    area.focus();
    const cursor = start + prefix.length + selected.length;
    area.setSelectionRange(cursor, cursor);
  }

  function setMode(mode) {
    state.viewMode = mode;
    document.getElementById("mode-reading").classList.toggle("is-active", mode === "reading");
    document.getElementById("mode-blocks").classList.toggle("is-active", mode === "blocks");
    renderCurrentPage();
  }

  function setZoom(z) {
    state.zoom = Math.round(z * 100) / 100;
    document.getElementById("zoom-readout").textContent = Math.round(state.zoom * 100) + "%";
    const wrap = scanStage.querySelector(".scan-canvas-wrap");
    if (wrap) wrap.style.transform = "scale(" + state.zoom + ")";
  }

  function highlightBlockBbox(blk, scrollIntoView) {
    const box = document.getElementById("scan-bbox-box");
    if (!box) return;
    const b = blk && Array.isArray(blk.bbox) && blk.bbox.length === 4 ? blk.bbox : null;
    if (!b || (b[0] === 0 && b[1] === 0 && b[2] === 1000 && b[3] === 1000)) {
      box.hidden = true;
      return;
    }
    const x0 = Math.max(0, Math.min(1000, b[0]));
    const y0 = Math.max(0, Math.min(1000, b[1]));
    const x1 = Math.max(x0 + 5, Math.min(1000, b[2]));
    const y1 = Math.max(y0 + 5, Math.min(1000, b[3]));
    box.style.left = (x0 / 10) + "%";
    box.style.top = (y0 / 10) + "%";
    box.style.width = ((x1 - x0) / 10) + "%";
    box.style.height = ((y1 - y0) / 10) + "%";
    box.hidden = false;

    if (scrollIntoView) {
      const wrap = scanStage.querySelector(".scan-canvas-wrap");
      if (wrap && wrap.offsetHeight > 0) {
        const midRatio = (y0 + y1) / 2000;
        const scaledHeight = wrap.offsetHeight * state.zoom;
        const targetTop = wrap.offsetTop + (scaledHeight * midRatio) - (scanStage.clientHeight / 2);
        scanStage.scrollTo({ top: Math.max(0, targetTop), behavior: "smooth" });
      }
    }
  }

  function renderScanPane(pg) {
    scanStage.innerHTML = "";
    if (pg.scan) {
      const wrap = document.createElement("div");
      wrap.className = "scan-canvas-wrap";
      wrap.style.transform = "scale(" + state.zoom + ")";

      const img = document.createElement("img");
      img.className = "scan-img";
      img.src = pg.scan;
      img.alt = "Archival scan of leaf " + pg.p;
      img.onerror = function () {
        if (pg.fallback_scan && img.src !== pg.fallback_scan) {
          img.src = pg.fallback_scan;
          return;
        }
        renderScanPlaceholder(pg);
      };

      const bboxBox = document.createElement("div");
      bboxBox.id = "scan-bbox-box";
      bboxBox.className = "scan-bbox-highlight";
      bboxBox.hidden = true;

      wrap.appendChild(img);
      wrap.appendChild(bboxBox);
      scanStage.appendChild(wrap);
    } else {
      renderScanPlaceholder(pg);
    }
  }

  function renderScanPlaceholder(pg) {
    scanStage.innerHTML =
      '<div class="scan-placeholder">' +
      '<div class="kicker">Archival Leaf Plate ' + pg.p + "</div>" +
      "<p>Scan stream unavailable offline. Connect to load Internet Archive facsimile or pass <code>--bundle-scans</code> to <code>akshara proof-site</code>.</p>" +
      "<code>SHA-256: " + escapeHtml((pg.sha || "").slice(0, 18)) + "…</code>" +
      "</div>";
  }

  async function renderCurrentPage() {
    const pg = DATA.pages[state.pageIdx];
    if (!pg) return;
    pageSelect.value = String(state.pageIdx);
    const targetHash = "#page-" + pg.p;
    if (window.location.hash !== targetHash) {
      try { history.replaceState(null, "", targetHash); } catch (_) {}
    }

    document.getElementById("scan-caption").textContent =
      "Leaf " + pg.p + (pg.has_printed_folio ? " · Printed Folio " + pg.folio : " · Unnumbered Scan Leaf");

    const pStatus = effectivePageProofStatus(pg);
    const vBtn = document.getElementById("btn-verify-page");
    vBtn.classList.toggle("is-p1", pStatus === "p1_proofed");
    vBtn.classList.toggle("is-verified", pStatus === "verified");
    if (pStatus === "verified") {
      vBtn.textContent = "✓✓ P2 Source-Certified";
    } else if (pStatus === "p1_proofed") {
      vBtn.textContent = "✓ P1 Proofed (Click for P2)";
    } else {
      vBtn.textContent = "✓ Page Matches Scan";
    }

    const statusSuffix = pStatus === "verified"
      ? " · P2 Source-Certified"
      : (pStatus === "p1_proofed"
        ? " · P1 Proofed" + (pg.p1_reviewer ? " (@" + pg.p1_reviewer + ")" : "")
        : " · Community Proofing");
    document.getElementById("folio-status").textContent =
      (pg.has_printed_folio ? "Folio " + pg.folio : "Scan Leaf " + pg.p) + statusSuffix;

    renderScanPane(pg);
    readingSurface.innerHTML = '<p class="drawer-note">Loading leaf ' + pg.p + '…</p>';

    const shard = await loadPageShard(pg.p);
    state.activeShard = shard;
    if (DATA.pages[state.pageIdx] !== pg) return;

    const issues = shard.issues || [];
    if (issues.length) {
      issuesBanner.hidden = false;
      issuesBanner.innerHTML = issues.map((it) =>
        '<div class="issue-line"><strong>[' + escapeHtml(it.code) + "]</strong> " + escapeHtml(it.message) + "</div>"
      ).join("");
    } else {
      issuesBanner.hidden = true;
      issuesBanner.innerHTML = "";
    }

    const hotspotIds = new Set(issues.map((i) => i.block_id).filter(Boolean));
    const blockMap = {};
    (shard.blocks || []).forEach((b) => { blockMap[b.id] = b; });

    readingSurface.innerHTML = "";

    if (state.viewMode === "reading") {
      renderBookAstReadingView(pg, shard, blockMap, hotspotIds);
    } else {
      renderBlockDiagnosticsView(pg, shard, hotspotIds);
    }

    if (state.pendingHotspotBlockId) {
      const targetBid = state.pendingHotspotBlockId;
      state.pendingHotspotBlockId = null;
      if (blockMap[targetBid]) {
        highlightBlockBbox(blockMap[targetBid], true);
      }
    }
  }

  function renderBookAstReadingView(pg, shard, blockMap, hotspotIds) {
    const nodes = shard.assembled || [];
    const footnotes = shard.footnotes || [];
    if (!nodes.length && !footnotes.length) {
      readingSurface.innerHTML = '<p class="drawer-note">Blank or unextracted leaf.</p>';
      return;
    }

    nodes.forEach((node) => {
      if (node.kind === "missing_page_banner") {
        const div = document.createElement("div");
        div.className = "missing-banner";
        div.textContent = node.txt;
        readingSurface.appendChild(div);
        return;
      }

      if (node.kind === "table") {
        const wrap = document.createElement("div");
        wrap.className = "table-wrapper";
        wrap.tabIndex = 0;
        wrap.setAttribute("role", "region");
        wrap.setAttribute("aria-label", node.caption || ("Statistical table on leaf " + pg.p));

        const tbl = document.createElement("table");
        tbl.className = "editorial-table";
        if (node.caption) {
          const cap = document.createElement("caption");
          cap.innerHTML = renderTaggedInline(node.caption);
          tbl.appendChild(cap);
        }

        const renderRowTr = (rowObj, isHeader) => {
          const tr = document.createElement("tr");
          const bid = rowObj.block_id;
          const staged = bid ? state.corrections[bid] : null;
          let trCls = bid && blockMap[bid] ? "is-clickable-row" : "";
          if (rowObj.role === "total") trCls += " role-total";
          if (staged) trCls += " is-edited";
          if (bid && hotspotIds.has(bid)) trCls += " has-hotspot";
          tr.className = trCls.trim();

          const cellsToRender = (staged && staged.replacement_cells) ? staged.replacement_cells : (rowObj.cells || []);
          cellsToRender.forEach((c, cIdx) => {
            const cellEl = document.createElement(isHeader || cIdx === 0 ? "th" : "td");
            const cs = parseInt(c.colspan || 1, 10);
            const rs = parseInt(c.rowspan || 1, 10);
            if (cs > 1) cellEl.colSpan = cs;
            if (rs > 1) cellEl.rowSpan = rs;
            cellEl.innerHTML = renderTaggedInline(c.tagged_text != null ? c.tagged_text : c.text);
            tr.appendChild(cellEl);
          });

          if (bid && blockMap[bid]) {
            tr.addEventListener("mouseenter", () => highlightBlockBbox(blockMap[bid], false));
            tr.addEventListener("click", () => openBlockEditor(pg, blockMap[bid]));
          }
          return tr;
        };

        if ((node.header_rows || []).length) {
          const thead = document.createElement("thead");
          node.header_rows.forEach((r) => thead.appendChild(renderRowTr(r, true)));
          tbl.appendChild(thead);
        }
        const tbody = document.createElement("tbody");
        (node.body_rows || []).forEach((r) => tbody.appendChild(renderRowTr(r, false)));
        tbl.appendChild(tbody);
        wrap.appendChild(tbl);
        readingSurface.appendChild(wrap);
        return;
      }

      const bid = node.block_id;
      const blk = bid ? blockMap[bid] : null;
      const staged = bid ? state.corrections[bid] : null;
      if (staged && staged.effectiveType === "scanner_residue") return;

      if (Array.isArray(node.margins) && node.margins.length) {
        node.margins.forEach((mItem) => {
          const mObj = typeof mItem === "string" ? { block_id: null, role: "gloss", txt: mItem } : mItem;
          const mBid = mObj.block_id;
          const mStaged = mBid ? state.corrections[mBid] : null;
          if (mStaged && mStaged.effectiveType === "scanner_residue") return;
          const chip = document.createElement("div");
          chip.className = "proof-margin-chip" + (mStaged ? " is-edited" : "");
          const rolePrefix = mObj.role === "locus" ? "[Locus] " : "[Margin] ";
          chip.innerHTML = escapeHtml(rolePrefix) + renderTaggedInline(mStaged ? mStaged.effectiveText : (mObj.txt || ""));
          if (mBid && blockMap[mBid]) {
            chip.addEventListener("mouseenter", () => highlightBlockBbox(blockMap[mBid], false));
            chip.addEventListener("click", () => openBlockEditor(pg, blockMap[mBid]));
          }
          readingSurface.appendChild(chip);
        });
      }

      const el = document.createElement("div");
      let cls = "proof-block";
      if (node.kind === "heading") cls += " proof-heading";
      else if (node.kind === "blockquote") cls += " proof-blockquote";
      else if (node.kind === "epigraph") cls += " proof-epigraph";
      else if (node.kind === "list_item") cls += " proof-list-item";
      else if (node.kind === "index_entry") cls += " proof-index-entry";
      if (staged) cls += " is-edited";
      if (bid && hotspotIds.has(bid)) cls += " has-hotspot";
      el.className = cls;

      const displayTxt = staged ? staged.effectiveText : node.txt;
      if (node.kind === "verse" || node.kind === "epigraph" || node.kind === "index_entry") {
        el.innerHTML = String(displayTxt || "").split(/\n+/).map((ln) => renderTaggedInline(ln)).join("<br>");
      } else {
        el.innerHTML = renderTaggedInline(displayTxt);
      }
      if (blk) {
        el.addEventListener("mouseenter", () => highlightBlockBbox(blk, false));
        el.addEventListener("click", () => openBlockEditor(pg, blk));
      }
      readingSurface.appendChild(el);
    });

    if (footnotes.length) {
      const fnZone = document.createElement("section");
      fnZone.className = "proof-footnote-zone";
      fnZone.setAttribute("aria-label", "Page apparatus notes");
      footnotes.forEach((fn) => {
        const bid = fn.block_id;
        const blk = bid ? blockMap[bid] : null;
        const staged = bid ? state.corrections[bid] : null;
        const div = document.createElement("div");
        let cls = "proof-block proof-footnote";
        if (staged) cls += " is-edited";
        if (bid && hotspotIds.has(bid)) cls += " has-hotspot";
        div.className = cls;
        const prefix = fn.marker ? "<sup>" + escapeHtml(fn.marker) + "</sup> " : "";
        div.innerHTML = prefix + renderTaggedInline(staged ? staged.effectiveText : fn.txt);
        if (blk) {
          div.addEventListener("mouseenter", () => highlightBlockBbox(blk, false));
          div.addEventListener("click", () => openBlockEditor(pg, blk));
        }
        fnZone.appendChild(div);
      });
      readingSurface.appendChild(fnZone);
    }
  }

  function renderBlockDiagnosticsView(pg, shard, hotspotIds) {
    (shard.blocks || []).forEach((blk) => {
      const staged = state.corrections[blk.id];
      const effectiveType = staged ? staged.effectiveType : blk.t;
      const effectiveText = staged ? staged.effectiveText : blk.txt;

      const el = document.createElement("div");
      let cls = "proof-block";
      if (effectiveType === "heading") cls += " proof-heading";
      else if (effectiveType === "footnote") cls += " proof-footnote";
      else if (["running_header", "folio", "scanner_residue", "noise"].includes(effectiveType)) cls += " proof-paratext";
      if (staged) cls += " is-edited";
      if (hotspotIds.has(blk.id)) cls += " has-hotspot";
      el.className = cls;

      let inner = '<span class="diag-meta">' + escapeHtml(blk.id) + " · " + escapeHtml(effectiveType) + "</span>";
      const cellsList = (staged && staged.replacement_cells) ? staged.replacement_cells : blk.cells;
      if (effectiveType === "table_row" && cellsList && cellsList.length) {
        inner += '<div class="table-wrapper"><table class="editorial-table"><tbody><tr>' +
          cellsList.map((c) => {
            const cs = parseInt(c.colspan || 1, 10);
            const rs = parseInt(c.rowspan || 1, 10);
            return '<td colspan="' + cs + '" rowspan="' + rs + '">' + renderTaggedInline(c.text) + "</td>";
          }).join("") +
          "</tr></tbody></table></div>";
      } else {
        inner += "<div>" + renderTaggedInline(effectiveText) + "</div>";
      }
      el.innerHTML = inner;
      el.addEventListener("mouseenter", () => highlightBlockBbox(blk, false));
      el.addEventListener("click", () => openBlockEditor(pg, blk));
      readingSurface.appendChild(el);
    });
  }

  function openBlockEditor(pg, blk) {
    state.activeBlockId = blk.id;
    highlightBlockBbox(blk, true);
    const staged = state.corrections[blk.id];
    document.getElementById("edit-block-meta").textContent =
      "Leaf " + pg.p + " (Folio " + pg.folio + ") · " + blk.id;
    const curType = staged ? staged.effectiveType : blk.t;
    editBlockType.value = curType;
    editTextarea.value = staged ? staged.effectiveText : blk.txt;

    cellsGrid.innerHTML = "";
    const curCells = (staged && staged.replacement_cells) ? staged.replacement_cells : blk.cells;
    if (curCells && curCells.length) {
      curCells.forEach((cell, idx) => {
        const cs = parseInt(cell.colspan || 1, 10);
        const rs = parseInt(cell.rowspan || 1, 10);
        const wrap = document.createElement("div");
        wrap.className = "cell-field";
        const badge = document.createElement("span");
        badge.className = "cell-span-badge";
        badge.textContent = "Col " + (idx + 1) + (cs > 1 || rs > 1 ? " (span " + cs + "×" + rs + ")" : "");
        const inp = document.createElement("input");
        inp.type = "text";
        inp.className = "cell-input";
        inp.value = cell.text || "";
        inp.dataset.colspan = String(cs);
        inp.dataset.rowspan = String(rs);
        inp.addEventListener("focus", () => { state.focusedInput = inp; });
        wrap.appendChild(badge);
        wrap.appendChild(inp);
        cellsGrid.appendChild(wrap);
      });
    }

    const showCells = curType === "table_row" && cellsGrid.children.length > 0;
    cellsWrap.hidden = !showCells;
    textWrap.hidden = showCells;
    editorDialog.showModal();
    if (showCells) {
      const firstInp = cellsGrid.querySelector(".cell-input");
      if (firstInp) { state.focusedInput = firstInp; firstInp.focus(); }
    } else {
      state.focusedInput = editTextarea;
      editTextarea.focus();
    }
  }

  function saveActiveBlockEdit(markResidue) {
    const pg = DATA.pages[state.pageIdx];
    const shard = state.activeShard || { blocks: [] };
    const blk = (shard.blocks || []).find((b) => b.id === state.activeBlockId);
    if (!blk) return;

    const newType = markResidue ? "scanner_residue" : editBlockType.value;
    const cellInputs = Array.from(cellsGrid.querySelectorAll(".cell-input"));
    const usingCellsGrid = !markResidue && newType === "table_row" && cellInputs.length > 0;

    let newCells;
    let newText = editTextarea.value.trim();
    let op = "set_text";

    if (markResidue || newType === "scanner_residue") {
      op = "drop_residue";
    } else if (usingCellsGrid) {
      op = "set_cells";
      newCells = cellInputs.map((inp) => ({
        text: inp.value.trim(),
        colspan: parseInt(inp.dataset.colspan || "1", 10),
        rowspan: parseInt(inp.dataset.rowspan || "1", 10)
      }));
      newText = newCells.map((c) => c.text).join(" | ");
    } else if (newType !== blk.t && newText === blk.txt) {
      op = "set_type";
    }

    state.corrections[blk.id] = {
      correction_id: "corr-" + DATA.book_id + "-" + blk.id,
      page_number: pg.p,
      block_id_hint: blk.id,
      anchor_text: (blk.plain || blk.txt || "").slice(0, 120),
      op: op,
      originalType: blk.t,
      replacement_tagged_text: newText,
      replacement_type: newType,
      replacement_cells: newCells,
      effectiveType: newType,
      effectiveText: newText
    };

    editorDialog.close();
    persist();
    renderCurrentPage();
  }

  function toggleVerifyCurrentPage() {
    const pg = DATA.pages[state.pageIdx];
    if (!pg) return;
    const staged = state.verifiedPages[pg.p];
    const baseStatus = pg.proof_status || (pg.verified ? "verified" : "unproofed");
    if (!staged) {
      const nextStatus = baseStatus === "p1_proofed" ? "verified" : "p1_proofed";
      state.verifiedPages[pg.p] = {
        page_number: pg.p,
        status: nextStatus,
        source_page_sha256: pg.sha
      };
    } else if ((staged.status || "verified") === "p1_proofed") {
      state.verifiedPages[pg.p] = {
        page_number: pg.p,
        status: "verified",
        source_page_sha256: pg.sha
      };
    } else {
      delete state.verifiedPages[pg.p];
    }
    refreshPageSelectLabel(state.pageIdx);
    persist();
    renderCurrentPage();
  }

  function buildProposalObject() {
    const reviewer = (document.getElementById("reviewer-handle").value || "community").trim();
    const corrList = Object.values(state.corrections).map((c) => {
      const item = {
        correction_id: c.correction_id,
        page_number: c.page_number,
        block_id_hint: c.block_id_hint,
        anchor_text: c.anchor_text,
        op: c.op,
        reviewer: reviewer
      };
      if (c.op === "set_text") {
        item.replacement_tagged_text = c.replacement_tagged_text;
        if (c.replacement_type && c.replacement_type !== c.originalType) {
          item.replacement_type = c.replacement_type;
        }
      }
      if (c.op === "set_type") item.replacement_type = c.replacement_type;
      if (c.op === "set_cells") item.replacement_cells = c.replacement_cells;
      return item;
    });

    const signoffsList = Object.values(state.verifiedPages)
      .filter((s) => s && s.page_number)
      .sort((a, b) => a.page_number - b.page_number)
      .map((s) => ({
        page_number: s.page_number,
        status: s.status || "verified",
        reviewer: reviewer,
        source_page_sha256: s.source_page_sha256
      }));

    return {
      version: "correction-v2",
      book_id: DATA.book_id,
      run_id: DATA.run_id,
      reviewer: reviewer,
      corrections: corrList,
      page_signoffs: signoffsList,
      page_signoff: signoffsList[0] || null
    };
  }

  function updateStagedCount() {
    const cnt = Object.keys(state.corrections).length + Object.keys(state.verifiedPages).length;
    document.getElementById("staged-count").textContent = String(cnt);
  }

  function refreshProposalPreview() {
    const payload = buildProposalObject();
    const jsonStr = JSON.stringify(payload, null, 2);
    document.getElementById("proposal-preview").value = jsonStr;

    const summaryParts = [];
    if (payload.corrections.length) summaryParts.push(payload.corrections.length + " amendments");
    if ((payload.page_signoffs || []).length) summaryParts.push(payload.page_signoffs.length + " sign-offs");
    const summaryLabel = summaryParts.length ? summaryParts.join(", ") : "proposal";
    const issueTitle = encodeURIComponent("[Proofing] " + DATA.book_id + " (" + summaryLabel + ")");
    const issueBody = encodeURIComponent("```json\\n" + jsonStr.slice(0, 5500) + "\\n```");
    document.getElementById("link-github-issue").href =
      "https://github.com/" + DATA.github_repo + "/issues/new?title=" + issueTitle + "&body=" + issueBody;

    const normHandle = (s) => String(s || "").trim().replace(/^@+/, "").toLowerCase();
    const curRev = normHandle(payload.reviewer);
    const selfPromoted = (payload.page_signoffs || []).filter((s) => {
      if (s.status !== "verified") return false;
      const pgRec = DATA.pages.find((p) => p.p === s.page_number);
      const p1Rev = pgRec && pgRec.p1_reviewer ? normHandle(pgRec.p1_reviewer) : "";
      return p1Rev && curRev && p1Rev === curRev;
    });
    const statusBox = document.getElementById("relay-status");
    if (selfPromoted.length && statusBox) {
      statusBox.hidden = false;
      statusBox.textContent =
        "Two-person governance warning: Leaf(s) " + selfPromoted.map((s) => s.page_number).join(", ") +
        " were already P1-proofed by @" + curRev + ". Round 2 (P2) Source-Certified sign-off requires an independent second reviewer.";
    } else if (statusBox && statusBox.textContent.startsWith("Two-person governance warning:")) {
      statusBox.hidden = true;
      statusBox.textContent = "";
    }
  }

  function openSubmitModal() {
    document.getElementById("relay-status").hidden = true;
    document.getElementById("relay-status").textContent = "";
    refreshProposalPreview();
    submitDialog.showModal();
  }

  function downloadProposalJson() {
    const payload = buildProposalObject();
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = DATA.book_id + "-proposal.json";
    a.click();
  }

  async function sendViaPrRelay() {
    const statusBox = document.getElementById("relay-status");
    statusBox.hidden = false;
    if (!DATA.pr_relay_url) {
      statusBox.textContent =
        "No live PR_RELAY_URL configured on this static preview — use 'Open GitHub Issue Fallback' or 'Download Proposal JSON' for `akshara intake`.";
      return;
    }
    statusBox.textContent = "Submitting atomic Pull Request via Akshara Relay…";
    try {
      const resp = await fetch(DATA.pr_relay_url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildProposalObject())
      });
      const out = await resp.json();
      if (resp.ok && out.pr_url) {
        statusBox.innerHTML = 'Pull Request opened: <a href="' + escapeHtml(out.pr_url) + '" target="_blank" rel="noopener">' + escapeHtml(out.pr_url) + "</a>";
      } else {
        statusBox.textContent = "Relay declined (" + resp.status + "): " + (out.error || "use GitHub Issue fallback.");
      }
    } catch (err) {
      statusBox.textContent = "Network unreachable — click 'Open GitHub Issue Fallback' or download JSON.";
    }
  }

  function jumpToLeaf(pnum, closeDlg) {
    const idx = DATA.pages.findIndex((p) => p.p === pnum);
    if (idx >= 0) {
      state.pageIdx = idx;
      if (closeDlg) closeDlg.close();
      renderCurrentPage();
    }
  }

  function renderBriefingModal(dlg) {
    const body = document.getElementById("briefing-body");
    if (!body) return;
    body.innerHTML = "";
    const bf = DATA.briefing || {};
    const ms = bf.missions || {};
    [
      ms.tables_and_numbers,
      ms.apparatus_and_stitches,
      ms.orthography_and_ink,
    ].forEach((m) => {
      if (!m) return;
      const head = document.createElement("div");
      head.style.padding = "0.5rem 0 0.25rem";
      head.innerHTML = '<span class="kicker">' + escapeHtml(m.title) + " (" + (m.item_count || 0) + ")</span>";
      body.appendChild(head);
      const items = []
        .concat((m.validator_items || []).map((x) => ({ p: x.page_number, label: x.code, msg: x.message })))
        .concat((m.witness_numeric_near_misses || []).map((x) => ({ p: x.page_number, label: "ocr_number_diff", msg: "Verify " + x.extracted_number + " vs OCR " + (x.witness_candidates || []).join("/") })))
        .concat((m.split_footnotes || []).map((x) => ({ p: x.from_page, label: "split_footnote", msg: "Cross-page footnote p." + x.from_page + " -> p." + x.to_page })))
        .concat((m.unclear_spans || []).map((x) => ({ p: x.page_number, label: "unclear_ink", msg: "Unclear '" + x.unclear_text + "' in: " + x.context })))
        .concat((m.unattested_line_wraps || []).map((x) => ({ p: x.page_number, label: "hyphen_wrap", msg: "Check compound spelling: " + x.word_joined })));
      if (!items.length) {
        const clean = document.createElement("div");
        clean.className = "drawer-note";
        clean.textContent = "All automated checks clean in this category.";
        body.appendChild(clean);
      } else {
        items.slice(0, 15).forEach((it) => {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "hotspot-item";
          btn.innerHTML = '<span class="kicker">Leaf ' + it.p + " · " + escapeHtml(it.label) + "</span><div>" + escapeHtml(it.msg) + "</div>";
          btn.addEventListener("click", () => jumpToLeaf(it.p, dlg));
          body.appendChild(btn);
        });
      }
    });
    if (ms.chapter_signoff && (ms.chapter_signoff.sections || []).length) {
      const chHead = document.createElement("div");
      chHead.style.padding = "0.6rem 0 0.25rem";
      chHead.innerHTML = '<span class="kicker">' + escapeHtml(ms.chapter_signoff.title) + "</span>";
      body.appendChild(chHead);
      ms.chapter_signoff.sections.slice(0, 20).forEach((sec) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "hotspot-item";
        btn.innerHTML =
          '<span class="kicker">Leaves ' + sec.start_page + "–" + sec.end_page + " · " + sec.verified_leaves + "/" + sec.leaf_count + " verified · " + sec.hotspots + " hotspot(s)</span>" +
          "<div>" + escapeHtml(sec.title) + "</div>";
        btn.addEventListener("click", () => jumpToLeaf(sec.start_page, dlg));
        body.appendChild(btn);
      });
    }
  }

  initControls();
  state.pageIdx = selectInitialPageIdx();
  window.addEventListener("hashchange", () => {
    const hashLeaf = parseLeafFromHash();
    if (hashLeaf !== null) {
      const idx = DATA.pages.findIndex((p) => p.p === hashLeaf);
      if (idx >= 0 && idx !== state.pageIdx) {
        state.pageIdx = idx;
        renderCurrentPage();
      }
    }
  });
  updateStagedCount();
  renderCurrentPage();
})();
"""

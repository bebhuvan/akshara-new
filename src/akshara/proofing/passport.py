"""One-page $0.00 visual Book Passport HTML generator for pre-publish edition sign-off."""

from __future__ import annotations

import html
import json
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image

from akshara.core.atomic import atomic_write_text
from akshara.core.config import BookConfig
from akshara.core.cost import CostLedger
from akshara.core.paths import RepoPaths
from akshara.core.tags import render_tagged_to_html
from akshara.proofing.corrections import apply_book_corrections, load_book_corrections
from akshara.proofing.plate_sheet import _jpeg_data_uri
from akshara.proofing.review_sheets import _resolve_crop_bbox
from akshara.rubric import score_edition_rubric
from akshara.source.pdf_ingest import _TRANSPOSE_BY_ORIENT, resolve_page_prerotation

_CROP_PX = 540
_SEV_W = {"critical": 1000, "review": 500, "informational": 100}
_CAT_KEYS = [
    "fail_closed_page",
    "compiled_edition_defect",
    "suspected_text_omission",
    "table_blind_total_disagreement",
    "table_blind_strip_conflict",
    "table_total_mismatch",
    "table_collapsed_rows",
    "table_suspect_ocr_digit",
    "footnote_marker_mismatch",
    "unlabelled_footnote",
    "table_ragged_columns",
    "column_reading_order_zigzag",
    "script_anomaly",
    "undeclared_script_leak",
    "impossible_transliteration_letter",
    "orthographic_diacritic_drift",
    "unclear_ink_span",
    "rare_character",
]
_CAT_W = dict(
    zip(
        _CAT_KEYS,
        (400, 380, 350, 320, 320, 300, 280, 260, 240, 230, 220, 210, 180, 180, 180, 150, 120, 60),
        strict=False,
    )
)
_CSS = """:root{color-scheme:light;--paper:#fbf8f2;--ink:#1d1a16;--muted:#6b6258;--rule:#d8d0c4;--ship:#1f5132;--hold:#8a5300;--quar:#8a2a1c}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font-family:"EB Garamond","Iowan Old Style",Palatino,Georgia,serif;font-size:14px;line-height:1.35;font-variant-numeric:lining-nums tabular-nums}
main{max-width:1060px;margin:0 auto;padding:1rem 1.25rem}header{display:flex;justify-content:space-between;align-items:flex-start;gap:1rem;border-bottom:2px solid var(--ink);padding-bottom:.6rem;margin-bottom:.75rem}h1{font-size:1.45rem;font-weight:500;margin:0}.sub{color:var(--muted);font-size:.88rem;margin:.15rem 0 0}
.badge{padding:.3rem .65rem;border:1.5px solid currentColor;font-weight:600;letter-spacing:.06em;font-size:.82rem;white-space:nowrap}.v-SHIP{color:var(--ship)}.v-HOLD{color:var(--hold)}.v-QUARANTINE_FOR_LOOP_2{color:var(--quar)}.grid2{display:grid;grid-template-columns:1.25fr 1fr;gap:.75rem;margin-bottom:.75rem}.grid3{display:grid;grid-template-columns:repeat(3,1fr);gap:.75rem;margin-bottom:.75rem}
.band{border:1px solid var(--rule);padding:.55rem .7rem;background:#fffdf9}h2{font-size:.78rem;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);margin:0 0 .35rem;border-bottom:1px solid var(--rule);padding-bottom:.2rem}dl{display:grid;grid-template-columns:auto 1fr;gap:.12rem .65rem;margin:0;font-size:.86rem}dt{color:var(--muted)}dd{margin:0}code{font-family:ui-monospace,"DejaVu Sans Mono",monospace;font-size:.78rem}
.meta{font-size:.8rem;color:var(--muted)}.hot{display:grid;grid-template-columns:230px 1fr;gap:.65rem;padding:.45rem 0;border-top:1px solid var(--rule);align-items:start}.hot img{display:block;max-width:100%;max-height:130px;object-fit:contain;border:1px solid var(--rule);background:#fff}
.none{padding:.6rem;border:1px dashed var(--quar);color:var(--quar);font-style:italic;font-size:.82rem}.snip{margin:.25rem 0 0;padding:.25rem .45rem;background:var(--paper);border-left:2px solid var(--rule);font-size:.85rem}.toc-list{margin:.25rem 0 0;padding-left:1rem;font-size:.8rem;color:var(--muted)}
footer{margin-top:.6rem;padding-top:.4rem;border-top:1px solid var(--rule);font-size:.76rem;color:var(--muted);display:flex;justify-content:space-between;gap:1rem;flex-wrap:wrap}@page{size:letter;margin:.4in}@media (max-width:760px){.grid2,.grid3,.hot{grid-template-columns:1fr}}"""


def compute_passport_verdict(
    ast_doc: dict[str, Any],
    rubric_doc: dict[str, Any],
    tables_doc: dict[str, Any] | None = None,
    run_summary: dict[str, Any] | None = None,
) -> tuple[str, str]:
    items = (ast_doc.get("quality_summary") or {}).get("review_items") or []
    fc = int(((run_summary or {}).get("page_status_counts") or {}).get("fail_closed") or 0)
    fc += sum(1 for x in items if x.get("category") == "fail_closed_page")
    crit = sum(1 for x in items if x.get("severity") == "critical")
    rev = sum(1 for x in items if x.get("severity") == "review")
    flag = sum(1 for t in (tables_doc or {}).get("tables") or [] if t.get("arithmetic_status") == "flagged_for_review")
    score = float(rubric_doc.get("total_score") or 0.0)
    gate = str(rubric_doc.get("recommended_gate") or ast_doc.get("edition_tier") or "community")
    if fc > 0 or crit > 0 or gate == "blocked_draft" or ast_doc.get("edition_tier") == "blocked" or score < 70:
        return "QUARANTINE_FOR_LOOP_2", f"{fc} fail-closed, {crit} critical, rubric {score:.1f}"
    if rev > 0 or flag > 0 or score < 90.0:
        return "HOLD", f"{rev} review, {flag} flagged tables, rubric {score:.1f}"
    return "SHIP", f"0 review/critical, rubric {score:.1f}"


def _snippet_html(cat: str, blk: dict[str, Any] | None, page_blocks: list[dict[str, Any]]) -> str:
    if blk is not None:
        if blk.get("type") == "table_row" and isinstance(blk.get("cells"), list):
            return " | ".join(
                render_tagged_to_html(str(c.get("tagged_text") or c.get("text") or "")) for c in blk["cells"][:8]
            )
        txt = str(blk.get("tagged_text") or "")
        return render_tagged_to_html(txt[:360].rsplit(" ", 1)[0] + "…" if len(txt) > 360 else txt)
    if cat in {"footnote_marker_mismatch", "unlabelled_footnote"}:
        fn = " ".join(str(b.get("tagged_text") or "") for b in page_blocks if b.get("type") == "footnote")[:360]
        return render_tagged_to_html(fn)
    return ""


def rank_passport_hotspots(
    ast_doc: dict[str, Any],
    corrected_blocks: list[dict[str, Any]],
    pages: list[dict[str, Any]] | None = None,
    *,
    limit: int = 5,
) -> list[dict[str, Any]]:
    by_id = {str(b.get("block_id") or ""): b for b in corrected_blocks if b.get("block_id")}
    by_page: dict[int, list[dict[str, Any]]] = {}
    for b in corrected_blocks:
        by_page.setdefault(int(b.get("page_number") or 0), []).append(b)
    folios = {int(p["page_number"]): str(p.get("printed_folio") or "") for p in (pages or []) if p.get("page_number")}
    best: dict[tuple[int, str], tuple[int, dict[str, Any]]] = {}
    for it in (ast_doc.get("quality_summary") or {}).get("review_items") or []:
        key = (int(it.get("page_number") or 0), str(it.get("block_id") or ""))
        w = _SEV_W.get(str(it.get("severity") or ""), 100) + _CAT_W.get(str(it.get("category") or ""), 0)
        if key not in best or w > best[key][0]:
            best[key] = (w, it)
    ranked = sorted(best.values(), key=lambda x: (-x[0], x[1].get("page_number") or 0, x[1].get("block_id") or ""))
    out: list[dict[str, Any]] = []
    for idx, (_, it) in enumerate(ranked[:limit], start=1):
        pnum, bid = int(it.get("page_number") or 0), str(it.get("block_id") or "")
        cat = str(it.get("category") or "review")
        blk, p_blks = by_id.get(bid), by_page.get(pnum, [])
        bbox, _, _ = _resolve_crop_bbox(cat, blk, p_blks)
        h = {"rank": idx, "page_number": pnum, "printed_folio": folios.get(pnum, ""), "block_id": bid}
        h |= {"severity": str(it.get("severity") or "review"), "category": cat, "message": str(it.get("message") or "")}
        out.append(h | {"rendered_html": _snippet_html(cat, blk, p_blks), "bbox": tuple(bbox[:4])})
    return out


def render_passport_html(
    book: BookConfig,
    run_id: str,
    docs: tuple[Any, ...],
    corrected_blocks: list[dict[str, Any]],
    crop_uri: Callable[[dict[str, Any]], str | None],
) -> tuple[str, str, float, str, int]:
    e = html.escape
    ast_doc, rubric_doc, ir_doc, tables_doc, rs_opt, ledger, chapter_map = docs
    rs, entries, pages = rs_opt or {}, ledger.entries if ledger else [], list(ir_doc.get("pages") or [])
    models_d = dict(rs.get("models_by_page_count") or {})
    if not models_d:
        models_d = dict(Counter(m for p in pages if (m := str((p.get("provenance") or {}).get("model") or ""))))
    models = ", ".join(f"{k} ({v} pp.)" for k, v in models_d.items()) or "unknown"
    in_tok = sum(int(x.get("input_tokens") or 0) for x in entries)
    cached = sum(int(x.get("cached_input_tokens") or 0) for x in entries)
    pct = round(100.0 * cached / in_tok, 1) if in_tok else 0.0
    spent = float(ledger.total_spent_usd if (entries and ledger) else (rs.get("total_spent_usd") or 0.0))
    ready = (ast_doc.get("quality_summary") or {}).get("readiness") or {}
    t_list = (tables_doc or {}).get("tables") or ast_doc.get("tables_index") or []
    tc = Counter(str(t.get("arithmetic_status") or "") for t in t_list)
    secs = ast_doc.get("sections") or []
    items = (ast_doc.get("quality_summary") or {}).get("review_items") or []
    fns = [f for s in secs for f in (s.get("footnotes") or [])]
    verdict, reason = compute_passport_verdict(ast_doc, rubric_doc, tables_doc, rs)
    split_fn = sum(
        1 for f in fns if (f.get("end_page") or 0) > (f.get("page_number") or 0) or f.get("continues_to_next")
    )
    unm = sum(1 for x in items if x.get("category") in {"footnote_marker_mismatch", "unlabelled_footnote"})
    zig = sum(1 for x in items if x.get("category") == "column_reading_order_zigzag")
    toc_li = "".join(
        f"<li>{e(str(s.get('title') or s.get('kind')))} (p.{s.get('start_page')}–{s.get('end_page')})</li>"
        for s in secs[:4]
    )
    title = str((ast_doc.get("metadata") or {}).get("title") or book.title)
    tier, score = str(ast_doc.get("edition_tier") or "community"), float(rubric_doc.get("total_score") or 0.0)
    p_map = (rubric_doc.get("pillars") or {}).items()
    pil = " · ".join(f"{k.replace('_', ' ').title()}: {float(v.get('score') or 0):.1f}" for k, v in p_map) or "—"
    hotspots = rank_passport_hotspots(ast_doc, corrected_blocks, pages)
    rows = []
    for h in hotspots:
        uri = crop_uri(h)
        img = f'<img src="{e(uri)}" alt="p.{h["page_number"]}">' if uri else '<div class="none">Scan not found</div>'
        snip = f'<div class="snip">{h["rendered_html"]}</div>' if h["rendered_html"] else ""
        rows.append(
            f'<div class="hot">{img}<div><div class="meta">#{h["rank"]} · <b>{e(h["severity"])}</b> · <code>{e(h["category"])}</code> · p.{h["page_number"]} (fol. {e(h["printed_folio"] or "—")}) · <code>{e(h["block_id"] or "page")}</code></div><div>{e(h["message"])}</div>{snip}</div></div>'
        )
    hot_html = "".join(rows) or '<p class="meta">No open validation hotspots.</p>'
    hv, rr = int(ready.get("human_verified_page_count") or 0), int(ready.get("reread_page_count") or 0)
    cm = len((chapter_map or {}).get("sections") or [])
    emp, ch = sum(1 for s in secs if not s.get("nodes")), sum(1 for s in secs if s.get("kind") == "chapter")
    html_lines = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">',
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; img-src data:; style-src 'unsafe-inline'\">",
        f"<title>Book Passport — {e(title)}</title><style>{_CSS}</style></head><body><main>",
        f'<header><div><h1>{e(title)}</h1><p class="sub">{e(", ".join(book.authors))} ({book.publication_year or "n.d."}) · <code>{e(book.book_id)}</code> · {e(book.collection)}</p></div><div class="badge v-{e(verdict)}">{e(verdict)}</div></header>',
        f'<div class="grid2"><section class="band"><h2>Telemetry &amp; Spend</h2><dl><dt>Run</dt><dd><code>{e(run_id)}</code> ({e(tier)})</dd><dt>Models</dt><dd>{e(models)}</dd><dt>Spend / Cache</dt><dd>${spent:.2f} · {pct:.1f}% cached ({cached:,}/{in_tok:,})</dd><dt>Proofing</dt><dd>{rr} re-read · {hv} human-verified</dd></dl></section><section class="band"><h2>Rubric ({score:.1f} / 100)</h2><p class="meta">{e(reason)}</p><p class="meta">{e(pil)}</p></section></div>',
        f'<div class="grid3"><section class="band"><h2>Table Parity ({len(t_list)})</h2><dl><dt>Verified</dt><dd>{tc["verified_total"]}</dd><dt>Compositor</dt><dd>{tc["compositor_variant"]}</dd><dt>Flagged</dt><dd>{tc["flagged_for_review"]}</dd><dt>No Total</dt><dd>{tc["no_total_row"]}</dd></dl></section><section class="band"><h2>Footnotes ({len(fns)})</h2><dl><dt>Split</dt><dd>{split_fn}</dd><dt>Unmatched</dt><dd>{unm}</dd><dt>Zigzag</dt><dd>{zig}</dd></dl></section><section class="band"><h2>TOC ({len(secs)} sec / {ch} ch)</h2><div class="meta">chapter_map: {cm} · empty: {emp}</div><ul class="toc-list">{toc_li}</ul></section></div>',
        f'<section class="band"><h2>Top-{len(hotspots)} Ranked Hotspots</h2>{hot_html}</section>',
        f"<footer><span>Verdict: {e(verdict)}</span><span>PDF SHA-256: <code>{e(book.source_pdf_sha256[:16] or '—')}</code></span></footer></main></body></html>",
    ]
    return "\n".join(html_lines), verdict, score, tier, len(hotspots)


def _crop_hotspot(doc: pymupdf.Document, h: dict[str, Any], prerot: str | None) -> str | None:
    pnum = int(h["page_number"])
    if pnum < 1 or pnum > doc.page_count:
        return None
    page, (x0, y0, x1, y1) = doc[pnum - 1], h["bbox"]
    if (x0, y0, x1, y1) != (0, 0, 1000, 1000):
        x0, y0, x1, y1 = max(0, x0 - 10), max(0, y0 - 10), min(1000, x1 + 10), min(1000, y1 + 10)
    if prerot in _TRANSPOSE_BY_ORIENT:
        zoom = min(200.0 / 72.0, 2800.0 / max(1.0, page.rect.width, page.rect.height))
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        upr = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).transpose(_TRANSPOSE_BY_ORIENT[prerot])
        w, ht = upr.size
        im = upr.crop((int(w * x0 / 1000), int(ht * y0 / 1000), int(w * x1 / 1000), int(ht * y1 / 1000)))
    else:
        r = page.rect
        w, ht = r.width / 1000, r.height / 1000
        clip = pymupdf.Rect(r.x0 + w * x0, r.y0 + ht * y0, r.x0 + w * x1, r.y0 + ht * y1)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(2.5, 2.5), clip=clip, alpha=False)
        im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    return _jpeg_data_uri(im, _CROP_PX)


def _read_opt(p: Path) -> dict[str, Any] | None:
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def build_book_passport(
    book_id: str,
    run_id: str | None = None,
    *,
    out_path: str | Path | None = None,
    source_pdf_path: str | Path | None = None,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    repo = paths or RepoPaths.from_root()
    target = Path(out_path) if out_path else repo.builds_dir / "passports" / f"{book_id}.html"
    if target.resolve().is_relative_to(repo.library_dir.resolve()):
        raise ValueError("The Book Passport is a review aid and must not be written into library/.")
    book = BookConfig.load(book_id, paths=repo)
    eff_run_id = book.resolve_run_id(run_id)
    run_dir = repo.find_run_dir(book_id, eff_run_id)
    ed_ast = repo.edition_dir(book.collection, book_id) / "book_ast.json"
    ast_path = ed_ast if ed_ast.is_file() else repo.preview_edition_dir(book_id, eff_run_id) / "book_ast.json"
    ast_doc = json.loads(ast_path.read_text(encoding="utf-8"))
    rubric_doc = _read_opt(ast_path.parent / "rubric_score.json") or score_edition_rubric(ast_doc)
    ir_doc = json.loads((run_dir / "ir" / "blocks.json").read_text(encoding="utf-8"))
    corrected, _ = apply_book_corrections(ir_doc.get("blocks") or [], load_book_corrections(book_id, paths=repo))
    tm, rs = _read_opt(ast_path.parent / "datasets" / "tables_manifest.json"), _read_opt(run_dir / "run_summary.json")
    ldg, cm = CostLedger(run_dir / "cost_ledger.json"), _read_opt(repo.book_dir(book_id) / "chapter_map.json")
    docs = (ast_doc, rubric_doc, ir_doc, tm, rs, ldg, cm)
    pdf = book.resolve_source_pdf_path(source_pdf_path, paths=repo)
    pages_by_num = {int(p["page_number"]): p for p in ir_doc.get("pages") or [] if p.get("page_number")}
    crops, doc = 0, pymupdf.open(pdf) if pdf and pdf.is_file() else None
    try:

        def _uri(h: dict[str, Any]) -> str | None:
            nonlocal crops
            if doc is None:
                return None
            p_rec = pages_by_num.get(h["page_number"])
            uri = _crop_hotspot(doc, h, resolve_page_prerotation(p_rec, run_dir=run_dir, source_pdf_path=pdf))
            crops += int(uri is not None)
            return uri

        html_doc, verdict, score, tier, n_hot = render_passport_html(book, eff_run_id, docs, corrected, _uri)
    finally:
        if doc is not None:
            doc.close()
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(target, html_doc)
    res: dict[str, Any] = {"book_id": book_id, "run_id": eff_run_id, "out_path": str(target), "verdict": verdict}
    res |= {"edition_tier": tier, "rubric_score": score, "hotspot_count": n_hot, "crops_embedded": crops}
    return res | {"source_pdf_present": doc is not None}

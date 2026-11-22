"""Systematic Digitization Rubric Engine (`C1`–`C4` PDF Triage, Canary Selector, & 100-Point Edition Scorer).

Operationalizes `docs/DIGITIZATION_RUBRIC.md` into deterministic code:
1. `profile_pdf_and_select_canary`: Inspects a source PDF before spending API credits, measuring page
   count, blank/tissue ratio, vector table rules, sideways broadside candidates, and multi-script/diacritic
   density from any embedded OCR layer; classifies complexity (`C1`–`C4`), estimates Gemini Batch cost,
   and picks a stratified 8–12 page canary sample.
2. `score_edition_rubric`: Evaluates a compiled `BookAST` across four 25-point scholarly pillars
   (Structural Integrity, Apparatus Fidelity, Tabular Accuracy, Orthographic Fidelity) to produce an
   objective 0–100 Edition Quality Score and concrete next actions for the solo operator.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

import pymupdf as fitz

from akshara.core.scripts import script_histogram
from akshara.source.pdf_ingest import inspect_page_optical_dpi, preflight_page
from akshara.validation.scripts_and_orthography import TRANSLITERATION_LATIN

TABLE_CUE_RE = re.compile(r"\b(?:table|statement|abstract|total|rs\.|lakhs?|crores?|acres?)\b", re.IGNORECASE)
TOC_CUE_RE = re.compile(r"\b(?:contents|table of contents)\b", re.IGNORECASE)
INDEX_CUE_RE = re.compile(r"^\s*index\b", re.IGNORECASE)
CHAPTER_CUE_RE = re.compile(r"\b(?:chapter|part|section|appendix)\s+[ivxlcdm\d]+\b", re.IGNORECASE)
FOOTNOTE_CUE_RE = re.compile(r"(?:^\s*[*†‡§‖¶]\s+|\n\s*\d{1,2}\s+[A-Z])", re.MULTILINE)


def profile_pdf_and_select_canary(
    pdf_path: str | Path,
    *,
    target_canary_pages: int = 10,
) -> dict[str, Any]:
    """Deterministically profile a PDF, classify complexity `C1`–`C4`, estimate Batch spend,
    and select a stratified canary sample before running VLM extraction.
    """
    src = Path(pdf_path)
    doc = fitz.open(src)
    try:
        total_pages = doc.page_count
        blank_pages: list[int] = []
        landscape_pages: list[int] = []
        rule_heavy_pages: list[tuple[int, int]] = []
        table_cue_pages: list[int] = []
        diacritic_pages: list[tuple[int, int]] = []
        footnote_cue_pages: list[int] = []
        toc_pages: list[int] = []
        chapter_pages: list[int] = []
        index_pages: list[int] = []
        plate_candidate_pages: list[int] = []
        mrc_split_pages: list[int] = []
        bitonal_1bit_pages: list[int] = []
        jbig2_pages: list[int] = []
        optical_dpis: list[float] = []
        non_latin_script_chars: Counter[str] = Counter()
        total_alpha_chars = 0

        # Sample ink preflight lightly on up to 60 evenly spaced pages for speed on 600-page tomes,
        # while inspecting fast metadata/text/drawings on every page.
        ink_sample_set = set(range(1, total_pages + 1, max(1, total_pages // 60))) | {
            1,
            2,
            max(1, total_pages - 1),
            total_pages,
        }

        for idx in range(total_pages):
            pnum = idx + 1
            page = doc.load_page(idx)
            rect = page.rect
            if rect.width > rect.height * 1.08:
                landscape_pages.append(pnum)

            try:
                drawings_count = len(page.get_drawings())
            except Exception:
                drawings_count = 0
            if drawings_count >= 18:
                rule_heavy_pages.append((pnum, drawings_count))

            txt = page.get_text("text") or ""
            if txt:
                hist = script_histogram(txt)
                for sc, cnt in hist.items():
                    total_alpha_chars += cnt
                    if sc != "latin":
                        non_latin_script_chars[sc] += cnt
                diac_cnt = sum(1 for ch in txt if ch in TRANSLITERATION_LATIN)
                if diac_cnt >= 5:
                    diacritic_pages.append((pnum, diac_cnt))
                if TABLE_CUE_RE.search(txt):
                    table_cue_pages.append(pnum)
                if FOOTNOTE_CUE_RE.search(txt):
                    footnote_cue_pages.append(pnum)
                if pnum <= min(30, total_pages) and TOC_CUE_RE.search(txt):
                    toc_pages.append(pnum)
                if CHAPTER_CUE_RE.search(txt):
                    chapter_pages.append(pnum)
                if pnum >= max(1, int(total_pages * 0.8)) and INDEX_CUE_RE.search(txt):
                    index_pages.append(pnum)
                if (
                    re.search(r"\b(?:plate|fig\.|illustration|map\s+of)\b", txt, re.IGNORECASE)
                    and len(txt.strip()) <= 260
                ):
                    plate_candidate_pages.append(pnum)

            if pnum in ink_sample_set:
                opt = inspect_page_optical_dpi(page)
                if opt.get("optical_dpi") is not None:
                    optical_dpis.append(float(opt["optical_dpi"]))
                if opt.get("is_mrc_derivative"):
                    mrc_split_pages.append(pnum)
                if opt.get("is_bitonal_1bit"):
                    bitonal_1bit_pages.append(pnum)
                if opt.get("uses_jbig2"):
                    jbig2_pages.append(pnum)
                if opt.get("large_illustration_count", 0) > 0 and pnum not in plate_candidate_pages:
                    plate_candidate_pages.append(pnum)
                pf = preflight_page(doc, pnum)
                if pf.is_blank_or_tissue:
                    blank_pages.append(pnum)
                elif (
                    pf.witness_char_count < 90
                    and pf.global_ink_ratio >= 0.06
                    and pnum > 4
                    and pnum not in plate_candidate_pages
                ):
                    plate_candidate_pages.append(pnum)
    finally:
        doc.close()

    sorted_dpis = sorted(optical_dpis)
    median_optical_dpi = round(sorted_dpis[len(sorted_dpis) // 2], 1) if sorted_dpis else None
    is_originals_pdf = src.name.endswith(".originals.pdf")
    source_quality_warning: str | None = None
    if not is_originals_pdf and bitonal_1bit_pages:
        jbig2_risk = (
            f" JBIG2 compression found on pages {jbig2_pages[:6]}: in lossy mode it can store one digit's shape for "
            "another ('8' as '3'), so treat digits as suspect."
            if jbig2_pages
            else ""
        )
        source_quality_warning = (
            "1-bit black-and-white derivative scan PDF detected "
            f"(sample pages={bitonal_1bit_pages[:6]}, median optical DPI={median_optical_dpi}): faint strokes, "
            f"accents and dots may be lost.{jbig2_risk} "
            "Run `akshara fetch-archive <book_id> --archive-id <id>` (or `prepare-source`) to rebuild from grayscale/color `_jp2.zip` camera scans before extraction."
        )
    elif not is_originals_pdf and jbig2_pages:
        source_quality_warning = (
            f"JBIG2 compression found on pages {jbig2_pages[:6]}: in lossy mode it can store one digit's shape "
            "for another ('8' as '3'), so treat digits as suspect. Run `akshara fetch-archive <book_id> --archive-id <id>` "
            "(or `prepare-source`) to overlay clean `_jp2.zip` camera scans before spending VLM credits."
        )
    elif not is_originals_pdf and (mrc_split_pages or (median_optical_dpi is not None and median_optical_dpi < 210.0)):
        source_quality_warning = (
            "Derivative MRC/low-DPI scan PDF detected "
            f"(median optical DPI={median_optical_dpi}, MRC sample pages={mrc_split_pages[:6]}). "
            "Run `akshara fetch-archive <book_id> --archive-id <id>` (or `prepare-source`) to overlay clean `_jp2.zip` camera scans before spending VLM credits."
        )

    non_latin_total = sum(non_latin_script_chars.values())
    non_latin_ratio = non_latin_total / max(1, total_alpha_chars)
    estimated_table_pages = len({p for p, _ in rule_heavy_pages} | set(table_cue_pages))

    # Classify C1 - C4 aligned with the reader profiles in `reader_profiles.py` (DECISIONS.md D15, D16)
    if non_latin_ratio >= 0.20:
        complexity_class = "C4"
        archetype = "Primary Indic / Multi-Script Typography"
        rec_model = "gemini-4-hydrogen"
        rec_dpi = 350
        rec_thinking = "low"
        rec_media_res = "MEDIA_RESOLUTION_ULTRA_HIGH"
        per_page_batch_usd = 0.0190  # empirical Hydrogen Batch average (~4.8x Flash)
    elif len(diacritic_pages) >= max(5, total_pages // 15) and len(footnote_cue_pages) >= max(8, total_pages // 12):
        complexity_class = "C3"
        archetype = "Polyglot Indology & Heavy Apparatus"
        rec_model = "gemini-4-hydrogen"
        rec_dpi = 300
        rec_thinking = "low"
        rec_media_res = "MEDIA_RESOLUTION_ULTRA_HIGH"
        per_page_batch_usd = 0.0190  # empirical Hydrogen Batch average
    elif estimated_table_pages >= 4 or landscape_pages:
        complexity_class = "C2"
        archetype = "Statistical & Colonial Ledger (Indian Economic History)"
        # D28: table-heavy books are read by Hydrogen (`tables` profile).
        rec_model = "gemini-4-hydrogen"
        rec_dpi = 300
        rec_thinking = "low"
        rec_media_res = "MEDIA_RESOLUTION_ULTRA_HIGH"
        per_page_batch_usd = 0.0190
    else:
        complexity_class = "C1"
        archetype = "Clean Historical Prose"
        rec_model = "gemini-3.8-flash"
        rec_dpi = 300
        rec_thinking = "low"
        rec_media_res = "MEDIA_RESOLUTION_ULTRA_HIGH"
        per_page_batch_usd = 0.0040

    canary = _select_stratified_canary(
        total_pages=total_pages,
        target=max(4, min(target_canary_pages, total_pages)),
        toc_pages=toc_pages,
        chapter_pages=chapter_pages,
        footnote_pages=footnote_cue_pages,
        rule_heavy_pages=rule_heavy_pages,
        table_cue_pages=table_cue_pages,
        diacritic_pages=diacritic_pages,
        plate_pages=plate_candidate_pages,
        index_pages=index_pages,
    )

    est_batch_total = round(total_pages * per_page_batch_usd, 2)
    est_live_total = round(est_batch_total * 1.9, 2)

    return {
        "pdf_path": str(src),
        "page_count": total_pages,
        "complexity_class": complexity_class,
        "archetype": archetype,
        "source_quality_warning": source_quality_warning,
        "signals": {
            "median_optical_dpi": median_optical_dpi,
            "sampled_mrc_derivative_pages": mrc_split_pages[:10],
            "sampled_blank_or_tissue_pages": blank_pages,
            "landscape_pages": landscape_pages[:20],
            "plate_candidate_pages": plate_candidate_pages[:20],
            "rule_heavy_page_count": len(rule_heavy_pages),
            "table_cue_page_count": len(table_cue_pages),
            "diacritic_dense_page_count": len(diacritic_pages),
            "footnote_cue_page_count": len(footnote_cue_pages),
            "non_latin_script_ratio": round(non_latin_ratio, 4),
            "non_latin_scripts": dict(non_latin_script_chars),
        },
        "recommended_pipeline": {
            "primary_model": rec_model,
            "dpi": rec_dpi,
            "thinking_level": rec_thinking,
            "media_resolution": rec_media_res,
            "use_gemini_batch": True,
            "use_context_caching": True,
        },
        "estimated_cost_usd": {
            "canary_live_usd": round(len(canary) * per_page_batch_usd * 2.0, 2),
            "full_book_gemini_batch_usd": est_batch_total,
            "full_book_live_sync_usd": est_live_total,
        },
        "canary_pages": canary,
        "canary_cli_flag": ",".join(str(p) for p in canary),
    }


def _select_stratified_canary(
    *,
    total_pages: int,
    target: int,
    toc_pages: list[int],
    chapter_pages: list[int],
    footnote_pages: list[int],
    rule_heavy_pages: list[tuple[int, int]],
    table_cue_pages: list[int],
    diacritic_pages: list[tuple[int, int]],
    plate_pages: list[int] | None = None,
    index_pages: list[int],
) -> list[int]:
    chosen: list[int] = []

    def _add(p: int | None) -> None:
        if p is not None and 1 <= p <= total_pages and p not in chosen and len(chosen) < target:
            chosen.append(p)

    # 1. Outer flyleaf / title leaf (tests library stamp residue filtering)
    _add(1)
    if total_pages >= 5:
        _add(min(5, total_pages))
    # 2. TOC
    if toc_pages:
        _add(toc_pages[0])
    # 3. Early chapter start
    if chapter_pages:
        _add(chapter_pages[0])
    # 4. Densest ruled / statistical table pages
    for p, _ in sorted(rule_heavy_pages, key=lambda item: item[1], reverse=True)[:2]:
        _add(p)
    if table_cue_pages:
        _add(table_cue_pages[len(table_cue_pages) // 2])
    # 5. Footnote apparatus sample
    if footnote_pages:
        _add(footnote_pages[len(footnote_pages) // 2])
    # 6. Diacritic-dense page
    for p, _ in sorted(diacritic_pages, key=lambda item: item[1], reverse=True)[:1]:
        _add(p)
    # 6b. Plate / map / illustration page if detected
    if plate_pages:
        _add(plate_pages[0])
    # 7. Index / backmatter
    if index_pages:
        _add(index_pages[0])

    # Fill any remaining slots with evenly spaced interior pages
    if len(chosen) < target:
        step = max(1, total_pages // (target + 1))
        for p in range(step, total_pages + 1, step):
            _add(p)
            if len(chosen) >= target:
                break
        for p in range(1, total_pages + 1):
            _add(p)
            if len(chosen) >= target:
                break

    return sorted(chosen)


# --- Gate 3: 100-Point Quantitative Edition Quality Scorer ---


def score_edition_rubric(ast_doc: dict[str, Any]) -> dict[str, Any]:
    """Compute the objective 0–100 Edition Quality Score across the 4 scholarly pillars
    defined in `docs/DIGITIZATION_RUBRIC.md`.
    """
    q_sum = ast_doc.get("quality_summary") or {}
    readiness = q_sum.get("readiness") or {}
    items = q_sum.get("review_items") or []
    sections = ast_doc.get("sections") or []
    tables_idx = ast_doc.get("tables_index") or []

    by_code: Counter[str] = Counter(str(it.get("category") or it.get("code") or "") for it in items)
    critical_count = sum(1 for it in items if it.get("severity") == "critical")
    failed_pages = [
        int(it["page_number"]) for it in items if (it.get("category") or it.get("code")) == "fail_closed_page"
    ]

    # Pillar 1: Structural & Page Completeness (25 pts)
    p1 = 25.0
    p1_deductions: list[str] = []
    if failed_pages:
        p1 -= 15.0
        p1_deductions.append(f"-15.0: {len(failed_pages)} fail-closed/missing page(s) {failed_pages[:5]}")
    empty_secs = sum(1 for s in sections if not s.get("nodes"))
    if not sections or empty_secs > 0:
        ded = min(5.0, 2.5 * max(1, empty_secs))
        p1 -= ded
        p1_deductions.append(f"-{ded:.1f}: {empty_secs} empty section(s)")
    zigzags = by_code.get("column_reading_order_zigzag", 0) + by_code.get("column_zigzag_order", 0)
    if zigzags:
        ded = min(5.0, 2.0 * zigzags)
        p1 -= ded
        p1_deductions.append(f"-{ded:.1f}: {zigzags} multi-column zig-zag reading order warning(s)")
    omissions = by_code.get("suspected_text_omission", 0)
    if omissions:
        ded = min(12.0, 3.0 * omissions)
        p1 -= ded
        p1_deductions.append(f"-{ded:.1f}: {omissions} suspected text omission page(s) vs. OCR witness")
    compiled_defects = by_code.get("compiled_edition_defect", 0)
    if compiled_defects:
        ded = min(15.0, 5.0 * compiled_defects)
        p1 -= ded
        p1_deductions.append(f"-{ded:.1f}: {compiled_defects} post-compile output verification defect(s)")
    p1 = max(0.0, round(p1, 1))

    # Pillar 2: Scholarly Apparatus & Continuation Fidelity (25 pts)
    p2 = 25.0
    p2_deductions: list[str] = []
    fn_mismatch = by_code.get("footnote_marker_mismatch", 0) + by_code.get("unlabelled_footnote", 0)
    if fn_mismatch:
        ded = min(15.0, 3.0 * fn_mismatch)
        p2 -= ded
        p2_deductions.append(f"-{ded:.1f}: {fn_mismatch} unresolved footnote callout/body mismatch(es)")
    p2 = max(0.0, round(p2, 1))

    # Pillar 3: Tabular & Numerical Accuracy (25 pts)
    p3 = 25.0
    p3_deductions: list[str] = []
    if tables_idx:
        blind_conflicts = by_code.get("table_blind_total_disagreement", 0) + by_code.get(
            "table_blind_strip_conflict", 0
        )
        tot_mismatch = by_code.get("table_total_mismatch", 0)
        ocr_digits = by_code.get("table_suspect_ocr_digit", 0)
        ragged = by_code.get("table_ragged_columns", 0) + by_code.get("table_header_ragged", 0)
        collapsed = by_code.get("table_collapsed_rows", 0)
        if blind_conflicts:
            ded = min(15.0, 5.0 * blind_conflicts)
            p3 -= ded
            p3_deductions.append(f"-{ded:.1f}: {blind_conflicts} Blind Totals Strip disagreement(s)")
        if tot_mismatch:
            ded = min(12.0, 4.0 * tot_mismatch)
            p3 -= ded
            p3_deductions.append(f"-{ded:.1f}: {tot_mismatch} column total arithmetic mismatch(es)")
        if ocr_digits:
            ded = min(5.0, 2.0 * ocr_digits)
            p3 -= ded
            p3_deductions.append(f"-{ded:.1f}: {ocr_digits} suspect OCR digit confusion(s)")
        if collapsed:
            ded = min(12.0, 4.0 * collapsed)
            p3 -= ded
            p3_deductions.append(f"-{ded:.1f}: {collapsed} collapsed/jammed table row warning(s)")
        if ragged:
            ded = min(5.0, 1.5 * ragged)
            p3 -= ded
            p3_deductions.append(f"-{ded:.1f}: {ragged} ragged table geometry warning(s)")
    p3 = max(0.0, round(p3, 1))

    # Pillar 4: Orthographic, Script & Diacritic Fidelity (25 pts)
    p4 = 25.0
    p4_deductions: list[str] = []
    script_leaks = (
        by_code.get("script_anomaly", 0)
        + by_code.get("undeclared_script_leak", 0)
        + by_code.get("impossible_transliteration_letter", 0)
    )
    indic_garble = (
        by_code.get("script_garble", 0) + by_code.get("garbled_indic_marks", 0) + by_code.get("fused_indic_scripts", 0)
    )
    diac_drift = by_code.get("orthographic_diacritic_drift", 0)
    unclear_spans = by_code.get("unclear_ink_span", 0)
    if script_leaks:
        ded = min(10.0, 3.0 * script_leaks)
        p4 -= ded
        p4_deductions.append(f"-{ded:.1f}: {script_leaks} script/codepoint anomaly(ies)")
    if indic_garble:
        ded = min(8.0, 2.0 * indic_garble)
        p4 -= ded
        p4_deductions.append(f"-{ded:.1f}: {indic_garble} combining-mark garble sequence(s)")
    if diac_drift:
        ded = min(10.0, 2.0 * diac_drift)
        p4 -= ded
        p4_deductions.append(f"-{ded:.1f}: {diac_drift} intra-book diacritic drift cluster(s)")
    if unclear_spans:
        ded = min(5.0, round(unclear_spans / 5.0, 1))
        if ded > 0:
            p4 -= ded
            p4_deductions.append(f"-{ded:.1f}: {unclear_spans} `<unclear>` ink span(s) awaiting scan check")
    p4 = max(0.0, round(p4, 1))

    total_score = round(p1 + p2 + p3 + p4, 1)
    ext_cnt = max(1, int(readiness.get("extracted_page_count") or 0))
    ver_cnt = int(readiness.get("human_verified_page_count") or 0)
    scan_cnt = int(readiness.get("reread_page_count") or 0)
    proof_cov = round(ver_cnt / ext_cnt, 4) if readiness.get("extracted_page_count") else 0.0
    audit_cov = round(scan_cnt / ext_cnt, 4) if readiness.get("extracted_page_count") else 0.0

    if critical_count > 0 or failed_pages or total_score < 70.0:
        recommended_gate = "blocked_draft"
    elif readiness.get("source_certified_ready") and total_score >= 96.0:
        recommended_gate = "source_certified"
    elif readiness.get("machine_checked_ready") and total_score >= 95.0:
        recommended_gate = "machine_checked"
    else:
        recommended_gate = "community"

    next_actions: list[str] = []
    if failed_pages:
        next_actions.append(f"Re-extract fail-closed pages: {failed_pages[:10]}")
    if omissions:
        next_actions.append(f"Audit {omissions} page(s) flagged for low alphabetic coverage vs. OCR witness.")
    if (
        by_code.get("table_blind_total_disagreement")
        or by_code.get("table_total_mismatch")
        or by_code.get("table_suspect_ocr_digit")
        or by_code.get("table_collapsed_rows")
        or by_code.get("table_ragged_columns")
    ):
        next_actions.append(
            "Inspect flagged statistical table cells via akshara review-sheets or Akshara Proofing Studio."
        )
    if fn_mismatch:
        next_actions.append(f"Resolve {fn_mismatch} unmatched footnote marker(s) via anchor-matched corrections.")
    if diac_drift:
        next_actions.append(f"Standardize or verify {diac_drift} proper-noun diacritic drift cluster(s).")
    if not next_actions and recommended_gate == "machine_checked":
        next_actions.append(
            f"Ready to ship as Machine-Checked Edition (no open validator hotspots; {audit_cov * 100.0:.1f}% of pages re-read; {proof_cov * 100.0:.1f}% verified by a person toward Source-Certified)."
        )
    elif not next_actions and recommended_gate != "source_certified":
        next_actions.append(
            f"Ready to ship as Community Edition! Human page-proof coverage is {proof_cov * 100.0:.1f}% (pages re-read {audit_cov * 100.0:.1f}%) toward Source-Certified."
        )

    return {
        "version": "rubric-v2",
        "book_id": ast_doc.get("book_id"),
        "run_id": ast_doc.get("run_id"),
        "total_score": total_score,
        "max_score": 100.0,
        "recommended_gate": recommended_gate,
        "pillars": {
            "structural_completeness": {"score": p1, "max": 25.0, "deductions": p1_deductions},
            "apparatus_fidelity": {"score": p2, "max": 25.0, "deductions": p2_deductions},
            "tabular_accuracy": {"score": p3, "max": 25.0, "deductions": p3_deductions},
            "orthographic_fidelity": {"score": p4, "max": 25.0, "deductions": p4_deductions},
        },
        "issue_counts_by_code": dict(by_code),
        "human_proof_coverage": proof_cov,
        "scan_audit_coverage": audit_cov,
        "next_actions": next_actions,
    }

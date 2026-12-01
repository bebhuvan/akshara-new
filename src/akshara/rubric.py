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
_PLATE_CAPTION_RE = re.compile(r"\b(?:plate|fig\.|illustration|map\s+of)\b", re.IGNORECASE)


def _record_page_text_cues(
    txt: str,
    pnum: int,
    total_pages: int,
    acc: dict[str, Any],
) -> None:
    hist = script_histogram(txt)
    for sc, cnt in hist.items():
        acc["total_alpha_chars"] += cnt
        if sc != "latin":
            acc["non_latin_script_chars"][sc] += cnt
    diac_cnt = sum(1 for ch in txt if ch in TRANSLITERATION_LATIN)
    if diac_cnt >= 5:
        acc["diacritic_pages"].append((pnum, diac_cnt))
    if TABLE_CUE_RE.search(txt):
        acc["table_cue_pages"].append(pnum)
    if FOOTNOTE_CUE_RE.search(txt):
        acc["footnote_cue_pages"].append(pnum)
    if pnum <= min(30, total_pages) and TOC_CUE_RE.search(txt):
        acc["toc_pages"].append(pnum)
    if CHAPTER_CUE_RE.search(txt):
        acc["chapter_pages"].append(pnum)
    if pnum >= max(1, int(total_pages * 0.8)) and INDEX_CUE_RE.search(txt):
        acc["index_pages"].append(pnum)
    if _PLATE_CAPTION_RE.search(txt) and len(txt.strip()) <= 260:
        acc["plate_candidate_pages"].append(pnum)


def _record_sampled_ink_signals(doc: fitz.Document, page: fitz.Page, pnum: int, acc: dict[str, Any]) -> None:
    opt = inspect_page_optical_dpi(page)
    if opt.get("optical_dpi") is not None:
        acc["optical_dpis"].append(float(opt["optical_dpi"]))
    if opt.get("is_mrc_derivative"):
        acc["mrc_split_pages"].append(pnum)
    if opt.get("is_bitonal_1bit"):
        acc["bitonal_1bit_pages"].append(pnum)
    if opt.get("uses_jbig2"):
        acc["jbig2_pages"].append(pnum)
    plate_pages: list[int] = acc["plate_candidate_pages"]
    if opt.get("large_illustration_count", 0) > 0 and pnum not in plate_pages:
        plate_pages.append(pnum)
    pf = preflight_page(doc, pnum)
    if pf.is_blank_or_tissue:
        acc["blank_pages"].append(pnum)
    elif pf.witness_char_count < 90 and pf.global_ink_ratio >= 0.06 and pnum > 4 and pnum not in plate_pages:
        plate_pages.append(pnum)


def _format_source_quality_warning(
    *,
    is_originals_pdf: bool,
    bitonal_1bit_pages: list[int],
    jbig2_pages: list[int],
    mrc_split_pages: list[int],
    median_optical_dpi: float | None,
) -> str | None:
    if is_originals_pdf:
        return None
    if bitonal_1bit_pages:
        jbig2_risk = (
            f" JBIG2 compression found on pages {jbig2_pages[:6]}: in lossy mode it can store one digit's shape for "
            "another ('8' as '3'), so treat digits as suspect."
            if jbig2_pages
            else ""
        )
        return (
            "1-bit black-and-white derivative scan PDF detected "
            f"(sample pages={bitonal_1bit_pages[:6]}, median optical DPI={median_optical_dpi}): faint strokes, "
            f"accents and dots may be lost.{jbig2_risk} "
            "Run `akshara fetch-archive <book_id> --archive-id <id>` (or `prepare-source`) to rebuild from grayscale/color `_jp2.zip` camera scans before extraction."
        )
    if jbig2_pages:
        return (
            f"JBIG2 compression found on pages {jbig2_pages[:6]}: in lossy mode it can store one digit's shape "
            "for another ('8' as '3'), so treat digits as suspect. Run `akshara fetch-archive <book_id> --archive-id <id>` "
            "(or `prepare-source`) to overlay clean `_jp2.zip` camera scans before spending VLM credits."
        )
    if mrc_split_pages or (median_optical_dpi is not None and median_optical_dpi < 210.0):
        return (
            "Derivative MRC/low-DPI scan PDF detected "
            f"(median optical DPI={median_optical_dpi}, MRC sample pages={mrc_split_pages[:6]}). "
            "Run `akshara fetch-archive <book_id> --archive-id <id>` (or `prepare-source`) to overlay clean `_jp2.zip` camera scans before spending VLM credits."
        )
    return None


def _classify_pdf_complexity(
    *,
    total_pages: int,
    non_latin_ratio: float,
    diacritic_page_count: int,
    footnote_page_count: int,
    estimated_table_pages: int,
    has_landscape_pages: bool,
) -> tuple[str, str, str, int, float]:
    # Classify C1 - C4 aligned with the reader profiles in `reader_profiles.py` (DECISIONS.md D15, D16, D28)
    if non_latin_ratio >= 0.20:
        return ("C4", "Primary Indic / Multi-Script Typography", "gemini-4-hydrogen", 350, 0.0190)
    if diacritic_page_count >= max(5, total_pages // 15) and footnote_page_count >= max(8, total_pages // 12):
        return ("C3", "Polyglot Indology & Heavy Apparatus", "gemini-4-hydrogen", 300, 0.0190)
    if estimated_table_pages >= 4 or has_landscape_pages:
        return (
            "C2",
            "Statistical & Colonial Ledger (Indian Economic History)",
            "gemini-4-hydrogen",
            300,
            0.0190,
        )
    return ("C1", "Clean Historical Prose", "gemini-3.8-flash", 300, 0.0040)


def profile_pdf_and_select_canary(
    pdf_path: str | Path,
    *,
    target_canary_pages: int = 10,
) -> dict[str, Any]:
    """Deterministically profile a PDF, classify complexity `C1`–`C4`, estimate Batch spend,
    and select a stratified canary sample before running VLM extraction.
    """
    src = Path(pdf_path)
    acc: dict[str, Any] = {
        "blank_pages": [],
        "landscape_pages": [],
        "rule_heavy_pages": [],
        "table_cue_pages": [],
        "diacritic_pages": [],
        "footnote_cue_pages": [],
        "toc_pages": [],
        "chapter_pages": [],
        "index_pages": [],
        "plate_candidate_pages": [],
        "mrc_split_pages": [],
        "bitonal_1bit_pages": [],
        "jbig2_pages": [],
        "optical_dpis": [],
        "non_latin_script_chars": Counter(),
        "total_alpha_chars": 0,
    }

    doc = fitz.open(src)
    try:
        total_pages = doc.page_count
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
            if page.rect.width > page.rect.height * 1.08:
                acc["landscape_pages"].append(pnum)
            try:
                drawings_count = len(page.get_drawings())
            except Exception:
                drawings_count = 0
            if drawings_count >= 18:
                acc["rule_heavy_pages"].append((pnum, drawings_count))
            txt = page.get_text("text") or ""
            if txt:
                _record_page_text_cues(txt, pnum, total_pages, acc)
            if pnum in ink_sample_set:
                _record_sampled_ink_signals(doc, page, pnum, acc)
    finally:
        doc.close()

    sorted_dpis = sorted(acc["optical_dpis"])
    median_optical_dpi = round(sorted_dpis[len(sorted_dpis) // 2], 1) if sorted_dpis else None
    source_quality_warning = _format_source_quality_warning(
        is_originals_pdf=src.name.endswith(".originals.pdf"),
        bitonal_1bit_pages=acc["bitonal_1bit_pages"],
        jbig2_pages=acc["jbig2_pages"],
        mrc_split_pages=acc["mrc_split_pages"],
        median_optical_dpi=median_optical_dpi,
    )

    non_latin_chars: Counter[str] = acc["non_latin_script_chars"]
    non_latin_ratio = sum(non_latin_chars.values()) / max(1, acc["total_alpha_chars"])
    estimated_table_pages = len({p for p, _ in acc["rule_heavy_pages"]} | set(acc["table_cue_pages"]))

    complexity_class, archetype, rec_model, rec_dpi, per_page_batch_usd = _classify_pdf_complexity(
        total_pages=total_pages,
        non_latin_ratio=non_latin_ratio,
        diacritic_page_count=len(acc["diacritic_pages"]),
        footnote_page_count=len(acc["footnote_cue_pages"]),
        estimated_table_pages=estimated_table_pages,
        has_landscape_pages=bool(acc["landscape_pages"]),
    )

    canary = _select_stratified_canary(
        total_pages=total_pages,
        target=max(4, min(target_canary_pages, total_pages)),
        toc_pages=acc["toc_pages"],
        chapter_pages=acc["chapter_pages"],
        footnote_pages=acc["footnote_cue_pages"],
        rule_heavy_pages=acc["rule_heavy_pages"],
        table_cue_pages=acc["table_cue_pages"],
        diacritic_pages=acc["diacritic_pages"],
        plate_pages=acc["plate_candidate_pages"],
        index_pages=acc["index_pages"],
    )

    est_batch_total = round(total_pages * per_page_batch_usd, 2)
    return {
        "pdf_path": str(src),
        "page_count": total_pages,
        "complexity_class": complexity_class,
        "archetype": archetype,
        "source_quality_warning": source_quality_warning,
        "signals": {
            "median_optical_dpi": median_optical_dpi,
            "sampled_mrc_derivative_pages": acc["mrc_split_pages"][:10],
            "sampled_blank_or_tissue_pages": acc["blank_pages"],
            "landscape_pages": acc["landscape_pages"][:20],
            "plate_candidate_pages": acc["plate_candidate_pages"][:20],
            "rule_heavy_page_count": len(acc["rule_heavy_pages"]),
            "table_cue_page_count": len(acc["table_cue_pages"]),
            "diacritic_dense_page_count": len(acc["diacritic_pages"]),
            "footnote_cue_page_count": len(acc["footnote_cue_pages"]),
            "non_latin_script_ratio": round(non_latin_ratio, 4),
            "non_latin_scripts": dict(non_latin_chars),
        },
        "recommended_pipeline": {
            "primary_model": rec_model,
            "dpi": rec_dpi,
            "thinking_level": "low",
            "media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH",
            "use_gemini_batch": True,
            "use_context_caching": True,
        },
        "estimated_cost_usd": {
            "canary_live_usd": round(len(canary) * per_page_batch_usd * 2.0, 2),
            "full_book_gemini_batch_usd": est_batch_total,
            "full_book_live_sync_usd": round(est_batch_total * 1.9, 2),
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

    # Outer flyleaf / title leaf tests library stamp residue filtering
    _add(1)
    if total_pages >= 5:
        _add(min(5, total_pages))
    if toc_pages:
        _add(toc_pages[0])
    if chapter_pages:
        _add(chapter_pages[0])
    for p, _ in sorted(rule_heavy_pages, key=lambda item: item[1], reverse=True)[:2]:
        _add(p)
    if table_cue_pages:
        _add(table_cue_pages[len(table_cue_pages) // 2])
    if footnote_pages:
        _add(footnote_pages[len(footnote_pages) // 2])
    for p, _ in sorted(diacritic_pages, key=lambda item: item[1], reverse=True)[:1]:
        _add(p)
    if plate_pages:
        _add(plate_pages[0])
    if index_pages:
        _add(index_pages[0])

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


def _score_structural_pillar(
    sections: list[dict[str, Any]],
    failed_pages: list[int],
    by_code: Counter[str],
) -> tuple[float, list[str]]:
    score = 25.0
    deductions: list[str] = []
    if failed_pages:
        score -= 15.0
        deductions.append(f"-15.0: {len(failed_pages)} fail-closed/missing page(s) {failed_pages[:5]}")
    empty_secs = sum(1 for s in sections if not s.get("nodes"))
    if not sections or empty_secs > 0:
        ded = min(5.0, 2.5 * max(1, empty_secs))
        score -= ded
        deductions.append(f"-{ded:.1f}: {empty_secs} empty section(s)")
    zigzags = by_code.get("column_reading_order_zigzag", 0) + by_code.get("column_zigzag_order", 0)
    if zigzags:
        ded = min(5.0, 2.0 * zigzags)
        score -= ded
        deductions.append(f"-{ded:.1f}: {zigzags} multi-column zig-zag reading order warning(s)")
    omissions = by_code.get("suspected_text_omission", 0)
    if omissions:
        ded = min(12.0, 3.0 * omissions)
        score -= ded
        deductions.append(f"-{ded:.1f}: {omissions} suspected text omission page(s) vs. OCR witness")
    compiled_defects = by_code.get("compiled_edition_defect", 0)
    if compiled_defects:
        ded = min(15.0, 5.0 * compiled_defects)
        score -= ded
        deductions.append(f"-{ded:.1f}: {compiled_defects} post-compile output verification defect(s)")
    return max(0.0, round(score, 1)), deductions


def _score_tabular_pillar(tables_idx: list[Any], by_code: Counter[str]) -> tuple[float, list[str]]:
    score = 25.0
    deductions: list[str] = []
    if not tables_idx:
        return score, deductions
    blind_conflicts = by_code.get("table_blind_total_disagreement", 0) + by_code.get("table_blind_strip_conflict", 0)
    tot_mismatch = by_code.get("table_total_mismatch", 0)
    ocr_digits = by_code.get("table_suspect_ocr_digit", 0)
    collapsed = by_code.get("table_collapsed_rows", 0)
    ragged = by_code.get("table_ragged_columns", 0) + by_code.get("table_header_ragged", 0)
    for cnt, cap, mult, label in (
        (blind_conflicts, 15.0, 5.0, "Blind Totals Strip disagreement(s)"),
        (tot_mismatch, 12.0, 4.0, "column total arithmetic mismatch(es)"),
        (ocr_digits, 5.0, 2.0, "suspect OCR digit confusion(s)"),
        (collapsed, 12.0, 4.0, "collapsed/jammed table row warning(s)"),
        (ragged, 5.0, 1.5, "ragged table geometry warning(s)"),
    ):
        if cnt:
            ded = min(cap, mult * cnt)
            score -= ded
            deductions.append(f"-{ded:.1f}: {cnt} {label}")
    return max(0.0, round(score, 1)), deductions


def _score_orthographic_pillar(by_code: Counter[str]) -> tuple[float, list[str]]:
    score = 25.0
    deductions: list[str] = []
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
    for cnt, cap, mult, label in (
        (script_leaks, 10.0, 3.0, "script/codepoint anomaly(ies)"),
        (indic_garble, 8.0, 2.0, "combining-mark garble sequence(s)"),
        (diac_drift, 10.0, 2.0, "intra-book diacritic drift cluster(s)"),
    ):
        if cnt:
            ded = min(cap, mult * cnt)
            score -= ded
            deductions.append(f"-{ded:.1f}: {cnt} {label}")
    if unclear_spans:
        ded = min(5.0, round(unclear_spans / 5.0, 1))
        if ded > 0:
            score -= ded
            deductions.append(f"-{ded:.1f}: {unclear_spans} `<unclear>` ink span(s) awaiting scan check")
    return max(0.0, round(score, 1)), deductions


def _build_rubric_next_actions(
    *,
    failed_pages: list[int],
    by_code: Counter[str],
    fn_mismatch: int,
    recommended_gate: str,
    proof_cov: float,
    audit_cov: float,
) -> list[str]:
    actions: list[str] = []
    if failed_pages:
        actions.append(f"Re-extract fail-closed pages: {failed_pages[:10]}")
    omissions = by_code.get("suspected_text_omission", 0)
    if omissions:
        actions.append(f"Audit {omissions} page(s) flagged for low alphabetic coverage vs. OCR witness.")
    table_issue_codes = (
        "table_blind_total_disagreement",
        "table_total_mismatch",
        "table_suspect_ocr_digit",
        "table_collapsed_rows",
        "table_ragged_columns",
    )
    if any(by_code.get(code) for code in table_issue_codes):
        actions.append("Inspect flagged statistical table cells via akshara review-sheets or Akshara Proofing Studio.")
    if fn_mismatch:
        actions.append(f"Resolve {fn_mismatch} unmatched footnote marker(s) via anchor-matched corrections.")
    diac_drift = by_code.get("orthographic_diacritic_drift", 0)
    if diac_drift:
        actions.append(f"Standardize or verify {diac_drift} proper-noun diacritic drift cluster(s).")
    if not actions and recommended_gate == "machine_checked":
        actions.append(
            f"Ready to ship as Machine-Checked Edition (no open validator hotspots; {audit_cov * 100.0:.1f}% of pages re-read; {proof_cov * 100.0:.1f}% verified by a person toward Source-Certified)."
        )
    elif not actions and recommended_gate != "source_certified":
        actions.append(
            f"Ready to ship as Community Edition! Human page-proof coverage is {proof_cov * 100.0:.1f}% (pages re-read {audit_cov * 100.0:.1f}%) toward Source-Certified."
        )
    return actions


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

    p1, p1_deductions = _score_structural_pillar(sections, failed_pages, by_code)

    p2 = 25.0
    p2_deductions: list[str] = []
    fn_mismatch = by_code.get("footnote_marker_mismatch", 0) + by_code.get("unlabelled_footnote", 0)
    if fn_mismatch:
        ded = min(15.0, 3.0 * fn_mismatch)
        p2 = max(0.0, round(p2 - ded, 1))
        p2_deductions.append(f"-{ded:.1f}: {fn_mismatch} unresolved footnote callout/body mismatch(es)")

    p3, p3_deductions = _score_tabular_pillar(tables_idx, by_code)
    p4, p4_deductions = _score_orthographic_pillar(by_code)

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

    next_actions = _build_rubric_next_actions(
        failed_pages=failed_pages,
        by_code=by_code,
        fn_mismatch=fn_mismatch,
        recommended_gate=recommended_gate,
        proof_cov=proof_cov,
        audit_cov=audit_cov,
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

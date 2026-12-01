"""4-Axis Edition Taxonomy & Honest Provenance Metadata (`taxonomy-v1`).

Derives machine-verifiable tier contracts, verification provenance pills,
diplomatic/script profile tags, and archival scope tags from `BookConfig`,
`BlockIR` page provenance, and `BookAST`.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from akshara.core.config import BookConfig
from akshara.ir.types import ReviewCategory

_TIER_CONTRACTS: dict[str, tuple[str, str]] = {
    "source_certified": (
        "Source-Certified",
        (
            "100/100 rubric score, zero open validator hotspots, and 100% of "
            "extracted pages verified against the scan by a named human reviewer."
        ),
    ),
    "machine_checked": (
        "Machine-Checked",
        (
            "100/100 rubric score and zero open validator hotspots across structure, "
            "apparatus, table arithmetic, and orthography; flagged anomalies resolved "
            "or confirmed on scan crops."
        ),
    ),
    "community": (
        "Community Edition",
        (
            "Complete, readable edition scoring 70+ with open validator review items "
            "linked to exact page scans in the Proofing Workbench."
        ),
    ),
    "blocked": (
        "Working Draft",
        "Draft edition with unresolved structural or orthographic issues awaiting triage.",
    ),
}

_MODEL_DISPLAY_NAMES: dict[str, str] = {
    "gemini-4-neon": "Gemini 4 Neon",
    "gemini-4-hydrogen": "Gemini 4 Hydrogen",
    "gemini-3.8-flash": "Gemini 3.8 Flash",
    "gemini-3.6-flash": "Gemini 3.6 Flash",
}

_SCRIPT_DISPLAY_NAMES: dict[str, str] = {
    "latin": "Script: Latin",
    "arabic": "Script: Perso-Arabic",
    "devanagari": "Script: Devanagari",
    "bengali": "Script: Bengali",
    "tamil": "Script: Tamil",
    "greek": "Script: Greek",
    "gujarati": "Script: Gujarati",
    "kannada": "Script: Kannada",
    "malayalam": "Script: Malayalam",
    "telugu": "Script: Telugu",
    "oriya": "Script: Odia",
}

_RECORD_TYPE_SLUG_KEYWORDS = (
    "eic",
    "factories",
    "travels",
    "fryer",
    "oevington",
    "roe",
    "jourdain",
    "mundy",
    "bowrey",
    "hedges",
    "master",
)

_DIACRITIC_LETTER_RE = re.compile(r"[\u00C0-\u024F\u1E00-\u1EFF]")

_TABLE_OPEN_FLAG_CATEGORIES: frozenset[str] = frozenset(
    {
        ReviewCategory.TABLE_TOTAL_MISMATCH,
        ReviewCategory.TABLE_BLIND_TOTAL_DISAGREEMENT,
        ReviewCategory.TABLE_COLLAPSED_ROWS,
        ReviewCategory.TABLE_SUSPECT_OCR_DIGIT,
        ReviewCategory.TABLE_RAGGED_COLUMNS,
    }
)
_TABLE_CONFIRMED_CATEGORIES: frozenset[str] = frozenset(
    {
        ReviewCategory.TABLE_COMPOSITOR_ARITHMETIC_VARIANT,
        ReviewCategory.TABLE_BLIND_TOTAL_CONFIRMED,
    }
)


def _scan_section_signals(sections: list[dict[str, Any]]) -> tuple[int, int, bool, bool]:
    """Single pass over AST sections returning `(footnotes, margin_notes, has_index, diacritic_dense)`."""
    footnotes = 0
    margin_notes = 0
    has_index = False
    diacritic_hits = 0

    def _accumulate_diacritics(text: str) -> None:
        nonlocal diacritic_hits
        if diacritic_hits < 25 and text:
            diacritic_hits += len(_DIACRITIC_LETTER_RE.findall(text))

    for sec in sections:
        sec_fns = sec.get("footnotes") or []
        footnotes += len(sec_fns)
        if diacritic_hits < 25:
            for fn in sec_fns:
                _accumulate_diacritics(str(fn.get("tagged_text") or ""))
                if diacritic_hits >= 25:
                    break

        for node in sec.get("nodes") or []:
            kind = node.get("kind")
            if kind == "index_entry":
                has_index = True
            margin_notes += len(node.get("margin_notes") or [])
            if diacritic_hits < 25:
                if kind == "table":
                    _accumulate_diacritics(str(node.get("caption_tagged") or node.get("caption") or ""))
                    for row in [*(node.get("header_rows") or []), *(node.get("body_rows") or [])]:
                        for cell in row.get("cells") or []:
                            _accumulate_diacritics(str(cell.get("plain_text") or cell.get("tagged_text") or ""))
                else:
                    _accumulate_diacritics(str(node.get("tagged_text") or node.get("plain_text") or ""))
                    for mn in node.get("margin_notes") or []:
                        _accumulate_diacritics(str(mn.get("tagged_text") or ""))

    return footnotes, margin_notes, has_index, diacritic_hits >= 25


def _derive_reader_tag(
    *,
    book: BookConfig | None,
    envelope: dict[str, Any] | None,
    ast_doc: dict[str, Any],
    ext_cnt: int,
) -> dict[str, str]:
    extracted = [p for p in ((envelope or {}).get("pages") or []) if p.get("status") == "extracted"]
    models = Counter(str((p.get("provenance") or {}).get("model") or "unknown") for p in extracted)

    run_id = str(ast_doc.get("run_id") or (book.active_run_id if book else "") or "")
    if not models:
        low_run = run_id.lower()
        if "hydrogen" in low_run or low_run.startswith("g4-"):
            primary_model = "gemini-4-hydrogen"
        elif "g38" in low_run or "flash" in low_run:
            primary_model = "gemini-3.8-flash"
        else:
            primary_model = "legacy_import"
        breakdown = f"{primary_model} ({ext_cnt} pp.)" if ext_cnt else primary_model
    else:
        primary_model = models.most_common(1)[0][0]
        total_ext = len(extracted)
        breakdown = ", ".join(f"{m} ({n}/{total_ext} pp.)" for m, n in models.most_common())

    profile = str((book.extraction_overrides or {}).get("reader_profile") or "") if book else ""
    if primary_model in _MODEL_DISPLAY_NAMES:
        label = f"Read: {_MODEL_DISPLAY_NAMES[primary_model]}"
    elif primary_model in {"legacy_import", "unknown"} or "qwen" in primary_model.lower():
        label = "Read: Archival Import"
    else:
        label = f"Read: {primary_model}"

    detail = f"Models: {breakdown}" + (f" · reader_profile={profile}" if profile else "")
    return {
        "id": f"reader:{primary_model}",
        "axis": "provenance",
        "label": label,
        "detail": detail,
    }


def _format_subject(raw_subject: str) -> str:
    cleaned = raw_subject.strip().replace("_", " ")
    if not cleaned:
        return ""
    if "_" in raw_subject or cleaned.islower():
        return cleaned.title()
    return cleaned


def build_edition_taxonomy(
    *,
    book: BookConfig | None,
    envelope: dict[str, Any] | None,
    ast_doc: dict[str, Any],
) -> dict[str, Any]:
    """Build 4-axis machine-derived edition taxonomy and verification provenance tags."""
    book_id = str(ast_doc.get("book_id") or (book.book_id if book else "") or "")
    tier_code = str(ast_doc.get("edition_tier") or "community")
    tier_label, tier_contract = _TIER_CONTRACTS.get(tier_code, _TIER_CONTRACTS["community"])

    meta = ast_doc.get("metadata") or {}
    q_sum = ast_doc.get("quality_summary") or {}
    readiness = q_sum.get("readiness") or {}
    review_items = q_sum.get("review_items") or []
    corr_report = q_sum.get("corrections") or {}
    tables_index = ast_doc.get("tables_index") or []
    figures_index = ast_doc.get("figures_index") or []
    sections = ast_doc.get("sections") or []

    ext_cnt = int(readiness.get("extracted_page_count") or meta.get("page_count") or 0)
    reread_cnt = int(readiness.get("reread_page_count") or 0)
    machine_reread_cnt = int(readiness.get("machine_reread_page_count") or 0)
    human_cnt = int(readiness.get("human_verified_page_count") or 0)
    p1_cnt = int(readiness.get("p1_proofed_page_count") or 0)
    applied_corr = int(corr_report.get("applied") or 0)

    # Axis B: Provenance & Verification tags
    provenance_tags: list[dict[str, str]] = [
        _derive_reader_tag(book=book, envelope=envelope, ast_doc=ast_doc, ext_cnt=ext_cnt),
    ]

    src_pdf = str(book.source_pdf or "") if book else ""
    if src_pdf.endswith(".originals.pdf"):
        provenance_tags.append(
            {
                "id": "source:jp2_originals",
                "axis": "provenance",
                "label": "Source: Camera JP2 Originals",
                "detail": src_pdf,
            }
        )
    else:
        provenance_tags.append(
            {
                "id": "source:archival_pdf",
                "axis": "provenance",
                "label": "Source: Archival PDF",
                "detail": src_pdf or "Internet Archive archival PDF witness",
            }
        )

    if reread_cnt > 0 or applied_corr > 0:
        if applied_corr > 0 and reread_cnt > 0:
            triage_lbl = f"Scan-Triaged: {applied_corr} fixes · {reread_cnt} pp. checked"
        elif reread_cnt > 0:
            triage_lbl = f"Scan-Triaged: {reread_cnt} pp. checked"
        else:
            triage_lbl = f"Scan-Triaged: {applied_corr} fixes"
        provenance_tags.append(
            {
                "id": "audit:scan_triage",
                "axis": "provenance",
                "label": triage_lbl,
                "detail": (
                    f"{applied_corr} anchored emendation(s) applied; "
                    f"{machine_reread_cnt} machine re-read / scan-check page(s) in proof_ledger.json"
                ),
            }
        )

    if human_cnt == 0 and p1_cnt == 0:
        provenance_tags.append(
            {
                "id": "human:0pct",
                "axis": "provenance",
                "label": "Human Proofed: 0% (Machine + Scan-Crop Only)",
                "detail": f"0 of {ext_cnt} extracted pages signed off by a human reviewer",
            }
        )
    else:
        pct = round((human_cnt * 100.0 / ext_cnt), 1) if ext_cnt > 0 else 0.0
        two_person_cnt = int(readiness.get("two_person_verified_page_count") or 0)
        if two_person_cnt > 0:
            human_detail = (
                f"{human_cnt} of {ext_cnt} pages verified against scan ({two_person_cnt} by two independent reviewers)"
            )
        else:
            human_detail = f"{human_cnt} of {ext_cnt} pages verified against scan by a human reviewer"
        if p1_cnt:
            human_detail += f"; {p1_cnt} P1 proofed"
        provenance_tags.append(
            {
                "id": "human:complete" if ext_cnt > 0 and human_cnt == ext_cnt else "human:partial",
                "axis": "provenance",
                "label": f"Human Proofed: {human_cnt}/{ext_cnt} pp. ({pct:.0f}%)",
                "detail": human_detail,
            }
        )

    if tables_index:
        total_tables_list = [
            tbl
            for tbl in tables_index
            if ("body_rows" not in tbl) or any(r.get("role") == "total" for r in (tbl.get("body_rows") or []))
        ]
        if not total_tables_list:
            provenance_tags.append(
                {
                    "id": "tables:structured",
                    "axis": "provenance",
                    "label": f"Tables: {len(tables_index)} Structured (No Printed Totals)",
                    "detail": f"{len(tables_index)} structured table(s) extracted; none carry printed summation rows",
                }
            )
        else:
            flagged_pages = {
                int(it["page_number"])
                for it in review_items
                if it.get("category") in _TABLE_OPEN_FLAG_CATEGORIES and it.get("page_number") is not None
            }
            confirmed_variants = sum(1 for it in review_items if it.get("category") in _TABLE_CONFIRMED_CATEGORIES)
            clean_tables = sum(
                1
                for tbl in total_tables_list
                if not any(
                    p in flagged_pages
                    for p in range(
                        int(tbl.get("start_page") or 1),
                        int(tbl.get("end_page") or tbl.get("start_page") or 1) + 1,
                    )
                )
            )
            total_tables = len(total_tables_list)
            open_tables = total_tables - clean_tables
            t_details = [f"{clean_tables} of {total_tables} tables pass arithmetic & column checks"]
            if confirmed_variants:
                t_details.append(f"{confirmed_variants} printed compositor discrepancy(ies) confirmed on scan")
            if open_tables:
                t_details.append(f"{open_tables} flagged for scan review")
            provenance_tags.append(
                {
                    "id": "tables:arithmetic",
                    "axis": "provenance",
                    "label": f"Tables: {clean_tables}/{total_tables} Arithmetic-Checked",
                    "detail": "; ".join(t_details),
                }
            )

    # Axis C: Diplomatic & Script tags
    total_footnotes, margin_notes, has_linked_index, diacritic_dense = _scan_section_signals(sections)
    diplomatic_tags: list[dict[str, str]] = [
        {
            "id": "method:diplomatic",
            "axis": "diplomatic",
            "label": "Diplomatic Orthography",
            "detail": "Preserves printed historical spelling, ligatures, and scan-confirmed compositor variants",
        }
    ]

    raw_scripts = list(book.declared_scripts if book else meta.get("declared_scripts") or []) or ["Latin"]
    seen_script_ids: set[str] = set()
    for raw_sc in raw_scripts:
        norm_sc = str(raw_sc).strip().lower()
        if not norm_sc or norm_sc in seen_script_ids:
            continue
        seen_script_ids.add(norm_sc)
        sc_label = _SCRIPT_DISPLAY_NAMES.get(norm_sc, f"Script: {str(raw_sc).strip().title()}")
        diplomatic_tags.append(
            {
                "id": f"script:{norm_sc}",
                "axis": "diplomatic",
                "label": sc_label,
                "detail": f"Declared script: {sc_label.removeprefix('Script: ')}",
            }
        )

    if diacritic_dense:
        diplomatic_tags.append(
            {
                "id": "script:diacritics",
                "axis": "diplomatic",
                "label": "IAST / Diacritics",
                "detail": "Contains accented Romanization and scholarly transliteration diacritics",
            }
        )

    period_covered = str((book.period_covered if book else None) or meta.get("period_covered") or "").strip()
    if period_covered.startswith("16") and any(kw in book_id.lower() for kw in _RECORD_TYPE_SLUG_KEYWORDS):
        diplomatic_tags.append(
            {
                "id": "typography:17c_record_type",
                "axis": "diplomatic",
                "label": "17th-c. Record Type",
                "detail": "Reproduces early modern Record-Type contractions, superior letters, and period orthography",
            }
        )

    if len(tables_index) >= 10:
        diplomatic_tags.append(
            {
                "id": "genre:statistical_ledger",
                "axis": "diplomatic",
                "label": "Statistical Ledger",
                "detail": f"Contains {len(tables_index)} structured historical tables exported to CSV",
            }
        )

    if total_footnotes >= 15 or margin_notes > 0:
        diplomatic_tags.append(
            {
                "id": "apparatus:critical",
                "axis": "diplomatic",
                "label": "Critical Apparatus",
                "detail": f"Linked apparatus with {total_footnotes} footnotes and {margin_notes} margin/shoulder notes",
            }
        )

    # Axis D: Historical & Archival Metadata tags
    regions = [str(r).strip() for r in (book.regions if book else meta.get("regions") or []) if str(r).strip()]
    raw_subjects = [str(s).strip() for s in (book.subjects if book else meta.get("subjects") or []) if str(s).strip()]
    subjects = [fmt for s in raw_subjects if (fmt := _format_subject(s))]

    artifacts: list[str] = []
    if tables_index:
        artifacts.append(f"{len(tables_index)} Statistical Tables")
    if figures_index:
        artifacts.append(f"{len(figures_index)} Archival Plates")
    if total_footnotes:
        artifacts.append(f"{total_footnotes} Footnotes")
    if has_linked_index:
        artifacts.append("Linked Index")

    return {
        "version": "taxonomy-v1",
        "tier": {
            "code": tier_code,
            "label": tier_label,
            "contract": tier_contract,
        },
        "provenance_tags": provenance_tags,
        "diplomatic_and_script_tags": diplomatic_tags,
        "archival_tags": {
            "period_covered": period_covered,
            "regions": regions,
            "subjects": subjects,
            "artifacts": artifacts,
        },
    }

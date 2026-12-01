"""Shared tier badge & taxonomy HTML helpers extracted from render_web.py / collection_portal.py (D52)."""

from __future__ import annotations

import html
import os
from typing import Any

from akshara.compiler.taxonomy import build_edition_taxonomy
from akshara.core import licence

DEFAULT_PROOFING_APP_URL = "https://proof.akshara.ink"


def format_proofing_href(
    proof_base_url: str,
    *,
    book_id: str,
    page_number: int | None = None,
    from_chapters_subdir: bool = False,
) -> str:
    """Build external Proofing Studio desk/book link or relative proofing link (`D44`)."""
    eff = (proof_base_url or "").strip() or os.environ.get("AKSHARA_PROOFING_URL", DEFAULT_PROOFING_APP_URL).strip()
    if eff.startswith(("http://", "https://")):
        base = eff.rstrip("/")
        if page_number is not None:
            return f"{base}/#desk/{book_id}/{page_number}"
        return f"{base}/#book/{book_id}"
    prefix = f"../{eff}" if from_chapters_subdir else eff
    if page_number is not None:
        return f"{prefix}#page-{page_number}"
    return prefix


def build_download_shelf_items(
    book_id: str,
    *,
    has_pdf: bool,
    has_datasets: bool,
    has_epub: bool | None,
    has_tei: bool,
    has_ast_json: bool | None,
) -> list[tuple[str, str, str]]:
    """Build download shelf links for `web/index.html`, exposing One-Page HTML alongside the Print PDF."""
    items: list[tuple[str, str, str]] = []
    if has_epub is not False:
        items.append((f"../epub/{book_id}.epub", "EPUB 3", "E-Readers, Apple Books & Kobo"))
    if has_pdf:
        items.append((f"../print/{book_id}.pdf", "Archival PDF", f"Typeset 6×9 in · {licence.NAME}"))
    items.append(
        (
            f"../html/{book_id}.html",
            "One-Page HTML" if has_pdf else "Print Edition (HTML)",
            "Self-Contained Single File" if has_pdf else "Paged-Media Print Sheet",
        )
    )
    items.append((f"../markdown/{book_id}.md", "Scholarly Markdown", "Plain Text + Footnotes + GFM Tables"))
    if has_tei:
        items.append((f"../tei/{book_id}.tei.xml", "TEI P5 XML", "Archival Scholarly XML · Pandoc/DOCX Ready"))
    if has_datasets:
        items.append(
            ("../datasets/datapackage.json", "Economic Datasets (CSV · JSON)", "Diplomatic Matrix + Tidy Series")
        )
    if has_ast_json is not False:
        items.append(("../book_ast.json", "Living-Book AST (JSON)", "Paragraph, Folio & Apparatus Graph"))
    items.append(("../EDITORIAL_NOTE.md", "Editorial Colophon", "Provenance & Archival Witness Notes"))
    return items


def _tier_badge_label(tier: str) -> str:
    if tier == "source_certified":
        return "Source-Certified Edition"
    if tier == "machine_checked":
        return "Machine-Checked Edition"
    if tier == "blocked":
        return "Blocked Draft · Verification Pending"
    return "Community Edition · Open for Proofing"


def _render_taxonomy_ledger_html(ast_doc: dict[str, Any]) -> str:
    meta = ast_doc.get("metadata") or {}
    q_sum = ast_doc.get("quality_summary") or {}
    tax = (
        meta.get("taxonomy")
        or q_sum.get("taxonomy")
        or build_edition_taxonomy(book=None, envelope=None, ast_doc=ast_doc)
    )

    def _pill_group(label: str, items: list[dict[str, str]], css_cls: str) -> str:
        if not items:
            return ""
        pills = "".join(
            f'<span class="tax-pill {css_cls}" title="{html.escape(str(it.get("detail") or ""))}">'
            f"{html.escape(str(it.get('label') or ''))}</span>"
            for it in items
            if it.get("label")
        )
        return (
            f'<div class="tax-group">'
            f'<span class="tax-group-label">{html.escape(label)}</span>'
            f'<div class="tax-pills">{pills}</div>'
            f"</div>"
        )

    prov_html = _pill_group("Provenance & Verification", tax.get("provenance_tags") or [], "tax-provenance")
    dip_html = _pill_group("Editorial Method & Scripts", tax.get("diplomatic_and_script_tags") or [], "tax-diplomatic")

    arch = tax.get("archival_tags") or {}
    arch_labels: list[str] = []
    if arch.get("period_covered"):
        arch_labels.append(f"Scope: {arch['period_covered']}")
    arch_labels.extend(str(r) for r in (arch.get("regions") or []) if r)
    arch_labels.extend(str(s) for s in (arch.get("subjects") or []) if s)
    arch_labels.extend(str(a) for a in (arch.get("artifacts") or []) if a)
    arch_html = _pill_group(
        "Historical Scope, Regions & Subjects",
        [{"label": lbl, "detail": lbl} for lbl in arch_labels],
        "tax-archival",
    )

    return f'<div class="taxonomy-ledger" aria-label="Edition Provenance &amp; Taxonomy">{prov_html}{dip_html}{arch_html}</div>'


def _tier_badge_info(tier: str, rubric_score: float) -> tuple[str, str]:
    if tier == "source_certified":
        return "tier-certified", f"Source-Certified · {rubric_score:.0f}/100"
    if tier == "machine_checked":
        return "tier-audited", f"Machine-Checked · {rubric_score:.0f}/100"
    if tier == "blocked":
        return "tier-blocked", f"Blocked Draft · {rubric_score:.0f}/100"
    return "tier-community", f"Community Edition · {rubric_score:.0f}/100"


def _render_portal_tax_chips_html(book: dict[str, Any], *, include_archival: bool = True) -> str:
    tax = book.get("taxonomy") or {}
    chips: list[str] = []
    prov_tags = [
        t
        for t in (tax.get("provenance_tags") or [])
        if t.get("label") and not str(t.get("id") or "").startswith("source:")
    ][:3]
    for t in prov_tags:
        chips.append(
            f'<span class="facet-chip chip-provenance" title="{html.escape(str(t.get("detail") or ""))}">'
            f"{html.escape(str(t['label']))}</span>"
        )
    dip_tags = [t for t in (tax.get("diplomatic_and_script_tags") or []) if t.get("label")][:3]
    for t in dip_tags:
        chips.append(
            f'<span class="facet-chip chip-diplomatic" title="{html.escape(str(t.get("detail") or ""))}">'
            f"{html.escape(str(t['label']))}</span>"
        )
    if include_archival:
        arch = tax.get("archival_tags") or {}
        arch_regs = list(arch.get("regions") or book.get("regions") or [])[:3]
        arch_subjs = list(arch.get("subjects") or book.get("subjects") or [])[:4]
        for txt in [*arch_regs, *arch_subjs]:
            if txt:
                chips.append(f'<span class="facet-chip">{html.escape(str(txt))}</span>')
    return f'<div class="facet-chips">{"".join(chips)}</div>' if chips else ""

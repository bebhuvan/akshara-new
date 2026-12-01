"""Shared tier badge & taxonomy HTML helpers extracted from render_web.py / collection_portal.py (D52)."""

from __future__ import annotations

import html
import re
from typing import Any

from akshara.compiler.taxonomy import build_edition_taxonomy
from akshara.core import licence
from akshara.core.tags import parse_tagged_text
from akshara.ir.ast_shapes import index_entry_plain_text

_SEARCH_CLEAN_RE = re.compile(r"\[\[(?:NOTE|ENDNOTE|FOLIO|FNFOLIO):.*?\]\]")

DEFAULT_PROOFING_APP_URL = "https://proof.akshara.ink"


def format_proofing_href(
    proof_base_url: str,
    *,
    book_id: str,
    page_number: int | None = None,
    from_chapters_subdir: bool = False,
) -> str:
    """Build external Proofing Studio desk/book link or relative proofing link (`D44`)."""
    eff = (proof_base_url or "").strip() or DEFAULT_PROOFING_APP_URL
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


def _plain_from_search_tagged(tagged: str) -> str:
    return parse_tagged_text(_SEARCH_CLEAN_RE.sub(" ", tagged))[1].strip()


def _table_cells_search_parts(tbl_node: dict[str, Any]) -> list[str]:
    parts: list[str] = []
    for r in [*(tbl_node.get("header_rows") or []), *(tbl_node.get("body_rows") or [])]:
        for c in r.get("cells") or []:
            cp = str(c.get("plain_text") or "").strip()
            if cp:
                parts.append(cp)
    return parts


def _node_search_anchor_and_text(node: dict[str, Any], default_anchor: str) -> tuple[str, str]:
    k = node.get("kind")
    if k == "index_entry":
        return default_anchor, index_entry_plain_text(node)
    if k in {"heading", "paragraph", "blockquote", "imprint", "verse", "epigraph", "list_item", "toc_entry"}:
        return default_anchor, _plain_from_search_tagged(str(node.get("tagged_text") or ""))
    if k == "figure":
        return str(node.get("figure_id") or default_anchor), str(
            node.get("caption_plain") or node.get("alt_text") or ""
        )
    if k == "table":
        parts = [str(node.get("caption") or ""), *_table_cells_search_parts(node)]
        return str(node.get("table_id") or default_anchor), " · ".join(p for p in parts if p)
    return default_anchor, ""


def _footnote_search_text(fn: dict[str, Any]) -> str:
    fn_parts: list[str] = []
    for fm in fn.get("margin_notes") or []:
        fm_p = _plain_from_search_tagged(str(fm.get("tagged_text") or ""))
        if fm_p:
            fn_parts.append(fm_p)
    lead_p = _plain_from_search_tagged(str(fn.get("tagged_text") or ""))
    if lead_p:
        fn_parts.append(lead_p)
    for cn in fn.get("nodes") or []:
        ck = cn.get("kind")
        if ck == "table":
            if cn.get("caption"):
                fn_parts.append(str(cn["caption"]))
            fn_parts.extend(_table_cells_search_parts(cn))
        elif ck == "figure":
            ft = str(cn.get("caption_plain") or cn.get("alt_text") or "").strip()
            if ft:
                fn_parts.append(ft)
        else:
            cp_txt = _plain_from_search_tagged(str(cn.get("tagged_text") or ""))
            if cp_txt:
                fn_parts.append(cp_txt)
    return re.sub(r"\s+", " ", " ".join(fn_parts)).strip()


def build_book_search_records(sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build compact per-node search entries so readers can search diacritics/ligatures (`Poppaea` -> `Poppæa`) across chapters."""
    records: list[dict[str, Any]] = []
    for sec in sections:
        slug, sec_title = sec["slug"], sec["title"]
        cur_page = int(sec["start_page"])
        cur_folio = str(sec.get("printed_start_folio") or cur_page)
        for node in sec.get("nodes") or []:
            if node.get("kind") == "page_anchor":
                cur_page = int(node["page_number"])
                cur_folio = str(node.get("printed_folio") or cur_page)
                continue
            pnum = int(node.get("page_number") or node.get("start_page") or cur_page)
            fol = str(node.get("printed_folio") or cur_folio)
            anchor, raw_txt = _node_search_anchor_and_text(node, f"page-{pnum}")
            txt = re.sub(r"\s+", " ", raw_txt).strip()
            if len(txt) >= 3:
                records.append({"c": slug, "t": sec_title, "p": pnum, "f": fol, "a": anchor, "x": txt[:420]})
        for fn in sec.get("footnotes") or []:
            fn_txt = _footnote_search_text(fn)
            if fn_txt:
                records.append(
                    {
                        "c": slug,
                        "t": f"{sec_title} (Note {fn.get('label', '')})",
                        "p": int(fn.get("page_number") or cur_page),
                        "f": str(fn.get("printed_folio") or cur_folio),
                        "a": str(fn["note_id"]),
                        "x": fn_txt[:360],
                    }
                )
    return records

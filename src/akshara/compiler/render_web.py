"""High-End Editorial + Modern Digital Art Web Reader & Hugo Content Exporter.

Adheres strictly to:
- Architectural typographic grids (rag-paper surface, hairline rules, outer marginalia column)
- Native top-layer `<dialog>` glassmorphic facsimile scan drawer (per modern-web-guidance)
- Tabular lining numerals for colonial economic tables
- Organic SVG ornaments and zero SaaS card clichés
"""

from __future__ import annotations

import html
import os
import re
import shutil
from pathlib import Path
from typing import Any

from akshara.compiler.render_print_and_data import (
    _LEADING_OL_MARKER_RE,
    _format_md_epigraph_line,
    _md_notes,
    _table_to_markdown,
)
from akshara.compiler.taxonomy import build_edition_taxonomy
from akshara.core.atomic import atomic_write_json, atomic_write_text
from akshara.core.tags import parse_tagged_text, render_tagged_to_html, split_tagged_lines

DEFAULT_PROOFING_APP_URL = "https://akshara-proofing.r-bhuvanesh2007.workers.dev"

NOTE_PLACEHOLDER_HTML_RE = re.compile(r"<sup>\[\[NOTE:([^:\]]+):(?:(\d+):)?([^\]]+)\]\]</sup>")
BARE_NOTE_PLACEHOLDER_HTML_RE = re.compile(r"\[\[NOTE:([^:\]]+):(?:(\d+):)?([^\]]+)\]\]")
FOLIO_PLACEHOLDER_HTML_RE = re.compile(r"\[\[FOLIO:(\d+):(.*?)\]\]")
FNFOLIO_PLACEHOLDER_HTML_RE = re.compile(r"\[\[FNFOLIO:(\d+):(.*?)\]\]")


def _tier_badge_label(tier: str) -> str:
    if tier == "source_certified":
        return "Source-Certified Edition"
    if tier == "machine_checked":
        return "Machine-Checked Edition"
    if tier == "blocked":
        return "Blocked Draft · Verification Pending"
    return "Community Edition · Open for Proofing"


def _scan_urls_for_page(page_number: int, *, archive_id: str | None, scans_rel_prefix: str) -> tuple[str, str]:
    local_url = f"../{scans_rel_prefix}/page_{page_number:04d}.webp" if scans_rel_prefix else ""
    aid = (archive_id or "").strip()
    if aid:
        ia_url = f"https://archive.org/download/{aid}/page/n{max(0, page_number - 1)}_w1400.jpg"
        return ia_url, local_url
    return local_url, ""


def _format_proofing_href(
    proof_base_url: str,
    *,
    book_id: str,
    page_number: int | None = None,
    from_chapters_subdir: bool = False,
) -> str:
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


def render_web_edition(
    ast_doc: dict[str, Any],
    out_dir: str | Path,
    *,
    proof_base_url: str = DEFAULT_PROOFING_APP_URL,
    scans_rel_prefix: str = "../proofing/scans",
    has_pdf: bool | None = None,
    has_datasets: bool | None = None,
    has_epub: bool | None = None,
    has_tei: bool | None = None,
    has_ast_json: bool | None = None,
) -> dict[str, Any]:
    out = Path(out_dir)
    chapters_dir = out / "chapters"
    hugo_dir = out / "hugo"
    shutil.rmtree(chapters_dir, ignore_errors=True)
    shutil.rmtree(hugo_dir, ignore_errors=True)
    chapters_dir.mkdir(parents=True, exist_ok=True)
    hugo_dir.mkdir(parents=True, exist_ok=True)

    atomic_write_text(out / "editorial.css", EDITORIAL_CSS)
    atomic_write_text(out / "reader.js", READER_JS)

    sections = ast_doc["sections"]
    folio_targets = _collect_emitted_folio_targets(sections)
    search_records = _build_book_search_records(sections)
    atomic_write_json(out / "search_index.json", {"book_id": ast_doc["book_id"], "entries": search_records})

    local_scans_dir = (out / scans_rel_prefix).resolve() if scans_rel_prefix else None
    effective_scans_prefix = (
        scans_rel_prefix
        if (local_scans_dir is not None and local_scans_dir.is_dir() and any(local_scans_dir.glob("page_*.webp")))
        else ""
    )

    # Render standalone chapter HTML pages + Hugo Markdown content
    for idx, sec in enumerate(sections):
        prev_sec = sections[idx - 1] if idx > 0 else None
        next_sec = sections[idx + 1] if idx + 1 < len(sections) else None
        chap_html = _render_section_html(
            ast_doc,
            sec,
            prev_sec=prev_sec,
            next_sec=next_sec,
            proof_base_url=proof_base_url,
            scans_rel_prefix=effective_scans_prefix,
            folio_targets=folio_targets,
        )
        atomic_write_text(chapters_dir / f"{sec['slug']}.html", chap_html)
        hugo_md = _render_hugo_section(ast_doc, sec, weight=idx + 1)
        atomic_write_text(hugo_dir / f"{sec['slug']}.md", hugo_md)

    book_id = str(ast_doc["book_id"])
    resolved_has_pdf = has_pdf if has_pdf is not None else (out.parent / "print" / f"{book_id}.pdf").is_file()
    resolved_has_datasets = (
        has_datasets
        if has_datasets is not None
        else (bool(ast_doc.get("tables_index")) or (out.parent / "datasets" / "datapackage.json").is_file())
    )
    resolved_has_tei = has_tei if has_tei is not None else (out.parent / "tei" / f"{book_id}.tei.xml").is_file()
    index_html = _render_book_landing_html(
        ast_doc,
        proof_base_url=proof_base_url,
        has_pdf=resolved_has_pdf,
        has_datasets=resolved_has_datasets,
        has_epub=has_epub,
        has_tei=resolved_has_tei,
        has_ast_json=has_ast_json,
    )
    atomic_write_text(out / "index.html", index_html)
    return {
        "web_index": str(out / "index.html"),
        "chapter_count": len(sections),
        "hugo_dir": str(hugo_dir),
    }


def _collect_emitted_folio_targets(sections: list[dict[str, Any]]) -> dict[str, tuple[str, int]]:
    """Map printed folio strings (`'14'`, `'xii'`) to `(chapter_slug, page_number)` strictly for pages
    that emit `id="page-{pnum}"` in their rendered chapter HTML.
    """
    targets: dict[str, tuple[str, int]] = {}
    folio_re = re.compile(r"\[\[(?:FN)?FOLIO:(\d+):(.*?)\]\]")
    for sec in sections:
        slug = str(sec["slug"])

        def _record(pnum: int, fol_raw: str) -> None:
            fol_clean = fol_raw.strip()
            if fol_clean and fol_clean not in targets:
                targets[fol_clean] = (slug, pnum)

        for node in sec.get("nodes") or []:
            k = node.get("kind")
            if k in {"page_anchor", "missing_page_banner"}:
                p = int(node["page_number"])
                _record(p, str(node.get("printed_folio") or p))
                continue
            for field in ("tagged_text", "caption_tagged"):
                val = node.get(field)
                if isinstance(val, str) and "FOLIO:" in val:
                    for m in folio_re.finditer(val):
                        _record(int(m.group(1)), m.group(2))
            for mn in node.get("margin_notes") or []:
                mt = str(mn.get("tagged_text") or "")
                if "FOLIO:" in mt:
                    for m in folio_re.finditer(mt):
                        _record(int(m.group(1)), m.group(2))
            if k == "table":
                for r in [*(node.get("header_rows") or []), *(node.get("body_rows") or [])]:
                    for c in r.get("cells") or []:
                        ct = str(c.get("tagged_text") or "")
                        if "FOLIO:" in ct:
                            for m in folio_re.finditer(ct):
                                _record(int(m.group(1)), m.group(2))
        for fn in sec.get("footnotes") or []:
            ft = str(fn.get("tagged_text") or "")
            if "FOLIO:" in ft:
                for m in folio_re.finditer(ft):
                    _record(int(m.group(1)), m.group(2))
    return targets


_INDEX_LOCATOR_NUM_RE = re.compile(
    r"(?:(?<=,\s)|(?<=;\s)|(?<=\.\s)|(?<=[–—-]))(\d{1,4}|[ivxlcdm]{1,7})(?=(?:\s*[,;.]|\s*[–—-]\s*(?:\d+|[ivxlcdm]+)|\s*$))",
    re.IGNORECASE,
)


def _linkify_index_folios_html(
    rendered_html: str,
    *,
    cur_slug: str,
    folio_targets: dict[str, tuple[str, int]] | None,
) -> str:
    """Turn printed folio locators inside an index entry (`Akbar, 14, 28–30`) into verified chapter `#page-N` links."""
    if not folio_targets or not rendered_html:
        return rendered_html
    # Split out HTML tags and existing `<a>...</a>` / `<button>...</button>` elements so we only touch bare text
    parts = re.split(r"(<a\b[\s\S]*?</a>|<button\b[\s\S]*?</button>|<[^>]+>)", rendered_html)
    out: list[str] = []
    for idx, seg in enumerate(parts):
        if idx % 2 == 1 or not seg:
            out.append(seg)
            continue

        def _repl_num(m: re.Match[str]) -> str:
            tok = m.group(1)
            hit = folio_targets.get(tok) or folio_targets.get(tok.lower())
            if not hit:
                return tok
            t_slug, t_pnum = hit
            href = f"#page-{t_pnum}" if t_slug == cur_slug else f"{html.escape(t_slug)}.html#page-{t_pnum}"
            return f'<a class="index-folio-link" href="{href}">{html.escape(tok)}</a>'

        out.append(_INDEX_LOCATOR_NUM_RE.sub(_repl_num, seg))
    return "".join(out)


def _build_book_search_records(sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build compact per-node search entries so readers can search diacritics/ligatures (`Poppaea` -> `Poppæa`) across chapters."""
    clean_re = re.compile(r"\[\[(?:NOTE|FOLIO|FNFOLIO):.*?\]\]")
    records: list[dict[str, Any]] = []
    for sec in sections:
        slug = sec["slug"]
        sec_title = sec["title"]
        cur_page = int(sec["start_page"])
        cur_folio = str(sec.get("printed_start_folio") or cur_page)
        for node in sec.get("nodes") or []:
            k = node.get("kind")
            if k == "page_anchor":
                cur_page = int(node["page_number"])
                cur_folio = str(node.get("printed_folio") or cur_page)
                continue
            pnum = int(node.get("page_number") or node.get("start_page") or cur_page)
            fol = str(node.get("printed_folio") or cur_folio)
            anchor = f"page-{pnum}"
            txt = ""
            if k in {
                "heading",
                "paragraph",
                "blockquote",
                "imprint",
                "verse",
                "epigraph",
                "list_item",
                "toc_entry",
                "index_entry",
            }:
                _, txt, _ = parse_tagged_text(clean_re.sub(" ", str(node.get("tagged_text") or "")))
            elif k == "figure":
                anchor = str(node.get("figure_id") or anchor)
                txt = str(node.get("caption_plain") or node.get("alt_text") or "")
            elif k == "table":
                anchor = str(node.get("table_id") or anchor)
                parts = [str(node.get("caption") or "")]
                for r in [*(node.get("header_rows") or []), *(node.get("body_rows") or [])]:
                    for c in r.get("cells") or []:
                        cp = str(c.get("plain_text") or "").strip()
                        if cp:
                            parts.append(cp)
                txt = " · ".join(p for p in parts if p)
            txt = re.sub(r"\s+", " ", txt).strip()
            if len(txt) >= 3:
                records.append(
                    {
                        "c": slug,
                        "t": sec_title,
                        "p": pnum,
                        "f": fol,
                        "a": anchor,
                        "x": txt[:420],
                    }
                )
        for fn in sec.get("footnotes") or []:
            _, fn_txt, _ = parse_tagged_text(clean_re.sub(" ", str(fn.get("tagged_text") or "")))
            fn_txt = re.sub(r"\s+", " ", fn_txt).strip()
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


def _resolve_note_links_html(
    tagged_text: str,
    *,
    scans_rel_prefix: str = "../proofing/scans",
    archive_id: str | None = None,
    emitted_ref_ids: dict[str, str] | None = None,
    seen_page_ids: set[int] | None = None,
) -> str:
    rendered = render_tagged_to_html(tagged_text)

    def _sub_note(m: re.Match[str]) -> str:
        raw_nid = html.unescape(m.group(1))
        nid_esc = html.escape(raw_nid)
        occ = m.group(2) or "1"
        raw_ref = f"ref-{raw_nid}" if occ == "1" else f"ref-{raw_nid}-{occ}"
        if emitted_ref_ids is not None:
            seq_key = f"__seq__:{raw_nid}"
            if raw_nid not in emitted_ref_ids:
                emitted_ref_ids[raw_nid] = raw_ref
                emitted_ref_ids[seq_key] = "1"
            else:
                nxt = int(emitted_ref_ids.get(seq_key, "1")) + 1
                while nxt < 1000 and f"ref-{raw_nid}-{nxt}" == emitted_ref_ids[raw_nid]:
                    nxt += 1
                emitted_ref_ids[seq_key] = str(nxt)
                raw_ref = f"ref-{raw_nid}-{nxt}"
        ref_id = html.escape(raw_ref)
        marker_esc = html.escape(html.unescape(m.group(3)))
        return f'<sup class="fn-ref"><a id="{ref_id}" href="#{nid_esc}" role="doc-noteref">{marker_esc}</a></sup>'

    rendered = NOTE_PLACEHOLDER_HTML_RE.sub(_sub_note, rendered)
    rendered = BARE_NOTE_PLACEHOLDER_HTML_RE.sub(_sub_note, rendered)

    def _sub_folio(m: re.Match[str]) -> str:
        pnum = int(m.group(1))
        folio_txt = html.escape(html.unescape(m.group(2)))
        primary_scan, fallback_scan = _scan_urls_for_page(
            pnum, archive_id=archive_id, scans_rel_prefix=scans_rel_prefix
        )
        id_attr = ""
        if seen_page_ids is None or pnum not in seen_page_ids:
            if seen_page_ids is not None:
                seen_page_ids.add(pnum)
            id_attr = f' id="page-{pnum}"'
        if not primary_scan:
            return f'<span class="folio-turn"{id_attr}>[p. {folio_txt}]</span>'
        fallback_attr = f' data-fallback-scan="{html.escape(fallback_scan)}"' if fallback_scan else ""
        return (
            f'<button type="button" class="folio-trigger folio-turn"{id_attr} '
            f'data-page="{pnum}" data-scan="{html.escape(primary_scan)}"{fallback_attr} '
            f'aria-label="Open facsimile scan for page {folio_txt}">[p. {folio_txt}]</button>'
        )

    def _sub_fnfolio(m: re.Match[str]) -> str:
        pnum = int(m.group(1))
        folio_txt = html.escape(html.unescape(m.group(2)))
        id_attr = ""
        if seen_page_ids is not None and pnum not in seen_page_ids:
            seen_page_ids.add(pnum)
            id_attr = f' id="page-{pnum}"'
        return f'<span class="folio-turn"{id_attr}>[p. {folio_txt}]</span>'

    rendered = FOLIO_PLACEHOLDER_HTML_RE.sub(_sub_folio, rendered)
    rendered = FNFOLIO_PLACEHOLDER_HTML_RE.sub(_sub_fnfolio, rendered)
    return rendered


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


def _render_book_landing_html(
    ast_doc: dict[str, Any],
    *,
    proof_base_url: str,
    has_pdf: bool = False,
    has_datasets: bool = False,
    has_epub: bool | None = None,
    has_tei: bool = False,
    has_ast_json: bool | None = None,
) -> str:
    book_id = html.escape(str(ast_doc["book_id"]))
    meta = ast_doc["metadata"]
    qs = ast_doc["quality_summary"]["readiness"]
    tier_badge = _tier_badge_label(str(ast_doc.get("edition_tier") or "community"))
    authors = ", ".join(meta.get("authors") or ["Public Domain"])
    toc_rows = []
    for sec in ast_doc["sections"]:
        fol_str = str(sec.get("printed_start_folio") or sec["start_page"])
        fol_disp = fol_str if fol_str.lower().startswith("leaf ") else f"p. {fol_str}"
        toc_rows.append(
            f'<li class="toc-row">'
            f'<span class="toc-kind">{html.escape(sec["kind"])}</span>'
            f'<a class="toc-link" href="chapters/{html.escape(sec["slug"])}.html">{html.escape(sec["title"])}</a>'
            f'<span class="toc-folio">{html.escape(fol_disp)}</span>'
            f"</li>"
        )
    tables_stat = ""
    if ast_doc.get("tables_index"):
        tables_stat = (
            f'<div class="metric"><span class="metric-val">{len(ast_doc["tables_index"])}</span>'
            f'<span class="metric-lbl">Statistical Tables (CSV Exported)</span></div>'
        )
    machine_checked_cnt = int(qs.get("reread_page_count") or 0)
    human_ver_cnt = int(qs.get("human_verified_page_count") or 0)
    ext_cnt = int(qs.get("extracted_page_count") or 0)
    if human_ver_cnt == 0 and machine_checked_cnt > 0:
        ver_metric = (
            f'<div class="metric"><span class="metric-val">{machine_checked_cnt}/{ext_cnt}</span>'
            f'<span class="metric-lbl">Pages Re-read (0/{ext_cnt} by a person)</span></div>'
        )
    else:
        ver_metric = (
            f'<div class="metric"><span class="metric-val">{human_ver_cnt}/{ext_cnt}</span>'
            f'<span class="metric-lbl">Human-Verified Pages</span></div>'
        )

    download_items: list[tuple[str, str, str]] = []
    if has_epub is not False:
        download_items.append((f"../epub/{book_id}.epub", "EPUB 3", "E-Readers, Apple Books & Kobo"))
    pdf_href = f"../print/{book_id}.pdf" if has_pdf else f"../print/{book_id}.print.html"
    pdf_label = "Archival PDF" if has_pdf else "Print Edition (HTML)"
    pdf_meta = "Typeset 6×9 in · Public Domain" if has_pdf else "Paged-Media Print Sheet"
    download_items.append((pdf_href, pdf_label, pdf_meta))
    download_items.append((f"../markdown/{book_id}.md", "Scholarly Markdown", "Plain Text + Footnotes + GFM Tables"))
    if has_tei:
        download_items.append((f"../tei/{book_id}.tei.xml", "TEI P5 XML", "Archival Scholarly XML · Pandoc/DOCX Ready"))
    if has_datasets:
        download_items.append(
            ("../datasets/datapackage.json", "Economic Datasets (CSV · JSON)", "Diplomatic Matrix + Tidy Series")
        )
    if has_ast_json is not False:
        download_items.append(("../book_ast.json", "Living-Book AST (JSON)", "Paragraph, Folio & Apparatus Graph"))
    download_items.append(("../EDITORIAL_NOTE.md", "Editorial Colophon", "Provenance & Archival Witness Notes"))
    shelf_links_html = "".join(
        f'<a class="shelf-item" href="{href}">'
        f'<span class="shelf-format">{html.escape(fmt)}</span>'
        f'<span class="shelf-desc">{html.escape(desc)}</span>'
        f"</a>"
        for href, fmt, desc in download_items
    )

    return f"""<!DOCTYPE html>
<html lang="{html.escape(meta.get("language") or "en")}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(meta["title"])} — Akshara</title>
  <link rel="stylesheet" href="editorial.css">
</head>
<body class="editorial-shell" data-search-index="search_index.json" data-chapters-prefix="chapters/">
  <header class="masthead">
    <div class="masthead-brand"><a href="../../../index.html">AKSHARA</a> · <a href="../../index.html">{html.escape(str(meta.get("collection_title") or "").upper())}</a></div>
    <nav class="masthead-actions">
      <span class="edition-pill" title="{html.escape(str(qs.get("provenance_statement") or ""))}">{html.escape(tier_badge)}</span>
      <button type="button" class="ghost-action js-open-book-search" aria-label="Search inside this book">Search [Ctrl+K]</button>
      <a class="ghost-action" href="{html.escape(_format_proofing_href(proof_base_url, book_id=str(ast_doc["book_id"])))}">Inspect Scans &amp; Proofread</a>
    </nav>
  </header>

  <main class="landing-grid">
    <section class="title-monument">
      <p class="imprint-kicker">{html.escape(str(meta.get("publication_year") or ""))} · {html.escape(meta.get("imprint") or "Archival Public Domain")}</p>
      <h1 class="book-display-title">{html.escape(meta["title"])}</h1>
      <p class="book-byline">By <em>{html.escape(authors)}</em></p>
      <svg class="botanical-divider" viewBox="0 0 240 24" aria-hidden="true">
        <line x1="0" y1="12" x2="96" y2="12" stroke="currentColor" stroke-width="0.8"/>
        <circle cx="120" cy="12" r="5" fill="none" stroke="currentColor" stroke-width="1"/>
        <path d="M112 12 C117 5, 123 5, 128 12 C123 19, 117 19, 112 12 Z" fill="none" stroke="currentColor" stroke-width="0.9"/>
        <line x1="144" y1="12" x2="240" y2="12" stroke="currentColor" stroke-width="0.8"/>
      </svg>
      <div class="provenance-strip">
        <div class="metric"><span class="metric-val">{meta.get("page_count", 0)}</span><span class="metric-lbl">Source Leaves</span></div>
        {ver_metric}
        {tables_stat}
      </div>
      <p class="provenance-statement">{html.escape(str(qs.get("provenance_statement") or ""))}</p>
      {_render_taxonomy_ledger_html(ast_doc)}
      <div class="download-shelf" aria-labelledby="download-shelf-heading">
        <h2 id="download-shelf-heading" class="ledger-heading">Download &amp; Reuse This Edition (CC0 Public Domain)</h2>
        <div class="shelf-grid">
          {shelf_links_html}
        </div>
      </div>
    </section>

    <section class="contents-ledger" aria-labelledby="contents-heading">
      <h2 id="contents-heading" class="ledger-heading">Architectural Contents</h2>
      <ol class="toc-list">
        {"".join(toc_rows)}
      </ol>
    </section>
  </main>
  {_SEARCH_MODAL_HTML}
  <script src="reader.js" defer></script>
</body>
</html>
"""


def _render_sidenote_stack_html(
    m_notes: list[dict[str, Any]],
    *,
    scans_rel_prefix: str,
    archive_id: str | None,
    emitted_ref_ids: dict[str, str],
    seen_page_ids: set[int],
) -> str:
    if not m_notes:
        return ""
    items = []
    for m in m_notes:
        cls = "shoulder-sidenote is-locus" if m.get("role") == "locus" else "shoulder-sidenote"
        inner_m = _resolve_note_links_html(
            m["tagged_text"],
            scans_rel_prefix=scans_rel_prefix,
            archive_id=archive_id,
            emitted_ref_ids=emitted_ref_ids,
            seen_page_ids=seen_page_ids,
        )
        items.append(f'<aside class="{cls}">{inner_m}</aside>')
    return f'<div class="sidenote-stack">{"".join(items)}</div>'


def _render_section_html(
    ast_doc: dict[str, Any],
    sec: dict[str, Any],
    *,
    prev_sec: dict[str, Any] | None,
    next_sec: dict[str, Any] | None,
    proof_base_url: str,
    scans_rel_prefix: str,
    folio_targets: dict[str, tuple[str, int]] | None = None,
) -> str:
    meta = ast_doc["metadata"]
    archive_id = meta.get("archive_id")
    cur_slug = str(sec["slug"])
    body_parts: list[str] = []
    emitted_ref_ids: dict[str, str] = {}
    seen_page_ids: set[int] = set()

    sec_nodes = list(sec["nodes"])
    n_idx = 0
    while n_idx < len(sec_nodes):
        node = sec_nodes[n_idx]
        kind = node["kind"]
        if kind == "list_item":
            li_html: list[str] = []
            list_margins: list[dict[str, Any]] = []
            while n_idx < len(sec_nodes) and sec_nodes[n_idx]["kind"] == "list_item":
                lnode = sec_nodes[n_idx]
                list_margins.extend(lnode.get("margin_notes") or [])
                li_inner = _resolve_note_links_html(
                    lnode["tagged_text"],
                    scans_rel_prefix=scans_rel_prefix,
                    archive_id=archive_id,
                    emitted_ref_ids=emitted_ref_ids,
                    seen_page_ids=seen_page_ids,
                )
                li_html.append(f"<li>{li_inner}</li>")
                n_idx += 1
            sidenotes_html = _render_sidenote_stack_html(
                list_margins,
                scans_rel_prefix=scans_rel_prefix,
                archive_id=archive_id,
                emitted_ref_ids=emitted_ref_ids,
                seen_page_ids=seen_page_ids,
            )
            body_parts.append(
                f'<div class="prose-unit">{sidenotes_html}<ul class="editorial-list">{"".join(li_html)}</ul></div>'
            )
            continue

        if kind == "page_anchor":
            pnum = int(node["page_number"])
            folio = html.escape(str(node["printed_folio"]))
            primary_scan, fallback_scan = _scan_urls_for_page(
                pnum, archive_id=archive_id, scans_rel_prefix=scans_rel_prefix
            )
            id_attr = ""
            if pnum not in seen_page_ids:
                seen_page_ids.add(pnum)
                id_attr = f' id="page-{pnum}"'
            if primary_scan:
                fallback_attr = f' data-fallback-scan="{html.escape(fallback_scan)}"' if fallback_scan else ""
                marker_inner = (
                    f'<button type="button" class="folio-trigger" data-page="{pnum}" '
                    f'data-scan="{html.escape(primary_scan)}"{fallback_attr} '
                    f'aria-label="Open facsimile scan for page {folio}">[p. {folio}]</button>'
                )
            else:
                marker_inner = f'<span class="folio-turn">[p. {folio}]</span>'
            body_parts.append(f'<div class="page-rail-marker"{id_attr}>{marker_inner}</div>')
        elif kind == "missing_page_banner":
            pnum = int(node["page_number"])
            id_attr = ""
            if pnum not in seen_page_ids:
                seen_page_ids.add(pnum)
                id_attr = f' id="page-{pnum}"'
            body_parts.append(
                f'<aside class="missing-page-alert" role="alert"{id_attr}>'
                f"<strong>Archival Gap · Page {pnum}:</strong> {html.escape(node['message'])} "
                f'<a href="../{html.escape(proof_base_url)}#page-{pnum}">Transcribe from Scan →</a>'
                f"</aside>"
            )
        elif kind == "heading":
            lvl = max(1, min(3, int(node.get("level") or 2)))
            tag = f"h{lvl + 1}"
            body_parts.append(
                f'<{tag} class="sec-h{lvl}">{_resolve_note_links_html(node["tagged_text"], scans_rel_prefix=scans_rel_prefix, archive_id=archive_id, emitted_ref_ids=emitted_ref_ids, seen_page_ids=seen_page_ids)}</{tag}>'
            )
        elif kind in {"paragraph", "blockquote", "imprint"}:
            sidenotes_html = _render_sidenote_stack_html(
                node.get("margin_notes") or [],
                scans_rel_prefix=scans_rel_prefix,
                archive_id=archive_id,
                emitted_ref_ids=emitted_ref_ids,
                seen_page_ids=seen_page_ids,
            )
            inner = _resolve_note_links_html(
                node["tagged_text"],
                scans_rel_prefix=scans_rel_prefix,
                archive_id=archive_id,
                emitted_ref_ids=emitted_ref_ids,
                seen_page_ids=seen_page_ids,
            )
            if kind == "blockquote":
                body_parts.append(
                    f'<div class="prose-unit">{sidenotes_html}<blockquote><p>{inner}</p></blockquote></div>'
                )
            else:
                cls = "imprint-line" if kind == "imprint" else "prose-p"
                body_parts.append(f'<div class="prose-unit">{sidenotes_html}<p class="{cls}">{inner}</p></div>')
        elif kind == "verse":
            sidenotes_html = _render_sidenote_stack_html(
                node.get("margin_notes") or [],
                scans_rel_prefix=scans_rel_prefix,
                archive_id=archive_id,
                emitted_ref_ids=emitted_ref_ids,
                seen_page_ids=seen_page_ids,
            )
            lines_html = "<br>\n".join(
                _resolve_note_links_html(
                    ln,
                    scans_rel_prefix=scans_rel_prefix,
                    archive_id=archive_id,
                    emitted_ref_ids=emitted_ref_ids,
                    seen_page_ids=seen_page_ids,
                )
                for ln in split_tagged_lines(str(node["tagged_text"]))
                if ln.strip()
            )
            body_parts.append(
                f'<div class="prose-unit">{sidenotes_html}<div class="verse-stanza">{lines_html}</div></div>'
            )
        elif kind == "epigraph":
            sidenotes_html = _render_sidenote_stack_html(
                node.get("margin_notes") or [],
                scans_rel_prefix=scans_rel_prefix,
                archive_id=archive_id,
                emitted_ref_ids=emitted_ref_ids,
                seen_page_ids=seen_page_ids,
            )
            elines_html = "<br>\n".join(
                _resolve_note_links_html(
                    ln,
                    scans_rel_prefix=scans_rel_prefix,
                    archive_id=archive_id,
                    emitted_ref_ids=emitted_ref_ids,
                    seen_page_ids=seen_page_ids,
                )
                for ln in split_tagged_lines(str(node["tagged_text"]))
                if ln.strip()
            )
            body_parts.append(
                f'<div class="prose-unit">{sidenotes_html}<blockquote class="epigraph-block"><p>{elines_html}</p></blockquote></div>'
            )
        elif kind == "toc_entry":
            body_parts.append(
                f'<p class="printed-toc-line">{_resolve_note_links_html(node["tagged_text"], scans_rel_prefix=scans_rel_prefix, archive_id=archive_id, emitted_ref_ids=emitted_ref_ids, seen_page_ids=seen_page_ids)}</p>'
            )
        elif kind == "index_entry":
            idx_lines_html = []
            for ln in split_tagged_lines(str(node["tagged_text"])):
                if not ln.strip():
                    continue
                ln_html = _resolve_note_links_html(
                    ln,
                    scans_rel_prefix=scans_rel_prefix,
                    archive_id=archive_id,
                    emitted_ref_ids=emitted_ref_ids,
                    seen_page_ids=seen_page_ids,
                )
                idx_lines_html.append(
                    _linkify_index_folios_html(ln_html, cur_slug=cur_slug, folio_targets=folio_targets)
                )
            body_parts.append(f'<p class="index-entry">{"<br>".join(idx_lines_html)}</p>')
        elif kind == "figure":
            placeholder_txt = (
                node.get("placeholder_label") or f"[Plate on p. {node['printed_folio']}: {node['alt_text']}]"
            )
            img_html = (
                f'<img src="../../{html.escape(node["image_src"])}" alt="{html.escape(node["alt_text"])}" loading="lazy">'
                if node.get("image_src")
                else f'<div class="figure-placeholder">{html.escape(str(placeholder_txt))}</div>'
            )
            cap_html = (
                f"<figcaption>{_resolve_note_links_html(node['caption_tagged'], scans_rel_prefix=scans_rel_prefix, archive_id=archive_id, emitted_ref_ids=emitted_ref_ids, seen_page_ids=seen_page_ids)}</figcaption>"
                if node.get("caption_tagged")
                else ""
            )
            body_parts.append(
                f'<figure class="archival-plate" id="{html.escape(node["figure_id"])}">{img_html}{cap_html}</figure>'
            )
        elif kind == "table":
            body_parts.append(
                _render_html_table(
                    node,
                    scans_rel_prefix=scans_rel_prefix,
                    archive_id=archive_id,
                    emitted_ref_ids=emitted_ref_ids,
                    seen_page_ids=seen_page_ids,
                )
            )
        n_idx += 1

    footnotes_html = ""
    if sec.get("footnotes"):
        fn_items = []
        for fn in sec["footnotes"]:
            raw_nid = str(fn["note_id"])
            nid = html.escape(raw_nid)
            lbl = html.escape(fn["label"])
            fol_esc = html.escape(str(fn.get("printed_folio") or fn.get("page_number") or ""))
            lbl_disp = lbl if str(fn["label"]).startswith("[") else f"{lbl}."
            if raw_nid in emitted_ref_ids:
                target_ref = html.escape(emitted_ref_ids[raw_nid])
                back_html = f'<a class="fn-backlink" href="#{target_ref}" aria-label="Return to text">{lbl_disp}</a>'
            elif fn.get("is_unlinked"):
                lbl_prefix = f"{lbl} · " if fn["label"] not in {"Unmarked", "Note"} else ""
                back_html = (
                    f'<strong class="fn-backlink fn-unlinked">{lbl_prefix}[Unlinked note, p. {fol_esc}]</strong>'
                )
            else:
                back_html = f'<strong class="fn-backlink">{lbl_disp}</strong>'
            fn_items.append(
                f'<li id="{nid}" class="apparatus-item" role="doc-endnote">'
                f"{back_html} "
                f'<span class="fn-body">{_resolve_note_links_html(fn["tagged_text"], scans_rel_prefix=scans_rel_prefix, archive_id=archive_id, emitted_ref_ids=emitted_ref_ids, seen_page_ids=seen_page_ids)}</span>'
                f"</li>"
            )
        footnotes_html = (
            f'<section class="apparatus-zone" aria-label="Footnotes">'
            f'<h2 class="apparatus-heading">Critical Apparatus &amp; Notes</h2>'
            f'<ol class="apparatus-list">{"".join(fn_items)}</ol>'
            f"</section>"
        )

    prev_link = (
        f'<a href="{html.escape(prev_sec["slug"])}.html">← {html.escape(prev_sec["title"])}</a>'
        if prev_sec
        else "<span></span>"
    )
    next_link = (
        f'<a href="{html.escape(next_sec["slug"])}.html">{html.escape(next_sec["title"])} →</a>'
        if next_sec
        else "<span></span>"
    )

    return f"""<!DOCTYPE html>
<html lang="{html.escape(meta.get("language") or "en")}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(sec["title"])} — {html.escape(meta["title"])}</title>
  <link rel="stylesheet" href="../editorial.css">
</head>
<body class="editorial-shell" data-search-index="../search_index.json" data-chapters-prefix="">
  <header class="masthead">
    <div class="masthead-brand"><a href="../index.html">← {html.escape(meta["title"])}</a></div>
    <nav class="masthead-actions">
      <button type="button" class="ghost-action js-open-book-search" aria-label="Search inside this book">Search [Ctrl+K]</button>
      <a class="ghost-action" href="{html.escape(_format_proofing_href(proof_base_url, book_id=str(ast_doc["book_id"]), page_number=int(sec["start_page"]), from_chapters_subdir=True))}">Proofread This Chapter</a>
    </nav>
  </header>

  <article class="reading-grid">
    <header class="chapter-monument">
      <p class="imprint-kicker">{html.escape(sec["kind"].upper())} · FOLIOS {sec["start_page"]}–{sec["end_page"]}</p>
      <h1 class="chapter-display-title">{html.escape(sec["title"])}</h1>
    </header>

    <div class="chapter-stream">
      {"".join(body_parts)}
    </div>

    {footnotes_html}

    <nav class="chapter-pagination" aria-label="Chapter navigation">
      {prev_link}
      {next_link}
    </nav>
  </article>

  <!-- Native Top-Layer Glassmorphic Facsimile Scan Drawer -->
  <dialog class="ScanDrawer" id="scan-drawer" closedby="any" aria-labelledby="scan-drawer-title">
    <div class="ScanDrawer-panel">
      <header class="ScanDrawer-bar">
        <span id="scan-drawer-title" class="ScanDrawer-label">Source Facsimile</span>
        <div class="ScanDrawer-controls">
          <a id="scan-proof-link" class="ghost-action" data-book-id="{html.escape(str(ast_doc["book_id"]))}" href="{html.escape(_format_proofing_href(proof_base_url, book_id=str(ast_doc["book_id"]), from_chapters_subdir=True))}">Report / Edit Page</a>
          <button type="button" id="scan-drawer-close" class="ghost-action" autofocus>Close [Esc]</button>
        </div>
      </header>
      <div class="ScanDrawer-stage">
        <img id="scan-drawer-img" alt="Historical page scan">
      </div>
    </div>
  </dialog>
  {_SEARCH_MODAL_HTML}
  <script src="../reader.js" defer></script>
</body>
</html>
"""


def _render_html_table(
    table_node: dict[str, Any],
    *,
    scans_rel_prefix: str = "../proofing/scans",
    archive_id: str | None = None,
    emitted_ref_ids: dict[str, str] | None = None,
    seen_page_ids: set[int] | None = None,
) -> str:
    if table_node.get("caption_tagged"):
        cap_inner = _resolve_note_links_html(
            str(table_node["caption_tagged"]),
            scans_rel_prefix=scans_rel_prefix,
            archive_id=archive_id,
            emitted_ref_ids=emitted_ref_ids,
            seen_page_ids=seen_page_ids,
        )
        cap = f"<caption>{cap_inner}</caption>"
    elif table_node.get("caption"):
        cap = f"<caption>{html.escape(str(table_node['caption']))}</caption>"
    else:
        cap = ""
    thead_html = ""
    if table_node.get("header_rows"):
        h_rows = []
        for r in table_node["header_rows"]:
            ths = []
            for c in r["cells"]:
                cs = f' colspan="{c["colspan"]}"' if int(c.get("colspan") or 1) > 1 else ""
                rs = f' rowspan="{c["rowspan"]}"' if int(c.get("rowspan") or 1) > 1 else ""
                ths.append(
                    f'<th scope="col"{cs}{rs}>{_resolve_note_links_html(c["tagged_text"], scans_rel_prefix=scans_rel_prefix, archive_id=archive_id, emitted_ref_ids=emitted_ref_ids, seen_page_ids=seen_page_ids)}</th>'
                )
            h_rows.append(f"<tr>{''.join(ths)}</tr>")
        thead_html = f"<thead>{''.join(h_rows)}</thead>"

    b_rows = []
    for r in table_node["body_rows"]:
        role_cls = f' class="row-{html.escape(str(r.get("role") or "data"))}"'
        tds = []
        for c in r["cells"]:
            cs = f' colspan="{c["colspan"]}"' if int(c.get("colspan") or 1) > 1 else ""
            rs = f' rowspan="{c["rowspan"]}"' if int(c.get("rowspan") or 1) > 1 else ""
            al = ' class="num"' if c.get("align") == "right" else ""
            tds.append(
                f"<td{al}{cs}{rs}>{_resolve_note_links_html(c['tagged_text'], scans_rel_prefix=scans_rel_prefix, archive_id=archive_id, emitted_ref_ids=emitted_ref_ids, seen_page_ids=seen_page_ids)}</td>"
            )
        b_rows.append(f"<tr{role_cls}>{''.join(tds)}</tr>")

    return (
        f'<div class="ledger-table-wrap" role="region" aria-label="Statistical table" tabindex="0">'
        f'<table class="ledger-table" id="{html.escape(table_node["table_id"])}">'
        f"{cap}{thead_html}<tbody>{''.join(b_rows)}</tbody></table></div>"
    )


def _render_hugo_section(ast_doc: dict[str, Any], sec: dict[str, Any], *, weight: int) -> str:
    lines = [
        "---",
        f'title: "{sec["title"].replace(chr(34), chr(39))}"',
        f"weight: {weight}",
        f'book_id: "{ast_doc["book_id"]}"',
        f'collection: "{ast_doc["collection"]}"',
        f'edition_tier: "{ast_doc["edition_tier"]}"',
        f"start_page: {sec['start_page']}",
        f"end_page: {sec['end_page']}",
        "---",
        "",
    ]
    for node in sec["nodes"]:
        k = node["kind"]
        if k == "heading":
            hashes = "#" * (int(node.get("level") or 2) + 1)
            lines.append(f"{hashes} {_md_notes(node['tagged_text'])}\n")
        elif k in {"paragraph", "imprint"}:
            for m in node.get("margin_notes") or []:
                lbl_m = "Locus" if m.get("role") == "locus" else "Margin"
                lines.append(f"> _[{lbl_m}: {_md_notes(m['tagged_text'])}]_")
            p_md = _md_notes(node["tagged_text"])
            if k == "paragraph":
                p_md = _LEADING_OL_MARKER_RE.sub(r"\1\\.\2", p_md)
            lines.append(f"{p_md}\n")
        elif k == "list_item":
            for m in node.get("margin_notes") or []:
                lbl_m = "Locus" if m.get("role") == "locus" else "Margin"
                lines.append(f"  > _[{lbl_m}: {_md_notes(m['tagged_text'])}]_")
            lines.append(f"- {_md_notes(node['tagged_text'])}")
        elif k == "blockquote":
            for m in node.get("margin_notes") or []:
                lbl_m = "Locus" if m.get("role") == "locus" else "Margin"
                lines.append(f"> _[{lbl_m}: {_md_notes(m['tagged_text'])}]_")
            lines.append(f"> {_md_notes(node['tagged_text'])}\n")
        elif k == "verse":
            for m in node.get("margin_notes") or []:
                lbl_m = "Locus" if m.get("role") == "locus" else "Margin"
                lines.append(f"> _[{lbl_m}: {_md_notes(m['tagged_text'])}]_")
            v_lines = [vln for vln in split_tagged_lines(str(node["tagged_text"])) if vln.strip()]
            for v_i, vln in enumerate(v_lines):
                suffix = "  " if v_i + 1 < len(v_lines) else ""
                lines.append(f"> {_md_notes(vln)}{suffix}")
            lines.append("")
        elif k == "epigraph":
            for m in node.get("margin_notes") or []:
                lbl_m = "Locus" if m.get("role") == "locus" else "Margin"
                lines.append(f"> _[{lbl_m}: {_md_notes(m['tagged_text'])}]_")
            e_lines = [eln for eln in split_tagged_lines(str(node["tagged_text"])) if eln.strip()]
            for e_i, eln in enumerate(e_lines):
                suffix = "  " if e_i + 1 < len(e_lines) else ""
                lines.append(f"> {_format_md_epigraph_line(_md_notes(eln))}{suffix}")
            lines.append("")
        elif k == "toc_entry":
            lines.append(f"- {_md_notes(node['tagged_text'])}")
        elif k == "index_entry":
            for iln in split_tagged_lines(str(node["tagged_text"])):
                if iln.strip():
                    lines.append(f"- {_md_notes(iln)}")
        elif k == "figure":
            cap = node.get("caption_plain") or node["alt_text"]
            raw_fig_cap = str(node.get("caption_tagged") or "")
            fig_cap_md = re.sub(r"\s*\n+\s*", " ", _md_notes(raw_fig_cap)).strip() if "[[NOTE:" in raw_fig_cap else ""
            placeholder_txt = node.get("placeholder_label") or f"[Illustration on p. {node['printed_folio']}: {cap}]"
            if node.get("image_src"):
                lines.append(f"\n![{cap}](../../{node['image_src']})\n")
                if fig_cap_md:
                    lines.append(f"*{fig_cap_md}*\n")
            else:
                lines.append(f"\n*{fig_cap_md or placeholder_txt}*\n")
        elif k == "table":
            lines.append(_table_to_markdown(node))
        elif k == "missing_page_banner":
            lines.append(f"> **{node['message']}**\n")
    if sec.get("footnotes"):
        lines.append("\n### Notes\n")
        for fn in sec["footnotes"]:
            fol = fn.get("printed_folio") or fn.get("page_number") or ""
            if fn.get("is_unlinked"):
                lbl_prefix = f"({fn['label']}) " if fn["label"] not in {"Unmarked", "Note"} else ""
                lines.append(
                    f"[^{fn['note_id']}]: {lbl_prefix}[Unlinked note, p. {fol}] {_md_notes(fn['tagged_text'])}"
                )
            else:
                lbl_fmt = str(fn["label"]) if str(fn["label"]).startswith("[") else f"({fn['label']})"
                lines.append(f"[^{fn['note_id']}]: {lbl_fmt} {_md_notes(fn['tagged_text'])}")
        lines.append("")
    return "\n".join(lines)


EDITORIAL_CSS = """/* Akshara High-End Editorial & Architectural Grid Stylesheet */
:root {
  --surface-paper: #F7F4EC;
  --surface-elevated: rgba(247, 244, 236, 0.84);
  --ink-primary: #171513;
  --ink-secondary: #575049;
  --ink-muted: #857C72;
  --accent-burgundy: #6E242B;
  --rule-hairline: rgba(23, 21, 19, 0.14);
  --font-serif: "EB Garamond", "Source Serif 4", Georgia, serif;
  --font-sans: "IBM Plex Sans", system-ui, -apple-system, sans-serif;
}

* { box-sizing: border-box; }

body.editorial-shell {
  margin: 0;
  background: var(--surface-paper);
  color: var(--ink-primary);
  font-family: var(--font-serif);
  font-size: 1.22rem;
  line-height: 1.72;
  text-rendering: optimizeLegibility;
}

.masthead {
  position: sticky;
  top: 0;
  z-index: 20;
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem 1.2rem;
  justify-content: space-between;
  align-items: center;
  padding: 0.85rem 2.5rem;
  background: var(--surface-elevated);
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
  border-bottom: 1px solid var(--rule-hairline);
  font-family: var(--font-sans);
  font-size: 0.78rem;
  letter-spacing: 0.12em;
}

.masthead a { color: var(--ink-primary); text-decoration: none; }
.masthead-brand { min-width: 0; overflow-wrap: anywhere; }
.masthead-actions { display: flex; flex-wrap: wrap; gap: 0.65rem 1rem; align-items: center; }

@media (max-width: 640px) {
  .masthead { padding: 0.7rem 1.1rem; }
  .masthead-brand { flex: 1 1 100%; }
}

[id^="page-"], [id^="ref-"], [id^="sec-"], [id^="tbl-"], [id^="fig-"], .ledger-table-wrap, h2, h3, h4 {
  scroll-margin-top: 4.8rem;
}

.edition-pill {
  color: var(--accent-burgundy);
  font-weight: 600;
  text-transform: uppercase;
}

.ghost-action {
  padding: 0.35rem 0.75rem;
  border: 1px solid var(--rule-hairline);
  background: transparent;
  color: var(--ink-primary);
  font-family: var(--font-sans);
  font-size: 0.75rem;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  cursor: pointer;
  text-decoration: none;
}
.ghost-action:hover { border-color: var(--accent-burgundy); color: var(--accent-burgundy); }

/* Landing Grid */
.landing-grid {
  max-width: 1160px;
  margin: 0 auto;
  padding: 4.5rem 2.5rem 6rem;
  display: grid;
  grid-template-columns: minmax(280px, 5fr) minmax(320px, 7fr);
  gap: 4.5rem;
  align-items: start;
}

@media (max-width: 860px) {
  .landing-grid { grid-template-columns: 1fr; gap: 3rem; padding: 2.5rem 1.4rem; }
}

.imprint-kicker {
  font-family: var(--font-sans);
  font-size: 0.75rem;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  color: var(--ink-secondary);
  margin: 0 0 0.8rem;
}

.book-display-title, .chapter-display-title {
  font-weight: 500;
  font-size: clamp(2.2rem, 4vw, 3.3rem);
  line-height: 1.12;
  margin: 0 0 1rem;
}

.book-byline { font-size: 1.35rem; color: var(--ink-secondary); margin: 0 0 1.8rem; }
.botanical-divider { width: 220px; height: 24px; color: var(--accent-burgundy); margin: 1.5rem 0; }

.provenance-strip {
  display: flex;
  gap: 2.2rem;
  padding-top: 1.4rem;
  border-top: 1px solid var(--rule-hairline);
}
.metric { display: flex; flex-direction: column; }
.metric-val { font-family: var(--font-sans); font-size: 1.35rem; font-weight: 600; font-variant-numeric: tabular-nums; }
.metric-lbl { font-family: var(--font-sans); font-size: 0.72rem; letter-spacing: 0.08em; text-transform: uppercase; color: var(--ink-muted); }

.provenance-statement {
  font-family: var(--font-sans);
  font-size: 0.84rem;
  color: var(--ink-secondary);
  margin: 0.9rem 0 0;
}
.taxonomy-ledger {
  margin-top: 1.25rem;
  padding-top: 1rem;
  border-top: 1px solid var(--rule-hairline);
  display: flex;
  flex-direction: column;
  gap: 0.7rem;
}
.tax-group { display: flex; flex-direction: column; gap: 0.35rem; }
.tax-group-label {
  font-family: var(--font-sans);
  font-size: 0.68rem;
  font-weight: 600;
  letter-spacing: 0.1em;
  text-transform: uppercase;
  color: var(--ink-muted);
}
.tax-pills { display: flex; flex-wrap: wrap; gap: 0.38rem; }
.tax-pill {
  font-family: var(--font-sans);
  font-size: 0.72rem;
  line-height: 1.3;
  padding: 0.18rem 0.5rem;
  border: 1px solid var(--rule-hairline);
  color: var(--ink-secondary);
  background: rgba(23, 21, 19, 0.025);
}
.tax-provenance {
  color: #26486B;
  border-color: rgba(38, 72, 107, 0.32);
  background: rgba(38, 72, 107, 0.055);
}
.tax-diplomatic {
  color: var(--accent-burgundy);
  border-color: rgba(110, 36, 43, 0.28);
  background: rgba(110, 36, 43, 0.04);
}
.tax-archival { color: var(--ink-secondary); }

.download-shelf { margin-top: 2.4rem; }
.shelf-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  border-top: 1px solid var(--rule-hairline);
  border-left: 1px solid var(--rule-hairline);
}
@media (max-width: 560px) {
  .shelf-grid { grid-template-columns: 1fr; }
}
.shelf-item {
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
  padding: 0.75rem 0.9rem;
  border-right: 1px solid var(--rule-hairline);
  border-bottom: 1px solid var(--rule-hairline);
  color: var(--ink-primary);
  text-decoration: none;
  transition: background-color 0.15s ease, color 0.15s ease;
}
.shelf-item:hover {
  background: rgba(110, 36, 43, 0.045);
  color: var(--accent-burgundy);
}
.shelf-format {
  font-family: var(--font-sans);
  font-size: 0.8rem;
  font-weight: 600;
  letter-spacing: 0.05em;
  text-transform: uppercase;
}
.shelf-desc {
  font-family: var(--font-sans);
  font-size: 0.72rem;
  color: var(--ink-muted);
  line-height: 1.35;
}

.ledger-heading {
  font-family: var(--font-sans);
  font-size: 0.78rem;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  color: var(--ink-muted);
  border-bottom: 1px solid var(--rule-hairline);
  padding-bottom: 0.65rem;
  margin: 0 0 1rem;
}

.toc-list { list-style: none; padding: 0; margin: 0; }
.toc-row {
  display: grid;
  grid-template-columns: 7rem 1fr auto;
  gap: 1rem;
  padding: 0.7rem 0;
  border-bottom: 1px solid var(--rule-hairline);
  align-items: baseline;
}
.toc-kind { font-family: var(--font-sans); font-size: 0.7rem; text-transform: uppercase; letter-spacing: 0.1em; color: var(--ink-muted); }
.toc-link { color: var(--ink-primary); text-decoration: none; font-size: 1.15rem; }
.toc-link:hover { color: var(--accent-burgundy); }
.toc-folio { font-family: var(--font-sans); font-size: 0.8rem; font-variant-numeric: tabular-nums; color: var(--ink-secondary); }

/* Architectural Reading Grid with Outer Sidenote Track */
.reading-grid {
  max-width: 1040px;
  margin: 0 auto;
  padding: 4rem 2rem 6rem;
}

.chapter-monument {
  max-width: 68ch;
  margin-bottom: 3rem;
  padding-bottom: 1.8rem;
  border-bottom: 1px solid var(--rule-hairline);
}

.prose-unit {
  display: grid;
  grid-template-columns: minmax(0, 65ch) minmax(0, 22ch);
  gap: 2.5rem;
  align-items: start;
}
@media (max-width: 920px) {
  .prose-unit { grid-template-columns: 1fr; gap: 0.4rem; }
}

.prose-p, .imprint-line { margin: 0 0 1.15rem; grid-column: 1; text-align: justify; hyphens: auto; }
.prose-unit > blockquote, .prose-unit > .verse-stanza { margin: 0 0 1.15rem 1.4rem; grid-column: 1; }
.prose-unit > .epigraph-block { margin: 0.4rem 0 1.6rem 1.8rem; grid-column: 1; font-style: italic; color: var(--ink-secondary); border-left: 1px solid var(--rule-hairline); padding-left: 1rem; }
.editorial-list { margin: 0 0 1.15rem 1.4rem; padding: 0; grid-column: 1; }
.editorial-list li { margin-bottom: 0.45rem; text-align: justify; }
.index-entry { max-width: 65ch; margin: 0 0 0.3rem; padding-left: 1.5rem; text-indent: -1.5rem; font-size: 1.02rem; line-height: 1.5; }
.index-folio-link { color: var(--accent-burgundy); text-decoration: none; font-variant-numeric: tabular-nums; }
.index-folio-link:hover { text-decoration: underline; }
.sidenote-stack { grid-column: 2; display: flex; flex-direction: column; gap: 0.65rem; }
.shoulder-sidenote {
  font-size: 0.88rem;
  line-height: 1.45;
  color: var(--ink-secondary);
  border-left: 1px solid var(--accent-burgundy);
  padding-left: 0.75rem;
}
.shoulder-sidenote.is-locus {
  font-family: var(--font-sans);
  font-size: 0.75rem;
  letter-spacing: 0.04em;
  font-variant-numeric: tabular-nums;
  color: var(--ink-muted);
}

.sc { font-variant-caps: small-caps; letter-spacing: 0.04em; }
.unclear { border-bottom: 1px dashed var(--accent-burgundy); background: rgba(110, 36, 43, 0.06); }
.folio-turn, .folio-trigger {
  font-family: var(--font-sans);
  font-size: 0.74rem;
  color: var(--ink-muted);
  background: none;
  border: none;
  padding: 0;
  cursor: pointer;
  font-variant-numeric: tabular-nums;
}
.folio-trigger:hover { color: var(--accent-burgundy); text-decoration: underline; }
.page-rail-marker { margin: 1.2rem 0 0.35rem; }

/* Colonial & Economic Ledger Tables */
.ledger-table-wrap {
  margin: 2.2rem 0;
  overflow-x: auto;
  border-top: 1.5px solid var(--ink-primary);
  border-bottom: 1.5px solid var(--ink-primary);
}
.ledger-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.96rem;
  font-variant-numeric: tabular-nums lining-nums;
}
.ledger-table caption {
  text-align: left;
  font-weight: 600;
  padding: 0.6rem 0;
  color: var(--ink-primary);
}
.ledger-table th {
  font-family: var(--font-sans);
  font-size: 0.76rem;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  border-bottom: 1px solid var(--ink-primary);
  padding: 0.55rem 0.65rem;
  text-align: left;
}
.ledger-table td {
  padding: 0.42rem 0.65rem;
  border-bottom: 1px solid var(--rule-hairline);
}
.ledger-table td.num { text-align: right; white-space: nowrap; }
.ledger-table tr.row-subtotal td, .ledger-table tr.row-total td {
  font-weight: 600;
  border-top: 1px solid var(--ink-primary);
}

/* Apparatus & Plates */
.archival-plate { margin: 2.5rem 0; max-width: 65ch; }
.archival-plate img { max-width: 100%; height: auto; display: block; border: 1px solid var(--rule-hairline); }
.archival-plate figcaption { font-size: 0.92rem; color: var(--ink-secondary); margin-top: 0.6rem; }
.figure-placeholder {
  padding: 0.9rem 1.15rem;
  border: 1px dashed var(--rule-hairline);
  background: rgba(23, 21, 19, 0.025);
  font-family: var(--font-sans);
  font-size: 0.88rem;
  color: var(--ink-secondary);
}
.fn-unlinked { color: var(--accent-burgundy); font-family: var(--font-sans); font-size: 0.84rem; }

.missing-page-alert {
  padding: 1rem 1.25rem;
  margin: 1.8rem 0;
  border-left: 3px solid var(--accent-burgundy);
  background: rgba(110, 36, 43, 0.05);
  font-family: var(--font-sans);
  font-size: 0.9rem;
}

.apparatus-zone {
  margin-top: 3.5rem;
  padding-top: 1.5rem;
  border-top: 1px solid var(--rule-hairline);
  max-width: 68ch;
  font-size: 0.98rem;
}
.apparatus-heading {
  font-family: var(--font-sans);
  font-size: 0.76rem;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--ink-muted);
}
.fn-ref a { color: var(--accent-burgundy); text-decoration: none; padding: 0 0.12em; }

.chapter-pagination {
  margin-top: 4rem;
  padding-top: 1.5rem;
  border-top: 1px solid var(--rule-hairline);
  display: flex;
  justify-content: space-between;
  font-family: var(--font-sans);
  font-size: 0.88rem;
}
.chapter-pagination a { color: var(--ink-primary); text-decoration: none; }

/* Native Top-Layer Glassmorphic Scan Drawer (<dialog>) */
dialog:modal { overscroll-behavior: contain; }
dialog::backdrop { overflow: hidden; overscroll-behavior: contain; }
.ScanDrawer {
  inset: 0 0 0 auto;
  width: min(46rem, 92dvw);
  height: 100svh;
  max-width: none;
  max-height: none;
  margin: 0;
  padding: 0;
  border: 0;
  border-left: 1px solid var(--rule-hairline);
  background: rgba(247, 244, 236, 0.88);
  backdrop-filter: blur(20px);
  -webkit-backdrop-filter: blur(20px);
  color: var(--ink-primary);
}
.ScanDrawer::backdrop {
  background: rgba(18, 16, 14, 0.42);
}
.ScanDrawer-panel {
  display: grid;
  grid-template-rows: auto 1fr;
  height: 100%;
}
.ScanDrawer-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 0.85rem 1.25rem;
  border-bottom: 1px solid var(--rule-hairline);
  font-family: var(--font-sans);
  font-size: 0.8rem;
}
.ScanDrawer-controls { display: flex; gap: 0.6rem; }
.ScanDrawer-stage { overflow: auto; padding: 1.25rem; display: grid; place-items: start center; }
.ScanDrawer-stage img { max-width: 100%; height: auto; border: 1px solid var(--rule-hairline); }

/* Diacritic- & Ligature-Normalized In-Book Search Modal */
.SearchDialog {
  width: min(44rem, 94dvw);
  max-height: 82svh;
  margin: 7svh auto auto;
  padding: 0;
  border: 1px solid var(--rule-hairline);
  background: var(--surface-paper);
  color: var(--ink-primary);
  box-shadow: 0 24px 64px rgba(18, 16, 14, 0.24);
}
.SearchDialog::backdrop { background: rgba(18, 16, 14, 0.42); }
.SearchDialog-bar {
  display: flex;
  gap: 0.75rem;
  align-items: center;
  padding: 0.85rem 1.1rem;
  border-bottom: 1px solid var(--rule-hairline);
}
.SearchDialog-input {
  flex: 1;
  border: none;
  background: transparent;
  font-family: var(--font-serif);
  font-size: 1.15rem;
  color: var(--ink-primary);
  outline: none;
}
.SearchDialog-results {
  max-height: 64svh;
  overflow-y: auto;
  padding: 0.5rem 0;
  margin: 0;
  list-style: none;
}
.SearchDialog-item a {
  display: block;
  padding: 0.65rem 1.1rem;
  text-decoration: none;
  color: var(--ink-primary);
  border-bottom: 1px solid var(--rule-hairline);
}
.SearchDialog-item a:hover { background: rgba(110, 36, 43, 0.05); }
.SearchDialog-meta {
  font-family: var(--font-sans);
  font-size: 0.72rem;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--accent-burgundy);
  margin-bottom: 0.2rem;
}
.SearchDialog-snippet { font-size: 0.96rem; color: var(--ink-secondary); line-height: 1.45; }
"""

_SEARCH_MODAL_HTML = """  <dialog class="SearchDialog" id="book-search-dialog" closedby="any" aria-label="Search inside this volume">
    <div class="SearchDialog-bar">
      <input type="search" id="book-search-input" class="SearchDialog-input" placeholder="Search volume (ASCII matches diacritics &amp; ligatures: Poppaea, Erythraean, Karur…)" autocomplete="off">
      <button type="button" id="book-search-close" class="ghost-action">Esc</button>
    </div>
    <ul id="book-search-results" class="SearchDialog-results"></ul>
  </dialog>"""

READER_JS = """// Native Top-Layer <dialog> Facsimile Drawer + Diacritic-Normalized Book Search
(() => {
  const foldSearch = (s) => (s || '')
    .toLowerCase()
    .replace(/æ/g, 'ae')
    .replace(/œ/g, 'oe')
    .replace(/ß/g, 'ss')
    .replace(/ſ/g, 's')
    .replace(/đ/g, 'd')
    .replace(/ł/g, 'l')
    .replace(/ø/g, 'o')
    .normalize('NFD')
    .replace(/[\\u0300-\\u036f]/g, '');

  const drawer = document.getElementById('scan-drawer');
  if (drawer) {
    const img = document.getElementById('scan-drawer-img');
    const title = document.getElementById('scan-drawer-title');
    const closeBtn = document.getElementById('scan-drawer-close');
    const proofLink = document.getElementById('scan-proof-link');

    document.addEventListener('click', (ev) => {
      const btn = ev.target.closest('.folio-trigger');
      if (!btn) return;
      const page = btn.dataset.page;
      const scanSrc = btn.dataset.scan;
      const fallbackSrc = btn.dataset.fallbackScan;
      title.textContent = `Original Scan · Leaf ${page}`;
      img.onerror = () => {
        if (fallbackSrc && img.src !== fallbackSrc && !img.dataset.fellBack) {
          img.dataset.fellBack = '1';
          img.src = fallbackSrc;
        }
      };
      delete img.dataset.fellBack;
      img.src = scanSrc;
      if (proofLink) {
        const base = proofLink.getAttribute('href').split('#')[0];
        const bookId = proofLink.dataset.bookId;
        if (bookId && (base.startsWith('http://') || base.startsWith('https://'))) {
          proofLink.setAttribute('href', `${base.replace(/\\/$/, '')}/#desk/${bookId}/${page}`);
        } else {
          proofLink.setAttribute('href', `${base}#page-${page}`);
        }
      }
      drawer.showModal();
    });

    closeBtn?.addEventListener('click', () => drawer.close());
  }

  const searchDialog = document.getElementById('book-search-dialog');
  const searchInput = document.getElementById('book-search-input');
  const searchResults = document.getElementById('book-search-results');
  const searchClose = document.getElementById('book-search-close');
  let searchCache = null;

  async function ensureIndex() {
    if (searchCache) return searchCache;
    const url = document.body.dataset.searchIndex;
    if (!url) return [];
    try {
      const resp = await fetch(url);
      const data = await resp.json();
      searchCache = (data.entries || []).map((e) => ({ ...e, _folded: foldSearch(`${e.t} ${e.x}`) }));
    } catch {
      searchCache = [];
    }
    return searchCache;
  }

  function escapeHtml(s) {
    return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  async function openSearch() {
    if (!searchDialog) return;
    searchDialog.showModal();
    searchInput?.focus();
    await ensureIndex();
  }

  document.addEventListener('click', (ev) => {
    if (ev.target.closest('.js-open-book-search')) {
      openSearch();
    }
  });
  document.addEventListener('keydown', (ev) => {
    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'k') {
      ev.preventDefault();
      openSearch();
    }
  });
  searchClose?.addEventListener('click', () => searchDialog?.close());

  searchInput?.addEventListener('input', async () => {
    const q = foldSearch(searchInput.value.trim());
    if (!searchResults) return;
    if (q.length < 2) {
      searchResults.innerHTML = '';
      return;
    }
    const entries = await ensureIndex();
    const chapPrefix = document.body.dataset.chaptersPrefix || '';
    const hits = [];
    for (const e of entries) {
      if (e._folded.includes(q)) {
        hits.push(e);
        if (hits.length >= 40) break;
      }
    }
    if (!hits.length) {
      searchResults.innerHTML = '<li class="SearchDialog-item"><a href="#"><span class="SearchDialog-snippet">No matching passages found in this volume.</span></a></li>';
      return;
    }
    searchResults.innerHTML = hits.map((h) => (
      `<li class="SearchDialog-item"><a href="${escapeHtml(chapPrefix)}${escapeHtml(h.c)}.html#${escapeHtml(h.a)}">` +
      `<div class="SearchDialog-meta">${escapeHtml(h.t)} · p. ${escapeHtml(h.f)}</div>` +
      `<div class="SearchDialog-snippet">${escapeHtml(h.x)}</div></a></li>`
    )).join('');
  });
})();
"""

"""High-End Editorial + Modern Digital Art Web Reader & Hugo Content Exporter.

Adheres strictly to:
- Architectural typographic grids (rag-paper surface, hairline rules, outer marginalia column)
- Native top-layer `<dialog>` glassmorphic facsimile scan drawer (per modern-web-guidance)
- Tabular lining numerals for colonial economic tables
- Organic SVG ornaments and zero SaaS card clichés
"""

from __future__ import annotations

import html
import re
import shutil
from pathlib import Path
from typing import Any

from akshara.core import licence
from akshara.compiler.index_links import (
    collect_folio_targets,
    infer_book_volume,
    linkify_index_folios_html,
)
from akshara.compiler.index_tree import index_entry_plain_text, render_index_entry_html
from akshara.compiler.reading_edition import verse_inner_html
from akshara.compiler.render_hugo import (
    DEFAULT_PROOFING_APP_URL,
    format_proofing_href,
    render_hugo_edition,
)
from akshara.compiler.web_assets import EDITORIAL_CSS, READER_JS, _SEARCH_MODAL_HTML
from akshara.compiler.web_helpers import (
    _render_taxonomy_ledger_html as _render_taxonomy_ledger_html,
    _tier_badge_label as _tier_badge_label,
    build_download_shelf_items,
)
from akshara.core.atomic import atomic_write_json, atomic_write_text
from akshara.core.tags import note_breaks_html, parse_tagged_text, render_tagged_to_html, split_tagged_lines

_format_proofing_href = format_proofing_href

NOTE_PLACEHOLDER_HTML_RE = re.compile(r"<sup>\[\[NOTE:([^:\]]+):(?:(\d+):)?([^\]]+)\]\]</sup>")
BARE_NOTE_PLACEHOLDER_HTML_RE = re.compile(r"\[\[NOTE:([^:\]]+):(?:(\d+):)?([^\]]+)\]\]")
ENDNOTE_PLACEHOLDER_HTML_RE = re.compile(r"<sup>\[\[ENDNOTE:([^:\]]+):([^:\]]+):(\d+):([^\]]+)\]\]</sup>")
BARE_ENDNOTE_PLACEHOLDER_HTML_RE = re.compile(r"\[\[ENDNOTE:([^:\]]+):([^:\]]+):(\d+):([^\]]+)\]\]")
FOLIO_PLACEHOLDER_HTML_RE = re.compile(r"\[\[FOLIO:(\d+):(.*?)\]\]")
FNFOLIO_PLACEHOLDER_HTML_RE = re.compile(r"\[\[FNFOLIO:(\d+):(.*?)\]\]")


def _scan_urls_for_page(page_number: int, *, archive_id: str | None, scans_rel_prefix: str) -> tuple[str, str]:
    local_url = f"../{scans_rel_prefix}/page_{page_number:04d}.webp" if scans_rel_prefix else ""
    aid = (archive_id or "").strip()
    if aid:
        ia_url = f"https://archive.org/download/{aid}/page/n{max(0, page_number - 1)}_w1400.jpg"
        return ia_url, local_url
    return local_url, ""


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
    render_hugo: bool = True,
) -> dict[str, Any]:
    out = Path(out_dir)
    chapters_dir = out / "chapters"
    hugo_dir = out / "hugo"
    shutil.rmtree(chapters_dir, ignore_errors=True)
    shutil.rmtree(hugo_dir, ignore_errors=True)
    chapters_dir.mkdir(parents=True, exist_ok=True)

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

    # Render standalone chapter HTML pages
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

    if render_hugo:
        render_hugo_edition(ast_doc, hugo_dir, proof_base_url=proof_base_url)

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
    return collect_folio_targets(sections)


def _linkify_index_folios_html(
    rendered_html: str,
    *,
    cur_slug: str,
    folio_targets: dict[str, tuple[str, int]] | None,
    allow_leading_locator: bool = False,
    book_volume: int | None = None,
    entry_volume_state: list[int | None] | None = None,
) -> str:
    """Turn printed folio locators inside an index entry (`Akbar, 14, 28–30`) into verified chapter `#page-N` links."""
    return linkify_index_folios_html(
        rendered_html,
        folio_targets=folio_targets,
        build_href=lambda t_slug, t_pnum: f"#page-{t_pnum}" if t_slug == cur_slug else f"{t_slug}.html#page-{t_pnum}",
        allow_leading_locator=allow_leading_locator,
        book_volume=book_volume,
        entry_volume_state=entry_volume_state,
    )


def _build_book_search_records(sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build compact per-node search entries so readers can search diacritics/ligatures (`Poppaea` -> `Poppæa`) across chapters."""
    clean_re = re.compile(r"\[\[(?:NOTE|ENDNOTE|FOLIO|FNFOLIO):.*?\]\]")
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
            if k == "index_entry":
                txt = index_entry_plain_text(node)
            elif k in {
                "heading",
                "paragraph",
                "blockquote",
                "imprint",
                "verse",
                "epigraph",
                "list_item",
                "toc_entry",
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
            fn_parts: list[str] = []
            for fm in fn.get("margin_notes") or []:
                _, fm_p, _ = parse_tagged_text(clean_re.sub(" ", str(fm.get("tagged_text") or "")))
                if fm_p.strip():
                    fn_parts.append(fm_p.strip())
            _, lead_p, _ = parse_tagged_text(clean_re.sub(" ", str(fn.get("tagged_text") or "")))
            if lead_p.strip():
                fn_parts.append(lead_p.strip())
            for cn in fn.get("nodes") or []:
                ck = cn.get("kind")
                if ck == "table":
                    if cn.get("caption"):
                        fn_parts.append(str(cn["caption"]))
                    for r in [*(cn.get("header_rows") or []), *(cn.get("body_rows") or [])]:
                        for c in r.get("cells") or []:
                            cp = str(c.get("plain_text") or "").strip()
                            if cp:
                                fn_parts.append(cp)
                elif ck == "figure":
                    ft = str(cn.get("caption_plain") or cn.get("alt_text") or "").strip()
                    if ft:
                        fn_parts.append(ft)
                else:
                    _, cp_txt, _ = parse_tagged_text(clean_re.sub(" ", str(cn.get("tagged_text") or "")))
                    if cp_txt.strip():
                        fn_parts.append(cp_txt.strip())
            fn_txt = re.sub(r"\s+", " ", " ".join(fn_parts)).strip()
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

    def _sub_endnote(m: re.Match[str]) -> str:
        t_slug = html.escape(html.unescape(m.group(1)))
        eid = html.escape(html.unescape(m.group(2)))
        occ = html.escape(m.group(3))
        mark = html.escape(html.unescape(m.group(4)))
        return (
            f'<sup class="fn-ref"><a id="ref-{eid}-{occ}" href="{t_slug}.html#{eid}" '
            f'class="endnote-ref" role="doc-noteref">{mark}</a></sup>'
        )

    rendered = ENDNOTE_PLACEHOLDER_HTML_RE.sub(_sub_endnote, rendered)
    rendered = BARE_ENDNOTE_PLACEHOLDER_HTML_RE.sub(_sub_endnote, rendered)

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

    download_items = build_download_shelf_items(
        book_id,
        has_pdf=has_pdf,
        has_datasets=has_datasets,
        has_epub=has_epub,
        has_tei=has_tei,
        has_ast_json=has_ast_json,
    )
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
        <h2 id="download-shelf-heading" class="ledger-heading">Download &amp; Reuse This Edition ({licence.NAME})</h2>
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
    book_volume = infer_book_volume(ast_doc)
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
            proof_href = _format_proofing_href(
                proof_base_url,
                book_id=str(ast_doc["book_id"]),
                page_number=pnum,
                from_chapters_subdir=True,
            )
            body_parts.append(
                f'<aside class="missing-page-alert" role="alert"{id_attr}>'
                f"<strong>Archival Gap · Page {pnum}:</strong> {html.escape(node['message'])} "
                f'<a href="{html.escape(proof_href)}">Transcribe from Scan →</a>'
                f"</aside>"
            )
        elif kind == "heading":
            lvl = max(1, min(3, int(node.get("level") or 2)))
            tag = f"h{lvl + 1}"
            eid = str(node.get("endnote_id") or "")
            en_id = f' id="{html.escape(eid)}"' if eid else ""
            en_back = (
                f' <a class="fn-back" href="{html.escape(str(node["endnote_source_slug"]))}.html#{html.escape(str(node["endnote_backlinks"][0]))}" role="doc-backlink" aria-label="Back to text">↩</a>'
                if eid and node.get("endnote_source_slug") and node.get("endnote_backlinks")
                else ""
            )
            body_parts.append(
                f'<{tag}{en_id} class="sec-h{lvl}">{_resolve_note_links_html(node["tagged_text"], scans_rel_prefix=scans_rel_prefix, archive_id=archive_id, emitted_ref_ids=emitted_ref_ids, seen_page_ids=seen_page_ids)}{en_back}</{tag}>'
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
            eid = str(node.get("endnote_id") or "")
            en_id = f' id="{html.escape(eid)}"' if eid else ""
            en_back = (
                f' <a class="fn-back" href="{html.escape(str(node["endnote_source_slug"]))}.html#{html.escape(str(node["endnote_backlinks"][0]))}" role="doc-backlink" aria-label="Back to text">↩</a>'
                if eid and node.get("endnote_source_slug") and node.get("endnote_backlinks")
                else ""
            )
            if kind == "blockquote":
                body_parts.append(
                    f'<div class="prose-unit">{sidenotes_html}<blockquote{en_id}><p>{inner}{en_back}</p></blockquote></div>'
                )
            else:
                cls = "imprint-line" if kind == "imprint" else "prose-p"
                body_parts.append(
                    f'<div class="prose-unit">{sidenotes_html}<p{en_id} class="{cls}">{inner}{en_back}</p></div>'
                )
        elif kind == "verse":
            sidenotes_html = _render_sidenote_stack_html(
                node.get("margin_notes") or [],
                scans_rel_prefix=scans_rel_prefix,
                archive_id=archive_id,
                emitted_ref_ids=emitted_ref_ids,
                seen_page_ids=seen_page_ids,
            )
            lines_html = verse_inner_html(
                [
                    _resolve_note_links_html(
                        ln,
                        scans_rel_prefix=scans_rel_prefix,
                        archive_id=archive_id,
                        emitted_ref_ids=emitted_ref_ids,
                        seen_page_ids=seen_page_ids,
                    )
                    for ln in split_tagged_lines(str(node["tagged_text"]))
                    if ln.strip()
                ],
                stanza_label=node.get("stanza_label"),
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
            body_parts.append(
                render_index_entry_html(
                    node,
                    inline_fn=lambda ln: _resolve_note_links_html(
                        ln,
                        scans_rel_prefix=scans_rel_prefix,
                        archive_id=archive_id,
                        emitted_ref_ids=emitted_ref_ids,
                        seen_page_ids=seen_page_ids,
                    ),
                    folio_targets=folio_targets,
                    build_href=lambda t_slug, t_pnum: (
                        f"#page-{t_pnum}" if t_slug == cur_slug else f"{t_slug}.html#page-{t_pnum}"
                    ),
                    book_volume=book_volume,
                    web_block=True,
                )
            )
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
            sidenotes_html = _render_sidenote_stack_html(
                node.get("margin_notes") or [],
                scans_rel_prefix=scans_rel_prefix,
                archive_id=archive_id,
                emitted_ref_ids=emitted_ref_ids,
                seen_page_ids=seen_page_ids,
            )
            tbl_html = _render_html_table(
                node,
                scans_rel_prefix=scans_rel_prefix,
                archive_id=archive_id,
                emitted_ref_ids=emitted_ref_ids,
                seen_page_ids=seen_page_ids,
            )
            body_parts.append(
                f'<div class="prose-unit">{sidenotes_html}{tbl_html}</div>' if sidenotes_html else tbl_html
            )
        n_idx += 1

    sec_start = int(sec.get("start_page") or 0)
    if sec_start > 0 and sec_start not in seen_page_ids:
        seen_page_ids.add(sec_start)
        body_parts.insert(0, f'<span id="page-{sec_start}" class="sec-page-anchor" aria-hidden="true"></span>')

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
            fn_lead_raw = str(fn.get("tagged_text") or "")
            fn_lead_html = (
                f' <span class="fn-body">{note_breaks_html(_resolve_note_links_html(fn_lead_raw, scans_rel_prefix=scans_rel_prefix, archive_id=archive_id, emitted_ref_ids=emitted_ref_ids, seen_page_ids=seen_page_ids))}</span>'
                if fn_lead_raw.strip()
                else ""
            )
            fn_side_html = "".join(
                f'<aside class="fn-sidenote">{_resolve_note_links_html(str(m.get("tagged_text") or ""), scans_rel_prefix=scans_rel_prefix, archive_id=archive_id, emitted_ref_ids=emitted_ref_ids, seen_page_ids=seen_page_ids)}</aside>'
                for m in fn.get("margin_notes") or []
            )
            fn_child_parts: list[str] = []
            for cn in fn.get("nodes") or []:
                ck = cn.get("kind")
                if ck == "table":
                    fn_child_parts.append(
                        _render_html_table(
                            cn,
                            scans_rel_prefix=scans_rel_prefix,
                            archive_id=archive_id,
                            emitted_ref_ids=emitted_ref_ids,
                            seen_page_ids=seen_page_ids,
                        )
                    )
                elif ck == "figure":
                    ph = (
                        cn.get("placeholder_label")
                        or f"[Plate on p. {cn.get('printed_folio', '')}: {cn.get('alt_text', '')}]"
                    )
                    im_h = (
                        f'<img src="../../{html.escape(str(cn["image_src"]))}" alt="{html.escape(str(cn.get("alt_text") or ""))}" loading="lazy">'
                        if cn.get("image_src")
                        else f'<div class="figure-placeholder">{html.escape(str(ph))}</div>'
                    )
                    cp_h = (
                        f"<figcaption>{_resolve_note_links_html(str(cn['caption_tagged']), scans_rel_prefix=scans_rel_prefix, archive_id=archive_id, emitted_ref_ids=emitted_ref_ids, seen_page_ids=seen_page_ids)}</figcaption>"
                        if cn.get("caption_tagged")
                        else ""
                    )
                    fn_child_parts.append(
                        f'<figure class="archival-plate fn-plate" id="{html.escape(str(cn.get("figure_id") or ""))}">{im_h}{cp_h}</figure>'
                    )
                elif ck == "heading":
                    fn_child_parts.append(
                        f'<p class="fn-subhead">{_resolve_note_links_html(str(cn.get("tagged_text") or ""), scans_rel_prefix=scans_rel_prefix, archive_id=archive_id, emitted_ref_ids=emitted_ref_ids, seen_page_ids=seen_page_ids)}</p>'
                    )
                elif ck == "verse":
                    vl_html = verse_inner_html(
                        [
                            _resolve_note_links_html(
                                ln,
                                scans_rel_prefix=scans_rel_prefix,
                                archive_id=archive_id,
                                emitted_ref_ids=emitted_ref_ids,
                                seen_page_ids=seen_page_ids,
                            )
                            for ln in split_tagged_lines(str(cn.get("tagged_text") or ""))
                            if ln.strip()
                        ],
                        stanza_label=cn.get("stanza_label"),
                    )
                    fn_child_parts.append(f'<div class="verse-stanza fn-verse">{vl_html}</div>')
                elif ck == "blockquote":
                    fn_child_parts.append(
                        f'<blockquote class="fn-quote"><p>{_resolve_note_links_html(str(cn.get("tagged_text") or ""), scans_rel_prefix=scans_rel_prefix, archive_id=archive_id, emitted_ref_ids=emitted_ref_ids, seen_page_ids=seen_page_ids)}</p></blockquote>'
                    )
                elif str(cn.get("tagged_text") or "").strip():
                    fn_child_parts.append(
                        f'<p class="fn-para">{_resolve_note_links_html(str(cn.get("tagged_text") or ""), scans_rel_prefix=scans_rel_prefix, archive_id=archive_id, emitted_ref_ids=emitted_ref_ids, seen_page_ids=seen_page_ids)}</p>'
                    )
            fn_children_wrap = f'<div class="fn-children">{"".join(fn_child_parts)}</div>' if fn_child_parts else ""
            fn_items.append(
                f'<li id="{nid}" class="apparatus-item" role="doc-endnote">'
                f"{fn_side_html}{back_html}{fn_lead_html}{fn_children_wrap}"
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

    start_fol = str(sec.get("printed_start_folio") or sec["start_page"])
    end_fol = str(sec.get("printed_end_folio") or sec["end_page"])
    folio_span = f"P. {start_fol}" if start_fol == end_fol else f"PP. {start_fol}–{end_fol}"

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
      <p class="imprint-kicker">{html.escape(sec["kind"].upper())} · {html.escape(folio_span)}</p>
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

    spread = table_node.get("spread_layout") or {}
    spread_attr = (
        f' data-spread="horizontal" data-panels="{len(spread.get("panel_pages") or [])}"'
        if spread.get("kind") == "horizontal_spread"
        else ""
    )
    return (
        f'<div class="ledger-table-wrap"{spread_attr} role="region" aria-label="Statistical table" tabindex="0">'
        f'<table class="ledger-table" id="{html.escape(table_node["table_id"])}">'
        f"{cap}{thead_html}<tbody>{''.join(b_rows)}</tbody></table></div>"
    )

"""Standalone Editorial Web Reader (`ReadingAST -> web/`).

Zone A leaf renderer (`AGENTS.md` §D3, §D8): renders architectural typographic HTML,
native `<dialog>` facsimile scan drawers, and diacritic-folded `search_index.json` without
coupling to any sibling `render_*` module.
"""

from __future__ import annotations

import html
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from akshara.compiler.house_type import (
    aux_font_face_css,
    font_face_css,
    subset_aux_woff2,
    subset_woff2,
)
from akshara.compiler.index_links import collect_folio_targets, infer_book_volume
from akshara.compiler.index_tree import render_index_entry_html
from akshara.compiler.inline_markers import (
    BARE_ENDNOTE_PLACEHOLDER_RE as BARE_ENDNOTE_PLACEHOLDER_HTML_RE,
)
from akshara.compiler.inline_markers import (
    BARE_NOTE_PLACEHOLDER_RE as BARE_NOTE_PLACEHOLDER_HTML_RE,
)
from akshara.compiler.inline_markers import (
    ENDNOTE_PLACEHOLDER_SUP_RE as ENDNOTE_PLACEHOLDER_HTML_RE,
)
from akshara.compiler.inline_markers import (
    FNFOLIO_PLACEHOLDER_RE as FNFOLIO_PLACEHOLDER_HTML_RE,
)
from akshara.compiler.inline_markers import (
    FOLIO_PLACEHOLDER_RE as FOLIO_PLACEHOLDER_HTML_RE,
)
from akshara.compiler.inline_markers import (
    NOTE_PLACEHOLDER_SUP_RE as NOTE_PLACEHOLDER_HTML_RE,
)
from akshara.compiler.reading_edition import (
    front_pages,
    split_display_title,
    verse_inner_html,
    with_opening_small_caps,
)
from akshara.compiler.toc_links import collect_toc_folio_targets, render_printed_toc_html, should_link_section_toc
from akshara.compiler.web_assets import _SEARCH_MODAL_HTML, EDITORIAL_CSS, READER_JS
from akshara.compiler.web_helpers import (
    DEFAULT_PROOFING_APP_URL,
    build_download_shelf_items,
    format_proofing_href,
)
from akshara.compiler.web_helpers import (
    _render_taxonomy_ledger_html as _render_taxonomy_ledger_html,
)
from akshara.compiler.web_helpers import (
    _tier_badge_label as _tier_badge_label,
)
from akshara.compiler.web_helpers import (
    build_book_search_records as _build_book_search_records,
)
from akshara.core import licence
from akshara.core.atomic import atomic_write_json, atomic_write_text
from akshara.core.tags import note_breaks_html, render_tagged_to_html, split_tagged_lines

_format_proofing_href = format_proofing_href


def _scan_urls_for_page(page_number: int, *, archive_id: str | None, scans_rel_prefix: str) -> tuple[str, str]:
    local_url = f"../{scans_rel_prefix}/page_{page_number:04d}.webp" if scans_rel_prefix else ""
    aid = (archive_id or "").strip()
    if aid:
        ia_url = f"https://archive.org/download/{aid}/page/n{max(0, page_number - 1)}_w1400.jpg"
        return ia_url, local_url
    return local_url, ""


def _runs_html(paragraph: list[tuple[str, str | None]]) -> str:
    return "".join(
        f'<a href="{html.escape(url, quote=True)}">{html.escape(text)}</a>' if url else html.escape(text)
        for text, url in paragraph
    )


def _resolve_section_display(sec: dict[str, Any]) -> tuple[str, str, str, bool]:
    """Return `(display_label, display_title, nav_title, is_title_leaf)` for both ReadingAST and raw BookAST."""
    if sec.get("is_title_leaf_frontmatter"):
        nav = str(sec.get("nav_title") or "Original Title Leaf")
        return "", "", nav, True
    if "display_title" in sec:
        lbl = str(sec.get("display_label") or "")
        ttl = str(sec.get("display_title") or sec.get("title") or "")
        nav = str(sec.get("nav_title") or (f"{lbl} — {ttl}" if lbl else ttl))
        return lbl, ttl, nav, False
    lbl, ttl = split_display_title(str(sec.get("title") or ""))
    nav = f"{lbl} — {ttl}" if lbl else ttl
    return lbl, ttl, nav, False


def _write_web_fonts_and_css(ast_doc: dict[str, Any], out: Path, html_pages: list[str]) -> None:
    """Subset EB Garamond + any needed auxiliary Noto fallback faces into `web/assets/fonts/` and write `editorial.css`."""
    fonts_dir = out / "assets" / "fonts"
    shutil.rmtree(fonts_dir, ignore_errors=True)
    fonts_dir.mkdir(parents=True, exist_ok=True)
    meta = ast_doc.get("metadata") or {}
    visible = (
        "".join(html.unescape(re.sub(r"<[^>]+>", "", p)) for p in html_pages)
        + str(meta.get("title") or "").upper()
        + "AKSHARA Search Proofread Critical Apparatus Architectural Contents"
    )
    house_urls: dict[str, str] = {}
    for style, raw_bytes in subset_woff2(visible).items():
        fname = f"garamond-{style}.woff2"
        (fonts_dir / fname).write_bytes(raw_bytes)
        house_urls[style] = f"assets/fonts/{fname}"
    aux_urls: dict[str, str] = {}
    for slug, raw_bytes in subset_aux_woff2(visible).items():
        fname = f"{slug}.woff2"
        (fonts_dir / fname).write_bytes(raw_bytes)
        aux_urls[slug] = f"assets/fonts/{fname}"
    aux_css = aux_font_face_css(aux_urls)
    full_css = font_face_css(house_urls) + (f"\n{aux_css}" if aux_css else "") + "\n" + EDITORIAL_CSS
    atomic_write_text(out / "editorial.css", full_css)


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
    shutil.rmtree(chapters_dir, ignore_errors=True)
    chapters_dir.mkdir(parents=True, exist_ok=True)

    atomic_write_text(out / "reader.js", READER_JS)

    sections = ast_doc["sections"]
    folio_targets = _collect_emitted_folio_targets(sections)
    toc_folio_targets = collect_toc_folio_targets(sections)
    search_records = _build_book_search_records(sections)
    atomic_write_json(out / "search_index.json", {"book_id": ast_doc["book_id"], "entries": search_records})

    local_scans_dir = (out / scans_rel_prefix).resolve() if scans_rel_prefix else None
    effective_scans_prefix = (
        scans_rel_prefix
        if (local_scans_dir is not None and local_scans_dir.is_dir() and any(local_scans_dir.glob("page_*.webp")))
        else ""
    )

    rendered_pages: list[str] = []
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
            toc_folio_targets=toc_folio_targets,
        )
        atomic_write_text(chapters_dir / f"{sec['slug']}.html", chap_html)
        rendered_pages.append(chap_html)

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
    rendered_pages.append(index_html)
    _write_web_fonts_and_css(ast_doc, out, rendered_pages)
    return {
        "web_index": str(out / "index.html"),
        "chapter_count": len(sections),
    }


def _collect_emitted_folio_targets(sections: list[dict[str, Any]]) -> dict[str, tuple[str, int]]:
    """Map printed folio strings (`'14'`, `'xii'`) to `(chapter_slug, page_number)` strictly for pages
    that emit `id="page-{pnum}"` in their rendered chapter HTML.
    """
    return collect_folio_targets(sections)


def _resolve_note_links_html(
    tagged_text: str,
    *,
    scans_rel_prefix: str = "../proofing/scans",
    archive_id: str | None = None,
    emitted_ref_ids: dict[str, str] | None = None,
    emitted_ref_lists: dict[str, list[str]] | None = None,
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
        if emitted_ref_lists is not None:
            emitted_ref_lists.setdefault(raw_nid, []).append(raw_ref)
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
        d_lbl, d_ttl, nav_ttl, is_leaf = _resolve_section_display(sec)
        kind_disp = d_lbl if d_lbl else str(sec["kind"])
        link_disp = nav_ttl if is_leaf else (d_ttl or str(sec["title"]))
        toc_rows.append(
            f'<li class="toc-row">'
            f'<span class="toc-kind">{html.escape(kind_disp)}</span>'
            f'<a class="toc-link" href="chapters/{html.escape(sec["slug"])}.html">{html.escape(link_disp)}</a>'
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

    front = ast_doc.get("front") or front_pages(ast_doc, {})
    colophon_paras = "".join(f"<p>{_runs_html(p)}</p>" for p in [*front.get("about", []), *front.get("source", [])])
    colophon_html = (
        f'<div class="edition-colophon" aria-labelledby="edition-colophon-heading">'
        f'<h2 id="edition-colophon-heading" class="ledger-heading">About Akshara &amp; Archival Witness</h2>'
        f"{colophon_paras}</div>"
        if colophon_paras
        else ""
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
      {colophon_html}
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
    emitted_ref_lists: dict[str, list[str]],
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
            emitted_ref_lists=emitted_ref_lists,
            seen_page_ids=seen_page_ids,
        )
        items.append(f'<aside class="{cls}">{inner_m}</aside>')
    return f'<div class="sidenote-stack">{"".join(items)}</div>'


@dataclass(slots=True)
class _WebSectionCtx:
    book_id: str
    book_volume: int | None
    archive_id: Any
    cur_slug: str
    proof_base_url: str
    scans_rel_prefix: str
    folio_targets: dict[str, tuple[str, int]] | None
    toc_folio_targets: dict[str, tuple[str, int]] | None = None
    emitted_ref_ids: dict[str, str] = field(default_factory=dict)
    emitted_ref_lists: dict[str, list[str]] = field(default_factory=dict)
    seen_page_ids: set[int] = field(default_factory=set)

    def inline(self, text: str) -> str:
        return _resolve_note_links_html(
            text,
            scans_rel_prefix=self.scans_rel_prefix,
            archive_id=self.archive_id,
            emitted_ref_ids=self.emitted_ref_ids,
            emitted_ref_lists=self.emitted_ref_lists,
            seen_page_ids=self.seen_page_ids,
        )

    def sidenotes(self, m_notes: list[dict[str, Any]]) -> str:
        return _render_sidenote_stack_html(
            m_notes,
            scans_rel_prefix=self.scans_rel_prefix,
            archive_id=self.archive_id,
            emitted_ref_ids=self.emitted_ref_ids,
            emitted_ref_lists=self.emitted_ref_lists,
            seen_page_ids=self.seen_page_ids,
        )

    def en_attrs(self, node: dict[str, Any]) -> tuple[str, str]:
        eid = str(node.get("endnote_id") or "")
        if not eid:
            return "", ""
        en_id = f' id="{html.escape(eid)}"'
        if node.get("endnote_source_slug") and node.get("endnote_backlinks"):
            href = (
                f"{html.escape(str(node['endnote_source_slug']))}.html#{html.escape(str(node['endnote_backlinks'][0]))}"
            )
            return en_id, f' <a class="fn-back" href="{href}" role="doc-backlink" aria-label="Back to text">↩</a>'
        return en_id, ""

    def render_body_node(self, node: dict[str, Any]) -> str:
        kind = node["kind"]
        if kind == "page_anchor":
            pnum = int(node["page_number"])
            folio = html.escape(str(node["printed_folio"]))
            primary_scan, fallback_scan = _scan_urls_for_page(
                pnum, archive_id=self.archive_id, scans_rel_prefix=self.scans_rel_prefix
            )
            id_attr = ""
            if pnum not in self.seen_page_ids:
                self.seen_page_ids.add(pnum)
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
            return f'<div class="page-rail-marker"{id_attr}>{marker_inner}</div>'
        if kind == "missing_page_banner":
            pnum = int(node["page_number"])
            id_attr = ""
            if pnum not in self.seen_page_ids:
                self.seen_page_ids.add(pnum)
                id_attr = f' id="page-{pnum}"'
            proof_href = _format_proofing_href(
                self.proof_base_url, book_id=self.book_id, page_number=pnum, from_chapters_subdir=True
            )
            return (
                f'<aside class="missing-page-alert" role="alert"{id_attr}>'
                f"<strong>Archival Gap · Page {pnum}:</strong> {html.escape(node['message'])} "
                f'<a href="{html.escape(proof_href)}">Transcribe from Scan →</a></aside>'
            )
        if kind == "heading":
            lvl = max(1, min(3, int(node.get("level") or 2)))
            tag = f"h{lvl + 1}"
            en_id, en_back = self.en_attrs(node)
            return f'<{tag}{en_id} class="sec-h{lvl}">{self.inline(node["tagged_text"])}{en_back}</{tag}>'
        if node.get("glossary_entry"):
            sidenotes_html = self.sidenotes(node.get("margin_notes") or [])
            inner = self.inline(node["tagged_text"])
            en_id, en_back = self.en_attrs(node)
            return (
                f'<div class="prose-unit">{sidenotes_html}<p{en_id} class="glossary-entry">{inner}{en_back}</p></div>'
            )
        if kind in {"paragraph", "blockquote", "imprint"}:
            sidenotes_html = self.sidenotes(node.get("margin_notes") or [])
            raw_tagged = with_opening_small_caps(node["tagged_text"]) if node.get("opening") else node["tagged_text"]
            inner = self.inline(raw_tagged)
            en_id, en_back = self.en_attrs(node)
            if kind == "blockquote":
                return f'<div class="prose-unit">{sidenotes_html}<blockquote{en_id}><p>{inner}{en_back}</p></blockquote></div>'
            cls = (
                "imprint-line" if kind == "imprint" else ("prose-p prose-opening" if node.get("opening") else "prose-p")
            )
            return f'<div class="prose-unit">{sidenotes_html}<p{en_id} class="{cls}">{inner}{en_back}</p></div>'
        if kind == "verse":
            sidenotes_html = self.sidenotes(node.get("margin_notes") or [])
            lines_html = verse_inner_html(
                [self.inline(ln) for ln in split_tagged_lines(str(node["tagged_text"])) if ln.strip()],
                stanza_label=node.get("stanza_label"),
            )
            return f'<div class="prose-unit">{sidenotes_html}<div class="verse-stanza">{lines_html}</div></div>'
        if kind == "epigraph":
            sidenotes_html = self.sidenotes(node.get("margin_notes") or [])
            elines_html = "<br>\n".join(
                self.inline(ln) for ln in split_tagged_lines(str(node["tagged_text"])) if ln.strip()
            )
            return f'<div class="prose-unit">{sidenotes_html}<blockquote class="epigraph-block"><p>{elines_html}</p></blockquote></div>'
        if kind == "toc_entry":
            return render_printed_toc_html(
                str(node["tagged_text"]),
                inline_fn=self.inline,
                folio_targets=self.toc_folio_targets,
                build_href=lambda t_slug, t_pnum: (
                    f"#page-{t_pnum}" if t_slug == self.cur_slug else f"{t_slug}.html#page-{t_pnum}"
                ),
                row_class="printed-toc-line printed-toc-linked",
                plain_class="printed-toc-line",
            )
        if kind == "index_entry":
            return render_index_entry_html(
                node,
                inline_fn=self.inline,
                folio_targets=self.folio_targets,
                build_href=lambda t_slug, t_pnum: (
                    f"#page-{t_pnum}" if t_slug == self.cur_slug else f"{t_slug}.html#page-{t_pnum}"
                ),
                book_volume=self.book_volume,
                web_block=True,
            )
        if kind == "figure":
            placeholder_txt = (
                node.get("placeholder_label") or f"[Plate on p. {node['printed_folio']}: {node['alt_text']}]"
            )
            img_html = (
                f'<img src="../../{html.escape(node["image_src"])}" alt="{html.escape(node["alt_text"])}" loading="lazy">'
                if node.get("image_src")
                else f'<div class="figure-placeholder">{html.escape(str(placeholder_txt))}</div>'
            )
            cap_html = (
                f"<figcaption>{self.inline(node['caption_tagged'])}</figcaption>" if node.get("caption_tagged") else ""
            )
            return f'<figure class="archival-plate" id="{html.escape(node["figure_id"])}">{img_html}{cap_html}</figure>'
        if kind == "table":
            sidenotes_html = self.sidenotes(node.get("margin_notes") or [])
            tbl_html = _render_html_table(
                node,
                scans_rel_prefix=self.scans_rel_prefix,
                archive_id=self.archive_id,
                emitted_ref_ids=self.emitted_ref_ids,
                emitted_ref_lists=self.emitted_ref_lists,
                seen_page_ids=self.seen_page_ids,
            )
            return f'<div class="prose-unit">{sidenotes_html}{tbl_html}</div>' if sidenotes_html else tbl_html
        return ""

    def render_fn_child_node(self, cn: dict[str, Any]) -> str:
        ck = cn.get("kind")
        if ck == "table":
            return _render_html_table(
                cn,
                scans_rel_prefix=self.scans_rel_prefix,
                archive_id=self.archive_id,
                emitted_ref_ids=self.emitted_ref_ids,
                emitted_ref_lists=self.emitted_ref_lists,
                seen_page_ids=self.seen_page_ids,
            )
        if ck == "figure":
            ph = cn.get("placeholder_label") or f"[Plate on p. {cn.get('printed_folio', '')}: {cn.get('alt_text', '')}]"
            im_h = (
                f'<img src="../../{html.escape(str(cn["image_src"]))}" alt="{html.escape(str(cn.get("alt_text") or ""))}" loading="lazy">'
                if cn.get("image_src")
                else f'<div class="figure-placeholder">{html.escape(str(ph))}</div>'
            )
            cp_h = (
                f"<figcaption>{self.inline(str(cn['caption_tagged']))}</figcaption>" if cn.get("caption_tagged") else ""
            )
            return f'<figure class="archival-plate fn-plate" id="{html.escape(str(cn.get("figure_id") or ""))}">{im_h}{cp_h}</figure>'
        if ck == "heading":
            return f'<p class="fn-subhead">{self.inline(str(cn.get("tagged_text") or ""))}</p>'
        if ck == "verse":
            vl_html = verse_inner_html(
                [self.inline(ln) for ln in split_tagged_lines(str(cn.get("tagged_text") or "")) if ln.strip()],
                stanza_label=cn.get("stanza_label"),
            )
            return f'<div class="verse-stanza fn-verse">{vl_html}</div>'
        if ck == "blockquote":
            return f'<blockquote class="fn-quote"><p>{self.inline(str(cn.get("tagged_text") or ""))}</p></blockquote>'
        if str(cn.get("tagged_text") or "").strip():
            return f'<p class="fn-para">{self.inline(str(cn.get("tagged_text") or ""))}</p>'
        return ""

    def render_footnotes_zone(self, footnotes: list[dict[str, Any]]) -> str:
        if not footnotes:
            return ""
        fn_items = []
        for fn in footnotes:
            raw_nid = str(fn["note_id"])
            nid, lbl = html.escape(raw_nid), html.escape(fn["label"])
            fol_esc = html.escape(str(fn.get("printed_folio") or fn.get("page_number") or ""))
            lbl_disp = lbl if str(fn["label"]).startswith("[") else f"{lbl}."
            refs = self.emitted_ref_lists.get(raw_nid) or (
                [self.emitted_ref_ids[raw_nid]] if raw_nid in self.emitted_ref_ids else []
            )
            multi_back_html = ""
            if refs:
                back_html = (
                    f'<a class="fn-backlink" href="#{html.escape(refs[0])}" aria-label="Return to text">{lbl_disp}</a>'
                )
                if len(refs) > 1:
                    multi_links = " ".join(
                        f'<a href="#{html.escape(rid)}" role="doc-backlink" aria-label="Back to reference {b_i}">↑{b_i}</a>'
                        for b_i, rid in enumerate(refs, start=1)
                    )
                    multi_back_html = f' <span class="fn-multiback">{multi_links}</span>'
            elif fn.get("is_unlinked"):
                lbl_prefix = f"{lbl} · " if fn["label"] not in {"Unmarked", "Note"} else ""
                back_html = (
                    f'<strong class="fn-backlink fn-unlinked">{lbl_prefix}[Unlinked note, p. {fol_esc}]</strong>'
                )
            else:
                back_html = f'<strong class="fn-backlink">{lbl_disp}</strong>'
            fn_lead_raw = str(fn.get("tagged_text") or "")
            fn_lead_html = (
                f' <span class="fn-body">{note_breaks_html(self.inline(fn_lead_raw))}</span>'
                if fn_lead_raw.strip()
                else ""
            )
            fn_side_html = "".join(
                f'<aside class="fn-sidenote">{self.inline(str(m.get("tagged_text") or ""))}</aside>'
                for m in fn.get("margin_notes") or []
            )
            fn_child_parts = [p for cn in (fn.get("nodes") or []) if (p := self.render_fn_child_node(cn))]
            fn_children_wrap = f'<div class="fn-children">{"".join(fn_child_parts)}</div>' if fn_child_parts else ""
            fn_items.append(
                f'<li id="{nid}" class="apparatus-item" role="doc-endnote">{fn_side_html}{back_html}{fn_lead_html}{multi_back_html}{fn_children_wrap}</li>'
            )
        return (
            '<section class="apparatus-zone" aria-label="Footnotes">'
            '<h2 class="apparatus-heading">Critical Apparatus &amp; Notes</h2>'
            f'<ol class="apparatus-list">{"".join(fn_items)}</ol></section>'
        )


def _render_section_html(
    ast_doc: dict[str, Any],
    sec: dict[str, Any],
    *,
    prev_sec: dict[str, Any] | None,
    next_sec: dict[str, Any] | None,
    proof_base_url: str,
    scans_rel_prefix: str,
    folio_targets: dict[str, tuple[str, int]] | None = None,
    toc_folio_targets: dict[str, tuple[str, int]] | None = None,
) -> str:
    meta = ast_doc["metadata"]
    ctx = _WebSectionCtx(
        book_id=str(ast_doc["book_id"]),
        book_volume=infer_book_volume(ast_doc),
        archive_id=meta.get("archive_id"),
        cur_slug=str(sec["slug"]),
        proof_base_url=proof_base_url,
        scans_rel_prefix=scans_rel_prefix,
        folio_targets=folio_targets,
        toc_folio_targets=(toc_folio_targets or folio_targets) if should_link_section_toc(sec) else None,
    )
    d_label, d_title, nav_title, is_title_leaf = _resolve_section_display(sec)
    header_title_html = ctx.inline(str(sec["title_tagged"])) if sec.get("title_tagged") else html.escape(d_title)

    body_parts: list[str] = []
    sec_nodes = [n for n in sec["nodes"] if not n.get("hoisted_to_title")]
    # When raw BookAST is passed directly without `build_reading_edition`, mark chapter opening cleanly.
    raw_kind = str(sec.get("kind") or "").strip().lower()
    raw_title = str(sec.get("title") or "").strip().lower()
    raw_mark_open = (
        "display_title" not in sec
        and not is_title_leaf
        and raw_kind not in {"glossary", "index", "contents", "frontmatter"}
        and not raw_title.startswith("glossary")
    )
    marked_first = False
    n_idx = 0
    while n_idx < len(sec_nodes):
        node = sec_nodes[n_idx]
        if raw_mark_open and not marked_first:
            if node["kind"] == "paragraph":
                node = {**node, "opening": True}
                marked_first = True
            elif node["kind"] in {"verse", "table", "figure", "list_item", "toc_entry", "index_entry"}:
                marked_first = True
        if node["kind"] == "list_item" and not node.get("glossary_entry"):
            li_html: list[str] = []
            list_margins: list[dict[str, Any]] = []
            while (
                n_idx < len(sec_nodes)
                and sec_nodes[n_idx]["kind"] == "list_item"
                and not sec_nodes[n_idx].get("glossary_entry")
            ):
                lnode = sec_nodes[n_idx]
                list_margins.extend(lnode.get("margin_notes") or [])
                li_html.append(f"<li>{ctx.inline(lnode['tagged_text'])}</li>")
                n_idx += 1
            body_parts.append(
                f'<div class="prose-unit">{ctx.sidenotes(list_margins)}<ul class="editorial-list">{"".join(li_html)}</ul></div>'
            )
            continue
        rendered_node = ctx.render_body_node(node)
        if rendered_node:
            body_parts.append(rendered_node)
        n_idx += 1

    sec_start = int(sec.get("start_page") or 0)
    if sec_start > 0 and sec_start not in ctx.seen_page_ids:
        ctx.seen_page_ids.add(sec_start)
        body_parts.insert(0, f'<span id="page-{sec_start}" class="sec-page-anchor" aria-hidden="true"></span>')

    footnotes_html = ctx.render_footnotes_zone(sec.get("footnotes") or [])

    prev_link = (
        f'<a href="{html.escape(prev_sec["slug"])}.html">← {html.escape(_resolve_section_display(prev_sec)[2])}</a>'
        if prev_sec
        else "<span></span>"
    )
    next_link = (
        f'<a href="{html.escape(next_sec["slug"])}.html">{html.escape(_resolve_section_display(next_sec)[2])} →</a>'
        if next_sec
        else "<span></span>"
    )

    start_fol = str(sec.get("printed_start_folio") or sec["start_page"])
    end_fol = str(sec.get("printed_end_folio") or sec["end_page"])
    folio_span = f"P. {start_fol}" if start_fol == end_fol else f"PP. {start_fol}–{end_fol}"
    kicker_lead = f"{d_label} · " if d_label else f"{str(sec['kind']).upper()} · "
    header_block = (
        ""
        if is_title_leaf
        else (
            f'    <header class="chapter-monument">\n'
            f'      <p class="imprint-kicker">{html.escape(kicker_lead)}{html.escape(folio_span)}</p>\n'
            f'      <h1 class="chapter-display-title">{header_title_html}</h1>\n'
            f"    </header>"
        )
    )
    stream_cls = "chapter-stream frontmatter-monument" if is_title_leaf else "chapter-stream"

    return f"""<!DOCTYPE html>
<html lang="{html.escape(meta.get("language") or "en")}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(nav_title)} — {html.escape(meta["title"])}</title>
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
{header_block}

    <div class="{stream_cls}">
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
    emitted_ref_lists: dict[str, list[str]] | None = None,
    seen_page_ids: set[int] | None = None,
) -> str:
    if table_node.get("caption_tagged"):
        cap_inner = _resolve_note_links_html(
            str(table_node["caption_tagged"]),
            scans_rel_prefix=scans_rel_prefix,
            archive_id=archive_id,
            emitted_ref_ids=emitted_ref_ids,
            emitted_ref_lists=emitted_ref_lists,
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
                    f'<th scope="col"{cs}{rs}>{_resolve_note_links_html(c["tagged_text"], scans_rel_prefix=scans_rel_prefix, archive_id=archive_id, emitted_ref_ids=emitted_ref_ids, emitted_ref_lists=emitted_ref_lists, seen_page_ids=seen_page_ids)}</th>'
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
                f"<td{al}{cs}{rs}>{_resolve_note_links_html(c['tagged_text'], scans_rel_prefix=scans_rel_prefix, archive_id=archive_id, emitted_ref_ids=emitted_ref_ids, emitted_ref_lists=emitted_ref_lists, seen_page_ids=seen_page_ids)}</td>"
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

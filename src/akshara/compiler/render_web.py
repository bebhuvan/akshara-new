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

from akshara.compiler.render_print_and_data import _md_notes, _table_to_markdown
from akshara.core.atomic import atomic_write_text
from akshara.core.tags import render_tagged_to_html

NOTE_PLACEHOLDER_HTML_RE = re.compile(r"<sup>\[\[NOTE:([^:\]]+):(?:(\d+):)?([^\]]+)\]\]</sup>")
FOLIO_PLACEHOLDER_HTML_RE = re.compile(r"\[\[FOLIO:(\d+):([^\]]+)\]\]")
FNFOLIO_PLACEHOLDER_HTML_RE = re.compile(r"\[\[FNFOLIO:(\d+):([^\]]+)\]\]")


def _scan_urls_for_page(page_number: int, *, archive_id: str | None, scans_rel_prefix: str) -> tuple[str, str]:
    local_url = f"../{scans_rel_prefix}/page_{page_number:04d}.webp"
    aid = (archive_id or "").strip()
    if aid:
        ia_url = f"https://archive.org/download/{aid}/page/n{max(0, page_number - 1)}_w1400.jpg"
        return ia_url, local_url
    return local_url, local_url


def render_web_edition(
    ast_doc: dict[str, Any],
    out_dir: str | Path,
    *,
    proof_base_url: str = "../proofing/index.html",
    scans_rel_prefix: str = "../proofing/scans",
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
            scans_rel_prefix=scans_rel_prefix,
        )
        atomic_write_text(chapters_dir / f"{sec['slug']}.html", chap_html)
        hugo_md = _render_hugo_section(ast_doc, sec, weight=idx + 1)
        atomic_write_text(hugo_dir / f"{sec['slug']}.md", hugo_md)

    index_html = _render_book_landing_html(ast_doc, proof_base_url=proof_base_url)
    atomic_write_text(out / "index.html", index_html)
    return {
        "web_index": str(out / "index.html"),
        "chapter_count": len(sections),
        "hugo_dir": str(hugo_dir),
    }


def _resolve_note_links_html(
    tagged_text: str,
    *,
    scans_rel_prefix: str = "../proofing/scans",
    archive_id: str | None = None,
) -> str:
    rendered = render_tagged_to_html(tagged_text)

    def _sub_note(m: re.Match[str]) -> str:
        nid_esc = html.escape(m.group(1))
        occ = m.group(2) or "1"
        ref_id = f"ref-{nid_esc}" if occ == "1" else f"ref-{nid_esc}-{html.escape(occ)}"
        marker_esc = html.escape(m.group(3))
        return f'<sup class="fn-ref"><a id="{ref_id}" href="#{nid_esc}" role="doc-noteref">{marker_esc}</a></sup>'

    rendered = NOTE_PLACEHOLDER_HTML_RE.sub(_sub_note, rendered)

    def _sub_folio(m: re.Match[str]) -> str:
        pnum = int(m.group(1))
        folio_txt = html.escape(html.unescape(m.group(2)))
        primary_scan, fallback_scan = _scan_urls_for_page(pnum, archive_id=archive_id, scans_rel_prefix=scans_rel_prefix)
        return (
            f'<button type="button" class="folio-trigger folio-turn" id="page-{pnum}" '
            f'data-page="{pnum}" data-scan="{html.escape(primary_scan)}" data-fallback-scan="{html.escape(fallback_scan)}" '
            f'aria-label="Open facsimile scan for page {folio_txt}">[p. {folio_txt}]</button>'
        )

    rendered = FOLIO_PLACEHOLDER_HTML_RE.sub(_sub_folio, rendered)
    rendered = FNFOLIO_PLACEHOLDER_HTML_RE.sub(
        lambda m: f'<span class="folio-turn">[p. {html.escape(html.unescape(m.group(2)))}]</span>',
        rendered,
    )
    return rendered


def _render_book_landing_html(ast_doc: dict[str, Any], *, proof_base_url: str) -> str:
    meta = ast_doc["metadata"]
    qs = ast_doc["quality_summary"]["readiness"]
    tier_badge = "Source-Certified Edition" if ast_doc["edition_tier"] == "source_certified" else "Community Edition · Open for Proofing"
    authors = ", ".join(meta.get("authors") or ["Public Domain"])
    toc_rows = []
    for sec in ast_doc["sections"]:
        toc_rows.append(
            f'<li class="toc-row">'
            f'<span class="toc-kind">{html.escape(sec["kind"])}</span>'
            f'<a class="toc-link" href="chapters/{html.escape(sec["slug"])}.html">{html.escape(sec["title"])}</a>'
            f'<span class="toc-folio">p. {html.escape(str(sec.get("printed_start_folio") or sec["start_page"]))}</span>'
            f'</li>'
        )
    tables_stat = ""
    if ast_doc.get("tables_index"):
        tables_stat = (
            f'<div class="metric"><span class="metric-val">{len(ast_doc["tables_index"])}</span>'
            f'<span class="metric-lbl">Statistical Tables (CSV Exported)</span></div>'
        )

    return f"""<!DOCTYPE html>
<html lang="{html.escape(meta.get('language') or 'en')}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(meta['title'])} — Akshara</title>
  <link rel="stylesheet" href="editorial.css">
</head>
<body class="editorial-shell">
  <header class="masthead">
    <div class="masthead-brand">AKSHARA · {html.escape(str(meta.get('collection_title') or '').upper())}</div>
    <nav class="masthead-actions">
      <span class="edition-pill">{html.escape(tier_badge)}</span>
      <a class="ghost-action" href="{html.escape(proof_base_url)}">Inspect Scans &amp; Proofread</a>
    </nav>
  </header>

  <main class="landing-grid">
    <section class="title-monument">
      <p class="imprint-kicker">{html.escape(str(meta.get('publication_year') or ''))} · {html.escape(meta.get('imprint') or 'Archival Public Domain')}</p>
      <h1 class="book-display-title">{html.escape(meta['title'])}</h1>
      <p class="book-byline">By <em>{html.escape(authors)}</em></p>
      <svg class="botanical-divider" viewBox="0 0 240 24" aria-hidden="true">
        <line x1="0" y1="12" x2="96" y2="12" stroke="currentColor" stroke-width="0.8"/>
        <circle cx="120" cy="12" r="5" fill="none" stroke="currentColor" stroke-width="1"/>
        <path d="M112 12 C117 5, 123 5, 128 12 C123 19, 117 19, 112 12 Z" fill="none" stroke="currentColor" stroke-width="0.9"/>
        <line x1="144" y1="12" x2="240" y2="12" stroke="currentColor" stroke-width="0.8"/>
      </svg>
      <div class="provenance-strip">
        <div class="metric"><span class="metric-val">{meta.get('page_count', 0)}</span><span class="metric-lbl">Source Leaves</span></div>
        <div class="metric"><span class="metric-val">{qs.get('human_verified_page_count', 0)}/{qs.get('extracted_page_count', 0)}</span><span class="metric-lbl">Human-Verified Pages</span></div>
        {tables_stat}
      </div>
    </section>

    <section class="contents-ledger" aria-labelledby="contents-heading">
      <h2 id="contents-heading" class="ledger-heading">Architectural Contents</h2>
      <ol class="toc-list">
        {"".join(toc_rows)}
      </ol>
    </section>
  </main>
</body>
</html>
"""


def _render_section_html(
    ast_doc: dict[str, Any],
    sec: dict[str, Any],
    *,
    prev_sec: dict[str, Any] | None,
    next_sec: dict[str, Any] | None,
    proof_base_url: str,
    scans_rel_prefix: str,
) -> str:
    meta = ast_doc["metadata"]
    archive_id = meta.get("archive_id")
    body_parts: list[str] = []

    for node in sec["nodes"]:
        kind = node["kind"]
        if kind == "page_anchor":
            pnum = int(node["page_number"])
            folio = html.escape(str(node["printed_folio"]))
            primary_scan, fallback_scan = _scan_urls_for_page(pnum, archive_id=archive_id, scans_rel_prefix=scans_rel_prefix)
            body_parts.append(
                f'<div class="page-rail-marker" id="page-{pnum}">'
                f'<button type="button" class="folio-trigger" data-page="{pnum}" '
                f'data-scan="{html.escape(primary_scan)}" data-fallback-scan="{html.escape(fallback_scan)}" '
                f'aria-label="Open facsimile scan for page {folio}">[p. {folio}]</button>'
                f'</div>'
            )
        elif kind == "missing_page_banner":
            pnum = node["page_number"]
            body_parts.append(
                f'<aside class="missing-page-alert" role="alert">'
                f'<strong>Archival Gap · Page {pnum}:</strong> {html.escape(node["message"])} '
                f'<a href="../{html.escape(proof_base_url)}#page-{pnum}">Transcribe from Scan →</a>'
                f'</aside>'
            )
        elif kind == "heading":
            lvl = max(1, min(3, int(node.get("level") or 2)))
            tag = f"h{lvl + 1}"
            body_parts.append(f'<{tag} class="sec-h{lvl}">{_resolve_note_links_html(node["tagged_text"], scans_rel_prefix=scans_rel_prefix, archive_id=archive_id)}</{tag}>')
        elif kind in {"paragraph", "blockquote", "imprint"}:
            m_notes = node.get("margin_notes") or []
            sidenotes_html = (
                '<div class="sidenote-stack">'
                + "".join(
                    f'<aside class="shoulder-sidenote">{_resolve_note_links_html(m["tagged_text"], scans_rel_prefix=scans_rel_prefix, archive_id=archive_id)}</aside>'
                    for m in m_notes
                )
                + "</div>"
                if m_notes
                else ""
            )
            inner = _resolve_note_links_html(node["tagged_text"], scans_rel_prefix=scans_rel_prefix, archive_id=archive_id)
            if kind == "blockquote":
                body_parts.append(f'<div class="prose-unit">{sidenotes_html}<blockquote><p>{inner}</p></blockquote></div>')
            else:
                cls = "imprint-line" if kind == "imprint" else "prose-p"
                body_parts.append(f'<div class="prose-unit">{sidenotes_html}<p class="{cls}">{inner}</p></div>')
        elif kind == "verse":
            lines_html = "<br>\n".join(
                _resolve_note_links_html(ln, scans_rel_prefix=scans_rel_prefix, archive_id=archive_id) for ln in str(node["tagged_text"]).splitlines()
            )
            body_parts.append(f'<div class="verse-stanza">{lines_html}</div>')
        elif kind == "toc_entry":
            body_parts.append(f'<p class="printed-toc-line">{_resolve_note_links_html(node["tagged_text"], scans_rel_prefix=scans_rel_prefix, archive_id=archive_id)}</p>')
        elif kind == "figure":
            placeholder_txt = node.get("placeholder_label") or f"[Plate on p. {node['printed_folio']}: {node['alt_text']}]"
            img_html = (
                f'<img src="../{html.escape(node["image_src"])}" alt="{html.escape(node["alt_text"])}" loading="lazy">'
                if node.get("image_src")
                else f'<div class="figure-placeholder">{html.escape(str(placeholder_txt))}</div>'
            )
            cap_html = (
                f'<figcaption>{_resolve_note_links_html(node["caption_tagged"], scans_rel_prefix=scans_rel_prefix, archive_id=archive_id)}</figcaption>'
                if node.get("caption_tagged")
                else ""
            )
            body_parts.append(f'<figure class="archival-plate" id="{html.escape(node["figure_id"])}">{img_html}{cap_html}</figure>')
        elif kind == "table":
            body_parts.append(_render_html_table(node, scans_rel_prefix=scans_rel_prefix, archive_id=archive_id))

    footnotes_html = ""
    if sec.get("footnotes"):
        fn_items = []
        for fn in sec["footnotes"]:
            nid = html.escape(fn["note_id"])
            lbl = html.escape(fn["label"])
            fol_esc = html.escape(str(fn.get("printed_folio") or fn.get("page_number") or ""))
            if fn.get("linked_from_block_id"):
                back_html = f'<a class="fn-backlink" href="#ref-{nid}" aria-label="Return to text">{lbl}.</a>'
            elif fn.get("is_unlinked"):
                lbl_prefix = f"{lbl} · " if fn["label"] not in {"Unmarked", "Note"} else ""
                back_html = f'<strong class="fn-backlink fn-unlinked">{lbl_prefix}[Unlinked note, p. {fol_esc}]</strong>'
            else:
                back_html = f'<strong class="fn-backlink">{lbl}.</strong>'
            fn_items.append(
                f'<li id="{nid}" class="apparatus-item" role="doc-endnote">'
                f'{back_html} '
                f'<span class="fn-body">{_resolve_note_links_html(fn["tagged_text"], scans_rel_prefix=scans_rel_prefix, archive_id=archive_id)}</span>'
                f'</li>'
            )
        footnotes_html = (
            f'<section class="apparatus-zone" aria-label="Footnotes">'
            f'<h2 class="apparatus-heading">Critical Apparatus &amp; Notes</h2>'
            f'<ol class="apparatus-list">{"".join(fn_items)}</ol>'
            f'</section>'
        )

    prev_link = f'<a href="{html.escape(prev_sec["slug"])}.html">← {html.escape(prev_sec["title"])}</a>' if prev_sec else '<span></span>'
    next_link = f'<a href="{html.escape(next_sec["slug"])}.html">{html.escape(next_sec["title"])} →</a>' if next_sec else '<span></span>'

    return f"""<!DOCTYPE html>
<html lang="{html.escape(meta.get('language') or 'en')}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(sec['title'])} — {html.escape(meta['title'])}</title>
  <link rel="stylesheet" href="../editorial.css">
</head>
<body class="editorial-shell">
  <header class="masthead">
    <div class="masthead-brand"><a href="../index.html">← {html.escape(meta['title'])}</a></div>
    <nav class="masthead-actions">
      <a class="ghost-action" href="../{html.escape(proof_base_url)}#page-{sec['start_page']}">Proofread This Chapter</a>
    </nav>
  </header>

  <article class="reading-grid">
    <header class="chapter-monument">
      <p class="imprint-kicker">{html.escape(sec['kind'].upper())} · FOLIOS {sec['start_page']}–{sec['end_page']}</p>
      <h1 class="chapter-display-title">{html.escape(sec['title'])}</h1>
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
          <a id="scan-proof-link" class="ghost-action" href="../{html.escape(proof_base_url)}">Report / Edit Page</a>
          <button type="button" id="scan-drawer-close" class="ghost-action" autofocus>Close [Esc]</button>
        </div>
      </header>
      <div class="ScanDrawer-stage">
        <img id="scan-drawer-img" alt="Historical page scan">
      </div>
    </div>
  </dialog>

  <script src="../reader.js" defer></script>
</body>
</html>
"""


def _render_html_table(
    table_node: dict[str, Any],
    *,
    scans_rel_prefix: str = "../proofing/scans",
    archive_id: str | None = None,
) -> str:
    cap = (
        f'<caption>{html.escape(str(table_node["caption"]))}</caption>'
        if table_node.get("caption")
        else ""
    )
    thead_html = ""
    if table_node.get("header_rows"):
        h_rows = []
        for r in table_node["header_rows"]:
            ths = []
            for c in r["cells"]:
                cs = f' colspan="{c["colspan"]}"' if int(c.get("colspan") or 1) > 1 else ""
                rs = f' rowspan="{c["rowspan"]}"' if int(c.get("rowspan") or 1) > 1 else ""
                ths.append(f'<th scope="col"{cs}{rs}>{_resolve_note_links_html(c["tagged_text"], scans_rel_prefix=scans_rel_prefix, archive_id=archive_id)}</th>')
            h_rows.append(f'<tr>{"".join(ths)}</tr>')
        thead_html = f'<thead>{"".join(h_rows)}</thead>'

    b_rows = []
    for r in table_node["body_rows"]:
        role_cls = f' class="row-{html.escape(str(r.get("role") or "data"))}"'
        tds = []
        for c in r["cells"]:
            cs = f' colspan="{c["colspan"]}"' if int(c.get("colspan") or 1) > 1 else ""
            rs = f' rowspan="{c["rowspan"]}"' if int(c.get("rowspan") or 1) > 1 else ""
            al = ' class="num"' if c.get("align") == "right" else ""
            tds.append(f'<td{al}{cs}{rs}>{_resolve_note_links_html(c["tagged_text"], scans_rel_prefix=scans_rel_prefix, archive_id=archive_id)}</td>')
        b_rows.append(f'<tr{role_cls}>{"".join(tds)}</tr>')

    return (
        f'<div class="ledger-table-wrap" role="region" aria-label="Statistical table" tabindex="0">'
        f'<table class="ledger-table" id="{html.escape(table_node["table_id"])}">'
        f'{cap}{thead_html}<tbody>{"".join(b_rows)}</tbody></table></div>'
    )


def _render_hugo_section(ast_doc: dict[str, Any], sec: dict[str, Any], *, weight: int) -> str:
    lines = [
        "---",
        f'title: "{sec["title"].replace(chr(34), chr(39))}"',
        f"weight: {weight}",
        f'book_id: "{ast_doc["book_id"]}"',
        f'collection: "{ast_doc["collection"]}"',
        f'edition_tier: "{ast_doc["edition_tier"]}"',
        f'start_page: {sec["start_page"]}',
        f'end_page: {sec["end_page"]}',
        "---",
        "",
    ]
    for node in sec["nodes"]:
        k = node["kind"]
        if k == "heading":
            hashes = "#" * (int(node.get("level") or 2) + 1)
            lines.append(f"{hashes} {_md_notes(node['tagged_text'])}\n")
        elif k in {"paragraph", "imprint"}:
            lines.append(f"{_md_notes(node['tagged_text'])}\n")
        elif k == "blockquote":
            lines.append(f"> {_md_notes(node['tagged_text'])}\n")
        elif k == "verse":
            for vln in str(node["tagged_text"]).splitlines():
                lines.append(f"    {_md_notes(vln)}")
            lines.append("")
        elif k == "toc_entry":
            lines.append(f"- {_md_notes(node['tagged_text'])}")
        elif k == "figure":
            cap = node.get("caption_plain") or node["alt_text"]
            placeholder_txt = node.get("placeholder_label") or f"[Illustration on p. {node['printed_folio']}: {cap}]"
            if node.get("image_src"):
                lines.append(f"\n![{cap}](../{node['image_src']})\n")
            else:
                lines.append(f"\n*{placeholder_txt}*\n")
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
                lines.append(f"[^{fn['note_id']}]: {lbl_prefix}[Unlinked note, p. {fol}] {_md_notes(fn['tagged_text'])}")
            else:
                lines.append(f"[^{fn['note_id']}]: ({fn['label']}) {_md_notes(fn['tagged_text'])}")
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
.masthead-actions { display: flex; gap: 1.2rem; align-items: center; }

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
.prose-unit > blockquote { margin: 0 0 1.15rem 1.4rem; grid-column: 1; }
.sidenote-stack { grid-column: 2; display: flex; flex-direction: column; gap: 0.65rem; }
.shoulder-sidenote {
  font-size: 0.88rem;
  line-height: 1.45;
  color: var(--ink-secondary);
  border-left: 1px solid var(--accent-burgundy);
  padding-left: 0.75rem;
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
"""

READER_JS = """// Native Top-Layer <dialog> Facsimile Drawer Controller
(() => {
  const drawer = document.getElementById('scan-drawer');
  if (!drawer) return;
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
      proofLink.setAttribute('href', `${base}#page-${page}`);
    }
    drawer.showModal();
  });

  closeBtn?.addEventListener('click', () => drawer.close());
  if (!('closedBy' in HTMLDialogElement.prototype)) {
    drawer.addEventListener('click', (ev) => {
      if (ev.target !== drawer) return;
      const r = drawer.getBoundingClientRect();
      const inside = r.top <= ev.clientY && ev.clientY <= r.bottom && r.left <= ev.clientX && ev.clientX <= r.right;
      if (!inside) drawer.close();
    });
  }
})();
"""

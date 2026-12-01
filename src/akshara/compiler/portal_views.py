"""Pure HTML renderers for the Master Library Front Door and Collection Statistical Atlas."""

from __future__ import annotations

import html
import json
import unicodedata
from typing import Any

from akshara.compiler.web_helpers import (
    _render_portal_tax_chips_html,
    _tier_badge_info,
)
from akshara.core import licence

_LIGATURE_FOLD = str.maketrans(
    {
        "æ": "ae",
        "Æ": "ae",
        "œ": "oe",
        "Œ": "oe",
        "ß": "ss",
        "ſ": "s",
        "đ": "d",
        "Đ": "d",
        "ł": "l",
        "Ł": "l",
        "ø": "o",
        "Ø": "o",
    }
)


def _fold_search_text(text: str) -> str:
    folded = text.translate(_LIGATURE_FOLD).lower()
    decomposed = unicodedata.normalize("NFD", folded)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def render_master_library_html(master: dict[str, Any]) -> str:
    totals = master["totals"]
    coll_cards = []
    for c in master["collections"]:
        st = c["stats"]
        slug_esc = html.escape(c["slug"])
        atlas_link = (
            f'<a class="action-link" href="{slug_esc}/index.html#tables">Explore {st["total_tables"]} Tables →</a>'
            if int(st.get("total_tables") or 0) > 0
            else ""
        )
        cert_n = int(st.get("source_certified_count") or 0)
        aud_n = int(st.get("machine_checked_count") or 0)
        meta_tier_str = (
            f"{cert_n} SOURCE-CERTIFIED"
            if cert_n > 0 and aud_n == 0
            else (
                f"{cert_n} CERTIFIED · {aud_n} MACHINE-CHECKED"
                if cert_n > 0 and aud_n > 0
                else f"{aud_n} MACHINE-CHECKED"
            )
        )
        ver_p = int(st.get("verified_pages") or 0)
        aud_p = int(st.get("machine_checked_pages") or 0)
        page_metric = (
            f"<span><strong>{ver_p:,}</strong> human-verified pages</span>"
            if ver_p > 0
            else f"<span><strong>{aud_p:,}</strong> pages re-read</span>"
        )
        coll_cards.append(
            f"""<article class="collection-dossier">
  <div class="dossier-meta">COLLECTION · {st["book_count"]} VOLUMES · {meta_tier_str}</div>
  <h2 class="dossier-title"><a href="{slug_esc}/index.html">{html.escape(c["title"])}</a></h2>
  <p class="dossier-sub">{html.escape(c["subtitle"])}</p>
  <div class="dossier-metrics">
    <span><strong>{st["total_pages"]:,}</strong> source leaves</span>
    {page_metric}
    <span><strong>{st["total_tables"]:,}</strong> statistical tables</span>
    <span><strong>{st["total_tidy_observations"]:,}</strong> tidy observations</span>
  </div>
  <div class="dossier-actions">
    <a class="primary-action" href="{slug_esc}/index.html">Open Collection Shelf →</a>
    {atlas_link}
  </div>
</article>"""
        )

    featured_rows = []
    for b in master["featured_certified"]:
        c_slug = html.escape(b["collection_slug"])
        authors = ", ".join(b.get("authors") or ["Public Domain"])
        urls = b["urls"]
        t_cls, t_lbl = _tier_badge_info(str(b.get("edition_tier") or "community"), float(b.get("rubric_score") or 0.0))
        cover_el = (
            f'<a class="spine-thumb" href="{c_slug}/{html.escape(urls["web"])}">'
            f'<img src="{c_slug}/{html.escape(urls["cover"])}" alt="Cover of {html.escape(b["title"])}" loading="lazy"></a>'
            if urls.get("cover")
            else ""
        )
        ds_link = (
            f'<a class="action-link" href="{c_slug}/{html.escape(urls["datasets"])}">CSV · Tidy ({b["table_count"]})</a>'
            if urls.get("datasets")
            else ""
        )
        featured_rows.append(
            f"""<article class="book-row">
  {cover_el}
  <div class="book-body">
    <div class="book-kicker">
      <span>{html.escape(str(b.get("publication_year") or "Public Domain"))}</span>
      <span>·</span>
      <span>{html.escape(b["collection_title"])}</span>
      <span class="tier-tag {t_cls}">{html.escape(t_lbl)}</span>
    </div>
    <h3 class="book-row-title"><a href="{c_slug}/{html.escape(urls["web"])}">{html.escape(b["title"])}</a></h3>
    <p class="book-row-author">By <em>{html.escape(authors)}</em></p>
    {_render_portal_tax_chips_html(b, include_archival=False)}
    <div class="book-actions">
      <a class="primary-action" href="{c_slug}/{html.escape(urls["web"])}">Read Web Edition →</a>
      <a class="action-link" href="{c_slug}/{html.escape(urls["epub"])}">EPUB 3</a>
      <a class="action-link" href="{c_slug}/{html.escape(urls["pdf"])}">{"Archival PDF" if urls.get("has_binary_pdf") else "Print Sheet"}</a>
      <a class="action-link" href="{c_slug}/{html.escape(urls["markdown"])}">Markdown</a>
      {ds_link}
    </div>
  </div>
</article>"""
        )

    cert_total = int(totals.get("source_certified_count") or 0)
    aud_total = int(totals.get("machine_checked_count") or 0)
    canon_metric = (
        f'<div class="metric"><span class="metric-val">{cert_total}</span><span class="metric-lbl">Source-Certified</span></div>'
        if cert_total > 0 and aud_total == 0
        else (
            f'<div class="metric"><span class="metric-val">{aud_total}</span><span class="metric-lbl">Machine-Checked</span></div>'
            if cert_total == 0
            else f'<div class="metric"><span class="metric-val">{cert_total} / {aud_total}</span><span class="metric-lbl">Certified / Machine-Checked</span></div>'
        )
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Akshara — Open Archival Editions &amp; Quantitative Commons</title>
  <link rel="stylesheet" href="portal.css">
</head>
<body class="portal-shell">
  <header class="masthead">
    <div class="masthead-brand">AKSHARA · DIGITAL ARCHIVAL COMMONS</div>
    <nav class="masthead-actions">
      <span class="edition-pill">{licence.NAME}</span>
      <a class="ghost-action" href="catalog.json">Catalog JSON</a>
    </nav>
  </header>

  <main class="portal-container">
    <section class="hero-monument">
      <p class="imprint-kicker">Standard Ebooks Craftsmanship · Scan-Anchored Scholarly Data</p>
      <h1 class="hero-title">Project Akshara</h1>
      <p class="hero-lede">
        Diplomatic public-domain editions and normalized statistical datasets of Indian economic,
        administrative, and epigraphic history—every paragraph, footnote, and ledger cell anchored to
        its printed folio and archival camera scan.
      </p>
      <svg class="botanical-divider" viewBox="0 0 240 24" aria-hidden="true">
        <line x1="0" y1="12" x2="96" y2="12" stroke="currentColor" stroke-width="0.8"/>
        <circle cx="120" cy="12" r="5" fill="none" stroke="currentColor" stroke-width="1"/>
        <path d="M112 12 C117 5, 123 5, 128 12 C123 19, 117 19, 112 12 Z" fill="none" stroke="currentColor" stroke-width="0.9"/>
        <line x1="144" y1="12" x2="240" y2="12" stroke="currentColor" stroke-width="0.8"/>
      </svg>
      <div class="metrics-bar">
        <div class="metric"><span class="metric-val">{totals["book_count"]}</span><span class="metric-lbl">Compiled Volumes</span></div>
        {canon_metric}
        <div class="metric"><span class="metric-val">{totals["total_pages"]:,}</span><span class="metric-lbl">Archival Leaves</span></div>
        <div class="metric"><span class="metric-val">{totals["total_tables"]:,}</span><span class="metric-lbl">Statistical Tables</span></div>
        <div class="metric"><span class="metric-val">{totals["total_tidy_observations"]:,}</span><span class="metric-lbl">Tidy Data Points</span></div>
      </div>
    </section>

    <section class="portal-section" aria-labelledby="collections-heading">
      <h2 id="collections-heading" class="ledger-heading">Thematic Collections &amp; Living Sub-Projects</h2>
      <div class="collections-grid">
        {"".join(coll_cards)}
      </div>
    </section>

    <section class="portal-section" aria-labelledby="certified-heading">
      <h2 id="certified-heading" class="ledger-heading">Reference Canon (Source-Certified &amp; Machine-Checked Editions)</h2>
      <div class="books-ledger">
        {"".join(featured_rows) if featured_rows else "<p class='empty-note'>No Reference Canon editions compiled yet.</p>"}
      </div>
    </section>
  </main>
</body>
</html>
"""


def render_collection_portal_html(
    catalog: dict[str, Any],
    tables_atlas: list[dict[str, Any]],
    sections_index: list[dict[str, Any]],
) -> str:
    st = catalog["stats"]
    facets = catalog["facets"]

    # Server-render static HTML cards/rows for instant zero-JS SEO & accessibility, enhanced with client-side filtering
    book_cards_html = []
    for b in catalog["books"]:
        urls = b["urls"]
        authors = ", ".join(b.get("authors") or ["Public Domain"])
        b_tier = str(b.get("edition_tier") or "community")
        tier_cls, tier_lbl = _tier_badge_info(b_tier, float(b.get("rubric_score") or 0.0))
        subj_str = "|".join(b.get("subjects") or [])
        reg_str = "|".join(b.get("regions") or [])
        tax = b.get("taxonomy") or {}
        tax_labels = " ".join(
            str(t.get("label") or "")
            for t in [*(tax.get("provenance_tags") or []), *(tax.get("diplomatic_and_script_tags") or [])]
        )
        raw_search = (
            f"{b['title']} {b.get('subtitle', '')} {authors} {b.get('publication_year', '')} "
            f"{b.get('period_covered', '')} {' '.join(b.get('subjects') or [])} "
            f"{' '.join(b.get('regions') or [])} {tax_labels}"
        ).lower()
        search_blob = f"{raw_search} {_fold_search_text(raw_search)}"

        cover_el = (
            f'<a class="spine-thumb" href="{html.escape(urls["web"])}">'
            f'<img src="{html.escape(urls["cover"])}" alt="Cover of {html.escape(b["title"])}" loading="lazy"></a>'
            if urls.get("cover")
            else ""
        )
        period_bit = f" · Scope: {html.escape(b['period_covered'])}" if b.get("period_covered") else ""
        tags_html = _render_portal_tax_chips_html(b, include_archival=True)
        ds_link = (
            f'<a class="action-link" href="{html.escape(urls["datasets"])}">CSV · Tidy ({b["table_count"]} tables)</a>'
            if urls.get("datasets")
            else ""
        )
        ver_cnt = int(b.get("verified_pages") or 0)
        aud_cnt = int(b.get("machine_checked_pages") or 0)
        leaf_status_str = (
            f"{ver_cnt}/{b['extracted_pages']} human-verified"
            if ver_cnt > 0
            else (
                f"{aud_cnt}/{b['extracted_pages']} pages re-read (machine)"
                if aud_cnt > 0
                else f"0/{b['extracted_pages']} verified"
            )
        )
        proof_lbl = (
            "Inspect Scans"
            if b_tier == "source_certified"
            else (
                "Human Sign-Off"
                if b_tier == "machine_checked" and int(b.get("open_hotspots") or 0) == 0
                else f"Help Proofread ({b['open_hotspots']} hotspots)"
            )
        )
        proof_link = (
            f'<a class="action-link" href="{html.escape(urls["proofing"])}">{html.escape(proof_lbl)}</a>'
            if urls.get("proofing")
            else ""
        )

        book_cards_html.append(
            f"""<article class="book-row" data-tier="{html.escape(b_tier)}" data-subjects="{html.escape(subj_str)}" data-regions="{html.escape(reg_str)}" data-search="{html.escape(search_blob)}">
  {cover_el}
  <div class="book-body">
    <div class="book-kicker">
      <span>{html.escape(str(b.get("publication_year") or "Public Domain"))}{period_bit}</span>
      <span class="tier-tag {tier_cls}">{html.escape(tier_lbl)}</span>
    </div>
    <h3 class="book-row-title"><a href="{html.escape(urls["web"])}">{html.escape(b["title"])}</a></h3>
    <p class="book-row-author">By <em>{html.escape(authors)}</em> · {b["page_count"]} leaves ({leaf_status_str})</p>
    {tags_html}
    <div class="book-actions">
      <a class="primary-action" href="{html.escape(urls["web"])}">Read Web Edition →</a>
      <a class="action-link" href="{html.escape(urls["epub"])}">EPUB 3</a>
      <a class="action-link" href="{html.escape(urls["pdf"])}">{"Archival PDF" if urls.get("has_binary_pdf") else "Print Sheet"}</a>
      <a class="action-link" href="{html.escape(urls["markdown"])}">Markdown</a>
      {ds_link}
      {proof_link}
    </div>
  </div>
</article>"""
        )

    subj_opts = "".join(f'<option value="{html.escape(s)}">{html.escape(s)}</option>' for s in facets["subjects"])
    reg_opts = "".join(f'<option value="{html.escape(r)}">{html.escape(r)}</option>' for r in facets["regions"])
    unit_opts = "".join(f'<option value="{html.escape(u)}">{html.escape(u)}</option>' for u in facets["units"])

    commons_strip = ""
    if catalog.get("has_collection_datasets"):
        ver_obs_link = (
            f'<a class="primary-action" href="datasets/verified_observations.tidy.csv">Verified Tidy CSV ({st["verified_tidy_observations"]:,} rows)</a>'
            if int(st.get("verified_tidy_observations") or 0) > int(st.get("certified_tidy_observations") or 0)
            else f'<a class="primary-action" href="datasets/certified_observations.tidy.csv">Certified Tidy CSV ({st["certified_tidy_observations"]:,} rows)</a>'
        )
        commons_strip = f"""<div class="commons-download-bar">
  <div class="commons-copy">
    <strong>Unified Quantitative Commons ({licence.NAME})</strong>
    <span>Cross-book Tidy economic time series &amp; diplomatic matrices compiled across all volumes in <em>{html.escape(catalog["title"])}</em>.</span>
  </div>
  <div class="commons-links">
    {ver_obs_link}
    <a class="action-link" href="datasets/all_observations.tidy.csv">All Editions Tidy CSV ({st["total_tidy_observations"]:,} rows)</a>
    <a class="action-link" href="tables_atlas.json">Tables Atlas JSON ({st["total_tables"]})</a>
    <a class="action-link" href="datasets/datapackage.json">DataPackage</a>
  </div>
</div>"""

    # Embed compact JSON payloads for instant client-side table & section search without fetch() CORS issues on file://!
    embedded_tables_json = json.dumps(tables_atlas, ensure_ascii=False).replace("</", "<\\/")
    embedded_sections_json = json.dumps(sections_index, ensure_ascii=False).replace("</", "<\\/")

    cert_coll = int(st.get("source_certified_count") or 0)
    aud_coll = int(st.get("machine_checked_count") or 0)
    coll_tier_metric = (
        f'<div class="metric"><span class="metric-val">{cert_coll}</span><span class="metric-lbl">Source-Certified</span></div>'
        if cert_coll > 0 and aud_coll == 0
        else (
            f'<div class="metric"><span class="metric-val">{aud_coll}</span><span class="metric-lbl">Machine-Checked</span></div>'
            if cert_coll == 0
            else f'<div class="metric"><span class="metric-val">{cert_coll} / {aud_coll}</span><span class="metric-lbl">Certified / Machine-Checked</span></div>'
        )
    )
    ver_p_coll = int(st.get("verified_pages") or 0)
    aud_p_coll = int(st.get("machine_checked_pages") or 0)
    pages_metric_coll = (
        f'<div class="metric"><span class="metric-val">{ver_p_coll:,}/{st["total_pages"]:,}</span><span class="metric-lbl">Human-Verified Pages</span></div>'
        if ver_p_coll > 0
        else f'<div class="metric"><span class="metric-val">{aud_p_coll:,}/{st["total_pages"]:,}</span><span class="metric-lbl">Pages Re-read</span></div>'
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(catalog["title"])} — Akshara Collection &amp; Statistical Atlas</title>
  <link rel="stylesheet" href="portal.css">
</head>
<body class="portal-shell">
  <header class="masthead">
    <div class="masthead-brand">
      <a href="../index.html">← AKSHARA LIBRARY</a> · <span>{html.escape(catalog["title"].upper())}</span>
    </div>
    <nav class="masthead-actions">
      <span class="edition-pill">{licence.NAME}</span>
      <a class="ghost-action" href="collection_catalog.json">Collection JSON</a>
    </nav>
  </header>

  <main class="portal-container">
    <section class="hero-monument">
      <p class="imprint-kicker">Akshara Thematic Collection &amp; Living Sub-Project</p>
      <h1 class="hero-title">{html.escape(catalog["title"])}</h1>
      <p class="hero-lede">{html.escape(catalog["subtitle"])}</p>
      <div class="metrics-bar">
        <div class="metric"><span class="metric-val">{st["book_count"]}</span><span class="metric-lbl">Editions</span></div>
        {coll_tier_metric}
        {pages_metric_coll}
        <div class="metric"><span class="metric-val">{st["total_tables"]:,}</span><span class="metric-lbl">Statistical Tables</span></div>
        <div class="metric"><span class="metric-val">{st["total_tidy_observations"]:,}</span><span class="metric-lbl">Tidy Observations</span></div>
      </div>
      {commons_strip}
    </section>

    <nav class="view-tabs" role="tablist" aria-label="Collection Views">
      <button type="button" class="view-tab is-active" role="tab" aria-selected="true" data-tab="editions">
        Editions Shelf ({st["book_count"]})
      </button>
      <button type="button" class="view-tab" role="tab" aria-selected="false" data-tab="tables">
        Statistical Tables Atlas ({st["total_tables"]})
      </button>
      <button type="button" class="view-tab" role="tab" aria-selected="false" data-tab="chapters">
        Chapters &amp; Citations ({st["section_count"]})
      </button>
    </nav>

    <!-- TAB 1: EDITIONS SHELF -->
    <section id="panel-editions" class="tab-panel is-active" role="tabpanel">
      <div class="filter-bar">
        <input type="search" id="book-search" class="filter-input" placeholder="Search title, author, subject, or region…">
        <select id="book-tier" class="filter-select" aria-label="Filter by Edition Tier">
          <option value="">All Tiers ({st["book_count"]})</option>
          <option value="source_certified">Source-Certified ({st["source_certified_count"]})</option>
          <option value="machine_checked">Machine-Checked ({st["machine_checked_count"]})</option>
          <option value="community">Community · Needs Proofing ({st["community_count"]})</option>
        </select>
        <select id="book-subject" class="filter-select" aria-label="Filter by Subject">
          <option value="">All Subjects</option>
          {subj_opts}
        </select>
        <select id="book-region" class="filter-select" aria-label="Filter by Region">
          <option value="">All Regions</option>
          {reg_opts}
        </select>
      </div>
      <p id="book-count-status" class="results-status"></p>
      <div id="books-list" class="books-ledger">
        {"".join(book_cards_html)}
      </div>
    </section>

    <!-- TAB 2: STATISTICAL TABLES ATLAS -->
    <section id="panel-tables" class="tab-panel" role="tabpanel" hidden>
      <div class="filter-bar">
        <input type="search" id="table-search" class="filter-input" placeholder="Search table captions, headers, commodities, provinces, years…">
        <select id="table-tier" class="filter-select" aria-label="Filter Tables by Edition Tier">
          <option value="">All Editions ({st["total_tables"]} tables)</option>
          <option value="source_certified">Source-Certified ({st["certified_tables"]} tables)</option>
          <option value="machine_checked">Machine-Checked ({st["machine_checked_tables"]} tables)</option>
        </select>
        <select id="table-unit" class="filter-select" aria-label="Filter Tables by Unit">
          <option value="">All Units</option>
          {unit_opts}
        </select>
        <label class="filter-check">
          <input type="checkbox" id="table-verified-only">
          <span>Arithmetic Verified</span>
        </label>
      </div>
      <p id="table-count-status" class="results-status"></p>
      <div class="atlas-table-wrap">
        <table class="atlas-table">
          <thead>
            <tr>
              <th>Source &amp; Year</th>
              <th>Table Caption &amp; Columns</th>
              <th>Folio</th>
              <th>Shape</th>
              <th>Units</th>
              <th>Exports &amp; Scan</th>
            </tr>
          </thead>
          <tbody id="atlas-tbody"></tbody>
        </table>
      </div>
    </section>

    <!-- TAB 3: CHAPTERS & CITATIONS EXPLORER -->
    <section id="panel-chapters" class="tab-panel" role="tabpanel" hidden>
      <div class="filter-bar">
        <input type="search" id="chapter-search" class="filter-input" placeholder="Search chapter titles, lectures, appendices, or subheadings across all books…">
        <select id="chapter-tier" class="filter-select" aria-label="Filter Chapters by Edition Tier">
          <option value="">All Editions</option>
          <option value="source_certified">Source-Certified Only</option>
          <option value="machine_checked">Machine-Checked Only</option>
        </select>
      </div>
      <p id="chapter-count-status" class="results-status"></p>
      <div id="chapters-list" class="chapters-ledger"></div>
    </section>
  </main>

  <script id="akshara-tables-data" type="application/json">{embedded_tables_json}</script>
  <script id="akshara-sections-data" type="application/json">{embedded_sections_json}</script>
  <script src="portal.js"></script>
</body>
</html>
"""

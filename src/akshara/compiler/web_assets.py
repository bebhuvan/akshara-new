"""Static CSS, search modal HTML, and reader JS assets for the standalone Web Reader.

Split out of `render_web.py` under the DECISIONS.md D52 size ratchet.
"""

from __future__ import annotations

from akshara.compiler.house_type import FONT_STACK

_EDITORIAL_CSS_TEMPLATE = """/* Akshara High-End Editorial & Architectural Grid Stylesheet */
:root {
  --surface-paper: #F7F4EC;
  --surface-elevated: rgba(247, 244, 236, 0.84);
  --ink-primary: #171513;
  --ink-secondary: #575049;
  --ink-muted: #857C72;
  --accent-burgundy: #6E242B;
  --rule-hairline: rgba(23, 21, 19, 0.14);
  --font-serif: __FONT_STACK__;
  --font-sans: "IBM Plex Sans", system-ui, -apple-system, sans-serif;
  color-scheme: light dark;
}

@media (prefers-color-scheme: dark) {
  :root {
    --surface-paper: #161513;
    --surface-elevated: rgba(22, 21, 19, 0.88);
    --ink-primary: #EAE4D9;
    --ink-secondary: #B5ADA0;
    --ink-muted: #8B8276;
    --accent-burgundy: #DC9E9E;
    --rule-hairline: rgba(234, 228, 217, 0.14);
  }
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
@media (prefers-color-scheme: dark) {
  .tax-pill { background: rgba(234, 228, 217, 0.04); }
  .tax-provenance { color: #9CC0E4; border-color: rgba(156, 192, 228, 0.3); background: rgba(156, 192, 228, 0.08); }
  .tax-diplomatic { border-color: rgba(220, 158, 158, 0.3); background: rgba(220, 158, 158, 0.07); }
}

.edition-colophon {
  margin-top: 2rem;
  padding-top: 1.25rem;
  border-top: 1px solid var(--rule-hairline);
  font-size: 0.96rem;
  line-height: 1.58;
  color: var(--ink-secondary);
}
.edition-colophon p { margin: 0 0 0.7rem; overflow-wrap: anywhere; }
.edition-colophon a { color: var(--ink-primary); text-decoration-color: var(--rule-hairline); text-underline-offset: 0.18em; }
.edition-colophon a:hover { color: var(--accent-burgundy); text-decoration-color: var(--accent-burgundy); }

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
.prose-p.prose-opening { text-indent: 0; }
.imprint-line { text-align: center; hyphens: none; }
.frontmatter-monument { max-width: 65ch; padding-top: 1.5rem; text-align: center; }
.frontmatter-monument .prose-unit { grid-template-columns: 1fr; }
.frontmatter-monument .prose-p, .frontmatter-monument .imprint-line, .frontmatter-monument h2, .frontmatter-monument h3, .frontmatter-monument h4 {
  text-align: center;
  hyphens: none;
}
.glossary-entry {
  margin: 0 0 0.42rem;
  padding-left: 1.4em;
  text-indent: -1.4em;
  grid-column: 1;
  text-align: justify;
  hyphens: auto;
  break-inside: avoid;
}
.printed-toc-line { max-width: 65ch; margin: 0.22rem 0; padding-left: 1.5em; text-indent: -1.5em; font-size: 1.04rem; line-height: 1.5; }
.printed-toc-linked { display: flex; align-items: baseline; gap: 0.45em; padding-left: 0; text-indent: 0; }
.printed-toc-linked .toc-leader { flex: 1 1 1.5em; border-bottom: 1px dotted var(--rule-hairline); margin: 0 0.2em; transform: translateY(-0.22em); }
.printed-toc-linked .toc-pg { flex: none; color: var(--accent-burgundy); font-variant-numeric: lining-nums tabular-nums; text-decoration: none; }
.printed-toc-linked .toc-pg:hover { text-decoration: underline; }
.toc-col-head { text-align: right; font-family: var(--font-sans); font-size: 0.72rem; letter-spacing: 0.14em; text-transform: uppercase; color: var(--ink-muted); padding-left: 0; text-indent: 0; }
.prose-unit > blockquote, .prose-unit > .verse-stanza { margin: 0 0 1.15rem 1.4rem; grid-column: 1; }
.verse-stanza br { display: none; }
.verse-stanza .line { display: block; padding-left: 1.5em; text-indent: -1.5em; }
.verse-stanza .stanza-no { display: block; font-size: 0.85em; letter-spacing: 0.04em; margin-bottom: 0.3em; opacity: 0.75; }
.prose-unit > .epigraph-block { margin: 0.4rem 0 1.6rem 1.8rem; grid-column: 1; font-style: italic; color: var(--ink-secondary); border-left: 1px solid var(--rule-hairline); padding-left: 1rem; }
.editorial-list { margin: 0 0 1.15rem 1.4rem; padding: 0; grid-column: 1; }
.editorial-list li { margin-bottom: 0.45rem; text-align: justify; }
.index-entry { max-width: 65ch; margin: 0 0 0.3rem; padding-left: 1.5rem; text-indent: -1.5rem; font-size: 1.02rem; line-height: 1.5; }
.index-head { margin: 0; }
.index-sub { list-style: none; margin: 0.15rem 0 0.2rem; padding: 0 0 0 1.25rem; text-indent: 0; }
.index-sub li { padding-left: 1.1rem; text-indent: -1.1rem; margin: 0.08rem 0; }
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
.sca { font-variant-caps: all-small-caps; letter-spacing: 0.03em; }
.unclear { border-bottom: 1px dashed var(--accent-burgundy); background: rgba(110, 36, 43, 0.06); }
@media (prefers-color-scheme: dark) {
  .unclear { background: rgba(220, 158, 158, 0.1); }
}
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
@media (prefers-color-scheme: dark) {
  .archival-plate img { background: #EBE6DC; padding: 0.35rem; border-radius: 2px; filter: brightness(0.92); }
}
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
.fn-ref a { color: var(--accent-burgundy); text-decoration: none; padding: 0 0.12em; }  .fn-body br.fn-para { display: block; content: ""; margin-top: 0.45em; }
.fn-multiback { margin-left: 0.35em; font-family: var(--font-sans); font-size: 0.78rem; white-space: nowrap; }
.fn-multiback a { color: var(--ink-muted); text-decoration: none; margin-right: 0.25em; }
.fn-multiback a:hover { color: var(--accent-burgundy); text-decoration: underline; }
.fn-sidenote { font-size: 0.86rem; font-style: italic; color: var(--ink-secondary); margin: 0.3rem 0 0.2rem; }
.fn-children { margin: 0.45rem 0 0.25rem; }
.fn-children .ledger-table-wrap { margin: 0.75rem 0; }
.fn-children .fn-plate { margin: 0.75rem 0; }
.fn-subhead { font-style: italic; font-weight: 600; margin: 0.55rem 0 0.2rem; }
.fn-para { margin: 0.35rem 0; }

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
  background: var(--surface-elevated);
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
EDITORIAL_CSS = _EDITORIAL_CSS_TEMPLATE.replace("__FONT_STACK__", FONT_STACK)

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

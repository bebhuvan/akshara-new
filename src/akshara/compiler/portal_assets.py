"""Static CSS and progressive-enhancement JS assets for the Collection Shelf and Statistical Atlas."""

from __future__ import annotations

PORTAL_CSS = """/* Akshara Digital Library & Collection Statistical Atlas Stylesheet */
:root {
  --surface-paper: #F7F4EC;
  --surface-elevated: rgba(247, 244, 236, 0.90);
  --surface-tint: rgba(23, 21, 19, 0.028);
  --ink-primary: #171513;
  --ink-secondary: #575049;
  --ink-muted: #857C72;
  --accent-burgundy: #6E242B;
  --accent-certified: #1F4E3D;
  --rule-hairline: rgba(23, 21, 19, 0.15);
  --font-serif: "EB Garamond", "Source Serif 4", Georgia, serif;
  --font-sans: "IBM Plex Sans", system-ui, -apple-system, sans-serif;
}

* { box-sizing: border-box; }

body.portal-shell {
  margin: 0;
  background: var(--surface-paper);
  color: var(--ink-primary);
  font-family: var(--font-serif);
  font-size: 1.15rem;
  line-height: 1.65;
  text-rendering: optimizeLegibility;
}

.masthead {
  position: sticky;
  top: 0;
  z-index: 30;
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 0.85rem 2.5rem;
  background: var(--surface-elevated);
  backdrop-filter: blur(14px);
  border-bottom: 1px solid var(--rule-hairline);
  font-family: var(--font-sans);
  font-size: 0.78rem;
  letter-spacing: 0.12em;
}
.masthead a { color: var(--ink-primary); text-decoration: none; }
.masthead a:hover { color: var(--accent-burgundy); }
.masthead-actions { display: flex; gap: 1rem; align-items: center; }

.edition-pill {
  color: var(--accent-burgundy);
  font-weight: 600;
  text-transform: uppercase;
}

.ghost-action {
  padding: 0.32rem 0.72rem;
  border: 1px solid var(--rule-hairline);
  color: var(--ink-primary);
  font-family: var(--font-sans);
  font-size: 0.73rem;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  text-decoration: none;
}
.ghost-action:hover { border-color: var(--accent-burgundy); color: var(--accent-burgundy); }

.portal-container {
  max-width: 1180px;
  margin: 0 auto;
  padding: 3.8rem 2.5rem 6rem;
}
@media (max-width: 780px) {
  .portal-container { padding: 2.2rem 1.25rem 4rem; }
  .masthead { padding: 0.75rem 1.25rem; }
}

.imprint-kicker {
  font-family: var(--font-sans);
  font-size: 0.74rem;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  color: var(--ink-secondary);
  margin: 0 0 0.65rem;
}

.hero-title {
  font-weight: 500;
  font-size: clamp(2.3rem, 4.4vw, 3.5rem);
  line-height: 1.1;
  margin: 0 0 0.9rem;
}

.hero-lede {
  max-width: 68ch;
  font-size: 1.28rem;
  color: var(--ink-secondary);
  margin: 0 0 1.6rem;
}

.botanical-divider { width: 220px; height: 24px; color: var(--accent-burgundy); margin: 0.8rem 0 1.4rem; }

.metrics-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 2.4rem;
  padding: 1.3rem 0;
  border-top: 1px solid var(--rule-hairline);
  border-bottom: 1px solid var(--rule-hairline);
}
.metric { display: flex; flex-direction: column; }
.metric-val {
  font-family: var(--font-sans);
  font-size: 1.4rem;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.metric-lbl {
  font-family: var(--font-sans);
  font-size: 0.71rem;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--ink-muted);
}

.commons-download-bar {
  margin-top: 1.5rem;
  padding: 1rem 1.25rem;
  border: 1px solid var(--rule-hairline);
  background: var(--surface-tint);
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 1rem;
}
.commons-copy { display: flex; flex-direction: column; gap: 0.15rem; font-size: 0.98rem; }
.commons-copy strong {
  font-family: var(--font-sans);
  font-size: 0.76rem;
  letter-spacing: 0.09em;
  text-transform: uppercase;
  color: var(--accent-burgundy);
}
.commons-links { display: flex; flex-wrap: wrap; gap: 0.8rem; align-items: center; }

.portal-section { margin-top: 3.4rem; }
.ledger-heading {
  font-family: var(--font-sans);
  font-size: 0.78rem;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  color: var(--ink-muted);
  border-bottom: 1.5px solid var(--ink-primary);
  padding-bottom: 0.6rem;
  margin: 0 0 1.4rem;
}

/* Collections Grid on Master Page */
.collections-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
  gap: 2rem;
}
.collection-dossier {
  padding: 1.6rem 1.8rem;
  border: 1px solid var(--rule-hairline);
  background: var(--surface-tint);
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}
.dossier-meta {
  font-family: var(--font-sans);
  font-size: 0.72rem;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--accent-burgundy);
  font-weight: 600;
}
.dossier-title { margin: 0; font-size: 1.75rem; font-weight: 500; line-height: 1.2; }
.dossier-title a { color: var(--ink-primary); text-decoration: none; }
.dossier-title a:hover { color: var(--accent-burgundy); }
.dossier-sub { margin: 0; color: var(--ink-secondary); font-size: 1.05rem; }
.dossier-metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 0.6rem 1.4rem;
  font-family: var(--font-sans);
  font-size: 0.78rem;
  color: var(--ink-secondary);
  font-variant-numeric: tabular-nums;
  padding-top: 0.5rem;
  border-top: 1px solid var(--rule-hairline);
}
.dossier-actions { display: flex; gap: 1rem; align-items: center; margin-top: auto; padding-top: 0.5rem; }

/* View Tabs */
.view-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 0;
  margin-top: 2.6rem;
  border-bottom: 1.5px solid var(--ink-primary);
}
.view-tab {
  background: transparent;
  border: 1px solid transparent;
  border-bottom: none;
  padding: 0.72rem 1.35rem;
  font-family: var(--font-sans);
  font-size: 0.8rem;
  font-weight: 600;
  letter-spacing: 0.09em;
  text-transform: uppercase;
  color: var(--ink-secondary);
  cursor: pointer;
}
.view-tab:hover { color: var(--accent-burgundy); }
.view-tab.is-active {
  color: var(--ink-primary);
  background: var(--surface-tint);
  border-color: var(--rule-hairline);
  border-top: 2px solid var(--accent-burgundy);
}

/* Filter Bar */
.filter-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
  padding: 1.25rem 0 0.6rem;
  align-items: center;
}
.filter-input {
  flex: 1 1 260px;
  padding: 0.55rem 0.8rem;
  border: 1px solid var(--rule-hairline);
  background: #FCFBF7;
  color: var(--ink-primary);
  font-family: var(--font-sans);
  font-size: 0.86rem;
}
.filter-select {
  padding: 0.55rem 0.75rem;
  border: 1px solid var(--rule-hairline);
  background: #FCFBF7;
  color: var(--ink-primary);
  font-family: var(--font-sans);
  font-size: 0.82rem;
}
.filter-check {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  font-family: var(--font-sans);
  font-size: 0.8rem;
  color: var(--ink-secondary);
  cursor: pointer;
}
.results-status {
  font-family: var(--font-sans);
  font-size: 0.78rem;
  color: var(--ink-muted);
  margin: 0.2rem 0 0.8rem;
  font-variant-numeric: tabular-nums;
}

/* Editions Ledger */
.books-ledger { display: flex; flex-direction: column; }
.book-row {
  display: grid;
  grid-template-columns: 92px 1fr;
  gap: 1.6rem;
  padding: 1.5rem 0;
  border-bottom: 1px solid var(--rule-hairline);
  align-items: start;
}
@media (max-width: 640px) {
  .book-row { grid-template-columns: 1fr; gap: 0.9rem; }
  .spine-thumb { width: 84px; }
}
.spine-thumb img {
  width: 92px;
  height: auto;
  display: block;
  border: 1px solid var(--rule-hairline);
}
.book-kicker {
  display: flex;
  flex-wrap: wrap;
  gap: 0.65rem;
  align-items: center;
  font-family: var(--font-sans);
  font-size: 0.74rem;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--ink-muted);
  margin-bottom: 0.25rem;
}
.tier-tag {
  padding: 0.12rem 0.5rem;
  font-weight: 600;
  letter-spacing: 0.06em;
  border: 1px solid var(--rule-hairline);
}
.tier-certified {
  color: var(--accent-certified);
  border-color: rgba(31, 78, 61, 0.35);
  background: rgba(31, 78, 61, 0.06);
}
.tier-audited {
  color: #26486B;
  border-color: rgba(38, 72, 107, 0.35);
  background: rgba(38, 72, 107, 0.06);
}
.tier-community {
  color: var(--accent-burgundy);
  border-color: rgba(110, 36, 43, 0.3);
  background: rgba(110, 36, 43, 0.045);
}
.tier-blocked {
  color: #8B1E1E;
  border-color: rgba(139, 30, 30, 0.45);
  background: rgba(139, 30, 30, 0.08);
}
.book-row-title {
  margin: 0 0 0.25rem;
  font-size: 1.48rem;
  font-weight: 500;
  line-height: 1.24;
}
.book-row-title a { color: var(--ink-primary); text-decoration: none; }
.book-row-title a:hover { color: var(--accent-burgundy); }
.book-row-author { margin: 0 0 0.55rem; color: var(--ink-secondary); font-size: 1.02rem; }

.facet-chips { display: flex; flex-wrap: wrap; gap: 0.4rem; margin-bottom: 0.75rem; }
.facet-chip {
  font-family: var(--font-sans);
  font-size: 0.7rem;
  color: var(--ink-secondary);
  border: 1px solid var(--rule-hairline);
  padding: 0.1rem 0.45rem;
}
.chip-provenance {
  color: #26486B;
  border-color: rgba(38, 72, 107, 0.32);
  background: rgba(38, 72, 107, 0.05);
}
.chip-diplomatic {
  color: var(--accent-burgundy);
  border-color: rgba(110, 36, 43, 0.28);
  background: rgba(110, 36, 43, 0.04);
}

.book-actions { display: flex; flex-wrap: wrap; gap: 0.85rem; align-items: center; }
.primary-action {
  font-family: var(--font-sans);
  font-size: 0.76rem;
  font-weight: 600;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #FCFBF7;
  background: var(--accent-burgundy);
  padding: 0.42rem 0.85rem;
  text-decoration: none;
}
.primary-action:hover { opacity: 0.9; }
.action-link {
  font-family: var(--font-sans);
  font-size: 0.76rem;
  font-weight: 500;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--ink-primary);
  text-decoration: none;
  border-bottom: 1px solid var(--rule-hairline);
  padding-bottom: 0.08rem;
}
.action-link:hover { color: var(--accent-burgundy); border-color: var(--accent-burgundy); }

/* Statistical Tables Atlas */
.atlas-table-wrap {
  overflow-x: auto;
  border-top: 1.5px solid var(--ink-primary);
  border-bottom: 1.5px solid var(--ink-primary);
}
.atlas-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.96rem;
  font-variant-numeric: tabular-nums;
}
.atlas-table th {
  font-family: var(--font-sans);
  font-size: 0.73rem;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  text-align: left;
  padding: 0.6rem 0.65rem;
  border-bottom: 1px solid var(--ink-primary);
  color: var(--ink-secondary);
}
.atlas-table td {
  padding: 0.65rem;
  border-bottom: 1px solid var(--rule-hairline);
  vertical-align: top;
}
.atlas-book { font-weight: 600; font-size: 0.94rem; }
.atlas-sub { font-family: var(--font-sans); font-size: 0.73rem; color: var(--ink-muted); }
.atlas-caption { font-weight: 500; color: var(--ink-primary); text-decoration: none; }
.atlas-caption:hover { color: var(--accent-burgundy); text-decoration: underline; }
.atlas-cols { font-family: var(--font-sans); font-size: 0.73rem; color: var(--ink-secondary); margin-top: 0.2rem; }
.atlas-links { display: flex; flex-wrap: wrap; gap: 0.55rem; font-family: var(--font-sans); font-size: 0.72rem; }
.atlas-links a { color: var(--accent-burgundy); text-decoration: none; font-weight: 600; text-transform: uppercase; }
.atlas-links a:hover { text-decoration: underline; }

/* Chapters Explorer */
.chapters-ledger { display: flex; flex-direction: column; }
.chapter-row {
  display: grid;
  grid-template-columns: 220px 1fr auto;
  gap: 1.2rem;
  padding: 0.75rem 0;
  border-bottom: 1px solid var(--rule-hairline);
  align-items: baseline;
}
@media (max-width: 720px) {
  .chapter-row { grid-template-columns: 1fr; gap: 0.25rem; }
}
.chap-book { font-family: var(--font-sans); font-size: 0.76rem; color: var(--ink-secondary); }
.chap-title { color: var(--ink-primary); text-decoration: none; font-size: 1.12rem; font-weight: 500; }
.chap-title:hover { color: var(--accent-burgundy); }
.chap-subs { font-family: var(--font-sans); font-size: 0.74rem; color: var(--ink-muted); margin-top: 0.15rem; }
.chap-folio { font-family: var(--font-sans); font-size: 0.78rem; color: var(--ink-secondary); font-variant-numeric: tabular-nums; white-space: nowrap; }
"""


PORTAL_JS = """(() => {
  function foldSearch(s) {
    return String(s ?? '')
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
  }

  const tabs = Array.from(document.querySelectorAll('.view-tab'));
  const panels = {
    editions: document.getElementById('panel-editions'),
    tables: document.getElementById('panel-tables'),
    chapters: document.getElementById('panel-chapters'),
  };

  function activateTab(name) {
    if (!panels[name]) name = 'editions';
    tabs.forEach((btn) => {
      const active = btn.dataset.tab === name;
      btn.classList.toggle('is-active', active);
      btn.setAttribute('aria-selected', active ? 'true' : 'false');
    });
    Object.entries(panels).forEach(([k, el]) => {
      if (!el) return;
      const active = k === name;
      el.classList.toggle('is-active', active);
      el.hidden = !active;
    });
  }

  tabs.forEach((btn) => {
    btn.addEventListener('click', () => {
      const t = btn.dataset.tab;
      history.replaceState(null, '', '#' + t);
      activateTab(t);
    });
  });

  if (location.hash) {
    const h = location.hash.slice(1);
    if (panels[h]) activateTab(h);
  }

  // 1. Editions Shelf Filtering
  const bookRows = Array.from(document.querySelectorAll('#books-list .book-row'));
  const bSearch = document.getElementById('book-search');
  const bTier = document.getElementById('book-tier');
  const bSubj = document.getElementById('book-subject');
  const bReg = document.getElementById('book-region');
  const bStatus = document.getElementById('book-count-status');

  function filterBooks() {
    const q = foldSearch((bSearch?.value || '').trim());
    const tier = bTier?.value || '';
    const subj = bSubj?.value || '';
    const reg = bReg?.value || '';
    let shown = 0;
    bookRows.forEach((row) => {
      const okTier = !tier || row.dataset.tier === tier;
      const subjs = (row.dataset.subjects || '').split('|').filter(Boolean);
      const regs = (row.dataset.regions || '').split('|').filter(Boolean);
      const okSubj = !subj || subjs.includes(subj);
      const okReg = !reg || regs.includes(reg);
      const okQ = !q || foldSearch(row.dataset.search || '').includes(q);
      const vis = okTier && okSubj && okReg && okQ;
      row.style.display = vis ? '' : 'none';
      if (vis) shown += 1;
    });
    if (bStatus) bStatus.textContent = `Showing ${shown} of ${bookRows.length} editions`;
  }
  [bSearch, bTier, bSubj, bReg].forEach((el) => el?.addEventListener('input', filterBooks));
  filterBooks();

  // 2. Statistical Tables Atlas Rendering & Filtering
  const tablesDataEl = document.getElementById('akshara-tables-data');
  const allTables = tablesDataEl ? JSON.parse(tablesDataEl.textContent || '[]') : [];
  const tSearch = document.getElementById('table-search');
  const tTier = document.getElementById('table-tier');
  const tUnit = document.getElementById('table-unit');
  const tVer = document.getElementById('table-verified-only');
  const tBody = document.getElementById('atlas-tbody');
  const tStatus = document.getElementById('table-count-status');

  function esc(s) {
    return String(s ?? '').replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  }

  function renderTables() {
    if (!tBody) return;
    const q = foldSearch((tSearch?.value || '').trim());
    const tier = tTier?.value || '';
    const unit = tUnit?.value || '';
    const verOnly = Boolean(tVer?.checked);

    const filtered = allTables.filter((t) => {
      if (tier && t.edition_tier !== tier) return false;
      if (unit && !(t.units || []).includes(unit)) return false;
      if (verOnly && !t.arithmetic_verified) return false;
      if (q) {
        const hay = foldSearch(`${t.book_title} ${t.publication_year || ''} ${t.table_id} ${t.caption} ${t.section_title || ''} ${(t.column_headers_preview || []).join(' ')} ${(t.units || []).join(' ')}`);
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const totalObs = filtered.reduce((acc, t) => acc + (t.tidy_observation_count || 0), 0);
    if (tStatus) {
      tStatus.textContent = `Showing ${filtered.length} of ${allTables.length} statistical tables (${totalObs.toLocaleString()} tidy observations)`;
    }

    tBody.innerHTML = filtered.slice(0, 350).map((t) => {
      const badge = t.edition_tier === 'source_certified'
        ? '<span class="tier-tag tier-certified">Certified</span>'
        : (t.edition_tier === 'machine_checked'
          ? '<span class="tier-tag tier-audited">Machine-Checked</span>'
          : (t.edition_tier === 'blocked'
            ? '<span class="tier-tag tier-blocked">Blocked</span>'
            : '<span class="tier-tag tier-community">Community</span>'));
      const cols = (t.column_headers_preview || []).slice(0, 5).map(esc).join(' · ');
      const units = (t.units || []).length ? esc(t.units.join(', ')) : '—';
      const scanLink = t.ia_scan_url ? `<a href="${esc(t.ia_scan_url)}" target="_blank" rel="noopener">IA Scan</a>` : '';
      return `<tr>
        <td>
          <div class="atlas-book">${esc(t.book_title)}</div>
          <div class="atlas-sub">${esc(t.publication_year || '')} · ${esc(t.table_id)} ${badge}</div>
        </td>
        <td>
          <a class="atlas-caption" href="${esc(t.reader_url)}">${esc(t.caption)}</a>
          ${cols ? `<div class="atlas-cols">Columns: ${cols}</div>` : ''}
        </td>
        <td class="atlas-sub">p. ${esc(t.printed_folio)}</td>
        <td class="atlas-sub">${t.row_count}×${t.column_count}<br>${(t.tidy_observation_count || 0).toLocaleString()} obs.</td>
        <td class="atlas-sub">${units}</td>
        <td>
          <div class="atlas-links">
            <a href="${esc(t.reader_url)}">Read</a>
            ${t.diplomatic_csv_url ? `<a href="${esc(t.diplomatic_csv_url)}">CSV</a>` : ''}
            ${t.tidy_csv_url ? `<a href="${esc(t.tidy_csv_url)}">Tidy</a>` : ''}
            ${scanLink}
          </div>
        </td>
      </tr>`;
    }).join('');
  }
  [tSearch, tTier, tUnit, tVer].forEach((el) => el?.addEventListener('input', renderTables));
  tVer?.addEventListener('change', renderTables);
  renderTables();

  // 3. Chapters & Citations Explorer
  const secDataEl = document.getElementById('akshara-sections-data');
  const allSections = secDataEl ? JSON.parse(secDataEl.textContent || '[]') : [];
  const cSearch = document.getElementById('chapter-search');
  const cTier = document.getElementById('chapter-tier');
  const cList = document.getElementById('chapters-list');
  const cStatus = document.getElementById('chapter-count-status');

  function renderChapters() {
    if (!cList) return;
    const q = foldSearch((cSearch?.value || '').trim());
    const tier = cTier?.value || '';
    const filtered = allSections.filter((s) => {
      if (tier && s.edition_tier !== tier) return false;
      if (q) {
        const hay = foldSearch(`${s.book_title} ${s.publication_year || ''} ${s.title} ${(s.headings || []).join(' ')}`);
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    if (cStatus) cStatus.textContent = `Showing ${filtered.length} of ${allSections.length} sections across collection`;
    cList.innerHTML = filtered.slice(0, 400).map((s) => {
      const subs = (s.headings || []).filter((h) => h.toLowerCase() !== s.title.toLowerCase()).slice(0, 4).map(esc).join(' · ');
      return `<div class="chapter-row">
        <div class="chap-book">${esc(s.book_title)} (${esc(s.publication_year || '')})</div>
        <div>
          <a class="chap-title" href="${esc(s.reader_url)}">${esc(s.title)}</a>
          ${subs ? `<div class="chap-subs">${subs}</div>` : ''}
        </div>
        <div class="chap-folio">p. ${esc(s.printed_start_folio)} · ${s.footnote_count} notes</div>
      </div>`;
    }).join('');
  }
  [cSearch, cTier].forEach((el) => el?.addEventListener('input', renderChapters));
  renderChapters();
})();
"""

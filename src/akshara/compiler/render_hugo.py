"""Unified Hugo Editorial Content & Cover-Aware Bundle Renderer built from BookAST."""

from __future__ import annotations

import hashlib
import html
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from akshara.compiler.covers import COVER_ARCHETYPES, resolve_cover_archetype
from akshara.compiler.hugo_frontmatter import dump_hugo_frontmatter_md as dump_hugo_frontmatter_md
from akshara.compiler.index_links import (
    collect_folio_targets,
    infer_book_volume,
)
from akshara.compiler.index_links import (
    index_line_continues_locators as index_line_continues_locators,
)
from akshara.compiler.index_links import (
    linkify_index_folios_html as linkify_index_folios_html,
)
from akshara.compiler.index_tree import render_index_entry_html
from akshara.compiler.inline_markers import (
    BARE_ENDNOTE_PLACEHOLDER_RE as _BARE_ENDNOTE_PLACEHOLDER_HTML_RE,
)
from akshara.compiler.inline_markers import (
    BARE_NOTE_PLACEHOLDER_RE as _BARE_NOTE_PLACEHOLDER_HTML_RE,
)
from akshara.compiler.inline_markers import (
    ENDNOTE_PLACEHOLDER_SUP_RE as _ENDNOTE_PLACEHOLDER_HTML_RE,
)
from akshara.compiler.inline_markers import (
    FNFOLIO_PLACEHOLDER_RE as _FNFOLIO_PLACEHOLDER_HTML_RE,
)
from akshara.compiler.inline_markers import (
    FOLIO_PLACEHOLDER_RE as _FOLIO_PLACEHOLDER_HTML_RE,
)
from akshara.compiler.inline_markers import (
    NOTE_PLACEHOLDER_SUP_RE as _NOTE_PLACEHOLDER_HTML_RE,
)
from akshara.compiler.reading_edition import split_display_title, verse_inner_html, with_opening_small_caps
from akshara.compiler.toc_links import collect_toc_folio_targets, render_printed_toc_html, should_link_section_toc
from akshara.compiler.web_helpers import (
    DEFAULT_PROOFING_APP_URL as DEFAULT_PROOFING_APP_URL,
)
from akshara.compiler.web_helpers import (
    format_proofing_href as format_proofing_href,
)
from akshara.core.atomic import atomic_write_json, atomic_write_text
from akshara.core.tags import note_breaks_html, render_tagged_to_html, split_tagged_lines

_SECRET_OR_LOCAL_PATH_RE = re.compile(r"(?:AIza[0-9A-Za-z\-_]{30,}|sk-[0-9A-Za-z\-_]{20,}|/home/[A-Za-z0-9._\-]+/)")
_HONORIFIC_RE = re.compile(r"^(?:sir|dr\.?|prof\.?|rev\.?)\s+", re.IGNORECASE)

HUGO_EDITORIAL_CSS = """/* Fine-press inline & apparatus typography tokens for Hugo bundles */
.sc { font-variant-caps: small-caps; letter-spacing: 0.04em; }
.sca { font-variant-caps: all-small-caps; letter-spacing: 0.03em; }
.prose-p.prose-opening { text-indent: 0; }
.glossary-entry { padding-left: 1.4em; text-indent: -1.4em; margin: 0 0 0.4rem; break-inside: avoid; }
.printed-toc-linked { display: flex; align-items: baseline; gap: 0.45em; padding-left: 0; text-indent: 0; }
.printed-toc-linked .toc-leader { flex: 1 1 1.5em; border-bottom: 1px dotted currentColor; opacity: 0.35; margin: 0 0.2em; transform: translateY(-0.22em); }
.printed-toc-linked .toc-pg { flex: none; font-variant-numeric: lining-nums tabular-nums; text-decoration: none; }
.sec-title-note { text-align: center; margin: -0.6rem 0 1.2rem; font-size: 0.9rem; }
.fn-multiback { margin-left: 0.35em; font-size: 0.8em; white-space: nowrap; }
"""


def scrub_local_paths(text: str) -> str:
    """Redact local `/home/<user>/` paths and API token patterns from public text."""
    return _SECRET_OR_LOCAL_PATH_RE.sub("[REDACTED_LOCAL]", text)


def _slugify_author(name: str) -> str:
    clean = _HONORIFIC_RE.sub("", name.strip())
    slug = re.sub(r"[^a-z0-9]+", "-", clean.lower()).strip("-")
    return slug or "unknown"


def _scan_url_for_page(archive_id: str | None, page_number: int) -> str:
    aid = (archive_id or "").strip()
    if not aid:
        return ""
    return f"https://archive.org/download/{aid}/page/n{max(0, page_number - 1)}_w1400.jpg"


def _resolve_inline_markers_html(
    tagged_text: str,
    *,
    archive_id: str | None,
    emitted_ref_ids: dict[str, str],
    emitted_ref_lists: dict[str, list[str]] | None = None,
    seen_page_ids: set[int],
    book_id: str = "",
    slug_to_file_slug: dict[str, str] | None = None,
) -> str:
    rendered = render_tagged_to_html(tagged_text)

    def _sub_note(m: re.Match[str]) -> str:
        raw_nid = html.unescape(m.group(1))
        nid_esc = html.escape(raw_nid)
        occ = m.group(2) or "1"
        raw_ref = f"ref-{raw_nid}" if occ == "1" else f"ref-{raw_nid}-{occ}"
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
        return (
            f'<sup class="fn-ref"><a id="{ref_id}" href="#{nid_esc}" '
            f'data-fn-target="{nid_esc}" role="doc-noteref">{marker_esc}</a></sup>'
        )

    rendered = _NOTE_PLACEHOLDER_HTML_RE.sub(_sub_note, rendered)
    rendered = _BARE_NOTE_PLACEHOLDER_HTML_RE.sub(_sub_note, rendered)

    def _sub_endnote(m: re.Match[str]) -> str:
        raw_slug = html.unescape(m.group(1))
        fslug = (slug_to_file_slug or {}).get(raw_slug, raw_slug)
        eid = html.escape(html.unescape(m.group(2)))
        occ = html.escape(m.group(3))
        mark = html.escape(html.unescape(m.group(4)))
        href = f"/books/{html.escape(book_id)}/chapters/{html.escape(fslug)}/#{eid}" if book_id else f"#{eid}"
        return f'<sup class="fn-ref"><a id="ref-{eid}-{occ}" href="{href}" class="endnote-ref" role="doc-noteref">{mark}</a></sup>'

    rendered = _ENDNOTE_PLACEHOLDER_HTML_RE.sub(_sub_endnote, rendered)
    rendered = _BARE_ENDNOTE_PLACEHOLDER_HTML_RE.sub(_sub_endnote, rendered)

    def _sub_folio(m: re.Match[str]) -> str:
        pnum = int(m.group(1))
        folio_txt = html.escape(html.unescape(m.group(2)))
        scan = _scan_url_for_page(archive_id, pnum)
        id_attr = ""
        if pnum not in seen_page_ids:
            seen_page_ids.add(pnum)
            id_attr = f' id="page-{pnum}"'
        if not scan:
            return f'<span class="folio-turn"{id_attr}>[p. {folio_txt}]</span>'
        return (
            f'<button type="button" class="folio-trigger folio-turn"{id_attr} '
            f'data-page="{pnum}" data-folio="{folio_txt}" data-scan="{html.escape(scan)}" '
            f'aria-label="Inspect original scan for page {folio_txt}">[p. {folio_txt}]</button>'
        )

    def _sub_fnfolio(m: re.Match[str]) -> str:
        pnum = int(m.group(1))
        folio_txt = html.escape(html.unescape(m.group(2)))
        id_attr = ""
        if pnum not in seen_page_ids:
            seen_page_ids.add(pnum)
            id_attr = f' id="page-{pnum}"'
        return f'<span class="folio-turn"{id_attr}>[p. {folio_txt}]</span>'

    rendered = _FOLIO_PLACEHOLDER_HTML_RE.sub(_sub_folio, rendered)
    rendered = _FNFOLIO_PLACEHOLDER_HTML_RE.sub(_sub_fnfolio, rendered)
    return rendered


def _section_file_slug(sec: dict[str, Any], idx: int) -> str:
    slug = str(sec["slug"])
    return slug if re.match(r"^\d{2,}-", slug) else f"{idx + 1:02d}-{slug}"


def _collect_folio_targets(sections: list[dict[str, Any]]) -> dict[str, tuple[str, int]]:
    return collect_folio_targets(sections, slug_fn=_section_file_slug)


def _format_section_badge(sec: dict[str, Any], idx: int) -> str:
    kind = str(sec.get("kind") or "chapter").lower()
    title = str(sec.get("title") or "").strip()
    fixed = {"frontmatter": "FRONTMATTER", "preface": "PREFACE", "contents": "CONTENTS", "index": "INDEX"}
    if kind in fixed:
        return fixed[kind]
    if kind == "appendix":
        m = re.search(r"appendix\s+([ivx0-9a-z]+)", title, re.I)
        return f"APP. {m.group(1).upper()}" if m else "APPENDIX"
    m = re.search(r"(?:chapter|chap\.?)\s+([ivxlcdm0-9]+)", title, re.I)
    return m.group(1).upper() if m else f"{idx + 1:02d}"


def _build_book_description(ast_doc: dict[str, Any]) -> str:
    meta = ast_doc.get("metadata") or {}
    sub = str(meta.get("subtitle") or "").strip()
    authors = ", ".join(meta.get("authors") or ["Public Domain"])
    yr = meta.get("publication_year") or ""
    imprint = str(meta.get("imprint") or "").strip()
    arch = (meta.get("taxonomy") or {}).get("archival_tags") or {}
    period = str(arch.get("period_covered") or meta.get("period_covered") or "").strip()
    regions = ", ".join(str(r) for r in (arch.get("regions") or meta.get("regions") or []) if r)
    subjects = ", ".join(
        str(s).replace("_", " ") for s in (arch.get("subjects") or meta.get("subjects") or [])[:5] if s
    )
    parts = (
        [sub.rstrip(".") + "."] if sub else [f"A primary historical edition by {authors} ({yr or 'Public Domain'})."]
    )
    details = [
        d
        for d in (
            f"spanning {period}" if period else "",
            f"covering {regions}" if regions else "",
            f"focusing on {subjects.lower()}" if subjects else "",
        )
        if d
    ]
    if details:
        parts.append("Archival scope: " + "; ".join(details) + ".")
    if imprint:
        parts.append(f"Original imprint: {imprint} ({yr})." if yr else f"Original imprint: {imprint}.")
    return " ".join(parts)


def _extract_featured_quote(ast_doc: dict[str, Any]) -> str:
    for sec in ast_doc.get("sections") or []:
        if str(sec.get("kind") or "").lower() in {"frontmatter", "contents", "index"}:
            continue
        for node in sec.get("nodes") or []:
            if node.get("kind") in {"epigraph", "blockquote", "paragraph"}:
                txt = re.sub(r"\s+", " ", str(node.get("plain_text") or "")).strip()
                txt = re.sub(r"^\[\[(?:NOTE|FOLIO|FNFOLIO):.*?\]\]\s*", "", txt)
                if 70 <= len(txt) <= 240 and not txt.lower().startswith("chapter"):
                    return txt
    return ""


@dataclass(slots=True)
class _HugoSectionCtx:
    book_id: str
    book_volume: int | None
    archive_id: Any
    cur_file_slug: str
    folio_targets: dict[str, tuple[str, int]]
    toc_folio_targets: dict[str, tuple[str, int]]
    table_csv_map: dict[str, tuple[str, str]]
    proof_base_url: str
    slug_to_file_slug: dict[str, str] | None
    emitted_ref_ids: dict[str, str] = field(default_factory=dict)
    emitted_ref_lists: dict[str, list[str]] = field(default_factory=dict)
    seen_page_ids: set[int] = field(default_factory=set)
    table_count: int = 0

    def inline(self, text: str) -> str:
        return _resolve_inline_markers_html(
            text,
            archive_id=self.archive_id,
            emitted_ref_ids=self.emitted_ref_ids,
            emitted_ref_lists=self.emitted_ref_lists,
            seen_page_ids=self.seen_page_ids,
            book_id=self.book_id,
            slug_to_file_slug=self.slug_to_file_slug,
        )

    def en_target_attrs(self, node: dict[str, Any]) -> tuple[str, str]:
        eid = str(node.get("endnote_id") or "")
        if not eid:
            return "", ""
        id_attr = f' id="{html.escape(eid)}"'
        src_slug = str(node.get("endnote_source_slug") or "")
        refs = node.get("endnote_backlinks") or []
        if src_slug and refs:
            src_fs = (self.slug_to_file_slug or {}).get(src_slug, src_slug)
            href = f"/books/{html.escape(self.book_id)}/chapters/{html.escape(src_fs)}/#{html.escape(str(refs[0]))}"
            return id_attr, f' <a class="fn-back" href="{href}" role="doc-backlink" aria-label="Back to text">↩</a>'
        return id_attr, ""

    def margins(self, m_notes: list[dict[str, Any]]) -> str:
        if not m_notes:
            return ""
        items = [
            f'<aside class="{"shoulder-sidenote is-locus" if m.get("role") == "locus" else "shoulder-sidenote"}">{self.inline(str(m.get("tagged_text") or ""))}</aside>'
            for m in m_notes
        ]
        return f'<div class="sidenote-stack">{"".join(items)}</div>'

    def render_table_block(self, tbl_node: dict[str, Any]) -> str:
        self.table_count += 1
        tid = str(tbl_node.get("table_id") or f"tbl-{self.table_count:03d}")
        if tbl_node.get("caption_tagged"):
            cap = f"<caption>{self.inline(str(tbl_node['caption_tagged']))}</caption>"
        elif tbl_node.get("caption"):
            cap = f"<caption>{html.escape(str(tbl_node['caption']))}</caption>"
        else:
            cap = ""
        thead_html = ""
        if tbl_node.get("header_rows"):
            h_rows = []
            for r in tbl_node["header_rows"]:
                ths = []
                for c in r.get("cells") or []:
                    cs = f' colspan="{c["colspan"]}"' if int(c.get("colspan") or 1) > 1 else ""
                    rs = f' rowspan="{c["rowspan"]}"' if int(c.get("rowspan") or 1) > 1 else ""
                    ths.append(f'<th scope="col"{cs}{rs}>{self.inline(str(c.get("tagged_text") or ""))}</th>')
                h_rows.append(f"<tr>{''.join(ths)}</tr>")
            thead_html = f"<thead>{''.join(h_rows)}</thead>"
        b_rows = []
        for r in tbl_node.get("body_rows") or []:
            role_cls = f' class="row-{html.escape(str(r.get("role") or "data"))}"'
            tds = []
            for c in r.get("cells") or []:
                cs = f' colspan="{c["colspan"]}"' if int(c.get("colspan") or 1) > 1 else ""
                rs = f' rowspan="{c["rowspan"]}"' if int(c.get("rowspan") or 1) > 1 else ""
                al = ' class="num"' if c.get("align") == "right" else ""
                tds.append(f"<td{al}{cs}{rs}>{self.inline(str(c.get('tagged_text') or ''))}</td>")
            b_rows.append(f"<tr{role_cls}>{''.join(tds)}</tr>")
        csv_bar = ""
        if tid in self.table_csv_map:
            dip_url, tidy_url = self.table_csv_map[tid]
            links = [f'<a href="{html.escape(dip_url)}" download>Diplomatic CSV</a>'] if dip_url else []
            if tidy_url:
                links.append(f'<a href="{html.escape(tidy_url)}" download>Tidy CSV</a>')
            if links:
                fol_str = html.escape(str(tbl_node.get("printed_folio") or tbl_node.get("start_page") or ""))
                csv_bar = (
                    f'<div class="table-toolbar">'
                    f'<span class="table-id-badge">{html.escape(tid.upper())} · FOLIO {fol_str}</span>'
                    f'<span class="table-csv-links">{" · ".join(links)}</span></div>'
                )
        spread = tbl_node.get("spread_layout") or {}
        spread_attr = (
            f' data-spread="horizontal" data-panels="{len(spread.get("panel_pages") or [])}"'
            if spread.get("kind") == "horizontal_spread"
            else ""
        )
        return (
            f'<div class="ledger-table-block" id="{html.escape(tid)}">{csv_bar}'
            f'<div class="ledger-table-wrap"{spread_attr} role="region" aria-label="Statistical table" tabindex="0">'
            f'<table class="ledger-table">{cap}{thead_html}<tbody>{"".join(b_rows)}</tbody></table></div></div>'
        )

    def render_figure_block(self, fig_node: dict[str, Any], extra_cls: str = "") -> str:
        img_rel = str(fig_node.get("image_src") or "")
        fname = Path(img_rel).name if img_rel else ""
        if fname:
            img_html = (
                f'<img src="/figures/{html.escape(self.book_id)}/{html.escape(fname)}" '
                f'alt="{html.escape(str(fig_node.get("alt_text") or ""))}" loading="lazy">'
            )
        else:
            ph = fig_node.get("placeholder_label") or f"[Plate on p. {fig_node.get('printed_folio', '')}]"
            img_html = f'<div class="figure-placeholder">{html.escape(str(ph))}</div>'
        cap_html = (
            f"<figcaption>{self.inline(str(fig_node['caption_tagged']))}</figcaption>"
            if fig_node.get("caption_tagged")
            else ""
        )
        cls_str = f"archival-plate {extra_cls}".strip()
        return f'<figure class="{cls_str}" id="{html.escape(str(fig_node.get("figure_id") or ""))}">{img_html}{cap_html}</figure>'

    def render_body_node(self, node: dict[str, Any]) -> str:
        kind = node.get("kind")
        if kind == "page_anchor":
            pnum = int(node["page_number"])
            folio = html.escape(str(node.get("printed_folio") or pnum))
            scan = _scan_url_for_page(self.archive_id, pnum)
            id_attr = ""
            if pnum not in self.seen_page_ids:
                self.seen_page_ids.add(pnum)
                id_attr = f' id="page-{pnum}"'
            marker_el = (
                f'<button type="button" class="folio-trigger" data-page="{pnum}" data-folio="{folio}" '
                f'data-scan="{html.escape(scan)}" aria-label="Inspect scan for page {folio}">[p. {folio}]</button>'
                if scan
                else f'<span class="folio-turn">[p. {folio}]</span>'
            )
            return f'<div class="page-rail-marker"{id_attr}>{marker_el}</div>'
        if kind == "missing_page_banner":
            pnum = int(node["page_number"])
            id_attr = ""
            if pnum not in self.seen_page_ids:
                self.seen_page_ids.add(pnum)
                id_attr = f' id="page-{pnum}"'
            links: list[str] = []
            if self.archive_id:
                ia_link = f"https://archive.org/details/{self.archive_id}/page/n{max(0, pnum - 1)}/mode/1up"
                links.append(
                    f'<a href="{html.escape(ia_link)}" target="_blank" rel="noopener">Inspect on Archive.org ↗</a>'
                )
            proof_link = format_proofing_href(self.proof_base_url, book_id=self.book_id, page_number=pnum)
            links.append(
                f'<a href="{html.escape(proof_link)}" target="_blank" rel="noopener">Transcribe from Scan →</a>'
            )
            return (
                f'<aside class="missing-page-alert" role="alert"{id_attr}>'
                f"<strong>Archival Gap · Leaf {pnum}:</strong> {html.escape(str(node.get('message') or 'Page unavailable'))} "
                f"{' · '.join(links)}</aside>"
            )
        if kind == "heading":
            lvl = max(1, min(3, int(node.get("level") or 2)))
            tag = f"h{lvl + 1}"
            sidenotes_html = self.margins(node.get("margin_notes") or [])
            inner = self.inline(str(node.get("tagged_text") or ""))
            en_id, en_back = self.en_target_attrs(node)
            h_el = f'<{tag}{en_id} class="sec-h{lvl}">{inner}{en_back}</{tag}>'
            return f'<div class="prose-unit">{sidenotes_html}{h_el}</div>' if sidenotes_html else h_el
        if node.get("glossary_entry"):
            sidenotes_html = self.margins(node.get("margin_notes") or [])
            inner = self.inline(str(node.get("tagged_text") or ""))
            en_id, en_back = self.en_target_attrs(node)
            return (
                f'<div class="prose-unit">{sidenotes_html}<p{en_id} class="glossary-entry">{inner}{en_back}</p></div>'
            )
        if kind in {"paragraph", "blockquote", "imprint"}:
            sidenotes_html = self.margins(node.get("margin_notes") or [])
            raw_tagged = str(node.get("tagged_text") or "")
            if node.get("opening"):
                raw_tagged = with_opening_small_caps(raw_tagged)
            inner = self.inline(raw_tagged)
            en_id, en_back = self.en_target_attrs(node)
            if kind == "blockquote":
                return f'<div class="prose-unit">{sidenotes_html}<blockquote{en_id}><p>{inner}{en_back}</p></blockquote></div>'
            cls = (
                "imprint-line" if kind == "imprint" else ("prose-p prose-opening" if node.get("opening") else "prose-p")
            )
            return f'<div class="prose-unit">{sidenotes_html}<p{en_id} class="{cls}">{inner}{en_back}</p></div>'
        if kind in {"verse", "epigraph"}:
            sidenotes_html = self.margins(node.get("margin_notes") or [])
            line_htmls = [
                self.inline(ln) for ln in split_tagged_lines(str(node.get("tagged_text") or "")) if ln.strip()
            ]
            if kind == "epigraph":
                joined_ep = "<br>\n".join(line_htmls)
                return f'<div class="prose-unit">{sidenotes_html}<blockquote class="epigraph-block"><p>{joined_ep}</p></blockquote></div>'
            v_html = verse_inner_html(line_htmls, stanza_label=node.get("stanza_label"))
            return f'<div class="prose-unit">{sidenotes_html}<div class="verse-stanza">{v_html}</div></div>'
        if kind == "toc_entry":
            return render_printed_toc_html(
                str(node.get("tagged_text") or ""),
                inline_fn=self.inline,
                folio_targets=self.toc_folio_targets,
                build_href=lambda t_slug, t_pnum: (
                    f"#page-{t_pnum}"
                    if t_slug == self.cur_file_slug
                    else f"/books/{self.book_id}/chapters/{t_slug}/#page-{t_pnum}"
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
                    f"#page-{t_pnum}"
                    if t_slug == self.cur_file_slug
                    else f"/books/{self.book_id}/chapters/{t_slug}/#page-{t_pnum}"
                ),
                book_volume=self.book_volume,
                web_block=True,
            )
        if kind == "margin_note":
            return f'<div class="prose-unit">{self.margins([node])}</div>'
        if kind == "figure":
            sidenotes_html = self.margins(node.get("margin_notes") or [])
            fig_el = self.render_figure_block(node)
            return f'<div class="prose-unit">{sidenotes_html}{fig_el}</div>' if sidenotes_html else fig_el
        if kind == "table":
            sidenotes_html = self.margins(node.get("margin_notes") or [])
            tbl_el = self.render_table_block(node)
            return f'<div class="prose-unit">{sidenotes_html}{tbl_el}</div>' if sidenotes_html else tbl_el
        return ""

    def render_fn_child_node(self, cn: dict[str, Any]) -> str:
        ck = cn.get("kind")
        if ck == "table":
            return self.render_table_block(cn)
        if ck == "figure":
            return self.render_figure_block(cn, extra_cls="fn-plate")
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
            nid = html.escape(raw_nid)
            lbl = html.escape(str(fn.get("label") or "*"))
            fol_esc = html.escape(str(fn.get("printed_folio") or fn.get("page_number") or ""))
            lbl_disp = lbl if str(fn.get("label") or "").startswith("[") else f"{lbl}."
            refs = self.emitted_ref_lists.get(raw_nid) or (
                [self.emitted_ref_ids[raw_nid]] if raw_nid in self.emitted_ref_ids else []
            )
            multi_back_html = ""
            if refs:
                target_ref = html.escape(refs[0])
                back_html = f'<a class="fn-backlink" href="#{target_ref}" aria-label="Return to text">{lbl_disp}</a>'
                if len(refs) > 1:
                    multi_links = " ".join(
                        f'<a href="#{html.escape(rid)}" role="doc-backlink" aria-label="Back to reference {b_i}">↑{b_i}</a>'
                        for b_i, rid in enumerate(refs, start=1)
                    )
                    multi_back_html = f' <span class="fn-multiback">{multi_links}</span>'
            elif fn.get("is_unlinked"):
                lbl_prefix = f"{lbl} · " if fn.get("label") not in {"Unmarked", "Note"} else ""
                back_html = (
                    f'<strong class="fn-backlink fn-unlinked">{lbl_prefix}[Unlinked note, p. {fol_esc}]</strong>'
                )
            else:
                back_html = f'<strong class="fn-backlink">{lbl_disp}</strong>'
            raw_fn_lead = str(fn.get("tagged_text") or "")
            fn_body_span = (
                f' <span class="fn-body">{note_breaks_html(self.inline(raw_fn_lead))}</span>'
                if raw_fn_lead.strip()
                else ""
            )
            fn_side_html = "".join(
                f'<aside class="fn-sidenote">{self.inline(str(m.get("tagged_text") or ""))}</aside>'
                for m in fn.get("margin_notes") or []
            )
            fn_child_parts = [p for cn in (fn.get("nodes") or []) if (p := self.render_fn_child_node(cn))]
            fn_children_wrap = f'<div class="fn-children">{"".join(fn_child_parts)}</div>' if fn_child_parts else ""
            fn_items.append(
                f'<li id="{nid}" class="apparatus-item" role="doc-endnote">{fn_side_html}{back_html}{fn_body_span}{multi_back_html}{fn_children_wrap}</li>'
            )
        return (
            '<section class="apparatus-zone" aria-label="Footnotes">'
            '<h2 class="apparatus-heading">Critical Apparatus &amp; Notes</h2>'
            f'<ol class="apparatus-list">{"".join(fn_items)}</ol></section>'
        )


def _render_hugo_section_body_html(
    ast_doc: dict[str, Any],
    sec: dict[str, Any],
    *,
    cur_file_slug: str,
    folio_targets: dict[str, tuple[str, int]],
    toc_folio_targets: dict[str, tuple[str, int]] | None = None,
    table_csv_map: dict[str, tuple[str, str]],
    proof_base_url: str,
    slug_to_file_slug: dict[str, str] | None = None,
) -> tuple[str, int, int]:
    ctx = _HugoSectionCtx(
        book_id=str(ast_doc["book_id"]),
        book_volume=infer_book_volume(ast_doc),
        archive_id=(ast_doc.get("metadata") or {}).get("archive_id"),
        cur_file_slug=cur_file_slug,
        folio_targets=folio_targets,
        toc_folio_targets=(
            (toc_folio_targets if toc_folio_targets is not None else folio_targets)
            if should_link_section_toc(sec)
            else {}
        ),
        table_csv_map=table_csv_map,
        proof_base_url=proof_base_url,
        slug_to_file_slug=slug_to_file_slug,
    )
    body_parts: list[str] = []
    if sec.get("title_note_markers"):
        body_parts.append(f'<p class="sec-title-note">{ctx.inline(str(sec["title_note_markers"]))}</p>')
    sec_nodes = [n for n in (sec.get("nodes") or []) if not n.get("hoisted_to_title")]
    n_idx = 0
    while n_idx < len(sec_nodes):
        node = sec_nodes[n_idx]
        if node.get("kind") == "list_item" and not node.get("glossary_entry"):
            li_html: list[str] = []
            list_margins: list[dict[str, Any]] = []
            while (
                n_idx < len(sec_nodes)
                and sec_nodes[n_idx].get("kind") == "list_item"
                and not sec_nodes[n_idx].get("glossary_entry")
            ):
                lnode = sec_nodes[n_idx]
                list_margins.extend(lnode.get("margin_notes") or [])
                li_html.append(f"<li>{ctx.inline(str(lnode.get('tagged_text') or ''))}</li>")
                n_idx += 1
            body_parts.append(
                f'<div class="prose-unit">{ctx.margins(list_margins)}<ul class="editorial-list">{"".join(li_html)}</ul></div>'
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

    footnotes = sec.get("footnotes") or []
    raw_out = "".join(body_parts) + ctx.render_footnotes_zone(footnotes)
    return re.sub(r"\n{2,}", "\n", raw_out), len(footnotes), ctx.table_count


def _infer_edition_date(ast_doc: dict[str, Any]) -> str:
    """Derive a deterministic ISO date from `run_id` (`YYYYMMDD...`) without wall-clock `datetime.now()`."""
    run_id = str(ast_doc.get("run_id") or "")
    m = re.match(
        r"^(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])\b|^(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])[-_T]", run_id
    )
    if m:
        y, mo, d = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(4), m.group(5), m.group(6))
        return f"{y}-{mo}-{d}"
    return "1970-01-01"


def render_hugo_edition(
    ast_doc: dict[str, Any],
    out_hugo_dir: str | Path,
    *,
    rubric_report: dict[str, Any] | None = None,
    editorial_note_md: str = "",
    tables_manifest: dict[str, Any] | None = None,
    cover_info: dict[str, str] | None = None,
    figures_dir: str | Path | None = None,
    proof_base_url: str = DEFAULT_PROOFING_APP_URL,
    release_repo: str = "bebhuvan/akshara-library",
    edition_date: str | None = None,
) -> dict[str, Any]:
    """Emit Hugo book bundle (`_index.md`, `chapters/*.md`, `hugo_manifest.json`) strictly from `BookAST`."""
    hugo_root = Path(out_hugo_dir)
    shutil.rmtree(hugo_root, ignore_errors=True)
    chap_dir = hugo_root / "chapters"
    chap_dir.mkdir(parents=True, exist_ok=True)

    book_id = str(ast_doc["book_id"])
    col = str(ast_doc.get("collection") or "indian-economic-history")
    tier = str(ast_doc.get("edition_tier") or "community")
    meta = dict(ast_doc.get("metadata") or {})
    qs = dict(ast_doc.get("quality_summary") or {})
    readiness = dict(qs.get("readiness") or {})
    tax = dict(meta.get("taxonomy") or qs.get("taxonomy") or {})
    edition_root_cand = hugo_root.parent.parent

    if tables_manifest is None and (edition_root_cand / "datasets" / "tables_manifest.json").is_file():
        tables_manifest = json.loads(
            (edition_root_cand / "datasets" / "tables_manifest.json").read_text(encoding="utf-8")
        )
    if rubric_report is None and (edition_root_cand / "rubric_score.json").is_file():
        rubric_report = json.loads((edition_root_cand / "rubric_score.json").read_text(encoding="utf-8"))
    if not editorial_note_md and (edition_root_cand / "EDITORIAL_NOTE.md").is_file():
        editorial_note_md = (edition_root_cand / "EDITORIAL_NOTE.md").read_text(encoding="utf-8", errors="replace")

    table_csv_map: dict[str, tuple[str, str]] = {}
    for te in (tables_manifest or {}).get("tables") or []:
        tid = str(te.get("table_id") or "")
        dip_rel = str(te.get("csv_file") or te.get("csv_path") or "")
        tidy_rel = str(te.get("tidy_csv_file") or te.get("tidy_csv_path") or "")
        if tid:
            table_csv_map[tid] = (
                f"/downloads/{book_id}/datasets/{dip_rel}" if dip_rel else "",
                f"/downloads/{book_id}/datasets/{tidy_rel}" if tidy_rel else "",
            )
    has_datasets = bool((tables_manifest or {}).get("tables"))

    sections = list(ast_doc.get("sections") or [])
    folio_targets = _collect_folio_targets(sections)
    toc_folio_targets = collect_toc_folio_targets(sections, slug_fn=_section_file_slug)
    atomic_write_text(hugo_root / "editorial.css", HUGO_EDITORIAL_CSS)
    file_slugs = [_section_file_slug(sec, idx) for idx, sec in enumerate(sections)]
    slug_to_file_slug = {str(sec["slug"]): fs for sec, fs in zip(sections, file_slugs, strict=False)}
    archive_id = str(meta.get("archive_id") or "")
    archive_url = f"https://archive.org/details/{archive_id}" if archive_id else ""
    proof_base = (proof_base_url or "").strip() or DEFAULT_PROOFING_APP_URL

    total_footnotes = 0
    total_words = 0
    for idx, sec in enumerate(sections):
        fslug = file_slugs[idx]
        body_html, fn_cnt, sec_tbl_cnt = _render_hugo_section_body_html(
            ast_doc,
            sec,
            cur_file_slug=fslug,
            folio_targets=folio_targets,
            toc_folio_targets=toc_folio_targets,
            table_csv_map=table_csv_map,
            proof_base_url=proof_base,
            slug_to_file_slug=slug_to_file_slug,
        )
        total_footnotes += fn_cnt
        plain_words = len(re.sub(r"<[^>]+>", " ", body_html).split())
        total_words += plain_words
        read_mins = max(1, round(plain_words / 220))
        start_p = int(sec.get("start_page") or 1)
        fm_title = str(
            sec.get("nav_title")
            or sec.get("display_title")
            or split_display_title(str(sec.get("title") or ""))[1]
            or sec.get("title")
            or f"Section {idx + 1}"
        )
        chap_fm: dict[str, Any] = {
            "title": fm_title,
            "chapter_number": _format_section_badge(sec, idx),
            "section_kind": str(sec.get("kind") or "chapter"),
            "weight": idx + 1,
            "start_page": start_p,
            "end_page": int(sec.get("end_page") or start_p),
            "printed_start_folio": str(sec.get("printed_start_folio") or start_p),
            "printed_end_folio": str(sec.get("printed_end_folio") or sec.get("end_page") or start_p),
            "reading_time": read_mins,
            "footnotes_count": fn_cnt,
            "tables_count": sec_tbl_cnt,
            "book_id": book_id,
            "archive_id": archive_id,
            "edition_tier": tier,
            "edition_generation": "v6",
            "proofing_base_url": proof_base,
            "proofing_url": format_proofing_href(proof_base, book_id=book_id, page_number=start_p),
        }
        if idx > 0:
            chap_fm["prev"] = f"/books/{book_id}/chapters/{file_slugs[idx - 1]}/"
        if idx + 1 < len(sections):
            chap_fm["next"] = f"/books/{book_id}/chapters/{file_slugs[idx + 1]}/"
        atomic_write_text(chap_dir / f"{fslug}.md", dump_hugo_frontmatter_md(chap_fm, scrub_local_paths(body_html)))

    expected_chap_files = {f"{fs}.md" for fs in file_slugs}
    for old_md in chap_dir.glob("*.md"):
        if old_md.name not in expected_chap_files:
            old_md.unlink()

    title = str(meta.get("title") or book_id)
    subtitle = str(meta.get("subtitle") or "")
    authors_list = list(meta.get("authors") or ["Public Domain"])
    primary_author = ", ".join(authors_list)
    author_slug = _slugify_author(authors_list[0])
    yr = meta.get("publication_year")
    ed_note_clean = scrub_local_paths(editorial_note_md) if editorial_note_md else ""
    rubric_score = round(float((rubric_report or {}).get("total_score") or 0.0), 1)

    pillars = [
        {
            "name": p_label,
            "score": float((((rubric_report or {}).get("pillars") or {}).get(p_key) or {}).get("score") or 0.0),
            "max": float((((rubric_report or {}).get("pillars") or {}).get(p_key) or {}).get("max") or 25.0),
            "notes": "; ".join((((rubric_report or {}).get("pillars") or {}).get(p_key) or {}).get("deductions") or [])
            or "Clean (0 deductions)",
        }
        for p_key, p_label in (
            ("structural_completeness", "Structural Completeness"),
            ("apparatus_fidelity", "Apparatus & Footnotes"),
            ("tabular_accuracy", "Tabular & Numeric Accuracy"),
            ("orthographic_fidelity", "Orthography & Diacritics"),
        )
    ]

    archetype = (cover_info or {}).get("archetype") or resolve_cover_archetype(book_id, meta)
    pal_list = COVER_ARCHETYPES[archetype]["palettes"]
    pal_seed = int(hashlib.sha256(book_id.encode("utf-8")).hexdigest()[:8], 16)
    palette = (cover_info or {}).get("palette") or str(pal_list[pal_seed % len(pal_list)]["name"])

    reader_tags = [
        t.get("label") for t in (tax.get("provenance_tags") or []) if str(t.get("id") or "").startswith("reader:")
    ]
    reader_label = str(reader_tags[0]).replace("Read: ", "") if reader_tags else "Gemini VLM"

    m_sha = re.search(r"\*\*Source SHA-256\*\*:\s*`([a-f0-9]+)`", ed_note_clean)
    source_sha = m_sha.group(1) if m_sha else ""
    figs_idx = list(ast_doc.get("figures_index") or [])
    fig_count = (
        sum(1 for p in Path(figures_dir).iterdir() if p.is_file())
        if figures_dir and Path(figures_dir).is_dir()
        else sum(1 for f in figs_idx if f.get("image_src"))
    )
    tables_idx = list(ast_doc.get("tables_index") or [])
    tables_list = []
    for t in tables_idx[:30]:
        tid, s_slug = str(t.get("table_id") or ""), str(t.get("section_slug") or "")
        matched_fs = next(
            (fs for fs in file_slugs if fs == s_slug or fs.endswith(s_slug)), file_slugs[0] if file_slugs else ""
        )
        dip_c, tidy_c = table_csv_map.get(tid, ("", ""))
        tables_list.append(
            {
                "table_id": tid,
                "caption": str(t.get("caption") or f"Table ({t.get('printed_folio', '')})"),
                "printed_folio": str(t.get("printed_folio") or t.get("start_page") or ""),
                "rows": int(t.get("row_count") or 0),
                "cols": int(t.get("column_count") or 0),
                "diplomatic_csv": dip_c,
                "tidy_csv": tidy_c,
                "section_url": f"/books/{book_id}/chapters/{matched_fs}/#{tid}" if matched_fs else f"/books/{book_id}/",
            }
        )

    hours = total_words / 13200.0
    reading_time_str = f"~{max(1, round(hours))} hrs" if hours >= 1.2 else f"~{max(10, round(total_words / 220))} min"
    arch_tags = tax.get("archival_tags") or {}
    desc_text = _build_book_description(ast_doc)
    quote_text = _extract_featured_quote(ast_doc)
    pages_total = int(meta.get("page_count") or readiness.get("extracted_page_count") or 0)
    pub_date = edition_date or _infer_edition_date(ast_doc)

    book_fm: dict[str, Any] = {
        "title": title,
        "date": pub_date,
        "subtitle": subtitle,
        "author": primary_author,
        "author_slug": author_slug,
        "year": int(yr) if isinstance(yr, int) else (yr or ""),
        "imprint": str(meta.get("imprint") or ""),
        "language": "English",
        "pages": pages_total,
        "extracted_pages": int(readiness.get("extracted_page_count") or 0),
        "reread_pages": int(readiness.get("reread_page_count") or 0),
        "human_verified_pages": int(readiness.get("human_verified_page_count") or 0),
        "chapters": len(sections),
        "footnotes_count": total_footnotes,
        "tables_count": len(tables_idx),
        "figures_count": fig_count,
        "reading_time": reading_time_str,
        "type": "books",
        "layout": "book",
        "collection_slug": col,
        "collection_title": str(meta.get("collection_title") or col.replace("-", " ").title()),
        "edition_generation": "v6",
        "edition_tier": tier,
        "rubric_score": rubric_score,
        "rubric_pillars": pillars,
        "reader_model": reader_label,
        "provenance_statement": str(readiness.get("provenance_statement") or ""),
        "taxonomy_provenance": [t.get("label") for t in (tax.get("provenance_tags") or []) if t.get("label")],
        "taxonomy_diplomatic": [
            t.get("label") for t in (tax.get("diplomatic_and_script_tags") or []) if t.get("label")
        ],
        "period": str(arch_tags.get("period_covered") or meta.get("period_covered") or ""),
        "regions": list(arch_tags.get("regions") or meta.get("regions") or []),
        "subjects": list(arch_tags.get("subjects") or meta.get("subjects") or []),
        "archive_id": archive_id,
        "archive_url": archive_url,
        "source_sha256": source_sha,
        "cover": f"/covers/{book_id}.webp",
        "cover_svg": f"/covers/{book_id}.svg",
        "archetype": archetype,
        "palette": palette,
        "description": desc_text,
        "featured_quote": quote_text,
        "download_epub": f"/downloads/{book_id}/{book_id}.epub",
        "download_html": f"/downloads/{book_id}/{book_id}.html",
        "download_md": f"/downloads/{book_id}/{book_id}.md",
        "download_tei": f"/downloads/{book_id}/{book_id}.tei.xml",
        "download_pdf": f"https://github.com/{release_repo}/releases/download/edition-{book_id}/{book_id}.pdf",
        "download_source_pdf": f"https://github.com/{release_repo}/releases/download/edition-{book_id}/{book_id}.originals.pdf",
        "github_folder_url": f"https://github.com/{release_repo}/tree/main/collections/{col}/{book_id}",
        "proofing_base_url": proof_base,
        "proofing_url": format_proofing_href(proof_base, book_id=book_id),
        "has_datasets": has_datasets,
        "download_datasets": f"/downloads/{book_id}/datasets/datapackage.json" if has_datasets else "",
        "tables_list": tables_list,
        "cascade": {"type": "chapters"},
    }
    if ed_note_clean:
        book_fm["editorial_note_markdown"] = ed_note_clean

    source_desc = f"Internet Archive copy [`{archive_id}`]({archive_url})" if archive_id else "archival source scans"
    about_body = scrub_local_paths(
        f"{desc_text}\n\n"
        f"Digitized from {source_desc} using Akshara's v6 archival compiler "
        f"({reader_label}; Rubric score **{rubric_score:.1f}/100**, `{tier}`). "
        f"Historical orthography, nineteenth-century diacritics, footnotes ({total_footnotes}), "
        f"and statistical tables ({len(tables_idx)}) are preserved faithfully from the source camera scans."
    )
    index_path = atomic_write_text(hugo_root / "_index.md", dump_hugo_frontmatter_md(book_fm, about_body))

    shared_keys = [
        "collection_title",
        "edition_tier",
        "rubric_score",
        "pages",
        "extracted_pages",
        "reread_pages",
        "human_verified_pages",
        "chapters",
        "footnotes_count",
        "tables_count",
        "figures_count",
        "has_datasets",
        "archive_id",
        "archive_url",
        "archetype",
        "palette",
        "proofing_url",
    ]
    hugo_manifest = {
        "version": "hugo-manifest-v1",
        "book_id": book_id,
        "title": title,
        "subtitle": subtitle,
        "authors": authors_list,
        "primary_author": primary_author,
        "author_slug": author_slug,
        "publication_year": yr,
        "collection": col,
        **{k: book_fm[k] for k in shared_keys},
    }
    manifest_path = atomic_write_json(hugo_root / "hugo_manifest.json", hugo_manifest)
    return {
        "hugo_dir": str(hugo_root),
        "hugo_index": str(index_path),
        "hugo_manifest": str(manifest_path),
        "chapter_count": len(sections),
        "archetype": archetype,
        "palette": palette,
    }

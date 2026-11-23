"""Scholarly Markdown and Archival Print HTML/PDF Exporters (re-exporting Dataset Exporter)."""

from __future__ import annotations

import html
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from akshara.compiler.house_type import FONT_STACK, HOUSE_FONTS, font_face_css, house_font_files
from akshara.compiler.reading_edition import verse_inner_html
from akshara.compiler.render_datasets import (
    _resolve_composite_headers as _resolve_composite_headers,
)
from akshara.compiler.render_datasets import (
    export_table_datasets as export_table_datasets,
)
from akshara.core.atomic import atomic_write_text
from akshara.core.tags import render_tagged_to_html, render_tagged_to_markdown, split_tagged_lines
from akshara.validation.tables import expand_table_grid_2d

NOTE_PLACEHOLDER_MD_RE = re.compile(r"<sup>\[\[NOTE:([^:\]]+):(?:(\d+):)?([^\]]+)\]\]</sup>")
BARE_NOTE_PLACEHOLDER_MD_RE = re.compile(r"\[\[NOTE:([^:\]]+):(?:(\d+):)?([^\]]+)\]\]")
FOLIO_PLACEHOLDER_MD_RE = re.compile(r"\[\[(?:FN)?FOLIO:(\d+):(.*?)\]\]")


_LEADING_OL_MARKER_RE = re.compile(r"^(\d+)\.(\s)")


def _format_md_epigraph_line(rendered_line: str) -> str:
    s = rendered_line.strip()
    if not s:
        return ""
    if s.startswith("*") and s.endswith("*") and not s.startswith("**") and "*" not in s[1:-1]:
        return s
    return f"_{s}_"


def render_scholarly_markdown(ast_doc: dict[str, Any], out_md_path: str | Path) -> Path:
    meta = ast_doc["metadata"]
    authors = ", ".join(meta.get("authors") or ["Public Domain"])
    lines: list[str] = [
        f"# {meta['title']}",
        f"*{authors}* ({meta.get('publication_year') or 'Public Domain'})",
        f"> Akshara {ast_doc['edition_tier'].replace('_', ' ').title()} Edition · Collection: `{ast_doc['collection']}`",
        "",
    ]

    for sec in ast_doc["sections"]:
        lines.append(f"\n## {sec['title']}\n")
        for node in sec["nodes"]:
            k = node["kind"]
            if k == "page_anchor":
                lines.append(f"\n<!-- page: {node['page_number']} | folio: {node['printed_folio']} -->")
            elif k == "missing_page_banner":
                lines.append(f"\n> **{node['message']}**\n")
            elif k == "heading":
                hashes = "#" * min(6, int(node.get("level") or 2) + 2)
                lines.append(f"\n{hashes} {_md_notes(node['tagged_text'])}\n")
            elif k in {"paragraph", "imprint"}:
                for m in node.get("margin_notes") or []:
                    lbl_m = "Locus" if m.get("role") == "locus" else "Margin"
                    lines.append(f"> _[{lbl_m}: {_md_notes(m['tagged_text'])}]_")
                if node.get("margin_notes"):
                    lines.append("")
                p_md = _md_notes(node["tagged_text"])
                if k == "paragraph":
                    p_md = _LEADING_OL_MARKER_RE.sub(r"\1\\.\2", p_md)
                lines.append(f"{p_md}\n")
            elif k == "list_item":
                for m in node.get("margin_notes") or []:
                    lbl_m = "Locus" if m.get("role") == "locus" else "Margin"
                    lines.append(f"  > _[{lbl_m}: {_md_notes(m['tagged_text'])}]_")
                if node.get("margin_notes"):
                    lines.append("")
                lines.append(f"- {_md_notes(node['tagged_text'])}")
            elif k == "blockquote":
                for m in node.get("margin_notes") or []:
                    lbl_m = "Locus" if m.get("role") == "locus" else "Margin"
                    lines.append(f"> _[{lbl_m}: {_md_notes(m['tagged_text'])}]_")
                if node.get("margin_notes"):
                    lines.append("")
                lines.append(f"> {_md_notes(node['tagged_text'])}\n")
            elif k == "verse":
                for m in node.get("margin_notes") or []:
                    lbl_m = "Locus" if m.get("role") == "locus" else "Margin"
                    lines.append(f"> _[{lbl_m}: {_md_notes(m['tagged_text'])}]_")
                if node.get("margin_notes"):
                    lines.append("")
                v_lines = [vln for vln in split_tagged_lines(str(node["tagged_text"])) if vln.strip()]
                for v_i, vln in enumerate(v_lines):
                    suffix = "  " if v_i + 1 < len(v_lines) else ""
                    lines.append(f"> {_md_notes(vln)}{suffix}")
                lines.append("")
            elif k == "epigraph":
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
                fig_cap_md = (
                    re.sub(r"\s*\n+\s*", " ", _md_notes(raw_fig_cap)).strip() if "[[NOTE:" in raw_fig_cap else ""
                )
                placeholder_txt = (
                    node.get("placeholder_label") or f"[Illustration on p. {node['printed_folio']}: {cap}]"
                )
                if node.get("image_src"):
                    lines.append(f"\n![{cap}](../{node['image_src']})\n")
                    if fig_cap_md:
                        lines.append(f"*{fig_cap_md}*\n")
                else:
                    lines.append(f"\n*{fig_cap_md or placeholder_txt}*\n")
            elif k == "table":
                for m in node.get("margin_notes") or []:
                    lbl_m = "Locus" if m.get("role") == "locus" else "Margin"
                    lines.append(f"> _[{lbl_m}: {_md_notes(m['tagged_text'])}]_")
                if node.get("margin_notes"):
                    lines.append("")
                lines.append(_table_to_markdown(node))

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

    return atomic_write_text(out_md_path, "\n".join(lines).strip() + "\n")


def _print_inline(
    tagged: str,
    *,
    seen_pages: set[int] | None = None,
    emitted_ref_ids: dict[str, str] | None = None,
) -> str:
    rendered = render_tagged_to_html(tagged)

    def _alloc_print_note(m: re.Match[str], *, wrap_sup: bool) -> str:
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
        anchor = f"<a id='{ref_id}' class='fn-ref' href='#{nid_esc}'>{marker_esc}</a>"
        return f"<sup>{anchor}</sup>" if wrap_sup else anchor

    rendered = NOTE_PLACEHOLDER_MD_RE.sub(lambda m: _alloc_print_note(m, wrap_sup=True), rendered)
    rendered = BARE_NOTE_PLACEHOLDER_MD_RE.sub(lambda m: _alloc_print_note(m, wrap_sup=False), rendered)

    def _sub_print_folio(m: re.Match[str]) -> str:
        pnum = int(m.group(1))
        folio_esc = html.escape(html.unescape(m.group(2)))
        id_attr = ""
        if seen_pages is not None and pnum not in seen_pages:
            seen_pages.add(pnum)
            id_attr = f' id="page-{pnum}"'
        return f'<span{id_attr} class="folio-turn">[p. {folio_esc}]</span>'

    return FOLIO_PLACEHOLDER_MD_RE.sub(_sub_print_folio, rendered)


def _print_table_html(
    table_node: dict[str, Any],
    *,
    seen_pages: set[int] | None = None,
    emitted_ref_ids: dict[str, str] | None = None,
) -> str:
    if table_node.get("caption_tagged"):
        cap = f"<caption>{_print_inline(str(table_node['caption_tagged']), seen_pages=seen_pages, emitted_ref_ids=emitted_ref_ids)}</caption>"
    elif table_node.get("caption"):
        cap = f"<caption>{html.escape(str(table_node['caption']))}</caption>"
    else:
        cap = ""
    thead = ""
    if table_node.get("header_rows"):
        hrows = []
        for r in table_node["header_rows"]:
            cells = []
            for c in r["cells"]:
                cs = f' colspan="{c["colspan"]}"' if int(c.get("colspan") or 1) > 1 else ""
                rs = f' rowspan="{c["rowspan"]}"' if int(c.get("rowspan") or 1) > 1 else ""
                cells.append(
                    f"<th{cs}{rs}>{_print_inline(c['tagged_text'], seen_pages=seen_pages, emitted_ref_ids=emitted_ref_ids)}</th>"
                )
            hrows.append(f"<tr>{''.join(cells)}</tr>")
        thead = f"<thead>{''.join(hrows)}</thead>"
    brows = []
    for r in table_node.get("body_rows") or []:
        cells = []
        for c in r["cells"]:
            cs = f' colspan="{c["colspan"]}"' if int(c.get("colspan") or 1) > 1 else ""
            rs = f' rowspan="{c["rowspan"]}"' if int(c.get("rowspan") or 1) > 1 else ""
            cls = ' class="num"' if c.get("align") == "right" else ""
            cells.append(
                f"<td{cls}{cs}{rs}>{_print_inline(c['tagged_text'], seen_pages=seen_pages, emitted_ref_ids=emitted_ref_ids)}</td>"
            )
        brows.append(f'<tr class="row-{html.escape(str(r.get("role") or "data"))}">{"".join(cells)}</tr>')

    col_cnt = int(table_node.get("column_count") or 1)
    if col_cnt >= 20:
        tbl_cls, wrap_cls = (" class='broadside-table'", " class='broadside-table-wrap'")
    elif col_cnt >= 13:
        tbl_cls, wrap_cls = (" class='ultra-wide-table'", " class='wide-table-wrap'")
    elif col_cnt >= 7:
        tbl_cls, wrap_cls = (" class='dense-wide-table'", " class='wide-table-wrap'")
    elif col_cnt >= 5:
        tbl_cls, wrap_cls = (" class='compact-table'", "")
    else:
        tbl_cls, wrap_cls = ("", "")
    tid_attr = f" id='{html.escape(str(table_node['table_id']))}'" if table_node.get("table_id") else ""
    return f"<div{wrap_cls}><table{tid_attr}{tbl_cls}>{cap}{thead}<tbody>{''.join(brows)}</tbody></table></div>"


def render_print_html_and_optional_pdf(
    ast_doc: dict[str, Any],
    out_print_dir: str | Path,
) -> dict[str, Any]:
    """Emit paged-media archival HTML (`@page` rules + multi-script fonts + landscape wide tables/maps) and PDF."""
    pdir = Path(out_print_dir)
    pdir.mkdir(parents=True, exist_ok=True)
    meta = ast_doc["metadata"]
    title_esc = html.escape(str(meta.get("title") or ""))
    subtitle_esc = html.escape(str(meta.get("subtitle") or ""))
    authors_esc = html.escape(", ".join(meta.get("authors") or ["Public Domain"]))
    year_esc = html.escape(str(meta.get("publication_year") or "Public Domain"))
    imprint_esc = html.escape(str(meta.get("imprint") or "Archival Facsimile Transcription"))
    coll_esc = html.escape(str(meta.get("collection_title") or ast_doc.get("collection") or "Akshara"))
    tier_esc = html.escape(str(ast_doc.get("edition_tier") or "community").replace("_", " ").title())
    lang_esc = html.escape(str(meta.get("language") or "en"))

    global_seen_pages: set[int] = set()
    emitted_ref_ids: dict[str, str] = {}

    def _pin(txt: str) -> str:
        return _print_inline(txt, seen_pages=global_seen_pages, emitted_ref_ids=emitted_ref_ids)

    sec_chunks: list[str] = []
    for sec in ast_doc["sections"]:
        sec_id_attr = f" id='{html.escape(str(sec['section_id']))}'" if sec.get("section_id") else ""
        nodes_html: list[str] = [f"<h2>{html.escape(str(sec['title']))}</h2>"]
        sec_nodes = list(sec["nodes"])
        n_idx = 0
        while n_idx < len(sec_nodes):
            node = sec_nodes[n_idx]
            k = node["kind"]
            if k == "list_item":
                li_parts: list[str] = []
                while n_idx < len(sec_nodes) and sec_nodes[n_idx]["kind"] == "list_item":
                    lnode = sec_nodes[n_idx]
                    m_prefix = "".join(
                        f"<span class='margin-inline'>[{_pin(m['tagged_text'])}]</span> "
                        for m in (lnode.get("margin_notes") or [])
                    )
                    li_parts.append(f"<li>{m_prefix}{_pin(lnode['tagged_text'])}</li>")
                    n_idx += 1
                nodes_html.append(f"<ul class='editorial-list'>{''.join(li_parts)}</ul>")
                continue
            if k == "page_anchor":
                pnum = int(node["page_number"])
                fol_esc = html.escape(str(node["printed_folio"]))
                id_attr = f" id='page-{pnum}'" if pnum not in global_seen_pages else ""
                global_seen_pages.add(pnum)
                nodes_html.append(
                    f"<div{id_attr} class='page-turn-rail'><span class='folio-turn'>[p. {fol_esc}]</span></div>"
                )
            elif k in {"paragraph", "imprint"}:
                for m in node.get("margin_notes") or []:
                    m_cls = "margin-note margin-locus" if m.get("role") == "locus" else "margin-note"
                    nodes_html.append(f"<aside class='{m_cls}'>{_pin(m['tagged_text'])}</aside>")
                nodes_html.append(f"<p class='{k}'>{_pin(node['tagged_text'])}</p>")
            elif k == "blockquote":
                for m in node.get("margin_notes") or []:
                    m_cls = "margin-note margin-locus" if m.get("role") == "locus" else "margin-note"
                    nodes_html.append(f"<aside class='{m_cls}'>{_pin(m['tagged_text'])}</aside>")
                nodes_html.append(f"<blockquote><p>{_pin(node['tagged_text'])}</p></blockquote>")
            elif k == "verse":
                for m in node.get("margin_notes") or []:
                    m_cls = "margin-note margin-locus" if m.get("role") == "locus" else "margin-note"
                    nodes_html.append(f"<aside class='{m_cls}'>{_pin(m['tagged_text'])}</aside>")
                vlines = verse_inner_html(
                    [_pin(ln) for ln in split_tagged_lines(str(node["tagged_text"])) if ln.strip()],
                    stanza_label=node.get("stanza_label"),
                )
                nodes_html.append(f"<div class='verse'><p>{vlines}</p></div>")
            elif k == "epigraph":
                elines = "<br>\n".join(_pin(ln) for ln in split_tagged_lines(str(node["tagged_text"])) if ln.strip())
                nodes_html.append(f"<blockquote class='epigraph'><p>{elines}</p></blockquote>")
            elif k == "toc_entry":
                nodes_html.append(f"<p class='toc-line'>{_pin(node['tagged_text'])}</p>")
            elif k == "index_entry":
                ilines = "<br>\n".join(_pin(ln) for ln in split_tagged_lines(str(node["tagged_text"])) if ln.strip())
                nodes_html.append(f"<p class='index-entry'>{ilines}</p>")
            elif k == "heading":
                lvl = max(1, min(3, int(node.get("level") or 2)))
                tag = f"h{lvl + 1}"
                nodes_html.append(f"<{tag}>{_pin(node['tagged_text'])}</{tag}>")
            elif k == "figure":
                placeholder_txt = (
                    node.get("placeholder_label") or f"[Illustration on p. {node['printed_folio']}: {node['alt_text']}]"
                )
                bbox = node.get("bbox") or [0, 0, 1000, 1000]
                is_wide_fig = bool(abs(int(bbox[2]) - int(bbox[0])) > abs(int(bbox[3]) - int(bbox[1])) * 1.28)
                fig_cls = " class='wide-plate'" if is_wide_fig else " class='portrait-plate'"
                fig_id_attr = f" id='{html.escape(str(node['figure_id']))}'" if node.get("figure_id") else ""
                img_el = (
                    f"<img src='../{html.escape(str(node['image_src']))}' alt='{html.escape(str(node['alt_text']))}'>"
                    if node.get("image_src")
                    else f"<p class='plate-placeholder'>{html.escape(str(placeholder_txt))}</p>"
                )
                cap_el = (
                    f"<figcaption>{_pin(node['caption_tagged'])}</figcaption>" if node.get("caption_tagged") else ""
                )
                nodes_html.append(f"<figure{fig_id_attr}{fig_cls}>{img_el}{cap_el}</figure>")
            elif k == "table":
                for m in node.get("margin_notes") or []:
                    m_cls = "margin-note margin-locus" if m.get("role") == "locus" else "margin-note"
                    nodes_html.append(f"<aside class='{m_cls}'>{_pin(m['tagged_text'])}</aside>")
                nodes_html.append(
                    _print_table_html(node, seen_pages=global_seen_pages, emitted_ref_ids=emitted_ref_ids)
                )
            elif k == "missing_page_banner":
                pnum = int(node["page_number"])
                id_attr = f" id='page-{pnum}'" if pnum not in global_seen_pages else ""
                global_seen_pages.add(pnum)
                nodes_html.append(f"<p{id_attr} class='gap'>{html.escape(str(node['message']))}</p>")
            n_idx += 1

        if sec.get("footnotes"):
            fn_rows: list[str] = []
            for fn in sec["footnotes"]:
                raw_nid = str(fn["note_id"])
                nid_esc = html.escape(raw_nid)
                pnum_fn = int(fn.get("page_number") or 0)
                fol_esc = html.escape(str(fn.get("printed_folio") or pnum_fn or ""))
                lbl_esc = html.escape(str(fn["label"]))
                has_p = bool(pnum_fn and pnum_fn in global_seen_pages)
                p_link = (
                    f"<a class='fn-page-link' href='#page-{pnum_fn}'>[p. {fol_esc}]</a>"
                    if has_p
                    else (f"<span class='fn-page-link'>[p. {fol_esc}]</span>" if fol_esc else "")
                )
                if fn.get("is_unlinked"):
                    lbl_prefix = f"{lbl_esc} · " if fn["label"] not in {"Unmarked", "Note"} else ""
                    u_badge = f"[Unlinked note, p. {fol_esc}]"
                    u_html = f"<a class='fn-page-link' href='#page-{pnum_fn}'>{u_badge}</a>" if has_p else u_badge
                    lead_h = f"<strong>{lbl_prefix}{u_html}</strong>"
                elif raw_nid in emitted_ref_ids:
                    lbl_disp = lbl_esc if str(fn["label"]).startswith("[") else f"{lbl_esc}."
                    lead_h = (
                        f"<a class='fn-backref' href='#{html.escape(emitted_ref_ids[raw_nid])}'><strong>{lbl_disp}</strong></a>"
                        + (f" {p_link}" if p_link else "")
                    )
                else:
                    lbl_disp = lbl_esc if str(fn["label"]).startswith("[") else f"{lbl_esc}."
                    lead_h = f"<strong>{lbl_disp}</strong>" + (f" {p_link}" if p_link else "")
                fn_rows.append(f"<p id='{nid_esc}' class='fn-item'>{lead_h} {_pin(fn['tagged_text'])}</p>")
            nodes_html.append(f"<footer class='print-footnotes'>{''.join(fn_rows)}</footer>")

        sec_chunks.append(f"<section{sec_id_attr} class='print-chapter'>{''.join(nodes_html)}</section>")

    subtitle_block = f"<p class='tp-subtitle'>{subtitle_esc}</p>" if subtitle_esc else ""
    # The house face travels beside the HTML so the PDF never falls back to whatever the build
    # machine has installed (D50).
    fonts_dir = pdir / "fonts"
    fonts_dir.mkdir(parents=True, exist_ok=True)
    for font_file in house_font_files():
        shutil.copyfile(font_file, fonts_dir / font_file.name)
    font_faces = font_face_css({f.file_name: f"fonts/{f.file_name}" for f in HOUSE_FONTS})
    print_html = f"""<!DOCTYPE html>
<html lang="{lang_esc}">
<head>
  <meta charset="utf-8">
  <title>{title_esc} — Archival Print Edition</title>
  <style>
    {font_faces}
    @page {{ size: 6in 9in; margin: 0.8in 0.7in 0.85in 0.7in; @bottom-center {{ content: counter(page); font-family: {FONT_STACK}; font-size: 8.5pt; color: #555; }} }}
    @page :first {{ @bottom-center {{ content: none; }} }}
    @page wide-ledger {{ size: 9in 6in; margin: 0.5in 0.55in 0.6in 0.55in; @bottom-center {{ content: counter(page); font-family: {FONT_STACK}; font-size: 8pt; color: #555; }} }}
    @page broadside-ledger {{ size: 14in 8.5in; margin: 0.35in 0.35in 0.45in 0.35in; @bottom-center {{ content: counter(page); font-family: {FONT_STACK}; font-size: 7.5pt; color: #555; }} }}
    body {{ font-family: {FONT_STACK}; font-size: 10.8pt; line-height: 1.48; color: #111; }}
    .archival-title-page {{ min-height: 7.1in; display: flex; flex-direction: column; justify-content: space-between; text-align: center; padding: 0.8in 0.25in 0.3in; border: 0.6pt solid #444; box-sizing: border-box; }}
    .tp-kicker {{ font-size: 8.5pt; letter-spacing: 0.16em; text-transform: uppercase; color: #555; }}
    .tp-title {{ font-size: 20pt; font-weight: 500; line-height: 1.2; margin: 0.35in 0 0.15in; }}
    .tp-subtitle {{ font-size: 11.5pt; color: #333; margin: 0 0 0.2in; }}
    .tp-author {{ font-size: 12pt; font-style: italic; margin: 0.15in 0; }}
    .tp-colophon {{ font-size: 8.5pt; color: #444; border-top: 0.5pt solid #aaa; padding-top: 0.18in; line-height: 1.4; }}
    .print-chapter {{ break-before: page; }}
    .wide-table-wrap {{ page: wide-ledger; }}
    .broadside-table-wrap {{ page: broadside-ledger; }}
    .wide-plate {{ page: wide-ledger; break-inside: avoid; text-align: center; margin: 0.05in 0; }}
    .wide-plate img {{ max-width: 100%; max-height: 3.75in; width: auto; height: auto; object-fit: contain; }}
    .portrait-plate {{ break-inside: avoid; text-align: center; margin: 0.9em 0; }}
    .portrait-plate img {{ max-width: 100%; max-height: 6.2in; width: auto; height: auto; object-fit: contain; }}
    figcaption {{ font-size: 8.8pt; color: #333; margin-top: 4pt; text-align: left; }}
    p {{ margin: 0 0 0.6em; text-align: justify; orphans: 2; widows: 2; }}
    .verse p, .epigraph p, .toc-line {{ text-align: left; }}
    .verse {{ margin: 0.7em 0 0.9em 1.4em; break-inside: avoid; }}
    .verse p {{ margin: 0; hyphens: none; }}
    .verse br {{ display: none; }}
    .verse .line {{ display: block; padding-left: 1.5em; text-indent: -1.5em; }}
    .verse .stanza-no {{ display: block; font-size: 8.8pt; letter-spacing: 0.05em; color: #555; margin-bottom: 2pt; }}
    .verse .folio-turn {{ float: right; margin-left: 0.6em; text-indent: 0; }}
    h2, h3, h4 {{ break-after: avoid; }}
    .sc {{ font-variant: small-caps; }}
    .page-turn-rail {{ margin: 0.35em 0 0.15em; }}
    .folio-turn {{ font-size: 8.2pt; color: #666; white-space: nowrap; }}
    .margin-note {{ font-size: 9.2pt; color: #444; border-left: 1.5pt solid #6E242B; padding-left: 6pt; margin: 0.4em 0; }}
    .margin-locus {{ font-family: "IBM Plex Sans", sans-serif; font-size: 8pt; font-variant-numeric: tabular-nums; letter-spacing: 0.03em; }}
    .margin-inline {{ font-size: 8.2pt; color: #555; font-style: italic; }}
    .editorial-list {{ margin: 0.4em 0 0.75em 1.4em; padding: 0; }}
    .editorial-list li {{ margin-bottom: 0.3em; text-align: justify; }}
    .epigraph {{ margin: 0.8em 1.6em 1.1em; font-style: italic; color: #333; }}
    .index-entry {{ margin: 0 0 0.22em; padding-left: 1.4em; text-indent: -1.4em; text-align: left; font-size: 9.6pt; }}
    table {{ width: 100%; border-collapse: collapse; margin: 0.9em 0; font-size: 8.8pt; }}
    table.compact-table {{ font-size: 7.8pt; }}
    table.dense-wide-table {{ font-size: 7.2pt; }}
    table.ultra-wide-table {{ font-size: 6.0pt; }}
    table.broadside-table {{ font-size: 4.8pt; }}
    th {{ border-bottom: 1.1pt solid #111; padding: 2.5pt 3pt; text-align: left; vertical-align: bottom; }}
    td {{ border-bottom: 0.4pt solid #bbb; padding: 2pt 3pt; vertical-align: top; }}
    table.ultra-wide-table th, table.ultra-wide-table td {{ padding: 1.5pt 2pt; }}
    table.broadside-table th, table.broadside-table td {{ padding: 1pt 1.5pt; }}
    td.num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
    td.num[colspan]:not([colspan="1"]) {{ text-align: center; }}
    tr.row-total td, tr.row-subtotal td {{ font-weight: bold; border-top: 0.8pt solid #111; }}
    .print-footnotes {{ margin-top: 1.4em; border-top: 0.6pt solid #aaa; padding-top: 0.55em; font-size: 8.9pt; }}
    a.fn-ref, a.fn-backref, a.fn-page-link {{ color: inherit; text-decoration: none; }}
    .fn-page-link {{ font-size: 8.1pt; color: #555; }}
    .gap {{ border-left: 2pt solid #6E242B; padding-left: 8pt; font-style: italic; }}
  </style>
</head>
<body>
  <section class="archival-title-page">
    <div><div class="tp-kicker">{coll_esc}</div><h1 class="tp-title">{title_esc}</h1>{subtitle_block}<p class="tp-author">{authors_esc}</p></div>
    <div class="tp-colophon"><div>Originally published: {year_esc} · {imprint_esc}</div><div>Akshara Digital Library · {tier_esc} Edition · Public Domain (CC0 1.0)</div></div>
  </section>
  {"".join(sec_chunks)}
</body>
</html>"""
    print_html_file = pdir / f"{ast_doc['book_id']}.print.html"
    unchanged_html = print_html_file.is_file() and print_html_file.read_text(encoding="utf-8") == print_html
    html_path = print_html_file if unchanged_html else atomic_write_text(print_html_file, print_html)
    target_pdf = pdir / f"{ast_doc['book_id']}.pdf"
    reused_pdf = bool(unchanged_html and target_pdf.is_file() and target_pdf.stat().st_size > 1000)
    pdf_path: str | None = str(target_pdf) if reused_pdf else None
    if pdf_path is None:
        try:
            import weasyprint  # type: ignore[import-untyped]

            weasyprint.HTML(string=print_html, base_url=str(pdir.resolve())).write_pdf(str(target_pdf))
            if target_pdf.is_file() and target_pdf.stat().st_size > 1000:
                pdf_path = str(target_pdf)
        except Exception:
            pdf_path = None

    if pdf_path is None:
        browser_bin = shutil.which("chromium") or shutil.which("google-chrome") or shutil.which("chromium-browser")
        if browser_bin:
            try:
                subprocess.run(
                    [
                        browser_bin,
                        "--headless",
                        "--no-sandbox",
                        "--disable-gpu",
                        "--disable-background-networking",
                        "--no-pdf-header-footer",
                        f"--print-to-pdf={target_pdf}",
                        html_path.resolve().as_uri(),
                    ],
                    timeout=90,
                    check=False,
                    capture_output=True,
                )
                if target_pdf.is_file() and target_pdf.stat().st_size > 1000:
                    pdf_path = str(target_pdf)
            except Exception:
                pdf_path = None

    if pdf_path is not None and not reused_pdf and target_pdf.is_file() and target_pdf.stat().st_size > 3 * 1024 * 1024:
        try:
            import pymupdf as fitz

            tmp_opt = pdir / f"{ast_doc['book_id']}.opt.pdf"
            with fitz.open(target_pdf) as pdoc:
                pdoc.rewrite_images(dpi_threshold=190, dpi_target=150, quality=80)
                pdoc.save(tmp_opt, garbage=4, deflate=True, deflate_images=True, deflate_fonts=True)
            if tmp_opt.is_file() and 1000 < tmp_opt.stat().st_size < target_pdf.stat().st_size:
                tmp_opt.replace(target_pdf)
            elif tmp_opt.is_file():
                tmp_opt.unlink(missing_ok=True)
        except Exception:
            pass

    return {"print_html": str(html_path), "pdf_path": pdf_path}


_PURE_EMPH_FN_RE = re.compile(r"<(i|b)>(\[\^[^\]]+\])</\1>")


def _md_notes(tagged: str) -> str:
    cleaned = NOTE_PLACEHOLDER_MD_RE.sub(r"[^\1]", tagged)
    cleaned = BARE_NOTE_PLACEHOLDER_MD_RE.sub(r"[^\1]", cleaned)
    cleaned = _PURE_EMPH_FN_RE.sub(r"\2", cleaned)
    cleaned = FOLIO_PLACEHOLDER_MD_RE.sub(r"[p. \2]", cleaned)
    return render_tagged_to_markdown(cleaned)


def _md_pipe_cell(value: str) -> str:
    cleaned = _md_notes(FOLIO_PLACEHOLDER_MD_RE.sub("", value))
    return re.sub(r"\s*\n+\s*", " ", cleaned).strip().replace("|", "\\|")


def _table_to_markdown(table_node: dict[str, Any]) -> str:
    width = max(1, int(table_node.get("column_count") or 1))
    headers = (
        _resolve_composite_headers(table_node["header_rows"], width, preserve_tagged=True)
        if table_node.get("header_rows")
        else [f"Col {i + 1}" for i in range(width)]
    )
    headers = (headers + [""] * width)[:width]
    sep = ["---"] * width
    raw_caption = str(table_node.get("caption_tagged") or table_node.get("caption") or "")
    caption_md = re.sub(r"\s*\n+\s*", " ", _md_notes(raw_caption)).strip() if raw_caption else ""
    cap_fmt = (
        caption_md
        if (caption_md.startswith("**") and caption_md.endswith("**") and caption_md.count("**") == 2)
        else (f"**{caption_md}**" if caption_md else "")
    )
    out = [
        "",
        *([cap_fmt] if cap_fmt else []),
        "| " + " | ".join(_md_pipe_cell(h) for h in headers) + " |",
        "| " + " | ".join(sep) + " |",
    ]
    body_rows = list(table_node.get("body_rows") or [])
    if body_rows:
        body_grid, _, _ = expand_table_grid_2d(body_rows, target_width=width, preserve_tagged=True)
        for vals in body_grid:
            padded = (vals + [""] * width)[:width]
            out.append("| " + " | ".join(_md_pipe_cell(v) for v in padded) + " |")
    out.append("")
    return "\n".join(out)

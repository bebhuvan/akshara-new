"""Zero-Dependency TEI P5 XML Archival Exporter (`tei/<book_id>.tei.xml`).

Compiles canonical `BookAST` into well-formed TEI P5 XML (`http://www.tei-c.org/ns/1.0`) for
long-term library preservation, digital humanities corpora, Wikisource/Perseus interoperability,
and downstream conversion (`pandoc book.tei.xml -o book.docx`).

Preserves:
- `<teiHeader>` bibliographic metadata, Internet Archive witness ID, CC0-1.0 public-domain license,
  and 4-tier provenance counts (`extracted`, `machine_checked`, `human_verified`)
- Monotonic `<pb xml:id="page-N" n="folio" edRef="#scan-leaf-N"/>` facsimile milestones
- Diplomatic inline typography (`<hi rend="italic|bold|smallcaps|sup|sub">`, `<unclear>`)
- Bidirectional apparatus (`<ref type="noteref" target="#...">` + `<note xml:id="..." place="foot">`)
- Outer marginalia (`<note place="margin" type="locus|gloss">`)
- Semantic poetry (`<lg><l>`), epigraphs (`<epigraph>`), lists (`<list><item>`), indexes (`<list type="index">`),
  figures (`<figure><graphic/><head/></figure>`), and 2D tables (`<table rows cols><row role><cell cols rows>`)
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_text
from akshara.core.tags import render_tagged_to_tei, split_tagged_lines

_NOTE_PLACEHOLDER_TEI_RE = re.compile(r'<hi rend="sup">\[\[NOTE:([^:\]]+):(?:(\d+):)?([^\]]+)\]\]</hi>')
_BARE_NOTE_PLACEHOLDER_TEI_RE = re.compile(r"\[\[NOTE:([^:\]]+):(?:(\d+):)?([^\]]+)\]\]")
_FOLIO_PLACEHOLDER_TEI_RE = re.compile(r"\[\[(?:FN)?FOLIO:(\d+):(.*?)\]\]")


def render_tei_xml(ast_doc: dict[str, Any], out_tei_path: str | Path) -> Path:
    """Render `ast_doc` into strictly validated TEI P5 XML at `out_tei_path`."""
    meta = ast_doc.get("metadata") or {}
    book_id = str(ast_doc.get("book_id") or "book")
    tier = str(ast_doc.get("edition_tier") or "community")
    readiness = (ast_doc.get("quality_summary") or {}).get("readiness") or {}
    lang = str(meta.get("language") or "en")

    global_seen_pages: set[int] = set()
    emitted_ref_ids: dict[str, str] = {}

    header_xml = _build_tei_header(
        book_id=book_id,
        collection=str(ast_doc.get("collection") or ""),
        edition_tier=tier,
        meta=meta,
        readiness=readiness,
        lang=lang,
    )

    div_blocks: list[str] = []
    for sec in ast_doc.get("sections") or []:
        div_blocks.append(
            _render_section_div(
                sec,
                global_seen_pages=global_seen_pages,
                emitted_ref_ids=emitted_ref_ids,
            )
        )

    body_inner = "\n      ".join(div_blocks)
    tei_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0" xml:lang="{html.escape(lang)}">
{header_xml}
  <text>
    <body>
      {body_inner}
    </body>
  </text>
</TEI>
"""
    # Strictly verify well-formed XML before writing to disk
    ET.fromstring(tei_xml.encode("utf-8"))
    return atomic_write_text(out_tei_path, tei_xml)


def _build_tei_header(
    *,
    book_id: str,
    collection: str,
    edition_tier: str,
    meta: dict[str, Any],
    readiness: dict[str, Any],
    lang: str,
) -> str:
    title_esc = html.escape(str(meta.get("title") or book_id))
    sub_raw = str(meta.get("subtitle") or "").strip()
    subtitle_xml = f'\n        <title type="sub">{html.escape(sub_raw)}</title>' if sub_raw else ""
    authors = list(meta.get("authors") or ["Public Domain"])
    authors_xml = "\n        ".join(f"<author>{html.escape(str(a))}</author>" for a in authors)

    pub_year = str(meta.get("publication_year") or "").strip()
    date_xml = (
        f'<date when="{html.escape(pub_year)}">{html.escape(pub_year)}</date>'
        if pub_year.isdigit()
        else (f"<date>{html.escape(pub_year)}</date>" if pub_year else "<date>Public Domain</date>")
    )
    imprint_esc = html.escape(str(meta.get("imprint") or "Public Domain Archival Source"))
    archive_id = str(meta.get("archive_id") or "").strip()
    ia_idno_xml = f'\n          <idno type="internet_archive">{html.escape(archive_id)}</idno>' if archive_id else ""

    ext_cnt = int(readiness.get("extracted_page_count") or 0)
    scan_cnt = int(readiness.get("reread_page_count") or 0)
    hum_cnt = int(readiness.get("human_verified_page_count") or 0)
    tier_label = edition_tier.replace("_", " ").title()

    keywords_terms: list[str] = []
    for region in meta.get("regions") or []:
        if str(region).strip():
            keywords_terms.append(f'<term type="region">{html.escape(str(region).strip())}</term>')
    for subj in meta.get("subjects") or []:
        if str(subj).strip():
            keywords_terms.append(f'<term type="subject">{html.escape(str(subj).strip())}</term>')
    text_class_xml = ""
    if keywords_terms:
        joined_terms = "\n          ".join(keywords_terms)
        text_class_xml = f"""
      <textClass>
        <keywords>
          {joined_terms}
        </keywords>
      </textClass>"""

    return f"""  <teiHeader>
    <fileDesc>
      <titleStmt>
        <title type="main">{title_esc}</title>{subtitle_xml}
        {authors_xml}
        <respStmt>
          <resp>Diplomatic transcription, apparatus assembly, and structural encoding</resp>
          <name>Akshara Digital Library</name>
        </respStmt>
      </titleStmt>
      <editionStmt>
        <edition n="{html.escape(edition_tier)}">Akshara {html.escape(tier_label)} Edition</edition>
        <respStmt>
          <resp>Provenance accounting</resp>
          <name>{ext_cnt} extracted leaves · {scan_cnt} re-read against the scan · {hum_cnt} verified by a person</name>
        </respStmt>
      </editionStmt>
      <publicationStmt>
        <publisher>Akshara Digital Library</publisher>
        <idno type="book_id">{html.escape(book_id)}</idno>
        <idno type="collection">{html.escape(collection)}</idno>
        <availability status="free">
          <licence target="https://creativecommons.org/publicdomain/zero/1.0/">CC0 1.0 Universal (Public Domain Dedication)</licence>
        </availability>
      </publicationStmt>
      <sourceDesc>
        <bibl>
          <title>{title_esc}</title>
          {authors_xml}
          {date_xml}
          <note type="imprint">{imprint_esc}</note>{ia_idno_xml}
        </bibl>
      </sourceDesc>
    </fileDesc>
    <profileDesc>
      <langUsage>
        <language ident="{html.escape(lang)}">{html.escape(lang)}</language>
      </langUsage>{text_class_xml}
    </profileDesc>
  </teiHeader>"""


def _resolve_tei_inline(
    tagged_text: str,
    *,
    global_seen_pages: set[int],
    emitted_ref_ids: dict[str, str],
) -> str:
    rendered = render_tagged_to_tei(tagged_text)

    def _alloc_ref(raw_nid_esc: str, occ: str, marker_raw_esc: str) -> str:
        raw_nid = html.unescape(raw_nid_esc)
        nid_esc = html.escape(raw_nid)
        occ_str = occ or "1"
        raw_ref = f"ref-{raw_nid}" if occ_str == "1" else f"ref-{raw_nid}-{occ_str}"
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
        marker_esc = html.escape(html.unescape(marker_raw_esc))
        return f'<ref xml:id="{ref_id}" type="noteref" target="#{nid_esc}">{marker_esc}</ref>'

    rendered = _NOTE_PLACEHOLDER_TEI_RE.sub(
        lambda m: _alloc_ref(m.group(1), m.group(2) or "1", m.group(3)),
        rendered,
    )
    rendered = _BARE_NOTE_PLACEHOLDER_TEI_RE.sub(
        lambda m: _alloc_ref(m.group(1), m.group(2) or "1", m.group(3)),
        rendered,
    )

    def _sub_pb(m: re.Match[str]) -> str:
        pnum = int(m.group(1))
        folio_esc = html.escape(html.unescape(m.group(2)))
        id_attr = ""
        if pnum not in global_seen_pages:
            global_seen_pages.add(pnum)
            id_attr = f' xml:id="page-{pnum}"'
        return f'<pb{id_attr} n="{folio_esc}" edRef="#scan-leaf-{pnum}"/>'

    return _FOLIO_PLACEHOLDER_TEI_RE.sub(_sub_pb, rendered)


def _render_margin_notes_tei(
    margin_notes: list[dict[str, Any]],
    *,
    global_seen_pages: set[int],
    emitted_ref_ids: dict[str, str],
) -> str:
    if not margin_notes:
        return ""
    parts: list[str] = []
    for m in margin_notes:
        role = html.escape(str(m.get("role") or "gloss"))
        inner = _resolve_tei_inline(
            str(m.get("tagged_text") or ""),
            global_seen_pages=global_seen_pages,
            emitted_ref_ids=emitted_ref_ids,
        )
        parts.append(f'<note place="margin" type="{role}">{inner}</note> ')
    return "".join(parts)


def _render_section_div(
    sec: dict[str, Any],
    *,
    global_seen_pages: set[int],
    emitted_ref_ids: dict[str, str],
) -> str:
    sec_id = html.escape(str(sec.get("section_id") or "sec"))
    sec_kind = html.escape(str(sec.get("kind") or "chapter"))
    sec_slug = html.escape(str(sec.get("slug") or sec_id))
    sec_title = html.escape(str(sec.get("title") or ""))

    out: list[str] = [f'<div xml:id="{sec_id}" type="{sec_kind}" n="{sec_slug}">', f"  <head>{sec_title}</head>"]

    nodes = list(sec.get("nodes") or [])
    idx = 0
    while idx < len(nodes):
        node = nodes[idx]
        kind = node.get("kind")

        # Group contiguous `list_item` nodes into `<list><item>...</item></list>`
        if kind == "list_item":
            items_xml: list[str] = []
            while idx < len(nodes) and nodes[idx].get("kind") == "list_item":
                lnode = nodes[idx]
                m_xml = _render_margin_notes_tei(
                    lnode.get("margin_notes") or [],
                    global_seen_pages=global_seen_pages,
                    emitted_ref_ids=emitted_ref_ids,
                )
                inner = _resolve_tei_inline(
                    str(lnode.get("tagged_text") or ""),
                    global_seen_pages=global_seen_pages,
                    emitted_ref_ids=emitted_ref_ids,
                )
                items_xml.append(f"    <item>{m_xml}{inner}</item>")
                idx += 1
            out.append("  <list>\n" + "\n".join(items_xml) + "\n  </list>")
            continue

        # Group contiguous `index_entry` nodes into `<list type="index"><item>...</item></list>`
        if kind == "index_entry":
            idx_items_xml: list[str] = []
            while idx < len(nodes) and nodes[idx].get("kind") == "index_entry":
                inode = nodes[idx]
                lines_tei = [
                    _resolve_tei_inline(
                        ln,
                        global_seen_pages=global_seen_pages,
                        emitted_ref_ids=emitted_ref_ids,
                    )
                    for ln in split_tagged_lines(str(inode.get("tagged_text") or ""))
                    if ln.strip()
                ]
                idx_items_xml.append(f"    <item>{'<lb/>'.join(lines_tei)}</item>")
                idx += 1
            out.append('  <list type="index">\n' + "\n".join(idx_items_xml) + "\n  </list>")
            continue

        if kind == "page_anchor":
            pnum = int(node["page_number"])
            folio_esc = html.escape(str(node.get("printed_folio") or pnum))
            id_attr = ""
            if pnum not in global_seen_pages:
                global_seen_pages.add(pnum)
                id_attr = f' xml:id="page-{pnum}"'
            out.append(f'  <pb{id_attr} n="{folio_esc}" edRef="#scan-leaf-{pnum}"/>')
        elif kind == "missing_page_banner":
            pnum = int(node["page_number"])
            folio_esc = html.escape(str(node.get("printed_folio") or pnum))
            if pnum not in global_seen_pages:
                global_seen_pages.add(pnum)
                out.append(f'  <pb xml:id="page-{pnum}" n="{folio_esc}" edRef="#scan-leaf-{pnum}"/>')
            out.append(
                f'  <gap reason="illegible" unit="page" quantity="1"><desc>{html.escape(str(node.get("message") or ""))}</desc></gap>'
            )
        elif kind == "heading":
            lvl = max(1, min(3, int(node.get("level") or 2)))
            inner = _resolve_tei_inline(
                str(node.get("tagged_text") or ""),
                global_seen_pages=global_seen_pages,
                emitted_ref_ids=emitted_ref_ids,
            )
            out.append(f'  <head type="sub-h{lvl}">{inner}</head>')
        elif kind in {"paragraph", "blockquote", "imprint"}:
            m_xml = _render_margin_notes_tei(
                node.get("margin_notes") or [],
                global_seen_pages=global_seen_pages,
                emitted_ref_ids=emitted_ref_ids,
            )
            inner = _resolve_tei_inline(
                str(node.get("tagged_text") or ""),
                global_seen_pages=global_seen_pages,
                emitted_ref_ids=emitted_ref_ids,
            )
            if kind == "blockquote":
                out.append(f"  <quote><p>{m_xml}{inner}</p></quote>")
            elif kind == "imprint":
                out.append(f'  <p rend="imprint">{m_xml}{inner}</p>')
            else:
                out.append(f"  <p>{m_xml}{inner}</p>")
        elif kind == "verse":
            m_xml = _render_margin_notes_tei(
                node.get("margin_notes") or [],
                global_seen_pages=global_seen_pages,
                emitted_ref_ids=emitted_ref_ids,
            )
            v_lines = [
                f"    <l>{_resolve_tei_inline(ln, global_seen_pages=global_seen_pages, emitted_ref_ids=emitted_ref_ids)}</l>"
                for ln in split_tagged_lines(str(node.get("tagged_text") or ""))
                if ln.strip()
            ]
            if v_lines:
                lead_note = f"    {m_xml.strip()}\n" if m_xml.strip() else ""
                out.append("  <lg>\n" + lead_note + "\n".join(v_lines) + "\n  </lg>")
        elif kind == "epigraph":
            m_xml = _render_margin_notes_tei(
                node.get("margin_notes") or [],
                global_seen_pages=global_seen_pages,
                emitted_ref_ids=emitted_ref_ids,
            )
            e_lines = [
                _resolve_tei_inline(ln, global_seen_pages=global_seen_pages, emitted_ref_ids=emitted_ref_ids)
                for ln in split_tagged_lines(str(node.get("tagged_text") or ""))
                if ln.strip()
            ]
            joined_e = "<lb/>".join(e_lines)
            out.append(f"  <epigraph><p>{m_xml}{joined_e}</p></epigraph>")
        elif kind == "toc_entry":
            inner = _resolve_tei_inline(
                str(node.get("tagged_text") or ""),
                global_seen_pages=global_seen_pages,
                emitted_ref_ids=emitted_ref_ids,
            )
            out.append(f'  <p rend="toc-entry">{inner}</p>')
        elif kind == "figure":
            fig_id = html.escape(str(node.get("figure_id") or "fig"))
            graphic_xml = f'<graphic url="../{html.escape(str(node["image_src"]))}"/>' if node.get("image_src") else ""
            head_xml = (
                f"<head>{_resolve_tei_inline(str(node['caption_tagged']), global_seen_pages=global_seen_pages, emitted_ref_ids=emitted_ref_ids)}</head>"
                if node.get("caption_tagged")
                else ""
            )
            desc_txt = html.escape(str(node.get("alt_text") or node.get("placeholder_label") or ""))
            fig_desc = f"<figDesc>{desc_txt}</figDesc>" if desc_txt else ""
            out.append(f'  <figure xml:id="{fig_id}">{graphic_xml}{head_xml}{fig_desc}</figure>')
        elif kind == "table":
            out.append(
                _render_tei_table(
                    node,
                    global_seen_pages=global_seen_pages,
                    emitted_ref_ids=emitted_ref_ids,
                )
            )
        idx += 1

    if sec.get("footnotes"):
        fn_xml_rows: list[str] = []
        for fn in sec["footnotes"]:
            nid = html.escape(str(fn["note_id"]))
            lbl = html.escape(str(fn.get("label") or ""))
            corresp = (
                f' target="#{html.escape(emitted_ref_ids[str(fn["note_id"])])}"'
                if str(fn["note_id"]) in emitted_ref_ids
                else ""
            )
            inner = _resolve_tei_inline(
                str(fn.get("tagged_text") or ""),
                global_seen_pages=global_seen_pages,
                emitted_ref_ids=emitted_ref_ids,
            )
            fn_xml_rows.append(f'    <note xml:id="{nid}" place="foot" n="{lbl}"{corresp}>{inner}</note>')
        out.append('  <div type="apparatus">\n' + "\n".join(fn_xml_rows) + "\n  </div>")

    out.append("</div>")
    return "\n      ".join(out)


def _render_tei_table(
    table_node: dict[str, Any],
    *,
    global_seen_pages: set[int],
    emitted_ref_ids: dict[str, str],
) -> str:
    tid = html.escape(str(table_node.get("table_id") or "tbl"))
    hrows = list(table_node.get("header_rows") or [])
    brows = list(table_node.get("body_rows") or [])
    total_rows = len(hrows) + len(brows)
    cols = max(1, int(table_node.get("column_count") or 1))

    parts: list[str] = [f'  <table xml:id="{tid}" rows="{total_rows}" cols="{cols}">']
    if table_node.get("caption_tagged"):
        cap_inner = _resolve_tei_inline(
            str(table_node["caption_tagged"]),
            global_seen_pages=global_seen_pages,
            emitted_ref_ids=emitted_ref_ids,
        )
        parts.append(f"    <head>{cap_inner}</head>")
    elif table_node.get("caption"):
        parts.append(f"    <head>{html.escape(str(table_node['caption']))}</head>")

    for r in hrows:
        cells_xml: list[str] = []
        for c in r.get("cells") or []:
            cs = f' cols="{int(c["colspan"])}"' if int(c.get("colspan") or 1) > 1 else ""
            rs = f' rows="{int(c["rowspan"])}"' if int(c.get("rowspan") or 1) > 1 else ""
            c_in = _resolve_tei_inline(
                str(c.get("tagged_text") or ""),
                global_seen_pages=global_seen_pages,
                emitted_ref_ids=emitted_ref_ids,
            )
            cells_xml.append(f'<cell role="label"{cs}{rs}>{c_in}</cell>')
        parts.append(f'    <row role="label">{"".join(cells_xml)}</row>')

    for r in brows:
        role_raw = str(r.get("role") or "data")
        cells_xml = []
        for c in r.get("cells") or []:
            cs = f' cols="{int(c["colspan"])}"' if int(c.get("colspan") or 1) > 1 else ""
            rs = f' rows="{int(c["rowspan"])}"' if int(c.get("rowspan") or 1) > 1 else ""
            rend = ' rend="num"' if c.get("align") == "right" else ""
            c_in = _resolve_tei_inline(
                str(c.get("tagged_text") or ""),
                global_seen_pages=global_seen_pages,
                emitted_ref_ids=emitted_ref_ids,
            )
            cells_xml.append(f"<cell{rend}{cs}{rs}>{c_in}</cell>")
        parts.append(f'    <row role="{html.escape(role_raw)}">{"".join(cells_xml)}</row>')

    parts.append("  </table>")
    return "\n".join(parts)

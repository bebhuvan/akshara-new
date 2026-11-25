"""Zero-Dependency TEI P5 XML Archival Exporter (`tei/<book_id>.tei.xml`).

Compiles canonical `BookAST` into well-formed TEI P5 XML (`http://www.tei-c.org/ns/1.0`) for
long-term library preservation, digital humanities corpora, Wikisource/Perseus interoperability,
and downstream conversion (`pandoc book.tei.xml -o book.docx`).

Preserves:
- `<teiHeader>` bibliographic metadata, Internet Archive witness ID, the CC BY 4.0 licence of the edition (D62),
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

from akshara.compiler.index_tree import render_index_entry_tei
from akshara.core import licence
from akshara.core.atomic import atomic_write_text
from akshara.core.tags import render_tagged_to_tei, split_tagged_lines

_NOTE_PLACEHOLDER_TEI_RE = re.compile(r'<hi rend="sup">\[\[NOTE:([^:\]]+):(?:(\d+):)?([^\]]+)\]\]</hi>')
_BARE_NOTE_PLACEHOLDER_TEI_RE = re.compile(r"\[\[NOTE:([^:\]]+):(?:(\d+):)?([^\]]+)\]\]")
_ENDNOTE_PLACEHOLDER_TEI_RE = re.compile(r'<hi rend="sup">\[\[ENDNOTE:[^:\]]+:([^:\]]+):(\d+):([^\]]+)\]\]</hi>')
_BARE_ENDNOTE_PLACEHOLDER_TEI_RE = re.compile(r"\[\[ENDNOTE:[^:\]]+:([^:\]]+):(\d+):([^\]]+)\]\]")
_FOLIO_PLACEHOLDER_TEI_RE = re.compile(r"\[\[(?:FN)?FOLIO:(\d+):(.*?)\]\]")


def render_tei_xml(ast_doc: dict[str, Any], out_tei_path: str | Path) -> Path:
    """Render `ast_doc` into strictly validated TEI P5 XML at `out_tei_path`."""
    meta = ast_doc.get("metadata") or {}
    book_id = str(ast_doc.get("book_id") or "book")
    tier = str(ast_doc.get("edition_tier") or "community")
    readiness = (ast_doc.get("quality_summary") or {}).get("readiness") or {}
    lang = str(meta.get("language") or "en")
    archive_id = str(meta.get("archive_id") or "").strip()

    global_seen_pages: set[int] = set()
    local_surfaces: dict[int, str] = {}
    emitted_ref_ids: dict[str, str] = {}

    header_xml = _build_tei_header(
        book_id=book_id,
        collection=str(ast_doc.get("collection") or ""),
        edition_tier=tier,
        meta=meta,
        readiness=readiness,
        lang=lang,
    )

    sections = list(ast_doc.get("sections") or [])
    front_kinds = {"frontmatter", "preface", "introduction"}
    back_kinds = {"appendix", "index", "backmatter"}

    front_end = 0
    while front_end + 1 < len(sections) and sections[front_end].get("kind") in front_kinds:
        front_end += 1
    back_start = len(sections)
    while back_start - 1 > front_end and sections[back_start - 1].get("kind") in back_kinds:
        back_start -= 1

    def _render_group(sec_list: list[dict[str, Any]]) -> str:
        return "\n      ".join(
            _render_section_div(
                sec,
                archive_id=archive_id,
                global_seen_pages=global_seen_pages,
                local_surfaces=local_surfaces,
                emitted_ref_ids=emitted_ref_ids,
            )
            for sec in sec_list
        )

    front_xml = f"\n    <front>\n      {_render_group(sections[:front_end])}\n    </front>" if front_end > 0 else ""
    body_inner = _render_group(sections[front_end:back_start]) if sections else '<div type="chapter"><p/></div>'
    back_xml = (
        f"\n    <back>\n      {_render_group(sections[back_start:])}\n    </back>" if back_start < len(sections) else ""
    )

    facsimile_xml = ""
    if not archive_id and local_surfaces:
        surf_lines = "\n    ".join(
            f'<surface xml:id="scan-leaf-{p}" n="{fol}"/>' for p, fol in sorted(local_surfaces.items())
        )
        facsimile_xml = f"\n  <facsimile>\n    {surf_lines}\n  </facsimile>"

    tei_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0" xml:lang="{html.escape(lang)}">
{header_xml}{facsimile_xml}
  <text>{front_xml}
    <body>
      {body_inner}
    </body>{back_xml}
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
          <licence target="{html.escape(licence.URL)}">{html.escape(licence.RIGHTS_SENTENCE)}</licence>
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
    <encodingDesc>
      <editorialDecl>
        <p>Diplomatic transcription preserving original historical orthography, punctuation, diacritics, ligatures, and printed pagination without silent modernization or arithmetic self-reconciliation.</p>
      </editorialDecl>
    </encodingDesc>
    <profileDesc>
      <langUsage>
        <language ident="{html.escape(lang)}">{html.escape(lang)}</language>
      </langUsage>{text_class_xml}
    </profileDesc>
  </teiHeader>"""


def _pb_tei(
    pnum: int,
    folio_esc: str,
    *,
    archive_id: str,
    global_seen_pages: set[int],
    local_surfaces: dict[int, str],
) -> str:
    id_attr = ""
    if pnum not in global_seen_pages:
        global_seen_pages.add(pnum)
        id_attr = f' xml:id="page-{pnum}"'
    if archive_id:
        facs_url = f"https://archive.org/download/{html.escape(archive_id)}/page/n{max(0, pnum - 1)}_w1400.jpg"
        facs_attr = f' facs="{facs_url}"'
    else:
        local_surfaces.setdefault(pnum, folio_esc)
        facs_attr = f' facs="#scan-leaf-{pnum}"'
    return f'<pb{id_attr} n="{folio_esc}"{facs_attr}/>'


def _resolve_tei_inline(
    tagged_text: str,
    *,
    archive_id: str,
    global_seen_pages: set[int],
    local_surfaces: dict[int, str],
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
    rendered = _ENDNOTE_PLACEHOLDER_TEI_RE.sub(
        lambda m: _alloc_ref(m.group(1), m.group(2) or "1", m.group(3)),
        rendered,
    )
    rendered = _BARE_ENDNOTE_PLACEHOLDER_TEI_RE.sub(
        lambda m: _alloc_ref(m.group(1), m.group(2) or "1", m.group(3)),
        rendered,
    )

    def _sub_pb(m: re.Match[str]) -> str:
        pnum = int(m.group(1))
        folio_esc = html.escape(html.unescape(m.group(2)))
        return _pb_tei(
            pnum,
            folio_esc,
            archive_id=archive_id,
            global_seen_pages=global_seen_pages,
            local_surfaces=local_surfaces,
        )

    return _FOLIO_PLACEHOLDER_TEI_RE.sub(_sub_pb, rendered)


def _render_margin_notes_tei(
    margin_notes: list[dict[str, Any]],
    *,
    archive_id: str,
    global_seen_pages: set[int],
    local_surfaces: dict[int, str],
    emitted_ref_ids: dict[str, str],
) -> str:
    if not margin_notes:
        return ""
    parts: list[str] = []
    for m in margin_notes:
        role = html.escape(str(m.get("role") or "gloss"))
        inner = _resolve_tei_inline(
            str(m.get("tagged_text") or ""),
            archive_id=archive_id,
            global_seen_pages=global_seen_pages,
            local_surfaces=local_surfaces,
            emitted_ref_ids=emitted_ref_ids,
        )
        parts.append(f'<note place="margin" type="{role}">{inner}</note> ')
    return "".join(parts)


def _render_section_div(
    sec: dict[str, Any],
    *,
    archive_id: str,
    global_seen_pages: set[int],
    local_surfaces: dict[int, str],
    emitted_ref_ids: dict[str, str],
) -> str:
    sec_id = html.escape(str(sec.get("section_id") or "sec"))
    sec_kind = html.escape(str(sec.get("kind") or "chapter"))
    sec_slug = html.escape(str(sec.get("slug") or sec_id))
    sec_title = html.escape(str(sec.get("title") or ""))

    def _tin(txt: str) -> str:
        return _resolve_tei_inline(
            txt,
            archive_id=archive_id,
            global_seen_pages=global_seen_pages,
            local_surfaces=local_surfaces,
            emitted_ref_ids=emitted_ref_ids,
        )

    def _mnotes(m_list: list[dict[str, Any]]) -> str:
        return _render_margin_notes_tei(
            m_list,
            archive_id=archive_id,
            global_seen_pages=global_seen_pages,
            local_surfaces=local_surfaces,
            emitted_ref_ids=emitted_ref_ids,
        )

    out: list[str] = [f'<div xml:id="{sec_id}" type="{sec_kind}" n="{sec_slug}">', f"  <head>{sec_title}</head>"]
    open_subdiv_levels: list[int] = []
    seen_body_in_cur_div = False

    nodes = list(sec.get("nodes") or [])
    idx = 0
    while idx < len(nodes):
        node = nodes[idx]
        kind = node.get("kind")
        pad = "  " * (len(open_subdiv_levels) + 1)

        if kind == "list_item":
            items_xml: list[str] = []
            while idx < len(nodes) and nodes[idx].get("kind") == "list_item":
                lnode = nodes[idx]
                m_xml = _mnotes(lnode.get("margin_notes") or [])
                inner = _tin(str(lnode.get("tagged_text") or ""))
                items_xml.append(f"{pad}  <item>{m_xml}{inner}</item>")
                idx += 1
            out.append(f"{pad}<list>\n" + "\n".join(items_xml) + f"\n{pad}</list>")
            seen_body_in_cur_div = True
            continue

        if kind == "index_entry":
            idx_items_xml: list[str] = []
            while idx < len(nodes) and nodes[idx].get("kind") == "index_entry":
                idx_items_xml.append(render_index_entry_tei(nodes[idx], inline_fn=_tin, pad=f"{pad}  "))
                idx += 1
            out.append(f'{pad}<list type="index">\n' + "\n".join(idx_items_xml) + f"\n{pad}</list>")
            seen_body_in_cur_div = True
            continue

        if kind == "page_anchor":
            pnum = int(node["page_number"])
            folio_esc = html.escape(str(node.get("printed_folio") or pnum))
            out.append(
                f"{pad}{_pb_tei(pnum, folio_esc, archive_id=archive_id, global_seen_pages=global_seen_pages, local_surfaces=local_surfaces)}"
            )
        elif kind == "missing_page_banner":
            pnum = int(node["page_number"])
            folio_esc = html.escape(str(node.get("printed_folio") or pnum))
            if pnum not in global_seen_pages:
                out.append(
                    f"{pad}{_pb_tei(pnum, folio_esc, archive_id=archive_id, global_seen_pages=global_seen_pages, local_surfaces=local_surfaces)}"
                )
            out.append(
                f'{pad}<gap reason="illegible" unit="page" quantity="1"><desc>{html.escape(str(node.get("message") or ""))}</desc></gap>'
            )
            seen_body_in_cur_div = True
        elif kind == "heading":
            lvl = max(1, min(3, int(node.get("level") or 2)))
            while open_subdiv_levels and open_subdiv_levels[-1] >= lvl:
                open_subdiv_levels.pop()
                out.append("  " * (len(open_subdiv_levels) + 1) + "</div>")
            sub_pad = "  " * (len(open_subdiv_levels) + 1)
            inner = _tin(str(node.get("tagged_text") or ""))
            en_id = f' xml:id="{html.escape(str(node["endnote_id"]))}"' if node.get("endnote_id") else ""
            out.append(f'{sub_pad}<div type="subsection" n="h{lvl}">')
            out.append(f"{sub_pad}  <head{en_id}>{inner}</head>")
            open_subdiv_levels.append(lvl)
            seen_body_in_cur_div = False
        elif kind in {"paragraph", "blockquote", "imprint"}:
            m_xml = _mnotes(node.get("margin_notes") or [])
            inner = _tin(str(node.get("tagged_text") or ""))
            en_id = f' xml:id="{html.escape(str(node["endnote_id"]))}"' if node.get("endnote_id") else ""
            if kind == "blockquote":
                out.append(f"{pad}<quote{en_id}><p>{m_xml}{inner}</p></quote>")
            elif kind == "imprint":
                out.append(f'{pad}<p{en_id} rend="imprint">{m_xml}{inner}</p>')
            else:
                out.append(f"{pad}<p{en_id}>{m_xml}{inner}</p>")
            seen_body_in_cur_div = True
        elif kind == "verse":
            m_xml = _mnotes(node.get("margin_notes") or [])
            v_lines = [
                f"{pad}  <l>{_tin(ln)}</l>"
                for ln in split_tagged_lines(str(node.get("tagged_text") or ""))
                if ln.strip()
            ]
            if v_lines:
                lead_note = f"{pad}  {m_xml.strip()}\n" if m_xml.strip() else ""
                out.append(f"{pad}<lg>\n" + lead_note + "\n".join(v_lines) + f"\n{pad}</lg>")
                seen_body_in_cur_div = True
        elif kind == "epigraph":
            m_xml = _mnotes(node.get("margin_notes") or [])
            e_lines = [_tin(ln) for ln in split_tagged_lines(str(node.get("tagged_text") or "")) if ln.strip()]
            joined_e = "<lb/>".join(e_lines)
            if not seen_body_in_cur_div:
                out.append(f"{pad}<epigraph><p>{m_xml}{joined_e}</p></epigraph>")
            else:
                out.append(f'{pad}<cit type="epigraph"><quote><p>{m_xml}{joined_e}</p></quote></cit>')
        elif kind == "toc_entry":
            inner = _tin(str(node.get("tagged_text") or ""))
            out.append(f'{pad}<p rend="toc-entry">{inner}</p>')
            seen_body_in_cur_div = True
        elif kind == "figure":
            fig_id = html.escape(str(node.get("figure_id") or "fig"))
            graphic_xml = f'<graphic url="../{html.escape(str(node["image_src"]))}"/>' if node.get("image_src") else ""
            head_xml = f"<head>{_tin(str(node['caption_tagged']))}</head>" if node.get("caption_tagged") else ""
            desc_txt = html.escape(str(node.get("alt_text") or node.get("placeholder_label") or ""))
            fig_desc = f"<figDesc>{desc_txt}</figDesc>" if desc_txt else ""
            out.append(f'{pad}<figure xml:id="{fig_id}">{graphic_xml}{head_xml}{fig_desc}</figure>')
            seen_body_in_cur_div = True
        elif kind == "table":
            m_xml = _mnotes(node.get("margin_notes") or []).strip()
            if m_xml:
                out.append(f"{pad}{m_xml}")
            out.append(
                _render_tei_table(
                    node,
                    archive_id=archive_id,
                    global_seen_pages=global_seen_pages,
                    local_surfaces=local_surfaces,
                    emitted_ref_ids=emitted_ref_ids,
                    indent=pad,
                )
            )
            seen_body_in_cur_div = True
        idx += 1

    while open_subdiv_levels:
        open_subdiv_levels.pop()
        out.append("  " * (len(open_subdiv_levels) + 1) + "</div>")

    if sec.get("footnotes"):
        fn_xml_rows: list[str] = []
        for fn in sec["footnotes"]:
            nid = html.escape(str(fn["note_id"]))
            lbl = html.escape(str(fn.get("label") or ""))
            unlinked_attr = ' type="unlinked"' if fn.get("is_unlinked") else ""
            corresp = (
                f' target="#{html.escape(emitted_ref_ids[str(fn["note_id"])])}"'
                if str(fn["note_id"]) in emitted_ref_ids
                else ""
            )
            fn_nodes = list(fn.get("nodes") or [])
            fn_margins = list(fn.get("margin_notes") or [])
            if not fn_nodes and not fn_margins:
                # A note's printed breaks (D72): a new paragraph of the note, or a verse or list line.
                inner = _tin(str(fn.get("tagged_text") or "")).replace("\n\n", '<lb type="paragraph"/>')
                inner = inner.replace("\n", "<lb/>")
                fn_xml_rows.append(
                    f'      <item><note xml:id="{nid}" place="foot" n="{lbl}"{unlinked_attr}{corresp}>{inner}</note></item>'
                )
            else:
                fn_parts: list[str] = []
                for fm in fn_margins:
                    role_m = html.escape(str(fm.get("role") or "gloss"))
                    fn_parts.append(
                        f'<note place="margin" type="{role_m}">{_tin(str(fm.get("tagged_text") or ""))}</note>'
                    )
                raw_lead = str(fn.get("tagged_text") or "")
                if raw_lead.strip():
                    for para in raw_lead.split("\n\n"):
                        if para.strip():
                            fn_parts.append(f"<p>{_tin(para).replace(chr(10), '<lb/>')}</p>")
                c_idx = 0
                while c_idx < len(fn_nodes):
                    cn = fn_nodes[c_idx]
                    ck = cn.get("kind")
                    if ck == "list_item":
                        li_xml: list[str] = []
                        while c_idx < len(fn_nodes) and fn_nodes[c_idx].get("kind") == "list_item":
                            li_xml.append(f"<item>{_tin(str(fn_nodes[c_idx].get('tagged_text') or ''))}</item>")
                            c_idx += 1
                        fn_parts.append(f"<list>{''.join(li_xml)}</list>")
                        continue
                    if ck == "table":
                        fn_parts.append(
                            _render_tei_table(
                                cn,
                                archive_id=archive_id,
                                global_seen_pages=global_seen_pages,
                                local_surfaces=local_surfaces,
                                emitted_ref_ids=emitted_ref_ids,
                                indent="        ",
                            )
                        )
                    elif ck == "figure":
                        fid = html.escape(str(cn.get("figure_id") or "fig"))
                        g_xml = (
                            f'<graphic url="../{html.escape(str(cn["image_src"]))}"/>' if cn.get("image_src") else ""
                        )
                        h_xml = f"<head>{_tin(str(cn['caption_tagged']))}</head>" if cn.get("caption_tagged") else ""
                        d_txt = html.escape(str(cn.get("alt_text") or cn.get("placeholder_label") or ""))
                        d_xml = f"<figDesc>{d_txt}</figDesc>" if d_txt else ""
                        fn_parts.append(f'<figure xml:id="{fid}">{g_xml}{h_xml}{d_xml}</figure>')
                    elif ck == "verse":
                        vl = [
                            f"<l>{_tin(ln)}</l>"
                            for ln in split_tagged_lines(str(cn.get("tagged_text") or ""))
                            if ln.strip()
                        ]
                        if vl:
                            fn_parts.append(f"<lg>{''.join(vl)}</lg>")
                    elif ck == "heading":
                        fn_parts.append(f'<p rend="fn-heading">{_tin(str(cn.get("tagged_text") or ""))}</p>')
                    elif ck == "blockquote":
                        fn_parts.append(f"<quote><p>{_tin(str(cn.get('tagged_text') or ''))}</p></quote>")
                    elif str(cn.get("tagged_text") or "").strip():
                        fn_parts.append(f"<p>{_tin(str(cn.get('tagged_text') or '')).replace(chr(10), '<lb/>')}</p>")
                    c_idx += 1
                fn_xml_rows.append(
                    f'      <item><note xml:id="{nid}" place="foot" n="{lbl}"{unlinked_attr}{corresp}>'
                    f"{''.join(fn_parts)}</note></item>"
                )
        out.append(
            '  <div type="notes">\n    <list type="footnotes">\n' + "\n".join(fn_xml_rows) + "\n    </list>\n  </div>"
        )

    out.append("</div>")
    return "\n      ".join(out)


def _render_tei_table(
    table_node: dict[str, Any],
    *,
    archive_id: str,
    global_seen_pages: set[int],
    local_surfaces: dict[int, str],
    emitted_ref_ids: dict[str, str],
    indent: str = "  ",
) -> str:
    tid = html.escape(str(table_node.get("table_id") or "tbl"))
    hrows = list(table_node.get("header_rows") or [])
    brows = list(table_node.get("body_rows") or [])
    total_rows = len(hrows) + len(brows)
    cols = max(1, int(table_node.get("column_count") or 1))

    def _tin(txt: str) -> str:
        return _resolve_tei_inline(
            txt,
            archive_id=archive_id,
            global_seen_pages=global_seen_pages,
            local_surfaces=local_surfaces,
            emitted_ref_ids=emitted_ref_ids,
        )

    spread_rend = (
        ' rend="horizontal-spread"'
        if (table_node.get("spread_layout") or {}).get("kind") == "horizontal_spread"
        else ""
    )
    parts: list[str] = [f'{indent}<table xml:id="{tid}" rows="{total_rows}" cols="{cols}"{spread_rend}>']
    if table_node.get("caption_tagged"):
        parts.append(f"{indent}  <head>{_tin(str(table_node['caption_tagged']))}</head>")
    elif table_node.get("caption"):
        parts.append(f"{indent}  <head>{html.escape(str(table_node['caption']))}</head>")

    for r in hrows:
        cells_xml: list[str] = []
        for c in r.get("cells") or []:
            cs = f' cols="{int(c["colspan"])}"' if int(c.get("colspan") or 1) > 1 else ""
            rs = f' rows="{int(c["rowspan"])}"' if int(c.get("rowspan") or 1) > 1 else ""
            cells_xml.append(f'<cell role="label"{cs}{rs}>{_tin(str(c.get("tagged_text") or ""))}</cell>')
        parts.append(f'{indent}  <row role="label">{"".join(cells_xml)}</row>')

    for r in brows:
        role_raw = str(r.get("role") or "data")
        tei_role = "label" if role_raw == "subheader" else "data"
        row_rend = f' rend="{html.escape(role_raw)}"' if role_raw not in {"data", "label"} else ""
        cells_xml = []
        for c in r.get("cells") or []:
            cs = f' cols="{int(c["colspan"])}"' if int(c.get("colspan") or 1) > 1 else ""
            rs = f' rows="{int(c["rowspan"])}"' if int(c.get("rowspan") or 1) > 1 else ""
            rend = ' rend="num"' if c.get("align") == "right" else ""
            cells_xml.append(f"<cell{rend}{cs}{rs}>{_tin(str(c.get('tagged_text') or ''))}</cell>")
        parts.append(f'{indent}  <row role="{tei_role}"{row_rend}>{"".join(cells_xml)}</row>')

    parts.append(f"{indent}</table>")
    return "\n".join(parts)

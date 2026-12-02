"""The reading copy as semantic HTML, shared by the one-page edition and the EPUB (D61).

One place decides the markup for a chapter: its label and title, paragraphs (the first words of a
chapter in small capitals), verse, quotations, tables, plates, side-notes, indexes, printed page
turns and notes. Each form adds only its own wrapper and stylesheet. `xhtml=True` writes the EPUB's
XML spelling; the one-page edition uses HTML.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from typing import Any

from akshara.compiler.index_tree import render_index_entry_html
from akshara.compiler.inline_markers import (
    EDITORIAL_NOTE_PREFIX_RE as _EDITORIAL_NOTE_PREFIX_RE,
)
from akshara.compiler.inline_markers import (
    ENDNOTE_TOKEN_RE as _ENDNOTE_RE,
)
from akshara.compiler.inline_markers import (
    FOLIO_TOKEN_RE as _FOLIO_RE,
)
from akshara.compiler.inline_markers import (
    NOTE_TOKEN_RE as _NOTE_RE,
)
from akshara.compiler.reading_edition import verse_inner_html, with_opening_small_caps
from akshara.compiler.toc_links import render_printed_toc_html, should_link_section_toc
from akshara.core.tags import split_tagged_lines

_TOKEN_RE = re.compile(r"(\[\[(?:NOTE|ENDNOTE|FOLIO|FNFOLIO):[^\]]*\]\]|</?(?:i|b|sc|scall|sup|sub|unclear)>|\n)")
_RTL_RUN_RE = re.compile(
    r"[\u0590-\u05FF\u0600-\u06FF\u0750-\u077F\uFB1D-\uFDFF\uFE70-\uFEFF]"
    r"(?:[\u0590-\u05FF\u0600-\u06FF\u0750-\u077F\uFB1D-\uFDFF\uFE70-\uFEFF\u0300-\u036F\s\-]*[\u0590-\u05FF\u0600-\u06FF\u0750-\u077F\uFB1D-\uFDFF\uFE70-\uFEFF])?"
)
_TAGS = {
    "i": ("<i>", "</i>"),
    "b": ("<b>", "</b>"),
    "sc": ('<span class="sc">', "</span>"),
    "scall": ('<span class="sca">', "</span>"),
    "sup": ("<sup>", "</sup>"),
    "sub": ("<sub>", "</sub>"),
    "unclear": ('<span class="unclear" title="Uncertain reading">', "</span>"),
}


def esc(text: str) -> str:
    return html.escape(text, quote=True)


def _esc_with_bidi(text: str) -> str:
    if not _RTL_RUN_RE.search(text):
        return esc(text)
    out: list[str] = []
    pos = 0
    for m in _RTL_RUN_RE.finditer(text):
        if m.start() > pos:
            out.append(esc(text[pos : m.start()]))
        out.append(f'<bdi dir="rtl">{esc(m.group(0))}</bdi>')
        pos = m.end()
    if pos < len(text):
        out.append(esc(text[pos:]))
    return "".join(out)


class Chapter:
    """Per-chapter state: note references in order, page marks already given an id."""

    def __init__(
        self,
        sec: dict[str, Any],
        *,
        xhtml: bool,
        emitted_page_nums: set[int] | None = None,
        folio_targets: dict[str, tuple[str, int]] | None = None,
        toc_folio_targets: dict[str, tuple[str, int]] | None = None,
        book_volume: int | None = None,
        build_index_href: Callable[[str, int], str] | None = None,
    ):
        self.sid = re.sub(r"[^a-z0-9-]", "", str(sec.get("slug") or "")) or "section"
        self.notes = {str(fn.get("note_id")): fn for fn in sec.get("footnotes") or []}
        self.refs: list[dict[str, Any]] = []
        self.fn_groups: list[dict[str, Any]] = []
        self.fn_index: dict[str, dict[str, Any]] = {}
        self.used: set[str] = set()
        self.xhtml = xhtml
        self.seen_pages: set[str] = set()
        self.emitted_page_nums: set[int] = emitted_page_nums if emitted_page_nums is not None else set()
        self.folio_targets = folio_targets
        self.toc_folio_targets = (
            (toc_folio_targets if toc_folio_targets is not None else folio_targets)
            if should_link_section_toc(sec)
            else None
        )
        self.book_volume = book_volume
        self.build_index_href = build_index_href
        # While a note's own text is rendered, a sub-note it cites is listed right after it (D71).
        self.sub_note_at: int | None = None

    def page_id_anchor(self, page_number: int | None) -> str:
        if not page_number or page_number <= 0 or page_number in self.emitted_page_nums:
            return ""
        self.emitted_page_nums.add(page_number)
        return f'<span id="page-{page_number}" class="pga"></span>'

    def page_mark(self, folio: str, *, between_blocks: bool, page_number: int | None = None) -> str:
        pid = f"{self.sid}-p{re.sub(r'[^A-Za-z0-9]', '', folio)}"
        id_attr = "" if pid in self.seen_pages else f' id="{pid}"'
        self.seen_pages.add(pid)
        anchor = self.page_id_anchor(page_number)
        cls = "pg pb" if between_blocks else "pg"
        if self.xhtml:
            return (
                f'{anchor}<span{id_attr} class="{cls}" epub:type="pagebreak" role="doc-pagebreak" '
                f'aria-label="{esc(folio)}" data-n="{esc(folio)}"></span>'
            )
        return f'{anchor}<span{id_attr} class="{cls}" data-n="{esc(folio)}" title="Page {esc(folio)} of the printed book"></span>'

    def inline(self, tagged: str) -> str:
        tagged = re.sub(
            r"<sc>([^<]*)</sc>",
            lambda m: (
                f"<scall>{m.group(1)}</scall>"
                if any(c.isalpha() for c in m.group(1)) and all(c.isupper() for c in m.group(1) if c.isalpha())
                else m.group(0)
            ),
            tagged,
        )
        out: list[str] = []
        stack: list[str] = []
        for part in _TOKEN_RE.split(tagged):
            if not part:
                continue
            if part == "\n":
                out.append("<br/>" if self.xhtml else "<br>")
                continue
            m = _NOTE_RE.fullmatch(part)
            if m:
                raw_nid = m.group(1)
                fn = self.notes.get(raw_nid)
                if fn is None:
                    continue
                self.used.add(raw_nid)
                n = len(self.refs) + 1
                ref_id = f"{self.sid}-r{n}"
                mark = html.unescape(m.group(3))
                grp = self.fn_index.get(raw_nid)
                if grp is None:
                    fn_idx = len(self.fn_groups) + 1
                    new_grp: dict[str, Any] = {"id": f"{self.sid}-n{fn_idx}", "mark": mark, "fn": fn, "backlinks": []}
                    grp = new_grp
                    self.fn_index[raw_nid] = grp
                    if self.sub_note_at is None:
                        self.fn_groups.append(grp)
                    else:
                        self.fn_groups.insert(self.sub_note_at, grp)
                        self.sub_note_at += 1
                grp["backlinks"].append(ref_id)
                ref = {"ref": ref_id, "id": grp["id"], "mark": mark, "fn": fn}
                self.refs.append(ref)
                epub = ' epub:type="noteref"' if self.xhtml else ""
                if stack and stack[-1] == "sup":
                    out.append("</sup>")
                out.append(
                    f'<a class="nref" id="{ref["ref"]}" href="#{ref["id"]}" role="doc-noteref"{epub}>{esc(ref["mark"])}</a>'
                )
                if stack and stack[-1] == "sup":
                    out.append("<sup>")
                continue
            m = _ENDNOTE_RE.fullmatch(part)
            if m:
                t_slug, eid, occ, raw_mark = m.group(1), m.group(2), m.group(3), html.unescape(m.group(4))
                ref_id = f"ref-{eid}-{occ}"
                href = f"{t_slug}.xhtml#{eid}" if self.xhtml else f"#{eid}"
                epub = ' epub:type="noteref"' if self.xhtml else ""
                if stack and stack[-1] == "sup":
                    out.append("</sup>")
                out.append(
                    f'<a class="nref" id="{esc(ref_id)}" href="{esc(href)}" role="doc-noteref"{epub}>{esc(raw_mark)}</a>'
                )
                if stack and stack[-1] == "sup":
                    out.append("<sup>")
                continue
            m = _FOLIO_RE.fullmatch(part)
            if m:
                pnum = int(m.group(2))
                if not m.group(1):
                    out.append(self.page_mark(m.group(3) or m.group(2), between_blocks=False, page_number=pnum))
                else:
                    anchor = self.page_id_anchor(pnum)
                    if anchor:
                        out.append(anchor)
                continue
            if part.startswith("<") and part.endswith(">"):
                tag = part[2:-1] if part.startswith("</") else part[1:-1]
                if tag in _TAGS:
                    if part.startswith("</"):
                        if tag in stack:
                            while stack:
                                t = stack.pop()
                                out.append(_TAGS[t][1])
                                if t == tag:
                                    break
                    else:
                        stack.append(tag)
                        out.append(_TAGS[tag][0])
                    continue
            out.append(_esc_with_bidi(html.unescape(part)))
        out.extend(_TAGS[t][1] for t in reversed(stack))
        return re.sub(r"<sup></sup>", "", "".join(out))


def _flat_lines(tagged: str) -> str:
    return re.sub(r"\s*\n\s*", " ", re.sub(r"-\s*\n\s*(?=\d)", "-", tagged))


def _table(ch: Chapter, node: dict[str, Any]) -> str:
    def row_html(row: dict[str, Any], tag: str) -> str:
        cls = f' class="{esc(str(row.get("role")))}"' if row.get("role") in ("total", "subtotal", "subheader") else ""
        cells = []
        for cell in row.get("cells") or []:
            attrs = ""
            if int(cell.get("colspan") or 1) > 1:
                attrs += f' colspan="{int(cell["colspan"])}"'
            if int(cell.get("rowspan") or 1) > 1:
                attrs += f' rowspan="{int(cell["rowspan"])}"'
            if cell.get("align") == "right":
                attrs += ' class="num"'
            cells.append(f"<{tag}{attrs}>{ch.inline(str(cell.get('tagged_text') or ''))}</{tag}>")
        return f"<tr{cls}>{''.join(cells)}</tr>"

    head = "".join(row_html(r, "th") for r in node.get("header_rows") or [])
    body = "".join(row_html(r, "td") for r in node.get("body_rows") or [])
    cap = ch.inline(str(node.get("caption_tagged") or node.get("caption") or ""))
    cols = int(node.get("column_count") or 1)
    size = "" if cols <= 5 else ' data-wide="1"' if cols <= 10 else ' data-wide="2"'
    spread = node.get("spread_layout") or {}
    spread_attr = (
        f' data-spread="horizontal" data-panels="{len(spread.get("panel_pages") or [])}"'
        if spread.get("kind") == "horizontal_spread"
        else ""
    )
    return (
        f'<div class="table-wrap"{size}{spread_attr} role="region" aria-label="Table" tabindex="0"><table>'
        + (f"<caption>{cap}</caption>" if cap else "")
        + (f"<thead>{head}</thead>" if head else "")
        + f"<tbody>{body}</tbody></table></div>"
    )


_EPUB_TYPES = {
    "frontmatter": ("frontmatter", ""),
    "preface": ("preface", "doc-preface"),
    "introduction": ("introduction", "doc-introduction"),
    "appendix": ("appendix", "doc-appendix"),
    "index": ("index", "doc-index"),
    "backmatter": ("backmatter", ""),
}


def _chapter_open_html(ch: Chapter, sec: dict[str, Any], *, xhtml: bool) -> tuple[str, list[str]]:
    is_title_leaf = bool(sec.get("is_title_leaf_frontmatter"))
    label = str(sec.get("display_label") or "")
    title = (
        str(sec.get("nav_title") or "Original Title Leaf")
        if is_title_leaf
        else str(sec.get("display_title") or sec.get("title") or "")
    )
    etype, role = _EPUB_TYPES.get(str(sec.get("kind") or ""), ("chapter", "doc-chapter"))
    epub_attrs = f' epub:type="{etype}"' + (f' role="{role}"' if role else "") if xhtml else ""
    sec_cls = "chapter"
    if is_title_leaf:
        sec_cls += " frontmatter-monument"
    if sec.get("is_glossary"):
        sec_cls += " glossary-section"
    if is_title_leaf:
        return title, [f'<section class="{sec_cls}" id="{ch.sid}" aria-label="{esc(title)}"{epub_attrs}>']
    title_html = ch.inline(str(sec["title_tagged"])) if sec.get("title_tagged") else esc(title)
    hr = '<hr class="orn"/>' if xhtml else '<hr class="orn">'
    out = [f'<section class="{sec_cls}" id="{ch.sid}" aria-labelledby="{ch.sid}-h"{epub_attrs}>', "<header>"]
    if label:
        out.append(f'<p class="label">{esc(label)}</p>')
    out.append(f'<h2 id="{ch.sid}-h">{title_html}</h2></header>')
    out.append(hr)
    return title, out


def _render_non_index_node_html(
    ch: Chapter,
    node: dict[str, Any],
    *,
    marks: str,
    side: str,
    en_id_attr: str,
    en_back: str,
    indent: float,
    figure_src: Callable[[str], str | None],
    default_href: Callable[[str, int], str],
) -> str | None:
    kind = node.get("kind")
    tagged = str(node.get("tagged_text") or "")
    if kind == "heading":
        return f"{side}<h3{en_id_attr}>{marks}{ch.inline(tagged)}{en_back}</h3>"
    if node.get("glossary_entry"):
        return f'{side}<p{en_id_attr} class="glossary-entry">{marks}{ch.inline(tagged)}{en_back}</p>'
    if kind in ("paragraph", "imprint"):
        cls = ' class="first"' if node.get("opening") else ' class="imprint"' if kind == "imprint" else ""
        text = with_opening_small_caps(tagged) if node.get("opening") else tagged
        return f"{side}<p{en_id_attr}{cls}>{marks}{ch.inline(text)}{en_back}</p>"
    if kind == "blockquote" or (kind == "epigraph" and node.get("prose")):
        joined = " ".join(ln.strip() for ln in tagged.split("\n") if ln.strip())
        cls_epi = ' class="epi"' if kind == "epigraph" else ""
        return f"{side}<blockquote{en_id_attr}{cls_epi}><p>{marks}{ch.inline(joined)}{en_back}</p></blockquote>"
    if kind in ("verse", "epigraph"):
        lines = [ln for ln in split_tagged_lines(tagged) if ln.strip()]
        body = verse_inner_html(
            [ch.inline(ln) for ln in lines],
            stanza_label=node.get("stanza_label"),
            xhtml=ch.xhtml,
            label_class="sn",
            line_class="l",
        )
        style = f' style="--vi:{indent:.1f}ch"' if indent and not ch.xhtml else ""
        return f'{side}<p class="stanza"{style}>{marks}{body}</p>'
    if kind == "figure":
        src = figure_src(str(node["image_src"])) if node.get("image_src") else None
        cap = ch.inline(str(node.get("caption_tagged") or ""))
        if src:
            img = f'<img src="{esc(src)}" alt="{esc(str(node.get("alt_text") or ""))}"'
            img += "/>" if ch.xhtml else ' loading="lazy">'
            return f"{side}<figure>{marks}{img}" + (f"<figcaption>{cap}</figcaption>" if cap else "") + "</figure>"
        cap_html = f' <span class="cap">{cap}</span>' if cap else ""
        return f'{side}<p class="missing">{marks}{esc(str(node.get("placeholder_label") or ""))}{cap_html}</p>'
    if kind == "table":
        return f"{marks}{side}{_table(ch, node)}"
    if kind == "list_item":
        return f'{side}<p class="li">{marks}{ch.inline(tagged)}</p>'
    if kind == "toc_entry":
        toc_row = render_printed_toc_html(
            tagged,
            inline_fn=ch.inline,
            folio_targets=ch.toc_folio_targets,
            build_href=default_href,
            prefix_html=marks,
            xhtml=ch.xhtml,
        )
        return f"{side}{toc_row}"
    if kind == "missing_page_banner":
        pnum = int(node["page_number"]) if node.get("page_number") else None
        pga = ch.page_id_anchor(pnum)
        return f'{side}<p class="missing">{pga}{marks}{esc(str(node.get("message") or "A page here could not be read."))}</p>'
    if tagged or side or marks:
        return f"{side}<p>{marks}{ch.inline(tagged)}</p>"
    return None


def chapter_html(
    sec: dict[str, Any],
    *,
    xhtml: bool,
    figure_src: Callable[[str], str | None],
    emitted_page_nums: set[int] | None = None,
    folio_targets: dict[str, tuple[str, int]] | None = None,
    toc_folio_targets: dict[str, tuple[str, int]] | None = None,
    book_volume: int | None = None,
    build_index_href: Callable[[str, int], str] | None = None,
) -> tuple[str, str, str]:
    """One section as an HTML <section>. Returns (id, display title, html)."""
    ch = Chapter(
        sec,
        xhtml=xhtml,
        emitted_page_nums=emitted_page_nums,
        folio_targets=folio_targets,
        toc_folio_targets=toc_folio_targets if should_link_section_toc(sec) else None,
        book_volume=book_volume,
        build_index_href=build_index_href,
    )
    title, out = _chapter_open_html(ch, sec, xhtml=xhtml)
    sec_anchor_idx = len(out)
    indent = float(sec.get("verse_indent_ch") or 0)
    pending = ""
    index_open = False
    sec_slug = str(sec.get("slug") or "")
    default_href = ch.build_index_href or (
        (lambda t_slug, pnum: f"#page-{pnum}" if t_slug == sec_slug else f"{t_slug}.xhtml#page-{pnum}")
        if xhtml
        else (lambda _slug, pnum: f"#page-{pnum}")
    )

    for node in sec.get("nodes") or []:
        if node.get("hoisted_to_title"):
            continue
        kind = node.get("kind")
        tagged = str(node.get("tagged_text") or "")
        is_idx_alpha = (
            kind == "heading"
            and sec.get("kind") == "index"
            and len(re.sub(r"<[^>]+>|\[\[[^\]]*\]\]", "", tagged).strip(" .—–-")) <= 4
        )
        if kind not in ("index_entry", "page_anchor") and not is_idx_alpha and index_open:
            out.append("</ul>")
            index_open = False
        if kind == "page_anchor":
            folio = str(node.get("printed_folio") or node.get("page_number") or "")
            pnum = int(node["page_number"]) if node.get("page_number") else None
            pending += ch.page_mark(folio, between_blocks=True, page_number=pnum)
            continue
        marks, pending = pending, ""
        side = "".join(
            f'<aside class="side" role="note">{ch.inline(str(m.get("tagged_text") or ""))}</aside>'
            for m in node.get("margin_notes") or []
        )
        eid = str(node.get("endnote_id") or "")
        en_id_attr = f' id="{esc(eid)}"' if eid else ""
        en_back = ""
        if eid and node.get("endnote_backlinks"):
            ref0 = str(node["endnote_backlinks"][0])
            src_slug = str(node.get("endnote_source_slug") or "")
            bhref = f"{src_slug}.xhtml#{ref0}" if (xhtml and src_slug) else f"#{ref0}"
            en_back = f' <a class="en-back" href="{esc(bhref)}" role="doc-backlink" aria-label="Back to text">↩</a>'
        if is_idx_alpha:
            if not index_open:
                out.append('<ul class="index">')
                index_open = True
            out.append(f'<li class="index-alpha">{side}{marks}{ch.inline(tagged)}</li>')
        elif kind == "index_entry":
            if not index_open:
                out.append('<ul class="index">')
                index_open = True
            out.append(
                render_index_entry_html(
                    node,
                    inline_fn=ch.inline,
                    folio_targets=ch.folio_targets,
                    build_href=ch.build_index_href,
                    book_volume=ch.book_volume,
                    web_block=False,
                    prefix_html=f"{side}{marks}",
                )
            )
        else:
            rendered = _render_non_index_node_html(
                ch,
                node,
                marks=marks,
                side=side,
                en_id_attr=en_id_attr,
                en_back=en_back,
                indent=indent,
                figure_src=figure_src,
                default_href=default_href,
            )
            if rendered is not None:
                out.append(rendered)
    if index_open:
        out.append("</ul>")
    if pending:
        out.append(pending)

    sec_start = int(sec.get("start_page") or 0)
    if sec_start > 0 and sec_start not in ch.emitted_page_nums:
        out.insert(sec_anchor_idx, ch.page_id_anchor(sec_start))

    if ch.refs or len(ch.used) < len(ch.notes):
        out.append(_notes_html(ch, figure_src=figure_src))
    out.append("</section>")
    return ch.sid, title, "\n".join(out)


def _render_fn_children_html(
    ch: Chapter, fn: dict[str, Any], figure_src: Callable[[str], str | None]
) -> tuple[str, str]:
    """Render optional footnote `margin_notes` and child `nodes` (D1) for EPUB 3 and One-Page HTML."""
    side_parts = [
        f'<p class="fn-side">{ch.inline(str(m.get("tagged_text") or ""))}</p>'
        for m in fn.get("margin_notes") or []
        if str(m.get("tagged_text") or "").strip()
    ]
    child_parts: list[str] = []
    for cnode in fn.get("nodes") or []:
        ckind = cnode.get("kind")
        ctagged = str(cnode.get("tagged_text") or "")
        if ckind == "table":
            child_parts.append(_table(ch, cnode))
        elif ckind == "figure":
            src = figure_src(str(cnode["image_src"])) if cnode.get("image_src") else None
            cap = ch.inline(str(cnode.get("caption_tagged") or ""))
            if src:
                img = f'<img src="{esc(src)}" alt="{esc(str(cnode.get("alt_text") or ""))}"'
                img += "/>" if ch.xhtml else ' loading="lazy">'
                child_parts.append(
                    f'<figure class="fn-fig">{img}' + (f"<figcaption>{cap}</figcaption>" if cap else "") + "</figure>"
                )
            else:
                cap_html = f' <span class="cap">{cap}</span>' if cap else ""
                child_parts.append(f'<p class="missing">{esc(str(cnode.get("placeholder_label") or ""))}{cap_html}</p>')
        elif ckind == "heading":
            child_parts.append(f'<p class="fn-head">{ch.inline(ctagged)}</p>')
        elif ckind == "verse":
            vlines = [ln for ln in split_tagged_lines(ctagged) if ln.strip()]
            vbody = verse_inner_html(
                [ch.inline(ln) for ln in vlines],
                stanza_label=cnode.get("stanza_label"),
                xhtml=ch.xhtml,
                label_class="sn",
                line_class="l",
            )
            child_parts.append(f'<p class="stanza fn-stanza">{vbody}</p>')
        elif ckind == "blockquote":
            joined = " ".join(ln.strip() for ln in ctagged.split("\n") if ln.strip())
            child_parts.append(f'<blockquote class="fn-quote"><p>{ch.inline(joined)}</p></blockquote>')
        elif ckind == "list_item":
            child_parts.append(f'<p class="li">{ch.inline(ctagged)}</p>')
        elif ctagged.strip():
            child_parts.append(f'<p class="fn-p">{ch.inline(ctagged)}</p>')
    return "".join(side_parts), "".join(child_parts)


def _notes_html(ch: Chapter, *, figure_src: Callable[[str], str | None]) -> str:
    items = []
    # A note's own text may cite a sub-note (D71); rendering it inserts that group right after the note, so
    # this loop reaches it next, and the unlinked list is read only after every note body has been rendered.
    idx = 0
    while idx < len(ch.fn_groups):
        grp = ch.fn_groups[idx]
        idx += 1
        ch.sub_note_at = idx
        body = ch.inline(str(grp["fn"].get("tagged_text") or ""))
        side_html, children_html = _render_fn_children_html(ch, grp["fn"], figure_src)
        ch.sub_note_at = None
        backs = grp["backlinks"]
        if len(backs) == 1:
            back = f'<a href="#{backs[0]}" role="doc-backlink" aria-label="Back to the text">↑</a>'
        else:
            back = " ".join(
                f'<a href="#{rid}" role="doc-backlink" aria-label="Back to reference {b_i}">↑{b_i}</a>'
                for b_i, rid in enumerate(backs, start=1)
            )
        lead_inner = f'<span class="nm">{esc(grp["mark"])}</span> ' + (f"{body} {back}" if body else back)
        if ch.xhtml:
            items.append(
                f'<aside id="{grp["id"]}" epub:type="footnote" role="doc-footnote">'
                f"{side_html}<p>{lead_inner}</p>{children_html}</aside>"
            )
        elif side_html or children_html:
            items.append(f'<li id="{grp["id"]}">{side_html}<p class="fn-lead">{lead_inner}</p>{children_html}</li>')
        else:
            items.append(f'<li id="{grp["id"]}">{lead_inner}</li>')
    for fn in [fn for nid, fn in ch.notes.items() if nid not in ch.used]:
        raw_lbl = str(fn.get("label") or "").strip()
        raw_body = str(fn.get("tagged_text") or "")
        plain_body = re.sub(r"<[^>]+>|\[\[[^\]]*\]\]", "", raw_body).lstrip()
        body = ch.inline(raw_body)
        side_html, children_html = _render_fn_children_html(ch, fn, figure_src)
        if fn.get("is_unlinked"):
            # Said in the same words as the web reader and the Markdown, so a reader knows no mark points here.
            fol = esc(str(fn.get("printed_folio") or fn.get("page_number") or ""))
            lbl_prefix = f"{esc(raw_lbl)} " if raw_lbl and raw_lbl not in {"Unmarked", "Note"} else ""
            mark = f"{lbl_prefix}[Unlinked note, p. {fol}]" if fol else f"{lbl_prefix}[Unlinked note]"
            prefix_html = f'<span class="nm">{mark}</span> '
        elif raw_lbl.lower() == "note" and _EDITORIAL_NOTE_PREFIX_RE.match(plain_body):
            prefix_html = ""
        else:
            lbl_disp = esc(raw_lbl) if raw_lbl.startswith("[") else f"{esc(raw_lbl or 'Note')}."
            prefix_html = f'<span class="nm">{lbl_disp}</span> '
        if ch.xhtml:
            items.append(
                f'<aside class="loose" role="doc-footnote">{side_html}<p>{prefix_html}{body}</p>{children_html}</aside>'
            )
        elif side_html or children_html:
            items.append(f'<li>{side_html}<p class="fn-lead">{prefix_html}{body}</p>{children_html}</li>')
        else:
            items.append(f"<li>{prefix_html}{body}</li>")
    if ch.xhtml:
        return '<section class="notes" role="doc-endnotes" aria-label="Notes">' + "".join(items) + "</section>"
    return '<aside class="notes" aria-label="Notes"><ol>' + "".join(items) + "</ol></aside>"


def runs_html(paragraph: list[tuple[str, str | None]]) -> str:
    """A front-page paragraph (text runs with optional links) as HTML."""
    return "".join(f'<a href="{esc(url)}">{esc(text)}</a>' if url else esc(text) for text, url in paragraph)

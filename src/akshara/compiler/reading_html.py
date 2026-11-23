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

from akshara.compiler.reading_edition import with_opening_small_caps

_TOKEN_RE = re.compile(r"(\[\[(?:NOTE|FOLIO|FNFOLIO):[^\]]*\]\]|</?(?:i|b|sc|scall|sup|sub|unclear)>|\n)")
_NOTE_RE = re.compile(r"\[\[NOTE:([^:\]]+):(\d+):([^\]]*)\]\]")
_FOLIO_RE = re.compile(r"\[\[(FN)?FOLIO:(\d+):([^\]]*)\]\]")
_TAGS = {
    "i": ("<i>", "</i>"),
    "b": ("<i>", "</i>"),
    "sc": ('<span class="sc">', "</span>"),
    "scall": ('<span class="sca">', "</span>"),
    "sup": ("<sup>", "</sup>"),
    "sub": ("<sub>", "</sub>"),
    "unclear": ('<span class="unclear" title="Uncertain reading">', "</span>"),
}


def esc(text: str) -> str:
    return html.escape(text, quote=True)


class Chapter:
    """Per-chapter state: note references in order, page marks already given an id."""

    def __init__(self, sec: dict[str, Any], *, xhtml: bool):
        self.sid = re.sub(r"[^a-z0-9-]", "", str(sec.get("slug") or "")) or "section"
        self.notes = {str(fn.get("note_id")): fn for fn in sec.get("footnotes") or []}
        self.refs: list[dict[str, Any]] = []
        self.used: set[str] = set()
        self.xhtml = xhtml
        self.seen_pages: set[str] = set()

    def page_mark(self, folio: str, *, between_blocks: bool) -> str:
        pid = f"{self.sid}-p{re.sub(r'[^A-Za-z0-9]', '', folio)}"
        id_attr = "" if pid in self.seen_pages else f' id="{pid}"'
        self.seen_pages.add(pid)
        cls = "pg pb" if between_blocks else "pg"
        if self.xhtml:
            return (
                f'<span{id_attr} class="{cls}" epub:type="pagebreak" role="doc-pagebreak" '
                f'aria-label="{esc(folio)}" data-n="{esc(folio)}"></span>'
            )
        return (
            f'<span{id_attr} class="{cls}" data-n="{esc(folio)}" title="Page {esc(folio)} of the printed book"></span>'
        )

    def inline(self, tagged: str) -> str:
        tagged = re.sub(
            r"<sc>([^<]*)</sc>",
            lambda m: f"<scall>{m.group(1)}</scall>" if m.group(1).upper() == m.group(1) else m.group(0),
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
                fn = self.notes.get(m.group(1))
                if fn is None:
                    continue
                self.used.add(m.group(1))
                n = len(self.refs) + 1
                ref = {"ref": f"{self.sid}-r{n}", "id": f"{self.sid}-n{n}", "mark": html.unescape(m.group(3)), "fn": fn}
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
            m = _FOLIO_RE.fullmatch(part)
            if m:
                if not m.group(1):
                    out.append(self.page_mark(m.group(3), between_blocks=False))
                continue
            if part.startswith("<"):
                tag = part.strip("</>")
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
            out.append(esc(html.unescape(part)))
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
    return (
        f'<div class="table-wrap"{size} role="region" aria-label="Table" tabindex="0"><table>'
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


def chapter_html(sec: dict[str, Any], *, xhtml: bool, figure_src: Callable[[str], str | None]) -> tuple[str, str, str]:
    """One section as an HTML <section>. Returns (id, display title, html).

    `figure_src` maps a plate's `image_src` to the address this form uses for it (None: not available).
    """
    ch = Chapter(sec, xhtml=xhtml)
    label = str(sec.get("display_label") or "")
    title = str(sec.get("display_title") or sec.get("title") or "")
    hr = "<hr/>" if xhtml else "<hr>"
    etype, role = _EPUB_TYPES.get(str(sec.get("kind") or ""), ("chapter", "doc-chapter"))
    epub_attrs = f' epub:type="{etype}"' + (f' role="{role}"' if role else "") if xhtml else ""
    out = [f'<section class="chapter" id="{ch.sid}" aria-labelledby="{ch.sid}-h"{epub_attrs}>', "<header>"]
    if label:
        out.append(f'<p class="label">{esc(label)}</p>')
    out.append(f'<h2 id="{ch.sid}-h">{esc(title)}</h2></header>')
    out.append(hr.replace("<hr", '<hr class="orn"'))
    indent = float(sec.get("verse_indent_ch") or 0)
    pending = ""
    index_open = False

    for node in sec.get("nodes") or []:
        kind = node.get("kind")
        if kind != "index_entry" and index_open:
            out.append("</ul>")
            index_open = False
        if kind == "page_anchor":
            pending += ch.page_mark(str(node.get("printed_folio") or ""), between_blocks=True)
            continue
        marks, pending = pending, ""
        side = "".join(
            f'<aside class="side" role="note">{ch.inline(str(m.get("tagged_text") or ""))}</aside>'
            for m in node.get("margin_notes") or []
        )
        tagged = str(node.get("tagged_text") or "")
        if kind == "heading":
            out.append(f"{side}<h3>{marks}{ch.inline(tagged)}</h3>")
        elif kind in ("paragraph", "imprint"):
            cls = ' class="first"' if node.get("opening") else ' class="imprint"' if kind == "imprint" else ""
            text = with_opening_small_caps(tagged) if node.get("opening") else tagged
            out.append(f"{side}<p{cls}>{marks}{ch.inline(text)}</p>")
        elif kind == "blockquote" or (kind == "epigraph" and node.get("prose")):
            joined = " ".join(ln.strip() for ln in tagged.split("\n") if ln.strip())
            cls = ' class="epi"' if kind == "epigraph" else ""
            out.append(f"{side}<blockquote{cls}><p>{marks}{ch.inline(joined)}</p></blockquote>")
        elif kind in ("verse", "epigraph"):
            lines = [ln for ln in tagged.split("\n") if ln.strip()]
            label_html = f'<span class="sn">{esc(str(node["stanza_label"]))}</span>' if node.get("stanza_label") else ""
            body = "".join(f'<span class="l">{ch.inline(ln)}</span>' for ln in lines)
            style = f' style="--vi:{indent:.1f}ch"' if indent and not xhtml else ""
            out.append(f'{side}<p class="stanza"{style}>{marks}{label_html}{body}</p>')
        elif kind == "figure":
            src = figure_src(str(node["image_src"])) if node.get("image_src") else None
            cap = ch.inline(str(node.get("caption_tagged") or ""))
            if src:
                img = f'<img src="{esc(src)}" alt="{esc(str(node.get("alt_text") or ""))}"'
                img += "/>" if xhtml else ' loading="lazy">'
                out.append(f"<figure>{marks}{img}" + (f"<figcaption>{cap}</figcaption>" if cap else "") + "</figure>")
            else:
                out.append(f'<p class="missing">{marks}{esc(str(node.get("placeholder_label") or ""))}</p>')
        elif kind == "table":
            out.append(f"{marks}{side}{_table(ch, node)}")
        elif kind == "list_item":
            out.append(f'{side}<p class="li">{marks}{ch.inline(tagged)}</p>')
        elif kind == "toc_entry":
            out.append(f'<p class="toc">{marks}{ch.inline(_flat_lines(tagged))}</p>')
        elif kind == "index_entry":
            if not index_open:
                out.append('<ul class="index">')
                index_open = True
            out.append(f"<li>{marks}{ch.inline(_flat_lines(tagged))}</li>")
        elif kind == "missing_page_banner":
            out.append(f'<p class="missing">{esc(str(node.get("message") or "A page here could not be read."))}</p>')
        elif tagged:
            out.append(f"{side}<p>{marks}{ch.inline(tagged)}</p>")
    if index_open:
        out.append("</ul>")

    unused = [fn for nid, fn in ch.notes.items() if nid not in ch.used]
    if ch.refs or unused:
        out.append(_notes_html(ch, unused))
    out.append("</section>")
    return ch.sid, title, "\n".join(out)


def _notes_html(ch: Chapter, unused: list[dict[str, Any]]) -> str:
    items = []
    for r in ch.refs:
        body = Chapter({"slug": ch.sid}, xhtml=ch.xhtml).inline(str(r["fn"].get("tagged_text") or ""))
        back = f'<a href="#{r["ref"]}" role="doc-backlink" aria-label="Back to the text">↩</a>'
        if ch.xhtml:
            items.append(
                f'<aside id="{r["id"]}" epub:type="footnote" role="doc-footnote">'
                f'<p><span class="nm">{esc(r["mark"])}</span> {body} {back}</p></aside>'
            )
        else:
            items.append(f'<li id="{r["id"]}"><span class="nm">{esc(r["mark"])}</span> {body} {back}</li>')
    for fn in unused:
        body = Chapter({"slug": ch.sid}, xhtml=ch.xhtml).inline(str(fn.get("tagged_text") or ""))
        # Said in the same words as the web reader and the Markdown, so a reader knows no mark points here.
        fol = esc(str(fn.get("printed_folio") or fn.get("page_number") or ""))
        mark = esc(str(fn.get("label") or "")) + (f" [Unlinked note, p. {fol}]" if fol else " [Unlinked note]")
        items.append(
            # No mark in the text points here, so it stays in the reading order (a pop-up type would hide it).
            f'<aside class="loose" role="doc-footnote"><p><span class="nm">{mark}</span> {body}</p></aside>'
            if ch.xhtml
            else f'<li><span class="nm">{mark}</span> {body}</li>'
        )
    if ch.xhtml:
        return '<section class="notes" role="doc-endnotes" aria-label="Notes">' + "".join(items) + "</section>"
    return '<aside class="notes" aria-label="Notes"><ol>' + "".join(items) + "</ol></aside>"


def runs_html(paragraph: list[tuple[str, str | None]]) -> str:
    """A front-page paragraph (text runs with optional links) as HTML."""
    return "".join(f'<a href="{esc(url)}">{esc(text)}</a>' if url else esc(text) for text, url in paragraph)

"""The print edition: the reading copy set by Typst as a 6 × 9 inch book (D61).

Typst, not a browser, so the book gets paragraph-at-a-time line breaking with hyphenation, footnotes
at the foot of their page, running heads, mirrored margins, true small capitals and old-style figures,
fonts embedded as TrueType, and a tagged (accessible) PDF. The `.typ` source is kept beside the PDF so
anyone can see how a page was made. Rules: `design_directions/.../MANUAL.md`.
"""

from __future__ import annotations

import html
import re
import shutil
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat

from akshara.compiler.house_type import house_font_dir
from akshara.compiler.index_links import collect_folio_targets, infer_book_volume, linkify_index_folios_tagged
from akshara.compiler.reading_edition import with_opening_small_caps

_TOKEN_RE = re.compile(r"(\[\[(?:NOTE|FOLIO|FNFOLIO|IDXLINK):[^\]]*\]\]|</?(?:i|b|sc|scall|sup|sub|unclear)>|\n)")
_NOTE_RE = re.compile(r"\[\[NOTE:([^:\]]+):(\d+):([^\]]*)\]\]")
_FOLIO_RE = re.compile(r"\[\[(FN)?FOLIO:(\d+):([^\]]*)\]\]")
_IDXLINK_RE = re.compile(r"\[\[IDXLINK:(\d+):([^\]]*)\]\]")
_TYPST_PAGE_LINK_RE = re.compile(r"#link\(<page-(\d+)>\)\[([^\]]*)\]")
_EDITORIAL_NOTE_PREFIX_RE = re.compile(r"^\s*(?:notes?\b|n\.?\s*b\.?\b)", re.IGNORECASE)
# Brackets too: "#h(1em)(" would otherwise read as a second call.
_SPECIAL = set("\\#*_`$<>@[]~/-+='\".:(){};")
_OPEN = {
    "i": '#text(style: "italic")[',
    "b": '#text(weight: "bold")[',
    "sc": "#smallcaps[",
    "scall": "#smallcaps(all: true)[",
    "sup": "#super[",
    "sub": "#sub[",
    "unclear": "#unclear[",
}


def esc(text: str) -> str:
    """Text for Typst markup: every character Typst could read as markup is escaped."""
    return "".join("\\" + c if c in _SPECIAL else c for c in text)


def str_lit(text: str) -> str:
    """Text for a Typst string literal."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


class _Notes:
    """A section's footnotes, set at the foot of the page with the printer's own mark."""

    def __init__(self, footnotes: list[dict[str, Any]]):
        self.by_id = {str(fn.get("note_id")): fn for fn in footnotes}
        self.used: set[str] = set()
        self.emitted_on_page: set[str] = set()

    def reset_page(self) -> None:
        self.emitted_on_page.clear()

    def unused(self) -> list[dict[str, Any]]:
        return [fn for nid, fn in self.by_id.items() if nid not in self.used]


def _emit_pg_anchor(pnum: int | None, emitted_page_labels: set[int] | None) -> str:
    if emitted_page_labels is None or not pnum or pnum <= 0 or pnum in emitted_page_labels:
        return ""
    emitted_page_labels.add(pnum)
    return f"#pg-anchor({pnum})"


def inline(
    tagged: str,
    notes: _Notes | None = None,
    *,
    emitted_page_labels: set[int] | None = None,
) -> str:
    """Tagged text (the BookAST's six tags and its NOTE/FOLIO/IDXLINK tokens) as Typst markup."""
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
            out.append("#linebreak()")
            continue
        m = _IDXLINK_RE.fullmatch(part)
        if m:
            tok_txt = esc(re.sub(r"\.{3}", "…", html.unescape(m.group(2))))
            out.append(f"#link(<page-{int(m.group(1))}>)[{tok_txt}]")
            continue
        m = _NOTE_RE.fullmatch(part)
        if m:
            nid = m.group(1)
            fn = notes.by_id.get(nid) if notes else None
            if fn is None:
                continue
            notes.used.add(nid)
            mark = esc(html.unescape(m.group(3) or str(fn.get("label") or "")))
            if nid in notes.emitted_on_page:
                # Same note cited again on the same printed page: keep the callout mark without duplicating the entry.
                out.append(mark if stack and stack[-1] == "sup" else f"#super[{mark}]")
                continue
            notes.emitted_on_page.add(nid)
            # Never emit global <page-N> labels inside a footnote body (footnotes may repeat on later pages).
            body = inline(str(fn.get("tagged_text") or ""), notes, emitted_page_labels=None)
            # A footnote never sits inside a superscript: Typst sets its own mark.
            closing_sup = "]" if stack and stack[-1] == "sup" else ""
            reopen = "#super[" if closing_sup else ""
            out.append(f"{closing_sup}#footnote(numbering: _ => [{mark}])[#h(0.3em){body}]{reopen}")
            continue
        m = _FOLIO_RE.fullmatch(part)
        if m:
            if not m.group(1):
                if notes is not None:
                    notes.reset_page()
                pga = _emit_pg_anchor(int(m.group(2)), emitted_page_labels)
                out.append(f"{pga}#pm({str_lit(m.group(3) or m.group(2))})")
            continue
        if part.startswith("<") and part.endswith(">"):
            tag = part[2:-1] if part.startswith("</") else part[1:-1]
            if tag in _OPEN:
                if part.startswith("</"):
                    if tag in stack:
                        while stack:
                            out.append("]")
                            if stack.pop() == tag:
                                break
                else:
                    stack.append(tag)
                    out.append(_OPEN[tag])
                continue
        out.append(esc(re.sub(r"\.{3}", "…", html.unescape(part))))
    out.extend("]" for _ in stack)
    return re.sub(r"#super\[\]", "", "".join(out))


def _short_runhead(text: str, max_len: int = 56) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    if len(clean) <= max_len:
        return clean
    cut = clean[: max_len - 1].rsplit(" ", 1)[0].rstrip(".,;:—–-")
    return (cut or clean[: max_len - 1]) + "…"


def _runs(paragraph: list[tuple[str, str | None]]) -> str:
    return "".join(f"#link({str_lit(url)})[{esc(text)}]" if url else esc(text) for text, url in paragraph)


def _table_cells(
    rows: list[dict[str, Any]],
    cols: int,
    notes: _Notes,
    taken: dict[tuple[int, int], bool],
    row0: int,
    *,
    emitted_page_labels: set[int] | None = None,
) -> list[str]:
    """Typst cells for these rows, with each span trimmed to the columns that exist.

    `taken` records grid places already filled by cells spanning down from earlier rows.
    """
    cells: list[str] = []
    for r_off, row in enumerate(rows):
        r = row0 + r_off
        c = 0
        total = str(row.get("role") or "") in ("total", "subtotal")
        for cell in row.get("cells") or []:
            while c < cols and taken.get((r, c)):
                c += 1
            if c >= cols:
                break
            free = 0
            while c + free < cols and not taken.get((r, c + free)):
                free += 1
            colspan = max(1, min(int(cell.get("colspan") or 1), free))
            rowspan = max(1, min(int(cell.get("rowspan") or 1), len(rows) - r_off))
            for dr in range(rowspan):
                for dc in range(colspan):
                    taken[(r + dr, c + dc)] = True
            body = inline(str(cell.get("tagged_text") or ""), notes, emitted_page_labels=emitted_page_labels)
            if total and body:
                body = f'#text(style: "italic")[{body}]'
            align = {"right": "right", "center": "center"}.get(str(cell.get("align") or ""), "left")
            span = (f", colspan: {colspan}" if colspan > 1 else "") + (f", rowspan: {rowspan}" if rowspan > 1 else "")
            cells.append(f"table.cell(x: {c}, y: {r}, align: {align}{span})[{body}]")
            c += colspan
    return cells


def _effective_table_cols(declared: int, head_rows: list[dict[str, Any]], body_rows: list[dict[str, Any]]) -> int:
    width = max(1, declared)
    for band in (head_rows, body_rows):
        taken: dict[tuple[int, int], bool] = {}
        for r_off, row in enumerate(band):
            cells = row.get("cells") or []
            c = 0
            for c_idx, cell in enumerate(cells):
                while taken.get((r_off, c)):
                    c += 1
                span = 1 if c_idx == len(cells) - 1 else max(1, int(cell.get("colspan") or 1))
                rowspan = max(1, min(int(cell.get("rowspan") or 1), len(band) - r_off))
                for dr in range(rowspan):
                    for dc in range(span):
                        taken[(r_off + dr, c + dc)] = True
                width = max(width, c + span)
                c += span
    return width


def _align_headers_to_body(head_rows: list[dict[str, Any]], body: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Headings over numeric body columns sit right, tracking 2D logical columns."""
    col_aligns: dict[int, list[str]] = {}
    taken_b: dict[tuple[int, int], bool] = {}
    for r_off, row in enumerate(body):
        c = 0
        for cell in row.get("cells") or []:
            while taken_b.get((r_off, c)):
                c += 1
            colspan = max(1, int(cell.get("colspan") or 1))
            rowspan = max(1, min(int(cell.get("rowspan") or 1), len(body) - r_off))
            for dr in range(rowspan):
                for dc in range(colspan):
                    taken_b[(r_off + dr, c + dc)] = True
            if colspan == 1:
                col_aligns.setdefault(c, []).append(str(cell.get("align") or ""))
            c += colspan
    right_cols = {
        c for c, aligns in col_aligns.items() if aligns and sum(a == "right" for a in aligns) > len(aligns) / 2
    }
    out_rows: list[dict[str, Any]] = []
    taken_h: dict[tuple[int, int], bool] = {}
    for r_off, row in enumerate(head_rows):
        c = 0
        new_cells: list[dict[str, Any]] = []
        for cell in row.get("cells") or []:
            while taken_h.get((r_off, c)):
                c += 1
            colspan = max(1, int(cell.get("colspan") or 1))
            rowspan = max(1, min(int(cell.get("rowspan") or 1), len(head_rows) - r_off))
            for dr in range(rowspan):
                for dc in range(colspan):
                    taken_h[(r_off + dr, c + dc)] = True
            new_cells.append({**cell, "align": "right"} if colspan == 1 and c in right_cols else cell)
            c += colspan
        out_rows.append({**row, "cells": new_cells})
    return out_rows


def _flat_lines(tagged: str) -> str:
    """Printed line breaks inside an index or contents entry, joined: "294-\n304" reads "294-304"."""
    return re.sub(r"\s*\n\s*", " ", re.sub(r"-\s*\n\s*(?=\d)", "-", tagged))


def _table(node: dict[str, Any], notes: _Notes, *, emitted_page_labels: set[int] | None = None) -> str:
    """A table in the booktabs manner: rules above, below the header and below, no grid; wide ones turn."""
    raw_heads = list(node.get("header_rows") or [])
    raw_bodies = list(node.get("body_rows") or [])
    cols = _effective_table_cols(int(node.get("column_count") or 1), raw_heads, raw_bodies)
    size = 9.4 if cols <= 4 else 8.4 if cols <= 7 else 7.2 if cols <= 12 else 6.2
    taken: dict[tuple[int, int], bool] = {}
    head_rows = _align_headers_to_body(raw_heads, raw_bodies)
    # Never emit <page-N> labels inside repeated table.header cells (Typst repeats headers on every page).
    header = _table_cells(head_rows, cols, notes, taken, 0, emitted_page_labels=None)
    body = _table_cells(raw_bodies, cols, notes, taken, len(head_rows), emitted_page_labels=emitted_page_labels)
    parts = ["table.hline(stroke: 0.6pt)"]
    if header:
        parts.append(f"table.header({', '.join(header)}, table.hline(stroke: 0.4pt))")
    parts += body + ["table.hline(stroke: 0.6pt)"]
    caption = inline(
        str(node.get("caption_tagged") or node.get("caption") or ""), notes, emitted_page_labels=emitted_page_labels
    )
    wide = str_lit("wide" if cols > 12 else "")
    return (
        f"#book-table({size}, {cols}, {wide}, [{caption}], "
        f"table(columns: {cols}, stroke: none, inset: (x: 0.28em, y: 0.22em), {', '.join(parts)}))"
    )


def _collapse_pending_folios(folios: list[str]) -> str:
    """Collapse consecutive page_anchor folios into one margin `#pm` mark so marks never overprint."""
    if not folios:
        return ""
    if len(folios) == 1:
        return f"#pm({str_lit(folios[0])}, hair: false)"
    first, last = folios[0], folios[-1]
    span = f"{first}–{last}" if first != last and len(f"{first}–{last}") <= 9 else last
    return f"#pm({str_lit(span)}, hair: false)"


def _section(
    sec: dict[str, Any],
    plates_on_disk: set[str],
    plate_widths: dict[str, int] | None = None,
    *,
    emitted_page_labels: set[int] | None = None,
    folio_targets: dict[str, tuple[str, int]] | None = None,
    book_volume: int | None = None,
) -> str:
    notes = _Notes(list(sec.get("footnotes") or []))
    d_label = str(sec.get("display_label") or "")
    d_title = str(sec.get("display_title") or "")
    runhead = _short_runhead(d_title or str(sec.get("title") or ""))
    out = [f"#chapter({str_lit(d_label)}, [{esc(d_title)}], [{esc(runhead)}])"]
    indent = float(sec.get("verse_indent_ch") or 0) * 0.42
    pending_folios: list[str] = []
    pending_anchors: list[str] = []
    index_lines: list[str] = []

    def flush_index() -> None:
        if index_lines:
            out.append("#book-index[" + "\n\n".join(index_lines) + "]")
            index_lines.clear()

    for node in sec.get("nodes") or []:
        kind = node.get("kind")
        if kind not in ("index_entry", "page_anchor"):
            flush_index()
        if kind == "page_anchor":
            notes.reset_page()
            folio = str(node.get("printed_folio") or node.get("page_number") or "")
            if folio:
                pending_folios.append(folio)
            pnum = int(node["page_number"]) if node.get("page_number") else None
            pga = _emit_pg_anchor(pnum, emitted_page_labels)
            if pga:
                pending_anchors.append(pga)
            continue
        marks = "".join(pending_anchors) + _collapse_pending_folios(pending_folios)
        pending_folios.clear()
        pending_anchors.clear()
        side = "".join(
            f"#side-note[{inline(str(m.get('tagged_text') or ''), notes, emitted_page_labels=emitted_page_labels)}]"
            for m in node.get("margin_notes") or []
        )
        tagged = str(node.get("tagged_text") or "")
        if kind == "heading":
            out.append(f"{side}#subhead[{marks}{inline(tagged, notes, emitted_page_labels=emitted_page_labels)}]")
        elif kind in ("paragraph", "imprint"):
            if node.get("opening"):
                out.append(
                    f"{side}#opening[{marks}{inline(with_opening_small_caps(tagged), notes, emitted_page_labels=emitted_page_labels)}]"
                )
            elif kind == "imprint":
                out.append(
                    f"{side}#align(center)[{marks}{inline(tagged, notes, emitted_page_labels=emitted_page_labels)}]"
                )
            else:
                out.append(f"{side}{marks}{inline(tagged, notes, emitted_page_labels=emitted_page_labels)}\n")
        elif kind == "blockquote" or (kind == "epigraph" and node.get("prose")):
            joined = " ".join(ln.strip() for ln in tagged.split("\n") if ln.strip())
            out.append(f"{side}#quote-block[{marks}{inline(joined, notes, emitted_page_labels=emitted_page_labels)}]")
        elif kind in ("verse", "epigraph"):
            lines = [ln for ln in tagged.split("\n") if ln.strip()]
            if not lines:
                if side or marks:
                    out.append(f"{side}{marks}")
                continue
            body = ", ".join(
                f"[{(marks if i == 0 else '')}{inline(ln, notes, emitted_page_labels=emitted_page_labels)}]"
                for i, ln in enumerate(lines)
            )
            label = node.get("stanza_label")
            out.append(f"{side}#stanza({str_lit(label) if label else 'none'}, ({body},), {indent:.1f})")
        elif kind == "figure":
            src = node.get("image_src")
            cap = inline(str(node.get("caption_tagged") or ""), notes, emitted_page_labels=emitted_page_labels)
            if src and str(src) in plates_on_disk:
                px_w = (plate_widths or {}).get(str(src))
                max_w_arg = f", max-w: {max(0.65, px_w / 150.0):.2f}in" if px_w is not None and px_w < 400 else ""
                out.append(
                    f"{side}{marks}#plate({str_lit('/' + str(src))}, [{cap}], {str_lit(str(node.get('alt_text') or ''))}{max_w_arg})"
                )
            else:
                miss = esc(str(node.get("placeholder_label") or ""))
                out.append(f"{side}{marks}#missing[{miss}" + (f" — {cap}]" if cap else "]"))
        elif kind == "table":
            out.append(f"{marks}{side}{_table(node, notes, emitted_page_labels=emitted_page_labels)}")
        elif kind == "list_item":
            out.append(f"{side}#list-item[{marks}{inline(tagged, notes, emitted_page_labels=emitted_page_labels)}]")
        elif kind == "toc_entry":
            out.append(
                f"{side}#toc-line[{marks}{inline(_flat_lines(tagged), notes, emitted_page_labels=emitted_page_labels)}]"
            )
        elif kind == "index_entry":
            idx_tagged = _flat_lines(tagged)
            if folio_targets:
                idx_tagged = linkify_index_folios_tagged(
                    idx_tagged, folio_targets=folio_targets, book_volume=book_volume
                )
            index_lines.append(
                f"{side}#index-line[{marks}{inline(idx_tagged, notes, emitted_page_labels=emitted_page_labels)}]"
            )
        elif kind == "missing_page_banner":
            pnum = int(node["page_number"]) if node.get("page_number") else None
            pga = _emit_pg_anchor(pnum, emitted_page_labels)
            out.append(
                f"{side}{pga}{marks}#missing[{esc(str(node.get('message') or 'A page here could not be read; see the scan.'))}]"
            )
        elif tagged or side or marks:
            out.append(f"{side}{marks}{inline(tagged, notes, emitted_page_labels=emitted_page_labels)}\n")
    flush_index()
    if pending_anchors or pending_folios:
        out.append("".join(pending_anchors) + _collapse_pending_folios(pending_folios))
    sec_start = int(sec.get("start_page") or 0)
    if sec_start > 0 and emitted_page_labels is not None and sec_start not in emitted_page_labels:
        out.insert(1, _emit_pg_anchor(sec_start, emitted_page_labels))
    unused = notes.unused()
    if unused:
        end_rows: list[str] = []
        for fn in unused:
            raw_lbl = str(fn.get("label") or "").strip()
            raw_body = str(fn.get("tagged_text") or "")
            plain_body = re.sub(r"<[^>]+>|\[\[[^\]]*\]\]", "", raw_body).lstrip()
            body = inline(raw_body, notes)
            if fn.get("is_unlinked"):
                fol = str(fn.get("printed_folio") or fn.get("page_number") or "")
                lbl_prefix = f"#strong[{esc(raw_lbl)}] " if raw_lbl and raw_lbl not in {"Unmarked", "Note"} else ""
                stamp = esc(f"[Unlinked note, p. {fol}]" if fol else "[Unlinked note]")
                end_rows.append(f"{lbl_prefix}{stamp} {body}")
            elif raw_lbl.lower() == "note" and _EDITORIAL_NOTE_PREFIX_RE.match(plain_body):
                end_rows.append(body)
            else:
                lbl_text = raw_lbl or "Note"
                lbl_disp = esc(lbl_text) if lbl_text.startswith("[") else f"{esc(lbl_text)}\\."
                end_rows.append(f"#strong[{lbl_disp}] {body}")
        out.append(f"#end-notes[{'\n\n'.join(end_rows)}]")
    return "\n\n".join(out) + "\n"


def _front(front: dict[str, Any], cover: str | None) -> str:
    title = esc(front["title"])
    sub = esc(front["subtitle"])
    clean_authors = [str(a).strip() for a in front["authors"] if str(a).strip()]
    author_block = ""
    if clean_authors:
        author_block = (
            "\n  #v(2.2em)\n  #text(size: 8.5pt, tracking: 0.22em)[BY]\n  #v(0.6em)\n"
            f"  #text(size: 12.5pt, tracking: 0.08em, smallcaps(all: true, upper({str_lit(', '.join(clean_authors))})))"
        )
    parts: list[str] = []
    if cover:
        parts.append(f"#cover-page({str_lit(cover)})")
    parts.append(
        f"""#v(2.6in)
#align(center, text(size: 12pt, tracking: 0.2em, smallcaps(all: true, upper({str_lit(front["title"])}))))
#pagebreak()
#pagebreak()
#v(1.25in)
#align(center)[
  #block(width: 88%, text(size: 25pt, hyphenate: false, par(justify: false, leading: 0.35em)[{title}]))
  #v(1.1em)
  #block(width: 66%, text(size: 11pt, style: "italic", hyphenate: false, par(justify: false, leading: 0.55em)[{sub}])){author_block}
  #v(1fr)
  #text(size: 9.5pt, tracking: 0.03em, hyphenate: false)[{esc(front["imprint"])}]
  #v(0.3em)
  #text(size: 10pt)[{esc(front["year"])}]
]
#pagebreak()
#about-page[{"\n\n".join(_runs(p) for p in front["about"])}][{"\n\n".join(_runs(p) for p in front["source"])}]
#pagebreak()
#contents-page()
"""
    )
    return "\n".join(parts)


_TEMPLATE = r"""
#set document(title: __TITLE__, author: __AUTHOR__)
#set text(font: ("EB Garamond", "Noto Serif", "Noto Serif Devanagari", "Noto Serif Bengali", "Noto Serif Gujarati", "Noto Serif Tamil", "Noto Serif Kannada", "Noto Serif Telugu", "Noto Serif Hebrew", "Noto Naskh Arabic", "Noto Sans Modi"),
  size: 11.2pt, lang: __LANG__, hyphenate: true, number-type: "old-style",
  costs: (hyphenation: 90%, runt: 120%, widow: 200%, orphan: 200%))
#set par(justify: true, leading: 0.63em, spacing: 0.63em, first-line-indent: 1.1em, linebreaks: "optimized")
#set page(width: 6in, height: 9in, binding: left,
  margin: (inside: 0.78in, outside: 1.02in, top: 0.92in, bottom: 1.0in),
  header: context {
    if counter(page).get().first() < 1 or state("body").get() != true { return }
    let p = here().page()
    if query(<chapter-open>).any(c => c.location().page() == p) { return }
    let chs = query(<chapter-open>).filter(c => c.location().page() <= p)
    set text(size: 7.8pt, tracking: 0.12em, number-type: "lining")
    if calc.even(p) { align(left, smallcaps(all: true, upper(__RUN_TITLE__))) }
    else if chs.len() > 0 { align(right, smallcaps(all: true, upper(chs.last().value))) }
  },
  footer: context {
    if state("body").get() != true { return }
    set text(size: 9pt, number-type: "old-style")
    align(center, counter(page).display())
  },
)
#set footnote.entry(separator: line(length: 22%, stroke: 0.35pt + luma(120)), gap: 0.45em, clearance: 1.1em, indent: 0pt)
#show footnote.entry: set text(size: 8.6pt)
#show footnote.entry: set par(leading: 0.5em, first-line-indent: 0pt, hanging-indent: 0.9em)
#show super: it => {
  show "*": set text(size: 1.5em, baseline: 0.22em, features: ("sups": 0))
  it
}
#show heading: set text(weight: 400)
#show heading: it => it.body
#show link: it => it
#let unclear(body) = body
#let pg-anchor(n) = [#metadata(none)#label("page-" + str(n))]

// The printed page turns here: its number in the outer margin and, mid-text, a hairline at the place.
#let pm(n, hair: true) = box(width: 0pt, {
  if hair { place(dx: -0.2pt, dy: -0.72em, line(angle: 90deg, length: 0.86em, stroke: 0.35pt + luma(150))) }
  context {
    let pos = here().position()
    let recto = calc.odd(pos.page)
    let x = if recto { page.width - 1.02in + 0.16in - pos.x } else { 1.02in - 0.16in - 0.55in - pos.x }
    place(dx: x, dy: -0.66em, box(width: 0.55in,
      align(if recto { left } else { right }, text(size: 7.2pt, fill: luma(105), number-type: "lining", n))))
  }
})

#let cover-page(src) = {
  set page(margin: 0pt, header: none, footer: none)
  image(src, width: 100%, height: 100%, fit: "cover")
  // The cover's back stays blank so the half-title opens on a right-hand page.
  pagebreak(to: "odd")
}
#let about-page(about, source) = {
  set par(justify: false, first-line-indent: 0pt, spacing: 0.9em)
  set text(size: 8.8pt)
  show link: set text(fill: luma(25), number-type: "lining")
  show regex("[0-9a-f]{64}"): set text(number-type: "lining")
  v(0.6in)
  align(left, text(size: 8pt, tracking: 0.2em)[ABOUT AKSHARA])
  v(0.4em)
  about
  v(1.6em)
  align(left, text(size: 8pt, tracking: 0.2em)[THE SOURCE])
  v(0.4em)
  source
}
#let contents-page() = {
  v(1.1in)
  align(center, text(size: 9pt, tracking: 0.22em)[CONTENTS])
  v(1.6em)
  show outline.entry: it => block(spacing: 0.72em, link(it.element.location(),
    grid(columns: (1fr, auto), gutter: 1em, it.body(), text(number-type: "old-style", it.page()))))
  outline(title: none, depth: 1)
  pagebreak(to: "odd")
  state("body").update(true)
  counter(page).update(1)
}
#let chapter(label, title, runhead) = {
  pagebreak(weak: true)
  v(1.5in)
  [#metadata(runhead) <chapter-open>]
  if label != "" {
    align(center, text(size: 9pt, tracking: 0.22em, number-type: "lining", upper(label)))
    v(0.5em)
  }
  {
    show heading.where(level: 1): _ => align(center, block(width: 85%, text(size: 19pt, hyphenate: false,
      par(justify: false, leading: 0.4em, title))))
    heading(level: 1, outlined: true, bookmarked: true)[#(if label != "" [#label — #title] else [#title])]
  }
  v(0.4em)
  align(center, line(length: 1.4em, stroke: 0.4pt + luma(140)))
  v(1.6em)
}
#let opening(body) = par(first-line-indent: 0pt, body)
#let subhead(body) = block(above: 1.3em, below: 0.8em, sticky: true, align(center, text(size: 10.2pt, tracking: 0.06em, body)))
#let quote-block(body) = pad(left: 1.3em, right: 1.3em, top: 0.15em, bottom: 0.15em,
  text(size: 10.4pt, par(first-line-indent: 0pt, body)))
#let side-note(body) = block(above: 0.5em, below: 0.3em, sticky: true, pad(left: 1.3em, text(size: 8.6pt, style: "italic", fill: luma(60), par(first-line-indent: 0pt, justify: false, body))))
#let stanza(label, lines, indent) = {
  let inner = {
    set par(justify: false, first-line-indent: 0pt, hanging-indent: 1.5em, spacing: 0.63em)
    if label != none {
      block(below: 0.7em, text(size: 9pt, tracking: 0.06em, fill: luma(80), number-type: "old-style", label))
    }
    for l in lines { par(l) }
  }
  block(above: 1.1em, below: 1.1em, breakable: lines.len() > 14, pad(left: indent * 1em, inner))
}
#let plate(src, cap, alt, max-w: none) = figure(
  layout(avail => {
    let target-w = if max-w != none and max-w < avail.width { max-w } else { avail.width }
    let nat = measure(image(src, width: target-w))
    if nat.height > 5.4in {
      image(src, width: target-w, height: 5.4in, fit: "contain", alt: alt)
    } else {
      image(src, width: target-w, alt: alt)
    }
  }),
  caption: cap, supplement: none, numbering: none,
)
#show figure.caption: set text(size: 8.8pt)
#let book-table(size, cols, wide, cap, body) = {
  let t = {
    set text(size: size * 1pt, number-type: "lining", number-width: "tabular", hyphenate: false)
    set par(justify: false, first-line-indent: 0pt, leading: 0.4em)
    if cap != [] { block(below: 0.5em, sticky: true, align(center, text(size: (size + 0.8) * 1pt, cap))) }
    align(center, body)
  }
  if wide == "wide" {
    page(width: 9in, height: 6in, margin: (inside: 0.78in, outside: 1.02in, top: 0.72in, bottom: 0.72in), header: none, t)
  } else {
    block(above: 1.2em, below: 1.2em, width: 100%, t)
  }
}
#let list-item(body) = pad(left: 1.2em, par(first-line-indent: 0pt, hanging-indent: 1em, body))
#let toc-line(body) = par(first-line-indent: 0pt, hanging-indent: 1.5em, justify: false, text(size: 10pt, body))
#let index-line(body) = par(first-line-indent: 0pt, hanging-indent: 1.2em, justify: false, spacing: 0.3em, body)
#let book-index(body) = { set text(size: 9pt); columns(2, gutter: 1.6em, body) }
#let missing(body) = block(above: 1em, below: 1em, align(center, text(size: 9pt, style: "italic", fill: luma(80), body)))
#let end-notes(body) = {
  v(1.6em)
  line(length: 22%, stroke: 0.35pt + luma(120))
  set text(size: 8.6pt)
  set par(first-line-indent: 0pt, spacing: 0.5em)
  body
}
"""


def _transcode_plate_for_pdf(src_file: Path, dst_jpg: Path) -> None:
    """Transcode a WebP plate to baseline JPEG so Typst embeds `/DCTDecode` instead of raw `/FlateDecode`."""
    with Image.open(src_file) as raw:
        if raw.mode in {"RGBA", "LA"} or (raw.mode == "P" and "transparency" in raw.info):
            bg = Image.new("RGB", raw.size, (255, 255, 255))
            rgba = raw.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[3])
            img: Image.Image = bg
        elif raw.mode == "L":
            img = raw.copy()
        else:
            img = raw.convert("RGB")

        if img.mode == "RGB" and ImageStat.Stat(img.convert("HSV")).mean[1] < 12.0:
            img = img.convert("L")

        long_side = max(img.size)
        short_side = max(1, min(img.size))
        max_dim = 1800 if (long_side / float(short_side)) >= 1.8 else 1400
        if long_side > max_dim:
            scale = max_dim / float(long_side)
            img = img.resize(
                (max(1, int(round(img.width * scale))), max(1, int(round(img.height * scale)))),
                Image.Resampling.LANCZOS,
            )
        img.save(dst_jpg, format="JPEG", quality=80, optimize=True, progressive=False)


def render_typst_pdf(
    reading_doc: dict[str, Any], out_dir: str | Path, *, cover_png: Path | None = None
) -> dict[str, Any]:
    """Write `<book_id>.typ` and typeset it into `<book_id>.pdf` in `out_dir` (inside the edition folder)."""
    import typst

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    edition_root = out.resolve().parent
    front = reading_doc["front"]
    book_id = str(reading_doc["book_id"])
    lang = str((reading_doc.get("metadata") or {}).get("language") or "en")
    # A plate whose image is not in the edition folder is named in the text instead of stopping the book.
    plates_on_disk = {
        str(n.get("image_src"))
        for s in reading_doc.get("sections") or []
        for n in s.get("nodes") or []
        if n.get("kind") == "figure" and n.get("image_src") and (edition_root / str(n["image_src"])).is_file()
    }
    plate_widths: dict[str, int] = {}
    for src in sorted(plates_on_disk):
        try:
            with Image.open(edition_root / src) as im:
                plate_widths[src] = int(im.size[0])
        except Exception:
            pass
    cover_rel = None
    if cover_png is not None and cover_png.is_file():
        cover_rel = "/" + cover_png.resolve().relative_to(edition_root).as_posix()
    sections = list(reading_doc.get("sections") or [])
    folio_targets = collect_folio_targets(sections)
    book_vol = infer_book_volume(reading_doc)
    emitted_page_labels: set[int] = set()
    sections_typ = "\n".join(
        _section(
            s,
            plates_on_disk,
            plate_widths,
            emitted_page_labels=emitted_page_labels,
            folio_targets=folio_targets,
            book_volume=book_vol,
        )
        for s in sections
    )
    sections_typ = _TYPST_PAGE_LINK_RE.sub(
        lambda m: m.group(0) if int(m.group(1)) in emitted_page_labels else m.group(2),
        sections_typ,
    )
    clean_authors = [str(a).strip() for a in front["authors"] if str(a).strip()]
    source = (
        _TEMPLATE.replace("__TITLE__", str_lit(front["title"]))
        .replace("__RUN_TITLE__", str_lit(_short_runhead(front["title"])))
        .replace("__AUTHOR__", str_lit(", ".join(clean_authors)))
        .replace("__LANG__", str_lit(lang))
        + _front(front, cover_rel)
        + sections_typ
    )
    typ_path = out / f"{book_id}.typ"
    typ_path.write_text(source, encoding="utf-8")
    pdf_path = out / f"{book_id}.pdf"
    webp_plates = sorted(s for s in plates_on_disk if s.lower().endswith(".webp"))
    try:
        if webp_plates:
            tmp_path = out / f".typst-plates-{book_id}"
            shutil.rmtree(tmp_path, ignore_errors=True)
            tmp_path.mkdir(parents=True, exist_ok=True)
            try:
                compile_source = source
                for idx, src in enumerate(webp_plates):
                    jpg_path = tmp_path / f"plate_{idx:04d}.jpg"
                    _transcode_plate_for_pdf(edition_root / src, jpg_path)
                    jpg_rel = "/" + jpg_path.resolve().relative_to(edition_root).as_posix()
                    compile_source = compile_source.replace(
                        f"#plate({str_lit('/' + src)},",
                        f"#plate({str_lit(jpg_rel)},",
                    )
                tmp_typ = tmp_path / f"{book_id}.typ"
                tmp_typ.write_text(compile_source, encoding="utf-8")
                typst.compile(
                    str(tmp_typ),
                    output=str(pdf_path),
                    font_paths=[str(house_font_dir())],
                    root=str(edition_root),
                    timestamp=0,
                )
            finally:
                shutil.rmtree(tmp_path, ignore_errors=True)
        else:
            typst.compile(
                str(typ_path),
                output=str(pdf_path),
                font_paths=[str(house_font_dir())],
                root=str(edition_root),
                timestamp=0,
            )
    except typst.TypstError as err:
        raise RuntimeError(f"Typst could not set {book_id}:\n{err.diagnostic}") from err
    return {"typ_path": str(typ_path), "pdf_path": str(pdf_path)}

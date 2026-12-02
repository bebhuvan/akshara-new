"""The print edition: the reading copy set by Typst as a 6 × 9 inch book (D61).

Typst, not a browser, so the book gets paragraph-at-a-time line breaking with hyphenation, footnotes
at the foot of their page, running heads, mirrored margins, true small capitals and old-style figures,
fonts embedded as TrueType, and a tagged (accessible) PDF. The `.typ` source is kept beside the PDF so
anyone can see how a page was made. Rules: `design_directions/.../MANUAL.md`.
"""

from __future__ import annotations

import html
import math
import re
import shutil
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat

from akshara.compiler.covers import rasterize_cover_svg_to_png
from akshara.compiler.house_type import house_font_dir
from akshara.compiler.index_links import collect_folio_targets, infer_book_volume
from akshara.compiler.index_tree import render_index_entry_typst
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
    IDXLINK_TOKEN_RE as _IDXLINK_RE,
)
from akshara.compiler.inline_markers import (
    NOTE_TOKEN_RE as _NOTE_RE,
)
from akshara.compiler.reading_edition import with_opening_small_caps
from akshara.compiler.toc_links import collect_toc_folio_targets, render_printed_toc_typst, should_link_section_toc
from akshara.compiler.typst_template import (
    _TEMPLATE,
    _plan_fn_table_layout,
    _plan_table_layout,
)
from akshara.compiler.typst_template import (
    _measure_table_columns as _measure_table_columns,
)

_TOKEN_RE = re.compile(
    r"(\[\[(?:NOTE|ENDNOTE|FOLIO|FNFOLIO|IDXLINK):[^\]]*\]\]|</?(?:i|b|sc|scall|sup|sub|unclear)>|\n)"
)
_TYPST_PAGE_LINK_RE = re.compile(r"#link\(<page-(\d+)>\)\[([^\]]*)\]")
_DASH_RULE_RE = re.compile(r"\s*(?:[—–―─━⎯]{2,}|-{3,}|_{3,})\s*")
_PLAIN_STRIP_RE = re.compile(r"<[^>]+>|\[\[[^\]]*\]\]")
_RUNNING_LOCUS_RE = re.compile(
    r"^book\s+[ivxlcdm\d]+\.?\s+chap(?:ter)?\.?\s*[ivxlcdm\d]+\.?(?:\s+\d{3,4}(?:\s*[–—-]\s*\d{1,4})?\.?)?$",
    re.I,
)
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

    def __init__(self, footnotes: list[dict[str, Any]], *, plates_on_disk: set[str] | None = None):
        self.by_id = {str(fn.get("note_id")): fn for fn in footnotes}
        self.used: set[str] = set()
        self.emitted_on_page: set[str] = set()
        self.seen_loci_on_page: set[str] = set()
        self.margin_est_pt_on_page: float = 0.0
        self.plates_on_disk: set[str] = plates_on_disk or set()

    def reset_page(self) -> None:
        self.emitted_on_page.clear()
        self.seen_loci_on_page.clear()
        self.margin_est_pt_on_page = 0.0

    def unused(self) -> list[dict[str, Any]]:
        return [fn for nid, fn in self.by_id.items() if nid not in self.used]


def _render_fn_child_table(node: dict[str, Any], notes: _Notes) -> str:
    raw_heads = list(node.get("header_rows") or [])
    raw_bodies = list(node.get("body_rows") or [])
    cols = _effective_table_cols(int(node.get("column_count") or 1), raw_heads, raw_bodies)
    taken: dict[tuple[int, int], bool] = {}
    head_rows = _align_headers_to_body(raw_heads, raw_bodies)
    size, inset_x, col_spec = _plan_fn_table_layout(head_rows, raw_bodies, cols)
    caption = inline(str(node.get("caption_tagged") or node.get("caption") or ""), notes, emitted_page_labels=None)
    header = _table_cells(head_rows, cols, notes, taken, 0, emitted_page_labels=None)
    body = _table_cells(raw_bodies, cols, notes, taken, len(head_rows), emitted_page_labels=None)
    parts = ["table.hline(stroke: 0.5pt)"]
    if header:
        parts.append(f"table.header({', '.join(header)}, table.hline(stroke: 0.35pt))")
    parts += [*body, "table.hline(stroke: 0.5pt)"]
    return (
        f"#fn-table({size}, [{caption}], "
        f"table(columns: {col_spec}, stroke: none, inset: (x: {inset_x}em, y: 0.18em), {', '.join(parts)}))"
    )


def _render_fn_content(fn: dict[str, Any], notes: _Notes) -> str:
    """Render a footnote's optional cut-in side-notes, lead-in text, and embedded child nodes."""
    parts: list[str] = []
    side_chunks = [
        f"#fn-side-note[{inline(str(m.get('tagged_text') or ''), notes, emitted_page_labels=None)}]"
        for m in fn.get("margin_notes") or []
        if str(m.get("tagged_text") or "").strip()
    ]
    lead = inline(str(fn.get("tagged_text") or ""), notes, emitted_page_labels=None)
    if side_chunks:
        parts.append(" · ".join(side_chunks) + (" — " if lead else ""))
    if lead:
        parts.append(lead)
    inline_open = not parts
    for cnode in fn.get("nodes") or []:
        ckind = cnode.get("kind")
        ctagged = str(cnode.get("tagged_text") or "")
        if ckind == "table":
            parts.append(_render_fn_child_table(cnode, notes))
            inline_open = False
        elif ckind == "figure":
            src = cnode.get("image_src")
            cap = inline(str(cnode.get("caption_tagged") or ""), notes, emitted_page_labels=None)
            if src and str(src) in notes.plates_on_disk:
                parts.append(
                    f"#fn-plate({str_lit('/' + str(src))}, [{cap}], {str_lit(str(cnode.get('alt_text') or ''))})"
                )
            else:
                miss = esc(str(cnode.get("placeholder_label") or ""))
                parts.append(f"#fn-para[{miss}" + (f" — {cap}]" if cap else "]"))
            inline_open = False
        elif ckind == "heading":
            if inline_open:
                parts.append(f'#text(style: "italic")[{inline(ctagged, notes, emitted_page_labels=None)}]')
                inline_open = False
            else:
                parts.append(f"#fn-subhead[{inline(ctagged, notes, emitted_page_labels=None)}]")
        elif ckind == "verse":
            vlines = [ln for ln in ctagged.split("\n") if ln.strip()]
            if vlines:
                vbody = ", ".join(f"[{inline(ln, notes, emitted_page_labels=None)}]" for ln in vlines)
                parts.append(f"#fn-verse(({vbody},))")
                inline_open = False
        elif ckind in {"paragraph", "blockquote", "list_item", "imprint"}:
            if inline_open:
                parts.append(inline(ctagged, notes, emitted_page_labels=None))
                inline_open = False
            else:
                parts.append(f"#fn-para[{inline(ctagged, notes, emitted_page_labels=None)}]")
    return "".join(parts)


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
    deferred_notes: list[tuple[str, str]] | None = None,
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
            tok_txt = esc(html.unescape(m.group(2)))
            out.append(f"#link(<page-{int(m.group(1))}>)[{tok_txt}]")
            continue
        m = _ENDNOTE_RE.fullmatch(part)
        if m:
            eid, mark = m.group(2), esc(html.unescape(m.group(4)))
            lnk = f"#link(<{eid}>)[{mark}]"
            out.append(lnk if stack and stack[-1] == "sup" else f"#super[{lnk}]")
            continue
        m = _NOTE_RE.fullmatch(part)
        if m:
            if notes is None:
                continue
            nid = m.group(1)
            fn = notes.by_id.get(nid)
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
            body = _render_fn_content(fn, notes)
            first_child_kind = (fn.get("nodes") or [{}])[0].get("kind") if fn.get("nodes") else None
            has_inline_start = bool(
                str(fn.get("tagged_text") or "").strip()
                or fn.get("margin_notes")
                or first_child_kind in {"heading", "paragraph", "blockquote", "list_item", "imprint"}
            )
            lead_gap = "#h(0.3em)" if has_inline_start else ""
            if deferred_notes is not None:
                # Inside repeated table.header(): keep only the superscript mark; emit the footnote once outside the header.
                deferred_notes.append((mark, f"{lead_gap}{body}"))
                out.append(mark if stack and stack[-1] == "sup" else f"#super[{mark}]")
                continue
            # A footnote never sits inside a superscript: Typst sets its own mark.
            closing_sup = "]" if stack and stack[-1] == "sup" else ""
            reopen = "#super[" if closing_sup else ""
            out.append(f"{closing_sup}#footnote(numbering: _ => [{mark}])[{lead_gap}{body}]{reopen}")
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
                    last_seg = next((seg for seg in reversed(out) if not seg.startswith(("#pg-anchor(", "#pm("))), "")
                    if last_seg.endswith(" ") and tag in ("i", "b", "sc", "scall", "sup", "sub"):
                        out.append("#h(0.068em)")
                    stack.append(tag)
                    out.append(_OPEN[tag])
                continue
        out.append(esc(html.unescape(part)))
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
    deferred_notes: list[tuple[str, str]] | None = None,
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
            body = inline(
                str(cell.get("tagged_text") or ""),
                notes,
                emitted_page_labels=emitted_page_labels,
                deferred_notes=deferred_notes,
            )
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


def _table(
    node: dict[str, Any],
    notes: _Notes,
    *,
    emitted_page_labels: set[int] | None = None,
    prefix: str = "",
) -> str:
    """A table in the booktabs manner: rules above, below the header and below, no grid; wide ones turn."""
    raw_heads = list(node.get("header_rows") or [])
    raw_bodies = list(node.get("body_rows") or [])
    cols = _effective_table_cols(int(node.get("column_count") or 1), raw_heads, raw_bodies)
    taken: dict[tuple[int, int], bool] = {}
    head_rows = _align_headers_to_body(raw_heads, raw_bodies)
    size, inset_x, wide_flag, page_w_in, col_spec = _plan_table_layout(head_rows, raw_bodies, cols)
    # Render caption BEFORE body so mid-table [[FOLIO:]] page turns never reset emitted_on_page before caption callouts.
    caption = inline(
        str(node.get("caption_tagged") or node.get("caption") or ""), notes, emitted_page_labels=emitted_page_labels
    )
    # Never emit <page-N> labels or #footnote calls inside repeated table.header cells (Typst repeats headers on every page).
    hdr_deferred: list[tuple[str, str]] = []
    header = _table_cells(head_rows, cols, notes, taken, 0, emitted_page_labels=None, deferred_notes=hdr_deferred)
    body = _table_cells(raw_bodies, cols, notes, taken, len(head_rows), emitted_page_labels=emitted_page_labels)
    if hdr_deferred:
        hdr_calls = "".join(f"#hdr-fn([{m}], [{b}])" for m, b in hdr_deferred)
        if body:
            body[0] = f"{body[0][:-1]}{hdr_calls}]"
        else:
            caption = f"{caption}{hdr_calls}"
    parts = ["table.hline(stroke: 0.6pt)"]
    spread_layout = node.get("spread_layout") or {}
    panel_widths = list(spread_layout.get("panel_column_widths") or [])
    if len(panel_widths) >= 2:
        x_pos = 0
        for pw in panel_widths[:-1]:
            x_pos += int(pw)
            if 0 < x_pos < cols:
                parts.append(f"table.vline(x: {x_pos}, stroke: 0.3pt + luma(180))")
    if header:
        parts.append(f"table.header({', '.join(header)}, table.hline(stroke: 0.4pt))")
    parts += [*body, "table.hline(stroke: 0.6pt)"]
    wide = str_lit(wide_flag)
    page_w_arg = f", page-w: {page_w_in:.1f}in" if page_w_in is not None else ""
    prefix_arg = f"prefix: [{prefix}], " if prefix else ""
    return (
        f"#book-table({prefix_arg}{size}, {cols}, {wide}, [{caption}], "
        f"table(columns: {col_spec}, stroke: none, inset: (x: {inset_x}em, y: 0.22em), {', '.join(parts)}){page_w_arg})"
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


def _render_margin_notes(
    margin_notes: list[dict[str, Any]],
    notes: _Notes,
    *,
    emitted_page_labels: set[int] | None,
    indent_host_para: bool,
    force_table_cutin: bool = False,
) -> tuple[str, str]:
    """Return `(pre_cutin_markup, inline_margin_markup)` for a node's margin notes."""
    cutins: list[str] = []
    inlines: list[tuple[str, str, str]] = []
    for m in margin_notes:
        raw_tagged = str(m.get("tagged_text") or "").strip()
        if not raw_tagged:
            continue
        raw_plain = html.unescape(_PLAIN_STRIP_RE.sub("", raw_tagged)).strip()
        clean_plain = _DASH_RULE_RE.sub(" ", raw_plain).strip()
        if not clean_plain:
            continue
        clean_tagged = _DASH_RULE_RE.sub(" ", raw_tagged).strip()
        is_locus = (m.get("role") == "locus") or bool(_RUNNING_LOCUS_RE.match(clean_plain))
        locus_key = re.sub(r"\s+", " ", clean_plain).strip().upper() if is_locus else ""
        if is_locus:
            if locus_key in notes.seen_loci_on_page:
                continue
            notes.seen_loci_on_page.add(locus_key)
            clean_tagged = re.sub(r"</?sc>", "", clean_tagged)
        max_tok = max((len(tok) for tok in re.split(r"[\s\-–—/]+", clean_plain) if tok), default=0)
        est_h = math.ceil(max(1, len(clean_plain)) / 13.0) * 10.0 + 8.0
        body = inline(clean_tagged, notes, emitted_page_labels=emitted_page_labels)
        role = "locus" if is_locus else "gloss"
        if force_table_cutin or len(clean_plain) > 180 or max_tok > 24 or (notes.margin_est_pt_on_page + est_h > 215.0):
            c_args = [*([f"role: {str_lit(role)}"] if role != "gloss" else []), "force-cutin: true"]
            cutins.append(f"#side-note({', '.join(c_args)})[{body}]")
        else:
            notes.margin_est_pt_on_page += est_h
            inlines.append((body, role, locus_key))

    pre = "".join(cutins) + ("#h(1.1em)" if cutins and indent_host_para else "")
    if not inlines:
        return pre, ""
    if len(inlines) == 1:
        body, role, locus_key = inlines[0]
        args: list[str] = []
        if role != "gloss":
            args.append(f"role: {str_lit(role)}")
        if locus_key:
            args.append(f"key: {str_lit(locus_key)}")
        arg_str = f"({', '.join(args)})" if args else ""
        return pre, f"#side-note{arg_str}[{body}]"

    # Group multiple inline margin notes of a single host node into one atomic outer-margin stack so Typst measures
    # their combined height together and shifts the whole stack upward when anchored near the foot of a page.
    grouped_items = [
        (
            f'#text(size: 6.8pt, style: "normal", tracking: 0.04em, fill: luma(85), number-type: "lining")[#smallcaps[{b}]]'
            if r == "locus"
            else b
        )
        for b, r, _ in inlines
    ]
    return pre, f"#side-note[{'\n\n'.join(grouped_items)}]"


def _render_typst_body_node(
    node: dict[str, Any],
    *,
    notes: _Notes,
    pre_side: str,
    in_side: str,
    marks: str,
    en_lbl: str,
    indent: float,
    plates_on_disk: set[str],
    plate_widths: dict[str, int] | None,
    emitted_page_labels: set[int] | None,
    toc_targets: dict[str, tuple[str, int]] | None = None,
    is_title_leaf: bool = False,
) -> str | None:
    kind = node.get("kind")
    tagged = str(node.get("tagged_text") or "")
    side_all = f"{pre_side}{in_side}"
    if kind == "heading":
        return f"{en_lbl}{pre_side}#subhead[{marks}{in_side}{inline(tagged, notes, emitted_page_labels=emitted_page_labels)}]"
    if kind in ("paragraph", "imprint"):
        if node.get("glossary_entry"):
            return f"{en_lbl}{pre_side}#glossary-item[{marks}{in_side}{inline(tagged, notes, emitted_page_labels=emitted_page_labels)}]"
        if node.get("opening"):
            lead_txt = tagged if is_title_leaf else with_opening_small_caps(tagged)
            return f"{en_lbl}{pre_side}#opening[{marks}{in_side}{inline(lead_txt, notes, emitted_page_labels=emitted_page_labels)}]"
        if kind == "imprint":
            return f"{en_lbl}{pre_side}#align(center)[{marks}{in_side}{inline(tagged, notes, emitted_page_labels=emitted_page_labels)}]"
        return f"{en_lbl}{pre_side}{marks}{in_side}{inline(tagged, notes, emitted_page_labels=emitted_page_labels)}\n"
    if kind == "blockquote" or (kind == "epigraph" and node.get("prose")):
        joined = " ".join(ln.strip() for ln in tagged.split("\n") if ln.strip())
        return f"{en_lbl}{pre_side}#quote-block[{marks}{in_side}{inline(joined, notes, emitted_page_labels=emitted_page_labels)}]"
    if kind in ("verse", "epigraph"):
        lines = [ln for ln in tagged.split("\n") if ln.strip()]
        if not lines:
            return f"{side_all}{marks}" if (side_all or marks) else None
        body = ", ".join(
            f"[{(f'{marks}{in_side}' if i == 0 else '')}{inline(ln, notes, emitted_page_labels=emitted_page_labels)}]"
            for i, ln in enumerate(lines)
        )
        label = node.get("stanza_label")
        return f"{pre_side}#stanza({str_lit(label) if label else 'none'}, ({body},), {indent:.1f})"
    if kind == "figure":
        src = node.get("image_src")
        cap = inline(str(node.get("caption_tagged") or ""), notes, emitted_page_labels=emitted_page_labels)
        if src and str(src) in plates_on_disk:
            px_w = (plate_widths or {}).get(str(src))
            max_w_arg = f", max-w: {max(0.65, px_w / 150.0):.2f}in" if px_w is not None and px_w < 400 else ""
            return f"{pre_side}{marks}{in_side}#plate({str_lit('/' + str(src))}, [{cap}], {str_lit(str(node.get('alt_text') or ''))}{max_w_arg})"
        miss = esc(str(node.get("placeholder_label") or ""))
        return f"{pre_side}{marks}{in_side}#missing[{miss}" + (f" — {cap}]" if cap else "]")
    if kind == "table":
        return _table(node, notes, emitted_page_labels=emitted_page_labels, prefix=f"{pre_side}{marks}{in_side}")
    if kind == "list_item":
        return f"{pre_side}#list-item[{marks}{in_side}{inline(tagged, notes, emitted_page_labels=emitted_page_labels)}]"
    if kind == "toc_entry":
        return render_printed_toc_typst(
            tagged,
            inline_fn=lambda s: inline(s, notes, emitted_page_labels=emitted_page_labels),
            esc_fn=esc,
            folio_targets=toc_targets,
            side=pre_side,
            marks=f"{marks}{in_side}",
        )
    if kind == "missing_page_banner":
        pnum = int(node["page_number"]) if node.get("page_number") else None
        pga = _emit_pg_anchor(pnum, emitted_page_labels)
        return f"{side_all}{pga}{marks}#missing[{esc(str(node.get('message') or 'A page here could not be read; see the scan.'))}]"
    if tagged or side_all or marks:
        return f"{pre_side}{marks}{in_side}{inline(tagged, notes, emitted_page_labels=emitted_page_labels)}\n"
    return None


def _render_typst_unused_notes(unused: list[dict[str, Any]], notes: _Notes) -> str:
    end_rows: list[str] = []
    for fn in unused:
        raw_lbl = str(fn.get("label") or "").strip()
        raw_body = str(fn.get("tagged_text") or "")
        plain_body = re.sub(r"<[^>]+>|\[\[[^\]]*\]\]", "", raw_body).lstrip()
        body = _render_fn_content(fn, notes)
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
    return f"#end-notes[{'\n\n'.join(end_rows)}]"


def _section(
    sec: dict[str, Any],
    plates_on_disk: set[str],
    plate_widths: dict[str, int] | None = None,
    *,
    emitted_page_labels: set[int] | None = None,
    folio_targets: dict[str, tuple[str, int]] | None = None,
    toc_targets: dict[str, tuple[str, int]] | None = None,
    book_volume: int | None = None,
) -> str:
    notes = _Notes(list(sec.get("footnotes") or []), plates_on_disk=plates_on_disk)
    is_title_leaf = bool(sec.get("is_title_leaf_frontmatter"))
    d_label = str(sec.get("display_label") or "")
    d_title = str(sec.get("display_title") or "")
    runhead = _short_runhead(d_title or str(sec.get("title") or ""))
    title_notes = str(sec.get("title_note_markers") or "")
    title_body_arg = (
        f", title-body: [{esc(d_title)}{inline(title_notes, notes, emitted_page_labels=emitted_page_labels)}]"
        if title_notes and not is_title_leaf
        else ""
    )
    out: list[str] = (
        [] if is_title_leaf else [f"#chapter({str_lit(d_label)}, [{esc(d_title)}], [{esc(runhead)}]{title_body_arg})"]
    )
    indent = float(sec.get("verse_indent_ch") or 0) * 0.42
    pending_folios: list[str] = []
    pending_anchors: list[str] = []
    index_lines: list[str] = []

    def flush_index() -> None:
        if index_lines:
            out.append("#book-index[" + "\n\n".join(index_lines) + "]")
            index_lines.clear()

    for node in sec.get("nodes") or []:
        if node.get("hoisted_to_title") and title_notes:
            continue
        kind = node.get("kind")
        tagged = str(node.get("tagged_text") or "")
        is_idx_alpha = (
            kind == "heading"
            and sec.get("kind") == "index"
            and len(re.sub(r"<[^>]+>|\[\[[^\]]*\]\]", "", tagged).strip(" .—–-")) <= 4
        )
        if kind not in ("index_entry", "page_anchor") and not is_idx_alpha:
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
        indent_host_para = bool(
            kind == "paragraph" and not node.get("opening") and not node.get("glossary_entry") and not is_title_leaf
        )
        pre_side, in_side = _render_margin_notes(
            list(node.get("margin_notes") or []),
            notes,
            emitted_page_labels=emitted_page_labels,
            indent_host_para=indent_host_para,
            force_table_cutin=(kind == "table" and int(node.get("column_count") or 1) >= 6),
        )
        en_lbl = f"#en-anchor({str_lit(str(node['endnote_id']))})" if node.get("endnote_id") else ""
        if is_idx_alpha:
            index_lines.append(
                f"{pre_side}#index-alpha[{marks}{in_side}{inline(tagged, notes, emitted_page_labels=emitted_page_labels)}]"
            )
        elif kind == "index_entry":
            index_lines.extend(
                render_index_entry_typst(
                    node,
                    inline_fn=lambda s: inline(s, notes, emitted_page_labels=emitted_page_labels),
                    folio_targets=folio_targets,
                    book_volume=book_volume,
                    side=pre_side,
                    marks=f"{marks}{in_side}",
                )
            )
        else:
            rendered = _render_typst_body_node(
                node,
                notes=notes,
                pre_side=pre_side,
                in_side=in_side,
                marks=marks,
                en_lbl=en_lbl,
                indent=indent,
                plates_on_disk=plates_on_disk,
                plate_widths=plate_widths,
                emitted_page_labels=emitted_page_labels,
                toc_targets=toc_targets,
                is_title_leaf=is_title_leaf,
            )
            if rendered is not None:
                out.append(rendered)
    flush_index()
    if pending_anchors or pending_folios:
        out.append("".join(pending_anchors) + _collapse_pending_folios(pending_folios))
    sec_start = int(sec.get("start_page") or 0)
    if sec_start > 0 and emitted_page_labels is not None and sec_start not in emitted_page_labels:
        out.insert(0 if is_title_leaf else 1, _emit_pg_anchor(sec_start, emitted_page_labels))
    if is_title_leaf:
        leaf_body = "\n\n".join(out)
        out = [f"#title-leaf[\n{leaf_body}\n]"]
    unused = notes.unused()
    if unused:
        out.append(_render_typst_unused_notes(unused, notes))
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
                (max(1, round(img.width * scale)), max(1, round(img.height * scale))),
                Image.Resampling.LANCZOS,
            )
        img.save(dst_jpg, format="JPEG", quality=80, optimize=True, progressive=False)


def _typst_font_paths() -> list[str]:
    """Return `assets/fonts` and all its subdirectories so house and vendored fallback faces load automatically."""
    fonts_root = house_font_dir().parent
    dirs = [fonts_root, *sorted(p for p in fonts_root.rglob("*") if p.is_dir())]
    return [str(p) for p in dirs if p.is_dir()]


def _resolve_typst_cover(
    edition_root: Path,
    cover_png: Path | None,
    cover_svg: Path | None,
) -> tuple[str | None, bytes | None]:
    """Resolve `cover.png` or rasterize `cover.svg` fallback, returning `(typ_cover_ref, staged_png_bytes)`."""
    png_cand = Path(cover_png) if cover_png is not None and Path(cover_png).is_file() else edition_root / "cover.png"
    if png_cand.is_file():
        resolved_png = png_cand.resolve()
        if resolved_png.is_relative_to(edition_root):
            return "/" + resolved_png.relative_to(edition_root).as_posix(), None
        return "/cover.png", resolved_png.read_bytes()

    svg_cand = Path(cover_svg) if cover_svg is not None and Path(cover_svg).is_file() else edition_root / "cover.svg"
    if svg_cand.is_file():
        resolved_svg = svg_cand.resolve()
        png_bytes = rasterize_cover_svg_to_png(resolved_svg, width=1200, height=1800)
        if png_bytes:
            rel_ref = (
                "/" + resolved_svg.relative_to(edition_root).as_posix()
                if resolved_svg.is_relative_to(edition_root)
                else "/cover.svg"
            )
            return rel_ref, png_bytes
    return None, None


def render_typst_pdf(
    reading_doc: dict[str, Any],
    out_dir: str | Path,
    *,
    cover_png: Path | None = None,
    cover_svg: Path | None = None,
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
    all_fig_nodes = [
        n
        for s in reading_doc.get("sections") or []
        for n in [*(s.get("nodes") or []), *(cn for fn in s.get("footnotes") or [] for cn in fn.get("nodes") or [])]
        if n.get("kind") == "figure" and n.get("image_src")
    ]
    plates_on_disk = {str(n["image_src"]) for n in all_fig_nodes if (edition_root / str(n["image_src"])).is_file()}
    plate_widths: dict[str, int] = {}
    for src in sorted(plates_on_disk):
        try:
            with Image.open(edition_root / src) as im:
                plate_widths[src] = int(im.size[0])
        except Exception:
            pass
    cover_rel, staged_cover_bytes = _resolve_typst_cover(edition_root, cover_png, cover_svg)
    sections = list(reading_doc.get("sections") or [])
    folio_targets = collect_folio_targets(sections)
    toc_targets = collect_toc_folio_targets(sections)
    book_vol = infer_book_volume(reading_doc)
    emitted_page_labels: set[int] = set()
    sections_typ = "\n".join(
        _section(
            s,
            plates_on_disk,
            plate_widths,
            emitted_page_labels=emitted_page_labels,
            folio_targets=folio_targets,
            toc_targets=toc_targets if should_link_section_toc(s) else None,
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
    font_paths = _typst_font_paths()
    try:
        if webp_plates or staged_cover_bytes is not None:
            tmp_path = out / f".typst-plates-{book_id}"
            shutil.rmtree(tmp_path, ignore_errors=True)
            tmp_path.mkdir(parents=True, exist_ok=True)
            try:
                compile_source = source
                if staged_cover_bytes is not None and cover_rel is not None:
                    cov_tmp = tmp_path / "cover.png"
                    cov_tmp.write_bytes(staged_cover_bytes)
                    cov_tmp_rel = "/" + cov_tmp.resolve().relative_to(edition_root).as_posix()
                    compile_source = compile_source.replace(
                        f"#cover-page({str_lit(cover_rel)})",
                        f"#cover-page({str_lit(cov_tmp_rel)})",
                        1,
                    )
                for idx, src in enumerate(webp_plates):
                    jpg_path = tmp_path / f"plate_{idx:04d}.jpg"
                    _transcode_plate_for_pdf(edition_root / src, jpg_path)
                    jpg_rel = "/" + jpg_path.resolve().relative_to(edition_root).as_posix()
                    compile_source = compile_source.replace(
                        f"#plate({str_lit('/' + src)},",
                        f"#plate({str_lit(jpg_rel)},",
                    ).replace(
                        f"#fn-plate({str_lit('/' + src)},",
                        f"#fn-plate({str_lit(jpg_rel)},",
                    )
                tmp_typ = tmp_path / f"{book_id}.typ"
                tmp_typ.write_text(compile_source, encoding="utf-8")
                typst.compile(
                    str(tmp_typ),
                    output=str(pdf_path),
                    font_paths=font_paths,
                    root=str(edition_root),
                    timestamp=0,
                )
            finally:
                shutil.rmtree(tmp_path, ignore_errors=True)
        else:
            typst.compile(
                str(typ_path),
                output=str(pdf_path),
                font_paths=font_paths,
                root=str(edition_root),
                timestamp=0,
            )
    except typst.TypstError as err:
        raise RuntimeError(f"Typst could not set {book_id}:\n{err.diagnostic}") from err
    return {"typ_path": str(typ_path), "pdf_path": str(pdf_path)}

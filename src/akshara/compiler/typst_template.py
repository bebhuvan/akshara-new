"""Typst print-edition template and zero-overlap table column planner.

Split out of `render_typst.py` under the DECISIONS.md D52 size ratchet.
"""

from __future__ import annotations

import html
import math
import re
from typing import Any

from akshara.compiler.inline_markers import (
    FOLIO_TOKEN_RE as _FOLIO_RE,
)
from akshara.compiler.inline_markers import (
    IDXLINK_TOKEN_RE as _IDXLINK_RE,
)
from akshara.compiler.inline_markers import (
    NOTE_TOKEN_RE as _NOTE_RE,
)

_WIDE_CHARS = frozenset("MW—…ÆŒ%&@")
_WIDE_LOWER = frozenset("mwæœ")
_NARROW_CHARS = frozenset("iljItfr.,:;'\"!()[]|·-– ")
_DIGIT_LIKE = frozenset("0123456789+=£₹$½¼¾⅓⅔⅛⅜⅝⅞")
_HYPHEN_SPLIT_RE = re.compile(r"(?<=[-–—/])")
# Unicode UAX #14 LB13 forbids line breaks before . ! ? : ; , ) ] even after whitespace (e.g. "Wheat ......").
_BREAKABLE_WS_RE = re.compile(r"\s+(?![.!?:;,\)\]])")


def _cell_plain(tagged: str) -> str:
    s = _FOLIO_RE.sub("", tagged)
    s = _NOTE_RE.sub(lambda m: m.group(3) or "", s)
    s = _IDXLINK_RE.sub(lambda m: m.group(2), s)
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s)


def _measure_em(text: str, *, styled: bool = False) -> float:
    w = 0.0
    for ch in text:
        if ch in _WIDE_CHARS:
            w += 0.95
        elif ch.isupper():
            w += 0.74
        elif ch in _DIGIT_LIKE:
            w += 0.58
        elif ch in _WIDE_LOWER:
            w += 0.78
        elif ch in _NARROW_CHARS:
            w += 0.34
        else:
            w += 0.54
    return w * 1.07 if styled else w


def _measure_table_columns(
    head_rows: list[dict[str, Any]], body_rows: list[dict[str, Any]], cols: int
) -> tuple[list[float], list[float]]:
    """Estimate per-column unbreakable floor (`min_em`) and preferred width (`pref_em`) in em units."""
    min_em = [1.2] * cols
    col_prefs: list[list[float]] = [[] for _ in range(cols)]
    spanned: list[tuple[int, int, float, float]] = []
    for band in (head_rows, body_rows):
        taken: dict[tuple[int, int], bool] = {}
        for r_off, row in enumerate(band):
            c = 0
            row_styled = str(row.get("role") or "") in ("total", "subtotal")
            for cell in row.get("cells") or []:
                while c < cols and taken.get((r_off, c)):
                    c += 1
                if c >= cols:
                    break
                free = 0
                while c + free < cols and not taken.get((r_off, c + free)):
                    free += 1
                colspan = max(1, min(int(cell.get("colspan") or 1), free))
                rowspan = max(1, min(int(cell.get("rowspan") or 1), len(band) - r_off))
                for dr in range(rowspan):
                    for dc in range(colspan):
                        taken[(r_off + dr, c + dc)] = True
                raw = str(cell.get("tagged_text") or "")
                styled = row_styled or any(tag in raw for tag in ("<i>", "<b>", "<sc>"))
                plain = _cell_plain(raw).strip()
                if plain:
                    lines = [ln.strip() for ln in plain.split("\n") if ln.strip()]
                    c_pref = max((_measure_em(ln, styled=styled) for ln in lines), default=0.0)
                    c_min = 0.0
                    for ln in lines:
                        for tok in _BREAKABLE_WS_RE.split(ln):
                            for chunk in _HYPHEN_SPLIT_RE.split(tok):
                                if chunk:
                                    cm = _measure_em(chunk, styled=styled)
                                    # Only cap freakish non-numeric run-togethers; never cap numeric figures.
                                    if not any(ch.isdigit() for ch in chunk):
                                        cm = min(cm, 18.0)
                                    c_min = max(c_min, cm)
                    if colspan == 1:
                        min_em[c] = max(min_em[c], c_min)
                        col_prefs[c].append(c_pref)
                    else:
                        spanned.append((colspan, c, c_min, c_pref))
                c += colspan

    pref_em: list[float] = []
    for c in range(cols):
        vals = sorted(col_prefs[c])
        if vals:
            p90 = vals[min(len(vals) - 1, int(len(vals) * 0.9))]
            pref_em.append(max(min_em[c], min(p90, 26.0)))
        else:
            pref_em.append(min_em[c])

    for colspan, c, s_min, s_pref in sorted(spanned):
        end = min(cols, c + colspan)
        k = end - c
        if k <= 0:
            continue
        # Account for internal gutters reclaimed inside a spanned cell (~0.44em per merged boundary).
        reclaimed = 0.44 * (k - 1)
        cur_min = sum(min_em[c:end]) + reclaimed
        if s_min > cur_min:
            add = (s_min - cur_min) / k
            for j in range(c, end):
                min_em[j] += add
                pref_em[j] = max(pref_em[j], min_em[j])
        cur_pref = sum(pref_em[c:end]) + reclaimed
        target_pref = min(s_pref, 16.0 * k)
        if target_pref > cur_pref:
            add_p = (target_pref - cur_pref) / k
            for j in range(c, end):
                pref_em[j] += add_p
    return min_em, pref_em


def _plan_table_layout(
    head_rows: list[dict[str, Any]], body_rows: list[dict[str, Any]], cols: int
) -> tuple[float, float, str, float | None, str]:
    """Choose font size, horizontal inset, page geometry, and column track specification for zero-overlap layout."""
    min_em, pref_em = _measure_table_columns(head_rows, body_rows, cols)

    def _req(sz: float, ix: float) -> tuple[list[float], list[float]]:
        cmin = [(m + 2.0 * ix) * sz + 1.8 for m in min_em]
        cpref = [max(cm, (p + 2.0 * ix) * sz + 1.8) for cm, p in zip(cmin, pref_em, strict=False)]
        return cmin, cpref

    def _col_spec(cmin: list[float], cpref: list[float], avail_pt: float) -> str:
        t_min = sum(cmin)
        t_pref = sum(cpref)
        if t_pref <= avail_pt * 0.95 and (cols < 6 or t_min <= avail_pt * 0.75):
            return str(cols)
        slack = max(0.0, avail_pt - t_min)
        wants = [max(0.0, p - m) for m, p in zip(cmin, cpref, strict=False)]
        t_want = sum(wants)
        if t_want > 0:
            alloc = [m + slack * (w / t_want) for m, w in zip(cmin, wants, strict=False)]
        else:
            alloc = [m + slack / cols for m in cmin]
        return "(" + ", ".join(f"{w:.2f}fr" for w in alloc) + ")"

    # 1. Portrait (6in x 9in; 4.20in = 302.4pt text block)
    if cols <= 12:
        if cols <= 4:
            p_cands = [(9.4, 0.28), (8.6, 0.26), (8.0, 0.24)]
        elif cols <= 7:
            p_cands = [(8.4, 0.28), (7.8, 0.24), (7.2, 0.22)]
        else:
            p_cands = [(7.4, 0.24), (7.0, 0.22)]
        for sz, ix in p_cands:
            cmin, cpref = _req(sz, ix)
            if sum(cmin) <= 296.0 and (cols <= 7 or sum(cpref) <= 380.0):
                return sz, ix, "", None, _col_spec(cmin, cpref, 302.4)

    # 2. Standard landscape (9in x 6in, 0.6in margins -> 7.80in = 561.6pt)
    l_cands: list[tuple[float, float]] = []
    if cols <= 8:
        l_cands.append((8.2, 0.26))
    if cols <= 11:
        l_cands.append((7.6, 0.26))
    if cols <= 15:
        l_cands.append((7.0, 0.24))
    l_cands.extend([(6.4, 0.22), (6.0, 0.20)])
    for sz, ix in l_cands:
        cmin, cpref = _req(sz, ix)
        if sum(cmin) <= 554.0:
            return sz, ix, "wide", None, _col_spec(cmin, cpref, 561.6)

    # 3. Archival fold-out broadside landscape (readable 6.2pt on wider sheet)
    sz, ix = 6.2, 0.22
    cmin, cpref = _req(sz, ix)
    t_min, t_pref = sum(cmin), sum(cpref)
    target_pt = max(t_min * 1.06, min(t_pref, t_min * 1.25))
    page_w_in = max(10.0, min(24.0, math.ceil(((target_pt / 72.0) + 1.20) * 2.0) / 2.0))
    avail_pt = (page_w_in - 1.20) * 72.0
    if t_min > avail_pt:
        sz = max(5.0, round(sz * (avail_pt / t_min) * 0.96, 2))
        cmin, cpref = _req(sz, ix)
    return sz, ix, "wide", page_w_in, _col_spec(cmin, cpref, avail_pt)


def _plan_fn_table_layout(
    head_rows: list[dict[str, Any]], body_rows: list[dict[str, Any]], cols: int
) -> tuple[float, float, str]:
    """Portrait-only zero-overlap layout planner for tables embedded inside a footnote container."""
    min_em, pref_em = _measure_table_columns(head_rows, body_rows, cols)
    avail_pt = 296.0
    cands = [(7.6, 0.24), (7.0, 0.22), (6.4, 0.20), (5.8, 0.18), (5.2, 0.16)]
    chosen_sz, chosen_ix = cands[-1]
    chosen_cmin: list[float] = []
    chosen_cpref: list[float] = []
    for sz, ix in cands:
        cmin = [(m + 2.0 * ix) * sz + 1.6 for m in min_em]
        cpref = [max(cm, (p + 2.0 * ix) * sz + 1.6) for cm, p in zip(cmin, pref_em, strict=False)]
        chosen_sz, chosen_ix, chosen_cmin, chosen_cpref = sz, ix, cmin, cpref
        if sum(cmin) <= avail_pt - 4.0:
            break
    t_min = sum(chosen_cmin)
    if t_min > avail_pt - 2.0 and t_min > 0:
        chosen_sz = max(4.6, round(chosen_sz * ((avail_pt - 4.0) / t_min), 2))
        chosen_cmin = [(m + 2.0 * chosen_ix) * chosen_sz + 1.4 for m in min_em]
        chosen_cpref = [
            max(cm, (p + 2.0 * chosen_ix) * chosen_sz + 1.4) for cm, p in zip(chosen_cmin, pref_em, strict=False)
        ]
        t_min = sum(chosen_cmin)
    if sum(chosen_cpref) <= avail_pt * 0.94 and cols <= 5:
        return chosen_sz, chosen_ix, str(cols)
    slack = max(0.0, avail_pt - t_min)
    wants = [max(0.0, p - m) for m, p in zip(chosen_cmin, chosen_cpref, strict=False)]
    t_want = sum(wants)
    alloc = (
        [m + slack * (w / t_want) for m, w in zip(chosen_cmin, wants, strict=False)]
        if t_want > 0
        else [m + slack / max(1, cols) for m in chosen_cmin]
    )
    return chosen_sz, chosen_ix, "(" + ", ".join(f"{w:.2f}fr" for w in alloc) + ")"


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
#set footnote.entry(separator: line(length: 22%, stroke: 0.35pt + luma(120)), gap: 0.6em, clearance: 1.1em, indent: 0pt)
#show footnote.entry: set text(size: 8.6pt)
#show footnote.entry: set par(leading: 0.58em, first-line-indent: 0pt, hanging-indent: 0.9em)
#show super: it => {
  if it.typographic {
    show regex("[*†‡§¶]"): m => {
      super(typographic: false, size: 0.88em, baseline: -0.06em, text(style: "normal", m))
      h(0.06em)
    }
    it
  } else {
    it
  }
}
#show heading: set text(weight: 400)
#show heading: it => it.body
#show link: it => it
#let unclear(body) = highlight(fill: rgb("#6e242b").transparentize(91%), extent: 0.4pt, top-edge: "ascender", bottom-edge: "descender", underline(stroke: (paint: rgb("#6e242b"), thickness: 0.55pt, dash: "dashed"), offset: 1.8pt, evade: false, body))
#let hdr-fn(mark, body) = box(width: 0pt, height: 0pt, hide(footnote(numbering: _ => mark)[#body]))
#let pg-anchor(n) = [#metadata(none)#label("page-" + str(n))]
#let en-anchor(id) = [#metadata(none)#label(id)]

#let _margin-step(cur-bot, want-y, item-h, safe-top, bot-lim) = {
  let min-y = calc.max(safe-top, cur-bot + 6.5pt)
  let py = calc.max(min-y, want-y)
  let y = if py + item-h <= bot-lim { py } else { calc.max(min-y, bot-lim - item-h) }
  (y: y, bot: y + item-h)
}

#let _margin-layout-page(marks, safe-top) = {
  let ys = ()
  let cur-bot = safe-top - 7pt
  for m in marks {
    let min-y = calc.max(safe-top, cur-bot + 6.5pt)
    let y = calc.max(min-y, m.want)
    ys.push(y)
    cur-bot = y + m.h
  }
  let n = marks.len()
  if n > 0 {
    let i = n - 1
    while i >= 0 {
      let m = marks.at(i)
      let cap-bot = if i == n - 1 { m.lim } else { calc.min(m.lim, ys.at(i + 1) - 6.5pt) }
      ys.at(i) = calc.max(safe-top, calc.min(ys.at(i), cap-bot - m.h))
      i -= 1
    }
    let floor-y = safe-top
    for j in range(n) {
      let y = calc.max(floor-y, ys.at(j))
      ys.at(j) = y
      floor-y = y + marks.at(j).h + 6.5pt
    }
  }
  ys
}

#let _margin-slot(loc, pg-num, want-y, item-h, bot-lim, safe-top) = {
  let chs = query(selector(<chapter-open>).before(loc))
  let base-sel = if chs.len() > 0 {
    selector(<margin-mark>).after(chs.last().location())
  } else {
    selector(<margin-mark>)
  }
  let prev = query(base-sel.before(loc)).filter(m => m.location().page() == pg-num)
  let page-all = query(base-sel).filter(m => m.location().page() == pg-num)
  let idx = prev.len()
  let y = if idx < page-all.len() {
    let marks = page-all.map(m => (want: m.value.want, h: m.value.h, lim: m.value.lim))
    _margin-layout-page(marks, safe-top).at(idx)
  } else {
    let cur-bot = safe-top - 7pt
    for m in prev {
      let st = _margin-step(cur-bot, m.value.want, m.value.h, safe-top, m.value.lim)
      cur-bot = st.bot
    }
    _margin-step(cur-bot, want-y, item-h, safe-top, bot-lim).y
  }
  (y: y, prev: prev)
}

// The printed page turns here: its number in the outer margin and, mid-text, a hairline at the place.
#let pm(n, hair: true) = box(width: 0pt, {
  if hair { place(dx: -0.2pt, dy: -0.72em, line(angle: 90deg, length: 0.86em, stroke: 0.35pt + luma(150))) }
  context {
    let loc = here()
    let pos = loc.position()
    let recto = calc.odd(pos.page)
    let wide-pg = page.width > 6.5in
    let out-m = if wide-pg { 0.6in } else { 1.02in }
    let gap = if wide-pg { 0.06in } else { 0.16in }
    let safe-top = if wide-pg { 0.56in } else { 0.86in }
    let bot-lim = page.height - (if wide-pg { 0.36in } else { 0.85in })
    let shift-pt = (-0.66em).to-absolute()
    let pm-box = if wide-pg {
      box(width: 0.46in, align(if recto { left } else { right }, text(size: 7.2pt, fill: luma(105), number-type: "lining", n)))
    } else {
      box(width: 0.55in, align(if recto { left } else { right }, text(size: 7.2pt, fill: luma(105), number-type: "lining", n)))
    }
    let sz = measure(pm-box)
    let want-y = pos.y + shift-pt
    let slot = _margin-slot(loc, pos.page, want-y, sz.height, bot-lim, safe-top)
    let pm-w = if wide-pg { 0.46in } else { 0.55in }
    let x = if recto { page.width - out-m + gap - pos.x } else { out-m - gap - pm-w - pos.x }
    place(dx: x, dy: slot.y - pos.y, pm-box)
    [#metadata((want: want-y, h: sz.height, lim: bot-lim, locus: "")) <margin-mark>]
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
#let chapter(label, title, runhead, title-body: none) = {
  pagebreak(weak: true)
  v(1.5in)
  [#metadata(runhead) <chapter-open>]
  if label != "" {
    align(center, text(size: 9pt, tracking: 0.22em, number-type: "lining", upper(label)))
    v(0.5em)
  }
  {
    let disp = if title-body != none { title-body } else { title }
    show heading.where(level: 1): _ => align(center, block(width: 85%, text(size: 19pt, hyphenate: false,
      par(justify: false, leading: 0.4em, disp))))
    heading(level: 1, outlined: true, bookmarked: true)[#(if label != "" [#label — #title] else [#title])]
  }
  v(0.4em)
  align(center, line(length: 1.4em, stroke: 0.4pt + luma(140)))
  v(1.6em)
}
#let title-leaf(body) = {
  pagebreak(weak: true)
  [#metadata("") <chapter-open>]
  v(0.85in)
  set par(justify: false, first-line-indent: 0pt, leading: 0.55em, spacing: 0.85em)
  set text(hyphenate: false)
  align(center, block(width: 86%, body))
}
#let opening(body) = par(first-line-indent: 0pt, body)
#let glossary-item(body) = par(first-line-indent: 0pt, hanging-indent: 1.3em, body)
#let subhead(body) = block(above: 1.3em, below: 0.8em, sticky: true, align(center, text(size: 10.2pt, tracking: 0.06em, body)))
#let quote-block(body) = pad(left: 1.3em, right: 1.3em, top: 0.15em, bottom: 0.15em,
  text(size: 10.4pt, par(first-line-indent: 0pt, body)))
#let side-note(body, role: "gloss", key: "", indent-after: false, force-cutin: false) = { let cutin = block(above: 0.45em, below: 0.25em, sticky: true, pad(left: 1.3em, text(size: 8.2pt, style: if role == "locus" { "normal" } else { "italic" }, fill: luma(65), par(first-line-indent: 0pt, hanging-indent: 0pt, leading: 0.48em, justify: false, if role == "locus" { smallcaps(body) } else { body }))));
  if force-cutin {
    cutin
    if indent-after { h(1.1em) }
  } else {
    box(width: 0pt, context {
      let loc = here()
      let pos = loc.position()
      let wide-pg = page.width > 6.5in
      let safe-top = if wide-pg { 0.56in } else { 0.86in }
      let bot-lim = page.height - (if wide-pg { 0.36in } else { 0.85in })
      let recto = calc.odd(pos.page)
      let out-m = if wide-pg { 0.6in } else { 1.02in }
      let gap = if wide-pg { 0.06in } else { 0.14in }
      let box-w = if wide-pg { 0.46in } else { 0.76in }
      let shift-pt = (-0.58em).to-absolute()
      let note-face = if role == "locus" {
        text(size: 6.8pt, style: "normal", tracking: 0.04em, fill: luma(85), number-type: "lining", hyphenate: true, smallcaps(body))
      } else {
        text(size: 7.0pt, style: "italic", fill: luma(65), hyphenate: true, body)
      }
      let note-par = align(if recto { left } else { right }, {
        set par(leading: 0.42em, spacing: 0.58em, first-line-indent: 0pt, hanging-indent: 0pt, justify: false)
        note-face
      })
      let sz = measure(width: box-w, note-par)
      let want-y = pos.y + shift-pt
      let slot = _margin-slot(loc, pos.page, want-y, sz.height, bot-lim, safe-top)
      if role == "locus" and key != "" and slot.prev.any(m => m.value.locus == key) {
        []
      } else {
        let x = if recto { page.width - out-m + gap - pos.x } else { out-m - gap - box-w - pos.x }
        place(dx: x, dy: slot.y - pos.y, box(width: box-w, note-par))
        [#metadata((want: want-y, h: sz.height, lim: bot-lim, locus: key)) <margin-mark>]
      }
    })
  }
}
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
#let book-table(size, cols, wide, cap, body, page-w: none, page-h: 8.5in, prefix: []) = {
  let t = {
    if prefix != [] { prefix }
    set text(size: size * 1pt, number-type: "lining", number-width: "tabular", hyphenate: true)
    set par(justify: false, first-line-indent: 0pt, leading: 0.4em)
    if cap != [] { block(below: 0.5em, sticky: true, align(center, text(size: (size + 0.8) * 1pt, cap))) }
    align(center, body)
  }
  if page-w != none {
    page(width: page-w, height: page-h, margin: (x: 0.6in, top: 0.6in, bottom: 0.65in), header: none, t)
  } else if wide == "wide" {
    page(width: 9in, height: 6in, margin: (x: 0.6in, top: 0.6in, bottom: 0.65in), header: none, t)
  } else {
    block(above: 1.2em, below: 1.2em, width: 100%, t)
  }
}
#let list-item(body) = pad(left: 1.2em, par(first-line-indent: 0pt, hanging-indent: 1em, body))
#let toc-line(body) = par(first-line-indent: 0pt, hanging-indent: 1.5em, justify: false, text(size: 10pt, body))
#let index-line(body) = par(first-line-indent: 0pt, hanging-indent: 1.2em, justify: false, spacing: 0.3em, body)
#let index-sub(level, body) = pad(left: level * 1.05em, par(first-line-indent: 0pt, hanging-indent: 1.0em, justify: false, spacing: 0.22em, body))
#let index-alpha(body) = block(above: 0.85em, below: 0.3em, sticky: true, align(center, text(size: 10pt, tracking: 0.1em, body)))
#let book-index(body) = { set text(size: 9pt); columns(2, gutter: 1.6em, body) }
#let missing(body) = block(above: 1em, below: 1em, align(center, text(size: 9pt, style: "italic", fill: luma(80), body)))
#let end-notes(body) = {
  v(1.6em)
  line(length: 22%, stroke: 0.35pt + luma(120))
  set text(size: 8.6pt)
  set par(first-line-indent: 0pt, spacing: 0.5em)
  body
}
#let fn-side-note(body) = text(size: 8pt, style: "italic", fill: luma(70), body)
#let fn-subhead(body) = block(above: 0.55em, below: 0.25em, sticky: true,
  text(size: 8.6pt, style: "italic", par(first-line-indent: 0pt, hanging-indent: 0pt, justify: false, body)))
#let fn-para(body) = block(above: 0.48em, below: 0.25em,
  par(first-line-indent: 0pt, hanging-indent: 0pt, leading: 0.58em, body))
#let fn-verse(lines) = block(above: 0.45em, below: 0.4em, pad(left: 1.1em, {
  set par(justify: false, first-line-indent: 0pt, hanging-indent: 1em, spacing: 0.35em)
  for l in lines { par(l) }
}))
#let fn-plate(src, cap, alt) = block(above: 0.55em, below: 0.5em, width: 100%, {
  align(center, layout(avail => {
    let max-w = avail.width * 0.96
    let nat = measure(image(src, width: max-w))
    if nat.height > 2.2in { image(src, width: max-w, height: 2.2in, fit: "contain", alt: alt) }
    else { image(src, width: max-w, alt: alt) }
  }))
  if cap != [] {
    block(above: 0.3em, align(center, text(size: 8pt, par(first-line-indent: 0pt, hanging-indent: 0pt, justify: false, cap))))
  }
})
#let fn-table(size, cap, body) = block(above: 0.65em, below: 0.55em, width: 100%, {
  set text(size: size * 1pt, number-type: "lining", number-width: "tabular", hyphenate: true)
  set par(justify: false, first-line-indent: 0pt, hanging-indent: 0pt, leading: 0.38em)
  if cap != [] { block(below: 0.3em, sticky: true, align(center, text(size: (size + 0.4) * 1pt, cap))) }
  align(center, body)
})
"""

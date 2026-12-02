"""The whole book as one web page you can save: a single self-contained HTML file (D61).

Everything it needs is inside it: the text, the stylesheet, and the house face cut to the letters this
book uses. No scripts and no outside requests except the book's plates, which load from akshara.ink
(embedding every plate would make some files tens of megabytes). It reads on a phone and a desk,
follows the reader's light or dark setting, and prints decently.
"""

from __future__ import annotations

import base64
import html
import re
from pathlib import Path
from typing import Any

from akshara.compiler.house_type import (
    FONT_STACK,
    aux_font_face_css,
    font_face_css,
    subset_aux_woff2,
    subset_woff2,
)
from akshara.compiler.index_links import collect_folio_targets, infer_book_volume
from akshara.compiler.reading_html import chapter_html, esc, runs_html
from akshara.compiler.toc_links import collect_toc_folio_targets

SITE = "https://akshara.ink"

_CSS_TEMPLATE = """
:root{--paper:#fdfcf9;--ink:#1d1b18;--ink2:#5d574f;--ink3:#8d857a;--rule:#dcd6ca;--accent:#6d2a2a;color-scheme:light dark}
@media (prefers-color-scheme:dark){:root{--paper:#191816;--ink:#e6e1d8;--ink2:#b0a99d;--ink3:#857e73;--rule:#3a3631;--accent:#d9a3a3}}
html{background:var(--paper);color:var(--ink);-webkit-text-size-adjust:100%}
body{margin:0;font:400 clamp(1.15rem,0.95rem + 0.6vw,1.32rem)/1.55 __FONT_STACK__;
  font-variant-numeric:oldstyle-nums proportional-nums;font-kerning:normal;hyphens:auto;hanging-punctuation:first allow-end}
main,header.book{max-width:33em;margin:0 auto;padding:0 1.25rem;position:relative}
a{color:inherit;text-decoration-color:var(--rule);text-underline-offset:.18em}a:hover{text-decoration-color:var(--accent)}
.skip{position:absolute;left:-999px}.skip:focus{left:1rem;top:1rem;background:var(--paper);padding:.4em .7em}
header.book{text-align:center;padding:16vh 1.25rem 10vh}
header.book p{text-align:center;margin:0}
.series{font-size:.78em;letter-spacing:.2em;text-transform:uppercase;color:var(--ink2);margin-bottom:2.6em!important}
header.book h1{font-weight:400;font-size:2.35em;line-height:1.12;margin:0 0 .5em;text-wrap:balance;hyphens:none}
.sub{font-style:italic;color:var(--ink2);max-width:24em;margin:0 auto 2.4em!important;text-wrap:balance}
.by{font-size:.72em;letter-spacing:.22em;color:var(--ink3)}
.au{font-variant-caps:all-small-caps;letter-spacing:.1em;font-size:1.15em;margin:.3em 0 3em!important}
.imp{font-size:.85em;color:var(--ink2)}
.about{font-size:.8em;line-height:1.5;color:var(--ink2);border-top:1px solid var(--rule);border-bottom:1px solid var(--rule);padding:1.2em 0;margin:0 0 4em}
.about h2{font-weight:400;font-size:.85em;letter-spacing:.2em;text-transform:uppercase;margin:1.2em 0 .5em;color:var(--ink3)}
.about h2:first-child{margin-top:0}.about p{margin:0 0 .6em;overflow-wrap:anywhere}
nav.toc h2{font-weight:400;font-size:.78em;letter-spacing:.22em;text-transform:uppercase;text-align:center;margin:0 0 1.4em;color:var(--ink2)}
nav.toc ol{list-style:none;padding:0;margin:0 0 6em}
nav.toc li{display:flex;gap:.6em;align-items:baseline;margin:.35em 0}
nav.toc a{text-decoration:none}nav.toc a:hover{text-decoration:underline}
nav.toc .lb{color:var(--ink3);min-width:3.4em;font-size:.82em;letter-spacing:.04em;flex:none}
.chapter{margin:0 0 7em;scroll-margin-top:2em}
.chapter .label{text-align:center;font-size:.72em;letter-spacing:.24em;color:var(--ink2);margin:0 0 .6em;font-variant-numeric:lining-nums;text-transform:uppercase}
.chapter h2{font-weight:400;font-size:1.85em;line-height:1.15;text-align:center;margin:0;text-wrap:balance;hyphens:none}
hr.orn{border:0;border-top:1px solid var(--ink3);width:1.6em;margin:1.1em auto 2.4em}
h3{font-weight:400;font-size:1em;text-align:center;letter-spacing:.06em;margin:2.2em 0 1em}
main p{margin:0;text-align:left}
main p+p{text-indent:1.15em}
p.imprint{text-align:center;text-indent:0!important}
.sc{font-variant-caps:small-caps;letter-spacing:.02em}.sca{font-variant-caps:all-small-caps;letter-spacing:.03em}
.unclear{border-bottom:1px dashed var(--accent);background:rgba(110,36,43,.06)}
b,strong{font-weight:700}
blockquote{margin:1em 0 1em 1.4em;font-size:.95em}
blockquote p{text-indent:0!important}
blockquote.epi{margin:0 0 2em;color:var(--ink2)}
.stanza{margin:1.2em 0 1.2em clamp(1.2em,var(--vi,2ch),9em);text-indent:0!important;hyphens:none}
.stanza br{display:none}
.stanza .l{display:block;padding-left:1.5em;text-indent:-1.5em}
.stanza .sn{display:block;font-size:.78em;color:var(--ink3);margin-bottom:.35em;letter-spacing:.04em}
.stanza+p,h3+p,blockquote+p,.table-wrap+p,figure+p{text-indent:0!important}
p.li{padding-left:1.4em;text-indent:-1.4em!important;margin:.3em 0}
p.glossary-entry{padding-left:1.4em;text-indent:-1.4em!important;margin:.22em 0;break-inside:avoid}
.frontmatter-monument{padding-top:1.5em;text-align:center}
.frontmatter-monument p,.frontmatter-monument h3{text-align:center;text-indent:0!important;margin:.45em 0}
p.toc{padding-left:1.5em;text-indent:-1.5em!important;font-size:.92em;margin:.15em 0}
p.toc-linked{display:flex;align-items:baseline;gap:.4em;padding-left:0;text-indent:0!important;font-size:.92em;margin:.2em 0}
p.toc-linked .toc-leader{flex:1 1 1.4em;border-bottom:1px dotted var(--rule);margin:0 .15em;transform:translateY(-.2em)}
p.toc-linked .toc-pg{flex:none;font-variant-numeric:lining-nums tabular-nums;text-decoration:none}
p.toc-linked .toc-pg:hover{text-decoration:underline}
p.toc-col-head{text-align:right;font-size:.76em;letter-spacing:.14em;text-transform:uppercase;color:var(--ink3);padding-left:0;text-indent:0!important}
ul.index{list-style:none;padding:0;margin:0;font-size:.9em;columns:2 14em;column-gap:2em}
ul.index li{padding-left:1.2em;text-indent:-1.2em;margin:0 0 .15em;break-inside:avoid}
ul.index-sub{list-style:none;padding:0 0 0 1.1em;margin:.08em 0 .12em;text-indent:0}
ul.index-sub li{padding-left:1em;text-indent:-1em;margin:0 0 .1em;break-inside:avoid}
ul.index li.index-alpha{text-align:center;text-indent:0;padding-left:0;margin:.9em 0 .3em;letter-spacing:.1em;break-after:avoid}
ul.index a.index-folio-link{text-decoration:none}ul.index a.index-folio-link:hover{text-decoration:underline}
.missing{font-style:italic;color:var(--ink2);text-align:center;font-size:.9em;margin:1em 0}
aside.side{font-size:.82em;font-style:italic;color:var(--ink2);margin:.6em 0 .3em 1.4em}
figure{margin:2em 0}figure img{display:block;max-width:100%;height:auto;margin:0 auto}
@media (prefers-color-scheme:dark){figure img{background:#ece8df;padding:.35rem;border-radius:2px;filter:brightness(.92)}}
figcaption{font-size:.82em;color:var(--ink2);text-align:center;margin-top:.6em}
.table-wrap{overflow-x:auto;margin:1.6em 0;font-variant-numeric:lining-nums tabular-nums}
.table-wrap[data-wide="1"]{font-size:.85em}.table-wrap[data-wide="2"]{font-size:.72em}
table{border-collapse:collapse;margin:0 auto;font-size:.86em;line-height:1.3;border-top:1px solid var(--ink3);border-bottom:1px solid var(--ink3)}
caption{font-size:1.05em;margin-bottom:.5em;color:var(--ink2)}
th{font-weight:400;border-bottom:1px solid var(--rule);padding:.35em .5em;text-align:left;vertical-align:bottom}
td{padding:.22em .5em;vertical-align:top}
td.num,th.num{text-align:right;white-space:nowrap}
tr.total td,tr.subtotal td{font-style:italic;border-top:1px solid var(--rule)}
a.nref{font-size:.68em;vertical-align:.5em;line-height:0;text-decoration:none;color:var(--accent);padding:0 .08em;font-variant-numeric:lining-nums}
.pg{display:inline-block;width:0;overflow:visible;white-space:nowrap}
.pg::before{content:"";display:inline-block;width:1px;height:.8rem;background:var(--rule);vertical-align:-.05rem;margin:0 1px}
.pg.pb::before{display:none}
/* Wide screens: the printed page number in the margin, level with the line where the page turned. */
@media (min-width:52em){.pg::after{content:attr(data-n);position:absolute;left:calc(100% + 0.9rem);font-size:.8rem;color:var(--ink2);font-variant-numeric:lining-nums}}
aside.notes{margin-top:2.6em;border-top:1px solid var(--rule);padding-top:1em;font-size:.82em;line-height:1.45;color:var(--ink2)}
aside.notes ol{list-style:none;padding:0;margin:0}
aside.notes li{margin:.5em 0;padding-left:1.4em;text-indent:-1.4em}
aside.notes li p{text-indent:0!important;margin:.35em 0}
aside.notes .fn-lead{text-indent:-1.4em!important;margin-top:0}
aside.notes .fn-side{font-style:italic;color:var(--ink3);margin:.3em 0 .15em}
aside.notes .fn-head{font-style:italic;margin:.55em 0 .2em}
aside.notes .table-wrap,aside.notes figure{margin:.75em 0;text-indent:0}
aside.notes li:target{color:var(--ink)}
aside.notes .nm{color:var(--accent);display:inline-block;min-width:1.2em;text-indent:0}
aside.notes a[role=doc-backlink]{text-decoration:none;color:var(--ink3)}
footer.colophon{max-width:33em;margin:0 auto;padding:3em 1.25rem 6em;font-size:.78em;color:var(--ink3);text-align:center}
:target{scroll-margin-top:30vh}
@media print{:root{--paper:#fff;--ink:#000;--ink2:#444;--ink3:#666;--rule:#ccc;--accent:#000}html,body{background:#fff;color:#000}
  body{font-size:11pt}header.book{break-after:page}.chapter{break-before:page;margin:0}nav.toc{break-after:page}
  .pg::before{display:none}.unclear{background:none}figure img{background:none;padding:0;filter:none}a{text-decoration:none}@page{size:A5;margin:18mm 16mm 20mm}}
"""
CSS = _CSS_TEMPLATE.replace("__FONT_STACK__", FONT_STACK)


def render_onepage_html(reading_doc: dict[str, Any], out_path: str | Path) -> dict[str, Any]:
    """Write the one-page edition to `out_path` and return its path and size."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    front = reading_doc["front"]
    book_id = str(reading_doc["book_id"])
    lang = str((reading_doc.get("metadata") or {}).get("language") or "en")
    figure_url = f"{SITE}/figures/{book_id}"
    sections = list(reading_doc.get("sections") or [])
    book_emitted_pages: set[int] = set()
    chapters: list[tuple[str, str, str]] = []
    link_chapter_snaps: list[tuple[int, dict[str, Any], set[int]]] = []
    for idx, sec in enumerate(sections):
        has_links = any(n.get("kind") in {"index_entry", "toc_entry"} for n in sec.get("nodes") or [])
        before_snap = set(book_emitted_pages) if has_links else set()
        chapters.append(
            chapter_html(
                sec,
                xhtml=False,
                figure_src=lambda src: f"{figure_url}/{src.split('/')[-1]}",
                emitted_page_nums=book_emitted_pages,
            )
        )
        if has_links:
            link_chapter_snaps.append((idx, sec, before_snap))
    if link_chapter_snaps:
        raw_targets = collect_folio_targets(sections)
        filtered_targets = {k: v for k, v in raw_targets.items() if v[1] in book_emitted_pages}
        raw_toc_targets = collect_toc_folio_targets(sections)
        filtered_toc_targets = {k: v for k, v in raw_toc_targets.items() if v[1] in book_emitted_pages}
        if filtered_targets or filtered_toc_targets:
            book_vol = infer_book_volume(reading_doc)
            for idx, sec, before_snap in link_chapter_snaps:
                chapters[idx] = chapter_html(
                    sec,
                    xhtml=False,
                    figure_src=lambda src: f"{figure_url}/{src.split('/')[-1]}",
                    emitted_page_nums=set(before_snap),
                    folio_targets=filtered_targets,
                    toc_folio_targets=filtered_toc_targets,
                    book_volume=book_vol,
                    build_index_href=lambda _slug, pnum: f"#page-{pnum}",
                )
    labels = [str(s.get("display_label") or "") for s in sections]
    toc = "".join(
        f'<li><span class="lb">{esc(lb)}</span><a href="#{sid}">{esc(title)}</a></li>'
        for lb, (sid, title, _) in zip(labels, chapters, strict=False)
    )
    body = "\n".join(h for _, _, h in chapters)
    clean_authors = [str(a).strip() for a in front["authors"] if str(a).strip()]
    authors = ", ".join(clean_authors)
    about = "".join(f"<p>{runs_html(p)}</p>" for p in front["about"])
    source = "".join(f"<p>{runs_html(p)}</p>" for p in front["source"])
    visible = (
        html.unescape(re.sub(r"<[^>]+>", "", body))
        + front["title"]
        + front["title"].upper()
        + front["subtitle"]
        + authors
        + authors.upper()
        + front["imprint"]
        + "".join(labels)
        + "".join(lb.upper() for lb in labels)
        + "".join(title for _, title, _ in chapters)
        + "".join(re.findall(r'data-n="([^"]+)"', body))
        + "Akshara BY About Akshara The source Contents Skip to contents Set in EB Garamond This book at Akshara, a library of India’s public-domain books."
    )
    visible += "".join(t for p in front["about"] + front["source"] for t, _ in p)
    fonts = font_face_css(
        {
            style: "data:font/woff2;base64," + base64.b64encode(data).decode("ascii")
            for style, data in subset_woff2(visible).items()
        }
    )
    aux_fonts = aux_font_face_css(
        {
            slug: "data:font/woff2;base64," + base64.b64encode(data).decode("ascii")
            for slug, data in subset_aux_woff2(visible).items()
        }
    )
    if aux_fonts:
        fonts = f"{fonts}\n{aux_fonts}"
    year = esc(front["year"])
    title_au = f" — {esc(authors)}" if authors else ""
    au_block = f'<p class="by">BY</p>\n<p class="au">{esc(authors)}</p>\n' if authors else ""
    page = f"""<!doctype html>
<html lang="{esc(lang)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(front["title"])}{title_au}{f" ({year})" if year else ""} · Akshara</title>
<meta name="description" content="{esc(front["subtitle"] or front["title"])}. The whole book on one page, from Akshara.">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; font-src data:; img-src {SITE}">
<link rel="canonical" href="{esc(front["book_url"])}">
<style>{fonts}
{CSS}</style>
</head>
<body>
<a class="skip" href="#contents">Skip to contents</a>
<header class="book">
<p class="series">Akshara</p>
<h1>{esc(front["title"])}</h1>
{f'<p class="sub">{esc(front["subtitle"])}</p>' if front["subtitle"] else ""}
{au_block}<p class="imp">{esc(front["imprint"])}{"<br>" + year if year else ""}</p>
</header>
<main>
<section class="about" aria-label="About this edition"><h2>About Akshara</h2>{about}<h2>The source</h2>{source}</section>
<nav class="toc" id="contents" aria-label="Contents"><h2>Contents</h2><ol>{toc}</ol></nav>
{body}
</main>
<footer class="colophon">Set in EB Garamond. <a href="{esc(front["book_url"])}">This book at Akshara</a>, a library of India’s public-domain books.</footer>
</body>
</html>
"""
    out.write_text(page, encoding="utf-8")
    return {"html_path": str(out), "bytes": out.stat().st_size}

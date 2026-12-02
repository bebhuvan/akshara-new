"""EPUB 3 from the reading copy (D41 standards, D61 design).

- One XHTML document per section, its markup shared with the one-page edition (`reading_html`)
- A cover, a title page, and a page on Akshara and the source before the book
- The house face cut to the letters the book uses; the reader's own settings left alone
- Pop-up `<aside epub:type="footnote">` notes, `<nav epub:type="toc">`, landmarks and a page list of the
  printed pages, so "go to page" lands where the printed page turned
- Plates as progressive JPEGs; `ZIP_STORED` for payloads already compressed; every document checked as XML
"""

from __future__ import annotations

import html
import io
import re
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat

from akshara.compiler.covers import rasterize_cover_svg_to_png
from akshara.compiler.house_type import (
    FONT_STACK,
    aux_font_face_css,
    font_face_css,
    subset_aux_woff2,
    subset_woff2,
)
from akshara.compiler.index_links import collect_folio_targets, infer_book_volume
from akshara.compiler.reading_html import chapter_html, runs_html
from akshara.compiler.toc_links import collect_toc_folio_targets
from akshara.core import licence
from akshara.core.paths import RepoPaths

_STORED_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".gif", ".otf", ".ttf", ".woff", ".woff2"})
_DETERMINISTIC_EPUB_MODIFIED = "2026-01-01T00:00:00Z"
_DETERMINISTIC_ZIP_TIME = (2026, 1, 1, 0, 0, 0)


def _zip_write_deterministic(zf: zipfile.ZipFile, filename: str, payload: str | bytes, *, compress_type: int) -> None:
    info = zipfile.ZipInfo(filename=filename, date_time=_DETERMINISTIC_ZIP_TIME)
    info.compress_type = compress_type
    info.external_attr = 0o644 << 16
    zf.writestr(info, payload.encode("utf-8") if isinstance(payload, str) else payload, compress_type=compress_type)


def _rasterize_cover_svg_to_png(svg_path: Path, *, target_width: int = 1000) -> bytes | None:
    return rasterize_cover_svg_to_png(
        svg_path,
        width=target_width,
        height=round(target_width * 1.5),
    )


_DETAIL_PLATE_LABEL_RE = re.compile(
    r"\b(?:maps?|charts?|plans?|atlas|diagrams?|inscriptions?|colophons?|facsimiles?|genealog\w*|tables?)\b",
    re.I,
)
_CORPORATE_AUTHOR_RE = re.compile(
    r"\b(?:office|commission|committee|department|government|ministry|board|society|company|council|parliament|bureau|press|university)\b",
    re.I,
)


def _transcode_plate_to_epub_jpeg(disk_file: Path, *, is_map_or_wide: bool = False) -> bytes:
    with Image.open(disk_file) as raw:
        if raw.mode in {"RGBA", "LA"} or (raw.mode == "P" and "transparency" in raw.info):
            bg = Image.new("RGB", raw.size, (255, 255, 255))
            rgba = raw.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[3])
            img: Image.Image = bg
        elif raw.mode == "L":
            img = raw.copy()
        else:
            img = raw.convert("RGB")

        if img.mode == "RGB":
            hsv_s = ImageStat.Stat(img.convert("HSV")).mean[1]
            if hsv_s < 12.0:
                img = img.convert("L")

        long_side = max(img.size)
        short_side = max(1, min(img.size))
        aspect = long_side / float(short_side)
        is_detail = is_map_or_wide or aspect >= 1.8
        max_dim = 1600 if is_detail else 1000
        if is_detail and long_side > max_dim:
            projected_short = short_side * (max_dim / float(long_side))
            min_short_floor = min(short_side, 320)
            if projected_short < min_short_floor:
                max_dim = min(
                    long_side, max(max_dim, min(2200, round(long_side * (min_short_floor / float(short_side)))))
                )
        jpeg_quality = 74 if is_detail else 68

        if long_side > max_dim:
            scale = max_dim / float(long_side)
            img = img.resize(
                (max(1, round(img.width * scale)), max(1, round(img.height * scale))),
                Image.Resampling.LANCZOS,
            )
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=jpeg_quality, optimize=True, progressive=True)
        return buf.getvalue()


def render_epub3(
    ast_doc: dict[str, Any],
    out_epub_path: str | Path,
    *,
    cover_png_path: str | Path | None = None,
    cover_svg_path: str | Path | None = None,
    figures_dir: str | Path | None = None,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    """Package the reading copy as EPUB 3: cover, title page, About Akshara and the source, then the book."""
    _ = paths or RepoPaths.from_root()
    out_epub = Path(out_epub_path)
    out_epub.parent.mkdir(parents=True, exist_ok=True)

    meta = ast_doc["metadata"]
    front = ast_doc["front"]
    lang = str(meta.get("language") or "en")
    book_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"https://akshara.ink/books/{ast_doc['book_id']}"))
    modified_iso = _DETERMINISTIC_EPUB_MODIFIED

    manifest_items: list[tuple[str, str, str, str]] = [
        ("css", "styles/epub.css", "text/css", ""),
        ("nav", "nav.xhtml", "application/xhtml+xml", "nav"),
    ]
    spine_ids: list[str] = []
    xhtml_payloads: dict[str, str] = {}
    binary_payloads: dict[str, bytes] = {}

    cover_png = Path(cover_png_path) if cover_png_path and Path(cover_png_path).is_file() else None
    cover_bytes = cover_png.read_bytes() if cover_png else None
    if cover_bytes is None and cover_svg_path and Path(cover_svg_path).is_file():
        cover_bytes = _rasterize_cover_svg_to_png(Path(cover_svg_path))
    if cover_bytes is not None:
        binary_payloads["images/cover.png"] = cover_bytes
        manifest_items.append(("cover-img", "images/cover.png", "image/png", "cover-image"))
        xhtml_payloads["text/cover.xhtml"] = _build_cover_xhtml(
            meta["title"], cover_img_rel="../images/cover.png", lang=lang
        )
        manifest_items.append(("cover-page", "text/cover.xhtml", "application/xhtml+xml", ""))
        spine_ids.append("cover-page")

    # Plates as progressive JPEGs, which every e-reader shows.
    epub_fig_href_by_name: dict[str, str] = {}
    if figures_dir and Path(figures_dir).is_dir():
        for idx, fig in enumerate(ast_doc.get("figures_index") or [], start=1):
            src = fig.get("image_src")
            if not src:
                continue
            fname = Path(str(src)).name
            disk_file = Path(figures_dir) / fname
            if not disk_file.is_file() or fname in epub_fig_href_by_name:
                continue
            alt_or_cap = f"{fig.get('alt_text') or ''} {fig.get('caption_plain') or ''}"
            rel_href = f"figures/{Path(fname).stem}.jpg"
            binary_payloads[rel_href] = _transcode_plate_to_epub_jpeg(
                disk_file, is_map_or_wide=bool(_DETAIL_PLATE_LABEL_RE.search(alt_or_cap))
            )
            manifest_items.append((f"fig-res-{idx:03d}", rel_href, "image/jpeg", ""))
            epub_fig_href_by_name[fname] = rel_href

    def figure_src(image_src: str) -> str | None:
        href = epub_fig_href_by_name.get(Path(image_src).name)
        return f"../{href}" if href else None

    xhtml_payloads["text/title.xhtml"] = _xhtml_page("Title page", _title_page_body(front), lang, "titlepage")
    xhtml_payloads["text/about.xhtml"] = _xhtml_page("About this edition", _about_body(front), lang, "frontmatter")
    for item_id, href in (("title-page", "text/title.xhtml"), ("about-page", "text/about.xhtml")):
        manifest_items.append((item_id, href, "application/xhtml+xml", ""))
        spine_ids.append(item_id)

    page_anchors_global: list[tuple[str, str, str]] = []
    emitted_by_slug: dict[str, set[int]] = {}
    link_secs: list[tuple[dict[str, Any], str]] = []
    for s_idx, sec in enumerate(ast_doc["sections"], start=1):
        item_id = f"chap-{s_idx:03d}"
        href = f"text/{sec['slug']}.xhtml"
        emitted_here: set[int] = set()
        _, title, body = chapter_html(sec, xhtml=True, figure_src=figure_src, emitted_page_nums=emitted_here)
        emitted_by_slug[str(sec["slug"])] = emitted_here
        if any(n.get("kind") in {"index_entry", "toc_entry"} for n in sec.get("nodes") or []):
            link_secs.append((sec, href))
        chap_xhtml = _xhtml_page(title, body, lang, None)
        # Every spine document must be well-formed XML before it is packaged.
        ET.fromstring(chap_xhtml.encode("utf-8"))
        xhtml_payloads[href] = chap_xhtml
        manifest_items.append((item_id, href, "application/xhtml+xml", ""))
        spine_ids.append(item_id)
        for pid, folio in re.findall(
            r'<span id="([^"]+)" class="pg[^"]*" epub:type="pagebreak"[^>]*data-n="([^"]*)"', body
        ):
            page_anchors_global.append((href, pid, html.unescape(folio)))

    if link_secs:
        raw_targets = collect_folio_targets(ast_doc["sections"])
        filtered_targets = {k: v for k, v in raw_targets.items() if v[1] in emitted_by_slug.get(v[0], set())}
        toc_targets = collect_toc_folio_targets(ast_doc["sections"], allowed_pages_by_slug=emitted_by_slug)
        if filtered_targets or toc_targets:
            book_vol = infer_book_volume(ast_doc)
            for sec, href in link_secs:
                cur_slug = str(sec["slug"])
                _, title, body = chapter_html(
                    sec,
                    xhtml=True,
                    figure_src=figure_src,
                    emitted_page_nums=set(),
                    folio_targets=filtered_targets,
                    toc_folio_targets=toc_targets,
                    book_volume=book_vol,
                    build_index_href=lambda t_slug, pnum, cs=cur_slug: (
                        f"#page-{pnum}" if t_slug == cs else f"{t_slug}.xhtml#page-{pnum}"
                    ),
                )
                chap_xhtml = _xhtml_page(title, body, lang, None)
                ET.fromstring(chap_xhtml.encode("utf-8"))
                xhtml_payloads[href] = chap_xhtml

    has_cover = "cover-page" in spine_ids
    nav_xhtml = _build_nav_xhtml(meta["title"], ast_doc["sections"], page_anchors_global, lang, has_cover=has_cover)
    ET.fromstring(nav_xhtml.encode("utf-8"))
    xhtml_payloads["nav.xhtml"] = nav_xhtml

    section_chrome = "".join(
        f"{s.get('display_label') or ''}{s.get('display_title') or ''}{s.get('nav_title') or ''}{s.get('title') or ''}"
        for s in ast_doc.get("sections") or []
    )
    data_n_chars = "".join(folio for _, _, folio in page_anchors_global)
    visible = (
        "".join(html.unescape(re.sub(r"<[^>]+>", "", x)) for x in xhtml_payloads.values())
        + section_chrome
        + data_n_chars
        + str(meta.get("title") or "").upper()
        + "Contents Cover Title page About this edition BY"
    )
    font_urls: dict[str, str] = {}
    for style, data in subset_woff2(visible).items():
        name = f"fonts/garamond-{style}.woff2"
        binary_payloads[name] = data
        manifest_items.append((f"font-{style}", name, "font/woff2", ""))
        font_urls[style] = f"../{name}"
    aux_urls: dict[str, str] = {}
    for slug, data in subset_aux_woff2(visible).items():
        name = f"fonts/{slug}.woff2"
        binary_payloads[name] = data
        manifest_items.append((f"font-{slug}", name, "font/woff2", ""))
        aux_urls[slug] = f"../{name}"
    aux_css = aux_font_face_css(aux_urls)
    epub_css = (
        font_face_css(font_urls)
        + (f"\n{aux_css}" if aux_css else "")
        + "\n"
        + EPUB_CSS.replace("__FONT_STACK__", FONT_STACK)
    )

    opf_xml = _build_package_opf(
        book_uuid=book_uuid,
        meta=meta,
        edition_tier=ast_doc["edition_tier"],
        modified_iso=modified_iso,
        manifest_items=manifest_items,
        spine_ids=spine_ids,
        has_figures=bool(epub_fig_href_by_name),
        has_cover=has_cover,
        has_page_list=bool(page_anchors_global),
    )
    ET.fromstring(opf_xml.encode("utf-8"))

    tmp_epub = out_epub.with_suffix(".tmp.epub")
    with zipfile.ZipFile(tmp_epub, "w") as zf:
        # EPUB OCF: `mimetype` must be the first entry, stored uncompressed.
        _zip_write_deterministic(zf, "mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        _zip_write_deterministic(zf, "META-INF/container.xml", CONTAINER_XML, compress_type=zipfile.ZIP_DEFLATED)
        _zip_write_deterministic(zf, "EPUB/package.opf", opf_xml, compress_type=zipfile.ZIP_DEFLATED)
        _zip_write_deterministic(zf, "EPUB/styles/epub.css", epub_css, compress_type=zipfile.ZIP_DEFLATED)
        for rel_path, text_content in xhtml_payloads.items():
            _zip_write_deterministic(zf, f"EPUB/{rel_path}", text_content, compress_type=zipfile.ZIP_DEFLATED)
        for rel_path, raw_bytes in binary_payloads.items():
            ext = Path(rel_path).suffix.lower()
            comp = zipfile.ZIP_STORED if ext in _STORED_EXTENSIONS else zipfile.ZIP_DEFLATED
            _zip_write_deterministic(zf, f"EPUB/{rel_path}", raw_bytes, compress_type=comp)
    tmp_epub.replace(out_epub)

    return {
        "epub_path": str(out_epub),
        "spine_chapters": len(ast_doc["sections"]),
        "page_list_entries": len(page_anchors_global),
    }


def _xhtml_page(title: str, body: str, lang: str, epub_type: str | None) -> str:
    wrapped = f'<section epub:type="{epub_type}">{body}</section>' if epub_type else body
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{html.escape(lang)}" lang="{html.escape(lang)}">
<head>
  <meta charset="utf-8"/>
  <title>{html.escape(title)}</title>
  <link rel="stylesheet" type="text/css" href="../styles/epub.css"/>
</head>
<body>{wrapped}</body>
</html>
"""


def _title_page_body(front: dict[str, Any]) -> str:
    parts = [f'<h1 class="tp-title">{html.escape(front["title"])}</h1>']
    if front["subtitle"]:
        parts.append(f'<p class="tp-sub">{html.escape(front["subtitle"])}</p>')
    clean_authors = [str(a).strip() for a in front["authors"] if str(a).strip()]
    if clean_authors:
        parts.append('<p class="tp-by">BY</p>')
        parts.append(f'<p class="tp-au">{html.escape(", ".join(clean_authors))}</p>')
    imprint = html.escape(front["imprint"]) + (f"<br/>{html.escape(front['year'])}" if front["year"] else "")
    parts.append(f'<p class="tp-imp">{imprint}</p>')
    return f'<div class="titlepage">{"".join(parts)}</div>'


def _about_body(front: dict[str, Any]) -> str:
    about = "".join(f"<p>{runs_html(p)}</p>" for p in front["about"])
    source = "".join(f"<p>{runs_html(p)}</p>" for p in front["source"])
    return f'<div class="about"><h2>About Akshara</h2>{about}<h2>The source</h2>{source}</div>'


def _build_cover_xhtml(title: str, *, cover_img_rel: str = "../images/cover.png", lang: str = "en") -> str:
    lang_esc = html.escape(lang)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{lang_esc}" lang="{lang_esc}">
<head><meta charset="utf-8"/><title>{html.escape(title)}</title><link rel="stylesheet" type="text/css" href="../styles/epub.css"/></head>
<body class="cover-body"><section epub:type="cover" class="cover-wrap"><img role="doc-cover" src="{html.escape(cover_img_rel)}" alt="Cover: {html.escape(title)}"/></section></body>
</html>
"""


def _nav_section_label(s: dict[str, Any]) -> str:
    if s.get("is_title_leaf_frontmatter"):
        return str(s.get("nav_title") or "Original Title Leaf")
    lbl = str(s.get("display_label") or "").strip()
    ttl = str(s.get("nav_title") or s.get("display_title") or s["title"])
    return f"{lbl} — {ttl}" if lbl else ttl


def _build_nav_xhtml(
    title: str,
    sections: list[dict[str, Any]],
    page_anchors: list[tuple[str, str, str]],
    lang: str,
    *,
    has_cover: bool = False,
) -> str:
    toc_lis = "".join(
        f'<li><a href="text/{html.escape(s["slug"])}.xhtml">{html.escape(_nav_section_label(s))}</a></li>'
        for s in sections
    )
    landmark_items: list[str] = []
    if has_cover:
        landmark_items.append('<li><a epub:type="cover" href="text/cover.xhtml">Cover</a></li>')
    if sections:
        toc_sec = next(
            (
                s
                for s in sections
                if re.match(r"^(?:table\s+of\s+)?contents\b", str(s.get("title") or "").strip(), re.I)
            ),
            None,
        )
        if toc_sec is not None:
            landmark_items.append(
                f'<li><a epub:type="toc" href="text/{html.escape(toc_sec["slug"])}.xhtml">{html.escape(toc_sec["title"])}</a></li>'
            )
        body_sec = next(
            (s for s in sections if s.get("kind") not in {"frontmatter", "preface", "introduction"}),
            sections[0],
        )
        landmark_items.append(
            f'<li><a epub:type="bodymatter" href="text/{html.escape(body_sec["slug"])}.xhtml">{html.escape(body_sec["title"])}</a></li>'
        )
        seen_lm_kinds: set[str] = set()
        for s in sections:
            sk = str(s.get("kind") or "")
            if sk in {"preface", "introduction", "appendix", "index"} and sk not in seen_lm_kinds and s is not body_sec:
                seen_lm_kinds.add(sk)
                landmark_items.append(
                    f'<li><a epub:type="{sk}" href="text/{html.escape(s["slug"])}.xhtml">{html.escape(s["title"])}</a></li>'
                )
    landmarks_nav = (
        f'<nav epub:type="landmarks" hidden="hidden"><h2>Landmarks</h2><ol>{"".join(landmark_items)}</ol></nav>'
    )

    page_lis = "".join(
        f'<li><a href="{html.escape(href)}#{html.escape(pid)}">{html.escape(folio)}</a></li>'
        for href, pid, folio in page_anchors
    )
    page_nav = (
        f'<nav epub:type="page-list" role="doc-pagelist" hidden="hidden"><h2>Pages</h2><ol>{page_lis}</ol></nav>'
        if page_lis
        else ""
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{html.escape(lang)}" lang="{html.escape(lang)}">
<head><meta charset="utf-8"/><title>Contents — {html.escape(title)}</title><link rel="stylesheet" type="text/css" href="styles/epub.css"/></head>
<body>
  <nav epub:type="toc" role="doc-toc" id="toc"><h1>Contents</h1><ol>{toc_lis}</ol></nav>
  {landmarks_nav}
  {page_nav}
</body>
</html>
"""


def _invert_author_file_as(name: str) -> str:
    clean = name.strip()
    if (
        not clean
        or "," in clean
        or clean.lower() == "public domain"
        or _CORPORATE_AUTHOR_RE.search(clean)
        or bool(re.search(r"[A-Za-z]{4,}\.\s+[A-Z]", clean))
    ):
        return clean
    tokens = clean.split()
    if len(tokens) >= 2:
        return f"{tokens[-1]}, {' '.join(tokens[:-1])}"
    return clean


def _build_package_opf(
    *,
    book_uuid: str,
    meta: dict[str, Any],
    edition_tier: str,
    modified_iso: str,
    manifest_items: list[tuple[str, str, str, str]],
    spine_ids: list[str],
    has_figures: bool = False,
    has_cover: bool = False,
    has_page_list: bool = False,
) -> str:
    authors = list(meta.get("authors") or ["Public Domain"])
    creator_lines: list[str] = []
    for idx, author in enumerate(authors, start=1):
        cid = f"creator-{idx}"
        a_str = str(author)
        creator_lines.append(f'<dc:creator id="{cid}">{html.escape(a_str)}</dc:creator>')
        creator_lines.append(
            f'<meta refines="#{cid}" property="file-as">{html.escape(_invert_author_file_as(a_str))}</meta>'
        )
    creators_xml = "\n    ".join(creator_lines)

    extra_dc: list[str] = []
    pub_year = str(meta.get("publication_year") or "").strip()
    if pub_year.isdigit() and len(pub_year) == 4:
        extra_dc.append(f"<dc:date>{pub_year}</dc:date>")
    archive_id = str(meta.get("archive_id") or "").strip()
    imprint = str(meta.get("imprint") or "").strip()
    if archive_id:
        extra_dc.append(f'<dc:source id="src-id">https://archive.org/details/{html.escape(archive_id)}</dc:source>')
    elif imprint:
        extra_dc.append(f'<dc:source id="src-id">{html.escape(imprint)}</dc:source>')
    elif has_page_list:
        extra_dc.append('<dc:source id="src-id">Public Domain Archival Source</dc:source>')
    extra_dc.append(f"<dc:rights>{html.escape(licence.RIGHTS_SENTENCE)}</dc:rights>")
    for subj in list(meta.get("subjects") or []) + list(meta.get("regions") or []):
        s_clean = str(subj).strip()
        if s_clean:
            extra_dc.append(f"<dc:subject>{html.escape(s_clean)}</dc:subject>")

    a11y_lines: list[str] = [
        '<meta property="dcterms:conformsTo">EPUB Accessibility 1.1 - WCAG 2.0 Level AA</meta>',
        *(['<meta refines="#src-id" property="source-of">pagination</meta>'] if has_page_list else []),
        '<meta property="schema:accessMode">textual</meta>',
        *(['<meta property="schema:accessMode">visual</meta>'] if (has_figures or has_cover) else []),
        '<meta property="schema:accessModeSufficient">textual</meta>',
        *(['<meta property="schema:accessModeSufficient">textual,visual</meta>'] if (has_figures or has_cover) else []),
        '<meta property="schema:accessibilityFeature">structuralNavigation</meta>',
        '<meta property="schema:accessibilityFeature">tableOfContents</meta>',
        *(
            [
                '<meta property="schema:accessibilityFeature">pageNavigation</meta>',
                '<meta property="schema:accessibilityFeature">pageBreakMarkers</meta>',
            ]
            if has_page_list
            else []
        ),
        *(
            ['<meta property="schema:accessibilityFeature">alternativeText</meta>']
            if (has_figures or has_cover)
            else []
        ),
        '<meta property="schema:accessibilityHazard">none</meta>',
        '<meta property="schema:accessibilitySummary">Diplomatic historical edition with full structural navigation, semantic tables, print page-break markers, and descriptive text for archival illustrations.</meta>',
    ]
    extra_meta_xml = "\n    ".join(extra_dc + a11y_lines)

    manifest_xml = "\n    ".join(
        f'<item id="{html.escape(iid)}" href="{html.escape(href)}" media-type="{html.escape(mtype)}"'
        + (f' properties="{html.escape(props)}"' if props else "")
        + "/>"
        for iid, href, mtype, props in manifest_items
    )
    spine_xml = "\n    ".join(f'<itemref idref="{html.escape(sid)}"/>' for sid in spine_ids)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="pub-id">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="pub-id">urn:uuid:{book_uuid}</dc:identifier>
    <dc:title>{html.escape(str(meta.get("title") or ""))}</dc:title>
    <dc:language>{html.escape(str(meta.get("language") or "en"))}</dc:language>
    {creators_xml}
    <dc:publisher>Akshara Digital Library ({html.escape(edition_tier)})</dc:publisher>
    {extra_meta_xml}
    <meta property="dcterms:modified">{modified_iso}</meta>
  </metadata>
  <manifest>
    {manifest_xml}
  </manifest>
  <spine>
    {spine_xml}
  </spine>
</package>
"""


CONTAINER_XML = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="EPUB/package.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""

# The reader's own settings (margins, justification, size, its own fonts) are left alone: the
# stylesheet sets only what belongs to the book (D61).
EPUB_CSS = """
body { font-family: __FONT_STACK__; font-variant-numeric: oldstyle-nums; hyphens: auto; -epub-hyphens: auto; }
p { margin: 0; text-indent: 1.15em; }
p.first, header + hr + p, h3 + p, blockquote + p, .stanza + p, .table-wrap + p, figure + p, p.imprint { text-indent: 0; }
p.imprint { text-align: center; }
.chapter header { margin: 2.5em 0 0; }
.label { text-align: center; text-indent: 0; font-size: 0.72em; letter-spacing: 0.24em; text-transform: uppercase; margin: 0 0 0.5em; font-variant-numeric: lining-nums; }
h2 { font-weight: normal; font-size: 1.6em; line-height: 1.15; text-align: center; margin: 0; hyphens: none; -epub-hyphens: none; }
hr.orn { border: 0; border-top: 1px solid currentColor; opacity: 0.4; width: 1.6em; margin: 1em auto 2em; }
h3 { font-weight: normal; font-size: 1em; text-align: center; letter-spacing: 0.06em; margin: 2em 0 1em; }
.sc { font-variant: small-caps; } .sca { font-variant-caps: all-small-caps; letter-spacing: 0.03em; }
.unclear { border-bottom: 1px dashed rgba(110, 36, 43, 0.75); background: rgba(110, 36, 43, 0.06); }
b, strong { font-weight: 700; }
blockquote { margin: 1em 0 1em 1.4em; font-size: 0.95em; } blockquote p { text-indent: 0; }
blockquote.epi { margin: 0 0 1.6em; opacity: 0.85; }
.stanza { margin: 1.1em 0 1.1em 1.6em; text-indent: 0; hyphens: none; -epub-hyphens: none; page-break-inside: avoid; }
.stanza br { display: none; }
.stanza .l { display: block; padding-left: 1.5em; text-indent: -1.5em; }
.stanza .sn { display: block; font-size: 0.78em; opacity: 0.6; margin-bottom: 0.3em; }
p.li { padding-left: 1.4em; text-indent: -1.4em; margin: 0.3em 0; }
p.glossary-entry { padding-left: 1.4em; text-indent: -1.4em; margin: 0.22em 0; }
.frontmatter-monument { margin-top: 2em; text-align: center; }
.frontmatter-monument p, .frontmatter-monument h3 { text-align: center; text-indent: 0; margin: 0.45em 0; }
p.toc { padding-left: 1.5em; text-indent: -1.5em; font-size: 0.92em; }
p.toc-linked { display: flex; align-items: baseline; gap: 0.35em; padding-left: 0; text-indent: 0; font-size: 0.92em; margin: 0.2em 0; }
p.toc-linked .toc-leader { flex: 1 1 1.2em; border-bottom: 1px dotted currentColor; opacity: 0.38; margin: 0 0.15em; }
p.toc-linked .toc-pg { flex: none; font-variant-numeric: lining-nums tabular-nums; text-decoration: none; }
p.toc-col-head { text-align: right; font-size: 0.76em; letter-spacing: 0.14em; text-transform: uppercase; opacity: 0.7; padding-left: 0; text-indent: 0; }
ul.index { list-style: none; padding: 0; margin: 0; font-size: 0.9em; }
ul.index li { padding-left: 1.2em; text-indent: -1.2em; margin: 0 0 0.15em; }
ul.index-sub { list-style: none; padding: 0 0 0 1.1em; margin: 0.08em 0 0.12em; text-indent: 0; }
ul.index-sub li { padding-left: 1em; text-indent: -1em; margin: 0 0 0.1em; }
ul.index li.index-alpha { text-align: center; text-indent: 0; padding-left: 0; margin: 0.9em 0 0.3em; letter-spacing: 0.1em; page-break-after: avoid; }
ul.index a.index-folio-link { text-decoration: none; }
.pga { display: inline; }
.missing { font-style: italic; text-align: center; font-size: 0.9em; text-indent: 0; }
aside.side { font-size: 0.85em; font-style: italic; margin: 0.6em 0 0.3em 1.4em; }
figure { margin: 1.5em 0; text-align: center; page-break-inside: avoid; }
figure img, .cover-wrap img { max-width: 100%; max-height: 92vh; height: auto; }
figcaption { font-size: 0.85em; opacity: 0.85; margin-top: 0.4em; }
.table-wrap { margin: 1.4em 0; overflow-x: auto; font-variant-numeric: lining-nums tabular-nums; }
.table-wrap[data-wide="1"] { font-size: 0.85em; } .table-wrap[data-wide="2"] { font-size: 0.72em; }
table { border-collapse: collapse; margin: 0 auto; font-size: 0.86em; border-top: 1px solid currentColor; border-bottom: 1px solid currentColor; }
caption { margin-bottom: 0.4em; }
th { font-weight: normal; border-bottom: 1px solid rgba(128, 120, 112, 0.5); padding: 0.3em 0.45em; text-align: left; vertical-align: bottom; }
td { padding: 0.2em 0.45em; vertical-align: top; }
td.num, th.num { text-align: right; white-space: nowrap; }
tr.total td, tr.subtotal td { font-style: italic; border-top: 1px solid rgba(128, 120, 112, 0.5); }
a.nref { font-size: 0.7em; vertical-align: super; line-height: 0; text-decoration: none; font-variant-numeric: lining-nums; }
.pg { display: inline-block; width: 1px; height: 0.75em; margin: 0 1px; vertical-align: -0.05em; background: currentColor; opacity: 0.22; }
.pg.pb { display: none; }
section.notes { margin-top: 2em; font-size: 0.85em; } section.notes p { text-indent: 0; margin: 0.4em 0; }
section.notes .fn-side { font-style: italic; opacity: 0.8; margin: 0.35em 0 0.15em; }
section.notes .fn-head { font-style: italic; margin: 0.55em 0 0.2em; }
section.notes .fn-fig { margin: 0.7em 0; } section.notes .table-wrap { margin: 0.6em 0; }
.nm { display: inline-block; min-width: 1.2em; }
.titlepage { text-align: center; margin-top: 18%; }
.titlepage p { text-indent: 0; }
.tp-title { font-weight: normal; font-size: 2em; line-height: 1.15; margin: 0 0 0.6em; hyphens: none; -epub-hyphens: none; }
.tp-sub { font-style: italic; margin: 0 0 2em; }
.tp-by { font-size: 0.72em; letter-spacing: 0.22em; margin: 0; }
.tp-au { font-variant-caps: all-small-caps; letter-spacing: 0.1em; font-size: 1.15em; margin: 0.3em 0 3em; }
.tp-imp { font-size: 0.85em; }
.about { font-size: 0.88em; } .about p { text-indent: 0; margin: 0 0 0.7em; overflow-wrap: anywhere; }
a { color: inherit; text-decoration-color: rgba(128, 120, 112, 0.6); }
.about h2 { font-size: 0.8em; letter-spacing: 0.2em; text-transform: uppercase; text-align: left; margin: 1.6em 0 0.6em; }
.cover-wrap { text-align: center; margin: 0; padding: 0; }
"""

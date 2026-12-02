"""Surface-specific validators for `validate_compiled_edition`.

Checks the shipped Web Reader, Hugo export, Archival Markdown, One-Page HTML,
Print Typst/PDF, TEI P5 XML, EPUB 3, and Research Dataset surfaces inside a
compiled edition directory.
"""

from __future__ import annotations

import csv
import html
import json
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pymupdf as fitz

from akshara.validation.assembly_integrity import count_typst_header_footnotes

_RAW_PLACEHOLDER_RE = re.compile(r"\[\[(?:FOLIO|FNFOLIO|NOTE|ENDNOTE):")
_HUGO_FN_TARGET_RE = re.compile(r'data-fn-target="([^"]+)"')
_HUGO_FRONTMATTER_RE = re.compile(r"^---\r?\n[\s\S]*?\r?\n---\s*(?:\r?\n|$)")
_SELF_CLOSING_SPAN_RE = re.compile(r"<span\b[^>]*/>")
_EPUB_BODY_HEX_COLOR_RE = re.compile(r"body\s*\{[^}]*\bcolor\s*:\s*#[0-9a-fA-F]{3,8}", re.I)
_MD_LAZY_MARGIN_BLOCKQUOTE_RE = re.compile(r"^> _\[(?:Margin|Locus):[^\n]*\n[^>\n#<!\s]", re.M)
_EXTERNAL_SCHEMES = ("http://", "https://", "mailto:", "tel:", "data:", "javascript:")
_TEI_NS = "{http://www.tei-c.org/ns/1.0}"
_XML_ID = "{http://www.w3.org/XML/1998/namespace}id"
_PROOFING_HASH_RE = re.compile(r"^(?:page|leaf)-?\d+$")
_EPUB_REQ_A11Y_PROPS = (
    "dcterms:conformsTo",
    "schema:accessMode",
    "schema:accessModeSufficient",
    "schema:accessibilityFeature",
    "schema:accessibilityHazard",
    "schema:accessibilitySummary",
    "file-as",
)


class _HtmlLinkAndIdInspector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: list[str] = []
        self.links: list[tuple[str, str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        el_id = attr_map.get("id")
        if el_id:
            self.ids.append(el_id)
        for attr in ("href", "src"):
            val = attr_map.get(attr)
            if val:
                self.links.append((tag, attr, val.strip()))


def _inspect_html_file(path: Path) -> tuple[set[str], list[str], list[tuple[str, str, str]], str]:
    text = path.read_text(encoding="utf-8")
    parser = _HtmlLinkAndIdInspector()
    parser.feed(text)
    counts = Counter(parser.ids)
    dups = sorted(k for k, v in counts.items() if v > 1)
    return set(parser.ids), dups, parser.links, text


def _err(
    errors: list[dict[str, Any]],
    surface: str,
    code: str,
    message: str,
    *,
    file: str | None = None,
) -> None:
    errors.append({"surface": surface, "code": code, "file": file, "message": message})


def _check_web_link(
    hp: Path,
    rel_hp: str,
    link: tuple[str, str, str],
    root: Path,
    id_cache: dict[Path, set[str]],
    errors: list[dict[str, Any]],
    *,
    require_shelf_and_proofing: bool,
) -> None:
    tag, attr, raw_url = link
    if not raw_url or raw_url.startswith(_EXTERNAL_SCHEMES):
        return
    path_part, sep, frag = raw_url.partition("#")
    path_part = unquote(path_part)
    frag = unquote(frag) if sep else ""
    target_path = (hp.parent / path_part).resolve() if path_part else hp.resolve()

    # Allow parent shelf (`../../index.html`) or optional `proofing/index.html` when validating a single book before `shelf`/`proof-site` runs
    if not require_shelf_and_proofing and path_part:
        if not target_path.is_relative_to(root):
            return
        if target_path == (root / "proofing" / "index.html").resolve() and not target_path.exists():
            return

    if not target_path.exists():
        _err(
            errors,
            "web",
            "broken_relative_asset",
            f"Broken <{tag} {attr}={raw_url!r}> in {rel_hp} -> missing {target_path}",
            file=rel_hp,
        )
        return

    if frag and target_path.suffix.lower() in {".html", ".htm"}:
        if target_path not in id_cache:
            t_ids, _, _, _ = _inspect_html_file(target_path)
            id_cache[target_path] = t_ids
        is_proofing_hash = (
            target_path.name == "index.html"
            and target_path.parent.name == "proofing"
            and bool(_PROOFING_HASH_RE.match(frag))
        )
        is_portal_tab_hash = f"panel-{frag}" in id_cache[target_path]
        if frag not in id_cache[target_path] and not is_proofing_hash and not is_portal_tab_hash:
            _err(
                errors,
                "web",
                "broken_anchor_fragment",
                f"Broken anchor #{frag} in <{tag} {attr}={raw_url!r}> from {rel_hp}",
                file=rel_hp,
            )


def check_web_surface(
    root: Path,
    errors: list[dict[str, Any]],
    *,
    require_shelf_and_proofing: bool,
) -> None:
    web_dir = root / "web"
    html_files = sorted([p for p in [web_dir / "index.html", *(web_dir / "chapters").glob("*.html")] if p.exists()])
    if not html_files:
        _err(errors, "web", "missing_web_html", f"No web HTML files found under {web_dir}")
    id_cache: dict[Path, set[str]] = {}
    parsed_cache: dict[Path, tuple[list[str], list[tuple[str, str, str]], str]] = {}
    for hp in html_files:
        ids, dups, links, text = _inspect_html_file(hp)
        id_cache[hp.resolve()] = ids
        parsed_cache[hp.resolve()] = (dups, links, text)

    for hp in html_files:
        rel_hp = str(hp.relative_to(root))
        dups, links, text = parsed_cache[hp.resolve()]
        if _RAW_PLACEHOLDER_RE.search(text):
            _err(errors, "web", "leaked_placeholder", f"Raw compiler placeholder leaked in {rel_hp}", file=rel_hp)
        for dup_id in dups:
            _err(errors, "web", "duplicate_html_id", f"Duplicate HTML id={dup_id!r} in {rel_hp}", file=rel_hp)
        for link in links:
            _check_web_link(
                hp,
                rel_hp,
                link,
                root,
                id_cache,
                errors,
                require_shelf_and_proofing=require_shelf_and_proofing,
            )


def check_edition_manifest(root: Path, errors: list[dict[str, Any]]) -> None:
    em_path = root / "edition_manifest.json"
    if em_path.is_file():
        em_raw = em_path.read_text(encoding="utf-8")
        if "/home/" in em_raw or "/Users/" in em_raw:
            _err(
                errors,
                "manifest",
                "leaked_local_path",
                "Local home path leaked in edition_manifest.json",
                file="edition_manifest.json",
            )


def check_markdown_surface(
    root: Path,
    ast_note_counts: Counter[str],
    errors: list[dict[str, Any]],
) -> None:
    for md_path in sorted((root / "markdown").glob("*.md")):
        rel_md = str(md_path.relative_to(root))
        md_txt = md_path.read_text(encoding="utf-8")
        if _RAW_PLACEHOLDER_RE.search(md_txt):
            _err(errors, "markdown", "leaked_placeholder", f"Raw compiler placeholder leaked in {rel_md}", file=rel_md)
        if _MD_LAZY_MARGIN_BLOCKQUOTE_RE.search(md_txt):
            _err(
                errors,
                "markdown",
                "lazy_margin_blockquote_continuation",
                f"Margin/Locus blockquote lacks blank line before prose in {rel_md}",
                file=rel_md,
            )
        if ast_note_counts:
            non_def_txt = re.sub(r"^\[\^[^\]]+\]:", "", md_txt, flags=re.M)
            md_counts = Counter(re.findall(r"\[\^([^\]]+)\]", non_def_txt))
            missing_occ = {
                nid: cnt - md_counts.get(nid, 0) for nid, cnt in ast_note_counts.items() if md_counts.get(nid, 0) < cnt
            }
            if missing_occ:
                _err(
                    errors,
                    "markdown",
                    "dropped_ast_footnote_callout",
                    f"Dropped BookAST footnote callout occurrence(s) in {rel_md}: {list(missing_occ.items())[:5]}",
                    file=rel_md,
                )


def _check_hugo_chapter(
    h_path: Path,
    root: Path,
    hugo_counts: Counter[str],
    errors: list[dict[str, Any]],
) -> None:
    rel_h = str(h_path.relative_to(root))
    h_txt = h_path.read_text(encoding="utf-8")
    if _RAW_PLACEHOLDER_RE.search(h_txt):
        _err(errors, "hugo", "leaked_placeholder", f"Raw compiler placeholder leaked in {rel_h}", file=rel_h)
    if "/home/" in h_txt or "/Users/" in h_txt:
        _err(errors, "hugo", "leaked_local_path", f"Local home path leaked in {rel_h}", file=rel_h)
    fm_m = _HUGO_FRONTMATTER_RE.match(h_txt)
    h_body = h_txt[fm_m.end() :] if fm_m else h_txt
    if 'data-fn-target="' in h_body or 'class="prose-unit"' in h_body or 'class="apparatus-zone"' in h_body:
        h_parser = _HtmlLinkAndIdInspector()
        h_parser.feed(h_body)
        for dup_id in sorted(k for k, v in Counter(h_parser.ids).items() if v > 1):
            _err(errors, "hugo", "duplicate_html_id", f"Duplicate HTML id={dup_id!r} in {rel_h}", file=rel_h)
        h_id_set = set(h_parser.ids)
        for tag, attr, raw_url in h_parser.links:
            if attr == "href" and raw_url.startswith("#") and len(raw_url) > 1:
                frag = unquote(raw_url[1:])
                if frag not in h_id_set:
                    _err(
                        errors,
                        "hugo",
                        "broken_anchor_fragment",
                        f"Broken anchor #{frag} in <{tag} {attr}={raw_url!r}> in {rel_h}",
                        file=rel_h,
                    )
        hugo_counts.update(html.unescape(x) for x in _HUGO_FN_TARGET_RE.findall(h_body))
    else:
        hugo_counts.update(re.findall(r"\[\^([^\]]+)\]", re.sub(r"^\[\^[^\]]+\]:", "", h_body, flags=re.M)))


def check_hugo_surface(
    root: Path,
    ast_note_counts: Counter[str],
    errors: list[dict[str, Any]],
) -> None:
    hugo_root = root / "web" / "hugo"
    if not hugo_root.is_dir():
        return
    hugo_index = hugo_root / "_index.md"
    if hugo_index.is_file():
        hi_txt = hugo_index.read_text(encoding="utf-8")
        if _RAW_PLACEHOLDER_RE.search(hi_txt):
            _err(
                errors,
                "hugo",
                "leaked_placeholder",
                "Raw compiler placeholder leaked in web/hugo/_index.md",
                file="web/hugo/_index.md",
            )
        if "/home/" in hi_txt or "/Users/" in hi_txt:
            _err(
                errors,
                "hugo",
                "leaked_local_path",
                "Local home path leaked in web/hugo/_index.md",
                file="web/hugo/_index.md",
            )
    chap_subdir = hugo_root / "chapters"
    hugo_files = (
        sorted(chap_subdir.glob("*.md"))
        if chap_subdir.is_dir()
        else [p for p in sorted(hugo_root.glob("*.md")) if p.name != "_index.md"]
    )
    hugo_counts: Counter[str] = Counter()
    for h_path in hugo_files:
        _check_hugo_chapter(h_path, root, hugo_counts, errors)
    if hugo_files and ast_note_counts:
        missing_hugo = {
            nid: cnt - hugo_counts.get(nid, 0) for nid, cnt in ast_note_counts.items() if hugo_counts.get(nid, 0) < cnt
        }
        if missing_hugo:
            _err(
                errors,
                "hugo",
                "dropped_ast_footnote_callout",
                f"Dropped BookAST footnote callout occurrence(s) in web/hugo chapters: {list(missing_hugo.items())[:5]}",
                file="web/hugo",
            )


def check_onepage_surface(
    root: Path,
    ast_note_counts: Counter[str],
    errors: list[dict[str, Any]],
) -> None:
    html_dir = root / "html"
    if not html_dir.is_dir():
        return
    expected_refs = sum(ast_note_counts.values())
    for op_path in sorted(html_dir.glob("*.html")):
        rel_op = str(op_path.relative_to(root))
        op_ids, op_dups, op_links, op_txt = _inspect_html_file(op_path)
        if _RAW_PLACEHOLDER_RE.search(op_txt):
            _err(errors, "onepage", "leaked_placeholder", f"Raw compiler placeholder leaked in {rel_op}", file=rel_op)
        for dup_id in op_dups:
            _err(errors, "onepage", "duplicate_html_id", f"Duplicate HTML id={dup_id!r} in {rel_op}", file=rel_op)
        for tag, attr, raw_url in op_links:
            if attr == "href" and raw_url.startswith("#") and len(raw_url) > 1:
                frag = unquote(raw_url[1:])
                if frag not in op_ids:
                    _err(
                        errors,
                        "onepage",
                        "broken_anchor_fragment",
                        f"Broken anchor #{frag} in <{tag} {attr}={raw_url!r}> in {rel_op}",
                        file=rel_op,
                    )
        if 'name="viewport"' not in op_txt:
            _err(
                errors,
                "onepage",
                "missing_viewport",
                f"One-page edition has no mobile viewport ({rel_op})",
                file=rel_op,
            )
        if ast_note_counts:
            ref_cnt = op_txt.count('class="nref"')
            if ref_cnt < expected_refs:
                _err(
                    errors,
                    "onepage",
                    "missing_note_ref",
                    f"One-page edition has {ref_cnt} note marks vs {expected_refs} in BookAST ({rel_op})",
                    file=rel_op,
                )


def find_pdf_offpage_spans(
    pdf_path: str | Path,
    *,
    trim_margin_pt: float = 0.0,
) -> list[dict[str, Any]]:
    """Return text spans whose bbox extends outside `[trim_margin_pt, width - trim_margin_pt] x [trim_margin_pt, height - trim_margin_pt]`."""
    tol = -0.5 if trim_margin_pt <= 0.0 else trim_margin_pt
    clipped: list[dict[str, Any]] = []
    inf_clip = fitz.INFINITE_RECT()
    with fitz.open(pdf_path) as pdf_doc:
        for page_idx, page in enumerate(pdf_doc, start=1):
            w = float(page.rect.width)
            h = float(page.rect.height)
            for blk in page.get_text("dict", clip=inf_clip).get("blocks", []):
                for ln in blk.get("lines", []):
                    for sp in ln.get("spans", []):
                        txt = str(sp.get("text") or "").strip()
                        if not txt:
                            continue
                        x0, y0, x1, y1 = sp["bbox"]
                        if x0 < tol or x1 > w - tol or y0 < tol or y1 > h - tol:
                            clipped.append(
                                {
                                    "page": page_idx,
                                    "bbox": (round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)),
                                    "page_size": (round(w, 2), round(h, 2)),
                                    "text": txt[:60],
                                }
                            )
    return clipped


def check_print_surface(root: Path, errors: list[dict[str, Any]]) -> None:
    # The print edition must carry the house face (D61), keep #footnote out of repeated table headers (B5/C2),
    # and never clip text spans outside page bounds.
    print_dir = root / "print"
    if not print_dir.is_dir():
        return
    for typ_p in sorted(print_dir.glob("*.typ")):
        rel_t = str(typ_p.relative_to(root))
        if count_typst_header_footnotes(typ_p.read_text(encoding="utf-8")) > 0:
            _err(
                errors,
                "print",
                "typst_header_footnote",
                f"Typst table.header contains #footnote ({rel_t})",
                file=rel_t,
            )
    for pdf_path in sorted(print_dir.glob("*.pdf")):
        rel_pdf = str(pdf_path.relative_to(root))
        with fitz.open(pdf_path) as pdf_doc:
            names = {f[3] for page in pdf_doc for f in page.get_fonts(full=True)}
        if not any("EBGaramond" in n for n in names):
            _err(
                errors,
                "print",
                "house_face_missing",
                f"Print PDF does not embed EB Garamond ({rel_pdf})",
                file=rel_pdf,
            )
        offpage = find_pdf_offpage_spans(pdf_path)
        if offpage:
            first = offpage[0]
            _err(
                errors,
                "print",
                "print_pdf_offpage_span",
                f"Print PDF has {len(offpage)} off-page text span(s) (first at p. {first['page']}: {first['text']!r} bbox={first['bbox']}) in {rel_pdf}",
                file=rel_pdf,
            )


def _check_tei_div_element(elem: ET.Element, rel_tei: str, errors: list[dict[str, Any]]) -> None:
    if elem.attrib.get("type") == "apparatus":
        _err(errors, "tei", "invalid_tei_apparatus_div", f"Invalid <div type='apparatus'> in {rel_tei}", file=rel_tei)
    seen_body = False
    seen_subdiv = False
    for child in elem:
        ctag = child.tag.replace(_TEI_NS, "")
        if ctag == "pb":
            continue
        if ctag in {"head", "epigraph"}:
            if seen_body or seen_subdiv:
                _err(
                    errors,
                    "tei",
                    "tei_divtop_violation",
                    f"<{ctag}> emitted after body/subdiv content in {rel_tei}",
                    file=rel_tei,
                )
                break
        elif ctag == "div":
            seen_subdiv = True
        else:
            if seen_subdiv:
                _err(
                    errors,
                    "tei",
                    "tei_div_post_subdiv_content",
                    f"<{ctag}> emitted after child <div> in {rel_tei}",
                    file=rel_tei,
                )
                break
            seen_body = True


def check_tei_surface(root: Path, errors: list[dict[str, Any]]) -> None:
    for tei_path in sorted((root / "tei").glob("*.xml")):
        rel_tei = str(tei_path.relative_to(root))
        tei_txt = tei_path.read_text(encoding="utf-8")
        if _RAW_PLACEHOLDER_RE.search(tei_txt):
            _err(errors, "tei", "leaked_placeholder", f"Raw compiler placeholder leaked in {rel_tei}", file=rel_tei)
        try:
            tei_tree = ET.fromstring(tei_txt)
        except ET.ParseError as exc:
            _err(errors, "tei", "malformed_xml", f"TEI XML parse error in {rel_tei}: {exc}", file=rel_tei)
            continue
        tei_ids = [elem.attrib[_XML_ID] for elem in tei_tree.iter() if _XML_ID in elem.attrib]
        tei_id_set = set(tei_ids)
        for dup_id, cnt in Counter(tei_ids).items():
            if cnt > 1:
                _err(
                    errors,
                    "tei",
                    "duplicate_xml_id",
                    f"Duplicate xml:id={dup_id!r} ({cnt}x) in {rel_tei}",
                    file=rel_tei,
                )
        if tei_tree.find(f".//{_TEI_NS}encodingDesc/{_TEI_NS}editorialDecl") is None:
            _err(
                errors,
                "tei",
                "missing_tei_editorial_decl",
                f"Missing <encodingDesc><editorialDecl> in {rel_tei}",
                file=rel_tei,
            )
        for elem in tei_tree.iter():
            for ptr_attr in ("target", "facs", "edRef"):
                for token in elem.attrib.get(ptr_attr, "").split():
                    if token.startswith("#") and token[1:] not in tei_id_set:
                        _err(
                            errors,
                            "tei",
                            "dangling_tei_internal_ref",
                            f"Dangling {ptr_attr}={token!r} in {rel_tei}",
                            file=rel_tei,
                        )
            if elem.tag == f"{_TEI_NS}div":
                _check_tei_div_element(elem, rel_tei, errors)
            elif elem.tag == f"{_TEI_NS}row":
                r_role = elem.attrib.get("role", "data")
                if r_role not in {"data", "label"}:
                    _err(
                        errors,
                        "tei",
                        "invalid_tei_row_role",
                        f"Invalid TEI <row role={r_role!r}> in {rel_tei}",
                        file=rel_tei,
                    )


def _check_epub_package_opf(raw_xml: str, rel_epub: str, errors: list[dict[str, Any]]) -> None:
    for req_prop in _EPUB_REQ_A11Y_PROPS:
        if f'property="{req_prop}"' not in raw_xml:
            _err(
                errors,
                "epub",
                "missing_epub_a11y_metadata",
                f"Missing {req_prop} in {rel_epub}:EPUB/package.opf",
                file=rel_epub,
            )
    if "<dc:rights>" not in raw_xml:
        _err(
            errors,
            "epub",
            "missing_epub_dc_rights",
            f"Missing <dc:rights> in {rel_epub}:EPUB/package.opf",
            file=rel_epub,
        )


def _check_epub_nav_xhtml(tree: ET.Element, rel_epub: str, errors: list[dict[str, Any]]) -> None:
    page_targets: list[str] = []
    has_landmarks = False
    for elem in tree.iter():
        epub_type = elem.attrib.get("{http://www.idpf.org/2007/ops}type", "")
        if "landmarks" in epub_type.split():
            has_landmarks = True
        if "page-list" in epub_type:
            for a_el in elem.iter():
                href = a_el.attrib.get("href", "")
                if "#" in href:
                    page_targets.append(href.split("#", 1)[1])
    if not has_landmarks:
        _err(
            errors,
            "epub",
            "missing_epub_landmarks",
            f"Missing <nav epub:type='landmarks'> in {rel_epub}:EPUB/nav.xhtml",
            file=rel_epub,
        )
    dup_pages = sorted(k for k, c in Counter(page_targets).items() if c > 1)
    if dup_pages:
        _err(
            errors,
            "epub",
            "duplicate_nav_page_list",
            f"Duplicate page-list anchor(s) {dup_pages[:5]} in {rel_epub}:EPUB/nav.xhtml",
            file=rel_epub,
        )


def _check_epub_xhtml_tree(
    name: str,
    tree: ET.Element,
    rel_epub: str,
    xhtml_ids: dict[str, set[str]],
    xhtml_links: dict[str, list[tuple[str, str]]],
    errors: list[dict[str, Any]],
) -> None:
    ids_here: list[str] = []
    links_here: list[tuple[str, str]] = []
    for elem in tree.iter():
        eid = elem.attrib.get("id") or elem.attrib.get(_XML_ID)
        if eid:
            ids_here.append(eid)
        for attr in ("href", "src"):
            v = elem.attrib.get(attr)
            if v and not v.startswith(_EXTERNAL_SCHEMES):
                links_here.append((attr, v.strip()))
    for dup_id, cnt in Counter(ids_here).items():
        if cnt > 1:
            _err(
                errors,
                "epub",
                "duplicate_xhtml_id",
                f"Duplicate id={dup_id!r} ({cnt}x) in {rel_epub}:{name}",
                file=rel_epub,
            )
    xhtml_ids[name] = set(ids_here)
    xhtml_links[name] = links_here
    if name == "EPUB/nav.xhtml":
        _check_epub_nav_xhtml(tree, rel_epub, errors)


def _check_epub_links(
    rel_epub: str,
    names_set: set[str],
    xhtml_ids: dict[str, set[str]],
    xhtml_links: dict[str, list[tuple[str, str]]],
    errors: list[dict[str, Any]],
) -> None:
    for name, links_here in xhtml_links.items():
        base_dir = posixpath.dirname(name)
        for attr, raw_url in links_here:
            p_part, sep, frag = raw_url.partition("#")
            p_part = unquote(p_part)
            frag = unquote(frag) if sep else ""
            target_entry = posixpath.normpath(posixpath.join(base_dir, p_part)) if p_part else name
            if target_entry not in names_set:
                _err(
                    errors,
                    "epub",
                    "missing_epub_entry",
                    f"Broken {attr}={raw_url!r} in {rel_epub}:{name} -> missing {target_entry}",
                    file=rel_epub,
                )
                continue
            if frag and target_entry in xhtml_ids and frag not in xhtml_ids[target_entry]:
                _err(
                    errors,
                    "epub",
                    "broken_epub_fragment",
                    f"Broken fragment #{frag} in {attr}={raw_url!r} from {rel_epub}:{name}",
                    file=rel_epub,
                )


def _check_single_epub(
    epub_path: Path,
    root: Path,
    ast_total_footnotes: int,
    errors: list[dict[str, Any]],
) -> None:
    rel_epub = str(epub_path.relative_to(root))
    with zipfile.ZipFile(epub_path, "r") as zf:
        names = zf.namelist()
        names_set = set(names)
        if not names or names[0] != "mimetype":
            _err(errors, "epub", "invalid_mimetype_order", f"{rel_epub} must store 'mimetype' first", file=rel_epub)
        elif zf.getinfo("mimetype").compress_type != zipfile.ZIP_STORED:
            _err(errors, "epub", "compressed_mimetype", f"{rel_epub} 'mimetype' must use ZIP_STORED", file=rel_epub)

        if "EPUB/styles/epub.css" in names_set:
            css_txt = zf.read("EPUB/styles/epub.css").decode("utf-8")
            if _EPUB_BODY_HEX_COLOR_RE.search(css_txt):
                _err(
                    errors,
                    "epub",
                    "hardcoded_epub_body_color",
                    f"Hardcoded body hex color breaks dark mode in {rel_epub}:EPUB/styles/epub.css",
                    file=rel_epub,
                )

        xhtml_ids: dict[str, set[str]] = {}
        xhtml_links: dict[str, list[tuple[str, str]]] = {}
        epub_doc_footnote_cnt = 0

        for name in names:
            if not name.endswith((".xhtml", ".opf", ".ncx", ".xml")):
                continue
            raw_xml = zf.read(name).decode("utf-8")
            if _RAW_PLACEHOLDER_RE.search(raw_xml):
                _err(
                    errors, "epub", "leaked_placeholder", f"Raw placeholder leaked in {rel_epub}:{name}", file=rel_epub
                )
            if name.endswith(".xhtml") and _SELF_CLOSING_SPAN_RE.search(raw_xml):
                _err(errors, "epub", "self_closing_span", f"Self-closing <span/> in {rel_epub}:{name}", file=rel_epub)
            try:
                tree = ET.fromstring(raw_xml)
            except ET.ParseError as exc:
                _err(errors, "epub", "malformed_xml", f"XML parse error in {rel_epub}:{name}: {exc}", file=rel_epub)
                continue
            if name == "EPUB/package.opf":
                _check_epub_package_opf(raw_xml, rel_epub, errors)
            if name.endswith(".xhtml"):
                epub_doc_footnote_cnt += raw_xml.count('role="doc-footnote"')
                _check_epub_xhtml_tree(name, tree, rel_epub, xhtml_ids, xhtml_links, errors)

        if ast_total_footnotes > 0 and epub_doc_footnote_cnt < ast_total_footnotes:
            _err(
                errors,
                "epub",
                "missing_epub_dpub_aria_footnotes",
                f"EPUB has {epub_doc_footnote_cnt} role='doc-footnote' items vs {ast_total_footnotes} in BookAST",
                file=rel_epub,
            )
        _check_epub_links(rel_epub, names_set, xhtml_ids, xhtml_links, errors)


def check_epub_surface(
    root: Path,
    ast_total_footnotes: int,
    errors: list[dict[str, Any]],
) -> None:
    for epub_path in sorted((root / "epub").glob("*.epub")):
        _check_single_epub(epub_path, root, ast_total_footnotes, errors)


def check_datasets_surface(root: Path, errors: list[dict[str, Any]]) -> None:
    ds_dir = root / "datasets"
    manifest_path = ds_dir / "tables_manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for t_entry in manifest.get("tables") or []:
            for key in ("csv_file", "tidy_csv_file", "csv_path", "tidy_csv_path"):
                rel_p = t_entry.get(key)
                if rel_p and not (ds_dir / rel_p).exists():
                    _err(
                        errors,
                        "datasets",
                        "missing_manifest_csv",
                        f"tables_manifest.json references missing {key}={rel_p!r}",
                        file="datasets/tables_manifest.json",
                    )

    tables_dir = ds_dir / "tables"
    for csv_path in sorted(tables_dir.glob("*.csv")) if tables_dir.exists() else []:
        rel_csv = str(csv_path.relative_to(root))
        with csv_path.open("r", encoding="utf-8", newline="") as fh:
            rows = list(csv.reader(fh))
        if len(rows) < 2:
            _err(
                errors,
                "datasets",
                "degenerate_diplomatic_csv",
                f"{rel_csv} has fewer than 2 rows ({len(rows)})",
                file=rel_csv,
            )
            continue
        widths = {len(r) for r in rows}
        if len(widths) > 1 or 0 in widths:
            _err(
                errors,
                "datasets",
                "ragged_diplomatic_csv",
                f"{rel_csv} has ragged row widths {sorted(widths)}",
                file=rel_csv,
            )

    tidy_dir = ds_dir / "tidy"
    for tidy_path in sorted(tidy_dir.glob("*.tidy.csv")) if tidy_dir.exists() else []:
        rel_tidy = str(tidy_path.relative_to(root))
        with tidy_path.open("r", encoding="utf-8", newline="") as fh:
            rows = list(csv.reader(fh))
        if len(rows) < 2:
            _err(errors, "datasets", "empty_tidy_csv", f"{rel_tidy} has 0 observation rows", file=rel_tidy)

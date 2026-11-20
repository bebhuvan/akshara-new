"""Deterministic Post-Compile Output Validator (`validate_compiled_edition`).

Verifies the actual shipped files inside `library/<collection>/<book_id>/` (or a staged `git_repo` bundle)
so compiler bugs can never slip past an IR-only rubric check:
1. Web Reader (`web/index.html`, `web/chapters/*.html`):
   - Every local `href`/`src` target exists on disk (images, stylesheets, scripts, downloads, chapters).
   - Every `#fragment` anchor resolves to an actual `id="..."` in the target HTML file.
   - Zero duplicate `id="..."` attributes per HTML page.
   - Zero leaked internal placeholders (`[[FOLIO:`, `[[FNFOLIO:`, `[[NOTE:`).
2. EPUB 3 (`epub/*.epub`):
   - Valid OCF `mimetype` placement (`ZIP_STORED` at index 0).
   - Every `.xhtml` / `.opf` file parses cleanly as strict XML.
   - Zero invalid self-closing `<span .../>` tags.
   - Zero duplicate `#page-N` entries in `nav.xhtml` `page-list` and zero broken internal `#fragment` or asset paths.
3. Archival Markdown (`markdown/*.md`):
   - Zero leaked internal placeholders (`[[FOLIO:`, `[[FNFOLIO:`, `[[NOTE:`).
4. Research Datasets (`datasets/tables/*.csv`, `datasets/tidy/*.tidy.csv`, `datasets/tables_manifest.json`):
   - Every diplomatic CSV is strictly rectangular (uniform column count across all rows, >= 2 rows).
   - Zero empty (0-data-row) `.tidy.csv` files.
"""

from __future__ import annotations

import csv
import json
import posixpath
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote

_RAW_PLACEHOLDER_RE = re.compile(r"\[\[(?:FOLIO|FNFOLIO|NOTE):")
_AST_NOTE_ID_RE = re.compile(r"\[\[NOTE:([^:\]]+):")
_SELF_CLOSING_SPAN_RE = re.compile(r"<span\b[^>]*/>")
_EPUB_BODY_HEX_COLOR_RE = re.compile(r"body\s*\{[^}]*\bcolor\s*:\s*#[0-9a-fA-F]{3,8}", re.I)
_EXTERNAL_SCHEMES = ("http://", "https://", "mailto:", "tel:", "data:", "javascript:")
_TEI_NS = "{http://www.tei-c.org/ns/1.0}"
_XML_ID = "{http://www.w3.org/XML/1998/namespace}id"


def validate_tei_relaxng(tei_files: list[str | Path], rng_path: str | Path) -> dict[str, Any]:
    """Validate one or more TEI P5 XML files in a single `/usr/bin/xmllint --relaxng` pass."""
    xmllint_bin = shutil.which("xmllint") or "/usr/bin/xmllint"
    rng = Path(rng_path)
    targets = [str(Path(p)) for p in tei_files]
    if not targets:
        return {"ok": True, "checked": 0, "failed_files": [], "error_lines": []}
    if not Path(xmllint_bin).is_file() or not rng.is_file():
        return {"ok": False, "checked": 0, "failed_files": [], "error_lines": ["xmllint or tei_all.rng missing"]}
    proc = subprocess.run(
        [xmllint_bin, "--noout", "--relaxng", str(rng), *targets],
        capture_output=True,
        text=True,
        check=False,
    )
    failed = sorted(
        {ln.split(" fails to validate")[0].strip() for ln in proc.stderr.splitlines() if " fails to validate" in ln}
    )
    err_lines = [ln.strip() for ln in proc.stderr.splitlines() if "Relax-NG validity error" in ln]
    return {
        "ok": proc.returncode == 0 and not failed and not err_lines,
        "checked": len(targets),
        "failed_files": failed,
        "error_lines": err_lines,
    }


class _HtmlLinkAndIdInspector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: list[str] = []
        self.links: list[tuple[str, str, str]] = []  # (tag, attr, value)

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


def validate_compiled_edition(
    edition_root: str | Path,
    *,
    require_shelf_and_proofing: bool = False,
    check_epub: bool = True,
    check_web: bool = True,
    check_datasets: bool = True,
) -> dict[str, Any]:
    """Audit a compiled book directory and return `{ok, error_count, errors}`."""
    root = Path(edition_root).resolve()
    errors: list[dict[str, Any]] = []

    def _err(surface: str, code: str, message: str, *, file: str | None = None) -> None:
        errors.append(
            {
                "surface": surface,
                "code": code,
                "file": file,
                "message": message,
            }
        )

    # 1. Web Reader checks
    if check_web:
        web_dir = root / "web"
        html_files = sorted([p for p in [web_dir / "index.html", *(web_dir / "chapters").glob("*.html")] if p.exists()])
        if not html_files:
            _err("web", "missing_web_html", f"No web HTML files found under {web_dir}")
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
                _err("web", "leaked_placeholder", f"Raw compiler placeholder leaked in {rel_hp}", file=rel_hp)
            for dup_id in dups:
                _err("web", "duplicate_html_id", f"Duplicate HTML id={dup_id!r} in {rel_hp}", file=rel_hp)
            for tag, attr, raw_url in links:
                if not raw_url or raw_url.startswith(_EXTERNAL_SCHEMES):
                    continue
                path_part, sep, frag = raw_url.partition("#")
                path_part = unquote(path_part)
                frag = unquote(frag) if sep else ""
                target_path = (hp.parent / path_part).resolve() if path_part else hp.resolve()

                # Allow parent shelf (`../../index.html`) or optional `proofing/index.html` when validating a single book before `shelf`/`proof-site` runs
                if not require_shelf_and_proofing and path_part:
                    try:
                        target_path.relative_to(root)
                        inside_edition = True
                    except ValueError:
                        inside_edition = False
                    if not inside_edition:
                        continue
                    if target_path == (root / "proofing" / "index.html").resolve() and not target_path.exists():
                        continue

                if not target_path.exists():
                    _err(
                        "web",
                        "broken_relative_asset",
                        f"Broken <{tag} {attr}={raw_url!r}> in {rel_hp} -> missing {target_path}",
                        file=rel_hp,
                    )
                    continue

                if frag and target_path.suffix.lower() in {".html", ".htm"}:
                    if target_path not in id_cache:
                        t_ids, _, _, _ = _inspect_html_file(target_path)
                        id_cache[target_path] = t_ids
                    is_proofing_hash = (
                        target_path.name == "index.html"
                        and target_path.parent.name == "proofing"
                        and bool(re.match(r"^(?:page|leaf)-?\d+$", frag))
                    )
                    is_portal_tab_hash = f"panel-{frag}" in id_cache[target_path]
                    if frag not in id_cache[target_path] and not is_proofing_hash and not is_portal_tab_hash:
                        _err(
                            "web",
                            "broken_anchor_fragment",
                            f"Broken anchor #{frag} in <{tag} {attr}={raw_url!r}> from {rel_hp}",
                            file=rel_hp,
                        )

    # 2. Markdown, Print HTML & TEI P5 XML checks
    ast_note_ids: set[str] = set()
    ast_path = root / "book_ast.json"
    if ast_path.is_file():
        ast_note_ids = set(_AST_NOTE_ID_RE.findall(ast_path.read_text(encoding="utf-8")))

    for md_path in sorted((root / "markdown").glob("*.md")):
        rel_md = str(md_path.relative_to(root))
        md_txt = md_path.read_text(encoding="utf-8")
        if _RAW_PLACEHOLDER_RE.search(md_txt):
            _err("markdown", "leaked_placeholder", f"Raw compiler placeholder leaked in {rel_md}", file=rel_md)
        if ast_note_ids:
            body_lines = [ln for ln in md_txt.splitlines() if not re.match(r"^\[\^[^\]]+\]:", ln)]
            md_refs = set(re.findall(r"\[\^([^\]]+)\]", "\n".join(body_lines)))
            dropped_notes = sorted(ast_note_ids - md_refs)
            if dropped_notes:
                _err(
                    "markdown",
                    "dropped_ast_footnote_callout",
                    f"Dropped {len(dropped_notes)} BookAST footnote callout(s) in {rel_md}: {dropped_notes[:5]}",
                    file=rel_md,
                )

    for pr_path in sorted((root / "print").glob("*.print.html")) if (root / "print").is_dir() else []:
        rel_pr = str(pr_path.relative_to(root))
        pr_ids, pr_dups, pr_links, pr_txt = _inspect_html_file(pr_path)
        if _RAW_PLACEHOLDER_RE.search(pr_txt):
            _err("print", "leaked_placeholder", f"Raw compiler placeholder leaked in {rel_pr}", file=rel_pr)
        for dup_id in pr_dups:
            _err("print", "duplicate_html_id", f"Duplicate HTML id={dup_id!r} in {rel_pr}", file=rel_pr)
        for tag, attr, raw_url in pr_links:
            if attr == "href" and raw_url.startswith("#") and len(raw_url) > 1:
                frag = unquote(raw_url[1:])
                if frag not in pr_ids:
                    _err(
                        "print",
                        "broken_anchor_fragment",
                        f"Broken print anchor #{frag} in <{tag} {attr}={raw_url!r}> in {rel_pr}",
                        file=rel_pr,
                    )
        if "<p class='fn-item'>" in pr_txt or '<p class="fn-item">' in pr_txt:
            _err("print", "unanchored_print_endnote", f"Print endnotes missing id/#anchor in {rel_pr}", file=rel_pr)

    for tei_path in sorted((root / "tei").glob("*.xml")):
        rel_tei = str(tei_path.relative_to(root))
        tei_txt = tei_path.read_text(encoding="utf-8")
        if _RAW_PLACEHOLDER_RE.search(tei_txt):
            _err("tei", "leaked_placeholder", f"Raw compiler placeholder leaked in {rel_tei}", file=rel_tei)
        try:
            tei_tree = ET.fromstring(tei_txt)
        except ET.ParseError as exc:
            _err("tei", "malformed_xml", f"TEI XML parse error in {rel_tei}: {exc}", file=rel_tei)
            continue
        tei_ids = [elem.attrib[_XML_ID] for elem in tei_tree.iter() if _XML_ID in elem.attrib]
        tei_id_set = set(tei_ids)
        for dup_id, cnt in Counter(tei_ids).items():
            if cnt > 1:
                _err("tei", "duplicate_xml_id", f"Duplicate xml:id={dup_id!r} ({cnt}x) in {rel_tei}", file=rel_tei)
        if tei_tree.find(f".//{_TEI_NS}encodingDesc/{_TEI_NS}editorialDecl") is None:
            _err(
                "tei", "missing_tei_editorial_decl", f"Missing <encodingDesc><editorialDecl> in {rel_tei}", file=rel_tei
            )
        for elem in tei_tree.iter():
            for ptr_attr in ("target", "facs", "edRef"):
                ptr_val = elem.attrib.get(ptr_attr, "")
                for token in ptr_val.split():
                    if token.startswith("#") and token[1:] not in tei_id_set:
                        _err(
                            "tei",
                            "dangling_tei_internal_ref",
                            f"Dangling {ptr_attr}={token!r} in {rel_tei}",
                            file=rel_tei,
                        )
            if elem.tag == f"{_TEI_NS}div":
                if elem.attrib.get("type") == "apparatus":
                    _err(
                        "tei", "invalid_tei_apparatus_div", f"Invalid <div type='apparatus'> in {rel_tei}", file=rel_tei
                    )
                seen_body = False
                seen_subdiv = False
                for child in elem:
                    ctag = child.tag.replace(_TEI_NS, "")
                    if ctag == "pb":
                        continue
                    if ctag in {"head", "epigraph"}:
                        if seen_body or seen_subdiv:
                            _err(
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
                                "tei",
                                "tei_div_post_subdiv_content",
                                f"<{ctag}> emitted after child <div> in {rel_tei}",
                                file=rel_tei,
                            )
                            break
                        seen_body = True
            elif elem.tag == f"{_TEI_NS}row":
                r_role = elem.attrib.get("role", "data")
                if r_role not in {"data", "label"}:
                    _err("tei", "invalid_tei_row_role", f"Invalid TEI <row role={r_role!r}> in {rel_tei}", file=rel_tei)

    # 3. EPUB 3 checks
    if check_epub:
        epub_files = sorted((root / "epub").glob("*.epub"))
        for epub_path in epub_files:
            rel_epub = str(epub_path.relative_to(root))
            with zipfile.ZipFile(epub_path, "r") as zf:
                names = zf.namelist()
                names_set = set(names)
                if not names or names[0] != "mimetype":
                    _err("epub", "invalid_mimetype_order", f"{rel_epub} must store 'mimetype' first", file=rel_epub)
                else:
                    info0 = zf.getinfo("mimetype")
                    if info0.compress_type != zipfile.ZIP_STORED:
                        _err("epub", "compressed_mimetype", f"{rel_epub} 'mimetype' must use ZIP_STORED", file=rel_epub)

                xhtml_ids: dict[str, set[str]] = {}
                xhtml_links: dict[str, list[tuple[str, str]]] = {}

                if "EPUB/styles/epub.css" in names_set:
                    css_txt = zf.read("EPUB/styles/epub.css").decode("utf-8")
                    if _EPUB_BODY_HEX_COLOR_RE.search(css_txt):
                        _err(
                            "epub",
                            "hardcoded_epub_body_color",
                            f"Hardcoded body hex color breaks dark mode in {rel_epub}:EPUB/styles/epub.css",
                            file=rel_epub,
                        )

                for name in names:
                    if not name.endswith((".xhtml", ".opf", ".ncx", ".xml")):
                        continue
                    raw_xml = zf.read(name).decode("utf-8")
                    if _RAW_PLACEHOLDER_RE.search(raw_xml):
                        _err(
                            "epub", "leaked_placeholder", f"Raw placeholder leaked in {rel_epub}:{name}", file=rel_epub
                        )
                    if name.endswith(".xhtml") and _SELF_CLOSING_SPAN_RE.search(raw_xml):
                        _err("epub", "self_closing_span", f"Self-closing <span/> in {rel_epub}:{name}", file=rel_epub)
                    try:
                        tree = ET.fromstring(raw_xml)
                    except ET.ParseError as exc:
                        _err("epub", "malformed_xml", f"XML parse error in {rel_epub}:{name}: {exc}", file=rel_epub)
                        continue

                    if name == "EPUB/package.opf":
                        for req_prop in (
                            "schema:accessMode",
                            "schema:accessModeSufficient",
                            "schema:accessibilityFeature",
                            "schema:accessibilityHazard",
                            "schema:accessibilitySummary",
                        ):
                            if f'property="{req_prop}"' not in raw_xml:
                                _err(
                                    "epub",
                                    "missing_epub_a11y_metadata",
                                    f"Missing {req_prop} in {rel_epub}:EPUB/package.opf",
                                    file=rel_epub,
                                )

                    if name.endswith(".xhtml"):
                        ids_here: list[str] = []
                        links_here: list[tuple[str, str]] = []
                        for elem in tree.iter():
                            eid = elem.attrib.get("id") or elem.attrib.get("{http://www.w3.org/XML/1998/namespace}id")
                            if eid:
                                ids_here.append(eid)
                            for attr in ("href", "src"):
                                v = elem.attrib.get(attr)
                                if v and not v.startswith(_EXTERNAL_SCHEMES):
                                    links_here.append((attr, v.strip()))
                        id_counts = Counter(ids_here)
                        for dup_id, cnt in id_counts.items():
                            if cnt > 1:
                                _err(
                                    "epub",
                                    "duplicate_xhtml_id",
                                    f"Duplicate id={dup_id!r} ({cnt}x) in {rel_epub}:{name}",
                                    file=rel_epub,
                                )
                        xhtml_ids[name] = set(ids_here)
                        xhtml_links[name] = links_here

                        if name == "EPUB/nav.xhtml":
                            # Check landmarks & page-list for duplicate #page-N anchors
                            page_targets: list[str] = []
                            has_landmarks = False
                            for elem in tree.iter():
                                epub_type = elem.attrib.get("{http://www.idpf.org/2007/ops}type", "")
                                if "landmarks" in epub_type.split():
                                    has_landmarks = True
                                if "page-list" in epub_type:
                                    for a_el in elem.iter():
                                        href = a_el.attrib.get("href", "")
                                        if "#page-" in href:
                                            page_targets.append(href.split("#", 1)[1])
                            if not has_landmarks:
                                _err(
                                    "epub",
                                    "missing_epub_landmarks",
                                    f"Missing <nav epub:type='landmarks'> in {rel_epub}:EPUB/nav.xhtml",
                                    file=rel_epub,
                                )
                            dup_pages = sorted(k for k, c in Counter(page_targets).items() if c > 1)
                            if dup_pages:
                                _err(
                                    "epub",
                                    "duplicate_nav_page_list",
                                    f"Duplicate page-list anchor(s) {dup_pages[:5]} in {rel_epub}:EPUB/nav.xhtml",
                                    file=rel_epub,
                                )

                for name, links_here in xhtml_links.items():
                    base_dir = posixpath.dirname(name)
                    for attr, raw_url in links_here:
                        p_part, sep, frag = raw_url.partition("#")
                        p_part = unquote(p_part)
                        frag = unquote(frag) if sep else ""
                        target_entry = posixpath.normpath(posixpath.join(base_dir, p_part)) if p_part else name
                        if target_entry not in names_set:
                            _err(
                                "epub",
                                "missing_epub_entry",
                                f"Broken {attr}={raw_url!r} in {rel_epub}:{name} -> missing {target_entry}",
                                file=rel_epub,
                            )
                            continue
                        if frag and target_entry in xhtml_ids and frag not in xhtml_ids[target_entry]:
                            _err(
                                "epub",
                                "broken_epub_fragment",
                                f"Broken fragment #{frag} in {attr}={raw_url!r} from {rel_epub}:{name}",
                                file=rel_epub,
                            )

    # 4. Research Datasets checks
    if check_datasets:
        ds_dir = root / "datasets"
        manifest_path = ds_dir / "tables_manifest.json"
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            for t_entry in manifest.get("tables") or []:
                for key in ("csv_file", "tidy_csv_file", "csv_path", "tidy_csv_path"):
                    rel_p = t_entry.get(key)
                    if rel_p and not (ds_dir / rel_p).exists():
                        _err(
                            "datasets",
                            "missing_manifest_csv",
                            f"tables_manifest.json references missing {key}={rel_p!r}",
                            file="datasets/tables_manifest.json",
                        )

        for csv_path in sorted((ds_dir / "tables").glob("*.csv")) if (ds_dir / "tables").exists() else []:
            rel_csv = str(csv_path.relative_to(root))
            with csv_path.open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.reader(fh))
            if len(rows) < 2:
                _err(
                    "datasets",
                    "degenerate_diplomatic_csv",
                    f"{rel_csv} has fewer than 2 rows ({len(rows)})",
                    file=rel_csv,
                )
                continue
            widths = {len(r) for r in rows}
            if len(widths) > 1 or 0 in widths:
                _err(
                    "datasets",
                    "ragged_diplomatic_csv",
                    f"{rel_csv} has ragged row widths {sorted(widths)}",
                    file=rel_csv,
                )

        for tidy_path in sorted((ds_dir / "tidy").glob("*.tidy.csv")) if (ds_dir / "tidy").exists() else []:
            rel_tidy = str(tidy_path.relative_to(root))
            with tidy_path.open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.reader(fh))
            if len(rows) < 2:
                _err("datasets", "empty_tidy_csv", f"{rel_tidy} has 0 observation rows", file=rel_tidy)

    is_ok = len(errors) == 0
    return {
        "ok": is_ok,
        "valid": is_ok,
        "edition_root": str(root),
        "error_count": len(errors),
        "errors": errors,
    }

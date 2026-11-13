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
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote

_RAW_PLACEHOLDER_RE = re.compile(r"\[\[(?:FOLIO|FNFOLIO|NOTE):")
_SELF_CLOSING_SPAN_RE = re.compile(r"<span\b[^>]*/>")
_EXTERNAL_SCHEMES = ("http://", "https://", "mailto:", "tel:", "data:", "javascript:")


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

    # 2. Markdown & TEI P5 XML checks
    for md_path in sorted((root / "markdown").glob("*.md")):
        rel_md = str(md_path.relative_to(root))
        md_txt = md_path.read_text(encoding="utf-8")
        if _RAW_PLACEHOLDER_RE.search(md_txt):
            _err("markdown", "leaked_placeholder", f"Raw compiler placeholder leaked in {rel_md}", file=rel_md)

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
        tei_ids = [
            elem.attrib["{http://www.w3.org/XML/1998/namespace}id"]
            for elem in tei_tree.iter()
            if "{http://www.w3.org/XML/1998/namespace}id" in elem.attrib
        ]
        for dup_id, cnt in Counter(tei_ids).items():
            if cnt > 1:
                _err("tei", "duplicate_xml_id", f"Duplicate xml:id={dup_id!r} ({cnt}x) in {rel_tei}", file=rel_tei)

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
                            # Check page-list for duplicate #page-N anchors
                            page_targets: list[str] = []
                            for elem in tree.iter():
                                epub_type = elem.attrib.get("{http://www.idpf.org/2007/ops}type", "")
                                if "page-list" in epub_type:
                                    for a_el in elem.iter():
                                        href = a_el.attrib.get("href", "")
                                        if "#page-" in href:
                                            page_targets.append(href.split("#", 1)[1])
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

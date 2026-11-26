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
import html
import json
import posixpath
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pymupdf as fitz

from akshara.compiler.index_tree import iter_index_node_and_subentries
from akshara.core.paths import RepoPaths

_RAW_PLACEHOLDER_RE = re.compile(r"\[\[(?:FOLIO|FNFOLIO|NOTE|ENDNOTE):")
_AST_NOTE_ID_RE = re.compile(r"\[\[NOTE:([^:\]]+):")
_HUGO_FN_TARGET_RE = re.compile(r'data-fn-target="([^"]+)"')
_HUGO_FRONTMATTER_RE = re.compile(r"^---\r?\n[\s\S]*?\r?\n---\s*(?:\r?\n|$)")
_URL_RE = re.compile(r"(?:https?|file)://\S+", re.I)
_LEAKED_HTML_ENTITY_RE = re.compile(r"&(?:#\d{1,7}|#x[0-9a-fA-F]{1,6}|[a-zA-Z][a-zA-Z0-9]{1,15});")
_NON_CANONICAL_TAG_RE = re.compile(r"</?(?!(?:i|b|sc|sup|sub|unclear)>)[a-zA-Z][a-zA-Z0-9-]*(?:\s[^>]*)?>")
_ESCAPED_PSEUDO_TAG_RE = re.compile(r"&lt;[a-zA-Z/!?][^&<>]*?(?:&gt;|>)")
_TYPST_FN_CALL_RE = re.compile(r"#footnote\(numbering:\s*_\s*=>\s*\[([^\]]*)\]\)\[")
_TYPST_PAGE_SPLIT_RE = re.compile(r"#(?:chapter\(|pm\()")
_HTML_HEADING_RE = re.compile(r"<h([1-6])\b", re.I)
_SELF_CLOSING_SPAN_RE = re.compile(r"<span\b[^>]*/>")
_EPUB_BODY_HEX_COLOR_RE = re.compile(r"body\s*\{[^}]*\bcolor\s*:\s*#[0-9a-fA-F]{3,8}", re.I)
_MD_LAZY_MARGIN_BLOCKQUOTE_RE = re.compile(r"^> _\[(?:Margin|Locus):[^\n]*\n[^>\n#<!\s]", re.M)
_EXTERNAL_SCHEMES = ("http://", "https://", "mailto:", "tel:", "data:", "javascript:")
_TEI_NS = "{http://www.tei-c.org/ns/1.0}"
_XML_ID = "{http://www.w3.org/XML/1998/namespace}id"


def _iter_section_content_nodes(sec: dict[str, Any]) -> list[dict[str, Any]]:
    nodes = [x for n in sec.get("nodes") or [] for x in iter_index_node_and_subentries(n)]
    for fn in sec.get("footnotes") or []:
        nodes.extend(fn.get("nodes") or [])
    return nodes


def count_ast_leaked_entities_and_pseudo_tags(ast_doc: dict[str, Any]) -> int:
    """Count literal HTML character entities (`&amp;`, `&#x1e9b;`, `&cogon;`) in plain fields and
    non-canonical HTML/MathML/LaTeX pseudo-tags (`<frac>`, `<math>`, `<font>`) in tagged fields.
    """
    total = 0

    def _count_plain(val: Any) -> int:
        if not val:
            return 0
        s = _URL_RE.sub("", str(val)) if "://" in str(val) else str(val)
        return len(_LEAKED_HTML_ENTITY_RE.findall(s)) + len(_NON_CANONICAL_TAG_RE.findall(s))

    def _count_tagged(val: Any) -> int:
        if not val:
            return 0
        s = str(val)
        return len(_NON_CANONICAL_TAG_RE.findall(s))

    for sec in ast_doc.get("sections") or []:
        for node in _iter_section_content_nodes(sec):
            total += _count_plain(node.get("plain_text")) + _count_plain(node.get("caption_plain"))
            total += _count_tagged(node.get("tagged_text")) + _count_tagged(node.get("caption_tagged"))
            for mn in node.get("margin_notes") or []:
                total += _count_plain(mn.get("plain_text")) + _count_tagged(mn.get("tagged_text"))
            if node.get("kind") == "table":
                for row in list(node.get("header_rows") or []) + list(node.get("body_rows") or []):
                    for cell in row.get("cells") or []:
                        total += _count_plain(cell.get("plain_text"))
                        total += _count_tagged(cell.get("tagged_text") or cell.get("text"))
        for fn in sec.get("footnotes") or []:
            fn_tag = str(fn.get("tagged_text") or "")
            if fn.get("plain_text"):
                fn_plain = str(fn["plain_text"])
            else:
                fn_plain = re.sub(r"</?(?:i|b|sc|sup|sub|unclear)>", "", fn_tag)
                fn_plain = fn_plain.replace("&lt;", "<").replace("&gt;", ">")
            total += _count_plain(fn_plain) + _count_tagged(fn_tag)
            for mn in fn.get("margin_notes") or []:
                total += _count_plain(mn.get("plain_text")) + _count_tagged(mn.get("tagged_text"))
    return total


def count_ast_escaped_pseudo_tags(ast_doc: dict[str, Any]) -> int:
    """Count escaped HTML/XML pseudo-tags (`&lt;small>`, `&lt;/small>`, `&lt;div&gt;`) inside AST tagged fields."""
    total = 0

    def _cnt(val: Any) -> int:
        return len(_ESCAPED_PSEUDO_TAG_RE.findall(str(val))) if val and "&lt;" in str(val) else 0

    for sec in ast_doc.get("sections") or []:
        for node in _iter_section_content_nodes(sec):
            total += _cnt(node.get("tagged_text")) + _cnt(node.get("caption_tagged"))
            for mn in node.get("margin_notes") or []:
                total += _cnt(mn.get("tagged_text"))
            if node.get("kind") == "table":
                for row in list(node.get("header_rows") or []) + list(node.get("body_rows") or []):
                    for cell in row.get("cells") or []:
                        total += _cnt(cell.get("tagged_text") or cell.get("text"))
        for fn in sec.get("footnotes") or []:
            total += _cnt(fn.get("tagged_text"))
            for mn in fn.get("margin_notes") or []:
                total += _cnt(mn.get("tagged_text"))
    return total


def count_typst_same_page_duplicate_footnotes(typ_text: str) -> int:
    """Count duplicate identical `#footnote(...)` copies emitted within the same printed-page `#pm` span."""
    dups = 0
    for seg in _TYPST_PAGE_SPLIT_RE.split(typ_text):
        seen: set[tuple[str, str]] = set()
        for m in _TYPST_FN_CALL_RE.finditer(seg):
            idx = m.end()
            depth = 1
            while idx < len(seg) and depth > 0:
                ch = seg[idx]
                if ch == "\\" and idx + 1 < len(seg):
                    idx += 2
                    continue
                if ch == "[":
                    depth += 1
                elif ch == "]":
                    depth -= 1
                idx += 1
            key = (m.group(1), seg[m.end() : idx - 1])
            if key in seen:
                dups += 1
            else:
                seen.add(key)
    return dups


def count_false_unlinked_note_stamps(ast_doc: dict[str, Any], edition_root: str | Path) -> int:
    """Count `[Unlinked note` stamps in rendered `.typ`, one-page HTML, and EPUB exceeding `is_unlinked=True` notes."""
    root = Path(edition_root)
    true_unlinked = sum(
        1 for sec in ast_doc.get("sections") or [] for fn in sec.get("footnotes") or [] if fn.get("is_unlinked")
    )
    excess = 0
    for typ_p in sorted((root / "print").glob("*.typ")) if (root / "print").is_dir() else []:
        excess += max(0, typ_p.read_text(encoding="utf-8").count("[Unlinked note") - true_unlinked)
    for op_p in sorted((root / "html").glob("*.html")) if (root / "html").is_dir() else []:
        excess += max(0, op_p.read_text(encoding="utf-8").count("[Unlinked note") - true_unlinked)
    for ep_p in sorted((root / "epub").glob("*.epub")) if (root / "epub").is_dir() else []:
        with zipfile.ZipFile(ep_p, "r") as zf:
            stamps = sum(
                zf.read(name).decode("utf-8", errors="replace").count("[Unlinked note")
                for name in zf.namelist()
                if name.endswith(".xhtml")
            )
        excess += max(0, stamps - true_unlinked)
    return excess


def count_fragmented_index_blocks(edition_root: str | Path) -> int:
    """Count surplus fragmented `#book-index[` / `<ul class="index">` blocks (>1 per chapter section)."""
    root = Path(edition_root)
    frag = 0
    for typ_p in sorted((root / "print").glob("*.typ")) if (root / "print").is_dir() else []:
        for sec_chunk in re.split(r"#chapter\(", typ_p.read_text(encoding="utf-8"))[1:]:
            cnt = sec_chunk.count("#book-index[")
            if cnt > 1:
                frag += cnt - 1
    for op_p in sorted((root / "html").glob("*.html")) if (root / "html").is_dir() else []:
        for sec_chunk in re.split(r'<section class="chapter"', op_p.read_text(encoding="utf-8"))[1:]:
            cnt = sec_chunk.count('<ul class="index">')
            if cnt > 1:
                frag += cnt - 1
    for ep_p in sorted((root / "epub").glob("*.epub")) if (root / "epub").is_dir() else []:
        with zipfile.ZipFile(ep_p, "r") as zf:
            for name in zf.namelist():
                if name.startswith("EPUB/text/") and name.endswith(".xhtml"):
                    cnt = zf.read(name).decode("utf-8", errors="replace").count('<ul class="index">')
                    if cnt > 1:
                        frag += cnt - 1
    return frag


def count_html_heading_level_skips(edition_root: str | Path) -> int:
    """Count post-reading-edition heading level skips (`h1->h3`, `h1->h4`, `h2->h4`) in Web and Hugo chapters."""
    root = Path(edition_root)
    skips = 0
    web_ch = root / "web" / "chapters"
    if web_ch.is_dir():
        for hp in sorted(web_ch.glob("*.html")):
            prev = 0
            for m in _HTML_HEADING_RE.finditer(hp.read_text(encoding="utf-8")):
                lvl = int(m.group(1))
                if prev > 0 and lvl > prev + 1:
                    skips += 1
                prev = lvl
    hugo_ch = root / "web" / "hugo" / "chapters"
    if hugo_ch.is_dir():
        for hp in sorted(hugo_ch.glob("*.md")):
            txt = hp.read_text(encoding="utf-8")
            fm = _HUGO_FRONTMATTER_RE.match(txt)
            body = txt[fm.end() :] if fm else txt
            prev = 1
            for m in _HTML_HEADING_RE.finditer(body):
                lvl = int(m.group(1))
                if lvl > prev + 1:
                    skips += 1
                prev = lvl
    return skips


def inspect_print_pdf_overlaps(pdf_path: str | Path) -> dict[str, int]:
    """Count Print PDF pages with overlapping text/table spans (`v03` geometry) or off-page text spans."""
    overlap_pages = 0
    table_overlap_pages = 0
    offpage_pages = 0
    total_overlaps = 0
    table_overlaps = 0
    with fitz.open(pdf_path) as doc:
        for pg in doc:
            width = float(pg.rect.width)
            spans: list[tuple[float, float, float, float, float, float]] = []
            for blk in pg.get_text("dict")["blocks"]:
                for line in blk.get("lines", []):
                    for sp in line.get("spans", []):
                        if sp.get("text", "").strip():
                            x0, y0, x1, y1 = sp["bbox"]
                            spans.append((x0, y0, x1, y1, float(sp["size"]), max(1e-6, (x1 - x0) * (y1 - y0))))
            if any(x1 > width + 0.5 or x0 < -0.5 for x0, _, x1, _, _, _ in spans):
                offpage_pages += 1
            spans.sort(key=lambda s: s[0])
            n_ov = 0
            n_tbl = 0
            count = len(spans)
            for i in range(count):
                ax0, ay0, ax1, ay1, asz, a_area = spans[i]
                ah = max(1e-6, ay1 - ay0)
                for j in range(i + 1, count):
                    bx0, by0, bx1, by1, bsz, b_area = spans[j]
                    if bx0 >= ax1:
                        break
                    iw = min(ax1, bx1) - max(ax0, bx0)
                    ih = min(ay1, by1) - max(ay0, by0)
                    if iw <= 0.0 or ih <= 0.0:
                        continue
                    vo = ih / min(ah, max(1e-6, by1 - by0))
                    if vo > 0.4 and (iw * ih) / min(a_area, b_area) > 0.15:
                        n_ov += 1
                        if max(asz, bsz) <= 7.6:
                            n_tbl += 1
            if n_ov:
                overlap_pages += 1
                total_overlaps += n_ov
            if n_tbl:
                table_overlap_pages += 1
                table_overlaps += n_tbl
    return {
        "overlap_pages": overlap_pages,
        "table_overlap_pages": table_overlap_pages,
        "offpage_pages": offpage_pages,
        "total_overlaps": total_overlaps,
        "table_overlaps": table_overlaps,
    }


def count_ast_thead_rowspan_overflows(ast_doc: dict[str, Any]) -> int:
    """Count table `header_rows` cells whose `rowspan` spills past `len(header_rows)` into `<tbody>`."""
    overflows = 0
    for sec in ast_doc.get("sections") or []:
        for node in _iter_section_content_nodes(sec):
            if node.get("kind") != "table":
                continue
            hrows = node.get("header_rows") or []
            for h_idx, hr in enumerate(hrows):
                for c in hr.get("cells") or []:
                    if h_idx + max(1, int(c.get("rowspan") or 1)) > len(hrows):
                        overflows += 1
    return overflows


def count_ast_section_note_callouts(ast_doc: dict[str, Any]) -> Counter[str]:
    """Count exact `[[NOTE:nid:...]]` callout occurrences across `ast_doc['sections']` (excluding `tables_index` copies)."""
    counts: Counter[str] = Counter()
    for sec in ast_doc.get("sections") or []:
        for node in _iter_section_content_nodes(sec):
            for field in ("tagged_text", "caption_tagged"):
                val = node.get(field)
                if val:
                    counts.update(_AST_NOTE_ID_RE.findall(str(val)))
            for m in node.get("margin_notes") or []:
                if m.get("tagged_text"):
                    counts.update(_AST_NOTE_ID_RE.findall(str(m["tagged_text"])))
            if node.get("kind") == "table":
                for row in list(node.get("header_rows") or []) + list(node.get("body_rows") or []):
                    for cell in row.get("cells") or []:
                        c_txt = cell.get("tagged_text") or cell.get("text")
                        if c_txt:
                            counts.update(_AST_NOTE_ID_RE.findall(str(c_txt)))
        for fn in sec.get("footnotes") or []:
            if fn.get("tagged_text"):
                counts.update(_AST_NOTE_ID_RE.findall(str(fn["tagged_text"])))
            for m in fn.get("margin_notes") or []:
                if m.get("tagged_text"):
                    counts.update(_AST_NOTE_ID_RE.findall(str(m["tagged_text"])))
    return counts


def validate_tei_relaxng(
    tei_files: list[str | Path],
    rng_path: str | Path | None = None,
) -> dict[str, Any]:
    """Validate one or more TEI P5 XML files in a single `/usr/bin/xmllint --relaxng` pass."""
    xmllint_bin = shutil.which("xmllint") or "/usr/bin/xmllint"
    rng = Path(rng_path) if rng_path is not None else (RepoPaths.from_root().schemas_dir / "tei_all.rng")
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


def _find_java_and_epubcheck(repo: RepoPaths) -> tuple[str | None, Path | None]:
    jars = sorted((repo.root / "workspace" / "tools").glob("epubcheck-*/epubcheck.jar"))
    jar = jars[-1] if jars else None
    if jar is None:
        return None, None
    java_candidates = [
        *sorted(Path.home().glob(".local/share/mise/installs/java/*/bin/java")),
        *([Path(p)] for p in [shutil.which("java")] if p and "mise/shims/java" not in p),
    ]
    for cand in java_candidates:
        cpath = cand[0] if isinstance(cand, list) else cand
        if cpath.is_file():
            return str(cpath), jar
    return None, None


def validate_epubcheck_batch(epub_files: list[str | Path], *, paths: RepoPaths | None = None) -> dict[str, Any]:
    """Run official W3C EPUBCheck when `epubcheck.jar` and Java are available locally."""
    repo = paths or RepoPaths.from_root()
    targets = [Path(p) for p in epub_files if Path(p).is_file()]
    java_bin, jar = _find_java_and_epubcheck(repo)
    if not targets or java_bin is None or jar is None:
        return {"available": False, "ok": True, "checked": 0, "failed_files": [], "messages": []}

    tmp_dir = Path(tempfile.mkdtemp())
    try:

        def _run_one(idx_ep: tuple[int, Path]) -> tuple[str, int, list[dict[str, Any]]]:
            idx, ep = idx_ep
            out_j = tmp_dir / f"ep_{idx}.json"
            proc = subprocess.run(
                [java_bin, "-jar", str(jar), "--json", str(out_j), str(ep)],
                capture_output=True,
                text=True,
                check=False,
            )
            msgs = json.loads(out_j.read_text(encoding="utf-8")).get("messages", []) if out_j.is_file() else []
            return str(ep), proc.returncode, msgs

        failed_files: list[str] = []
        bad_msgs: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=min(6, len(targets))) as pool:
            for ep_str, rc, msgs in pool.map(_run_one, enumerate(targets)):
                errs = [m for m in msgs if m.get("severity") in {"FATAL", "ERROR", "WARNING"}]
                if rc != 0 or any(m.get("severity") in {"FATAL", "ERROR"} for m in msgs):
                    failed_files.append(ep_str)
                for m in errs[:10]:
                    bad_msgs.append(
                        {"file": ep_str, "severity": m.get("severity"), "id": m.get("ID"), "message": m.get("message")}
                    )
        return {
            "available": True,
            "ok": len(failed_files) == 0,
            "checked": len(targets),
            "failed_files": failed_files,
            "messages": bad_msgs,
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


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
        errors.append({"surface": surface, "code": code, "file": file, "message": message})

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

    # 2. Manifest, Markdown, Hugo Markdown, Print HTML & TEI P5 XML checks
    em_path = root / "edition_manifest.json"
    if em_path.is_file():
        em_raw = em_path.read_text(encoding="utf-8")
        if "/home/" in em_raw or "/Users/" in em_raw:
            _err(
                "manifest",
                "leaked_local_path",
                "Local home path leaked in edition_manifest.json",
                file="edition_manifest.json",
            )

    ast_note_counts: Counter[str] = Counter()
    ast_total_footnotes = 0
    ast_path = root / "book_ast.json"
    if ast_path.is_file():
        ast_doc_loaded = json.loads(ast_path.read_text(encoding="utf-8"))
        ast_note_counts = count_ast_section_note_callouts(ast_doc_loaded)
        ast_total_footnotes = sum(len(s.get("footnotes") or []) for s in (ast_doc_loaded.get("sections") or []))
        leaked_ast_hygiene = count_ast_leaked_entities_and_pseudo_tags(ast_doc_loaded)
        if leaked_ast_hygiene > 0:
            _err(
                "ast",
                "leaked_html_entity_or_pseudo_tag",
                f"BookAST contains {leaked_ast_hygiene} unescaped HTML character entities or non-canonical pseudo-tags",
                file="book_ast.json",
            )
        escaped_ast_pseudo = count_ast_escaped_pseudo_tags(ast_doc_loaded)
        if escaped_ast_pseudo > 0:
            _err(
                "ast",
                "escaped_html_pseudo_tag",
                f"BookAST contains {escaped_ast_pseudo} escaped HTML/XML pseudo-tag(s) (e.g. &lt;small>)",
                file="book_ast.json",
            )
        from akshara.validation.assembly_integrity import find_duplicate_adjacent_callouts

        dup_callouts = find_duplicate_adjacent_callouts(ast_doc_loaded)
        if dup_callouts:
            _err(
                "ast",
                "duplicate_adjacent_callout",
                f"BookAST contains {len(dup_callouts)} back-to-back duplicate note callout(s) (e.g. {dup_callouts[0]['note_id']})",
                file="book_ast.json",
            )
        thead_overflows = count_ast_thead_rowspan_overflows(ast_doc_loaded)
        if thead_overflows > 0:
            _err(
                "ast",
                "thead_rowspan_overflow",
                f"BookAST contains {thead_overflows} header cell rowspan(s) overflowing <thead> into <tbody>",
                file="book_ast.json",
            )

    for md_path in sorted((root / "markdown").glob("*.md")):
        rel_md = str(md_path.relative_to(root))
        md_txt = md_path.read_text(encoding="utf-8")
        if _RAW_PLACEHOLDER_RE.search(md_txt):
            _err("markdown", "leaked_placeholder", f"Raw compiler placeholder leaked in {rel_md}", file=rel_md)
        if _MD_LAZY_MARGIN_BLOCKQUOTE_RE.search(md_txt):
            _err(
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
                    "markdown",
                    "dropped_ast_footnote_callout",
                    f"Dropped BookAST footnote callout occurrence(s) in {rel_md}: {list(missing_occ.items())[:5]}",
                    file=rel_md,
                )

    hugo_root = root / "web" / "hugo"
    if check_web and hugo_root.is_dir():
        hugo_index = hugo_root / "_index.md"
        if hugo_index.is_file():
            hi_txt = hugo_index.read_text(encoding="utf-8")
            if _RAW_PLACEHOLDER_RE.search(hi_txt):
                _err(
                    "hugo",
                    "leaked_placeholder",
                    "Raw compiler placeholder leaked in web/hugo/_index.md",
                    file="web/hugo/_index.md",
                )
            if "/home/" in hi_txt or "/Users/" in hi_txt:
                _err(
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
            rel_h = str(h_path.relative_to(root))
            h_txt = h_path.read_text(encoding="utf-8")
            if _RAW_PLACEHOLDER_RE.search(h_txt):
                _err("hugo", "leaked_placeholder", f"Raw compiler placeholder leaked in {rel_h}", file=rel_h)
            if "/home/" in h_txt or "/Users/" in h_txt:
                _err("hugo", "leaked_local_path", f"Local home path leaked in {rel_h}", file=rel_h)
            fm_m = _HUGO_FRONTMATTER_RE.match(h_txt)
            h_body = h_txt[fm_m.end() :] if fm_m else h_txt
            if 'data-fn-target="' in h_body or 'class="prose-unit"' in h_body or 'class="apparatus-zone"' in h_body:
                h_parser = _HtmlLinkAndIdInspector()
                h_parser.feed(h_body)
                for dup_id in sorted(k for k, v in Counter(h_parser.ids).items() if v > 1):
                    _err("hugo", "duplicate_html_id", f"Duplicate HTML id={dup_id!r} in {rel_h}", file=rel_h)
                h_id_set = set(h_parser.ids)
                for tag, attr, raw_url in h_parser.links:
                    if attr == "href" and raw_url.startswith("#") and len(raw_url) > 1:
                        frag = unquote(raw_url[1:])
                        if frag not in h_id_set:
                            _err(
                                "hugo",
                                "broken_anchor_fragment",
                                f"Broken anchor #{frag} in <{tag} {attr}={raw_url!r}> in {rel_h}",
                                file=rel_h,
                            )
                hugo_counts.update(html.unescape(x) for x in _HUGO_FN_TARGET_RE.findall(h_body))
            else:
                hugo_counts.update(re.findall(r"\[\^([^\]]+)\]", re.sub(r"^\[\^[^\]]+\]:", "", h_body, flags=re.M)))
        if hugo_files and ast_note_counts:
            missing_hugo = {
                nid: cnt - hugo_counts.get(nid, 0)
                for nid, cnt in ast_note_counts.items()
                if hugo_counts.get(nid, 0) < cnt
            }
            if missing_hugo:
                _err(
                    "hugo",
                    "dropped_ast_footnote_callout",
                    f"Dropped BookAST footnote callout occurrence(s) in web/hugo chapters: {list(missing_hugo.items())[:5]}",
                    file="web/hugo",
                )

    for op_path in sorted((root / "html").glob("*.html")) if (root / "html").is_dir() else []:
        rel_op = str(op_path.relative_to(root))
        op_ids, op_dups, op_links, op_txt = _inspect_html_file(op_path)
        if _RAW_PLACEHOLDER_RE.search(op_txt):
            _err("onepage", "leaked_placeholder", f"Raw compiler placeholder leaked in {rel_op}", file=rel_op)
        for dup_id in op_dups:
            _err("onepage", "duplicate_html_id", f"Duplicate HTML id={dup_id!r} in {rel_op}", file=rel_op)
        for tag, attr, raw_url in op_links:
            if attr == "href" and raw_url.startswith("#") and len(raw_url) > 1:
                frag = unquote(raw_url[1:])
                if frag not in op_ids:
                    _err(
                        "onepage",
                        "broken_anchor_fragment",
                        f"Broken anchor #{frag} in <{tag} {attr}={raw_url!r}> in {rel_op}",
                        file=rel_op,
                    )
        if 'name="viewport"' not in op_txt:
            _err("onepage", "missing_viewport", f"One-page edition has no mobile viewport ({rel_op})", file=rel_op)
        if ast_note_counts:
            ref_cnt = op_txt.count('class="nref"')
            expected_refs = sum(ast_note_counts.values())
            if ref_cnt < expected_refs:
                _err(
                    "onepage",
                    "missing_note_ref",
                    f"One-page edition has {ref_cnt} note marks vs {expected_refs} in BookAST ({rel_op})",
                    file=rel_op,
                )

    # The print edition must carry the house face (D61) and keep #footnote out of repeated table headers (B5/C2).
    from akshara.validation.assembly_integrity import count_typst_header_footnotes

    for typ_p in sorted((root / "print").glob("*.typ")) if (root / "print").is_dir() else []:
        rel_t = str(typ_p.relative_to(root))
        if count_typst_header_footnotes(typ_p.read_text(encoding="utf-8")) > 0:
            _err("print", "typst_header_footnote", f"Typst table.header contains #footnote ({rel_t})", file=rel_t)
    for pdf_path in sorted((root / "print").glob("*.pdf")) if (root / "print").is_dir() else []:
        rel_pdf = str(pdf_path.relative_to(root))
        with fitz.open(pdf_path) as pdf_doc:
            names = {f[3] for page in pdf_doc for f in page.get_fonts(full=True)}
        if not any("EBGaramond" in n for n in names):
            _err("print", "house_face_missing", f"Print PDF does not embed EB Garamond ({rel_pdf})", file=rel_pdf)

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
                epub_doc_footnote_cnt = 0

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
                            "dcterms:conformsTo",
                            "schema:accessMode",
                            "schema:accessModeSufficient",
                            "schema:accessibilityFeature",
                            "schema:accessibilityHazard",
                            "schema:accessibilitySummary",
                            "file-as",
                        ):
                            if f'property="{req_prop}"' not in raw_xml:
                                _err(
                                    "epub",
                                    "missing_epub_a11y_metadata",
                                    f"Missing {req_prop} in {rel_epub}:EPUB/package.opf",
                                    file=rel_epub,
                                )
                        if "<dc:rights>" not in raw_xml:
                            _err(
                                "epub",
                                "missing_epub_dc_rights",
                                f"Missing <dc:rights> in {rel_epub}:EPUB/package.opf",
                                file=rel_epub,
                            )

                    if name.endswith(".xhtml"):
                        epub_doc_footnote_cnt += raw_xml.count('role="doc-footnote"')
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
                                        if "#" in href:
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

                if ast_total_footnotes > 0 and epub_doc_footnote_cnt < ast_total_footnotes:
                    _err(
                        "epub",
                        "missing_epub_dpub_aria_footnotes",
                        f"EPUB has {epub_doc_footnote_cnt} role='doc-footnote' items vs {ast_total_footnotes} in BookAST",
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

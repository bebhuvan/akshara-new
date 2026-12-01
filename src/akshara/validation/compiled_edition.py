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

import json
import re
import shutil
import subprocess
import tempfile
import zipfile
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pymupdf as fitz

from akshara.core.paths import RepoPaths
from akshara.ir.ast_shapes import iter_index_node_and_subentries
from akshara.validation.assembly_integrity import find_duplicate_adjacent_callouts
from akshara.validation.compiled_edition_surfaces import (
    _EPUB_BODY_HEX_COLOR_RE as _EPUB_BODY_HEX_COLOR_RE,
)
from akshara.validation.compiled_edition_surfaces import (
    _EXTERNAL_SCHEMES as _EXTERNAL_SCHEMES,
)
from akshara.validation.compiled_edition_surfaces import (
    _HUGO_FN_TARGET_RE as _HUGO_FN_TARGET_RE,
)
from akshara.validation.compiled_edition_surfaces import (
    _HUGO_FRONTMATTER_RE as _HUGO_FRONTMATTER_RE,
)
from akshara.validation.compiled_edition_surfaces import (
    _MD_LAZY_MARGIN_BLOCKQUOTE_RE as _MD_LAZY_MARGIN_BLOCKQUOTE_RE,
)
from akshara.validation.compiled_edition_surfaces import (
    _RAW_PLACEHOLDER_RE as _RAW_PLACEHOLDER_RE,
)
from akshara.validation.compiled_edition_surfaces import (
    _SELF_CLOSING_SPAN_RE as _SELF_CLOSING_SPAN_RE,
)
from akshara.validation.compiled_edition_surfaces import (
    _TEI_NS as _TEI_NS,
)
from akshara.validation.compiled_edition_surfaces import (
    _XML_ID as _XML_ID,
)
from akshara.validation.compiled_edition_surfaces import (
    _HtmlLinkAndIdInspector as _HtmlLinkAndIdInspector,
)
from akshara.validation.compiled_edition_surfaces import (
    _inspect_html_file as _inspect_html_file,
)
from akshara.validation.compiled_edition_surfaces import (
    check_datasets_surface,
    check_edition_manifest,
    check_epub_surface,
    check_hugo_surface,
    check_markdown_surface,
    check_onepage_surface,
    check_print_surface,
    check_tei_surface,
    check_web_surface,
)

_AST_NOTE_ID_RE = re.compile(r"\[\[NOTE:([^:\]]+):")
_URL_RE = re.compile(r"(?:https?|file)://\S+", re.I)
_LEAKED_HTML_ENTITY_RE = re.compile(r"&(?:#\d{1,7}|#x[0-9a-fA-F]{1,6}|[a-zA-Z][a-zA-Z0-9]{1,15});")
_NON_CANONICAL_TAG_RE = re.compile(r"</?(?!(?:i|b|sc|sup|sub|unclear)>)[a-zA-Z][a-zA-Z0-9-]*(?:\s[^>]*)?>")
_ESCAPED_PSEUDO_TAG_RE = re.compile(r"&lt;[a-zA-Z/!?][^&<>]*?(?:&gt;|>)")
_TYPST_FN_CALL_RE = re.compile(r"#footnote\(numbering:\s*_\s*=>\s*\[([^\]]*)\]\)\[")
_TYPST_PAGE_SPLIT_RE = re.compile(r"#(?:chapter\(|pm\()")
_HTML_HEADING_RE = re.compile(r"<h([1-6])\b", re.I)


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
    tei_files: Sequence[str | Path],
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


def validate_epubcheck_batch(epub_files: Sequence[str | Path], *, paths: RepoPaths | None = None) -> dict[str, Any]:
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


def _check_book_ast(root: Path, errors: list[dict[str, Any]]) -> tuple[Counter[str], int]:
    ast_path = root / "book_ast.json"
    if not ast_path.is_file():
        return Counter(), 0
    ast_doc = json.loads(ast_path.read_text(encoding="utf-8"))
    note_counts = count_ast_section_note_callouts(ast_doc)
    total_footnotes = sum(len(s.get("footnotes") or []) for s in (ast_doc.get("sections") or []))
    leaked_hygiene = count_ast_leaked_entities_and_pseudo_tags(ast_doc)
    if leaked_hygiene > 0:
        errors.append(
            {
                "surface": "ast",
                "code": "leaked_html_entity_or_pseudo_tag",
                "file": "book_ast.json",
                "message": f"BookAST contains {leaked_hygiene} unescaped HTML character entities or non-canonical pseudo-tags",
            }
        )
    escaped_pseudo = count_ast_escaped_pseudo_tags(ast_doc)
    if escaped_pseudo > 0:
        errors.append(
            {
                "surface": "ast",
                "code": "escaped_html_pseudo_tag",
                "file": "book_ast.json",
                "message": f"BookAST contains {escaped_pseudo} escaped HTML/XML pseudo-tag(s) (e.g. &lt;small>)",
            }
        )
    dup_callouts = find_duplicate_adjacent_callouts(ast_doc)
    if dup_callouts:
        errors.append(
            {
                "surface": "ast",
                "code": "duplicate_adjacent_callout",
                "file": "book_ast.json",
                "message": f"BookAST contains {len(dup_callouts)} back-to-back duplicate note callout(s) (e.g. {dup_callouts[0]['note_id']})",
            }
        )
    thead_overflows = count_ast_thead_rowspan_overflows(ast_doc)
    if thead_overflows > 0:
        errors.append(
            {
                "surface": "ast",
                "code": "thead_rowspan_overflow",
                "file": "book_ast.json",
                "message": f"BookAST contains {thead_overflows} header cell rowspan(s) overflowing <thead> into <tbody>",
            }
        )
    return note_counts, total_footnotes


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

    if check_web:
        check_web_surface(root, errors, require_shelf_and_proofing=require_shelf_and_proofing)
    check_edition_manifest(root, errors)
    ast_note_counts, ast_total_footnotes = _check_book_ast(root, errors)
    check_markdown_surface(root, ast_note_counts, errors)
    if check_web:
        check_hugo_surface(root, ast_note_counts, errors)
    check_onepage_surface(root, ast_note_counts, errors)
    check_print_surface(root, errors)
    check_tei_surface(root, errors)
    if check_epub:
        check_epub_surface(root, ast_total_footnotes, errors)
    if check_datasets:
        check_datasets_surface(root, errors)

    is_ok = len(errors) == 0
    return {
        "ok": is_ok,
        "valid": is_ok,
        "edition_root": str(root),
        "error_count": len(errors),
        "errors": errors,
    }

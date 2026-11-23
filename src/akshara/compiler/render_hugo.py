"""Unified Hugo Editorial Content & Cover-Aware Bundle Renderer built from BookAST."""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import shutil
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from akshara.compiler.reading_edition import verse_inner_html
from akshara.compiler.covers import COVER_ARCHETYPES, resolve_cover_archetype
from akshara.core.atomic import atomic_write_json, atomic_write_text
from akshara.core.tags import render_tagged_to_html, split_tagged_lines

DEFAULT_PROOFING_APP_URL = "https://proof.akshara.ink"

_SECRET_OR_LOCAL_PATH_RE = re.compile(r"(?:AIza[0-9A-Za-z\-_]{30,}|sk-[0-9A-Za-z\-_]{20,}|/home/[A-Za-z0-9._\-]+/)")
_NOTE_PLACEHOLDER_HTML_RE = re.compile(r"<sup>\[\[NOTE:([^:\]]+):(?:(\d+):)?([^\]]+)\]\]</sup>")
_BARE_NOTE_PLACEHOLDER_HTML_RE = re.compile(r"\[\[NOTE:([^:\]]+):(?:(\d+):)?([^\]]+)\]\]")
_FOLIO_PLACEHOLDER_HTML_RE = re.compile(r"\[\[FOLIO:(\d+):(.*?)\]\]")
_FNFOLIO_PLACEHOLDER_HTML_RE = re.compile(r"\[\[FNFOLIO:(\d+):(.*?)\]\]")
_ANY_FOLIO_RE = re.compile(r"\[\[(?:FN)?FOLIO:(\d+):(.*?)\]\]")
_INDEX_LOCATOR_NUM_RE = re.compile(
    r"(?:(?<=,\s)|(?<=;\s)|(?<=:\s)|(?<=\.\s)|(?<=[–—-]))(\d{1,4}|[ivxlcdm]{1,7})(?=(?:\s*[,;.:]|\s*[–—-]\s*(?:\d+|[ivxlcdm]+)|\s*$))",
    re.IGNORECASE,
)
_INDEX_LEADING_LOCATOR_RE = re.compile(
    r"^(\s*)(\d{1,4}|[ivxlcdm]{1,7})(?=(?:\s*[,;.:]|\s*[–—-]\s*(?:\d+|[ivxlcdm]+)|\s*$))"
)
_INDEX_ABBREV_DOT_END_RE = re.compile(
    r"\b(?:n|no|nos|pp?|vol|vols|ff|seq|cf|q\.v|etc|ib|ibid|id|op|cit)\.$", re.IGNORECASE
)
_INDEX_ERA_BEFORE_RE = re.compile(
    r"\b(?:b\.\s*c\.?|a\.\s*d\.?|a\.\s*h\.?|b\.c\.?|a\.d\.?|a\.h\.?|samvat|śaka|saka)\s*(?:[–—-]\s*\d{1,4}\s*)?$",
    re.IGNORECASE,
)
_INDEX_ERA_AFTER_RE = re.compile(
    r"^\s*(?:[–—-]\s*\d{1,4}\s*)?(?:b\.\s*c\.?|a\.\s*d\.?|a\.\s*h\.?|b\.c\.?|a\.d\.?|a\.h\.?)(?!\w)",
    re.IGNORECASE,
)
_STRIP_HTML_TAGS_RE = re.compile(r"<[^>]+>")
_HONORIFIC_RE = re.compile(r"^(?:sir|dr\.?|prof\.?|rev\.?)\s+", re.IGNORECASE)


def scrub_local_paths(text: str) -> str:
    """Redact local `/home/<user>/` paths and API token patterns from public text."""
    return _SECRET_OR_LOCAL_PATH_RE.sub("[REDACTED_LOCAL]", text)


def format_proofing_href(
    proof_base_url: str,
    *,
    book_id: str,
    page_number: int | None = None,
    from_chapters_subdir: bool = False,
) -> str:
    """Build external Worker desk/book link or relative proofing link."""
    eff = (proof_base_url or "").strip() or os.environ.get("AKSHARA_PROOFING_URL", DEFAULT_PROOFING_APP_URL).strip()
    if eff.startswith(("http://", "https://")):
        base = eff.rstrip("/")
        if page_number is not None:
            return f"{base}/#desk/{book_id}/{page_number}"
        return f"{base}/#book/{book_id}"
    prefix = f"../{eff}" if from_chapters_subdir else eff
    if page_number is not None:
        return f"{prefix}#page-{page_number}"
    return prefix


def _slugify_author(name: str) -> str:
    clean = _HONORIFIC_RE.sub("", name.strip())
    slug = re.sub(r"[^a-z0-9]+", "-", clean.lower()).strip("-")
    return slug or "unknown"


def _yaml_scalar(val: Any) -> str:
    if val is None:
        return '""'
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return str(val)
    return json.dumps(str(val).replace("\r\n", "\n").replace("\r", "\n"), ensure_ascii=False)


def _dump_yaml_list(items: list[Any], indent: int) -> list[str]:
    pad = " " * indent
    lines: list[str] = []
    for item in items:
        if isinstance(item, dict):
            if not item:
                lines.append(f"{pad}- {{}}")
            else:
                first = True
                for dk, dv in item.items():
                    prefix = f"{pad}- " if first else f"{pad}  "
                    first = False
                    lines.extend(_dump_yaml_kv(dk, dv, indent + 2, prefix=prefix))
        elif isinstance(item, list):
            if not item:
                lines.append(f"{pad}- []")
            else:
                lines.append(f"{pad}-")
                lines.extend(_dump_yaml_list(item, indent + 2))
        else:
            lines.append(f"{pad}- {_yaml_scalar(item)}")
    return lines


def _dump_yaml_kv(
    key: str,
    val: Any,
    indent: int,
    *,
    prefix: str | None = None,
) -> list[str]:
    pad = " " * indent
    head = f"{prefix if prefix is not None else pad}{key}"
    if isinstance(val, dict):
        if not val:
            return [f"{head}: {{}}"]
        return [f"{head}:", *_dump_yaml_lines(val, indent + 2)]
    if isinstance(val, list):
        if not val:
            return [f"{head}: []"]
        return [f"{head}:", *_dump_yaml_list(val, indent + 2)]
    if isinstance(val, str) and "\n" in val.replace("\r\n", "\n").rstrip("\n"):
        norm = val.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
        if norm and not norm[0].isspace():
            inner_pad = " " * (indent + 2)
            out = [f"{head}: |-"]
            for ln in norm.split("\n"):
                out.append(f"{inner_pad}{ln}" if ln else "")
            return out
    return [f"{head}: {_yaml_scalar(val)}"]


def _dump_yaml_lines(obj: dict[str, Any], indent: int = 0) -> list[str]:
    lines: list[str] = []
    for key, val in obj.items():
        lines.extend(_dump_yaml_kv(key, val, indent))
    return lines


def dump_hugo_frontmatter_md(frontmatter: dict[str, Any], body: str) -> str:
    """Serialize YAML frontmatter + Markdown/HTML body with zero external YAML dependency."""
    yml = "\n".join(_dump_yaml_lines(frontmatter))
    return f"---\n{yml}\n---\n\n{body.rstrip()}\n"


def _scan_url_for_page(archive_id: str | None, page_number: int) -> str:
    aid = (archive_id or "").strip()
    if not aid:
        return ""
    return f"https://archive.org/download/{aid}/page/n{max(0, page_number - 1)}_w1400.jpg"


def _resolve_inline_markers_html(
    tagged_text: str,
    *,
    archive_id: str | None,
    emitted_ref_ids: dict[str, str],
    seen_page_ids: set[int],
) -> str:
    rendered = render_tagged_to_html(tagged_text)

    def _sub_note(m: re.Match[str]) -> str:
        raw_nid = html.unescape(m.group(1))
        nid_esc = html.escape(raw_nid)
        occ = m.group(2) or "1"
        raw_ref = f"ref-{raw_nid}" if occ == "1" else f"ref-{raw_nid}-{occ}"
        seq_key = f"__seq__:{raw_nid}"
        if raw_nid not in emitted_ref_ids:
            emitted_ref_ids[raw_nid] = raw_ref
            emitted_ref_ids[seq_key] = "1"
        else:
            nxt = int(emitted_ref_ids.get(seq_key, "1")) + 1
            while nxt < 1000 and f"ref-{raw_nid}-{nxt}" == emitted_ref_ids[raw_nid]:
                nxt += 1
            emitted_ref_ids[seq_key] = str(nxt)
            raw_ref = f"ref-{raw_nid}-{nxt}"
        ref_id = html.escape(raw_ref)
        marker_esc = html.escape(html.unescape(m.group(3)))
        return (
            f'<sup class="fn-ref"><a id="{ref_id}" href="#{nid_esc}" '
            f'data-fn-target="{nid_esc}" role="doc-noteref">{marker_esc}</a></sup>'
        )

    rendered = _NOTE_PLACEHOLDER_HTML_RE.sub(_sub_note, rendered)
    rendered = _BARE_NOTE_PLACEHOLDER_HTML_RE.sub(_sub_note, rendered)

    def _sub_folio(m: re.Match[str]) -> str:
        pnum = int(m.group(1))
        folio_txt = html.escape(html.unescape(m.group(2)))
        scan = _scan_url_for_page(archive_id, pnum)
        id_attr = ""
        if pnum not in seen_page_ids:
            seen_page_ids.add(pnum)
            id_attr = f' id="page-{pnum}"'
        if not scan:
            return f'<span class="folio-turn"{id_attr}>[p. {folio_txt}]</span>'
        return (
            f'<button type="button" class="folio-trigger folio-turn"{id_attr} '
            f'data-page="{pnum}" data-folio="{folio_txt}" data-scan="{html.escape(scan)}" '
            f'aria-label="Inspect original scan for page {folio_txt}">[p. {folio_txt}]</button>'
        )

    def _sub_fnfolio(m: re.Match[str]) -> str:
        pnum = int(m.group(1))
        folio_txt = html.escape(html.unescape(m.group(2)))
        id_attr = ""
        if pnum not in seen_page_ids:
            seen_page_ids.add(pnum)
            id_attr = f' id="page-{pnum}"'
        return f'<span class="folio-turn"{id_attr}>[p. {folio_txt}]</span>'

    rendered = _FOLIO_PLACEHOLDER_HTML_RE.sub(_sub_folio, rendered)
    rendered = _FNFOLIO_PLACEHOLDER_HTML_RE.sub(_sub_fnfolio, rendered)
    return rendered


def _section_file_slug(sec: dict[str, Any], idx: int) -> str:
    slug = str(sec["slug"])
    return slug if re.match(r"^\d{2,}-", slug) else f"{idx + 1:02d}-{slug}"


def _collect_folio_targets(sections: list[dict[str, Any]]) -> dict[str, tuple[str, int]]:
    targets: dict[str, tuple[str, int]] = {}
    for idx, sec in enumerate(sections):
        chap_file_slug = _section_file_slug(sec, idx)

        def _rec(pnum: int, fol_raw: str) -> None:
            fol_clean = fol_raw.strip()
            if fol_clean and fol_clean not in targets:
                targets[fol_clean] = (chap_file_slug, pnum)

        for node in sec.get("nodes") or []:
            k = node.get("kind")
            if k in {"page_anchor", "missing_page_banner"}:
                p = int(node["page_number"])
                _rec(p, str(node.get("printed_folio") or p))
                continue
            for field in ("tagged_text", "caption_tagged"):
                val = node.get(field)
                if isinstance(val, str) and "FOLIO:" in val:
                    for m in _ANY_FOLIO_RE.finditer(val):
                        _rec(int(m.group(1)), m.group(2))
            for mn in node.get("margin_notes") or []:
                mt = str(mn.get("tagged_text") or "")
                if "FOLIO:" in mt:
                    for m in _ANY_FOLIO_RE.finditer(mt):
                        _rec(int(m.group(1)), m.group(2))
            if k == "table":
                for row in [*(node.get("header_rows") or []), *(node.get("body_rows") or [])]:
                    for cell in row.get("cells") or []:
                        ct = str(cell.get("tagged_text") or "")
                        if "FOLIO:" in ct:
                            for m in _ANY_FOLIO_RE.finditer(ct):
                                _rec(int(m.group(1)), m.group(2))
        for fn in sec.get("footnotes") or []:
            ft = str(fn.get("tagged_text") or "")
            if "FOLIO:" in ft:
                for m in _ANY_FOLIO_RE.finditer(ft):
                    _rec(int(m.group(1)), m.group(2))
    return targets


def index_line_continues_locators(prev_plain: str) -> bool:
    s = prev_plain.rstrip()
    return bool(s) and (not s.endswith((".", "?", "!")) or bool(_INDEX_ABBREV_DOT_END_RE.search(s)))


def linkify_index_folios_html(
    rendered_html: str,
    *,
    folio_targets: dict[str, tuple[str, int]] | None,
    build_href: Callable[[str, int], str],
    allow_leading_locator: bool = False,
) -> str:
    if not folio_targets or not rendered_html:
        return rendered_html
    parts = re.split(
        r"(<a\b[\s\S]*?</a>|<button\b[\s\S]*?</button>"
        r"|<span\b[^>]*\bclass=[\"'][^\"']*\bfolio-(?:turn|trigger)\b[^\"']*[\"'][^>]*>[\s\S]*?</span>"
        r"|<[^>]+>)",
        rendered_html,
    )
    plain_parts = [(_STRIP_HTML_TAGS_RE.sub("", p) if i % 2 == 1 else p) for i, p in enumerate(parts)]
    out: list[str] = []
    for idx, seg in enumerate(parts):
        if idx % 2 == 1 or not seg:
            out.append(seg)
            continue
        prefix_plain = "".join(plain_parts[:idx])
        suffix_plain = "".join(plain_parts[idx + 1 :])

        def _repl_tok(tok: str, start: int, end: int) -> str:
            hit = folio_targets.get(tok) or folio_targets.get(tok.lower())
            if not hit:
                return tok
            if _INDEX_ERA_BEFORE_RE.search(prefix_plain + seg[:start]) or _INDEX_ERA_AFTER_RE.search(
                seg[end:] + suffix_plain
            ):
                return tok
            t_slug, t_pnum = hit
            return (
                f'<a class="index-folio-link" href="{html.escape(build_href(t_slug, t_pnum))}">{html.escape(tok)}</a>'
            )

        prev_tag = parts[idx - 1] if idx >= 1 else ""
        can_lead = (idx == 0 and allow_leading_locator) or (
            idx >= 2 and ("folio-turn" in prev_tag or "folio-trigger" in prev_tag)
        )
        lead_done = 0
        if can_lead:
            m_lead = _INDEX_LEADING_LOCATOR_RE.match(seg)
            if m_lead:
                lead_done = m_lead.end(2)
                lead_out = f"{m_lead.group(1)}{_repl_tok(m_lead.group(2), m_lead.start(2), m_lead.end(2))}"
            else:
                lead_out = ""
        else:
            lead_out = ""
        tail_seg = seg[lead_done:]
        tail_out = _INDEX_LOCATOR_NUM_RE.sub(
            lambda m: _repl_tok(m.group(1), lead_done + m.start(1), lead_done + m.end(1)), tail_seg
        )
        out.append(lead_out + tail_out)
    return "".join(out)


def _linkify_index_folios_html(
    rendered_html: str,
    *,
    book_id: str,
    cur_file_slug: str,
    folio_targets: dict[str, tuple[str, int]],
    allow_leading_locator: bool = False,
) -> str:
    return linkify_index_folios_html(
        rendered_html,
        folio_targets=folio_targets,
        build_href=lambda t_slug, t_pnum: (
            f"#page-{t_pnum}" if t_slug == cur_file_slug else f"/books/{book_id}/chapters/{t_slug}/#page-{t_pnum}"
        ),
        allow_leading_locator=allow_leading_locator,
    )


def _format_section_badge(sec: dict[str, Any], idx: int) -> str:
    kind = str(sec.get("kind") or "chapter").lower()
    title = str(sec.get("title") or "").strip()
    fixed = {"frontmatter": "FRONTMATTER", "preface": "PREFACE", "contents": "CONTENTS", "index": "INDEX"}
    if kind in fixed:
        return fixed[kind]
    if kind == "appendix":
        m = re.search(r"appendix\s+([ivx0-9a-z]+)", title, re.I)
        return f"APP. {m.group(1).upper()}" if m else "APPENDIX"
    m = re.search(r"(?:chapter|chap\.?)\s+([ivxlcdm0-9]+)", title, re.I)
    return m.group(1).upper() if m else f"{idx + 1:02d}"


def _build_book_description(ast_doc: dict[str, Any]) -> str:
    meta = ast_doc.get("metadata") or {}
    sub = str(meta.get("subtitle") or "").strip()
    authors = ", ".join(meta.get("authors") or ["Public Domain"])
    yr = meta.get("publication_year") or ""
    imprint = str(meta.get("imprint") or "").strip()
    arch = (meta.get("taxonomy") or {}).get("archival_tags") or {}
    period = str(arch.get("period_covered") or meta.get("period_covered") or "").strip()
    regions = ", ".join(str(r) for r in (arch.get("regions") or meta.get("regions") or []) if r)
    subjects = ", ".join(
        str(s).replace("_", " ") for s in (arch.get("subjects") or meta.get("subjects") or [])[:5] if s
    )
    parts = (
        [sub.rstrip(".") + "."] if sub else [f"A primary historical edition by {authors} ({yr or 'Public Domain'})."]
    )
    details = [
        d
        for d in (
            f"spanning {period}" if period else "",
            f"covering {regions}" if regions else "",
            f"focusing on {subjects.lower()}" if subjects else "",
        )
        if d
    ]
    if details:
        parts.append("Archival scope: " + "; ".join(details) + ".")
    if imprint:
        parts.append(f"Original imprint: {imprint} ({yr})." if yr else f"Original imprint: {imprint}.")
    return " ".join(parts)


def _extract_featured_quote(ast_doc: dict[str, Any]) -> str:
    for sec in ast_doc.get("sections") or []:
        if str(sec.get("kind") or "").lower() in {"frontmatter", "contents", "index"}:
            continue
        for node in sec.get("nodes") or []:
            if node.get("kind") in {"epigraph", "blockquote", "paragraph"}:
                txt = re.sub(r"\s+", " ", str(node.get("plain_text") or "")).strip()
                txt = re.sub(r"^\[\[(?:NOTE|FOLIO|FNFOLIO):.*?\]\]\s*", "", txt)
                if 70 <= len(txt) <= 240 and not txt.lower().startswith("chapter"):
                    return txt
    return ""


def _render_hugo_section_body_html(
    ast_doc: dict[str, Any],
    sec: dict[str, Any],
    *,
    cur_file_slug: str,
    folio_targets: dict[str, tuple[str, int]],
    table_csv_map: dict[str, tuple[str, str]],
    proof_base_url: str,
) -> tuple[str, int, int]:
    book_id = str(ast_doc["book_id"])
    archive_id = (ast_doc.get("metadata") or {}).get("archive_id")
    body_parts: list[str] = []
    emitted_ref_ids: dict[str, str] = {}
    seen_page_ids: set[int] = set()
    table_count = 0

    def _margins(m_notes: list[dict[str, Any]]) -> str:
        if not m_notes:
            return ""
        items = []
        for m in m_notes:
            cls = "shoulder-sidenote is-locus" if m.get("role") == "locus" else "shoulder-sidenote"
            inner_m = _resolve_inline_markers_html(
                str(m.get("tagged_text") or ""),
                archive_id=archive_id,
                emitted_ref_ids=emitted_ref_ids,
                seen_page_ids=seen_page_ids,
            )
            items.append(f'<aside class="{cls}">{inner_m}</aside>')
        return f'<div class="sidenote-stack">{"".join(items)}</div>'

    sec_nodes = list(sec.get("nodes") or [])
    n_idx = 0
    while n_idx < len(sec_nodes):
        node = sec_nodes[n_idx]
        kind = node.get("kind")

        if kind == "list_item":
            li_html: list[str] = []
            list_margins: list[dict[str, Any]] = []
            while n_idx < len(sec_nodes) and sec_nodes[n_idx].get("kind") == "list_item":
                lnode = sec_nodes[n_idx]
                list_margins.extend(lnode.get("margin_notes") or [])
                li_inner = _resolve_inline_markers_html(
                    str(lnode.get("tagged_text") or ""),
                    archive_id=archive_id,
                    emitted_ref_ids=emitted_ref_ids,
                    seen_page_ids=seen_page_ids,
                )
                li_html.append(f"<li>{li_inner}</li>")
                n_idx += 1
            body_parts.append(
                f'<div class="prose-unit">{_margins(list_margins)}<ul class="editorial-list">{"".join(li_html)}</ul></div>'
            )
            continue

        if kind == "page_anchor":
            pnum = int(node["page_number"])
            folio = html.escape(str(node.get("printed_folio") or pnum))
            scan = _scan_url_for_page(archive_id, pnum)
            id_attr = ""
            if pnum not in seen_page_ids:
                seen_page_ids.add(pnum)
                id_attr = f' id="page-{pnum}"'
            if scan:
                marker_el = (
                    f'<button type="button" class="folio-trigger" data-page="{pnum}" data-folio="{folio}" '
                    f'data-scan="{html.escape(scan)}" aria-label="Inspect scan for page {folio}">[p. {folio}]</button>'
                )
            else:
                marker_el = f'<span class="folio-turn">[p. {folio}]</span>'
            body_parts.append(f'<div class="page-rail-marker"{id_attr}>{marker_el}</div>')
        elif kind == "missing_page_banner":
            pnum = int(node["page_number"])
            id_attr = ""
            if pnum not in seen_page_ids:
                seen_page_ids.add(pnum)
                id_attr = f' id="page-{pnum}"'
            links: list[str] = []
            if archive_id:
                ia_link = f"https://archive.org/details/{archive_id}/page/n{max(0, pnum - 1)}/mode/1up"
                links.append(
                    f'<a href="{html.escape(ia_link)}" target="_blank" rel="noopener">Inspect on Archive.org ↗</a>'
                )
            proof_link = format_proofing_href(proof_base_url, book_id=book_id, page_number=pnum)
            links.append(
                f'<a href="{html.escape(proof_link)}" target="_blank" rel="noopener">Transcribe from Scan →</a>'
            )
            body_parts.append(
                f'<aside class="missing-page-alert" role="alert"{id_attr}>'
                f"<strong>Archival Gap · Leaf {pnum}:</strong> {html.escape(str(node.get('message') or 'Page unavailable'))} "
                f"{' · '.join(links)}"
                f"</aside>"
            )
        elif kind == "heading":
            lvl = max(1, min(3, int(node.get("level") or 2)))
            tag = f"h{lvl + 1}"
            sidenotes_html = _margins(node.get("margin_notes") or [])
            inner = _resolve_inline_markers_html(
                str(node.get("tagged_text") or ""),
                archive_id=archive_id,
                emitted_ref_ids=emitted_ref_ids,
                seen_page_ids=seen_page_ids,
            )
            h_el = f'<{tag} class="sec-h{lvl}">{inner}</{tag}>'
            body_parts.append(f'<div class="prose-unit">{sidenotes_html}{h_el}</div>' if sidenotes_html else h_el)
        elif kind in {"paragraph", "blockquote", "imprint"}:
            sidenotes_html = _margins(node.get("margin_notes") or [])
            inner = _resolve_inline_markers_html(
                str(node.get("tagged_text") or ""),
                archive_id=archive_id,
                emitted_ref_ids=emitted_ref_ids,
                seen_page_ids=seen_page_ids,
            )
            if kind == "blockquote":
                body_parts.append(
                    f'<div class="prose-unit">{sidenotes_html}<blockquote><p>{inner}</p></blockquote></div>'
                )
            else:
                cls = "imprint-line" if kind == "imprint" else "prose-p"
                body_parts.append(f'<div class="prose-unit">{sidenotes_html}<p class="{cls}">{inner}</p></div>')
        elif kind in {"verse", "epigraph"}:
            sidenotes_html = _margins(node.get("margin_notes") or [])
            line_htmls = [
                _resolve_inline_markers_html(
                    ln, archive_id=archive_id, emitted_ref_ids=emitted_ref_ids, seen_page_ids=seen_page_ids
                )
                for ln in split_tagged_lines(str(node.get("tagged_text") or ""))
                if ln.strip()
            ]
            lines_html = "<br>\n".join(line_htmls)
            if kind == "verse":
                lines_html = verse_inner_html(line_htmls, stanza_label=node.get("stanza_label"))
            if kind == "epigraph":
                body_parts.append(
                    f'<div class="prose-unit">{sidenotes_html}<blockquote class="epigraph-block"><p>{lines_html}</p></blockquote></div>'
                )
            else:
                body_parts.append(
                    f'<div class="prose-unit">{sidenotes_html}<div class="verse-stanza">{lines_html}</div></div>'
                )
        elif kind == "toc_entry":
            inner = _resolve_inline_markers_html(
                str(node.get("tagged_text") or ""),
                archive_id=archive_id,
                emitted_ref_ids=emitted_ref_ids,
                seen_page_ids=seen_page_ids,
            )
            body_parts.append(f'<p class="printed-toc-line">{inner}</p>')
        elif kind == "index_entry":
            idx_lines = []
            prev_plain_line = ""
            for ln in split_tagged_lines(str(node.get("tagged_text") or "")):
                if not ln.strip():
                    continue
                ln_html = _resolve_inline_markers_html(
                    ln, archive_id=archive_id, emitted_ref_ids=emitted_ref_ids, seen_page_ids=seen_page_ids
                )
                idx_lines.append(
                    _linkify_index_folios_html(
                        ln_html,
                        book_id=book_id,
                        cur_file_slug=cur_file_slug,
                        folio_targets=folio_targets,
                        allow_leading_locator=index_line_continues_locators(prev_plain_line),
                    )
                )
                prev_plain_line = re.sub(r"<[^>]+>", "", ln).strip()
            body_parts.append(f'<p class="index-entry">{"<br>".join(idx_lines)}</p>')
        elif kind == "margin_note":
            body_parts.append(f'<div class="prose-unit">{_margins([node])}</div>')
        elif kind == "figure":
            sidenotes_html = _margins(node.get("margin_notes") or [])
            img_rel = str(node.get("image_src") or "")
            fname = Path(img_rel).name if img_rel else ""
            if fname:
                img_html = (
                    f'<img src="/figures/{html.escape(book_id)}/{html.escape(fname)}" '
                    f'alt="{html.escape(str(node.get("alt_text") or ""))}" loading="lazy">'
                )
            else:
                ph = node.get("placeholder_label") or f"[Plate on p. {node.get('printed_folio', '')}]"
                img_html = f'<div class="figure-placeholder">{html.escape(str(ph))}</div>'
            cap_html = ""
            if node.get("caption_tagged"):
                cap_inner = _resolve_inline_markers_html(
                    str(node["caption_tagged"]),
                    archive_id=archive_id,
                    emitted_ref_ids=emitted_ref_ids,
                    seen_page_ids=seen_page_ids,
                )
                cap_html = f"<figcaption>{cap_inner}</figcaption>"
            fig_el = f'<figure class="archival-plate" id="{html.escape(str(node.get("figure_id") or ""))}">{img_html}{cap_html}</figure>'
            body_parts.append(f'<div class="prose-unit">{sidenotes_html}{fig_el}</div>' if sidenotes_html else fig_el)
        elif kind == "table":
            table_count += 1
            tid = str(node.get("table_id") or f"tbl-{table_count:03d}")
            sidenotes_html = _margins(node.get("margin_notes") or [])
            if node.get("caption_tagged"):
                cap = (
                    "<caption>"
                    + _resolve_inline_markers_html(
                        str(node["caption_tagged"]),
                        archive_id=archive_id,
                        emitted_ref_ids=emitted_ref_ids,
                        seen_page_ids=seen_page_ids,
                    )
                    + "</caption>"
                )
            elif node.get("caption"):
                cap = f"<caption>{html.escape(str(node['caption']))}</caption>"
            else:
                cap = ""

            thead_html = ""
            if node.get("header_rows"):
                h_rows = []
                for r in node["header_rows"]:
                    ths = []
                    for c in r.get("cells") or []:
                        cs = f' colspan="{c["colspan"]}"' if int(c.get("colspan") or 1) > 1 else ""
                        rs = f' rowspan="{c["rowspan"]}"' if int(c.get("rowspan") or 1) > 1 else ""
                        cell_in = _resolve_inline_markers_html(
                            str(c.get("tagged_text") or ""),
                            archive_id=archive_id,
                            emitted_ref_ids=emitted_ref_ids,
                            seen_page_ids=seen_page_ids,
                        )
                        ths.append(f'<th scope="col"{cs}{rs}>{cell_in}</th>')
                    h_rows.append(f"<tr>{''.join(ths)}</tr>")
                thead_html = f"<thead>{''.join(h_rows)}</thead>"

            b_rows = []
            for r in node.get("body_rows") or []:
                role_cls = f' class="row-{html.escape(str(r.get("role") or "data"))}"'
                tds = []
                for c in r.get("cells") or []:
                    cs = f' colspan="{c["colspan"]}"' if int(c.get("colspan") or 1) > 1 else ""
                    rs = f' rowspan="{c["rowspan"]}"' if int(c.get("rowspan") or 1) > 1 else ""
                    al = ' class="num"' if c.get("align") == "right" else ""
                    cell_in = _resolve_inline_markers_html(
                        str(c.get("tagged_text") or ""),
                        archive_id=archive_id,
                        emitted_ref_ids=emitted_ref_ids,
                        seen_page_ids=seen_page_ids,
                    )
                    tds.append(f"<td{al}{cs}{rs}>{cell_in}</td>")
                b_rows.append(f"<tr{role_cls}>{''.join(tds)}</tr>")

            csv_bar = ""
            if tid in table_csv_map:
                dip_url, tidy_url = table_csv_map[tid]
                links = [f'<a href="{html.escape(dip_url)}" download>Diplomatic CSV</a>'] if dip_url else []
                if tidy_url:
                    links.append(f'<a href="{html.escape(tidy_url)}" download>Tidy CSV</a>')
                if links:
                    csv_bar = (
                        f'<div class="table-toolbar">'
                        f'<span class="table-id-badge">{html.escape(tid.upper())} · FOLIO '
                        f"{html.escape(str(node.get('printed_folio') or node.get('start_page') or ''))}</span>"
                        f'<span class="table-csv-links">{" · ".join(links)}</span>'
                        f"</div>"
                    )
            table_block = (
                f'<div class="ledger-table-block" id="{html.escape(tid)}">{csv_bar}'
                f'<div class="ledger-table-wrap" role="region" aria-label="Statistical table" tabindex="0">'
                f'<table class="ledger-table">{cap}{thead_html}<tbody>{"".join(b_rows)}</tbody></table></div></div>'
            )
            body_parts.append(
                f'<div class="prose-unit">{sidenotes_html}{table_block}</div>' if sidenotes_html else table_block
            )

        n_idx += 1

    sec_start = int(sec.get("start_page") or 0)
    if sec_start > 0 and sec_start not in seen_page_ids:
        seen_page_ids.add(sec_start)
        body_parts.insert(0, f'<span id="page-{sec_start}" class="sec-page-anchor" aria-hidden="true"></span>')

    footnotes = sec.get("footnotes") or []
    footnotes_html = ""
    if footnotes:
        fn_items = []
        for fn in footnotes:
            raw_nid = str(fn["note_id"])
            nid = html.escape(raw_nid)
            lbl = html.escape(str(fn.get("label") or "*"))
            fol_esc = html.escape(str(fn.get("printed_folio") or fn.get("page_number") or ""))
            lbl_disp = lbl if str(fn.get("label") or "").startswith("[") else f"{lbl}."
            if raw_nid in emitted_ref_ids:
                target_ref = html.escape(emitted_ref_ids[raw_nid])
                back_html = f'<a class="fn-backlink" href="#{target_ref}" aria-label="Return to text">{lbl_disp}</a>'
            elif fn.get("is_unlinked"):
                lbl_prefix = f"{lbl} · " if fn.get("label") not in {"Unmarked", "Note"} else ""
                back_html = (
                    f'<strong class="fn-backlink fn-unlinked">{lbl_prefix}[Unlinked note, p. {fol_esc}]</strong>'
                )
            else:
                back_html = f'<strong class="fn-backlink">{lbl_disp}</strong>'
            fn_body = _resolve_inline_markers_html(
                str(fn.get("tagged_text") or ""),
                archive_id=archive_id,
                emitted_ref_ids=emitted_ref_ids,
                seen_page_ids=seen_page_ids,
            )
            fn_items.append(
                f'<li id="{nid}" class="apparatus-item" role="doc-endnote">{back_html} <span class="fn-body">{fn_body}</span></li>'
            )
        footnotes_html = (
            '<section class="apparatus-zone" aria-label="Footnotes">'
            '<h2 class="apparatus-heading">Critical Apparatus &amp; Notes</h2>'
            f'<ol class="apparatus-list">{"".join(fn_items)}</ol>'
            "</section>"
        )

    raw_out = "".join(body_parts) + footnotes_html
    return re.sub(r"\n{2,}", "\n", raw_out), len(footnotes), table_count


def render_hugo_edition(
    ast_doc: dict[str, Any],
    out_hugo_dir: str | Path,
    *,
    rubric_report: dict[str, Any] | None = None,
    editorial_note_md: str = "",
    tables_manifest: dict[str, Any] | None = None,
    cover_info: dict[str, str] | None = None,
    figures_dir: str | Path | None = None,
    proof_base_url: str = DEFAULT_PROOFING_APP_URL,
    release_repo: str = "bebhuvan/akshara-library",
    edition_date: str | None = None,
) -> dict[str, Any]:
    """Emit Hugo book bundle (`_index.md`, `chapters/*.md`, `hugo_manifest.json`) strictly from `BookAST`."""
    hugo_root = Path(out_hugo_dir)
    shutil.rmtree(hugo_root, ignore_errors=True)
    chap_dir = hugo_root / "chapters"
    chap_dir.mkdir(parents=True, exist_ok=True)

    book_id = str(ast_doc["book_id"])
    col = str(ast_doc.get("collection") or "indian-economic-history")
    tier = str(ast_doc.get("edition_tier") or "community")
    meta = dict(ast_doc.get("metadata") or {})
    qs = dict(ast_doc.get("quality_summary") or {})
    readiness = dict(qs.get("readiness") or {})
    tax = dict(meta.get("taxonomy") or qs.get("taxonomy") or {})
    edition_root_cand = hugo_root.parent.parent

    if tables_manifest is None and (edition_root_cand / "datasets" / "tables_manifest.json").is_file():
        tables_manifest = json.loads(
            (edition_root_cand / "datasets" / "tables_manifest.json").read_text(encoding="utf-8")
        )
    if rubric_report is None and (edition_root_cand / "rubric_score.json").is_file():
        rubric_report = json.loads((edition_root_cand / "rubric_score.json").read_text(encoding="utf-8"))
    if not editorial_note_md and (edition_root_cand / "EDITORIAL_NOTE.md").is_file():
        editorial_note_md = (edition_root_cand / "EDITORIAL_NOTE.md").read_text(encoding="utf-8", errors="replace")

    table_csv_map: dict[str, tuple[str, str]] = {}
    for te in (tables_manifest or {}).get("tables") or []:
        tid = str(te.get("table_id") or "")
        dip_rel = str(te.get("csv_file") or te.get("csv_path") or "")
        tidy_rel = str(te.get("tidy_csv_file") or te.get("tidy_csv_path") or "")
        if tid:
            table_csv_map[tid] = (
                f"/downloads/{book_id}/datasets/{dip_rel}" if dip_rel else "",
                f"/downloads/{book_id}/datasets/{tidy_rel}" if tidy_rel else "",
            )
    has_datasets = bool((tables_manifest or {}).get("tables"))

    sections = list(ast_doc.get("sections") or [])
    folio_targets = _collect_folio_targets(sections)
    file_slugs = [_section_file_slug(sec, idx) for idx, sec in enumerate(sections)]
    archive_id = str(meta.get("archive_id") or "")
    archive_url = f"https://archive.org/details/{archive_id}" if archive_id else ""
    proof_base = (proof_base_url or "").strip() or DEFAULT_PROOFING_APP_URL

    total_footnotes = 0
    total_words = 0
    for idx, sec in enumerate(sections):
        fslug = file_slugs[idx]
        body_html, fn_cnt, sec_tbl_cnt = _render_hugo_section_body_html(
            ast_doc,
            sec,
            cur_file_slug=fslug,
            folio_targets=folio_targets,
            table_csv_map=table_csv_map,
            proof_base_url=proof_base,
        )
        total_footnotes += fn_cnt
        plain_words = len(re.sub(r"<[^>]+>", " ", body_html).split())
        total_words += plain_words
        read_mins = max(1, round(plain_words / 220))
        start_p = int(sec.get("start_page") or 1)
        chap_fm: dict[str, Any] = {
            "title": str(sec.get("title") or f"Section {idx + 1}"),
            "chapter_number": _format_section_badge(sec, idx),
            "section_kind": str(sec.get("kind") or "chapter"),
            "weight": idx + 1,
            "start_page": start_p,
            "end_page": int(sec.get("end_page") or start_p),
            "printed_start_folio": str(sec.get("printed_start_folio") or start_p),
            "printed_end_folio": str(sec.get("printed_end_folio") or sec.get("end_page") or start_p),
            "reading_time": read_mins,
            "footnotes_count": fn_cnt,
            "tables_count": sec_tbl_cnt,
            "book_id": book_id,
            "archive_id": archive_id,
            "edition_tier": tier,
            "edition_generation": "v6",
            "proofing_base_url": proof_base,
            "proofing_url": format_proofing_href(proof_base, book_id=book_id, page_number=start_p),
        }
        if idx > 0:
            chap_fm["prev"] = f"/books/{book_id}/chapters/{file_slugs[idx - 1]}/"
        if idx + 1 < len(sections):
            chap_fm["next"] = f"/books/{book_id}/chapters/{file_slugs[idx + 1]}/"
        atomic_write_text(chap_dir / f"{fslug}.md", dump_hugo_frontmatter_md(chap_fm, scrub_local_paths(body_html)))

    expected_chap_files = {f"{fs}.md" for fs in file_slugs}
    for old_md in chap_dir.glob("*.md"):
        if old_md.name not in expected_chap_files:
            old_md.unlink()

    title = str(meta.get("title") or book_id)
    subtitle = str(meta.get("subtitle") or "")
    authors_list = list(meta.get("authors") or ["Public Domain"])
    primary_author = ", ".join(authors_list)
    author_slug = _slugify_author(authors_list[0])
    yr = meta.get("publication_year")
    ed_note_clean = scrub_local_paths(editorial_note_md) if editorial_note_md else ""
    rubric_score = round(float((rubric_report or {}).get("total_score") or 0.0), 1)

    pillars = [
        {
            "name": p_label,
            "score": float((((rubric_report or {}).get("pillars") or {}).get(p_key) or {}).get("score") or 0.0),
            "max": float((((rubric_report or {}).get("pillars") or {}).get(p_key) or {}).get("max") or 25.0),
            "notes": "; ".join((((rubric_report or {}).get("pillars") or {}).get(p_key) or {}).get("deductions") or [])
            or "Clean (0 deductions)",
        }
        for p_key, p_label in (
            ("structural_completeness", "Structural Completeness"),
            ("apparatus_fidelity", "Apparatus & Footnotes"),
            ("tabular_accuracy", "Tabular & Numeric Accuracy"),
            ("orthographic_fidelity", "Orthography & Diacritics"),
        )
    ]

    archetype = (cover_info or {}).get("archetype") or resolve_cover_archetype(book_id, meta)
    pal_list = COVER_ARCHETYPES[archetype]["palettes"]
    pal_seed = int(hashlib.sha256(book_id.encode("utf-8")).hexdigest()[:8], 16)
    palette = (cover_info or {}).get("palette") or str(pal_list[pal_seed % len(pal_list)]["name"])

    reader_tags = [
        t.get("label") for t in (tax.get("provenance_tags") or []) if str(t.get("id") or "").startswith("reader:")
    ]
    reader_label = str(reader_tags[0]).replace("Read: ", "") if reader_tags else "Gemini VLM"

    m_sha = re.search(r"\*\*Source SHA-256\*\*:\s*`([a-f0-9]+)`", ed_note_clean)
    source_sha = m_sha.group(1) if m_sha else ""
    figs_idx = list(ast_doc.get("figures_index") or [])
    fig_count = (
        sum(1 for p in Path(figures_dir).iterdir() if p.is_file())
        if figures_dir and Path(figures_dir).is_dir()
        else sum(1 for f in figs_idx if f.get("image_src"))
    )
    tables_idx = list(ast_doc.get("tables_index") or [])
    tables_list = []
    for t in tables_idx[:30]:
        tid, s_slug = str(t.get("table_id") or ""), str(t.get("section_slug") or "")
        matched_fs = next(
            (fs for fs in file_slugs if fs == s_slug or fs.endswith(s_slug)), file_slugs[0] if file_slugs else ""
        )
        dip_c, tidy_c = table_csv_map.get(tid, ("", ""))
        tables_list.append(
            {
                "table_id": tid,
                "caption": str(t.get("caption") or f"Table ({t.get('printed_folio', '')})"),
                "printed_folio": str(t.get("printed_folio") or t.get("start_page") or ""),
                "rows": int(t.get("row_count") or 0),
                "cols": int(t.get("column_count") or 0),
                "diplomatic_csv": dip_c,
                "tidy_csv": tidy_c,
                "section_url": f"/books/{book_id}/chapters/{matched_fs}/#{tid}" if matched_fs else f"/books/{book_id}/",
            }
        )

    hours = total_words / 13200.0
    reading_time_str = f"~{max(1, round(hours))} hrs" if hours >= 1.2 else f"~{max(10, round(total_words / 220))} min"
    arch_tags = tax.get("archival_tags") or {}
    desc_text = _build_book_description(ast_doc)
    quote_text = _extract_featured_quote(ast_doc)
    pages_total = int(meta.get("page_count") or readiness.get("extracted_page_count") or 0)
    pub_date = edition_date or datetime.now(timezone.utc).date().isoformat()

    book_fm: dict[str, Any] = {
        "title": title,
        "date": pub_date,
        "subtitle": subtitle,
        "author": primary_author,
        "author_slug": author_slug,
        "year": int(yr) if isinstance(yr, int) else (yr or ""),
        "imprint": str(meta.get("imprint") or ""),
        "language": "English",
        "pages": pages_total,
        "extracted_pages": int(readiness.get("extracted_page_count") or 0),
        "reread_pages": int(readiness.get("reread_page_count") or 0),
        "human_verified_pages": int(readiness.get("human_verified_page_count") or 0),
        "chapters": len(sections),
        "footnotes_count": total_footnotes,
        "tables_count": len(tables_idx),
        "figures_count": fig_count,
        "reading_time": reading_time_str,
        "type": "books",
        "layout": "book",
        "collection_slug": col,
        "collection_title": str(meta.get("collection_title") or col.replace("-", " ").title()),
        "edition_generation": "v6",
        "edition_tier": tier,
        "rubric_score": rubric_score,
        "rubric_pillars": pillars,
        "reader_model": reader_label,
        "provenance_statement": str(readiness.get("provenance_statement") or ""),
        "taxonomy_provenance": [t.get("label") for t in (tax.get("provenance_tags") or []) if t.get("label")],
        "taxonomy_diplomatic": [
            t.get("label") for t in (tax.get("diplomatic_and_script_tags") or []) if t.get("label")
        ],
        "period": str(arch_tags.get("period_covered") or meta.get("period_covered") or ""),
        "regions": list(arch_tags.get("regions") or meta.get("regions") or []),
        "subjects": list(arch_tags.get("subjects") or meta.get("subjects") or []),
        "archive_id": archive_id,
        "archive_url": archive_url,
        "source_sha256": source_sha,
        "cover": f"/covers/{book_id}.webp",
        "cover_svg": f"/covers/{book_id}.svg",
        "archetype": archetype,
        "palette": palette,
        "description": desc_text,
        "featured_quote": quote_text,
        "download_epub": f"/downloads/{book_id}/{book_id}.epub",
        "download_html": f"/downloads/{book_id}/{book_id}.html",
        "download_md": f"/downloads/{book_id}/{book_id}.md",
        "download_tei": f"/downloads/{book_id}/{book_id}.tei.xml",
        "download_pdf": f"https://github.com/{release_repo}/releases/download/edition-{book_id}/{book_id}.pdf",
        "download_source_pdf": f"https://github.com/{release_repo}/releases/download/edition-{book_id}/{book_id}.originals.pdf",
        "github_folder_url": f"https://github.com/{release_repo}/tree/main/collections/{col}/{book_id}",
        "proofing_base_url": proof_base,
        "proofing_url": format_proofing_href(proof_base, book_id=book_id),
        "has_datasets": has_datasets,
        "download_datasets": f"/downloads/{book_id}/datasets/datapackage.json" if has_datasets else "",
        "tables_list": tables_list,
        "cascade": {"type": "chapters"},
    }
    if ed_note_clean:
        book_fm["editorial_note_markdown"] = ed_note_clean

    source_desc = f"Internet Archive copy [`{archive_id}`]({archive_url})" if archive_id else "archival source scans"
    about_body = scrub_local_paths(
        f"{desc_text}\n\n"
        f"Digitized from {source_desc} using Akshara's v6 archival compiler "
        f"({reader_label}; Rubric score **{rubric_score:.1f}/100**, `{tier}`). "
        f"Historical orthography, nineteenth-century diacritics, footnotes ({total_footnotes}), "
        f"and statistical tables ({len(tables_idx)}) are preserved faithfully from the source camera scans."
    )
    index_path = atomic_write_text(hugo_root / "_index.md", dump_hugo_frontmatter_md(book_fm, about_body))

    shared_keys = (
        "collection_title edition_tier rubric_score pages extracted_pages reread_pages "
        "human_verified_pages chapters footnotes_count tables_count figures_count "
        "has_datasets archive_id archive_url archetype palette proofing_url"
    ).split()
    hugo_manifest = {
        "version": "hugo-manifest-v1",
        "book_id": book_id,
        "title": title,
        "subtitle": subtitle,
        "authors": authors_list,
        "primary_author": primary_author,
        "author_slug": author_slug,
        "publication_year": yr,
        "collection": col,
        **{k: book_fm[k] for k in shared_keys},
    }
    manifest_path = atomic_write_json(hugo_root / "hugo_manifest.json", hugo_manifest)
    return {
        "hugo_dir": str(hugo_root),
        "hugo_index": str(index_path),
        "hugo_manifest": str(manifest_path),
        "chapter_count": len(sections),
        "archetype": archetype,
        "palette": palette,
    }

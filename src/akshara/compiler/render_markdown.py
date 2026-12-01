"""Scholarly Markdown exporter (`BookAST -> GFM + Footnotes`).

Zone A leaf renderer (`AGENTS.md` §D3, `D86`): consumes master `BookAST` directly without
importing any sibling `render_*` module.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from akshara.compiler.ast_tables import resolve_composite_headers as _resolve_composite_headers
from akshara.compiler.index_tree import render_index_entry_markdown
from akshara.compiler.inline_markers import (
    ANY_FOLIO_PLACEHOLDER_RE as FOLIO_PLACEHOLDER_MD_RE,
)
from akshara.compiler.inline_markers import (
    BARE_ENDNOTE_PLACEHOLDER_RE as BARE_ENDNOTE_PLACEHOLDER_MD_RE,
)
from akshara.compiler.inline_markers import (
    BARE_NOTE_PLACEHOLDER_RE as BARE_NOTE_PLACEHOLDER_MD_RE,
)
from akshara.compiler.inline_markers import (
    ENDNOTE_PLACEHOLDER_SUP_RE as ENDNOTE_PLACEHOLDER_MD_RE,
)
from akshara.compiler.inline_markers import (
    NOTE_PLACEHOLDER_SUP_RE as NOTE_PLACEHOLDER_MD_RE,
)
from akshara.core.atomic import atomic_write_text
from akshara.core.tags import render_tagged_to_markdown, split_tagged_lines
from akshara.validation.tables import expand_table_grid_2d


_LEADING_OL_MARKER_RE = re.compile(r"^(\d+)\.(\s)")


def _format_md_epigraph_line(rendered_line: str) -> str:
    s = rendered_line.strip()
    if not s:
        return ""
    if s.startswith("*") and s.endswith("*") and not s.startswith("**") and "*" not in s[1:-1]:
        return s
    return f"_{s}_"


def render_scholarly_markdown(ast_doc: dict[str, Any], out_md_path: str | Path) -> Path:
    meta = ast_doc["metadata"]
    authors = ", ".join(meta.get("authors") or ["Public Domain"])
    lines: list[str] = [
        f"# {meta['title']}",
        f"*{authors}* ({meta.get('publication_year') or 'Public Domain'})",
        f"> Akshara {ast_doc['edition_tier'].replace('_', ' ').title()} Edition · Collection: `{ast_doc['collection']}`",
        "",
    ]

    for sec in ast_doc["sections"]:
        lines.append(f"\n## {sec['title']}\n")
        sec_body: list[str] = []
        for node in sec["nodes"]:
            k = node["kind"]
            if k == "page_anchor":
                sec_body.append(f"\n<!-- page: {node['page_number']} | folio: {node['printed_folio']} -->")
            elif k == "missing_page_banner":
                sec_body.append(f"\n> **{node['message']}**\n")
            elif k == "heading":
                hashes = "#" * min(6, int(node.get("level") or 2) + 2)
                en_a = f'<a id="{node["endnote_id"]}"></a>' if node.get("endnote_id") else ""
                sec_body.append(f"\n{hashes} {en_a}{_md_notes(node['tagged_text'])}\n")
            elif k in {"paragraph", "imprint"}:
                for m in node.get("margin_notes") or []:
                    lbl_m = "Locus" if m.get("role") == "locus" else "Margin"
                    sec_body.append(f"> _[{lbl_m}: {_md_notes(m['tagged_text'])}]_")
                if node.get("margin_notes"):
                    sec_body.append("")
                p_md = _md_notes(node["tagged_text"])
                if k == "paragraph":
                    p_md = _LEADING_OL_MARKER_RE.sub(r"\1\\.\2", p_md)
                en_a = f'<a id="{node["endnote_id"]}"></a>' if node.get("endnote_id") else ""
                sec_body.append(f"{en_a}{p_md}\n")
            elif k == "list_item":
                for m in node.get("margin_notes") or []:
                    lbl_m = "Locus" if m.get("role") == "locus" else "Margin"
                    sec_body.append(f"  > _[{lbl_m}: {_md_notes(m['tagged_text'])}]_")
                if node.get("margin_notes"):
                    sec_body.append("")
                sec_body.append(f"- {_md_notes(node['tagged_text'])}")
            elif k == "blockquote":
                for m in node.get("margin_notes") or []:
                    lbl_m = "Locus" if m.get("role") == "locus" else "Margin"
                    sec_body.append(f"> _[{lbl_m}: {_md_notes(m['tagged_text'])}]_")
                if node.get("margin_notes"):
                    sec_body.append("")
                sec_body.append(f"> {_md_notes(node['tagged_text'])}\n")
            elif k == "verse":
                for m in node.get("margin_notes") or []:
                    lbl_m = "Locus" if m.get("role") == "locus" else "Margin"
                    sec_body.append(f"> _[{lbl_m}: {_md_notes(m['tagged_text'])}]_")
                if node.get("margin_notes"):
                    sec_body.append("")
                v_lines = [vln for vln in split_tagged_lines(str(node["tagged_text"])) if vln.strip()]
                for v_i, vln in enumerate(v_lines):
                    suffix = "  " if v_i + 1 < len(v_lines) else ""
                    sec_body.append(f"> {_md_notes(vln)}{suffix}")
                sec_body.append("")
            elif k == "epigraph":
                e_lines = [eln for eln in split_tagged_lines(str(node["tagged_text"])) if eln.strip()]
                for e_i, eln in enumerate(e_lines):
                    suffix = "  " if e_i + 1 < len(e_lines) else ""
                    sec_body.append(f"> {_format_md_epigraph_line(_md_notes(eln))}{suffix}")
                sec_body.append("")
            elif k == "toc_entry":
                sec_body.append(f"- {_md_notes(node['tagged_text'])}")
            elif k == "index_entry":
                sec_body.extend(render_index_entry_markdown(node, md_fn=_md_notes))
            elif k == "figure":
                cap = node.get("caption_plain") or node["alt_text"]
                raw_fig_cap = str(node.get("caption_tagged") or "")
                fig_cap_md = (
                    re.sub(r"\s*\n+\s*", " ", _md_notes(raw_fig_cap)).strip() if "[[NOTE:" in raw_fig_cap else ""
                )
                placeholder_txt = (
                    node.get("placeholder_label") or f"[Illustration on p. {node['printed_folio']}: {cap}]"
                )
                if node.get("image_src"):
                    sec_body.append(f"\n![{cap}](../{node['image_src']})\n")
                    if fig_cap_md:
                        sec_body.append(f"*{fig_cap_md}*\n")
                else:
                    sec_body.append(f"\n*{fig_cap_md or placeholder_txt}*\n")
            elif k == "table":
                for m in node.get("margin_notes") or []:
                    lbl_m = "Locus" if m.get("role") == "locus" else "Margin"
                    sec_body.append(f"> _[{lbl_m}: {_md_notes(m['tagged_text'])}]_")
                if node.get("margin_notes"):
                    sec_body.append("")
                sec_body.append(_table_to_markdown(node))

        lines.extend(sec_body)
        if sec.get("footnotes"):
            rendered_notes: list[tuple[dict[str, Any], str, list[str]]] = []
            ref_corpus: list[str] = list(sec_body)
            for fn in sec["footnotes"]:
                body_md = _md_note_body(fn["tagged_text"]) if str(fn.get("tagged_text") or "").strip() else ""
                tail_lines: list[str] = []
                for fm in fn.get("margin_notes") or []:
                    lbl_m = "Locus" if fm.get("role") == "locus" else "Margin"
                    tail_lines.append(f"\n    > _[{lbl_m}: {_md_notes(str(fm.get('tagged_text') or ''))}]_")
                for cnode in fn.get("nodes") or []:
                    ck = cnode.get("kind")
                    if ck == "table":
                        tbl_md = _table_to_markdown(cnode).strip()
                        if tbl_md:
                            tail_lines.append("\n" + "\n".join(f"    {ln}" if ln else "" for ln in tbl_md.splitlines()))
                    elif ck == "figure":
                        cap = cnode.get("caption_plain") or cnode.get("alt_text") or ""
                        if cnode.get("image_src"):
                            tail_lines.append(f"\n    ![{cap}](../{cnode['image_src']})")
                        else:
                            ph = (
                                cnode.get("placeholder_label")
                                or f"[Illustration on p. {cnode.get('printed_folio', '')}: {cap}]"
                            )
                            tail_lines.append(f"\n    *{ph}*")
                    elif ck == "heading":
                        tail_lines.append(f"\n    **{_md_notes(str(cnode.get('tagged_text') or ''))}**")
                    elif ck == "verse":
                        vl = [v for v in split_tagged_lines(str(cnode.get("tagged_text") or "")) if v.strip()]
                        if vl:
                            tail_lines.append(
                                "\n"
                                + "\n".join(
                                    f"    > {_md_notes(v)}" + ("  " if i + 1 < len(vl) else "")
                                    for i, v in enumerate(vl)
                                )
                            )
                    elif ck == "blockquote":
                        tail_lines.append(f"\n    > {_md_notes(str(cnode.get('tagged_text') or ''))}")
                    elif ck == "list_item":
                        tail_lines.append(f"\n    - {_md_notes(str(cnode.get('tagged_text') or ''))}")
                    elif str(cnode.get("tagged_text") or "").strip():
                        p_md = _LEADING_OL_MARKER_RE.sub(r"\1\\.\2", _md_notes(str(cnode["tagged_text"])))
                        tail_lines.append(f"\n    {p_md}")
                if body_md:
                    ref_corpus.append(body_md)
                ref_corpus.extend(tail_lines)
                rendered_notes.append((fn, body_md, tail_lines))

            referenced_note_ids = set(re.findall(r"\[\^([^\]]+)\](?!:)", "\n".join(ref_corpus)))
            lines.append("\n### Notes\n")
            for fn, body_md, tail_lines in rendered_notes:
                fol = fn.get("printed_folio") or fn.get("page_number") or ""
                is_ref = fn["note_id"] in referenced_note_ids
                if is_ref:
                    if fn.get("is_unlinked"):
                        lbl_prefix = f"({fn['label']}) " if fn["label"] not in {"Unmarked", "Note"} else ""
                        lead_line = f"[^{fn['note_id']}]: {lbl_prefix}[Unlinked note, p. {fol}]" + (
                            f" {body_md}" if body_md else ""
                        )
                    else:
                        lbl_fmt = str(fn["label"]) if str(fn["label"]).startswith("[") else f"({fn['label']})"
                        lead_line = f"[^{fn['note_id']}]: {lbl_fmt}" + (f" {body_md}" if body_md else "")
                elif fn.get("is_unlinked"):
                    lbl_prefix = f"({fn['label']}) " if fn["label"] not in {"Unmarked", "Note"} else ""
                    lead_line = f"- {lbl_prefix}**[Unlinked note, p. {fol}]**" + (f" {body_md}" if body_md else "")
                else:
                    lbl_fmt = str(fn["label"]) if str(fn["label"]).startswith("[") else f"({fn['label']})"
                    lead_line = f"- **{lbl_fmt}**" + (f" {body_md}" if body_md else "")
                lines.append(lead_line)
                lines.extend(tail_lines)
            lines.append("")

    return atomic_write_text(out_md_path, "\n".join(lines).strip() + "\n")


_PURE_EMPH_FN_RE = re.compile(r"<(i|b)>(\[\^[^\]]+\])</\1>")


def _md_note_body(tagged: str) -> str:
    """A footnote definition's text: later paragraphs and lines of the note are indented so they stay inside
    the definition (D72); a line break is a hard break; a paragraph opening "6. " is not read as a list."""
    paras = [_LEADING_OL_MARKER_RE.sub(r"\1\\.\2", p) for p in _md_notes(tagged).split("\n\n")]
    return "\n\n    ".join(p.replace("\n", "\\\n    ") for p in paras)


def _md_notes(tagged: str) -> str:
    cleaned = NOTE_PLACEHOLDER_MD_RE.sub(r"[^\1]", tagged)
    cleaned = BARE_NOTE_PLACEHOLDER_MD_RE.sub(r"[^\1]", cleaned)
    cleaned = ENDNOTE_PLACEHOLDER_MD_RE.sub(r"<sup>[\4](#\2)</sup>", cleaned)
    cleaned = BARE_ENDNOTE_PLACEHOLDER_MD_RE.sub(r"[\4](#\2)", cleaned)
    cleaned = _PURE_EMPH_FN_RE.sub(r"\2", cleaned)
    cleaned = FOLIO_PLACEHOLDER_MD_RE.sub(r"[p. \2]", cleaned)
    return render_tagged_to_markdown(cleaned)


def _md_pipe_cell(value: str) -> str:
    cleaned = _md_notes(FOLIO_PLACEHOLDER_MD_RE.sub("", value))
    return re.sub(r"\s*\n+\s*", " ", cleaned).strip().replace("|", "\\|")


def _table_to_markdown(table_node: dict[str, Any]) -> str:
    width = max(1, int(table_node.get("column_count") or 1))
    headers = (
        _resolve_composite_headers(table_node["header_rows"], width, preserve_tagged=True)
        if table_node.get("header_rows")
        else [f"Col {i + 1}" for i in range(width)]
    )
    headers = (headers + [""] * width)[:width]
    sep = ["---"] * width
    raw_caption = str(table_node.get("caption_tagged") or table_node.get("caption") or "")
    caption_md = re.sub(r"\s*\n+\s*", " ", _md_notes(raw_caption)).strip() if raw_caption else ""
    cap_fmt = (
        caption_md
        if (caption_md.startswith("**") and caption_md.endswith("**") and caption_md.count("**") == 2)
        else (f"**{caption_md}**" if caption_md else "")
    )
    out = [
        "",
        *([cap_fmt] if cap_fmt else []),
        "| " + " | ".join(_md_pipe_cell(h) for h in headers) + " |",
        "| " + " | ".join(sep) + " |",
    ]
    body_rows = list(table_node.get("body_rows") or [])
    if body_rows:
        body_grid, _, _ = expand_table_grid_2d(body_rows, target_width=width, preserve_tagged=True)
        for vals in body_grid:
            padded = (vals + [""] * width)[:width]
            out.append("| " + " | ".join(_md_pipe_cell(v) for v in padded) + " |")
    out.append("")
    return "\n".join(out)

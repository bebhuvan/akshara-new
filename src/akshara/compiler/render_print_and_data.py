"""Scholarly Markdown, Archival Print HTML/PDF, and Dual-Layer Diplomatic + Tidy Economic Dataset Exporters."""

from __future__ import annotations

import csv
import html
import io
import re
import shutil
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json, atomic_write_text
from akshara.core.tags import render_tagged_to_html, render_tagged_to_markdown
from akshara.validation.tables import parse_colonial_number

NOTE_PLACEHOLDER_MD_RE = re.compile(r"<sup>\[\[NOTE:([^:\]]+):(?:(\d+):)?([^\]]+)\]\]</sup>")
FOLIO_PLACEHOLDER_MD_RE = re.compile(r"\[\[(?:FN)?FOLIO:(\d+):([^\]]+)\]\]")
_LEADER_ONLY_RE = re.compile(r"^[\s.–—\-…*†‡§‖¶]*$")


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
        for node in sec["nodes"]:
            k = node["kind"]
            if k == "page_anchor":
                lines.append(f"\n<!-- page: {node['page_number']} | folio: {node['printed_folio']} -->")
            elif k == "missing_page_banner":
                lines.append(f"\n> **{node['message']}**\n")
            elif k == "heading":
                hashes = "#" * min(6, int(node.get("level") or 2) + 2)
                lines.append(f"\n{hashes} {_md_notes(node['tagged_text'])}\n")
            elif k in {"paragraph", "imprint"}:
                for m in node.get("margin_notes") or []:
                    lines.append(f"> *[Margin: {_md_notes(m['tagged_text'])}]*")
                lines.append(f"{_md_notes(node['tagged_text'])}\n")
            elif k == "blockquote":
                lines.append(f"> {_md_notes(node['tagged_text'])}\n")
            elif k == "verse":
                for vln in str(node["tagged_text"]).splitlines():
                    lines.append(f"    {_md_notes(vln)}")
                lines.append("")
            elif k == "toc_entry":
                lines.append(f"- {_md_notes(node['tagged_text'])}")
            elif k == "figure":
                cap = node.get("caption_plain") or node["alt_text"]
                placeholder_txt = node.get("placeholder_label") or f"[Illustration on p. {node['printed_folio']}: {cap}]"
                if node.get("image_src"):
                    lines.append(f"\n![{cap}](../{node['image_src']})\n")
                else:
                    lines.append(f"\n*{placeholder_txt}*\n")
            elif k == "table":
                lines.append(_table_to_markdown(node))

        if sec.get("footnotes"):
            lines.append("\n### Notes\n")
            for fn in sec["footnotes"]:
                fol = fn.get("printed_folio") or fn.get("page_number") or ""
                if fn.get("is_unlinked"):
                    lbl_prefix = f"({fn['label']}) " if fn["label"] not in {"Unmarked", "Note"} else ""
                    lines.append(f"[^{fn['note_id']}]: {lbl_prefix}[Unlinked note, p. {fol}] {_md_notes(fn['tagged_text'])}")
                else:
                    lines.append(f"[^{fn['note_id']}]: ({fn['label']}) {_md_notes(fn['tagged_text'])}")
            lines.append("")

    return atomic_write_text(out_md_path, "\n".join(lines).strip() + "\n")


def export_table_datasets(ast_doc: dict[str, Any], out_datasets_dir: str | Path) -> dict[str, Any]:
    """Export every statistical table in `BookAST` into Dual-Layer Indian Economic History datasets:
    1. `tables/<tid>_pNNNN.csv` — Archival Diplomatic matrix (faithful printed layout)
    2. `tidy/<tid>_pNNNN.tidy.csv` & `.tidy.json` (plus optional `.parquet`) — Analysis-ready tidy observations
       with carried-forward `colspan` composite headers, normalized Indian lakh/crore floats, units, & verification flags
    3. `tables_manifest.json` & Frictionless Data Package v1 `datapackage.json`
    """
    out_dir = Path(out_datasets_dir)
    tables_dir = out_dir / "tables"
    tidy_dir = out_dir / "tidy"
    shutil.rmtree(tables_dir, ignore_errors=True)
    shutil.rmtree(tidy_dir, ignore_errors=True)
    tables_dir.mkdir(parents=True, exist_ok=True)
    tidy_dir.mkdir(parents=True, exist_ok=True)

    review_items = (ast_doc.get("quality_summary") or {}).get("review_items") or []
    flagged_table_pages = {
        int(it["page_number"])
        for it in review_items
        if it.get("category") in {"table_total_mismatch", "table_blind_total_disagreement", "table_suspect_ocr_digit"}
    }

    manifest_entries: list[dict[str, Any]] = []
    datapackage_resources: list[dict[str, Any]] = []

    tidy_fieldnames = [
        "book_id",
        "table_id",
        "caption",
        "page_number",
        "printed_folio",
        "row_index",
        "row_role",
        "row_group",
        "row_label",
        "column_index",
        "column_header",
        "raw_text",
        "value_numeric",
        "unit",
        "is_null_or_leader",
        "arithmetic_verified",
    ]

    for tbl in ast_doc.get("tables_index") or []:
        tid = tbl["table_id"]
        start_p = int(tbl["start_page"])
        end_p = int(tbl["end_page"])
        stem = f"{tid}_p{start_p:04d}"
        csv_name = f"{stem}.csv"
        csv_path = tables_dir / csv_name

        # 1. Diplomatic CSV
        buf = io.StringIO()
        writer = csv.writer(buf)
        for hrow in tbl.get("header_rows") or []:
            writer.writerow(_expand_plain_cells(hrow["cells"]))
        for brow in tbl.get("body_rows") or []:
            writer.writerow(_expand_plain_cells(brow["cells"]))
        atomic_write_text(csv_path, buf.getvalue())

        # 2. Tidy Long-Form Observations
        verified = not any(p in flagged_table_pages for p in range(start_p, end_p + 1))
        tidy_rows = _build_tidy_observations(ast_doc["book_id"], tbl, arithmetic_verified=verified)

        tidy_csv_rel = f"tidy/{stem}.tidy.csv"
        tidy_json_rel = f"tidy/{stem}.tidy.json"
        tidy_buf = io.StringIO()
        dict_writer = csv.DictWriter(tidy_buf, fieldnames=tidy_fieldnames)
        dict_writer.writeheader()
        for trow in tidy_rows:
            dict_writer.writerow(trow)
        atomic_write_text(out_dir / tidy_csv_rel, tidy_buf.getvalue())
        atomic_write_json(out_dir / tidy_json_rel, tidy_rows)

        parquet_rel: str | None = None
        if tidy_rows:
            try:
                import pyarrow as pa  # type: ignore[import-not-found]
                import pyarrow.parquet as pq  # type: ignore[import-not-found]

                pq_path = tidy_dir / f"{stem}.tidy.parquet"
                pq.write_table(pa.Table.from_pylist(tidy_rows), pq_path)
                parquet_rel = f"tidy/{pq_path.name}"
            except Exception:
                parquet_rel = None

        manifest_entries.append(
            {
                "table_id": tid,
                "csv_file": f"tables/{csv_name}",
                "tidy_csv_file": tidy_csv_rel,
                "tidy_json_file": tidy_json_rel,
                "parquet_file": parquet_rel,
                "caption": tbl["caption"],
                "section_id": tbl["section_id"],
                "start_page": start_p,
                "end_page": end_p,
                "printed_folio": tbl["printed_folio"],
                "column_count": tbl["column_count"],
                "row_count": tbl["row_count"],
                "tidy_observation_count": len(tidy_rows),
                "arithmetic_verified": verified,
            }
        )

        datapackage_resources.append(
            {
                "name": f"{tid}-diplomatic",
                "title": f"{tbl['caption']} (Diplomatic Matrix)",
                "path": f"tables/{csv_name}",
                "profile": "tabular-data-resource",
                "layer": "diplomatic",
            }
        )
        datapackage_resources.append(
            {
                "name": f"{tid}-tidy",
                "title": f"{tbl['caption']} (Tidy Observations)",
                "path": tidy_csv_rel,
                "profile": "tabular-data-resource",
                "layer": "tidy",
                "schema": {
                    "fields": [
                        {"name": "book_id", "type": "string"},
                        {"name": "table_id", "type": "string"},
                        {"name": "caption", "type": "string"},
                        {"name": "page_number", "type": "integer"},
                        {"name": "printed_folio", "type": "string"},
                        {"name": "row_index", "type": "integer"},
                        {"name": "row_role", "type": "string"},
                        {"name": "row_group", "type": "string"},
                        {"name": "row_label", "type": "string"},
                        {"name": "column_index", "type": "integer"},
                        {"name": "column_header", "type": "string"},
                        {"name": "raw_text", "type": "string"},
                        {"name": "value_numeric", "type": "number"},
                        {"name": "unit", "type": "string"},
                        {"name": "is_null_or_leader", "type": "boolean"},
                        {"name": "arithmetic_verified", "type": "boolean"},
                    ]
                },
            }
        )

    manifest = {
        "version": "tables-dataset-v2",
        "book_id": ast_doc["book_id"],
        "collection": ast_doc["collection"],
        "title": ast_doc["metadata"].get("title"),
        "publication_year": ast_doc["metadata"].get("publication_year"),
        "table_count": len(manifest_entries),
        "tables": manifest_entries,
    }
    atomic_write_json(out_dir / "tables_manifest.json", manifest)

    datapackage = {
        "profile": "tabular-data-package",
        "name": f"akshara-{ast_doc['book_id']}",
        "title": f"{ast_doc['metadata'].get('title')} — Historical Statistical Tables",
        "licenses": [{"name": "CC0-1.0", "title": "Public Domain"}],
        "contributors": [{"title": a, "role": "author"} for a in (ast_doc["metadata"].get("authors") or [])],
        "temporal": ast_doc["metadata"].get("period_covered") or str(ast_doc["metadata"].get("publication_year") or ""),
        "spatial": ", ".join(ast_doc["metadata"].get("regions") or []),
        "resources": datapackage_resources,
    }
    atomic_write_json(out_dir / "datapackage.json", datapackage)
    return manifest


def _build_tidy_observations(
    book_id: str,
    tbl: dict[str, Any],
    *,
    arithmetic_verified: bool,
) -> list[dict[str, Any]]:
    width = max(1, int(tbl.get("column_count") or 1))
    composite_headers = _resolve_composite_headers(tbl.get("header_rows") or [], width)
    col_units = [_infer_column_unit(h, str(tbl.get("caption") or "")) for h in composite_headers]

    observations: list[dict[str, Any]] = []
    current_group = ""

    for r_idx, brow in enumerate(tbl.get("body_rows") or [], start=1):
        expanded = (_expand_plain_cells(brow.get("cells") or []) + [""] * width)[:width]
        row_lbl = re.sub(r"[\s.…]+$", "", expanded[0].replace("\n", " ")).strip()
        val_cells = expanded[1:]

        # Pure group-divider row (e.g. `MILITARY DEPARTMENT:` with all value columns blank)
        if row_lbl and all(not c.strip() for c in val_cells):
            current_group = row_lbl.rstrip(":")
            continue

        role = str(brow.get("role") or "data")
        if role == "data" and re.match(r"^\s*(?:grand\s+)?totals?\b", row_lbl, re.IGNORECASE):
            role = "subtotal" if re.search(r"\{\s*\w+|total\s+[a-z]", row_lbl, re.IGNORECASE) else "total"

        row_page = int(brow.get("page_number") or tbl["start_page"])
        folio = str(tbl.get("printed_folio") or row_page)

        for c_idx in range(1, width):
            raw_val = expanded[c_idx].strip()
            is_leader = bool(not raw_val or _LEADER_ONLY_RE.match(raw_val))
            unit = col_units[c_idx]
            currency_hint = "GBP" if unit == "GBP" else "Rs"
            parsed = None if is_leader else parse_colonial_number(raw_val, currency_hint=currency_hint)
            if "%" in raw_val and not unit:
                unit = "%"
            observations.append(
                {
                    "book_id": book_id,
                    "table_id": tbl["table_id"],
                    "caption": tbl["caption"],
                    "page_number": row_page,
                    "printed_folio": folio,
                    "row_index": r_idx,
                    "row_role": role,
                    "row_group": "" if role in {"total", "subtotal"} else current_group,
                    "row_label": row_lbl or f"Row {r_idx}",
                    "column_index": c_idx + 1,
                    "column_header": composite_headers[c_idx],
                    "raw_text": raw_val,
                    "value_numeric": round(parsed, 6) if parsed is not None else None,
                    "unit": unit,
                    "is_null_or_leader": is_leader,
                    "arithmetic_verified": arithmetic_verified,
                }
            )
    return observations


def _resolve_composite_headers(header_rows: list[dict[str, Any]], width: int) -> list[str]:
    """Carry forward `colspan` header labels across spanned subcolumns and join multi-row headers with ` :: `."""
    if not header_rows:
        return ["Item"] + [f"Column {i + 1}" for i in range(1, width)]

    grid: list[list[str]] = []
    for hrow in header_rows:
        row_labels: list[str] = []
        for c in hrow.get("cells") or []:
            txt = re.sub(r"\s+", " ", str(c.get("plain_text") or "")).strip()
            span = max(1, int(c.get("colspan") or 1))
            for _ in range(span):
                row_labels.append(txt)
        row_labels = (row_labels + [""] * width)[:width]
        grid.append(row_labels)

    out: list[str] = []
    for col in range(width):
        parts: list[str] = []
        for r in range(len(grid)):
            seg = grid[r][col]
            if seg and (not parts or parts[-1].lower() != seg.lower()):
                parts.append(seg)
        if not parts:
            out.append("Item" if col == 0 else f"Column {col + 1}")
        else:
            out.append(" :: ".join(parts))
    return out


def _infer_column_unit(col_header: str, caption: str) -> str:
    low = col_header.lower()
    cap_low = caption.lower()
    if re.search(r"\bno\.?\b|\bnumber\b", low) and "amount" not in low.split("::")[-1]:
        return "count"
    if "£" in col_header or re.search(r"\b(?:pounds?|shillings?|pence|sterling)\b", low):
        return "GBP"
    if re.search(r"(?:^|\W)(?:rs?\.?|rupees?|rx\.?)(?:\W|$)", low):
        return "Rs"
    if re.search(r"\bacres?\b", low) or "acres" in cap_low:
        return "acres"
    if "%" in col_header or "per cent" in low or "percent" in low:
        return "%"
    if re.search(r"\ba(?:s)?\.?\b", low.split("::")[-1]):
        return "annas"
    if re.search(r"\bp\.?\b", low.split("::")[-1]) and "rs" in low:
        return "pies"
    return ""


def _print_inline(tagged: str) -> str:
    rendered = render_tagged_to_html(tagged)
    rendered = NOTE_PLACEHOLDER_MD_RE.sub(
        lambda m: f"<sup>{html.escape(html.unescape(m.group(3)))}</sup>", rendered
    )
    rendered = FOLIO_PLACEHOLDER_MD_RE.sub(
        lambda m: f'<span class="folio-turn">[p. {html.escape(html.unescape(m.group(2)))}]</span>', rendered
    )
    return rendered


def _print_table_html(table_node: dict[str, Any]) -> str:
    cap = f"<caption>{html.escape(str(table_node['caption']))}</caption>" if table_node.get("caption") else ""
    thead = ""
    if table_node.get("header_rows"):
        hrows = []
        for r in table_node["header_rows"]:
            cells = []
            for c in r["cells"]:
                cs = f' colspan="{c["colspan"]}"' if int(c.get("colspan") or 1) > 1 else ""
                rs = f' rowspan="{c["rowspan"]}"' if int(c.get("rowspan") or 1) > 1 else ""
                cells.append(f"<th{cs}{rs}>{_print_inline(c['tagged_text'])}</th>")
            hrows.append(f"<tr>{''.join(cells)}</tr>")
        thead = f"<thead>{''.join(hrows)}</thead>"
    brows = []
    for r in table_node.get("body_rows") or []:
        cells = []
        for c in r["cells"]:
            cs = f' colspan="{c["colspan"]}"' if int(c.get("colspan") or 1) > 1 else ""
            rs = f' rowspan="{c["rowspan"]}"' if int(c.get("rowspan") or 1) > 1 else ""
            cls = ' class="num"' if c.get("align") == "right" else ""
            cells.append(f"<td{cls}{cs}{rs}>{_print_inline(c['tagged_text'])}</td>")
        brows.append(f'<tr class="row-{html.escape(str(r.get("role") or "data"))}">{"".join(cells)}</tr>')
    wide_cls = " class='wide-table-wrap'" if int(table_node.get("column_count") or 1) >= 7 else ""
    return f"<div{wide_cls}><table>{cap}{thead}<tbody>{''.join(brows)}</tbody></table></div>"


def render_print_html_and_optional_pdf(
    ast_doc: dict[str, Any],
    out_print_dir: str | Path,
) -> dict[str, Any]:
    """Emit paged-media archival HTML (`@page` rules + landscape wide tables) and render PDF if WeasyPrint is installed."""
    pdir = Path(out_print_dir)
    pdir.mkdir(parents=True, exist_ok=True)
    meta = ast_doc["metadata"]
    title_esc = html.escape(str(meta.get("title") or ""))
    lang_esc = html.escape(str(meta.get("language") or "en"))

    sec_chunks: list[str] = []
    for sec in ast_doc["sections"]:
        nodes_html: list[str] = [f"<h2>{html.escape(str(sec['title']))}</h2>"]
        for node in sec["nodes"]:
            k = node["kind"]
            if k in {"paragraph", "imprint"}:
                for m in node.get("margin_notes") or []:
                    nodes_html.append(f"<aside class='margin-note'>{_print_inline(m['tagged_text'])}</aside>")
                nodes_html.append(f"<p class='{k}'>{_print_inline(node['tagged_text'])}</p>")
            elif k == "blockquote":
                nodes_html.append(f"<blockquote><p>{_print_inline(node['tagged_text'])}</p></blockquote>")
            elif k == "verse":
                vlines = "<br>\n".join(_print_inline(ln) for ln in str(node["tagged_text"]).splitlines())
                nodes_html.append(f"<div class='verse'><p>{vlines}</p></div>")
            elif k == "toc_entry":
                nodes_html.append(f"<p class='toc-line'>{_print_inline(node['tagged_text'])}</p>")
            elif k == "heading":
                lvl = max(1, min(3, int(node.get("level") or 2)))
                tag = f"h{lvl + 1}"
                nodes_html.append(f"<{tag}>{_print_inline(node['tagged_text'])}</{tag}>")
            elif k == "figure":
                placeholder_txt = node.get("placeholder_label") or f"[Illustration on p. {node['printed_folio']}: {node['alt_text']}]"
                img_el = (
                    f"<img src='../{html.escape(str(node['image_src']))}' alt='{html.escape(str(node['alt_text']))}' style='max-width:100%;height:auto;'>"
                    if node.get("image_src")
                    else f"<p class='plate-placeholder'>{html.escape(str(placeholder_txt))}</p>"
                )
                cap_el = f"<figcaption>{_print_inline(node['caption_tagged'])}</figcaption>" if node.get("caption_tagged") else ""
                nodes_html.append(f"<figure>{img_el}{cap_el}</figure>")
            elif k == "table":
                nodes_html.append(_print_table_html(node))
            elif k == "missing_page_banner":
                nodes_html.append(f"<p class='gap'>{html.escape(str(node['message']))}</p>")

        if sec.get("footnotes"):
            fn_rows: list[str] = []
            for fn in sec["footnotes"]:
                fol_esc = html.escape(str(fn.get("printed_folio") or fn.get("page_number") or ""))
                lbl_esc = html.escape(str(fn["label"]))
                if fn.get("is_unlinked"):
                    lbl_prefix = f"{lbl_esc} · " if fn["label"] not in {"Unmarked", "Note"} else ""
                    lead_h = f"<strong>{lbl_prefix}[Unlinked note, p. {fol_esc}]</strong>"
                else:
                    lead_h = f"<strong>{lbl_esc}.</strong>"
                fn_rows.append(f"<p class='fn-item'>{lead_h} {_print_inline(fn['tagged_text'])}</p>")
            nodes_html.append(f"<footer class='print-footnotes'>{''.join(fn_rows)}</footer>")

        sec_chunks.append(f"<section class='print-chapter'>{''.join(nodes_html)}</section>")

    print_html = f"""<!DOCTYPE html>
<html lang="{lang_esc}">
<head>
  <meta charset="utf-8">
  <title>{title_esc} — Archival Print Edition</title>
  <style>
    @page {{ size: 6in 9in; margin: 0.85in 0.75in 0.9in 0.75in; }}
    @page wide-ledger {{ size: 9in 6in; margin: 0.6in 0.65in; }}
    body {{ font-family: "EB Garamond", Georgia, serif; font-size: 11pt; line-height: 1.5; color: #111; }}
    .print-chapter {{ break-before: page; }}
    .wide-table-wrap {{ page: wide-ledger; }}
    p {{ margin: 0 0 0.65em; text-align: justify; }}
    .sc {{ font-variant: small-caps; }}
    .folio-turn {{ font-size: 8.5pt; color: #666; }}
    .margin-note {{ font-size: 9.5pt; color: #444; border-left: 1.5pt solid #6E242B; padding-left: 6pt; margin: 0.4em 0; }}
    table {{ width: 100%; border-collapse: collapse; margin: 1.1em 0; font-size: 9.2pt; }}
    th {{ border-bottom: 1.2pt solid #111; padding: 3pt 4pt; text-align: left; }}
    td {{ border-bottom: 0.4pt solid #bbb; padding: 2.5pt 4pt; }}
    td.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
    tr.row-total td, tr.row-subtotal td {{ font-weight: bold; border-top: 0.8pt solid #111; }}
    .print-footnotes {{ margin-top: 1.6em; border-top: 0.6pt solid #aaa; padding-top: 0.6em; font-size: 9.2pt; }}
    .gap {{ border-left: 2pt solid #6E242B; padding-left: 8pt; font-style: italic; }}
  </style>
</head>
<body>
  <h1>{title_esc}</h1>
  {"".join(sec_chunks)}
</body>
</html>
"""
    html_path = atomic_write_text(pdir / f"{ast_doc['book_id']}.print.html", print_html)
    pdf_path: str | None = None
    try:
        import weasyprint  # type: ignore[import-untyped]

        target_pdf = pdir / f"{ast_doc['book_id']}.pdf"
        weasyprint.HTML(string=print_html).write_pdf(str(target_pdf))
        pdf_path = str(target_pdf)
    except Exception:
        pdf_path = None
    return {"print_html": str(html_path), "pdf_path": pdf_path}


def _md_notes(tagged: str) -> str:
    cleaned = NOTE_PLACEHOLDER_MD_RE.sub(r"[^\1]", tagged)
    cleaned = FOLIO_PLACEHOLDER_MD_RE.sub(r"[p. \2]", cleaned)
    return render_tagged_to_markdown(cleaned)


def _expand_plain_cells(cells: list[dict[str, Any]]) -> list[str]:
    row: list[str] = []
    for c in cells:
        row.append(str(c.get("plain_text") or "").strip())
        for _ in range(max(1, int(c.get("colspan") or 1)) - 1):
            row.append("")
    return row


def _table_to_markdown(table_node: dict[str, Any]) -> str:
    width = max(1, int(table_node.get("column_count") or 1))
    headers = (
        _resolve_composite_headers(table_node["header_rows"], width)
        if table_node.get("header_rows")
        else [f"Col {i + 1}" for i in range(width)]
    )
    headers = (headers + [""] * width)[:width]
    sep = ["---"] * width
    out = [
        "",
        *([f"**{table_node['caption']}**"] if table_node.get("caption") else []),
        "| " + " | ".join(h.replace("|", "\\|") for h in headers) + " |",
        "| " + " | ".join(sep) + " |",
    ]
    for brow in table_node.get("body_rows") or []:
        vals = (_expand_plain_cells(brow["cells"]) + [""] * width)[:width]
        out.append("| " + " | ".join(v.replace("|", "\\|") for v in vals) + " |")
    out.append("")
    return "\n".join(out)

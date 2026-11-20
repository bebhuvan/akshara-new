"""Scholarly Markdown, Archival Print HTML/PDF, and Dual-Layer Diplomatic + Tidy Economic Dataset Exporters."""

from __future__ import annotations

import csv
import html
import io
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json, atomic_write_text
from akshara.core.tags import render_tagged_to_html, render_tagged_to_markdown, split_tagged_lines
from akshara.validation.tables import expand_table_grid_2d, parse_colonial_number

NOTE_PLACEHOLDER_MD_RE = re.compile(r"<sup>\[\[NOTE:([^:\]]+):(?:(\d+):)?([^\]]+)\]\]</sup>")
FOLIO_PLACEHOLDER_MD_RE = re.compile(r"\[\[(?:FN)?FOLIO:(\d+):(.*?)\]\]")

_LEADER_ONLY_RE = re.compile(r"^[\s.–—\-…·*†‡§‖¶]*$")
_ZERO_WORD_RE = re.compile(r"^\s*(?:nil|none)\.?\s*$", re.IGNORECASE)
_STANDALONE_DITTO_RE = re.compile(r'^\s*(?:do\.?|[„"”\'\u201c\u201d\u201e]{1,2})\s*$', re.IGNORECASE)
_DITTO_SUFFIX_RE = re.compile(r"(?:\bdo\.?|[„”\"']{1,2})\s*$", re.IGNORECASE)

_INLINE_UNIT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\blbs?\.?\b", re.IGNORECASE), "lbs"),
    (re.compile(r"(?:\bper\s+cent\.?|\bpercent\b|%)", re.IGNORECASE), "%"),
    (re.compile(r"\bacres?\b", re.IGNORECASE), "acres"),
    (re.compile(r"\bbighas?\b", re.IGNORECASE), "bighas"),
    (re.compile(r"\btons?\b", re.IGNORECASE), "tons"),
    (re.compile(r"\bcwts?\.?\b", re.IGNORECASE), "cwt"),
    (re.compile(r"\b(?:maunds?|mds?\.?)\b", re.IGNORECASE), "maunds"),
    (re.compile(r"\bseers?\b", re.IGNORECASE), "seers"),
    (re.compile(r"\btolas?\b", re.IGNORECASE), "tolas"),
    (re.compile(r"\bchests?\b", re.IGNORECASE), "chests"),
    (re.compile(r"\b(?:gallons?|gals?\.?)\b", re.IGNORECASE), "gallons"),
    (re.compile(r"\boz\.?\b", re.IGNORECASE), "oz"),
)
_STRIP_TIDY_TAIL_RE = re.compile(
    r"(?:\s*(?:lbs?\.?|per\s+cent\.?|percent|%|acres?|bighas?|tons?|cwts?\.?|maunds?|mds?\.?|seers?|tolas?|chests?|gallons?|gals?\.?|oz\.?|do\.?|[„”\"']+))+\s*$",
    re.IGNORECASE,
)
_DATE_OR_LABEL_HDR_RE = re.compile(
    r"\b(?:years?|dates?|periods?|ages?|months?|seasons?|provinces?|districts?|presidencies|countries|ports?|items?|names?|ranks?|classes?)\b",
    re.IGNORECASE,
)
_CARRY_ROW_RE = re.compile(r"^\s*(?:carried\s+(?:over|forward)|brought\s+forward)\b", re.IGNORECASE)
_SUMMARY_ROW_RE = re.compile(r"^\s*(?:annual\s+)?(?:average|mean)\b", re.IGNORECASE)
_SUBTOTAL_ROW_RE = re.compile(r"^\s*sub-?totals?\b", re.IGNORECASE)
_GRAND_TOTAL_ROW_RE = re.compile(r"^\s*(?:grand\s+)?totals?\b", re.IGNORECASE)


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
                    lbl_m = "Locus" if m.get("role") == "locus" else "Margin"
                    lines.append(f"> *[{lbl_m}: {_md_notes(m['tagged_text'])}]*")
                lines.append(f"{_md_notes(node['tagged_text'])}\n")
            elif k == "list_item":
                for m in node.get("margin_notes") or []:
                    lbl_m = "Locus" if m.get("role") == "locus" else "Margin"
                    lines.append(f"  > *[{lbl_m}: {_md_notes(m['tagged_text'])}]*")
                lines.append(f"- {_md_notes(node['tagged_text'])}")
            elif k == "blockquote":
                for m in node.get("margin_notes") or []:
                    lbl_m = "Locus" if m.get("role") == "locus" else "Margin"
                    lines.append(f"> *[{lbl_m}: {_md_notes(m['tagged_text'])}]*")
                lines.append(f"> {_md_notes(node['tagged_text'])}\n")
            elif k == "verse":
                for m in node.get("margin_notes") or []:
                    lbl_m = "Locus" if m.get("role") == "locus" else "Margin"
                    lines.append(f"> *[{lbl_m}: {_md_notes(m['tagged_text'])}]*")
                v_lines = [vln for vln in split_tagged_lines(str(node["tagged_text"])) if vln.strip()]
                for v_i, vln in enumerate(v_lines):
                    suffix = "  " if v_i + 1 < len(v_lines) else ""
                    lines.append(f"> {_md_notes(vln)}{suffix}")
                lines.append("")
            elif k == "epigraph":
                e_lines = [eln for eln in split_tagged_lines(str(node["tagged_text"])) if eln.strip()]
                for e_i, eln in enumerate(e_lines):
                    suffix = "  " if e_i + 1 < len(e_lines) else ""
                    lines.append(f"> *{_md_notes(eln)}*{suffix}")
                lines.append("")
            elif k == "toc_entry":
                lines.append(f"- {_md_notes(node['tagged_text'])}")
            elif k == "index_entry":
                for iln in split_tagged_lines(str(node["tagged_text"])):
                    if iln.strip():
                        lines.append(f"- {_md_notes(iln)}")
            elif k == "figure":
                cap = node.get("caption_plain") or node["alt_text"]
                placeholder_txt = (
                    node.get("placeholder_label") or f"[Illustration on p. {node['printed_folio']}: {cap}]"
                )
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
                    lines.append(
                        f"[^{fn['note_id']}]: {lbl_prefix}[Unlinked note, p. {fol}] {_md_notes(fn['tagged_text'])}"
                    )
                else:
                    lbl_fmt = str(fn["label"]) if str(fn["label"]).startswith("[") else f"({fn['label']})"
                    lines.append(f"[^{fn['note_id']}]: {lbl_fmt} {_md_notes(fn['tagged_text'])}")
            lines.append("")

    return atomic_write_text(out_md_path, "\n".join(lines).strip() + "\n")


def export_table_datasets(ast_doc: dict[str, Any], out_datasets_dir: str | Path) -> dict[str, Any]:
    """Export every statistical table in `BookAST` into Dual-Layer Indian Economic History datasets:
    1. `tables/<tid>_pNNNN.csv` — Strictly rectangular Archival Diplomatic matrix (honoring `colspan` + `rowspan`)
    2. `tidy/<tid>_pNNNN.tidy.csv` & `.tidy.json` (plus optional `.parquet`) — Analysis-ready tidy observations
       with two-up side-by-side table splitting, composite headers, Indian lakh/crore & Rs/GBP math, & honest audit flags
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
        if it.get("category")
        in {
            "table_total_mismatch",
            "table_blind_total_disagreement",
            "table_suspect_ocr_digit",
            "table_ragged_columns",
        }
    }
    compositor_variant_pages = {
        int(it["page_number"])
        for it in review_items
        if it.get("category") == "table_compositor_arithmetic_variant" and it.get("page_number") is not None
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

        hrows = list(tbl.get("header_rows") or [])
        brows = list(tbl.get("body_rows") or [])
        target_w = max(2, int(tbl.get("column_count") or 1))
        hdr_grid, _, hdr_w = expand_table_grid_2d(hrows, target_width=target_w) if hrows else ([], [], target_w)
        body_grid, _, body_w = (
            expand_table_grid_2d(brows, target_width=max(target_w, hdr_w)) if brows else ([], [], target_w)
        )
        final_w = max(target_w, hdr_w, body_w)
        hdr_grid = [(r + [""] * (final_w - len(r)))[:final_w] for r in hdr_grid]
        body_grid = [(r + [""] * (final_w - len(r)))[:final_w] for r in body_grid]

        # 1. Strictly rectangular Diplomatic CSV
        buf = io.StringIO()
        writer = csv.writer(buf)
        if hdr_grid:
            for r in hdr_grid:
                writer.writerow([re.sub(r"\s*\n+\s*", " ", c).strip() for c in r])
        else:
            writer.writerow(["Item"] + [f"Column {i + 1}" for i in range(1, final_w)])
        for r in body_grid:
            writer.writerow([re.sub(r"\s*\n+\s*", " ", c).strip() for c in r])
        atomic_write_text(csv_path, buf.getvalue())

        # Determine honest arithmetic verification status (True ONLY when an actual Total row was checked with 0 flags!)
        page_flagged = any(p in flagged_table_pages for p in range(start_p, end_p + 1))
        has_total_row = any(
            str(br.get("role") or "") == "total"
            and any(
                any(ch.isdigit() for ch in str(c.get("plain_text") or c.get("text") or ""))
                for c in (br.get("cells") or [])
            )
            for br in brows
        )
        has_comp_variant = any(p in compositor_variant_pages for p in range(start_p, end_p + 1))
        verified = bool(has_total_row and not page_flagged and not has_comp_variant and len(brows) >= 2)
        arith_status = (
            "flagged_for_review"
            if page_flagged
            else (
                "compositor_variant"
                if (has_total_row and has_comp_variant)
                else ("verified_total" if verified else "no_total_row")
            )
        )

        # 2. Tidy Long-Form Observations
        tidy_rows = _build_tidy_observations(
            ast_doc["book_id"],
            tbl,
            width=final_w,
            body_grid=body_grid,
            arithmetic_verified=verified,
        )

        tidy_csv_rel: str | None = None
        tidy_json_rel: str | None = None
        parquet_rel: str | None = None
        if tidy_rows:
            tidy_csv_rel = f"tidy/{stem}.tidy.csv"
            tidy_json_rel = f"tidy/{stem}.tidy.json"
            tidy_buf = io.StringIO()
            dict_writer = csv.DictWriter(tidy_buf, fieldnames=tidy_fieldnames)
            dict_writer.writeheader()
            for trow in tidy_rows:
                dict_writer.writerow(trow)
            atomic_write_text(out_dir / tidy_csv_rel, tidy_buf.getvalue())
            atomic_write_json(out_dir / tidy_json_rel, tidy_rows)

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
                "csv_path": f"tables/{csv_name}",
                "tidy_csv_file": tidy_csv_rel,
                "tidy_csv_path": tidy_csv_rel,
                "tidy_json_file": tidy_json_rel,
                "parquet_file": parquet_rel,
                "caption": tbl["caption"],
                "section_id": tbl["section_id"],
                "start_page": start_p,
                "end_page": end_p,
                "printed_folio": tbl["printed_folio"],
                "column_count": final_w,
                "row_count": len(body_grid),
                "tidy_observation_count": len(tidy_rows),
                "arithmetic_verified": verified,
                "arithmetic_status": arith_status,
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
        if tidy_csv_rel:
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


def _is_two_up_repeated_headers(composite_headers: list[str]) -> bool:
    """Detect side-by-side two-up tables (`Year. | Chests | Year. | Chests`) where left & right halves repeat headers."""
    width = len(composite_headers)
    if width < 4 or width % 2 != 0:
        return False
    half = width // 2
    norm = [re.sub(r"[^a-z0-9£%]+", "", h.split("::")[-1].lower()) for h in composite_headers]
    return bool(norm[0] and norm[:half] == norm[half:] and len(set(norm[:half])) >= 2)


def _classify_row_role(raw_role: str, row_lbl: str) -> str:
    role = raw_role or "data"
    if _CARRY_ROW_RE.match(row_lbl):
        return "carry_forward"
    if _SUMMARY_ROW_RE.match(row_lbl):
        return "summary"
    if _SUBTOTAL_ROW_RE.match(row_lbl):
        return "subtotal"
    if role == "data" and _GRAND_TOTAL_ROW_RE.match(row_lbl):
        return "subtotal" if re.search(r"\{\s*\w+|total\s+(?:of\s+)?[a-z]", row_lbl, re.IGNORECASE) else "total"
    return role


def _build_tidy_observations(
    book_id: str,
    tbl: dict[str, Any],
    *,
    width: int,
    body_grid: list[list[str]],
    arithmetic_verified: bool,
) -> list[dict[str, Any]]:
    composite_headers = _resolve_composite_headers(tbl.get("header_rows") or [], width)
    col_units = [_infer_column_unit(h, str(tbl.get("caption") or "")) for h in composite_headers]

    brows = list(tbl.get("body_rows") or [])
    if _is_two_up_repeated_headers(composite_headers):
        half = width // 2
        left_obs = _unpivot_panel(
            book_id=book_id,
            tbl=tbl,
            brows=brows,
            panel_rows=[r[:half] for r in body_grid],
            panel_headers=composite_headers[:half],
            panel_units=col_units[:half],
            col_offset=0,
            row_idx_offset=0,
            arithmetic_verified=arithmetic_verified,
        )
        right_obs = _unpivot_panel(
            book_id=book_id,
            tbl=tbl,
            brows=brows,
            panel_rows=[r[half:] for r in body_grid],
            panel_headers=composite_headers[half:],
            panel_units=col_units[half:],
            col_offset=0,
            row_idx_offset=len(brows),
            arithmetic_verified=arithmetic_verified,
        )
        return left_obs + right_obs

    return _unpivot_panel(
        book_id=book_id,
        tbl=tbl,
        brows=brows,
        panel_rows=body_grid,
        panel_headers=composite_headers,
        panel_units=col_units,
        col_offset=0,
        row_idx_offset=0,
        arithmetic_verified=arithmetic_verified,
    )


def _unpivot_panel(
    *,
    book_id: str,
    tbl: dict[str, Any],
    brows: list[dict[str, Any]],
    panel_rows: list[list[str]],
    panel_headers: list[str],
    panel_units: list[str],
    col_offset: int,
    row_idx_offset: int,
    arithmetic_verified: bool,
) -> list[dict[str, Any]]:
    p_width = len(panel_headers)
    if p_width < 2:
        return []

    observations: list[dict[str, Any]] = []
    current_group = ""
    last_row_label = ""
    last_unit_by_col: dict[int, str] = {}
    last_numeric_by_col: dict[int, float | None] = {}

    for local_r_idx, (brow, expanded) in enumerate(zip(brows, panel_rows), start=1):
        if all(not c.strip() for c in expanded):
            continue
        raw_lbl = re.sub(r"(?:\s+[-–—.…·]+)+$|[\s.…]+$", "", expanded[0].replace("\n", " ")).strip()
        if _STANDALONE_DITTO_RE.match(raw_lbl) and last_row_label:
            row_lbl = last_row_label
        else:
            row_lbl = raw_lbl
            if row_lbl:
                last_row_label = row_lbl

        val_cells = expanded[1:]
        # Pure group-divider row (e.g. `MILITARY DEPARTMENT:` with all value columns blank)
        if row_lbl and all(not c.strip() for c in val_cells):
            current_group = row_lbl.rstrip(":")
            continue

        role = _classify_row_role(str(brow.get("role") or "data"), row_lbl)
        row_page = int(brow.get("page_number") or tbl["start_page"])
        folio = str(tbl.get("printed_folio") or row_page)
        eff_r_idx = row_idx_offset + local_r_idx

        for c_idx in range(1, p_width):
            raw_val = expanded[c_idx].strip()
            is_zero_word = bool(_ZERO_WORD_RE.match(raw_val))
            is_standalone_ditto = bool(_STANDALONE_DITTO_RE.match(raw_val))
            is_leader = bool(
                not raw_val or (_LEADER_ONLY_RE.match(raw_val) and not is_zero_word and not is_standalone_ditto)
            )

            unit = panel_units[c_idx]
            if not is_leader:
                if "£" in raw_val and not unit:
                    unit = "GBP"
                elif re.search(r"(?:^|\W)(?:rs?\.?|rupees?|rx\.?)(?:\W|$)", raw_val, re.IGNORECASE) and not unit:
                    unit = "Rs"
                else:
                    for pat, u_lbl in _INLINE_UNIT_PATTERNS:
                        if pat.search(raw_val):
                            if not unit:
                                unit = u_lbl
                            break
                    if (
                        not unit
                        and (_DITTO_SUFFIX_RE.search(raw_val) or is_standalone_ditto)
                        and c_idx in last_unit_by_col
                    ):
                        unit = last_unit_by_col[c_idx]
                if unit:
                    last_unit_by_col[c_idx] = unit

            currency_hint = (
                "GBP"
                if unit == "GBP"
                else ("Rs" if unit in {"Rs", "annas", "pies"} else ("annas_pies" if unit == "annas_pies" else "none"))
            )

            parsed: float | None = None
            if is_zero_word:
                parsed = 0.0
            elif is_standalone_ditto and c_idx in last_numeric_by_col:
                parsed = last_numeric_by_col[c_idx]
            elif not is_leader:
                parsed = parse_colonial_number(raw_val, currency_hint=currency_hint)
                if parsed is None and any(ch.isdigit() for ch in raw_val):
                    cleaned_num = _STRIP_TIDY_TAIL_RE.sub("", raw_val).strip()
                    if cleaned_num and cleaned_num != raw_val:
                        parsed = parse_colonial_number(cleaned_num, currency_hint=currency_hint)

            if not is_leader and not is_standalone_ditto:
                last_numeric_by_col[c_idx] = parsed

            observations.append(
                {
                    "book_id": book_id,
                    "table_id": tbl["table_id"],
                    "caption": tbl["caption"],
                    "page_number": row_page,
                    "printed_folio": folio,
                    "row_index": eff_r_idx,
                    "row_role": role,
                    "row_group": "" if role in {"total", "subtotal", "summary", "carry_forward"} else current_group,
                    "row_label": row_lbl or f"Row {eff_r_idx}",
                    "column_index": col_offset + c_idx + 1,
                    "column_header": panel_headers[c_idx],
                    "raw_text": raw_val,
                    "value_numeric": round(parsed, 6) if parsed is not None else None,
                    "unit": "annas_pies" if unit == "annas_pies" else unit,
                    "is_null_or_leader": is_leader,
                    "arithmetic_verified": arithmetic_verified,
                }
            )
    return observations


def _resolve_composite_headers(header_rows: list[dict[str, Any]], width: int) -> list[str]:
    """Expand multi-row headers in 2D (`colspan` + `rowspan`) and join distinct hierarchy levels with ` :: `."""
    if not header_rows:
        return ["Item"] + [f"Column {i + 1}" for i in range(1, width)]

    grid, _, _ = expand_table_grid_2d(
        header_rows,
        target_width=width,
        repeat_colspan_text=True,
        repeat_rowspan_text=False,
    )

    out: list[str] = []
    for col in range(width):
        parts: list[str] = []
        for r in range(len(grid)):
            seg = re.sub(r"\s+", " ", grid[r][col]).strip()
            if seg and (not parts or parts[-1].lower() != seg.lower()):
                parts.append(seg)
        if not parts:
            out.append("Item" if col == 0 else f"Column {col + 1}")
        else:
            out.append(" :: ".join(parts))
    return out


def _infer_column_unit(col_header: str, caption: str) -> str:
    low = col_header.lower()
    leaf_low = low.split("::")[-1].strip()
    cap_low = caption.lower()

    # Never assign commodity/currency units to pure date/year/district/category columns!
    if _DATE_OR_LABEL_HDR_RE.search(leaf_low) and not re.search(
        r"\b(?:rs\.?|rupees?|£|pounds?|chests?|acres?|lbs?\.?|tons?|per\s+cent|%)\b", leaf_low
    ):
        return ""

    if re.search(r"\bno\.?\b|\bnumber\b", leaf_low) and "amount" not in leaf_low:
        return "count"
    if (
        "£" in col_header
        or re.search(r"\b(?:pounds?|shillings?|pence|sterling)\b", low)
        or re.fullmatch(r"l\.?\s*s\.?\s*d\.?", leaf_low)
    ):
        return "GBP"
    if re.search(r"(?:^|\W)(?:a\.?\s*p\.?|as\.?\s*p\.?)(?:\W|$)", leaf_low) and not re.search(r"\brs?\.?\b", leaf_low):
        return "annas_pies"
    if re.search(r"(?:^|\W)(?:rs?\.?|rupees?|rx\.?)(?:\W|$)", low) and not re.fullmatch(r"a(?:s)?\.?|p\.?", leaf_low):
        return "Rs"
    if re.search(r"\bacres?\b", low) or ("acres" in cap_low and not re.search(r"\brs\.?\b|£|%", leaf_low)):
        return "acres"
    if re.search(r"\bbighas?\b", low):
        return "bighas"
    if re.search(r"\bchests?\b", low) or ("chests" in cap_low and not re.search(r"\brs\.?\b|£|%", leaf_low)):
        return "chests"
    if re.search(r"\btolas?\b", low):
        return "tolas"
    if re.search(r"\blbs?\.?\b", low):
        return "lbs"
    if re.search(r"\btons?\b", low):
        return "tons"
    if re.search(r"\bcwts?\.?\b", low):
        return "cwt"
    if re.search(r"\b(?:maunds?|mds?\.?)\b", low):
        return "maunds"
    if re.search(r"\bseers?\b", low):
        return "seers"
    if re.search(r"\b(?:gallons?|gals?\.?)\b", low):
        return "gallons"
    if re.search(r"\boz\.?\b", low):
        return "oz"
    if "%" in col_header or "per cent" in low or "percent" in low:
        return "%"
    # Strict pre-decimal Indian currency subcolumn guard (NEVER confuse 'A. D.' or 'B. C.' with annas!)
    if not re.search(r"\b(?:a\.\s*d\.|b\.\s*c\.|a\.\s*m\.|p\.\s*m\.)", low):
        if re.search(r"\bannas?\b", leaf_low) or (
            re.fullmatch(r"a(?:s)?\.?", leaf_low) and re.search(r"\brs\.?\b|\brupees?\b", low)
        ):
            return "annas"
        if re.search(r"\bpies?\b", leaf_low) or (
            re.fullmatch(r"p\.?", leaf_low) and re.search(r"\brs\.?\b|\brupees?\b|\bannas?\b", low)
        ):
            return "pies"
    return ""


def _print_inline(tagged: str) -> str:
    rendered = render_tagged_to_html(tagged)
    rendered = NOTE_PLACEHOLDER_MD_RE.sub(lambda m: f"<sup>{html.escape(html.unescape(m.group(3)))}</sup>", rendered)
    rendered = FOLIO_PLACEHOLDER_MD_RE.sub(
        lambda m: f'<span class="folio-turn">[p. {html.escape(html.unescape(m.group(2)))}]</span>', rendered
    )
    return rendered


def _print_table_html(table_node: dict[str, Any]) -> str:
    if table_node.get("caption_tagged"):
        cap = f"<caption>{_print_inline(str(table_node['caption_tagged']))}</caption>"
    elif table_node.get("caption"):
        cap = f"<caption>{html.escape(str(table_node['caption']))}</caption>"
    else:
        cap = ""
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

    col_cnt = int(table_node.get("column_count") or 1)
    if col_cnt >= 13:
        tbl_cls = " class='ultra-wide-table'"
        wrap_cls = " class='wide-table-wrap'"
    elif col_cnt >= 7:
        tbl_cls = " class='dense-wide-table'"
        wrap_cls = " class='wide-table-wrap'"
    elif col_cnt >= 5:
        tbl_cls = " class='compact-table'"
        wrap_cls = ""
    else:
        tbl_cls = ""
        wrap_cls = ""
    return f"<div{wrap_cls}><table{tbl_cls}>{cap}{thead}<tbody>{''.join(brows)}</tbody></table></div>"


def render_print_html_and_optional_pdf(
    ast_doc: dict[str, Any],
    out_print_dir: str | Path,
) -> dict[str, Any]:
    """Emit paged-media archival HTML (`@page` rules + multi-script fonts + landscape wide tables/maps) and PDF."""
    pdir = Path(out_print_dir)
    pdir.mkdir(parents=True, exist_ok=True)
    meta = ast_doc["metadata"]
    title_esc = html.escape(str(meta.get("title") or ""))
    subtitle_esc = html.escape(str(meta.get("subtitle") or ""))
    authors_esc = html.escape(", ".join(meta.get("authors") or ["Public Domain"]))
    year_esc = html.escape(str(meta.get("publication_year") or "Public Domain"))
    imprint_esc = html.escape(str(meta.get("imprint") or "Archival Facsimile Transcription"))
    coll_esc = html.escape(str(meta.get("collection_title") or ast_doc.get("collection") or "Akshara"))
    tier_esc = html.escape(str(ast_doc.get("edition_tier") or "community").replace("_", " ").title())
    lang_esc = html.escape(str(meta.get("language") or "en"))

    sec_chunks: list[str] = []
    for sec in ast_doc["sections"]:
        nodes_html: list[str] = [f"<h2>{html.escape(str(sec['title']))}</h2>"]
        sec_nodes = list(sec["nodes"])
        n_idx = 0
        while n_idx < len(sec_nodes):
            node = sec_nodes[n_idx]
            k = node["kind"]
            if k == "list_item":
                li_parts: list[str] = []
                while n_idx < len(sec_nodes) and sec_nodes[n_idx]["kind"] == "list_item":
                    lnode = sec_nodes[n_idx]
                    m_prefix = "".join(
                        f"<span class='margin-inline'>[{_print_inline(m['tagged_text'])}]</span> "
                        for m in (lnode.get("margin_notes") or [])
                    )
                    li_parts.append(f"<li>{m_prefix}{_print_inline(lnode['tagged_text'])}</li>")
                    n_idx += 1
                nodes_html.append(f"<ul class='editorial-list'>{''.join(li_parts)}</ul>")
                continue
            if k == "page_anchor":
                fol_esc = html.escape(str(node["printed_folio"]))
                nodes_html.append(f"<div class='page-turn-rail'><span class='folio-turn'>[p. {fol_esc}]</span></div>")
            elif k in {"paragraph", "imprint"}:
                for m in node.get("margin_notes") or []:
                    m_cls = "margin-note margin-locus" if m.get("role") == "locus" else "margin-note"
                    nodes_html.append(f"<aside class='{m_cls}'>{_print_inline(m['tagged_text'])}</aside>")
                nodes_html.append(f"<p class='{k}'>{_print_inline(node['tagged_text'])}</p>")
            elif k == "blockquote":
                for m in node.get("margin_notes") or []:
                    m_cls = "margin-note margin-locus" if m.get("role") == "locus" else "margin-note"
                    nodes_html.append(f"<aside class='{m_cls}'>{_print_inline(m['tagged_text'])}</aside>")
                nodes_html.append(f"<blockquote><p>{_print_inline(node['tagged_text'])}</p></blockquote>")
            elif k == "verse":
                for m in node.get("margin_notes") or []:
                    m_cls = "margin-note margin-locus" if m.get("role") == "locus" else "margin-note"
                    nodes_html.append(f"<aside class='{m_cls}'>{_print_inline(m['tagged_text'])}</aside>")
                vlines = "<br>\n".join(
                    _print_inline(ln) for ln in split_tagged_lines(str(node["tagged_text"])) if ln.strip()
                )
                nodes_html.append(f"<div class='verse'><p>{vlines}</p></div>")
            elif k == "epigraph":
                elines = "<br>\n".join(
                    _print_inline(ln) for ln in split_tagged_lines(str(node["tagged_text"])) if ln.strip()
                )
                nodes_html.append(f"<blockquote class='epigraph'><p>{elines}</p></blockquote>")
            elif k == "toc_entry":
                nodes_html.append(f"<p class='toc-line'>{_print_inline(node['tagged_text'])}</p>")
            elif k == "index_entry":
                ilines = "<br>\n".join(
                    _print_inline(ln) for ln in split_tagged_lines(str(node["tagged_text"])) if ln.strip()
                )
                nodes_html.append(f"<p class='index-entry'>{ilines}</p>")
            elif k == "heading":
                lvl = max(1, min(3, int(node.get("level") or 2)))
                tag = f"h{lvl + 1}"
                nodes_html.append(f"<{tag}>{_print_inline(node['tagged_text'])}</{tag}>")
            elif k == "figure":
                placeholder_txt = (
                    node.get("placeholder_label") or f"[Illustration on p. {node['printed_folio']}: {node['alt_text']}]"
                )
                bbox = node.get("bbox") or [0, 0, 1000, 1000]
                is_wide_fig = bool(
                    re.search(r"\bmap\b", str(node.get("caption_plain") or node.get("alt_text") or ""), re.I)
                    or (abs(int(bbox[2]) - int(bbox[0])) > abs(int(bbox[3]) - int(bbox[1])) * 1.28)
                )
                fig_cls = " class='wide-plate'" if is_wide_fig else " class='portrait-plate'"
                img_el = (
                    f"<img src='../{html.escape(str(node['image_src']))}' alt='{html.escape(str(node['alt_text']))}'>"
                    if node.get("image_src")
                    else f"<p class='plate-placeholder'>{html.escape(str(placeholder_txt))}</p>"
                )
                cap_el = (
                    f"<figcaption>{_print_inline(node['caption_tagged'])}</figcaption>"
                    if node.get("caption_tagged")
                    else ""
                )
                nodes_html.append(f"<figure{fig_cls}>{img_el}{cap_el}</figure>")
            elif k == "table":
                nodes_html.append(_print_table_html(node))
            elif k == "missing_page_banner":
                nodes_html.append(f"<p class='gap'>{html.escape(str(node['message']))}</p>")
            n_idx += 1

        if sec.get("footnotes"):
            fn_rows: list[str] = []
            for fn in sec["footnotes"]:
                fol_esc = html.escape(str(fn.get("printed_folio") or fn.get("page_number") or ""))
                lbl_esc = html.escape(str(fn["label"]))
                if fn.get("is_unlinked"):
                    lbl_prefix = f"{lbl_esc} · " if fn["label"] not in {"Unmarked", "Note"} else ""
                    lead_h = f"<strong>{lbl_prefix}[Unlinked note, p. {fol_esc}]</strong>"
                else:
                    lbl_disp = lbl_esc if str(fn["label"]).startswith("[") else f"{lbl_esc}."
                    lead_h = f"<strong>{lbl_disp}</strong>"
                fn_rows.append(f"<p class='fn-item'>{lead_h} {_print_inline(fn['tagged_text'])}</p>")
            nodes_html.append(f"<footer class='print-footnotes'>{''.join(fn_rows)}</footer>")

        sec_chunks.append(f"<section class='print-chapter'>{''.join(nodes_html)}</section>")

    subtitle_block = f"<p class='tp-subtitle'>{subtitle_esc}</p>" if subtitle_esc else ""
    print_html = f"""<!DOCTYPE html>
<html lang="{lang_esc}">
<head>
  <meta charset="utf-8">
  <title>{title_esc} — Archival Print Edition</title>
  <style>
    @page {{
      size: 6in 9in;
      margin: 0.8in 0.7in 0.85in 0.7in;
      @bottom-center {{ content: counter(page); font-size: 8.5pt; color: #555; }}
    }}
    @page :first {{
      @bottom-center {{ content: none; }}
    }}
    @page wide-ledger {{
      size: 9in 6in;
      margin: 0.5in 0.55in 0.6in 0.55in;
      @bottom-center {{ content: counter(page); font-size: 8pt; color: #555; }}
    }}
    body {{
      font-family: "EB Garamond", "Liberation Serif", "Noto Serif", "Noto Serif Devanagari", "Noto Serif Bengali", "Noto Naskh Arabic", "Noto Serif Hebrew", "Noto Serif CJK SC", "DejaVu Serif", Georgia, serif;
      font-size: 10.8pt;
      line-height: 1.48;
      color: #111;
    }}
    .archival-title-page {{
      min-height: 7.1in;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      text-align: center;
      padding: 0.8in 0.25in 0.3in;
      border: 0.6pt solid #444;
      box-sizing: border-box;
    }}
    .tp-kicker {{ font-size: 8.5pt; letter-spacing: 0.16em; text-transform: uppercase; color: #555; }}
    .tp-title {{ font-size: 20pt; font-weight: 500; line-height: 1.2; margin: 0.35in 0 0.15in; }}
    .tp-subtitle {{ font-size: 11.5pt; color: #333; margin: 0 0 0.2in; }}
    .tp-author {{ font-size: 12pt; font-style: italic; margin: 0.15in 0; }}
    .tp-colophon {{ font-size: 8.5pt; color: #444; border-top: 0.5pt solid #aaa; padding-top: 0.18in; line-height: 1.4; }}
    .print-chapter {{ break-before: page; }}
    .wide-table-wrap {{ page: wide-ledger; }}
    .wide-plate {{ page: wide-ledger; break-inside: avoid; text-align: center; margin: 0.2in 0; }}
    .wide-plate img {{ max-width: 100%; max-height: 4.35in; width: auto; height: auto; object-fit: contain; }}
    .portrait-plate {{ break-inside: avoid; text-align: center; margin: 0.9em 0; }}
    .portrait-plate img {{ max-width: 100%; max-height: 6.2in; width: auto; height: auto; object-fit: contain; }}
    figcaption {{ font-size: 8.8pt; color: #333; margin-top: 4pt; text-align: left; }}
    p {{ margin: 0 0 0.6em; text-align: justify; orphans: 2; widows: 2; }}
    h2, h3, h4 {{ break-after: avoid; }}
    .sc {{ font-variant: small-caps; }}
    .page-turn-rail {{ margin: 0.35em 0 0.15em; }}
    .folio-turn {{ font-size: 8.2pt; color: #666; white-space: nowrap; }}
    .margin-note {{ font-size: 9.2pt; color: #444; border-left: 1.5pt solid #6E242B; padding-left: 6pt; margin: 0.4em 0; }}
    .margin-locus {{ font-family: "IBM Plex Sans", sans-serif; font-size: 8pt; font-variant-numeric: tabular-nums; letter-spacing: 0.03em; }}
    .margin-inline {{ font-size: 8.2pt; color: #555; font-style: italic; }}
    .editorial-list {{ margin: 0.4em 0 0.75em 1.4em; padding: 0; }}
    .editorial-list li {{ margin-bottom: 0.3em; text-align: justify; }}
    .epigraph {{ margin: 0.8em 1.6em 1.1em; font-style: italic; color: #333; }}
    .index-entry {{ margin: 0 0 0.22em; padding-left: 1.4em; text-indent: -1.4em; text-align: left; font-size: 9.6pt; }}
    table {{ width: 100%; border-collapse: collapse; margin: 0.9em 0; font-size: 8.8pt; }}
    table.compact-table {{ font-size: 7.8pt; }}
    table.dense-wide-table {{ font-size: 7.2pt; }}
    table.ultra-wide-table {{ font-size: 6.0pt; }}
    th {{ border-bottom: 1.1pt solid #111; padding: 2.5pt 3pt; text-align: left; vertical-align: bottom; }}
    td {{ border-bottom: 0.4pt solid #bbb; padding: 2pt 3pt; vertical-align: top; }}
    table.ultra-wide-table th, table.ultra-wide-table td {{ padding: 1.5pt 2pt; }}
    td.num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
    tr.row-total td, tr.row-subtotal td {{ font-weight: bold; border-top: 0.8pt solid #111; }}
    .print-footnotes {{ margin-top: 1.4em; border-top: 0.6pt solid #aaa; padding-top: 0.55em; font-size: 8.9pt; }}
    .gap {{ border-left: 2pt solid #6E242B; padding-left: 8pt; font-style: italic; }}
  </style>
</head>
<body>
  <section class="archival-title-page">
    <div>
      <div class="tp-kicker">{coll_esc}</div>
      <h1 class="tp-title">{title_esc}</h1>
      {subtitle_block}
      <p class="tp-author">{authors_esc}</p>
    </div>
    <div class="tp-colophon">
      <div>Originally published: {year_esc} · {imprint_esc}</div>
      <div>Akshara Digital Library · {tier_esc} Edition · Public Domain (CC0 1.0)</div>
    </div>
  </section>
  {"".join(sec_chunks)}
</body>
</html>
"""
    print_html_file = pdir / f"{ast_doc['book_id']}.print.html"
    unchanged_html = print_html_file.is_file() and print_html_file.read_text(encoding="utf-8") == print_html
    html_path = atomic_write_text(print_html_file, print_html)
    target_pdf = pdir / f"{ast_doc['book_id']}.pdf"
    reused_pdf = bool(unchanged_html and target_pdf.is_file() and target_pdf.stat().st_size > 1000)
    pdf_path: str | None = str(target_pdf) if reused_pdf else None
    if pdf_path is None:
        try:
            import weasyprint  # type: ignore[import-untyped]

            weasyprint.HTML(string=print_html, base_url=str(pdir.resolve())).write_pdf(str(target_pdf))
            if target_pdf.is_file() and target_pdf.stat().st_size > 1000:
                pdf_path = str(target_pdf)
        except Exception:
            pdf_path = None

    if pdf_path is None:
        browser_bin = shutil.which("chromium") or shutil.which("google-chrome") or shutil.which("chromium-browser")
        if browser_bin:
            try:
                subprocess.run(
                    [
                        browser_bin,
                        "--headless",
                        "--no-sandbox",
                        "--disable-gpu",
                        "--disable-background-networking",
                        "--no-pdf-header-footer",
                        f"--print-to-pdf={target_pdf}",
                        html_path.resolve().as_uri(),
                    ],
                    timeout=90,
                    check=False,
                    capture_output=True,
                )
                if target_pdf.is_file() and target_pdf.stat().st_size > 1000:
                    pdf_path = str(target_pdf)
            except Exception:
                pdf_path = None

    if pdf_path is not None and not reused_pdf and target_pdf.is_file() and target_pdf.stat().st_size > 3 * 1024 * 1024:
        try:
            import pymupdf as fitz

            tmp_opt = pdir / f"{ast_doc['book_id']}.opt.pdf"
            with fitz.open(target_pdf) as pdoc:
                pdoc.rewrite_images(dpi_threshold=190, dpi_target=150, quality=80)
                pdoc.save(tmp_opt, garbage=4, deflate=True, deflate_images=True, deflate_fonts=True)
            if tmp_opt.is_file() and 1000 < tmp_opt.stat().st_size < target_pdf.stat().st_size:
                tmp_opt.replace(target_pdf)
            elif tmp_opt.is_file():
                tmp_opt.unlink(missing_ok=True)
        except Exception:
            pass

    return {"print_html": str(html_path), "pdf_path": pdf_path}


def _md_notes(tagged: str) -> str:
    cleaned = NOTE_PLACEHOLDER_MD_RE.sub(r"[^\1]", tagged)
    cleaned = FOLIO_PLACEHOLDER_MD_RE.sub(r"[p. \2]", cleaned)
    return render_tagged_to_markdown(cleaned)


def _md_pipe_cell(value: str) -> str:
    cleaned = FOLIO_PLACEHOLDER_MD_RE.sub("", value)
    cleaned = NOTE_PLACEHOLDER_MD_RE.sub(r"[^\1]", cleaned)
    return re.sub(r"\s*\n+\s*", " ", cleaned).strip().replace("|", "\\|")


def _table_to_markdown(table_node: dict[str, Any]) -> str:
    width = max(1, int(table_node.get("column_count") or 1))
    headers = (
        _resolve_composite_headers(table_node["header_rows"], width)
        if table_node.get("header_rows")
        else [f"Col {i + 1}" for i in range(width)]
    )
    headers = (headers + [""] * width)[:width]
    sep = ["---"] * width
    caption_line = re.sub(r"\s*\n+\s*", " ", str(table_node.get("caption") or "")).strip()
    out = [
        "",
        *([f"**{caption_line}**"] if caption_line else []),
        "| " + " | ".join(_md_pipe_cell(h) for h in headers) + " |",
        "| " + " | ".join(sep) + " |",
    ]
    body_rows = list(table_node.get("body_rows") or [])
    if body_rows:
        body_grid, _, _ = expand_table_grid_2d(body_rows, target_width=width)
        for vals in body_grid:
            padded = (vals + [""] * width)[:width]
            out.append("| " + " | ".join(_md_pipe_cell(v) for v in padded) + " |")
    out.append("")
    return "\n".join(out)

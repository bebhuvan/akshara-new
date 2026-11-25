"""Dual-Layer Diplomatic + Tidy Economic Dataset Exporter built strictly from Unified BookAST."""

from __future__ import annotations

import csv
import io
import re
import shutil
from pathlib import Path
from typing import Any

from akshara.core import licence
from akshara.core.atomic import atomic_write_json, atomic_write_text
from akshara.validation.tables import expand_table_grid_2d, parse_colonial_number

_NOTE_PLACEHOLDER_RE = re.compile(r"(?:<sup>)?\[\[NOTE:([^:\]]+):(?:(\d+):)?([^\]]+)\]\](?:</sup>)?")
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
_YEAR_HEADER_RE = re.compile(r"\b(?:years?|dates?|periods?)\b", re.IGNORECASE)
_MEASUREMENT_OR_CURRENCY_HDR_RE = re.compile(
    r"\b(?:rs\.?|rupees?|£|pounds?|chests?|acres?|bighas?|lbs?\.?|tons?|cwts?\.?|maunds?|mds?\.?|seers?|"
    r"tolas?|grains?|gallons?|bushels?|fanams?|pagodas?|candies?|per\s+cent|%|no\.?|number|amount|value|"
    r"rate|price|quantity|population)\b",
    re.IGNORECASE,
)
_FRACTION_SLASH_RE = re.compile(r"[/\u2044\u2215]")
_CARRY_ROW_RE = re.compile(r"^\s*(?:carried\s+(?:over|forward)|brought\s+forward)\b", re.IGNORECASE)
_SUMMARY_ROW_RE = re.compile(r"^\s*(?:annual\s+)?(?:average|mean)\b", re.IGNORECASE)
_SUBTOTAL_ROW_RE = re.compile(r"^\s*sub-?totals?\b", re.IGNORECASE)
_GRAND_TOTAL_ROW_RE = re.compile(r"^\s*(?:grand\s+)?totals?\b", re.IGNORECASE)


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
            "table_collapsed_rows",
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
        "licenses": [{"name": licence.SPDX, "title": licence.TITLE, "path": licence.URL}],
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
    if norm[0] and norm[:half] == norm[half:] and len(set(norm[:half])) >= 2:
        return True
    # Blank left/right stub columns get synthesized as `"Item"` (col 0) and `"Column <half+1>"` (col half).
    return bool(
        composite_headers[0] == "Item"
        and composite_headers[half] == f"Column {half + 1}"
        and norm[1:half] == norm[half + 1 :]
        and any(norm[1:half])
    )


def _is_pure_date_column(col_header: str, unit: str) -> bool:
    if unit:
        return False
    low = col_header.lower()
    leaf_low = low.split("::")[-1].strip()
    return bool(_YEAR_HEADER_RE.search(leaf_low) and not _MEASUREMENT_OR_CURRENCY_HDR_RE.search(low))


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
    date_cols = [_is_pure_date_column(h, u) for h, u in zip(panel_headers, panel_units)]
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
            elif not is_leader and not (date_cols[c_idx] and _FRACTION_SLASH_RE.search(raw_val)):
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


def _resolve_composite_headers(
    header_rows: list[dict[str, Any]], width: int, *, preserve_tagged: bool = False
) -> list[str]:
    """Expand multi-row headers in 2D (`colspan` + `rowspan`) and join distinct hierarchy levels with ` :: `."""
    if not header_rows:
        return ["Item"] + [f"Column {i + 1}" for i in range(1, width)]

    grid, _, _ = expand_table_grid_2d(
        header_rows,
        target_width=width,
        repeat_colspan_text=True,
        repeat_rowspan_text=False,
        preserve_tagged=preserve_tagged,
    )
    out: list[str] = []
    for col in range(width):
        parts: list[str] = []
        seen_norm: list[str] = []
        for r in range(len(grid)):
            seg = re.sub(r"\s+", " ", grid[r][col]).strip()
            norm = _NOTE_PLACEHOLDER_RE.sub("", seg).strip().lower()
            if seg and (not seen_norm or seen_norm[-1] != norm):
                parts.append(seg)
                seen_norm.append(norm)
        out.append(" :: ".join(parts) if parts else ("Item" if col == 0 else f"Column {col + 1}"))
    return out


def _infer_column_unit(col_header: str, caption: str) -> str:
    low = col_header.lower()
    leaf_low = low.split("::")[-1].strip()
    cap_low = caption.lower()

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
    for pat_rx, u_code in (
        (r"\btolas?\b", "tolas"),
        (r"\blbs?\.?\b", "lbs"),
        (r"\btons?\b", "tons"),
        (r"\bcwts?\.?\b", "cwt"),
        (r"\b(?:maunds?|mds?\.?)\b", "maunds"),
        (r"\bseers?\b", "seers"),
        (r"\b(?:gallons?|gals?\.?)\b", "gallons"),
        (r"\boz\.?\b", "oz"),
    ):
        if re.search(pat_rx, low):
            return u_code
    if "%" in col_header or "per cent" in low or "percent" in low:
        return "%"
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

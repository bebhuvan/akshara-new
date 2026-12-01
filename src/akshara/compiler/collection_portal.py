"""Two-Layer Collection Shelf, Cross-Book Statistical Tables Atlas, & Master Library Front Door.

Compiles directly from assembled `library/<collection>/<book_id>/` editions (`edition_manifest.json`,
`book_ast.json`, and `datasets/tables_manifest.json`) at $0 API cost:
- Layer 1 (Standard Ebooks / Project Gutenberg Shelf): Faceted `Editions Shelf` with SVG covers,
  `Source-Certified` vs `Community` provenance badges, and 1-click EPUB 3 / PDF / Markdown / Web / Proofing links.
- Layer 2 (Thematic Sub-Projects & Quantitative Commons): Cross-book `Statistical Tables Atlas` (`tables_atlas.json`),
  `Chapters & Headings Explorer` (`sections_index.json`), and unified Frictionless Tidy CSV datasets
  (`datasets/certified_observations.tidy.csv` & `datasets/all_observations.tidy.csv`).
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]

from akshara.compiler.portal_assets import PORTAL_CSS, PORTAL_JS
from akshara.compiler.portal_views import (
    render_collection_portal_html as _render_collection_portal_html,
)
from akshara.compiler.portal_views import (
    render_master_library_html as _render_master_library_html,
)
from akshara.compiler.taxonomy import build_edition_taxonomy
from akshara.compiler.web_helpers import DEFAULT_PROOFING_APP_URL
from akshara.core import licence
from akshara.core.atomic import atomic_write_json, atomic_write_text
from akshara.core.config import BookConfig, CollectionConfig
from akshara.core.paths import RepoPaths


@contextmanager
def _portal_build_lock(library_dir: Path) -> Generator[None, None, None]:
    library_dir.mkdir(parents=True, exist_ok=True)
    lock_path = library_dir / ".portal.lock"
    if fcntl is None:
        yield
        return
    with lock_path.open("a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


UNIFIED_TIDY_FIELDNAMES = [
    "collection",
    "book_id",
    "book_title",
    "publication_year",
    "edition_tier",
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
    "ia_scan_url",
]


def build_library_portals(
    *,
    collection_slug: str | None = None,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    """Build per-collection shelf + statistical atlas portals and refresh `library/index.html`."""
    repo = paths or RepoPaths.from_root()
    repo.library_dir.mkdir(parents=True, exist_ok=True)

    with _portal_build_lock(repo.library_dir):
        discovered_slugs: list[str] = []
        if collection_slug:
            discovered_slugs = [collection_slug]
        else:
            slug_set: set[str] = set()
            if repo.collections_dir.is_dir():
                for p in sorted(repo.collections_dir.glob("*.toml")):
                    slug_set.add(p.stem)
            if repo.library_dir.is_dir():
                for d in sorted(repo.library_dir.iterdir()):
                    if d.is_dir() and any(
                        (sub / "edition_manifest.json").is_file() for sub in d.iterdir() if sub.is_dir()
                    ):
                        slug_set.add(d.name)
            discovered_slugs = sorted(slug_set)

        built_collections: list[dict[str, Any]] = []
        for slug in discovered_slugs:
            coll_dir = repo.library_dir / slug
            if not coll_dir.is_dir() and not (repo.collections_dir / f"{slug}.toml").is_file():
                continue
            built_collections.append(build_collection_portal(slug, paths=repo))

        # Refresh Master Library Front Door (`library/index.html` + `library/catalog.json`) using all compiled collections
        all_collection_summaries: list[dict[str, Any]] = []
        if repo.library_dir.is_dir():
            for d in sorted(repo.library_dir.iterdir()):
                cat_file = d / "collection_catalog.json"
                if d.is_dir() and cat_file.is_file():
                    all_collection_summaries.append(json.loads(cat_file.read_text(encoding="utf-8")))

        atomic_write_text(repo.library_dir / "portal.css", PORTAL_CSS)
        master_catalog = _build_master_catalog_payload(all_collection_summaries)
        atomic_write_json(repo.library_dir / "catalog.json", master_catalog)
        atomic_write_text(repo.library_dir / "index.html", _render_master_library_html(master_catalog))

        return {
            "library_index": str(repo.library_dir / "index.html"),
            "library_catalog": str(repo.library_dir / "catalog.json"),
            "collections_built": [c["slug"] for c in built_collections],
            "portfolio": master_catalog["totals"],
        }


def build_collection_portal(
    collection_slug: str,
    *,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    repo = paths or RepoPaths.from_root()
    coll_dir = repo.library_dir / collection_slug
    coll_dir.mkdir(parents=True, exist_ok=True)

    try:
        coll_cfg = CollectionConfig.load(collection_slug, paths=repo)
        coll_title = coll_cfg.title
        coll_subtitle = coll_cfg.subtitle
    except FileNotFoundError:
        coll_title = collection_slug.replace("-", " ").title()
        coll_subtitle = "Archival Public-Domain Editions & Structured Historical Datasets"

    books_payload: list[dict[str, Any]] = []
    tables_atlas: list[dict[str, Any]] = []
    sections_index: list[dict[str, Any]] = []
    all_unified_tidy: list[dict[str, Any]] = []
    certified_unified_tidy: list[dict[str, Any]] = []
    verified_unified_tidy: list[dict[str, Any]] = []

    edition_dirs = sorted(
        d
        for d in coll_dir.iterdir()
        if d.is_dir() and (d / "edition_manifest.json").is_file() and (d / "book_ast.json").is_file()
    )

    for ed_dir in edition_dirs:
        ed_manifest = json.loads((ed_dir / "edition_manifest.json").read_text(encoding="utf-8"))
        if ed_manifest.get("is_preview") or ed_manifest.get("is_partial_pages"):
            continue
        ast_doc = json.loads((ed_dir / "book_ast.json").read_text(encoding="utf-8"))
        book_id = str(ast_doc["book_id"])
        meta = ast_doc.get("metadata") or {}

        # Prefer freshest taxonomy/imprint from `books/<book_id>/book.toml` when available
        period_covered = str(meta.get("period_covered") or "")
        regions = list(meta.get("regions") or [])
        subjects = list(meta.get("subjects") or [])
        imprint = str(meta.get("imprint") or "")
        subtitle = str(meta.get("subtitle") or "")
        archive_id = str(meta.get("archive_id") or "")
        bcfg: BookConfig | None = None
        try:
            bcfg = BookConfig.load(book_id, paths=repo)
            period_covered = bcfg.period_covered or period_covered
            regions = bcfg.regions or regions
            subjects = bcfg.subjects or subjects
            imprint = bcfg.imprint or imprint
            subtitle = bcfg.subtitle or subtitle
            archive_id = bcfg.archive_id or archive_id
        except FileNotFoundError:
            pass

        tier = str(ed_manifest.get("edition_tier") or ast_doc.get("edition_tier") or "community")
        rubric_score = float(ed_manifest.get("rubric_score") or 0.0)
        q_sum = ed_manifest.get("quality_summary") or ast_doc.get("quality_summary") or {}
        readiness = q_sum.get("readiness") or {}
        extracted_pages = int(readiness.get("extracted_page_count") or meta.get("page_count") or 0)
        verified_pages = int(readiness.get("human_verified_page_count") or 0)
        machine_checked_pages = int(readiness.get("reread_page_count") or 0)
        open_hotspots = int(readiness.get("open_hotspots") or 0)
        page_count = int(meta.get("page_count") or extracted_pages)
        taxonomy = (
            ed_manifest.get("taxonomy")
            or meta.get("taxonomy")
            or q_sum.get("taxonomy")
            or build_edition_taxonomy(book=bcfg, envelope=None, ast_doc=ast_doc)
        )

        sec_slug_by_id: dict[str, tuple[str, str]] = {}
        for sec in ast_doc.get("sections") or []:
            sid = str(sec["section_id"])
            sslug = str(sec["slug"])
            stitle = str(sec["title"])
            sec_slug_by_id[sid] = (sslug, stitle)
            sec_headings = [
                str(n.get("plain_text") or "").strip()
                for n in (sec.get("nodes") or [])
                if n.get("kind") == "heading" and str(n.get("plain_text") or "").strip()
            ]
            sec_tables = sum(1 for n in (sec.get("nodes") or []) if n.get("kind") == "table")
            sections_index.append(
                {
                    "book_id": book_id,
                    "book_title": str(meta.get("title") or book_id),
                    "authors": list(meta.get("authors") or []),
                    "publication_year": meta.get("publication_year"),
                    "edition_tier": tier,
                    "section_id": sid,
                    "kind": str(sec.get("kind") or "chapter"),
                    "title": stitle,
                    "printed_start_folio": str(sec.get("printed_start_folio") or sec.get("start_page") or ""),
                    "start_page": int(sec.get("start_page") or 1),
                    "end_page": int(sec.get("end_page") or 1),
                    "table_count": sec_tables,
                    "footnote_count": len(sec.get("footnotes") or []),
                    "headings": sec_headings[:8],
                    "reader_url": f"{book_id}/web/chapters/{sslug}.html",
                }
            )

        t_manifest_path = ed_dir / "datasets" / "tables_manifest.json"
        book_table_count = 0
        book_tidy_obs = 0
        if t_manifest_path.is_file():
            t_manifest = json.loads(t_manifest_path.read_text(encoding="utf-8"))
            ast_tables_by_id = {str(t["table_id"]): t for t in (ast_doc.get("tables_index") or [])}
            for t_entry in t_manifest.get("tables") or []:
                tid = str(t_entry["table_id"])
                book_table_count += 1
                obs_cnt = int(t_entry.get("tidy_observation_count") or 0)
                sec_id = str(t_entry.get("section_id") or "")
                sec_slug, sec_title = sec_slug_by_id.get(sec_id, ("", ""))
                start_p = int(t_entry.get("start_page") or 1)
                ia_url = (
                    f"https://archive.org/details/{archive_id}/page/n{max(0, start_p - 1)}/mode/1up"
                    if archive_id
                    else ""
                )

                tidy_json_path = ed_dir / "datasets" / str(t_entry.get("tidy_json_file") or "")
                units_seen: list[str] = []
                col_headers_seen: list[str] = []
                if tidy_json_path.is_file():
                    t_rows = json.loads(tidy_json_path.read_text(encoding="utf-8"))
                    obs_cnt = len(t_rows)
                    for tr in t_rows:
                        u = str(tr.get("unit") or "").strip()
                        if u and u not in units_seen:
                            units_seen.append(u)
                        ch = str(tr.get("column_header") or "").strip()
                        if ch and ch not in col_headers_seen:
                            col_headers_seen.append(ch)
                        row_page = int(tr.get("page_number") or start_p)
                        row_ia = (
                            f"https://archive.org/details/{archive_id}/page/n{max(0, row_page - 1)}/mode/1up"
                            if archive_id
                            else ""
                        )
                        enriched = {
                            "collection": collection_slug,
                            "book_id": book_id,
                            "book_title": str(meta.get("title") or book_id),
                            "publication_year": meta.get("publication_year"),
                            "edition_tier": tier,
                            "table_id": tid,
                            "caption": str(tr.get("caption") or t_entry.get("caption") or ""),
                            "page_number": row_page,
                            "printed_folio": str(tr.get("printed_folio") or t_entry.get("printed_folio") or ""),
                            "row_index": tr.get("row_index"),
                            "row_role": tr.get("row_role"),
                            "row_group": tr.get("row_group"),
                            "row_label": tr.get("row_label"),
                            "column_index": tr.get("column_index"),
                            "column_header": ch,
                            "raw_text": tr.get("raw_text"),
                            "value_numeric": tr.get("value_numeric"),
                            "unit": u,
                            "is_null_or_leader": tr.get("is_null_or_leader"),
                            "arithmetic_verified": tr.get("arithmetic_verified"),
                            "ia_scan_url": row_ia,
                        }
                        all_unified_tidy.append(enriched)
                        if tier == "source_certified":
                            certified_unified_tidy.append(enriched)
                        if tier in {"source_certified", "machine_checked"}:
                            verified_unified_tidy.append(enriched)
                book_tidy_obs += obs_cnt

                # Fallback caption context from first header row when uncaptioned inline table
                caption_txt = str(t_entry.get("caption") or "").strip()
                if not caption_txt and tid in ast_tables_by_id:
                    ast_tbl = ast_tables_by_id[tid]
                    if ast_tbl.get("header_rows"):
                        h_preview = [
                            str(c.get("plain_text") or "").strip()
                            for c in (ast_tbl["header_rows"][0].get("cells") or [])
                            if str(c.get("plain_text") or "").strip()
                        ]
                        if h_preview:
                            caption_txt = f"[{sec_title or 'Statistical Table'}: {' · '.join(h_preview[:4])}]"
                if not caption_txt:
                    caption_txt = f"[{sec_title or 'Statistical Table'} — p. {t_entry.get('printed_folio') or start_p}]"

                reader_href = (
                    f"{book_id}/web/chapters/{sec_slug}.html#page-{start_p}"
                    if sec_slug
                    else f"{book_id}/web/index.html"
                )
                tables_atlas.append(
                    {
                        "book_id": book_id,
                        "book_title": str(meta.get("title") or book_id),
                        "authors": list(meta.get("authors") or []),
                        "publication_year": meta.get("publication_year"),
                        "edition_tier": tier,
                        "table_id": tid,
                        "caption": caption_txt,
                        "section_title": sec_title,
                        "start_page": start_p,
                        "end_page": int(t_entry.get("end_page") or start_p),
                        "printed_folio": str(t_entry.get("printed_folio") or start_p),
                        "column_count": int(t_entry.get("column_count") or 1),
                        "row_count": int(t_entry.get("row_count") or 0),
                        "tidy_observation_count": obs_cnt,
                        "arithmetic_verified": bool(t_entry.get("arithmetic_verified")),
                        "units": units_seen,
                        "column_headers_preview": col_headers_seen[:6],
                        "reader_url": reader_href,
                        "diplomatic_csv_url": f"{book_id}/datasets/{t_entry['csv_file']}"
                        if t_entry.get("csv_file")
                        else "",
                        "tidy_csv_url": f"{book_id}/datasets/{t_entry['tidy_csv_file']}"
                        if t_entry.get("tidy_csv_file")
                        else "",
                        "ia_scan_url": ia_url,
                    }
                )

        has_pdf = (ed_dir / "print" / f"{book_id}.pdf").is_file()
        proofing_href = f"{DEFAULT_PROOFING_APP_URL.rstrip('/')}/#book/{book_id}"
        books_payload.append(
            {
                "book_id": book_id,
                "title": str(meta.get("title") or book_id),
                "subtitle": subtitle,
                "authors": list(meta.get("authors") or ["Public Domain"]),
                "publication_year": meta.get("publication_year"),
                "imprint": imprint,
                "period_covered": period_covered,
                "regions": regions,
                "subjects": subjects,
                "archive_id": archive_id,
                "edition_tier": tier,
                "rubric_score": rubric_score,
                "page_count": page_count,
                "extracted_pages": extracted_pages,
                "verified_pages": verified_pages,
                "machine_checked_pages": machine_checked_pages,
                "open_hotspots": open_hotspots,
                "section_count": len(ast_doc.get("sections") or []),
                "table_count": book_table_count,
                "tidy_observation_count": book_tidy_obs,
                "taxonomy": taxonomy,
                "urls": {
                    "cover": f"{book_id}/cover.svg" if (ed_dir / "cover.svg").is_file() else "",
                    "web": f"{book_id}/web/index.html",
                    "epub": f"{book_id}/epub/{book_id}.epub" if (ed_dir / "epub" / f"{book_id}.epub").is_file() else "",
                    "pdf": f"{book_id}/print/{book_id}.pdf" if has_pdf else f"{book_id}/html/{book_id}.html",
                    "has_binary_pdf": has_pdf,
                    "markdown": f"{book_id}/markdown/{book_id}.md",
                    "tei": f"{book_id}/tei/{book_id}.tei.xml"
                    if (ed_dir / "tei" / f"{book_id}.tei.xml").is_file()
                    else "",
                    "datasets": f"{book_id}/datasets/datapackage.json" if book_table_count > 0 else "",
                    "proofing": proofing_href,
                    "editorial_note": f"{book_id}/EDITORIAL_NOTE.md",
                },
            }
        )

    _tier_rank = {"source_certified": 0, "machine_checked": 1, "community": 2, "blocked": 3}
    # Sort books: Source-Certified first, Machine-Checked second, then rubric score descending, then year ascending
    books_payload.sort(
        key=lambda b: (
            _tier_rank.get(str(b["edition_tier"]), 2),
            -float(b["rubric_score"]),
            int(b["publication_year"] or 9999),
            b["book_id"],
        )
    )
    tables_atlas.sort(
        key=lambda t: (
            _tier_rank.get(str(t["edition_tier"]), 2),
            int(t["publication_year"] or 9999),
            t["book_id"],
            int(t["start_page"]),
            t["table_id"],
        )
    )

    # Emit Unified Collection Datasets (`library/<collection>/datasets/`) whenever tables exist
    has_collection_datasets = len(tables_atlas) > 0
    if has_collection_datasets:
        coll_ds_dir = coll_dir / "datasets"
        coll_ds_dir.mkdir(parents=True, exist_ok=True)
        _write_unified_csv(coll_ds_dir / "certified_observations.tidy.csv", certified_unified_tidy)
        _write_unified_csv(coll_ds_dir / "verified_observations.tidy.csv", verified_unified_tidy)
        _write_unified_csv(coll_ds_dir / "all_observations.tidy.csv", all_unified_tidy)
        coll_dp = {
            "profile": "tabular-data-package",
            "name": f"akshara-{collection_slug}-atlas",
            "title": f"{coll_title} — Unified Archival Statistical Commons",
            "licenses": [{"name": licence.SPDX, "title": licence.TITLE, "path": licence.URL}],
            "resources": [
                {
                    "name": "certified-tidy-observations",
                    "title": f"{coll_title} — Human Source-Certified Tidy Observations",
                    "path": "certified_observations.tidy.csv",
                    "profile": "tabular-data-resource",
                    "row_count": len(certified_unified_tidy),
                },
                {
                    "name": "verified-tidy-observations",
                    "title": f"{coll_title} — Verified Tidy Observations (Source-Certified + Machine-Checked)",
                    "path": "verified_observations.tidy.csv",
                    "profile": "tabular-data-resource",
                    "row_count": len(verified_unified_tidy),
                },
                {
                    "name": "all-tidy-observations",
                    "title": f"{coll_title} — All Compiled Tidy Observations",
                    "path": "all_observations.tidy.csv",
                    "profile": "tabular-data-resource",
                    "row_count": len(all_unified_tidy),
                },
            ],
        }
        atomic_write_json(coll_ds_dir / "datapackage.json", coll_dp)

    all_subjects = sorted({s for b in books_payload for s in (b.get("subjects") or []) if s})
    all_regions = sorted({r for b in books_payload for r in (b.get("regions") or []) if r})
    all_units = sorted({u for t in tables_atlas for u in (t.get("units") or []) if u})

    catalog_doc = {
        "version": "collection-portal-v1",
        "slug": collection_slug,
        "title": coll_title,
        "subtitle": coll_subtitle,
        "stats": {
            "book_count": len(books_payload),
            "source_certified_count": sum(1 for b in books_payload if b["edition_tier"] == "source_certified"),
            "machine_checked_count": sum(1 for b in books_payload if b["edition_tier"] == "machine_checked"),
            "community_count": sum(1 for b in books_payload if b["edition_tier"] == "community"),
            "blocked_count": sum(1 for b in books_payload if b["edition_tier"] == "blocked"),
            "total_pages": sum(int(b["page_count"]) for b in books_payload),
            "verified_pages": sum(int(b["verified_pages"]) for b in books_payload),
            "machine_checked_pages": sum(int(b.get("machine_checked_pages") or 0) for b in books_payload),
            "total_tables": len(tables_atlas),
            "certified_tables": sum(1 for t in tables_atlas if t["edition_tier"] == "source_certified"),
            "machine_checked_tables": sum(1 for t in tables_atlas if t["edition_tier"] == "machine_checked"),
            "total_tidy_observations": len(all_unified_tidy),
            "certified_tidy_observations": len(certified_unified_tidy),
            "verified_tidy_observations": len(verified_unified_tidy),
            "section_count": len(sections_index),
        },
        "facets": {
            "subjects": all_subjects,
            "regions": all_regions,
            "units": all_units,
        },
        "has_collection_datasets": has_collection_datasets,
        "books": books_payload,
    }

    atomic_write_json(coll_dir / "collection_catalog.json", catalog_doc)
    atomic_write_json(
        coll_dir / "tables_atlas.json",
        {"version": "tables-atlas-v1", "collection": collection_slug, "tables": tables_atlas},
    )
    atomic_write_json(
        coll_dir / "sections_index.json",
        {"version": "sections-index-v1", "collection": collection_slug, "sections": sections_index},
    )
    atomic_write_text(coll_dir / "portal.css", PORTAL_CSS)
    atomic_write_text(coll_dir / "portal.js", PORTAL_JS)
    atomic_write_text(
        coll_dir / "index.html",
        _render_collection_portal_html(catalog_doc, tables_atlas, sections_index),
    )

    return {
        "slug": collection_slug,
        "index_html": str(coll_dir / "index.html"),
        "book_count": len(books_payload),
        "table_count": len(tables_atlas),
        "tidy_observation_count": len(all_unified_tidy),
    }


def _write_unified_csv(out_path: Path, rows: list[dict[str, Any]]) -> None:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=UNIFIED_TIDY_FIELDNAMES)
    writer.writeheader()
    for r in rows:
        writer.writerow({k: r.get(k) for k in UNIFIED_TIDY_FIELDNAMES})
    atomic_write_text(out_path, buf.getvalue())


def _build_master_catalog_payload(collections: list[dict[str, Any]]) -> dict[str, Any]:
    total_books = sum(int(c["stats"]["book_count"]) for c in collections)
    certified_books = sum(int(c["stats"]["source_certified_count"]) for c in collections)
    machine_checked_books = sum(int(c["stats"].get("machine_checked_count") or 0) for c in collections)
    community_books = sum(int(c["stats"].get("community_count") or 0) for c in collections)
    blocked_books = sum(int(c["stats"].get("blocked_count") or 0) for c in collections)
    total_pages = sum(int(c["stats"]["total_pages"]) for c in collections)
    verified_pages = sum(int(c["stats"]["verified_pages"]) for c in collections)
    machine_checked_pages = sum(int(c["stats"].get("machine_checked_pages") or 0) for c in collections)
    total_tables = sum(int(c["stats"]["total_tables"]) for c in collections)
    total_tidy = sum(int(c["stats"]["total_tidy_observations"]) for c in collections)
    certified_tidy = sum(int(c["stats"]["certified_tidy_observations"]) for c in collections)
    verified_tidy = sum(int(c["stats"].get("verified_tidy_observations") or 0) for c in collections)

    featured_certified: list[dict[str, Any]] = []
    for c in collections:
        c_slug = c["slug"]
        c_title = c["title"]
        for b in c.get("books") or []:
            if b.get("edition_tier") in {"source_certified", "machine_checked"}:
                copy_b = dict(b)
                copy_b["collection_slug"] = c_slug
                copy_b["collection_title"] = c_title
                featured_certified.append(copy_b)

    featured_certified.sort(
        key=lambda b: (
            0 if b.get("edition_tier") == "source_certified" else 1,
            int(b.get("publication_year") or 9999),
            b["book_id"],
        )
    )
    return {
        "version": "library-catalog-v1",
        "totals": {
            "collection_count": len(collections),
            "book_count": total_books,
            "source_certified_count": certified_books,
            "machine_checked_count": machine_checked_books,
            "community_count": community_books,
            "blocked_count": blocked_books,
            "total_pages": total_pages,
            "verified_pages": verified_pages,
            "machine_checked_pages": machine_checked_pages,
            "total_tables": total_tables,
            "total_tidy_observations": total_tidy,
            "certified_tidy_observations": certified_tidy,
            "verified_tidy_observations": verified_tidy,
        },
        "collections": [
            {
                "slug": c["slug"],
                "title": c["title"],
                "subtitle": c["subtitle"],
                "stats": c["stats"],
                "url": f"{c['slug']}/index.html",
            }
            for c in collections
        ],
        "featured_certified": featured_certified,
    }

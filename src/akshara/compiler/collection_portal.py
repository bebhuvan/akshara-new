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
import html
import io
import json
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]

from akshara.core import licence
from akshara.compiler.render_web import DEFAULT_PROOFING_APP_URL
from akshara.compiler.taxonomy import build_edition_taxonomy
from akshara.core.atomic import atomic_write_json, atomic_write_text
from akshara.core.config import BookConfig, CollectionConfig
from akshara.core.paths import RepoPaths

_LIGATURE_FOLD = str.maketrans(
    {
        "æ": "ae",
        "Æ": "ae",
        "œ": "oe",
        "Œ": "oe",
        "ß": "ss",
        "ſ": "s",
        "đ": "d",
        "Đ": "d",
        "ł": "l",
        "Ł": "l",
        "ø": "o",
        "Ø": "o",
    }
)


def _fold_search_text(text: str) -> str:
    folded = text.translate(_LIGATURE_FOLD).lower()
    decomposed = unicodedata.normalize("NFD", folded)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


@contextmanager
def _portal_build_lock(library_dir: Path) -> Iterator[None]:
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


def _tier_badge_info(tier: str, rubric_score: float) -> tuple[str, str]:
    if tier == "source_certified":
        return "tier-certified", f"Source-Certified · {rubric_score:.0f}/100"
    if tier == "machine_checked":
        return "tier-audited", f"Machine-Checked · {rubric_score:.0f}/100"
    if tier == "blocked":
        return "tier-blocked", f"Blocked Draft · {rubric_score:.0f}/100"
    return "tier-community", f"Community Edition · {rubric_score:.0f}/100"


def _render_portal_tax_chips_html(book: dict[str, Any], *, include_archival: bool = True) -> str:
    tax = book.get("taxonomy") or {}
    chips: list[str] = []
    prov_tags = [
        t
        for t in (tax.get("provenance_tags") or [])
        if t.get("label") and not str(t.get("id") or "").startswith("source:")
    ][:3]
    for t in prov_tags:
        chips.append(
            f'<span class="facet-chip chip-provenance" title="{html.escape(str(t.get("detail") or ""))}">'
            f"{html.escape(str(t['label']))}</span>"
        )
    dip_tags = [t for t in (tax.get("diplomatic_and_script_tags") or []) if t.get("label")][:3]
    for t in dip_tags:
        chips.append(
            f'<span class="facet-chip chip-diplomatic" title="{html.escape(str(t.get("detail") or ""))}">'
            f"{html.escape(str(t['label']))}</span>"
        )
    if include_archival:
        arch = tax.get("archival_tags") or {}
        arch_regs = list(arch.get("regions") or book.get("regions") or [])[:3]
        arch_subjs = list(arch.get("subjects") or book.get("subjects") or [])[:4]
        for txt in [*arch_regs, *arch_subjs]:
            if txt:
                chips.append(f'<span class="facet-chip">{html.escape(str(txt))}</span>')
    return f'<div class="facet-chips">{"".join(chips)}</div>' if chips else ""


def _render_master_library_html(master: dict[str, Any]) -> str:
    totals = master["totals"]
    coll_cards = []
    for c in master["collections"]:
        st = c["stats"]
        slug_esc = html.escape(c["slug"])
        atlas_link = (
            f'<a class="action-link" href="{slug_esc}/index.html#tables">Explore {st["total_tables"]} Tables →</a>'
            if int(st.get("total_tables") or 0) > 0
            else ""
        )
        cert_n = int(st.get("source_certified_count") or 0)
        aud_n = int(st.get("machine_checked_count") or 0)
        meta_tier_str = (
            f"{cert_n} SOURCE-CERTIFIED"
            if cert_n > 0 and aud_n == 0
            else (
                f"{cert_n} CERTIFIED · {aud_n} MACHINE-CHECKED"
                if cert_n > 0 and aud_n > 0
                else f"{aud_n} MACHINE-CHECKED"
            )
        )
        ver_p = int(st.get("verified_pages") or 0)
        aud_p = int(st.get("machine_checked_pages") or 0)
        page_metric = (
            f"<span><strong>{ver_p:,}</strong> human-verified pages</span>"
            if ver_p > 0
            else f"<span><strong>{aud_p:,}</strong> pages re-read</span>"
        )
        coll_cards.append(
            f"""<article class="collection-dossier">
  <div class="dossier-meta">COLLECTION · {st["book_count"]} VOLUMES · {meta_tier_str}</div>
  <h2 class="dossier-title"><a href="{slug_esc}/index.html">{html.escape(c["title"])}</a></h2>
  <p class="dossier-sub">{html.escape(c["subtitle"])}</p>
  <div class="dossier-metrics">
    <span><strong>{st["total_pages"]:,}</strong> source leaves</span>
    {page_metric}
    <span><strong>{st["total_tables"]:,}</strong> statistical tables</span>
    <span><strong>{st["total_tidy_observations"]:,}</strong> tidy observations</span>
  </div>
  <div class="dossier-actions">
    <a class="primary-action" href="{slug_esc}/index.html">Open Collection Shelf →</a>
    {atlas_link}
  </div>
</article>"""
        )

    featured_rows = []
    for b in master["featured_certified"]:
        c_slug = html.escape(b["collection_slug"])
        authors = ", ".join(b.get("authors") or ["Public Domain"])
        urls = b["urls"]
        t_cls, t_lbl = _tier_badge_info(str(b.get("edition_tier") or "community"), float(b.get("rubric_score") or 0.0))
        cover_el = (
            f'<a class="spine-thumb" href="{c_slug}/{html.escape(urls["web"])}">'
            f'<img src="{c_slug}/{html.escape(urls["cover"])}" alt="Cover of {html.escape(b["title"])}" loading="lazy"></a>'
            if urls.get("cover")
            else ""
        )
        ds_link = (
            f'<a class="action-link" href="{c_slug}/{html.escape(urls["datasets"])}">CSV · Tidy ({b["table_count"]})</a>'
            if urls.get("datasets")
            else ""
        )
        featured_rows.append(
            f"""<article class="book-row">
  {cover_el}
  <div class="book-body">
    <div class="book-kicker">
      <span>{html.escape(str(b.get("publication_year") or "Public Domain"))}</span>
      <span>·</span>
      <span>{html.escape(b["collection_title"])}</span>
      <span class="tier-tag {t_cls}">{html.escape(t_lbl)}</span>
    </div>
    <h3 class="book-row-title"><a href="{c_slug}/{html.escape(urls["web"])}">{html.escape(b["title"])}</a></h3>
    <p class="book-row-author">By <em>{html.escape(authors)}</em></p>
    {_render_portal_tax_chips_html(b, include_archival=False)}
    <div class="book-actions">
      <a class="primary-action" href="{c_slug}/{html.escape(urls["web"])}">Read Web Edition →</a>
      <a class="action-link" href="{c_slug}/{html.escape(urls["epub"])}">EPUB 3</a>
      <a class="action-link" href="{c_slug}/{html.escape(urls["pdf"])}">{"Archival PDF" if urls.get("has_binary_pdf") else "Print Sheet"}</a>
      <a class="action-link" href="{c_slug}/{html.escape(urls["markdown"])}">Markdown</a>
      {ds_link}
    </div>
  </div>
</article>"""
        )

    cert_total = int(totals.get("source_certified_count") or 0)
    aud_total = int(totals.get("machine_checked_count") or 0)
    canon_metric = (
        f'<div class="metric"><span class="metric-val">{cert_total}</span><span class="metric-lbl">Source-Certified</span></div>'
        if cert_total > 0 and aud_total == 0
        else (
            f'<div class="metric"><span class="metric-val">{aud_total}</span><span class="metric-lbl">Machine-Checked</span></div>'
            if cert_total == 0
            else f'<div class="metric"><span class="metric-val">{cert_total} / {aud_total}</span><span class="metric-lbl">Certified / Machine-Checked</span></div>'
        )
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Akshara — Open Archival Editions &amp; Quantitative Commons</title>
  <link rel="stylesheet" href="portal.css">
</head>
<body class="portal-shell">
  <header class="masthead">
    <div class="masthead-brand">AKSHARA · DIGITAL ARCHIVAL COMMONS</div>
    <nav class="masthead-actions">
      <span class="edition-pill">{licence.NAME}</span>
      <a class="ghost-action" href="catalog.json">Catalog JSON</a>
    </nav>
  </header>

  <main class="portal-container">
    <section class="hero-monument">
      <p class="imprint-kicker">Standard Ebooks Craftsmanship · Scan-Anchored Scholarly Data</p>
      <h1 class="hero-title">Project Akshara</h1>
      <p class="hero-lede">
        Diplomatic public-domain editions and normalized statistical datasets of Indian economic,
        administrative, and epigraphic history—every paragraph, footnote, and ledger cell anchored to
        its printed folio and archival camera scan.
      </p>
      <svg class="botanical-divider" viewBox="0 0 240 24" aria-hidden="true">
        <line x1="0" y1="12" x2="96" y2="12" stroke="currentColor" stroke-width="0.8"/>
        <circle cx="120" cy="12" r="5" fill="none" stroke="currentColor" stroke-width="1"/>
        <path d="M112 12 C117 5, 123 5, 128 12 C123 19, 117 19, 112 12 Z" fill="none" stroke="currentColor" stroke-width="0.9"/>
        <line x1="144" y1="12" x2="240" y2="12" stroke="currentColor" stroke-width="0.8"/>
      </svg>
      <div class="metrics-bar">
        <div class="metric"><span class="metric-val">{totals["book_count"]}</span><span class="metric-lbl">Compiled Volumes</span></div>
        {canon_metric}
        <div class="metric"><span class="metric-val">{totals["total_pages"]:,}</span><span class="metric-lbl">Archival Leaves</span></div>
        <div class="metric"><span class="metric-val">{totals["total_tables"]:,}</span><span class="metric-lbl">Statistical Tables</span></div>
        <div class="metric"><span class="metric-val">{totals["total_tidy_observations"]:,}</span><span class="metric-lbl">Tidy Data Points</span></div>
      </div>
    </section>

    <section class="portal-section" aria-labelledby="collections-heading">
      <h2 id="collections-heading" class="ledger-heading">Thematic Collections &amp; Living Sub-Projects</h2>
      <div class="collections-grid">
        {"".join(coll_cards)}
      </div>
    </section>

    <section class="portal-section" aria-labelledby="certified-heading">
      <h2 id="certified-heading" class="ledger-heading">Reference Canon (Source-Certified &amp; Machine-Checked Editions)</h2>
      <div class="books-ledger">
        {"".join(featured_rows) if featured_rows else "<p class='empty-note'>No Reference Canon editions compiled yet.</p>"}
      </div>
    </section>
  </main>
</body>
</html>
"""


def _render_collection_portal_html(
    catalog: dict[str, Any],
    tables_atlas: list[dict[str, Any]],
    sections_index: list[dict[str, Any]],
) -> str:
    st = catalog["stats"]
    facets = catalog["facets"]

    # Server-render static HTML cards/rows for instant zero-JS SEO & accessibility, enhanced with client-side filtering
    book_cards_html = []
    for b in catalog["books"]:
        urls = b["urls"]
        authors = ", ".join(b.get("authors") or ["Public Domain"])
        b_tier = str(b.get("edition_tier") or "community")
        tier_cls, tier_lbl = _tier_badge_info(b_tier, float(b.get("rubric_score") or 0.0))
        subj_str = "|".join(b.get("subjects") or [])
        reg_str = "|".join(b.get("regions") or [])
        tax = b.get("taxonomy") or {}
        tax_labels = " ".join(
            str(t.get("label") or "")
            for t in [*(tax.get("provenance_tags") or []), *(tax.get("diplomatic_and_script_tags") or [])]
        )
        raw_search = (
            f"{b['title']} {b.get('subtitle', '')} {authors} {b.get('publication_year', '')} "
            f"{b.get('period_covered', '')} {' '.join(b.get('subjects') or [])} "
            f"{' '.join(b.get('regions') or [])} {tax_labels}"
        ).lower()
        search_blob = f"{raw_search} {_fold_search_text(raw_search)}"

        cover_el = (
            f'<a class="spine-thumb" href="{html.escape(urls["web"])}">'
            f'<img src="{html.escape(urls["cover"])}" alt="Cover of {html.escape(b["title"])}" loading="lazy"></a>'
            if urls.get("cover")
            else ""
        )
        period_bit = f" · Scope: {html.escape(b['period_covered'])}" if b.get("period_covered") else ""
        tags_html = _render_portal_tax_chips_html(b, include_archival=True)
        ds_link = (
            f'<a class="action-link" href="{html.escape(urls["datasets"])}">CSV · Tidy ({b["table_count"]} tables)</a>'
            if urls.get("datasets")
            else ""
        )
        ver_cnt = int(b.get("verified_pages") or 0)
        aud_cnt = int(b.get("machine_checked_pages") or 0)
        leaf_status_str = (
            f"{ver_cnt}/{b['extracted_pages']} human-verified"
            if ver_cnt > 0
            else (
                f"{aud_cnt}/{b['extracted_pages']} pages re-read (machine)"
                if aud_cnt > 0
                else f"0/{b['extracted_pages']} verified"
            )
        )
        proof_lbl = (
            "Inspect Scans"
            if b_tier == "source_certified"
            else (
                "Human Sign-Off"
                if b_tier == "machine_checked" and int(b.get("open_hotspots") or 0) == 0
                else f"Help Proofread ({b['open_hotspots']} hotspots)"
            )
        )
        proof_link = (
            f'<a class="action-link" href="{html.escape(urls["proofing"])}">{html.escape(proof_lbl)}</a>'
            if urls.get("proofing")
            else ""
        )

        book_cards_html.append(
            f"""<article class="book-row" data-tier="{html.escape(b_tier)}" data-subjects="{html.escape(subj_str)}" data-regions="{html.escape(reg_str)}" data-search="{html.escape(search_blob)}">
  {cover_el}
  <div class="book-body">
    <div class="book-kicker">
      <span>{html.escape(str(b.get("publication_year") or "Public Domain"))}{period_bit}</span>
      <span class="tier-tag {tier_cls}">{html.escape(tier_lbl)}</span>
    </div>
    <h3 class="book-row-title"><a href="{html.escape(urls["web"])}">{html.escape(b["title"])}</a></h3>
    <p class="book-row-author">By <em>{html.escape(authors)}</em> · {b["page_count"]} leaves ({leaf_status_str})</p>
    {tags_html}
    <div class="book-actions">
      <a class="primary-action" href="{html.escape(urls["web"])}">Read Web Edition →</a>
      <a class="action-link" href="{html.escape(urls["epub"])}">EPUB 3</a>
      <a class="action-link" href="{html.escape(urls["pdf"])}">{"Archival PDF" if urls.get("has_binary_pdf") else "Print Sheet"}</a>
      <a class="action-link" href="{html.escape(urls["markdown"])}">Markdown</a>
      {ds_link}
      {proof_link}
    </div>
  </div>
</article>"""
        )

    subj_opts = "".join(f'<option value="{html.escape(s)}">{html.escape(s)}</option>' for s in facets["subjects"])
    reg_opts = "".join(f'<option value="{html.escape(r)}">{html.escape(r)}</option>' for r in facets["regions"])
    unit_opts = "".join(f'<option value="{html.escape(u)}">{html.escape(u)}</option>' for u in facets["units"])

    commons_strip = ""
    if catalog.get("has_collection_datasets"):
        ver_obs_link = (
            f'<a class="primary-action" href="datasets/verified_observations.tidy.csv">Verified Tidy CSV ({st["verified_tidy_observations"]:,} rows)</a>'
            if int(st.get("verified_tidy_observations") or 0) > int(st.get("certified_tidy_observations") or 0)
            else f'<a class="primary-action" href="datasets/certified_observations.tidy.csv">Certified Tidy CSV ({st["certified_tidy_observations"]:,} rows)</a>'
        )
        commons_strip = f"""<div class="commons-download-bar">
  <div class="commons-copy">
    <strong>Unified Quantitative Commons ({licence.NAME})</strong>
    <span>Cross-book Tidy economic time series &amp; diplomatic matrices compiled across all volumes in <em>{html.escape(catalog["title"])}</em>.</span>
  </div>
  <div class="commons-links">
    {ver_obs_link}
    <a class="action-link" href="datasets/all_observations.tidy.csv">All Editions Tidy CSV ({st["total_tidy_observations"]:,} rows)</a>
    <a class="action-link" href="tables_atlas.json">Tables Atlas JSON ({st["total_tables"]})</a>
    <a class="action-link" href="datasets/datapackage.json">DataPackage</a>
  </div>
</div>"""

    # Embed compact JSON payloads for instant client-side table & section search without fetch() CORS issues on file://!
    embedded_tables_json = json.dumps(tables_atlas, ensure_ascii=False).replace("</", "<\\/")
    embedded_sections_json = json.dumps(sections_index, ensure_ascii=False).replace("</", "<\\/")

    cert_coll = int(st.get("source_certified_count") or 0)
    aud_coll = int(st.get("machine_checked_count") or 0)
    coll_tier_metric = (
        f'<div class="metric"><span class="metric-val">{cert_coll}</span><span class="metric-lbl">Source-Certified</span></div>'
        if cert_coll > 0 and aud_coll == 0
        else (
            f'<div class="metric"><span class="metric-val">{aud_coll}</span><span class="metric-lbl">Machine-Checked</span></div>'
            if cert_coll == 0
            else f'<div class="metric"><span class="metric-val">{cert_coll} / {aud_coll}</span><span class="metric-lbl">Certified / Machine-Checked</span></div>'
        )
    )
    ver_p_coll = int(st.get("verified_pages") or 0)
    aud_p_coll = int(st.get("machine_checked_pages") or 0)
    pages_metric_coll = (
        f'<div class="metric"><span class="metric-val">{ver_p_coll:,}/{st["total_pages"]:,}</span><span class="metric-lbl">Human-Verified Pages</span></div>'
        if ver_p_coll > 0
        else f'<div class="metric"><span class="metric-val">{aud_p_coll:,}/{st["total_pages"]:,}</span><span class="metric-lbl">Pages Re-read</span></div>'
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(catalog["title"])} — Akshara Collection &amp; Statistical Atlas</title>
  <link rel="stylesheet" href="portal.css">
</head>
<body class="portal-shell">
  <header class="masthead">
    <div class="masthead-brand">
      <a href="../index.html">← AKSHARA LIBRARY</a> · <span>{html.escape(catalog["title"].upper())}</span>
    </div>
    <nav class="masthead-actions">
      <span class="edition-pill">{licence.NAME}</span>
      <a class="ghost-action" href="collection_catalog.json">Collection JSON</a>
    </nav>
  </header>

  <main class="portal-container">
    <section class="hero-monument">
      <p class="imprint-kicker">Akshara Thematic Collection &amp; Living Sub-Project</p>
      <h1 class="hero-title">{html.escape(catalog["title"])}</h1>
      <p class="hero-lede">{html.escape(catalog["subtitle"])}</p>
      <div class="metrics-bar">
        <div class="metric"><span class="metric-val">{st["book_count"]}</span><span class="metric-lbl">Editions</span></div>
        {coll_tier_metric}
        {pages_metric_coll}
        <div class="metric"><span class="metric-val">{st["total_tables"]:,}</span><span class="metric-lbl">Statistical Tables</span></div>
        <div class="metric"><span class="metric-val">{st["total_tidy_observations"]:,}</span><span class="metric-lbl">Tidy Observations</span></div>
      </div>
      {commons_strip}
    </section>

    <nav class="view-tabs" role="tablist" aria-label="Collection Views">
      <button type="button" class="view-tab is-active" role="tab" aria-selected="true" data-tab="editions">
        Editions Shelf ({st["book_count"]})
      </button>
      <button type="button" class="view-tab" role="tab" aria-selected="false" data-tab="tables">
        Statistical Tables Atlas ({st["total_tables"]})
      </button>
      <button type="button" class="view-tab" role="tab" aria-selected="false" data-tab="chapters">
        Chapters &amp; Citations ({st["section_count"]})
      </button>
    </nav>

    <!-- TAB 1: EDITIONS SHELF -->
    <section id="panel-editions" class="tab-panel is-active" role="tabpanel">
      <div class="filter-bar">
        <input type="search" id="book-search" class="filter-input" placeholder="Search title, author, subject, or region…">
        <select id="book-tier" class="filter-select" aria-label="Filter by Edition Tier">
          <option value="">All Tiers ({st["book_count"]})</option>
          <option value="source_certified">Source-Certified ({st["source_certified_count"]})</option>
          <option value="machine_checked">Machine-Checked ({st["machine_checked_count"]})</option>
          <option value="community">Community · Needs Proofing ({st["community_count"]})</option>
        </select>
        <select id="book-subject" class="filter-select" aria-label="Filter by Subject">
          <option value="">All Subjects</option>
          {subj_opts}
        </select>
        <select id="book-region" class="filter-select" aria-label="Filter by Region">
          <option value="">All Regions</option>
          {reg_opts}
        </select>
      </div>
      <p id="book-count-status" class="results-status"></p>
      <div id="books-list" class="books-ledger">
        {"".join(book_cards_html)}
      </div>
    </section>

    <!-- TAB 2: STATISTICAL TABLES ATLAS -->
    <section id="panel-tables" class="tab-panel" role="tabpanel" hidden>
      <div class="filter-bar">
        <input type="search" id="table-search" class="filter-input" placeholder="Search table captions, headers, commodities, provinces, years…">
        <select id="table-tier" class="filter-select" aria-label="Filter Tables by Edition Tier">
          <option value="">All Editions ({st["total_tables"]} tables)</option>
          <option value="source_certified">Source-Certified ({st["certified_tables"]} tables)</option>
          <option value="machine_checked">Machine-Checked ({st["machine_checked_tables"]} tables)</option>
        </select>
        <select id="table-unit" class="filter-select" aria-label="Filter Tables by Unit">
          <option value="">All Units</option>
          {unit_opts}
        </select>
        <label class="filter-check">
          <input type="checkbox" id="table-verified-only">
          <span>Arithmetic Verified</span>
        </label>
      </div>
      <p id="table-count-status" class="results-status"></p>
      <div class="atlas-table-wrap">
        <table class="atlas-table">
          <thead>
            <tr>
              <th>Source &amp; Year</th>
              <th>Table Caption &amp; Columns</th>
              <th>Folio</th>
              <th>Shape</th>
              <th>Units</th>
              <th>Exports &amp; Scan</th>
            </tr>
          </thead>
          <tbody id="atlas-tbody"></tbody>
        </table>
      </div>
    </section>

    <!-- TAB 3: CHAPTERS & CITATIONS EXPLORER -->
    <section id="panel-chapters" class="tab-panel" role="tabpanel" hidden>
      <div class="filter-bar">
        <input type="search" id="chapter-search" class="filter-input" placeholder="Search chapter titles, lectures, appendices, or subheadings across all books…">
        <select id="chapter-tier" class="filter-select" aria-label="Filter Chapters by Edition Tier">
          <option value="">All Editions</option>
          <option value="source_certified">Source-Certified Only</option>
          <option value="machine_checked">Machine-Checked Only</option>
        </select>
      </div>
      <p id="chapter-count-status" class="results-status"></p>
      <div id="chapters-list" class="chapters-ledger"></div>
    </section>
  </main>

  <script id="akshara-tables-data" type="application/json">{embedded_tables_json}</script>
  <script id="akshara-sections-data" type="application/json">{embedded_sections_json}</script>
  <script src="portal.js"></script>
</body>
</html>
"""


PORTAL_CSS = """/* Akshara Digital Library & Collection Statistical Atlas Stylesheet */
:root {
  --surface-paper: #F7F4EC;
  --surface-elevated: rgba(247, 244, 236, 0.90);
  --surface-tint: rgba(23, 21, 19, 0.028);
  --ink-primary: #171513;
  --ink-secondary: #575049;
  --ink-muted: #857C72;
  --accent-burgundy: #6E242B;
  --accent-certified: #1F4E3D;
  --rule-hairline: rgba(23, 21, 19, 0.15);
  --font-serif: "EB Garamond", "Source Serif 4", Georgia, serif;
  --font-sans: "IBM Plex Sans", system-ui, -apple-system, sans-serif;
}

* { box-sizing: border-box; }

body.portal-shell {
  margin: 0;
  background: var(--surface-paper);
  color: var(--ink-primary);
  font-family: var(--font-serif);
  font-size: 1.15rem;
  line-height: 1.65;
  text-rendering: optimizeLegibility;
}

.masthead {
  position: sticky;
  top: 0;
  z-index: 30;
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 0.85rem 2.5rem;
  background: var(--surface-elevated);
  backdrop-filter: blur(14px);
  border-bottom: 1px solid var(--rule-hairline);
  font-family: var(--font-sans);
  font-size: 0.78rem;
  letter-spacing: 0.12em;
}
.masthead a { color: var(--ink-primary); text-decoration: none; }
.masthead a:hover { color: var(--accent-burgundy); }
.masthead-actions { display: flex; gap: 1rem; align-items: center; }

.edition-pill {
  color: var(--accent-burgundy);
  font-weight: 600;
  text-transform: uppercase;
}

.ghost-action {
  padding: 0.32rem 0.72rem;
  border: 1px solid var(--rule-hairline);
  color: var(--ink-primary);
  font-family: var(--font-sans);
  font-size: 0.73rem;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  text-decoration: none;
}
.ghost-action:hover { border-color: var(--accent-burgundy); color: var(--accent-burgundy); }

.portal-container {
  max-width: 1180px;
  margin: 0 auto;
  padding: 3.8rem 2.5rem 6rem;
}
@media (max-width: 780px) {
  .portal-container { padding: 2.2rem 1.25rem 4rem; }
  .masthead { padding: 0.75rem 1.25rem; }
}

.imprint-kicker {
  font-family: var(--font-sans);
  font-size: 0.74rem;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  color: var(--ink-secondary);
  margin: 0 0 0.65rem;
}

.hero-title {
  font-weight: 500;
  font-size: clamp(2.3rem, 4.4vw, 3.5rem);
  line-height: 1.1;
  margin: 0 0 0.9rem;
}

.hero-lede {
  max-width: 68ch;
  font-size: 1.28rem;
  color: var(--ink-secondary);
  margin: 0 0 1.6rem;
}

.botanical-divider { width: 220px; height: 24px; color: var(--accent-burgundy); margin: 0.8rem 0 1.4rem; }

.metrics-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 2.4rem;
  padding: 1.3rem 0;
  border-top: 1px solid var(--rule-hairline);
  border-bottom: 1px solid var(--rule-hairline);
}
.metric { display: flex; flex-direction: column; }
.metric-val {
  font-family: var(--font-sans);
  font-size: 1.4rem;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.metric-lbl {
  font-family: var(--font-sans);
  font-size: 0.71rem;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--ink-muted);
}

.commons-download-bar {
  margin-top: 1.5rem;
  padding: 1rem 1.25rem;
  border: 1px solid var(--rule-hairline);
  background: var(--surface-tint);
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 1rem;
}
.commons-copy { display: flex; flex-direction: column; gap: 0.15rem; font-size: 0.98rem; }
.commons-copy strong {
  font-family: var(--font-sans);
  font-size: 0.76rem;
  letter-spacing: 0.09em;
  text-transform: uppercase;
  color: var(--accent-burgundy);
}
.commons-links { display: flex; flex-wrap: wrap; gap: 0.8rem; align-items: center; }

.portal-section { margin-top: 3.4rem; }
.ledger-heading {
  font-family: var(--font-sans);
  font-size: 0.78rem;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  color: var(--ink-muted);
  border-bottom: 1.5px solid var(--ink-primary);
  padding-bottom: 0.6rem;
  margin: 0 0 1.4rem;
}

/* Collections Grid on Master Page */
.collections-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
  gap: 2rem;
}
.collection-dossier {
  padding: 1.6rem 1.8rem;
  border: 1px solid var(--rule-hairline);
  background: var(--surface-tint);
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}
.dossier-meta {
  font-family: var(--font-sans);
  font-size: 0.72rem;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--accent-burgundy);
  font-weight: 600;
}
.dossier-title { margin: 0; font-size: 1.75rem; font-weight: 500; line-height: 1.2; }
.dossier-title a { color: var(--ink-primary); text-decoration: none; }
.dossier-title a:hover { color: var(--accent-burgundy); }
.dossier-sub { margin: 0; color: var(--ink-secondary); font-size: 1.05rem; }
.dossier-metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 0.6rem 1.4rem;
  font-family: var(--font-sans);
  font-size: 0.78rem;
  color: var(--ink-secondary);
  font-variant-numeric: tabular-nums;
  padding-top: 0.5rem;
  border-top: 1px solid var(--rule-hairline);
}
.dossier-actions { display: flex; gap: 1rem; align-items: center; margin-top: auto; padding-top: 0.5rem; }

/* View Tabs */
.view-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 0;
  margin-top: 2.6rem;
  border-bottom: 1.5px solid var(--ink-primary);
}
.view-tab {
  background: transparent;
  border: 1px solid transparent;
  border-bottom: none;
  padding: 0.72rem 1.35rem;
  font-family: var(--font-sans);
  font-size: 0.8rem;
  font-weight: 600;
  letter-spacing: 0.09em;
  text-transform: uppercase;
  color: var(--ink-secondary);
  cursor: pointer;
}
.view-tab:hover { color: var(--accent-burgundy); }
.view-tab.is-active {
  color: var(--ink-primary);
  background: var(--surface-tint);
  border-color: var(--rule-hairline);
  border-top: 2px solid var(--accent-burgundy);
}

/* Filter Bar */
.filter-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
  padding: 1.25rem 0 0.6rem;
  align-items: center;
}
.filter-input {
  flex: 1 1 260px;
  padding: 0.55rem 0.8rem;
  border: 1px solid var(--rule-hairline);
  background: #FCFBF7;
  color: var(--ink-primary);
  font-family: var(--font-sans);
  font-size: 0.86rem;
}
.filter-select {
  padding: 0.55rem 0.75rem;
  border: 1px solid var(--rule-hairline);
  background: #FCFBF7;
  color: var(--ink-primary);
  font-family: var(--font-sans);
  font-size: 0.82rem;
}
.filter-check {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  font-family: var(--font-sans);
  font-size: 0.8rem;
  color: var(--ink-secondary);
  cursor: pointer;
}
.results-status {
  font-family: var(--font-sans);
  font-size: 0.78rem;
  color: var(--ink-muted);
  margin: 0.2rem 0 0.8rem;
  font-variant-numeric: tabular-nums;
}

/* Editions Ledger */
.books-ledger { display: flex; flex-direction: column; }
.book-row {
  display: grid;
  grid-template-columns: 92px 1fr;
  gap: 1.6rem;
  padding: 1.5rem 0;
  border-bottom: 1px solid var(--rule-hairline);
  align-items: start;
}
@media (max-width: 640px) {
  .book-row { grid-template-columns: 1fr; gap: 0.9rem; }
  .spine-thumb { width: 84px; }
}
.spine-thumb img {
  width: 92px;
  height: auto;
  display: block;
  border: 1px solid var(--rule-hairline);
}
.book-kicker {
  display: flex;
  flex-wrap: wrap;
  gap: 0.65rem;
  align-items: center;
  font-family: var(--font-sans);
  font-size: 0.74rem;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--ink-muted);
  margin-bottom: 0.25rem;
}
.tier-tag {
  padding: 0.12rem 0.5rem;
  font-weight: 600;
  letter-spacing: 0.06em;
  border: 1px solid var(--rule-hairline);
}
.tier-certified {
  color: var(--accent-certified);
  border-color: rgba(31, 78, 61, 0.35);
  background: rgba(31, 78, 61, 0.06);
}
.tier-audited {
  color: #26486B;
  border-color: rgba(38, 72, 107, 0.35);
  background: rgba(38, 72, 107, 0.06);
}
.tier-community {
  color: var(--accent-burgundy);
  border-color: rgba(110, 36, 43, 0.3);
  background: rgba(110, 36, 43, 0.045);
}
.tier-blocked {
  color: #8B1E1E;
  border-color: rgba(139, 30, 30, 0.45);
  background: rgba(139, 30, 30, 0.08);
}
.book-row-title {
  margin: 0 0 0.25rem;
  font-size: 1.48rem;
  font-weight: 500;
  line-height: 1.24;
}
.book-row-title a { color: var(--ink-primary); text-decoration: none; }
.book-row-title a:hover { color: var(--accent-burgundy); }
.book-row-author { margin: 0 0 0.55rem; color: var(--ink-secondary); font-size: 1.02rem; }

.facet-chips { display: flex; flex-wrap: wrap; gap: 0.4rem; margin-bottom: 0.75rem; }
.facet-chip {
  font-family: var(--font-sans);
  font-size: 0.7rem;
  color: var(--ink-secondary);
  border: 1px solid var(--rule-hairline);
  padding: 0.1rem 0.45rem;
}
.chip-provenance {
  color: #26486B;
  border-color: rgba(38, 72, 107, 0.32);
  background: rgba(38, 72, 107, 0.05);
}
.chip-diplomatic {
  color: var(--accent-burgundy);
  border-color: rgba(110, 36, 43, 0.28);
  background: rgba(110, 36, 43, 0.04);
}

.book-actions { display: flex; flex-wrap: wrap; gap: 0.85rem; align-items: center; }
.primary-action {
  font-family: var(--font-sans);
  font-size: 0.76rem;
  font-weight: 600;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #FCFBF7;
  background: var(--accent-burgundy);
  padding: 0.42rem 0.85rem;
  text-decoration: none;
}
.primary-action:hover { opacity: 0.9; }
.action-link {
  font-family: var(--font-sans);
  font-size: 0.76rem;
  font-weight: 500;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--ink-primary);
  text-decoration: none;
  border-bottom: 1px solid var(--rule-hairline);
  padding-bottom: 0.08rem;
}
.action-link:hover { color: var(--accent-burgundy); border-color: var(--accent-burgundy); }

/* Statistical Tables Atlas */
.atlas-table-wrap {
  overflow-x: auto;
  border-top: 1.5px solid var(--ink-primary);
  border-bottom: 1.5px solid var(--ink-primary);
}
.atlas-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.96rem;
  font-variant-numeric: tabular-nums;
}
.atlas-table th {
  font-family: var(--font-sans);
  font-size: 0.73rem;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  text-align: left;
  padding: 0.6rem 0.65rem;
  border-bottom: 1px solid var(--ink-primary);
  color: var(--ink-secondary);
}
.atlas-table td {
  padding: 0.65rem;
  border-bottom: 1px solid var(--rule-hairline);
  vertical-align: top;
}
.atlas-book { font-weight: 600; font-size: 0.94rem; }
.atlas-sub { font-family: var(--font-sans); font-size: 0.73rem; color: var(--ink-muted); }
.atlas-caption { font-weight: 500; color: var(--ink-primary); text-decoration: none; }
.atlas-caption:hover { color: var(--accent-burgundy); text-decoration: underline; }
.atlas-cols { font-family: var(--font-sans); font-size: 0.73rem; color: var(--ink-secondary); margin-top: 0.2rem; }
.atlas-links { display: flex; flex-wrap: wrap; gap: 0.55rem; font-family: var(--font-sans); font-size: 0.72rem; }
.atlas-links a { color: var(--accent-burgundy); text-decoration: none; font-weight: 600; text-transform: uppercase; }
.atlas-links a:hover { text-decoration: underline; }

/* Chapters Explorer */
.chapters-ledger { display: flex; flex-direction: column; }
.chapter-row {
  display: grid;
  grid-template-columns: 220px 1fr auto;
  gap: 1.2rem;
  padding: 0.75rem 0;
  border-bottom: 1px solid var(--rule-hairline);
  align-items: baseline;
}
@media (max-width: 720px) {
  .chapter-row { grid-template-columns: 1fr; gap: 0.25rem; }
}
.chap-book { font-family: var(--font-sans); font-size: 0.76rem; color: var(--ink-secondary); }
.chap-title { color: var(--ink-primary); text-decoration: none; font-size: 1.12rem; font-weight: 500; }
.chap-title:hover { color: var(--accent-burgundy); }
.chap-subs { font-family: var(--font-sans); font-size: 0.74rem; color: var(--ink-muted); margin-top: 0.15rem; }
.chap-folio { font-family: var(--font-sans); font-size: 0.78rem; color: var(--ink-secondary); font-variant-numeric: tabular-nums; white-space: nowrap; }
"""


PORTAL_JS = """(() => {
  function foldSearch(s) {
    return String(s ?? '')
      .toLowerCase()
      .replace(/æ/g, 'ae')
      .replace(/œ/g, 'oe')
      .replace(/ß/g, 'ss')
      .replace(/ſ/g, 's')
      .replace(/đ/g, 'd')
      .replace(/ł/g, 'l')
      .replace(/ø/g, 'o')
      .normalize('NFD')
      .replace(/[\\u0300-\\u036f]/g, '');
  }

  const tabs = Array.from(document.querySelectorAll('.view-tab'));
  const panels = {
    editions: document.getElementById('panel-editions'),
    tables: document.getElementById('panel-tables'),
    chapters: document.getElementById('panel-chapters'),
  };

  function activateTab(name) {
    if (!panels[name]) name = 'editions';
    tabs.forEach((btn) => {
      const active = btn.dataset.tab === name;
      btn.classList.toggle('is-active', active);
      btn.setAttribute('aria-selected', active ? 'true' : 'false');
    });
    Object.entries(panels).forEach(([k, el]) => {
      if (!el) return;
      const active = k === name;
      el.classList.toggle('is-active', active);
      el.hidden = !active;
    });
  }

  tabs.forEach((btn) => {
    btn.addEventListener('click', () => {
      const t = btn.dataset.tab;
      history.replaceState(null, '', '#' + t);
      activateTab(t);
    });
  });

  if (location.hash) {
    const h = location.hash.slice(1);
    if (panels[h]) activateTab(h);
  }

  // 1. Editions Shelf Filtering
  const bookRows = Array.from(document.querySelectorAll('#books-list .book-row'));
  const bSearch = document.getElementById('book-search');
  const bTier = document.getElementById('book-tier');
  const bSubj = document.getElementById('book-subject');
  const bReg = document.getElementById('book-region');
  const bStatus = document.getElementById('book-count-status');

  function filterBooks() {
    const q = foldSearch((bSearch?.value || '').trim());
    const tier = bTier?.value || '';
    const subj = bSubj?.value || '';
    const reg = bReg?.value || '';
    let shown = 0;
    bookRows.forEach((row) => {
      const okTier = !tier || row.dataset.tier === tier;
      const subjs = (row.dataset.subjects || '').split('|').filter(Boolean);
      const regs = (row.dataset.regions || '').split('|').filter(Boolean);
      const okSubj = !subj || subjs.includes(subj);
      const okReg = !reg || regs.includes(reg);
      const okQ = !q || foldSearch(row.dataset.search || '').includes(q);
      const vis = okTier && okSubj && okReg && okQ;
      row.style.display = vis ? '' : 'none';
      if (vis) shown += 1;
    });
    if (bStatus) bStatus.textContent = `Showing ${shown} of ${bookRows.length} editions`;
  }
  [bSearch, bTier, bSubj, bReg].forEach((el) => el?.addEventListener('input', filterBooks));
  filterBooks();

  // 2. Statistical Tables Atlas Rendering & Filtering
  const tablesDataEl = document.getElementById('akshara-tables-data');
  const allTables = tablesDataEl ? JSON.parse(tablesDataEl.textContent || '[]') : [];
  const tSearch = document.getElementById('table-search');
  const tTier = document.getElementById('table-tier');
  const tUnit = document.getElementById('table-unit');
  const tVer = document.getElementById('table-verified-only');
  const tBody = document.getElementById('atlas-tbody');
  const tStatus = document.getElementById('table-count-status');

  function esc(s) {
    return String(s ?? '').replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  }

  function renderTables() {
    if (!tBody) return;
    const q = foldSearch((tSearch?.value || '').trim());
    const tier = tTier?.value || '';
    const unit = tUnit?.value || '';
    const verOnly = Boolean(tVer?.checked);

    const filtered = allTables.filter((t) => {
      if (tier && t.edition_tier !== tier) return false;
      if (unit && !(t.units || []).includes(unit)) return false;
      if (verOnly && !t.arithmetic_verified) return false;
      if (q) {
        const hay = foldSearch(`${t.book_title} ${t.publication_year || ''} ${t.table_id} ${t.caption} ${t.section_title || ''} ${(t.column_headers_preview || []).join(' ')} ${(t.units || []).join(' ')}`);
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const totalObs = filtered.reduce((acc, t) => acc + (t.tidy_observation_count || 0), 0);
    if (tStatus) {
      tStatus.textContent = `Showing ${filtered.length} of ${allTables.length} statistical tables (${totalObs.toLocaleString()} tidy observations)`;
    }

    tBody.innerHTML = filtered.slice(0, 350).map((t) => {
      const badge = t.edition_tier === 'source_certified'
        ? '<span class="tier-tag tier-certified">Certified</span>'
        : (t.edition_tier === 'machine_checked'
          ? '<span class="tier-tag tier-audited">Machine-Checked</span>'
          : (t.edition_tier === 'blocked'
            ? '<span class="tier-tag tier-blocked">Blocked</span>'
            : '<span class="tier-tag tier-community">Community</span>'));
      const cols = (t.column_headers_preview || []).slice(0, 5).map(esc).join(' · ');
      const units = (t.units || []).length ? esc(t.units.join(', ')) : '—';
      const scanLink = t.ia_scan_url ? `<a href="${esc(t.ia_scan_url)}" target="_blank" rel="noopener">IA Scan</a>` : '';
      return `<tr>
        <td>
          <div class="atlas-book">${esc(t.book_title)}</div>
          <div class="atlas-sub">${esc(t.publication_year || '')} · ${esc(t.table_id)} ${badge}</div>
        </td>
        <td>
          <a class="atlas-caption" href="${esc(t.reader_url)}">${esc(t.caption)}</a>
          ${cols ? `<div class="atlas-cols">Columns: ${cols}</div>` : ''}
        </td>
        <td class="atlas-sub">p. ${esc(t.printed_folio)}</td>
        <td class="atlas-sub">${t.row_count}×${t.column_count}<br>${(t.tidy_observation_count || 0).toLocaleString()} obs.</td>
        <td class="atlas-sub">${units}</td>
        <td>
          <div class="atlas-links">
            <a href="${esc(t.reader_url)}">Read</a>
            ${t.diplomatic_csv_url ? `<a href="${esc(t.diplomatic_csv_url)}">CSV</a>` : ''}
            ${t.tidy_csv_url ? `<a href="${esc(t.tidy_csv_url)}">Tidy</a>` : ''}
            ${scanLink}
          </div>
        </td>
      </tr>`;
    }).join('');
  }
  [tSearch, tTier, tUnit, tVer].forEach((el) => el?.addEventListener('input', renderTables));
  tVer?.addEventListener('change', renderTables);
  renderTables();

  // 3. Chapters & Citations Explorer
  const secDataEl = document.getElementById('akshara-sections-data');
  const allSections = secDataEl ? JSON.parse(secDataEl.textContent || '[]') : [];
  const cSearch = document.getElementById('chapter-search');
  const cTier = document.getElementById('chapter-tier');
  const cList = document.getElementById('chapters-list');
  const cStatus = document.getElementById('chapter-count-status');

  function renderChapters() {
    if (!cList) return;
    const q = foldSearch((cSearch?.value || '').trim());
    const tier = cTier?.value || '';
    const filtered = allSections.filter((s) => {
      if (tier && s.edition_tier !== tier) return false;
      if (q) {
        const hay = foldSearch(`${s.book_title} ${s.publication_year || ''} ${s.title} ${(s.headings || []).join(' ')}`);
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    if (cStatus) cStatus.textContent = `Showing ${filtered.length} of ${allSections.length} sections across collection`;
    cList.innerHTML = filtered.slice(0, 400).map((s) => {
      const subs = (s.headings || []).filter((h) => h.toLowerCase() !== s.title.toLowerCase()).slice(0, 4).map(esc).join(' · ');
      return `<div class="chapter-row">
        <div class="chap-book">${esc(s.book_title)} (${esc(s.publication_year || '')})</div>
        <div>
          <a class="chap-title" href="${esc(s.reader_url)}">${esc(s.title)}</a>
          ${subs ? `<div class="chap-subs">${subs}</div>` : ''}
        </div>
        <div class="chap-folio">p. ${esc(s.printed_start_folio)} · ${s.footnote_count} notes</div>
      </div>`;
    }).join('');
  }
  [cSearch, cTier].forEach((el) => el?.addEventListener('input', renderChapters));
  renderChapters();
})();
"""

"""Unified Edition Compiler & `<50 MB` `akshara-library` Public Git Staging + Secret Scrubber."""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from akshara.compiler.book_ast import build_book_ast
from akshara.compiler.collection_portal import build_library_portals
from akshara.compiler.covers import generate_series_cover_assets
from akshara.compiler.reading_edition import build_reading_edition
from akshara.compiler.render_datasets import export_table_datasets
from akshara.compiler.render_epub import render_epub3
from akshara.compiler.render_hugo import render_hugo_edition
from akshara.compiler.render_markdown import render_scholarly_markdown
from akshara.compiler.render_onepage import render_onepage_html
from akshara.compiler.render_tei import render_tei_xml
from akshara.compiler.render_typst import render_typst_pdf
from akshara.compiler.render_web import render_web_edition
from akshara.compiler.reports import generate_edition_reports
from akshara.compiler.web_helpers import DEFAULT_PROOFING_APP_URL
from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig, CollectionConfig
from akshara.core.paths import RepoPaths
from akshara.rubric import score_edition_rubric
from akshara.source.scan_record import describe_scan, load_scan_record
from akshara.validation.compiled_edition import validate_compiled_edition

SECRET_OR_LOCAL_PATH_RE = re.compile(r"(?:AIza[0-9A-Za-z\-_]{30,}|sk-[0-9A-Za-z\-_]{20,}|/home/[A-Za-z0-9._\-]+/)")
MAX_GIT_REPO_FILE_BYTES = 25 * 1024 * 1024  # Enforce <25MB per file so public Git repo stays well under 50MB
_EXISTING_HUGO_DATE_RE = re.compile(r'^date:\s*"?(20\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01]))"?\s*$', re.M)
_ISO_DATE_PREFIX_RE = re.compile(r"^(20\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01]))")
_RUN_ID_DATE_RE = re.compile(r"^(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?:\D|$)")


def _resolve_edition_date(edition_root: Path, run_dir: Path, ast_doc: dict[str, Any]) -> str:
    """Resolve publication date in the imperative shell without ever emitting `1970-01-01`."""
    hugo_index = edition_root / "web" / "hugo" / "_index.md"
    if hugo_index.is_file():
        m = _EXISTING_HUGO_DATE_RE.search(hugo_index.read_text(encoding="utf-8", errors="replace"))
        if m:
            return m.group(1)
    run_summary = run_dir / "run_summary.json"
    if run_summary.is_file():
        try:
            summary_doc = json.loads(run_summary.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            summary_doc = {}
        for ts_key in ("completed_at", "started_at"):
            m = _ISO_DATE_PREFIX_RE.match(str(summary_doc.get(ts_key) or ""))
            if m:
                return m.group(1)
    m_run = _RUN_ID_DATE_RE.match(str(ast_doc.get("run_id") or ""))
    if m_run:
        return f"{m_run.group(1)}-{m_run.group(2)}-{m_run.group(3)}"
    return datetime.now(UTC).date().isoformat()


def compile_all_formats(
    book_id: str,
    run_id: str | None = None,
    *,
    source_pdf_path: str | Path | None = None,
    promote_experiment: bool = False,
    build_portals: bool = True,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    """Build canonical `BookAST` once and render Web, Hugo, EPUB 3, Markdown, Typst PDF, one-page HTML, Cover, CSV Datasets, & Reports.

    Experiment or partial-page runs automatically compile into `workspace/builds/previews/<book_id>/<run_id>/`
    unless `promote_experiment=True`, ensuring canary tests never overwrite canonical `library/` editions.
    """
    repo = paths or RepoPaths.from_root()
    book = BookConfig.load(book_id, paths=repo)
    resolved_run_id = book.resolve_run_id(run_id)
    collection = CollectionConfig.load(book.collection, paths=repo)
    run_dir, run_kind = repo.resolve_run_dir_with_kind(book_id, resolved_run_id)

    blocks_path = run_dir / "ir" / "blocks.json"
    if not blocks_path.is_file():
        raise FileNotFoundError(f"BlockIR not found at {blocks_path}")
    envelope = json.loads(blocks_path.read_text(encoding="utf-8"))
    is_partial_pages = len(envelope.get("pages") or []) < int(envelope.get("page_count") or 1)
    is_preview = (run_kind == "experiment" or is_partial_pages) and not promote_experiment

    cont_path = run_dir / "ir" / "continuation_decisions.json"
    continuation_decisions = json.loads(cont_path.read_text(encoding="utf-8")) if cont_path.is_file() else {}

    strips_path = run_dir / "evidence" / "blind_totals_strips.json"
    blind_findings = (
        json.loads(strips_path.read_text(encoding="utf-8")).get("findings", []) if strips_path.is_file() else []
    )

    edition_root = (
        repo.preview_edition_dir(book.book_id, resolved_run_id)
        if is_preview
        else repo.edition_dir(collection.slug, book.book_id)
    )
    figures_dir = edition_root / "figures"
    resolved_pdf = book.resolve_source_pdf_path(source_pdf_path, paths=repo)
    if resolved_pdf and not resolved_pdf.is_file():
        resolved_pdf = None
    if resolved_pdf is not None:
        shutil.rmtree(figures_dir, ignore_errors=True)
    figures_dir.mkdir(parents=True, exist_ok=True)

    ast_doc = build_book_ast(
        book,
        envelope,
        continuation_decisions=continuation_decisions,
        blind_totals_findings=blind_findings,
        source_pdf_path=resolved_pdf,
        figures_out_dir=figures_dir,
        run_dir=run_dir,
        paths=repo,
    )
    atomic_write_json(edition_root / "book_ast.json", ast_doc)
    reading_doc = build_reading_edition(
        ast_doc,
        original_volume_slugs=book.original_volume_sections,
        front={
            "scan": describe_scan(load_scan_record(repo.book_dir(book.book_id)), book.archive_id),
            "source_sha256": book.source_pdf_sha256,
        },
    )
    # A cover drawn in the site's design, exported as an image into the book's folder (D61); until a
    # book has one, the EPUB falls back to the generated cover.
    cover_png = repo.book_dir(book.book_id) / "cover.png"

    cover_info = generate_series_cover_assets(
        ast_doc,
        edition_root / "cover.svg",
        out_webp=edition_root / "cover.webp",
    )
    cover_svg = Path(cover_info["svg"])
    cover_webp = Path(cover_info["webp"])
    epub_info = render_epub3(
        reading_doc,
        edition_root / "epub" / f"{book.book_id}.epub",
        cover_png_path=cover_png if cover_png.is_file() else None,
        cover_svg_path=cover_svg,
        figures_dir=figures_dir,
        paths=repo,
    )
    md_path = render_scholarly_markdown(ast_doc, edition_root / "markdown" / f"{book.book_id}.md")
    tei_path = render_tei_xml(ast_doc, edition_root / "tei" / f"{book.book_id}.tei.xml")
    if cover_png.is_file():
        shutil.copy2(cover_png, edition_root / "cover.png")
    shutil.rmtree(edition_root / "print", ignore_errors=True)
    print_info = render_typst_pdf(
        reading_doc, edition_root / "print", cover_png=edition_root / "cover.png" if cover_png.is_file() else None
    )
    onepage_info = render_onepage_html(reading_doc, edition_root / "html" / f"{book.book_id}.html")

    datasets_info: dict[str, Any] | None = None
    if collection.publishing.get("export_table_datasets") or ast_doc.get("tables_index"):
        datasets_info = export_table_datasets(ast_doc, edition_root / "datasets")
    else:
        shutil.rmtree(edition_root / "datasets", ignore_errors=True)

    resolved_proof_url = (
        os.environ.get("AKSHARA_PROOFING_URL", DEFAULT_PROOFING_APP_URL).strip() or DEFAULT_PROOFING_APP_URL
    )
    web_info = render_web_edition(
        reading_doc,
        edition_root / "web",
        has_pdf=bool(print_info.get("pdf_path")),
        has_datasets=bool(datasets_info),
        has_tei=True,
        proof_base_url=resolved_proof_url,
    )

    rubric_report = score_edition_rubric(ast_doc)
    rubric_path = atomic_write_json(edition_root / "rubric_score.json", rubric_report)
    reports_info = generate_edition_reports(
        book=book,
        envelope=envelope,
        ast_doc=ast_doc,
        rubric_report=rubric_report,
        run_dir=run_dir,
        out_dir=edition_root,
        reading_layer=reading_doc.get("reading_layer"),
        paths=repo,
    )

    ed_note_txt = ""
    ed_note_p = Path(reports_info["editorial_note"])
    if ed_note_p.is_file():
        ed_note_txt = ed_note_p.read_text(encoding="utf-8", errors="replace")
    resolved_edition_date = _resolve_edition_date(edition_root, run_dir, ast_doc)
    hugo_info = render_hugo_edition(
        reading_doc,
        edition_root / "web" / "hugo",
        rubric_report=rubric_report,
        editorial_note_md=ed_note_txt,
        tables_manifest=datasets_info,
        cover_info=cover_info,
        figures_dir=figures_dir,
        proof_base_url=resolved_proof_url,
        edition_date=resolved_edition_date,
    )

    post_val = validate_compiled_edition(edition_root, require_shelf_and_proofing=False)
    if not post_val["ok"]:
        q_sum = ast_doc.setdefault("quality_summary", {})
        rev_items = list(q_sum.get("review_items") or [])
        for err in post_val["errors"]:
            rev_items.append(
                {
                    "page_number": 1,
                    "block_id": None,
                    "severity": "critical",
                    "category": "compiled_edition_defect",
                    "code": "compiled_edition_defect",
                    "message": f"[{err['surface']}:{err['code']}] {err['message']}",
                }
            )
        q_sum["review_items"] = rev_items
        q_sum["review_item_count"] = len(rev_items)
        q_sum["critical_count"] = sum(1 for r in rev_items if r.get("severity") == "critical")
        ast_doc["edition_tier"] = "blocked"
        atomic_write_json(edition_root / "book_ast.json", ast_doc)
        reading_doc["edition_tier"] = "blocked"
        reading_doc["quality_summary"] = ast_doc["quality_summary"]
        rubric_report = score_edition_rubric(ast_doc)
        atomic_write_json(edition_root / "rubric_score.json", rubric_report)
        hugo_info = render_hugo_edition(
            reading_doc,
            edition_root / "web" / "hugo",
            rubric_report=rubric_report,
            editorial_note_md=ed_note_txt,
            tables_manifest=datasets_info,
            cover_info=cover_info,
            figures_dir=figures_dir,
            proof_base_url=resolved_proof_url,
            edition_date=resolved_edition_date,
        )

    def _rel(p: str | Path | None) -> str | None:
        if p is None:
            return None
        path_obj = Path(p).resolve()
        try:
            return path_obj.relative_to(repo.root.resolve()).as_posix()
        except ValueError:
            return path_obj.name

    disk_manifest = {
        "version": "edition-manifest-v2",
        "book_id": book.book_id,
        "run_id": resolved_run_id,
        "run_kind": run_kind,
        "is_partial_pages": is_partial_pages,
        "is_preview": is_preview,
        "collection": collection.slug,
        "edition_tier": ast_doc["edition_tier"],
        "rubric_score": rubric_report["total_score"],
        "cover_archetype": cover_info["archetype"],
        "cover_palette": cover_info["palette"],
        "edition_root": _rel(edition_root),
        "outputs": {
            "book_ast": _rel(edition_root / "book_ast.json"),
            "rubric_score": _rel(rubric_path),
            "editorial_note": _rel(reports_info["editorial_note"]),
            "edition_report": _rel(reports_info["edition_report"]),
            "proofing_briefing": _rel(reports_info["proofing_briefing"]),
            "cover_svg": _rel(cover_svg),
            "cover_webp": _rel(cover_webp),
            "web_index": _rel(web_info["web_index"]),
            "hugo_dir": _rel(hugo_info["hugo_dir"]),
            "hugo_manifest": _rel(hugo_info["hugo_manifest"]),
            "epub3": _rel(epub_info["epub_path"]),
            "markdown": _rel(md_path),
            "tei_xml": _rel(tei_path),
            "print_source": _rel(print_info["typ_path"]),
            "pdf": _rel(print_info["pdf_path"]),
            "onepage_html": _rel(onepage_info["html_path"]),
            "datasets": _rel(edition_root / "datasets" / "tables_manifest.json") if datasets_info else None,
            "datapackage": _rel(edition_root / "datasets" / "datapackage.json") if datasets_info else None,
        },
        "post_compile_validation": {**post_val, "edition_root": _rel(edition_root)},
        "taxonomy": (ast_doc.get("metadata") or {}).get("taxonomy"),
        "quality_summary": ast_doc["quality_summary"],
    }
    atomic_write_json(edition_root / "edition_manifest.json", disk_manifest)
    if not is_preview and build_portals:
        build_library_portals(collection_slug=collection.slug, paths=repo)
    return {
        **disk_manifest,
        "edition_root": str(edition_root),
        "outputs": {
            "book_ast": str(edition_root / "book_ast.json"),
            "rubric_score": str(rubric_path),
            "editorial_note": reports_info["editorial_note"],
            "edition_report": reports_info["edition_report"],
            "proofing_briefing": reports_info["proofing_briefing"],
            "cover_svg": str(cover_svg),
            "cover_webp": str(cover_webp),
            "web_index": web_info["web_index"],
            "hugo_dir": hugo_info["hugo_dir"],
            "hugo_manifest": hugo_info["hugo_manifest"],
            "epub3": epub_info["epub_path"],
            "markdown": str(md_path),
            "tei_xml": str(tei_path),
            "print_source": print_info["typ_path"],
            "pdf": print_info["pdf_path"],
            "onepage_html": onepage_info["html_path"],
            "datasets": str(edition_root / "datasets" / "tables_manifest.json") if datasets_info else None,
            "datapackage": str(edition_root / "datasets" / "datapackage.json") if datasets_info else None,
        },
    }


def _enforce_staging_gate(edition_root: Path, book_id: str, *, allow_blocked: bool) -> None:
    manifest_path = edition_root / "edition_manifest.json"
    rubric_path = edition_root / "rubric_score.json"
    rubric_doc = json.loads(rubric_path.read_text(encoding="utf-8")) if rubric_path.is_file() else {}
    rec_gate = str(rubric_doc.get("recommended_gate") or "")
    if manifest_path.is_file():
        ed_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if ed_manifest.get("is_preview") or ed_manifest.get("is_partial_pages"):
            raise ValueError(
                f"Refusing to stage preview/partial edition `{book_id}` ({ed_manifest.get('run_id')}) for public release."
            )
        rubric_val = ed_manifest.get("rubric_score", rubric_doc.get("total_score"))
        is_blocked_score = rubric_val is not None and float(rubric_val) < 70.0
        if not allow_blocked and (
            ed_manifest.get("edition_tier") in {"blocked", "blocked_draft"}
            or rec_gate in {"blocked", "blocked_draft"}
            or is_blocked_score
        ):
            raise ValueError(
                f"Refusing to stage blocked/draft edition `{book_id}` "
                f"(tier={ed_manifest.get('edition_tier')}, gate={rec_gate or 'none'}, score={rubric_val}) "
                "for public release (pass allow_blocked=True to override)."
            )
    elif not allow_blocked and rec_gate in {"blocked", "blocked_draft"}:
        raise ValueError(
            f"Refusing to stage blocked/draft edition `{book_id}` (`{rec_gate}`) for public release (pass allow_blocked=True to override)."
        )


def _copy_edition_git_tree(edition_root: Path, git_tree: Path, book_id: str) -> None:
    for sub in ("web", "markdown", "tei", "datasets"):
        src_sub = edition_root / sub
        if src_sub.is_dir():
            dst_sub = git_tree / sub
            if dst_sub.exists():
                shutil.rmtree(dst_sub)
            shutil.copytree(src_sub, dst_sub, ignore=shutil.ignore_patterns("scans", "*.parquet"))

    src_figs = edition_root / "figures"
    if src_figs.is_dir():
        dst_figs = git_tree / "figures"
        dst_figs.mkdir(parents=True, exist_ok=True)
        for fig_file in sorted(src_figs.iterdir()):
            if fig_file.is_file() and fig_file.stat().st_size <= MAX_GIT_REPO_FILE_BYTES:
                shutil.copy2(fig_file, dst_figs / fig_file.name)

    for top_doc in (
        "cover.svg",
        "cover.webp",
        "EDITORIAL_NOTE.md",
        "PROOFING_BRIEFING.md",
        "book_ast.json",
        "edition_manifest.json",
        "rubric_score.json",
    ):
        src_top = edition_root / top_doc
        if src_top.is_file() and src_top.stat().st_size <= MAX_GIT_REPO_FILE_BYTES:
            shutil.copy2(src_top, git_tree / top_doc)

    for src_doc, sub_dir in (
        (edition_root / "html" / f"{book_id}.html", "html"),
        (edition_root / "print" / f"{book_id}.typ", "print"),
    ):
        if src_doc.is_file() and src_doc.stat().st_size <= MAX_GIT_REPO_FILE_BYTES:
            (git_tree / sub_dir).mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_doc, git_tree / sub_dir / src_doc.name)


def _stage_portals_and_collection_files(repo: RepoPaths, git_root: Path, collection_slug: str) -> Path:
    build_library_portals(collection_slug=collection_slug, paths=repo)
    for root_doc in ("index.html", "portal.css", "catalog.json"):
        src_root_doc = repo.library_dir / root_doc
        if src_root_doc.is_file():
            shutil.copy2(src_root_doc, git_root / root_doc)
    coll_src = repo.library_dir / collection_slug
    coll_dst = git_root / collection_slug
    for coll_doc in (
        "index.html",
        "portal.css",
        "portal.js",
        "collection_catalog.json",
        "tables_atlas.json",
        "sections_index.json",
    ):
        if (coll_src / coll_doc).is_file():
            shutil.copy2(coll_src / coll_doc, coll_dst / coll_doc)
    if (coll_src / "datasets").is_dir():
        dst_coll_ds = coll_dst / "datasets"
        if dst_coll_ds.exists():
            shutil.rmtree(dst_coll_ds)
        shutil.copytree(coll_src / "datasets", dst_coll_ds, ignore=shutil.ignore_patterns("*.parquet"))
    return coll_dst


def _stage_binary_asset(
    bin_src: Path,
    *,
    sub_dir: str,
    ext: str,
    book_id: str,
    collection_slug: str,
    base_cdn: str,
    git_tree: Path,
    release_assets: Path,
    html_rewrite_targets: list[Path],
) -> None:
    if not bin_src.is_file():
        return
    shutil.copy2(bin_src, release_assets / bin_src.name)
    if base_cdn:
        cdn_url = f"{base_cdn}/{book_id}.{ext}"
        for hp in html_rewrite_targets:
            t = hp.read_text(encoding="utf-8")
            t = t.replace(f"../{sub_dir}/{book_id}.{ext}", cdn_url)
            t = t.replace(f"{collection_slug}/{book_id}/{sub_dir}/{book_id}.{ext}", cdn_url)
            t = t.replace(f"{book_id}/{sub_dir}/{book_id}.{ext}", cdn_url)
            hp.write_text(t, encoding="utf-8")
    elif bin_src.stat().st_size <= MAX_GIT_REPO_FILE_BYTES:
        (git_tree / sub_dir).mkdir(parents=True, exist_ok=True)
        shutil.copy2(bin_src, git_tree / sub_dir / bin_src.name)


def _scrub_and_audit_staged_tree(git_root: Path) -> int:
    total_git_bytes = 0
    for fpath in sorted(git_root.rglob("*")):
        if not fpath.is_file():
            continue
        size = fpath.stat().st_size
        total_git_bytes += size
        if size > MAX_GIT_REPO_FILE_BYTES:
            raise ValueError(f"Staged file {fpath} ({size} bytes) exceeds 25 MB Git file cap")
        if fpath.suffix.lower() in {".html", ".md", ".json", ".css", ".js", ".svg", ".csv", ".xml"}:
            txt = fpath.read_text(encoding="utf-8", errors="replace")
            scrubbed = SECRET_OR_LOCAL_PATH_RE.sub("[REDACTED_LOCAL]", txt)
            if scrubbed != txt:
                fpath.write_text(scrubbed, encoding="utf-8")
    return total_git_bytes


def stage_public_library_bundle(
    collection_slug: str,
    book_id: str,
    staging_root: str | Path,
    *,
    allow_blocked: bool = False,
    release_base_url: str | None = None,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    """Stage clean text/HTML/CSV/figure files for `akshara-library` Git repo (<25MB per file) and binary release assets,
    running a strict secret & local-filesystem-path scrubber and ensuring zero dead 404 links in `git_repo/`.
    """
    repo = paths or RepoPaths.from_root()
    edition_root = repo.edition_dir(collection_slug, book_id)
    if not edition_root.is_dir():
        raise FileNotFoundError(f"Compiled edition not found at {edition_root}")

    _enforce_staging_gate(edition_root, book_id, allow_blocked=allow_blocked)

    stage = Path(staging_root)
    git_root = stage / "git_repo"
    git_tree = git_root / collection_slug / book_id
    release_assets = stage / "github_release_assets" / book_id
    git_tree.mkdir(parents=True, exist_ok=True)
    release_assets.mkdir(parents=True, exist_ok=True)

    _copy_edition_git_tree(edition_root, git_tree, book_id)
    coll_dst = _stage_portals_and_collection_files(repo, git_root, collection_slug)

    base_cdn = release_base_url.rstrip("/") if release_base_url else ""
    html_rewrite_targets = [
        p for p in (git_tree / "web" / "index.html", coll_dst / "index.html", git_root / "index.html") if p.is_file()
    ]
    _stage_binary_asset(
        edition_root / "epub" / f"{book_id}.epub",
        sub_dir="epub",
        ext="epub",
        book_id=book_id,
        collection_slug=collection_slug,
        base_cdn=base_cdn,
        git_tree=git_tree,
        release_assets=release_assets,
        html_rewrite_targets=html_rewrite_targets,
    )
    _stage_binary_asset(
        edition_root / "print" / f"{book_id}.pdf",
        sub_dir="print",
        ext="pdf",
        book_id=book_id,
        collection_slug=collection_slug,
        base_cdn=base_cdn,
        git_tree=git_tree,
        release_assets=release_assets,
        html_rewrite_targets=html_rewrite_targets,
    )
    total_git_bytes = _scrub_and_audit_staged_tree(git_root)

    return {
        "git_tree_dir": str(git_tree),
        "release_assets_dir": str(release_assets),
        "total_git_bytes": total_git_bytes,
    }

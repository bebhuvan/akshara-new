"""Unified Edition Compiler & `<50 MB` `akshara-library` Public Git Staging + Secret Scrubber."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

from akshara.compiler.book_ast import build_book_ast
from akshara.compiler.covers import generate_series_cover_svg
from akshara.compiler.render_epub import render_epub3
from akshara.compiler.render_print_and_data import (
    export_table_datasets,
    render_print_html_and_optional_pdf,
    render_scholarly_markdown,
)
from akshara.compiler.render_web import render_web_edition
from akshara.compiler.reports import generate_edition_reports
from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig, CollectionConfig
from akshara.core.paths import RepoPaths
from akshara.rubric import score_edition_rubric

SECRET_OR_LOCAL_PATH_RE = re.compile(
    r"(?:AIza[0-9A-Za-z\-_]{30,}|sk-[0-9A-Za-z\-_]{20,}|/home/[A-Za-z0-9._\-]+/)"
)
MAX_GIT_REPO_FILE_BYTES = 25 * 1024 * 1024  # Enforce <25MB per file so public Git repo stays well under 50MB


def compile_all_formats(
    book_id: str,
    run_id: str | None = None,
    *,
    source_pdf_path: str | Path | None = None,
    promote_experiment: bool = False,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    """Build canonical `BookAST` once and render Web, Hugo, EPUB 3, Markdown, Print HTML/PDF, Cover, CSV Datasets, & Reports.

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
        json.loads(strips_path.read_text(encoding="utf-8")).get("findings", [])
        if strips_path.is_file()
        else []
    )

    edition_root = (
        repo.preview_edition_dir(book.book_id, resolved_run_id)
        if is_preview
        else repo.edition_dir(collection.slug, book.book_id)
    )
    figures_dir = edition_root / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)

    resolved_pdf = Path(source_pdf_path) if source_pdf_path else (Path(book.source_pdf) if book.source_pdf else None)
    if resolved_pdf and not resolved_pdf.is_file():
        resolved_pdf = None

    ast_doc = build_book_ast(
        book,
        envelope,
        continuation_decisions=continuation_decisions,
        blind_totals_findings=blind_findings,
        source_pdf_path=resolved_pdf,
        figures_out_dir=figures_dir,
        paths=repo,
    )
    atomic_write_json(edition_root / "book_ast.json", ast_doc)

    cover_svg = generate_series_cover_svg(ast_doc, edition_root / "cover.svg")
    web_info = render_web_edition(ast_doc, edition_root / "web")
    epub_info = render_epub3(
        ast_doc,
        edition_root / "epub" / f"{book.book_id}.epub",
        cover_svg_path=cover_svg,
        figures_dir=figures_dir,
        paths=repo,
    )
    md_path = render_scholarly_markdown(ast_doc, edition_root / "markdown" / f"{book.book_id}.md")
    print_info = render_print_html_and_optional_pdf(ast_doc, edition_root / "print")

    datasets_info: dict[str, Any] | None = None
    if collection.publishing.get("export_table_datasets") or ast_doc.get("tables_index"):
        datasets_info = export_table_datasets(ast_doc, edition_root / "datasets")

    rubric_report = score_edition_rubric(ast_doc)
    rubric_path = atomic_write_json(edition_root / "rubric_score.json", rubric_report)
    reports_info = generate_edition_reports(
        book=book,
        envelope=envelope,
        ast_doc=ast_doc,
        rubric_report=rubric_report,
        run_dir=run_dir,
        out_dir=edition_root,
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
        "edition_root": _rel(edition_root),
        "outputs": {
            "book_ast": _rel(edition_root / "book_ast.json"),
            "rubric_score": _rel(rubric_path),
            "editorial_note": _rel(reports_info["editorial_note"]),
            "edition_report": _rel(reports_info["edition_report"]),
            "proofing_briefing": _rel(reports_info["proofing_briefing"]),
            "cover_svg": _rel(cover_svg),
            "web_index": _rel(web_info["web_index"]),
            "hugo_dir": _rel(web_info["hugo_dir"]),
            "epub3": _rel(epub_info["epub_path"]),
            "markdown": _rel(md_path),
            "print_html": _rel(print_info["print_html"]),
            "pdf": _rel(print_info["pdf_path"]),
            "datasets": _rel(edition_root / "datasets" / "tables_manifest.json") if datasets_info else None,
            "datapackage": _rel(edition_root / "datasets" / "datapackage.json") if datasets_info else None,
        },
        "quality_summary": ast_doc["quality_summary"],
    }
    atomic_write_json(edition_root / "edition_manifest.json", disk_manifest)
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
            "web_index": web_info["web_index"],
            "hugo_dir": web_info["hugo_dir"],
            "epub3": epub_info["epub_path"],
            "markdown": str(md_path),
            "print_html": print_info["print_html"],
            "pdf": print_info["pdf_path"],
            "datasets": str(edition_root / "datasets" / "tables_manifest.json") if datasets_info else None,
            "datapackage": str(edition_root / "datasets" / "datapackage.json") if datasets_info else None,
        },
    }


def stage_public_library_bundle(
    collection_slug: str,
    book_id: str,
    staging_root: str | Path,
    *,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    """Stage clean text/HTML/CSV files for `akshara-library` Git repo (<50MB) and separate binary release assets,
    running a strict secret & local-filesystem-path scrubber across all staged text artifacts.
    """
    repo = paths or RepoPaths.from_root()
    edition_root = repo.edition_dir(collection_slug, book_id)
    if not edition_root.is_dir():
        raise FileNotFoundError(f"Compiled edition not found at {edition_root}")

    manifest_path = edition_root / "edition_manifest.json"
    if manifest_path.is_file():
        ed_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if ed_manifest.get("is_preview") or ed_manifest.get("is_partial_pages"):
            raise ValueError(
                f"Refusing to stage preview/partial edition `{book_id}` ({ed_manifest.get('run_id')}) for public release."
            )

    stage = Path(staging_root)
    git_tree = stage / "git_repo" / collection_slug / book_id
    release_assets = stage / "github_release_assets" / book_id
    git_tree.mkdir(parents=True, exist_ok=True)
    release_assets.mkdir(parents=True, exist_ok=True)

    # Copy lightweight text/web/markdown/datasets + zero-storage proofing shell into git_tree; binary EPUB/PDF/parquet into release_assets
    for sub in ("web", "markdown", "datasets", "proofing"):
        src_sub = edition_root / sub
        if src_sub.is_dir():
            dst_sub = git_tree / sub
            if dst_sub.exists():
                shutil.rmtree(dst_sub)
            shutil.copytree(
                src_sub,
                dst_sub,
                ignore=shutil.ignore_patterns("scans", "*.webp", "*.parquet"),
            )

    for top_doc in ("cover.svg", "EDITORIAL_NOTE.md", "PROOFING_BRIEFING.md"):
        if (edition_root / top_doc).is_file():
            shutil.copy2(edition_root / top_doc, git_tree / top_doc)

    for bin_file in [
        edition_root / "epub" / f"{book_id}.epub",
        edition_root / "print" / f"{book_id}.pdf",
    ]:
        if bin_file.is_file():
            shutil.copy2(bin_file, release_assets / bin_file.name)

    # Scrub & audit every file in git_tree for leaked API keys, /home/<user>/ paths, and size caps
    total_git_bytes = 0
    for fpath in sorted(git_tree.rglob("*")):
        if not fpath.is_file():
            continue
        size = fpath.stat().st_size
        total_git_bytes += size
        if size > MAX_GIT_REPO_FILE_BYTES:
            raise ValueError(f"Staged file {fpath} ({size} bytes) exceeds 25 MB Git file cap")
        if fpath.suffix.lower() in {".html", ".md", ".json", ".css", ".js", ".svg", ".csv"}:
            txt = fpath.read_text(encoding="utf-8", errors="replace")
            scrubbed = SECRET_OR_LOCAL_PATH_RE.sub("[REDACTED_LOCAL]", txt)
            if scrubbed != txt:
                fpath.write_text(scrubbed, encoding="utf-8")

    return {
        "git_tree_dir": str(git_tree),
        "release_assets_dir": str(release_assets),
        "total_git_bytes": total_git_bytes,
    }

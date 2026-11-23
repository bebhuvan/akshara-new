"""Unified Akshara CLI (`akshara`).

Replaces 24 fragmented legacy scripts with a single coherent subcommand tree:
- `init-book`      : Scaffold `books/<book_id>/book.toml` & `dossier.md`
- `fetch-scan-record`: Keep the Internet Archive's record of the scan (holding library, date, ppi)
- `fetch-archive`  : Download Archive.org `_jp2.zip` + PDF + `scandata` & build clean `<book_id>.originals.pdf`
- `triage-pdf`     : Gate 1 & Gate 2 deterministic PDF complexity classifier (`C1`–`C4`) & stratified canary selector
- `prepare-source` : Rebuild Archive.org PDF from local `_jp2.zip` + `scandata.xml`
- `extract`        : Run VLM extraction (`--kind experiment|canonical`, `--batch`, `--pages`, `--cost-ceiling-usd`)
- `import-legacy`  : Import a completed `akshara_rebuild/workspace/runs/` run into `block-ir-v2`
- `compile`        : Assemble `BookAST` once -> Web HTML, Hugo, EPUB 3, Markdown, Print HTML/PDF, Cover SVG, CSV Tables, & Rubric Score
- `rubric`         : Print the 100-Point Quantitative Edition Quality Rubric & Tier Gate report
- `diff-runs`      : Compare two extraction runs page-by-page (similarity & NFD diacritic retention)
- `export-proofing-shards`: Export headless lossless per-page proofing shards for `akshara_proofing`
- `intake`         : Ingest a community proofreading proposal JSON into `books/<book_id>/`
- `record-rereads` : Record an earlier `verify-hotspots` run as per-page re-read evidence in the proof ledger
- `record-scan-checks`: Record a committed scan-check file as per-page machine re-read evidence (D30)
- `publish`        : Stage `<50 MB` scrubbed Git bundle + GitHub Release binaries for `akshara.ink`
- `benchmark`      : `--exam` scores the fixed hard-page exam per class (offline); `--corpus` runs $0 full-corpus & AST anti-hack replay; or score one table vs ground truth
- `size-budget`    : Report source files over ~1,000 lines; `--ratchet` fails if an over-budget file grew (D52)
- `status`         : Refresh `CATALOG_STATUS.md` portfolio matrix & chronological run ledger
- `gc`             : Safely reclaim regenerable workspace PNG renders, previews, & staging trees (dry-run default)
- `doctor`         : Run 1-second environment, pricing, book-config, & stale-correction health checks
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from akshara.compiler.collection_portal import build_library_portals
from akshara.compiler.library_staging import compile_all_formats, stage_public_library_bundle
from akshara.core.atomic import atomic_write_json, atomic_write_text
from akshara.core.config import BookConfig
from akshara.core.env import load_env
from akshara.core.paths import RepoPaths
from akshara.extraction.hotspot_verifier import verify_existing_run_hotspots
from akshara.extraction.legacy_import import import_legacy_run
from akshara.extraction.pipeline import run_extraction_pipeline
from akshara.extraction.post_assembly_audit import discover_community_audit_targets, run_post_assembly_audit
from akshara.maintenance import (
    build_catalog_status,
    format_books_table,
    garbage_collect_workspace,
    query_books_catalog,
    run_repo_doctor,
)
from akshara.size_budget import (
    FILE_LINE_BUDGET,
    RATCHET_PATH,
    format_report,
    load_ratchet,
    measure_source,
    ratchet_violations,
    tightened_ratchet,
)
from akshara.proofing import (
    build_review_sheets,
    export_proofing_shards,
    intake_community_proposal,
    intake_proofing_export,
    load_book_corrections,
    prepare_post_correction_blocks,
    record_machine_rereads,
    record_scan_checks,
    signoff_page_local,
)
from akshara.rubric import profile_pdf_and_select_canary, score_edition_rubric
from akshara.source.archive_originals import build_originals_pdf, fetch_archive_source
from akshara.validation.benchmarks import diff_runs, score_table_ground_truth
from akshara.validation.corpus_replay import diff_corpus_snapshots, evaluate_corpus_evidence
from akshara.validation.exam_runner import import_exam_run, run_exam_command
from akshara.validation.compiled_edition import (
    validate_compiled_edition,
    validate_epubcheck_batch,
    validate_tei_relaxng,
)


def parse_pages_spec(spec: str | None) -> list[int] | None:
    if not spec:
        return None
    pages: set[int] = set()
    for part in spec.split(","):
        token = part.strip()
        if not token:
            continue
        if "-" in token:
            start_s, end_s = token.split("-", 1)
            for p in range(int(start_s), int(end_s) + 1):
                pages.add(p)
        else:
            pages.add(int(token))
    return sorted(pages)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="akshara",
        description="Akshara: Archival digitization compiler & progressive proofreading platform",
    )
    parser.add_argument("--root", default=None, help="Repository root override")
    sub = parser.add_subparsers(dest="command", required=True)

    # init-book
    p_init = sub.add_parser("init-book", help="Initialize canonical book metadata in books/<book_id>/")
    p_init.add_argument("book_id")
    p_init.add_argument("--title", required=True)
    p_init.add_argument("--author", action="append", default=[], help="Author name (repeatable)")
    p_init.add_argument("--year", type=int, default=None)
    p_init.add_argument("--collection", default="indian-economic-history")
    p_init.add_argument("--language", default="en")
    p_init.add_argument("--source-pdf", default="")
    p_init.add_argument("--archive-id", default="")

    # triage-pdf
    p_triage = sub.add_parser("triage-pdf", help="Classify PDF complexity (C1-C4) & pick stratified canary pages")
    p_triage.add_argument("pdf_path")
    p_triage.add_argument("--canary-pages", type=int, default=10)

    # prepare-source
    p_prep = sub.add_parser("prepare-source", help="Rebuild Archive.org PDF from clean _jp2.zip camera scans")
    p_prep.add_argument("book_id")
    p_prep.add_argument("--pdf", required=True)
    p_prep.add_argument("--jp2-zip", required=True)
    p_prep.add_argument("--scandata", required=True)
    p_prep.add_argument("--workers", type=int, default=3)

    # fetch-archive
    p_fetch = sub.add_parser(
        "fetch-archive",
        help="Download Archive.org _jp2.zip + PDF + scandata and build clean <book_id>.originals.pdf",
    )
    p_fetch.add_argument("book_id")
    p_fetch.add_argument(
        "--archive-id", default="", help="Archive.org identifier (defaults to archive_id in book.toml)"
    )
    p_fetch.add_argument("--workers", type=int, default=3)
    p_fetch.add_argument(
        "--purge-cache", action="store_true", help="Delete downloaded _jp2.zip cache after building .originals.pdf"
    )

    # fetch-scan-record
    p_scanrec = sub.add_parser(
        "fetch-scan-record",
        help="Fetch the Internet Archive's record of a book's scan into books/<book_id>/scan_record.json",
    )
    p_scanrec.add_argument("book_id", nargs="?")
    p_scanrec.add_argument("--all", action="store_true", help="Every book with an archive_id that has no record yet")

    # extract
    p_ext = sub.add_parser("extract", help="Run VLM extraction pipeline on a book")
    p_ext.add_argument("book_id")
    p_ext.add_argument("--run-id", required=True)
    p_ext.add_argument("--kind", choices=["experiment", "canonical"], default="experiment")
    p_ext.add_argument("--pdf", default=None, help="Override source PDF path")
    p_ext.add_argument("--pages", default=None, help="Comma/range page list, e.g. 1,5,9-12,314")
    p_ext.add_argument(
        "--model", default=None, help="Override primary provider/model for this run (e.g. gemini-4-hydrogen)"
    )
    p_ext.add_argument(
        "--complex-model",
        default=None,
        help="Override Stage 2.5 complex table adjudicator model (e.g. gemini-4-hydrogen)",
    )
    p_ext.add_argument("--thinking-level", default=None, help="Override primary thinking level (low|medium|high|xhigh)")
    p_ext.add_argument(
        "--service-tier",
        choices=["standard", "flex", "priority"],
        default=None,
        help="Optional Gemini synchronous service tier (e.g. flex for 50%% off)",
    )
    p_ext.add_argument("--batch", action="store_true", help="Use Gemini Batch API (50%% discount)")
    p_ext.add_argument("--book-map", action="store_true", help="Run global PDF BookMap survey via Gemini Files API")
    p_ext.add_argument("--max-workers", type=int, default=None)
    p_ext.add_argument("--cost-ceiling-usd", type=float, default=None)
    p_ext.add_argument("--set-active", action="store_true", help="Pin this canonical run as active_run_id in book.toml")

    # import-legacy
    p_imp = sub.add_parser("import-legacy", help="Import completed run from ../akshara_rebuild/workspace/runs/")
    p_imp.add_argument("book_id")
    p_imp.add_argument("--legacy-run", required=True)
    p_imp.add_argument("--run-id", default=None)
    p_imp.add_argument("--copy-renders", action="store_true")

    # compile
    p_comp = sub.add_parser(
        "compile", help="Compile BookAST -> Web, Hugo, EPUB 3, Markdown, TEI P5 XML, Print, Cover, CSV, Rubric, Reports"
    )
    p_comp.add_argument("book_id")
    p_comp.add_argument("--run-id", default=None, help="Run ID (defaults to active_run_id in book.toml)")
    p_comp.add_argument("--source-pdf", default=None)
    p_comp.add_argument(
        "--promote-experiment", action="store_true", help="Allow compiling an experiment/partial run into library/"
    )
    p_comp.add_argument("--set-active", action="store_true", help="Pin --run-id as active_run_id in book.toml")
    p_comp.add_argument(
        "--no-shelf", action="store_true", help="Skip rebuilding collection shelves & master library portal"
    )

    # rubric
    p_rub = sub.add_parser("rubric", help="Evaluate the 100-Point Quantitative Edition Quality Rubric")
    p_rub.add_argument("book_id")

    # diff-runs
    p_diff = sub.add_parser("diff-runs", help="Compare two extraction runs page-by-page")
    p_diff.add_argument("book_id")
    p_diff.add_argument("--old-run", required=True)
    p_diff.add_argument("--new-run", required=True)

    # review-sheets
    p_rs = sub.add_parser(
        "review-sheets",
        help="Build $0 numbered 400-DPI visual contact sheets (hotspots, rare chars, flagged-table witness diffs)",
    )
    p_rs.add_argument("book_id")
    p_rs.add_argument("--run-id", default=None, help="Run ID (defaults to active_run_id in book.toml)")
    p_rs.add_argument("--source-pdf", default=None)
    p_rs.add_argument("--out-dir", default=None, help="Override output directory")
    p_rs.add_argument("--dpi", type=int, default=400, help="Scan crop DPI (default 400)")
    p_rs.add_argument("--no-crops", action="store_true", help="Skip rendering WebP crops from source PDF")
    p_rs.add_argument("--pdf", action="store_true", help="Also render review_sheet.pdf via headless Chromium")

    # intake
    p_int = sub.add_parser("intake", help="Ingest a community proofreading proposal JSON")
    p_int.add_argument("book_id")
    p_int.add_argument("--proposal", required=True)
    p_int.add_argument("--run-id", default=None)

    # intake-proofs
    p_ip = sub.add_parser(
        "intake-proofs",
        help="Ingest an akshara_proofing /api/export JSON or exported data repo directory into books/<id>/human_pages/",
    )
    p_ip.add_argument("--export", required=True, help="Path to /api/export JSON or exported repo root")
    p_ip.add_argument("--book-id", default=None, help="Optional single book_id filter")
    p_ip.add_argument("--run-id", default=None, help="Optional run_id override (when --book-id is set)")

    # signoff-page
    p_sp = sub.add_parser(
        "signoff-page",
        help="Record local D37 human scan sign-off into books/<id>/human_pages/ + proof_ledger.json",
    )
    p_sp.add_argument("book_id")
    p_sp.add_argument("--pages", required=True, help="Page number or range spec (e.g. '74' or '1-5,12')")
    p_sp.add_argument("--reviewer", required=True, help="Named non-generic human reviewer handle")
    p_sp.add_argument("--status", choices=["verified", "p1_proofed"], default="verified")
    p_sp.add_argument("--dp-file", default=None, help="Optional edited lossless DP page text file (single page)")
    p_sp.add_argument("--run-id", default=None)

    # export-proofing-shards
    p_eps = sub.add_parser(
        "export-proofing-shards",
        help="Export headless lossless per-page proofing shards + book manifest from post-correction BlockIR",
    )
    p_eps.add_argument("book_id", nargs="?", default=None)
    p_eps.add_argument("--all", action="store_true", help="Export shards for all compiled editions")
    p_eps.add_argument("--run-id", default=None)
    p_eps.add_argument("--out-dir", default=None)

    # verify-hotspots
    p_vh = sub.add_parser(
        "verify-hotspots",
        help="Run Stage 2.5 non-mutating 450-DPI surgical VLM hotspot & witness verification on an existing run",
    )
    p_vh.add_argument("book_id")
    p_vh.add_argument("--verify-id", required=True, help="Experiment ID under workspace/experiments/<book_id>/")
    p_vh.add_argument("--run-id", default=None, help="Base run ID (defaults to active_run_id in book.toml)")
    p_vh.add_argument("--source-pdf", default=None)
    p_vh.add_argument("--model", default=None, help="Override verifier model (e.g. gemini-4-hydrogen)")
    p_vh.add_argument("--thinking-level", default="low", help="Verifier thinking level (low|medium|high|xhigh)")
    p_vh.add_argument(
        "--service-tier",
        choices=["standard", "flex", "priority"],
        default=None,
        help="Optional Gemini synchronous service tier",
    )
    p_vh.add_argument("--cost-ceiling-usd", type=float, default=0.05)

    # audit-book
    p_ab = sub.add_parser(
        "audit-book",
        help="D49 post-assembly structural + 450-DPI scan-crop audit writing through books/<id>/corrections/auto_qa.json",
    )
    p_ab.add_argument("book_id", nargs="?", default=None, help="Book ID to audit (omit with --all-community)")
    p_ab.add_argument("--all-community", action="store_true", help="Audit all compiled community-tier editions")
    p_ab.add_argument("--audit-id", default=None, help="Experiment ID (default audit-YYYYMMDD-HHMMSS)")
    p_ab.add_argument("--run-id", default=None)
    p_ab.add_argument("--source-pdf", default=None)
    p_ab.add_argument("--pass", dest="audit_pass", choices=["all", "structural", "crops"], default="all")
    p_ab.add_argument("--model", default="gemini/gemini-4-neon")
    p_ab.add_argument("--thinking-level", default="low")
    p_ab.add_argument("--service-tier", choices=["standard", "flex", "priority"], default=None)
    p_ab.add_argument("--batch", action="store_true", help="Use Gemini Batch API (50%% token discount)")
    p_ab.add_argument("--dry-run", action="store_true", help="Estimate Pass A tokens & Pass B crops with $0 spend")
    p_ab.add_argument("--recheck-canonical", action="store_true", help="Include canonical.json blocks in audit")
    p_ab.add_argument("--no-compile", action="store_true", help="Skip final library/ format rebuild")
    p_ab.add_argument("--no-shelf", action="store_true", help="Skip library portal and CATALOG_STATUS.md rebuild")
    p_ab.add_argument("--cost-ceiling-usd", type=float, default=1.0)
    p_ab.add_argument(
        "--skip-existing",
        action="store_true",
        help="Skip books that already have auto_qa.json or a completed audit_report.json for --audit-id",
    )

    # record-rereads
    p_rr = sub.add_parser(
        "record-rereads",
        help="Record evidence from an earlier verify-hotspots run into books/<id>/proof_ledger.json (free, no model calls)",
    )
    p_rr.add_argument("book_id")
    p_rr.add_argument("--verify-id", required=True, help="Experiment ID under workspace/experiments/<book_id>/")

    # record-scan-checks
    p_sc = sub.add_parser(
        "record-scan-checks",
        help="Record a committed scan-check file (books/<id>/scan_checks/*.json) as machine re-read evidence (D30)",
    )
    p_sc.add_argument("book_id")
    p_sc.add_argument("--file", required=True, help="Path to the scan-check JSON file")

    # publish
    p_pub = sub.add_parser("publish", help="Stage scrubbed <50MB Git bundle + Release binaries")
    p_pub.add_argument("book_id")
    p_pub.add_argument("--staging-dir", required=True)
    p_pub.add_argument("--allow-blocked", action="store_true", help="Allow staging a blocked edition")
    p_pub.add_argument(
        "--release-base-url", default=None, help="Optional GitHub Release base URL for >25 MB binary assets"
    )

    # validate-edition
    p_val = sub.add_parser(
        "validate-edition", help="Audit compiled Web, EPUB 3, TEI P5 XML, Print, & CSV outputs on disk"
    )
    p_val.add_argument("book_id", nargs="?", default=None, help="Book ID to validate (omit with --all)")
    p_val.add_argument("--all", action="store_true", help="Validate all compiled editions in library/")
    p_val.add_argument("--strict-shelf", action="store_true", help="Require parent shelf & proofing routes to exist")

    # shelf
    p_shelf = sub.add_parser(
        "shelf",
        help="Build collection shelves, cross-book statistical tables atlases, unified Tidy CSVs, & master library index",
    )
    p_shelf.add_argument("--collection", default=None, help="Optional single collection slug to rebuild")

    # benchmark
    p_bench = sub.add_parser(
        "benchmark",
        help="Score the hard-page exam (--exam, free, offline), full-corpus scorecard (--corpus), or one table vs ground truth",
    )
    p_bench.add_argument("book_id", nargs="?", default=None, help="Table mode only")
    p_bench.add_argument("--run-id", default=None, help="Table mode only")
    p_bench.add_argument("--ground-truth", default=None, help="Table mode only")
    p_bench.add_argument("--exam", action="store_true", help="Score stored outputs against benchmarks/exam/")
    p_bench.add_argument("--candidate", default="gemini-3.8-flash", help="Folder under benchmarks/exam/outputs/")
    p_bench.add_argument("--check", action="store_true", help="Exit 1 if any class is worse than the baseline")
    p_bench.add_argument(
        "--import-run", default=None, help="Copy an exam-v1 run's outputs into the candidate folder first"
    )
    p_bench.add_argument(
        "--write-baseline", action="store_true", help="Commit-worthy: make this scorecard the new baseline"
    )
    p_bench.add_argument("--corpus", action="store_true", help="Run $0 full-corpus archival & anti-hack scorecard")
    p_bench.add_argument("--save-snapshot", default=None, help="Save --corpus scorecard JSON to path")
    p_bench.add_argument(
        "--diff-snapshot", default=None, help="Diff --corpus scorecard against saved JSON; exit 1 on regression"
    )

    # size-budget
    p_size = sub.add_parser("size-budget", help="Report source files over the line budget and total source lines")
    p_size.add_argument("--max-lines", type=int, default=FILE_LINE_BUDGET)
    p_size.add_argument("--fail", action="store_true", help="Exit 1 when any file is over budget")
    p_size.add_argument(
        "--ratchet", action="store_true", help="Exit 1 when an over-budget file grew or a new file crossed the budget"
    )
    p_size.add_argument(
        "--tighten", action="store_true", help="Lower config/size_ratchet.json ceilings to current sizes (never raises)"
    )

    # status
    sub.add_parser("status", help="Refresh CATALOG_STATUS.md master book matrix & chronological run ledger")

    # books
    p_books = sub.add_parser(
        "books",
        help="Find digitized books (default) or queued titles by title, author, year, or slug",
    )
    p_books.add_argument("query", nargs="?", default=None, help="Case-insensitive search query")
    p_books.add_argument("--queued", action="store_true", help="List uncompiled queued books only")
    p_books.add_argument("--all", action="store_true", help="Include both digitized and queued books")
    p_books.add_argument("--json", action="store_true", help="Output JSON instead of human table")

    # gc
    p_gc = sub.add_parser(
        "gc", help="Reclaim regenerable workspace PNG renders, previews, & staging (dry-run by default)"
    )
    p_gc.add_argument(
        "--apply", action="store_true", help="Actually delete reclaimable items (omit for dry-run report)"
    )
    p_gc.add_argument("--keep-renders", action="store_true", help="Do not delete 300-DPI PNG renders on completed runs")
    p_gc.add_argument(
        "--prune-experiments",
        action="store_true",
        help="Also prune superseded experiment runs beyond --keep-experiments",
    )
    p_gc.add_argument(
        "--keep-experiments",
        type=int,
        default=2,
        help="Number of newest experiments to keep per book when --prune-experiments is set",
    )
    p_gc.add_argument(
        "--prune-archive-cache",
        action="store_true",
        help="Also prune sources/archive_cache/ dirs whose .originals.pdf exists",
    )

    # doctor
    sub.add_parser("doctor", help="Run 1-second environment, pricing, book-config, & workspace health checks")

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    repo = RepoPaths.from_root(args.root)
    load_env(repo.root / ".env")

    if args.command == "init-book":
        cfg = BookConfig(
            book_id=args.book_id,
            title=args.title,
            authors=args.author or ["Unknown"],
            publication_year=args.year,
            collection=args.collection,
            language=args.language,
            source_pdf=args.source_pdf,
            archive_id=args.archive_id,
            declared_scripts=["Latin"],
        )
        toml_path = cfg.save(paths=repo)
        dossier_path = repo.book_dir(args.book_id) / "dossier.md"
        if not dossier_path.is_file():
            atomic_write_text(
                dossier_path,
                f"# {args.title}\n\n- **Authors**: {', '.join(cfg.authors)}\n"
                f"- **Publication Year**: {args.year or 'TBD'}\n"
                f"- **Collection**: `{args.collection}`\n\n## Rights & Source Provenance\n\nTBD.\n",
            )
        print(json.dumps({"book_id": args.book_id, "book_toml": str(toml_path)}, indent=2))
        return 0

    if args.command == "triage-pdf":
        report = profile_pdf_and_select_canary(args.pdf_path, target_canary_pages=args.canary_pages)
        print(json.dumps(report, indent=2))
        return 0

    if args.command == "prepare-source":
        out_pdf = repo.sources_dir / f"{args.book_id}.originals.pdf"
        scandata_xml = Path(args.scandata).read_text(encoding="utf-8")
        res = build_originals_pdf(args.pdf, args.jp2_zip, scandata_xml, out_pdf, workers=args.workers)
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "fetch-scan-record":
        from akshara.source.scan_record import fetch_scan_record, scan_record_path

        if args.all:
            ids = sorted(p.parent.name for p in repo.books_dir.glob("*/book.toml"))
        elif args.book_id:
            ids = [args.book_id]
        else:
            raise ValueError("Pass a book_id or --all.")
        fetched = []
        for bid in ids:
            cfg = BookConfig.load(bid, paths=repo)
            target = scan_record_path(repo.book_dir(bid))
            if not cfg.archive_id or (args.all and target.is_file()):
                continue
            record = fetch_scan_record(cfg.archive_id)
            target.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            fetched.append(bid)
        print(json.dumps({"fetched": fetched}, indent=2))
        return 0

    if args.command == "fetch-archive":
        toml_path = repo.book_dir(args.book_id) / "book.toml"
        book_cfg = BookConfig.load(args.book_id, paths=repo) if toml_path.is_file() else None
        arch_id = args.archive_id or (book_cfg.archive_id if book_cfg else "")
        if not arch_id:
            raise ValueError(f"No `--archive-id` passed and `archive_id` is empty in books/{args.book_id}/book.toml.")
        res = fetch_archive_source(
            arch_id,
            args.book_id,
            sources_dir=repo.sources_dir,
            workers=args.workers,
            purge_cache=args.purge_cache,
        )
        if book_cfg is not None:
            book_cfg.archive_id = arch_id
            book_cfg.source_pdf = f"sources/{args.book_id}.originals.pdf"
            book_cfg.source_pdf_sha256 = str(res["output_pdf"]["sha256"])
            book_cfg.save(paths=repo)
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "extract":
        import copy

        book = BookConfig.load(args.book_id, paths=repo)
        pdf_path = book.resolve_source_pdf_path(args.pdf, paths=repo)
        if pdf_path is None or not pdf_path.is_file():
            raise FileNotFoundError(f"Source PDF not found: {pdf_path}")
        parsed_pages = parse_pages_spec(args.pages)
        run_book = copy.deepcopy(book)
        if args.model:
            if "/" in args.model:
                m_prov, m_name = args.model.split("/", 1)
            else:
                m_prov, m_name = "gemini", args.model
            run_book.extraction_overrides["primary_provider"] = m_prov.strip()
            run_book.extraction_overrides["primary_model"] = m_name.strip()
        if args.complex_model:
            if "/" in args.complex_model:
                c_prov, c_name = args.complex_model.split("/", 1)
            else:
                c_prov, c_name = "gemini", args.complex_model
            run_book.extraction_overrides["complex_rescue_provider"] = c_prov.strip()
            run_book.extraction_overrides["complex_rescue_model"] = c_name.strip()
        if args.thinking_level:
            run_book.extraction_overrides["thinking_level"] = args.thinking_level.strip().lower()
        if args.service_tier:
            run_book.extraction_overrides["service_tier"] = args.service_tier.strip().lower()
        run_dir = repo.run_dir(args.book_id, args.run_id, kind=args.kind)
        run_extraction_pipeline(
            run_book,
            pdf_path,
            run_dir,
            pages=parsed_pages,
            use_batch=args.batch,
            run_book_map=args.book_map,
            max_workers=args.max_workers,
            cost_ceiling_usd=args.cost_ceiling_usd,
            paths=repo,
        )
        if args.kind == "canonical" and parsed_pages is None and (args.set_active or not book.active_run_id):
            book.active_run_id = args.run_id
            book.save(paths=repo)
        build_catalog_status(paths=repo, write_markdown=True)
        summary_file = run_dir / "run_summary.json"
        out_payload = (
            json.loads(summary_file.read_text(encoding="utf-8"))
            if summary_file.is_file()
            else {"run_dir": str(run_dir)}
        )
        print(json.dumps(out_payload, indent=2))
        return 0

    if args.command == "import-legacy":
        dst_run, envelope = import_legacy_run(
            args.book_id,
            args.legacy_run,
            run_id=args.run_id,
            copy_renders=args.copy_renders,
            paths=repo,
        )
        book = BookConfig.load(args.book_id, paths=repo)
        if not book.active_run_id:
            book.active_run_id = envelope["run_id"]
            book.save(paths=repo)
        build_catalog_status(paths=repo, write_markdown=True)
        pages = envelope.get("pages") or []
        summary = {
            "book_id": envelope["book_id"],
            "run_id": envelope["run_id"],
            "run_dir": str(dst_run),
            "page_count": envelope["page_count"],
            "extracted_pages": sum(1 for p in pages if p.get("status") == "extracted"),
            "blank_pages": sum(1 for p in pages if p.get("status") == "blank_preflight"),
            "block_count": len(envelope.get("blocks") or []),
        }
        print(json.dumps(summary, indent=2))
        return 0

    if args.command == "compile":
        if args.set_active and args.run_id:
            book = BookConfig.load(args.book_id, paths=repo)
            book.active_run_id = args.run_id
            book.save(paths=repo)
        manifest = compile_all_formats(
            args.book_id,
            args.run_id,
            source_pdf_path=args.source_pdf,
            promote_experiment=args.promote_experiment,
            build_portals=not args.no_shelf,
            paths=repo,
        )
        if not args.no_shelf:
            build_catalog_status(paths=repo, write_markdown=True)
        print(json.dumps(manifest, indent=2))
        return 0

    if args.command == "rubric":
        book = BookConfig.load(args.book_id, paths=repo)
        ast_path = repo.edition_dir(book.collection, book.book_id) / "book_ast.json"
        if not ast_path.is_file():
            raise FileNotFoundError(f"Compiled BookAST not found at {ast_path}; run `akshara compile` first.")
        ast_doc = json.loads(ast_path.read_text(encoding="utf-8"))
        report = score_edition_rubric(ast_doc)
        print(json.dumps(report, indent=2))
        return 0

    if args.command == "diff-runs":
        old_dir = repo.find_run_dir(args.book_id, args.old_run)
        new_dir = repo.find_run_dir(args.book_id, args.new_run)
        old_env = json.loads((old_dir / "ir" / "blocks.json").read_text(encoding="utf-8"))
        new_env = json.loads((new_dir / "ir" / "blocks.json").read_text(encoding="utf-8"))
        print(json.dumps(diff_runs(old_env, new_env), indent=2))
        return 0

    if args.command == "review-sheets":
        info = build_review_sheets(
            args.book_id,
            args.run_id,
            source_pdf_path=args.source_pdf,
            out_dir=args.out_dir,
            dpi=args.dpi,
            render_crops=not args.no_crops,
            render_pdf=args.pdf,
            paths=repo,
        )
        print(json.dumps(info, indent=2))
        return 0

    if args.command == "intake":
        book = BookConfig.load(args.book_id, paths=repo)
        envelope = None
        cand_run = (args.run_id or book.active_run_id or "").strip()
        if cand_run:
            ir_path = repo.find_run_dir(args.book_id, cand_run) / "ir" / "blocks.json"
            if ir_path.is_file():
                envelope = json.loads(ir_path.read_text(encoding="utf-8"))
        res = intake_community_proposal(args.book_id, args.proposal, envelope=envelope, paths=repo)
        build_catalog_status(paths=repo, write_markdown=True)
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "intake-proofs":
        res = intake_proofing_export(
            args.export,
            book_id_filter=args.book_id,
            run_id=args.run_id,
            paths=repo,
        )
        build_catalog_status(paths=repo, write_markdown=True)
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "signoff-page":
        page_nums = parse_pages_spec(args.pages) or []
        if not page_nums:
            raise ValueError("At least one page number is required in --pages")
        res = signoff_page_local(
            args.book_id,
            page_numbers=page_nums,
            reviewer=args.reviewer,
            status=args.status,
            dp_file=args.dp_file,
            run_id=args.run_id,
            paths=repo,
        )
        build_catalog_status(paths=repo, write_markdown=True)
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "export-proofing-shards":
        if args.all:
            cat = build_catalog_status(paths=repo, write_markdown=False)
            exported = []
            for b in cat["books"]:
                if not b.get("is_compiled"):
                    continue
                bid = b["book_id"]
                b_out = (Path(args.out_dir) / bid) if args.out_dir else None
                info = export_proofing_shards(bid, out_dir=b_out, paths=repo)
                exported.append({"book_id": bid, "total_pages": info["total_pages"], "out_dir": info["out_dir"]})
            print(json.dumps({"book_count": len(exported), "books": exported}, indent=2))
            return 0
        if not args.book_id:
            raise ValueError("Provide <book_id> or --all")
        info = export_proofing_shards(args.book_id, args.run_id, out_dir=args.out_dir, paths=repo)
        print(
            json.dumps(
                {k: v for k, v in info.items() if k not in ("manifest", "page_records")},
                indent=2,
            )
        )
        return 0

    if args.command == "verify-hotspots":
        res = verify_existing_run_hotspots(
            args.book_id,
            verify_id=args.verify_id,
            run_id=args.run_id,
            source_pdf_path=args.source_pdf,
            cost_ceiling_usd=args.cost_ceiling_usd,
            model_override=args.model,
            thinking_level=args.thinking_level,
            service_tier=args.service_tier,
            paths=repo,
        )
        build_catalog_status(paths=repo, write_markdown=True)
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "audit-book":
        targets = (
            discover_community_audit_targets(repo) if args.all_community else ([args.book_id] if args.book_id else [])
        )
        if not targets:
            raise ValueError("Specify <book_id> or --all-community.")
        skipped = 0
        if args.skip_existing:
            filtered = []
            for bid in targets:
                has_qa = (repo.book_dir(bid) / "corrections" / "auto_qa.json").is_file()
                has_rep = bool(
                    args.audit_id
                    and (repo.run_dir(bid, args.audit_id, kind="experiment") / "audit_report.json").is_file()
                )
                if has_qa or has_rep:
                    skipped += 1
                else:
                    filtered.append(bid)
            targets = filtered
        if not targets:
            print(json.dumps({"audited_books": 0, "skipped_books": skipped, "results": []}, indent=2))
            return 0
        results = [
            run_post_assembly_audit(
                bid,
                audit_id=args.audit_id,
                run_id=args.run_id,
                source_pdf_path=args.source_pdf,
                audit_pass=args.audit_pass,
                model_spec=args.model,
                thinking_level=args.thinking_level,
                service_tier=args.service_tier,
                use_batch=args.batch,
                dry_run=args.dry_run,
                recheck_canonical=args.recheck_canonical,
                no_compile=args.no_compile,
                build_portals=(not args.no_shelf and len(targets) == 1),
                cost_ceiling_usd=args.cost_ceiling_usd,
                paths=repo,
            )
            for bid in targets
        ]
        if not args.dry_run and not args.no_shelf:
            if len(targets) > 1 and not args.no_compile:
                build_library_portals(paths=repo)
            build_catalog_status(paths=repo, write_markdown=True)
        out: Any = (
            results[0]
            if (args.book_id and not args.all_community)
            else {"audited_books": len(results), "results": results}
        )
        print(json.dumps(out, indent=2))
        return 0

    if args.command == "record-rereads":
        verif_path = (
            repo.run_dir(args.book_id, args.verify_id, kind="experiment")
            / "evidence"
            / "surgical_hotspot_verifications.json"
        )
        base_run_id = str(json.loads(verif_path.read_text(encoding="utf-8"))["base_run_id"])
        base_run_dir = repo.find_run_dir(args.book_id, base_run_id)
        base_env = json.loads((base_run_dir / "ir" / "blocks.json").read_text(encoding="utf-8"))
        base_pages = base_env.get("pages") or []
        post_blocks, _ = prepare_post_correction_blocks(
            list(base_env.get("blocks") or []),
            load_book_corrections(args.book_id, paths=repo),
            run_dir=base_run_dir,
            book_id=args.book_id,
            pages=base_pages,
            paths=repo,
        )
        res = record_machine_rereads(args.book_id, verif_path, pages=base_pages, blocks=post_blocks, paths=repo)
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "record-scan-checks":
        check_path = Path(args.file)
        base_run_id = str(json.loads(check_path.read_text(encoding="utf-8"))["base_run_id"])
        base_run_dir = repo.find_run_dir(args.book_id, base_run_id)
        base_env = json.loads((base_run_dir / "ir" / "blocks.json").read_text(encoding="utf-8"))
        base_pages = base_env.get("pages") or []
        post_blocks, _ = prepare_post_correction_blocks(
            list(base_env.get("blocks") or []),
            load_book_corrections(args.book_id, paths=repo),
            run_dir=base_run_dir,
            book_id=args.book_id,
            pages=base_pages,
            paths=repo,
        )
        print(
            json.dumps(
                record_scan_checks(args.book_id, check_path, pages=base_pages, blocks=post_blocks, paths=repo),
                indent=2,
            )
        )
        return 0

    if args.command == "publish":
        book = BookConfig.load(args.book_id, paths=repo)
        res = stage_public_library_bundle(
            book.collection,
            book.book_id,
            args.staging_dir,
            allow_blocked=args.allow_blocked,
            release_base_url=args.release_base_url,
            paths=repo,
        )
        build_catalog_status(paths=repo, write_markdown=True)
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "validate-edition":
        target_ids: list[str] = []
        if args.all:
            if repo.books_dir.is_dir():
                for b_dir in sorted(d for d in repo.books_dir.iterdir() if d.is_dir() and (d / "book.toml").is_file()):
                    bcfg = BookConfig.load(b_dir.name, paths=repo)
                    if (repo.edition_dir(bcfg.collection, bcfg.book_id) / "edition_manifest.json").is_file():
                        target_ids.append(bcfg.book_id)
        elif args.book_id:
            target_ids = [args.book_id]
        else:
            raise ValueError("Pass a `book_id` or `--all` to `akshara validate-edition`.")

        reports: dict[str, Any] = {}
        all_ok = True
        tei_by_path: dict[str, str] = {}
        epub_by_path: dict[str, str] = {}
        for bid in target_ids:
            bcfg = BookConfig.load(bid, paths=repo)
            ed_dir = repo.edition_dir(bcfg.collection, bcfg.book_id)
            rep = validate_compiled_edition(
                ed_dir,
                require_shelf_and_proofing=args.strict_shelf,
            )
            reports[bid] = rep
            if not rep["valid"]:
                all_ok = False
            for tp in sorted((ed_dir / "tei").glob("*.xml")) if (ed_dir / "tei").is_dir() else []:
                tei_by_path[str(tp)] = bid
            for ep in sorted((ed_dir / "epub").glob("*.epub")) if (ed_dir / "epub").is_dir() else []:
                epub_by_path[str(ep)] = bid

        rng_file = repo.schemas_dir / "tei_all.rng"
        tei_relaxng: dict[str, Any] = {"ok": True, "checked": 0}
        if tei_by_path and rng_file.is_file():
            tei_relaxng = validate_tei_relaxng(list(tei_by_path.keys()), rng_file)
            if not tei_relaxng["ok"]:
                all_ok = False
                for failed_p in tei_relaxng.get("failed_files") or []:
                    b_owner = tei_by_path.get(failed_p)
                    if b_owner and b_owner in reports:
                        reports[b_owner]["ok"] = False
                        reports[b_owner]["valid"] = False
                        reports[b_owner]["errors"].append(
                            {
                                "surface": "tei",
                                "code": "tei_relaxng_invalid",
                                "file": failed_p,
                                "message": "Failed TEI P5 RelaxNG validation",
                            }
                        )
                        reports[b_owner]["error_count"] = len(reports[b_owner]["errors"])

        epubcheck_res = validate_epubcheck_batch(list(epub_by_path.keys()), paths=repo)
        if epubcheck_res.get("available") and not epubcheck_res.get("ok"):
            all_ok = False
            for failed_ep in epubcheck_res.get("failed_files") or []:
                b_owner = epub_by_path.get(failed_ep)
                if b_owner and b_owner in reports:
                    reports[b_owner]["ok"] = False
                    reports[b_owner]["valid"] = False
                    reports[b_owner]["errors"].append(
                        {
                            "surface": "epub",
                            "code": "epubcheck_invalid",
                            "file": failed_ep,
                            "message": "Failed W3C EPUBCheck",
                        }
                    )
                    reports[b_owner]["error_count"] = len(reports[b_owner]["errors"])

        out = {
            "valid": all_ok,
            "checked_count": len(reports),
            "tei_relaxng": tei_relaxng,
            "epubcheck": epubcheck_res,
            "reports": reports,
        }
        print(json.dumps(out, indent=2))
        return 0 if all_ok else 1

    if args.command == "shelf":
        res = build_library_portals(collection_slug=args.collection, paths=repo)
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "benchmark" and args.corpus:
        report = evaluate_corpus_evidence(paths=repo)
        if args.save_snapshot:
            atomic_write_json(Path(args.save_snapshot), report)
        if args.diff_snapshot:
            before = json.loads(Path(args.diff_snapshot).read_text(encoding="utf-8"))
            comparison = diff_corpus_snapshots(before, report)
            print(json.dumps({"scorecard": report, "comparison": comparison}, indent=2))
            return 0 if comparison["ok"] else 1
        print(json.dumps(report, indent=2))
        return 0

    if args.command == "benchmark" and args.exam:
        if args.import_run:
            print(json.dumps(import_exam_run(repo, args.import_run, args.candidate)))
        return run_exam_command(repo, args.candidate, check=args.check, write_baseline=args.write_baseline)

    if args.command == "benchmark":
        if not (args.book_id and args.run_id and args.ground_truth):
            raise SystemExit("Table mode needs book_id, --run-id and --ground-truth (or use --exam)")
        rdir = repo.find_run_dir(args.book_id, args.run_id)
        env = json.loads((rdir / "ir" / "blocks.json").read_text(encoding="utf-8"))
        res = score_table_ground_truth(env, args.ground_truth)
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "size-budget":
        report = measure_source(repo.root / "src", file_line_budget=args.max_lines)
        print(format_report(report))
        ratchet = load_ratchet(repo.root)
        if args.tighten:
            # Ceilings are always judged against the real budget, whatever --max-lines asks to report.
            base = measure_source(repo.root / "src")
            (repo.root / RATCHET_PATH).write_text(
                json.dumps(tightened_ratchet(base, ratchet), indent=2) + "\n", encoding="utf-8"
            )
        problems = ratchet_violations(measure_source(repo.root / "src"), ratchet) if args.ratchet else []
        for problem in problems:
            print(f"RATCHET: {problem}")
        return 1 if (problems or (args.fail and report["files_over_budget"])) else 0

    if args.command == "status":
        doc = build_catalog_status(paths=repo, write_markdown=True)
        print(
            json.dumps(
                {
                    "catalog_status_md": doc.get("catalog_status_md"),
                    "portfolio": doc["portfolio"],
                    "books": doc["books"],
                },
                indent=2,
            )
        )
        return 0

    if args.command == "books":
        mode = "all" if args.all else ("queued" if args.queued else "compiled")
        res = query_books_catalog(paths=repo, query=args.query, mode=mode)
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(format_books_table(res))
        return 0

    if args.command == "gc":
        res = garbage_collect_workspace(
            paths=repo,
            apply=args.apply,
            prune_renders=not args.keep_renders,
            prune_old_experiments=args.prune_experiments,
            keep_experiments_per_book=args.keep_experiments,
            prune_archive_cache=args.prune_archive_cache,
        )
        if args.apply:
            build_catalog_status(paths=repo, write_markdown=True)
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "doctor":
        res = run_repo_doctor(paths=repo)
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1

    return 1


if __name__ == "__main__":
    sys.exit(main())

"""CLI argument parser and page-range parser extracted from akshara.cli (D52 size ratchet)."""

from __future__ import annotations

import argparse

from akshara.size_budget import FILE_LINE_BUDGET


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
    p_ext.add_argument("--batch", action="store_true", help="Use Batch API (Gemini or Anthropic, 50%% discount)")
    p_ext.add_argument("--book-map", action="store_true", help="Run global PDF BookMap survey via Gemini Files API")
    p_ext.add_argument(
        "--route-neon",
        action="store_true",
        help="Escalate non-Latin/diacritic-dense pages to complex_rescue_model via TRIGGER_NEON_V1 (D96)",
    )
    p_ext.add_argument(
        "--crop-span-check",
        action="store_true",
        help="Run 1:1 native-pixel minimal span-level crop verification via CROP_SPAN_CHECK_V1 (D96)",
    )
    p_ext.add_argument(
        "--crop-span-model",
        default=None,
        help="Optional model override for --crop-span-check (e.g. gemini-4-hydrogen or gemini-4-neon)",
    )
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

    # review-plates
    p_rp = sub.add_parser(
        "review-plates",
        help="Build a $0 HTML contact sheet of every plate cut from a sideways page (crop beside its scan)",
    )
    p_rp.add_argument("--book", action="append", default=None, help="Limit to this book_id (repeatable)")
    p_rp.add_argument("--out", default=None, help="Output HTML path (default workspace/builds/plates/plate_sheet.html)")

    # passport
    p_pass = sub.add_parser("passport", help="Build a $0 1-page visual Book Passport HTML sheet")
    p_pass.add_argument("book_id")
    p_pass.add_argument("--run-id", default=None, help="Run ID (defaults to active_run_id in book.toml)")
    p_pass.add_argument(
        "--out", default=None, help="Output HTML path (default workspace/builds/passports/<book_id>.html)"
    )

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
    p_ab.add_argument("--batch", action="store_true", help="Use Gemini or Anthropic Batch API (50%% token discount)")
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
    p_bench.add_argument(
        "--assembly-key",
        action="store_true",
        help="Score the frozen scan-confirmed Assembly Answer Key offline ($0, D77)",
    )
    p_bench.add_argument("--save-snapshot", default=None, help="Save --corpus or --assembly-key scorecard JSON to path")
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

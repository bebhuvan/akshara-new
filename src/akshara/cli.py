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
- `review-plates`  : $0 HTML contact sheet of every plate cut from a sideways page, crop beside scan (D67)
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
import copy
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from akshara.compiler.collection_portal import build_library_portals
from akshara.compiler.library_staging import compile_all_formats, stage_public_library_bundle
from akshara.core.atomic import atomic_write_json, atomic_write_text
from akshara.core.cli_parser import build_parser as build_parser
from akshara.core.cli_parser import parse_pages_spec as parse_pages_spec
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
from akshara.proofing import (
    build_book_passport,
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
from akshara.proofing.plate_sheet import build_plate_sheet
from akshara.qa.assembly_key import evaluate_assembly_key
from akshara.qa.benchmarks import diff_runs, score_table_ground_truth
from akshara.qa.corpus_replay import diff_corpus_snapshots, evaluate_corpus_evidence
from akshara.qa.exam_runner import import_exam_run, run_exam_command
from akshara.rubric import profile_pdf_and_select_canary, score_edition_rubric
from akshara.size_budget import (
    RATCHET_PATH,
    format_report,
    load_ratchet,
    measure_source,
    ratchet_violations,
    tightened_ratchet,
)
from akshara.source.archive_originals import build_originals_pdf, fetch_archive_source
from akshara.validation.compiled_edition import (
    validate_compiled_edition,
    validate_epubcheck_batch,
    validate_tei_relaxng,
)


def _split_provider_model(spec: str) -> tuple[str, str]:
    if "/" in spec:
        prov, name = spec.split("/", 1)
        return prov.strip(), name.strip()
    return "gemini", spec.strip()


def _cmd_init_book(args: argparse.Namespace, repo: RepoPaths) -> int:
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


def _cmd_triage_pdf(args: argparse.Namespace, _repo: RepoPaths) -> int:
    report = profile_pdf_and_select_canary(args.pdf_path, target_canary_pages=args.canary_pages)
    print(json.dumps(report, indent=2))
    return 0


def _cmd_prepare_source(args: argparse.Namespace, repo: RepoPaths) -> int:
    out_pdf = repo.sources_dir / f"{args.book_id}.originals.pdf"
    scandata_xml = Path(args.scandata).read_text(encoding="utf-8")
    res = build_originals_pdf(args.pdf, args.jp2_zip, scandata_xml, out_pdf, workers=args.workers)
    print(json.dumps(res, indent=2))
    return 0


def _cmd_fetch_scan_record(args: argparse.Namespace, repo: RepoPaths) -> int:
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


def _cmd_fetch_archive(args: argparse.Namespace, repo: RepoPaths) -> int:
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


def _cmd_extract(args: argparse.Namespace, repo: RepoPaths) -> int:
    book = BookConfig.load(args.book_id, paths=repo)
    pdf_path = book.resolve_source_pdf_path(args.pdf, paths=repo)
    if pdf_path is None or not pdf_path.is_file():
        raise FileNotFoundError(f"Source PDF not found: {pdf_path}")
    parsed_pages = parse_pages_spec(args.pages)
    run_book = copy.deepcopy(book)
    if args.model:
        m_prov, m_name = _split_provider_model(args.model)
        run_book.extraction_overrides["primary_provider"] = m_prov
        run_book.extraction_overrides["primary_model"] = m_name
    if args.complex_model:
        c_prov, c_name = _split_provider_model(args.complex_model)
        run_book.extraction_overrides["complex_rescue_provider"] = c_prov
        run_book.extraction_overrides["complex_rescue_model"] = c_name
    if args.thinking_level:
        run_book.extraction_overrides["thinking_level"] = args.thinking_level.strip().lower()
    if args.service_tier:
        run_book.extraction_overrides["service_tier"] = args.service_tier.strip().lower()
    if getattr(args, "route_neon", False):
        run_book.extraction_overrides["enable_neon_routing"] = True
    if getattr(args, "crop_span_check", False):
        run_book.extraction_overrides["enable_crop_span_check"] = True
    if getattr(args, "crop_span_model", None):
        cs_prov, cs_name = _split_provider_model(args.crop_span_model)
        run_book.extraction_overrides["crop_span_provider"] = cs_prov
        run_book.extraction_overrides["crop_span_model"] = cs_name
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
        json.loads(summary_file.read_text(encoding="utf-8")) if summary_file.is_file() else {"run_dir": str(run_dir)}
    )
    print(json.dumps(out_payload, indent=2))
    return 0


def _cmd_import_legacy(args: argparse.Namespace, repo: RepoPaths) -> int:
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


def _cmd_compile(args: argparse.Namespace, repo: RepoPaths) -> int:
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


def _cmd_rubric(args: argparse.Namespace, repo: RepoPaths) -> int:
    book = BookConfig.load(args.book_id, paths=repo)
    ast_path = repo.edition_dir(book.collection, book.book_id) / "book_ast.json"
    if not ast_path.is_file():
        raise FileNotFoundError(f"Compiled BookAST not found at {ast_path}; run `akshara compile` first.")
    ast_doc = json.loads(ast_path.read_text(encoding="utf-8"))
    print(json.dumps(score_edition_rubric(ast_doc), indent=2))
    return 0


def _cmd_diff_runs(args: argparse.Namespace, repo: RepoPaths) -> int:
    old_dir = repo.find_run_dir(args.book_id, args.old_run)
    new_dir = repo.find_run_dir(args.book_id, args.new_run)
    old_env = json.loads((old_dir / "ir" / "blocks.json").read_text(encoding="utf-8"))
    new_env = json.loads((new_dir / "ir" / "blocks.json").read_text(encoding="utf-8"))
    print(json.dumps(diff_runs(old_env, new_env), indent=2))
    return 0


def _cmd_review_sheets(args: argparse.Namespace, repo: RepoPaths) -> int:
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


def _cmd_review_plates(args: argparse.Namespace, repo: RepoPaths) -> int:
    info = build_plate_sheet(paths=repo, out_path=Path(args.out) if args.out else None, book_ids=args.book)
    print(json.dumps(info, indent=2))
    return 0


def _cmd_passport(args: argparse.Namespace, repo: RepoPaths) -> int:
    info = build_book_passport(args.book_id, args.run_id, out_path=args.out, paths=repo)
    print(json.dumps(info, indent=2))
    return 0


def _cmd_intake(args: argparse.Namespace, repo: RepoPaths) -> int:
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


def _cmd_intake_proofs(args: argparse.Namespace, repo: RepoPaths) -> int:
    res = intake_proofing_export(args.export, book_id_filter=args.book_id, run_id=args.run_id, paths=repo)
    build_catalog_status(paths=repo, write_markdown=True)
    print(json.dumps(res, indent=2))
    return 0


def _cmd_signoff_page(args: argparse.Namespace, repo: RepoPaths) -> int:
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


def _cmd_export_proofing_shards(args: argparse.Namespace, repo: RepoPaths) -> int:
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
    print(json.dumps({k: v for k, v in info.items() if k not in ("manifest", "page_records")}, indent=2))
    return 0


def _cmd_verify_hotspots(args: argparse.Namespace, repo: RepoPaths) -> int:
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


def _cmd_audit_book(args: argparse.Namespace, repo: RepoPaths) -> int:
    targets = discover_community_audit_targets(repo) if args.all_community else ([args.book_id] if args.book_id else [])
    if not targets:
        raise ValueError("Specify <book_id> or --all-community.")
    skipped = 0
    if args.skip_existing:
        filtered = []
        for bid in targets:
            has_qa = (repo.book_dir(bid) / "corrections" / "auto_qa.json").is_file()
            has_rep = bool(
                args.audit_id and (repo.run_dir(bid, args.audit_id, kind="experiment") / "audit_report.json").is_file()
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
        results[0] if (args.book_id and not args.all_community) else {"audited_books": len(results), "results": results}
    )
    print(json.dumps(out, indent=2))
    return 0


def _load_base_pages_and_blocks(book_id: str, evidence_json: Path, repo: RepoPaths) -> tuple[list[Any], list[Any]]:
    base_run_id = str(json.loads(evidence_json.read_text(encoding="utf-8"))["base_run_id"])
    base_run_dir = repo.find_run_dir(book_id, base_run_id)
    base_env = json.loads((base_run_dir / "ir" / "blocks.json").read_text(encoding="utf-8"))
    base_pages = base_env.get("pages") or []
    post_blocks, _ = prepare_post_correction_blocks(
        list(base_env.get("blocks") or []),
        load_book_corrections(book_id, paths=repo),
        run_dir=base_run_dir,
        book_id=book_id,
        pages=base_pages,
        paths=repo,
    )
    return base_pages, post_blocks


def _cmd_record_rereads(args: argparse.Namespace, repo: RepoPaths) -> int:
    verif_path = (
        repo.run_dir(args.book_id, args.verify_id, kind="experiment")
        / "evidence"
        / "surgical_hotspot_verifications.json"
    )
    base_pages, post_blocks = _load_base_pages_and_blocks(args.book_id, verif_path, repo)
    res = record_machine_rereads(args.book_id, verif_path, pages=base_pages, blocks=post_blocks, paths=repo)
    print(json.dumps(res, indent=2))
    return 0


def _cmd_record_scan_checks(args: argparse.Namespace, repo: RepoPaths) -> int:
    check_path = Path(args.file)
    base_pages, post_blocks = _load_base_pages_and_blocks(args.book_id, check_path, repo)
    res = record_scan_checks(args.book_id, check_path, pages=base_pages, blocks=post_blocks, paths=repo)
    print(json.dumps(res, indent=2))
    return 0


def _cmd_publish(args: argparse.Namespace, repo: RepoPaths) -> int:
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


def _resolve_validate_edition_targets(args: argparse.Namespace, repo: RepoPaths) -> list[str]:
    if args.all:
        target_ids: list[str] = []
        if repo.books_dir.is_dir():
            for b_dir in sorted(d for d in repo.books_dir.iterdir() if d.is_dir() and (d / "book.toml").is_file()):
                bcfg = BookConfig.load(b_dir.name, paths=repo)
                if (repo.edition_dir(bcfg.collection, bcfg.book_id) / "edition_manifest.json").is_file():
                    target_ids.append(bcfg.book_id)
        return target_ids
    if args.book_id:
        return [args.book_id]
    raise ValueError("Pass a `book_id` or `--all` to `akshara validate-edition`.")


def _attach_batch_validator_failures(
    reports: dict[str, Any],
    owner_by_path: dict[str, str],
    failed_files: list[str],
    *,
    surface: str,
    code: str,
    message: str,
) -> None:
    for failed_p in failed_files:
        owner = owner_by_path.get(failed_p)
        if owner and owner in reports:
            reports[owner]["ok"] = False
            reports[owner]["valid"] = False
            reports[owner]["errors"].append({"surface": surface, "code": code, "file": failed_p, "message": message})
            reports[owner]["error_count"] = len(reports[owner]["errors"])


def _cmd_validate_edition(args: argparse.Namespace, repo: RepoPaths) -> int:
    target_ids = _resolve_validate_edition_targets(args, repo)
    reports: dict[str, Any] = {}
    all_ok = True
    tei_by_path: dict[str, str] = {}
    epub_by_path: dict[str, str] = {}
    for bid in target_ids:
        bcfg = BookConfig.load(bid, paths=repo)
        ed_dir = repo.edition_dir(bcfg.collection, bcfg.book_id)
        rep = validate_compiled_edition(ed_dir, require_shelf_and_proofing=args.strict_shelf)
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
            _attach_batch_validator_failures(
                reports,
                tei_by_path,
                list(tei_relaxng.get("failed_files") or []),
                surface="tei",
                code="tei_relaxng_invalid",
                message="Failed TEI P5 RelaxNG validation",
            )

    epubcheck_res = validate_epubcheck_batch(list(epub_by_path.keys()), paths=repo)
    if epubcheck_res.get("available") and not epubcheck_res.get("ok"):
        all_ok = False
        _attach_batch_validator_failures(
            reports,
            epub_by_path,
            list(epubcheck_res.get("failed_files") or []),
            surface="epub",
            code="epubcheck_invalid",
            message="Failed W3C EPUBCheck",
        )

    out = {
        "valid": all_ok,
        "checked_count": len(reports),
        "tei_relaxng": tei_relaxng,
        "epubcheck": epubcheck_res,
        "reports": reports,
    }
    print(json.dumps(out, indent=2))
    return 0 if all_ok else 1


def _cmd_shelf(args: argparse.Namespace, repo: RepoPaths) -> int:
    print(json.dumps(build_library_portals(collection_slug=args.collection, paths=repo), indent=2))
    return 0


def _cmd_benchmark(args: argparse.Namespace, repo: RepoPaths) -> int:
    if args.assembly_key:
        report = evaluate_assembly_key(paths=repo)
        if args.save_snapshot:
            atomic_write_json(Path(args.save_snapshot), report)
        print(json.dumps(report, indent=2))
        return (0 if report["ok"] else 1) if args.check else 0

    if args.corpus:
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

    if args.exam:
        if args.import_run:
            print(json.dumps(import_exam_run(repo, args.import_run, args.candidate)))
        return run_exam_command(repo, args.candidate, check=args.check, write_baseline=args.write_baseline)

    if not (args.book_id and args.run_id and args.ground_truth):
        raise SystemExit("Table mode needs book_id, --run-id and --ground-truth (or use --exam)")
    rdir = repo.find_run_dir(args.book_id, args.run_id)
    env = json.loads((rdir / "ir" / "blocks.json").read_text(encoding="utf-8"))
    print(json.dumps(score_table_ground_truth(env, args.ground_truth), indent=2))
    return 0


def _cmd_size_budget(args: argparse.Namespace, repo: RepoPaths) -> int:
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


def _cmd_status(_args: argparse.Namespace, repo: RepoPaths) -> int:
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


def _cmd_books(args: argparse.Namespace, repo: RepoPaths) -> int:
    mode = "all" if args.all else ("queued" if args.queued else "compiled")
    res = query_books_catalog(paths=repo, query=args.query, mode=mode)
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(format_books_table(res))
    return 0


def _cmd_gc(args: argparse.Namespace, repo: RepoPaths) -> int:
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


def _cmd_doctor(_args: argparse.Namespace, repo: RepoPaths) -> int:
    res = run_repo_doctor(paths=repo)
    print(json.dumps(res, indent=2))
    return 0 if res["ok"] else 1


_COMMAND_HANDLERS: dict[str, Callable[[argparse.Namespace, RepoPaths], int]] = {
    "audit-book": _cmd_audit_book,
    "benchmark": _cmd_benchmark,
    "books": _cmd_books,
    "compile": _cmd_compile,
    "diff-runs": _cmd_diff_runs,
    "doctor": _cmd_doctor,
    "export-proofing-shards": _cmd_export_proofing_shards,
    "extract": _cmd_extract,
    "fetch-archive": _cmd_fetch_archive,
    "fetch-scan-record": _cmd_fetch_scan_record,
    "gc": _cmd_gc,
    "import-legacy": _cmd_import_legacy,
    "init-book": _cmd_init_book,
    "intake": _cmd_intake,
    "intake-proofs": _cmd_intake_proofs,
    "passport": _cmd_passport,
    "prepare-source": _cmd_prepare_source,
    "publish": _cmd_publish,
    "record-rereads": _cmd_record_rereads,
    "record-scan-checks": _cmd_record_scan_checks,
    "review-plates": _cmd_review_plates,
    "review-sheets": _cmd_review_sheets,
    "rubric": _cmd_rubric,
    "shelf": _cmd_shelf,
    "signoff-page": _cmd_signoff_page,
    "size-budget": _cmd_size_budget,
    "status": _cmd_status,
    "triage-pdf": _cmd_triage_pdf,
    "validate-edition": _cmd_validate_edition,
    "verify-hotspots": _cmd_verify_hotspots,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    repo = RepoPaths.from_root(args.root)
    load_env(repo.root / ".env")
    handler = _COMMAND_HANDLERS.get(args.command)
    return handler(args, repo) if handler is not None else 1


if __name__ == "__main__":
    sys.exit(main())

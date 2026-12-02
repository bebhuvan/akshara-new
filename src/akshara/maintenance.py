"""Portfolio Observability (`CATALOG_STATUS.md`), Safe Workspace Cleanup (`gc`), & Health Check (`doctor`)."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_text
from akshara.core.config import BookConfig, CollectionConfig
from akshara.core.paths import RepoPaths
from akshara.core.pricing import ensure_priced_routes
from akshara.validation.compiled_edition import validate_compiled_edition


def _dir_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    total = 0
    for root, _, files in os.walk(path):
        for fname in files:
            try:
                total += (Path(root) / fname).stat().st_size
            except OSError:
                continue
    return total


def _fmt_mb(num_bytes: int) -> str:
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def _collect_book_paths(
    repo: RepoPaths,
    cfg: BookConfig,
    b_dir: Path,
    ed_root: Path,
    ast_file: Path,
) -> dict[str, str]:
    """Return repo-relative POSIX paths for existing book source and compiled edition artifacts."""
    paths: dict[str, str] = {"book_dir": f"books/{cfg.book_id}"}
    if (b_dir / "dossier.md").is_file():
        paths["dossier"] = f"books/{cfg.book_id}/dossier.md"
    if not ast_file.is_file():
        return paths

    rel_ed = ed_root.relative_to(repo.root).as_posix()
    paths["edition_dir"] = rel_ed
    if (ed_root / "web" / "index.html").is_file():
        paths["web"] = f"{rel_ed}/web/index.html"
    if (ed_root / "epub").is_dir():
        epub_files = sorted((ed_root / "epub").glob("*.epub"))
        if epub_files:
            paths["epub"] = epub_files[0].relative_to(repo.root).as_posix()
    if (ed_root / "markdown").is_dir() and any((ed_root / "markdown").glob("*.md")):
        paths["markdown"] = f"{rel_ed}/markdown"
    tei_file = ed_root / "tei" / f"{cfg.book_id}.tei.xml"
    if tei_file.is_file():
        paths["tei"] = f"{rel_ed}/tei/{cfg.book_id}.tei.xml"
    if (ed_root / "print").is_dir():
        print_files = sorted((ed_root / "print").glob("*.pdf")) or sorted((ed_root / "print").glob("*.html"))
        if print_files:
            paths["print"] = print_files[0].relative_to(repo.root).as_posix()
    if (ed_root / "datasets").is_dir() and any((ed_root / "datasets").iterdir()):
        paths["datasets"] = f"{rel_ed}/datasets"
    return paths


def _truncate_text(text: str, max_len: int) -> str:
    cleaned = " ".join((text or "").replace("|", "/").split())
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 1].rstrip() + "…"


def _format_author_summary(authors: list[str] | None, *, max_len: int = 45) -> str:
    joined = ", ".join(a for a in (authors or []) if a)
    return _truncate_text(joined, max_len) if joined else "—"


def _is_benchmark_pack(repo: RepoPaths, cfg: BookConfig) -> bool:
    if cfg.collection == "benchmarks" or cfg.book_id == "exam-v1":
        return True
    return bool(cfg.book_id.startswith("exam-") and (repo.root / "benchmarks" / "exam" / "exam.json").is_file())


def _format_open_format_links(paths: dict[str, str]) -> str:
    link_specs = (
        ("web", "Web"),
        ("epub", "EPUB"),
        ("markdown", "MD"),
        ("tei", "TEI"),
        ("print", "Print"),
        ("datasets", "CSV"),
        ("dossier", "Dossier"),
    )
    links = [f"[{label}]({paths[key]})" for key, label in link_specs if key in paths]
    return " · ".join(links) or "—"


def _inspect_run_folder(run_dir: Path, book_id: str, kind: str) -> dict[str, Any]:
    run_id = run_dir.name
    summary_path = run_dir / "run_summary.json"
    ledger_path = run_dir / "cost_ledger.json"
    ledger_jsonl_path = run_dir / "cost_ledger.jsonl"
    blocks_path = run_dir / "ir" / "blocks.json"

    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.is_file() else {}
    ledger = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.is_file() else {}

    raw_spent = ledger.get("total_spent_usd")
    spent = float(raw_spent if raw_spent is not None else (summary.get("total_spent_usd") or 0.0))
    if ledger_jsonl_path.is_file():
        try:
            jsonl_sum = 0.0
            for raw_line in ledger_jsonl_path.read_text(encoding="utf-8").splitlines():
                raw_line = raw_line.strip()
                if not raw_line:
                    continue
                rec = json.loads(raw_line)
                jsonl_sum += float(rec.get("cost_usd") or 0.0)
            if jsonl_sum > spent:
                spent = jsonl_sum
        except Exception:
            pass
    extracted_cnt = 0
    pdf_total = int(summary.get("pdf_page_count") or 0)
    status = str(summary.get("status") or ("complete" if blocks_path.is_file() else "incomplete"))
    models_map: dict[str, int] = dict(summary.get("models_by_page_count") or {})

    if blocks_path.is_file() and (not summary or pdf_total == 0):
        try:
            env = json.loads(blocks_path.read_text(encoding="utf-8"))
            pages = env.get("pages") or []
            pdf_total = int(env.get("page_count") or len(pages))
            extracted_cnt = sum(1 for p in pages if p.get("status") == "extracted")
            failed_cnt = sum(1 for p in pages if p.get("status") == "fail_closed")
            if failed_cnt > 0:
                status = "partial_failed"
            for p in pages:
                if p.get("status") == "extracted":
                    prov = p.get("provenance") or {}
                    m = str(prov.get("model") or prov.get("imported_from") or "unknown")
                    models_map[m] = models_map.get(m, 0) + 1
        except Exception:
            status = "corrupt_ir"
    else:
        extracted_cnt = int((summary.get("page_status_counts") or {}).get("extracted") or 0)

    ts_iso = str(summary.get("completed_at") or "")
    try:
        mtime = (blocks_path if blocks_path.is_file() else run_dir).stat().st_mtime
    except OSError:
        mtime = 0.0
    if not ts_iso and mtime > 0:
        ts_iso = datetime.fromtimestamp(mtime, tz=UTC).strftime("%Y-%m-%d %H:%M UTC")
    elif "T" in ts_iso:
        ts_iso = ts_iso[:16].replace("T", " ") + " UTC"

    renders_bytes = _dir_bytes(run_dir / "evidence" / "renders") + _dir_bytes(
        run_dir / "evidence" / "sideways_previews"
    )
    if blocks_path.is_file():
        ev_dir = run_dir / "evidence"
        if ev_dir.is_dir():
            renders_bytes += sum(f.stat().st_size for f in ev_dir.glob("batch_requests*.jsonl") if f.is_file())
            ca_dir = ev_dir / "continuation_arbiter"
            if ca_dir.is_dir():
                renders_bytes += sum(f.stat().st_size for f in ca_dir.glob("*batch_requests*.jsonl") if f.is_file())
    is_partial = bool(
        summary.get("is_partial_pages")
        if "is_partial_pages" in summary
        else (0 < extracted_cnt < max(1, pdf_total - 25) and kind == "experiment")
    )

    return {
        "book_id": book_id,
        "run_id": run_id,
        "kind": kind,
        "status": status,
        "is_partial": is_partial,
        "extracted_pages": extracted_cnt,
        "pdf_page_count": pdf_total,
        "models": models_map,
        "spend_usd": round(spent, 4),
        "renders_bytes": renders_bytes,
        "mtime": mtime,
        "timestamp": ts_iso,
        "has_blocks_ir": blocks_path.is_file()
        or (run_dir / "evidence" / "surgical_hotspot_verifications.json").is_file(),
        "path": str(run_dir),
    }


def build_catalog_status(
    paths: RepoPaths | None = None,
    *,
    write_markdown: bool = True,
) -> dict[str, Any]:
    """Scan `books/`, `workspace/`, and `library/` to build the master portfolio & run status ledger."""
    repo = paths or RepoPaths.from_root()
    book_dirs = (
        sorted(d for d in repo.books_dir.iterdir() if d.is_dir() and (d / "book.toml").is_file())
        if repo.books_dir.is_dir()
        else []
    )

    all_runs: list[dict[str, Any]] = []
    runs_by_book: dict[str, list[dict[str, Any]]] = {}
    for plane_dir, kind in [(repo.runs_dir, "canonical"), (repo.experiments_dir, "experiment")]:
        if not plane_dir.is_dir():
            continue
        for b_dir in sorted(d for d in plane_dir.iterdir() if d.is_dir()):
            for r_dir in sorted(d for d in b_dir.iterdir() if d.is_dir()):
                info = _inspect_run_folder(r_dir, b_dir.name, kind)
                all_runs.append(info)
                runs_by_book.setdefault(b_dir.name, []).append(info)

    all_runs.sort(key=lambda r: (r["mtime"], r["run_id"]), reverse=True)

    book_rows: list[dict[str, Any]] = []
    for b_dir in book_dirs:
        cfg = BookConfig.load(b_dir.name, paths=repo)
        b_runs = runs_by_book.get(cfg.book_id, [])
        canon_runs = sorted([r for r in b_runs if r["kind"] == "canonical"], key=lambda r: r["mtime"], reverse=True)
        exp_runs = sorted([r for r in b_runs if r["kind"] == "experiment"], key=lambda r: r["mtime"], reverse=True)

        ed_root = repo.edition_dir(cfg.collection, cfg.book_id)
        ed_manifest = (
            json.loads((ed_root / "edition_manifest.json").read_text(encoding="utf-8"))
            if (ed_root / "edition_manifest.json").is_file()
            else {}
        )
        rubric_doc = (
            json.loads((ed_root / "rubric_score.json").read_text(encoding="utf-8"))
            if (ed_root / "rubric_score.json").is_file()
            else {}
        )

        active_run = cfg.active_run_id or ed_manifest.get("run_id") or (canon_runs[0]["run_id"] if canon_runs else "")
        active_info = next((r for r in b_runs if r["run_id"] == active_run), None)

        # Detect uncompiled edits in `books/<book_id>/` newer than compiled `book_ast.json`
        ast_file = ed_root / "book_ast.json"
        has_uncompiled_edits = False
        if ast_file.is_file():
            ast_mtime = ast_file.stat().st_mtime
            watch_files = list((b_dir / "corrections").glob("*.json")) if (b_dir / "corrections").is_dir() else []
            if (b_dir / "human_pages").is_dir():
                watch_files.extend((b_dir / "human_pages").glob("p[0-9]*.json"))
            if (b_dir / "scan_checks").is_dir():
                watch_files.extend((b_dir / "scan_checks").glob("*.json"))
            for extra in (
                b_dir / "book.toml",
                b_dir / "chapter_map.json",
                b_dir / "proof_ledger.json",
                b_dir / "cover.png",
                b_dir / "scan_record.json",
            ):
                if extra.is_file():
                    watch_files.append(extra)
            if any(wf.stat().st_mtime > ast_mtime for wf in watch_files):
                has_uncompiled_edits = True

        q_sum = ed_manifest.get("quality_summary") or {}
        readiness = q_sum.get("readiness") or {}
        review_items = q_sum.get("review_items") or []
        ext_pages = int(readiness.get("extracted_page_count") or (active_info["extracted_pages"] if active_info else 0))
        ver_pages = int(readiness.get("human_verified_page_count") or 0)
        scan_pages = int(readiness.get("reread_page_count") or 0)
        proof_pct = round((ver_pages * 100.0 / ext_pages), 1) if ext_pages > 0 else 0.0
        scan_audit_pct = round((scan_pages * 100.0 / ext_pages), 1) if ext_pages > 0 else 0.0

        is_benchmark = _is_benchmark_pack(repo, cfg)
        rubric_score = rubric_doc.get("total_score", ed_manifest.get("rubric_score"))
        tier = ed_manifest.get("edition_tier") or (
            "benchmark"
            if is_benchmark
            else ("uncompiled" if canon_runs else "canary_only" if exp_runs else "registered")
        )

        if has_uncompiled_edits:
            next_action = f"Re-run `akshara compile {cfg.book_id}` (uncompiled edits in `books/{cfg.book_id}/`)"
        elif tier == "benchmark":
            next_action = "Offline regression guard (`akshara benchmark --exam --check`)"
        elif tier == "registered":
            next_action = "Prepare source & run canary (`akshara triage-pdf` -> `extract --kind experiment`)"
        elif tier == "canary_only":
            next_action = f"Inspect canary `{exp_runs[0]['run_id']}` -> run `--kind canonical --batch`"
        elif tier == "uncompiled":
            next_action = f"Compile edition: `akshara compile {cfg.book_id} --run-id {active_run}`"
        elif rubric_doc.get("next_actions"):
            next_action = str(rubric_doc["next_actions"][0])
        else:
            next_action = "Ready for public library / community proofreading"

        is_compiled = ast_file.is_file() and not is_benchmark
        src_pdf = cfg.resolve_source_pdf_path(paths=repo)
        source_pdf_present = bool(src_pdf and src_pdf.is_file())
        book_paths = _collect_book_paths(repo, cfg, b_dir, ed_root, ast_file)

        book_rows.append(
            {
                "book_id": cfg.book_id,
                "title": cfg.title,
                "authors": cfg.authors,
                "year": cfg.publication_year,
                "collection": cfg.collection,
                "reader_profile": str(cfg.extraction_overrides.get("reader_profile") or ""),
                "source_pdf_present": source_pdf_present,
                "is_compiled": is_compiled,
                "active_run_id": active_run or None,
                "canonical_run_count": len(canon_runs),
                "experiment_run_count": len(exp_runs),
                "latest_experiment_id": exp_runs[0]["run_id"] if exp_runs else None,
                "pdf_pages": active_info["pdf_page_count"] if active_info else 0,
                "book_spend_usd": round(sum(r["spend_usd"] for r in b_runs), 4),
                "rubric_score": rubric_score,
                "edition_tier": tier,
                "open_hotspots": (
                    int(readiness["open_hotspots"])
                    if "open_hotspots" in readiness
                    else sum(1 for i in review_items if i.get("severity") != "informational")
                )
                if ed_manifest
                else None,
                "proof_coverage_pct": proof_pct,
                "scan_audit_coverage_pct": scan_audit_pct,
                "has_uncompiled_edits": has_uncompiled_edits,
                "next_action": next_action,
                "paths": book_paths,
            }
        )

    canon_spend = round(sum(r["spend_usd"] for r in all_runs if r["kind"] == "canonical"), 4)
    exp_spend = round(sum(r["spend_usd"] for r in all_runs if r["kind"] == "experiment"), 4)
    ws_bytes = _dir_bytes(repo.workspace_dir)
    lib_bytes = _dir_bytes(repo.library_dir)
    renders_reclaimable = sum(r["renders_bytes"] for r in all_runs if r["has_blocks_ir"])

    status_doc = {
        "version": "catalog-status-v1",
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "portfolio": {
            "total_books": len(book_rows),
            "compiled_editions": sum(
                1
                for b in book_rows
                if b["edition_tier"] not in {"registered", "canary_only", "uncompiled", "benchmark"}
            ),
            "blocked_editions": sum(1 for b in book_rows if b["edition_tier"] == "blocked"),
            "community_editions": sum(1 for b in book_rows if b["edition_tier"] == "community"),
            "machine_checked_editions": sum(1 for b in book_rows if b["edition_tier"] == "machine_checked"),
            "source_certified_editions": sum(1 for b in book_rows if b["edition_tier"] == "source_certified"),
            "canonical_runs": sum(1 for r in all_runs if r["kind"] == "canonical"),
            "experiment_runs": sum(1 for r in all_runs if r["kind"] == "experiment"),
            "canonical_spend_usd": canon_spend,
            "experiment_spend_usd": exp_spend,
            "total_spend_usd": round(canon_spend + exp_spend, 4),
            "workspace_disk_mb": round(ws_bytes / (1024 * 1024), 2),
            "library_disk_mb": round(lib_bytes / (1024 * 1024), 2),
            "reclaimable_renders_mb": round(renders_reclaimable / (1024 * 1024), 2),
        },
        "books": book_rows,
        "runs": all_runs,
    }

    if write_markdown:
        repo.workspace_dir.mkdir(parents=True, exist_ok=True)
        lock_p = repo.workspace_dir / ".catalog_status.lock"
        with lock_p.open("a+", encoding="utf-8") as lfh:
            fcntl.flock(lfh.fileno(), fcntl.LOCK_EX)
            try:
                md = _render_catalog_status_md(status_doc)
                atomic_write_text(repo.root / "CATALOG_STATUS.md", md)
            finally:
                with contextlib.suppress(OSError):
                    fcntl.flock(lfh.fileno(), fcntl.LOCK_UN)
        status_doc["catalog_status_md"] = str(repo.root / "CATALOG_STATUS.md")

    return status_doc


def _render_catalog_status_md(doc: dict[str, Any]) -> str:
    pf = doc["portfolio"]
    compiled = [b for b in doc["books"] if b.get("is_compiled")]
    queued = [b for b in doc["books"] if not b.get("is_compiled")]
    lines = [
        "# Akshara Master Catalog & Run Ledger (`CATALOG_STATUS.md`)",
        "",
        f"> *Auto-generated by `uv run akshara status` on `{doc['generated_at']}`. Do not edit by hand.*",
        "",
        "## 1. Portfolio Snapshot & Local Shelves",
        "",
        f"- **Registered Books**: **{pf['total_books']}** "
        f"(`{pf['compiled_editions']}` compiled: `{pf['source_certified_editions']}` Source-Certified, "
        f"`{pf.get('machine_checked_editions', 0)}` Machine-Checked, `{pf['community_editions']}` Community"
        + (f", `{pf['blocked_editions']}` Blocked" if pf.get("blocked_editions", 0) else "")
        + ")",
        f"- **Extraction Runs**: **{pf['canonical_runs']}** canonical (`workspace/runs/`), **{pf['experiment_runs']}** experiments (`workspace/experiments/`)",
        f"- **Tracked API Spend**: **`${pf['total_spend_usd']:.4f}`** (`${pf['canonical_spend_usd']:.4f}` canonical + `${pf['experiment_spend_usd']:.4f}` experiments)",
        f"- **Disk Footprint**: `workspace/` = `{pf['workspace_disk_mb']:.2f} MB` (`{pf['reclaimable_renders_mb']:.2f} MB` regenerable PNG renders reclaimable via `akshara gc`), `library/` = `{pf['library_disk_mb']:.2f} MB`",
        "- **Browse Local Shelves**: [Master Library](library/index.html) · [Indian Economic History](library/indian-economic-history/index.html) · [General Heritage](library/general-heritage/index.html) *(CLI search: `uv run akshara books [query]`)*",
        "",
        "---",
        "",
        f"## 2. Digitized & Compiled Editions ({len(compiled)} Books)",
        "",
        "| # | Title & Author (`book_id`) | Year | Collection | Pages | Run | Rubric | Tier | Hotspots | Proofed | Open Formats |",
        "| ---: | :--- | :---: | :--- | ---: | :--- | ---: | :--- | ---: | ---: | :--- |",
    ]
    if not compiled:
        lines.append("| — | *(no compiled editions yet)* | — | — | — | — | — | — | — | — | — |")
    else:
        for idx, b in enumerate(compiled, start=1):
            auth = _format_author_summary(b.get("authors"))
            title_cell = f"**{_truncate_text(b['title'], 70)}** — {auth}<br>`{b['book_id']}`"
            rub_s = f"**{b['rubric_score']}**" if b["rubric_score"] is not None else "—"
            hot_s = str(b["open_hotspots"]) if b["open_hotspots"] is not None else "—"
            run_s = (
                f"`{b['active_run_id']}`"
                if b["active_run_id"]
                else (f"*(exp: `{b['latest_experiment_id']}`)*" if b["latest_experiment_id"] else "—")
            )
            stale_flag = " *(stale edits)*" if b["has_uncompiled_edits"] else ""
            cov_str = (
                f"{b['proof_coverage_pct']}%"
                if b["proof_coverage_pct"] > 0 or not b.get("scan_audit_coverage_pct")
                else f"{b['scan_audit_coverage_pct']}% *(re-read, machine)*"
            )
            formats = _format_open_format_links(b.get("paths") or {})
            lines.append(
                f"| {idx} | {title_cell} | {b['year'] or '—'} | `{b['collection']}` | "
                f"{b['pdf_pages'] or '—'} | {run_s} | {rub_s} | `{b['edition_tier']}`{stale_flag} | "
                f"{hot_s} | {cov_str} | {formats} |"
            )

    lines.extend(
        [
            "",
            "---",
            "",
            f"## 3. Queued & Benchmark Registry ({len(queued)} Uncompiled)",
            "",
            "| Title & Author (`book_id`) | Year | Profile | Source Scan | Run / Spend | Status | Next Action |",
            "| :--- | :---: | :--- | :--- | :--- | :--- | :--- |",
        ]
    )
    if not queued:
        lines.append("| *(no uncompiled queued books)* | — | — | — | — | — | — |")
    else:
        for b in queued:
            auth = _format_author_summary(b.get("authors"))
            title_cell = f"**{_truncate_text(b['title'], 70)}** — {auth}<br>`{b['book_id']}`"
            profile = b.get("reader_profile") or "default"
            scan_state = "`ready`" if b.get("source_pdf_present") else "`needs fetch-archive`"
            run_s = (
                f"`{b['active_run_id']}`"
                if b["active_run_id"]
                else (f"*(exp: `{b['latest_experiment_id']}`)*" if b["latest_experiment_id"] else "—")
            )
            stale_flag = " *(stale edits)*" if b["has_uncompiled_edits"] else ""
            lines.append(
                f"| {title_cell} | {b['year'] or '—'} | `{profile}` | {scan_state} | "
                f"{run_s} (`${b['book_spend_usd']:.2f}`) | `{b['edition_tier']}`{stale_flag} | {b['next_action']} |"
            )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 4. Chronological Run & Experiment Ledger",
            "",
            "| Timestamp | Book ID | Run ID | Plane | Pages | Models | Spend | Status | PNG Cache |",
            "| :--- | :--- | :--- | :---: | ---: | :--- | ---: | :--- | ---: |",
        ]
    )
    if not doc["runs"]:
        lines.append("| — | *(no runs yet)* | — | — | — | — | — | — | — |")
    else:
        for r in doc["runs"][:60]:
            mods = ", ".join(f"`{m}`({c})" for m, c in list(r["models"].items())[:2]) or "—"
            pg_str = (
                f"{r['extracted_pages']}/{r['pdf_page_count']}" if r["pdf_page_count"] else str(r["extracted_pages"])
            )
            lines.append(
                f"| `{r['timestamp']}` | `{r['book_id']}` | `{r['run_id']}` | `{r['kind']}` | "
                f"{pg_str} | {mods} | `${r['spend_usd']:.4f}` | `{r['status']}` | {_fmt_mb(r['renders_bytes'])} |"
            )
    lines.append("")
    return "\n".join(lines)


def _is_lock_file_active(lock_path: Path) -> bool:
    if not lock_path.is_file():
        return False
    try:
        with lock_path.open("a+", encoding="utf-8") as fh:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            with contextlib.suppress(OSError):
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except OSError:
        return False
    return False


def _is_run_active_or_pending_batch(run_dir: Path) -> bool:
    """Return True if an OS process holds `run.lock` or a submitted batch job has not yet written `ir/blocks.json`."""
    if _is_lock_file_active(run_dir / "run.lock"):
        return True
    batch_meta = run_dir / "evidence" / "batch_job.json"
    return bool(batch_meta.is_file() and not (run_dir / "ir" / "blocks.json").is_file())


def _stage_gc_candidate(
    candidates: list[dict[str, Any]],
    target: Path,
    category: str,
    reason: str,
    *,
    repo_root: Path,
    ws_root: Path,
    archive_cache_root: Path,
) -> None:
    resolved = target.resolve()
    allowed_roots = (ws_root, archive_cache_root) if category == "archive_download_cache" else (ws_root,)
    if not any(ar in resolved.parents for ar in allowed_roots):
        raise RuntimeError(f"Safety violation: refusing to touch path outside workspace/: {resolved}")
    if not resolved.exists():
        return
    size = _dir_bytes(resolved)
    if size == 0 and resolved.is_dir() and not any(resolved.iterdir()):
        return
    candidates.append(
        {
            "category": category,
            "path": resolved.relative_to(repo_root).as_posix(),
            "abs_path": resolved,
            "bytes": size,
            "size_mb": round(size / (1024 * 1024), 3),
            "reason": reason,
        }
    )


def _stage_completed_run_renders(repo: RepoPaths, stage_fn: Any) -> None:
    for plane in (repo.runs_dir, repo.experiments_dir):
        if not plane.is_dir():
            continue
        for b_dir in sorted(d for d in plane.iterdir() if d.is_dir()):
            for r_dir in sorted(d for d in b_dir.iterdir() if d.is_dir()):
                if _is_run_active_or_pending_batch(r_dir):
                    continue
                has_completed_ir = (r_dir / "ir" / "blocks.json").is_file() or (
                    r_dir / "evidence" / "surgical_hotspot_verifications.json"
                ).is_file()
                if not has_completed_ir:
                    continue
                for sub_name in ("renders", "sideways_previews"):
                    r_sub = r_dir / "evidence" / sub_name
                    if r_sub.is_dir() and any(r_sub.iterdir()):
                        stage_fn(
                            r_sub,
                            "regenerable_png_renders",
                            "Completed run (`ir/blocks.json` & `raw_pages/*.json` preserved)",
                        )
                ev_dir = r_dir / "evidence"
                if ev_dir.is_dir():
                    batch_files = sorted(ev_dir.glob("batch_requests*.jsonl")) + sorted(
                        (ev_dir / "continuation_arbiter").glob("*batch_requests*.jsonl")
                    )
                    for bfile in batch_files:
                        if bfile.is_file():
                            stage_fn(
                                bfile,
                                "regenerable_batch_payload",
                                "Completed run upload staging JSONL (`batch_job.json` & `raw_pages/*.json` preserved)",
                            )


def _stage_superseded_experiments(repo: RepoPaths, keep_experiments_per_book: int, stage_fn: Any) -> None:
    keep_n = max(0, int(keep_experiments_per_book))
    for b_dir in sorted(d for d in repo.experiments_dir.iterdir() if d.is_dir()):
        exp_dirs = sorted(
            (d for d in b_dir.iterdir() if d.is_dir()),
            key=lambda d: ((d / "ir" / "blocks.json") if (d / "ir" / "blocks.json").is_file() else d).stat().st_mtime,
            reverse=True,
        )
        for stale_exp in exp_dirs[keep_n:]:
            if not _is_run_active_or_pending_batch(stale_exp):
                stage_fn(
                    stale_exp,
                    "superseded_experiment",
                    f"Older than newest {keep_n} experiment(s) for `{b_dir.name}`",
                )


def _stage_archive_cache_dirs(repo: RepoPaths, archive_cache_root: Path, stage_fn: Any) -> None:
    books_by_archive_id: dict[str, list[BookConfig]] = {}
    if repo.books_dir.is_dir():
        for b_dir in sorted(d for d in repo.books_dir.iterdir() if d.is_dir() and (d / "book.toml").is_file()):
            bcfg = BookConfig.load(b_dir.name, paths=repo)
            if bcfg.archive_id.strip():
                books_by_archive_id.setdefault(bcfg.archive_id.strip(), []).append(bcfg)
    for cache_sub in sorted(d for d in archive_cache_root.iterdir() if d.is_dir()):
        if any(_is_lock_file_active(lk) for lk in cache_sub.glob("*.lock")):
            continue
        linked_books = books_by_archive_id.get(cache_sub.name, [])
        if linked_books and not all(
            (b.resolve_source_pdf_path(paths=repo) or Path("/nonexistent")).is_file() for b in linked_books
        ):
            continue
        stage_fn(
            cache_sub,
            "archive_download_cache",
            "Raw Archive.org `_jp2.zip` download cache (`.originals.pdf` preserved)",
        )


def _apply_gc_deletions(candidates: list[dict[str, Any]]) -> tuple[int, list[str]]:
    reclaimed_bytes = 0
    deleted_paths: list[str] = []
    seen_deleted: set[Path] = set()
    for item in sorted(candidates, key=lambda c: len(c["abs_path"].parts), reverse=True):
        target_p: Path = item["abs_path"]
        if any(parent in seen_deleted for parent in target_p.parents) or not target_p.exists():
            continue
        reclaimed_bytes += item["bytes"]
        if target_p.is_dir():
            shutil.rmtree(target_p)
        else:
            target_p.unlink()
        seen_deleted.add(target_p)
        deleted_paths.append(item["path"])
    return reclaimed_bytes, deleted_paths


def garbage_collect_workspace(
    paths: RepoPaths | None = None,
    *,
    apply: bool = False,
    prune_renders: bool = True,
    prune_previews: bool = True,
    prune_staging: bool = True,
    prune_old_experiments: bool = False,
    keep_experiments_per_book: int = 2,
    prune_archive_cache: bool = False,
) -> dict[str, Any]:
    """Safely reclaim regenerable workspace disk space without ever touching `books/`, `sources/*.originals.pdf`,
    `library/`, active/pending runs, or paid VLM JSON evidence (`raw_pages/`, `ir/blocks.json`, `cost_ledger.json`).

    Defaults to `apply=False` (dry-run preview); pass `apply=True` (`--apply`) to execute deletions.
    """
    repo = paths or RepoPaths.from_root()
    repo_root = repo.root.resolve()
    ws_root = repo.workspace_dir.resolve()
    archive_cache_root = (repo.sources_dir / "archive_cache").resolve()
    candidates: list[dict[str, Any]] = []

    def _stage(target: Path, category: str, reason: str) -> None:
        _stage_gc_candidate(
            candidates,
            target,
            category,
            reason,
            repo_root=repo_root,
            ws_root=ws_root,
            archive_cache_root=archive_cache_root,
        )

    if prune_renders:
        _stage_completed_run_renders(repo, _stage)
    if prune_previews and repo.previews_dir.is_dir():
        for child in sorted(repo.previews_dir.iterdir()):
            _stage(child, "preview_build", "Transient experiment preview build")
    if prune_staging and repo.builds_dir.is_dir():
        previews_resolved = repo.previews_dir.resolve()
        for child in sorted(repo.builds_dir.iterdir()):
            if child.resolve() != previews_resolved:
                _stage(child, "staging_build", "Transient public release staging output")
    if prune_old_experiments and repo.experiments_dir.is_dir():
        _stage_superseded_experiments(repo, keep_experiments_per_book, _stage)
    if prune_archive_cache and archive_cache_root.is_dir():
        _stage_archive_cache_dirs(repo, archive_cache_root, _stage)

    if apply:
        reclaimed_bytes, deleted_paths = _apply_gc_deletions(candidates)
    else:
        reclaimed_bytes, deleted_paths = sum(c["bytes"] for c in candidates), []

    public_items = [{k: v for k, v in c.items() if k != "abs_path"} for c in candidates]
    return {
        "mode": "applied" if apply else "dry_run",
        "candidate_count": len(public_items),
        "reclaimable_bytes": reclaimed_bytes,
        "reclaimable_mb": round(reclaimed_bytes / (1024 * 1024), 2),
        "deleted_paths": deleted_paths,
        "items": public_items,
    }


def _check_doc_sprawl(repo: RepoPaths, issues: list[dict[str, str]]) -> None:
    allowed_root_md = {"README.md", "AGENTS.md", "CATALOG_STATUS.md", "DECISIONS.md"}
    allowed_docs_md = {
        "MANIFESTO_AND_EVOLUTION.md",
        "DIGITIZATION_RUBRIC.md",
        "ARCHITECTURE.md",
        "HARD_WON_LESSONS.md",
        "BUILD_PLAN.md",
        "LAB_NOTEBOOK.md",
        "EXPERIMENTS.md",
    }
    extra_root_md = sorted(p.name for p in repo.root.glob("*.md") if p.name not in allowed_root_md)
    if extra_root_md:
        issues.append(
            {
                "severity": "warning",
                "check": "doc_sprawl",
                "message": f"Root Markdown sprawl detected ({extra_root_md}); keep only {sorted(allowed_root_md)}.",
            }
        )
    docs_dir = repo.root / "docs"
    if docs_dir.is_dir():
        extra_docs_md = sorted(p.name for p in docs_dir.glob("*.md") if p.name not in allowed_docs_md)
        if extra_docs_md:
            issues.append(
                {
                    "severity": "warning",
                    "check": "doc_sprawl",
                    "message": f"`docs/` Markdown sprawl detected ({extra_docs_md}); append experiment notes to `docs/LAB_NOTEBOOK.md` instead.",
                }
            )
        extra_doc_dirs = sorted(d.name for d in docs_dir.iterdir() if d.is_dir())
        if extra_doc_dirs:
            issues.append(
                {
                    "severity": "warning",
                    "check": "doc_sprawl",
                    "message": f"Unexpected subdirectories in `docs/` ({extra_doc_dirs}); keep all 7 canonical docs flat inside `docs/`.",
                }
            )

    reviews_dir = repo.root / "reviews"
    if reviews_dir.is_dir():
        active_reviews = sorted(p.name for p in reviews_dir.glob("*.md"))
        if len(active_reviews) > 5:
            issues.append(
                {
                    "severity": "warning",
                    "check": "doc_sprawl",
                    "message": (
                        f"Active `reviews/` brief cap exceeded ({len(active_reviews)} > 5: {active_reviews}); "
                        "archive superseded briefs in `reviews/archive/`."
                    ),
                }
            )

    for code_dir_name in ("src", "tests"):
        code_dir = repo.root / code_dir_name
        if code_dir.is_dir():
            stray_code_md = sorted(p.relative_to(repo.root).as_posix() for p in code_dir.rglob("*.md"))
            if stray_code_md:
                issues.append(
                    {
                        "severity": "warning",
                        "check": "doc_sprawl",
                        "message": f"Markdown files are forbidden inside `{code_dir_name}/`: {stray_code_md}.",
                    }
                )


def run_repo_doctor(paths: RepoPaths | None = None) -> dict[str, Any]:
    """Run 1-second health checks across `.env`, `config/pricing.json`, `books/`, and `workspace/`."""
    repo = paths or RepoPaths.from_root()
    issues: list[dict[str, str]] = []

    env_presence = {
        "GEMINI_API_KEY": bool(os.environ.get("GEMINI_API_KEY", "").strip()),
        "ANTHROPIC_API_KEY": bool(os.environ.get("ANTHROPIC_API_KEY", "").strip()),
        "QWEN_OR_DASHSCOPE_API_KEY": bool(
            (os.environ.get("QWEN_CLOUD_API_KEY") or os.environ.get("DASHSCOPE_API_KEY") or "").strip()
        ),
        "OPENROUTER_API_KEY": bool(os.environ.get("OPENROUTER_API_KEY", "").strip()),
    }
    if not env_presence["GEMINI_API_KEY"]:
        issues.append(
            {"severity": "warning", "check": "env", "message": "GEMINI_API_KEY is not set in environment/.env."}
        )

    if repo.collections_dir.is_dir():
        for toml_p in sorted(repo.collections_dir.glob("*.toml")):
            coll = CollectionConfig.load(toml_p.stem, paths=repo)
            ext = coll.extraction
            raw_tert_model = ext.get("tertiary_fallback_model", "gemini-3.8-flash")
            tert_model = str(raw_tert_model).strip() if raw_tert_model is not None else "gemini-3.8-flash"
            routes = [
                (str(ext.get("primary_provider") or "gemini"), str(ext.get("primary_model") or "gemini-3.8-flash")),
                (
                    str(ext.get("secondary_fallback_provider") or "gemini"),
                    str(ext.get("secondary_fallback_model") or "gemini-4-neon"),
                ),
                (
                    str(ext.get("complex_rescue_provider") or "gemini"),
                    str(ext.get("complex_rescue_model") or "gemini-4-neon"),
                ),
            ]
            if tert_model:
                routes.append((str(ext.get("tertiary_fallback_provider") or "gemini"), tert_model))
            try:
                ensure_priced_routes(routes, root=str(repo.root))
            except Exception as exc:
                issues.append({"severity": "error", "check": f"pricing:{coll.slug}", "message": str(exc)})

    catalog = build_catalog_status(paths=repo, write_markdown=False)
    for b in catalog["books"]:
        cfg = BookConfig.load(b["book_id"], paths=repo)
        if cfg.source_pdf and not Path(cfg.source_pdf).is_file() and not (repo.root / cfg.source_pdf).is_file():
            issues.append(
                {
                    "severity": "info",
                    "check": f"book:{cfg.book_id}",
                    "message": f"Configured `source_pdf` ({cfg.source_pdf}) not present on local disk.",
                }
            )
        if b["has_uncompiled_edits"]:
            issues.append(
                {
                    "severity": "warning",
                    "check": f"book:{cfg.book_id}",
                    "message": f"`books/{cfg.book_id}/` has edits newer than compiled `book_ast.json` — run `akshara compile {cfg.book_id}`.",
                }
            )
        hp_dir = repo.book_dir(cfg.book_id) / "human_pages"
        if hp_dir.is_dir():
            from akshara.proofing.human_pages import load_human_pages

            try:
                load_human_pages(cfg.book_id, paths=repo)
            except Exception as exc:
                issues.append({"severity": "error", "check": f"human_pages:{cfg.book_id}", "message": str(exc)})
        ledger_path = repo.book_dir(cfg.book_id) / "proof_ledger.json"
        if ledger_path.is_file():
            from akshara.proofing.ledger import load_proof_ledger

            try:
                load_proof_ledger(cfg.book_id, paths=repo, verify_evidence_files=True)
            except Exception as exc:
                issues.append({"severity": "error", "check": f"proof_ledger:{cfg.book_id}", "message": str(exc)})
        ed_dir = repo.edition_dir(cfg.collection, cfg.book_id)
        if (ed_dir / "edition_manifest.json").is_file():
            ed_val = validate_compiled_edition(ed_dir, require_shelf_and_proofing=False)
            for err in ed_val.get("errors", []):
                issues.append(
                    {
                        "severity": "error",
                        "check": f"edition:{cfg.book_id}",
                        "message": f"{err.get('code') or err.get('category')}: {err.get('message')}",
                    }
                )

    _check_doc_sprawl(repo, issues)
    gc_preview = garbage_collect_workspace(paths=repo, apply=False)
    return {
        "ok": not any(i["severity"] == "error" for i in issues),
        "env_keys_configured": env_presence,
        "portfolio": catalog["portfolio"],
        "gc_reclaimable_mb": gc_preview["reclaimable_mb"],
        "issues": issues,
    }


def query_books_catalog(
    paths: RepoPaths | None = None,
    *,
    query: str | None = None,
    mode: str = "compiled",
) -> dict[str, Any]:
    """Search digitized editions (default) or queued books by title, author, year, collection, or slug."""
    doc = build_catalog_status(paths=paths, write_markdown=False)
    if mode == "compiled":
        pool = [b for b in doc["books"] if b.get("is_compiled")]
    elif mode == "queued":
        pool = [b for b in doc["books"] if not b.get("is_compiled") and b["edition_tier"] != "benchmark"]
    elif mode == "all":
        pool = [b for b in doc["books"] if b["edition_tier"] != "benchmark"]
    else:
        raise ValueError(f"Unsupported books catalog query mode: {mode!r}")

    q_clean = (query or "").strip()
    if q_clean:
        tokens = q_clean.casefold().split()
        matches: list[dict[str, Any]] = []
        for b in pool:
            haystack = " ".join(
                [
                    b["book_id"],
                    b["title"],
                    " ".join(b.get("authors") or []),
                    str(b.get("year") or ""),
                    b["collection"],
                    b.get("reader_profile") or "",
                    b["edition_tier"],
                ]
            ).casefold()
            if all(tok in haystack for tok in tokens):
                matches.append(b)
    else:
        matches = pool

    return {
        "mode": mode,
        "query": q_clean,
        "match_count": len(matches),
        "total_compiled": doc["portfolio"]["compiled_editions"],
        "books": matches,
    }


def format_books_table(result: dict[str, Any]) -> str:
    """Format `query_books_catalog` output for crisp 1-second terminal book discovery."""
    mode = result["mode"]
    label = "Digitized books" if mode == "compiled" else ("Queued books" if mode == "queued" else "Catalog books")
    books = result["books"]
    lines = [
        f"{label}: {result['match_count']} matched (of {result['total_compiled']} compiled editions)"
        + (f" for query {result['query']!r}" if result["query"] else "")
    ]
    if not books:
        lines.append("  (no matching books)")
        return "\n".join(lines)

    show_paths = bool(result["query"]) or len(books) <= 12
    path_labels = (
        ("web", "web"),
        ("epub", "epub"),
        ("markdown", "md"),
        ("tei", "tei"),
        ("print", "print"),
        ("datasets", "csv"),
        ("dossier", "dossier"),
        ("book_dir", "book"),
    )
    for idx, b in enumerate(books, start=1):
        year = str(b.get("year") or "—")
        auth = _format_author_summary(b.get("authors"), max_len=36)
        rub = f"{b['rubric_score']}" if b.get("rubric_score") is not None else "—"
        pages = f"{b['pdf_pages']}p" if b.get("pdf_pages") else "—"
        extra = ""
        if not b.get("is_compiled"):
            scan_state = "source ready" if b.get("source_pdf_present") else "needs fetch-archive"
            extra = f" | {scan_state}"
        lines.append(
            f"[{idx:>2}] {year:>4} | {b['title']} — {auth} ({b['book_id']}) | "
            f"{b['edition_tier']} ({rub}) | {pages}{extra}"
        )
        if show_paths:
            paths = b.get("paths") or {}
            for key, label_key in path_labels:
                if key in paths:
                    lines.append(f"      {label_key}: {paths[key]}")

    if not result["query"] and len(books) > 12:
        lines.append(
            "Tip: pass a title/author/year filter (e.g. 'uv run akshara books moreland') "
            "to print direct Web/EPUB/TEI/Markdown file paths."
        )
    return "\n".join(lines)

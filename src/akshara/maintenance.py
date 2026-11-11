"""Portfolio Observability (`CATALOG_STATUS.md`), Safe Workspace Cleanup (`gc`), & Health Check (`doctor`)."""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_text
from akshara.core.config import BookConfig, CollectionConfig
from akshara.core.paths import RepoPaths
from akshara.core.pricing import ensure_priced_routes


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


def _inspect_run_folder(run_dir: Path, book_id: str, kind: str) -> dict[str, Any]:
    run_id = run_dir.name
    summary_path = run_dir / "run_summary.json"
    ledger_path = run_dir / "cost_ledger.json"
    blocks_path = run_dir / "ir" / "blocks.json"

    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.is_file() else {}
    ledger = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.is_file() else {}

    spent = float(
        ledger.get("total_spent_usd")
        if ledger.get("total_spent_usd") is not None
        else (summary.get("total_spent_usd") or 0.0)
    )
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
        ts_iso = datetime.fromtimestamp(mtime, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    elif "T" in ts_iso:
        ts_iso = ts_iso[:16].replace("T", " ") + " UTC"

    renders_bytes = _dir_bytes(run_dir / "evidence" / "renders") + _dir_bytes(
        run_dir / "evidence" / "sideways_previews"
    )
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
        "has_blocks_ir": blocks_path.is_file(),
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
            for extra in (b_dir / "chapter_map.json", b_dir / "proof_ledger.json"):
                if extra.is_file():
                    watch_files.append(extra)
            if any(wf.stat().st_mtime > ast_mtime for wf in watch_files):
                has_uncompiled_edits = True

        q_sum = ed_manifest.get("quality_summary") or {}
        readiness = q_sum.get("readiness") or {}
        review_items = q_sum.get("review_items") or []
        ext_pages = int(readiness.get("extracted_page_count") or (active_info["extracted_pages"] if active_info else 0))
        ver_pages = int(readiness.get("human_verified_page_count") or 0)
        proof_pct = round((ver_pages * 100.0 / ext_pages), 1) if ext_pages > 0 else 0.0

        rubric_score = rubric_doc.get("total_score", ed_manifest.get("rubric_score"))
        tier = ed_manifest.get("edition_tier") or ("uncompiled" if canon_runs else "canary_only" if exp_runs else "registered")

        if has_uncompiled_edits:
            next_action = f"Re-run `akshara compile {cfg.book_id}` (uncompiled edits in `books/{cfg.book_id}/`)"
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

        book_rows.append(
            {
                "book_id": cfg.book_id,
                "title": cfg.title,
                "year": cfg.publication_year,
                "collection": cfg.collection,
                "active_run_id": active_run or None,
                "canonical_run_count": len(canon_runs),
                "experiment_run_count": len(exp_runs),
                "latest_experiment_id": exp_runs[0]["run_id"] if exp_runs else None,
                "pdf_pages": active_info["pdf_page_count"] if active_info else 0,
                "book_spend_usd": round(sum(r["spend_usd"] for r in b_runs), 4),
                "rubric_score": rubric_score,
                "edition_tier": tier,
                "open_hotspots": len(review_items) if ed_manifest else None,
                "proof_coverage_pct": proof_pct,
                "has_uncompiled_edits": has_uncompiled_edits,
                "next_action": next_action,
            }
        )

    canon_spend = round(sum(r["spend_usd"] for r in all_runs if r["kind"] == "canonical"), 4)
    exp_spend = round(sum(r["spend_usd"] for r in all_runs if r["kind"] == "experiment"), 4)
    ws_bytes = _dir_bytes(repo.workspace_dir)
    lib_bytes = _dir_bytes(repo.library_dir)
    renders_reclaimable = sum(r["renders_bytes"] for r in all_runs if r["has_blocks_ir"])

    status_doc = {
        "version": "catalog-status-v1",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "portfolio": {
            "total_books": len(book_rows),
            "compiled_editions": sum(1 for b in book_rows if b["edition_tier"] not in {"registered", "canary_only", "uncompiled"}),
            "community_editions": sum(1 for b in book_rows if b["edition_tier"] == "community"),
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
        md = _render_catalog_status_md(status_doc)
        atomic_write_text(repo.root / "CATALOG_STATUS.md", md)
        status_doc["catalog_status_md"] = str(repo.root / "CATALOG_STATUS.md")

    return status_doc


def _render_catalog_status_md(doc: dict[str, Any]) -> str:
    pf = doc["portfolio"]
    lines = [
        "# Akshara Master Catalog & Run Ledger (`CATALOG_STATUS.md`)",
        "",
        f"> *Auto-generated by `uv run akshara status` on `{doc['generated_at']}`. Do not edit by hand.*",
        "",
        "## 1. Portfolio Snapshot",
        "",
        f"- **Registered Books**: **{pf['total_books']}** "
        f"(`{pf['compiled_editions']}` compiled: `{pf['source_certified_editions']}` Source-Certified, `{pf['community_editions']}` Community)",
        f"- **Extraction Runs**: **{pf['canonical_runs']}** canonical (`workspace/runs/`), **{pf['experiment_runs']}** experiments (`workspace/experiments/`)",
        f"- **Tracked API Spend**: **`${pf['total_spend_usd']:.4f}`** (`${pf['canonical_spend_usd']:.4f}` canonical + `${pf['experiment_spend_usd']:.4f}` experiments)",
        f"- **Disk Footprint**: `workspace/` = `{pf['workspace_disk_mb']:.2f} MB` (`{pf['reclaimable_renders_mb']:.2f} MB` regenerable PNG renders reclaimable via `akshara gc`), `library/` = `{pf['library_disk_mb']:.2f} MB`",
        "",
        "---",
        "",
        "## 2. Master Book Matrix",
        "",
        "| Book ID | Year | Collection | Active Run | Pages | Spend | Rubric | Tier | Hotspots | Proofed | Next Action |",
        "| :--- | :---: | :--- | :--- | ---: | ---: | ---: | :--- | ---: | ---: | :--- |",
    ]
    for b in doc["books"]:
        rub_s = f"**{b['rubric_score']}**" if b["rubric_score"] is not None else "—"
        hot_s = str(b["open_hotspots"]) if b["open_hotspots"] is not None else "—"
        run_s = (
            f"`{b['active_run_id']}`"
            if b["active_run_id"]
            else (f"*(exp: `{b['latest_experiment_id']}`)*" if b["latest_experiment_id"] else "—")
        )
        stale_flag = " *(stale edits)*" if b["has_uncompiled_edits"] else ""
        lines.append(
            f"| `{b['book_id']}` | {b['year'] or '—'} | `{b['collection']}` | {run_s} | "
            f"{b['pdf_pages'] or '—'} | `${b['book_spend_usd']:.2f}` | {rub_s} | "
            f"`{b['edition_tier']}`{stale_flag} | {hot_s} | {b['proof_coverage_pct']}% | {b['next_action']} |"
        )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 3. Chronological Run & Experiment Ledger",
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
            pg_str = f"{r['extracted_pages']}/{r['pdf_page_count']}" if r["pdf_page_count"] else str(r["extracted_pages"])
            lines.append(
                f"| `{r['timestamp']}` | `{r['book_id']}` | `{r['run_id']}` | `{r['kind']}` | "
                f"{pg_str} | {mods} | `${r['spend_usd']:.4f}` | `{r['status']}` | {_fmt_mb(r['renders_bytes'])} |"
            )
    lines.append("")
    return "\n".join(lines)


def garbage_collect_workspace(
    paths: RepoPaths | None = None,
    *,
    apply: bool = False,
    prune_renders: bool = True,
    prune_previews: bool = True,
    prune_staging: bool = True,
    prune_old_experiments: bool = False,
    keep_experiments_per_book: int = 2,
) -> dict[str, Any]:
    """Safely reclaim regenerable workspace disk space without ever touching `books/`, `sources/`, `library/`,
    or paid VLM JSON evidence (`raw_pages/`, `ir/blocks.json`, `cost_ledger.json`).

    Defaults to `apply=False` (dry-run preview); pass `apply=True` (`--apply`) to execute deletions.
    """
    repo = paths or RepoPaths.from_root()
    ws_root = repo.workspace_dir.resolve()
    candidates: list[dict[str, Any]] = []

    def _stage_dir_removal(target: Path, category: str, reason: str) -> None:
        resolved = target.resolve()
        if ws_root not in resolved.parents:
            raise RuntimeError(f"Safety violation: refusing to touch path outside workspace/: {resolved}")
        if not resolved.exists():
            return
        size = _dir_bytes(resolved)
        if size == 0 and resolved.is_dir() and not any(resolved.iterdir()):
            return
        candidates.append(
            {
                "category": category,
                "path": resolved.relative_to(repo.root.resolve()).as_posix(),
                "abs_path": resolved,
                "bytes": size,
                "size_mb": round(size / (1024 * 1024), 3),
                "reason": reason,
            }
        )

    if prune_renders:
        for plane in (repo.runs_dir, repo.experiments_dir):
            if not plane.is_dir():
                continue
            for b_dir in sorted(d for d in plane.iterdir() if d.is_dir()):
                for r_dir in sorted(d for d in b_dir.iterdir() if d.is_dir()):
                    if not (r_dir / "ir" / "blocks.json").is_file():
                        continue
                    for sub_name in ("renders", "sideways_previews"):
                        r_sub = r_dir / "evidence" / sub_name
                        if r_sub.is_dir() and any(r_sub.iterdir()):
                            _stage_dir_removal(
                                r_sub,
                                "regenerable_png_renders",
                                "Completed run (`ir/blocks.json` & `raw_pages/*.json` preserved)",
                            )

    if prune_previews and repo.previews_dir.is_dir():
        for child in sorted(repo.previews_dir.iterdir()):
            _stage_dir_removal(child, "preview_build", "Transient experiment preview build")

    if prune_staging and repo.builds_dir.is_dir():
        for child in sorted(repo.builds_dir.iterdir()):
            if child.resolve() == repo.previews_dir.resolve():
                continue
            _stage_dir_removal(child, "staging_build", "Transient public release staging output")

    if prune_old_experiments and repo.experiments_dir.is_dir():
        keep_n = max(0, int(keep_experiments_per_book))
        for b_dir in sorted(d for d in repo.experiments_dir.iterdir() if d.is_dir()):
            exp_dirs = sorted(
                (d for d in b_dir.iterdir() if d.is_dir()),
                key=lambda d: ((d / "ir" / "blocks.json") if (d / "ir" / "blocks.json").is_file() else d).stat().st_mtime,
                reverse=True,
            )
            for stale_exp in exp_dirs[keep_n:]:
                _stage_dir_removal(
                    stale_exp,
                    "superseded_experiment",
                    f"Older than newest {keep_n} experiment(s) for `{b_dir.name}`",
                )

    reclaimed_bytes = 0
    deleted_paths: list[str] = []
    if apply:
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
    else:
        reclaimed_bytes = sum(c["bytes"] for c in candidates)

    public_items = [{k: v for k, v in c.items() if k != "abs_path"} for c in candidates]
    return {
        "mode": "applied" if apply else "dry_run",
        "candidate_count": len(public_items),
        "reclaimable_bytes": reclaimed_bytes,
        "reclaimable_mb": round(reclaimed_bytes / (1024 * 1024), 2),
        "deleted_paths": deleted_paths,
        "items": public_items,
    }


def run_repo_doctor(paths: RepoPaths | None = None) -> dict[str, Any]:
    """Run 1-second health checks across `.env`, `config/pricing.json`, `books/`, and `workspace/`."""
    repo = paths or RepoPaths.from_root()
    issues: list[dict[str, str]] = []

    env_presence = {
        "GEMINI_API_KEY": bool(os.environ.get("GEMINI_API_KEY", "").strip()),
        "QWEN_OR_DASHSCOPE_API_KEY": bool(
            (os.environ.get("QWEN_CLOUD_API_KEY") or os.environ.get("DASHSCOPE_API_KEY") or "").strip()
        ),
        "OPENROUTER_API_KEY": bool(os.environ.get("OPENROUTER_API_KEY", "").strip()),
    }
    if not env_presence["GEMINI_API_KEY"]:
        issues.append({"severity": "warning", "check": "env", "message": "GEMINI_API_KEY is not set in environment/.env."})

    if repo.collections_dir.is_dir():
        for toml_p in sorted(repo.collections_dir.glob("*.toml")):
            coll = CollectionConfig.load(toml_p.stem, paths=repo)
            ext = coll.extraction
            routes = [
                (str(ext.get("primary_provider") or "gemini"), str(ext.get("primary_model") or "gemini-3.8-flash")),
                (
                    str(ext.get("secondary_fallback_provider") or "gemini"),
                    str(ext.get("secondary_fallback_model") or "gemini-3-flash-preview"),
                ),
                (
                    str(ext.get("recitation_fallback_provider") or "qwen_cloud"),
                    str(ext.get("recitation_fallback_model") or "qwen3.7-flash"),
                ),
                (
                    str(ext.get("complex_rescue_provider") or "gemini"),
                    str(ext.get("complex_rescue_model") or "gemini-4-argon"),
                ),
            ]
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

    allowed_root_md = {"README.md", "AGENTS.md", "CATALOG_STATUS.md"}
    allowed_docs_md = {
        "MANIFESTO_AND_EVOLUTION.md",
        "DIGITIZATION_RUBRIC.md",
        "ARCHITECTURE.md",
        "HARD_WON_LESSONS.md",
        "BUILD_PLAN.md",
        "LAB_NOTEBOOK.md",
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

    gc_preview = garbage_collect_workspace(paths=repo, apply=False)
    return {
        "ok": not any(i["severity"] == "error" for i in issues),
        "env_keys_configured": env_presence,
        "portfolio": catalog["portfolio"],
        "gc_reclaimable_mb": gc_preview["reclaimable_mb"],
        "issues": issues,
    }

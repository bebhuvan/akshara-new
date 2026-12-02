"""Zone B Post-Assembly Secondary Audit & Adjudication Pass (`D49` — `akshara audit-book`).

Orchestrates Pass A (`audit_pass_a`), Pass B (`audit_crops` + `audit_adjudicate`),
Gemini Batch / live execution with `CostLedger`, and Gate 3 transactional compile +
non-regression bisect before atomic commit through `books/<book_id>/`.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from akshara.compiler.book_ast import build_book_ast
from akshara.compiler.library_staging import compile_all_formats
from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.core.cost import CostCeilingExceeded, CostLedger, CostSlot, release_error_or_record
from akshara.core.paths import RepoPaths
from akshara.core.pricing import conservative_call_reservation_usd, ensure_priced_routes, estimate_cost_usd
from akshara.core.schema import load_prompt, validate_data
from akshara.extraction.audit_adjudicate import adjudicate_pass_b_responses, verify_token_scoped_edit
from akshara.extraction.audit_crops import build_pass_b_queue, render_pass_b_requests
from akshara.extraction.audit_pass_a import (
    build_ast_structural_digest,
    chunk_structural_digest,
    discover_locks,
    nonstale_machine_pages,
    update_ledger_dict_hashes,
    validate_chapter_map_proposal,
    verify_pass_a_char_conservation,
)
from akshara.proofing.corrections import apply_book_corrections, load_book_corrections, prepare_post_correction_blocks
from akshara.proofing.ledger import load_proof_ledger, record_scan_checks
from akshara.providers import (
    AnthropicProvider,
    BatchItemRequest,
    GeminiProvider,
    ProviderError,
    ProviderRequest,
    ProviderSuccess,
    build_provider,
)
from akshara.rubric import score_edition_rubric
from akshara.validation import run_all_validators
from akshara.validation.compiled_edition import (
    count_ast_leaked_entities_and_pseudo_tags,
    count_ast_thead_rowspan_overflows,
    validate_compiled_edition,
    validate_epubcheck_batch,
    validate_tei_relaxng,
)

__all__ = [
    "build_ast_structural_digest",
    "discover_community_audit_targets",
    "run_post_assembly_audit",
    "verify_pass_a_char_conservation",
    "verify_token_scoped_edit",
]


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_model_route(model_spec: str) -> tuple[str, str]:
    raw = str(model_spec or "gemini/gemini-4-neon").strip()
    if "/" in raw:
        prov, mod = raw.split("/", 1)
        return prov.strip(), mod.strip()
    return "gemini", raw


def _write_auto_qa(book_id: str, run_id: str, model_name: str, corrs: list[dict[str, Any]], repo: RepoPaths) -> Path:
    target = repo.book_dir(book_id) / "corrections" / "auto_qa.json"
    payload = {
        "version": "correction-v2",
        "book_id": book_id,
        "run_id": run_id,
        "reviewer": f"audit-book:{model_name}",
        "generated_by": f"audit-book:{model_name}",
        "corrections": corrs,
    }
    validate_data("correction_and_proof", payload)
    return atomic_write_json(target, payload)


def _stage_temp_repo(repo: RepoPaths, book_id: str, troot: Path) -> RepoPaths:
    for sub in ("collections", "config", "schemas", "prompts", "assets", "sources", "workspace"):
        if (repo.root / sub).exists():
            (troot / sub).symlink_to(repo.root / sub)
    shutil.copytree(repo.book_dir(book_id), troot / "books" / book_id)
    return RepoPaths.from_root(troot)


def _assemble_ast(
    book: BookConfig,
    envelope: dict[str, Any],
    base_run_dir: Path,
    cont: dict[str, Any],
    blind: list[dict[str, Any]],
    repo: RepoPaths,
) -> dict[str, Any]:
    return build_book_ast(
        book,
        envelope,
        continuation_decisions=cont,
        blind_totals_findings=blind,
        source_pdf_path=None,
        figures_out_dir=None,
        run_dir=base_run_dir,
        paths=repo,
    )


def _build_ephemeral_ast(
    book: BookConfig,
    envelope: dict[str, Any],
    base_run_dir: Path,
    continuation_decisions: dict[str, Any],
    blind_findings: list[dict[str, Any]],
    auto_qa_corrs: list[dict[str, Any]],
    model_name: str,
    repo: RepoPaths,
) -> dict[str, Any]:
    """Assemble in-memory `BookAST` against `canonical.json` + `auto_qa_corrs` without mutating disk."""
    with tempfile.TemporaryDirectory() as tmp:
        trepo = _stage_temp_repo(repo, book.book_id, Path(tmp))
        if auto_qa_corrs:
            _write_auto_qa(book.book_id, str(envelope["run_id"]), model_name, auto_qa_corrs, trepo)
        else:
            (trepo.book_dir(book.book_id) / "corrections" / "auto_qa.json").unlink(missing_ok=True)
        return _assemble_ast(book, envelope, base_run_dir, continuation_decisions, blind_findings, trepo)


def _execute_provider_requests(
    requests: list[tuple[str, ProviderRequest]],
    *,
    provider: Any,
    ledger: CostLedger,
    raw_dir: Path,
    stage: str,
    use_batch: bool,
    audit_root: Path,
    est_in_per_req: int,
    est_out_per_req: int,
    pricing_root: str | None = None,
) -> dict[str, ProviderSuccess]:
    raw_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, ProviderSuccess] = {}
    pending: list[tuple[str, ProviderRequest]] = []
    prev_billed_jobs: dict[str, set[str]] = {}
    prev_billed_recorded: set[str] = set()
    for key, req in requests:
        rf = raw_dir / f"{key}.json"
        if rf.is_file():
            cached = json.loads(rf.read_text(encoding="utf-8"))
            if cached.get("ok") and isinstance(cached.get("data"), dict):
                results[key] = ProviderSuccess(
                    data=cached["data"],
                    raw_response=cached.get("raw_response") or {},
                    provenance=cached.get("provenance") or {},
                )
                continue
            if cached.get("ok") is False:
                if isinstance(cached.get("billed_batch_jobs"), list):
                    prev_billed_jobs[key] = {str(j) for j in cached["billed_batch_jobs"] if j}
                if cached.get("billed_recorded"):
                    prev_billed_recorded.add(key)
                if any(tag in str(cached.get("error") or "") for tag in ("RECITATION", "SAFETY")):
                    continue
        pending.append((key, req))
    if not pending:
        return results

    def _record_success(key: str, res: ProviderSuccess, reserved: float | CostSlot, *, is_batch: bool) -> None:
        prov = res.provenance
        ledger.release_and_record(
            reserved,
            stage=f"{stage}_batch" if is_batch else stage,
            provider=prov.get("provider", getattr(provider, "name", "mock")),
            model=prov.get("model", getattr(provider, "model", "unknown")),
            cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
            input_tokens=int(prov.get("input_tokens") or 0),
            cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
            output_tokens=int(prov.get("output_tokens") or 0),
            thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
            is_batch=is_batch,
        )
        atomic_write_json(raw_dir / f"{key}.json", {"ok": True, "data": res.data, "provenance": prov})
        results[key] = res

    if use_batch and hasattr(provider, "submit_batch_jobs") and hasattr(provider, "wait_and_collect_batches"):
        meta_path = audit_root / "evidence" / f"batch_job_{stage}.json"
        req_jsonl = audit_root / "evidence" / f"batch_requests_{stage}.jsonl"
        saved_meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
        if saved_meta.get("complete") and saved_meta.get("shards"):
            shards = list(saved_meta["shards"])
        else:
            est_usd = estimate_cost_usd(
                getattr(provider, "pricing_family", "gemini"),
                getattr(provider, "model", "gemini-4-neon"),
                len(pending) * est_in_per_req,
                len(pending) * est_out_per_req,
                thoughts_tokens=len(pending) * (1100 if "pass_b" in stage else 1600),
                is_batch=True,
                root=pricing_root,
            )
            if ledger.ceiling_usd is not None and (ledger.total_spent_usd + est_usd) > ledger.ceiling_usd:
                raise CostCeilingExceeded(f"Projected batch ${est_usd:.4f} exceeds ceiling ${ledger.ceiling_usd:.4f}")
            shards = provider.submit_batch_jobs(
                [BatchItemRequest(key=k, request=r) for k, r in pending],
                req_jsonl,
                display_name=f"akshara-audit-{audit_root.name}-{stage}",
                existing_shards=saved_meta.get("shards"),
                on_shard_submitted=lambda s: atomic_write_json(meta_path, {"shards": s, "complete": False}),
            )
            atomic_write_json(meta_path, {"shards": shards, "complete": True})
        collect_kw: dict[str, Any] = {
            "uploaded_files_by_job": {
                str(s["job_name"]): str(s["uploaded_file_name"]) for s in shards if s.get("uploaded_file_name")
            }
        }
        if type(provider).wait_and_collect_batches in (
            GeminiProvider.wait_and_collect_batches,
            AnthropicProvider.wait_and_collect_batches,
        ):
            collect_kw["raw_output_dir"] = audit_root / "evidence" / "batch_outputs"
        job_names = [str(s["job_name"]) for s in shards]
        current_jobs = {j for j in job_names if j}
        collected = provider.wait_and_collect_batches(job_names, dict(pending), **collect_kw)
        for key, _ in pending:
            res = collected.get(key)
            if isinstance(res, ProviderSuccess):
                _record_success(key, res, 0.0, is_batch=True)
            else:
                prior_jobs = prev_billed_jobs.get(key, set())
                already_billed = (bool(current_jobs) and current_jobs.issubset(prior_jobs)) or (
                    not current_jobs and key in prev_billed_recorded
                )
                if isinstance(res, ProviderError) and not already_billed:
                    release_error_or_record(ledger, 0.0, f"{stage}_batch", provider, res, is_batch=True)
                err_payload: dict[str, Any] = {"ok": False, "error": str(res)}
                if isinstance(res, ProviderError) or already_billed:
                    err_payload["billed_recorded"] = True
                    merged_jobs = sorted(prior_jobs | current_jobs)
                    if merged_jobs:
                        err_payload["billed_batch_jobs"] = merged_jobs
                atomic_write_json(raw_dir / f"{key}.json", err_payload)
        ledger.flush()
        return results

    for key, req in pending:
        try:
            reserved = ledger.slot()
        except CostCeilingExceeded:
            break
        with reserved:
            res = provider.generate(req)
            if isinstance(res, ProviderSuccess):
                _record_success(key, res, reserved, is_batch=False)
            else:
                release_error_or_record(ledger, reserved, stage, provider, res)
                atomic_write_json(raw_dir / f"{key}.json", {"ok": False, "error": str(res)})
    ledger.flush()
    return results


def _refresh_ledger_for_candidate(
    book_id: str,
    base_run_id: str,
    pages: list[dict[str, Any]],
    post_blocks: list[dict[str, Any]],
    nonstale_pages: set[int],
    check_path: Path | None,
    repo: RepoPaths,
) -> None:
    if check_path is not None and check_path.is_file():
        record_scan_checks(book_id, check_path, pages=pages, blocks=post_blocks, paths=repo)
    ledger, changed = update_ledger_dict_hashes(
        load_proof_ledger(book_id, paths=repo), base_run_id, pages, post_blocks, nonstale_pages
    )
    if changed:
        validate_data("correction_and_proof", ledger)
        atomic_write_json(repo.book_dir(book_id) / "proof_ledger.json", ledger)


def _bisect_non_regressing(items: list[dict[str, Any]], predicate: Any) -> list[dict[str, Any]]:
    if not items or predicate(items):
        return items
    if len(items) == 1:
        return []
    mid = len(items) // 2
    left, right = items[:mid], items[mid:]
    kept_left = left if predicate(left) else _bisect_non_regressing(left, predicate)
    cand = kept_left + right
    if predicate(cand):
        return cand
    return kept_left + _bisect_non_regressing(right, lambda sub: predicate(kept_left + sub))


def _gate3_sandbox_and_commit(
    book: BookConfig,
    envelope: dict[str, Any],
    base_run_dir: Path,
    continuation_decisions: dict[str, Any],
    blind_findings: list[dict[str, Any]],
    resolved_pdf: Path | None,
    proposed_corrs: list[dict[str, Any]],
    proposed_checks: list[dict[str, Any]],
    proposed_cmap: dict[str, Any] | None,
    *,
    audit_id: str,
    model_name: str,
    baseline_ast: dict[str, Any],
    baseline_rubric: dict[str, Any],
    repo: RepoPaths,
) -> dict[str, Any]:
    pages, raw_blocks, base_run_id = (
        list(envelope.get("pages") or []),
        list(envelope.get("blocks") or []),
        str(envelope["run_id"]),
    )
    base_rd = (baseline_ast.get("quality_summary") or {}).get("readiness") or {}
    base_score, base_open, base_stale = (
        float(baseline_rubric.get("total_score") or 0.0),
        int(base_rd.get("open_hotspots") or 0),
        int(base_rd.get("stale_proof_page_count") or 0),
    )

    base_post, _ = prepare_post_correction_blocks(
        raw_blocks,
        load_book_corrections(book.book_id, paths=repo),
        run_dir=base_run_dir,
        book_id=book.book_id,
        pages=pages,
        paths=repo,
    )
    nonstale_machine = nonstale_machine_pages(
        base_run_id, pages, base_post, load_proof_ledger(book.book_id, paths=repo)
    )

    def _write_checks(target_repo: RepoPaths, checks_list: list[dict[str, Any]]) -> Path | None:
        if not checks_list:
            return None
        doc = {
            "version": "scan-check-v1",
            "book_id": book.book_id,
            "check_id": f"audit-{audit_id}",
            "base_run_id": base_run_id,
            "reviewer": f"audit-book:{model_name}",
            "checked_at": _now_iso(),
            "method": "Pass B 450-DPI surgical crop adjudication.",
            "checks": checks_list,
        }
        return atomic_write_json(target_repo.book_dir(book.book_id) / "scan_checks" / f"audit_{audit_id}.json", doc)

    def _eval(
        cand_corrs: list[dict[str, Any]],
        *,
        cmap: dict[str, Any] | None = proposed_cmap,
        checks: list[dict[str, Any]] | None = None,
        full_compile: bool = False,
    ) -> bool:
        eff_checks = proposed_checks if checks is None else checks
        with tempfile.TemporaryDirectory() as tmp:
            trepo = _stage_temp_repo(repo, book.book_id, Path(tmp))
            if cmap is not None:
                atomic_write_json(trepo.book_dir(book.book_id) / "chapter_map.json", cmap)
            if cand_corrs:
                _write_auto_qa(book.book_id, base_run_id, model_name, cand_corrs, trepo)
            else:
                (trepo.book_dir(book.book_id) / "corrections" / "auto_qa.json").unlink(missing_ok=True)
            post_blks, crep = prepare_post_correction_blocks(
                raw_blocks,
                load_book_corrections(book.book_id, paths=trepo),
                run_dir=base_run_dir,
                continuation_decisions=continuation_decisions,
                book_id=book.book_id,
                pages=pages,
                paths=trepo,
            )
            if int(crep.get("unmatched") or 0) > 0:
                return False
            chk_p = _write_checks(trepo, eff_checks)
            _refresh_ledger_for_candidate(book.book_id, base_run_id, pages, post_blks, nonstale_machine, chk_p, trepo)
            ast_doc = _assemble_ast(book, envelope, base_run_dir, continuation_decisions, blind_findings, trepo)
            rub = score_edition_rubric(ast_doc)
            rd = (ast_doc.get("quality_summary") or {}).get("readiness") or {}
            if (
                int(rd.get("critical_blockers") or 0) > 0
                or int(rd.get("stale_proof_page_count") or 0) > base_stale
                or count_ast_thead_rowspan_overflows(ast_doc) > 0
                or count_ast_leaked_entities_and_pseudo_tags(ast_doc) > 0
                or float(rub.get("total_score") or 0.0) < base_score
                or int(rd.get("open_hotspots") or 0) > base_open
            ):
                return False
            if not full_compile:
                return True
            repo_ed, tmp_ed = (
                repo.edition_dir(book.collection, book.book_id),
                trepo.edition_dir(book.collection, book.book_id),
            )
            if (repo_ed / "figures").is_dir():
                shutil.copytree(repo_ed / "figures", tmp_ed / "figures", dirs_exist_ok=True)
            compile_all_formats(
                book.book_id, base_run_id, source_pdf_path=resolved_pdf, build_portals=False, paths=trepo
            )
            if not validate_compiled_edition(tmp_ed, require_shelf_and_proofing=False)["ok"]:
                return False
            rng = trepo.schemas_dir / "tei_all.rng"
            teis = sorted((tmp_ed / "tei").glob("*.xml")) if (tmp_ed / "tei").is_dir() else []
            if teis and rng.is_file() and not validate_tei_relaxng(teis, rng)["ok"]:
                return False
            epubs = sorted((tmp_ed / "epub").glob("*.epub")) if (tmp_ed / "epub").is_dir() else []
            ep_res = validate_epubcheck_batch(epubs, paths=trepo)
            return not (ep_res.get("available") and not ep_res.get("ok"))

    final_cmap, final_checks = proposed_cmap, list(proposed_checks)
    kept_corrs = _bisect_non_regressing(
        proposed_corrs, lambda c: _eval(c, cmap=final_cmap, checks=final_checks, full_compile=False)
    )
    if not _eval(kept_corrs, cmap=final_cmap, checks=final_checks, full_compile=False):
        final_cmap = None
        kept_corrs = _bisect_non_regressing(
            proposed_corrs, lambda c: _eval(c, cmap=None, checks=final_checks, full_compile=False)
        )
    if not _eval(kept_corrs, cmap=final_cmap, checks=final_checks, full_compile=True):
        kept_corrs = _bisect_non_regressing(
            kept_corrs, lambda c: _eval(c, cmap=final_cmap, checks=final_checks, full_compile=True)
        )
        if final_cmap is not None and not _eval(kept_corrs, cmap=final_cmap, checks=final_checks, full_compile=True):
            final_cmap = None
            kept_corrs = _bisect_non_regressing(
                proposed_corrs, lambda c: _eval(c, cmap=None, checks=final_checks, full_compile=True)
            )
        if final_checks and not _eval(kept_corrs, cmap=final_cmap, checks=final_checks, full_compile=True):
            final_checks = []
    kept_ids = {c["correction_id"] for c in kept_corrs}

    if final_cmap is not None:
        atomic_write_json(repo.book_dir(book.book_id) / "chapter_map.json", final_cmap)
    if kept_corrs:
        auto_qa_path: Path | None = _write_auto_qa(book.book_id, base_run_id, model_name, kept_corrs, repo)
    else:
        (repo.book_dir(book.book_id) / "corrections" / "auto_qa.json").unlink(missing_ok=True)
        auto_qa_path = None
    final_post, _ = prepare_post_correction_blocks(
        raw_blocks,
        load_book_corrections(book.book_id, paths=repo),
        run_dir=base_run_dir,
        continuation_decisions=continuation_decisions,
        book_id=book.book_id,
        pages=pages,
        paths=repo,
    )
    chk_path = _write_checks(repo, final_checks)
    _refresh_ledger_for_candidate(book.book_id, base_run_id, pages, final_post, nonstale_machine, chk_path, repo)
    return {
        "kept_corrections": kept_corrs,
        "dropped_correction_ids": [c["correction_id"] for c in proposed_corrs if c["correction_id"] not in kept_ids],
        "auto_qa_path": str(auto_qa_path) if auto_qa_path else None,
        "scan_checks_path": str(chk_path) if chk_path else None,
        "chapter_map_written": final_cmap is not None,
    }


def discover_community_audit_targets(paths: RepoPaths | None = None) -> list[str]:
    """Return sorted `book_id` slugs of all compiled non-exam editions currently at `community` tier."""
    repo = paths or RepoPaths.from_root()
    targets: list[str] = []
    if not repo.books_dir.is_dir():
        return targets
    for toml_p in sorted(repo.books_dir.glob("*/book.toml")):
        bid = toml_p.parent.name
        cfg = BookConfig.load(bid, paths=repo)
        if not cfg.active_run_id:
            continue
        ast_p = repo.edition_dir(cfg.collection, bid) / "book_ast.json"
        if not ast_p.is_file():
            continue
        ast_doc = json.loads(ast_p.read_text(encoding="utf-8"))
        if ast_doc.get("edition_tier") == "community":
            targets.append(bid)
    return targets


def run_post_assembly_audit(
    book_id: str,
    *,
    audit_id: str | None = None,
    run_id: str | None = None,
    source_pdf_path: str | Path | None = None,
    audit_pass: str = "all",
    model_spec: str = "gemini/gemini-4-neon",
    thinking_level: str = "low",
    service_tier: str | None = None,
    use_batch: bool = False,
    dry_run: bool = False,
    recheck_canonical: bool = False,
    no_compile: bool = False,
    build_portals: bool = True,
    cost_ceiling_usd: float = 1.0,
    provider_override: Any = None,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    """Run D49 Pass A + Pass B + Gate 3 post-assembly audit on one compiled book."""
    t0, started_iso = time.monotonic(), _now_iso()
    repo = paths or RepoPaths.from_root()
    book = BookConfig.load(book_id, paths=repo)
    base_run_id = book.resolve_run_id(run_id)
    base_run_dir = repo.find_run_dir(book_id, base_run_id)
    blocks_path = base_run_dir / "ir" / "blocks.json"
    if not blocks_path.is_file():
        raise FileNotFoundError(f"BlockIR not found at {blocks_path}")
    envelope = json.loads(blocks_path.read_text(encoding="utf-8"))
    pages, raw_blocks = list(envelope.get("pages") or []), list(envelope.get("blocks") or [])
    cont_p = base_run_dir / "ir" / "continuation_decisions.json"
    continuation_decisions = json.loads(cont_p.read_text(encoding="utf-8")) if cont_p.is_file() else {}
    strip_p = base_run_dir / "evidence" / "blind_totals_strips.json"
    blind_findings = json.loads(strip_p.read_text(encoding="utf-8")).get("findings", []) if strip_p.is_file() else []
    resolved_pdf = book.resolve_source_pdf_path(source_pdf_path, paths=repo)
    if resolved_pdf is not None and not resolved_pdf.is_file():
        resolved_pdf = None

    eff_audit_id = audit_id or f"audit-{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}"
    prov_name, model_name = _parse_model_route(model_spec)
    if provider_override is None and not dry_run:
        ensure_priced_routes([(prov_name, model_name)], root=str(repo.root))

    locks = discover_locks(book_id, raw_blocks, recheck_canonical=recheck_canonical, paths=repo)
    locked_pages, locked_blocks = locks["human_locked_pages"], locks["canonical_locked_blocks"]

    baseline_ast = _assemble_ast(book, envelope, base_run_dir, continuation_decisions, blind_findings, repo)
    baseline_rubric = score_edition_rubric(baseline_ast)
    baseline_open = int(((baseline_ast.get("quality_summary") or {}).get("readiness") or {}).get("open_hotspots") or 0)

    kept_prior_struct = [
        c for c in locks["existing_auto_qa"] if str(c.get("correction_id") or "").startswith("autoqa-struct-")
    ]
    kept_prior_crop = [
        c for c in locks["existing_auto_qa"] if str(c.get("correction_id") or "").startswith("autoqa-crop-")
    ]
    working_auto = kept_prior_struct if audit_pass == "crops" else []
    post_canon_blocks, _ = prepare_post_correction_blocks(
        raw_blocks,
        list(locks["canonical_corrs"]) + working_auto,
        run_dir=base_run_dir,
        continuation_decisions=continuation_decisions,
        book_id=book_id,
        pages=pages,
        paths=repo,
    )
    canon_ast = _build_ephemeral_ast(
        book, envelope, base_run_dir, continuation_decisions, blind_findings, working_auto, model_name, repo
    )
    val_canon = run_all_validators(
        {"book_id": book_id, "run_id": base_run_id, "pages": pages, "blocks": post_canon_blocks},
        declared_scripts=book.declared_scripts,
        blind_totals_findings=blind_findings,
        proof_ledger=locks["proof_ledger"],
    )
    canon_open = [it for it in (val_canon.get("items") or []) if it.get("severity") == "review"]
    digest = build_ast_structural_digest(
        book,
        post_canon_blocks,
        canon_ast,
        canon_open,
        locked_pages=locked_pages,
        locked_blocks=locked_blocks,
        chapter_map_human_locked=locks["chapter_map_human_locked"],
    )
    digest_chunks = chunk_structural_digest(digest)
    pass_a_est_in = (
        sum(len(json.dumps(ch, ensure_ascii=False, separators=(",", ":"))) // 3 + 900 for ch in digest_chunks)
        if audit_pass in {"all", "structural"}
        else 0
    )

    if dry_run:
        b_jobs, _ = build_pass_b_queue(
            pages,
            post_canon_blocks,
            canon_ast,
            book,
            blind_findings,
            locks["proof_ledger"],
            [],
            locked_pages=locked_pages,
            locked_blocks=locked_blocks,
        )
        mode_counts = dict(Counter(j["mode"] for j in b_jobs)) if audit_pass in {"all", "crops"} else {}
        pass_b_crops = sum(mode_counts.values())
        pa_chunks = len(digest_chunks) if audit_pass in {"all", "structural"} else 0
        est_usd = estimate_cost_usd(
            prov_name,
            model_name,
            pass_a_est_in + pass_b_crops * 6000,
            pa_chunks * 1000 + pass_b_crops * 850,
            thoughts_tokens=pa_chunks * 1600 + pass_b_crops * 1100,
            is_batch=use_batch,
            service_tier=service_tier,
            root=str(repo.root),
        )
        return {
            "dry_run": True,
            "book_id": book_id,
            "base_run_id": base_run_id,
            "model": f"{prov_name}/{model_name}",
            "use_batch": use_batch,
            "audit_pass": audit_pass,
            "chapter_map_locked": locks["chapter_map_human_locked"],
            "human_locked_pages": len(locked_pages),
            "canonical_locked_blocks": len(locked_blocks),
            "pass_a_chunks": len(digest_chunks),
            "pass_a_est_input_tokens": pass_a_est_in,
            "pass_b_crops": pass_b_crops,
            "pass_b_modes": mode_counts,
            "open_review_items_baseline": baseline_open,
            "estimated_cost_usd": round(est_usd, 4),
        }

    if resolved_pdf is None and audit_pass in {"all", "crops"}:
        raise FileNotFoundError(f"Source PDF not found for `{book_id}`; needed for 450-DPI Pass B crops.")

    provider = provider_override or build_provider(prov_name, model_name)
    audit_root = repo.run_dir(book_id, eff_audit_id, kind="experiment")
    raw_dir, crops_dir = audit_root / "evidence" / "raw_responses", audit_root / "evidence" / "renders"
    crops_dir.mkdir(parents=True, exist_ok=True)
    reserve_usd = (
        0.004
        if getattr(provider, "name", "") == "mock"
        else conservative_call_reservation_usd(prov_name, model_name, is_crop=True, root=str(repo.root))
    )
    ledger = CostLedger(
        audit_root / "cost_ledger.json", ceiling_usd=cost_ceiling_usd, default_reservation_usd=reserve_usd
    )

    pass_a_corrs: list[dict[str, Any]] = [] if audit_pass in {"all", "structural"} else list(kept_prior_struct)
    escalations: list[dict[str, Any]] = []
    proposed_cmap: dict[str, Any] | None = None

    if audit_pass in {"all", "structural"}:
        struct_prompt = load_prompt("post_assembly_structural_audit")
        s_settings: dict[str, Any] = {"thinking_level": thinking_level or "low", "max_output_tokens": 65536}
        if service_tier:
            s_settings["service_tier"] = service_tier
        cached_pa = [(p.stem, json.loads(p.read_text(encoding="utf-8"))) for p in sorted(raw_dir.glob("pass_a_*.json"))]
        if cached_pa and all(c.get("ok") and isinstance(c.get("data"), dict) for _, c in cached_pa):
            pa_res = {
                k: ProviderSuccess(
                    data=c["data"], raw_response=c.get("raw_response") or {}, provenance=c.get("provenance") or {}
                )
                for k, c in cached_pa
            }
        else:
            pa_reqs = [
                (
                    f"pass_a_{ci:02d}",
                    ProviderRequest(
                        prompt=struct_prompt,
                        schema_name="post_assembly_structural_audit",
                        dynamic_suffix=json.dumps(ch, ensure_ascii=False, separators=(",", ":")),
                        settings=s_settings,
                    ),
                )
                for ci, ch in enumerate(digest_chunks)
            ]
            pa_res = _execute_provider_requests(
                pa_reqs,
                provider=provider,
                ledger=ledger,
                raw_dir=raw_dir,
                stage="audit_pass_a",
                use_batch=use_batch,
                audit_root=audit_root,
                est_in_per_req=max(2000, pass_a_est_in // max(1, len(pa_reqs))),
                est_out_per_req=800,
                pricing_root=str(repo.root),
            )
        post_by_p: dict[int, list[dict[str, Any]]] = {}
        for b in post_canon_blocks:
            post_by_p.setdefault(int(b["page_number"]), []).append(b)
        raw_cmap: list[dict[str, Any]] = []
        seq = 0
        for pa_key in sorted(pa_res):
            res = pa_res[pa_key]
            escalations.extend(dict(e) for e in (res.data.get("crop_escalations") or []))
            if res.data.get("chapter_map_proposal"):
                raw_cmap = list(res.data["chapter_map_proposal"])
            for op_spec in res.data.get("structural_corrections") or []:
                seq += 1
                acc, rej = verify_pass_a_char_conservation(
                    op_spec,
                    post_by_p,
                    audit_id=eff_audit_id,
                    seq_idx=seq,
                    locked_pages=locked_pages,
                    locked_blocks=locked_blocks,
                    model_name=model_name,
                )
                if acc is not None:
                    pass_a_corrs.append(acc)
                    pnum = int(acc["page_number"])
                    post_by_p[pnum], _ = apply_book_corrections(post_by_p[pnum], [acc])
                elif rej is not None:
                    escalations.append(rej)

        post_a_blocks, _ = prepare_post_correction_blocks(
            raw_blocks,
            list(locks["canonical_corrs"]) + pass_a_corrs,
            run_dir=base_run_dir,
            continuation_decisions=continuation_decisions,
            book_id=book_id,
            pages=pages,
            paths=repo,
        )
        proposed_cmap = validate_chapter_map_proposal(
            raw_cmap,
            post_a_blocks,
            pages,
            chapter_map_human_locked=locks["chapter_map_human_locked"],
            model_name=model_name,
        )
        pass_a_ast = (
            _build_ephemeral_ast(
                book, envelope, base_run_dir, continuation_decisions, blind_findings, pass_a_corrs, model_name, repo
            )
            if pass_a_corrs
            else canon_ast
        )
    else:
        post_a_blocks, pass_a_ast = post_canon_blocks, canon_ast

    pass_b_corrs: list[dict[str, Any]] = [] if audit_pass in {"all", "crops"} else list(kept_prior_crop)
    pass_b_checks: list[dict[str, Any]] = []
    pass_b_log: list[dict[str, Any]] = []
    if audit_pass in {"all", "crops"}:
        assert resolved_pdf is not None
        post_a_by_p: dict[int, list[dict[str, Any]]] = {}
        post_a_by_id: dict[str, dict[str, Any]] = {}
        for b in post_a_blocks:
            post_a_by_p.setdefault(int(b["page_number"]), []).append(b)
            post_a_by_id[str(b["block_id"])] = b
        ns_pre = nonstale_machine_pages(base_run_id, pages, post_canon_blocks, locks["proof_ledger"])
        pass_b_ledger, _ = update_ledger_dict_hashes(locks["proof_ledger"], base_run_id, pages, post_a_blocks, ns_pre)
        b_jobs, _ = build_pass_b_queue(
            pages,
            post_a_blocks,
            pass_a_ast,
            book,
            blind_findings,
            pass_b_ledger,
            escalations,
            locked_pages=locked_pages,
            locked_blocks=locked_blocks,
        )
        if not (audit_root / "evidence" / "batch_job_audit_pass_b.json").is_file():
            for old_p in crops_dir.glob("b_*.png"):
                old_p.unlink(missing_ok=True)
        prepared_b = render_pass_b_requests(
            b_jobs,
            {int(p["page_number"]): p for p in pages},
            post_a_by_p,
            post_a_by_id,
            pdf_path=resolved_pdf,
            base_run_dir=base_run_dir,
            crops_dir=crops_dir,
            crop_prompt=load_prompt("post_assembly_crop_adjudicate"),
            system_prompt=load_prompt("page_extract_system"),
            thinking_level=thinking_level,
            service_tier=service_tier,
        )
        if prepared_b:
            pb_res = _execute_provider_requests(
                [(p["key"], p["request"]) for p in prepared_b],
                provider=provider,
                ledger=ledger,
                raw_dir=raw_dir,
                stage="audit_pass_b",
                use_batch=use_batch,
                audit_root=audit_root,
                est_in_per_req=6000,
                est_out_per_req=850,
                pricing_root=str(repo.root),
            )
            pass_b_corrs, pass_b_checks, pass_b_log = adjudicate_pass_b_responses(
                prepared_b, pb_res, post_a_by_id, post_a_by_p, audit_id=eff_audit_id, model_name=model_name
            )

    gate3_res = _gate3_sandbox_and_commit(
        book,
        envelope,
        base_run_dir,
        continuation_decisions,
        blind_findings,
        resolved_pdf,
        pass_a_corrs + pass_b_corrs,
        pass_b_checks,
        proposed_cmap,
        audit_id=eff_audit_id,
        model_name=model_name,
        baseline_ast=baseline_ast,
        baseline_rubric=baseline_rubric,
        repo=repo,
    )
    if not no_compile:
        compile_all_formats(book_id, base_run_id, source_pdf_path=resolved_pdf, build_portals=build_portals, paths=repo)
    after_ast = _assemble_ast(book, envelope, base_run_dir, continuation_decisions, blind_findings, repo)
    after_rubric = score_edition_rubric(after_ast)
    after_open = int(((after_ast.get("quality_summary") or {}).get("readiness") or {}).get("open_hotspots") or 0)

    report = {
        "version": "post-assembly-audit-v1",
        "book_id": book_id,
        "audit_id": eff_audit_id,
        "base_run_id": base_run_id,
        "model": f"{prov_name}/{model_name}",
        "audit_pass": audit_pass,
        "use_batch": use_batch,
        "baseline_rubric_score": baseline_rubric["total_score"],
        "new_rubric_score": after_rubric["total_score"],
        "baseline_open_hotspots": baseline_open,
        "new_open_hotspots": after_open,
        "baseline_tier": baseline_ast.get("edition_tier"),
        "new_tier": after_ast.get("edition_tier"),
        "pass_a_corrections": len(pass_a_corrs),
        "pass_a_escalations": len(escalations),
        "pass_b_corrections": len(pass_b_corrs),
        "scan_checks_emitted": len(pass_b_checks),
        "kept_corrections_count": len(gate3_res["kept_corrections"]),
        "dropped_correction_ids": gate3_res["dropped_correction_ids"],
        "chapter_map_written": gate3_res["chapter_map_written"],
        "auto_qa_path": gate3_res["auto_qa_path"],
        "scan_checks_path": gate3_res["scan_checks_path"],
        "total_spent_usd": round(ledger.total_spent_usd, 6),
        "pass_b_log": pass_b_log,
    }
    atomic_write_json(audit_root / "audit_report.json", report)
    atomic_write_json(
        audit_root / "run_summary.json",
        {
            "version": "run-summary-v1",
            "book_id": book_id,
            "run_id": eff_audit_id,
            "base_run_id": base_run_id,
            "run_kind": "experiment",
            "is_partial_pages": True,
            "target_pages_count": len({int(c["page_number"]) for c in gate3_res["kept_corrections"]}),
            "pdf_page_count": int(envelope.get("page_count") or len(pages)),
            "status": "halted_cost_ceiling" if ledger.cancelled_event.is_set() else "complete",
            "started_at": started_iso,
            "completed_at": _now_iso(),
            "duration_seconds": round(time.monotonic() - t0, 2),
            "page_status_counts": {"extracted": 0},
            "models_by_page_count": {model_name: len(pass_b_log)} if pass_b_log else {},
            "total_spent_usd": round(ledger.total_spent_usd, 6),
        },
    )
    return report

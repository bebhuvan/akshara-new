"""Selective cross-page prose, table, and footnote continuation arbiter."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json
from akshara.core.cost import CostCeilingExceeded, CostLedger, release_error_or_record
from akshara.core.pricing import estimate_cost_usd
from akshara.core.schema import load_prompt
from akshara.extraction.page_requests import effective_page_png as _effective_page_png
from akshara.ir.hyphen_policy import decide_boundary_hyphen_action
from akshara.providers import BatchItemRequest, GeminiProvider, ProviderError, ProviderRequest, ProviderSuccess


def _arbiter_page_image(src_png: Path, arbiter_dir: Path | None, max_long_px: int = 1200) -> str:
    """Return a `<= 1200 px` WebP thumbnail under `arbiter_dir/thumbs/` so 2-page arbiter JSONL shards stay lean."""
    if arbiter_dir is None or not src_png.is_file():
        return str(src_png)
    thumb_path = arbiter_dir / "thumbs" / f"{src_png.stem}_{max_long_px}.webp"
    if thumb_path.is_file() and thumb_path.stat().st_size > 0:
        return str(thumb_path)
    try:
        from PIL import Image

        with Image.open(src_png) as img:
            work = img.convert("RGB")
            if max(work.size) > max_long_px:
                scale = max_long_px / float(max(work.size))
                work = work.resize(
                    (max(1, int(round(work.width * scale))), max(1, int(round(work.height * scale)))),
                    Image.Resampling.LANCZOS,
                )
            thumb_path.parent.mkdir(parents=True, exist_ok=True)
            work.save(thumb_path, format="WEBP", quality=80)
        return str(thumb_path)
    except Exception:
        return str(src_png)


def _build_arbiter_request(
    *,
    arbiter_prompt: str,
    left_p: int,
    right_p: int,
    left_blocks: list[dict[str, Any]],
    right_blocks: list[dict[str, Any]],
    renders_dir: Path,
    rotated_pages: set[int] | None = None,
    arbiter_dir: Path | None = None,
) -> ProviderRequest:
    summary_payload = {
        "left_page": left_p,
        "left_blocks": [
            {
                "block_id": b["block_id"],
                "type": b["type"],
                "note_label": b.get("note_label"),
                "continues_to_next": b.get("continues_to_next"),
                "text": b["tagged_text"][-400:],
            }
            for b in left_blocks
            if b["type"] not in {"running_header", "folio", "scanner_residue", "noise"}
        ],
        "right_page": right_p,
        "right_blocks": [
            {
                "block_id": b["block_id"],
                "type": b["type"],
                "note_label": b.get("note_label"),
                "continues_from_prev": b.get("continues_from_prev"),
                "text": b["tagged_text"][:400],
            }
            for b in right_blocks
            if b["type"] not in {"running_header", "folio", "scanner_residue", "noise"}
        ],
    }
    imgs = [
        _arbiter_page_image(p, arbiter_dir)
        for p in (
            _effective_page_png(renders_dir, left_p, rotated_pages),
            _effective_page_png(renders_dir, right_p, rotated_pages),
        )
        if p.is_file()
    ]
    return ProviderRequest(
        prompt=arbiter_prompt,
        schema_name="continuation_arbiter",
        image_paths=imgs,
        dynamic_suffix=json.dumps(summary_payload, ensure_ascii=False),
        settings={
            "media_resolution": "MEDIA_RESOLUTION_MEDIUM",
            "thinking_level": "low",
            "max_output_tokens": 4096,
        },
    )


def _run_selective_continuation_arbiter(
    *,
    provider: Any,
    target_pages: list[int],
    blocks_by_page: dict[int, list[dict[str, Any]]],
    renders_dir: Path,
    rotated_pages: set[int] | None = None,
    arbiter_dir: Path,
    ledger: CostLedger,
    use_batch: bool = False,
) -> dict[str, Any]:
    """Run deterministic continuation fast-path first; invoke 2-page VLM arbiter only on genuinely ambiguous boundaries."""
    decisions: dict[str, Any] = {}
    arbiter_prompt = load_prompt("continuation_and_apparatus")
    sorted_pages = sorted(target_pages)
    vlm_pairs: list[tuple[int, int, str, Path]] = []

    def _has_prose_or_notes_or_tables(blks: list[dict[str, Any]]) -> bool:
        return any(b["type"] in {"body", "blockquote", "footnote", "table_row"} for b in blks)

    prose_capable_pages = [p for p in sorted_pages if _has_prose_or_notes_or_tables(blocks_by_page.get(p) or [])]
    for left_p, right_p in zip(prose_capable_pages, prose_capable_pages[1:]):
        # Allow pairing across up to 4 intervening blank/plate/illustration-only leaves (e.g. copperplates + blank versos)
        if right_p - left_p > 5:
            continue
        left_blocks = blocks_by_page.get(left_p) or []
        right_blocks = blocks_by_page.get(right_p) or []
        if not left_blocks or not right_blocks:
            continue

        needs_vlm = _boundary_needs_vlm_arbiter(left_blocks, right_blocks)
        pair_key = f"{left_p:04d}_{right_p:04d}"
        cached_file = arbiter_dir / f"pair_{pair_key}.json"
        if cached_file.is_file():
            decisions[pair_key] = json.loads(cached_file.read_text(encoding="utf-8"))
            continue

        if not needs_vlm:
            decisions[pair_key] = _deterministic_boundary_decision(left_blocks, right_blocks)
            continue

        vlm_pairs.append((left_p, right_p, pair_key, cached_file))

    if not vlm_pairs:
        return decisions

    if use_batch and isinstance(provider, GeminiProvider) and len(vlm_pairs) >= 4:
        items: list[BatchItemRequest] = []
        req_by_key: dict[str, ProviderRequest] = {}
        for left_p, right_p, pair_key, _ in vlm_pairs:
            req = _build_arbiter_request(
                arbiter_prompt=arbiter_prompt,
                left_p=left_p,
                right_p=right_p,
                left_blocks=blocks_by_page.get(left_p) or [],
                right_blocks=blocks_by_page.get(right_p) or [],
                renders_dir=renders_dir,
                rotated_pages=rotated_pages,
                arbiter_dir=arbiter_dir,
            )
            key = f"pair_{pair_key}"
            items.append(BatchItemRequest(key=key, request=req))
            req_by_key[key] = req

        pair_keys = [pair_key for _, _, pair_key, _ in vlm_pairs]
        batch_meta_path = arbiter_dir / "arbiter_batch_job.json"
        saved_meta: dict[str, Any] = {}
        if batch_meta_path.is_file():
            saved_meta = json.loads(batch_meta_path.read_text(encoding="utf-8"))
            meta_ok = (
                (not saved_meta.get("model") or saved_meta.get("model") == provider.model)
                and (saved_meta.get("pair_keys") is None or list(saved_meta.get("pair_keys")) == pair_keys)
                and (saved_meta.get("pair_count") is None or int(saved_meta.get("pair_count")) == len(vlm_pairs))
            )
            if not meta_ok:
                saved_meta = {}

        saved_shards = list(saved_meta.get("shards") or [])
        legacy_shards_complete = (
            bool(saved_shards)
            and "complete" not in saved_meta
            and sum(int(s.get("item_count") or 0) for s in saved_shards) == len(vlm_pairs)
        )
        shards: list[dict[str, Any]] = []
        if saved_meta and (
            saved_meta.get("complete")
            or ("job_name" in saved_meta and "shards" not in saved_meta)
            or legacy_shards_complete
        ):
            shards = saved_shards or [{"job_name": str(saved_meta["job_name"])}]
        else:
            run_submission = True
            if ledger.ceiling_usd is not None:
                est_batch = estimate_cost_usd(
                    provider.pricing_family,
                    provider.model,
                    input_tokens=len(vlm_pairs) * 3200,
                    output_tokens=len(vlm_pairs) * 350,
                    is_batch=True,
                )
                if (ledger.total_spent_usd + est_batch) > ledger.ceiling_usd:
                    run_submission = False
            if run_submission:
                shards = provider.submit_batch_jobs(
                    items,
                    arbiter_dir / "arbiter_batch_requests.jsonl",
                    display_name=f"akshara-arbiter-{arbiter_dir.parent.parent.name}",
                    existing_shards=saved_shards or None,
                    on_shard_submitted=lambda partial: atomic_write_json(
                        batch_meta_path,
                        {
                            "shards": partial,
                            "complete": False,
                            "model": provider.model,
                            "pair_keys": pair_keys,
                            "pair_count": len(vlm_pairs),
                        },
                    ),
                )
                atomic_write_json(
                    batch_meta_path,
                    {
                        "shards": shards,
                        "complete": True,
                        "model": provider.model,
                        "pair_keys": pair_keys,
                        "pair_count": len(vlm_pairs),
                    },
                )
            else:
                shards = saved_shards
        if not shards:
            for left_p, right_p, pair_key, _ in vlm_pairs:
                decisions[pair_key] = _deterministic_boundary_decision(
                    blocks_by_page.get(left_p) or [],
                    blocks_by_page.get(right_p) or [],
                )
            return decisions

        job_names = [str(s["job_name"]) for s in shards]
        uploaded_by_job = {
            str(s["job_name"]): str(s["uploaded_file_name"]) for s in shards if s.get("uploaded_file_name")
        }
        arb_collect_kw: dict[str, Any] = {"uploaded_files_by_job": uploaded_by_job}
        if type(provider).wait_and_collect_batches is GeminiProvider.wait_and_collect_batches:
            arb_collect_kw["raw_output_dir"] = arbiter_dir / "batch_outputs"
        batch_results = provider.wait_and_collect_batches(job_names, req_by_key, **arb_collect_kw)
        for left_p, right_p, pair_key, cached_file in vlm_pairs:
            res = batch_results.get(f"pair_{pair_key}")
            if isinstance(res, ProviderSuccess):
                prov = res.provenance
                ledger.release_and_record(
                    0.0,
                    stage="continuation_arbiter_batch",
                    provider=prov.get("provider", provider.name),
                    model=prov.get("model", provider.model),
                    cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                    page_number=left_p,
                    input_tokens=int(prov.get("input_tokens") or 0),
                    output_tokens=int(prov.get("output_tokens") or 0),
                    thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
                    is_batch=True,
                )
                atomic_write_json(cached_file, res.data)
                decisions[pair_key] = res.data
            else:
                if isinstance(res, ProviderError):
                    release_error_or_record(
                        ledger, 0.0, "continuation_arbiter_batch", provider, res, page_number=left_p, is_batch=True
                    )
                decisions[pair_key] = _deterministic_boundary_decision(
                    blocks_by_page.get(left_p) or [],
                    blocks_by_page.get(right_p) or [],
                )
        return decisions

    for left_p, right_p, pair_key, cached_file in vlm_pairs:
        left_blocks = blocks_by_page.get(left_p) or []
        right_blocks = blocks_by_page.get(right_p) or []
        try:
            reserved = ledger.slot(0.005)
        except CostCeilingExceeded:
            decisions[pair_key] = _deterministic_boundary_decision(left_blocks, right_blocks)
            continue
        with reserved:
            req = _build_arbiter_request(
                arbiter_prompt=arbiter_prompt,
                left_p=left_p,
                right_p=right_p,
                left_blocks=left_blocks,
                right_blocks=right_blocks,
                renders_dir=renders_dir,
                rotated_pages=rotated_pages,
                arbiter_dir=arbiter_dir,
            )
            res = provider.generate(req)
            if isinstance(res, ProviderSuccess):
                prov = res.provenance
                ledger.release_and_record(
                    reserved,
                    stage="continuation_arbiter",
                    provider=prov.get("provider", provider.name),
                    model=prov.get("model", provider.model),
                    cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                    page_number=left_p,
                    input_tokens=int(prov.get("input_tokens") or 0),
                    cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                    output_tokens=int(prov.get("output_tokens") or 0),
                    thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
                )
                atomic_write_json(cached_file, res.data)
                decisions[pair_key] = res.data
            else:
                release_error_or_record(ledger, reserved, "continuation_arbiter", provider, res, page_number=left_p)
                decisions[pair_key] = _deterministic_boundary_decision(left_blocks, right_blocks)

    return decisions


def _boundary_needs_vlm_arbiter(left_blocks: list[dict[str, Any]], right_blocks: list[dict[str, Any]]) -> bool:
    """Invoke VLM arbiter only when split footnotes, cross-page tables, or ambiguous prose joins exist."""
    if any(b["type"] == "footnote" and b.get("continues_to_next") for b in left_blocks):
        return True
    if any(
        b["type"] == "footnote" and (b.get("continues_from_prev") or b.get("note_label") is None) for b in right_blocks
    ):
        return True
    left_tables = [b for b in left_blocks if b["type"] == "table_row"]
    right_tables = [b for b in right_blocks if b["type"] == "table_row"]
    if left_tables and right_tables:
        return True
    left_prose = [b for b in left_blocks if b["type"] in {"body", "blockquote"}]
    right_prose = [b for b in right_blocks if b["type"] in {"body", "blockquote"}]
    if left_prose and right_prose:
        last_txt = left_prose[-1]["plain_text"].rstrip()
        if last_txt.endswith(("-", "‐")):
            return True
    return False


def _deterministic_boundary_decision(
    left_blocks: list[dict[str, Any]], right_blocks: list[dict[str, Any]]
) -> dict[str, Any]:
    left_prose = [b for b in left_blocks if b["type"] in {"body", "blockquote"}]
    right_prose = [b for b in right_blocks if b["type"] in {"body", "blockquote"}]
    verdict = "not_applicable"
    left_id = left_prose[-1]["block_id"] if left_prose else None
    right_id = right_prose[0]["block_id"] if right_prose else None
    hyphen_action = "none"
    if left_prose and right_prose:
        last_txt = left_prose[-1]["plain_text"].rstrip()
        first_txt = right_prose[0]["plain_text"].lstrip()
        if (
            left_prose[-1].get("continues_to_next")
            or right_prose[0].get("continues_from_prev")
            or (last_txt and last_txt[-1] not in ".!?\"'”’" and first_txt[:1].islower())
        ):
            verdict = "join_same_paragraph"
            if last_txt.endswith(("-", "‐")):
                act = decide_boundary_hyphen_action(last_txt, first_txt)
                hyphen_action = (
                    "drop_soft_hyphen" if act == "drop" else ("keep_hard_hyphen" if act != "none" else "none")
                )
        else:
            verdict = "keep_separate"
    return {
        "prose_join": {
            "left_block_id": left_id,
            "right_block_id": right_id,
            "verdict": verdict,
            "hyphen_action": hyphen_action,
            "rationale": "deterministic_syntax_check",
        },
        "footnote_continuations": [],
        "table_continuation": {"continues_table": False, "drop_repeated_header_ids": []},
        "note_links": [],
        "margin_anchors": [],
    }

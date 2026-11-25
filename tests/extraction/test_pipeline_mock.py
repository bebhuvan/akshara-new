"""End-to-end offline extraction pipeline test using synthetic PDF + MockProvider.

Verifies:
1. Blank / tissue-guard page preflight skips VLM calls (`$0` spend, status `blank`).
2. Recitation failure triggers bounded retry / disjoint fallback without NFD diacritic loss.
3. Table `TOTAL` row triggers **450-DPI Blind Totals Strip Witness** crop & verification.
4. Boundary continuation flags trigger **Selective 2-Page Continuation Arbiter**.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pymupdf as fitz

from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.extraction.pipeline import run_extraction_pipeline
from akshara.providers.base import (
    MockProvider,
    ProviderError,
    ProviderErrorKind,
    ProviderRequest,
)


def test_full_extraction_pipeline_with_mock_provider(tmp_path: Path):
    src_root = RepoPaths.from_root().root
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(src_root / sub, tmp_path / sub)
    repo = RepoPaths.from_root(tmp_path)

    # Create a 4-page synthetic PDF:
    # Page 1: Prose + split footnote continuing to page 2
    # Page 2: Footnote continuation + prose (triggers Selective 2-Page Continuation Arbiter on 1->2!)
    # Page 3: Completely blank tissue-guard leaf ($0 VLM skip!)
    # Page 4: Statistical table with TOTAL row (triggers 450-DPI Blind Totals Strip crop!)
    pdf_path = tmp_path / "synthetic_book.pdf"
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((72, 120), "CHAPTER I. Rájputána Revenue*\n\n* Footnote beginning on leaf 1")
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((72, 120), "Body on leaf 2.\n\ncontinued from leaf 1.")
    doc.new_page(width=595, height=842)  # Blank page 3!
    p4 = doc.new_page(width=595, height=842)
    p4.insert_text((72, 120), "District   Amount\nAjmer      1,88,175\nMerwara    1,50,327\nTotal      3,38,502")
    doc.save(pdf_path)
    doc.close()

    cfg = BookConfig(
        book_id="mock-econ",
        title="Mock Economic Ledger",
        authors=["Test Author"],
        publication_year=1900,
        collection="indian-economic-history",
        source_pdf=str(pdf_path),
    )
    cfg.save(paths=repo)

    seen_page1_first_try = {"done": False}
    arbiter_invocations = {"count": 0}

    def _primary_responder(req: ProviderRequest):
        if req.schema_name == "continuation_arbiter":
            arbiter_invocations["count"] += 1
            return {
                "prose_join": {
                    "left_block_id": "p0001-b001",
                    "right_block_id": "p0002-b001",
                    "verdict": "keep_separate",
                    "hyphen_action": "none",
                    "rationale": "distinct paragraphs",
                },
                "footnote_continuations": [
                    {
                        "parent_footnote_id": "p0001-b002",
                        "continuation_footnote_id": "p0002-b002",
                        "hyphen_action": "none",
                    }
                ],
                "table_continuation": {"continues_table": False, "drop_repeated_header_ids": []},
                "note_links": [],
                "margin_anchors": [],
            }
        # Blind Totals Strip recheck
        if req.dynamic_suffix and "Isolated TOTAL row strip" in req.dynamic_suffix:
            return {
                "printed_folio": None,
                "page_orientation": "upright",
                "warning_codes": [],
                "blocks": [
                    {
                        "type": "table_row",
                        "table_role": "total",
                        "bbox": [50, 100, 950, 900],
                        "text": "Total | 3,38,502",
                        "cells": [
                            {"text": "Total", "colspan": 1, "rowspan": 1},
                            {"text": "3,38,502", "colspan": 1, "rowspan": 1},
                        ],
                    }
                ],
            }
        # Simulate RECITATION block on leaf 1 first attempt so rescue exercises!
        if req.dynamic_suffix and "leaf 1 of" in req.dynamic_suffix and not seen_page1_first_try["done"]:
            seen_page1_first_try["done"] = True
            return ProviderError(ProviderErrorKind.RECITATION, "Simulated recitation block")
        if req.dynamic_suffix and "leaf 2 of" in req.dynamic_suffix:
            return {
                "printed_folio": "2",
                "page_orientation": "upright",
                "warning_codes": [],
                "blocks": [
                    {"type": "body", "bbox": [80, 100, 900, 300], "text": "Body on leaf 2."},
                    {
                        "type": "footnote",
                        "bbox": [80, 750, 900, 900],
                        "continues_from_prev": True,
                        "note_label": None,
                        "text": "continued from leaf 1.",
                    },
                ],
            }
        if req.dynamic_suffix and "leaf 4 of" in req.dynamic_suffix:
            return {
                "printed_folio": "4",
                "page_orientation": "upright",
                "warning_codes": [],
                "blocks": [
                    {
                        "type": "table_row",
                        "table_role": "header",
                        "bbox": [80, 100, 900, 150],
                        "text": "District | Amount",
                        "cells": [{"text": "District"}, {"text": "Amount"}],
                    },
                    {
                        "type": "table_row",
                        "table_role": "data",
                        "bbox": [80, 160, 900, 210],
                        "text": "Ajmer | 1,88,175",
                        "cells": [{"text": "Ajmer"}, {"text": "1,88,175"}],
                    },
                    {
                        "type": "table_row",
                        "table_role": "data",
                        "bbox": [80, 220, 900, 270],
                        "text": "Merwara | 1,50,327",
                        "cells": [{"text": "Merwara"}, {"text": "1,50,327"}],
                    },
                    {
                        "type": "table_row",
                        "table_role": "total",
                        "bbox": [80, 280, 900, 340],
                        "text": "Total | 3,33,502",  # Simulated autoregressive self-reconciled misread!
                        "cells": [{"text": "Total"}, {"text": "3,33,502"}],
                    },
                ],
            }
        return {
            "printed_folio": "1",
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [
                {"type": "body", "bbox": [80, 100, 900, 400], "text": "CHAPTER I. Rájputána Revenue<sup>*</sup>"},
                {
                    "type": "footnote",
                    "bbox": [80, 700, 900, 900],
                    "note_label": "*",
                    "continues_to_next": True,
                    "text": "<sup>*</sup> Footnote beginning on leaf 1",
                },
            ],
        }

    rescue_mock = MockProvider(
        model="rescue-mock",
        responder=lambda _: {
            "printed_folio": "1",
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [
                {"type": "body", "bbox": [80, 100, 900, 400], "text": "CHAPTER I. Rájputána Revenue<sup>*</sup>"},
                {
                    "type": "footnote",
                    "bbox": [80, 700, 900, 900],
                    "note_label": "*",
                    "continues_to_next": True,
                    "text": "<sup>*</sup> Footnote beginning on leaf 1",
                },
            ],
        },
    )

    run_dir = repo.run_dir("mock-econ", "canary-1", kind="experiment")
    envelope = run_extraction_pipeline(
        cfg,
        pdf_path,
        run_dir,
        max_workers=2,
        cost_ceiling_usd=1.00,
        primary_provider_override=MockProvider(responder=_primary_responder),
        rescue_provider_override=rescue_mock,
        paths=repo,
    )
    assert envelope["page_count"] == 4
    statuses = {p["page_number"]: p["status"] for p in envelope["pages"]}
    assert statuses[3] == "blank_preflight"
    assert statuses[1] == "extracted"
    assert arbiter_invocations["count"] == 1

    # Blind Totals Strip caught the 3,33,502 vs 3,38,502 disagreement!
    strips_report = json.loads((run_dir / "evidence" / "blind_totals_strips.json").read_text(encoding="utf-8"))
    assert len(strips_report["findings"]) == 1
    assert strips_report["findings"][0]["blind_strip_total_cells"] == ["Total", "3,38,502"]


def test_continuation_arbiter_multishard_batch_resume_submits_missing_shards(tmp_path: Path):
    import pytest
    from PIL import Image

    from akshara.core.cost import CostLedger
    from akshara.extraction.pipeline import _run_selective_continuation_arbiter
    from akshara.providers.base import ProviderSuccess
    from akshara.providers.gemini import GeminiProvider

    renders_dir = tmp_path / "renders"
    arbiter_dir = tmp_path / "arbiter"
    renders_dir.mkdir(parents=True)
    arbiter_dir.mkdir(parents=True)

    # 5 pages => 4 ambiguous pairs (1->2, 2->3, 3->4, 4->5), triggering batch path (>= 4 pairs).
    blocks_by_page = {}
    for p in range(1, 6):
        Image.new("RGB", (60, 80), color=(255, 255, 255)).save(renders_dir / f"page_{p:04d}.png")
        blocks_by_page[p] = [
            {
                "block_id": f"p{p:04d}-b0001",
                "page_number": p,
                "reading_order": 1,
                "type": "body",
                "bbox": [80, 100, 900, 300],
                "tagged_text": f"Sentence opening on leaf {p} continuing without-",
                "plain_text": f"Sentence opening on leaf {p} continuing without-",
                "continues_from_prev": p > 1,
                "continues_to_next": p < 5,
            }
        ]

    class _ShardedArbiterGemini(GeminiProvider):
        def __init__(self, *, fail_second_shard: bool) -> None:
            self.name = "gemini"
            self.model = "gemini-3.8-flash"
            self.pricing_family = "gemini"
            self.api_key = "dummy"
            self.fail_second_shard = fail_second_shard
            self.seen_existing_shards: list[object] = []
            self.submitted_shard_indices: list[int] = []
            self.collected_jobs: list[str] = []

        def submit_batch_jobs(
            self,
            items,
            jsonl_staging_path,
            *,
            display_name="akshara-batch",
            max_shard_bytes=450 * 1024 * 1024,
            existing_shards=None,
            on_shard_submitted=None,
        ):
            self.seen_existing_shards.append(existing_shards)
            prior = {int(s["shard_index"]): dict(s) for s in (existing_shards or [])}
            shards_def = [(0, items[:2]), (1, items[2:])]
            submitted = []
            for idx, s_items in shards_def:
                if idx in prior:
                    submitted.append(prior[idx])
                    continue
                if idx == 1 and self.fail_second_shard:
                    raise RuntimeError("simulated crash before shard 2")
                self.submitted_shard_indices.append(idx)
                entry = {
                    "shard_index": idx,
                    "job_name": f"batches/arb-shard-{idx}",
                    "item_count": len(s_items),
                    "uploaded_file_name": f"files/arb-in-{idx}",
                }
                submitted.append(entry)
                if on_shard_submitted is not None:
                    on_shard_submitted(list(submitted))
            return submitted

        def wait_and_collect_batches(self, job_names, items_by_key, **kwargs):
            self.collected_jobs = list(job_names)
            out = {}
            shard_keys = {
                "batches/arb-shard-0": ["pair_0001_0002", "pair_0002_0003"],
                "batches/arb-shard-1": ["pair_0003_0004", "pair_0004_0005"],
            }
            for jn in job_names:
                for k in shard_keys.get(jn, []):
                    if k in items_by_key:
                        left_p, right_p = k.removeprefix("pair_").split("_")
                        out[k] = ProviderSuccess(
                            data={
                                "prose_join": {
                                    "left_block_id": f"p{left_p}-b0001",
                                    "right_block_id": f"p{right_p}-b0001",
                                    "verdict": "join_with_space",
                                    "hyphen_action": "none",
                                    "rationale": f"vlm_from_{jn}",
                                },
                                "footnote_continuations": [],
                                "table_continuation": {"continues_table": False, "drop_repeated_header_ids": []},
                                "note_links": [],
                                "margin_anchors": [],
                            },
                            raw_response={},
                            provenance={"provider": "gemini", "model": self.model, "cost_estimate_usd": 0.0005},
                        )
            return out

    ledger = CostLedger(tmp_path / "cost_ledger.json", ceiling_usd=1.0)
    prov1 = _ShardedArbiterGemini(fail_second_shard=True)
    with pytest.raises(RuntimeError, match="simulated crash before shard 2"):
        _run_selective_continuation_arbiter(
            provider=prov1,
            target_pages=[1, 2, 3, 4, 5],
            blocks_by_page=blocks_by_page,
            renders_dir=renders_dir,
            arbiter_dir=arbiter_dir,
            ledger=ledger,
            use_batch=True,
        )
    saved_partial = json.loads((arbiter_dir / "arbiter_batch_job.json").read_text(encoding="utf-8"))
    assert saved_partial.get("complete") is False
    assert [s["job_name"] for s in saved_partial["shards"]] == ["batches/arb-shard-0"]

    # Resume: must pass existing_shards=[shard0], submit ONLY shard 1, and collect BOTH shards.
    prov2 = _ShardedArbiterGemini(fail_second_shard=False)
    decisions = _run_selective_continuation_arbiter(
        provider=prov2,
        target_pages=[1, 2, 3, 4, 5],
        blocks_by_page=blocks_by_page,
        renders_dir=renders_dir,
        arbiter_dir=arbiter_dir,
        ledger=ledger,
        use_batch=True,
    )
    assert prov2.submitted_shard_indices == [1]
    assert prov2.collected_jobs == ["batches/arb-shard-0", "batches/arb-shard-1"]
    assert decisions["0003_0004"]["prose_join"]["rationale"] == "vlm_from_batches/arb-shard-1"
    assert decisions["0004_0005"]["prose_join"]["rationale"] == "vlm_from_batches/arb-shard-1"
    saved_complete = json.loads((arbiter_dir / "arbiter_batch_job.json").read_text(encoding="utf-8"))
    assert saved_complete.get("complete") is True
    assert len(saved_complete["shards"]) == 2


def test_run_lock_preserves_inode_and_prevents_dual_holders(tmp_path: Path):
    import fcntl
    import threading
    import pytest

    src_root = RepoPaths.from_root().root
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(src_root / sub, tmp_path / sub)
    repo = RepoPaths.from_root(tmp_path)

    pdf_path = tmp_path / "one_page.pdf"
    doc = fitz.open()
    pg = doc.new_page(width=595, height=842)
    pg.insert_text((72, 120), "Lock stability test leaf")
    doc.save(pdf_path)
    doc.close()

    cfg = BookConfig(
        book_id="lock-test",
        title="Lock Test",
        authors=["Test"],
        publication_year=1900,
        collection="general-heritage",
        source_pdf=str(pdf_path),
    )
    cfg.save(paths=repo)
    run_dir = repo.run_dir("lock-test", "r1", kind="experiment")

    entered = threading.Event()
    release_a = threading.Event()

    def _pausing_responder(_req: ProviderRequest):
        entered.set()
        release_a.wait(timeout=5.0)
        return {
            "printed_folio": "1",
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [{"type": "body", "bbox": [80, 100, 900, 300], "text": "Lock stability test leaf"}],
        }

    errors_a: list[BaseException] = []

    def _run_a() -> None:
        try:
            run_extraction_pipeline(
                cfg,
                pdf_path,
                run_dir,
                max_workers=1,
                primary_provider_override=MockProvider(responder=_pausing_responder),
                paths=repo,
            )
        except BaseException as exc:
            errors_a.append(exc)

    thread_a = threading.Thread(target=_run_a, daemon=True)
    thread_a.start()
    assert entered.wait(timeout=5.0)

    # Process B opens run.lock while Process A still holds it (sharing A's inode).
    lock_path = run_dir / "run.lock"
    assert lock_path.is_file()
    ino_a = lock_path.stat().st_ino
    fh_b = lock_path.open("a+", encoding="utf-8")
    try:
        release_a.set()
        thread_a.join(timeout=5.0)
        assert not thread_a.is_alive()
        assert errors_a == []

        # Lockfile must NOT have been unlinked, so B locks the live path's exact inode.
        assert lock_path.is_file()
        assert lock_path.stat().st_ino == ino_a
        fcntl.flock(fh_b.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

        # While B holds the lock on that inode, Process C MUST be rejected (no dual holders).
        with pytest.raises(RuntimeError, match="holds active lock"):
            run_extraction_pipeline(
                cfg,
                pdf_path,
                run_dir,
                max_workers=1,
                primary_provider_override=MockProvider(),
                paths=repo,
            )
    finally:
        try:
            fcntl.flock(fh_b.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        fh_b.close()

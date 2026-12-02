"""Offline tests for extraction wire quality vetoes, cost-ceiling rescue stops, and batch Continuation Arbiter."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from akshara.core.cost import CostLedger
from akshara.extraction.pipeline import (
    _run_gemini_batch_primary,
    _run_selective_continuation_arbiter,
    _veto_corrupted_wire_page,
)
from akshara.providers.base import (
    BatchItemRequest,
    MockProvider,
    ProviderRequest,
    ProviderResult,
    ProviderSuccess,
)
from akshara.providers.gemini import GeminiProvider
from akshara.validation.apparatus_and_integrity import (
    validate_apparatus_and_integrity,
)


class _DummyBatchGeminiProvider(GeminiProvider):
    """Offline subclass of `GeminiProvider` for testing Batch primary & Batch Stage 4 Arbiter paths."""

    def __init__(self, batch_responder: Any, live_responder: Any = None) -> None:
        self.model = "gemini-3.8-flash"
        self.api_key = "offline-test-key"
        self.last_cache_error = None
        self._batch_responder = batch_responder
        self._live_mock = MockProvider(model="gemini-3.8-flash", responder=live_responder)
        self.submitted_jobs: list[tuple[str, list[BatchItemRequest]]] = []

    def submit_batch_job(
        self,
        items: list[BatchItemRequest],
        jsonl_staging_path: str | Path,
        *,
        display_name: str = "akshara-test-batch",
    ) -> str:
        staging_path = Path(jsonl_staging_path)
        staging_path.parent.mkdir(parents=True, exist_ok=True)
        staging_path.write_text(
            "\n".join(json.dumps({"key": it.key}) for it in items) + "\n",
            encoding="utf-8",
        )
        job_name = f"batches/{display_name}"
        self.submitted_jobs.append((job_name, items))
        return job_name

    def wait_and_collect_batch(
        self,
        job_name: str,
        items_by_key: dict[str, ProviderRequest],
        *,
        poll_interval_s: float = 0.01,
        timeout_s: float = 5.0,
        uploaded_file_name: str | None = None,
        raw_output_dir: str | Path | None = None,
    ) -> dict[str, ProviderResult]:
        out: dict[str, ProviderResult] = {}
        for key, req in items_by_key.items():
            payload = self._batch_responder(key, req)
            if isinstance(payload, ProviderSuccess):
                out[key] = payload
            else:
                out[key] = ProviderSuccess(
                    data=payload,
                    raw_response={"mock_batch": True, "job": job_name},
                    provenance={
                        "provider": "gemini",
                        "model": self.model,
                        "input_tokens": 200,
                        "cached_input_tokens": 100,
                        "output_tokens": 80,
                        "thoughts_tokens": 10,
                        "cost_estimate_usd": 0.0002,
                    },
                )
        return out

    def generate(self, request: ProviderRequest) -> ProviderResult:
        return self._live_mock.generate(request)


def test_wire_page_quality_vetoes_mojibake_repetition_and_omission():
    pf_dense = SimpleNamespace(
        witness_text=("The historical land revenue settlement of Bengal and Bihar in 1793 " * 25),
        source_page_sha256="a" * 64,
    )

    # 1. CSX->CP1250 mojibake veto (`ģ`, `ţ`, `ř`)
    mojibake_wire = {
        "printed_folio": "28",
        "page_orientation": "upright",
        "warning_codes": [],
        "blocks": [
            {
                "type": "body",
                "bbox": [80, 100, 900, 500],
                "text": "The inscription reads Nārāyaņapāla and Gopāla ģenerations řecorded in ţhe copperplate.",
            }
        ],
    }
    assert _veto_corrupted_wire_page(mojibake_wire, pf_dense) == "csx_mojibake_veto"

    # 2. Degenerate decoder repetition loop veto (>= 24-char non-leader phrase repeated >= 6x)
    repeated_phrase = "and the revenue of the pargana was assessed in sicca rupees "
    loop_wire = {
        "printed_folio": "29",
        "page_orientation": "upright",
        "warning_codes": [],
        "blocks": [{"type": "body", "bbox": [80, 100, 900, 800], "text": repeated_phrase * 7}],
    }
    assert _veto_corrupted_wire_page(loop_wire, pf_dense) == "degenerate_repetition_loop"

    # Legitimate dotted TOC leaders must NEVER false-positive on repetition loop!
    toc_leader_wire = {
        "printed_folio": "v",
        "page_orientation": "upright",
        "warning_codes": [],
        "blocks": [
            {
                "type": "toc_entry",
                "bbox": [80, 100, 900, 500],
                "text": "\n".join(f"Chapter {i} " + ("." * 45) + f" {i * 12}" for i in range(1, 10)),
            }
        ],
    }
    assert _veto_corrupted_wire_page(toc_leader_wire, SimpleNamespace(witness_text="")) is None

    # 3. Catastrophic prose omission (< 12% of >= 800-alpha clean OCR witness)
    omitted_wire = {
        "printed_folio": "30",
        "page_orientation": "upright",
        "warning_codes": [],
        "blocks": [{"type": "running_header", "bbox": [100, 40, 800, 80], "text": "BENGAL REVENUE"}],
    }
    assert _veto_corrupted_wire_page(omitted_wire, pf_dense) == "catastrophic_prose_omission"

    # Illustrated plate page with caption is exempt from catastrophic prose omission!
    plate_wire = {
        "printed_folio": None,
        "page_orientation": "upright",
        "warning_codes": [],
        "blocks": [
            {"type": "illustration", "bbox": [100, 100, 900, 850], "text": "[Illustration: Plate XXIV]"},
            {"type": "caption", "bbox": [200, 860, 800, 910], "text": "Plate XXIV. Bodhgayā Image."},
        ],
    }
    assert _veto_corrupted_wire_page(plate_wire, pf_dense) is None

    # Pure scanner-boilerplate disclaimer leaf (Google Book Search frontispiece) is exempt from omission veto
    # and witness-coverage alarms when classified as scanner_residue!
    google_text = (
        "This is a digital copy of a book that was preserved for generations on library shelves before it was "
        "carefully scanned by Google. Usage guidelines. About Google Book Search http://books.google.com/ " * 10
    )
    pf_google = SimpleNamespace(witness_text=google_text, source_page_sha256="b" * 64)
    google_wire = {
        "printed_folio": None,
        "page_orientation": "upright",
        "warning_codes": [],
        "blocks": [{"type": "scanner_residue", "bbox": [50, 100, 950, 800], "text": google_text[:500]}],
    }
    assert _veto_corrupted_wire_page(google_wire, pf_google) is None
    google_items = validate_apparatus_and_integrity(
        [
            {
                "page_number": 1,
                "status": "extracted",
                "source_page_sha256": "b" * 64,
                "warning_codes": [],
                "provenance": {"witness_alpha_chars": len(google_text)},
            }
        ],
        [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "scanner_residue",
                "bbox": [50, 100, 950, 800],
                "plain_text": google_text[:500],
                "tagged_text": google_text[:500],
            }
        ],
    )
    assert all(it.category != "suspected_text_omission" for it in google_items)


def test_batch_rescue_stopped_by_the_cost_ceiling_keeps_the_paid_batch_pages(tmp_path: Path):
    # Gemini audit: `_run_gemini_batch_primary` called the rescue without catching `CostCeilingExceeded`, so a
    # ceiling hit while rescuing page 1 aborted the loop: pages 2-3, already paid for in the batch, were never
    # written and `ir/blocks.json` was skipped. The live path marks such a page fail-closed and carries on.
    renders_dir = tmp_path / "renders"
    raw_dir = tmp_path / "raw"
    renders_dir.mkdir(parents=True)
    raw_dir.mkdir(parents=True)

    from PIL import Image

    for p in range(1, 4):
        Image.new("RGB", (600, 900), "white").save(renders_dir / f"page_{p:04d}.png")
    preflights = {
        1: SimpleNamespace(witness_text="Nārāyaṇapāla copperplate grant.", source_page_sha256="1" * 64),
        2: SimpleNamespace(witness_text="Clean page two.", source_page_sha256="2" * 64),
        3: SimpleNamespace(witness_text="Clean page three.", source_page_sha256="3" * 64),
    }

    def _batch_resp(key: str, _req: ProviderRequest) -> dict[str, Any]:
        text = "Mojibake ģarble řecord ţext." if key == "page_0001" else f"Clean {key}."
        return {
            "printed_folio": key[-1],
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [{"type": "body", "bbox": [80, 120, 900, 500], "text": text}],
        }

    ledger = CostLedger(tmp_path / "cost_ledger.jsonl", ceiling_usd=2.0)

    class _CeilingHitWhileWaiting(_DummyBatchGeminiProvider):
        def wait_and_collect_batches(self, *args: Any, **kwargs: Any) -> Any:
            collected = super().wait_and_collect_batches(*args, **kwargs)
            ledger.cancelled_event.set()  # spend elsewhere reached the ceiling while the batch ran
            return collected

    page_records: dict[int, dict[str, Any]] = {}
    blocks_by_page: dict[int, list[dict[str, Any]]] = {}
    _run_gemini_batch_primary(
        primary_provider=_CeilingHitWhileWaiting(batch_responder=_batch_resp, live_responder=lambda _r: {}),
        candidates=[1, 2, 3],
        renders_dir=renders_dir,
        raw_dir=raw_dir,
        preflights=preflights,
        total_pdf_pages=3,
        settings={},
        system_prompt="sys",
        extract_prompt="extract",
        cache_name=None,
        book_glossary_hint="",
        ledger=ledger,
        page_records=page_records,
        blocks_by_page=blocks_by_page,
        secondary_fallback=None,
        run_root=tmp_path,
    )
    assert page_records[1]["status"] == "fail_closed"
    assert [page_records[p]["status"] for p in (2, 3)] == ["extracted", "extracted"]
    assert (raw_dir / "page_0003.json").is_file()


def test_batch_primary_veto_triggers_rescue_and_batch_arbiter_runs_at_four_pairs(tmp_path: Path):
    renders_dir = tmp_path / "renders"
    raw_dir = tmp_path / "raw"
    renders_dir.mkdir(parents=True)
    raw_dir.mkdir(parents=True)

    from PIL import Image

    for p in range(1, 6):
        Image.new("RGB", (600, 900), "white").save(renders_dir / f"page_{p:04d}.png")

    preflights = {
        1: SimpleNamespace(
            witness_text="Clean short witness text.",
            source_page_sha256="1" * 64,
        ),
        2: SimpleNamespace(
            witness_text="Nārāyaṇapāla copperplate grant.",
            source_page_sha256="2" * 64,
        ),
    }

    # Batch returns clean page 1, but corrupted CSX mojibake on page 2 -> must veto & rescue page 2!
    def _batch_primary_resp(key: str, _req: ProviderRequest) -> dict[str, Any]:
        if key == "page_0002":
            return {
                "printed_folio": "2",
                "page_orientation": "upright",
                "warning_codes": [],
                "blocks": [{"type": "body", "bbox": [80, 120, 900, 500], "text": "Mojibake ģarble řecord ţext."}],
            }
        return {
            "printed_folio": "1",
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [{"type": "body", "bbox": [80, 120, 900, 500], "text": "Clean page 1 transcription."}],
        }

    rescue_provider = MockProvider(
        model="gemini-3.6-flash",
        responder=lambda _req: {
            "printed_folio": "2",
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [{"type": "body", "bbox": [80, 120, 900, 500], "text": "Nārāyaṇapāla copperplate grant."}],
        },
    )
    batch_provider = _DummyBatchGeminiProvider(
        batch_responder=_batch_primary_resp,
        # Primary live retry also returns mojibake so secondary_fallback rescues cleanly
        live_responder=lambda _req: {
            "printed_folio": "2",
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [{"type": "body", "bbox": [80, 120, 900, 500], "text": "Mojibake ģarble řecord ţext."}],
        },
    )

    ledger = CostLedger(tmp_path / "cost_ledger.jsonl", ceiling_usd=2.0)
    page_records: dict[int, dict[str, Any]] = {}
    blocks_by_page: dict[int, list[dict[str, Any]]] = {}

    _run_gemini_batch_primary(
        primary_provider=batch_provider,
        candidates=[1, 2],
        renders_dir=renders_dir,
        raw_dir=raw_dir,
        preflights=preflights,
        total_pdf_pages=2,
        settings={},
        system_prompt="sys",
        extract_prompt="extract",
        cache_name=None,
        book_glossary_hint="",
        ledger=ledger,
        page_records=page_records,
        blocks_by_page=blocks_by_page,
        secondary_fallback=rescue_provider,
        run_root=tmp_path,
    )
    assert page_records[1]["status"] == "extracted"
    assert page_records[2]["status"] == "extracted"
    assert blocks_by_page[2][0]["plain_text"] == "Nārāyaṇapāla copperplate grant."

    # Stage 4 Continuation Arbiter in `--batch` mode with 4 ambiguous split-footnote boundaries (1->2, 2->3, 3->4, 4->5)
    arbiter_blocks_by_page: dict[int, list[dict[str, Any]]] = {}
    for p in range(1, 6):
        arbiter_blocks_by_page[p] = [
            {
                "block_id": f"p{p:04d}-b001",
                "page_number": p,
                "reading_order": 1,
                "type": "body",
                "bbox": [80, 100, 900, 500],
                "tagged_text": f"Prose on leaf {p}.",
                "plain_text": f"Prose on leaf {p}.",
            },
            {
                "block_id": f"p{p:04d}-b002",
                "page_number": p,
                "reading_order": 2,
                "type": "footnote",
                "bbox": [80, 750, 900, 900],
                "note_label": "*" if p == 1 else None,
                "continues_from_prev": p > 1,
                "continues_to_next": p < 5,
                "tagged_text": f"Footnote fragment {p}",
                "plain_text": f"Footnote fragment {p}",
            },
        ]

    arbiter_batch_provider = _DummyBatchGeminiProvider(
        batch_responder=lambda key, _req: {
            "prose_join": {
                "left_block_id": None,
                "right_block_id": None,
                "verdict": "keep_separate",
                "hyphen_action": "none",
                "rationale": f"batch_arbiter_{key}",
            },
            "footnote_continuations": [],
            "table_continuation": {"continues_table": False, "drop_repeated_header_ids": []},
            "note_links": [],
            "margin_anchors": [],
        }
    )
    arbiter_dir = tmp_path / "arbiter"
    decisions = _run_selective_continuation_arbiter(
        provider=arbiter_batch_provider,
        target_pages=[1, 2, 3, 4, 5],
        blocks_by_page=arbiter_blocks_by_page,
        renders_dir=renders_dir,
        arbiter_dir=arbiter_dir,
        ledger=ledger,
        use_batch=True,
    )
    assert len(arbiter_batch_provider.submitted_jobs) == 1
    assert (arbiter_dir / "arbiter_batch_job.json").is_file()
    assert set(decisions.keys()) == {"0001_0002", "0002_0003", "0003_0004", "0004_0005"}

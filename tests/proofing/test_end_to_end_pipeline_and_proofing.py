"""Comprehensive regression & integration tests for end-to-end Akshara extraction quality vetoes,
Batch primary & Batch Stage 4 Continuation Arbiter parity, $0 witness omission guards,
BookAST archival slicing & cross-page shoulder-header suppression, and Distributed Proofreaders
(`P1 -> P2` Two-Round sign-off, multi-page `page_signoffs`, clickable Assembled Reading `block_id`s,
and CLI `intake`).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from akshara.cli import main as cli_main
from akshara.compiler.library_staging import compile_all_formats
from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.core.cost import CostLedger
from akshara.core.paths import RepoPaths
from akshara.extraction.pipeline import (
    _run_gemini_batch_primary,
    _run_selective_continuation_arbiter,
    _veto_corrupted_wire_page,
)
from akshara.proofing import (
    export_proofing_shards,
    intake_community_proposal,
    load_proof_ledger,
    record_page_proof,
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
    evaluate_edition_readiness,
    validate_apparatus_and_integrity,
)


def _setup_mini_repo(tmp_path: Path) -> RepoPaths:
    src_root = RepoPaths.from_root().root
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(src_root / sub, tmp_path / sub)
    return RepoPaths.from_root(tmp_path)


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


def test_witness_omission_validator_and_mismatch_block_id_localization():
    pages = [
        {
            "page_number": 7,
            "status": "extracted",
            "warning_codes": [],
            "source_page_sha256": "7" * 64,
            "provenance": {"witness_alpha_chars": 1500},
        }
    ]
    blocks = [
        {
            "block_id": "p0007-b001",
            "page_number": 7,
            "reading_order": 1,
            "type": "body",
            "bbox": [80, 120, 900, 260],
            "tagged_text": "Short truncated paragraph<sup>1</sup> only.",
            "plain_text": "Short truncated paragraph1 only.",
        },
        {
            "block_id": "p0007-b002",
            "page_number": 7,
            "reading_order": 2,
            "type": "footnote",
            "bbox": [80, 800, 900, 900],
            "note_label": "1",
            "tagged_text": "<sup>1</sup> Matching note.",
            "plain_text": "1 Matching note.",
        },
        {
            "block_id": "p0007-b003",
            "page_number": 7,
            "reading_order": 3,
            "type": "footnote",
            "bbox": [80, 905, 900, 960],
            "note_label": "2",
            "tagged_text": "<sup>2</sup> Extra footnote missing inline callout.",
            "plain_text": "2 Extra footnote missing inline callout.",
        },
    ]
    issues = validate_apparatus_and_integrity(pages, blocks)
    by_cat = {it.category: it for it in issues}
    assert "suspected_text_omission" in by_cat
    # Points to the last extracted block on the truncated leaf right above the omitted region
    assert by_cat["suspected_text_omission"].block_id == "p0007-b003"
    assert "footnote_marker_mismatch" in by_cat
    # Localized directly to the unmatched extra footnote block p0007-b003!
    assert by_cat["footnote_marker_mismatch"].block_id == "p0007-b003"


def test_book_ast_missing_folio_interpolation_shoulder_suppression_and_dp_proofing_workflow(tmp_path: Path):
    """End-to-end test verifying:
    - Pre-CONTENTS `INTRODUCTION.` preservation + interleaved `CHAPTER N.` TOC pairing
    - Unfolioed chapter-opening leaf interpolation (`fol=None` before `fol=2` -> leaf 4 = folio 1)
      and misprinted neighbor-folio interpolation (`fol=157` between `fol=3` and `fol=5` -> leaf 6 = folio 4)
    - Repeated outer-margin shoulder header (`CHAPTER\\nI.`) suppression across mid-sentence page turns
    - Publisher price-catalog (`>= 3` `(Price ` items) consolidation into `backmatter`
    - Proofing Studio clickable `block_id`s on multi-page `Assembled Reading` paragraphs + footnote `marker`s
    - Two-Round `P1 -> P2` sign-off (`p1_reviewer` preserved) + multi-page `page_signoffs` via `akshara intake` CLI
    """
    repo = _setup_mini_repo(tmp_path)
    cfg = BookConfig(
        book_id="buchanan-mini",
        title="A Journey from Madras (Mini Test)",
        authors=["Francis Buchanan"],
        publication_year=1807,
        collection="indian-economic-history",
    )
    cfg.save(paths=repo)

    run_dir = repo.run_dir("buchanan-mini", "run-ast-1", kind="canonical")
    pages = [
        {
            "page_number": 1,
            "printed_folio": None,
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "1" * 64,
            "warning_codes": [],
        },
        {
            "page_number": 2,
            "printed_folio": "i",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "2" * 64,
            "warning_codes": [],
        },
        {
            "page_number": 3,
            "printed_folio": "iii",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "3" * 64,
            "warning_codes": [],
        },
        # Leaf 4: unfolioed CHAPTER I opening leaf right before printed_folio="2" on leaf 5!
        {
            "page_number": 4,
            "printed_folio": None,
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "4" * 64,
            "warning_codes": [],
        },
        {
            "page_number": 5,
            "printed_folio": "2",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "5" * 64,
            "warning_codes": [],
        },
        {
            "page_number": 6,
            "printed_folio": "3",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "6" * 64,
            "warning_codes": [],
        },
        # Leaf 7: CHAPTER II opening leaf with misprinted folio "157" between "3" (leaf 6) and "5" (leaf 8) -> true folio 4!
        {
            "page_number": 7,
            "printed_folio": "157",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "7" * 64,
            "warning_codes": [],
        },
        {
            "page_number": 8,
            "printed_folio": "5",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "8" * 64,
            "warning_codes": [],
        },
        # Leaf 9: INDEX
        {
            "page_number": 9,
            "printed_folio": "6",
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "9" * 64,
            "warning_codes": [],
        },
        # Leaf 10: Publisher price catalog wrapper at back of volume
        {
            "page_number": 10,
            "printed_folio": None,
            "status": "extracted",
            "page_orientation": "upright",
            "source_page_sha256": "a" * 64,
            "warning_codes": [],
        },
    ]

    long_ch1_sub = (
        "From Madras to Conjeveram, Arcot, Vellore, Paligonda, Satghur, Pedda Naik Durgam, "
        "Venkatagiri, Beydamangalam, Waluru, Bangalore, and Seringapatam through the Carnatic"
    )
    blocks = [
        # Page 1: Title
        {
            "block_id": "p0001-b001",
            "page_number": 1,
            "reading_order": 1,
            "type": "title",
            "bbox": [100, 200, 900, 350],
            "tagged_text": "JOURNEY FROM MADRAS",
            "plain_text": "JOURNEY FROM MADRAS",
            "style_spans": [],
        },
        # Page 2: Pre-CONTENTS INTRODUCTION.
        {
            "block_id": "p0002-b001",
            "page_number": 2,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [150, 120, 850, 180],
            "tagged_text": "INTRODUCTION.",
            "plain_text": "INTRODUCTION.",
            "style_spans": [],
        },
        {
            "block_id": "p0002-b002",
            "page_number": 2,
            "reading_order": 2,
            "type": "body",
            "bbox": [100, 220, 900, 600],
            "tagged_text": "Instructions of the Governor-General in Council.",
            "plain_text": "Instructions of the Governor-General in Council.",
            "style_spans": [],
        },
        # Page 3: CONTENTS with interleaved CHAPTER N. headings + >160-char itinerary entry
        {
            "block_id": "p0003-b001",
            "page_number": 3,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [200, 100, 800, 160],
            "tagged_text": "CONTENTS.",
            "plain_text": "CONTENTS.",
            "style_spans": [],
        },
        {
            "block_id": "p0003-b002",
            "page_number": 3,
            "reading_order": 2,
            "type": "heading",
            "heading_level": 2,
            "bbox": [300, 180, 700, 220],
            "tagged_text": "CHAPTER I.",
            "plain_text": "CHAPTER I.",
            "style_spans": [],
        },
        {
            "block_id": "p0003-b003",
            "page_number": 3,
            "reading_order": 3,
            "type": "toc_entry",
            "bbox": [100, 230, 900, 360],
            "tagged_text": f"{long_ch1_sub} | page 1",
            "plain_text": f"{long_ch1_sub} | page 1",
            "style_spans": [],
        },
        {
            "block_id": "p0003-b004",
            "page_number": 3,
            "reading_order": 4,
            "type": "heading",
            "heading_level": 2,
            "bbox": [300, 380, 700, 420],
            "tagged_text": "CHAPTER II.",
            "plain_text": "CHAPTER II.",
            "style_spans": [],
        },
        {
            "block_id": "p0003-b005",
            "page_number": 3,
            "reading_order": 5,
            "type": "toc_entry",
            "bbox": [100, 430, 900, 500],
            "tagged_text": "Seringapatam and its Vicinity | 4",
            "plain_text": "Seringapatam and its Vicinity | 4",
            "style_spans": [],
        },
        # Page 4 (unfolioed = folio 1): CHAPTER I opening + mid-sentence paragraph continuing onto page 5
        {
            "block_id": "p0004-b001",
            "page_number": 4,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [200, 120, 800, 180],
            "tagged_text": "CHAPTER I.",
            "plain_text": "CHAPTER I.",
            "style_spans": [],
        },
        {
            "block_id": "p0004-b002",
            "page_number": 4,
            "reading_order": 2,
            "type": "body",
            "bbox": [120, 240, 880, 860],
            "tagged_text": "In the low ground between these hills are fine valleys<sup>*</sup>, and in these",
            "plain_text": "In the low ground between these hills are fine valleys*, and in these",
            "style_spans": [],
        },
        {
            "block_id": "p0004-b003",
            "page_number": 4,
            "reading_order": 3,
            "type": "footnote",
            "bbox": [120, 870, 880, 940],
            "note_label": "*",
            "continues_to_next": True,
            "tagged_text": "<sup>*</sup> Survey note begun on leaf 4",
            "plain_text": "* Survey note begun on leaf 4",
            "style_spans": [],
        },
        # Page 5 (folio 2): Repeated outer-margin shoulder header `CHAPTER\nI.` BEFORE syntactic continuation!
        {
            "block_id": "p0005-b001",
            "page_number": 5,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 3,
            "bbox": [40, 110, 165, 190],
            "tagged_text": "CHAPTER\nI.",
            "plain_text": "CHAPTER\nI.",
            "style_spans": [],
        },
        {
            "block_id": "p0005-b002",
            "page_number": 5,
            "reading_order": 2,
            "type": "body",
            "bbox": [180, 110, 900, 500],
            "tagged_text": "have been formed rice fields irrigated by ancient tanks.",
            "plain_text": "have been formed rice fields irrigated by ancient tanks.",
            "style_spans": [],
        },
        {
            "block_id": "p0005-b003",
            "page_number": 5,
            "reading_order": 3,
            "type": "footnote",
            "bbox": [180, 850, 900, 930],
            "note_label": None,
            "continues_from_prev": True,
            "tagged_text": "and concluded on leaf 5.",
            "plain_text": "and concluded on leaf 5.",
            "style_spans": [],
        },
        # Page 6 (folio 3): Prose in Chapter I
        {
            "block_id": "p0006-b001",
            "page_number": 6,
            "reading_order": 1,
            "type": "body",
            "bbox": [120, 120, 880, 500],
            "tagged_text": "Further observations on Conjeveram.",
            "plain_text": "Further observations on Conjeveram.",
            "style_spans": [],
        },
        # Page 7 (misprinted folio "157" -> interpolated as folio 4): CHAPTER II
        {
            "block_id": "p0007-b001",
            "page_number": 7,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [200, 120, 800, 180],
            "tagged_text": "CHAPTER II.",
            "plain_text": "CHAPTER II.",
            "style_spans": [],
        },
        {
            "block_id": "p0007-b002",
            "page_number": 7,
            "reading_order": 2,
            "type": "body",
            "bbox": [120, 220, 880, 600],
            "tagged_text": "Account of Seringapatam.",
            "plain_text": "Account of Seringapatam.",
            "style_spans": [],
        },
        # Page 8 (folio 5): Continuation of Chapter II
        {
            "block_id": "p0008-b001",
            "page_number": 8,
            "reading_order": 1,
            "type": "body",
            "bbox": [120, 120, 880, 600],
            "tagged_text": "Population and manufactures of Mysore.",
            "plain_text": "Population and manufactures of Mysore.",
            "style_spans": [],
        },
        # Page 9 (folio 6): INDEX with `index_entry` blocks
        {
            "block_id": "p0009-b001",
            "page_number": 9,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [250, 100, 750, 160],
            "tagged_text": "INDEX.",
            "plain_text": "INDEX.",
            "style_spans": [],
        },
        {
            "block_id": "p0009-b002",
            "page_number": 9,
            "reading_order": 2,
            "type": "index_entry",
            "bbox": [120, 200, 880, 300],
            "tagged_text": "Arcot, 1\nSeringapatam, 4",
            "plain_text": "Arcot, 1\nSeringapatam, 4",
            "style_spans": [],
        },
        # Page 10: Publisher price catalog with sub-headings (`Memoirs of the Asiatic Society`)
        {
            "block_id": "p0010-b001",
            "page_number": 10,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "bbox": [150, 100, 850, 160],
            "tagged_text": "Memoirs of the Asiatic Society of Bengal.",
            "plain_text": "Memoirs of the Asiatic Society of Bengal.",
            "style_spans": [],
        },
        {
            "block_id": "p0010-b002",
            "page_number": 10,
            "reading_order": 2,
            "type": "body",
            "bbox": [100, 200, 900, 700],
            "tagged_text": "Vol. I. On Sanskrit Epigraphy (Price Rs. 2-0; 2s. 10d.)\nVol. II. Tibetan Grammar (Price Rs. 3-0; 4s.)\nVol. III. Pālas of Bengal (Price Rs. 5-0; 7s.)",
            "plain_text": "Vol. I. On Sanskrit Epigraphy (Price Rs. 2-0; 2s. 10d.)\nVol. II. Tibetan Grammar (Price Rs. 3-0; 4s.)\nVol. III. Pālas of Bengal (Price Rs. 5-0; 7s.)",
            "style_spans": [],
        },
    ]

    envelope = {
        "version": "block-ir-v2",
        "book_id": "buchanan-mini",
        "run_id": "run-ast-1",
        "source_pdf_sha256": "f" * 64,
        "page_count": 10,
        "pages": pages,
        "blocks": blocks,
    }
    atomic_write_json(run_dir / "ir" / "blocks.json", envelope)

    manifest = compile_all_formats("buchanan-mini", "run-ast-1", paths=repo)
    ast_doc = json.loads(Path(manifest["outputs"]["book_ast"]).read_text(encoding="utf-8"))
    sec_summary = [(s["kind"], s["title"], s["start_page"], s["end_page"]) for s in ast_doc["sections"]]

    # Verify Frontmatter, pre-CONTENTS INTRODUCTION, CONTENTS, CHAPTER I (leaf 4..6), CHAPTER II (leaf 7..8), INDEX (9..10)
    assert sec_summary[0] == ("frontmatter", "Frontmatter", 1, 1)
    assert sec_summary[1] == ("introduction", "INTRODUCTION", 2, 2)
    assert sec_summary[2] == ("frontmatter", "CONTENTS", 3, 3)
    assert sec_summary[3][0] == "chapter" and sec_summary[3][2:] == (4, 6)
    assert sec_summary[4] == ("chapter", "CHAPTER II: Seringapatam and its Vicinity", 7, 8)
    assert sec_summary[5] == ("index", "INDEX.", 9, 10)

    # Verify repeated shoulder header `CHAPTER\nI.` on leaf 5 was suppressed AND leaf 4->5 paragraph joined seamlessly!
    ch1_nodes = ast_doc["sections"][3]["nodes"]
    ch1_paras = [n for n in ch1_nodes if n["kind"] == "paragraph"]
    assert any(
        "and in these" in p["tagged_text"] and "have been formed rice fields" in p["tagged_text"] for p in ch1_paras
    )
    assert not any(
        n["kind"] == "heading" and "CHAPTER" in n.get("plain_text", "") and n.get("start_page") == 5 for n in ch1_nodes
    )

    # Export headless Proofing Shards & check shard p0004.json and p0005.json for block_ids + footnote marker!
    proof_out = export_proofing_shards("buchanan-mini", "run-ast-1", out_dir=tmp_path / "proofing_shards", paths=repo)
    proofing_dir = Path(proof_out["out_dir"])
    shard4 = json.loads((proofing_dir / "pages" / "p0004.json").read_text(encoding="utf-8"))
    shard5 = json.loads((proofing_dir / "pages" / "p0005.json").read_text(encoding="utf-8"))

    assert "[@p0004-b002" in shard4["dp_text"]
    assert "[@p0005-b002" in shard5["dp_text"]
    assert '[@p0004-b003 footnote label="*"]' in shard4["dp_text"] or "p0004-b003" in shard4["dp_text"]
    assert "p0005-b003" in shard5["dp_text"]

    # Verify PROOFING_BRIEFING split-footnote report populated cleanly via source_block_ids + label
    briefing_md = Path(manifest["outputs"]["proofing_briefing"]).read_text(encoding="utf-8")
    assert "leaf 4" in briefing_md.lower() or "p. 4" in briefing_md.lower() or "4 ->" in briefing_md

    # Test Two-Round P1 -> P2 workflow + multi-page `page_signoffs` via CLI `akshara intake` (auto-loading active_run_id!)
    p1_proposal = tmp_path / "p1_batch.json"
    atomic_write_json(
        p1_proposal,
        {
            "version": "correction-v2",
            "book_id": "buchanan-mini",
            "run_id": "run-ast-1",
            "reviewer": "round1_volunteer",
            "corrections": [],
            "page_signoffs": [
                {
                    "page_number": 4,
                    "status": "p1_proofed",
                    "reviewer": "round1_volunteer",
                    "source_page_sha256": "4" * 64,
                },
                {
                    "page_number": 5,
                    "status": "p1_proofed",
                    "reviewer": "round1_volunteer",
                    "source_page_sha256": "5" * 64,
                },
            ],
        },
    )
    assert cli_main(["--root", str(repo.root), "intake", "buchanan-mini", "--proposal", str(p1_proposal)]) == 0

    ledger_after_p1 = load_proof_ledger("buchanan-mini", paths=repo)
    assert ledger_after_p1["pages"]["4"]["status"] == "p1_proofed"
    assert ledger_after_p1["pages"]["5"]["status"] == "p1_proofed"

    readiness_p1 = evaluate_edition_readiness(pages, [], proof_ledger=ledger_after_p1, blocks=blocks)
    assert readiness_p1["p1_proofed_page_count"] == 2
    assert readiness_p1["human_verified_page_count"] == 0

    # Round 2 reviewer upgrades page 4 to `verified` -> `p1_reviewer` credit is preserved!
    record_page_proof(
        "buchanan-mini",
        page_number=4,
        source_page_sha256="4" * 64,
        page_blocks=blocks,
        reviewer="round2_editor",
        status="verified",
        attestation={"channel": "community_proposal", "proposal_sha256": "c" * 64},
        paths=repo,
    )
    ledger_after_p2 = load_proof_ledger("buchanan-mini", paths=repo)
    assert ledger_after_p2["pages"]["4"]["status"] == "verified"
    assert ledger_after_p2["pages"]["4"]["p1_reviewer"] == "round1_volunteer"
    assert ledger_after_p2["pages"]["4"]["reviewer"] == "round2_editor"

    readiness_p2 = evaluate_edition_readiness(pages, [], proof_ledger=ledger_after_p2, blocks=blocks)
    assert readiness_p2["p1_proofed_page_count"] == 1
    assert readiness_p2["human_verified_page_count"] == 1

    # Also test `intake_community_proposal(..., envelope=None)` auto-resolution directly
    p2_proposal = tmp_path / "p2_batch.json"
    atomic_write_json(
        p2_proposal,
        {
            "version": "correction-v2",
            "book_id": "buchanan-mini",
            "reviewer": "round2_editor",
            "corrections": [],
            "page_signoffs": [
                {"page_number": 5, "status": "verified", "reviewer": "round2_editor", "source_page_sha256": "5" * 64}
            ],
        },
    )
    res_auto = intake_community_proposal("buchanan-mini", p2_proposal, envelope=None, paths=repo)
    assert res_auto["verified_pages"] == 1


def test_heading_fallback_shoulder_dedup_and_publisher_catalog_consolidation(tmp_path: Path):
    """Verify TOC-less volumes (heading-hierarchy fallback) deduplicate repeated `CHAPTER I.`
    shoulder headers and consolidate multi-heading publisher price catalogs into `backmatter`.
    """
    from akshara.compiler.book_ast import _resolve_section_specs

    blocks = [
        {
            "block_id": "p0001-b001",
            "page_number": 1,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "tagged_text": "CHAPTER I.",
            "plain_text": "CHAPTER I.",
        },
        {
            "block_id": "p0001-b002",
            "page_number": 1,
            "reading_order": 2,
            "type": "heading",
            "heading_level": 2,
            "tagged_text": "Gopāla I.",
            "plain_text": "Gopāla I.",
        },
        {
            "block_id": "p0001-b003",
            "page_number": 1,
            "reading_order": 3,
            "type": "body",
            "tagged_text": "Origin of the dynasty.",
            "plain_text": "Origin of the dynasty.",
        },
        # Repeated shoulder header on page 2 with same (CHAPTER, I) code -> must NOT start a new section!
        {
            "block_id": "p0002-b001",
            "page_number": 2,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 2,
            "tagged_text": "CHAPTER\nI.",
            "plain_text": "CHAPTER\nI.",
        },
        {
            "block_id": "p0002-b002",
            "page_number": 2,
            "reading_order": 2,
            "type": "body",
            "tagged_text": "Continuation of Chapter I.",
            "plain_text": "Continuation of Chapter I.",
        },
        # Publisher price catalog across back-of-volume pages 27-28 with two level-1 display headings and >= 3 `(Price ` entries
        {
            "block_id": "p0027-b001",
            "page_number": 27,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "tagged_text": "Memoirs of the Asiatic Society.",
            "plain_text": "Memoirs of the Asiatic Society.",
        },
        {
            "block_id": "p0027-b002",
            "page_number": 27,
            "reading_order": 2,
            "type": "body",
            "tagged_text": "No. 1 (Price Rs. 2-0)\nNo. 2 (Price Rs. 3-0)\nNo. 3 (Price Rs. 4-0)",
            "plain_text": "No. 1 (Price Rs. 2-0)\nNo. 2 (Price Rs. 3-0)\nNo. 3 (Price Rs. 4-0)",
        },
        {
            "block_id": "p0028-b001",
            "page_number": 28,
            "reading_order": 1,
            "type": "heading",
            "heading_level": 1,
            "tagged_text": "Bibliotheca Indica Series.",
            "plain_text": "Bibliotheca Indica Series.",
        },
        {
            "block_id": "p0028-b002",
            "page_number": 28,
            "reading_order": 2,
            "type": "body",
            "tagged_text": "No. 4 (Price Rs. 1-8)\nNo. 5 (Price Rs. 2-8)\nNo. 6 (Price Rs. 5-0)",
            "plain_text": "No. 4 (Price Rs. 1-8)\nNo. 5 (Price Rs. 2-8)\nNo. 6 (Price Rs. 5-0)",
        },
    ]
    specs = _resolve_section_specs(
        tmp_path / "nonexistent_chapter_map.json",
        blocks,
        {1: "1", 2: "2", 27: "27", 28: "28"},
        28,
    )
    assert [(s["kind"], s["start_page"], s["end_page"]) for s in specs] == [
        ("chapter", 1, 26),
        ("backmatter", 27, 28),
    ]


def test_scan_confirmed_script_anomaly_upgrades_non_critical_only():
    from akshara.proofing.ledger import compute_page_text_sha256
    from akshara.validation import run_all_validators

    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "tagged_text": "Russ. koška and Old Norse Iörð.",
            "plain_text": "Russ. koška and Old Norse Iörð.",
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 2,
            "type": "body",
            "tagged_text": "Corrupt glyph \ufffd in text.",
            "plain_text": "Corrupt glyph \ufffd in text.",
        },
    ]
    envelope = {
        "book_id": "script-check-test",
        "run_id": "r1",
        "pages": [{"page_number": 1, "status": "extracted", "source_page_sha256": "sha1"}],
        "blocks": blocks,
    }
    ledger = {
        "pages": {
            "1": {
                "page_number": 1,
                "status": "machine_reread",
                "signoff_method": "machine_reread",
                "source_page_sha256": "sha1",
                "page_text_sha256": compute_page_text_sha256(blocks),
                "reviewer": "scan-check:test",
                "verified_at": "2026-11-22T00:00:00+00:00",
                "evidence": {
                    "kind": "scan_check",
                    "verify_id": "sc1",
                    "base_run_id": "r1",
                    "verifications_sha256": "deadbeef",
                    "reread_block_ids": ["p0001-b0001", "p0001-b0002"],
                    "confirmed_block_ids": ["p0001-b0001", "p0001-b0002"],
                },
            }
        }
    }
    res = run_all_validators(envelope, declared_scripts=["Latin"], proof_ledger=ledger)
    b1 = [
        it for it in res["items"] if it["block_id"] == "p0001-b0001" and it["category"] == "script_character_confirmed"
    ]
    b2 = [it for it in res["items"] if it["block_id"] == "p0001-b0002" and it["category"] == "script_anomaly"]
    assert b1 and all(it["severity"] == "informational" for it in b1)
    assert len(b2) == 1 and b2[0]["severity"] == "critical"


def test_scan_confirmed_suspected_text_omission_upgrades():
    from akshara.proofing.ledger import compute_page_text_sha256
    from akshara.validation import run_all_validators

    p1_blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "scanner_residue",
            "tagged_text": "iv Preface duplicate leaf.",
            "plain_text": "iv Preface duplicate leaf.",
        }
    ]
    p2_blocks = [
        {
            "block_id": "p0002-b0001",
            "page_number": 2,
            "reading_order": 1,
            "type": "body",
            "tagged_text": "Short body.",
            "plain_text": "Short body.",
        }
    ]
    envelope = {
        "book_id": "omission-check-test",
        "run_id": "r1",
        "pages": [
            {
                "page_number": 1,
                "status": "extracted",
                "source_page_sha256": "sha1",
                "provenance": {"witness_alpha_chars": 600},
            },
            {
                "page_number": 2,
                "status": "extracted",
                "source_page_sha256": "sha2",
                "provenance": {"witness_alpha_chars": 600},
            },
        ],
        "blocks": p1_blocks + p2_blocks,
    }
    ledger = {
        "pages": {
            "1": {
                "page_number": 1,
                "status": "machine_reread",
                "signoff_method": "machine_reread",
                "source_page_sha256": "sha1",
                "page_text_sha256": compute_page_text_sha256(p1_blocks),
                "reviewer": "scan-check:test",
                "verified_at": "2026-11-22T00:00:00+00:00",
                "evidence": {
                    "kind": "scan_check",
                    "verify_id": "sc1",
                    "base_run_id": "r1",
                    "verifications_sha256": "deadbeef",
                    "reread_block_ids": ["p0001-b0001"],
                    "confirmed_block_ids": ["p0001-b0001"],
                },
            }
        }
    }
    res = run_all_validators(envelope, declared_scripts=["Latin"], proof_ledger=ledger)
    p1_items = [it for it in res["items"] if it["page_number"] == 1 and it["category"] == "text_omission_confirmed"]
    p2_items = [it for it in res["items"] if it["page_number"] == 2 and it["category"] == "suspected_text_omission"]
    assert len(p1_items) == 1 and p1_items[0]["severity"] == "informational"
    assert len(p2_items) == 1 and p2_items[0]["severity"] == "review"


def test_prepare_post_correction_blocks_preserves_set_text_hyphen_overrides(tmp_path: Path):
    """M4 R1 B2: explicit `set_text` hyphen restoration/joining must survive `resolve_book_line_wraps`
    even when `evidence/witnesses/` or `ir/line_wraps.json` recorded an opposite wrap verdict,
    while untouched soft-wraps in other `set_text` blocks still resolve normally.
    """
    from akshara.proofing.corrections import prepare_post_correction_blocks

    run_dir = tmp_path / "run"
    witness_dir = run_dir / "evidence" / "witnesses"
    ir_dir = run_dir / "ir"
    witness_dir.mkdir(parents=True)
    ir_dir.mkdir(parents=True)

    # Witness file has physical line-end hyphens for both Can-Channa and experi-ence.
    (witness_dir / "page_0001.txt").write_text(
        "the Governour for Can-\nChanna and universal experi-\nence in North-\nWest.\n",
        encoding="utf-8",
    )
    # Saved line_wraps.json recorded join verdicts for Can-Channa and a prior join for alpha-beta.
    atomic_write_json(
        ir_dir / "line_wraps.json",
        {
            "version": "line-wraps-v2",
            "site_count": 2,
            "verdicts": {"join": 2},
            "sites": [
                {"block_id": "p0001-b0001", "page_number": 1, "left": "Can", "right": "Channa", "verdict": "join"},
                {"block_id": "p0001-b0003", "page_number": 1, "left": "alpha", "right": "beta", "verdict": "join"},
            ],
        },
    )

    # Add enough corpus joined occurrences so `_judge_pair` wants to join `Can-Channa`, `experi-ence`,
    # and wants to keep `alpha-beta` hyphenated.
    raw_blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "tagged_text": "the Governour for CanChanna waited.",
            "plain_text": "the Governour for CanChanna waited.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 2,
            "type": "body",
            "tagged_text": "Tirhšt and universal experi-<unclear>e</unclear>nce.",
            "plain_text": "Tirhšt and universal experi-ence.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0003",
            "page_number": 1,
            "reading_order": 3,
            "type": "body",
            "tagged_text": "The alpha-beta constant.",
            "plain_text": "The alpha-beta constant.",
            "style_spans": [],
        },
        {
            "block_id": "p0002-b0001",
            "page_number": 2,
            "reading_order": 1,
            "type": "body",
            "tagged_text": "CanChanna CanChanna experience experience alpha-beta alpha-beta.",
            "plain_text": "CanChanna CanChanna experience experience alpha-beta alpha-beta.",
            "style_spans": [],
        },
    ]
    corrections = [
        {
            "correction_id": "c-can-channa",
            "page_number": 1,
            "block_id_hint": "p0001-b0001",
            "anchor_text": "the Governour for CanChanna waited.",
            "op": "set_text",
            "replacement_tagged_text": "the Governour for Can-Channa waited.",
        },
        {
            "correction_id": "c-unrelated-diacritic",
            "page_number": 1,
            "block_id_hint": "p0001-b0002",
            "anchor_text": "Tirhšt and universal experi-ence.",
            "op": "set_text",
            "replacement_tagged_text": "Tirhūt and universal experi-ence.",
        },
        {
            "correction_id": "c-explicit-join",
            "page_number": 1,
            "block_id_hint": "p0001-b0003",
            "anchor_text": "The alpha-beta constant.",
            "op": "set_text",
            "replacement_tagged_text": "The alphabeta constant.",
        },
    ]

    resolved, _ = prepare_post_correction_blocks(raw_blocks, corrections, run_dir=run_dir)
    by_id = {b["block_id"]: b["plain_text"] for b in resolved}
    assert "Can-Channa" in by_id["p0001-b0001"]
    assert "Tirhūt" in by_id["p0001-b0002"]
    assert "experience" in by_id["p0001-b0002"]
    assert "alphabeta" in by_id["p0001-b0003"]


def test_line_wrap_witness_never_leaks_across_blocks_or_reevals_set_text(tmp_path: Path):
    """M4 R2-B1: a line-end wrap owned by one block (e.g. margin note `Chandra-gupta` or
    `Brahma-kshatra`) must never leak into another block on the same page to strip a printed
    mid-line hyphen, and `prior_reeval` must never re-hyphenate a `set_text`-corrected block
    (e.g. EHI `p0338-b0005` `Chandra-gupta` and `p0483-b0007` `Brahma-kshatra` / `Ballālacharita`).
    """
    from akshara.proofing.corrections import prepare_post_correction_blocks

    run_dir = tmp_path / "run"
    witness_dir = run_dir / "evidence" / "witnesses"
    ir_dir = run_dir / "ir"
    witness_dir.mkdir(parents=True)
    ir_dir.mkdir(parents=True)

    (witness_dir / "page_0338.txt").write_text("Chandra-\ngupta I. acc.\n", encoding="utf-8")
    (witness_dir / "page_0483.txt").write_text("term Brahma-\nkshatra.\nBallāla-\ncharita\n", encoding="utf-8")
    atomic_write_json(
        ir_dir / "line_wraps.json",
        {
            "version": "line-wraps-v2",
            "site_count": 3,
            "verdicts": {"join": 3},
            "sites": [
                {"block_id": "p0338-b0004", "page_number": 338, "left": "Chandra", "right": "gupta", "verdict": "join"},
                {
                    "block_id": "p0483-b0006",
                    "page_number": 483,
                    "left": "Brahma",
                    "right": "kshatra",
                    "verdict": "join",
                },
                {
                    "block_id": "p0483-b0007",
                    "page_number": 483,
                    "left": "Ballāla",
                    "right": "charita",
                    "verdict": "join",
                },
            ],
        },
    )

    raw_blocks = [
        {
            "block_id": "p0338-b0004",
            "page_number": 338,
            "reading_order": 1,
            "type": "margin_note",
            "tagged_text": "Chandragupta I. acc.",
            "plain_text": "Chandragupta I. acc.",
            "style_spans": [],
        },
        {
            "block_id": "p0338-b0005",
            "page_number": 338,
            "reading_order": 2,
            "type": "body",
            "tagged_text": "Certain it is that Chandra-gupta was raised by Tirhšt.",
            "plain_text": "Certain it is that Chandra-gupta was raised by Tirhšt.",
            "style_spans": [],
        },
        {
            "block_id": "p0483-b0006",
            "page_number": 483,
            "reading_order": 1,
            "type": "margin_note",
            "tagged_text": "Meaning of the term <i>Brahmakshatra.</i>",
            "plain_text": "Meaning of the term Brahmakshatra.",
            "style_spans": [],
        },
        {
            "block_id": "p0483-b0007",
            "page_number": 483,
            "reading_order": 2,
            "type": "blockquote",
            "tagged_text": "shown by the term <i>Brahma-kshatra</i> in the <i>Ballālacharita</i> of kshatriyāṇāḿ.",
            "plain_text": "shown by the term Brahma-kshatra in the Ballālacharita of kshatriyāṇāḿ.",
            "style_spans": [],
        },
        # Corpus majority for Chandragupta / Brahmakshatra so a leaking witness WOULD join them.
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "tagged_text": "Chandragupta Chandragupta Chandragupta Brahmakshatra Brahmakshatra Brahmakshatra.",
            "plain_text": "Chandragupta Chandragupta Chandragupta Brahmakshatra Brahmakshatra Brahmakshatra.",
            "style_spans": [],
        },
    ]
    corrections = [
        {
            "correction_id": "c-p0338-b0005",
            "page_number": 338,
            "block_id_hint": "p0338-b0005",
            "anchor_text": "Certain it is that Chandra-gupta was raised by Tirhšt.",
            "op": "set_text",
            "replacement_tagged_text": "Certain it is that Chandra-gupta was raised by Tirhūt.",
        },
        {
            "correction_id": "c-p0483-b0007",
            "page_number": 483,
            "block_id_hint": "p0483-b0007",
            "anchor_text": "shown by the term Brahma-kshatra in the Ballālacharita of kshatriyāṇāḿ.",
            "op": "set_text",
            "replacement_tagged_text": "shown by the term <i>Brahma-kshatra</i> in the <i>Ballālacharita</i> of kshatriyānāṁ.",
        },
    ]

    resolved, _ = prepare_post_correction_blocks(raw_blocks, corrections, run_dir=run_dir)
    by_id = {b["block_id"]: b["plain_text"] for b in resolved}
    assert "Chandra-gupta" in by_id["p0338-b0005"]
    assert "Tirhūt" in by_id["p0338-b0005"]
    assert "Brahma-kshatra" in by_id["p0483-b0007"]
    assert "Ballālacharita" in by_id["p0483-b0007"]
    assert "Ballāla-charita" not in by_id["p0483-b0007"]


def test_destructive_corrections_refuse_partial_or_fuzzy_larger_block_match() -> None:
    """AGENTS.md §B5: drop_residue and residue set_type may only remove text their anchor quotes."""
    from akshara.proofing.corrections import apply_book_corrections

    base_sentence = "Repeated running header fragment followed by a long body paragraph that must never be deleted."
    blocks = [
        {
            "block_id": "p0010-b0001",
            "page_number": 10,
            "reading_order": 1,
            "type": "body",
            "tagged_text": (
                "Repeated running header fragment followed by a long body paragraph that must "
                "never be deleted when a re-extraction merges the two blocks together."
            ),
            "plain_text": (
                "Repeated running header fragment followed by a long body paragraph that must "
                "never be deleted when a re-extraction merges the two blocks together."
            ),
            "style_spans": [],
        },
        {
            "block_id": "p0010-b0002",
            "page_number": 10,
            "reading_order": 2,
            "type": "body",
            "tagged_text": "Exact residue line to drop.",
            "plain_text": "Exact residue line to drop.",
            "style_spans": [],
        },
        {
            "block_id": "p0010-b0003",
            "page_number": 10,
            "reading_order": 3,
            "type": "table_row",
            "tagged_text": "| | | |",
            "plain_text": "| | | |",
            "style_spans": [],
        },
        # Short unquoted trailing clause (+18 chars, SequenceMatcher ratio > 0.91) -> MUST still be refused (N1)
        {
            "block_id": "p0010-b0004",
            "page_number": 10,
            "reading_order": 4,
            "type": "body",
            "tagged_text": f"{base_sentence} The Raja then sent.",
            "plain_text": f"{base_sentence} The Raja then sent.",
            "style_spans": [],
        },
    ]
    corrs = [
        # Partial anchor on hinted merged block -> MUST NOT match (drop_residue)
        {
            "correction_id": "c-drop-partial-hint",
            "page_number": 10,
            "block_id_hint": "p0010-b0001",
            "anchor_text": "Repeated running header fragment followed by a long body paragraph",
            "op": "drop_residue",
        },
        # Partial anchor on fallback (no hint) -> MUST NOT match (set_type -> running_header)
        {
            "correction_id": "c-settype-partial-fallback",
            "page_number": 10,
            "anchor_text": "Repeated running header fragment followed by a long body paragraph",
            "op": "set_type",
            "replacement_type": "running_header",
        },
        # Full-block anchor -> MUST match cleanly
        {
            "correction_id": "c-drop-full",
            "page_number": 10,
            "block_id_hint": "p0010-b0002",
            "anchor_text": "Exact residue line to drop.",
            "op": "drop_residue",
        },
        # Empty anchor on punctuation-only block -> allowed (zero word chars)
        {
            "correction_id": "c-drop-punct-only",
            "page_number": 10,
            "block_id_hint": "p0010-b0003",
            "anchor_text": "",
            "op": "drop_residue",
        },
        # High-similarity (>0.90) anchor missing a short trailing clause -> MUST NOT match (strict containment)
        {
            "correction_id": "c-drop-short-tail-unquoted",
            "page_number": 10,
            "block_id_hint": "p0010-b0004",
            "anchor_text": base_sentence,
            "op": "drop_residue",
        },
    ]
    out, report = apply_book_corrections(blocks, corrs)
    by_id = {b["block_id"]: b for b in out}
    assert by_id["p0010-b0001"]["type"] == "body"
    assert by_id["p0010-b0002"]["type"] == "scanner_residue"
    assert by_id["p0010-b0003"]["type"] == "scanner_residue"
    assert by_id["p0010-b0004"]["type"] == "body"
    assert report["applied"] == 2
    assert report["unmatched"] == 3


def test_set_text_on_table_row_with_cells_fails_loudly_and_validation_catches_silent_noop() -> None:
    """B4: set_text cannot silently leave cells[] untouched on a table_row; retyping clears cells; validator catches loss."""
    import pytest

    from akshara.proofing.corrections import apply_book_corrections
    from akshara.validation.assembly_integrity import find_ineffective_applied_corrections

    row_block = {
        "block_id": "p0158-b0012",
        "page_number": 158,
        "reading_order": 1,
        "type": "table_row",
        "table_role": "data",
        "tagged_text": "Magaram | Caretadagam",
        "plain_text": "Magaram | Caretadagam",
        "cells": [
            {"text": "Magaram", "plain_text": "Magaram", "colspan": 1, "rowspan": 1},
            {"text": "Caretadagam", "plain_text": "Caretadagam", "colspan": 1, "rowspan": 1},
        ],
        "style_spans": [],
    }
    bad_set_text = [
        {
            "correction_id": "c-bad-set-text-on-cells",
            "page_number": 158,
            "block_id_hint": "p0158-b0012",
            "anchor_text": "Magaram | Caretadagam",
            "op": "set_text",
            "replacement_tagged_text": "Magaram | Carctadagam",
        }
    ]
    with pytest.raises(ValueError, match="set_cells"):
        apply_book_corrections([row_block], bad_set_text)

    # Retyping a misclassified table_row into an illustration via set_text is allowed and must clear stale cells[].
    retype_op = [
        {
            "correction_id": "c-retype-table-to-illus",
            "page_number": 158,
            "block_id_hint": "p0158-b0012",
            "anchor_text": "Magaram | Caretadagam",
            "op": "set_text",
            "replacement_type": "illustration",
            "replacement_tagged_text": "Map of Malabar.",
        }
    ]
    retyped, rep_retype = apply_book_corrections([row_block], retype_op)
    assert rep_retype["applied"] == 1
    assert retyped[0]["type"] == "illustration"
    assert "cells" not in retyped[0]

    # Proper set_cells updates cells[] and tagged_text/plain_text together; validator catches stale published AST.
    good_set_cells = [
        {
            "correction_id": "c-good-set-cells",
            "page_number": 158,
            "block_id_hint": "p0158-b0012",
            "anchor_text": "Magaram | Caretadagam",
            "op": "set_cells",
            "replacement_cells": [
                {"text": "Magaram", "colspan": 1, "rowspan": 1},
                {"text": "Carctadagam", "colspan": 1, "rowspan": 1},
            ],
        }
    ]
    fixed, rep_fixed = apply_book_corrections([row_block], good_set_cells)
    assert rep_fixed["applied"] == 1
    assert fixed[0]["cells"][1]["plain_text"] == "Carctadagam"
    assert fixed[0]["plain_text"] == "Magaram | Carctadagam"

    stale_ast = {
        "sections": [
            {
                "nodes": [
                    {
                        "kind": "table",
                        "header_rows": [],
                        "body_rows": [
                            {
                                "block_id": "p0158-b0012",
                                "cells": [
                                    {"plain_text": "Magaram", "tagged_text": "Magaram"},
                                    {"plain_text": "Caretadagam", "tagged_text": "Caretadagam"},
                                ],
                            }
                        ],
                    }
                ],
                "footnotes": [],
            }
        ]
    }
    fresh_ast = {
        "sections": [
            {
                "nodes": [
                    {
                        "kind": "table",
                        "header_rows": [],
                        "body_rows": [
                            {
                                "block_id": "p0158-b0012",
                                "cells": [
                                    {"plain_text": "Magaram", "tagged_text": "Magaram"},
                                    {"plain_text": "Carctadagam", "tagged_text": "Carctadagam"},
                                ],
                            }
                        ],
                    }
                ],
                "footnotes": [],
            }
        ]
    }
    assert len(find_ineffective_applied_corrections(stale_ast, [row_block], fixed, good_set_cells)) == 1
    assert find_ineffective_applied_corrections(fresh_ast, [row_block], fixed, good_set_cells) == []

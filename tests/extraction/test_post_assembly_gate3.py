"""Gate 3 transactional bisect/rollback, dry-run CLI, and resumable batch ledger tests for `audit-book`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from akshara.cli import main as cli_main
from akshara.compiler.library_staging import compile_all_formats
from akshara.core.atomic import atomic_write_json
from akshara.core.paths import RepoPaths
from akshara.extraction.post_assembly_audit import (
    _bisect_non_regressing,
    _gate3_sandbox_and_commit,
)
from akshara.proofing.ledger import compute_page_text_sha256, load_proof_ledger
from akshara.providers.base import ProviderRequest
from akshara.rubric import score_edition_rubric
from tests.extraction.post_assembly_fixtures import (
    setup_demo_repo as _setup_demo_repo,
)


def test_gate3_bisect_rollback_proof_hash_parity_dry_run_and_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "body",
            "bbox": [80, 100, 900, 180],
            "tagged_text": "First <unclear>item</unclear> here.",
            "plain_text": "First item here.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0002",
            "page_number": 1,
            "reading_order": 2,
            "type": "body",
            "bbox": [80, 200, 900, 280],
            "tagged_text": "Second <unclear>item</unclear> here.",
            "plain_text": "Second item here.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0003",
            "page_number": 1,
            "reading_order": 3,
            "type": "body",
            "bbox": [80, 300, 900, 380],
            "tagged_text": "Third <unclear>item</unclear> here.",
            "plain_text": "Third item here.",
            "style_spans": [],
        },
        {
            "block_id": "p0001-b0004",
            "page_number": 1,
            "reading_order": 4,
            "type": "body",
            "bbox": [80, 400, 900, 480],
            "tagged_text": "Fourth normal sentence.",
            "plain_text": "Fourth normal sentence.",
            "style_spans": [],
        },
    ]
    repo, book, env = _setup_demo_repo(tmp_path, blocks=blocks)
    # Simulate an existing non-stale machine_reread ledger stamp on page 1
    atomic_write_json(
        repo.book_dir("demo-audit-vol") / "proof_ledger.json",
        {
            "version": "proof-ledger-v3",
            "book_id": "demo-audit-vol",
            "pages": {
                "1": {
                    "page_number": 1,
                    "status": "machine_reread",
                    "signoff_method": "machine_reread",
                    "source_page_sha256": "a" * 64,
                    "page_text_sha256": compute_page_text_sha256(blocks),
                    "reviewer": "verify-hotspots",
                    "verified_at": "2026-01-01T00:00:00+00:00",
                    "evidence": {
                        "kind": "verify_hotspots",
                        "base_run_id": "run-1",
                        "verify_id": "v1",
                        "verifications_sha256": "b" * 64,
                        "reread_block_ids": ["p0001-b0001"],
                    },
                }
            },
        },
    )

    # Dry-run CLI makes zero provider calls and zero disk mutations
    monkeypatch.setattr(
        RepoPaths,
        "from_root",
        staticmethod(lambda root=None: RepoPaths(root=tmp_path) if root is None else RepoPaths(root=Path(root))),
    )
    rc = cli_main(["audit-book", "demo-audit-vol", "--dry-run"])
    assert rc == 0
    assert not (repo.book_dir("demo-audit-vol") / "corrections" / "auto_qa.json").exists()
    assert not (repo.experiments_dir / "demo-audit-vol").exists()

    # Pure unit test for _bisect_non_regressing
    bisect_items: list[dict[str, Any]] = [{"id": "g1"}, {"id": "bad"}, {"id": "g2"}, {"id": "g3"}]
    assert _bisect_non_regressing(bisect_items, lambda xs: all(x["id"] != "bad" for x in xs)) == [
        {"id": "g1"},
        {"id": "g2"},
        {"id": "g3"},
    ]

    # Gate 3 transactional bisect: 3 valid corrections + 1 unmatched/regressing correction -> drops ONLY bad one
    base_ast = json.loads(
        (repo.edition_dir(book.collection, "demo-audit-vol") / "book_ast.json").read_text(encoding="utf-8")
    )
    base_rub = score_edition_rubric(base_ast)
    proposed = [
        {
            "correction_id": f"good-{i}",
            "page_number": 1,
            "block_id_hint": f"p0001-b000{i}",
            "anchor_text": blocks[i - 1]["plain_text"],
            "op": "set_text",
            "replacement_tagged_text": f"Resolved item {i} here.",
            "reviewer": "audit-book:mock",
        }
        for i in (1, 2, 3)
    ] + [
        {
            "correction_id": "bad-unmatched",
            "page_number": 1,
            "block_id_hint": "p0001-b9999",
            "anchor_text": "NONEXISTENT ANCHOR",
            "op": "set_text",
            "replacement_tagged_text": "Anything",
            "reviewer": "audit-book:mock",
        }
    ]
    g3 = _gate3_sandbox_and_commit(
        book,
        env,
        repo.find_run_dir("demo-audit-vol", "run-1"),
        {},
        [],
        repo.sources_dir / "demo-audit-vol.originals.pdf",
        proposed,
        [],
        None,
        audit_id="t-g3",
        model_name="mock",
        baseline_ast=base_ast,
        baseline_rubric=base_rub,
        repo=repo,
    )
    assert [c["correction_id"] for c in g3["kept_corrections"]] == ["good-1", "good-2", "good-3"]
    assert g3["dropped_correction_ids"] == ["bad-unmatched"]

    compile_all_formats("demo-audit-vol", "run-1", build_portals=False, paths=repo)
    after_ast = json.loads(
        (repo.edition_dir(book.collection, "demo-audit-vol") / "book_ast.json").read_text(encoding="utf-8")
    )
    assert int(after_ast["quality_summary"]["readiness"]["stale_proof_page_count"]) == 0
    assert load_proof_ledger("demo-audit-vol", paths=repo)["pages"]["1"][
        "page_text_sha256"
    ] != compute_page_text_sha256(blocks)

    capsys.readouterr()
    assert cli_main(["audit-book", "demo-audit-vol", "--skip-existing", "--dry-run"]) == 0
    skip_out = json.loads(capsys.readouterr().out)
    assert skip_out["audited_books"] == 0
    assert skip_out["skipped_books"] == 1


def test_audit_records_billed_failures_and_resumes_complete_batch_under_ceiling(tmp_path: Path) -> None:
    from akshara.core.cost import CostLedger
    from akshara.extraction.post_assembly_audit import _execute_provider_requests
    from akshara.providers.base import ProviderError, ProviderErrorKind, ProviderSuccess

    # P2c: live billed failure must be recorded via release_error_or_record (D58.3), not release_without_spend.
    class _BilledFailureProvider:
        name = "gemini"
        model = "gemini-4-neon"
        pricing_family = "gemini"

        def generate(self, _req: ProviderRequest):
            return ProviderError(
                ProviderErrorKind.SCHEMA_INVALID,
                "invalid json",
                provenance={
                    "provider": "gemini",
                    "model": "gemini-4-neon",
                    "input_tokens": 1200,
                    "output_tokens": 300,
                    "cost_estimate_usd": 0.0081,
                },
            )

    live_ledger = CostLedger(tmp_path / "live_ledger.json", ceiling_usd=1.0, default_reservation_usd=0.01)
    _execute_provider_requests(
        [("k1", ProviderRequest(prompt="audit"))],
        provider=_BilledFailureProvider(),
        ledger=live_ledger,
        raw_dir=tmp_path / "raw_live",
        stage="audit_pass_a",
        use_batch=False,
        audit_root=tmp_path / "audit_live",
        est_in_per_req=1000,
        est_out_per_req=300,
    )
    assert live_ledger.total_spent_usd == pytest.approx(0.0081)
    assert live_ledger.entries[0]["status"] == "schema_invalid"

    # P2a + P2b: already-complete batch resumes even when ceiling_usd is below projected batch cost,
    # and billed batch row failures are recorded in the CostLedger.
    audit_root = tmp_path / "audit_batch"
    meta_path = audit_root / "evidence" / "batch_job_audit_pass_a.json"
    atomic_write_json(
        meta_path,
        {"shards": [{"shard_index": 0, "job_name": "batches/already-paid-1", "item_count": 2}], "complete": True},
    )

    class _BatchResumeProvider:
        name = "gemini"
        model = "gemini-4-neon"
        pricing_family = "gemini"
        submit_calls = 0

        def submit_batch_jobs(self, *args: Any, **kwargs: Any):
            self.submit_calls += 1
            raise AssertionError("Must not re-submit an already-complete batch job")

        def wait_and_collect_batches(self, job_names, req_by_key, **kwargs: Any):
            assert job_names == ["batches/already-paid-1"]
            return {
                "ok_key": ProviderSuccess(
                    data={"structural_corrections": []},
                    raw_response={},
                    provenance={"provider": "gemini", "model": "gemini-4-neon", "cost_estimate_usd": 0.003},
                ),
                "err_key": ProviderError(
                    ProviderErrorKind.RECITATION,
                    "RECITATION",
                    provenance={
                        "provider": "gemini",
                        "model": "gemini-4-neon",
                        "input_tokens": 900,
                        "output_tokens": 50,
                        "cost_estimate_usd": 0.0019,
                    },
                ),
            }

    batch_ledger = CostLedger(tmp_path / "batch_ledger.json", ceiling_usd=0.0001, default_reservation_usd=0.01)
    prov = _BatchResumeProvider()
    res = _execute_provider_requests(
        [("ok_key", ProviderRequest(prompt="a")), ("err_key", ProviderRequest(prompt="b"))],
        provider=prov,
        ledger=batch_ledger,
        raw_dir=tmp_path / "raw_batch",
        stage="audit_pass_a",
        use_batch=True,
        audit_root=audit_root,
        est_in_per_req=20000,
        est_out_per_req=4000,
    )
    assert prov.submit_calls == 0
    assert set(res.keys()) == {"ok_key"}
    assert batch_ledger.total_spent_usd == pytest.approx(0.0049)
    assert sorted(e["status"] for e in batch_ledger.entries) == ["ok", "recitation"]

    # Guard D58.3: no module outside core/cost.py calls ledger.release_without_spend directly.
    src_root = RepoPaths.from_root().root / "src" / "akshara"
    direct_calls = [
        f"{p.relative_to(src_root)}:{n}"
        for p in sorted(src_root.rglob("*.py"))
        if p.name != "cost.py"
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if ".release_without_spend(" in line
    ]
    assert direct_calls == []


def test_audit_batch_resume_replay_does_not_double_bill_failed_rows(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from akshara.core.cost import CostLedger
    from akshara.extraction.post_assembly_audit import _execute_provider_requests
    from akshara.providers.gemini import GeminiProvider

    # Real GeminiProvider with fake client exercising P1 local batch_outputs cache + P2 billed failure recording (N1).
    jsonl_line = json.dumps(
        {
            "key": "k_bad",
            "response": {
                "candidates": [{"content": {"parts": [{"text": "NOT VALID JSON"}]}, "finishReason": "STOP"}],
                "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 200},
            },
        }
    )
    job_counter = {"n": 0}
    download_calls = {"n": 0}

    class _FakeFiles:
        def upload(self, *, file: str, config: dict[str, Any]):
            return SimpleNamespace(name=f"files/in-{job_counter['n']}")

        def download(self, *, file: str) -> bytes:
            download_calls["n"] += 1
            return (jsonl_line + "\n").encode("utf-8")

        def delete(self, *, name: str) -> None:
            return None

    class _FakeBatches:
        def create(self, *, model: str, src: str, config: dict[str, Any]):
            job_counter["n"] += 1
            return SimpleNamespace(name=f"batches/audit-job-{job_counter['n']}")

        def get(self, *, name: str):
            return SimpleNamespace(
                name=name,
                state=SimpleNamespace(name="JOB_STATE_SUCCEEDED"),
                dest=SimpleNamespace(file_name=f"files/out-{name.rsplit('/', 1)[-1]}"),
            )

    provider = GeminiProvider(model="gemini-3.8-flash", api_key="fake-key")
    fake_client = SimpleNamespace(files=_FakeFiles(), batches=_FakeBatches())
    provider._get_client = lambda genai: fake_client
    audit_root = tmp_path / "audit_n1"
    raw_dir = audit_root / "raw_responses"
    ledger_path = audit_root / "cost_ledger.json"
    reqs = [("k_bad", ProviderRequest(prompt="audit", schema_name="post_assembly_structural_audit"))]

    # Run 1: submits batches/audit-job-1, downloads & caches response, records 1 billed failure.
    ledger1 = CostLedger(ledger_path, ceiling_usd=5.0, default_reservation_usd=0.01)
    _execute_provider_requests(
        reqs,
        provider=provider,
        ledger=ledger1,
        raw_dir=raw_dir,
        stage="audit_pass_a",
        use_batch=True,
        audit_root=audit_root,
        est_in_per_req=1000,
        est_out_per_req=200,
    )
    assert len(ledger1.entries) == 1
    spent_after_run1 = ledger1.total_spent_usd
    assert spent_after_run1 > 0.0
    assert download_calls["n"] == 1

    # Run 2 & 3: resume replays from P1 batch_outputs cache for the SAME batch job -> must NOT re-bill!
    for _ in range(2):
        ledger_r = CostLedger(ledger_path, ceiling_usd=5.0, default_reservation_usd=0.01)
        _execute_provider_requests(
            reqs,
            provider=provider,
            ledger=ledger_r,
            raw_dir=raw_dir,
            stage="audit_pass_a",
            use_batch=True,
            audit_root=audit_root,
            est_in_per_req=1000,
            est_out_per_req=200,
        )
        assert len(ledger_r.entries) == 1
        assert ledger_r.total_spent_usd == pytest.approx(spent_after_run1)
        assert download_calls["n"] == 1

    # Run 4: if batch meta is cleared and a genuinely NEW batch job is submitted & fails billed, it IS recorded.
    (audit_root / "evidence" / "batch_job_audit_pass_a.json").unlink()
    ledger4 = CostLedger(ledger_path, ceiling_usd=5.0, default_reservation_usd=0.01)
    _execute_provider_requests(
        reqs,
        provider=provider,
        ledger=ledger4,
        raw_dir=raw_dir,
        stage="audit_pass_a",
        use_batch=True,
        audit_root=audit_root,
        est_in_per_req=1000,
        est_out_per_req=200,
    )
    assert len(ledger4.entries) == 2
    assert ledger4.total_spent_usd == pytest.approx(spent_after_run1 * 2)
    assert download_calls["n"] == 2

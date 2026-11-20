from __future__ import annotations

import json
from pathlib import Path

from akshara.core.paths import RepoPaths
from akshara.validation.corpus_replay import diff_corpus_snapshots, evaluate_corpus_evidence
from akshara.validation.scripts_and_orthography import validate_scripts_and_orthography


def test_architecture_anti_hack_invariants() -> None:
    repo = RepoPaths.from_root()
    report = evaluate_corpus_evidence(repo, code_only=True)
    metrics = report["metrics"]
    assert metrics["hardcoded_book_id_count"] == 0, report["architecture_anti_hack"]["hardcoded_book_ids_in_src"]
    assert metrics["zone_a_provider_import_count"] == 0, report["architecture_anti_hack"]["zone_a_provider_imports"]
    assert metrics["book_specific_compiler_literal_count"] <= 2, report["architecture_anti_hack"][
        "book_specific_compiler_literals"
    ]


def test_canonical_docs_reconciled_with_d36_d37_d38() -> None:
    root = RepoPaths.from_root().root
    decisions = (root / "DECISIONS.md").read_text(encoding="utf-8")
    arch = (root / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")
    rubric = (root / "docs" / "DIGITIZATION_RUBRIC.md").read_text(encoding="utf-8")
    manifesto = (root / "docs" / "MANIFESTO_AND_EVOLUTION.md").read_text(encoding="utf-8")
    agents = (root / "AGENTS.md").read_text(encoding="utf-8")

    assert "## D38 —" in decisions
    assert "D38" in agents
    assert "## 9. Overarching Engineering Philosophy" in arch
    assert "## Framework for Evidence-Based Evolution" in rubric

    stale_two_person_phrases = (
        "two distinct human proofreaders",
        "two distinct people (P1 != P2)",
        "verified by **two distinct people",
    )
    for doc_name, text in (
        ("docs/MANIFESTO_AND_EVOLUTION.md", manifesto),
        ("docs/ARCHITECTURE.md", arch),
        ("docs/DIGITIZATION_RUBRIC.md", rubric),
    ):
        for phrase in stale_two_person_phrases:
            assert phrase not in text, f"Stale D17 mandatory two-person wording {phrase!r} left in {doc_name}"


def test_empirical_latin_orthography_guard_catches_real_corruptions_without_false_positives() -> None:
    real_corruptions = ("Kashmģr", "taslĥm", "BŃdh-Gayā", "Rājyaŕrī", "Jayapālatạh", "Dᴇᴄᴇᴍʙᴇʀ")
    for tok in real_corruptions:
        items = validate_scripts_and_orthography(
            [{"block_id": "p0001-b0001", "page_number": 1, "type": "body", "plain_text": tok}],
            declared_scripts=["Latin"],
        )
        assert any(it.category == "script_anomaly" for it in items), f"Failed to flag empirical slip {tok!r}"

    legit_historical_forms = (
        "Rájputána Śaṅkara ʿAin-i-Akbarī Sørensen Csoma de Kőrös François Bernier ꝑticular shew connexion"
    )
    legit_items = validate_scripts_and_orthography(
        [{"block_id": "p0002-b0001", "page_number": 2, "type": "body", "plain_text": legit_historical_forms}],
        declared_scripts=["Latin"],
    )
    assert legit_items == []


def test_corpus_evidence_scorecard_and_diff_on_synthetic_repo(tmp_path: Path) -> None:
    (tmp_path / "collections").mkdir()
    (tmp_path / "collections" / "indian-economic-history.toml").write_text(
        'slug = "indian-economic-history"\ntitle = "IEH"\n', encoding="utf-8"
    )
    bdir = tmp_path / "books" / "demo-book"
    bdir.mkdir(parents=True)
    (bdir / "book.toml").write_text(
        '[book]\nbook_id = "demo-book"\ntitle = "Demo"\nauthors = ["Author"]\ncollection = "indian-economic-history"\n',
        encoding="utf-8",
    )
    ed = tmp_path / "library" / "indian-economic-history" / "demo-book"
    (ed / "datasets").mkdir(parents=True)
    (ed / "markdown").mkdir(parents=True)

    ast_path = ed / "book_ast.json"
    ast_payload = {
        "sections": [
            {
                "nodes": [
                    {"kind": "verse", "tagged_text": "<sc>First line\nSecond line</sc>"},
                    {
                        "kind": "table",
                        "table_id": "tbl-001",
                        "body_rows": [{"role": "data", "cells": [{"text": "10"}]}],
                    },
                    {
                        "kind": "paragraph",
                        "tagged_text": "Clean diplomatic prose.",
                        "plain_text": "Clean diplomatic prose.",
                    },
                ],
                "footnotes": [],
            }
        ]
    }
    ast_path.write_text(json.dumps(ast_payload), encoding="utf-8")
    tm_path = ed / "datasets" / "tables_manifest.json"
    tm_path.write_text(json.dumps({"tables": [{"table_id": "tbl-001", "arithmetic_verified": True}]}), encoding="utf-8")
    em_path = ed / "edition_manifest.json"
    em_path.write_text(json.dumps({"source": "/home/alice/demo", "tags": ["tables:arithmetic"]}), encoding="utf-8")
    (ed / "markdown" / "01.md").write_text("Clean chapter.\n", encoding="utf-8")

    paths = RepoPaths.from_root(tmp_path)
    before = evaluate_corpus_evidence(paths)
    assert before["metrics"]["compiled_books"] == 1
    assert before["metrics"]["multiline_style_spans_crossing_newline"] == 1
    assert before["metrics"]["unjudged_tables_marked_verified"] == 1
    assert before["metrics"]["books_with_zero_total_tables_badged_arithmetic"] == 1
    assert before["metrics"]["manifests_leaking_local_home_path"] == 1

    # Fix all 4 defects cleanly
    ast_payload["sections"][0]["nodes"][0]["tagged_text"] = "<sc>First line</sc>\nSecond line"
    ast_path.write_text(json.dumps(ast_payload), encoding="utf-8")
    tm_path.write_text(
        json.dumps({"tables": [{"table_id": "tbl-001", "arithmetic_verified": False}]}), encoding="utf-8"
    )
    em_path.write_text(json.dumps({"source": "sources/demo.originals.pdf", "tags": []}), encoding="utf-8")

    after = evaluate_corpus_evidence(paths)
    improved_diff = diff_corpus_snapshots(before, after)
    assert improved_diff["ok"] is True
    for key in (
        "multiline_style_spans_crossing_newline",
        "unjudged_tables_marked_verified",
        "books_with_zero_total_tables_badged_arithmetic",
        "manifests_leaking_local_home_path",
    ):
        assert key in improved_diff["improved"]

    # Regression guard: introduce U+FFFD corruption
    ast_payload["sections"][0]["nodes"][2]["plain_text"] = "Broken \ufffd prose."
    ast_path.write_text(json.dumps(ast_payload), encoding="utf-8")
    corrupted = evaluate_corpus_evidence(paths)
    regressed_diff = diff_corpus_snapshots(after, corrupted)
    assert regressed_diff["ok"] is False
    assert "hard_corruption_nodes" in regressed_diff["regressed"]

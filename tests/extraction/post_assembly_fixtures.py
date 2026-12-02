"""Shared synthetic repo builder and Gate 3 external-validator stub for post-assembly tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf
import pytest

import akshara.extraction.post_assembly_audit as audit_mod
from akshara.compiler.library_staging import compile_all_formats
from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from tests.conftest import setup_mini_repo


def stub_gate3_external_validators(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stub slow external RelaxNG (`xmllint`) and EPUBCheck JVM calls in unit tests.

    Gate 3 compile + ``validate_compiled_edition`` remain active; full unmocked
    ``xmllint``/``epubcheck`` execution is covered directly by the dedicated Gate 3 test.
    """
    monkeypatch.setattr(audit_mod, "validate_tei_relaxng", lambda *_a, **_kw: {"ok": True, "checked": 0})
    monkeypatch.setattr(
        audit_mod,
        "validate_epubcheck_batch",
        lambda *_a, **_kw: {"available": False, "ok": True},
    )


def setup_demo_repo(
    tmp_path: Path,
    *,
    book_id: str = "demo-audit-vol",
    pages: list[dict[str, Any]] | None = None,
    blocks: list[dict[str, Any]] | None = None,
) -> tuple[RepoPaths, BookConfig, dict[str, Any]]:
    repo = setup_mini_repo(tmp_path)

    if pages is None:
        pages = [
            {
                "page_number": 1,
                "status": "extracted",
                "source_page_sha256": "a" * 64,
                "printed_folio": "1",
                "page_orientation": "upright",
            }
        ]
    if blocks is None:
        blocks = [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "heading",
                "heading_level": 1,
                "bbox": [80, 80, 900, 140],
                "tagged_text": "CHAPTER I.",
                "plain_text": "CHAPTER I.",
                "style_spans": [],
            },
            {
                "block_id": "p0001-b0002",
                "page_number": 1,
                "reading_order": 2,
                "type": "body",
                "bbox": [80, 180, 900, 340],
                "tagged_text": "The shew of authority at <unclear>Delhi</unclear> in Rájput annals.",
                "plain_text": "The shew of authority at Delhi in Rájput annals.",
                "style_spans": [],
            },
        ]

    pdf_path = repo.sources_dir / f"{book_id}.originals.pdf"
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    for p in pages:
        pg = doc.new_page(width=600, height=800)
        pg.insert_text((60, 80), f"Synthetic archival leaf {p['page_number']}", fontsize=12)
        for b in [blk for blk in blocks if int(blk["page_number"]) == int(p["page_number"])]:
            y = min(760, max(100, int((b.get("bbox") or [80, 180, 900, 300])[1] * 0.8)))
            pg.insert_text((60, y), str(b.get("plain_text") or "")[:90], fontsize=10)
    doc.save(pdf_path)
    doc.close()

    book = BookConfig(
        book_id=book_id,
        title="Demo Gazetteer & Statistical Abstract",
        authors=["A. Compiler"],
        publication_year=1885,
        collection="indian-economic-history",
        language="en",
        declared_scripts=["latin"],
        archive_id="demo-archive-01",
        active_run_id="run-1",
    )
    book.save(paths=repo)

    run_dir = repo.run_dir(book_id, "run-1", kind="canonical")
    (run_dir / "ir").mkdir(parents=True, exist_ok=True)
    envelope = {
        "version": "block-ir-v2",
        "book_id": book_id,
        "run_id": "run-1",
        "source_pdf_sha256": "f" * 64,
        "page_count": len(pages),
        "pages": pages,
        "blocks": blocks,
    }
    atomic_write_json(run_dir / "ir" / "blocks.json", envelope)
    compile_all_formats(book_id, "run-1", source_pdf_path=pdf_path, build_portals=False, paths=repo)
    return repo, book, envelope

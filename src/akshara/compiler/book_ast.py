"""Single Unified BookAST Assembler: compiles post-correction BlockIR into the canonical BookAST."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from akshara.compiler.ast_note_linking import build_ast_table_cells as _build_ast_table_cells
from akshara.compiler.chapter_map import (
    resolve_section_specs as _resolve_section_specs,
)
from akshara.compiler.chapter_map import (
    resolve_section_specs_from_data,
)
from akshara.compiler.endnote_links import link_book_endnotes
from akshara.compiler.footnote_containers import partition_footnote_containers
from akshara.compiler.heading_levels import reconcile_section_heading_levels
from akshara.compiler.page_furniture import collect_running_header_context
from akshara.compiler.section_assembler import BookSectionAssembler
from akshara.compiler.section_notes import assemble_global_footnotes
from akshara.compiler.section_slicing import (
    _clean_toc_display_title as _clean_toc_display_title,
)
from akshara.compiler.section_slicing import (
    _infer_section_kind as _infer_section_kind,
)
from akshara.compiler.section_slicing import (
    _resolve_toc_anchored_specs as _resolve_toc_anchored_specs,
)
from akshara.compiler.spread_tables import detect_horizontal_spread_page_pairs
from akshara.compiler.taxonomy import build_edition_taxonomy
from akshara.core.config import BookConfig, CollectionConfig
from akshara.core.paths import RepoPaths
from akshara.core.schema import validate_data
from akshara.ir.folios import is_bottom_volume_signature, solve_monotonic_folios
from akshara.ir.line_wraps import count_corpus_usage
from akshara.proofing.corrections import load_book_corrections, prepare_post_correction_blocks
from akshara.proofing.ledger import load_proof_ledger
from akshara.validation import ReviewItem, run_all_validators
from akshara.validation.apparatus_and_integrity import evaluate_edition_readiness


@dataclass(frozen=True, slots=True)
class BookAssemblyInputs:
    """In-memory inputs for deterministic BookAST compilation (`compile_book_ast`)."""

    book: BookConfig
    collection: CollectionConfig
    envelope: dict[str, Any]
    corrected_blocks: list[dict[str, Any]]
    corrections_report: dict[str, Any]
    proof_ledger: dict[str, Any] | None = None
    manual_sections: list[dict[str, Any]] | None = None
    continuation_decisions: dict[str, Any] | None = None
    blind_totals_findings: list[dict[str, Any]] | None = None
    source_pdf_path: str | Path | None = None
    figures_out_dir: str | Path | None = None
    resolved_run_dir: Path | None = None


def compile_book_ast(inputs: BookAssemblyInputs) -> dict[str, Any]:
    """Compile a canonical `BookAST` from pre-loaded `BookAssemblyInputs` (pure in-memory when `figures_out_dir=None`; crops plates via `plate_figures` when `figures_out_dir` is supplied)."""
    book = inputs.book
    collection = inputs.collection
    envelope = inputs.envelope
    corrected_blocks = inputs.corrected_blocks

    post_envelope = {**envelope, "blocks": corrected_blocks}
    validation_report = run_all_validators(
        post_envelope,
        declared_scripts=book.declared_scripts,
        blind_totals_findings=inputs.blind_totals_findings,
        proof_ledger=inputs.proof_ledger,
    )

    review_objs = [ReviewItem(**it) for it in validation_report["items"]]
    readiness = evaluate_edition_readiness(
        envelope.get("pages", []),
        review_objs,
        blocks=corrected_blocks,
        proof_ledger=inputs.proof_ledger,
        run_id=envelope.get("run_id"),
    )
    edition_tier = str(readiness.get("eligible_tier") or "community")

    pages_list = list(envelope.get("pages") or [])
    pages_by_num = {int(p["page_number"]): p for p in pages_list}
    folio_by_page = solve_monotonic_folios(pages_list)

    rh_context = collect_running_header_context(corrected_blocks)
    clean_blocks: list[dict[str, Any]] = []
    for b in corrected_blocks:
        if b.get("type") in {"running_header", "folio", "scanner_residue", "noise"}:
            continue
        if b.get("type") in {"body", "imprint", "caption", "margin_note"} and is_bottom_volume_signature(
            b.get("plain_text"), b.get("bbox")
        ):
            continue
        if b.get("type") == "heading":
            h_plain_chk = str(b.get("plain_text") or "").strip()
            if len(h_plain_chk) > 220 and h_plain_chk.count(". ") >= 2:
                b = {**b, "type": "body"}
        clean_blocks.append(b)
    cell_joined_counts, cell_hyphen_counts = count_corpus_usage(clean_blocks)
    page_count = int(envelope.get("page_count") or len(pages_by_num) or 1)

    cont_map = inputs.continuation_decisions or {}
    spread_pairs = detect_horizontal_spread_page_pairs(clean_blocks)

    fn_container_plan = partition_footnote_containers(clean_blocks)
    global_footnotes, global_note_id_by_block_id = assemble_global_footnotes(
        clean_blocks,
        cont_map,
        folio_by_page,
        spread_pairs,
        cell_joined_counts=cell_joined_counts,
        cell_hyphen_counts=cell_hyphen_counts,
        container_plan=fn_container_plan,
    )

    section_specs = resolve_section_specs_from_data(
        inputs.manual_sections,
        clean_blocks,
        folio_by_page,
        page_count,
    )

    all_fail_pages = sorted(p for p, rec in pages_by_num.items() if rec.get("status") == "fail_closed")
    assembler = BookSectionAssembler(
        clean_blocks=clean_blocks,
        corrected_blocks=corrected_blocks,
        pages_by_num=pages_by_num,
        folio_by_page=folio_by_page,
        page_count=page_count,
        rh_context=rh_context,
        cont_map=cont_map,
        spread_pairs=spread_pairs,
        fn_container_plan=fn_container_plan,
        global_footnotes=global_footnotes,
        global_note_id_by_block_id=global_note_id_by_block_id,
        cell_joined_counts=cell_joined_counts,
        cell_hyphen_counts=cell_hyphen_counts,
        source_pdf_path=inputs.source_pdf_path,
        figures_out_dir=inputs.figures_out_dir,
        resolved_run_dir=inputs.resolved_run_dir,
        all_fail_pages=all_fail_pages,
    )

    assembled_sections = [
        assembler.assemble_section(sec_idx, spec, section_specs) for sec_idx, spec in enumerate(section_specs, start=1)
    ]

    assert assembler.emitted_fail_pages == set(all_fail_pages), (
        f"fail_closed conservation mismatch: emitted={sorted(assembler.emitted_fail_pages)} expected={all_fail_pages}"
    )
    reconcile_section_heading_levels(assembled_sections)
    link_book_endnotes(assembled_sections)

    ast_doc: dict[str, Any] = {
        "version": "book-ast-v2",
        "book_id": book.book_id,
        "run_id": str(envelope.get("run_id") or ""),
        "collection": collection.slug,
        "edition_tier": edition_tier,
        "metadata": {
            "title": book.title,
            "subtitle": book.subtitle,
            "authors": book.authors,
            "publication_year": book.publication_year,
            "imprint": book.imprint,
            "language": book.language,
            "declared_scripts": book.declared_scripts,
            "archive_id": book.archive_id,
            "collection_title": collection.title,
            "cover_palette": collection.publishing.get("cover_palette", "burgundy_ledger"),
            "cover_archetype": book.cover_archetype,
            "period_covered": book.period_covered,
            "regions": book.regions,
            "subjects": book.subjects,
            "page_count": page_count,
        },
        "sections": assembled_sections,
        "tables_index": assembler.tables_index,
        "figures_index": assembler.figures_index,
        "quality_summary": {
            "readiness": readiness,
            "validation_summary": validation_report["summary"],
            "corrections": inputs.corrections_report,
            "review_items": validation_report["items"],
        },
    }
    taxonomy = build_edition_taxonomy(book=book, envelope=envelope, ast_doc=ast_doc)
    ast_doc["metadata"]["taxonomy"] = taxonomy
    ast_doc["quality_summary"]["taxonomy"] = taxonomy
    validate_data("book_ast", ast_doc)
    return ast_doc


def build_book_ast(
    book: BookConfig,
    envelope: dict[str, Any],
    *,
    continuation_decisions: dict[str, Any] | None = None,
    blind_totals_findings: list[dict[str, Any]] | None = None,
    source_pdf_path: str | Path | None = None,
    figures_out_dir: str | Path | None = None,
    run_dir: str | Path | None = None,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    """Load on-disk collection/corrections/ledger/chapter_map state and delegate to `compile_book_ast`."""
    repo = paths or RepoPaths.from_root()
    collection = CollectionConfig.load(book.collection, paths=repo)
    corrections = load_book_corrections(book.book_id, paths=repo)
    proof_ledger = load_proof_ledger(book.book_id, paths=repo)

    resolved_run_dir: Path | None = Path(run_dir) if run_dir is not None else None
    if resolved_run_dir is None and envelope.get("run_id"):
        try:
            resolved_run_dir = repo.find_run_dir(book.book_id, str(envelope["run_id"]))
        except Exception:
            resolved_run_dir = None

    raw_blocks = list(envelope.get("blocks") or [])
    corrected_blocks, corr_report = prepare_post_correction_blocks(
        raw_blocks,
        corrections,
        run_dir=resolved_run_dir,
        continuation_decisions=continuation_decisions,
        book_id=book.book_id,
        pages=envelope.get("pages", []),
        paths=repo,
    )

    manual_sections: list[dict[str, Any]] | None = None
    chapter_map_path = repo.book_dir(book.book_id) / "chapter_map.json"
    if chapter_map_path.is_file():
        data = json.loads(chapter_map_path.read_text(encoding="utf-8"))
        sections = data.get("sections") or []
        if sections:
            manual_sections = list(sections)

    return compile_book_ast(
        BookAssemblyInputs(
            book=book,
            collection=collection,
            envelope=envelope,
            corrected_blocks=corrected_blocks,
            corrections_report=corr_report,
            proof_ledger=proof_ledger,
            manual_sections=manual_sections,
            continuation_decisions=continuation_decisions,
            blind_totals_findings=blind_totals_findings,
            source_pdf_path=source_pdf_path,
            figures_out_dir=figures_out_dir,
            resolved_run_dir=resolved_run_dir,
        )
    )


__all__ = [
    "BookAssemblyInputs",
    "_build_ast_table_cells",
    "_clean_toc_display_title",
    "_infer_section_kind",
    "_resolve_section_specs",
    "_resolve_toc_anchored_specs",
    "build_book_ast",
    "compile_book_ast",
]

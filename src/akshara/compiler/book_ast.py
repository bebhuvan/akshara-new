"""Single Unified BookAST Assembler.

Every output format (Web HTML, Hugo, EPUB 3, Print PDF, Markdown, CSV/Tidy Datasets, and Proofing UI)
compiles exclusively from `BookAST`, guaranteeing zero semantic drift across formats:
- Replays book-scoped anchor-matched corrections from `books/<book_id>/corrections/`
- Solves monotonic Roman + Arabic printed folios (filtering octavo binder signatures like `b`, `G`, `H`)
- Upgrades 1-column leader-dot colonial ledgers (`Rs. As. P.`) and stitches 2-page Verso–Recto spread tables
- Partitions frontmatter, chapters, and appendices via `chapter_map.json`, TOC-anchored block slicing, or heading hierarchy
- Stitches cross-page paragraphs with tag-preserving dehyphenation and inline `[p. N]` folio markers
- Links inline superscript callouts (`* † ‡ § ‖ ¶`, numbers, letters, including `(1)`/`[*]`) to footnotes with unique XML ref IDs
- Merges multi-page and horizontal-spread statistical tables with auto-inferred `colspan` headers
- Crops `<figure>` illustrations and attaches adjacent `caption` blocks
- Emits explicit `[Page N unavailable — inspect source scan]` banners on fail-closed pages
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

from akshara.compiler.chapter_map import resolve_manual_sections
from akshara.compiler.heading_levels import reconcile_section_heading_levels
from akshara.compiler.margin_notes import map_margin_notes
from akshara.compiler.ast_tables import (
    apply_ast_header_colspans,
    collect_dropped_table_headers,
    normalize_ast_table_columns,
    stitch_section_horizontal_spreads,
)
from akshara.compiler.page_furniture import (
    BARE_SECTION_HEAD_RE,
    CHAPTER_HEAD_RE,
    is_bare_column_head,
    is_repeated_section_furniture,
    reorder_twocol_numbered_list_runs,
)
from akshara.compiler.plate_figures import (
    build_figure_node,
    is_decorative_printer_ornament,
    prepare_plate_leaf,
    select_adjacent_figure_captions,
)
from akshara.compiler.prose_seams import (
    allows_uppercase_margin_seam_join,
    can_join_open_paragraph,
    ends_incomplete_prose,
    intervening_leaves_prose_free,
    is_index_entry_continuation,
    is_plate_apparatus_block,
    is_syntactic_prose_continuation,
    select_page_lead_block,
    should_defer_mid_sentence_table,
)
from akshara.compiler.section_notes import (
    assemble_global_footnotes,
    finalize_section_footnotes,
    rewrite_section_note_ids,
    split_compound_callout_marker,
)
from akshara.compiler.taxonomy import build_edition_taxonomy
from akshara.compiler.section_slicing import (
    NON_SECTION_SALUTATION_RE,
    _BARE_APPENDIX_LETTER_RE,
    _BRACKETED_ROMAN_HEADER_RE,
    _EPISTOLARY_DISPATCH_HEAD_RE,
    _SECTION_CODE_RE,
    _build_block_sliced_specs,
    _clean_toc_display_title as _clean_toc_display_title,
    _infer_section_kind,
    _resolve_toc_anchored_specs,
)
from akshara.core.config import BookConfig, CollectionConfig
from akshara.core.paths import RepoPaths
from akshara.core.schema import validate_data
from akshara.core.tags import (
    extract_inline_markers,
    parse_tagged_text,
    split_tagged_lines,
    strip_footnote_callouts_plain,
)
from akshara.extraction.hyphen_policy import join_boundary_tagged_pair
from akshara.extraction.line_wraps import (
    count_corpus_usage,
    merge_hyphenated_tagged_pair,
    normalize_multiline_cell_tagged,
)
from akshara.extraction.normalize import (
    is_bottom_volume_signature,
    solve_monotonic_folios,
)
from akshara.proofing.corrections import load_book_corrections, prepare_post_correction_blocks
from akshara.proofing.ledger import load_proof_ledger
from akshara.validation import ReviewItem, run_all_validators
from akshara.validation.apparatus_and_integrity import (
    evaluate_edition_readiness,
)
from akshara.validation.tables import (
    detect_horizontal_spread_page_pairs,
    parse_colonial_number,
)


INLINE_CALLOUT_SUP_RE = re.compile(
    r"<sup>\s*[\(\[]?\s*((?:[*†‡§‖¶]+|\d+|[a-zA-Z])(?:\s*,\s*(?:[*†‡§‖¶]+|\d+|[a-zA-Z]))*)\s*[\)\]]?\s*</sup>(?!\s*[/\u2044\u2215])"
)
INLINE_ALPHA_CALLOUT_RE = re.compile(
    r"(?:\(\s*<i>\s*([a-z])\s*</i>\s*\)|<i>\s*\(\s*([a-z])\s*\)\s*</i>|\(\s*([a-z])\s*\))"
)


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

    # Run deterministic validators on post-correction IR
    post_envelope = {**envelope, "blocks": corrected_blocks}
    validation_report = run_all_validators(
        post_envelope,
        declared_scripts=book.declared_scripts,
        blind_totals_findings=blind_totals_findings,
        proof_ledger=proof_ledger,
    )

    review_objs = [ReviewItem(**it) for it in validation_report["items"]]
    readiness = evaluate_edition_readiness(
        envelope.get("pages", []),
        review_objs,
        blocks=corrected_blocks,
        proof_ledger=proof_ledger,
        run_id=envelope.get("run_id"),
    )
    edition_tier = str(readiness.get("eligible_tier") or "community")

    pages_list = list(envelope.get("pages") or [])
    pages_by_num = {int(p["page_number"]): p for p in pages_list}
    folio_by_page = solve_monotonic_folios(pages_list)

    clean_blocks: list[dict[str, Any]] = []
    for b in corrected_blocks:
        if b.get("type") in {"running_header", "folio", "scanner_residue", "noise"}:
            continue
        if b.get("type") in {"body", "imprint", "caption", "margin_note"} and is_bottom_volume_signature(
            b.get("plain_text"), b.get("bbox")
        ):
            continue
        # Demote multi-sentence prose paragraphs misclassified as display headings (e.g. numbered bold-lead §36)
        if b.get("type") == "heading":
            h_plain_chk = str(b.get("plain_text") or "").strip()
            if len(h_plain_chk) > 220 and h_plain_chk.count(". ") >= 2:
                b = {**b, "type": "body"}
        clean_blocks.append(b)
    cell_joined_counts, cell_hyphen_counts = count_corpus_usage(clean_blocks)
    page_count = int(envelope.get("page_count") or len(pages_by_num) or 1)

    cont_map = continuation_decisions or {}
    spread_pairs = detect_horizontal_spread_page_pairs(clean_blocks)

    # Pre-stitch footnotes globally BEFORE section slicing so cross-page/shared-page notes never orphan
    global_footnotes, global_note_id_by_block_id = assemble_global_footnotes(
        clean_blocks,
        cont_map,
        folio_by_page,
        spread_pairs,
        cell_joined_counts=cell_joined_counts,
        cell_hyphen_counts=cell_hyphen_counts,
    )

    # Partition book into sections (from `books/<id>/chapter_map.json` if present, else TOC-anchored / heading-inferred)
    chapter_map_path = repo.book_dir(book.book_id) / "chapter_map.json"
    section_specs = _resolve_section_specs(chapter_map_path, clean_blocks, folio_by_page, page_count)

    tables_index: list[dict[str, Any]] = []
    figures_index: list[dict[str, Any]] = []
    assembled_sections: list[dict[str, Any]] = []

    table_counter = 0
    figure_counter = 0
    claimed_global_notes: set[str] = set()
    all_fail_pages = sorted(p for p, rec in pages_by_num.items() if rec.get("status") == "fail_closed")
    claimed_fail_pages: set[int] = set()
    emitted_fail_pages: set[int] = set()
    emitted_page_anchors: set[int] = set()

    for sec_idx, spec in enumerate(section_specs, start=1):
        start_p = int(spec["start_page"])
        end_p = int(spec["end_page"])
        sec_id = f"sec-{sec_idx:02d}"
        slug = _slugify(f"{sec_idx:02d}-{spec['title']}")

        if "block_segments" in spec:
            sec_blocks = [b for (si, ei) in spec["block_segments"] for b in clean_blocks[si:ei]]
            ordered_pages = list(dict.fromkeys(int(b["page_number"]) for b in sec_blocks))
            if ordered_pages:
                start_p = ordered_pages[0]
                end_p = ordered_pages[-1]
            present_set = set(ordered_pages)
        elif "start_block_idx" in spec and "end_block_idx" in spec:
            sec_blocks = list(clean_blocks[int(spec["start_block_idx"]) : int(spec["end_block_idx"])])
            present_pages = sorted({int(b["page_number"]) for b in sec_blocks})
            if present_pages:
                start_p = present_pages[0]
                end_p = max(end_p, present_pages[-1]) if sec_idx == len(section_specs) else present_pages[-1]
            present_set = set(present_pages)
        else:
            sec_blocks = [b for b in clean_blocks if start_p <= int(b["page_number"]) <= end_p]
            present_set = set(range(start_p, end_p + 1))

        if "block_segments" in spec:
            seg_ranges = [(int(seg["start_page"]), int(seg["end_page"])) for seg in (spec.get("segments") or [])]
            sec_fail_pages = [
                fp
                for fp in all_fail_pages
                if fp not in claimed_fail_pages and any(sp <= fp <= ep for (sp, ep) in seg_ranges)
            ]
        elif sec_idx < len(section_specs):
            nxt_spec = section_specs[sec_idx]
            if "start_block_idx" in nxt_spec and int(nxt_spec["start_block_idx"]) < len(clean_blocks):
                next_sec_first_p = int(clean_blocks[int(nxt_spec["start_block_idx"])]["page_number"])
            else:
                next_sec_first_p = int(nxt_spec["start_page"])
            sec_fail_pages = [fp for fp in all_fail_pages if fp not in claimed_fail_pages and fp < next_sec_first_p]
        else:
            sec_fail_pages = [fp for fp in all_fail_pages if fp not in claimed_fail_pages]
        claimed_fail_pages.update(sec_fail_pages)
        if sec_fail_pages and "block_segments" not in spec:
            start_p = min(start_p, min(sec_fail_pages))
            end_p = max(end_p, max(sec_fail_pages))

        if "block_segments" in spec:
            seg_pages_ordered: list[int] = []
            seen_seg_p: set[int] = set()
            fail_set = set(sec_fail_pages)
            for (si, ei), seg in zip(spec["block_segments"], spec.get("segments") or [], strict=False):
                seg_p_from_blks = list(dict.fromkeys(int(b["page_number"]) for b in clean_blocks[si:ei]))
                seg_lo = int(seg.get("start_page") or (seg_p_from_blks[0] if seg_p_from_blks else start_p))
                seg_hi = int(seg.get("end_page") or (seg_p_from_blks[-1] if seg_p_from_blks else end_p))
                extra_fail = [fp for fp in sorted(fail_set) if seg_lo <= fp <= seg_hi]
                merged_seg_p = sorted({*seg_p_from_blks, *extra_fail}) if extra_fail else seg_p_from_blks
                for sp_p in merged_seg_p:
                    if sp_p in pages_by_num and sp_p not in seen_seg_p:
                        seen_seg_p.add(sp_p)
                        seg_pages_ordered.append(sp_p)
            sec_pages = seg_pages_ordered
        elif "start_block_idx" in spec and "end_block_idx" in spec:
            fail_set = set(sec_fail_pages)
            sec_pages = [
                p
                for p in range(start_p, end_p + 1)
                if p in pages_by_num
                and (p in present_set or p in fail_set or pages_by_num[p].get("status") == "fail_closed")
            ]
        else:
            sec_pages = [p for p in range(start_p, end_p + 1) if p in pages_by_num]

        sec_footnote_block_ids = {b["block_id"] for b in sec_blocks if b["type"] == "footnote"}

        # Stitch 2-page Verso–Recto horizontal spread tables & split spread headings within this section
        sec_blocks = stitch_section_horizontal_spreads(sec_blocks)

        # Suppress leaked top running headers & repeated shoulder section-code labels on continuation leaves
        sec_blocks = [
            b for b in sec_blocks if not is_repeated_section_furniture(b, sec_title=str(spec["title"]), start_p=start_p)
        ]

        # Map margin/shoulder notes to target body block IDs
        dropped_repeated_headers = collect_dropped_table_headers(cont_map)
        margin_by_target = map_margin_notes(sec_blocks, cont_map, unrendered_ids=dropped_repeated_headers)

        nodes: list[dict[str, Any]] = []
        # Blocks left out on purpose, with the reason: the missing-block check (AGENTS.md §C2) accepts only these.
        discarded: list[dict[str, str]] = []
        consumed_caption_ids: set[str] = set()

        blocks_by_page: dict[int, list[dict[str, Any]]] = {}
        for b in sec_blocks:
            if b["type"] not in {"footnote", "margin_note"}:
                blocks_by_page.setdefault(int(b["page_number"]), []).append(b)

        open_paragraph: dict[str, Any] | None = None
        pending_deferred_nodes: list[dict[str, Any]] = []
        open_table: dict[str, Any] | None = None
        # Table titles wait for the table (or family-tree figure) they head; several may stack (title, units line).
        pending_titles: list[dict[str, Any]] = []
        occ_by_temp_nid: dict[str, int] = {}
        section_claimed_temp_nids: list[str] = []

        def _flush_paragraph() -> None:
            nonlocal open_paragraph
            if open_paragraph is not None:
                nodes.append(open_paragraph)
                open_paragraph = None
            if pending_deferred_nodes:
                nodes.extend(pending_deferred_nodes)
                pending_deferred_nodes.clear()

        def _emit_pending_titles() -> None:
            # A title no table or figure took (it follows its table, or heads prose) is published where it stands.
            if pending_titles:
                nodes.append(
                    {
                        "kind": "paragraph",
                        "block_ids": [i for t in pending_titles for i in t["block_ids"]],
                        "page_number": pending_titles[0]["page_number"],
                        "end_page": pending_titles[-1]["page_number"],
                        "printed_folio": folio_by_page.get(pending_titles[0]["page_number"], ""),
                        "tagged_text": " — ".join(t["tagged"] for t in pending_titles),
                        "margin_notes": [],
                    }
                )
                pending_titles.clear()

        def _flush_table() -> None:
            nonlocal open_table, table_counter
            if open_table is not None:
                defer_tbl = bool(open_table.pop("_defer_after_paragraph", False)) and open_paragraph is not None
                target_list = pending_deferred_nodes if defer_tbl else nodes
                normalize_ast_table_columns(open_table)
                apply_ast_header_colspans(open_table)
                # Guard against 0-data-row, 1-row pseudo-tables, or 1-cell index column labels (e.g. 'Page')
                total_table_rows = len(open_table["header_rows"]) + len(open_table["body_rows"])
                if (
                    not open_table["body_rows"]
                    or total_table_rows < 2
                    or (open_table["column_count"] < 2 and len(open_table["body_rows"]) < 2)
                ):
                    orphan_rows = [*(open_table.get("header_rows") or []), *(open_table.get("body_rows") or [])]
                    orphan_parts = [
                        str(c.get("tagged_text") or "").strip()
                        for r in orphan_rows
                        for c in (r.get("cells") or [])
                        if str(c.get("plain_text") or "").strip()
                    ]
                    if open_table.get("caption_tagged"):
                        orphan_parts.insert(0, str(open_table["caption_tagged"]))
                    if orphan_parts:
                        target_list.append(
                            {
                                "kind": "paragraph",
                                "block_ids": [
                                    *open_table.get("caption_block_ids", []),
                                    *(str(r["block_id"]) for r in orphan_rows if r.get("block_id")),
                                ],
                                "page_number": open_table["start_page"],
                                "end_page": open_table["end_page"],
                                "printed_folio": folio_by_page.get(
                                    open_table["start_page"], str(open_table["start_page"])
                                ),
                                "tagged_text": " — ".join(orphan_parts),
                                "margin_notes": list(open_table.get("margin_notes") or []),
                            }
                        )
                    open_table = None
                    return

                table_counter += 1
                t_id = f"tbl-{table_counter:03d}"
                open_table["table_id"] = t_id
                inferred_cap = open_table.get("caption")
                inferred_cap_tagged = open_table.get("caption_tagged")
                if not inferred_cap:
                    # Check if immediately preceding node in `nodes` is a short subheading on the same start_page
                    if (
                        nodes
                        and nodes[-1].get("kind") == "heading"
                        and nodes[-1].get("page_number") == open_table["start_page"]
                    ):
                        cand_h = str(nodes[-1].get("plain_text") or "").replace("\n", " ").strip()
                        if 2 <= len(cand_h) <= 140 and not CHAPTER_HEAD_RE.match(cand_h):
                            inferred_cap = cand_h
                            inferred_cap_tagged = str(nodes[-1].get("tagged_text") or cand_h).replace("\n", " ").strip()
                if inferred_cap_tagged and not open_table.get("caption_tagged"):
                    open_table["caption_tagged"] = inferred_cap_tagged
                target_list.append(open_table)
                tables_index.append(
                    {
                        "table_id": t_id,
                        "section_id": sec_id,
                        "section_slug": slug,
                        "caption": inferred_cap or f"Table {table_counter}",
                        "start_page": open_table["start_page"],
                        "end_page": open_table["end_page"],
                        "printed_folio": folio_by_page.get(open_table["start_page"], str(open_table["start_page"])),
                        "column_count": open_table["column_count"],
                        "row_count": len(open_table["body_rows"]),
                        "header_rows": open_table["header_rows"],
                        "body_rows": open_table["body_rows"],
                    }
                )
                open_table = None

        prev_sec_page: int | None = None
        for pnum in sec_pages:
            p_meta = pages_by_num[pnum]
            folio_label = folio_by_page.get(pnum, str(pnum))

            if p_meta.get("status") == "fail_closed" and pnum not in emitted_fail_pages:
                _flush_paragraph()
                _flush_table()
                _emit_pending_titles()
                emitted_fail_pages.add(pnum)
                emitted_page_anchors.add(pnum)
                nodes.append(
                    {
                        "kind": "missing_page_banner",
                        "page_number": pnum,
                        "printed_folio": folio_label,
                        "message": f"[Page {folio_label} (PDF leaf {pnum}) unavailable in machine transcription — inspect original page scan]",
                    }
                )
                prev_sec_page = pnum
                continue

            p_blocks = reorder_twocol_numbered_list_runs(blocks_by_page.get(pnum, []))
            active_p_blocks = [
                b
                for b in p_blocks
                if b["block_id"] not in consumed_caption_ids and b["block_id"] not in dropped_repeated_headers
            ]
            is_plate_leaf, plate_caption_map = prepare_plate_leaf(
                active_p_blocks, pages_by_num=pages_by_num, pnum=pnum, page_count=page_count
            )
            plate_only_open_leaf = False
            page_lead_id: str | None = None
            if active_p_blocks:
                open_end = int(open_paragraph["end_page"]) if open_paragraph is not None else pnum - 1
                pair_dec = cont_map.get(f"{open_end:04d}_{pnum:04d}", {})
                pjoin_top = pair_dec.get("prose_join") or {}
                first_blk = select_page_lead_block(active_p_blocks, open_paragraph)
                page_lead_id = first_blk["block_id"]
                intervening_clean = open_paragraph is not None and intervening_leaves_prose_free(
                    open_end, pnum, blocks_by_page, pages_by_num
                )
                logical_adj = bool(
                    open_paragraph is not None
                    and prev_sec_page is not None
                    and int(open_paragraph["end_page"]) == prev_sec_page
                )
                joins_prev = (not is_plate_leaf) and can_join_open_paragraph(
                    open_paragraph,
                    first_blk,
                    pjoin_top,
                    pnum,
                    intervening_clean=intervening_clean,
                    logical_adjacent=logical_adj,
                )
                continues_open_table = open_table is not None and first_blk.get("type") == "table_row"
                joins_prev_index = (
                    open_paragraph is None
                    and open_table is None
                    and not pending_deferred_nodes
                    and bool(nodes and nodes[-1].get("kind") == "index_entry")
                    and first_blk.get("type") == "index_entry"
                    and is_index_entry_continuation(nodes[-1], str(first_blk.get("plain_text") or ""))
                )
                plate_only_open_leaf = (
                    open_paragraph is not None
                    and open_paragraph.get("kind") in {"paragraph", "blockquote", "list_item"}
                    and is_plate_leaf
                    and ends_incomplete_prose(open_paragraph["tagged_text"])
                )
                if continues_open_table or joins_prev_index:
                    pass  # Inline folio milestone attaches to the first continuation row or stitched index_entry
                elif plate_only_open_leaf:
                    if pnum not in emitted_page_anchors:
                        emitted_page_anchors.add(pnum)
                        pending_deferred_nodes.append(
                            {
                                "kind": "page_anchor",
                                "page_number": pnum,
                                "printed_folio": folio_label,
                            }
                        )
                elif not joins_prev:
                    _flush_paragraph()
                    _flush_table()
                    if pnum not in emitted_page_anchors:
                        emitted_page_anchors.add(pnum)
                        nodes.append(
                            {
                                "kind": "page_anchor",
                                "page_number": pnum,
                                "printed_folio": folio_label,
                            }
                        )

            for b_idx, blk in enumerate(p_blocks):
                bid = blk["block_id"]
                if bid in consumed_caption_ids:
                    continue
                if bid in dropped_repeated_headers:
                    if open_table is not None and blk.get("type") == "table_row":
                        _reconcile_dropped_repeated_table_header(
                            blk,
                            open_table=open_table,
                            footnotes_list=global_footnotes,
                            note_id_by_block_id=global_note_id_by_block_id,
                            cont_map=cont_map,
                            spread_pairs=spread_pairs,
                            occ_by_nid=occ_by_temp_nid,
                            claimed_order=section_claimed_temp_nids,
                        )
                    if blk.get("type") in {"table_row", "table_caption"}:
                        # The drop list comes from the page-pair model: only table furniture is excused (D55).
                        discarded.append({"block_id": bid, "reason": "repeated_table_header"})
                    continue

                btype = blk["type"]
                if btype in {"table_row", "illustration", "caption"}:
                    tagged_with_notes = blk["tagged_text"]
                else:
                    tagged_with_notes = _attach_inline_note_refs(
                        blk,
                        footnotes_list=global_footnotes,
                        note_id_by_block_id=global_note_id_by_block_id,
                        cont_map=cont_map,
                        spread_pairs=spread_pairs,
                        occ_by_nid=occ_by_temp_nid,
                        claimed_order=section_claimed_temp_nids,
                    )
                attached_margins = margin_by_target.get(bid, [])
                for m_note in attached_margins:
                    # A callout printed in a margin note (`acc. A. D. 1018.³`) links to its footnote like any other.
                    if ("<sup>" in m_note["tagged_text"] or "(" in m_note["tagged_text"]) and "[[NOTE:" not in m_note[
                        "tagged_text"
                    ]:
                        m_note["plain_text"] = strip_footnote_callouts_plain(m_note["tagged_text"])
                        m_note["tagged_text"] = _attach_inline_note_refs(
                            {
                                "block_id": m_note["block_id"],
                                "page_number": m_note["page_number"],
                                "tagged_text": m_note["tagged_text"],
                            },
                            footnotes_list=global_footnotes,
                            note_id_by_block_id=global_note_id_by_block_id,
                            cont_map=cont_map,
                            spread_pairs=spread_pairs,
                            occ_by_nid=occ_by_temp_nid,
                            claimed_order=section_claimed_temp_nids,
                        )

                if btype == "table_caption":
                    if not should_defer_mid_sentence_table(open_paragraph, p_blocks, b_idx):
                        _flush_paragraph()
                    _flush_table()
                    if is_bare_column_head(str(blk.get("plain_text") or "")):
                        discarded.append({"block_id": bid, "reason": "column_head"})
                        continue
                    pending_titles.append(
                        {
                            "block_ids": [bid, *([blk["right_block_id"]] if blk.get("right_block_id") else [])],
                            "page_number": pnum,
                            "plain": re.sub(
                                r"\s*\n+\s*",
                                " ",
                                strip_footnote_callouts_plain(blk["tagged_text"]) or blk["plain_text"],
                            ).strip(),
                            "tagged": re.sub(r"\s*\n+\s*", " ", tagged_with_notes).strip(),
                        }
                    )
                    continue

                if btype == "table_row":
                    defer_tbl = bool(open_table and open_table.get("_defer_after_paragraph")) or (
                        open_table is None and should_defer_mid_sentence_table(open_paragraph, p_blocks, b_idx)
                    )
                    if not defer_tbl:
                        _flush_paragraph()
                    row_cells = _build_ast_table_cells(
                        blk,
                        global_footnotes,
                        global_note_id_by_block_id,
                        cont_map,
                        spread_pairs,
                        occ_by_temp_nid,
                        section_claimed_temp_nids,
                        cell_joined_counts=cell_joined_counts,
                        cell_hyphen_counts=cell_hyphen_counts,
                    )
                    role = blk.get("table_role") or "data"
                    row_end_page = int(blk.get("end_page") or pnum)
                    is_repeated_cont_header = (
                        open_table is not None
                        and role in {"header", "subheader"}
                        and bool(open_table["body_rows"])
                        and pnum > int(open_table["start_page"])
                        and tuple(str(c.get("plain_text") or "").strip().lower() for c in row_cells)
                        in {
                            tuple(str(c.get("plain_text") or "").strip().lower() for c in (h.get("cells") or []))
                            for h in open_table["header_rows"]
                        }
                    )
                    if is_repeated_cont_header:
                        discarded.append({"block_id": bid, "reason": "repeated_table_header"})
                        _reconcile_dropped_repeated_table_header(
                            blk,
                            open_table=open_table,
                            footnotes_list=global_footnotes,
                            note_id_by_block_id=global_note_id_by_block_id,
                            cont_map=cont_map,
                            spread_pairs=spread_pairs,
                            occ_by_nid=occ_by_temp_nid,
                            claimed_order=section_claimed_temp_nids,
                        )
                        open_table["end_page"] = max(int(open_table["end_page"]), row_end_page)
                        if attached_margins:
                            open_table.setdefault("margin_notes", []).extend(attached_margins)
                        continue
                    if open_table is None:
                        open_table = {
                            "kind": "table",
                            "caption": " — ".join(t["plain"] for t in pending_titles) or None,
                            "caption_tagged": " — ".join(t["tagged"] for t in pending_titles) or None,
                            "caption_block_ids": [i for t in pending_titles for i in t["block_ids"]],
                            "start_page": pnum,
                            "end_page": row_end_page,
                            "column_count": sum(int(c.get("colspan") or 1) for c in row_cells),
                            "header_rows": [],
                            "body_rows": [],
                            "margin_notes": list(attached_margins),
                            **({"_defer_after_paragraph": True} if defer_tbl else {}),
                        }
                        pending_titles.clear()
                    else:
                        if attached_margins:
                            open_table.setdefault("margin_notes", []).extend(attached_margins)
                        if pnum > int(open_table["start_page"]) and pnum not in emitted_page_anchors and row_cells:
                            emitted_page_anchors.add(pnum)
                            lead_tt = str(row_cells[0].get("tagged_text") or "").lstrip()
                            row_cells[0] = {
                                **row_cells[0],
                                "tagged_text": (
                                    f"[[FOLIO:{pnum}:{folio_label}]] {lead_tt}"
                                    if lead_tt
                                    else f"[[FOLIO:{pnum}:{folio_label}]]"
                                ),
                            }
                        open_table["end_page"] = max(int(open_table["end_page"]), row_end_page)
                        open_table["column_count"] = max(
                            open_table["column_count"],
                            sum(int(c.get("colspan") or 1) for c in row_cells),
                        )

                    is_body_group_divider = False
                    if role == "subheader" and open_table["header_rows"] and not open_table["body_rows"]:
                        non_empty_idxs = [i for i, c in enumerate(row_cells) if str(c.get("plain_text") or "").strip()]
                        if len(row_cells) == 1:
                            is_body_group_divider = True
                        elif (
                            len(row_cells) >= 3
                            and all(int(c.get("colspan") or 1) == 1 for c in row_cells)
                            and non_empty_idxs
                            and max(non_empty_idxs) <= 1
                            and sum(1 for c in row_cells[2:] if not str(c.get("plain_text") or "").strip()) >= 2
                        ):
                            is_body_group_divider = True

                    row_obj = {"block_id": bid, "page_number": pnum, "role": role, "cells": row_cells}
                    if blk.get("right_block_id"):
                        row_obj["right_block_id"] = blk["right_block_id"]  # recto half of a two-page spread row
                    if role in {"header", "subheader"} and not open_table["body_rows"] and not is_body_group_divider:
                        open_table["header_rows"].append(row_obj)
                    else:
                        open_table["body_rows"].append(row_obj)
                    continue
                else:
                    _flush_table()
                    heads_figure = btype in {"illustration", "caption"} or (
                        is_plate_leaf and is_plate_apparatus_block(blk)
                    )
                    # Subheadings may stand between a title and its table ("Food." / "Man.", essays p. 458).
                    next_text = next((nb for nb in p_blocks[b_idx + 1 :] if nb.get("type") != "heading"), {})
                    heads_table = btype == "heading" and next_text.get("type") in {"table_row", "table_caption"}
                    if not heads_table and not (
                        heads_figure and any(nb.get("type") == "illustration" for nb in p_blocks[b_idx:])
                    ):
                        _emit_pending_titles()

                if is_plate_leaf and btype != "illustration" and is_plate_apparatus_block(blk):
                    continue

                if btype == "heading":
                    _flush_paragraph()
                    raw_h = str(blk.get("plain_text") or "").strip()
                    alpha_h = re.sub(r"[^A-Za-z]+", "", raw_h).upper()
                    in_toc_or_idx = spec["kind"] in {"contents", "index"} or any(
                        b.get("type") in {"toc_entry", "index_entry"} for b in p_blocks
                    )
                    if (
                        in_toc_or_idx
                        and len(raw_h) <= 14
                        and not any(ch.isdigit() for ch in raw_h)
                        and alpha_h in {"PAGE", "PAGES", "FOLIO", "FOLIOS", "CHAP", "CHAPTER"}
                    ):
                        continue
                    lvl = max(1, min(3, int(blk.get("heading_level") or 2)))
                    nodes.append(
                        {
                            "kind": "heading",
                            "block_id": bid,
                            "page_number": pnum,
                            "level": lvl,
                            "tagged_text": tagged_with_notes,
                            "plain_text": blk["plain_text"],
                        }
                    )
                elif btype == "caption" and b_idx + 1 < len(p_blocks) and p_blocks[b_idx + 1]["type"] == "illustration":
                    # Defer above-plate caption so the immediately following `illustration` block consumes it
                    continue
                elif btype == "illustration":
                    # A figure never splits a sentence: a cut printed inside an unfinished paragraph waits until
                    # the paragraph closes (Beveridge I-II: 156 paragraphs split at inline woodcuts).
                    defer_figure = plate_only_open_leaf or (
                        open_paragraph is not None
                        and open_paragraph.get("kind") in {"paragraph", "blockquote"}
                        and ends_incomplete_prose(open_paragraph["tagged_text"])
                    )
                    if not defer_figure:
                        _flush_paragraph()
                    adj_cap_blks, adj_cap_blk = select_adjacent_figure_captions(
                        p_blocks=p_blocks,
                        b_idx=b_idx,
                        bid=bid,
                        consumed_caption_ids=consumed_caption_ids,
                        dropped_repeated_headers=dropped_repeated_headers,
                        plate_caption_map=plate_caption_map,
                    )
                    if is_decorative_printer_ornament(
                        blk,
                        page_number=pnum,
                        page_count=page_count,
                        has_adjacent_caption=bool(adj_cap_blks),
                    ):
                        _flush_paragraph()  # a printer's ornament separates; it is never held back like a figure
                        discarded.append({"block_id": bid, "reason": "printer_ornament"})
                        continue

                    figure_counter += 1
                    fig_id = f"fig-{figure_counter:03d}"
                    fig_node = build_figure_node(
                        blk=blk,
                        fig_id=fig_id,
                        pnum=pnum,
                        folio_label=folio_label,
                        p_blocks=p_blocks,
                        b_idx=b_idx,
                        adj_cap_blks=adj_cap_blks,
                        adj_cap_blk=adj_cap_blk,
                        pending_titles=pending_titles,
                        consumed_caption_ids=consumed_caption_ids,
                        attach_note_refs_fn=lambda target_blk: _attach_inline_note_refs(
                            target_blk,
                            footnotes_list=global_footnotes,
                            note_id_by_block_id=global_note_id_by_block_id,
                            cont_map=cont_map,
                            spread_pairs=spread_pairs,
                            occ_by_nid=occ_by_temp_nid,
                            claimed_order=section_claimed_temp_nids,
                        ),
                        cell_joined_counts=cell_joined_counts,
                        cell_hyphen_counts=cell_hyphen_counts,
                        pages_by_num=pages_by_num,
                        source_pdf_path=source_pdf_path,
                        figures_out_dir=figures_out_dir,
                        resolved_run_dir=resolved_run_dir,
                    )
                    if defer_figure:
                        pending_deferred_nodes.append(fig_node)
                    else:
                        nodes.append(fig_node)
                    figures_index.append(fig_node)
                elif btype == "verse":
                    _flush_paragraph()
                    nodes.append(
                        {
                            "kind": "verse",
                            "block_id": bid,
                            "page_number": pnum,
                            "tagged_text": "\n".join(split_tagged_lines(tagged_with_notes)),
                            "margin_notes": attached_margins,
                        }
                    )
                elif btype == "epigraph":
                    _flush_paragraph()
                    nodes.append(
                        {
                            "kind": "epigraph",
                            "block_id": bid,
                            "page_number": pnum,
                            "tagged_text": "\n".join(split_tagged_lines(tagged_with_notes)),
                            "margin_notes": attached_margins,
                        }
                    )
                elif btype == "toc_entry":
                    _flush_paragraph()
                    nodes.append(
                        {
                            "kind": "toc_entry",
                            "block_id": bid,
                            "page_number": pnum,
                            "tagged_text": tagged_with_notes,
                            "plain_text": blk["plain_text"],
                        }
                    )
                elif btype == "index_entry":
                    _flush_paragraph()
                    idx_lines_tagged = "\n".join(split_tagged_lines(tagged_with_notes))
                    idx_plain = str(blk.get("plain_text") or "")
                    if (
                        nodes
                        and nodes[-1].get("kind") == "index_entry"
                        and is_index_entry_continuation(nodes[-1], idx_plain)
                    ):
                        prev_idx = nodes[-1]
                        prev_idx_tt = str(prev_idx.get("tagged_text") or "").rstrip()
                        prev_idx_pt = str(prev_idx.get("plain_text") or "").rstrip()
                        is_first_active_blk = bool(active_p_blocks and active_p_blocks[0]["block_id"] == bid)
                        folio_seam = ""
                        if (
                            is_first_active_blk
                            and pnum > int(prev_idx.get("page_number") or pnum)
                            and pnum not in emitted_page_anchors
                        ):
                            emitted_page_anchors.add(pnum)
                            folio_seam = f"[[FOLIO:{pnum}:{folio_label}]] "
                        nxt_clean = idx_plain.lstrip()
                        if nxt_clean.startswith(("—", "–")):
                            prev_idx["tagged_text"] = f"{prev_idx_tt}\n{folio_seam}{idx_lines_tagged.lstrip()}"
                            prev_idx["plain_text"] = f"{prev_idx_pt}\n{nxt_clean}"
                        elif (
                            re.search(r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF][-‐]$", prev_idx_tt)
                            and nxt_clean[:1].islower()
                        ):
                            merged_i, did_mi = merge_hyphenated_tagged_pair(prev_idx_tt, idx_lines_tagged.lstrip())
                            prev_idx["tagged_text"] = (
                                merged_i if did_mi else f"{prev_idx_tt}{idx_lines_tagged.lstrip()}"
                            )
                            if folio_seam:
                                prev_idx["tagged_text"] = prev_idx["tagged_text"] + " " + folio_seam.strip()
                            prev_idx["plain_text"] = (
                                f"{prev_idx_pt.rstrip('-‐')}{nxt_clean}" if did_mi else f"{prev_idx_pt}{nxt_clean}"
                            )
                        else:
                            sep_i = f" {folio_seam}" if folio_seam else " "
                            prev_idx["tagged_text"] = f"{prev_idx_tt}{sep_i}{idx_lines_tagged.lstrip()}"
                            prev_idx["plain_text"] = f"{prev_idx_pt} {nxt_clean}"
                    else:
                        nodes.append(
                            {
                                "kind": "index_entry",
                                "block_id": bid,
                                "page_number": pnum,
                                "printed_folio": folio_label,
                                "tagged_text": idx_lines_tagged,
                                "plain_text": blk["plain_text"],
                            }
                        )
                else:
                    open_end_p = int(open_paragraph["end_page"]) if open_paragraph is not None else pnum - 1
                    pair_dec = cont_map.get(f"{open_end_p:04d}_{pnum:04d}", {})
                    pjoin = pair_dec.get("prose_join") or {}
                    is_first_active = page_lead_id == bid
                    intervening_clean = open_paragraph is not None and intervening_leaves_prose_free(
                        open_end_p, pnum, blocks_by_page, pages_by_num
                    )
                    logical_adj = bool(
                        open_paragraph is not None
                        and prev_sec_page is not None
                        and int(open_paragraph["end_page"]) == prev_sec_page
                    )
                    should_join = is_first_active and can_join_open_paragraph(
                        open_paragraph,
                        blk,
                        pjoin,
                        pnum,
                        intervening_clean=intervening_clean,
                        logical_adjacent=logical_adj,
                    )
                    _, prev_plain_check, _ = parse_tagged_text(
                        re.sub(r"\[\[NOTE:[^\]]+\]\]|\[\[FOLIO:[^\]]+\]\]", "", open_paragraph["tagged_text"])
                        if open_paragraph is not None
                        else ""
                    )
                    prev_plain_stripped = prev_plain_check.rstrip()
                    same_page_margin_join = (
                        open_paragraph is not None
                        and b_idx > 0
                        and open_paragraph["end_page"] == pnum
                        and open_paragraph["kind"] == "paragraph"
                        and btype == "body"
                        and bool(prev_plain_stripped)
                        and (
                            (
                                bool(attached_margins)
                                and allows_uppercase_margin_seam_join(
                                    prev_plain_check, str(blk.get("plain_text") or "")
                                )
                            )
                            or is_syntactic_prose_continuation(
                                open_paragraph["tagged_text"], str(blk.get("plain_text") or "")
                            )
                        )
                    )
                    if same_page_margin_join and open_paragraph is not None:
                        open_paragraph["tagged_text"] = join_boundary_tagged_pair(
                            open_paragraph["tagged_text"],
                            tagged_with_notes,
                            separator=" ",
                            joined_counts=cell_joined_counts,
                            hyphen_counts=cell_hyphen_counts,
                        )
                        open_paragraph["block_ids"].append(bid)
                        open_paragraph["margin_notes"].extend(attached_margins)
                    elif should_join and open_paragraph is not None:
                        emitted_page_anchors.add(pnum)
                        folio_inline = f" [[FOLIO:{pnum}:{folio_label}]] "
                        open_paragraph["tagged_text"] = join_boundary_tagged_pair(
                            open_paragraph["tagged_text"],
                            tagged_with_notes,
                            separator=folio_inline,
                            explicit_action=blk.get("join_hyphen_override") or pjoin.get("hyphen_action"),
                            joined_counts=cell_joined_counts,
                            hyphen_counts=cell_hyphen_counts,
                        )
                        open_paragraph["end_page"] = pnum
                        open_paragraph["block_ids"].append(bid)
                        open_paragraph["margin_notes"].extend(attached_margins)
                    else:
                        _flush_paragraph()
                        if btype == "blockquote":
                            node_kind = "blockquote"
                        elif btype == "imprint":
                            node_kind = "imprint"
                        elif btype == "list_item":
                            node_kind = "list_item"
                        else:
                            node_kind = "paragraph"
                        open_paragraph = {
                            "kind": node_kind,
                            "block_ids": [bid],
                            "page_number": pnum,
                            "end_page": pnum,
                            "printed_folio": folio_label,
                            "tagged_text": tagged_with_notes,
                            "margin_notes": list(attached_margins),
                        }

            prev_sec_page = pnum

        _flush_paragraph()
        _flush_table()
        _emit_pending_titles()

        # Finalize section footnotes & rename temporary global note IDs -> `sec-XX-fn-YYY`
        sec_footnotes, id_remap = finalize_section_footnotes(
            sec_id=sec_id,
            global_footnotes=global_footnotes,
            section_claimed_temp_nids=section_claimed_temp_nids,
            sec_footnote_block_ids=sec_footnote_block_ids,
            claimed_global_notes=claimed_global_notes,
        )
        if id_remap:
            rewrite_section_note_ids(nodes, sec_footnotes, id_remap)

        sec_entry: dict[str, Any] = {
            "section_id": sec_id,
            "slug": slug,
            "kind": spec["kind"],
            "title": spec["title"],
            "start_page": start_p,
            "end_page": end_p,
            "printed_start_folio": folio_by_page.get(start_p, str(start_p)),
            "printed_end_folio": folio_by_page.get(end_p, str(end_p)),
            "nodes": nodes,
            "footnotes": sec_footnotes,
        }
        if "block_segments" in spec:
            sec_entry["page_numbers"] = sec_pages
        if discarded:
            sec_entry["discarded_blocks"] = discarded
        assembled_sections.append(sec_entry)

    assert emitted_fail_pages == set(all_fail_pages), (
        f"fail_closed conservation mismatch: emitted={sorted(emitted_fail_pages)} expected={all_fail_pages}"
    )
    reconcile_section_heading_levels(assembled_sections)

    ast_doc = {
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
        "tables_index": tables_index,
        "figures_index": figures_index,
        "quality_summary": {
            "readiness": readiness,
            "validation_summary": validation_report["summary"],
            "corrections": corr_report,
            "review_items": validation_report["items"],
        },
    }
    taxonomy = build_edition_taxonomy(book=book, envelope=envelope, ast_doc=ast_doc)
    ast_doc["metadata"]["taxonomy"] = taxonomy
    ast_doc["quality_summary"]["taxonomy"] = taxonomy
    validate_data("book_ast", ast_doc)
    return ast_doc


def _resolve_section_specs(
    chapter_map_path: Path,
    clean_blocks: list[dict[str, Any]],
    folio_by_page: dict[int, str],
    page_count: int,
) -> list[dict[str, Any]]:
    if chapter_map_path.is_file():
        data = json.loads(chapter_map_path.read_text(encoding="utf-8"))
        sections = data.get("sections") or []
        if sections:
            resolved_manual = resolve_manual_sections(sections, clean_blocks)
            # Completeness guard: never drop non-empty blocks sitting before the first or after the last manual section!
            if clean_blocks and resolved_manual:
                first_spec = resolved_manual[0]
                first_p = int(first_spec["start_page"])
                if "start_block_idx" not in first_spec and int(clean_blocks[0]["page_number"]) < first_p:
                    lead_end_idx = next(
                        (i for i, b in enumerate(clean_blocks) if int(b["page_number"]) >= first_p),
                        0,
                    )
                    if lead_end_idx > 0:
                        resolved_manual.insert(
                            0,
                            {
                                "kind": "frontmatter",
                                "title": "Frontmatter",
                                "start_page": int(clean_blocks[0]["page_number"]),
                                "end_page": first_p - 1,
                                "start_block_idx": 0,
                                "end_block_idx": lead_end_idx,
                            },
                        )
                last_spec = resolved_manual[-1]
                last_p = int(last_spec["end_page"])
                has_explicit_end_bid = bool(sections[-1].get("end_block_id") or sections[-1].get("segments"))
                if (
                    not has_explicit_end_bid
                    and ("end_block_idx" not in last_spec or int(last_spec["end_block_idx"]) < len(clean_blocks))
                    and int(clean_blocks[-1]["page_number"]) > last_p
                ):
                    tail_start_idx = max(
                        int(last_spec.get("end_block_idx") or 0),
                        next(
                            (i for i, b in enumerate(clean_blocks) if int(b["page_number"]) > last_p), len(clean_blocks)
                        ),
                    )
                    if tail_start_idx < len(clean_blocks):
                        resolved_manual.append(
                            {
                                "kind": "backmatter",
                                "title": "Backmatter",
                                "start_page": int(clean_blocks[tail_start_idx]["page_number"]),
                                "end_page": max(page_count, int(clean_blocks[-1]["page_number"])),
                                "start_block_idx": tail_start_idx,
                                "end_block_idx": len(clean_blocks),
                            },
                        )
                if resolved_manual and resolved_manual[-1].get("end_block_idx") == len(clean_blocks):
                    resolved_manual[-1]["end_page"] = max(int(resolved_manual[-1]["end_page"]), page_count)
            return resolved_manual

    if not clean_blocks:
        return [{"kind": "chapter", "title": "Complete Text", "start_page": 1, "end_page": page_count}]

    toc_specs = _resolve_toc_anchored_specs(clean_blocks, folio_by_page, page_count)
    if toc_specs is not None:
        return toc_specs

    # Heading-hierarchy fallback (block-indexed so multiple landmarks on the same page never drop!)
    max_front_toc_page = max(35, int(page_count * 0.25))
    toc_pages = {
        int(b["page_number"])
        for b in clean_blocks
        if b.get("type") == "toc_entry" and int(b["page_number"]) <= max_front_toc_page
    }
    plate_label_re = re.compile(r"^\s*(?:PLATE|FIG\.?|FIGURE)\s+(?:[IVXLCDM]+|\d+)\b", re.IGNORECASE)
    numbered_landmark_re = re.compile(
        r"^\s*(?:APPENDIX|CHAPTER|PART|BOOK|LECTURE)\s+[A-Z0-9IVXLCDM]+\.?$",
        re.IGNORECASE,
    )
    starts: list[tuple[int, int, str, str]] = []
    seen_backmatter_index = False
    idx = 0
    while idx < len(clean_blocks):
        blk = clean_blocks[idx]
        if blk.get("type") != "heading":
            idx += 1
            continue
        pnum = int(blk["page_number"])
        _, title, _ = parse_tagged_text(re.sub(r"<sup>.*?</sup>", "", str(blk.get("tagged_text") or "")))
        title = title.replace("\n", " ").replace("&amp;", "&").strip()
        if (
            not title
            or NON_SECTION_SALUTATION_RE.match(title)
            or plate_label_re.match(title)
            or _BRACKETED_ROMAN_HEADER_RE.match(title)
        ):
            idx += 1
            continue
        if pnum in toc_pages and "CONTENT" not in title.upper():
            idx += 1
            continue
        lvl = int(blk.get("heading_level") or 2)
        first_alpha = next((ch for ch in title if ch.isalpha()), "")
        starts_lowercase = bool(first_alpha and first_alpha.islower())
        is_plates_div = bool(re.match(r"^\s*PLATES\s+TO\s+ILLUSTRATE\b", title, re.IGNORECASE))
        m_bare_app = _BARE_APPENDIX_LETTER_RE.match(title)
        is_bare_app_continuation = bool(m_bare_app and starts and starts[-1][2] == "appendix")
        if is_bare_app_continuation and m_bare_app is not None:
            if starts[-1][3].upper().rstrip(".,") in {"APPENDIX", "APPENDICES"}:
                starts[-1] = (starts[-1][0], starts[-1][1], "appendix", f"APPENDIX {m_bare_app.group(1)}")
                idx += 1
                continue
            title = f"APPENDIX {m_bare_app.group(1)}"
        if (
            (lvl == 1 and len(title) <= 120 and not starts_lowercase and not _EPISTOLARY_DISPATCH_HEAD_RE.search(title))
            or CHAPTER_HEAD_RE.match(title)
            or is_plates_div
            or is_bare_app_continuation
        ):
            consumed_next = False
            # Combine `CHAPTER I.` + immediate subtitle (`Introduction.`, etc.), OR multi-line lvl=1 display title
            if idx + 1 < len(clean_blocks):
                nxt = clean_blocks[idx + 1]
                if nxt.get("type") == "heading" and int(nxt["page_number"]) == pnum:
                    _, sub, _ = parse_tagged_text(re.sub(r"<sup>.*?</sup>", "", str(nxt.get("tagged_text") or "")))
                    sub = sub.replace("\n", " ").strip()
                    if sub and not NON_SECTION_SALUTATION_RE.match(sub) and not plate_label_re.match(sub):
                        if title.upper().rstrip(".,") in {"APPENDIX", "APPENDICES"} and _BARE_APPENDIX_LETTER_RE.match(
                            sub
                        ):
                            title = f"APPENDIX {sub.rstrip('.')}"
                            consumed_next = True
                        elif numbered_landmark_re.match(title) and not numbered_landmark_re.match(sub):
                            title = f"{title.rstrip('.')}: {sub}"
                            consumed_next = True
                        elif is_plates_div:
                            title = f"{title} {sub}"
                            consumed_next = True
                        elif lvl == 1 and int(nxt.get("heading_level") or 2) == 1 and not CHAPTER_HEAD_RE.match(sub):
                            title = f"{title} {sub}"
                            consumed_next = True

            norm_upper = title.rstrip(".").strip().upper()
            if starts:
                prev_norm = starts[-1][3].rstrip(".").strip().upper()
                if (
                    norm_upper in {"APPENDIX", "APPENDICES"}
                    and prev_norm in {"APPENDIX", "APPENDICES"}
                    and pnum - starts[-1][1] <= 1
                ):
                    idx += 1
                    continue
                if norm_upper in {"INDEX", "GLOSSARY", "CONTENTS", "PREFACE", "ERRATA"} and prev_norm == norm_upper:
                    idx += 1
                    continue
                if BARE_SECTION_HEAD_RE.match(title):
                    m_cur_code = _SECTION_CODE_RE.match(norm_upper)
                    m_prev_code = _SECTION_CODE_RE.match(prev_norm)
                    if (
                        m_cur_code
                        and m_prev_code
                        and (
                            m_cur_code.group(1).upper(),
                            m_cur_code.group(2).upper(),
                        )
                        == (
                            m_prev_code.group(1).upper(),
                            m_prev_code.group(2).upper(),
                        )
                    ):
                        idx += 1
                        continue
                if seen_backmatter_index and prev_norm == norm_upper:
                    idx += 1
                    continue

            kind = "backmatter" if is_plates_div else _infer_section_kind(title, pnum)
            if kind in {"backmatter", "index"} and norm_upper.startswith("INDEX"):
                seen_backmatter_index = True
            elif seen_backmatter_index and kind == "chapter":
                kind = "backmatter"
            elif (
                starts
                and starts[-1][2] == "appendix"
                and kind == "chapter"
                and re.match(r"^\s*(?:SEPARATE\s+CORRESPONDENCE|ADDENDUM|SUPPLEMENT)\b", title, re.IGNORECASE)
            ):
                kind = "appendix"
            starts.append((idx, pnum, kind, title[:130]))
            if consumed_next:
                idx += 2
                continue
        idx += 1

    first_fm_idx = next((si for si, s in enumerate(starts) if s[2] == "frontmatter" and s[1] <= 15), None)
    if first_fm_idx is not None and first_fm_idx > 0:
        for si in range(first_fm_idx):
            if starts[si][2] == "chapter":
                starts[si] = (starts[si][0], starts[si][1], "frontmatter", starts[si][3])

    if not starts:
        return [{"kind": "chapter", "title": "Complete Text", "start_page": 1, "end_page": page_count}]

    return _build_block_sliced_specs(starts, clean_blocks, page_count)


def _attach_inline_note_refs(
    blk: dict[str, Any],
    *,
    footnotes_list: list[dict[str, Any]],
    note_id_by_block_id: dict[str, str],
    cont_map: dict[str, Any],
    spread_pairs: set[tuple[int, int]],
    occ_by_nid: dict[str, int],
    claimed_order: list[str],
) -> str:
    """Bind inline `<sup>marker</sup>` (including `<sup>(1)</sup>`) and alphabetic `(<i>a</i>)` callouts
    to their exact footnote `note_id` with unique occurrence counters (`[[NOTE:nid:occ:marker]]`).
    """
    tagged = str(blk.get("tagged_text") or "")
    pnum = int(blk["page_number"])
    end_p = int(blk.get("end_page") or pnum)
    bid = blk["block_id"]

    candidate_pages = {pnum, end_p}
    for pl, pr in spread_pairs:
        if pnum in {pl, pr} or end_p in {pl, pr}:
            candidate_pages.update({pl, pr})

    same_unit_notes = [fn for fn in footnotes_list if fn["page_number"] in candidate_pages]
    next_page_notes = [fn for fn in footnotes_list if fn["page_number"] == max(candidate_pages) + 1]
    alpha_labels = {
        str(lbl).strip("().").lower()
        for fn in same_unit_notes
        for lbl in (fn.get("match_labels") or [fn["label"]])
        if len(str(lbl).strip("().")) == 1 and str(lbl).strip("().").isalpha()
    }
    has_alpha_paren = bool(alpha_labels and "(" in tagged)
    if "<sup>" not in tagged and not has_alpha_paren:
        return tagged

    explicit: dict[str, str] = {}
    for pdata in cont_map.values():
        for nl in pdata.get("note_links") or []:
            if nl.get("source_block_id") == bid and nl.get("footnote_block_id") in note_id_by_block_id:
                explicit[str(nl["marker"])] = note_id_by_block_id[nl["footnote_block_id"]]

    def _resolve_target(marker: str, *, allow_claimed: bool = True) -> dict[str, Any] | None:
        norm_m = marker.strip("().\"'")
        target_note_id = explicit.get(marker) or explicit.get(norm_m)
        if target_note_id:
            cand_fn = next((f for f in footnotes_list if f["note_id"] == target_note_id), None)
            if cand_fn is not None:
                cand_labels = [str(x).strip("().\"'") for x in (cand_fn.get("match_labels") or [cand_fn["label"]])]
                if cand_fn["label"] in {"Unmarked", "Note"} or norm_m in cand_labels:
                    return cand_fn
        for fn in same_unit_notes:
            m_set = [str(x).strip("().\"'") for x in (fn.get("match_labels") or [fn["label"]])]
            if fn["linked_from_block_id"] is None and norm_m in m_set:
                return fn
        if allow_claimed:
            for fn in same_unit_notes:
                m_set = [str(x).strip("().\"'") for x in (fn.get("match_labels") or [fn["label"]])]
                if norm_m in m_set:
                    return fn
        # Pushed footnote fallback: callout near bottom of page N whose note landed at top of page N + 1
        for fn in next_page_notes:
            m_set = [str(x).strip("().\"'") for x in (fn.get("match_labels") or [fn["label"]])]
            if fn["linked_from_block_id"] is None and norm_m in m_set:
                return fn
        return None

    def _emit_note_tag(target_entry: dict[str, Any], marker: str) -> str:
        if target_entry["linked_from_block_id"] is None:
            target_entry["linked_from_block_id"] = bid
        nid = target_entry["note_id"]
        if nid not in claimed_order:
            claimed_order.append(nid)
        occ = occ_by_nid.get(nid, 0) + 1
        occ_by_nid[nid] = occ
        return f"<sup>[[NOTE:{nid}:{occ}:{marker}]]</sup>"

    def _sub_sup(match: re.Match[str]) -> str:
        raw_marker = match.group(1).strip()
        if (
            raw_marker.lower() in {"d", "st", "nd", "rd", "th"}
            and match.start() > 0
            and tagged[match.start() - 1].isdigit()
        ):
            return match.group(0)
        parts_m, joiner = split_compound_callout_marker(raw_marker)
        if len(parts_m) >= 2 and ("," in raw_marker or _resolve_target(raw_marker, allow_claimed=True) is None):
            resolved_parts = [(pm, _resolve_target(pm, allow_claimed=True)) for pm in parts_m]
            if resolved_parts and all(te is not None for _, te in resolved_parts):
                return joiner.join(_emit_note_tag(te, pm) for pm, te in resolved_parts if te is not None)
            if "," in raw_marker:
                return match.group(0)
        target_entry = _resolve_target(raw_marker, allow_claimed=True)
        return _emit_note_tag(target_entry, raw_marker) if target_entry is not None else match.group(0)

    out = INLINE_CALLOUT_SUP_RE.sub(_sub_sup, tagged) if "<sup>" in tagged else tagged
    if has_alpha_paren:

        def _sub_alpha(match: re.Match[str]) -> str:
            letter = (match.group(1) or match.group(2) or match.group(3) or "").strip()
            if letter.lower() not in alpha_labels:
                return match.group(0)
            is_italic = bool(match.group(1) or match.group(2))
            if not is_italic and blk.get("type") not in {"table_row", "table_caption", "caption"}:
                return match.group(0)
            target_entry = _resolve_target(letter, allow_claimed=is_italic)
            if target_entry is None:
                return match.group(0)
            return _emit_note_tag(target_entry, f"({letter})")

        out = INLINE_ALPHA_CALLOUT_RE.sub(_sub_alpha, out)
    return out


def _reconcile_dropped_repeated_table_header(
    blk: dict[str, Any],
    *,
    open_table: dict[str, Any],
    footnotes_list: list[dict[str, Any]],
    note_id_by_block_id: dict[str, str],
    cont_map: dict[str, Any],
    spread_pairs: set[tuple[int, int]],
    occ_by_nid: dict[str, int],
    claimed_order: list[str],
) -> None:
    """Reconcile footnote callouts printed on a dropped repeated table continuation header:
    suppress exact duplicate reprints of an already-linked header footnote, or attach distinct notes
    onto the corresponding header cell in `open_table['header_rows']`.
    """
    raw_cells = blk.get("cells") or []
    if not raw_cells or not any(
        "<sup>" in str(c.get("text") or "") or "(" in str(c.get("text") or "") for c in raw_cells
    ):
        return
    fn_by_id = {fn["note_id"]: fn for fn in footnotes_list}
    existing_hdr_note_texts: set[str] = set()
    for hr in open_table.get("header_rows") or []:
        for hc in hr.get("cells") or []:
            for nid in re.findall(r"\[\[NOTE:(tmpfn-\d{4}):", str(hc.get("tagged_text") or "")):
                if nid in fn_by_id:
                    existing_hdr_note_texts.add(
                        re.sub(r"\s+", " ", parse_tagged_text(fn_by_id[nid]["tagged_text"])[1]).strip().casefold()
                    )

    pnum = int(blk["page_number"])
    same_p_notes = [fn for fn in footnotes_list if fn["page_number"] == pnum and fn["linked_from_block_id"] is None]
    if not same_p_notes:
        return

    for c_idx, cell in enumerate(raw_cells):
        c_raw = str(cell.get("text") or "")
        if "<sup>" not in c_raw and "(" not in c_raw:
            continue
        for marker in extract_inline_markers(c_raw):
            norm_m = marker.strip("().\"'")
            target = next(
                (
                    fn
                    for fn in same_p_notes
                    if fn["linked_from_block_id"] is None
                    and norm_m in [str(x).strip("().\"'") for x in (fn.get("match_labels") or [fn["label"]])]
                ),
                None,
            )
            if target is None:
                continue
            cand_norm = re.sub(r"\s+", " ", parse_tagged_text(target["tagged_text"])[1]).strip().casefold()
            if cand_norm and cand_norm in existing_hdr_note_texts:
                target["suppressed_duplicate"] = True
                continue
            # Distinct note on continuation header: attach callout to matching header cell of `open_table`
            target["linked_from_block_id"] = blk["block_id"]
            nid = target["note_id"]
            if nid not in claimed_order:
                claimed_order.append(nid)
            occ = occ_by_nid.get(nid, 0) + 1
            occ_by_nid[nid] = occ
            hrows = open_table.get("header_rows") or []
            if hrows and hrows[-1].get("cells"):
                hcells = hrows[-1]["cells"]
                dest_i = min(c_idx, len(hcells) - 1)
                hcells[dest_i]["tagged_text"] = (
                    f"{str(hcells[dest_i].get('tagged_text') or '').rstrip()}<sup>[[NOTE:{nid}:{occ}:{marker}]]</sup>"
                )


_CELL_TRAILING_UNIT_OR_DITTO_RE = re.compile(
    r"(?:\s*(?:lbs?\.?|per\s+cent\.?|percent|%|acres?|tons?|cwts?\.?|mds?\.?|maunds?|oz\.?|do\.?|[„”\"']+))+\s*$",
    re.IGNORECASE,
)


def _build_ast_table_cells(
    blk: dict[str, Any],
    footnotes_list: list[dict[str, Any]],
    note_id_by_block_id: dict[str, str],
    cont_map: dict[str, Any],
    spread_pairs: set[tuple[int, int]],
    occ_by_nid: dict[str, int],
    claimed_order: list[str],
    *,
    cell_joined_counts: Counter[str] | None = None,
    cell_hyphen_counts: Counter[str] | None = None,
) -> list[dict[str, Any]]:
    raw_cells = blk.get("cells") or []
    joined_counts = cell_joined_counts if cell_joined_counts is not None else Counter()
    hyphen_counts = cell_hyphen_counts if cell_hyphen_counts is not None else Counter()
    out: list[dict[str, Any]] = []
    for c_idx, cell in enumerate(raw_cells):
        c_tagged_raw = str(cell.get("text") or "")
        c_tagged, c_plain, _ = parse_tagged_text(c_tagged_raw)
        if "\n" in c_tagged:
            c_tagged = normalize_multiline_cell_tagged(c_tagged, joined_counts, hyphen_counts)
            c_tagged, c_plain, _ = parse_tagged_text(c_tagged)
        c_plain = strip_footnote_callouts_plain(c_tagged)
        if not c_plain and cell.get("plain_text"):
            c_plain = strip_footnote_callouts_plain(re.sub(r"\s*\n+\s*", " ", str(cell["plain_text"])).strip())
        linked_tagged = _attach_inline_note_refs(
            {
                "block_id": blk["block_id"],
                "page_number": blk["page_number"],
                "end_page": blk.get("end_page"),
                "tagged_text": c_tagged,
            },
            footnotes_list=footnotes_list,
            note_id_by_block_id=note_id_by_block_id,
            cont_map=cont_map,
            spread_pairs=spread_pairs,
            occ_by_nid=occ_by_nid,
            claimed_order=claimed_order,
        )
        stripped_for_num = _CELL_TRAILING_UNIT_OR_DITTO_RE.sub("", c_plain).strip() if c_idx > 0 else c_plain
        is_num = (
            parse_colonial_number(c_plain) is not None or parse_colonial_number(stripped_for_num) is not None
        ) and any(ch.isdigit() for ch in c_plain)
        out.append(
            {
                "tagged_text": linked_tagged,
                "plain_text": c_plain,
                "colspan": max(1, int(cell.get("colspan") or 1)),
                "rowspan": max(1, int(cell.get("rowspan") or 1)),
                "align": "right" if is_num else "left",
            }
        )
    return out


_SLUG_LIGATURES = str.maketrans(
    {
        "æ": "ae",
        "œ": "oe",
        "ß": "ss",
        "ſ": "s",
        "đ": "d",
        "ł": "l",
        "ø": "o",
        "þ": "th",
    }
)


def _slugify(value: str) -> str:
    folded = value.lower().translate(_SLUG_LIGATURES)
    decomposed = unicodedata.normalize("NFD", folded)
    ascii_clean = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_clean).strip("-")
    return slug[:64] or "section"

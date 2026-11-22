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

import difflib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

from akshara.compiler.taxonomy import build_edition_taxonomy
from akshara.core.config import BookConfig, CollectionConfig
from akshara.core.paths import RepoPaths
from akshara.core.schema import validate_data
from akshara.core.tags import (
    extract_inline_markers,
    parse_tagged_text,
    split_tagged_lines,
    strip_footnote_callouts_plain,
)
from akshara.extraction.line_wraps import (
    _TAGGED_HYPHEN_WRAP_RE,
    _has_adjacent_compound_hyphen,
    _hyphen_outside_close_tag,
    _joined_form_attested,
    _judge_pair,
    count_corpus_usage,
    merge_hyphenated_tagged_pair,
    normalize_multiline_cell_tagged,
)
from akshara.extraction.normalize import (
    is_bottom_volume_signature,
    roman_to_int,
    solve_monotonic_folios,
    split_note_label_markers,
)
from akshara.proofing.corrections import (
    load_book_corrections,
    load_proof_ledger,
    prepare_post_correction_blocks,
)
from akshara.source.pdf_ingest import crop_normalized_bbox, resolve_page_prerotation
from akshara.validation import ReviewItem, run_all_validators
from akshara.validation.apparatus_and_integrity import (
    FOOTNOTE_CALLOUT_CARRIERS,
    evaluate_edition_readiness,
    is_unnumbered_bibliographic_note,
    order_two_column_page_footnotes,
)
from akshara.validation.tables import (
    align_header_cells_sequence,
    detect_horizontal_spread_page_pairs,
    group_table_blocks,
    is_horizontal_spread_pair,
    merge_horizontal_spread_groups,
    parse_colonial_number,
    prune_redundant_rowspan_shadow_cells,
)

CHAPTER_HEAD_RE = re.compile(
    r"^\s*(?:(?:FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH|SEVENTH|EIGHTH|NINTH|TENTH)\s+)?"
    r"(?:CHAPTER|CHAP\.?|BOOK|PART|LETTERS?|APPENDIX|LECTURE|ESSAY|SECTION)\b|"
    r"^\s*(?:PREFACE|INTRODUCTION|CONTENTS|DEDICATION|INDEX|GLOSSARY|ADDENDUM)\b",
    re.IGNORECASE,
)

POST_TOC_LANDMARK_RE = re.compile(
    r"^\s*(?:ADDENDUM\b|POSTSCRIPT\b|(?:GENERAL\s+)?INDEX\b|GLOSSARY\b|ERRATA\b)",
    re.IGNORECASE,
)

POST_BOOK_ADVERTISEMENTS_RE = re.compile(
    r"^\s*(?:WORKS\s+BY\s+THE\s+SAME\s+AUTHOR|BY\s+THE\s+SAME\s+AUTHOR|"
    r"PUBLISHER'?S?\s+(?:CATALOGUE|ANNOUNCEMENTS?|ADVERTISEMENTS?)|"
    r"NEW\s+AND\s+RECENT\s+WORKS|A\s+SELECTION\s+OF\s+WORKS|"
    r"G\.\s*A\.\s*NATESAN\s*(?:&|&amp;|AND)\s*CO|P\.\s*S\.\s*KING\s*(?:&|&amp;|AND)\s*SON|"
    r"ALL\s+ABOUT\s+THE\s+WAR\b)",
    re.IGNORECASE,
)

_NUMBERED_CHAPTER_TOC_RE = re.compile(
    r"^\s*(?:[IVXLCDM]{1,6}\.(?:[—–\-]+\s*|\s+)|[IVX]{2,5}\s+|\d{1,2}\.\s+)[A-Za-z\"'“]",
    re.IGNORECASE,
)
_BRACKETED_ROMAN_HEADER_RE = re.compile(r"^\s*[IVXLCDM]+\s*\]\.?\s*$", re.IGNORECASE)
_BARE_APPENDIX_LETTER_RE = re.compile(r"^\s*([A-Z])\.\s*$")

NON_SECTION_SALUTATION_RE = re.compile(
    r"^\s*(?:MY\s+LORD\b|SIR\b|DEAR\s+SIR\b|GENTLEMEN\b|TO\s+THE\s+EDITOR\b|FROM\s+[A-Z]\.\s*[A-Z]\.|REMARKS\.?$|MADRAS\s+SYSTEM\.?$|NOTICE\.?$)",
    re.IGNORECASE,
)

LEADING_MARKER_STRIP_RE = re.compile(
    r"^\s*(?:<sup>\s*[\(\[]?\s*(?:[*†‡§‖¶]+|\d+|[a-zA-Z])\s*[\)\]]?\s*</sup>|"
    r"\(\s*(?:<i>)?\s*(?:[*†‡§‖¶]+|\d+|[a-zA-Z])\s*(?:</i>)?\s*\)|"
    r"<i>\s*\(\s*[a-zA-Z]\s*\)\s*</i>|"
    r"<i>([a-zA-Z])</i>(?=\s+[A-Z])|"
    r"(?:[*†‡§‖¶]+|\d+\.|[a-zA-Z]\)))\s*"
)

INLINE_CALLOUT_SUP_RE = re.compile(
    r"<sup>\s*[\(\[]?\s*((?:[*†‡§‖¶]+|\d+|[a-zA-Z])(?:\s*,\s*(?:[*†‡§‖¶]+|\d+|[a-zA-Z]))*)\s*[\)\]]?\s*</sup>(?!\s*[/\u2044\u2215])"
)
INLINE_ALPHA_CALLOUT_RE = re.compile(
    r"(?:\(\s*<i>\s*([a-z])\s*</i>\s*\)|<i>\s*\(\s*([a-z])\s*\)\s*</i>|\(\s*([a-z])\s*\))"
)

_TOC_DITTO_RE = re.compile(
    r'^\s*(?:[„"”\'\u201c\u201d\u201e]+|do\.?)(?:\s+(?:[„"”\'\u201c\u201d\u201e]+|do\.?))*\s+(.+)$',
    re.IGNORECASE,
)
_EPISTOLARY_DISPATCH_HEAD_RE = re.compile(
    r"\(\s*(?:Ibid\.|O\.\s*C\.|Brit\.\s*Mus\.|Factory\s+Records|Marine\s+Records|Abstract\s+only)[^)]*\)\.?\d*\s*$",
    re.IGNORECASE,
)
_APPENDIX_CODE_RE = re.compile(r"^\s*APPENDIX\s+([A-Z0-9]+)\b", re.IGNORECASE)
_SECTION_CODE_RE = re.compile(
    r"^\s*(APPENDIX|CHAPTER|PART|BOOK|LECTURE)\s+([A-Z0-9IVXLCDM]+)\b",
    re.IGNORECASE,
)
_BARE_SECTION_HEAD_RE = re.compile(
    r"^\s*(?:(?:APPENDIX|CHAPTER|PART|BOOK|LECTURE)\s+[A-Z0-9IVXLCDM]+|INTRODUCTION|PREFACE|INDEX|GLOSSARY)\.?$",
    re.IGNORECASE,
)
_ILLUS_WRAPPER_RE = re.compile(r"^\s*\[\s*illustration(?:\s*:\s*([^\]]*))?\s*\]\s*", re.IGNORECASE)
_DECORATIVE_ORNAMENT_RE = re.compile(
    r"^\s*(?:decorative\s+(?:line|rule|divider|curly\s+brace|bracket|ornament|border|flourish)|"
    r"printer'?s?\s+ornament|"
    r"(?:[a-z]+\s+){0,2}publisher'?s?\s+(?:monogram|logo|colophon|device|mark))\b",
    re.IGNORECASE,
)


def _clean_illustration_title(
    raw_text: str,
    *,
    joined_counts: Counter[str] | None = None,
    hyphen_counts: Counter[str] | None = None,
) -> str:
    txt = (raw_text or "").strip()
    m = _ILLUS_WRAPPER_RE.match(txt)
    if m:
        inner = (m.group(1) or "").strip()
        rest = txt[m.end() :].strip()
        txt = f"{inner} — {rest}".strip(" —") if (inner and rest) else (inner or rest)
    lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
    if not lines:
        return ""
    jc = joined_counts if joined_counts is not None else Counter()
    hc = hyphen_counts if hyphen_counts is not None else Counter()
    if len(lines) >= 2 and re.match(r"^(?:plate|fig\.?|figure|map|plan)\s+[ivxlcdm\d]+\.?$", lines[0], re.I):
        rest_dehyp = normalize_multiline_cell_tagged("\n".join(lines[1:]), jc, hc)
        rest_single = re.sub(r"\s+", " ", rest_dehyp).strip()
        return f"{lines[0]} — {rest_single}" if rest_single else lines[0]
    dehyp = normalize_multiline_cell_tagged("\n".join(lines), jc, hc)
    return re.sub(r"\s+", " ", dehyp).strip()


def _is_decorative_printer_ornament(
    blk: dict[str, Any],
    *,
    page_number: int,
    page_count: int,
    has_adjacent_caption: bool,
) -> bool:
    bbox = blk.get("bbox") or [0, 0, 1000, 1000]
    cleaned = _clean_illustration_title(str(blk.get("plain_text") or ""))
    if _DECORATIVE_ORNAMENT_RE.match(cleaned):
        return True
    # Outer leather cover / flyleaf full-page `[0, 0, 1000, 1000]` scan artifact with no title/caption
    if bbox == [0, 0, 1000, 1000] and not cleaned and not has_adjacent_caption:
        if page_number <= 2 or page_number >= max(1, page_count - 1):
            return True
    bw = abs(int(bbox[2]) - int(bbox[0]))
    bh = abs(int(bbox[3]) - int(bbox[1]))
    area = bw * bh
    if not has_adjacent_caption and area < 9000 and (bh <= 55 or bw <= 55):
        if not re.search(r"\b(?:plate|map|fig\.?|figure|plan|seal|coin|inscription|portrait)\b", cleaned, re.I):
            return True
    return False


def _format_figure_placeholder(title: str, folio_label: str, page_number: int) -> str:
    low = title.lower()
    if re.search(r"\b(?:map|plan\s+of|route)\b", low):
        kind_word = "Map"
    elif re.search(r"\b(?:plate|portrait)\b", low):
        kind_word = "Plate"
    else:
        kind_word = "Illustration"

    loc = (
        f"p. {folio_label}, scan leaf {page_number}"
        if str(folio_label) != str(page_number)
        else f"scan p. {page_number}"
    )
    if title:
        return f"[{kind_word}: {title} ({loc})]"
    return f"[{kind_word} ({loc})]"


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
    global_footnotes, global_note_id_by_block_id = _assemble_global_footnotes(
        clean_blocks, cont_map, folio_by_page, spread_pairs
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
        sec_blocks = _stitch_section_horizontal_spreads(sec_blocks)

        # Suppress leaked top running headers & repeated shoulder section-code labels on continuation leaves
        sec_blocks = [
            b
            for b in sec_blocks
            if not _is_repeated_section_furniture(
                b, sec_title=str(spec["title"]), book_title=book.title, start_p=start_p
            )
        ]

        # Map margin/shoulder notes to target body block IDs
        margin_by_target = _map_margin_notes(sec_blocks, cont_map)

        nodes: list[dict[str, Any]] = []
        consumed_caption_ids: set[str] = set()
        dropped_repeated_headers = _collect_dropped_table_headers(cont_map)

        blocks_by_page: dict[int, list[dict[str, Any]]] = {}
        for b in sec_blocks:
            if b["type"] not in {"footnote", "margin_note"}:
                blocks_by_page.setdefault(int(b["page_number"]), []).append(b)

        open_paragraph: dict[str, Any] | None = None
        pending_deferred_nodes: list[dict[str, Any]] = []
        open_table: dict[str, Any] | None = None
        pending_table_caption: str | None = None
        pending_table_caption_tagged: str | None = None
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

        def _flush_table() -> None:
            nonlocal open_table, table_counter
            if open_table is not None:
                _normalize_ast_table_columns(open_table)
                _apply_ast_header_colspans(open_table)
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
                    if orphan_parts:
                        nodes.append(
                            {
                                "kind": "paragraph",
                                "block_ids": [str(r["block_id"]) for r in orphan_rows if r.get("block_id")],
                                "page_number": open_table["start_page"],
                                "end_page": open_table["end_page"],
                                "printed_folio": folio_by_page.get(
                                    open_table["start_page"], str(open_table["start_page"])
                                ),
                                "tagged_text": " — ".join(orphan_parts),
                                "margin_notes": [],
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
                nodes.append(open_table)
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

            p_blocks = blocks_by_page.get(pnum, [])
            active_p_blocks = [
                b
                for b in p_blocks
                if b["block_id"] not in consumed_caption_ids and b["block_id"] not in dropped_repeated_headers
            ]
            is_plate_leaf = _is_plate_only_leaf(active_p_blocks)
            plate_only_open_leaf = False
            if active_p_blocks:
                open_end = int(open_paragraph["end_page"]) if open_paragraph is not None else pnum - 1
                pair_dec = cont_map.get(f"{open_end:04d}_{pnum:04d}", {})
                pjoin_top = pair_dec.get("prose_join") or {}
                first_blk = active_p_blocks[0]
                intervening_clean = open_paragraph is not None and _intervening_leaves_prose_free(
                    open_end, pnum, blocks_by_page, pages_by_num
                )
                logical_adj = bool(
                    open_paragraph is not None
                    and prev_sec_page is not None
                    and int(open_paragraph["end_page"]) == prev_sec_page
                )
                joins_prev = (not is_plate_leaf) and _can_join_open_paragraph(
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
                    and _is_index_entry_continuation(nodes[-1], str(first_blk.get("plain_text") or ""))
                )
                plate_only_open_leaf = (
                    open_paragraph is not None
                    and open_paragraph.get("kind") in {"paragraph", "blockquote", "list_item"}
                    and is_plate_leaf
                    and _ends_incomplete_prose(open_paragraph["tagged_text"])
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
                    _flush_paragraph()
                    _flush_table()
                    pending_table_caption = re.sub(
                        r"\s*\n+\s*", " ", strip_footnote_callouts_plain(blk["tagged_text"]) or blk["plain_text"]
                    ).strip()
                    pending_table_caption_tagged = re.sub(r"\s*\n+\s*", " ", tagged_with_notes).strip()
                    continue

                if btype == "table_row":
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
                            "caption": pending_table_caption,
                            "caption_tagged": pending_table_caption_tagged,
                            "start_page": pnum,
                            "end_page": row_end_page,
                            "column_count": sum(int(c.get("colspan") or 1) for c in row_cells),
                            "header_rows": [],
                            "body_rows": [],
                            "margin_notes": list(attached_margins),
                        }
                        pending_table_caption = None
                        pending_table_caption_tagged = None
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
                    if role in {"header", "subheader"} and not open_table["body_rows"] and not is_body_group_divider:
                        open_table["header_rows"].append(row_obj)
                    else:
                        open_table["body_rows"].append(row_obj)
                    continue
                else:
                    _flush_table()

                if is_plate_leaf and btype != "illustration" and _is_plate_apparatus_block(blk):
                    # Defer above-plate apparatus on a plate-only leaf so the following `illustration` consumes it
                    if any(nb.get("type") == "illustration" for nb in p_blocks[b_idx + 1 :]):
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
                    if not plate_only_open_leaf:
                        _flush_paragraph()
                    if is_plate_leaf:
                        next_illus_idx = next(
                            (j for j in range(b_idx + 1, len(p_blocks)) if p_blocks[j].get("type") == "illustration"),
                            len(p_blocks),
                        )
                        adj_cap_blks = [
                            cb
                            for cb in p_blocks[:next_illus_idx]
                            if cb["block_id"] != bid
                            and cb["block_id"] not in consumed_caption_ids
                            and cb["block_id"] not in dropped_repeated_headers
                            and cb.get("type") != "illustration"
                            and _is_plate_apparatus_block(cb)
                        ]
                        adj_cap_blk = next(
                            (cb for cb in adj_cap_blks if cb.get("type") == "caption"),
                            adj_cap_blks[-1] if adj_cap_blks else None,
                        )
                    else:
                        top_cap_blk = (
                            p_blocks[b_idx - 1]
                            if (
                                b_idx > 0
                                and p_blocks[b_idx - 1]["type"] == "caption"
                                and p_blocks[b_idx - 1]["block_id"] not in consumed_caption_ids
                            )
                            else None
                        )
                        bot_cap_blk = (
                            p_blocks[b_idx + 1]
                            if (b_idx + 1 < len(p_blocks) and p_blocks[b_idx + 1]["type"] == "caption")
                            else None
                        )
                        adj_cap_blks = [cb for cb in (top_cap_blk, bot_cap_blk) if cb is not None]
                        adj_cap_blk = bot_cap_blk or top_cap_blk

                    if _is_decorative_printer_ornament(
                        blk,
                        page_number=pnum,
                        page_count=page_count,
                        has_adjacent_caption=bool(adj_cap_blks),
                    ):
                        continue

                    figure_counter += 1
                    fig_id = f"fig-{figure_counter:03d}"
                    caption_tagged: str | None = None
                    caption_plain: str | None = None
                    cap_tagged_parts: list[str] = []
                    cap_plain_parts: list[str] = []
                    if "<sup>" in str(blk.get("tagged_text") or "") or "(" in str(blk.get("tagged_text") or ""):
                        illus_linked = _attach_inline_note_refs(
                            blk,
                            footnotes_list=global_footnotes,
                            note_id_by_block_id=global_note_id_by_block_id,
                            cont_map=cont_map,
                            spread_pairs=spread_pairs,
                            occ_by_nid=occ_by_temp_nid,
                            claimed_order=section_claimed_temp_nids,
                        )
                        if "[[NOTE:" in illus_linked:
                            cap_tagged_parts.append(re.sub(r"\s*\n+\s*", " ", illus_linked).strip())
                            cap_plain_parts.append(
                                _clean_illustration_title(
                                    strip_footnote_callouts_plain(blk["tagged_text"]) or blk["plain_text"],
                                    joined_counts=cell_joined_counts,
                                    hyphen_counts=cell_hyphen_counts,
                                )
                            )
                    if adj_cap_blks:
                        for cb in adj_cap_blks:
                            consumed_caption_ids.add(cb["block_id"])
                            raw_cap_tagged = _attach_inline_note_refs(
                                cb,
                                footnotes_list=global_footnotes,
                                note_id_by_block_id=global_note_id_by_block_id,
                                cont_map=cont_map,
                                spread_pairs=spread_pairs,
                                occ_by_nid=occ_by_temp_nid,
                                claimed_order=section_claimed_temp_nids,
                            )
                            dehyp_cap_tagged = normalize_multiline_cell_tagged(
                                raw_cap_tagged,
                                cell_joined_counts,
                                cell_hyphen_counts,
                            )
                            ct_seg = re.sub(r"\s*\n+\s*", " ", dehyp_cap_tagged).strip()
                            cp_seg = _clean_illustration_title(
                                cb["plain_text"],
                                joined_counts=cell_joined_counts,
                                hyphen_counts=cell_hyphen_counts,
                            )
                            if ct_seg:
                                cap_tagged_parts.append(ct_seg)
                            if cp_seg and cp_seg.lower() not in " ".join(cap_plain_parts).lower():
                                cap_plain_parts.append(cp_seg)
                    if cap_tagged_parts:
                        caption_tagged = " — ".join(cap_tagged_parts)
                    if cap_plain_parts:
                        caption_plain = " — ".join(cap_plain_parts)

                    cleaned_illus_title = _clean_illustration_title(
                        strip_footnote_callouts_plain(str(blk.get("tagged_text") or "")) or blk["plain_text"],
                        joined_counts=cell_joined_counts,
                        hyphen_counts=cell_hyphen_counts,
                    )
                    combined_title = caption_plain or cleaned_illus_title
                    if (
                        caption_plain
                        and cleaned_illus_title
                        and cleaned_illus_title.lower() not in caption_plain.lower()
                    ):
                        if re.search(r"\b(?:plate|fig\.?|map)\b", cleaned_illus_title, re.I) and not re.search(
                            r"\b(?:plate|fig\.?|map)\b", caption_plain, re.I
                        ):
                            combined_title = f"{cleaned_illus_title} — {caption_plain}"

                    image_rel_path: str | None = None
                    if (
                        source_pdf_path
                        and figures_out_dir
                        and (blk.get("bbox") != [0, 0, 1000, 1000] or blk.get("full_bleed"))
                    ):
                        out_img = Path(figures_out_dir) / f"{fig_id}_p{pnum:04d}.webp"
                        try:
                            explicit_orient = blk.get("figure_orientation")
                            if explicit_orient:
                                eff_orient = str(explicit_orient)
                            else:
                                eff_orient = str((pages_by_num.get(pnum) or {}).get("page_orientation") or "upright")
                                if eff_orient == "upright" and adj_cap_blk is not None:
                                    fb = blk.get("bbox") or [0, 0, 1000, 1000]
                                    cb = adj_cap_blk.get("bbox") or [0, 0, 1000, 1000]
                                    cw = abs(int(cb[2]) - int(cb[0]))
                                    ch = abs(int(cb[3]) - int(cb[1]))
                                    v_overlap = min(int(cb[3]), int(fb[3])) - max(int(cb[1]), int(fb[1]))
                                    if ch > cw * 1.8 and cw <= 140 and ch >= 70 and v_overlap >= ch * 0.5:
                                        fig_cx = (int(fb[0]) + int(fb[2])) * 0.5
                                        cap_cx = (int(cb[0]) + int(cb[2])) * 0.5
                                        if cap_cx < fig_cx - 40:
                                            eff_orient = "rotated_cw_90"
                                        elif cap_cx > fig_cx + 40:
                                            eff_orient = "rotated_ccw_90"
                            fb_box = blk.get("bbox") or [0, 0, 1000, 1000]
                            is_map_or_wide = bool(
                                re.search(r"\bmap\b", combined_title or "", re.I)
                                or (abs(int(fb_box[2]) - int(fb_box[0])) > abs(int(fb_box[3]) - int(fb_box[1])) * 1.25)
                            )
                            p_rec = pages_by_num.get(pnum) or {}
                            oriented_png = (
                                resolved_run_dir / "evidence" / "renders" / f"page_{pnum:04d}.oriented.png"
                                if resolved_run_dir is not None
                                else None
                            )
                            if (
                                oriented_png is not None
                                and oriented_png.is_file()
                                and str(p_rec.get("page_orientation") or "upright") == "upright"
                            ):
                                fig_crop_src: str | Path = oriented_png
                                prerot_orient: str | None = None
                            else:
                                fig_crop_src = source_pdf_path
                                prerot_orient = resolve_page_prerotation(
                                    p_rec,
                                    run_dir=resolved_run_dir,
                                    source_pdf_path=Path(source_pdf_path),
                                )
                            crop_normalized_bbox(
                                fig_crop_src,
                                blk["bbox"],
                                out_img,
                                page_number=pnum,
                                dpi=300,
                                webp_quality=82,
                                max_dim=2600 if is_map_or_wide else 1800,
                                auto_grayscale=True,
                                transpose_orientation=eff_orient,
                                prerotated_orientation=prerot_orient,
                                allow_landscape_bbox_heuristic=False,
                            )
                            image_rel_path = f"figures/{out_img.name}"
                        except Exception:
                            image_rel_path = None

                    placeholder_label = _format_figure_placeholder(combined_title, folio_label, pnum)
                    alt_text = combined_title or f"Illustration on p. {folio_label} (scan leaf {pnum})"

                    fig_node = {
                        "kind": "figure",
                        "figure_id": fig_id,
                        "block_id": bid,
                        "page_number": pnum,
                        "printed_folio": folio_label,
                        "alt_text": alt_text,
                        "placeholder_label": placeholder_label,
                        "caption_tagged": caption_tagged,
                        "caption_plain": caption_plain,
                        "image_src": image_rel_path,
                        "bbox": blk["bbox"],
                    }
                    if plate_only_open_leaf:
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
                        and _is_index_entry_continuation(nodes[-1], idx_plain)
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
                    is_first_active = bool(active_p_blocks and active_p_blocks[0]["block_id"] == bid)
                    intervening_clean = open_paragraph is not None and _intervening_leaves_prose_free(
                        open_end_p, pnum, blocks_by_page, pages_by_num
                    )
                    logical_adj = bool(
                        open_paragraph is not None
                        and prev_sec_page is not None
                        and int(open_paragraph["end_page"]) == prev_sec_page
                    )
                    should_join = is_first_active and _can_join_open_paragraph(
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
                                and _allows_uppercase_margin_seam_join(
                                    prev_plain_check, str(blk.get("plain_text") or "")
                                )
                            )
                            or _is_syntactic_prose_continuation(
                                open_paragraph["tagged_text"], str(blk.get("plain_text") or "")
                            )
                        )
                    )
                    if same_page_margin_join and open_paragraph is not None:
                        prev_txt = open_paragraph["tagged_text"].rstrip()
                        right_txt = tagged_with_notes.lstrip()
                        if re.search(r"[-‐](?:</(?:i|b|sc|sup|sub|unclear)>)*$", prev_txt) and re.match(
                            r"^(?:<(?:i|b|sc|sup|sub|unclear)>)*[a-z\u00e0-\u024f\u1e01-\u1eff]", right_txt
                        ):
                            merged_same, did_m = merge_hyphenated_tagged_pair(prev_txt, right_txt)
                            open_paragraph["tagged_text"] = merged_same if did_m else (prev_txt + right_txt)
                        else:
                            m_close_seam = re.search(r"</(i|b|sc)>$", prev_txt, re.IGNORECASE)
                            if m_close_seam and re.match(
                                rf"^<{re.escape(m_close_seam.group(1))}>", right_txt, re.IGNORECASE
                            ):
                                open_paragraph["tagged_text"] = (
                                    prev_txt[: -len(m_close_seam.group(0))]
                                    + " "
                                    + right_txt[len(m_close_seam.group(1)) + 2 :]
                                )
                            else:
                                open_paragraph["tagged_text"] = prev_txt + " " + right_txt
                        open_paragraph["block_ids"].append(bid)
                        open_paragraph["margin_notes"].extend(attached_margins)
                    elif should_join and open_paragraph is not None:
                        emitted_page_anchors.add(pnum)
                        folio_inline = f" [[FOLIO:{pnum}:{folio_label}]] "
                        prev_txt = open_paragraph["tagged_text"].rstrip()
                        right_txt = tagged_with_notes.lstrip()
                        hyph_action = pjoin.get("hyphen_action")
                        if hyph_action == "drop_soft_hyphen":
                            drop_hyph = True
                        elif hyph_action is not None:
                            drop_hyph = False
                        else:
                            drop_hyph = False
                            boundary_sample = (
                                _hyphen_outside_close_tag(prev_txt.rsplit("\n", 1)[-1][-96:] + "\n")
                                + right_txt.split("\n", 1)[0][:96]
                            )
                            m_wrap = _TAGGED_HYPHEN_WRAP_RE.search(boundary_sample)
                            if m_wrap and m_wrap.start() < len(prev_txt.rsplit("\n", 1)[-1][-96:]) + 8:
                                left_w, _ct, _hy, _ot, right_w = m_wrap.groups()
                                if _has_adjacent_compound_hyphen(
                                    boundary_sample, m_wrap.start(), m_wrap.end()
                                ) and not _joined_form_attested(
                                    left_w, right_w, cell_joined_counts, cell_hyphen_counts
                                ):
                                    drop_hyph = False
                                elif right_w[:1].islower():
                                    verdict, _ = _judge_pair(left_w, right_w, cell_joined_counts, cell_hyphen_counts)
                                    drop_hyph = verdict == "join"
                        has_end_hyphen = bool(
                            re.search(
                                r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF](?:</(?:i|b|sc|sup|sub|unclear)>)*[-‐](?:</(?:i|b|sc|sup|sub|unclear)>)*$",
                                prev_txt,
                            )
                        )
                        starts_word = bool(
                            re.match(
                                r"^(?:<(?:i|b|sc|sup|sub|unclear)>)*[A-Za-z\u00C0-\u024F\u1E00-\u1EFF]",
                                right_txt,
                            )
                        )
                        if drop_hyph and re.search(r"[-‐](?:</(?:i|b|sc|sup|sub|unclear)>)*$", prev_txt):
                            parts_right = right_txt.split(None, 1)
                            if len(parts_right) == 2:
                                merged_word, did_m = merge_hyphenated_tagged_pair(prev_txt, parts_right[0])
                                if not did_m:
                                    merged_word = prev_txt + parts_right[0]
                                open_paragraph["tagged_text"] = merged_word + folio_inline + parts_right[1]
                            else:
                                merged_word, did_m = merge_hyphenated_tagged_pair(prev_txt, right_txt)
                                if not did_m:
                                    merged_word = prev_txt + right_txt
                                open_paragraph["tagged_text"] = merged_word + folio_inline.rstrip()
                        elif has_end_hyphen and starts_word:
                            parts_right = right_txt.split(None, 1)
                            tok_right = parts_right[0] if len(parts_right) == 2 else right_txt
                            m_close_seam = re.search(r"</(i|b|sc)>$", prev_txt, re.IGNORECASE)
                            if m_close_seam and re.match(
                                rf"^<{re.escape(m_close_seam.group(1))}>", tok_right, re.IGNORECASE
                            ):
                                merged_ret = (
                                    prev_txt[: -len(m_close_seam.group(0))]
                                    + tok_right[len(m_close_seam.group(1)) + 2 :]
                                )
                            else:
                                merged_ret = prev_txt + tok_right
                            if len(parts_right) == 2:
                                open_paragraph["tagged_text"] = merged_ret + folio_inline + parts_right[1]
                            else:
                                open_paragraph["tagged_text"] = merged_ret + folio_inline.rstrip()
                        else:
                            open_paragraph["tagged_text"] = prev_txt + folio_inline + right_txt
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

        # Finalize section footnotes & rename temporary global note IDs -> `sec-XX-fn-YYY`
        sec_footnotes, id_remap = _finalize_section_footnotes(
            sec_id=sec_id,
            global_footnotes=global_footnotes,
            section_claimed_temp_nids=section_claimed_temp_nids,
            sec_footnote_block_ids=sec_footnote_block_ids,
            claimed_global_notes=claimed_global_notes,
        )
        if id_remap:
            _rewrite_section_note_ids(nodes, sec_footnotes, id_remap)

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
        assembled_sections.append(sec_entry)

    assert emitted_fail_pages == set(all_fail_pages), (
        f"fail_closed conservation mismatch: emitted={sorted(emitted_fail_pages)} expected={all_fail_pages}"
    )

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


_TRAILING_CLOSERS_RE = re.compile(r"[\)\]\"'”’\}]+$")
_PLATE_CREDIT_OR_LOCATOR_RE = re.compile(
    r"^\s*(?:[\(\[].*[\)\]]\.?$|(?:plate|fig\.?|figure|map|plan|vol\.|p\.|page)\b)|"
    r"\b(?:(?:sc|sculp|del|pinx|lith|imp)\.|sculp\b|engraved\b|photograph\b)",
    re.IGNORECASE,
)


def _ends_sentence_stop(plain_text: str) -> bool:
    s = (plain_text or "").rstrip()
    if not s:
        return True
    if s[-1] in ".!?\"'”’":
        return True
    core = _TRAILING_CLOSERS_RE.sub("", s).rstrip()
    return not core or core[-1] in ".!?"


def _allows_uppercase_margin_seam_join(prev_plain: str, next_plain: str) -> bool:
    s = (prev_plain or "").rstrip()
    if not s or _ends_sentence_stop(s):
        return False
    last_line = (prev_plain or "").rsplit("\n", 1)[-1]
    if "\t" in last_line or re.search(r"&c\.?[:;—–\-]?\s*$", s, re.IGNORECASE):
        return False
    core = _TRAILING_CLOSERS_RE.sub("", s).rstrip()
    if not core or core[-1] in ":;—–":
        return False
    nxt = (next_plain or "").lstrip()
    if not nxt or re.match(r"^(?:\(\d+\)|\([a-zA-Z]\)|\d+\.\s)", nxt):
        return False
    return True


def _is_plate_apparatus_block(blk: dict[str, Any]) -> bool:
    btype = blk.get("type")
    if btype == "caption":
        return True
    if btype not in {"body", "heading", "imprint"}:
        return False
    if blk.get("continues_from_prev") or blk.get("continues_to_next"):
        return False
    plain = re.sub(r"\s+", " ", str(blk.get("plain_text") or "")).strip()
    if not plain or len(plain) > 120:
        return False
    return bool(_PLATE_CREDIT_OR_LOCATOR_RE.search(plain))


def _is_plate_only_leaf(p_blocks: list[dict[str, Any]]) -> bool:
    if not p_blocks or not any(b.get("type") == "illustration" for b in p_blocks):
        return False
    return all(b.get("type") == "illustration" or _is_plate_apparatus_block(b) for b in p_blocks)


def _ends_incomplete_prose(prev_tagged: str) -> bool:
    _, prev_plain, _ = parse_tagged_text(re.sub(r"\[\[(?:NOTE|FOLIO|FNFOLIO):[^\]]+\]\]", "", prev_tagged or ""))
    prev_clean = prev_plain.rstrip()
    return bool(prev_clean) and not _ends_sentence_stop(prev_clean)


def _intervening_leaves_prose_free(
    open_end: int,
    pnum: int,
    blocks_by_page: dict[int, list[dict[str, Any]]],
    pages_by_num: dict[int, dict[str, Any]],
) -> bool:
    if open_end + 1 == pnum:
        return True
    if not (1 <= pnum - open_end - 1 <= 6):
        return False
    for q in range(open_end + 1, pnum):
        if pages_by_num.get(q, {}).get("status") == "fail_closed":
            return False
        q_blocks = [
            b
            for b in blocks_by_page.get(q, [])
            if b.get("type")
            not in {"header", "footer", "page_number", "running_header", "folio", "scanner_residue", "noise"}
        ]
        if not q_blocks:
            continue
        if _is_plate_only_leaf(q_blocks):
            continue
        if any(b.get("type") not in {"illustration", "caption"} for b in q_blocks):
            return False
    return True


def _is_index_entry_continuation(prev_node: dict[str, Any], next_plain: str) -> bool:
    next_s = (next_plain or "").lstrip()
    prev_lines = [ln.strip() for ln in str(prev_node.get("plain_text") or "").splitlines() if ln.strip()]
    if not next_s or not prev_lines:
        return False
    if next_s[0] in {"—", "–"}:
        return True
    prev_last = prev_lines[-1]
    prev_ends_complete = prev_last.endswith(".") and not re.search(
        r"\b(?:pp?|vol|vols|ff|seq|cf|q\.v|n|no|nos|st|dr|mr|mrs|sir|capt|col|gen|rev|hon|etc|ib|ibid|id|op|cit)\.$",
        prev_last,
        re.I,
    )
    if prev_ends_complete:
        return False
    return bool(
        next_s[0].islower()
        or next_s[0] in "(,;–—"
        or re.match(r"^(?:\d{1,4}|[ivxlcdm]{1,6})(?:\s*[,;.:–—-]|\s*$)", next_s)
    )


def _can_join_open_paragraph(
    open_paragraph: dict[str, Any] | None,
    next_blk: dict[str, Any],
    pjoin: dict[str, Any],
    pnum: int,
    *,
    intervening_clean: bool = True,
    logical_adjacent: bool = False,
) -> bool:
    """Single source of truth for cross-page paragraph/blockquote stitching (shared by `page_anchor` suppression
    and `should_join` so a `[p. N]` folio turn is NEVER dropped at a paragraph/blockquote boundary).
    """
    if open_paragraph is None:
        return False
    open_end = int(open_paragraph.get("end_page") or -1)
    if not (
        logical_adjacent or open_end == pnum - 1 or (open_end < pnum and open_end >= pnum - 7 and intervening_clean)
    ):
        return False
    if open_paragraph.get("kind") not in {"paragraph", "blockquote", "list_item"}:
        return False
    btype = next_blk.get("type")
    if btype not in {"body", "blockquote"}:
        return False
    bid = next_blk.get("block_id")
    explicit_join = (
        pjoin.get("verdict") == "join_same_paragraph" and pjoin.get("right_block_id") in {None, bid}
    ) or bool(next_blk.get("continues_from_prev"))
    kind_compatible = (
        open_paragraph["kind"] == ("blockquote" if btype == "blockquote" else "paragraph")
        or open_paragraph["kind"] == "blockquote"
        or (open_paragraph["kind"] == "list_item" and btype == "body")
        or explicit_join
    )
    if not kind_compatible:
        return False
    if open_end < pnum - 1 and not logical_adjacent and not _ends_incomplete_prose(open_paragraph["tagged_text"]):
        return False
    if explicit_join:
        return True
    if logical_adjacent and open_end != pnum - 1:
        return bool(pjoin.get("verdict") != "keep_separate" and _ends_incomplete_prose(open_paragraph["tagged_text"]))
    return bool(
        pjoin.get("verdict") != "keep_separate"
        and _is_syntactic_prose_continuation(open_paragraph["tagged_text"], str(next_blk.get("plain_text") or ""))
    )


def _is_syntactic_prose_continuation(prev_tagged: str, next_plain: str) -> bool:
    """Return True when `prev_tagged` ends mid-sentence without terminal punctuation and `next_plain` begins lowercase."""
    _, prev_plain, _ = parse_tagged_text(re.sub(r"\[\[NOTE:[^\]]+\]\]", "", prev_tagged or ""))
    prev_clean = prev_plain.rstrip()
    next_clean = (next_plain or "").lstrip()
    if not prev_clean or not next_clean:
        return False
    return (
        not _ends_sentence_stop(prev_clean)
        and next_clean[0].islower()
        and not re.match(r"^[a-z]\s*[=+\-×÷]", next_clean)
    )


def _is_repeated_section_furniture(
    blk: dict[str, Any],
    *,
    sec_title: str,
    book_title: str,
    start_p: int,
) -> bool:
    """Suppress repeated outer-margin shoulder section codes (e.g. `CHAPTER I.` or `CHAPTER I. ~~~` on quarto leaves)
    and leaked top-of-page running headers (`bbox[1] <= 95`) on continuation leaves (`page_number > start_p`).
    """
    pnum = int(blk["page_number"])
    if pnum == start_p:
        return False
    btype = blk.get("type")
    raw_txt = str(blk.get("plain_text") or "").replace("\n", " ").strip()
    raw_txt = re.sub(r"[\s~—–\-_*·•]+$", "", raw_txt).strip()
    if not raw_txt:
        return False

    if btype in {"heading", "margin_note"} and _BARE_SECTION_HEAD_RE.match(raw_txt):
        norm_blk = re.sub(r"[^A-Z0-9]+", " ", raw_txt.upper()).strip()
        norm_sec = re.sub(r"[^A-Z0-9]+", " ", sec_title.upper()).strip()
        if norm_blk and (norm_sec == norm_blk or norm_sec.startswith(norm_blk + " ")):
            return True

    bbox = blk.get("bbox") or [0, 0, 1000, 1000]
    # Split outer/inner running-header shoulder fragments (`CHAP.` on verso top-right, Roman `IV` on recto top-left)
    if (
        btype in {"heading", "margin_note"}
        and bbox != [0, 0, 1000, 1000]
        and int(bbox[1]) <= 85
        and int(bbox[3]) <= 105
        and (int(bbox[2]) <= 190 or int(bbox[0]) >= 800)
    ):
        clean_tok = raw_txt.strip(" .,:;—–-()[]")
        if clean_tok.upper() in {
            "CHAP",
            "CHAPTER",
            "CH",
            "SECT",
            "SECTION",
            "SEC",
            "BK",
            "BOOK",
            "PT",
            "PART",
            "VOL",
            "APP",
            "APPENDIX",
        }:
            return True
        r_val = roman_to_int(clean_tok)
        if r_val is not None and 1 <= r_val <= 35:
            return True

    if btype in {"body", "heading"} and bbox != [0, 0, 1000, 1000] and int(bbox[1]) <= 95 and len(raw_txt) <= 70:
        if raw_txt.isupper() or raw_txt.rstrip(".").isupper():
            norm_blk = re.sub(r"[^A-Z0-9]+", " ", raw_txt.upper()).strip()
            norm_book = re.sub(r"[^A-Z0-9]+", " ", book_title.upper()).strip()
            norm_sec = re.sub(r"[^A-Z0-9]+", " ", sec_title.upper()).strip()
            if len(norm_blk) >= 5 and (norm_blk in norm_book or norm_blk in norm_sec):
                return True
    return False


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
            idx_by_bid = {str(b["block_id"]): i for i, b in enumerate(clean_blocks)}
            resolved_manual: list[dict[str, Any]] = []
            for s in sections:
                spec_copy = dict(s)
                raw_segs = spec_copy.get("segments") or []
                if raw_segs:
                    blk_segs: list[tuple[int, int]] = []
                    for seg in raw_segs:
                        seg_sb = seg.get("start_block_id")
                        seg_eb = seg.get("end_block_id")
                        if seg_sb and str(seg_sb) in idx_by_bid:
                            si = idx_by_bid[str(seg_sb)]
                        else:
                            seg_sp = int(seg["start_page"])
                            si = next(
                                (i for i, b in enumerate(clean_blocks) if int(b["page_number"]) >= seg_sp),
                                len(clean_blocks),
                            )
                        if seg_eb and str(seg_eb) in idx_by_bid:
                            ei = idx_by_bid[str(seg_eb)] + 1
                        else:
                            end_seg_p = int(seg["end_page"])
                            last_seg_i = max(
                                (i for i, b in enumerate(clean_blocks) if int(b["page_number"]) <= end_seg_p),
                                default=len(clean_blocks) - 1,
                            )
                            ei = last_seg_i + 1
                        if ei > si:
                            blk_segs.append((si, ei))
                    if blk_segs:
                        spec_copy["block_segments"] = blk_segs
                        spec_copy["start_block_idx"] = blk_segs[0][0]
                        spec_copy["end_block_idx"] = blk_segs[-1][1]
                else:
                    s_bid = spec_copy.get("start_block_id")
                    e_bid = spec_copy.get("end_block_id")
                    if s_bid and str(s_bid) in idx_by_bid:
                        spec_copy["start_block_idx"] = idx_by_bid[str(s_bid)]
                    if e_bid and str(e_bid) in idx_by_bid:
                        spec_copy["end_block_idx"] = idx_by_bid[str(e_bid)] + 1
                    elif "start_block_idx" in spec_copy and "end_block_idx" not in spec_copy:
                        end_p = int(spec_copy["end_page"])
                        last_i = max(
                            (i for i, b in enumerate(clean_blocks) if int(b["page_number"]) <= end_p),
                            default=len(clean_blocks) - 1,
                        )
                        spec_copy["end_block_idx"] = last_i + 1
                resolved_manual.append(spec_copy)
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
                if _BARE_SECTION_HEAD_RE.match(title):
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
            if kind == "backmatter" and norm_upper.startswith("INDEX"):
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


def _interpolate_missing_arabic_folio_page(
    target_fol: int,
    pages_for_folio: dict[str, list[int]],
    max_toc_page: int,
    page_count: int,
) -> list[int]:
    """Infer physical leaf when a chapter-opening page omits its printed folio (`p.23` before `fol=2` at `p.24`)
    or a single folio digit was misprinted (`136`, `157`, `138` -> `137` at `p.171`).
    """
    estimates: list[int] = []
    for delta in (-1, 1, -2, 2):
        n_key = str(target_fol + delta)
        for p_neighbor in pages_for_folio.get(n_key, []):
            if p_neighbor > max_toc_page:
                est = p_neighbor - delta
                if max_toc_page < est <= page_count and est not in estimates:
                    estimates.append(est)
    return sorted(estimates)


def _resolve_toc_anchored_specs(
    clean_blocks: list[dict[str, Any]],
    folio_by_page: dict[int, str],
    page_count: int,
) -> list[dict[str, Any]] | None:
    """When the volume prints a sequential frontmatter `CONTENTS` table (`toc_entry` blocks), anchor section
    starts deterministically to major structural landmarks without slicing analytic topic indexes into fragments.
    """
    max_front_toc_page = max(35, int(page_count * 0.25))
    toc_blocks = [
        (i, b)
        for i, b in enumerate(clean_blocks)
        if b.get("type") == "toc_entry" and int(b["page_number"]) <= max_front_toc_page
    ]
    if len(toc_blocks) < 2:
        return None

    # Map normalized folio -> sorted candidate PDF page numbers (after the TOC leaves!)
    max_toc_page = max(int(b["page_number"]) for _, b in toc_blocks)
    pages_for_folio: dict[str, list[int]] = {}
    for pnum, fol in sorted(folio_by_page.items()):
        key = fol.strip().lower()
        pages_for_folio.setdefault(key, []).append(pnum)

    interleaved_head_re = re.compile(
        r"^\s*(?:APPENDIX|CHAPTER|PART|BOOK|LECTURE)\s+[A-Z0-9IVXLCDM]+\.?$",
        re.IGNORECASE,
    )
    illus_toc_group_re = re.compile(
        r"^\s*(?:LIST\s+OF\s+)?(?:MAPS|ILLUSTRATIONS|PLATES|FIGURES|DIAGRAMS|PLANS)\.?$",
        re.IGNORECASE,
    )
    appendices_group_re = re.compile(r"^\s*APPENDICES\.?$", re.IGNORECASE)

    # Pre-scan TOC range to track active TOC group headings (`APPENDICES`, `MAPS`, `ILLUSTRATIONS`, etc.)
    first_raw_toc_idx = toc_blocks[0][0]
    last_raw_toc_idx = toc_blocks[-1][0]
    active_group_by_tb_idx: dict[int, str] = {}
    cur_group = ""
    for scan_i in range(first_raw_toc_idx, last_raw_toc_idx + 1):
        sb = clean_blocks[scan_i]
        if sb.get("type") == "heading":
            sht = sb["plain_text"].replace("\n", " ").strip()
            if illus_toc_group_re.match(sht):
                cur_group = "ILLUSTRATIONS"
            elif appendices_group_re.match(sht):
                cur_group = "APPENDICES"
            elif interleaved_head_re.match(sht) or CHAPTER_HEAD_RE.match(sht):
                cur_group = ""
        elif sb.get("type") == "toc_entry":
            s_plain = str(sb.get("plain_text") or "").strip()
            if re.match(r"^\s*INDEX\b", s_plain, re.IGNORECASE):
                cur_group = ""
            active_group_by_tb_idx[scan_i] = cur_group

    parsed_entries: list[tuple[int, str, int]] = []
    raw_arabic_seq: list[int] = []
    last_prefix_word: str | None = None
    last_non_ditto_title: str | None = None
    saw_roman_sub1 = False
    for tb_idx, tb in toc_blocks:
        if active_group_by_tb_idx.get(tb_idx) == "ILLUSTRATIONS":
            continue
        raw = str(tb.get("plain_text") or "").replace("\n", " ").strip()
        if "|" in raw:
            left, right = raw.rsplit("|", 1)
        else:
            m_tail = re.match(
                r"^(.+?)\s+([ivxlcdm]+|\d+(?:\s*(?:—|–|--|-)\s*\d+)?)\.?\s*$",
                raw,
                re.IGNORECASE,
            )
            if not m_tail:
                continue
            left, right = m_tail.group(1), m_tail.group(2)

        t_title = re.sub(r"\s+(?:pages?|pp?\.?)\s*$", "", left.strip(), flags=re.IGNORECASE)
        t_title = re.sub(r"(?:[\s.…·]+|(?:\s+[-–—‐])+)+$", "", t_title).rstrip(",").strip()
        f_key = re.sub(r"^(?:pages?|pp?\.?)\s+", "", right.strip(), flags=re.IGNORECASE).rstrip(".").lower()
        if not t_title or not f_key or t_title.upper() in {"PAGE", "PAGES"}:
            continue
        # Reject running analytic syllabus paragraphs (`... 52—reasons, 52—... 61.`) disguised as `toc_entry`
        if len(t_title) > 320 or len(re.findall(r",\s*\d+\s*(?:—|–|-|\b)", t_title)) >= 2:
            continue
        m_r1 = re.match(r"^\s*([IVXLCDM]{1,6})\.\s+1\.\s+(.+)$", t_title)
        if m_r1:
            t_title = f"{m_r1.group(1)}. {m_r1.group(2).strip()}"
            saw_roman_sub1 = True
        # Pair interleaved TOC headings (`heading: CHAPTER I.` directly above `toc_entry: From Madras... | 1`,
        # skipping column-label blocks such as `PAGE`)
        for look_back in range(tb_idx - 1, max(-1, tb_idx - 4), -1):
            prev_blk = clean_blocks[look_back]
            if int(prev_blk["page_number"]) != int(tb["page_number"]):
                break
            prev_plain_up = str(prev_blk.get("plain_text") or "").replace("\n", " ").strip().upper().rstrip(".")
            if prev_blk.get("type") == "toc_entry" and prev_plain_up in {"PAGE", "PAGES", "TO FACE PAGE"}:
                continue
            if prev_blk.get("type") == "heading":
                prev_ht = prev_blk["plain_text"].replace("\n", " ").strip()
                if interleaved_head_re.match(prev_ht) and not _SECTION_CODE_RE.match(t_title):
                    m_prev_ch = re.match(
                        r"^\s*(?:CHAPTER|PART|BOOK|LECTURE)\s+([A-Z0-9IVXLCDM]+)\.?$", prev_ht, re.IGNORECASE
                    )
                    if m_prev_ch:
                        dup_num_re = re.compile(
                            rf"^\s*{re.escape(m_prev_ch.group(1))}\s*[.—–\-:]+\s*(.+)$",
                            re.IGNORECASE,
                        )
                        m_dup_toc = dup_num_re.match(t_title)
                        if m_dup_toc:
                            t_title = f"{prev_ht.rstrip('.')}: {m_dup_toc.group(1).strip()}"
                        elif not re.match(r"^\s*[IVXLCDM]+\.?\s*[—–\-]+", t_title):
                            t_title = f"{prev_ht.rstrip('.')}: {t_title}"
                    elif not re.match(r"^\s*[IVXLCDM]+\.?\s*[—–\-]+", t_title):
                        t_title = f"{prev_ht.rstrip('.')}: {t_title}"
            break
        if active_group_by_tb_idx.get(tb_idx) == "APPENDICES" and not _SECTION_CODE_RE.match(t_title):
            m_app_letter = re.match(r"^([A-Z0-9IVX]+)\.\s+(.+)$", t_title)
            if m_app_letter:
                t_title = f"APPENDIX {m_app_letter.group(1)}: {m_app_letter.group(2).strip()}"
        # Reject alphabetical index multi-page comma lists (`82, 155`)
        if "," in f_key:
            continue
        m_span = re.match(r"^(\d+)\s*(?:—|–|--|-)\s*(\d+)$", f_key)
        if m_span:
            s_num, e_num = int(m_span.group(1)), int(m_span.group(2))
            if e_num < s_num:
                continue
            f_key = str(s_num)
        elif "-" in f_key or "–" in f_key or "—" in f_key:
            continue
        if f_key.isdigit():
            raw_arabic_seq.append(int(f_key))

        m_ditto = _TOC_DITTO_RE.match(t_title)
        ditto_rest = m_ditto.group(1).strip() if m_ditto else ""
        if m_ditto and last_prefix_word and re.match(r"^(?:[A-Z]|\d+|[IVXLCDM]+)\.", ditto_rest):
            t_title = f"{last_prefix_word} {ditto_rest}"
        elif m_ditto and last_non_ditto_title:
            base_prev = re.sub(r"\s*\(\d+\)\s*$", "", last_non_ditto_title).strip()
            t_title = f"{base_prev} {ditto_rest}"
        else:
            last_non_ditto_title = t_title
            m_pref = re.match(r"^([A-Za-z]{4,})\b", t_title, re.IGNORECASE)
            if m_pref and m_pref.group(1).upper() in {"APPENDIX", "CHAPTER", "LETTER", "PART", "BOOK", "LECTURE"}:
                last_prefix_word = m_pref.group(1) if m_pref.group(1).istitle() else m_pref.group(1).upper()
            elif _NUMBERED_CHAPTER_TOC_RE.match(t_title):
                last_prefix_word = None

        cand_pages = [p for p in pages_for_folio.get(f_key, []) if p > max_toc_page]
        interp_pages = (
            _interpolate_missing_arabic_folio_page(int(f_key), pages_for_folio, max_toc_page, page_count)
            if f_key.isdigit()
            else []
        )
        if not cand_pages and interp_pages:
            cand_pages = interp_pages
        if not cand_pages:
            cand_pages = pages_for_folio.get(f_key, [])
        if not cand_pages:
            continue
        prev_p = parsed_entries[-1][2] if parsed_entries else 1
        chosen_p = next((p for p in cand_pages if p >= prev_p), cand_pages[-1])
        pool_cands = sorted({p for p in (cand_pages + interp_pages) if p >= prev_p and p > max_toc_page})
        if len(pool_cands) > 1:
            t_words = {w for w in re.sub(r"[^a-z0-9 ]+", " ", t_title.lower()).split() if len(w) >= 4}
            if t_words:
                first_heads = " ".join(
                    str(cb.get("plain_text") or "")
                    for cb in clean_blocks
                    if int(cb["page_number"]) == chosen_p and cb.get("type") == "heading"
                ).lower()
                first_words = {w for w in re.sub(r"[^a-z0-9 ]+", " ", first_heads).split() if len(w) >= 4}
                if first_heads.strip() and len(t_words & first_words) == 0:
                    best_ov = 0
                    best_cp: int | None = None
                    for cp in pool_cands:
                        cp_heads = " ".join(
                            str(cb.get("plain_text") or "")
                            for cb in clean_blocks
                            if int(cb["page_number"]) == cp and cb.get("type") == "heading"
                        ).lower()
                        cp_words = {w for w in re.sub(r"[^a-z0-9 ]+", " ", cp_heads).split() if len(w) >= 4}
                        ov = len(t_words & cp_words)
                        if ov > best_ov:
                            best_ov = ov
                            best_cp = cp
                    if best_cp is not None and best_ov >= min(2, len(t_words)):
                        chosen_p = best_cp
        parsed_entries.append((tb_idx, t_title, chosen_p))

    if len(parsed_entries) < 2:
        return None

    # Alphabetical Subject Index detector (e.g. Thorburn's `INDEX TO CONTENTS` jumping 97 -> 93 -> 76 -> 18 -> 5)
    if len(raw_arabic_seq) >= 4:
        backward_jumps = sum(1 for a, b in zip(raw_arabic_seq, raw_arabic_seq[1:]) if b < a)
        if backward_jumps >= max(2, int((len(raw_arabic_seq) - 1) * 0.25)):
            return None

    first_toc_idx = toc_blocks[0][0]
    last_toc_idx = toc_blocks[-1][0]
    contents_start_idx = first_toc_idx
    first_toc_p = int(clean_blocks[first_toc_idx]["page_number"])
    for lookback_idx in range(first_toc_idx - 1, max(-1, first_toc_idx - 12), -1):
        if int(clean_blocks[lookback_idx]["page_number"]) < first_toc_p - 1:
            break
        if clean_blocks[lookback_idx].get("type") == "heading":
            if "CONTENT" in clean_blocks[lookback_idx]["plain_text"].upper():
                contents_start_idx = lookback_idx
                break

    # Detect grouped analytic TOCs (e.g. Naoroji: Part `heading`s inside CONTENTS above dozens of running sub-topics)
    toc_group_headings: list[tuple[int, str]] = []
    for idx_h in range(contents_start_idx, last_toc_idx):
        if idx_h == contents_start_idx and "CONTENT" in clean_blocks[idx_h]["plain_text"].upper():
            continue
        bh = clean_blocks[idx_h]
        if bh.get("type") == "heading" and int(bh.get("heading_level") or 2) <= 2:
            ht = bh["plain_text"].replace("\n", " ").strip()
            if ht and ht.upper().rstrip(".") not in {"CONTENTS", "TABLE OF CONTENTS", "PAGE", "PAGES"}:
                toc_group_headings.append((idx_h, ht))

    # Filter numbered analytic chapter sub-sections (`1. The Country`, `2. The Numbers...`) when explicit
    # top-level `CHAPTER` / `BOOK` / `PART` / `LECTURE` or Roman-numbered TOC entries precede them
    roman_chap_entries = [
        entry
        for entry in parsed_entries
        if re.match(r"^\s*(?:[IVXLCDM]{1,6}\.(?:[—–\-]+\s*|\s+)|[IVX]{2,5}\s+)[A-Za-z\"'“]", entry[1], re.IGNORECASE)
    ]
    explicit_chap_pages = {
        tp
        for _, t, tp in parsed_entries
        if re.match(r"^\s*(?:CHAPTER|BOOK|PART|LECTURE)\b", t, re.IGNORECASE)
        or (len(roman_chap_entries) >= 4 and (None, t, tp) in [(None, r[1], r[2]) for r in roman_chap_entries])
    }
    has_analytic_numbered_subs = len(explicit_chap_pages) >= 2 and (
        saw_roman_sub1 or any(re.match(r"^\s*1\.\s+", t) for _, t, _ in parsed_entries)
    )
    if has_analytic_numbered_subs:
        parsed_entries = [entry for entry in parsed_entries if not re.match(r"^\s*\d+\.\s+", entry[1])]

    # If Roman-numbered chapters (e.g. `I.`, `II.`, ..., `XV.`) coexist with dense unnumbered sub-topic bullets
    # (e.g. Lajpat Rai's 150+ sub-topics inside 15 Roman chapters), strip the unnumbered sub-topics cleanly.
    roman_after = [
        entry
        for entry in parsed_entries
        if re.match(r"^\s*(?:[IVXLCDM]{1,6}\.(?:[—–\-]+\s*|\s+)|[IVX]{2,5}\s+)[A-Za-z\"'“]", entry[1], re.IGNORECASE)
    ]
    if len(roman_after) >= 8 and len(parsed_entries) >= len(roman_after) * 2:
        parsed_entries = [
            entry
            for entry in parsed_entries
            if _NUMBERED_CHAPTER_TOC_RE.match(entry[1]) or CHAPTER_HEAD_RE.match(entry[1])
        ]

    non_landmark_ratio = sum(
        1 for _, t, _ in parsed_entries if not (CHAPTER_HEAD_RE.match(t) or _NUMBERED_CHAPTER_TOC_RE.match(t))
    ) / max(1, len(parsed_entries))
    entry_gaps = sorted(b - a for (_, _, a), (_, _, b) in zip(parsed_entries, parsed_entries[1:]) if b >= a)
    median_gap = entry_gaps[len(entry_gaps) // 2] if entry_gaps else 999
    effective_entries: list[tuple[str, int]] = []
    if len(toc_group_headings) >= 2 and len(parsed_entries) >= 25 and non_landmark_ratio >= 0.70 and median_gap <= 2:
        for gh_idx, gh_raw in toc_group_headings:
            m_gh_p = re.match(r"^(.+?)[,\s]+(\d+)\.?\s*$", gh_raw)
            if m_gh_p:
                gh_title = m_gh_p.group(1).strip()
                gh_fkey = m_gh_p.group(2)
                cands = [p for p in pages_for_folio.get(gh_fkey, []) if p > max_toc_page]
                gh_target_p = cands[0] if cands else None
            else:
                gh_title = gh_raw.rstrip(".")
                gh_target_p = None
            if gh_target_p is None:
                sub_after = next((tp for ti, _, tp in parsed_entries if ti > gh_idx), None)
                if sub_after is None:
                    continue
                gh_target_p = sub_after
            effective_entries.append((gh_title, gh_target_p))
    else:
        effective_entries = [(t, tp) for _, t, tp in parsed_entries]

    starts: list[tuple[int, int, str, str]] = []
    # Preserve explicit `PREFACE`, `INTRODUCTION`, `PRELIMINARY REMARKS`, `MEMOIR`, or `BIOGRAPHICAL SKETCH`
    # sections appearing BEFORE `CONTENTS` (e.g. Buchanan pp. 11–18, Rammohun Preliminary Remarks)
    seen_pre_toc_kinds: set[str] = set()
    for pre_idx in range(0, contents_start_idx):
        pre_blk = clean_blocks[pre_idx]
        if pre_blk.get("type") == "heading":
            pre_txt = pre_blk["plain_text"].replace("\n", " ").strip()
            m_pre = re.match(
                r"^\s*(PREFACE|INTRODUCTION|PRELIMINARY\s+REMARKS|MEMOIR|BIOGRAPHICAL\s+SKETCH)\b",
                pre_txt,
                re.IGNORECASE,
            )
            if m_pre:
                kw = re.sub(r"\s+", " ", m_pre.group(1).upper())
                if kw not in seen_pre_toc_kinds:
                    seen_pre_toc_kinds.add(kw)
                    pre_p = int(pre_blk["page_number"])
                    starts.append((pre_idx, pre_p, _infer_section_kind(pre_txt, pre_p), pre_txt.rstrip(".")[:130]))

    starts.append((contents_start_idx, int(clean_blocks[contents_start_idx]["page_number"]), "frontmatter", "CONTENTS"))

    cursor_idx = last_toc_idx + 1
    # Preserve any explicit frontmatter `PREFACE`, `INTRODUCTION`, `PRELIMINARY REMARKS`, `MEMOIR`, or
    # `BIOGRAPHICAL SKETCH` positioned between `CONTENTS` and the first TOC target
    first_target_p = effective_entries[0][1] if effective_entries else page_count
    for fm_idx in range(cursor_idx, len(clean_blocks)):
        fm_blk = clean_blocks[fm_idx]
        fm_p = int(fm_blk["page_number"])
        if fm_p >= first_target_p - 1:
            break
        if fm_blk.get("type") == "heading":
            fm_txt = fm_blk["plain_text"].replace("\n", " ").strip()
            if re.match(
                r"^\s*(?:PREFACE|INTRODUCTION|PRELIMINARY\s+REMARKS|MEMOIR|BIOGRAPHICAL\s+SKETCH)\b",
                fm_txt,
                re.IGNORECASE,
            ):
                starts.append((fm_idx, fm_p, _infer_section_kind(fm_txt, fm_p), fm_txt.rstrip(".")[:130]))
                cursor_idx = fm_idx + 1
                break

    pages_with_heading_or_caption = {
        int(b["page_number"]) for b in clean_blocks if b.get("type") in {"heading", "table_caption"}
    }

    for toc_title, target_p in effective_entries:
        if target_p <= max_toc_page:
            continue
        best_match: tuple[float, int] | None = None
        m_sec_code = _SECTION_CODE_RE.match(toc_title)
        expected_sec_pair = (m_sec_code.group(1).upper(), m_sec_code.group(2).upper()) if m_sec_code else None

        for b_idx in range(cursor_idx, len(clean_blocks)):
            blk = clean_blocks[b_idx]
            bp = int(blk["page_number"])
            if bp < target_p - 1:
                continue
            if bp > target_p + 2:
                break
            btype_cand = blk.get("type")
            if btype_cand not in {"heading", "table_caption"}:
                if btype_cand != "margin_note" or bp in pages_with_heading_or_caption:
                    continue
                m_cand = str(blk.get("plain_text") or "").replace("\n", " ").strip()
                m_words = m_cand.split()
                if not (2 <= len(m_words) <= 12 and m_cand[:1].isupper() and not m_cand.endswith(".")):
                    continue
            htxt = blk["plain_text"].replace("\n", " ").strip()
            if not htxt or NON_SECTION_SALUTATION_RE.match(htxt):
                continue

            if expected_sec_pair is not None:
                m_hsec = _SECTION_CODE_RE.match(htxt)
                if m_hsec and (m_hsec.group(1).upper(), m_hsec.group(2).upper()) == expected_sec_pair:
                    score = 2.0 - 0.1 * abs(bp - target_p)
                elif expected_sec_pair[0] == "APPENDIX":
                    continue
                else:
                    stripped_toc = _SECTION_CODE_RE.sub("", toc_title).lstrip(":.- ")
                    norm_toc = re.sub(r"[^a-z0-9 ]+", " ", stripped_toc.lower()).split()
                    norm_h = re.sub(r"[^a-z0-9 ]+", " ", htxt.lower()).split()
                    if not norm_toc or not norm_h:
                        continue
                    sim = difflib.SequenceMatcher(None, " ".join(norm_toc[:8]), " ".join(norm_h[:8])).ratio()
                    overlap = len(set(norm_toc) & set(norm_h)) / max(1, min(len(set(norm_toc)), len(set(norm_h))))
                    score = max(sim, overlap) - 0.08 * abs(bp - target_p)
            else:
                norm_toc = re.sub(r"[^a-z0-9 ]+", " ", toc_title.lower()).split()
                norm_h = re.sub(r"[^a-z0-9 ]+", " ", htxt.lower()).split()
                sim = difflib.SequenceMatcher(None, " ".join(norm_toc[:8]), " ".join(norm_h[:8])).ratio()
                overlap = len(set(norm_toc) & set(norm_h)) / max(1, min(len(set(norm_toc)), len(set(norm_h))))
                score = max(sim, overlap) - 0.08 * abs(bp - target_p)
                if score >= 0.55 and b_idx > cursor_idx:
                    prev_b = clean_blocks[b_idx - 1]
                    if prev_b.get("type") == "heading" and int(prev_b["page_number"]) == bp and b_idx - 1 >= cursor_idx:
                        if not _APPENDIX_CODE_RE.match(prev_b["plain_text"]):
                            b_idx = b_idx - 1

            if score >= 0.52 and (best_match is None or score > best_match[0]):
                best_match = (score, b_idx)
                if score >= 1.8:
                    break

        if best_match is not None:
            chosen_idx = best_match[1]
        else:
            # Look around [target_p - 3, target_p + 3] for an exact section sub-number heading (`(2)` -> `2`)
            # or high-confidence shifted heading when the printed TOC folio is off by up to 3 pages.
            lookaround_idx: int | None = None
            m_paren_num = re.search(r"\((\d+)\)\s*$", toc_title)
            if m_paren_num:
                sub_num = m_paren_num.group(1)
                exact_forms = {sub_num, f"({sub_num})", f"{sub_num}."}
                best_dist = 999
                for r_idx in range(cursor_idx, len(clean_blocks)):
                    rb = clean_blocks[r_idx]
                    rp = int(rb["page_number"])
                    if rp < target_p - 3:
                        continue
                    if rp > target_p + 3:
                        break
                    if rb.get("type") != "heading":
                        continue
                    r_ht = str(rb.get("plain_text") or "").replace("\n", " ").strip()
                    if r_ht in exact_forms:
                        dist = abs(rp - target_p)
                        if dist < best_dist:
                            best_dist = dist
                            lookaround_idx = r_idx
            else:
                norm_toc = re.sub(r"[^a-z0-9 ]+", " ", toc_title.lower()).split()
                if len(norm_toc) >= 2:
                    best_la_score = 0.0
                    for r_idx in range(cursor_idx, len(clean_blocks)):
                        rb = clean_blocks[r_idx]
                        rp = int(rb["page_number"])
                        if rp < target_p - 3:
                            continue
                        if rp > target_p + 3:
                            break
                        if rb.get("type") != "heading":
                            continue
                        r_ht = str(rb.get("plain_text") or "").replace("\n", " ").strip()
                        if not r_ht or NON_SECTION_SALUTATION_RE.match(r_ht):
                            continue
                        norm_rh = re.sub(r"[^a-z0-9 ]+", " ", r_ht.lower()).split()
                        if not norm_rh:
                            continue
                        sim = difflib.SequenceMatcher(None, " ".join(norm_toc[:8]), " ".join(norm_rh[:8])).ratio()
                        overlap = len(set(norm_toc) & set(norm_rh)) / max(1, min(len(set(norm_toc)), len(set(norm_rh))))
                        la_score = max(sim, overlap) - 0.04 * abs(rp - target_p)
                        if la_score >= 0.72 and la_score > best_la_score:
                            best_la_score = la_score
                            lookaround_idx = r_idx

            if lookaround_idx is not None:
                chosen_idx = lookaround_idx
            else:
                fallback_idx = next(
                    (
                        i
                        for i in range(cursor_idx, len(clean_blocks))
                        if int(clean_blocks[i]["page_number"]) >= target_p
                    ),
                    None,
                )
                if fallback_idx is None:
                    continue
                fb_page = int(clean_blocks[fallback_idx]["page_number"])
                if (
                    clean_blocks[fallback_idx].get("type") == "body"
                    and fallback_idx > 0
                    and _is_syntactic_prose_continuation(
                        clean_blocks[fallback_idx - 1].get("tagged_text") or "",
                        clean_blocks[fallback_idx].get("plain_text") or "",
                    )
                ):
                    adv_idx = fallback_idx + 1
                    while adv_idx < len(clean_blocks) and int(clean_blocks[adv_idx]["page_number"]) == fb_page:
                        adv_b = clean_blocks[adv_idx]
                        if adv_b.get("type") != "body" or not _is_syntactic_prose_continuation(
                            clean_blocks[adv_idx - 1].get("tagged_text") or "",
                            adv_b.get("plain_text") or "",
                        ):
                            fallback_idx = adv_idx
                            break
                        adv_idx += 1
                chosen_idx = fallback_idx

        actual_p = int(clean_blocks[chosen_idx]["page_number"])
        display_title = _clean_toc_display_title(toc_title)
        if clean_blocks[chosen_idx].get("type") == "heading":
            chosen_htxt = clean_blocks[chosen_idx]["plain_text"].replace("\n", " ").strip()
            m_ch = re.match(
                r"^\s*(?:CHAPTER|PART|BOOK|LECTURE)\s+([A-Z0-9IVXLCDM]+)\.?$",
                chosen_htxt,
                re.IGNORECASE,
            )
            if (
                m_ch
                and chosen_htxt.rstrip(".").upper() not in display_title.upper()
                and not re.match(r"^\s*CHAP(?:TER)?\.?\s+[A-Z0-9IVXLCDM]+\b", display_title, re.IGNORECASE)
                and not re.match(r"^\s*[IVXLCDM]+\.?\s*[—–\-]+", display_title)
            ):
                m_dup_disp = re.match(
                    rf"^\s*{re.escape(m_ch.group(1))}\s*[.—–\-:]+\s*(.+)$",
                    display_title,
                    re.IGNORECASE,
                )
                clean_disp = m_dup_disp.group(1).strip() if m_dup_disp else display_title
                display_title = f"{chosen_htxt.rstrip('.')}: {clean_disp}"[:130]
            if chosen_idx > cursor_idx:
                above_b = clean_blocks[chosen_idx - 1]
                if (
                    above_b.get("type") == "heading"
                    and int(above_b["page_number"]) == actual_p
                    and int(above_b.get("heading_level") or 2) == 1
                ):
                    chosen_idx -= 1
        if starts and actual_p == starts[-1][1] and not CHAPTER_HEAD_RE.match(display_title):
            continue
        kind = _infer_section_kind(display_title, actual_p)
        starts.append((chosen_idx, actual_p, kind, display_title))
        cursor_idx = chosen_idx + 1

    # Scan any blocks after the final TOC section start for explicit post-TOC additions (`ADDENDUM`, `INDEX`, `ERRATA`)
    # OR explicit `CHAPTER` / `APPENDIX` headings if the physical TOC was torn/truncated early,
    # OR end-of-volume publisher advertisements bound after `INDEX` / `THE END`.
    seen_post_index = any(s[2] == "backmatter" and "INDEX" in s[3].upper() for s in starts)
    seen_the_end = False
    seen_pub_ads = False
    truncated_landmark_re = re.compile(
        r"^\s*(?:CHAPTER\s+[A-Z0-9IVXLCDM]+|APPENDIX(?:\s+[A-Z0-9IVXLCDM]+)?)\.?$",
        re.IGNORECASE,
    )
    b_idx = cursor_idx
    while b_idx < len(clean_blocks):
        blk = clean_blocks[b_idx]
        btype_post = blk.get("type")
        if btype_post not in {"heading", "imprint"}:
            b_idx += 1
            continue
        htxt = blk["plain_text"].replace("\n", " ").strip()
        if htxt.upper().rstrip(".") == "THE END":
            seen_the_end = True
            b_idx += 1
            continue
        bp = int(blk["page_number"])
        if (
            not seen_pub_ads
            and (seen_post_index or seen_the_end or bp >= int(page_count * 0.88))
            and starts
            and bp > starts[-1][1]
            and POST_BOOK_ADVERTISEMENTS_RE.match(htxt)
        ):
            ad_idx = b_idx
            while ad_idx > 0 and int(clean_blocks[ad_idx - 1]["page_number"]) == bp and ad_idx > starts[-1][0]:
                ad_idx -= 1
            starts.append((ad_idx, bp, "backmatter", "Publisher's Advertisements"))
            seen_pub_ads = True
            b_idx += 1
            cursor_idx = b_idx
            continue
        if btype_post != "heading" or seen_pub_ads:
            b_idx += 1
            continue
        is_post_landmark = bool(POST_TOC_LANDMARK_RE.match(htxt))
        is_truncated_sec = bool(
            not seen_post_index and starts and bp >= starts[-1][1] + 2 and truncated_landmark_re.match(htxt)
        )
        if is_post_landmark or is_truncated_sec:
            norm_post = htxt.rstrip(".").strip().upper()
            if starts and starts[-1][3].rstrip(".").strip().upper().startswith(norm_post):
                b_idx += 1
                continue
            consumed_sub = False
            if b_idx + 1 < len(clean_blocks):
                nxt = clean_blocks[b_idx + 1]
                if nxt.get("type") == "heading" and int(nxt["page_number"]) == bp:
                    sub = nxt["plain_text"].replace("\n", " ").strip()
                    if (
                        sub
                        and not POST_TOC_LANDMARK_RE.match(sub)
                        and not truncated_landmark_re.match(sub)
                        and len(sub) > 2
                    ):
                        htxt = f"{htxt.rstrip('.')}: {sub}"
                        consumed_sub = True
            p_kind = _infer_section_kind(htxt, bp)
            if p_kind == "backmatter" and "INDEX" in norm_post:
                seen_post_index = True
            elif seen_post_index and p_kind == "chapter":
                p_kind = "backmatter"
            starts.append((b_idx, bp, p_kind, htxt[:130]))
            b_idx += 2 if consumed_sub else 1
            cursor_idx = b_idx
            continue
        b_idx += 1

    return _build_block_sliced_specs(starts, clean_blocks, page_count)


def _clean_toc_display_title(raw_toc_title: str) -> str:
    title = re.sub(r"\s+", " ", raw_toc_title).replace("&amp;", "&").strip()
    title = re.sub(r"^(?:CHAP(?:TER)?\.?\s+PAGE\s+|PAGE\s+)", "", title, flags=re.IGNORECASE)
    title = re.sub(r"(?:\s+[-–—.…·]+)+\s*$", "", title).strip()
    title = re.sub(r"\s+:\s+", ": ", title)
    title = re.sub(r"^(APPENDIX\s+[A-Z0-9]+)\.\s+", r"\1: ", title, flags=re.IGNORECASE)
    return title[:130]


def _split_oversized_intro_slice(
    sb_idx: int,
    sp: int,
    kind: str,
    title: str,
    eb_idx: int,
    clean_blocks: list[dict[str, Any]],
) -> list[tuple[int, int, str, str]]:
    """Split an oversized (>30p) frontmatter/introduction slice at internal non-repeated L1 headings."""
    slice_blks = clean_blocks[sb_idx:eb_idx]
    slice_ep = max((int(b["page_number"]) for b in slice_blks), default=sp)
    if kind not in {"frontmatter", "introduction"} or (slice_ep - sp) <= 30:
        return [(sb_idx, sp, kind, title)]

    norm_counts: Counter[str] = Counter(
        str(b.get("plain_text") or "").replace("\n", " ").strip().upper()
        for b in clean_blocks
        if b.get("type") == "heading"
    )
    split_points: list[tuple[int, int, str, str]] = [(sb_idx, sp, kind, title)]
    last_p = sp
    for off, b in enumerate(slice_blks):
        if off == 0 or b.get("type") != "heading" or int(b.get("heading_level") or 2) != 1:
            continue
        bp = int(b["page_number"])
        if bp < last_p + 6 or slice_ep - bp < 4:
            continue
        htxt = str(b.get("plain_text") or "").replace("\n", " ").strip()
        if (
            not htxt
            or len(htxt) > 100
            or not re.search(r"[A-Za-z]{3,}", htxt)
            or norm_counts.get(htxt.upper(), 0) > 2
            or NON_SECTION_SALUTATION_RE.match(htxt)
            or _BRACKETED_ROMAN_HEADER_RE.match(htxt)
        ):
            continue
        sub_kind = _infer_section_kind(htxt, bp)
        if sub_kind == "frontmatter":
            sub_kind = "chapter"
        split_points.append((sb_idx + off, bp, sub_kind, htxt.rstrip(".")[:130]))
        last_p = bp
    return split_points


def _build_block_sliced_specs(
    starts: list[tuple[int, int, str, str]],
    clean_blocks: list[dict[str, Any]],
    page_count: int,
) -> list[dict[str, Any]]:
    expanded_starts: list[tuple[int, int, str, str]] = []
    for idx, (sb_idx, sp, kind, title) in enumerate(starts):
        eb_idx = starts[idx + 1][0] if idx + 1 < len(starts) else len(clean_blocks)
        expanded_starts.extend(_split_oversized_intro_slice(sb_idx, sp, kind, title, eb_idx, clean_blocks))
    starts = expanded_starts

    # Collapse 0-content heading-only slices (e.g. multi-block title pages or volume drop-heads right above CHAPTER I)
    content_types = {
        "body",
        "blockquote",
        "verse",
        "epigraph",
        "list_item",
        "table_row",
        "toc_entry",
        "index_entry",
        "illustration",
    }
    merged_starts: list[tuple[int, int, str, str]] = []
    catalog_flags: list[bool] = []
    pending_sb_idx: int | None = None
    pending_sp: int | None = None
    for idx, (sb_idx, sp, kind, title) in enumerate(starts):
        eb_idx = starts[idx + 1][0] if idx + 1 < len(starts) else len(clean_blocks)
        slice_blks = clean_blocks[sb_idx:eb_idx]
        has_content = any(b.get("type") in content_types for b in slice_blks)
        if not has_content and idx + 1 < len(starts):
            if pending_sb_idx is None:
                pending_sb_idx = sb_idx
                pending_sp = sp
            continue
        eff_sb = pending_sb_idx if pending_sb_idx is not None else sb_idx
        eff_sp = pending_sp if pending_sp is not None else sp
        pending_sb_idx = None
        pending_sp = None
        is_pub_catalog = sum(str(b.get("plain_text") or "").count("(Price ") for b in slice_blks) >= 3
        if is_pub_catalog and kind == "chapter" and CHAPTER_HEAD_RE.match(title):
            cat_off = next(
                (i for i, sb in enumerate(slice_blks) if "(Price " in str(sb.get("plain_text") or "")),
                None,
            )
            if cat_off is not None and cat_off > 0:
                cat_p = int(slice_blks[cat_off]["page_number"])
                if cat_p > eff_sp:
                    page_first_off = next(
                        (i for i, sb in enumerate(slice_blks) if int(sb["page_number"]) == cat_p),
                        cat_off,
                    )
                    if page_first_off > 0:
                        merged_starts.append((eff_sb, eff_sp, kind, title))
                        catalog_flags.append(False)
                        merged_starts.append(
                            (sb_idx + page_first_off, cat_p, "backmatter", "Catalogue & Advertisements")
                        )
                        catalog_flags.append(True)
                        continue
        if is_pub_catalog and kind == "chapter":
            kind = "backmatter"
        if is_pub_catalog and merged_starts and catalog_flags[-1] and eff_sp <= merged_starts[-1][1] + 2:
            # Consolidate consecutive publisher-wrapper catalog leaves into one backmatter section
            prev_sb, prev_sp, prev_k, prev_t = merged_starts[-1]
            if len(title) > len(prev_t) and prev_t.lower() in title.lower():
                merged_starts[-1] = (prev_sb, prev_sp, prev_k, title)
            continue
        merged_starts.append((eff_sb, eff_sp, kind, title))
        catalog_flags.append(is_pub_catalog)

    if merged_starts:
        starts = merged_starts

    specs: list[dict[str, Any]] = []
    if starts[0][0] > 0:
        fm_end_idx = starts[0][0]
        fm_pages = [int(b["page_number"]) for b in clean_blocks[:fm_end_idx]]
        specs.append(
            {
                "kind": "frontmatter",
                "title": "Frontmatter",
                "start_page": 1,
                "end_page": max(fm_pages) if fm_pages else max(1, starts[0][1] - 1),
                "start_block_idx": 0,
                "end_block_idx": fm_end_idx,
            }
        )

    for idx, (sb_idx, sp, kind, title) in enumerate(starts):
        if len(starts) == 1 and kind in {"frontmatter", "introduction"}:
            kind = "chapter"
        eb_idx = starts[idx + 1][0] if idx + 1 < len(starts) else len(clean_blocks)
        if eb_idx <= sb_idx:
            continue
        slice_pages = [int(b["page_number"]) for b in clean_blocks[sb_idx:eb_idx]]
        ep = max(slice_pages) if slice_pages else (page_count if idx + 1 == len(starts) else sp)
        if idx + 1 < len(starts) and starts[idx + 1][1] > sp:
            ep = max(ep, starts[idx + 1][1] - 1)
        elif idx + 1 == len(starts):
            ep = max(ep, page_count)
        specs.append(
            {
                "kind": kind,
                "title": title,
                "start_page": sp,
                "end_page": ep,
                "start_block_idx": sb_idx,
                "end_block_idx": eb_idx,
            }
        )
    return specs


def _infer_section_kind(title: str, page_number: int) -> str:
    upper = title.upper()
    if "PREFACE" in upper or "CONTENTS" in upper or "DEDICATION" in upper:
        return "frontmatter"
    if "INTRODUCTION" in upper:
        return "introduction"
    if "APPENDIX" in upper or "ADDENDUM" in upper:
        return "appendix"
    if ("BIBLIOGRAPHY" in upper or "ERRATA" in upper or "ABBREVIATION" in upper) and page_number <= 40:
        return "frontmatter"
    if "INDEX" in upper or "GLOSSARY" in upper or "ERRATA" in upper or "BIBLIOGRAPHY" in upper:
        return "backmatter"
    if POST_BOOK_ADVERTISEMENTS_RE.match(title):
        return "backmatter"
    if page_number <= 8 and any(
        kw in upper
        for kw in (
            "TITLE",
            "IMPRINT",
            "NOTE",
            "PROEM",
            "FOREWORD",
            "ADVERTISEMENT",
            "LIST OF",
            "TABLE OF",
            "PUBLISHER",
            "TO THE READER",
            "BY THE SAME",
            "OPINIONS OF",
        )
    ):
        return "frontmatter"
    return "chapter"


def _stitch_section_horizontal_spreads(sec_blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Replace 2-page Verso–Recto horizontal spread table halves in `sec_blocks` with unified wide rows,
    and join facing split headings immediately above the spread (`Pensions` + `in India.` -> `Pensions in India.`).
    """
    groups = group_table_blocks(sec_blocks)
    if len(groups) < 2:
        return sec_blocks

    consumed_ids: set[str] = set()
    replacements_by_first_id: dict[str, list[dict[str, Any]]] = {}
    heading_merges: dict[str, tuple[str, str]] = {}

    idx_by_id = {b["block_id"]: i for i, b in enumerate(sec_blocks)}

    g_i = 0
    while g_i < len(groups) - 1:
        g_left = groups[g_i]
        g_right = groups[g_i + 1]
        if is_horizontal_spread_pair(g_left, g_right):
            stitched = merge_horizontal_spread_groups(g_left, g_right)
            if stitched is not None:
                p_right = int(g_right[0]["page_number"])
                stitched_marked = [{**r, "end_page": p_right} for r in stitched]
                first_id = g_left[0]["block_id"]
                replacements_by_first_id[first_id] = stitched_marked
                for b in g_left[1:]:
                    consumed_ids.add(b["block_id"])
                for b in g_right:
                    consumed_ids.add(b["block_id"])

                # Check if the blocks immediately preceding `g_left` and `g_right` are split spread headings
                li = idx_by_id.get(g_left[0]["block_id"], 0)
                ri = idx_by_id.get(g_right[0]["block_id"], 0)
                if li > 0 and ri > 0:
                    lh = sec_blocks[li - 1]
                    rh = sec_blocks[ri - 1]
                    if (
                        lh.get("type") == "heading"
                        and rh.get("type") == "heading"
                        and int(lh["page_number"]) == int(g_left[0]["page_number"])
                        and int(rh["page_number"]) == p_right
                        and not CHAPTER_HEAD_RE.match(lh["plain_text"])
                    ):
                        l_plain = lh["plain_text"].strip()
                        r_plain = rh["plain_text"].strip()
                        sep = (
                            ""
                            if (
                                r_plain[:1].islower()
                                and len(l_plain.split()[-1]) <= 6
                                and not l_plain.endswith(("in", "on", "of", "to", "by", "at"))
                            )
                            else " "
                        )
                        comb_plain = f"{l_plain}{sep}{r_plain}"
                        ct, cp, _ = parse_tagged_text(comb_plain)
                        heading_merges[lh["block_id"]] = (ct, cp)
                        consumed_ids.add(rh["block_id"])

                g_i += 2
                continue
        g_i += 1

    if not replacements_by_first_id and not consumed_ids:
        return sec_blocks

    out: list[dict[str, Any]] = []
    for blk in sec_blocks:
        bid = blk["block_id"]
        if bid in consumed_ids:
            continue
        if bid in heading_merges:
            ct, cp = heading_merges[bid]
            out.append({**blk, "tagged_text": ct, "plain_text": cp})
            continue
        if bid in replacements_by_first_id:
            out.extend(replacements_by_first_id[bid])
            continue
        out.append(blk)
    return out


_SPACER_DOTS_ONLY_RE = re.compile(r"^[\s.…·]*$")
_SPACER_LEADER_OR_DASH_ONLY_RE = re.compile(r"^[\s.…·\-–—]*$")
_DITTO_CELL_ONLY_RE = re.compile(r'^(?:[„"”\'\u201c\u201d\u201e]{1,2}|do\.?)$', re.IGNORECASE)


def _normalize_ast_table_columns(table_node: dict[str, Any]) -> None:
    """Collapse pure leader-dot/hyphen spacer columns (`...`, `-`), prune redundant empty `rowspan` shadow
    placeholders, and merge split trailing ditto marks (`5` | `”` -> `5 ”`) on colonial statistical statements.
    """
    hrows = table_node.get("header_rows") or []
    brows = table_node.get("body_rows") or []
    if not hrows or not brows:
        return

    b_width = max(sum(max(1, int(c.get("colspan") or 1)) for c in r.get("cells") or []) for r in brows)
    hrows = prune_redundant_rowspan_shadow_cells(hrows, ref_width=b_width)
    table_node["header_rows"] = hrows

    # 0. Drop uniform-width pure leader-hyphen/dot separator columns (e.g. HMSO `Year. | — | Chests | Year. | — | Chests`)
    h_width = max(sum(max(1, int(c.get("colspan") or 1)) for c in r.get("cells") or []) for r in hrows)
    if (
        h_width == b_width
        and h_width >= 3
        and all(
            len(r.get("cells") or []) == h_width and all(int(c.get("colspan") or 1) == 1 for c in r["cells"])
            for r in hrows + brows
        )
    ):
        drop_cols = {
            col_i
            for col_i in range(1, h_width - 1)
            if all(
                _SPACER_LEADER_OR_DASH_ONLY_RE.match(str(r["cells"][col_i].get("plain_text") or ""))
                for r in hrows + brows
            )
        }
        if drop_cols and h_width - len(drop_cols) >= 2:
            for r in hrows + brows:
                r["cells"] = [c for idx_c, c in enumerate(r["cells"]) if idx_c not in drop_cols]
            table_node["column_count"] = h_width - len(drop_cols)
            return

    if h_width < 2 or b_width <= h_width:
        return

    # 1. If every body row has a pure leader-dot spacer at col index 1 (`1854 | ... | 478,258 „`), drop that spacer
    if all(
        len(r.get("cells") or []) > h_width
        and int((r["cells"][1]).get("colspan") or 1) == 1
        and bool(_SPACER_DOTS_ONLY_RE.match(str(r["cells"][1].get("plain_text") or "")))
        and any(not _SPACER_DOTS_ONLY_RE.match(str(c.get("plain_text") or "")) for c in r["cells"][2:])
        for r in brows
    ):
        for r in brows:
            r["cells"] = [r["cells"][0], *r["cells"][2:]]

    # 2. Merge adjacent `(value, standalone_ditto)` pairs (`['5', '”']` -> `['5 ”']`) when row still exceeds `h_width`
    for r in brows:
        cells = list(r.get("cells") or [])
        while len(cells) > h_width and len(cells) >= 2:
            merged_any = False
            for idx in range(len(cells) - 1, 0, -1):
                c_prev = cells[idx - 1]
                c_cur = cells[idx]
                cur_plain = str(c_cur.get("plain_text") or "").strip()
                prev_plain = str(c_prev.get("plain_text") or "").strip()
                if (
                    int(c_prev.get("colspan") or 1) == 1
                    and int(c_cur.get("colspan") or 1) == 1
                    and _DITTO_CELL_ONLY_RE.match(cur_plain)
                    and prev_plain
                    and not _SPACER_DOTS_ONLY_RE.match(prev_plain)
                ):
                    new_tagged = f"{str(c_prev.get('tagged_text') or '').strip()} {str(c_cur.get('tagged_text') or '').strip()}".strip()
                    new_plain = f"{prev_plain} {cur_plain}".strip()
                    cells[idx - 1 : idx + 1] = [
                        {
                            **c_prev,
                            "tagged_text": new_tagged,
                            "plain_text": new_plain,
                        }
                    ]
                    merged_any = True
                    break
            if not merged_any:
                break
        r["cells"] = cells

    all_rows = hrows + brows
    table_node["column_count"] = max(
        sum(max(1, int(c.get("colspan") or 1)) for c in r.get("cells") or []) for r in all_rows
    )


def _apply_ast_header_colspans(table_node: dict[str, Any]) -> None:
    """Ensure `BookAST` table `header_rows` carry blank-stub alignment, inferred `colspan` (`k >= 2`),
    and `rowspan=2` over shared subcolumns, clamp `<thead>` `rowspan` overflows, and align 1-cell
    body subheaders and unlabelled numeric totals cleanly.
    """
    target_w = int(table_node.get("column_count") or 1)
    hrows = table_node.get("header_rows") or []
    brows = table_node.get("body_rows") or []
    blank_stub = {"tagged_text": "", "plain_text": "", "colspan": 1, "rowspan": 1, "align": "left"}

    if target_w >= 2 and brows:
        data_rows = [r.get("cells") or [] for r in brows if r.get("role") not in {"subheader", "total", "subtotal"}]
        stub_col0_non_num = bool(
            data_rows and sum(1 for r in data_rows if r and r[0].get("align") != "right") * 2 >= len(data_rows)
        )
        for r in brows:
            rcells = r.get("cells") or []
            role = r.get("role")
            if role == "subheader" and len(rcells) == 1 and int(rcells[0].get("colspan") or 1) == 1:
                r["cells"] = [{**rcells[0], "colspan": target_w}]
            elif (
                role in {"total", "subtotal"}
                and len(rcells) == 1
                and int(rcells[0].get("colspan") or 1) == 1
                and rcells[0].get("align") == "right"
                and stub_col0_non_num
            ):
                r["cells"] = [dict(blank_stub) for _ in range(target_w - 1)] + list(rcells)

    if not hrows:
        return
    # Clamp any `<thead>` cell rowspan so it never spills across `</thead>` into `<tbody>`
    for h_i, hr in enumerate(hrows):
        max_rs = max(1, len(hrows) - h_i)
        for c in hr.get("cells") or []:
            if int(c.get("rowspan") or 1) > max_rs:
                c["rowspan"] = max_rs

    if target_w < 3:
        return

    aligned_lists, changed = align_header_cells_sequence(
        [list(r.get("cells") or []) for r in hrows],
        [list(r.get("cells") or []) for r in brows],
        target_w,
        blank_cell_factory=lambda: dict(blank_stub),
    )
    if changed:
        for hrow, new_cells in zip(hrows, aligned_lists):
            hrow["cells"] = new_cells

    if len(hrows) >= 2:
        has_left_stub = any(
            (r.get("cells") or [])
            and str(r["cells"][0].get("plain_text") or "").strip()
            and int(r["cells"][0].get("colspan") or 1) == 1
            for r in hrows
        )
        active_rowspans: dict[int, int] = {}
        for h_idx, hrow in enumerate(hrows):
            cells = hrow.get("cells") or []
            occupied_cols = {col for col, rem in active_rowspans.items() if rem > 0}
            eff_target_w = target_w - len(occupied_cols)
            col0_occupied = 0 in occupied_cols
            curr_w = sum(max(1, int(c.get("colspan") or 1)) for c in cells)
            if (
                curr_w != eff_target_w
                and len(cells) >= 2
                and eff_target_w >= 2
                and all(int(c.get("colspan") or 1) == 1 for c in cells)
            ):
                if not col0_occupied and len(cells) == 2 and not str(cells[0].get("plain_text") or "").strip():
                    hrow["cells"] = [cells[0], {**cells[1], "colspan": eff_target_w - 1}]
                elif (
                    h_idx > 0
                    and not col0_occupied
                    and has_left_stub
                    and len(cells) == eff_target_w - 1
                    and str(cells[0].get("plain_text") or "").strip()
                ):
                    hrow["cells"] = [dict(blank_stub), *cells]

            next_rowspans: dict[int, int] = {col: rem - 1 for col, rem in active_rowspans.items() if rem > 1}
            col_cursor = 0
            for c in hrow.get("cells") or []:
                while col_cursor in occupied_cols:
                    col_cursor += 1
                cs = max(1, int(c.get("colspan") or 1))
                rs = max(1, int(c.get("rowspan") or 1))
                if rs > 1:
                    for k in range(cs):
                        next_rowspans[col_cursor + k] = rs - 1
                col_cursor += cs
            active_rowspans = next_rowspans


def _assemble_global_footnotes(
    clean_blocks: list[dict[str, Any]],
    cont_map: dict[str, Any],
    folio_by_page: dict[int, str],
    spread_pairs: set[tuple[int, int]],
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Stitch cross-page, 2-column, same-page multi-paragraph, bibliographic, and 1-to-1 inferred footnotes."""
    explicit_parent_by_cont: dict[str, tuple[str, str]] = {}
    for pair_data in cont_map.values():
        for fc in pair_data.get("footnote_continuations") or []:
            explicit_parent_by_cont[fc["continuation_footnote_id"]] = (
                fc["parent_footnote_id"],
                fc.get("hyphen_action", "none"),
            )

    # Precompute per-page callouts and foot-of-page footnote metadata for 1-to-1 unclaimed inference
    by_page: dict[int, list[dict[str, Any]]] = {}
    for b in clean_blocks:
        by_page.setdefault(int(b["page_number"]), []).append(b)
    for pnum in list(by_page):
        by_page[pnum] = order_two_column_page_footnotes(by_page[pnum])
    ordered_fn_blocks = [b for p in sorted(by_page) for b in by_page[p]]

    def _is_refuted_single_page_fn_cont(pnum: int, b: dict[str, Any]) -> bool:
        if not b.get("continues_from_prev") or b.get("note_label") is not None:
            return False
        if b["block_id"] in explicit_parent_by_cont:
            return False
        pair_key = f"{pnum - 1:04d}_{pnum:04d}"
        if pair_key not in cont_map:
            return False
        if (cont_map.get(pair_key) or {}).get("footnote_continuations"):
            return False
        prev_fns = [x for x in by_page.get(pnum - 1, []) if x.get("type") == "footnote"]
        if not prev_fns:
            return False
        prev_last_plain = str(prev_fns[-1].get("plain_text") or "").rstrip()
        cur_plain = str(b.get("plain_text") or "").lstrip()
        return bool(prev_last_plain and _ends_sentence_stop(prev_last_plain) and cur_plain[:1].isupper())

    inferred_single_labels: dict[str, str] = {}
    for pnum, p_blocks in by_page.items():
        callouts: list[str] = []
        labelled_set: set[str] = set()
        orphan_cands: list[dict[str, Any]] = []
        prev_type: str | None = None
        prev_fn = False
        for b in p_blocks:
            bt = b["type"]
            if bt in FOOTNOTE_CALLOUT_CARRIERS:
                for m in extract_inline_markers(str(b.get("tagged_text") or "")):
                    callouts.append(m)
            if bt == "footnote":
                if b.get("continues_from_prev") and not _is_refuted_single_page_fn_cont(pnum, b):
                    prev_fn = True
                    continue
                if b.get("note_label") is not None:
                    for m_lbl in split_note_label_markers(str(b["note_label"])) or (str(b["note_label"]),):
                        labelled_set.add(m_lbl)
                    prev_fn = True
                else:
                    if not prev_fn:
                        plain_cand = str(b.get("plain_text") or "").strip()
                        if not re.match(r"^\s*notes?\b\s*[.:—–\-]", plain_cand, re.IGNORECASE) and (
                            not is_unnumbered_bibliographic_note(plain_cand, prev_type) or prev_type != "table_row"
                        ):
                            orphan_cands.append(b)
                    prev_fn = True
            else:
                prev_type = bt
                prev_fn = False
        unclaimed = [c for c in dict.fromkeys(callouts) if c not in labelled_set]
        if len(unclaimed) == 1 and len(orphan_cands) == 1:
            inferred_single_labels[orphan_cands[0]["block_id"]] = unclaimed[0]

    spread_right_to_left = {pr: pl for pl, pr in spread_pairs}

    assembled: list[dict[str, Any]] = []
    note_by_block_id: dict[str, dict[str, Any]] = {}
    note_id_by_block_id: dict[str, str] = {}

    prev_non_fn_type_by_page: dict[int, str | None] = {}
    last_fn_on_page: dict[int, dict[str, Any]] = {}

    for blk in ordered_fn_blocks:
        pnum = int(blk["page_number"])
        if blk["type"] != "footnote":
            prev_non_fn_type_by_page[pnum] = blk["type"]
            continue

        bid = blk["block_id"]
        folio = folio_by_page.get(pnum, str(pnum))
        plain = str(blk.get("plain_text") or "").strip()
        # A correction may mark a note whose printed number is missing (the text's callout is printed):
        # it stays its own note, unlabelled and unlinked, never inferred or joined to the note above it.
        unlinked_note = bool(blk.get("unlinked_note"))
        eff_label = None if unlinked_note else blk.get("note_label") or inferred_single_labels.get(bid)

        parent_entry: dict[str, Any] | None = None
        hyphen_act = "none"
        same_page_para_join = False

        eff_prev_type = "footnote" if pnum in last_fn_on_page else prev_non_fn_type_by_page.get(pnum)
        cand_same_pre = last_fn_on_page.get(pnum)
        cand_left_plain = (
            re.sub(r"</(?:i|b|sc|sup|sub|unclear)>", "", cand_same_pre["tagged_text"]).rstrip() if cand_same_pre else ""
        )
        continues_open_same_sentence = bool(
            cand_same_pre is not None
            and cand_left_plain
            and not re.search(r"[.?!][\"'”’)\]]*$", cand_left_plain)
            and (plain[:1].islower() or re.search(r"[,;:—–\-‐(\[]$", cand_left_plain))
            and not re.match(r"^\s*(?:notes?\b\s*[.:—–\-]|n\.?\s*b\.?\b)", plain, re.IGNORECASE)
        )

        if unlinked_note:
            pass
        elif bid in explicit_parent_by_cont and blk.get("note_label") is None:
            p_bid, hyphen_act = explicit_parent_by_cont[bid]
            parent_entry = note_by_block_id.get(p_bid)
        elif pnum in spread_right_to_left and eff_label == "*" and plain.startswith("*;"):
            # Gutter-split continuation of verso `Note.—` across a 2-page horizontal spread (`310+311`)
            verso_p = spread_right_to_left[pnum]
            cand_v = last_fn_on_page.get(verso_p)
            if cand_v is not None and cand_v.get("is_bibliographic"):
                parent_entry = cand_v
        elif blk.get("continues_from_prev") and assembled and eff_label is None and pnum not in last_fn_on_page:
            # Prefer continuing the earliest or matching open footnote from `pnum - 1`
            prev_page_notes = [fn for fn in assembled if fn["end_page"] == pnum - 1]
            if prev_page_notes:
                parent_entry = next((fn for fn in prev_page_notes if fn.get("continues_to_next")), prev_page_notes[-1])
            else:
                parent_entry = assembled[-1]
            if parent_entry["tagged_text"].rstrip().endswith(("-", "‐")):
                hyphen_act = "drop_soft_hyphen"
        elif (
            eff_label is None
            and pnum in last_fn_on_page
            and (continues_open_same_sentence or not is_unnumbered_bibliographic_note(plain, eff_prev_type))
        ):
            cand_same = last_fn_on_page[pnum]
            # Do not fuse two distinct complete unnumbered bibliographic citations on the same page
            if continues_open_same_sentence or not (
                cand_same.get("is_bibliographic") and cand_left_plain.endswith(".") and plain[:1].isupper()
            ):
                parent_entry = cand_same
                same_page_para_join = True
        elif (
            eff_label is None
            and assembled
            and assembled[-1].get("continues_to_next")
            and assembled[-1]["end_page"] == pnum - 1
        ):
            parent_entry = assembled[-1]
            if parent_entry["tagged_text"].rstrip().endswith(("-", "‐")):
                hyphen_act = "drop_soft_hyphen"

        if parent_entry is not None:
            left_txt = parent_entry["tagged_text"].rstrip()
            cont_txt = blk["tagged_text"].lstrip()
            if plain.startswith("*;") and parent_entry.get("is_bibliographic"):
                cont_txt = re.sub(r"^\s*\*\s*", "", cont_txt)
            if same_page_para_join:
                if re.search(r"[-‐](?:</(?:i|b|sc|sup|sub|unclear)>)*$", left_txt):
                    parts_cont = cont_txt.split(None, 1)
                    first_right = parts_cont[0] if parts_cont else cont_txt
                    merged_w, did_m = merge_hyphenated_tagged_pair(left_txt, first_right)
                    if not did_m:
                        merged_w = left_txt + first_right
                    parent_entry["tagged_text"] = f"{merged_w} {parts_cont[1]}" if len(parts_cont) == 2 else merged_w
                else:
                    parent_entry["tagged_text"] = left_txt + " " + cont_txt
            else:
                turn_tag = f" [[FNFOLIO:{pnum}:{folio}]] " if pnum != parent_entry["end_page"] else " "
                if hyphen_act == "drop_soft_hyphen" and re.search(r"[-‐](?:</(?:i|b|sc|sup|sub|unclear)>)*$", left_txt):
                    parts_cont = cont_txt.split(None, 1)
                    if len(parts_cont) == 2 and pnum != parent_entry["end_page"]:
                        merged_w, did_m = merge_hyphenated_tagged_pair(left_txt, parts_cont[0])
                        if not did_m:
                            merged_w = left_txt + parts_cont[0]
                        parent_entry["tagged_text"] = merged_w + turn_tag + parts_cont[1]
                    else:
                        merged_w, did_m = merge_hyphenated_tagged_pair(left_txt, cont_txt)
                        if not did_m:
                            merged_w = left_txt + cont_txt
                        parent_entry["tagged_text"] = merged_w + (
                            turn_tag.rstrip() if pnum != parent_entry["end_page"] else ""
                        )
                else:
                    parent_entry["tagged_text"] = left_txt + turn_tag + cont_txt
            parent_entry["end_page"] = max(int(parent_entry["end_page"]), pnum)
            parent_entry["continues_to_next"] = bool(blk.get("continues_to_next", False))
            parent_entry["source_block_ids"].append(bid)
            note_by_block_id[bid] = parent_entry
            note_id_by_block_id[bid] = parent_entry["note_id"]
            last_fn_on_page[pnum] = parent_entry
            continue

        temp_id = f"tmpfn-{len(assembled) + 1:04d}"
        is_biblio = eff_label is None and (
            is_unnumbered_bibliographic_note(plain, prev_non_fn_type_by_page.get(pnum))
            or bool(pnum in last_fn_on_page and last_fn_on_page[pnum].get("is_bibliographic"))
        )
        label = str(eff_label) if eff_label is not None else ("Note" if is_biblio else "Unmarked")
        match_labels = (
            list(split_note_label_markers(str(eff_label)) or (str(eff_label),)) if eff_label is not None else []
        )
        body_tagged = LEADING_MARKER_STRIP_RE.sub("", blk["tagged_text"]).strip() or blk["tagged_text"]
        entry = {
            "note_id": temp_id,
            "label": label,
            "match_labels": match_labels,
            "page_number": pnum,
            "end_page": pnum,
            "printed_folio": folio,
            "tagged_text": body_tagged,
            "continues_to_next": bool(blk.get("continues_to_next", False)),
            "source_block_ids": [bid],
            "linked_from_block_id": None,
            "is_bibliographic": is_biblio,
        }
        assembled.append(entry)
        note_by_block_id[bid] = entry
        note_id_by_block_id[bid] = temp_id
        last_fn_on_page[pnum] = entry

    for fn_entry in assembled:
        fn_entry["tagged_text"], _, _ = parse_tagged_text(fn_entry["tagged_text"])
    return assembled, note_id_by_block_id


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
        if "," in raw_marker:
            parts_m = [p.strip() for p in raw_marker.split(",") if p.strip()]
            resolved_parts = [(pm, _resolve_target(pm, allow_claimed=True)) for pm in parts_m]
            if not resolved_parts or any(te is None for _, te in resolved_parts):
                return match.group(0)
            return "<sup>, </sup>".join(_emit_note_tag(te, pm) for pm, te in resolved_parts if te is not None)
        marker = raw_marker
        if (
            marker.lower() in {"d", "st", "nd", "rd", "th"}
            and match.start() > 0
            and tagged[match.start() - 1].isdigit()
        ):
            return match.group(0)
        target_entry = _resolve_target(marker, allow_claimed=True)
        if target_entry is None:
            return match.group(0)
        return _emit_note_tag(target_entry, marker)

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


def _finalize_section_footnotes(
    *,
    sec_id: str,
    global_footnotes: list[dict[str, Any]],
    section_claimed_temp_nids: list[str],
    sec_footnote_block_ids: set[str],
    claimed_global_notes: set[str],
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Select footnotes belonging to `sec_id` (claimed by inline refs in this section, or unclaimed notes
    whose blocks sit inside `sec_blocks`) and assign sequential `sec-XX-fn-YYY` IDs.
    """
    chosen: list[dict[str, Any]] = []
    fn_by_id = {fn["note_id"]: fn for fn in global_footnotes}

    for t_nid in section_claimed_temp_nids:
        if t_nid in fn_by_id and t_nid not in claimed_global_notes and not fn_by_id[t_nid].get("suppressed_duplicate"):
            chosen.append(fn_by_id[t_nid])
            claimed_global_notes.add(t_nid)

    for fn in global_footnotes:
        t_nid = fn["note_id"]
        if t_nid in claimed_global_notes or fn.get("suppressed_duplicate"):
            continue
        if fn["linked_from_block_id"] is None and any(b in sec_footnote_block_ids for b in fn["source_block_ids"]):
            chosen.append(fn)
            claimed_global_notes.add(t_nid)

    chosen.sort(key=lambda fn: int(fn["note_id"].split("-")[1]))
    id_remap: dict[str, str] = {}
    out_notes: list[dict[str, Any]] = []
    for idx, fn in enumerate(chosen, start=1):
        final_id = f"{sec_id}-fn-{idx:03d}"
        id_remap[fn["note_id"]] = final_id
        is_unlinked = bool(fn.get("linked_from_block_id") is None and not fn.get("is_bibliographic"))
        clean_copy = {
            k: v for k, v in fn.items() if k not in {"is_bibliographic", "match_labels", "suppressed_duplicate"}
        }
        clean_copy["note_id"] = final_id
        clean_copy["is_unlinked"] = is_unlinked
        out_notes.append(clean_copy)
    return out_notes, id_remap


def _rewrite_section_note_ids(
    nodes: list[dict[str, Any]],
    footnotes: list[dict[str, Any]],
    id_remap: dict[str, str],
) -> None:
    note_re = re.compile(r"\[\[NOTE:(tmpfn-\d{4}):(\d+):([^\]]+)\]\]")

    def _sub(text: str) -> str:
        if "[[NOTE:tmpfn-" not in text:
            return text
        return note_re.sub(
            lambda m: f"[[NOTE:{id_remap.get(m.group(1), m.group(1))}:{m.group(2)}:{m.group(3)}]]",
            text,
        )

    for node in nodes:
        if "tagged_text" in node and isinstance(node["tagged_text"], str):
            node["tagged_text"] = _sub(node["tagged_text"])
        if "caption_tagged" in node and isinstance(node["caption_tagged"], str):
            node["caption_tagged"] = _sub(node["caption_tagged"])
        for m in node.get("margin_notes") or []:
            if "tagged_text" in m:
                m["tagged_text"] = _sub(m["tagged_text"])
        if node.get("kind") == "table":
            for r in [*(node.get("header_rows") or []), *(node.get("body_rows") or [])]:
                for c in r.get("cells") or []:
                    if "tagged_text" in c:
                        c["tagged_text"] = _sub(c["tagged_text"])

    for fn in footnotes:
        if "tagged_text" in fn:
            fn["tagged_text"] = _sub(fn["tagged_text"])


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


_MARGIN_LOCUS_RE = re.compile(
    r"^\s*(?:"
    r"\[?\s*(?:(?:fols?|ff?|pp?|ll?|mss?|vol|bk|ch)(?:\.\s*|\s+)|[§¶]\s*)(?:[0-9]+[abrv]?|[ivxlcdm]+)\b[\w.,:;–—\-/\s\]]*$"
    r"|\[\s*[0-9ivxlcdm]+[ab]?\s*\]$"
    r"|(?:a\.?\s*d\.?|b\.?\s*c\.?|a\.?\s*h\.?|samvat|śaka|saka)\s*[0-9–—\-/\s.]+$"
    r"|[0-9]{3,4}(?:\s*[–—\-/]\s*[0-9]{1,4})?\s*(?:a\.?\s*d\.?|b\.?\s*c\.?|a\.?\s*h\.?)?\.?$"
    r")",
    re.IGNORECASE,
)


def _classify_margin_note_role(plain_text: str) -> str:
    """Distinguish concise manuscript/folio/chronological locus indicators (`locus`) from topical glosses (`gloss`)."""
    cleaned = (plain_text or "").replace("\n", " ").strip()
    if not cleaned:
        return "gloss"
    if len(cleaned) <= 36 and _MARGIN_LOCUS_RE.match(cleaned):
        return "locus"
    return "gloss"


def _margin_vertical_distance(m_bbox: list[int], c_bbox: list[int]) -> tuple[float, float]:
    """Compute `(containment_distance, top_tiebreaker)` between a margin note bbox and a candidate carrier block bbox.

    When `m_ymid` lies vertically inside `[c_y0 - 12, c_y1 + 12]` (e.g. mid-paragraph locus notes in
    Sachau's *Alberuni's India* or colonial shoulder glosses), containment distance is `0.0`, preventing
    mid-paragraph notes from mis-anchoring to the *next* paragraph simply because `next_y0` is closer than `cur_y0`.
    """
    m_y0, m_y1 = int(m_bbox[1]), int(m_bbox[3])
    c_y0, c_y1 = int(c_bbox[1]), int(c_bbox[3])
    m_ymid = 0.5 * (m_y0 + m_y1)
    if (c_y0 - 12) <= m_ymid <= (c_y1 + 12):
        return (0.0, abs(m_y0 - c_y0))
    clamped_dist = min(abs(m_ymid - c_y0), abs(m_ymid - c_y1))
    return (float(clamped_dist), abs(m_y0 - c_y0))


def _map_margin_notes(
    sec_blocks: list[dict[str, Any]],
    cont_map: dict[str, Any],
) -> dict[str, list[dict[str, Any]]]:
    explicit_target: dict[str, str] = {}
    for pdata in cont_map.values():
        for ma in pdata.get("margin_anchors") or []:
            explicit_target[ma["margin_block_id"]] = ma["target_block_id"]

    carrier_types = {"body", "blockquote", "verse", "epigraph", "list_item", "table_row"}
    by_page_body: dict[int, list[dict[str, Any]]] = {}
    by_id: dict[str, dict[str, Any]] = {}
    for b in sec_blocks:
        by_id[b["block_id"]] = b
        if b["type"] in carrier_types:
            by_page_body.setdefault(int(b["page_number"]), []).append(b)

    raw_mapped: dict[str, list[tuple[int, int, dict[str, Any]]]] = {}
    for mblk in sec_blocks:
        if mblk["type"] != "margin_note":
            continue
        mid = mblk["block_id"]
        m_bbox = mblk.get("bbox") or [0, 0, 1000, 1000]
        target_id = explicit_target.get(mid)
        if not target_id:
            candidates = by_page_body.get(int(mblk["page_number"]), [])
            if candidates:
                best = min(
                    candidates,
                    key=lambda cb: _margin_vertical_distance(m_bbox, cb.get("bbox") or [0, 0, 1000, 1000]),
                )
                target_id = best["block_id"]
        if target_id:
            t_blk = by_id.get(target_id)
            t_bbox = (t_blk.get("bbox") if t_blk else None) or [0, 0, 1000, 1000]
            t_span = max(1, int(t_bbox[3]) - int(t_bbox[1]))
            y_rel = round(min(1.0, max(0.0, (int(m_bbox[1]) - int(t_bbox[1])) / t_span)), 3)
            note_obj = {
                "block_id": mid,
                "page_number": int(mblk["page_number"]),
                "role": _classify_margin_note_role(str(mblk.get("plain_text") or "")),
                "y_rel": y_rel,
                "tagged_text": mblk["tagged_text"],
                "plain_text": mblk["plain_text"],
            }
            raw_mapped.setdefault(target_id, []).append((int(m_bbox[1]), int(m_bbox[0]), note_obj))

    return {tid: [item[2] for item in sorted(items, key=lambda t: (t[0], t[1]))] for tid, items in raw_mapped.items()}


def _collect_dropped_table_headers(cont_map: dict[str, Any]) -> set[str]:
    dropped: set[str] = set()
    for pdata in cont_map.values():
        tcont = pdata.get("table_continuation") or {}
        if tcont.get("continues_table"):
            dropped.update(str(bid) for bid in (tcont.get("drop_repeated_header_ids") or []))
    return dropped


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

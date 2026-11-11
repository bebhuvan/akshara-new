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
from pathlib import Path
from typing import Any

from akshara.core.config import BookConfig, CollectionConfig
from akshara.core.paths import RepoPaths
from akshara.core.schema import validate_data
from akshara.core.tags import extract_inline_markers, parse_tagged_text
from akshara.extraction.line_wraps import merge_hyphenated_tagged_pair, resolve_book_line_wraps
from akshara.extraction.normalize import (
    solve_monotonic_folios,
    split_note_label_markers,
    upgrade_colonial_table_blocks,
)
from akshara.proofing.corrections import (
    apply_book_corrections,
    load_book_corrections,
    load_proof_ledger,
)
from akshara.source.pdf_ingest import crop_normalized_bbox
from akshara.validation import ReviewItem, run_all_validators
from akshara.validation.apparatus_and_integrity import (
    FOOTNOTE_CALLOUT_CARRIERS,
    evaluate_edition_readiness,
    is_unnumbered_bibliographic_note,
)
from akshara.validation.tables import (
    detect_horizontal_spread_page_pairs,
    group_table_blocks,
    is_horizontal_spread_pair,
    merge_horizontal_spread_groups,
    parse_colonial_number,
)

CHAPTER_HEAD_RE = re.compile(
    r"^\s*(?:(?:FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH|SEVENTH|EIGHTH|NINTH|TENTH)\s+)?"
    r"(?:CHAPTER|BOOK|PART|LETTERS?|APPENDIX|LECTURE|ESSAY|SECTION)\b|"
    r"^\s*(?:PREFACE|INTRODUCTION|CONTENTS|DEDICATION|INDEX|GLOSSARY|ADDENDUM)\b",
    re.IGNORECASE,
)

POST_TOC_LANDMARK_RE = re.compile(
    r"^\s*(?:ADDENDUM\b|POSTSCRIPT\b|INDEX\b|GLOSSARY\b|ERRATA\b)",
    re.IGNORECASE,
)

NON_SECTION_SALUTATION_RE = re.compile(
    r"^\s*(?:MY\s+LORD\b|SIR\b|DEAR\s+SIR\b|GENTLEMEN\b|TO\s+THE\s+EDITOR\b|FROM\s+[A-Z]\.\s*[A-Z]\.|REMARKS\.?$|MADRAS\s+SYSTEM\.?$|NOTICE\.?$)",
    re.IGNORECASE,
)

LEADING_MARKER_STRIP_RE = re.compile(
    r"^\s*(?:<sup>\s*[\(\[]?\s*(?:[*†‡§‖¶]+|\d+|[a-zA-Z])\s*[\)\]]?\s*</sup>|"
    r"\(\s*(?:[*†‡§‖¶]+|\d+|[a-zA-Z])\s*\)|"
    r"(?:[*†‡§‖¶]+|\d+\.|[a-zA-Z]\)))\s*"
)

INLINE_CALLOUT_SUP_RE = re.compile(
    r"<sup>\s*[\(\[]?\s*([*†‡§‖¶]+|\d+|[a-zA-Z])\s*[\)\]]?\s*</sup>(?!\s*[/\u2044\u2215])"
)

_TOC_DITTO_RE = re.compile(r'^\s*(?:[„"”\'\u201c\u201d\u201e]+|do\.?)\s+(.+)$', re.IGNORECASE)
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
    r"^\s*(?:decorative\s+(?:line|rule|divider|curly\s+brace|bracket|ornament|border|flourish)|printer'?s?\s+ornament)\b",
    re.IGNORECASE,
)


def _clean_illustration_title(raw_text: str) -> str:
    txt = (raw_text or "").strip()
    m = _ILLUS_WRAPPER_RE.match(txt)
    if m:
        inner = (m.group(1) or "").strip()
        rest = txt[m.end() :].strip()
        txt = f"{inner} — {rest}".strip(" —") if (inner and rest) else (inner or rest)
    lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
    return re.sub(r"\s+", " ", " · ".join(lines)).strip()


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
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    repo = paths or RepoPaths.from_root()
    collection = CollectionConfig.load(book.collection, paths=repo)
    corrections = load_book_corrections(book.book_id, paths=repo)
    proof_ledger = load_proof_ledger(book.book_id, paths=repo)

    raw_blocks = list(envelope.get("blocks") or [])
    corrected_blocks, corr_report = apply_book_corrections(raw_blocks, corrections)
    # Deterministic colonial table & intra-block line-wrap normalization (`MAD-\nRAS` -> `MADRAS`)
    corrected_blocks = upgrade_colonial_table_blocks(corrected_blocks)
    corrected_blocks, _ = resolve_book_line_wraps(corrected_blocks)

    # Run deterministic validators on post-correction IR
    post_envelope = {**envelope, "blocks": corrected_blocks}
    validation_report = run_all_validators(
        post_envelope,
        declared_scripts=book.declared_scripts,
        blind_totals_findings=blind_totals_findings,
    )

    review_objs = [ReviewItem(**it) for it in validation_report["items"]]
    readiness = evaluate_edition_readiness(
        envelope.get("pages", []),
        review_objs,
        blocks=corrected_blocks,
        proof_ledger=proof_ledger,
    )
    edition_tier = "source_certified" if readiness["source_certified_ready"] else "community"

    pages_list = list(envelope.get("pages") or [])
    pages_by_num = {int(p["page_number"]): p for p in pages_list}
    folio_by_page = solve_monotonic_folios(pages_list)

    clean_blocks = [
        b
        for b in corrected_blocks
        if b.get("type") not in {"running_header", "folio", "scanner_residue", "noise"}
    ]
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
    emitted_fail_pages: set[int] = set()

    for sec_idx, spec in enumerate(section_specs, start=1):
        start_p = int(spec["start_page"])
        end_p = int(spec["end_page"])
        sec_id = f"sec-{sec_idx:02d}"
        slug = _slugify(f"{sec_idx:02d}-{spec['title']}")

        if "start_block_idx" in spec and "end_block_idx" in spec:
            sec_blocks = list(clean_blocks[int(spec["start_block_idx"]) : int(spec["end_block_idx"])])
            present_pages = sorted({int(b["page_number"]) for b in sec_blocks})
            if present_pages:
                start_p = min(start_p, present_pages[0])
                end_p = max(end_p, present_pages[-1])
            sec_pages = [p for p in range(start_p, end_p + 1) if p in pages_by_num]
        else:
            sec_pages = [p for p in range(start_p, end_p + 1) if p in pages_by_num]
            sec_blocks = [b for b in clean_blocks if start_p <= int(b["page_number"]) <= end_p]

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
        open_table: dict[str, Any] | None = None
        pending_table_caption: str | None = None
        occ_by_temp_nid: dict[str, int] = {}
        section_claimed_temp_nids: list[str] = []

        def _flush_paragraph() -> None:
            nonlocal open_paragraph
            if open_paragraph is not None:
                nodes.append(open_paragraph)
                open_paragraph = None

        def _flush_table() -> None:
            nonlocal open_table, table_counter
            if open_table is not None:
                table_counter += 1
                t_id = f"tbl-{table_counter:03d}"
                open_table["table_id"] = t_id
                _apply_ast_header_colspans(open_table)
                inferred_cap = open_table.get("caption")
                if not inferred_cap:
                    # Check if immediately preceding node in `nodes` is a short subheading on the same start_page
                    if nodes and nodes[-1].get("kind") == "heading" and nodes[-1].get("page_number") == open_table["start_page"]:
                        cand_h = str(nodes[-1].get("plain_text") or "").replace("\n", " ").strip()
                        if 2 <= len(cand_h) <= 140 and not CHAPTER_HEAD_RE.match(cand_h):
                            inferred_cap = cand_h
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

        for pnum in sec_pages:
            p_meta = pages_by_num[pnum]
            folio_label = folio_by_page.get(pnum, str(pnum))

            if p_meta.get("status") == "fail_closed" and pnum not in emitted_fail_pages:
                _flush_paragraph()
                _flush_table()
                emitted_fail_pages.add(pnum)
                nodes.append(
                    {
                        "kind": "missing_page_banner",
                        "page_number": pnum,
                        "printed_folio": folio_label,
                        "message": f"[Page {folio_label} (PDF leaf {pnum}) unavailable in machine transcription — inspect original page scan]",
                    }
                )
                continue

            p_blocks = blocks_by_page.get(pnum, [])
            if p_blocks:
                pair_dec = cont_map.get(f"{pnum - 1:04d}_{pnum:04d}", {})
                pjoin_top = pair_dec.get("prose_join") or {}
                joins_prev = (
                    pjoin_top.get("verdict") == "join_same_paragraph"
                    or bool(
                        p_blocks[0].get("continues_from_prev")
                        and p_blocks[0].get("type") in {"body", "blockquote"}
                    )
                    or (
                        open_paragraph is not None
                        and open_paragraph["end_page"] == pnum - 1
                        and pjoin_top.get("verdict") != "keep_separate"
                        and p_blocks[0].get("type") in {"body", "blockquote"}
                        and _is_syntactic_prose_continuation(open_paragraph["tagged_text"], p_blocks[0]["plain_text"])
                    )
                )
                if not (open_paragraph is not None and joins_prev):
                    _flush_paragraph()
                    nodes.append(
                        {
                            "kind": "page_anchor",
                            "page_number": pnum,
                            "printed_folio": folio_label,
                        }
                    )

            for b_idx, blk in enumerate(p_blocks):
                bid = blk["block_id"]
                if bid in consumed_caption_ids or bid in dropped_repeated_headers:
                    continue

                btype = blk["type"]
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

                if btype == "table_caption":
                    _flush_paragraph()
                    _flush_table()
                    pending_table_caption = blk["plain_text"].strip()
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
                    )
                    role = blk.get("table_role") or "data"
                    row_end_page = int(blk.get("end_page") or pnum)
                    if open_table is None:
                        open_table = {
                            "kind": "table",
                            "caption": pending_table_caption,
                            "start_page": pnum,
                            "end_page": row_end_page,
                            "column_count": sum(int(c.get("colspan") or 1) for c in row_cells),
                            "header_rows": [],
                            "body_rows": [],
                        }
                        pending_table_caption = None
                    else:
                        open_table["end_page"] = max(int(open_table["end_page"]), row_end_page)
                        open_table["column_count"] = max(
                            open_table["column_count"],
                            sum(int(c.get("colspan") or 1) for c in row_cells),
                        )

                    row_obj = {"block_id": bid, "page_number": pnum, "role": role, "cells": row_cells}
                    if role in {"header", "subheader"} and not open_table["body_rows"]:
                        open_table["header_rows"].append(row_obj)
                    else:
                        open_table["body_rows"].append(row_obj)
                    continue
                else:
                    _flush_table()

                if btype == "heading":
                    _flush_paragraph()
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
                    _flush_paragraph()
                    adj_cap_blk: dict[str, Any] | None = None
                    if b_idx + 1 < len(p_blocks) and p_blocks[b_idx + 1]["type"] == "caption":
                        adj_cap_blk = p_blocks[b_idx + 1]
                    elif (
                        b_idx > 0
                        and p_blocks[b_idx - 1]["type"] == "caption"
                        and p_blocks[b_idx - 1]["block_id"] not in consumed_caption_ids
                    ):
                        adj_cap_blk = p_blocks[b_idx - 1]

                    if _is_decorative_printer_ornament(
                        blk,
                        page_number=pnum,
                        page_count=page_count,
                        has_adjacent_caption=adj_cap_blk is not None,
                    ):
                        continue

                    figure_counter += 1
                    fig_id = f"fig-{figure_counter:03d}"
                    caption_tagged: str | None = None
                    caption_plain: str | None = None
                    if adj_cap_blk is not None:
                        consumed_caption_ids.add(adj_cap_blk["block_id"])
                        caption_tagged = _attach_inline_note_refs(
                            adj_cap_blk,
                            footnotes_list=global_footnotes,
                            note_id_by_block_id=global_note_id_by_block_id,
                            cont_map=cont_map,
                            spread_pairs=spread_pairs,
                            occ_by_nid=occ_by_temp_nid,
                            claimed_order=section_claimed_temp_nids,
                        )
                        caption_plain = _clean_illustration_title(adj_cap_blk["plain_text"])

                    cleaned_illus_title = _clean_illustration_title(blk["plain_text"])
                    combined_title = caption_plain or cleaned_illus_title
                    if caption_plain and cleaned_illus_title and cleaned_illus_title.lower() not in caption_plain.lower():
                        if re.search(r"\b(?:plate|fig\.?|map)\b", cleaned_illus_title, re.I) and not re.search(
                            r"\b(?:plate|fig\.?|map)\b", caption_plain, re.I
                        ):
                            combined_title = f"{cleaned_illus_title} — {caption_plain}"

                    image_rel_path: str | None = None
                    if source_pdf_path and figures_out_dir and blk.get("bbox") != [0, 0, 1000, 1000]:
                        out_img = Path(figures_out_dir) / f"{fig_id}_p{pnum:04d}.webp"
                        try:
                            crop_normalized_bbox(
                                source_pdf_path,
                                blk["bbox"],
                                out_img,
                                page_number=pnum,
                                dpi=300,
                                webp_quality=84,
                            )
                            image_rel_path = f"figures/{out_img.name}"
                        except Exception:
                            image_rel_path = None

                    placeholder_label = _format_figure_placeholder(combined_title, folio_label, pnum)
                    alt_text = combined_title or f"Illustration on p. {folio_label} (scan leaf {pnum})"
                    if image_rel_path and caption_tagged is None and cleaned_illus_title:
                        caption_plain = cleaned_illus_title
                        caption_tagged, _, _ = parse_tagged_text(cleaned_illus_title)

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
                    nodes.append(fig_node)
                    figures_index.append(fig_node)
                elif btype in {"verse", "epigraph"}:
                    _flush_paragraph()
                    nodes.append(
                        {
                            "kind": "verse",
                            "block_id": bid,
                            "page_number": pnum,
                            "tagged_text": tagged_with_notes,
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
                else:
                    pair_dec = cont_map.get(f"{pnum - 1:04d}_{pnum:04d}", {})
                    pjoin = pair_dec.get("prose_join") or {}
                    should_join = (
                        open_paragraph is not None
                        and b_idx == 0
                        and open_paragraph["end_page"] == pnum - 1
                        and open_paragraph["kind"] in {"paragraph", "blockquote"}
                        and btype in {"body", "blockquote"}
                        and (
                            open_paragraph["kind"] == ("blockquote" if btype == "blockquote" else "paragraph")
                            or open_paragraph["kind"] == "blockquote"
                        )
                        and (
                            (pjoin.get("verdict") == "join_same_paragraph" and pjoin.get("right_block_id") in {None, bid})
                            or blk.get("continues_from_prev")
                            or (
                                pjoin.get("verdict") != "keep_separate"
                                and _is_syntactic_prose_continuation(open_paragraph["tagged_text"], blk["plain_text"])
                            )
                        )
                    )
                    if should_join and open_paragraph is not None:
                        folio_inline = f" [[FOLIO:{pnum}:{folio_label}]] "
                        prev_txt = open_paragraph["tagged_text"].rstrip()
                        right_txt = tagged_with_notes.lstrip()
                        drop_hyph = pjoin.get("hyphen_action") == "drop_soft_hyphen" or (
                            pjoin.get("hyphen_action") is None and prev_txt.endswith(("-", "‐")) and right_txt[:1].islower()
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
                        else:
                            open_paragraph["tagged_text"] = prev_txt + folio_inline + right_txt
                        open_paragraph["end_page"] = pnum
                        open_paragraph["block_ids"].append(bid)
                        open_paragraph["margin_notes"].extend(attached_margins)
                    else:
                        _flush_paragraph()
                        node_kind = "blockquote" if btype == "blockquote" else ("imprint" if btype == "imprint" else "paragraph")
                        open_paragraph = {
                            "kind": node_kind,
                            "block_ids": [bid],
                            "page_number": pnum,
                            "end_page": pnum,
                            "printed_folio": folio_label,
                            "tagged_text": tagged_with_notes,
                            "margin_notes": list(attached_margins),
                        }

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

        assembled_sections.append(
            {
                "section_id": sec_id,
                "slug": slug,
                "kind": spec["kind"],
                "title": spec["title"],
                "start_page": start_p,
                "end_page": end_p,
                "printed_start_folio": folio_by_page.get(start_p, str(start_p)),
                "nodes": nodes,
                "footnotes": sec_footnotes,
            }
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
            "archive_id": book.archive_id,
            "collection_title": collection.title,
            "cover_palette": collection.publishing.get("cover_palette", "burgundy_ledger"),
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
    validate_data("book_ast", ast_doc)
    return ast_doc


def _is_syntactic_prose_continuation(prev_tagged: str, next_plain: str) -> bool:
    """Return True when `prev_tagged` ends mid-sentence without terminal punctuation and `next_plain` begins lowercase."""
    _, prev_plain, _ = parse_tagged_text(re.sub(r"\[\[NOTE:[^\]]+\]\]", "", prev_tagged or ""))
    prev_clean = prev_plain.rstrip()
    next_clean = (next_plain or "").lstrip()
    if not prev_clean or not next_clean:
        return False
    return prev_clean[-1] not in ".!?\"'”’:;" and next_clean[0].islower()


def _is_repeated_section_furniture(
    blk: dict[str, Any],
    *,
    sec_title: str,
    book_title: str,
    start_p: int,
) -> bool:
    """Suppress repeated outer-margin shoulder section codes (e.g. `CHAPTER I.` on every page of a quarto)
    and leaked top-of-page running headers (`bbox[1] <= 95`) on continuation leaves (`page_number > start_p`).
    """
    pnum = int(blk["page_number"])
    if pnum <= start_p:
        return False
    btype = blk.get("type")
    raw_txt = str(blk.get("plain_text") or "").replace("\n", " ").strip()
    if not raw_txt:
        return False

    if btype in {"heading", "margin_note"} and _BARE_SECTION_HEAD_RE.match(raw_txt):
        norm_blk = re.sub(r"[^A-Z0-9]+", " ", raw_txt.upper()).strip()
        norm_sec = re.sub(r"[^A-Z0-9]+", " ", sec_title.upper()).strip()
        if norm_blk and (norm_sec == norm_blk or norm_sec.startswith(norm_blk + " ")):
            return True

    bbox = blk.get("bbox") or [0, 0, 1000, 1000]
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
            return sections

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
        title = title.replace("\n", " ").strip()
        if not title or NON_SECTION_SALUTATION_RE.match(title) or plate_label_re.match(title):
            idx += 1
            continue
        if pnum in toc_pages and "CONTENT" not in title.upper():
            idx += 1
            continue
        lvl = int(blk.get("heading_level") or 2)
        is_plates_div = bool(re.match(r"^\s*PLATES\s+TO\s+ILLUSTRATE\b", title, re.IGNORECASE))
        if (lvl == 1 and len(title) <= 120) or CHAPTER_HEAD_RE.match(title) or is_plates_div:
            consumed_next = False
            # Combine `CHAPTER I.` + immediate subtitle (`Introduction.`, etc.), OR multi-line lvl=1 display title
            if idx + 1 < len(clean_blocks):
                nxt = clean_blocks[idx + 1]
                if nxt.get("type") == "heading" and int(nxt["page_number"]) == pnum:
                    _, sub, _ = parse_tagged_text(re.sub(r"<sup>.*?</sup>", "", str(nxt.get("tagged_text") or "")))
                    sub = sub.replace("\n", " ").strip()
                    if sub and not NON_SECTION_SALUTATION_RE.match(sub) and not plate_label_re.match(sub):
                        if numbered_landmark_re.match(title) and not numbered_landmark_re.match(sub):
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
                if norm_upper in {"INDEX", "GLOSSARY", "CONTENTS", "PREFACE", "ERRATA"} and prev_norm == norm_upper:
                    idx += 1
                    continue
                if _BARE_SECTION_HEAD_RE.match(title):
                    m_cur_code = _SECTION_CODE_RE.match(norm_upper)
                    m_prev_code = _SECTION_CODE_RE.match(prev_norm)
                    if m_cur_code and m_prev_code and (
                        m_cur_code.group(1).upper(),
                        m_cur_code.group(2).upper(),
                    ) == (
                        m_prev_code.group(1).upper(),
                        m_prev_code.group(2).upper(),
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
            starts.append((idx, pnum, kind, title[:130]))
            if consumed_next:
                idx += 2
                continue
        idx += 1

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

    parsed_entries: list[tuple[int, str, int]] = []
    raw_arabic_seq: list[int] = []
    last_prefix_word: str | None = None
    for tb_idx, tb in toc_blocks:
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

        t_title = re.sub(r"[\s.…]+$", "", left).strip()
        f_key = re.sub(r"^(?:pages?|pp?\.?)\s+", "", right.strip(), flags=re.IGNORECASE).rstrip(".").lower()
        if not t_title or not f_key or t_title.upper() in {"PAGE", "PAGES"}:
            continue
        # Reject running analytic syllabus paragraphs (`... 52—reasons, 52—... 61.`) disguised as `toc_entry`
        if len(t_title) > 320 or len(re.findall(r",\s*\d+\s*(?:—|–|-|\b)", t_title)) >= 2:
            continue
        # Pair interleaved TOC headings (`heading: CHAPTER I.` directly above `toc_entry: From Madras... | 1`)
        if tb_idx > 0:
            prev_blk = clean_blocks[tb_idx - 1]
            if prev_blk.get("type") == "heading" and int(prev_blk["page_number"]) == int(tb["page_number"]):
                prev_ht = prev_blk["plain_text"].replace("\n", " ").strip()
                if interleaved_head_re.match(prev_ht) and not _SECTION_CODE_RE.match(t_title):
                    t_title = f"{prev_ht.rstrip('.')}: {t_title}"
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
        if m_ditto and last_prefix_word:
            t_title = f"{last_prefix_word} {m_ditto.group(1).strip()}"
        else:
            m_pref = re.match(r"^([A-Z]{4,})\b", t_title)
            if m_pref and m_pref.group(1).upper() in {"APPENDIX", "CHAPTER", "LETTER", "PART", "BOOK", "LECTURE"}:
                last_prefix_word = m_pref.group(1).upper()

        cand_pages = [p for p in pages_for_folio.get(f_key, []) if p > max_toc_page]
        if not cand_pages and f_key.isdigit():
            cand_pages = _interpolate_missing_arabic_folio_page(
                int(f_key), pages_for_folio, max_toc_page, page_count
            )
        if not cand_pages:
            cand_pages = pages_for_folio.get(f_key, [])
        if not cand_pages:
            continue
        prev_p = parsed_entries[-1][2] if parsed_entries else 1
        chosen_p = next((p for p in cand_pages if p >= prev_p), cand_pages[-1])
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
    for lookback_idx in range(max(0, first_toc_idx - 3), first_toc_idx):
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

    non_landmark_ratio = sum(1 for _, t, _ in parsed_entries if not CHAPTER_HEAD_RE.match(t)) / max(1, len(parsed_entries))
    effective_entries: list[tuple[str, int]] = []
    if len(toc_group_headings) >= 2 and len(parsed_entries) >= 25 and non_landmark_ratio >= 0.70:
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
    # Preserve explicit `PREFACE` or `INTRODUCTION` sections appearing BEFORE `CONTENTS` (e.g. Buchanan pp. 11–18)
    seen_pre_toc_kinds: set[str] = set()
    for pre_idx in range(0, contents_start_idx):
        pre_blk = clean_blocks[pre_idx]
        if pre_blk.get("type") == "heading":
            pre_txt = pre_blk["plain_text"].replace("\n", " ").strip()
            m_pre = re.match(r"^\s*(PREFACE|INTRODUCTION)\b", pre_txt, re.IGNORECASE)
            if m_pre:
                kw = m_pre.group(1).upper()
                if kw not in seen_pre_toc_kinds:
                    seen_pre_toc_kinds.add(kw)
                    pre_p = int(pre_blk["page_number"])
                    starts.append((pre_idx, pre_p, _infer_section_kind(pre_txt, pre_p), pre_txt.rstrip(".")[:130]))

    starts.append((contents_start_idx, int(clean_blocks[contents_start_idx]["page_number"]), "frontmatter", "CONTENTS"))

    cursor_idx = last_toc_idx + 1
    # Preserve any explicit frontmatter `PREFACE` or `INTRODUCTION` positioned between `CONTENTS` and the first TOC target
    first_target_p = effective_entries[0][1] if effective_entries else page_count
    for fm_idx in range(cursor_idx, len(clean_blocks)):
        fm_blk = clean_blocks[fm_idx]
        fm_p = int(fm_blk["page_number"])
        if fm_p >= first_target_p - 1:
            break
        if fm_blk.get("type") == "heading":
            fm_txt = fm_blk["plain_text"].replace("\n", " ").strip()
            if re.match(r"^\s*(?:PREFACE|INTRODUCTION)\b", fm_txt, re.IGNORECASE):
                starts.append((fm_idx, fm_p, _infer_section_kind(fm_txt, fm_p), fm_txt.rstrip(".")[:130]))
                cursor_idx = fm_idx + 1
                break

    for toc_title, target_p in effective_entries:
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
            if blk.get("type") != "heading":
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
            fallback_idx = next(
                (i for i in range(cursor_idx, len(clean_blocks)) if int(clean_blocks[i]["page_number"]) >= target_p),
                None,
            )
            if fallback_idx is None:
                continue
            chosen_idx = fallback_idx

        actual_p = int(clean_blocks[chosen_idx]["page_number"])
        display_title = _clean_toc_display_title(toc_title)
        if clean_blocks[chosen_idx].get("type") == "heading":
            chosen_htxt = clean_blocks[chosen_idx]["plain_text"].replace("\n", " ").strip()
            if (
                re.match(r"^\s*(?:CHAPTER|PART|BOOK|LECTURE)\s+[A-Z0-9IVXLCDM]+\.?$", chosen_htxt, re.IGNORECASE)
                and chosen_htxt.rstrip(".").upper() not in display_title.upper()
            ):
                display_title = f"{chosen_htxt.rstrip('.')}: {display_title}"[:130]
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
    seen_post_index = any(s[2] == "backmatter" and s[3].upper().startswith("INDEX") for s in starts)
    for b_idx in range(cursor_idx, len(clean_blocks)):
        blk = clean_blocks[b_idx]
        if blk.get("type") != "heading":
            continue
        htxt = blk["plain_text"].replace("\n", " ").strip()
        if POST_TOC_LANDMARK_RE.match(htxt):
            bp = int(blk["page_number"])
            norm_post = htxt.rstrip(".").strip().upper()
            if starts and starts[-1][3].rstrip(".").strip().upper() == norm_post:
                continue
            if b_idx + 1 < len(clean_blocks):
                nxt = clean_blocks[b_idx + 1]
                if nxt.get("type") == "heading" and int(nxt["page_number"]) == bp:
                    sub = nxt["plain_text"].replace("\n", " ").strip()
                    if sub and not POST_TOC_LANDMARK_RE.match(sub) and len(sub) > 2:
                        htxt = f"{htxt.rstrip('.')}: {sub}"
            p_kind = _infer_section_kind(htxt, bp)
            if p_kind == "backmatter" and norm_post.startswith("INDEX"):
                seen_post_index = True
            elif seen_post_index and p_kind == "chapter":
                p_kind = "backmatter"
            starts.append((b_idx, bp, p_kind, htxt[:130]))
            cursor_idx = b_idx + 1

    return _build_block_sliced_specs(starts, clean_blocks, page_count)


def _clean_toc_display_title(raw_toc_title: str) -> str:
    title = re.sub(r"\s+", " ", raw_toc_title).strip()
    title = re.sub(r"\s+:\s+", ": ", title)
    title = re.sub(r"^(APPENDIX\s+[A-Z0-9]+)\.\s+", r"\1: ", title, flags=re.IGNORECASE)
    return title[:130]


def _build_block_sliced_specs(
    starts: list[tuple[int, int, str, str]],
    clean_blocks: list[dict[str, Any]],
    page_count: int,
) -> list[dict[str, Any]]:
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
    if "INDEX" in upper or "GLOSSARY" in upper or "ERRATA" in upper:
        return "backmatter"
    if page_number <= 8 and "CHAPTER" not in upper:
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
                        sep = "" if (r_plain[:1].islower() and len(l_plain.split()[-1]) <= 6 and not l_plain.endswith(("in", "on", "of", "to", "by", "at"))) else " "
                        # e.g. "Active" + "rvice" -> "Active Service" vs "Pensions" + "in India." -> "Pensions in India."
                        if l_plain.endswith("Active") and r_plain.startswith("rvice"):
                            comb_plain = f"{l_plain} Se{r_plain}"
                        else:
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


def _apply_ast_header_colspans(table_node: dict[str, Any]) -> None:
    """Ensure `BookAST` table `header_rows` carry inferred `colspan=2` over `No. | Amount.` subcolumns."""
    target_w = int(table_node.get("column_count") or 1)
    if target_w < 4 or not table_node.get("header_rows"):
        return
    for hrow in table_node["header_rows"]:
        cells = hrow.get("cells") or []
        curr_w = sum(max(1, int(c.get("colspan") or 1)) for c in cells)
        if curr_w == target_w or len(cells) < 2:
            continue
        if all(int(c.get("colspan") or 1) == 1 for c in cells):
            if 1 + 2 * (len(cells) - 1) == target_w:
                hrow["cells"] = [{**cells[0], "colspan": 1}] + [{**c, "colspan": 2} for c in cells[1:]]
            elif 2 * len(cells) == target_w:
                hrow["cells"] = [{**c, "colspan": 2} for c in cells]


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
                if b.get("continues_from_prev"):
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

    for blk in clean_blocks:
        pnum = int(blk["page_number"])
        if blk["type"] != "footnote":
            prev_non_fn_type_by_page[pnum] = blk["type"]
            continue

        bid = blk["block_id"]
        folio = folio_by_page.get(pnum, str(pnum))
        plain = str(blk.get("plain_text") or "").strip()
        eff_label = blk.get("note_label") or inferred_single_labels.get(bid)

        parent_entry: dict[str, Any] | None = None
        hyphen_act = "none"
        same_page_para_join = False

        if bid in explicit_parent_by_cont:
            p_bid, hyphen_act = explicit_parent_by_cont[bid]
            parent_entry = note_by_block_id.get(p_bid)
        elif pnum in spread_right_to_left and eff_label == "*" and plain.startswith("*;"):
            # Gutter-split continuation of verso `Note.—` across a 2-page horizontal spread (`310+311`)
            verso_p = spread_right_to_left[pnum]
            cand_v = last_fn_on_page.get(verso_p)
            if cand_v is not None and cand_v.get("is_bibliographic"):
                parent_entry = cand_v
        elif blk.get("continues_from_prev") and assembled:
            # Prefer continuing the earliest or matching open footnote from `pnum - 1`
            prev_page_notes = [fn for fn in assembled if fn["end_page"] == pnum - 1]
            if prev_page_notes:
                parent_entry = next((fn for fn in prev_page_notes if fn.get("continues_to_next")), prev_page_notes[-1])
            else:
                parent_entry = assembled[-1]
            if parent_entry["tagged_text"].rstrip().endswith(("-", "‐")):
                hyphen_act = "drop_soft_hyphen"
        elif eff_label is None and pnum in last_fn_on_page and not is_unnumbered_bibliographic_note(
            plain, prev_non_fn_type_by_page.get(pnum)
        ):
            # Multi-paragraph same-page footnote continuation (`p. 116` `b0005 -> b0006 -> b0007`)
            parent_entry = last_fn_on_page[pnum]
            same_page_para_join = True
        elif eff_label is None and assembled and assembled[-1].get("continues_to_next") and assembled[-1]["end_page"] == pnum - 1:
            parent_entry = assembled[-1]
            if parent_entry["tagged_text"].rstrip().endswith(("-", "‐")):
                hyphen_act = "drop_soft_hyphen"

        if parent_entry is not None:
            left_txt = parent_entry["tagged_text"].rstrip()
            cont_txt = blk["tagged_text"].lstrip()
            if plain.startswith("*;") and parent_entry.get("is_bibliographic"):
                cont_txt = re.sub(r"^\s*\*\s*", "", cont_txt)
            if same_page_para_join:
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
                        parent_entry["tagged_text"] = merged_w + (turn_tag.rstrip() if pnum != parent_entry["end_page"] else "")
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
        is_biblio = eff_label is None and is_unnumbered_bibliographic_note(plain, prev_non_fn_type_by_page.get(pnum))
        label = str(eff_label) if eff_label is not None else ("Note" if is_biblio else "Unmarked")
        match_labels = (
            list(split_note_label_markers(str(eff_label)) or (str(eff_label),))
            if eff_label is not None
            else []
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
    """Bind inline `<sup>marker</sup>` (including `<sup>(1)</sup>`) to their exact footnote `note_id`
    with unique occurrence counters (`[[NOTE:nid:occ:marker]]`).
    """
    tagged = str(blk.get("tagged_text") or "")
    if "<sup>" not in tagged:
        return tagged

    pnum = int(blk["page_number"])
    end_p = int(blk.get("end_page") or pnum)
    bid = blk["block_id"]

    candidate_pages = {pnum, end_p}
    for pl, pr in spread_pairs:
        if pnum in {pl, pr} or end_p in {pl, pr}:
            candidate_pages.update({pl, pr})

    explicit: dict[str, str] = {}
    for pdata in cont_map.values():
        for nl in pdata.get("note_links") or []:
            if nl.get("source_block_id") == bid and nl.get("footnote_block_id") in note_id_by_block_id:
                explicit[str(nl["marker"])] = note_id_by_block_id[nl["footnote_block_id"]]

    same_unit_notes = [fn for fn in footnotes_list if fn["page_number"] in candidate_pages]
    next_page_notes = [fn for fn in footnotes_list if fn["page_number"] == max(candidate_pages) + 1]

    def _sub_sup(match: re.Match[str]) -> str:
        marker = match.group(1).strip()
        if marker.lower() in {"d", "st", "nd", "rd", "th"} and match.start() > 0 and tagged[match.start() - 1].isdigit():
            return match.group(0)
        target_note_id = explicit.get(marker)
        target_entry: dict[str, Any] | None = None
        if target_note_id:
            target_entry = next((f for f in footnotes_list if f["note_id"] == target_note_id), None)
        else:
            for fn in same_unit_notes:
                m_set = fn.get("match_labels") or [fn["label"]]
                if fn["linked_from_block_id"] is None and marker in m_set:
                    target_entry = fn
                    break
            if target_entry is None:
                for fn in same_unit_notes:
                    m_set = fn.get("match_labels") or [fn["label"]]
                    if marker in m_set:
                        target_entry = fn
                        break
            # Pushed footnote fallback: callout near bottom of page N whose note landed at top of page N + 1
            if target_entry is None:
                for fn in next_page_notes:
                    m_set = fn.get("match_labels") or [fn["label"]]
                    if fn["linked_from_block_id"] is None and marker in m_set:
                        target_entry = fn
                        break

        if target_entry is None:
            return match.group(0)

        if target_entry["linked_from_block_id"] is None:
            target_entry["linked_from_block_id"] = bid
        nid = target_entry["note_id"]
        if nid not in claimed_order:
            claimed_order.append(nid)
        occ = occ_by_nid.get(nid, 0) + 1
        occ_by_nid[nid] = occ
        return f"<sup>[[NOTE:{nid}:{occ}:{marker}]]</sup>"

    return INLINE_CALLOUT_SUP_RE.sub(_sub_sup, tagged)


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
        if t_nid in fn_by_id and t_nid not in claimed_global_notes:
            chosen.append(fn_by_id[t_nid])
            claimed_global_notes.add(t_nid)

    for fn in global_footnotes:
        t_nid = fn["note_id"]
        if t_nid in claimed_global_notes:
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
        clean_copy = {k: v for k, v in fn.items() if k not in {"is_bibliographic", "match_labels"}}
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


def _build_ast_table_cells(
    blk: dict[str, Any],
    footnotes_list: list[dict[str, Any]],
    note_id_by_block_id: dict[str, str],
    cont_map: dict[str, Any],
    spread_pairs: set[tuple[int, int]],
    occ_by_nid: dict[str, int],
    claimed_order: list[str],
) -> list[dict[str, Any]]:
    raw_cells = blk.get("cells") or []
    out: list[dict[str, Any]] = []
    for cell in raw_cells:
        c_tagged = str(cell.get("text") or "")
        c_plain = str(cell.get("plain_text") or parse_tagged_text(c_tagged)[1])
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
        is_num = parse_colonial_number(c_plain) is not None and any(ch.isdigit() for ch in c_plain)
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


def _map_margin_notes(
    sec_blocks: list[dict[str, Any]],
    cont_map: dict[str, Any],
) -> dict[str, list[dict[str, Any]]]:
    explicit_target: dict[str, str] = {}
    for pdata in cont_map.values():
        for ma in pdata.get("margin_anchors") or []:
            explicit_target[ma["margin_block_id"]] = ma["target_block_id"]

    by_page_body: dict[int, list[dict[str, Any]]] = {}
    for b in sec_blocks:
        if b["type"] in {"body", "blockquote", "verse"}:
            by_page_body.setdefault(int(b["page_number"]), []).append(b)

    mapped: dict[str, list[dict[str, Any]]] = {}
    for mblk in sec_blocks:
        if mblk["type"] != "margin_note":
            continue
        mid = mblk["block_id"]
        target_id = explicit_target.get(mid)
        if not target_id:
            candidates = by_page_body.get(int(mblk["page_number"]), [])
            if candidates:
                m_y0 = mblk["bbox"][1]
                best = min(candidates, key=lambda cb: abs(cb["bbox"][1] - m_y0))
                target_id = best["block_id"]
        if target_id:
            mapped.setdefault(target_id, []).append(
                {
                    "block_id": mid,
                    "tagged_text": mblk["tagged_text"],
                    "plain_text": mblk["plain_text"],
                }
            )
    return mapped


def _collect_dropped_table_headers(cont_map: dict[str, Any]) -> set[str]:
    dropped: set[str] = set()
    for pdata in cont_map.values():
        tcont = pdata.get("table_continuation") or {}
        if tcont.get("continues_table"):
            dropped.update(str(bid) for bid in (tcont.get("drop_repeated_header_ids") or []))
    return dropped


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:64] or "section"

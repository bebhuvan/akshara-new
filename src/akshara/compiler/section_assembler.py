"""Per-section BookAST node, table, figure, paragraph, and apparatus assembler."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from akshara.compiler.ast_note_linking import (
    attach_inline_note_refs,
    build_ast_table_cells,
    reconcile_dropped_repeated_table_header,
)
from akshara.compiler.ast_tables import (
    apply_ast_header_colspans,
    collect_dropped_table_headers,
    normalize_ast_table_columns,
)
from akshara.compiler.dropcaps import apply_page_ornamental_dropcaps
from akshara.compiler.footnote_containers import FootnoteContainerPlan, materialize_footnote_containers
from akshara.compiler.index_tree import structure_section_index_tree
from akshara.compiler.margin_notes import map_margin_notes
from akshara.compiler.page_furniture import (
    CHAPTER_HEAD_RE,
    build_orphan_table_paragraph,
    filter_section_furniture,
    is_bare_column_head,
    partition_unmapped_section_margins,
    rebalance_orphan_boundary_margins,
    record_filtered_section_furniture,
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
    intervening_clean_for_open,
    is_deferred_open_leaf,
    is_index_entry_continuation,
    is_plate_apparatus_block,
    is_syntactic_prose_continuation,
    merge_index_entry_continuation,
    next_prose_after_table,
    preserve_ditto_subentry_source_ids,
    select_page_lead_block,
    should_defer_mid_sentence_table,
)
from akshara.compiler.section_notes import finalize_section_footnotes, rewrite_section_note_ids
from akshara.compiler.spread_tables import stitch_section_horizontal_spreads
from akshara.core.tags import parse_tagged_text, split_tagged_lines, strip_footnote_callouts_plain
from akshara.ir.hyphen_policy import join_boundary_tagged_pair

_SLUG_LIGATURES = str.maketrans({"æ": "ae", "œ": "oe", "ß": "ss", "ſ": "s", "đ": "d", "ł": "l", "ø": "o", "þ": "th"})


def slugify_section(value: str) -> str:
    folded = value.lower().translate(_SLUG_LIGATURES)
    decomposed = unicodedata.normalize("NFD", folded)
    ascii_clean = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_clean).strip("-")
    return slug[:64] or "section"


@dataclass(slots=True)
class _SectionState:
    assembler: BookSectionAssembler
    sec_id: str
    slug: str
    nodes: list[dict[str, Any]] = field(default_factory=list)
    discarded: list[dict[str, str]] = field(default_factory=list)
    consumed_caption_ids: set[str] = field(default_factory=set)
    open_paragraph: dict[str, Any] | None = None
    pending_deferred_nodes: list[dict[str, Any]] = field(default_factory=list)
    open_table: dict[str, Any] | None = None
    pending_titles: list[dict[str, Any]] = field(default_factory=list)
    occ_by_temp_nid: dict[str, int] = field(default_factory=dict)
    section_claimed_temp_nids: list[str] = field(default_factory=list)

    def link_notes(self, target_blk: dict[str, Any]) -> str:
        asm = self.assembler
        return attach_inline_note_refs(
            target_blk,
            footnotes_list=asm.global_footnotes,
            note_id_by_block_id=asm.global_note_id_by_block_id,
            cont_map=asm.cont_map,
            spread_pairs=asm.spread_pairs,
            occ_by_nid=self.occ_by_temp_nid,
            claimed_order=self.section_claimed_temp_nids,
        )

    def build_cells(self, row_blk: dict[str, Any]) -> list[dict[str, Any]]:
        asm = self.assembler
        return build_ast_table_cells(
            row_blk,
            asm.global_footnotes,
            asm.global_note_id_by_block_id,
            asm.cont_map,
            asm.spread_pairs,
            self.occ_by_temp_nid,
            self.section_claimed_temp_nids,
            cell_joined_counts=asm.cell_joined_counts,
            cell_hyphen_counts=asm.cell_hyphen_counts,
        )

    def reconcile_hdr(self, hdr_blk: dict[str, Any]) -> None:
        if self.open_table is not None:
            asm = self.assembler
            reconcile_dropped_repeated_table_header(
                hdr_blk,
                open_table=self.open_table,
                footnotes_list=asm.global_footnotes,
                note_id_by_block_id=asm.global_note_id_by_block_id,
                cont_map=asm.cont_map,
                spread_pairs=asm.spread_pairs,
                occ_by_nid=self.occ_by_temp_nid,
                claimed_order=self.section_claimed_temp_nids,
            )

    def flush_paragraph(self) -> None:
        if self.open_paragraph is not None:
            self.open_paragraph.pop("_last_continues", None)
            self.open_paragraph.pop("_last_x0", None)
            self.nodes.append(self.open_paragraph)
            self.open_paragraph = None
        if self.pending_deferred_nodes:
            self.nodes.extend(self.pending_deferred_nodes)
            self.pending_deferred_nodes.clear()

    def emit_pending_titles(self) -> None:
        if self.pending_titles:
            p0 = self.pending_titles[0]["page_number"]
            self.nodes.append(
                {
                    "kind": "paragraph",
                    "block_ids": [i for t in self.pending_titles for i in t["block_ids"]],
                    "page_number": p0,
                    "end_page": self.pending_titles[-1]["page_number"],
                    "printed_folio": self.assembler.folio_by_page.get(p0, ""),
                    "tagged_text": " — ".join(t["tagged"] for t in self.pending_titles),
                    "margin_notes": [],
                }
            )
            self.pending_titles.clear()

    def flush_table(self) -> None:
        if self.open_table is None:
            return
        asm = self.assembler
        tbl = self.open_table
        defer_tbl = bool(tbl.pop("_defer_after_paragraph", False)) and self.open_paragraph is not None
        target_list = self.pending_deferred_nodes if defer_tbl else self.nodes
        normalize_ast_table_columns(tbl)
        apply_ast_header_colspans(tbl)
        total_table_rows = len(tbl["header_rows"]) + len(tbl["body_rows"])
        if not tbl["body_rows"] or total_table_rows < 2 or (tbl["column_count"] < 2 and len(tbl["body_rows"]) < 2):
            orphan_node = build_orphan_table_paragraph(tbl, asm.folio_by_page)
            if orphan_node is not None:
                target_list.append(orphan_node)
            self.open_table = None
            return

        asm.table_counter += 1
        t_id = f"tbl-{asm.table_counter:03d}"
        tbl["table_id"] = t_id
        inferred_cap = tbl.get("caption")
        inferred_cap_tagged = tbl.get("caption_tagged")
        if not inferred_cap and (
            self.nodes
            and self.nodes[-1].get("kind") == "heading"
            and self.nodes[-1].get("page_number") == tbl["start_page"]
        ):
            cand_h = str(self.nodes[-1].get("plain_text") or "").replace("\n", " ").strip()
            if 2 <= len(cand_h) <= 140 and not CHAPTER_HEAD_RE.match(cand_h):
                inferred_cap = cand_h
                inferred_cap_tagged = str(self.nodes[-1].get("tagged_text") or cand_h).replace("\n", " ").strip()
        if inferred_cap_tagged and not tbl.get("caption_tagged"):
            tbl["caption_tagged"] = inferred_cap_tagged
        target_list.append(tbl)
        asm.tables_index.append(
            {
                "table_id": t_id,
                "section_id": self.sec_id,
                "section_slug": self.slug,
                "caption": inferred_cap or f"Table {asm.table_counter}",
                "start_page": tbl["start_page"],
                "end_page": tbl["end_page"],
                "printed_folio": asm.folio_by_page.get(tbl["start_page"], str(tbl["start_page"])),
                "column_count": tbl["column_count"],
                "row_count": len(tbl["body_rows"]),
                "header_rows": tbl["header_rows"],
                "body_rows": tbl["body_rows"],
                **({"spread_layout": tbl["spread_layout"]} if tbl.get("spread_layout") else {}),
            }
        )
        self.open_table = None

    def prepare_attached_margins(
        self, margin_by_target: dict[str, list[dict[str, Any]]], bid: str
    ) -> list[dict[str, Any]]:
        attached_margins = margin_by_target.get(bid, [])
        for m_note in attached_margins:
            mt = m_note["tagged_text"]
            if ("<sup>" in mt or "(" in mt) and "[[NOTE:" not in mt:
                m_note["plain_text"] = strip_footnote_callouts_plain(mt)
                m_note["tagged_text"] = self.link_notes(
                    {"block_id": m_note["block_id"], "page_number": m_note["page_number"], "tagged_text": mt}
                )
        return attached_margins

    def append_table_caption_block(
        self,
        blk: dict[str, Any],
        p_blocks: list[dict[str, Any]],
        b_idx: int,
        next_tbl_prose: dict[str, Any] | None,
        tagged_with_notes: str,
    ) -> None:
        pnum = int(blk["page_number"])
        open_end_p = int(self.open_paragraph["end_page"]) if self.open_paragraph is not None else pnum - 1
        pjoin = (self.assembler.cont_map.get(f"{open_end_p:04d}_{pnum:04d}", {}).get("prose_join")) or {}
        if not should_defer_mid_sentence_table(self.open_paragraph, p_blocks, b_idx, next_tbl_prose, pjoin=pjoin):
            self.flush_paragraph()
        self.flush_table()
        if is_bare_column_head(str(blk.get("plain_text") or "")):
            self.discarded.append({"block_id": blk["block_id"], "reason": "column_head"})
            return
        extra_cap_ids = ([blk["right_block_id"]] if blk.get("right_block_id") else []) + list(
            blk.get("right_block_ids") or []
        )
        cap_plain = strip_footnote_callouts_plain(blk["tagged_text"]) or blk["plain_text"]
        self.pending_titles.append(
            {
                "block_ids": [blk["block_id"], *extra_cap_ids],
                "page_number": pnum,
                "plain": re.sub(r"\s*\n+\s*", " ", cap_plain).strip(),
                "tagged": re.sub(r"\s*\n+\s*", " ", tagged_with_notes).strip(),
            }
        )

    def append_table_row_block(
        self,
        blk: dict[str, Any],
        p_blocks: list[dict[str, Any]],
        b_idx: int,
        next_tbl_prose: dict[str, Any] | None,
        attached_margins: list[dict[str, Any]],
    ) -> None:
        bid, pnum = blk["block_id"], int(blk["page_number"])
        folio_label = self.assembler.folio_by_page.get(pnum, str(pnum))
        open_end_p = int(self.open_paragraph["end_page"]) if self.open_paragraph is not None else pnum - 1
        pjoin = (self.assembler.cont_map.get(f"{open_end_p:04d}_{pnum:04d}", {}).get("prose_join")) or {}
        defer_tbl = bool(self.open_table and self.open_table.get("_defer_after_paragraph")) or (
            self.open_table is None
            and should_defer_mid_sentence_table(self.open_paragraph, p_blocks, b_idx, next_tbl_prose, pjoin=pjoin)
        )
        if not defer_tbl:
            self.flush_paragraph()
        row_cells = self.build_cells(blk)
        role = blk.get("table_role") or "data"
        row_end_page = int(blk.get("end_page") or pnum)
        if (
            self.open_table is not None
            and role in {"header", "subheader"}
            and bool(self.open_table["body_rows"])
            and pnum > int(self.open_table["start_page"])
            and tuple(str(c.get("plain_text") or "").strip().lower() for c in row_cells)
            in {
                tuple(str(c.get("plain_text") or "").strip().lower() for c in (h.get("cells") or []))
                for h in self.open_table["header_rows"]
            }
        ):
            self.discarded.append({"block_id": bid, "reason": "repeated_table_header"})
            self.reconcile_hdr(blk)
            self.open_table["end_page"] = max(int(self.open_table["end_page"]), row_end_page)
            if attached_margins:
                self.open_table.setdefault("margin_notes", []).extend(attached_margins)
            return

        if self.open_table is None:
            self.open_table = {
                "kind": "table",
                "caption": " — ".join(t["plain"] for t in self.pending_titles) or None,
                "caption_tagged": " — ".join(t["tagged"] for t in self.pending_titles) or None,
                "caption_block_ids": [i for t in self.pending_titles for i in t["block_ids"]],
                "start_page": pnum,
                "end_page": row_end_page,
                "column_count": sum(int(c.get("colspan") or 1) for c in row_cells),
                "header_rows": [],
                "body_rows": [],
                "margin_notes": list(attached_margins),
                **({"spread_layout": blk["spread_layout"]} if blk.get("spread_layout") else {}),
                **({"_defer_after_paragraph": True} if defer_tbl else {}),
            }
            self.pending_titles.clear()
        else:
            if attached_margins:
                self.open_table.setdefault("margin_notes", []).extend(attached_margins)
            if (
                pnum > int(self.open_table["start_page"])
                and pnum not in self.assembler.emitted_page_anchors
                and row_cells
            ):
                self.assembler.emitted_page_anchors.add(pnum)
                lead_tt = str(row_cells[0].get("tagged_text") or "").lstrip()
                ftag = f"[[FOLIO:{pnum}:{folio_label}]]"
                row_cells[0] = {**row_cells[0], "tagged_text": f"{ftag} {lead_tt}" if lead_tt else ftag}
            self.open_table["end_page"] = max(int(self.open_table["end_page"]), row_end_page)
            self.open_table["column_count"] = max(
                self.open_table["column_count"], sum(int(c.get("colspan") or 1) for c in row_cells)
            )

        is_body_group_divider = False
        if role == "subheader" and self.open_table["header_rows"] and not self.open_table["body_rows"]:
            non_empty_idxs = [i for i, c in enumerate(row_cells) if str(c.get("plain_text") or "").strip()]
            if len(row_cells) == 1 or (
                len(row_cells) >= 3
                and all(int(c.get("colspan") or 1) == 1 for c in row_cells)
                and non_empty_idxs
                and max(non_empty_idxs) <= 1
                and sum(1 for c in row_cells[2:] if not str(c.get("plain_text") or "").strip()) >= 2
            ):
                is_body_group_divider = True

        row_obj: dict[str, Any] = {"block_id": bid, "page_number": pnum, "role": role, "cells": row_cells}
        if blk.get("right_block_id"):
            row_obj["right_block_id"] = blk["right_block_id"]
        if blk.get("right_block_ids"):
            row_obj["right_block_ids"] = list(blk["right_block_ids"])
        if role in {"header", "subheader"} and not self.open_table["body_rows"] and not is_body_group_divider:
            self.open_table["header_rows"].append(row_obj)
        else:
            self.open_table["body_rows"].append(row_obj)

    def append_heading_block(
        self, blk: dict[str, Any], spec_kind: str, p_blocks: list[dict[str, Any]], tagged_with_notes: str
    ) -> None:
        self.flush_paragraph()
        raw_h = str(blk.get("plain_text") or "").strip()
        in_toc_or_idx = spec_kind in {"contents", "toc", "index"} or any(
            b.get("type") in {"toc_entry", "index_entry"} for b in p_blocks
        )
        if in_toc_or_idx and not any(ch.isdigit() for ch in raw_h) and is_bare_column_head(raw_h):
            self.discarded.append({"block_id": str(blk["block_id"]), "reason": "column_head"})
            return
        h_node: dict[str, Any] = {
            "kind": "heading",
            "block_id": blk["block_id"],
            "page_number": int(blk["page_number"]),
            "level": max(1, min(3, int(blk.get("heading_level") or 2))),
            "tagged_text": tagged_with_notes,
            "plain_text": blk["plain_text"],
        }
        if blk.get("right_block_id"):
            h_node["right_block_id"] = blk["right_block_id"]
        if blk.get("right_block_ids"):
            h_node["right_block_ids"] = list(blk["right_block_ids"])
        self.nodes.append(h_node)

    def append_illustration_block(
        self,
        blk: dict[str, Any],
        p_blocks: list[dict[str, Any]],
        b_idx: int,
        plate_only_open_leaf: bool,
        dropped_repeated_headers: set[str],
        plate_caption_map: dict[str, list[dict[str, Any]]] | None,
        extra_fig_margins: list[dict[str, Any]] | None = None,
    ) -> None:
        asm = self.assembler
        bid, pnum = blk["block_id"], int(blk["page_number"])
        folio_label = asm.folio_by_page.get(pnum, str(pnum))
        defer_figure = plate_only_open_leaf or (
            self.open_paragraph is not None
            and self.open_paragraph.get("kind") in {"paragraph", "blockquote"}
            and ends_incomplete_prose(self.open_paragraph["tagged_text"])
        )
        if not defer_figure:
            self.flush_paragraph()
        adj_cap_blks, adj_cap_blk = select_adjacent_figure_captions(
            p_blocks=p_blocks,
            b_idx=b_idx,
            bid=bid,
            consumed_caption_ids=self.consumed_caption_ids,
            dropped_repeated_headers=dropped_repeated_headers,
            plate_caption_map=plate_caption_map,
        )
        if extra_fig_margins:
            unclaimed_m = [m for m in extra_fig_margins if m["block_id"] not in self.consumed_caption_ids]
            if unclaimed_m:
                adj_cap_blks = [*adj_cap_blks, *unclaimed_m]
        if is_decorative_printer_ornament(
            blk, page_number=pnum, page_count=asm.page_count, has_adjacent_caption=bool(adj_cap_blks)
        ):
            self.flush_paragraph()
            self.discarded.append({"block_id": bid, "reason": "printer_ornament"})
            return
        asm.figure_counter += 1
        fig_node = build_figure_node(
            blk=blk,
            fig_id=f"fig-{asm.figure_counter:03d}",
            pnum=pnum,
            folio_label=folio_label,
            p_blocks=p_blocks,
            b_idx=b_idx,
            adj_cap_blks=adj_cap_blks,
            adj_cap_blk=adj_cap_blk,
            pending_titles=self.pending_titles,
            consumed_caption_ids=self.consumed_caption_ids,
            attach_note_refs_fn=self.link_notes,
            cell_joined_counts=asm.cell_joined_counts,
            cell_hyphen_counts=asm.cell_hyphen_counts,
            pages_by_num=asm.pages_by_num,
            source_pdf_path=asm.source_pdf_path,
            figures_out_dir=asm.figures_out_dir,
            resolved_run_dir=asm.resolved_run_dir,
        )
        (self.pending_deferred_nodes if defer_figure else self.nodes).append(fig_node)
        asm.figures_index.append(fig_node)

    def append_index_entry_block(
        self, blk: dict[str, Any], tagged_with_notes: str, active_p_blocks: list[dict[str, Any]]
    ) -> None:
        self.flush_paragraph()
        bid, pnum = blk["block_id"], int(blk["page_number"])
        folio_label = self.assembler.folio_by_page.get(pnum, str(pnum))
        idx_lines_tagged = "\n".join(split_tagged_lines(tagged_with_notes))
        idx_plain = str(blk.get("plain_text") or "")
        if not (
            self.nodes
            and self.nodes[-1].get("kind") == "index_entry"
            and is_index_entry_continuation(self.nodes[-1], idx_plain)
        ):
            self.nodes.append(
                {
                    "kind": "index_entry",
                    "block_id": bid,
                    "page_number": pnum,
                    "printed_folio": folio_label,
                    "tagged_text": idx_lines_tagged,
                    "plain_text": blk["plain_text"],
                }
            )
            return
        prev_idx = self.nodes[-1]
        folio_seam = ""
        if (
            active_p_blocks
            and active_p_blocks[0]["block_id"] == bid
            and pnum > int(prev_idx.get("page_number") or pnum)
            and pnum not in self.assembler.emitted_page_anchors
        ):
            self.assembler.emitted_page_anchors.add(pnum)
            folio_seam = f"[[FOLIO:{pnum}:{folio_label}]] "
        merge_index_entry_continuation(
            prev_idx, bid=bid, idx_plain=idx_plain, idx_lines_tagged=idx_lines_tagged, folio_seam=folio_seam
        )

    def append_prose_block(
        self,
        blk: dict[str, Any],
        b_idx: int,
        tagged_with_notes: str,
        attached_margins: list[dict[str, Any]],
        page_lead_id: str | None,
        prev_sec_page: int | None,
        blocks_by_page: dict[int, list[dict[str, Any]]],
    ) -> None:
        asm = self.assembler
        bid, btype, pnum = blk["block_id"], blk["type"], int(blk["page_number"])
        folio_label = asm.folio_by_page.get(pnum, str(pnum))
        open_end_p = int(self.open_paragraph["end_page"]) if self.open_paragraph is not None else pnum - 1
        pjoin = (asm.cont_map.get(f"{open_end_p:04d}_{pnum:04d}", {}).get("prose_join")) or {}
        intervening_clean = intervening_clean_for_open(self.open_paragraph, pnum, blocks_by_page, asm.pages_by_num)
        logical_adj = bool(
            self.open_paragraph is not None
            and prev_sec_page is not None
            and int(self.open_paragraph["end_page"]) == prev_sec_page
        )
        should_join = (page_lead_id == bid) and can_join_open_paragraph(
            self.open_paragraph, blk, pjoin, pnum, intervening_clean=intervening_clean, logical_adjacent=logical_adj
        )
        _, prev_plain_check, _ = parse_tagged_text(
            re.sub(r"\[\[NOTE:[^\]]+\]\]|\[\[FOLIO:[^\]]+\]\]", "", self.open_paragraph["tagged_text"])
            if self.open_paragraph is not None
            else ""
        )
        same_page_margin_join = (
            self.open_paragraph is not None
            and b_idx > 0
            and self.open_paragraph["end_page"] == pnum
            and self.open_paragraph["kind"] == "paragraph"
            and btype == "body"
            and bool(prev_plain_check.rstrip())
            and (
                (
                    bool(attached_margins)
                    and allows_uppercase_margin_seam_join(prev_plain_check, str(blk.get("plain_text") or ""))
                )
                or is_syntactic_prose_continuation(self.open_paragraph["tagged_text"], str(blk.get("plain_text") or ""))
            )
        )
        bb_x0 = int(blk["bbox"][0]) if isinstance(blk.get("bbox"), list) and len(blk["bbox"]) == 4 else None
        if same_page_margin_join and self.open_paragraph is not None:
            self.open_paragraph["tagged_text"] = join_boundary_tagged_pair(
                self.open_paragraph["tagged_text"],
                tagged_with_notes,
                separator=" ",
                joined_counts=asm.cell_joined_counts,
                hyphen_counts=asm.cell_hyphen_counts,
            )
            self.open_paragraph["block_ids"].append(bid)
            self.open_paragraph["margin_notes"].extend(attached_margins)
            self.open_paragraph["_last_continues"] = bool(blk.get("continues_to_next"))
            if bb_x0 is not None:
                self.open_paragraph["_last_x0"] = bb_x0
        elif should_join and self.open_paragraph is not None:
            asm.emitted_page_anchors.add(pnum)
            self.open_paragraph["tagged_text"] = join_boundary_tagged_pair(
                self.open_paragraph["tagged_text"],
                tagged_with_notes,
                separator=f" [[FOLIO:{pnum}:{folio_label}]] ",
                explicit_action=blk.get("join_hyphen_override") or pjoin.get("hyphen_action"),
                joined_counts=asm.cell_joined_counts,
                hyphen_counts=asm.cell_hyphen_counts,
            )
            self.open_paragraph["end_page"] = pnum
            self.open_paragraph["block_ids"].append(bid)
            self.open_paragraph["margin_notes"].extend(attached_margins)
            self.open_paragraph["_last_continues"] = bool(blk.get("continues_to_next"))
            if bb_x0 is not None:
                self.open_paragraph["_last_x0"] = bb_x0
        else:
            self.flush_paragraph()
            node_kind = btype if btype in {"blockquote", "imprint", "list_item"} else "paragraph"
            self.open_paragraph = {
                "kind": node_kind,
                "block_ids": [bid],
                "page_number": pnum,
                "end_page": pnum,
                "printed_folio": folio_label,
                "tagged_text": tagged_with_notes,
                "margin_notes": list(attached_margins),
                "_last_continues": bool(blk.get("continues_to_next")),
                **({"_last_x0": bb_x0} if bb_x0 is not None else {}),
            }


@dataclass(slots=True)
class BookSectionAssembler:
    clean_blocks: list[dict[str, Any]]
    corrected_blocks: list[dict[str, Any]]
    pages_by_num: dict[int, dict[str, Any]]
    folio_by_page: dict[int, str]
    page_count: int
    rh_context: tuple[frozenset[str], frozenset[int]]
    cont_map: dict[str, Any]
    spread_pairs: set[tuple[int, int]]
    fn_container_plan: FootnoteContainerPlan
    global_footnotes: list[dict[str, Any]]
    global_note_id_by_block_id: dict[str, str]
    cell_joined_counts: Counter[str]
    cell_hyphen_counts: Counter[str]
    source_pdf_path: str | Path | None = None
    figures_out_dir: str | Path | None = None
    resolved_run_dir: Path | None = None
    tables_index: list[dict[str, Any]] = field(default_factory=list)
    figures_index: list[dict[str, Any]] = field(default_factory=list)
    table_counter: int = 0
    figure_counter: int = 0
    claimed_global_notes: set[str] = field(default_factory=set)
    all_fail_pages: list[int] = field(default_factory=list)
    claimed_fail_pages: set[int] = field(default_factory=set)
    emitted_fail_pages: set[int] = field(default_factory=set)
    emitted_page_anchors: set[int] = field(default_factory=set)

    def _slice_section_blocks_and_pages(
        self,
        sec_idx: int,
        spec: dict[str, Any],
        section_specs: list[dict[str, Any]],
    ) -> tuple[int, int, list[dict[str, Any]], list[int]]:
        start_p = int(spec["start_page"])
        end_p = int(spec["end_page"])

        if "block_segments" in spec:
            sec_blocks = [b for (si, ei) in spec["block_segments"] for b in self.clean_blocks[si:ei]]
            ordered_pages = list(dict.fromkeys(int(b["page_number"]) for b in sec_blocks))
            if ordered_pages:
                start_p, end_p = ordered_pages[0], ordered_pages[-1]
            present_set = set(ordered_pages)
        elif "start_block_idx" in spec and "end_block_idx" in spec:
            si, ei = rebalance_orphan_boundary_margins(
                self.clean_blocks, int(spec["start_block_idx"]), int(spec["end_block_idx"]), sec_idx, section_specs
            )
            sec_blocks = list(self.clean_blocks[si:ei])
            present_pages = sorted({int(b["page_number"]) for b in sec_blocks})
            if present_pages:
                start_p = present_pages[0]
                end_p = max(end_p, present_pages[-1]) if sec_idx == len(section_specs) else present_pages[-1]
            present_set = set(present_pages)
        else:
            sec_blocks = [b for b in self.clean_blocks if start_p <= int(b["page_number"]) <= end_p]
            present_set = set(range(start_p, end_p + 1))

        if "block_segments" in spec:
            seg_ranges = [(int(seg["start_page"]), int(seg["end_page"])) for seg in (spec.get("segments") or [])]
            sec_fail_pages = [
                fp
                for fp in self.all_fail_pages
                if fp not in self.claimed_fail_pages and any(sp <= fp <= ep for (sp, ep) in seg_ranges)
            ]
        elif sec_idx < len(section_specs):
            nxt_spec = section_specs[sec_idx]
            if "start_block_idx" in nxt_spec and int(nxt_spec["start_block_idx"]) < len(self.clean_blocks):
                next_sec_first_p = int(self.clean_blocks[int(nxt_spec["start_block_idx"])]["page_number"])
            else:
                next_sec_first_p = int(nxt_spec["start_page"])
            sec_fail_pages = [
                fp for fp in self.all_fail_pages if fp not in self.claimed_fail_pages and fp < next_sec_first_p
            ]
        else:
            sec_fail_pages = [fp for fp in self.all_fail_pages if fp not in self.claimed_fail_pages]
        self.claimed_fail_pages.update(sec_fail_pages)
        if sec_fail_pages and "block_segments" not in spec:
            start_p = min(start_p, min(sec_fail_pages))
            end_p = max(end_p, max(sec_fail_pages))

        if "block_segments" in spec:
            seg_pages_ordered: list[int] = []
            seen_seg_p: set[int] = set()
            fail_set = set(sec_fail_pages)
            for (si, ei), seg in zip(spec["block_segments"], spec.get("segments") or [], strict=False):
                seg_p_from_blks = list(dict.fromkeys(int(b["page_number"]) for b in self.clean_blocks[si:ei]))
                seg_lo = int(seg.get("start_page") or (seg_p_from_blks[0] if seg_p_from_blks else start_p))
                seg_hi = int(seg.get("end_page") or (seg_p_from_blks[-1] if seg_p_from_blks else end_p))
                extra_fail = [fp for fp in sorted(fail_set) if seg_lo <= fp <= seg_hi]
                merged_seg_p = sorted({*seg_p_from_blks, *extra_fail}) if extra_fail else seg_p_from_blks
                for sp_p in merged_seg_p:
                    if sp_p in self.pages_by_num and sp_p not in seen_seg_p:
                        seen_seg_p.add(sp_p)
                        seg_pages_ordered.append(sp_p)
            sec_pages = seg_pages_ordered
        elif "start_block_idx" in spec and "end_block_idx" in spec:
            fail_set = set(sec_fail_pages)
            sec_pages = [
                p
                for p in range(start_p, end_p + 1)
                if p in self.pages_by_num
                and (p in present_set or p in fail_set or self.pages_by_num[p].get("status") == "fail_closed")
            ]
        else:
            sec_pages = [p for p in range(start_p, end_p + 1) if p in self.pages_by_num]

        return start_p, end_p, sec_blocks, sec_pages

    def _prepare_page_boundary(
        self,
        st: _SectionState,
        *,
        pnum: int,
        cur_sec_idx: int,
        folio_label: str,
        sec_pages: list[int],
        active_p_blocks: list[dict[str, Any]],
        blocks_by_page: dict[int, list[dict[str, Any]]],
        prev_sec_page: int | None,
    ) -> tuple[bool, dict[str, list[dict[str, Any]]] | None, bool, dict[str, Any] | None, str | None]:
        is_plate_leaf, plate_caption_map = prepare_plate_leaf(
            active_p_blocks, pages_by_num=self.pages_by_num, pnum=pnum, page_count=self.page_count
        )
        if not active_p_blocks:
            return is_plate_leaf, plate_caption_map, False, None, None
        next_tbl_prose = (
            next_prose_after_table(sec_pages, cur_sec_idx, blocks_by_page, self.pages_by_num)
            if any(b.get("type") in {"table_row", "table_caption"} for b in active_p_blocks)
            else None
        )
        open_end = int(st.open_paragraph["end_page"]) if st.open_paragraph is not None else pnum - 1
        pjoin_top = (self.cont_map.get(f"{open_end:04d}_{pnum:04d}", {}).get("prose_join")) or {}
        first_blk = select_page_lead_block(active_p_blocks, st.open_paragraph, pjoin=pjoin_top)
        page_lead_id = first_blk["block_id"]
        intervening_clean = intervening_clean_for_open(st.open_paragraph, pnum, blocks_by_page, self.pages_by_num)
        logical_adj = bool(
            st.open_paragraph is not None
            and prev_sec_page is not None
            and int(st.open_paragraph["end_page"]) == prev_sec_page
        )
        joins_prev = (not is_plate_leaf) and can_join_open_paragraph(
            st.open_paragraph,
            first_blk,
            pjoin_top,
            pnum,
            intervening_clean=intervening_clean,
            logical_adjacent=logical_adj,
        )
        continues_open_table = st.open_table is not None and first_blk.get("type") == "table_row"
        joins_prev_index = (
            st.open_paragraph is None
            and st.open_table is None
            and not st.pending_deferred_nodes
            and bool(st.nodes and st.nodes[-1].get("kind") == "index_entry")
            and first_blk.get("type") == "index_entry"
            and is_index_entry_continuation(st.nodes[-1], str(first_blk.get("plain_text") or ""))
        )
        plate_only_open_leaf = is_deferred_open_leaf(
            st.open_paragraph, active_p_blocks, is_plate_leaf=is_plate_leaf, next_page_prose=next_tbl_prose
        )
        if not (continues_open_table or joins_prev_index):
            if plate_only_open_leaf:
                if pnum not in self.emitted_page_anchors:
                    self.emitted_page_anchors.add(pnum)
                    st.pending_deferred_nodes.append(
                        {"kind": "page_anchor", "page_number": pnum, "printed_folio": folio_label}
                    )
            elif not joins_prev:
                st.flush_paragraph()
                st.flush_table()
                if pnum not in self.emitted_page_anchors:
                    self.emitted_page_anchors.add(pnum)
                    st.nodes.append({"kind": "page_anchor", "page_number": pnum, "printed_folio": folio_label})
        return is_plate_leaf, plate_caption_map, plate_only_open_leaf, next_tbl_prose, page_lead_id

    def assemble_section(
        self,
        sec_idx: int,
        spec: dict[str, Any],
        section_specs: list[dict[str, Any]],
    ) -> dict[str, Any]:
        sec_id = f"sec-{sec_idx:02d}"
        slug = slugify_section(f"{sec_idx:02d}-{spec['title']}")
        start_p, end_p, sec_blocks, sec_pages = self._slice_section_blocks_and_pages(sec_idx, spec, section_specs)

        sec_footnote_block_ids = {
            b["block_id"]
            for b in sec_blocks
            if b["type"] == "footnote" or b["block_id"] in self.fn_container_plan.absorbed_block_ids
        }
        if self.fn_container_plan.absorbed_block_ids:
            sec_blocks = [b for b in sec_blocks if b["block_id"] not in self.fn_container_plan.absorbed_block_ids]

        pre_spread_blocks = sec_blocks
        sec_blocks = stitch_section_horizontal_spreads(sec_blocks, all_corrected_blocks=self.corrected_blocks)
        post_spread_blocks = sec_blocks
        sec_blocks = filter_section_furniture(sec_blocks, spec=spec, rh_context=self.rh_context)

        dropped_repeated_headers = collect_dropped_table_headers(self.cont_map)
        margin_by_target = map_margin_notes(sec_blocks, self.cont_map, unrendered_ids=dropped_repeated_headers)

        blocks_by_page: dict[int, list[dict[str, Any]]] = {}
        for b in sec_blocks:
            if b["type"] not in {"footnote", "margin_note"}:
                blocks_by_page.setdefault(int(b["page_number"]), []).append(b)

        st = _SectionState(assembler=self, sec_id=sec_id, slug=slug)
        record_filtered_section_furniture(pre_spread_blocks, post_spread_blocks, sec_blocks, st.discarded)
        fig_margins_by_page = partition_unmapped_section_margins(sec_blocks, margin_by_target, st.discarded)
        prev_sec_page: int | None = None

        for cur_sec_idx, pnum in enumerate(sec_pages):
            p_meta = self.pages_by_num[pnum]
            folio_label = self.folio_by_page.get(pnum, str(pnum))

            if p_meta.get("status") == "fail_closed" and pnum not in self.emitted_fail_pages:
                st.flush_paragraph()
                st.flush_table()
                st.emit_pending_titles()
                self.emitted_fail_pages.add(pnum)
                self.emitted_page_anchors.add(pnum)
                st.nodes.append(
                    {
                        "kind": "missing_page_banner",
                        "page_number": pnum,
                        "printed_folio": folio_label,
                        "message": f"[Page {folio_label} (PDF leaf {pnum}) unavailable in machine transcription — inspect original page scan]",
                    }
                )
                prev_sec_page = pnum
                continue

            p_blocks = apply_page_ornamental_dropcaps(
                reorder_twocol_numbered_list_runs(blocks_by_page.get(pnum, [])), st.discarded
            )
            blocks_by_page[pnum] = p_blocks
            active_p_blocks = [
                b
                for b in p_blocks
                if b["block_id"] not in st.consumed_caption_ids and b["block_id"] not in dropped_repeated_headers
            ]
            is_plate_leaf, plate_caption_map, plate_only_open_leaf, next_tbl_prose, page_lead_id = (
                self._prepare_page_boundary(
                    st,
                    pnum=pnum,
                    cur_sec_idx=cur_sec_idx,
                    folio_label=folio_label,
                    sec_pages=sec_pages,
                    active_p_blocks=active_p_blocks,
                    blocks_by_page=blocks_by_page,
                    prev_sec_page=prev_sec_page,
                )
            )

            for b_idx, blk in enumerate(p_blocks):
                bid = blk["block_id"]
                if bid in st.consumed_caption_ids:
                    continue
                if bid in dropped_repeated_headers:
                    if st.open_table is not None and blk.get("type") == "table_row":
                        st.reconcile_hdr(blk)
                    if blk.get("type") in {"table_row", "table_caption", "heading"}:
                        st.discarded.append({"block_id": bid, "reason": "repeated_table_header"})
                    continue

                btype = blk["type"]
                tagged_with_notes = (
                    blk["tagged_text"] if btype in {"table_row", "illustration", "caption"} else st.link_notes(blk)
                )
                attached_margins = st.prepare_attached_margins(margin_by_target, bid)

                if btype == "table_caption":
                    st.append_table_caption_block(blk, p_blocks, b_idx, next_tbl_prose, tagged_with_notes)
                    continue
                if btype == "table_row":
                    st.append_table_row_block(blk, p_blocks, b_idx, next_tbl_prose, attached_margins)
                    continue

                st.flush_table()
                heads_figure = btype in {"illustration", "caption"} or (is_plate_leaf and is_plate_apparatus_block(blk))
                next_text = next((nb for nb in p_blocks[b_idx + 1 :] if nb.get("type") != "heading"), {})
                heads_table = btype == "heading" and next_text.get("type") in {"table_row", "table_caption"}
                if not heads_table and not (
                    heads_figure and any(nb.get("type") == "illustration" for nb in p_blocks[b_idx:])
                ):
                    st.emit_pending_titles()

                if is_plate_leaf and btype != "illustration" and is_plate_apparatus_block(blk):
                    continue

                if btype == "heading":
                    st.append_heading_block(blk, spec["kind"], p_blocks, tagged_with_notes)
                elif btype == "caption" and b_idx + 1 < len(p_blocks) and p_blocks[b_idx + 1]["type"] == "illustration":
                    continue
                elif btype == "illustration":
                    st.append_illustration_block(
                        blk,
                        p_blocks,
                        b_idx,
                        plate_only_open_leaf,
                        dropped_repeated_headers,
                        plate_caption_map,
                        fig_margins_by_page.get(pnum),
                    )
                elif btype in {"verse", "epigraph"}:
                    st.flush_paragraph()
                    st.nodes.append(
                        {
                            "kind": btype,
                            "block_id": bid,
                            "page_number": pnum,
                            "tagged_text": "\n".join(split_tagged_lines(tagged_with_notes)),
                            "margin_notes": attached_margins,
                        }
                    )
                elif btype == "toc_entry":
                    st.flush_paragraph()
                    if is_bare_column_head(str(blk.get("plain_text") or "")):
                        st.discarded.append({"block_id": bid, "reason": "column_head"})
                    else:
                        st.nodes.append(
                            {
                                "kind": "toc_entry",
                                "block_id": bid,
                                "page_number": pnum,
                                "tagged_text": tagged_with_notes,
                                "plain_text": blk["plain_text"],
                            }
                        )
                elif btype == "index_entry":
                    st.append_index_entry_block(blk, tagged_with_notes, active_p_blocks)
                else:
                    st.append_prose_block(
                        blk, b_idx, tagged_with_notes, attached_margins, page_lead_id, prev_sec_page, blocks_by_page
                    )

            prev_sec_page = pnum

        st.flush_paragraph()
        st.flush_table()
        st.emit_pending_titles()

        sec_footnotes, id_remap = finalize_section_footnotes(
            sec_id=sec_id,
            global_footnotes=self.global_footnotes,
            section_claimed_temp_nids=st.section_claimed_temp_nids,
            sec_footnote_block_ids=sec_footnote_block_ids,
            claimed_global_notes=self.claimed_global_notes,
            discarded_blocks=st.discarded,
        )
        self.table_counter, self.figure_counter = materialize_footnote_containers(
            sec_footnotes,
            sec_id=sec_id,
            slug=slug,
            folio_by_page=self.folio_by_page,
            pages_by_num=self.pages_by_num,
            attach_note_refs_fn=st.link_notes,
            build_table_cells_fn=st.build_cells,
            cell_joined_counts=self.cell_joined_counts,
            cell_hyphen_counts=self.cell_hyphen_counts,
            source_pdf_path=self.source_pdf_path,
            figures_out_dir=self.figures_out_dir,
            resolved_run_dir=self.resolved_run_dir,
            tables_index=self.tables_index,
            figures_index=self.figures_index,
            table_counter=self.table_counter,
            figure_counter=self.figure_counter,
        )
        nodes = structure_section_index_tree(st.nodes)
        preserve_ditto_subentry_source_ids(st.nodes, nodes)
        if id_remap:
            rewrite_section_note_ids(nodes, sec_footnotes, id_remap)

        sec_entry: dict[str, Any] = {
            "section_id": sec_id,
            "slug": slug,
            "kind": spec["kind"],
            "title": spec["title"],
            "start_page": start_p,
            "end_page": end_p,
            "printed_start_folio": self.folio_by_page.get(start_p, str(start_p)),
            "printed_end_folio": self.folio_by_page.get(end_p, str(end_p)),
            "nodes": nodes,
            "footnotes": sec_footnotes,
        }
        if "block_segments" in spec:
            sec_entry["page_numbers"] = sec_pages
        if st.discarded:
            sec_entry["discarded_blocks"] = st.discarded
        return sec_entry

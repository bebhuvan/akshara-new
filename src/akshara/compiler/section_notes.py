"""Footnote assembly for `BookAST`: stitching note blocks into notes, which notes a section owns, their final
ids, and links from a note to its sub-notes."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from akshara.compiler.prose_seams import ends_sentence_stop
from akshara.core.tags import extract_inline_markers, parse_tagged_text
from akshara.ir.apparatus_order import (
    FOOTNOTE_CALLOUT_CARRIERS,
    is_unnumbered_bibliographic_note,
    order_two_column_page_footnotes,
)
from akshara.ir.block_upgrades import split_note_label_markers
from akshara.ir.hyphen_policy import join_boundary_tagged_pair

# A raised printer's symbol inside a note's own text. Digits and letters are left alone: inside notes they are
# overwhelmingly raised dates, fractions and abbreviations (`Jan. ⁴`, `wᵗʰ`), not callouts (D71).
_SUB_NOTE_CALLOUT_RE = re.compile(r"<sup>\s*([*†‡§‖¶]+)\s*</sup>")
_NOTE_PAGE_TURN_RE = re.compile(r"(\[\[FNFOLIO:(\d+):[^\]]*\]\])")


LEADING_MARKER_STRIP_RE = re.compile(
    r"^\s*(?:<sup>\s*[\(\[]?\s*(?:<i>\s*)?(?:[*†‡§‖¶]+|\d+|[a-zA-Z])(?:\s*</i>)?\s*[\)\]]?\s*</sup>|"
    r"\(\s*<sup>\s*(?:[*†‡§‖¶]+|\d+|[a-zA-Z])\s*</sup>\s*\)|"
    r"\(\s*(?:<i>)?\s*(?:[*†‡§‖¶]+|\d+|[a-zA-Z])\s*(?:</i>)?\s*\)|"
    r"<i>\s*\(\s*[a-zA-Z]\s*\)\s*</i>|"
    r"<i>([a-zA-Z])</i>(?=\s+[A-Z])|"
    r"(?:[*†‡§‖¶]+|\d+\.|[a-zA-Z]\)))\s*"
)
_BRACKET_SUP_LEADING_RE = re.compile(r"^(\s*\[)\s*<sup>\s*([*†‡§‖¶]+|\d+|[a-zA-Z])\s*</sup>\s*")
_ITALIC_PAREN_LEADING_RE = re.compile(r"^(\s*<i>)\s*\(\s*([a-zA-Z])\s*\)\s*")
_COMPOUND_SYMBOL_CHARS = frozenset({"*", "†", "‡", "§", "‖", "¶"})


def strip_leading_note_marker(tagged_text: str, label: str | None) -> str:
    """Strip a footnote's own leading printed label while preserving enclosing `[...]` or `<i>...</i>` wrappers."""
    bare_lbl = str(label or "").strip("()[]").rstrip(".").casefold()
    if "," in bare_lbl:
        parts = [re.escape(p.strip()) for p in bare_lbl.split(",") if p.strip()]
        if len(parts) >= 2:
            sep_pat = r"\s*,\s*"
            joined_pat = sep_pat.join(parts)
            m_comp = re.match(
                rf"^\s*(?:<sup>\s*[\(\[]?\s*(?:<i>\s*)?{joined_pat}(?:\s*</i>)?\s*[\)\]]?\s*</sup>|"
                rf"[\(\[]?\s*{joined_pat}\s*[\)\].]?)\s*",
                tagged_text,
                re.IGNORECASE,
            )
            if m_comp:
                stripped_c = tagged_text[m_comp.end() :].strip()
                return stripped_c or tagged_text
    m_brk = _BRACKET_SUP_LEADING_RE.match(tagged_text)
    if m_brk and (not bare_lbl or m_brk.group(2).casefold() == bare_lbl):
        stripped = f"{m_brk.group(1)}{tagged_text[m_brk.end() :]}".strip()
        return stripped or tagged_text
    m_it = _ITALIC_PAREN_LEADING_RE.match(tagged_text)
    if m_it and (not bare_lbl or m_it.group(2).casefold() == bare_lbl):
        stripped = f"{m_it.group(1)}{tagged_text[m_it.end() :]}".strip()
        return stripped or tagged_text
    return LEADING_MARKER_STRIP_RE.sub("", tagged_text).strip() or tagged_text


def split_compound_callout_marker(raw_marker: str) -> tuple[list[str], str]:
    """Split comma-joined (`1, 2`) or distinct multi-symbol (`*†`) superscript callouts into `(parts, joiner)`."""
    if "," in raw_marker:
        parts = [p.strip() for p in raw_marker.split(",") if p.strip()]
        return parts, "<sup>, </sup>"
    if len(raw_marker) >= 2 and all(ch in _COMPOUND_SYMBOL_CHARS for ch in raw_marker) and len(set(raw_marker)) >= 2:
        return list(raw_marker), ""
    return [raw_marker], ""


def _tail_tagged_of_note(entry_obj: dict[str, Any]) -> str:
    raw_ch = entry_obj.get("_raw_children") or []
    if raw_ch:
        return str(raw_ch[-1].get("tagged_text") or "")
    return str(entry_obj.get("tagged_text") or "")


def _is_refuted_single_page_fn_cont(
    pnum: int,
    b: dict[str, Any],
    *,
    by_page: dict[int, list[dict[str, Any]]],
    cont_map: dict[str, Any],
    explicit_parent_by_cont: dict[str, tuple[str, str]],
) -> bool:
    if not b.get("continues_from_prev") or b.get("note_label") is not None:
        return False
    if b["block_id"] in explicit_parent_by_cont:
        return False
    pair_key = f"{pnum - 1:04d}_{pnum:04d}"
    if pair_key not in cont_map or (cont_map.get(pair_key) or {}).get("footnote_continuations"):
        return False
    prev_fns = [x for x in by_page.get(pnum - 1, []) if x.get("type") == "footnote"]
    if not prev_fns:
        return False
    prev_last_plain = str(prev_fns[-1].get("plain_text") or "").rstrip()
    cur_plain = str(b.get("plain_text") or "").lstrip()
    return bool(prev_last_plain and ends_sentence_stop(prev_last_plain) and cur_plain[:1].isupper())


def _infer_single_unclaimed_page_labels(
    by_page: dict[int, list[dict[str, Any]]],
    *,
    cont_map: dict[str, Any],
    explicit_parent_by_cont: dict[str, tuple[str, str]],
    absorbed_ids: set[str],
) -> dict[str, str]:
    inferred_single_labels: dict[str, str] = {}
    for pnum, p_blocks in by_page.items():
        callouts: list[str] = []
        labelled_set: set[str] = set()
        orphan_cands: list[dict[str, Any]] = []
        prev_type: str | None = None
        prev_fn = False
        for b in p_blocks:
            if b["block_id"] in absorbed_ids:
                continue
            bt = b["type"]
            if bt in FOOTNOTE_CALLOUT_CARRIERS:
                callouts.extend(extract_inline_markers(str(b.get("tagged_text") or "")))
            if bt != "footnote":
                prev_type = bt
                prev_fn = False
                continue
            if b.get("continues_from_prev") and not _is_refuted_single_page_fn_cont(
                pnum, b, by_page=by_page, cont_map=cont_map, explicit_parent_by_cont=explicit_parent_by_cont
            ):
                prev_fn = True
                continue
            if b.get("note_label") is not None:
                for m_lbl in split_note_label_markers(str(b["note_label"])) or (str(b["note_label"]),):
                    labelled_set.add(m_lbl)
            elif not prev_fn:
                plain_cand = str(b.get("plain_text") or "").strip()
                if not re.match(r"^\s*notes?\b\s*[.:—–\-]", plain_cand, re.IGNORECASE) and (
                    not is_unnumbered_bibliographic_note(plain_cand, prev_type) or prev_type != "table_row"
                ):
                    orphan_cands.append(b)
            prev_fn = True
        unclaimed = [c for c in dict.fromkeys(callouts) if c not in labelled_set]
        if len(unclaimed) == 1 and len(orphan_cands) == 1:
            inferred_single_labels[orphan_cands[0]["block_id"]] = unclaimed[0]
    return inferred_single_labels


def _resolve_footnote_parent_entry(
    blk: dict[str, Any],
    *,
    pnum: int,
    bid: str,
    plain: str,
    eff_label: Any,
    unlinked_note: bool,
    explicit_parent_by_cont: dict[str, tuple[str, str]],
    note_by_block_id: dict[str, dict[str, Any]],
    last_fn_on_page: dict[int, dict[str, Any]],
    prev_non_fn_type_by_page: dict[int, str | None],
    spread_right_to_left: dict[int, int],
    assembled: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, str, bool]:
    if unlinked_note:
        return None, "none", False

    eff_prev_type = "footnote" if pnum in last_fn_on_page else prev_non_fn_type_by_page.get(pnum)
    cand_same_pre = last_fn_on_page.get(pnum)
    cand_left_plain = (
        re.sub(r"</(?:i|b|sc|sup|sub|unclear)>", "", _tail_tagged_of_note(cand_same_pre)).rstrip()
        if cand_same_pre
        else ""
    )
    continues_open_same_sentence = bool(
        cand_same_pre is not None
        and cand_left_plain
        and not re.search(r"[.?!][\"'”’)\]]*$", cand_left_plain)
        and (plain[:1].islower() or re.search(r"[,;:—–\-‐(\[]$", cand_left_plain))
        and not re.match(r"^\s*(?:notes?\b\s*[.:—–\-]|n\.?\s*b\.?\b)", plain, re.IGNORECASE)
    )

    if bid in explicit_parent_by_cont and blk.get("note_label") is None:
        p_bid, hyphen_act = explicit_parent_by_cont[bid]
        cand_parent = note_by_block_id.get(p_bid)
        same_page_para_join = False
        if cand_parent is not None and int(cand_parent["page_number"]) < pnum:
            same_p_existing = last_fn_on_page.get(pnum)
            if same_p_existing is not None and int(same_p_existing["page_number"]) == pnum:
                cand_parent = same_p_existing
                same_page_para_join = True
            elif int(cand_parent["end_page"]) < pnum:
                prev_last = last_fn_on_page.get(int(cand_parent["end_page"]))
                if prev_last is not None and prev_last is not cand_parent:
                    cand_tail = re.sub(r"</(?:i|b|sc|sup|sub|unclear)>", "", _tail_tagged_of_note(cand_parent)).rstrip()
                    last_tail = re.sub(r"</(?:i|b|sc|sup|sub|unclear)>", "", _tail_tagged_of_note(prev_last)).rstrip()
                    if re.search(r"[.?!][\"'”’)\]]*$", cand_tail) and not re.search(r"[.?!][\"'”’)\]]*$", last_tail):
                        cand_parent = prev_last
        return cand_parent, hyphen_act, same_page_para_join

    if pnum in spread_right_to_left and eff_label == "*" and plain.startswith("*;"):
        cand_v = last_fn_on_page.get(spread_right_to_left[pnum])
        if cand_v is not None and cand_v.get("is_bibliographic"):
            return cand_v, "none", False

    if blk.get("continues_from_prev") and assembled and eff_label is None and pnum not in last_fn_on_page:
        prev_page_notes = [fn for fn in assembled if fn["end_page"] == pnum - 1]
        parent_entry = (
            next((fn for fn in prev_page_notes if fn.get("continues_to_next")), prev_page_notes[-1])
            if prev_page_notes
            else assembled[-1]
        )
        h_act = "drop_soft_hyphen" if _tail_tagged_of_note(parent_entry).rstrip().endswith(("-", "‐")) else "none"
        return parent_entry, h_act, False

    if (
        eff_label is None
        and pnum in last_fn_on_page
        and (continues_open_same_sentence or not is_unnumbered_bibliographic_note(plain, eff_prev_type))
    ):
        cand_same = last_fn_on_page[pnum]
        if continues_open_same_sentence or not (
            cand_same.get("is_bibliographic") and cand_left_plain.endswith(".") and plain[:1].isupper()
        ):
            return cand_same, "none", True

    if (
        eff_label is None
        and assembled
        and assembled[-1].get("continues_to_next")
        and assembled[-1]["end_page"] == pnum - 1
    ):
        parent_entry = assembled[-1]
        h_act = "drop_soft_hyphen" if _tail_tagged_of_note(parent_entry).rstrip().endswith(("-", "‐")) else "none"
        return parent_entry, h_act, False

    return None, "none", False


def _append_continuation_to_parent_note(
    parent_entry: dict[str, Any],
    blk: dict[str, Any],
    *,
    bid: str,
    pnum: int,
    folio: str,
    plain: str,
    same_page_para_join: bool,
    hyphen_act: str,
    last_bbox_by_note: dict[str, Any],
    cell_joined_counts: Counter[str] | None,
    cell_hyphen_counts: Counter[str] | None,
) -> None:
    if parent_entry.get("_raw_children"):
        parent_entry["_raw_children"].append(
            {
                **blk,
                "_as_fn_para": True,
                "_same_page_join": same_page_para_join,
                "_hyphen_action": hyphen_act,
            }
        )
        parent_entry.setdefault("_owner_block_ids", []).append(bid)
    else:
        left_txt = parent_entry["tagged_text"].rstrip()
        cont_txt = blk["tagged_text"].lstrip()
        if plain.startswith("*;") and parent_entry.get("is_bibliographic"):
            cont_txt = re.sub(r"^\s*\*\s*", "", cont_txt)
        same_page = same_page_para_join or pnum == parent_entry["end_page"]
        turn_tag = " " if same_page else f" [[FNFOLIO:{pnum}:{folio}]] "
        if same_page and starts_note_paragraph(
            last_bbox_by_note.get(parent_entry["note_id"]), blk.get("bbox"), left_txt, plain
        ):
            parent_entry["tagged_text"] = f"{left_txt}\n\n{cont_txt}"
        else:
            parent_entry["tagged_text"] = join_boundary_tagged_pair(
                left_txt,
                cont_txt,
                separator=turn_tag,
                explicit_action=hyphen_act if not same_page_para_join and hyphen_act != "none" else None,
                joined_counts=cell_joined_counts,
                hyphen_counts=cell_hyphen_counts,
            )
        parent_entry["source_block_ids"].append(bid)
    last_bbox_by_note[parent_entry["note_id"]] = blk.get("bbox")
    parent_entry["end_page"] = max(int(parent_entry["end_page"]), pnum)
    parent_entry["continues_to_next"] = bool(blk.get("continues_to_next", False))


def _attach_container_plan_extras(
    target_entry: dict[str, Any],
    anchor_bid: str,
    cur_pnum: int,
    *,
    trailing_by_fn: dict[str, list[dict[str, Any]]],
    margins_by_fn: dict[str, list[dict[str, Any]]],
    synthetic_after_fn: dict[str, list[dict[str, Any]]],
    folio_by_page: dict[int, str],
    assembled: list[dict[str, Any]],
    last_fn_on_page: dict[int, dict[str, Any]],
    last_bbox_by_note: dict[str, Any],
) -> None:
    if anchor_bid in trailing_by_fn:
        extra_ch = list(trailing_by_fn[anchor_bid])
        target_entry.setdefault("_raw_children", []).extend(extra_ch)
        target_entry["end_page"] = max(
            int(target_entry["end_page"]),
            *(int(cb["page_number"]) for cb in extra_ch),
        )
        last_bbox_by_note[target_entry["note_id"]] = extra_ch[-1].get("bbox")
    if anchor_bid in margins_by_fn:
        target_entry.setdefault("_raw_margin_notes", []).extend(margins_by_fn[anchor_bid])
    if anchor_bid in synthetic_after_fn:
        for syn in synthetic_after_fn[anchor_bid]:
            syn_id = f"tmpfn-{len(assembled) + 1:04d}"
            syn_p = int(syn["page_number"])
            syn_entry = {
                "note_id": syn_id,
                "label": str(syn["label"]),
                "match_labels": list(split_note_label_markers(str(syn["label"])) or (str(syn["label"]),)),
                "page_number": syn_p,
                "end_page": int(syn["end_page"]),
                "printed_folio": folio_by_page.get(syn_p, str(syn_p)),
                "tagged_text": "",
                "continues_to_next": False,
                "source_block_ids": [],
                "_owner_block_ids": list(syn.get("owner_block_ids") or []),
                "_raw_children": list(syn.get("children") or []),
                "linked_from_block_id": None,
                "is_bibliographic": False,
            }
            assembled.append(syn_entry)
            last_fn_on_page[cur_pnum] = syn_entry


def _absorb_cross_page_table_led_fn_continuations(
    by_page: dict[int, list[dict[str, Any]]],
    *,
    absorbed_ids: set[str],
    trailing_by_fn: dict[str, list[dict[str, Any]]],
    container_plan: Any | None,
) -> None:
    """Absorb a cross-page footnote continuation that opens directly with `table_row` blocks below a footnote rule
    when the preceding page's final footnote ended with `table_row` children and the main body prose above the rule
    continues mid-word/mid-sentence onto the following page.
    """
    plan_absorbed = getattr(container_plan, "absorbed_block_ids", None)
    for pnum, p_blks in sorted(by_page.items()):
        fns = [b for b in p_blks if b.get("type") == "footnote"]
        if not fns:
            continue
        last_fn_bid = str(fns[-1]["block_id"])
        prev_trail = trailing_by_fn.get(last_fn_bid) or []
        if not prev_trail or prev_trail[-1].get("type") != "table_row":
            continue
        nxt_non_m = [b for b in by_page.get(pnum + 1, []) if b.get("type") != "margin_note"]
        if not nxt_non_m or any(b.get("type") == "footnote" for b in nxt_non_m):
            continue
        tbl_i = next((i for i, b in enumerate(nxt_non_m) if b.get("type") == "table_row"), None)
        if tbl_i is None or tbl_i < 1 or not all(b.get("type") == "body" for b in nxt_non_m[:tbl_i]):
            continue
        lead_body_last = nxt_non_m[tbl_i - 1]
        first_tbl = nxt_non_m[tbl_i]
        lb_bb = lead_body_last.get("bbox") or [0, 0, 1000, 1000]
        ft_bb = first_tbl.get("bbox") or [0, 0, 1000, 1000]
        if int(lb_bb[3]) >= 480 or int(ft_bb[1]) - int(lb_bb[3]) < 25:
            continue
        lead_plain = str(lead_body_last.get("plain_text") or "").rstrip()
        p2_non_m = [b for b in by_page.get(pnum + 2, []) if b.get("type") != "margin_note"]
        p2_continues = bool(p2_non_m and p2_non_m[0].get("type") == "body" and p2_non_m[0].get("continues_from_prev"))
        if not (lead_plain.endswith(("-", "‐")) or lead_body_last.get("continues_to_next") or p2_continues):
            continue
        tail_slice = nxt_non_m[tbl_i:]
        if not all(b.get("type") in {"table_row", "body", "verse", "blockquote"} for b in tail_slice):
            continue
        for tb in tail_slice:
            tbid = str(tb["block_id"])
            absorbed_ids.add(tbid)
            if isinstance(plan_absorbed, set):
                plan_absorbed.add(tbid)
            if tb.get("type") in {"body", "verse", "blockquote"}:
                prev_trail.append({**tb, "_as_fn_para": True})
            else:
                prev_trail.append(tb)


def assemble_global_footnotes(
    clean_blocks: list[dict[str, Any]],
    cont_map: dict[str, Any],
    folio_by_page: dict[int, str],
    spread_pairs: set[tuple[int, int]],
    *,
    cell_joined_counts: Counter[str] | None = None,
    cell_hyphen_counts: Counter[str] | None = None,
    container_plan: Any | None = None,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Stitch cross-page, 2-column, same-page multi-paragraph, bibliographic, and 1-to-1 inferred footnotes."""
    explicit_parent_by_cont: dict[str, tuple[str, str]] = {}
    for pair_data in cont_map.values():
        for fc in pair_data.get("footnote_continuations") or []:
            explicit_parent_by_cont[fc["continuation_footnote_id"]] = (
                fc["parent_footnote_id"],
                fc.get("hyphen_action", "none"),
            )

    by_page: dict[int, list[dict[str, Any]]] = {}
    for b in clean_blocks:
        by_page.setdefault(int(b["page_number"]), []).append(b)
    for pnum in list(by_page):
        by_page[pnum] = order_two_column_page_footnotes(by_page[pnum])
    ordered_fn_blocks = [b for p in sorted(by_page) for b in by_page[p]]

    absorbed_ids: set[str] = set(getattr(container_plan, "absorbed_block_ids", ()) or ())
    leading_by_fn: dict[str, list[dict[str, Any]]] = dict(getattr(container_plan, "leading_by_fn_bid", {}) or {})
    trailing_by_fn: dict[str, list[dict[str, Any]]] = {
        k: list(v) for k, v in (getattr(container_plan, "trailing_by_fn_bid", {}) or {}).items()
    }
    _absorb_cross_page_table_led_fn_continuations(
        by_page,
        absorbed_ids=absorbed_ids,
        trailing_by_fn=trailing_by_fn,
        container_plan=container_plan,
    )
    synthetic_after_fn: dict[str, list[dict[str, Any]]] = dict(
        getattr(container_plan, "synthetic_fn_after_bid", {}) or {}
    )
    margins_by_fn: dict[str, list[dict[str, Any]]] = dict(getattr(container_plan, "margin_notes_by_fn_bid", {}) or {})

    inferred_single_labels = _infer_single_unclaimed_page_labels(
        by_page,
        cont_map=cont_map,
        explicit_parent_by_cont=explicit_parent_by_cont,
        absorbed_ids=absorbed_ids,
    )
    spread_right_to_left = {pr: pl for pl, pr in spread_pairs}

    assembled: list[dict[str, Any]] = []
    note_by_block_id: dict[str, dict[str, Any]] = {}
    note_id_by_block_id: dict[str, str] = {}
    prev_non_fn_type_by_page: dict[int, str | None] = {}
    last_fn_on_page: dict[int, dict[str, Any]] = {}
    last_bbox_by_note: dict[str, Any] = {}

    for blk in ordered_fn_blocks:
        pnum = int(blk["page_number"])
        if blk["block_id"] in absorbed_ids:
            continue
        if blk["type"] != "footnote":
            prev_non_fn_type_by_page[pnum] = blk["type"]
            continue

        bid = blk["block_id"]
        folio = folio_by_page.get(pnum, str(pnum))
        plain = str(blk.get("plain_text") or "").strip()
        unlinked_note = bool(blk.get("unlinked_note"))
        eff_label = None if unlinked_note else blk.get("note_label") or inferred_single_labels.get(bid)

        parent_entry, hyphen_act, same_page_para_join = _resolve_footnote_parent_entry(
            blk,
            pnum=pnum,
            bid=bid,
            plain=plain,
            eff_label=eff_label,
            unlinked_note=unlinked_note,
            explicit_parent_by_cont=explicit_parent_by_cont,
            note_by_block_id=note_by_block_id,
            last_fn_on_page=last_fn_on_page,
            prev_non_fn_type_by_page=prev_non_fn_type_by_page,
            spread_right_to_left=spread_right_to_left,
            assembled=assembled,
        )

        if parent_entry is not None:
            _append_continuation_to_parent_note(
                parent_entry,
                blk,
                bid=bid,
                pnum=pnum,
                folio=folio,
                plain=plain,
                same_page_para_join=same_page_para_join,
                hyphen_act=hyphen_act,
                last_bbox_by_note=last_bbox_by_note,
                cell_joined_counts=cell_joined_counts,
                cell_hyphen_counts=cell_hyphen_counts,
            )
            note_by_block_id[bid] = parent_entry
            note_id_by_block_id[bid] = parent_entry["note_id"]
            last_fn_on_page[pnum] = parent_entry
            _attach_container_plan_extras(
                parent_entry,
                bid,
                pnum,
                trailing_by_fn=trailing_by_fn,
                margins_by_fn=margins_by_fn,
                synthetic_after_fn=synthetic_after_fn,
                folio_by_page=folio_by_page,
                assembled=assembled,
                last_fn_on_page=last_fn_on_page,
                last_bbox_by_note=last_bbox_by_note,
            )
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
        body_tagged = strip_leading_note_marker(blk["tagged_text"], eff_label)
        entry: dict[str, Any] = {
            "note_id": temp_id,
            "label": label,
            "match_labels": match_labels,
            "page_number": pnum,
            "end_page": pnum,
            "printed_folio": folio,
            "tagged_text": "" if bid in leading_by_fn else body_tagged,
            "continues_to_next": bool(blk.get("continues_to_next", False)),
            "source_block_ids": [] if bid in leading_by_fn else [bid],
            "linked_from_block_id": None,
            "is_bibliographic": is_biblio,
        }
        if bid in leading_by_fn:
            entry["_owner_block_ids"] = [bid]
            entry["_raw_children"] = [*leading_by_fn[bid], {**blk, "_as_fn_para": True, "tagged_text": body_tagged}]
        assembled.append(entry)
        note_by_block_id[bid] = entry
        note_id_by_block_id[bid] = temp_id
        last_fn_on_page[pnum] = entry
        last_bbox_by_note[temp_id] = blk.get("bbox")
        _attach_container_plan_extras(
            entry,
            bid,
            pnum,
            trailing_by_fn=trailing_by_fn,
            margins_by_fn=margins_by_fn,
            synthetic_after_fn=synthetic_after_fn,
            folio_by_page=folio_by_page,
            assembled=assembled,
            last_fn_on_page=last_fn_on_page,
            last_bbox_by_note=last_bbox_by_note,
        )

    for fn_entry in assembled:
        fn_entry["tagged_text"], _, _ = parse_tagged_text(fn_entry["tagged_text"])
    return assembled, note_id_by_block_id


def starts_note_paragraph(prev_bbox: Any, cur_bbox: Any, left_plain: str, right_plain: str) -> bool:
    """A second block of the same note on the same page, set directly below the first in the same column,
    starts a new paragraph of that note (D72): a further paragraph, or a quotation or verse set off after a
    colon. A block at the top of the next column, one that opens in lowercase, or one after a comma,
    semicolon, bracket or hyphen carries on the same paragraph, as before.
    """
    left = re.sub(r"<[^>]+>", "", left_plain).rstrip()
    if not right_plain[:1] or right_plain[:1].islower() or not left or left[-1] in ",;([-‐":
        return False
    if not (isinstance(prev_bbox, list) and isinstance(cur_bbox, list) and len(prev_bbox) == len(cur_bbox) == 4):
        return False
    p_x0, _, p_x1, p_y1 = (int(v) for v in prev_bbox)
    c_x0, c_y0, c_x1, _ = (int(v) for v in cur_bbox)
    overlap = min(p_x1, c_x1) - max(p_x0, c_x0)
    # Any overlap: a short line ("Or consider :") above an indented verse is still the same column (D73).
    return overlap > 0 and c_y0 >= p_y1 - 15


def finalize_section_footnotes(
    *,
    sec_id: str,
    global_footnotes: list[dict[str, Any]],
    section_claimed_temp_nids: list[str],
    sec_footnote_block_ids: set[str],
    claimed_global_notes: set[str],
    discarded_blocks: list[dict[str, str]] | None = None,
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

    for parent in list(chosen):
        for sub in link_sub_note_callouts(parent, global_footnotes, claimed_global_notes):
            chosen.append(sub)
            claimed_global_notes.add(sub["note_id"])

    for fn in global_footnotes:
        t_nid = fn["note_id"]
        if t_nid in claimed_global_notes:
            continue
        owner_ids = [*fn["source_block_ids"], *(fn.get("_owner_block_ids") or [])]
        if fn.get("suppressed_duplicate"):
            if discarded_blocks is not None and any(b in sec_footnote_block_ids for b in owner_ids):
                claimed_global_notes.add(t_nid)
                for bid in owner_ids:
                    if bid in sec_footnote_block_ids:
                        discarded_blocks.append({"block_id": str(bid), "reason": "suppressed_duplicate_footnote"})
            continue
        if fn["linked_from_block_id"] is None and any(b in sec_footnote_block_ids for b in owner_ids):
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
            k: v
            for k, v in fn.items()
            if k not in {"is_bibliographic", "match_labels", "suppressed_duplicate", "_owner_block_ids"}
        }
        clean_copy["note_id"] = final_id
        clean_copy["is_unlinked"] = is_unlinked
        out_notes.append(clean_copy)
    return out_notes, id_remap


def link_sub_note_callouts(
    parent: dict[str, Any], global_footnotes: list[dict[str, Any]], claimed_global_notes: set[str]
) -> list[dict[str, Any]]:
    """Link the symbol callouts printed inside a note to the sub-notes printed below it on the same page
    (india-what-can-it-teach-us pp. 114-115, 153: note 1 cites `*`, `†`, `‡`, `§`). A target must carry the
    callout's mark, sit on the page where the callout is printed, come after the parent, and be linked from
    nowhere else; anything else stays as printed. Rewrites `parent["tagged_text"]`; returns the new targets.
    """
    order = {id(fn): i for i, fn in enumerate(global_footnotes)}
    if id(parent) not in order or "<sup>" not in parent["tagged_text"]:
        return []
    linked: list[dict[str, Any]] = []
    occurrences: dict[str, int] = {}
    # A note never cites its own mark: "[* The …]" (people-of-india) and "districts marked *" (naoroji-1887
    # p. 437) name it. Found by the second reader of D71; no book is hit today.
    own_marks = {str(m).strip("[]().") for m in (parent.get("match_labels") or [parent["label"]])}

    def _target(marker: str, page: int) -> dict[str, Any] | None:
        if marker in own_marks:
            return None
        cands = [
            fn
            for fn in global_footnotes
            if order[id(fn)] > order[id(parent)]
            and int(fn["page_number"]) == page
            and marker in (fn.get("match_labels") or [fn["label"]])
            and (fn in linked or (fn["linked_from_block_id"] is None and fn["note_id"] not in claimed_global_notes))
            and not fn.get("suppressed_duplicate")
        ]
        return next((fn for fn in cands if fn not in linked), cands[0] if cands else None)

    pieces = _NOTE_PAGE_TURN_RE.split(parent["tagged_text"])
    page = int(parent["page_number"])
    out: list[str] = []
    idx = 0
    while idx < len(pieces):
        if idx % 3 == 1:
            out.append(pieces[idx])
            page = int(pieces[idx + 1])
            idx += 2
            continue

        def _sub(m: re.Match[str], page: int = page) -> str:
            target = _target(m.group(1), page)
            if target is None:
                return m.group(0)
            if target not in linked:
                linked.append(target)
                owner_src = parent["source_block_ids"] or parent.get("_owner_block_ids") or [parent["note_id"]]
                target["linked_from_block_id"] = owner_src[0]
            nid = target["note_id"]
            occurrences[nid] = occurrences.get(nid, 0) + 1
            return f"<sup>[[NOTE:{nid}:{occurrences[nid]}:{m.group(1)}]]</sup>"

        out.append(_SUB_NOTE_CALLOUT_RE.sub(_sub, pieces[idx]))
        idx += 1
    parent["tagged_text"] = "".join(out)
    return linked


def rewrite_section_note_ids(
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

    def _rewrite_node(node: dict[str, Any]) -> None:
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
        for sub in node.get("subentries") or []:
            _rewrite_node(sub)

    for node in nodes:
        _rewrite_node(node)

    for fn in footnotes:
        if "tagged_text" in fn:
            fn["tagged_text"] = _sub(fn["tagged_text"])
        for m in fn.get("margin_notes") or []:
            if "tagged_text" in m:
                m["tagged_text"] = _sub(m["tagged_text"])
        for child in fn.get("nodes") or []:
            _rewrite_node(child)

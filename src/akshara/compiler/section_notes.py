"""Per-section footnote bookkeeping for `BookAST`: which notes a section owns, and their final ids."""

from __future__ import annotations

import re
from typing import Any


def finalize_section_footnotes(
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

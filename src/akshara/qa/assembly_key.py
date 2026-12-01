"""Zero-cost offline Assembly Answer Key scorer (`benchmarks/assembly_key/`, D77).

Evaluates scan-confirmed declarative assembly assertions against freshly assembled
in-memory `BookAST` and reading-edition outputs without invoking Zone B providers
or hardcoding any book identifiers.
"""

from __future__ import annotations

import json
import os
import re
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from akshara.compiler.book_ast import build_book_ast
from akshara.compiler.figure_orientation import resolve_figure_crop_plan
from akshara.compiler.reading_edition import build_reading_edition
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.proofing.corrections import load_book_corrections, prepare_post_correction_blocks
from akshara.validation import assembly_integrity

ASSEMBLY_KEY_VERSION = "assembly-key-v1"
VALID_POLARITIES = frozenset({"positive_fix", "leave_alone"})
VALID_STATUSES = frozenset({"adjudicated", "human_verified"})
VALID_EXPECTED_BASELINE = frozenset({"PASS", "EXPECTED_OPEN"})
VALID_ASSERTION_TYPES = frozenset(
    {
        "figure_caption_contains",
        "page_figures_all_captioned",
        "figure_crop_orientation",
        "node_present",
        "node_absent",
        "nodes_distinct",
        "margin_note_anchored",
        "footnote_check",
        "footnote_order_on_page",
        "callout_linking",
        "table_check",
        "list_items_order",
        "page_geometry_check",
        "section_not_ending_with_heading",
    }
)

_MARKER_RE = re.compile(r"\[\[(?:FOLIO|FNFOLIO|NOTE|ENDNOTE|REF):[^\]]+\]\]")
_HTML_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")
_WS_RE = re.compile(r"\s+")
_BLOCK_PAGE_RE = re.compile(r"^p(\d+)-")


@dataclass(slots=True)
class BookAssemblyContext:
    """In-memory assembled views for one book, cached across spreads."""

    book_id: str
    ast_doc: dict[str, Any]
    reading_doc: dict[str, Any]
    pages: list[dict[str, Any]]
    corrected_blocks: list[dict[str, Any]]
    blocks_by_id: dict[str, dict[str, Any]]
    pages_by_num: dict[int, dict[str, Any]]
    transposed_pages: set[int]
    doubled_label_notes: set[tuple[int, str]]


def _norm_plain(text: Any) -> str:
    raw = str(text or "")
    raw = _MARKER_RE.sub(" ", raw)
    raw = _HTML_TAG_RE.sub("", raw)
    return _WS_RE.sub(" ", raw).strip()


def _node_pages(node: dict[str, Any]) -> set[int]:
    pages: set[int] = set()
    for key in ("page_number", "page", "start_page", "end_page"):
        val = node.get(key)
        if isinstance(val, int):
            pages.add(val)
    sp = node.get("start_page")
    ep = node.get("end_page")
    if isinstance(sp, int) and isinstance(ep, int) and sp <= ep:
        pages.update(range(sp, ep + 1))
    pn = node.get("page_number")
    if isinstance(pn, int) and isinstance(ep, int) and pn <= ep:
        pages.update(range(pn, ep + 1))
    for bid in node.get("block_ids") or []:
        m = _BLOCK_PAGE_RE.match(str(bid))
        if m:
            pages.add(int(m.group(1)))
    single_bid = node.get("block_id")
    if single_bid:
        m = _BLOCK_PAGE_RE.match(str(single_bid))
        if m:
            pages.add(int(m.group(1)))
    return pages


def _table_all_cell_texts(table_node: dict[str, Any], *, raw: bool = False) -> list[str]:
    out: list[str] = []
    for row_group in ("header_rows", "body_rows"):
        for row in table_node.get(row_group) or []:
            for cell in row.get("cells") or []:
                val = cell.get("tagged_text") if raw else (cell.get("tagged_text") or cell.get("plain_text"))
                out.append(str(val or "") if raw else _norm_plain(val))
    return out


def _node_searchable_plain(node: dict[str, Any]) -> str:
    parts: list[str] = []
    body = _norm_plain(node.get("tagged_text") or node.get("plain_text") or "")
    if body:
        parts.append(body)
    cap = _norm_plain(node.get("caption_tagged") or node.get("caption_plain") or node.get("caption") or "")
    if cap and cap != body:
        parts.append(cap)
    alt = _norm_plain(node.get("alt_text") or "")
    if alt and alt not in parts:
        parts.append(alt)
    if node.get("kind") == "table":
        parts.extend(_table_all_cell_texts(node, raw=False))
    return _WS_RE.sub(" ", " ".join(p for p in parts if p)).strip()


def _node_searchable_raw(node: dict[str, Any]) -> str:
    parts: list[str] = []
    for field in ("tagged_text", "caption_tagged"):
        val = node.get(field)
        if val:
            parts.append(str(val))
    if node.get("kind") == "table":
        parts.extend(_table_all_cell_texts(node, raw=True))
    return "\n".join(p for p in parts if p)


def _footnote_searchable_plain(fn: dict[str, Any]) -> str:
    parts: list[str] = [_norm_plain(fn.get("tagged_text") or fn.get("plain_text") or "")]
    for key in ("nodes", "blocks", "tables", "figures", "children"):
        children = fn.get(key)
        if isinstance(children, list):
            for child in children:
                if isinstance(child, dict):
                    parts.append(_node_searchable_plain(child))
    return _WS_RE.sub(" ", " ".join(p for p in parts if p)).strip()


def _iter_doc_nodes(
    doc: dict[str, Any],
    *,
    pages: set[int] | None = None,
    kinds: set[str] | None = None,
) -> list[dict[str, Any]]:
    matched: list[dict[str, Any]] = []
    for sec in doc.get("sections") or []:
        for node in sec.get("nodes") or []:
            if kinds is not None and str(node.get("kind") or "") not in kinds:
                continue
            if pages is not None and not (_node_pages(node) & pages):
                continue
            matched.append(node)
    return matched


def _iter_footnotes(doc: dict[str, Any], *, pages: set[int] | None = None) -> list[dict[str, Any]]:
    matched: list[dict[str, Any]] = []
    for sec in doc.get("sections") or []:
        for fn in sec.get("footnotes") or []:
            pnum = fn.get("page_number")
            if pnum is None:
                pnum = fn.get("page")
            if pages is not None and pnum not in pages:
                continue
            matched.append(fn)
    return matched


def make_book_context(
    *,
    book_id: str,
    ast_doc: dict[str, Any],
    reading_doc: dict[str, Any] | None = None,
    pages: list[dict[str, Any]] | None = None,
    corrected_blocks: list[dict[str, Any]] | None = None,
) -> BookAssemblyContext:
    """Construct a `BookAssemblyContext` from in-memory AST/IR structures."""
    page_list = list(pages or [])
    block_list = list(corrected_blocks or [])
    blocks_by_id = {str(b.get("block_id")): b for b in block_list if b.get("block_id")}
    pages_by_num = {int(p["page_number"]): p for p in page_list if p.get("page_number") is not None}
    transposed_hits = assembly_integrity.find_transposed_upright_pages(page_list, block_list)
    transposed_pages = {int(h["page_number"]) for h in transposed_hits if h.get("page_number") is not None}
    doubled_hits = assembly_integrity.find_notes_starting_with_own_label(ast_doc)
    doubled_notes = {(int(h.get("page_number") or 0), str(h.get("label") or "").strip()) for h in doubled_hits}
    return BookAssemblyContext(
        book_id=book_id,
        ast_doc=ast_doc,
        reading_doc=reading_doc if reading_doc is not None else build_reading_edition(ast_doc),
        pages=page_list,
        corrected_blocks=block_list,
        blocks_by_id=blocks_by_id,
        pages_by_num=pages_by_num,
        transposed_pages=transposed_pages,
        doubled_label_notes=doubled_notes,
    )


def build_book_context(repo: RepoPaths, book_id: str) -> BookAssemblyContext:
    """Build fresh in-memory `BookAST` + reading edition from canonical IR and corrections."""
    book = BookConfig.load(book_id, paths=repo)
    resolved_run_id = book.resolve_run_id(None)
    run_dir, _ = repo.resolve_run_dir_with_kind(book_id, resolved_run_id)
    blocks_path = run_dir / "ir" / "blocks.json"
    if not blocks_path.is_file():
        raise FileNotFoundError(f"Canonical BlockIR missing for {book_id}: {blocks_path}")
    envelope = json.loads(blocks_path.read_text(encoding="utf-8"))
    cont_path = run_dir / "ir" / "continuation_decisions.json"
    cont_decisions = json.loads(cont_path.read_text(encoding="utf-8")) if cont_path.is_file() else {}
    strips_path = run_dir / "evidence" / "blind_totals_strips.json"
    blind_findings = (
        json.loads(strips_path.read_text(encoding="utf-8")).get("findings", []) if strips_path.is_file() else []
    )
    corrected_blocks, _ = prepare_post_correction_blocks(
        envelope.get("blocks") or [],
        load_book_corrections(book_id, paths=repo),
        run_dir=run_dir,
        continuation_decisions=cont_decisions,
        book_id=book_id,
        pages=envelope.get("pages") or [],
        paths=repo,
    )
    ast_doc = build_book_ast(
        book,
        envelope,
        continuation_decisions=cont_decisions,
        blind_totals_findings=blind_findings,
        source_pdf_path=None,
        figures_out_dir=None,
        run_dir=run_dir,
        paths=repo,
    )
    reading_doc = build_reading_edition(ast_doc, original_volume_slugs=book.original_volume_sections)
    return make_book_context(
        book_id=book_id,
        ast_doc=ast_doc,
        reading_doc=reading_doc,
        pages=envelope.get("pages") or [],
        corrected_blocks=corrected_blocks,
    )


def _target_pages(assertion: dict[str, Any], spread: dict[str, Any]) -> set[int] | None:
    if assertion.get("all_pages"):
        return None
    if "page" in assertion and assertion["page"] is not None:
        return {int(assertion["page"])}
    if "pages" in assertion and assertion["pages"] is not None:
        return {int(p) for p in assertion["pages"]}
    return {int(p) for p in spread.get("pdf_pages") or []}


def _surface_doc(ctx: BookAssemblyContext, assertion: dict[str, Any]) -> dict[str, Any]:
    return ctx.reading_doc if assertion.get("surface") == "reading" else ctx.ast_doc


def _assertion_kinds(assertion: dict[str, Any]) -> set[str] | None:
    if assertion.get("kinds"):
        return set(assertion["kinds"])
    if assertion.get("kind"):
        return {str(assertion["kind"])}
    return None


def _eval_figure_caption_contains(
    assertion: dict[str, Any],
    doc: dict[str, Any],
    pages: set[int] | None,
    ctx: BookAssemblyContext,
) -> tuple[bool, str]:
    del ctx
    figs = _iter_doc_nodes(doc, pages=pages, kinds={"figure"})
    region = assertion.get("bbox_region")
    if region is not None:
        rx0, ry0, rx1, ry1 = [float(v) for v in region]
        in_region: list[dict[str, Any]] = []
        centers: list[tuple[str, float, float]] = []
        for fig in figs:
            bb = fig.get("bbox")
            if not isinstance(bb, list) or len(bb) != 4:
                continue
            cx = (float(bb[0]) + float(bb[2])) * 0.5
            cy = (float(bb[1]) + float(bb[3])) * 0.5
            centers.append((str(fig.get("figure_id") or "?"), round(cx, 1), round(cy, 1)))
            if rx0 <= cx <= rx1 and ry0 <= cy <= ry1:
                in_region.append(fig)
        if not in_region:
            return False, f"no figures with center inside bbox_region={region}; saw_centers={centers}"
        figs = in_region
    if "figure_index" in assertion and assertion["figure_index"] is not None:
        idx = int(assertion["figure_index"])
        if idx < 0 or idx >= len(figs):
            return False, f"figure_index {idx} out of range (found {len(figs)} figures)"
        candidates = [figs[idx]]
    else:
        candidates = figs
    req_all = [str(s) for s in (assertion.get("contains_all") or [])]
    if assertion.get("substring"):
        req_all.append(str(assertion["substring"]))
    excl_any = [str(s) for s in (assertion.get("excludes_any") or [])]
    for fig in candidates:
        cap = _norm_plain(fig.get("caption_tagged") or fig.get("caption_plain") or "")
        if all(sub in cap for sub in req_all) and not any(ex in cap for ex in excl_any):
            return True, f"matched figure {fig.get('figure_id')} caption {cap[:100]!r}"
    caps = [
        f"{f.get('figure_id')}:{_norm_plain(f.get('caption_tagged') or f.get('caption_plain') or '')!r}"
        for f in candidates
    ]
    return False, f"no figure caption matched contains_all={req_all} excludes_any={excl_any}; saw={caps}"


def _eval_page_figures_all_captioned(
    assertion: dict[str, Any],
    doc: dict[str, Any],
    pages: set[int] | None,
    ctx: BookAssemblyContext,
) -> tuple[bool, str]:
    del ctx
    figs = _iter_doc_nodes(doc, pages=pages, kinds={"figure"})
    min_figs = int(assertion.get("min_figures", 1))
    max_empty = int(assertion.get("max_empty_captions", 0))
    empty = [
        f.get("figure_id") for f in figs if not _norm_plain(f.get("caption_tagged") or f.get("caption_plain") or "")
    ]
    ok = len(figs) >= min_figs and len(empty) <= max_empty
    return ok, f"figures={len(figs)} (min={min_figs}), empty_captions={len(empty)} (max={max_empty})"


def _eval_figure_crop_orientation(
    assertion: dict[str, Any],
    doc: dict[str, Any],
    pages: set[int] | None,
    ctx: BookAssemblyContext,
) -> tuple[bool, str]:
    figs = _iter_doc_nodes(doc, pages=pages, kinds={"figure"})
    if not figs:
        return False, f"no figures found on pages {sorted(pages or set())}"
    idx = int(assertion.get("figure_index", 0))
    if idx < 0 or idx >= len(figs):
        return False, f"figure_index {idx} out of range (found {len(figs)} figures)"
    fig = figs[idx]
    pnum = int(fig.get("page_number") or 0)
    p_rec = ctx.pages_by_num.get(pnum) or {}
    fig_blk = ctx.blocks_by_id.get(str(fig.get("block_id") or "")) or {"bbox": fig.get("bbox")}
    explicit = fig.get("crop_orientation") or fig.get("effective_orientation")
    if explicit:
        eff_orient = str(explicit)
    else:
        cap_ids = [str(cid) for cid in (fig.get("caption_block_ids") or [])]
        cap_blks = [ctx.blocks_by_id[cid] for cid in cap_ids if cid in ctx.blocks_by_id]
        adj_cap = next((cb for cb in cap_blks if cb.get("type") == "caption"), cap_blks[-1] if cap_blks else None)
        eff_orient, _, _ = resolve_figure_crop_plan(
            fig_blk=fig_blk,
            adj_cap_blk=adj_cap,
            page_orientation=p_rec.get("page_orientation"),
            prerot_orient=None,
        )
    allowed = set(assertion.get("allowed_orientations") or [])
    ok = eff_orient in allowed
    return ok, f"figure {fig.get('figure_id')} effective_orientation={eff_orient!r}, allowed={sorted(allowed)}"


def _eval_node_present(
    assertion: dict[str, Any],
    doc: dict[str, Any],
    pages: set[int] | None,
    ctx: BookAssemblyContext,
) -> tuple[bool, str]:
    del ctx
    kinds = _assertion_kinds(assertion)
    nodes = _iter_doc_nodes(doc, pages=pages, kinds=kinds)
    req_all = [str(s) for s in (assertion.get("contains_all") or [])]
    excl_any = [str(s) for s in (assertion.get("excludes_any") or [])]
    for node in nodes:
        txt = _node_searchable_plain(node)
        if all(sub in txt for sub in req_all) and not any(ex in txt for ex in excl_any):
            return True, f"matched {node.get('kind')} node on pages={sorted(_node_pages(node))}"
    return False, f"no node (kinds={sorted(kinds) if kinds else 'any'}) matched contains_all={req_all}"


def _eval_node_absent(
    assertion: dict[str, Any],
    doc: dict[str, Any],
    pages: set[int] | None,
    ctx: BookAssemblyContext,
) -> tuple[bool, str]:
    del ctx
    kinds = _assertion_kinds(assertion)
    nodes = _iter_doc_nodes(doc, pages=pages, kinds=kinds)
    sub = assertion.get("substring")
    pattern = re.compile(assertion["regex"]) if assertion.get("regex") else None
    hits: list[str] = []
    for node in nodes:
        txt = _node_searchable_plain(node)
        if sub is None and pattern is None:
            hits.append(f"{node.get('kind')}:{txt[:60]!r}")
        elif (sub is not None and str(sub) in txt) or (pattern is not None and pattern.search(txt)):
            hits.append(f"{node.get('kind')}:{txt[:80]!r}")
    return not hits, ("absent" if not hits else f"unexpected node(s): {hits[:3]}")


def _eval_nodes_distinct(
    assertion: dict[str, Any],
    doc: dict[str, Any],
    pages: set[int] | None,
    ctx: BookAssemblyContext,
) -> tuple[bool, str]:
    del ctx
    kinds = {str(assertion["kind"])} if assertion.get("kind") else None
    nodes = _iter_doc_nodes(doc, pages=pages, kinds=kinds)
    first_sub = str(assertion["first_contains"])
    second_sub = str(assertion["second_contains"])
    first_idxs = [i for i, n in enumerate(nodes) if first_sub in _node_searchable_plain(n)]
    second_idxs = [i for i, n in enumerate(nodes) if second_sub in _node_searchable_plain(n)]
    if not first_idxs or not second_idxs:
        return False, f"missing text: first_matches={len(first_idxs)}, second_matches={len(second_idxs)}"
    shared = set(first_idxs) & set(second_idxs)
    if shared:
        return False, f"{first_sub!r} and {second_sub!r} fused into same node index {sorted(shared)}"
    return True, f"distinct nodes: first={first_idxs}, second={second_idxs}"


def _eval_margin_note_anchored(
    assertion: dict[str, Any],
    doc: dict[str, Any],
    pages: set[int] | None,
    ctx: BookAssemblyContext,
) -> tuple[bool, str]:
    del ctx
    nodes = _iter_doc_nodes(doc, pages=pages)
    mn_sub = str(assertion["margin_text"])
    target_sub = str(assertion["target_contains"])
    not_target = assertion.get("not_target_contains")
    anchored_to: list[str] = []
    for node in nodes:
        mns = [_norm_plain(m.get("plain_text") or m.get("tagged_text") or "") for m in (node.get("margin_notes") or [])]
        if any(mn_sub in mn for mn in mns):
            anchored_to.append(_node_searchable_plain(node))
    if not anchored_to:
        return False, f"margin note {mn_sub!r} not found on pages {sorted(pages or set())}"
    if not any(target_sub in txt for txt in anchored_to):
        return False, f"margin note {mn_sub!r} anchored to {[t[:80] for t in anchored_to]}, expected {target_sub!r}"
    if not_target and any(str(not_target) in txt for txt in anchored_to):
        return False, f"margin note {mn_sub!r} still anchored to forbidden target {not_target!r}"
    return True, f"margin note {mn_sub!r} anchored cleanly to target"


def _footnote_satisfies_criteria(
    fn: dict[str, Any],
    assertion: dict[str, Any],
    ctx: BookAssemblyContext,
) -> bool:
    req_all = [str(s) for s in (assertion.get("contains_all") or [])]
    excl_any = [str(s) for s in (assertion.get("excludes_any") or [])]
    exp_unlinked = assertion.get("is_unlinked")
    txt = _footnote_searchable_plain(fn)
    if not all(sub in txt for sub in req_all) or any(ex in txt for ex in excl_any):
        return False
    if exp_unlinked is not None and bool(fn.get("is_unlinked")) != bool(exp_unlinked):
        return False
    if assertion.get("no_doubled_label"):
        pnum = int(fn.get("page_number") or fn.get("page") or 0)
        fn_lbl = str(fn.get("label") or "").strip()
        if (pnum, fn_lbl) in ctx.doubled_label_notes:
            return False
    return True


def _eval_footnote_check(
    assertion: dict[str, Any],
    doc: dict[str, Any],
    pages: set[int] | None,
    ctx: BookAssemblyContext,
) -> tuple[bool, str]:
    fns = _iter_footnotes(doc, pages=pages)
    lbl = assertion.get("label")
    match_sub = assertion.get("match_contains")
    candidates = [
        fn
        for fn in fns
        if (lbl is None or str(fn.get("label") or "").strip() == str(lbl).strip())
        and (match_sub is None or str(match_sub) in _footnote_searchable_plain(fn))
    ]
    if assertion.get("expect_count") is not None:
        exp_n = int(assertion["expect_count"])
        if len(candidates) != exp_n:
            return False, f"expected {exp_n} matching footnotes, found {len(candidates)}"
        if exp_n == 0:
            return True, "0 footnotes as expected"
    if assertion.get("exists") is False:
        return len(candidates) == 0, f"expected 0 matching footnotes, found {len(candidates)}"
    if not candidates:
        return (
            False,
            f"no footnote matched label={lbl!r} match_contains={match_sub!r} on pages={sorted(pages or set())}",
        )
    for fn in candidates:
        if _footnote_satisfies_criteria(fn, assertion, ctx):
            return True, f"footnote label={fn.get('label')!r} p.{fn.get('page_number')} satisfied checks"
    summary = [
        {
            "page": fn.get("page_number"),
            "label": fn.get("label"),
            "unlinked": fn.get("is_unlinked"),
            "text": _footnote_searchable_plain(fn)[:90],
        }
        for fn in candidates
    ]
    return False, f"footnote criteria unmet; candidates={summary}"


def _eval_footnote_order_on_page(
    assertion: dict[str, Any],
    doc: dict[str, Any],
    pages: set[int] | None,
    ctx: BookAssemblyContext,
) -> tuple[bool, str]:
    del ctx
    fns = _iter_footnotes(doc, pages=pages)
    actual = [str(fn.get("label") or "").strip() for fn in fns]
    expected = [str(x).strip() for x in (assertion.get("expected_labels") or [])]
    return actual == expected, f"actual_labels={actual}, expected={expected}"


def _eval_callout_linking(
    assertion: dict[str, Any],
    doc: dict[str, Any],
    pages: set[int] | None,
    ctx: BookAssemblyContext,
) -> tuple[bool, str]:
    del ctx
    kinds = set(assertion["kinds"]) if assertion.get("kinds") else None
    nodes = _iter_doc_nodes(doc, pages=pages, kinds=kinds)
    blob = "\n".join(_node_searchable_raw(n) for n in nodes)
    for pat in assertion.get("must_be_linked_patterns") or []:
        if not re.search(str(pat), blob):
            return False, f"required linked callout regex not found: {pat!r}"
    for pat in assertion.get("must_not_be_linked_patterns") or []:
        if re.search(str(pat), blob):
            return False, f"forbidden callout link regex matched: {pat!r}"
    return True, "callout linking patterns matched"


def _table_satisfies_constraints(tbl: dict[str, Any], assertion: dict[str, Any]) -> bool:
    row_count = len(tbl.get("body_rows") or [])
    col_count = int(tbl.get("column_count") or 0)
    min_rows = assertion.get("min_body_rows")
    max_rows = assertion.get("max_body_rows")
    min_cols = assertion.get("min_columns")
    if min_rows is not None and row_count < int(min_rows):
        return False
    if max_rows is not None and row_count > int(max_rows):
        return False
    if min_cols is not None and col_count < int(min_cols):
        return False
    cap = _norm_plain(tbl.get("caption_tagged") or tbl.get("caption") or "")
    if not all(str(sub) in cap for sub in (assertion.get("caption_contains_all") or [])):
        return False
    cells_blob = " ".join(_table_all_cell_texts(tbl, raw=False))
    req_cells = [str(s) for s in (assertion.get("cells_contain_all") or [])]
    excl_cells = [str(s) for s in (assertion.get("cells_exclude_any") or [])]
    return all(sub in cells_blob for sub in req_cells) and not any(ex in cells_blob for ex in excl_cells)


def _eval_table_check(
    assertion: dict[str, Any],
    doc: dict[str, Any],
    pages: set[int] | None,
    ctx: BookAssemblyContext,
) -> tuple[bool, str]:
    del ctx
    tables = _iter_doc_nodes(doc, pages=pages, kinds={"table"})
    cap_filter = assertion.get("caption_filter")
    if cap_filter:
        tables = [t for t in tables if str(cap_filter) in _norm_plain(t.get("caption_tagged") or t.get("caption"))]
    has_positive_constraints = any(
        assertion.get(k) is not None
        for k in (
            "min_body_rows",
            "max_body_rows",
            "min_columns",
            "caption_contains_all",
            "cells_contain_all",
            "cells_exclude_any",
        )
    )
    if assertion.get("exact_table_count") is not None:
        exp = int(assertion["exact_table_count"])
        if len(tables) != exp:
            return False, f"expected {exp} table(s), found {len(tables)}"
        if exp == 0 and not has_positive_constraints:
            return True, "0 tables as expected"
    if not tables:
        return False, f"no tables found on pages {sorted(pages or set())}"
    for tbl in tables:
        if _table_satisfies_constraints(tbl, assertion):
            row_count = len(tbl.get("body_rows") or [])
            col_count = int(tbl.get("column_count") or 0)
            return True, f"table {tbl.get('table_id')} rows={row_count} cols={col_count} satisfied checks"
    stats = [
        {
            "id": t.get("table_id"),
            "pages": [t.get("start_page"), t.get("end_page")],
            "rows": len(t.get("body_rows") or []),
            "cols": t.get("column_count"),
            "cap": _norm_plain(t.get("caption_tagged") or t.get("caption") or "")[:60],
        }
        for t in tables
    ]
    return False, f"no table satisfied constraints; tables={stats}"


def _eval_list_items_order(
    assertion: dict[str, Any],
    doc: dict[str, Any],
    pages: set[int] | None,
    ctx: BookAssemblyContext,
) -> tuple[bool, str]:
    del ctx
    items = _iter_doc_nodes(doc, pages=pages, kinds={"list_item"})
    texts = [_norm_plain(n.get("tagged_text") or n.get("plain_text") or "") for n in items]
    prefixes = [str(p) for p in (assertion.get("expected_prefixes") or [])]
    positions: list[int] = []
    cursor = 0
    for pref in prefixes:
        found = next((i for i in range(cursor, len(texts)) if texts[i].startswith(pref)), None)
        if found is None:
            return False, f"list prefix {pref!r} out of order or missing; items={texts[:12]}"
        positions.append(found)
        cursor = found + 1
    return True, f"list items ordered at indices {positions}"


def _eval_page_geometry_check(
    assertion: dict[str, Any],
    doc: dict[str, Any],
    pages: set[int] | None,
    ctx: BookAssemblyContext,
) -> tuple[bool, str]:
    del doc
    target_pgs = sorted(pages or set())
    if assertion.get("expect_not_transposed_upright"):
        bad = [p for p in target_pgs if p in ctx.transposed_pages]
        if bad:
            return False, f"upright page(s) still have transposed bboxes: {bad}"
    exp_orient = assertion.get("expect_page_orientation")
    if exp_orient is not None:
        for p in target_pgs:
            actual_orient = str((ctx.pages_by_num.get(p) or {}).get("page_orientation") or "upright")
            if actual_orient != str(exp_orient):
                return False, f"page {p} orientation={actual_orient!r}, expected={exp_orient!r}"
    return True, f"page geometry verified for pages {target_pgs}"


def _eval_section_not_ending_with_heading(
    assertion: dict[str, Any],
    doc: dict[str, Any],
    pages: set[int] | None,
    ctx: BookAssemblyContext,
) -> tuple[bool, str]:
    del pages, ctx
    sub = str(assertion["substring"])
    for sec in doc.get("sections") or []:
        content_nodes = [n for n in (sec.get("nodes") or []) if n.get("kind") != "page_anchor"]
        if len(content_nodes) <= 1:
            continue
        last = content_nodes[-1]
        if last.get("kind") == "heading" and sub in _node_searchable_plain(last):
            return False, f"section {sec.get('slug')!r} ends with trailing heading {_node_searchable_plain(last)!r}"
    return True, f"no multi-node section ends with heading {sub!r}"


_AssertionHandler = Callable[
    [dict[str, Any], dict[str, Any], set[int] | None, BookAssemblyContext],
    tuple[bool, str],
]

_ASSERTION_HANDLERS: dict[str, _AssertionHandler] = {
    "figure_caption_contains": _eval_figure_caption_contains,
    "page_figures_all_captioned": _eval_page_figures_all_captioned,
    "figure_crop_orientation": _eval_figure_crop_orientation,
    "node_present": _eval_node_present,
    "node_absent": _eval_node_absent,
    "nodes_distinct": _eval_nodes_distinct,
    "margin_note_anchored": _eval_margin_note_anchored,
    "footnote_check": _eval_footnote_check,
    "footnote_order_on_page": _eval_footnote_order_on_page,
    "callout_linking": _eval_callout_linking,
    "table_check": _eval_table_check,
    "list_items_order": _eval_list_items_order,
    "page_geometry_check": _eval_page_geometry_check,
    "section_not_ending_with_heading": _eval_section_not_ending_with_heading,
}


def _eval_assertion(assertion: dict[str, Any], spread: dict[str, Any], ctx: BookAssemblyContext) -> tuple[bool, str]:
    atype = str(assertion.get("type") or "")
    handler = _ASSERTION_HANDLERS.get(atype)
    if handler is None:
        return False, f"unsupported assertion type: {atype!r}"
    return handler(assertion, _surface_doc(ctx, assertion), _target_pages(assertion, spread), ctx)


def validate_assembly_key_files(key_dir: Path) -> list[str]:
    """Validate frozen Assembly Answer Key manifest and spread JSON schemas."""
    errors: list[str] = []
    manifest_path = key_dir / "manifest.json"
    if not manifest_path.is_file():
        return [f"Missing manifest: {manifest_path}"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("version") != ASSEMBLY_KEY_VERSION:
        errors.append(f"Unexpected manifest version: {manifest.get('version')!r}")
    spread_refs = manifest.get("spreads")
    if not isinstance(spread_refs, list) or not spread_refs:
        errors.append("Manifest `spreads` must be a non-empty list")
        return errors

    seen_ids: set[str] = set()
    for rel in spread_refs:
        sp_path = key_dir / str(rel)
        if not sp_path.is_file():
            errors.append(f"Missing spread file: {rel}")
            continue
        sp = json.loads(sp_path.read_text(encoding="utf-8"))
        sid = str(sp.get("spread_id") or "")
        if not sid:
            errors.append(f"{rel}: missing spread_id")
        elif sid in seen_ids:
            errors.append(f"{rel}: duplicate spread_id {sid!r}")
        seen_ids.add(sid)
        if sp.get("status") not in VALID_STATUSES:
            errors.append(f"{sid}: invalid status {sp.get('status')!r}")
        if sp.get("polarity") not in VALID_POLARITIES:
            errors.append(f"{sid}: invalid polarity {sp.get('polarity')!r}")
        if sp.get("expected_baseline_status") not in VALID_EXPECTED_BASELINE:
            errors.append(f"{sid}: invalid expected_baseline_status {sp.get('expected_baseline_status')!r}")
        if sp.get("polarity") == "leave_alone" and sp.get("expected_baseline_status") != "PASS":
            errors.append(f"{sid}: leave_alone spread must have expected_baseline_status='PASS'")
        for field in ("book_id", "defect_class", "scan_evidence"):
            if not str(sp.get(field) or "").strip():
                errors.append(f"{sid}: missing {field}")
        if not isinstance(sp.get("pdf_pages"), list) or not sp["pdf_pages"]:
            errors.append(f"{sid}: missing pdf_pages")
        assertions = sp.get("assertions")
        if not isinstance(assertions, list) or not assertions:
            errors.append(f"{sid}: missing assertions")
            continue
        for idx, a in enumerate(assertions):
            atype = str((a or {}).get("type") or "")
            if atype not in VALID_ASSERTION_TYPES:
                errors.append(f"{sid}: assertion[{idx}] unsupported type {atype!r}")
            region = (a or {}).get("bbox_region")
            if region is not None and (
                not isinstance(region, list)
                or len(region) != 4
                or not all(isinstance(v, (int, float)) for v in region)
                or not (0 <= float(region[0]) < float(region[2]) <= 1000)
                or not (0 <= float(region[1]) < float(region[3]) <= 1000)
            ):
                errors.append(f"{sid}: assertion[{idx}] invalid bbox_region {region!r}")
        passing_idxs = sp.get("expected_baseline_passing_indices")
        if passing_idxs is not None:
            if not isinstance(passing_idxs, list) or not all(
                isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(assertions) for i in passing_idxs
            ):
                errors.append(f"{sid}: invalid expected_baseline_passing_indices {passing_idxs!r}")
            elif len(set(passing_idxs)) != len(passing_idxs):
                errors.append(f"{sid}: duplicate indices in expected_baseline_passing_indices {passing_idxs!r}")
    return errors


def load_assembly_key(key_dir: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Load `manifest.json` and all spread definitions from `benchmarks/assembly_key/`."""
    manifest = json.loads((key_dir / "manifest.json").read_text(encoding="utf-8"))
    spreads = [json.loads((key_dir / str(rel)).read_text(encoding="utf-8")) for rel in manifest.get("spreads") or []]
    return manifest, spreads


def evaluate_spread(spread: dict[str, Any], ctx: BookAssemblyContext) -> dict[str, Any]:
    """Evaluate all declarative assertions for a single spread against `ctx`."""
    assertion_results: list[dict[str, Any]] = []
    for idx, assertion in enumerate(spread.get("assertions") or []):
        passed, detail = _eval_assertion(assertion, spread, ctx)
        assertion_results.append(
            {
                "index": idx,
                "type": assertion.get("type"),
                "description": assertion.get("description") or "",
                "passed": passed,
                "detail": detail,
            }
        )
    all_passed = all(r["passed"] for r in assertion_results)
    polarity = str(spread.get("polarity") or "positive_fix")
    expected_baseline = str(spread.get("expected_baseline_status") or "PASS")
    ratcheted = [int(i) for i in (spread.get("expected_baseline_passing_indices") or [])]
    regressed_indices = [i for i in ratcheted if 0 <= i < len(assertion_results) and not assertion_results[i]["passed"]]
    stale_expected_open = bool(all_passed and expected_baseline == "EXPECTED_OPEN")
    if all_passed:
        status = "PASS"
    elif polarity == "leave_alone" or regressed_indices:
        status = "FAIL"
    elif expected_baseline == "EXPECTED_OPEN":
        status = "EXPECTED_OPEN"
    else:
        status = "FAIL"
    return {
        "spread_id": spread["spread_id"],
        "book_id": spread["book_id"],
        "pdf_pages": spread["pdf_pages"],
        "printed_folios": spread.get("printed_folios") or [],
        "defect_class": spread["defect_class"],
        "polarity": polarity,
        "expected_baseline_status": expected_baseline,
        "expected_baseline_passing_indices": ratcheted,
        "regressed_baseline_indices": regressed_indices,
        "stale_expected_open": stale_expected_open,
        "actual_pass": all_passed,
        "status": status,
        "assertions": assertion_results,
    }


def _evaluate_book_spreads_worker(
    repo_root: str, book_id: str, book_spreads: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    ctx = build_book_context(RepoPaths.from_root(repo_root), book_id)
    return [evaluate_spread(sp, ctx) for sp in book_spreads]


def evaluate_assembly_key(
    paths: RepoPaths | None = None,
    *,
    key_dir: Path | None = None,
    book_ids: set[str] | None = None,
    contexts: dict[str, BookAssemblyContext] | None = None,
    workers: int | None = None,
) -> dict[str, Any]:
    """Score the frozen scan-confirmed Assembly Answer Key offline at $0."""
    repo = paths or RepoPaths.from_root()
    resolved_key_dir = key_dir or (repo.root / "benchmarks" / "assembly_key")
    schema_errors = validate_assembly_key_files(resolved_key_dir)
    if schema_errors:
        raise ValueError("Invalid assembly answer key: " + "; ".join(schema_errors[:5]))

    _, spreads = load_assembly_key(resolved_key_dir)
    if book_ids is not None:
        spreads = [s for s in spreads if s["book_id"] in book_ids]

    cache: dict[str, BookAssemblyContext] = dict(contexts or {})
    spreads_by_book: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sp in spreads:
        spreads_by_book[str(sp["book_id"])].append(sp)

    results_by_id: dict[str, dict[str, Any]] = {}
    uncached_books = [bid for bid in spreads_by_book if bid not in cache]
    for bid, b_spreads in spreads_by_book.items():
        if bid in cache:
            for sp in b_spreads:
                results_by_id[sp["spread_id"]] = evaluate_spread(sp, cache[bid])

    max_workers = (
        int(workers) if workers is not None else min(len(uncached_books), max(1, (os.cpu_count() or 1) // 2), 8)
    )
    if len(uncached_books) > 1 and max_workers > 1:
        root_str = str(repo.root)
        with ProcessPoolExecutor(max_workers=max_workers) as pool:
            futures = [
                pool.submit(_evaluate_book_spreads_worker, root_str, bid, spreads_by_book[bid])
                for bid in uncached_books
            ]
            for fut in futures:
                for row in fut.result():
                    results_by_id[row["spread_id"]] = row
    else:
        for bid in uncached_books:
            ctx = build_book_context(repo, bid)
            for sp in spreads_by_book[bid]:
                results_by_id[sp["spread_id"]] = evaluate_spread(sp, ctx)

    results = [results_by_id[sp["spread_id"]] for sp in spreads]

    leave_alone_rows = [r for r in results if r["polarity"] == "leave_alone"]
    positive_rows = [r for r in results if r["polarity"] == "positive_fix"]
    la_failures = [r["spread_id"] for r in leave_alone_rows if r["status"] != "PASS"]
    pos_unexpected_failures = [r["spread_id"] for r in positive_rows if r["status"] == "FAIL"]
    stale_expected_open = [r["spread_id"] for r in positive_rows if r.get("stale_expected_open")]

    by_class: dict[str, dict[str, int]] = defaultdict(
        lambda: {"total": 0, "passed": 0, "expected_open": 0, "failed": 0}
    )
    for r in results:
        bucket = by_class[r["defect_class"]]
        bucket["total"] += 1
        if r["status"] == "PASS":
            bucket["passed"] += 1
        elif r["status"] == "EXPECTED_OPEN":
            bucket["expected_open"] += 1
        else:
            bucket["failed"] += 1

    return {
        "version": ASSEMBLY_KEY_VERSION,
        "spread_count": len(results),
        "books_covered": len({r["book_id"] for r in results}),
        "ok": not la_failures and not pos_unexpected_failures,
        "leave_alone": {
            "total": len(leave_alone_rows),
            "passed": sum(1 for r in leave_alone_rows if r["status"] == "PASS"),
            "failed": len(la_failures),
            "failures": la_failures,
        },
        "positive_fix": {
            "total": len(positive_rows),
            "passed": sum(1 for r in positive_rows if r["status"] == "PASS"),
            "expected_open": sum(1 for r in positive_rows if r["status"] == "EXPECTED_OPEN"),
            "failed": len(pos_unexpected_failures),
            "unexpected_failures": pos_unexpected_failures,
            "stale_expected_open_count": len(stale_expected_open),
            "stale_expected_open": stale_expected_open,
        },
        "by_defect_class": dict(sorted(by_class.items())),
        "spreads": results,
    }

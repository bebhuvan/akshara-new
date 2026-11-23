"""Pass A Whole-Book Structural Digest, Hard Gate 1 Character Conservation & Chapter-Map Rule (`D49`)."""

from __future__ import annotations

import copy
import json
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from akshara.compiler.book_ast import _resolve_section_specs
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.core.schema import validate_data
from akshara.extraction.normalize import solve_monotonic_folios
from akshara.proofing.corrections import apply_book_corrections
from akshara.proofing.ledger import SIGNOFF_HUMAN, SIGNOFF_MACHINE_REREAD, compute_page_text_sha256, load_proof_ledger
from akshara.proofing.human_pages import load_human_pages
from akshara.validation.apparatus_and_integrity import FOOTNOTE_CALLOUT_CARRIERS

CONTENT_PRESERVING_TYPES = frozenset(
    {
        "heading",
        "body",
        "blockquote",
        "verse",
        "list_item",
        "toc_entry",
        "index_entry",
        "table_caption",
        "margin_note",
        "caption",
        "epigraph",
        "imprint",
        "footnote",
    }
)
_PROSE_MERGE_TYPES = frozenset({"body", "blockquote", "epigraph"})
_FURNITURE_SKIP_TYPES = frozenset({"running_header", "folio", "scanner_residue", "noise"})


def _non_ws(text: str) -> str:
    return re.sub(r"\s+", "", str(text or ""))


def discover_locks(
    book_id: str,
    raw_blocks: list[dict[str, Any]],
    *,
    recheck_canonical: bool,
    paths: RepoPaths,
) -> dict[str, Any]:
    """Discover 4-layer precedence locks (`human_pages` / `proof_ledger` > `canonical.json` > `auto_qa.json`)."""
    proof_ledger = load_proof_ledger(book_id, paths=paths)
    human_pages = load_human_pages(book_id, paths=paths)
    human_locked_pages = set(human_pages.keys()) | {
        int(k) for k, rec in (proof_ledger.get("pages") or {}).items() if rec.get("signoff_method") == SIGNOFF_HUMAN
    }

    corr_dir = paths.book_dir(book_id) / "corrections"
    canonical_corrs: list[dict[str, Any]] = []
    existing_auto_qa: list[dict[str, Any]] = []
    if corr_dir.is_dir():
        for path in sorted(corr_dir.glob("*.json")):
            payload = json.loads(path.read_text(encoding="utf-8"))
            validate_data("correction_and_proof", payload)
            items = list(payload.get("corrections") or [])
            if path.name == "auto_qa.json":
                existing_auto_qa = items
            else:
                canonical_corrs.extend(items)

    canonical_locked_blocks: set[str] = set()
    if canonical_corrs and not recheck_canonical:
        _, canon_rep = apply_book_corrections(raw_blocks, canonical_corrs)
        for det in canon_rep.get("details") or []:
            if det.get("status") == "applied" and det.get("matched_block_id"):
                mbid = str(det["matched_block_id"])
                canonical_locked_blocks.add(mbid)
                for s_i in range(1, 16):
                    canonical_locked_blocks.add(f"{mbid}-s{s_i}")
        for corr in canonical_corrs:
            if corr.get("block_id_hint"):
                canonical_locked_blocks.add(str(corr["block_id_hint"]))

    cmap_path = paths.book_dir(book_id) / "chapter_map.json"
    cmap_human_locked = False
    if cmap_path.is_file():
        cmap_doc = json.loads(cmap_path.read_text(encoding="utf-8"))
        cmap_human_locked = not bool(cmap_doc.get("generated_by"))

    return {
        "proof_ledger": proof_ledger,
        "human_locked_pages": human_locked_pages,
        "canonical_corrs": canonical_corrs,
        "canonical_locked_blocks": canonical_locked_blocks,
        "existing_auto_qa": existing_auto_qa,
        "chapter_map_human_locked": cmap_human_locked,
    }


def build_ast_structural_digest(
    book: BookConfig,
    blocks: list[dict[str, Any]],
    ast_doc: dict[str, Any],
    open_items: list[dict[str, Any]],
    *,
    locked_pages: set[int],
    locked_blocks: set[str],
    chapter_map_human_locked: bool,
) -> dict[str, Any]:
    """Build compact Pass A structural skeleton digest (`~25k-65k` tokens)."""
    by_page: dict[int, list[dict[str, Any]]] = {}
    for b in blocks:
        by_page.setdefault(int(b["page_number"]), []).append(b)
    zigzag_pages = {int(it["page_number"]) for it in open_items if it.get("category") == "column_reading_order_zigzag"}

    frontmatter_toc: list[dict[str, Any]] = []
    heading_tree: list[dict[str, Any]] = []
    suspicious_blocks: list[dict[str, Any]] = []
    paragraph_seams: list[dict[str, Any]] = []

    for b in blocks:
        pnum, bid, btype = int(b["page_number"]), str(b["block_id"]), str(b.get("type") or "body")
        if btype in _FURNITURE_SKIP_TYPES:
            continue
        plain = str(b.get("plain_text") or "").strip()
        bbox = list(b.get("bbox") or [0, 0, 1000, 1000])
        if btype == "toc_entry" and len(frontmatter_toc) < 120:
            frontmatter_toc.append({"page_number": pnum, "block_id": bid, "text": plain[:140]})
        if btype == "heading" and not (
            len(bbox) == 4 and int(bbox[1]) <= 90 and int(bbox[3]) <= 115 and len(plain.split()) <= 3
        ):
            heading_tree.append(
                {
                    "page_number": pnum,
                    "block_id": bid,
                    "level": b.get("heading_level"),
                    "text": str(b.get("tagged_text") or "")[:160],
                    "bbox": bbox,
                }
            )
        if pnum in locked_pages or bid in locked_blocks:
            continue
        wc = len(plain.split())
        bw = int(bbox[2]) - int(bbox[0]) if len(bbox) == 4 else 0
        if btype == "margin_note" and (
            wc > 18 or bw > 380 or (wc >= 10 and bool(re.search(r"[a-z]{3,}[.?!]\s+[A-Z]", plain)))
        ):
            suspicious_blocks.append(
                {
                    "page_number": pnum,
                    "block_id": bid,
                    "type": btype,
                    "word_count": wc,
                    "bbox": bbox,
                    "tagged_text": str(b.get("tagged_text") or ""),
                }
            )
        elif btype == "body" and wc <= 8:
            near_outer = len(bbox) == 4 and ((bbox[0] <= 180 and bbox[2] <= 380) or bbox[0] >= 620)
            looks_head = bool(
                re.match(r"^(?:chapter|part|book|appendix|index|preface|introduction|section|contents)\b", plain, re.I)
            )
            if near_outer or looks_head:
                suspicious_blocks.append(
                    {
                        "page_number": pnum,
                        "block_id": bid,
                        "type": btype,
                        "word_count": wc,
                        "bbox": bbox,
                        "tagged_text": str(b.get("tagged_text") or ""),
                    }
                )

    for pnum in sorted(by_page):
        if pnum in locked_pages:
            continue
        content = [b for b in by_page[pnum] if b.get("type") not in _FURNITURE_SKIP_TYPES]
        for idx, b in enumerate(content):
            bid, btype = str(b["block_id"]), str(b.get("type") or "body")
            if bid in locked_blocks or btype in {"table_row", "illustration", "footnote"}:
                continue
            adj_margin_or_fig = any(
                content[j].get("type") in {"margin_note", "illustration"}
                for j in (idx - 1, idx, idx + 1)
                if 0 <= j < len(content)
            )
            bplain = str(b.get("plain_text") or "").strip()
            broken_edge = btype != "body" or (
                (idx == 0 and (not bplain or bplain[0].islower() or bplain[0] in "'\"‘“(["))
                or (idx == len(content) - 1 and bool(bplain) and bplain[-1] not in ".?!:\"”'’)]")
            )
            if not (pnum in zigzag_pages or adj_margin_or_fig or (idx in {0, len(content) - 1} and broken_edge)):
                continue
            tt = str(b.get("tagged_text") or "")
            snip = f"{tt[:55]} ... {tt[-55:]}" if len(tt) > 120 else tt
            bb_str = ",".join(str(v) for v in (b.get("bbox") or [0, 0, 1000, 1000]))
            paragraph_seams.append(f"p{pnum}|{bid}|{btype}|{bb_str}|{snip}")

    unlinked_fns = []
    for sec in ast_doc.get("sections") or []:
        for fn in sec.get("footnotes") or []:
            fp = int(fn.get("page_number") or 0)
            if not fn.get("is_unlinked") or fp in locked_pages:
                continue
            cands = [
                {
                    "page_number": cp,
                    "block_id": str(cb["block_id"]),
                    "type": cb.get("type"),
                    "tail": str(cb.get("tagged_text") or "")[-120:],
                }
                for cp in (fp - 1, fp)
                for cb in by_page.get(cp, [])
                if cb.get("type") in FOOTNOTE_CALLOUT_CARRIERS and str(cb["block_id"]) not in locked_blocks
            ]
            unlinked_fns.append(
                {
                    "note_id": fn.get("note_id"),
                    "page_number": fp,
                    "label": fn.get("label"),
                    "source_block_ids": fn.get("source_block_ids") or [],
                    "text": str(fn.get("tagged_text") or "")[:180],
                    "candidate_citing_blocks": cands[:12],
                }
            )

    return {
        "book_id": book.book_id,
        "title": book.title,
        "page_count": int((ast_doc.get("metadata") or {}).get("page_count") or len(by_page)),
        "chapter_map_locked": chapter_map_human_locked,
        "frontmatter_toc": frontmatter_toc,
        "assembled_sections": [
            {
                "section_id": s.get("section_id"),
                "kind": s.get("kind"),
                "title": s.get("title"),
                "start_page": s.get("start_page"),
                "end_page": s.get("end_page"),
                "node_count": len(s.get("nodes") or []),
            }
            for s in (ast_doc.get("sections") or [])
        ],
        "heading_tree": heading_tree,
        "suspicious_margin_and_body_blocks": suspicious_blocks,
        "paragraph_seams": paragraph_seams,
        "unlinked_footnotes": unlinked_fns,
    }


def chunk_structural_digest(digest: dict[str, Any], *, max_est_tokens: int = 85_000) -> list[dict[str, Any]]:
    est_tok = len(json.dumps(digest, ensure_ascii=False, separators=(",", ":"))) // 3
    if est_tok <= max_est_tokens:
        return [digest]
    sections = digest.get("assembled_sections") or []
    n_chunks = max(2, (est_tok + max_est_tokens - 1) // max_est_tokens)
    if len(sections) <= 1:
        max_p = max(1, int(digest.get("page_count") or 1))
        p_step = max(1, (max_p + n_chunks - 1) // n_chunks)
        windows = [(max(1, p - (1 if p > 1 else 0)), min(max_p, p + p_step)) for p in range(1, max_p + 1, p_step)]
    else:
        step = max(1, (len(sections) + n_chunks - 1) // n_chunks)
        windows = [
            (
                max(1, int(sections[i].get("start_page") or 1) - 2),
                int(sections[min(len(sections) - 1, i + step - 1)].get("end_page") or digest["page_count"]) + 2,
            )
            for i in range(0, len(sections), step)
        ]
    return [
        {
            **digest,
            "window_pages": [sp, ep],
            "heading_tree": [h for h in digest["heading_tree"] if sp <= int(h["page_number"]) <= ep],
            "suspicious_margin_and_body_blocks": [
                b for b in digest["suspicious_margin_and_body_blocks"] if sp <= int(b["page_number"]) <= ep
            ],
            "paragraph_seams": [
                b
                for b in digest["paragraph_seams"]
                if sp <= (int(b["page_number"]) if isinstance(b, dict) else int(str(b).split("|", 1)[0][1:])) <= ep
            ],
            "unlinked_footnotes": [f for f in digest["unlinked_footnotes"] if sp <= int(f["page_number"]) <= ep],
        }
        for sp, ep in windows
    ]


def verify_pass_a_char_conservation(
    op_spec: dict[str, Any],
    blocks_by_page: dict[int, list[dict[str, Any]]],
    *,
    audit_id: str,
    seq_idx: int,
    locked_pages: set[int],
    locked_blocks: set[str],
    model_name: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Hard Gate 1: reject any Pass A structural op deviating by >=1 non-whitespace character or tag."""
    pnum, bid = int(op_spec.get("page_number") or 0), str(op_spec.get("block_id") or "").strip()
    if not pnum or not bid or pnum in locked_pages or bid in locked_blocks:
        return None, None
    page_blocks = blocks_by_page.get(pnum) or []
    idx = next((i for i, b in enumerate(page_blocks) if str(b.get("block_id")) == bid), None)
    if idx is None:
        return None, None
    blk = page_blocks[idx]
    op, rationale = str(op_spec.get("op") or ""), str(op_spec.get("rationale") or "").strip()

    def _escalate(why: str) -> tuple[None, dict[str, Any]]:
        return None, {
            "page_number": pnum,
            "block_id": bid,
            "mode": "layout_seam",
            "rationale": f"pass_a_char_conservation_rejected: {why}",
        }

    corr: dict[str, Any] = {
        "correction_id": f"autoqa-struct-{audit_id}-{bid}-{seq_idx}",
        "page_number": pnum,
        "block_id_hint": bid,
        "anchor_text": str(blk.get("plain_text") or "")[:160],
        "op": op,
        "reviewer": f"audit-book:{model_name}",
        "note": f"Pass A structural audit: {rationale or op}",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    if op == "set_type":
        raw_rep = str(op_spec.get("replacement_type") or "").strip()
        rep_type = "margin_note" if raw_rep == "sidenote" else raw_rep
        if rep_type not in CONTENT_PRESERVING_TYPES or blk.get("type") not in CONTENT_PRESERVING_TYPES:
            return _escalate(f"disallowed set_type {blk.get('type')} -> {rep_type}")
        if rep_type == blk.get("type"):
            return None, None
        if rep_type == "table_caption":
            nxt_type = next(
                (b.get("type") for b in page_blocks[idx + 1 :] if b.get("type") not in _FURNITURE_SKIP_TYPES), None
            )
            if nxt_type != "table_row":
                return None, None
        bb = blk.get("bbox") or []
        if rep_type == "margin_note" and len(bb) == 4 and int(bb[1]) <= 95 and int(bb[3]) <= 120:
            return None, None
        if rep_type == "heading" and str(blk.get("plain_text") or "").strip().casefold() in {
            "page",
            "pages",
            "p.",
            "pp.",
        }:
            return None, None
        corr["replacement_type"] = rep_type
    elif op == "merge_with_next":
        if idx + 1 >= len(page_blocks):
            return _escalate("no next block")
        nxt = page_blocks[idx + 1]
        if str(nxt.get("block_id")) in locked_blocks:
            return None, None
        bt, nt = str(blk.get("type")), str(nxt.get("type"))
        if not (
            (bt in _PROSE_MERGE_TYPES and nt in _PROSE_MERGE_TYPES) or (bt == nt and bt in CONTENT_PRESERVING_TYPES)
        ):
            return _escalate(f"incompatible merge types {bt} + {nt}")
    elif op == "split_block":
        parts = op_spec.get("split_blocks") or []
        if not isinstance(parts, list) or len(parts) < 2:
            return _escalate("split_block requires >=2 parts")
        clean_parts = []
        for sp in parts:
            st = "margin_note" if sp.get("type") == "sidenote" else str(sp.get("type") or blk.get("type") or "body")
            if st not in CONTENT_PRESERVING_TYPES:
                return _escalate(f"disallowed split part type {st}")
            p_obj: dict[str, Any] = {"type": st, "tagged_text": str(sp.get("tagged_text") or "")}
            if "note_label" in sp:
                p_obj["note_label"] = sp["note_label"]
            clean_parts.append(p_obj)
        if _non_ws("".join(p["tagged_text"] for p in clean_parts)) != _non_ws(str(blk.get("tagged_text") or "")):
            return _escalate("split_block tagged_text deviated")
        corr["split_blocks"] = clean_parts
    else:
        return _escalate(f"unsupported op {op}")

    before_plain = _non_ws("".join(str(b.get("plain_text") or "") for b in page_blocks))
    before_tag = _non_ws("".join(str(b.get("tagged_text") or "") for b in page_blocks))
    after_blocks, rep = apply_book_corrections([dict(b) for b in page_blocks], [corr])
    if rep.get("applied") != 1 or rep.get("unmatched") != 0:
        return _escalate("apply_book_corrections failed")
    if _non_ws("".join(str(b.get("plain_text") or "") for b in after_blocks)) != before_plain:
        return _escalate("plain_text conservation failed")
    if (
        op in {"set_type", "split_block"}
        and _non_ws("".join(str(b.get("tagged_text") or "") for b in after_blocks)) != before_tag
    ):
        return _escalate("tagged_text conservation failed")
    return corr, None


def validate_chapter_map_proposal(
    proposal: list[dict[str, Any]],
    post_pass_a_blocks: list[dict[str, Any]],
    pages: list[dict[str, Any]],
    *,
    chapter_map_human_locked: bool,
    model_name: str,
) -> dict[str, Any] | None:
    """Enforce the 3-part curatorial `chapter_map.json` safety rule."""
    if chapter_map_human_locked or len(proposal) < 2:
        return None
    clean_blocks = [b for b in post_pass_a_blocks if b.get("type") not in _FURNITURE_SKIP_TYPES]
    if not clean_blocks:
        return None
    folio_by_page = solve_monotonic_folios(pages)
    page_count = len(pages) or int(clean_blocks[-1]["page_number"])
    auto_specs = _resolve_section_specs(Path("/nonexistent/chapter_map.json"), clean_blocks, folio_by_page, page_count)
    toc_cnt = sum(1 for b in clean_blocks if b.get("type") == "toc_entry")
    collapsed = len(auto_specs) <= 1 and (page_count >= 25 or toc_cnt >= 2)
    missed_toc = toc_cnt >= 3 and len(auto_specs) < max(2, toc_cnt // 2)
    if not (collapsed or missed_toc):
        return None

    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=True) as tf:
        json.dump({"generated_by": f"audit-book:{model_name}", "sections": proposal}, tf)
        tf.flush()
        resolved = _resolve_section_specs(Path(tf.name), clean_blocks, folio_by_page, page_count)
    if len(resolved) < 2:
        return None
    exp_start = 0
    for sec in resolved:
        sb, eb = sec.get("start_block_idx"), sec.get("end_block_idx")
        if sb is None or eb is None or int(sb) != exp_start or int(eb) <= int(sb):
            return None
        if int(sec["start_page"]) > int(sec["end_page"]):
            return None
        exp_start = int(eb)
    if exp_start != len(clean_blocks):
        return None
    return {"generated_by": f"audit-book:{model_name}", "sections": proposal}


def nonstale_machine_pages(
    base_run_id: str,
    pages: list[dict[str, Any]],
    blocks: list[dict[str, Any]],
    ledger: dict[str, Any],
) -> set[int]:
    """Return page numbers whose `machine_reread` ledger stamp matches `blocks`."""
    by_p: dict[int, list[dict[str, Any]]] = {}
    for b in blocks:
        by_p.setdefault(int(b["page_number"]), []).append(b)
    scan_sha = {int(p["page_number"]): str(p.get("source_page_sha256") or "") for p in pages}
    return {
        int(k)
        for k, rec in (ledger.get("pages") or {}).items()
        if rec.get("signoff_method") == SIGNOFF_MACHINE_REREAD
        and (rec.get("evidence") or {}).get("base_run_id") == base_run_id
        and rec.get("source_page_sha256") == scan_sha.get(int(k))
        and rec.get("page_text_sha256") == compute_page_text_sha256(by_p.get(int(k), []))
    }


def update_ledger_dict_hashes(
    ledger: dict[str, Any],
    base_run_id: str,
    pages: list[dict[str, Any]],
    post_blocks: list[dict[str, Any]],
    nonstale_pages: set[int],
) -> tuple[dict[str, Any], bool]:
    """Return a deep copy of `ledger` refreshing `page_text_sha256` on previously non-stale pages."""
    out = copy.deepcopy(ledger)
    pages_map = out.get("pages") or {}
    scan_sha = {int(p["page_number"]): str(p.get("source_page_sha256") or "") for p in pages}
    blocks_by_p: dict[int, list[dict[str, Any]]] = {}
    for b in post_blocks:
        blocks_by_p.setdefault(int(b["page_number"]), []).append(b)
    changed = False
    for pnum in nonstale_pages:
        rec = pages_map.get(str(pnum))
        if (
            rec
            and rec.get("signoff_method") == SIGNOFF_MACHINE_REREAD
            and (rec.get("evidence") or {}).get("base_run_id") == base_run_id
            and rec.get("source_page_sha256") == scan_sha.get(pnum)
        ):
            new_sha = compute_page_text_sha256(blocks_by_p.get(pnum, []))
            if rec.get("page_text_sha256") != new_sha:
                rec["page_text_sha256"] = new_sha
                changed = True
    return out, changed

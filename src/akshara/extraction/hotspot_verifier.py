"""Stage 2.5 Surgical 450-DPI VLM Hotspot & Witness Verifier ("VLMs Replace the Army").

Combines $0 deterministic cross-checks (OCR witness numeric near-misses, singleton proper-noun
near-misses, apparatus callout parity, and <unclear>/script drift) with targeted 450-DPI zoomed
VLM crops (`gemini-3.8-flash`, `MEDIA_RESOLUTION_ULTRA_HIGH`) to separate:
1. Authentic historical compositor foul-case slugs (preserved verbatim per Rule 4), vs.
2. Full-page VLM autoregressive smoothing, proper-noun typos, or merged unnumbered footnotes
   (emitted as anchor-matched `correction-v2` proposals ready for `akshara intake`).
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pymupdf

from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.core.cost import CostCeilingExceeded, CostLedger
from akshara.core.paths import RepoPaths
from akshara.core.pricing import conservative_call_reservation_usd, ensure_priced_routes
from akshara.core.schema import load_prompt, validate_data
from akshara.core.tags import extract_inline_markers, parse_tagged_text
from akshara.extraction.normalize import (
    split_note_label_markers,
    upgrade_colonial_table_blocks,
    upright_table_bboxes_for_page,
)
from akshara.proofing.corrections import record_machine_rereads
from akshara.providers import (
    ProviderRequest,
    ProviderSuccess,
    build_provider,
)
from akshara.source.pdf_ingest import compose_orientations, crop_normalized_bbox, resolve_page_prerotation
from akshara.validation.apparatus_and_integrity import (
    FOOTNOTE_CALLOUT_CARRIERS,
    validate_apparatus_and_integrity,
)
from akshara.validation.scripts_and_orthography import (
    PALEOGRAPHIC_RECORD_TYPE_LATIN,
    SUSPICIOUS_LATIN_CODEPOINTS,
    TRANSLITERATION_LATIN,
    validate_scripts_and_orthography,
)
from akshara.validation.tables import (
    group_table_blocks,
    render_stitched_column_strip_crop,
    validate_tables,
)

_MULTI_DIGIT_RE = re.compile(r"\b\d[\d,]{2,}\b")
_WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)


def _impossible_char(ch: str) -> bool:
    """A Latin letter no transliteration system in these books uses (`Ł`, `š`, `ĥ`): a misread, never ink."""
    if ch.isascii() or not unicodedata.name(ch, "").startswith("LATIN"):
        return False
    return ch in SUSPICIOUS_LATIN_CODEPOINTS or (
        ch not in TRANSLITERATION_LATIN and ch not in PALEOGRAPHIC_RECORD_TYPE_LATIN
    )


def impossible_character_fixes(orig_tagged: str, zoom_plain: str) -> tuple[str, list[str]]:
    """Replace a word holding an impossible letter by the close-up reading of the same word.

    Only when the close-up has exactly one word of the same length that matches at every other position and holds
    no impossible letter (`PŁros` -> `Pōros`). Anything less certain stays a review item.
    """
    zoom_words = {unicodedata.normalize("NFC", w) for w in _WORD_RE.findall(zoom_plain)}
    new_tagged, notes = orig_tagged, []
    for word in dict.fromkeys(_WORD_RE.findall(unicodedata.normalize("NFC", orig_tagged))):
        bad = [i for i, ch in enumerate(word) if _impossible_char(ch)]
        if not bad:
            continue
        matches = {
            z
            for z in zoom_words
            if len(z) == len(word)
            and not any(_impossible_char(c) for c in z)
            and all(z[i] == word[i] for i in range(len(word)) if i not in bad)
        }
        if len(matches) == 1:
            fixed = matches.pop()
            new_tagged = re.sub(rf"(?<!\w){re.escape(word)}(?!\w)", fixed, new_tagged)
            notes.append(f"{word} -> {fixed}")
    return new_tagged, notes


_PROPER_NOUN_RE = re.compile(r"\b[A-Z][a-z]{5,}\b")
_LATIN_WORD_RE = re.compile(r"\b[^\W\d_]{4,}\b")
_LEADING_SUP_NOTE_RE = re.compile(r"^\s*(?:<sup>[^<]+</sup>|\(\d+\)|\d+[.)])\s*")
_FRENCH_LOANWORD_STEMS = frozenset(
    {
        "role",
        "roles",
        "regime",
        "regimes",
        "elite",
        "elites",
        "resume",
        "cafe",
        "naive",
        "fete",
        "debris",
        "depot",
        "protege",
        "entrepot",
        "facade",
        "melee",
        "coupe",
    }
)


def compute_singleton_accent_flecks(
    blocks_by_page: dict[int, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """$0 cross-check catching 1-off ink/bleed-through diacritic flecks (`cáste` x1 vs `caste` x18)."""
    by_stem_bare: dict[str, Counter[str]] = defaultdict(Counter)
    by_stem_diac: dict[str, list[tuple[int, str, str]]] = defaultdict(list)

    for pnum, blocks in sorted(blocks_by_page.items()):
        for blk in blocks:
            if blk.get("type") in {"running_header", "folio", "scanner_residue", "noise"}:
                continue
            bid = str(blk["block_id"])
            for tok in _LATIN_WORD_RE.findall(str(blk.get("plain_text") or "")):
                if tok.isascii():
                    by_stem_bare[tok.casefold()][tok] += 1
                    continue
                nfd = unicodedata.normalize("NFD", tok)
                stripped = "".join(ch for ch in nfd if not unicodedata.combining(ch))
                if len(stripped) == len(tok) and stripped.isascii() and stripped.isalpha():
                    by_stem_diac[stripped.casefold()].append((pnum, bid, tok))

    findings: list[dict[str, Any]] = []
    for stem, diac_occ in sorted(by_stem_diac.items()):
        if stem in _FRENCH_LOANWORD_STEMS or len(diac_occ) != 1:
            continue
        bare_counts = by_stem_bare.get(stem)
        if not bare_counts or sum(bare_counts.values()) < 3:
            continue
        pnum, bid, diac_tok = diac_occ[0]
        nfd = unicodedata.normalize("NFD", diac_tok)
        cand = "".join(ch for ch in nfd if not unicodedata.combining(ch))
        findings.append(
            {
                "page_number": pnum,
                "block_id": bid,
                "extracted_word": diac_tok,
                "bare_candidate": cand,
            }
        )
    return findings


def compute_witness_proper_noun_diffs(
    blocks_by_page: dict[int, list[dict[str, Any]]],
    preflights: dict[int, Any],
) -> list[dict[str, Any]]:
    """$0 cross-check catching 1-char proper-noun VLM slips on book-wide singletons vs. PDF OCR witness."""
    word_counts: Counter[str] = Counter()
    for blocks in blocks_by_page.values():
        for blk in blocks:
            if blk.get("type") in {"running_header", "folio", "scanner_residue", "noise"}:
                continue
            for w in _PROPER_NOUN_RE.findall(str(blk.get("plain_text") or "")):
                word_counts[w] += 1

    findings: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()
    for pnum, blocks in sorted(blocks_by_page.items()):
        pf = preflights.get(pnum)
        if pf is None or int(getattr(pf, "witness_char_count", 0) or 0) < 60:
            continue
        dehyph_witness = re.sub(r"-\s*\n\s*", "", str(getattr(pf, "witness_text", "") or ""))
        wit_caps = set(_PROPER_NOUN_RE.findall(dehyph_witness))
        if not wit_caps:
            continue

        for blk in blocks:
            if blk.get("type") in {"running_header", "folio", "scanner_residue", "noise"}:
                continue
            bid = str(blk["block_id"])
            plain = str(blk.get("plain_text") or "")
            for v_word in _PROPER_NOUN_RE.findall(plain):
                if word_counts[v_word] != 1 or v_word in wit_caps:
                    continue
                if (bid, v_word) in seen_pairs:
                    continue
                close = [
                    w_word
                    for w_word in wit_caps
                    if len(w_word) == len(v_word)
                    and w_word[0] == v_word[0]
                    and sum(1 for a, b in zip(w_word, v_word) if a != b) == 1
                ]
                if close:
                    seen_pairs.add((bid, v_word))
                    findings.append(
                        {
                            "page_number": pnum,
                            "block_id": bid,
                            "extracted_word": v_word,
                            "witness_candidates": sorted(close)[:3],
                        }
                    )
    return findings


_UNCLEAR_SPAN_SPLIT_RE = re.compile(r"(<unclear>.*?</unclear>)", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")


def _resolve_unclear_spans_from_zoom(orig_tagged: str, z_plain: str) -> tuple[str, int]:
    """Resolve ONLY `<unclear>...</unclear>` substrings using `SequenceMatcher`-aligned flanking text from `z_plain`."""
    if "<unclear" not in orig_tagged.lower() or not z_plain.strip():
        return orig_tagged, 0
    _, orig_plain, _ = parse_tagged_text(orig_tagged)
    norm_o = re.sub(r"\s+", " ", orig_plain).strip()
    norm_z = re.sub(r"\s+", " ", z_plain).strip()
    if len(norm_z) < max(8, int(len(norm_o) * 0.85)):
        return orig_tagged, 0
    if SequenceMatcher(None, norm_o, norm_z, autojunk=False).ratio() < 0.85:
        return orig_tagged, 0

    parts = _UNCLEAR_SPAN_SPLIT_RE.split(orig_tagged)
    if len(parts) < 3:
        return orig_tagged, 0

    # Map every original plain index -> index in `z_plain` where exact `"equal"` alignment holds
    opcodes = SequenceMatcher(None, orig_plain, z_plain, autojunk=False).get_opcodes()
    o_to_z_left: dict[int, int] = {}
    o_to_z_right: dict[int, int] = {}
    for tag, i1, i2, j1, j2 in opcodes:
        if tag == "equal":
            for k in range(i2 - i1):
                o_to_z_right[i1 + k] = j1 + k
                o_to_z_left[i1 + k + 1] = j1 + k + 1

    o_pos = 0
    out_parts: list[str] = []
    resolved_cnt = 0
    for idx, part in enumerate(parts):
        if idx % 2 == 0:
            plain_seg = _TAG_RE.sub("", part)
            o_pos += len(plain_seg)
            out_parts.append(part)
            continue

        inner_match = re.match(r"^<unclear>(.*)</unclear>$", part, re.IGNORECASE | re.DOTALL)
        if not inner_match:
            plain_seg = _TAG_RE.sub("", part)
            o_pos += len(plain_seg)
            out_parts.append(part)
            continue
        inner_tagged = inner_match.group(1)
        inner_plain = _TAG_RE.sub("", inner_tagged)
        span_start = o_pos
        span_end = o_pos + len(inner_plain)
        o_pos = span_end

        if span_start == 0:
            z_start: int | None = 0
        else:
            req_l = min(5, span_start)
            z_start = (
                o_to_z_left.get(span_start)
                if all((span_start - step) in o_to_z_left for step in range(req_l))
                else None
            )

        if span_end == len(orig_plain):
            z_end: int | None = len(z_plain)
        else:
            req_r = min(5, len(orig_plain) - span_end)
            z_end = (
                o_to_z_right.get(span_end) if all((span_end + step) in o_to_z_right for step in range(req_r)) else None
            )

        if (
            z_start is not None
            and z_end is not None
            and z_start <= z_end
            and (z_end - z_start) <= max(12, len(inner_plain) * 3)
        ):
            repl = z_plain[z_start:z_end]
            if (repl or not inner_plain) and "<unclear" not in repl.lower():
                out_parts.append(repl)
                resolved_cnt += 1
                continue
        out_parts.append(part)

    return "".join(out_parts), resolved_cnt


def _load_witness_preflights_for_run(
    run_dir: Path,
    pdf_path: Path,
    extracted_pages: list[int],
) -> dict[int, Any]:
    ev_witness_dir = run_dir / "evidence" / "witnesses"
    legacy_root_dir = run_dir / "witnesses"
    legacy_sing_dir = run_dir / "evidence" / "witness"
    if ev_witness_dir.is_dir():
        witness_dir = ev_witness_dir
    elif legacy_root_dir.is_dir():
        witness_dir = legacy_root_dir
    else:
        witness_dir = legacy_sing_dir
    preflights: dict[int, Any] = {}
    missing_pages: list[int] = []
    for pnum in extracted_pages:
        w_file = witness_dir / f"page_{pnum:04d}.txt"
        if w_file.is_file():
            txt = w_file.read_text(encoding="utf-8", errors="replace")
            preflights[pnum] = SimpleNamespace(witness_text=txt, witness_char_count=len(txt.strip()))
        else:
            missing_pages.append(pnum)

    if missing_pages and pdf_path.is_file():
        with pymupdf.open(pdf_path) as doc:
            for pnum in missing_pages:
                if 1 <= pnum <= len(doc):
                    txt = doc[pnum - 1].get_text("text") or ""
                    preflights[pnum] = SimpleNamespace(witness_text=txt, witness_char_count=len(txt.strip()))
    return preflights


def _compute_numeric_diffs(
    blocks_by_page: dict[int, list[dict[str, Any]]],
    preflights: dict[int, Any],
) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for pnum, blocks in sorted(blocks_by_page.items()):
        pf = preflights.get(pnum)
        if pf is None or int(getattr(pf, "witness_char_count", 0) or 0) < 60:
            continue
        wit_nums = {m.replace(",", "") for m in _MULTI_DIGIT_RE.findall(str(pf.witness_text or ""))}
        if not wit_nums:
            continue
        for blk in blocks:
            if blk.get("type") in {"running_header", "folio", "scanner_residue", "noise"}:
                continue
            for raw_num in _MULTI_DIGIT_RE.findall(str(blk.get("plain_text") or "")):
                norm_num = raw_num.replace(",", "")
                if norm_num in wit_nums or len(norm_num) < 3:
                    continue
                close = [
                    w
                    for w in wit_nums
                    if len(w) == len(norm_num) and sum(1 for a, b in zip(w, norm_num) if a != b) == 1
                ]
                if close:
                    findings.append(
                        {
                            "page_number": pnum,
                            "block_id": str(blk["block_id"]),
                            "extracted_number": raw_num,
                            "witness_candidates": sorted(close)[:3],
                        }
                    )
    return findings


def compute_table_row_internal_disagreements(
    blocks_by_page: dict[int, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Flag `table_row` blocks whose `tagged_text` multi-digit numbers disagree with their `cells` numbers."""
    findings: list[dict[str, Any]] = []
    num_re = re.compile(r"\d+(?:,\d+)*(?:[·.]\d+)?")
    tag_strip = re.compile(r"<[^>]+>")
    for pnum, blocks in sorted(blocks_by_page.items()):
        for blk in blocks:
            if blk.get("type") != "table_row" or not blk.get("cells"):
                continue
            tt_nums = num_re.findall(tag_strip.sub(" ", str(blk.get("tagged_text") or "")))
            cell_nums = num_re.findall(" ".join(tag_strip.sub(" ", str(c.get("text") or "")) for c in blk["cells"]))
            if tt_nums != cell_nums:
                findings.append(
                    {
                        "page_number": pnum,
                        "block_id": str(blk["block_id"]),
                        "tagged_numbers": tt_nums,
                        "cell_numbers": cell_nums,
                    }
                )
    return findings


_COL_MISMATCH_MSG_RE = re.compile(r"^Column (\d+) states total\b")
_COMPOUND_MISMATCH_MSG_RE = re.compile(r"^Compound \S+ columns (\d+)\.\.(\d+) state a total\b")
_ROW_TOTAL_OR_SUBTOTAL_RE = re.compile(r"^\s*(?:grand\s+|general\s+|sub-?)?totals?\b", re.IGNORECASE)


def _compute_row_logical_cell_map(rows: list[dict[str, Any]]) -> dict[str, dict[int, int]]:
    """Map `block_id -> {logical_col_idx: physical_cell_idx}` for non-spanning (`colspan==1`) cells."""
    out: dict[str, dict[int, int]] = {}
    active_rowspans: dict[int, int] = {}
    for row in rows:
        bid = str(row.get("block_id") or "")
        mapping: dict[int, int] = {}
        new_rowspans: dict[int, int] = {}
        col_i = 0
        for cell_idx, cell in enumerate(row.get("cells") or []):
            while active_rowspans.get(col_i, 0) > 0:
                col_i += 1
            cs = max(1, int(cell.get("colspan") or 1))
            rs = max(1, int(cell.get("rowspan") or 1))
            if cs == 1 and rs == 1:
                mapping[col_i] = cell_idx
            if rs > 1:
                for span_c in range(col_i, col_i + cs):
                    new_rowspans[span_c] = max(new_rowspans.get(span_c, 0), rs - 1)
            col_i += cs
        decayed: dict[int, int] = {}
        for c_k, rem in active_rowspans.items():
            if rem > 1:
                decayed[c_k] = rem - 1
        decayed.update(new_rowspans)
        active_rowspans = decayed
        if bid:
            out[bid] = mapping
    return out


def _detect_two_col_stub(data_rows: list[dict[str, Any]], col_count: int) -> int:
    if col_count < 4 or not data_rows:
        return 1
    c0_vals = [
        str((r["cells"][0].get("plain_text") or r["cells"][0].get("text") or "")).strip()
        for r in data_rows
        if len(r.get("cells") or []) >= 2
    ]
    c1_vals = [
        str((r["cells"][1].get("plain_text") or r["cells"][1].get("text") or "")).strip()
        for r in data_rows
        if len(r.get("cells") or []) >= 2
    ]
    if not c0_vals:
        return 1
    empty_c0 = sum(1 for v in c0_vals if not v)
    num_c0 = sum(1 for v in c0_vals if v.rstrip(".").isdigit())
    alpha_c1 = sum(1 for v in c1_vals if any(ch.isalpha() for ch in v))
    if alpha_c1 >= max(1, int(len(c1_vals) * 0.5)) and (
        empty_c0 >= int(len(c0_vals) * 0.4) or num_c0 >= int(len(c0_vals) * 0.7)
    ):
        return 2
    return 1


def _is_total_or_subtotal_row(blk: dict[str, Any]) -> bool:
    role = str(blk.get("table_role") or "")
    if role in {"header", "subheader"}:
        return False
    if role in {"total", "subtotal"}:
        return True
    first = ""
    for c in blk.get("cells") or []:
        t = str(c.get("plain_text") or c.get("text") or "").strip()
        if t:
            first = t
            break
    return bool(_ROW_TOTAL_OR_SUBTOTAL_RE.match(first))


def collect_table_column_strip_targets(
    blocks: list[dict[str, Any]],
    *,
    page_orientations: dict[int, str] | None = None,
) -> list[dict[str, Any]]:
    """Identify flagged `table_arithmetic` columns with 450-DPI stub+column crop bounds (excluding Total rows)."""
    table_items = validate_tables(blocks)
    if not table_items:
        return []
    groups = group_table_blocks(upgrade_colonial_table_blocks(blocks))
    group_by_bid: dict[str, list[dict[str, Any]]] = {
        str(b["block_id"]): g for g in groups for b in g if b.get("block_id")
    }
    targets: list[dict[str, Any]] = []
    seen: set[tuple[int, str, int]] = set()
    for it in table_items:
        if it.category != "table_total_mismatch" or it.validator != "table_arithmetic" or not it.block_id:
            continue
        msg = str(it.message or "")
        col_indices: list[int] = []
        m_single = _COL_MISMATCH_MSG_RE.match(msg)
        if m_single:
            col_indices = [int(m_single.group(1)) - 1]
        else:
            m_comp = _COMPOUND_MISMATCH_MSG_RE.match(msg)
            if not m_comp:
                continue
            c_start = int(m_comp.group(1)) - 1
            c_end = int(m_comp.group(2)) - 1
            if c_end - c_start + 1 >= 4:
                col_indices = [c_start + 1, max(c_start + 1, c_end - 1)]
            else:
                col_indices = [(c_start + c_end) // 2]

        totals_bid = str(it.block_id)
        pnum = int(it.page_number)
        grp = group_by_bid.get(totals_bid)
        if not grp:
            continue
        page_rows = [
            b
            for b in grp
            if int(b.get("page_number") or 0) == pnum and (b.get("bbox") or [0, 0, 1000, 1000]) != [0, 0, 1000, 1000]
        ]
        tot_pos = next((idx for idx, b in enumerate(page_rows) if str(b.get("block_id")) == totals_bid), None)
        if tot_pos is None or tot_pos == 0:
            continue
        # Scope subtable to rows strictly between the immediately preceding `total` block on this page and `totals_blk`
        prev_tot_pos = max(
            (i for i in range(tot_pos) if str(page_rows[i].get("table_role") or "") == "total"),
            default=-1,
        )
        sub_rows = page_rows[prev_tot_pos + 1 : tot_pos + 1]
        if prev_tot_pos >= 0 and not any(r.get("table_role") in {"header", "subheader"} for r in sub_rows):
            shared_headers = [r for r in page_rows[:prev_tot_pos] if r.get("table_role") in {"header", "subheader"}]
        else:
            shared_headers = []

        p_orient = (page_orientations or {}).get(pnum, "upright")
        upright_bbs = upright_table_bboxes_for_page(sub_rows, p_orient, totals_block_id=totals_bid)
        bbox_by_bid = {str(r.get("block_id")): bb for r, bb in zip(sub_rows, upright_bbs)}
        totals_bb = bbox_by_bid[totals_bid]
        non_totals = [r for r in sub_rows[:-1] if r.get("table_role") != "total"]
        if not non_totals:
            continue

        all_sub_bbs = list(bbox_by_bid.values())
        if shared_headers:
            hdr_bbs = upright_table_bboxes_for_page(shared_headers, p_orient)
            for r, bb in zip(shared_headers, hdr_bbs):
                bbox_by_bid[str(r.get("block_id"))] = bb
            all_sub_bbs.extend(hdr_bbs)

        tbbox = [
            min(int(bb[0]) for bb in all_sub_bbs),
            min(int(bb[1]) for bb in all_sub_bbs),
            max(int(bb[2]) for bb in all_sub_bbs),
            max(int(bb[3]) for bb in all_sub_bbs),
        ]
        tot_y0 = int(totals_bb[1])
        non_tot_bbs = [bbox_by_bid[str(r.get("block_id"))] for r in non_totals]
        non_tot_y0 = min(int(bb[1]) for bb in non_tot_bbs)
        non_tot_y1 = max(int(bb[3]) for bb in non_tot_bbs)
        y_top = max(0, non_tot_y0 - 6)
        y_end_no_tot = min(non_tot_y1, max(non_tot_y0 + 4, tot_y0 - 2))

        mask_y_spans = sorted(
            (
                max(y_top, int(bbox_by_bid[str(r["block_id"])][1])),
                min(y_end_no_tot, int(bbox_by_bid[str(r["block_id"])][3])),
            )
            for r in non_totals
            if _is_total_or_subtotal_row(r)
        )
        mask_y_spans = [(y0, y1) for y0, y1 in mask_y_spans if y1 > y0]

        data_rows = [
            r
            for r in non_totals
            if r.get("table_role") not in {"header", "subheader", "subtotal", "total"}
            and not _is_total_or_subtotal_row(r)
        ]
        width_samples = [
            sum(max(1, int(c.get("colspan") or 1)) for c in (r.get("cells") or []))
            for r in [*data_rows, sub_rows[-1]]
            if r.get("cells")
        ]
        col_count = Counter(width_samples).most_common(1)[0][0] if width_samples else 2
        stub_cols = _detect_two_col_stub(data_rows, col_count)
        cell_map_by_bid = _compute_row_logical_cell_map(sub_rows)

        for col_idx in col_indices:
            if col_idx < 0 or col_idx >= col_count or (pnum, totals_bid, col_idx) in seen:
                continue
            seen.add((pnum, totals_bid, col_idx))
            targets.append(
                {
                    "page_number": pnum,
                    "totals_block_id": totals_bid,
                    "col_idx": col_idx,
                    "col_count": col_count,
                    "stub_cols": stub_cols,
                    "table_bbox": tbbox,
                    "y_range_no_total": [y_top, y_end_no_tot],
                    "mask_y_spans_norm": mask_y_spans,
                    "data_rows": data_rows,
                    "cell_map_by_bid": cell_map_by_bid,
                    "message": it.message,
                }
            )
    return targets


def _norm_stub_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").casefold()).strip()


def _cell_norm_key(cell: dict[str, Any]) -> str:
    return _norm_stub_key(str(cell.get("plain_text") or cell.get("text") or ""))


def _release_hv_error_or_record(
    ledger: CostLedger,
    reserved: float,
    stage: str,
    provider: Any,
    res: Any,
    *,
    page_number: int | None = None,
) -> None:
    prov = (getattr(res, "provenance", None) or {}) if res is not None else {}
    cost_usd = float(prov.get("cost_estimate_usd") or 0.0)
    in_tok = int(prov.get("input_tokens") or 0)
    out_tok = int(prov.get("output_tokens") or 0)
    th_tok = int(prov.get("thoughts_tokens") or 0)
    if cost_usd > 0.0 or in_tok > 0 or out_tok > 0 or th_tok > 0:
        ledger.release_and_record(
            reserved,
            stage=stage,
            provider=prov.get("provider", getattr(provider, "name", "gemini")),
            model=prov.get("model", getattr(provider, "model", "unknown")),
            cost_usd=cost_usd,
            page_number=page_number,
            input_tokens=in_tok,
            cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
            output_tokens=out_tok,
            thoughts_tokens=th_tok,
            status=str(getattr(getattr(res, "kind", None), "value", "error") or "error"),
        )
    else:
        ledger.release_without_spend(reserved)


def _match_column_strip_corrections(
    target: dict[str, Any],
    z_blocks: list[dict[str, Any]],
    window_cols: list[int],
) -> list[tuple[dict[str, Any], list[dict[str, Any]], list[str]]]:
    """Detect 1-col horizontal shifts or cell digit/fraction misreads (1..3 rows) from 450-DPI strip blocks."""
    win_indices = [c - 1 for c in window_cols]
    orig_data_rows = [r for r in (target.get("data_rows") or []) if r.get("cells")]
    stub_cols = int(target.get("stub_cols") or 1)
    cell_map_by_bid = target.get("cell_map_by_bid") or {}

    z_data_rows = [
        zb
        for zb in z_blocks
        if zb.get("type") == "table_row"
        and zb.get("table_role") not in {"header", "subheader", "total", "subtotal"}
        and len(zb.get("cells") or []) >= 1 + len(win_indices)
    ]

    def _row_matches_stub(orig_row: dict[str, Any], z_stubs: list[dict[str, Any]]) -> bool:
        oc = orig_row.get("cells") or []
        o0 = _cell_norm_key(oc[0]) if oc else ""
        o1 = _cell_norm_key(oc[1]) if len(oc) > 1 else ""
        z0 = _cell_norm_key(z_stubs[0]) if z_stubs else ""
        z1 = _cell_norm_key(z_stubs[1]) if len(z_stubs) > 1 else ""
        if len(z_stubs) >= 2:
            if z1 and o1:
                return z1 == o1 and (not z0 or not o0 or z0 == o0)
            return bool(z0 and o0 and z0 == o0)
        if not z0:
            return False
        if z0 == o0:
            return True
        if (not o0 or stub_cols >= 2) and z0 == o1:
            return True
        if stub_cols >= 2 and o0 and o1 and z0 == f"{o0} {o1}".strip():
            return True
        return False

    diffs: list[tuple[dict[str, Any], list[dict[str, Any]], list[str]]] = []
    cursor = 0
    positional_fallback_ok = len(z_data_rows) == len(orig_data_rows)
    for z_idx, zb in enumerate(z_data_rows):
        z_cells = zb.get("cells") or []
        z_stub_len = min(max(1, stub_cols), len(z_cells) - len(win_indices))
        z_stubs = z_cells[:z_stub_len]
        z_win = [str(c.get("text") or "").strip() for c in z_cells[z_stub_len : z_stub_len + len(win_indices)]]
        if len(z_win) != len(win_indices):
            continue

        matched_idx: int | None = None
        for j in range(cursor, len(orig_data_rows)):
            if _row_matches_stub(orig_data_rows[j], z_stubs):
                matched_idx = j
                break
        if matched_idx is None and positional_fallback_ok:
            oc = orig_data_rows[z_idx].get("cells") or []
            if z_idx >= cursor and not any(_cell_norm_key(c) for c in z_stubs) and not _cell_norm_key(oc[0]):
                matched_idx = z_idx
        if matched_idx is None:
            continue

        orig_row = orig_data_rows[matched_idx]
        cursor = matched_idx + 1
        bid = str(orig_row.get("block_id") or "")
        rmap = cell_map_by_bid.get(bid)
        if rmap is None:
            rmap = _compute_row_logical_cell_map([orig_row]).get(bid, {i: i for i in range(len(orig_row["cells"]))})

        updated = [dict(c) for c in orig_row["cells"]]
        notes: list[str] = []
        for idx, z_val in zip(win_indices, z_win):
            phys_idx = rmap.get(idx)
            if phys_idx is None or phys_idx >= len(updated):
                continue
            cell_obj = updated[phys_idx]
            if int(cell_obj.get("colspan") or 1) > 1 or int(cell_obj.get("rowspan") or 1) > 1:
                continue
            o_val = str(cell_obj.get("plain_text") or cell_obj.get("text") or "").strip()
            z_plain = parse_tagged_text(z_val)[1].strip()
            if z_plain != o_val and (z_plain or o_val):
                updated[phys_idx]["text"] = z_val
                updated[phys_idx]["plain_text"] = z_plain
                notes.append(f"C{idx + 1:02d}: {o_val!r} -> {z_plain!r}")
        if notes:
            diffs.append((orig_row, updated, notes))
    return diffs[:3] if 1 <= len(diffs) <= 3 else []


def _match_column_strip_correction(
    target: dict[str, Any],
    z_blocks: list[dict[str, Any]],
    window_cols: list[int],
) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]] | None:
    """Backward-compatible single-row wrapper around `_match_column_strip_corrections`."""
    diffs = _match_column_strip_corrections(target, z_blocks, window_cols)
    return diffs[0] if len(diffs) == 1 else None


def collect_run_hotspots(
    pages: list[dict[str, Any]],
    blocks: list[dict[str, Any]],
    preflights: dict[int, Any],
) -> dict[str, Any]:
    """Identify all block-level and apparatus-band hotspots at $0 before any VLM call."""
    blocks_by_page: dict[int, list[dict[str, Any]]] = {}
    blocks_by_id: dict[str, dict[str, Any]] = {}
    for blk in blocks:
        p = int(blk["page_number"])
        blocks_by_page.setdefault(p, []).append(blk)
        blocks_by_id[str(blk["block_id"])] = blk

    page_orient_by_num = {int(p["page_number"]): str(p.get("page_orientation") or "upright") for p in pages}
    numeric_diffs = _compute_numeric_diffs(blocks_by_page, preflights)
    proper_noun_diffs = compute_witness_proper_noun_diffs(blocks_by_page, preflights)
    diacritic_flecks = compute_singleton_accent_flecks(blocks_by_page)
    table_self_diffs = compute_table_row_internal_disagreements(blocks_by_page)
    col_strip_targets = collect_table_column_strip_targets(blocks, page_orientations=page_orient_by_num)
    apparatus_items = validate_apparatus_and_integrity(pages, blocks)
    script_items = validate_scripts_and_orthography(blocks)

    block_targets: dict[str, dict[str, Any]] = {}

    def _ensure_btarget(bid: str) -> dict[str, Any] | None:
        blk = blocks_by_id.get(bid)
        if blk is None:
            return None
        bbox = blk.get("bbox") or [0, 0, 1000, 1000]
        if bbox == [0, 0, 1000, 1000]:
            return None
        if bid not in block_targets:
            block_targets[bid] = {
                "page_number": int(blk["page_number"]),
                "block_id": bid,
                "block": blk,
                "reasons": [],
                "numeric_diffs": [],
                "proper_noun_diffs": [],
                "diacritic_flecks": [],
            }
        return block_targets[bid]

    for nd in numeric_diffs:
        t = _ensure_btarget(nd["block_id"])
        if t is not None:
            if "witness_numeric_diff" not in t["reasons"]:
                t["reasons"].append("witness_numeric_diff")
            t["numeric_diffs"].append(nd)

    for pd in proper_noun_diffs:
        t = _ensure_btarget(pd["block_id"])
        if t is not None:
            if "witness_proper_noun_diff" not in t["reasons"]:
                t["reasons"].append("witness_proper_noun_diff")
            t["proper_noun_diffs"].append(pd)

    for df in diacritic_flecks:
        t = _ensure_btarget(df["block_id"])
        if t is not None:
            if "singleton_diacritic_fleck" not in t["reasons"]:
                t["reasons"].append("singleton_diacritic_fleck")
            t["diacritic_flecks"].append(df)

    for tsd in table_self_diffs:
        t = _ensure_btarget(tsd["block_id"])
        if t is not None and "table_row_internal_disagreement" not in t["reasons"]:
            t["reasons"].append("table_row_internal_disagreement")

    for sit in script_items:
        if sit.category in {"unclear_ink_span", "orthographic_diacritic_drift", "script_anomaly"} and sit.block_id:
            t = _ensure_btarget(str(sit.block_id))
            if t is not None and sit.category not in t["reasons"]:
                t["reasons"].append(sit.category)

    apparatus_pages: dict[int, list[str]] = {}
    for ait in apparatus_items:
        if ait.category in {"footnote_marker_mismatch", "unlabelled_footnote"} and ait.page_number > 0:
            apparatus_pages.setdefault(int(ait.page_number), []).append(ait.message)

    apparatus_targets: list[dict[str, Any]] = []
    for pnum, msgs in sorted(apparatus_pages.items()):
        p_blks = blocks_by_page.get(pnum, [])
        fn_blks = [
            b
            for b in p_blks
            if b.get("type") == "footnote" and (b.get("bbox") or [0, 0, 1000, 1000]) != [0, 0, 1000, 1000]
        ]
        if not fn_blks:
            continue
        callouts: list[str] = []
        labelled: set[str] = set()
        for b in p_blks:
            if b.get("type") in FOOTNOTE_CALLOUT_CARRIERS:
                callouts.extend(extract_inline_markers(str(b.get("tagged_text") or "")))
            if b.get("type") == "footnote" and b.get("note_label") is not None:
                for m_lbl in split_note_label_markers(str(b["note_label"])) or (str(b["note_label"]),):
                    labelled.add(m_lbl)
        missing_markers = [c for c in dict.fromkeys(callouts) if c not in labelled]
        min_y0 = min(int(b["bbox"][1]) for b in fn_blks)
        max_y1 = max(int(b["bbox"][3]) for b in fn_blks)
        band_bbox = [0, max(0, min_y0 - 25), 1000, min(1000, max_y1 + 25)]
        apparatus_targets.append(
            {
                "page_number": pnum,
                "bbox": band_bbox,
                "footnote_blocks": fn_blks,
                "missing_markers": missing_markers,
                "messages": msgs,
            }
        )

    ordered_btargets = sorted(
        block_targets.values(),
        key=lambda x: (int(x["page_number"]), int(x["block"].get("reading_order") or 0)),
    )
    return {
        "block_targets": ordered_btargets,
        "apparatus_targets": apparatus_targets,
        "column_strip_targets": col_strip_targets,
        "numeric_diff_count": len(numeric_diffs),
        "proper_noun_diff_count": len(proper_noun_diffs),
    }


def verify_existing_run_hotspots(
    book_id: str,
    *,
    verify_id: str,
    run_id: str | None = None,
    source_pdf_path: str | Path | None = None,
    cost_ceiling_usd: float = 0.05,
    model_override: str | None = None,
    thinking_level: str = "low",
    service_tier: str | None = None,
    provider_override: Any = None,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    """Run non-mutating 450-DPI surgical VLM verification on a run's hotspots and emit a `correction-v2` proposal."""
    t0 = time.monotonic()
    started_iso = datetime.now(timezone.utc).isoformat()
    repo = paths or RepoPaths.from_root()
    book = BookConfig.load(book_id, paths=repo)
    base_run_id = book.resolve_run_id(run_id)
    base_run_dir = repo.find_run_dir(book_id, base_run_id)

    blocks_path = base_run_dir / "ir" / "blocks.json"
    if not blocks_path.is_file():
        raise FileNotFoundError(f"BlockIR not found at {blocks_path}")
    envelope = json.loads(blocks_path.read_text(encoding="utf-8"))

    resolved_pdf = book.resolve_source_pdf_path(source_pdf_path, paths=repo)
    if resolved_pdf is None or not resolved_pdf.is_file():
        raise FileNotFoundError(f"Source PDF not found for `{book_id}`; needed for 450-DPI surgical crops.")

    settings = book.resolved_extraction_settings(paths=repo)
    if model_override:
        if "/" in model_override:
            prov_name, model_name = (part.strip() for part in model_override.split("/", 1))
        else:
            prov_name, model_name = "gemini", model_override.strip()
    else:
        prov_name = str(settings.get("primary_provider") or "gemini")
        model_name = str(settings.get("primary_model") or "gemini-3.8-flash")
    if provider_override is None:
        ensure_priced_routes([(prov_name, model_name)], root=str(repo.root))
    provider = provider_override or build_provider(prov_name, model_name)

    verify_root = repo.run_dir(book_id, verify_id, kind="experiment")
    crops_dir = verify_root / "evidence" / "renders"
    crops_dir.mkdir(parents=True, exist_ok=True)
    crop_reserve = (
        0.004
        if getattr(provider, "name", "") == "mock"
        else conservative_call_reservation_usd(prov_name, model_name, is_crop=True, root=str(repo.root))
    )
    ledger = CostLedger(
        verify_root / "cost_ledger.json",
        ceiling_usd=cost_ceiling_usd,
        default_reservation_usd=crop_reserve,
    )

    pages = envelope.get("pages") or []
    blocks = envelope.get("blocks") or []
    page_orient_by_num = {int(p["page_number"]): str(p.get("page_orientation") or "upright") for p in pages}
    pre_rot_by_num = {
        int(p["page_number"]): resolve_page_prerotation(
            p,
            run_dir=base_run_dir,
            source_pdf_path=resolved_pdf,
        )
        for p in pages
    }
    extracted_pnums = [int(p["page_number"]) for p in pages if p.get("status") == "extracted"]
    preflights = _load_witness_preflights_for_run(base_run_dir, resolved_pdf, extracted_pnums)

    hotspots = collect_run_hotspots(pages, blocks, preflights)
    system_prompt = load_prompt("page_extract_system")
    crop_prompt = load_prompt("crop_recheck")
    now_iso = datetime.now(timezone.utc).isoformat()
    reviewer_tag = f"surgical-vlm-450dpi:{getattr(provider, 'model', model_name)}"

    verifications: list[dict[str, Any]] = []
    proposed_corrections: list[dict[str, Any]] = []
    touched_pages: set[int] = set()

    try:
        # 1. Verify Block Hotspots (tight single-row crops for table_row to defeat sequence smoothing!)
        for btarget in hotspots["block_targets"]:
            pnum = int(btarget["page_number"])
            bid = str(btarget["block_id"])
            blk = btarget["block"]
            btype = str(blk.get("type") or "body")
            pad = 3 if btype == "table_row" else 10
            crop_png = crops_dir / f"crop_{bid}.png"
            p_orient = page_orient_by_num.get(pnum, "upright")
            oriented_png = base_run_dir / "evidence" / "renders" / f"page_{pnum:04d}.oriented.png"
            if oriented_png.is_file() and p_orient == "upright":
                block_crop_src: Path = oriented_png
                crop_orient = "upright"
                prerot = None
            else:
                block_crop_src = resolved_pdf
                prerot = pre_rot_by_num.get(pnum)
                crop_orient = p_orient if p_orient in {"rotated_cw_90", "rotated_ccw_90", "upside_down"} else "upright"
            try:
                crop_normalized_bbox(
                    block_crop_src,
                    blk["bbox"],
                    crop_png,
                    page_number=pnum,
                    dpi=450,
                    pad_norm=pad,
                    transpose_orientation=crop_orient,
                    prerotated_orientation=prerot,
                )
                reserved = ledger.acquire_slot()
            except CostCeilingExceeded:
                break
            except Exception as exc:
                verifications.append(
                    {"page_number": pnum, "block_id": bid, "verdict": "crop_failed", "error": str(exc)}
                )
                continue

            hint_notes: list[str] = [
                f"Isolated 450-DPI crop of `{btype}` block `{bid}` on physical PDF leaf {pnum}.",
                "Transcribe strictly from visible ink glyphs; NEVER smooth numbers or spellings to sequence expectations.",
            ]
            for nd in btarget["numeric_diffs"]:
                hint_notes.append(
                    f"Check exact printed digits: full-page pass read `{nd['extracted_number']}` vs OCR witness {nd['witness_candidates']}."
                )
            for pd in btarget["proper_noun_diffs"]:
                hint_notes.append(
                    f"Check exact printed letters: full-page pass read `{pd['extracted_word']}` vs OCR witness {pd['witness_candidates']}."
                )
            for df in btarget.get("diacritic_flecks", []):
                hint_notes.append(
                    f"Check whether the accent on `{df['extracted_word']}` is genuine printed type or a paper/bleed-through ink fleck over plain `{df['bare_candidate']}`."
                )

            crop_settings: dict[str, Any] = {
                "system_instruction": system_prompt,
                "media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH",
                "thinking_level": thinking_level or "low",
                "max_output_tokens": 8192,
            }
            if service_tier:
                crop_settings["service_tier"] = service_tier

            req = ProviderRequest(
                prompt=crop_prompt,
                schema_name="page_extract_wire",
                image_paths=[str(crop_png)],
                dynamic_suffix="\n".join(hint_notes),
                settings=crop_settings,
            )
            res = provider.generate(req)
            if not isinstance(res, ProviderSuccess):
                _release_hv_error_or_record(ledger, reserved, "surgical_hotspot_block", provider, res, page_number=pnum)
                verifications.append({"page_number": pnum, "block_id": bid, "verdict": "provider_error"})
                continue

            prov = res.provenance
            ledger.release_and_record(
                reserved,
                stage="surgical_hotspot_block",
                provider=prov.get("provider", getattr(provider, "name", prov_name)),
                model=prov.get("model", getattr(provider, "model", model_name)),
                cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                page_number=pnum,
                input_tokens=int(prov.get("input_tokens") or 0),
                cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                output_tokens=int(prov.get("output_tokens") or 0),
                thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
            )
            touched_pages.add(pnum)

            z_blocks = res.data.get("blocks") or []
            if not z_blocks:
                verifications.append({"page_number": pnum, "block_id": bid, "verdict": "empty_zoom_response"})
                continue

            if btype == "table_row":
                orig_cells = list(blk.get("cells") or [])
                z_text_all = " | ".join(
                    " | ".join(str(c.get("text") or "") for c in (zb.get("cells") or [])) or str(zb.get("text") or "")
                    for zb in z_blocks
                )
                z_nums = [m.replace(",", "") for m in _MULTI_DIGIT_RE.findall(z_text_all)]
                z_nums_set = set(z_nums)
                updated_cells = [dict(c) for c in orig_cells]
                changed_notes: list[str] = []
                for c_obj in updated_cells:
                    orig_cell_txt = str(c_obj.get("text") or "")
                    for raw_n in _MULTI_DIGIT_RE.findall(orig_cell_txt):
                        norm_n = raw_n.replace(",", "")
                        if len(norm_n) < 3 or norm_n in z_nums_set:
                            continue
                        near_zoom = [
                            zn
                            for zn in z_nums
                            if len(zn) == len(norm_n) and sum(1 for a, b in zip(zn, norm_n) if a != b) == 1
                        ]
                        if len(set(near_zoom)) == 1:
                            repl_n = near_zoom[0]
                            if "," in raw_n and len(raw_n) == len(repl_n) + raw_n.count(","):
                                digits_iter = iter(repl_n)
                                repl_formatted = "".join("," if ch == "," else next(digits_iter) for ch in raw_n)
                            else:
                                repl_formatted = repl_n
                            cur_txt = str(c_obj.get("text") or "")
                            updated_txt, n_sub = re.subn(
                                rf"(?<!\d){re.escape(raw_n)}(?!\d)",
                                repl_formatted,
                                cur_txt,
                                count=1,
                            )
                            if n_sub:
                                c_obj["text"] = updated_txt
                                c_obj["plain_text"] = parse_tagged_text(updated_txt)[1]
                                changed_notes.append(f"{raw_n} -> {repl_formatted}")
                if changed_notes:
                    corr_id = f"surg-{verify_id}-{bid}"
                    proposed_corrections.append(
                        {
                            "correction_id": corr_id,
                            "page_number": pnum,
                            "block_id_hint": bid,
                            "anchor_text": str(blk.get("plain_text") or "")[:160],
                            "op": "set_cells",
                            "replacement_cells": [
                                {
                                    "text": str(c.get("text") or ""),
                                    "colspan": int(c.get("colspan") or 1),
                                    "rowspan": int(c.get("rowspan") or 1),
                                }
                                for c in updated_cells
                            ],
                            "reviewer": reviewer_tag,
                            "note": f"450-DPI isolated row crop confirmed printed ink ({', '.join(changed_notes)}).",
                            "created_at": now_iso,
                        }
                    )
                    verifications.append(
                        {
                            "page_number": pnum,
                            "block_id": bid,
                            "reasons": btarget["reasons"],
                            "zoom_read": z_text_all,
                            "verdict": "propose_correction",
                            "changes": changed_notes,
                        }
                    )
                else:
                    orig_nums = [
                        n.replace(",", "")
                        for c in orig_cells
                        for n in _MULTI_DIGIT_RE.findall(str(c.get("text") or ""))
                    ]
                    same = all(n in z_nums_set for n in orig_nums)
                    verifications.append(
                        {
                            "page_number": pnum,
                            "block_id": bid,
                            "reasons": btarget["reasons"],
                            "zoom_read": z_text_all,
                            "verdict": "confirmed_original_compositor_ink" if same else "zoom_differs_unresolved",
                        }
                    )
            else:
                z_tagged = " ".join(
                    str(zb.get("text") or "").strip() for zb in z_blocks if str(zb.get("text") or "").strip()
                )
                _, z_plain, _ = parse_tagged_text(z_tagged)
                orig_tagged = str(blk.get("tagged_text") or "")
                orig_plain = str(blk.get("plain_text") or "")

                new_tagged = orig_tagged
                changed_notes = []
                for pd in btarget["proper_noun_diffs"]:
                    ext_w = pd["extracted_word"]
                    if re.search(rf"(?<!\w){re.escape(ext_w)}(?!\w)", z_plain):
                        continue
                    for cand_w in pd["witness_candidates"]:
                        if re.search(rf"(?<!\w){re.escape(cand_w)}(?!\w)", z_plain):
                            updated_txt, n_sub = re.subn(
                                rf"(?<!\w){re.escape(ext_w)}(?!\w)",
                                cand_w,
                                new_tagged,
                                count=1,
                            )
                            if n_sub:
                                new_tagged = updated_txt
                                changed_notes.append(f"{ext_w} -> {cand_w}")
                                break

                for nd in btarget["numeric_diffs"]:
                    ext_n = nd["extracted_number"]
                    norm_ext = ext_n.replace(",", "")
                    z_nums = [m.replace(",", "") for m in _MULTI_DIGIT_RE.findall(z_plain)]
                    if norm_ext not in set(z_nums):
                        near_z = [
                            zn
                            for zn in z_nums
                            if len(zn) == len(norm_ext) and sum(1 for a, b in zip(zn, norm_ext) if a != b) == 1
                        ]
                        if len(set(near_z)) == 1:
                            repl_n = near_z[0]
                            if "," in ext_n and len(ext_n) == len(repl_n) + ext_n.count(","):
                                digits_iter = iter(repl_n)
                                repl_formatted = "".join("," if ch == "," else next(digits_iter) for ch in ext_n)
                            else:
                                repl_formatted = repl_n
                            updated_txt, n_sub = re.subn(
                                rf"(?<!\d){re.escape(ext_n)}(?!\d)",
                                repl_formatted,
                                new_tagged,
                                count=1,
                            )
                            if n_sub:
                                new_tagged = updated_txt
                                changed_notes.append(f"{ext_n} -> {repl_formatted}")

                new_tagged, impossible_notes = impossible_character_fixes(new_tagged, z_plain)
                changed_notes.extend(impossible_notes)

                if (
                    "unclear_ink_span" in btarget["reasons"]
                    and "<unclear>" in new_tagged
                    and "<unclear>" not in z_tagged
                ):
                    resolved_txt, n_unc = _resolve_unclear_spans_from_zoom(new_tagged, z_plain)
                    if n_unc > 0 and resolved_txt != new_tagged:
                        new_tagged = resolved_txt
                        changed_notes.append("resolved_<unclear>_span")

                norm_z_ws = re.sub(r"\s+", " ", z_plain).strip()
                norm_o_ws = re.sub(r"\s+", " ", orig_plain).strip()
                if norm_z_ws.endswith(".") and not norm_o_ws.endswith(".") and norm_z_ws[:-1].strip() == norm_o_ws:
                    new_tagged = new_tagged.rstrip() + "."
                    changed_notes.append("restored_terminal_period")

                if new_tagged != orig_tagged and changed_notes:
                    corr_id = f"surg-{verify_id}-{bid}"
                    proposed_corrections.append(
                        {
                            "correction_id": corr_id,
                            "page_number": pnum,
                            "block_id_hint": bid,
                            "anchor_text": orig_plain[:160],
                            "op": "set_text",
                            "replacement_tagged_text": new_tagged,
                            "reviewer": reviewer_tag,
                            "note": f"450-DPI surgical crop confirmed printed ink ({', '.join(changed_notes)}).",
                            "created_at": now_iso,
                        }
                    )
                    verifications.append(
                        {
                            "page_number": pnum,
                            "block_id": bid,
                            "reasons": btarget["reasons"],
                            "zoom_read": z_tagged,
                            "verdict": "propose_correction",
                            "changes": changed_notes,
                        }
                    )
                else:
                    # "Confirmed" only when the close-up reads the same text; a difference no rule can settle is left
                    # for a person with the close-up reading attached, never reported as confirmation.
                    same = re.sub(r"\s+", " ", z_plain).strip() == re.sub(r"\s+", " ", orig_plain).strip()
                    verifications.append(
                        {
                            "page_number": pnum,
                            "block_id": bid,
                            "reasons": btarget["reasons"],
                            "zoom_read": z_tagged,
                            "verdict": "confirmed_original_compositor_ink" if same else "zoom_differs_unresolved",
                        }
                    )

        # 1b. Verify Table Column-Strip Hotspots (450-DPI [Stub | Col k-1..k+1] without Total row, Law D22)
        for ctarget in hotspots.get("column_strip_targets") or []:
            pnum = int(ctarget["page_number"])
            totals_bid = str(ctarget["totals_block_id"])
            col_idx = int(ctarget["col_idx"])
            strip_png = crops_dir / f"crop_p{pnum:04d}_{totals_bid}_col{col_idx + 1:02d}_strip.png"
            p_orient = page_orient_by_num.get(pnum, "upright")
            oriented_png = base_run_dir / "evidence" / "renders" / f"page_{pnum:04d}.oriented.png"
            if oriented_png.is_file() and p_orient == "upright":
                strip_src: Path = oriented_png
                crop_orient = "upright"
            else:
                strip_src = resolved_pdf
                prerot = pre_rot_by_num.get(pnum)
                if prerot and p_orient != prerot:
                    crop_orient = compose_orientations(prerot, p_orient)
                elif prerot:
                    crop_orient = prerot
                else:
                    crop_orient = (
                        p_orient if p_orient in {"rotated_cw_90", "rotated_ccw_90", "upside_down"} else "upright"
                    )
            try:
                strip_meta = render_stitched_column_strip_crop(
                    strip_src,
                    page_number=pnum,
                    table_bbox=ctarget["table_bbox"],
                    col_count=int(ctarget["col_count"]),
                    target_col=col_idx,
                    header_and_data_y_norm=tuple(ctarget["y_range_no_total"]),
                    out_png=strip_png,
                    dpi=450,
                    transpose_orientation=crop_orient,
                    stub_cols=int(ctarget.get("stub_cols") or 1),
                    mask_y_spans_norm=ctarget.get("mask_y_spans_norm"),
                )
                reserved = ledger.acquire_slot()
            except CostCeilingExceeded:
                break
            except Exception as exc:
                verifications.append(
                    {"page_number": pnum, "block_id": totals_bid, "verdict": "crop_failed", "error": str(exc)}
                )
                continue

            win_badges = ", ".join(f"C{c:02d}" for c in strip_meta["window_cols"])
            c_settings: dict[str, Any] = {
                "system_instruction": system_prompt,
                "media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH",
                "thinking_level": thinking_level or "low",
                "max_output_tokens": 4096,
            }
            if service_tier:
                c_settings["service_tier"] = service_tier
            req = ProviderRequest(
                prompt=crop_prompt,
                schema_name="page_extract_wire",
                image_paths=[str(strip_png)],
                dynamic_suffix=(
                    f"450-DPI Set-of-Mark table column strip for leaf {pnum} (`C01` stub + `{win_badges}`). "
                    "The Total row is intentionally excluded; transcribe each visible data row `[C01, "
                    f"{win_badges}]` strictly from visible ink without column shift."
                ),
                settings=c_settings,
            )
            res = provider.generate(req)
            if not isinstance(res, ProviderSuccess):
                _release_hv_error_or_record(
                    ledger, reserved, "surgical_hotspot_column_strip", provider, res, page_number=pnum
                )
                continue
            prov = res.provenance
            ledger.release_and_record(
                reserved,
                stage="surgical_hotspot_column_strip",
                provider=prov.get("provider", getattr(provider, "name", prov_name)),
                model=prov.get("model", getattr(provider, "model", model_name)),
                cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                page_number=pnum,
                input_tokens=int(prov.get("input_tokens") or 0),
                cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                output_tokens=int(prov.get("output_tokens") or 0),
                thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
            )
            touched_pages.add(pnum)
            ctarget_with_stub = {**ctarget, "stub_cols": len(strip_meta.get("stub_cols") or [1])}
            matches = _match_column_strip_corrections(
                ctarget_with_stub, res.data.get("blocks") or [], strip_meta["window_cols"]
            )
            if matches:
                for orig_row, updated_cells, notes in matches:
                    target_bid = str(orig_row["block_id"])
                    proposed_corrections.append(
                        {
                            "correction_id": f"surg-{verify_id}-{target_bid}-colstrip",
                            "page_number": pnum,
                            "block_id_hint": target_bid,
                            "anchor_text": str(orig_row.get("plain_text") or "")[:160],
                            "op": "set_cells",
                            "replacement_cells": [
                                {
                                    "text": str(c.get("text") or ""),
                                    "colspan": int(c.get("colspan") or 1),
                                    "rowspan": int(c.get("rowspan") or 1),
                                }
                                for c in updated_cells
                            ],
                            "reviewer": reviewer_tag,
                            "note": f"450-DPI Set-of-Mark column strip ({'; '.join(notes)}).",
                            "created_at": now_iso,
                        }
                    )
                    verifications.append(
                        {
                            "page_number": pnum,
                            "block_id": target_bid,
                            "col_idx": col_idx + 1,
                            "window_cols": strip_meta["window_cols"],
                            "verdict": "propose_column_strip_correction",
                            "changes": notes,
                        }
                    )
            else:
                verifications.append(
                    {
                        "page_number": pnum,
                        "block_id": totals_bid,
                        "col_idx": col_idx + 1,
                        "window_cols": strip_meta["window_cols"],
                        "verdict": "inspected_column_strip",
                    }
                )

        # 2. Verify Apparatus-Band Hotspots (e.g. merged unnumbered footnote lines)
        for atarget in hotspots["apparatus_targets"]:
            pnum = int(atarget["page_number"])
            crop_png = crops_dir / f"crop_p{pnum:04d}_apparatus.png"
            p_orient = page_orient_by_num.get(pnum, "upright")
            oriented_png = base_run_dir / "evidence" / "renders" / f"page_{pnum:04d}.oriented.png"
            if oriented_png.is_file() and p_orient == "upright":
                app_src: Path = oriented_png
                app_orient = "upright"
                app_prerot = None
            else:
                app_src = resolved_pdf
                app_prerot = pre_rot_by_num.get(pnum)
                app_orient = p_orient if p_orient in {"rotated_cw_90", "rotated_ccw_90", "upside_down"} else "upright"
            try:
                crop_normalized_bbox(
                    app_src,
                    atarget["bbox"],
                    crop_png,
                    page_number=pnum,
                    dpi=450,
                    pad_norm=0,
                    transpose_orientation=app_orient,
                    prerotated_orientation=app_prerot,
                )
                reserved = ledger.acquire_slot()
            except CostCeilingExceeded:
                break
            except Exception as exc:
                verifications.append(
                    {"page_number": pnum, "block_id": "apparatus", "verdict": "crop_failed", "error": str(exc)}
                )
                continue

            app_settings: dict[str, Any] = {
                "system_instruction": system_prompt,
                "media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH",
                "thinking_level": thinking_level or "low",
                "max_output_tokens": 8192,
            }
            if service_tier:
                app_settings["service_tier"] = service_tier

            req = ProviderRequest(
                prompt=crop_prompt,
                schema_name="page_extract_wire",
                image_paths=[str(crop_png)],
                dynamic_suffix=(
                    f"Foot-of-page apparatus band on physical PDF leaf {pnum}.\n"
                    "CRITICAL: Segment EVERY distinct physical footnote line into its own separate `footnote` block. "
                    "Never merge an unnumbered footnote line into the preceding numbered footnote, and never invent "
                    "a footnote numeral if the compositor omitted the lead slug (leave `note_label` null on unnumbered lines)."
                ),
                settings=app_settings,
            )
            res = provider.generate(req)
            if not isinstance(res, ProviderSuccess):
                _release_hv_error_or_record(
                    ledger, reserved, "surgical_hotspot_apparatus", provider, res, page_number=pnum
                )
                continue

            prov = res.provenance
            ledger.release_and_record(
                reserved,
                stage="surgical_hotspot_apparatus",
                provider=prov.get("provider", getattr(provider, "name", prov_name)),
                model=prov.get("model", getattr(provider, "model", model_name)),
                cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                page_number=pnum,
                input_tokens=int(prov.get("input_tokens") or 0),
                cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                output_tokens=int(prov.get("output_tokens") or 0),
                thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
            )
            touched_pages.add(pnum)

            z_fns = [zb for zb in (res.data.get("blocks") or []) if zb.get("type") in {"footnote", "body"}]
            orig_fns = atarget["footnote_blocks"]
            missing_markers = list(atarget["missing_markers"])

            split_emitted = False
            if len(z_fns) > len(orig_fns):
                # Locate an original footnote block whose text spans two or more zoomed footnote lines
                for orig_fn in orig_fns:
                    orig_plain_norm = re.sub(r"\s+", " ", str(orig_fn.get("plain_text") or "")).strip()
                    matched_z: list[dict[str, Any]] = []
                    for zb in z_fns:
                        _, zp, _ = parse_tagged_text(str(zb.get("text") or ""))
                        zp_body = _LEADING_SUP_NOTE_RE.sub("", zp).strip()
                        if zp_body and zp_body[:24] in orig_plain_norm:
                            matched_z.append(zb)
                    if len(matched_z) >= 2:
                        split_specs: list[dict[str, Any]] = []
                        unlabelled_indices: list[int] = []
                        for s_i, zb in enumerate(matched_z):
                            zt = str(zb.get("text") or "").strip()
                            zlbl = zb.get("note_label")
                            if zlbl is None:
                                m_sup = re.match(r"^\s*<sup>([^<]+)</sup>", zt)
                                if m_sup:
                                    zlbl = m_sup.group(1).strip()
                            if zlbl is None:
                                unlabelled_indices.append(s_i)
                            split_specs.append(
                                {
                                    "type": "footnote",
                                    "tagged_text": zt,
                                    "note_label": str(zlbl) if zlbl is not None else None,
                                }
                            )
                        # Diplomatic fidelity (AGENTS.md Rule 4): never invent or bracket-insert a footnote
                        # label (`[21]`) when the compositor omitted the lead slug; keep `note_label: None`
                        # and record any candidate callout parity hint strictly in the editorial note.

                        bid = str(orig_fn["block_id"])
                        proposed_corrections.append(
                            {
                                "correction_id": f"surg-{verify_id}-{bid}-split",
                                "page_number": pnum,
                                "block_id_hint": bid,
                                "anchor_text": str(orig_fn.get("plain_text") or "")[:160],
                                "op": "split_block",
                                "split_blocks": split_specs,
                                "reviewer": reviewer_tag,
                                "note": (
                                    f"450-DPI apparatus crop split merged footnote lines "
                                    f"(unnumbered line kept note_label=null; unmatched body callout: {missing_markers[0]})."
                                    if (len(unlabelled_indices) == 1 and len(missing_markers) == 1)
                                    else "450-DPI apparatus crop split merged physical footnote lines."
                                ),
                                "created_at": now_iso,
                            }
                        )
                        split_emitted = True
                        break

            verifications.append(
                {
                    "page_number": pnum,
                    "block_id": "apparatus",
                    "missing_markers": missing_markers,
                    "zoom_blocks": z_fns,
                    "verdict": "propose_split_block" if split_emitted else "inspected_apparatus",
                }
            )
    finally:
        ledger.flush()

    proposal_doc = {
        "version": "correction-v2",
        "book_id": book_id,
        "run_id": base_run_id,
        "reviewer": reviewer_tag,
        "generated_by": "verify-hotspots",
        "corrections": proposed_corrections,
    }
    validate_data("correction_and_proof", proposal_doc)

    verif_path = atomic_write_json(
        verify_root / "evidence" / "surgical_hotspot_verifications.json",
        {
            "book_id": book_id,
            "base_run_id": base_run_id,
            "verify_id": verify_id,
            "reviewer": reviewer_tag,
            "hotspot_counts": {
                "block_targets": len(hotspots["block_targets"]),
                "column_strip_targets": len(hotspots.get("column_strip_targets") or []),
                "apparatus_targets": len(hotspots["apparatus_targets"]),
                "numeric_diffs": hotspots["numeric_diff_count"],
                "proper_noun_diffs": hotspots["proper_noun_diff_count"],
            },
            "verifications": verifications,
        },
    )
    from akshara.proofing.corrections import load_book_corrections, prepare_post_correction_blocks

    proposal_path = atomic_write_json(verify_root / "evidence" / "proposal.correction-v2.json", proposal_doc)
    post_blocks, _ = prepare_post_correction_blocks(
        list(blocks),
        load_book_corrections(book_id, paths=repo),
        run_dir=base_run_dir,
        book_id=book_id,
        pages=pages,
        paths=repo,
    )
    reread_result = record_machine_rereads(book_id, verif_path, pages=pages, blocks=post_blocks, paths=repo)

    stage_spend: dict[str, float] = {}
    for entry in ledger.entries:
        st = str(entry.get("stage") or "surgical_hotspot")
        stage_spend[st] = round(stage_spend.get(st, 0.0) + float(entry.get("cost_usd") or 0.0), 6)

    m_label = str(getattr(provider, "model", model_name))
    summary = {
        "version": "run-summary-v1",
        "book_id": book_id,
        "run_id": verify_id,
        "base_run_id": base_run_id,
        "run_kind": "experiment",
        "is_partial_pages": True,
        "target_pages_count": len(touched_pages),
        "pdf_page_count": int(envelope.get("page_count") or len(pages)),
        "status": "halted_cost_ceiling" if ledger.cancelled_event.is_set() else "complete",
        "started_at": started_iso,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "duration_seconds": round(time.monotonic() - t0, 2),
        "page_status_counts": {"extracted": len(touched_pages)},
        "models_by_page_count": {m_label: len(verifications)} if verifications else {},
        "hotspot_verifications_count": len(verifications),
        "proposed_corrections_count": len(proposed_corrections),
        "total_spent_usd": round(ledger.total_spent_usd, 6),
        "spend_by_stage_usd": stage_spend,
        "verifications_path": str(verif_path),
        "proposal_path": str(proposal_path),
        "reread_pages_recorded": reread_result["recorded_pages"],
        "run_dir": str(verify_root),
    }
    atomic_write_json(verify_root / "run_summary.json", summary)
    return summary

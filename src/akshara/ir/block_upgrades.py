"""Pure BlockIR footnote-label canonicalization, scanline stripping, and colonial table block upgrades."""

from __future__ import annotations

import re
from typing import Any

from akshara.core.hashes import nfc_text
from akshara.core.tags import extract_inline_markers, parse_tagged_text

LEADING_NOTE_MARKER_RE = re.compile(
    r"^\s*(?:<sup>\s*([*†‡§‖¶]+|\d+|[a-zA-Z])\s*</sup>|([*†‡§‖¶]+|\d+\.(?=\s)|[a-zA-Z]\)))\s*"
)


_FOLDED_STUB_COLON_SPLIT_RE = re.compile(r"(:\s*(?:</(?:sc|i|b)>)*)\s*\n+")
_STUB_NUMERIC_OR_LEADER_RE = re.compile(r"(?:\d|…|\.\.\.|—|-)")
_STUB_UNIT_MARKER_RE = re.compile(r"^(?:|R\.|Rs\.|£|s\.|d\.|a\.|p\.)$")
_INLINE_SCANLINE_MARKER_RE = re.compile(r"(?<!\n)[ \t]*\[L\d{1,3}\][ \t]*")
_LEADING_SCANLINE_MARKER_RE = re.compile(r"(?m)^[ \t]*\[L\d{1,3}\][ \t]*")
_TYPO_FN_SYMBOLS = frozenset({"*", "**", "†", "††", "‡", "§", "‖", "¶"})
_LEADING_PLAIN_SYMBOL_RE = re.compile(r"^\s*([*†‡§‖¶]{1,2})\s+\S")
_ELLIPSIS_STARS_RE = re.compile(r"\*\s*\*")


def split_note_label_markers(note_label: str | None) -> tuple[str, ...]:
    """Expand a single or consolidated footnote `note_label` (e.g. `'*, †, ‡'` or `'(1)'`) into bare markers."""
    if note_label is None:
        return ()
    raw = nfc_text(str(note_label)).strip()
    if not raw:
        return ()
    if "," in raw:
        parts = [p.strip().strip("()[]").rstrip(".") for p in raw.split(",") if p.strip()]
        if len(parts) >= 2 and all(
            p in _TYPO_FN_SYMBOLS or (p.isdigit() and len(p) <= 3) or (len(p) == 1 and p.isalpha()) for p in parts
        ):
            return tuple(dict.fromkeys(parts))
    cleaned = raw.strip("()[]").rstrip(".")
    return (cleaned,) if cleaned else ()


_LABEL_TAG_RE = re.compile(r"</?(?:sup|sub|i|b|sc)>")
_LABEL_QUOTE_PAIRS = (('"', '"'), ("'", "'"), ("“", "”"), ("‘", "’"))


def _bare_label(note_label: str | None) -> str | None:
    """`note_label` is a bare marker field; Gemini 4 sometimes wraps it in a style tag or quotes (`<sup>*</sup>`,
    `"*"`), which are encoding noise rather than print, and would stop the label matching its callout."""
    if note_label is None:
        return None
    label = _LABEL_TAG_RE.sub("", nfc_text(str(note_label))).strip()
    for left, right in _LABEL_QUOTE_PAIRS:
        if len(label) > 2 and label.startswith(left) and label.endswith(right):
            label = label[1:-1].strip()
    return label


def canonicalize_footnote_label(note_label: str | None, plain_text: str) -> str | None:
    """Ensure a footnote's `note_label` respects an explicit leading typographic symbol (`* `, `† `) in its own text."""
    note_label = _bare_label(note_label)
    txt = (plain_text or "").strip()
    if not txt.startswith("*;"):
        m_sym = _LEADING_PLAIN_SYMBOL_RE.match(txt)
        if m_sym:
            lead_sym = m_sym.group(1)
            markers = split_note_label_markers(note_label)
            if not markers:
                return lead_sym
            # Keep consolidated multi-symbol labels (`"*, †, ‡"`), but fix legacy first-word mislabels (`"See"` on `"† See p. 74"`)
            if len(markers) == 1 and markers[0] != lead_sym and not markers[0].isdigit():
                return lead_sym
    if note_label is None:
        return None
    clean = nfc_text(str(note_label)).strip().rstrip(".")
    return clean or None


def strip_scanline_markers(text: str) -> str:
    """Strip anti-recitation `[L01]`..`[L999]` physical scanline markers, preserving `\\n` line breaks."""
    if "[L" not in text:
        return text
    s = _LEADING_SCANLINE_MARKER_RE.sub("", text)
    s = _INLINE_SCANLINE_MARKER_RE.sub("\n", s)
    return _LEADING_SCANLINE_MARKER_RE.sub("", s).strip("\n")


def upgrade_colonial_table_blocks(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Expand packed multi-row pipe tables, left-pad unlabelled indented summary rows, split folded stub
    subheaders, and wrap page-attested footnote callout symbols across table cells and prose.
    """
    expanded_blocks: list[dict[str, Any]] = []
    for b_i, blk in enumerate(blocks):
        if blk.get("type") != "table_row":
            expanded_blocks.append(blk)
            continue
        tagged = str(blk.get("tagged_text") or "")
        cells = blk.get("cells") or []
        # Expand VLM-packed multi-row pipe tables where `cells` captured only the first row (`len >= 2`)
        if (
            len(cells) >= 2
            and "\n" in tagged
            and "|" in tagged
            and all(int(c.get("colspan") or 1) == 1 and int(c.get("rowspan") or 1) == 1 for c in cells)
        ):
            raw_lines = [ln.strip() for ln in tagged.splitlines() if ln.strip()]
            w_row = len(cells)
            if len(raw_lines) >= 2 and all(ln.count("|") == w_row - 1 for ln in raw_lines):
                row0_parts = [parse_tagged_text(part.strip())[1] for part in raw_lines[0].split("|")]
                cell0_parts = [str(c.get("plain_text") or c.get("text") or "").strip() for c in cells]
                nxt_blk = blocks[b_i + 1] if b_i + 1 < len(blocks) else None
                nxt_dup = (
                    nxt_blk is not None
                    and nxt_blk.get("type") == "table_row"
                    and nxt_blk.get("page_number") == blk.get("page_number")
                    and parse_tagged_text(raw_lines[1])[1] == str(nxt_blk.get("plain_text") or "").strip()
                )
                if row0_parts == cell0_parts and not nxt_dup:
                    for r_idx, r_line in enumerate(raw_lines, start=1):
                        r_cells = [_mk_cell(part.strip()) for part in r_line.split("|")]
                        joined_r = " | ".join(c["text"] for c in r_cells)
                        rt, rp, rsp = parse_tagged_text(joined_r)
                        expanded_blocks.append(
                            {
                                **blk,
                                "block_id": blk["block_id"] if r_idx == 1 else f"{blk['block_id']}-r{r_idx}",
                                "tagged_text": rt,
                                "plain_text": rp,
                                "style_spans": [s.to_dict() for s in rsp],
                                "table_role": blk.get("table_role") if r_idx == 1 else "data",
                                "cells": r_cells,
                            }
                        )
                    continue
        expanded_blocks.append(blk)

    # Left-pad unlabelled indented numeric summary/continuation rows (`bbox[0] - min_x0 >= 200`)
    # when a multi-column prose-stub table omits the empty left stub cell on an indented total row.
    out = list(expanded_blocks)
    idx = 0
    while idx < len(out):
        if out[idx].get("type") != "table_row":
            idx += 1
            continue
        pnum = out[idx].get("page_number")
        end = idx
        while end < len(out) and out[end].get("type") == "table_row" and out[end].get("page_number") == pnum:
            end += 1

        run_after = out[idx:end]
        multi_widths = [
            sum(max(1, int(c.get("colspan") or 1)) for c in (b.get("cells") or []))
            for b in run_after
            if b.get("table_role") not in {"header", "subheader"} and len(b.get("cells") or []) >= 2
        ]
        if len(multi_widths) >= 3:
            modal_w = max(set(multi_widths), key=multi_widths.count)
            stub_x0s = [
                int((b.get("bbox") or [0, 0, 1000, 1000])[0])
                for b in run_after
                if (
                    b.get("table_role") not in {"header", "subheader"}
                    and (b.get("bbox") or [0, 0, 1000, 1000]) != [0, 0, 1000, 1000]
                    and len(b.get("cells") or []) == modal_w
                    and any(ch.isalpha() for ch in str((b.get("cells") or [{}])[0].get("plain_text") or ""))
                )
            ]
            if modal_w >= 3 and len(stub_x0s) >= 2 and min(stub_x0s) <= 320:
                base_x0 = min(stub_x0s)
                for offset, b in enumerate(run_after):
                    if b.get("table_role") in {"header", "subheader"}:
                        continue
                    b_cells = b.get("cells") or []
                    b_bbox = b.get("bbox") or [0, 0, 1000, 1000]
                    curr_w = sum(max(1, int(c.get("colspan") or 1)) for c in b_cells)
                    first_plain = str(b_cells[0].get("plain_text") or "").strip() if b_cells else ""
                    if (
                        curr_w == modal_w - 1
                        and b_bbox != [0, 0, 1000, 1000]
                        and int(b_bbox[0]) - base_x0 >= 200
                        and bool(re.match(r"^(?:Rs\.?|£|\$)?\s*[-–—]?\d[\d,.½¼¾]*$", first_plain, re.IGNORECASE))
                    ):
                        padded_cells = [_mk_cell(""), *b_cells]
                        joined_p = " | ".join(c["text"] for c in padded_cells)
                        ct_p, cp_p, csp_p = parse_tagged_text(joined_p)
                        role_p = b.get("table_role") or ("total" if offset == len(run_after) - 1 else "data")
                        out[idx + offset] = {
                            **b,
                            "tagged_text": ct_p,
                            "plain_text": cp_p,
                            "style_spans": [s.to_dict() for s in csp_p],
                            "table_role": role_p,
                            "cells": padded_cells,
                        }
        idx = end

    return _upgrade_page_footnote_apparatus(_split_folded_stub_subheaders(out))


def _strip_stub_grouping_braces(text: str) -> str:
    if "\\frac" in text or "<formula" in text.lower():
        return text
    cleaned = re.sub(r"[ \t]*[{}][ \t]*(?=\n|$)", " ", text)
    return re.sub(r" *\n *", "\n", cleaned).strip()


def _split_folded_stub_subheaders(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Split colon-terminated section headings folded into Cell 0 of multi-column `data` rows into `subheader` rows."""
    out: list[dict[str, Any]] = []
    split_pages: set[int] = set()
    for b in blocks:
        if b.get("type") != "table_row" or b.get("table_role") not in {"data", None}:
            out.append(b)
            continue
        cells = b.get("cells") or []
        if len(cells) < 3 or not any(
            _STUB_NUMERIC_OR_LEADER_RE.search(str(c.get("plain_text") or "")) for c in cells[1:]
        ):
            out.append(b)
            continue
        c0_tagged = str(cells[0].get("text") or "").strip()
        if ":" not in c0_tagged or "\n" not in c0_tagged:
            out.append(b)
            continue
        parts = _FOLDED_STUB_COLON_SPLIT_RE.split(c0_tagged)
        if len(parts) < 3:
            out.append(b)
            continue
        segs = [(parts[i] + parts[i + 1]).strip() for i in range(0, len(parts) - 1, 2)]
        rem = parts[-1].strip()
        rem_plain = parse_tagged_text(rem)[1].lstrip()
        if (
            not rem
            or rem_plain[:1].islower()
            or rem_plain.startswith("{")
            or not all(any(ch.isalpha() for ch in parse_tagged_text(seg)[1]) for seg in segs)
            or not any(ch.isalpha() for ch in rem_plain)
            or any(
                seg.lstrip().startswith("[")
                or "{" in seg
                or "}" in seg
                or seg.count("[") != seg.count("]")
                or seg.count("(") != seg.count(")")
                for seg in segs
            )
        ):
            out.append(b)
            continue

        split_pages.add(int(b.get("page_number") or 0))
        w = sum(max(1, int(c.get("colspan") or 1)) for c in cells)
        bid = str(b.get("block_id") or "row")
        for s_idx, seg in enumerate(segs, start=1):
            ct, cp, csp = parse_tagged_text(seg)
            if (
                s_idx == 1
                and out
                and out[-1].get("type") == "table_row"
                and out[-1].get("page_number") == b.get("page_number")
                and len(out[-1].get("cells") or []) == w
                and not str(out[-1]["cells"][0].get("plain_text") or "").strip()
                and all(
                    _STUB_UNIT_MARKER_RE.match(str(c.get("plain_text") or "").strip()) for c in out[-1]["cells"][1:]
                )
            ):
                prev_cells = [{**out[-1]["cells"][0], "text": ct, "plain_text": cp}, *out[-1]["cells"][1:]]
                joined_p = " | ".join(c["text"] for c in prev_cells)
                ct_p, cp_p, csp_p = parse_tagged_text(joined_p)
                out[-1] = {
                    **out[-1],
                    "table_role": "subheader",
                    "tagged_text": ct_p,
                    "plain_text": cp_p,
                    "style_spans": [sp.to_dict() for sp in csp_p],
                    "cells": prev_cells,
                }
                continue
            sh_cells = [{"text": ct, "plain_text": cp, "colspan": 1, "rowspan": 1}] + [
                {"text": "", "plain_text": "", "colspan": 1, "rowspan": 1} for _ in range(w - 1)
            ]
            out.append(
                {
                    **b,
                    "block_id": f"{bid}-sh{s_idx}",
                    "table_role": "subheader",
                    "tagged_text": ct,
                    "plain_text": cp,
                    "style_spans": [sp.to_dict() for sp in csp],
                    "cells": sh_cells,
                }
            )
        ct_r, cp_r, _ = parse_tagged_text(_strip_stub_grouping_braces(rem))
        new_cells = [{**cells[0], "text": ct_r, "plain_text": cp_r}, *cells[1:]]
        joined = " | ".join(c["text"] for c in new_cells)
        ct_j, cp_j, csp_j = parse_tagged_text(joined)
        out.append(
            {
                **b,
                "tagged_text": ct_j,
                "plain_text": cp_j,
                "style_spans": [sp.to_dict() for sp in csp_j],
                "cells": new_cells,
            }
        )

    brace_pages = split_pages | {
        int(b.get("page_number") or 0)
        for b in out
        if b.get("type") == "table_row"
        and (b.get("cells") or [])
        and "\\frac" not in str(b["cells"][0].get("text") or "")
        and "<formula" not in str(b["cells"][0].get("text") or "").lower()
        and bool(re.search(r"[{}][ \t]*(?:\n|$)", str(b["cells"][0].get("text") or "")))
    }
    idx = 0
    while idx < len(out):
        if out[idx].get("type") != "table_row":
            idx += 1
            continue
        pnum = out[idx].get("page_number")
        end = idx
        while end < len(out) and out[end].get("type") == "table_row" and out[end].get("page_number") == pnum:
            end += 1
        run = out[idx:end]
        widths = [
            sum(max(1, int(c.get("colspan") or 1)) for c in (b.get("cells") or []))
            for b in run
            if b.get("table_role") not in {"header", "subheader"} and len(b.get("cells") or []) >= 2
        ]
        modal_w = max(set(widths), key=widths.count) if len(widths) >= 2 else 0
        padded_header_in_run = False
        for pos in range(idx, end):
            b = out[pos]
            cells = list(b.get("cells") or [])
            if not cells:
                continue
            changed = False
            c0_text = str(cells[0].get("text") or "")
            if (
                int(pnum or 0) in brace_pages
                and "\\frac" not in c0_text
                and "<formula" not in c0_text.lower()
                and bool(re.search(r"[{}][ \t]*(?:\n|$)", c0_text))
            ):
                ct_c, cp_c, _ = parse_tagged_text(_strip_stub_grouping_braces(c0_text))
                cells[0] = {**cells[0], "text": ct_c, "plain_text": cp_c}
                changed = True
            curr_w = sum(max(1, int(c.get("colspan") or 1)) for c in cells)
            if (
                modal_w >= 4
                and b.get("table_role") == "header"
                and curr_w == modal_w - 1
                and str(cells[0].get("plain_text") or "").strip()
            ):
                has_colspan = any(int(c.get("colspan") or 1) >= 2 for c in cells)
                follows_empty_stub = (
                    pos > idx
                    and out[pos - 1].get("table_role") == "header"
                    and not str((out[pos - 1].get("cells") or [{}])[0].get("plain_text") or "").strip()
                )
                if has_colspan or (padded_header_in_run and follows_empty_stub):
                    pad_cell: dict[str, Any] = {"text": "", "plain_text": "", "colspan": 1, "rowspan": 1}
                    cells = [pad_cell, *cells]
                    changed = True
                    padded_header_in_run = True
            elif modal_w >= 3 and b.get("table_role") == "subheader" and len(cells) == 1 and curr_w == 1:
                pad_cells: list[dict[str, Any]] = [
                    {"text": "", "plain_text": "", "colspan": 1, "rowspan": 1} for _ in range(modal_w - 1)
                ]
                cells = [cells[0], *pad_cells]
                changed = True
            if changed:
                joined_c = " | ".join(c["text"] for c in cells)
                ct_jc, cp_jc, csp_jc = parse_tagged_text(joined_c)
                out[pos] = {
                    **b,
                    "tagged_text": ct_jc,
                    "plain_text": cp_jc,
                    "style_spans": [sp.to_dict() for sp in csp_jc],
                    "cells": cells,
                }
        idx = end
    return out


_SIDE_BY_SIDE_FN_SPLIT_RE = re.compile(r"(?:\n|\s{2,})(?=<sup>\s*\(?(\d+)\)?\s*</sup>\s+[A-Z“\"'(\[])")


def _split_side_by_side_footnotes(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Split horizontal two-up footnotes set on the same physical line (`<sup>6</sup> J.A.S.B...    <sup>7</sup> Cat.`)
    when their numeric labels increment sequentially (`N -> N+1`).
    """
    out: list[dict[str, Any]] = []
    for blk in blocks:
        if blk.get("type") != "footnote" or blk.get("continues_from_prev"):
            out.append(blk)
            continue
        tagged = str(blk.get("tagged_text") or "")
        lbl = canonicalize_footnote_label(blk.get("note_label"), str(blk.get("plain_text") or ""))
        if not lbl or not lbl.isdigit() or not _SIDE_BY_SIDE_FN_SPLIT_RE.search(tagged):
            out.append(blk)
            continue

        parts: list[tuple[str, str]] = []
        cur_lbl = int(lbl)
        last_pos = 0
        expected_next = cur_lbl + 1
        for m in _SIDE_BY_SIDE_FN_SPLIT_RE.finditer(tagged):
            cand_num = int(m.group(1))
            if cand_num == expected_next:
                seg = tagged[last_pos : m.start()].strip()
                if seg:
                    parts.append((str(expected_next - 1), seg))
                last_pos = m.end()
                expected_next += 1
        if not parts:
            out.append(blk)
            continue
        tail = tagged[last_pos:].strip()
        if tail:
            parts.append((str(expected_next - 1), tail))

        base_bid = str(blk.get("block_id") or "fn")
        for s_idx, (s_lbl, s_tagged) in enumerate(parts, start=1):
            ct, cp, csp = parse_tagged_text(s_tagged)
            out.append(
                {
                    **blk,
                    "block_id": base_bid if s_idx == 1 else f"{base_bid}-s{s_idx}",
                    "note_label": s_lbl,
                    "tagged_text": ct,
                    "plain_text": cp,
                    "style_spans": [sp.to_dict() for sp in csp],
                    "continues_to_next": bool(blk.get("continues_to_next", False)) if s_idx == len(parts) else False,
                }
            )
    return out


_APPARATUS_CARRIER_TYPES = frozenset({"body", "heading", "blockquote", "verse", "table_row", "caption", "list_item"})


def _collect_page_apparatus_attestations(
    upgraded: list[dict[str, Any]],
    indices: list[int],
) -> tuple[list[str], set[str], set[str]]:
    attested_symbols: list[str] = []
    attested_alpha_notes: set[str] = set()
    existing_prose_sups: set[str] = set()
    for i in indices:
        blk = upgraded[i]
        bt = blk.get("type")
        if bt == "footnote" and not blk.get("continues_from_prev"):
            for m in split_note_label_markers(blk.get("note_label")):
                if m in _TYPO_FN_SYMBOLS and m not in attested_symbols:
                    attested_symbols.append(m)
                elif len(m) == 1 and m.isalpha() and m.islower():
                    attested_alpha_notes.add(m)
        elif bt in _APPARATUS_CARRIER_TYPES and bt != "table_row":
            existing_prose_sups.update(extract_inline_markers(str(blk.get("tagged_text") or "")))
    return attested_symbols, attested_alpha_notes, existing_prose_sups


def _upgrade_table_row_callouts(
    blk: dict[str, Any],
    attested_symbols: list[str],
    attested_alpha_notes: set[str],
) -> dict[str, Any]:
    cells = blk.get("cells") or []
    if cells:
        cell_changed = False
        new_cells: list[dict[str, Any]] = []
        for c in cells:
            ct = str(c.get("text") or "")
            wrapped_ct, n_hits = _wrap_bare_symbols_in_tagged(
                ct, attested_symbols, max_per_symbol=4, allow_leading_digit=True
            )
            if attested_alpha_notes:
                wrapped_ct, alpha_hits = _wrap_paren_alpha_notes_in_tagged(wrapped_ct, attested_alpha_notes)
                n_hits += alpha_hits
            if n_hits > 0:
                ct_n, cp_n, _ = parse_tagged_text(wrapped_ct)
                new_cells.append({**c, "text": ct_n, "plain_text": cp_n})
                cell_changed = True
            else:
                new_cells.append(c)
        if not cell_changed:
            return blk
        joined = " | ".join(c["text"] for c in new_cells)
        ct_j, cp_j, sp_j = parse_tagged_text(joined)
        return {
            **blk,
            "tagged_text": ct_j,
            "plain_text": cp_j,
            "style_spans": [s.to_dict() for s in sp_j],
            "cells": new_cells,
        }

    tagged_tr = str(blk.get("tagged_text") or "")
    wrapped_tr, n_hits = _wrap_bare_symbols_in_tagged(
        tagged_tr, attested_symbols, max_per_symbol=6, allow_leading_digit=True
    )
    if attested_alpha_notes:
        wrapped_tr, alpha_hits = _wrap_paren_alpha_notes_in_tagged(wrapped_tr, attested_alpha_notes)
        n_hits += alpha_hits
    if n_hits <= 0:
        return blk
    ct_j, cp_j, sp_j = parse_tagged_text(wrapped_tr)
    return {
        **blk,
        "tagged_text": ct_j,
        "plain_text": cp_j,
        "style_spans": [s.to_dict() for s in sp_j],
    }


def _upgrade_page_footnote_apparatus(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Canonicalize leading typographic `note_label`s, split sequential side-by-side footnotes, and wrap
    cap-height symbol callouts (`districts,*`, `18,770,551*`, `tervals, †`) in `<sup>...</sup>` strictly when attested.
    """
    if not blocks:
        return blocks

    upgraded = _split_side_by_side_footnotes(blocks)
    by_page_indices: dict[int, list[int]] = {}
    for i, blk in enumerate(upgraded):
        pnum = int(blk.get("page_number") or 1)
        if blk.get("type") == "footnote" and not blk.get("continues_from_prev"):
            canon_lbl = canonicalize_footnote_label(blk.get("note_label"), str(blk.get("plain_text") or ""))
            if canon_lbl != blk.get("note_label"):
                upgraded[i] = {**blk, "note_label": canon_lbl}
        by_page_indices.setdefault(pnum, []).append(i)

    for _pnum, indices in by_page_indices.items():
        attested_symbols, attested_alpha_notes, existing_prose_sups = _collect_page_apparatus_attestations(
            upgraded, indices
        )
        if not attested_symbols and not attested_alpha_notes:
            continue

        prose_needed = [s for s in attested_symbols if s not in existing_prose_sups]
        for i in indices:
            blk = upgraded[i]
            bt = blk.get("type")
            if bt not in _APPARATUS_CARRIER_TYPES:
                continue
            if bt == "table_row":
                upgraded[i] = _upgrade_table_row_callouts(blk, attested_symbols, attested_alpha_notes)
            elif prose_needed:
                tagged = str(blk.get("tagged_text") or "")
                wrapped_t, claimed_syms = _wrap_bare_symbols_in_prose(tagged, prose_needed)
                if claimed_syms:
                    ct_n, cp_n, sp_n = parse_tagged_text(wrapped_t)
                    upgraded[i] = {
                        **blk,
                        "tagged_text": ct_n,
                        "plain_text": cp_n,
                        "style_spans": [s.to_dict() for s in sp_n],
                    }
                    prose_needed = [s for s in prose_needed if s not in claimed_syms]

    return upgraded


_PAREN_ALPHA_CELL_CALLOUT_RE = re.compile(r"\(\s*(?:<(?:i|em)>)?([a-z])(?:</(?:i|em)>)?\s*\)")


def _wrap_paren_alpha_notes_in_tagged(tagged: str, alpha_notes: set[str]) -> tuple[str, int]:
    """Promote HMSO parenthesized single-letter table callouts (`6 (<i>a</i>)`) to `<sup>(a)</sup>` when attested."""
    if "(" not in tagged or not alpha_notes:
        return tagged, 0
    hits = 0

    def _repl(m: re.Match[str]) -> str:
        nonlocal hits
        letter = m.group(1)
        if letter not in alpha_notes:
            return m.group(0)
        prefix = tagged[: m.start()]
        if prefix.rfind("<sup>") > prefix.rfind("</sup>"):
            return m.group(0)
        hits += 1
        return f"<sup>({letter})</sup>"

    return _PAREN_ALPHA_CELL_CALLOUT_RE.sub(_repl, tagged), hits


def _wrap_bare_symbols_in_prose(tagged: str, symbols: list[str]) -> tuple[str, set[str]]:
    claimed: set[str] = set()
    cur = tagged
    for sym in symbols:
        if sym not in cur:
            continue
        cur, hits = _wrap_bare_symbols_in_tagged(cur, [sym], max_per_symbol=1)
        if hits > 0:
            claimed.add(sym)
    return cur, claimed


def _wrap_bare_symbols_in_tagged(
    tagged: str,
    symbols: list[str],
    *,
    max_per_symbol: int = 1,
    allow_leading_digit: bool = False,
) -> tuple[str, int]:
    total_hits = 0
    cur = tagged
    for sym in symbols:
        if sym not in cur:
            continue
        esc = re.escape(sym)
        lead_follow = (
            r"(?:\s*\d|\s+(?:<[ib]>\s*)?[A-Z0-9“\"'(\[])"
            if allow_leading_digit
            else r"\s+(?:<[ib]>\s*)?[A-Z0-9“\"'(\[]"
        )
        if sym in {"§", "¶"}:
            # Never wrap section/paragraph citations (`§ 4`, `¶ 12`)
            pat = re.compile(
                rf"(?:(?<=[A-Za-z0-9.,;:!?)”\"’\]>])(\s*)({esc})(?!(?:\s*\d))(?=$|[\s.,;:!?)”\"’\]—–\-<|])"
                rf"|^(\s*)({esc})(?!(?:\s*\d))(?=\s+(?:<[ib]>\s*)?[A-Z0-9“\"'(\[]))",
                re.MULTILINE,
            )
        else:
            pat = re.compile(
                rf"(?:(?<=[A-Za-z0-9.,;:!?)”\"’\]>])(\s*)({esc})(?=$|[\s.,;:!?)”\"’\]—–\-<|])"
                rf"|^(\s*)({esc})(?={lead_follow}))",
                re.MULTILINE,
            )

        chunks = re.split(r"(<sup>.*?</sup>)", cur, flags=re.S)
        sym_hits = 0
        out_chunks: list[str] = []
        for idx_c, chunk in enumerate(chunks):
            if idx_c % 2 == 1 or sym_hits >= max_per_symbol or sym not in chunk:
                out_chunks.append(chunk)
                continue
            at_start = idx_c == 0
            if sym in {"*", "**"} and _ELLIPSIS_STARS_RE.search(chunk):
                # Split by lines so an ellipsis on line 1 (`cattle * * * *`) does not block `farmer.*` on line 2
                lines = chunk.split("\n")
                new_lines: list[str] = []
                for ln_i, ln in enumerate(lines):
                    if sym_hits < max_per_symbol and sym in ln and not _ELLIPSIS_STARS_RE.search(ln):
                        ln, n_sub = _sub_callout_pattern(
                            pat, ln, sym, max_per_symbol - sym_hits, at_line_start=(at_start or ln_i > 0)
                        )
                        sym_hits += n_sub
                    new_lines.append(ln)
                out_chunks.append("\n".join(new_lines))
            else:
                new_chunk, n_sub = _sub_callout_pattern(
                    pat, chunk, sym, max_per_symbol - sym_hits, at_line_start=at_start
                )
                sym_hits += n_sub
                out_chunks.append(new_chunk)
        cur = "".join(out_chunks)
        total_hits += sym_hits
    return cur, total_hits


def _sub_callout_pattern(
    pat: re.Pattern[str], text: str, sym: str, limit: int, *, at_line_start: bool = True
) -> tuple[str, int]:
    used = 0

    def _repl(m: re.Match[str]) -> str:
        nonlocal used
        if used >= limit or (m.group(4) is not None and m.start() == 0 and not at_line_start):
            return m.group(0)
        if m.group(1) and m.start() > 0 and text[m.start() - 1].isalpha() and re.match(r"\s+[a-z]", text[m.end() :]):
            return m.group(0)
        used += 1
        if m.group(2) is not None:
            return f"{m.group(1)}<sup>{m.group(2)}</sup>"
        return f"{m.group(3)}<sup>{m.group(4)}</sup>"

    new_text = pat.sub(_repl, text)
    return new_text, used


def _mk_cell(tagged_str: str) -> dict[str, Any]:
    ct, cp, _ = parse_tagged_text(tagged_str.strip())
    return {"text": ct, "plain_text": cp, "colspan": 1, "rowspan": 1}

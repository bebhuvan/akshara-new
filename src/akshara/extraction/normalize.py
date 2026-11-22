"""Normalize Lean Observation Wire output into canonical BlockIR."""

from __future__ import annotations

import re
from typing import Any

from akshara.extraction.wire_text import CONTROL_CHARS_WARNING, strip_control_chars
from akshara.core.hashes import nfc_text
from akshara.core.tags import extract_inline_markers, parse_tagged_text

LIBRARY_RESIDUE_RE = re.compile(
    r"(?:cornell\s+university\s+library|digitized\s+by\s+(?:google|microsoft| the\s+internet\s+archive)|"
    r"bought\s+with\s+the\s+income\s+from\s+the\s+sage\s+endowment|"
    r"university\s+of\s+(?:toronto|california)\s+library|"
    r"stanford\s+university\s+libraries|harvard\s+college\s+library|"
    r"generated\s+at\s+university|original\s+from\s+the\s+university)",
    re.IGNORECASE,
)

LEADING_NOTE_MARKER_RE = re.compile(
    r"^\s*(?:<sup>\s*([*†‡§‖¶]+|\d+|[a-zA-Z])\s*</sup>|([*†‡§‖¶]+|\d+\.(?=\s)|[a-zA-Z]\)))\s*"
)

_ROMAN_RE = re.compile(r"^[ivxlcdm]+$", re.IGNORECASE)
_ROMAN_VALS = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}
# Octavo/quarto binder gathering signatures at the foot of pages (e.g. "b", "G", "H", "2A", "B 2")
_BINDER_SIG_RE = re.compile(r"^(?:[A-HJ-UWYZ]|[a-hj-uwyz]|\d+[A-Za-z]|[A-Za-z]\s*\d+|\*+\d*)$")
# Bottom-margin multi-volume direction/gathering marks (e.g. "VOL. I.", "VOL. II. 2 B")
_BOTTOM_VOL_SIG_RE = re.compile(
    r"^\s*VOL\.?\s+[IVXLCDM\d]+\.?(?:\s+(?:\d+\s*)?[A-HJ-UWYZ*]\d*)?\s*$",
    re.IGNORECASE,
)

# Leader-dot colonial ledger patterns (e.g. "Agricultural implements . . . . . 1 7 6" or "Rs.14 0 0")
_TRIPLET_HEADER_PREFIX_RE = re.compile(
    r"^\s*(Rs\.?\s+A(?:s)?\.?\s+P\.?|£\s+s\.?\s+d\.?)\s*\n+([\s\S]+)$",
    re.IGNORECASE,
)
_LEADER_TRIPLET_ROW_RE = re.compile(
    r"^([\s\S]*?)(?:\s*(?:\.\s*){2,}|\s*…+\s*|\s{2,})((?:Rs\.?|£)?\s*\d[\d,]*)\s+(\d{1,2})\s+(\d{1,2})\s*$",
    re.IGNORECASE,
)
_STANDALONE_TRIPLET_TOTAL_RE = re.compile(
    r"^\s*((?:Total\s*)?(?:Rs\.?|£)\s*\d[\d,]*|\d[\d,]*)\s+(\d{1,2})\s+(\d{1,2})\s*$",
    re.IGNORECASE,
)
_LEADER_PAIR_ROW_RE = re.compile(
    r"^([\s\S]*?)(?:\s*(?:\.\s*){2,}|\s*…+\s*)((?:Rs\.?|£|\$)?\s*[-–—]?\d[\d,.½¼¾]*%?)\s*$",
    re.IGNORECASE,
)
_CELL_LEADING_STAR_NUM_RE = re.compile(r"^(\s*)([*†‡§‖¶]+)(\s*\d)", re.MULTILINE)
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


def roman_to_int(text: str) -> int | None:
    s = text.strip().lower()
    if not s or not _ROMAN_RE.match(s):
        return None
    total = 0
    prev = 0
    for ch in reversed(s):
        val = _ROMAN_VALS.get(ch, 0)
        if val < prev:
            total -= val
        else:
            total += val
            prev = val
    return total if 1 <= total <= 400 else None


def int_to_roman(num: int, *, upper: bool = False) -> str:
    pairs = [
        (100, "c"),
        (90, "xc"),
        (50, "l"),
        (40, "xl"),
        (10, "x"),
        (9, "ix"),
        (5, "v"),
        (4, "iv"),
        (1, "i"),
    ]
    out: list[str] = []
    rem = max(1, num)
    for val, sym in pairs:
        while rem >= val:
            out.append(sym)
            rem -= val
    res = "".join(out)
    return res.upper() if upper else res


def is_binder_signature(folio_text: str | None, page_number: int = 1) -> bool:
    """Return True if `folio_text` is a bottom-margin octavo/quarto printer's signature rather than pagination."""
    if not folio_text:
        return False
    cleaned = folio_text.strip().strip("[]().")
    if not cleaned:
        return True
    if _BINDER_SIG_RE.match(cleaned) and cleaned.upper() not in {"C", "D", "L", "M"}:
        return True
    # Single uppercase Roman letters like "C", "D", "L", "M" in body leaves are gathering signatures when >=50 leaves don't match
    if (
        len(cleaned) == 1
        and (cleaned in {"D", "M"} or (cleaned in {"C", "L"} and page_number < 45))
        and page_number < 85
    ):
        return True
    if len(cleaned) == 1 and cleaned in {"c", "d", "l", "m"} and page_number < 45:
        return True
    return False


def is_bottom_volume_signature(plain_text: str | None, bbox: Any) -> bool:
    """Return True if a block at the bottom margin (`y0 >= 880`) is a printer's multi-volume direction line (`VOL. I.`)."""
    if not plain_text:
        return False
    if not isinstance(bbox, list) or len(bbox) != 4 or bbox == [0, 0, 1000, 1000]:
        return False
    if int(bbox[1]) < 880:
        return False
    cleaned = plain_text.replace("\n", " ").strip()
    return bool(len(cleaned) <= 24 and _BOTTOM_VOL_SIG_RE.match(cleaned))


def solve_monotonic_folios(pages: list[dict[str, Any]]) -> dict[int, str]:
    """Infer clean printed folios across a book, filtering octavo signatures (`b`, `G`, `H`) and
    interpolating unnumbered chapter/appendix openings via piecewise-constant leaf-to-folio offsets.
    """
    from collections import Counter

    arabic_obs: dict[int, int] = {}
    roman_obs: dict[int, tuple[int, bool]] = {}

    for p in pages:
        pnum = int(p["page_number"])
        if p.get("status") == "blank_preflight":
            continue
        raw = str(p.get("printed_folio") or "").strip()
        if not raw or is_binder_signature(raw, pnum):
            continue
        clean = re.sub(r"^(?:p\.?|page)\s*", "", raw, flags=re.IGNORECASE).strip(" []().—–-")
        if clean.isdigit():
            val = int(clean)
            if 1 <= val <= max(2000, len(pages) + 50):
                arabic_obs[pnum] = val
        else:
            rval = roman_to_int(clean)
            if rval is not None and pnum <= 60 and rval <= 60:
                roman_obs[pnum] = (rval, clean.isupper())

    # Filter out isolated PDF-leaf-echo hallucinations and 1-page rubber accession stamps (e.g. `431` on unnumbered folio 1)
    offset_votes = Counter(pnum - fval for pnum, fval in arabic_obs.items())
    dominant_offsets = {off for off, cnt in offset_votes.items() if cnt >= 3}
    if dominant_offsets:
        arabic_obs = {
            pnum: fval
            for pnum, fval in arabic_obs.items()
            if (pnum - fval) in dominant_offsets
            or any(
                abs(other_p - pnum) <= 3 and (other_p - arabic_obs[other_p]) == (pnum - fval)
                for other_p in arabic_obs
                if other_p != pnum
            )
        }

    first_arabic_page = min(arabic_obs) if arabic_obs else None
    # Adjust first_arabic_page back to where folio 1 actually starts (often an unnumbered chapter-1 recto!)
    if first_arabic_page is not None:
        first_offset = first_arabic_page - arabic_obs[first_arabic_page]
        implied_folio_one_page = 1 + first_offset
        if 1 <= implied_folio_one_page < first_arabic_page:
            first_arabic_page = implied_folio_one_page

    solved: dict[int, str] = {}
    sorted_arabic = sorted(arabic_obs.items())
    sorted_roman = sorted(roman_obs.items())

    for p in pages:
        pnum = int(p["page_number"])
        if p.get("status") == "blank_preflight":
            solved[pnum] = str(pnum)
            continue

        # 1. Exact clean Arabic observation aligned with neighbors
        if pnum in arabic_obs:
            off = pnum - arabic_obs[pnum]
            # Verify not a 1-page outlier vs immediate left & right neighbors
            neighbors = [arabic_obs[np] for np in (pnum - 2, pnum - 1, pnum + 1, pnum + 2) if np in arabic_obs]
            if not neighbors or any(
                (np - arabic_obs[np]) == off for np in (pnum - 2, pnum - 1, pnum + 1, pnum + 2) if np in arabic_obs
            ):
                solved[pnum] = str(arabic_obs[pnum])
                continue

        # 2. Interpolate Arabic body region
        if first_arabic_page is not None and pnum >= first_arabic_page and sorted_arabic:
            # Pick nearest observed Arabic page's offset (preferring preceding page within same gathering)
            nearest_p, nearest_f = min(
                sorted_arabic, key=lambda item: (abs(item[0] - pnum), 0 if item[0] <= pnum else 1)
            )
            inferred = pnum - (nearest_p - nearest_f)
            if inferred >= 1:
                solved[pnum] = str(inferred)
                continue

        # 3. Roman frontmatter region
        if pnum in roman_obs:
            rval, is_up = roman_obs[pnum]
            solved[pnum] = int_to_roman(rval, upper=is_up)
            continue
        if sorted_roman and (first_arabic_page is None or pnum < first_arabic_page):
            nearest_rp, (nearest_rf, is_up) = min(sorted_roman, key=lambda item: abs(item[0] - pnum))
            inferred_r = pnum - (nearest_rp - nearest_rf)
            if 1 <= inferred_r <= 60 and abs(nearest_rp - pnum) <= 6:
                solved[pnum] = int_to_roman(inferred_r, upper=is_up)
                continue

        raw = str(p.get("printed_folio") or "").strip()
        if raw and not is_binder_signature(raw, pnum):
            solved[pnum] = raw
        else:
            solved[pnum] = str(pnum)

    return solved


def upgrade_colonial_table_blocks(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deterministically upgrade 1-column leader-dot colonial ledgers (`Rs. As. P.` / `Item ... Amount`)
    into multi-column 2D `cells` and promote leading numeric footnote stars (`*8,875` -> `<sup>*</sup>8,875`).
    """
    expanded_blocks: list[dict[str, Any]] = []
    for b_i, blk in enumerate(blocks):
        raw_tt = str(blk.get("tagged_text") or "")
        if "<" in raw_tt and re.search(
            r"<(?:one|two|three|four|five|six|seven|eight|nine|ten)[a-z-]*>", raw_tt, re.IGNORECASE
        ):
            ct_fix, cp_fix, sp_fix = parse_tagged_text(raw_tt)
            upd_cells_fix = None
            if blk.get("cells"):
                upd_cells_fix = []
                for c in blk["cells"]:
                    cct, ccp, _ = parse_tagged_text(str(c.get("text") or ""))
                    upd_cells_fix.append({**c, "text": cct, "plain_text": ccp})
            blk = {
                **blk,
                "tagged_text": ct_fix,
                "plain_text": cp_fix,
                "style_spans": [s.to_dict() for s in sp_fix],
                **({"cells": upd_cells_fix} if upd_cells_fix is not None else {}),
            }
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
        # Split combined "Rs. As. P.\n2 Value of bullocks . . . 1 5 6" single-cell blocks
        if len(cells) <= 1 and "|" not in tagged:
            m_hdr = _TRIPLET_HEADER_PREFIX_RE.match(tagged)
            if m_hdr and _LEADER_TRIPLET_ROW_RE.match(m_hdr.group(2).strip()):
                hdr_tokens = m_hdr.group(1).split()
                hdr_cells = [{"text": "", "plain_text": "", "colspan": 1, "rowspan": 1}] + [
                    {"text": tok, "plain_text": tok, "colspan": 1, "rowspan": 1} for tok in hdr_tokens
                ]
                hdr_blk = {
                    **blk,
                    "block_id": f"{blk['block_id']}h",
                    "tagged_text": " | ".join(c["text"] for c in hdr_cells),
                    "plain_text": " | ".join(c["plain_text"] for c in hdr_cells),
                    "table_role": "header",
                    "cells": hdr_cells,
                }
                expanded_blocks.append(hdr_blk)
                rest_tagged, rest_plain, rest_spans = parse_tagged_text(m_hdr.group(2).strip())
                blk = {
                    **blk,
                    "tagged_text": rest_tagged,
                    "plain_text": rest_plain,
                    "style_spans": [s.to_dict() for s in rest_spans],
                    "table_role": "data",
                    "cells": [{"text": rest_tagged, "plain_text": rest_plain, "colspan": 1, "rowspan": 1}],
                }
        expanded_blocks.append(blk)

    # Group contiguous same-page 1-column table_row runs and check if they form a leader-dot ledger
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

        run = out[idx:end]
        non_hdr = [b for b in run if b.get("table_role") != "header"]
        if non_hdr and all(len(b.get("cells") or []) <= 1 for b in non_hdr):
            triplet_matches = [_parse_leader_triplet(b["tagged_text"]) for b in non_hdr]
            if sum(1 for m in triplet_matches if m is not None) >= max(2, len(non_hdr) - 1):
                for offset, b in enumerate(run):
                    if b.get("table_role") == "header" and len(b.get("cells") or []) == 4:
                        continue
                    parsed = _parse_leader_triplet(b["tagged_text"])
                    if parsed is not None:
                        label_t, maj_t, mid_t, mnr_t, is_tot = parsed
                        new_cells = [_mk_cell(label_t), _mk_cell(maj_t), _mk_cell(mid_t), _mk_cell(mnr_t)]
                        role = (
                            "total"
                            if (is_tot or (offset == len(run) - 1 and not label_t.strip()))
                            else (b.get("table_role") or "data")
                        )
                        if role == "total" and not new_cells[0]["plain_text"]:
                            new_cells[0] = _mk_cell("Total")
                        joined_t = " | ".join(c["text"] for c in new_cells)
                        ct, cp, csp = parse_tagged_text(joined_t)
                        out[idx + offset] = {
                            **b,
                            "tagged_text": ct,
                            "plain_text": cp,
                            "style_spans": [s.to_dict() for s in csp],
                            "table_role": role,
                            "cells": new_cells,
                        }
            else:
                pair_matches = [_parse_leader_pair(b["tagged_text"]) for b in non_hdr]
                if sum(1 for m in pair_matches if m is not None) >= max(2, int(len(non_hdr) * 0.75)):
                    for offset, b in enumerate(run):
                        parsed_p = _parse_leader_pair(b["tagged_text"])
                        if parsed_p is not None:
                            lbl_t, val_t, is_tot = parsed_p
                            new_cells = [_mk_cell(lbl_t), _mk_cell(val_t)]
                            role = "total" if is_tot else (b.get("table_role") or "data")
                            joined_t = " | ".join(c["text"] for c in new_cells)
                            ct, cp, csp = parse_tagged_text(joined_t)
                            out[idx + offset] = {
                                **b,
                                "tagged_text": ct,
                                "plain_text": cp,
                                "style_spans": [s.to_dict() for s in csp],
                                "table_role": role,
                                "cells": new_cells,
                            }

        # Left-pad unlabelled indented numeric summary/continuation rows (`bbox[0] - min_x0 >= 200`)
        # when a multi-column prose-stub table omits the empty left stub cell on an indented total row.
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

        # Normalize leading footnote callout symbols on numbers inside cells (`*8,875` -> `<sup>*</sup>8,875`)
        for pos in range(idx, end):
            b = out[pos]
            cells = b.get("cells") or []
            changed = False
            upd_cells: list[dict[str, Any]] = []
            for c in cells:
                ctext = str(c.get("text") or "")
                if "<sup>" not in ctext and _CELL_LEADING_STAR_NUM_RE.search(ctext):
                    ctext = _CELL_LEADING_STAR_NUM_RE.sub(r"\1<sup>\2</sup>\3", ctext)
                    ct_norm, cp_norm, _ = parse_tagged_text(ctext)
                    upd_cells.append({**c, "text": ct_norm, "plain_text": cp_norm})
                    changed = True
                else:
                    upd_cells.append(c)
            if changed:
                joined_t = " | ".join(c["text"] for c in upd_cells)
                ct, cp, csp = parse_tagged_text(joined_t)
                out[pos] = {
                    **b,
                    "tagged_text": ct,
                    "plain_text": cp,
                    "style_spans": [s.to_dict() for s in csp],
                    "cells": upd_cells,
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
        if (
            not rem
            or not all(any(ch.isalpha() for ch in parse_tagged_text(seg)[1]) for seg in segs)
            or not any(ch.isalpha() for ch in parse_tagged_text(rem)[1])
            or any(
                seg.lstrip().startswith("[") or seg.count("[") != seg.count("]") or seg.count("(") != seg.count(")")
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
                    cells = [{"text": "", "plain_text": "", "colspan": 1, "rowspan": 1}, *cells]
                    changed = True
                    padded_header_in_run = True
            elif modal_w >= 3 and b.get("table_role") == "subheader" and len(cells) == 1 and curr_w == 1:
                cells = [
                    cells[0],
                    *({"text": "", "plain_text": "", "colspan": 1, "rowspan": 1} for _ in range(modal_w - 1)),
                ]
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

    carrier_types = {"body", "heading", "blockquote", "verse", "table_row", "caption", "list_item"}
    for pnum, indices in by_page_indices.items():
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
            elif bt in carrier_types and bt != "table_row":
                for m in extract_inline_markers(str(blk.get("tagged_text") or "")):
                    existing_prose_sups.add(m)

        if not attested_symbols and not attested_alpha_notes:
            continue

        prose_needed = [s for s in attested_symbols if s not in existing_prose_sups]
        for i in indices:
            blk = upgraded[i]
            bt = blk.get("type")
            if bt not in carrier_types:
                continue
            if bt == "table_row":
                cells = blk.get("cells") or []
                if cells:
                    cell_changed = False
                    new_cells: list[dict[str, Any]] = []
                    for c in cells:
                        ct = str(c.get("text") or "")
                        wrapped_ct, n_hits = _wrap_bare_symbols_in_tagged(ct, attested_symbols, max_per_symbol=4)
                        if attested_alpha_notes:
                            wrapped_ct, alpha_hits = _wrap_paren_alpha_notes_in_tagged(wrapped_ct, attested_alpha_notes)
                            n_hits += alpha_hits
                        if n_hits > 0:
                            ct_n, cp_n, _ = parse_tagged_text(wrapped_ct)
                            new_cells.append({**c, "text": ct_n, "plain_text": cp_n})
                            cell_changed = True
                        else:
                            new_cells.append(c)
                    if cell_changed:
                        joined = " | ".join(c["text"] for c in new_cells)
                        ct_j, cp_j, sp_j = parse_tagged_text(joined)
                        upgraded[i] = {
                            **blk,
                            "tagged_text": ct_j,
                            "plain_text": cp_j,
                            "style_spans": [s.to_dict() for s in sp_j],
                            "cells": new_cells,
                        }
                else:
                    tagged_tr = str(blk.get("tagged_text") or "")
                    wrapped_tr, n_hits = _wrap_bare_symbols_in_tagged(tagged_tr, attested_symbols, max_per_symbol=6)
                    if attested_alpha_notes:
                        wrapped_tr, alpha_hits = _wrap_paren_alpha_notes_in_tagged(wrapped_tr, attested_alpha_notes)
                        n_hits += alpha_hits
                    if n_hits > 0:
                        ct_j, cp_j, sp_j = parse_tagged_text(wrapped_tr)
                        upgraded[i] = {
                            **blk,
                            "tagged_text": ct_j,
                            "plain_text": cp_j,
                            "style_spans": [s.to_dict() for s in sp_j],
                        }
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


def _wrap_bare_symbols_in_tagged(tagged: str, symbols: list[str], *, max_per_symbol: int = 1) -> tuple[str, int]:
    total_hits = 0
    cur = tagged
    for sym in symbols:
        if sym not in cur:
            continue
        esc = re.escape(sym)
        if sym in {"*", "**"}:
            # Never touch spaced/repeated asterisk ellipses (`* * *` guarded per-line below)
            pat = re.compile(
                rf"(?:(?<=[A-Za-z0-9.,;:!?)”\"’\]>])(\s*)({esc})(?=$|[\s.,;:!?)”\"’\]—–\-<|])"
                rf"|^(\s*)({esc})(?=\s+(?:<[ib]>\s*)?[A-Z0-9“\"'(\[]))"
            )
        elif sym in {"§", "¶"}:
            # Never wrap section/paragraph citations (`§ 4`, `¶ 12`)
            pat = re.compile(
                rf"(?:(?<=[A-Za-z0-9.,;:!?)”\"’\]>])(\s*)({esc})(?!(?:\s*\d))(?=$|[\s.,;:!?)”\"’\]—–\-<|])"
                rf"|^(\s*)({esc})(?!(?:\s*\d))(?=\s+(?:<[ib]>\s*)?[A-Z0-9“\"'(\[]))"
            )
        else:
            pat = re.compile(
                rf"(?:(?<=[A-Za-z0-9.,;:!?)”\"’\]>])(\s*)({esc})(?=$|[\s.,;:!?)”\"’\]—–\-<|])"
                rf"|^(\s*)({esc})(?=\s+(?:<[ib]>\s*)?[A-Z0-9“\"'(\[]))"
            )

        chunks = re.split(r"(<sup>.*?</sup>)", cur, flags=re.S)
        sym_hits = 0
        out_chunks: list[str] = []
        for idx_c, chunk in enumerate(chunks):
            if idx_c % 2 == 1 or sym_hits >= max_per_symbol or sym not in chunk:
                out_chunks.append(chunk)
                continue
            if sym in {"*", "**"} and _ELLIPSIS_STARS_RE.search(chunk):
                # Split by lines so an ellipsis on line 1 (`cattle * * * *`) does not block `farmer.*` on line 2
                lines = chunk.split("\n")
                new_lines: list[str] = []
                for ln in lines:
                    if sym_hits < max_per_symbol and sym in ln and not _ELLIPSIS_STARS_RE.search(ln):
                        ln, n_sub = _sub_callout_pattern(pat, ln, sym, max_per_symbol - sym_hits)
                        sym_hits += n_sub
                    new_lines.append(ln)
                out_chunks.append("\n".join(new_lines))
            else:
                new_chunk, n_sub = _sub_callout_pattern(pat, chunk, sym, max_per_symbol - sym_hits)
                sym_hits += n_sub
                out_chunks.append(new_chunk)
        cur = "".join(out_chunks)
        total_hits += sym_hits
    return cur, total_hits


def _sub_callout_pattern(pat: re.Pattern[str], text: str, sym: str, limit: int) -> tuple[str, int]:
    used = 0

    def _repl(m: re.Match[str]) -> str:
        nonlocal used
        if used >= limit:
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


def _parse_leader_triplet(tagged_text: str) -> tuple[str, str, str, str, bool] | None:
    txt = tagged_text.strip()
    m = _LEADER_TRIPLET_ROW_RE.match(txt)
    if m:
        lbl = re.sub(r"[\s.…]+$", "", m.group(1)).strip()
        is_tot = bool(re.match(r"^\s*(?:grand\s+|sub-?)?totals?\b", lbl, re.IGNORECASE))
        return lbl, m.group(2).strip(), m.group(3).strip(), m.group(4).strip(), is_tot
    m_tot = _STANDALONE_TRIPLET_TOTAL_RE.match(txt)
    if m_tot:
        maj = re.sub(r"^\s*Total\s*", "", m_tot.group(1), flags=re.IGNORECASE).strip()
        return "Total", maj, m_tot.group(2).strip(), m_tot.group(3).strip(), True
    return None


def _parse_leader_pair(tagged_text: str) -> tuple[str, str, bool] | None:
    m = _LEADER_PAIR_ROW_RE.match(tagged_text.strip())
    if not m:
        return None
    lbl = re.sub(r"[\s.…]+$", "", m.group(1)).strip()
    if not lbl:
        return None
    is_tot = bool(re.match(r"^\s*(?:grand\s+|sub-?)?totals?\b", lbl, re.IGNORECASE))
    return lbl, m.group(2).strip(), is_tot


def is_library_or_scanner_residue(text: str, page_number: int, page_count: int) -> bool:
    """Identify university bookplates, accession stamps, and digitization notices on outer flyleaves."""
    if not text:
        return False
    in_outer_leaves = page_number <= 8 or page_number >= max(1, page_count - 6)
    if in_outer_leaves and LIBRARY_RESIDUE_RE.search(text):
        return True
    return False


def normalize_wire_page(
    wire_data: dict[str, Any],
    *,
    page_number: int,
    page_count: int,
    source_page_sha256: str,
    provenance: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Convert one `PageExtractWireOutput` dict into `(page_record, normalized_blocks)`."""
    wire_data, control_chars = strip_control_chars(wire_data)
    printed_folio = wire_data.get("printed_folio")
    printed_folio_str = nfc_text(str(printed_folio)).strip() if printed_folio is not None else None
    if not printed_folio_str or is_binder_signature(printed_folio_str, page_number):
        printed_folio_str = None

    raw_blocks = wire_data.get("blocks") or []
    page_orientation = str(wire_data.get("page_orientation") or "upright")
    yx_swapped = _detect_yx_swapped_wire_bboxes(raw_blocks, page_orientation=page_orientation)
    y0_x0_x1_y1_table = False if yx_swapped else _detect_y0_x0_x1_y1_table_bboxes(raw_blocks)
    normalized_blocks: list[dict[str, Any]] = []

    for idx, raw in enumerate(raw_blocks, start=1):
        btype = str(raw.get("type") or "body").strip()
        raw_text = strip_scanline_markers(nfc_text(str(raw.get("text") or "")))
        canonical_tagged, plain_text, spans = parse_tagged_text(raw_text)

        if btype in {
            "illustration",
            "illustration_marker",
            "caption",
            "body",
            "imprint",
        } and is_library_or_scanner_residue(plain_text, page_number, page_count):
            btype = "scanner_residue"
        elif btype == "illustration_marker":
            btype = "illustration"

        if btype == "folio" and not printed_folio_str and plain_text.strip():
            cand_folio = plain_text.strip()
            if not is_binder_signature(cand_folio, page_number):
                printed_folio_str = cand_folio

        raw_box_2d = raw.get("box_2d")
        raw_bbox = raw.get("bbox")
        if yx_swapped and raw_box_2d is None and isinstance(raw_bbox, list) and len(raw_bbox) == 4:
            raw_box_2d = raw_bbox
            raw_bbox = None
        bbox = _normalize_bbox(raw_bbox, raw_box_2d)
        if y0_x0_x1_y1_table and btype == "table_row" and bbox != [0, 0, 1000, 1000]:
            bbox = _fix_single_y0_x0_x1_y1_bbox(bbox)
        if btype in {"body", "imprint", "caption", "margin_note"} and is_bottom_volume_signature(plain_text, bbox):
            btype = "folio"
        cells = _normalize_cells(raw.get("cells"), canonical_tagged, btype)
        if btype == "table_row" and cells and not plain_text.strip():
            canonical_tagged = " | ".join(c["text"] for c in cells)
            canonical_tagged, plain_text, spans = parse_tagged_text(canonical_tagged)

        note_label = raw.get("note_label")
        if btype == "footnote":
            if note_label is not None:
                note_label = canonicalize_footnote_label(str(note_label), plain_text)
            elif not raw.get("continues_from_prev", False):
                m = LEADING_NOTE_MARKER_RE.match(canonical_tagged)
                if m:
                    inferred = (m.group(1) or m.group(2) or "").rstrip(".)").strip()
                    note_label = inferred or None

        table_role = raw.get("table_role")
        if btype == "table_row" and not table_role and cells:
            first_non_empty = next((c["plain_text"] for c in cells if c.get("plain_text", "").strip()), "")
            if re.match(r"^\s*(?:grand\s+totals?\b|totals?\s*[.…–—\-]*\s*$)", first_non_empty, re.IGNORECASE):
                table_role = "total"
            elif re.match(r"^\s*(?:sub-?totals?\b|totals?\s+\w+)", first_non_empty, re.IGNORECASE):
                table_role = "subtotal"
            else:
                table_role = "data"

        heading_level = raw.get("heading_level")
        if btype == "heading":
            heading_level = int(heading_level) if heading_level in {1, 2, 3, 4} else 2
        else:
            heading_level = None

        normalized_blocks.append(
            {
                "block_id": f"p{page_number:04d}-b{idx:04d}",
                "page_number": page_number,
                "reading_order": idx,
                "type": btype,
                "bbox": bbox,
                "tagged_text": canonical_tagged,
                "plain_text": plain_text,
                "style_spans": [s.to_dict() for s in spans],
                "heading_level": heading_level,
                "note_label": note_label,
                "continues_from_prev": bool(raw.get("continues_from_prev", False)),
                "continues_to_next": bool(raw.get("continues_to_next", False)),
                "table_role": table_role if btype == "table_row" else None,
                "cells": cells if btype == "table_row" else None,
            }
        )

    normalized_blocks = upgrade_colonial_table_blocks(normalized_blocks)

    page_record = {
        "page_number": page_number,
        "status": "extracted",
        "printed_folio": printed_folio_str,
        "page_orientation": str(wire_data.get("page_orientation") or "upright"),
        "warning_codes": [*(wire_data.get("warning_codes") or []), *([CONTROL_CHARS_WARNING] if control_chars else [])],
        "source_page_sha256": source_page_sha256,
        "provenance": provenance or {},
    }
    return page_record, normalized_blocks


def make_blank_page_record(page_number: int, source_page_sha256: str) -> dict[str, Any]:
    return {
        "page_number": page_number,
        "status": "blank_preflight",
        "printed_folio": None,
        "page_orientation": "upright",
        "warning_codes": ["blank_page"],
        "source_page_sha256": source_page_sha256,
        "provenance": {"stage": "preflight_blank", "cost_estimate_usd": 0.0},
    }


def make_fail_closed_page_record(page_number: int, source_page_sha256: str, reason: str) -> dict[str, Any]:
    return {
        "page_number": page_number,
        "status": "fail_closed",
        "printed_folio": None,
        "page_orientation": "upright",
        "warning_codes": ["illegible_region"],
        "source_page_sha256": source_page_sha256,
        "provenance": {"stage": "fail_closed", "reason": reason},
    }


def _detect_yx_swapped_wire_bboxes(
    raw_blocks: list[dict[str, Any]],
    *,
    page_orientation: str = "upright",
) -> bool:
    """Detect when a model emitted native `[ymin, xmin, ymax, xmax]` coordinates inside `bbox`.

    Horizontal text blocks (`table_row`, `heading`, `toc_entry`, `running_header`) are wider than tall:
    in `[x0, y0, x1, y1]`, `(b[2]-b[0]) > (b[3]-b[1])*2.5`, whereas in `[ymin, xmin, ymax, xmax]`,
    `(b[3]-b[1]) > (b[2]-b[0])*2.5` and `b[0]` increases down the page.
    On un-rotated scans of sideways broadside pages (`rotated_cw_90` / `rotated_ccw_90`), vertical
    rows legitimately have `span_13 > span_02`, so skip the swap heuristic.
    """
    if page_orientation in {"rotated_cw_90", "rotated_ccw_90"}:
        return False
    yx_votes = 0
    xy_votes = 0
    horiz_types = {"table_row", "heading", "toc_entry", "running_header", "footnote"}
    for blk in raw_blocks:
        if blk.get("box_2d") is not None:
            continue
        bb = blk.get("bbox")
        if not (isinstance(bb, list) and len(bb) == 4):
            continue
        if bb == [0, 0, 1000, 1000]:
            continue
        btype = str(blk.get("type") or "body")
        span_02 = abs(int(bb[2]) - int(bb[0]))
        span_13 = abs(int(bb[3]) - int(bb[1]))
        if btype in horiz_types or (span_02 < 90 and span_13 > 250) or (span_13 < 90 and span_02 > 250):
            if span_13 > max(120, int(span_02 * 2.5)):
                yx_votes += 1
            elif span_02 > max(120, int(span_13 * 2.5)):
                xy_votes += 1
    return yx_votes >= 2 and yx_votes > xy_votes * 2


def _detect_y0_x0_x1_y1_table_bboxes(raw_blocks: list[dict[str, Any]]) -> bool:
    """Detect when consecutive `table_row` blocks encode `[y0, x0, x1, y1]` (chaining `next.b[0] ~ prev.b[3]`)."""
    t_bbs: list[list[int]] = []
    for blk in raw_blocks:
        if blk.get("type") != "table_row" or blk.get("box_2d") is not None:
            continue
        bb = blk.get("bbox")
        if isinstance(bb, list) and len(bb) == 4 and bb != [0, 0, 1000, 1000]:
            t_bbs.append([max(0, min(1000, int(v))) for v in bb])
    if len(t_bbs) < 3:
        return False
    y0_chain_votes = 0
    xy_chain_votes = 0
    for prev_b, curr_b in zip(t_bbs, t_bbs[1:]):
        if (
            0 < prev_b[3] - prev_b[0] <= 120
            and prev_b[2] - prev_b[1] >= 120
            and 0 < curr_b[3] - curr_b[0] <= 120
            and curr_b[2] - curr_b[1] >= 120
            and curr_b[0] >= prev_b[0] + 4
            and abs(curr_b[0] - prev_b[3]) <= 20
        ):
            y0_chain_votes += 1
        if (
            0 < prev_b[3] - prev_b[1] <= 120
            and prev_b[2] - prev_b[0] >= 120
            and 0 < curr_b[3] - curr_b[1] <= 120
            and curr_b[2] - curr_b[0] >= 120
            and curr_b[1] >= prev_b[1] + 4
            and abs(curr_b[1] - prev_b[3]) <= 20
        ):
            xy_chain_votes += 1
    return y0_chain_votes >= 3 and y0_chain_votes > xy_chain_votes * 2


def _fix_single_y0_x0_x1_y1_bbox(bb: list[int]) -> list[int]:
    if len(bb) == 4 and 0 < bb[3] - bb[0] <= 140 and bb[2] - bb[1] >= 120:
        x0, y0, x1, y1 = bb[1], bb[0], bb[2], bb[3]
        return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
    return bb


def upright_table_bboxes_for_page(
    page_rows: list[dict[str, Any]],
    page_orientation: str = "upright",
    *,
    totals_block_id: str | None = None,
) -> list[list[int]]:
    """Return `[x0, y0, x1, y1]` bboxes in upright display coordinates for `page_rows`."""
    raw_bbs = [list(r.get("bbox") or [0, 0, 1000, 1000]) for r in page_rows]
    if _detect_y0_x0_x1_y1_table_bboxes(page_rows):
        raw_bbs = [_fix_single_y0_x0_x1_y1_bbox(b) for b in raw_bbs]

    valid = [b for b in raw_bbs if len(b) == 4 and b != [0, 0, 1000, 1000]]
    if not valid:
        return raw_bbs

    horiz_count = sum(1 for b in valid if (b[2] - b[0]) > (b[3] - b[1]) * 1.4)
    vert_count = sum(1 for b in valid if (b[3] - b[1]) > (b[2] - b[0]) * 1.4)

    if vert_count > horiz_count:
        # Unrotated portrait coordinates of a sideways broadside table
        orient = page_orientation if page_orientation in {"rotated_ccw_90", "rotated_cw_90"} else ""
        if not orient and totals_block_id:
            tot_bb = next((b for r, b in zip(page_rows, raw_bbs) if str(r.get("block_id")) == totals_block_id), None)
            other_xs = [b[0] for r, b in zip(page_rows, raw_bbs) if str(r.get("block_id")) != totals_block_id]
            if tot_bb and other_xs:
                orient = "rotated_ccw_90" if tot_bb[0] >= (sum(other_xs) / len(other_xs)) else "rotated_cw_90"
        if orient == "rotated_cw_90":
            return [[b[1], max(0, 1000 - b[2]), b[3], min(1000, 1000 - b[0])] for b in raw_bbs]
        return [[max(0, 1000 - b[3]), b[0], min(1000, 1000 - b[1]), b[2]] for b in raw_bbs]

    return raw_bbs


def _normalize_bbox(raw_bbox: Any, raw_box_2d: Any = None) -> list[int]:
    """Normalize `[x0, y0, x1, y1]` `bbox` or Gemini native `[ymin, xmin, ymax, xmax]` `box_2d` into `[x0, y0, x1, y1]`."""
    if isinstance(raw_box_2d, list) and len(raw_box_2d) == 4 and (raw_bbox is None or raw_bbox == [0, 0, 1000, 1000]):
        y0, x0, y1, x1 = [max(0, min(1000, int(v))) for v in raw_box_2d]
        return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
    if isinstance(raw_bbox, list) and len(raw_bbox) == 4:
        x0, y0, x1, y1 = [max(0, min(1000, int(v))) for v in raw_bbox]
        return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
    if isinstance(raw_bbox, dict):
        x0 = max(0, min(1000, int(raw_bbox.get("x0", 0))))
        y0 = max(0, min(1000, int(raw_bbox.get("y0", 0))))
        x1 = max(0, min(1000, int(raw_bbox.get("x1", 1000))))
        y1 = max(0, min(1000, int(raw_bbox.get("y1", 1000))))
        return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
    return [0, 0, 1000, 1000]


def _normalize_cells(raw_cells: Any, fallback_tagged_text: str, btype: str) -> list[dict[str, Any]] | None:
    if btype != "table_row":
        return None
    if isinstance(raw_cells, list) and raw_cells:
        out: list[dict[str, Any]] = []
        for cell in raw_cells:
            if isinstance(cell, dict):
                ctagged, cplain, _ = parse_tagged_text(strip_scanline_markers(str(cell.get("text") or "")))
                out.append(
                    {
                        "text": ctagged.strip(),
                        "plain_text": cplain.strip(),
                        "colspan": max(1, int(cell.get("colspan") or 1)),
                        "rowspan": max(1, int(cell.get("rowspan") or 1)),
                    }
                )
            else:
                ctagged, cplain, _ = parse_tagged_text(str(cell))
                out.append({"text": ctagged.strip(), "plain_text": cplain.strip(), "colspan": 1, "rowspan": 1})
        return out

    # Fallback for pipe-separated rows (e.g. legacy run imports)
    parts = (
        [seg.strip() for seg in fallback_tagged_text.split("|")]
        if "|" in fallback_tagged_text
        else [fallback_tagged_text.strip()]
    )
    result: list[dict[str, Any]] = []
    for seg in parts:
        ctagged, cplain, _ = parse_tagged_text(seg)
        result.append({"text": ctagged, "plain_text": cplain, "colspan": 1, "rowspan": 1})
    return result

"""Apparatus parity, multi-column reading order, fail-closed page audit, and Two-Tier Edition Gate."""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field
from typing import Any

from akshara.core.tags import extract_inline_markers
from akshara.ir.apparatus_order import (
    FOOTNOTE_CALLOUT_CARRIERS as FOOTNOTE_CALLOUT_CARRIERS,
)
from akshara.ir.apparatus_order import (
    VALID_SYMBOL_MARKERS as VALID_SYMBOL_MARKERS,
)
from akshara.ir.apparatus_order import (
    is_unnumbered_bibliographic_note as is_unnumbered_bibliographic_note,
)
from akshara.ir.apparatus_order import (
    order_two_column_page_footnotes as order_two_column_page_footnotes,
)
from akshara.ir.block_upgrades import split_note_label_markers, upgrade_colonial_table_blocks
from akshara.ir.ledger_hashes import (
    compute_page_text_sha256,
    is_human_verified_record,
    is_reread_record,
    is_two_person_verified_record,
)
from akshara.ir.line_wraps import resolve_book_line_wraps
from akshara.ir.table_grid import detect_horizontal_spread_page_pairs
from akshara.ir.types import ReviewItem
from akshara.ir.wire_text import CONTROL_CHARS_WARNING

_CLEAN_ALPHA_WORD_RE = re.compile(
    r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF\u0370-\u03FF\u0600-\u06FF\u0900-\u0DFF\U00011600-\U0001165F]{3,}"
)
_ALPHA_CALLOUT_RE = re.compile(r"(?:\(\s*<i>\s*([a-z])\s*</i>\s*\)|<i>\s*\(\s*([a-z])\s*\)\s*</i>|\(\s*([a-z])\s*\))")
_LEADING_MARGIN_CLAUSE_RE = re.compile(r"^\s*<sup>\s*(\d{1,2})\s*</sup>\s+[A-Z]")
_LEADING_SUP_RE = re.compile(r"^\s*<sup>[^<]*</sup>")
_BIBLIO_NOTE_PREFIX_RE = re.compile(r"^\s*notes?\b\s*[.:—–\-]", re.IGNORECASE)
_SECTION_UNIT_HEAD_RE = re.compile(
    r"^\s*(chapter|chap\.?|lecture|part|book|section)\s+([ivxlcdm]+|\d+)\b",
    re.IGNORECASE,
)
_ENDNOTE_TARGET_HEAD_RE = re.compile(
    r"^\s*(?:supplementary\s+)?notes?\s+(?:to|on)\s+(chapter|chap\.?|lecture|part|book|section)\s+([ivxlcdm]+|\d+)\b",
    re.IGNORECASE,
)
_APPENDIX_HEAD_RE = re.compile(r"^\s*appendix(?:\s+([a-z0-9ivxlcdm]+))?\b", re.IGNORECASE)
_BACKMATTER_BOUNDARY_HEAD_RE = re.compile(
    r"^\s*(?:appendix|appendices|endnotes?|supplementary\s+notes|bibliography|index)\b",
    re.IGNORECASE,
)
_ENDNOTE_LEAD_SUP_RE = re.compile(r"^\s*<sup>\s*(\d{1,3})\s*</sup>(?:\s|$|[.,:;—–\-)]|<)")
_ENDNOTE_TARGET_TYPES = frozenset({"body", "heading", "list_item", "blockquote", "imprint"})
_ROMAN_VALS = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}
_PROSE_OR_TABLE_TYPES = frozenset(
    {"body", "footnote", "table_row", "list_item", "toc_entry", "index_entry", "verse", "blockquote"}
)
_SCANNER_BOILERPLATE_MARKERS = (
    "digital copy of a book",
    "google book search",
    "books.google.com",
    "usage guidelines",
    "digitized by",
    "internet archive",
    "library",
)


@dataclass(slots=True)
class _UnitApparatusScan:
    prose_callouts: list[str] = field(default_factory=list)
    table_callouts: list[str] = field(default_factory=list)
    callout_carrier_by_marker: dict[str, str] = field(default_factory=dict)
    labelled_footnotes: list[dict[str, Any]] = field(default_factory=list)
    orphan_footnotes: list[dict[str, Any]] = field(default_factory=list)
    biblio_candidates: list[dict[str, Any]] = field(default_factory=list)
    verso_has_biblio_note: bool = False


def _count_clean_alpha_chars(text: str) -> int:
    if not text:
        return 0
    return sum(len(m) for m in _CLEAN_ALPHA_WORD_RE.findall(text))


def _is_pure_scanner_boilerplate(p_blks: list[dict[str, Any]], has_prose_or_table: bool) -> bool:
    if not p_blks or has_prose_or_table:
        return False
    if not all(b.get("type") in {"scanner_residue", "noise"} for b in p_blks):
        return False
    lowered = " ".join(str(b.get("plain_text") or "") for b in p_blks).lower()
    return any(m in lowered for m in _SCANNER_BOILERPLATE_MARKERS)


def _check_witness_coverage(
    pnum: int,
    p_blks: list[dict[str, Any]],
    witness_alpha: int,
    has_illus: bool,
) -> ReviewItem | None:
    ext_parts: list[str] = []
    for b in p_blks:
        if b.get("type") in {"scanner_residue", "noise"}:
            continue
        ext_parts.append(str(b.get("plain_text") or ""))
        for cell in b.get("cells") or []:
            ext_parts.append(str(cell.get("plain_text") or cell.get("text") or ""))
    ext_alpha = _count_clean_alpha_chars(" ".join(ext_parts))
    min_ratio = 0.45 if has_illus else 0.58
    if ext_alpha >= int(witness_alpha * min_ratio):
        return None
    anchor_id = str(p_blks[-1]["block_id"]) if p_blks else None
    return ReviewItem(
        page_number=pnum,
        severity="review",
        category="suspected_text_omission",
        message=(
            f"Page {pnum} extracted {ext_alpha} alphabetic chars vs. {witness_alpha} "
            f"in the embedded OCR witness ({round(ext_alpha * 100.0 / max(1, witness_alpha))}%)."
        ),
        expected_action="Compare page transcription against scan to ensure no paragraph or column was dropped.",
        validator="witness_coverage",
        block_id=anchor_id,
    )


def _audit_page_integrity(page: dict[str, Any], p_blks: list[dict[str, Any]]) -> list[ReviewItem]:
    pnum = int(page["page_number"])
    status = page.get("status")
    if status == "fail_closed":
        reason = (page.get("provenance") or {}).get("reason", "extraction failed")
        return [
            ReviewItem(
                page_number=pnum,
                severity="critical",
                category="fail_closed_page",
                message=f"Page {pnum} failed closed ({reason}) and has no verified transcription.",
                expected_action="Re-extract page or supply manual transcription correction before publication.",
                validator="page_integrity",
            )
        ]
    if status != "extracted":
        return []

    out: list[ReviewItem] = []
    prov = page.get("provenance") or {}
    witness_alpha = int(prov.get("witness_alpha_chars") or 0)
    warnings = set(page.get("warning_codes") or [])
    if CONTROL_CHARS_WARNING in warnings:
        out.append(
            ReviewItem(
                page_number=pnum,
                severity="review",
                category=CONTROL_CHARS_WARNING,
                message=f"Page {pnum}: the reader's output held invisible control characters, which were removed.",
                expected_action="Compare the page with the scan in case a letter was lost where they stood.",
                validator="page_integrity",
            )
        )
    has_illus = any(b.get("type") == "illustration" for b in p_blks)
    has_prose_or_table = any(b.get("type") in _PROSE_OR_TABLE_TYPES for b in p_blks)
    is_pure_plate_or_map = has_illus and not has_prose_or_table
    if (
        witness_alpha >= 250
        and "illegible_region" not in warnings
        and not is_pure_plate_or_map
        and not _is_pure_scanner_boilerplate(p_blks, has_prose_or_table)
    ):
        omission = _check_witness_coverage(pnum, p_blks, witness_alpha, has_illus)
        if omission is not None:
            out.append(omission)
    return out


def _check_page_editorial_blocks(pnum: int, p_blocks: list[dict[str, Any]]) -> list[ReviewItem]:
    out: list[ReviewItem] = []
    for blk in p_blocks:
        if blk.get("type") in {"scanner_residue", "noise"}:
            continue
        if blk.get("type") == "heading":
            h_plain = str(blk.get("plain_text") or "").strip()
            if len(h_plain) > 220 and h_plain.count(". ") >= 2:
                out.append(
                    ReviewItem(
                        page_number=pnum,
                        severity="informational",
                        category="overlong_heading",
                        message=(
                            f"Block {blk['block_id']} is classified as a heading ({len(h_plain)} chars) "
                            "but contains multi-sentence body prose; compiler will demote to paragraph."
                        ),
                        expected_action="Confirm whether block is a bold-lead paragraph rather than a display heading.",
                        validator="layout_order",
                        block_id=str(blk["block_id"]),
                    )
                )
        for sp in blk.get("style_spans") or []:
            if sp.get("style") == "unclear":
                out.append(
                    ReviewItem(
                        page_number=pnum,
                        severity="review",
                        category="unclear_ink_span",
                        message=f"Uncertain glyph reading marked <unclear>{sp.get('text')}</unclear>.",
                        expected_action="Check scan crop in Proofing UI and confirm or replace.",
                        validator="unclear_detector",
                        block_id=str(blk["block_id"]),
                    )
                )
    return out


def _collect_unit_note_labels(
    unit_pages: list[int],
    by_page: dict[int, list[dict[str, Any]]],
) -> set[str]:
    labels: set[str] = set()
    for up in unit_pages:
        for blk in by_page.get(up, []):
            if blk.get("type") == "footnote" and blk.get("note_label") is not None:
                raw_nl = str(blk.get("note_label"))
                for m in split_note_label_markers(raw_nl) or (raw_nl,):
                    cleaned_nl = m.strip("().")
                    if cleaned_nl:
                        labels.add(cleaned_nl)
    return labels


def _norm_endnote_unit(unit: str) -> str:
    u = unit.lower().rstrip(".")
    return "chapter" if u in {"chap", "chapter"} else u


def _parse_endnote_ordinal(token: str) -> int | None:
    t = token.strip().lower()
    if not t:
        return None
    if t.isdigit():
        n = int(t)
        return n if 1 <= n <= 500 else None
    total = 0
    prev = 0
    for ch in reversed(t):
        v = _ROMAN_VALS.get(ch)
        if v is None:
            return None
        total = total - v if v < prev else total + v
        prev = v
    return total if 1 <= total <= 500 else None


def _resolve_book_endnote_exemptions(blocks: list[dict[str, Any]]) -> tuple[dict[str, set[str]], set[str]]:
    """Detect D79 chapter-keyed back-of-book endnote sections (`Notes to Chapter I`, etc.).

    Returns `(allowed_endnote_callouts_by_block_id, endnote_target_lead_block_ids)`.
    """
    source_spans: dict[tuple[str, int], list[dict[str, Any]]] = {}
    ambiguous_units: set[tuple[str, int]] = set()
    cur_src_key: tuple[str, int] | None = None

    endnote_groups: list[tuple[tuple[str, int], dict[str, dict[str, Any]]]] = []
    cur_end_key: tuple[str, int] | None = None
    cur_end_targets: dict[str, dict[str, Any]] = {}
    cur_appendix_tag: str = ""
    end_host_appendix: str = ""

    def _flush_endnotes() -> None:
        nonlocal cur_end_key, cur_end_targets
        if cur_end_key is not None and len(cur_end_targets) >= 2 and "1" in cur_end_targets:
            endnote_groups.append((cur_end_key, dict(cur_end_targets)))
        cur_end_key = None
        cur_end_targets = {}

    for blk in blocks:
        btype = str(blk.get("type") or "")
        if btype == "heading":
            plain_h = str(blk.get("plain_text") or "").strip()
            m_app = _APPENDIX_HEAD_RE.match(plain_h)
            if m_app:
                app_tag = (m_app.group(1) or "").strip().lower()
                if cur_end_key is not None and app_tag and end_host_appendix and app_tag != end_host_appendix:
                    _flush_endnotes()
                if app_tag:
                    cur_appendix_tag = app_tag
                cur_src_key = None

            m_end = _ENDNOTE_TARGET_HEAD_RE.match(plain_h)
            if m_end:
                ord_n = _parse_endnote_ordinal(m_end.group(2))
                if ord_n is not None:
                    _flush_endnotes()
                    cur_src_key = None
                    cur_end_key = (_norm_endnote_unit(m_end.group(1)), ord_n)
                    end_host_appendix = cur_appendix_tag
                    continue

            m_src = _SECTION_UNIT_HEAD_RE.match(plain_h)
            if m_src:
                ord_n = _parse_endnote_ordinal(m_src.group(2))
                if ord_n is not None:
                    _flush_endnotes()
                    key = (_norm_endnote_unit(m_src.group(1)), ord_n)
                    if key in source_spans and cur_src_key != key:
                        ambiguous_units.add(key)
                    source_spans.setdefault(key, [])
                    cur_src_key = key
                    continue

            if not m_app and _BACKMATTER_BOUNDARY_HEAD_RE.match(plain_h):
                _flush_endnotes()
                cur_src_key = None

        if cur_end_key is not None and btype in _ENDNOTE_TARGET_TYPES:
            m_lead = _ENDNOTE_LEAD_SUP_RE.match(str(blk.get("tagged_text") or ""))
            if m_lead:
                lbl = str(int(m_lead.group(1)))
                cur_end_targets.setdefault(lbl, blk)
        elif cur_src_key is not None and btype in FOOTNOTE_CALLOUT_CARRIERS:
            source_spans[cur_src_key].append(blk)

    _flush_endnotes()
    if not endnote_groups:
        return {}, set()

    allowed_by_block: dict[str, set[str]] = {}
    target_lead_blocks: set[str] = set()
    for key, targets in endnote_groups:
        if key in ambiguous_units or key not in source_spans:
            continue
        src_blks = source_spans[key]
        present_nums = {
            str(int(m))
            for sb in src_blks
            for m in extract_inline_markers(str(sb.get("tagged_text") or ""))
            if m.isdigit() and len(m) <= 3
        }
        overlap = present_nums & set(targets.keys())
        if len(overlap) < 2 or len(overlap) < len(targets) * 0.5:
            continue
        target_set = set(targets.keys())
        for sb in src_blks:
            allowed_by_block[str(sb["block_id"])] = target_set
        for tb in targets.values():
            target_lead_blocks.add(str(tb["block_id"]))
    return allowed_by_block, target_lead_blocks


def _collect_carrier_callouts(
    blk: dict[str, Any],
    unit_note_labels: set[str],
    scan: _UnitApparatusScan,
    *,
    allowed_endnote_callouts_by_block: dict[str, set[str]] | None = None,
    endnote_target_lead_blocks: set[str] | None = None,
) -> None:
    btype = blk.get("type")
    bid = str(blk["block_id"])
    blk_tt = str(blk.get("tagged_text") or "")
    if endnote_target_lead_blocks and bid in endnote_target_lead_blocks:
        blk_tt = _LEADING_SUP_RE.sub("", blk_tt, count=1)
    skip_leading_clause: str | None = None
    if btype == "margin_note":
        m_lead = _LEADING_MARGIN_CLAUSE_RE.match(blk_tt)
        if m_lead and m_lead.group(1) not in unit_note_labels:
            skip_leading_clause = m_lead.group(1)
    endnote_targets = (allowed_endnote_callouts_by_block or {}).get(bid)
    for marker in extract_inline_markers(blk_tt):
        if skip_leading_clause is not None and marker == skip_leading_clause:
            skip_leading_clause = None
            continue
        if _looks_like_note_marker(marker):
            if (
                endnote_targets
                and marker.isdigit()
                and marker not in unit_note_labels
                and str(int(marker)) in endnote_targets
            ):
                continue
            scan.callout_carrier_by_marker.setdefault(marker, bid)
            if btype == "table_row":
                scan.table_callouts.append(marker)
            else:
                scan.prose_callouts.append(marker)


def _classify_footnote_block(
    blk: dict[str, Any],
    up: int,
    unit_pages: list[int],
    unit_note_labels: set[str],
    prev_non_trivial_type: str | None,
    prev_was_footnote: bool,
    scan: _UnitApparatusScan,
) -> None:
    # A symbol printed inside a note that labels another note on the page is a sub-note callout
    # (D71; pp. 114-115, 153). Raised digits and letters are not.
    own_tt = _LEADING_SUP_RE.sub("", str(blk.get("tagged_text") or ""))
    own_labels = {m.strip("().") for m in split_note_label_markers(str(blk.get("note_label") or ""))}
    for marker in extract_inline_markers(own_tt):
        if marker in VALID_SYMBOL_MARKERS and marker in unit_note_labels and marker not in own_labels:
            scan.callout_carrier_by_marker.setdefault(marker, str(blk["block_id"]))
            scan.prose_callouts.append(marker)
    plain = str(blk.get("plain_text") or "").strip()
    nlabel = blk.get("note_label")
    if blk.get("continues_from_prev") and nlabel is None:
        return
    # Gutter-split continuation of verso `Note.—` misread with leading `*;`
    if (
        len(unit_pages) == 2
        and up == unit_pages[1]
        and scan.verso_has_biblio_note
        and nlabel == "*"
        and plain.startswith("*;")
    ):
        return
    if nlabel is not None:
        scan.labelled_footnotes.append(blk)
    elif is_unnumbered_bibliographic_note(plain, prev_non_trivial_type):
        if up == unit_pages[0]:
            scan.verso_has_biblio_note = True
        scan.biblio_candidates.append(blk)
    elif not prev_was_footnote:
        scan.orphan_footnotes.append(blk)


def _scan_unit_apparatus(
    unit_pages: list[int],
    by_page: dict[int, list[dict[str, Any]]],
    unit_note_labels: set[str],
    *,
    allowed_endnote_callouts_by_block: dict[str, set[str]] | None = None,
    endnote_target_lead_blocks: set[str] | None = None,
) -> _UnitApparatusScan:
    scan = _UnitApparatusScan()
    for up in unit_pages:
        up_blocks = order_two_column_page_footnotes(by_page.get(up, []))
        prev_non_trivial_type: str | None = None
        prev_was_footnote = False
        for blk in up_blocks:
            btype = blk.get("type")
            if btype in FOOTNOTE_CALLOUT_CARRIERS:
                _collect_carrier_callouts(
                    blk,
                    unit_note_labels,
                    scan,
                    allowed_endnote_callouts_by_block=allowed_endnote_callouts_by_block,
                    endnote_target_lead_blocks=endnote_target_lead_blocks,
                )
            if btype == "footnote":
                _classify_footnote_block(
                    blk,
                    up,
                    unit_pages,
                    unit_note_labels,
                    prev_non_trivial_type,
                    prev_was_footnote,
                    scan,
                )
                prev_was_footnote = True
            elif btype not in {"running_header", "folio", "scanner_residue", "noise"}:
                prev_non_trivial_type = str(btype)
                if btype != "table_row":
                    prev_was_footnote = False
    return scan


def _collect_inline_alpha_callouts(
    unit_pages: list[int],
    by_page: dict[int, list[dict[str, Any]]],
    alpha_note_set: set[str],
    scan: _UnitApparatusScan,
) -> None:
    # Recognize inline baseline `(<i>a</i>)` / `<i>(a)</i>` in any carrier and plain `(a)` in tables/captions
    for up in unit_pages:
        for blk in by_page.get(up, []):
            btype = blk.get("type")
            if btype not in FOOTNOTE_CALLOUT_CARRIERS:
                continue
            tt = str(blk.get("tagged_text") or "")
            if "(" not in tt:
                continue
            for cm in _ALPHA_CALLOUT_RE.finditer(tt):
                letter = (cm.group(1) or cm.group(2) or cm.group(3) or "").strip()
                if letter.lower() not in alpha_note_set:
                    continue
                is_italic = bool(cm.group(1) or cm.group(2))
                if not is_italic and btype not in {"table_row", "table_caption", "caption"}:
                    continue
                if not is_italic and letter in scan.prose_callouts + scan.table_callouts:
                    continue
                scan.callout_carrier_by_marker.setdefault(letter, str(blk["block_id"]))
                if btype == "table_row":
                    scan.table_callouts.append(letter)
                else:
                    scan.prose_callouts.append(letter)


def _resolve_mismatch_anchor(
    unit_pages: list[int],
    extra_notes: list[str],
    missing_notes: list[str],
    scan: _UnitApparatusScan,
) -> tuple[int, str | None]:
    rep_page = unit_pages[0]
    if extra_notes:
        target_lbl = extra_notes[0]
        for fn_blk in scan.labelled_footnotes:
            fn_markers = split_note_label_markers(str(fn_blk.get("note_label"))) or (str(fn_blk.get("note_label")),)
            if target_lbl in fn_markers:
                return int(fn_blk["page_number"]), str(fn_blk["block_id"])
        return rep_page, None
    if missing_notes:
        return rep_page, scan.callout_carrier_by_marker.get(missing_notes[0])
    if scan.labelled_footnotes:
        last_fn = scan.labelled_footnotes[-1]
        return int(last_fn["page_number"]), str(last_fn["block_id"])
    if scan.callout_carrier_by_marker:
        return rep_page, next(iter(scan.callout_carrier_by_marker.values()))
    return rep_page, None


def _check_unit_apparatus_parity(
    unit_pages: list[int],
    by_page: dict[int, list[dict[str, Any]]],
    *,
    allowed_endnote_callouts_by_block: dict[str, set[str]] | None = None,
    endnote_target_lead_blocks: set[str] | None = None,
) -> list[ReviewItem]:
    unit_note_labels = _collect_unit_note_labels(unit_pages, by_page)
    scan = _scan_unit_apparatus(
        unit_pages,
        by_page,
        unit_note_labels,
        allowed_endnote_callouts_by_block=allowed_endnote_callouts_by_block,
        endnote_target_lead_blocks=endnote_target_lead_blocks,
    )
    note_labels = [
        m.strip("().")
        for n in scan.labelled_footnotes
        for m in (split_note_label_markers(str(n.get("note_label"))) or (str(n.get("note_label")),))
        if m.strip("().")
    ]
    alpha_note_set = {lbl.lower() for lbl in note_labels if len(lbl) == 1 and lbl.isalpha()}
    if alpha_note_set:
        _collect_inline_alpha_callouts(unit_pages, by_page, alpha_note_set, scan)

    # A single raised letter is a callout only where the page labels notes with letters; otherwise it is an
    # abbreviation or ordinal printed raised (`Vāᵒ` for Vāsishṭhīputra, `2ᵈ`).
    if not any(lbl.isalpha() for lbl in note_labels):
        scan.prose_callouts = [c for c in scan.prose_callouts if not c.isalpha()]
        scan.table_callouts = [c for c in scan.table_callouts if not c.isalpha()]
    all_callouts = scan.prose_callouts + scan.table_callouts
    distinct_callouts = list(dict.fromkeys(all_callouts))
    distinct_note_labels = list(dict.fromkeys(note_labels))

    # 1-to-1 single unclaimed inline callout + single unlabelled footnote on the same page
    # (including short citation notes like `Report, p. 330.` whose superscript `1` was dropped by OCR)
    unclaimed_callouts = [c for c in distinct_callouts if c not in distinct_note_labels]
    orphan_footnotes = list(scan.orphan_footnotes)
    if len(unclaimed_callouts) == 1 and len(orphan_footnotes) == 1:
        distinct_note_labels.append(unclaimed_callouts[0])
        note_labels.append(unclaimed_callouts[0])
        orphan_footnotes = []
    elif len(unclaimed_callouts) == 1 and not orphan_footnotes and len(scan.biblio_candidates) == 1:
        plain_b = str(scan.biblio_candidates[0].get("plain_text") or "").strip()
        if not _BIBLIO_NOTE_PREFIX_RE.match(plain_b):
            distinct_note_labels.append(unclaimed_callouts[0])
            note_labels.append(unclaimed_callouts[0])

    out: list[ReviewItem] = [
        ReviewItem(
            page_number=int(orphan["page_number"]),
            severity="review",
            category="unlabelled_footnote",
            message="Footnote has no note_label and is not marked continues_from_prev.",
            expected_action="Check whether this note continues from the previous page or missed its symbol.",
            validator="apparatus_parity",
            block_id=str(orphan["block_id"]),
        )
        for orphan in orphan_footnotes
    ]

    # Many-to-one table callouts (`*` repeated across several cells) satisfy a single `*` table footnote;
    # prose callouts require exact count parity unless explained by distinct symbol sets.
    missing_notes = [c for c in distinct_callouts if c not in distinct_note_labels]
    extra_notes = [nl for nl in distinct_note_labels if nl not in distinct_callouts]
    prose_count_mismatch = (
        not scan.table_callouts
        and len(scan.prose_callouts) != len(note_labels)
        and not (len(scan.prose_callouts) > len(note_labels) and set(distinct_callouts) == set(distinct_note_labels))
        and bool(scan.prose_callouts or note_labels)
    )
    if missing_notes or extra_notes or prose_count_mismatch:
        rep_page, mismatch_block_id = _resolve_mismatch_anchor(unit_pages, extra_notes, missing_notes, scan)
        out.append(
            ReviewItem(
                page_number=rep_page,
                severity="review",
                category="footnote_marker_mismatch",
                message=(
                    f"Page {rep_page} has inline note callout(s) {all_callouts} vs. labelled footnote(s) {note_labels}."
                ),
                expected_action="Verify inline superscript marker and footnote label on the page scan.",
                validator="apparatus_parity",
                block_id=mismatch_block_id,
            )
        )
    return out


def validate_apparatus_and_integrity(
    pages: list[dict[str, Any]],
    blocks: list[dict[str, Any]],
) -> list[ReviewItem]:
    items: list[ReviewItem] = []

    upgraded_blocks = upgrade_colonial_table_blocks(blocks)
    allowed_endnote_callouts, endnote_target_blocks = _resolve_book_endnote_exemptions(upgraded_blocks)
    spread_pairs = detect_horizontal_spread_page_pairs(upgraded_blocks)
    spread_partner: dict[int, tuple[int, int]] = {}
    for p_l, p_r in spread_pairs:
        spread_partner[p_l] = (p_l, p_r)
        spread_partner[p_r] = (p_l, p_r)

    by_page: dict[int, list[dict[str, Any]]] = {}
    for blk in upgraded_blocks:
        by_page.setdefault(int(blk["page_number"]), []).append(blk)

    for page in pages:
        items.extend(_audit_page_integrity(page, by_page.get(int(page["page_number"]), [])))

    handled_spreads: set[tuple[int, int]] = set()
    for pnum, p_blocks in sorted(by_page.items()):
        items.extend(_check_page_editorial_blocks(pnum, p_blocks))
        if _has_column_zigzag(p_blocks):
            items.append(
                ReviewItem(
                    page_number=pnum,
                    severity="review",
                    category="column_reading_order_zigzag",
                    message=f"Page {pnum} body blocks alternate left-right-left horizontally across columns.",
                    expected_action="Verify column reading order on scan.",
                    validator="layout_order",
                )
            )
        if pnum in spread_partner:
            sp_pair = spread_partner[pnum]
            if sp_pair in handled_spreads:
                continue
            handled_spreads.add(sp_pair)
            unit_pages = [sp_pair[0], sp_pair[1]]
        else:
            unit_pages = [pnum]
        items.extend(
            _check_unit_apparatus_parity(
                unit_pages,
                by_page,
                allowed_endnote_callouts_by_block=allowed_endnote_callouts,
                endnote_target_lead_blocks=endnote_target_blocks,
            )
        )

    return items


def evaluate_edition_readiness(
    pages: list[dict[str, Any]],
    items: list[ReviewItem],
    *,
    blocks: list[dict[str, Any]] | None = None,
    proof_ledger: dict[str, Any] | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Determine eligibility across the 4-tier provenance hierarchy:
    `blocked` < `community` < `machine_checked` (no open validator hotspots) < `source_certified`.

    A page counts as re-read only with recorded evidence (`is_reread_record`): a person's sign-off
    traced to a proposal file, or a `verify-hotspots` result for the same run. Reviewer handles must
    never be generic. Under `D37`, one named human verification achieves `verified` (`source_certified`
    when all pages pass); an optional second distinct reviewer is tracked separately in `two_person_verified_page_count`.
    """
    critical_count = sum(1 for it in items if it.severity == "critical")
    review_count = sum(1 for it in items if it.severity == "review")
    extracted_pages = [p for p in pages if p.get("status") == "extracted"]

    blocks_by_page: dict[int, list[dict[str, Any]]] = {}
    if blocks is not None:
        for blk in blocks:
            blocks_by_page.setdefault(int(blk["page_number"]), []).append(blk)

    def _human_text_is_current(pnum: int, rec: dict[str, Any]) -> bool:
        if blocks is None:
            return True
        rec_sha = str(rec.get("page_text_sha256") or "").strip()
        if not rec_sha:
            return False
        p_blks = blocks_by_page.get(pnum, [])
        if rec_sha == compute_page_text_sha256(p_blks):
            return True
        norm_p_blks, _ = resolve_book_line_wraps(upgrade_colonial_table_blocks(p_blks))
        return rec_sha == compute_page_text_sha256(norm_p_blks)

    human_verified_pages = 0
    two_person_verified_pages = 0
    reread_pages = 0
    machine_reread_pages = 0
    p1_proofed_pages = 0
    stale_proof_pages = 0
    unevidenced_stamps = 0
    reread_page_nums: list[int] = []
    human_verified_page_nums: list[int] = []
    ledger_pages = (proof_ledger or {}).get("pages") or {}
    for p in extracted_pages:
        pnum = int(p["page_number"])
        rec = ledger_pages.get(str(pnum))
        if not rec:
            continue
        if rec.get("signoff_method") == "legacy_unevidenced":
            unevidenced_stamps += 1
            continue
        if not is_reread_record(rec):
            continue
        if rec.get("source_page_sha256") != p.get("source_page_sha256"):
            stale_proof_pages += 1
            continue
        if rec.get("signoff_method") == "machine_reread":
            if not is_reread_record(rec, run_id=run_id) or not _human_text_is_current(pnum, rec):
                stale_proof_pages += 1
                continue
            machine_reread_pages += 1
        elif not _human_text_is_current(pnum, rec):
            # A person signed off different text; their sign-off no longer covers this page.
            stale_proof_pages += 1
            continue
        elif is_human_verified_record(rec):
            human_verified_pages += 1
            human_verified_page_nums.append(pnum)
            if is_two_person_verified_record(rec):
                two_person_verified_pages += 1
        else:
            p1_proofed_pages += 1
        reread_pages += 1
        reread_page_nums.append(pnum)

    community_ready = critical_count == 0 and len(pages) > 0
    certified_ready = (
        community_ready
        and review_count == 0
        and len(extracted_pages) > 0
        and human_verified_pages == len(extracted_pages)
    )
    # "Machine-checked" claims only what machines did: no blockers and no open validator hotspots.
    # How many pages were actually re-read is stated separately, in `provenance_statement`.
    machine_checked_ready = not certified_ready and community_ready and review_count == 0 and len(extracted_pages) > 0
    tier = (
        "source_certified"
        if certified_ready
        else ("machine_checked" if machine_checked_ready else ("community" if community_ready else "blocked"))
    )
    readiness = {
        "eligible_tier": tier,
        "community_edition_ready": community_ready,
        "machine_checked_ready": machine_checked_ready,
        "source_certified_ready": certified_ready,
        "critical_blockers": critical_count,
        "open_hotspots": review_count,
        "extracted_page_count": len(extracted_pages),
        "p1_proofed_page_count": p1_proofed_pages,
        "reread_page_count": reread_pages,
        "machine_reread_page_count": machine_reread_pages,
        "human_verified_page_count": human_verified_pages,
        "two_person_verified_page_count": two_person_verified_pages,
        "unevidenced_stamp_count": unevidenced_stamps,
        "reread_pages": sorted(reread_page_nums),
        "human_verified_pages": sorted(human_verified_page_nums),
        "stale_proof_page_count": stale_proof_pages,
    }
    readiness["provenance_statement"] = describe_provenance(readiness)
    return readiness


def describe_provenance(readiness: dict[str, Any]) -> str:
    """One plain sentence telling readers what checking actually happened. Used by every renderer."""
    tier = str(readiness.get("eligible_tier") or "community")
    total = int(readiness.get("extracted_page_count") or 0)
    reread = int(readiness.get("reread_page_count") or 0)
    human = int(readiness.get("human_verified_page_count") or 0)
    p1 = int(readiness.get("p1_proofed_page_count") or 0)
    hotspots = int(readiness.get("open_hotspots") or 0)
    blockers = int(readiness.get("critical_blockers") or 0)
    if tier == "source_certified":
        lead = "Source-certified edition"
    elif tier == "machine_checked":
        lead = "Machine-checked"
    elif tier == "blocked":
        lead = f"Incomplete draft ({blockers} critical blocker{'s' if blockers != 1 else ''})"
    else:
        lead = (
            f"Automated reading ({hotspots} open review item{'s' if hotspots != 1 else ''})"
            if hotspots
            else "Automated reading"
        )
    two_person = int(readiness.get("two_person_verified_page_count") or 0)
    if human:
        people = f"{human} of {total} pages verified by a person"
        if two_person > 0:
            people += f" ({two_person} independently by two people)"
    else:
        people = "no pages yet checked by a person"
    if p1:
        people += f", {p1} awaiting a second person"
    return f"{lead}; {reread} of {total} pages had flagged passages re-read against the scan; {people}."


def _looks_like_note_marker(marker: str) -> bool:
    if marker in VALID_SYMBOL_MARKERS:
        return True
    if marker.isdigit() and len(marker) <= 3:
        return True
    return bool(len(marker) == 1 and marker.isalpha())


def _has_column_zigzag(p_blocks: list[dict[str, Any]]) -> bool:
    body = [b for b in p_blocks if b.get("type") == "body" and b.get("bbox") != [0, 0, 1000, 1000]]
    if len(body) < 4:
        return False
    sides: list[str] = []
    for b in body:
        x0, _, x1, _ = b["bbox"]
        if x1 <= 520:
            sides.append("L")
        elif x0 >= 480:
            sides.append("R")
    transitions = sum(1 for a, b in itertools.pairwise(sides) if a != b)
    return transitions >= 3

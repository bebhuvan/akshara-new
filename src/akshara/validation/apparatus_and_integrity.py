"""Apparatus parity, multi-column reading order, fail-closed page audit, and Two-Tier Edition Gate."""

from __future__ import annotations

import re
from typing import Any

from akshara.extraction.wire_text import CONTROL_CHARS_WARNING
from akshara.core.tags import extract_inline_markers
from akshara.extraction.normalize import split_note_label_markers, upgrade_colonial_table_blocks
from akshara.validation import ReviewItem
from akshara.validation.tables import detect_horizontal_spread_page_pairs

# Every block type whose callouts the compiler links to a footnote (margin notes since 2026-11-15; epigraphs included per book_ast).
FOOTNOTE_CALLOUT_CARRIERS = frozenset(
    {
        "body",
        "heading",
        "blockquote",
        "epigraph",
        "verse",
        "table_row",
        "caption",
        "illustration",
        "list_item",
        "toc_entry",
        "table_caption",
        "margin_note",
    }
)
VALID_SYMBOL_MARKERS = frozenset({"*", "**", "†", "††", "‡", "§", "‖", "¶"})

_BIBLIO_OR_TABLE_NOTE_RE = re.compile(
    r"^\s*(?:notes?\b\s*[.:—–\-]|n\.?\s*b\.?\b|vide\b|"
    r"(?:compiled|extracted|taken|adapted|abridged|derived)\s+from\b|"
    r"see\s+(?!(?:also|ante|post|above|below|infra|supra)\b)(?-i:[A-Z])|cf\.\b|"
    r"(?:report|return|resolution|minutes?|proceedings|despatch)\b[^.]{0,90}\bp{1,2}\.\s*\d+)",
    re.IGNORECASE,
)
_MS_ABBREV_KEY_RE = re.compile(
    r"^\s*[A-Z]{1,4}\.?\s+means\b.*\b(?:MS\.|MSS\.|ed\.|litho\.)",
)
_FN_SYMBOL_ORDER = ("*", "†", "‡", "§", "‖", "¶")


def is_unnumbered_bibliographic_note(plain_text: str, prev_block_type: str | None = None) -> bool:
    """Return True when an unlabelled footnote block is a standalone table `Note.—`, manuscript key, or citation."""
    txt = plain_text.strip()
    if not txt:
        return False
    if _BIBLIO_OR_TABLE_NOTE_RE.match(txt):
        return True
    if prev_block_type == "toc_entry":
        return True
    if _MS_ABBREV_KEY_RE.search(txt):
        return True
    if prev_block_type == "table_row" and re.search(
        r"\b(?:vol\.|pp?\.\s*\d+|appendix\s+[ivxlcdm]+)\b", txt, re.IGNORECASE
    ):
        return True
    return False


def _fn_label_rank(raw_label: Any) -> tuple[int, int] | None:
    if raw_label is None:
        return None
    s = str(raw_label).strip().strip("()[]").rstrip(".")
    if not s:
        return None
    if s.isdigit():
        return (1, int(s))
    if len(s) == 1 and s.isalpha():
        return (2, ord(s.lower()))
    if s in _FN_SYMBOL_ORDER:
        return (3, _FN_SYMBOL_ORDER.index(s))
    return None


def _fn_ranks_monotonic(fns: list[dict[str, Any]]) -> bool:
    ranks = [r for r in (_fn_label_rank(f.get("note_label")) for f in fns) if r is not None]
    for a, b in zip(ranks, ranks[1:]):
        if a[0] == b[0] and a[1] > b[1]:
            return False
    return True


def order_two_column_page_footnotes(page_blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Reorder footnote blocks on a page from horizontal Y-zigzag into column-major `(Left, Right)` order
    when all footnotes partition cleanly across a physical vertical gutter (`>= 16` norm units) and
    column-major ordering preserves monotonic footnote numbering; also restore ascending printed numerical
    order for row-major multi-column numbered footnote grids (e.g. `1|2, 3|4, 5|6` emitted column-major).
    """
    fn_indices = [idx for idx, b in enumerate(page_blocks) if b.get("type") == "footnote"]
    if len(fn_indices) < 2:
        return page_blocks
    fns = [page_blocks[idx] for idx in fn_indices]

    # Row-major numbered footnote grids (2-col / 3-col) occasionally get emitted column-major (`1,3,5,2,4,6`).
    # When all non-continuation footnotes on the page form a contiguous unique integer range `k..k+n-1`
    # (no unlabelled same-page continuations interleaved), restore ascending printed numerical order.
    lead_cont_n = 0
    while (
        lead_cont_n < len(fns)
        and fns[lead_cont_n].get("note_label") is None
        and (lead_cont_n == 0 or fns[lead_cont_n].get("continues_from_prev"))
    ):
        lead_cont_n += 1
    numbered_tail = fns[lead_cont_n:]
    tail_lbls = [str(f.get("note_label") or "").strip().strip("()[]").rstrip(".") for f in numbered_tail]
    if len(tail_lbls) >= 4 and all(lbl.isdigit() for lbl in tail_lbls):
        tail_nums = [int(lbl) for lbl in tail_lbls]
        expected_seq = list(range(min(tail_nums), min(tail_nums) + len(tail_nums)))
        if sorted(tail_nums) == expected_seq and tail_nums != expected_seq:
            reordered = fns[:lead_cont_n] + [
                f
                for _, f in sorted(
                    zip(tail_nums, numbered_tail, strict=True),
                    key=lambda pair: pair[0],
                )
            ]
            out = list(page_blocks)
            for slot_idx, fn_blk in zip(fn_indices, reordered):
                out[slot_idx] = fn_blk
            return out

    if any(not isinstance(f.get("bbox"), list) or len(f["bbox"]) != 4 or f["bbox"] == [0, 0, 1000, 1000] for f in fns):
        return page_blocks

    best_gutter: int | None = None
    for g in range(370, 615, 5):
        left = [f for f in fns if int(f["bbox"][2]) <= g + 8]
        right = [f for f in fns if int(f["bbox"][0]) >= g - 8]
        if left and right and len(left) + len(right) == len(fns):
            gap = min(int(f["bbox"][0]) for f in right) - max(int(f["bbox"][2]) for f in left)
            if gap >= 16:
                best_gutter = g
                break
    if best_gutter is None:
        return page_blocks

    cols = ["L" if int(f["bbox"][2]) <= best_gutter + 8 else "R" for f in fns]
    if "RL" not in "".join(cols):
        return page_blocks

    col_major = sorted(
        fns,
        key=lambda f: (0 if int(f["bbox"][2]) <= best_gutter + 8 else 1, int(f["bbox"][1]), int(f["bbox"][0])),
    )
    if not _fn_ranks_monotonic(col_major):
        return page_blocks

    last_left_idx = max(i for i, c in enumerate(cols) if c == "L")
    has_unlbl_r_before_l = any(cols[i] == "R" and fns[i].get("note_label") is None for i in range(last_left_idx))
    labels_repaired = not _fn_ranks_monotonic(fns) and _fn_ranks_monotonic(col_major)
    if not (has_unlbl_r_before_l or labels_repaired):
        return page_blocks

    out = list(page_blocks)
    for slot_idx, fn_blk in zip(fn_indices, col_major):
        out[slot_idx] = fn_blk
    return out


_CLEAN_ALPHA_WORD_RE = re.compile(
    r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF\u0370-\u03FF\u0600-\u06FF\u0900-\u0DFF\U00011600-\U0001165F]{3,}"
)


def _count_clean_alpha_chars(text: str) -> int:
    if not text:
        return 0
    return sum(len(m) for m in _CLEAN_ALPHA_WORD_RE.findall(text))


def validate_apparatus_and_integrity(
    pages: list[dict[str, Any]],
    blocks: list[dict[str, Any]],
) -> list[ReviewItem]:
    items: list[ReviewItem] = []

    upgraded_blocks = upgrade_colonial_table_blocks(blocks)
    spread_pairs = detect_horizontal_spread_page_pairs(upgraded_blocks)
    spread_partner: dict[int, tuple[int, int]] = {}
    for p_l, p_r in spread_pairs:
        spread_partner[p_l] = (p_l, p_r)
        spread_partner[p_r] = (p_l, p_r)

    by_page: dict[int, list[dict[str, Any]]] = {}
    for blk in upgraded_blocks:
        by_page.setdefault(int(blk["page_number"]), []).append(blk)

    # 1. Fail-closed page audit + $0 Secondary OCR Witness partial-omission check
    for page in pages:
        pnum = int(page["page_number"])
        if page.get("status") == "fail_closed":
            reason = (page.get("provenance") or {}).get("reason", "extraction failed")
            items.append(
                ReviewItem(
                    page_number=pnum,
                    severity="critical",
                    category="fail_closed_page",
                    message=f"Page {pnum} failed closed ({reason}) and has no verified transcription.",
                    expected_action="Re-extract page or supply manual transcription correction before publication.",
                    validator="page_integrity",
                )
            )
            continue

        if page.get("status") == "extracted":
            prov = page.get("provenance") or {}
            witness_alpha = int(prov.get("witness_alpha_chars") or 0)
            warnings = set(page.get("warning_codes") or [])
            p_blks = by_page.get(pnum, [])
            if CONTROL_CHARS_WARNING in warnings:
                items.append(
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
            has_prose_or_table = any(
                b.get("type")
                in {"body", "footnote", "table_row", "list_item", "toc_entry", "index_entry", "verse", "blockquote"}
                for b in p_blks
            )
            is_pure_plate_or_map = has_illus and not has_prose_or_table
            is_pure_scanner_boilerplate = (
                bool(p_blks)
                and not has_prose_or_table
                and all(b.get("type") in {"scanner_residue", "noise"} for b in p_blks)
                and any(
                    m in " ".join(str(b.get("plain_text") or "") for b in p_blks).lower()
                    for m in (
                        "digital copy of a book",
                        "google book search",
                        "books.google.com",
                        "usage guidelines",
                        "digitized by",
                        "internet archive",
                        "library",
                    )
                )
            )
            if (
                witness_alpha >= 250
                and "illegible_region" not in warnings
                and not is_pure_plate_or_map
                and not is_pure_scanner_boilerplate
            ):
                ext_parts: list[str] = []
                for b in p_blks:
                    if b.get("type") in {"scanner_residue", "noise"}:
                        continue
                    ext_parts.append(str(b.get("plain_text") or ""))
                    for cell in b.get("cells") or []:
                        ext_parts.append(str(cell.get("plain_text") or cell.get("text") or ""))
                ext_alpha = _count_clean_alpha_chars(" ".join(ext_parts))
                min_ratio = 0.45 if has_illus else 0.58
                if ext_alpha < int(witness_alpha * min_ratio):
                    anchor_id = str(p_blks[-1]["block_id"]) if p_blks else None
                    items.append(
                        ReviewItem(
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
                    )

    handled_spreads: set[tuple[int, int]] = set()

    for pnum, p_blocks in sorted(by_page.items()):
        # 2. Surface <unclear> spans on editorial blocks & overlong body paragraphs misclassified as headings
        for blk in p_blocks:
            if blk.get("type") in {"scanner_residue", "noise"}:
                continue
            if blk.get("type") == "heading":
                h_plain = str(blk.get("plain_text") or "").strip()
                if len(h_plain) > 220 and h_plain.count(". ") >= 2:
                    items.append(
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
                    items.append(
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

        # 3. Multi-column horizontal zig-zag reading order check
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

        # 4. Footnote callout-to-note parity (per page, or pooled across 2-page horizontal table spreads)
        if pnum in spread_partner:
            sp_pair = spread_partner[pnum]
            if sp_pair in handled_spreads:
                continue
            handled_spreads.add(sp_pair)
            unit_pages = [sp_pair[0], sp_pair[1]]
        else:
            unit_pages = [pnum]

        prose_callouts: list[str] = []
        table_callouts: list[str] = []
        callout_carrier_by_marker: dict[str, str] = {}
        labelled_footnotes: list[dict[str, Any]] = []
        orphan_footnotes: list[dict[str, Any]] = []
        biblio_candidates: list[dict[str, Any]] = []
        verso_has_biblio_note = False

        unit_note_labels: set[str] = set()
        for up in unit_pages:
            for blk in by_page.get(up, []):
                if blk.get("type") == "footnote" and blk.get("note_label") is not None:
                    raw_nl = str(blk.get("note_label"))
                    for m in split_note_label_markers(raw_nl) or (raw_nl,):
                        cleaned_nl = m.strip("().")
                        if cleaned_nl:
                            unit_note_labels.add(cleaned_nl)

        for up in unit_pages:
            up_blocks = order_two_column_page_footnotes(by_page.get(up, []))
            prev_non_trivial_type: str | None = None
            prev_was_footnote = False
            for blk in up_blocks:
                btype = blk.get("type")
                if btype in FOOTNOTE_CALLOUT_CARRIERS:
                    blk_tt = str(blk.get("tagged_text") or "")
                    skip_leading_clause: str | None = None
                    if btype == "margin_note":
                        m_lead = re.match(r"^\s*<sup>\s*(\d{1,2})\s*</sup>\s+[A-Z]", blk_tt)
                        if m_lead and m_lead.group(1) not in unit_note_labels:
                            skip_leading_clause = m_lead.group(1)
                    for marker in extract_inline_markers(blk_tt):
                        if skip_leading_clause is not None and marker == skip_leading_clause:
                            skip_leading_clause = None
                            continue
                        if _looks_like_note_marker(marker):
                            callout_carrier_by_marker.setdefault(marker, str(blk["block_id"]))
                            if btype == "table_row":
                                table_callouts.append(marker)
                            else:
                                prose_callouts.append(marker)
                if btype == "footnote":
                    # A symbol printed inside a note that labels another note on the page is a sub-note callout
                    # (D71; india-what-can-it-teach-us pp. 114-115, 153). Raised digits and letters are not.
                    own_tt = re.sub(r"^\s*<sup>[^<]*</sup>", "", str(blk.get("tagged_text") or ""))
                    own_labels = {m.strip("().") for m in split_note_label_markers(str(blk.get("note_label") or ""))}
                    for marker in extract_inline_markers(own_tt):
                        if marker in VALID_SYMBOL_MARKERS and marker in unit_note_labels and marker not in own_labels:
                            callout_carrier_by_marker.setdefault(marker, str(blk["block_id"]))
                            prose_callouts.append(marker)
                    plain = str(blk.get("plain_text") or "").strip()
                    nlabel = blk.get("note_label")
                    if blk.get("continues_from_prev") and nlabel is None:
                        prev_was_footnote = True
                        continue
                    # Gutter-split continuation of verso `Note.—` misread with leading `*;`
                    if (
                        len(unit_pages) == 2
                        and up == unit_pages[1]
                        and verso_has_biblio_note
                        and nlabel == "*"
                        and plain.startswith("*;")
                    ):
                        prev_was_footnote = True
                        continue
                    if nlabel is not None:
                        labelled_footnotes.append(blk)
                        prev_was_footnote = True
                    else:
                        if is_unnumbered_bibliographic_note(plain, prev_non_trivial_type):
                            if up == unit_pages[0]:
                                verso_has_biblio_note = True
                            biblio_candidates.append(blk)
                            prev_was_footnote = True
                        elif prev_was_footnote:
                            # Same-page multi-paragraph footnote continuation
                            prev_was_footnote = True
                        else:
                            orphan_footnotes.append(blk)
                            prev_was_footnote = True
                elif btype not in {"running_header", "folio", "scanner_residue", "noise"}:
                    prev_non_trivial_type = str(btype)
                    if btype != "table_row":
                        prev_was_footnote = False

        note_labels = [
            m.strip("().")
            for n in labelled_footnotes
            for m in (split_note_label_markers(str(n.get("note_label"))) or (str(n.get("note_label")),))
            if m.strip("().")
        ]
        # Recognize inline baseline `(<i>a</i>)` / `<i>(a)</i>` in any carrier and plain `(a)` in tables/captions
        alpha_note_set = {lbl.lower() for lbl in note_labels if len(lbl) == 1 and lbl.isalpha()}
        if alpha_note_set:
            alpha_callout_re = re.compile(
                r"(?:\(\s*<i>\s*([a-z])\s*</i>\s*\)|<i>\s*\(\s*([a-z])\s*\)\s*</i>|\(\s*([a-z])\s*\))"
            )
            for up in unit_pages:
                for blk in by_page.get(up, []):
                    btype = blk.get("type")
                    if btype not in FOOTNOTE_CALLOUT_CARRIERS:
                        continue
                    tt = str(blk.get("tagged_text") or "")
                    if "(" not in tt:
                        continue
                    for cm in alpha_callout_re.finditer(tt):
                        letter = (cm.group(1) or cm.group(2) or cm.group(3) or "").strip()
                        if letter.lower() not in alpha_note_set:
                            continue
                        is_italic = bool(cm.group(1) or cm.group(2))
                        if not is_italic and btype not in {"table_row", "table_caption", "caption"}:
                            continue
                        if not is_italic and letter in prose_callouts + table_callouts:
                            continue
                        callout_carrier_by_marker.setdefault(letter, str(blk["block_id"]))
                        if btype == "table_row":
                            table_callouts.append(letter)
                        else:
                            prose_callouts.append(letter)
        # A single raised letter is a callout only where the page labels notes with letters; otherwise it is an
        # abbreviation or ordinal printed raised (`Vāᵒ` for Vāsishṭhīputra, `2ᵈ`).
        if not any(lbl.isalpha() for lbl in note_labels):
            prose_callouts = [c for c in prose_callouts if not c.isalpha()]
            table_callouts = [c for c in table_callouts if not c.isalpha()]
        all_callouts = prose_callouts + table_callouts
        distinct_callouts = list(dict.fromkeys(all_callouts))
        distinct_note_labels = list(dict.fromkeys(note_labels))

        # 1-to-1 single unclaimed inline callout + single unlabelled footnote on the same page
        # (including short citation notes like `Report, p. 330.` whose superscript `1` was dropped by OCR)
        unclaimed_callouts = [c for c in distinct_callouts if c not in distinct_note_labels]
        if len(unclaimed_callouts) == 1 and len(orphan_footnotes) == 1:
            distinct_note_labels.append(unclaimed_callouts[0])
            note_labels.append(unclaimed_callouts[0])
            orphan_footnotes = []
        elif len(unclaimed_callouts) == 1 and not orphan_footnotes and len(biblio_candidates) == 1:
            plain_b = str(biblio_candidates[0].get("plain_text") or "").strip()
            if not re.match(r"^\s*notes?\b\s*[.:—–\-]", plain_b, re.IGNORECASE):
                distinct_note_labels.append(unclaimed_callouts[0])
                note_labels.append(unclaimed_callouts[0])

        for orphan in orphan_footnotes:
            items.append(
                ReviewItem(
                    page_number=int(orphan["page_number"]),
                    severity="review",
                    category="unlabelled_footnote",
                    message="Footnote has no note_label and is not marked continues_from_prev.",
                    expected_action="Check whether this note continues from the previous page or missed its symbol.",
                    validator="apparatus_parity",
                    block_id=str(orphan["block_id"]),
                )
            )

        # Many-to-one table callouts (`*` repeated across several cells) satisfy a single `*` table footnote;
        # prose callouts require exact count parity unless explained by distinct symbol sets.
        missing_notes = [c for c in distinct_callouts if c not in distinct_note_labels]
        extra_notes = [nl for nl in distinct_note_labels if nl not in distinct_callouts]
        prose_count_mismatch = (
            not table_callouts
            and len(prose_callouts) != len(note_labels)
            and not (len(prose_callouts) > len(note_labels) and set(distinct_callouts) == set(distinct_note_labels))
            and (prose_callouts or note_labels)
        )
        if missing_notes or extra_notes or prose_count_mismatch:
            rep_page = unit_pages[0]
            mismatch_block_id: str | None = None
            if extra_notes:
                target_lbl = extra_notes[0]
                for fn_blk in labelled_footnotes:
                    fn_markers = split_note_label_markers(str(fn_blk.get("note_label"))) or (
                        str(fn_blk.get("note_label")),
                    )
                    if target_lbl in fn_markers:
                        mismatch_block_id = str(fn_blk["block_id"])
                        rep_page = int(fn_blk["page_number"])
                        break
            elif missing_notes:
                mismatch_block_id = callout_carrier_by_marker.get(missing_notes[0])
            elif labelled_footnotes:
                mismatch_block_id = str(labelled_footnotes[-1]["block_id"])
                rep_page = int(labelled_footnotes[-1]["page_number"])
            elif callout_carrier_by_marker:
                mismatch_block_id = next(iter(callout_carrier_by_marker.values()))
            items.append(
                ReviewItem(
                    page_number=rep_page,
                    severity="review",
                    category="footnote_marker_mismatch",
                    message=(
                        f"Page {rep_page} has inline note callout(s) {all_callouts} "
                        f"vs. labelled footnote(s) {note_labels}."
                    ),
                    expected_action="Verify inline superscript marker and footnote label on the page scan.",
                    validator="apparatus_parity",
                    block_id=mismatch_block_id,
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
    from akshara.proofing.ledger import (
        compute_page_text_sha256,
        is_human_verified_record,
        is_reread_record,
        is_two_person_verified_record,
    )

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
        from akshara.extraction.line_wraps import resolve_book_line_wraps
        from akshara.extraction.normalize import upgrade_colonial_table_blocks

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
    if len(marker) == 1 and marker.isalpha():
        return True
    return False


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
    transitions = sum(1 for a, b in zip(sides, sides[1:]) if a != b)
    return transitions >= 3

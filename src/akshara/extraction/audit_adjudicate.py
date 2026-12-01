"""Pass B 5-Mode Crop Adjudicators & Hard Gate 2 Token-Scoped Opcode Veto (`D49`)."""

from __future__ import annotations

import re
from collections import Counter
from datetime import UTC, datetime
from difflib import SequenceMatcher
from typing import Any

from akshara.core.tags import extract_inline_markers, parse_tagged_text
from akshara.extraction.audit_crops import words_in_text
from akshara.extraction.audit_pass_a import CONTENT_PRESERVING_TYPES
from akshara.extraction.hotspot_verifier import (
    _impossible_char,
    _match_column_strip_corrections,
    _resolve_unclear_spans_from_zoom,
    impossible_character_fixes,
)
from akshara.extraction.normalize import split_note_label_markers
from akshara.proofing.corrections import apply_book_corrections
from akshara.providers import ProviderSuccess
from akshara.validation.apparatus_and_integrity import FOOTNOTE_CALLOUT_CARRIERS
from akshara.validation.scripts_and_orthography import _strip_latin_diacritics
from akshara.validation.tables import totals_cells_materially_disagree, validate_tables

_SUP_TAG_RE = re.compile(r"<sup>([^<]+)</sup>", re.IGNORECASE)
_UNCLEAR_SPAN_RE = re.compile(r"<unclear\b[^>]*>.*?</unclear>", re.IGNORECASE | re.DOTALL)


def _non_ws(text: str) -> str:
    return re.sub(r"\s+", "", str(text or ""))


def _make_corr(
    cid: str, pnum: int, blk: dict[str, Any], op: str, reviewer: str, note: str, **extra: Any
) -> dict[str, Any]:
    return {
        "correction_id": cid,
        "page_number": int(pnum),
        "block_id_hint": str(blk["block_id"]),
        "anchor_text": str(blk.get("plain_text") or "")[:160],
        "op": op,
        "reviewer": reviewer,
        "note": note,
        "created_at": datetime.now(UTC).isoformat(),
        **extra,
    }


def _norm_cells_list(cells: list[dict[str, Any]], *, middle_dot_decimals: bool = False) -> list[dict[str, Any]]:
    out = []
    for c in cells:
        txt = str(c.get("text") or "")
        if middle_dot_decimals:
            txt = re.sub(r"(?<=\d)\.(?=\d)", "·", txt)
        out.append({"text": txt, "colspan": int(c.get("colspan") or 1), "rowspan": int(c.get("rowspan") or 1)})
    return out


def verify_token_scoped_edit(
    orig_tagged: str,
    cand_tagged: str,
    allowed_tokens: set[str],
    *,
    allow_unclear_match: bool = False,
) -> tuple[bool, str]:
    """Hard Gate 2: reject any edit modifying out-of-scope tokens (e.g. `shew -> show`, `Rájput -> Rājput`)."""
    if cand_tagged == orig_tagged:
        return False, "no_change"
    if any(ord(ch) < 32 and ch not in "\n\r\t" for ch in cand_tagged) or "\ufffd" in cand_tagged:
        return False, "hard_corruption"
    orig_unc_cnt = orig_tagged.lower().count("<unclear")
    cand_unc_cnt = cand_tagged.lower().count("<unclear")
    if cand_unc_cnt > orig_unc_cnt:
        return False, "unclear_increased"
    if (
        (not allow_unclear_match or not allowed_tokens)
        and "<unclear" in cand_tagged.lower()
        and cand_unc_cnt >= orig_unc_cnt
    ):
        return False, "unclear_not_reduced"

    if allow_unclear_match and "<unclear" in orig_tagged.lower():
        idx = 0

        def _sent(_m: re.Match[str]) -> str:
            nonlocal idx
            alpha = "".join(chr(65 + int(d)) for d in str(idx))
            idx += 1
            return f"AKSHARAUNCLEAR{alpha}"

        marked = _UNCLEAR_SPAN_RE.sub(_sent, orig_tagged)
        orig_toks = words_in_text(marked)
    else:
        orig_toks = words_in_text(parse_tagged_text(orig_tagged)[1])
    cand_toks = words_in_text(parse_tagged_text(cand_tagged)[1])
    if not orig_toks or not cand_toks:
        return False, "empty_tokens"

    plain_allowed = {w for t in allowed_tokens for w in words_in_text(t)}
    changed_any = False
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, orig_toks, cand_toks, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        changed_any = True
        in_slice, out_slice = orig_toks[i1:i2], cand_toks[j1:j2]
        has_sent = any("AKSHARAUNCLEAR" in t for t in in_slice)
        if tag != "replace" and not has_sent:
            return False, f"out_of_scope_opcode:{tag}:{i1}:{i2}"
        if (i2 - i1) > 4 or (j2 - j1) > 4:
            return False, f"span_too_wide:{i1}:{i2}->{j1}:{j2}"
        for tok in in_slice:
            if tok not in plain_allowed and "AKSHARAUNCLEAR" not in tok:
                return False, f"out_of_scope_token:{tok!r}"
        for new_tok in out_slice:
            if any(_impossible_char(c) for c in new_tok):
                return False, f"impossible_char_introduced:{new_tok!r}"
    if not changed_any:
        if allow_unclear_match and "<unclear" in orig_tagged.lower() and "<unclear" not in cand_tagged.lower():
            return parse_tagged_text(orig_tagged)[1] == parse_tagged_text(cand_tagged)[1], "ok"
        return False, "non_word_edit_rejected"
    return True, "ok"


def _splice_token_glyph_candidate(
    orig_tagged: str,
    z_tagged: str,
    reasons: list[str],
    flagged_tokens: set[str],
) -> tuple[str, list[str], bool]:
    orig_plain = parse_tagged_text(orig_tagged)[1]
    z_plain = parse_tagged_text(z_tagged)[1]
    cand, notes = orig_tagged, []

    if "script_anomaly" in reasons:
        cand_imp, imp_notes = impossible_character_fixes(cand, z_plain)
        if imp_notes:
            cand = cand_imp
            notes.extend(imp_notes)

    z_unc_cnt = z_tagged.lower().count("<unclear")
    cand_unc_cnt = cand.lower().count("<unclear")
    if "unclear_ink_span" in reasons and cand_unc_cnt > 0 and z_unc_cnt < cand_unc_cnt:
        z_plain_safe = (
            parse_tagged_text(_UNCLEAR_SPAN_RE.sub(" AKSHARASTILLUNCLEAR ", z_tagged))[1] if z_unc_cnt else z_plain
        )
        resolved, n_unc = _resolve_unclear_spans_from_zoom(cand, z_plain_safe)
        if n_unc > 0 and resolved != cand and "AKSHARASTILLUNCLEAR" not in resolved:
            cand = resolved
            notes.append(f"resolved_{n_unc}_unclear")
        if "<unclear" in cand.lower():
            zw = words_in_text(z_plain_safe)
            for m_u in reversed(list(_UNCLEAR_SPAN_RE.finditer(cand))):
                pre_all, post_all = words_in_text(cand[: m_u.start()]), words_in_text(cand[m_u.end() :])
                hit: str | None = None
                for ctx_w in (2, 1):
                    pre_w, post_w = (pre_all[-ctx_w:] if pre_all else []), (post_all[:ctx_w] if post_all else [])
                    if not pre_w and not post_w:
                        continue
                    for k in range(len(zw)):
                        if pre_w and zw[k : k + len(pre_w)] != pre_w:
                            continue
                        s_at = k + len(pre_w)
                        for span_len in range(1, 4):
                            e_at = s_at + span_len
                            if e_at <= len(zw) and (not post_w or zw[e_at : e_at + len(post_w)] == post_w):
                                cand_hit = " ".join(zw[s_at:e_at])
                                if "AKSHARASTILLUNCLEAR" not in cand_hit:
                                    hit = cand_hit
                                    break
                        if hit is not None:
                            break
                    if hit is not None:
                        break
                if hit is not None:
                    cand = cand[: m_u.start()] + hit + cand[m_u.end() :]
                    notes.append(f"unclear -> {hit}")

    has_non_unclear = any(
        r in reasons for r in ("script_anomaly", "orthographic_diacritic_drift", "control_characters_removed")
    )
    if has_non_unclear:
        outside_toks = set(words_in_text(parse_tagged_text(_UNCLEAR_SPAN_RE.sub(" ", cand))[1]))
        orig_toks, z_toks = words_in_text(parse_tagged_text(cand)[1]), words_in_text(z_plain)
        if orig_toks and z_toks:
            for tag, i1, i2, j1, j2 in SequenceMatcher(None, orig_toks, z_toks, autojunk=False).get_opcodes():
                if tag != "replace" or (i2 - i1) != 1 or (j2 - j1) != 1:
                    continue
                ot, zt = orig_toks[i1], z_toks[j1]
                if (
                    ot == zt
                    or ot not in flagged_tokens
                    or ot not in outside_toks
                    or any(_impossible_char(c) for c in zt)
                ):
                    continue
                if "orthographic_diacritic_drift" in reasons and (
                    _strip_latin_diacritics(ot).casefold() != _strip_latin_diacritics(zt).casefold() or zt.isascii()
                ):
                    continue
                updated, n_sub = re.subn(rf"(?<!\w){re.escape(ot)}(?!\w)", zt, cand, count=1)
                if n_sub:
                    cand = updated
                    notes.append(f"{ot} -> {zt}")

    return cand, notes, _non_ws(z_plain) == _non_ws(orig_plain)


def _adj_table_reconstruct(
    job: dict[str, Any], z_blocks: list[dict[str, Any]], orig_blk: dict[str, Any], reviewer: str, audit_id: str
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    pnum, bid, grp = int(job["page_number"]), str(job["block_id"]), list(job["group"])
    old_issues = validate_tables(grp)
    z_rows = [zb for zb in z_blocks if zb.get("type") == "table_row" and zb.get("cells")]
    if not z_rows:
        return None, None
    hdr_w = [
        sum(max(1, int(c.get("colspan") or 1)) for c in (r.get("cells") or []))
        for r in grp
        if r.get("table_role") in {"header", "subheader"} and r.get("cells")
    ]
    body_w = [
        sum(max(1, int(c.get("colspan") or 1)) for c in (r.get("cells") or []))
        for r in grp
        if r.get("table_role") not in {"header", "subheader"} and r.get("cells")
    ]
    hdr_mode = Counter(hdr_w).most_common(1)[0][0] if hdr_w else 0
    body_mode = max(Counter(body_w).items(), key=lambda kv: (kv[1], int(kv[0] == hdr_mode), kv[0]))[0] if body_w else 0
    target_w = body_mode if (job["category"] == "table_ragged_columns" and body_mode) else (hdr_mode or body_mode)

    grp_cell_txts = [str(c.get("text") or "") for r in grp for c in (r.get("cells") or [])]
    use_mid_dot = any(re.search(r"\d·\d", t) for t in grp_cell_txts) and not any(
        re.search(r"\d\.\d", t) for t in grp_cell_txts
    )
    cand: dict[str, Any] | None = None
    if job["category"] == "table_collapsed_rows":
        z_data = [zr for zr in z_rows if zr.get("table_role") not in {"header", "subheader"}]
        if len(z_data) >= 2:
            widths = [sum(max(1, int(c.get("colspan") or 1)) for c in (zr.get("cells") or [])) for zr in z_data]
            if len(set(widths)) == 1 and (not target_w or widths[0] == target_w):
                cand = _make_corr(
                    f"autoqa-crop-{audit_id}-{bid}-tblsplit",
                    pnum,
                    orig_blk,
                    "split_block",
                    reviewer,
                    "Pass B 450-DPI table_reconstruct split collapsed rows.",
                    split_blocks=[
                        {
                            "type": "table_row",
                            "table_role": zr.get("table_role") or orig_blk.get("table_role") or "data",
                            "cells": _norm_cells_list(zr["cells"], middle_dot_decimals=use_mid_dot),
                        }
                        for zr in z_data
                    ],
                )
    if cand is None:
        orig_plain = str(orig_blk.get("plain_text") or "")
        best_zr = max(
            z_rows,
            key=lambda zr: SequenceMatcher(
                None, orig_plain, " | ".join(str(c.get("text") or "") for c in zr["cells"])
            ).ratio(),
        )
        zw = sum(max(1, int(c.get("colspan") or 1)) for c in best_zr["cells"])
        if not target_w or zw == target_w:
            cand = _make_corr(
                f"autoqa-crop-{audit_id}-{bid}-tbl",
                pnum,
                orig_blk,
                "set_cells",
                reviewer,
                "Pass B 450-DPI table_reconstruct aligned table cells.",
                replacement_cells=_norm_cells_list(best_zr["cells"], middle_dot_decimals=use_mid_dot),
            )
    if cand is None:
        return None, None
    upd_grp, rep = apply_book_corrections([dict(b) for b in grp], [cand])
    new_issues = validate_tables(upd_grp) if rep.get("applied") == 1 else old_issues
    if len(new_issues) < len(old_issues):
        return cand, {
            "mode": "table_reconstruct",
            "page_number": pnum,
            "block_id": bid,
            "verdict": cand["op"],
            "issues": f"{len(old_issues)}->{len(new_issues)}",
        }
    return None, None


def _adj_token_glyph(
    job: dict[str, Any],
    meta: dict[str, Any],
    z_blocks: list[dict[str, Any]],
    blk: dict[str, Any],
    reviewer: str,
    audit_id: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any]]:
    pnum, bid, reasons = int(job["page_number"]), str(job["block_id"]), list(job["reasons"])
    ftoks, allow_unc = set(meta.get("flagged_tokens") or []), ("unclear_ink_span" in reasons)
    has_non_unclear = any(
        r in reasons for r in ("script_anomaly", "orthographic_diacritic_drift", "control_characters_removed")
    )
    gate_toks = ftoks if has_non_unclear else set()
    if blk.get("type") == "table_row" and blk.get("cells"):
        z_cells = [c for zb in z_blocks for c in (zb.get("cells") or [])]
        new_cells = [dict(c) for c in blk["cells"]]
        cell_notes: list[str] = []
        z_all = " ".join(str(c.get("text") or "") for c in z_cells) or " ".join(
            str(zb.get("text") or "") for zb in z_blocks
        )
        for ci, cell in enumerate(new_cells):
            o_ct = str(cell.get("tagged_text") if "tagged_text" in cell else cell.get("text") or "")
            z_ct = str(z_cells[ci].get("text") or "") if len(z_cells) == len(new_cells) else z_all
            cand_c, c_notes, _ = _splice_token_glyph_candidate(o_ct, z_ct, reasons, ftoks)
            if verify_token_scoped_edit(o_ct, cand_c, gate_toks, allow_unclear_match=allow_unc)[0]:
                new_cells[ci]["text"] = cand_c
                new_cells[ci]["plain_text"] = parse_tagged_text(cand_c)[1]
                cell_notes.extend(c_notes)
        if cell_notes:
            return (
                _make_corr(
                    f"autoqa-crop-{audit_id}-{bid}-tok",
                    pnum,
                    blk,
                    "set_cells",
                    reviewer,
                    f"Pass B token_glyph ({', '.join(cell_notes)}).",
                    replacement_cells=_norm_cells_list(new_cells),
                ),
                None,
                {
                    "mode": "token_glyph",
                    "page_number": pnum,
                    "block_id": bid,
                    "verdict": "set_cells",
                    "notes": cell_notes,
                },
            )
        return None, None, {"mode": "token_glyph", "page_number": pnum, "block_id": bid, "verdict": "unresolved"}

    orig_tt = str(blk.get("tagged_text") or "")
    z_tt = " ".join(str(zb.get("text") or "").strip() for zb in z_blocks if str(zb.get("text") or "").strip())
    cand_tt, t_notes, exact_match = _splice_token_glyph_candidate(orig_tt, z_tt, reasons, ftoks)
    ok, why = verify_token_scoped_edit(orig_tt, cand_tt, gate_toks, allow_unclear_match=allow_unc)
    if ok and cand_tt != orig_tt:
        return (
            _make_corr(
                f"autoqa-crop-{audit_id}-{bid}-tok",
                pnum,
                blk,
                "set_text",
                reviewer,
                f"Pass B token_glyph ({', '.join(t_notes) or 'resolved'}).",
                replacement_tagged_text=cand_tt,
            ),
            None,
            {"mode": "token_glyph", "page_number": pnum, "block_id": bid, "verdict": "set_text", "notes": t_notes},
        )
    if "orthographic_diacritic_drift" in reasons and exact_match:
        chk = {
            "page_number": pnum,
            "block_id": bid,
            "token": ", ".join(sorted(ftoks)) or str(blk.get("plain_text") or "")[:40],
            "verdict": "printed_as_read",
            "note": "450-DPI token_glyph crop confirmed unaccented/variant print matches ink.",
            "method": "audit-book-450dpi",
        }
        return None, chk, {"mode": "token_glyph", "page_number": pnum, "block_id": bid, "verdict": "printed_as_read"}
    return (
        None,
        None,
        {"mode": "token_glyph", "page_number": pnum, "block_id": bid, "verdict": "unresolved", "why": why},
    )


def _adj_apparatus_pair(
    job: dict[str, Any],
    meta: dict[str, Any],
    z_blocks: list[dict[str, Any]],
    orig_fns: list[dict[str, Any]],
    used_bids: set[str],
    reviewer: str,
    audit_id: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None]:
    pnum = int(job["page_number"])
    z_fns = [zb for zb in z_blocks if zb.get("type") == "footnote"]
    if len(z_fns) > len(orig_fns):
        for orig_fn in orig_fns:
            obid = str(orig_fn["block_id"])
            if obid in used_bids:
                continue
            o_norm = re.sub(r"\s+", " ", str(orig_fn.get("plain_text") or "")).strip()
            matched = [
                zb
                for zb in z_fns
                if (
                    p_b := re.sub(
                        r"^\s*(?:<sup>[^<]+</sup>|\(\d+\)|\d+[.)])\s*",
                        "",
                        parse_tagged_text(str(zb.get("text") or ""))[1],
                    ).strip()
                )
                and p_b[:24] in o_norm
            ]
            if len(matched) >= 2:
                specs = []
                for zb in matched:
                    zt = str(zb.get("text") or "").strip()
                    zlbl = zb.get("note_label") or (
                        m.group(1).strip() if (m := re.match(r"^\s*<sup>([^<]+)</sup>", zt)) else None
                    )
                    specs.append(
                        {"type": "footnote", "tagged_text": zt, "note_label": str(zlbl) if zlbl is not None else None}
                    )
                return (
                    _make_corr(
                        f"autoqa-crop-{audit_id}-{obid}-appsplit",
                        pnum,
                        orig_fn,
                        "split_block",
                        reviewer,
                        "Pass B 450-DPI apparatus_pair split merged footnotes.",
                        split_blocks=specs,
                    ),
                    None,
                    {"mode": "apparatus_pair", "page_number": pnum, "block_id": obid, "verdict": "split_block"},
                )

    for orig_fn in orig_fns:
        obid = str(orig_fn["block_id"])
        if orig_fn.get("note_label") is not None or obid in used_bids:
            continue
        o_plain = str(orig_fn.get("plain_text") or "").strip()
        for zf in z_fns:
            zlbl = zf.get("note_label")
            if zlbl and SequenceMatcher(None, o_plain, parse_tagged_text(str(zf.get("text") or ""))[1]).ratio() >= 0.85:
                return (
                    _make_corr(
                        f"autoqa-crop-{audit_id}-{obid}-applbl",
                        pnum,
                        orig_fn,
                        "set_text",
                        reviewer,
                        f"Pass B apparatus_pair recovered printed footnote label {zlbl!r}.",
                        replacement_tagged_text=str(orig_fn.get("tagged_text") or ""),
                        replacement_note_label=str(zlbl),
                    ),
                    None,
                    {"mode": "apparatus_pair", "page_number": pnum, "block_id": obid, "verdict": "set_label"},
                )

    cite_blocks = list(meta.get("citing_blocks") or [])
    z_carriers = [zb for zb in z_blocks if zb.get("type") in FOOTNOTE_CALLOUT_CARRIERS and zb.get("type") != "footnote"]
    if cite_blocks and z_carriers:
        fn_labels = {
            m
            for fn in orig_fns
            if fn.get("note_label") is not None
            for m in (split_note_label_markers(str(fn["note_label"])) or (str(fn["note_label"]),))
        }
        for cb in cite_blocks:
            cbid = str(cb["block_id"])
            if cbid in used_bids:
                continue
            orig_markers = set(extract_inline_markers(str(cb.get("tagged_text") or "")))
            cb_base = _non_ws(parse_tagged_text(_SUP_TAG_RE.sub("", str(cb.get("tagged_text") or "")))[1])
            for zc in z_carriers:
                zt = str(zc.get("text") or "").strip()
                added = (set(extract_inline_markers(zt)) - orig_markers) & fn_labels
                if added and cb_base == _non_ws(parse_tagged_text(_SUP_TAG_RE.sub("", zt))[1]):
                    return (
                        _make_corr(
                            f"autoqa-crop-{audit_id}-{cbid}-callout",
                            pnum,
                            cb,
                            "set_text",
                            reviewer,
                            f"Pass B apparatus_pair inserted printed callout(s) {sorted(added)}.",
                            replacement_tagged_text=zt,
                        ),
                        None,
                        {"mode": "apparatus_pair", "page_number": pnum, "block_id": cbid, "verdict": "insert_callout"},
                    )

    mm_it = next(
        (it for it in job["items"] if it.get("category") == "footnote_marker_mismatch" and it.get("block_id")), None
    )
    if mm_it is not None and orig_fns:
        mm_bid = str(mm_it["block_id"])
        orig_lbls = sorted({str(f.get("note_label")) for f in orig_fns if f.get("note_label") is not None})
        z_lbls = sorted({str(f.get("note_label")) for f in z_fns if f.get("note_label") is not None})
        cites_ok = not cite_blocks or (
            bool(z_carriers)
            and {m for zc in z_carriers for m in extract_inline_markers(str(zc.get("text") or ""))}
            == {m for cb in cite_blocks for m in extract_inline_markers(str(cb.get("tagged_text") or ""))}
            and (mm_bid in {str(cb["block_id"]) for cb in cite_blocks} or bool(meta.get("all_cites_covered")))
        )
        if orig_lbls and orig_lbls == z_lbls and cites_ok:
            return (
                None,
                {
                    "page_number": pnum,
                    "block_id": mm_bid,
                    "token": ",".join(orig_lbls),
                    "verdict": "printed_as_read",
                    "note": "450-DPI apparatus_pair confirmed printed footnote markers.",
                    "method": "audit-book-450dpi",
                },
                {"mode": "apparatus_pair", "page_number": pnum, "block_id": mm_bid, "verdict": "printed_as_read"},
            )
    return None, None, None


def _adj_layout_seam(
    job: dict[str, Any], z_blocks: list[dict[str, Any]], blk: dict[str, Any], reviewer: str, audit_id: str
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    pnum, bid = int(job["page_number"]), str(blk["block_id"])
    orig_nw = _non_ws(str(blk.get("plain_text") or ""))
    z_content = [zb for zb in z_blocks if zb.get("type") in CONTENT_PRESERVING_TYPES]
    if len(z_content) == 1:
        zt = "margin_note" if z_content[0].get("type") == "sidenote" else str(z_content[0].get("type") or "")
        z_nw = _non_ws(parse_tagged_text(str(z_content[0].get("text") or ""))[1])
        if (
            zt in CONTENT_PRESERVING_TYPES
            and zt != blk.get("type")
            and SequenceMatcher(None, orig_nw, z_nw).ratio() >= 0.92
        ):
            return _make_corr(
                f"autoqa-crop-{audit_id}-{bid}-seamtype",
                pnum,
                blk,
                "set_type",
                reviewer,
                f"Pass B layout_seam reclassified {blk.get('type')} -> {zt}.",
                replacement_type=zt,
            ), {"mode": "layout_seam", "page_number": pnum, "block_id": bid, "verdict": f"set_type:{zt}"}
    elif (
        len(z_content) >= 2
        and _non_ws("".join(parse_tagged_text(str(zb.get("text") or ""))[1] for zb in z_content)) == orig_nw
    ):
        parts = [
            {
                "type": ("margin_note" if zb.get("type") == "sidenote" else zb["type"]),
                "tagged_text": str(zb.get("text") or ""),
            }
            for zb in z_content
        ]
        return _make_corr(
            f"autoqa-crop-{audit_id}-{bid}-seamsplit",
            pnum,
            blk,
            "split_block",
            reviewer,
            "Pass B layout_seam split fused blocks with 100% character conservation.",
            split_blocks=parts,
        ), {"mode": "layout_seam", "page_number": pnum, "block_id": bid, "verdict": "split_block"}
    return None, None


def _is_safe_strip_cell_edit(o_raw: str, z_raw: str) -> bool:
    o_plain = parse_tagged_text(o_raw)[1].strip()
    z_plain = parse_tagged_text(z_raw)[1].strip()
    if "<unclear" in z_raw.lower():
        return False
    if re.search(r"\w", o_plain) and (not z_plain or re.fullmatch(r"[\s.\-–—…]+", z_plain)):
        return False
    if re.sub(r"[\s.\-–—…]+$", "", z_plain) == re.sub(r"[\s.\-–—…]+$", "", o_plain):
        return False
    return not (
        len(re.findall(r"\d+", z_plain)) >= 2
        and len(re.findall(r"\d+", o_plain)) <= 1
        and not re.search(r"\d+\s+\d+/\d+", o_plain)
    )


def _accumulate_strip_response(
    job: dict[str, Any],
    meta: dict[str, Any],
    z_blocks: list[dict[str, Any]],
    pnum: int,
    strip_status_by_tot: dict[str, dict[str, int]],
    merged_row_cells: dict[str, dict[str, Any]],
    cell_proposals: dict[tuple[str, int], set[str]],
) -> None:
    ct = job["target"]
    tbid = str(ct["totals_block_id"])
    st = strip_status_by_tot.setdefault(tbid, {"strips": 0, "matched": 0, "diffs": 0})
    st["strips"] += 1
    stub_cnt = len(meta["strip_meta"].get("stub_cols") or [1])
    win_cols = meta["strip_meta"]["window_cols"]
    win_len = len(win_cols)
    ct_full = {**ct, "stub_cols": stub_cnt}
    exact_z_blocks = [
        zb
        for zb in z_blocks
        if zb.get("type") != "table_row"
        or zb.get("table_role") in {"header", "subheader", "total", "subtotal"}
        or len(zb.get("cells") or []) == stub_cnt + win_len
    ]
    matches = _match_column_strip_corrections(ct_full, exact_z_blocks, win_cols)
    z_data_rows = [
        zb
        for zb in exact_z_blocks
        if zb.get("type") == "table_row"
        and zb.get("table_role") not in {"header", "subheader", "total", "subtotal"}
        and len(zb.get("cells") or []) == stub_cnt + win_len
    ]
    orig_stubs = {
        re.sub(
            r"[^a-z0-9]+",
            " ",
            str((r.get("cells") or [{}])[0].get("plain_text") or (r.get("cells") or [{}])[0].get("text") or ""),
        )
        .strip()
        .casefold()
        for r in (ct.get("data_rows") or [])
        if r.get("cells")
    }
    matched_stubs = sum(
        1
        for zb in z_data_rows
        if re.sub(r"[^a-z0-9]+", " ", str(zb["cells"][0].get("text") or "")).strip().casefold() in orig_stubs
    )
    if matches:
        for orig_row, updated_cells, _ in matches:
            rbid = str(orig_row["block_id"])
            orig_cells = orig_row["cells"]
            safe_cis = [
                ci
                for ci, uc in enumerate(updated_cells)
                if str(uc.get("text") or "") != str(orig_cells[ci].get("text") or "")
                and _is_safe_strip_cell_edit(
                    str(orig_cells[ci].get("tagged_text") or orig_cells[ci].get("text") or ""),
                    str(uc.get("text") or ""),
                )
            ]
            if not safe_cis:
                continue
            if win_len >= 2 and len(safe_cis) >= win_len:
                shifted = any(
                    parse_tagged_text(str(updated_cells[ci].get("text") or ""))[1].strip()
                    in {
                        parse_tagged_text(str(oc.get("text") or ""))[1].strip()
                        for k, oc in enumerate(orig_cells)
                        if k != ci
                    }
                    for ci in safe_cis
                )
                if shifted:
                    continue
            st["diffs"] += 1
            if rbid not in merged_row_cells:
                merged_row_cells[rbid] = {
                    "row": orig_row,
                    "cells": _norm_cells_list(orig_cells),
                    "edits": {},
                    "page": pnum,
                }
            cur = merged_row_cells[rbid]
            for ci in safe_cis:
                o_plain = parse_tagged_text(str(orig_cells[ci].get("text") or ""))[1].strip()
                new_raw = str(updated_cells[ci].get("text") or "")
                z_plain = parse_tagged_text(new_raw)[1].strip()
                cur["cells"][ci]["text"] = new_raw
                cur["edits"][ci] = f"C{ci + 1:02d}: {o_plain!r} -> {z_plain!r}"
                cell_proposals.setdefault((rbid, ci), set()).add(z_plain)
    elif matched_stubs >= max(1, len(ct.get("data_rows") or []) // 2):
        st["matched"] += 1


def _finalize_strip_corrections(
    merged_row_cells: dict[str, dict[str, Any]],
    cell_proposals: dict[tuple[str, int], set[str]],
    used_bids: set[str],
    reviewer: str,
    audit_id: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    corrs: list[dict[str, Any]] = []
    log: list[dict[str, Any]] = []
    for rbid, info in sorted(merged_row_cells.items()):
        row_orig = info["row"]
        orig_cells = row_orig.get("cells") or []
        final_notes: list[str] = []
        for ci in sorted(info["edits"]):
            if len(cell_proposals.get((rbid, ci), set())) != 1:
                info["cells"][ci]["text"] = str(orig_cells[ci].get("text") or "")
                continue
            final_notes.append(info["edits"][ci])
        if not final_notes:
            continue
        used_bids.add(rbid)
        corrs.append(
            _make_corr(
                f"autoqa-crop-{audit_id}-{rbid}-strip",
                info["page"],
                row_orig,
                "set_cells",
                reviewer,
                f"Pass B Law-D22 masked strip ({'; '.join(final_notes)}).",
                replacement_cells=info["cells"],
            )
        )
        log.append(
            {
                "mode": "table_arithmetic_strip",
                "page_number": info["page"],
                "block_id": rbid,
                "verdict": "set_cells",
                "notes": final_notes,
            }
        )
    return corrs, log


def _adjudicate_total_jobs(
    total_jobs: dict[str, tuple[dict[str, Any], ProviderSuccess]],
    blocks_by_id: dict[str, dict[str, Any]],
    strip_status_by_tot: dict[str, dict[str, int]],
    used_bids: set[str],
    reviewer: str,
    audit_id: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    corrs: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []
    log: list[dict[str, Any]] = []
    for tbid, (tjob, tres) in total_jobs.items():
        if tbid in used_bids:
            continue
        pnum, orig_row = int(tjob["page_number"]), blocks_by_id[tbid]
        orig_cells = [str(c.get("tagged_text") or c.get("text") or "") for c in (orig_row.get("cells") or [])]
        z_rows = [zb for zb in (tres.data.get("blocks") or []) if zb.get("type") == "table_row" and zb.get("cells")]
        if not z_rows or not orig_cells:
            continue
        z_row = z_rows[0]
        z_cells = [str(c.get("text") or "") for c in z_row["cells"]]
        orig_w = sum(max(1, int(c.get("colspan") or 1)) for c in (orig_row.get("cells") or []))
        z_w = sum(max(1, int(c.get("colspan") or 1)) for c in z_row["cells"])
        if totals_cells_materially_disagree(orig_cells, z_cells):
            if z_w == orig_w:
                used_bids.add(tbid)
                corrs.append(
                    _make_corr(
                        f"autoqa-crop-{audit_id}-{tbid}-tot",
                        pnum,
                        orig_row,
                        "set_cells",
                        reviewer,
                        "Pass B isolated Total crop corrected misread total cells.",
                        replacement_cells=_norm_cells_list(z_row["cells"]),
                    )
                )
                log.append(
                    {"mode": "table_arithmetic_total", "page_number": pnum, "block_id": tbid, "verdict": "set_cells"}
                )
        else:
            st = strip_status_by_tot.get(tbid, {"strips": 0, "matched": 0, "diffs": 0})
            if (st["strips"] > 0 and st["diffs"] == 0 and st["matched"] == st["strips"]) or (
                tjob.get("category") == "table_blind_total_disagreement" and not tjob.get("has_strips")
            ):
                checks.append(
                    {
                        "page_number": pnum,
                        "block_id": tbid,
                        "token": "Total",
                        "verdict": "printed_as_read",
                        "note": "450-DPI Law-D22 masked column strip(s) and isolated Total crop independently confirmed original print.",
                        "method": "audit-book-450dpi",
                    }
                )
                log.append(
                    {
                        "mode": "table_arithmetic_total",
                        "page_number": pnum,
                        "block_id": tbid,
                        "verdict": "printed_as_read",
                    }
                )
    return corrs, checks, log


def adjudicate_pass_b_responses(
    prepared: list[dict[str, Any]],
    responses: dict[str, ProviderSuccess],
    blocks_by_id: dict[str, dict[str, Any]],
    blocks_by_page: dict[int, list[dict[str, Any]]],
    *,
    audit_id: str,
    model_name: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Convert raw Pass B crop observations into safety-vetoed `correction-v2` & `scan-check-v1` records."""
    corrs, checks, log = [], [], []
    reviewer = f"audit-book:{model_name}"
    used_bids: set[str] = set()
    strip_status_by_tot: dict[str, dict[str, int]] = {}
    merged_row_cells: dict[str, dict[str, Any]] = {}
    cell_proposals: dict[tuple[str, int], set[str]] = {}
    total_jobs: dict[str, tuple[dict[str, Any], ProviderSuccess]] = {}

    for item in prepared:
        res = responses.get(item["key"])
        if res is None:
            continue
        job, meta = item["job"], item["meta"]
        mode, pnum = job["mode"], int(job["page_number"])
        z_blocks = res.data.get("blocks") or []

        if mode == "table_arithmetic_strip":
            _accumulate_strip_response(job, meta, z_blocks, pnum, strip_status_by_tot, merged_row_cells, cell_proposals)
        elif mode == "table_arithmetic_total":
            total_jobs[str(job["block_id"])] = (job, res)
        elif mode == "table_reconstruct" and str(job["block_id"]) not in used_bids:
            c, lg = _adj_table_reconstruct(job, z_blocks, blocks_by_id[str(job["block_id"])], reviewer, audit_id)
            if c:
                used_bids.add(str(job["block_id"]))
                corrs.append(c)
            if lg:
                log.append(lg)
        elif mode == "token_glyph" and str(job["block_id"]) not in used_bids:
            c, ck, lg = _adj_token_glyph(job, meta, z_blocks, blocks_by_id[str(job["block_id"])], reviewer, audit_id)
            if c:
                used_bids.add(str(job["block_id"]))
                corrs.append(c)
            if ck:
                checks.append(ck)
            log.append(lg)
        elif mode == "apparatus_pair":
            orig_fns = [b for b in blocks_by_page.get(pnum, []) if b.get("type") == "footnote"]
            c, ck, lg = _adj_apparatus_pair(job, meta, z_blocks, orig_fns, used_bids, reviewer, audit_id)
            if c:
                used_bids.add(str(c["block_id_hint"]))
                corrs.append(c)
            if ck:
                checks.append(ck)
            if lg:
                log.append(lg)
        elif (
            mode == "layout_seam"
            and job.get("block_id")
            and str(job["block_id"]) in blocks_by_id
            and str(job["block_id"]) not in used_bids
        ):
            bid = str(job["block_id"])
            c, lg = _adj_layout_seam(job, z_blocks, blocks_by_id[bid], reviewer, audit_id)
            if c:
                used_bids.add(bid)
                corrs.append(c)
            if lg:
                log.append(lg)

    strip_corrs, strip_log = _finalize_strip_corrections(
        merged_row_cells, cell_proposals, used_bids, reviewer, audit_id
    )
    corrs.extend(strip_corrs)
    log.extend(strip_log)

    tot_corrs, tot_checks, tot_log = _adjudicate_total_jobs(
        total_jobs, blocks_by_id, strip_status_by_tot, used_bids, reviewer, audit_id
    )
    corrs.extend(tot_corrs)
    checks.extend(tot_checks)
    log.extend(tot_log)

    return corrs, checks, log

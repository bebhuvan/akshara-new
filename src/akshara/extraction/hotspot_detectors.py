"""Zero-cost deterministic hotspot detectors for Stage 2.5 surgical VLM verification."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pymupdf

from akshara.core.tags import extract_inline_markers, parse_tagged_text
from akshara.extraction.hotspot_column_strips import collect_table_column_strip_targets
from akshara.ir.apparatus_order import FOOTNOTE_CALLOUT_CARRIERS
from akshara.ir.block_upgrades import split_note_label_markers
from akshara.validation.apparatus_and_integrity import validate_apparatus_and_integrity
from akshara.validation.scripts_and_orthography import (
    PALEOGRAPHIC_RECORD_TYPE_LATIN,
    SUSPICIOUS_LATIN_CODEPOINTS,
    TRANSLITERATION_LATIN,
    validate_scripts_and_orthography,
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
                    and sum(1 for a, b in zip(w_word, v_word, strict=False) if a != b) == 1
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
    for tag, i1, i2, j1, _j2 in opcodes:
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
                    if len(w) == len(norm_num) and sum(1 for a, b in zip(w, norm_num, strict=False) if a != b) == 1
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


def _build_apparatus_hotspot_targets(
    apparatus_items: list[Any],
    blocks_by_page: dict[int, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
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
    return apparatus_targets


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

    apparatus_targets = _build_apparatus_hotspot_targets(apparatus_items, blocks_by_page)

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

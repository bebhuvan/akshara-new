"""The hard-page exam: fixed scans, known-correct readings, per-class error rates.

Every exam page lives in `benchmarks/exam/`:
- `exam.json` lists each page: scan reference (PDF + page + SHA-256, plus a stored JPEG), hard classes,
  and the reference transcription file.
- `references/<id>.json` holds the known-correct reading, `adjudicated` (best machine reading checked
  against the scan) or `human_verified` (set only by a person).
- `outputs/<candidate>/<id>.json` holds one candidate's stored model output (the raw wire page the
  model returned, exactly as kept in a run's `evidence/raw_pages/`). Scoring runs it through today's
  `normalize_wire_page`, so it costs nothing and also catches regressions in our own normalizer.

All metrics are error rates (lower is better), kept as numerator/denominator so classes aggregate
honestly. Alignments use `difflib` on characters, which gives an upper bound on the true edit distance;
the same bound is used for every candidate, so comparisons stay fair.
"""

from __future__ import annotations

import difflib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

from akshara.core.tags import extract_inline_markers, parse_tagged_text
from akshara.extraction.normalize import normalize_wire_page
from akshara.ir.line_wraps import resolve_book_line_wraps
from akshara.qa.exam_layouts import best_layout_scores, layout_problems

EXAM_VERSION = "exam-v1"
HARD_CLASSES = (
    "diacritics_ligatures",
    "indic_or_arabic_script",
    "footnotes",
    "cross_page_joins",
    "dense_small_type",
    "margin_headings",
    "plates_maps",
    "statistical_tables",
)
METRICS = (
    "character_error_rate",
    "special_character_error_rate",
    "markup_error_rate",
    "footnote_link_error_rate",
    "join_error_rate",
    "block_type_error_rate",
    "table_cell_error_rate",
    "table_numeric_cell_error_rate",
)
REFERENCE_STATUSES = frozenset({"adjudicated", "human_verified"})
# Levers are tuned on "tuning" pages only and must then win on "held_out" pages (DECISIONS.md D10).
EXAM_SETS = ("tuning", "held_out")
# Rates may differ by float noise only; anything larger is a real regression.
_TOLERANCE = 1e-9

_STREAMS = {
    "running_header": "furniture",
    "folio": "furniture",
    "footnote": "notes",
    "margin_note": "margin",
}
_ORDER_FREE_STREAMS = frozenset({"notes", "margin"})
_NOT_TRANSCRIBED = frozenset({"illustration", "scanner_residue", "noise"})
_MARKUP_STYLES = frozenset({"italic", "bold", "small_caps", "subscript"})

# Sentinel marking a printed line-end hyphen wrap (`-\n`). At a wrap site, keeping `-` (hard compound
# broken across lines, e.g. `bar-ámad-\nnavisán` -> `bar-ámad-navisán`) and joining without `-` (soft
# wrap, e.g. `neces-\nsities` -> `necessities`) both compare equal, while mid-line hard hyphens
# (`shop-tax`, `bar-ámad`) are strictly preserved and scored.
_WRAP_JOIN = "\ue000"
_WRAP_KEEP = "\ue001"
_WRAP_DROP = "\ue002"
_LINE_END_HYPHEN = re.compile(r"-[ \t]*\n[ \t]*")
_SPACE_BEFORE_PUNCT = re.compile(r"\s+([;:!?])")
_LEADER = re.compile(r"(?:\.\s?){3,}|…+")
_CELL_TRAILING_LEADERS = re.compile(r"(?<=\S)(?:[ \t]+\.|[ \t]*(?:\.[ \t]*){2,}|[ \t]*…+)$")
_CELL_QUOTE_GLYPHS = re.compile(r"[„“”]")
# Answer keys mix straight and curly apostrophes and double quotes by typist, not by print, so those two
# pairs compare equal. The opening single quote stays distinct: Wade-Giles prints it as a letter (`ch‘ên`).
_APOSTROPHE = re.compile("’")
_DOUBLE_QUOTES = re.compile(r"[“”]")
# Printed signs scored like letters: raised decimal point, primes, dandas, daggers, pound sign.
_SPECIAL_SYMBOLS = frozenset("·′″।॥†‡£")
# Characters that end a styled word: a dash or a superscript callout glued to an italic headword
# (`<i>Krori</i>—the`, `<sup>*</sup><i>Krori</i>`) would otherwise leave the headword unmeasured.
_STYLE_WORD_BREAKS = frozenset("—–")
_DIGIT_RANGE_DASH = re.compile(r"(?<=\d)[ \t]*[–-][ \t]*(?=\d|\?)")
_DITTO_CELLS = frozenset({"„", "”", "“", '"', "''", ",,"})
_WORD_EDGE_PUNCT = ".,;:!?()[]{}'\"‘’“”—–-|"
_HAS_DIGIT = re.compile(r"\d")


class _MaskedText:
    """Normalized comparison string paired 1-to-1 with a mask of reference `<unclear>` positions."""

    __slots__ = ("text", "unclear")

    def __init__(self, text: str, unclear: list[bool] | None = None) -> None:
        self.text = text
        self.unclear = unclear if unclear is not None else [False] * len(text)

    def __len__(self) -> int:
        return len(self.text)


def _join_masked(pieces: list[_MaskedText], sep: str = " ") -> _MaskedText:
    if not pieces:
        return _MaskedText("", [])
    texts: list[str] = []
    mask: list[bool] = []
    sep_mask = [False] * len(sep)
    for idx, p in enumerate(pieces):
        if idx > 0:
            texts.append(sep)
            mask.extend(sep_mask)
        texts.append(p.text)
        mask.extend(p.unclear)
    return _MaskedText("".join(texts), mask)


def _fold_markup_word(word: str) -> str:
    """Fold case and combining diacritics so accent/case errors are not double-counted as markup errors."""
    text = word.replace(_WRAP_JOIN, "").replace("-", "")
    text = text.replace("ı", "i").replace("ſ", "s")
    decomposed = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return unicodedata.normalize("NFC", stripped).casefold()


def _styled_words(tagged: str) -> list[tuple[str, str]]:
    """(style, folded_word) for every word printed wholly in a style.

    Styles are tracked per character so line-end hyphen joins and words split across two styled runs
    ("<i>bar-ámad-</i>\\n<i>navisán</i>") give the same words whether or not a stage joined them, and
    diacritics/case are folded so a misread accent counts once in character/special metrics rather than
    a second time as a markup error.
    """
    _, plain, spans = parse_tagged_text(tagged)
    styles: list[set[str]] = [set() for _ in plain]
    breaks: set[int] = {k for k, ch in enumerate(plain) if ch in _STYLE_WORD_BREAKS}
    for sp in spans:
        if sp.style in _MARKUP_STYLES:
            for k in range(sp.start, sp.end):
                styles[k].add(sp.style)
        elif sp.style == "superscript":
            breaks.update(range(sp.start, sp.end))
    dropped = {k for m in _LINE_END_HYPHEN.finditer(plain) for k in range(m.start(), m.end())}
    chars = [
        (" " if k in breaks else ch, st)
        for k, (ch, st) in enumerate(zip(plain, styles, strict=False))
        if k not in dropped
    ]
    out: list[tuple[str, str]] = []
    word: list[tuple[str, set[str]]] = []
    for ch, st in [*chars, (" ", set())]:
        if not ch.isspace():
            word.append((ch, st))
            continue
        core = [(c, t) for c, t in word if c not in _WORD_EDGE_PUNCT]
        if core:
            raw = unicodedata.normalize("NFC", "".join(c for c, _ in word).strip(_WORD_EDGE_PUNCT))
            key = _fold_markup_word(raw)
            if key:
                for style in set.intersection(*(t for _, t in core)):
                    out.append((style, key))
        word = []
    return out


def _is_special(ch: str) -> bool:
    """Letters and marks outside ASCII (diacritics, ligatures, non-Latin scripts) and printed signs like `·`."""
    return ch in _SPECIAL_SYMBOLS or (ord(ch) > 127 and unicodedata.category(ch)[0] in {"L", "M"})


def _extract_masked(tagged: str, *, track_unclear: bool, is_cell: bool = False) -> _MaskedText:
    """Build normalized comparison text while tracking `<unclear>` character positions."""
    _, plain, spans = parse_tagged_text(tagged)
    chars = list(plain)
    unclear = [False] * len(plain)
    for sp in spans:
        if sp.style == "small_caps":
            for k in range(sp.start, sp.end):
                chars[k] = plain[k].upper()
        elif track_unclear and sp.style == "unclear":
            for k in range(sp.start, sp.end):
                unclear[k] = True

    # Replace line-end hyphen wraps (`-\n`) with `_WRAP_JOIN`, keeping mid-line hyphens intact.
    text0 = "".join(chars)
    seq_chars: list[str] = []
    seq_unc: list[bool] = []
    pos = 0
    for m in _LINE_END_HYPHEN.finditer(text0):
        for k in range(pos, m.start()):
            seq_chars.append(text0[k])
            seq_unc.append(unclear[k])
        seq_chars.append(_WRAP_JOIN)
        seq_unc.append(any(unclear[m.start() : m.end()]))
        pos = m.end()
    for k in range(pos, len(text0)):
        seq_chars.append(text0[k])
        seq_unc.append(unclear[k])

    # NFC normalize character-by-character while preserving unclear mask alignment.
    # Group base + combining marks so NFC composition keeps any unclear flag on the composed glyph.
    clusters: list[tuple[str, bool]] = []
    for ch, u in zip(seq_chars, seq_unc, strict=False):
        if clusters and unicodedata.combining(ch) > 0:
            prev_s, prev_u = clusters[-1]
            clusters[-1] = (prev_s + ch, prev_u or u)
        else:
            clusters.append((ch, u))

    nfc_chars: list[str] = []
    nfc_unc: list[bool] = []
    for cl_s, cl_u in clusters:
        comp = unicodedata.normalize("NFC", cl_s)
        for c in comp:
            # Expand single-codepoint Unicode vulgar fractions (½, ¼, ¾, …) via standard NFKC so
            # Unicode vulgar fractions compare equal to `<sup>1</sup>/<sub>2</sub>` markup.
            if ord(c) > 127 and unicodedata.category(c) == "No":
                nfkc = unicodedata.normalize("NFKC", c)
                if "\u2044" in nfkc:
                    frac = nfkc.replace("\u2044", "/")
                    if nfc_chars and nfc_chars[-1].isdigit():
                        nfc_chars.append(" ")
                        nfc_unc.append(cl_u)
                    for fc in frac:
                        nfc_chars.append(fc)
                        nfc_unc.append(cl_u)
                    continue
            nfc_chars.append(c)
            nfc_unc.append(cl_u)

    # Collapse whitespace runs to single spaces and drop space before `; : ! ?`.
    ws_chars: list[str] = []
    ws_unc: list[bool] = []
    in_space = False
    space_unc = False
    for ch, u in zip(nfc_chars, nfc_unc, strict=False):
        if ch.isspace():
            in_space = True
            space_unc = space_unc or u
            continue
        if in_space and ws_chars and ch not in ";:!?":
            ws_chars.append(" ")
            ws_unc.append(space_unc)
        in_space = False
        space_unc = False
        ws_chars.append(ch)
        ws_unc.append(u)

    cur_s = "".join(ws_chars)
    cur_u = ws_unc

    def _apply_regex(pattern: re.Pattern[str], repl_str: str, s: str, u: list[bool]) -> tuple[str, list[bool]]:
        out_c: list[str] = []
        out_u: list[bool] = []
        last = 0
        for m in pattern.finditer(s):
            out_c.extend(s[last : m.start()])
            out_u.extend(u[last : m.start()])
            flag = any(u[m.start() : m.end()])
            out_c.extend(repl_str)
            out_u.extend([flag] * len(repl_str))
            last = m.end()
        out_c.extend(s[last:])
        out_u.extend(u[last:])
        return "".join(out_c), out_u

    if is_cell:
        # Prompt instructs stripping decorative leader dots attached to stub labels (`1609 . . .` -> `1609`,
        # `Natives .` -> `Natives`) while keeping standalone nil markers (`...` -> `…`), colonial dittos/quotes
        # (`„` / `”` / `“` == `"`), and digit-range dashes.
        cur_s, cur_u = _apply_regex(_CELL_TRAILING_LEADERS, "", cur_s, cur_u)
        cur_s, cur_u = _apply_regex(_LEADER, "…", cur_s, cur_u)
        cur_s, cur_u = _apply_regex(_DIGIT_RANGE_DASH, "-", cur_s, cur_u)
        cur_s, cur_u = _apply_regex(_CELL_QUOTE_GLYPHS, '"', cur_s, cur_u)
        cur_s, cur_u = _apply_regex(_APOSTROPHE, "'", cur_s, cur_u)
        if cur_s in _DITTO_CELLS:
            cur_s = '"'
            cur_u = [any(cur_u)]
    else:
        cur_s, cur_u = _apply_regex(_LEADER, "…", cur_s, cur_u)
        cur_s, cur_u = _apply_regex(_DIGIT_RANGE_DASH, "-", cur_s, cur_u)
        cur_s, cur_u = _apply_regex(_APOSTROPHE, "'", cur_s, cur_u)
        cur_s, cur_u = _apply_regex(_DOUBLE_QUOTES, '"', cur_s, cur_u)

    return _MaskedText(cur_s, cur_u)


def _prepare(block: dict[str, Any], *, is_ref: bool) -> dict[str, Any]:
    tagged = str(block.get("tagged_text") if block.get("tagged_text") is not None else block.get("text") or "")
    canonical, _, _ = parse_tagged_text(tagged)
    masked = _extract_masked(tagged, track_unclear=is_ref, is_cell=False)
    raw_cells = block.get("cells") or None
    cells = None
    if raw_cells:
        cells = [
            {
                "masked": _extract_masked(str(c.get("text") or ""), track_unclear=is_ref, is_cell=True),
                "colspan": max(1, int(c.get("colspan") or 1)),
                "rowspan": max(1, int(c.get("rowspan") or 1)),
            }
            for c in raw_cells
        ]
    return {
        "type": str(block.get("type") or "body"),
        "tagged": canonical,
        "masked": masked,
        "plain": masked.text.replace(_WRAP_JOIN, ""),
        "spans": _styled_words(tagged),
        "note_label": (str(block["note_label"]).strip() if block.get("note_label") else None),
        "continues_from_prev": bool(block.get("continues_from_prev")),
        "continues_to_next": bool(block.get("continues_to_next")),
        "cells": cells,
    }


def candidate_blocks(output_doc: dict[str, Any], *, page_number: int, page_count: int) -> list[dict[str, Any]]:
    """Turn a stored candidate output into normalized blocks with today's normalizer.

    `wire` is a raw model page (re-normalized here, so normalizer regressions show up). `blocks` is a
    page already processed by later pipeline stages, used to measure what those stages add.
    """
    if "blocks" in output_doc:
        return list(output_doc["blocks"])
    if "wire" not in output_doc:
        raise ValueError("Exam candidate output must hold a raw model `wire` page or processed `blocks`")
    _, blocks = normalize_wire_page(
        output_doc["wire"], page_number=page_number, page_count=page_count, source_page_sha256=""
    )
    return blocks


def _expand_single_table(row_blocks: list[dict[str, Any]]) -> list[list[_MaskedText]]:
    """Expand `colspan` and `rowspan` into a 2D logical cell grid for one contiguous table."""
    if not row_blocks:
        return []
    # Estimate target table width from rows without active rowspans to prune redundant empty shadow cells.
    widths = [sum(c["colspan"] for c in (b["cells"] or [])) for b in row_blocks if b["cells"]]
    modal_width = Counter(widths).most_common(1)[0][0] if widths else 0

    active: dict[int, int] = {}  # col -> remaining rows occupied below
    grid: list[list[_MaskedText]] = []
    for b in row_blocks:
        cells = b["cells"]
        if not cells:
            grid.append([b["masked"]])
            active = {c: rem - 1 for c, rem in active.items() if rem > 1}
            continue

        # Prune redundant empty shadow placeholders emitted directly beneath an active rowspan.
        raw_span_sum = sum(c["colspan"] for c in cells)
        if active and modal_width and raw_span_sum == modal_width:
            pruned: list[dict[str, Any]] = []
            col_cursor = 0
            for c in cells:
                if col_cursor in active and c["colspan"] == 1 and c["rowspan"] == 1 and c["masked"].text == "":
                    col_cursor += 1
                    continue
                pruned.append(c)
                col_cursor += c["colspan"]
            cells = pruned

        row_out: list[_MaskedText] = []
        col = 0
        next_active: dict[int, int] = {}
        for c in cells:
            while col in active:
                row_out.append(_MaskedText("", []))
                if active[col] > 1:
                    next_active[col] = active[col] - 1
                col += 1
            cs, rs = c["colspan"], c["rowspan"]
            row_out.append(c["masked"])
            if rs > 1:
                next_active[col] = rs - 1
            for dc in range(1, cs):
                row_out.append(_MaskedText("", []))
                if rs > 1:
                    next_active[col + dc] = rs - 1
            col += cs
        while col in active:
            row_out.append(_MaskedText("", []))
            if active[col] > 1:
                next_active[col] = active[col] - 1
            col += 1
        grid.append(row_out)
        active = next_active
    return grid


def _table_rows(blocks: list[dict[str, Any]]) -> list[list[_MaskedText]]:
    """Expand each contiguous run of `table_row` blocks into 2D grid rows, splitting adjacent distinct sub-tables."""
    rows: list[list[_MaskedText]] = []
    run: list[dict[str, Any]] = []
    run_width: int | None = None
    active_rem: dict[int, int] = {}
    for b in blocks:
        if b["type"] != "table_row":
            if run:
                rows.extend(_expand_single_table(run))
                run, run_width, active_rem = [], None, {}
            continue
        cells = b["cells"] or []
        span_w = sum(c["colspan"] for c in cells) if cells else 1
        if run and not active_rem and run_width is not None and span_w != run_width:
            rows.extend(_expand_single_table(run))
            run, run_width, active_rem = [], None, {}
        run.append(b)
        if not active_rem:
            run_width = span_w
        # Track active rowspans roughly so multi-row spanned headers are never split mid-span.
        next_rem = {col: rem - 1 for col, rem in active_rem.items() if rem > 1}
        col = 0
        for c in cells:
            while col in active_rem:
                col += 1
            if c["rowspan"] > 1:
                for dc in range(c["colspan"]):
                    next_rem[col + dc] = c["rowspan"] - 1
            col += c["colspan"]
        active_rem = next_rem
    if run:
        rows.extend(_expand_single_table(run))
    return rows


def _block_stream_masked(b: dict[str, Any]) -> _MaskedText:
    # A table row's reading is its cell text; cell boundaries and blank cells are layout, scored by the table
    # metrics. Joining with " | " charged every extra or missing blank cell again as character errors (D19).
    if b["cells"]:
        return _join_masked([c["masked"] for c in b["cells"] if c["masked"].text.strip()], " ")
    return b["masked"]


def _is_wrap_equiv(r_seg: str, h_seg: str) -> bool:
    """True when an alignment opcode is purely a line-end hyphen wrap join (`-\\n` vs `-` or ``)."""
    if r_seg == _WRAP_JOIN and h_seg in ("", "-", _WRAP_JOIN):
        return True
    return bool(h_seg == _WRAP_JOIN and r_seg in ("", "-", _WRAP_JOIN))


def _char_alignment(ref: _MaskedText, hyp: _MaskedText) -> tuple[int, int, int]:
    """Return (edits, special-character edits, special characters the candidate invented)."""
    r_txt, r_unc = ref.text, ref.unclear
    h_txt = hyp.text
    edits = special = invented = 0
    sm = difflib.SequenceMatcher(None, r_txt, h_txt, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        r_seg, h_seg = r_txt[i1:i2], h_txt[j1:j2]
        if _is_wrap_equiv(r_seg, h_seg):
            continue

        # Reference `<unclear>` spans represent genuinely ambiguous glyphs on the scan witness: do not
        # penalize plausible readings of those positions, while charging any excess hallucinated length.
        r_real_idx = [k for k in range(i1, i2) if r_txt[k] != _WRAP_JOIN]
        if r_real_idx and all(r_unc[k] for k in r_real_idx):
            h_real = [ch for ch in h_seg if ch != _WRAP_JOIN]
            excess = max(0, len(h_real) - (len(r_real_idx) + 1))
            if excess == 0:
                continue

        r_certain_chars = [r_txt[k] for k in range(i1, i2) if r_txt[k] != _WRAP_JOIN and not r_unc[k]]
        r_any_chars = [r_txt[k] for k in range(i1, i2) if r_txt[k] != _WRAP_JOIN]
        h_chars = [ch for ch in h_seg if ch != _WRAP_JOIN]
        if len(r_certain_chars) == len(r_any_chars):
            edits += max(len(r_certain_chars), len(h_chars))
            ref_sp = sum(1 for ch in r_certain_chars if _is_special(ch))
            hyp_sp = sum(1 for ch in h_chars if _is_special(ch))
            special += max(ref_sp, hyp_sp)
            invented += max(0, hyp_sp - ref_sp)
        else:
            # Mixed span containing both unclear and certain characters: forgive up to unclear count.
            n_unc = len(r_any_chars) - len(r_certain_chars)
            eff_h = max(0, len(h_chars) - n_unc)
            edits += max(len(r_certain_chars), eff_h)
            ref_sp = sum(1 for ch in r_certain_chars if _is_special(ch))
            unc_sp = sum(1 for k in range(i1, i2) if r_txt[k] != _WRAP_JOIN and r_unc[k] and _is_special(r_txt[k]))
            hyp_sp = max(0, sum(1 for ch in h_chars if _is_special(ch)) - unc_sp)
            special += max(ref_sp, hyp_sp)
            invented += max(0, hyp_sp - ref_sp)
    return edits, special, invented


def _order_free_alignment(ref_pieces: list[_MaskedText], cand: _MaskedText) -> tuple[int, int, int]:
    """Edits when order does not matter: each reference piece is matched wherever it sits in the
    candidate text (so notes read across instead of down, or two notes printed on one line and read as
    one block, cost nothing); unmatched characters on either side count as errors."""
    cand_text = cand.text
    used = [False] * len(cand_text)
    edits = special = 0
    for piece in sorted(ref_pieces, key=len, reverse=True):
        p_txt, p_unc = piece.text, piece.unclear
        available = "".join("\0" if u else ch for ch, u in zip(cand_text, used, strict=False))
        sm = difflib.SequenceMatcher(None, p_txt, available, autojunk=False)
        matched = [False] * len(p_txt)
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op == "equal":
                for k in range(i2 - i1):
                    matched[i1 + k] = True
                    used[j1 + k] = True
            elif _is_wrap_equiv(p_txt[i1:i2], available[j1:j2]):
                for k in range(i1, i2):
                    matched[k] = True
                for k in range(j1, j2):
                    used[k] = True
            else:
                r_real = [k for k in range(i1, i2) if p_txt[k] != _WRAP_JOIN]
                if r_real and all(p_unc[k] for k in r_real) and (j2 - j1) <= len(r_real) + 1:
                    for k in range(i1, i2):
                        matched[k] = True
                    for k in range(j1, j2):
                        if available[k] != "\0":
                            used[k] = True
        for k, (ch, ok) in enumerate(zip(p_txt, matched, strict=False)):
            if not ok and ch != _WRAP_JOIN and not p_unc[k]:
                edits += 1
                if _is_special(ch):
                    special += 1
    for ch, ok in zip(cand_text, used, strict=False):
        if not ok and not ch.isspace() and ch != _WRAP_JOIN:
            edits += 1
    invented = sum(
        1 for ch, ok in zip(cand_text, used, strict=False) if not ok and ch != _WRAP_JOIN and _is_special(ch)
    )
    return edits, special + invented, invented


def _coverage(ref: str, hyp: str) -> float:
    if not ref:
        return 0.0
    if ref == hyp:
        return 1.0
    if len(hyp) < len(ref) * 0.5:
        return 0.0
    sm = difflib.SequenceMatcher(None, ref, hyp, autojunk=False)
    return sum(m.size for m in sm.get_matching_blocks()) / len(ref)


def _match_blocks(
    ref: list[dict[str, Any]], cand: list[dict[str, Any]]
) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
    """For each transcribed reference block, the candidate block holding most of its text (or None)."""
    out: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    cand_texts = [(c, c["plain"], Counter(c["plain"])) for c in cand if c["type"] not in {"scanner_residue", "noise"}]
    for r in ref:
        r_text = r["plain"]
        if not r_text and r["type"] != "illustration":
            continue
        r_len = len(r_text)
        r_bag: Counter[str] = Counter(r_text) if r["type"] != "illustration" else Counter()
        best, best_cov = None, 0.0
        for c, c_text, c_bag in cand_texts:
            if r["type"] == "illustration":
                cov = 1.0 if c["type"] == "illustration" else 0.0
            elif r_text == c_text:
                cov = 1.0
            else:
                threshold = max(0.5, best_cov)
                if len(c_text) < r_len * threshold:
                    continue
                # Any common subsequence is bounded above by multiset character intersection.
                shared = sum(cnt if cnt <= c_bag[ch] else c_bag[ch] for ch, cnt in r_bag.items())
                if shared < r_len * threshold:
                    continue
                cov = _coverage(r_text, c_text)
            if cov > best_cov:
                best, best_cov = c, cov
                if best_cov >= 1.0:
                    break
        out.append((r, best if best_cov >= 0.5 else None))
    return out


def _stream_pieces_paired(
    ref: list[dict[str, Any]],
    cand: list[dict[str, Any]],
    pairs: list[tuple[dict[str, Any], dict[str, Any] | None]],
) -> tuple[dict[str, list[_MaskedText]], dict[str, list[_MaskedText]]]:
    """Assign blocks to comparison streams without double-counting block-type misclassifications.

    When a candidate block uniquely transcribes a reference block (>= 0.6双向 text match) whose type belongs
    to another stream (e.g. a table-foot `Note.—` typed as `footnote` instead of `body`, or a `margin_note`
    typed as `body`), `block_type_error_rate` records the classification error once while character reading
    compares the block inside its matched reference stream rather than charging both a full deletion and a
    full insertion.
    """
    ref_streams: dict[str, list[_MaskedText]] = {}
    for r in ref:
        if r["type"] in _NOT_TRANSCRIBED:
            continue
        ref_streams.setdefault(_STREAMS.get(r["type"], "main"), []).append(_block_stream_masked(r))

    # Map candidate object id -> matched reference stream only when the candidate block is chiefly that
    # single reference block (avoiding merged multi-block candidates stealing surrounding text across streams).
    cand_ref_matches: dict[int, list[dict[str, Any]]] = {}
    for r, c in pairs:
        if c is not None and r["type"] not in _NOT_TRANSCRIBED and c["type"] not in _NOT_TRANSCRIBED:
            cand_ref_matches.setdefault(id(c), []).append(r)

    cand_stream_override: dict[int, str] = {}
    for c in cand:
        if c["type"] in _NOT_TRANSCRIBED:
            continue
        matched_refs = cand_ref_matches.get(id(c), [])
        if len(matched_refs) == 1:
            r = matched_refs[0]
            r_stream = _STREAMS.get(r["type"], "main")
            c_stream = _STREAMS.get(c["type"], "main")
            if r_stream != c_stream and _coverage(c["plain"], r["plain"]) >= 0.6:
                cand_stream_override[id(c)] = r_stream

    cand_streams: dict[str, list[_MaskedText]] = {}
    for c in cand:
        if c["type"] in _NOT_TRANSCRIBED:
            continue
        stream = cand_stream_override.get(id(c), _STREAMS.get(c["type"], "main"))
        cand_streams.setdefault(stream, []).append(_block_stream_masked(c))

    return ref_streams, cand_streams


def _markup_words(blocks: list[dict[str, Any]]) -> Counter:
    return Counter(
        sp for b in blocks if b["type"] not in _NOT_TRANSCRIBED for sp in b["spans"] if sp[0] in _MARKUP_STYLES
    )


def _footnote_links(blocks: list[dict[str, Any]]) -> set[str]:
    callouts: set[str] = set()
    for b in blocks:
        if b["type"] not in {"footnote", "margin_note", "running_header", "folio"}:
            callouts.update(m.strip() for m in extract_inline_markers(b["tagged"]) if m.strip())
    labels = {b["note_label"] for b in blocks if b["type"] == "footnote" and b["note_label"]}
    return callouts & labels


def _cells_equal(r_cell: _MaskedText | None, c_cell: _MaskedText | None) -> bool:
    if r_cell is None or c_cell is None:
        return r_cell is None and c_cell is None
    if r_cell.text == c_cell.text:
        return True
    if not any(r_cell.unclear) and _WRAP_JOIN not in r_cell.text and _WRAP_JOIN not in c_cell.text:
        return False
    return _char_alignment(r_cell, c_cell)[0] == 0


def _is_numeric_cell(cell: _MaskedText | None) -> bool:
    return bool(cell is not None and _HAS_DIGIT.search(cell.text))


def _row_pair_stats(a: list[_MaskedText], b: list[_MaskedText]) -> tuple[int, int, int, int]:
    """Return (wrong_cells, width, wrong_numeric_cells, numeric_positions) when aligning row `a` to row `b`."""
    width = max(len(a), len(b))
    err = n_err = n_pos = 0
    for x in range(width):
        ac = a[x] if x < len(a) else None
        bc = b[x] if x < len(b) else None
        same = _cells_equal(ac, bc)
        if not same:
            err += 1
        if _is_numeric_cell(ac) or _is_numeric_cell(bc):
            n_pos += 1
            if not same:
                n_err += 1
    return err, width, n_err, n_pos


def _table_cell_errors(
    ref_rows: list[list[_MaskedText]], cand_rows: list[list[_MaskedText]]
) -> tuple[int, int, int, int]:
    """Return (wrong cells, cell positions, wrong numeric cells, numeric cell positions).

    Aligns 2D rows by minimum-cell-error dynamic programming (Needleman–Wunsch) rather than exact
    serialized row equality so a merged or split subheader row is charged once at that row instead of
    cascading a 1-row shift across all subsequent data rows.
    """
    m, n = len(ref_rows), len(cand_rows)
    if m == 0 and n == 0:
        return 0, 0, 0, 0

    del_stats = [_row_pair_stats(a, []) for a in ref_rows]
    ins_stats = [_row_pair_stats([], b) for b in cand_rows]

    # dp[i][j] holds (errors, num_errors, positions, num_positions) for ref_rows[:i] vs cand_rows[:j].
    dp: list[list[tuple[int, int, int, int]]] = [[(0, 0, 0, 0)] * (n + 1) for _ in range(m + 1)]
    for i in range(1, m + 1):
        pe, pne, pp, pnp = dp[i - 1][0]
        de, dw, dne, dnp = del_stats[i - 1]
        dp[i][0] = (pe + de, pne + dne, pp + dw, pnp + dnp)
    for j in range(1, n + 1):
        pe, pne, pp, pnp = dp[0][j - 1]
        ie, iw, ine, inp = ins_stats[j - 1]
        dp[0][j] = (pe + ie, pne + ine, pp + iw, pnp + inp)

    for i in range(1, m + 1):
        a = ref_rows[i - 1]
        de, dw, dne, dnp = del_stats[i - 1]
        prev_row = dp[i - 1]
        cur_row = dp[i]
        for j in range(1, n + 1):
            se, sw, sne, snp = _row_pair_stats(a, cand_rows[j - 1])
            pe, pne, pp, pnp = prev_row[j - 1]
            best = (pe + se, pne + sne, pp + sw, pnp + snp)

            ue, une, up, unp = prev_row[j]
            cand_del = (ue + de, une + dne, up + dw, unp + dnp)
            if cand_del < best:
                best = cand_del

            le, lne, lp, lnp = cur_row[j - 1]
            ie, iw, ine, inp = ins_stats[j - 1]
            cand_ins = (le + ie, lne + ine, lp + iw, lnp + inp)
            if cand_ins < best:
                best = cand_ins

            cur_row[j] = best

    errors, num_errors, positions, num_positions = dp[m][n]
    return errors, positions, num_errors, num_positions


def score_page(reference_blocks: list[dict[str, Any]], candidate: list[dict[str, Any]]) -> dict[str, list[int]]:
    """Score one page. Returns {metric: [errors, denominator]}."""
    ref = [_prepare(b, is_ref=True) for b in reference_blocks]
    cand = [_prepare(b, is_ref=False) for b in candidate]

    pairs = _match_blocks(ref, cand)
    ref_pieces, cand_pieces = _stream_pieces_paired(ref, cand, pairs)

    edits = special_edits = ref_chars = ref_special = invented_special = 0
    for name in set(ref_pieces) | set(cand_pieces):
        r_list = ref_pieces.get(name, [])
        c_list = cand_pieces.get(name, [])
        r_joined = _join_masked(r_list, " ")
        h_joined = _join_masked(c_list, " ")
        if name in _ORDER_FREE_STREAMS:
            e, s, inv = _order_free_alignment(r_list, h_joined)
        else:
            e, s, inv = _char_alignment(r_joined, h_joined)
        edits, special_edits, invented_special = edits + e, special_edits + s, invented_special + inv
        ref_chars += sum(
            1 for ch, u in zip(r_joined.text, r_joined.unclear, strict=False) if ch != _WRAP_JOIN and not u
        )
        ref_special += sum(
            1
            for ch, u in zip(r_joined.text, r_joined.unclear, strict=False)
            if ch != _WRAP_JOIN and not u and _is_special(ch)
        )

    ref_marks = _markup_words(ref)
    cand_marks = _markup_words(cand)
    markup_errors = max(sum((ref_marks - cand_marks).values()), sum((cand_marks - ref_marks).values()))

    ref_links, cand_links = _footnote_links(ref), _footnote_links(cand)
    link_errors = len(ref_links ^ cand_links)

    type_errors = sum(1 for r, c in pairs if c is None or c["type"] != r["type"])
    join_errors = join_total = 0
    for r, c in pairs:
        for flag in ("continues_from_prev", "continues_to_next"):
            said = bool(c and c[flag])
            if r[flag] or said:
                join_total += 1
            if r[flag] != said:
                join_errors += 1

    cell_errors, cell_positions, num_cell_errors, num_cell_positions = _table_cell_errors(
        _table_rows(ref), _table_rows(cand)
    )
    return {
        "character_error_rate": [edits, ref_chars],
        "special_character_error_rate": [special_edits, ref_special + invented_special],
        "markup_error_rate": [markup_errors, max(sum(ref_marks.values()), sum(cand_marks.values()))],
        "footnote_link_error_rate": [link_errors, len(ref_links | cand_links)],
        "join_error_rate": [join_errors, join_total],
        "block_type_error_rate": [type_errors, len(pairs)],
        "table_cell_error_rate": [cell_errors, cell_positions],
        "table_numeric_cell_error_rate": [num_cell_errors, num_cell_positions],
    }


def load_exam(exam_dir: Path) -> dict[str, Any]:
    manifest = json.loads((exam_dir / "exam.json").read_text(encoding="utf-8"))
    if manifest.get("version") != EXAM_VERSION:
        raise ValueError(f"{exam_dir / 'exam.json'}: expected version {EXAM_VERSION}")
    seen: set[str] = set()
    for page in manifest["pages"]:
        if page["id"] in seen:
            raise ValueError(f"Duplicate exam page id {page['id']}")
        seen.add(page["id"])
        if page.get("set") not in EXAM_SETS:
            raise ValueError(f"Exam page {page['id']} must be in one of {EXAM_SETS}")
        bad = set(page["classes"]) - set(HARD_CLASSES)
        if bad or not page["classes"]:
            raise ValueError(f"Exam page {page['id']} has unknown or no classes: {sorted(bad)}")
        ref = load_reference(exam_dir, page)
        if ref["status"] not in REFERENCE_STATUSES:
            raise ValueError(f"Exam reference {page['id']} has status {ref['status']!r}")
    return manifest


def load_reference(exam_dir: Path, page: dict[str, Any]) -> dict[str, Any]:
    ref = json.loads((exam_dir / page["reference"]).read_text(encoding="utf-8"))
    if ref.get("id") != page["id"]:
        raise ValueError(f"Reference file {page['reference']} is for {ref.get('id')!r}, not {page['id']!r}")
    problems = layout_problems(ref)
    if problems:
        raise ValueError(f"Reference file {page['reference']}: {'; '.join(problems)}")
    return ref


def _aggregate(pages: list[dict[str, Any]], per_page: dict[str, dict[str, list[int]]]) -> dict[str, dict[str, Any]]:
    by_class: dict[str, dict[str, Any]] = {}
    for cls in HARD_CLASSES:
        ids = [p for p in (pg["id"] for pg in pages if cls in pg["classes"]) if p in per_page]
        sums = {m: [sum(per_page[i][m][0] for i in ids), sum(per_page[i][m][1] for i in ids)] for m in METRICS}
        by_class[cls] = {
            "pages_scored": len(ids),
            "pages_in_exam": sum(1 for p in pages if cls in p["classes"]),
            "metrics": {
                m: {"errors": e, "out_of": d, "rate": round(e / d, 6) if d else None} for m, (e, d) in sums.items()
            },
        }
    return by_class


def _label_wrap_sentinels(raw_text: str, resolved_text: str) -> str:
    if _WRAP_JOIN not in raw_text:
        return raw_text
    out: list[str] = []
    sm = difflib.SequenceMatcher(None, raw_text, resolved_text, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        r_seg, s_seg = raw_text[i1:i2], resolved_text[j1:j2]
        if op == "equal":
            out.append(r_seg)
        elif r_seg == _WRAP_JOIN:
            out.append(_WRAP_KEEP if "-" in s_seg else _WRAP_DROP)
        else:
            for ch in r_seg:
                out.append((_WRAP_KEEP if "-" in s_seg else _WRAP_DROP) if ch == _WRAP_JOIN else ch)
    return "".join(out)


def _prepare_wrap_streams(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    norm = [
        {
            **b,
            "block_id": str(b.get("block_id") or f"b{idx}"),
            "page_number": int(b.get("page_number") or 1),
            "type": str(b.get("type") or "body"),
            "tagged_text": str(b.get("tagged_text") if b.get("tagged_text") is not None else b.get("text") or ""),
        }
        for idx, b in enumerate(blocks)
    ]
    resolved, _ = resolve_book_line_wraps(norm)
    raw_prep = [_prepare(b, is_ref=False) for b in norm]
    res_prep = [_prepare(b, is_ref=False) for b in resolved]
    for rp, sp in zip(raw_prep, res_prep, strict=False):
        r_m = _block_stream_masked(rp)
        s_m = _block_stream_masked(sp)
        rp["wrap_labeled"] = _label_wrap_sentinels(r_m.text, s_m.text)
    return raw_prep


def _score_line_wrap_hyphens(
    reference_blocks: list[dict[str, Any]], candidate: list[dict[str, Any]]
) -> tuple[int, int]:
    """Return `(mismatches, total_wrap_sites)` comparing resolved `-` vs `""` at `-\\n` wrap sites."""
    ref = _prepare_wrap_streams(reference_blocks)
    cand = _prepare_wrap_streams(candidate)
    pairs = _match_blocks(ref, cand)
    ref_pieces, cand_pieces = _stream_pieces_paired(
        [{**r, "masked": _MaskedText(r["wrap_labeled"]), "cells": None} for r in ref],
        [{**c, "masked": _MaskedText(c["wrap_labeled"]), "cells": None} for c in cand],
        pairs,
    )
    mismatches = total = 0
    sentinels = (_WRAP_KEEP, _WRAP_DROP)
    allowed = ("", "-", _WRAP_KEEP, _WRAP_DROP)
    for name in set(ref_pieces) | set(cand_pieces):
        r_txt = _join_masked(ref_pieces.get(name, []), " ").text
        h_txt = _join_masked(cand_pieces.get(name, []), " ").text
        if not any(s in r_txt or s in h_txt for s in sentinels):
            continue
        sm = difflib.SequenceMatcher(None, r_txt, h_txt, autojunk=False)
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            r_seg, h_seg = r_txt[i1:i2], h_txt[j1:j2]
            if op == "equal":
                total += sum(1 for ch in r_seg if ch in sentinels)
            elif r_seg in allowed and h_seg in allowed and (r_seg in sentinels or h_seg in sentinels):
                total += 1
                if (r_seg in ("-", _WRAP_KEEP)) != (h_seg in ("-", _WRAP_KEEP)):
                    mismatches += 1
    return mismatches, total


def score_candidate(exam_dir: Path, candidate: str) -> dict[str, Any]:
    """Score every exam page that has a stored output for `candidate`; list the pages that do not."""
    manifest = load_exam(exam_dir)
    out_dir = exam_dir / "outputs" / candidate
    per_page: dict[str, dict[str, list[int]]] = {}
    missing: list[str] = []
    wrap_mismatches = wrap_total = 0
    for page in manifest["pages"]:
        out_path = out_dir / f"{page['id']}.json"
        if not out_path.is_file():
            missing.append(page["id"])
            continue
        ref = load_reference(exam_dir, page)
        blocks = candidate_blocks(
            json.loads(out_path.read_text(encoding="utf-8")),
            page_number=int(page["scan"]["page"]),
            page_count=int(page["scan"]["page_count"]),
        )
        per_page[page["id"]] = best_layout_scores(ref, blocks, score_page)
        wm, wt = _score_line_wrap_hyphens(ref["blocks"], blocks)
        wrap_mismatches += wm
        wrap_total += wt

    return {
        "version": "exam-scorecard-v1",
        "candidate": candidate,
        "pages_total": len(manifest["pages"]),
        "pages_scored": len(per_page),
        "pages_without_output": missing,
        "reference_status_counts": dict(Counter(load_reference(exam_dir, p)["status"] for p in manifest["pages"])),
        "line_wrap_hyphen_count": wrap_total,
        "line_wrap_hyphen_mismatch_rate": round(wrap_mismatches / wrap_total, 6) if wrap_total else None,
        "by_class": _aggregate(manifest["pages"], per_page),
        "by_set": {
            name: _aggregate([p for p in manifest["pages"] if p["set"] == name], per_page) for name in EXAM_SETS
        },
        "by_page": per_page,
    }


def find_regressions(scorecard: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    """Plain-language list of every class/metric that got worse than the committed baseline."""
    problems: list[str] = []
    if scorecard["candidate"] != baseline["candidate"]:
        problems.append(f"scorecard is for {scorecard['candidate']!r} but baseline is for {baseline['candidate']!r}")
    lost = sorted(set(baseline.get("by_page", {})) - set(scorecard.get("by_page", {})))
    if lost:
        problems.append(f"pages scored in the baseline are no longer scored: {lost}")
    for cls, base in baseline["by_class"].items():
        now = scorecard["by_class"].get(cls)
        if now is None:
            problems.append(f"class {cls} disappeared from the scorecard")
            continue
        for metric, b in base["metrics"].items():
            n = now["metrics"].get(metric)
            if b["rate"] is None:
                continue
            if n is None or n["rate"] is None or n["rate"] > b["rate"] + _TOLERANCE:
                problems.append(f"{cls}: {metric} worsened from {b['rate']} to {n['rate'] if n else None}")
    return problems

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


_LINE_END_HYPHEN = re.compile(r"-[ \t]*\n[ \t]*")
_LETTER_HYPHEN = re.compile(r"(?<=[^\W\d_])-(?=[^\W\d_])")


def _hyphen_free(text: str) -> str:
    """Hyphenation is not scored: a line-end hyphen and a hyphen between two letters compare equal to no
    hyphen, so "neces-\nsities", "necessities", "bar-ámad-\nnavisán" and "bar-ámad-navisán" all match
    their joined forms. Hyphens between digits (ranges such as 1905-06) are still compared."""
    return _LETTER_HYPHEN.sub("", _LINE_END_HYPHEN.sub("", text))


_SPACE_BEFORE_PUNCT = re.compile(r"\s+([;:!?])")
_LEADER = re.compile(r"(?:\.\s?){3,}|…+")
_WORD_EDGE_PUNCT = ".,;:!?()[]{}'\"‘’“”—–-|"


def _norm(text: str) -> str:
    """Comparison form: NFC, one space between words, no space before ; : ! ? and one `…` per leader run.

    A compositor's space before `;` or `:`, and how many dots a leader row has, are layout rather than
    reading, and reference adjudicators recorded them inconsistently, so both are ignored here.
    """
    collapsed = " ".join(unicodedata.normalize("NFC", text).split())
    return _LEADER.sub("…", _SPACE_BEFORE_PUNCT.sub(r"\1", collapsed))


def _styled_words(tagged: str) -> list[tuple[str, str]]:
    """(style, word) for every word printed wholly in a style, compared word by word so a misread letter
    inside a long italic run counts once as a reading error, not again as a markup error for the run.

    Styles are tracked per character so line-end hyphen joins and words split across two styled runs
    ("<i>bar-ámad-</i>\n<i>navisán</i>") give the same words whether or not a stage joined them."""
    _, plain, spans = parse_tagged_text(tagged)
    styles: list[set[str]] = [set() for _ in plain]
    for sp in spans:
        if sp.style in _MARKUP_STYLES:
            for k in range(sp.start, sp.end):
                styles[k].add(sp.style)
    dropped = {k for m in _LINE_END_HYPHEN.finditer(plain) for k in range(m.start(), m.end())}
    chars = [(ch, st) for k, (ch, st) in enumerate(zip(plain, styles)) if k not in dropped]
    out: list[tuple[str, str]] = []
    word: list[tuple[str, set[str]]] = []
    for ch, st in [*chars, (" ", set())]:
        if not ch.isspace():
            word.append((ch, st))
            continue
        core = [(c, t) for c, t in word if c not in _WORD_EDGE_PUNCT]
        if core:
            text = _hyphen_free(unicodedata.normalize("NFC", "".join(c for c, _ in word).strip(_WORD_EDGE_PUNCT)))
            for style in set.intersection(*(t for _, t in core)):
                out.append((style, text))
        word = []
    return out


def _is_special(ch: str) -> bool:
    """Letters and marks outside ASCII: diacritics, ligatures (æ, ſ), and non-Latin scripts."""
    return ord(ch) > 127 and unicodedata.category(ch)[0] in {"L", "M"}


def _plain_for_comparison(tagged: str) -> str:
    """Plain text with small capitals upper-cased: `<sc>Roman</sc>` and `ROMAN` are the same print.
    Whether the small-caps style itself was captured is scored by the markup metric."""
    _, plain, spans = parse_tagged_text(tagged)
    chars = list(plain)
    for s in spans:
        if s.style == "small_caps":
            chars[s.start : s.end] = plain[s.start : s.end].upper()
    return _hyphen_free("".join(chars))


def _prepare(block: dict[str, Any]) -> dict[str, Any]:
    tagged = str(block.get("tagged_text") if block.get("tagged_text") is not None else block.get("text") or "")
    canonical, _, spans = parse_tagged_text(tagged)
    plain = _plain_for_comparison(tagged)
    cells = block.get("cells") or None
    return {
        "type": str(block.get("type") or "body"),
        "tagged": canonical,
        "plain": plain,
        "spans": _styled_words(tagged),
        "note_label": (str(block["note_label"]).strip() if block.get("note_label") else None),
        "continues_from_prev": bool(block.get("continues_from_prev")),
        "continues_to_next": bool(block.get("continues_to_next")),
        "cells": [_norm(_plain_for_comparison(str(c.get("text") or ""))) for c in cells] if cells else None,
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


def _stream_pieces(blocks: list[dict[str, Any]]) -> dict[str, list[str]]:
    streams: dict[str, list[str]] = {}
    for b in blocks:
        if b["type"] in _NOT_TRANSCRIBED:
            continue
        text = " | ".join(b["cells"]) if b["cells"] else _norm(b["plain"])
        streams.setdefault(_STREAMS.get(b["type"], "main"), []).append(text)
    return streams


def _stream_texts(blocks: list[dict[str, Any]]) -> dict[str, str]:
    return {k: " ".join(v) for k, v in _stream_pieces(blocks).items()}


def _order_free_alignment(ref_pieces: list[str], cand_text: str) -> tuple[int, int, int]:
    """Edits when order does not matter: each reference piece is matched wherever it sits in the
    candidate text (so notes read across instead of down, or two notes printed on one line and read as
    one block, cost nothing); unmatched characters on either side count as errors."""
    used = [False] * len(cand_text)
    edits = special = 0
    # Longest pieces first, and each candidate character can be credited to one piece only, so a missing
    # note cannot borrow the characters of a similar-looking note that was read.
    for piece in sorted(ref_pieces, key=len, reverse=True):
        available = "".join("\0" if u else ch for ch, u in zip(cand_text, used))
        sm = difflib.SequenceMatcher(None, piece, available, autojunk=False)
        matched = [False] * len(piece)
        for m in sm.get_matching_blocks():
            for k in range(m.size):
                matched[m.a + k] = True
                used[m.b + k] = True
        edits += matched.count(False)
        special += sum(1 for ch, ok in zip(piece, matched) if not ok and _is_special(ch))
    edits += sum(1 for ch, ok in zip(cand_text, used) if not ok and not ch.isspace())
    invented = sum(1 for ch, ok in zip(cand_text, used) if not ok and _is_special(ch))
    return edits, special + invented, invented


def _char_alignment(ref: str, hyp: str) -> tuple[int, int, int]:
    """Return (edits, special-character edits, special characters the candidate invented)."""
    edits = special = invented = 0
    sm = difflib.SequenceMatcher(None, ref, hyp, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        edits += max(i2 - i1, j2 - j1)
        ref_sp = sum(1 for ch in ref[i1:i2] if _is_special(ch))
        hyp_sp = sum(1 for ch in hyp[j1:j2] if _is_special(ch))
        special += max(ref_sp, hyp_sp)
        invented += max(0, hyp_sp - ref_sp)
    return edits, special, invented


def _coverage(ref: str, hyp: str) -> float:
    if not ref:
        return 0.0
    sm = difflib.SequenceMatcher(None, ref, hyp, autojunk=False)
    return sum(m.size for m in sm.get_matching_blocks()) / len(ref)


def _match_blocks(
    ref: list[dict[str, Any]], cand: list[dict[str, Any]]
) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
    """For each transcribed reference block, the candidate block holding most of its text (or None)."""
    out: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    cand_texts = [(c, _norm(c["plain"])) for c in cand if c["type"] not in {"scanner_residue", "noise"}]
    for r in ref:
        r_text = _norm(r["plain"])
        if not r_text and r["type"] != "illustration":
            continue
        best, best_cov = None, 0.0
        for c, c_text in cand_texts:
            if r["type"] == "illustration":
                cov = 1.0 if c["type"] == "illustration" else 0.0
            else:
                cov = _coverage(r_text, c_text)
            if cov > best_cov:
                best, best_cov = c, cov
        out.append((r, best if best_cov >= 0.5 else None))
    return out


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


def _table_rows(blocks: list[dict[str, Any]]) -> list[list[str]]:
    return [b["cells"] or [_norm(b["plain"])] for b in blocks if b["type"] == "table_row"]


def _table_cell_errors(ref_rows: list[list[str]], cand_rows: list[list[str]]) -> tuple[int, int]:
    """Return (wrong cells, cell positions compared). Positions include cells the candidate invented,
    so the rate never exceeds 1."""
    errors = positions = 0
    sm = difflib.SequenceMatcher(
        None, [" | ".join(r) for r in ref_rows], [" | ".join(r) for r in cand_rows], autojunk=False
    )
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            positions += sum(len(r) for r in ref_rows[i1:i2])
            continue
        rr, cr = ref_rows[i1:i2], cand_rows[j1:j2]
        for k in range(max(len(rr), len(cr))):
            a = rr[k] if k < len(rr) else []
            b = cr[k] if k < len(cr) else []
            positions += max(len(a), len(b))
            errors += sum(
                1
                for x in range(max(len(a), len(b)))
                if (a[x] if x < len(a) else None) != (b[x] if x < len(b) else None)
            )
    return errors, positions


def score_page(reference_blocks: list[dict[str, Any]], candidate: list[dict[str, Any]]) -> dict[str, list[int]]:
    """Score one page. Returns {metric: [errors, denominator]}."""
    ref = [_prepare(b) for b in reference_blocks]
    cand = [_prepare(b) for b in candidate]

    ref_pieces, cand_pieces = _stream_pieces(ref), _stream_pieces(cand)
    edits = special_edits = ref_chars = ref_special = invented_special = 0
    for name in set(ref_pieces) | set(cand_pieces):
        r, h = " ".join(ref_pieces.get(name, [])), " ".join(cand_pieces.get(name, []))
        if name in _ORDER_FREE_STREAMS:
            # Footnotes and margin notes attach by label or position, not by the order they are listed.
            e, s, inv = _order_free_alignment(ref_pieces.get(name, []), h)
        else:
            e, s, inv = _char_alignment(r, h)
        edits, special_edits, invented_special = edits + e, special_edits + s, invented_special + inv
        ref_chars += len(r)
        ref_special += sum(1 for ch in r if _is_special(ch))

    ref_marks = _markup_words(ref)
    cand_marks = _markup_words(cand)
    # A styled word only in the reference is a missed style; only in the candidate, an invented one. A word
    # misread inside a styled run is already a character error, so it is only counted once here.
    markup_errors = max(sum((ref_marks - cand_marks).values()), sum((cand_marks - ref_marks).values()))

    ref_links, cand_links = _footnote_links(ref), _footnote_links(cand)
    link_errors = len(ref_links ^ cand_links)

    pairs = _match_blocks(ref, cand)
    type_errors = sum(1 for r, c in pairs if c is None or c["type"] != r["type"])
    # Denominators count what the reference has plus what the candidate invented, so rates stay in 0..1.
    join_errors = join_total = 0
    for r, c in pairs:
        for flag in ("continues_from_prev", "continues_to_next"):
            said = bool(c and c[flag])
            if r[flag] or said:
                join_total += 1
            if r[flag] != said:
                join_errors += 1

    cell_errors, cell_positions = _table_cell_errors(_table_rows(ref), _table_rows(cand))
    return {
        # Character error rate keeps the usual definition (edits per reference character).
        "character_error_rate": [edits, ref_chars],
        "special_character_error_rate": [special_edits, ref_special + invented_special],
        "markup_error_rate": [markup_errors, max(sum(ref_marks.values()), sum(cand_marks.values()))],
        "footnote_link_error_rate": [link_errors, len(ref_links | cand_links)],
        "join_error_rate": [join_errors, join_total],
        "block_type_error_rate": [type_errors, len(pairs)],
        "table_cell_error_rate": [cell_errors, cell_positions],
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
    return ref


def _aggregate(pages: list[dict[str, Any]], per_page: dict[str, dict[str, list[int]]]) -> dict[str, dict[str, Any]]:
    by_class: dict[str, dict[str, Any]] = {}
    for cls in HARD_CLASSES:
        ids = [p["id"] for p in pages if cls in p["classes"] and p["id"] in per_page]
        sums = {m: [sum(per_page[i][m][0] for i in ids), sum(per_page[i][m][1] for i in ids)] for m in METRICS}
        by_class[cls] = {
            "pages_scored": len(ids),
            "pages_in_exam": sum(1 for p in pages if cls in p["classes"]),
            "metrics": {
                m: {"errors": e, "out_of": d, "rate": round(e / d, 6) if d else None} for m, (e, d) in sums.items()
            },
        }
    return by_class


def score_candidate(exam_dir: Path, candidate: str) -> dict[str, Any]:
    """Score every exam page that has a stored output for `candidate`; list the pages that do not."""
    manifest = load_exam(exam_dir)
    out_dir = exam_dir / "outputs" / candidate
    per_page: dict[str, dict[str, list[int]]] = {}
    missing: list[str] = []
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
        per_page[page["id"]] = score_page(ref["blocks"], blocks)

    return {
        "version": "exam-scorecard-v1",
        "candidate": candidate,
        "pages_total": len(manifest["pages"]),
        "pages_scored": len(per_page),
        "pages_without_output": missing,
        "reference_status_counts": dict(Counter(load_reference(exam_dir, p)["status"] for p in manifest["pages"])),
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
            n = now["metrics"][metric]
            if b["rate"] is None:
                continue
            if n["rate"] is None or n["rate"] > b["rate"] + _TOLERANCE:
                problems.append(f"{cls}: {metric} worsened from {b['rate']} to {n['rate']}")
    return problems

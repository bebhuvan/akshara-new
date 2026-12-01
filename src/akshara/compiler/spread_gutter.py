"""Gutter-split text rejoining and header-cell alignment helpers for horizontal spread tables (D2).

Split out of `spread_tables.py` under the DECISIONS.md D52 size ratchet.
Zone A only: deterministic, geometric/structural, zero book-slug rules.
"""

from __future__ import annotations

import re
from typing import Any

from akshara.core.tags import parse_tagged_text
from akshara.ir.table_grid import expand_row_cells

_STOPWORDS_BEFORE_SPACE = frozenset(
    {
        "of",
        "and",
        "in",
        "for",
        "to",
        "by",
        "the",
        "on",
        "at",
        "from",
        "with",
        "or",
        "as",
        "per",
        "into",
        "over",
        "under",
        "many",
        "all",
        "their",
        "its",
        "a",
        "an",
        "is",
        "are",
        "was",
        "were",
    }
)
_WORD_ALPHA_RE = re.compile(r"[A-Za-z]{2,}")
_PREPOSITION_END_RE = re.compile(r"\b(?:of|in|on|to|for|by|from|with|at)\s*$", re.I)


def build_book_vocab(blocks: list[dict[str, Any]] | None) -> set[str]:
    """Collect lowercase alphabetic vocabulary from non-gutter blocks of the same book."""
    vocab: set[str] = set()
    for blk in blocks or []:
        if blk.get("type") in {"running_header", "folio", "noise", "scanner_residue"}:
            continue
        bb = blk.get("bbox") or []
        if len(bb) == 4 and (int(bb[0]) <= 20 or int(bb[2]) >= 980):
            continue
        txt = str(blk.get("plain_text") or "")
        if txt:
            vocab.update(w.lower() for w in _WORD_ALPHA_RE.findall(txt))
    return vocab


def _vocab_attests_token(tok: str, vocab: set[str], *, allow_prefix: bool = False, allow_suffix: bool = False) -> bool:
    tl = tok.lower()
    if tl in vocab:
        return True
    if allow_prefix and len(tl) >= 4 and any(w.startswith(tl) for w in vocab):
        return True
    return bool(allow_suffix and len(tl) >= 4 and any(w.endswith(tl) for w in vocab))


def _strip_first_alpha_char(tagged: str) -> str:
    """Remove the first visible alphabetic character from `tagged` (preserving leading inline tags)."""
    in_tag = False
    for idx, ch in enumerate(tagged):
        if ch == "<":
            in_tag = True
        elif ch == ">":
            in_tag = False
        elif not in_tag and ch.isalpha():
            return tagged[:idx] + tagged[idx + 1 :]
    return tagged


def _strip_last_alpha_char(tagged: str) -> str:
    """Remove the last visible alphabetic character from `tagged` (preserving trailing inline tags)."""
    in_tag = False
    for idx in range(len(tagged) - 1, -1, -1):
        ch = tagged[idx]
        if ch == ">":
            in_tag = True
        elif ch == "<":
            in_tag = False
        elif not in_tag and ch.isalpha():
            return tagged[:idx] + tagged[idx + 1 :]
    return tagged


def _dedupe_straddling_gutter_char(
    lt: str,
    rt: str,
    l_p: str,
    *,
    l_tok: str,
    r_tok: str,
    l_hit_gutter: bool,
    r_hit_gutter: bool,
    has_vocab: bool,
    vocab: set[str],
    r_hyphen_stem: bool,
    allow_left_hyphen_suffix: bool,
    prev_hyphen_prefix: str,
) -> tuple[str, str, str, str | None]:
    if not (l_hit_gutter and r_hit_gutter and l_tok and r_tok and l_tok[-1].lower() == r_tok[0].lower()):
        return lt, rt, l_p, None
    if len(l_tok) == 1 and len(r_tok) >= 2 and (len(l_p) == 1 or l_p[-2].isspace()):
        lt_new = re.sub(r"\s+(</(?:i|b|sc)>)$", r"\1", _strip_last_alpha_char(lt)).rstrip()
        l_p_new = l_p[:-1].rstrip()
        return lt_new, rt, l_p_new, (" " if l_p_new else "")
    dedup_w = (prev_hyphen_prefix.lower() + l_tok + r_tok[1:]) if prev_hyphen_prefix else (l_tok + r_tok[1:])
    raw_w = (prev_hyphen_prefix.lower() + l_tok + r_tok) if prev_hyphen_prefix else (l_tok + r_tok)
    dedup_ok = (
        (
            _vocab_attests_token(
                dedup_w,
                vocab,
                allow_prefix=r_hyphen_stem,
                allow_suffix=(allow_left_hyphen_suffix and not prev_hyphen_prefix),
            )
            and raw_w.lower() not in vocab
        )
        if has_vocab
        else (l_tok[-1].lower() in "ywvkqxzj" or (r_hyphen_stem and len(dedup_w) >= 4))
    )
    if dedup_ok:
        return lt, _strip_first_alpha_char(rt), l_p, ""
    return lt, rt, l_p, None


def _select_gutter_separator(
    l_p: str,
    r_p: str,
    *,
    l_tok: str,
    r_tok: str,
    l_hit_gutter: bool,
    r_hit_gutter: bool,
    has_vocab: bool,
    vocab: set[str],
    mid_word_case: bool,
    r_hyphen_stem: bool,
    allow_right_hyphen_prefix: bool,
    allow_left_hyphen_suffix: bool,
    prev_hyphen_prefix: str,
) -> str:
    lw = l_tok.lower()
    rw = r_tok.lower()
    combined_tok = (prev_hyphen_prefix.lower() + l_tok + r_tok) if prev_hyphen_prefix else (l_tok + r_tok)
    if (
        allow_right_hyphen_prefix
        and has_vocab
        and l_hit_gutter
        and r_hit_gutter
        and l_tok
        and r_tok
        and _vocab_attests_token(
            combined_tok,
            vocab,
            allow_prefix=r_hyphen_stem,
            allow_suffix=(allow_left_hyphen_suffix and not prev_hyphen_prefix),
        )
    ):
        return ""
    if prev_hyphen_prefix and has_vocab and l_hit_gutter and r_hit_gutter and l_tok and r_tok:
        return "[…]"
    if l_p.endswith(("-", "‐")):
        if has_vocab and l_hit_gutter and r_hit_gutter and r_tok and not _vocab_attests_token(r_tok, vocab):
            return "[…]"
        return ""
    if r_p[:1] in ",.;:)]":
        return ""
    if l_p[-1:] in ".,;:)]":
        return " […]" if l_hit_gutter and r_hit_gutter and r_p.count(")") > r_p.count("(") else " "
    if r_p[:1] in "([":
        return " "
    if l_hit_gutter and r_hit_gutter and lw == "an" and l_tok.isupper() and r_tok and rw[0] not in "aeiouh":
        return "[…] "
    if lw in _STOPWORDS_BEFORE_SPACE:
        r_short_clipped = len(r_tok) <= 2 and r_tok.isupper()
        if (
            has_vocab
            and l_hit_gutter
            and r_hit_gutter
            and r_tok
            and (r_short_clipped or not _vocab_attests_token(r_tok, vocab, allow_prefix=r_hyphen_stem))
        ):
            return " […]"
        return " "
    if (
        rw in _STOPWORDS_BEFORE_SPACE
        and not r_hyphen_stem
        and (not has_vocab or not l_tok or _vocab_attests_token(l_tok, vocab))
    ):
        return " "
    if l_hit_gutter and r_hit_gutter and l_tok and r_tok:
        if not has_vocab:
            return "" if mid_word_case else " "
        if _vocab_attests_token(l_tok + r_tok, vocab, allow_prefix=r_hyphen_stem):
            return ""
        if (
            len(l_tok) >= 3
            and len(r_tok) >= 3
            and _vocab_attests_token(l_tok, vocab)
            and _vocab_attests_token(r_tok, vocab)
        ):
            return " "
        return "[…]"
    return " "


def join_gutter_text(
    l_tagged: str,
    r_tagged: str,
    l_bbox: Any = None,
    r_bbox: Any = None,
    *,
    book_vocab: set[str] | None = None,
    allow_right_hyphen_prefix: bool = False,
    allow_left_hyphen_suffix: bool = False,
    prev_hyphen_prefix: str = "",
) -> tuple[str, str]:
    """Rejoin a heading, caption, or subheader split across a facing gutter.

    Deduplicates gutter-straddling repeated boundary characters (e.g. `SUMMARY OF M` + `MEASUREMENTS.`,
    `INDO-ARY` + `YAN TYPE.`) and marks physical binding-gutter lacunae with `[…]` instead of silently
    gluing clipped fragments into false typos (`AGENTS.md` §D4).
    """
    _, l_plain, _ = parse_tagged_text(l_tagged)
    _, r_plain, _ = parse_tagged_text(r_tagged)
    l_p = l_plain.strip()
    r_p = r_plain.strip()
    if not l_p:
        ct, cp, _ = parse_tagged_text(r_tagged.strip())
        return ct, cp
    if not r_p:
        ct, cp, _ = parse_tagged_text(l_tagged.strip())
        return ct, cp

    def _norm(s: str) -> str:
        s2 = re.sub(r"\(\s*cont(?:inued|\.?)\s*\)|\bcont(?:inued|\.?)$", "", s, flags=re.I)
        return re.sub(r"\s+", " ", s2).strip(" .,:;—–-").casefold()

    if _norm(r_p) and _norm(r_p) == _norm(l_p):
        ct, cp, _ = parse_tagged_text(l_tagged.strip())
        return ct, cp

    lt = l_tagged.strip()
    rt = r_tagged.strip()
    l_hit_gutter = isinstance(l_bbox, list) and len(l_bbox) == 4 and int(l_bbox[2]) >= 980
    r_hit_gutter = isinstance(r_bbox, list) and len(r_bbox) == 4 and int(r_bbox[0]) <= 20
    has_vocab = bool(book_vocab and len(book_vocab) >= 50)
    vocab = book_vocab or set()

    last_words = re.findall(r"[A-Za-z]+$", l_p)
    first_words = re.findall(r"^[A-Za-z]+", r_p)
    l_tok = last_words[-1] if last_words else ""
    r_tok = first_words[0] if first_words else ""
    mid_word_case = bool(
        l_tok and r_tok and ((l_tok.isupper() and r_tok.isupper()) or (l_tok[-1].islower() and r_tok.islower()))
    )
    r_hyphen_stem = allow_right_hyphen_prefix and bool(re.match(r"^[A-Za-z]+-", r_p))

    lt, rt, l_p, dedup_sep = _dedupe_straddling_gutter_char(
        lt,
        rt,
        l_p,
        l_tok=l_tok,
        r_tok=r_tok,
        l_hit_gutter=l_hit_gutter,
        r_hit_gutter=r_hit_gutter,
        has_vocab=has_vocab,
        vocab=vocab,
        r_hyphen_stem=r_hyphen_stem,
        allow_left_hyphen_suffix=allow_left_hyphen_suffix,
        prev_hyphen_prefix=prev_hyphen_prefix,
    )
    sep = (
        dedup_sep
        if dedup_sep is not None
        else _select_gutter_separator(
            l_p,
            r_p,
            l_tok=l_tok,
            r_tok=r_tok,
            l_hit_gutter=l_hit_gutter,
            r_hit_gutter=r_hit_gutter,
            has_vocab=has_vocab,
            vocab=vocab,
            mid_word_case=mid_word_case,
            r_hyphen_stem=r_hyphen_stem,
            allow_right_hyphen_prefix=allow_right_hyphen_prefix,
            allow_left_hyphen_suffix=allow_left_hyphen_suffix,
            prev_hyphen_prefix=prev_hyphen_prefix,
        )
    )

    # Merge adjacent identical inline tags across the seam (`<i>SUMMARY OF</i>` + `<i>MEASUREMENTS.</i>`)
    for tag in ("i", "b", "sc"):
        if lt.endswith(f"</{tag}>") and rt.startswith(f"<{tag}>"):
            lt = lt[: -len(f"</{tag}>")].rstrip()
            rt = rt[len(f"<{tag}>") :].lstrip()
            break
    ct, cp, _ = parse_tagged_text(f"{lt}{sep}{rt}")
    return ct, cp


def should_merge_gutter_header_cells(
    l_cell: dict[str, Any],
    r_cell: dict[str, Any],
    *,
    book_vocab: set[str] | None = None,
) -> bool:
    """Detect a table super-header cell physically split across a facing gutter (`PR TI` | `OPOR-NS OF EAD.`)."""
    lt = re.sub(r"\s+", " ", str(l_cell.get("plain_text") or "")).strip()
    rt = re.sub(r"\s+", " ", str(r_cell.get("plain_text") or "")).strip()
    if not lt or not rt:
        return False
    if any(ch.isdigit() for ch in lt) or any(ch.isdigit() for ch in rt):
        return False
    if lt.endswith("."):
        return False
    if max(1, int(l_cell.get("rowspan") or 1)) != max(1, int(r_cell.get("rowspan") or 1)):
        return False
    if lt.strip(" .").casefold() == rt.strip(" .").casefold():
        return False
    l_cs = max(1, int(l_cell.get("colspan") or 1))
    r_cs = max(1, int(r_cell.get("colspan") or 1))
    r_toks = re.findall(r"[A-Za-z]+", rt)
    r_letters = "".join(r_toks)
    # Preposition-ended super-header (`DIMENSIONS OF` | `AD.`)
    if (
        _PREPOSITION_END_RE.search(lt)
        and 1 <= len(r_letters) <= 4
        and max(l_cs, r_cs) >= 2
        and ((rt.isupper() and rt.endswith(".")) or (not book_vocab or r_toks[0].lower() not in book_vocab))
    ):
        return True
    has_multiline = ("\n" in str(l_cell.get("plain_text") or "")) or ("\n" in str(r_cell.get("plain_text") or ""))
    if max(l_cs, r_cs) < 2 and not has_multiline and not lt.endswith("-"):
        return False
    l_letters = re.sub(r"[^A-Za-z]", "", lt)
    max_left = 12 if (has_multiline and "\n" in str(l_cell.get("plain_text") or "")) else 7
    return 1 <= len(l_letters) <= max_left and rt[:1].isalpha()


def merge_gutter_header_cells(
    l_cell: dict[str, Any],
    r_cell: dict[str, Any],
    *,
    book_vocab: set[str] | None = None,
) -> dict[str, Any]:
    """Merge a gutter-split table header cell line-by-line without scrambling stacked lines."""
    l_txt = str(l_cell.get("text") or l_cell.get("plain_text") or "").strip()
    r_txt = str(r_cell.get("text") or r_cell.get("plain_text") or "").strip()
    l_plain = str(l_cell.get("plain_text") or "").strip()
    r_plain = str(r_cell.get("plain_text") or "").strip()

    # If right cell already carries the complete header (`PR\nTIC\nH` vs `PROPOR- TIONS OF HEAD.`), keep right.
    l_toks = [t.lower() for t in re.findall(r"[A-Za-z]+", l_plain)]
    r_toks = [t.lower() for t in re.findall(r"[A-Za-z]+", r_plain)]
    if l_toks and r_toks and len(r_plain) > len(l_plain) + 4 and len(r_toks) >= len(l_toks):
        # Position-preserving prefix match across tokens (never allow single-char substring match like 'c' in 'phalic')
        ri = 0
        matched_all = True
        for lt_i in l_toks:
            while ri < len(r_toks) and not r_toks[ri].startswith(lt_i[:2] if len(lt_i) >= 2 else lt_i):
                ri += 1
            if ri >= len(r_toks):
                matched_all = False
                break
            ri += 1
        if (
            matched_all
            and all(len(t) >= 2 for t in l_toks[:1])
            and any(len(rt) >= 5 for rt in r_toks)
            and r_toks[0].startswith(l_toks[0])
        ):
            ct, cp, _ = parse_tagged_text(r_txt)
            return {
                **l_cell,
                "text": ct,
                "plain_text": cp,
                "colspan": max(1, int(l_cell.get("colspan") or 1)) + max(1, int(r_cell.get("colspan") or 1)),
            }

    l_lines = [s.strip() for s in l_txt.splitlines() if s.strip()]
    r_lines = [s.strip() for s in r_txt.splitlines() if s.strip()]
    if len(r_lines) >= 2 and len(l_lines) == 1 and len(l_lines[0].split()) == len(r_lines):
        l_lines = l_lines[0].split()

    gutter_l = [0, 0, 1000, 10]
    gutter_r = [0, 0, 100, 10]
    if len(l_lines) == len(r_lines) and len(r_lines) >= 2:
        joined_t: list[str] = []
        joined_p: list[str] = []
        prev_hyphen_prefix = ""
        for ll, rl in zip(l_lines, r_lines, strict=False):
            ct_i, cp_i = join_gutter_text(
                ll,
                rl,
                gutter_l,
                gutter_r,
                book_vocab=book_vocab,
                allow_right_hyphen_prefix=True,
                allow_left_hyphen_suffix=bool(prev_hyphen_prefix),
                prev_hyphen_prefix=prev_hyphen_prefix,
            )
            joined_t.append(ct_i)
            joined_p.append(cp_i)
            m_hyp = re.search(r"([A-Za-z]+)[-‐]\s*$", cp_i)
            prev_hyphen_prefix = m_hyp.group(1) if m_hyp else ""
        ct, cp = "\n".join(joined_t), "\n".join(joined_p)
    elif len(l_lines) == 1 and len(r_lines) >= 2 and len(l_lines[0].split()) == 1:
        ct0, cp0 = join_gutter_text(
            l_lines[0], r_lines[0], gutter_l, gutter_r, book_vocab=book_vocab, allow_right_hyphen_prefix=True
        )
        rest_t = r_lines[1:]
        rest_p = [parse_tagged_text(x)[1] for x in rest_t]
        ct = "\n".join([ct0, *rest_t])
        cp = "\n".join([cp0, *rest_p])
    else:
        ct, cp = join_gutter_text(
            l_txt, r_txt, gutter_l, gutter_r, book_vocab=book_vocab, allow_right_hyphen_prefix=True
        )
    return {
        **l_cell,
        "text": ct,
        "plain_text": cp,
        "colspan": max(1, int(l_cell.get("colspan") or 1)) + max(1, int(r_cell.get("colspan") or 1)),
    }


def annotate_unspanned_panel_stubs(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Annotate unspanned leading stub columns on panel-0 multi-row headers before uniform colspan normalization."""
    hdr_idxs: list[int] = []
    data_widths: list[int] = []
    seen_data = False
    for idx_r, r in enumerate(rows):
        role = str(r.get("table_role") or "data")
        if not seen_data and role == "header":
            hdr_idxs.append(idx_r)
        elif not seen_data and role == "subheader":
            continue
        else:
            seen_data = True
            data_widths.append(len(expand_row_cells(r)))
    if len(hdr_idxs) < 2 or not data_widths:
        return rows
    panel_w = max(data_widths)
    raw_hdrs = [rows[i].get("cells") or [] for i in hdr_idxs]
    if not all(raw_hdrs):
        return rows
    if any(int(c.get("rowspan") or 1) > 1 or int(c.get("colspan") or 1) > 1 for cells in raw_hdrs for c in cells):
        return rows
    leaf_w = len(raw_hdrs[-1])
    k_stub = panel_w - leaf_w
    if k_stub < 2 or len(raw_hdrs[0]) <= k_stub:
        return rows
    if not all(str(c.get("plain_text") or "").strip() for c in raw_hdrs[0][:k_stub]):
        return rows
    if any(len(cells) > leaf_w for cells in raw_hdrs[1:]):
        return rows

    out = list(rows)
    n_hdr = len(hdr_idxs)
    stub_cells = [{**c, "rowspan": n_hdr, "colspan": 1} for c in raw_hdrs[0][:k_stub]]
    rem0 = [dict(c) for c in raw_hdrs[0][k_stub:]]
    prev_spans: list[int] = [1] * leaf_w
    for pos in range(n_hdr - 2, -1, -1):
        cells_p = rem0 if pos == 0 else [dict(c) for c in raw_hdrs[pos]]
        m = len(cells_p)
        if m == 1:
            spans = [leaf_w]
        elif m == leaf_w:
            spans = [1] * leaf_w
        elif leaf_w % m == 0:
            spans = [leaf_w // m] * m
        elif pos > 0 and (leaf_w - 1) % (m - 1) == 0:
            k_big = (leaf_w - 1) // (m - 1)
            spans = [k_big] * (m - 1) + [1]
        elif pos == 0 and m == 2 and len(prev_spans) >= 2 and prev_spans[-1] < leaf_w:
            spans = [leaf_w - prev_spans[-1], prev_spans[-1]]
        else:
            base_s, extra_s = divmod(leaf_w, m)
            spans = [base_s + (1 if j < extra_s else 0) for j in range(m)]
        new_p = [{**c, "colspan": sp} for c, sp in zip(cells_p, spans, strict=False)]
        if pos == 0:
            out[hdr_idxs[0]] = {**rows[hdr_idxs[0]], "cells": [*stub_cells, *new_p]}
        else:
            out[hdr_idxs[pos]] = {**rows[hdr_idxs[pos]], "cells": new_p}
        prev_spans = spans
    return out

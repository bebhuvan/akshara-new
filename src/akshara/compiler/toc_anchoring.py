"""TOC-anchored section discovery and block-sliced spec construction for `BookAST`."""

from __future__ import annotations

import difflib
import itertools
import re
from collections import Counter
from typing import Any

from akshara.compiler.page_furniture import (
    CHAPTER_HEAD_RE,
    pull_back_preceding_part_divider,
)
from akshara.compiler.prose_seams import is_syntactic_prose_continuation
from akshara.ir.folios import roman_to_int

POST_TOC_LANDMARK_RE = re.compile(
    r"^\s*(?:ADDENDUM\b|POSTSCRIPT\b|(?:GENERAL\s+)?INDEX\b|GLOSSARY\b|ERRATA\b)",
    re.IGNORECASE,
)

POST_BOOK_ADVERTISEMENTS_RE = re.compile(
    r"^\s*(?:WORKS\s+BY\s+THE\s+SAME\s+AUTHOR|BY\s+THE\s+SAME\s+AUTHOR|"
    r"PUBLISHER'?S?\s+(?:CATALOGUE|ANNOUNCEMENTS?|ADVERTISEMENTS?)|"
    r"NEW\s+AND\s+RECENT\s+WORKS|A\s+SELECTION\s+OF\s+WORKS|"
    r"G\.\s*A\.\s*NATESAN\s*(?:&|&amp;|AND)\s*CO|P\.\s*S\.\s*KING\s*(?:&|&amp;|AND)\s*SON|"
    r"ALL\s+ABOUT\s+THE\s+WAR\b)",
    re.IGNORECASE,
)

_NUMBERED_CHAPTER_TOC_RE = re.compile(
    r"^\s*(?:[IVXLCDM]{1,6}\.(?:[—–\-]+\s*|\s+)|[IVX]{2,5}\s+|\d{1,2}\.\s+)[A-Za-z\"'“]",
    re.IGNORECASE,
)
_ROMAN_CHAP_ENTRY_RE = re.compile(
    r"^\s*(?:[IVXLCDM]{1,6}\.(?:[—–\-]+\s*|\s+)|[IVX]{2,5}\s+)[A-Za-z\"'“]",
    re.IGNORECASE,
)
_BRACKETED_ROMAN_HEADER_RE = re.compile(r"^\s*[IVXLCDM]+\s*\]\.?\s*$", re.IGNORECASE)
_BARE_APPENDIX_LETTER_RE = re.compile(r"^\s*([A-Z])\.\s*$")

NON_SECTION_SALUTATION_RE = re.compile(
    r"^\s*(?:MY\s+LORD\b|SIR\b|DEAR\s+SIR\b|GENTLEMEN\b|TO\s+THE\s+EDITOR\b|FROM\s+[A-Z]\.\s*[A-Z]\.|REMARKS\.?$|MADRAS\s+SYSTEM\.?$|NOTICE\.?$)",
    re.IGNORECASE,
)

_TOC_DITTO_RE = re.compile(
    r'^\s*(?:[„"”\'\u201c\u201d\u201e]+|do\.?)(?:\s+(?:[„"”\'\u201c\u201d\u201e]+|do\.?))*\s+(.+)$',
    re.IGNORECASE,
)
_EPISTOLARY_DISPATCH_HEAD_RE = re.compile(
    r"\(\s*(?:Ibid\.|O\.\s*C\.|Brit\.\s*Mus\.|Factory\s+Records|Marine\s+Records|Abstract\s+only)[^)]*\)\.?\d*\s*$",
    re.IGNORECASE,
)
_APPENDIX_CODE_RE = re.compile(r"^\s*APPENDIX\s+([A-Z0-9]+)\b", re.IGNORECASE)
_SECTION_CODE_RE = re.compile(
    r"^\s*(APPENDIX|CHAPTER|PART|BOOK|LECTURE)\s+([A-Z0-9IVXLCDM]+)\b",
    re.IGNORECASE,
)
_INTERLEAVED_HEAD_RE = re.compile(
    r"^\s*(?:APPENDIX|CHAPTER|PART|BOOK|LECTURE)\s+[A-Z0-9IVXLCDM]+\.?$",
    re.IGNORECASE,
)
_ILLUS_TOC_GROUP_RE = re.compile(
    r"^\s*(?:LIST\s+OF\s+)?(?:MAPS|ILLUSTRATIONS|PLATES|FIGURES|DIAGRAMS|PLANS)\.?$",
    re.IGNORECASE,
)
_APPENDICES_GROUP_RE = re.compile(r"^\s*APPENDICES\.?$", re.IGNORECASE)
_FRONTMATTER_HEADING_RE = re.compile(
    r"^\s*(PREFACE|FOREWORD|INTRODUCTION|PRELIMINARY\s+REMARKS|MEMOIR|BIOGRAPHICAL\s+SKETCH)\b",
    re.IGNORECASE,
)
_TRUNCATED_LANDMARK_RE = re.compile(
    r"^\s*(?:CHAPTER\s+[A-Z0-9IVXLCDM]+|APPENDIX(?:\s+[A-Z0-9IVXLCDM]+)?)\.?$",
    re.IGNORECASE,
)


def clip_section_title(text: str, limit: int = 130) -> str:
    """Trim overlong section titles at a clean word boundary without altering titles `<= limit`."""
    if len(text) <= limit:
        return text
    window = text[: limit + 1]
    for cut in range(limit, 0, -1):
        if window[cut].isspace() or window[cut] == "—":
            trimmed = text[:cut].rstrip(" \t,;:—–-")
            if trimmed:
                return trimmed
    return text[:limit]


def _clean_toc_display_title(raw_toc_title: str) -> str:
    title = re.sub(r"\s+", " ", raw_toc_title).replace("&amp;", "&").strip()
    title = re.sub(r"^(?:CHAP(?:TER)?\.?\s+PAGE\s+|PAGE\s+)", "", title, flags=re.IGNORECASE)
    title = re.sub(r"(?:\s+[-–—.…·]+)+\s*$", "", title).strip()
    title = re.sub(r"\s+:\s+", ": ", title)
    title = re.sub(r"^(APPENDIX\s+[A-Z0-9]+)\.\s+", r"\1: ", title, flags=re.IGNORECASE)
    return clip_section_title(title)


_FM_KWS = (
    "TITLE",
    "IMPRINT",
    "NOTE",
    "PROEM",
    "FOREWORD",
    "ADVERTISEMENT",
    "LIST OF",
    "TABLE OF",
    "PUBLISHER",
    "TO THE READER",
    "BY THE SAME",
    "OPINIONS OF",
)


def _infer_section_kind(title: str, page_number: int) -> str:
    upper = title.upper()
    if any(k in upper for k in ("PREFACE", "FOREWORD", "CONTENTS", "DEDICATION")):
        return "frontmatter"
    if "INTRODUCTION" in upper:
        return "introduction"
    if "APPENDIX" in upper or "ADDENDUM" in upper:
        return "appendix"
    if any(k in upper for k in ("BIBLIOGRAPHY", "ERRATA", "ABBREVIATION")) and page_number <= 40:
        return "frontmatter"
    if "INDEX" in upper:
        return "index"
    if any(k in upper for k in ("GLOSSARY", "ERRATA", "BIBLIOGRAPHY")) or POST_BOOK_ADVERTISEMENTS_RE.match(title):
        return "backmatter"
    if page_number <= 8 and any(kw in upper for kw in _FM_KWS):
        return "frontmatter"
    return "chapter"


def _interpolate_missing_arabic_folio_page(
    target_fol: int,
    pages_for_folio: dict[str, list[int]],
    max_toc_page: int,
    page_count: int,
) -> list[int]:
    """Infer physical leaf when a chapter-opening page omits its printed folio or misprints a digit."""
    estimates: list[int] = []
    for delta in (-1, 1, -2, 2):
        n_key = str(target_fol + delta)
        for p_neighbor in pages_for_folio.get(n_key, []):
            if p_neighbor > max_toc_page:
                est = p_neighbor - delta
                if max_toc_page < est <= page_count and est not in estimates:
                    estimates.append(est)
    return sorted(estimates)


def _scan_toc_active_groups(
    clean_blocks: list[dict[str, Any]],
    first_raw_toc_idx: int,
    last_raw_toc_idx: int,
) -> dict[int, str]:
    active_group_by_tb_idx: dict[int, str] = {}
    cur_group = ""
    for scan_i in range(first_raw_toc_idx, last_raw_toc_idx + 1):
        sb = clean_blocks[scan_i]
        if sb.get("type") == "heading":
            sht = sb["plain_text"].replace("\n", " ").strip()
            if _ILLUS_TOC_GROUP_RE.match(sht):
                cur_group = "ILLUSTRATIONS"
            elif _APPENDICES_GROUP_RE.match(sht):
                cur_group = "APPENDICES"
            elif _INTERLEAVED_HEAD_RE.match(sht) or CHAPTER_HEAD_RE.match(sht):
                cur_group = ""
        elif sb.get("type") == "toc_entry":
            s_plain = str(sb.get("plain_text") or "").strip()
            if re.match(r"^\s*INDEX\b", s_plain, re.IGNORECASE):
                cur_group = ""
            active_group_by_tb_idx[scan_i] = cur_group
    return active_group_by_tb_idx


def _pair_interleaved_toc_heading(
    t_title: str,
    tb_idx: int,
    tb_page: int,
    clean_blocks: list[dict[str, Any]],
) -> str:
    for look_back in range(tb_idx - 1, max(-1, tb_idx - 4), -1):
        prev_blk = clean_blocks[look_back]
        if int(prev_blk["page_number"]) != tb_page:
            break
        prev_plain_up = str(prev_blk.get("plain_text") or "").replace("\n", " ").strip().upper().rstrip(".")
        if prev_blk.get("type") == "toc_entry" and prev_plain_up in {"PAGE", "PAGES", "TO FACE PAGE"}:
            continue
        if prev_blk.get("type") == "heading":
            prev_ht = prev_blk["plain_text"].replace("\n", " ").strip()
            if _INTERLEAVED_HEAD_RE.match(prev_ht) and not _SECTION_CODE_RE.match(t_title):
                m_prev_ch = re.match(
                    r"^\s*(?:CHAPTER|PART|BOOK|LECTURE)\s+([A-Z0-9IVXLCDM]+)\.?$", prev_ht, re.IGNORECASE
                )
                if m_prev_ch:
                    dup_num_re = re.compile(
                        rf"^\s*{re.escape(m_prev_ch.group(1))}\s*[.—–\-:]+\s*(.+)$",
                        re.IGNORECASE,
                    )
                    m_dup_toc = dup_num_re.match(t_title)
                    if m_dup_toc:
                        return f"{prev_ht.rstrip('.')}: {m_dup_toc.group(1).strip()}"
                if not re.match(r"^\s*[IVXLCDM]+\.?\s*[—–\-]+", t_title):
                    return f"{prev_ht.rstrip('.')}: {t_title}"
        break
    return t_title


def _normalize_toc_folio_key(f_key: str) -> str | None:
    if "," in f_key:
        return None
    m_span = re.match(r"^(\d+)\s*(?:—|–|--|-)\s*(\d+)$", f_key)
    if m_span:
        s_num, e_num = int(m_span.group(1)), int(m_span.group(2))
        return str(s_num) if e_num >= s_num else None
    m_rspan = re.match(r"^([ivxlcdm]+)\s*\.?\s*(?:—|–|--|-)\s*([ivxlcdm]+)$", f_key, re.IGNORECASE)
    if m_rspan:
        s_rom, e_rom = roman_to_int(m_rspan.group(1)), roman_to_int(m_rspan.group(2))
        if s_rom is None or e_rom is None or e_rom < s_rom:
            return None
        return m_rspan.group(1).lower()
    if "-" in f_key or "–" in f_key or "—" in f_key:
        return None
    return f_key


def _apply_toc_ditto_title(
    t_title: str,
    last_prefix_word: str | None,
    last_non_ditto_title: str | None,
) -> tuple[str, str | None, str | None]:
    m_ditto = _TOC_DITTO_RE.match(t_title)
    ditto_rest = m_ditto.group(1).strip() if m_ditto else ""
    if m_ditto and last_prefix_word and re.match(r"^(?:[A-Z]|\d+|[IVXLCDM]+)\.", ditto_rest):
        return f"{last_prefix_word} {ditto_rest}", last_prefix_word, last_non_ditto_title
    if m_ditto and last_non_ditto_title:
        base_prev = re.sub(r"\s*\(\d+\)\s*$", "", last_non_ditto_title).strip()
        return f"{base_prev} {ditto_rest}", last_prefix_word, last_non_ditto_title
    last_non_ditto_title = t_title
    m_pref = re.match(r"^([A-Za-z]{4,})\b", t_title, re.IGNORECASE)
    if m_pref and m_pref.group(1).upper() in {"APPENDIX", "CHAPTER", "LETTER", "PART", "BOOK", "LECTURE"}:
        last_prefix_word = m_pref.group(1) if m_pref.group(1).istitle() else m_pref.group(1).upper()
    elif _NUMBERED_CHAPTER_TOC_RE.match(t_title):
        last_prefix_word = None
    return t_title, last_prefix_word, last_non_ditto_title


def _page_heading_words(clean_blocks: list[dict[str, Any]], pnum: int) -> tuple[str, set[str]]:
    heads = " ".join(
        str(cb.get("plain_text") or "")
        for cb in clean_blocks
        if int(cb["page_number"]) == pnum and cb.get("type") == "heading"
    ).lower()
    words = {w for w in re.sub(r"[^a-z0-9 ]+", " ", heads).split() if len(w) >= 4}
    return heads, words


def _choose_toc_entry_page(
    t_title: str,
    f_key: str,
    prev_p: int,
    *,
    pages_for_folio: dict[str, list[int]],
    max_toc_page: int,
    page_count: int,
    clean_blocks: list[dict[str, Any]],
) -> int | None:
    cand_pages = [p for p in pages_for_folio.get(f_key, []) if p > max_toc_page]
    interp_pages = (
        _interpolate_missing_arabic_folio_page(int(f_key), pages_for_folio, max_toc_page, page_count)
        if f_key.isdigit()
        else []
    )
    if not cand_pages and interp_pages:
        cand_pages = interp_pages
    if not cand_pages:
        cand_pages = pages_for_folio.get(f_key, [])
    if not cand_pages:
        return None
    chosen_p = next((p for p in cand_pages if p >= prev_p), cand_pages[-1])
    pool_cands = sorted({p for p in (cand_pages + interp_pages) if p >= prev_p and p > max_toc_page})
    if len(pool_cands) > 1:
        t_words = {w for w in re.sub(r"[^a-z0-9 ]+", " ", t_title.lower()).split() if len(w) >= 4}
        if t_words:
            first_heads, first_words = _page_heading_words(clean_blocks, chosen_p)
            if first_heads.strip() and len(t_words & first_words) == 0:
                best_ov = 0
                best_cp: int | None = None
                for cp in pool_cands:
                    _, cp_words = _page_heading_words(clean_blocks, cp)
                    ov = len(t_words & cp_words)
                    if ov > best_ov:
                        best_ov = ov
                        best_cp = cp
                if best_cp is not None and best_ov >= min(2, len(t_words)):
                    chosen_p = best_cp
    return chosen_p


def _parse_toc_entries(
    clean_blocks: list[dict[str, Any]],
    toc_blocks: list[tuple[int, dict[str, Any]]],
    active_group_by_tb_idx: dict[int, str],
    pages_for_folio: dict[str, list[int]],
    max_toc_page: int,
    page_count: int,
) -> tuple[list[tuple[int, str, int]], list[int], bool]:
    parsed_entries: list[tuple[int, str, int]] = []
    raw_arabic_seq: list[int] = []
    last_prefix_word: str | None = None
    last_non_ditto_title: str | None = None
    saw_roman_sub1 = False

    for tb_idx, tb in toc_blocks:
        if active_group_by_tb_idx.get(tb_idx) == "ILLUSTRATIONS":
            continue
        raw = str(tb.get("plain_text") or "").replace("\n", " ").strip()
        if "|" in raw:
            left, right = raw.rsplit("|", 1)
        else:
            m_tail = re.match(
                r"^(.+?)\s+([ivxlcdm]+(?:\s*\.?\s*(?:—|–|--|-)\s*[ivxlcdm]+)?|\d+(?:\s*(?:—|–|--|-)\s*\d+)?)\.?\s*$",
                raw,
                re.IGNORECASE,
            )
            if not m_tail:
                continue
            left, right = m_tail.group(1), m_tail.group(2)

        t_title = re.sub(r"\s+(?:pages?|pp?\.?)\s*$", "", left.strip(), flags=re.IGNORECASE)
        t_title = re.sub(r"(?:[\s.…·]+|(?:\s+[-–—‐])+)+$", "", t_title).rstrip(",").strip()
        f_raw = re.sub(r"^(?:pages?|pp?\.?)\s+", "", right.strip(), flags=re.IGNORECASE).rstrip(".").lower()
        if not t_title or not f_raw or t_title.upper() in {"PAGE", "PAGES"}:
            continue
        if len(t_title) > 320 or len(re.findall(r",\s*\d+\s*(?:—|–|-|\b)", t_title)) >= 2:
            continue
        m_r1 = re.match(r"^\s*([IVXLCDM]{1,6})\.\s+1\.\s+(.+)$", t_title)
        if m_r1:
            t_title = f"{m_r1.group(1)}. {m_r1.group(2).strip()}"
            saw_roman_sub1 = True

        t_title = _pair_interleaved_toc_heading(t_title, tb_idx, int(tb["page_number"]), clean_blocks)
        if active_group_by_tb_idx.get(tb_idx) == "APPENDICES" and not _SECTION_CODE_RE.match(t_title):
            m_app_letter = re.match(r"^([A-Z0-9IVX]+)\.\s+(.+)$", t_title)
            if m_app_letter:
                t_title = f"APPENDIX {m_app_letter.group(1)}: {m_app_letter.group(2).strip()}"

        f_key = _normalize_toc_folio_key(f_raw)
        if f_key is None:
            continue
        if f_key.isdigit():
            raw_arabic_seq.append(int(f_key))

        t_title, last_prefix_word, last_non_ditto_title = _apply_toc_ditto_title(
            t_title, last_prefix_word, last_non_ditto_title
        )
        prev_p = parsed_entries[-1][2] if parsed_entries else 1
        chosen_p = _choose_toc_entry_page(
            t_title,
            f_key,
            prev_p,
            pages_for_folio=pages_for_folio,
            max_toc_page=max_toc_page,
            page_count=page_count,
            clean_blocks=clean_blocks,
        )
        if chosen_p is not None:
            parsed_entries.append((tb_idx, t_title, chosen_p))

    return parsed_entries, raw_arabic_seq, saw_roman_sub1


def _find_contents_start_idx(clean_blocks: list[dict[str, Any]], first_toc_idx: int) -> int:
    first_toc_p = int(clean_blocks[first_toc_idx]["page_number"])
    for lookback_idx in range(first_toc_idx - 1, max(-1, first_toc_idx - 12), -1):
        if int(clean_blocks[lookback_idx]["page_number"]) < first_toc_p - 1:
            break
        if (
            clean_blocks[lookback_idx].get("type") == "heading"
            and "CONTENT" in clean_blocks[lookback_idx]["plain_text"].upper()
        ):
            return lookback_idx
    return first_toc_idx


def _select_effective_toc_entries(
    parsed_entries: list[tuple[int, str, int]],
    *,
    clean_blocks: list[dict[str, Any]],
    contents_start_idx: int,
    last_toc_idx: int,
    pages_for_folio: dict[str, list[int]],
    max_toc_page: int,
    saw_roman_sub1: bool,
) -> list[tuple[str, int]]:
    toc_group_headings: list[tuple[int, str]] = []
    for idx_h in range(contents_start_idx, last_toc_idx):
        if idx_h == contents_start_idx and "CONTENT" in clean_blocks[idx_h]["plain_text"].upper():
            continue
        bh = clean_blocks[idx_h]
        if bh.get("type") == "heading" and int(bh.get("heading_level") or 2) <= 2:
            ht = bh["plain_text"].replace("\n", " ").strip()
            if ht and ht.upper().rstrip(".") not in {"CONTENTS", "TABLE OF CONTENTS", "PAGE", "PAGES"}:
                toc_group_headings.append((idx_h, ht))

    roman_chap_entries = [entry for entry in parsed_entries if _ROMAN_CHAP_ENTRY_RE.match(entry[1])]
    roman_pairs = {(r[1], r[2]) for r in roman_chap_entries}
    explicit_chap_pages = {
        tp
        for _, t, tp in parsed_entries
        if re.match(r"^\s*(?:CHAPTER|BOOK|PART|LECTURE)\b", t, re.IGNORECASE)
        or (len(roman_chap_entries) >= 4 and (t, tp) in roman_pairs)
    }
    if len(explicit_chap_pages) >= 2 and (
        saw_roman_sub1 or any(re.match(r"^\s*1\.\s+", t) for _, t, _ in parsed_entries)
    ):
        parsed_entries = [entry for entry in parsed_entries if not re.match(r"^\s*\d+\.\s+", entry[1])]

    roman_after = [entry for entry in parsed_entries if _ROMAN_CHAP_ENTRY_RE.match(entry[1])]
    if len(roman_after) >= 8 and len(parsed_entries) >= len(roman_after) * 2:
        parsed_entries = [
            entry
            for entry in parsed_entries
            if _NUMBERED_CHAPTER_TOC_RE.match(entry[1]) or CHAPTER_HEAD_RE.match(entry[1])
        ]

    non_landmark_ratio = sum(
        1 for _, t, _ in parsed_entries if not (CHAPTER_HEAD_RE.match(t) or _NUMBERED_CHAPTER_TOC_RE.match(t))
    ) / max(1, len(parsed_entries))
    entry_gaps = sorted(b - a for (_, _, a), (_, _, b) in itertools.pairwise(parsed_entries) if b >= a)
    median_gap = entry_gaps[len(entry_gaps) // 2] if entry_gaps else 999
    if len(toc_group_headings) >= 2 and len(parsed_entries) >= 25 and non_landmark_ratio >= 0.70 and median_gap <= 2:
        effective_entries: list[tuple[str, int]] = []
        for gh_idx, gh_raw in toc_group_headings:
            m_gh_p = re.match(r"^(.+?)[,\s]+(\d+)\.?\s*$", gh_raw)
            if m_gh_p:
                gh_title = m_gh_p.group(1).strip()
                cands = [p for p in pages_for_folio.get(m_gh_p.group(2), []) if p > max_toc_page]
                gh_target_p = cands[0] if cands else None
            else:
                gh_title = gh_raw.rstrip(".")
                gh_target_p = None
            if gh_target_p is None:
                gh_target_p = next((tp for ti, _, tp in parsed_entries if ti > gh_idx), None)
            if gh_target_p is not None:
                effective_entries.append((gh_title, gh_target_p))
        return effective_entries
    return [(t, tp) for _, t, tp in parsed_entries]


def _collect_toc_frontmatter_starts(
    clean_blocks: list[dict[str, Any]],
    contents_start_idx: int,
    last_toc_idx: int,
    first_target_p: int,
) -> tuple[list[tuple[int, int, str, str]], int]:
    starts: list[tuple[int, int, str, str]] = []
    seen_pre_toc_kinds: set[str] = set()
    for pre_idx in range(0, contents_start_idx):
        pre_blk = clean_blocks[pre_idx]
        if pre_blk.get("type") == "heading":
            pre_txt = pre_blk["plain_text"].replace("\n", " ").strip()
            m_pre = _FRONTMATTER_HEADING_RE.match(pre_txt)
            if m_pre:
                kw = re.sub(r"\s+", " ", m_pre.group(1).upper())
                if kw not in seen_pre_toc_kinds:
                    seen_pre_toc_kinds.add(kw)
                    pre_p = int(pre_blk["page_number"])
                    starts.append(
                        (pre_idx, pre_p, _infer_section_kind(pre_txt, pre_p), clip_section_title(pre_txt.rstrip(".")))
                    )

    starts.append((contents_start_idx, int(clean_blocks[contents_start_idx]["page_number"]), "frontmatter", "CONTENTS"))
    cursor_idx = last_toc_idx + 1
    for fm_idx in range(cursor_idx, len(clean_blocks)):
        fm_blk = clean_blocks[fm_idx]
        fm_p = int(fm_blk["page_number"])
        if fm_p >= first_target_p - 1:
            break
        if fm_blk.get("type") == "heading":
            fm_txt = fm_blk["plain_text"].replace("\n", " ").strip()
            if _FRONTMATTER_HEADING_RE.match(fm_txt):
                starts.append((fm_idx, fm_p, _infer_section_kind(fm_txt, fm_p), clip_section_title(fm_txt.rstrip("."))))
                cursor_idx = fm_idx + 1
                break
    return starts, cursor_idx


def _heading_similarity(norm_toc: list[str], norm_h: list[str]) -> float:
    sim = difflib.SequenceMatcher(None, " ".join(norm_toc[:8]), " ".join(norm_h[:8])).ratio()
    overlap = len(set(norm_toc) & set(norm_h)) / max(1, min(len(set(norm_toc)), len(set(norm_h))))
    return max(sim, overlap)


def _match_toc_entry_in_window(
    toc_title: str,
    target_p: int,
    *,
    clean_blocks: list[dict[str, Any]],
    cursor_idx: int,
    pages_with_heading_or_caption: set[int],
) -> int | None:
    best_match: tuple[float, int] | None = None
    m_sec_code = _SECTION_CODE_RE.match(toc_title)
    expected_sec_pair = (m_sec_code.group(1).upper(), m_sec_code.group(2).upper()) if m_sec_code else None

    for b_idx in range(cursor_idx, len(clean_blocks)):
        blk = clean_blocks[b_idx]
        bp = int(blk["page_number"])
        if bp < target_p - 1:
            continue
        if bp > target_p + 2:
            break
        btype_cand = blk.get("type")
        if btype_cand not in {"heading", "table_caption"}:
            if btype_cand != "margin_note" or bp in pages_with_heading_or_caption:
                continue
            m_cand = str(blk.get("plain_text") or "").replace("\n", " ").strip()
            if not (2 <= len(m_cand.split()) <= 12 and m_cand[:1].isupper() and not m_cand.endswith(".")):
                continue
        htxt = blk["plain_text"].replace("\n", " ").strip()
        if not htxt or NON_SECTION_SALUTATION_RE.match(htxt):
            continue

        cand_idx = b_idx
        if expected_sec_pair is not None:
            m_hsec = _SECTION_CODE_RE.match(htxt)
            if m_hsec and (m_hsec.group(1).upper(), m_hsec.group(2).upper()) == expected_sec_pair:
                score = 2.0 - 0.1 * abs(bp - target_p)
            elif expected_sec_pair[0] == "APPENDIX":
                continue
            else:
                stripped_toc = _SECTION_CODE_RE.sub("", toc_title).lstrip(":.- ")
                norm_toc = re.sub(r"[^a-z0-9 ]+", " ", stripped_toc.lower()).split()
                norm_h = re.sub(r"[^a-z0-9 ]+", " ", htxt.lower()).split()
                if not norm_toc or not norm_h:
                    continue
                score = _heading_similarity(norm_toc, norm_h) - 0.08 * abs(bp - target_p)
        else:
            norm_toc = re.sub(r"[^a-z0-9 ]+", " ", toc_title.lower()).split()
            norm_h = re.sub(r"[^a-z0-9 ]+", " ", htxt.lower()).split()
            score = _heading_similarity(norm_toc, norm_h) - 0.08 * abs(bp - target_p)
            if score >= 0.55 and b_idx > cursor_idx:
                prev_b = clean_blocks[b_idx - 1]
                if (
                    prev_b.get("type") == "heading"
                    and int(prev_b["page_number"]) == bp
                    and not _APPENDIX_CODE_RE.match(prev_b["plain_text"])
                ):
                    cand_idx = b_idx - 1

        if score >= 0.52 and (best_match is None or score > best_match[0]):
            best_match = (score, cand_idx)
            if score >= 1.8:
                break
    return best_match[1] if best_match is not None else None


def _lookaround_toc_entry(
    toc_title: str,
    target_p: int,
    *,
    clean_blocks: list[dict[str, Any]],
    cursor_idx: int,
) -> int | None:
    m_paren_num = re.search(r"\((\d+)\)\s*$", toc_title)
    if m_paren_num:
        sub_num = m_paren_num.group(1)
        exact_forms = {sub_num, f"({sub_num})", f"{sub_num}."}
        best_dist = 999
        lookaround_idx: int | None = None
        for r_idx in range(cursor_idx, len(clean_blocks)):
            rb = clean_blocks[r_idx]
            rp = int(rb["page_number"])
            if rp < target_p - 3:
                continue
            if rp > target_p + 3:
                break
            if (
                rb.get("type") == "heading"
                and str(rb.get("plain_text") or "").replace("\n", " ").strip() in exact_forms
            ):
                dist = abs(rp - target_p)
                if dist < best_dist:
                    best_dist = dist
                    lookaround_idx = r_idx
        return lookaround_idx

    norm_toc = re.sub(r"[^a-z0-9 ]+", " ", toc_title.lower()).split()
    if len(norm_toc) < 2:
        return None
    best_la_score = 0.0
    lookaround_idx = None
    for r_idx in range(cursor_idx, len(clean_blocks)):
        rb = clean_blocks[r_idx]
        rp = int(rb["page_number"])
        if rp < target_p - 3:
            continue
        if rp > target_p + 3:
            break
        if rb.get("type") != "heading":
            continue
        r_ht = str(rb.get("plain_text") or "").replace("\n", " ").strip()
        if not r_ht or NON_SECTION_SALUTATION_RE.match(r_ht):
            continue
        norm_rh = re.sub(r"[^a-z0-9 ]+", " ", r_ht.lower()).split()
        if not norm_rh:
            continue
        la_score = _heading_similarity(norm_toc, norm_rh) - 0.04 * abs(rp - target_p)
        if la_score >= 0.72 and la_score > best_la_score:
            best_la_score = la_score
            lookaround_idx = r_idx
    return lookaround_idx


def _fallback_toc_entry_idx(
    target_p: int,
    *,
    clean_blocks: list[dict[str, Any]],
    cursor_idx: int,
) -> int | None:
    fallback_idx = next(
        (i for i in range(cursor_idx, len(clean_blocks)) if int(clean_blocks[i]["page_number"]) >= target_p),
        None,
    )
    if fallback_idx is None:
        return None
    fb_page = int(clean_blocks[fallback_idx]["page_number"])
    if (
        clean_blocks[fallback_idx].get("type") == "body"
        and fallback_idx > 0
        and is_syntactic_prose_continuation(
            clean_blocks[fallback_idx - 1].get("tagged_text") or "",
            clean_blocks[fallback_idx].get("plain_text") or "",
        )
    ):
        adv_idx = fallback_idx + 1
        while adv_idx < len(clean_blocks) and int(clean_blocks[adv_idx]["page_number"]) == fb_page:
            adv_b = clean_blocks[adv_idx]
            if adv_b.get("type") != "body" or not is_syntactic_prose_continuation(
                clean_blocks[adv_idx - 1].get("tagged_text") or "",
                adv_b.get("plain_text") or "",
            ):
                return adv_idx
            adv_idx += 1
    return fallback_idx


def _format_anchored_toc_title(toc_title: str, chosen_blk: dict[str, Any]) -> str:
    display_title = _clean_toc_display_title(toc_title)
    if chosen_blk.get("type") != "heading":
        return display_title
    chosen_htxt = chosen_blk["plain_text"].replace("\n", " ").strip()
    m_ch = re.match(
        r"^\s*(?:CHAPTER|PART|BOOK|LECTURE)\s+([A-Z0-9IVXLCDM]+)\.?$",
        chosen_htxt,
        re.IGNORECASE,
    )
    if (
        m_ch
        and chosen_htxt.rstrip(".").upper() not in display_title.upper()
        and not re.match(r"^\s*CHAP(?:TER)?\.?\s+[A-Z0-9IVXLCDM]+\b", display_title, re.IGNORECASE)
        and not re.match(r"^\s*[IVXLCDM]+\.?\s*[—–\-]+", display_title)
    ):
        m_dup_disp = re.match(
            rf"^\s*{re.escape(m_ch.group(1))}\s*[.—–\-:]+\s*(.+)$",
            display_title,
            re.IGNORECASE,
        )
        clean_disp = m_dup_disp.group(1).strip() if m_dup_disp else display_title
        return clip_section_title(f"{chosen_htxt.rstrip('.')}: {clean_disp}")
    return display_title


def _append_post_toc_landmarks(
    starts: list[tuple[int, int, str, str]],
    clean_blocks: list[dict[str, Any]],
    cursor_idx: int,
    page_count: int,
) -> None:
    seen_post_index = any(s[2] in {"backmatter", "index"} and "INDEX" in s[3].upper() for s in starts)
    seen_the_end = False
    seen_pub_ads = False
    b_idx = cursor_idx
    while b_idx < len(clean_blocks):
        blk = clean_blocks[b_idx]
        btype_post = blk.get("type")
        if btype_post not in {"heading", "imprint"}:
            b_idx += 1
            continue
        htxt = blk["plain_text"].replace("\n", " ").strip()
        if htxt.upper().rstrip(".") == "THE END":
            seen_the_end = True
            b_idx += 1
            continue
        bp = int(blk["page_number"])
        if (
            not seen_pub_ads
            and (seen_post_index or seen_the_end or bp >= int(page_count * 0.88))
            and starts
            and bp > starts[-1][1]
            and POST_BOOK_ADVERTISEMENTS_RE.match(htxt)
        ):
            ad_idx = b_idx
            while ad_idx > 0 and int(clean_blocks[ad_idx - 1]["page_number"]) == bp and ad_idx > starts[-1][0]:
                ad_idx -= 1
            starts.append((ad_idx, bp, "backmatter", "Publisher's Advertisements"))
            seen_pub_ads = True
            b_idx += 1
            continue
        if btype_post != "heading" or seen_pub_ads:
            b_idx += 1
            continue
        is_post_landmark = bool(POST_TOC_LANDMARK_RE.match(htxt))
        is_truncated_sec = bool(
            not seen_post_index and starts and bp >= starts[-1][1] + 1 and _TRUNCATED_LANDMARK_RE.match(htxt)
        )
        if not (is_post_landmark or is_truncated_sec):
            b_idx += 1
            continue
        norm_post = htxt.rstrip(".").strip().upper()
        if starts and starts[-1][3].rstrip(".").strip().upper().startswith(norm_post):
            b_idx += 1
            continue
        consumed_sub = False
        if b_idx + 1 < len(clean_blocks):
            nxt = clean_blocks[b_idx + 1]
            if nxt.get("type") == "heading" and int(nxt["page_number"]) == bp:
                sub = nxt["plain_text"].replace("\n", " ").strip()
                if (
                    sub
                    and not POST_TOC_LANDMARK_RE.match(sub)
                    and not _TRUNCATED_LANDMARK_RE.match(sub)
                    and len(sub) > 2
                ):
                    htxt = f"{htxt.rstrip('.')}: {sub}"
                    consumed_sub = True
        p_kind = _infer_section_kind(htxt, bp)
        if p_kind in {"backmatter", "index"} and "INDEX" in norm_post:
            seen_post_index = True
        elif seen_post_index and p_kind == "chapter":
            p_kind = "backmatter"
        starts.append((b_idx, bp, p_kind, clip_section_title(htxt)))
        b_idx += 2 if consumed_sub else 1


def _split_oversized_intro_slice(
    sb_idx: int,
    sp: int,
    kind: str,
    title: str,
    eb_idx: int,
    clean_blocks: list[dict[str, Any]],
) -> list[tuple[int, int, str, str]]:
    """Split an oversized (>30p) frontmatter/introduction slice at internal non-repeated L1 headings."""
    slice_blks = clean_blocks[sb_idx:eb_idx]
    slice_ep = max((int(b["page_number"]) for b in slice_blks), default=sp)
    if kind not in {"frontmatter", "introduction"} or (slice_ep - sp) <= 30:
        return [(sb_idx, sp, kind, title)]

    norm_counts: Counter[str] = Counter(
        str(b.get("plain_text") or "").replace("\n", " ").strip().upper()
        for b in clean_blocks
        if b.get("type") == "heading"
    )
    split_points: list[tuple[int, int, str, str]] = [(sb_idx, sp, kind, title)]
    last_p = sp
    for off, b in enumerate(slice_blks):
        if off == 0 or b.get("type") != "heading" or int(b.get("heading_level") or 2) != 1:
            continue
        bp = int(b["page_number"])
        if bp < last_p + 6 or slice_ep - bp < 4:
            continue
        htxt = str(b.get("plain_text") or "").replace("\n", " ").strip()
        if (
            not htxt
            or len(htxt) > 100
            or not re.search(r"[A-Za-z]{3,}", htxt)
            or norm_counts.get(htxt.upper(), 0) > 2
            or NON_SECTION_SALUTATION_RE.match(htxt)
            or _BRACKETED_ROMAN_HEADER_RE.match(htxt)
        ):
            continue
        sub_kind = _infer_section_kind(htxt, bp)
        if sub_kind == "frontmatter":
            sub_kind = "chapter"
        split_points.append((sb_idx + off, bp, sub_kind, clip_section_title(htxt.rstrip("."))))
        last_p = bp
    return split_points


_CONTENT_BLOCK_TYPES = frozenset(
    {"body", "blockquote", "verse", "epigraph", "list_item", "table_row", "toc_entry", "index_entry", "illustration"}
)


def _make_slice_spec(kind: str, title: str, sp: int, ep: int, sb_idx: int, eb_idx: int) -> dict[str, Any]:
    return {
        "kind": kind,
        "title": title,
        "start_page": sp,
        "end_page": ep,
        "start_block_idx": sb_idx,
        "end_block_idx": eb_idx,
    }


def _build_block_sliced_specs(
    starts: list[tuple[int, int, str, str]], clean_blocks: list[dict[str, Any]], page_count: int
) -> list[dict[str, Any]]:
    expanded_starts: list[tuple[int, int, str, str]] = []
    for idx, (sb_idx, sp, kind, title) in enumerate(starts):
        eb_idx = starts[idx + 1][0] if idx + 1 < len(starts) else len(clean_blocks)
        expanded_starts.extend(_split_oversized_intro_slice(sb_idx, sp, kind, title, eb_idx, clean_blocks))
    starts = expanded_starts

    merged_starts: list[tuple[int, int, str, str]] = []
    catalog_flags: list[bool] = []
    pending_sb_idx: int | None = None
    pending_sp: int | None = None
    for idx, (sb_idx, sp, kind, title) in enumerate(starts):
        eb_idx = starts[idx + 1][0] if idx + 1 < len(starts) else len(clean_blocks)
        slice_blks = clean_blocks[sb_idx:eb_idx]
        if not any(b.get("type") in _CONTENT_BLOCK_TYPES for b in slice_blks) and idx + 1 < len(starts):
            if pending_sb_idx is None:
                pending_sb_idx, pending_sp = sb_idx, sp
            continue
        eff_sb = pending_sb_idx if pending_sb_idx is not None else sb_idx
        eff_sp = pending_sp if pending_sp is not None else sp
        pending_sb_idx = pending_sp = None
        is_pub_catalog = sum(str(b.get("plain_text") or "").count("(Price ") for b in slice_blks) >= 3
        if is_pub_catalog and kind == "chapter" and CHAPTER_HEAD_RE.match(title):
            cat_off = next((i for i, sb in enumerate(slice_blks) if "(Price " in str(sb.get("plain_text") or "")), None)
            if cat_off is not None and cat_off > 0:
                cat_p = int(slice_blks[cat_off]["page_number"])
                if cat_p > eff_sp:
                    page_first_off = next(
                        (i for i, sb in enumerate(slice_blks) if int(sb["page_number"]) == cat_p), cat_off
                    )
                    if page_first_off > 0:
                        merged_starts.append((eff_sb, eff_sp, kind, title))
                        catalog_flags.append(False)
                        merged_starts.append(
                            (sb_idx + page_first_off, cat_p, "backmatter", "Catalogue & Advertisements")
                        )
                        catalog_flags.append(True)
                        continue
        if is_pub_catalog and kind == "chapter":
            kind = "backmatter"
        if is_pub_catalog and merged_starts and catalog_flags[-1] and eff_sp <= merged_starts[-1][1] + 2:
            prev_sb, prev_sp, prev_k, prev_t = merged_starts[-1]
            if len(title) > len(prev_t) and prev_t.lower() in title.lower():
                merged_starts[-1] = (prev_sb, prev_sp, prev_k, title)
            continue
        merged_starts.append((eff_sb, eff_sp, kind, title))
        catalog_flags.append(is_pub_catalog)

    if merged_starts:
        starts = merged_starts

    specs: list[dict[str, Any]] = []
    if starts[0][0] > 0:
        fm_end_idx = starts[0][0]
        fm_pages = [int(b["page_number"]) for b in clean_blocks[:fm_end_idx]]
        fm_ep = max(fm_pages) if fm_pages else max(1, starts[0][1] - 1)
        specs.append(_make_slice_spec("frontmatter", "Frontmatter", 1, fm_ep, 0, fm_end_idx))

    for idx, (sb_idx, sp, kind, title) in enumerate(starts):
        if len(starts) == 1 and kind in {"frontmatter", "introduction"}:
            kind = "chapter"
        eb_idx = starts[idx + 1][0] if idx + 1 < len(starts) else len(clean_blocks)
        if eb_idx <= sb_idx:
            continue
        slice_pages = [int(b["page_number"]) for b in clean_blocks[sb_idx:eb_idx]]
        ep = max(slice_pages) if slice_pages else (page_count if idx + 1 == len(starts) else sp)
        if idx + 1 < len(starts) and starts[idx + 1][1] > sp:
            ep = max(ep, starts[idx + 1][1] - 1)
        elif idx + 1 == len(starts):
            ep = max(ep, page_count)
        specs.append(_make_slice_spec(kind, title, sp, ep, sb_idx, eb_idx))
    return specs


def _resolve_toc_anchored_specs(
    clean_blocks: list[dict[str, Any]],
    folio_by_page: dict[int, str],
    page_count: int,
) -> list[dict[str, Any]] | None:
    """When the volume prints a sequential frontmatter `CONTENTS` table (`toc_entry` blocks), anchor section
    starts deterministically to major structural landmarks without slicing analytic topic indexes into fragments.
    """
    max_front_toc_page = max(35, int(page_count * 0.25))
    toc_blocks = [
        (i, b)
        for i, b in enumerate(clean_blocks)
        if b.get("type") == "toc_entry" and int(b["page_number"]) <= max_front_toc_page
    ]
    if len(toc_blocks) < 2:
        return None

    max_toc_page = max(int(b["page_number"]) for _, b in toc_blocks)
    pages_for_folio: dict[str, list[int]] = {}
    for pnum, fol in sorted(folio_by_page.items()):
        pages_for_folio.setdefault(fol.strip().lower(), []).append(pnum)

    active_group_by_tb_idx = _scan_toc_active_groups(clean_blocks, toc_blocks[0][0], toc_blocks[-1][0])
    parsed_entries, raw_arabic_seq, saw_roman_sub1 = _parse_toc_entries(
        clean_blocks, toc_blocks, active_group_by_tb_idx, pages_for_folio, max_toc_page, page_count
    )
    if len(parsed_entries) < 2:
        return None

    if len(raw_arabic_seq) >= 4:
        backward_jumps = sum(1 for a, b in itertools.pairwise(raw_arabic_seq) if b < a)
        if backward_jumps >= max(2, int((len(raw_arabic_seq) - 1) * 0.25)):
            return None

    contents_start_idx = _find_contents_start_idx(clean_blocks, toc_blocks[0][0])
    last_toc_idx = toc_blocks[-1][0]
    effective_entries = _select_effective_toc_entries(
        parsed_entries,
        clean_blocks=clean_blocks,
        contents_start_idx=contents_start_idx,
        last_toc_idx=last_toc_idx,
        pages_for_folio=pages_for_folio,
        max_toc_page=max_toc_page,
        saw_roman_sub1=saw_roman_sub1,
    )
    first_target_p = effective_entries[0][1] if effective_entries else page_count
    starts, cursor_idx = _collect_toc_frontmatter_starts(clean_blocks, contents_start_idx, last_toc_idx, first_target_p)
    pages_with_heading_or_caption = {
        int(b["page_number"]) for b in clean_blocks if b.get("type") in {"heading", "table_caption"}
    }

    for toc_title, target_p in effective_entries:
        if target_p <= max_toc_page:
            continue
        chosen_idx = _match_toc_entry_in_window(
            toc_title,
            target_p,
            clean_blocks=clean_blocks,
            cursor_idx=cursor_idx,
            pages_with_heading_or_caption=pages_with_heading_or_caption,
        )
        if chosen_idx is None:
            chosen_idx = _lookaround_toc_entry(toc_title, target_p, clean_blocks=clean_blocks, cursor_idx=cursor_idx)
        if chosen_idx is None:
            chosen_idx = _fallback_toc_entry_idx(target_p, clean_blocks=clean_blocks, cursor_idx=cursor_idx)
        if chosen_idx is None:
            continue

        actual_p = int(clean_blocks[chosen_idx]["page_number"])
        display_title = _format_anchored_toc_title(toc_title, clean_blocks[chosen_idx])
        if clean_blocks[chosen_idx].get("type") == "heading":
            chosen_idx = pull_back_preceding_part_divider(clean_blocks, chosen_idx, cursor_idx)
        if starts and actual_p == starts[-1][1] and not CHAPTER_HEAD_RE.match(display_title):
            continue
        starts.append((chosen_idx, actual_p, _infer_section_kind(display_title, actual_p), display_title))
        cursor_idx = chosen_idx + 1

    _append_post_toc_landmarks(starts, clean_blocks, cursor_idx, page_count)
    return _build_block_sliced_specs(starts, clean_blocks, page_count)

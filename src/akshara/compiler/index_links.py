"""Shared index-locator collection and HTML linkification across Hugo and Web readers (`D63`)."""

from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Callable
from typing import Any

_ANY_FOLIO_RE = re.compile(r"\[\[(?:FN)?FOLIO:(\d+):(.*?)\]\]")
_STRIP_HTML_TAGS_RE = re.compile(r"<[^>]+>")
_SUFFIX_QUAL_PAT = r"(?:\s*\([2-9]\)|\s+(?:ff\.?|f\.|nn\.?|n\.|et\s+seq\.?|sqq\.?|sq\.)(?!\w))*"
_INDEX_LOCATOR_NUM_RE = re.compile(
    rf"(?:(?<=,\s)|(?<=;\s)|(?<=:\s)|(?<=\.\s)|(?<=[–—-]))(\d{{1,4}}|[ivxlcdm]{{1,7}})(?={_SUFFIX_QUAL_PAT}(?:\s*[,;.:]|\s*[–—-]\s*(?:\d+|[ivxlcdm]+)(?!\w)|\s*$))"
    r"|(?-i:(?<![\w.\u0300-\u036f\u1ab0-\u1aff\u1dc0-\u1dff\u20d0-\u20ff\ufe20-\ufe2f])([ivx]{1,5})(?=\.(?:\s+\d|\s*$)))",
    re.IGNORECASE,
)
_INDEX_VOL_MARKER_END_RE = re.compile(r"(?:^|[\s(,;:])([ivx]{1,5})\.$")
_INDEX_LEADING_LOCATOR_RE = re.compile(
    rf"^(\s*)(\d{{1,4}}|[ivxlcdm]{{1,7}})(?={_SUFFIX_QUAL_PAT}(?:\s*[,;.:]|\s*[–—-]\s*(?:\d+|[ivxlcdm]+)(?!\w)|\s*$))",
    re.IGNORECASE,
)
_MIDWORD_ROMAN_HYPHEN_RE = re.compile(r"[^\W\d_][\u0300-\u036f\u1ab0-\u1aff\u1dc0-\u1dff\u20d0-\u20ff\ufe20-\ufe2f]*-$")
_RANGE_LEFT_ROMAN_RE = re.compile(r"(?:^|[\s,;:.(\[])([ivxlcdm]{1,7})\s*[–—-]\s*$", re.IGNORECASE)
_PROSE_DATE_RANGE_BEFORE_RE = re.compile(
    r"\b(?:in|of|from|between|during|since|until|till|dated|anno|year|years|reign|famine|war)\s+\d{1,4}\s*[–—-]\s*$",
    re.IGNORECASE,
)
_THOUSANDS_ZERO_TAIL_RE = re.compile(r"^,\s*0\d{2}(?!\d)")
_MULTI_GROUP_NUM_TAIL_RE = re.compile(r"^,\d{2,3},\d{3}(?!\d)")
_CURRENCY_BEFORE_RE = re.compile(r"(?:£|Rs\.?|₹|\$|rupees?|pounds?|dollars?)\s*$", re.IGNORECASE)
_CURRENCY_GROUP_BEFORE_RE = re.compile(r"(?:£|Rs\.?|₹|\$|rupees?|pounds?|dollars?)\s*\d[\d,]*,$", re.IGNORECASE)
_UNIT_OR_PENCE_AFTER_RE = re.compile(
    r"^\s*(?:[ds]\.(?!\w)|in\.(?!\w)|(?:st|nd|rd|th|oz\.?|lbs?\.?|cwts?\.?|tons?|mds?\.?|seers?|ft\.?|per\s+cent|%)\b)",
    re.IGNORECASE,
)
_INDEX_ABBREV_DOT_END_RE = re.compile(
    r"\b(?:n|no|nos|pp?|vol|vols|ff|seq|cf|q\.v|etc|ib|ibid|id|op|cit)\.$",
    re.IGNORECASE,
)
_INDEX_ERA_BEFORE_RE = re.compile(
    r"\b(?:b\.\s*c\.?|a\.\s*d\.?|a\.\s*h\.?|b\.c\.?|a\.d\.?|a\.h\.?|samvat|śaka|saka)\s*(?:[–—-]\s*\d{1,4}\s*)?$",
    re.IGNORECASE,
)
_INDEX_ERA_AFTER_RE = re.compile(
    r"^\s*(?:[–—-]\s*\d{1,4}\s*)?(?:b\.\s*c\.?|a\.\s*d\.?|a\.\s*h\.?|b\.c\.?|a\.d\.?|a\.h\.?)(?!\w)",
    re.IGNORECASE,
)
_INDEX_STRUCT_PREFIX_RE = re.compile(
    r"(?:^|[\s(,;])(?:ch(?:ap(?:ter)?s?)?|app(?:x|endix)?|vol(?:ume)?s?|bks?|books?|pts?|parts?|sec(?:tion)?s?|sects?|art(?:icle)?s?|ser|series|fasc|no|nos|figs?|fig(?:ure)?s?|pls?|plates?|tab(?:le)?s?)\.?\s*$",
    re.IGNORECASE,
)
_INDEX_QV_BEFORE_RE = re.compile(r"(?:^|[\s(,;])(?:q{1,2}|s)\.\s*$", re.IGNORECASE)
_INDEX_DOUBLE_INITIAL_RE = re.compile(r"(?:^|[\s(,;])[A-Za-z]\.\s+[A-Za-z]\.\s*$")
_INDEX_SINGLE_INITIAL_RE = re.compile(r"(?:^|[\s(,;])([A-Za-z])\.\s*$")
_RANGE_LEFT_NUM_RE = re.compile(r"(?:^|[\s,;:.(])(\d{1,4})\s*[–—-]\s*$")
_BOOK_VOL_RE = re.compile(r"\bvol(?:ume)?\.?\s*([IVX]{1,5}|\d{1,2})\b(?!\s*,\s*No\.?)", re.IGNORECASE)
_FRONT_BACK_KINDS = frozenset({"frontmatter", "preface", "contents", "half_title", "title_page", "colophon", "index"})
_ROMAN_VALS = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}


def _roman_to_int(tok: str) -> int | None:
    s = tok.strip().lower()
    if not s or any(ch not in _ROMAN_VALS for ch in s):
        return None
    total = 0
    prev = 0
    for ch in reversed(s):
        val = _ROMAN_VALS[ch]
        total = total - val if val < prev else total + val
        prev = val
    return total if total > 0 else None


def infer_book_volume(ast_doc: dict[str, Any]) -> int | None:
    """Infer an edition's volume number from `metadata` without hardcoding any `book_id`."""
    meta = ast_doc.get("metadata") or {}
    if meta.get("volume") is not None:
        raw_v = str(meta["volume"]).strip()
        if raw_v.isdigit():
            return int(raw_v)
        rv = _roman_to_int(raw_v)
        if rv is not None:
            return rv
    for field in ("title", "subtitle"):
        txt = str(meta.get(field) or "")
        m = _BOOK_VOL_RE.search(txt)
        if m:
            tok = m.group(1)
            return int(tok) if tok.isdigit() else _roman_to_int(tok)
    return None


def collect_folio_targets(
    sections: list[dict[str, Any]],
    *,
    slug_fn: Callable[[dict[str, Any], int], str] | None = None,
) -> dict[str, tuple[str, int]]:
    """Map printed folio strings to `(slug, page_number)`, prioritizing body sections over frontmatter."""
    targets: dict[str, tuple[str, int]] = {}
    body_passes = [
        [
            (idx, sec)
            for idx, sec in enumerate(sections)
            if str(sec.get("kind") or "chapter").lower() not in _FRONT_BACK_KINDS
        ],
        [
            (idx, sec)
            for idx, sec in enumerate(sections)
            if str(sec.get("kind") or "chapter").lower() in _FRONT_BACK_KINDS
        ],
    ]
    for is_front_back, group in enumerate(body_passes):
        for idx, sec in group:
            slug = slug_fn(sec, idx) if slug_fn is not None else str(sec["slug"])

            def _rec(pnum: int, fol_raw: str | None, *, _fb: int = is_front_back, _slug: str = slug) -> None:
                fol_clean = str(fol_raw or "").strip()
                if not fol_clean or fol_clean.lower().startswith("leaf "):
                    return
                if _fb and fol_clean.isdigit() and fol_clean in targets:
                    return
                if fol_clean not in targets:
                    targets[fol_clean] = (_slug, pnum)

            for node in sec.get("nodes") or []:
                k = node.get("kind")
                if k in {"page_anchor", "missing_page_banner"}:
                    p = int(node["page_number"])
                    pf = node.get("printed_folio")
                    _rec(p, pf if pf is not None else (None if is_front_back else str(p)))
                    continue
                for field in ("tagged_text", "caption_tagged"):
                    val = node.get(field)
                    if isinstance(val, str) and "FOLIO:" in val:
                        for m in _ANY_FOLIO_RE.finditer(val):
                            _rec(int(m.group(1)), m.group(2))
                for mn in node.get("margin_notes") or []:
                    mt = str(mn.get("tagged_text") or "")
                    if "FOLIO:" in mt:
                        for m in _ANY_FOLIO_RE.finditer(mt):
                            _rec(int(m.group(1)), m.group(2))
                if k == "table":
                    for row in [*(node.get("header_rows") or []), *(node.get("body_rows") or [])]:
                        for cell in row.get("cells") or []:
                            ct = str(cell.get("tagged_text") or "")
                            if "FOLIO:" in ct:
                                for m in _ANY_FOLIO_RE.finditer(ct):
                                    _rec(int(m.group(1)), m.group(2))
            for fn in sec.get("footnotes") or []:
                ft = str(fn.get("tagged_text") or "")
                if "FOLIO:" in ft:
                    for m in _ANY_FOLIO_RE.finditer(ft):
                        _rec(int(m.group(1)), m.group(2))
    return targets


def index_line_continues_locators(prev_plain: str) -> bool:
    s = prev_plain.rstrip()
    if not s:
        return False
    if not s.endswith((".", "?", "!")) or _INDEX_ABBREV_DOT_END_RE.search(s):
        return True
    m_vol = _INDEX_VOL_MARKER_END_RE.search(s)
    if m_vol:
        before_vol = s[: m_vol.start(1)]
        if not _INDEX_QV_BEFORE_RE.search(before_vol) and not _INDEX_STRUCT_PREFIX_RE.search(before_vol):
            vol_n = _roman_to_int(m_vol.group(1))
            return vol_n is not None and 1 <= vol_n <= 20
    return False


def _is_midword_roman_hyphen(tok: str, *, before_seg: str, before_txt: str, after_txt: str) -> bool:
    if not _MIDWORD_ROMAN_HYPHEN_RE.search(before_txt):
        return False
    if after_txt.startswith("-"):
        return True
    m_r = _RANGE_LEFT_ROMAN_RE.search(before_seg) or _RANGE_LEFT_ROMAN_RE.search(before_txt)
    if not m_r:
        return True
    left_rom = m_r.group(1)
    if left_rom.islower() != tok.islower() or _roman_to_int(left_rom) is None:
        return True
    prefix_before_left = before_txt[: len(before_txt) - len(m_r.group(0))]
    return bool(_INDEX_STRUCT_PREFIX_RE.search(prefix_before_left))


def _is_non_locator_token_context(
    tok: str,
    *,
    before_seg: str,
    before_txt: str,
    after_txt: str,
    era_after: str,
) -> bool:
    if _INDEX_ERA_BEFORE_RE.search(before_txt) or _INDEX_ERA_AFTER_RE.search(era_after):
        return True
    if not tok.isdigit() and (
        (before_txt and unicodedata.category(before_txt[-1])[0] in {"L", "M", "N"})
        or _is_midword_roman_hyphen(tok, before_seg=before_seg, before_txt=before_txt, after_txt=after_txt)
    ):
        return True
    if tok.isdigit():
        if (
            _THOUSANDS_ZERO_TAIL_RE.match(after_txt)
            or _MULTI_GROUP_NUM_TAIL_RE.match(after_txt)
            or _CURRENCY_BEFORE_RE.search(before_txt)
            or _UNIT_OR_PENCE_AFTER_RE.match(after_txt)
            or _PROSE_DATE_RANGE_BEFORE_RE.search(before_txt)
        ):
            return True
        if re.search(r"\d,$", before_seg) and (tok.startswith("0") or _CURRENCY_GROUP_BEFORE_RE.search(before_txt)):
            return True
    return False


def _expand_range_locator(tok: str, before_seg: str, before_txt: str = "") -> str | None:
    if tok.isdigit():
        m_rng = _RANGE_LEFT_NUM_RE.search(before_seg)
        if not m_rng:
            return tok
        left_num = m_rng.group(1)
        if len(tok) < len(left_num):
            expanded = left_num[: len(left_num) - len(tok)] + tok
            return expanded if int(expanded) > int(left_num) else None
        return tok if int(tok) > int(left_num) else None

    m_rom = _RANGE_LEFT_ROMAN_RE.search(before_seg) or _RANGE_LEFT_ROMAN_RE.search(before_txt)
    if not m_rom:
        return tok
    left_rom = m_rom.group(1)
    lv = _roman_to_int(left_rom)
    rv = _roman_to_int(tok)
    if lv is None or rv is None or left_rom.islower() != tok.islower():
        return tok
    if rv > lv:
        return tok
    if re.match(r"^(?:ix|iv|v?i{1,3})$", tok, re.IGNORECASE):
        prefix = re.sub(r"(?:ix|iv|v?i{0,3})$", "", left_rom, flags=re.IGNORECASE)
        if prefix:
            cand = prefix + tok
            cv = _roman_to_int(cand)
            if cv is not None and cv > lv:
                return cand
    return None


def _replace_index_locator_token(
    tok: str,
    start: int,
    end: int,
    *,
    seg: str,
    prefix_plain: str,
    suffix_plain: str,
    next_line_plain: str,
    folio_targets: dict[str, tuple[str, int]],
    build_href: Callable[[str, int], str],
    format_link: Callable[[str, str, int], str] | None,
    book_volume: int | None,
    cur_vol: list[int | None],
) -> str:
    before_seg = seg[:start]
    before_txt = prefix_plain + before_seg
    after_seg = seg[end:]
    after_txt = after_seg + suffix_plain
    era_after = f"{after_txt} {next_line_plain}" if (next_line_plain and not after_txt.strip()) else after_txt

    if _is_non_locator_token_context(
        tok, before_seg=before_seg, before_txt=before_txt, after_txt=after_txt, era_after=era_after
    ):
        return tok
    if re.search(r"\bvol(?:ume)?\.?\s*$", before_txt, re.I):
        vol_n = int(tok) if tok.isdigit() else _roman_to_int(tok)
        if vol_n is not None:
            cur_vol[0] = vol_n
        return tok
    if _INDEX_STRUCT_PREFIX_RE.search(before_txt):
        return tok
    if tok.lower() == "v" and _INDEX_QV_BEFORE_RE.search(before_txt):
        return tok

    # Volume markers like "i. 23, 45; ii. 10; iii. 96" or "and i. 2" update active volume;
    # so does a mark followed directly by other marks ("iii. i. 33", D69), which is never a folio.
    if (
        tok.islower()
        and (
            re.match(r"^\.\s+(?:[ivx]{1,5}\.\s+)*\d", after_txt)
            or (book_volume is not None and re.match(r"^\.(?:\s+[ivx]{1,5}\.)*\s*$", after_txt))
        )
        and (not before_txt or before_txt[-1] in " \t\n,;:.(")
    ):
        vol_n = _roman_to_int(tok)
        if vol_n is not None and 1 <= vol_n <= 20:
            cur_vol[0] = vol_n
            return tok

    if _INDEX_DOUBLE_INITIAL_RE.search(before_txt):
        return tok
    m_init = _INDEX_SINGLE_INITIAL_RE.search(before_txt)
    if m_init:
        ltr = m_init.group(1).lower()
        if ltr not in {"p", "i", "v", "x"} or (ltr in {"i", "v", "x"} and cur_vol[0] is None):
            return tok

    if book_volume is not None and cur_vol[0] is not None and cur_vol[0] != book_volume:
        return tok

    lookup_tok = _expand_range_locator(tok, before_seg, before_txt)
    if lookup_tok is None:
        return tok

    # A Roman numeral in capitals (regnal or table number, initial) only matches a folio printed in
    # capitals; it never falls back to the lowercase front-matter folio (D70).
    hit = folio_targets.get(lookup_tok)
    if hit is None and not lookup_tok.isupper():
        hit = folio_targets.get(lookup_tok.lower())
    if not hit:
        return tok
    t_slug, t_pnum = hit
    if format_link is not None:
        return format_link(tok, t_slug, t_pnum)
    return f'<a class="index-folio-link" href="{html.escape(build_href(t_slug, t_pnum))}">{html.escape(tok)}</a>'


def linkify_index_folios_html(
    rendered_html: str,
    *,
    folio_targets: dict[str, tuple[str, int]] | None,
    build_href: Callable[[str, int], str],
    allow_leading_locator: bool = False,
    book_volume: int | None = None,
    entry_volume_state: list[int | None] | None = None,
    format_link: Callable[[str, str, int], str] | None = None,
    next_line_plain: str = "",
) -> str:
    if not folio_targets or not rendered_html:
        return rendered_html
    if entry_volume_state is not None and not allow_leading_locator:
        entry_volume_state[0] = None
    cur_vol: list[int | None] = [entry_volume_state[0] if entry_volume_state is not None else None]

    parts = re.split(
        r"(<a\b[\s\S]*?</a>|<button\b[\s\S]*?</button>"
        r"|<span\b[^>]*\bclass=[\"'][^\"']*\bfolio-(?:turn|trigger)\b[^\"']*[\"'][^>]*>[\s\S]*?</span>"
        r"|\[\[[A-Z]+:[^\]]*\]\]"
        r"|<[^>]+>)",
        rendered_html,
    )
    plain_parts = [
        (
            "\n"
            if p.lower().startswith("<br")
            else ("" if p.startswith("[[") else (_STRIP_HTML_TAGS_RE.sub("", p) if i % 2 == 1 else p))
        )
        for i, p in enumerate(parts)
    ]
    out: list[str] = []
    for idx, seg in enumerate(parts):
        if idx % 2 == 1 or not seg:
            out.append(seg)
            continue
        prefix_plain = "".join(plain_parts[:idx])
        suffix_plain = "".join(plain_parts[idx + 1 :])

        def _repl_tok(
            tok: str,
            start: int,
            end: int,
            *,
            _seg: str = seg,
            _pre: str = prefix_plain,
            _suf: str = suffix_plain,
        ) -> str:
            return _replace_index_locator_token(
                tok,
                start,
                end,
                seg=_seg,
                prefix_plain=_pre,
                suffix_plain=_suf,
                next_line_plain=next_line_plain,
                folio_targets=folio_targets,
                build_href=build_href,
                format_link=format_link,
                book_volume=book_volume,
                cur_vol=cur_vol,
            )

        prev_tag = parts[idx - 1] if idx >= 1 else ""
        can_lead = (idx == 0 and allow_leading_locator) or (
            idx >= 2 and ("folio-turn" in prev_tag or "folio-trigger" in prev_tag)
        )
        lead_done = 0
        lead_out = ""
        if idx == 0:
            m_vol_lead = re.match(r"^(\s*)([ivxlcdm]{1,5})(?=\.\s+\d)", seg)
            if m_vol_lead:
                vol_n = _roman_to_int(m_vol_lead.group(2))
                if vol_n is not None and 1 <= vol_n <= 20:
                    cur_vol[0] = vol_n
                    lead_done = m_vol_lead.end(2)
                    lead_out = m_vol_lead.group(0)
        if not lead_done and can_lead:
            m_lead = _INDEX_LEADING_LOCATOR_RE.match(seg)
            if m_lead:
                lead_done = m_lead.end(2)
                lead_out = f"{m_lead.group(1)}{_repl_tok(m_lead.group(2), m_lead.start(2), m_lead.end(2))}"
        tail_seg = seg[lead_done:]
        tail_out = _INDEX_LOCATOR_NUM_RE.sub(
            lambda m, _ld=lead_done, _rt=_repl_tok: _rt(
                m.group(1) or m.group(2),
                _ld + m.start(1 if m.group(1) is not None else 2),
                _ld + m.end(1 if m.group(1) is not None else 2),
            ),
            tail_seg,
        )
        out.append(lead_out + tail_out)

    if entry_volume_state is not None:
        entry_volume_state[0] = cur_vol[0]
    return "".join(out)


def linkify_index_entry_lines(
    raw_lines: list[str],
    rendered_lines_html: list[str],
    *,
    folio_targets: dict[str, tuple[str, int]] | None,
    build_href: Callable[[str, int], str],
    book_volume: int | None = None,
) -> list[str]:
    """Linkify a multi-line index entry line-by-line while preserving cross-line volume and era (`B.C.`) context."""
    plain_lines = [re.sub(r"<[^>]+>", "", ln).strip() for ln in raw_lines]
    vol_state: list[int | None] = [None]
    out: list[str] = []
    for i, ln_html in enumerate(rendered_lines_html):
        prev_plain = plain_lines[i - 1] if i > 0 else ""
        next_plain = plain_lines[i + 1] if i + 1 < len(plain_lines) else ""
        out.append(
            linkify_index_folios_html(
                ln_html,
                folio_targets=folio_targets,
                build_href=build_href,
                allow_leading_locator=index_line_continues_locators(prev_plain),
                book_volume=book_volume,
                entry_volume_state=vol_state,
                next_line_plain=next_plain,
            )
        )
    return out


def linkify_index_folios_tagged(
    tagged_text: str,
    *,
    folio_targets: dict[str, tuple[str, int]] | None,
    book_volume: int | None = None,
    allow_leading_locator: bool = False,
    entry_volume_state: list[int | None] | None = None,
) -> str:
    """Wrap matched index folio locators in `[[IDXLINK:page_number:token]]` for non-HTML renderers (e.g. Typst)."""
    return linkify_index_folios_html(
        tagged_text,
        folio_targets=folio_targets,
        build_href=lambda _slug, pnum: f"#page-{pnum}",
        allow_leading_locator=allow_leading_locator,
        book_volume=book_volume,
        entry_volume_state=entry_volume_state,
        format_link=lambda tok, _slug, pnum: f"[[IDXLINK:{pnum}:{tok}]]",
    )

"""Printed frontmatter `toc_entry` parser and hyperlinking helpers (`F2.2`).

Shared across One-Page HTML, EPUB 3, Editorial Web Reader, Hugo, and Typst PDF so printed
Table of Contents lines with trailing Roman or Arabic folios (`FOREWORD . . . vii`,
`I. <sc>The Dutt Family</sc> . . . 1`, `Introduction .. i—xlii`) lose ugly raw dot leaders
and gain live folio links, while synopsis-only lines, backmatter publisher advertisements,
and non-target years stay plain `.toc` lines.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from akshara.compiler.index_links import collect_folio_targets
from akshara.core.tags import parse_tagged_text, serialize_tagged_text

_FRONT_ROMAN_KINDS = frozenset({"frontmatter", "preface", "introduction", "contents", "half_title", "title_page"})
_BODY_ARABIC_EXCLUDE = frozenset(
    {"frontmatter", "preface", "contents", "half_title", "title_page", "colophon", "index"}
)
_LINKABLE_TOC_SECTION_KINDS = frozenset({"frontmatter", "contents", "preface", "introduction", "appendix"})
_ROMAN_RE = re.compile(r"^(?!$)M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})$", re.IGNORECASE)
_PAGE_COL_HEADER_RE = re.compile(
    r"^\s*((?:</?(?:sc|i|b)>|\s)*pages?\.?(?:</?(?:sc|i|b)>|\s)*)\n+([\s\S]+)$", re.IGNORECASE
)
_RAW_LEADER_RUN_RE = re.compile(r"(?:\.\s*){2,}|[·…]{2,}|(?:\s+[-–—]){2,}")
_DANGLING_QUAL_END_RE = re.compile(r"\b(?:page|pages|to\s+face|facing)\s*$", re.IGNORECASE)
_LEADER_TAIL_RE = re.compile(
    r"^(.*?)(?:\s*(?:(?:\.\s*){2,}|(?:[·…]\s*)+|(?:\s+[-–—]){2,})\s*)"
    r"(?:(?:to\s+face(?:\s+pages?)?|facing(?:\s+pages?)?|pages?|pp?\.)\s+)?"
    r"([ivxlcdmIVXLCDM]{1,8}|\d{1,4})\.?(?:\s*(?:--|[–—-]|,)\s*([ivxlcdmIVXLCDM]{1,8}|\d{1,4})\.?)?\s*$",
    re.IGNORECASE,
)
_QUALIFIED_TAIL_RE = re.compile(
    r"^(.*?[^\s.—–\-])(?:\s+\.|\.)?\s+"
    r"(?:to\s+face(?:\s+pages?)?|facing(?:\s+pages?)?|pages?)\s+"
    r"([ivxlcdmIVXLCDM]{1,8}|\d{1,4})\.?(?:\s*(?:--|[–—-]|,)\s*([ivxlcdmIVXLCDM]{1,8}|\d{1,4})\.?)?\s*$",
    re.IGNORECASE,
)
_PLAIN_TAIL_RE = re.compile(
    r"^(.*?[^\s.—–\-])(\s+)([ivxlcdmIVXLCDM]{1,8}|\d{1,4})(?:\s*(?:--|[–—-])\s*([ivxlcdmIVXLCDM]{1,8}|\d{1,4}))?\s*$"
)
_NON_TOC_LABEL_END_RE = re.compile(
    r"(?:\b(?:in|of|to|from|since|until|about|after|before|between|during|anno|year|years|vol|vols|no|nos|"
    r"part|book|chap|chapter|section|sect|appendix|plate|table|fig|page|pages|p|pp|face|facing)\.?|"
    r"\b(?:b\.\s*c|a\.\s*d)\.?|[,;:])$",
    re.IGNORECASE,
)
_BARE_STRUCTURAL_LABEL_RE = re.compile(
    r"^(?:chapter|chap|book|part|section|sect|appendix|volume|vol|lecture|letter|plate|table|no)\.?$", re.IGNORECASE
)
_COMPLETED_LINE_RE = re.compile(
    r"(?:(?:\.\s*){2,}|(?:[·…]\s*)+|(?:\s+[-–—]){2,})\s*"
    r"(?:(?:to\s+face(?:\s+pages?)?|facing(?:\s+pages?)?|pages?|pp?\.)\s+)?"
    r"(?:[ivxlcdmIVXLCDM]{1,8}|\d{1,4})\.?\s*$",
    re.IGNORECASE,
)
_BARE_FOLIO_LINE_RE = re.compile(r"^\s*(?:[ivxlcdmIVXLCDM]{1,8}|\d{1,4})\.?\s*$")
_STACKED_CONSECUTIVE_FOLIOS_RE = re.compile(r"(\d{1,4})\s*\n\s*(\d{1,4})(\s*)$")


@dataclass(frozen=True, slots=True)
class PrintedTocLink:
    label_tagged: str
    folio_display: str
    target_slug: str
    target_page: int
    header_prefix_tagged: str = ""
    end_target_slug: str | None = None
    end_target_page: int | None = None


def should_link_section_toc(sec: dict[str, Any]) -> bool:
    """Enable printed `toc_entry` linking only for genuine frontmatter/TOC/illustration/appendix lists,
    excluding `backmatter` publisher advertisements and demoted `original_volume` leaves.
    """
    if sec.get("reading_group") == "original_volume":
        return False
    return str(sec.get("kind") or "").strip().lower() in _LINKABLE_TOC_SECTION_KINDS


def collect_toc_folio_targets(
    sections: list[dict[str, Any]],
    *,
    slug_fn: Callable[[dict[str, Any], int], str] | None = None,
    allowed_pages_by_slug: dict[str, set[int]] | None = None,
) -> dict[str, tuple[str, int]]:
    """Build a printed-folio lookup prioritizing frontmatter sections for lowercase Roman (`i..l`)
    and body sections for Arabic (`1..999`), including each section's `printed_start_folio`.
    """
    base = collect_folio_targets(sections, slug_fn=slug_fn)

    def _ok(slug: str, pnum: int) -> bool:
        return allowed_pages_by_slug is None or pnum in allowed_pages_by_slug.get(slug, set())

    targets: dict[str, tuple[str, int]] = {k: v for k, v in base.items() if _ok(v[0], v[1])}
    indexed = [(i, s, slug_fn(s, i) if slug_fn is not None else str(s["slug"])) for i, s in enumerate(sections)]

    for pass_body in (True, False):
        for _, sec, slug in indexed:
            sk = str(sec.get("kind") or "chapter").lower()
            if (sk not in _BODY_ARABIC_EXCLUDE) != pass_body:
                continue
            p0 = int(sec.get("start_page") or 0)
            psf = str(sec.get("printed_start_folio") or "").strip()
            if p0 > 0 and psf.isdigit() and _ok(slug, p0) and (pass_body or psf not in targets):
                targets.setdefault(psf, (slug, p0))

    roman_seen: set[str] = set()
    for front_pass in (True, False):
        for _, sec, slug in indexed:
            sk = str(sec.get("kind") or "chapter").lower()
            if (sk in _FRONT_ROMAN_KINDS) != front_pass:
                continue
            p0, psf = int(sec.get("start_page") or 0), str(sec.get("printed_start_folio") or "").strip()
            cands = [(psf, p0)] if (p0 > 0 and psf) else []
            cands.extend(
                (str(n["printed_folio"]).strip(), int(n["page_number"]))
                for n in sec.get("nodes") or []
                if n.get("kind") in {"page_anchor", "missing_page_banner"} and n.get("printed_folio")
            )
            for fol, pnum in cands:
                if fol.islower() and _ROMAN_RE.fullmatch(fol) and fol not in roman_seen and _ok(slug, pnum):
                    targets[fol] = (slug, pnum)
                    roman_seen.add(fol)
    return targets


def _lookup_toc_folio(
    tok: str, folio_targets: dict[str, tuple[str, int]], *, has_leaders: bool
) -> tuple[str, int] | None:
    clean = tok.rstrip(".")
    if not clean:
        return None
    if clean.isdigit():
        return folio_targets.get(clean)
    if not _ROMAN_RE.fullmatch(clean):
        return None
    hit = folio_targets.get(clean)
    if hit is not None:
        return hit
    return folio_targets.get(clean.lower()) if (not clean.isupper() or has_leaders) else None


def _clip_tagged_prefix(tagged_line: str, plain_char_count: int) -> str:
    _, plain, spans = parse_tagged_text(tagged_line)
    offset = len(plain) - len(plain.lstrip())
    prefix = plain[: offset + plain_char_count].rstrip(" .·…\t")
    if prefix.count("[[") != prefix.count("]]"):
        return ""
    clipped = [
        {"style": sp.style, "start": sp.start, "end": min(len(prefix), sp.end)}
        for sp in spans
        if sp.start < len(prefix) and min(len(prefix), sp.end) > sp.start
    ]
    return serialize_tagged_text(prefix, clipped).lstrip()


def _normalize_stacked_folios(text: str) -> str:
    return _STACKED_CONSECUTIVE_FOLIOS_RE.sub(
        lambda m: f"{m.group(1)}, {m.group(2)}{m.group(3)}" if int(m.group(2)) == int(m.group(1)) + 1 else m.group(0),
        text,
    )


def _split_toc_subentries(tagged_text: str) -> list[str]:
    if "\n" not in tagged_text:
        return [tagged_text]
    work = _normalize_stacked_folios(tagged_text)
    if "\n" not in work:
        return [work]
    _, _, spans_all = parse_tagged_text(work)
    raw_lines = work.split("\n")
    chunks: list[str] = []
    cur: list[str] = []
    consumed_plain_len = 0
    for idx, ln in enumerate(raw_lines):
        cur.append(ln)
        joined = "\n".join(cur)
        plain_joined = parse_tagged_text(joined)[1]
        split_pos = consumed_plain_len + len(plain_joined)
        span_crosses_here = any(sp.start < split_pos < sp.end for sp in spans_all)
        rem = "\n".join(raw_lines[idx + 1 :]).strip()
        if (
            rem
            and not span_crosses_here
            and _COMPLETED_LINE_RE.search(plain_joined.strip())
            and not _BARE_FOLIO_LINE_RE.match(rem.split("\n", 1)[0])
        ):
            chunks.append(joined)
            consumed_plain_len = split_pos + 1
            cur = []
    if cur and "\n".join(cur).strip():
        chunks.append("\n".join(cur))
    return chunks or [work]


def _extract_toc_tail(plain_clean: str) -> tuple[str, str, str | None, bool] | None:
    m = _LEADER_TAIL_RE.match(plain_clean)
    if m:
        return m.group(1).rstrip(" .·…\t"), m.group(2), m.group(3), True
    mq = _QUALIFIED_TAIL_RE.match(plain_clean)
    if mq and not _RAW_LEADER_RUN_RE.search(mq.group(1)):
        return mq.group(1).rstrip(" .·…\t"), mq.group(2), mq.group(3), True
    if len(plain_clean) > 160 or ";" in plain_clean or _RAW_LEADER_RUN_RE.search(plain_clean):
        return None
    m2 = _PLAIN_TAIL_RE.match(plain_clean)
    if not m2:
        return None
    label_plain = m2.group(1).rstrip()
    if _NON_TOC_LABEL_END_RE.search(label_plain) or _BARE_STRUCTURAL_LABEL_RE.fullmatch(label_plain.strip()):
        return None
    return label_plain, m2.group(3), m2.group(4), False


def parse_printed_toc_line(tagged_text: str, folio_targets: dict[str, tuple[str, int]] | None) -> PrintedTocLink | None:
    """Parse a printed TOC line into `PrintedTocLink` when its trailing Roman/Arabic page resolves in `folio_targets`."""
    if not folio_targets or not tagged_text:
        return None
    header_prefix, work = "", _normalize_stacked_folios(tagged_text)
    m_hdr = _PAGE_COL_HEADER_RE.match(work)
    if m_hdr:
        header_prefix, work = re.sub(r"\s+", " ", m_hdr.group(1)).strip(), m_hdr.group(2)

    flat_tagged = re.sub(r"\s*\n\s*", " ", work).strip()
    plain_clean = parse_tagged_text(flat_tagged)[1].strip()
    if not plain_clean:
        return None

    tail = _extract_toc_tail(plain_clean)
    if tail is None:
        return None
    label_plain, p1, p2, has_leaders = tail
    if not label_plain or (_BARE_STRUCTURAL_LABEL_RE.fullmatch(label_plain.strip()) and not has_leaders):
        return None
    if _RAW_LEADER_RUN_RE.search(label_plain) or _DANGLING_QUAL_END_RE.search(label_plain):
        return None

    start_hit = _lookup_toc_folio(p1, folio_targets, has_leaders=has_leaders)
    if start_hit is None:
        return None
    end_hit = _lookup_toc_folio(p2, folio_targets, has_leaders=has_leaders) if p2 else None
    folio_disp = re.sub(r"--+", "–", plain_clean[len(label_plain) :].lstrip(" .·…-–—\t").strip())
    label_tagged = _clip_tagged_prefix(flat_tagged, len(label_plain))
    if not label_tagged.strip():
        return None
    lbl_check = parse_tagged_text(label_tagged)[1]
    if _RAW_LEADER_RUN_RE.search(lbl_check) or _DANGLING_QUAL_END_RE.search(lbl_check):
        return None
    return PrintedTocLink(
        label_tagged=label_tagged,
        folio_display=folio_disp,
        target_slug=start_hit[0],
        target_page=start_hit[1],
        header_prefix_tagged=header_prefix,
        end_target_slug=end_hit[0] if end_hit else None,
        end_target_page=end_hit[1] if end_hit else None,
    )


def _render_single_toc_html(
    sub_tagged: str,
    *,
    inline_fn: Callable[[str], str],
    folio_targets: dict[str, tuple[str, int]] | None,
    build_href: Callable[[str, int], str],
    row_class: str,
    plain_class: str,
    prefix_html: str,
) -> str:
    flat = re.sub(r"\s*\n\s*", " ", re.sub(r"-\s*\n\s*(?=\d)", "-", sub_tagged))
    parsed = parse_printed_toc_line(sub_tagged, folio_targets)
    if parsed is None:
        return f'<p class="{plain_class}">{prefix_html}{inline_fn(flat)}</p>'
    hdr = (
        f'<p class="{plain_class} toc-col-head">{inline_fn(parsed.header_prefix_tagged)}</p>\n'
        if parsed.header_prefix_tagged
        else ""
    )
    href = html.escape(build_href(parsed.target_slug, parsed.target_page), quote=True)
    return (
        f'{hdr}<p class="{row_class}">{prefix_html}<span class="toc-title">{inline_fn(parsed.label_tagged)}</span>'
        f'<span class="toc-leader" aria-hidden="true"></span>'
        f'<a class="toc-pg" href="{href}">{html.escape(parsed.folio_display)}</a></p>'
    )


def render_printed_toc_html(
    tagged_text: str,
    *,
    inline_fn: Callable[[str], str],
    folio_targets: dict[str, tuple[str, int]] | None,
    build_href: Callable[[str, int], str],
    row_class: str = "toc toc-linked",
    plain_class: str = "toc",
    prefix_html: str = "",
    xhtml: bool = False,
) -> str:
    """Render a `toc_entry` as flex dot-leader row(s) with live folio `<a href>`, or plain `<p>` for synopses."""
    _ = xhtml
    parts = _split_toc_subentries(tagged_text) if folio_targets else [tagged_text]
    return "\n".join(
        _render_single_toc_html(
            sub,
            inline_fn=inline_fn,
            folio_targets=folio_targets,
            build_href=build_href,
            row_class=row_class,
            plain_class=plain_class,
            prefix_html=prefix_html if idx == 0 else "",
        )
        for idx, sub in enumerate(parts)
    )


def _render_single_toc_typst(
    sub_tagged: str,
    *,
    inline_fn: Callable[[str], str],
    esc_fn: Callable[[str], str],
    folio_targets: dict[str, tuple[str, int]] | None,
    side: str,
    marks: str,
) -> str:
    flat = re.sub(r"\s*\n\s*", " ", re.sub(r"-\s*\n\s*(?=\d)", "-", sub_tagged))
    parsed = parse_printed_toc_line(sub_tagged, folio_targets)
    if parsed is None:
        return f"{side}#toc-line[{marks}{inline_fn(flat)}]"
    hdr = f"#toc-line[{inline_fn(parsed.header_prefix_tagged)}]\n" if parsed.header_prefix_tagged else ""
    return (
        f"{hdr}{side}#block(spacing: 0.45em, grid(columns: (auto, 1fr, auto), gutter: 0.45em, align: bottom, "
        f"[{marks}{inline_fn(parsed.label_tagged)}], repeat[.], "
        f"[#link(<page-{parsed.target_page}>)[{esc_fn(parsed.folio_display)}]]))"
    )


def render_printed_toc_typst(
    tagged_text: str,
    *,
    inline_fn: Callable[[str], str],
    esc_fn: Callable[[str], str],
    folio_targets: dict[str, tuple[str, int]] | None,
    side: str = "",
    marks: str = "",
) -> str:
    """Typst companion helper for printed `toc_entry` rows."""
    parts = _split_toc_subentries(tagged_text) if folio_targets else [tagged_text]
    return "\n".join(
        _render_single_toc_typst(
            sub,
            inline_fn=inline_fn,
            esc_fn=esc_fn,
            folio_targets=folio_targets,
            side=side if idx == 0 else "",
            marks=marks if idx == 0 else "",
        )
        for idx, sub in enumerate(parts)
    )

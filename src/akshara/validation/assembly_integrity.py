"""Read-only checks on how pages were assembled into a book (AGENTS.md §A, §C2; DECISIONS.md D51).

Two kinds of check live here and are kept apart on purpose:

- Always-true rules, which should be zero in every book: no escaped control sequences in published text,
  and every extracted content block (after corrections) ends up somewhere in the `BookAST`.
- Suspect detectors, which list places worth looking at on the scan. Their counts are not defect counts:
  some hits are correct printing (a key table that starts in lowercase, a numbered list). They exist so a
  class is measured on every corpus replay instead of being found by accident.

Nothing here changes text. Fixes go through `books/<book_id>/corrections/` or the compiler.
"""

from __future__ import annotations

import re
import statistics
from pathlib import Path
from typing import Any

from akshara.core.hashes import count_escaped_newlines
from akshara.ir.ast_shapes import BARE_SECTION_HEAD_RE
from akshara.source.pdf_ingest import compose_orientations
from akshara.validation.assembly_suspects import (
    find_headless_dropcaps as find_headless_dropcaps,
)
from akshara.validation.assembly_suspects import (
    find_page_turn_catchwords as find_page_turn_catchwords,
)
from akshara.validation.assembly_suspects import (
    find_running_quote_tears as find_running_quote_tears,
)

_TAG_OR_PLACEHOLDER_RE = re.compile(r"<[^>]+>|\[\[[^\]]*\]\]")
# Literal "\t" from double-escaped model JSON; formula commands (\text, \times, ...) are not. Literal "\n"
# is counted with the same rule that decodes it (`core.hashes.count_escaped_newlines`), so they cannot disagree.
_ESCAPED_TAB_RE = re.compile(r"\\t(?!(?:ext|extbf|extit|imes|au|heta|an|o|ilde|op|riangle)(?![A-Za-z]))")
_BARE_CALLOUT_RE = re.compile(r"<sup>(\d{1,3}|[*†‡§‖¶])</sup>")
_SENTENCE_END_RE = re.compile(r"""[.!?)\]”"’'—:;।॥]\s*$|\d\s*$|seq\.?\s*$|ff\.?\s*$""")

# Block types that carry the book's text. Running heads, folios, noise and scanner residue are page furniture.
CONTENT_BLOCK_TYPES = frozenset(
    {
        "heading",
        "table_caption",
        "table_row",
        "illustration",
        "body",
        "blockquote",
        "verse",
        "list_item",
        "toc_entry",
        "index_entry",
        "footnote",
        "margin_note",
        "caption",
        "epigraph",
        "imprint",
    }
)
_PROSE_TYPES = frozenset({"body", "blockquote", "verse", "list_item"})
# Every content block type records its exact source block id in BookAST nodes, footnotes, or `discarded_blocks`.
_ID_TRACKED_TYPES = CONTENT_BLOCK_TYPES
# Fields through which a BookAST element (or a section's `discarded_blocks` list) claims a source block.
# `linked_from_block_id` is deliberately absent: it points from a note to its callout, it does not hold text.
_BLOCK_ID_FIELDS = frozenset(
    {"block_id", "block_ids", "source_block_ids", "caption_block_ids", "right_block_id", "right_block_ids"}
)


def _plain(text: Any) -> str:
    return _TAG_OR_PLACEHOLDER_RE.sub("", str(text or "")).strip()


def _text_fields(ast_doc: dict[str, Any]) -> list[str]:
    out: list[str] = []

    def _collect_node(node: dict[str, Any]) -> None:
        out.extend(str(node.get(f) or "") for f in ("tagged_text", "caption_tagged"))
        out.extend(str(m.get("tagged_text") or "") for m in node.get("margin_notes") or [])
        for row in (node.get("header_rows") or []) + (node.get("body_rows") or []):
            out.extend(str(c.get("tagged_text") or c.get("text") or "") for c in row.get("cells") or [])
        for sub in node.get("subentries") or []:
            _collect_node(sub)

    for sec in ast_doc.get("sections") or []:
        for node in sec.get("nodes") or []:
            _collect_node(node)
        for fn in sec.get("footnotes") or []:
            out.append(str(fn.get("tagged_text") or ""))
            out.extend(str(m.get("tagged_text") or "") for m in fn.get("margin_notes") or [])
            for child in fn.get("nodes") or []:
                _collect_node(child)
    return out


def count_escaped_control_sequences(ast_doc: dict[str, Any]) -> int:
    """Always-true rule: published text never contains a literal backslash-n or backslash-t."""
    return sum(count_escaped_newlines(t) + len(_ESCAPED_TAB_RE.findall(t)) for t in _text_fields(ast_doc) if "\\" in t)


def section_block_ids(ast_doc: dict[str, Any]) -> set[str]:
    """Every source block id claimed by an element of `sections[]`, including each section's `discarded_blocks`.

    Only `sections[]` is read: ids quoted in `quality_summary` (correction logs, review items) prove nothing
    about what a reader gets.
    """
    found: set[str] = set()
    stack: list[Any] = list(ast_doc.get("sections") or [])
    while stack:
        item = stack.pop()
        if isinstance(item, list):
            stack.extend(item)
        elif isinstance(item, dict):
            for key, value in item.items():
                if key in _BLOCK_ID_FIELDS:
                    found.update(str(v) for v in (value if isinstance(value, list) else [value]) if v)
                elif isinstance(value, (dict, list)):
                    stack.append(value)
    return found


def find_content_blocks_missing_from_ast(
    ast_doc: dict[str, Any], corrected_blocks: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Always-true rule: every post-correction content block across all 15 content types is claimed by ID
    in `sections[]` (either by a node/footnote/subentry/caption/margin field or `discarded_blocks`).
    """
    referenced = section_block_ids(ast_doc)
    is_partial_fixture = "book_id" not in ast_doc and "schema_version" not in ast_doc
    idless_headings = is_partial_fixture and any(
        n.get("kind") == "heading" and not n.get("block_id")
        for sec in (ast_doc.get("sections") or [])
        for n in (sec.get("nodes") or [])
    )
    all_plain_joined: str | None = None
    missing: list[dict[str, Any]] = []
    for blk in corrected_blocks:
        btype = blk.get("type")
        if btype not in CONTENT_BLOCK_TYPES:
            continue
        bid = str(blk.get("block_id") or "")
        if bid in referenced:
            continue
        if is_partial_fixture:
            plain = _plain(blk.get("tagged_text") or blk.get("plain_text"))
            if BARE_SECTION_HEAD_RE.match(plain.replace("\n", " ")):
                continue
            if btype == "heading" and idless_headings:
                if all_plain_joined is None:
                    all_plain_joined = _letters("".join(_text_fields(ast_doc)))
                own = _letters(plain)
                if own and own in all_plain_joined:
                    continue
        missing.append(blk)
    return missing


def _letters(text: str) -> str:
    return re.sub(r"[\W\d_]", "", _plain(text)).casefold()


_GLUED_WORD_RE = re.compile(r"\b[a-z]{3,}[A-Z][a-z]+[A-Za-z]*\b|\b[a-z]{3,}[A-Z]{2,}\b")
_PROMPT_TITLE_RE = re.compile(r"\[([A-Za-z][A-Za-z ]{19,})\]")


def load_prompt_phrases(prompts_dir: Path) -> set[str]:
    """Distinctive phrases from the model prompts: bracketed titles and lines of five or more words."""
    phrases: set[str] = set()
    for path in sorted(prompts_dir.glob("*.md")):
        for line in path.read_text(encoding="utf-8").splitlines():
            phrases.update(m.group(1).strip() for m in _PROMPT_TITLE_RE.finditer(line))
            text = re.sub(r"[#*`>_\-]+", "", line).strip()
            if len(text.split()) >= 5 and 20 <= len(text) <= 120:
                phrases.add(text)
    return phrases


def count_prompt_text_leaks(ast_doc: dict[str, Any], phrases: set[str]) -> int:
    """Always-true rule: no published text contains a phrase from the model's own prompts (D54). Counts passages."""
    return sum(1 for t in _text_fields(ast_doc) if any(ph in _plain(t) for ph in phrases))


def find_glued_words(ast_doc: dict[str, Any]) -> list[tuple[int, str]]:
    """Suspects: a lowercase word with a capital glued inside it ("rollGazetteer", "madeCPI"), the shape of words a
    reader injects or spaces it drops. Some are printed so (tight margin notes); each needs the scan."""
    hits: list[tuple[int, str]] = []
    for sec in ast_doc.get("sections") or []:
        for node in sec.get("nodes") or []:
            texts = [str(node.get("tagged_text") or "")] + [
                str(m.get("tagged_text") or "") for m in node.get("margin_notes") or []
            ]
            for text in texts:
                hits += [(int(node.get("page_number") or 0), m.group(0)) for m in _GLUED_WORD_RE.finditer(_plain(text))]
        for fn in sec.get("footnotes") or []:
            hits += [
                (int(fn.get("page_number") or 0), m.group(0))
                for m in _GLUED_WORD_RE.finditer(_plain(fn.get("tagged_text")))
            ]
    return hits


def find_blocks_published_twice(ast_doc: dict[str, Any]) -> list[str]:
    """Always-true rule: no extracted block is published in more than one place (D54)."""
    seen: dict[str, int] = {}
    for sec in ast_doc.get("sections") or []:
        stack: list[Any] = [sec.get("nodes") or [], sec.get("footnotes") or []]
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(item)
            elif isinstance(item, dict):
                for key, value in item.items():
                    if key in _BLOCK_ID_FIELDS:
                        for bid in value if isinstance(value, list) else [value]:
                            if bid:
                                seen[str(bid)] = seen.get(str(bid), 0) + 1
                    elif isinstance(value, (dict, list)):
                        stack.append(value)
    return sorted(bid for bid, n in seen.items() if n > 1)


def find_bare_body_callouts(ast_doc: dict[str, Any]) -> list[tuple[int, str]]:
    """Suspects: a note-style superscript in body text that links to no note (dead callout).

    Skips superscripts right after a digit (fractions, exponents) and at the start of a node (a note's own
    printed label). Contents and index sections are skipped.
    """
    hits: list[tuple[int, str]] = []
    for sec in ast_doc.get("sections") or []:
        if re.match(r"\W*(?:table of\s+)?(?:contents|index)\b", str(sec.get("title") or ""), re.IGNORECASE):
            continue
        for node in sec.get("nodes") or []:
            if node.get("kind") == "table":
                continue
            text = str(node.get("tagged_text") or "")
            for m in _BARE_CALLOUT_RE.finditer(text):
                before = text[: m.start()]
                if m.start() < 3 or text[m.end() : m.end() + 5].startswith(("<sub>", "/", "⁄")):
                    continue
                if re.search(r"\d\s*(?:<[^>]+>)?\s*$", before):
                    continue
                hits.append((int(node.get("page_number") or 0), _plain(before[-40:]) + m.group(0)))
    return hits


def find_footnote_spills_into_body(
    ast_doc: dict[str, Any], corrected_blocks: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Suspects: a note that stops mid-sentence, where the next page has lowercase-starting prose in its lower
    half: the rest of the note typed as body text (Early Travels pp. 25-26). Misses continuations that start
    with a capital, are fused into a body block, or sit below a note on the same page; those need the scan.
    """
    by_page: dict[int, list[dict[str, Any]]] = {}
    for blk in corrected_blocks:
        by_page.setdefault(int(blk.get("page_number") or 0), []).append(blk)
    hits = []
    for sec in ast_doc.get("sections") or []:
        for fn in sec.get("footnotes") or []:
            text = _plain(fn.get("tagged_text"))
            if len(text) < 15 or _SENTENCE_END_RE.search(text):
                continue
            nxt = by_page.get(int(fn.get("end_page") or fn.get("page_number") or 0) + 1) or []
            for blk in nxt:
                bbox = blk.get("bbox") or [0, 0, 0, 0]
                if (
                    blk.get("type") in _PROSE_TYPES
                    and len(bbox) == 4
                    and int(bbox[1]) > 500
                    and str(blk.get("plain_text") or "")[:1].islower()
                ):
                    hits.append({"note_id": fn.get("note_id"), "block_id": blk.get("block_id"), "tail": text[-40:]})
                    break
    return hits


def _is_transposed_footnote_page(footnotes: list[dict[str, Any]]) -> bool:
    return bool(footnotes) and all(
        int(f["bbox"][0]) > 250
        and (int(f["bbox"][3]) - int(f["bbox"][1])) > (int(f["bbox"][2]) - int(f["bbox"][0])) * 1.5
        and (
            (int(f["bbox"][1]) < 350 and int(f["bbox"][3]) > 500)
            or ((int(f["bbox"][2]) - int(f["bbox"][0])) <= 150 and (int(f["bbox"][3]) - int(f["bbox"][1])) >= 80)
        )
        for f in footnotes
    )


def _footnote_owned_block_ids(ast_doc: dict[str, Any] | None) -> set[str]:
    if not ast_doc:
        return set()
    owned: set[str] = set()
    stack: list[Any] = [fn for sec in (ast_doc.get("sections") or []) for fn in (sec.get("footnotes") or [])]
    while stack:
        item = stack.pop()
        if isinstance(item, list):
            stack.extend(item)
        elif isinstance(item, dict):
            for key, value in item.items():
                if key in _BLOCK_ID_FIELDS:
                    owned.update(str(v) for v in (value if isinstance(value, list) else [value]) if v)
                elif isinstance(value, (dict, list)):
                    stack.append(value)
    return owned


def find_prose_below_footnotes(
    corrected_blocks: list[dict[str, Any]],
    *,
    ast_doc: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Suspects: main-text prose starting below a non-table footnote on the same page without an intervening heading."""
    fn_owned = _footnote_owned_block_ids(ast_doc)
    by_page: dict[int, list[dict[str, Any]]] = {}
    for blk in corrected_blocks:
        by_page.setdefault(int(blk.get("page_number") or 0), []).append(blk)
    hits: list[dict[str, Any]] = []
    for blocks in by_page.values():
        fns = [b for b in blocks if b.get("type") == "footnote" and len(b.get("bbox") or []) == 4]
        if not fns:
            continue
        top_idx = 0 if _is_transposed_footnote_page(fns) else 1

        note_tops: list[int] = []
        last_non_fn_content: str | None = None
        for b in blocks:
            bt = b.get("type")
            if bt == "footnote":
                if len(b.get("bbox") or []) == 4 and last_non_fn_content not in {"table_row", "table_caption"}:
                    note_tops.append(int(b["bbox"][top_idx]))
            elif bt in CONTENT_BLOCK_TYPES and str(b.get("block_id") or "") not in fn_owned:
                last_non_fn_content = bt

        if not note_tops:
            continue
        heading_tops = [
            int(b["bbox"][top_idx]) for b in blocks if b.get("type") == "heading" and len(b.get("bbox") or []) == 4
        ]
        for b in blocks:
            if b.get("type") not in _PROSE_TYPES or len(b.get("bbox") or []) != 4:
                continue
            if str(b.get("block_id") or "") in fn_owned:
                continue
            prose_y = int(b["bbox"][top_idx])
            if any(ny < prose_y and not any(ny < hy < prose_y for hy in heading_tops) for ny in note_tops):
                hits.append(b)
    return hits


_DANGLING_TAIL_WORD_RE = re.compile(
    r"\b(?:the|a|an|of|and|or|that|which|whose|by|from|into|upon|under|with|for|in|at|on|"
    r"between|among|against|towards?|called|named|styled|termed|entitled)\s*$"
)
_SENTENCE_CAP_OPEN_RE = re.compile(
    r"^(?:The|This|These|Those|It|There|Here|However|Moreover|Furthermore|Nevertheless|"
    r"In|On|At|For|By|CHAPTER|CHAP\.|SECTION|APPENDIX|PART|BOOK|LECTURE)\b|\s*(?:\d+\.|\(\d+\))"
)


def find_severed_paragraphs(ast_doc: dict[str, Any]) -> list[tuple[int, str]]:
    """Suspects: a paragraph that ends mid-sentence followed by one that starts in lowercase (or starts a proper
    noun right after a lowercase dangling function word), i.e. one paragraph split in two at a page turn, plate
    or misplaced block (Beveridge p. 156)."""
    hits: list[tuple[int, str]] = []
    for sec in ast_doc.get("sections") or []:
        prev = ""
        for node in sec.get("nodes") or []:
            if node.get("kind") != "paragraph":
                # A plate or page break between the halves is the commonest cause, so they do not reset.
                if node.get("kind") not in {"page_anchor", "figure", None}:
                    prev = ""
                continue
            text = _plain(node.get("tagged_text"))
            if prev and not _SENTENCE_END_RE.search(prev):
                is_lower_cont = text[:1].islower()
                is_dangling_proper = (
                    text[:1].isupper()
                    and bool(_DANGLING_TAIL_WORD_RE.search(prev))
                    and not bool(_SENTENCE_CAP_OPEN_RE.match(text))
                )
                if is_lower_cont or is_dangling_proper:
                    hits.append((int(node.get("page_number") or 0), f"{prev[-30:]} ¶ {text[:30]}"))
            prev = text
    return hits


def find_figure_orientation_parity_conflicts(
    pages: list[dict[str, Any]], corrected_blocks: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Always-true check: a sideways page (`cw_90`/`ccw_90`) cannot carry an `upside_down` figure override."""
    page_orient_by_num = {int(p.get("page_number") or 0): str(p.get("page_orientation") or "upright") for p in pages}
    hits: list[dict[str, Any]] = []
    for blk in corrected_blocks:
        if blk.get("type") != "illustration":
            continue
        pnum = int(blk.get("page_number") or 0)
        p_orient = page_orient_by_num.get(pnum, "upright")
        if p_orient in {"rotated_cw_90", "rotated_ccw_90"} and blk.get("figure_orientation") == "upside_down":
            hits.append(
                {
                    "page_number": pnum,
                    "block_id": blk.get("block_id"),
                    "page_orientation": p_orient,
                    "figure_orientation": blk.get("figure_orientation"),
                }
            )
    return hits


def find_figure_orientation_caption_contradictions(
    pages: list[dict[str, Any]], corrected_blocks: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Flag illustrations whose unoverridden `rotated_cw_90` conflicts with vertical right-margin or horizontal bottom captions."""
    pages_by_num = {int(p.get("page_number") or 0): p for p in pages}
    by_page: dict[int, list[dict[str, Any]]] = {}
    for blk in corrected_blocks:
        by_page.setdefault(int(blk.get("page_number") or 0), []).append(blk)

    hits: list[dict[str, Any]] = []
    for pnum, blks in sorted(by_page.items()):
        p_rec = pages_by_num.get(pnum) or {}
        p_orient = str(p_rec.get("page_orientation") or "upright")
        prerot = p_rec.get("pre_rotation_applied")
        captions = [b for b in blks if b.get("type") in {"caption", "table_caption"} and len(b.get("bbox") or []) == 4]
        if not captions:
            continue
        for idx, blk in enumerate(blks):
            if blk.get("type") != "illustration" or len(blk.get("bbox") or []) != 4:
                continue
            if blk.get("figure_orientation_is_override"):
                continue
            eff_orient = str(blk.get("figure_orientation") or p_orient)
            if prerot and compose_orientations(str(prerot), eff_orient) == "upright":
                continue
            if eff_orient != "rotated_cw_90":
                continue
            fb = [int(v) for v in blk["bbox"]]
            fig_cx = (fb[0] + fb[2]) * 0.5
            # Match closest adjacent caption block (by reading order / bbox distance).
            best_cap = min(
                captions,
                key=lambda cb: (
                    abs((int(cb.get("order_idx") or 0)) - (int(blk.get("order_idx") or idx))),
                    abs((int(cb["bbox"][1]) + int(cb["bbox"][3])) - (fb[1] + fb[3])),
                ),
            )
            cb = [int(v) for v in best_cap["bbox"]]
            cw = abs(cb[2] - cb[0])
            ch = abs(cb[3] - cb[1])
            cap_cx = (cb[0] + cb[2]) * 0.5
            cap_cy = (cb[1] + cb[3]) * 0.5
            right_vertical = ch > cw * 1.8 and cw <= 140 and cap_cx > fig_cx + 40
            bottom_horizontal = not prerot and cw > ch * 2.5 and cap_cy > 800
            if right_vertical or bottom_horizontal:
                hits.append(
                    {
                        "page_number": pnum,
                        "block_id": blk.get("block_id"),
                        "effective_orientation": eff_orient,
                        "caption_bbox": cb,
                    }
                )
    return hits


def find_heading_level_skips(ast_doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Flag sections whose heading hierarchy skips a level (e.g. L1 -> L3 or opening on L2/L3)."""
    hits: list[dict[str, Any]] = []
    for sec in ast_doc.get("sections") or []:
        prev = 0
        for node in sec.get("nodes") or []:
            if node.get("kind") != "heading":
                continue
            lvl = max(1, min(3, int(node.get("level") or 2)))
            if lvl > prev + 1:
                hits.append(
                    {
                        "slug": sec.get("slug"),
                        "page_number": node.get("page_number"),
                        "prev_level": prev,
                        "level": lvl,
                        "plain_text": str(node.get("plain_text") or "")[:80],
                    }
                )
            prev = lvl
    return hits


def find_notes_starting_with_own_label(ast_doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Flag footnotes whose `tagged_text` still starts with a repeated copy of their own printed label."""
    hits: list[dict[str, Any]] = []
    for sec in ast_doc.get("sections") or []:
        for fn in sec.get("footnotes") or []:
            lbl = str(fn.get("label") or "").strip()
            txt = str(fn.get("tagged_text") or "").lstrip()
            if not lbl or lbl in {"Note", "Unmarked"} or not txt:
                continue
            core = lbl.strip("()[]")
            if not core:
                continue
            plain = _plain(txt).lstrip()
            # Exclude genuine inline enumerated lists like "(1) The East Indian; (2) the Great..." inside note 1.
            if lbl == "1" and plain.startswith("(1)") and "(2)" in plain:
                continue
            ec = re.escape(core)
            if re.match(
                rf"^(?:\[|<i>\s*)?(?:\(\s*{ec}\s*\)|\[\s*{ec}\s*\]|{ec}[\)\.]|<sup>\s*(?:<i>)?\s*{ec}\s*(?:</i>)?\s*</sup>|<sup>\s*\(\s*(?:<i>)?\s*{ec}\s*(?:</i>)?\s*\)\s*</sup>)",
                txt,
            ) or re.match(rf"^[\[\(]\s*{ec}\s*[\]\)]", plain):
                hits.append(
                    {
                        "note_id": fn.get("note_id"),
                        "page_number": fn.get("page_number"),
                        "label": lbl,
                        "snippet": txt[:60],
                    }
                )
    return hits


def find_paragraphs_split_by_table(ast_doc: dict[str, Any]) -> list[tuple[int, str]]:
    """Suspects: a paragraph ending mid-sentence followed by a table and a lowercase-starting paragraph."""
    hits: list[tuple[int, str]] = []
    for sec in ast_doc.get("sections") or []:
        prev = ""
        saw_table = False
        for node in sec.get("nodes") or []:
            kind = node.get("kind")
            if kind == "table":
                saw_table = True
                continue
            if kind != "paragraph":
                if kind not in {"page_anchor", "figure", None}:
                    prev = ""
                    saw_table = False
                continue
            text = _plain(node.get("tagged_text"))
            if saw_table and prev and text[:1].islower() and not _SENTENCE_END_RE.search(prev):
                hits.append((int(node.get("page_number") or 0), f"{prev[-30:]} [table] {text[:30]}"))
            prev = text
            saw_table = False
    return hits


_TRANSPOSED_TEXT_TYPES = frozenset(
    {
        "body",
        "footnote",
        "heading",
        "table_row",
        "index_entry",
        "toc_entry",
        "list_item",
        "blockquote",
        "imprint",
        "caption",
        "margin_note",
    }
)


def find_transposed_upright_pages(
    pages: list[dict[str, Any]], corrected_blocks: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Flag upright pages (>=4 text blocks) whose median bbox aspect ratio h/w > 2.5 (transposed [y0,x0,y1,x1])."""
    orient_by_page = {int(p.get("page_number") or 0): str(p.get("page_orientation") or "upright") for p in pages}
    ratios_by_page: dict[int, list[float]] = {}
    for blk in corrected_blocks:
        if blk.get("type") not in _TRANSPOSED_TEXT_TYPES:
            continue
        bb = blk.get("bbox")
        if not isinstance(bb, list) or len(bb) != 4:
            continue
        if len(str(blk.get("plain_text") or "")) < 8:
            continue
        x0, y0, x1, y1 = (float(v) for v in bb)
        ratios_by_page.setdefault(int(blk.get("page_number") or 0), []).append((y1 - y0) / max(1e-6, x1 - x0))
    hits: list[dict[str, Any]] = []
    for pnum, ratios in sorted(ratios_by_page.items()):
        if orient_by_page.get(pnum) == "upright" and len(ratios) >= 4:
            med = statistics.median(ratios)
            if med > 2.5:
                hits.append({"page_number": pnum, "block_count": len(ratios), "median_hw": round(med, 2)})
    return hits


def _bbox_ioa(inner: list[Any], outer: list[Any]) -> float:
    x0 = max(float(inner[0]), float(outer[0]))
    y0 = max(float(inner[1]), float(outer[1]))
    x1 = min(float(inner[2]), float(outer[2]))
    y1 = min(float(inner[3]), float(outer[3]))
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    area = max(1.0, (float(inner[2]) - float(inner[0])) * (float(inner[3]) - float(inner[1])))
    return inter / area


def find_plate_caption_overlaps(
    ast_doc: dict[str, Any], corrected_blocks: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Flag multi-figure pages where a figure's attached caption block overlaps a different figure's bbox."""
    figs_by_page: dict[int, list[dict[str, Any]]] = {}
    for sec in ast_doc.get("sections") or []:
        for node in sec.get("nodes") or []:
            if node.get("kind") == "figure" and len(node.get("bbox") or []) == 4:
                figs_by_page.setdefault(int(node.get("page_number") or 0), []).append(node)
    caps_by_page: dict[int, list[dict[str, Any]]] = {}
    for blk in corrected_blocks:
        if blk.get("type") == "caption" and len(blk.get("bbox") or []) == 4:
            caps_by_page.setdefault(int(blk.get("page_number") or 0), []).append(blk)
    hits: list[dict[str, Any]] = []
    for pnum, fnodes in sorted(figs_by_page.items()):
        if len(fnodes) < 2:
            continue
        caps = caps_by_page.get(pnum) or []
        if not caps:
            continue
        for fn in fnodes:
            cap_plain = str(fn.get("caption_plain") or "").strip()
            if not cap_plain:
                continue
            for cb in caps:
                c_txt = str(cb.get("plain_text") or "").strip()
                if len(c_txt) < 4 or c_txt not in cap_plain:
                    continue
                own_ov = _bbox_ioa(cb["bbox"], fn["bbox"])
                for other in fnodes:
                    if other is fn:
                        continue
                    oth_ov = _bbox_ioa(cb["bbox"], other["bbox"])
                    if oth_ov >= 0.3 and oth_ov > own_ov + 0.2:
                        hits.append(
                            {
                                "page_number": pnum,
                                "figure_id": fn.get("figure_id"),
                                "other_figure_id": other.get("figure_id"),
                                "caption": c_txt[:60],
                                "own_ioa": round(own_ov, 2),
                                "other_ioa": round(oth_ov, 2),
                            }
                        )
                        break
    return hits


_DUP_ADJACENT_CALLOUT_RE = re.compile(r"\[\[NOTE:([^:\]]+):\d+:[^\]]+\]\](?:\s*</?sup>)*\s*\[\[NOTE:\1:\d+:[^\]]+\]\]")


def find_duplicate_adjacent_callouts(ast_doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Flag back-to-back duplicate callouts pointing to the same footnote (`[[NOTE:id:1:2]][[NOTE:id:2:2]]`)."""
    hits: list[dict[str, Any]] = []

    def _scan(text: Any, *, page_number: int, field: str) -> None:
        raw = str(text or "")
        if "[[NOTE:" not in raw:
            return
        for m in _DUP_ADJACENT_CALLOUT_RE.finditer(raw):
            hits.append(
                {
                    "page_number": page_number,
                    "note_id": m.group(1),
                    "field": field,
                    "match": m.group(0),
                }
            )

    for sec in ast_doc.get("sections") or []:
        for node in sec.get("nodes") or []:
            pnum = int(node.get("page_number") or node.get("start_page") or 0)
            _scan(node.get("tagged_text"), page_number=pnum, field="tagged_text")
            _scan(node.get("caption_tagged"), page_number=pnum, field="caption_tagged")
            for mn in node.get("margin_notes") or []:
                _scan(mn.get("tagged_text"), page_number=pnum, field="margin_note")
            if node.get("kind") == "table":
                for row in list(node.get("header_rows") or []) + list(node.get("body_rows") or []):
                    for cell in row.get("cells") or []:
                        _scan(cell.get("tagged_text") or cell.get("text"), page_number=pnum, field="table_cell")
        for fn in sec.get("footnotes") or []:
            pnum = int(fn.get("page_number") or 0)
            _scan(fn.get("tagged_text"), page_number=pnum, field="footnote")
    return hits


def find_table_header_grid_overflows(ast_doc: dict[str, Any], *, spread_only: bool = False) -> list[dict[str, Any]]:
    """Flag tables whose 2D header grid `(colspan, rowspan)` occupancy exceeds `column_count` on any row."""
    hits: list[dict[str, Any]] = []
    for sec in ast_doc.get("sections") or []:
        all_nodes = list(sec.get("nodes") or [])
        for fn in sec.get("footnotes") or []:
            all_nodes.extend(fn.get("nodes") or [])
        for node in all_nodes:
            if node.get("kind") != "table":
                continue
            if spread_only and not node.get("spread_layout"):
                continue
            cc = int(node.get("column_count") or 0)
            hrows = node.get("header_rows") or []
            if cc <= 0 or not hrows:
                continue
            occ: set[tuple[int, int]] = set()
            widths: list[int] = []
            for r_i, hr in enumerate(hrows):
                col = 0
                for cell in hr.get("cells") or []:
                    while (r_i, col) in occ:
                        col += 1
                    cs = max(1, int(cell.get("colspan") or 1))
                    rs = max(1, int(cell.get("rowspan") or 1))
                    for dr in range(rs):
                        for dc in range(cs):
                            occ.add((r_i + dr, col + dc))
                    col += cs
                widths.append(max((c + 1 for (rr, c) in occ if rr == r_i), default=0))
            if any(w > cc for w in widths):
                hits.append(
                    {
                        "table_id": str(node.get("table_id") or ""),
                        "start_page": int(node.get("start_page") or 0),
                        "column_count": cc,
                        "header_row_widths": widths,
                        "is_spread": bool(node.get("spread_layout")),
                    }
                )
    return hits


def count_typst_header_footnotes(typ_text: str) -> int:
    """Count `#footnote(` calls emitted inside repeated Typst `table.header(...)` blocks (B5/C2)."""
    total = 0
    idx = 0
    while True:
        pos = typ_text.find("table.header(", idx)
        if pos == -1:
            break
        i = pos + len("table.header(")
        depth = 1
        while i < len(typ_text) and depth > 0:
            if typ_text[i] == "\\" and i + 1 < len(typ_text):
                i += 2
                continue
            if typ_text[i] == "(":
                depth += 1
            elif typ_text[i] == ")":
                depth -= 1
            i += 1
        total += typ_text[pos:i].count("#footnote(")
        idx = i
    return total


def _index_ast_table_row_cells(ast_doc: dict[str, Any]) -> dict[str, list[str]]:
    ast_row_cells: dict[str, list[str]] = {}
    for sec in ast_doc.get("sections") or []:
        all_nodes = list(sec.get("nodes") or [])
        for fn in sec.get("footnotes") or []:
            all_nodes.extend(fn.get("nodes") or [])
        for node in all_nodes:
            if node.get("kind") != "table":
                continue
            for row in list(node.get("header_rows") or []) + list(node.get("body_rows") or []):
                rbid = str(row.get("block_id") or "")
                if rbid:
                    ast_row_cells[rbid] = [
                        " ".join(str(c.get("plain_text") or "").split()) for c in (row.get("cells") or [])
                    ]
    return ast_row_cells


def _norm_correction_cell(s: str) -> str:
    cleaned = re.sub(r"\[\[(?:NOTE|FOLIO|FNFOLIO|ENDNOTE):[^\]]+\]\]", "", s)
    return " ".join(cleaned.split())


def _norm_ast_cell_for_cmp(s: str) -> str:
    # Keep fraction numerators before `⁄`, strip inline callout superscripts/tags, and join soft line-wrap hyphens.
    cleaned = re.sub(r"<sup>([^<]*)</sup>(?=\u2044)", r"\1", s)
    cleaned = re.sub(r"<sup>[^<]*</sup>", "", cleaned)
    cleaned = re.sub(r"</?(?:i|b|sc|sub|unclear)>", "", cleaned)
    cleaned = re.sub(r"\[\[(?:NOTE|FOLIO|FNFOLIO|ENDNOTE):[^\]]+\]\]", "", cleaned)
    cleaned = re.sub(r"([A-Za-z])-\s+([A-Za-z])", r"\1\2", cleaned)
    cleaned = re.sub(r"[*†‡§‖¶]", "", cleaned)
    return " ".join(cleaned.split())


def _cell_present_in_ast(val: str, ast_norms: list[str]) -> bool:
    if not val:
        return True
    if any(val in av or (len(av) >= 3 and av in val) for av in ast_norms):
        return True
    # Handle spread-gutter header merges (e.g. `CE I` merged into `CEPHALIC INDEX.`).
    parts = [p for p in val.split() if p]
    if len(parts) < 2:
        return False
    for av in ast_norms:
        pos = 0
        matched_all = True
        for tok in parts:
            found = av.find(tok, pos)
            if found == -1:
                matched_all = False
                break
            pos = found + len(tok)
        if matched_all:
            return True
    return False


def find_ineffective_applied_corrections(
    ast_doc: dict[str, Any],
    raw_blocks: list[dict[str, Any]],
    corrected_blocks: list[dict[str, Any]],
    corrections: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Flag applied text/cell corrections whose post-correction table cells or text failed to reach `book_ast.json` (B4)."""
    if not corrections:
        return []
    raw_by_id = {str(b.get("block_id") or ""): b for b in raw_blocks}
    post_by_id = {str(b.get("block_id") or ""): b for b in corrected_blocks}
    ast_row_cells = _index_ast_table_row_cells(ast_doc)

    touched_table_ids = {
        str(corr.get("block_id_hint") or "")
        for corr in corrections
        if corr.get("op") in {"set_text", "set_cells"} and str(corr.get("block_id_hint") or "") in post_by_id
    }

    hits: list[dict[str, Any]] = []
    for bid in sorted(touched_table_ids):
        post = post_by_id.get(bid)
        if not post or post.get("type") != "table_row" or not post.get("cells"):
            continue
        post_nonempty = [
            x
            for x in (_norm_correction_cell(str(c.get("plain_text") or c.get("text") or "")) for c in post["cells"])
            if x
        ]
        plain_nonempty = [
            x for x in (_norm_correction_cell(p) for p in str(post.get("plain_text") or "").split("|")) if x
        ]
        if post_nonempty != plain_nonempty:
            hits.append(
                {
                    "block_id": bid,
                    "page_number": int(post.get("page_number") or 0),
                    "reason": "table_row_cells_text_desync",
                    "cells_preview": " | ".join(post_nonempty)[:120],
                    "plain_preview": " | ".join(plain_nonempty)[:120],
                }
            )
            continue
        if bid in ast_row_cells:
            raw = raw_by_id.get(bid)
            raw_cmp = (
                [
                    _norm_ast_cell_for_cmp(str(c.get("text") or c.get("plain_text") or ""))
                    for c in (raw.get("cells") or [])
                ]
                if raw and raw.get("cells")
                else []
            )
            post_cmp = [_norm_ast_cell_for_cmp(str(c.get("text") or c.get("plain_text") or "")) for c in post["cells"]]
            ast_cmp = [_norm_ast_cell_for_cmp(x) for x in ast_row_cells[bid] if x]
            changed_vals = [v for v in post_cmp if v and v not in raw_cmp]
            missing_vals = [v for v in changed_vals if not _cell_present_in_ast(v, ast_cmp)]
            if missing_vals:
                hits.append(
                    {
                        "block_id": bid,
                        "page_number": int(post.get("page_number") or 0),
                        "reason": "corrected_table_cell_missing_in_ast",
                        "missing_cells": missing_vals[:5],
                    }
                )
    return hits

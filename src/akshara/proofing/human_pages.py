"""Lossless human-page codec and storage (`books/<id>/human_pages/pNNNN.json`).

Implements `DECISIONS.md` D37/D43 & `akshara_proofing` Decisions #9/#20/#21:
- Preserves `[@block_id ...]`, block types, footnotes, sidenotes (`margin_note`),
  verse stanza breaks, and 2D table `colspan`/`rowspan`/`table_role` losslessly.
- Guarantees `compute_page_text_sha256` zero-edit round-trip identity across every
  page in the corpus.
- Stores accepted human pages in `books/<book_id>/human_pages/pNNNN.json` so
  re-extractions never overwrite human work when `source_page_sha256` matches.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json
from akshara.core.hashes import sha256_text
from akshara.core.paths import RepoPaths
from akshara.core.schema import validate_data
from akshara.core.tags import parse_tagged_text

HUMAN_PAGE_VERSION = "human-page-v1"
SECRET_PATH_RE = re.compile(r"/(?:home|Users)/[^/\s\"']+/[^\s\"']*")
BLOCK_HEADER_RE = re.compile(r"^\[@(.+)\]\s*$")
CELL_SPAN_SUFFIX_RE = re.compile(r"\s*\{((?:(?:colspan|rowspan)=\d+,?)+)\}\s*$")
EDITOR_NOTE_RE = re.compile(r"\[\*\*[^\]]*\]")
ATTR_KV_RE = re.compile(r'(\w+)=("(?:\\.|[^"])*"|\S+)')
WORD_TOKEN_RE = re.compile(r"\b[A-Za-z\u00C0-\u024F\u1E00-\u1EFF]{3,}(?:['’-][A-Za-z\u00C0-\u024F\u1E00-\u1EFF]+)?\b")
DIACRITIC_CHAR_RE = re.compile(r"[\u00C0-\u024F\u1E00-\u1EFF\u0900-\u097F\u0370-\u03FF]")

_EXCLUDED_NOISE_TYPES = frozenset({"scanner_residue", "noise"})
_FURNITURE_TYPES = frozenset({"running_header", "folio"})
_DISPLAY_TO_IR_TYPE = {"sidenote": "margin_note"}
_IR_TO_DISPLAY_TYPE = {"margin_note": "sidenote"}


def _serialize_cell(cell: dict[str, Any]) -> str:
    raw = str(cell.get("tagged_text") if "tagged_text" in cell else cell.get("text") or "")
    esc = raw.replace("\\", "\\\\").replace("|", "\\|").replace("\r\n", "\n").replace("\n", "<br>")
    colspan = int(cell.get("colspan") or 1)
    rowspan = int(cell.get("rowspan") or 1)
    span_parts: list[str] = []
    if colspan > 1:
        span_parts.append(f"colspan={colspan}")
    if rowspan > 1:
        span_parts.append(f"rowspan={rowspan}")
    if span_parts:
        suffix = "{" + ",".join(span_parts) + "}"
        return f"{esc} {suffix}" if esc else suffix
    return esc


def _serialize_table_row_line(cells: list[dict[str, Any]]) -> str:
    if not cells:
        return ""
    if len(cells) == 1:
        s0 = _serialize_cell(cells[0])
        return s0
    return " | ".join(_serialize_cell(c) for c in cells)


def _split_escaped_pipe_cells(line: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "\\" and i + 1 < n and line[i + 1] in ("\\", "|"):
            buf.append(line[i : i + 2])
            i += 2
            continue
        if ch == "|":
            parts.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    parts.append("".join(buf))
    if len(parts) == 1:
        return parts
    cleaned: list[str] = []
    last = len(parts) - 1
    for idx, p in enumerate(parts):
        s = p
        if idx > 0 and s.startswith(" "):
            s = s[1:]
        if idx < last and s.endswith(" "):
            s = s[:-1]
        cleaned.append(s)
    return cleaned


def _parse_serialized_cell(token: str) -> dict[str, Any]:
    colspan = 1
    rowspan = 1
    body = token
    m_span = CELL_SPAN_SUFFIX_RE.search(body)
    if m_span:
        for kv in m_span.group(1).split(","):
            if "=" in kv:
                k, v = kv.split("=", 1)
                if k == "colspan":
                    colspan = max(1, min(64, int(v)))
                elif k == "rowspan":
                    rowspan = max(1, min(64, int(v)))
        body = body[: m_span.start()]

    # Unescape \\ and \| and restore <br> to \n
    out_chars: list[str] = []
    i = 0
    n = len(body)
    while i < n:
        if body[i] == "\\" and i + 1 < n and body[i + 1] in ("\\", "|"):
            out_chars.append(body[i + 1])
            i += 2
        else:
            out_chars.append(body[i])
            i += 1
    raw_text = re.sub(r"<br\s*/?>", "\n", "".join(out_chars), flags=re.IGNORECASE)
    return {"raw_text": raw_text, "colspan": colspan, "rowspan": rowspan}


def _strip_editor_notes(text: str, notes_sink: list[str]) -> str:
    if "[**" not in text:
        return text
    for m in EDITOR_NOTE_RE.finditer(text):
        notes_sink.append(m.group(0))
    # Collapse double space created when a note sits between words (`foo [** n] bar` -> `foo bar`)
    out = re.sub(r" \[\*\*[^\]]*\](?= )", "", text)
    return EDITOR_NOTE_RE.sub("", out)


def _format_block_header(blk: dict[str, Any]) -> str:
    bid = str(blk["block_id"])
    btype = str(blk.get("type") or "body")
    disp_type = _IR_TO_DISPLAY_TYPE.get(btype, btype)
    parts = [bid]
    if disp_type != "body":
        parts.append(disp_type)
    if btype == "table_row" and blk.get("table_role"):
        parts.append(f"role={json.dumps(str(blk['table_role']), ensure_ascii=False)}")
    if blk.get("note_label") is not None:
        parts.append(f"label={json.dumps(str(blk['note_label']), ensure_ascii=False)}")
    if btype == "heading" and blk.get("heading_level") is not None:
        parts.append(f"level={int(blk['heading_level'])}")
    if blk.get("continues_from_prev"):
        parts.append("cont_prev")
    if blk.get("continues_to_next"):
        parts.append("cont_next")
    if blk.get("unlinked_note"):
        parts.append("unlinked")
    return f"[@{' '.join(parts)}]"


def _parse_block_header(spec: str) -> dict[str, Any]:
    kv_map: dict[str, str] = {}

    def _pull_kv(m: re.Match[str]) -> str:
        k, raw_v = m.group(1), m.group(2)
        if raw_v.startswith('"') and raw_v.endswith('"'):
            try:
                kv_map[k] = str(json.loads(raw_v))
            except Exception:
                kv_map[k] = raw_v[1:-1]
        else:
            kv_map[k] = raw_v
        return " "

    rem = ATTR_KV_RE.sub(_pull_kv, spec).strip()
    tokens = [t for t in rem.split() if t]
    flag_tokens = {"cont_prev", "cont_next", "unlinked"}
    flags = {t for t in tokens[1:] if t in flag_tokens}
    non_flags = [t for t in tokens if t not in flag_tokens]

    block_id = non_flags[0] if non_flags else "new"
    disp_type = non_flags[1] if len(non_flags) >= 2 else "body"
    ir_type = _DISPLAY_TO_IR_TYPE.get(disp_type, disp_type)

    return {
        "block_id": block_id,
        "type": ir_type,
        "table_role": kv_map.get("role"),
        "note_label": kv_map.get("label"),
        "heading_level": int(kv_map["level"]) if "level" in kv_map and kv_map["level"].isdigit() else None,
        "continues_from_prev": "cont_prev" in flags,
        "continues_to_next": "cont_next" in flags,
        "unlinked_note": "unlinked" in flags,
    }


def parse_dp_metadata_header(full_or_body: str) -> tuple[dict[str, str], str]:
    """Split optional `akshara-page: 2 ... ---` metadata header from body text."""
    norm = full_or_body.replace("\r\n", "\n")
    if norm.startswith("akshara-page:"):
        sep = norm.find("\n---\n")
        body_offset = 5
        if sep == -1 and norm.endswith("\n---"):
            sep = len(norm) - 4
            body_offset = 4
        if sep != -1:
            hdr_raw = norm[:sep]
            body = norm[sep + body_offset :]
            hdr: dict[str, str] = {}
            for line in hdr_raw.splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    hdr[k.strip()] = v.strip()
            return hdr, body
    return {}, norm


def blocks_to_dp_text(page_blocks: list[dict[str, Any]]) -> tuple[str, dict[str, Any]]:
    """Serialize one page's post-correction BlockIR blocks into lossless block-anchored DP text.

    `running_header`, `folio`, `scanner_residue`, and `noise` blocks are omitted from the
    volunteer editing surface (kept in the page shard's `blocks` for lossless reconstruction).
    """
    chunks: list[str] = []
    editable_count = 0
    table_row_count = 0
    unclear_count = 0

    for blk in page_blocks:
        btype = str(blk.get("type") or "body")
        if btype in _EXCLUDED_NOISE_TYPES or btype in _FURNITURE_TYPES:
            continue
        editable_count += 1
        hdr = _format_block_header(blk)
        if btype == "table_row" and isinstance(blk.get("cells"), list):
            table_row_count += 1
            body = _serialize_table_row_line(blk["cells"])
        else:
            body = str(blk.get("tagged_text") or "").replace("\r\n", "\n").rstrip("\n")
        unclear_count += body.count("<unclear>")
        if body:
            chunks.append(f"{hdr}\n{body}")
        else:
            chunks.append(hdr)

    dp_body = ("\n\n".join(chunks) + "\n") if chunks else ""
    return dp_body, {
        "editable_block_count": editable_count,
        "table_row_count": table_row_count,
        "unclear_count": unclear_count,
        "dp_text_sha256": sha256_text(dp_body),
    }


def _partition_dp_sections(lines: list[str]) -> list[tuple[dict[str, Any], list[str]]]:
    parsed_sections: list[tuple[dict[str, Any], list[str]]] = []
    cur_header: dict[str, Any] | None = None
    cur_lines: list[str] = []

    for line in lines:
        m = BLOCK_HEADER_RE.match(line)
        if m:
            if cur_header is not None:
                if cur_lines and cur_lines[-1] == "":
                    cur_lines.pop()
                parsed_sections.append((cur_header, cur_lines))
            cur_header = _parse_block_header(m.group(1))
            cur_lines = []
        elif cur_header is None:
            if not line.strip():
                continue
            cur_header = {
                "block_id": "new",
                "type": "body",
                "table_role": None,
                "note_label": None,
                "heading_level": None,
                "continues_from_prev": False,
                "continues_to_next": False,
                "unlinked_note": False,
            }
            cur_lines = [line]
        else:
            cur_lines.append(line)

    if cur_header is not None:
        while cur_lines and cur_lines[-1] == "":
            cur_lines.pop()
        parsed_sections.append((cur_header, cur_lines))
    return parsed_sections


def _reconstruct_table_row_block(
    *,
    bid: str,
    page_number: int,
    hinfo: dict[str, Any],
    orig: dict[str, Any] | None,
    cleaned_joined: str,
    has_ed_note: bool,
) -> dict[str, Any]:
    role = hinfo["table_role"] if hinfo["table_role"] is not None else (orig.get("table_role") if orig else "data")
    if (
        orig is not None
        and not has_ed_note
        and orig.get("type") == "table_row"
        and isinstance(orig.get("cells"), list)
        and orig.get("table_role") == role
        and bool(orig.get("continues_from_prev", False)) == hinfo["continues_from_prev"]
        and bool(orig.get("continues_to_next", False)) == hinfo["continues_to_next"]
        and _serialize_table_row_line(orig["cells"]) == cleaned_joined
    ):
        return dict(orig)

    raw_cell_tokens = _split_escaped_pipe_cells(cleaned_joined) if cleaned_joined != "" else [""]
    norm_cells: list[dict[str, Any]] = []
    for tok in raw_cell_tokens:
        pc = _parse_serialized_cell(tok)
        ct, cp, _ = parse_tagged_text(pc["raw_text"])
        norm_cells.append(
            {
                "text": ct,
                "plain_text": cp,
                "colspan": pc["colspan"],
                "rowspan": pc["rowspan"],
            }
        )
    tt, pt, spans = parse_tagged_text(" | ".join(c["text"] for c in norm_cells))
    blk_out: dict[str, Any] = (
        dict(orig)
        if orig
        else {
            "block_id": bid,
            "page_number": int(page_number),
            "reading_order": 1,
            "bbox": [80, 100, 920, 900],
        }
    )
    blk_out["block_id"] = bid
    blk_out["page_number"] = int(orig["page_number"]) if orig else int(page_number)
    blk_out["type"] = "table_row"
    blk_out["table_role"] = role
    blk_out["cells"] = norm_cells
    blk_out["tagged_text"] = tt
    blk_out["plain_text"] = pt
    blk_out["style_spans"] = [s.to_dict() for s in spans]
    blk_out["continues_from_prev"] = hinfo["continues_from_prev"]
    blk_out["continues_to_next"] = hinfo["continues_to_next"]
    blk_out.pop("note_label", None)
    blk_out.pop("heading_level", None)
    blk_out.pop("unlinked_note", None)
    return blk_out


def _reconstruct_text_block(
    *,
    bid: str,
    page_number: int,
    btype: str,
    hinfo: dict[str, Any],
    orig: dict[str, Any] | None,
    cleaned_joined: str,
    has_ed_note: bool,
) -> dict[str, Any]:
    note_lbl = hinfo["note_label"]
    h_lvl = (
        hinfo["heading_level"]
        if hinfo["heading_level"] is not None
        else (orig.get("heading_level") if (orig and btype == "heading") else None)
    )
    if (
        orig is not None
        and not has_ed_note
        and orig.get("type") == btype
        and orig.get("note_label") == note_lbl
        and orig.get("heading_level") == h_lvl
        and bool(orig.get("continues_from_prev", False)) == hinfo["continues_from_prev"]
        and bool(orig.get("continues_to_next", False)) == hinfo["continues_to_next"]
        and bool(orig.get("unlinked_note", False)) == hinfo["unlinked_note"]
        and str(orig.get("tagged_text") or "").rstrip("\n") == cleaned_joined.rstrip("\n")
    ):
        return dict(orig)

    tt, pt, spans = parse_tagged_text(cleaned_joined)
    blk_out: dict[str, Any] = (
        dict(orig)
        if orig
        else {
            "block_id": bid,
            "page_number": int(page_number),
            "reading_order": 1,
            "bbox": [80, 100, 920, 900],
        }
    )
    blk_out["block_id"] = bid
    blk_out["page_number"] = int(orig["page_number"]) if orig else int(page_number)
    blk_out["type"] = btype
    blk_out["tagged_text"] = tt
    blk_out["plain_text"] = pt
    blk_out["style_spans"] = [s.to_dict() for s in spans]
    blk_out["cells"] = None
    blk_out["note_label"] = note_lbl
    blk_out.pop("table_role", None)
    if btype == "footnote" and hinfo["unlinked_note"]:
        blk_out["unlinked_note"] = True
    else:
        blk_out.pop("unlinked_note", None)
    if btype == "heading" and h_lvl is not None:
        blk_out["heading_level"] = h_lvl
    else:
        blk_out.pop("heading_level", None)
    blk_out["continues_from_prev"] = hinfo["continues_from_prev"]
    blk_out["continues_to_next"] = hinfo["continues_to_next"]
    return blk_out


def _splice_furniture_blocks(
    reconstructed_editable: list[dict[str, Any]],
    furniture_before_first: list[dict[str, Any]],
    furniture_after_id: dict[str, list[dict[str, Any]]],
    explicit_ids_seen: set[str],
) -> list[dict[str, Any]]:
    emitted_furniture_ids: set[str] = set()
    final_blocks: list[dict[str, Any]] = []
    for fb in furniture_before_first:
        fid = str(fb["block_id"])
        if fid not in explicit_ids_seen:
            final_blocks.append(dict(fb))
            emitted_furniture_ids.add(fid)

    for eb in reconstructed_editable:
        final_blocks.append(eb)
        for fb in furniture_after_id.get(str(eb["block_id"]), []):
            fid = str(fb["block_id"])
            if fid not in explicit_ids_seen and fid not in emitted_furniture_ids:
                final_blocks.append(dict(fb))
                emitted_furniture_ids.add(fid)

    for aid, fbs in furniture_after_id.items():
        if aid not in explicit_ids_seen:
            for fb in fbs:
                fid = str(fb["block_id"])
                if fid not in explicit_ids_seen and fid not in emitted_furniture_ids:
                    final_blocks.append(dict(fb))
                    emitted_furniture_ids.add(fid)

    for order_i, b in enumerate(final_blocks, start=1):
        b["reading_order"] = order_i
    return final_blocks


def dp_text_to_blocks(
    dp_text: str,
    base_blocks: list[dict[str, Any]] | None = None,
    *,
    page_number: int = 1,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Reconstruct full post-correction BlockIR blocks + editor notes from lossless DP text.

    When `base_blocks` is supplied:
    - Unchanged blocks preserve their exact `BlockIR` dict (`bbox`, `style_spans`, `tagged_text`),
      guaranteeing 100% `compute_page_text_sha256` round-trip parity.
    - `running_header` and `folio` blocks from `base_blocks` stay in their original relative slots
      unless explicitly edited via a `[@... folio]` / `[@... running_header]` header in `dp_text`.
    """
    _hdr_meta, body = parse_dp_metadata_header(dp_text)
    lines = body.replace("\r\n", "\n").splitlines()

    clean_base = [dict(b) for b in (base_blocks or []) if b.get("type") not in _EXCLUDED_NOISE_TYPES]
    base_by_id: dict[str, dict[str, Any]] = {str(b["block_id"]): b for b in clean_base}

    furniture_before_first: list[dict[str, Any]] = []
    furniture_after_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
    last_editable_id: str | None = None
    for b in clean_base:
        if b.get("type") in _FURNITURE_TYPES:
            if last_editable_id is None:
                furniture_before_first.append(b)
            else:
                furniture_after_id[last_editable_id].append(b)
        else:
            last_editable_id = str(b["block_id"])

    parsed_sections = _partition_dp_sections(lines)
    editor_notes: list[str] = []
    explicit_ids_seen: set[str] = set()
    used_ids: set[str] = {str(b["block_id"]) for b in clean_base}
    mint_counter = 1

    def _mint_id() -> str:
        nonlocal mint_counter
        while True:
            cand = f"p{page_number:04d}-human-b{mint_counter:03d}"
            mint_counter += 1
            if cand not in used_ids:
                used_ids.add(cand)
                return cand

    reconstructed_editable: list[dict[str, Any]] = []
    for hinfo, blines in parsed_sections:
        raw_bid = str(hinfo["block_id"])
        if raw_bid == "new" or raw_bid in explicit_ids_seen:
            bid = _mint_id()
            orig = None
        else:
            bid = raw_bid
            used_ids.add(bid)
            orig = base_by_id.get(bid)
        explicit_ids_seen.add(bid)

        btype = str(hinfo["type"] or (orig.get("type") if orig else "body"))
        raw_joined = "\n".join(blines)
        has_ed_note = "[**" in raw_joined
        cleaned_joined = _strip_editor_notes(raw_joined, editor_notes)

        if btype == "table_row":
            reconstructed_editable.append(
                _reconstruct_table_row_block(
                    bid=bid,
                    page_number=page_number,
                    hinfo=hinfo,
                    orig=orig,
                    cleaned_joined=cleaned_joined,
                    has_ed_note=has_ed_note,
                )
            )
        else:
            reconstructed_editable.append(
                _reconstruct_text_block(
                    bid=bid,
                    page_number=page_number,
                    btype=btype,
                    hinfo=hinfo,
                    orig=orig,
                    cleaned_joined=cleaned_joined,
                    has_ed_note=has_ed_note,
                )
            )

    final_blocks = _splice_furniture_blocks(
        reconstructed_editable,
        furniture_before_first,
        furniture_after_id,
        explicit_ids_seen,
    )
    return final_blocks, editor_notes


def human_pages_dir(book_id: str, *, paths: RepoPaths | None = None) -> Path:
    repo = paths or RepoPaths.from_root()
    return repo.book_dir(book_id) / "human_pages"


def load_human_pages(book_id: str, *, paths: RepoPaths | None = None) -> dict[int, dict[str, Any]]:
    """Load all schema-validated human-proofread pages for `book_id`, keyed by `page_number`."""
    hp_dir = human_pages_dir(book_id, paths=paths)
    if not hp_dir.is_dir():
        return {}
    out: dict[int, dict[str, Any]] = {}
    for p in sorted(hp_dir.glob("p[0-9]*.json")):
        payload = json.loads(p.read_text(encoding="utf-8"))
        validate_data("human_page", payload)
        if str(payload.get("book_id") or "") != book_id:
            raise ValueError(f"{p} belongs to {payload.get('book_id')!r}, not {book_id!r}")
        pnum = int(payload["page_number"])
        out[pnum] = payload
    return out


def save_human_page(
    book_id: str,
    *,
    page_number: int,
    source_page_sha256: str,
    page_blocks: list[dict[str, Any]],
    reviewer: str,
    state: str = "verified",
    p1_reviewer: str | None = None,
    printed_folio: str = "",
    dp_text: str | None = None,
    editor_notes: list[str] | None = None,
    updated_at: str | None = None,
    paths: RepoPaths | None = None,
) -> Path:
    """Persist a lossless human-proofread page into `books/<book_id>/human_pages/pNNNN.json`."""
    from akshara.proofing.ledger import GENERIC_HUMAN_HANDLES, compute_page_text_sha256

    rev_clean = reviewer.strip()
    if not rev_clean or rev_clean.casefold() in GENERIC_HUMAN_HANDLES:
        raise ValueError(f"Human page requires a non-generic reviewer handle, got {reviewer!r}")
    if state not in {"p1_proofed", "verified"}:
        raise ValueError(f"Human page state must be 'p1_proofed' or 'verified', got {state!r}")

    clean_blocks = [
        dict(b)
        for b in page_blocks
        if int(b.get("page_number", page_number)) == int(page_number) and b.get("type") not in _EXCLUDED_NOISE_TYPES
    ]
    for idx, b in enumerate(clean_blocks, start=1):
        b["reading_order"] = idx

    text_sha = compute_page_text_sha256(clean_blocks)
    eff_dp = dp_text if dp_text is not None else blocks_to_dp_text(clean_blocks)[0]
    p1_clean = p1_reviewer.strip() if p1_reviewer and p1_reviewer.strip() else None
    if p1_clean and (p1_clean.casefold() == rev_clean.casefold() or p1_clean.casefold() in GENERIC_HUMAN_HANDLES):
        p1_clean = None

    ver_level = 0 if state == "p1_proofed" else (2 if p1_clean else 1)
    payload: dict[str, Any] = {
        "version": HUMAN_PAGE_VERSION,
        "book_id": book_id,
        "page_number": int(page_number),
        "printed_folio": str(printed_folio or ""),
        "source_page_sha256": source_page_sha256,
        "page_text_sha256": text_sha,
        "state": state,
        "reviewer": rev_clean,
        "p1_reviewer": p1_clean,
        "verification_level": ver_level,
        "updated_at": updated_at or datetime.now(UTC).isoformat(),
        "dp_text": eff_dp,
        "editor_notes": list(editor_notes or []),
        "blocks": clean_blocks,
    }
    validate_data("human_page", payload)
    target = human_pages_dir(book_id, paths=paths) / f"p{int(page_number):04d}.json"
    return atomic_write_json(target, payload)


def compute_reextraction_diffs_against_human_pages(
    book_id: str,
    candidate_blocks: list[dict[str, Any]],
    candidate_pages: list[dict[str, Any]],
    *,
    paths: RepoPaths | None = None,
) -> list[dict[str, Any]]:
    """Compare a new model extraction against human-locked pages without overwriting human text (Decision #9)."""
    from akshara.proofing.ledger import compute_page_text_sha256

    human_map = load_human_pages(book_id, paths=paths)
    if not human_map:
        return []
    cand_by_p: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for b in candidate_blocks:
        cand_by_p[int(b["page_number"])].append(b)
    scan_by_p = {int(p["page_number"]): str(p.get("source_page_sha256") or "") for p in candidate_pages}

    diffs: list[dict[str, Any]] = []
    for pnum, hrec in sorted(human_map.items()):
        new_scan = scan_by_p.get(pnum, "")
        same_scan = bool(new_scan and new_scan == hrec["source_page_sha256"])
        c_blocks = cand_by_p.get(pnum, [])
        cand_sha = compute_page_text_sha256(c_blocks)
        if not same_scan or cand_sha != hrec["page_text_sha256"]:
            cand_dp, _ = blocks_to_dp_text(c_blocks)
            diffs.append(
                {
                    "page_number": pnum,
                    "same_source_scan": same_scan,
                    "human_state": hrec["state"],
                    "human_page_text_sha256": hrec["page_text_sha256"],
                    "candidate_page_text_sha256": cand_sha,
                    "human_dp_text": hrec["dp_text"],
                    "candidate_dp_text": cand_dp,
                }
            )
    return diffs

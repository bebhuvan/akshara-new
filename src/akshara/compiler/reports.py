"""Deterministic Edition Reports: `EDITORIAL_NOTE.md`, `EDITION_REPORT.md`, and `PROOFING_BRIEFING.md`.

Replaces legacy 1.4 MB wall-of-noise debug dumps with three focused, high-signal documents (<20 KB each)
built at $0 LLM cost from `BookAST`, `BlockIR`, `rubric_score.json`, `cost_ledger.json`, `line_wraps.json`,
`witness_numeric_diffs.json`, `pro_table_adjudications.json`, and `proof_ledger.json`:

1. `EDITORIAL_NOTE.md`    : Reader-facing scholarly colophon ("A Note On This Edition").
2. `EDITION_REPORT.md`    : Solo-operator verification, spend/cache telemetry, rescue/witness/hyphenation audit.
3. `PROOFING_BRIEFING.md` : Volunteer-friendly 4-Mission Proofreading Field Guide (also embedded in Proofing UI).
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from akshara.compiler.reader_statement import describe_reader
from akshara.core.atomic import atomic_write_json, atomic_write_text
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.core.scripts import script_histogram

_NON_ASCII_LETTER_RE = re.compile(r"[^\x00-\x7F]")
_TYPOGRAPHIC_PUNCT = set("“”‘’—–…•†‡§‖¶£₹°×÷½¼¾¹²³⁰⁴⁵⁶⁷⁸⁹")


def _reading_layer_lines(stats: dict[str, Any]) -> list[str]:
    """What the reading forms (web, EPUB, PDF) change in presentation; TEI and Markdown keep the print."""
    if not stats:
        return []
    done: list[str] = []
    if stats.get("spacing_closed"):
        done.append(
            f"the space the compositor set before `! ? ; :` and inside quotation marks is closed up "
            f"(**{stats['spacing_closed']}** places)"
        )
    if stats.get("quotes_curled"):
        done.append(f"**{stats['quotes_curled']}** straight quotation marks and apostrophes are set as curly ones")
    if stats.get("stanza_labels"):
        done.append(f"**{stats['stanza_labels']}** printed stanza numbers are set as labels on their stanzas")
    if stats.get("stanza_joins"):
        done.append(f"**{stats['stanza_joins']}** stanzas cut by a page turn are joined, keeping the page mark")
    if stats.get("original_volume_sections"):
        done.append(
            f"**{stats['original_volume_sections']}** section(s) printed only as part of the physical volume "
            "(publishers' lists and advertisements) are placed at the end"
        )
    if not done:
        return []
    return [
        "- **Reading Editions Only**: In the web chapters, the one-page edition, the EPUB and the PDF, "
        + "; ".join(done)
        + ". The TEI XML and Markdown keep the page exactly as printed."
    ]


def generate_edition_reports(
    *,
    book: BookConfig,
    envelope: dict[str, Any],
    ast_doc: dict[str, Any],
    rubric_report: dict[str, Any],
    run_dir: Path,
    out_dir: Path,
    reading_layer: dict[str, Any] | None = None,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    """Generate `EDITORIAL_NOTE.md`, `EDITION_REPORT.md`, `PROOFING_BRIEFING.md`, and `proofing_briefing.json`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    ctx = _collect_verification_context(
        book=book,
        envelope=envelope,
        ast_doc=ast_doc,
        rubric_report=rubric_report,
        run_dir=run_dir,
        paths=paths,
    )

    ctx["reading_layer"] = reading_layer or {}
    editorial_md = _render_editorial_note_md(ctx)
    operator_md = _render_operator_edition_report_md(ctx)
    briefing_md = _render_proofing_briefing_md(ctx)

    ed_note_path = atomic_write_text(out_dir / "EDITORIAL_NOTE.md", editorial_md)
    op_report_path = atomic_write_text(out_dir / "EDITION_REPORT.md", operator_md)
    briefing_path = atomic_write_text(out_dir / "PROOFING_BRIEFING.md", briefing_md)
    briefing_json_path = atomic_write_json(out_dir / "proofing_briefing.json", ctx["briefing_payload"])

    # Also mirror `REPORT.md` inside `run_dir` so inspecting a run folder directly always shows its human report
    if run_dir.is_dir():
        atomic_write_text(run_dir / "REPORT.md", operator_md)

    return {
        "editorial_note": str(ed_note_path),
        "edition_report": str(op_report_path),
        "proofing_briefing": str(briefing_path),
        "proofing_briefing_json": str(briefing_json_path),
        "briefing_payload": ctx["briefing_payload"],
    }


def _load_optional_json(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _load_cost_telemetry(run_dir: Path, run_summary: dict[str, Any]) -> dict[str, Any]:
    cost_ledger: dict[str, Any] = _load_optional_json(run_dir / "cost_ledger.json") or {}
    if not cost_ledger.get("entries") and (run_dir / "cost_ledger.jsonl").is_file():
        jsonl_entries: list[dict[str, Any]] = []
        for raw_ln in (run_dir / "cost_ledger.jsonl").read_text(encoding="utf-8", errors="replace").splitlines():
            raw_ln = raw_ln.strip()
            if raw_ln:
                try:
                    jsonl_entries.append(json.loads(raw_ln))
                except Exception:
                    continue
        if jsonl_entries:
            fallback_ledger: dict[str, Any] = {
                "entries": jsonl_entries,
                "total_spent_usd": round(sum(float(e.get("cost_usd") or 0.0) for e in jsonl_entries), 6),
            }
            cost_ledger = fallback_ledger
    ledger_entries = list(cost_ledger.get("entries") or [])
    raw_spent = cost_ledger.get("total_spent_usd")
    total_spent_usd = float(raw_spent if raw_spent is not None else (run_summary.get("total_spent_usd") or 0.0))
    spend_by_stage: dict[str, float] = {}
    calls_by_stage: Counter[str] = Counter()
    spend_by_model: dict[str, float] = {}
    total_in_tok = total_cached_tok = total_out_tok = total_thought_tok = 0
    for ent in ledger_entries:
        st = str(ent.get("stage") or "unknown")
        mod = f"{ent.get('provider', 'unknown')}/{ent.get('model', 'unknown')}"
        c = float(ent.get("cost_usd") or 0.0)
        spend_by_stage[st] = round(spend_by_stage.get(st, 0.0) + c, 6)
        calls_by_stage[st] += 1
        spend_by_model[mod] = round(spend_by_model.get(mod, 0.0) + c, 6)
        total_in_tok += int(ent.get("input_tokens") or 0)
        total_cached_tok += int(ent.get("cached_input_tokens") or 0)
        total_out_tok += int(ent.get("output_tokens") or 0)
        total_thought_tok += int(ent.get("thoughts_tokens") or 0)
    return {
        "total_spent_usd": total_spent_usd,
        "spend_by_stage": spend_by_stage,
        "calls_by_stage": dict(calls_by_stage),
        "spend_by_model": spend_by_model,
        "total_in_tok": total_in_tok,
        "total_cached_tok": total_cached_tok,
        "total_out_tok": total_out_tok,
        "total_thought_tok": total_thought_tok,
        "cache_hit_ratio": (total_cached_tok / total_in_tok) if total_in_tok > 0 else 0.0,
    }


def _collect_ast_stitch_metrics(
    sections: list[dict[str, Any]],
) -> tuple[int, list[tuple[int, int, str]], list[tuple[int, int, str]], int]:
    rejoined_paragraphs = 0
    split_footnotes: list[tuple[int, int, str]] = []
    multipage_tables: list[tuple[int, int, str]] = []
    total_footnotes = 0
    for sec in sections:
        for nd in sec.get("nodes") or []:
            if nd.get("kind") in {"paragraph", "blockquote"} and int(nd.get("end_page") or nd["page_number"]) > int(
                nd["page_number"]
            ):
                rejoined_paragraphs += 1
            elif nd.get("kind") == "table" and int(nd.get("end_page") or nd["start_page"]) > int(nd["start_page"]):
                multipage_tables.append(
                    (int(nd["start_page"]), int(nd["end_page"]), str(nd.get("caption") or "Untitled table")[:70])
                )
        for fn in sec.get("footnotes") or []:
            total_footnotes += 1
            b_ids = fn.get("source_block_ids") or fn.get("block_ids") or []
            if len(b_ids) > 1:
                pages_spanned = sorted(
                    {int(bid.split("-")[0].lstrip("p")) for bid in b_ids if bid.startswith("p") and "-" in bid}
                )
                if len(pages_spanned) > 1:
                    split_footnotes.append(
                        (pages_spanned[0], pages_spanned[-1], str(fn.get("label") or fn.get("symbol") or ""))
                    )
    return rejoined_paragraphs, split_footnotes, multipage_tables, total_footnotes


def _collect_unattested_line_wraps(line_wraps: dict[str, Any]) -> list[dict[str, Any]]:
    unattested_wraps: list[dict[str, Any]] = []
    seen_wrap_pairs: set[tuple[str, str]] = set()
    for site in line_wraps.get("sites") or []:
        basis = str(site.get("basis") or "")
        if basis not in {"morphological_soft_wrap", "conservative_retain"}:
            continue
        pair = (str(site.get("left") or ""), str(site.get("right") or ""))
        key = (pair[0].casefold(), pair[1].casefold())
        if key not in seen_wrap_pairs:
            seen_wrap_pairs.add(key)
            unattested_wraps.append(
                {
                    "page_number": int(site.get("page_number") or 0),
                    "block_id": site.get("block_id"),
                    "word_joined": f"{pair[0]}{pair[1]}" if site.get("verdict") == "join" else f"{pair[0]}-{pair[1]}",
                    "verdict": site.get("verdict"),
                    "basis": basis,
                }
            )
    return unattested_wraps


def _collect_block_script_and_residue_stats(
    blocks: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, int], int, list[str], list[dict[str, Any]]]:
    suppressed_blocks: list[dict[str, Any]] = []
    script_totals: Counter[str] = Counter()
    diacritic_pages_set: set[int] = set()
    distinct_non_ascii: set[str] = set()
    unclear_contexts: list[dict[str, Any]] = []
    for blk in blocks:
        pnum = int(blk["page_number"])
        ptxt = str(blk.get("plain_text") or "")
        if blk.get("type") in {"scanner_residue", "noise"}:
            snippet = " ".join(ptxt.split())[:90]
            if snippet:
                suppressed_blocks.append(
                    {"page_number": pnum, "block_id": blk["block_id"], "type": blk["type"], "snippet": snippet}
                )
            continue
        for sc, cnt in script_histogram(ptxt).items():
            script_totals[sc] += cnt
        for ch in _NON_ASCII_LETTER_RE.findall(ptxt):
            if ch not in _TYPOGRAPHIC_PUNCT and not ch.isspace():
                distinct_non_ascii.add(ch)
                diacritic_pages_set.add(pnum)
        for sp in blk.get("style_spans") or []:
            if sp.get("style") == "unclear":
                st = max(0, int(sp.get("start") or 0) - 28)
                en = min(len(ptxt), int(sp.get("end") or 0) + 28)
                unclear_contexts.append(
                    {
                        "page_number": pnum,
                        "block_id": blk["block_id"],
                        "unclear_text": sp.get("text", ""),
                        "context": " ".join(ptxt[st:en].split()),
                    }
                )
    return (
        suppressed_blocks,
        dict(script_totals),
        len(diacritic_pages_set),
        sorted(distinct_non_ascii),
        unclear_contexts,
    )


_MISSION_TABLE_CATEGORIES: frozenset[str] = frozenset(
    {
        "table_total_mismatch",
        "table_blind_total_disagreement",
        "table_collapsed_rows",
        "table_suspect_ocr_digit",
        "table_ragged_columns",
    }
)
_MISSION_APPARATUS_CATEGORIES: frozenset[str] = frozenset(
    {
        "footnote_marker_mismatch",
        "unlabelled_footnote",
        "column_reading_order_zigzag",
        "fail_closed_page",
    }
)
_EDITORIAL_HUMAN_LABELS: dict[str, str] = {
    "table_total_mismatch": "statistical table columns whose printed total disagrees with the sum of extracted cells above",
    "table_blind_total_disagreement": "table total rows where the isolated 450-DPI strip check differed from full-page reading",
    "table_collapsed_rows": "tables where multiple printed rows appear jammed into a single extracted row",
    "table_suspect_ocr_digit": "table cells containing possible digit/letter lookalikes (`1`/`I`, `0`/`o`)",
    "table_ragged_columns": "tables where one or more rows have inconsistent column width relative to the header",
    "footnote_marker_mismatch": "pages where a footnote marker and note body could not be paired automatically",
    "footnote_compositor_variant": "attested compositor footnote callout/note variants preserved diplomatically from the scan",
    "unlabelled_footnote": "footnote blocks without an explicit printed marker",
    "orthographic_diacritic_drift": "proper nouns or transliterated terms whose diacritics vary across pages",
    "orthographic_compositor_variant": "attested compositor spelling variants preserved diplomatically from the scan",
    "unclear_ink_span": "faded or blotted `<unclear>` passages awaiting human scan inspection",
    "control_characters_removed": "pages where invisible control characters in the model output were stripped during normalization",
    "column_reading_order_zigzag": "multi-column pages flagged for reading-order verification",
    "suspected_text_omission": "pages where extracted text is significantly shorter than the PDF embedded OCR witness",
    "overlong_heading": "long multi-sentence heading blocks normalized or flagged for structural review",
    "compiled_edition_defect": "compiled artifact integrity warnings caught by post-compile verification",
    "fail_closed_page": "pages unavailable in machine transcription that require direct scan transcription",
}


def _partition_missions_and_sections(
    review_items: list[dict[str, Any]],
    sections: list[dict[str, Any]],
    readiness: dict[str, Any],
    extracted_pages: list[int],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    mission_tables: list[dict[str, Any]] = []
    mission_apparatus: list[dict[str, Any]] = []
    mission_orthography: list[dict[str, Any]] = []
    hotspots_by_page: Counter[int] = Counter()
    for it in review_items:
        pnum = int(it.get("page_number") or 1)
        cat = str(it.get("category") or it.get("code") or "review")
        hotspots_by_page[pnum] += 1
        entry = {
            "page_number": pnum,
            "block_id": it.get("block_id"),
            "severity": it.get("severity", "review"),
            "code": cat,
            "message": str(it.get("message") or ""),
        }
        if cat in _MISSION_TABLE_CATEGORIES:
            mission_tables.append(entry)
        elif cat in _MISSION_APPARATUS_CATEGORIES:
            mission_apparatus.append(entry)
        else:
            mission_orthography.append(entry)

    verified_pages_set = {
        int(p) for p in (readiness.get("human_verified_pages") or readiness.get("verified_pages") or [])
    }
    extracted_pages_set = set(extracted_pages)
    section_rows: list[dict[str, Any]] = []
    for sec in sections:
        sp, ep = int(sec["start_page"]), int(sec["end_page"])
        sec_pnums = sec.get("page_numbers")
        sec_leaves = (
            [int(p) for p in sec_pnums if int(p) in extracted_pages_set]
            if sec_pnums is not None
            else [p for p in range(sp, ep + 1) if p in extracted_pages_set]
        )
        section_rows.append(
            {
                "section_id": sec["section_id"],
                "title": sec["title"],
                "start_page": sp,
                "end_page": ep,
                "leaf_count": len(sec_leaves),
                "hotspots": sum(hotspots_by_page[p] for p in sec_leaves),
                "verified_leaves": sum(1 for p in sec_leaves if p in verified_pages_set),
            }
        )
    return mission_tables, mission_apparatus, mission_orthography, section_rows


def _collect_verification_context(
    *,
    book: BookConfig,
    envelope: dict[str, Any],
    ast_doc: dict[str, Any],
    rubric_report: dict[str, Any],
    run_dir: Path,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    pages = envelope.get("pages") or []
    blocks = envelope.get("blocks") or []
    sections = ast_doc.get("sections") or []
    q_sum = ast_doc.get("quality_summary") or {}
    readiness = q_sum.get("readiness") or {}
    review_items = q_sum.get("review_items") or []
    corr_report = q_sum.get("corrections") or {}

    run_summary = _load_optional_json(run_dir / "run_summary.json") or {}
    cost_stats = _load_cost_telemetry(run_dir, run_summary)
    line_wraps = _load_optional_json(run_dir / "ir" / "line_wraps.json") or {}
    witness_diffs: list[dict[str, Any]] = list(
        (_load_optional_json(run_dir / "evidence" / "witness_numeric_diffs.json") or {}).get("findings") or []
    )
    adjudications: list[dict[str, Any]] = list(
        (_load_optional_json(run_dir / "evidence" / "pro_table_adjudications.json") or {}).get("adjudications") or []
    )
    blind_strips: list[dict[str, Any]] = list(
        (_load_optional_json(run_dir / "evidence" / "blind_totals_strips.json") or {}).get("findings") or []
    )

    extracted_pages = [int(p["page_number"]) for p in pages if p.get("status") == "extracted"]
    blank_pages = [int(p["page_number"]) for p in pages if p.get("status") == "blank_preflight"]
    failed_pages = [int(p["page_number"]) for p in pages if p.get("status") == "fail_closed"]
    rotated_pages = sorted(
        set(run_summary.get("rotated_sideways_pages") or [])
        | {int(p["page_number"]) for p in pages if str(p.get("page_orientation") or "upright") not in {"upright", ""}}
    )

    model_page_counts: Counter[str] = Counter()
    rescued_pages: list[dict[str, Any]] = []
    for p in pages:
        if p.get("status") != "extracted":
            continue
        prov = p.get("provenance") or {}
        model = str(
            prov.get("model")
            or ("imported:" + str(prov.get("imported_from")) if prov.get("imported_from") else "unknown")
        )
        model_page_counts[model] += 1
        stage = str(prov.get("stage") or "")
        if stage and stage not in {"page_extract", "page_extract_batch"}:
            rescued_pages.append({"page_number": int(p["page_number"]), "stage": stage, "model": model})

    rejoined_paragraphs, split_footnotes, multipage_tables, total_footnotes = _collect_ast_stitch_metrics(sections)
    total_pdf_pages = int(envelope.get("page_count") or len(pages) or 1)
    unattested_wraps = _collect_unattested_line_wraps(line_wraps)
    (
        suppressed_blocks,
        script_totals,
        diacritic_page_count,
        distinct_non_ascii,
        unclear_contexts,
    ) = _collect_block_script_and_residue_stats(blocks)
    mission_tables, mission_apparatus, mission_orthography, section_rows = _partition_missions_and_sections(
        review_items, sections, readiness, extracted_pages
    )

    briefing_payload = {
        "book_id": book.book_id,
        "title": book.title,
        "edition_tier": ast_doc.get("edition_tier"),
        "rubric_score": rubric_report.get("total_score"),
        "archive_url": f"https://archive.org/details/{book.archive_id}" if book.archive_id else "",
        "missions": {
            "tables_and_numbers": {
                "title": "Mission 1 — Statistical Ledgers & Numerical Checks",
                "item_count": len(mission_tables) + len(witness_diffs),
                "validator_items": mission_tables[:40],
                "sideways_pages": rotated_pages,
                "witness_numeric_near_misses": witness_diffs[:25],
            },
            "apparatus_and_stitches": {
                "title": "Mission 2 — Footnotes, Cross-Page Stitches & Reading Order",
                "item_count": len(mission_apparatus) + len(split_footnotes),
                "validator_items": mission_apparatus[:40],
                "split_footnotes": [
                    {"from_page": a, "to_page": b, "symbol": sym} for a, b, sym in split_footnotes[:25]
                ],
            },
            "orthography_and_ink": {
                "title": "Mission 3 — Faded Ink (<unclear>), Diacritics & Hyphenation",
                "item_count": len(mission_orthography) + len(unclear_contexts) + len(unattested_wraps[:20]),
                "validator_items": mission_orthography[:40],
                "unclear_spans": unclear_contexts[:30],
                "unattested_line_wraps": unattested_wraps[:25],
                "distinct_non_ascii_glyphs": distinct_non_ascii,
            },
            "chapter_signoff": {
                "title": "Mission 4 — Chapter-by-Chapter Fresh-Eyes Sign-Off",
                "sections": section_rows,
            },
        },
    }

    reader_statement = describe_reader(pages, book.resolved_extraction_settings(paths=paths))
    return {
        "reader_statement": reader_statement,
        "book": book,
        "envelope": envelope,
        "ast_doc": ast_doc,
        "rubric": rubric_report,
        "run_dir": run_dir,
        "total_pdf_pages": total_pdf_pages,
        "extracted_pages": extracted_pages,
        "blank_pages": blank_pages,
        "failed_pages": failed_pages,
        "rotated_pages": rotated_pages,
        "model_page_counts": dict(model_page_counts),
        "rescued_pages": rescued_pages,
        "adjudications": adjudications,
        "blind_strips": blind_strips,
        "witness_diffs": witness_diffs,
        **cost_stats,
        "rejoined_paragraphs": rejoined_paragraphs,
        "split_footnotes": split_footnotes,
        "multipage_tables": multipage_tables,
        "total_footnotes": total_footnotes,
        "wrap_site_count": int(line_wraps.get("site_count") or 0),
        "unattested_wraps": unattested_wraps,
        "suppressed_blocks": suppressed_blocks,
        "script_totals": script_totals,
        "diacritic_page_count": diacritic_page_count,
        "distinct_non_ascii": distinct_non_ascii,
        "unclear_contexts": unclear_contexts,
        "corr_report": corr_report,
        "readiness": readiness,
        "review_items": review_items,
        "mission_tables": mission_tables,
        "mission_apparatus": mission_apparatus,
        "mission_orthography": mission_orthography,
        "section_rows": section_rows,
        "briefing_payload": briefing_payload,
    }


def _format_page_list(nums: list[int], limit: int = 24) -> str:
    if not nums:
        return "none"
    head = ", ".join(str(p) for p in nums[:limit])
    if len(nums) > limit:
        return f"{head} (+{len(nums) - limit} more)"
    return head


def _render_editorial_note_md(ctx: dict[str, Any]) -> str:
    book: BookConfig = ctx["book"]
    envelope = ctx["envelope"]
    ast_doc = ctx["ast_doc"]
    rubric = ctx["rubric"]
    sha = envelope.get("source_pdf_sha256") or book.source_pdf_sha256 or "not recorded"
    src_name = Path(book.source_pdf).name if book.source_pdf else "archival scan PDF"
    models_desc = (
        ", ".join(f"`{m}` ({cnt} pp.)" for m, cnt in sorted(ctx["model_page_counts"].items())) or "recorded in BlockIR"
    )

    by_cat = Counter(str(it.get("category") or it.get("code") or "review") for it in ctx["review_items"])
    human_labels = _EDITORIAL_HUMAN_LABELS

    applied_corr = int(ctx["corr_report"].get("applied", ctx["corr_report"].get("applied_count", 0)))
    human_ver_cnt = int(ctx["readiness"].get("human_verified_page_count", 0))
    scan_aud_cnt = int(ctx["readiness"].get("reread_page_count", 0))
    proofing_summary = f"{applied_corr} replayed correction(s). " + str(
        ctx["readiness"].get("provenance_statement")
        or f"{scan_aud_cnt} of {len(ctx['extracted_pages'])} pages re-read; {human_ver_cnt} verified by a person."
    )
    md_out = [
        f"# A Note On This Edition — *{book.title}*",
        "",
        "This digital edition was produced by transcribing a scanned copy of the original printed book. "
        "This note records where the scan came from, what we normalized from the printed page, and what we know "
        "still awaits human eyes, so that you can judge the text for yourself and consult the original scan where it matters.",
        "",
        "## 1. The Copy We Worked From",
        "",
        f"- **Title**: *{book.title}*" + (f" ({book.publication_year})" if book.publication_year else ""),
        f"- **Author(s)**: {', '.join(book.authors) or 'Unknown'}",
    ]
    if book.imprint:
        md_out.append(f"- **Imprint**: {book.imprint}")
    if book.archive_id:
        md_out.append(
            f"- **Internet Archive Scan**: [`{book.archive_id}`](https://archive.org/details/{book.archive_id})"
        )
    md_out.extend(
        [
            f"- **Source File**: `{src_name}`",
            f"- **Source SHA-256**: `{sha}`",
            f"- **Leaf Accounting**: {ctx['total_pdf_pages']} PDF leaves — "
            f"**{len(ctx['extracted_pages'])}** content leaves transcribed, "
            f"**{len(ctx['blank_pages'])}** blank/tissue leaves (`{_format_page_list(ctx['blank_pages'], 16)}`), "
            f"**{len(ctx['failed_pages'])}** failed leaves.",
            f"- **Edition Status**: `{ast_doc.get('edition_tier')}` (**{rubric.get('total_score')} / 100** Rubric Score)",
            "",
            "## 2. Editorial Policy: Presentation vs. Historical Text",
            "",
            "- **Modernized (Presentation Only)**: Running heads and institutional library stamps "
            f"({len(ctx['suppressed_blocks'])} flyleaf/stamp block(s)) are excluded from reading prose; "
            f"**{ctx['rejoined_paragraphs']}** paragraphs running across page breaks were rejoined (preserving `[p. N]` folio markers); "
            f"**{len(ctx['split_footnotes'])}** cross-page split footnotes and **{len(ctx['multipage_tables'])}** multi-page tables were stitched; "
            f"and **{ctx['wrap_site_count']}** end-of-line hyphens were resolved against intra-book attestation.",
            "- **Preserved Verbatim**: Period spellings, nineteenth-century romanization and diacritics "
            f"({len(ctx['distinct_non_ascii'])} distinct non-ASCII characters across {ctx['diacritic_page_count']} leaves), "
            "and printed statistical figures (`Rs. a. p.`, `£ s. d.`, lakhs/crores). We never alter printed totals to force column arithmetic.",
            *_reading_layer_lines(ctx.get("reading_layer") or {}),
            "",
            "## 3. Transcription Provenance & Remaining Open Checks",
            "",
            f"- **Models**: {models_desc}.",
            f"- **Reader**: {ctx['reader_statement']}",
            f"- **Human Proofing**: {proofing_summary}",
            "",
        ]
    )

    if not by_cat:
        md_out.append("- **Automated Validator Findings**: `0` open structural, arithmetic, or orthographic warnings.")
    else:
        md_out.append(
            "Rather than pretend machine transcription is infallible, here is what our validators still flag:"
        )
        md_out.append("")
        for cat, cnt in by_cat.most_common():
            affected_pages = sorted(
                {
                    int(it.get("page_number") or 1)
                    for it in ctx["review_items"]
                    if (it.get("category") or it.get("code")) == cat
                }
            )
            desc = human_labels.get(cat, cat.replace("_", " "))
            md_out.append(
                f"- **{cnt} finding(s) across {len(affected_pages)} leaf(s)** (pp. {_format_page_list(affected_pages, 10)}): {desc}."
            )

    md_out.extend(
        [
            "",
            "If you spot an error, the scan identified above is the final authority. We would rather be corrected than merely trusted.",
            "",
        ]
    )
    return "\n".join(md_out)


def _render_operator_edition_report_md(ctx: dict[str, Any]) -> str:
    book: BookConfig = ctx["book"]
    rubric = ctx["rubric"]
    pillars = rubric.get("pillars") or {}
    ast_doc = ctx["ast_doc"]

    lines = [
        f"# Edition Verification & Run Audit — *{book.title}*",
        "",
        f"- **Book ID**: `{book.book_id}` | **Run ID**: `{ast_doc.get('run_id')}` | **Collection**: `{ast_doc.get('collection')}`",
        f"- **Edition Tier**: **`{ast_doc.get('edition_tier')}`** | **Rubric Score**: **`{rubric.get('total_score')} / 100`** (`{rubric.get('recommended_gate')}`)",
        f"- **Reader**: {ctx['reader_statement']}",
        f"- **Pages**: `{len(ctx['extracted_pages'])}` extracted, `{len(ctx['blank_pages'])}` blank/tissue, `{len(ctx['failed_pages'])}` failed (of `{ctx['total_pdf_pages']}` PDF leaves)",
        f"- **Tracked API Spend**: **`${ctx['total_spent_usd']:.4f}`** "
        + (
            f"(`{ctx['cache_hit_ratio'] * 100.0:.1f}%` cached input tokens: `{ctx['total_cached_tok']:,}` / `{ctx['total_in_tok']:,}` in, `{ctx['total_out_tok']:,}` out, `{ctx['total_thought_tok']:,}` thoughts)"
            if ctx["total_in_tok"] > 0
            else "(legacy/offline run)"
        ),
        "",
        "---",
        "",
        "## 1. Quantitative Rubric Breakdown & Highest-Leverage Actions",
        "",
        "| Pillar | Score | Deductions |",
        "| :--- | ---: | :--- |",
    ]
    for key, label in [
        ("structural_completeness", "1. Structural & Page Completeness"),
        ("apparatus_fidelity", "2. Scholarly Apparatus & Continuation"),
        ("tabular_accuracy", "3. Tabular & Numerical Accuracy"),
        ("orthographic_fidelity", "4. Orthographic, Script & Diacritics"),
    ]:
        default_pillar: dict[str, Any] = {"score": 0, "max": 25, "deductions": []}
        p: dict[str, Any] = pillars.get(key) or default_pillar
        deds = "; ".join(p.get("deductions") or []) or "Clean (0 deductions)"
        lines.append(f"| **{label}** | **{p['score']} / {p['max']}** | {deds} |")

    lines.extend(["", "### Recommended Operator Next Actions"])
    for act in rubric.get("next_actions") or ["No blocking actions."]:
        lines.append(f"- {act}")

    # Section 2: Spend & Model Routing Telemetry
    lines.extend(["", "---", "", "## 2. Spend, Stage & Model Telemetry", ""])
    if ctx["spend_by_stage"]:
        lines.extend(["| Pipeline Stage | API Calls | Spend (USD) |", "| :--- | ---: | ---: |"])
        for st, usd in sorted(ctx["spend_by_stage"].items(), key=lambda x: -x[1]):
            lines.append(f"| `{st}` | {ctx['calls_by_stage'].get(st, 0)} | `${usd:.4f}` |")
        lines.append("")
    if ctx["model_page_counts"]:
        lines.append(
            "- **Final Page Provenance by Model**: "
            + ", ".join(f"`{m}`: {c} pp." for m, c in sorted(ctx["model_page_counts"].items()))
        )

    # Section 3: High-Attention Pages (Rotations, Rescues, Surgical Adjudications, Witness Diffs)
    lines.extend(["", "---", "", "## 3. High-Attention Verification Signals", ""])
    lines.append(f"- **Sideways Broadside Leaves Auto-Rotated**: `{_format_page_list(ctx['rotated_pages'])}`")
    if ctx["adjudications"]:
        lines.append("- **Surgical Table Adjudications (`gemini-4-neon` / complex rescue)**:")
        for adj in ctx["adjudications"]:
            lines.append(
                f"  - Leaf `{adj.get('page_number')}` (`{adj.get('model', 'complex')}`): "
                f"accepted=`{adj.get('accepted')}`, mismatches `{adj.get('mismatches_before')}` -> `{adj.get('mismatches_after')}`"
                + (f" ({adj.get('reason')})" if adj.get("reason") else "")
            )
    if ctx["rescued_pages"]:
        lines.append("- **Retried / Fallback-Rescued Pages (worth a quick scan glance)**:")
        for rp in ctx["rescued_pages"][:25]:
            lines.append(f"  - Leaf `{rp['page_number']}` via `{rp['stage']}` (`{rp['model']}`)")
    if ctx["blind_strips"]:
        lines.append(f"- **450-DPI Blind Totals Strip Disagreements (`{len(ctx['blind_strips'])}`)**:")
        for bs in ctx["blind_strips"][:15]:
            lines.append(
                f"  - Leaf `{bs['page_number']}` `{bs['block_id']}`: full-page `{bs['full_page_total_cells']}` vs blind-strip `{bs['blind_strip_total_cells']}`"
            )
    if ctx["witness_diffs"]:
        lines.append(
            f"- **Secondary OCR Witness 1-Digit Numeric Near-Misses (`{len(ctx['witness_diffs'])}` — catches smudged dates/figures in prose)**:"
        )
        for wd in ctx["witness_diffs"][:20]:
            lines.append(
                f"  - Leaf `{wd['page_number']}` `{wd['block_id']}`: VLM read `{wd['extracted_number']}` vs PDF OCR witness `{wd['witness_candidates']}`"
            )

    # Section 4: Cross-Page Stitches, Suppressed Flyleaves & Unattested Hyphens
    lines.extend(["", "---", "", "## 4. Structural Stitches, Flyleaf Filtering & Line-Wrap Audit", ""])
    lines.append(
        f"- **Cross-Page Assembly**: `{ctx['rejoined_paragraphs']}` prose joins, "
        f"`{len(ctx['split_footnotes'])}` split footnotes stitched, "
        f"`{len(ctx['multipage_tables'])}` multi-page tables unified, `{ctx['total_footnotes']}` total footnotes."
    )
    if ctx["split_footnotes"]:
        fn_pairs = ", ".join(f"p.{a}->p.{b} (`{sym or 'cont.'}`)" for a, b, sym in ctx["split_footnotes"][:15])
        lines.append(f"  - Stitched cross-page footnotes: {fn_pairs}")
    if ctx["suppressed_blocks"]:
        lines.append(
            f"- **Suppressed Non-Authorial / Scanner Residue Blocks (`{len(ctx['suppressed_blocks'])}` — verify no epigraph/dedication was caught)**:"
        )
        for sb in ctx["suppressed_blocks"][:12]:
            lines.append(f'  - Leaf `{sb["page_number"]}` `{sb["block_id"]}` (`{sb["type"]}`): *"{sb["snippet"]}"*')
    if ctx["unattested_wraps"]:
        sample_wraps = ", ".join(f"`{w['word_joined']}` (p.{w['page_number']})" for w in ctx["unattested_wraps"][:18])
        lines.append(
            f"- **Unattested Line-Wrap Hyphenation Decisions (`{len(ctx['unattested_wraps'])}` unique words out of `{ctx['wrap_site_count']}` total wraps)**: {sample_wraps}"
        )

    # Section 5: Script, Diacritics & Corrections
    lines.extend(["", "---", "", "## 5. Scripts, Diacritics & Human Corrections", ""])
    sc_summary = ", ".join(f"`{k}`: {v:,} chars" for k, v in sorted(ctx["script_totals"].items(), key=lambda x: -x[1]))
    lines.append(f"- **Detected Scripts**: {sc_summary or 'none'}")
    if ctx["distinct_non_ascii"]:
        lines.append(
            f"- **Distinct Non-ASCII Glyphs (`{len(ctx['distinct_non_ascii'])}` across `{ctx['diacritic_page_count']}` leaves)**: "
            + " ".join(ctx["distinct_non_ascii"][:60])
        )
    applied_corr = int(ctx["corr_report"].get("applied", ctx["corr_report"].get("applied_count", 0)))
    unmatched = ctx["corr_report"].get("unmatched_ids") or []
    unmatched_cnt = int(ctx["corr_report"].get("unmatched", len(unmatched)))
    lines.append(
        f"- **Corrections Replayed**: `{applied_corr}` applied, "
        f"`{unmatched_cnt}` orphaned/unmatched" + (f" (`{unmatched}`)" if unmatched else "")
    )
    lines.append("")
    return "\n".join(lines)


def _render_proofing_briefing_md(ctx: dict[str, Any]) -> str:
    book: BookConfig = ctx["book"]
    rubric = ctx["rubric"]
    lines = [
        f"# Community Proofreader's Field Guide — *{book.title}*",
        "",
        "Welcome! You do **not** need to read all "
        f"{len(ctx['extracted_pages'])} leaves from start to finish to make a lasting scholarly contribution. "
        "Automated validators and cross-witness checks have narrowed the highest-value places needing human eyes "
        "into **four focused missions** below.",
        "",
        f"- **Current Edition Score**: **{rubric.get('total_score')} / 100** (`{ctx['ast_doc'].get('edition_tier')}`)",
        f"- **Human Leaf Sign-Off Progress**: **{ctx['readiness'].get('human_verified_page_count', 0)} / {len(ctx['extracted_pages'])}** leaves verified",
    ]
    if book.archive_id:
        lines.append(
            f"- **Original Camera Scans**: [Internet Archive (`{book.archive_id}`)](https://archive.org/details/{book.archive_id})"
        )

    # Mission 1
    lines.extend(["", "---", "", "## Mission 1 — Statistical Ledgers & Numerical Checks", ""])
    if not ctx["mission_tables"] and not ctx["witness_diffs"] and not ctx["rotated_pages"]:
        lines.append("All statistical tables and numerical witnesses currently reconcile cleanly!")
    else:
        if ctx["rotated_pages"]:
            lines.append(
                f"- **Sideways Broadside Tables to Eyeball**: PDF leaf(s) `{_format_page_list(ctx['rotated_pages'])}` were printed rotated 90° and auto-oriented."
            )
        for it in ctx["mission_tables"][:30]:
            loc = f"Leaf **{it['page_number']}**" + (f" (`{it['block_id']}`)" if it.get("block_id") else "")
            lines.append(f"- [ ] {loc}: {it['message']}")
        for wd in ctx["witness_diffs"][:15]:
            lines.append(
                f"- [ ] Leaf **{wd['page_number']}** (`{wd['block_id']}`): Verify number `{wd['extracted_number']}` against scan (embedded OCR read `{wd['witness_candidates']}`)."
            )

    # Mission 2
    lines.extend(["", "---", "", "## Mission 2 — Footnotes, Cross-Page Stitches & Structure", ""])
    if not ctx["mission_apparatus"] and not ctx["split_footnotes"]:
        lines.append("All footnote callouts and cross-page continuations linked cleanly!")
    else:
        for it in ctx["mission_apparatus"][:25]:
            loc = f"Leaf **{it['page_number']}**" + (f" (`{it['block_id']}`)" if it.get("block_id") else "")
            lines.append(f"- [ ] {loc}: {it['message']}")
        for a, b, sym in ctx["split_footnotes"][:15]:
            lines.append(
                f"- [ ] Leaves **{a} -> {b}**: Confirm cross-page footnote `{sym or '(continued)'}` joins smoothly across the page turn."
            )

    # Mission 3
    lines.extend(["", "---", "", "## Mission 3 — Faded Ink (`<unclear>`), Diacritics & Hyphenation", ""])
    if not ctx["mission_orthography"] and not ctx["unclear_contexts"] and not ctx["unattested_wraps"]:
        lines.append("Zero `<unclear>` ink spans or diacritic drift warnings flagged!")
    else:
        for it in ctx["mission_orthography"][:25]:
            lines.append(f"- [ ] Leaf **{it['page_number']}**: {it['message']}")
        for uc in ctx["unclear_contexts"][:20]:
            lines.append(
                f'- [ ] Leaf **{uc["page_number"]}** (`{uc["block_id"]}`): Faded ink `<unclear>{uc["unclear_text"]}</unclear>` in *"…{uc["context"]}…"*'
            )
        if ctx["unattested_wraps"]:
            wraps_s = ", ".join(f"`{w['word_joined']}` (leaf {w['page_number']})" for w in ctx["unattested_wraps"][:15])
            lines.append(f"- [ ] **Compound Hyphen Spot-Check**: Verify whether the author hyphenates {wraps_s}.")

    # Mission 4
    lines.extend(
        [
            "",
            "---",
            "",
            "## Mission 4 — Adopt a Chapter for Fresh-Eyes Sign-Off",
            "",
            'Pick any short section below in the Proofing Studio, compare against the scan, and click **"Page Matches Scan"**:',
            "",
            "| Section | PDF Leaves | Leaves | Open Hotspots | Verified |",
            "| :--- | :---: | ---: | ---: | ---: |",
        ]
    )
    for sr in ctx["section_rows"]:
        lines.append(
            f"| {sr['title'][:58]} | `{sr['start_page']}–{sr['end_page']}` | {sr['leaf_count']} | "
            f"{sr['hotspots']} | {sr['verified_leaves']} / {sr['leaf_count']} |"
        )
    lines.append("")
    return "\n".join(lines)

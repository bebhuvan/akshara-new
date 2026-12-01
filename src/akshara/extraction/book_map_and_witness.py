"""Book-map orthography/glossary sampler and automatic backup-witness leaf swapper."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.core.cost import CostCeilingExceeded, CostLedger, release_error_or_record
from akshara.core.run_log import RunLogger
from akshara.core.schema import load_prompt
from akshara.extraction.normalize import normalize_wire_page
from akshara.extraction.page_requests import build_page_request as _build_page_request
from akshara.extraction.wire_vetoes import _veto_corrupted_wire_page
from akshara.providers import GeminiProvider, ProviderRequest, ProviderSuccess
from akshara.source.archive_originals import fetch_backup_witness_leaf_png


_UNCLEAR_SPAN_RE = re.compile(r"<unclear>", re.IGNORECASE)


def _count_page_unclear_spans(blocks: list[dict[str, Any]]) -> int:
    total = 0
    for blk in blocks:
        cells = blk.get("cells")
        if cells:
            for cell in cells:
                total += len(_UNCLEAR_SPAN_RE.findall(str(cell.get("text") or cell.get("tagged_text") or "")))
        else:
            total += len(_UNCLEAR_SPAN_RE.findall(str(blk.get("tagged_text") or blk.get("text") or "")))
    return total


def _backup_page_matches_primary(
    p_rec: dict[str, Any],
    cur_blocks: list[dict[str, Any]],
    new_rec: dict[str, Any],
    new_blocks: list[dict[str, Any]],
) -> bool:
    """Verify backup witness page matches primary `printed_folio` (if known) and legible vocabulary."""
    f1 = re.sub(r"\s+", "", str(p_rec.get("printed_folio") or "").casefold())
    f2 = re.sub(r"\s+", "", str(new_rec.get("printed_folio") or "").casefold())
    if f1 and f2 and f1 != f2:
        return False

    def _vocab(blks: list[dict[str, Any]]) -> set[str]:
        parts: list[str] = []
        for b in blks:
            if b.get("type") in {"running_header", "folio", "scanner_residue", "noise"}:
                continue
            txt = str(b.get("plain_text") or b.get("tagged_text") or b.get("text") or "")
            txt = re.sub(r"<unclear>.*?</unclear>", " ", txt, flags=re.IGNORECASE | re.DOTALL)
            parts.append(txt)
        return {w.casefold() for w in re.findall(r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF]{4,}", " ".join(parts))}

    cur_v = _vocab(cur_blocks)
    if len(cur_v) >= 8:
        new_v = _vocab(new_blocks)
        if not new_v or (len(cur_v & new_v) / float(len(cur_v))) < 0.20:
            return False
    elif not (f1 and f2):
        # Numeric/tabular pages with sparse prose and missing printed folios: verify numeric token overlap
        def _nums(blks: list[dict[str, Any]]) -> set[str]:
            vals: set[str] = set()
            for b in blks:
                if b.get("type") in {"running_header", "folio", "scanner_residue", "noise"}:
                    continue
                txt = str(b.get("plain_text") or b.get("tagged_text") or "")
                vals.update(re.findall(r"\b\d[\d,]{2,}\b", txt))
            return vals

        cur_n = _nums(cur_blocks)
        if len(cur_n) >= 4:
            new_n = _nums(new_blocks)
            if not new_n or (len(cur_n & new_n) / float(len(cur_n))) < 0.20:
                return False
    return True


def _run_backup_witness_unclear_swaps(
    *,
    book: BookConfig,
    primary_provider: Any,
    backup_dir: Path,
    preflights: dict[int, Any],
    total_pdf_pages: int,
    settings: dict[str, Any],
    system_prompt: str,
    extract_prompt: str,
    raw_dir: Path,
    ledger: CostLedger,
    page_records: dict[int, dict[str, Any]],
    blocks_by_page: dict[int, list[dict[str, Any]]],
    threshold: int = 3,
    declared_scripts: frozenset[str] = frozenset(),
    backup_fetch_override: Callable[[str, int, Path], dict[str, Any]] | None = None,
    logger: RunLogger | None = None,
) -> list[dict[str, Any]]:
    """Swap in a backup Archive.org witness leaf via HTTP Range whenever a page hits `>= threshold` `<unclear>` spans."""
    results: list[dict[str, Any]] = []
    backup_dir.mkdir(parents=True, exist_ok=True)
    for pnum in sorted(page_records):
        p_rec = page_records[pnum]
        if p_rec.get("status") != "extracted":
            continue
        if (p_rec.get("provenance") or {}).get("backup_witness_archive_id"):
            continue
        cur_blocks = blocks_by_page.get(pnum, [])
        cur_unclear = _count_page_unclear_spans(cur_blocks)
        if cur_unclear < threshold:
            continue
        pf = preflights.get(pnum)
        for backup_id in book.backup_archive_ids:
            out_png = backup_dir / f"page_{pnum:04d}_{backup_id}.png"
            try:
                if backup_fetch_override is not None:
                    fetch_info = backup_fetch_override(backup_id, pnum, out_png)
                else:
                    fetch_info = fetch_backup_witness_leaf_png(
                        backup_id,
                        pnum,
                        out_png,
                        expected_page_count=total_pdf_pages,
                        printed_folio=p_rec.get("printed_folio"),
                    )
            except Exception as exc:
                results.append(
                    {"page_number": pnum, "backup_archive_id": backup_id, "swapped": False, "error": str(exc)}
                )
                continue
            if not out_png.is_file():
                continue
            try:
                reserved = ledger.slot()
            except CostCeilingExceeded:
                return results
            with reserved:
                req = _build_page_request(
                    png_path=out_png,
                    page_number=pnum,
                    total_pages=total_pdf_pages,
                    settings=settings,
                    system_prompt=system_prompt,
                    extract_prompt=extract_prompt,
                    cache_name=None,
                    book_glossary_hint=f"Alternate archival witness ({backup_id}) for damaged primary leaf {pnum}.",
                )
                res = primary_provider.generate(req)
                if not isinstance(res, ProviderSuccess):
                    release_error_or_record(
                        ledger, reserved, "backup_witness_swap", primary_provider, res, page_number=pnum
                    )
                    results.append(
                        {"page_number": pnum, "backup_archive_id": backup_id, "swapped": False, "error": res.message}
                    )
                    continue
                prov = dict(res.provenance or {})
                ledger.release_and_record(
                    reserved,
                    stage="backup_witness_swap",
                    provider=prov.get("provider", getattr(primary_provider, "name", "gemini")),
                    model=prov.get("model", getattr(primary_provider, "model", "unknown")),
                    cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                    page_number=pnum,
                    input_tokens=int(prov.get("input_tokens") or 0),
                    cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
                    output_tokens=int(prov.get("output_tokens") or 0),
                    thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
                )
            if (
                pf is not None
                and _veto_corrupted_wire_page(res.data, pf, declared_scripts=declared_scripts) is not None
            ):
                results.append(
                    {"page_number": pnum, "backup_archive_id": backup_id, "swapped": False, "error": "vetoed"}
                )
                continue
            new_rec, new_blocks = normalize_wire_page(
                res.data,
                page_number=pnum,
                page_count=total_pdf_pages,
                source_page_sha256=getattr(pf, "source_page_sha256", p_rec.get("source_page_sha256", "")),
                provenance={
                    **prov,
                    "backup_witness_archive_id": backup_id,
                    "backup_witness_leaf": fetch_info.get("leaf"),
                    "unclear_spans_before_swap": cur_unclear,
                },
            )
            if not _backup_page_matches_primary(p_rec, cur_blocks, new_rec, new_blocks):
                results.append(
                    {
                        "page_number": pnum,
                        "backup_archive_id": backup_id,
                        "swapped": False,
                        "error": "page_alignment_mismatch",
                    }
                )
                continue
            new_unclear = _count_page_unclear_spans(new_blocks)
            if new_unclear < cur_unclear:
                atomic_write_json(
                    raw_dir / f"page_{pnum:04d}.json", {"wire": res.data, "provenance": new_rec["provenance"]}
                )
                page_records[pnum] = new_rec
                blocks_by_page[pnum] = new_blocks
                if logger is not None:
                    logger.info(
                        "Stage 2.3 BackupSwap",
                        f"leaf {pnum} swapped to {backup_id} (<unclear> {cur_unclear} -> {new_unclear})",
                        page_number=pnum,
                        backup_archive_id=backup_id,
                    )
                results.append(
                    {
                        "page_number": pnum,
                        "backup_archive_id": backup_id,
                        "swapped": True,
                        "unclear_before": cur_unclear,
                        "unclear_after": new_unclear,
                        "leaf": fetch_info.get("leaf"),
                    }
                )
                break
            results.append(
                {
                    "page_number": pnum,
                    "backup_archive_id": backup_id,
                    "swapped": False,
                    "unclear_before": cur_unclear,
                    "unclear_after": new_unclear,
                }
            )
    return results


def _run_or_load_book_map(
    *,
    provider: GeminiProvider,
    pdf_path: Path,
    run_root: Path,
    ledger: CostLedger,
) -> dict[str, Any] | None:
    map_path = run_root / "evidence" / "book_map.json"
    if map_path.is_file():
        saved = json.loads(map_path.read_text(encoding="utf-8"))
        return saved.get("book_map") if isinstance(saved, dict) and "book_map" in saved else saved

    try:
        reserved = ledger.slot(0.05)
    except CostCeilingExceeded:
        return None
    with reserved:
        req = ProviderRequest(
            prompt=load_prompt("book_map"),
            schema_name="book_map",
            settings={
                "thinking_level": "low",
                "pdf_media_resolution": "MEDIA_RESOLUTION_MEDIUM",
                "max_output_tokens": 8192,
            },
        )
        res = provider.generate_from_pdf_file(pdf_path, req)
        if isinstance(res, ProviderSuccess):
            prov = res.provenance
            ledger.release_and_record(
                reserved,
                stage="book_map",
                provider=prov.get("provider", provider.name),
                model=prov.get("model", provider.model),
                cost_usd=float(prov.get("cost_estimate_usd") or 0.0),
                input_tokens=int(prov.get("input_tokens") or 0),
                output_tokens=int(prov.get("output_tokens") or 0),
                thoughts_tokens=int(prov.get("thoughts_tokens") or 0),
            )
            atomic_write_json(map_path, {"book_map": res.data, "provenance": prov})
            suggested_path = run_root / "ir" / "chapter_map.suggested.json"
            atomic_write_json(suggested_path, {"sections": res.data.get("sections", [])})
            return res.data

        release_error_or_record(ledger, reserved, "book_map", provider, res)
    return None


def _format_book_map_hint(book_map_data: dict[str, Any] | None) -> str:
    if not book_map_data:
        return ""
    parts: list[str] = []
    rom = book_map_data.get("romanization_convention")
    if rom:
        parts.append(f"Book romanization convention: {rom}.")
    nouns = [str(n) for n in (book_map_data.get("recurring_proper_nouns") or [])[:25] if n]
    if nouns:
        parts.append("Canonical proper nouns in volume: " + ", ".join(nouns) + ".")
    return " ".join(parts)

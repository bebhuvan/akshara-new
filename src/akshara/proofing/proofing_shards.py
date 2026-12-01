"""Headless proofing shard exporter (`export_proofing_shards`), local `D37` sign-off
(`signoff_page_local`), and `akshara_proofing` `/api/export` intake (`intake_proofing_export`).

Implements Stage 4b (`DECISIONS.md` D43 & `akshara_proofing` Decisions #9/#20/#21):
- Exports self-contained lossless per-page shards + book manifest directly from
  `prepare_post_correction_blocks` with 0-based `${pnum - 1}` Internet Archive IIIF URLs,
  zero `/home/` path leaks, and strict `D37` separation (`machine_reread` stays `machine`).
- Provides local `akshara signoff-page` and remote `akshara intake-proofs` workflows.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import quote

from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig, CollectionConfig
from akshara.core.hashes import sha256_file
from akshara.core.paths import RepoPaths
from akshara.proofing.human_pages import (
    _EXCLUDED_NOISE_TYPES,
    DIACRITIC_CHAR_RE,
    SECRET_PATH_RE,
    WORD_TOKEN_RE,
    blocks_to_dp_text,
    dp_text_to_blocks,
    parse_dp_metadata_header,
    save_human_page,
)


def _sanitize_no_local_paths(value: Any) -> Any:
    if isinstance(value, str):
        return SECRET_PATH_RE.sub("<redacted-local-path>", value)
    if isinstance(value, list):
        return [_sanitize_no_local_paths(v) for v in value]
    if isinstance(value, dict):
        return {k: _sanitize_no_local_paths(v) for k, v in value.items()}
    return value


def _build_style_sheet(title: str, year: Any, diacritic_chars: list[dict[str, Any]], edition_tier: str) -> str:
    specials = ", ".join(c["char"] for c in diacritic_chars[:12]) or "period English spelling"
    return (
        f"Style Sheet — {title} ({year or 'n.d.'})\n"
        f"1. Follow the one Akshara rule: type exact printed spellings (e.g. connexion, Mahomedan, shew, ryotwar).\n"
        f"2. Observed non-ASCII / diacritic inventory on this imprint includes: {specials}.\n"
        f"3. Keep [@block_id ...] markers intact when editing prose, footnotes, sidenotes, and pipe-separated table rows.\n"
        f"4. Verify tabular figures digit-by-digit against the camera leaf; keep colonial currency grouping (Rs. a. p. / £ s. d.).\n"
        f"5. Current tier: {edition_tier}. Zero machine sign-offs count as human verification (D37)."
    )


_NON_LATIN_SCRIPT_PASSAGE_RE = re.compile(r"[\u0900-\u097F\u0370-\u03FF\u0600-\u06FF\u0980-\u09FF]")


def _load_originals_leaf_map(orig_report_path: Path) -> tuple[dict[int, str], str, str]:
    orig_leaf_by_page: dict[int, str] = {}
    orig_zip_name = ""
    if orig_report_path.is_file():
        try:
            orig_rep = json.loads(orig_report_path.read_text(encoding="utf-8"))
            orig_zip_name = str(
                (orig_rep.get("archive_files") or {}).get("jp2_zip")
                or (Path(str(orig_rep["jp2_zip"])).name if orig_rep.get("jp2_zip") else "")
            )
            for op in orig_rep.get("pages") or []:
                if isinstance(op, dict) and op.get("page_number") and op.get("leaf"):
                    orig_leaf_by_page[int(op["page_number"])] = Path(str(op["leaf"])).name
        except Exception:
            orig_leaf_by_page = {}
            orig_zip_name = ""
    orig_zip_stem = Path(orig_zip_name).stem if orig_zip_name else ""
    return orig_leaf_by_page, orig_zip_name, orig_zip_stem


def _resolve_page_human_state(
    lrec: dict[str, Any],
    *,
    scan_sha: str,
    text_sha: str,
    signoff_human: str,
) -> tuple[str, str | None, str | None]:
    # Honest D37 state mapping: ONLY signoff_method == 'human' with matching hashes counts!
    if (
        lrec.get("signoff_method") == signoff_human
        and lrec.get("source_page_sha256") == scan_sha
        and lrec.get("page_text_sha256") == text_sha
    ):
        if lrec.get("status") == "verified":
            verified_by = str(lrec.get("reviewer") or "")
            return "verified", str(lrec.get("p1_reviewer") or verified_by), verified_by
        if lrec.get("status") == "p1_proofed":
            return "proofread", str(lrec.get("reviewer") or ""), None
    return "machine", None, None


def _score_page_proofing_risk(
    pnum: int,
    dp_body: str,
    p_blocks: list[dict[str, Any]],
    *,
    unclear_cnt: int,
    table_row_cnt: int,
    sideways_pages: set[int],
    hotspot_pages: set[int],
) -> tuple[float, list[str]]:
    signals: list[str] = []
    risk = 0.0
    if unclear_cnt:
        risk += 18.0 * min(unclear_cnt, 4)
        signals.append(f"{unclear_cnt} <unclear> reading(s)")
    if table_row_cnt > 0:
        risk += 12.0
        signals.append(f"statistical table ({table_row_cnt} rows)")
    if pnum in sideways_pages:
        risk += 20.0
        signals.append("sideways landscape leaf")
    if pnum in hotspot_pages:
        risk += 15.0
        signals.append("validator hotspot")
    fn_cnt = sum(1 for b in p_blocks if b.get("type") == "footnote")
    if fn_cnt >= 3:
        risk += 4.0 * min(fn_cnt, 5)
        signals.append(f"{fn_cnt} footnotes")
    if _NON_LATIN_SCRIPT_PASSAGE_RE.search(dp_body):
        risk += 10.0
        signals.append("non-Latin script passage")
    if len(dp_body.strip()) < 60:
        risk = max(0.0, risk - 5.0)
        if not signals:
            signals.append("short or title leaf")
    return round(risk, 1), signals


def _build_page_iiif_urls(
    book_id: str,
    pnum: int,
    *,
    ia_id: str,
    orig_zip_name: str,
    orig_zip_stem: str,
    leaf_file: str,
) -> tuple[str, str, str]:
    ia_leaf_idx = max(0, pnum - 1)
    if ia_id and orig_zip_name and orig_zip_stem and leaf_file:
        iiif_ident = quote(f"{ia_id}/{orig_zip_name}/{orig_zip_stem}/{leaf_file}", safe="")
        iiif_service = f"https://iiif.archive.org/image/iiif/3/{iiif_ident}"
        scan_id = f"ia:{ia_id} leaf {pnum} ({leaf_file})"
    elif ia_id:
        iiif_service = f"https://iiif.archive.org/iiif/{ia_id}${ia_leaf_idx}"
        scan_id = f"ia:{ia_id} leaf {pnum} (n{ia_leaf_idx})"
    else:
        iiif_service = ""
        scan_id = f"local:{book_id} leaf {pnum}"
    ia_thumb = f"https://archive.org/download/{ia_id}/page/n{ia_leaf_idx}_w1000.jpg" if ia_id else ""
    return scan_id, iiif_service, ia_thumb


def export_proofing_shards(
    book_id: str,
    run_id: str | None = None,
    *,
    out_dir: str | Path | None = None,
    include_blocks: bool = True,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    """Export self-contained lossless per-page proofing shards + book manifest directly from
    `prepare_post_correction_blocks` with exact `source_page_sha256` and `page_text_sha256`.
    """
    from akshara.ir.folios import solve_monotonic_folios
    from akshara.proofing.corrections import load_book_corrections, prepare_post_correction_blocks
    from akshara.proofing.ledger import SIGNOFF_HUMAN, compute_page_text_sha256, load_proof_ledger

    repo = paths or RepoPaths.from_root()
    book = BookConfig.load(book_id, paths=repo)
    resolved_run_id = book.resolve_run_id(run_id)
    collection = CollectionConfig.load(book.collection, paths=repo)
    run_dir, _run_kind = repo.resolve_run_dir_with_kind(book_id, resolved_run_id)

    blocks_path = run_dir / "ir" / "blocks.json"
    if not blocks_path.is_file():
        raise FileNotFoundError(f"BlockIR not found at {blocks_path}")
    envelope = json.loads(blocks_path.read_text(encoding="utf-8"))
    pages_list = list(envelope.get("pages") or [])

    post_blocks, _ = prepare_post_correction_blocks(
        envelope.get("blocks", []),
        load_book_corrections(book_id, paths=repo),
        run_dir=run_dir,
        book_id=book_id,
        pages=pages_list,
        paths=repo,
    )
    blocks_by_page: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for blk in post_blocks:
        if blk.get("type") not in _EXCLUDED_NOISE_TYPES:
            blocks_by_page[int(blk["page_number"])].append(blk)

    ed_dir = repo.edition_dir(collection.slug, book_id)
    em_path = ed_dir / "edition_manifest.json"
    ast_path = ed_dir / "book_ast.json"
    em = json.loads(em_path.read_text(encoding="utf-8")) if em_path.is_file() else {}
    ast_q = (
        (json.loads(ast_path.read_text(encoding="utf-8")).get("quality_summary") or {})
        if ast_path.is_file()
        else (em.get("quality_summary") or {})
    )

    hotspot_pages: set[int] = {
        int(it["page_number"])
        for it in (ast_q.get("review_items") or [])
        if isinstance(it, dict) and it.get("page_number") and it.get("severity") in {"critical", "review"}
    }
    sideways_pages: set[int] = {
        int(p["page_number"])
        for p in pages_list
        if str(p.get("page_orientation") or p.get("pre_rotation_applied") or "upright") != "upright"
    }

    folio_by_page = solve_monotonic_folios(pages_list)
    ledger_pages = load_proof_ledger(book_id, paths=repo).get("pages") or {}

    target_dir = Path(out_dir) if out_dir is not None else (ed_dir / "proofing_shards")
    pages_out = target_dir / "pages"
    pages_out.mkdir(parents=True, exist_ok=True)

    ia_id = (book.archive_id or "").strip()
    orig_leaf_by_page, orig_zip_name, orig_zip_stem = _load_originals_leaf_map(
        repo.sources_dir / f"{book_id}.originals.report.json"
    )
    tier = str(em.get("edition_tier") or "community")
    rubric_score = float(em.get("rubric_score") or 0.0)
    author_str = ", ".join(book.authors) if book.authors else "Akshara Archive"

    char_counts: Counter[str] = Counter()
    char_pages: dict[str, list[int]] = defaultdict(list)
    good_word_counts: Counter[str] = Counter()
    human_counts = {"machine": 0, "proofread": 0, "verified": 0, "problem": 0}
    page_records: list[dict[str, Any]] = []

    for p_rec in pages_list:
        pnum = int(p_rec["page_number"])
        p_blocks = blocks_by_page.get(pnum, [])
        dp_body, dp_meta = blocks_to_dp_text(p_blocks)
        text_sha = compute_page_text_sha256(p_blocks)
        scan_sha = str(p_rec.get("source_page_sha256") or "")

        raw_folio = folio_by_page.get(pnum) or p_rec.get("printed_folio")
        has_folio = bool(raw_folio) and str(p_rec.get("status") or "ok") != "blank_preflight"
        folio_str = str(raw_folio) if has_folio else ""

        p_state, last_author, verified_by = _resolve_page_human_state(
            ledger_pages.get(str(pnum)) or {},
            scan_sha=scan_sha,
            text_sha=text_sha,
            signoff_human=SIGNOFF_HUMAN,
        )
        human_counts[p_state] += 1

        unclear_cnt = int(dp_meta["unclear_count"])
        table_row_cnt = int(dp_meta["table_row_count"])
        table_cnt = 1 if table_row_cnt > 0 else 0
        risk, signals = _score_page_proofing_risk(
            pnum,
            dp_body,
            p_blocks,
            unclear_cnt=unclear_cnt,
            table_row_cnt=table_row_cnt,
            sideways_pages=sideways_pages,
            hotspot_pages=hotspot_pages,
        )

        seen_chars: set[str] = set()
        for ch in dp_body:
            if ord(ch) > 127 or ch in "æœſ†‡§£₹":
                char_counts[ch] += 1
                if ch not in seen_chars and len(char_pages[ch]) < 8:
                    char_pages[ch].append(pnum)
                    seen_chars.add(ch)
        for wm in WORD_TOKEN_RE.finditer(dp_body):
            w = wm.group(0)
            if DIACRITIC_CHAR_RE.search(w) or (w[0].isupper() and len(w) >= 5):
                good_word_counts[w] += 1

        scan_id, iiif_service, ia_thumb = _build_page_iiif_urls(
            book_id,
            pnum,
            ia_id=ia_id,
            orig_zip_name=orig_zip_name,
            orig_zip_stem=orig_zip_stem,
            leaf_file=orig_leaf_by_page.get(pnum, ""),
        )

        shard_payload: dict[str, Any] = {
            "version": "proofing-shard-v2",
            "book_id": book_id,
            "page_number": pnum,
            "printed_folio": folio_str,
            "has_printed_folio": has_folio,
            "state": p_state,
            "current_version": 1,
            "last_author_id": last_author,
            "verified_by_id": verified_by,
            "scan_id": scan_id,
            "source_page_sha256": scan_sha,
            "page_text_sha256": text_sha,
            "dp_text_sha256": dp_meta["dp_text_sha256"],
            "iiif_service_url": iiif_service,
            "ia_thumb_url": ia_thumb,
            "risk_score": risk,
            "risk_signals": signals,
            "dp_text": dp_body,
        }
        if include_blocks:
            shard_payload["blocks"] = p_blocks
        (pages_out / f"p{pnum:04d}.json").write_text(
            json.dumps(shard_payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        page_records.append(
            {
                **shard_payload,
                "word_count": len(dp_body.split()),
                "unclear_count": unclear_cnt,
                "table_count": table_cnt,
            }
        )

    total_pages = len(page_records)
    char_inventory = [
        {"char": ch, "codepoint": f"U+{ord(ch):04X}", "count": cnt, "sample_pages": char_pages[ch]}
        for ch, cnt in char_counts.most_common(48)
    ]
    good_words = [{"word": w, "count": cnt} for w, cnt in good_word_counts.most_common(60) if cnt >= 2][:40]
    style_sheet = _build_style_sheet(book.title, book.publication_year, char_inventory, tier)
    total_table_pages = sum(r["table_count"] for r in page_records)
    is_beginner = total_pages <= 220 and total_table_pages <= 20

    starter_pages = [
        r["page_number"]
        for r in page_records
        if r["word_count"] >= 90 and r["table_count"] == 0 and r["unclear_count"] == 0
    ][:20]
    risk_queue = [
        {
            "page_number": r["page_number"],
            "printed_folio": r["printed_folio"],
            "risk_score": r["risk_score"],
            "signals": r["risk_signals"],
        }
        for r in sorted(page_records, key=lambda x: (-x["risk_score"], x["page_number"]))
        if r["risk_score"] > 0
    ][:30]
    folio_map = [
        {
            "page": r["page_number"],
            "folio": r["printed_folio"] or "—",
            "risk": r["risk_score"],
            "signals": r["risk_signals"],
            "seeded": True,
            "table_count": r["table_count"],
            "unclear_count": r["unclear_count"],
        }
        for r in page_records
    ]

    manifest = _sanitize_no_local_paths(
        {
            "version": "proofing-book-v2",
            "book_id": book_id,
            "run_id": resolved_run_id,
            "title": book.title,
            "author": author_str,
            "collection": collection.slug,
            "publication_year": book.publication_year,
            "edition_tier": tier,
            "rubric_score": rubric_score,
            "ia_identifier": ia_id,
            "archive_url": f"https://archive.org/details/{ia_id}" if ia_id else "",
            "total_pages": total_pages,
            "seeded_pages_count": total_pages,
            "tables_count": total_table_pages,
            "unclear_count": sum(r["unclear_count"] for r in page_records),
            "is_beginner_friendly": is_beginner,
            "style_sheet": style_sheet,
            "good_words": good_words,
            "char_inventory": char_inventory,
            "missions": {
                "starter_prose": starter_pages,
                "tables_and_ledgers": [r["page_number"] for r in page_records if r["table_count"] > 0][:24],
                "unclear_readings": [r["page_number"] for r in page_records if r["unclear_count"] > 0][:24],
                "sideways_broadsides": sorted(sideways_pages),
            },
            "risk_queue": risk_queue,
            "folio_map": folio_map,
            "human_progress": human_counts,
        }
    )
    atomic_write_json(target_dir / "manifest.json", manifest)
    return {
        "book_id": book_id,
        "run_id": resolved_run_id,
        "out_dir": str(target_dir),
        "total_pages": total_pages,
        "human_progress": human_counts,
        "manifest": manifest,
        "page_records": page_records,
    }


def signoff_page_local(
    book_id: str,
    *,
    page_numbers: list[int],
    reviewer: str,
    status: str = "verified",
    dp_file: str | Path | None = None,
    run_id: str | None = None,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    """Record a local solo-maintainer scan sign-off (`D37`) into `books/<book_id>/human_pages/` + `proof_ledger.json`."""
    from akshara.ir.folios import solve_monotonic_folios
    from akshara.proofing.corrections import load_book_corrections, prepare_post_correction_blocks
    from akshara.proofing.ledger import (
        GENERIC_HUMAN_HANDLES,
        SIGNOFF_HUMAN,
        compute_page_text_sha256,
        load_proof_ledger,
        record_page_proof,
    )

    if dp_file is not None and len(page_numbers) != 1:
        raise ValueError("--dp-file can only be applied when signing off a single page")

    repo = paths or RepoPaths.from_root()
    book = BookConfig.load(book_id, paths=repo)
    resolved_run_id = book.resolve_run_id(run_id)
    run_dir, _ = repo.resolve_run_dir_with_kind(book_id, resolved_run_id)
    envelope = json.loads((run_dir / "ir" / "blocks.json").read_text(encoding="utf-8"))
    pages_list = list(envelope.get("pages") or [])
    pages_by_num = {int(p["page_number"]): p for p in pages_list}
    folios = solve_monotonic_folios(pages_list)
    ledger_pages = load_proof_ledger(book_id, paths=repo).get("pages") or {}

    post_blocks, _ = prepare_post_correction_blocks(
        envelope.get("blocks", []),
        load_book_corrections(book_id, paths=repo),
        run_dir=run_dir,
        book_id=book_id,
        pages=pages_list,
        paths=repo,
    )
    blocks_by_page: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for b in post_blocks:
        blocks_by_page[int(b["page_number"])].append(b)

    signed: list[int] = []
    for pnum in sorted({int(p) for p in page_numbers}):
        if pnum not in pages_by_num:
            raise ValueError(f"Page {pnum} does not exist in {book_id} ({resolved_run_id})")
        scan_sha = str(pages_by_num[pnum].get("source_page_sha256") or "")
        if not scan_sha:
            raise ValueError(f"Page {pnum} of {book_id} lacks source_page_sha256")
        base_p_blocks = blocks_by_page.get(pnum, [])

        if dp_file is not None:
            raw_dp = Path(dp_file).read_text(encoding="utf-8")
            final_blocks, ed_notes = dp_text_to_blocks(raw_dp, base_p_blocks, page_number=pnum)
            eff_dp = parse_dp_metadata_header(raw_dp)[1]
        else:
            final_blocks = [b for b in base_p_blocks if b.get("type") not in _EXCLUDED_NOISE_TYPES]
            eff_dp, _ = blocks_to_dp_text(final_blocks)
            ed_notes = []

        new_text_sha = compute_page_text_sha256(final_blocks)
        prev_lrec = ledger_pages.get(str(pnum)) or {}
        p1_rev: str | None = None
        if (
            status == "verified"
            and prev_lrec.get("signoff_method") == SIGNOFF_HUMAN
            and prev_lrec.get("source_page_sha256") == scan_sha
            and prev_lrec.get("page_text_sha256") == new_text_sha
            and prev_lrec.get("status") in {"p1_proofed", "verified"}
        ):
            cand_prev = str(prev_lrec.get("reviewer") or "").strip()
            if (
                cand_prev
                and cand_prev.casefold() != reviewer.strip().casefold()
                and cand_prev.casefold() not in GENERIC_HUMAN_HANDLES
            ):
                p1_rev = cand_prev
            else:
                cand_p1 = str(prev_lrec.get("p1_reviewer") or "").strip()
                if (
                    cand_p1
                    and cand_p1.casefold() != reviewer.strip().casefold()
                    and cand_p1.casefold() not in GENERIC_HUMAN_HANDLES
                ):
                    p1_rev = cand_p1

        hp_path = save_human_page(
            book_id,
            page_number=pnum,
            source_page_sha256=scan_sha,
            page_blocks=final_blocks,
            reviewer=reviewer,
            state=status,
            p1_reviewer=p1_rev,
            printed_folio=str(folios.get(pnum) or pages_by_num[pnum].get("printed_folio") or ""),
            dp_text=eff_dp,
            editor_notes=ed_notes,
            paths=repo,
        )
        hp_sha = sha256_file(hp_path)
        record_page_proof(
            book_id,
            page_number=pnum,
            source_page_sha256=scan_sha,
            page_blocks=final_blocks,
            reviewer=reviewer,
            p1_reviewer=p1_rev,
            status=status,
            attestation={
                "channel": "local_signoff",
                "proposal_sha256": hp_sha,
                "proposal_file": f"human_pages/{hp_path.name}",
            },
            paths=repo,
        )
        signed.append(pnum)

    return {"book_id": book_id, "run_id": resolved_run_id, "status": status, "signed_pages": signed}


def intake_proofing_export(
    export_path: str | Path,
    *,
    book_id_filter: str | None = None,
    run_id: str | None = None,
    paths: RepoPaths | None = None,
) -> dict[str, Any]:
    """Ingest an `akshara_proofing` `/api/export` JSON payload (or exported data repo directory)
    into `books/<book_id>/human_pages/pNNNN.json` + `books/<book_id>/proof_ledger.json`.
    """
    from akshara.proofing.corrections import load_book_corrections, prepare_post_correction_blocks
    from akshara.proofing.ledger import record_page_proof

    repo = paths or RepoPaths.from_root()
    src = Path(export_path)
    exported_pages: list[dict[str, Any]] = []

    if src.is_file():
        doc = json.loads(src.read_text(encoding="utf-8"))
        exported_pages = list(doc.get("pages") or [])
    elif src.is_dir():
        books_root = src / "books" if (src / "books").is_dir() else src
        for pfile in sorted(books_root.glob("*/pages/p[0-9]*.*")):
            if pfile.suffix == ".json":
                pdata = json.loads(pfile.read_text(encoding="utf-8"))
                exported_pages.append(pdata)
            elif pfile.suffix == ".txt":
                hdr, body = parse_dp_metadata_header(pfile.read_text(encoding="utf-8"))
                exported_pages.append(
                    {
                        "book_id": hdr.get("book") or pfile.parents[1].name,
                        "page_number": int(hdr.get("leaf") or int(pfile.stem.lstrip("p"))),
                        "printed_folio": hdr.get("printed-page") or "",
                        "state": hdr.get("state") or "proofread",
                        "source_page_sha256": hdr.get("source-page-sha256") or "",
                        "last_author_id": hdr.get("author") or None,
                        "verified_by_id": hdr.get("verified-by") or None,
                        "updated_at": hdr.get("updated-at") or None,
                        "current_text": body,
                    }
                )
    else:
        raise FileNotFoundError(f"Proofing export path not found: {src}")

    by_book: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in exported_pages:
        bid = str(item.get("book_id") or "")
        if not bid or (book_id_filter and bid != book_id_filter):
            continue
        if item.get("state") in {"proofread", "p1_proofed", "verified"}:
            by_book[bid].append(item)

    ingested_summary: dict[str, dict[str, Any]] = {}
    for bid, items in sorted(by_book.items()):
        book = BookConfig.load(bid, paths=repo)
        resolved_run_id = book.resolve_run_id(run_id if book_id_filter else None)
        run_dir, _ = repo.resolve_run_dir_with_kind(bid, resolved_run_id)
        envelope = json.loads((run_dir / "ir" / "blocks.json").read_text(encoding="utf-8"))
        pages_list = list(envelope.get("pages") or [])
        pages_by_num = {int(p["page_number"]): p for p in pages_list}

        # Load base blocks WITHOUT existing human_pages so base furniture/bboxes come cleanly from IR + corrections
        base_post, _ = prepare_post_correction_blocks(
            envelope.get("blocks", []),
            load_book_corrections(bid, paths=repo),
            run_dir=run_dir,
        )
        base_by_p: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for b in base_post:
            base_by_p[int(b["page_number"])].append(b)

        verified_cnt = 0
        proofread_cnt = 0
        skipped_scan_mismatch: list[int] = []

        for item in sorted(items, key=lambda r: int(r["page_number"])):
            pnum = int(item["page_number"])
            p_rec = pages_by_num.get(pnum)
            if not p_rec:
                continue
            canon_scan_sha = str(p_rec.get("source_page_sha256") or "")
            exp_scan_sha = str(item.get("source_page_sha256") or "")
            if not exp_scan_sha or not canon_scan_sha or exp_scan_sha != canon_scan_sha:
                skipped_scan_mismatch.append(pnum)
                continue

            raw_dp = str(item.get("current_text") or item.get("dp_text") or "")
            final_blocks, ed_notes = dp_text_to_blocks(raw_dp, base_by_p.get(pnum, []), page_number=pnum)
            raw_state = str(item.get("state") or "proofread")
            ledger_status = "verified" if raw_state == "verified" else "p1_proofed"

            last_author = str(item.get("last_author_id") or "").strip() or None
            verified_by = str(item.get("verified_by_id") or "").strip() or None
            if ledger_status == "verified":
                reviewer = verified_by or last_author or str(item.get("reviewer") or "").strip()
                p1_rev = (
                    last_author
                    if (last_author and reviewer and last_author.casefold() != reviewer.casefold())
                    else (str(item.get("p1_reviewer") or "").strip() or None)
                )
            else:
                reviewer = last_author or str(item.get("reviewer") or "").strip()
                p1_rev = None

            hp_path = save_human_page(
                bid,
                page_number=pnum,
                source_page_sha256=canon_scan_sha,
                page_blocks=final_blocks,
                reviewer=reviewer,
                state=ledger_status,
                p1_reviewer=p1_rev,
                printed_folio=str(item.get("printed_folio") or p_rec.get("printed_folio") or ""),
                dp_text=parse_dp_metadata_header(raw_dp)[1],
                editor_notes=ed_notes,
                updated_at=str(item.get("updated_at") or "") or None,
                paths=repo,
            )
            hp_sha = sha256_file(hp_path)
            record_page_proof(
                bid,
                page_number=pnum,
                source_page_sha256=canon_scan_sha,
                page_blocks=final_blocks,
                reviewer=reviewer,
                p1_reviewer=p1_rev,
                status=ledger_status,
                attestation={
                    "channel": "proofing_export",
                    "proposal_sha256": hp_sha,
                    "proposal_file": f"human_pages/{hp_path.name}",
                },
                paths=repo,
            )
            if ledger_status == "verified":
                verified_cnt += 1
            else:
                proofread_cnt += 1

        ingested_summary[bid] = {
            "verified_pages": verified_cnt,
            "p1_proofed_pages": proofread_cnt,
            "skipped_scan_mismatch": skipped_scan_mismatch,
        }

    return {"books": ingested_summary, "total_books": len(ingested_summary)}

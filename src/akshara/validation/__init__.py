"""Deterministic archival validators: colonial table arithmetic, IAST/Hunterian scripts,
intra-book orthographic drift, apparatus parity, benchmarks, and two-tier edition gating.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ReviewItem:
    page_number: int
    severity: str  # "critical" | "review" | "informational"
    category: str
    message: str
    expected_action: str
    validator: str
    block_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "page_number": self.page_number,
            "severity": self.severity,
            "category": self.category,
            "message": self.message,
            "expected_action": self.expected_action,
            "validator": self.validator,
            "block_id": self.block_id,
        }


def run_all_validators(
    envelope: dict[str, Any],
    *,
    declared_scripts: list[str] | None = None,
    blind_totals_findings: list[dict[str, Any]] | None = None,
    proof_ledger: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from akshara.proofing.ledger import compute_page_text_sha256, is_human_verified_record, is_reread_record
    from akshara.validation.apparatus_and_integrity import (
        evaluate_edition_readiness,
        validate_apparatus_and_integrity,
    )
    from akshara.validation.rare_characters import validate_rare_characters
    from akshara.validation.scripts_and_orthography import validate_scripts_and_orthography
    from akshara.validation.tables import validate_tables

    blocks = list(envelope.get("blocks") or [])
    pages = list(envelope.get("pages") or [])

    items: list[ReviewItem] = []
    items.extend(validate_tables(blocks, blind_totals_findings=blind_totals_findings))
    items.extend(validate_scripts_and_orthography(blocks, declared_scripts=declared_scripts))
    items.extend(validate_apparatus_and_integrity(pages, blocks))
    items.extend(validate_rare_characters(blocks))

    # A drift/arithmetic flag is downgraded only where someone actually looked: on pages a person
    # signed off (hash-matched), or on the exact blocks a recorded machine re-read confirmed as
    # printed. Preserves authentic compositor spellings and sums under AGENTS.md §D4.
    run_id = envelope.get("run_id")
    confirmed_blocks_unscoped: set[str] = set()
    confirmed_block_categories: dict[str, set[str]] = {}
    if proof_ledger and (proof_ledger.get("pages") or {}):
        ledger_pages = proof_ledger.get("pages") or {}
        by_p: dict[int, list[dict[str, Any]]] = {}
        for blk in blocks:
            by_p.setdefault(int(blk["page_number"]), []).append(blk)
        verified_set: set[int] = set()
        for p in pages:
            pnum = int(p["page_number"])
            rec = ledger_pages.get(str(pnum))
            if not rec or rec.get("source_page_sha256") != p.get("source_page_sha256"):
                continue
            if is_human_verified_record(rec) and rec.get("page_text_sha256") == compute_page_text_sha256(
                by_p.get(pnum, [])
            ):
                verified_set.add(pnum)
            elif rec.get("signoff_method") == "machine_reread" and is_reread_record(rec, run_id=run_id):
                rec_text_sha = str(rec.get("page_text_sha256") or "").strip()
                if not rec_text_sha or rec_text_sha != compute_page_text_sha256(by_p.get(pnum, [])):
                    continue
                for ev in [rec.get("evidence") or {}, *(rec.get("additional_evidence") or [])]:
                    cat_map = ev.get("confirmed_categories_by_block")
                    cat_map = cat_map if isinstance(cat_map, dict) else {}
                    for bid in ev.get("confirmed_block_ids") or []:
                        bid_s = str(bid)
                        if bid_s in cat_map:
                            confirmed_block_categories.setdefault(bid_s, set()).update(
                                str(c).strip() for c in (cat_map.get(bid_s) or []) if str(c).strip()
                            )
                        else:
                            confirmed_blocks_unscoped.add(bid_s)
        _SCAN_CONFIRMED_UPGRADES: dict[str, tuple[str, str]] = {
            "orthographic_diacritic_drift": (
                "orthographic_compositor_variant",
                "Confirmed against scan as original compositor orthography (preserved per AGENTS.md §D4).",
            ),
            "table_total_mismatch": (
                "table_compositor_arithmetic_variant",
                "Confirmed against scan as original compositor arithmetic discrepancy (preserved per AGENTS.md §D4).",
            ),
            "table_blind_total_disagreement": (
                "table_blind_total_confirmed",
                "Confirmed against scan that full-page total row matches original print.",
            ),
            "footnote_marker_mismatch": (
                "footnote_compositor_variant",
                "Confirmed against scan as original compositor apparatus discrepancy (preserved per AGENTS.md §D4).",
            ),
            "unlabelled_footnote": (
                "footnote_compositor_variant",
                "Confirmed against scan as an unlabelled printed footnote (preserved per AGENTS.md §D4).",
            ),
            "script_anomaly": (
                "script_character_confirmed",
                "Confirmed against scan as authentic printed glyph (preserved per AGENTS.md §D4).",
            ),
            "suspected_text_omission": (
                "text_omission_confirmed",
                "Confirmed against scan (e.g. duplicate scan leaf or intentional boilerplate suppression).",
            ),
        }

        def _is_block_confirmed_for_category(block_id: str | None, category: str) -> bool:
            if block_id is None:
                return False
            if block_id in confirmed_blocks_unscoped:
                return True
            return category in confirmed_block_categories.get(block_id, set())

        if verified_set or confirmed_blocks_unscoped or confirmed_block_categories:
            upgraded_verified: list[ReviewItem] = []
            for it in items:
                if it.page_number in verified_set:
                    upgrade = _SCAN_CONFIRMED_UPGRADES.get(it.category)
                    if upgrade is not None and it.severity != "critical":
                        new_category, new_action = upgrade
                    elif it.severity == "review":
                        new_category = f"{it.category}_human_verified"
                        new_action = "Verified against source scan by human reviewer (preserved per D37)."
                    else:
                        upgraded_verified.append(it)
                        continue
                    upgraded_verified.append(
                        ReviewItem(
                            page_number=it.page_number,
                            severity="informational",
                            category=new_category,
                            message=it.message,
                            expected_action=new_action,
                            validator=it.validator,
                            block_id=it.block_id,
                        )
                    )
                elif _is_block_confirmed_for_category(it.block_id, it.category):
                    upgrade = _SCAN_CONFIRMED_UPGRADES.get(it.category)
                    if upgrade is not None and it.severity != "critical":
                        new_category, new_action = upgrade
                        upgraded_verified.append(
                            ReviewItem(
                                page_number=it.page_number,
                                severity="informational",
                                category=new_category,
                                message=it.message,
                                expected_action=new_action,
                                validator=it.validator,
                                block_id=it.block_id,
                            )
                        )
                    else:
                        upgraded_verified.append(it)
                else:
                    upgraded_verified.append(it)
            items = upgraded_verified

    items.sort(
        key=lambda it: (
            {"critical": 0, "review": 1, "informational": 2}.get(it.severity, 3),
            it.page_number,
            it.block_id or "",
        )
    )
    readiness = evaluate_edition_readiness(pages, items, blocks=blocks, proof_ledger=proof_ledger, run_id=run_id)
    return {
        "version": "review-queue-v2",
        "book_id": envelope.get("book_id"),
        "run_id": envelope.get("run_id"),
        "summary": {
            "critical": sum(1 for i in items if i.severity == "critical"),
            "review": sum(1 for i in items if i.severity == "review"),
            "informational": sum(1 for i in items if i.severity == "informational"),
            "total": len(items),
        },
        "readiness": readiness,
        "items": [i.to_dict() for i in items],
    }

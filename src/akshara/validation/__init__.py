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
) -> dict[str, Any]:
    from akshara.validation.apparatus_and_integrity import (
        evaluate_edition_readiness,
        validate_apparatus_and_integrity,
    )
    from akshara.validation.scripts_and_orthography import validate_scripts_and_orthography
    from akshara.validation.tables import validate_tables

    blocks = list(envelope.get("blocks") or [])
    pages = list(envelope.get("pages") or [])

    items: list[ReviewItem] = []
    items.extend(validate_tables(blocks, blind_totals_findings=blind_totals_findings))
    items.extend(validate_scripts_and_orthography(blocks, declared_scripts=declared_scripts))
    items.extend(validate_apparatus_and_integrity(pages, blocks))

    items.sort(key=lambda it: ({"critical": 0, "review": 1, "informational": 2}.get(it.severity, 3), it.page_number, it.block_id or ""))
    readiness = evaluate_edition_readiness(pages, items, blocks=blocks)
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

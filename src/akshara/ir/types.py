"""Core typed value objects and closed vocabularies for BlockIR, BookAST, and validator review items."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class ReviewSeverity(StrEnum):
    CRITICAL = "critical"
    REVIEW = "review"
    INFORMATIONAL = "informational"


class ReviewCategory(StrEnum):
    # Emitted validator categories
    COLUMN_READING_ORDER_ZIGZAG = "column_reading_order_zigzag"
    FAIL_CLOSED_PAGE = "fail_closed_page"
    FOOTNOTE_MARKER_MISMATCH = "footnote_marker_mismatch"
    FUSED_INDIC_SCRIPTS = "fused_indic_scripts"
    ORTHOGRAPHIC_DIACRITIC_DRIFT = "orthographic_diacritic_drift"
    OVERLONG_HEADING = "overlong_heading"
    RARE_CHARACTER = "rare_character"
    SCRIPT_ANOMALY = "script_anomaly"
    SCRIPT_GARBLE = "script_garble"
    SUSPECTED_TEXT_OMISSION = "suspected_text_omission"
    TABLE_BLIND_TOTAL_DISAGREEMENT = "table_blind_total_disagreement"
    TABLE_COLLAPSED_ROWS = "table_collapsed_rows"
    TABLE_RAGGED_COLUMNS = "table_ragged_columns"
    TABLE_SUSPECT_OCR_DIGIT = "table_suspect_ocr_digit"
    TABLE_TOTAL_MISMATCH = "table_total_mismatch"
    UNCLEAR_INK_SPAN = "unclear_ink_span"
    UNLABELLED_FOOTNOTE = "unlabelled_footnote"

    # Scan-confirmed informational upgrades (AGENTS.md §D4 / D37)
    ORTHOGRAPHIC_COMPOSITOR_VARIANT = "orthographic_compositor_variant"
    TABLE_COMPOSITOR_ARITHMETIC_VARIANT = "table_compositor_arithmetic_variant"
    TABLE_BLIND_TOTAL_CONFIRMED = "table_blind_total_confirmed"
    FOOTNOTE_COMPOSITOR_VARIANT = "footnote_compositor_variant"
    SCRIPT_CHARACTER_CONFIRMED = "script_character_confirmed"
    TEXT_OMISSION_CONFIRMED = "text_omission_confirmed"


@dataclass(frozen=True, slots=True)
class ReviewItem:
    page_number: int
    severity: str  # ReviewSeverity ("critical" | "review" | "informational")
    category: str  # ReviewCategory or "<category>_human_verified"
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

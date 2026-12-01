"""Core typed value objects, closed StrEnum vocabularies, and TypedDict contracts for BlockIR and BookAST."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal, NotRequired, Required, TypedDict


class ReviewSeverity(StrEnum):
    CRITICAL = "critical"
    REVIEW = "review"
    INFORMATIONAL = "informational"


class ReviewCategory(StrEnum):
    COLUMN_READING_ORDER_ZIGZAG = "column_reading_order_zigzag"
    COMPILED_EDITION_DEFECT = "compiled_edition_defect"
    CONTROL_CHARACTERS_REMOVED = "control_characters_removed"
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


BlockType = Literal[
    "running_header",
    "folio",
    "heading",
    "body",
    "blockquote",
    "verse",
    "list_item",
    "toc_entry",
    "index_entry",
    "table_caption",
    "table_row",
    "footnote",
    "margin_note",
    "illustration",
    "caption",
    "epigraph",
    "imprint",
    "scanner_residue",
    "noise",
]

InlineStyleName = Literal["italic", "bold", "small_caps", "superscript", "subscript", "unclear"]
PageStatus = Literal["extracted", "blank_preflight", "fail_closed"]
EditionTier = Literal["blocked", "community", "machine_checked", "source_certified"]
CellAlign = Literal["left", "right", "center"]


class StyleSpanDict(TypedDict):
    style: InlineStyleName
    start: int
    end: int
    text: str


class IRTableCellDict(TypedDict):
    text: str
    plain_text: str
    colspan: int
    rowspan: int


class PageIRDict(TypedDict):
    page_number: Required[int]
    status: Required[PageStatus]
    printed_folio: Required[str | None]
    warning_codes: Required[list[str]]
    source_page_sha256: Required[str]
    page_orientation: NotRequired[str]
    pre_rotation_applied: NotRequired[str | None]
    provenance: NotRequired[dict[str, Any]]


class BlockIRDict(TypedDict):
    block_id: Required[str]
    page_number: Required[int]
    reading_order: Required[int]
    type: Required[BlockType]
    bbox: Required[list[int]]
    tagged_text: Required[str]
    plain_text: Required[str]
    style_spans: Required[list[StyleSpanDict]]
    heading_level: NotRequired[int | None]
    note_label: NotRequired[str | None]
    continues_from_prev: NotRequired[bool]
    continues_to_next: NotRequired[bool]
    table_role: NotRequired[str | None]
    cells: NotRequired[list[IRTableCellDict] | None]


class BlockIREnvelopeDict(TypedDict):
    version: Required[Literal["block-ir-v2"]]
    book_id: Required[str]
    run_id: Required[str]
    page_count: Required[int]
    pages: Required[list[PageIRDict]]
    blocks: Required[list[BlockIRDict]]
    source_pdf_sha256: NotRequired[str | None]


class MarginNoteDict(TypedDict):
    block_id: Required[str]
    page_number: Required[int]
    tagged_text: Required[str]
    plain_text: Required[str]
    role: NotRequired[str]
    y_rel: NotRequired[float]


class SpreadLayoutDict(TypedDict):
    kind: Literal["horizontal_spread"]
    panel_pages: list[int]
    panel_column_widths: list[int]


class ASTTableCellDict(TypedDict):
    tagged_text: str
    plain_text: str
    colspan: int
    rowspan: int
    align: CellAlign


class ASTTableRowDict(TypedDict):
    block_id: Required[str]
    page_number: Required[int]
    role: Required[str]
    cells: Required[list[ASTTableCellDict]]
    right_block_id: NotRequired[str]
    right_block_ids: NotRequired[list[str]]


class IndexSubentryDict(TypedDict):
    level: Required[int]
    tagged_text: Required[str]
    plain_text: Required[str]
    block_id: NotRequired[str]
    page_number: NotRequired[int]
    printed_folio: NotRequired[str]
    subentries: NotRequired[list[IndexSubentryDict]]


class ProseBlockNodeDict(TypedDict):
    kind: Required[Literal["paragraph", "blockquote", "list_item", "imprint"]]
    block_ids: Required[list[str]]
    page_number: Required[int]
    end_page: Required[int]
    printed_folio: Required[str]
    tagged_text: Required[str]
    margin_notes: Required[list[MarginNoteDict]]
    endnote_id: NotRequired[str]
    endnote_label: NotRequired[str]
    endnote_source_slug: NotRequired[str]
    endnote_backlinks: NotRequired[list[str]]


class HeadingNodeDict(TypedDict):
    kind: Required[Literal["heading"]]
    block_id: Required[str]
    page_number: Required[int]
    level: Required[int]
    tagged_text: Required[str]
    plain_text: Required[str]
    right_block_id: NotRequired[str]
    right_block_ids: NotRequired[list[str]]
    endnote_id: NotRequired[str]
    endnote_label: NotRequired[str]
    endnote_source_slug: NotRequired[str]
    endnote_backlinks: NotRequired[list[str]]


class VerseOrEpigraphNodeDict(TypedDict):
    kind: Literal["verse", "epigraph"]
    block_id: str
    page_number: int
    tagged_text: str
    margin_notes: list[MarginNoteDict]


class TocEntryNodeDict(TypedDict):
    kind: Literal["toc_entry"]
    block_id: str
    page_number: int
    tagged_text: str
    plain_text: str


class IndexEntryNodeDict(TypedDict):
    kind: Required[Literal["index_entry"]]
    block_id: Required[str]
    page_number: Required[int]
    printed_folio: Required[str]
    tagged_text: Required[str]
    plain_text: Required[str]
    subentries: NotRequired[list[IndexSubentryDict]]


class TableNodeDict(TypedDict):
    kind: Required[Literal["table"]]
    table_id: Required[str]
    start_page: Required[int]
    end_page: Required[int]
    column_count: Required[int]
    header_rows: Required[list[ASTTableRowDict]]
    body_rows: Required[list[ASTTableRowDict]]
    caption: NotRequired[str | None]
    caption_tagged: NotRequired[str | None]
    caption_block_ids: NotRequired[list[str]]
    margin_notes: NotRequired[list[MarginNoteDict]]
    spread_layout: NotRequired[SpreadLayoutDict]


class FigureNodeDict(TypedDict):
    kind: Required[Literal["figure"]]
    figure_id: Required[str]
    block_id: Required[str]
    page_number: Required[int]
    printed_folio: Required[str]
    bbox: Required[list[int]]
    caption_plain: Required[str | None]
    caption_tagged: Required[str | None]
    alt_text: Required[str]
    placeholder_label: Required[str]
    image_src: Required[str | None]
    caption_block_ids: NotRequired[list[str]]
    crop_orientation: NotRequired[str | None]


class PageAnchorNodeDict(TypedDict):
    kind: Literal["page_anchor"]
    page_number: int
    printed_folio: str


class MissingPageBannerNodeDict(TypedDict):
    kind: Literal["missing_page_banner"]
    page_number: int
    printed_folio: str
    message: str


ASTNodeDict = (
    ProseBlockNodeDict
    | HeadingNodeDict
    | VerseOrEpigraphNodeDict
    | TocEntryNodeDict
    | IndexEntryNodeDict
    | TableNodeDict
    | FigureNodeDict
    | PageAnchorNodeDict
    | MissingPageBannerNodeDict
)


class FootnoteNodeDict(TypedDict):
    note_id: Required[str]
    label: Required[str]
    page_number: Required[int]
    tagged_text: Required[str]
    end_page: NotRequired[int]
    printed_folio: NotRequired[str]
    source_block_ids: NotRequired[list[str]]
    linked_from_block_id: NotRequired[str | None]
    continues_to_next: NotRequired[bool]
    is_unlinked: NotRequired[bool]
    nodes: NotRequired[list[ASTNodeDict]]
    margin_notes: NotRequired[list[MarginNoteDict]]


class DiscardedBlockDict(TypedDict):
    block_id: str
    reason: str


class SectionASTDict(TypedDict):
    section_id: Required[str]
    slug: Required[str]
    kind: Required[str]
    title: Required[str]
    start_page: Required[int]
    end_page: Required[int]
    nodes: Required[list[ASTNodeDict]]
    footnotes: Required[list[FootnoteNodeDict]]
    printed_start_folio: NotRequired[str]
    printed_end_folio: NotRequired[str]
    page_numbers: NotRequired[list[int]]
    discarded_blocks: NotRequired[list[DiscardedBlockDict]]


class BookASTDict(TypedDict):
    version: Required[Literal["book-ast-v2"]]
    book_id: Required[str]
    collection: Required[str]
    edition_tier: Required[EditionTier]
    metadata: Required[dict[str, Any]]
    sections: Required[list[SectionASTDict]]
    tables_index: Required[list[dict[str, Any]]]
    figures_index: Required[list[dict[str, Any]]]
    quality_summary: Required[dict[str, Any]]
    run_id: NotRequired[str]

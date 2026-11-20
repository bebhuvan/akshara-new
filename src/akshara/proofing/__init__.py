"""Progressive proofreading: book-scoped anchor-matched corrections, lossless human_pages,
page-scoped proof ledger, headless proofing shards, and High-End Editorial static proofing UI.
"""

from akshara.proofing.corrections import (
    apply_book_corrections,
    intake_community_proposal,
    is_human_verified_record,
    is_reread_record,
    is_two_person_verified_record,
    ledger_record_problems,
    load_book_corrections,
    load_proof_ledger,
    prepare_post_correction_blocks,
    record_machine_rereads,
    record_page_proof,
    record_scan_checks,
    save_book_corrections,
)
from akshara.proofing.human_pages import (
    blocks_to_dp_text,
    compute_reextraction_diffs_against_human_pages,
    dp_text_to_blocks,
    load_human_pages,
    save_human_page,
)
from akshara.proofing.proofing_shards import (
    export_proofing_shards,
    intake_proofing_export,
    signoff_page_local,
)
from akshara.proofing.proofing_site import build_static_proofing_site
from akshara.proofing.review_sheets import build_review_sheets

__all__ = [
    "apply_book_corrections",
    "blocks_to_dp_text",
    "build_review_sheets",
    "build_static_proofing_site",
    "compute_reextraction_diffs_against_human_pages",
    "dp_text_to_blocks",
    "export_proofing_shards",
    "intake_community_proposal",
    "intake_proofing_export",
    "is_human_verified_record",
    "is_reread_record",
    "is_two_person_verified_record",
    "ledger_record_problems",
    "load_book_corrections",
    "load_human_pages",
    "load_proof_ledger",
    "prepare_post_correction_blocks",
    "record_machine_rereads",
    "record_page_proof",
    "record_scan_checks",
    "save_book_corrections",
    "save_human_page",
    "signoff_page_local",
]

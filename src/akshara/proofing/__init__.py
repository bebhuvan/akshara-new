"""Progressive proofreading: book-scoped anchor-matched corrections, page-scoped proof ledger,
and High-End Editorial static proofing UI.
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
    record_scan_checks,
    record_page_proof,
    save_book_corrections,
)
from akshara.proofing.proofing_site import build_static_proofing_site
from akshara.proofing.review_sheets import build_review_sheets

__all__ = [
    "apply_book_corrections",
    "build_review_sheets",
    "build_static_proofing_site",
    "intake_community_proposal",
    "is_human_verified_record",
    "is_reread_record",
    "is_two_person_verified_record",
    "ledger_record_problems",
    "load_book_corrections",
    "load_proof_ledger",
    "prepare_post_correction_blocks",
    "record_machine_rereads",
    "record_scan_checks",
    "record_page_proof",
    "save_book_corrections",
]

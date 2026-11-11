"""Progressive proofreading: book-scoped anchor-matched corrections, page-scoped proof ledger,
and High-End Editorial static proofing UI.
"""

from akshara.proofing.corrections import (
    apply_book_corrections,
    intake_community_proposal,
    load_book_corrections,
    load_proof_ledger,
    record_page_proof,
    save_book_corrections,
)
from akshara.proofing.proofing_site import build_static_proofing_site

__all__ = [
    "apply_book_corrections",
    "build_static_proofing_site",
    "intake_community_proposal",
    "load_book_corrections",
    "load_proof_ledger",
    "record_page_proof",
    "save_book_corrections",
]

"""Pure Zone A Intermediate Representation (`BlockIR` & `BookAST`) types, invariants, and geometry.

Modules in `akshara.ir` depend strictly on `akshara.core` and the Python standard library, with zero
filesystem, network, PDF/image, wall-clock, or environment-variable I/O.
"""

from __future__ import annotations

from akshara.ir.types import ReviewCategory, ReviewItem, ReviewSeverity

__all__ = [
    "ReviewCategory",
    "ReviewItem",
    "ReviewSeverity",
]

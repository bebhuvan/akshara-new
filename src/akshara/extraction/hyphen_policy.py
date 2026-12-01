"""Downward compatibility re-exports for `akshara.ir.hyphen_policy`."""

from __future__ import annotations

from akshara.ir.hyphen_policy import decide_boundary_hyphen_action, join_boundary_tagged_pair

__all__ = ["decide_boundary_hyphen_action", "join_boundary_tagged_pair"]

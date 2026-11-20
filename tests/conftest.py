"""Shared pytest configuration and fixtures for Akshara's 7-domain test suite.

Test directory domains mirror ``src/akshara/`` 1-for-1:
- ``core``: schemas, inline formatting tags, scripts, orthography, paths, and config.
- ``source``: Archive/PDF ingest, JBIG2 detection, scandata/DPI, rotation, and broadsides.
- ``extraction``: VLM providers, cost ledger, prompts, reader profiles, hotspots, and wraps.
- ``validation``: table/apparatus/script validators, provenance gates, and the hard-page exam.
- ``compiler``: BlockIR/BookAST assembly, ligatures, folios, and corpus-wide invariants.
- ``proofing``: proof ledger attestation, static proofing app, and end-to-end bundles.
- ``governance``: architectural fitness functions, size budgets, maintenance, and doctor checks.

Naming rule: name test files after the subsystem or invariant under test (never after waves,
sprints, dates, or ad-hoc audits). Zero loose ``test_*.py`` files are permitted at ``tests/``.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from akshara.core.paths import RepoPaths

REPO_ROOT = RepoPaths.from_root().root


def setup_mini_repo(tmp_path: Path) -> RepoPaths:
    """Create an isolated mini-Akshara workspace seeded with canonical config and schemas."""
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(REPO_ROOT / sub, tmp_path / sub)
    return RepoPaths.from_root(tmp_path)

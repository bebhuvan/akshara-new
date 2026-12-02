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
from collections.abc import Iterable
from pathlib import Path

from akshara.core.paths import RepoPaths

REPO_ROOT = RepoPaths.from_root().root
_REFERENCE_DIRS = frozenset({"collections", "schemas", "config", "prompts"})


def setup_mini_repo(tmp_path: Path, *, writable_dirs: Iterable[str] = ()) -> RepoPaths:
    """Create an isolated mini-Akshara workspace seeded with canonical config and schemas.

    Reference directories are symlinked by default so tests avoid repeatedly copying
    1+ MB of schemas/config unless explicitly listed in ``writable_dirs``.
    """
    writable = set(writable_dirs)
    unknown = writable - _REFERENCE_DIRS
    if unknown:
        raise ValueError(f"Unknown writable_dirs: {sorted(unknown)}")
    tmp_path.mkdir(parents=True, exist_ok=True)
    for sub in ("collections", "schemas", "config", "prompts"):
        dst = tmp_path / sub
        src = REPO_ROOT / sub
        if sub in writable:
            shutil.copytree(src, dst)
        elif not dst.exists() and not dst.is_symlink():
            dst.symlink_to(src)
    return RepoPaths.from_root(tmp_path)

"""Minimal, dependency-free .env loader that never logs or overwrites existing env vars."""

from __future__ import annotations

import os
from pathlib import Path

from akshara.core.paths import repo_root


def load_env(dotenv_path: str | Path | None = None) -> None:
    if dotenv_path:
        p = Path(dotenv_path)
        candidates = [p / ".env" if p.is_dir() else p]
    else:
        candidates = [repo_root() / ".env", repo_root().parent / ".env"]
    for candidate in candidates:
        if not candidate.is_file():
            continue
        for raw_line in candidate.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip("'").strip('"')
            if key and key not in os.environ and value:
                os.environ[key] = value
        break

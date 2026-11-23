"""The Internet Archive's own record of the scan a book was read from.

Fetched once (`akshara fetch-scan-record`), kept unedited with the date it was fetched in
`books/<book_id>/scan_record.json`, and read at compile time to credit the holding library and
the scan in every reading form (D51). Compiling never touches the network.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

METADATA_URL = "https://archive.org/metadata/{archive_id}/metadata"


def fetch_scan_record(archive_id: str, *, timeout: float = 30.0) -> dict[str, Any]:
    """The item's metadata exactly as archive.org returns it, with where and when it was fetched."""
    url = METADATA_URL.format(archive_id=archive_id)
    resp = requests.get(url, timeout=timeout)
    resp.raise_for_status()
    result = resp.json().get("result")
    if not isinstance(result, dict) or result.get("identifier") != archive_id:
        raise ValueError(f"archive.org returned no metadata for {archive_id!r}")
    return {
        "retrieved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "retrieved_from": url,
        "metadata": result,
    }


def scan_record_path(book_dir: Path) -> Path:
    return book_dir / "scan_record.json"


def load_scan_record(book_dir: Path) -> dict[str, Any] | None:
    path = scan_record_path(book_dir)
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _first(value: Any) -> str:
    if isinstance(value, list):
        value = value[0] if value else ""
    return str(value or "").strip()


def describe_scan(record: dict[str, Any] | None, archive_id: str) -> dict[str, str]:
    """The plain facts a reader is shown about the scan; only what the record holds, never a guess."""
    facts: dict[str, str] = {"archive_id": archive_id, "url": f"https://archive.org/details/{archive_id}"}
    if not record:
        return facts
    meta = record.get("metadata") or {}
    if _first(meta.get("contributor")):
        facts["holding_library"] = _first(meta.get("contributor"))
    if _first(meta.get("call_number")):
        facts["call_number"] = _first(meta.get("call_number"))
    scandate = _first(meta.get("scandate"))
    if len(scandate) >= 8 and scandate[:8].isdigit():
        try:
            day = datetime.strptime(scandate[:8], "%Y%m%d")
            facts["scan_date"] = f"{day.day} {day.strftime('%B %Y')}"
        except ValueError:
            pass
    if _first(meta.get("ppi")).isdigit():
        facts["ppi"] = _first(meta.get("ppi"))
    if _first(meta.get("camera")):
        facts["camera"] = _first(meta.get("camera"))
    if _first(meta.get("sponsor")):
        facts["sponsor"] = _first(meta.get("sponsor"))
    return facts

"""The book spelling note: a book's own recurring marked spellings, given to a Flash reader as a reference.

Measured on the hard-page exam (DECISIONS.md D12, D15): with this note Flash made about a fifth fewer
diacritic errors on prose pages without adding marks, but table pages got worse and Hydrogen did not gain.
So the note is used only when the declared reader profile asks for it, only with Flash-class readers, and
never on table pages.

The note only informs the reader's prompt. Nothing in the pipeline compares text with it or rewrites text
to match it; the wording itself tells the model never to change an accent to agree with the list.
"""

from __future__ import annotations

import json
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from akshara.core.paths import RepoPaths
from akshara.extraction.reader_profiles import spelling_note_allowed

MIN_OCCURRENCES = 3
MAX_WORDS = 60
_EDGE = ".,;:()[]'\"‘’“”—"


def _marked(word: str) -> bool:
    return any(ord(c) > 127 and unicodedata.category(c)[0] == "L" for c in word)


def derive_spelling_note(blocks: list[dict[str, Any]]) -> str | None:
    """The exact wording tested on the exam: up to 60 marked words that recur at least 3 times."""
    words: Counter[str] = Counter()
    for b in blocks:
        for w in str(b.get("plain_text") or "").split():
            w = w.strip(_EDGE)
            if _marked(w):
                words[unicodedata.normalize("NFC", w)] += 1
    common = [w for w, n in words.most_common(MAX_WORDS) if n >= MIN_OCCURRENCES]
    if not common:
        return None
    return (
        "For reference only, this book's printer elsewhere spells these recurring words as: "
        + ", ".join(common)
        + ". Transcribe only what this page shows: never add, remove or change an accent to match this list."
    )


def table_pages(blocks: list[dict[str, Any]]) -> set[int]:
    return {int(b["page_number"]) for b in blocks if b.get("type") == "table_row"}


@dataclass(slots=True)
class SpellingNotePlan:
    note: str
    source_run: str
    skip_pages: set[int] = field(default_factory=set)

    def hint_for(self, page_number: int) -> str:
        return "" if page_number in self.skip_pages else self.note

    def to_json(self) -> dict[str, Any]:
        return {"note": self.note, "source_run": self.source_run, "pages_without_note": sorted(self.skip_pages)}


def _first_pass_dirs(repo: RepoPaths, book_id: str, active_run_id: str, current_run_dir: Path) -> list[Path]:
    """The active run first, then other earlier runs of this book (newest first), never the current run."""
    found: list[Path] = []
    if active_run_id:
        found.append(repo.runs_dir / book_id / active_run_id)
    for parent in (repo.runs_dir / book_id, repo.experiments_dir / book_id):
        if parent.is_dir():
            found.extend(sorted(parent.iterdir(), key=lambda d: d.stat().st_mtime, reverse=True))
    current = current_run_dir.resolve()
    return [d for d in found if (d / "ir" / "blocks.json").is_file() and d.resolve() != current]


def plan_spelling_note(
    repo: RepoPaths, book_id: str, active_run_id: str, settings: dict[str, Any], current_run_dir: Path
) -> SpellingNotePlan | None:
    """Build the note from the book's earlier reading (canary or first pass), or None when it does not apply."""
    if not spelling_note_allowed(settings):
        return None
    for run_dir in _first_pass_dirs(repo, book_id, active_run_id, current_run_dir):
        blocks = json.loads((run_dir / "ir" / "blocks.json").read_text(encoding="utf-8")).get("blocks") or []
        note = derive_spelling_note(blocks)
        if note:
            return SpellingNotePlan(note=note, source_run=run_dir.name, skip_pages=table_pages(blocks))
    return None


def pages_read_as_tables(
    plan: SpellingNotePlan, blocks_by_page: dict[int, list[dict[str, Any]]], read_now: set[int]
) -> list[int]:
    """Pages read with the note in this run that turned out to hold a table: they must be re-read without it.

    Only `read_now`: a page resumed from disk was not read with the note here, and re-reading it on every
    resume would pay for it again.
    """
    return sorted(
        p
        for p, blocks in blocks_by_page.items()
        if p in read_now and p not in plan.skip_pages and any(b.get("type") == "table_row" for b in blocks)
    )

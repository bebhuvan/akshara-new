"""Shared BookAST structural helpers and patterns used by both AST validators and compilers."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from akshara.core.tags import parse_tagged_text

CHAPTER_HEAD_RE = re.compile(
    r"^\s*(?:(?:FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH|SEVENTH|EIGHTH|NINTH|TENTH)\s+)?"
    r"(?:CHAPTER|CHAP\.?|BOOK|PART|LETTERS?|APPENDIX|LECTURE|ESSAY|SECTION)\b|"
    r"^\s*(?:PREFACE|FOREWORD|INTRODUCTION|CONTENTS|DEDICATION|INDEX|GLOSSARY|ADDENDUM)\b",
    re.IGNORECASE,
)

BARE_SECTION_HEAD_RE = re.compile(
    r"^\s*(?:(?:APPENDIX|CHAPTER|PART|BOOK|LECTURE)\s+[A-Z0-9IVXLCDM]+|INTRODUCTION|PREFACE|FOREWORD|INDEX|GLOSSARY)\.?$",
    re.IGNORECASE,
)

MARGIN_LOCUS_RE = re.compile(
    r"^\s*(?:"
    r"\[?\s*(?:(?:fols?|ff?|pp?|ll?|mss?|vol|bk|ch)(?:\.\s*|\s+)|[§¶]\s*)(?:[0-9]+[abrv]?|[ivxlcdm]+)\b[\w.,:;–—\-/\s\]]*$"
    r"|\[\s*[0-9ivxlcdm]+[ab]?\s*\]$"
    r"|(?:a\.?\s*d\.?|b\.?\s*c\.?|a\.?\s*h\.?|samvat|śaka|saka)\s*[0-9–—\-/\s.]+$"
    r"|[0-9]{3,4}(?:\s*[–—\-/]\s*[0-9]{1,4})?\s*(?:a\.?\s*d\.?|b\.?\s*c\.?|a\.?\s*h\.?)?\.?$"
    r")",
    re.IGNORECASE,
)

_INLINE_PLACEHOLDER_RE = re.compile(r"\[\[(?:NOTE|ENDNOTE|FOLIO|FNFOLIO):[^\]]*\]\]")


def classify_margin_note_role(plain_text: str) -> str:
    """Distinguish concise manuscript/folio/chronological locus indicators (`locus`) from topical glosses (`gloss`)."""
    cleaned = (plain_text or "").replace("\n", " ").strip()
    if not cleaned:
        return "gloss"
    if len(cleaned) <= 36 and MARGIN_LOCUS_RE.match(cleaned):
        return "locus"
    return "gloss"


def iter_index_subentries(node: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Yield every nested subentry dict under `node['subentries']` in preorder."""
    for sub in node.get("subentries") or []:
        yield sub
        yield from iter_index_subentries(sub)


def iter_index_node_and_subentries(node: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Yield `node` followed by all nested subentries in preorder."""
    yield node
    yield from iter_index_subentries(node)


def index_entry_plain_text(node: dict[str, Any]) -> str:
    """Join plain text of an `index_entry` and all nested `subentries` for search and integrity checks."""
    parts: list[str] = []
    for item in iter_index_node_and_subentries(node):
        raw = str(item.get("plain_text") or "")
        if not raw:
            _, raw, _ = parse_tagged_text(_INLINE_PLACEHOLDER_RE.sub(" ", str(item.get("tagged_text") or "")))
        cleaned = re.sub(r"\s+", " ", raw).strip()
        if cleaned:
            parts.append(cleaned)
    return " ".join(parts)

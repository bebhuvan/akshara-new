"""Reader profiles, the book spelling note and the rare-character flag (DECISIONS.md D15). All offline."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pymupdf
import pytest

from akshara.compiler.reader_statement import describe_reader
from akshara.core.atomic import atomic_write_json
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.extraction.pipeline import run_extraction_pipeline
from akshara.extraction.reader_profiles import READER_PROFILES, profile_settings, spelling_note_allowed
from akshara.extraction.spelling_note import derive_spelling_note
from akshara.providers.base import MockProvider
from akshara.validation.rare_characters import validate_rare_characters

ROOT = RepoPaths.from_root().root
PROSE = "The Rájput chiefs of the old country paid their tribute every year to the court at Delhi."
TABLE = "Year 1905-06 Acreage 613,996 Chests 48,750 Year 1906-07 Acreage 564,585 Chests 38,126"


def _repo(tmp_path: Path) -> RepoPaths:
    for sub in ("collections", "schemas", "config", "prompts"):
        shutil.copytree(ROOT / sub, tmp_path / sub)
    return RepoPaths.from_root(tmp_path)


def _blk(page: int, kind: str, text: str) -> dict:
    return {
        "block_id": f"p{page:04d}-b0001",
        "page_number": page,
        "reading_order": 1,
        "type": kind,
        "plain_text": text,
        "tagged_text": text,
    }


# --- Reader profiles -------------------------------------------------------------------------------------


def test_profiles_pick_the_reader_and_book_settings_override(tmp_path: Path):
    repo = _repo(tmp_path)
    book = BookConfig(book_id="b", title="T", authors=["A"], collection="general-heritage")
    book.extraction_overrides = {"reader_profile": "transliteration"}
    s = book.resolved_extraction_settings(paths=repo)
    assert s["primary_model"] == "gemini-4-hydrogen" and s["thinking_level"] == "low" and s["spelling_note"] is False

    book.extraction_overrides = {"reader_profile": "english_prose"}
    s = book.resolved_extraction_settings(paths=repo)
    assert s["primary_model"] == "gemini-3.8-flash" and s["spelling_note"] is True

    book.extraction_overrides = {"reader_profile": "english_prose_audited"}
    s = book.resolved_extraction_settings(paths=repo)
    assert (
        s["primary_provider"] == "gemini"
        and s["primary_model"] == "gemini-3.8-flash"
        and s["thinking_level"] == "low"
        and s["spelling_note"] is True
        and s["post_audit_model"] == "gemini-4-hydrogen"
    )

    book.extraction_overrides = {"reader_profile": "historic_print"}
    s = book.resolved_extraction_settings(paths=repo)
    assert (
        s["primary_provider"] == "gemini"
        and s["primary_model"] == "gemini-4-hydrogen"
        and s["thinking_level"] == "low"
        and s["spelling_note"] is False
    )

    book.extraction_overrides = {"reader_profile": "transliteration", "primary_model": "gemini-3.8-flash"}
    assert book.resolved_extraction_settings(paths=repo)["primary_model"] == "gemini-3.8-flash"

    book.extraction_overrides = {"reader_profile": "fastest"}
    with pytest.raises(ValueError, match="Unknown reader_profile"):
        book.resolved_extraction_settings(paths=repo)


def test_the_note_is_never_allowed_with_gemini_4_or_for_tables():
    assert spelling_note_allowed(profile_settings("english_prose"))
    assert spelling_note_allowed(profile_settings("english_prose_audited"))
    for name in ("transliteration", "indic_script", "tables", "historic_print"):
        assert not spelling_note_allowed(profile_settings(name))
    assert not spelling_note_allowed({"spelling_note": True, "primary_model": "gemini-4-hydrogen"})


def test_every_committed_book_declares_a_known_profile():
    for toml in sorted(ROOT.glob("books/*/book.toml")):
        if toml.parent.name == "exam-v1":
            continue
        profile = BookConfig.load(toml.parent.name, paths=RepoPaths.from_root(ROOT)).extraction_overrides.get(
            "reader_profile"
        )
        assert profile in READER_PROFILES, toml


# --- The spelling note ------------------------------------------------------------------------------------


def test_note_wording_lists_recurring_marked_words_only():
    blocks = [_blk(1, "body", "Rájput Rájput Rájput Súdra Súdra plain words")]
    note = derive_spelling_note(blocks)
    assert note is not None and "Rájput" in note and "Súdra" not in note
    assert note.endswith("never add, remove or change an accent to match this list.")
    assert derive_spelling_note([_blk(1, "body", "Rájput once")]) is None


def _book_with_first_pass(tmp_path: Path, profile: str) -> tuple[RepoPaths, BookConfig, Path]:
    repo = _repo(tmp_path)
    pdf = tmp_path / "book.pdf"
    doc = pymupdf.open()
    for text in (PROSE, TABLE, PROSE):
        page = doc.new_page(width=595, height=842)
        for i in range(12):
            page.insert_text((60, 80 + i * 24), text[:90])
    doc.save(pdf)
    book = BookConfig(book_id="b", title="T", authors=["A"], collection="general-heritage", source_pdf=str(pdf))
    book.active_run_id = "first-pass"
    book.extraction_overrides = {
        "reader_profile": profile,
        "dual_witness_on_tables": False,
        "blind_totals_strip_on_tables": False,
        "enable_continuation_arbiter": False,
        "witness_numeric_diff": False,
        "enable_context_cache": False,
    }
    book.save(paths=repo)
    first = [
        _blk(1, "body", PROSE),
        _blk(1, "body", PROSE),
        _blk(1, "body", PROSE),
        _blk(2, "table_row", TABLE),
        _blk(3, "body", PROSE),
    ]
    atomic_write_json(repo.runs_dir / "b" / "first-pass" / "ir" / "blocks.json", {"blocks": first, "pages": []})
    return repo, book, pdf


def _capturing_reader(calls: list[tuple[int, str]], table_pages: set[int]):
    def respond(req):
        m = re.search(r"leaf (\d+) of", req.dynamic_suffix or "")
        assert m is not None
        leaf = int(m.group(1))
        calls.append((leaf, req.dynamic_suffix or ""))
        if leaf in table_pages:
            rows = [
                {
                    "type": "table_row",
                    "bbox": [60, 80 + 40 * i, 900, 110 + 40 * i],
                    "text": "1905-06 | 613,996 | 48,750",
                    "cells": [
                        {"text": "1905-06", "colspan": 1, "rowspan": 1},
                        {"text": "613,996", "colspan": 1, "rowspan": 1},
                        {"text": "48,750", "colspan": 1, "rowspan": 1},
                    ],
                    "table_role": "data",
                }
                for i in range(12)
            ]
            return {"printed_folio": None, "page_orientation": "upright", "warning_codes": [], "blocks": rows}
        # Deliberately unaccented: the note must never make the pipeline change this to "Rájput".
        text = "\n".join([PROSE.replace("Rájput", "Rajput")[:90]] * 12)
        return {
            "printed_folio": None,
            "page_orientation": "upright",
            "warning_codes": [],
            "blocks": [{"type": "body", "bbox": [60, 60, 900, 400], "text": text}],
        }

    return respond


def test_note_goes_to_prose_pages_only_and_never_rewrites_text(tmp_path: Path):
    repo, book, pdf = _book_with_first_pass(tmp_path, "english_prose")
    calls: list[tuple[int, str]] = []
    run_dir = repo.run_dir("b", "with-note", kind="experiment")
    env = run_extraction_pipeline(
        book,
        pdf,
        run_dir,
        max_workers=1,
        cost_ceiling_usd=1.0,
        paths=repo,
        primary_provider_override=MockProvider(responder=_capturing_reader(calls, table_pages={2, 3})),
    )
    by_leaf: dict[int, list[str]] = {}
    for leaf, suffix in calls:
        by_leaf.setdefault(leaf, []).append(suffix)
    assert "Rájput" in by_leaf[1][0]  # prose page from the first pass: note sent
    assert all("Rájput" not in s for s in by_leaf[2])  # known table page: never gets the note
    assert (
        "Rájput" in by_leaf[3][0] and "Rájput" not in by_leaf[3][-1] and len(by_leaf[3]) == 2
    )  # turned out a table: re-read without
    plan = json.loads((run_dir / "evidence" / "spelling_note.json").read_text())
    assert plan["source_run"] == "first-pass" and plan["pages_without_note"] == [2, 3]
    body = " ".join(b["plain_text"] for b in env["blocks"] if b["type"] == "body")
    assert "Rajput" in body and "Rájput" not in body


@pytest.mark.parametrize("profile", ["transliteration", "tables"])
def test_no_note_for_hydrogen_or_table_reports(tmp_path: Path, profile: str):
    repo, book, pdf = _book_with_first_pass(tmp_path, profile)
    calls: list[tuple[int, str]] = []
    run_extraction_pipeline(
        book,
        pdf,
        repo.run_dir("b", "no-note", kind="experiment"),
        max_workers=1,
        cost_ceiling_usd=1.0,
        paths=repo,
        primary_provider_override=MockProvider(responder=_capturing_reader(calls, table_pages={2})),
    )
    assert calls and all("printer elsewhere spells" not in s for _, s in calls)


# --- Rare-character flag and reader statement --------------------------------------------------------------


def test_rare_characters_are_flagged_for_a_look_never_fixed():
    blocks = [_blk(1, "body", "The Fotahdır and the Rájput"), *[_blk(p, "body", "Rájput") for p in range(2, 5)]]
    items = validate_rare_characters(blocks)
    assert [i.message.split("'")[1] for i in items] == ["ı"]
    assert items[0].severity == "informational" and items[0].page_number == 1
    assert blocks[0]["plain_text"] == "The Fotahdır and the Rájput"


def test_reader_statement_says_who_read_and_what_is_declared():
    pages = [{"status": "extracted", "provenance": {"model": "gemini-3.8-flash"}}] * 3
    text = describe_reader(pages, profile_settings("transliteration") | {"reader_profile": "transliteration"})
    assert "gemini-3.8-flash on 3 of 3 pages" in text
    assert "transliteration" in text and "has not been re-read with gemini-4-hydrogen" in text

    plain_text = describe_reader(pages, profile_settings("english_prose") | {"reader_profile": "english_prose"})
    assert plain_text == (
        "Read by gemini-3.8-flash on 3 of 3 pages. Declared reader profile: english_prose "
        "(new readings use gemini-3.8-flash, with the book spelling note on prose pages)."
    )

    audited_text = describe_reader(
        pages, profile_settings("english_prose_audited") | {"reader_profile": "english_prose_audited"}
    )
    assert "english_prose_audited" in audited_text
    assert "gemini-3.8-flash" in audited_text
    assert "book spelling note on prose pages" in audited_text
    assert "gemini-4-hydrogen diff-audit" in audited_text


def test_resumed_table_pages_are_not_reread_without_the_note():
    # 2026-11-14: rebuilding a run from evidence tried to re-read 25 table pages that came from disk.
    from akshara.extraction.spelling_note import SpellingNotePlan, pages_read_as_tables

    table = [{"type": "table_row", "tagged_text": "1 | 2"}]
    prose = [{"type": "body", "tagged_text": "text"}]
    plan = SpellingNotePlan(note="note", source_run="r", skip_pages={4})
    blocks = {1: table, 2: table, 3: prose, 4: table}
    assert pages_read_as_tables(plan, blocks, read_now={2, 3, 4}) == [2]
    assert pages_read_as_tables(plan, blocks, read_now=set()) == []


def test_table_and_accent_heavy_books_are_read_by_hydrogen_and_plain_prose_by_flash():
    # D28: Hydrogen made about a fifth of Flash's table-cell errors on the exam; D17's "tables stay on Flash" is reversed.
    assert profile_settings("tables")["primary_model"] == "gemini-4-hydrogen"
    assert profile_settings("transliteration")["primary_model"] == "gemini-4-hydrogen"
    assert profile_settings("english_prose")["primary_model"] == "gemini-3.8-flash"

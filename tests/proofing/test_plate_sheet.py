"""`akshara review-plates`: the contact sheet lists plates from sideways pages and only those (D67)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from PIL import Image

from akshara.cli import main as cli_main
from akshara.core.paths import RepoPaths
from akshara.proofing.corrections import save_book_corrections
from akshara.proofing.plate_sheet import build_plate_sheet

BOOK = "demo-plates"


def _figure_block(block_id: str, page: int, **extra: object) -> dict[str, object]:
    return {
        "block_id": block_id,
        "page_number": page,
        "reading_order": 1,
        "type": "illustration",
        "bbox": [100, 100, 900, 900],
        "tagged_text": "A temple gateway.",
        "plain_text": "A temple gateway.",
        "style_spans": [],
        **extra,
    }


def _synthetic_repo(root: Path, *, corrections: list[dict[str, Any]] | None = None) -> RepoPaths:
    """Two pages: p.1 printed sideways with one plate, p.2 upright with one plate."""
    bdir = root / "books" / BOOK
    bdir.mkdir(parents=True)
    (bdir / "book.toml").write_text(
        f'[book]\nbook_id = "{BOOK}"\ntitle = "Demo"\nauthors = ["A"]\n'
        f'collection = "general-heritage"\nactive_run_id = "r1"\n',
        encoding="utf-8",
    )
    if corrections:
        save_book_corrections(BOOK, corrections, paths=RepoPaths.from_root(root))
    (root / "sources").mkdir()
    doc = pymupdf.open()
    for _ in range(2):
        doc.new_page(width=400, height=600)
    doc.save(root / "sources" / f"{BOOK}.originals.pdf")
    ir_dir = root / "workspace" / "runs" / BOOK / "r1" / "ir"
    ir_dir.mkdir(parents=True)
    ir = {
        "book_id": BOOK,
        "run_id": "r1",
        "page_count": 2,
        "pages": [
            {"page_number": 1, "status": "extracted", "printed_folio": "", "page_orientation": "rotated_cw_90"},
            {"page_number": 2, "status": "extracted", "printed_folio": "", "page_orientation": "upright"},
        ],
        "blocks": [_figure_block("p0001-b0001", 1), _figure_block("p0002-b0001", 2)],
    }
    (ir_dir / "blocks.json").write_text(json.dumps(ir), encoding="utf-8")
    ed = root / "library" / "general-heritage" / BOOK
    (ed / "figures").mkdir(parents=True)
    figs = []
    for n, page in ((1, 1), (2, 2)):
        name = f"fig-00{n}_p{page:04d}.webp"
        Image.new("RGB", (60, 40), "white").save(ed / "figures" / name, format="WEBP")
        figs.append(
            {
                "kind": "figure",
                "block_id": f"p{page:04d}-b0001",
                "page_number": page,
                "printed_folio": str(page),
                "caption_plain": f"Plate {n}",
                "image_src": f"figures/{name}",
            }
        )
    (ed / "book_ast.json").write_text(json.dumps({"book_id": BOOK, "figures_index": figs}), encoding="utf-8")
    return RepoPaths.from_root(root)


def test_sheet_lists_the_sideways_plate_and_not_the_upright_one(tmp_path: Path) -> None:
    paths = _synthetic_repo(tmp_path)
    assert cli_main(["--root", str(tmp_path), "review-plates"]) == 0
    sheet = (tmp_path / "workspace" / "builds" / "plates" / "plate_sheet.html").read_text(encoding="utf-8")
    assert 'id="demo-plates-p0001-b0001"' in sheet
    assert "p0002-b0001" not in sheet
    assert "rotated_cw_90" in sheet
    assert sheet.count("data:image/jpeg;base64,") == 2  # the crop and the scan page, embedded
    assert "<script" not in sheet and "http://" not in sheet and "https://" not in sheet
    info = build_plate_sheet(paths=paths, out_path=tmp_path / "out.html")
    assert info["plates"] == 1 and info["overridden_by_correction"] == 0


def test_a_correction_that_turns_an_upright_page_plate_sideways_is_listed_and_flagged(tmp_path: Path) -> None:
    corr: dict[str, Any] = {
        "correction_id": "c1",
        "page_number": 2,
        "block_id_hint": "p0002-b0001",
        "anchor_text": "A temple gateway.",
        "op": "set_type",
        "replacement_type": "illustration",
        "replacement_orientation": "rotated_ccw_90",
        "reviewer": "test",
        "note": "scan shows the plate printed sideways",
        "created_at": "2026-11-24T00:00:00+00:00",
    }
    paths = _synthetic_repo(tmp_path, corrections=[corr])
    info = build_plate_sheet(paths=paths, out_path=tmp_path / "out.html")
    assert info["plates"] == 2 and info["overridden_by_correction"] == 1
    sheet = (tmp_path / "out.html").read_text(encoding="utf-8")
    assert 'id="demo-plates-p0002-b0001"' in sheet and "rotated_ccw_90" in sheet


def test_sheet_refuses_to_write_into_the_library(tmp_path: Path) -> None:
    paths = _synthetic_repo(tmp_path)
    with pytest.raises(ValueError, match="library"):
        build_plate_sheet(paths=paths, out_path=tmp_path / "library" / "sheet.html")


def test_a_page_turned_before_extraction_counts_as_sideways(tmp_path: Path) -> None:
    """A scan page rotated before the reader saw it records `page_orientation: upright` and
    `pre_rotation_applied`; its plates were still cut from a sideways page (people-of-india p. 406)."""
    paths = _synthetic_repo(tmp_path)
    ir_path = tmp_path / "workspace" / "runs" / BOOK / "r1" / "ir" / "blocks.json"
    ir = json.loads(ir_path.read_text(encoding="utf-8"))
    ir["pages"][1]["pre_rotation_applied"] = "rotated_ccw_90"
    ir_path.write_text(json.dumps(ir), encoding="utf-8")
    info = build_plate_sheet(paths=paths, out_path=tmp_path / "out.html")
    assert info["plates"] == 2
    sheet = (tmp_path / "out.html").read_text(encoding="utf-8")
    assert 'id="demo-plates-p0002-b0001"' in sheet
    assert "<dt>Pre-rotation</dt><dd>rotated_ccw_90</dd>" in sheet


def test_a_block_retyped_to_illustration_by_a_correction_was_not_extracted_as_one(tmp_path: Path) -> None:
    paths = _synthetic_repo(tmp_path)
    ir_path = tmp_path / "workspace" / "runs" / BOOK / "r1" / "ir" / "blocks.json"
    ir = json.loads(ir_path.read_text(encoding="utf-8"))
    ir["blocks"][0]["type"] = "table_row"
    ir_path.write_text(json.dumps(ir), encoding="utf-8")
    corr = {
        "correction_id": "c1",
        "page_number": 1,
        "block_id_hint": "p0001-b0001",
        "anchor_text": "A temple gateway.",
        "op": "set_type",
        "replacement_type": "illustration",
        "reviewer": "test",
        "note": "scan shows a plate",
        "created_at": "2026-11-24T00:00:00+00:00",
    }
    save_book_corrections(BOOK, [corr], paths=paths)
    sheet_path = tmp_path / "out.html"
    build_plate_sheet(paths=paths, out_path=sheet_path)
    sheet = sheet_path.read_text(encoding="utf-8")
    assert "<dt>Extracted</dt><dd>not an illustration (table_row)</dd>" in sheet


def test_repeated_book_is_listed_once(tmp_path: Path) -> None:
    paths = _synthetic_repo(tmp_path)
    info = build_plate_sheet(paths=paths, out_path=tmp_path / "out.html", book_ids=[BOOK, BOOK])
    assert info["plates"] == 1


def test_a_missing_scan_shows_a_notice_instead_of_crashing(tmp_path: Path) -> None:
    paths = _synthetic_repo(tmp_path)
    (tmp_path / "sources" / f"{BOOK}.originals.pdf").unlink()
    toml = tmp_path / "books" / BOOK / "book.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8") + '\n[source]\nsource_pdf = "sources/gone.pdf"\n', encoding="utf-8"
    )
    info = build_plate_sheet(paths=paths, out_path=tmp_path / "out.html")
    assert info["plates"] == 1
    assert "Scan not found" in (tmp_path / "out.html").read_text(encoding="utf-8")


def test_a_retyped_block_on_a_sideways_page_is_listed_even_if_a_correction_sets_it_upright(tmp_path: Path) -> None:
    paths = _synthetic_repo(tmp_path)
    ir_path = tmp_path / "workspace" / "runs" / BOOK / "r1" / "ir" / "blocks.json"
    ir = json.loads(ir_path.read_text(encoding="utf-8"))
    ir["blocks"][0]["type"] = "table_row"
    ir_path.write_text(json.dumps(ir), encoding="utf-8")
    corr = {
        "correction_id": "c1",
        "page_number": 1,
        "block_id_hint": "p0001-b0001",
        "anchor_text": "A temple gateway.",
        "op": "set_type",
        "replacement_type": "illustration",
        "replacement_orientation": "upright",
        "reviewer": "test",
        "note": "scan shows a plate",
        "created_at": "2026-11-24T00:00:00+00:00",
    }
    save_book_corrections(BOOK, [corr], paths=paths)
    info = build_plate_sheet(paths=paths, out_path=tmp_path / "out.html")
    assert info["plates"] == 1


def test_a_correction_that_sets_only_the_box_is_shown(tmp_path: Path) -> None:
    """A box override is cropped from the raw scan even without an orientation (people-of-india p. 406
    before D68), so the sheet must say a correction set the box."""
    corr: dict[str, Any] = {
        "correction_id": "c1",
        "page_number": 1,
        "block_id_hint": "p0001-b0001",
        "anchor_text": "A temple gateway.",
        "op": "set_type",
        "replacement_type": "illustration",
        "replacement_bbox": [50, 50, 950, 950],
        "reviewer": "test",
        "note": "scan check",
        "created_at": "2026-11-24T00:00:00+00:00",
    }
    paths = _synthetic_repo(tmp_path, corrections=[corr])
    build_plate_sheet(paths=paths, out_path=tmp_path / "out.html")
    sheet = (tmp_path / "out.html").read_text(encoding="utf-8")
    assert '<dt>Correction</dt><dd><span class="flag">box</span></dd>' in sheet
    assert "<div><dt>Box set by a correction</dt><dd>1</dd></div>" in sheet
